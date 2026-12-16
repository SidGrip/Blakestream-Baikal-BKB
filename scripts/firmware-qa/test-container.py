#!/usr/bin/env python3
"""Integration tests with real users, sudo, screen, HTTP and file-backed DFU."""
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import re
import shutil
import site
import stat
import subprocess
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

REPO = Path('/repo')
HERE = REPO / 'scripts/firmware-qa'
ETC = Path('/opt/scripta/etc')
FW = Path('/opt/scripta/firmware')
STATE = Path('/run/qa-hardware')
WEB_RUN = Path('/run/blakestream')
RUN = Path('/run/blakestream-firmware')
FIRSTBOOT_STATE = Path('/var/lib/blakestream-firstboot')
FIRSTBOOT_LOG = Path('/var/log/blakestream-firstboot')
WRAPPER = '/opt/scripta/bin/bkb-firmware.sh'
RESTART = '/opt/scripta/startup/miner-restart.sh'
STOCK = 'd5f844be2952fd713717a71a67e2be61'
CUSTOM = '18babe0c4c67d9146e230f9dc423f2f2'
CUSTOM_V2 = 'f3970aba479665c8677b75135eb2698b'
CUSTOM_V2_DEV = 'baaa6c44cafaa87ebbf0ebc34804fb2b'


def container_guard():
    marker = Path('/etc/bkb-firmware-qa-container')
    if (os.geteuid() != 0 or not Path('/.dockerenv').exists() or
            not marker.exists() or marker.read_text().strip() != 'bkb-firmware-qa-v1' or
            Path('/dev/bus/usb').exists()):
        raise SystemExit('Refusing: requires the isolated firmware QA container without USB devices')
    mounts = Path('/proc/mounts').read_text().splitlines()
    for path in ('/repo/scripts', '/repo/overlay'):
        if not any(row.split()[1] == path and 'ro' in row.split()[3].split(',') for row in mounts):
            raise SystemExit('Refusing: source must be mounted read-only at ' + path)
    if Path('/proc/1/cmdline').read_bytes().split(b'\0')[0].split(b'/')[-1] != b'docker-init':
        raise SystemExit('Refusing: requires Docker init in a private PID namespace')
    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
    allowed_caps = sum(1 << bit for bit in (0, 1, 3, 4, 5, 6, 7, 29))
    if int(status['CapBnd'].strip(), 16) & ~allowed_caps:
        raise SystemExit('Refusing: unexpected container capabilities')
    for row in mounts:
        source, target, kind, options = row.split()[:4]
        if target == '/tmp' and kind != 'tmpfs':
            raise SystemExit('Refusing: /tmp must not be a host bind mount')
        if target == '/sys' and 'ro' not in options.split(','):
            raise SystemExit('Refusing: sysfs must be read-only')
        if target == '/sbin/docker-init' and 'ro' not in options.split(','):
            raise SystemExit('Refusing: Docker init must be read-only')
        if target in ('/', '/tmp', '/repo/scripts', '/repo/overlay',
                      '/etc/hosts', '/etc/hostname', '/etc/resolv.conf', '/sbin/docker-init'):
            continue
        if not any(target == base or target.startswith(base + '/') for base in ('/proc', '/sys', '/dev')):
            raise SystemExit('Refusing: unexpected mount at ' + target)
    if set(p.name for p in Path('/sys/class/net').iterdir()) != {'lo'}:
        raise SystemExit('Refusing: container networking must be disabled')


def command(args, user=None, check=True, timeout=45):
    if user:
        args = ['runuser', '-u', user, '--'] + args
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            universal_newlines=True, timeout=timeout)
    if check and result.returncode:
        raise AssertionError('{0}: {1}'.format(args, result.stdout))
    return result


def put(path, value, uid=0, gid=0, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) if isinstance(value, (dict, list)) else value)
    os.chown(str(path), uid, gid)
    path.chmod(mode)


def digest(path):
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


class FirmwareContainerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        container_guard()
        shutil.copyfile(str(HERE / 'sitecustomize.py'), '/usr/lib/python2.7/sitecustomize.py')
        shutil.copyfile(str(HERE / 'sitecustomize.py'),
                        os.path.join(os.path.dirname(site.__file__), 'sitecustomize.py'))
        for name in ('lsusb', 'dfu-util'):
            target = Path('/usr/local/bin') / name
            shutil.copyfile(str(HERE / 'hardware.py'), str(target))
            target.chmod(0o755)
        put('/etc/sudoers', (REPO / 'overlay/etc/sudoers').read_text(), mode=0o440)
        for source in (REPO / 'overlay/etc/sudoers.d').iterdir():
            put('/etc/sudoers.d/' + source.name, source.read_text(), mode=0o440)
        command(['usermod', '-a', '-G', 'sudo', 'baikal'])
        if 'sudo' not in command(['id', '-Gn', 'baikal']).stdout.split():
            raise AssertionError('baikal must exercise password-required sudo membership')
        cls.screen_mode = stat.S_IMODE(os.stat('/usr/bin/screen').st_mode)
        cls.screen_uid = os.stat('/usr/bin/screen').st_uid
        cls.screen_gid = os.stat('/usr/bin/screen').st_gid
        print('Runtime: ' + command(['php', '-r', 'echo PHP_VERSION;']).stdout, flush=True)
        print(command(['/usr/bin/python', '--version']).stdout.strip(), flush=True)
        print(command(['screen', '--version'], check=False).stdout.strip(), flush=True)

    def setUp(self):
        self.http = None
        self.http_log = None
        self.addCleanup(self.cleanup)
        for directory in ('/opt/scripta', '/var/www', str(STATE), str(WEB_RUN), str(RUN),
                          str(FIRSTBOOT_STATE), str(FIRSTBOOT_LOG),
                          '/run/blakestream-miner', '/run/blakestream-control',
                          '/run/blakestream-security', '/run/blakestream-backup',
                          '/var/log/blakestream-miner', '/var/log/blakestream-security',
                          '/var/lib/blakestream-backups'):
            if os.path.exists(directory):
                shutil.rmtree(directory)
        shutil.copytree(str(REPO / 'overlay/opt/scripta'), '/opt/scripta')
        shutil.copytree(str(REPO / 'overlay/var/www'), '/var/www')
        command(['chown', '-R', 'root:root', '/opt/scripta'])
        for directory in ('/opt/scripta', '/opt/scripta/bin', '/opt/scripta/startup',
                          '/opt/scripta/firmware', '/opt/scripta/policy'):
            Path(directory).chmod(0o755)
        command(['chown', '-R', 'root:root', '/var/www'])
        for root, directories, files in os.walk('/var/www'):
            os.chmod(root, 0o755)
            for name in files:
                os.chmod(os.path.join(root, name), 0o644)
        for directory in (ETC, Path('/opt/scripta/var'), WEB_RUN):
            directory.mkdir(parents=True, exist_ok=True)
            os.chown(str(directory), 0, 33)
            directory.chmod(0o775)
        STATE.mkdir(mode=0o700)
        put(STATE / 'control.json', {})
        put(STATE / 'state.json', {'reads': 0, 'writes': 0, 'app_polls': 0})
        put(STATE / 'events.jsonl', '')
        put(STATE / 'miner-starts.jsonl', '')
        put(STATE / 'gpio.jsonl', '')
        put(STATE / 'sunxi_info', 'sunxi_chipid      : 02c00081c85a1234\n')
        put(Path('/tmp/qa-sunxi-info'), 'sunxi_chipid      : 02c00081c85a1234\n', 0, 33, 0o640)
        put(Path('/tmp/qa-php-prepend.php'),
            '<?php\nfunction bs_boot_read_controller_id($s = "/sys/class/sunxi_info/sys_info", $c = "/proc/cpuinfo") {\n'
            '  $p = ($s === "/sys/class/sunxi_info/sys_info" && is_readable("/tmp/qa-sunxi-info")) ? "/tmp/qa-sunxi-info" : $s;\n'
            '  foreach (array(array($p, "sunxi_chipid"), array($c, "serial")) as $src) {\n'
            '    if (!is_string($src[0]) || $src[0] === "" || is_link($src[0]) || !is_file($src[0]) || !is_readable($src[0])) continue;\n'
            '    $lines = @file($src[0], FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);\n'
            '    if (!is_array($lines)) continue;\n'
            '    foreach ($lines as $line) {\n'
            '      $pos = strpos($line, ":"); if ($pos === false) continue;\n'
            '      if (strtolower(trim(substr($line, 0, $pos))) !== $src[1]) continue;\n'
            '      $v = strtolower(trim(substr($line, $pos + 1)));\n'
            '      if (strlen($v) >= 8 && strlen($v) <= 64 && preg_match("/^[0-9a-f]+$/", $v) === 1 && preg_match("/^0+$/", $v) !== 1) return $v;\n'
            '    }\n'
            '  }\n'
            '  return null;\n'
            '}\n', 0, 33, 0o640)
        for pin in ('PA18', 'PA10'):
            put(STATE / 'gpio' / pin / 'cfg', '0')
            put(STATE / 'gpio' / pin / 'data', '1')
        shutil.copyfile(str(HERE / 'miner.py'), '/opt/scripta/bin/sgminer')
        Path('/opt/scripta/bin/sgminer').chmod(0o755)
        put(ETC / 'scripta.conf', {'userDev': True, 'userDevLogTarget': 'RAM',
                                'userAdjustableClocks': False}, 33, 33, 0o664)
        put(ETC / 'miner.options.json', [
            {'key': 'api-port', 'value': '4028'},
            {'key': 'baikal-options', 'value': '400:40:55'},
            {'key': 'baikal-clock-mode', 'value': 'individual'},
            {'key': 'baikal-experimental-clock-index', 'value': True},
            {'key': 'baikal-board-clock-index', 'value': '32:32:32'}], 33, 33, 0o664)
        put(ETC / 'saved-pools.json', {'categories': [{'name': 'QA', 'pools': [
            {'id': 'fixture', 'url': 'stratum+tcp://127.0.0.1:3333', 'user': 'fixture',
             'pass': 'x', 'algo': 'blake256r8'}]}]}, 33, 33, 0o664)
        put(ETC / 'board-assignments.json', dict((str(i), 'fixture') for i in range(3)), 33, 33, 0o664)
        self.password = os.urandom(16).hex() if hasattr(bytes, 'hex') else 'container-only-password'
        hashed = subprocess.check_output(['php', '-r',
            'echo password_hash(stream_get_contents(STDIN), PASSWORD_BCRYPT, array("cost" => 10));'],
            input=self.password.encode()).decode()
        put(ETC / 'uipasswd', 'scripta:' + hashed, 33, 33, 0o600)
        command(['/opt/scripta/bin/prepare-runtime-dir.sh'])
        miner_runtime = Path('/run/blakestream-miner')
        self.assertEqual((os.stat(str(RUN)).st_uid, os.stat(str(RUN)).st_gid,
                          stat.S_IMODE(os.stat(str(RUN)).st_mode)), (0, 33, 0o750))
        for name in ('scripta-runtime-miner.conf', 'scripta-runtime-poolmap.json'):
            path = miner_runtime / name
            if path.exists():
                path.unlink()
        self.seed_firmware('stock')
        command([RESTART, '--preflight'])
        command(['visudo', '-c'])
        self.assertEqual(digest(FW / 'stock.bin'), STOCK)
        self.assertEqual(digest(FW / 'custom.bin'), CUSTOM)
        self.assertEqual(digest(FW / 'custom-v2.bin'), CUSTOM_V2)
        self.assertFalse((FW / 'custom-v2-dev.bin').exists(), 'dev firmware must not be staged in shipped overlay')
        self.original_helpers = dict((path, Path(path).read_bytes()) for path in (
            WRAPPER, RESTART, '/opt/scripta/startup/miner-start.sh', str(FW / 'dfu_flash.py')))
        sessions = Path('/var/lib/php/sessions')
        sessions.mkdir(parents=True, exist_ok=True)
        sessions.chmod(0o1733)
        self.http_log = open('/tmp/qa-http.log', 'w+')
        self.http = subprocess.Popen(['runuser', '-u', 'www-data', '--', 'php',
            '-d', 'session.save_path=' + str(sessions), '-d', 'display_errors=0',
            '-d', 'auto_prepend_file=/tmp/qa-php-prepend.php',
            '-S', '127.0.0.1:8080', '-t', '/var/www'], stdout=self.http_log, stderr=self.http_log)
        deadline = time.monotonic() + 5
        while True:
            try:
                self.request('firmware_status', authenticated=False)
                break
            except urllib.error.URLError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        self.login()
        self.pool_bytes = (ETC / 'saved-pools.json').read_bytes()
        self.pass_bytes = (ETC / 'uipasswd').read_bytes()
        timings = self.request('firmware_status')[1]['flash_runtimes']
        self.assertEqual(timings['revert']['seconds'], 164)
        self.assertEqual(timings['flash-custom']['seconds'], 164)
        self.assertEqual(timings['flash-custom-v2']['seconds'], 164)
        self.assertNotIn('flash-custom-v2-dev', timings)
        self.assertFalse(timings['revert']['measured'])
        self.assertFalse(timings['flash-custom']['measured'])
        self.assertFalse(timings['flash-custom-v2']['measured'])

    def cleanup(self):
        command(['pkill', '-f', '^/bin/sh /opt/scripta/bin/bkb-firmware.sh run-job '], check=False)
        command(['pkill', '-f', '^/usr/bin/python -u /opt/scripta/firmware/dfu_flash.py '], check=False)
        self.stop_miner()
        if self.http:
            self.http.terminate()
            try:
                self.http.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.http.kill()
                self.http.wait()
        if self.http_log:
            self.http_log.close()
        command(['pkill', '-f', '^php .*127.0.0.1:8080'], check=False)
        os.chown('/usr/bin/screen', self.screen_uid, self.screen_gid)
        os.chmod('/usr/bin/screen', self.screen_mode)

    def stop_miner(self):
        command(['screen', '-S', 'sgminer', '-X', 'quit'], check=False)
        command(['pkill', '-f', '^/usr/bin/python /opt/scripta/bin/sgminer '], check=False)
        command(['pkill', '-f', '^/usr/bin/python /opt/scripta/bin/capped-log-writer.py '], check=False)

    def firstboot(self):
        return command(['/usr/bin/python3', '/opt/scripta/bin/firmware-firstboot.py'],
                       check=False, timeout=140)

    def test_firstboot_custom_detection_never_writes_firmware(self):
        self.seed_firmware('custom', bind_result=False)
        (FW / 'BRIDGE_GLOBAL_V1_READY').unlink()
        put(FIRSTBOOT_STATE / 'firmware-firstboot.pending', 'fresh image')
        put(ETC / 'scripta.conf', {'userAdjustableClocks': False,
                                 'userAutoFan': False, 'userDev': False}, 33, 33, 0o664)
        result = self.firstboot()
        self.assertEqual(result.returncode, 0, result.stdout)
        settings = json.loads((ETC / 'scripta.conf').read_text())
        self.assertTrue(settings['userAdjustableClocks'])
        self.assertFalse(settings['userAutoFan'])
        self.assertFalse(settings['userDev'])
        self.assertTrue((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
        state = json.loads((STATE / 'state.json').read_text())
        self.assertEqual(state['reads'], 2)
        self.assertEqual(state['writes'], 0)
        self.assertEqual(digest(STATE / 'flash.bin'), CUSTOM)
        self.assertFalse((RUN / 'bkb-firmware.lock').exists())
        self.assertFalse((FIRSTBOOT_STATE / 'firmware-firstboot.pending').exists())
        self.assertNotEqual(command(['pgrep', '-f', '^/usr/bin/python /opt/scripta/bin/sgminer '], check=False).returncode, 0)
        settings['userAdjustableClocks'] = False
        settings['userAutoFan'] = True
        put(ETC / 'scripta.conf', settings, 33, 33, 0o664)
        saved_options = (ETC / 'miner.options.json').read_bytes()
        self.assertEqual(self.firstboot().returncode, 0)
        self.request('firmware_status')
        self.assertEqual(json.loads((ETC / 'scripta.conf').read_text()), settings)
        self.assertEqual((ETC / 'miner.options.json').read_bytes(), saved_options)
        self.assertEqual(json.loads((STATE / 'state.json').read_text())['reads'], 2)

    def test_firstboot_stock_detection_keeps_clocks_off(self):
        if (FIRSTBOOT_STATE / 'result.json').exists():
            (FIRSTBOOT_STATE / 'result.json').unlink()
        put(FIRSTBOOT_STATE / 'firmware-firstboot.pending', 'fresh image')
        result = self.firstboot()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        self.assertEqual(json.loads((FIRSTBOOT_STATE / 'result.json').read_text())['identity'], 'STOCK')
        state = json.loads((STATE / 'state.json').read_text())
        self.assertEqual(state['reads'], 2)
        self.assertEqual(state['writes'], 0)
        self.assertEqual(digest(STATE / 'flash.bin'), STOCK)

    def test_firstboot_failed_double_read_is_not_retried(self):
        if (FIRSTBOOT_STATE / 'result.json').exists():
            (FIRSTBOOT_STATE / 'result.json').unlink()
        put(FIRSTBOOT_STATE / 'firmware-firstboot.pending', 'fresh image')
        put(STATE / 'control.json', {'fault': 'backup-mismatch'})
        result = self.firstboot()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        self.assertFalse(json.loads((FIRSTBOOT_STATE / 'result.json').read_text())['ok'])
        self.assertFalse((RUN / 'bkb-firmware.lock').exists())
        self.assertFalse((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
        self.assertEqual(self.firstboot().returncode, 0)
        state = json.loads((STATE / 'state.json').read_text())
        self.assertEqual(state['reads'], 2)
        self.assertEqual(state['writes'], 0)
        self.assertEqual(digest(STATE / 'flash.bin'), STOCK)

    def test_hardware_swap_reconciles_v2_to_stock_end_to_end(self):
        self.seed_firmware('custom-v2', bind_result=False)
        put(FIRSTBOOT_STATE / 'firmware-firstboot.pending', 'fresh image')
        put(ETC / 'saved-pools.json', {'categories': [
            {'name': 'BLC', 'algo': 'blake256r8', 'pools': [
                {'id': 'p_blc', 'url': 'stratum+tcp://127.0.0.1:3333', 'user': 'u', 'pass': 'x', 'algo': 'blake256r8'}]},
            {'name': 'DCR', 'algo': 'decred', 'pools': [
                {'id': 'p_dcr', 'url': 'stratum+tcp://127.0.0.1:3334', 'user': 'u', 'pass': 'x', 'algo': 'decred'}]},
        ]}, 33, 33, 0o664)
        put(ETC / 'board-assignments.json', {
            '0': {'primary': 'p_blc', 'failover': None},
            '1': {'primary': 'p_dcr', 'failover': None},
            '2': None,
        }, 33, 33, 0o664)
        self.assertEqual(self.firstboot().returncode, 0)
        first_res = json.loads((FIRSTBOOT_STATE / 'result.json').read_text())
        self.assertEqual(first_res['identity'], 'CUSTOM V2')
        self.assertEqual(first_res['controller_id'], '02c00081c85a1234')
        self.assertTrue((FW / 'BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertTrue(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        # Simulate moving the SD card to a second miner with a different SoC ID and Stock bridge chip.
        put(STATE / 'sunxi_info', 'sunxi_chipid      : 02c00081deadbeef\n')
        put(Path('/tmp/qa-sunxi-info'), 'sunxi_chipid      : 02c00081deadbeef\n', 0, 33, 0o640)
        shutil.copyfile(str(FW / 'stock.bin'), str(STATE / 'flash.bin'))
        put(ETC / 'miner.options.json', [
            {'key': 'api-port', 'value': '4028'},
            {'key': 'baikal-options', 'value': '400:40:55'},
            {'key': 'baikal-clock-mode', 'value': 'individual'},
            {'key': 'baikal-experimental-clock-index', 'value': True},
            {'key': 'baikal-board-clock-index', 'value': '28:28:28'},
        ], 33, 33, 0o664)
        # Even BEFORE firmware-firstboot.py runs or writes hardware-swap.pending, both
        # miner-start.sh and miner-restart.sh must refuse to launch sgminer on the swapped controller.
        put(STATE / 'miner-starts.jsonl', '')
        ms = command(['/opt/scripta/startup/miner-start.sh'], check=False)
        self.assertEqual(ms.returncode, 0, ms.stdout)
        self.assertIn('bridge firmware verification required (hardware_swap)', ms.stdout)
        self.assertEqual(self.miner_start_attempts(), [], 'miner-start.sh must not launch sgminer before swap reconciliation')
        mr = command([RESTART], check=False)
        self.assertNotEqual(mr.returncode, 0, 'miner-restart.sh must refuse restart before swap reconciliation')
        self.assertIn('bridge firmware verification required (hardware_swap)', mr.stdout)
        # Verify Dev Tools firmware_status surfaces hardware-swap.pending as verification_hold
        put(FIRSTBOOT_STATE / 'hardware-swap.pending', 'pending swap\ncompleted_failed=1\n', 0, 0, 0o600)
        code, st_hold = self.request('firmware_status')
        self.assertEqual(code, 200)
        self.assertTrue(st_hold.get('swap_pending'))
        self.assertTrue(st_hold.get('verification_hold'))
        bridge_check = [c for c in st_hold['checks'] if c['name'] == 'Bridge verified for normal boot'][0]
        self.assertFalse(bridge_check['ok'])
        swap = self.firstboot()
        self.assertEqual(swap.returncode, 0, swap.stdout)
        swap_res = json.loads((FIRSTBOOT_STATE / 'result.json').read_text())
        self.assertEqual(swap_res['identity'], 'STOCK')
        self.assertEqual(swap_res['reason'], 'hardware_swap')
        self.assertEqual(swap_res['controller_id'], '02c00081deadbeef')
        self.assertTrue(swap_res['mixed_cleared'])
        self.assertFalse(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        self.assertFalse((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((FW / 'BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertFalse((FIRSTBOOT_STATE / 'hardware-swap.pending').exists())
        opts = json.loads((ETC / 'miner.options.json').read_text())
        self.assertFalse(any(o.get('key') in ('baikal-experimental-clock-index', 'baikal-board-clock-index') for o in opts))
        assigns = json.loads((ETC / 'board-assignments.json').read_text())
        self.assertEqual(assigns, {
            '0': {'primary': None, 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        })
        # Subsequent reboot on the same second miner skips DFU with zero extra reads.
        reads_after_swap = json.loads((STATE / 'state.json').read_text())['reads']
        self.assertEqual(self.firstboot().returncode, 0)
        self.assertEqual(json.loads((STATE / 'state.json').read_text())['reads'], reads_after_swap)

    def seed_firmware(self, kind, bind_result=True):
        spec = {
            'stock': ('stock.bin', STOCK, 'STOCK', False, False),
            'custom': ('custom.bin', CUSTOM, 'CUSTOM V1', True, False),
            'custom-v2': ('custom-v2.bin', CUSTOM_V2, 'CUSTOM V2', True, True),
        }[kind]
        filename, md5, identity, clocks_ok, multi_ok = spec
        shutil.copyfile(str(FW / filename), str(STATE / 'flash.bin'))
        record = {'identity': identity, 'chip_md5': md5, 'at': int(time.time())}
        put(ETC / 'bkb-firmware-identity.json', record, 0, 33, 0o664)
        if bind_result:
            put(FIRSTBOOT_STATE / 'result.json', {
                'ok': True, 'identity': identity, 'chip_md5': md5,
                'adjustable_clocks': clocks_ok, 'reason': 'firstboot',
                'controller_id': '02c00081c85a1234', 'at': int(time.time()),
            }, 0, 33, 0o640)
        elif (FIRSTBOOT_STATE / 'result.json').exists():
            (FIRSTBOOT_STATE / 'result.json').unlink()
        v1_marker = FW / 'BRIDGE_GLOBAL_V1_READY'
        if clocks_ok:
            put(v1_marker, 'bridge_firmware=' + identity + '\nchip_md5=' + md5 + '\n')
        elif v1_marker.exists():
            v1_marker.unlink()
        v2_marker = FW / 'BRIDGE_MULTI_ALGO_V2_READY'
        if multi_ok:
            put(v2_marker, 'bridge_firmware=' + identity + '\nchip_md5=' + md5 + '\n')
        elif v2_marker.exists():
            v2_marker.unlink()

    def request(self, action, body=None, authenticated=True):
        headers = {'Content-Type': 'application/json'}
        if body is not None and authenticated:
            headers['X-BKB-CSRF'] = self.web_csrf
        request = urllib.request.Request('http://127.0.0.1:8080/f_dev.php?action=' + action,
            None if body is None else json.dumps(body).encode(), headers)
        client = self.client if authenticated else urllib.request.build_opener()
        try:
            response = client.open(request, timeout=10)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.code, json.loads(response.read().decode())

    def login(self):
        self.client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        request = urllib.request.Request('http://127.0.0.1:8080/f_login.php',
            urllib.parse.urlencode({'userPassword': self.password}).encode())
        with self.client.open(request, timeout=5) as response:
            self.assertEqual(response.read().strip(), b'1')
        with self.client.open('http://127.0.0.1:8080/index.php', timeout=5) as response:
            page = response.read().decode()
        match = re.search(r'data-csrf="([0-9a-f]{64})"', page)
        self.assertIsNotNone(match, 'authenticated page must publish the request token')
        self.web_csrf = match.group(1)

    def test_password_free_audit_view_download_and_prune(self):
        path = Path('/opt/scripta/var/security.log')
        wrong = 'fixture-wrong-password-canary'
        request = urllib.request.Request('http://127.0.0.1:8080/f_login.php',
            urllib.parse.urlencode({'userPassword': wrong}).encode())
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(response.read().strip(), b'0')
        self.assertNotIn(wrong, path.read_text())
        self.assertIn('web login-FAIL', path.read_text())
        legacy = time.strftime('%Y-%m-%d %H:%M:%S') + ' web login-FAIL ip=127.0.0.1 pw="fixture-legacy-canary" ua="fixture"\n'
        for action in ('file_view', 'file_download', 'log_prune'):
            put(path, legacy, 33, 33, 0o660)
            if action == 'log_prune':
                code, body = self.request(action, {'path': str(path), 'days': 7})
                self.assertEqual(code, 200)
                self.assertTrue(body['ok'], body)
                self.assertEqual(body['kept'], 1)
            else:
                query = urllib.parse.urlencode({'action': action, 'path': str(path)})
                with self.client.open('http://127.0.0.1:8080/f_dev.php?' + query, timeout=10) as response:
                    text = response.read().decode()
                if action == 'file_view':
                    body = json.loads(text)
                    self.assertTrue(body['ok'], body)
                    text = body['text']
                self.assertNotIn('fixture-legacy-canary', text)
                self.assertIn('web login-FAIL', text)
            self.assertNotIn('fixture-legacy-canary', path.read_text())
        self.assertEqual((ETC / 'uipasswd').read_bytes(), self.pass_bytes)

    def start(self, kind='revert', variant=None, allow_mixed_clear=False):
        action, confirm = ('firmware_revert', 'REVERT') if kind == 'revert' else ('firmware_flash_custom', 'ENABLE')
        body = {'confirm': confirm}
        if variant is not None:
            body['variant'] = variant
        if allow_mixed_clear:
            body['allow_mixed_clear'] = True
        code, result = self.request(action, body)
        self.assertEqual(code, 200, result)
        self.assertTrue(result.get('started'), result)
        return result

    def finish(self):
        deadline = time.monotonic() + 120
        saw_progress = False
        while time.monotonic() < deadline:
            code, state = self.request('firmware_progress')
            self.assertEqual(code, 200)
            saw_progress = saw_progress or bool(state.get('progress'))
            if not state.get('running') and state.get('result'):
                self.assertTrue(saw_progress or not state['result']['ok'], state)
                result = dict(state['result'])
                result['_progress'] = state.get('progress', '')
                return result
            time.sleep(0.1)
        self.fail('Job timed out: ' + (RUN / 'bkb-firmware-progress.log').read_text(encoding='utf-8'))

    def fault(self, name):
        put(STATE / 'control.json', {'fault': name})

    def events(self):
        return [json.loads(line) for line in (STATE / 'events.jsonl').read_text().splitlines()]

    def miner_start_attempts(self):
        return [json.loads(line) for line in (STATE / 'miner-starts.jsonl').read_text().splitlines()]

    def assert_permissions(self, mining=True, cleared=True):
        command(['visudo', '-c'])
        self.assertEqual(os.stat('/usr/bin/sudo').st_uid, 0)
        self.assertTrue(os.stat('/usr/bin/sudo').st_mode & stat.S_ISUID)
        protected = list(self.original_helpers) + ['/opt/scripta', '/opt/scripta/bin',
            '/opt/scripta/startup', str(FW), str(FW / 'stock.bin'),
            str(FW / 'custom.bin'), str(FW / 'custom-v2.bin'),
            '/etc/sudoers', '/etc/sudoers.d/blakestream-www']
        for path in protected:
            self.assertEqual(os.stat(path).st_uid, 0, path)
            mode = stat.S_IMODE(os.stat(path).st_mode)
            self.assertEqual(mode & 0o002, 0, path)
            if mode & 0o020:
                self.assertEqual(os.stat(path).st_gid, 0, path)
            for user in ('www-data', 'baikal', 'qa-untrusted'):
                self.assertNotEqual(command(['test', '-w', path], user, check=False).returncode, 0, (user, path))
        for path, contents in self.original_helpers.items():
            self.assertEqual(Path(path).read_bytes(), contents, path)
        for user in ('www-data', 'baikal', 'qa-untrusted'):
            denied = command(['sudo', '-n', '/bin/sh', '-c', 'id -u'], user, check=False)
            self.assertNotEqual(denied.returncode, 0, user)
            self.assertRegex(denied.stdout, 'password is required|not allowed|not in the sudoers')
        for user in ('baikal', 'qa-untrusted'):
            self.assertNotEqual(command(['sudo', '-n', WRAPPER, 'start-job', 'verify'], user, check=False).returncode, 0, user)
        command(['test', '-r', str(RUN / 'bkb-firmware-progress.log')], 'www-data')
        self.assertEqual(stat.S_IMODE(os.stat(str(RUN)).st_mode), 0o750)
        self.assertEqual((os.stat(str(RUN)).st_uid, os.stat(str(RUN)).st_gid), (0, 33))
        for name in ('bkb-readback.bin', 'bkb-rollback-rb.bin', 'bkb-chip-readback.bin'):
            self.assertFalse((Path('/tmp') / name).exists(), name)
        command(['test', '-w', str(ETC / 'scripta.conf')], 'www-data')
        self.assertNotEqual(command(['test', '-w', str(ETC / 'scripta.conf')], 'qa-untrusted', check=False).returncode, 0)
        self.assertEqual((ETC / 'saved-pools.json').read_bytes(), self.pool_bytes)
        self.assertEqual((ETC / 'uipasswd').read_bytes(), self.pass_bytes)
        self.assertIn('devtools firmware-', Path('/opt/scripta/var/security.log').read_text())
        self.assertEqual(self.request('firmware_status', authenticated=False)[0], 403)
        self.assertTrue(self.request('firmware_status')[1]['ok'])
        processes = command(['ps', '-eo', 'uid,args']).stdout.splitlines()
        workers = [line.split()[0] for line in processes if 'php -d session.save_path=' in line and 'runuser' not in line]
        self.assertTrue(workers, processes)
        self.assertEqual(set(workers), {'33'})
        self.assertTrue(all(event['uid'] == 0 for event in self.events()))
        self.assertFalse((RUN / 'bkb-firmware.lock').exists())
        self.assertFalse((RUN / 'bkb-firmware.pid').exists())
        keys = [item['key'] for item in json.loads((ETC / 'miner.options.json').read_text())]
        if cleared:
            self.assertNotIn('baikal-experimental-clock-index', keys)
            self.assertNotIn('baikal-board-clock-index', keys)
        if mining:
            self.assertTrue(self.request('firmware_status')[1]['ready'])
            self.assertIn('sgminer', command(['screen', '-ls']).stdout)
            self.assertEqual(json.loads((STATE / 'miner.json').read_text())['uid'], 0)
            self.assertEqual(stat.S_IMODE(os.stat('/run/screen/S-root').st_mode), 0o700)
            self.assertNotEqual(command(['screen', '-S', 'sgminer', '-X', 'quit'], 'www-data', check=False).returncode, 0)
            self.assertIn('sgminer', command(['screen', '-ls']).stdout)
            self.assertTrue(self.request('firmware_status')[1]['ready'])
        else:
            checks = self.request('firmware_status')[1]['checks']
            self.assertFalse(next(row['ok'] for row in checks if row['name'] == 'Miner reachable (API)'))
            self.assertNotIn('sgminer', command(['screen', '-ls'], check=False).stdout)
            self.assertNotEqual(command(['pgrep', '-f', '^/usr/bin/python /opt/scripta/bin/sgminer '], check=False).returncode, 0)

    def assert_learned(self, action, result):
        record = self.request('firmware_status')[1]['flash_runtimes'][action]
        self.assertTrue(record['measured'], record)
        self.assertEqual(record['seconds'], int(result['elapsed']))

    def test_stock_revert_and_permissions(self):
        self.seed_firmware('custom')
        self.start()
        result = self.finish()
        self.assertTrue(result['ok'], result)
        self.assert_learned('revert', result)
        self.assertEqual(digest(STATE / 'flash.bin'), STOCK)
        self.assertEqual(digest('/opt/scripta/backups/bkb-preflash-backup.bin'), CUSTOM)
        self.assertFalse((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        self.assertEqual([e['kind'] for e in self.events()], ['read', 'read', 'write', 'read'])
        self.assert_permissions()

    def test_custom_flash_and_permissions(self):
        self.start('custom')
        result = self.finish()
        self.assertTrue(result['ok'], result)
        self.assert_learned('flash-custom', result)
        self.assertEqual(digest(STATE / 'flash.bin'), CUSTOM)
        self.assertEqual(digest('/opt/scripta/backups/bkb-preflash-backup.bin'), STOCK)
        self.assertTrue((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((FW / 'BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertTrue(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        self.assert_permissions()

    def test_custom_v2_flash_and_permissions(self):
        self.start('custom', variant='v2')
        result = self.finish()
        self.assertTrue(result['ok'], result)
        self.assert_learned('flash-custom-v2', result)
        self.assertEqual(digest(STATE / 'flash.bin'), CUSTOM_V2)
        self.assertEqual(digest('/opt/scripta/backups/bkb-preflash-backup.bin'), STOCK)
        self.assertTrue((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
        self.assertTrue((FW / 'BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertTrue(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        status = self.request('firmware_status')[1]
        self.assertEqual(status['active_variant'], 'v2')
        self.assertTrue(status['clocks_supported'])
        self.assertTrue(status['mixed_algorithms_supported'])
        self.assertFalse(status['is_dev'])
        self.assertEqual(status['last_identity']['identity'], 'CUSTOM V2')
        self.assert_permissions()

    def test_v2_dev_not_staged_and_rejected_by_web_ui(self):
        put(ETC / 'scripta.conf', {'userDev': True, 'userDevLogTarget': 'RAM',
                                'userAdjustableClocks': False}, 33, 33, 0o664)
        code, status = self.request('firmware_status')
        self.assertEqual(code, 200)
        variant_ids = [v['id'] for v in status['variants']]
        self.assertEqual(variant_ids, ['v1', 'v2'])
        code, denied = self.request('firmware_flash_custom', {'confirm': 'ENABLE', 'variant': 'v2-dev'})
        self.assertEqual(code, 400, denied)
        self.assertFalse(denied.get('ok'))
        self.assertEqual(self.events(), [])
        # Sudoers also refuses flash-custom-v2-dev directly.
        sudo_rc = command(['sudo', '-n', WRAPPER, 'start-job', 'flash-custom-v2-dev'], 'www-data', check=False).returncode
        self.assertNotEqual(sudo_rc, 0)
        self.start('custom', variant='v2')
        result = self.finish()
        self.assertTrue(result['ok'], result)
        self.assertEqual(digest(STATE / 'flash.bin'), CUSTOM_V2)
        self.assert_permissions()

    def test_mixed_algo_assignments_auto_clear_on_downgrade_to_v1_and_stock(self):
        self.seed_firmware('custom-v2')
        put(ETC / 'saved-pools.json', {'categories': [{'name': 'QA', 'pools': [
            {'id': 'p0', 'url': 'stratum+tcp://127.0.0.1:3333', 'user': 'u0',
             'pass': 'x', 'algo': 'blake256r8'},
            {'id': 'p1', 'url': 'stratum+tcp://127.0.0.1:3334', 'user': 'u1',
             'pass': 'x', 'algo': 'sia'}]}]}, 33, 33, 0o664)
        mixed = {'0': 'p0', '1': 'p1', '2': 'p0'}
        all_idle = {
            '0': {'primary': None, 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        }
        put(ETC / 'board-assignments.json', mixed, 33, 33, 0o664)
        status = self.request('firmware_status')[1]
        self.assertTrue(status['mixed_assignments_active'])
        # Flashing V1 while mixed assignments are active requires explicit ack, then clears them to Idle.
        code_409, ack_req = self.request('firmware_flash_custom', {'confirm': 'ENABLE', 'variant': 'v1'})
        self.assertEqual(code_409, 409, ack_req)
        self.assertEqual(ack_req.get('code'), 'mixed_assignments_ack_required')
        self.start('custom', variant='v1', allow_mixed_clear=True)
        result_v1 = self.finish()
        self.assertTrue(result_v1['ok'], result_v1)
        self.assertEqual(digest(STATE / 'flash.bin'), CUSTOM)
        self.assertEqual(json.loads((ETC / 'board-assignments.json').read_text()), all_idle)
        self.assertFalse(self.request('firmware_status')[1]['mixed_assignments_active'])
        # Re-seed mixed assignments and revert to Stock -> requires ack and clears to Idle.
        put(ETC / 'board-assignments.json', mixed, 33, 33, 0o664)
        code_409, ack_req = self.request('firmware_revert', {'confirm': 'REVERT'})
        self.assertEqual(code_409, 409, ack_req)
        self.assertEqual(ack_req.get('code'), 'mixed_assignments_ack_required')
        self.start('revert', allow_mixed_clear=True)
        result_stock = self.finish()
        self.assertTrue(result_stock['ok'], result_stock)
        self.assertEqual(digest(STATE / 'flash.bin'), STOCK)
        self.assertEqual(json.loads((ETC / 'board-assignments.json').read_text()), all_idle)
        self.assertFalse(self.request('firmware_status')[1]['mixed_assignments_active'])

    def test_firstboot_v2_detection_sets_multi_algo_marker(self):
        self.seed_firmware('custom-v2', bind_result=False)
        (FW / 'BRIDGE_GLOBAL_V1_READY').unlink()
        (FW / 'BRIDGE_MULTI_ALGO_V2_READY').unlink()
        put(FIRSTBOOT_STATE / 'firmware-firstboot.pending', 'fresh image')
        put(ETC / 'scripta.conf', {'userAdjustableClocks': False,
                                 'userAutoFan': False, 'userDev': False}, 33, 33, 0o664)
        result = self.firstboot()
        self.assertEqual(result.returncode, 0, result.stdout)
        settings = json.loads((ETC / 'scripta.conf').read_text())
        self.assertTrue(settings['userAdjustableClocks'])
        self.assertTrue((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
        self.assertTrue((FW / 'BRIDGE_MULTI_ALGO_V2_READY').exists())
        state = json.loads((STATE / 'state.json').read_text())
        self.assertEqual(state['reads'], 2)
        self.assertEqual(state['writes'], 0)
        self.assertEqual(digest(STATE / 'flash.bin'), CUSTOM_V2)
        self.assertEqual(json.loads((FIRSTBOOT_STATE / 'result.json').read_text())['identity'], 'CUSTOM V2')

    def test_first_flash_durably_creates_backup_parent_before_write_fault(self):
        backup_dir = Path('/opt/scripta/backups')
        backup = backup_dir / 'bkb-preflash-backup.bin'
        self.assertFalse(backup_dir.exists())
        self.fault('write-failure')
        self.start('custom')
        result = self.finish()
        self.assertEqual(int(result['exit_code']), 5, result)
        self.assertEqual((backup_dir.stat().st_uid, backup_dir.stat().st_gid,
                          stat.S_IMODE(backup_dir.stat().st_mode)), (0, 0, 0o700))
        self.assertEqual((backup.stat().st_uid, backup.stat().st_gid,
                          stat.S_IMODE(backup.stat().st_mode)), (0, 0, 0o600))
        self.assertEqual(digest(backup), STOCK)
        self.assertEqual(digest(STATE / 'flash.bin'), STOCK)
        kinds = [event['kind'] for event in self.events()]
        self.assertEqual(kinds[:3], ['read', 'read', 'write'])
        self.assertFalse((FIRSTBOOT_STATE / 'firmware-recovery-required').exists())
        self.assert_permissions()

    def test_read_only_verification(self):
        self.assertTrue(self.request('firmware_verify', {})[1]['started'])
        result = self.finish()
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['chip_md5'], STOCK)
        self.assert_learned('verify', result)
        self.assertEqual([e['kind'] for e in self.events()], ['read', 'read'])
        self.assert_permissions()

    def test_verify_v2_to_stock_downgrade_syncs_markers_mixed_and_clocks(self):
        self.seed_firmware('custom-v2')
        put(ETC / 'scripta.conf', {'userAdjustableClocks': True, 'userAutoFan': True, 'userDev': True}, 33, 33, 0o664)
        put(ETC / 'saved-pools.json', {'categories': [
            {'id': 'cat-blc', 'name': 'BLC', 'algo': 'blake256r8',
             'pools': [{'id': 'p-blc', 'name': 'BLC0', 'url': 'stratum+tcp://blc.example:3331', 'user': 'u', 'pass': 'x'}]},
            {'id': 'cat-dcr', 'name': 'DCR', 'algo': 'decred',
             'pools': [{'id': 'p-dcr', 'name': 'DCR0', 'url': 'stratum+tcp://dcr.example:3332', 'user': 'u', 'pass': 'x'}]},
        ]}, 33, 33, 0o664)
        self.pool_bytes = (ETC / 'saved-pools.json').read_bytes()
        put(ETC / 'board-assignments.json', {
            '0': {'primary': 'p-blc', 'failover': None},
            '1': {'primary': 'p-dcr', 'failover': None},
            '2': None,
        }, 33, 33, 0o664)
        # Swap the physical chip contents to stock without touching SD files.
        shutil.copyfile(str(FW / 'stock.bin'), str(STATE / 'flash.bin'))
        self.assertTrue(self.request('firmware_verify', {})[1]['started'])
        result = self.finish()
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['chip_md5'], STOCK)
        self.assertFalse((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
        self.assertFalse((FW / 'BRIDGE_MULTI_ALGO_V2_READY').exists())
        self.assertEqual(json.loads((ETC / 'bkb-firmware-identity.json').read_text())['identity'], 'STOCK')
        self.assertEqual(json.loads((ETC / 'board-assignments.json').read_text()), {
            '0': {'primary': None, 'failover': None},
            '1': {'primary': None, 'failover': None},
            '2': {'primary': None, 'failover': None},
        })
        self.assertFalse(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        self.assertEqual([e['kind'] for e in self.events()], ['read', 'read'])
        # Mixed boards were cleared to Idle so sgminer stays stopped while the UI remains ready to flash.
        status = self.request('firmware_status')[1]
        self.assertTrue(status['ready'])
        self.assertIn('All boards idle', next(r['detail'] for r in status['checks'] if r['name'] == 'Miner reachable (API)'))
        self.assertNotIn('sgminer', command(['screen', '-ls'], check=False).stdout)
        self.assertNotEqual(command(['pgrep', '-f', '^/usr/bin/python /opt/scripta/bin/sgminer '], check=False).returncode, 0)
        self.assertEqual((ETC / 'saved-pools.json').read_bytes(), self.pool_bytes)
        self.assertFalse((RUN / 'bkb-firmware.lock').exists())

    def test_custom_to_custom_flash_resets_experimental_clocks_before_first_launch(self):
        self.seed_firmware('custom')
        put(ETC / 'scripta.conf', {'userAdjustableClocks': True, 'userAutoFan': False, 'userDev': True}, 33, 33, 0o664)
        put(ETC / 'miner.options.json', [
            {'key': 'api-port', 'value': '4028'},
            {'key': 'baikal-options', 'value': '400:40:55'},
            {'key': 'baikal-clock-mode', 'value': 'individual'},
            {'key': 'blakestream-clock-scope', 'value': 'individual'},
            {'key': 'baikal-experimental-clock-index', 'value': True},
            {'key': 'baikal-board-clock-index', 'value': '24:26:28'},
        ], 33, 33, 0o664)
        self.start('custom', variant='v2')
        result = self.finish()
        self.assertTrue(result['ok'], result)
        self.assertEqual(digest(STATE / 'flash.bin'), CUSTOM_V2)
        # Verify the generated runtime config from the VERY FIRST post-flash launch has NO stale clock indices.
        runtime_conf = json.loads(Path('/run/blakestream-miner/scripta-runtime-miner.conf').read_text())
        self.assertNotIn('baikal-experimental-clock-index', runtime_conf)
        self.assertNotIn('baikal-board-clock-index', runtime_conf)
        self.assertTrue(runtime_conf.get('baikal-bridge-global'))
        self.assert_permissions()

    def test_read_cancel_preserves_settings(self):
        before = (ETC / 'miner.options.json').read_bytes()
        self.fault('slow-read')
        self.assertTrue(self.request('firmware_verify', {})[1]['started'])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not any(event['kind'] == 'read' for event in self.events()):
            time.sleep(0.05)
        self.assertEqual([event['kind'] for event in self.events()], ['read'])
        code, aborted = self.request('firmware_abort', {})
        self.assertEqual(code, 200)
        self.assertTrue(aborted['ok'], aborted)
        result = self.finish()
        self.assertFalse(result['ok'])
        self.assertEqual(int(result['exit_code']), 130)
        self.assertEqual(result['message'], 'Bridge read canceled')
        self.assertEqual((ETC / 'miner.options.json').read_bytes(), before)
        self.assertEqual(digest(STATE / 'flash.bin'), STOCK)
        self.assertFalse((ETC / 'bkb-firmware-runtime.json').exists())
        self.assertFalse(any(event['kind'] == 'write' for event in self.events()))
        self.assertEqual([event['kind'] for event in self.events()], ['read'])
        self.assert_permissions(cleared=False)

    def test_gpio_model_requires_configured_reset_pulse(self):
        put(STATE / 'gpio.jsonl', '\n'.join(json.dumps(row) for row in (
            ['PA18', 'cfg', '1'], ['PA10', 'cfg', '1'], ['PA18', 'data', '0'])) + '\n')
        self.assertIn('5740', command(['lsusb']).stdout)
        with (STATE / 'gpio.jsonl').open('a') as trace:
            for row in (['PA10', 'data', '0'], ['PA10', 'data', '1']):
                trace.write(json.dumps(row) + '\n')
        self.assertIn('df11', command(['lsusb']).stdout)
        self.assertEqual(self.events(), [])

    def test_failure_matrix(self):
        for fault, expected_rc, reads, writes, message, mining in (
                ('backup-mismatch', 3, 2, 0, 'two reads disagree', True),
                ('read-failure', 3, 1, 0, 'first read failed', True),
                ('dfu-missing', 2, 0, 0, 'chip did not enter update mode', True),
                ('write-failure', 5, 3, 2, 'Write failed', True),
                ('readback-mismatch', 7, 4, 2, 'Verification mismatch', True),
                ('rollback-failure', 9, 5, 4, 'ROLLBACK UNVERIFIED', False)):
            with self.subTest(fault=fault):
                self.seed_firmware('stock')
                put(STATE / 'state.json', {'reads': 0, 'writes': 0, 'app_polls': 0})
                put(STATE / 'miner-starts.jsonl', '')
                self.fault(fault)
                self.start('custom')
                result = self.finish()
                self.assertFalse(result['ok'], result)
                self.assertEqual(int(result['exit_code']), expected_rc, result)
                self.assertEqual(json.loads((STATE / 'state.json').read_text())['writes'], writes)
                self.assertEqual(json.loads((STATE / 'state.json').read_text())['reads'], reads)
                self.assertIn(message, (RUN / 'bkb-firmware-progress.log').read_text(encoding='utf-8'))
                self.assertFalse((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
                self.assertFalse(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
                self.assertFalse((ETC / 'bkb-firmware-runtime.json').exists())
                if mining:
                    self.assertEqual(digest(STATE / 'flash.bin'), STOCK)
                    self.assertGreaterEqual(len(self.miner_start_attempts()), 1)
                else:
                    recovery = FIRSTBOOT_STATE / 'firmware-recovery-required'
                    self.assertTrue(recovery.is_file())
                    self.assertEqual(stat.S_IMODE(recovery.stat().st_mode), 0o600)
                    self.assertEqual(self.miner_start_attempts(), [])
                    self.assertIn('0483:df11', command(['lsusb']).stdout)
                    # Model a controller power cycle: GPIO history/defaults let
                    # the bridge attempt application boot until the early boot
                    # recovery service reasserts BOOT0 and reset. It must do so
                    # before either miner launcher gets a chance to run.
                    put(STATE / 'gpio.jsonl', '')
                    self.assertIn('0483:5740', command(['lsusb']).stdout)
                    command(['/opt/scripta/bin/enforce-firmware-recovery-hold.sh'])
                    self.assertEqual(self.miner_start_attempts(), [])
                    self.assertIn('0483:df11', command(['lsusb']).stdout)
                    put(FIRSTBOOT_STATE / 'firmware-firstboot.pending', 'fresh image')
                    firstboot = self.firstboot()
                    self.assertNotEqual(firstboot.returncode, 0, firstboot.stdout)
                    self.assertTrue((FIRSTBOOT_STATE / 'firmware-firstboot.pending').exists())
                    self.assertIn('0483:df11', command(['lsusb']).stdout)
                    self.assertEqual(self.miner_start_attempts(), [])
                    for launcher in ('/opt/scripta/startup/miner-start.sh', RESTART):
                        denied = command([launcher], check=False)
                        self.assertNotEqual(denied.returncode, 0, (launcher, denied.stdout))
                    self.assertEqual(self.miner_start_attempts(), [])
                    self.assertIn('0483:df11', command(['lsusb']).stdout)
                self.assert_permissions(mining=mining)
                self.stop_miner()

    def test_restart_failure_does_not_train_timing(self):
        self.fault('restart-failure')
        self.start('custom')
        result = self.finish()
        self.assertFalse(result['ok'])
        self.assertIn('restart failed', result['message'])
        self.assertEqual(digest(STATE / 'flash.bin'), CUSTOM)
        self.assertFalse((ETC / 'bkb-firmware-runtime.json').exists())
        self.assert_permissions(mining=False)

    def test_failed_safety_backup_preserves_prior_durable_backup(self):
        backup = Path('/opt/scripta/backups/bkb-preflash-backup.bin')
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(FW / 'custom.bin'), str(backup))
        backup.chmod(0o600)
        before = backup.read_bytes()
        self.fault('backup-mismatch')
        self.start('custom')
        result = self.finish()
        self.assertEqual(int(result['exit_code']), 3, result)
        self.assertEqual(backup.read_bytes(), before)
        state = json.loads((STATE / 'state.json').read_text())
        self.assertEqual((state['reads'], state['writes']), (2, 0))
        self.assertFalse((FIRSTBOOT_STATE / 'firmware-recovery-required').exists())
        self.assert_permissions()

    def test_unverified_rollback_requires_explicit_verified_recovery(self):
        put(STATE / 'miner-starts.jsonl', '')
        self.fault('rollback-failure')
        self.start('custom')
        failed = self.finish()
        self.assertEqual(int(failed['exit_code']), 9, failed)
        recovery = FIRSTBOOT_STATE / 'firmware-recovery-required'
        self.assertTrue(recovery.is_file())
        self.assertEqual(self.miner_start_attempts(), [])
        self.assertIn('0483:df11', command(['lsusb']).stdout)
        backup_before = digest('/opt/scripta/backups/bkb-preflash-backup.bin')
        reads_before = json.loads((STATE / 'state.json').read_text())['reads']

        # A newly confirmed flash is the only normal way out of the hold. It
        # validates the retained rollback image without overwriting it from the
        # unverified chip, writes the pinned stock target, and clears the gate
        # only after target readback succeeds.
        self.fault('')
        self.start('revert')
        recovered = self.finish()
        self.assertTrue(recovered['ok'], recovered)
        self.assertFalse(recovery.exists())
        self.assertEqual(digest(STATE / 'flash.bin'), STOCK)
        self.assertEqual(digest('/opt/scripta/backups/bkb-preflash-backup.bin'), backup_before)
        # Recovery validates the retained backup in place; it must not replace
        # it by double-reading the known-unverified chip. The one new read is
        # target verification after the recovery write.
        self.assertEqual(json.loads((STATE / 'state.json').read_text())['reads'], reads_before + 1)
        self.assertIn('0483:5740', command(['lsusb']).stdout)
        self.assertGreaterEqual(len(self.miner_start_attempts()), 1)
        self.assert_permissions()

    def test_slow_usb_snapshot_allows_guarded_restart(self):
        self.fault('slow-usb')
        self.start()
        self.assertTrue(self.finish()['ok'])
        self.assertIn('Normal mode: False', (RUN / 'bkb-firmware-progress.log').read_text(encoding='utf-8'))
        self.assert_permissions()

    def test_auth_confirmation_and_invalid_image(self):
        self.assertEqual(self.request('firmware_revert', {'confirm': 'REVERT'}, authenticated=False)[0], 403)
        self.assertFalse(self.request('firmware_revert', {'confirm': 'WRONG'})[1]['ok'])
        self.assertFalse((RUN / 'bkb-firmware.lock').exists())
        self.assertFalse((RUN / 'bkb-firmware.pid').exists())
        (FW / 'custom.bin').write_bytes(b'bad image')
        self.start('custom')
        self.assertFalse(self.finish()['ok'])
        self.assertEqual(self.events(), [])
        self.assertFalse((RUN / 'bkb-firmware.lock').exists())
        self.assertFalse((ETC / 'bkb-firmware-runtime.json').exists())

    def test_reconnect_duplicate_and_unabortable_write(self):
        self.start('custom')
        self.login()
        self.assertFalse(self.request('firmware_flash_custom', {'confirm': 'ENABLE'})[1]['ok'])
        self.assertFalse(self.request('firmware_abort', {})[1]['ok'])
        self.assertTrue(self.finish()['ok'])
        first = (ETC / 'bkb-firmware-runtime.json').read_bytes()
        self.request('firmware_progress')
        self.assertEqual((ETC / 'bkb-firmware-runtime.json').read_bytes(), first)
        self.assertEqual(json.loads((STATE / 'state.json').read_text())['writes'], 1)
        self.assert_permissions()

    def test_permission_repair_and_stale_lock(self):
        with open('/etc/sudoers.d/blakestream-www', 'a') as policy:
            policy.write('\nwww-data ALL=(root) NOPASSWD: /bin/sh\n')
        for path in (WRAPPER, str(FW / 'stock.bin'), '/etc/sudoers.d/blakestream-www'):
            os.chown(path, 33, 33)
            os.chmod(path, 0o777)
        self.assertNotEqual(command(['sudo', '-n', RESTART, '--preflight'], 'www-data', check=False).returncode, 0)
        put(RUN / 'bkb-firmware.lock', '')
        put(RUN / 'bkb-firmware.pid', '99999999')
        os.utime(str(RUN / 'bkb-firmware.lock'), (time.time() - 1300,) * 2)
        command([RESTART, '--preflight'])
        self.assertEqual(Path('/etc/sudoers.d/blakestream-www').read_text(),
                         (REPO / 'overlay/etc/sudoers.d/blakestream-www').read_text())
        command(['sudo', '-n', RESTART, '--preflight'], 'www-data')
        self.assertFalse((RUN / 'bkb-firmware.lock').exists())
        put(RUN / 'bkb-firmware.lock', '')
        put(RUN / 'bkb-firmware.pid', str(os.getpid()))
        command([RESTART, '--preflight'])
        self.assertTrue((RUN / 'bkb-firmware.lock').exists())
        self.assertFalse(self.request('firmware_revert', {'confirm': 'REVERT'})[1]['ok'])
        (RUN / 'bkb-firmware.lock').unlink()
        (RUN / 'bkb-firmware.pid').unlink()
        self.start()
        self.assertTrue(self.finish()['ok'])
        self.assert_permissions()

    def test_privileged_hardlinks_fail_webroot_closed_and_are_not_reused_for_progress(self):
        protected = Path('/run/bkb-qa-hardlink-target')
        web_link = Path('/var/www/bkb-qa-hardlink.php')
        progress = RUN / 'bkb-firmware-progress.log'
        for path in (web_link, progress, protected):
            if path.exists() or path.is_symlink():
                path.unlink()
        self.addCleanup(lambda: protected.exists() and protected.unlink())
        put(protected, 'hardlink target must remain unchanged', 0, 0, 0o600)
        before = (protected.read_bytes(), protected.stat().st_uid,
                  protected.stat().st_gid, stat.S_IMODE(protected.stat().st_mode))
        os.link(str(protected), str(web_link))
        os.link(str(protected), str(progress))

        repair = command(['/opt/scripta/bin/repair-system-perms.sh'], check=False)
        self.assertNotEqual(repair.returncode, 0)
        self.assertTrue(web_link.exists())
        self.assertFalse(progress.exists())
        self.assertEqual((protected.read_bytes(), protected.stat().st_uid,
                          protected.stat().st_gid, stat.S_IMODE(protected.stat().st_mode)), before)
        self.assertEqual(protected.stat().st_nlink, 2)

        web_link.unlink()
        command(['/opt/scripta/bin/repair-system-perms.sh'])
        self.assertEqual(protected.stat().st_nlink, 1)

        started = json.loads(command([WRAPPER, 'start-job', 'verify'], timeout=60).stdout)
        self.assertTrue(started.get('started'), started)
        self.assertTrue(progress.is_file())
        self.assertEqual(progress.stat().st_nlink, 1)
        self.assertNotEqual(progress.stat().st_ino, protected.stat().st_ino)
        self.assertEqual((protected.read_bytes(), protected.stat().st_uid,
                          protected.stat().st_gid, stat.S_IMODE(protected.stat().st_mode)), before)
        result = self.finish()
        self.assertTrue(result['ok'], result)
        self.assertEqual((protected.read_bytes(), protected.stat().st_uid,
                          protected.stat().st_gid, stat.S_IMODE(protected.stat().st_mode)), before)

    def test_recovery_marker_tampering_is_never_repaired_as_absence(self):
        marker = FIRSTBOOT_STATE / 'firmware-recovery-required'
        protected = Path('/run/bkb-qa-recovery-marker-target')
        for path in (marker, protected):
            if path.exists() or path.is_symlink():
                path.unlink()
        self.addCleanup(lambda: marker.unlink() if marker.exists() or marker.is_symlink() else None)
        self.addCleanup(lambda: protected.exists() and protected.unlink())
        put(protected, 'preserve critical inode', 0, 0, 0o600)
        before = (protected.read_bytes(), protected.stat().st_uid,
                  protected.stat().st_gid, stat.S_IMODE(protected.stat().st_mode))

        os.link(str(protected), str(marker))
        rejected = command(['/opt/scripta/bin/prepare-runtime-dir.sh'], check=False)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertTrue(marker.exists())
        self.assertEqual(marker.stat().st_ino, protected.stat().st_ino)
        self.assertEqual((protected.read_bytes(), protected.stat().st_uid,
                          protected.stat().st_gid, stat.S_IMODE(protected.stat().st_mode)), before)
        marker.unlink()

        marker.symlink_to(protected)
        rejected = command(['/opt/scripta/bin/prepare-runtime-dir.sh'], check=False)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertTrue(marker.is_symlink())
        marker.unlink()

        put(marker, 'valid recovery hold', 0, 33, 0o640)
        command(['/opt/scripta/bin/prepare-runtime-dir.sh'])
        self.assertEqual((marker.stat().st_uid, marker.stat().st_gid,
                          stat.S_IMODE(marker.stat().st_mode), marker.stat().st_nlink),
                         (0, 0, 0o600, 1))
        marker.unlink()

        # dangling result.json symlink must be replaced with a 0-byte root-owned
        # regular file (never silently turned into absence) so firstboot forces hardware_swap.
        for m in ('BRIDGE_GLOBAL_V1_READY', 'BRIDGE_MULTI_ALGO_V2_READY', 'BRIDGE_GLOBAL_V11_READY'):
            mp = FW / m
            if mp.exists() or mp.is_symlink():
                mp.unlink()
        for sp in (FIRSTBOOT_STATE / 'firmware-firstboot.pending', FIRSTBOOT_STATE / 'hardware-swap.pending',
                   FIRSTBOOT_STATE / 'result.json'):
            if sp.exists() or sp.is_symlink():
                sp.unlink()
        res_path = FIRSTBOOT_STATE / 'result.json'
        res_path.symlink_to('/var/lib/blakestream-firstboot/nonexistent-target')
        command(['/opt/scripta/bin/prepare-runtime-dir.sh'])
        self.assertFalse(res_path.is_symlink())
        self.assertTrue(res_path.is_file())
        self.assertEqual(res_path.stat().st_size, 0)
        chk = command(['/usr/bin/python3', '/opt/scripta/bin/firmware-firstboot.py', '--check-required'], check=False)
        self.assertEqual(chk.returncode, 2, 'sanitized dangling result.json must still force hardware_swap')

    def test_sgminer_log_clear_survives_prepare_runtime_dir(self):
        ram_log = Path('/run/blakestream-miner/sgminer.log')
        sd_log = Path('/var/log/blakestream-miner/sgminer.log')
        put(ram_log, 'ram log entry\n', 0, 33, 0o660)
        put(sd_log, 'sd log entry\n', 0, 33, 0o660)
        command(['/opt/scripta/bin/prepare-runtime-dir.sh'])
        for path in (ram_log, sd_log):
            st = path.stat()
            self.assertEqual((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)), (0, 33, 0o660), str(path))
            parent_st = path.parent.stat()
            self.assertEqual((parent_st.st_uid, parent_st.st_gid, stat.S_IMODE(parent_st.st_mode)),
                             (0, 33, 0o750), str(path.parent))

        # 1. log_clear for sgminer on both RAM and SD
        for target, path in (('RAM', ram_log), ('SD', sd_log)):
            put(path, 'clear me via log_clear\n', 0, 33, 0o660)
            command(['/opt/scripta/bin/prepare-runtime-dir.sh'])
            code, body = self.request('log_clear', {'source': 'sgminer', 'target': target})
            self.assertEqual(code, 200, (target, body))
            self.assertTrue(body.get('ok'), (target, body))
            self.assertEqual(path.stat().st_size, 0, str(path))

        # 2. storage_clear on both sgminer.log files
        for path in (ram_log, sd_log):
            put(path, 'clear me via storage_clear\n', 0, 33, 0o660)
            command(['/opt/scripta/bin/prepare-runtime-dir.sh'])
            code, body = self.request('storage_clear', {'path': str(path)})
            self.assertEqual(code, 200, (str(path), body))
            self.assertTrue(body.get('ok'), (str(path), body))
            self.assertEqual(path.stat().st_size, 0, str(path))

        # 3. storage_clear_all on RAM and SD
        code, storage = self.request('storage')
        self.assertEqual(code, 200)
        dev_csrf = storage['csrf']
        measured_target = next(
            (row.get('target') for row in storage.get('ram', []) if row.get('target_key') == 'measured-rates'),
            'RAM',
        )
        for side, path in (('RAM', ram_log), ('SD', sd_log)):
            put(path, 'clear me via clear_all\n', 0, 33, 0o660)
            command(['/opt/scripta/bin/prepare-runtime-dir.sh'])
            code, body = self.request('storage_clear_all', {
                'side': side, 'csrf': dev_csrf, 'expected_measured_target': measured_target})
            self.assertEqual(code, 200, (side, body))
            self.assertTrue(body.get('ok'), (side, body))
            self.assertEqual(body.get('errors'), [], (side, body))
            self.assertEqual(path.stat().st_size, 0, str(path))

    def test_clear_recovery_fsync_failure_stays_held_and_recovers(self):
        recovery = FIRSTBOOT_STATE / 'firmware-recovery-required'
        for case_name, control in (
                ('verified-flash', {'fault_clear_fsync_once': True}),
                ('verified-rollback', {'fault': 'write-failure', 'fault_clear_fsync_once': True})):
            with self.subTest(case=case_name):
                self.seed_firmware('stock')
                put(STATE / 'state.json', {'reads': 0, 'writes': 0, 'app_polls': 0})
                put(STATE / 'miner-starts.jsonl', '')
                put(STATE / 'control.json', control)
                self.start('custom')
                failed = self.finish()
                self.assertFalse(failed['ok'], failed)
                self.assertEqual(int(failed['exit_code']), 9, failed)
                self.assertNotIn('FLASH OK + VERIFIED', failed['_progress'])
                self.assertTrue(recovery.is_file())
                self.assertEqual(stat.S_IMODE(recovery.stat().st_mode), 0o600)
                self.assertTrue(self.request('firmware_status')[1]['recovery_required'])
                self.assertFalse((FW / 'BRIDGE_GLOBAL_V1_READY').exists())
                self.assertEqual(self.miner_start_attempts(), [])
                self.assertIn('0483:df11', command(['lsusb']).stdout)
                self.assertEqual((STATE / 'gpio/PA18/data').read_text().strip(), '0')
                self.assert_permissions(mining=False)

                # Explicit confirmed recovery clears the hold and restores normal mining.
                put(STATE / 'control.json', {})
                self.start('revert')
                recovered = self.finish()
                self.assertTrue(recovered['ok'], recovered)
                self.assertFalse(recovery.exists())
                self.assertIn('0483:5740', command(['lsusb']).stdout)
                self.assertGreaterEqual(len(self.miner_start_attempts()), 1)
                self.assert_permissions(mining=True)
                self.stop_miner()

    def test_screen_permissions_before_mining_and_live_session_preservation(self):
        repair = '/opt/scripta/bin/repair-system-perms.sh'
        put(ETC / 'board-assignments.json', dict((str(i), None) for i in range(3)), 33, 33, 0o664)
        for mode in (0o755, 0o2755, 0o4755):
            with self.subTest(mode=oct(mode)):
                self.stop_miner()
                os.chmod('/usr/bin/screen', mode)
                Path('/run/screen').mkdir(parents=True, exist_ok=True)
                os.chmod('/run/screen', 0o700)
                command([repair])
                expected = 0o755 if mode & stat.S_ISUID else (0o775 if mode & stat.S_ISGID else 0o1777)
                self.assertEqual(stat.S_IMODE(os.stat('/run/screen').st_mode), expected)
                for user in ('root', 'baikal'):
                    listing = command(['screen', '-ls'], user, check=False)
                    self.assertNotIn('must have mode', listing.stdout)
                    self.assertNotIn('sgminer', listing.stdout)
                command(['screen', '-dmS', 'qa-boot-root', 'sleep', '30'])
                command(['screen', '-dmS', 'qa-boot-user', 'sleep', '30'], 'baikal')
                try:
                    sockets = [p for name in ('S-root', 'S-baikal')
                               for p in (Path('/run/screen') / name).iterdir()]
                    before = {str(p): p.stat().st_ino for p in sockets}
                    command([repair])
                    self.assertEqual({str(p): p.stat().st_ino for p in sockets}, before)
                    self.assertIn('qa-boot-root', command(['screen', '-ls']).stdout)
                    self.assertIn('qa-boot-user', command(['screen', '-ls'], 'baikal').stdout)
                    self.assertEqual(stat.S_IMODE(os.stat('/run/screen/S-root').st_mode), 0o700)
                    self.assertEqual(stat.S_IMODE(os.stat('/run/screen/S-baikal').st_mode), 0o700)
                finally:
                    command(['screen', '-S', 'qa-boot-root', '-X', 'quit'], check=False)
                    command(['screen', '-S', 'qa-boot-user', '-X', 'quit'], 'baikal', check=False)

    def test_screen_modes_and_user_sessions(self):
        cleanup = Path('/etc/init.d/screen-cleanup')
        held = Path('/etc/init.d/screen-cleanup.qa-held')
        self.assertTrue(cleanup.is_file())
        for use_cleanup in (True, False):
            if not use_cleanup:
                cleanup.rename(held)
            try:
                self.check_screen_modes(use_cleanup)
            finally:
                if held.exists():
                    held.rename(cleanup)

    def check_screen_modes(self, use_cleanup):
        for mode in (0o755, 0o2755, 0o4755):
            with self.subTest(mode=oct(mode), cleanup=use_cleanup):
                self.stop_miner()
                os.chmod('/usr/bin/screen', mode)
                if Path('/run/screen').exists():
                    os.chmod('/run/screen', 0o700)
                self.start()
                self.assertTrue(self.finish()['ok'])
                expected = 0o755 if mode & stat.S_ISUID else (0o775 if mode & stat.S_ISGID else 0o1777)
                self.assertEqual(stat.S_IMODE(os.stat('/run/screen').st_mode), expected)
                self.assert_permissions()
                command(['screen', '-dmS', 'qa-user', 'sleep', '30'], 'baikal')
                try:
                    self.assertIn('qa-user', command(['screen', '-ls'], 'baikal').stdout)
                    self.assertEqual(os.stat('/run/screen/S-baikal').st_uid, 1000)
                    self.assertNotEqual(command(['screen', '-S', 'qa-user', '-X', 'quit'], 'qa-untrusted', check=False).returncode, 0)
                    self.assertIn('qa-user', command(['screen', '-ls'], 'baikal').stdout)
                finally:
                    command(['screen', '-S', 'qa-user', '-X', 'quit'], 'baikal', check=False)

    def test_round31_custom_prewrite_clock_reconcile_and_result_hold_status(self):
        # 1) Custom V2 with active experimental indices + pre-write failure (no target write)
        # MUST reset experimental options & userAdjustableClocks=False BEFORE restarting sgminer.
        self.seed_firmware('custom-v2')
        put(ETC / 'scripta.conf', {'userDev': True, 'userDevLogTarget': 'RAM',
                                   'userAdjustableClocks': True}, 33, 33, 0o664)
        put(ETC / 'miner.options.json', [
            {'key': 'api-port', 'value': '4028'},
            {'key': 'baikal-options', 'value': '400:40:55'},
            {'key': 'baikal-clock-mode', 'value': 'individual'},
            {'key': 'baikal-experimental-clock-index', 'value': True},
            {'key': 'baikal-board-clock-index', 'value': '24:26:28'},
        ], 33, 33, 0o664)
        put(ETC / 'clock-rules.json', {
            'version': 1, 'categories': {'cat-1': 26}, 'pools': {},
            'base_indices': [24, 26, 28], 'base_experimental': True,
        }, 33, 33, 0o664)
        put(STATE / 'miner-starts.jsonl', '')
        put(STATE / 'control.json', {'fault': 'backup-mismatch'})
        self.start('revert')
        failed = self.finish()
        self.assertFalse(failed['ok'], failed)
        self.assertFalse(json.loads((ETC / 'scripta.conf').read_text())['userAdjustableClocks'])
        opt_keys = [o['key'] for o in json.loads((ETC / 'miner.options.json').read_text())]
        self.assertNotIn('baikal-experimental-clock-index', opt_keys)
        self.assertNotIn('baikal-board-clock-index', opt_keys)
        rules_after = json.loads((ETC / 'clock-rules.json').read_text())
        self.assertEqual(rules_after['base_indices'], [30, 30, 30])
        self.assertIs(rules_after['base_experimental'], False)
        self.assertEqual(rules_after['categories'], {'cat-1': 26})
        starts = self.miner_start_attempts()
        self.assertGreaterEqual(len(starts), 1)
        runtime_conf = json.loads(Path('/run/blakestream-miner/scripta-runtime-miner.conf').read_text())
        self.assertNotIn('baikal-experimental-clock-index', runtime_conf)
        self.assertNotIn('baikal-board-clock-index', runtime_conf)
        put(STATE / 'control.json', {})
        self.stop_miner()

        # 2) durable result.json with reset_failed=True and NO swap/emergency/active markers
        # MUST make firmware_status report verification_hold=True & ready=False, matching miner-start.sh.
        put(FIRSTBOOT_STATE / 'result.json', {
            'ok': False, 'reason': 'firstboot', 'reset_failed': True,
            'controller_id': '02c00081c85a1234', 'at': int(time.time()),
        }, 0, 33, 0o640)
        for p in (FIRSTBOOT_STATE / 'hardware-swap.pending', RUN / 'emergency-hold',
                  RUN / 'bkb-firstboot-active', FIRSTBOOT_STATE / 'firmware-recovery-required'):
            if p.exists():
                p.unlink()
        code, st = self.request('firmware_status')
        self.assertEqual(code, 200)
        self.assertTrue(st.get('verification_hold'), st)
        self.assertTrue(st.get('reconcile_hold'), st)
        self.assertEqual(st.get('reconcile_reason'), 'reset_failed')
        self.assertFalse(st.get('ready'), st)
        bridge_check = [c for c in st['checks'] if c['name'] == 'Bridge verified for normal boot'][0]
        self.assertFalse(bridge_check['ok'])
        ms = command(['/opt/scripta/startup/miner-start.sh'], check=False)
        self.assertIn('bridge firmware verification required', ms.stdout)

        # 3) production emergency hold filename (bkb-firmware-emergency-hold) AND
        # hold-failed phase both surface as emergency_hold=True & verification_hold=True in firmware_status.
        put(FIRSTBOOT_STATE / 'result.json', {
            'ok': True, 'identity': 'CUSTOM V2', 'chip_md5': CUSTOM_V2,
            'controller_id': '02c00081c85a1234', 'at': int(time.time()),
        }, 0, 33, 0o640)
        put(RUN / 'bkb-firmware-emergency-hold', 'hold_failed=1\nreason=qa\n', 0, 33, 0o640)
        code, st_em = self.request('firmware_status')
        self.assertEqual(code, 200)
        self.assertTrue(st_em.get('emergency_hold'), st_em)
        self.assertTrue(st_em.get('verification_hold'), st_em)
        self.assertFalse(st_em.get('ready'), st_em)
        (RUN / 'bkb-firmware-emergency-hold').unlink()
        put(RUN / 'bkb-firmware-phase', 'hold-failed\n', 0, 33, 0o640)
        code, st_ph = self.request('firmware_status')
        self.assertEqual(code, 200)
        self.assertTrue(st_ph.get('emergency_hold'), st_ph)
        self.assertTrue(st_ph.get('verification_hold'), st_ph)
        self.assertFalse(st_ph.get('ready'), st_ph)
        (RUN / 'bkb-firmware-phase').unlink()

    def test_round34_dfu_flash_blocks_dfu_when_stop_miner_unconfirmed(self):
        # Real Python 2.7.13 behavioral check through the REAL stop_miner() implementation:
        # 1) pgrep rc=0/127/2 causes stop_miner() to return False, blocking enter_dfu() across
        # backup / verify / flash / forcedfu without leaking hidden readback dotfiles.
        # 2) scratch_path() failure after stop_miner() succeeds returns 2, skips enter_dfu()/exit_dfu(),
        # and restores the stopped miner via start_miner().
        probe = r'''
import os, sys
sys.path.insert(0, '/opt/scripta/firmware')
import dfu_flash
dfu_flash.time.sleep = lambda s: None
entered = []
exited = []
started = []
held = []
dfu_flash.enter_dfu = lambda *a, **kw: (entered.append(a), True)[1]
dfu_flash.start_miner = lambda: (started.append(1), True)[1]
dfu_flash.exit_dfu = lambda: (exited.append(1), True)[1]
dfu_flash.hold_dfu = lambda *a, **kw: (held.append(a), True)[1]
os.environ['BKB_DEFER_MINER_RESTART'] = '1'
def readback_entries():
    return set(n for n in os.listdir('/run/blakestream-firmware') if 'readback' in n)
before_scratch = readback_entries()
for pgrep_rc in (0, 127, 2):
    def fake_quiet_call(argv, env=None, _rc=pgrep_rc):
        if argv and argv[0] == 'pgrep':
            return _rc
        return 0
    dfu_flash.quiet_call = fake_quiet_call
    assert dfu_flash.do_backup('/tmp/qa-dfu-backup.bin') == 2, pgrep_rc
    assert dfu_flash.do_verify('/opt/scripta/firmware/stock.bin') == 2, pgrep_rc
    assert dfu_flash.do_flash('/opt/scripta/firmware/stock.bin', True) == 2, pgrep_rc
    sys.argv = ['dfu_flash.py', 'forcedfu']
    assert dfu_flash.main() == 2, pgrep_rc
assert entered == [], entered
after_scratch = readback_entries()
assert after_scratch == before_scratch, (before_scratch, after_scratch)
# Confirm pgrep rc=1 IS accepted by real stop_miner()
dfu_flash.quiet_call = lambda argv, env=None: 1 if (argv and argv[0] == 'pgrep') else 0
assert dfu_flash.stop_miner() is True
# scratch_path() failure after stop_miner() succeeds must restart miner and return 2
orig_scratch = dfu_flash.scratch_path
def fail_scratch(prefix):
    raise OSError('simulated mkstemp failure')
dfu_flash.scratch_path = fail_scratch
try:
    del entered[:]
    del exited[:]
    del started[:]
    del held[:]
    assert dfu_flash.do_verify('/opt/scripta/firmware/stock.bin') == 2
    assert dfu_flash.do_flash('/opt/scripta/firmware/stock.bin', True) == 2
    assert entered == [], ('must not enter DFU on scratch failure', entered)
    assert exited == [], ('must not exit DFU when never entered', exited)
    assert held == [], ('must not hold DFU before write in normal mode', held)
    assert len(started) == 2, ('both verify and flash must restart stopped miner', started)
finally:
    dfu_flash.scratch_path = orig_scratch
print 'DFU_STOP_GATE_OK'
'''
        res = command(['/usr/bin/python', '-c', probe])
        self.assertIn('DFU_STOP_GATE_OK', res.stdout)


if __name__ == '__main__':
    container_guard()
    unittest.main(verbosity=2)
