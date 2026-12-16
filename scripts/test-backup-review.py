#!/usr/bin/env python3
"""Independent backup integration and file-boundary regressions."""
import importlib.util
import io
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'overlay/opt/scripta/bin'))
spec = importlib.util.spec_from_file_location('backup', ROOT / 'overlay/opt/scripta/bin/backup-settings.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
from measured_rate_store import Store


class BackupReview(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='bkb-backup-review-')
        self.layout = b.Layout(self.root)
        os.makedirs(self.layout.etc)

    def tearDown(self):
        b._fault_hook = None
        b._termination_requested = False
        b._termination_shield_depth = 0
        shutil.rmtree(self.root)

    def test_partial_writes_are_completed(self):
        dest = os.path.join(self.layout.etc, 'scripta.conf')
        write = os.write
        with mock.patch.object(b.os, 'write', side_effect=lambda fd, value: write(fd, value[:3])):
            b._write_replace(dest, b'complete configuration', 0o664)
        self.assertEqual(Path(dest).read_bytes(), b'complete configuration')

    def test_transactional_deletions_and_empty_directory_pruning_are_fsynced(self):
        target = Path(self.layout.etc, 'delete-me.json')
        target.write_text('temporary')
        with mock.patch.object(b.os, 'fsync', wraps=os.fsync) as synced:
            b._unlink_file(str(target))
        self.assertFalse(target.exists())
        self.assertGreaterEqual(synced.call_count, 1)

        nested = Path(self.layout.baselines, 'profile', 'board')
        nested.mkdir(parents=True)
        with mock.patch.object(b.os, 'fsync', wraps=os.fsync) as synced:
            b._prune_empty(str(nested), self.layout.baselines)
        self.assertFalse(Path(self.layout.baselines, 'profile').exists())
        self.assertGreaterEqual(synced.call_count, 2)

    def test_new_restore_directory_chain_is_durably_published(self):
        nested = Path(self.layout.baselines, 'campaign', 'algorithm')
        with mock.patch.object(b.os, 'fsync', wraps=os.fsync) as synced:
            b._mkdir(str(nested), 0o700)
        self.assertTrue(nested.is_dir())
        # Three new directories, each syncing itself and its parent.
        self.assertGreaterEqual(synced.call_count, 6)

    def test_snapshot_publish_and_manage_namespace_changes_are_fsynced(self):
        Path(self.layout.etc, 'scripta.conf').write_text('{}')
        with mock.patch.object(b, '_fsync_directory', wraps=b._fsync_directory) as synced:
            b.snapshot(self.layout, 'saved', network_status=lambda: {
                'ok': True, 'interfaces': []})
        synced_paths = [os.path.abspath(call.args[0]) for call in synced.call_args_list]
        self.assertIn(os.path.abspath(os.path.join(self.layout.backup_root, 'saved')),
                      synced_paths)
        self.assertIn(os.path.abspath(self.layout.backup_root), synced_paths)

        with mock.patch.object(b, '_fsync_directory', wraps=b._fsync_directory) as synced:
            b.manage_backup(self.layout, 'rename', 'saved', 'renamed')
        self.assertIn(os.path.abspath(self.layout.backup_root),
                      [os.path.abspath(call.args[0]) for call in synced.call_args_list])

        with mock.patch.object(b, '_fsync_directory', wraps=b._fsync_directory) as synced:
            b.manage_backup(self.layout, 'delete', 'renamed')
        self.assertGreaterEqual(
            [os.path.abspath(call.args[0]) for call in synced.call_args_list].count(
                os.path.abspath(self.layout.backup_root)), 2)

    def test_interrupted_backup_delete_tombstone_is_hidden_and_recovered(self):
        Path(self.layout.etc, 'scripta.conf').write_text('{}')
        b.snapshot(self.layout, 'saved', network_status=lambda: {
            'ok': True, 'interfaces': []})

        def interrupt(step):
            if step == 'backup-delete-retired':
                raise b._LeaveJournal()

        with mock.patch.object(b, '_fault_hook', interrupt):
            with self.assertRaises(b._LeaveJournal):
                b.manage_backup(self.layout, 'delete', 'saved')
        self.assertFalse(Path(self.layout.backup_root, 'saved').exists())
        self.assertTrue(Path(self.layout.delete_done).is_dir())
        self.assertEqual(b.list_backups(self.layout)['backups'], [])
        self.assertFalse(Path(self.layout.delete_done).exists())

    def test_rollback_of_new_file_uses_durable_unlink(self):
        b._prepare(self.layout)
        target = Path(self.layout.etc, 'scripta.conf')
        target.write_text('new transaction value')
        Path(self.layout.rollback_dir).mkdir(mode=0o700)
        journal = {'v': 1, 'entries': [
            {'key': 'etc/scripta.conf', 'existed': False},
        ]}
        b._write_replace(os.path.join(self.layout.rollback_dir, 'journal.json'),
                         b._json_bytes(journal), 0o600)
        with mock.patch.object(b, '_unlink_file', wraps=b._unlink_file) as unlinked:
            b.recover_rollback(self.layout)
        self.assertEqual(
            [call.args[0] for call in unlinked.call_args_list].count(str(target)), 1)
        self.assertFalse(target.exists())
        self.assertFalse(Path(self.layout.rollback_dir).exists())

    def test_web_hash_roundtrip_is_private_and_unchanged(self):
        fixture = (ROOT / 'overlay/opt/scripta/etc/uipasswd').read_bytes()
        dest = Path(self.layout.etc, 'uipasswd')
        dest.write_bytes(fixture)
        b.snapshot(self.layout, 'web-password', network_status=lambda: {'ok': True, 'interfaces': []})
        dest.write_bytes(b'replaced')
        b.restore(self.layout, 'web-password')
        self.assertEqual(dest.read_bytes(), fixture)
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)

    def test_current_settings_and_histories_roundtrip_without_touching_network(self):
        saved = {
            'userAutoFan': True, 'userAutoFanMin': 40, 'userAutoFanTarget': 36,
            'userAutoFanMidTemp': 43, 'userAutoFanMidFan': 75, 'userAutoFanFull': 50,
            'userAdjustableClocks': True, 'userDev': False, 'userDevLogTarget': 'SD',
            'userNetworkLogTarget': 'RAM', 'userSystemLogTarget': 'SD',
            'userCoolingLogTarget': 'RAM', 'userWebErrorLogTarget': 'SD',
            'userChartsSaveTo': 'SD', 'userPersistPoolHistory': True,
            'userPersistFailoverHistory': True, 'userPersistClockHistory': True,
        }
        expected = {}
        for name in b.CONFIG_NAMES:
            data = saved if name == 'scripta.conf' else {'fixture': name}
            expected['etc/' + name] = json.dumps(data).encode()
        expected['etc/uipasswd'] = (ROOT / 'overlay/opt/scripta/etc/uipasswd').read_bytes()
        for prefix, names in (('var/', b.HISTORY_NAMES), ('ram/', b.RAM_HISTORY_NAMES)):
            for name in names:
                expected[prefix + name] = json.dumps({'fixture': prefix + name}).encode()
        for archive_path, data in expected.items():
            dest = Path(b._dest_for_archive(self.layout, archive_path))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

        connections = Path(self.root, 'etc/NetworkManager/system-connections')
        connections.mkdir(parents=True)
        wired = connections / 'ethernet'
        wireless = connections / 'wifi'
        wired.write_text('[connection]\ntype=802-3-ethernet\n[ipv4]\nmethod=auto\n')
        wireless.write_text('[connection]\ntype=802-11-wireless\n[wifi-security]\npsk=fixture-only\n')
        radio = Path(self.root, 'var/lib/blakestream-wifi/radio.json')
        radio.parent.mkdir(parents=True)
        radio.write_text('{"enabled": true, "source": "user"}')
        original_network = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (wired, wireless, radio)}
        network = {'ok': True, 'interfaces': [{'interface': 'eth0', 'mode': 'static',
            'address': '192.0.2.5', 'prefix': 24, 'gateway': '192.0.2.1',
            'dns': ['192.0.2.1'], 'saved': True}]}
        b.snapshot(self.layout, 'current', network_status=lambda: network)
        exported = b.export_bytes(self.layout, 'current')
        with zipfile.ZipFile(io.BytesIO(exported)) as archive:
            self.assertFalse(any('NetworkManager' in name or 'wifi' in name.lower() for name in archive.namelist()))
            self.assertFalse(any(b'fixture-only' in archive.read(name) for name in archive.namelist()))
        b.import_bytes(self.layout, 'imported-current', exported)
        for archive_path in expected:
            Path(b._dest_for_archive(self.layout, archive_path)).write_bytes(b'changed')
        with mock.patch.object(b.subprocess, 'Popen', side_effect=AssertionError('restore must not run network commands')) as spawn:
            result = b.restore(self.layout, 'imported-current')
        spawn.assert_not_called()
        self.assertTrue(result['network_staged'])
        for archive_path, data in expected.items():
            self.assertEqual(Path(b._dest_for_archive(self.layout, archive_path)).read_bytes(), data)
        for p, (data, modified) in original_network.items():
            self.assertEqual(p.read_bytes(), data)
            self.assertEqual(p.stat().st_mtime_ns, modified)
        staged = json.loads(Path(self.layout.network_restore).read_text())
        self.assertTrue(staged['staged'])
        self.assertFalse(staged['applied'])
        self.assertEqual(staged['portable']['interfaces'][0]['address'], '192.0.2.5')

    def test_backup_reads_configured_network_instead_of_live_status(self):
        self.assertEqual(b.NETWORK_STATUS_ARGV, ('/opt/scripta/bin/network-settings.py', 'backup'))

    def test_restore_and_export_keep_web_group(self):
        dest = os.path.join(self.layout.etc, 'scripta.conf')
        Path(dest).write_bytes(b'old')
        for target in (dest, os.path.join(self.layout.etc, 'new.json')):
            owner = os.stat(target if os.path.exists(target) else self.layout.etc)
            with mock.patch.object(b.os, 'geteuid', return_value=0), mock.patch.object(b.os, 'fchown') as chown:
                b._write_replace(target, b'new', 0o664)
                self.assertEqual(chown.call_args.args[1:], (owner.st_uid, owner.st_gid))

    def test_legacy_zip_directories_and_wrapped_export(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('old-backup/', '')
            archive.writestr('old-backup/etc/', '')
            archive.writestr('old-backup/etc/scripta.conf', '{}')
        result = b.import_bytes(self.layout, 'legacy', buffer.getvalue())
        self.assertEqual(result['format'], 'legacy')
        b.restore(self.layout, 'legacy')
        self.assertEqual(Path(self.layout.etc, 'scripta.conf').read_bytes(), b'{}')

    def test_prepare_does_not_delete_inflight_staging(self):
        b._prepare(self.layout)
        os.makedirs(self.layout.incoming)
        marker = Path(self.layout.incoming, 'marker')
        marker.write_text('active writer')
        b._prepare(self.layout)
        self.assertTrue(marker.exists())

    def test_reject_linked_ancestor(self):
        real = Path(self.root, 'real')
        (real / 'nested').mkdir(parents=True)
        linked = Path(self.root, 'linked')
        linked.symlink_to(real, target_is_directory=True)
        with self.assertRaises(b.BackupError):
            b._write_replace(str(linked / 'nested/file'), b'no', 0o664)
        self.assertFalse((real / 'nested/file').exists())

    def test_reject_linked_target_without_touching_referent(self):
        protected = Path(self.root, 'protected')
        protected.write_bytes(b'unchanged')
        target = Path(self.layout.etc, 'scripta.conf')
        target.symlink_to(protected)
        with self.assertRaises(b.BackupError):
            b._write_replace(str(target), b'no', 0o664, owner=(33, 33))
        self.assertEqual(protected.read_bytes(), b'unchanged')
        self.assertTrue(target.is_symlink())

    def test_reject_hardlinked_source_without_exporting_referent(self):
        protected = Path(self.root, 'protected-hardlink')
        protected.write_bytes(b'private bytes')
        target = Path(self.layout.etc, 'scripta.conf')
        os.link(str(protected), str(target))
        with self.assertRaises(b.BackupError) as raised:
            b._read_nofollow(str(target), b.MAX_FILE_BYTES)
        self.assertEqual(raised.exception.code, 'io')
        with self.assertRaises(b.BackupError):
            b.snapshot(self.layout, 'linked', network_status=lambda: {
                'ok': True, 'interfaces': []})
        self.assertEqual(protected.read_bytes(), b'private bytes')
        self.assertFalse(Path(self.layout.backup_root, 'linked').exists())

    def test_replaced_random_temp_is_not_renamed_or_followed(self):
        protected = Path(self.root, 'protected-temp')
        protected.write_bytes(b'unchanged')
        real_mkstemp = tempfile.mkstemp
        planted = []
        def replace_temp(*args, **kwargs):
            fd, path = real_mkstemp(*args, **kwargs)
            os.unlink(path)
            os.symlink(str(protected), path)
            planted.append(path)
            return fd, path
        target = Path(self.layout.etc, 'scripta.conf')
        with mock.patch.object(b.tempfile, 'mkstemp', side_effect=replace_temp):
            with self.assertRaises(b.BackupError):
                b._write_replace(str(target), b'no', 0o664, owner=(33, 33))
        self.assertFalse(target.exists())
        self.assertEqual(protected.read_bytes(), b'unchanged')
        self.assertTrue(os.path.islink(planted[0]))
        os.unlink(planted[0])

    def test_full_roundtrip_pending_without_runtime_replay(self):
        Path(self.layout.etc, 'scripta.conf').write_text('{"userChartsSaveTo":"RAM"}')
        store = Store(self.layout.ram, self.layout.var)
        store.set_target('SD', now=999)
        def interval(meta, runtime):
            runtime['stale_counter'] = 99999
            context = {'board':0, 'installation':meta['board_ids']['0'], 'profile':30}
            ident = hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()
            return [{'context_id':ident, 'context':context, 'end':self.at, 'seconds':60,
                     'difficulty':960, 'accepted':30, 'rejected':0, 'hw':0,
                     'temp_sum':2400, 'temp_min':39, 'temp_max':41, 'fan_sum':4800, 'fixed32':True}]
        self.at = 1000
        store.tick(interval, self.at, force=True)
        self.at = 1060
        before = store.tick(interval, self.at)
        self.assertTrue(before['unsaved'])
        status = lambda: {'ok':True, 'interfaces':[{'interface':'eth0','mode':'dhcp','address':'192.0.2.10',
                            'prefix':24,'gateway':'192.0.2.1','dns':['192.0.2.1'],'saved':True}]}
        control = Path(self.layout.var, 'measured-rates-control.json').read_bytes()
        b.snapshot(self.layout, 'original', network_status=status)
        blob = b.export_bytes(self.layout, 'original')
        other = b.Layout(os.path.join(self.root, 'other'))
        os.makedirs(other.etc)
        b.import_bytes(other, 'imported', blob)
        restored = b.restore(other, 'imported')
        self.assertTrue(restored['network_staged'])
        self.assertEqual(json.loads(control), json.loads(Path(other.var, 'measured-rates-control.json').read_bytes()))
        states = list(Path(other.ram).glob('measured-rates-state-*.json'))
        self.assertEqual(json.loads(states[0].read_text())['runtime'], {})
        self.assertFalse(Path(other.ram, 'accepted-work-rates.json').exists())
        restored_store = Store(other.ram, other.var)
        result = restored_store.tick(lambda meta,runtime: [], 1061, force=True)
        self.assertEqual(result['contexts'][0]['accepted'], 60)
        again = restored_store.tick(lambda meta,runtime: [], 1062, force=True)
        self.assertEqual(again['contexts'][0]['accepted'], 60, 'pending intervals must not replay twice')
        self.assertEqual(Path(other.etc, 'scripta.conf').read_text(), '{"userChartsSaveTo":"RAM"}')

    @unittest.skipUnless(os.geteuid() == 0, 'requires root to verify export-group ownership')
    def test_actual_root_export_group(self):
        b._prepare(self.layout)
        os.chown(self.layout.private_ram, 0, 33)
        path = Path(self.layout.export_zip)
        b._write_replace(str(path), b'archive', 0o640)
        self.assertEqual(path.stat().st_gid, 33)

    @unittest.skipUnless(os.geteuid() == 0, 'requires root to verify atomic ownership changes')
    def test_atomic_replace_finalizes_metadata_before_publish(self):
        target = Path(self.layout.etc, 'scripta.conf')
        rename = os.rename
        observed = []
        def inspect(source, destination):
            info = os.stat(source)
            observed.append((info.st_uid, info.st_gid, info.st_mode & 0o777))
            return rename(source, destination)
        with mock.patch.object(b.os, 'rename', side_effect=inspect):
            b._write_replace(str(target), b'published', 0o640, owner=(33, 33))
        self.assertEqual(observed, [(33, 33, 0o640)])
        info = target.stat()
        self.assertEqual((info.st_uid, info.st_gid, info.st_mode & 0o777),
                         (33, 33, 0o640))

    def test_main_never_changes_live_web_directory_metadata(self):
        for path in (self.layout.var, self.layout.ram):
            os.makedirs(path, exist_ok=True)
        expected = []
        for path in (self.layout.etc, self.layout.var, self.layout.ram):
            os.chmod(path, 0o775)
            info = os.stat(path)
            expected.append((info.st_uid, info.st_gid, info.st_mode & 0o777))
        observed = []
        def inspect(_layout):
            observed.extend((os.stat(path).st_uid, os.stat(path).st_gid,
                             os.stat(path).st_mode & 0o777)
                            for path in (self.layout.etc, self.layout.var, self.layout.ram))
            return {'ok': True, 'backups': []}
        output = io.StringIO()
        with mock.patch.object(b, 'list_backups', side_effect=inspect):
            self.assertEqual(b.main(['backup-settings.py', 'list'], io.StringIO('{}'), output,
                                    layout=self.layout), 0)
        self.assertEqual(observed, expected)
        self.assertEqual([(os.stat(path).st_uid, os.stat(path).st_gid,
                           os.stat(path).st_mode & 0o777)
                          for path in (self.layout.etc, self.layout.var, self.layout.ram)], expected)

    @unittest.skipUnless(os.geteuid() == 0, 'requires root to verify restored ownership')
    def test_restore_absent_web_target_gets_canonical_owner(self):
        target = Path(self.layout.etc, 'scripta.conf')
        target.write_text('{"saved":true}')
        os.chown(str(target), 33, 33)
        b.snapshot(self.layout, 'owner', network_status=lambda: {'ok': True, 'interfaces': []})
        target.unlink()
        b.restore(self.layout, 'owner')
        info = target.stat()
        self.assertEqual((info.st_uid, info.st_gid, info.st_mode & 0o777),
                         (33, 33, 0o664))

    def snapshot_config(self):
        Path(self.layout.etc, 'scripta.conf').write_text('{"value":"original"}')
        b.snapshot(self.layout, 'saved', network_status=lambda: {'ok':True,'interfaces':[]})
        Path(self.layout.etc, 'scripta.conf').write_text('{"value":"current"}')

    def test_checksum_failure_changes_nothing(self):
        self.snapshot_config()
        Path(self.layout.backup_root, 'saved/etc/scripta.conf').write_text('tampered')
        with self.assertRaises(b.BackupError):
            b.restore(self.layout, 'saved')
        self.assertIn('current', Path(self.layout.etc, 'scripta.conf').read_text())

    def test_failed_restore_rolls_back_and_interrupt_is_recoverable(self):
        self.snapshot_config()
        def fail(step):
            if step == 'restore-wrote':
                raise OSError('fixture write failure')
        with mock.patch.object(b, '_fault_hook', fail):
            with self.assertRaises(b.BackupError):
                b.restore(self.layout, 'saved')
        self.assertIn('current', Path(self.layout.etc, 'scripta.conf').read_text())
        def interrupt(step):
            if step == 'restore-wrote':
                raise b._LeaveJournal()
        with mock.patch.object(b, '_fault_hook', interrupt):
            with self.assertRaises(b._LeaveJournal):
                b.restore(self.layout, 'saved')
        self.assertTrue(Path(self.layout.rollback_dir).is_dir())
        b.list_backups(self.layout)
        self.assertIn('current', Path(self.layout.etc, 'scripta.conf').read_text())
        self.assertFalse(Path(self.layout.rollback_dir).exists())

    def test_sigterm_mid_apply_immediately_rolls_back_and_shields_recovery(self):
        self.snapshot_config()
        target = Path(self.layout.etc, 'scripta.conf')
        sent = {'first': False, 'second': False}
        def terminate(step):
            if step == 'restore-wrote' and not sent['first']:
                sent['first'] = True
                os.kill(os.getpid(), signal.SIGTERM)
        write_replace = b._write_replace
        def terminate_again(*args, **kwargs):
            if b._termination_shield_depth and not sent['second']:
                sent['second'] = True
                os.kill(os.getpid(), signal.SIGTERM)
            return write_replace(*args, **kwargs)
        output = io.StringIO()
        with mock.patch.object(b, '_fault_hook', terminate), \
                mock.patch.object(b, '_write_replace', side_effect=terminate_again):
            rc = b.main(['backup-settings.py', 'restore'],
                        io.StringIO('{"name":"saved"}'), output, layout=self.layout)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(output.getvalue())['error'], 'busy')
        self.assertTrue(sent['first'])
        self.assertTrue(sent['second'])
        self.assertIn('current', target.read_text())
        self.assertFalse(Path(self.layout.rollback_dir).exists())

    def test_sigterm_during_journal_retirement_cannot_strand_partial_recovery(self):
        self.snapshot_config()
        target = Path(self.layout.etc, 'scripta.conf')
        sent = {'term': False}

        def terminate_after_atomic_retire(step):
            if step == 'restore-journal-retired' and not sent['term']:
                sent['term'] = True
                os.kill(os.getpid(), signal.SIGTERM)

        output = io.StringIO()
        with mock.patch.object(b, '_fault_hook', terminate_after_atomic_retire):
            rc = b.main(['backup-settings.py', 'restore'],
                        io.StringIO('{"name":"saved"}'), output, layout=self.layout)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(output.getvalue())['error'], 'busy')
        self.assertTrue(sent['term'])
        # The restore was already committed before TERM. Neither a replayable
        # journal nor a partially removed tombstone may remain.
        self.assertIn('original', target.read_text())
        self.assertFalse(Path(self.layout.rollback_dir).exists())
        self.assertFalse(Path(self.layout.rollback_done).exists())

    def test_power_loss_during_committed_tombstone_cleanup_never_replays_old_state(self):
        self.snapshot_config()
        target = Path(self.layout.etc, 'scripta.conf')
        discard = b._discard_tree

        def interrupt_tombstone_cleanup(path, parent):
            if os.path.abspath(path) == os.path.abspath(self.layout.rollback_done):
                raise b._LeaveJournal()
            return discard(path, parent)

        with mock.patch.object(b, '_discard_tree', side_effect=interrupt_tombstone_cleanup):
            with self.assertRaises(b._LeaveJournal):
                b.restore(self.layout, 'saved')
        self.assertIn('original', target.read_text())
        self.assertFalse(Path(self.layout.rollback_dir).exists())
        self.assertTrue(Path(self.layout.rollback_done).is_dir())

        output = io.StringIO()
        self.assertEqual(b.main(['backup-settings.py', 'recover'], io.StringIO('{}'), output,
                                layout=self.layout), 0)
        self.assertFalse(json.loads(output.getvalue())['recovered'])
        self.assertIn('original', target.read_text())
        self.assertFalse(Path(self.layout.rollback_done).exists())

    def test_recover_verb_replays_journal_left_for_boot(self):
        self.snapshot_config()
        target = Path(self.layout.etc, 'scripta.conf')
        def interrupt(step):
            if step == 'restore-wrote':
                raise b._LeaveJournal()
        with mock.patch.object(b, '_fault_hook', interrupt):
            with self.assertRaises(b._LeaveJournal):
                b.restore(self.layout, 'saved')
        self.assertTrue(Path(self.layout.rollback_dir).is_dir())
        output = io.StringIO()
        self.assertEqual(b.main(['backup-settings.py', 'recover'], io.StringIO('{}'), output,
                                layout=self.layout), 0)
        self.assertTrue(json.loads(output.getvalue())['recovered'])
        self.assertIn('current', target.read_text())
        self.assertFalse(Path(self.layout.rollback_dir).exists())
        repair = (ROOT / 'overlay/opt/scripta/bin/repair-system-perms.sh').read_text()
        self.assertIn('backup-settings.py recover', repair)

    @unittest.skipUnless(os.geteuid() == 0, 'requires root to verify rollback ownership')
    def test_failed_restore_preserves_captured_owner_and_mode(self):
        self.snapshot_config()
        target = Path(self.layout.etc, 'scripta.conf')
        os.chown(str(target), 0, 0)
        os.chmod(str(target), 0o640)
        def fail(step):
            if step == 'restore-wrote':
                raise OSError('fixture write failure')
        with mock.patch.object(b, '_fault_hook', fail):
            with self.assertRaises(b.BackupError):
                b.restore(self.layout, 'saved')
        info = target.stat()
        self.assertIn('current', target.read_text())
        self.assertEqual((info.st_uid, info.st_gid, info.st_mode & 0o777),
                         (0, 0, 0o640))

    def test_archive_boundaries_and_manage(self):
        for names in (['../escape'], ['etc/scripta.conf', 'etc/scripta.conf'], ['/etc/scripta.conf'], ['etc/../../escape']):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w') as archive:
                for name in names:
                    archive.writestr(name, '{}')
            with self.assertRaises(b.BackupError):
                b.import_bytes(self.layout, 'bad', buffer.getvalue())
        self.snapshot_config()
        b.manage_backup(self.layout, 'rename', 'saved', 'renamed')
        self.assertEqual(b.list_backups(self.layout)['backups'][0]['dir'], 'renamed')
        b.manage_backup(self.layout, 'delete', 'renamed')
        self.assertEqual(b.list_backups(self.layout)['backups'], [])

    def test_interrupted_temp_does_not_block_recovery(self):
        path = str(Path(self.layout.etc, 'scripta.conf'))
        Path(path + '.bktmp').write_text('interrupted')
        b._write_replace(path, b'complete', 0o664)
        self.assertEqual(Path(path).read_bytes(), b'complete')
        self.assertEqual(Path(path + '.bktmp').read_text(), 'interrupted')
        self.assertEqual(list(Path(self.layout.etc).glob('.scripta.conf.bktmp.*')), [])

    def test_history_larger_than_database_limit_roundtrips(self):
        b._prepare(self.layout)
        history = b'[' + b'0,' * (2 * 1024 * 1024) + b'0]'
        Path(self.layout.ram, 'clock-history.json').write_bytes(history)
        b.snapshot(self.layout, 'large-history', network_status=lambda: {'ok':True,'interfaces':[]})
        archive = b.export_bytes(self.layout, 'large-history')
        b.import_bytes(self.layout, 'large-import', archive)
        files, fmt = b._load_backup(self.layout, 'large-import')
        self.assertEqual(files['ram/clock-history.json'], history)
        self.assertEqual(fmt, 'v2')

    def test_collection_rejects_over_budget_before_loading_next_file(self):
        Path(self.layout.etc, 'scripta.conf').write_bytes(b'x' * 10)
        Path(self.layout.etc, 'miner.options.json').write_bytes(b'x' * 10)
        with self.assertRaises(b.BackupError):
            b._collect_exact(self.layout.etc, ('scripta.conf', 'miner.options.json'), 'etc/', budget=15)

    def test_restore_coordinates_with_pool_lock_and_active_firmware_job(self):
        import fcntl
        self.snapshot_config()
        # Active firmware PID blocks backup restore before touching config files.
        fw_dir = Path(self.layout.firmware_pid_path).parent
        fw_dir.mkdir(parents=True, exist_ok=True)
        Path(self.layout.firmware_pid_path).write_text(str(os.getpid()) + '\n')
        with self.assertRaises(b.BackupError) as ctx_fw:
            b.restore(self.layout, 'saved')
        self.assertEqual(ctx_fw.exception.code, 'firmware-busy')
        Path(self.layout.firmware_pid_path).unlink()
        # Held pool-settings.lock blocks backup restore cleanly.
        Path(self.layout.ram).mkdir(parents=True, exist_ok=True)
        with open(self.layout.pool_lock_path, 'a+') as plock:
            fcntl.flock(plock.fileno(), fcntl.LOCK_EX)
            try:
                with self.assertRaises(b.BackupError) as ctx_pool:
                    b.restore(self.layout, 'saved')
                self.assertEqual(ctx_pool.exception.code, 'pool-busy')
            finally:
                fcntl.flock(plock.fileno(), fcntl.LOCK_UN)

    def test_recover_pending_coordinates_with_pool_lock_and_firmware_job(self):
        import fcntl
        self.snapshot_config()
        # Simulate an interrupted restore leaving a committed .rollback journal on disk.
        Path(self.layout.etc, 'scripta.conf').write_text('{"after":"crash"}\n')
        b._mkdir(self.layout.rollback_dir, 0o700)
        journal = b._Journal(self.layout)
        journal.capture(b._Change(
            os.path.join(self.layout.etc, 'scripta.conf'),
            b'{"before":"restore"}\n',
            0o664,
        ))
        journal.commit()
        Path(self.layout.etc, 'scripta.conf').write_text('{"partially":"written"}\n')

        # Active firmware PID blocks both recover() and list_backups() from replaying live files.
        fw_dir = Path(self.layout.firmware_pid_path).parent
        fw_dir.mkdir(parents=True, exist_ok=True)
        Path(self.layout.firmware_pid_path).write_text(str(os.getpid()) + '\n')
        try:
            with self.assertRaises(b.BackupError) as ctx_rec_fw:
                b.recover(self.layout)
            self.assertEqual(ctx_rec_fw.exception.code, 'firmware-busy')
            with self.assertRaises(b.BackupError) as ctx_list_fw:
                b.list_backups(self.layout)
            self.assertEqual(ctx_list_fw.exception.code, 'firmware-busy')
            self.assertTrue(os.path.lexists(self.layout.rollback_dir))
            self.assertEqual(Path(self.layout.etc, 'scripta.conf').read_text(), '{"partially":"written"}\n')
        finally:
            Path(self.layout.firmware_pid_path).unlink()

        # Held pool-settings.lock also blocks both recover() and list_backups() from replaying.
        Path(self.layout.ram).mkdir(parents=True, exist_ok=True)
        with open(self.layout.pool_lock_path, 'a+') as plock:
            fcntl.flock(plock.fileno(), fcntl.LOCK_EX)
            try:
                with self.assertRaises(b.BackupError) as ctx_rec_pool:
                    b.recover(self.layout)
                self.assertEqual(ctx_rec_pool.exception.code, 'pool-busy')
                with self.assertRaises(b.BackupError) as ctx_list_pool:
                    b.list_backups(self.layout)
                self.assertEqual(ctx_list_pool.exception.code, 'pool-busy')
                self.assertTrue(os.path.lexists(self.layout.rollback_dir))
            finally:
                fcntl.flock(plock.fileno(), fcntl.LOCK_UN)

        # Once clear, recover() replays the journal and removes .rollback.
        rec = b.recover(self.layout)
        self.assertTrue(rec['ok'] and rec['recovered'])
        self.assertFalse(os.path.lexists(self.layout.rollback_dir))
        self.assertEqual(Path(self.layout.etc, 'scripta.conf').read_text(), '{"after":"crash"}\n')

    def test_restore_and_recover_serialize_on_combined_history_lock(self):
        import fcntl
        Path(self.layout.etc, 'scripta.conf').write_text('{"userChartsSaveTo":"RAM"}\n')
        b.snapshot(self.layout, 'hist-lock-snap', network_status=lambda: {'ok': True, 'interfaces': []})
        Path(self.layout.ram).mkdir(parents=True, exist_ok=True)
        with open(self.layout.history_lock_path, 'a+') as hlock:
            fcntl.flock(hlock.fileno(), fcntl.LOCK_EX)
            try:
                with self.assertRaises(b.BackupError) as ctx_rest:
                    b.restore(self.layout, 'hist-lock-snap')
                self.assertEqual(ctx_rest.exception.code, 'busy')
            finally:
                fcntl.flock(hlock.fileno(), fcntl.LOCK_UN)
        # Also verify pending rollback recovery refuses to run while combined-history.lock is held.
        Path(self.layout.rollback_dir).mkdir(mode=0o700, exist_ok=True)
        b._write_replace(os.path.join(self.layout.rollback_dir, 'journal.json'),
                         b._json_bytes({'v': 1, 'entries': []}), 0o600)
        with open(self.layout.history_lock_path, 'a+') as hlock:
            fcntl.flock(hlock.fileno(), fcntl.LOCK_EX)
            try:
                with self.assertRaises(b.BackupError) as ctx_rec:
                    b.recover(self.layout)
                self.assertEqual(ctx_rec.exception.code, 'busy')
            finally:
                fcntl.flock(hlock.fileno(), fcntl.LOCK_UN)
        self.assertTrue(b.recover(self.layout)['ok'])

    def test_snapshot_serializes_on_pool_and_history_locks(self):
        # snapshot() must acquire pool-settings.lock then
        # combined-history.lock so concurrent storage switches cannot split config/history.
        import fcntl
        Path(self.layout.etc, 'scripta.conf').write_text('{"userPersistClockHistory":true}\n')
        Path(self.layout.ram).mkdir(parents=True, exist_ok=True)
        with open(self.layout.pool_lock_path, 'a+') as plock:
            fcntl.flock(plock.fileno(), fcntl.LOCK_EX)
            try:
                with self.assertRaises(b.BackupError) as ctx_pool:
                    b.snapshot(self.layout, 'blocked-by-pool', network_status=lambda: {'ok': True, 'interfaces': []})
                self.assertEqual(ctx_pool.exception.code, 'pool-busy')
            finally:
                fcntl.flock(plock.fileno(), fcntl.LOCK_UN)
        with open(self.layout.history_lock_path, 'a+') as hlock:
            fcntl.flock(hlock.fileno(), fcntl.LOCK_EX)
            try:
                with self.assertRaises(b.BackupError) as ctx_hist:
                    b.snapshot(self.layout, 'blocked-by-hist', network_status=lambda: {'ok': True, 'interfaces': []})
                self.assertEqual(ctx_hist.exception.code, 'busy')
            finally:
                fcntl.flock(hlock.fileno(), fcntl.LOCK_UN)
        res = b.snapshot(self.layout, 'snap-after-locks', network_status=lambda: {'ok': True, 'interfaces': []})
        self.assertTrue(res['ok'])

    def test_snapshot_blocked_while_firmware_job_active(self):
        # active firmware job blocks snapshot() both before locking AND when activated
        # between the pre-lock check and under-pool-lock check, and indeterminate PID state fails closed.
        Path(self.layout.etc, 'scripta.conf').write_text('{"userPersistPoolHistory":true}\n')
        fw_dir = Path(self.layout.firmware_pid_path).parent
        fw_dir.mkdir(parents=True, exist_ok=True)
        Path(self.layout.firmware_pid_path).write_text(str(os.getpid()) + '\n')
        try:
            with self.assertRaises(b.BackupError) as ctx:
                b.snapshot(self.layout, 'blocked-by-fw', network_status=lambda: {'ok': True, 'interfaces': []})
            self.assertEqual(ctx.exception.code, 'firmware-busy')
        finally:
            Path(self.layout.firmware_pid_path).unlink()

        # Indeterminate PID file (malformed, empty, symlink, oversized/truncated, hardlink) must fail closed as active
        hl_src = fw_dir / 'hl-pid-source'
        hl_src.write_text('99999999\n')
        try:
            for bad_kind in ('malformed', 'empty', 'symlink', 'oversized_truncated', 'hardlink'):
                p = Path(self.layout.firmware_pid_path)
                if bad_kind == 'symlink':
                    p.symlink_to('/etc/hosts')
                elif bad_kind == 'empty':
                    p.write_text('')
                elif bad_kind == 'oversized_truncated':
                    p.write_text('99999999\n' + ('x' * 80))
                elif bad_kind == 'hardlink':
                    os.link(str(hl_src), str(p))
                else:
                    p.write_text('not-a-pid\n')
                try:
                    self.assertTrue(b._firmware_job_active(self.layout), bad_kind + ' PID must fail closed')
                    with self.assertRaises(b.BackupError) as ctx_bad:
                        b.snapshot(self.layout, 'blocked-' + bad_kind, network_status=lambda: {'ok': True, 'interfaces': []})
                    self.assertEqual(ctx_bad.exception.code, 'firmware-busy')
                finally:
                    p.unlink()
        finally:
            hl_src.unlink()

        # Mid-check activation: firmware job starts right after pool_lock is acquired (after pre-lock check)
        orig_enter = b._PoolLock.__enter__
        pool_path = self.layout.pool_lock_path
        fw_pid = Path(self.layout.firmware_pid_path)
        def activate_on_pool_lock(lock_self):
            res = orig_enter(lock_self)
            if lock_self.path == pool_path:
                fw_pid.write_text(str(os.getpid()) + '\n')
            return res
        try:
            with mock.patch.object(b._PoolLock, '__enter__', activate_on_pool_lock):
                with self.assertRaises(b.BackupError) as ctx_mid:
                    b.snapshot(self.layout, 'blocked-mid', network_status=lambda: {'ok': True, 'interfaces': []})
                self.assertEqual(ctx_mid.exception.code, 'firmware-busy')
        finally:
            if fw_pid.exists():
                fw_pid.unlink()

    def test_restore_preserves_history_freshness_ordering(self):
        # preserving mtime across snapshot/export/import/restore, rejecting partially
        # timestamped V2 manifests, direct partial-mtime _plan fallback, rollback mtime restoration,
        # and lstat EIO fail-closed in _read_optional_info and _Journal.capture.
        import errno as _errno
        import time
        now = int(time.time())
        Path(self.layout.etc, 'scripta.conf').write_text(json.dumps({
            'userChartsSaveTo': 'SD',
            'userPersistPoolHistory': True,
            'userPersistFailoverHistory': True,
            'userPersistClockHistory': True,
        }))
        Path(self.layout.var).mkdir(parents=True, exist_ok=True)
        Path(self.layout.ram).mkdir(parents=True, exist_ok=True)
        sd_pool = Path(self.layout.var, 'pool-history.json')
        ram_pool = Path(self.layout.ram, 'pool-history.json')
        sd_pool.write_text('{"version":2,"pools":{"sd_auth":{}},"updated":200}')
        ram_pool.write_text('{"version":2,"pools":{"ram_stale":{}},"updated":100}')
        os.utime(str(sd_pool), (now - 10, now - 10))
        os.utime(str(ram_pool), (now - 300, now - 300))

        b.snapshot(self.layout, 'freshness-snap', network_status=lambda: {'ok': True, 'interfaces': []})
        exported = b.export_bytes(self.layout, 'freshness-snap')
        b.import_bytes(self.layout, 'freshness-imported', exported)
        # Corrupt live files and invert live mtimes before restore
        sd_pool.write_text('{"corrupt":1}')
        ram_pool.write_text('{"corrupt":2}')
        os.utime(str(sd_pool), (now - 500, now - 500))
        os.utime(str(ram_pool), (now - 1, now - 1))

        b.restore(self.layout, 'freshness-imported')
        self.assertGreater(sd_pool.stat().st_mtime, ram_pool.stat().st_mtime,
                           'authoritative SD copy must remain strictly newer than stale RAM copy after restore')
        self.assertAlmostEqual(sd_pool.stat().st_mtime, now - 10, delta=1.0)
        self.assertAlmostEqual(ram_pool.stat().st_mtime, now - 300, delta=1.0)

        # Older V2 archive without any mtime in manifest.json: active SD copy still stays newer than RAM!
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(exported), 'r') as src_zip:
            manifest = json.loads(src_zip.read('manifest.json').decode('utf-8'))
            for entry in manifest['files']:
                entry.pop('mtime', None)
            m_bytes = b._json_bytes(manifest)
            with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as dst_zip:
                for info in src_zip.infolist():
                    if info.filename == 'manifest.json':
                        dst_zip.writestr('manifest.json', m_bytes)
                    elif info.filename == 'manifest.sha256':
                        dst_zip.writestr('manifest.sha256', (b._sha256(m_bytes) + '\n').encode('ascii'))
                    else:
                        dst_zip.writestr(info.filename, src_zip.read(info.filename))
        b.import_bytes(self.layout, 'freshness-nomtime', buf.getvalue())
        b.restore(self.layout, 'freshness-nomtime')
        self.assertGreater(sd_pool.stat().st_mtime, ram_pool.stat().st_mtime,
                           'older V2 backup without mtime must keep configured active SD copy newer than RAM')

        # partially timestamped V2 archive (var/pool-history.json has mtime, ram/ lacks it) MUST be rejected!
        buf_partial = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(exported), 'r') as src_zip:
            manifest = json.loads(src_zip.read('manifest.json').decode('utf-8'))
            for entry in manifest['files']:
                if entry['path'] == 'ram/pool-history.json':
                    entry.pop('mtime', None)
            m_bytes = b._json_bytes(manifest)
            with zipfile.ZipFile(buf_partial, 'w', compression=zipfile.ZIP_DEFLATED) as dst_zip:
                for info in src_zip.infolist():
                    if info.filename == 'manifest.json':
                        dst_zip.writestr('manifest.json', m_bytes)
                    elif info.filename == 'manifest.sha256':
                        dst_zip.writestr('manifest.sha256', (b._sha256(m_bytes) + '\n').encode('ascii'))
                    else:
                        dst_zip.writestr(info.filename, src_zip.read(info.filename))
        with self.assertRaises(b.BackupError) as ctx_partial:
            b.import_bytes(self.layout, 'freshness-partial', buf_partial.getvalue())
        self.assertEqual(ctx_partial.exception.code, 'unsafe-archive')

        # Defense-in-depth: direct _plan() with partial mtimes still assigns active SD > stale RAM
        loaded_files, _fmt, loaded_mt = b._load_backup_with_mtimes(self.layout, 'freshness-snap')
        partial_mt = dict(loaded_mt)
        partial_mt.pop('ram/pool-history.json', None)
        plan_changes = b._plan(self.layout, 'v2', loaded_files, 'partial-plan', mtimes=partial_mt)
        mt_by_path = {c.path: c.mtime for c in plan_changes}
        self.assertGreater(mt_by_path[str(sd_pool)], mt_by_path[str(ram_pool)])

        # Rollback preserves original pre-restore mtime ordering (SD > RAM)
        os.utime(str(sd_pool), (now - 20, now - 20))
        os.utime(str(ram_pool), (now - 400, now - 400))
        b._mkdir(self.layout.rollback_dir, 0o700)
        j = b._Journal(self.layout)
        j.capture(b._Change(str(sd_pool), b'{}', 0o664))
        j.capture(b._Change(str(ram_pool), b'{}', 0o664))
        j.commit()
        sd_pool.write_text('{"mutated":1}')
        ram_pool.write_text('{"mutated":2}')
        os.utime(str(sd_pool), (now - 600, now - 600))
        os.utime(str(ram_pool), (now - 2, now - 2))
        b.recover_rollback(self.layout)
        self.assertGreater(sd_pool.stat().st_mtime, ram_pool.stat().st_mtime,
                           'rollback recovery must restore original mtime ordering')
        self.assertAlmostEqual(sd_pool.stat().st_mtime, now - 20, delta=1.0)
        self.assertAlmostEqual(ram_pool.stat().st_mtime, now - 400, delta=1.0)

        # transient lstat EIO in _read_optional_info and _Journal.capture must raise BackupError('io'),
        # never misclassifying an existing file as absent.
        real_lstat = os.lstat
        def fail_sd_lstat(p):
            if str(p) == str(sd_pool):
                raise OSError(_errno.EIO, 'simulated lstat EIO', p)
            return real_lstat(p)
        with mock.patch.object(b.os, 'lstat', side_effect=fail_sd_lstat):
            with self.assertRaises(b.BackupError) as ctx_ro:
                b._read_optional_info(str(sd_pool), b.MAX_FILE_BYTES, 'io')
            self.assertEqual(ctx_ro.exception.code, 'io')
            j_err = b._Journal(self.layout)
            with self.assertRaises(b.BackupError) as ctx_jc:
                j_err.capture(b._Change(str(sd_pool), b'{}', 0o664))
            self.assertEqual(ctx_jc.exception.code, 'io')
            with self.assertRaises(b.BackupError) as ctx_ul:
                b._unlink_file(str(sd_pool))
            self.assertEqual(ctx_ul.exception.code, 'io')

    def test_round36_lstat_eio_and_clock_buffer_mtimes(self):
        # H2, M2 + #2:
        # 1) lstat EIO on rollback journal/dir raises BackupError('rollback-failed') and preserves .rollback intact.
        # 2) lstat EIO on nested baseline.json or measured-rates-control.json raises BackupError/StoreError (never omits).
        # 3) Partially timestamped var/clock-history.json + ram/clock-history-sd-buffer.json is rejected on import
        # and ordered var > sd-buffer > ram in direct _plan() fallback when SD is active.
        import errno as _errno
        import time
        import measured_rate_store as mrs

        now = int(time.time())
        Path(self.layout.etc, 'scripta.conf').write_text(json.dumps({'userPersistClockHistory': True}))
        Path(self.layout.var).mkdir(parents=True, exist_ok=True)
        Path(self.layout.ram).mkdir(parents=True, exist_ok=True)
        sd_ck = Path(self.layout.var, 'clock-history.json')
        buf_ck = Path(self.layout.ram, 'clock-history-sd-buffer.json')
        ram_ck = Path(self.layout.ram, 'clock-history.json')
        sd_ck.write_text('{"version":3,"runs":[{"id":"sd"}]}')
        buf_ck.write_text('{"version":3,"runs":[{"id":"buf"}]}')
        ram_ck.write_text('{"version":3,"runs":[{"id":"ram"}]}')
        os.utime(str(sd_ck), (now - 10, now - 10))
        os.utime(str(buf_ck), (now - 20, now - 20))
        os.utime(str(ram_ck), (now - 30, now - 30))

        # H1 / EIO on journal.json must NOT call _commit_rollback_removal() or discard .rollback
        b._mkdir(self.layout.rollback_dir, 0o700)
        j = b._Journal(self.layout)
        j.capture(b._Change(str(sd_ck), b'{}', 0o664))
        j.commit()
        journal_path = Path(self.layout.rollback_dir, 'journal.json')
        self.assertTrue(journal_path.is_file())
        real_lstat = os.lstat

        def fail_journal(p):
            if str(p) == str(journal_path):
                raise OSError(_errno.EIO, 'simulated journal lstat EIO', p)
            return real_lstat(p)

        with mock.patch.object(b.os, 'lstat', side_effect=fail_journal):
            with self.assertRaises(b.BackupError) as ctx_j:
                b._recover_rollback_impl(self.layout)
            self.assertEqual(ctx_j.exception.code, 'rollback-failed')
        self.assertTrue(journal_path.is_file(), 'EIO on journal.json must preserve .rollback intact')

        def fail_rbdir(p):
            if str(p) == str(self.layout.rollback_dir):
                raise OSError(_errno.EIO, 'simulated rollback_dir lstat EIO', p)
            return real_lstat(p)

        with mock.patch.object(b.os, 'lstat', side_effect=fail_rbdir):
            with self.assertRaises(b.BackupError) as ctx_rp:
                b._recover_pending(self.layout)
            self.assertEqual(ctx_rp.exception.code, 'rollback-failed')
            with self.assertRaises(b.BackupError) as ctx_rc:
                b.recover(self.layout)
            self.assertEqual(ctx_rc.exception.code, 'rollback-failed')
        b.recover_rollback(self.layout)
        self.assertFalse(Path(self.layout.rollback_dir).exists())

        # H2 / EIO on nested baseline.json raises BackupError('io'), EIO on measured control raises StoreError
        bl_file = Path(self.layout.baselines, 'camp1', 'blake256r8', 'baseline.json')
        bl_file.parent.mkdir(parents=True, exist_ok=True)
        bl_file.write_text('{"baseline":1}')
        ctrl_file = Path(self.layout.var, 'measured-rates-control.json')
        ctrl_file.write_text('{"generation":"g1","target":"SD"}')

        def fail_bl(p):
            if str(p) == str(bl_file):
                raise OSError(_errno.EIO, 'simulated baseline lstat EIO', p)
            return real_lstat(p)

        with mock.patch.object(b.os, 'lstat', side_effect=fail_bl):
            with self.assertRaises(b.BackupError) as ctx_bl:
                b._walk_baselines(self.layout, read=True)
            self.assertEqual(ctx_bl.exception.code, 'io')

        def fail_ctrl(p):
            if str(p) == str(ctrl_file):
                raise OSError(_errno.EIO, 'simulated control lstat EIO', p)
            return real_lstat(p)

        with mock.patch.object(mrs.os, 'lstat', side_effect=fail_ctrl):
            with self.assertRaises(mrs.StoreError):
                mrs._read_control(self.layout.var)

        def fail_var_dir(p):
            if str(p) == str(self.layout.var):
                raise OSError(_errno.EIO, 'simulated var dir lstat EIO', p)
            return real_lstat(p)

        with mock.patch.object(b.os, 'lstat', side_effect=fail_var_dir):
            with self.assertRaises(b.BackupError) as ctx_mf:
                b._measured_files(self.layout)
            self.assertEqual(ctx_mf.exception.code, 'measured')

        ctrl_file.unlink()
        # M2: partially timestamped clock SD buffer group rejected by import_bytes, ordered in _plan fallback
        b.snapshot(self.layout, 'ck-group-snap', network_status=lambda: {'ok': True, 'interfaces': []})
        exported = b.export_bytes(self.layout, 'ck-group-snap')
        buf_partial = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(exported), 'r') as src_zip:
            manifest = json.loads(src_zip.read('manifest.json').decode('utf-8'))
            for entry in manifest['files']:
                if entry['path'] == 'ram/clock-history-sd-buffer.json':
                    entry.pop('mtime', None)
            m_bytes = b._json_bytes(manifest)
            with zipfile.ZipFile(buf_partial, 'w', compression=zipfile.ZIP_DEFLATED) as dst_zip:
                for info in src_zip.infolist():
                    if info.filename == 'manifest.json':
                        dst_zip.writestr('manifest.json', m_bytes)
                    elif info.filename == 'manifest.sha256':
                        dst_zip.writestr('manifest.sha256', (b._sha256(m_bytes) + '\n').encode('ascii'))
                    else:
                        dst_zip.writestr(info.filename, src_zip.read(info.filename))
        with self.assertRaises(b.BackupError) as ctx_ckp:
            b.import_bytes(self.layout, 'ck-group-partial', buf_partial.getvalue())
        self.assertEqual(ctx_ckp.exception.code, 'unsafe-archive')

        loaded_files, _fmt, loaded_mt = b._load_backup_with_mtimes(self.layout, 'ck-group-snap')
        partial_mt = dict(loaded_mt)
        partial_mt.pop('ram/clock-history-sd-buffer.json', None)
        plan_changes = b._plan(self.layout, 'v2', loaded_files, 'ck-partial-plan', mtimes=partial_mt)
        mt_by_path = {c.path: c.mtime for c in plan_changes}
        self.assertGreater(mt_by_path[str(sd_ck)], mt_by_path[str(buf_ck)])
        self.assertGreater(mt_by_path[str(buf_ck)], mt_by_path[str(ram_ck)])

        # Export builds ZIP directly from verified members (never omits via silent second walk),
        # and os.walk errors during bundle load raise BackupError('io').
        snap_dir = b._backup_dir(self.layout, 'ck-group-snap')
        real_walk = os.walk
        def walk_with_error(top, *a, **kw):
            onerror = kw.get('onerror')
            if onerror is not None:
                onerror(OSError(_errno.EIO, 'simulated walk EIO', top))
            return iter(())
        with mock.patch.object(b.os, 'walk', side_effect=walk_with_error):
            with self.assertRaises(b.BackupError) as ctx_wk:
                b._load_v2_bundle(snap_dir)
            self.assertEqual(ctx_wk.exception.code, 'io')
        # Confirm _zip_bytes uses verified files without needing a second walk pass:
        walk_calls = []
        def counting_walk(*a, **kw):
            walk_calls.append(a[0])
            return real_walk(*a, **kw)
        with mock.patch.object(b.os, 'walk', side_effect=counting_walk):
            zblob, zfiles = b._zip_bytes(snap_dir)
        self.assertEqual(len(walk_calls), 1, '_zip_bytes must not rely on a separate second os.walk pass')
        with zipfile.ZipFile(io.BytesIO(zblob), 'r') as zf:
            self.assertEqual(set(zf.namelist()), set(zfiles) | set(b.ENVELOPE))

        # Real valid measured-rate dataset succeeds in _collect_measured(), then planting a FIFO
        # at the SQLite journal path fails closed immediately without blocking (both directly and in collector).
        store = Store(self.layout.ram, self.layout.var)
        store.set_target('SD', now=999)
        valid_measured = b._collect_measured(self.layout)
        self.assertIn('measured/control.json', valid_measured)
        self.assertIn('measured/history.sqlite', valid_measured)
        real_gen = json.loads(Path(self.layout.var, 'measured-rates-control.json').read_text())['generation']
        fifo_path = Path(self.layout.var, 'measured-rates-%s.sqlite-journal' % real_gen)
        os.mkfifo(str(fifo_path))
        try:
            with self.assertRaises(b.BackupError) as ctx_fifo:
                b._read_nofollow(str(fifo_path), b.MAX_DB_BYTES)
            self.assertEqual(ctx_fifo.exception.code, 'io')
            with self.assertRaises(b.BackupError) as ctx_mfifo:
                b._collect_measured(self.layout)
            self.assertEqual(ctx_mfifo.exception.code, 'measured')
        finally:
            if fifo_path.exists():
                fifo_path.unlink()
            for mf in b._measured_files(self.layout):
                if os.path.lexists(mf):
                    os.unlink(mf)

        # Out-of-range mtime on one member of a history group normalizes timestamps monotonically
        # into [0, 4102444800] preserving exact relative freshness, while genuinely partial mtime
        # dicts still drop timestamps for the whole group so _load_v2_bundle() always accepts it.
        out_of_range_manifest = b._manifest_for(
            loaded_files,
            mtimes={'var/clock-history.json': 100.0, 'ram/clock-history-sd-buffer.json': 200.0, 'ram/clock-history.json': -10.0},
        )
        ck_entries = {e['path']: e for e in out_of_range_manifest['files'] if 'clock-history' in e['path']}
        self.assertTrue(all('mtime' in e and 0.0 <= e['mtime'] <= 4102444800.0 for e in ck_entries.values()),
                        'finite out-of-range mtime must normalize all group members into valid range')
        self.assertGreater(ck_entries['ram/clock-history-sd-buffer.json']['mtime'],
                           ck_entries['var/clock-history.json']['mtime'])
        self.assertGreater(ck_entries['var/clock-history.json']['mtime'],
                           ck_entries['ram/clock-history.json']['mtime'])
        partial_missing_manifest = b._manifest_for(
            loaded_files,
            mtimes={'var/clock-history.json': 100.0, 'ram/clock-history-sd-buffer.json': 200.0},
        )
        ck_missing = {e['path']: e for e in partial_missing_manifest['files'] if 'clock-history' in e['path']}
        self.assertTrue(all('mtime' not in e for e in ck_missing.values()),
                        'missing group member in mtimes must omit mtimes for the entire group')

        # End-to-end snapshot -> export -> import -> restore -> clock-history-recorder.open_runs(True):
        # newer populated SD buffer (200) beats older SD history (100) even when inactive RAM has mtime -10.
        ck_spec = importlib.util.spec_from_file_location('clock_rec_m39', ROOT / 'overlay/opt/scripta/bin/clock-history-recorder.py')
        ck_mod = importlib.util.module_from_spec(ck_spec)
        ck_spec.loader.exec_module(ck_mod)
        ck_mod.write_runs(str(sd_ck), [{'id': 'stale-sd-run', 'start_ts': 10, 'end_ts': 20, 'boards': []}], 100)
        ck_mod.write_runs(str(buf_ck), [{'id': 'fresh-buf-run', 'start_ts': 30, 'end_ts': 40, 'boards': []}], 200)
        ck_mod.write_runs(str(ram_ck), [{'id': 'old-ram-run', 'start_ts': 1, 'end_ts': 5, 'boards': []}], 10)
        os.utime(str(sd_ck), (100, 100))
        os.utime(str(buf_ck), (200, 200))
        os.utime(str(ram_ck), (-10, -10))
        b.snapshot(self.layout, 'ck-oor-snap', network_status=lambda: {'ok': True, 'interfaces': []})
        oor_zip = b.export_bytes(self.layout, 'ck-oor-snap')
        restore_layout = b.Layout(os.path.join(self.root, 'oor-restore-target'))
        os.makedirs(restore_layout.etc)
        b.import_bytes(restore_layout, 'ck-oor-imported', oor_zip)
        b.restore(restore_layout, 'ck-oor-imported')
        r_sd = Path(restore_layout.var, 'clock-history.json')
        r_buf = Path(restore_layout.ram, 'clock-history-sd-buffer.json')
        r_ram = Path(restore_layout.ram, 'clock-history.json')
        self.assertGreater(r_buf.stat().st_mtime, r_sd.stat().st_mtime,
                           'restored SD buffer must remain newer than older SD clock history')
        self.assertGreater(r_sd.stat().st_mtime, r_ram.stat().st_mtime,
                           'restored SD clock history must remain newer than negative-mtime RAM copy')
        with mock.patch.multiple(ck_mod, SD_HISTORY=str(r_sd), SD_BUFFER_HISTORY=str(r_buf), RAM_HISTORY=str(r_ram)):
            got_runs, _legacy = ck_mod.open_runs(True)
        self.assertEqual(len(got_runs), 1)
        self.assertEqual(got_runs[0]['id'], 'fresh-buf-run',
                         'clock-history-recorder must select newer restored SD buffer over stale SD history')

        # Sub-microsecond mtime ordering (SD=100.0000000 vs Buffer=99.9999998 vs RAM=-10) must
        # NOT collapse into a tie on snapshot/restore OR rollback!
        os.utime(str(sd_ck), ns=(100000000000, 100000000000))
        os.utime(str(buf_ck), ns=(99999999800, 99999999800))
        os.utime(str(ram_ck), ns=(-10000000000, -10000000000))
        b.snapshot(self.layout, 'ck-subus-snap', network_status=lambda: {'ok': True, 'interfaces': []})
        subus_zip = b.export_bytes(self.layout, 'ck-subus-snap')
        subus_layout = b.Layout(os.path.join(self.root, 'subus-restore-target'))
        os.makedirs(subus_layout.etc)
        b.import_bytes(subus_layout, 'ck-subus-imported', subus_zip)
        b.restore(subus_layout, 'ck-subus-imported')
        s_sd = Path(subus_layout.var, 'clock-history.json')
        s_buf = Path(subus_layout.ram, 'clock-history-sd-buffer.json')
        s_ram = Path(subus_layout.ram, 'clock-history.json')
        self.assertGreater(s_sd.stat().st_mtime, s_buf.stat().st_mtime,
                           'sub-microsecond newer SD copy must remain strictly newer than older buffer after restore')
        self.assertGreater(s_buf.stat().st_mtime, s_ram.stat().st_mtime)
        with mock.patch.multiple(ck_mod, SD_HISTORY=str(s_sd), SD_BUFFER_HISTORY=str(s_buf), RAM_HISTORY=str(s_ram)):
            got_subus, _ = ck_mod.open_runs(True)
        self.assertEqual(got_subus[0]['id'], 'stale-sd-run',
                         'clock-history-recorder must select strictly newer restored SD copy over older buffer')

        # Rollback preserves exact nanosecond ordering (SD 100.0000000 > Buffer 99.9999998)
        b._mkdir(self.layout.rollback_dir, 0o700)
        j_ns = b._Journal(self.layout)
        j_ns.capture(b._Change(str(sd_ck), b'{}', 0o664))
        j_ns.capture(b._Change(str(buf_ck), b'{}', 0o664))
        j_ns.commit()
        os.utime(str(sd_ck), (now - 500, now - 500))
        os.utime(str(buf_ck), (now - 1, now - 1))
        b.recover_rollback(self.layout)
        self.assertGreater(sd_ck.stat().st_mtime_ns, buf_ck.stat().st_mtime_ns,
                           'rollback must preserve sub-microsecond SD > buffer mtime ordering')

        # Rollback preserves negative pre-restore mtimes instead of dropping them and bumping stale files to now.
        os.utime(str(sd_ck), (now - 60, now - 60))
        os.utime(str(buf_ck), (-10, -10))
        b._mkdir(self.layout.rollback_dir, 0o700)
        j_neg = b._Journal(self.layout)
        j_neg.capture(b._Change(str(sd_ck), b'{}', 0o664))
        j_neg.capture(b._Change(str(buf_ck), b'{}', 0o664))
        j_neg.commit()
        sd_ck.write_text('{"mutated":"sd"}')
        buf_ck.write_text('{"mutated":"buf"}')
        os.utime(str(sd_ck), (now - 500, now - 500))
        os.utime(str(buf_ck), (now - 1, now - 1))
        b.recover_rollback(self.layout)
        self.assertAlmostEqual(buf_ck.stat().st_mtime, -10.0, delta=1.0,
                               msg='rollback must restore negative pre-restore mtime instead of current time')
        self.assertGreater(sd_ck.stat().st_mtime, buf_ck.stat().st_mtime,
                           'rollback must preserve pre-restore SD > negative-mtime buffer freshness ordering')

        # Export and import agree on MAX_ARCHIVE_BYTES for data payloads even when envelope files push
        # raw expanded member sum slightly past MAX_ARCHIVE_BYTES.
        limit_root = Path(self.root, 'limit-check')
        limit_layout = b.Layout(str(limit_root))
        os.makedirs(limit_layout.etc)
        os.makedirs(limit_layout.var)
        Path(limit_layout.etc, 'scripta.conf').write_text('{"userChartsSaveTo":"RAM"}')
        # Compute exact padding so total data bytes == small patched MAX_ARCHIVE_BYTES while envelope adds >300 bytes
        net_fn = lambda: {'ok': True, 'interfaces': []}
        b.snapshot(limit_layout, 'base-size', network_status=net_fn)
        base_files, _ = b._load_backup_directory(b._backup_dir(limit_layout, 'base-size'))
        base_bytes = sum(len(v) for v in base_files.values())
        target_cap = base_bytes + 4096
        Path(limit_layout.var, 'pool-history.json').write_bytes(b'a' * 4096)
        with mock.patch.object(b, 'MAX_ARCHIVE_BYTES', target_cap):
            b.snapshot(limit_layout, 'exact-cap', network_status=net_fn)
            exact_zip = b.export_bytes(limit_layout, 'exact-cap')
            b.import_bytes(limit_layout, 'exact-cap-imported', exact_zip)
            # 1 byte over MAX_ARCHIVE_BYTES data limit must still be rejected on snapshot
            Path(limit_layout.var, 'pool-history.json').write_bytes(b'a' * 4097)
            with self.assertRaises(b.BackupError) as ctx_over:
                b.snapshot(limit_layout, 'over-cap', network_status=net_fn)
            self.assertEqual(ctx_over.exception.code, 'limit')
        # And 1 byte over MAX_ARCHIVE_BYTES data limit must also be rejected directly on import_bytes
        with mock.patch.object(b, 'MAX_ARCHIVE_BYTES', target_cap - 1):
            with self.assertRaises(b.BackupError) as ctx_imp_over:
                b.import_bytes(limit_layout, 'over-cap-imported', exact_zip)
            self.assertEqual(ctx_imp_over.exception.code, 'limit')


if __name__ == '__main__':
    unittest.main(verbosity=2)
