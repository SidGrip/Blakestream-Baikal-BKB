#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
pool-history-recorder.py - Blakestream-GaintB pool history snapshot recorder.

Polls sgminer's pools API every 5 minutes and saves samples to the selected
RAM or SD target. Samples are grouped into hourly summaries. The original
samples within each hour are kept for exact rolling-window cutoffs.

Each saved pool gets its own bucket keyed by pool ID. We map sgminer-API pools
back to saved-pools.json entries by matching the cleaned URL (strip
http://quota:N; prefix that sgminer adds).

Sample format (compact keys to minimize file size over 7 days of 5-min samples):
  t   = unix timestamp
  st  = "Alive" / "Dead" / etc
  a   = Accepted (counter)
  r   = Rejected (counter)
  da  = DifficultyAccepted (counter)
  dr  = DifficultyRejected (counter)
  best = BestShare

Compatible with Python 2.7 and Python 3.
"""

from __future__ import print_function
import errno
import json
import os
import re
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


def runtime_var_dir():
    """RAM tmpfs by default; SD when settings.userPersistPoolHistory is True."""
    status, cfg = _load_scripta_conf_strict()
    if status == 'ok' and cfg.get('userPersistPoolHistory') is True:
        return RUNTIME_SD
    return RUNTIME_RAM


VAR = runtime_var_dir()
SAVED_POOLS = os.path.join(ETC, 'saved-pools.json')
HISTORY = os.path.join(VAR, 'pool-history.json')
_DEFAULT_HISTORY = HISTORY
RETENTION_DAYS = 7
HOUR_SECONDS = 3600
HISTORY_VERSION = 2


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
    """Remove the pool-history copy left in the inactive location after a
    RAM<->SD switch, only when the active copy exists and is at least as new as
    any non-empty inactive copy."""
    cfg_status, cfg = _load_scripta_conf_strict(SCRIPTA_CONF)
    if cfg_status != 'ok':
        return
    active = RUNTIME_SD if cfg.get('userPersistPoolHistory') is True else RUNTIME_RAM
    other = RUNTIME_SD if active == RUNTIME_RAM else RUNTIME_RAM
    active_file = os.path.join(active, 'pool-history.json')
    other_file = os.path.join(other, 'pool-history.json')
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
            json.dump(data, f, separators=(',', ':'))  # compact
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


def query_sgminer_pools():
    """Return parsed list of pool dicts from sgminer's API."""
    s = None
    try:
        s = socket.socket()
        s.settimeout(4)
        s.connect(('127.0.0.1', 4028))
        s.sendall(b'{"command":"pools"}')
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
        sys.stderr.write('pool-history-recorder: cannot query sgminer: %s\n' % e)
        return []
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass

    txt = data.decode('utf-8', 'replace').rstrip('\x00').strip()
    try:
        d = json.loads(txt)
    except ValueError:
        return []
    return d.get('POOLS', []) or []


def clean_pool_url(url):
    """Strip 'http://quota:N;' prefix that sgminer prepends to load-balance pools."""
    if not url:
        return url
    s = url
    s = re.sub(r'^https?://', '', s)
    s = re.sub(r'^quota:\d+;', '', s)
    return s


def index_saved_by_url(saved):
    """Return dict {clean_url: (pool_id, pool_dict, category_name)}."""
    out = {}
    for cat in saved.get('categories', []):
        raw_algo = cat.get('algo')
        cat_algo = raw_algo.strip().lower() if isinstance(raw_algo, string_types) else ''
        for pool in cat.get('pools', []):
            url = pool.get('url', '')
            if url:
                entry = dict(pool)
                if cat_algo:
                    entry['algo'] = cat_algo
                out[url] = (pool.get('id'), entry, cat.get('name', ''))
    return out


def compact_sample(sample):
    # Timestamp, four cumulative counters, status and best share.
    return [sample['t'], sample['a'], sample['r'], sample['da'], sample['dr'],
            sample.get('st', ''), sample.get('best', 0)]


def hour_start(timestamp):
    return timestamp - timestamp % HOUR_SECONDS


def summarize_hour(samples):
    first = samples[0]
    previous = first
    positive = [0, 0, 0, 0]
    for sample in samples[1:]:
        for i in range(4):
            positive[i] += max(0, sample[i + 1] - previous[i + 1])
        previous = sample
    return {'start': hour_start(first[0]), 'count': len(samples),
            'first': first, 'last': previous, 'positive': positive,
            'samples': json.dumps(samples, separators=(',', ':'))}


def migrate_history(history):
    version = history.get('version')
    if version == HISTORY_VERSION:
        return
    if version not in (None, 1):
        raise ValueError('Unsupported pool history version')
    for bucket in history['pools'].values():
        hours = []
        current = []
        for sample in bucket.pop('samples', []):
            if 't' not in sample:
                continue
            row = compact_sample(sample)
            if current and hour_start(current[0][0]) != hour_start(row[0]):
                hours.append(summarize_hour(current))
                current = []
            current.append(row)
        if current:
            hours.append(summarize_hour(current))
        bucket['hours'] = hours
    history['version'] = HISTORY_VERSION


def update_hours(hours, samples, cutoff):
    start = hour_start(samples[0][0])
    if hours and hours[-1]['start'] == start:
        samples = json.loads(hours.pop()['samples']) + samples
    hours.append(summarize_hour(samples))
    retained = []
    cutoff_hour = hour_start(cutoff)
    for hour in hours:
        if hour['start'] > cutoff_hour:
            retained.append(hour)
        elif hour['start'] == cutoff_hour:
            rows = [row for row in json.loads(hour['samples']) if row[0] >= cutoff]
            if rows:
                retained.append(summarize_hour(rows))
    return retained


def main():
    dynamic_target = (HISTORY == _DEFAULT_HISTORY)
    if dynamic_target:
        cfg_status, cfg = _load_scripta_conf_strict()
        if cfg_status != 'ok':
            sys.stderr.write('pool-history-recorder: skipping cycle because %s could not be read reliably\n' % SCRIPTA_CONF)
            return 0
        active_var = RUNTIME_SD if cfg.get('userPersistPoolHistory') is True else RUNTIME_RAM
    else:
        active_var = runtime_var_dir()
    history_path = os.path.join(active_var, 'pool-history.json') if dynamic_target else HISTORY
    other_history = os.path.join(RUNTIME_SD if active_var == RUNTIME_RAM else RUNTIME_RAM, 'pool-history.json')
    saved = load_json(SAVED_POOLS, default={'categories': []})
    saved_by_url = index_saved_by_url(saved)
    if not saved_by_url:
        return 0

    sg_pools = query_sgminer_pools()
    if not sg_pools:
        return 0

    active_state, active_st = _stat_regular(history_path)
    other_state, other_st = _stat_regular(other_history) if dynamic_target else ('absent', None)
    if active_state == 'error' or other_state == 'error':
        sys.stderr.write('pool-history-recorder: refusing to overwrite after metadata error inspecting history paths\n')
        return 0
    other_populated = (other_st is not None and other_st.st_size > 0)
    using_other = (other_populated and
                   (active_st is None or other_st.st_mtime > active_st.st_mtime))
    load_path = other_history if using_other else history_path
    load_status, loaded = load_json_strict(load_path)
    if load_status == 'io_error' or (load_status == 'corrupt' and (using_other or other_populated)):
        sys.stderr.write('pool-history-recorder: refusing to overwrite after %s reading %s\n' % (load_status, load_path))
        return 0
    history = loaded if load_status == 'ok' else {'pools': {}, 'updated': 0}
    if 'pools' not in history:
        history['pools'] = {}
    migrate_history(history)

    now = int(time.time())
    cutoff = now - (RETENTION_DAYS * 86400)
    samples_by_pool = {}

    for sg in sg_pools:
        url = clean_pool_url(sg.get('URL', ''))
        match = saved_by_url.get(url)
        if not match:
            continue
        pool_id, saved_pool, cat_name = match
        if not pool_id:
            continue

        bucket = history['pools'].get(pool_id)
        if not bucket:
            bucket = {
                'name': saved_pool.get('name', pool_id),
                'category': cat_name,
                'algo': saved_pool.get('algo', ''),
                'url': url,
                'hours': [],
            }
            history['pools'][pool_id] = bucket
        else:
            # Refresh metadata in case the saved pool was renamed/moved
            bucket['name'] = saved_pool.get('name', bucket.get('name', pool_id))
            bucket['category'] = cat_name
            bucket['algo'] = saved_pool.get('algo', bucket.get('algo', ''))
            bucket['url'] = url

        sample = {
            't': now,
            'st': sg.get('Status', ''),
            'a': int(sg.get('Accepted', 0) or 0),
            'r': int(sg.get('Rejected', 0) or 0),
            'da': float(sg.get('Difficulty Accepted', 0) or 0),
            'dr': float(sg.get('Difficulty Rejected', 0) or 0),
            'best': float(sg.get('Best Share', 0) or 0),
        }
        samples_by_pool.setdefault(pool_id, []).append(compact_sample(sample))

    for pool_id, samples in samples_by_pool.items():
        bucket = history['pools'][pool_id]
        bucket['hours'] = update_hours(bucket['hours'], samples, cutoff)

    history['updated'] = now
    write_json_atomic(history_path, history)
    drop_stale_copy()
    return 0


if __name__ == '__main__':
    sys.exit(main())
