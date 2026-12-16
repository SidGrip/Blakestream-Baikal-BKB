#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Per-board hashrate recorder. Polls sgminer's devs API every minute and
appends [unix_ts, mhs5s] samples to the Settings -> Charts -> Save To target,
trimming to a 7-day rolling window. Skips on API failure (no zero-sample spam).
Python 2.7 / 3 compatible.
"""

from __future__ import print_function
import errno
import json
import math
import os
import socket
import stat
import sys
import time

try:
    string_types = (basestring,)
except NameError:
    string_types = (str,)

ETC = '/opt/scripta/etc'
SCRIPTA_CONF = os.path.join(ETC, 'scripta.conf')
RUNTIME_RAM = '/run/blakestream'
RUNTIME_SD = '/opt/scripta/var'


def _load_scripta_conf_strict(conf_path=None):
    path = SCRIPTA_CONF if conf_path is None else conf_path
    try:
        st = os.lstat(path)
    except OSError as e:
        if e.errno == errno.ENOENT:
            return ('ok', {})
        return ('error', None)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 262144:
        return ('error', None)
    try:
        with open(path, 'r') as f:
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


def _var_dir_for_cfg(cfg):
    val = cfg.get('userChartsSaveTo')
    if isinstance(val, string_types) and val.upper() == 'SD':
        return RUNTIME_SD
    return RUNTIME_RAM


def runtime_var_dir():
    """Settings -> Charts -> Save To picks RAM tmpfs (default) or SD. The
    Charts on/off toggle is purely visual and does NOT affect this path —
    the recorder keeps writing the file regardless of chart visibility."""
    status, cfg = _load_scripta_conf_strict()
    if status != 'ok':
        return RUNTIME_RAM
    return _var_dir_for_cfg(cfg)


VAR = runtime_var_dir()
HISTORY = os.path.join(VAR, 'hashrate-history.json')
RETENTION_DAYS = 7
STEP_SECONDS = 60
ACCEPTED_RATES = '/run/blakestream/accepted-work-rates.json'


def append_accepted_sample(board, summary, board_id, now, cutoff):
    if not isinstance(summary, dict):
        summary = {}
    updated = summary.get('updated', 0)
    rates = summary.get('boards', {})
    rates = rates.get(str(board_id), {}) if isinstance(rates, dict) else {}
    window = rates.get('15m', {}) if isinstance(rates, dict) else {}
    fresh = isinstance(updated, (int, float)) and 0 <= now - updated <= 120
    value = window.get('ghs') if isinstance(window, dict) and window.get('valid') and fresh else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or math.isnan(value) or math.isinf(value) or value < 0:
        value = None
    stamp = int(updated) if fresh else now
    samples = board.setdefault('accepted_samples', [])
    if samples and stamp <= samples[-1][0]:
        return
    context = rates.get('context') if fresh else None
    if samples and board.get('accepted_context') != context:
        samples.append([stamp - 1, None])
    samples.append([stamp, value * 1000 if value is not None else None])
    board['accepted_context'] = context
    board['accepted_samples'] = [s for s in samples if s[0] >= cutoff]


def _stat_regular(path):
    try:
        st = os.lstat(path)
    except OSError as e:
        if e.errno == errno.ENOENT:
            return ('absent', None)
        return ('error', None)
    if not stat.S_ISREG(st.st_mode):
        return ('error', None)
    return ('ok', st)


def drop_stale_copy():
    """After a RAM<->SD switch the previous location still holds the old file.
    Remove it only when the active file exists and is at least as new as any
    non-empty inactive copy so a rolled-back migration never loses newer history."""
    cfg_status, cfg = _load_scripta_conf_strict(SCRIPTA_CONF)
    if cfg_status != 'ok':
        return
    active = _var_dir_for_cfg(cfg)
    other = RUNTIME_SD if active == RUNTIME_RAM else RUNTIME_RAM
    active_file = os.path.join(active, 'hashrate-history.json')
    other_file = os.path.join(other, 'hashrate-history.json')
    active_state, active_st = _stat_regular(active_file)
    other_state, other_st = _stat_regular(other_file)
    if active_state != 'ok' or other_state != 'ok':
        return
    if other_st.st_size > 0 and other_st.st_mtime > active_st.st_mtime:
        return
    try:
        os.remove(other_file)
    except OSError:
        pass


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
            json.dump(data, f, separators=(',', ':'))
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


def load_json(path, default):
    try:
        with open(path, 'r') as f:
            return json.load(f)
    except (IOError, ValueError):
        return default


def load_json_strict(path):
    try:
        st = os.lstat(path)
    except OSError as e:
        if e.errno == errno.ENOENT:
            return ('absent', None)
        return ('io_error', None)
    if not stat.S_ISREG(st.st_mode):
        return ('io_error', None)
    if st.st_size == 0:
        return ('absent', None)
    try:
        with open(path, 'r') as f:
            data = json.load(f)
    except (IOError, OSError):
        return ('io_error', None)
    except ValueError:
        return ('corrupt', None)
    if not isinstance(data, dict):
        return ('corrupt', None)
    return ('ok', data)


def call_api(cmd):
    """Return parsed sgminer API response, or None on failure."""
    s = None
    try:
        s = socket.socket()
        s.settimeout(4)
        s.connect(('127.0.0.1', 4028))
        s.sendall(('{"command":"' + cmd + '"}').encode('ascii'))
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
        sys.stderr.write('hashrate-history: cannot query %s: %s\n' % (cmd, e))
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


def main():
    global VAR, HISTORY
    cfg_status, cfg = _load_scripta_conf_strict()
    if cfg_status != 'ok':
        sys.stderr.write('hashrate-history: skipping cycle because %s could not be read reliably\n' % SCRIPTA_CONF)
        return 0
    VAR = _var_dir_for_cfg(cfg)
    HISTORY = os.path.join(VAR, 'hashrate-history.json')
    other_history = os.path.join(RUNTIME_SD if VAR == RUNTIME_RAM else RUNTIME_RAM, 'hashrate-history.json')
    devs_resp = call_api('devs')
    if devs_resp is None:
        return 0  # API unreachable; cron retries next minute.
    devs = devs_resp.get('DEVS') or []
    if not devs:
        return 0

    pools_resp = call_api('pools') or {}
    pools = pools_resp.get('POOLS') or []
    pool_url_by_no = {}
    pool_health_by_no = {}
    for p in pools:
        no = p.get('POOL')
        pool_url_by_no[no] = p.get('URL', '')
        pool_health_by_no[no] = {
            'url': p.get('URL', ''),
            'status': p.get('Status', ''),
            'stratum_active': bool(p.get('Stratum Active', False)),
            'last_share_time': p.get('Last Share Time', 0),
        }

    active_state, active_st = _stat_regular(HISTORY)
    other_state, other_st = _stat_regular(other_history)
    if active_state == 'error' or other_state == 'error':
        sys.stderr.write('hashrate-history: refusing to overwrite after metadata error inspecting history paths\n')
        return 0
    other_populated = (other_st is not None and other_st.st_size > 0)
    using_other = (other_populated and
                   (active_st is None or other_st.st_mtime > active_st.st_mtime))
    load_path = other_history if using_other else HISTORY
    load_status, loaded = load_json_strict(load_path)
    if load_status == 'io_error' or (load_status == 'corrupt' and (using_other or other_populated)):
        sys.stderr.write('hashrate-history: refusing to overwrite after %s reading %s\n' % (load_status, load_path))
        return 0
    history = loaded if load_status == 'ok' else {
        'version': 1,
        'step_seconds': STEP_SECONDS,
        'max_age_seconds': RETENTION_DAYS * 86400,
        'updated': 0,
        'boards': [],
    }

    boards_by_id = {}
    for b in history.get('boards', []):
        boards_by_id[b.get('id')] = b

    now = int(time.time())
    cutoff = now - (RETENTION_DAYS * 86400)
    accepted = load_json(ACCEPTED_RATES, {})
    if not isinstance(accepted, dict):
        accepted = {}

    for d in devs:
        asc = d.get('ASC')
        if asc is None:
            continue
        mhs5s = int(round(float(d.get('MHS 5s', 0) or 0)))
        eff = d.get('Effective Pool', d.get('Primary Pool', -1))
        try:
            eff = int(eff)
        except (TypeError, ValueError):
            eff = -1
        prim = d.get('Primary Pool', -1)
        try:
            prim = int(prim)
        except (TypeError, ValueError):
            prim = -1
        failover = bool(d.get('Failover Active', False))
        enabled = (d.get('Enabled') == 'Y')

        b = boards_by_id.get(asc)
        if b is None:
            b = {'id': asc, 'samples': []}
            boards_by_id[asc] = b

        b['enabled'] = enabled
        b['primary_pool_no'] = prim
        b['effective_pool_no'] = eff
        b['failover_active'] = failover
        b['pool_url'] = pool_url_by_no.get(eff, '')
        b['samples'].append([now, mhs5s])
        # Trim older samples
        b['samples'] = [s for s in b['samples'] if s and s[0] >= cutoff]
        append_accepted_sample(b, accepted, asc, now, cutoff)

    history['boards'] = sorted(boards_by_id.values(), key=lambda x: x.get('id', 0))
    history['pools_health'] = pool_health_by_no
    history['updated'] = now
    write_json_atomic(HISTORY, history)
    drop_stale_copy()
    return 0


if __name__ == '__main__':
    sys.exit(main())
