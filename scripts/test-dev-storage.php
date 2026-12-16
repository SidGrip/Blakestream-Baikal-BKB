<?php
require_once __DIR__ . '/../overlay/var/www/inc/diagnostic-logs.php';
require_once __DIR__ . '/../overlay/var/www/inc/experimental-clock.php';
function expect($ok, $message) { if (!$ok) { fwrite(STDERR, "FAIL $message\n"); exit(1); } }
$source = file_get_contents(__DIR__ . '/../overlay/var/www/f_dev.php');
function load_section($start, $end) {
    global $source;
    $a = strpos($source, $start); $b = strpos($source, $end, $a);
    expect($a !== false && $b > $a, 'function section exists');
    return substr($source, $a, $b - $a);
}
eval(load_section('function dev_recorder_specs()', 'function recorder_file_status('));
eval(load_section('function normalize_log_target(', 'function sgminer_log_paths_for_target('));
eval(load_section('function hashrate_history_target(', 'function persist_history_target('));
expect(sgminer_log_target(array()) === 'RAM', 'missing sgminer destination defaults to RAM');
expect(hashrate_history_target(array()) === 'RAM', 'missing hashrate destination defaults to RAM');
expect(hashrate_history_target(array('userChartsSaveTo' => 'SD')) === 'SD', 'explicit SD hashrate destination preserved');
expect(hashrate_history_target(array('userChartsSaveTo' => 'invalid')) === 'RAM', 'invalid hashrate destination defaults to RAM');
foreach (array(false, true) as $dev) {
    expect(sgminer_log_target(array('userDev' => $dev, 'userDevLogTarget' => 'SD')) === 'SD', 'SD choice independent of visibility');
}
foreach (array(null, '', 'invalid', array()) as $target) {
    expect(normalize_log_target($target) === 'RAM', 'invalid log target cannot select SD');
}
eval(load_section('function recorder_pool_waiting(', 'function recorder_status_rows('));
expect(recorder_pool_waiting(-1, 300, true, 10, ''), 'first boot waits before miner starts');
expect(recorder_pool_waiting(-1, 300, true, 7200, '20'), 'first miner start waits even after a delayed pool setup');
expect(recorder_pool_waiting(-1, 300, true, 7200, '360'), 'wait includes one scheduler tick');
expect(!recorder_pool_waiting(-1, 300, true, 7200, '361'), 'missing history becomes overdue after startup grace');
expect(!recorder_pool_waiting(901, 300, true, 20, '20'), 'existing stale history is not hidden by startup grace');
expect(!recorder_pool_waiting(0, 300, true, 20, '20'), 'first sample ends waiting');
expect(!recorder_pool_waiting(-1, 300, false, 20, '20'), 'stopped scheduler is not a normal wait');
expect(!recorder_pool_waiting(-1, 300, true, '', ''), 'missing uptime cannot grant unlimited grace');
expect(!recorder_pool_waiting(-1, 300, true, -1, 'unavailable'), 'invalid age cannot grant grace');
$health = load_section("case 'recorder_health':", "case 'recorder_run':");
expect(strpos($health, "if ($" . "err)") < strpos($health, 'recorder_pool_waiting('), 'reported errors take priority over waiting');
$present = array();
function fixture_is_file($path) { global $present; return in_array($path, $present, true); }
function storage_stat($name, $path, $cap = 0) {
    return array('name'=>$name, 'path'=>$path, 'size'=>fixture_is_file($path) ? 50 : 0, 'present'=>fixture_is_file($path), 'cap'=>$cap);
}
function storage_df($path) { return array(); }
function bs_measured_read() { return array('target'=>'RAM', 'bytes'=>0); }
$dev_activity_csrf = 'fixture';
eval(str_replace('is_file($path)', 'fixture_is_file($path)', load_section('function storage_recorder_files(', '// ---- Firmware /')));
$report = storage_report();
foreach (array('ram','sd') as $side) {
    $paths = array(); $ids = array();
    foreach ($report[$side] as $row) {
        if ($row['name'] === 'sgminer.log') expect($row['cap'] === 4194304, 'sgminer cap matches on both destinations');
        expect(!in_array($row['path'], $paths, true), 'no duplicate file path');
        $paths[] = $row['path'];
        if (isset($row['recorder_id'])) $ids[] = $row['recorder_id'];
    }
    sort($ids); expect($ids === array('clock','failover','hashrate','pool'), 'every recorder mapped on '.$side);
    foreach (bs_diagnostic_logs() as $name => $spec) {
        $found = array_values(array_filter($report[$side], function($row) use ($name) { return $row['name'] === $name; }));
        expect(count($found) === 1, 'one diagnostic row on '.$side.': '.$name);
        expect($found[0]['target'] === 'RAM' && $found[0]['target_key'] === $name, 'diagnostics default to RAM');
    }
}
$present[] = '/run/blakestream/clock-history-sd-buffer.json';
$report = storage_report();
$buffers = array_values(array_filter($report['ram'], function($row) {return $row['name']==='clock-history-sd-buffer.json';}));
expect(count($buffers) === 1 && $buffers[0]['recorder_id']==='clock', 'clock buffer included when present');
expect($buffers[0]['present'] && $report['ram_total_bytes']===50, 'buffer storage accounted for');
expect(!isset($buffers[0]['target_key']), 'buffer is not a separate configurable destination');
$added = storage_recorder_files(array(), '/opt/scripta/var/');
expect(count($added) === 4, 'missing recorder histories automatically added');
foreach ($added as $row) expect(isset($row['recorder_id']), 'new history maps back to recorder');

// // Run the storage_set_target, clear_*_history, and rollback probes inside isolated
// child PHP processes and assert both exit code 0 AND explicit completion sentinels so
// any future premature exit(0) inside an eval'd handler immediately fails this test.
$migTmp = sys_get_temp_dir() . '/bkb-dev-storage-mig-' . getmypid() . '-' . mt_rand(1000, 9999);
mkdir($migTmp . '/ram', 0700, true);
mkdir($migTmp . '/sd', 0700, true);
$migProbe = $migTmp . '/probe-storage.php';
$rbProbe = $migTmp . '/probe-rollback.php';
$clrProbe = $migTmp . '/probe-clears.php';
try {
    // Child Probe 1: real storage_set_target migration, locking, tie-breaking, SD buffer, and 0300 dir-sync rollback
    file_put_contents($migProbe, '<?php
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/diagnostic-logs.php', true) . ';
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/experimental-clock.php', true) . ';
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/firmware-identity.php', true) . ';
function expect($ok, $message) { if (!$ok) { fwrite(STDERR, "FAIL $message\n"); exit(1); } }
$migTmp = ' . var_export($migTmp, true) . ';
$migConf = $migTmp . "/scripta.conf";
$migPoolLock = $migTmp . "/pool-settings.lock";
$migHistLock = $migTmp . "/combined-history.lock";
$source = file_get_contents(' . var_export(__DIR__ . '/../overlay/var/www/f_dev.php', true) . ');
$a = strpos($source, "case \'storage_set_target\':");
$b = strpos($source, "case \'file_download\':", $a);
expect($a !== false && $b > $a, "storage_set_target section exists");
$storageCase = substr($source, $a, $b - $a);
$storageCase = str_replace(
    array(
        "file_get_contents(\'php://input\')",
        "exit;",
        "/run/blakestream/combined-history.lock",
        "/run/blakestream/",
        "/opt/scripta/var/",
    ),
    array(
        "\$GLOBALS[\'BKB_TEST_INPUT\']",
        "break;",
        $migHistLock,
        $migTmp . "/ram/",
        $migTmp . "/sd/",
    ),
    $storageCase
);
function firmware_acquire_pool_lock($path = null) { return bs_acquire_pool_settings_lock($GLOBALS["BKB_TEST_MIG_POOL_LOCK"]); }
function bs_measured_authorized($m, $b, $c) { return true; }
function bs_measured_command($a, $t) { return array("ok" => true); }
$runStorageTarget = function ($body, $confOverride = null) use ($storageCase, $migConf, $migPoolLock) {
    $SCRIPTA_CONF = $confOverride !== null ? $confOverride : $migConf;
    $dev_activity_csrf = "fixture";
    $GLOBALS["BKB_TEST_MIG_POOL_LOCK"] = $migPoolLock;
    $GLOBALS["BKB_TEST_INPUT"] = json_encode($body);
    ob_start();
    eval("switch (\"storage_set_target\") { " . $storageCase . " }");
    return json_decode(ob_get_clean(), true);
};

// 1) Busy history recorder lock rejects migration without changing scripta.conf or touching files.
file_put_contents($migConf, json_encode(array("userChartsSaveTo" => "RAM")));
file_put_contents($migTmp . "/ram/hashrate-history.json", "{\"samples\":[1]}");
$heldHist = fopen($migHistLock, "c+b");
expect($heldHist !== false && flock($heldHist, LOCK_EX | LOCK_NB), "acquire combined-history lock");
$busyRes = $runStorageTarget(array("file" => "hashrate-history.json", "target" => "SD"));
expect(is_array($busyRes) && empty($busyRes["ok"]) && strpos($busyRes["error"], "History recorder is busy") !== false,
       "held history lock rejects migration cleanly");
expect(json_decode(file_get_contents($migConf), true)["userChartsSaveTo"] === "RAM", "busy migration leaves config unchanged");
expect(file_exists($migTmp . "/ram/hashrate-history.json"), "busy migration preserves source file");
flock($heldHist, LOCK_UN);
fclose($heldHist);

// 2) Newer existing destination is NOT overwritten by older source, and obsolete source is cleaned up.
file_put_contents($migTmp . "/ram/hashrate-history.json", "{\"version\":\"old-ram\"}");
file_put_contents($migTmp . "/sd/hashrate-history.json", "{\"version\":\"newer-sd\"}");
touch($migTmp . "/ram/hashrate-history.json", time() - 120);
touch($migTmp . "/sd/hashrate-history.json", time() - 5);
$keepNewRes = $runStorageTarget(array("file" => "hashrate-history.json", "target" => "SD"));
expect(is_array($keepNewRes) && !empty($keepNewRes["ok"]), "switch to SD with newer SD file succeeds");
expect(file_get_contents($migTmp . "/sd/hashrate-history.json") === "{\"version\":\"newer-sd\"}",
       "older RAM copy never overwrites newer SD destination");
expect(!file_exists($migTmp . "/ram/hashrate-history.json"), "obsolete RAM source cleaned after durable commit");
expect(json_decode(file_get_contents($migConf), true)["userChartsSaveTo"] === "SD", "config switched to SD");

// 3) Copy failure (symlinked destination) returns ok=false, keeps config unchanged, and retains source.
symlink($migTmp . "/conf-target", $migTmp . "/ram/hashrate-history.json");
$failCopyRes = $runStorageTarget(array("file" => "hashrate-history.json", "target" => "RAM"));
expect(is_array($failCopyRes) && empty($failCopyRes["ok"]), "unsafe destination fails migration cleanly");
expect(json_decode(file_get_contents($migConf), true)["userChartsSaveTo"] === "SD", "failed migration keeps config unchanged");
expect(file_get_contents($migTmp . "/sd/hashrate-history.json") === "{\"version\":\"newer-sd\"}", "failed migration retains SD source");
@unlink($migTmp . "/ram/hashrate-history.json");

// 4) same-second mtime tie favors the currently configured active source over $dst.
$sameSec = time() - 2;
file_put_contents($migConf, json_encode(array("userChartsSaveTo" => "RAM")));
file_put_contents($migTmp . "/ram/hashrate-history.json", "{\"version\":\"live-ram-same-sec\"}");
file_put_contents($migTmp . "/sd/hashrate-history.json", "{\"version\":\"interrupted-sd-same-sec\"}");
touch($migTmp . "/ram/hashrate-history.json", $sameSec);
touch($migTmp . "/sd/hashrate-history.json", $sameSec);
$tieRes = $runStorageTarget(array("file" => "hashrate-history.json", "target" => "SD"));
expect(is_array($tieRes) && !empty($tieRes["ok"]) && !empty($tieRes["migrated"]), "same-second tie migrates active RAM source to SD");
expect(file_get_contents($migTmp . "/sd/hashrate-history.json") === "{\"version\":\"live-ram-same-sec\"}",
       "same-second tie preserves active RAM update instead of stale SD destination");
expect(!file_exists($migTmp . "/ram/hashrate-history.json"), "old RAM copy cleaned after same-second migration commit");

// 4b) (clock-history SD buffer): same-second tie favors active SD buffer.
$bufSec = time() - 2;
file_put_contents($migConf, json_encode(array("userPersistClockHistory" => true)));
file_put_contents($migTmp . "/ram/clock-history-sd-buffer.json", "{\"version\":\"live-sd-buffer\"}");
file_put_contents($migTmp . "/sd/clock-history.json", "{\"version\":\"flushed-sd\"}");
file_put_contents($migTmp . "/ram/clock-history.json", "{\"version\":\"stale-ram\"}");
touch($migTmp . "/ram/clock-history-sd-buffer.json", $bufSec);
touch($migTmp . "/sd/clock-history.json", $bufSec);
touch($migTmp . "/ram/clock-history.json", $bufSec);
$bufRes = $runStorageTarget(array("file" => "clock-history.json", "target" => "RAM"));
expect(is_array($bufRes) && !empty($bufRes["ok"]) && !empty($bufRes["migrated"]), "clock-history SD->RAM favors active SD buffer on same-second tie");
expect(file_get_contents($migTmp . "/ram/clock-history.json") === "{\"version\":\"live-sd-buffer\"}",
       "clock-history SD buffer content preserved over stale SD/RAM copies");
expect(!file_exists($migTmp . "/sd/clock-history.json") && !file_exists($migTmp . "/ram/clock-history-sd-buffer.json"),
       "obsolete SD copy and SD buffer removed after durable commit");

// 4c) clearing an inactive SD file to 0 bytes (newer mtime) must NOT erase populated
// active RAM history during RAM->SD migration, while an intentional active clear IS preserved.
file_put_contents($migConf, json_encode(array("userPersistPoolHistory" => false)));
file_put_contents($migTmp . "/ram/pool-history.json", "{\"version\":2,\"pools\":{\"p1\":{}}}");
file_put_contents($migTmp . "/sd/pool-history.json", "");
touch($migTmp . "/ram/pool-history.json", time() - 60);
touch($migTmp . "/sd/pool-history.json", time() - 1);
$h1Res = $runStorageTarget(array("file" => "pool-history.json", "target" => "SD"));
expect(is_array($h1Res) && !empty($h1Res["ok"]) && !empty($h1Res["migrated"]), "inactive 0-byte SD copy does not block migrating populated active RAM");
expect(file_get_contents($migTmp . "/sd/pool-history.json") === "{\"version\":2,\"pools\":{\"p1\":{}}}",
       "populated active RAM history survives inactive 0-byte SD clear on migration");
expect(!file_exists($migTmp . "/ram/pool-history.json"), "old RAM source retired after durable commit");

// Intentional clear of active SD copy (0 bytes, newer mtime) with older populated RAM copy preserves empty state on SD->RAM.
file_put_contents($migConf, json_encode(array("userPersistPoolHistory" => true)));
file_put_contents($migTmp . "/sd/pool-history.json", "");
file_put_contents($migTmp . "/ram/pool-history.json", "{\"version\":2,\"pools\":{\"stale\":{}}}");
touch($migTmp . "/ram/pool-history.json", time() - 60);
touch($migTmp . "/sd/pool-history.json", time() - 1);
$h1ClearRes = $runStorageTarget(array("file" => "pool-history.json", "target" => "RAM"));
expect(is_array($h1ClearRes) && !empty($h1ClearRes["ok"]) && !empty($h1ClearRes["migrated"]), "intentional active 0-byte clear migrates cleanly");
expect(file_get_contents($migTmp . "/ram/pool-history.json") === "",
       "intentional active 0-byte clear is not overwritten by older inactive RAM copy");

// 4d) 0-byte RAM-cleared clock-history-sd-buffer.json with newer mtime must NOT erase
// populated SD clock-history.json during SD->RAM migration.
file_put_contents($migConf, json_encode(array("userPersistClockHistory" => true)));
file_put_contents($migTmp . "/sd/clock-history.json", "{\"version\":3,\"runs\":[{\"id\":\"sd-keep\"}]}");
file_put_contents($migTmp . "/ram/clock-history-sd-buffer.json", "");
@unlink($migTmp . "/ram/clock-history.json");
touch($migTmp . "/sd/clock-history.json", time() - 60);
touch($migTmp . "/ram/clock-history-sd-buffer.json", time() - 1);
$h3BufRes = $runStorageTarget(array("file" => "clock-history.json", "target" => "RAM"));
expect(is_array($h3BufRes) && !empty($h3BufRes["ok"]) && !empty($h3BufRes["migrated"]), "0-byte clock SD buffer does not overwrite populated SD clock history");
expect(file_get_contents($migTmp . "/ram/clock-history.json") === "{\"version\":3,\"runs\":[{\"id\":\"sd-keep\"}]}",
       "populated SD clock history survives 0-byte clock-history-sd-buffer.json on migration");
expect(!file_exists($migTmp . "/sd/clock-history.json") && !file_exists($migTmp . "/ram/clock-history-sd-buffer.json"),
       "old SD clock history and 0-byte SD buffer removed after durable commit");

// 4e) Reverse migration (RAM -> SD) with absent RAM clock history, populated SD clock history,
//     and a newer 0-byte clock-history-sd-buffer.json must preserve the populated SD history.
file_put_contents($migConf, json_encode(array("userPersistClockHistory" => false)));
@unlink($migTmp . "/ram/clock-history.json");
file_put_contents($migTmp . "/sd/clock-history.json", "{\"version\":3,\"runs\":[{\"id\":\"sd-keep-reverse\"}]}");
file_put_contents($migTmp . "/ram/clock-history-sd-buffer.json", "");
touch($migTmp . "/sd/clock-history.json", time() - 60);
touch($migTmp . "/ram/clock-history-sd-buffer.json", time() - 1);
$revBufRes = $runStorageTarget(array("file" => "clock-history.json", "target" => "SD"));
expect(is_array($revBufRes) && !empty($revBufRes["ok"]), "RAM->SD migration succeeds without letting 0-byte SD buffer overwrite SD");
expect(file_get_contents($migTmp . "/sd/clock-history.json") === "{\"version\":3,\"runs\":[{\"id\":\"sd-keep-reverse\"}]}",
       "RAM->SD migration preserves populated SD clock history over newer 0-byte SD buffer");
expect(!file_exists($migTmp . "/ram/clock-history-sd-buffer.json"),
       "obsolete 0-byte SD buffer removed after durable RAM->SD commit");

// 4f) Sole populated history file with a negative (pre-1970) mtime must still be selected
//     and copied during migration rather than skipped and unlinked.
file_put_contents($migConf, json_encode(array("userPersistPoolHistory" => false)));
file_put_contents($migTmp . "/ram/pool-history.json", "{\"version\":2,\"pools\":{\"neg\":{}}}");
@unlink($migTmp . "/sd/pool-history.json");
touch($migTmp . "/ram/pool-history.json", -10);
$negRes = $runStorageTarget(array("file" => "pool-history.json", "target" => "SD"));
expect(is_array($negRes) && !empty($negRes["ok"]) && !empty($negRes["migrated"]),
       "negative-mtime history source is migrated instead of skipped");
expect(file_get_contents($migTmp . "/sd/pool-history.json") === "{\"version\":2,\"pools\":{\"neg\":{}}}",
       "negative-mtime history payload preserved in destination");
expect(!file_exists($migTmp . "/ram/pool-history.json"),
       "old negative-mtime RAM source cleaned after durable copy");

// 5) Real filesystem 0300 dir-sync failure test (when non-root).
$canTestPerms = !function_exists("posix_geteuid") || posix_geteuid() !== 0;
if ($canTestPerms) {
    $syncConfDir = $migTmp . "/conf0300";
    mkdir($syncConfDir, 0755, true);
    $syncConf = $syncConfDir . "/scripta.conf";
    $origConfBytes = json_encode(array("userChartsSaveTo" => "RAM"));
    file_put_contents($syncConf, $origConfBytes);
    file_put_contents($migTmp . "/ram/hashrate-history.json", "{\"version\":\"ram-before-dirsync-fail\"}");
    @unlink($migTmp . "/sd/hashrate-history.json");
    chmod($syncConfDir, 0300);
    try {
        $syncFailRes = $runStorageTarget(array("file" => "hashrate-history.json", "target" => "SD"), $syncConf);
    } finally {
        chmod($syncConfDir, 0755);
    }
    expect(is_array($syncFailRes) && empty($syncFailRes["ok"]) &&
           !empty($syncFailRes["rollback_sync_failed"]) && empty($syncFailRes["rollback_failed"]),
           "post-rename dir-sync failure reports rollback_sync_failed honestly");
    expect(file_get_contents($syncConf) === $origConfBytes,
           "post-rename dir-sync failure rolls back scripta.conf to previous target");
    expect(file_exists($migTmp . "/ram/hashrate-history.json"),
           "post-rename dir-sync failure retains original RAM source");
    @unlink($syncConf);
    @rmdir($syncConfDir);
}
echo "MIGRATION_PROBE_OK\n";
');
    $out1 = array(); $rc1 = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($migProbe), $out1, $rc1);
    expect($rc1 === 0 && trim(implode("\n", $out1)) === 'MIGRATION_PROBE_OK',
           'storage_set_target child probe completed without premature exit: ' . implode(' | ', $out1));

    // Child Probe 2: deterministic rollback_failed vs rollback_sync_failed (runs identically even as root!)
    file_put_contents($rbProbe, '<?php
function bs_write_bytes_durable_atomic($path, $bytes, $mode = 0664, $require_dir_sync = true, &$published = null) {
    $call = ++$GLOBALS["RB_CALL"];
    $modeKey = $GLOBALS["RB_MODE"];
    if ($call === 1) {
        file_put_contents($path, $bytes);
        $published = true;
        return false; // primary write published before dir-sync failed
    }
    if ($modeKey === "rollback_sync_failed") {
        file_put_contents($path, $bytes);
        $published = true;
        return false; // rollback published but dir-sync failed
    }
    $published = false;
    return false; // rollback itself failed before publish
}
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/diagnostic-logs.php', true) . ';
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/experimental-clock.php', true) . ';
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/firmware-identity.php', true) . ';
function expect($ok, $message) { if (!$ok) { fwrite(STDERR, "FAIL $message\n"); exit(1); } }
$migTmp = ' . var_export($migTmp, true) . ';
$migConf = $migTmp . "/rb-scripta.conf";
$migPoolLock = $migTmp . "/rb-pool.lock";
$migHistLock = $migTmp . "/rb-hist.lock";
$source = file_get_contents(' . var_export(__DIR__ . '/../overlay/var/www/f_dev.php', true) . ');
$a = strpos($source, "case \'storage_set_target\':");
$b = strpos($source, "case \'file_download\':", $a);
$storageCase = str_replace(
    array("file_get_contents(\'php://input\')", "exit;", "/run/blakestream/combined-history.lock", "/run/blakestream/", "/opt/scripta/var/"),
    array("\$GLOBALS[\'BKB_TEST_INPUT\']", "break;", $migHistLock, $migTmp . "/ram/", $migTmp . "/sd/"),
    substr($source, $a, $b - $a)
);
function firmware_acquire_pool_lock($path = null) { return bs_acquire_pool_settings_lock($GLOBALS["BKB_TEST_MIG_POOL_LOCK"]); }
function bs_measured_authorized($m, $b, $c) { return true; }
function bs_measured_command($a, $t) { return array("ok" => true); }
foreach (array("rollback_sync_failed", "rollback_failed") as $rbMode) {
    $orig = json_encode(array("userChartsSaveTo" => "RAM"));
    file_put_contents($migConf, $orig);
    file_put_contents($migTmp . "/ram/hashrate-history.json", "{\"v\":\"keep\"}");
    @unlink($migTmp . "/sd/hashrate-history.json");
    $GLOBALS["RB_CALL"] = 0;
    $GLOBALS["RB_MODE"] = $rbMode;
    $GLOBALS["BKB_TEST_MIG_POOL_LOCK"] = $migPoolLock;
    $GLOBALS["BKB_TEST_INPUT"] = json_encode(array("file" => "hashrate-history.json", "target" => "SD"));
    $SCRIPTA_CONF = $migConf;
    $dev_activity_csrf = "fixture";
    ob_start();
    eval("switch (\"storage_set_target\") { " . $storageCase . " }");
    $res = json_decode(ob_get_clean(), true);
    expect(is_array($res) && empty($res["ok"]), $rbMode . " returns ok=false");
    expect($GLOBALS["RB_CALL"] === 2, $rbMode . " invoked rollback write");
    if ($rbMode === "rollback_sync_failed") {
        expect(!empty($res["rollback_sync_failed"]) && empty($res["rollback_failed"]), "rollback_sync_failed flag set accurately");
        expect(file_get_contents($migConf) === $orig, "rollback_sync_failed restored config bytes");
    } else {
        expect(!empty($res["rollback_failed"]) && empty($res["rollback_sync_failed"]), "rollback_failed flag set accurately");
    }
    expect(file_exists($migTmp . "/ram/hashrate-history.json"), $rbMode . " retains original source file");
}
echo "ROLLBACK_PROBE_OK\n";
');
    $out2 = array(); $rc2 = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($rbProbe), $out2, $rc2);
    expect($rc2 === 0 && trim(implode("\n", $out2)) === 'ROLLBACK_PROBE_OK',
           'storage rollback probe completed cleanly: ' . implode(' | ', $out2));

    // Child Probe 3: behavioral lock-contention, post-lock reload, and corrupt-config fail-closed tests
    // for clear_pool_history, clear_failover_history, clear_clock_history, and clear_clock_run.
    file_put_contents($clrProbe, '<?php
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/experimental-clock.php', true) . ';
require_once ' . var_export(__DIR__ . '/../overlay/var/www/inc/firmware-identity.php', true) . ';
function expect($ok, $message) { if (!$ok) { fwrite(STDERR, "FAIL $message\n"); exit(1); } }
$migTmp = ' . var_export($migTmp, true) . ';
$RAM = $migTmp . "/ram";
$SD = $migTmp . "/sd";
$SCRIPTA_CONF = $migTmp . "/clr-scripta.conf";
$HIST_LOCK = $RAM . "/combined-history.lock";
$bsSrc = file_get_contents(' . var_export(__DIR__ . '/../overlay/var/www/f_blakestream.php', true) . ');
$fnA = strpos($bsSrc, "function _bs_reload_persist_cfg(");
$fnB = strpos($bsSrc, "\$POOL_HISTORY =", $fnA);
eval(str_replace(array("/opt/scripta/var", "/run/blakestream"), array($SD, $RAM), substr($bsSrc, $fnA, $fnB - $fnA)));
$chIncDir = ' . var_export(__DIR__ . '/../overlay/var/www/inc', true) . ';
$chSrc = file_get_contents($chIncDir . "/clock-history-stream.php");
eval(str_replace(array("<?php", "__DIR__", "/run/blakestream/combined-history.lock"), array("", var_export($chIncDir, true), $HIST_LOCK), $chSrc));
function write_json_file($path, $data) { return file_put_contents($path, json_encode($data)) !== false; }
function get_payload() { return $GLOBALS["BKB_CLR_PAYLOAD"]; }
function extract_case($src, $startTok, $endTok) {
    $a = strpos($src, $startTok); $b = strpos($src, $endTok, $a);
    expect($a !== false && $b > $a, "extract " . $startTok);
    return str_replace("require_once __DIR__ . \'/inc/clock-history-stream.php\';", "", substr($src, $a, $b - $a));
}
$cases = array(
    "clear_pool_history" => extract_case($bsSrc, "case \'clear_pool_history\':", "case \'load_hashrate_history\':"),
    "clear_failover_history" => extract_case($bsSrc, "case \'clear_failover_history\':", "case \'load_clock_history\':"),
    "clear_clock_history" => extract_case($bsSrc, "case \'clear_clock_history\':", "case \'clear_clock_run\':"),
    "clear_clock_run" => extract_case($bsSrc, "case \'clear_clock_run\':", "case \'sysstats\':"),
);
$runClear = function ($action, $payload = null) use ($cases, $RAM, $SD, $SCRIPTA_CONF) {
    $RUNTIME_DIR = $RAM;
    $VAR = $SD;
    $CLOCK_HISTORY_RAM = $RAM . "/clock-history.json";
    $CLOCK_HISTORY_SD = $SD . "/clock-history.json";
    $CLOCK_HISTORY_SD_BUFFER = $RAM . "/clock-history-sd-buffer.json";
    // Intentionally stale pre-lock RAM state to verify post-lock reload selects SD!
    $CLOCK_HISTORY_PERSIST_SD = false;
    $CLOCK_HISTORY_READ = $CLOCK_HISTORY_RAM;
    $GLOBALS["BKB_CLR_PAYLOAD"] = $payload;
    $response = null;
    eval("switch (\$action) { " . $cases[$action] . " }");
    return $response;
};
$seedBoard = array("id" => 0, "summary" => array(
    "count" => 1, "min_temp" => 40, "max_temp" => 42, "sum_temp" => 41, "sum_mhs" => 50000,
    "accepted_delta" => 10, "rejected_delta" => 0, "hw_delta" => 0,
));
$seedClock = json_encode(array("version" => 3, "step_seconds" => 600, "updated" => 1000, "runs" => array(
    array("id" => "rk1", "start_ts" => 100, "end_ts" => 200, "boards" => array($seedBoard)),
    array("id" => "rk2", "start_ts" => 300, "end_ts" => 400, "boards" => array($seedBoard)),
)));
$seedPool = json_encode(array("version" => 2, "pools" => array("p1" => array("name" => "Pool 1")), "updated" => 1000));
$seedFailover = json_encode(array("version" => 1, "updated" => 1000, "open" => array(), "events" => array(array("board_id" => 0, "start_ts" => 100, "end_ts" => 200))));

// A) Held combined-history.lock rejects all four clear operations without touching files.
file_put_contents($SCRIPTA_CONF, json_encode(array("userPersistPoolHistory" => true, "userPersistFailoverHistory" => true, "userPersistClockHistory" => true)));
file_put_contents($SD . "/pool-history.json", $seedPool);
file_put_contents($SD . "/failover-events.json", $seedFailover);
file_put_contents($SD . "/clock-history.json", $seedClock);
$hlock = fopen($HIST_LOCK, "c+b");
expect($hlock !== false && flock($hlock, LOCK_EX | LOCK_NB), "lock combined-history.lock for clear contention test");
foreach (array("clear_pool_history", "clear_failover_history", "clear_clock_history", "clear_clock_run") as $act) {
    $res = $runClear($act, array("start_ts" => 100, "end_ts" => 200, "run_key" => "rk1"));
    expect(is_array($res) && empty($res["ok"]) && !empty($res["error"]), $act . " fails cleanly while combined-history.lock is held");
}
expect(file_get_contents($SD . "/pool-history.json") === $seedPool, "held lock preserves pool-history.json");
expect(file_get_contents($SD . "/failover-events.json") === $seedFailover, "held lock preserves failover-events.json");
expect(file_get_contents($SD . "/clock-history.json") === $seedClock, "held lock preserves clock-history.json");
flock($hlock, LOCK_UN);
fclose($hlock);

// B) Corrupt scripta.conf fails closed without clearing SD or creating RAM files!
file_put_contents($SCRIPTA_CONF, "{corrupt json");
@unlink($RAM . "/pool-history.json");
@unlink($RAM . "/failover-events.json");
@unlink($RAM . "/clock-history.json");
@unlink($RAM . "/clock-history-sd-buffer.json");
foreach (array("clear_pool_history", "clear_failover_history", "clear_clock_history", "clear_clock_run") as $act) {
    $res = $runClear($act, array("start_ts" => 100, "end_ts" => 200, "run_key" => "rk1"));
    expect(is_array($res) && empty($res["ok"]) && !empty($res["error"]), $act . " fails closed on corrupt scripta.conf");
}
expect(file_get_contents($SD . "/pool-history.json") === $seedPool, "corrupt config preserves SD pool-history.json");
expect(file_get_contents($SD . "/failover-events.json") === $seedFailover, "corrupt config preserves SD failover-events.json");
expect(file_get_contents($SD . "/clock-history.json") === $seedClock, "corrupt config preserves SD clock-history.json");
expect(!file_exists($RAM . "/pool-history.json") && !file_exists($RAM . "/failover-events.json") && !file_exists($RAM . "/clock-history.json"),
       "corrupt config never silently falls back to RAM");

// B2) malformed non-boolean persistence fields fail closed without clearing SD or RAM!
file_put_contents($SCRIPTA_CONF, json_encode(array(
    "userPersistPoolHistory" => "false",
    "userPersistFailoverHistory" => 1,
    "userPersistClockHistory" => array("bad"),
)));
foreach (array("clear_pool_history", "clear_failover_history", "clear_clock_history", "clear_clock_run") as $act) {
    $res = $runClear($act, array("start_ts" => 100, "end_ts" => 200, "run_key" => "rk1"));
    expect(is_array($res) && empty($res["ok"]) && !empty($res["error"]), $act . " rejects malformed non-boolean persistence field");
}
expect(file_get_contents($SD . "/pool-history.json") === $seedPool, "malformed bool preserves SD pool-history.json");
expect(file_get_contents($SD . "/failover-events.json") === $seedFailover, "malformed bool preserves SD failover-events.json");
expect(file_get_contents($SD . "/clock-history.json") === $seedClock, "malformed bool preserves SD clock-history.json");
expect(!file_exists($RAM . "/pool-history.json") && !file_exists($RAM . "/failover-events.json") && !file_exists($RAM . "/clock-history.json"),
       "malformed bool never creates RAM fallback files");

// C) Post-lock config reload: even with pre-lock state pointing to RAM, live SD config clears SD!
file_put_contents($SCRIPTA_CONF, json_encode(array("userPersistPoolHistory" => true, "userPersistFailoverHistory" => true, "userPersistClockHistory" => true)));
file_put_contents($RAM . "/pool-history.json", $seedPool);
file_put_contents($RAM . "/failover-events.json", $seedFailover);
file_put_contents($RAM . "/clock-history.json", $seedClock);
$r1 = $runClear("clear_pool_history");
$r2 = $runClear("clear_failover_history");
$r3 = $runClear("clear_clock_run", array("start_ts" => 100, "end_ts" => 200, "run_key" => "rk1"));
expect(!empty($r1["ok"]) && !empty($r2["ok"]) && !empty($r3["ok"]), "post-lock SD clears succeed");
expect(empty(json_decode(file_get_contents($SD . "/pool-history.json"), true)["pools"]), "clear_pool_history cleared live SD target");
expect(empty(json_decode(file_get_contents($SD . "/failover-events.json"), true)["events"]), "clear_failover_history cleared live SD target");
$sdRunsAfter = json_decode(file_get_contents($SD . "/clock-history.json"), true)["runs"];
expect(count($sdRunsAfter) === 1 && $sdRunsAfter[0]["id"] === "rk2", "clear_clock_run cleared rk1 from live SD target");
expect(file_get_contents($RAM . "/pool-history.json") === $seedPool, "clear_pool_history did not touch stale RAM copy");
expect(file_get_contents($RAM . "/failover-events.json") === $seedFailover, "clear_failover_history did not touch stale RAM copy");
expect(file_get_contents($RAM . "/clock-history.json") === $seedClock, "clear_clock_run did not touch stale RAM copy");
file_put_contents($SD . "/clock-history.json", $seedClock);
$r4 = $runClear("clear_clock_history");
expect(!empty($r4["ok"]) && empty(json_decode(file_get_contents($SD . "/clock-history.json"), true)["runs"]),
       "clear_clock_history cleared live SD target after lock reload");
expect(file_get_contents($RAM . "/clock-history.json") === $seedClock, "clear_clock_history did not touch stale RAM copy");
// D) _bs_select_clock_sd_read ignores a newer 0-byte RAM-cleared clock-history-sd-buffer.json
// when SD clock-history.json is populated, and clear_clock_run preserves rk2.
file_put_contents($SCRIPTA_CONF, json_encode(array("userPersistClockHistory" => true)));
file_put_contents($SD . "/clock-history.json", $seedClock);
file_put_contents($RAM . "/clock-history-sd-buffer.json", "");
touch($SD . "/clock-history.json", time() - 60);
touch($RAM . "/clock-history-sd-buffer.json", time() - 1);
expect(_bs_select_clock_sd_read($RAM . "/clock-history-sd-buffer.json", $SD . "/clock-history.json") === $SD . "/clock-history.json",
       "_bs_select_clock_sd_read ignores 0-byte buffer when SD clock history is populated");
$r5 = $runClear("clear_clock_run", array("start_ts" => 100, "end_ts" => 200, "run_key" => "rk1"));
$sdRunsH3 = json_decode(file_get_contents($SD . "/clock-history.json"), true)["runs"];
expect(!empty($r5["ok"]) && count($sdRunsH3) === 1 && $sdRunsH3[0]["id"] === "rk2",
       "clear_clock_run reads populated SD clock history despite newer 0-byte buffer");
echo "CLEAR_PROBE_OK\n";
');
    $out3 = array(); $rc3 = 1;
    exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($clrProbe), $out3, $rc3);
    expect($rc3 === 0 && trim(implode("\n", $out3)) === 'CLEAR_PROBE_OK',
           'history clear behavioral probe completed cleanly: ' . implode(' | ', $out3));

    // Static guard checks for recorder_run & storage_clear lock path
    $runSection = load_section("case 'recorder_run':", "case 'state_snapshot':");
    expect(strpos($runSection, "array('hashrate', 'failover', 'clock', 'pool')") !== false &&
           strpos($runSection, '/run/blakestream/combined-history.lock') !== false &&
           strpos($runSection, '/tmp/blakestream-combined-history.lock') === false,
           'recorder_run locks all four history recorders with /run/blakestream/combined-history.lock');
    $clearSection = load_section("case 'storage_clear':", "case 'log_prune':");
    expect(strpos($clearSection, "bs_acquire_history_lock('/run/blakestream/combined-history.lock')") !== false,
           'storage_clear and storage_clear_all acquire /run/blakestream/combined-history.lock');
    expect(strpos($clearSection, 'if (!is_array($cfg_ca) || $clock_sd_active) continue;') !== false,
           'storage_clear_all RAM preserves clock-history-sd-buffer.json when SD clock persistence is enabled or unreadable');
    $chSrc = file_get_contents(__DIR__ . '/../overlay/var/www/inc/clock-history-stream.php');
    expect(strpos($chSrc, "\$st2['dev'] !== \$fst['dev'] || \$st2['ino'] !== \$fst['ino']") !== false,
           'clock-history-stream verifies lock descriptor device and inode against pathname');

    // verify malformed persistence strings ("false", "invalid") consistently select RAM
    // across f_dev.php persist_history_target and f_blakestream.php hashrate/persist readers.
    eval(load_section('function persist_history_target(', 'function history_path_for_target('));
    expect(persist_history_target(array('userPersistPoolHistory' => 'false'), 'userPersistPoolHistory') === 'RAM',
           'f_dev persist_history_target treats string "false" as RAM');
    expect(persist_history_target(array('userPersistPoolHistory' => true), 'userPersistPoolHistory') === 'SD',
           'f_dev persist_history_target treats bool true as SD');
    $bsSrc = file_get_contents(__DIR__ . '/../overlay/var/www/f_blakestream.php');
    expect(strpos($bsSrc, "(\$_charts_saveto === 'SD') ? '/opt/scripta/var' : '/run/blakestream'") !== false,
           'f_blakestream hashrate reader defaults malformed userChartsSaveTo to RAM');

    // recorder_file_status() must report a sole populated negative-mtime RAM file instead of
    // zero bytes, age -1, and the absent SD fallback path.
    eval(load_section('function recorder_file_status(', 'function recorder_journal_tag('));
    $negDiagSd = $migTmp . '/sd/neg-diag-missing.json';
    $negDiagRam = $migTmp . '/ram/neg-diag-present.json';
    @unlink($negDiagSd);
    file_put_contents($negDiagRam, '{"ok":true}');
    touch($negDiagRam, -10);
    $negDiagSt = recorder_file_status(array($negDiagSd, $negDiagRam));
    expect($negDiagSt['path'] === $negDiagRam && !empty($negDiagSt['present']) && $negDiagSt['size'] === 11 &&
           $negDiagSt['mtime'] === -10 && $negDiagSt['age_sec'] > 0,
           'recorder_file_status reports negative-mtime RAM history accurately');
    // Epoch-zero mtime must display as a real timestamp (not 'missing') in recorder_mtime_text()
    eval(load_section('function recorder_mtime_text(', 'function recorder_clean_pool_url('));
    touch($negDiagRam, 0);
    $zeroDiagSt = recorder_file_status(array($negDiagSd, $negDiagRam));
    expect(!empty($zeroDiagSt['present']) && $zeroDiagSt['mtime'] === 0 && $zeroDiagSt['age_sec'] > 0,
           'recorder_file_status marks epoch-zero file present');
    expect(recorder_mtime_text($zeroDiagSt['mtime'], $zeroDiagSt['present']) !== 'missing',
           'recorder_mtime_text formats present epoch-zero timestamp instead of missing');
    expect(recorder_mtime_text(0, false) === 'missing',
           'recorder_mtime_text still displays missing when file is absent');
    @unlink($negDiagRam);
} finally {
    foreach (array('ram', 'sd') as $d) {
        foreach (glob($migTmp . '/' . $d . '/*') as $f) @unlink($f);
        @rmdir($migTmp . '/' . $d);
    }
    foreach (glob($migTmp . '/*') as $f) @unlink($f);
    @rmdir($migTmp);
}

echo "PASS all recorder histories mapped to storage rows, existing clock buffer included, no duplicate files\n";
