#!/usr/bin/env python3
"""Exercise the flash-job completion contract without USB, GPIO, or a miner."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / 'overlay/opt/scripta/bin/bkb-firmware.sh'
SOURCE = WRAPPER.read_text()
JOB = SOURCE[SOURCE.index('fw_run_flash_job() {'):SOURCE.index('\ncase "${1:-}" in')]
CLEAR_CAPABILITY = SOURCE[SOURCE.index('fw_clear_bridge_capability() {'):
                          SOURCE.index('\nfw_restart_miner() {')]


class FlashJobTests(unittest.TestCase):
    def run_job(self, op='revert', verified=True, normal=True, flash_rc=0,
                restart_rc=0, capability_rc=0, initial_recovery=False,
                check_index_reset=False, identity_sync_rc=0,
                saved_pools=None, board_assignments=None,
                rollback_md5=None, check_mixed_restart=False,
                pre_v2_marker=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\n'
                            'for arg in "$@"; do\n'
                            '  if [ "$arg" = "exit-dfu" ]; then echo "exit-dfu" >> "$FIXTURE/dfu-calls"; exit 0; fi\n'
                            'done\n'
                            'test "$VERIFIED" = 0 || echo "FLASH VERIFIED (awaiting host reconciliation): md5 $OP"\n'
                            'test -z "$ROLLBACK_MD5" || echo "ROLLED BACK + VERIFIED: chip restored to md5=$ROLLBACK_MD5"\n'
                            'echo "  Normal mode: $NORMAL"\n'
                            'exit "$FLASH_RC"\n')
            fake.chmod(0o700)
            (root / 'ENCODER_READY').write_text('ready\n')
            (root / 'state').mkdir()
            (root / 'run').mkdir()
            if pre_v2_marker:
                (root / 'ready').write_text('bridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\n')
                (root / 'multi-ready').write_text('bridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\n')
                (root / 'state/result.json').write_text(json.dumps({
                    'ok': True, 'identity': 'CUSTOM V2', 'chip_md5': 'f3970aba479665c8677b75135eb2698b',
                    'adjustable_clocks': True, 'reason': 'firstboot',
                }))
            else:
                (root / 'ready').write_text('bridge_firmware=CUSTOM V1\nchip_md5=18babe0c4c67d9146e230f9dc423f2f2\n')
                (root / 'state/result.json').write_text(json.dumps({
                    'ok': True, 'identity': 'CUSTOM V1', 'chip_md5': '18babe0c4c67d9146e230f9dc423f2f2',
                    'adjustable_clocks': True, 'reason': 'firstboot',
                }))
            (root / 'run/bkb-boot-check.done').write_text(json.dumps({'done': True, 'ok': True}))
            if flash_rc not in (2, 3, 8):
                (root / 'old-ready').write_text('legacy-v11\n')
            (root / 'etc').mkdir()
            (root / 'etc/identity.json').write_text(json.dumps({
                'identity': 'CUSTOM V1', 'chip_md5': '18babe0c4c67d9146e230f9dc423f2f2'}))
            (root / 'etc/settings.json').write_text('{"userAdjustableClocks":true}')
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks":true}')
            if saved_pools is not None:
                (root / 'etc/saved-pools.json').write_text(json.dumps(saved_pools))
            if board_assignments is not None:
                (root / 'etc/board-assignments.json').write_text(json.dumps(board_assignments))
            (root / 'check-runtime.py').write_text('''import importlib.util,json,os
spec=importlib.util.spec_from_file_location('runtime',os.environ['RUNTIME_BUILDER'])
runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
options={'baikal-experimental-clock-index':True,'baikal-board-clock-index':'9:12:16'}
runtime.apply_experimental_clock_index(options,'individual',
    (os.environ['FIXTURE']+'/etc/identity.json',),os.environ['FIXTURE']+'/etc/settings.json')
assert 'baikal-board-clock-index' not in options, 'stale custom identity authorized old Index settings'
assert 'baikal-experimental-clock-index' not in options
''')
            (root / 'check-mixed.py').write_text('''import importlib.util,json,os,sys
spec=importlib.util.spec_from_file_location('runtime',os.environ['RUNTIME_BUILDER'])
runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
saved=json.loads(open(os.environ['FIXTURE']+'/etc/saved-pools.json').read())
assigns=json.loads(open(os.environ['FIXTURE']+'/etc/board-assignments.json').read())
pools=runtime.index_pools_by_id(saved)
allow=runtime.firmware_supports_mixed_algorithms(
    paths=(os.environ['FIXTURE']+'/etc/identity.json',),
    marker_path=os.environ['FIXTURE']+'/multi-ready')
sys.exit(0 if runtime.check_primary_algorithms(assigns, pools, allow_mixed=allow) else 1)
''')
            if initial_recovery:
                (root / 'recovery').touch()
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
mkdir -p "$RUNDIR"
PIDFILE=pid
PROG=progress
LOCK="$RUNDIR/lock"
PHASE=phases
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/recovery"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
mkdir -p "$RECOVERY_DIR"
BRIDGE_GLOBAL_READY=ready
BRIDGE_GLOBAL_OLD_READY=old-ready
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
IDENTITY="$FIXTURE/etc/identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
ETC="$FIXTURE/etc"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "${EMERGENCY_HOLD:-$FIXTURE/run/emergency-hold}"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_write_identity() { printf '%s:%s' "$1" "$2" > identity; }
fw_mark_bridge_global_ready() {
    test ! -f identity || exit 99
    touch capability-called
    if [ "${1:-}" = "flash-custom-v2" ]; then
        printf 'bridge_firmware=CUSTOM V2\nchip_md5=%s\n' "${2:-}" > "$BRIDGE_MULTI_ALGO_READY"
    fi
    return "$CAPABILITY_RC"
}
fw_fsync_file() { return 0; }
fw_fsync_dir() { test "$1" != "$FIXTURE/etc" || return "$IDENTITY_SYNC_RC"; }
fw_mark_recovery_required() { touch "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f -- "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() {
    if [ "$CHECK_INDEX_RESET" = 1 ]; then
        "$TEST_PYTHON" "$FIXTURE/check-runtime.py" || return 1
    fi
    if [ "$CHECK_MIXED_RESTART" = 1 ]; then
        "$TEST_PYTHON" "$FIXTURE/check-mixed.py" || return 1
    fi
    touch restart-called
    return "$RESTART_RC"
}
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held finished; }
''' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job "$OP" unused unused "$OP"\n'
            env = dict(os.environ, FIXTURE=temp, OP=op, VERIFIED=str(int(verified)),
                       NORMAL=str(normal), FLASH_RC=str(flash_rc),
                       RESTART_RC=str(restart_rc), CAPABILITY_RC=str(capability_rc),
                       CHECK_INDEX_RESET=str(int(check_index_reset)),
                       CHECK_MIXED_RESTART=str(int(check_mixed_restart)),
                       ROLLBACK_MD5=rollback_md5 or '',
                       TEST_PYTHON=sys.executable,
                       RUNTIME_BUILDER=str(ROOT / 'overlay/opt/scripta/bin/build-miner-runtime.py'),
                       IDENTITY_SYNC_RC=str(identity_sync_rc))
            proc = subprocess.run(['/bin/sh'], input=shell, text=True, env=env,
                                  capture_output=True, timeout=5)
            self.assertTrue((root / 'result').exists(), proc.stderr + proc.stdout)
            result = (root / 'result').read_text().splitlines()
            self.assertTrue((root / 'finished').exists())
            self.assertFalse((root / 'ready').exists())
            self.assertFalse((root / 'old-ready').exists())
            if board_assignments is not None:
                after_assign = json.loads((root / 'etc/board-assignments.json').read_text())
                prog_text = (root / 'progress').read_text() if (root / 'progress').exists() else ''
                return (proc.returncode, result, (root / 'restart-called').exists(),
                        (root / 'phases').read_text(), (root / 'recovery').exists(),
                        (root / 'recovery-held').exists(), after_assign, prog_text)
            return (proc.returncode, result, (root / 'restart-called').exists(),
                    (root / 'phases').read_text(), (root / 'recovery').exists(),
                    (root / 'recovery-held').exists())

    def test_stock_and_custom_success(self):
        for op in ('revert', 'flash-custom', 'flash-custom-v2'):
            code, result, restarted, phases, recovery, held = self.run_job(op)
            self.assertEqual((code, result[:3], restarted), (0, [op, '1', '0'], True))
            expected_extra = 'clocks_disabled=1' if op == 'revert' else 'clocks_enabled=1'
            self.assertEqual(result[4] if len(result) > 4 else '', expected_extra,
                             f'{op} must emit {expected_extra}')
            self.assertIn('restart', phases)
            self.assertFalse(recovery)
            self.assertFalse(held)

    def test_stale_custom_identity_cannot_restore_indices_on_first_restart(self):
        for op in ('revert', 'flash-custom', 'flash-custom-v2'):
            with self.subTest(operation=op):
                code, result, restarted, _, recovery, _ = self.run_job(op, check_index_reset=True)
                self.assertEqual((code, result[:3], restarted), (0, [op, '1', '0'], True))
                self.assertFalse(recovery)

    def test_identity_invalidation_must_be_durable_before_flash(self):
        code, result, restarted, _, recovery, _ = self.run_job(identity_sync_rc=1)
        self.assertEqual((code, result[:3], restarted), (1, ['revert', '0', '1'], False))
        self.assertIn('capability state could not be cleared', result[3])
        self.assertFalse(recovery)

    def test_slow_usb_snapshot_does_not_skip_restart(self):
        code, result, restarted, _, _, _ = self.run_job(normal=False)
        self.assertEqual((code, result[1], restarted), (0, '1', True))

    def test_restart_failure(self):
        code, result, _, _, _, _ = self.run_job(restart_rc=7)
        self.assertEqual((code, result[1:3]), (7, ['0', '7']))
        self.assertIn('restart failed', result[3])

    def test_missing_verification_marker(self):
        code, result, restarted, _, recovery, held = self.run_job(verified=False)
        self.assertEqual((code, result[1:3]), (1, ['0', '1']))
        self.assertFalse(restarted)
        self.assertTrue(recovery)
        self.assertTrue(held)

    def test_flash_failure(self):
        code, result, restarted, _, recovery, held = self.run_job(flash_rc=9)
        self.assertEqual((code, result[1:3]), (9, ['0', '9']))
        self.assertFalse(restarted)
        self.assertTrue(recovery)
        self.assertTrue(held)
        self.assertIn('recovery required', result[3])

    def test_safe_prewrite_failure_restarts_only_without_existing_hold(self):
        code, _, restarted, _, recovery, held = self.run_job(flash_rc=3)
        self.assertEqual(code, 3)
        self.assertTrue(restarted)
        self.assertFalse(recovery)
        self.assertFalse(held)
        code, _, restarted, _, recovery, held = self.run_job(flash_rc=3, initial_recovery=True)
        self.assertEqual(code, 3)
        self.assertFalse(restarted)
        self.assertTrue(recovery)
        self.assertTrue(held)

    def test_successful_explicit_recovery_clears_hold(self):
        code, result, restarted, _, recovery, held = self.run_job(initial_recovery=True)
        self.assertEqual((code, result[1:3], restarted), (0, ['1', '0'], True))
        self.assertFalse(recovery)
        self.assertFalse(held)

    def test_capability_failure(self):
        code, result, restarted, _, recovery, held = self.run_job('flash-custom', capability_rc=1)
        self.assertEqual((code, result[1:3]), (1, ['0', '1']))
        self.assertFalse(restarted, 'capability activation failure must keep miner stopped')
        self.assertIn('capability activation failed', result[3])
        self.assertFalse(recovery)
        self.assertFalse(held)

    def test_recovery_marker_is_fsynced_before_publish_and_after_clear(self):
        mark = SOURCE[SOURCE.index('fw_mark_recovery_required() {'):
                      SOURCE.index('\nfw_clear_recovery_required() {')]
        self.assertLess(mark.index('fw_fsync_file "$recovery_tmp"'),
                        mark.index('mv -f -- "$recovery_tmp" "$RECOVERY_REQUIRED"'))
        self.assertLess(mark.index('mv -f -- "$recovery_tmp" "$RECOVERY_REQUIRED"'),
                        mark.index('fw_fsync_dir "$RECOVERY_DIR"'))
        clear = SOURCE[SOURCE.index('fw_clear_recovery_required() {'):
                       SOURCE.index('\nfw_clear_bridge_capability() {')]
        self.assertLess(clear.index('os.unlink(rec_path)'),
                        clear.index('os.fsync(dfd)'))
        capability = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):
                            SOURCE.index('\nfw_fsync_file() {')]
        self.assertLess(capability.index('fw_fsync_file "$cap_tmp"'),
                        capability.index('mv "$cap_tmp" "$BRIDGE_GLOBAL_READY"'))
        self.assertLess(capability.index('mv "$cap_tmp" "$BRIDGE_GLOBAL_READY"'),
                        capability.index('fw_fsync_dir "$FW"'))
        clear_capability = SOURCE[SOURCE.index('fw_clear_bridge_capability() {'):
                                  SOURCE.index('\nfw_restart_miner() {')]
        self.assertLess(clear_capability.index('rm -f -- "$BRIDGE_GLOBAL_READY"'),
                        clear_capability.index('fw_fsync_dir "$FW"'))
        self.assertLess(SOURCE.index('fw_clear_bridge_capability'),
                        SOURCE.index('BKB_DEFER_MINER_RESTART=1 BKB_DEFER_RECOVERY_CLEAR=1 BKB_RECOVERY_REQUIRED'))
        flasher = (ROOT / 'overlay/opt/scripta/firmware/dfu_flash.py').read_text()
        self.assertIn('os.fsync(fd)', flasher)
        self.assertLess(flasher.index("mark_recovery_required('target-write-started')"),
                        flasher.index('if not dfu_download(img):'))
        self.assertLess(flasher.index('os.fsync(fd)', flasher.index('def dfu_upload_verified')),
                        flasher.index('os.rename(first, out)', flasher.index('def dfu_upload_verified')))
        self.assertLess(flasher.index('os.rename(first, out)', flasher.index('def dfu_upload_verified')),
                        flasher.index('_fsync_dir(parent)', flasher.index('def dfu_upload_verified')))
        durable_dir = flasher[flasher.index('def ensure_durable_root_dir(path):'):
                              flasher.index('\ndef recovery_required_present()')]
        self.assertLess(durable_dir.index('os.mkdir(path, 0o700)'),
                        durable_dir.index('_fsync_dir(path)'))
        self.assertLess(durable_dir.index('_fsync_dir(path)'),
                        durable_dir.index('_fsync_dir(parent)'))
        upload = flasher[flasher.index('def dfu_upload_verified('):
                         flasher.index('\ndef readback_md5')]
        self.assertLess(upload.index('ensure_durable_root_dir(parent)'),
                        upload.index('dfu_upload(first, abort_path)'))

    def test_explicit_recovery_environment_records_preexisting_state(self):
        flasher = (ROOT / 'overlay/opt/scripta/firmware/dfu_flash.py').read_text()
        start = flasher.index('recovery_env = os.environ.get(RECOVERY_REQUIRED_ENV)')
        end = flasher.index('\n    # In an ordinary operation', start)
        selection = flasher[start:end]
        self.assertIn("if recovery_env in ('0', '1'):", selection)
        self.assertIn("recovery_mode = (recovery_env == '1')", selection)
        self.assertIn('else:\n        recovery_mode = recovery_required_present()', selection)

    def test_clear_recovery_failure_exits_9_before_flash_ok(self):
        flasher = (ROOT / 'overlay/opt/scripta/firmware/dfu_flash.py').read_text()
        body = flasher[flasher.index('def do_flash('):flasher.index('\nUSAGE =')]
        try_part, finally_part = body.split('\n    finally:\n', 1)
        self.assertIn('clear_recovery_required()', try_part)
        self.assertNotIn('clear_recovery_required()', finally_part)
        self.assertLess(try_part.index('clear_recovery_required()'),
                        try_part.index('FLASH OK + VERIFIED:'))
        self.assertIn('rc = 9', try_part[try_part.index('clear_recovery_required()'):])

    def test_legacy_synchronous_verbs_are_denied(self):
        for args in (('verify',), ('revert', '--confirm'), ('flash-custom', '--confirm')):
            result = subprocess.run(['/bin/sh', str(WRAPPER)] + list(args),
                                    text=True, capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0, args)
            self.assertIn('usage: start-job', result.stdout, args)
        dispatch = SOURCE[SOURCE.index('\ncase "${1:-}" in'):]
        self.assertNotIn('\n  revert)', dispatch)
        self.assertNotIn('\n  flash-custom)', dispatch)
        self.assertNotIn('\n  verify)', dispatch)

    def test_atomic_pid_and_no_sealed_dir_bounce(self):
        self.assertIn('fw_write_pid() {', SOURCE)
        self.assertNotIn('echo "$$" > "$PIDFILE"', SOURCE)
        self.assertNotIn('echo "$pid" > "$PIDFILE"', SOURCE)
        prepare = (ROOT / 'overlay/opt/scripta/bin/prepare-runtime-dir.sh').read_text()
        self.assertIn('if [ "$current_owner" != "$owner" ] || [ "$current_mode" != "$expected_mode" ]; then', prepare)

    def test_mixed_board_assignments_auto_cleared_on_stock_and_v1_only(self):
        pools = {'categories': [
            {'name': 'BLC', 'algo': 'blake256r8', 'pools': [{'id': 'p0', 'algo': 'blakecoin'}]},
            {'name': 'SIA', 'algo': 'sia', 'pools': [{'id': 'p1', 'algo': 'sia'}]},
            {'name': 'BLC2', 'pools': [{'id': 'p2', 'algo': 'blakecoin'}]},
        ]}
        mixed = {
            '0': {'primary': 'p0', 'failover': None},
            '1': {'primary': 'p1', 'failover': None},
            '2': {'primary': 'p0', 'failover': None},
        }
        all_idle = {
            '0': {'primary': None, 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        }
        # Stock and Custom V1 clear mixed board assignments to Idle after verified flash.
        for op in ('revert', 'flash-custom'):
            code, result, restarted, _, _, _, after, prog = self.run_job(
                op, saved_pools=pools, board_assignments=mixed)
            self.assertEqual((code, result[:3], restarted), (0, [op, '1', '0'], True))
            self.assertEqual(after, all_idle, op)
            self.assertIn('cleared board pool assignments to Idle', prog, op)
        # V2 preserves mixed assignments.
        for op in ('flash-custom-v2',):
            code, result, restarted, _, _, _, after, prog = self.run_job(
                op, saved_pools=pools, board_assignments=mixed)
            self.assertEqual((code, result[:3], restarted), (0, [op, '1', '0'], True))
            self.assertEqual(after, mixed, op)
            self.assertNotIn('cleared board pool assignments to Idle', prog, op)
        # Same algorithm across boards (including alias blakecoin == blake256r8) stays intact.
        same_algo = {
            '0': {'primary': 'p0', 'failover': None},
            '1': {'primary': 'p2', 'failover': None},
            '2': {'primary': None, 'failover': None},
        }
        code, result, restarted, _, _, _, after, prog = self.run_job(
            'revert', saved_pools=pools, board_assignments=same_algo)
        self.assertEqual((code, result[:3], restarted), (0, ['revert', '1', '0'], True))
        self.assertEqual(after, same_algo)
        self.assertNotIn('cleared board pool assignments to Idle', prog)
        # Failed/rolled-back flash never clears mixed assignments, restores V2 capability,
        # and passes real build-miner-runtime.py mixed-algorithm validation on restart.
        code, result, restarted, _, _, _, after, prog = self.run_job(
            'revert', verified=False, flash_rc=5, saved_pools=pools, board_assignments=mixed,
            rollback_md5='f3970aba479665c8677b75135eb2698b', check_mixed_restart=True)
        self.assertEqual(code, 5)
        self.assertTrue(restarted)
        self.assertIn('previous verified firmware retained', result[3])
        self.assertEqual(after, mixed)
        self.assertNotIn('cleared board pool assignments to Idle', prog)
        # Pre-write failure (rc=2) with pre-existing V2 marker also restores V2 capability.
        code, result, restarted, _, _, _, after, _ = self.run_job(
            'revert', verified=False, flash_rc=2, saved_pools=pools, board_assignments=mixed,
            pre_v2_marker=True, check_mixed_restart=True)
        self.assertEqual(code, 2)
        self.assertTrue(restarted)
        self.assertIn('previous verified firmware retained', result[3])
        self.assertEqual(after, mixed)
        # If restart fails after rollback, the result surfaces the restart failure instead of swallowing it.
        code, result, restarted, _, _, _, _, prog = self.run_job(
            'revert', verified=False, flash_rc=5, restart_rc=1, saved_pools=pools, board_assignments=mixed,
            rollback_md5='f3970aba479665c8677b75135eb2698b', check_mixed_restart=True)
        self.assertEqual(code, 5)
        self.assertIn('miner restart failed', result[3])
        self.assertIn('miner restart failed', prog)
        # Unsupported explicit legacy pool algo under a valid category is cleared on Stock/V1 (parity with build-miner-runtime.py).
        invalid_pools = {'categories': [
            {'name': 'SIA', 'algo': 'sia', 'pools': [{'id': 'p_bad', 'algo': 'x11'}]},
        ]}
        invalid_assign = {
            '0': {'primary': 'p_bad', 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        }
        code, result, restarted, _, _, _, after, prog = self.run_job(
            'revert', saved_pools=invalid_pools, board_assignments=invalid_assign)
        self.assertEqual((code, result[:3], restarted), (0, ['revert', '1', '0'], True))
        self.assertEqual(after, all_idle)

    def test_fresh_pool_lock_mode_under_firmware_umask(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assignments = root / 'board-assignments.json'
            assignments.write_text('{}')
            if os.geteuid() == 0:
                # The helper drops to www-data before opening its files.
                import pwd
                uid = pwd.getpwnam('www-data').pw_uid
                os.chown(assignments, uid, -1)
                os.chown(root, uid, -1)
            lock = root / 'pool-settings.lock'
            script = '''set -u
umask 027
ETC="$1"
POOL_SETTINGS_LOCK="$ETC/pool-settings.lock"
HELPER_PY="$2"
fwprog_note() { echo "$*"; }
''' + CLEAR_CAPABILITY + '\nfw_clear_mixed_board_assignments\n'
            self.assertFalse(lock.exists())
            result = subprocess.run(['/bin/sh', '-c', script, 'firmware', temp, sys.executable],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(lock.stat().st_mode & 0o777, 0o660)

    def test_firmware_helper_cwd_isolation_privdrop_and_lock(self):
        import fcntl, time
        # Static security checks on bkb-firmware.sh.
        self.assertIn('\ncd / || exit 1\n', SOURCE)
        self.assertIn('os.setgroups([])', SOURCE)
        self.assertNotIn('except KeyError:\n        pass', SOURCE)
        clear_fn = SOURCE[SOURCE.index('fw_clear_mixed_board_assignments() {'):SOURCE.index('\nfw_restart_miner() {')]
        self.assertIn('-E -s -c', clear_fn)
        self.assertLess(clear_fn.index('os.setgroups([])'), clear_fn.index('import errno, fcntl, json, stat, tempfile, time'))
        self.assertIn('fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)', clear_fn)
        # Runtime check: hostile json.py in CWD is never imported and shared pool lock serializes concurrent save.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'json.py').write_text('raise RuntimeError("HOSTILE CWD IMPORT")\n')
            etc = root / 'etc'
            etc.mkdir()
            (etc / 'saved-pools.json').write_text(json.dumps({'categories': [
                {'name': 'BLC', 'algo': 'blake256r8', 'pools': [{'id': 'p0'}]},
                {'name': 'SIA', 'algo': 'sia', 'pools': [{'id': 'p1'}]},
            ]}))
            mixed = {'0': {'primary': 'p0', 'failover': None}, '1': {'primary': 'p1', 'failover': None}, '2': {'primary': None, 'failover': None}}
            aligned = {'0': {'primary': 'p0', 'failover': None}, '1': {'primary': 'p0', 'failover': None}, '2': {'primary': None, 'failover': None}}
            (etc / 'board-assignments.json').write_text(json.dumps(mixed))
            lock_path = root / 'pool-settings.lock'
            lock_fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o660)
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            try:
                script = 'set -u\nETC="%s"\nPOOL_SETTINGS_LOCK="%s"\nHELPER_PY="%s"\nPY="%s"\nfwprog_note() { echo "$*"; }\n%s\nfw_clear_mixed_board_assignments\n' % (
                    etc, lock_path, sys.executable, sys.executable, clear_fn)
                proc = subprocess.Popen(['/bin/sh', '-c', script], stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, cwd=str(root), text=True)
                time.sleep(0.25)
                self.assertIsNone(proc.poll(), 'helper must wait on held pool-settings.lock')
                # Concurrent writer publishes valid single-algo assignments while holding the lock.
                (etc / 'board-assignments.json').write_text(json.dumps(aligned))
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)
            out, err = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0, out + err)
            self.assertNotIn('HOSTILE CWD IMPORT', out + err)
            self.assertEqual(json.loads((etc / 'board-assignments.json').read_text()), aligned,
                             'serialized single-algo save must not be overwritten with Idle')

    def test_real_marker_writer_preserves_revert_op_on_v2_rollback(self):
        # Regression: exercise the REAL fw_mark_bridge_global_ready function
        # during a failed Stock revert that rolls back to V2 so POSIX shell variable sharing
        # can never clobber flash_op from "revert" to "flash-custom-v2".
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):SOURCE.index('\nfw_fsync_file() {')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\n'
                            'for arg in "$@"; do\n'
                            '  if [ "$arg" = "exit-dfu" ]; then exit 0; fi\n'
                            'done\n'
                            'echo "ROLLED BACK + VERIFIED: chip restored to md5=f3970aba479665c8677b75135eb2698b"\n'
                            'exit 5\n')
            fake.chmod(0o700)
            (root / 'ENCODER_READY').write_text('ready\n')
            (root / 'etc').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks":true}')
            (root / 'state').mkdir()
            (root / 'etc/saved-pools.json').write_text(json.dumps({'categories': [
                {'name': 'BLC', 'algo': 'blake256r8', 'pools': [{'id': 'p0'}]},
                {'name': 'SIA', 'algo': 'sia', 'pools': [{'id': 'p1'}]},
            ]}))
            (root / 'etc/board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'p0', 'failover': None},
                '1': {'primary': 'p1', 'failover': None},
                '2': {'primary': None, 'failover': None},
            }))
            (root / 'check-mixed.py').write_text('''import importlib.util,json,os,sys
spec=importlib.util.spec_from_file_location('runtime',os.environ['RUNTIME_BUILDER'])
runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
saved=json.loads(open(os.environ['FIXTURE']+'/etc/saved-pools.json').read())
assigns=json.loads(open(os.environ['FIXTURE']+'/etc/board-assignments.json').read())
pools=runtime.index_pools_by_id(saved)
allow=runtime.firmware_supports_mixed_algorithms(
    paths=(os.environ['FIXTURE']+'/etc/identity.json',),
    marker_path=os.environ['FIXTURE']+'/multi-ready')
sys.exit(0 if runtime.check_primary_algorithms(assigns, pools, allow_mixed=allow) else 1)
''')
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
PIDFILE=pid
PROG=progress
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/recovery"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
IDENTITY="$FIXTURE/etc/identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
ETC="$FIXTURE/etc"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "${EMERGENCY_HOLD:-$FIXTURE/run/emergency-hold}"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { touch "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f -- "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { "$TEST_PYTHON" "$FIXTURE/check-mixed.py" && touch restart-called; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held finished; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job revert unused "$STOCK_MD5" stock\n'
            env = dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable,
                       RUNTIME_BUILDER=str(ROOT / 'overlay/opt/scripta/bin/build-miner-runtime.py'))
            proc = subprocess.run(['/bin/sh'], input=shell, text=True, env=env, capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 5, proc.stderr + proc.stdout)
            result = (root / 'result').read_text().splitlines()
            self.assertEqual(result[0], 'revert', 'real marker writer must NOT clobber flash_op from revert to flash-custom-v2')
            self.assertEqual(result[1], '0')
            self.assertEqual(result[2], '5')
            self.assertIn('previous verified firmware retained', result[3])
            self.assertTrue((root / 'restart-called').exists())
            self.assertIn('chip_md5=f3970aba479665c8677b75135eb2698b', (root / 'multi-ready').read_text())

    def _run_verify_fixture(self, temp, payload_bytes, extra_env=None, encoder_ready=True,
                            seed_v2=False, app_mode_rc=0, restart_rc=0, stop_rc=0, fake_dfu_body=None,
                            pool_lock_path=None):
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):
                           SOURCE.index('\nfw_fsync_file() {')]
        verify_fn = SOURCE[SOURCE.index('fw_run_verify_job() {'):
                           SOURCE.index('\nfw_run_flash_job() {')]
        root = Path(temp)
        (root / 'etc').mkdir(exist_ok=True)
        if not (root / 'etc/scripta.conf').exists():
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks":true}')
        (root / 'run').mkdir(exist_ok=True)
        if encoder_ready:
            (root / 'ENCODER_READY').write_text('ready\n')
        if seed_v2:
            (root / 'ready').write_text('bridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\n')
            (root / 'multi-ready').write_text('bridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\n')
            (root / 'etc/bkb-firmware-identity.json').write_text(json.dumps({
                'identity': 'CUSTOM V2', 'chip_md5': 'f3970aba479665c8677b75135eb2698b'}))
            (root / 'etc/saved-pools.json').write_text(json.dumps({'categories': [
                {'id': 'c1', 'algo': 'blake256r8', 'pools': [{'id': 'p1', 'url': 'u1'}]},
                {'id': 'c2', 'algo': 'decred', 'pools': [{'id': 'p2', 'url': 'u2'}]},
            ]}))
            (root / 'etc/board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'p1', 'failover': None}, '1': {'primary': 'p2', 'failover': None}, '2': None}))
        (root / 'state').mkdir(exist_ok=True)
        fake = root / 'fake-python'
        if fake_dfu_body is None:
            fake.write_text('#!/bin/sh\necho "dfu:defer=${BKB_DEFER_MINER_RESTART:-unset}" >> "$FIXTURE/events"\n'
                            'printf "%s" "$SIM_PAYLOAD" > "$6"\nexit 0\n')
        else:
            fake.write_text(fake_dfu_body)
        fake.chmod(0o700)
        shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
LOCK="$RUNDIR/lock"
PIDFILE="$RUNDIR/pid"
PROG="$RUNDIR/progress"
PHASE="$FIXTURE/phases"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
ABORT="$RUNDIR/abort"
VERIFY_CLEANUP="$RUNDIR/cleanup"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
RECOVERY_DIR="${RECOVERY_DIR:-$FIXTURE/state}"
SWAP_PENDING="${SWAP_PENDING:-$RECOVERY_DIR/hardware-swap.pending}"
FIRSTBOOT_RESULT="${FIRSTBOOT_RESULT:-$RECOVERY_DIR/result.json}"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="${SIM_POOL_LOCK:-$FIXTURE/pool-settings.lock}"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5="${SIM_STOCK_MD5:-d5f844be2952fd713717a71a67e2be61}"
CUSTOM_MD5="${SIM_CUSTOM_MD5:-18babe0c4c67d9146e230f9dc423f2f2}"
LEGACY_V1_MD5=0e8467eddabf589ad94549a8d572c759
CUSTOM_V2_MD5="${SIM_V2_MD5:-f3970aba479665c8677b75135eb2698b}"
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "${EMERGENCY_HOLD:-$FIXTURE/run/emergency-hold}"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() {
    echo "restart:ready=$([ -f "$BRIDGE_GLOBAL_READY" ] && echo 1 || echo 0):multi=$([ -f "$BRIDGE_MULTI_ALGO_READY" ] && echo 1 || echo 0)" >> "$FIXTURE/events"
    touch restart-called
    return ${SIM_RESTART_RC:-0}
}
fw_stop_miner() { touch "$FIXTURE/stop-called"; return ${SIM_STOP_RC:-0}; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "$6" "${7:-}" "${8:-}" > result; }
fw_mark_recovery_required() { return ${SIM_REC_MARK_RC:-1}; }
fw_job_recovery_hold() { touch recovery-held; }
fw_job_finish() { rm -f "$LOCK" "$PIDFILE" "$ABORT" "$VERIFY_CLEANUP"; touch finished; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return ${SIM_APP_MODE_RC:-0}; }\n' + verify_fn + '\nfw_run_verify_job\n'
        env = dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable,
                   SIM_PAYLOAD=payload_bytes.decode('ascii'),
                   SIM_APP_MODE_RC=str(app_mode_rc), SIM_RESTART_RC=str(restart_rc),
                   SIM_STOP_RC=str(stop_rc))
        if pool_lock_path:
            env['SIM_POOL_LOCK'] = pool_lock_path
        if extra_env:
            env.update(extra_env)
        return subprocess.run(['/bin/sh'], input=shell, text=True, env=env, capture_output=True, timeout=5)

    def test_verify_job_defers_dfu_restart_syncs_before_restart_and_handles_errors(self):
        # Case 1: Cached V2 marker + mixed assignments -> chip has Stock -> DFU restart deferred, markers removed BEFORE restart
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {'SIM_STOCK_MD5': stock_md5}, seed_v2=True)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            events = (root / 'events').read_text().splitlines()
            self.assertEqual(events, ['dfu:defer=1', 'restart:ready=0:multi=0'])
            self.assertFalse((root / 'ready').exists())
            self.assertFalse((root / 'multi-ready').exists())
            self.assertEqual(json.loads((root / 'etc/bkb-firmware-identity.json').read_text())['identity'], 'STOCK')
            self.assertEqual(json.loads((root / 'etc/board-assignments.json').read_text()), {
                '0': {'primary': None, 'failover': None},
                '1': {'primary': None, 'failover': None},
                '2': {'primary': None, 'failover': None},
            })
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '1', '0'])
            self.assertEqual(res[5], 'cap_synced=1')

        # Case 2: Cached Stock -> chip has Custom V2 -> creates both V1 + V2 markers BEFORE controlled restart
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            v2_md5 = __import__('hashlib').md5(b'v2-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'v2-chip-sim', {'SIM_V2_MD5': v2_md5}, seed_v2=False)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            events = (root / 'events').read_text().splitlines()
            self.assertEqual(events, ['dfu:defer=1', 'restart:ready=1:multi=1'])
            self.assertIn('chip_md5=' + v2_md5, (root / 'multi-ready').read_text())
            self.assertEqual(json.loads((root / 'etc/bkb-firmware-identity.json').read_text())['identity'], 'CUSTOM V2')

        # Case 3: Custom chip without ENCODER_READY -> clears markers/identity/mixed, returns rc=2 with cap_cleared=1
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            v2_md5 = __import__('hashlib').md5(b'v2-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'v2-chip-sim', {'SIM_V2_MD5': v2_md5},
                                            encoder_ready=False, seed_v2=True)
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertFalse((root / 'ready').exists())
            self.assertFalse((root / 'multi-ready').exists())
            self.assertFalse((root / 'etc/bkb-firmware-identity.json').exists())
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '0', '2'])
            self.assertEqual(res[5], 'cap_cleared=1')

        # Case 4: Unrecognized chip digest -> clears markers/identity/mixed, returns rc=3 with cap_cleared=1
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc = self._run_verify_fixture(temp, b'unknown-chip-sim', seed_v2=True)
            self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
            self.assertFalse((root / 'ready').exists())
            self.assertFalse((root / 'multi-ready').exists())
            self.assertFalse((root / 'etc/bkb-firmware-identity.json').exists())
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '0', '3'])
            self.assertEqual(res[5], 'cap_cleared=1')

        # Case 5: Sync failure (pool lock dir missing during mixed cleanup) -> fails closed with rc=4, cap_cleared=1, miner KEPT STOPPED
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {'SIM_STOCK_MD5': stock_md5},
                                            seed_v2=True, pool_lock_path=str(root / 'missing-dir/pool.lock'))
            self.assertEqual(proc.returncode, 4, proc.stderr + proc.stdout)
            self.assertFalse((root / 'ready').exists())
            self.assertFalse((root / 'multi-ready').exists())
            self.assertFalse((root / 'etc/bkb-firmware-identity.json').exists())
            self.assertFalse((root / 'restart-called').exists(), 'miner must stay stopped when mixed cleanup failed')
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '0', '4'])
            self.assertEqual(res[5], 'cap_cleared=1')
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'rc=4 must persist hardware-swap.pending so 30s cron cannot restart sgminer')
            self.assertIn('completed_failed=1', (root / 'state/hardware-swap.pending').read_text())

        # Case 5b: Capability clearance itself fails (marker cannot be removed) -> rc=5, cap_clear_failed=1 (NOT cap_cleared=1), miner KEPT STOPPED + swap pending written
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            # Place a non-empty directory at 'ready' so rm -f fails and marker persists
            (root / 'ready').mkdir()
            (root / 'ready/keep').write_text('x')
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {'SIM_STOCK_MD5': stock_md5}, seed_v2=False)
            self.assertEqual(proc.returncode, 5, proc.stderr + proc.stdout)
            self.assertFalse((root / 'restart-called').exists(), 'miner must stay stopped when capability markers could not be cleared')
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '0', '5'])
            self.assertEqual(res[5], 'cap_clear_failed=1')
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'rc=5 must persist hardware-swap.pending so 30s cron cannot restart sgminer with stale markers')

        # Case 5f: When durable hold publication itself fails (missing RECOVERY_DIR + failed recovery hold),
        # fw_hold_stopped_or_fail_closed MUST retain $LOCK, write non-expiring $EMERGENCY_HOLD, record hold-failed,
        # truncate existing result.json to 0 bytes (reboot fail-closed on ENOSPC), and survive stale-lock cleanup (>1200s).
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            (root / 'run').mkdir()
            (root / 'run/lock').write_text('active-job\n')
            (root / 'state').mkdir()
            (root / 'state/result.json').write_text(json.dumps({'ok': True, 'identity': 'STOCK', 'controller_id': '02c00081c85a1234'}))
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {
                'SIM_STOCK_MD5': stock_md5,
                'RECOVERY_DIR': str(root / 'no-such-state-dir'),
                'SWAP_PENDING': str(root / 'no-such-state-dir/hardware-swap.pending'),
                'FIRSTBOOT_RESULT': str(root / 'state/result.json'),
                'SIM_REC_MARK_RC': '1',
            }, seed_v2=True, pool_lock_path=str(root / 'missing-dir/pool.lock'))
            self.assertIn(proc.returncode, (4, 5), proc.stderr + proc.stdout)
            self.assertTrue((root / 'run/lock').exists(),
                            'failed stop-marker persistence must keep $LOCK in place so cron watchdog stays inhibited')
            self.assertTrue((root / 'run/emergency-hold').exists(),
                            'failed stop-marker persistence must publish non-expiring emergency-hold sentinel')
            self.assertTrue((root / 'state/result.json').exists())
            self.assertEqual((root / 'state/result.json').stat().st_size, 0,
                             'existing result.json must be truncated in place (0 bytes) so reboot forces hardware_swap')
            self.assertFalse((root / 'finished').exists())
            self.assertIn('hold-failed', (root / 'phases').read_text())
            # Backdate lock > 2000s and prove fw_cleanup_if_stale preserves the emergency hold while fw_active allows recovery
            os.utime(str(root / 'run/lock'), (1000, 1000))
            stale_funcs = SOURCE[SOURCE.index('fw_pid_running() {'):SOURCE.index('\nfw_result_write() {')]
            stale_script = (
                f'LOCK="{root}/run/lock"\nPIDFILE="{root}/run/pid"\nMETA="{root}/run/meta"\n'
                f'PHASE="{root}/phases"\nABORT="{root}/run/abort"\nVERIFY_CLEANUP="{root}/run/vc"\n'
                f'EMERGENCY_HOLD="{root}/run/emergency-hold"\n'
                + stale_funcs +
                '\nfw_cleanup_if_stale\n'
                'test -f "$LOCK" && test -f "$EMERGENCY_HOLD" || exit 11\n'
                'if fw_active; then exit 12; fi\n'
            )
            chk = subprocess.run(['/bin/sh', '-c', stale_script], capture_output=True, text=True, timeout=5)
            self.assertEqual(chk.returncode, 0, chk.stderr + chk.stdout)

        # Case 5g: Verify crash-consistent custom flash ordering, exact USB PID match + timeout,
        # non-blocking LAUNCH_LOCK, worker PID handshake, manual Verify transition hold,
        # unknown-digest rollback hold, pre-restart clock off ordering, and phase hold promotion
        self.assertIn('BKB_DEFER_RECOVERY_CLEAR=1', JOB)
        dfu_src = (ROOT / 'overlay/opt/scripta/firmware/dfu_flash.py').read_text()
        self.assertIn("BKB_DEFER_RECOVERY_CLEAR", dfu_src)
        self.assertIn("return 0 if exit_dfu() else 1", dfu_src)
        self.assertIn("('0483:' + pid.lower()) in output.lower()", dfu_src)
        self.assertIn("def _run_lsusb(timeout_sec=5.0):", dfu_src)
        self.assertLess(JOB.index('fw_mark_swap_pending "$flash_label pre-flash transition" "$had_pre_busy_retry"'),
                        JOB.index('fw_clear_bridge_capability'))
        self.assertLess(JOB.index('fw_clear_experimental_clock_options'), JOB.index('fw_clear_recovery_required'))
        self.assertLess(JOB.index('fw_mark_swap_pending "$flash_label transition in progress"'), JOB.index('fw_clear_recovery_required'))
        self.assertLess(JOB.index('fw_clear_recovery_required'), JOB.index('fw_exit_dfu'))
        self.assertLess(JOB.index('fw_exit_dfu'), JOB.index('fw_mark_bridge_global_ready'))
        self.assertLess(JOB.index('fw_write_verified_identity "$flash_id_label" "$flash_expect" || ! fw_set_adjustable_clocks 0'),
                        JOB.index('fw_clear_swap_pending "$flash_id_label" "$flash_expect" "manual_flash" 0'))
        self.assertLess(JOB.index('fw_restart_miner >> "$PROG" 2>&1'),
                        JOB.index('if fw_set_adjustable_clocks 1 && fw_clear_swap_pending "$flash_id_label" "$flash_expect" "manual_flash" 1; then'))
        self.assertIn('fw_hold_stopped_or_fail_closed "$flash_label swap state clear failed"', JOB)
        self.assertIn('fw_hold_stopped_or_fail_closed "$result_message" "$hold_busy"', JOB)
        self.assertIn('exec 7>>"$LAUNCH_LOCK"', SOURCE)
        self.assertIn('if ! flock -n 7; then', SOURCE)
        self.assertIn('BKB_START_JOB_PID_CHECK=1', SOURCE)
        self.assertIn('BKB_PRE_EMERGENCY="$pre_emergency"', SOURCE)
        self.assertIn('run-job "$op" 9>&- 8>&- 7>&-', SOURCE)
        self.assertIn('fw_mark_swap_pending "manual verify transition in progress"', SOURCE)
        rec_hold_fn = SOURCE[SOURCE.index('fw_job_recovery_hold() {'):SOURCE.index('\nfw_start_job() {')]
        self.assertIn('[ -f "$RECOVERY_REQUIRED" ]', rec_hold_fn)
        self.assertIn('fw_hold_stopped_or_fail_closed', rec_hold_fn)

        # Case 5e: Custom-image Verify after bridge change / pending swap clears experimental clock options BEFORE restart and commits result.json
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": false}')
            (root / 'state').mkdir()
            (root / 'state/hardware-swap.pending').write_text('busy_retry=1\n')
            (root / 'etc/miner.options.json').write_text(json.dumps([
                {'key': 'api-port', 'value': '4028'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '24:26:28'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
            ]))
            v2_md5 = __import__('hashlib').md5(b'v2-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'v2-chip-sim', {'SIM_V2_MD5': v2_md5}, seed_v2=False)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            opt_keys = [e['key'] for e in json.loads((root / 'etc/miner.options.json').read_text())]
            self.assertNotIn('baikal-experimental-clock-index', opt_keys)
            self.assertNotIn('baikal-board-clock-index', opt_keys)
            self.assertFalse((root / 'state/hardware-swap.pending').exists())
            fb_res = json.loads((root / 'state/result.json').read_text())
            self.assertTrue(fb_res['ok'])
            self.assertEqual(fb_res['identity'], 'CUSTOM V2')
            self.assertEqual(fb_res['chip_md5'], v2_md5)
            self.assertIs(fb_res['adjustable_clocks'], False,
                          'manual custom Verify must reflect actual scripta.conf userAdjustableClocks=false')

        # Case 5e2: Manual custom Verify with userAdjustableClocks=true records adjustable_clocks=true
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
            (root / 'state').mkdir()
            v2_md5 = __import__('hashlib').md5(b'v2-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'v2-chip-sim', {'SIM_V2_MD5': v2_md5}, seed_v2=False)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            fb_res = json.loads((root / 'state/result.json').read_text())
            self.assertIs(fb_res['adjustable_clocks'], True)

        # Case 5e3: Manual V2 Verify retires a pre-existing 0-byte legacy V11 marker before restart
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
            (root / 'state').mkdir()
            v11 = root / 'old-ready'
            v11.write_text('')
            v2_md5 = __import__('hashlib').md5(b'v2-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'v2-chip-sim', {'SIM_V2_MD5': v2_md5}, seed_v2=False)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertFalse(v11.exists(), 'successful V2 Verify must retire obsolete 0-byte legacy V11 marker')
            self.assertTrue((root / 'restart-called').exists())

        # Case 5e4: Stock Verify clears an unresolved active primary pool ID to Idle
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
            (root / 'etc/saved-pools.json').write_text(json.dumps({'categories': [
                {'name': 'BLC', 'algo': 'blake256r8', 'pools': [{'id': 'p_known'}]},
            ]}))
            (root / 'etc/board-assignments.json').write_text(json.dumps({
                '0': {'primary': 'p_missing_from_catalog', 'failover': None},
                '1': {'primary': None, 'failover': None},
                '2': {'primary': None, 'failover': None},
            }))
            (root / 'state').mkdir()
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {'SIM_STOCK_MD5': stock_md5}, seed_v2=False)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            after_assign = json.loads((root / 'etc/board-assignments.json').read_text())
            self.assertIsNone(after_assign['0']['primary'],
                              'downgrade cleanup must clear unresolved active primary pool ID to Idle')

        # Case 5c: Structurally invalid board-assignments.json and contended POOL_SETTINGS_LOCK both fail closed cleanly (bounded wait, miner stopped)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            (root / 'etc').mkdir()
            (root / 'etc/board-assignments.json').write_text('["not-a-dict"]')
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {'SIM_STOCK_MD5': stock_md5}, seed_v2=False)
            self.assertEqual(proc.returncode, 4, proc.stderr + proc.stdout)
            self.assertFalse((root / 'restart-called').exists())

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            lock_file = root / 'pool-settings.lock'
            lock_file.write_text('')
            with open(str(lock_file), 'r+') as hold:
                __import__('fcntl').flock(hold.fileno(), __import__('fcntl').LOCK_EX | __import__('fcntl').LOCK_NB)
                proc = self._run_verify_fixture(temp, b'stock-chip-sim', {
                    'SIM_STOCK_MD5': stock_md5, 'BKB_POOL_LOCK_WAIT_SEC': '0.2'}, seed_v2=True)
            self.assertEqual(proc.returncode, 4, proc.stderr + proc.stdout)
            self.assertFalse((root / 'restart-called').exists())
            self.assertIn('Timed out waiting for pool settings lock', (root / 'run/progress').read_text())

        # Case 5d: Successful manual Verify clears hardware-swap.pending, stale FIRSTBOOT_ACTIVE, and PENDING BEFORE controlled restart
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'state').mkdir()
            (root / 'run').mkdir()
            swap_pending = root / 'state/hardware-swap.pending'
            swap_pending.write_text('busy_retry=1\n')
            fb_active = root / 'run/bkb-firstboot-active'
            fb_active.write_text('{}\n')
            fb_pending = root / 'state/firmware-firstboot.pending'
            fb_pending.write_text('pending\n')
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {
                'SIM_STOCK_MD5': stock_md5,
                'RECOVERY_DIR': str(root / 'state'),
                'SWAP_PENDING': str(swap_pending),
                'FIRSTBOOT_RESULT': str(root / 'state/result.json'),
                'FIRSTBOOT_ACTIVE': str(fb_active),
                'FIRSTBOOT_PENDING': str(fb_pending),
            }, seed_v2=True)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertFalse(swap_pending.exists(), 'verified manual check must clear hardware-swap.pending before restart')
            self.assertFalse(fb_active.exists(), 'verified manual check must retire abandoned FIRSTBOOT_ACTIVE')
            self.assertFalse(fb_pending.exists(), 'verified manual check must retire stale FIRSTBOOT_PENDING')
            self.assertTrue((root / 'restart-called').exists())

        # Case 6: Controlled miner restart failure after successful sync -> returns rc=6 with cap_synced=1
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {'SIM_STOCK_MD5': stock_md5},
                                            seed_v2=True, restart_rc=1)
            self.assertEqual(proc.returncode, 6, proc.stderr + proc.stdout)
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '0', '6'])
            self.assertEqual(res[5], 'cap_synced=1')

        # Case 6b: Failed normal application-mode confirmation after Verify MUST retain holds and NOT emit cap_synced=1
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'state').mkdir()
            swap_pending = root / 'state/hardware-swap.pending'
            swap_pending.write_text('swap pending\n')
            stock_md5 = __import__('hashlib').md5(b'stock-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'stock-chip-sim', {
                'SIM_STOCK_MD5': stock_md5,
                'SWAP_PENDING': str(swap_pending),
                'BKB_APP_MODE_WAIT_TRIES': '1',
            }, seed_v2=True, app_mode_rc=1)
            self.assertEqual(proc.returncode, 6, proc.stderr + proc.stdout)
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '0', '6'])
            self.assertNotIn('cap_synced=1', res)
            self.assertTrue(swap_pending.exists(), 'failed app-mode check after Verify must retain hardware-swap.pending')
            self.assertFalse((root / 'restart-called').exists())

        # Case 7: Cancel (130) when bridge fails app-mode check OR restart fails upgrades to 131 and persists stop hold
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'state').mkdir()
            proc = self._run_verify_fixture(temp, b'unused', {'BKB_APP_MODE_WAIT_TRIES': '1'}, app_mode_rc=1,
                                            fake_dfu_body='#!/bin/sh\nexit 130\n')
            self.assertEqual(proc.returncode, 131, proc.stderr + proc.stdout)
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '0', '131'])
            self.assertIn('could not be confirmed', res[4])
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'canceled verify with unconfirmed normal mode must persist stop hold')

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'state').mkdir()
            proc = self._run_verify_fixture(temp, b'unused', {'BKB_APP_MODE_WAIT_TRIES': '1'}, app_mode_rc=0,
                                            restart_rc=1, fake_dfu_body='#!/bin/sh\nexit 130\n')
            self.assertEqual(proc.returncode, 131, proc.stderr + proc.stdout)
            res = (root / 'result').read_text().splitlines()
            self.assertEqual(res[0:3], ['verify', '0', '131'])
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'canceled verify with failed miner restart (rc=131) must also persist stop hold')

        # Case 8: Embedded wrapper Python helpers stay free of Python 3-only APIs (Python 2.7 target)
        id_helper = SOURCE[SOURCE.index('fw_write_verified_identity() {'):SOURCE.index('\nfw_sync_verified_capability() {')]
        mix_helper = SOURCE[SOURCE.index('fw_clear_mixed_board_assignments() {'):SOURCE.index('\nfw_bridge_app_mode() {')]
        for snippet in (id_helper, mix_helper):
            self.assertNotIn('os.replace(', snippet)
            self.assertNotIn('exist_ok=', snippet)
            self.assertNotIn('FileNotFoundError', snippet)
            self.assertNotIn('BlockingIOError', snippet)
            self.assertNotIn('time.monotonic(', snippet)

    def test_custom_flash_clears_experimental_clock_options_before_restart(self):
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):
                           SOURCE.index('\nfw_fsync_file() {')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": false}')
            (root / 'state').mkdir()
            (root / 'etc/miner.options.json').write_text(json.dumps([
                {'key': 'api-port', 'value': '4028'},
                {'key': 'baikal-options', 'value': '400:40:55'},
                {'key': 'baikal-clock-mode', 'value': 'individual'},
                {'key': 'blakestream-clock-scope', 'value': 'individual'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '24:26:28'},
            ]))
            (root / 'state/hardware-swap.pending').write_text('pending\n')
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\necho "FLASH OK + VERIFIED"\nexit 0\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "${EMERGENCY_HOLD:-$FIXTURE/run/emergency-hold}"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() {
    cp "$ETC/miner.options.json" "$FIXTURE/options-at-restart.json"
    touch restart-called
}
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job flash-custom-v2 unused "$CUSTOM_V2_MD5" custom-v2\n'
            env = dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable)
            proc = subprocess.run(['/bin/sh'], input=shell, text=True, env=env, capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertTrue((root / 'restart-called').exists())
            at_restart = [entry['key'] for entry in json.loads((root / 'options-at-restart.json').read_text())]
            self.assertNotIn('baikal-experimental-clock-index', at_restart)
            self.assertNotIn('baikal-board-clock-index', at_restart)
            self.assertNotIn('blakestream-clock-scope', at_restart)
            self.assertFalse((root / 'state/hardware-swap.pending').exists())

    def test_prewrite_failure_never_binds_result_or_clears_emergency_and_unknown_rollback_retains_hold(self):
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):SOURCE.index('\nfw_fsync_file() {')]
        # Case A: Pre-write failure (rc=2) with pre-existing EMERGENCY_HOLD & old result.json
        # must NEVER write a new controller binding or remove EMERGENCY_HOLD.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            (root / 'state').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": false}')
            old_res = json.dumps({'ok': True, 'identity': 'STOCK', 'chip_md5': 'd5f844be2952fd713717a71a67e2be61',
                                  'controller_id': '1111222233334444'})
            (root / 'state/result.json').write_text(old_res)
            (root / 'run/emergency-hold').write_text('hold_failed=1\n')
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\nexit 2\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job flash-custom unused "$CUSTOM_MD5" custom\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                  capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertEqual((root / 'state/result.json').read_text(), old_res,
                             'pre-write failure must never overwrite existing controller binding')
            self.assertTrue((root / 'run/emergency-hold').exists(),
                            'pre-write failure must never clear pre-existing EMERGENCY_HOLD')
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'pre-write failure with pre-existing hold must keep hardware-swap.pending')
            self.assertFalse((root / 'restart-called').exists())

        # Case B: Verified rollback (rc=5) to an UNKNOWN digest must retain hardware-swap.pending
        # and clear clocks + mixed assignments without authorizing mining.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            (root / 'state').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
            (root / 'etc/miner.options.json').write_text(json.dumps([
                {'key': 'api-port', 'value': '4028'},
                {'key': 'baikal-experimental-clock-index', 'value': True},
                {'key': 'baikal-board-clock-index', 'value': '24:24:24'},
            ]))
            (root / 'state/hardware-swap.pending').write_text('pre-existing swap\n')
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\n'
                            'for arg in "$@"; do if [ "$arg" = "exit-dfu" ]; then exit 0; fi; done\n'
                            'echo "ROLLED BACK + VERIFIED: chip restored to md5=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"\n'
                            'exit 5\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job flash-custom unused "$CUSTOM_MD5" custom\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                  capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 5, proc.stderr + proc.stdout)
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'unknown rollback digest must retain hardware-swap.pending')
            self.assertFalse((root / 'restart-called').exists())
            self.assertFalse(json.loads((root / 'etc/scripta.conf').read_text())['userAdjustableClocks'])
            opt_keys = [e['key'] for e in json.loads((root / 'etc/miner.options.json').read_text())]
            self.assertNotIn('baikal-experimental-clock-index', opt_keys)

    def test_zero_inode_dash_v11_fallback_busy_retry_preservation_and_restart_clock_safety(self):
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):SOURCE.index('\nfw_fsync_file() {')]
        # Case 1: Under /bin/sh (dash), when FIRSTBOOT_RESULT cannot be created (missing parent dir),
        # fw_hold_stopped_or_fail_closed MUST NOT abort on `: >`, MUST truncate a sole legacy
        # BRIDGE_GLOBAL_V11_READY marker to 0 bytes as the durable reboot trigger, and MUST
        # publish EMERGENCY_HOLD + hold-failed phase while keeping $LOCK.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'run').mkdir()
            (root / 'fw').mkdir()
            (root / 'etc').mkdir()
            (root / 'run/lock').write_text('active\n')
            v11 = root / 'fw/BRIDGE_GLOBAL_V11_READY'
            v11.write_text('legacy-v11-ready\n')
            shell = '''set -u
FW="$FIXTURE/fw"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
LOCK="$RUNDIR/lock"
PIDFILE="$FIXTURE/pid"
PHASE="$RUNDIR/phase"
ABORT="$RUNDIR/abort"
VERIFY_CLEANUP="$RUNDIR/vc"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/no-such-state"
RECOVERY_REQUIRED="$FIXTURE/no-such-state/recovery-required"
SWAP_PENDING="$FIXTURE/no-such-state/hardware-swap.pending"
FIRSTBOOT_PENDING="$FIXTURE/no-such-state/firstboot.pending"
FIRSTBOOT_RESULT="$FIXTURE/no-such-state/result.json"
BRIDGE_GLOBAL_READY="$FW/BRIDGE_GLOBAL_V1_READY"
BRIDGE_GLOBAL_OLD_READY="$FW/BRIDGE_GLOBAL_V11_READY"
BRIDGE_MULTI_ALGO_READY="$FW/BRIDGE_MULTI_ALGO_V2_READY"
fw_set_phase() { printf '%s\\n' "$1" > "$PHASE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { return 1; }
fw_job_finish() { touch "$FIXTURE/finished"; }
fw_job_recovery_hold() { touch "$FIXTURE/recovery-held"; }
''' + CLEAR_CAPABILITY + '\nfw_hold_stopped_or_fail_closed "zero-inode fallback"\nrc=$?\nprintf "%s\\n" "$rc" > "$FIXTURE/rc"\nexit 0\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp), capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 0, 'dash shell must not abort on failed redirection: ' + proc.stderr)
            self.assertEqual((root / 'rc').read_text().strip(), '1')
            self.assertTrue(v11.exists(), 'sole legacy V11 marker must be preserved on zero-inode fallback')
            self.assertEqual(v11.stat().st_size, 0, 'preserved V11 marker must be truncated to 0 bytes')
            self.assertTrue((root / 'run/emergency-hold').exists(), 'emergency-hold must be published after failed result.json creation')
            self.assertTrue((root / 'run/lock').exists(), '$LOCK must stay held')
            self.assertEqual((root / 'run/phase').read_text().strip(), 'hold-failed')

        # Case 2a: Pre-write failure (rc=2) with ONLY BKB_PRE_EMERGENCY=1 (NO pre-existing swap hold,
        # NO EMERGENCY_HOLD file) MUST retain hardware-swap.pending and suppress miner restart independently.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            (root / 'state').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": false}')
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\nexit 2\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nBKB_PRE_EMERGENCY=1 fw_run_flash_job flash-custom unused "$CUSTOM_MD5" custom\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                  capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'BKB_PRE_EMERGENCY=1 alone must retain hold on pre-write failure')
            self.assertFalse((root / 'restart-called').exists())

        # Case 2b: Pre-write failure (rc=2) with ONLY pre-existing busy_retry=1 in hardware-swap.pending
        # (and NO emergency hold) MUST preserve busy_retry=1 both on normal pre-write failure AND when
        # secondary capability restoration fails (restore_cap_ok=0).
        for fail_cap_restore in (False, True):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'etc').mkdir()
                (root / 'run').mkdir()
                (root / 'state').mkdir()
                (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": false}')
                (root / 'state/hardware-swap.pending').write_text('transient lock\nbusy_retry=1\n')
                if fail_cap_restore:
                    (root / 'ready').write_text('bridge_firmware=CUSTOM V1\nchip_md5=18babe0c4c67d9146e230f9dc423f2f2\n')
                fake = root / 'fake-python'
                fake.write_text('#!/bin/sh\nexit 2\n')
                fake.chmod(0o700)
                cap_override = 'fw_restore_verified_capability() { return 1; }\n' if fail_cap_restore else ''
                shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\n' + cap_override + 'fw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job flash-custom unused "$CUSTOM_MD5" custom\n'
                proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                      env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                      capture_output=True, timeout=5)
                self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
                swap_body = (root / 'state/hardware-swap.pending').read_text()
                self.assertIn('busy_retry=1', swap_body,
                              f'pre-write failure (fail_cap_restore={fail_cap_restore}) must preserve busy_retry=1')
                self.assertNotIn('completed_failed=1', swap_body)
                self.assertFalse((root / 'restart-called').exists())

        # Case 2c: FIFO or dangling symlink at FIRSTBOOT_RESULT, or fsync failure on result.json/sole V11 marker,
        # MUST NOT block or delete the sole remaining V11 marker, and MUST publish EMERGENCY_HOLD first.
        for mode in ('fifo_result', 'dangling_result', 'fsync_fail'):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'run').mkdir()
                (root / 'fw').mkdir()
                (root / 'etc').mkdir()
                (root / 'state').mkdir()
                (root / 'run/lock').write_text('active\n')
                v11 = root / 'fw/BRIDGE_GLOBAL_V11_READY'
                v11.write_text('legacy-v11-ready\n')
                res_path = root / 'state/result.json'
                if mode == 'fifo_result':
                    os.mkfifo(str(res_path))
                elif mode == 'dangling_result':
                    os.symlink(str(root / 'state/missing-target'), str(res_path))
                else:
                    res_path.write_text('{"ok":true}\n')
                fsync_rc = '1' if mode == 'fsync_fail' else '0'
                shell = f'''set -u
FW="$FIXTURE/fw"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
LOCK="$RUNDIR/lock"
PIDFILE="$RUNDIR/pid"
PHASE="$RUNDIR/phase"
ABORT="$RUNDIR/abort"
VERIFY_CLEANUP="$RUNDIR/vc"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/no-such-state"
RECOVERY_REQUIRED="$FIXTURE/no-such-state/recovery-required"
SWAP_PENDING="$FIXTURE/no-such-state/hardware-swap.pending"
FIRSTBOOT_PENDING="$FIXTURE/no-such-state/firstboot.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FW/BRIDGE_GLOBAL_V1_READY"
BRIDGE_GLOBAL_OLD_READY="$FW/BRIDGE_GLOBAL_V11_READY"
BRIDGE_MULTI_ALGO_READY="$FW/BRIDGE_MULTI_ALGO_V2_READY"
fw_set_phase() {{ printf '%s\\n' "$1" > "$PHASE"; }}
fw_fsync_file() {{ return {fsync_rc}; }}
fw_fsync_dir() {{ return {fsync_rc}; }}
fw_mark_recovery_required() {{ return 1; }}
fw_job_finish() {{ touch "$FIXTURE/finished"; }}
fw_job_recovery_hold() {{ touch "$FIXTURE/recovery-held"; }}
''' + CLEAR_CAPABILITY + '\nfw_hold_stopped_or_fail_closed "fallback-edge"\nexit 0\n'
                proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                      env=dict(os.environ, FIXTURE=temp), capture_output=True, timeout=5)
                self.assertEqual(proc.returncode, 0, f'{mode}: {proc.stderr}')
                self.assertTrue((root / 'run/emergency-hold').exists(), f'{mode}: emergency hold must be published')
                self.assertTrue(v11.exists(), f'{mode}: sole V11 marker must NOT be deleted when result.json is not a durable trigger')
                self.assertEqual(v11.stat().st_size, 0, f'{mode}: V11 marker must be truncated to 0 bytes')

        # Case 3: Verified custom flash keeps userAdjustableClocks=false and result.json adjustable_clocks=false
        # throughout fw_restart_miner so restart failure leaves zero power-loss window, then enables clocks only on restart success.
        for restart_rc in (1, 0):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'etc').mkdir()
                (root / 'run').mkdir()
                (root / 'state').mkdir()
                (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
                (root / 'etc/miner.options.json').write_text('[{"key":"api-port","value":"4028"}]')
                fake = root / 'fake-python'
                fake.write_text('#!/bin/sh\necho "FLASH OK + VERIFIED"\nexit 0\n')
                fake.chmod(0o700)
                shell = f'''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() {{ echo "$1" >> phases; }}
fw_emergency_hold_active() {{ test -e "$EMERGENCY_HOLD"; }}
fw_write_pid() {{ printf '%s\\n' "$1" > "$PIDFILE"; }}
fw_fsync_file() {{ return 0; }}
fw_fsync_dir() {{ return 0; }}
fw_mark_recovery_required() {{ : > "$RECOVERY_REQUIRED"; }}
fw_clear_recovery_required() {{ rm -f "$RECOVERY_REQUIRED"; }}
fwprog_note() {{ echo "$*" >> "$PROG"; }}
fw_restart_miner() {{ cp "$SCRIPTA_CONF" "$FIXTURE/conf-during-restart.json"; return {restart_rc}; }}
fw_result_write() {{ printf '%s\\n' "$1" "$2" "$3" "$7" > result; }}
fw_job_finish() {{ touch finished; }}
fw_job_recovery_hold() {{ touch recovery-held; }}
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job flash-custom-v2 unused "$CUSTOM_V2_MD5" custom-v2\n'
                proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                      env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                      capture_output=True, timeout=5)
                self.assertEqual(proc.returncode, restart_rc, proc.stderr + proc.stdout)
                self.assertFalse(json.loads((root / 'conf-during-restart.json').read_text())['userAdjustableClocks'],
                                 'userAdjustableClocks must stay OFF during restart so restart failure has zero undo window')
                final_adj = json.loads((root / 'etc/scripta.conf').read_text())['userAdjustableClocks']
                final_res = json.loads((root / 'state/result.json').read_text())
                if restart_rc != 0:
                    self.assertIs(final_adj, False)
                    self.assertIs(final_res['adjustable_clocks'], False)
                else:
                    self.assertIs(final_adj, True)
                    self.assertIs(final_res['adjustable_clocks'], True)

        # Case 4: dfu_flash.py _run_lsusb kills a hanging lsusb cleanly within its timeout
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fake_lsusb = root / 'lsusb'
            fake_lsusb.write_text('#!/bin/sh\nexec sleep 30\n')
            fake_lsusb.chmod(0o700)
            dfu_src = (ROOT / 'overlay/opt/scripta/firmware/dfu_flash.py').read_text()
            fn_src = dfu_src[dfu_src.index('def _run_lsusb('):dfu_src.index('\ndef reset_usb(')]
            fn_py3 = fn_src.replace('print "WARN lsusb timed out after %.1fs" % timeout_sec',
                                    'print("WARN lsusb timed out after %.1fs" % timeout_sec)')
            env = dict(os.environ, PATH=str(root) + ':' + os.environ.get('PATH', ''))
            t0 = __import__('time').monotonic()
            proc = subprocess.run(
                [sys.executable, '-c',
                 'import os, tempfile, time\nfrom subprocess import Popen\n' + fn_py3 + '\nassert _run_lsusb(0.25) == ""\n'],
                env=env, capture_output=True, text=True, timeout=5,
            )
            elapsed = __import__('time').monotonic() - t0
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertLess(elapsed, 2.5, 'hanging lsusb must be killed promptly within timeout')

        # Case 5: When fw_mark_swap_pending creates a visible file but fails dir-fsync,
        # fw_hold_stopped_or_fail_closed MUST NOT count that un-fsynced marker as durable or delete the sole V11 marker.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'run').mkdir()
            (root / 'fw').mkdir()
            (root / 'etc').mkdir()
            (root / 'state').mkdir()
            (root / 'run/lock').write_text('active\n')
            v11 = root / 'fw/BRIDGE_GLOBAL_V11_READY'
            v11.write_text('legacy-v11-ready\n')
            shell = '''set -u
FW="$FIXTURE/fw"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
LOCK="$RUNDIR/lock"
PIDFILE="$RUNDIR/pid"
PHASE="$RUNDIR/phase"
ABORT="$RUNDIR/abort"
VERIFY_CLEANUP="$RUNDIR/vc"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_PENDING="$FIXTURE/state/firstboot.pending"
FIRSTBOOT_RESULT="$FIXTURE/no-such-state/result.json"
BRIDGE_GLOBAL_READY="$FW/BRIDGE_GLOBAL_V1_READY"
BRIDGE_GLOBAL_OLD_READY="$FW/BRIDGE_GLOBAL_V11_READY"
BRIDGE_MULTI_ALGO_READY="$FW/BRIDGE_MULTI_ALGO_V2_READY"
fw_set_phase() { printf '%s\\n' "$1" > "$PHASE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 1; }
fw_mark_recovery_required() { return 1; }
fw_job_finish() { touch "$FIXTURE/finished"; }
fw_job_recovery_hold() { touch "$FIXTURE/recovery-held"; }
''' + CLEAR_CAPABILITY + '\nfw_hold_stopped_or_fail_closed "dir-fsync-fail"\nexit 0\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp), capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((root / 'state/hardware-swap.pending').exists(), 'rename created visible un-fsynced marker')
            self.assertTrue(v11.exists(), 'un-fsynced visible swap marker must NEVER cause deletion of sole V11 marker')
            self.assertEqual(v11.stat().st_size, 0)

        # Case 6: Pre-write flash failure (rc=3) MUST NOT consume a pre-existing 0-byte emergency marker
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            (root / 'state').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": false}')
            (root / 'ready').write_text('')  # 0-byte emergency marker
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\nexit 3\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job flash-custom unused "$CUSTOM_MD5" custom\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                  capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'pre-write failure must retain swap hold when a 0-byte emergency marker existed before flash')
            self.assertFalse((root / 'restart-called').exists())

        # Case 7: Verified V2 rollback WITHOUT ENCODER_READY MUST refuse to activate V2 markers and keep miner stopped
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            (root / 'state').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
            (root / 'etc/miner.options.json').write_text('[{"key":"api-port","value":"4028"}]')
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\n'
                            'for arg in "$@"; do if [ "$arg" = "exit-dfu" ]; then exit 0; fi; done\n'
                            'echo "ROLLED BACK + VERIFIED: chip restored to md5=f3970aba479665c8677b75135eb2698b"\n'
                            'exit 5\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job revert unused "$STOCK_MD5" stock\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                  capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 5, proc.stderr + proc.stdout)
            self.assertFalse((root / 'ready').exists(), 'rollback without ENCODER_READY must not activate V1 marker')
            self.assertFalse((root / 'multi-ready').exists(), 'rollback without ENCODER_READY must not activate V2 marker')
            self.assertTrue((root / 'state/hardware-swap.pending').exists(), 'rollback without ENCODER_READY must retain swap hold')
            self.assertFalse((root / 'restart-called').exists())

    def test_round29_verify_emergency_marker_v11_prewrite_rollback_compensation_and_encoder_symlink(self):
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):
                           SOURCE.index('\nfw_fsync_file() {')]

        # 1) manual Verify with pre-existing 0-byte emergency marker + unknown chip (rc=3)
        # MUST retain hardware-swap.pending and MUST NOT restart mining.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'ready').write_text('')
            proc = self._run_verify_fixture(temp, b'unknown-chip-payload')
            self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'pre-existing 0-byte emergency marker must retain swap hold on unknown verify')
            self.assertFalse((root / 'restart-called').exists(),
                             'manual verify must not restart mining when pre-existing 0-byte marker held swap')

        # 2) pre-write flash failure (rc=3) on legacy non-empty BRIDGE_GLOBAL_V11_READY-only
        # state (where pre_digest is empty) MUST retain hardware-swap.pending and NOT restart mining.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            (root / 'state').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
            (root / 'etc/miner.options.json').write_text('[{"key":"api-port","value":"4028"}]')
            (root / 'old-ready').write_text('legacy-v11-ready\n')
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\nexit 3\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job flash-custom unused "$CUSTOM_MD5" custom\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                  capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'pre-write failure on legacy V11-only state must retain hardware-swap.pending')
            self.assertFalse((root / 'restart-called').exists())

        # 3) & L2: post-restart clock enable failure -> (A) compensation succeeds => ok=1 + clocks_enable_failed=1;
        # (B) compensation ALSO fails => rc=1 + ok=0 + clocks_enable_failed=1 + reconciliation hold retained.
        for comp_fails in (False, True):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'etc').mkdir()
                (root / 'run').mkdir()
                (root / 'state').mkdir()
                (root / 'ENCODER_READY').write_text('ready\n')
                (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": false}')
                (root / 'etc/miner.options.json').write_text('[{"key":"api-port","value":"4028"}]')
                fake = root / 'fake-python'
                fake.write_text('#!/bin/sh\n'
                                'echo "FLASH OK + VERIFIED: bridge chip matches target image"\n'
                                'echo "Bridge chip returned to normal mode."\n'
                                'exit 0\n')
                fake.chmod(0o700)
                shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '''
fw_set_adjustable_clocks() {
    if [ "${1:-0}" = "0" ] && [ -f "$FIXTURE/restart-called" ] && [ "$COMP_FAILS" = "1" ]; then
        return 1
    fi
    return 0
}
fw_clear_swap_pending() {
    if [ "${4:-0}" = "1" ]; then
        return 1
    fi
    rm -f "$SWAP_PENDING"
    return 0
}
fw_bridge_app_mode() { return 0; }
''' + JOB + '\nfw_run_flash_job flash-custom-v2 unused "$CUSTOM_V2_MD5" "custom V2"\n'
                proc = subprocess.run(
                    ['/bin/sh'], input=shell, text=True,
                    env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable,
                             COMP_FAILS='1' if comp_fails else '0'),
                    capture_output=True, timeout=5)
                res_lines = (root / 'result').read_text().splitlines()
                if not comp_fails:
                    self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                    self.assertEqual(res_lines[:3], ['flash-custom-v2', '1', '0'])
                    self.assertEqual(res_lines[4], 'clocks_enable_failed=1')
                else:
                    self.assertEqual(proc.returncode, 1, proc.stderr + proc.stdout)
                    self.assertEqual(res_lines[:3], ['flash-custom-v2', '0', '1'])
                    self.assertEqual(res_lines[4], 'clocks_enable_failed=1')
                    self.assertTrue((root / 'stop-called').exists(),
                                    'failed post-restart clock compensation must stop restarted sgminer before holding')
                    self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                                    'failed post-restart clock compensation must retain reconciliation hold')

        # 4) symlinked ENCODER_READY must be rejected during manual Verify
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / 'encoder-target'
            target.write_text('ready\n')
            os.symlink(str(target), str(root / 'ENCODER_READY'))
            v2_md5 = __import__('hashlib').md5(b'v2-chip-sim').hexdigest()
            proc = self._run_verify_fixture(temp, b'v2-chip-sim', {'SIM_V2_MD5': v2_md5}, encoder_ready=False)
            self.assertEqual(proc.returncode, 2, proc.stderr + proc.stdout)
            self.assertFalse((root / 'ready').exists(), 'symlinked ENCODER_READY must not activate V1 marker')
            self.assertFalse((root / 'multi-ready').exists(), 'symlinked ENCODER_READY must not activate V2 marker')

    def test_round30_unrecognized_cached_digest_rejected_verify_supersedes_stock_and_watchdog_stop(self):
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):
                           SOURCE.index('\nfw_fsync_file() {')]

        # 1) non-empty cached marker with syntactically valid 32-hex UNRECOGNIZED digest
        # must NOT allow pre-write failure (rc=3) to release swap hold or restart mining.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            (root / 'state').mkdir()
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
            (root / 'etc/miner.options.json').write_text('[{"key":"api-port","value":"4028"}]')
            (root / 'ready').write_text('bridge_firmware=CUSTOM V1\nchip_md5=deadbeefdeadbeefdeadbeefdeadbeef\n')
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\nexit 3\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch restart-called; return 0; }
fw_stop_miner() { touch stop-called; return 0; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job flash-custom unused "$CUSTOM_MD5" custom\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                  capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'unrecognized 32-hex cached digest must retain hardware-swap.pending on pre-write failure')
            self.assertFalse((root / 'restart-called').exists())

        # 2) rejected manual Verify (unknown chip) supersedes prior durable ok=True STOCK result.json
        # so a later pre-write flash failure cannot resurrect the obsolete Stock identity.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'state').mkdir()
            (root / 'state/result.json').write_text(json.dumps({
                'ok': True, 'identity': 'STOCK',
                'chip_md5': 'd5f844be2952fd713717a71a67e2be61',
                'adjustable_clocks': False,
            }))
            proc = self._run_verify_fixture(temp, b'unknown-chip-after-stock')
            self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
            after_res = json.loads((root / 'state/result.json').read_text())
            self.assertIs(after_res.get('ok'), False)
            self.assertEqual(after_res.get('identity'), 'UNKNOWN')

        # 3) miner-start.sh stops any running sgminer on FW_SWAP_PENDING and --check-required hold
        miner_start = (ROOT / 'overlay/opt/scripta/startup/miner-start.sh').read_text()
        swap_start = miner_start.index('if [[ -f "$FW_SWAP_PENDING" ]]; then')
        swap_end = miner_start.index('cleanup_legacy_log_tails', swap_start)
        swap_block = miner_start[swap_start:swap_end]
        self.assertGreaterEqual(swap_block.count('stop_sgminer'), 3,
                                'miner-start.sh must stop sgminer on FW_SWAP_PENDING and --check-required holds')

    def test_round31_prewrite_custom_clock_reset_strict_markers_and_clock_rules_manual_verify(self):
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):
                           SOURCE.index('\nfw_fsync_file() {')]
        v2_md5 = 'f3970aba479665c8677b75135eb2698b'
        v1_md5 = '18babe0c4c67d9146e230f9dc423f2f2'
        stock_md5 = 'd5f844be2952fd713717a71a67e2be61'

        def run_prewrite_case(setup_fn, flash_op='revert', expect_md5=stock_md5):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'etc').mkdir()
                (root / 'run').mkdir()
                (root / 'state').mkdir()
                (root / 'ENCODER_READY').write_text('ready\n')
                (root / 'etc/scripta.conf').write_text(json.dumps({'userAdjustableClocks': True}))
                (root / 'etc/miner.options.json').write_text(json.dumps([
                    {'key': 'api-port', 'value': '4028'},
                    {'key': 'baikal-options', 'value': '400:40:55'},
                    {'key': 'baikal-experimental-clock-index', 'value': True},
                    {'key': 'baikal-board-clock-index', 'value': '24:26:28'},
                ]))
                (root / 'etc/clock-rules.json').write_text(json.dumps({
                    'version': 1,
                    'categories': {'cat-blc': 26},
                    'pools': {'pool-sia': 28},
                    'base_indices': [24, 26, 28],
                    'base_experimental': True,
                }))
                setup_fn(root)
                fake = root / 'fake-python'
                fake.write_text('#!/bin/sh\nexit 3\n')
                fake.chmod(0o700)
                shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() {
    cp "$SCRIPTA_CONF" "$FIXTURE/conf-at-restart.json"
    cp "$ETC/miner.options.json" "$FIXTURE/opts-at-restart.json"
    cp "$ETC/clock-rules.json" "$FIXTURE/rules-at-restart.json"
    touch "$FIXTURE/restart-called"
    return 0
}
fw_stop_miner() { touch "$FIXTURE/stop-called"; return ${SIM_STOP_RC:-0}; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + f'\nfw_run_flash_job {flash_op} unused {expect_md5} test\n'
                proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                      env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                      capture_output=True, timeout=5)
                return {
                    'rc': proc.returncode,
                    'stderr': proc.stderr,
                    'restarted': (root / 'restart-called').exists(),
                    'swap_pending': (root / 'state/hardware-swap.pending').exists(),
                    'conf_at_restart': json.loads((root / 'conf-at-restart.json').read_text()) if (root / 'conf-at-restart.json').exists() else None,
                    'opts_at_restart': json.loads((root / 'opts-at-restart.json').read_text()) if (root / 'opts-at-restart.json').exists() else None,
                    'rules_at_restart': json.loads((root / 'rules-at-restart.json').read_text()) if (root / 'rules-at-restart.json').exists() else None,
                }

        # 1) Custom V2 with active experimental indices + pre-write failure (rc=3) MUST clear
        # experimental options, reset clock-rules base, and turn userAdjustableClocks=False BEFORE restart.
        def setup_valid_v2(root):
            (root / 'ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n')
            (root / 'multi-ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n')
            (root / 'state/result.json').write_text(json.dumps({
                'ok': True, 'identity': 'CUSTOM V2', 'chip_md5': v2_md5, 'adjustable_clocks': True, 'reason': 'firstboot',
            }))
            (root / 'run/bkb-boot-check.done').write_text(json.dumps({'done': True, 'ok': True}))

        res_h1 = run_prewrite_case(setup_valid_v2)
        self.assertEqual(res_h1['rc'], 3, res_h1['stderr'])
        self.assertTrue(res_h1['restarted'])
        self.assertIs(res_h1['conf_at_restart']['userAdjustableClocks'], False,
                      'pre-write failure must disable userAdjustableClocks BEFORE restarting sgminer')
        opt_keys = [o['key'] for o in res_h1['opts_at_restart']]
        self.assertNotIn('baikal-experimental-clock-index', opt_keys)
        self.assertNotIn('baikal-board-clock-index', opt_keys)
        self.assertEqual(res_h1['rules_at_restart']['base_indices'], [30, 30, 30])
        self.assertIs(res_h1['rules_at_restart']['base_experimental'], False)
        self.assertEqual(res_h1['rules_at_restart']['categories'], {'cat-blc': 26})
        self.assertEqual(res_h1['rules_at_restart']['pools'], {'pool-sia': 28})

        # 2) invalid/contradictory custom markers coexisting with obsolete Stock result.json
        # MUST NEVER fall back to Stock or release the transition hold.
        h2_cases = [
            ('unrecognized_custom_with_stock_result', lambda r: (
                (r / 'ready').write_text('bridge_firmware=CUSTOM V1\nchip_md5=deadbeefdeadbeefdeadbeefdeadbeef\n'),
                (r / 'state/result.json').write_text(json.dumps({'ok': True, 'identity': 'STOCK', 'chip_md5': stock_md5})),
            )),
            ('mismatched_label_and_digest', lambda r: (
                (r / 'ready').write_text(f'bridge_firmware=CUSTOM V1\nchip_md5={v2_md5}\n'),
                (r / 'multi-ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n'),
            )),
            ('v2_digest_missing_multi_marker', lambda r: (
                (r / 'ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n'),
            )),
            ('v1_with_stray_v2_marker', lambda r: (
                (r / 'ready').write_text(f'bridge_firmware=CUSTOM V1\nchip_md5={v1_md5}\n'),
                (r / 'multi-ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n'),
            )),
            ('v1_with_leftover_v11_marker', lambda r: (
                (r / 'ready').write_text(f'bridge_firmware=CUSTOM V1\nchip_md5={v1_md5}\n'),
                (r / 'old-ready').write_text(f'bridge_firmware=CUSTOM V1\nchip_md5={v1_md5}\n'),
            )),
        ]
        for label, setup_fn in h2_cases:
            with self.subTest(case=label):
                res_h2 = run_prewrite_case(setup_fn, flash_op='flash-custom', expect_md5=v1_md5)
                self.assertEqual(res_h2['rc'], 3, res_h2['stderr'])
                self.assertTrue(res_h2['swap_pending'], f'{label}: must retain hardware-swap.pending')
                self.assertFalse(res_h2['restarted'], f'{label}: must not restart unverified')

        # 3) manual Verify after failed/deferred swap (reset_failed=True in result.json,
        # even WITHOUT hardware-swap.pending and with matching V2 digest) MUST reset clock-rules.json
        # base_indices/base_experimental while preserving intentional category and pool rules.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'state').mkdir()
            sim_bytes = b'v2-manual-verify-clock-rules-reset'
            sim_md5 = __import__('hashlib').md5(sim_bytes).hexdigest()
            (root / 'ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={sim_md5}\n')
            (root / 'multi-ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={sim_md5}\n')
            (root / 'state/result.json').write_text(json.dumps({
                'ok': False, 'reason': 'hardware_swap', 'reset_failed': True,
            }))
            (root / 'etc/clock-rules.json').write_text(json.dumps({
                'version': 1,
                'categories': {'cat-blc': 25},
                'pools': {'pool-dcr': 27},
                'base_indices': [22, 24, 26],
                'base_experimental': True,
            }))
            proc = self._run_verify_fixture(temp, sim_bytes, {'SIM_V2_MD5': sim_md5})
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            rules_after = json.loads((root / 'etc/clock-rules.json').read_text())
            self.assertEqual(rules_after['base_indices'], [30, 30, 30],
                             'manual Verify must reset clock-rules base_indices after deferred/failed swap')
            self.assertIs(rules_after['base_experimental'], False)
            self.assertEqual(rules_after['categories'], {'cat-blc': 25})
            self.assertEqual(rules_after['pools'], {'pool-dcr': 27})

    def test_round32_early_reject_rc8_stop_dup_markers_and_unresolved_binding(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('rt', ROOT / 'overlay/opt/scripta/bin/build-miner-runtime.py')
        rt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rt)
        v2_md5 = 'f3970aba479665c8677b75135eb2698b'
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):
                           SOURCE.index('\nfw_fsync_file() {')]

        # 1) duplicate chip_md5 or bridge_firmware lines rejected in BOTH build-miner-runtime.py and bkb-firmware.sh
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            m = root / 'ready'
            m.write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\nchip_md5=deadbeefdeadbeefdeadbeefdeadbeef\n')
            self.assertIsNone(rt._read_verified_marker_digest(str(m), rt.BKB_CLOCK_IMAGES),
                              'build-miner-runtime.py must reject duplicate chip_md5 lines')
            m.write_text(f'bridge_firmware=CUSTOM V1\nbridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n')
            self.assertIsNone(rt._read_verified_marker_digest(str(m), rt.BKB_CLOCK_IMAGES),
                              'build-miner-runtime.py must reject duplicate bridge_firmware lines')
            m2 = root / 'multi-ready'
            m2.write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n')
            sh = f'''set -u
FW="{temp}"
RUNDIR="{temp}"
RECOVERY_DIR="{temp}"
BRIDGE_GLOBAL_READY="{m}"
BRIDGE_MULTI_ALGO_READY="{m2}"
BRIDGE_GLOBAL_OLD_READY="{temp}/old-ready"
HELPER_PY="{sys.executable}"
''' + CLEAR_CAPABILITY + '\nfw_read_verified_marker_digest\n'
            proc = subprocess.run(['/bin/sh'], input=sh, text=True, capture_output=True, timeout=5)
            self.assertEqual(proc.stdout.strip(), '',
                             'bkb-firmware.sh fw_read_verified_marker_digest must reject duplicate fields')

        # 2) manual Verify with SAME V2 digest STILL resets clock-rules.json base when
        # result.json is absent (unverified custom markers) OR saved controller_id has no current HW ID.
        for case_name, write_res in (
            ('missing_result_with_custom_markers', lambda r: None),
            ('saved_cid_without_current_cid', lambda r: (r / 'state/result.json').write_text(json.dumps({
                'ok': True, 'identity': 'CUSTOM V2', 'chip_md5': v2_md5, 'controller_id': '02c00081c85a1234',
            }))),
        ):
            with self.subTest(case=case_name), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'etc').mkdir()
                (root / 'state').mkdir()
                sim_bytes = b'v2-unresolved-binding-verify'
                sim_md5 = __import__('hashlib').md5(sim_bytes).hexdigest()
                (root / 'ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={sim_md5}\n')
                (root / 'multi-ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={sim_md5}\n')
                write_res(root)
                (root / 'etc/clock-rules.json').write_text(json.dumps({
                    'version': 1, 'categories': {'c': 25}, 'pools': {},
                    'base_indices': [22, 24, 26], 'base_experimental': True,
                }))
                proc = self._run_verify_fixture(temp, sim_bytes, {'SIM_V2_MD5': sim_md5})
                self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                rules = json.loads((root / 'etc/clock-rules.json').read_text())
                self.assertEqual(rules['base_indices'], [30, 30, 30], f'{case_name}: must reset clock-rules base')
                self.assertIs(rules['base_experimental'], False)
                self.assertEqual(rules['categories'], {'c': 25})

        # 3) pre-write rc=8 with held reconciliation failure calls fw_stop_miner, and
        # early validation rejections in run-job emit no_state_change=1.
        self.assertIn('no_state_change=1', SOURCE[SOURCE.index('run-job)'):])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'etc').mkdir()
            (root / 'run').mkdir()
            (root / 'state').mkdir()
            (root / 'ENCODER_READY').write_text('ready\n')
            (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
            (root / 'etc/miner.options.json').write_text('[{"key":"api-port","value":"4028"}]')
            (root / 'ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n')
            (root / 'multi-ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n')
            (root / 'state/hardware-swap.pending').write_text('pre-existing swap\n')
            fake = root / 'fake-python'
            fake.write_text('#!/bin/sh\nexit 8\n')
            fake.chmod(0o700)
            shell = '''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5=d5f844be2952fd713717a71a67e2be61
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5=f3970aba479665c8677b75135eb2698b
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() { echo "$1" >> phases; }
fw_emergency_hold_active() { test -e "$EMERGENCY_HOLD"; }
fw_write_pid() { printf '%s\\n' "$1" > "$PIDFILE"; }
fw_fsync_file() { return 0; }
fw_fsync_dir() { return 0; }
fw_mark_recovery_required() { : > "$RECOVERY_REQUIRED"; }
fw_clear_recovery_required() { rm -f "$RECOVERY_REQUIRED"; }
fwprog_note() { echo "$*" >> "$PROG"; }
fw_restart_miner() { touch "$FIXTURE/restart-called"; return 0; }
fw_stop_miner() { touch "$FIXTURE/stop-called"; return ${SIM_STOP_RC:-0}; }
fw_result_write() { printf '%s\\n' "$1" "$2" "$3" "${7:-}" "${8:-}" > result; }
fw_job_finish() { touch finished; }
fw_job_recovery_hold() { touch recovery-held; }
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + '\nfw_run_flash_job revert unused "$STOCK_MD5" stock\n'
            proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                  env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                  capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, 8, proc.stderr + proc.stdout)
            self.assertTrue((root / 'stop-called').exists(),
                            'rc=8 held outcome must explicitly stop sgminer (since dfu_flash rc=8 exits before stop_miner)')
            self.assertFalse((root / 'restart-called').exists())

    def test_round33_stop_miner_on_holds_and_restart_fail_swap_dirsync_and_emergency_digest(self):
        # MEDIUM-1, LOW-1 behavioral regression coverage.
        marker_fn = SOURCE[SOURCE.index('fw_mark_bridge_global_ready() {'):
                           SOURCE.index('\nfw_fsync_file() {')]
        rec_hold_fn = SOURCE[SOURCE.index('fw_job_recovery_hold() {'):SOURCE.index('\nfw_start_job() {')]
        stock_md5 = 'd5f844be2952fd713717a71a67e2be61'
        v2_md5 = 'f3970aba479665c8677b75135eb2698b'

        # 1) fw_read_verified_marker_digest must return empty during an active emergency hold
        # even when a valid Stock result.json + bkb-boot-check.done exists.
        for em_case in ('emergency_file', 'phase_hold_failed', 'pre_emergency_env'):
            with self.subTest(em_case=em_case), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'run').mkdir()
                (root / 'state').mkdir()
                (root / 'state/result.json').write_text(json.dumps({
                    'ok': True, 'identity': 'STOCK', 'chip_md5': stock_md5,
                }))
                (root / 'run/bkb-boot-check.done').write_text(json.dumps({'done': True, 'ok': True}))
                if em_case == 'emergency_file':
                    (root / 'run/bkb-firmware-emergency-hold').write_text('hold_failed=1\n')
                elif em_case == 'phase_hold_failed':
                    (root / 'run/bkb-firmware-phase').write_text('hold-failed\n')
                pre_env = 'BKB_PRE_EMERGENCY=1 ' if em_case == 'pre_emergency_env' else ''
                sh = f'''set -u
FW="{temp}"
RUNDIR="{temp}/run"
RECOVERY_DIR="{temp}/state"
PHASE="{temp}/run/bkb-firmware-phase"
EMERGENCY_HOLD="{temp}/run/bkb-firmware-emergency-hold"
BRIDGE_GLOBAL_READY="{temp}/ready"
BRIDGE_MULTI_ALGO_READY="{temp}/multi-ready"
BRIDGE_GLOBAL_OLD_READY="{temp}/old-ready"
FIRSTBOOT_RESULT="{temp}/state/result.json"
BOOT_DONE="{temp}/run/bkb-boot-check.done"
HELPER_PY="{sys.executable}"
''' + CLEAR_CAPABILITY + f'\n{pre_env}fw_read_verified_marker_digest\n'
                proc = subprocess.run(['/bin/sh'], input=sh, text=True, capture_output=True, timeout=5)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout.strip(), '',
                                 f'{em_case}: cached Stock identity must not be returned while emergency hold is active')

        # 2) post-readback recovery hold, post-readback exit-dfu hold, verified-flash restart failure,
        # verify cancel rc=131, and direct fw_job_recovery_hold/fw_hold_stopped_or_fail_closed all call fw_stop_miner.
        # 2a) Verify cancel rc=131 AND verify restart failures with unconfirmed stop escalate to hold
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc = self._run_verify_fixture(temp, b'', fake_dfu_body='#!/bin/sh\nexit 131\n')
            self.assertEqual(proc.returncode, 131, proc.stderr + proc.stdout)
            self.assertTrue((root / 'stop-called').exists(), 'verify cancel rc=131 must call fw_stop_miner')
            self.assertTrue((root / 'state/hardware-swap.pending').exists(), 'verify cancel rc=131 must hold stopped')

        # Verify verified-sync restart failure + unconfirmed stop escalates to hardware-swap.pending hold
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sim_stock = b'verify-unconfirmed-stop-stock'
            sim_stock_md5 = __import__('hashlib').md5(sim_stock).hexdigest()
            proc = self._run_verify_fixture(temp, sim_stock, extra_env={'SIM_STOCK_MD5': sim_stock_md5},
                                            restart_rc=1, stop_rc=1)
            self.assertEqual(proc.returncode, 6, proc.stderr + proc.stdout)
            self.assertTrue((root / 'stop-called').exists())
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'verify restart failure with unconfirmed stop must retain hold')
            self.assertIn('shutdown could not be confirmed', (root / 'result').read_text())

        # Verify chip-read failure + restart failure + unconfirmed stop escalates to hardware-swap.pending hold
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc = self._run_verify_fixture(temp, b'', fake_dfu_body='#!/bin/sh\nexit 3\n',
                                            restart_rc=1, stop_rc=1)
            self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)
            self.assertTrue((root / 'stop-called').exists())
            self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                            'verify read-fail restart failure with unconfirmed stop must retain hold')
            self.assertIn('shutdown could not be confirmed', (root / 'result').read_text())

        # 2b) Verified-flash restart failure (both confirmed stop AND unconfirmed stop),
        # post-readback recovery hold, and post-readback exit-dfu hold — use real fw_job_finish
        # and assert exact exit code, full phase sequence, result message, hold state, and stop outcome.
        finish_fn = SOURCE[SOURCE.index('fw_job_finish() {'):SOURCE.index('\nfw_job_recovery_hold() {')]
        for mode in ('restart_fail', 'restart_fail_stop_unconfirmed', 'clock_reset_fail', 'exit_dfu_fail'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'etc').mkdir(); (root / 'run').mkdir(); (root / 'state').mkdir()
                (root / 'ENCODER_READY').write_text('ready\n')
                (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": false}')
                (root / 'etc/miner.options.json').write_text('[{"key":"api-port","value":"4028"}]')
                fake = root / 'fake-python'
                fake.write_text('#!/bin/sh\n'
                                'for arg in "$@"; do if [ "$arg" = "exit-dfu" ]; then exit 0; fi; done\n'
                                f'echo "FLASH VERIFIED (awaiting host reconciliation): md5 {v2_md5}"\nexit 0\n')
                fake.chmod(0o700)
                override = ''
                if mode == 'clock_reset_fail':
                    override = 'fw_clear_experimental_clock_options() { return 1; }\n'
                elif mode == 'exit_dfu_fail':
                    override = 'fw_exit_dfu() { return 1; }\n'
                restart_rc = 1 if mode.startswith('restart_fail') else 0
                stop_rc = 1 if mode == 'restart_fail_stop_unconfirmed' else 0
                shell = f'''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
PHASE="$RUNDIR/phase"
ABORT="$RUNDIR/abort"
VERIFY_CLEANUP="$RUNDIR/cleanup"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$FIXTURE/fake-python"
DFU=unused
STOCK_MD5={stock_md5}
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5={v2_md5}
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() {{ echo "$1" >> phases; }}
fw_emergency_hold_active() {{ test -e "$EMERGENCY_HOLD"; }}
fw_write_pid() {{ printf '%s\\n' "$1" > "$PIDFILE"; }}
fw_fsync_file() {{ return 0; }}
fw_fsync_dir() {{ return 0; }}
fw_mark_recovery_required() {{ : > "$RECOVERY_REQUIRED"; }}
fw_clear_recovery_required() {{ rm -f "$RECOVERY_REQUIRED"; }}
fwprog_note() {{ echo "$*" >> "$PROG"; }}
fw_restart_miner() {{ touch "$FIXTURE/restart-called"; return {restart_rc}; }}
fw_stop_miner() {{ touch "$FIXTURE/stop-called"; return {stop_rc}; }}
fw_result_write() {{ printf '%s\\n' "$1" "$2" "$3" "${{7:-}}" "${{8:-}}" > result; }}
''' + finish_fn + '\n' + marker_fn + '\n' + CLEAR_CAPABILITY + '\n' + rec_hold_fn + '\n' + override + 'fw_bridge_app_mode() { return 0; }\n' + JOB + f'\nfw_run_flash_job flash-custom-v2 unused "{v2_md5}" custom-v2\n'
                proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                      env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                      capture_output=True, timeout=5)
                self.assertEqual(proc.returncode, 1, f'{mode}: expected rc=1, stderr={proc.stderr}')
                self.assertTrue((root / 'stop-called').exists(), f'{mode}: must call fw_stop_miner')
                res_lines = (root / 'result').read_text().splitlines()
                phases = (root / 'phases').read_text().splitlines()
                if mode == 'restart_fail':
                    self.assertEqual(phases, ['flash', 'restart', 'done'])
                    self.assertEqual(res_lines[3], 'custom-v2 miner restart failed')
                    self.assertFalse((root / 'pid').exists())
                    self.assertFalse((root / 'state/hardware-swap.pending').exists())
                elif mode == 'restart_fail_stop_unconfirmed':
                    self.assertEqual(phases, ['flash', 'restart', 'done'])
                    self.assertEqual(res_lines[3], 'custom-v2 miner restart failed and shutdown could not be confirmed')
                    self.assertFalse((root / 'pid').exists())
                    self.assertTrue((root / 'state/hardware-swap.pending').exists(),
                                    'unconfirmed shutdown after restart failure must retain stopped-state hold')
                elif mode == 'clock_reset_fail':
                    self.assertEqual(phases, ['flash', 'recovery-required'])
                    self.assertEqual(res_lines[3], 'custom-v2 experimental clock reset failed')
                    self.assertFalse((root / 'pid').exists())
                    self.assertTrue((root / 'state/recovery-required').exists())
                    self.assertFalse((root / 'restart-called').exists())
                elif mode == 'exit_dfu_fail':
                    self.assertEqual(phases, ['flash', 'done'])
                    self.assertEqual(res_lines[3], 'custom-v2 bridge exit DFU failed')
                    self.assertFalse((root / 'pid').exists())
                    self.assertTrue((root / 'state/hardware-swap.pending').exists())
                    self.assertFalse((root / 'restart-called').exists())

        # 2c) real fw_stop_miner() must require explicit pgrep rc=1 (absent)
        # and MUST return failure on pgrep rc=127 (missing binary) or rc=0 (process surviving).
        stop_fn = SOURCE[SOURCE.index('fw_stop_miner() {'):SOURCE.index('\nfw_job_finish() {')]
        for pgrep_rc, want_rc in ((1, 0), (127, 1), (2, 1), (0, 1)):
            with self.subTest(pgrep_rc=pgrep_rc):
                sh = f'''set -u
screen() {{ return 0; }}
pkill() {{ return 0; }}
sleep() {{ return 0; }}
pgrep() {{ return {pgrep_rc}; }}
''' + stop_fn + '\nfw_stop_miner\n'
                proc = subprocess.run(['/bin/sh'], input=sh, text=True, capture_output=True, timeout=5)
                self.assertEqual(proc.returncode, want_rc, f'fw_stop_miner with pgrep rc={pgrep_rc}')

        # 2d) dfu_flash.py sgminer_absent() requires pgrep rc==1 and
        # every DFU entry path (backup, verify, flash, forcedfu) aborts before enter_dfu()
        # when stop_miner() returns False.
        dfu_src = (ROOT / 'overlay/opt/scripta/firmware/dfu_flash.py').read_text()
        self.assertIn("return quiet_call(['pgrep', '-f', '/opt/scripta/bin/sgminer']) == 1", dfu_src)
        self.assertIn('if not stop_miner():', dfu_src)
        # Verify all 4 DFU callers gate enter_dfu() on stop_miner() using Python 2/3-safe AST/slice checks
        for fn_name in ('def do_backup(', 'def do_verify(', 'def do_flash(', "if mode == 'forcedfu':"):
            idx = dfu_src.index(fn_name)
            snippet = dfu_src[idx:idx + 2000]
            self.assertIn('if not stop_miner():', snippet, f'{fn_name} must check stop_miner() before enter_dfu()')
            self.assertLess(snippet.index('if not stop_miner():'), snippet.index('enter_dfu('),
                            f'{fn_name} must gate enter_dfu() behind stop_miner()')

        # 2e) developer CLI bkb-flash.sh must coordinate on POOL_LOCK in both
        # wait_job() and guarded_read(), acquire POOL_LOCK -> LAUNCH_LOCK -> START_LOCK in global DAG
        # order, register EXIT + immediate-exit signal traps BEFORE publishing pid/lock, and release
        # all lock fds (9, 7, 6) before invoking dfu_flash.py or start-job.
        cli_flash = (ROOT / 'firmware-custom/flash/bkb-flash.sh').read_text()
        wj_start = cli_flash.index('wait_job()')
        wj_body = cli_flash[wj_start:wj_start + 600]
        self.assertIn('exec 6>>/run/blakestream/pool-settings.lock', wj_body)
        self.assertIn('flock -n 6', wj_body)
        self.assertIn("'$WRAPPER' start-job '$job' 6>&-", wj_body)
        self.assertLess(wj_body.index('flock -n 6'), wj_body.index('start-job'))
        self.assertLess(wj_body.index('start-job'), wj_body.index('exec 6>&-'))

        gr_start = cli_flash.index('guarded_read()')
        gr_body = cli_flash[gr_start:gr_start + 1500]
        self.assertIn('exec 6>>/run/blakestream/pool-settings.lock', gr_body)
        self.assertIn('exec 7>>/var/run/blakestream-miner-restart.lock', gr_body)
        self.assertIn('flock -n 6', gr_body)
        self.assertIn('flock -n 7', gr_body)
        self.assertIn('flock -n 9', gr_body)
        self.assertLess(gr_body.index('flock -n 6'), gr_body.index('flock -n 7'))
        self.assertLess(gr_body.index('flock -n 7'), gr_body.index('flock -n 9'))
        self.assertIn('trap cleanup_guard EXIT', gr_body)
        self.assertIn("trap 'exit 129' HUP", gr_body)
        self.assertIn("trap 'exit 130' INT", gr_body)
        self.assertIn("trap 'exit 143' TERM", gr_body)
        pub_pos = gr_body.index("echo \\$\\$ > '$RUNDIR/bkb-firmware.pid'")
        self.assertLess(gr_body.index('trap cleanup_guard EXIT'), pub_pos)
        self.assertLess(gr_body.index("trap 'exit 129' HUP"), pub_pos)
        self.assertLess(gr_body.index("trap 'exit 130' INT"), pub_pos)
        self.assertLess(gr_body.index("trap 'exit 143' TERM"), pub_pos)
        self.assertLess(gr_body.index('exec 9>&-'), gr_body.index('dfu_flash.py'))
        self.assertLess(gr_body.index('exec 7>&-'), gr_body.index('dfu_flash.py'))
        self.assertLess(gr_body.index('exec 6>&-'), gr_body.index('dfu_flash.py'))
        # Behavioral verification executing the EXACT extracted production trap block from bkb-flash.sh
        trap_start = gr_body.index('cleanup_guard()')
        trap_end = gr_body.index('chown root:www-data', trap_start)
        prod_trap_block = gr_body[trap_start:trap_end]
        for sig_name, want_rc in (('TERM', 143), ('HUP', 129), ('INT', 130)):
            with self.subTest(signal=sig_name), tempfile.TemporaryDirectory() as sig_tmp:
                rendered = (prod_trap_block
                            .replace("'$RUNDIR/bkb-firmware.lock'", f"'{sig_tmp}/bkb-firmware.lock'")
                            .replace("'$RUNDIR/bkb-firmware.pid'", f"'{sig_tmp}/bkb-firmware.pid'")
                            .replace('\\$\\$', '$$'))
                sig_sh = f'''set -eu
{rendered}
kill -{sig_name} $$
: > '{sig_tmp}/ran-after-signal'
'''
                sig_proc = subprocess.run(['/bin/sh'], input=sig_sh, text=True, capture_output=True, timeout=5)
                self.assertEqual(sig_proc.returncode, want_rc, (sig_name, sig_proc.stderr))
                self.assertFalse((Path(sig_tmp) / 'bkb-firmware.lock').exists())
                self.assertFalse((Path(sig_tmp) / 'bkb-firmware.pid').exists())
                self.assertFalse((Path(sig_tmp) / 'ran-after-signal').exists(),
                                 f'trapped {sig_name} must exit immediately instead of continuing without guards')

        # 2f) prepare-runtime-dir.sh inspect_runtime_entry(), sanitize_root_file(), and
        #     sanitize_shared_lock_file() must abort on failed or malformed stat output without
        #     unlinking or splitting active coordination locks.
        prep_src = (ROOT / 'overlay/opt/scripta/bin/prepare-runtime-dir.sh').read_text()
        sf_start = prep_src.index('inspect_runtime_entry() {')
        sf_end = prep_src.index('\nvalidate_critical_root_file() {', sf_start)
        sf_fns = prep_src[sf_start:sf_end]
        bad_stat_cases = [
            ('nonzero_empty', 'return 1'),
            ('nonzero_eio', "echo 'stat: Input/output error' >&2; return 1"),
            ('malformed_empty', "printf ''"),
            ('malformed_colon', "printf ':'"),
            ('malformed_uid_only', "printf '0:'"),
            ('malformed_missing_nlink', "printf 'regular file|0|'"),
            ('malformed_missing_uid', "printf 'regular file||1'"),
            ('malformed_extra_field', "printf 'regular file|0|1|2'"),
            ('malformed_non_numeric', "printf 'regular file|root|1'"),
            ('malformed_unknown_type', "printf 'mystery|0|1'"),
        ]
        for fn_name in ('sanitize_shared_lock_file', 'sanitize_root_file'):
            for case_label, stat_body in bad_stat_cases:
                with self.subTest(fn=fn_name, case=case_label), tempfile.TemporaryDirectory() as lk_tmp:
                    lk_path = Path(lk_tmp, 'coord.lock')
                    lk_path.write_text('lock-sentinel')
                    before_ino = lk_path.stat().st_ino
                    lk_sh = f'''set -eu
stat() {{ {stat_body}; }}
chown() {{ return 0; }}
chmod() {{ return 0; }}
{sf_fns}
{fn_name} '{lk_path}' root:www-data 0660
'''
                    lk_proc = subprocess.run(['/bin/sh'], input=lk_sh, text=True, capture_output=True, timeout=5)
                    self.assertNotEqual(lk_proc.returncode, 0, f'{fn_name} {case_label} must abort preparation')
                    self.assertTrue(lk_path.exists(), f'{fn_name} {case_label} must not unlink existing lock')
                    self.assertEqual(lk_path.stat().st_ino, before_ino, f'{fn_name} {case_label} must preserve lock inode')

        # 3) fw_mark_swap_pending dir-sync failure after mv:
        # - When rollback unlink + dir-sync succeeds, marker is removed and no_state_change=1 is emitted.
        # - When rollback dir-sync also fails, no_state_change=1 is NOT emitted, fw_stop_miner runs, and hold escalates.
        for rb_case in ('transient_dirsync_clean_rollback', 'persistent_dirsync_fail_hold'):
            with self.subTest(rb_case=rb_case), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'etc').mkdir(); (root / 'run').mkdir(); (root / 'state').mkdir()
                (root / 'etc/scripta.conf').write_text('{"userAdjustableClocks": true}')
                (root / 'etc/miner.options.json').write_text('[{"key":"api-port","value":"4028"}]')
                (root / 'ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n')
                (root / 'multi-ready').write_text(f'bridge_firmware=CUSTOM V2\nchip_md5={v2_md5}\n')
                (root / 'state/result.json').write_text(json.dumps({
                    'ok': True, 'identity': 'CUSTOM V2', 'chip_md5': v2_md5,
                }))
                (root / 'run/bkb-boot-check.done').write_text(json.dumps({'done': True, 'ok': True}))
                if rb_case == 'transient_dirsync_clean_rollback':
                    fsync_stub = 'fw_fsync_dir() { if [ ! -e "$FIXTURE/fsync-once" ]; then : > "$FIXTURE/fsync-once"; return 1; fi; return 0; }'
                else:
                    fsync_stub = 'fw_fsync_dir() { return 1; }'
                shell = f'''set -u
cd "$FIXTURE"
FW="$FIXTURE"
RUNDIR="$FIXTURE/run"
ETC="$FIXTURE/etc"
IDENTITY="$FIXTURE/etc/bkb-firmware-identity.json"
SCRIPTA_CONF="$FIXTURE/etc/scripta.conf"
POOL_SETTINGS_LOCK="$FIXTURE/pool-settings.lock"
PROG="$FIXTURE/progress"
PIDFILE="$FIXTURE/pid"
LOCK="$RUNDIR/lock"
PHASE="$RUNDIR/phase"
ABORT="$RUNDIR/abort"
VERIFY_CLEANUP="$RUNDIR/cleanup"
EMERGENCY_HOLD="$RUNDIR/emergency-hold"
RECOVERY_DIR="$FIXTURE/state"
RECOVERY_REQUIRED="$FIXTURE/state/recovery-required"
SWAP_PENDING="$FIXTURE/state/hardware-swap.pending"
FIRSTBOOT_RESULT="$FIXTURE/state/result.json"
BOOT_DONE="$FIXTURE/run/bkb-boot-check.done"
BRIDGE_GLOBAL_READY="$FIXTURE/ready"
BRIDGE_GLOBAL_OLD_READY="$FIXTURE/old-ready"
BRIDGE_MULTI_ALGO_READY="$FIXTURE/multi-ready"
HELPER_PY="$TEST_PYTHON"
PY="$TEST_PYTHON"
DFU=unused
STOCK_MD5={stock_md5}
CUSTOM_MD5=18babe0c4c67d9146e230f9dc423f2f2
CUSTOM_V2_MD5={v2_md5}
CUSTOM_V2_DEV_MD5=baaa6c44cafaa87ebbf0ebc34804fb2b
fw_set_phase() {{ echo "$1" >> phases; }}
fw_emergency_hold_active() {{ test -e "$EMERGENCY_HOLD"; }}
fw_write_pid() {{ printf '%s\\n' "$1" > "$PIDFILE"; }}
fw_fsync_file() {{ return 0; }}
{fsync_stub}
fw_mark_recovery_required() {{ return 1; }}
fw_clear_recovery_required() {{ rm -f "$RECOVERY_REQUIRED"; }}
fwprog_note() {{ echo "$*" >> "$PROG"; }}
fw_restart_miner() {{ touch "$FIXTURE/restart-called"; return 0; }}
fw_stop_miner() {{ touch "$FIXTURE/stop-called"; return 0; }}
fw_result_write() {{ printf '%s\\n' "$1" "$2" "$3" "${{7:-}}" "${{8:-}}" > result; }}
fw_job_finish() {{ touch finished; }}
''' + marker_fn + '\n' + CLEAR_CAPABILITY + '\n' + rec_hold_fn + '\nfw_bridge_app_mode() { return 0; }\n' + JOB + f'\nfw_run_flash_job revert unused "{stock_md5}" stock\n'
                proc = subprocess.run(['/bin/sh'], input=shell, text=True,
                                      env=dict(os.environ, FIXTURE=temp, TEST_PYTHON=sys.executable),
                                      capture_output=True, timeout=5)
                self.assertEqual(proc.returncode, 1, proc.stderr + proc.stdout)
                res_text = (root / 'result').read_text()
                if rb_case == 'transient_dirsync_clean_rollback':
                    self.assertFalse((root / 'state/hardware-swap.pending').exists(),
                                     'transient dir-sync failure must remove newly published swap marker before claiming no_state_change=1')
                    self.assertIn('no_state_change=1', res_text)
                    self.assertFalse((root / 'stop-called').exists())
                else:
                    self.assertNotIn('no_state_change=1', res_text,
                                     'unconfirmed rollback dir-sync must NOT emit no_state_change=1')
                    self.assertTrue((root / 'stop-called').exists(),
                                    'unconfirmed rollback dir-sync must stop miner and establish hold')
                    self.assertTrue((root / 'run/emergency-hold').exists(),
                                    'unconfirmed rollback dir-sync with failed durable holds must escalate to emergency hold')


if __name__ == '__main__':
    unittest.main()
