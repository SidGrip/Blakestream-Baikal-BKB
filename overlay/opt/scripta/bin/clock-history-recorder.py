#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
clock-history-recorder.py - BK-B clock diagnostic history recorder.

Polls sgminer each minute for measured work and confirmed clock changes.
Clock history updates one summary per clock run. Telemetry refreshes every ten
minutes; a clock change starts a new run and freezes the previous telemetry.

Compatible with Python 2.7 and Python 3.
"""

from __future__ import print_function
import errno
import hashlib
import json
import math
import os
import socket
import stat
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from measured_rate_service import Service
from measured_rates import PENDING
import clock_estimates
from history_json import (HistorySample, compact_sample_hook,
                          encode_history_sample, write_history_json)

GLOBAL_PENDING = ('GlobalClockPending', 'GlobalClockInflight')

try:
    string_types = (basestring,)
except NameError:
    string_types = (str,)

ETC = '/opt/scripta/etc'
SCRIPTA_CONF = os.path.join(ETC, 'scripta.conf')
MINER_OPTIONS = os.path.join(ETC, 'miner.options.json')
RUNTIME_RAM = '/run/blakestream'
CONTROL_DIR = '/run/blakestream-control'
RUNTIME_SD = '/opt/scripta/var'
RAM_HISTORY = os.path.join(RUNTIME_RAM, 'clock-history.json')
SD_HISTORY = os.path.join(RUNTIME_SD, 'clock-history.json')
SD_BUFFER_HISTORY = os.path.join(RUNTIME_RAM, 'clock-history-sd-buffer.json')
ACCEPTED_RATES = os.path.join(RUNTIME_RAM, 'accepted-work-rates.json')
FAN_STATE = os.path.join(CONTROL_DIR, 'fan-control-state.json')
RETENTION_DAYS = 7
STEP_SECONDS = 60
TELEMETRY_SECONDS = 600
MAX_RUNS = 256
MAX_RUN_BYTES = 1024 * 1024
RUN_VERSION = b'{"version":3,'
RATE_MIN_SECONDS = 300
RATE_MIN_ACCEPTED = 20
TEMP_MIN = 1
TEMP_MAX = 120


def load_json(path, default, compact=False):
    try:
        with open(path, 'r') as f:
            return json.load(f, object_hook=compact_sample_hook() if compact else None)
    except (IOError, ValueError):
        return default


def _try_remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def miner_option_value(options, key, default=''):
    if not isinstance(options, list):
        return default
    for opt in options:
        if isinstance(opt, dict) and opt.get('key') == key:
            return opt.get('value', default)
    return default


def int_or_default(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def float_or_default(value, default=0.0):
    try:
        number = float(value)
        return default if math.isnan(number) or math.isinf(number) else number
    except (TypeError, ValueError, OverflowError):
        return default


def bool_or_default(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, string_types):
        text = value.strip().lower()
        if text in ('true', 'yes', 'y', '1'):
            return True
        if text in ('false', 'no', 'n', '0', ''):
            return False
    if isinstance(value, (int, float)):
        return value != 0
    return default


def parse_baikal_options(value):
    clock = 400
    recover = 40
    cutoff = 55
    parts = str(value or '').split(':')

    if len(parts) >= 3:
        clock = int_or_default(parts[0], clock)
        recover = int_or_default(parts[1], recover)
        cutoff = int_or_default(parts[2], cutoff)
    elif len(parts) >= 2 and str(value or ''):
        # Backward-compatible old format: recover:cutoff.
        recover = int_or_default(parts[0], recover)
        cutoff = int_or_default(parts[1], cutoff)
    elif len(parts) == 1 and parts[0] != '':
        clock = int_or_default(parts[0], clock)

    if clock != 400:
        clock = 400
    if recover < TEMP_MIN:
        recover = TEMP_MIN
    if recover > TEMP_MAX:
        recover = TEMP_MAX
    if cutoff < TEMP_MIN:
        cutoff = TEMP_MIN
    if cutoff > TEMP_MAX:
        cutoff = TEMP_MAX
    if recover >= cutoff:
        recover = 40
        cutoff = 55
    return clock, recover, cutoff


def write_json_atomic(path, data):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    if parent:
        try:
            os.chmod(parent, 0o775)
        except OSError:
            pass
    tmp = '%s.%s.tmp' % (path, os.getpid())
    try:
        with open(tmp, 'w') as f:
            write_history_json(f, data)
        try:
            os.chmod(tmp, 0o664)
        except OSError:
            pass
        os.rename(tmp, path)
        try:
            os.chmod(path, 0o664)
        except OSError:
            pass
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def call_api(cmd):
    s = None
    try:
        s = socket.socket()
        s.settimeout(4)
        s.connect(('127.0.0.1', 4028))
        payload = ('{"command":"' + cmd + '"}').encode('ascii')
        s.sendall(payload)
        try:
            s.shutdown(socket.SHUT_WR)
        except socket.error:
            pass
        data = b''
        while True:
            chunk = s.recv(8192)
            if not chunk:
                break
            data += chunk
    except Exception as e:
        sys.stderr.write('clock-history: cannot query %s: %s\n' % (cmd, e))
        return None
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    txt = data.decode('utf-8', 'replace').rstrip('\x00').strip()
    try:
        return json.loads(txt)
    except ValueError:
        return None


def index_stats(stats_resp):
    out = {}
    for row in (stats_resp or {}).get('STATS', []) or []:
        ident = row.get('ID', '')
        if isinstance(ident, string_types) and ident.startswith('BKLU'):
            bid = ident[4:]
            try:
                out[int(bid)] = row
            except ValueError:
                pass
    return out


def pool_url_by_no(pools_resp):
    out = {}
    for p in (pools_resp or {}).get('POOLS', []) or []:
        no = p.get('POOL')
        try:
            out[int(no)] = p.get('URL', '')
        except (TypeError, ValueError):
            pass
    return out


def clean_pool_url(url):
    if not url:
        return ''
    s = url if isinstance(url, string_types) else str(url)
    if s.startswith('http://'):
        s = s[7:]
    elif s.startswith('https://'):
        s = s[8:]
    if s.startswith('quota:'):
        parts = s.split(';', 1)
        if len(parts) == 2:
            s = parts[1]
    for prefix in ('stratum+tcp://', 'stratum+ssl://', 'stratum+tls://'):
        if s.startswith(prefix):
            s = s[len(prefix):]
            break
    return s


def empty_history():
    return {
        'version': 2,
        'step_seconds': STEP_SECONDS,
        'max_age_seconds': RETENTION_DAYS * 86400,
        'updated': 0,
        'boards': [],
    }


def newest_existing_path(paths):
    best_path = ''
    best_mtime = None
    for path in paths:
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if best_mtime is None or mtime > best_mtime:
            best_mtime = mtime
            best_path = path
    return best_path


def _stat_clock_file(path):
    try:
        st = os.lstat(path)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return None
        raise
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise ValueError('Unsafe clock history path')
    return st


def open_runs(persist_sd):
    if persist_sd:
        buf_st = _stat_clock_file(SD_BUFFER_HISTORY)
        sd_st = _stat_clock_file(SD_HISTORY)
        # Never let a 0-byte RAM-cleared SD buffer supersede populated SD history.
        if buf_st is not None and buf_st.st_size > 0 and (sd_st is None or buf_st.st_mtime >= sd_st.st_mtime):
            path = SD_BUFFER_HISTORY
        elif sd_st is not None:
            path = SD_HISTORY
        elif buf_st is not None:
            path = SD_BUFFER_HISTORY
        else:
            path = ''
    else:
        ram_st = _stat_clock_file(RAM_HISTORY)
        path = RAM_HISTORY if ram_st is not None else ''
    if not path:
        return [], None
    try:
        handle = open(path, 'rb')
    except IOError as error:
        if error.errno != errno.ENOENT:
            raise
        return [], None
    with handle:
        header = handle.read(len(RUN_VERSION))
        if header == RUN_VERSION:
            handle.seek(0)
            data = handle.read(MAX_RUN_BYTES + 1)
            if len(data) > MAX_RUN_BYTES:
                raise ValueError('Clock run history exceeds its size limit')
            document = json.loads(data)
            if not isinstance(document, dict) or not isinstance(document.get('runs'), list):
                raise ValueError('Invalid clock run history')
            return document['runs'], None
        if not header:
            return [], None  # Dev Tools may clear a file by truncating it.
        return [], path


def archive_legacy_history(path, directory):
    digest = hashlib.sha256()
    fd, temp = tempfile.mkstemp(prefix='.clock-history-legacy-', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as out, open(path, 'rb') as source:
            for chunk in iter(lambda: source.read(65536), b''):
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fchmod(out.fileno(), 0o640)
            os.fsync(out.fileno())
        name = 'clock-history-legacy-%s.json' % digest.hexdigest()
        try:
            os.link(temp, os.path.join(directory, name))
        except OSError as error:
            if error.errno != errno.EEXIST:
                raise
        dir_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        os.unlink(temp)


def write_runs(path, runs, now):
    # Put the version first so migration can identify large legacy files
    # without loading them into the recorder.
    payload = RUN_VERSION.decode('ascii') + '"step_seconds":%d,"updated":%d,"runs":' % (
        TELEMETRY_SECONDS, now)
    payload += json.dumps(runs, separators=(',', ':'), allow_nan=False) + '}'
    if len(payload) > MAX_RUN_BYTES:
        raise ValueError('Clock run history exceeds its size limit')
    fd, temp = tempfile.mkstemp(prefix='.clock-history-', dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'w') as handle:
            handle.write(payload)
            handle.flush()
            os.fchmod(handle.fileno(), 0o664)
        os.rename(temp, path)
    finally:
        _try_remove(temp)


def clock_signature(rows):
    out = []
    for bid, row in sorted(rows.items()):
        if not row.get('en', 1):
            out.append([bid, 'idle', 0])
        elif row['scc']:
            out.append([bid, 'index', row['scc']])
        else:
            out.append([bid, 'mhz', row['c']])
    return out


def update_telemetry(previous, row, rates):
    sample = dict(row)
    summary = dict(previous['summary']) if previous else {
        'count': 0, 'min_temp': row['tmp'], 'max_temp': row['tmp'],
        'sum_temp': 0.0, 'sum_mhs': 0.0,
        'accepted_delta': 0, 'rejected_delta': 0, 'hw_delta': 0,
    }
    summary['count'] += 1
    summary['min_temp'] = min(summary['min_temp'], row['tmp'])
    summary['max_temp'] = max(summary['max_temp'], row['tmp'])
    summary['sum_temp'] += row['tmp']
    summary['sum_mhs'] += row['m5']
    if previous and all(row[k] == previous.get(k) for k in ('pid', 'hs', 'ds')) and (
            row['de'] >= previous.get('de', 0)):
        for counter, delta in (('a', 'accepted_delta'), ('r', 'rejected_delta'),
                               ('hw', 'hw_delta')):
            summary[delta] += max(0, row[counter] - previous[counter])
    sample['summary'] = summary
    for window in ('15m', '1h'):
        rate = rates.get(window) or {}
        sample['rate_' + window] = (float_or_default(rate.get('ghs'), None)
                                    if rate.get('valid') else None)
    return sample


def update_runs(runs, rows, rates, now, force=False):
    signature = clock_signature(rows)
    active = runs[-1] if runs else None
    if active:
        if now <= active['end_ts']:
            return False
        # A missing board during a restart or API outage is not a new clock.
        if any(bid not in rows for bid, _, _ in active['clocks']):
            return False
        if (not force and signature == active['clocks'] and
                now - active['end_ts'] < TELEMETRY_SECONDS):
            return False
    if not active or signature != active['clocks']:
        if active:
            active['end_ts'] = now
        active = {'id': 'clock-' + str(now), 'start_ts': now,
                  'clocks': signature, 'boards': []}
        runs.append(active)
    previous = dict((row['id'], row) for row in active['boards'])
    active['boards'] = [
        update_telemetry(previous.get(bid), row, rates.get(str(bid), {}))
        for bid, row in sorted(rows.items())
    ]
    active['end_ts'] = now
    cutoff = now - RETENTION_DAYS * 86400
    runs[:] = [run for run in runs if run['end_ts'] >= cutoff][-MAX_RUNS:]
    return True


def empty_accepted_rate(reason='measuring'):
    return {
        'valid': False,
        'ghs': None,
        'seconds': 0,
        'accepted_delta': 0,
        'difficulty_delta': 0,
        'reason': reason,
    }


def accepted_work_rate(samples, window_seconds):
    result = empty_accepted_rate()
    valid_samples = [s for s in (samples or [])
                     if isinstance(s, (dict, HistorySample)) and 't' in s]
    if len(valid_samples) < 2:
        return result
    valid_samples.sort(key=lambda s: int_or_default(s.get('t'), 0))

    latest = valid_samples[-1]
    if not bool_or_default(latest.get('en'), False):
        return empty_accepted_rate('board-disabled')

    latest_t = int_or_default(latest.get('t'), 0)
    cutoff = latest_t - max(1, int(window_seconds))
    candidate = None
    for sample in reversed(valid_samples[:-1]):
        sample_t = int_or_default(sample.get('t'), 0)
        if sample_t < cutoff:
            break
        if not bool_or_default(sample.get('en'), False):
            break
        if int_or_default(sample.get('se'), -1) != int_or_default(latest.get('se'), -2):
            break
        if int_or_default(sample.get('cg'), -1) != int_or_default(latest.get('cg'), -2):
            break
        if any(sample.get(key) != latest.get(key)
               for key in ('xp', 'pi', 'scc', 'pid', 'hs', 'ds', 're', 'ee')):
            break
        if int_or_default(sample.get('ep'), -1) != int_or_default(latest.get('ep'), -2):
            break
        if str(sample.get('pool', '')) != str(latest.get('pool', '')):
            break
        if float_or_default(sample.get('da'), -1) > float_or_default(latest.get('da'), -2):
            break
        if int_or_default(sample.get('de'), -1) > int_or_default(latest.get('de'), -2):
            break
        candidate = sample

    if candidate is None:
        return result

    seconds = latest_t - int_or_default(candidate.get('t'), latest_t)
    accepted_delta = (int_or_default(latest.get('a'), 0) -
                      int_or_default(candidate.get('a'), 0))
    difficulty_delta = (float_or_default(latest.get('da'), 0.0) -
                        float_or_default(candidate.get('da'), 0.0))
    result['seconds'] = max(0, seconds)
    result['accepted_delta'] = max(0, accepted_delta)
    result['difficulty_delta'] = max(0.0, difficulty_delta)
    if (seconds < RATE_MIN_SECONDS or
            accepted_delta < RATE_MIN_ACCEPTED or
            difficulty_delta <= 0):
        return result

    result['valid'] = True
    result['ghs'] = (difficulty_delta * 4294967296.0) / seconds / 1000000000.0
    result['reason'] = ''
    return result


def accepted_rates_summary(history, now):
    summary = {
        'version': 1,
        'updated': int(now),
        'boards': {},
    }
    for board in history.get('boards', []) if isinstance(history, dict) else []:
        if not isinstance(board, dict) or 'id' not in board:
            continue
        bid = int_or_default(board.get('id'), -1)
        if bid < 0 or bid > 2:
            continue
        samples = board.get('samples', [])
        summary['boards'][str(bid)] = {
            '15m': accepted_work_rate(samples, 15 * 60),
            '1h': accepted_work_rate(samples, 60 * 60),
            'context': dict((key, samples[-1].get(key)) for key in
                            ('pid', 'hs', 'ds', 'cg', 're', 'ee', 'xp', 'pi', 'scc', 'ep', 'de')) if samples else {},
        }
    return summary


def _load_scripta_conf_strict():
    try:
        st = os.lstat(SCRIPTA_CONF)
    except OSError as e:
        if e.errno == errno.ENOENT:
            return ('ok', {})
        return ('error', None)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 262144:
        return ('error', None)
    try:
        with open(SCRIPTA_CONF, 'r') as f:
            fst = os.fstat(f.fileno())
            if (not stat.S_ISREG(fst.st_mode) or fst.st_nlink != 1 or
                    fst.st_dev != st.st_dev or fst.st_ino != st.st_ino or
                    fst.st_size > 262144):
                return ('error', None)
            raw = f.read(262145)
        if len(raw) > 262144:
            return ('error', None)
        cfg = json.loads(raw)
    except (IOError, OSError, ValueError):
        return ('error', None)
    if not isinstance(cfg, dict):
        return ('error', None)
    return ('ok', cfg)


def main():
    force = '--force' in sys.argv[1:]
    cfg_status, cfg = _load_scripta_conf_strict()
    if cfg_status != 'ok':
        sys.stderr.write('clock-history: skipping cycle because %s could not be read reliably\n' % SCRIPTA_CONF)
        return 0
    persist_sd = (cfg.get('userPersistClockHistory') is True)

    options = load_json(MINER_OPTIONS, [])
    configured_fan = int_or_default(miner_option_value(options, 'baikal-fan', 0), 0)
    fan_state = load_json(FAN_STATE, {})
    auto_fan_enabled = bool(fan_state.get('enabled', cfg.get('userAutoFan', False)))
    fan_mode = fan_state.get('mode', 'auto' if auto_fan_enabled else 'manual')
    live_fan = int_or_default(fan_state.get('fan'), configured_fan)
    baikal_options = str(miner_option_value(options, 'baikal-options', '400:40:55'))
    requested_clock, recover_temp, cutoff_temp = parse_baikal_options(baikal_options)

    before = call_api('stats')
    devs_resp = call_api('devs')
    pools_resp = call_api('pools')
    after = call_api('stats')
    rates = {}
    try:
        svc = Service()
        now_ts = int(time.time())
        measured = svc.record(before, after, devs_resp, pools_resp, cfg, options,
                              now_ts, force=force)
        rates = (measured or {}).get('boards', {})
    except Exception as error:
        sys.stderr.write('measured-rates: %s\n' % error)
    if not cfg.get('userAdjustableClocks', False):
        return 0
    devs = (devs_resp or {}).get('DEVS') or []
    if not devs:
        return 0
    stats_by_id = index_stats(after or {})
    prior_stats = index_stats(before or {})
    if set(prior_stats) != set(stats_by_id):
        return 0
    clock_fields = ('DiagPid', 'ClockGeneration', 'SentClockIndex', 'ReportedClock')
    if any(any(stat.get(key) != prior_stats[bid].get(key) for key in clock_fields)
           for bid, stat in stats_by_id.items()):
        return 0
    pools_by_no = pool_url_by_no(pools_resp or {})
    now = int(time.time())
    rows = {}

    for dev in devs:
        asc = dev.get('ASC')
        if asc is None:
            continue
        bid = int_or_default(asc, -1)
        if bid < 0 or bid > 2:
            continue
        stat = stats_by_id.get(bid, {})
        configured_clock = int_or_default(stat.get('Clock', dev.get('Clock', requested_clock)), requested_clock)
        requested = int_or_default(stat.get('RequestedClock', configured_clock), configured_clock)
        reported = int_or_default(stat.get('ReportedClock', configured_clock), configured_clock)
        reported_code = int_or_default(stat.get('ReportedClockCode', 0), 0)
        sent_clock_index = int_or_default(stat.get('SentClockIndex', 0), 0)
        experimental = bool_or_default(stat.get('ExperimentalClock', False))
        requested_clock_index = int_or_default(stat.get('RequestedClockIndex', 0), 0)
        live_clock_mode = str(stat.get('ClockMode', '') or '')
        if live_clock_mode not in ('global', 'individual'):
            live_clock_mode = 'incompatible'
        command_verified = bool_or_default(
            stat.get('CommandVerified', stat.get('AppliedClockValid', False)))
        if live_clock_mode == 'incompatible':
            command_verified = False
        fan = int_or_default(stat.get('FanPercent', live_fan), live_fan)
        profile_key = '%s:%d:%d:%d:%d:%s' % (
            live_clock_mode, requested, recover_temp, cutoff_temp, fan, fan_mode)
        if experimental:
            profile_key += ':clock_index:%d' % requested_clock_index
        temp = float_or_default(dev.get('Temperature', 0), 0.0)
        mhs5s = float_or_default(dev.get('MHS 5s', 0), 0.0)
        mhsav = float_or_default(dev.get('MHS av', 0), 0.0)
        accepted = int_or_default(dev.get('Accepted', 0), 0)
        rejected = int_or_default(dev.get('Rejected', 0), 0)
        hw = int_or_default(dev.get('Hardware Errors', 0), 0)
        utility = float_or_default(dev.get('Utility', 0), 0.0)
        primary = int_or_default(dev.get('Primary Pool', -1), -1)
        effective = int_or_default(dev.get('Effective Pool', primary), primary)

        # sgminer can leave the board enabled while its assigned pool is
        # unavailable. The driver excludes that board from clock verification.
        enabled = dev.get('Enabled') == 'Y' and not (primary >= 0 and effective < 0)
        if any(bool_or_default(stat.get(k)) for k in GLOBAL_PENDING):
            return 0
        if enabled and (not command_verified or any(bool_or_default(stat.get(k)) for k in PENDING)):
            return 0
        rows[bid] = {
            'id': bid,
            't': now,
            'c': reported,
            'rc': requested,
            'cc': configured_clock,
            'fcc': reported_code,
            'scc': sent_clock_index,
            'xp': 1 if experimental else 0,
            'pi': requested_clock_index,
            'pid': int_or_default(stat.get('DiagPid', 0), 0),
            'hs': str(stat.get('DiagHostSha256', ''))[:64],
            'ds': int_or_default(stat.get('DiagStatEpoch', 0), 0),
            're': int_or_default(stat.get('DiagRouteEpoch', 0), 0),
            'ee': int_or_default(stat.get('DiagEnableEpoch', 0), 0),
            'cv': 1 if command_verified else 0,
            'cm': live_clock_mode,
            'rec': recover_temp,
            'cut': cutoff_temp,
            'fan': fan,
            'fm': fan_mode,
            'prof': profile_key,
            'tmp': temp,
            'm5': mhs5s,
            'ma': mhsav,
            'a': accepted,
            'da': float_or_default(dev.get('Difficulty Accepted', 0), 0.0),
            'de': int_or_default(dev.get('Device Elapsed', 0), 0),
            'cg': int_or_default(stat.get('ClockGeneration', 0), 0),
            'en': int(enabled),
            'r': rejected,
            'hw': hw,
            'u': utility,
            'pp': primary,
            'ep': effective,
            'fo': bool(dev.get('Failover Active', False)),
            'st': str(dev.get('Status', ''))[:32],
            'ls': int_or_default(dev.get('Last Share Time', 0), 0),
            'pool': clean_pool_url(pools_by_no.get(effective, ''))[:255],
        }
    if not rows or not any(row['en'] for row in rows.values()):
        return 0
    # Do not open a run from a partial snapshot when sgminer still knows
    # about additional boards. A newly attached board can join on a later tick.
    if set(rows) != set(stats_by_id):
        return 0

    runs, legacy_path = open_runs(persist_sd)
    if not update_runs(runs, rows, rates, now, force=force):
        return 0
    destination = SD_HISTORY if persist_sd else RAM_HISTORY
    if legacy_path:
        archive_legacy_history(legacy_path, os.path.dirname(destination))
        if persist_sd and legacy_path != SD_HISTORY and os.path.isfile(SD_HISTORY):
            # Retain the flushed copy too if it predates the newest buffer.
            with open(SD_HISTORY, 'rb') as handle:
                header = handle.read(len(RUN_VERSION))
            if header and header != RUN_VERSION:
                archive_legacy_history(SD_HISTORY, os.path.dirname(destination))
    write_runs(destination, runs, now)
    if persist_sd and os.path.exists(SD_BUFFER_HISTORY):
        _try_remove(SD_BUFFER_HISTORY)
    return 0


if __name__ == '__main__':
    sys.exit(main())
