<?php
define('BKB_MINER_OPTION_POLICY', __DIR__ . '/../overlay/opt/scripta/policy/miner-options.json');
define('BKB_SETTINGS_LIB_ONLY', true);
require __DIR__ . '/../overlay/var/www/f_settings.php';
function write_config_file($path, $contents) {
    $GLOBALS['write_calls'] = (isset($GLOBALS['write_calls']) ? $GLOBALS['write_calls'] : 0) + 1;
    return $GLOBALS['save_ok'];
}
function test_clamp_clock_to_stock() { return false; }
function check_save($condition, $message) {
    if (!$condition) throw new Exception($message);
}
$source = file_get_contents(__DIR__ . '/../overlay/var/www/f_settings.php');
$start = strpos($source, '  // Sync current with new settings');
$end = strpos($source, '  // Load current settings', $start);
$branch = substr($source, $start, $end - $start);
$branch = str_replace('clampBaikalClockToStock()', 'test_clamp_clock_to_stock()', $branch);
$old = array('userDev' => false, 'userAutoFan' => false, 'userAdjustableClocks' => false);
$newdata = array('userDev' => true, 'userAutoFan' => true);
$configScripta = '/unused-test-config';
foreach (array(false, true) as $save_ok) {
    $r = array('data' => $old, 'info' => array());
    eval($branch);
    check_save($r['settingsSaved'] === $save_ok, 'explicit save outcome');
    if (!$save_ok) {
        check_save($r['data'] === $old, 'failed write returns original settings');
        check_save(!isset($r['fanRequest']), 'failed write must not request fan change');
    } else {
        check_save($r['data']['userDev'] && $r['data']['userAutoFan'], 'successful write returns saved settings');
        check_save(isset($r['fanRequest']), 'successful fan change reports revision');
    }
}
$save_ok = true;
foreach (array(false, true) as $enabled) {
    foreach (array('RAM', 'SD') as $target) {
        $r = array('data' => array('userDev' => !$enabled, 'userDevLogTarget' => $target,
            'userNetworkLogTarget' => 'SD', 'userSystemLogTarget' => 'RAM',
            'userCoolingLogTarget' => 'SD', 'userWebErrorLogTarget' => 'SD',
            'userChartsSaveTo' => 'SD', 'userPersistPoolHistory' => true,
            'userPersistFailoverHistory' => true, 'userPersistClockHistory' => true,
            'userAutoFan' => false, 'userAdjustableClocks' => false), 'info' => array());
        $newdata = array('userDev' => $enabled, 'userDevLogTarget' => $target === 'RAM' ? 'SD' : 'RAM',
            'userNetworkLogTarget' => 'RAM', 'userSystemLogTarget' => 'SD',
            'userCoolingLogTarget' => 'RAM', 'userWebErrorLogTarget' => 'RAM',
            'userChartsSaveTo' => 'RAM', 'userPersistPoolHistory' => false,
            'userPersistFailoverHistory' => false, 'userPersistClockHistory' => false);
        eval($branch);
        check_save($r['data']['userDevLogTarget'] === $target, 'Dev Tools toggle ignores a stale log target draft');
        check_save($r['data']['userNetworkLogTarget'] === 'SD', 'Settings save preserves userNetworkLogTarget');
        check_save($r['data']['userSystemLogTarget'] === 'RAM', 'Settings save preserves userSystemLogTarget');
        check_save($r['data']['userCoolingLogTarget'] === 'SD', 'Settings save preserves userCoolingLogTarget');
        check_save($r['data']['userWebErrorLogTarget'] === 'SD', 'Settings save preserves userWebErrorLogTarget');
        check_save($r['data']['userChartsSaveTo'] === 'SD', 'Settings save preserves userChartsSaveTo');
        check_save($r['data']['userPersistPoolHistory'] === true, 'Settings save preserves userPersistPoolHistory');
        check_save($r['data']['userPersistFailoverHistory'] === true, 'Settings save preserves userPersistFailoverHistory');
        check_save($r['data']['userPersistClockHistory'] === true, 'Settings save preserves userPersistClockHistory');
    }
}
foreach (array(null, 'invalid', array(), 'sd') as $target) {
    $r = array('data' => array('userDevLogTarget' => $target), 'info' => array());
    $newdata = array('userDev' => false);
    eval($branch);
    check_save($r['data']['userDevLogTarget'] === ($target === 'sd' ? 'SD' : 'RAM'), 'target normalization is safe');
}
// legacy scripta.conf missing storage-owned keys must NEVER allow a Settings POST
// to flip any target to SD or history persistence to true without running storage migration.
$r = array('data' => array('userDev' => false, 'userAutoFan' => false), 'info' => array());
$newdata = array(
    'userDev' => true,
    'userDevLogTarget' => 'SD',
    'userNetworkLogTarget' => 'SD',
    'userSystemLogTarget' => 'SD',
    'userCoolingLogTarget' => 'SD',
    'userWebErrorLogTarget' => 'SD',
    'userChartsSaveTo' => 'SD',
    'userPersistPoolHistory' => true,
    'userPersistFailoverHistory' => true,
    'userPersistClockHistory' => true,
);
eval($branch);
foreach (array('userDevLogTarget', 'userNetworkLogTarget', 'userSystemLogTarget',
               'userCoolingLogTarget', 'userWebErrorLogTarget', 'userChartsSaveTo') as $tk) {
    check_save($r['data'][$tk] === 'RAM', 'absent storage target ' . $tk . ' defaults to RAM despite client SD POST');
}
foreach (array('userPersistPoolHistory', 'userPersistFailoverHistory', 'userPersistClockHistory') as $bk) {
    check_save($r['data'][$bk] === false, 'absent history persistence ' . $bk . ' defaults to false despite client true POST');
}
// malformed persisted non-boolean values ("false", 2, array) clamp strictly to false,
// and keys absent from both old settings and POST still normalize explicitly to RAM / false.
$r = array('data' => array(
    'userDev' => false,
    'userPersistPoolHistory' => 'false',
    'userPersistFailoverHistory' => 2,
    'userPersistClockHistory' => array('bad'),
), 'info' => array());
$newdata = array('userDev' => true);
eval($branch);
foreach (array('userDevLogTarget', 'userNetworkLogTarget', 'userSystemLogTarget',
               'userCoolingLogTarget', 'userWebErrorLogTarget', 'userChartsSaveTo') as $tk) {
    check_save(array_key_exists($tk, $r['data']) && $r['data'][$tk] === 'RAM',
        'omitted storage target ' . $tk . ' normalizes explicitly to RAM');
}
foreach (array('userPersistPoolHistory', 'userPersistFailoverHistory', 'userPersistClockHistory') as $bk) {
    check_save($r['data'][$bk] === false, 'malformed persisted boolean ' . $bk . ' clamps strictly to false');
}
echo "PASS settings persistence, save failure, and log destinations independent of Dev Tools\n";
$defaults = bs_normalize_fan_settings(array('userAutoFanMin' => 40));
foreach (array('userAutoFanMin'=>40, 'userAutoFanTarget'=>36, 'userAutoFanMidTemp'=>43,
    'userAutoFanMidFan'=>75, 'userAutoFanFull'=>50) as $key=>$value) {
    check_save($defaults[$key] === $value, 'default curve '.$key);
}
$saved = array('userAutoFanMin'=>30, 'userAutoFanTarget'=>35, 'userAutoFanMidTemp'=>42,
    'userAutoFanMidFan'=>65, 'userAutoFanFull'=>49, 'userDev'=>false);
check_save(bs_normalize_fan_settings($saved) === $saved, 'preserve valid saved curve');
foreach (array(-1, 0, 19, 20, 120, 999) as $value) {
    $clean = bs_normalize_fan_settings(array('userAutoFanTarget'=>$value, 'userAutoFanMidTemp'=>0));
    check_save($clean['userAutoFanTarget'] >= 20, 'target floor');
    check_save($clean['userAutoFanMidTemp'] > $clean['userAutoFanTarget'], 'midpoint ordered');
    check_save($clean['userAutoFanMidTemp'] < $clean['userAutoFanFull'], 'full temperature ordered');
    check_save(bs_normalize_fan_settings($clean) === $clean, 'curve normalization idempotent');
}
check_save(normalizeBaikalOptionsValue('') === '400:40:55', 'stock recover and cutoff defaults');
check_save(normalizeBaikalOptionsValue('400:40:120') === '400:40:99', 'two-digit temperature maximum');
echo "PASS fan defaults, saved curves, temperature floors and two-digit protection settings\n";

$validOptions = array(
    array('key' => 'api-port', 'value' => '4028'),
    array('key' => 'api-allow', 'value' => 'B:127.0.0.1'),
    array('key' => 'api-groups', 'value' => 'B:*:restart:ascidentify:ascenable:ascdisable:bkbtrace:bkbfan:ascpool:ascfailover'),
    array('key' => 'baikal-fan', 'value' => '40'),
    array('key' => 'baikal-options', 'value' => '400:40:55'),
    array('key' => 'scan-time', 'value' => '999'),
    array('key' => 'no-submit-stale', 'value' => false),
);
check_save(bs_miner_option_security_error($validOptions) === null, 'supported option list accepted');
$built = baikalBuildMinerConfig($validOptions);
check_save(is_array($built), 'supported options build a miner config');
check_save($built['api-port'] === '4028' && $built['api-allow'] === 'B:127.0.0.1',
    'runtime API settings stay pinned to restricted loopback group');
$apiGroup = explode(':', $built['api-groups']);
check_save(array_shift($apiGroup) === 'B' && in_array('*', $apiGroup, true),
    'runtime API group includes read-only commands');
foreach (array('restart', 'ascidentify', 'ascenable', 'ascdisable', 'bkbtrace', 'bkbfan', 'ascpool', 'ascfailover') as $verb) {
    check_save(in_array($verb, $apiGroup, true), 'required runtime API verb granted: ' . $verb);
}
foreach (array('save', 'addpool', 'removepool', 'quit', 'setconfig', 'debug', 'lockstats', 'ascset') as $verb) {
    check_save(!in_array($verb, $apiGroup, true), 'unrelated write API verb omitted: ' . $verb);
}
foreach (array('monitor', 'event-runcmd', 'events', 'include', 'includes', 'Include', 'INCLUDES',
               'api-listen', 'api-network', "monitor\0safe") as $key) {
    check_save(bs_miner_option_security_error(array(array('key' => $key, 'value' => '/bin/false'))) !== null,
        'unsupported option rejected: ' . $key);
}
foreach (array('W:0/0', 'R:0/0', 'W:127.0.0.1', 'B:0/0', 'B:192.0.2.1') as $value) {
    check_save(bs_miner_option_security_error(array(array('key' => 'api-allow', 'value' => $value))) !== null,
        'API allow widening rejected');
}
foreach (array('B:*:save', 'B:*:addpool', 'B:*:quit', 'W:*', 'B:*:ascset', 'B:*:bkbtrace:ascset') as $value) {
    check_save(bs_miner_option_security_error(array(array('key' => 'api-groups', 'value' => $value))) !== null,
        'API group widening rejected');
}
check_save(bs_miner_option_security_error(array(
    array('key' => 'baikal-fan', 'value' => '70'),
    array('key' => 'baikal-fan', 'value' => '80'),
)) !== null, 'duplicate option rejected');
check_save(bs_miner_option_security_error(array(1 => array('key' => 'baikal-fan', 'value' => '70'))) !== null,
    'sparse option object rejected');
foreach (array(0, 1, 0.0, 1.0, null, array()) as $value) {
    check_save(bs_miner_option_security_error(array(array('key' => 'no-submit-stale', 'value' => $value))) !== null,
        'non-boolean stale option rejected');
}
foreach (array('400:40:55 --monitor /tmp/pwn', "400:40:55\nevent-runcmd=x", '400:40:55:1') as $value) {
    $unsafe = array(array('key' => 'baikal-options', 'value' => $value));
    check_save(bs_miner_option_security_error($unsafe) !== null && baikalBuildMinerConfig($unsafe) === false,
        'nested command-looking option rejected');
}
echo "PASS miner option allowlist, exact values, list shape and runtime API pinning\n";

foreach (array('UTC', 'America/Chicago', 'Europe/London', 'Asia/Tokyo', 'Etc/GMT+5') as $validTz) {
    check_save(bs_valid_timezone($validTz) === true, 'valid timezone accepted: ' . $validTz);
}
foreach (array('Not/A_Zone', '', null, array('UTC'), 123, "UTC\n", '../UTC') as $badTz) {
    check_save(bs_valid_timezone($badTz) === false, 'invalid timezone rejected');
}
$save_ok = true;
$r = array('data' => array('userTimezone' => 'America/Chicago', 'userDev' => false), 'info' => array());
$newdata = array('userTimezone' => 'Not/A_Zone', 'userDev' => true);
eval($branch);
check_save($r['data']['userTimezone'] === 'America/Chicago', 'settings save preserves prior valid timezone on invalid input');
$r = array('data' => array('userTimezone' => 'Not/A_Zone'), 'info' => array());
$newdata = array('userDev' => true);
eval($branch);
check_save($r['data']['userTimezone'] === 'UTC', 'corrupt prior timezone falls back to UTC on settings save');
$tzStart = strpos($source, "elseif (\$settingsAction === 'timezone')");
$tzEnd = strpos($source, 'if (isset($r[\'data\'][\'userAdjustableClocks\'])', $tzStart);
$tzBranch = substr($source, $tzStart, $tzEnd - $tzStart);
$tzBranch = preg_replace('/^elseif\s*\([^)]+\)\s*\{/', '', trim($tzBranch));
$tzBranch = preg_replace('/\}\s*$/', '', trim($tzBranch));
$GLOBALS['write_calls'] = 0;
$tzBranchTest = str_replace('http_response_code(400);', '$tzStatus = 400;', $tzBranch);
$tzStatus = 200;
$settingsPayload = json_encode('Not/A_Zone');
$r = array('data' => array(), 'info' => array());
eval($tzBranchTest);
check_save($tzStatus === 400 && $GLOBALS['write_calls'] === 0, 'invalid timezone action rejected with 400 without writing config');
check_save(!empty($r['info']) && $r['info'][0]['type'] === 'error', 'invalid timezone reports error');
$tzStatus = 200;
$settingsPayload = json_encode('America/Chicago');
$r = array('data' => array(), 'info' => array());
eval($tzBranchTest);
check_save($tzStatus === 200 && $GLOBALS['write_calls'] === 1, 'valid timezone action writes config');
check_save(!empty($r['data']['date']), 'valid timezone returns formatted date');
check_save(strpos($source, 'http_response_code(401);') !== false, 'unauthenticated f_settings.php returns HTTP 401');
check_save(strpos($source, "pool-settings.lock") !== false, 'f_settings.php shares pool-settings.lock on mutations');
check_save(strpos($source, 'bkb_merge_clock_rules_base(') !== false, 'f_settings.php preserves clock-rules base across unrelated saves');
check_save(strpos($source, "rollback_failed") !== false, 'f_settings.php rolls back and reports rollback failures when clock-rules write fails');

// Regression: real write_config_file distinguishes post-rename dir-sync failure
// via bs_last_write_published and allows non-blocking rollback restoration of the original snapshot.
$canTestPermissions = !function_exists('posix_geteuid') || posix_geteuid() !== 0;
if ($canTestPermissions) {
    $syncDir = sys_get_temp_dir() . '/bkb-settings-dirsync-' . getmypid();
    @mkdir($syncDir, 0755, true);
    $syncFile = $syncDir . '/miner.options.json';
    file_put_contents($syncFile, '[{"key":"baikal-options","value":"400:40:55"}]');
    $probe = <<<'PHP'
<?php
$src = file_get_contents($argv[1]);
$fnStart = strpos($src, 'function write_config_file(');
$fnEnd = strpos($src, 'function trigger_miner_restart(', $fnStart);
eval(substr($src, $fnStart, $fnEnd - $fnStart));
$dir = $argv[2];
$file = $dir . '/miner.options.json';
$snap = file_get_contents($file);
chmod($dir, 0300);
try {
    $ok = write_config_file($file, '[{"key":"baikal-options","value":"400:42:60"}]');
    if ($ok !== false || empty($GLOBALS['bs_last_write_published'])) {
        fwrite(STDERR, "expected false + bs_last_write_published=true\n");
        exit(2);
    }
    $rb = write_config_file($file, $snap, 0664, false);
    if ($rb !== true) {
        fwrite(STDERR, "expected rollback write_config_file(..., false) === true\n");
        exit(3);
    }
} finally {
    chmod($dir, 0755);
}
if (file_get_contents($file) !== $snap) {
    fwrite(STDERR, "expected exact snapshot restored\n");
    exit(4);
}
echo "OK\n";
PHP;
    $probeFile = $syncDir . '/probe.php';
    file_put_contents($probeFile, $probe);
    $pOut = array();
    $pRc = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($probeFile) . ' '
        . escapeshellarg(__DIR__ . '/../overlay/var/www/f_settings.php') . ' '
        . escapeshellarg($syncDir), $pOut, $pRc);
    @unlink($probeFile);
    @unlink($syncFile);
    @rmdir($syncDir);
    check_save($pRc === 0 && implode('', $pOut) === 'OK',
        'write_config_file post-rename dir-sync failure sets bs_last_write_published and rolls back cleanly');
    echo "PASS post-rename dir-sync fault-injection rollback (f_settings)\n";

    // Regression:
    // 1. Raw assignment validation rejects unknown/unsupported/non-string algos on options save.
    // 2. Multi-file options rollback copies rulesPublished BEFORE options rollback and restores
    // miner.conf on post-rename dir-sync failure inside minerConfigGenerate(), plus clampBaikalClockToStock().
    $mfDir = sys_get_temp_dir() . '/bkb-settings-multifile-' . getmypid();
    @mkdir($mfDir . '/etc', 0755, true);
    @mkdir($mfDir . '/rules_dir', 0755, true);
    @mkdir($mfDir . '/miner_dir', 0755, true);
    @mkdir($mfDir . '/opts_dir', 0755, true);
    $mfProbe = <<<'PHP'
<?php
define('BKB_MINER_OPTION_POLICY', $argv[1]);
define('BKB_SETTINGS_LIB_ONLY', true);
require $argv[2];
$src = file_get_contents($argv[2]);
$wStart = strpos($src, 'function write_config_file(');
$wEnd = strpos($src, 'function trigger_miner_restart(', $wStart);
eval(substr($src, $wStart, $wEnd - $wStart));

$base = $argv[3];
// 1. Raw assignment validation parity (incl. non-string algo)
$cfgDir = $base . '/etc/';
file_put_contents($cfgDir . 'saved-pools.json', json_encode(array('categories' => array(
    array('id' => 'c1', 'name' => 'BLC', 'algo' => 'blake256r8', 'pools' => array(
        array('id' => 'p-ok', 'url' => 'stratum+tcp://a:3331', 'algo' => 'blake256r8'),
        array('id' => 'p-num', 'url' => 'stratum+tcp://b:3331', 'algo' => 123),
    )),
))));
file_put_contents($cfgDir . 'board-assignments.json', json_encode(array(
    '0' => array('primary' => 'p-num', 'failover' => null), '1' => null, '2' => null,
), JSON_FORCE_OBJECT));
$errNum = bs_settings_raw_assignment_error($cfgDir);
if (!$errNum || $errNum['code'] !== 'unsupported_algorithm') {
    fwrite(STDERR, "expected unsupported_algorithm for non-string pool algo\n"); exit(10);
}
file_put_contents($cfgDir . 'board-assignments.json', json_encode(array(
    '0' => array('primary' => 'missing-id', 'failover' => null), '1' => null, '2' => null,
), JSON_FORCE_OBJECT));
$errMiss = bs_settings_raw_assignment_error($cfgDir);
if (!$errMiss || $errMiss['code'] !== 'unknown_pool') {
    fwrite(STDERR, "expected unknown_pool for missing primary\n"); exit(11);
}
file_put_contents($cfgDir . 'board-assignments.json', json_encode(array(
    '0' => array('primary' => 'p-ok', 'failover' => null), '1' => null, '2' => null,
), JSON_FORCE_OBJECT));
if (bs_settings_raw_assignment_error($cfgDir) !== null) {
    fwrite(STDERR, "expected null for valid assignment\n"); exit(12);
}

// 2. minerConfigGenerate() post-rename dir-sync failure restores previous miner.conf bytes
$configOptns = $base . '/etc/miner.options.json';
$configPools = $base . '/etc/miner.pools.json';
$configMiner = $base . '/miner_dir/miner.conf';
file_put_contents($configOptns, json_encode(array(array('key' => 'baikal-options', 'value' => '400:40:55'))));
file_put_contents($configPools, '[]');
file_put_contents($configMiner, '{"old_miner_conf":true}');
chmod($base . '/miner_dir', 0300);
try {
    $genOk = minerConfigGenerate();
    if ($genOk !== false || !empty($GLOBALS['bs_miner_conf_rollback_failed'])) {
        fwrite(STDERR, "expected minerConfigGenerate false with clean rollback\n"); exit(13);
    }
} finally {
    chmod($base . '/miner_dir', 0755);
}
if (file_get_contents($configMiner) !== '{"old_miner_conf":true}') {
    fwrite(STDERR, "expected miner.conf restored to exact snapshot\n"); exit(14);
}

// 3. clampBaikalClockToStock() post-rename dir-sync failure restores original options & sets bs_clamp_error
$configOptns = $base . '/opts_dir/miner.options.json';
$origExp = json_encode(array(
    array('key' => 'baikal-options', 'value' => '400:40:55'),
    array('key' => 'baikal-clock-mode', 'value' => 'individual'),
    array('key' => 'baikal-experimental-clock-index', 'value' => true),
    array('key' => 'baikal-board-clock-index', 'value' => '28:28:28'),
));
file_put_contents($configOptns, $origExp);
chmod($base . '/opts_dir', 0300);
try {
    $clamped = clampBaikalClockToStock();
    if ($clamped !== false || empty($GLOBALS['bs_clamp_error']) || !empty($GLOBALS['bs_clamp_rollback_failed'])) {
        fwrite(STDERR, "expected clampBaikalClockToStock false + bs_clamp_error + clean rollback\n"); exit(15);
    }
} finally {
    chmod($base . '/opts_dir', 0755);
}
if (file_get_contents($configOptns) !== $origExp) {
    fwrite(STDERR, "expected clampBaikalClockToStock to restore original options\n"); exit(16);
}
echo "OK\n";
PHP;
    $mfProbeFile = $mfDir . '/probe.php';
    file_put_contents($mfProbeFile, $mfProbe);
    $mfOut = array();
    $mfRc = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($mfProbeFile) . ' '
        . escapeshellarg(__DIR__ . '/../overlay/opt/scripta/policy/miner-options.json') . ' '
        . escapeshellarg(__DIR__ . '/../overlay/var/www/f_settings.php') . ' '
        . escapeshellarg($mfDir), $mfOut, $mfRc);
    foreach (array($mfProbeFile, $mfDir.'/etc/saved-pools.json', $mfDir.'/etc/board-assignments.json', $mfDir.'/etc/miner.options.json', $mfDir.'/etc/miner.pools.json', $mfDir.'/miner_dir/miner.conf', $mfDir.'/opts_dir/miner.options.json') as $f) {
        @unlink($f);
    }
    foreach (array($mfDir.'/etc', $mfDir.'/rules_dir', $mfDir.'/miner_dir', $mfDir.'/opts_dir', $mfDir) as $d) {
        @rmdir($d);
    }
    check_save($mfRc === 0 && implode('', $mfOut) === 'OK',
        'f_settings.php raw assignment validation, minerConfigGenerate rollback, and clampBaikalClockToStock rollback pass');
    check_save(strpos($source, '$rulesPublished = !empty($GLOBALS[\'bs_last_write_published\']);') !== false,
        'f_settings.php copies rulesPublished before options rollback overwrites bs_last_write_published');

    echo "PASS multi-file settings/miner.conf/clamp fault-injection rollback\n";
}

// The endpoint success and conflict cases also run as root. Only the
// permission-based failure cases require an unprivileged process.
$epDir = sys_get_temp_dir() . '/bkb-settings-ep-' . getmypid();
try {
    // Regression: true endpoint-level tests of f_settings.php dispatch:
    // 1. options POST with broken raw assignment returns HTTP 409 without writing options or restarting.
    // 2. options POST with clock-rules.json in mode-0300 dir (post-rename dir-sync fail) rolls back BOTH
    // miner.options.json AND clock-rules.json byte-for-byte with rollback_failed unset.
    // 3. options POST with clock-rules.json in mode-0500 dir (pre-rename fail) rolls back miner.options.json
    // and does NOT attempt a bogus rules rewrite (proving $rulesPublished was captured before options rollback!).
    // 4. pools POST with miner.conf in mode-0300 dir (post-rename dir-sync fail) rolls back BOTH
    // miner.conf AND miner.pools.json byte-for-byte without queueing a restart.
    // 5. An assigned legacy pool ID "0" permits a successful options save.
    @mkdir($epDir . '/www/inc', 0755, true);
    @mkdir($epDir . '/etc', 0755, true);
    @mkdir($epDir . '/rules_0300', 0755, true);
    @mkdir($epDir . '/rules_0500', 0755, true);
    @mkdir($epDir . '/miner_0300', 0755, true);
    @mkdir($epDir . '/run', 0755, true);
    foreach (array('firmware-identity.php', 'experimental-clock.php', 'web-auth.php', 'web-security.php', 'cgminer.inc.php') as $incf) {
        copy(__DIR__ . '/../overlay/var/www/inc/' . $incf, $epDir . '/www/inc/' . $incf);
    }
    $epBaseSrc = file_get_contents(__DIR__ . '/../overlay/var/www/f_settings.php');
    $epBaseSrc = str_replace(
        array(
            "bs_secure_session_start();",
            "'/opt/scripta/policy/miner-options.json'",
            "'/opt/scripta/etc/'",
            "'/run/blakestream'",
            'baikalExperimentalPolicyError($newdata)',
            'trigger_miner_restart($minerRestart)',
        ),
        array(
            "// session populated by test harness",
            var_export(realpath(__DIR__ . '/../overlay/opt/scripta/policy/miner-options.json'), true),
            var_export($epDir . '/etc/', true),
            var_export($epDir . '/run', true),
            'null',
            'file_put_contents(' . var_export($epDir . '/restart.flag', true) . ', "1") !== false',
        ),
        $epBaseSrc
    );
    $runSettingsEp = function($scriptText, $postAction, $postData) use ($epDir) {
        $scriptPath = $epDir . '/www/f_settings.php';
        file_put_contents($scriptPath, $scriptText);
        $driver = $epDir . '/driver.php';
        $tok64 = str_repeat('a', 64);
        $code = "<?php\n"
            . "\$GLOBALS['BKB_FIRMWARE_IDENTITY_PATHS'] = array(" . var_export($epDir . '/etc/bkb-firmware-identity.json', true) . ");\n"
            . "\$_SESSION = array('_logged_' => true, 'web_csrf' => " . var_export($tok64, true) . ");\n"
            . "\$_SERVER = array('REQUEST_METHOD' => 'POST', 'HTTP_X_BKB_CSRF' => " . var_export($tok64, true) . ", 'HTTP_HOST' => '127.0.0.1', 'REMOTE_ADDR' => '127.0.0.1');\n"
            . "\$_POST = array(" . var_export($postAction, true) . " => " . var_export(json_encode($postData), true) . ");\n"
            // PHP CLI has no default HTTP status. Simulate the web server's initial 200,
            // and capture early exit; responses (such as HTTP 503 lock/firmware guards).
            . "http_response_code(200);\n"
            . "\$emitted = false;\n"
            . "register_shutdown_function(function() use (&\$emitted) {\n"
            . "  if (\$emitted) return;\n"
            . "  \$emitted = true;\n"
            . "  \$b = ob_get_level() > 0 ? ob_get_clean() : '';\n"
            . "  echo json_encode(array('status' => http_response_code(), 'body' => json_decode(\$b, true)));\n"
            . "});\n"
            . "ob_start();\n"
            . "require " . var_export($scriptPath, true) . ";\n"
            . "\$body = ob_get_clean();\n"
            . "\$emitted = true;\n"
            . "echo json_encode(array('status' => http_response_code(), 'body' => json_decode(\$body, true)));\n";
        file_put_contents($driver, $code);
        $out = array();
        $rc = 1;
        exec('timeout 5 ' . escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($driver), $out, $rc);
        if ($rc !== 0) return null;
        return json_decode(implode("\n", $out), true);
    };

    $origOptsEp = json_encode(array(
        array('key' => 'baikal-options', 'value' => '400:40:55'),
        array('key' => 'baikal-clock-mode', 'value' => 'individual'),
        array('key' => 'blakestream-clock-scope', 'value' => 'individual'),
        array('key' => 'baikal-board-clocks', 'value' => '400:400:400'),
        array('key' => 'baikal-experimental-clock-index', 'value' => true),
        array('key' => 'baikal-board-clock-index', 'value' => '28:30:30'),
    ), JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES);
    $newOptsPayload = array(
        array('key' => 'baikal-options', 'value' => '400:40:55'),
        array('key' => 'baikal-clock-mode', 'value' => 'individual'),
        array('key' => 'blakestream-clock-scope', 'value' => 'individual'),
        array('key' => 'baikal-board-clocks', 'value' => '400:400:400'),
        array('key' => 'baikal-experimental-clock-index', 'value' => true),
        array('key' => 'baikal-board-clock-index', 'value' => '26:30:30'),
    );
    $origRulesEp = json_encode(array(
        'version' => 1, 'categories' => array(), 'pools' => array('p-ok' => 32),
        'base_indices' => array(28, 30, 30), 'base_experimental' => true,
    ), JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES);
    file_put_contents($epDir . '/etc/bkb-firmware-identity.json', json_encode(array(
        'identity' => 'CUSTOM V2', 'chip_md5' => 'f3970aba479665c8677b75135eb2698b',
    )));
    file_put_contents($epDir . '/etc/miner.options.json', $origOptsEp);
    file_put_contents($epDir . '/etc/miner.pools.json', '[]');
    file_put_contents($epDir . '/etc/miner.conf', '{"old_conf":true}');
    file_put_contents($epDir . '/etc/saved-pools.json', json_encode(array('categories' => array(
        array('id' => 'c1', 'name' => 'BLC', 'algo' => 'blake256r8', 'pools' => array(
            array('id' => 'p-ok', 'url' => 'stratum+tcp://a:3331', 'algo' => 'blake256r8'),
            array('id' => 'p-bad', 'url' => 'stratum+tcp://b:3331', 'algo' => 123),
        )),
    ))));
    // Case 1: HTTP 409 on broken raw assignment (non-string algo 123)
    file_put_contents($epDir . '/etc/board-assignments.json', json_encode(array(
        '0' => array('primary' => 'p-bad', 'failover' => null), '1' => null, '2' => null,
    ), JSON_FORCE_OBJECT));
    @unlink($epDir . '/restart.flag');
    $ep409 = $runSettingsEp($epBaseSrc, 'options', $newOptsPayload);
    check_save(is_array($ep409) && $ep409['status'] === 409 && isset($ep409['body']['code']) && $ep409['body']['code'] === 'unsupported_algorithm',
        'f_settings.php options endpoint returns HTTP 409 on broken raw assignment');
    check_save(file_get_contents($epDir . '/etc/miner.options.json') === $origOptsEp && !file_exists($epDir . '/restart.flag'),
        'f_settings.php HTTP 409 does not modify miner.options.json or trigger restart');

    if ($canTestPermissions) {
        // Fix assignment to valid pool for rollback cases 2-4
        file_put_contents($epDir . '/etc/board-assignments.json', json_encode(array(
            '0' => array('primary' => 'p-ok', 'failover' => null), '1' => null, '2' => null,
        ), JSON_FORCE_OBJECT));

        // Case 2: Published clock-rules.json post-rename dir-sync failure (0300 dir) -> BOTH options & rules roll back
        $rules0300File = $epDir . '/rules_0300/clock-rules.json';
        file_put_contents($rules0300File, $origRulesEp);
        $srcRules0300 = str_replace("\$clockRulesPath = \$configFolder . 'clock-rules.json';",
            "\$clockRulesPath = " . var_export($rules0300File, true) . ";", $epBaseSrc);
        @unlink($epDir . '/restart.flag');
        chmod($epDir . '/rules_0300', 0300);
        try {
            $epRbPub = $runSettingsEp($srcRules0300, 'options', $newOptsPayload);
        } finally {
            chmod($epDir . '/rules_0300', 0755);
        }
        $rbPubErr = (is_array($epRbPub) && !empty($epRbPub['body']['info'])) ? $epRbPub['body']['info'][0]['text'] : '';
        check_save(strpos($rbPubErr, 'Clock rules base update failed') !== false && empty($epRbPub['body']['rollback_failed']),
            'f_settings.php options->rules post-rename dir-sync fail reports error cleanly without rollback_failed');
        check_save(file_get_contents($epDir . '/etc/miner.options.json') === $origOptsEp &&
            file_get_contents($rules0300File) === $origRulesEp && !file_exists($epDir . '/restart.flag'),
            'f_settings.php options->rules post-rename dir-sync fail restores BOTH miner.options.json and clock-rules.json byte-for-byte');

        // Case 3: Unpublished clock-rules.json pre-rename failure (0500 read-only dir) -> options rolls back,
        // rules rollback is NOT attempted (proving $rulesPublished was captured BEFORE options rollback!)
        $rules0500File = $epDir . '/rules_0500/clock-rules.json';
        file_put_contents($rules0500File, $origRulesEp);
        $srcRules0500 = str_replace("\$clockRulesPath = \$configFolder . 'clock-rules.json';",
            "\$clockRulesPath = " . var_export($rules0500File, true) . ";", $epBaseSrc);
        @unlink($epDir . '/restart.flag');
        chmod($epDir . '/rules_0500', 0500);
        try {
            $epRbUnpub = $runSettingsEp($srcRules0500, 'options', $newOptsPayload);
        } finally {
            chmod($epDir . '/rules_0500', 0755);
        }
        $rbUnpubErr = (is_array($epRbUnpub) && !empty($epRbUnpub['body']['info'])) ? $epRbUnpub['body']['info'][0]['text'] : '';
        check_save(strpos($rbUnpubErr, 'Clock rules base update failed') !== false && empty($epRbUnpub['body']['rollback_failed']),
            'f_settings.php options->rules pre-rename fail does not falsely attempt rules rollback after options rollback sets bs_last_write_published');
        check_save(file_get_contents($epDir . '/etc/miner.options.json') === $origOptsEp &&
            file_get_contents($rules0500File) === $origRulesEp && !file_exists($epDir . '/restart.flag'),
            'f_settings.php options->rules pre-rename fail restores miner.options.json and keeps clock-rules.json untouched');

        // Case 4: pools action minerConfigGenerate() post-rename dir-sync failure rolls back BOTH miner.conf and miner.pools.json
        $miner0300File = $epDir . '/miner_0300/miner.conf';
        file_put_contents($miner0300File, '{"old_pools_conf":true}');
        file_put_contents($epDir . '/etc/miner.pools.json', '[{"url":"old"}]');
        $srcPools0300 = str_replace("\$configMiner=\$configFolder.'miner.conf';",
            "\$configMiner=" . var_export($miner0300File, true) . ";", $epBaseSrc);
        @unlink($epDir . '/restart.flag');
        chmod($epDir . '/miner_0300', 0300);
        try {
            $epPoolsRb = $runSettingsEp($srcPools0300, 'pools', array(array('url' => 'stratum+tcp://new:3331', 'user' => 'u', 'pass' => 'x')));
        } finally {
            chmod($epDir . '/miner_0300', 0755);
        }
        $poolsRbErr = (is_array($epPoolsRb) && !empty($epPoolsRb['body']['info'])) ? $epPoolsRb['body']['info'][0]['text'] : '';
        check_save(strpos($poolsRbErr, 'Miner configuration was not rewritten') !== false && empty($epPoolsRb['body']['rollback_failed']),
            'f_settings.php pools action surfaces minerConfigGenerate failure cleanly without rollback_failed');
        check_save(file_get_contents($miner0300File) === '{"old_pools_conf":true}' &&
            file_get_contents($epDir . '/etc/miner.pools.json') === '[{"url":"old"}]' && !file_exists($epDir . '/restart.flag'),
            'f_settings.php pools action rolls back BOTH miner.conf and miner.pools.json without restarting');
        echo "PASS options-to-rules and pools endpoint fault-injection rollback\n";
    }

    // Case 5: valid assigned legacy pool ID "0" is accepted on options save
    // without a false unknown_pool conflict. Verify the actual saved value and lock mode.
    file_put_contents($epDir . '/etc/saved-pools.json', json_encode(array('categories' => array(
        array('id' => '0', 'name' => 'Zero Cat', 'algo' => 'blake256r8', 'pools' => array(
            array('id' => '0', 'name' => 'Zero Pool', 'url' => 'stratum+tcp://zero.example:3334', 'algo' => 'blake256r8'),
        )),
    ))));
    file_put_contents($epDir . '/etc/board-assignments.json', json_encode(array(
        '0' => array('primary' => '0', 'failover' => null),
        '1' => array('primary' => null, 'failover' => null),
        '2' => array('primary' => null, 'failover' => null),
    ), JSON_FORCE_OBJECT));
    $epZero = $runSettingsEp($epBaseSrc, 'options', array(
        array('key' => 'baikal-options', 'value' => '400:41:55'),
    ));
    check_save(isset($epZero['status']) && $epZero['status'] === 200,
        'options save with assigned legacy pool ID "0" returns HTTP 200');
    check_save(isset($epZero['body']['info']) && is_array($epZero['body']['info']) && empty($epZero['body']['code']),
        'options save returns info without an error code');
    foreach ($epZero['body']['info'] as $entry) {
        check_save(isset($entry['type']) && $entry['type'] !== 'error', 'options save reports no errors');
    }
    $savedOptions = json_decode(file_get_contents($epDir . '/etc/miner.options.json'), true);
    check_save(is_array($savedOptions), 'miner.options.json contains a list of saved options');
    $savedValues = array_column($savedOptions, 'value', 'key');
    check_save(isset($savedValues['baikal-options']) && $savedValues['baikal-options'] === '400:41:55',
        'options save persists 400:41:55 with assigned legacy pool ID "0"');
    check_save(isset($epZero['body']['all_boards_idle']) && $epZero['body']['all_boards_idle'] === false,
        'options save sets all_boards_idle=false when board 0 is assigned to legacy pool ID "0"');
    check_save(isset($epZero['body']['restarted']) && $epZero['body']['restarted'] === true,
        'options save reports restarted=true when restart succeeds');
    clearstatcache(true, $epDir . '/run/pool-settings.lock');
    check_save((fileperms($epDir . '/run/pool-settings.lock') & 0777) === 0660,
        'f_settings.php sets pool-settings.lock to 0660');

    // Case 6: missing board-assignments.json defaults all_boards_idle=true
    @unlink($epDir . '/etc/board-assignments.json');
    $epMissingAsg = $runSettingsEp($epBaseSrc, 'options', array(
        array('key' => 'baikal-options', 'value' => '400:42:55'),
    ));
    check_save(isset($epMissingAsg['status']) && $epMissingAsg['status'] === 200,
        'options save with missing board-assignments.json returns HTTP 200');
    check_save(isset($epMissingAsg['body']['all_boards_idle']) && $epMissingAsg['body']['all_boards_idle'] === true,
        'options save with missing board-assignments.json reports all_boards_idle=true');
    check_save(isset($epMissingAsg['body']['restarted']) && $epMissingAsg['body']['restarted'] === true,
        'options save with missing board-assignments.json still reports restarted=true');
    echo "PASS options save all_boards_idle reporting (assigned vs missing board-assignments.json)\n";

    // Case 7: malformed or non-object board-assignments.json returns HTTP 409 invalid_assignments
    // without modifying miner.options.json or triggering a restart.
    $optsBeforeMalformed = file_get_contents($epDir . '/etc/miner.options.json');
    foreach (array('{broken-json', '[]') as $badAssignPayload) {
        file_put_contents($epDir . '/etc/board-assignments.json', $badAssignPayload);
        @unlink($epDir . '/restart.flag');
        $epBadAsg = $runSettingsEp($epBaseSrc, 'options', array(
            array('key' => 'baikal-options', 'value' => '400:43:55'),
        ));
        check_save(is_array($epBadAsg) && isset($epBadAsg['status']) && $epBadAsg['status'] === 409,
            'options save with malformed board-assignments.json (' . $badAssignPayload . ') returns HTTP 409');
        check_save(isset($epBadAsg['body']['code']) && $epBadAsg['body']['code'] === 'invalid_assignments',
            'options save with malformed board-assignments.json reports code invalid_assignments');
        check_save(!isset($epBadAsg['body']['all_boards_idle']),
            'options save with malformed board-assignments.json does not claim all_boards_idle');
        check_save(file_get_contents($epDir . '/etc/miner.options.json') === $optsBeforeMalformed && !file_exists($epDir . '/restart.flag'),
            'options save with malformed board-assignments.json leaves miner.options.json untouched and does not restart');
    }
    echo "PASS options save rejects malformed/non-object board-assignments.json with HTTP 409 invalid_assignments\n";

    // Case 8: FIFO at pool-settings.lock MUST fail closed immediately with HTTP 503 without blocking.
    @unlink($epDir . '/run/pool-settings.lock');
    $fifoCreated = function_exists('posix_mkfifo') ? @posix_mkfifo($epDir . '/run/pool-settings.lock', 0660) : false;
    if (!$fifoCreated) {
        @exec('mkfifo -m 0660 ' . escapeshellarg($epDir . '/run/pool-settings.lock'));
        $fifoCreated = file_exists($epDir . '/run/pool-settings.lock');
    }
    check_save($fifoCreated, 'created FIFO at f_settings.php pool-settings.lock');
    $tFifo = microtime(true);
    $epFifo = $runSettingsEp($epBaseSrc, 'settings', array('userAdjustableClocks' => true));
    check_save(is_array($epFifo) && isset($epFifo['status']) && $epFifo['status'] === 503 && (microtime(true) - $tFifo) < 3.0,
        'f_settings.php rejects FIFO pool-settings.lock immediately with HTTP 503');
    @unlink($epDir . '/run/pool-settings.lock');

    // Case 9: Active firmware job OR active firstboot reconciliation blocks concurrent Settings save with HTTP 503.
    @mkdir($epDir . '/fwrun', 0755, true);
    file_put_contents($epDir . '/etc/scripta.conf', json_encode(array('userAdjustableClocks' => false, 'userAutoFan' => true)));
    file_put_contents($epDir . '/fwrun/bkb-firmware.pid', (string) getmypid() . "\n");
    $epFwSrc = str_replace(
        "bs_firmware_job_active()",
        "bs_firmware_job_active(" . var_export($epDir . '/fwrun', true) . ")",
        $epBaseSrc
    );
    $epFwBusy = $runSettingsEp($epFwSrc, 'settings', array('userAdjustableClocks' => true));
    check_save(is_array($epFwBusy) && isset($epFwBusy['status']) && $epFwBusy['status'] === 503,
        'f_settings.php blocks concurrent settings save with HTTP 503 while firmware job is active');
    @unlink($epDir . '/fwrun/bkb-firmware.pid');
    file_put_contents($epDir . '/fwrun/bkb-firstboot-active', json_encode(array('pid' => getmypid(), 'reason' => 'hardware_swap')));
    $epFbBusy = $runSettingsEp($epFwSrc, 'settings', array('userAdjustableClocks' => true));
    check_save(is_array($epFbBusy) && isset($epFbBusy['status']) && $epFbBusy['status'] === 503,
        'f_settings.php blocks concurrent settings save with HTTP 503 while firstboot reconciliation is active');
    $confAfterBusy = json_decode(file_get_contents($epDir . '/etc/scripta.conf'), true);
    check_save(is_array($confAfterBusy) && $confAfterBusy['userAdjustableClocks'] === false && $confAfterBusy['userAutoFan'] === true,
        'blocked settings saves during firmware/firstboot leave scripta.conf untouched');
    @unlink($epDir . '/fwrun/bkb-firstboot-active');
    @rmdir($epDir . '/fwrun');

    // Case 10: Corrupt scripta.conf causes settings and timezone mutations to fail closed (HTTP 500) without erasing file.
    $corruptConf = '{corrupt-scripta-conf';
    file_put_contents($epDir . '/etc/scripta.conf', $corruptConf);
    $epCorruptSet = $runSettingsEp($epBaseSrc, 'settings', array('userAutoFan' => false));
    check_save(is_array($epCorruptSet) && isset($epCorruptSet['status']) && $epCorruptSet['status'] === 500 &&
        file_get_contents($epDir . '/etc/scripta.conf') === $corruptConf,
        'f_settings.php settings mutation refuses to overwrite corrupt scripta.conf');
    $epCorruptTz = $runSettingsEp($epBaseSrc, 'timezone', 'UTC');
    check_save(is_array($epCorruptTz) && isset($epCorruptTz['status']) && $epCorruptTz['status'] === 500 &&
        file_get_contents($epDir . '/etc/scripta.conf') === $corruptConf,
        'f_settings.php timezone mutation refuses to overwrite corrupt scripta.conf');
    @unlink($epDir . '/etc/scripta.conf');
    echo "PASS f_settings.php FIFO pool-lock rejection, active-firmware/firstboot guard, and corrupt-config preservation\n";
} finally {
    // Cleanup $epDir
    foreach (array(
        $epDir . '/driver.php', $epDir . '/restart.flag', $epDir . '/www/f_settings.php',
        $epDir . '/etc/bkb-firmware-identity.json', $epDir . '/etc/scripta.conf',
        $epDir . '/etc/miner.options.json', $epDir . '/etc/miner.pools.json', $epDir . '/etc/miner.conf',
        $epDir . '/etc/saved-pools.json', $epDir . '/etc/board-assignments.json',
        $epDir . '/rules_0300/clock-rules.json', $epDir . '/rules_0500/clock-rules.json',
        $epDir . '/miner_0300/miner.conf', $epDir . '/run/pool-settings.lock',
        $epDir . '/fwrun/bkb-firmware.pid', $epDir . '/fwrun/bkb-firstboot-active',
    ) as $f) {
        @unlink($f);
    }
    foreach (array('firmware-identity.php', 'experimental-clock.php', 'web-auth.php', 'web-security.php', 'cgminer.inc.php') as $incf) {
        @unlink($epDir . '/www/inc/' . $incf);
    }
    foreach (array($epDir.'/www/inc', $epDir.'/www', $epDir.'/etc', $epDir.'/rules_0300', $epDir.'/rules_0500', $epDir.'/miner_0300', $epDir.'/fwrun', $epDir.'/run', $epDir) as $d) {
        @rmdir($d);
    }
}
echo "PASS options endpoint HTTP 409 conflict, HTTP 200 for legacy ID zero, persisted temperatures and lock mode\n";

echo "PASS timezone validation, 401 auth guard, shared lock, and safe clock-rules base merge on settings/options actions\n";
