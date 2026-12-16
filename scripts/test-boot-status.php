<?php
// Unit tests for boot-time chip verification status helper, f_boot_status.php, and login/index guards.
require_once __DIR__ . '/../overlay/var/www/inc/boot-status.php';

function bs_boot_assert($cond, $msg) {
    if (!$cond) {
        fwrite(STDERR, "FAIL: $msg\n");
        exit(1);
    }
}

$tmp = sys_get_temp_dir() . '/bkb-boot-status-test-' . getmypid() . '-' . mt_rand(1000, 9999);
bs_boot_assert(@mkdir($tmp, 0700, true), 'create temp dir');

register_shutdown_function(function () use ($tmp) {
    $it = new RecursiveIteratorIterator(
        new RecursiveDirectoryIterator($tmp, RecursiveDirectoryIterator::SKIP_DOTS),
        RecursiveIteratorIterator::CHILD_FIRST
    );
    foreach ($it as $item) {
        if ($item->isLink() || $item->isFile()) @unlink($item->getPathname());
        elseif ($item->isDir()) @rmdir($item->getPathname());
    }
    @rmdir($tmp);
});

$statusPath = $tmp . '/bkb-boot-check.json';
$bootDonePath = $tmp . '/bkb-boot-check.done';
$progressPath = $tmp . '/bkb-firmware-progress.log';
$pendingPath = $tmp . '/firmware-firstboot.pending';
$swapPendingPath = $tmp . '/hardware-swap.pending';
$resultPath = $tmp . '/result.json';
$recoveryPath = $tmp . '/firmware-recovery-required';
$fwDir = $tmp . '/fw';
mkdir($fwDir, 0700, true);
$sunxiPath = $tmp . '/sunxi_info';
$cpuinfoPath = $tmp . '/cpuinfo';
$uptimePath = $tmp . '/uptime';

$baseOpts = array(
    'status_path' => $statusPath,
    'boot_done_path' => $bootDonePath,
    'progress_path' => $progressPath,
    'pending_path' => $pendingPath,
    'swap_pending_path' => $swapPendingPath,
    'result_path' => $resultPath,
    'recovery_path' => $recoveryPath,
    'fw_dir' => $fwDir,
    'sunxi_path' => $sunxiPath,
    'cpuinfo_path' => $cpuinfoPath,
    'uptime_path' => $uptimePath,
    'now' => 1700000100,
    'pid_alive_fn' => function ($pid) { return $pid === 4242; },
);

// 1. Hardware ID parsing: sunxi_chipid primary, cpuinfo Serial fallback, reject all-zeros
file_put_contents($sunxiPath, "sunxi_platform    : Sun8iw7p1\nsunxi_chipid      : 30000091782c055334f2852402904620\n");
file_put_contents($cpuinfoPath, "Hardware\t: sun8i\nSerial\t\t: 34f2782c055330000091\n");
bs_boot_assert(bs_boot_read_controller_id($sunxiPath, $cpuinfoPath) === '30000091782c055334f2852402904620',
    'reads sunxi_chipid as primary controller ID');

file_put_contents($sunxiPath, "sunxi_chipid : 0000000000000000\n");
bs_boot_assert(bs_boot_read_controller_id($sunxiPath, $cpuinfoPath) === '34f2782c055330000091',
    'falls back to cpuinfo Serial when sunxi_chipid is all zeros');

file_put_contents($cpuinfoPath, "Serial : 0000000000000000\n");
bs_boot_assert(bs_boot_read_controller_id($sunxiPath, $cpuinfoPath) === null,
    'returns null when both hardware IDs are zero');

// Restore valid sunxi ID
file_put_contents($sunxiPath, "sunxi_chipid      : 30000091782c055334f2852402904620\n");
file_put_contents($uptimePath, "32.50 88.10\n");

// 2. Idle when no active status, no pending, and no result mismatch
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false && $st['reason'] === null, 'idle when nothing pending or active');

// 3. Pre-start early-boot pending detection (elapsed is null until active check starts)
file_put_contents($pendingPath, "fresh image\n");
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'firstboot' && $st['elapsed'] === null,
    'detects pre-start firstboot during early boot window with null elapsed to prevent timer jump');

// Pre-start pending fails open after early-boot window (never locks out login)
file_put_contents($uptimePath, "185.00 300.00\n");
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false, 'pre-start pending fails open after early boot window');
@unlink($pendingPath);

// 3b. Pre-start hardware-swap.pending detection vs bkb-boot-check.done under root-only 0600 permissions
file_put_contents($uptimePath, "14.20 30.00\n");
file_put_contents($swapPendingPath, "hardware swap pending\nbusy_retry=1\n");
chmod($swapPendingPath, 0000); // simulate root:root 0600 unreadable by www-data
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'hardware_swap' && $st['elapsed'] === null,
    'detects unreadable hardware-swap.pending via stat before boot-done exists');

// Non-boolean truthy values in bkb-boot-check.done must NOT unblock login
file_put_contents($bootDonePath, json_encode(array('done' => 1, 'status' => 'swap_failed')));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'hardware_swap',
    'bkb-boot-check.done requires strict boolean true');

// Once bkb-boot-check.done is published with strict done===true (web-readable 0640),
// operator can sign in immediately even while root-only unreadable hardware-swap.pending remains on disk!
file_put_contents($bootDonePath, json_encode(array('done' => true, 'status' => 'swap_failed')));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false,
    'bkb-boot-check.done overrides unreadable hardware-swap.pending so operator can sign in immediately');
chmod($swapPendingPath, 0600);
@unlink($swapPendingPath);
@unlink($bootDonePath);

// 3b2. Matching controller_id with recovery_required=true and PENDING triggers early pre-start check
file_put_contents($pendingPath, "bridge recovery retry required\n");
file_put_contents($resultPath, json_encode(array(
    'ok' => false, 'recovery_required' => true, 'reason' => 'firstboot',
    'controller_id' => '30000091782c055334f2852402904620')));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'firstboot' && $st['elapsed'] === null,
    'early login prediction matches Python for recovery_required + PENDING on matching controller');
@unlink($pendingPath);
@unlink($resultPath);

// 3c. Unbound custom capability marker with missing result.json triggers pre-start check
file_put_contents($fwDir . '/BRIDGE_GLOBAL_V1_READY', "bridge_firmware=CUSTOM V1\nchip_md5=18babe0c4c67d9146e230f9dc423f2f2\n");
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'hardware_swap' && $st['elapsed'] === null,
    'detects unbound custom capability marker when result.json and pending are both absent');
// Once firstboot finishes on this boot (bkb-boot-check.done present), login opens immediately even without hardware IDs
file_put_contents($bootDonePath, json_encode(array('done' => true)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false,
    'bkb-boot-check.done prevents re-blocking login after verification completes this boot');
@unlink($bootDonePath);
@unlink($fwDir . '/BRIDGE_GLOBAL_V1_READY');

// 4. Pre-start hardware swap detection when result.json has a different or missing controller_id
file_put_contents($uptimePath, "18.40 40.00\n");
file_put_contents($resultPath, json_encode(array(
    'ok' => true,
    'identity' => 'CUSTOM V1',
    'controller_id' => 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'hardware_swap' && $st['elapsed'] === null,
    'detects hardware swap during early boot window before worker starts');

// Legacy unbound result.json (missing controller_id) also triggers pre-start check
file_put_contents($resultPath, json_encode(array('ok' => true, 'identity' => 'CUSTOM V1')));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'hardware_swap' && $st['elapsed'] === null,
    'detects legacy unbound result.json during early boot window');

// Both controller IDs unavailable with cached verified result also triggers pre-start check
file_put_contents($sunxiPath, "sunxi_chipid : 0000000000000000\n");
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'hardware_swap' && $st['elapsed'] === null,
    'requires two valid matching controller IDs before skipping pre-start check');
file_put_contents($sunxiPath, "sunxi_chipid      : 30000091782c055334f2852402904620\n");

// Same controller_id -> idle immediately
file_put_contents($resultPath, json_encode(array(
    'ok' => true,
    'identity' => 'CUSTOM V1',
    'controller_id' => '30000091782c055334f2852402904620',
)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false, 'same controller_id skips verification cleanly');

// 0-byte emergency bridge marker takes precedence over matching cached ok=true result.json
file_put_contents($fwDir . '/BRIDGE_GLOBAL_V1_READY', '');
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'hardware_swap' && $st['elapsed'] === null,
    '0-byte emergency marker overrides matching result.json during early boot');
@unlink($fwDir . '/BRIDGE_GLOBAL_V1_READY');

// result.json with reset_failed=true keeps verification required even without hardware IDs
file_put_contents($sunxiPath, "sunxi_chipid : 0000000000000000\n");
file_put_contents($resultPath, json_encode(array(
    'ok' => false,
    'reason' => 'firstboot',
    'reset_failed' => true,
)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'hardware_swap',
    'reset_failed=true forces early-boot check even when hardware IDs are unavailable');
file_put_contents($sunxiPath, "sunxi_chipid      : 30000091782c055334f2852402904620\n");
file_put_contents($resultPath, json_encode(array(
    'ok' => true,
    'identity' => 'CUSTOM V1',
    'controller_id' => '30000091782c055334f2852402904620',
)));

// persisted recovery_required=true MUST trigger early-boot verification even WITHOUT firmware-firstboot.pending
@unlink($pendingPath);
file_put_contents($resultPath, json_encode(array(
    'ok' => false,
    'reason' => 'firstboot',
    'recovery_required' => true,
    'controller_id' => '30000091782c055334f2852402904620',
)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true && $st['reason'] === 'firstboot',
    'recovery_required=true triggers early-boot check even when pending marker is absent');

// bs_boot_reconcile_hold_state mirrors firmware-firstboot.py --check-required
// including exact production default emergency-hold path, hold-failed phase, and BOOT_DONE ok=true.
$bootStatusSrc = file_get_contents(__DIR__ . '/../overlay/var/www/inc/boot-status.php');
bs_boot_assert(strpos($bootStatusSrc, "'/run/blakestream-firmware/bkb-firmware-emergency-hold'") !== false &&
    strpos($bootStatusSrc, "'/run/blakestream-firmware/bkb-firmware-phase'") !== false,
    'production defaults match firmware-firstboot.py emergency-hold and phase filenames');
$phasePath = $tmp . '/bkb-firmware-phase';
$emergPath = $tmp . '/bkb-firmware-emergency-hold';
$holdOpts = array(
    'result_path' => $resultPath,
    'pending_path' => $pendingPath,
    'swap_pending_path' => $swapPendingPath,
    'recovery_path' => $recoveryPath,
    'emergency_hold_path' => $emergPath,
    'phase_path' => $phasePath,
    'active_path' => $tmp . '/bkb-firstboot-active',
    'boot_done_path' => $bootDonePath,
    'fw_dir' => $fwDir,
    'sunxi_path' => $sunxiPath,
    'cpuinfo_path' => $cpuinfoPath,
);
$rh = bs_boot_reconcile_hold_state($holdOpts);
bs_boot_assert($rh['verification_hold'] === true && $rh['result_hold'] === true && $rh['reason'] === 'recovery_required',
    'reconcile hold surfaces recovery_required=true from result.json without markers');
file_put_contents($resultPath, json_encode(array(
    'ok' => false, 'reason' => 'firstboot', 'reset_failed' => true,
    'controller_id' => '30000091782c055334f2852402904620',
)));
$rh = bs_boot_reconcile_hold_state($holdOpts);
bs_boot_assert($rh['verification_hold'] === true && $rh['result_hold'] === true && $rh['reason'] === 'reset_failed',
    'reconcile hold surfaces reset_failed=true from result.json without markers');
file_put_contents($resultPath, json_encode(array(
    'ok' => true, 'identity' => 'CUSTOM V1', 'controller_id' => '30000091782c055334f2852402904620',
)));
$rh = bs_boot_reconcile_hold_state($holdOpts);
bs_boot_assert($rh['verification_hold'] === false && $rh['result_hold'] === false,
    'reconcile hold clears when matching controller_id result is ok=true and no markers are broken');
file_put_contents($phasePath, "hold-failed\n");
$rh = bs_boot_reconcile_hold_state($holdOpts);
bs_boot_assert($rh['emergency_hold'] === true && $rh['verification_hold'] === true,
    'hold-failed phase triggers emergency_hold and verification_hold');
@unlink($phasePath);
file_put_contents($fwDir . '/BRIDGE_GLOBAL_V1_READY', '');
$rh = bs_boot_reconcile_hold_state($holdOpts);
bs_boot_assert($rh['verification_hold'] === true && $rh['zero_byte_marker'] === true,
    'reconcile hold surfaces 0-byte emergency marker despite ok=true result.json');
@unlink($fwDir . '/BRIDGE_GLOBAL_V1_READY');
file_put_contents($resultPath, json_encode(array(
    'ok' => true, 'identity' => 'CUSTOM V1', 'controller_id' => '11111111111111111111111111111111',
)));
$rh = bs_boot_reconcile_hold_state($holdOpts);
bs_boot_assert($rh['verification_hold'] === true && $rh['reason'] === 'hardware_swap',
    'reconcile hold surfaces controller_id mismatch');
// Hardware-ID-less BOOT_DONE parity: requires done=true AND ok=true (not status='ok')
file_put_contents($sunxiPath, "sunxi_chipid : 0000000000000000\n");
file_put_contents($resultPath, json_encode(array('ok' => true, 'identity' => 'STOCK')));
file_put_contents($bootDonePath, json_encode(array('done' => true, 'status' => 'ok', 'ok' => false)));
$rh = bs_boot_reconcile_hold_state($holdOpts);
bs_boot_assert($rh['verification_hold'] === true, 'hardware-ID-less BOOT_DONE with ok=false stays held');
file_put_contents($bootDonePath, json_encode(array('done' => true, 'ok' => true)));
$rh = bs_boot_reconcile_hold_state($holdOpts);
bs_boot_assert($rh['verification_hold'] === false, 'hardware-ID-less BOOT_DONE with done=true and ok=true clears hold');
@unlink($bootDonePath);
file_put_contents($sunxiPath, "sunxi_chipid      : 30000091782c055334f2852402904620\n");
file_put_contents($resultPath, json_encode(array(
    'ok' => true,
    'identity' => 'CUSTOM V1',
    'controller_id' => '30000091782c055334f2852402904620',
)));

// 5. Active status file with live PID + progress stage mapping + NTP jump immunity via started_uptime
file_put_contents($uptimePath, "44.80 120.00\n");
file_put_contents($statusPath, json_encode(array(
    'checking' => true,
    'reason' => 'hardware_swap',
    'phase' => 'reading',
    'started_at' => 1513862821, // simulates 2017 pre-NTP clock while $now is 2023+
    'started_uptime' => 29.5,
    'pid' => 4242,
)));
file_put_contents($progressPath, "Pausing the miner...\nPutting the bridge chip into update (DFU) mode...\n  Update mode ready (1s).\nReading the chip (1 MB)...\n  Read OK.\nReading the chip (1 MB)...\n");
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === true, 'active status with live PID reports checking=true despite NTP clock jump');
bs_boot_assert($st['reason'] === 'hardware_swap', 'preserves hardware_swap reason');
bs_boot_assert($st['elapsed'] === 15, 'computes monotonic elapsed seconds via started_uptime: got ' . $st['elapsed']);
bs_boot_assert($st['stage'] === 'Reading bridge chip (pass 2 of 2)...', 'maps second chip read stage');

// Stage mapping never leaks MD5 hashes or file paths
file_put_contents($progressPath, "VERIFY READ OK: chip md5 f3970aba479665c8677b75135eb2698b\nReturning the chip to normal running mode...\n");
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['stage'] === 'Restarting bridge chip...', 'maps bridge restart stage');
$encoded = json_encode($st);
bs_boot_assert(strpos($encoded, 'f3970aba479665c8677b75135eb2698b') === false, 'unauthenticated status never leaks chip MD5');
bs_boot_assert(strpos($encoded, $tmp) === false && strpos($encoded, '/opt/') === false, 'unauthenticated status never leaks paths');
bs_boot_assert(array_keys($st) === array('checking', 'reason', 'stage', 'elapsed'), 'exact minimal response schema');

// 6. Dead/stale PID, reused PID, missing timestamps, future timestamps, and expiry all fail open
$deadOpts = $baseOpts;
$deadOpts['pid_alive_fn'] = function ($pid) { return false; };
$st = bs_boot_check_state($deadOpts);
bs_boot_assert($st['checking'] === false, 'stale status with dead PID fails open');

// Reused PID check against fake /proc cmdline
$fakeProc = $tmp . '/proc';
mkdir($fakeProc . '/4242', 0700, true);
mkdir($fakeProc . '/4243', 0700, true);
file_put_contents($fakeProc . '/4242/cmdline', "/usr/bin/python3\0/opt/scripta/bin/firmware-firstboot.py\0");
file_put_contents($fakeProc . '/4243/cmdline', "/usr/sbin/lighttpd\0-D\0");
bs_boot_assert(bs_boot_pid_is_firstboot(4242, $fakeProc) === true, 'matches real firmware-firstboot.py process');
bs_boot_assert(bs_boot_pid_is_firstboot(4243, $fakeProc) === false, 'rejects reused PID belonging to another process');
bs_boot_assert(bs_boot_pid_is_firstboot(9999, $fakeProc) === false, 'rejects non-existent PID');

// Missing timestamps must never default to $now (prevents indefinite 503 lockout)
file_put_contents($statusPath, json_encode(array('checking' => true, 'pid' => 4242)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false, 'rejects active status missing both started_uptime and started_at');

// Any future started_uptime (> uptime) or started_at (> now) is strictly rejected,
// even when the alternate clock source looks valid.
file_put_contents($statusPath, json_encode(array(
    'checking' => true, 'pid' => 4242, 'started_uptime' => 45.0, 'started_at' => 1700000090)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false, 'rejects future started_uptime even when started_at is valid');

file_put_contents($statusPath, json_encode(array(
    'checking' => true, 'pid' => 4242, 'started_uptime' => 29.5, 'started_at' => 1700000105)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false, 'rejects future started_at even when started_uptime is valid');

// Expired active status (>180s) fails open on server side
file_put_contents($uptimePath, "250.00 400.00\n");
file_put_contents($statusPath, json_encode(array(
    'checking' => true, 'pid' => 4242, 'started_uptime' => 40.0, 'started_at' => 1699999000)));
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false, 'server-side 180s expiry fails open');
file_put_contents($uptimePath, "44.80 120.00\n");
file_put_contents($statusPath, json_encode(array(
    'checking' => true, 'reason' => 'hardware_swap', 'phase' => 'reading',
    'started_at' => 1513862821, 'started_uptime' => 29.5, 'pid' => 4242)));

// 7. Recovery hold fails open so operator can sign in
file_put_contents($recoveryPath, "recovery_required=1\n");
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false, 'recovery hold never blocks login');
@unlink($recoveryPath);

// 8. Symlink rejection on active status file
@unlink($statusPath);
$target = $tmp . '/real-status.json';
file_put_contents($target, json_encode(array('checking' => true, 'pid' => 4242, 'started_at' => 1700000095)));
@symlink($target, $statusPath);
$st = bs_boot_check_state($baseOpts);
bs_boot_assert($st['checking'] === false, 'rejects symlinked status file');
@unlink($statusPath);

// 9. Endpoint & login/index integration contracts
$endpointSrc = file_get_contents(__DIR__ . '/../overlay/var/www/f_boot_status.php');
bs_boot_assert(strpos($endpointSrc, 'Cache-Control: no-store') !== false, 'f_boot_status sets no-store cache control');
bs_boot_assert(strpos($endpointSrc, '405') !== false, 'f_boot_status rejects non-GET/HEAD methods');

$fLoginSrc = file_get_contents(__DIR__ . '/../overlay/var/www/f_login.php');
bs_boot_assert(strpos($fLoginSrc, "X-BKB-Boot-Check: 1") !== false && strpos($fLoginSrc, 'http_response_code(503)') !== false,
    'f_login rejects sign-in with 503 + X-BKB-Boot-Check while boot verification runs');
bs_boot_assert(strpos($fLoginSrc, 'bs_boot_check_state()') < strpos($fLoginSrc, 'bs_web_auth_throttle_reserve('),
    'f_login checks boot verification before incrementing auth throttle');

$indexSrc = file_get_contents(__DIR__ . '/../overlay/var/www/index.php');
bs_boot_assert(strpos($indexSrc, 'bs_boot_check_state()') !== false, 'index.php redirects active sessions back to login.php during boot check');

echo "PASS boot-status helper, NTP-safe elapsed timer, hardware-swap pre-start detection, symlink rejection, and login/index guards\n";
