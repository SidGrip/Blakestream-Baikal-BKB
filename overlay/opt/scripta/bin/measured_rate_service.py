from __future__ import print_function

import fcntl
import json
import os
import sys
import time

from measured_rate_store import Store, StoreError
from measured_rates import samples_from_api, reduce_samples, public_summary
import clock_estimates


def read_json(path, fallback):
    try:
        with open(path) as handle:
            value = json.load(handle)
            return value if isinstance(value, type(fallback)) else fallback
    except (IOError, ValueError):
        return fallback


def write_json(path, data):
    tmp = path + '.%d.tmp' % os.getpid()
    try:
        with open(tmp, 'w') as handle:
            handle.write(json.dumps(data, separators=(',', ':'), allow_nan=False))
        os.chmod(tmp, 0o664)
        os.rename(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class Service(object):
    def __init__(self, root=''):
        self.ram = root + '/run/blakestream'
        self.sd = root + '/opt/scripta/var'
        self.etc = root + '/opt/scripta/etc'
        self.boot_path = root + '/proc/sys/kernel/random/boot_id'
        self.summary = self.ram + '/measured-rates-status.json'
        self.rates = self.ram + '/accepted-work-rates.json'
        self.store = Store(self.ram, self.sd)

    def locked(self, wait=False):
        if not os.path.isdir(self.ram):
            try:
                os.makedirs(self.ram, 0o775)
            except OSError:
                if not os.path.isdir(self.ram):
                    raise
        lock = open(self.ram + '/measured-rates-command.lock', 'a')
        # A clean-stop flush can briefly wait for the in-flight minute writer.
        for attempt in range(51 if wait else 1):
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return lock
            except IOError:
                if wait and attempt < 50:
                    time.sleep(0.2)
        lock.close()
        raise StoreError('Measured rates are busy; retry shortly')

    def publish(self, status, now):
        summary = public_summary(status, now)
        write_json(self.summary, summary)
        write_json(self.rates, {'version': 2, 'updated': now,
                              'generation': summary.get('generation'), 'boards': summary['boards']})
        return summary

    def record(self, before, after, devs, pools, cfg, options, now, force=False):
        self.last_records = []
        self.last_estimate_records = []
        with self.locked():
            try:
                with open(self.boot_path) as handle:
                    boot_id = handle.read(128).strip()
                if not boot_id:
                    raise StoreError('Boot identity unavailable')
                firmware = read_json(self.etc + '/bkb-firmware-identity.json', {})
                miner = read_json(self.etc + '/miner.conf', {})

                def collect(meta, runtime):
                    est_out = []
                    samples = samples_from_api(before, after, devs, pools, cfg, options,
                                               firmware, miner, meta, now, boot_id)
                    produced = reduce_samples(meta, runtime, samples, estimate_records=est_out)
                    self.last_records = list(produced)
                    self.last_estimate_records = list(est_out)
                    return produced

                summary = self.publish(self.store.tick(collect, now, force=force), now)
                try:
                    clock_estimates.record_intervals(
                        self.last_estimate_records, now,
                        sd_dir=self.sd, ram_dir=self.ram, force=force)
                except Exception as est_err:
                    sys.stderr.write('clock-estimates: %s\n' % est_err)
                return summary
            except (StoreError, IOError, OSError, ValueError) as error:
                self.failure(error, now)
                raise

    def failure(self, error, now):
        # Do not leave a successful-looking stale status after a failed writer.
        old = read_json(self.summary, {})
        old.update({'ok': False, 'error': str(error), 'updated': now, 'boards': {}, 'unsaved': True})
        self.publish(old, now)

    def command(self, operation, argument=None, now=None):
        now = int(time.time()) if now is None else now
        if operation not in ('status', 'target', 'clear', 'clear-side', 'reset-board', 'flush'):
            raise StoreError('Unsupported measured-rate command')
        clear_side = argument
        expected_target = None
        if operation == 'clear-side' and isinstance(argument, (type(''), type(u''))) and ':' in argument:
            clear_side, expected_target = argument.split(':', 1)
            if expected_target not in ('SD', 'RAM'):
                raise StoreError('Invalid expected storage target')
        if operation == 'target' and argument not in ('SD', 'RAM'):
            raise StoreError('Invalid storage target')
        if operation == 'clear-side' and clear_side not in ('SD', 'RAM'):
            raise StoreError('Invalid storage target')
        if operation == 'reset-board' and str(argument) not in ('0', '1', '2'):
            raise StoreError('Invalid board')
        with self.locked(wait=operation == 'flush'):
            try:
                if operation == 'status':
                    return public_summary(self.store.status(now=now), now)
                if operation == 'clear-side' and expected_target is not None:
                    current_before = self.store.status(now=now)
                    if current_before.get('target') != expected_target:
                        return {
                            'ok': False,
                            'conflict': True,
                            'target': current_before.get('target'),
                            'error': 'Measured Rates destination changed to %s; reopen Clear All to confirm' % current_before.get('target', 'unknown'),
                        }
                if operation in ('clear', 'clear-side', 'reset-board'):
                    # Invalidate caches before the durable mutation; a crash must
                    # not leave pre-clear estimates looking current.
                    write_json(self.rates, {'version': 2, 'updated': now, 'boards': {}})
                    write_json(self.summary, {'ok': False, 'updated': now, 'error': 'History reset in progress', 'boards': {}})
                if operation == 'target':
                    status = self.store.set_target(argument, now=now)
                elif operation == 'clear':
                    status = self.store.clear(now=now)
                    clock_estimates.reset_estimates(board=None, now=now, sd_dir=self.sd, ram_dir=self.ram)
                elif operation == 'reset-board':
                    if str(argument) not in ('0', '1', '2'):
                        raise StoreError('Invalid board')
                    status = self.store.reset_board(int(argument), now=now)
                    clock_estimates.reset_estimates(board=int(argument), now=now, sd_dir=self.sd, ram_dir=self.ram)
                elif operation == 'clear-side':
                    if clear_side not in ('RAM', 'SD'):
                        raise StoreError('Invalid storage side')
                    current = self.store.status(now=now)
                    if current['target'] == clear_side:
                        status = self.store.clear(now=now)
                    elif clear_side == 'RAM':
                        def reset_live(meta, runtime):
                            runtime.clear()
                            return []
                        status = self.store.tick(reset_live, now, force=True)
                    else:
                        status = current
                elif operation == 'flush':
                    status = self.store.tick(lambda meta, runtime: [], now, force=True)
                    clock_estimates.flush_to_sd(now=now, sd_dir=self.sd, ram_dir=self.ram)
                else:
                    raise StoreError('Unsupported measured-rate command')
                return self.publish(status, now)
            except (StoreError, IOError, OSError, ValueError) as error:
                self.failure(error, now)
                raise


def main():
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        print(json.dumps({'ok': False, 'error': 'Invalid measured-rate command'}))
        return 1
    try:
        result = Service().command(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
        print(json.dumps(result, separators=(',', ':'), allow_nan=False))
        return 0 if result.get('ok') else 1
    except (StoreError, IOError, OSError, ValueError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}))
        return 1
