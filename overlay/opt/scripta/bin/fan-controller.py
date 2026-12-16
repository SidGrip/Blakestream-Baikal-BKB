#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
fan-controller.py - BK-B automatic fan controller.

When Settings -> Auto Fan Control is enabled, polls sgminer's live board
temperatures and queues a global fan target through sgminer. sgminer applies
the queued fan update from the Baikal polling path so the web/API thread never
performs synchronous USB fan writes. temp-watchdog.py remains the hard
over-temperature disable/recover layer.

Compatible with Python 2.7 and Python 3.
"""

from __future__ import print_function
import errno
import json
import math
import os
import socket
import sys
import tempfile
import time

try:
    string_types = (basestring,)
    integer_types = (int, long)
except NameError:
    string_types = (str,)
    integer_types = (int,)

EXPECTED_BOARD_IDS = frozenset((0, 1, 2))

ETC = '/opt/scripta/etc'
RUNTIME_DIR = '/run/blakestream-control'
MINER_RUNTIME_DIR = '/run/blakestream-miner'
SCRIPTA_CONF = os.path.join(ETC, 'scripta.conf')
MINER_OPTIONS = os.path.join(ETC, 'miner.options.json')
BOARD_ASSIGNMENTS = os.path.join(ETC, 'board-assignments.json')
RUNTIME_MINER_CONF = os.path.join(MINER_RUNTIME_DIR, 'scripta-runtime-miner.conf')
STATE = os.path.join(RUNTIME_DIR, 'fan-control-state.json')
LOCK = os.path.join(RUNTIME_DIR, 'fan-controller.lock')
DEFAULT_API_PORT = 4028
LIVE_FAN_API_ENABLED = True
LIVE_FAN_API_DISABLED_REASON = (
    'live fan PWM disabled; saved fan value applies on miner restart'
)

DEFAULTS = {
    'enabled': False,
    'min_fan': 40,
    'target_temp': 36.0,
    'mid_temp': None,
    'mid_fan': None,
    'full_temp': 50.0,
    'emergency_temp': 60.0,
    'step_percent': 5,
    'max_down_step': 10,
}
MANUAL_SAFETY_MARGIN = 5.0


def load_json(path, default):
    try:
        with open(path, 'r') as f:
            return json.load(f)
    except (IOError, ValueError):
        return default


def write_json_atomic(path, data):
    parent = os.path.dirname(path)
    if not parent or os.path.islink(parent) or not os.path.isdir(parent):
        raise IOError(errno.EPERM, 'unsafe control runtime directory')
    fd, tmp = tempfile.mkstemp(prefix='.fan-state.', dir=parent)
    try:
        with os.fdopen(fd, 'w') as f:
            fd = -1
            json.dump(data, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
            os.fchown(f.fileno(), 0, 33)
            os.fchmod(f.fileno(), 0o640)
        os.rename(tmp, path)
        tmp = None
    finally:
        if fd >= 0:
            os.close(fd)
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def is_finite_number(value):
    return not (math.isnan(value) or math.isinf(value))


def int_or_default(value, default):
    if isinstance(value, bool):
        return default
    try:
        parsed = float(value)
        if not is_finite_number(parsed):
            return default
        return int(parsed)
    except (TypeError, ValueError, OverflowError):
        return default


def float_or_default(value, default):
    if isinstance(value, bool):
        return default
    try:
        parsed = float(value)
        if not is_finite_number(parsed):
            return default
        return parsed
    except (TypeError, ValueError, OverflowError):
        return default


def clamp(value, low, high):
    return max(low, min(high, value))


def acquire_lock():
    if os.path.islink(RUNTIME_DIR) or not os.path.isdir(RUNTIME_DIR):
        raise IOError(errno.EPERM, 'unsafe control runtime directory')
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY |
                     getattr(os, 'O_NOFOLLOW', 0), 0o600)
        os.write(fd, str(os.getpid()).encode('ascii'))
        os.close(fd)
        return True
    except OSError as e:
        if e.errno == errno.EEXIST:
            try:
                if time.time() - os.path.getmtime(LOCK) > 120:
                    try:
                        with open(LOCK, 'r') as f:
                            old_pid = int(f.read().strip())
                        if old_pid != os.getpid():
                            try:
                                os.kill(old_pid, 0)
                                return False
                            except OSError as kill_error:
                                if kill_error.errno != errno.ESRCH:
                                    return False
                    except (IOError, ValueError):
                        pass
                    os.unlink(LOCK)
                    return acquire_lock()
            except OSError:
                pass
            return False
        raise


def release_lock():
    try:
        os.unlink(LOCK)
    except OSError:
        pass


def miner_option_value(options, key, default=''):
    if not isinstance(options, list):
        return default
    for opt in options:
        if isinstance(opt, dict) and opt.get('key') == key:
            return opt.get('value', default)
    return default


def parse_baikal_options(value):
    recover = 40
    cutoff = 55
    parts = str(value or '').split(':')
    if len(parts) >= 3:
        recover = int_or_default(parts[1], recover)
        cutoff = int_or_default(parts[2], cutoff)
    elif len(parts) >= 2 and str(value or ''):
        recover = int_or_default(parts[0], recover)
        cutoff = int_or_default(parts[1], cutoff)
    recover = clamp(recover, 1, 99)
    cutoff = clamp(cutoff, 1, 99)
    if recover >= cutoff:
        recover = 40
        cutoff = 55
    return recover, cutoff


def default_mid_temp(target, full):
    return target + ((full - target) / 2.0)


def default_mid_fan(min_fan):
    return clamp(75, min_fan, 100)


def normalize_midpoint(out, cfg):
    target = out['target_temp']
    full = out['full_temp']
    min_fan = out['min_fan']
    default_temp = default_mid_temp(target, full)
    mid_temp = float_or_default(cfg.get('userAutoFanMidTemp'), default_temp)

    # Keep the extra point inside the ramp. If the span is narrow, fall back to
    # the midpoint instead of creating a zero-width interpolation segment.
    low = target + 1.0
    high = full - 1.0
    if low <= high:
        mid_temp = clamp(mid_temp, low, high)
    else:
        mid_temp = max(20.0, default_temp)

    default_fan = default_mid_fan(min_fan)
    mid_fan = clamp(int_or_default(cfg.get('userAutoFanMidFan'), default_fan), min_fan, 100)

    out['mid_temp'] = mid_temp
    out['mid_fan'] = mid_fan
    return out


def load_applied_manual_fan(default_fan):
    runtime = load_json(RUNTIME_MINER_CONF, {})
    if isinstance(runtime, dict) and 'baikal-fan' in runtime:
        applied = int_or_default(runtime.get('baikal-fan'), None)
        if applied is not None:
            return clamp(applied, 40, 100)
    return clamp(int_or_default(default_fan, 70), 40, 100)


def load_applied_cutoff(default_cutoff):
    runtime = load_json(RUNTIME_MINER_CONF, {})
    if isinstance(runtime, dict) and 'baikal-options' in runtime:
        raw = runtime.get('baikal-options')
        if isinstance(raw, string_types) and raw.strip():
            _recover, applied_cutoff = parse_baikal_options(raw)
            return applied_cutoff
    return default_cutoff


def parse_board_id(raw_bid):
    if isinstance(raw_bid, bool):
        return None
    if isinstance(raw_bid, integer_types):
        return int(raw_bid)
    if isinstance(raw_bid, string_types):
        s = raw_bid.strip()
        if s and s.isdigit():
            return int(s)
    return None


def fallback_board_ids_from_state(state):
    temps = state.get('temps') if isinstance(state, dict) else None
    if isinstance(temps, dict):
        ids = []
        for k in temps.keys():
            bid = parse_board_id(k)
            if bid is not None and bid in EXPECTED_BOARD_IDS:
                ids.append(bid)
        if ids:
            return [min(ids)]
    return [0]


def load_config():
    cfg = load_json(SCRIPTA_CONF, {})
    options = load_json(MINER_OPTIONS, [])
    manual_fan = clamp(int_or_default(miner_option_value(options, 'baikal-fan', 70), 70), 40, 100)
    applied_manual_fan = load_applied_manual_fan(manual_fan)
    _recover, saved_cutoff = parse_baikal_options(miner_option_value(options, 'baikal-options', '400:40:55'))
    cutoff = load_applied_cutoff(saved_cutoff)

    out = DEFAULTS.copy()
    out['request_revision'] = cfg.get('userAutoFanRevision', '')
    out['requested_at'] = int_or_default(cfg.get('userAutoFanRequestedAt'), 0)
    out['enabled'] = bool(cfg.get('userAutoFan', False))
    out['min_fan'] = clamp(int_or_default(cfg.get('userAutoFanMin'), out['min_fan']), 20, 100)
    out['target_temp'] = clamp(float_or_default(cfg.get('userAutoFanTarget'), out['target_temp']), 20.0, 120.0)
    out['full_temp'] = float_or_default(cfg.get('userAutoFanFull'), out['full_temp'])
    out['emergency_temp'] = float_or_default(cfg.get('userAutoFanEmergency'), out['emergency_temp'])
    out['manual_fan'] = manual_fan
    out['applied_manual_fan'] = applied_manual_fan
    out['cutoff_temp'] = cutoff

    if out['full_temp'] <= out['target_temp']:
        out['full_temp'] = out['target_temp'] + 5.0
    # Do not wait past the configured Baikal cutoff before reaching full fan.
    if out['full_temp'] > cutoff:
        out['full_temp'] = float(cutoff)
    if out['full_temp'] <= out['target_temp']:
        out['target_temp'] = max(20.0, out['full_temp'] - 5.0)
    if out['emergency_temp'] <= out['full_temp']:
        out['emergency_temp'] = out['full_temp'] + 5.0
    out = normalize_midpoint(out, cfg)
    out['step_percent'] = clamp(int_or_default(cfg.get('userAutoFanStep'), out['step_percent']), 1, 25)
    out['max_down_step'] = clamp(int_or_default(cfg.get('userAutoFanMaxDownStep'), out['max_down_step']), 1, 25)
    return out


def call_api(command, parameter=None, timeout=4):
    payload = {'command': command}
    if parameter is not None:
        payload['parameter'] = parameter
    raw = json.dumps(payload).encode('ascii')
    s = None
    try:
        s = socket.socket()
        s.settimeout(timeout)
        s.connect(('127.0.0.1', DEFAULT_API_PORT))
        s.sendall(raw)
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
        return None, str(e)
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    text = data.decode('utf-8', 'replace').rstrip('\x00').strip()
    try:
        return json.loads(text), None
    except ValueError:
        return text, None


def api_status_ok(resp):
    if resp is None:
        return False
    if isinstance(resp, dict):
        rows = resp.get('STATUS') or []
        if rows and isinstance(rows, list):
            status = rows[0].get('STATUS', '')
            code = int_or_default(rows[0].get('Code'), 0)
            return status != 'E' and code != 14
        return True
    text = str(resp)
    return 'STATUS=E' not in text and 'set OK' in text


def is_connection_refused_error(err):
    text = str(err or '').lower()
    return ('connection refused' in text or 'errno 111' in text or
            'no such file or directory' in text)


def all_boards_idle(path=None):
    target = BOARD_ASSIGNMENTS if path is None else path
    data = load_json(target, None)
    if not isinstance(data, dict) or not data:
        return False
    for bid in ('0', '1', '2'):
        if bid not in data:
            return False
        slot = data.get(bid)
        if slot is None:
            continue
        if isinstance(slot, dict):
            pri = slot.get('primary')
            if pri is None or (isinstance(pri, string_types) and not pri.strip()):
                continue
        return False
    return True


def query_devs():
    resp, err = call_api('devs')
    if err:
        return None, err
    if not isinstance(resp, dict):
        return None, 'unexpected devs response'
    devs = resp.get('DEVS') or []
    if not isinstance(devs, list):
        return None, 'unexpected devs list'
    out = []
    seen = set()
    for dev in devs:
        if not isinstance(dev, dict):
            return None, 'malformed board entry'
        raw_bid = dev.get('ASC')
        raw_temp = dev.get('Temperature')
        if isinstance(raw_bid, bool) or isinstance(raw_temp, bool):
            return None, 'invalid board telemetry type'
        bid = parse_board_id(raw_bid)
        if bid is None or bid not in EXPECTED_BOARD_IDS or bid in seen:
            return None, 'invalid board id'
        try:
            temp = float(raw_temp)
        except (TypeError, ValueError):
            return None, 'missing board temperature'
        if not is_finite_number(temp) or temp < -40.0 or temp > 150.0:
            return None, 'invalid board temperature'
        seen.add(bid)
        out.append({'id': bid, 'temp': temp})
    if not out:
        return None, 'no boards in devs response'
    if seen != EXPECTED_BOARD_IDS:
        return None, 'incomplete board telemetry'
    return out, None


def query_current_fan(default_fan):
    resp, err = call_api('stats')
    if err or not isinstance(resp, dict):
        return default_fan
    for row in resp.get('STATS', []) or []:
        ident = row.get('ID', '')
        if isinstance(ident, string_types) and ident.startswith('BKLU') and 'FanPercent' in row:
            return clamp(int_or_default(row.get('FanPercent'), default_fan), 0, 100)
    return default_fan


def interpolate_fan(temp, low_temp, high_temp, low_fan, high_fan):
    if high_temp <= low_temp:
        return high_fan
    pct = (temp - low_temp) / (high_temp - low_temp)
    return low_fan + ((high_fan - low_fan) * pct)


def compute_fan(cfg, max_temp, current_fan):
    min_fan = cfg['min_fan']
    target = cfg['target_temp']
    mid = cfg['mid_temp']
    mid_fan = cfg['mid_fan']
    full = cfg['full_temp']
    step = cfg['step_percent']

    if max_temp >= cfg['emergency_temp']:
        return 100, 'emergency %.1f C >= %.1f C' % (max_temp, cfg['emergency_temp'])
    if max_temp >= full:
        desired = 100
        reason = 'full fan %.1f C >= %.1f C' % (max_temp, full)
    elif max_temp <= target:
        desired = min_fan
        reason = 'at/below target %.1f C <= %.1f C' % (max_temp, target)
    elif max_temp <= mid:
        raw = interpolate_fan(max_temp, target, mid, min_fan, mid_fan)
        desired = int(round(raw / step) * step)
        desired = clamp(desired, min_fan, 100)
        reason = 'curve %.1f C between target %.1f and mid %.1f C' % (max_temp, target, mid)
    else:
        raw = interpolate_fan(max_temp, mid, full, mid_fan, 100)
        desired = int(round(raw / step) * step)
        desired = clamp(desired, min_fan, 100)
        reason = 'curve %.1f C between mid %.1f and full %.1f C' % (max_temp, mid, full)

    if desired < current_fan:
        desired = max(desired, current_fan - cfg['max_down_step'])
        desired = int(round(float(desired) / step) * step)
    return clamp(desired, min_fan, 100), reason


def compute_manual_safety_fan(cfg, max_temp, current_fan, was_override=False):
    saved_manual = clamp(int_or_default(cfg.get('manual_fan'), 70), 40, 100)
    applied_raw = cfg.get('applied_manual_fan')
    if applied_raw is not None:
        manual_fan = clamp(int_or_default(applied_raw, saved_manual), 40, 100)
    else:
        manual_fan = saved_manual
    cutoff = float(cfg.get('cutoff_temp', 55.0))
    ramp_start = max(20.0, cutoff - MANUAL_SAFETY_MARGIN)
    step = clamp(int_or_default(cfg.get('step_percent'), 5), 1, 25)
    max_down = clamp(int_or_default(cfg.get('max_down_step'), 10), 1, 25)
    current_fan = clamp(int_or_default(current_fan, manual_fan), 0, 100)

    if max_temp >= cutoff:
        return 100, True, 'manual safety 100%% (%.1f C >= cutoff %.1f C)' % (max_temp, cutoff)

    if max_temp >= ramp_start:
        # Never lower cooling while inside the last 5C before cutoff (whether
        # climbing, holding, or reheating). Only step down once temperature
        # drops below ramp_start.
        if manual_fan >= 100:
            return 100, False, 'manual fan 100%% (%.1f C near cutoff %.1f C)' % (max_temp, cutoff)
        floor_fan = manual_fan if was_override else max(manual_fan, current_fan)
        raw = interpolate_fan(max_temp, ramp_start, cutoff, min(floor_fan, 100), 100)
        desired = int(round(raw / step) * step)
        desired = clamp(desired, floor_fan, 100)
        if desired < current_fan:
            desired = current_fan
        if desired > manual_fan:
            return desired, True, 'manual safety ramp %.1f C (%.1f-%.1f C)' % (max_temp, ramp_start, cutoff)
        return manual_fan, False, 'manual fan %d%% (safety ramp %.1f-%.1f C)' % (manual_fan, ramp_start, cutoff)

    if was_override and current_fan > manual_fan:
        desired = max(manual_fan, current_fan - max_down)
        if desired > manual_fan:
            desired = clamp(int(round(float(desired) / step) * step), manual_fan, 100)
        if desired > manual_fan:
            return desired, True, 'manual safety cooldown %.1f C (< %.1f C)' % (max_temp, ramp_start)
        return manual_fan, False, 'manual safety cleared %.1f C (< %.1f C)' % (max_temp, ramp_start)

    return manual_fan, False, 'manual fan %d%% (safety ramp %.1f-%.1f C)' % (manual_fan, ramp_start, cutoff)


def set_fan_for_boards(board_ids, fan):
    if not LIVE_FAN_API_ENABLED:
        return False, LIVE_FAN_API_DISABLED_REASON
    if not board_ids:
        return False, 'no boards available for fan request'
    # BK-B has one shared fan rail behind one bridge. Queue one global request;
    # sgminer applies it from the Baikal polling path to avoid API-thread USB IO.
    bid = min(board_ids)
    resp, err = call_api('bkbfan', '%s,%d' % (bid, fan))
    if err or not api_status_ok(resp):
        return False, '%s:%s' % (bid, err or resp)
    return True, 'queued'


def write_state(enabled, status, cfg, fan, max_temp=0.0, temps=None, reason='',
                safety_override=False, override_base_fan=0):
    now = int(time.time())
    previous = load_json(STATE, {})
    revision = cfg.get('request_revision', '')
    pending_since = 0
    if status == 'queued':
        pending_since = now
        if revision and previous.get('request_revision') != revision:
            pending_since = cfg.get('requested_at') or now
        elif previous.get('status') == 'queued' and previous.get('fan') == fan:
            pending_since = previous.get('pending_since') or now
    cutoff = float(cfg.get('cutoff_temp', 55.0)) if cfg.get('cutoff_temp') is not None else 55.0
    write_json_atomic(STATE, {
        'version': 1,
        'updated': now,
        'request_revision': revision,
        'pending_since': pending_since,
        'enabled': bool(enabled),
        'mode': 'auto' if enabled else 'manual',
        'status': status,
        'safety_override': bool(safety_override),
        'override_base_fan': int(override_base_fan) if safety_override and override_base_fan else 0,
        'fan': int(fan),
        'max_temp': max_temp,
        'temps': temps or {},
        'reason': reason,
        'config': {
            'min_fan': cfg.get('min_fan'),
            'target_temp': cfg.get('target_temp'),
            'mid_temp': cfg.get('mid_temp'),
            'mid_fan': cfg.get('mid_fan'),
            'full_temp': cfg.get('full_temp'),
            'emergency_temp': cfg.get('emergency_temp'),
            'manual_fan': cfg.get('manual_fan'),
            'applied_manual_fan': cfg.get('applied_manual_fan', cfg.get('manual_fan')),
            'cutoff_temp': cfg.get('cutoff_temp'),
            'safety_start_temp': max(20.0, cutoff - MANUAL_SAFETY_MARGIN),
        }
    })


def main():
    if not acquire_lock():
        return 0
    try:
        cfg = load_config()
        state = load_json(STATE, {})
        if not cfg['enabled']:
            was_override = (not state.get('enabled')) and (
                bool(state.get('safety_override')) or state.get('status') in ('safety', 'emergency')
            )
            applied_floor = cfg.get('applied_manual_fan', cfg['manual_fan'])
            current_fan = query_current_fan(int_or_default(state.get('fan'), applied_floor))
            prev_base = int_or_default(state.get('override_base_fan'), 0) if was_override else 0
            if prev_base >= 40 and current_fan > applied_floor:
                applied_floor = max(applied_floor, min(clamp(prev_base, 40, 100), current_fan))
            devs, err = query_devs()
            if err:
                if not is_connection_refused_error(err) and LIVE_FAN_API_ENABLED:
                    ok, fs_err = set_fan_for_boards(fallback_board_ids_from_state(state), 100)
                    # Preserve the pre-override manual recovery floor across repeated
                    # invalid telemetry ticks; never overwrite it with the failsafe 100%.
                    failsafe_base = (
                        prev_base if (was_override and prev_base >= 40)
                        else (applied_floor if was_override else max(applied_floor, current_fan))
                    )
                    write_state(
                        False, 'emergency' if ok else 'error', cfg,
                        100 if ok else current_fan,
                        reason='manual safety failsafe 100%% (temperature unavailable: %s%s)' % (
                            err, '' if ok else '; fan error: %s' % fs_err),
                        safety_override=True,
                        override_base_fan=failsafe_base)
                    sys.stderr.write('fan-controller: manual telemetry invalid: %s\n' % err)
                    return 1
                write_state(False, 'disabled', cfg, applied_floor,
                            reason='auto fan disabled')
                return 0
            temps = dict((str(d['id']), d['temp']) for d in devs)
            board_ids = [d['id'] for d in devs]
            max_temp = max(d['temp'] for d in devs)
            eval_cfg = dict(cfg)
            eval_cfg['applied_manual_fan'] = applied_floor
            target_fan, safety_active, reason = compute_manual_safety_fan(
                eval_cfg, max_temp, current_fan, was_override=was_override)
            prev_recovery_base = (prev_base if (was_override and prev_base >= 40)
                                  else (applied_floor if was_override else max(applied_floor, current_fan)))
            override_base = prev_recovery_base if safety_active else 0
            if (safety_active or was_override) and LIVE_FAN_API_ENABLED and target_fan != current_fan:
                ok, error = set_fan_for_boards(board_ids, target_fan)
                if not ok:
                    fs_ok = False
                    if safety_active:
                        fs_ok, _ = set_fan_for_boards(board_ids, 100)
                    err_override = bool(safety_active or was_override)
                    err_base = prev_recovery_base if err_override else 0
                    write_state(False, 'error', cfg, 100 if fs_ok else current_fan,
                                max_temp, temps,
                                'manual safety failed to set %d%%: %s' % (target_fan, error),
                                safety_override=err_override,
                                override_base_fan=err_base)
                    sys.stderr.write('fan-controller: failed to set manual safety fan: %s\n' % error)
                    return 1
            if safety_active:
                status = 'emergency' if max_temp >= cfg['cutoff_temp'] and target_fan == 100 else 'safety'
            else:
                status = 'disabled'
            write_state(False, status, cfg, target_fan, max_temp, temps, reason,
                        safety_override=safety_active,
                        override_base_fan=override_base)
            return 0

        fallback_fan = int_or_default(state.get('fan'), 0) or cfg.get('applied_manual_fan', cfg['manual_fan'])
        current_fan = query_current_fan(fallback_fan)
        devs, err = query_devs()
        if err:
            if is_connection_refused_error(err) and all_boards_idle():
                write_state(True, 'idle', cfg, 0, reason='all boards idle (miner stopped)')
                return 0
            failsafe_fan = current_fan
            reason = 'temperature unavailable: ' + err
            if not is_connection_refused_error(err) and LIVE_FAN_API_ENABLED:
                ok, _fs_err = set_fan_for_boards(fallback_board_ids_from_state(state), 100)
                if ok:
                    failsafe_fan = 100
                    reason += '; failsafe 100% queued'
            write_state(True, 'error', cfg, failsafe_fan, reason=reason)
            sys.stderr.write('fan-controller: %s\n' % err)
            return 1

        temps = dict((str(d['id']), d['temp']) for d in devs)
        board_ids = [d['id'] for d in devs]
        max_temp = max(d['temp'] for d in devs)
        target_fan, reason = compute_fan(cfg, max_temp, current_fan)

        if not LIVE_FAN_API_ENABLED:
            write_state(True, 'unsupported', cfg, current_fan, max_temp, temps,
                        '%s; target fan %d%% (%s)' %
                        (LIVE_FAN_API_DISABLED_REASON, target_fan, reason))
            return 0

        queued = False
        if target_fan != current_fan:
            ok, error = set_fan_for_boards(board_ids, target_fan)
            if not ok:
                fs_ok, _ = set_fan_for_boards(board_ids, 100)
                write_state(True, 'error', cfg, 100 if fs_ok else current_fan, max_temp, temps,
                            'failed to set %d%%: %s' % (target_fan, error))
                sys.stderr.write('fan-controller: failed to set fan: %s\n' % error)
                return 1
            queued = True
        status = 'emergency' if target_fan == 100 and max_temp >= cfg['emergency_temp'] else ('queued' if queued else 'ok')
        write_state(True, status, cfg, target_fan, max_temp, temps, reason)
        return 0
    finally:
        release_lock()


if __name__ == '__main__':
    sys.exit(main())
