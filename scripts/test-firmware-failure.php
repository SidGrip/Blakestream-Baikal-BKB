<?php
require_once __DIR__ . '/../overlay/var/www/inc/firmware-identity.php';
$source = file_get_contents(__DIR__ . '/../overlay/var/www/f_dev.php');
$cStart = strpos($source, 'function firmware_clear_identity(');
$cEnd = strpos($source, 'function firmware_miner_running(', $cStart);
if ($cStart === false || $cEnd === false) throw new Exception('clear identity helper missing');
eval(substr($source, $cStart, $cEnd - $cStart));
$mStart = strpos($source, 'function firmware_marker_matches(');
$mEnd = strpos($source, 'function firmware_job_result(', $mStart);
if ($mStart === false || $mEnd === false) throw new Exception('marker helper missing');
eval(substr($source, $mStart, $mEnd - $mStart));
$start = strpos($source, 'function firmware_job_apply_result(');
$end = strpos($source, 'function firmware_job_state(', $start);
if ($start === false || $end === false) throw new Exception('result handler missing');
eval(substr($source, $start, $end - $start));
$start = strpos($source, 'function firmware_wrapper_response(');
$end = strpos($source, 'function firmware_job_start(', $start);
if ($start === false || $end === false) throw new Exception('wrapper response helper missing');
eval(substr($source, $start, $end - $start));
$tmpDir = sys_get_temp_dir() . '/bkb-fw-fail-' . getmypid() . '-' . mt_rand(1000, 9999);
mkdir($tmpDir, 0700, true);
$applied = $tmpDir . '/applied';
$customPoolLock = null;
$customApplyLock = null;
$idFile = $tmpDir . '/identity.json';
$fwDir = $tmpDir . '/fw';
mkdir($fwDir, 0700, true);
$GLOBALS['BKB_FIRMWARE_DIR'] = $fwDir;
$result = array();
$calls = array();
$clear_ok = true;
$allow_success_side_effects = false;
$write_id_ok = true;
function firmware_identity_paths() { global $idFile; return array($idFile); }
function firmware_identity_for_md5($md5) {
    $l = strtolower((string)$md5);
    foreach (bkb_firmware_catalog() as $entry) {
        if ($entry['chip_md5'] === $l) return $entry['identity'];
    }
    return 'UNKNOWN';
}
function firmware_job_paths() {
    global $applied, $customPoolLock, $customApplyLock;
    $p = array('applied' => $applied);
    if ($customPoolLock !== null) $p['pool_lock'] = $customPoolLock;
    if ($customApplyLock !== null) $p['apply_lock'] = $customApplyLock;
    return $p;
}
function firmware_job_result() { global $result; return $result; }
function scripta_conf_set_bool($path, $key, $value) {
    global $calls;
    $calls[] = array('setting', $key, $value);
    return true;
}
function bkb_clear_experimental_options($path) {
    global $calls, $clear_ok;
    $calls[] = array('clear');
    return $clear_ok;
}
function firmware_audit($text) { global $calls; $calls[] = array('audit', $text); }
function firmware_record_flash_runtime($action, $seconds) {
    global $allow_success_side_effects, $calls;
    if (!$allow_success_side_effects) throw new Exception('failure must not train duration');
    $calls[] = array('runtime', $action, $seconds);
}
function firmware_write_identity($identity) {
    global $allow_success_side_effects, $calls, $idFile, $write_id_ok;
    if (!$allow_success_side_effects) throw new Exception('failure must not invent a successful identity');
    $calls[] = array('identity', $identity['identity'], $identity['chip_md5']);
    if (!$write_id_ok) return false;
    file_put_contents($idFile, json_encode($identity));
    return true;
}
function expect_failure($condition, $message) { if (!$condition) throw new Exception($message); }
try {
    foreach (array('', "sudo: unable to resolve host fixture: Connection refused\n") as $warning) {
        foreach (array(array('ok' => true, 'message' => 'abort requested'),
                       array('ok' => false, 'error' => 'firmware writes cannot be aborted')) as $reply) {
            expect_failure(firmware_wrapper_response($warning . json_encode($reply) . "\n", 'fallback') === $reply,
                           'wrapper result preserved despite sudo warnings');
        }
    }
    foreach (array('', 'null', 'true', '"invalid"', 'sudo: a password is required', '{broken') as $raw) {
        expect_failure(firmware_wrapper_response($raw, 'abort request failed') ===
                       array('ok' => false, 'error' => 'abort request failed', 'raw' => $raw),
                       'missing wrapper JSON must remain a failure');
    }
    foreach (array('revert', 'flash-custom', 'flash-custom-v2') as $op) {
        $calls = array();
        $result = array('ok' => false, 'op' => $op, 'elapsed' => 180, 'message' => 'miner restart failed');
        expect_failure(firmware_job_apply_result('fixture') === $result, 'keep failure visible');
        expect_failure(in_array(array('setting', 'userAdjustableClocks', false), $calls, true), 'clocks disabled');
        expect_failure(in_array(array('clear'), $calls, true), 'raw Index options cleared');
        expect_failure(file_exists($applied), 'successful cleanup marked applied');
        $before = $calls;
        firmware_job_apply_result('fixture');
        expect_failure($calls === $before, 'cleanup idempotent');
        unlink($applied);
    }
    $clear_ok = false;
    $pendingClearRes = firmware_job_apply_result('fixture');
    expect_failure(!file_exists($applied) && !empty($pendingClearRes['apply_pending']),
                   'incomplete cleanup remains retryable and signals apply_pending');
    $clear_ok = true;
    $calls = array();
    $result = array('ok' => false, 'op' => 'verify');
    firmware_job_apply_result('fixture');
    expect_failure(!$calls, 'plain read-only verify failure does not change clocks');

    // Verify failure with cap_cleared=1 (e.g. missing ENCODER_READY or unknown chip) fails closed and removes identity
    file_put_contents($idFile, '{"identity":"CUSTOM V2","chip_md5":"f3970aba479665c8677b75135eb2698b"}');
    $calls = array();
    $result = array('ok' => false, 'op' => 'verify', 'job_id' => 'verify-100-aaaa', 'cap_cleared' => true,
                    'chip_md5' => 'f3970aba479665c8677b75135eb2698b');
    firmware_job_apply_result('fixture');
    expect_failure(in_array(array('setting', 'userAdjustableClocks', false), $calls, true), 'verify cap_cleared disables clocks');
    expect_failure(in_array(array('clear'), $calls, true), 'verify cap_cleared resets experimental options');
    expect_failure(!file_exists($idFile), 'verify cap_cleared deletes cached custom identity');
    expect_failure(strpos(file_get_contents($applied), 'job=verify-100-aaaa') !== false, 'applied records job_id');

    // Verify post-sync restart failure (cap_synced=1 on STOCK) still turns clocks OFF even with a new job_id
    $calls = array();
    $result = array('ok' => false, 'op' => 'verify', 'job_id' => 'verify-101-bbbb', 'cap_synced' => true,
                    'chip_md5' => 'd5f844be2952fd713717a71a67e2be61');
    firmware_job_apply_result('fixture');
    expect_failure(in_array(array('setting', 'userAdjustableClocks', false), $calls, true), 'verify cap_synced stock disables clocks on restart failure');
    expect_failure(in_array(array('clear'), $calls, true), 'verify cap_synced stock clears experimental options');

    // Verify failure with cap_clear_failed=1 also fails closed
    @unlink($applied);
    file_put_contents($idFile, '{"identity":"CUSTOM V2","chip_md5":"f3970aba479665c8677b75135eb2698b"}');
    $calls = array();
    $result = array('ok' => false, 'op' => 'verify', 'job_id' => 'verify-100b-aaab', 'cap_clear_failed' => true,
                    'chip_md5' => 'd5f844be2952fd713717a71a67e2be61');
    firmware_job_apply_result('fixture');
    expect_failure(in_array(array('setting', 'userAdjustableClocks', false), $calls, true), 'verify cap_clear_failed disables clocks');
    expect_failure(!file_exists($idFile), 'verify cap_clear_failed deletes cached identity');

    // Verify ok=1 STOCK downgrade with incomplete cleanup ($clear_ok=false) stays retryable (does not mark applied)
    $allow_success_side_effects = true;
    @unlink($applied);
    $clear_ok = false;
    $calls = array();
    $result = array('ok' => true, 'op' => 'verify', 'job_id' => 'verify-102b-cccd', 'elapsed' => 20,
                    'chip_md5' => 'd5f844be2952fd713717a71a67e2be61');
    firmware_job_apply_result('fixture');
    expect_failure(!file_exists($applied), 'incomplete cleanup on successful verify downgrade remains retryable');
    $clear_ok = true;

    // Verify ok=1 custom V2 MUST NOT restore custom identity when ENCODER_READY or root markers are missing
    file_put_contents($idFile, '{"identity":"CUSTOM V2","chip_md5":"f3970aba479665c8677b75135eb2698b"}');
    $calls = array();
    $result = array('ok' => true, 'op' => 'verify', 'job_id' => 'verify-102-cccc', 'elapsed' => 20,
                    'chip_md5' => 'f3970aba479665c8677b75135eb2698b');
    firmware_job_apply_result('fixture');
    expect_failure(!file_exists($idFile), 'PHP refuses to write/keep custom identity when root markers/encoder absent');
    expect_failure(in_array(array('setting', 'userAdjustableClocks', false), $calls, true), 'missing root marker disables clocks');

    // Verify ok=1 custom V2 succeeds once ENCODER_READY + matching V1 & V2 root markers exist,
    // and pre-existing $applied file is locked via flock(LOCK_EX) and idempotent on same job_id
    file_put_contents($fwDir . '/ENCODER_READY', "ready\n");
    file_put_contents($fwDir . '/BRIDGE_GLOBAL_V1_READY', "bridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\n");
    file_put_contents($fwDir . '/BRIDGE_MULTI_ALGO_V2_READY', "bridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\n");
    file_put_contents($applied, '');
    $calls = array();
    $result = array('ok' => true, 'op' => 'verify', 'job_id' => 'verify-103-dddd', 'elapsed' => 20,
                    'chip_md5' => 'f3970aba479665c8677b75135eb2698b');
    firmware_job_apply_result('fixture');
    expect_failure(in_array(array('identity', 'CUSTOM V2', 'f3970aba479665c8677b75135eb2698b'), $calls, true),
                   'authorized custom V2 with root markers + encoder writes display identity');
    $before = $calls;
    firmware_job_apply_result('fixture');
    expect_failure($calls === $before, 'same job_id is idempotent under pre-created applied file lock');
    // Real two-process concurrent flock serialization test on pre-created $applied file
    $raceCountFile = $tmpDir . '/race-count.log';
    $raceScript = $tmpDir . '/race-worker.php';
    file_put_contents($applied, '');
    file_put_contents($raceCountFile, '');
    file_put_contents($raceScript, '<?php
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/firmware-identity.php', true) . ';
$src = file_get_contents(' . var_export(__DIR__ . '/../overlay/var/www/f_dev.php', true) . ');
$cS = strpos($src, "function firmware_clear_identity("); $cE = strpos($src, "function firmware_miner_running(", $cS); eval(substr($src, $cS, $cE - $cS));
$mS = strpos($src, "function firmware_marker_matches("); $mE = strpos($src, "function firmware_job_result(", $mS); eval(substr($src, $mS, $mE - $mS));
$aS = strpos($src, "function firmware_job_apply_result("); $aE = strpos($src, "function firmware_job_state(", $aS); eval(substr($src, $aS, $aE - $aS));
$GLOBALS["BKB_FIRMWARE_DIR"] = ' . var_export($fwDir, true) . ';
function firmware_identity_paths() { return array(' . var_export($idFile, true) . '); }
function firmware_identity_for_md5($m) { return "STOCK"; }
function firmware_job_paths() { return array("applied" => ' . var_export($applied, true) . '); }
function firmware_job_result() { return array("ok" => true, "op" => "revert", "job_id" => "revert-race-99", "elapsed" => 10); }
function scripta_conf_set_bool($p, $k, $v) { usleep(80000); file_put_contents(' . var_export($raceCountFile, true) . ', "1\n", FILE_APPEND | LOCK_EX); return true; }
function bkb_clear_experimental_options($p) { return true; }
function firmware_audit($t) {}
function firmware_record_flash_runtime($a, $s) {}
function firmware_write_identity($i) {}
firmware_job_apply_result("fixture");
');
    $p1 = proc_open(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($raceScript), array(), $pipes1);
    $p2 = proc_open(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($raceScript), array(), $pipes2);
    expect_failure(is_resource($p1) && is_resource($p2), 'spawn concurrent PHP result-apply workers');
    expect_failure(proc_close($p1) === 0 && proc_close($p2) === 0, 'concurrent PHP workers exit cleanly');
    $raceLines = array_filter(explode("\n", trim((string) file_get_contents($raceCountFile))));
    expect_failure(count($raceLines) === 1, 'concurrent flock serialization applies side effects exactly once (got ' . count($raceLines) . ')');
    @unlink($raceScript);
    @unlink($raceCountFile);
    // Verify fail-closed when apply_lock cannot be opened while pool_lock IS valid
    $customPoolLock = $tmpDir . '/pool-settings.lock';
    $customApplyLock = $tmpDir . '/nonexistent-subdir/apply.lock';
    $calls = array();
    $result = array('ok' => true, 'op' => 'revert', 'job_id' => 'revert-nolock-1', 'elapsed' => 10);
    firmware_job_apply_result('fixture');
    expect_failure(count($calls) === 0, 'unavailable apply_lock fails closed without running side effects unlocked');
    // Verify non-blocking deferral when apply_lock is held while pool_lock is free
    $heldApplyPath = $tmpDir . '/held-apply.lock';
    $heldApply = fopen($heldApplyPath, 'c+b');
    expect_failure($heldApply !== false && flock($heldApply, LOCK_EX | LOCK_NB), 'acquire apply_lock for non-blocking test');
    $customApplyLock = $heldApplyPath;
    $calls = array();
    $result = array('ok' => true, 'op' => 'revert', 'job_id' => 'revert-held-apply-1', 'elapsed' => 10);
    $applyLockBusyRes = firmware_job_apply_result('fixture');
    expect_failure(count($calls) === 0 && !empty($applyLockBusyRes['apply_pending']),
                   'held apply_lock defers non-blockingly with apply_pending=true without running side effects');
    $checkPool = fopen($customPoolLock, 'r+b');
    expect_failure($checkPool !== false && flock($checkPool, LOCK_EX | LOCK_NB), 'pool_lock released immediately on apply_lock deferral');
    flock($checkPool, LOCK_UN);
    fclose($checkPool);
    flock($heldApply, LOCK_UN);
    fclose($heldApply);
    @unlink($heldApplyPath);
    $customPoolLock = null;
    $customApplyLock = null;
    expect_failure(strpos($source, 'flock($lock_fp, LOCK_EX | LOCK_NB)') !== false && strpos($source, '$job_matches_current(') !== false &&
                   strpos($source, "'apply_lock' => \$base . '/bkb-firmware-apply.lock'") !== false,
                   'firmware_job_apply_result serializes concurrent and successive polls with persistent non-blocking apply_lock and rechecks current job_id');

    // exercise real firmware_env_read + firmware_job_result parsing of clocks_* flags from fw_result_write format
    $envTestScript = $tmpDir . '/env-parse-test.php';
    $envResultFile = $tmpDir . '/bkb-firmware-result.env';
    file_put_contents($envTestScript, '<?php
$src = file_get_contents(' . var_export(__DIR__ . '/../overlay/var/www/f_dev.php', true) . ');
$eS = strpos($src, "function firmware_env_read("); $eE = strpos($src, "function firmware_marker_matches(", $eS); eval(substr($src, $eS, $eE - $eS));
$rS = strpos($src, "function firmware_job_result("); $rE = strpos($src, "function firmware_job_apply_result(", $rS); eval(substr($src, $rS, $rE - $rS));
function firmware_job_paths() { return array("result" => ' . var_export($envResultFile, true) . '); }
$cases = array(
    array("extra" => "clocks_enabled=1\n", "flag" => "clocks_enabled"),
    array("extra" => "clocks_enable_failed=1\n", "flag" => "clocks_enable_failed"),
    array("extra" => "clocks_disabled=1\n", "flag" => "clocks_disabled"),
);
foreach ($cases as $c) {
    file_put_contents(' . var_export($envResultFile, true) . ',
        "op=flash-custom-v2\nok=1\nrc=0\nstarted=10\nfinished=30\nelapsed=20\njob_id=j1\n" . $c["extra"]);
    $parsed = firmware_job_result();
    if (!is_array($parsed) || empty($parsed[$c["flag"]])) { echo "BAD:" . $c["flag"]; exit(1); }
}
echo "ENV_OK";
');
    $envOut = array();
    $envRc = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($envTestScript), $envOut, $envRc);
    @unlink($envTestScript);
    @unlink($envResultFile);
    expect_failure($envRc === 0 && implode('', $envOut) === 'ENV_OK',
                   'real firmware_job_result parses clocks_enabled, clocks_enable_failed, and clocks_disabled');

    expect_failure(strpos($source, "!is_readable(\$base) || !is_executable(\$base)") !== false &&
                   strpos($source, "'transient' => true") !== false,
                   'firmware_job_state reports transient error when runtime dir is momentarily unreadable');

    // Regression: clocks_enable_failed=1 must keep clocks OFF (never auto-enable),
    // and clocks_enabled=1 must not rewrite scripta.conf (preserving subsequent user edits).
    @unlink($applied);
    $calls = array();
    $result = array('ok' => true, 'op' => 'flash-custom-v2', 'job_id' => 'v2-fail-meta', 'elapsed' => 25,
                    'clocks_enable_failed' => true);
    firmware_job_apply_result('fixture');
    expect_failure(in_array(array('setting', 'userAdjustableClocks', false), $calls, true) &&
                   !in_array(array('setting', 'userAdjustableClocks', true), $calls, true),
                   'clocks_enable_failed=1 keeps clocks OFF instead of turning them back ON');
    @unlink($applied);
    $calls = array();
    $result = array('ok' => true, 'op' => 'flash-custom-v2', 'job_id' => 'v2-ok-wrap', 'elapsed' => 25,
                    'clocks_enabled' => true);
    firmware_job_apply_result('fixture');
    expect_failure(!in_array(array('setting', 'userAdjustableClocks', true), $calls, true) &&
                   !in_array(array('setting', 'userAdjustableClocks', false), $calls, true),
                   'clocks_enabled=1 does not re-write scripta.conf on late poll');

    // Regression: held pool-settings.lock defers result application without losing applied state.
    @unlink($applied);
    $poolLockFile = $tmpDir . '/pool-settings.lock';
    $heldPool = fopen($poolLockFile, 'c+b');
    expect_failure($heldPool !== false && flock($heldPool, LOCK_EX | LOCK_NB), 'acquire pool lock for deferral test');
    $calls = array();
    $result = array('ok' => false, 'op' => 'revert', 'job_id' => 'revert-pool-busy', 'elapsed' => 10);
    $poolBusyRes = firmware_job_apply_result('fixture');
    expect_failure(count($calls) === 0 && !file_exists($applied) && !empty($poolBusyRes['apply_pending']),
                   'firmware_job_apply_result defers cleanly with apply_pending=true when pool-settings.lock is held');
    flock($heldPool, LOCK_UN);
    fclose($heldPool);

    // bounded tail reader handles large progress log and fails closed on FIFO without blocking
    $tailProbe = $tmpDir . '/tail-probe.php';
    $bigProg = $tmpDir . '/big-progress.log';
    $fifoProg = $tmpDir . '/fifo-progress.log';
    file_put_contents($bigProg, str_repeat("A", 16384) . "TAIL_MARKER_END");
    $mkOk = function_exists('posix_mkfifo') ? @posix_mkfifo($fifoProg, 0660) : false;
    if (!$mkOk) { @exec('mkfifo -m 0660 ' . escapeshellarg($fifoProg)); $mkOk = file_exists($fifoProg); }
    expect_failure($mkOk, 'created FIFO for firmware progress tail test');
    file_put_contents($tailProbe, '<?php
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/experimental-clock.php', true) . ';
$t1 = bs_read_regular_file_tail(' . var_export($bigProg, true) . ', 128);
$t2 = bs_read_regular_file_tail(' . var_export($fifoProg, true) . ', 128);
if (is_string($t1) && strpos($t1, "TAIL_MARKER_END") !== false && strlen($t1) <= 140 && $t2 === false) {
    echo "TAIL_OK";
} else {
    echo "TAIL_BAD";
}
');
    $tailOut = array(); $tailRc = 1;
    exec('timeout 5 ' . escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($tailProbe), $tailOut, $tailRc);
    @unlink($tailProbe); @unlink($bigProg); @unlink($fifoProg);
    expect_failure($tailRc === 0 && implode('', $tailOut) === 'TAIL_OK',
                   'firmware progress tail reader bounds large logs and rejects FIFOs promptly');

    // failed identity write keeps apply_pending=true and does NOT write $applied
    @unlink($applied);
    @unlink($idFile);
    $allow_success_side_effects = true;
    $write_id_ok = false;
    $calls = array();
    $result = array('ok' => true, 'op' => 'flash-custom-v2', 'job_id' => 'v2-id-write-fail',
                    'elapsed' => 25, 'clocks_enabled' => true);
    $idFailRes = firmware_job_apply_result('fixture');
    expect_failure(!file_exists($applied) && !empty($idFailRes['apply_pending']),
                   'failed identity write sets apply_pending=true and leaves result retryable');
    $write_id_ok = true;

    // real firmware_identity_matches_current + firmware_write_identity + firmware_clear_identity return bool
    $idRealProbe = $tmpDir . '/id-real-probe.php';
    $idRealDir = $tmpDir . '/id-real-dir';
    mkdir($idRealDir, 0755, true);
    file_put_contents($idRealProbe, '<?php
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/experimental-clock.php', true) . ';
$src = file_get_contents(' . var_export(__DIR__ . '/../overlay/var/www/f_dev.php', true) . ');
$s = strpos($src, "function firmware_identity_matches_current(");
$e = strpos($src, "function firmware_miner_running(", $s);
eval(substr($src, $s, $e - $s));
$p = ' . var_export($idRealDir . '/id.json', true) . ';
function firmware_identity_paths() { global $p; return array($p); }
$md5 = "f3970aba479665c8677b75135eb2698b";
if (firmware_identity_matches_current($md5, "CUSTOM V2") !== false) exit(1);
if (firmware_write_identity(array("chip_md5" => $md5, "identity" => "CUSTOM V2", "at" => 1)) !== true) exit(2);
if (firmware_identity_matches_current($md5, "CUSTOM V2") !== true) exit(3);
if (firmware_identity_matches_current($md5, "STOCK") !== false) exit(4);
if (firmware_clear_identity() !== true || file_exists($p)) exit(5);
$canPerms = !function_exists("posix_geteuid") || posix_geteuid() !== 0;
if ($canPerms) {
    chmod(' . var_export($idRealDir, true) . ', 0555);
    $wfail = firmware_write_identity(array("chip_md5" => $md5, "identity" => "CUSTOM V2", "at" => 2));
    chmod(' . var_export($idRealDir, true) . ', 0755);
    if ($wfail !== false) exit(6);
    file_put_contents($p, "{}");
    chmod(' . var_export($idRealDir, true) . ', 0555);
    $cfail = firmware_clear_identity();
    chmod(' . var_export($idRealDir, true) . ', 0755);
    @unlink($p);
    if ($cfail !== false) exit(7);
}
echo "ID_REAL_OK";
');
    $idOut = array(); $idRc = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($idRealProbe), $idOut, $idRc);
    @unlink($idRealProbe);
    @unlink($idRealDir . '/id.json');
    @rmdir($idRealDir);
    expect_failure($idRc === 0 && implode('', $idOut) === 'ID_REAL_OK',
                   'real firmware_write_identity/clear_identity return explicit bool and detect failures');

    // behavioral tests
    // 1) firmware_marker_matches rejects duplicate chip_md5 or bridge_firmware lines
    $dupMarker = $fwDir . '/DUP_MARKER';
    file_put_contents($dupMarker, "bridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\nchip_md5=deadbeefdeadbeefdeadbeefdeadbeef\n");
    expect_failure(firmware_marker_matches($dupMarker, 'f3970aba479665c8677b75135eb2698b', 'CUSTOM V2') === false,
                   'firmware_marker_matches rejects duplicate chip_md5 lines');
    file_put_contents($dupMarker, "bridge_firmware=CUSTOM V1\nbridge_firmware=CUSTOM V2\nchip_md5=f3970aba479665c8677b75135eb2698b\n");
    expect_failure(firmware_marker_matches($dupMarker, 'f3970aba479665c8677b75135eb2698b', 'CUSTOM V2') === false,
                   'firmware_marker_matches rejects duplicate bridge_firmware lines');
    @unlink($dupMarker);

    // 2) failed flash with no_state_change=true marks applied WITHOUT disabling clocks or clearing options
    @unlink($applied);
    $calls = array();
    $result = array('ok' => false, 'op' => 'flash-custom-v2', 'job_id' => 'v2-early-reject-1',
                    'elapsed' => 0, 'no_state_change' => true, 'message' => 'custom V2 md5 mismatch');
    $earlyRejRes = firmware_job_apply_result('fixture');
    expect_failure(empty($earlyRejRes['apply_pending']) && file_exists($applied) &&
                   strpos(file_get_contents($applied), 'job=v2-early-reject-1') !== false,
                   'no_state_change early flash rejection marks applied cleanly');
    expect_failure(!in_array(array('setting', 'userAdjustableClocks', false), $calls, true) &&
                   !in_array(array('clear'), $calls, true),
                   'no_state_change early flash rejection preserves clocks and experimental options');

    // 3) already-applied result returns immediately WITHOUT apply_pending even when pool lock is held
    $heldPool2 = fopen($poolLockFile, 'c+b');
    expect_failure($heldPool2 !== false && flock($heldPool2, LOCK_EX | LOCK_NB), 'acquire pool lock for already-applied test');
    $alreadyRes = firmware_job_apply_result('fixture');
    expect_failure(is_array($alreadyRes) && empty($alreadyRes['apply_pending']),
                   'already-applied result does not report apply_pending under unrelated lock contention');
    flock($heldPool2, LOCK_UN);
    fclose($heldPool2);

    // 4) runtime behavioral test of log_tail (bounded 256 KiB read, FIFO rejection, unreadable error)
    $ltStart = strpos($source, "case 'log_tail':");
    $ltEnd = strpos($source, "case 'log_download':", $ltStart);
    $ltBlock = substr($source, $ltStart, $ltEnd - $ltStart);
    expect_failure(strpos($ltBlock, 'stream_get_contents') === false &&
                   strpos($ltBlock, '$max_read = 262144;') !== false,
                   'log_tail uses FIFO-safe bounded fread instead of unbounded stream_get_contents');
    $ltProbe = $tmpDir . '/log-tail-probe.php';
    $ltDir = $tmpDir . '/lt';
    mkdir($ltDir, 0755, true);
    $ltBig = $ltDir . '/big.log';
    $ltUnreadable = $ltDir . '/unreadable.log';
    file_put_contents($ltBig, str_repeat("L\n", 200000));
    file_put_contents($ltUnreadable, "secret\n");
    chmod($ltUnreadable, 0000);
    $ltRunner = str_replace('exit;', 'break;', $ltBlock);
    file_put_contents($ltProbe, '<?php
function source_journal_spec($s) { return null; }
function source_log_path($s, $c, $t) { return $s; }
function normalize_log_text($s, $t) { return $t; }
function run_tail($path, $offset) {
    $_GET = array("source" => $path, "offset" => $offset);
    $cfg = array();
    ob_start();
    switch ("log_tail") { ' . $ltRunner . ' }
    return json_decode(ob_get_clean(), true);
}
$rBig = run_tail(' . var_export($ltBig, true) . ', 1);
if (!is_array($rBig) || empty($rBig["ok"]) || ($rBig["next_offset"] - (filesize(' . var_export($ltBig, true) . ') - 262144)) !== 262144) exit(1);
$canPerms = !function_exists("posix_geteuid") || posix_geteuid() !== 0;
if ($canPerms) {
    $rUn = run_tail(' . var_export($ltUnreadable, true) . ', 0);
    if (!is_array($rUn) || !empty($rUn["ok"])) exit(2);
}
echo "LT_OK";
');
    $ltOut = array(); $ltRc = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($ltProbe), $ltOut, $ltRc);
    // verify failed fseek and failed fread return ok=false instead of ok=true advancing next_offset.
    $ltErrProbe = $tmpDir . '/log-tail-err-probe.php';
    $ltErrRunner = str_replace(array('exit;', '@fseek(', '@fread('), array('break;', 'test_fseek(', 'test_fread('), $ltBlock);
    file_put_contents($ltErrProbe, '<?php
function source_journal_spec($s) { return null; }
function source_log_path($s, $c, $t) { return $s; }
function normalize_log_text($s, $t) { return $t; }
function test_fseek($fp, $off, $whence = SEEK_SET) {
    if (!empty($GLOBALS["FAIL_SEEK"])) return -1;
    return @fseek($fp, $off, $whence);
}
function test_fread($fp, $len) {
    if (!empty($GLOBALS["FAIL_READ"])) return false;
    return @fread($fp, $len);
}
function run_tail($path, $offset) {
    $_GET = array("source" => $path, "offset" => $offset);
    $cfg = array();
    ob_start();
    switch ("log_tail") { ' . $ltErrRunner . ' }
    return json_decode(ob_get_clean(), true);
}
$GLOBALS["FAIL_SEEK"] = true; $GLOBALS["FAIL_READ"] = false;
$rSeek = run_tail(' . var_export($ltBig, true) . ', 10);
if (!is_array($rSeek) || !empty($rSeek["ok"])) exit(1);
$GLOBALS["FAIL_SEEK"] = false; $GLOBALS["FAIL_READ"] = true;
$rRead = run_tail(' . var_export($ltBig, true) . ', 10);
if (!is_array($rRead) || !empty($rRead["ok"])) exit(2);
echo "LT_ERR_OK";
');
    $ltErrOut = array(); $ltErrRc = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($ltErrProbe), $ltErrOut, $ltErrRc);
    chmod($ltUnreadable, 0644);
    @unlink($ltProbe); @unlink($ltErrProbe); @unlink($ltBig); @unlink($ltUnreadable); @rmdir($ltDir);
    expect_failure($ltRc === 0 && implode('', $ltOut) === 'LT_OK',
                   'log_tail bounds large nonzero-offset reads to 256 KiB and reports ok=false on unreadable files');
    expect_failure($ltErrRc === 0 && implode('', $ltErrOut) === 'LT_ERR_OK',
                   'log_tail returns ok=false when fseek or fread fails');

    // 5) post-rename dir-sync failure on identity retries dir-sync on next poll without rewriting bytes
    $canPermsM6 = !function_exists('posix_geteuid') || posix_geteuid() !== 0;
    if ($canPermsM6) {
        $m6Dir = $tmpDir . '/m6-id-sync';
        mkdir($m6Dir, 0755, true);
        $m6Probe = $tmpDir . '/m6-id-probe.php';
        file_put_contents($m6Probe, '<?php
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/experimental-clock.php', true) . ';
$src = file_get_contents(' . var_export(__DIR__ . '/../overlay/var/www/f_dev.php', true) . ');
$s = strpos($src, "function firmware_identity_matches_current(");
$e = strpos($src, "function firmware_miner_running(", $s);
eval(substr($src, $s, $e - $s));
$p = ' . var_export($m6Dir . '/id.json', true) . ';
function firmware_identity_paths() { global $p; return array($p); }
$md5 = "f3970aba479665c8677b75135eb2698b";
chmod(' . var_export($m6Dir, true) . ', 0300);
$w1 = firmware_write_identity(array("chip_md5" => $md5, "identity" => "CUSTOM V2", "at" => 1));
$syncFail = bs_fsync_path_compat(' . var_export($m6Dir, true) . ');
chmod(' . var_export($m6Dir, true) . ', 0755);
if ($w1 !== false || $syncFail !== false) exit(1);
if (firmware_identity_matches_current($md5, "CUSTOM V2") !== true) exit(2);
if (bs_fsync_path_compat(' . var_export($m6Dir, true) . ') !== true) exit(3);
chmod(' . var_export($m6Dir, true) . ', 0300);
$cFail = firmware_clear_identity();
chmod(' . var_export($m6Dir, true) . ', 0755);
if ($cFail !== false) exit(4);
echo "M6_OK";
');
        $m6Out = array(); $m6Rc = 1;
        exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($m6Probe), $m6Out, $m6Rc);
        @unlink($m6Probe); @unlink($m6Dir . '/id.json'); @rmdir($m6Dir);
        expect_failure($m6Rc === 0 && implode('', $m6Out) === 'M6_OK',
                       'identity write/clear detects dir-sync failure and retry confirms durability');
    }

    $fsStart = strpos($source, "case 'firmware_status':");
    $fsEnd = strpos($source, "case 'firmware_progress':", $fsStart);
    $fsBlock = substr($source, $fsStart, $fsEnd - $fsStart);
    expect_failure(strpos($fsBlock, "'apply_pending' => \$apply_pending") !== false &&
                   strpos($fsBlock, 'bs_boot_reconcile_hold_state(') !== false,
                   'firmware_status propagates apply_pending and durable boot reconcile holds');

    echo "PASS firmware response warnings, failed-flash/verify reconciliation, root-marker authority, flock job_id serialization, and retryable cleanup\n";
} finally {
    foreach (glob($fwDir . '/*') as $f) @unlink($f);
    @rmdir($fwDir);
    @unlink($applied);
    @unlink($applied . '.lock');
    @unlink($tmpDir . '/pool-settings.lock');
    @unlink($idFile);
    @rmdir($tmpDir);
}
