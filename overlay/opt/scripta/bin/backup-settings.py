#!/usr/bin/env python3
"""Private application-configuration backup helper.

Fixed verbs only: snapshot, restore, list, export, import, finish, rename, delete.
Stdin is a small JSON object. Every path is chosen here. This is not an
OS-image backup and it never applies network settings.
"""
from __future__ import print_function

import errno
import hashlib
import io
import json
import math
import os
import signal
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

_BIN = os.path.dirname(os.path.abspath(__file__))
if _BIN not in sys.path:
    sys.path.insert(0, _BIN)

from measured_rate_service import Service
from measured_rate_store import (
    MAX_DB_BYTES,
    MAX_PENDING_BYTES,
    MAX_PENDING_INTERVALS,
    MAX_RUNTIME_BYTES,
    StoreError,
    _exclusive,
    _read_control,
    _stale_board_interval,
    _validate_interval,
)

try:
    _TEXT = (str, unicode)  # noqa: F821
except NameError:
    _TEXT = (str,)

VERBS = ('snapshot', 'restore', 'list', 'export', 'import', 'finish', 'rename', 'delete', 'recover')
VERB_FIELDS = {
    'snapshot': ('name', 'items'),
    'restore': ('name',),
    'list': (),
    'export': ('name',),
    'import': ('name',),
    'finish': (),
    'rename': ('name', 'to'),
    'delete': ('name',),
    'recover': (),
}
NETWORK_STATUS_ARGV = ('/opt/scripta/bin/network-settings.py', 'backup')
KIND = 'blakestream-application-config'
NAME_RE_TEXT = r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'
IFACE_RE_TEXT = r'^[A-Za-z][A-Za-z0-9_.-]{0,14}$'
BASELINE_RE_TEXT = (
    r'^clock-baselines/[A-Za-z0-9][A-Za-z0-9._-]{0,63}'
    r'/[A-Za-z0-9][A-Za-z0-9._-]{0,63}/baseline\.json$'
)
GENERATION_RE_TEXT = r'^[0-9a-f]{32}$'
HEX64_RE_TEXT = r'^[0-9a-f]{64}$'
IPV4_RE_TEXT = (
    r'^(?:0|1?\d?\d|2[0-4]\d|25[0-5])'
    r'(?:\.(?:0|1?\d?\d|2[0-4]\d|25[0-5])){3}$'
)

import re
NAME_RE = re.compile(NAME_RE_TEXT)
IFACE_RE = re.compile(IFACE_RE_TEXT)
BASELINE_RE = re.compile(BASELINE_RE_TEXT)
GENERATION_RE = re.compile(GENERATION_RE_TEXT)
HEX64_RE = re.compile(HEX64_RE_TEXT)
IPV4_RE = re.compile(IPV4_RE_TEXT)
MEASURED_DB_RE = re.compile(r'^measured-rates-([0-9a-f]{32})\.sqlite$')
MEASURED_SIDE_RE = re.compile(r'^measured-rates-([0-9a-f]{32})\.sqlite-(journal|wal|shm)$')
MEASURED_STATE_RE = re.compile(r'^measured-rates-state-([0-9a-f]{32})\.json$')

CONFIG_NAMES = (
    'scripta.conf',
    'uipasswd',
    'saved-pools.json',
    'board-assignments.json',
    'miner.options.json',
    'miner.pools.json',
    'clock-profiles.json',
    'clock-rules.json',
    'failover-config.json',
    'temp-config.json',
    'clock-baseline.json',
)
HISTORY_NAMES = (
    'hashrate-history.json',
    'pool-history.json',
    'failover-events.json',
    'clock-history.json',
    'clock-estimates.json',
)
RAM_HISTORY_NAMES = HISTORY_NAMES + ('clock-history-sd-buffer.json', 'clock-estimates-live.json')
SELECTABLE = (
    tuple('etc/' + name for name in CONFIG_NAMES)
    + tuple('var/' + name for name in HISTORY_NAMES)
    + tuple('ram/' + name for name in RAM_HISTORY_NAMES)
)
LEGACY_PATHS = (
    tuple('etc/' + name for name in CONFIG_NAMES)
    + tuple('var/' + name for name in HISTORY_NAMES)
)
ENVELOPE = ('manifest.json', 'manifest.sha256')
MODES = ('dhcp', 'static', 'link-local', 'shared', 'disabled')
CACHE_NAMES = ('measured-rates-status.json', 'accepted-work-rates.json')
MAX_STDIN = 16384
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_FILES = 96
MAX_UPLOAD = 16 * 1024 * 1024
MAX_STATUS_BYTES = 262144

_fault_hook = None
_termination_requested = False
_termination_shield_depth = 0


class BackupError(Exception):
    def __init__(self, code, detail=None):
        Exception.__init__(self, code)
        self.code = code
        self.detail = detail


class _LeaveJournal(BaseException):
    """Test-only interrupt that keeps the on-disk rollback journal."""


class _TerminationRequested(Exception):
    """Controlled SIGTERM cancellation raised outside rollback recovery."""


class _TerminationShield(object):
    """Defer SIGTERM exceptions until a durable rollback has completed."""
    def __enter__(self):
        global _termination_shield_depth
        _termination_shield_depth += 1
        return self

    def __exit__(self, exc_type, exc, tb):
        global _termination_shield_depth
        _termination_shield_depth -= 1
        return False


def _handle_sigterm(_signum, _frame):
    global _termination_requested
    _termination_requested = True
    if _termination_shield_depth == 0:
        raise _TerminationRequested()


def _check_termination():
    if _termination_requested and _termination_shield_depth == 0:
        raise _TerminationRequested()


class Layout(object):
    def __init__(self, root):
        self.root = root
        self.etc = os.path.join(root, 'opt', 'scripta', 'etc')
        self.var = os.path.join(root, 'opt', 'scripta', 'var')
        self.ram = os.path.join(root, 'run', 'blakestream')
        self.private_ram = os.path.join(root, 'run', 'blakestream-backup')
        self.backup_root = os.path.join(root, 'var', 'lib', 'blakestream-backups')
        self.baselines = os.path.join(root, 'var', 'lib', 'blakestream-clock-baselines')
        self.network_restore = os.path.join(self.etc, 'network-restore.json')
        self.upload = os.path.join(self.ram, 'backup-upload.bin')
        self.export_zip = os.path.join(self.private_ram, 'backup-export.zip')
        self.incoming = os.path.join(self.backup_root, '.incoming')
        self.rollback_dir = os.path.join(self.backup_root, '.rollback')
        # Once a completed transaction has atomically moved its journal here,
        # recovery must not replay it. Deleting a tree is not atomic, so a
        # separate tombstone keeps power loss during cleanup harmless.
        self.rollback_done = os.path.join(self.backup_root, '.rollback-complete')
        # A published delete is first renamed here and fsynced.  Recursive
        # cleanup can then be retried without making the deleted backup visible
        # again after a power loss.
        self.delete_done = os.path.join(self.backup_root, '.delete-complete')
        self.lock_path = os.path.join(self.private_ram, 'backup-settings.lock')
        self.pool_lock_path = os.path.join(self.ram, 'pool-settings.lock')
        self.history_lock_path = os.path.join(self.ram, 'combined-history.lock')
        self.firmware_pid_path = os.path.join(root, 'run', 'blakestream-firmware', 'bkb-firmware.pid')


def _service_root(layout):
    if os.path.abspath(layout.root) == os.path.abspath(os.sep):
        return ''
    return layout.root


def _hook(step):
    hook = _fault_hook
    if hook is not None:
        hook(step)


def _json_bytes(value):
    text = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    return (text + '\n').encode('ascii')


def _sha256(blob):
    return hashlib.sha256(blob).hexdigest()


def _is_text(value):
    return isinstance(value, _TEXT)


def _within(parent, path):
    parent_real = os.path.realpath(parent)
    path_real = os.path.realpath(path)
    return path_real == parent_real or path_real.startswith(parent_real + os.sep)


def _reject_symlink(path):
    current = os.path.abspath(path)
    while current != os.path.dirname(current):
        if os.path.islink(current):
            raise BackupError('symlink')
        current = os.path.dirname(current)


def _same_inode(left, right):
    return left.st_dev == right.st_dev and left.st_ino == right.st_ino


def _open_verified_directory(path):
    """Open an existing directory without following its final component."""
    _reject_symlink(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        raise BackupError('io')
    try:
        opened = os.fstat(fd)
        named = os.lstat(path)
        if (not stat.S_ISDIR(opened.st_mode) or not stat.S_ISDIR(named.st_mode)
                or not _same_inode(opened, named)):
            raise BackupError('io')
        return fd, opened
    except Exception:
        os.close(fd)
        raise


def _fsync_directory(path):
    """Durably order a directory entry change without following symlinks."""
    fd, _info = _open_verified_directory(path)
    try:
        os.fsync(fd)
    except (IOError, OSError):
        raise BackupError('io')
    finally:
        os.close(fd)


def _mkdir(path, mode):
    _reject_symlink(path)
    if os.path.isdir(path) and not os.path.islink(path):
        return
    if os.path.exists(path):
        raise BackupError('io')
    parent = os.path.dirname(path)
    if parent and parent != path and not os.path.isdir(parent):
        _mkdir(parent, mode)
    _reject_symlink(parent)
    os.mkdir(path, mode)
    os.chmod(path, mode)
    # A file fsync inside a newly created directory does not make the new
    # directory entry durable in its own parent. Persist both levels before a
    # transaction can retire its rollback journal.
    _fsync_directory(path)
    if parent and parent != path:
        _fsync_directory(parent)


def _read_nofollow_info(path, limit):
    pre = _lstat_optional(path, 'io')
    if pre is None or not stat.S_ISREG(pre.st_mode) or pre.st_nlink != 1:
        raise BackupError('io')
    parent_fd, _parent_info = _open_verified_directory(os.path.dirname(path))
    try:
        try:
            open_flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0)
            fd = os.open(path, open_flags)
        except OSError:
            raise BackupError('io')
        try:
            info = os.fstat(fd)
            named = os.lstat(path)
            if (not stat.S_ISREG(info.st_mode) or not stat.S_ISREG(named.st_mode)
                    or not _same_inode(info, named)
                    or info.st_nlink != 1 or named.st_nlink != 1):
                raise BackupError('io')
            if info.st_size > limit:
                raise BackupError('limit')
            chunks = []
            got = 0
            while got < info.st_size:
                block = os.read(fd, min(65536, info.st_size - got))
                if not block:
                    break
                got += len(block)
                if got > limit:
                    raise BackupError('limit')
                chunks.append(block)
            if got != info.st_size:
                raise BackupError('io')
            return b''.join(chunks), info
        finally:
            os.close(fd)
    finally:
        os.close(parent_fd)


def _read_nofollow(path, limit):
    return _read_nofollow_info(path, limit)[0]


def _valid_mtime(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if math.isnan(value) or math.isinf(value) or value < 0 or value > 4102444800:
        return None
    return float(value)


def _valid_local_mtime(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if math.isnan(value) or math.isinf(value) or value < -2147483648 or value > 4102444800:
        return None
    return float(value)


def _write_replace(path, blob, mode, owner=None, mtime=None, mtime_ns=None, allow_negative_mtime=False):
    parent = os.path.dirname(path)
    _mkdir(parent, 0o755)
    _reject_symlink(parent)
    _reject_symlink(path)
    parent_fd, parent_info = _open_verified_directory(parent)
    existing = None
    if os.path.lexists(path):
        existing = os.lstat(path)
        if not stat.S_ISREG(existing.st_mode):
            os.close(parent_fd)
            raise BackupError('io')
    wanted_owner = owner if owner is not None else (
        (existing.st_uid, existing.st_gid) if existing is not None
        else (parent_info.st_uid, parent_info.st_gid)
    )
    tmp_fd = None
    tmp = None
    tmp_info = None
    renamed = False
    try:
        tmp_fd, tmp = tempfile.mkstemp(prefix='.' + os.path.basename(path) + '.bktmp.',
                                       dir=parent)
        tmp_info = os.fstat(tmp_fd)
        if not stat.S_ISREG(tmp_info.st_mode):
            raise BackupError('io')
        offset = 0
        while offset < len(blob):
            written = os.write(tmp_fd, blob[offset:])
            if written <= 0:
                raise OSError('short backup write')
            offset += written
        # Finalize metadata and contents while the random temporary name is
        # still unpublished. The descriptor remains authoritative even if a
        # web writer unlinks or replaces that name before the inode check.
        if os.geteuid() == 0:
            os.fchown(tmp_fd, wanted_owner[0], wanted_owner[1])
        os.fchmod(tmp_fd, mode & 0o666)
        if mtime is not None:
            valid_mt = _valid_local_mtime(mtime) if allow_negative_mtime else _valid_mtime(mtime)
        else:
            valid_mt = None
        valid_ns = None
        if (allow_negative_mtime and mtime_ns is not None and sys.version_info[0] >= 3
                and isinstance(mtime_ns, int) and not isinstance(mtime_ns, bool)
                and -2147483648 * 1000000000 <= mtime_ns <= 4102444800 * 1000000000):
            valid_ns = mtime_ns
        if valid_ns is not None or valid_mt is not None:
            if os.utime in getattr(os, 'supports_fd', ()):
                if valid_ns is not None:
                    os.utime(tmp_fd, ns=(valid_ns, valid_ns))
                else:
                    os.utime(tmp_fd, (valid_mt, valid_mt))
            else:
                pre_utime = os.lstat(tmp)
                if not stat.S_ISREG(pre_utime.st_mode) or not _same_inode(tmp_info, pre_utime):
                    raise BackupError('io')
                if valid_ns is not None:
                    os.utime(tmp, ns=(valid_ns, valid_ns))
                else:
                    os.utime(tmp, (valid_mt, valid_mt))
        os.fsync(tmp_fd)
        named_tmp = os.lstat(tmp)
        named_parent = os.lstat(parent)
        if (not stat.S_ISREG(named_tmp.st_mode) or not _same_inode(tmp_info, named_tmp)
                or not _same_inode(parent_info, named_parent)):
            raise BackupError('io')
        os.rename(tmp, path)
        renamed = True
        named_target = os.lstat(path)
        if not stat.S_ISREG(named_target.st_mode) or not _same_inode(tmp_info, named_target):
            raise BackupError('io')
        os.fsync(parent_fd)
    except BackupError:
        raise
    except (IOError, OSError):
        raise BackupError('io')
    finally:
        if tmp_fd is not None:
            os.close(tmp_fd)
        if not renamed and tmp is not None and tmp_info is not None:
            try:
                named_tmp = os.lstat(tmp)
                if stat.S_ISREG(named_tmp.st_mode) and _same_inode(tmp_info, named_tmp):
                    os.unlink(tmp)
            except OSError:
                pass
        try:
            os.close(parent_fd)
        except OSError:
            pass


def _unlink_file(path):
    info = _lstat_optional(path, 'io')
    if info is None:
        return
    if not stat.S_ISREG(info.st_mode):
        raise BackupError('io')
    parent_fd, parent_info = _open_verified_directory(os.path.dirname(path))
    try:
        named_parent = os.lstat(os.path.dirname(path))
        named = os.lstat(path)
        if (not _same_inode(parent_info, named_parent) or
                not stat.S_ISREG(named.st_mode) or stat.S_ISLNK(named.st_mode)):
            raise BackupError('io')
        os.unlink(path)
        os.fsync(parent_fd)
    except BackupError:
        raise
    except (IOError, OSError):
        raise BackupError('io')
    finally:
        os.close(parent_fd)


def archive_path_ok(path):
    if not _is_text(path) or len(path) > 180 or '\\' in path or '\x00' in path:
        return False
    if path == 'network/portable.json':
        return True
    if path in ('measured/control.json', 'measured/history.sqlite', 'measured/pending.json'):
        return True
    if path.startswith('etc/'):
        return path[4:] in CONFIG_NAMES and '/' not in path[4:]
    if path.startswith('var/'):
        return path[4:] in HISTORY_NAMES and '/' not in path[4:]
    if path.startswith('ram/'):
        return path[4:] in RAM_HISTORY_NAMES and '/' not in path[4:]
    return BASELINE_RE.match(path) is not None


def _key_ok(key):
    if not _is_text(key) or len(key) > 220 or '\\' in key or '\x00' in key:
        return False
    if key.startswith('etc/'):
        name = key[4:]
        return '/' not in name and (name in CONFIG_NAMES or name == 'network-restore.json')
    if key.startswith('var/'):
        name = key[4:]
        if '/' in name:
            return False
        if name in HISTORY_NAMES or name == 'measured-rates-control.json':
            return True
        return MEASURED_DB_RE.match(name) is not None or MEASURED_SIDE_RE.match(name) is not None
    if key.startswith('ram/'):
        name = key[4:]
        if '/' in name:
            return False
        if name in RAM_HISTORY_NAMES or name in CACHE_NAMES:
            return True
        return (
            MEASURED_DB_RE.match(name) is not None
            or MEASURED_SIDE_RE.match(name) is not None
            or MEASURED_STATE_RE.match(name) is not None
        )
    return BASELINE_RE.match(key) is not None


def _key_for(layout, path):
    absolute = os.path.abspath(path)
    mapping = (
        (os.path.abspath(layout.etc), 'etc'),
        (os.path.abspath(layout.var), 'var'),
        (os.path.abspath(layout.ram), 'ram'),
        (os.path.abspath(layout.baselines), 'clock-baselines'),
    )
    for root, prefix in mapping:
        lead = root + os.sep
        if absolute.startswith(lead):
            key = prefix + '/' + absolute[len(lead):].replace(os.sep, '/')
            if _key_ok(key):
                return key
            break
    raise BackupError('io')


def _path_for_key(layout, key):
    if not _key_ok(key):
        raise BackupError('rollback-failed')
    if key.startswith('etc/'):
        return os.path.join(layout.etc, key[4:])
    if key.startswith('var/'):
        return os.path.join(layout.var, key[4:])
    if key.startswith('ram/'):
        return os.path.join(layout.ram, key[4:])
    if key.startswith('clock-baselines/'):
        return os.path.join(layout.baselines, *key.split('/')[1:])
    raise BackupError('rollback-failed')


def _dest_for_archive(layout, archive_path):
    if not archive_path_ok(archive_path) or archive_path.startswith('measured/') or archive_path == 'network/portable.json':
        raise BackupError('unsafe-archive')
    if archive_path.startswith('etc/'):
        return os.path.join(layout.etc, archive_path[4:])
    if archive_path.startswith('var/'):
        return os.path.join(layout.var, archive_path[4:])
    if archive_path.startswith('ram/'):
        return os.path.join(layout.ram, archive_path[4:])
    return os.path.join(layout.baselines, *archive_path.split('/')[1:])


def _mode_for(path):
    if path == 'etc/uipasswd':
        return 0o600
    return 0o664


class _Change(object):
    def __init__(self, path, blob, mode, mtime=None):
        self.path = path
        self.blob = blob
        self.mode = mode
        self.mtime = mtime


def _lstat_optional(path, code='io'):
    try:
        info = os.lstat(path)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return None
        raise BackupError(code)
    if stat.S_ISLNK(info.st_mode):
        raise BackupError('symlink')
    return info


class _Journal(object):
    def __init__(self, layout):
        self.layout = layout
        self.directory = layout.rollback_dir
        self.entries = []

    def capture(self, change):
        key = _key_for(self.layout, change.path)
        index = len(self.entries)
        entry = {'key': key, 'existed': False, 'mode': 0o664, 'file': None}
        path = change.path
        info = _lstat_optional(path, 'io')
        if info is not None:
            if not stat.S_ISREG(info.st_mode):
                raise BackupError('io')
            blob, finfo = _read_nofollow_info(path, MAX_FILE_BYTES)
            name = '%04d' % index
            _write_replace(os.path.join(self.directory, name), blob, 0o600)
            entry['existed'] = True
            entry['mode'] = finfo.st_mode & 0o666
            entry['uid'] = finfo.st_uid
            entry['gid'] = finfo.st_gid
            entry['mtime'] = float(finfo.st_mtime)
            if hasattr(finfo, 'st_mtime_ns'):
                entry['mtime_ns'] = int(finfo.st_mtime_ns)
            entry['file'] = name
        self.entries.append(entry)

    def commit(self):
        _write_replace(os.path.join(self.directory, 'journal.json'), _json_bytes({
            'v': 1,
            'entries': self.entries,
        }), 0o600)


def _discard_tree(path, parent):
    info = _lstat_optional(path, 'io')
    if info is None:
        return
    if not _within(parent, path):
        raise BackupError('symlink')
    try:
        if stat.S_ISDIR(info.st_mode):
            for name in os.listdir(path):
                _discard_tree(os.path.join(path, name), path)
            # Persist all child removals before removing this directory, then
            # persist the removal in its parent.  This makes recursive cleanup
            # durable at every namespace level rather than only at the root.
            _fsync_directory(path)
            os.rmdir(path)
            _fsync_directory(os.path.dirname(path))
        elif stat.S_ISREG(info.st_mode):
            _unlink_file(path)
        else:
            raise BackupError('io')
    except BackupError:
        raise
    except (IOError, OSError):
        raise BackupError('io')


def _commit_rollback_removal(layout):
    """Atomically retire a journal before recursively deleting its files.

    A crash while removing `.rollback` in place can leave journal.json but
    remove one of the captured files, making boot recovery impossible. Rename
    the complete journal to a non-recovery tombstone and fsync the parent first;
    cleanup of that tombstone is then safely retryable.
    """
    if _lstat_optional(layout.rollback_done, 'rollback-failed') is not None:
        _discard_tree(layout.rollback_done, layout.backup_root)
        _fsync_directory(layout.backup_root)
    if _lstat_optional(layout.rollback_dir, 'rollback-failed') is None:
        return
    os.rename(layout.rollback_dir, layout.rollback_done)
    _fsync_directory(layout.backup_root)
    _hook('restore-journal-retired')
    if _lstat_optional(layout.rollback_done, 'rollback-failed') is not None:
        _discard_tree(layout.rollback_done, layout.backup_root)
        _fsync_directory(layout.backup_root)


def _recover_rollback_impl(layout):
    directory = layout.rollback_dir
    dir_info = _lstat_optional(directory, 'rollback-failed')
    if dir_info is None:
        return
    if not stat.S_ISDIR(dir_info.st_mode) or not _within(layout.backup_root, directory):
        raise BackupError('symlink')
    journal_path = os.path.join(directory, 'journal.json')
    try:
        j_info = os.lstat(journal_path)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            _commit_rollback_removal(layout)
            return
        raise BackupError('rollback-failed')
    if stat.S_ISLNK(j_info.st_mode) or not stat.S_ISREG(j_info.st_mode):
        raise BackupError('rollback-failed')
    try:
        parsed = json.loads(_read_nofollow(journal_path, 262144).decode('utf-8'))
    except (BackupError, ValueError, UnicodeError):
        raise BackupError('rollback-failed')
    if not isinstance(parsed, dict) or parsed.get('v') != 1 or not isinstance(parsed.get('entries'), list):
        raise BackupError('rollback-failed')
    if len(parsed['entries']) > MAX_ARCHIVE_FILES + 32:
        raise BackupError('rollback-failed')
    for entry in reversed(parsed['entries']):
        if not isinstance(entry, dict):
            raise BackupError('rollback-failed')
        path = _path_for_key(layout, entry.get('key'))
        if entry.get('existed') is True:
            name = entry.get('file')
            if not _is_text(name) or not re.match(r'^[0-9]{4}$', name):
                raise BackupError('rollback-failed')
            blob = _read_nofollow(os.path.join(directory, name), MAX_FILE_BYTES)
            mode = entry.get('mode')
            if isinstance(mode, bool) or not isinstance(mode, int):
                mode = 0o664
            uid = entry.get('uid')
            gid = entry.get('gid')
            if (isinstance(uid, bool) or not isinstance(uid, int) or uid < 0
                    or isinstance(gid, bool) or not isinstance(gid, int) or gid < 0):
                owner = _canonical_restore_owner(layout, path)
            else:
                owner = (uid, gid)
            mtime = _valid_local_mtime(entry.get('mtime'))
            raw_ns = entry.get('mtime_ns')
            mtime_ns = (raw_ns if (isinstance(raw_ns, int) and not isinstance(raw_ns, bool)
                                   and -2147483648 * 1000000000 <= raw_ns <= 4102444800 * 1000000000)
                        else None)
            _write_replace(path, blob, mode & 0o666, owner=owner, mtime=mtime, mtime_ns=mtime_ns, allow_negative_mtime=True)
        elif entry.get('existed') is False:
            try:
                rinfo = os.lstat(path)
            except OSError as exc:
                if exc.errno == errno.ENOENT:
                    continue
                raise BackupError('rollback-failed')
            if stat.S_ISLNK(rinfo.st_mode) or not stat.S_ISREG(rinfo.st_mode):
                raise BackupError('rollback-failed')
            _unlink_file(path)
        else:
            raise BackupError('rollback-failed')
    _commit_rollback_removal(layout)


def recover_rollback(layout):
    # Never let a second TERM interrupt restoration of the pre-operation
    # journal. SIGKILL or power loss can still stop it; the boot recovery verb
    # will replay the same durable journal again.
    with _TerminationShield():
        result = _recover_rollback_impl(layout)
    _check_termination()
    return result


def _recover_pending(layout, pool_locked=False, history_locked=False):
    has_rollback = _lstat_optional(layout.rollback_dir, 'rollback-failed') is not None
    has_done = (_lstat_optional(layout.rollback_done, 'rollback-failed') is not None or
                _lstat_optional(layout.delete_done, 'rollback-failed') is not None)
    if not (has_rollback or has_done):
        return
    if has_rollback and _firmware_job_active(layout):
        raise BackupError('firmware-busy')
    if has_rollback and not pool_locked:
        with _PoolLock(layout.pool_lock_path):
            if _firmware_job_active(layout):
                raise BackupError('firmware-busy')
            with _PoolLock(layout.history_lock_path, busy_code='busy', root_owned=True):
                _recover_pending(layout, pool_locked=True, history_locked=True)
        return
    if has_rollback and not history_locked:
        with _PoolLock(layout.history_lock_path, busy_code='busy', root_owned=True):
            _recover_pending(layout, pool_locked=True, history_locked=True)
        return
    service = Service(_service_root(layout))
    with service.locked(wait=True):
        with _exclusive(service.ram, service.sd):
            # A tombstone means the live-state decision was already committed;
            # it is never a rollback source and can only be discarded.
            if _lstat_optional(layout.rollback_done, 'rollback-failed') is not None:
                with _TerminationShield():
                    _discard_tree(layout.rollback_done, layout.backup_root)
                    _fsync_directory(layout.backup_root)
                _check_termination()
            if _lstat_optional(layout.delete_done, 'rollback-failed') is not None:
                with _TerminationShield():
                    _discard_tree(layout.delete_done, layout.backup_root)
                    _fsync_directory(layout.backup_root)
                _check_termination()
            if _lstat_optional(layout.rollback_dir, 'rollback-failed') is not None:
                recover_rollback(layout)


def _apply_plan(layout, changes):
    _check_termination()
    if len(changes) > MAX_ARCHIVE_FILES + 32:
        raise BackupError('limit')
    _mkdir(layout.rollback_dir, 0o700)
    # The journal directory itself must reach stable storage before any live
    # destination can be changed.
    _fsync_directory(layout.backup_root)
    journal = _Journal(layout)
    try:
        for change in changes:
            _check_termination()
            journal.capture(change)
        journal.commit()
        _check_termination()
    except _TerminationRequested:
        with _TerminationShield():
            _commit_rollback_removal(layout)
        raise
    except BackupError:
        with _TerminationShield():
            _commit_rollback_removal(layout)
        raise
    except (IOError, OSError):
        with _TerminationShield():
            _commit_rollback_removal(layout)
        raise BackupError('io')
    try:
        for change in changes:
            _check_termination()
            _hook('restore-write')
            if change.blob is None:
                _unlink_file(change.path)
                if change.path.startswith(os.path.abspath(layout.baselines) + os.sep):
                    _prune_empty(os.path.dirname(change.path), layout.baselines)
            else:
                _write_replace(change.path, change.blob, change.mode,
                               owner=_canonical_restore_owner(layout, change.path),
                               mtime=change.mtime)
            _hook('restore-wrote')
            _check_termination()
    except _LeaveJournal:
        raise
    except Exception as failure:
        try:
            recover_rollback(layout)
        except BackupError as exc:
            if exc.code == 'rollback-failed':
                raise
            raise BackupError('rollback-failed')
        except (IOError, OSError):
            raise BackupError('rollback-failed')
        if isinstance(failure, _TerminationRequested):
            raise BackupError('busy')
        raise BackupError('rollback')
    # Retire the rollback name atomically while TERM is deferred. If TERM was
    # received during this commit cleanup, report it only after `.rollback` is
    # durably gone so boot cannot mistake a partial deletion for a journal.
    with _TerminationShield():
        _commit_rollback_removal(layout)
    _check_termination()


def _prune_empty(path, stop):
    stop = os.path.abspath(stop)
    while os.path.abspath(path).startswith(stop + os.sep):
        parent = os.path.dirname(path)
        try:
            os.rmdir(path)
        except OSError:
            return
        # The removed baseline directory is part of the same transaction as
        # the file deletion. Persist its parent entry before retiring rollback.
        _fsync_directory(parent)
        path = parent


class _Lock(object):
    def __init__(self, path):
        self.path = path
        self.handle = None

    def __enter__(self):
        parent = os.path.dirname(self.path)
        _mkdir(parent, 0o750)
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
        fd = os.open(self.path, flags, 0o600)
        self.handle = os.fdopen(fd, 'a')
        try:
            import fcntl
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        except (IOError, OSError):
            self.handle.close()
            raise BackupError('io')
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.handle is not None:
            try:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            except (IOError, OSError):
                pass
            self.handle.close()
        return False


class _PoolLock(object):
    """Non-blocking exclusive coordination on shared pool/history lock files."""
    def __init__(self, path, busy_code='pool-busy', root_owned=False):
        self.path = path
        self.busy_code = busy_code
        self.root_owned = root_owned
        self.handle = None

    def __enter__(self):
        parent = os.path.dirname(self.path)
        _mkdir(parent, 0o775)
        _reject_symlink(self.path)
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
        try:
            fd = os.open(self.path, flags, 0o660)
        except OSError:
            raise BackupError('io')
        try:
            info = os.fstat(fd)
            named = os.lstat(self.path)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                    not stat.S_ISREG(named.st_mode) or named.st_nlink != 1 or
                    not _same_inode(info, named)):
                os.close(fd)
                raise BackupError('symlink')
            if os.geteuid() == 0:
                import pwd
                pw = pwd.getpwnam('www-data')
                want_uid = 0 if self.root_owned else pw.pw_uid
                if info.st_uid != want_uid or info.st_gid != pw.pw_gid:
                    os.fchown(fd, want_uid, pw.pw_gid)
                os.fchmod(fd, 0o660)
            elif (info.st_mode & 0o777) != 0o660 and info.st_uid == os.geteuid():
                os.fchmod(fd, 0o660)
            self.handle = os.fdopen(fd, 'r+')
        except BackupError:
            raise
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise BackupError('io')
        try:
            import fcntl
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (IOError, OSError):
            self.handle.close()
            self.handle = None
            raise BackupError(self.busy_code)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.handle is not None:
            try:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            except (IOError, OSError):
                pass
            self.handle.close()
            self.handle = None
        return False


def _firmware_job_active(layout):
    path = layout.firmware_pid_path
    try:
        info = os.lstat(path)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return False
        return True
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return True
    if info.st_size <= 0 or info.st_size > 64:
        return True
    try:
        with open(path, 'r') as handle:
            raw = handle.read(65)
    except (IOError, OSError):
        return True
    if len(raw) > 64:
        return True
    stripped = raw.strip()
    if not stripped or not stripped.isdigit():
        return True
    pid = int(stripped)
    if pid <= 1:
        return True
    try:
        os.lstat('/proc/%d' % pid)
        return True
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return False
        return True


def _prepare(layout):
    for path in (layout.etc, layout.var, layout.ram, layout.private_ram,
                 layout.baselines, layout.backup_root):
        if os.path.islink(path):
            raise BackupError('symlink')
    if not os.path.isdir(layout.etc):
        raise BackupError('io')
    _mkdir(layout.var, 0o775)
    _mkdir(layout.ram, 0o775)
    _mkdir(layout.private_ram, 0o750)
    _mkdir(layout.backup_root, 0o700)
    if os.geteuid() == 0:
        os.chown(layout.private_ram, 0, 33)
        os.chown(layout.backup_root, 0, 0)
    os.chmod(layout.private_ram, 0o750)
    os.chmod(layout.backup_root, 0o700)


def _canonical_restore_owner(layout, path):
    """Return the owner for flat dashboard-managed restore destinations."""
    absolute = os.path.abspath(path)
    for directory in (layout.etc, layout.var, layout.ram):
        root = os.path.abspath(directory)
        if os.path.dirname(absolute) == root:
            return (33, 33)
    return None


def _name_ok(name):
    return _is_text(name) and NAME_RE.match(name) is not None


def _backup_dir(layout, name):
    if not _name_ok(name):
        raise BackupError('invalid-name')
    path = os.path.join(layout.backup_root, name)
    if os.path.islink(path):
        raise BackupError('symlink')
    if os.path.exists(path) and not _within(layout.backup_root, path):
        raise BackupError('symlink')
    return path


def _parse_items(items):
    if items is None:
        return []
    if not isinstance(items, list) or len(items) > 64:
        raise BackupError('invalid-request')
    selected = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or set(item.keys()) - set(('name', 'selected')):
            raise BackupError('invalid-request')
        name = item.get('name')
        if not _is_text(name) or name not in SELECTABLE or name in seen:
            raise BackupError('invalid-request')
        seen.add(name)
        selected_flag = item.get('selected', False)
        if not isinstance(selected_flag, bool):
            raise BackupError('invalid-request')
        if selected_flag:
            selected.append(name)
    return selected


def _ipv4(value, allow_none):
    if value is None and allow_none:
        return None
    if not _is_text(value) or IPV4_RE.match(value) is None:
        raise BackupError('network')
    return value


def portable_from_status(status):
    if not isinstance(status, dict) or status.get('ok') is not True:
        raise BackupError('network')
    interfaces = status.get('interfaces')
    if not isinstance(interfaces, list) or len(interfaces) > 8:
        raise BackupError('network')
    cleaned = []
    for item in interfaces:
        if not isinstance(item, dict):
            raise BackupError('network')
        interface = item.get('interface')
        if not _is_text(interface) or IFACE_RE.match(interface) is None:
            raise BackupError('network')
        mode = item.get('mode')
        if mode is not None and (not _is_text(mode) or mode not in MODES):
            raise BackupError('network')
        prefix = item.get('prefix')
        if prefix is not None and (isinstance(prefix, bool) or not isinstance(prefix, int) or prefix < 0 or prefix > 32):
            raise BackupError('network')
        dns = item.get('dns')
        if not isinstance(dns, list) or len(dns) > 4:
            raise BackupError('network')
        saved = item.get('saved')
        if not isinstance(saved, bool):
            raise BackupError('network')
        cleaned.append({
            'interface': interface,
            'mode': mode,
            'address': _ipv4(item.get('address'), True),
            'prefix': prefix,
            'gateway': _ipv4(item.get('gateway'), True),
            'dns': [_ipv4(entry, False) for entry in dns],
            'saved': saved,
        })
    return {'v': 1, 'kind': 'network-portable', 'interfaces': cleaned}


def _parse_portable_blob(blob, code):
    try:
        parsed = json.loads(blob.decode('utf-8'))
    except (ValueError, UnicodeError, AttributeError):
        raise BackupError(code)
    if (
        not isinstance(parsed, dict)
        or set(parsed.keys()) != set(('v', 'kind', 'interfaces'))
        or parsed.get('v') != 1
        or parsed.get('kind') != 'network-portable'
    ):
        raise BackupError(code)
    try:
        cleaned = portable_from_status({'ok': True, 'interfaces': parsed.get('interfaces')})
    except BackupError:
        raise BackupError(code)
    return cleaned


def default_network_status():
    try:
        proc = subprocess.Popen(
            list(NETWORK_STATUS_ARGV),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out, _err = proc.communicate(b'{}')
    except (OSError, IOError):
        raise BackupError('network')
    if out is None or len(out) > MAX_STATUS_BYTES:
        raise BackupError('network')
    try:
        parsed = json.loads(out.decode('utf-8'))
    except (ValueError, UnicodeError):
        raise BackupError('network')
    return parsed


def _read_optional_info(path, limit, code):
    info = _lstat_optional(path, code)
    if info is None:
        return (None, None)
    if not stat.S_ISREG(info.st_mode):
        raise BackupError(code)
    return _read_nofollow_info(path, limit)


def _read_optional(path, limit, code):
    return _read_optional_info(path, limit, code)[0]


def _collect_exact(root, names, prefix, budget=MAX_ARCHIVE_BYTES, mtimes=None, mtime_ns=None):
    files = {}
    root_info = _lstat_optional(root, 'io')
    if root_info is None:
        return files
    if not stat.S_ISDIR(root_info.st_mode):
        raise BackupError('io')
    for name in names:
        path = os.path.join(root, name)
        blob, info = _read_optional_info(path, min(MAX_FILE_BYTES, budget), 'io')
        if blob is not None:
            key = prefix + name
            files[key] = blob
            if mtimes is not None and info is not None:
                mtimes[key] = float(info.st_mtime)
            if mtime_ns is not None and info is not None and hasattr(info, 'st_mtime_ns'):
                mtime_ns[key] = int(info.st_mtime_ns)
            budget -= len(blob)
    return files


def _walk_baselines(layout, read, budget=MAX_ARCHIVE_BYTES):
    root = layout.baselines
    found = {}
    root_info = _lstat_optional(root, 'io')
    if root_info is None:
        return found
    if not stat.S_ISDIR(root_info.st_mode):
        raise BackupError('symlink')
    try:
        campaigns = sorted(os.listdir(root))
    except OSError:
        raise BackupError('io')
    for campaign in campaigns:
        if NAME_RE.match(campaign) is None:
            continue
        campaign_path = os.path.join(root, campaign)
        c_info = _lstat_optional(campaign_path, 'io')
        if c_info is None or not stat.S_ISDIR(c_info.st_mode):
            continue
        try:
            algorithms = sorted(os.listdir(campaign_path))
        except OSError:
            raise BackupError('io')
        for algorithm in algorithms:
            if NAME_RE.match(algorithm) is None:
                continue
            algorithm_path = os.path.join(campaign_path, algorithm)
            a_info = _lstat_optional(algorithm_path, 'io')
            if a_info is None or not stat.S_ISDIR(a_info.st_mode):
                continue
            baseline = os.path.join(algorithm_path, 'baseline.json')
            b_info = _lstat_optional(baseline, 'io')
            if b_info is None:
                continue
            if not stat.S_ISREG(b_info.st_mode):
                raise BackupError('symlink')
            key = 'clock-baselines/%s/%s/baseline.json' % (campaign, algorithm)
            if read:
                found[key] = _read_nofollow(baseline, min(MAX_FILE_BYTES, budget))
                budget -= len(found[key])
            else:
                found[key] = baseline
    return found


def _sqlite_consistent(blob, journal):
    if len(blob) > MAX_DB_BYTES:
        raise BackupError('limit')
    tmp = tempfile.mkdtemp(prefix='bkb-backup-db-')
    path = os.path.join(tmp, 'history.sqlite')
    try:
        with open(path, 'wb') as handle:
            handle.write(blob)
        os.chmod(path, 0o600)
        if journal:
            with open(path + '-journal', 'wb') as handle:
                handle.write(journal)
            os.chmod(path + '-journal', 0o600)
        conn = sqlite3.connect(path)
        try:
            checked = conn.execute('PRAGMA quick_check').fetchone()
            if checked is None or checked[0] != 'ok':
                raise BackupError('measured')
            rows = {}
            for key, value in conn.execute('select key, value from meta'):
                rows[key] = value
        except sqlite3.Error:
            raise BackupError('measured')
        finally:
            conn.close()
        if os.path.exists(path + '-journal'):
            try:
                os.unlink(path + '-journal')
            except OSError:
                raise BackupError('measured')
        normalized = _read_nofollow(path, MAX_DB_BYTES)
        return normalized, rows
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _nonneg_int(value, code):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 1000000000:
        raise BackupError(code)
    return value


def _pending_document(control, sequence, state_blob, code):
    if state_blob and len(state_blob) > MAX_PENDING_BYTES + MAX_RUNTIME_BYTES + 8192:
        raise BackupError(code)
    intervals = []
    next_seq = sequence + 1
    dropped = 0
    pending_since = None
    if state_blob:
        try:
            parsed = json.loads(state_blob.decode('utf-8'))
        except (ValueError, UnicodeError):
            raise BackupError(code)
        if not isinstance(parsed, dict) or parsed.get('generation') != control['generation']:
            raise BackupError(code)
        allowed = set((
            'v', 'generation', 'next_seq', 'dropped', 'pending_since',
            'intervals', 'runtime', 'io_error',
        ))
        if set(parsed.keys()) - allowed:
            raise BackupError(code)
        raw_items = parsed.get('intervals')
        if not isinstance(raw_items, list):
            raise BackupError(code)
        for item in raw_items:
            if not isinstance(item, dict):
                raise BackupError(code)
            seq = item.get('seq')
            if isinstance(seq, bool) or not isinstance(seq, int):
                raise BackupError(code)
            if seq <= sequence:
                continue
            try:
                if _stale_board_interval(item.get('interval'), control['board_ids']):
                    continue
                interval = _validate_interval(item.get('interval'), control['board_ids'])
            except StoreError:
                raise BackupError(code)
            intervals.append({'seq': seq, 'interval': interval})
        if len(intervals) > MAX_PENDING_INTERVALS:
            raise BackupError(code)
        stored_next = parsed.get('next_seq')
        if isinstance(stored_next, bool) or not isinstance(stored_next, int):
            raise BackupError(code)
        next_seq = stored_next
        if 'dropped' in parsed and parsed.get('dropped') is not None:
            dropped = _nonneg_int(parsed.get('dropped'), code)
        pending_since = parsed.get('pending_since')
        if pending_since is not None:
            if isinstance(pending_since, bool) or not isinstance(pending_since, (int, float)):
                raise BackupError(code)
            pending_since = float(pending_since)
            if pending_since < 0 or pending_since != pending_since or pending_since == float('inf'):
                raise BackupError(code)
    seqs = []
    for item in intervals:
        if item['seq'] in seqs or item['seq'] >= next_seq:
            raise BackupError(code)
        seqs.append(item['seq'])
    if next_seq <= sequence:
        raise BackupError(code)
    document = {
        'v': 1,
        'generation': control['generation'],
        'next_seq': next_seq,
        'dropped': dropped,
        'pending_since': pending_since,
        'intervals': intervals,
    }
    encoded = _json_bytes(document)
    if len(encoded) > MAX_PENDING_BYTES + 4096:
        raise BackupError('limit')
    return document


def _control_blob(control):
    return _json_bytes({
        'v': 1,
        'generation': control['generation'],
        'target': control['target'],
        'board_ids': {
            '0': control['board_ids']['0'],
            '1': control['board_ids']['1'],
            '2': control['board_ids']['2'],
        },
        'salt': control['salt'],
    })


def _load_control_blob(blob, code):
    if len(blob) > 8192:
        raise BackupError(code)
    tmp = tempfile.mkdtemp(prefix='bkb-backup-control-')
    try:
        with open(os.path.join(tmp, 'measured-rates-control.json'), 'wb') as handle:
            handle.write(blob)
        try:
            control = _read_control(tmp)
        except StoreError:
            raise BackupError(code)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not control:
        raise BackupError(code)
    return control


def _collect_measured(layout):
    service = Service(_service_root(layout))
    try:
        lock = service.locked(wait=True)
    except StoreError as exc:
        if 'busy' in str(exc).lower():
            raise BackupError('busy')
        raise BackupError('measured')
    copied = None
    try:
        with lock:
            with _exclusive(service.ram, service.sd):
                try:
                    control = _read_control(service.sd)
                except StoreError:
                    raise BackupError('measured')
                if control is None:
                    return {}
                directory = service.sd if control['target'] == 'SD' else service.ram
                generation = control['generation']
                db_path = os.path.join(directory, 'measured-rates-%s.sqlite' % generation)
                for suffix in ('-wal', '-shm'):
                    if _lstat_optional(db_path + suffix, 'measured') is not None:
                        raise BackupError('measured')
                journal = None
                j_info = _lstat_optional(db_path + '-journal', 'measured')
                if j_info is not None:
                    if not stat.S_ISREG(j_info.st_mode) or j_info.st_nlink != 1:
                        raise BackupError('measured')
                    journal = _read_nofollow(db_path + '-journal', MAX_DB_BYTES)
                db_blob = _read_optional(db_path, MAX_DB_BYTES, 'measured')
                if db_blob is None and control['target'] != 'RAM':
                    raise BackupError('measured')
                state_path = os.path.join(service.ram, 'measured-rates-state-%s.json' % generation)
                state_limit = MAX_PENDING_BYTES + MAX_RUNTIME_BYTES + 8192
                state_blob = _read_optional(state_path, state_limit, 'measured')
                copied = (control, db_blob, journal, state_blob)
    except StoreError:
        raise BackupError('measured')
    if not copied:
        return {}
    control, db_blob, journal, state_blob = copied
    sequence = 0
    files = {'measured/control.json': _control_blob(control)}
    if db_blob is not None:
        normalized, meta = _sqlite_consistent(db_blob, journal)
        if meta.get('generation') != control['generation']:
            raise BackupError('measured')
        try:
            sequence = int(meta.get('sequence') or 0)
        except (TypeError, ValueError):
            raise BackupError('measured')
        files['measured/history.sqlite'] = normalized
    pending = _pending_document(control, sequence, state_blob, 'measured')
    files['measured/pending.json'] = _json_bytes(pending)
    return files


def _measured_files(layout):
    found = []
    for directory, prefix in ((layout.var, 'var'), (layout.ram, 'ram')):
        d_info = _lstat_optional(directory, 'measured')
        if d_info is None:
            continue
        if not stat.S_ISDIR(d_info.st_mode):
            raise BackupError('symlink')
        try:
            names = os.listdir(directory)
        except OSError:
            raise BackupError('measured')
        for name in names:
            key = prefix + '/' + name
            if _key_ok(key) and (
                name == 'measured-rates-control.json'
                or MEASURED_DB_RE.match(name)
                or MEASURED_SIDE_RE.match(name)
                or MEASURED_STATE_RE.match(name)
                or name in CACHE_NAMES
            ):
                found.append(os.path.join(directory, name))
    return found


def _plan_measured(layout, files):
    changes = []
    remove = set(_measured_files(layout))
    if 'measured/control.json' not in files:
        for path in sorted(remove):
            changes.append(_Change(path, None, 0o664))
        return changes
    control = _load_control_blob(files['measured/control.json'], 'unsafe-archive')
    if 'measured/pending.json' not in files:
        raise BackupError('unsafe-archive')
    if control['target'] == 'SD' and 'measured/history.sqlite' not in files:
        raise BackupError('unsafe-archive')
    if control['target'] == 'RAM' and 'measured/history.sqlite' not in files:
        sequence = 0
        normalized = None
    else:
        normalized, meta = _sqlite_consistent(files['measured/history.sqlite'], None)
        if meta.get('generation') != control['generation']:
            raise BackupError('unsafe-archive')
        try:
            sequence = int(meta.get('sequence') or 0)
        except (TypeError, ValueError):
            raise BackupError('unsafe-archive')
    pending = _pending_document(control, sequence, files['measured/pending.json'], 'unsafe-archive')
    state = {
        'v': 1,
        'generation': control['generation'],
        'next_seq': pending['next_seq'],
        'dropped': pending['dropped'],
        'pending_since': pending['pending_since'],
        'io_error': '',
        'intervals': pending['intervals'],
        'runtime': {},
    }
    db_dir = layout.var if control['target'] == 'SD' else layout.ram
    writes = {
        os.path.join(layout.var, 'measured-rates-control.json'): _control_blob(control),
        os.path.join(layout.ram, 'measured-rates-state-%s.json' % control['generation']): _json_bytes(state),
    }
    if normalized is not None:
        writes[os.path.join(db_dir, 'measured-rates-%s.sqlite' % control['generation'])] = normalized
    for path, blob in sorted(writes.items()):
        changes.append(_Change(path, blob, 0o664))
        if path in remove:
            remove.remove(path)
    for path in sorted(remove):
        changes.append(_Change(path, None, 0o664))
    return changes


def _fallback_history_mtimes(files, mtimes):
    """For older V2 backups that predate per-file manifest mtimes, ensure
    restoring both var/ and ram/ copies never leaves the configured active
    history copy older than the inactive copy due to write order."""
    fallback = {}
    cfg = {}
    raw_cfg = files.get('etc/scripta.conf')
    if raw_cfg is not None:
        try:
            parsed = json.loads(raw_cfg.decode('utf-8'))
            if isinstance(parsed, dict):
                cfg = parsed
        except (ValueError, UnicodeError):
            pass
    sd_selected = {
        'hashrate-history.json': (_is_text(cfg.get('userChartsSaveTo')) and cfg.get('userChartsSaveTo').upper() == 'SD'),
        'pool-history.json': (cfg.get('userPersistPoolHistory') is True),
        'failover-events.json': (cfg.get('userPersistFailoverHistory') is True),
        'clock-history.json': (cfg.get('userPersistClockHistory') is True),
    }
    now_ts = float(int(time.time()))
    for name, use_sd in sd_selected.items():
        if name == 'clock-history.json':
            clock_keys = ('var/clock-history.json', 'ram/clock-history.json', 'ram/clock-history-sd-buffer.json')
            present_clock = [k for k in clock_keys if k in files]
            if len(present_clock) >= 2 and any(k not in mtimes for k in present_clock):
                order = (
                    ('var/clock-history.json', 'ram/clock-history-sd-buffer.json', 'ram/clock-history.json')
                    if use_sd else
                    ('ram/clock-history.json', 'var/clock-history.json', 'ram/clock-history-sd-buffer.json')
                )
                for offset, key in enumerate(order):
                    if key in files:
                        fallback[key] = max(0.0, now_ts - float(offset))
            continue
        var_key = 'var/' + name
        ram_key = 'ram/' + name
        if var_key in files and ram_key in files:
            if var_key not in mtimes or ram_key not in mtimes:
                if use_sd:
                    fallback[var_key] = now_ts
                    fallback[ram_key] = max(0.0, now_ts - 1.0)
                else:
                    fallback[ram_key] = now_ts
                    fallback[var_key] = max(0.0, now_ts - 1.0)
    return fallback


def _plan(layout, fmt, files, backup_name, mtimes=None):
    changes = []
    mtimes = dict(mtimes) if mtimes else {}
    if fmt == 'legacy':
        for archive_path in sorted(files):
            if archive_path not in LEGACY_PATHS:
                raise BackupError('unsafe-archive')
            changes.append(_Change(_dest_for_archive(layout, archive_path), files[archive_path], _mode_for(archive_path)))
        return changes
    if 'network/portable.json' not in files:
        raise BackupError('unsafe-archive')
    portable = _parse_portable_blob(files['network/portable.json'], 'unsafe-archive')
    fallback_mt = _fallback_history_mtimes(files, mtimes)
    for archive_path in SELECTABLE:
        dest = _dest_for_archive(layout, archive_path)
        if archive_path in files:
            mt = fallback_mt[archive_path] if archive_path in fallback_mt else mtimes.get(archive_path)
            changes.append(_Change(dest, files[archive_path], _mode_for(archive_path), mtime=mt))
        else:
            changes.append(_Change(dest, None, _mode_for(archive_path)))
    wanted = {}
    for archive_path, blob in files.items():
        if archive_path.startswith('clock-baselines/'):
            wanted[_dest_for_archive(layout, archive_path)] = blob
    existing = _walk_baselines(layout, False)
    for dest, blob in sorted(wanted.items()):
        changes.append(_Change(dest, blob, 0o644))
    for archive_path, dest in sorted(existing.items()):
        if dest not in wanted:
            changes.append(_Change(dest, None, 0o644))
    changes.extend(_plan_measured(layout, files))
    staged = {
        'v': 1,
        'staged': True,
        'applied': False,
        'backup': backup_name,
        'portable': portable,
    }
    changes.append(_Change(layout.network_restore, _json_bytes(staged), 0o664))
    return changes


def _history_groups():
    groups = [('var/' + hname, 'ram/' + hname) for hname in HISTORY_NAMES if hname != 'clock-history.json']
    groups.append(('var/clock-history.json', 'ram/clock-history.json', 'ram/clock-history-sd-buffer.json'))
    return groups


def _raise_walk_error(_exc):
    raise BackupError('io')


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    val = float(value)
    if math.isnan(val) or math.isinf(val):
        return None
    return val


def _manifest_for(files, mtimes=None, mtime_ns=None):
    valid_mtimes = {}
    raw_mtimes = {}
    if mtimes:
        for path in files:
            if path in mtimes:
                raw = _finite_number(mtimes[path])
                if raw is not None:
                    raw_mtimes[path] = raw
                mt = _valid_mtime(mtimes[path])
                if mt is not None:
                    valid_mtimes[path] = mt
    # Never emit a partially timestamped history group; when every present member
    # has a finite raw timestamp and any member is out-of-range OR two distinct
    # timestamps are less than 1 second apart (which would collapse on rounding or
    # integer-second readers), normalize the group monotonically with >= 1s spacing.
    for group in _history_groups():
        present = [k for k in group if k in files]
        if len(present) < 2:
            continue
        if all(k in raw_mtimes for k in present):
            use_ns = bool(mtime_ns) and all(
                k in mtime_ns and isinstance(mtime_ns[k], int) and not isinstance(mtime_ns[k], bool)
                for k in present
            )
            order_key = dict((k, mtime_ns[k] if use_ns else raw_mtimes[k]) for k in present)
            close_distinct = False
            for i, a in enumerate(present):
                for b in present[i + 1:]:
                    if order_key[a] != order_key[b] and (
                        abs(raw_mtimes[a] - raw_mtimes[b]) < 1.0 or int(raw_mtimes[a]) == int(raw_mtimes[b])
                    ):
                        close_distinct = True
                        break
                if close_distinct:
                    break
            if all(k in valid_mtimes for k in present) and not close_distinct:
                continue
            uniq = sorted(set(order_key[k] for k in present))
            valid_vals = [float(int(raw_mtimes[k])) for k in present if 0.0 <= raw_mtimes[k] <= 4102444800.0]
            top = max(valid_vals) if valid_vals else float(int(time.time()))
            top = max(float(len(uniq)), min(4102444800.0, top))
            mapped = {}
            for idx, val in enumerate(uniq):
                mapped[val] = top - float(len(uniq) - 1 - idx)
            for k in present:
                valid_mtimes[k] = mapped[order_key[k]]
        elif any(k in valid_mtimes for k in present):
            for k in present:
                valid_mtimes.pop(k, None)
    entries = []
    for path in sorted(files):
        if not archive_path_ok(path):
            raise BackupError('unsafe-archive')
        blob = files[path]
        item = {'bytes': len(blob), 'path': path, 'sha256': _sha256(blob)}
        if path in valid_mtimes:
            item['mtime'] = valid_mtimes[path]
        entries.append(item)
    if len(entries) > MAX_ARCHIVE_FILES or sum(item['bytes'] for item in entries) > MAX_ARCHIVE_BYTES:
        raise BackupError('limit')
    return {'v': 2, 'kind': KIND, 'os_image': False, 'files': entries}


def _write_tree(directory, files, mtimes=None, mtime_ns=None):
    manifest = _json_bytes(_manifest_for(files, mtimes=mtimes, mtime_ns=mtime_ns))
    digest = (_sha256(manifest) + '\n').encode('ascii')
    payload = dict(files)
    payload['manifest.json'] = manifest
    payload['manifest.sha256'] = digest
    _mkdir(directory, 0o700)
    for path in sorted(payload):
        parts = path.split('/')
        if any(part in ('', '.', '..') for part in parts):
            raise BackupError('unsafe-archive')
        dest = directory
        for part in parts[:-1]:
            dest = os.path.join(dest, part)
            _mkdir(dest, 0o700)
        _write_replace(os.path.join(directory, *parts), payload[path], 0o600)


def _load_v2_bundle(directory, supplied=None):
    def read(path, limit):
        if supplied is None:
            return _read_nofollow(os.path.join(directory, *path.split('/')), limit)
        blob = supplied.get(path)
        if blob is None or len(blob) > limit:
            raise BackupError('unsafe-archive')
        return blob
    names = list(supplied) if supplied is not None else []
    if supplied is None:
        for dirpath, dirnames, filenames in os.walk(directory, followlinks=False, onerror=_raise_walk_error):
            for name in dirnames:
                _reject_symlink(os.path.join(dirpath, name))
            for name in filenames:
                path = os.path.join(dirpath, name)
                _reject_symlink(path)
                names.append(os.path.relpath(path, directory).replace(os.sep, '/'))
    if len(names) > MAX_ARCHIVE_FILES + len(ENVELOPE):
        raise BackupError('limit')
    if 'manifest.json' not in names or 'manifest.sha256' not in names:
        raise BackupError('unsafe-archive')
    manifest_blob = read('manifest.json', 262144)
    digest_blob = read('manifest.sha256', 128)
    if _sha256(manifest_blob) != digest_blob.decode('ascii').strip():
        raise BackupError('checksum')
    try:
        manifest = json.loads(manifest_blob.decode('utf-8'))
    except (ValueError, UnicodeError):
        raise BackupError('unsafe-archive')
    if (
        not isinstance(manifest, dict)
        or manifest.get('v') != 2
        or manifest.get('kind') != KIND
        or manifest.get('os_image') is not False
        or not isinstance(manifest.get('files'), list)
    ):
        raise BackupError('unsafe-archive')
    files = {}
    mtimes = {}
    total = 0
    allowed_keys_plain = set(('bytes', 'path', 'sha256'))
    allowed_keys_mtime = set(('bytes', 'path', 'sha256', 'mtime'))
    for entry in manifest['files']:
        if not isinstance(entry, dict) or set(entry.keys()) not in (allowed_keys_plain, allowed_keys_mtime):
            raise BackupError('unsafe-archive')
        path = entry.get('path')
        if not archive_path_ok(path) or path in files:
            raise BackupError('unsafe-archive')
        digest = entry.get('sha256')
        size = entry.get('bytes')
        if not _is_text(digest) or HEX64_RE.match(digest) is None:
            raise BackupError('checksum')
        if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES:
            raise BackupError('limit')
        if 'mtime' in entry:
            mt = _valid_mtime(entry.get('mtime'))
            if mt is None:
                raise BackupError('unsafe-archive')
            mtimes[path] = mt
        total += size
        if total > MAX_ARCHIVE_BYTES:
            raise BackupError('limit')
        blob = read(path, MAX_FILE_BYTES)
        if len(blob) != size or _sha256(blob) != digest:
            raise BackupError('checksum')
        files[path] = blob
    expected = set(files) | set(ENVELOPE)
    if set(names) != expected:
        raise BackupError('unsafe-archive')
    # Reject partially timestamped history groups (including clock SD buffer)
    # so a single missing mtime cannot let restore write order invert freshness.
    for group in _history_groups():
        present = [k for k in group if k in files]
        if len(present) >= 2 and any(k in mtimes for k in present) and not all(k in mtimes for k in present):
            raise BackupError('unsafe-archive')
    if 'network/portable.json' not in files:
        raise BackupError('unsafe-archive')
    _parse_portable_blob(files['network/portable.json'], 'unsafe-archive')
    if 'measured/control.json' in files or 'measured/pending.json' in files or 'measured/history.sqlite' in files:
        if 'measured/control.json' not in files or 'measured/pending.json' not in files:
            raise BackupError('unsafe-archive')
        control = _load_control_blob(files['measured/control.json'], 'unsafe-archive')
        if control['target'] == 'SD' and 'measured/history.sqlite' not in files:
            raise BackupError('unsafe-archive')
    return files, mtimes


def _load_v2_files(directory, supplied=None):
    return _load_v2_bundle(directory, supplied=supplied)[0]


def _load_legacy_files(directory):
    files = {}
    budget = MAX_ARCHIVE_BYTES
    for dirpath, dirnames, filenames in os.walk(directory, followlinks=False, onerror=_raise_walk_error):
        rel_dir = os.path.relpath(dirpath, directory).replace(os.sep, '/')
        if rel_dir == '.':
            if filenames:
                raise BackupError('unsafe-archive')
            for name in dirnames:
                path = os.path.join(dirpath, name)
                if os.path.islink(path) or name not in ('etc', 'var'):
                    raise BackupError('unsafe-archive')
            continue
        if rel_dir not in ('etc', 'var') or dirnames:
            raise BackupError('unsafe-archive')
        for name in filenames:
            rel = rel_dir + '/' + name
            path = os.path.join(dirpath, name)
            if os.path.islink(path) or rel not in LEGACY_PATHS:
                raise BackupError('unsafe-archive')
            if rel in files:
                raise BackupError('unsafe-archive')
            files[rel] = _read_nofollow(path, min(MAX_FILE_BYTES, budget))
            budget -= len(files[rel])
    if not files:
        raise BackupError('unsafe-archive')
    return files


def _load_backup_with_mtimes(layout, name):
    directory = _backup_dir(layout, name)
    if not os.path.isdir(directory):
        raise BackupError('not-found')
    manifest = os.path.join(directory, 'manifest.json')
    if os.path.lexists(manifest):
        files, mtimes = _load_v2_bundle(directory)
        return files, 'v2', mtimes
    return _load_legacy_files(directory), 'legacy', {}


def _load_backup(layout, name):
    files, fmt, _mtimes = _load_backup_with_mtimes(layout, name)
    return files, fmt


def _list_one(layout, name):
    directory = os.path.join(layout.backup_root, name)
    entry = {'dir': name, 'items': None, 'format': 'unreadable'}
    try:
        if os.path.islink(directory) or not os.path.isdir(directory):
            return None
        manifest = os.path.join(directory, 'manifest.json')
        if os.path.lexists(manifest):
            files = _load_v2_files(directory)
            fmt = 'v2'
        else:
            files = _load_legacy_files(directory)
            fmt = 'legacy'
        items = sorted(files)
        entry = {'dir': name, 'items': items or None, 'format': fmt}
    except BackupError:
        return entry
    return entry


def _member_name(name):
    if not _is_text(name) or len(name) > 220 or '\\' in name or '\x00' in name or name.startswith('/'):
        raise BackupError('unsafe-archive')
    parts = name.split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise BackupError('unsafe-archive')
    return parts


def _known_member(path, legacy_only):
    if legacy_only:
        return path in LEGACY_PATHS
    return path in ENVELOPE or archive_path_ok(path)


def _zip_entries(blob):
    if len(blob) > MAX_UPLOAD or len(blob) < 4 or not blob.startswith(b'PK'):
        raise BackupError('unsafe-archive')
    try:
        handle = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipfile:
        raise BackupError('unsafe-archive')
    except Exception:
        try:
            handle = zipfile.ZipFile(io.BytesIO(blob))
        except Exception:
            raise BackupError('unsafe-archive')
    infos = handle.infolist()
    if len(infos) > MAX_ARCHIVE_FILES + 8:
        handle.close()
        raise BackupError('limit')
    seen = set()
    files = {}
    total = 0
    envelope_limits = {'manifest.json': 262144, 'manifest.sha256': 128}
    seen_envelope = set()
    try:
        for info in infos:
            parts = _member_name(info.filename[:-1] if info.filename.endswith('/') else info.filename)
            if info.flag_bits & 0x1:
                raise BackupError('unsafe-archive')
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise BackupError('unsafe-archive')
            unix = (info.external_attr >> 16) & 0o170000
            if unix not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise BackupError('unsafe-archive')
            if info.filename.endswith('/'):
                continue
            if unix == stat.S_IFDIR:
                raise BackupError('unsafe-archive')
            rel = '/'.join(parts)
            if rel in seen:
                raise BackupError('unsafe-archive')
            seen.add(rel)
            env_name = None
            if rel in envelope_limits:
                env_name = rel
            elif len(parts) == 2 and parts[1] in envelope_limits:
                env_name = parts[1]
            if env_name is not None:
                if env_name in seen_envelope:
                    raise BackupError('unsafe-archive')
                seen_envelope.add(env_name)
                member_limit = envelope_limits[env_name]
            else:
                member_limit = MAX_FILE_BYTES
            if info.file_size > member_limit:
                raise BackupError('limit')
            source = handle.open(info, 'r')
            try:
                chunks = []
                got = 0
                while True:
                    block = source.read(65536)
                    if not block:
                        break
                    got += len(block)
                    if got > member_limit or (env_name is None and total + got > MAX_ARCHIVE_BYTES):
                        raise BackupError('limit')
                    chunks.append(block)
            finally:
                source.close()
            files[rel] = b''.join(chunks)
            if env_name is None:
                total += len(files[rel])
    finally:
        handle.close()
    return _unwrap_members(files)


def _unwrap_members(files):
    if not files:
        raise BackupError('unsafe-archive')
    prefixes = set()
    unwrapped = {}
    for name in files:
        if _known_member(name, False):
            prefixes.add('')
            rel = name
        else:
            parts = name.split('/')
            rest = '/'.join(parts[1:])
            if len(parts) < 2 or NAME_RE.match(parts[0]) is None or not _known_member(rest, False):
                raise BackupError('unsafe-archive')
            prefixes.add(parts[0])
            rel = rest
        if rel in unwrapped:
            raise BackupError('unsafe-archive')
        unwrapped[rel] = files[name]
    if len(prefixes) != 1:
        raise BackupError('unsafe-archive')
    return unwrapped


def _accept_archive_files(files):
    if 'manifest.json' in files or 'manifest.sha256' in files:
        if 'manifest.json' not in files or 'manifest.sha256' not in files:
            raise BackupError('unsafe-archive')
        for path in files:
            if path not in ENVELOPE and not archive_path_ok(path):
                raise BackupError('unsafe-archive')
        loaded, mtimes = _load_v2_bundle(None, supplied=files)
        return loaded, 'v2', mtimes
    for path in files:
        if path not in LEGACY_PATHS:
            raise BackupError('unsafe-archive')
    return files, 'legacy', {}


def _write_tree_raw(directory, files):
    _mkdir(directory, 0o700)
    for path, blob in files.items():
        parts = path.split('/')
        dest = directory
        for part in parts[:-1]:
            dest = os.path.join(dest, part)
            _mkdir(dest, 0o700)
        _write_replace(os.path.join(directory, *parts), blob, 0o600)


def _store_new(layout, name, files, fmt, mtimes=None, mtime_ns=None):
    final = _backup_dir(layout, name)
    if os.path.lexists(final):
        raise BackupError('exists')
    _discard_tree(layout.incoming, layout.backup_root) if os.path.lexists(layout.incoming) else None
    try:
        if fmt == 'v2':
            _write_tree(layout.incoming, files, mtimes=mtimes, mtime_ns=mtime_ns)
        else:
            _write_tree_raw(layout.incoming, files)
        _hook('snapshot-before-rename')
        os.rename(layout.incoming, final)
        os.chmod(final, 0o700)
        # The files and staging directories are synced as they are written.
        # Sync final metadata and the namespace publication before reporting a
        # successful snapshot/import.
        _fsync_directory(final)
        _fsync_directory(layout.backup_root)
        _hook('snapshot-published')
    except Exception:
        if os.path.lexists(layout.incoming):
            _discard_tree(layout.incoming, layout.backup_root)
        if isinstance(sys.exc_info()[1], BackupError):
            raise
        raise BackupError('io')
    return final


def snapshot(layout, name, items=None, network_status=None):
    if not _name_ok(name):
        raise BackupError('invalid-name')
    if _firmware_job_active(layout):
        raise BackupError('firmware-busy')
    selected = _parse_items(items)
    _prepare(layout)
    with _Lock(layout.lock_path):
        with _PoolLock(layout.pool_lock_path):
            if _firmware_job_active(layout):
                raise BackupError('firmware-busy')
            with _PoolLock(layout.history_lock_path, busy_code='busy', root_owned=True):
                _recover_pending(layout, pool_locked=True, history_locked=True)
                if os.path.exists(_backup_dir(layout, name)):
                    raise BackupError('exists')
                files = {}
                mtimes = {}
                mtime_ns = {}
                files.update(_collect_exact(layout.etc, CONFIG_NAMES, 'etc/', mtimes=mtimes, mtime_ns=mtime_ns))
                remaining = lambda: MAX_ARCHIVE_BYTES - sum(len(blob) for blob in files.values())
                files.update(_collect_exact(layout.var, HISTORY_NAMES, 'var/', remaining(), mtimes=mtimes, mtime_ns=mtime_ns))
                files.update(_collect_exact(layout.ram, RAM_HISTORY_NAMES, 'ram/', remaining(), mtimes=mtimes, mtime_ns=mtime_ns))
                files.update(_walk_baselines(layout, True, remaining()))
                files.update(_collect_measured(layout))
        for item in selected:
            if item not in files:
                raise BackupError('missing', item)
        status = (network_status or default_network_status)()
        files['network/portable.json'] = _json_bytes(portable_from_status(status))
        _store_new(layout, name, files, 'v2', mtimes=mtimes, mtime_ns=mtime_ns)
    return {'ok': True, 'name': name, 'format': 'v2', 'stored': sorted(files)}


def restore(layout, name):
    if not _name_ok(name):
        raise BackupError('invalid-name')
    if _firmware_job_active(layout):
        raise BackupError('firmware-busy')
    _prepare(layout)
    with _Lock(layout.lock_path):
        with _PoolLock(layout.pool_lock_path):
            if _firmware_job_active(layout):
                raise BackupError('firmware-busy')
            with _PoolLock(layout.history_lock_path, busy_code='busy', root_owned=True):
                _recover_pending(layout, pool_locked=True, history_locked=True)
                files, fmt, mtimes = _load_backup_with_mtimes(layout, name)
                service = Service(_service_root(layout))
                try:
                    lock = service.locked(wait=True)
                except StoreError as exc:
                    if 'busy' in str(exc).lower():
                        raise BackupError('busy')
                    raise BackupError('measured')
                with lock:
                    with _exclusive(service.ram, service.sd):
                        changes = _plan(layout, fmt, files, name, mtimes=mtimes)
                        _apply_plan(layout, changes)
    return {
        'ok': True,
        'name': name,
        'format': fmt,
        'network_staged': fmt == 'v2',
    }


def list_backups(layout):
    _prepare(layout)
    with _Lock(layout.lock_path):
        _recover_pending(layout)
        backups = []
        if os.path.isdir(layout.backup_root):
            for name in sorted(os.listdir(layout.backup_root)):
                if NAME_RE.match(name) is None:
                    continue
                entry = _list_one(layout, name)
                if entry is not None:
                    backups.append(entry)
    return {'ok': True, 'backups': backups}


def _zip_bytes(directory):
    files, fmt = _load_backup_directory(directory)
    payload = dict(files)
    if fmt == 'v2':
        manifest_blob = _read_nofollow(os.path.join(directory, 'manifest.json'), 262144)
        digest_blob = _read_nofollow(os.path.join(directory, 'manifest.sha256'), 128)
        if _sha256(manifest_blob) != digest_blob.decode('ascii').strip():
            raise BackupError('checksum')
        try:
            manifest = json.loads(manifest_blob.decode('utf-8'))
        except (ValueError, UnicodeError):
            raise BackupError('unsafe-archive')
        if (not isinstance(manifest, dict) or not isinstance(manifest.get('files'), list)
                or set(entry.get('path') for entry in manifest['files']) != set(files)):
            raise BackupError('unsafe-archive')
        for entry in manifest['files']:
            ep = entry.get('path')
            if ep not in files or len(files[ep]) != entry.get('bytes') or _sha256(files[ep]) != entry.get('sha256'):
                raise BackupError('checksum')
        payload['manifest.json'] = manifest_blob
        payload['manifest.sha256'] = digest_blob
    buffer = io.BytesIO()
    handle = zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED)
    try:
        for rel in sorted(payload):
            info = zipfile.ZipInfo(rel)
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            handle.writestr(info, payload[rel])
    finally:
        handle.close()
    blob = buffer.getvalue()
    if len(blob) > MAX_UPLOAD:
        raise BackupError('limit')
    return blob, files


def _load_backup_directory(directory):
    manifest = os.path.join(directory, 'manifest.json')
    if _lstat_optional(manifest, 'io') is not None:
        return _load_v2_files(directory), 'v2'
    return _load_legacy_files(directory), 'legacy'


def export_bytes(layout, name):
    if not _name_ok(name):
        raise BackupError('invalid-name')
    _prepare(layout)
    with _Lock(layout.lock_path):
        _recover_pending(layout)
        directory = _backup_dir(layout, name)
        if not os.path.isdir(directory):
            raise BackupError('not-found')
        return _zip_bytes(directory)[0]


def export_file(layout, name):
    blob = export_bytes(layout, name)
    _reject_symlink(layout.export_zip)
    if os.path.lexists(layout.export_zip):
        _unlink_file(layout.export_zip)
    _write_replace(layout.export_zip, blob, 0o640)
    return {'ok': True, 'name': name, 'bytes': len(blob), 'sha256': _sha256(blob)}


def import_bytes(layout, name, blob):
    if not _name_ok(name):
        raise BackupError('invalid-name')
    files = _zip_entries(blob)
    loaded, fmt, mtimes = _accept_archive_files(files)
    _prepare(layout)
    with _Lock(layout.lock_path):
        _recover_pending(layout)
        if os.path.exists(_backup_dir(layout, name)):
            raise BackupError('exists')
        if fmt == 'v2':
            _store_new(layout, name, loaded, 'v2', mtimes=mtimes)
        else:
            _store_new(layout, name, loaded, 'legacy')
    return {'ok': True, 'name': name, 'format': fmt}


def import_upload(layout, name):
    try:
        if os.path.islink(layout.upload):
            os.unlink(layout.upload)
            raise BackupError('symlink')
        blob = _read_nofollow(layout.upload, MAX_UPLOAD)
    finally:
        if os.path.lexists(layout.upload) and not os.path.islink(layout.upload) and os.path.isfile(layout.upload):
            try:
                os.unlink(layout.upload)
            except OSError:
                pass
    return import_bytes(layout, name, blob)


def finish(layout):
    _prepare(layout)
    with _Lock(layout.lock_path):
        for path in (layout.export_zip, layout.upload):
            if not os.path.lexists(path):
                continue
            if os.path.islink(path):
                os.unlink(path)
                continue
            if os.path.isfile(path) and os.path.abspath(path) in (
                os.path.abspath(layout.export_zip),
                os.path.abspath(layout.upload),
            ):
                os.unlink(path)
    return {'ok': True}


def recover(layout):
    _prepare(layout)
    with _Lock(layout.lock_path):
        pending = _lstat_optional(layout.rollback_dir, 'rollback-failed') is not None
        _recover_pending(layout)
    return {'ok': True, 'recovered': pending}


def manage_backup(layout, verb, name, new_name=None):
    _prepare(layout)
    with _Lock(layout.lock_path):
        _recover_pending(layout)
        source = _backup_dir(layout, name)
        if not os.path.isdir(source) or os.path.islink(source):
            raise BackupError('not-found')
        if verb == 'rename':
            target = _backup_dir(layout, new_name)
            if os.path.lexists(target):
                raise BackupError('exists')
            os.rename(source, target)
            _fsync_directory(layout.backup_root)
        elif verb == 'delete':
            if os.path.lexists(layout.delete_done):
                raise BackupError('io')
            os.rename(source, layout.delete_done)
            # Once this parent fsync completes the backup's public name is
            # durably gone.  A crash during recursive cleanup leaves only the
            # hidden tombstone, which _recover_pending safely removes.
            _fsync_directory(layout.backup_root)
            _hook('backup-delete-retired')
            _discard_tree(layout.delete_done, layout.backup_root)
            _fsync_directory(layout.backup_root)
        else:
            raise BackupError('invalid-request')
    return {'ok': True}


def _body_error(exc):
    body = {'ok': False, 'error': exc.code if isinstance(exc, BackupError) else 'io'}
    if isinstance(exc, BackupError) and exc.detail and _is_text(exc.detail) and (
        exc.detail in SELECTABLE or archive_path_ok(exc.detail)
    ):
        body['detail'] = exc.detail
    return body


def _read_stdin(stdin):
    raw = stdin.read(MAX_STDIN + 1)
    if raw is None:
        raw = ''
    if isinstance(raw, bytes):
        try:
            raw = raw.decode('utf-8')
        except UnicodeError:
            raise BackupError('invalid-request')
    if len(raw) > MAX_STDIN:
        raise BackupError('invalid-request')
    if raw.strip() == '':
        return {}
    try:
        payload = json.loads(raw)
    except ValueError:
        raise BackupError('invalid-request')
    if not isinstance(payload, dict):
        raise BackupError('invalid-request')
    return payload


def _emit(stdout, payload, code):
    stdout.write(json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n')
    return code


def _main_impl(argv, stdin, stdout, layout=None, network_status=None):
    if layout is None:
        layout = Layout(os.sep)
    if not isinstance(argv, (list, tuple)) or len(argv) != 2 or argv[1] not in VERBS:
        return _emit(stdout, {'ok': False, 'error': 'invalid-request'}, 1)
    verb = argv[1]
    try:
        payload = _read_stdin(stdin)
        if set(payload.keys()) - set(VERB_FIELDS[verb]):
            raise BackupError('invalid-request')
        if verb == 'snapshot':
            result = snapshot(layout, payload.get('name'), payload.get('items'), network_status)
        elif verb == 'restore':
            result = restore(layout, payload.get('name'))
        elif verb == 'list':
            result = list_backups(layout)
        elif verb == 'export':
            result = export_file(layout, payload.get('name'))
        elif verb == 'import':
            result = import_upload(layout, payload.get('name'))
        elif verb in ('rename', 'delete'):
            result = manage_backup(layout, verb, payload.get('name'), payload.get('to'))
        elif verb == 'recover':
            result = recover(layout)
        else:
            result = finish(layout)
    except BackupError as exc:
        return _emit(stdout, _body_error(exc), 1)
    except (IOError, OSError, StoreError, ValueError):
        return _emit(stdout, {'ok': False, 'error': 'io'}, 1)
    return _emit(stdout, result, 0)


def main(argv, stdin, stdout, layout=None, network_status=None):
    global _termination_requested, _termination_shield_depth
    _termination_requested = False
    _termination_shield_depth = 0
    previous = None
    installed = False
    try:
        previous = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGTERM, _handle_sigterm)
        installed = True
    except (AttributeError, ValueError):
        # Unit callers outside the main thread cannot install signal handlers;
        # the real CLI always runs in the main thread.
        pass
    try:
        try:
            return _main_impl(argv, stdin, stdout, layout, network_status)
        except _TerminationRequested:
            return _emit(stdout, {'ok': False, 'error': 'busy'}, 1)
    finally:
        if installed:
            signal.signal(signal.SIGTERM, previous)


if __name__ == '__main__':
    sys.exit(main(sys.argv, sys.stdin, sys.stdout))
