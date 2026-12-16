#!/usr/bin/env python3
"""Reconcile clock settings once for a fresh SD image; never write firmware."""
import fcntl
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time

ETC = '/opt/scripta/etc'
RUN = '/run/blakestream-firmware'
FW = '/opt/scripta/firmware'
STATE = '/var/lib/blakestream-firstboot'
PENDING = STATE + '/firmware-firstboot.pending'
SWAP_PENDING = STATE + '/hardware-swap.pending'
RECOVERY_REQUIRED = STATE + '/firmware-recovery-required'
RESULT = STATE + '/result.json'
LOG = '/var/log/blakestream-firstboot/firmware-firstboot.log'
LAUNCH_LOCK = '/var/run/blakestream-miner-restart.lock'
START_LOCK = RUN + '/bkb-firmware-start.lock'
APPLY_LOCK = RUN + '/bkb-firmware-apply.lock'
POOL_LOCK = '/run/blakestream/pool-settings.lock'
ACTIVE = RUN + '/bkb-firstboot-active'
BOOT_STATUS = RUN + '/bkb-boot-check.json'
BOOT_DONE = RUN + '/bkb-boot-check.done'
EMERGENCY_HOLD = RUN + '/bkb-firmware-emergency-hold'
PHASE = RUN + '/bkb-firmware-phase'
SUNXI_INFO = '/sys/class/sunxi_info/sys_info'
CPUINFO = '/proc/cpuinfo'
WRAPPER = '/opt/scripta/bin/bkb-firmware.sh'
MAX_JSON_BYTES = 262144
APPROVED_SETTINGS_PREFIXES = ('user', 'alert', 'mining')
APPROVED_SETTINGS_EXACT = (
    'devicesWarn', 'donateEnable', 'hashWarn', 'liveMax',
    'recoverEnable', 'remoteEnable',
)
STOCK_MD5 = 'd5f844be2952fd713717a71a67e2be61'
CUSTOM_MD5 = '18babe0c4c67d9146e230f9dc423f2f2'
CUSTOM_V2_MD5 = 'f3970aba479665c8677b75135eb2698b'
CUSTOM_V2_DEV_MD5 = 'baaa6c44cafaa87ebbf0ebc34804fb2b'
CUSTOM_IMAGES = {CUSTOM_MD5: 'CUSTOM V1',
                 '0e8467eddabf589ad94549a8d572c759': 'CUSTOM V1',
                 CUSTOM_V2_MD5: 'CUSTOM V2',
                 CUSTOM_V2_DEV_MD5: 'CUSTOM V2'}
MULTI_ALGO_IMAGES = (CUSTOM_V2_MD5, CUSTOM_V2_DEV_MD5)
CANONICAL_ALGOS = {
    'blake256r8': 'blake256r8',
    'blakecoin': 'blake256r8',
    'blake256': 'blake256r8',
    'decred': 'decred',
    'blake256r14': 'decred',
    'sia': 'sia',
    'lbry': 'lbry',
    'pascal': 'pascal',
}
CLOCK_KEYS = ('baikal-clock-mode', 'baikal-board-clocks',
              'baikal-experimental-clock-index', 'baikal-board-clock-index',
              'blakestream-clock-scope', 'baikal-bridge-global')


class RecoveryError(RuntimeError):
    pass


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_json(path, max_bytes=MAX_JSON_BYTES):
    """Read a bounded regular JSON file without following symlinks, hardlinks, or blocking on FIFOs."""
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    owned = True
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError('Unsafe non-regular JSON file: ' + path)
        if info.st_size > max_bytes:
            raise RuntimeError('JSON file exceeds size limit: ' + path)
        handle = os.fdopen(fd, 'r')
        owned = False
        with handle:
            raw = handle.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise RuntimeError('JSON file exceeds size limit: ' + path)
            return json.loads(raw)
    finally:
        if owned:
            try:
                os.close(fd)
            except OSError:
                pass


def filter_approved_settings(data):
    if not isinstance(data, dict):
        raise ValueError('Invalid settings')
    filtered = {}
    for key, value in data.items():
        if not isinstance(key, str):
            continue
        if key in APPROVED_SETTINGS_EXACT or any(key.startswith(p) for p in APPROVED_SETTINGS_PREFIXES):
            if value is None or isinstance(value, (bool, int, float, str)):
                filtered[key] = value
    return filtered


def remove(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def write_json(path, data, mode=0o664):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.firstboot-', dir=directory)
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), mode)
            os.fchown(handle.fileno(), 0, 33)
        os.replace(temporary, path)
        sync_directory(directory)
    finally:
        remove(temporary)


def ensure_pending(reason):
    """Persist the boot retry trigger without trusting an existing pathname."""
    fd, temporary = tempfile.mkstemp(prefix='.firstboot-pending-', dir=STATE)
    try:
        with os.fdopen(fd, 'w') as handle:
            handle.write(reason + '\n')
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), 0o644)
            os.fchown(handle.fileno(), 0, 0)
        os.replace(temporary, PENDING)
        sync_directory(STATE)
    finally:
        remove(temporary)


def ensure_swap_pending(reason, busy_retry=False, completed_failed=False):
    """Persist a root-only durable swap-in-progress marker before capability edits."""
    fd, temporary = tempfile.mkstemp(prefix='.swap-pending-', dir=STATE)
    try:
        with os.fdopen(fd, 'w') as handle:
            handle.write(reason + '\n')
            if busy_retry:
                handle.write('busy_retry=1\n')
            if completed_failed:
                handle.write('completed_failed=1\n')
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), 0o600)
            os.fchown(handle.fileno(), 0, 0)
        os.replace(temporary, SWAP_PENDING)
        sync_directory(STATE)
    finally:
        remove(temporary)


def clear_swap_pending():
    remove(SWAP_PENDING)
    sync_directory(STATE)


def valid_swap_pending():
    try:
        info = os.lstat(SWAP_PENDING)
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_nlink != 1:
        raise RuntimeError('Unsafe hardware-swap pending marker')
    if os.geteuid() == 0 and (info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600):
        raise RuntimeError('Unsafe hardware-swap pending marker metadata')
    return True


def clear_capability():
    for name in ('BRIDGE_GLOBAL_V1_READY', 'BRIDGE_GLOBAL_V11_READY', 'BRIDGE_MULTI_ALGO_V2_READY'):
        remove(FW + '/' + name)
    sync_directory(FW)


def clear_identity():
    remove(ETC + '/bkb-firmware-identity.json')
    sync_directory(ETC)


def _valid_hw_id(value):
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    if len(cleaned) < 8 or len(cleaned) > 64:
        return None
    if any(c not in '0123456789abcdef' for c in cleaned):
        return None
    if all(c == '0' for c in cleaned):
        return None
    return cleaned


def read_controller_id():
    """Return the hardware-burned controller ID (sunxi_chipid or CPU Serial), or None."""
    for path, field in ((SUNXI_INFO, 'sunxi_chipid'), (CPUINFO, 'serial')):
        try:
            with open(path, 'r') as handle:
                for line in handle:
                    if ':' not in line:
                        continue
                    key, raw = line.split(':', 1)
                    if key.strip().lower() == field:
                        cid = _valid_hw_id(raw)
                        if cid:
                            return cid
        except OSError:
            continue
    return None


def read_uptime_seconds():
    try:
        with open('/proc/uptime', 'r') as handle:
            first = handle.read().strip().split()[0]
            val = float(first)
            return val if val >= 0.0 else None
    except (OSError, ValueError, IndexError):
        return None


def write_boot_status(reason, phase, started_at, started_uptime=None):
    payload = {
        'checking': True,
        'reason': reason,
        'phase': phase,
        'started_at': int(started_at),
        'pid': os.getpid(),
    }
    if started_uptime is not None:
        payload['started_uptime'] = round(float(started_uptime), 2)
    write_json(BOOT_STATUS, payload, 0o640)


def clear_boot_status():
    remove(BOOT_STATUS)


def mark_boot_done(outcome_label='done', ok=False):
    """Record in volatile /run that automatic boot verification finished this boot."""
    try:
        write_json(BOOT_DONE, {'done': True, 'ok': bool(ok), 'at': int(time.time()), 'status': outcome_label}, 0o640)
    except (OSError, ValueError, RuntimeError):
        pass


def _boot_verified_ok_this_boot():
    try:
        meta = read_json(BOOT_DONE, max_bytes=4096)
        return isinstance(meta, dict) and meta.get('done') is True and meta.get('ok') is True
    except (OSError, ValueError, RuntimeError):
        return False


def _has_mixed_board_assignments(assignments, saved):
    if not isinstance(assignments, dict):
        raise ValueError('Board assignments must be a JSON object')
    if not isinstance(saved, dict):
        raise ValueError('Saved pool catalog must be a JSON object')
    pool_algos = {}
    if isinstance(saved.get('categories'), list):
        for cat in saved['categories']:
            if not isinstance(cat, dict):
                continue
            raw_cat = cat.get('algo')
            cat_text = raw_cat.strip().lower() if isinstance(raw_cat, str) else ''
            cat_has_algo = (raw_cat is not None and (not isinstance(raw_cat, str) or bool(cat_text)))
            pools = cat.get('pools')
            if not isinstance(pools, list):
                continue
            for pool in pools:
                if not isinstance(pool, dict) or not pool.get('id'):
                    continue
                raw_pool = pool.get('algo')
                pool_invalid = False
                resolved = 'blake256r8'
                if raw_pool is not None:
                    if not isinstance(raw_pool, str):
                        pool_invalid = True
                    else:
                        p_norm = raw_pool.strip().lower()
                        if p_norm:
                            if p_norm in CANONICAL_ALGOS:
                                resolved = CANONICAL_ALGOS[p_norm]
                            else:
                                pool_invalid = True
                if pool_invalid:
                    pool_algos[str(pool['id'])] = None
                elif cat_has_algo:
                    pool_algos[str(pool['id'])] = CANONICAL_ALGOS.get(cat_text) if isinstance(raw_cat, str) else None
                else:
                    pool_algos[str(pool['id'])] = resolved
    algos = set()
    has_invalid = False
    for bid in ('0', '1', '2'):
        slot = assignments.get(bid)
        primary = None
        if slot is None:
            continue
        if isinstance(slot, dict):
            raw_p = slot.get('primary')
            if raw_p is not None and not isinstance(raw_p, str):
                raise ValueError('Invalid board primary assignment type for board ' + bid)
            if isinstance(raw_p, str) and raw_p:
                primary = raw_p
        elif isinstance(slot, str):
            if slot:
                primary = slot
        else:
            raise ValueError('Invalid board assignment slot type for board ' + bid)
        if primary:
            if primary not in pool_algos or pool_algos[primary] is None:
                has_invalid = True
            else:
                algos.add(pool_algos[primary])
    return len(algos) > 1 or has_invalid


def _acquire_pool_lock(timeout_sec=2.0):
    lock_dir = os.path.dirname(POOL_LOCK)
    if not lock_dir or os.path.islink(lock_dir) or not os.path.isdir(lock_dir):
        raise RuntimeError('pool settings lock directory unavailable')
    lflags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    lock_fd = os.open(POOL_LOCK, lflags, 0o660)
    try:
        linfo = os.fstat(lock_fd)
        if not stat.S_ISREG(linfo.st_mode) or linfo.st_nlink != 1:
            raise RuntimeError('unsafe pool settings lock file')
        if os.geteuid() == 0:
            os.fchmod(lock_fd, 0o660)
            os.fchown(lock_fd, 0, 33)
        deadline = time.monotonic() + timeout_sec
        while True:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return lock_fd
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    except Exception:
        try:
            os.close(lock_fd)
        except OSError:
            pass
        raise


def clear_mixed_assignments_if_needed(log, pool_lock_held=False):
    """Clear conflicting mixed-algo board assignments when downgrading off V2.

    Returns 'unchanged', 'cleared', or 'error'. Always requires a valid
    exclusive pool lock before reading or modifying board-assignments.json.
    """
    assign_path = ETC + '/board-assignments.json'
    pools_path = ETC + '/saved-pools.json'
    if not os.path.lexists(assign_path):
        return 'unchanged'
    lock_fd = None
    try:
        if not pool_lock_held:
            try:
                lock_fd = _acquire_pool_lock(timeout_sec=2.0)
            except BlockingIOError:
                if log is not None:
                    log.write('ERROR: timed out waiting for pool settings lock.\n')
                return 'error'
            except (OSError, RuntimeError) as exc:
                if log is not None:
                    log.write('ERROR: ' + str(exc) + '.\n')
                return 'error'
        if not os.path.lexists(assign_path):
            return 'unchanged'
        assignments = read_json(assign_path)
        saved = read_json(pools_path) if os.path.lexists(pools_path) else {'categories': []}
        if not _has_mixed_board_assignments(assignments, saved):
            return 'unchanged'
        write_json(assign_path, {
            '0': {'primary': None, 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        }, 0o664)
        if log is not None:
            log.write('Cleared mixed-algorithm board assignments for non-V2 bridge.\n')
        return 'cleared'
    except (OSError, ValueError, RuntimeError) as exc:
        if log is not None:
            log.write('ERROR: mixed-assignment cleanup failed: ' + str(exc) + '\n')
        return 'error'
    finally:
        if lock_fd is not None:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(lock_fd)
            except OSError:
                pass


def validate_secure_dir(path):
    if os.path.islink(path) or not os.path.isdir(path):
        raise RuntimeError('Unsafe privileged state directory: ' + path)
    if os.geteuid() == 0:
        info = os.stat(path)
        if info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022:
            raise RuntimeError('Privileged state directory is writable by non-root: ' + path)


def valid_pending():
    try:
        info = os.lstat(PENDING)
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
        return False
    return os.geteuid() != 0 or (info.st_uid == 0 and stat.S_IMODE(info.st_mode) & 0o022 == 0)


def recovery_hold_present():
    try:
        info = os.lstat(RECOVERY_REQUIRED)
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
        raise RuntimeError('Unsafe firmware recovery marker')
    if info.st_nlink != 1:
        raise RuntimeError('Unsafe firmware recovery marker link count')
    if os.geteuid() == 0 and (info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600):
        raise RuntimeError('Unsafe firmware recovery marker metadata')
    return True


def open_firstboot_log():
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(LOG, flags, 0o640)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or (os.geteuid() == 0 and info.st_uid != 0):
        os.close(fd)
        raise RuntimeError('Unsafe first-boot log')
    os.fchmod(fd, 0o640)
    os.fchown(fd, 0, 33)
    return os.fdopen(fd, 'a')


def mark_custom_capability(digest):
    targets = [FW + '/BRIDGE_GLOBAL_V1_READY']
    if digest in MULTI_ALGO_IMAGES:
        targets.append(FW + '/BRIDGE_MULTI_ALGO_V2_READY')
    for path in targets:
        fd, temporary = tempfile.mkstemp(prefix='.firstboot-', dir=FW)
        try:
            with os.fdopen(fd, 'w') as handle:
                handle.write('bridge_firmware=' + CUSTOM_IMAGES[digest] + '\nchip_md5=' + digest + '\n')
                handle.flush()
                os.fsync(handle.fileno())
                os.fchmod(handle.fileno(), 0o644)
            os.replace(temporary, path)
        finally:
            remove(temporary)
    sync_directory(FW)


def run_command(command, timeout, output, extra_env=None):
    env = os.environ.copy()
    env['BKB_DEFER_MINER_RESTART'] = '1'
    if extra_env:
        env.update(extra_env)
    child = subprocess.Popen(command, env=env, stdout=output,
                             stderr=subprocess.STDOUT, start_new_session=True)
    try:
        return child.wait(timeout=timeout)
    finally:
        if child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=2)


def bridge_running():
    try:
        output = subprocess.check_output(['lsusb', '-d', '0483:5740'],
            stderr=subprocess.STDOUT, universal_newlines=True, timeout=3)
        return '0483:5740' in output
    except (OSError, subprocess.SubprocessError):
        return False


def restore_bridge(log):
    try:
        rc = run_command(['/usr/bin/python', FW + '/dfu_flash.py', 'restore-gpio'], 12, log)
        return rc == 0 and bridge_running()
    except (OSError, subprocess.SubprocessError):
        return False


def _meta_owned_by_foreign_job(expected_job_id):
    meta_path = RUN + '/bkb-firmware-meta.env'
    if not os.path.lexists(meta_path):
        return False
    try:
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        fd = os.open(meta_path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return True
            with os.fdopen(fd, 'r') as handle:
                fd = -1
                meta_text = handle.read(4096)
        finally:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if 'job_id=' not in meta_text:
            return False
        if not expected_job_id:
            return True
        return ('job_id=' + expected_job_id) not in meta_text
    except OSError:
        return True


def verify_chip(log, job_id=None):
    # Reuse the guarded double-read path. The launcher lock, start lock, and
    # boot ordering keep mining and manual firmware jobs excluded until
    # identity and settings have both been saved.
    if recovery_hold_present():
        raise RecoveryError('Bridge recovery hold prevents identity read')
    if not job_id:
        job_id = 'firstboot-%d-%d' % (os.getpid(), int(time.time()))
    for name in ('result.env', 'result-applied', 'abort', 'meta.env', 'phase'):
        remove(RUN + '/bkb-firmware-' + name)
    progress = RUN + '/bkb-firmware-progress.log'
    try:
        rc = run_command([WRAPPER, 'run-job', 'verify'], 110, log, extra_env={'BKB_JOB_ID': job_id})
        with open(RUN + '/bkb-firmware-result.env') as handle:
            result = dict(line.strip().split('=', 1) for line in handle if '=' in line)
        if rc != 0 or result.get('ok') != '1' or result.get('op') != 'verify':
            raise RuntimeError('Bridge firmware read did not verify')
        if not bridge_running():
            raise RuntimeError('Bridge did not return to normal mode')
        digest = result.get('chip_md5', '')
        if len(digest) != 32 or any(c not in '0123456789abcdef' for c in digest):
            raise RuntimeError('Invalid firmware identity result')
        return digest
    except Exception:
        # A timed-out read may have been killed while BOOT0 was asserted.
        # This only restores GPIO/application mode, never flash contents.
        if not restore_bridge(log):
            raise RecoveryError('Bridge recovery could not confirm normal mode')
        raise
    finally:
        if os.path.exists(progress):
            with open(progress) as handle:
                log.write(handle.read())
        # Only remove shared firmware worker files when no other job took ownership.
        if not _meta_owned_by_foreign_job(job_id):
            for name in ('bkb-firmware.lock', 'bkb-firmware.pid', 'bkb-firmware-abort'):
                remove(RUN + '/' + name)


def default_clock_options(options):
    if not isinstance(options, list) or any(not isinstance(item, dict) or
                                           'key' not in item for item in options):
        raise ValueError('Invalid miner options')
    clean = [item for item in options if item['key'] not in CLOCK_KEYS + ('baikal-options',)]
    clean.append({'key': 'baikal-options', 'value': '400:40:55'})
    return clean


def _acquire_start_lock():
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(START_LOCK, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError('Unsafe firmware start lock')
        if os.geteuid() == 0:
            os.fchmod(fd, 0o600)
            os.fchown(fd, 0, 0)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _acquire_apply_lock(timeout=5.0):
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(APPLY_LOCK, flags, 0o660)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError('Unsafe firmware apply lock')
        if os.geteuid() == 0:
            os.fchmod(fd, 0o660)
            os.fchown(fd, 0, 33)
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _has_cached_custom_capability():
    for name in ('BRIDGE_GLOBAL_V1_READY', 'BRIDGE_GLOBAL_V11_READY', 'BRIDGE_MULTI_ALGO_V2_READY'):
        if os.path.lexists(FW + '/' + name):
            return True
    return False


def _has_zero_byte_emergency_marker():
    for name in ('BRIDGE_GLOBAL_V1_READY', 'BRIDGE_GLOBAL_V11_READY', 'BRIDGE_MULTI_ALGO_V2_READY'):
        mpath = FW + '/' + name
        try:
            st = os.lstat(mpath)
            if not stat.S_ISREG(st.st_mode) or st.st_size == 0:
                return True
        except OSError:
            pass
    return False


def _emergency_hold_active():
    if os.path.lexists(EMERGENCY_HOLD):
        return True
    try:
        info = os.lstat(PHASE)
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 256:
            with open(PHASE, 'r') as handle:
                if handle.readline().strip() == 'hold-failed':
                    return True
    except OSError:
        pass
    return False


def _write_emergency_hold(reason):
    try:
        validate_secure_dir(RUN)
        fd, temporary = tempfile.mkstemp(prefix='.emergency-hold-', dir=RUN)
        try:
            with os.fdopen(fd, 'w') as handle:
                handle.write('hold_failed=1\nreason=%s\n' % reason)
                handle.flush()
                os.fchmod(handle.fileno(), 0o640)
                if os.geteuid() == 0:
                    os.fchown(handle.fileno(), 0, 33)
            os.replace(temporary, EMERGENCY_HOLD)
        finally:
            remove(temporary)
    except (OSError, RuntimeError):
        pass


def determine_reconcile_reason():
    """Pure read-only decision: returns (reason, preserve_pending, current_controller, cleanup_pending)."""
    current_controller = read_controller_id()
    if _emergency_hold_active():
        return ('hardware_swap', False, current_controller, False)
    if valid_swap_pending():
        return ('hardware_swap', False, current_controller, False)
    if _has_zero_byte_emergency_marker():
        return ('hardware_swap', False, current_controller, False)
    if os.path.lexists(RESULT):
        saved = None
        try:
            saved = read_json(RESULT)
        except (OSError, ValueError, RuntimeError):
            saved = None
        if not isinstance(saved, dict):
            return ('hardware_swap', False, current_controller, False)
        if saved.get('recovery_required'):
            saved_controller = _valid_hw_id(saved.get('controller_id'))
            if (saved.get('reason') == 'hardware_swap' or not current_controller or
                    not saved_controller or saved_controller != current_controller):
                return ('hardware_swap', True, current_controller, False)
            return ('firstboot', True, current_controller, False)
        saved_controller = _valid_hw_id(saved.get('controller_id'))
        if current_controller and saved_controller and saved_controller == current_controller:
            if (saved.get('ok') is True or
                    (saved.get('reason') != 'hardware_swap' and
                     not saved.get('mixed_cleanup_error') and
                     not saved.get('reset_failed') and
                     not _has_cached_custom_capability())):
                return (None, False, current_controller, os.path.exists(PENDING))
            return ('hardware_swap', False, current_controller, False)
        if not current_controller and not saved_controller:
            if saved.get('ok') is True and _boot_verified_ok_this_boot():
                # Verified successfully on THIS boot in a hardware-ID-less environment;
                # volatile BOOT_DONE clears on reboot so next boot re-verifies.
                return (None, False, current_controller, os.path.exists(PENDING))
            if (saved.get('ok') is False and saved.get('reason') == 'firstboot' and
                    not saved.get('recovery_required') and not saved.get('mixed_cleanup_error') and
                    not saved.get('reset_failed') and
                    not _has_cached_custom_capability()):
                return (None, False, current_controller, os.path.exists(PENDING))
        return ('hardware_swap', False, current_controller, False)
    if valid_pending():
        return ('firstboot', False, current_controller, False)
    if _has_cached_custom_capability():
        return ('hardware_swap', False, current_controller, False)
    return (None, False, current_controller, False)


def check_required():
    """Read-only launch guard used by miner-start.sh / miner-restart.sh under LAUNCH_LOCK."""
    try:
        if recovery_hold_present():
            print('recovery_required')
            return 2
        if _emergency_hold_active():
            print('emergency_hold')
            return 2
        if os.path.lexists(ACTIVE):
            print('active')
            return 2
        reason, _, _, _ = determine_reconcile_reason()
        if reason is not None:
            print(reason)
            return 2
        return 0
    except Exception as exc:
        print('check_error: ' + str(exc))
        return 2


def reconcile(verifier=verify_chip):
    validate_secure_dir(RUN)
    validate_secure_dir(os.path.dirname(LOG))
    validate_secure_dir(os.path.dirname(RESULT))
    # Never undo the boot service's DFU hold. A user flash interrupted on the
    # first boot can coexist with the factory pending marker; only a later
    # read-back-verified recovery flash may clear this persistent gate.
    if recovery_hold_present():
        ensure_pending('bridge recovery required before first-boot identity read')
        print('Bridge recovery required; first-boot identity read deferred')
        return 1
    # A previous boot may have died with the bridge outside application mode.
    # Recover that state before considering a new identity read.
    if os.path.exists(ACTIVE):
        return recover()
    reason, preserve_pending, current_controller, cleanup_pending = determine_reconcile_reason()
    if reason is None:
        if cleanup_pending and os.path.exists(PENDING):
            remove(PENDING)
            sync_directory(STATE)
        return 0
    # Strict global lock order: POOL_LOCK -> LAUNCH_LOCK -> START_LOCK -> APPLY_LOCK.
    # Holding POOL_LOCK across reconciliation eliminates both lock-order inversion
    # against PHP and concurrent scripta.conf/options/assignment races.
    pool_lock_fd = None
    try:
        pool_lock_fd = _acquire_pool_lock(timeout_sec=2.0)
    except (BlockingIOError, OSError, RuntimeError):
        return skip_busy('Pool settings busy', reason=reason, preserve_pending=preserve_pending,
                         controller_id=current_controller)
    try:
        with open(LAUNCH_LOCK, 'a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return skip_busy('Miner launcher busy', reason=reason, preserve_pending=preserve_pending,
                                 controller_id=current_controller)
            start_lock_fd = None
            try:
                start_lock_fd = _acquire_start_lock()
            except BlockingIOError:
                return skip_busy('Firmware operation active', reason=reason, preserve_pending=preserve_pending,
                                 controller_id=current_controller)
            try:
                if os.path.exists(RUN + '/bkb-firmware.lock'):
                    return skip_busy('Firmware operation active', reason=reason, preserve_pending=preserve_pending,
                                     controller_id=current_controller)
                apply_lock_fd = None
                try:
                    apply_lock_fd = _acquire_apply_lock()
                except BlockingIOError:
                    return skip_busy('Firmware result apply active', reason=reason, preserve_pending=preserve_pending,
                                     controller_id=current_controller)
                try:
                    return reconcile_locked(verifier, reason=reason, controller_id=current_controller,
                                            pool_lock_held=True)
                finally:
                    if apply_lock_fd is not None:
                        try:
                            fcntl.flock(apply_lock_fd, fcntl.LOCK_UN)
                        except OSError:
                            pass
                        try:
                            os.close(apply_lock_fd)
                        except OSError:
                            pass
            finally:
                if start_lock_fd is not None:
                    try:
                        fcntl.flock(start_lock_fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        os.close(start_lock_fd)
                    except OSError:
                        pass
    finally:
        if pool_lock_fd is not None:
            try:
                fcntl.flock(pool_lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(pool_lock_fd)
            except OSError:
                pass


def skip_busy(reason_msg, reason='firstboot', preserve_pending=False, controller_id=None):
    # Never disturb an active miner launch or firmware job.
    # For hardware swaps, keep the swap durably pending with a one-shot busy
    # retry flag without binding the new controller_id.
    if reason == 'hardware_swap':
        ensure_swap_pending(reason_msg + '; hardware swap check deferred', busy_retry=True)
        print(reason_msg + '; hardware swap check deferred')
        return 1
    if preserve_pending:
        print(reason_msg + '; recovery check deferred')
        return 1
    outcome = {'at': int(time.time()), 'ok': False, 'identity': 'UNKNOWN',
               'reason': reason,
               'error': reason_msg + '; automatic first-boot check skipped'}
    if controller_id and not _has_cached_custom_capability():
        outcome['controller_id'] = controller_id
    write_json(RESULT, outcome, 0o640)
    remove(PENDING)
    sync_directory(STATE)
    print(reason_msg + '; automatic first-boot check skipped')
    return 1


def _reset_options_fail_closed(options_path):
    try:
        write_json(options_path, default_clock_options(read_json(options_path)))
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def _reset_clock_rules_base_if_present(rules_path):
    """Reset persisted Clock Rules restoration baseline on hardware swap while
    preserving intentional category and pool rule definitions."""
    if not os.path.lexists(rules_path):
        return True
    rules = read_json(rules_path)
    if not isinstance(rules, dict):
        raise ValueError('Invalid clock-rules.json')
    if 'base_indices' in rules or 'base_experimental' in rules:
        updated = dict(rules)
        updated['base_indices'] = [30, 30, 30]
        updated['base_experimental'] = False
        write_json(rules_path, updated)
    return True


def _reset_clock_rules_base_fail_closed(rules_path):
    try:
        return _reset_clock_rules_base_if_present(rules_path)
    except (OSError, ValueError, RuntimeError):
        return False


def reconcile_locked(verifier, reason='firstboot', controller_id=None, pool_lock_held=False):
    settings_path = ETC + '/scripta.conf'
    options_path = ETC + '/miner.options.json'
    started_at = int(time.time())
    started_uptime = read_uptime_seconds()
    job_id = 'firstboot-%d-%d' % (os.getpid(), started_at)
    outcome = {'at': started_at, 'ok': False, 'identity': 'UNKNOWN',
               'adjustable_clocks': False, 'reason': reason}
    settings = None
    if reason == 'hardware_swap':
        # Durably record the swap before mutating capabilities (consuming any
        # busy_retry marker so a persistent hardware failure never cron-loops DFU).
        # If durable swap persistence itself fails, fail closed immediately:
        # drop cached custom capabilities and publish the non-expiring emergency hold.
        try:
            ensure_swap_pending('hardware swap reconciliation in progress', busy_retry=False)
        except Exception:
            # Publish non-expiring emergency hold FIRST so secondary filesystem
            # errors during cleanup can never skip the launch guard.
            _write_emergency_hold('hardware swap marker persistence failed')
            # Guarantee a durable reboot trigger:
            # 1) Truncate or create 0-byte regular RESULT (O_RDWR avoids FIFO
            #    blocking) and require BOTH file fsync and dir sync before
            #    counting RESULT as a durable reboot trigger.
            # 2) Otherwise keep at least one BRIDGE_* marker (preferring a
            #    durably truncated 0-byte marker; never deleting the last
            #    existing marker even on truncation or fsync failure).
            res_durable_trigger = False
            try:
                if not os.path.islink(RESULT):
                    rfd = os.open(RESULT, os.O_RDWR | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o640)
                    try:
                        rst = os.fstat(rfd)
                        if stat.S_ISREG(rst.st_mode):
                            os.fchmod(rfd, 0o640)
                            if os.geteuid() == 0:
                                os.fchown(rfd, 0, 33)
                            os.fsync(rfd)
                            res_durable_trigger = True
                    finally:
                        os.close(rfd)
                    if res_durable_trigger:
                        sync_directory(STATE)
            except Exception:
                res_durable_trigger = False
            # Because ensure_swap_pending() just failed (possibly after rename
            # but before parent-directory fsync) and ordinary PENDING is ignored
            # when a matching result.json exists, NEVER count SWAP_PENDING or
            # PENDING here; only a durably truncated+fsynced RESULT or a
            # previously established RECOVERY_REQUIRED authorizes deleting all
            # BRIDGE_* markers.
            has_durable_trigger = (res_durable_trigger or recovery_hold_present())
            if has_durable_trigger:
                try:
                    clear_capability()
                except Exception:
                    pass
            else:
                marker_paths = [FW + '/' + name for name in ('BRIDGE_GLOBAL_V1_READY', 'BRIDGE_MULTI_ALGO_V2_READY', 'BRIDGE_GLOBAL_V11_READY')]
                existing_markers = [p for p in marker_paths if os.path.lexists(p)]
                kept_marker = None
                for mpath in existing_markers:
                    try:
                        st = os.lstat(mpath)
                        if stat.S_ISREG(st.st_mode):
                            mfd = os.open(mpath, os.O_RDWR | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0))
                            try:
                                os.fsync(mfd)
                            finally:
                                os.close(mfd)
                            kept_marker = mpath
                            break
                    except Exception:
                        pass
                if kept_marker is None and existing_markers:
                    for mpath in existing_markers:
                        try:
                            st = os.lstat(mpath)
                            if stat.S_ISREG(st.st_mode) and st.st_size == 0:
                                kept_marker = mpath
                                break
                        except OSError:
                            pass
                    if kept_marker is None:
                        kept_marker = existing_markers[-1]
                for mpath in existing_markers:
                    if mpath == kept_marker:
                        continue
                    try:
                        remove(mpath)
                    except Exception:
                        pass
                try:
                    sync_directory(FW)
                except Exception:
                    pass
            try:
                clear_identity()
            except Exception:
                pass
            _reset_options_fail_closed(options_path)
            _reset_clock_rules_base_fail_closed(ETC + '/clock-rules.json')
            try:
                cur_settings = filter_approved_settings(read_json(settings_path))
                cur_settings['userAdjustableClocks'] = False
                write_json(settings_path, cur_settings)
            except (OSError, ValueError, RuntimeError):
                pass
            try:
                clear_mixed_assignments_if_needed(None, pool_lock_held=pool_lock_held)
            except Exception:
                pass
            raise
    write_json(ACTIVE, {'pid': os.getpid(), 'job_id': job_id, 'reason': reason,
                        'controller_id': controller_id}, 0o640)
    remove(RUN + '/bkb-firmware-progress.log')
    write_boot_status(reason, 'starting', started_at, started_uptime)
    try:
        with open_firstboot_log() as log:
            if reason == 'hardware_swap':
                log.write('Hardware swap detected; bridge check: read only\n')
            else:
                log.write('First-boot bridge check: read only\n')
            try:
                clear_capability()
                clear_identity()
                settings = filter_approved_settings(read_json(settings_path))
                settings['userAdjustableClocks'] = False
                write_json(settings_path, settings)
                write_json(options_path, default_clock_options(read_json(options_path)))
                if reason == 'hardware_swap':
                    _reset_clock_rules_base_if_present(ETC + '/clock-rules.json')
                write_boot_status(reason, 'reading', started_at, started_uptime)
                if verifier is verify_chip:
                    digest = verify_chip(log, job_id=job_id)
                else:
                    digest = verifier(log)
                identity = CUSTOM_IMAGES.get(digest, 'STOCK' if digest == STOCK_MD5 else 'UNKNOWN')
                record = {'identity': identity, 'chip_md5': digest, 'at': int(time.time())}
                outcome.update(identity=identity, chip_md5=digest)
                if identity == 'UNKNOWN':
                    raise RuntimeError('Unrecognized bridge firmware; adjustable clocks remain disabled')
                if digest in CUSTOM_IMAGES and (os.path.islink(FW + '/ENCODER_READY') or not os.path.isfile(FW + '/ENCODER_READY')):
                    raise RuntimeError('Clock encoder is not ready; adjustable clocks remain disabled')
                write_boot_status(reason, 'applying', started_at, started_uptime)
                if digest not in MULTI_ALGO_IMAGES:
                    mixed_state = clear_mixed_assignments_if_needed(log, pool_lock_held=pool_lock_held)
                    if mixed_state == 'error':
                        outcome['mixed_cleanup_error'] = True
                        raise RuntimeError('Could not clear mixed-algorithm board assignments')
                    if mixed_state == 'cleared':
                        outcome['mixed_cleared'] = True
                write_json(ETC + '/bkb-firmware-identity.json', record)
                if digest in CUSTOM_IMAGES:
                    mark_custom_capability(digest)
                settings['userAdjustableClocks'] = digest in CUSTOM_IMAGES
                write_json(settings_path, settings)
                if controller_id:
                    outcome['controller_id'] = controller_id
                outcome.update(ok=True, adjustable_clocks=settings['userAdjustableClocks'])
            except Exception as exc:
                outcome['error'] = str(exc)
                outcome['recovery_required'] = isinstance(exc, RecoveryError)
                clear_capability()
                clear_identity()
                options_reset = _reset_options_fail_closed(options_path)
                rules_reset = True
                if reason == 'hardware_swap':
                    rules_reset = _reset_clock_rules_base_fail_closed(ETC + '/clock-rules.json')
                    mixed_state = clear_mixed_assignments_if_needed(log, pool_lock_held=pool_lock_held)
                    if mixed_state == 'cleared':
                        outcome['mixed_cleared'] = True
                    elif mixed_state == 'error':
                        outcome['mixed_cleanup_error'] = True
                settings_reset = False
                if isinstance(settings, dict):
                    settings['userAdjustableClocks'] = False
                    try:
                        write_json(settings_path, settings)
                        settings_reset = True
                    except (OSError, ValueError, RuntimeError):
                        pass
                if not (options_reset and settings_reset and rules_reset):
                    outcome['reset_failed'] = True
                # Bind controller_id on non-swap initial firstboot only when
                # fail-closed clock/settings reset succeeded; never bind on a
                # failed hardware swap so verification is never silently skipped.
                if reason != 'hardware_swap' and controller_id and options_reset and settings_reset and rules_reset:
                    outcome['controller_id'] = controller_id
            log.write(json.dumps(outcome, sort_keys=True) + '\n')
            log.flush()
            os.fsync(log.fileno())
        write_json(RESULT, outcome, 0o640)
        # The first-boot result has already been applied. Do not let a later web
        # poll reapply the verification result over the user's saved choices.
        applied = RUN + '/bkb-firmware-result-applied'
        fd = os.open(applied, os.O_WRONLY | os.O_CREAT | os.O_TRUNC |
                     getattr(os, 'O_NOFOLLOW', 0), 0o660)
        with os.fdopen(fd, 'w') as handle:
            handle.write('first-boot\n')
            handle.flush()
            os.fsync(handle.fileno())
            os.fchmod(handle.fileno(), 0o660)
            os.fchown(handle.fileno(), 0, 33)
        if outcome.get('recovery_required'):
            ensure_pending('bridge recovery required')
            mark_boot_done('recovery_required')
        elif reason == 'hardware_swap' and not outcome.get('ok'):
            # Keep hardware-swap.pending (completed_failed=1, no busy_retry) until
            # next boot or manual Verify/Flash establishes the bridge cleanly.
            ensure_swap_pending('hardware swap check failed; verification still required',
                                busy_retry=False, completed_failed=True)
            remove(PENDING)
            sync_directory(STATE)
            remove(ACTIVE)
            mark_boot_done('swap_failed')
        elif outcome.get('mixed_cleanup_error'):
            ensure_swap_pending('mixed-algorithm board assignment cleanup failed',
                                busy_retry=False, completed_failed=True)
            remove(PENDING)
            sync_directory(STATE)
            remove(ACTIVE)
            mark_boot_done('mixed_cleanup_error')
        else:
            remove(PENDING)
            sync_directory(STATE)
            clear_swap_pending()
            if outcome.get('ok') is True:
                remove(EMERGENCY_HOLD)
            remove(ACTIVE)
            mark_boot_done('ok' if outcome.get('ok') else 'failed', ok=bool(outcome.get('ok')))
        print(json.dumps(outcome, sort_keys=True))
        return 0 if outcome['ok'] else 1
    finally:
        clear_boot_status()


def recover():
    if recovery_hold_present():
        clear_boot_status()
        ensure_pending('bridge recovery required before first-boot cleanup')
        print('Bridge recovery required; first-boot GPIO restore suppressed')
        return 1
    if not os.path.exists(ACTIVE):
        clear_boot_status()
        return 0
    validate_secure_dir(RUN)
    validate_secure_dir(os.path.dirname(LOG))
    validate_secure_dir(os.path.dirname(RESULT))
    # Strict global lock order: POOL_LOCK -> LAUNCH_LOCK -> START_LOCK -> APPLY_LOCK.
    pool_lock_fd = None
    try:
        pool_lock_fd = _acquire_pool_lock(timeout_sec=2.0)
    except (BlockingIOError, OSError, RuntimeError):
        print('Pool settings busy; first-boot recovery deferred')
        return 1
    try:
        with open(LAUNCH_LOCK, 'a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print('Miner launcher busy; first-boot recovery deferred')
                return 1
            start_lock_fd = None
            try:
                start_lock_fd = _acquire_start_lock()
            except BlockingIOError:
                print('Firmware operation active; first-boot recovery deferred')
                return 1
            apply_lock_fd = None
            try:
                try:
                    apply_lock_fd = _acquire_apply_lock()
                except BlockingIOError:
                    print('Firmware result apply active; first-boot recovery deferred')
                    return 1
                active_meta = {}
                active_meta_valid = False
                try:
                    parsed_active = read_json(ACTIVE)
                    if (isinstance(parsed_active, dict) and
                            parsed_active.get('reason') in ('firstboot', 'hardware_swap') and
                            isinstance(parsed_active.get('job_id'), str) and
                            bool(parsed_active.get('job_id'))):
                        active_meta = parsed_active
                        active_meta_valid = True
                except (OSError, ValueError, RuntimeError):
                    active_meta = {}
                active_job_id = active_meta.get('job_id') if isinstance(active_meta.get('job_id'), str) else None
                foreign_job = _meta_owned_by_foreign_job(active_job_id)
                if foreign_job and (os.path.exists(RUN + '/bkb-firmware.lock') or
                                    os.path.exists(RUN + '/bkb-firmware.pid')):
                    print('Foreign firmware operation active; first-boot recovery deferred')
                    return 1
                # Publish the live recovery process PID into ACTIVE so web guards see
                # an active process while recovery runs.
                try:
                    refreshed_active = dict(active_meta) if active_meta_valid else {'reason': 'hardware_swap'}
                    refreshed_active['pid'] = os.getpid()
                    write_json(ACTIVE, refreshed_active, 0o640)
                except (OSError, ValueError, RuntimeError):
                    pass
                with open_firstboot_log() as log:
                    restored = restore_bridge(log)
                mixed_error = False
                result_written = False
                swap_interrupted = True
                try:
                    has_swap_marker = False
                    try:
                        has_swap_marker = valid_swap_pending()
                    except RuntimeError:
                        has_swap_marker = True
                    swap_interrupted = ((not active_meta_valid) or
                                        active_meta.get('reason') == 'hardware_swap' or
                                        has_swap_marker)
                    if not os.path.exists(RESULT) or swap_interrupted:
                        clear_capability()
                        clear_identity()
                        options_reset = _reset_options_fail_closed(ETC + '/miner.options.json')
                        settings_reset = False
                        try:
                            settings = filter_approved_settings(read_json(ETC + '/scripta.conf'))
                            settings['userAdjustableClocks'] = False
                            write_json(ETC + '/scripta.conf', settings)
                            settings_reset = True
                        except (OSError, ValueError, RuntimeError):
                            pass
                        rules_reset = True
                        if swap_interrupted:
                            rules_reset = _reset_clock_rules_base_fail_closed(ETC + '/clock-rules.json')
                            if clear_mixed_assignments_if_needed(None, pool_lock_held=True) == 'error':
                                mixed_error = True
                        result = {'at': int(time.time()), 'ok': False,
                                  'identity': 'UNKNOWN', 'adjustable_clocks': False,
                                  'recovery_required': not restored,
                                  'reason': 'hardware_swap' if swap_interrupted else (active_meta.get('reason') or 'firstboot'),
                                  'error': 'First-boot firmware check interrupted'}
                        if mixed_error:
                            result['mixed_cleanup_error'] = True
                        if not (options_reset and settings_reset and rules_reset):
                            result['reset_failed'] = True
                        # Never bind controller_id for an interrupted hardware swap;
                        # only bind non-swap firstboot when fail-closed reset succeeded.
                        if not swap_interrupted and options_reset and settings_reset and rules_reset:
                            cid = _valid_hw_id(active_meta.get('controller_id')) or read_controller_id()
                            if cid:
                                result['controller_id'] = cid
                    else:
                        result = read_json(RESULT)
                        if not isinstance(result, dict):
                            raise ValueError('Invalid result.json')
                        result['recovery_required'] = not restored
                    # Commit the complete recovery record atomically in ONE durable write
                    # so a power cut cannot publish a controller-bound record without recovery_required.
                    write_json(RESULT, result, 0o640)
                    result_written = True
                except (OSError, ValueError, RuntimeError):
                    result_written = False
                finally:
                    clear_boot_status()
                    if not _meta_owned_by_foreign_job(active_job_id):
                        for name in ('bkb-firmware.lock', 'bkb-firmware.pid', 'bkb-firmware-abort',
                                     'bkb-firmware-result.env'):
                            remove(RUN + '/' + name)
                    finalize_ok = False
                    if restored and result_written:
                        try:
                            if swap_interrupted or mixed_error:
                                ensure_swap_pending('hardware swap check interrupted; verification still required',
                                                    busy_retry=False, completed_failed=True)
                            else:
                                clear_swap_pending()
                            remove(PENDING)
                            remove(ACTIVE)
                            sync_directory(STATE)
                            mark_boot_done('recovered')
                            finalize_ok = True
                        except Exception:
                            finalize_ok = False
                    if not finalize_ok:
                        if swap_interrupted or mixed_error or not result_written:
                            try:
                                ensure_swap_pending('hardware swap check interrupted; bridge recovery retry required',
                                                    busy_retry=False, completed_failed=True)
                            except Exception:
                                _write_emergency_hold('firstboot recovery swap marker persistence failed')
                        try:
                            ensure_pending('bridge recovery retry required')
                        except Exception:
                            _write_emergency_hold('firstboot recovery pending persistence failed')
                        mark_boot_done('recovery_failed')
                return 0 if finalize_ok else 1
            finally:
                if apply_lock_fd is not None:
                    try:
                        fcntl.flock(apply_lock_fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        os.close(apply_lock_fd)
                    except OSError:
                        pass
                if start_lock_fd is not None:
                    try:
                        fcntl.flock(start_lock_fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        os.close(start_lock_fd)
                    except OSError:
                        pass
    finally:
        if pool_lock_fd is not None:
            try:
                fcntl.flock(pool_lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(pool_lock_fd)
            except OSError:
                pass


def interrupted(signum, frame):
    raise RuntimeError('First-boot firmware check interrupted')


if __name__ == '__main__':
    if sys.argv[1:] == ['--check-required']:
        sys.exit(check_required())
    if os.geteuid() != 0:
        raise SystemExit('First-boot firmware check requires root')
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    sys.exit(recover() if sys.argv[1:] == ['--recover'] else reconcile())
