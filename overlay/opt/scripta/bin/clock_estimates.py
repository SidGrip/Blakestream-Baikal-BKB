#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Persistent SD-backed per-board / per-algorithm / per-index GH/s averages.

Python 2.7 and Python 3 compatible.

Accumulates verified accepted-work intervals emitted by ``measured_rates.reduce_samples``
into a compact JSON summary keyed by ``"<board>:<algo>:<clock_index>"``:
- RAM live view: ``/run/blakestream/clock-estimates-live.json`` (updated in RAM while collecting)
- SD durable store: ``/opt/scripta/var/clock-estimates.json`` (flushed atomically only at
  three milestones — 1 hour, 2 weeks, and 4 weeks — plus clean shutdown)

Lifecycle per ``<board>:<algo>:<clock_index>``:
- 0 -> 1 hour (3,600 s & >= 50 shares): collecting in RAM (0 SD writes).
- 1 hour (``stage='1h'``): qualifies for display and flushes once to SD.
- 2 weeks (``stage='2w'``, 1,209,600 s): refines average and flushes once to SD.
- 4 weeks (``stage='4w'``, 2,419,200 s): finalizes (``finalized=True``), flushes once to SD,
  and stops collecting for that entry completely (0 further RAM or SD writes) unless reset.
"""

from __future__ import division, print_function

import fcntl
import json
import math
import os
import time

STAGE_1H_SECONDS = 3600.0
STAGE_2W_SECONDS = 14.0 * 86400.0
STAGE_4W_SECONDS = 28.0 * 86400.0
MIN_SECONDS = STAGE_1H_SECONDS
MIN_ACCEPTED = 50
MAX_ENTRIES = 512
MAX_FILE_BYTES = 131072
HASHES_PER_DIFFICULTY = 4294967296.0

_STAGE_ORDER = {
    'collecting': 0,
    '1h': 1,
    '2w': 2,
    '4w': 3,
}


def _stage_for(seconds, accepted, ghs):
    if accepted < MIN_ACCEPTED or ghs <= 0 or seconds < STAGE_1H_SECONDS:
        return 'collecting'
    if seconds >= STAGE_4W_SECONDS:
        return '4w'
    if seconds >= STAGE_2W_SECONDS:
        return '2w'
    return '1h'

_ALGO_MAP = {
    'blake256r8': 'blake256r8',
    'blakecoin': 'blake256r8',
    'decred': 'decred',
    'blake256r14': 'decred',
    'sia': 'sia',
    'lbry': 'lbry',
    'pascal': 'pascal',
}


def canonical_algo(value):
    if value is None:
        return None
    key = str(value).strip().lower()
    return _ALGO_MAP.get(key)


_MAX_FINITE = 1e18
_MAX_INT_FIELD = 10 ** 15


def _finite_nonneg(value, max_val=_MAX_FINITE):
    if isinstance(value, bool) or value is None:
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if math.isnan(n) or math.isinf(n) or n < 0 or n > max_val:
        return None
    return n


def _safe_nonneg_int(value, default=None, max_val=_MAX_INT_FIELD):
    n = _finite_nonneg(value, max_val=float(max_val))
    if n is None:
        return default
    try:
        return int(n)
    except (TypeError, ValueError, OverflowError):
        return default


def _empty_state():
    return {
        'version': 1,
        'revision': 0,
        'flushed_revision': 0,
        'pending_sd_flush': False,
        'started': 0,
        'updated': 0,
        'flushed': 0,
        'min_seconds': int(MIN_SECONDS),
        'min_accepted': int(MIN_ACCEPTED),
        'entries': {},
    }


def _read_state_file(path):
    try:
        if not os.path.isfile(path) or os.path.islink(path):
            return None
        if os.path.getsize(path) > MAX_FILE_BYTES:
            return None
        with open(path, 'r') as handle:
            raw = json.load(handle)
    except (IOError, OSError, ValueError):
        return None
    if not isinstance(raw, dict) or raw.get('version') != 1:
        return None
    raw_entries = raw.get('entries')
    if not isinstance(raw_entries, dict):
        return None
    started = _safe_nonneg_int(raw.get('started', 0))
    updated = _safe_nonneg_int(raw.get('updated', 0))
    flushed = _safe_nonneg_int(raw.get('flushed', 0))
    revision = _safe_nonneg_int(raw.get('revision', 0))
    flushed_revision = _safe_nonneg_int(raw.get('flushed_revision', 0))
    if None in (started, updated, flushed, revision, flushed_revision):
        return None
    pending_sd_flush = bool(raw.get('pending_sd_flush', False))
    entries = {}
    for key, item in raw_entries.items():
        if len(entries) >= MAX_ENTRIES or not isinstance(item, dict):
            continue
        algo = canonical_algo(item.get('algo'))
        board = item.get('board')
        idx = item.get('clock_index')
        if algo is None or isinstance(board, bool) or isinstance(idx, bool):
            continue
        if isinstance(board, float) and (math.isnan(board) or math.isinf(board) or not board.is_integer()):
            continue
        if isinstance(idx, float) and (math.isnan(idx) or math.isinf(idx) or not idx.is_integer()):
            continue
        try:
            board = int(board)
            idx = int(idx)
        except (TypeError, ValueError, OverflowError):
            continue
        if board not in (0, 1, 2) or not (8 <= idx <= 32):
            continue
        seconds = _finite_nonneg(item.get('seconds'), max_val=1e12)
        difficulty = _finite_nonneg(item.get('difficulty'), max_val=1e18)
        acc_int = _safe_nonneg_int(item.get('accepted'))
        hw_int = _safe_nonneg_int(item.get('hw', 0))
        item_updated = _safe_nonneg_int(item.get('updated', updated), default=updated)
        if seconds is None or difficulty is None or acc_int is None or hw_int is None:
            continue
        ckey = '%d:%s:%d' % (board, algo, idx)
        ghs = round(difficulty * HASHES_PER_DIFFICULTY / seconds / 1e9, 4) if seconds > 0 else 0.0
        if math.isnan(ghs) or math.isinf(ghs) or ghs < 0 or ghs > 1e9:
            continue
        stage = _stage_for(seconds, acc_int, ghs)
        finalized = bool(item.get('finalized')) or (stage == '4w')
        if finalized and stage != 'collecting':
            stage = '4w'
        entries[ckey] = {
            'board': board,
            'algo': algo,
            'clock_index': idx,
            'seconds': round(seconds, 3),
            'difficulty': round(difficulty, 6),
            'accepted': acc_int,
            'hw': hw_int,
            'ghs': ghs,
            'stage': stage,
            'qualified': bool(stage != 'collecting'),
            'finalized': bool(finalized and stage != 'collecting'),
            'bridge_md5': str(item.get('bridge_md5') or '')[:32],
            'updated': item_updated,
        }
    return {
        'version': 1,
        'revision': revision,
        'flushed_revision': flushed_revision,
        'pending_sd_flush': pending_sd_flush,
        'started': started,
        'updated': updated,
        'flushed': flushed,
        'min_seconds': int(MIN_SECONDS),
        'min_accepted': int(MIN_ACCEPTED),
        'entries': entries,
    }


def _fsync_dir(directory):
    if not directory:
        return
    dfd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def _write_atomic(path, state, sync=False):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, 0o775)
    tmp = '%s.%d.tmp' % (path, os.getpid())
    payload = json.dumps(state, sort_keys=True, separators=(',', ':'), allow_nan=False)
    try:
        with open(tmp, 'w') as handle:
            handle.write(payload)
            handle.flush()
            if sync:
                os.fsync(handle.fileno())
        os.chmod(tmp, 0o664)
        os.rename(tmp, path)
        if sync:
            _fsync_dir(parent)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _load_best_state(sd_path, ram_path):
    sd_state = _read_state_file(sd_path)
    ram_state = _read_state_file(ram_path)
    if sd_state is None and ram_state is None:
        return _empty_state(), False, None
    if ram_state is None:
        return sd_state, False, sd_state
    if sd_state is None:
        return ram_state, True, None
    ram_rev = int(ram_state.get('revision', 0))
    sd_rev = int(sd_state.get('revision', 0))
    if ram_rev != sd_rev:
        if ram_rev > sd_rev:
            return ram_state, True, sd_state
        return sd_state, False, sd_state
    if ram_rev > 0 or ram_state['updated'] >= sd_state['updated']:
        return ram_state, True, sd_state
    return sd_state, False, sd_state


def _sd_behind_milestone(entries, sd_state):
    sd_entries = (sd_state or {}).get('entries') or {}
    for ckey, cur in entries.items():
        cur_order = _STAGE_ORDER.get(cur.get('stage') or 'collecting', 0)
        if cur_order <= 0:
            continue
        sd_cur = sd_entries.get(ckey)
        sd_order = _STAGE_ORDER.get((sd_cur or {}).get('stage') or 'collecting', 0)
        if cur_order > sd_order:
            return True
    return False


def record_intervals(records, now=None, sd_dir='/opt/scripta/var',
                     ram_dir='/run/blakestream', force=False):
    now = int(time.time()) if now is None else int(now)
    if not os.path.isdir(ram_dir):
        try:
            os.makedirs(ram_dir, 0o775)
        except OSError:
            pass
    lock_path = os.path.join(ram_dir, 'clock-estimates.lock')
    sd_path = os.path.join(sd_dir, 'clock-estimates.json')
    ram_path = os.path.join(ram_dir, 'clock-estimates-live.json')

    lock = open(lock_path, 'a')
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        state, had_ram, sd_state = _load_best_state(sd_path, ram_path)
        entries = state['entries']
        added = False
        milestone_crossed = False

        for rec in (records or []):
            if not isinstance(rec, dict):
                continue
            ctx = rec.get('context')
            if not isinstance(ctx, dict) or not ctx.get('clock_verified'):
                continue
            algo = canonical_algo(ctx.get('algorithm'))
            board = ctx.get('board')
            idx = ctx.get('index')
            if algo is None or isinstance(board, bool) or isinstance(idx, bool):
                continue
            try:
                board = int(board)
                idx = int(idx)
            except (TypeError, ValueError):
                continue
            if board not in (0, 1, 2) or not (8 <= idx <= 32):
                continue
            sec = _finite_nonneg(rec.get('seconds'))
            diff = _finite_nonneg(rec.get('difficulty'))
            acc = _finite_nonneg(rec.get('accepted'))
            hw = _finite_nonneg(rec.get('hw', 0))
            if sec is None or sec <= 0 or diff is None or acc is None or hw is None:
                continue
            ckey = '%d:%s:%d' % (board, algo, idx)
            cur = entries.get(ckey)
            if cur is not None and cur.get('finalized'):
                continue
            if cur is None:
                if len(entries) >= MAX_ENTRIES:
                    evict_pool = [k for k in entries.keys() if not entries[k].get('finalized')] or list(entries.keys())
                    oldest = min(evict_pool, key=lambda k: entries[k].get('updated', 0))
                    del entries[oldest]
                cur = {
                    'board': board,
                    'algo': algo,
                    'clock_index': idx,
                    'seconds': 0.0,
                    'difficulty': 0.0,
                    'accepted': 0,
                    'hw': 0,
                    'ghs': 0.0,
                    'stage': 'collecting',
                    'qualified': False,
                    'finalized': False,
                    'bridge_md5': '',
                    'updated': now,
                }
                entries[ckey] = cur
            prev_stage = cur.get('stage') or _stage_for(cur['seconds'], cur['accepted'], cur['ghs'])
            cur['seconds'] = round(cur['seconds'] + sec, 3)
            cur['difficulty'] = round(cur['difficulty'] + diff, 6)
            cur['accepted'] = int(cur['accepted'] + int(acc))
            cur['hw'] = int(cur['hw'] + int(hw))
            cur['ghs'] = round(cur['difficulty'] * HASHES_PER_DIFFICULTY / cur['seconds'] / 1e9, 4)
            new_stage = _stage_for(cur['seconds'], cur['accepted'], cur['ghs'])
            cur['stage'] = new_stage
            cur['qualified'] = bool(new_stage != 'collecting')
            cur['finalized'] = bool(new_stage == '4w')
            if _STAGE_ORDER.get(new_stage, 0) > _STAGE_ORDER.get(prev_stage, 0):
                milestone_crossed = True
            if ctx.get('bridge'):
                cur['bridge_md5'] = str(ctx.get('bridge'))[:32]
            cur['updated'] = now
            added = True

        if added:
            state['revision'] = max(
                int(state.get('revision', 0)),
                int((sd_state or {}).get('revision', 0))
            ) + 1
            state['updated'] = now
            if not state.get('started'):
                state['started'] = now

        sd_behind = _sd_behind_milestone(entries, sd_state)
        if milestone_crossed or sd_behind:
            state['pending_sd_flush'] = True

        dirty = (
            int(state.get('revision', 0)) > int(state.get('flushed_revision', 0)) or
            state['updated'] > state['flushed'] or
            bool(state.get('pending_sd_flush')) or
            sd_behind
        )
        need_flush = dirty and (force or bool(state.get('pending_sd_flush')))
        if need_flush:
            sd_payload = dict(state)
            sd_payload['flushed'] = now
            sd_payload['flushed_revision'] = int(state.get('revision', 0))
            sd_payload['pending_sd_flush'] = False
            try:
                _write_atomic(sd_path, sd_payload, sync=True)
            except (IOError, OSError):
                # Keep RAM state and pending_sd_flush=True intact so the next tick retries.
                if added or state.get('pending_sd_flush') or (not had_ram and entries):
                    try:
                        _write_atomic(ram_path, state, sync=False)
                    except (IOError, OSError):
                        pass
                raise
            state = sd_payload
            _write_atomic(ram_path, state, sync=False)
        elif added or (not had_ram and entries):
            _write_atomic(ram_path, state, sync=False)

        return state
    finally:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        except IOError:
            pass
        lock.close()


def flush_to_sd(now=None, sd_dir='/opt/scripta/var', ram_dir='/run/blakestream'):
    return record_intervals([], now=now, sd_dir=sd_dir, ram_dir=ram_dir, force=True)


def reset_estimates(board=None, now=None, sd_dir='/opt/scripta/var', ram_dir='/run/blakestream'):
    now = int(time.time()) if now is None else int(now)
    if not os.path.isdir(ram_dir):
        try:
            os.makedirs(ram_dir, 0o775)
        except OSError:
            pass
    lock_path = os.path.join(ram_dir, 'clock-estimates.lock')
    sd_path = os.path.join(sd_dir, 'clock-estimates.json')
    ram_path = os.path.join(ram_dir, 'clock-estimates-live.json')

    lock = open(lock_path, 'a')
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        state, _, sd_state = _load_best_state(sd_path, ram_path)
        if board is None:
            state['entries'] = {}
        else:
            b = int(board)
            state['entries'] = dict(
                (k, v) for k, v in state['entries'].items() if v.get('board') != b
            )
        next_rev = max(
            int(state.get('revision', 0)),
            int((sd_state or {}).get('revision', 0))
        ) + 1
        state['revision'] = next_rev
        state['flushed_revision'] = next_rev
        state['pending_sd_flush'] = False
        state['updated'] = now
        state['flushed'] = now
        _write_atomic(sd_path, state, sync=True)
        _write_atomic(ram_path, state, sync=False)
        return state
    finally:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        except IOError:
            pass
        lock.close()
