<?php
require_once __DIR__ . '/../overlay/var/www/inc/experimental-clock.php';
function expect($ok, $message) { if (!$ok) { fwrite(STDERR, "FAIL $message\n"); exit(1); } }
expect(function_exists('bs_write_bytes_durable_atomic'), 'production durable-write helper loaded');
$tmp = sys_get_temp_dir() . '/bkb-diagnostic-' . uniqid();
mkdir($tmp); mkdir($tmp . '/ram'); mkdir($tmp . '/sd');
register_shutdown_function(function() use ($tmp) {
    foreach (array('ram','sd') as $dir) {
        foreach (glob($tmp . '/' . $dir . '/*') as $file) unlink($file);
        rmdir($tmp . '/' . $dir);
    }
    foreach (glob($tmp . '/*') as $file) unlink($file);
    rmdir($tmp);
});
$source = file_get_contents(__DIR__ . '/../overlay/var/www/inc/diagnostic-logs.php');
eval(str_replace(array('<?php', '/run/blakestream/', '/opt/scripta/var/'), array('', $tmp.'/ram/', $tmp.'/sd/'), $source));
$conf = $tmp . '/scripta.conf';
file_put_contents($conf, json_encode(array('unrelated'=>'retain')));
foreach (bs_diagnostic_logs() as $name => $spec) {
    expect(bs_diagnostic_target($spec, array()) === 'RAM', 'default RAM');
    expect(bs_diagnostic_source_path($spec['source'], array()) === $tmp.'/ram/'.$name, 'source follows RAM');
    expect(bs_diagnostic_source_path($spec['source'], array($spec['key']=>'SD')) === $tmp.'/sd/'.$name, 'source follows SD');
    $ram = bs_diagnostic_path($name, 'RAM'); $sd = bs_diagnostic_path($name, 'SD');
    file_put_contents($ram, "event fixture\n");
    expect(bs_diagnostic_set_target($name, 'SD', $conf)['ok'], 'move to SD');
    expect(!file_exists($ram) && file_get_contents($sd) === "event fixture\n", 'SD keeps events and retires RAM');
    $cfg = json_decode(file_get_contents($conf), true);
    expect($cfg[$spec['key']] === 'SD' && $cfg['unrelated'] === 'retain', 'preserve other settings');
    file_put_contents($sd, "second event\n", FILE_APPEND);
    expect(bs_diagnostic_set_target($name, 'RAM', $conf)['ok'], 'move back to RAM');
    expect(!file_exists($sd) && file_get_contents($ram) === "event fixture\nsecond event\n", 'RAM keeps both events');
    expect(bs_diagnostic_clear($ram) === 0 && file_get_contents($ram) === '', 'clear active file');
    expect(bs_diagnostic_set_target($name, 'SD', $conf)['ok'], 'empty file migration');
    expect(bs_diagnostic_set_target($name, 'SD', $conf)['ok'], 'repeat target no-op');
}
expect(bs_diagnostic_source_path('arbitrary', array()) === null, 'unknown source rejected');
expect(!bs_diagnostic_set_target('../security.log', 'SD', $conf)['ok'], 'unknown file rejected');
expect(!bs_diagnostic_set_target('network-events.log', '/tmp', $conf)['ok'], 'invalid target rejected');
$ram = bs_diagnostic_path('network-events.log', 'RAM');
$sd = bs_diagnostic_path('network-events.log', 'SD');
file_put_contents($sd, 'keep this');
$lock = bs_diagnostic_lock();
expect($lock !== false, 'lock acquired');
expect(!bs_diagnostic_set_target('network-events.log', 'RAM', $conf)['ok'], 'concurrent move rejected');
expect(bs_diagnostic_clear($sd) === false, 'clear cannot race collector');
bs_diagnostic_unlock($lock);
symlink($conf, $ram);
expect(!bs_diagnostic_set_target('network-events.log', 'RAM', $conf)['ok'], 'symlink rejected');
expect(file_get_contents($sd) === 'keep this', 'failed move retains source');
unlink($ram);
file_put_contents($conf, '{invalid');
expect(!bs_diagnostic_set_target('network-events.log', 'RAM', $conf)['ok'], 'bad config rejected without reset');
expect(file_get_contents($sd) === 'keep this' && file_get_contents($conf) === '{invalid', 'failed settings preserve originals');
file_put_contents($conf, json_encode(array('unrelated' => 'retain', 'userNetworkLogTarget' => 'SD')));
// FIFO at diagnostic log destination or source fails closed immediately without blocking.
$fifoOk = function_exists('posix_mkfifo') ? @posix_mkfifo($ram, 0660) : false;
if (!$fifoOk) {
    @exec('mkfifo -m 0660 ' . escapeshellarg($ram));
    $fifoOk = file_exists($ram);
}
expect($fifoOk, 'created FIFO for diagnostic log test');
expect(bs_diagnostic_clear($ram) === false, 'FIFO clear fails closed without blocking');
expect(!bs_diagnostic_set_target('network-events.log', 'RAM', $conf)['ok'], 'FIFO destination fails closed without blocking');
expect(file_get_contents($sd) === 'keep this', 'failed FIFO destination retains source');
unlink($sd);
file_put_contents($conf, json_encode(array('unrelated' => 'retain', 'userNetworkLogTarget' => 'RAM')));
expect(!bs_diagnostic_set_target('network-events.log', 'SD', $conf)['ok'], 'FIFO source fails closed without blocking');
unlink($ram);

// absent source or strictly older source must NEVER erase or overwrite a newer existing destination.
@unlink($ram);
file_put_contents($sd, "retained sd events\n");
file_put_contents($conf, json_encode(array('unrelated' => 'retain', 'userNetworkLogTarget' => 'RAM')));
expect(bs_diagnostic_set_target('network-events.log', 'SD', $conf)['ok'], 'switch to SD with absent RAM source succeeds');
expect(file_get_contents($sd) === "retained sd events\n", 'absent RAM source does not overwrite existing SD destination with empty file');

file_put_contents($conf, json_encode(array('unrelated' => 'retain', 'userNetworkLogTarget' => 'RAM')));
file_put_contents($ram, "stale ram event\n");
file_put_contents($sd, "newer sd event\n");
touch($ram, time() - 120);
touch($sd, time() - 5);
expect(bs_diagnostic_set_target('network-events.log', 'SD', $conf)['ok'], 'switch to SD with older RAM source succeeds');
expect(file_get_contents($sd) === "newer sd event\n", 'older RAM source does not overwrite newer SD destination');
expect(!file_exists($ram), 'stale RAM source retired after durable commit');

// Same-second tie favors currently active configured source over stale destination copy.
$tieTs = time() - 2;
file_put_contents($conf, json_encode(array('unrelated' => 'retain', 'userNetworkLogTarget' => 'RAM')));
file_put_contents($ram, "live ram same-second\n");
file_put_contents($sd, "stale sd same-second\n");
touch($ram, $tieTs);
touch($sd, $tieTs);
expect(bs_diagnostic_set_target('network-events.log', 'SD', $conf)['ok'], 'same-second tie migrates active RAM source');
expect(file_get_contents($sd) === "live ram same-second\n", 'same-second tie keeps active source content');

// companion: newer 0-byte cleared inactive SD destination must not erase populated active RAM log.
file_put_contents($conf, json_encode(array('unrelated' => 'retain', 'userNetworkLogTarget' => 'RAM')));
file_put_contents($ram, "populated ram events\n");
file_put_contents($sd, '');
touch($ram, time() - 60);
touch($sd, time() - 1);
expect(bs_diagnostic_set_target('network-events.log', 'SD', $conf)['ok'], 'inactive 0-byte SD log does not erase populated RAM');
expect(file_get_contents($sd) === "populated ram events\n", 'populated RAM diagnostic events preserved over cleared inactive SD');

// post-rename dir-sync failure rolls back scripta.conf cleanly and preserves source.
$canTestPerms = !function_exists('posix_geteuid') || posix_geteuid() !== 0;
if ($canTestPerms) {
    $syncDir = $tmp . '/conf0300';
    mkdir($syncDir, 0755, true);
    $syncConf = $syncDir . '/scripta.conf';
    $origConf = json_encode(array('unrelated' => 'retain', 'userNetworkLogTarget' => 'RAM'));
    file_put_contents($syncConf, $origConf);
    file_put_contents($ram, "keep ram on dirsync fail\n");
    @unlink($sd);
    chmod($syncDir, 0300);
    try {
        $syncFail = bs_diagnostic_set_target('network-events.log', 'SD', $syncConf);
    } finally {
        chmod($syncDir, 0755);
    }
    expect(is_array($syncFail) && empty($syncFail['ok']) &&
           !empty($syncFail['rollback_sync_failed']) && empty($syncFail['rollback_failed']),
           'diagnostic post-rename dir-sync failure rolls back visibly and reports rollback_sync_failed honestly');
    expect(file_get_contents($syncConf) === $origConf, 'diagnostic dir-sync failure restores original scripta.conf');
    expect(file_exists($ram) && file_get_contents($ram) === "keep ram on dirsync fail\n",
           'diagnostic dir-sync failure retains original RAM source');
    @unlink($syncConf);
    @rmdir($syncDir);
}
// Deterministic rollback_sync_failed vs rollback_failed child probe (runs identically even as root).
$rbProbe = $tmp . '/diag-rb-probe.php';
file_put_contents($rbProbe, '<?php
function bs_write_bytes_durable_atomic($path, $bytes, $mode = 0664, $require_dir_sync = true, &$published = null) {
    $call = ++$GLOBALS["DRB_CALL"];
    if ($call === 1) {
        file_put_contents($path, $bytes);
        $published = true;
        return false;
    }
    if ($GLOBALS["DRB_MODE"] === "rollback_sync_failed") {
        file_put_contents($path, $bytes);
        $published = true;
        return false;
    }
    $published = false;
    return false;
}
function expect($ok, $message) { if (!$ok) { fwrite(STDERR, "FAIL $message\n"); exit(1); } }
$tmp = ' . var_export($tmp, true) . ';
$source = file_get_contents(' . var_export(__DIR__ . '/../overlay/var/www/inc/diagnostic-logs.php', true) . ');
eval(str_replace(array("<?php", "/run/blakestream/", "/opt/scripta/var/"), array("", $tmp . "/ram/", $tmp . "/sd/"), $source));
$conf = $tmp . "/diag-rb.conf";
$ram = bs_diagnostic_path("network-events.log", "RAM");
$sd = bs_diagnostic_path("network-events.log", "SD");
foreach (array("rollback_sync_failed", "rollback_failed") as $mode) {
    $orig = json_encode(array("unrelated" => "retain", "userNetworkLogTarget" => "RAM"));
    file_put_contents($conf, $orig);
    file_put_contents($ram, "keep ram\n");
    @unlink($sd);
    $GLOBALS["DRB_CALL"] = 0;
    $GLOBALS["DRB_MODE"] = $mode;
    $res = bs_diagnostic_set_target("network-events.log", "SD", $conf);
    expect(is_array($res) && empty($res["ok"]) && $GLOBALS["DRB_CALL"] === 2, $mode . " invoked rollback");
    if ($mode === "rollback_sync_failed") {
        expect(!empty($res["rollback_sync_failed"]) && empty($res["rollback_failed"]), "diagnostic rollback_sync_failed set");
        expect(file_get_contents($conf) === $orig, "diagnostic rollback_sync_failed restored config");
    } else {
        expect(!empty($res["rollback_failed"]) && empty($res["rollback_sync_failed"]), "diagnostic rollback_failed set");
    }
    expect(file_exists($ram) && file_get_contents($ram) === "keep ram\n", $mode . " retained RAM log");
}
echo "DIAG_RB_OK\n";
');
$rbOut = array(); $rbRc = 1;
exec(escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($rbProbe), $rbOut, $rbRc);
@unlink($rbProbe);
expect($rbRc === 0 && trim(implode("\n", $rbOut)) === 'DIAG_RB_OK',
       'diagnostic rollback_sync_failed and rollback_failed probe succeeded');

// bs_diagnostic_copy_regular_atomic($src, $dst, true) fails closed when $src is missing
// (never reporting success or creating an empty $dst), and fails closed on indeterminate lstat errors.
$h4Dir = sys_get_temp_dir() . '/bkb-diag-h4-' . getmypid();
mkdir($h4Dir, 0755, true);
try {
    $h4Missing = $h4Dir . '/missing.log';
    $h4DstNew = $h4Dir . '/dst-new.log';
    $h4DstExist = $h4Dir . '/dst-exist.log';
    file_put_contents($h4DstExist, "keep-existing\n");
    expect(bs_diagnostic_copy_regular_atomic($h4Missing, $h4DstNew, true) === false,
           'require_src=true fails when source is missing and dst absent');
    expect(!file_exists($h4DstNew), 'require_src=true does not create empty destination');
    expect(bs_diagnostic_copy_regular_atomic($h4Missing, $h4DstExist, true) === false,
           'require_src=true fails when source is missing and dst exists');
    expect(file_get_contents($h4DstExist) === "keep-existing\n",
           'require_src=true leaves existing destination untouched');
    if (!function_exists('posix_geteuid') || posix_geteuid() !== 0) {
        $h4NoPerm = $h4Dir . '/noperm';
        mkdir($h4NoPerm, 0755, true);
        file_put_contents($h4NoPerm . '/src.log', "secret\n");
        chmod($h4NoPerm, 0000);
        try {
            expect(bs_diagnostic_copy_regular_atomic($h4NoPerm . '/src.log', $h4DstNew, false) === false,
                   'indeterminate lstat EACCES on source fails closed even when require_src=false');
            expect(!file_exists($h4DstNew), 'indeterminate source error does not publish empty dst');
            expect(bs_diagnostic_copy_regular_atomic($h4NoPerm . '/src.log', $h4DstExist, false) === false,
                   'indeterminate lstat EACCES fails closed without reporting silent success');
        } finally {
            chmod($h4NoPerm, 0755);
        }
        @unlink($h4NoPerm . '/src.log');
        @rmdir($h4NoPerm);
    }
} finally {
    @unlink($h4Dir . '/dst-new.log');
    @unlink($h4Dir . '/dst-exist.log');
    @rmdir($h4Dir);
}
echo "PASS diagnostic log target validation, migration, locking, clearing and failure retention\n";
