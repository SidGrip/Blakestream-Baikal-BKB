#!/usr/bin/env python3
"""First-install reconciliation tests without accessing miner hardware."""
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('firstboot', ROOT / 'overlay/opt/scripta/bin/firmware-firstboot.py')
boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boot)


class FirstBootTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ('etc', 'run', 'firmware', 'var'):
            (self.root / name).mkdir()
        values = {'ETC': str(self.root / 'etc'), 'RUN': str(self.root / 'run'),
                  'STATE': str(self.root / 'etc'),
                  'FW': str(self.root / 'firmware'), 'PENDING': str(self.root / 'etc/pending'),
                  'SWAP_PENDING': str(self.root / 'etc/hardware-swap.pending'),
                  'RECOVERY_REQUIRED': str(self.root / 'etc/recovery-required'),
                  'RESULT': str(self.root / 'etc/result.json'), 'LOG': str(self.root / 'var/firstboot.log'),
                  'ACTIVE': str(self.root / 'run/active'),
                  'BOOT_STATUS': str(self.root / 'run/bkb-boot-check.json'),
                  'BOOT_DONE': str(self.root / 'run/bkb-boot-check.done'),
                  'EMERGENCY_HOLD': str(self.root / 'run/bkb-firmware-emergency-hold'),
                  'PHASE': str(self.root / 'run/bkb-firmware-phase'),
                  'SUNXI_INFO': str(self.root / 'sunxi_info'),
                  'CPUINFO': str(self.root / 'cpuinfo'),
                  'POOL_LOCK': str(self.root / 'run/pool-settings.lock'),
                  'START_LOCK': str(self.root / 'run/bkb-firmware-start.lock'),
                  'APPLY_LOCK': str(self.root / 'run/bkb-firmware-apply.lock'),
                  'LAUNCH_LOCK': str(self.root / 'launcher.lock')}
        for name, value in values.items():
            patcher = mock.patch.object(boot, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ('chown', 'fchown'):
            patcher = mock.patch.object(boot.os, name)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(boot, 'bridge_running', return_value=True)
        self.bridge_running = patcher.start()
        self.addCleanup(patcher.stop)
        self.settings = self.root / 'etc/scripta.conf'
        self.options = self.root / 'etc/miner.options.json'
        self.settings.write_text(json.dumps({'userAdjustableClocks': False,
            'userAutoFan': False, 'userDev': False, 'userAutoFanMin': 40, 'userTz': 'UTC'}))
        self.options.write_text(json.dumps([
            {'key': 'api-port', 'value': '4028'},
            {'key': 'baikal-options', 'value': '600:40:55'},
            {'key': 'baikal-experimental-clock-index', 'value': True},
            {'key': 'baikal-board-clock-index', 'value': '8:8:8'},
            {'key': 'baikal-clock-mode', 'value': 'individual'}]))
        Path(boot.PENDING).write_text('pending')
        (self.root / 'firmware/ENCODER_READY').write_text('ready')
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 30000091782c055334f2852402904620\n')

    def check(self, digest, expected):
        verifier = mock.Mock(return_value=digest)
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()
        saved = json.loads(self.settings.read_text())
        self.assertIs(saved['userAdjustableClocks'], expected)
        self.assertIs(saved['userAutoFan'], False)
        self.assertIs(saved['userDev'], False)
        self.assertEqual(saved['userAutoFanMin'], 40)
        self.assertEqual(saved['userTz'], 'UTC')
        self.assertFalse(Path(boot.PENDING).exists())
        self.assertTrue(json.loads(Path(boot.RESULT).read_text())['ok'])
        identity = json.loads((self.root / 'etc/bkb-firmware-identity.json').read_text())
        self.assertEqual(identity['chip_md5'], digest)
        self.assertFalse((self.root / 'run/bkb-firmware-identity.json').exists())
        options = {entry['key']: entry['value'] for entry in json.loads(self.options.read_text())}
        self.assertEqual(options, {'api-port': '4028', 'baikal-options': '400:40:55'})
        self.assertEqual((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists(), expected)
        self.assertFalse(Path(boot.ACTIVE).exists())

    def test_custom_enables_only_clocks_at_default(self):
        self.check(boot.CUSTOM_MD5, True)
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())

    def test_custom_v2_and_v2_dev_enable_clocks_and_multi_algo_marker(self):
        for digest in (boot.CUSTOM_V2_MD5, boot.CUSTOM_V2_DEV_MD5):
            with self.subTest(digest=digest):
                self.setUp()
                self.check(digest, True)
                record = json.loads((self.root / 'etc/bkb-firmware-identity.json').read_text())
                self.assertEqual(record['identity'], 'CUSTOM V2')
                marker = (self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').read_text()
                self.assertIn('bridge_firmware=CUSTOM V2', marker)
                self.assertIn('chip_md5=' + digest, marker)

    def test_legacy_v1_still_detected_without_relabeling(self):
        digest = '0e8467eddabf589ad94549a8d572c759'
        self.check(digest, True)
        record = json.loads((self.root / 'etc/bkb-firmware-identity.json').read_text())
        self.assertEqual(record['identity'], 'CUSTOM V1')
        marker = (self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').read_text()
        self.assertIn('bridge_firmware=CUSTOM V1', marker)
        self.assertIn('chip_md5=' + digest, marker)

    def test_stock_leaves_clocks_disabled(self):
        self.check(boot.STOCK_MD5, False)

    def test_later_boot_does_not_read_or_change_any_preferences(self):
        self.check(boot.CUSTOM_MD5, True)
        changed = {'userAdjustableClocks': False, 'userAutoFan': True, 'userDev': True}
        self.settings.write_text(json.dumps(changed))
        self.options.write_text('[{"key":"baikal-board-clock-index","value":"8:8:8"}]')
        before = self.options.read_bytes()
        verifier = mock.Mock(side_effect=AssertionError('must not read'))
        self.assertEqual(boot.reconcile(verifier), 0)
        self.assertEqual(json.loads(self.settings.read_text()), changed)
        self.assertEqual(self.options.read_bytes(), before)
        Path(boot.PENDING).write_text('interrupted after completed result')
        self.assertEqual(boot.reconcile(verifier), 0)
        self.assertEqual(json.loads(self.settings.read_text()), changed)
        verifier.assert_not_called()

    def test_normal_update_without_image_marker_is_noop(self):
        Path(boot.PENDING).unlink()
        before = self.settings.read_bytes()
        verifier = mock.Mock()
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_not_called()
        self.assertEqual(self.settings.read_bytes(), before)

    def test_recovery_marker_keeps_pending_and_never_restores_or_reads(self):
        Path(boot.RECOVERY_REQUIRED).write_text('recovery required')
        Path(boot.RECOVERY_REQUIRED).chmod(0o600)
        verifier = mock.Mock(side_effect=AssertionError('must not read bridge'))
        with mock.patch.object(boot, 'restore_bridge', side_effect=AssertionError('must not restore GPIO')):
            self.assertEqual(boot.reconcile(verifier), 1)
            self.assertTrue(Path(boot.PENDING).exists())
            self.assertFalse(Path(boot.RESULT).exists())
            verifier.assert_not_called()
            Path(boot.ACTIVE).write_text('{}')
            self.assertEqual(boot.reconcile(verifier), 1)
            self.assertEqual(boot.recover(), 1)
            self.assertTrue(Path(boot.ACTIVE).exists())
            self.assertTrue(Path(boot.PENDING).exists())

    def test_unknown_and_legacy_custom_are_not_authorized(self):
        self.assertEqual(boot.reconcile(lambda log: 'f' * 32), 1)
        self.assertFalse(json.loads(self.settings.read_text())['userAdjustableClocks'])
        self.assertFalse((self.root / 'etc/bkb-firmware-identity.json').exists())
        self.assertFalse((self.root / 'run/bkb-firmware-identity.json').exists())
        self.assertEqual(json.loads(Path(boot.RESULT).read_text())['identity'], 'UNKNOWN')
        self.assertFalse(Path(boot.PENDING).exists())

    def test_failed_read_is_recorded_and_not_repeated(self):
        verifier = mock.Mock(side_effect=RuntimeError('read failed'))
        self.assertEqual(boot.reconcile(verifier), 1)
        self.assertIn('read failed', Path(boot.RESULT).read_text())
        self.assertFalse(json.loads(self.settings.read_text())['userAdjustableClocks'])
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()

    def test_missing_encoder_does_not_enable_custom(self):
        (self.root / 'firmware/ENCODER_READY').unlink()
        self.assertEqual(boot.reconcile(lambda log: boot.CUSTOM_MD5), 1)
        self.assertFalse(json.loads(self.settings.read_text())['userAdjustableClocks'])
        self.assertFalse((self.root / 'etc/bkb-firmware-identity.json').exists())
        self.assertFalse((self.root / 'run/bkb-firmware-identity.json').exists())

    def test_invalid_options_dont_touch_hardware(self):
        self.options.write_text('{}')
        verifier = mock.Mock()
        self.assertEqual(boot.reconcile(verifier), 1)
        verifier.assert_not_called()
        self.assertFalse(json.loads(self.settings.read_text())['userAdjustableClocks'])

    def test_busy_launcher_does_not_touch_settings(self):
        with open(boot.LAUNCH_LOCK, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            verifier = mock.Mock()
            before = self.settings.read_bytes()
            self.assertEqual(boot.reconcile(verifier), 1)
            verifier.assert_not_called()
            self.assertEqual(self.settings.read_bytes(), before)
            self.assertFalse(Path(boot.PENDING).exists())
        self.settings.write_text('{"userAdjustableClocks":true,"userAutoFan":true}')
        self.assertEqual(boot.reconcile(verifier), 0)
        self.assertTrue(json.loads(self.settings.read_text())['userAdjustableClocks'])

    def test_active_firmware_job_is_untouched(self):
        (self.root / 'run/bkb-firmware.lock').write_text('other operation')
        verifier = mock.Mock()
        self.assertEqual(boot.reconcile(verifier), 1)
        verifier.assert_not_called()
        self.assertEqual((self.root / 'run/bkb-firmware.lock').read_text(), 'other operation')

    def test_verify_uses_read_only_job_and_requires_app_mode(self):
        def run(command, timeout, log, extra_env=None):
            self.assertEqual(command, [boot.WRAPPER, 'run-job', 'verify'])
            self.assertEqual(timeout, 110)
            self.assertIsInstance(extra_env, dict)
            self.assertTrue(extra_env['BKB_JOB_ID'].startswith('firstboot-'))
            (self.root / 'run/bkb-firmware-result.env').write_text(
                'op=verify\nok=1\nchip_md5=' + boot.CUSTOM_MD5 + '\n')
            (self.root / 'run/bkb-firmware-progress.log').write_text('Normal mode: True\n')
            return 0
        with mock.patch.object(boot, 'run_command', side_effect=run):
            self.assertEqual(boot.verify_chip(io.StringIO()), boot.CUSTOM_MD5)

    def test_read_timeout_restores_gpio_and_clears_locks(self):
        for name in ('bkb-firmware.lock', 'bkb-firmware.pid'):
            (self.root / 'run' / name).write_text('test')
        with mock.patch.object(boot, 'run_command', side_effect=[subprocess.TimeoutExpired('read', 110), 0]) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                boot.verify_chip(io.StringIO())
            self.assertEqual(run.call_args[0][0][-1], 'restore-gpio')
            self.assertEqual(run.call_args[0][1], 12)
        self.assertFalse((self.root / 'run/bkb-firmware.lock').exists())

    def test_runtime_names_hashes_and_boot_order_match_existing_paths(self):
        wrapper = (ROOT / 'overlay/opt/scripta/bin/bkb-firmware.sh').read_text()
        for digest in (boot.STOCK_MD5, boot.CUSTOM_MD5, boot.CUSTOM_V2_MD5, boot.CUSTOM_V2_DEV_MD5):
            self.assertIn(digest, wrapper)
        service = (ROOT / 'overlay/etc/systemd/system/blakestream-firmware-firstboot.service').read_text()
        self.assertIn('Before=cron.service', service)
        self.assertNotIn('Before=cron.service lighttpd.service', service)
        self.assertIn('Requires=blakestream-system-perms.service blakestream-firmware-recovery.service', service)
        self.assertIn('Wants=rc-local.service', service)
        self.assertIn('After=local-fs.target blakestream-system-perms.service blakestream-firmware-recovery.service rc-local.service', service)
        self.assertNotIn('ConditionPathExists=', service)
        self.assertIn('TimeoutStartSec=140', service)
        self.assertIn('firmware-firstboot.py --recover', service)

    def test_service_timeout_cleanup_never_flashes_or_retries(self):
        Path(boot.ACTIVE).write_text('{}')
        (self.root / 'run/bkb-firmware.lock').write_text('owned')
        with mock.patch.object(boot, 'run_command', return_value=0) as run:
            self.assertEqual(boot.recover(), 0)
            self.assertEqual(run.call_args[0][0][-1], 'restore-gpio')
            self.assertFalse(Path(boot.ACTIVE).exists())
            self.assertFalse(Path(boot.PENDING).exists())
            self.assertEqual(boot.recover(), 0)
            run.assert_called_once()
        self.assertFalse(json.loads(self.settings.read_text())['userAdjustableClocks'])
        self.assertFalse(json.loads(Path(boot.RESULT).read_text())['ok'])

    def test_unconfirmed_recovery_gets_service_cleanup_retry(self):
        self.bridge_running.return_value = False
        with mock.patch.object(boot, 'run_command', return_value=0):
            verifier = mock.Mock(side_effect=boot.RecoveryError('not in app mode'))
            self.assertEqual(boot.reconcile(verifier), 1)
            self.assertTrue(Path(boot.ACTIVE).exists())
            self.assertEqual(boot.recover(), 1)
            self.assertTrue(Path(boot.ACTIVE).exists())
            self.assertTrue(Path(boot.PENDING).exists())
            self.assertTrue(json.loads(Path(boot.RESULT).read_text())['recovery_required'])
            self.bridge_running.return_value = True
            self.assertEqual(boot.reconcile(mock.Mock(side_effect=AssertionError('no reread'))), 0)
            self.assertFalse(Path(boot.ACTIVE).exists())
            self.assertFalse(Path(boot.PENDING).exists())
        self.assertFalse(json.loads(self.settings.read_text())['userAdjustableClocks'])

    def test_controller_id_recorded_and_same_miner_skips_dfu(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 30000091782c055334f2852402904620\n')
        self.check(boot.CUSTOM_MD5, True)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertEqual(res['controller_id'], '30000091782c055334f2852402904620')
        self.assertEqual(res['reason'], 'firstboot')
        verifier = mock.Mock(side_effect=AssertionError('same miner must skip DFU'))
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_not_called()

    def test_hardware_swap_v1_to_v2_updates_markers_and_preserves_settings(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 11111111111111111111111111111111\n')
        self.check(boot.CUSTOM_MD5, True)
        # User customizes settings and single-algo board assignments on Miner A (V1)
        self.settings.write_text(json.dumps({
            'userAdjustableClocks': True, 'userAutoFan': True, 'userDev': True, 'userTz': 'America/Chicago'}))
        pools_path = self.root / 'etc/saved-pools.json'
        assign_path = self.root / 'etc/board-assignments.json'
        pools_path.write_text(json.dumps({'categories': [
            {'id': 'cat-blc', 'name': 'BLC', 'algo': 'blake256r8',
             'pools': [{'id': 'p0', 'name': 'BLC0', 'url': 'stratum+tcp://192.168.1.59:3331'}]}]}))
        assign_path.write_text(json.dumps({'0': {'primary': 'p0', 'failover': None}, '1': None, '2': None}))
        # Move SD card to Miner B (V2)
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        seen_boot_status = []
        def fake_verify(log):
            seen_boot_status.append(json.loads(Path(boot.BOOT_STATUS).read_text()))
            return boot.CUSTOM_V2_MD5
        self.assertEqual(boot.reconcile(fake_verify), 0)
        self.assertEqual(len(seen_boot_status), 1)
        self.assertTrue(seen_boot_status[0]['checking'])
        self.assertEqual(seen_boot_status[0]['reason'], 'hardware_swap')
        self.assertFalse(Path(boot.BOOT_STATUS).exists())
        saved = json.loads(self.settings.read_text())
        self.assertIs(saved['userAdjustableClocks'], True)
        self.assertIs(saved['userAutoFan'], True)
        self.assertIs(saved['userDev'], True)
        self.assertEqual(saved['userTz'], 'America/Chicago')
        self.assertTrue((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertEqual(json.loads((self.root / 'etc/bkb-firmware-identity.json').read_text())['identity'], 'CUSTOM V2')
        self.assertEqual(json.loads(assign_path.read_text())['0']['primary'], 'p0')
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertEqual(res['controller_id'], '22222222222222222222222222222222')
        self.assertEqual(res['reason'], 'hardware_swap')

    def test_hardware_swap_v2_to_stock_disables_clocks_and_clears_mixed_assignments(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        self.check(boot.CUSTOM_V2_MD5, True)
        self.settings.write_text(json.dumps({
            'userAdjustableClocks': True, 'userAutoFan': True, 'userDev': True}))
        pools_path = self.root / 'etc/saved-pools.json'
        assign_path = self.root / 'etc/board-assignments.json'
        pools_path.write_text(json.dumps({'categories': [
            {'id': 'c1', 'name': 'BLC', 'algo': 'blake256r8', 'pools': [{'id': 'p-blc', 'url': 'u1'}]},
            {'id': 'c2', 'name': 'DCR', 'algo': 'decred', 'pools': [{'id': 'p-dcr', 'url': 'u2'}]},
        ]}))
        assign_path.write_text(json.dumps({
            '0': {'primary': 'p-blc', 'failover': None},
            '1': {'primary': 'p-dcr', 'failover': None},
            '2': None,
        }))
        # Move SD card to Miner C (Stock)
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 33333333333333333333333333333333\n')
        self.assertEqual(boot.reconcile(lambda log: boot.STOCK_MD5), 0)
        saved = json.loads(self.settings.read_text())
        self.assertIs(saved['userAdjustableClocks'], False)
        self.assertIs(saved['userAutoFan'], True)
        self.assertIs(saved['userDev'], True)
        self.assertFalse((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertEqual(json.loads((self.root / 'etc/bkb-firmware-identity.json').read_text())['identity'], 'STOCK')
        self.assertEqual(json.loads(assign_path.read_text()), {
            '0': {'primary': None, 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        })
        self.assertEqual(len(json.loads(pools_path.read_text())['categories']), 2)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertTrue(res.get('mixed_cleared'))
        self.assertEqual(res['controller_id'], '33333333333333333333333333333333')

    def test_hardware_swap_v2_to_v1_preserves_single_algo_and_clears_mixed(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        self.check(boot.CUSTOM_V2_MD5, True)
        pools_path = self.root / 'etc/saved-pools.json'
        assign_path = self.root / 'etc/board-assignments.json'
        pools_path.write_text(json.dumps({'categories': [
            {'id': 'c1', 'name': 'BLC', 'algo': 'blake256r8', 'pools': [{'id': 'p-blc', 'url': 'u1'}]},
            {'id': 'c2', 'name': 'DCR', 'algo': 'decred', 'pools': [{'id': 'p-dcr', 'url': 'u2'}]},
        ]}))
        # Single-algo assignment stays intact on V2 -> V1 swap
        assign_path.write_text(json.dumps({'0': {'primary': 'p-blc', 'failover': None}, '1': {'primary': 'p-blc', 'failover': None}, '2': None}))
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 44444444444444444444444444444444\n')
        self.assertEqual(boot.reconcile(lambda log: boot.CUSTOM_MD5), 0)
        self.assertTrue((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertEqual(json.loads(assign_path.read_text())['0']['primary'], 'p-blc')
        # Mixed-algo assignment is cleared on V2 -> V1 swap
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 55555555555555555555555555555555\n')
        assign_path.write_text(json.dumps({'0': {'primary': 'p-blc', 'failover': None}, '1': {'primary': 'p-dcr', 'failover': None}, '2': None}))
        self.assertEqual(boot.reconcile(lambda log: boot.CUSTOM_MD5), 0)
        self.assertEqual(json.loads(assign_path.read_text()), {
            '0': {'primary': None, 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        })

    def test_interrupted_hardware_swap_recover_fails_closed_and_keeps_swap_pending(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        self.check(boot.CUSTOM_V2_MD5, True)
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 66666666666666666666666666666666\n')
        self.options.write_text(json.dumps([
            {'key': 'api-port', 'value': '4028'},
            {'key': 'baikal-experimental-clock-index', 'value': True},
            {'key': 'baikal-board-clock-index', 'value': '24:24:24'},
            {'key': 'baikal-clock-mode', 'value': 'individual'},
        ]))
        Path(boot.ACTIVE).write_text(json.dumps({
            'pid': 9999, 'job_id': 'firstboot-9999-1', 'reason': 'hardware_swap',
            'controller_id': '66666666666666666666666666666666'}))
        Path(boot.BOOT_STATUS).write_text(json.dumps({'checking': True, 'pid': 9999}))
        with mock.patch.object(boot, 'run_command', return_value=0):
            self.assertEqual(boot.recover(), 0)
        self.assertFalse(Path(boot.BOOT_STATUS).exists())
        self.assertFalse(Path(boot.ACTIVE).exists())
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertFalse(res['ok'])
        self.assertNotIn('controller_id', res, 'interrupted swap must never bind new controller_id unverified')
        self.assertFalse(json.loads(self.settings.read_text())['userAdjustableClocks'])
        opt_keys = [o['key'] for o in json.loads(self.options.read_text())]
        self.assertNotIn('baikal-experimental-clock-index', opt_keys)
        self.assertTrue(Path(boot.SWAP_PENDING).exists())
        self.assertNotIn('busy_retry=1', Path(boot.SWAP_PENDING).read_text())
        # Next boot on swapped miner MUST re-verify instead of skipping via controller_id shortcut
        verifier = mock.Mock(return_value=boot.STOCK_MD5)
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()
        self.assertFalse(Path(boot.SWAP_PENDING).exists())
        self.assertEqual(json.loads(Path(boot.RESULT).read_text())['controller_id'], '66666666666666666666666666666666')

    def test_busy_hardware_swap_keeps_swap_pending_and_does_not_bind_new_controller(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 11111111111111111111111111111111\n')
        self.check(boot.CUSTOM_V2_MD5, True)
        # Move SD card to Miner B while launcher or firmware start lock is busy
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        with open(boot.START_LOCK, 'a') as slock:
            fcntl.flock(slock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            verifier = mock.Mock(side_effect=AssertionError('busy swap must not run verifier'))
            self.assertEqual(boot.reconcile(verifier), 1)
            verifier.assert_not_called()
        self.assertTrue(Path(boot.SWAP_PENDING).exists())
        # Old controller_id must remain in result.json (never bind Miner B unverified)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertEqual(res['controller_id'], '11111111111111111111111111111111')
        # Once lock clears, next reconcile verifies Miner B (Stock) and clears SWAP_PENDING
        self.assertEqual(boot.reconcile(lambda log: boot.STOCK_MD5), 0)
        self.assertFalse(Path(boot.SWAP_PENDING).exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertEqual(json.loads(Path(boot.RESULT).read_text())['controller_id'], '22222222222222222222222222222222')

    def test_legacy_unbound_and_corrupt_results_trigger_verification(self):
        Path(boot.PENDING).unlink()
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 77777777777777777777777777777777\n')
        # Legacy unbound result (no controller_id) must trigger one-time verify before binding
        Path(boot.RESULT).write_text(json.dumps({'ok': True, 'identity': 'CUSTOM V2', 'adjustable_clocks': True}))
        (self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').write_text('bridge_firmware=CUSTOM V2\nchip_md5=' + boot.CUSTOM_V2_MD5 + '\n')
        verifier = mock.Mock(return_value=boot.STOCK_MD5)
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertEqual(json.loads(Path(boot.RESULT).read_text())['controller_id'], '77777777777777777777777777777777')
        # Corrupt result.json also forces verification instead of silently authorizing cached markers
        Path(boot.RESULT).write_text('{corrupt')
        verifier2 = mock.Mock(return_value=boot.CUSTOM_MD5)
        self.assertEqual(boot.reconcile(verifier2), 0)
        verifier2.assert_called_once()
        self.assertTrue((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())

    def test_cold_power_loss_swap_pending_overrides_controller_shortcut(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 11111111111111111111111111111111\n')
        self.check(boot.STOCK_MD5, False)
        # Simulate power loss mid-swap on Miner B after B's V2 markers were written, before result.json updated,
        # followed by cold boot back on Miner A (/run wiped, SWAP_PENDING persisted in STATE).
        (self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').write_text('bridge_firmware=CUSTOM V2\nchip_md5=' + boot.CUSTOM_V2_MD5 + '\n')
        (self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').write_text('bridge_firmware=CUSTOM V2\nchip_md5=' + boot.CUSTOM_V2_MD5 + '\n')
        Path(boot.SWAP_PENDING).write_text('hardware swap reconciliation in progress\n')
        Path(boot.SWAP_PENDING).chmod(0o600)
        # Still on Miner A (matches result.json controller_id), yet SWAP_PENDING must force re-verify!
        verifier = mock.Mock(return_value=boot.STOCK_MD5)
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()
        self.assertFalse((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertFalse(Path(boot.SWAP_PENDING).exists())

    def test_symlinked_scripta_conf_rejected_and_unapproved_keys_filtered(self):
        secret = self.root / 'root-secret.json'
        secret.write_text(json.dumps({'rootSecretToken': 'do-not-expose', 'userAutoFan': True}))
        self.settings.unlink()
        os.symlink(str(secret), str(self.settings))
        verifier = mock.Mock(side_effect=AssertionError('must not touch hardware when scripta.conf is symlink'))
        self.assertEqual(boot.reconcile(verifier), 1)
        verifier.assert_not_called()
        # Regular scripta.conf with extraneous keys strips unapproved keys on write
        self.settings.unlink()
        Path(boot.RESULT).unlink()
        Path(boot.PENDING).write_text('fresh')
        self.settings.write_text(json.dumps({
            'userAutoFan': True, 'userDev': True, 'secretLeak': 'strip-me', 'nested': {'bad': 1}}))
        self.assertEqual(boot.reconcile(lambda log: boot.STOCK_MD5), 0)
        saved = json.loads(self.settings.read_text())
        self.assertNotIn('secretLeak', saved)
        self.assertNotIn('nested', saved)
        self.assertIs(saved['userAutoFan'], True)
        self.assertIs(saved['userDev'], True)

    def test_mixed_assignment_cleanup_error_fails_reconciliation_and_keeps_swap_pending(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        self.check(boot.CUSTOM_V2_MD5, True)
        (self.root / 'etc/saved-pools.json').write_text(json.dumps({'categories': [
            {'id': 'c1', 'algo': 'blake256r8', 'pools': [{'id': 'p1', 'url': 'u1'}]},
            {'id': 'c2', 'algo': 'decred', 'pools': [{'id': 'p2', 'url': 'u2'}]},
        ]}))
        (self.root / 'etc/board-assignments.json').write_text('{corrupt')
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 33333333333333333333333333333333\n')
        # Corrupt board-assignments.json fails mixed-assignment cleanup under held POOL_LOCK
        self.assertEqual(boot.reconcile(lambda log: boot.STOCK_MD5), 1)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertFalse(res['ok'])
        self.assertTrue(res.get('mixed_cleanup_error'))
        self.assertTrue(Path(boot.SWAP_PENDING).exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())

        # held POOL_LOCK defers reconcile cleanly before APPLY_LOCK
        import fcntl
        lock_fp = open(boot.POOL_LOCK, 'a+')
        try:
            fcntl.flock(lock_fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            verifier = mock.Mock(side_effect=AssertionError('must defer while POOL_LOCK is held'))
            orig_acquire = boot._acquire_pool_lock
            with mock.patch.object(boot, '_acquire_pool_lock', side_effect=lambda timeout_sec=2.0: orig_acquire(timeout_sec=0.15)):
                self.assertEqual(boot.reconcile(verifier), 1)
            verifier.assert_not_called()
            self.assertIn('busy_retry=1', Path(boot.SWAP_PENDING).read_text())
        finally:
            fcntl.flock(lock_fp.fileno(), fcntl.LOCK_UN)
            lock_fp.close()

    def test_recovery_required_pending_and_runtime_guards(self):
        # Unresolved recovery_required + PENDING must NOT silently discard PENDING on next cold boot
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 88888888888888888888888888888888\n')
        Path(boot.RESULT).write_text(json.dumps({
            'ok': False, 'recovery_required': True, 'reason': 'firstboot',
            'controller_id': '88888888888888888888888888888888'}))
        Path(boot.PENDING).write_text('bridge recovery retry required\n')
        verifier = mock.Mock(return_value=boot.STOCK_MD5)
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()
        # Verify miner-start.sh and prepare-runtime-dir.sh enforce hardware-swap.pending
        miner_start = (ROOT / 'overlay/opt/scripta/startup/miner-start.sh').read_text()
        self.assertIn('FW_SWAP_PENDING=/var/lib/blakestream-firstboot/hardware-swap.pending', miner_start)
        self.assertIn('busy_retry=1', miner_start)
        self.assertIn('BS_EXPLICIT_RESTART', miner_start)
        prep = (ROOT / 'overlay/opt/scripta/bin/prepare-runtime-dir.sh').read_text()
        self.assertIn('hardware-swap.pending', prep)

    def test_both_controller_ids_unavailable_still_verifies_cached_capabilities(self):
        Path(boot.SUNXI_INFO).unlink()
        Path(boot.PENDING).unlink()
        Path(boot.RESULT).write_text(json.dumps({'ok': True, 'identity': 'CUSTOM V2', 'adjustable_clocks': True}))
        (self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').write_text('bridge_firmware=CUSTOM V2\nchip_md5=' + boot.CUSTOM_V2_MD5 + '\n')
        (self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').write_text('bridge_firmware=CUSTOM V2\nchip_md5=' + boot.CUSTOM_V2_MD5 + '\n')
        verifier = mock.Mock(return_value=boot.STOCK_MD5)
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()
        self.assertFalse((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())

    def test_fifo_scripta_conf_fails_immediately_without_blocking_and_resets_options(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 11111111111111111111111111111111\n')
        self.check(boot.CUSTOM_V2_MD5, True)
        # Swap to Miner B where www-data replaced scripta.conf with a FIFO while custom clocks remain in miner.options.json
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        self.options.write_text(json.dumps([
            {'key': 'api-port', 'value': '4028'},
            {'key': 'baikal-experimental-clock-index', 'value': True},
            {'key': 'baikal-board-clock-index', 'value': '24:24:24'},
            {'key': 'baikal-clock-mode', 'value': 'individual'},
        ]))
        self.settings.unlink()
        os.mkfifo(str(self.settings))
        verifier = mock.Mock(side_effect=AssertionError('must not reach verifier when scripta.conf is FIFO'))
        self.assertEqual(boot.reconcile(verifier), 1)
        verifier.assert_not_called()
        # Even though scripta.conf failed, markers/identity/options were reset fail-closed,
        # new controller_id was NOT bound, and SWAP_PENDING stayed on disk without busy_retry=1.
        self.assertFalse((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())
        opt_keys = [o['key'] for o in json.loads(self.options.read_text())]
        self.assertNotIn('baikal-experimental-clock-index', opt_keys)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertFalse(res['ok'])
        self.assertNotIn('controller_id', res)
        self.assertTrue(Path(boot.SWAP_PENDING).exists())
        self.assertNotIn('busy_retry=1', Path(boot.SWAP_PENDING).read_text())

    def test_busy_recovery_retry_preserves_pending_and_result(self):
        Path(boot.RESULT).write_text(json.dumps({
            'ok': False, 'recovery_required': True, 'reason': 'firstboot',
            'controller_id': '30000091782c055334f2852402904620'}))
        Path(boot.PENDING).write_text('bridge recovery retry required\n')
        with open(boot.LAUNCH_LOCK, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(boot.reconcile(mock.Mock(side_effect=AssertionError('busy'))), 1)
        self.assertTrue(Path(boot.PENDING).exists(), 'busy recovery retry must NOT discard PENDING')
        self.assertTrue(json.loads(Path(boot.RESULT).read_text())['recovery_required'])

    def test_invalid_board_assignments_structure_fails_cleanup(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        self.check(boot.CUSTOM_V2_MD5, True)
        (self.root / 'etc/board-assignments.json').write_text('["not-an-object"]')
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 33333333333333333333333333333333\n')
        self.assertEqual(boot.reconcile(lambda log: boot.STOCK_MD5), 1)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertFalse(res['ok'])
        self.assertTrue(res.get('mixed_cleanup_error'))
        self.assertTrue(Path(boot.SWAP_PENDING).exists())

    def test_recover_defers_when_locked_or_foreign_firmware_job_owns_files(self):
        Path(boot.ACTIVE).write_text(json.dumps({'pid': 9999, 'job_id': 'firstboot-9999-1', 'reason': 'firstboot'}))
        (self.root / 'run/bkb-firmware.lock').write_text('manual-flash')
        (self.root / 'run/bkb-firmware-meta.env').write_text('op=flash-custom\njob_id=flash-custom-123-abcd\n')
        (self.root / 'run/bkb-firmware-result.env').write_text('op=flash-custom\nok=1\n')
        with mock.patch.object(boot, 'run_command', side_effect=AssertionError('must not touch GPIO while foreign job active')):
            # Case A: START_LOCK held
            with open(boot.START_LOCK, 'a') as slock:
                fcntl.flock(slock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(boot.recover(), 1)
            # Case B: Foreign firmware job lock + meta.env
            self.assertEqual(boot.recover(), 1)
        self.assertTrue(Path(boot.ACTIVE).exists())
        self.assertEqual((self.root / 'run/bkb-firmware.lock').read_text(), 'manual-flash')
        self.assertTrue((self.root / 'run/bkb-firmware-result.env').exists())

    def test_busy_hardware_swap_sets_busy_retry_flag(self):
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 11111111111111111111111111111111\n')
        self.check(boot.CUSTOM_V2_MD5, True)
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        with open(boot.LAUNCH_LOCK, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(boot.reconcile(mock.Mock()), 1)
        self.assertIn('busy_retry=1', Path(boot.SWAP_PENDING).read_text())

    def test_missing_result_and_pending_still_verifies_unbound_custom_markers(self):
        Path(boot.PENDING).unlink()
        (self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').write_text('bridge_firmware=CUSTOM V2\nchip_md5=' + boot.CUSTOM_V2_MD5 + '\n')
        (self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').write_text('bridge_firmware=CUSTOM V2\nchip_md5=' + boot.CUSTOM_V2_MD5 + '\n')
        verifier = mock.Mock(return_value=boot.STOCK_MD5)
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()
        self.assertFalse((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())
        self.assertTrue(Path(boot.BOOT_DONE).exists())

    def test_recovery_retry_upgrades_to_hardware_swap_when_controller_changed(self):
        Path(boot.RESULT).write_text(json.dumps({
            'ok': False, 'recovery_required': True, 'reason': 'firstboot',
            'controller_id': '11111111111111111111111111111111'}))
        Path(boot.PENDING).write_text('bridge recovery retry required\n')
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 99999999999999999999999999999999\n')
        verifier = mock.Mock(side_effect=RuntimeError('transient read failure'))
        self.assertEqual(boot.reconcile(verifier), 1)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertEqual(res['reason'], 'hardware_swap')
        self.assertNotIn('controller_id', res, 'changed controller recovery failure must not bind new controller_id')
        self.assertTrue(Path(boot.SWAP_PENDING).exists())
        self.assertIn('completed_failed=1', Path(boot.SWAP_PENDING).read_text())
        self.assertTrue(Path(boot.BOOT_DONE).exists())

    def test_recover_malformed_active_preserves_swap_pending_and_foreign_pid_defers(self):
        # Case A: Foreign bkb-firmware.pid without lock still defers recovery
        Path(boot.ACTIVE).write_text(json.dumps({'pid': 9999, 'job_id': 'firstboot-9999-1', 'reason': 'firstboot'}))
        (self.root / 'run/bkb-firmware-meta.env').write_text('op=verify\njob_id=verify-200-beef\n')
        (self.root / 'run/bkb-firmware.pid').write_text('12345\n')
        with mock.patch.object(boot, 'run_command', side_effect=AssertionError('foreign pid must defer recovery')):
            self.assertEqual(boot.recover(), 1)
        (self.root / 'run/bkb-firmware.pid').unlink()
        (self.root / 'run/bkb-firmware-meta.env').unlink()
        # Case B: Malformed ACTIVE JSON fails conservative as swap_interrupted and keeps SWAP_PENDING
        Path(boot.ACTIVE).write_text('{corrupt')
        Path(boot.SWAP_PENDING).write_text('hardware swap reconciliation in progress\n')
        Path(boot.SWAP_PENDING).chmod(0o600)
        with mock.patch.object(boot, 'run_command', return_value=0):
            self.assertEqual(boot.recover(), 0)
        self.assertTrue(Path(boot.SWAP_PENDING).exists(), 'malformed ACTIVE must not discard SWAP_PENDING')
        self.assertIn('completed_failed=1', Path(boot.SWAP_PENDING).read_text())
        self.assertTrue(Path(boot.BOOT_DONE).exists())

    def test_recover_empty_active_dict_without_swap_marker_still_fails_as_swap_and_does_not_bind_id(self):
        Path(boot.ACTIVE).write_text('{}')
        with mock.patch.object(boot, 'run_command', return_value=0):
            self.assertEqual(boot.recover(), 0)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertEqual(res['reason'], 'hardware_swap')
        self.assertNotIn('controller_id', res, 'structurally incomplete ACTIVE must never bind controller_id')
        self.assertTrue(Path(boot.SWAP_PENDING).exists(), 'structurally incomplete ACTIVE must retain SWAP_PENDING')

    def test_reconcile_respects_shared_apply_lock_with_php(self):
        with open(boot.APPLY_LOCK, 'a') as alock:
            fcntl.flock(alock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(boot, '_acquire_apply_lock', side_effect=BlockingIOError('apply busy')):
                verifier = mock.Mock(side_effect=AssertionError('must not run while APPLY_LOCK held'))
                self.assertEqual(boot.reconcile(verifier), 1)
                verifier.assert_not_called()

    def test_recover_respects_shared_apply_lock_with_php(self):
        Path(boot.ACTIVE).write_text(json.dumps({'pid': 9999, 'job_id': 'firstboot-9999-1', 'reason': 'firstboot'}))
        with mock.patch.object(boot, '_acquire_apply_lock', side_effect=BlockingIOError('apply busy')):
            with mock.patch.object(boot, 'run_command', side_effect=AssertionError('must not recover while APPLY_LOCK held')):
                self.assertEqual(boot.recover(), 1)

    def test_recover_empty_active_when_gpio_restore_fails_persists_swap_pending_too(self):
        Path(boot.ACTIVE).write_text('{}')
        with mock.patch.object(boot, 'restore_bridge', return_value=False):
            self.assertEqual(boot.recover(), 1)
        self.assertTrue(Path(boot.PENDING).exists())
        self.assertTrue(Path(boot.SWAP_PENDING).exists(), 'failed restore on empty ACTIVE must still persist SWAP_PENDING')
        self.assertIn('completed_failed=1', Path(boot.SWAP_PENDING).read_text())

    def test_ensure_swap_pending_failure_still_clears_capabilities_and_publishes_emergency_hold(self):
        self.check(boot.CUSTOM_V2_MD5, True)
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 99999999888877776666555544443333\n')
        with mock.patch.object(boot, 'ensure_swap_pending', side_effect=OSError('ENOSPC')):
            with mock.patch.object(boot, 'clear_capability', side_effect=OSError('secondary EIO')):
                with self.assertRaises(OSError):
                    boot.reconcile(mock.Mock(side_effect=AssertionError('must not read after marker failure')))
        self.assertTrue(Path(boot.EMERGENCY_HOLD).exists(),
                        'emergency hold must be published BEFORE cleanup steps that may raise')
        self.assertFalse((self.root / 'etc/bkb-firmware-identity.json').exists())
        self.assertFalse(json.loads(self.settings.read_text())['userAdjustableClocks'])

    def test_failed_firstboot_never_clears_emergency_hold(self):
        Path(boot.EMERGENCY_HOLD).write_text('hold_failed=1\n')
        verifier = mock.Mock(side_effect=RuntimeError('dfu read failed'))
        self.assertEqual(boot.reconcile(verifier), 1)
        self.assertTrue(Path(boot.EMERGENCY_HOLD).exists(), 'failed verification must NEVER remove EMERGENCY_HOLD')
        self.assertEqual(boot.check_required(), 2)

    def test_truncated_zero_byte_result_json_forces_swap_after_reboot(self):
        Path(boot.PENDING).unlink()
        Path(boot.RESULT).write_text('')
        self.assertEqual(boot.check_required(), 2, '0-byte truncated result.json must force hardware_swap after reboot')
        verifier = mock.Mock(return_value=boot.STOCK_MD5)
        self.assertEqual(boot.reconcile(verifier), 0)
        verifier.assert_called_once()
        self.assertEqual(boot.check_required(), 0)

    def test_no_hardware_id_verified_this_boot_authorizes_launch_but_rechecks_after_reboot(self):
        (self.root / 'sunxi_info').unlink()
        verifier = mock.Mock(return_value=boot.CUSTOM_V2_MD5)
        self.assertEqual(boot.reconcile(verifier), 0)
        self.assertEqual(boot.check_required(), 0,
                         'successful verification on this boot must authorize launch even without hardware IDs')
        # Simulate reboot wiping volatile /run/bkb-boot-check.done
        Path(boot.BOOT_DONE).unlink()
        self.assertEqual(boot.check_required(), 2,
                         'reboot without hardware IDs must still require verification on the new boot')

    def test_legacy_no_result_marker_enospc_truncates_marker_to_zero_bytes_as_reboot_trigger(self):
        # Legacy upgrade state: no RESULT, no PENDING, YES custom marker on disk.
        # Simulate BOTH ensure_swap_pending() AND 0-byte RESULT creation failing (0 free inodes).
        Path(boot.PENDING).unlink()
        marker = self.root / 'firmware/BRIDGE_GLOBAL_V1_READY'
        marker.write_text('bridge_firmware=CUSTOM V1\nchip_md5=' + boot.CUSTOM_MD5 + '\n')
        real_open = os.open

        def fail_result_open(path, *args, **kwargs):
            if path == boot.RESULT:
                raise OSError('ENOSPC: no free inodes')
            return real_open(path, *args, **kwargs)

        with mock.patch.object(boot, 'ensure_swap_pending', side_effect=OSError('ENOSPC')):
            with mock.patch.object(boot.os, 'open', side_effect=fail_result_open):
                with self.assertRaises(OSError):
                    boot.reconcile(mock.Mock(side_effect=AssertionError('must not read')))
        # Marker must be truncated to 0 bytes (0 custom auth, 0 new blocks/inodes) rather than deleted
        self.assertFalse(Path(boot.RESULT).exists())
        self.assertTrue(marker.exists())
        self.assertEqual(marker.stat().st_size, 0)
        # Simulate reboot wiping volatile /run/bkb-firmware-emergency-hold
        Path(boot.EMERGENCY_HOLD).unlink()
        self.assertEqual(boot.check_required(), 2,
                         '0-byte marker must still trigger hardware_swap after reboot')

    def test_legacy_v11_only_enospc_truncates_v11_to_zero_bytes_as_reboot_trigger(self):
        # Legacy V11-only upgrade state: no RESULT, no PENDING, ONLY BRIDGE_GLOBAL_V11_READY on disk.
        Path(boot.PENDING).unlink()
        marker = self.root / 'firmware/BRIDGE_GLOBAL_V11_READY'
        marker.write_text('legacy-v11-ready\n')
        real_open = os.open

        def fail_result_open(path, *args, **kwargs):
            if path == boot.RESULT:
                raise OSError('ENOSPC: no free inodes')
            return real_open(path, *args, **kwargs)

        with mock.patch.object(boot, 'ensure_swap_pending', side_effect=OSError('ENOSPC')):
            with mock.patch.object(boot.os, 'open', side_effect=fail_result_open):
                with self.assertRaises(OSError):
                    boot.reconcile(mock.Mock(side_effect=AssertionError('must not read')))
        self.assertFalse(Path(boot.RESULT).exists())
        self.assertTrue(marker.exists(), 'sole legacy V11 marker must be preserved on zero-inode failure')
        self.assertEqual(marker.stat().st_size, 0, 'preserved legacy V11 marker must be truncated to 0 bytes')
        Path(boot.EMERGENCY_HOLD).unlink()
        self.assertEqual(boot.check_required(), 2,
                         '0-byte V11 marker must still trigger hardware_swap after reboot')

    def test_zero_byte_marker_overrides_cached_result_dangling_symlink_and_fsync_failure_retains_marker(self):
        # 1) A 0-byte emergency marker MUST override a cached ok=True matching RESULT on reboot.
        self.check(boot.CUSTOM_V2_MD5, True)
        self.assertEqual(boot.check_required(), 0)
        v1 = self.root / 'firmware/BRIDGE_GLOBAL_V1_READY'
        v1.write_text('')
        self.assertEqual(boot.check_required(), 2,
                         '0-byte emergency marker must take precedence over cached matching result.json')
        v1.unlink()
        self.assertEqual(boot.check_required(), 0)

        # 2) Unmasked dangling RESULT symlink test: remove ALL capability
        # and pending markers first, confirm check_required() == 0 baseline, then add
        # ONLY the dangling RESULT symlink and prove it triggers hardware_swap.
        for name in ('BRIDGE_GLOBAL_V1_READY', 'BRIDGE_MULTI_ALGO_V2_READY', 'BRIDGE_GLOBAL_V11_READY'):
            p = self.root / 'firmware' / name
            if p.exists() or p.is_symlink():
                p.unlink()
        for stp in (Path(boot.RESULT), Path(boot.PENDING), Path(boot.SWAP_PENDING)):
            if stp.exists() or stp.is_symlink():
                stp.unlink()
        self.assertEqual(boot.check_required(), 0, 'clean baseline without markers or result must not require check')
        os.symlink(str(self.root / 'state/missing-target'), boot.RESULT)
        self.assertEqual(boot.check_required(), 2,
                         'dangling result.json symlink alone must force hardware_swap reconciliation')
        Path(boot.RESULT).unlink()

        # 3) On ENOSPC + fsync failure on BOTH RESULT and sole V11 marker (including when
        # ensure_swap_pending created a visible SWAP_PENDING before failing dir-fsync),
        # V11 MUST NOT be deleted.
        marker = self.root / 'firmware/BRIDGE_GLOBAL_V11_READY'
        marker.write_text('legacy-v11-ready\n')
        real_open = os.open

        def fail_result_open(path, *args, **kwargs):
            if path == boot.RESULT:
                raise OSError('ENOSPC')
            return real_open(path, *args, **kwargs)

        def create_swap_then_fail_dirsync(*args, **kwargs):
            Path(boot.SWAP_PENDING).write_text('unsynced\n')
            Path(boot.SWAP_PENDING).chmod(0o600)
            raise OSError('dir fsync failed')

        with mock.patch.object(boot, 'ensure_swap_pending', side_effect=create_swap_then_fail_dirsync):
            with mock.patch.object(boot.os, 'open', side_effect=fail_result_open):
                with mock.patch.object(boot.os, 'fsync', side_effect=OSError('EIO')):
                    with self.assertRaises(OSError):
                        boot.reconcile(mock.Mock(side_effect=AssertionError('must not read')))
        self.assertTrue(Path(boot.SWAP_PENDING).exists())
        self.assertTrue(marker.exists(), 'unsynced swap marker + fsync failure must NEVER delete sole V11 marker')
        self.assertEqual(marker.stat().st_size, 0)
        Path(boot.SWAP_PENDING).unlink()
        Path(boot.EMERGENCY_HOLD).unlink()
        self.assertEqual(boot.check_required(), 2)

        # 4) Unresolved active primary pool ID clears to Idle on non-V2 reconciliation
        (self.root / 'etc/saved-pools.json').write_text(json.dumps({'categories': [
            {'name': 'BLC', 'algo': 'blake256r8', 'pools': [{'id': 'p_known'}]},
        ]}))
        (self.root / 'etc/board-assignments.json').write_text(json.dumps({
            '0': {'primary': 'p_missing_from_catalog', 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        }))
        self.assertEqual(boot.clear_mixed_assignments_if_needed(None), 'cleared')
        self.assertIsNone(json.loads((self.root / 'etc/board-assignments.json').read_text())['0']['primary'])

    def test_check_required_blocks_concurrent_launch_on_swap_or_emergency_hold(self):
        self.check(boot.CUSTOM_V2_MD5, True)
        self.assertEqual(boot.check_required(), 0)
        # Controller change is caught immediately even before SWAP_PENDING is created
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 11112222333344445555666677778888\n')
        self.assertEqual(boot.check_required(), 2)
        # Restoring matching controller passes again unless emergency hold is active
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 30000091782c055334f2852402904620\n')
        self.assertEqual(boot.check_required(), 0)
        Path(boot.EMERGENCY_HOLD).write_text('hold_failed=1\n')
        self.assertEqual(boot.check_required(), 2)
        Path(boot.EMERGENCY_HOLD).unlink()
        self.assertEqual(boot.check_required(), 0)

    def test_round29_recover_result_failure_settings_reset_encoder_symlink_and_sanitize(self):
        # 1) recover() failing write_json(RESULT) must retain PENDING/ACTIVE/SWAP_PENDING and return 1
        Path(boot.ACTIVE).write_text(json.dumps({'reason': 'hardware_swap', 'job_id': 'swap-r29', 'pid': 999999}))
        Path(boot.PENDING).write_text('retry\n')
        real_write_json = boot.write_json

        def fail_result_write(path, data, mode=0o664):
            if path == boot.RESULT:
                raise OSError('ENOSPC writing result.json')
            return real_write_json(path, data, mode)

        with mock.patch.object(boot, 'restore_bridge', return_value=True):
            with mock.patch.object(boot, 'write_json', side_effect=fail_result_write):
                self.assertEqual(boot.recover(), 1)
        self.assertTrue(Path(boot.PENDING).exists(), 'PENDING must survive failed RESULT write in recover()')
        self.assertTrue(Path(boot.ACTIVE).exists(), 'ACTIVE must survive failed RESULT write in recover()')
        self.assertTrue(Path(boot.SWAP_PENDING).exists(), 'SWAP_PENDING must survive failed RESULT write in recover()')
        self.assertEqual(json.loads(Path(boot.ACTIVE).read_text())['pid'], os.getpid(),
                         'recover() must refresh ACTIVE with live recovery PID')
        self.assertEqual(json.loads(Path(boot.BOOT_DONE).read_text())['status'], 'recovery_failed')
        Path(boot.ACTIVE).unlink()
        Path(boot.SWAP_PENDING).unlink()

        # 2) initial firstboot error must NOT bind controller_id if scripta.conf reset write fails
        if Path(boot.RESULT).exists():
            Path(boot.RESULT).unlink()
        Path(boot.PENDING).write_text('fresh\n')
        settings_path = boot.ETC + '/scripta.conf'

        def fail_settings_write(path, data, mode=0o664):
            if path == settings_path:
                raise OSError('EIO writing scripta.conf')
            return real_write_json(path, data, mode)

        with mock.patch.object(boot, 'write_json', side_effect=fail_settings_write):
            self.assertEqual(boot.reconcile(mock.Mock(side_effect=RuntimeError('bridge busy'))), 1)
        res = json.loads(Path(boot.RESULT).read_text())
        self.assertFalse(res['ok'])
        self.assertNotIn('controller_id', res, 'failed scripta.conf reset must NOT bind controller_id')

        # 3) symlinked ENCODER_READY must be rejected during reconciliation
        enc = self.root / 'firmware/ENCODER_READY'
        enc_target = self.root / 'firmware/encoder-target'
        enc_target.write_text('ready\n')
        enc.unlink()
        os.symlink(str(enc_target), str(enc))
        if Path(boot.RESULT).exists():
            Path(boot.RESULT).unlink()
        Path(boot.PENDING).write_text('fresh\n')
        self.assertEqual(boot.reconcile(lambda log: boot.CUSTOM_V2_MD5), 1)
        res_enc = json.loads(Path(boot.RESULT).read_text())
        self.assertFalse(res_enc['ok'])
        self.assertFalse(res_enc['adjustable_clocks'])
        self.assertIn('encoder', res_enc.get('error', '').lower())
        self.assertFalse((self.root / 'firmware/BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((self.root / 'firmware/BRIDGE_MULTI_ALGO_V2_READY').exists())

        # 4) prepare-runtime-dir.sh sanitize_firstboot_result replaces symlink atomically and rejects directory
        prep_src = (ROOT / 'overlay/opt/scripta/bin/prepare-runtime-dir.sh').read_text()
        fn_start = prep_src.index('sanitize_firstboot_result() {')
        fn_end = prep_src.index('\nmkdir -p "$runtime_dir"', fn_start)
        sanitize_fn = prep_src[fn_start:fn_end].replace('/usr/bin/python3', sys.executable)
        sdir = self.root / 'sanitize-test'
        sdir.mkdir()
        slink = sdir / 'result.json'
        os.symlink(str(sdir / 'missing-target'), str(slink))
        proc_link = subprocess.run(
            ['/bin/sh', '-eu'],
            input='chown() { return 0; }\n' + sanitize_fn + '\nsanitize_firstboot_result "$TARGET"\n',
            text=True, env=dict(os.environ, TARGET=str(slink)), capture_output=True, timeout=5)
        self.assertEqual(proc_link.returncode, 0, proc_link.stderr + proc_link.stdout)
        self.assertFalse(slink.is_symlink())
        self.assertTrue(slink.is_file())
        self.assertEqual(slink.stat().st_size, 0)
        slink.unlink()
        slink.mkdir()
        proc_dir = subprocess.run(
            ['/bin/sh', '-eu'],
            input='chown() { return 0; }\n' + sanitize_fn + '\nsanitize_firstboot_result "$TARGET"\n',
            text=True, env=dict(os.environ, TARGET=str(slink)), capture_output=True, timeout=5)
        self.assertNotEqual(proc_dir.returncode, 0, 'directory at result.json must fail closed')
        self.assertTrue(slink.is_dir(), 'directory at result.json must be preserved on failure')

    def test_round30_single_recover_commit_reset_failed_no_id_and_clock_rules_base_reset(self):
        # 1) recover() on interrupted initial firstboot with failed GPIO restore MUST
        # commit RESULT in ONE atomic write that already carries recovery_required=True.
        if Path(boot.RESULT).exists():
            Path(boot.RESULT).unlink()
        if Path(boot.SWAP_PENDING).exists():
            Path(boot.SWAP_PENDING).unlink()
        Path(boot.PENDING).write_text('fresh\n')
        Path(boot.ACTIVE).write_text(json.dumps({
            'reason': 'firstboot', 'job_id': 'fb-r30-1', 'pid': 999999,
            'controller_id': '30000091782c055334f2852402904620'}))
        result_commits = []
        real_write_json = boot.write_json

        def spy_write(path, data, mode=0o664):
            if path == boot.RESULT:
                result_commits.append(dict(data))
            return real_write_json(path, data, mode)

        with mock.patch.object(boot, 'restore_bridge', return_value=False):
            with mock.patch.object(boot, 'write_json', side_effect=spy_write):
                self.assertEqual(boot.recover(), 1)
        self.assertEqual(len(result_commits), 1, 'recover() must commit result.json in one atomic write')
        self.assertIs(result_commits[0].get('recovery_required'), True,
                      'the single recovery commit must already include recovery_required=True')
        Path(boot.ACTIVE).unlink()

        # 2) failed settings reset when BOTH controller IDs are unavailable must persist
        # reset_failed=True and keep check_required() == 2 (never skipping reconciliation).
        if Path(boot.RESULT).exists():
            Path(boot.RESULT).unlink()
        if Path(boot.SWAP_PENDING).exists():
            Path(boot.SWAP_PENDING).unlink()
        Path(boot.PENDING).write_text('fresh\n')
        if Path(boot.SUNXI_INFO).exists():
            Path(boot.SUNXI_INFO).unlink()
        settings_path = boot.ETC + '/scripta.conf'

        def fail_settings_write(path, data, mode=0o664):
            if path == settings_path:
                raise OSError('EIO writing scripta.conf')
            return real_write_json(path, data, mode)

        with mock.patch.object(boot, 'write_json', side_effect=fail_settings_write):
            self.assertEqual(boot.reconcile(mock.Mock(side_effect=RuntimeError('bridge busy'))), 1)
        res_no_id = json.loads(Path(boot.RESULT).read_text())
        self.assertIs(res_no_id.get('reset_failed'), True)
        self.assertEqual(boot.check_required(), 2,
                         'failed settings reset without hardware IDs must keep reconciliation required')

        # 3) V2-to-V2 hardware swap resets clock-rules.json base_indices/base_experimental
        # to stock defaults while preserving intentional category and pool rules.
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 11111111111111111111111111111111\n')
        Path(boot.RESULT).unlink()
        Path(boot.PENDING).write_text('fresh\n')
        self.assertEqual(boot.reconcile(lambda log: boot.CUSTOM_V2_MD5), 0)
        rules_file = self.root / 'etc/clock-rules.json'
        rules_file.write_text(json.dumps({
            'version': 1,
            'categories': {'cat-blc': 26},
            'pools': {'pool-sia': 28},
            'base_indices': [24, 25, 26],
            'base_experimental': True,
        }))
        (self.root / 'sunxi_info').write_text('sunxi_chipid : 22222222222222222222222222222222\n')
        self.assertEqual(boot.reconcile(lambda log: boot.CUSTOM_V2_MD5), 0)
        after_rules = json.loads(rules_file.read_text())
        self.assertEqual(after_rules['base_indices'], [30, 30, 30])
        self.assertIs(after_rules['base_experimental'], False)
        self.assertEqual(after_rules['categories'], {'cat-blc': 26})
        self.assertEqual(after_rules['pools'], {'pool-sia': 28})

        # 4) persisted recovery_required=True MUST require reconciliation even when
        # firmware-firstboot.pending is ABSENT (interrupted after PENDING removal).
        if Path(boot.PENDING).exists():
            Path(boot.PENDING).unlink()
        if Path(boot.SWAP_PENDING).exists():
            Path(boot.SWAP_PENDING).unlink()
        Path(boot.RESULT).write_text(json.dumps({
            'ok': False,
            'reason': 'firstboot',
            'recovery_required': True,
            'controller_id': '22222222222222222222222222222222',
        }))
        reason, preserve_pending, _, _ = boot.determine_reconcile_reason()
        self.assertEqual(reason, 'firstboot',
                         'recovery_required=True must force reconciliation even without PENDING')
        self.assertTrue(preserve_pending)
        self.assertEqual(boot.check_required(), 2,
                         'check_required() must block mining on recovery_required=True without PENDING')

        # 5) history recorders must NOT run stale cleanup at module import time and
        # must re-read SCRIPTA_CONF dynamically inside drop_stale_copy/_drop_stale_events.
        for rec_name, fn_name in (
            ('hashrate-history-recorder.py', 'drop_stale_copy'),
            ('failover-history-recorder.py', '_drop_stale_events'),
            ('pool-history-recorder.py', 'drop_stale_copy'),
        ):
            rec_src = (ROOT / 'overlay/opt/scripta/bin' / rec_name).read_text()
            self.assertIn('def ' + fn_name, rec_src)
            fn_start = rec_src.index('def ' + fn_name)
            fn_end = rec_src.index('\ndef ', fn_start + 1)
            fn_body = rec_src[fn_start:fn_end]
            self.assertIn('SCRIPTA_CONF', fn_body,
                          f'{rec_name}:{fn_name} must re-read SCRIPTA_CONF dynamically')
            top_prefix = rec_src[:rec_src.index('def main(')]
            self.assertNotIn('\n' + fn_name + '()\n', top_prefix,
                             f'{rec_name} must not call {fn_name}() at module import time')


if __name__ == '__main__':
    unittest.main()
