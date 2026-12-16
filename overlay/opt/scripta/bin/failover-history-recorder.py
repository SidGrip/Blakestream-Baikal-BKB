#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
failover-history-recorder.py - Blakestream-GaintB failover event recorder.

Derives per-board failover transitions from the per-minute samples written
by hashrate-history-recorder.py and persists them as discrete events. Runs
every minute via /etc/cron.d/blakestream-failover-history.

Event shape: each completed failover is one row with the board id, the
start/end unix timestamps, the duration in seconds, and the pool URLs/names
for both the primary that went down and the failover destination that took
over. In-progress failovers live in a separate `open` map until they close.

Retention is 7 days, matching pool-history. The "Clear" button in the
dashboard wipes the current Settings -> Persist History -> Failover target via
f_blakestream.php.

Compatible with Python 2.7 and Python 3.
"""

from __future__ import print_function
import errno
import json
import os
import re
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


def _load_cfg_strict(conf_path=None):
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


def _load_cfg():
    status, cfg = _load_cfg_strict()
    return cfg if status == 'ok' else {}


def _dir_for(cfg, key, default=False):
    """SD when settings[key] is explicitly True; RAM otherwise."""
    on = cfg.get(key, default) is True
    return RUNTIME_SD if on else RUNTIME_RAM


def _hashrate_dir_for(cfg):
    """Settings -> Charts -> Save To controls hashrate-history.json."""
    val = cfg.get('userChartsSaveTo')
    return RUNTIME_SD if (isinstance(val, string_types) and val.upper() == 'SD') else RUNTIME_RAM


_cfg = _load_cfg()
# hashrate-history.json location is governed by userChartsSaveTo. The
# userCharts flag only hides/shows chart cards in the UI.
HASHRATE_HISTORY = os.path.join(_hashrate_dir_for(_cfg), 'hashrate-history.json')
SAVED_POOLS = os.path.join(ETC, 'saved-pools.json')
ASSIGNMENTS = os.path.join(ETC, 'board-assignments.json')
# failover-events.json location is governed by userPersistFailoverHistory.
EVENTS = os.path.join(_dir_for(_cfg, 'userPersistFailoverHistory'), 'failover-events.json')
RETENTION_DAYS = 7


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


def _drop_stale_events():
    """Remove the failover-events copy left in the inactive location after a
    RAM<->SD switch, only when the active copy exists and is at least as new as
    any non-empty inactive copy."""
    cfg_status, cfg = _load_cfg_strict(SCRIPTA_CONF)
    if cfg_status != 'ok':
        return
    active = _dir_for(cfg, 'userPersistFailoverHistory')
    other = RUNTIME_SD if active == RUNTIME_RAM else RUNTIME_RAM
    active_file = os.path.join(active, 'failover-events.json')
    other_file = os.path.join(other, 'failover-events.json')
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


def clean_pool_url(url):
    if not url:
        return ''
    s = re.sub(r'^https?://', '', url)
    s = re.sub(r'^quota:\d+;', '', s)
    return s


def index_saved_pools(saved):
    """clean_url -> friendly name."""
    out = {}
    for cat in saved.get('categories', []):
        for p in cat.get('pools', []):
            u = p.get('url', '')
            if u:
                out[u] = p.get('name', '')
    return out


def index_pools_by_id(saved):
    """pool_id -> {name, url}."""
    out = {}
    for cat in saved.get('categories', []):
        for p in cat.get('pools', []):
            pid = p.get('id')
            if pid:
                out[pid] = p
    return out


def primary_pool_for_board(assignments, pool_by_id, bid):
    """Resolve a board's saved primary pool. Returns (name, url) or ('','')."""
    a = assignments.get(str(bid)) or assignments.get(bid)
    if isinstance(a, dict):
        pid = a.get('primary')
    else:
        pid = a
    if not pid:
        return ('', '')
    p = pool_by_id.get(pid)
    if not p:
        return ('', '')
    return (p.get('name', ''), p.get('url', ''))


def main():
    global HASHRATE_HISTORY, EVENTS
    cfg_status, cfg = _load_cfg_strict()
    if cfg_status != 'ok':
        sys.stderr.write('failover-history: skipping cycle because %s could not be read reliably\n' % SCRIPTA_CONF)
        return 0
    HASHRATE_HISTORY = os.path.join(_hashrate_dir_for(cfg), 'hashrate-history.json')
    active_events_dir = _dir_for(cfg, 'userPersistFailoverHistory')
    other_events_dir = RUNTIME_SD if active_events_dir == RUNTIME_RAM else RUNTIME_RAM
    EVENTS = os.path.join(active_events_dir, 'failover-events.json')
    other_events = os.path.join(other_events_dir, 'failover-events.json')
    hist = load_json(HASHRATE_HISTORY, default=None)
    if not hist or 'boards' not in hist:
        return 0

    saved = load_json(SAVED_POOLS, default={'categories': []})
    name_by_url = index_saved_pools(saved)
    pool_by_id = index_pools_by_id(saved)
    assignments = load_json(ASSIGNMENTS, default={})
    pools_health = hist.get('pools_health') or {}

    active_state, active_st = _stat_regular(EVENTS)
    other_state, other_st = _stat_regular(other_events)
    if active_state == 'error' or other_state == 'error':
        sys.stderr.write('failover-history: refusing to overwrite after metadata error inspecting history paths\n')
        return 0
    other_populated = (other_st is not None and other_st.st_size > 0)
    using_other = (other_populated and
                   (active_st is None or other_st.st_mtime > active_st.st_mtime))
    load_events_path = other_events if using_other else EVENTS
    load_status, loaded = load_json_strict(load_events_path)
    if load_status == 'io_error' or (load_status == 'corrupt' and (using_other or other_populated)):
        sys.stderr.write('failover-history: refusing to overwrite after %s reading %s\n' % (load_status, load_events_path))
        return 0
    state = loaded if load_status == 'ok' else {
        'version': 1,
        'updated': 0,
        'max_age_seconds': RETENTION_DAYS * 86400,
        'open': {},
        'events': [],
    }
    state.setdefault('open', {})
    state.setdefault('events', [])

    now = int(time.time())
    cutoff = now - (RETENTION_DAYS * 86400)

    for b in hist.get('boards', []):
        bid = b.get('id')
        if bid is None:
            continue
        bid_key = str(bid)
        failover = bool(b.get('failover_active', False))
        eff_url_raw = b.get('pool_url', '')
        eff_url = clean_pool_url(eff_url_raw)
        eff_name = name_by_url.get(eff_url, '')

        # Latest sample timestamp (use it as the event tick rather than `now`
        # so events stay consistent with the source data).
        samples = b.get('samples', [])
        if samples:
            sample_ts = samples[-1][0]
        else:
            sample_ts = now

        open_evt = state['open'].get(bid_key)

        # Only treat this as a real failover when the primary pool is
        # actually unhealthy. Sgminer reports "Failover Active" whenever
        # Effective Pool != Primary Pool — but in load-balance mode with
        # quotas, that flips on every quota tick without any pool failing.
        # Gate event opening on the primary's API status: pool must be
        # not-Alive OR have stratum down for it to count.
        primary_no = b.get('primary_pool_no', -1)
        primary_health = pools_health.get(str(primary_no)) or pools_health.get(primary_no) or {}
        primary_status = primary_health.get('status', '')
        primary_stratum_active = primary_health.get('stratum_active', None)
        primary_unhealthy = (
            (primary_status and primary_status != 'Alive') or
            (primary_stratum_active is False)
        )
        # If we have no health snapshot at all (legacy hashrate-history.json
        # without pools_health), fall back to the old behavior so we don't
        # silently lose all events. Once the hashrate recorder runs once
        # with the new code, pools_health is present and the gate engages.
        suppress_event = primary_health and not primary_unhealthy

        if failover and not open_evt and not suppress_event:
            primary_name, primary_url = primary_pool_for_board(assignments, pool_by_id, bid)
            state['open'][bid_key] = {
                'board_id': int(bid),
                'start_ts': sample_ts,
                'last_seen_ts': sample_ts,
                'primary_pool_no': int(b.get('primary_pool_no', -1) or -1),
                'effective_pool_no': int(b.get('effective_pool_no', -1) or -1),
                'primary_pool_url': primary_url,
                'primary_pool_name': primary_name,
                'effective_pool_url': eff_url,
                'effective_pool_name': eff_name,
            }
        elif failover and open_evt:
            # still in failover: refresh last_seen_ts and the effective pool
            # (in case the board re-routed mid-failover to a different alt)
            open_evt['last_seen_ts'] = sample_ts
            open_evt['effective_pool_url'] = eff_url
            open_evt['effective_pool_name'] = eff_name
            open_evt['effective_pool_no'] = int(b.get('effective_pool_no', -1) or -1)
        elif not failover and open_evt:
            # true -> false transition: close the event
            closed = dict(open_evt)
            closed['end_ts'] = sample_ts
            closed['duration_seconds'] = max(0, sample_ts - closed.get('start_ts', sample_ts))
            state['events'].append(closed)
            del state['open'][bid_key]

    # Trim retention. Open events are never trimmed (they're still active).
    state['events'] = [e for e in state['events'] if e.get('end_ts', 0) >= cutoff]
    state['updated'] = now
    state['max_age_seconds'] = RETENTION_DAYS * 86400
    state['version'] = 1

    write_json_atomic(EVENTS, state)
    _drop_stale_events()
    return 0


if __name__ == '__main__':
    sys.exit(main())
