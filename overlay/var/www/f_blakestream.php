<?php
// f_blakestream.php — Blakestream-GaintB backend AJAX endpoint
//
// Handles the new saved-pools / categories / board-assignments data model.
// Lives alongside the existing f_settings.php / f_status.php / f_miner.php
// (we don't modify those — additive only, lower risk).
//
// Read actions use GET ?action=<verb>. Mutations use POST ?action=<verb> with
// bounded JSON in the request body and the shared per-session request token.
//
// Verbs:
//   load_pools                 - returns saved-pools.json contents
//   save_pools                 - writes saved-pools.json only
//   load_assignments           - returns board-assignments.json
//   save_assignments           - writes board-assignments.json then triggers restart
//   load_clock_profiles        - returns saved adjustable clock profiles
//   save_clock_profiles        - writes saved adjustable clock profiles
//   load_runtime               - returns the active runtime config (debug)
//   restart                    - re-runs miner-restart.sh
//   status                     - returns a brief device summary

require_once __DIR__ . '/inc/web-security.php';
bs_secure_session_start();
if (!isset($_SESSION['_logged_']) || $_SESSION['_logged_'] !== true) {
    http_response_code(401);
    echo json_encode(array('error' => 'not logged in'));
    exit;
}

header('Content-Type: application/json');
include_once('inc/accepted-work.php');
require_once __DIR__ . '/inc/experimental-clock.php';
require_once __DIR__ . '/inc/connection-status.php';
require_once __DIR__ . '/inc/firmware-identity.php';

$ETC = '/opt/scripta/etc';
$VAR = '/opt/scripta/var';
$RUNTIME_DIR = '/run/blakestream';
$SAVED_POOLS = $ETC . '/saved-pools.json';
$ASSIGNMENTS = $ETC . '/board-assignments.json';
$TEMP_STATE = '/run/blakestream-control/temp-state.json';
$TEMP_CONFIG = $ETC . '/temp-config.json';
$FAILOVER_CONFIG = $ETC . '/failover-config.json';
$CLOCK_PROFILES = $ETC . '/clock-profiles.json';
$CLOCK_RULES = $ETC . '/clock-rules.json';
$MINER_OPTIONS = $ETC . '/miner.options.json';
// userChartsSaveTo controls hashrate-history.json storage. The Charts toggle
// is pure show/hide and doesn't affect recording.
// pool-history.json, failover-events.json, and clock-history.json have their
// own Persist History sub-toggles in Settings: ON → SD, OFF → RAM tmpfs.
// Clock History uses a RAM buffer while SD is selected, then flushes that
// buffer to SD periodically to reduce flash writes without losing live detail.
$SCRIPTA_CONF = $ETC . '/scripta.conf';
$_persist_raw = bs_read_regular_file_bounded($SCRIPTA_CONF);
$_persist_cfg = is_string($_persist_raw) ? @json_decode($_persist_raw, true) : null;
function _bs_reload_persist_cfg($scripta_conf) {
    if (function_exists('bs_path_definitely_absent') && bs_path_definitely_absent($scripta_conf)) {
        return array();
    }
    $raw = bs_read_regular_file_bounded($scripta_conf);
    if (!is_string($raw)) return null;
    $obj = @json_decode($raw, false);
    if (!is_object($obj)) return null;
    $cfg = @json_decode($raw, true);
    return is_array($cfg) ? $cfg : null;
}
function _bs_persist_bool_strict($cfg, $key) {
    if (!is_array($cfg)) return null;
    if (!array_key_exists($key, $cfg)) return false;
    return is_bool($cfg[$key]) ? $cfg[$key] : null;
}
function _bs_persist_dir_strict($cfg, $key) {
    $on = _bs_persist_bool_strict($cfg, $key);
    if ($on === null) return null;
    return $on ? '/opt/scripta/var' : '/run/blakestream';
}
function _bs_runtime_dir($cfg, $key, $default = false) {
    $on = $default;
    if (is_array($cfg) && array_key_exists($key, $cfg)) {
        $on = ($cfg[$key] === true);
    }
    return $on ? '/opt/scripta/var' : '/run/blakestream';
}
function _bs_newest_existing_path($paths) {
    $best_path = '';
    $best_mtime = null;
    foreach ($paths as $path) {
        if (!file_exists($path)) continue;
        $mtime = @filemtime($path);
        if ($mtime !== false && ($best_mtime === null || $mtime > $best_mtime)) {
            $best_mtime = $mtime;
            $best_path = $path;
        }
    }
    return $best_path;
}
function _bs_select_clock_sd_read($buf, $sd) {
    $bst = @lstat($buf);
    $sst = @lstat($sd);
    $b_ok = is_array($bst) && (($bst['mode'] & 0170000) === 0100000);
    $s_ok = is_array($sst) && (($sst['mode'] & 0170000) === 0100000);
    if ($b_ok && (int)$bst['size'] > 0 && (!$s_ok || (int)$bst['mtime'] >= (int)$sst['mtime'])) {
        return $buf;
    }
    if ($s_ok) return $sd;
    if ($b_ok) return $buf;
    return $sd;
}
$POOL_HISTORY = _bs_runtime_dir($_persist_cfg, 'userPersistPoolHistory') . '/pool-history.json';
$_charts_saveto = (is_array($_persist_cfg) && isset($_persist_cfg['userChartsSaveTo']) && is_string($_persist_cfg['userChartsSaveTo']))
    ? strtoupper($_persist_cfg['userChartsSaveTo'])
    : 'RAM';
$HASHRATE_HISTORY = (($_charts_saveto === 'SD') ? '/opt/scripta/var' : '/run/blakestream') . '/hashrate-history.json';
$CLOCK_HISTORY_RAM = $RUNTIME_DIR . '/clock-history.json';
$CLOCK_HISTORY_SD = $VAR . '/clock-history.json';
$CLOCK_HISTORY_SD_BUFFER = $RUNTIME_DIR . '/clock-history-sd-buffer.json';
$CLOCK_HISTORY_PERSIST_SD = (is_array($_persist_cfg) && isset($_persist_cfg['userPersistClockHistory']) && $_persist_cfg['userPersistClockHistory'] === true);
$CLOCK_HISTORY = $CLOCK_HISTORY_PERSIST_SD ? $CLOCK_HISTORY_SD : $CLOCK_HISTORY_RAM;
$CLOCK_HISTORY_READ = $CLOCK_HISTORY;
if ($CLOCK_HISTORY_PERSIST_SD) {
    $CLOCK_HISTORY_READ = _bs_select_clock_sd_read($CLOCK_HISTORY_SD_BUFFER, $CLOCK_HISTORY_SD);
}
$FAILOVER_EVENTS = _bs_runtime_dir($_persist_cfg, 'userPersistFailoverHistory') . '/failover-events.json';
$RUNTIME = '/run/blakestream-miner/scripta-runtime-miner.conf';
// Use the explicit-restart helper, NOT miner-start.sh which is the
// cron-driven idempotent watchdog (it does nothing if sgminer is running).
$LAUNCHER = '/opt/scripta/startup/miner-restart.sh';

function read_json_file($path, $default) {
    $raw = bs_read_regular_file_bounded($path, 8388608);
    if (!is_string($raw)) return $default;
    $d = @json_decode($raw, true);
    return ($d === null) ? $default : $d;
}

function bk_write_bytes_atomic($path, $bytes, $mode = 0664, $require_dir_sync = true, &$published = null) {
    $published = false;
    if (!is_string($path) || $path === '' || !is_string($bytes)) return false;
    $dir = dirname($path);
    if ($dir && !is_dir($dir)) {
        @mkdir($dir, 0775, true);
    }
    if (!$dir || !is_dir($dir) || !is_writable($dir)) return false;
    $rand = function_exists('random_bytes')
        ? bin2hex(random_bytes(8))
        : bin2hex(openssl_random_pseudo_bytes(8));
    $tmp = $dir . '/.' . basename($path) . '.tmp.' . getmypid() . '.' . $rand;
    $fp = @fopen($tmp, 'xb');
    if ($fp === false) return false;
    $len = strlen($bytes);
    $written = 0;
    while ($written < $len) {
        $n = @fwrite($fp, substr($bytes, $written));
        if ($n === false || $n === 0) {
            @fclose($fp);
            @unlink($tmp);
            return false;
        }
        $written += $n;
    }
    if (@fflush($fp) === false) {
        @fclose($fp);
        @unlink($tmp);
        return false;
    }
    if (function_exists('fsync') && @fsync($fp) === false) {
        @fclose($fp);
        @unlink($tmp);
        return false;
    }
    if (@fclose($fp) === false) {
        @unlink($tmp);
        return false;
    }
    if (!function_exists('fsync') && is_executable('/bin/sync')) {
        $sync_out = array();
        $sync_rc = 1;
        @exec('/bin/sync ' . escapeshellarg($tmp) . ' 2>/dev/null', $sync_out, $sync_rc);
        if ($sync_rc !== 0) {
            @unlink($tmp);
            return false;
        }
    }
    @chmod($tmp, $mode);
    if (!@rename($tmp, $path)) {
        @unlink($tmp);
        return false;
    }
    $published = true;
    $dir_synced = true;
    if (function_exists('fsync')) {
        $dfd = @fopen($dir, 'r');
        if ($dfd === false) {
            $dir_synced = false;
        } else {
            if (@fsync($dfd) === false) $dir_synced = false;
            if (@fclose($dfd) === false) $dir_synced = false;
        }
    } elseif (is_executable('/bin/sync')) {
        $dir_out = array();
        $dir_rc = 1;
        @exec('/bin/sync ' . escapeshellarg($dir) . ' 2>/dev/null', $dir_out, $dir_rc);
        if ($dir_rc !== 0) $dir_synced = false;
    }
    if (!$dir_synced) {
        error_log('blakestream: directory sync failed after rename for ' . $path);
        if ($require_dir_sync) return false;
    }
    return true;
}

function write_json_file($path, $data, $force_object = false, &$published = null) {
    $published = false;
    $flags = 0;
    if (defined('JSON_PRETTY_PRINT')) $flags |= JSON_PRETTY_PRINT;
    if ($force_object && defined('JSON_FORCE_OBJECT')) $flags |= JSON_FORCE_OBJECT;
    $json = json_encode($data, $flags);
    if (!is_string($json)) return false;
    return bk_write_bytes_atomic($path, $json, 0664, true, $published);
}

function write_json_files($paths, $data, $force_object = false) {
    $ok = true;
    $seen = array();
    foreach ($paths as $path) {
        if (!$path || isset($seen[$path])) continue;
        $seen[$path] = true;
        if (!write_json_file($path, $data, $force_object)) {
            $ok = false;
        }
    }
    return $ok;
}

function trigger_restart($launcher) {
    if (!is_file($launcher) || !is_executable($launcher)) return false;

    $preflight = 'sudo -n ' . escapeshellarg($launcher) . ' --preflight 2>&1';
    @exec($preflight, $preflightOutput, $preflightRc);
    if ($preflightRc !== 0) return false;

    // Run miner-restart.sh in the background, detached, so we don't block the
    // HTTP response while sgminer stops, rebuilds runtime config, and starts.
    $cmd = 'sudo -n ' . escapeshellarg($launcher) . ' > /tmp/blakestream-launcher.log 2>&1 &';
    @exec($cmd, $output, $rc);
    return ($rc === 0);
}

function restart_payload($launcher, $extra = array()) {
    $started = trigger_restart($launcher);
    $payload = array_merge(array('ok' => true, 'restarted' => $started), $extra);
    if (!$started) {
        $payload['restart_pending'] = true;
        $payload['message'] = 'Miner restart pending; automatic helper repair will retry shortly';
    }
    return $payload;
}

// Pool catalog edits do not restart sgminer. Runtime config is rebuilt when
// board assignments are saved or the user explicitly restarts/reloads.

function summary_assignment($a) {
    if (!$a) return array();
    $out = array();
    foreach ($a as $bid => $pid) {
        $out[(string)$bid] = $pid;
    }
    return $out;
}

function assignment_primary_pool($v) {
    if (is_array($v)) {
        return (isset($v['primary']) && is_string($v['primary']) && $v['primary'] !== '') ? $v['primary'] : null;
    }
    if (is_object($v)) {
        return (isset($v->primary) && is_string($v->primary) && $v->primary !== '') ? $v->primary : null;
    }
    return (is_string($v) && $v !== '') ? $v : null;
}

function clean_clock_pool_url($url) {
    if ($url === null || $url === '') return '';
    $s = (string)$url;
    $s = preg_replace('|^https?://|i', '', $s);
    $s = preg_replace('|^quota:\d+;|i', '', $s);
    $s = preg_replace('~^stratum\+(tcp|ssl|tls)://~i', '', $s);
    return $s;
}

function pool_endpoint_key($url) {
    $s = trim(clean_clock_pool_url($url));
    if ($s === '') return '';
    $parts = explode('/', $s, 2);
    $s = $parts[0];
    if (strpos($s, '@') !== false) {
        $user_split = explode('@', $s);
        $s = end($user_split);
    }
    return strtolower(rtrim($s, "/ \t\r\n"));
}

function saved_pool_meta_by_id($saved_pools) {
    $out = array();
    if (!is_array($saved_pools) || !isset($saved_pools['categories']) || !is_array($saved_pools['categories'])) {
        return $out;
    }
    foreach ($saved_pools['categories'] as $cat) {
        $pools = (isset($cat['pools']) && is_array($cat['pools'])) ? $cat['pools'] : array();
        foreach ($pools as $pool) {
            if (!is_array($pool) || !array_key_exists('id', $pool) ||
                !(is_int($pool['id']) || (is_string($pool['id']) && trim($pool['id']) !== ''))) continue;
            $out[(string)$pool['id']] = array(
                'algo' => pool_algorithm($pool, $cat),
                'endpoint' => pool_endpoint_key(isset($pool['url']) ? $pool['url'] : ''),
            );
        }
    }
    return $out;
}

function pool_algorithm($pool, $category = null) {
    if (is_array($pool) && array_key_exists('algo', $pool) && $pool['algo'] !== null && !is_string($pool['algo'])) {
        return null;
    }
    $pool_raw = (is_array($pool) && isset($pool['algo']) && is_string($pool['algo'])) ? trim($pool['algo']) : '';
    if ($pool_raw !== '' && bkb_canonical_pool_algo($pool_raw) === null) {
        return null;
    }
    if (is_array($category) && array_key_exists('algo', $category) && $category['algo'] !== null) {
        if (!is_string($category['algo'])) return null;
        if (trim($category['algo']) !== '') {
            return bkb_canonical_pool_algo($category['algo']);
        }
    }
    if ($pool_raw === '') return 'blake256r8';
    return bkb_canonical_pool_algo($pool_raw);
}

function firmware_supports_mixed_algorithms($etc_dir) {
    $record = read_json_file($etc_dir . '/bkb-firmware-identity.json', null);
    return bkb_firmware_supports_mixed_algo($record);
}

function firmware_supports_clocks($etc_dir) {
    $record = read_json_file($etc_dir . '/bkb-firmware-identity.json', null);
    return bkb_firmware_supports_clocks($record);
}

function pool_algorithm_conflict_sets($assignments, $saved_pools, $include_failover = true, $allow_mixed_primary = false) {
    $pools = saved_pool_meta_by_id($saved_pools);
    $primaries = array();
    $failovers = array();
    $unsupported = array();
    $unknown = array();
    foreach (array(0, 1, 2) as $board) {
        $slot = isset($assignments[$board]) ? $assignments[$board] : null;
        $primary = assignment_primary_pool($slot);
        $backup = (is_array($slot) && isset($slot['failover']) && is_string($slot['failover']) && $slot['failover'] !== '')
            ? $slot['failover'] : null;
        if ($primary !== null && !isset($pools[$primary])) {
            $unknown[$board] = array('pool' => $primary, 'role' => 'primary');
            continue;
        }
        if ($primary === null) {
            if ($backup !== null && !isset($pools[$backup])) {
                $unknown[$board] = array('pool' => $backup, 'role' => 'failover');
            }
            continue;
        }
        $algo = $pools[$primary]['algo'];
        if ($algo === null) {
            $unsupported[$board] = array('pool' => $primary, 'role' => 'primary');
            continue;
        }
        $primaries[$board] = $algo;
        if ($backup !== null) {
            if (!isset($pools[$backup])) {
                $unknown[$board] = array('pool' => $backup, 'role' => 'failover');
            } elseif ($pools[$backup]['algo'] === null) {
                $unsupported[$board] = array('pool' => $backup, 'role' => 'failover');
            } elseif ($include_failover && $pools[$backup]['algo'] !== $algo) {
                $failovers[$board] = array('primary' => $algo, 'failover' => $pools[$backup]['algo']);
            }
        }
    }
    $mixed = (!$allow_mixed_primary && count(array_unique($primaries)) > 1);
    return array(
        'unknown' => $unknown,
        'unsupported' => $unsupported,
        'primaries' => $primaries,
        'mixed' => $mixed,
        'failovers' => $failovers,
    );
}

// Allow a catalog save during incremental repair when every remaining individual
// assignment conflict already existed identically before the save (so repairing
// one broken board removes a conflict without being blocked by another broken board).
function pool_conflict_sets_are_subset($candidate, $existing) {
    foreach ($candidate['unknown'] as $board => $entry) {
        if (!isset($existing['unknown'][$board]) || $existing['unknown'][$board] !== $entry) {
            return false;
        }
    }
    foreach ($candidate['unsupported'] as $board => $entry) {
        if (!isset($existing['unsupported'][$board]) || $existing['unsupported'][$board] !== $entry) {
            return false;
        }
    }
    foreach ($candidate['failovers'] as $board => $entry) {
        if (!isset($existing['failovers'][$board]) || $existing['failovers'][$board] !== $entry) {
            return false;
        }
    }
    if (!empty($candidate['mixed'])) {
        if (empty($existing['mixed'])) return false;
        $exist_algos = array_values(array_unique($existing['primaries']));
        $cand_algos = array_values(array_unique($candidate['primaries']));
        if (count($cand_algos) > count($exist_algos)) return false;
        foreach ($candidate['primaries'] as $board => $algo) {
            $same_as_existing = isset($existing['primaries'][$board]) && $existing['primaries'][$board] === $algo;
            $repaired_into_existing = in_array($algo, $exist_algos, true);
            if (!$same_as_existing && !$repaired_into_existing) {
                return false;
            }
        }
    }
    return true;
}

function pool_algorithm_conflict($assignments, $saved_pools, $include_failover = true, $allow_mixed_primary = false) {
    $sets = pool_algorithm_conflict_sets($assignments, $saved_pools, $include_failover, $allow_mixed_primary);
    if (!empty($sets['unknown'])) {
        return array('code' => 'unknown_pool', 'board_pools' => (object)$sets['unknown'],
            'error' => 'An assigned pool does not exist in the saved pool catalog. Reassign or clear that board first.');
    }
    if (!empty($sets['unsupported'])) {
        return array('code' => 'unsupported_algorithm', 'board_algorithms' => (object)$sets['unsupported'],
            'error' => 'An assigned pool uses an unsupported algorithm. Update its category algorithm to Blakecoin, Decred, Sia, LBRY, or Pascal.');
    }
    if (!empty($sets['mixed'])) {
        return array('code' => 'mixed_primary_algorithms', 'board_algorithms' => (object)$sets['primaries'],
            'failover_conflicts' => (object)$sets['failovers'],
            'error' => 'All assigned boards must mine the same algorithm. Flash Custom V2 firmware to run mixed algorithms per board.');
    }
    if (!empty($sets['failovers'])) {
        return array('code' => 'failover_algorithm_mismatch', 'board_algorithms' => (object)$sets['failovers'],
            'error' => 'A failover pool must use the same algorithm as its main pool.');
    }
    return null;
}

function sanitize_same_endpoint_failovers(&$assignments, $saved_pools) {
    $pool_meta = saved_pool_meta_by_id($saved_pools);
    $cleared = 0;
    foreach ($assignments as $bid => $slot) {
        if (!is_array($slot)) continue;
        $primary = isset($slot['primary']) ? $slot['primary'] : null;
        $failover = isset($slot['failover']) ? $slot['failover'] : null;
        $pri_ok = is_int($primary) || (is_string($primary) && trim($primary) !== '');
        $fo_ok = is_int($failover) || (is_string($failover) && trim($failover) !== '');
        if (!$pri_ok || !$fo_ok) continue;
        $primary = (string)$primary;
        $failover = (string)$failover;
        $same_endpoint = false;
        if ($primary === $failover) {
            $same_endpoint = true;
        } elseif (isset($pool_meta[$primary]) && isset($pool_meta[$failover])) {
            $pe = $pool_meta[$primary]['endpoint'];
            $fe = $pool_meta[$failover]['endpoint'];
            $same_endpoint = ($pe !== '' && $fe !== '' && $pe === $fe);
        }
        if ($same_endpoint) {
            $assignments[$bid]['failover'] = null;
            $cleared++;
        }
    }
    return $cleared;
}

function clamp_int($value, $default, $min, $max) {
    if (!is_numeric($value)) $value = $default;
    $value = (int)$value;
    if ($value < $min) $value = $min;
    if ($value > $max) $value = $max;
    return $value;
}

function normalize_board_clock($value, $default) {
    return 400;
}

function clean_profile_name($name, $fallback) {
    $name = trim((string)$name);
    $name = preg_replace('/[[:cntrl:]]+/', '', $name);
    $name = preg_replace('/\s+/', ' ', $name);
    if ($name === '') $name = $fallback;
    if (strlen($name) > 48) $name = substr($name, 0, 48);
    return $name;
}

function normalize_clock_profiles($payload) {
    $raw = array();
    if (is_array($payload) && isset($payload['profiles']) && is_array($payload['profiles'])) {
        $raw = $payload['profiles'];
    } elseif (is_array($payload)) {
        $raw = $payload;
    }

    $profiles = array();
    $seen = array();
    $i = 0;
    foreach ($raw as $profile) {
        $error = bkb_clock_profile_error($profile);
        if ($error !== null) return array('error' => $error, 'profiles' => array());
        $i++;
        if ($i > 24) break;

        $clock = normalize_board_clock(isset($profile['clock']) ? $profile['clock'] : 400, 400);
        $has_board_clocks = isset($profile['board_clocks']) && is_array($profile['board_clocks']);
        $mode = isset($profile['mode']) ? (string)$profile['mode'] : '';
        if ($mode !== 'global' && $mode !== 'individual') {
            $mode = $has_board_clocks ? 'individual' : 'global';
        }
        /* Legacy profiles have no scope. Derive it from the actual mode.
           An explicit scope is presentation and is not rewritten from mode. */
        if (array_key_exists('scope', $profile)) {
            $scope = $profile['scope'];
        } else {
            $scope = $mode;
        }
        $board_clocks = array($clock, $clock, $clock);
        if ($has_board_clocks) {
            for ($board = 0; $board < 3; $board++) {
                $key = 'board' . $board;
                if (array_key_exists($board, $profile['board_clocks'])) {
                    $board_clocks[$board] = normalize_board_clock($profile['board_clocks'][$board], $clock);
                } elseif (array_key_exists($key, $profile['board_clocks'])) {
                    $board_clocks[$board] = normalize_board_clock($profile['board_clocks'][$key], $clock);
                }
            }
        }
        $recover = clamp_int(isset($profile['recover']) ? $profile['recover'] : 40, 40, 1, 99);
        $cutoff = clamp_int(isset($profile['cutoff']) ? $profile['cutoff'] : 55, 55, 1, 99);
        if ($recover >= $cutoff) {
            $recover = 40;
            $cutoff = 55;
        }

        $fan_min = clamp_int(isset($profile['fan_min']) ? $profile['fan_min'] : 40, 40, 20, 100);
        $fan_target = clamp_int(isset($profile['fan_target']) ? $profile['fan_target'] : 36, 36, 20, 120);
        $fan_full = clamp_int(isset($profile['fan_full']) ? $profile['fan_full'] : 50, 50, 20, 120);
        if ($fan_full <= $fan_target + 1) {
            $fan_full = min(120, $fan_target + 2);
            if ($fan_full <= $fan_target + 1) $fan_target = max(20, $fan_full - 2);
        }
        $fan_mid_temp_default = (int)round($fan_target + (($fan_full - $fan_target) / 2));
        $fan_mid_fan_default = max($fan_min, 75);
        $fan_mid_temp = clamp_int(isset($profile['fan_mid_temp']) ? $profile['fan_mid_temp'] : $fan_mid_temp_default,
                                  $fan_mid_temp_default, 20, 120);
        $fan_mid_fan = clamp_int(isset($profile['fan_mid_fan']) ? $profile['fan_mid_fan'] : $fan_mid_fan_default,
                                 $fan_mid_fan_default, $fan_min, 100);
        if ($fan_mid_temp <= $fan_target) $fan_mid_temp = min(120, $fan_target + 1);
        if ($fan_mid_temp >= $fan_full) $fan_mid_temp = max(20, $fan_full - 1);
        if ($fan_mid_temp <= $fan_target || $fan_mid_temp >= $fan_full) {
            $fan_mid_temp = $fan_mid_temp_default;
        }

        $id = isset($profile['id']) ? (string)$profile['id'] : '';
        if (!preg_match('/^[A-Za-z0-9._-]{1,64}$/', $id) || isset($seen[$id])) {
            $id = 'cp-' . time() . '-' . $i;
        }
        $seen[$id] = true;

        $entry = array(
            'version' => 2,
            'mapping' => 'bkb-v1-clock-index-1',
            'experimental' => !empty($profile['experimental']),
            'clock_indices' => !empty($profile['experimental'])
                ? array_map('intval', $profile['clock_indices']) : array(30, 30, 30),
            'id' => $id,
            'name' => clean_profile_name(isset($profile['name']) ? $profile['name'] : '',
                !empty($profile['experimental']) ? 'Experimental Index' : 'Normal 400'),
            'mode' => $mode,
            'scope' => $scope,
            'clock' => $clock,
            'board_clocks' => $board_clocks,
            'recover' => $recover,
            'cutoff' => $cutoff,
            'fan_min' => $fan_min,
            'fan_target' => $fan_target,
            'fan_mid_temp' => $fan_mid_temp,
            'fan_mid_fan' => $fan_mid_fan,
            'fan_full' => $fan_full,
            'updated' => isset($profile['updated']) ? max(0, (int)$profile['updated']) : time(),
        );
        if (array_key_exists('fan_mode', $profile)) {
            $entry['fan_mode'] = ($profile['fan_mode'] === 'auto') ? 'auto' : 'manual';
        }
        if (array_key_exists('manual_fan', $profile)) {
            $entry['manual_fan'] = clamp_int($profile['manual_fan'], 70, 40, 100);
        }
        if (array_key_exists('include_assignments', $profile)) {
            $entry['include_assignments'] = (bool)$profile['include_assignments'];
        }
        if (array_key_exists('board_assignments', $profile) && is_array($profile['board_assignments'])) {
            $clean_ba = array();
            foreach (array('0', '1', '2') as $bid) {
                $slot = isset($profile['board_assignments'][$bid]) ? $profile['board_assignments'][$bid] : null;
                if (is_array($slot)) {
                    $pri = (isset($slot['primary']) && is_string($slot['primary']) && $slot['primary'] !== '') ? $slot['primary'] : null;
                    $fo = ($pri !== null && isset($slot['failover']) && is_string($slot['failover']) && $slot['failover'] !== '') ? $slot['failover'] : null;
                    $raw_algo = ($pri !== null && isset($slot['algo']) && is_string($slot['algo']) && trim($slot['algo']) !== '')
                        ? bkb_canonical_pool_algo($slot['algo']) : null;
                    $algo = $raw_algo;
                    $pname = ($pri !== null && isset($slot['pool_name']) && is_string($slot['pool_name']) && trim($slot['pool_name']) !== '')
                        ? clean_profile_name($slot['pool_name'], '') : null;
                    if ($pname === '') $pname = null;
                    $clean_ba[$bid] = array(
                        'primary' => $pri,
                        'failover' => $fo,
                        'algo' => $algo,
                        'pool_name' => $pname,
                    );
                } else {
                    $clean_ba[$bid] = array(
                        'primary' => null,
                        'failover' => null,
                        'algo' => null,
                        'pool_name' => null,
                    );
                }
            }
            $entry['board_assignments'] = $clean_ba;
        }
        $profiles[] = $entry;
    }

    return array('profiles' => $profiles);
}

// Actions are selected only by the query key; cookies and request bodies may
// never override routing. Every action is explicitly classified below.
$action = isset($_GET['action']) && is_string($_GET['action']) ? $_GET['action'] : '';
$readActions = array(
    'load_clock_profiles', 'load_clock_rules', 'load_pools', 'load_assignments', 'load_runtime', 'status',
    'load_temp_state', 'load_failover_config', 'load_pool_history', 'load_hashrate_history',
    'load_failover_history', 'load_clock_history', 'sysstats'
);
$mutationActions = array(
    'save_clock_profiles', 'save_clock_rules', 'apply_clock_profile', 'save_clock_and_assignments',
    'set_manual_fan', 'save_pools', 'save_assignments', 'restart',
    'save_failover_config', 'clear_pool_history', 'clear_failover_history',
    'clear_clock_history', 'clear_clock_run'
);
bs_enforce_action($action, $readActions, $mutationActions,
    isset($_SESSION['web_csrf']) ? $_SESSION['web_csrf'] : '');

// Mutation payloads are accepted only as bounded raw POST JSON.
function get_payload() {
    if (isset($_SERVER['CONTENT_LENGTH']) && (int)$_SERVER['CONTENT_LENGTH'] > 1048576) return null;
    $raw = @file_get_contents('php://input', false, null, 0, 1048577);
    if (is_string($raw) && $raw !== '' && strlen($raw) <= 1048576) return json_decode($raw, true);
    return null;
}

function saved_label_valid($value, $max_bytes) {
    return is_string($value) && trim($value) !== '' && strlen($value) <= $max_bytes &&
        preg_match('//u', $value) === 1 &&
        preg_match('/[<>{}\x00-\x1f\x7f]/', $value) !== 1;
}

function saved_id_valid($value) {
    return is_string($value) && preg_match('/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/D', $value) === 1;
}

function saved_pool_algo_norm($value) {
    $canon = is_string($value) ? bkb_canonical_pool_algo($value) : 'blake256r8';
    return $canon !== null ? $canon : 'blake256r8';
}

function saved_pool_algo_label($algo) {
    $labels = array(
        'blake256r8' => 'Blakecoin',
        'blake256r14' => 'Decred',
        'decred' => 'Decred',
        'sia' => 'Sia',
        'lbry' => 'LBRY',
        'pascal' => 'Pascal',
    );
    return isset($labels[$algo]) ? $labels[$algo] : $algo;
}

function saved_category_color_valid($val) {
    return is_string($val) && preg_match('/^#[0-9a-fA-F]{6}$/D', trim($val)) === 1;
}

function saved_category_default_palette() {
    return array(
        '#2589e8', '#109b6c', '#c87d0a', '#e5484d', '#9263f2',
        '#0c96aa', '#dd4b8d', '#659614', '#e3641e', '#c054d8',
    );
}

function saved_legacy_algo_token_safe($value) {
    return is_string($value) && preg_match('/^[A-Za-z0-9_-]{1,32}$/D', trim($value)) === 1;
}

function saved_pools_error($payload, $allow_legacy_algo = false) {
    if (!is_array($payload) || !isset($payload['categories']) || !is_array($payload['categories']))
        return 'invalid payload: expected categories';
    if (count($payload['categories']) > 64) return 'too many categories';
    $pool_count = 0;
    $seen_cats = array();
    $seen_pools = array();
    foreach ($payload['categories'] as $category) {
        if (!is_array($category) || !isset($category['id'], $category['name']) ||
            !saved_id_valid($category['id']) || !saved_label_valid($category['name'], 64))
            return 'category has an invalid id or name';
        $cat_key = 'k:' . (string)$category['id'];
        if (isset($seen_cats[$cat_key])) return 'duplicate category id';
        $seen_cats[$cat_key] = true;
        if (isset($category['algo']) && $category['algo'] !== null) {
            $cat_algo_ok = is_string($category['algo']) && (
                bkb_canonical_pool_algo($category['algo']) !== null ||
                ($allow_legacy_algo && saved_legacy_algo_token_safe($category['algo']))
            );
            if (!$cat_algo_ok) return 'category has an invalid algorithm';
        }
        if (isset($category['color']) && $category['color'] !== null && $category['color'] !== '' &&
            !saved_category_color_valid($category['color']))
            return 'category has an invalid color';
        $pools = isset($category['pools']) ? $category['pools'] : array();
        if (!is_array($pools)) return 'category pools must be a list';
        foreach ($pools as $pool) {
            $pool_count++;
            if ($pool_count > 512) return 'too many saved pools';
            if (!is_array($pool) || !isset($pool['id'], $pool['url']) ||
                !saved_id_valid($pool['id']) || !is_string($pool['url']) || trim($pool['url']) === '' ||
                preg_match('//u', $pool['url']) !== 1 || preg_match('/[\x00-\x1f\x7f]/', $pool['url']) === 1)
                return 'pool has an invalid id or URL';
            $pool_key = 'k:' . (string)$pool['id'];
            if (isset($seen_pools[$pool_key])) return 'duplicate pool id';
            $seen_pools[$pool_key] = true;
            if (isset($pool['name']) && !saved_label_valid($pool['name'], 96))
                return 'pool has an invalid name';
            if (isset($pool['user']) && $pool['user'] !== null &&
                (!is_string($pool['user']) || preg_match('//u', $pool['user']) !== 1 || preg_match('/[\x00-\x1f\x7f]/', $pool['user']) === 1))
                return 'pool has an invalid user';
            if (isset($pool['pass']) && $pool['pass'] !== null &&
                (!is_string($pool['pass']) || preg_match('//u', $pool['pass']) !== 1 || preg_match('/[\x00-\x1f\x7f]/', $pool['pass']) === 1))
                return 'pool has an invalid password';
            if (isset($pool['algo']) && $pool['algo'] !== null) {
                $pool_algo_ok = is_string($pool['algo']) && (
                    bkb_canonical_pool_algo($pool['algo']) !== null ||
                    ($allow_legacy_algo && saved_legacy_algo_token_safe($pool['algo']))
                );
                if (!$pool_algo_ok) return 'pool has an invalid algorithm';
            }
        }
    }
    return null;
}

function normalize_saved_pools_for_load($payload) {
    $normalized = normalize_saved_pools($payload, true);
    return array('categories' => $normalized['categories']);
}

// Preserve unsupported tokens for incremental repair. Supported categories
// go through the normal catalog-wide grouping and split logic.
function normalize_unsupported_saved_category($category, $pools) {
    $raw_cat_algo = (isset($category['algo']) && is_string($category['algo'])) ? trim($category['algo']) : '';
    $canon_cat = ($raw_cat_algo !== '') ? bkb_canonical_pool_algo($raw_cat_algo) : null;
    if ($raw_cat_algo !== '' && $canon_cat === null) {
        $legacy_tok = strtolower($raw_cat_algo);
        $category['algo'] = $legacy_tok;
        $category['unsupported_algo'] = true;
        $clean_pools = array();
        foreach ($pools as $pool) {
            if (!is_array($pool)) continue;
            $pa = (isset($pool['algo']) && is_string($pool['algo'])) ? trim($pool['algo']) : '';
            $pc = ($pa !== '') ? bkb_canonical_pool_algo($pa) : null;
            if ($pa !== '' && $pc === null) {
                // Preserve each pool's own distinct legacy token instead of overwriting it.
                $pool['algo'] = strtolower($pa);
            } elseif ($pc !== null) {
                $pool['algo'] = $pc;
            } else {
                $pool['algo'] = $legacy_tok;
            }
            $pool['unsupported_algo'] = true;
            $clean_pools[] = $pool;
        }
        $category['pools'] = $clean_pools;
        return $category;
    }
    $has_unsupported_pool = false;
    foreach ($pools as $pool) {
        if (is_array($pool) && isset($pool['algo']) && is_string($pool['algo']) && trim($pool['algo']) !== '' &&
            bkb_canonical_pool_algo($pool['algo']) === null) {
            $has_unsupported_pool = true;
            break;
        }
    }
    if ($has_unsupported_pool) {
        $clean_pools = array();
        $cat_unsup = false;
        foreach ($pools as $pool) {
            if (!is_array($pool)) continue;
            $pa = (isset($pool['algo']) && is_string($pool['algo'])) ? trim($pool['algo']) : '';
            $pc = ($pa !== '') ? bkb_canonical_pool_algo($pa) : (($canon_cat !== null) ? $canon_cat : 'blake256r8');
            if ($pc === null) {
                $pool['algo'] = strtolower($pa);
                $pool['unsupported_algo'] = true;
                $cat_unsup = true;
            } else {
                $pool['algo'] = ($canon_cat !== null) ? $canon_cat : $pc;
                unset($pool['unsupported_algo']);
            }
            $clean_pools[] = $pool;
        }
        if ($canon_cat !== null) {
            $category['algo'] = $canon_cat;
        } else {
            // Do not promote an unsupported pool token onto a category that had no algo on disk.
            unset($category['algo']);
        }
        if ($cat_unsup) $category['unsupported_algo'] = true;
        $category['pools'] = $clean_pools;
        return $category;
    }
    return null;
}

// Collect existing unsupported legacy algorithm tokens on disk keyed by (category ID, pool ID).
function saved_pools_legacy_unsupported_map($catalog) {
    $cats = array();
    $pools = array();
    $cat_inherited_members = array();
    if (!is_array($catalog) || !isset($catalog['categories']) || !is_array($catalog['categories'])) {
        return array('categories' => $cats, 'pools' => $pools, 'cat_inherited_members' => $cat_inherited_members);
    }
    foreach ($catalog['categories'] as $cat) {
        if (!is_array($cat) || !array_key_exists('id', $cat) || !bkb_nonempty_id($cat['id'])) continue;
        $cid = (string)$cat['id'];
        $ca = (isset($cat['algo']) && is_string($cat['algo'])) ? trim($cat['algo']) : '';
        $row_is_legacy = ($ca !== '' && bkb_canonical_pool_algo($ca) === null && saved_legacy_algo_token_safe($ca));
        if ($row_is_legacy && !isset($cats[$cid])) {
            $cats[$cid] = strtolower($ca);
        }
        $plist = (isset($cat['pools']) && is_array($cat['pools'])) ? $cat['pools'] : array();
        foreach ($plist as $p) {
            if (!is_array($p) || !array_key_exists('id', $p) || !bkb_nonempty_id($p['id'])) continue;
            $pid = (string)$p['id'];
            $pa = (isset($p['algo']) && is_string($p['algo'])) ? trim($p['algo']) : '';
            if ($pa !== '' && bkb_canonical_pool_algo($pa) === null && saved_legacy_algo_token_safe($pa)) {
                if (!isset($pools[$cid])) $pools[$cid] = array();
                $pools[$cid][$pid] = strtolower($pa);
                unset($cat_inherited_members[$cid][$pid]);
            } elseif ($row_is_legacy && isset($cats[$cid]) && strtolower($ca) === $cats[$cid] && !isset($pools[$cid][$pid])) {
                // Only pools inside a legacy category row without their own distinct legacy token may inherit it.
                if (!isset($cat_inherited_members[$cid])) $cat_inherited_members[$cid] = array();
                $cat_inherited_members[$cid][$pid] = true;
            }
        }
    }
    return array('categories' => $cats, 'pools' => $pools, 'cat_inherited_members' => $cat_inherited_members);
}

// Allow incremental repair of multi-entry legacy catalogs: existing unsupported
// (category ID, pool ID, token) tuples may stay unchanged while another entry is
// edited/deleted, but newly added, moved, duplicated (including same-category),
// or altered unsupported algorithm tokens are always rejected.
function saved_pools_incremental_legacy_allowed($payload, $existing_catalog) {
    $legacy = saved_pools_legacy_unsupported_map($existing_catalog);
    if (empty($legacy['categories']) && empty($legacy['pools'])) return false;
    if (!is_array($payload) || !isset($payload['categories']) || !is_array($payload['categories'])) return false;
    $seen_cats = array();
    $seen_pools = array();
    foreach ($payload['categories'] as $cat) {
        if (!is_array($cat) || !array_key_exists('id', $cat) || !bkb_nonempty_id($cat['id'])) return false;
        $cid = (string)$cat['id'];
        if (isset($seen_cats[$cid])) return false;
        $seen_cats[$cid] = true;
        $ca = (isset($cat['algo']) && is_string($cat['algo'])) ? trim($cat['algo']) : '';
        $cat_is_legacy = ($ca !== '' && bkb_canonical_pool_algo($ca) === null);
        $cat_tok = $cat_is_legacy ? strtolower($ca) : null;
        if ($cat_is_legacy) {
            if (!isset($legacy['categories'][$cid]) || $legacy['categories'][$cid] !== $cat_tok) {
                return false;
            }
        }
        $plist = (isset($cat['pools']) && is_array($cat['pools'])) ? $cat['pools'] : array();
        foreach ($plist as $p) {
            if (!is_array($p) || !array_key_exists('id', $p) || !bkb_nonempty_id($p['id'])) return false;
            $pid = (string)$p['id'];
            if (isset($seen_pools[$pid])) return false;
            $seen_pools[$pid] = true;
            $pa = (isset($p['algo']) && is_string($p['algo'])) ? trim($p['algo']) : '';
            $pool_is_legacy = ($pa !== '' && bkb_canonical_pool_algo($pa) === null);
            if ($pool_is_legacy) {
                $tok = strtolower($pa);
                $explicit_ok = isset($legacy['pools'][$cid][$pid]) && $legacy['pools'][$cid][$pid] === $tok;
                $inherited_ok = $cat_is_legacy && $tok === $cat_tok && !empty($legacy['cat_inherited_members'][$cid][$pid]);
                if (!$explicit_ok && !$inherited_ok) return false;
            } elseif ($cat_is_legacy) {
                // Any pool under an unsupported category inherits its unsupported algo;
                // only pre-existing non-distinct-token members of that exact legacy category may remain.
                if (empty($legacy['cat_inherited_members'][$cid][$pid])) return false;
            }
        }
    }
    return true;
}

function saved_pools_strip_ui_flags($catalog) {
    if (!is_array($catalog) || !isset($catalog['categories']) || !is_array($catalog['categories'])) {
        return array('categories' => array());
    }
    foreach ($catalog['categories'] as &$cat) {
        if (!is_array($cat)) continue;
        unset($cat['unsupported_algo']);
        if (isset($cat['pools']) && is_array($cat['pools'])) {
            foreach ($cat['pools'] as &$p) {
                if (is_array($p)) unset($p['unsupported_algo']);
            }
            unset($p);
        }
    }
    unset($cat);
    return $catalog;
}

function normalize_saved_pools($payload, $preserve_legacy = false) {
    if (!is_array($payload) || !isset($payload['categories']) || !is_array($payload['categories'])) {
        return array('categories' => array());
    }
    // Reserve every original ID and name, including later legacy categories,
    // before allocating any of the generated split categories.
    $used_ids = array();
    $used_names = array();
    foreach ($payload['categories'] as $cat) {
        if (is_array($cat)) {
            if (isset($cat['id']) && is_string($cat['id'])) $used_ids[$cat['id']] = true;
            if (isset($cat['name']) && is_string($cat['name'])) $used_names[strtolower(trim($cat['name']))] = true;
        }
    }
    $normalized = array();
    foreach ($payload['categories'] as $category) {
        if (!is_array($category)) continue;
        if (isset($category['color']) && saved_category_color_valid($category['color'])) {
            $category['color'] = strtolower(trim($category['color']));
        } else {
            unset($category['color']);
        }
        $pools = (isset($category['pools']) && is_array($category['pools'])) ? $category['pools'] : array();
        if ($preserve_legacy) {
            $legacy = normalize_unsupported_saved_category($category, $pools);
            if ($legacy !== null) {
                $normalized[] = $legacy;
                continue;
            }
        }
        $has_cat_algo = isset($category['algo']) && is_string($category['algo']) && trim($category['algo']) !== '';
        if ($has_cat_algo) {
            $cat_algo = saved_pool_algo_norm($category['algo']);
            $clean_pools = array();
            foreach ($pools as $pool) {
                if (!is_array($pool)) continue;
                $pool['algo'] = $cat_algo;
                $clean_pools[] = $pool;
            }
            $category['algo'] = $cat_algo;
            $category['pools'] = $clean_pools;
            $normalized[] = $category;
            continue;
        }
        // Legacy category without category-level algo: infer from pools and
        // auto-split mixed-algo categories so no pool silently changes algo.
        if (empty($pools)) {
            $category['algo'] = 'blake256r8';
            $category['pools'] = array();
            $normalized[] = $category;
            continue;
        }
        $groups = array();
        foreach ($pools as $pool) {
            if (!is_array($pool)) continue;
            $algo = saved_pool_algo_norm(isset($pool['algo']) ? $pool['algo'] : '');
            $pool['algo'] = $algo;
            if (!isset($groups[$algo])) $groups[$algo] = array();
            $groups[$algo][] = $pool;
        }
        $first = true;
        $base_id = isset($category['id']) && is_string($category['id']) ? $category['id'] : 'cat';
        $base_name = isset($category['name']) && is_string($category['name']) ? trim($category['name']) : 'CATEGORY';
        foreach ($groups as $algo => $group_pools) {
            if ($first) {
                $entry = $category;
                $entry['algo'] = $algo;
                $entry['pools'] = $group_pools;
                $normalized[] = $entry;
                $first = false;
                continue;
            }
            $id_suffix = '-' . $algo;
            $cand_id = substr($base_id, 0, max(1, 128 - strlen($id_suffix))) . $id_suffix;
            $n = 2;
            while (isset($used_ids[$cand_id])) {
                $alt_suffix = $id_suffix . '-' . $n;
                $cand_id = substr($base_id, 0, max(1, 128 - strlen($alt_suffix))) . $alt_suffix;
                $n++;
            }
            $used_ids[$cand_id] = true;

            $name_suffix = ' (' . saved_pool_algo_label($algo) . ')';
            $cand_name = rtrim(substr($base_name, 0, max(1, 64 - strlen($name_suffix)))) . $name_suffix;
            $m = 2;
            while (isset($used_names[strtolower($cand_name)])) {
                $alt_name_suffix = ' (' . saved_pool_algo_label($algo) . ' ' . $m . ')';
                $cand_name = rtrim(substr($base_name, 0, max(1, 64 - strlen($alt_name_suffix)))) . $alt_name_suffix;
                $m++;
            }
            $used_names[strtolower($cand_name)] = true;

            $normalized[] = array(
                'id' => $cand_id,
                'name' => $cand_name,
                'algo' => $algo,
                'pools' => $group_pools,
            );
        }
    }
    $out = $payload;
    $out['categories'] = $normalized;
    return $out;
}

function saved_pools_delete_match_count($catalog, $by_category, $id) {
    if (!isset($catalog['categories']) || !is_array($catalog['categories'])) return 0;
    $matches = 0;
    foreach ($catalog['categories'] as $category) {
        if (!is_array($category)) continue;
        if ($by_category) {
            $rows = array($category);
        } else {
            if (!isset($category['pools']) || !is_array($category['pools'])) continue;
            $rows = $category['pools'];
        }
        foreach ($rows as $row) {
            if (is_array($row) && isset($row['id']) && bkb_nonempty_id($row['id']) &&
                (string)$row['id'] === $id) $matches++;
        }
    }
    return $matches;
}

// Talk to the local sgminer API (same channel the fan-controller uses).
function bk_sgminer_api($command, $parameter = null, $timeout = 4) {
    $payload = array('command' => $command);
    if ($parameter !== null) $payload['parameter'] = $parameter;
    $errno = 0; $errstr = '';
    $sock = @fsockopen('127.0.0.1', 4028, $errno, $errstr, $timeout);
    if (!$sock) return array(null, 'api connect failed: ' . $errstr);
    stream_set_timeout($sock, $timeout);
    @fwrite($sock, json_encode($payload));
    $data = '';
    while (!feof($sock)) {
        $chunk = @fread($sock, 8192);
        if ($chunk === false || $chunk === '') break;
        $data .= $chunk;
    }
    @fclose($sock);
    $text = trim(str_replace("\x00", '', $data));
    $json = json_decode($text, true);
    return array($json !== null ? $json : $text, null);
}

// Persist the manual fan percent into miner.options.json (baikal-fan).
// Live manual fan control is intentionally disabled here. Auto Fan uses the
// narrowly constrained bkbfan API verb from the root-side controller.
function bk_persist_manual_fan($path, $fan) {
    $fan = max(40, min(100, (int)$fan));
    $snap = bk_snapshot_file($path);
    if (empty($snap['ok']) || empty($snap['exists']) || !is_string($snap['content'])) return false;
    $opts = @json_decode($snap['content'], true);
    if (!is_array($opts)) return false;
    $found = false;
    foreach ($opts as &$o) {
        if (isset($o['key']) && $o['key'] === 'baikal-fan') { $o['value'] = (string)$fan; $found = true; break; }
    }
    unset($o);
    if (!$found) {
        $opts[] = array('key' => 'baikal-fan', 'value' => (string)$fan,
                        'description' => 'BK-B manual fan percent');
    }
    $published = false;
    if (!write_json_file($path, $opts, false, $published)) {
        if ($published) bk_restore_file($path, $snap);
        return false;
    }
    return true;
}

// Atomically update miner.options.json keys (null deletes the key).
function bk_apply_miner_options_atomic($path, $updates) {
    $raw = bs_read_regular_file_bounded($path);
    $opts = is_string($raw) ? @json_decode($raw, true) : null;
    if (!is_array($opts)) return array('ok' => false, 'published' => false, 'error' => 'failed to read ' . $path);
    $out = array();
    $seen = array();
    foreach ($opts as $o) {
        if (!is_array($o) || !isset($o['key'])) continue;
        $k = $o['key'];
        if (array_key_exists($k, $updates)) {
            $seen[$k] = true;
            if ($updates[$k] === null) continue;
            $o['value'] = $updates[$k];
        }
        $out[] = $o;
    }
    foreach ($updates as $k => $v) {
        if (isset($seen[$k]) || $v === null) continue;
        $out[] = array('key' => $k, 'value' => $v);
    }
    $published = false;
    if (!write_json_file($path, $out, false, $published)) {
        return array('ok' => false, 'published' => $published, 'error' => 'failed to write ' . $path);
    }
    return array('ok' => true, 'published' => true, 'options' => $out);
}

// Atomically update fan curve and optional Auto/Manual fan mode in scripta.conf.
function bk_apply_scripta_fan_atomic($path, $fan_updates) {
    $st = @lstat($path);
    $absent = ($st === false && function_exists('bs_path_definitely_absent') && bs_path_definitely_absent($path));
    if ($absent) {
        $conf = array();
    } else {
        $raw = (is_array($st) && function_exists('bs_read_regular_file_bounded'))
            ? bs_read_regular_file_bounded($path) : false;
        if (!is_string($raw) || !is_object(@json_decode($raw, false))) {
            return array('ok' => false, 'published' => false, 'error' => 'failed to safely read ' . $path);
        }
        $conf = @json_decode($raw, true);
        if (!is_array($conf)) {
            return array('ok' => false, 'published' => false, 'error' => 'failed to safely read ' . $path);
        }
    }
    $fan_keys = array('userAutoFan', 'userAutoFanMin', 'userAutoFanTarget',
                      'userAutoFanMidTemp', 'userAutoFanMidFan', 'userAutoFanFull');
    $changed = false;
    foreach ($fan_keys as $k) {
        if (array_key_exists($k, $fan_updates)) {
            if (!array_key_exists($k, $conf) || $conf[$k] !== $fan_updates[$k]) {
                $changed = true;
            }
            $conf[$k] = $fan_updates[$k];
        }
    }
    if ($changed && !empty($conf['userAutoFan'])) {
        $conf['userAutoFanRevision'] = md5(uniqid('fan-', true));
        $conf['userAutoFanRequestedAt'] = time();
    }
    $published = false;
    if (!write_json_file($path, $conf, false, $published)) {
        return array('ok' => false, 'published' => $published, 'error' => 'failed to write ' . $path);
    }
    return array('ok' => true, 'published' => true, 'settings' => $conf);
}

// Validate candidate board assignments against saved-pools.json and firmware rules.
function bk_validate_profile_assignments($raw_assignments, $catalog, $allow_mixed) {
    $clean = array();
    $pool_meta = saved_pool_meta_by_id($catalog);
    $missing = array();
    $cleared_missing_failovers = 0;
    foreach (array('0', '1', '2') as $bid) {
        $slot = (is_array($raw_assignments) && isset($raw_assignments[$bid])) ? $raw_assignments[$bid] : null;
        $pri = null;
        $fo = null;
        $pname = null;
        $algo = null;
        if (is_array($slot)) {
            if (isset($slot['primary']) && is_string($slot['primary']) && $slot['primary'] !== '') $pri = $slot['primary'];
            if ($pri !== null && isset($slot['failover']) && is_string($slot['failover']) && $slot['failover'] !== '') $fo = $slot['failover'];
            if (isset($slot['pool_name']) && is_string($slot['pool_name'])) $pname = $slot['pool_name'];
            if (isset($slot['algo']) && is_string($slot['algo'])) $algo = $slot['algo'];
        } elseif (is_string($slot) && $slot !== '') {
            $pri = $slot;
        }
        if ($pri !== null && !isset($pool_meta[$pri])) {
            $missing[] = array(
                'board' => (int)$bid,
                'pool_id' => $pri,
                'pool_name' => $pname !== null ? $pname : $pri,
                'algo' => $algo,
            );
        }
        if ($fo !== null && !isset($pool_meta[$fo])) {
            $fo = null;
            $cleared_missing_failovers++;
        }
        $clean[$bid] = array('primary' => $pri, 'failover' => $fo);
    }
    if (!empty($missing)) {
        $parts = array();
        foreach ($missing as $m) {
            $parts[] = 'Board ' . $m['board'] . ' (' . $m['pool_name'] . ')';
        }
        return array(
            'ok' => false,
            'status' => 409,
            'body' => array(
                'ok' => false,
                'code' => 'missing_profile_pools',
                'missing_pools' => $missing,
                'error' => 'Saved pool(s) referenced by this profile no longer exist: ' . implode(', ', $parts) . '.',
            ),
        );
    }
    $sanitized = sanitize_same_endpoint_failovers($clean, $catalog) + $cleared_missing_failovers;
    $conflict = pool_algorithm_conflict($clean, $catalog, true, $allow_mixed);
    if ($conflict !== null) {
        $conflict['ok'] = false;
        return array('ok' => false, 'status' => 409, 'body' => $conflict);
    }
    return array('ok' => true, 'assignments' => $clean, 'sanitized_failovers' => $sanitized);
}

function bk_clock_profile_for_json($profile) {
    if (is_array($profile) && isset($profile['board_assignments']) && is_array($profile['board_assignments'])) {
        $ba = array();
        foreach (array('0', '1', '2') as $bid) {
            if (isset($profile['board_assignments'][$bid]) && is_array($profile['board_assignments'][$bid])) {
                $ba[$bid] = (object)$profile['board_assignments'][$bid];
            } else {
                $ba[$bid] = (object)array('primary' => null, 'failover' => null, 'algo' => null, 'pool_name' => null);
            }
        }
        $profile['board_assignments'] = (object)$ba;
    }
    return $profile;
}

function bk_clock_profiles_for_json($profiles) {
    $out = array();
    if (!is_array($profiles)) return $out;
    foreach ($profiles as $p) {
        $out[] = bk_clock_profile_for_json($p);
    }
    return $out;
}

function bk_snapshot_file($path) {
    if (!is_string($path) || $path === '') {
        return array('ok' => false, 'exists' => false, 'content' => null, 'mode' => 0664);
    }
    $st = @lstat($path);
    if ($st === false && bs_path_definitely_absent($path)) {
        return array('ok' => true, 'exists' => false, 'content' => null, 'mode' => 0664);
    }
    if (!is_array($st)) {
        return array('ok' => false, 'exists' => true, 'content' => null, 'mode' => 0664);
    }
    $raw = bs_read_regular_file_bounded($path, 4194304);
    if (!is_string($raw)) {
        return array('ok' => false, 'exists' => true, 'content' => null, 'mode' => 0664);
    }
    return array(
        'ok' => true,
        'exists' => true,
        'content' => $raw,
        'mode' => isset($st['mode']) ? ($st['mode'] & 0777) : 0664,
    );
}

function bk_restore_file($path, $snap) {
    if (!is_array($snap) || empty($snap['ok'])) return false;
    if (empty($snap['exists'])) {
        if (file_exists($path)) return @unlink($path);
        return true;
    }
    if (!is_string($snap['content'])) return false;
    return bk_write_bytes_atomic($path, $snap['content'], isset($snap['mode']) ? (int)$snap['mode'] : 0664, false);
}

function bk_rollback_all($pairs) {
    $failed = array();
    foreach ($pairs as $pair) {
        if (!bk_restore_file($pair[0], $pair[1])) {
            $failed[] = $pair[0];
        }
    }
    return array('ok' => empty($failed), 'failed' => $failed);
}

function bk_rollback_error($base_error, $rb) {
    $out = array('ok' => false, 'error' => $base_error);
    if (is_array($rb) && empty($rb['ok'])) {
        $out['rollback_failed'] = true;
        $out['rollback_failed_files'] = $rb['failed'];
        $out['error'] .= '; rollback failed for: ' . implode(', ', $rb['failed']);
    }
    return $out;
}

function bk_sync_clock_rules_base($rules_path, $indices, $experimental, $old_options = null, $assignments = null, $catalog = null, $explicit_reset = null, $edited_boards = null, $manual_base_indices = null) {
    if (!is_string($rules_path) || $rules_path === '' || !file_exists($rules_path)) {
        return true;
    }
    $raw = read_json_file($rules_path, null);
    if (!is_array($raw)) return true;
    if ($old_options !== null) {
        $merged = bkb_merge_clock_rules_base($raw, $old_options, $indices, $experimental, $assignments, $catalog, $explicit_reset, $edited_boards, $manual_base_indices);
        if (empty($merged['changed'])) return true;
        return write_json_file($rules_path, bkb_clock_rules_for_json($merged['rules']));
    }
    $norm = bkb_normalize_clock_rules($raw);
    $has_rules = (!empty($norm['categories']) || !empty($norm['pools']));
    if (!$has_rules && !isset($norm['base_indices'])) {
        return true;
    }
    if ($has_rules) {
        $norm['base_indices'] = array((int)$indices[0], (int)$indices[1], (int)$indices[2]);
        $norm['base_experimental'] = (bool)$experimental;
    } else {
        unset($norm['base_indices'], $norm['base_experimental']);
    }
    return write_json_file($rules_path, bkb_clock_rules_for_json($norm));
}

// Resolve and apply V2 category/pool clock rules to miner.options.json (no restart).
function bk_apply_clock_rules_to_options($rules_path, $assignments, $catalog, $options_path, $scripta_conf_path, $etc_dir) {
    if (!firmware_supports_mixed_algorithms($etc_dir) || !firmware_supports_clocks($etc_dir)) {
        return array('ok' => true, 'applied' => false, 'changed' => false);
    }
    $conf = read_json_file($scripta_conf_path, array());
    if (!is_array($conf) || empty($conf['userAdjustableClocks'])) {
        return array('ok' => true, 'applied' => false, 'changed' => false);
    }
    $raw_rules = read_json_file($rules_path, array());
    $rules = bkb_normalize_clock_rules($raw_rules);
    $has_rules = (!empty($rules['categories']) || !empty($rules['pools']));
    $has_base = isset($rules['base_indices']);
    if (!$has_rules && !$has_base) {
        return array('ok' => true, 'applied' => false, 'changed' => false);
    }
    $current_options = read_json_file($options_path, array());
    $resolved = bkb_resolve_board_clock_rules($assignments, $catalog, $rules, $current_options);
    if (empty($resolved['applied']) && empty($resolved['changed'])) {
        if (!$has_rules && $has_base) {
            $rules_snap = bk_snapshot_file($rules_path);
            if (empty($rules_snap['ok'])) {
                return array('ok' => false, 'applied' => false, 'changed' => false, 'error' => 'failed to snapshot ' . $rules_path);
            }
            unset($rules['base_indices'], $rules['base_experimental']);
            $rules_pub = false;
            if (!write_json_file($rules_path, bkb_clock_rules_for_json($rules), false, $rules_pub)) {
                $rb = $rules_pub ? bk_rollback_all(array(array($rules_path, $rules_snap))) : array('ok' => true, 'failed' => array());
                $err = bk_rollback_error('failed to write ' . $rules_path, $rb);
                $err['applied'] = false;
                $err['changed'] = false;
                return $err;
            }
        }
        return array('ok' => true, 'applied' => false, 'changed' => false);
    }
    $rules_snap = bk_snapshot_file($rules_path);
    $opts_snap = bk_snapshot_file($options_path);
    if (empty($rules_snap['ok']) || empty($opts_snap['ok'])) {
        return array('ok' => false, 'applied' => false, 'changed' => false, 'error' => 'failed to snapshot clock configuration');
    }
    $rules_updated = false;
    if ($has_rules && !$has_base && !empty($resolved['changed'])) {
        $rules['base_indices'] = $resolved['base_indices'];
        $rules['base_experimental'] = !empty($resolved['base_experimental']);
        $rules_pub = false;
        if (!write_json_file($rules_path, bkb_clock_rules_for_json($rules), false, $rules_pub)) {
            $rb = $rules_pub ? bk_rollback_all(array(array($rules_path, $rules_snap))) : array('ok' => true, 'failed' => array());
            $err = bk_rollback_error('failed to write ' . $rules_path, $rb);
            $err['applied'] = false;
            $err['changed'] = false;
            return $err;
        }
        $rules_updated = true;
    } elseif (!$has_rules && $has_base) {
        unset($rules['base_indices'], $rules['base_experimental']);
        $rules_pub = false;
        if (!write_json_file($rules_path, bkb_clock_rules_for_json($rules), false, $rules_pub)) {
            $rb = $rules_pub ? bk_rollback_all(array(array($rules_path, $rules_snap))) : array('ok' => true, 'failed' => array());
            $err = bk_rollback_error('failed to write ' . $rules_path, $rb);
            $err['applied'] = false;
            $err['changed'] = false;
            return $err;
        }
        $rules_updated = true;
    }
    $opt_updates = array(
        'baikal-clock-mode' => $resolved['mode'],
        'blakestream-clock-scope' => $resolved['scope'],
        'baikal-experimental-clock-index' => $resolved['experimental'] ? true : null,
        'baikal-board-clock-index' => $resolved['experimental'] ? implode(':', $resolved['clock_indices']) : null,
    );
    $opt_res = bk_apply_miner_options_atomic($options_path, $opt_updates);
    if (!$opt_res['ok']) {
        $rb_pairs = array();
        if (!empty($opt_res['published'])) $rb_pairs[] = array($options_path, $opts_snap);
        if ($rules_updated) $rb_pairs[] = array($rules_path, $rules_snap);
        $rb = !empty($rb_pairs) ? bk_rollback_all($rb_pairs) : array('ok' => true, 'failed' => array());
        $err = bk_rollback_error($opt_res['error'], $rb);
        $err['applied'] = false;
        $err['changed'] = false;
        return $err;
    }
    return array(
        'ok' => true,
        'applied' => !empty($resolved['applied']),
        'changed' => !empty($resolved['changed']),
        'matched' => $resolved['matched'],
        'clock_indices' => $resolved['clock_indices'],
        'experimental' => $resolved['experimental'],
        'options' => $opt_res['options'],
    );
}

function clock_sample_profile($sample) {
    $clock = isset($sample['rc']) ? (int)$sample['rc'] : (isset($sample['cc']) ? (int)$sample['cc'] : (isset($sample['c']) ? (int)$sample['c'] : 400));
    $recover = isset($sample['rec']) ? (int)$sample['rec'] : 40;
    $cutoff = isset($sample['cut']) ? (int)$sample['cut'] : 55;
    $fan = isset($sample['fan']) ? (int)$sample['fan'] : 0;
    $fan_mode = isset($sample['fm']) ? (string)$sample['fm'] : 'manual';
    $clock_mode = isset($sample['cm']) ? (string)$sample['cm'] : 'incompatible';
    if ($clock_mode !== 'global' && $clock_mode !== 'individual') {
        $clock_mode = 'incompatible';
    }
    $experimental = !empty($sample['xp']);
    $clock_index = isset($sample['pi']) ? (int)$sample['pi'] : 0;
    return array(
        'key' => $clock_mode . ':' . $clock . ':' . $recover . ':' . $cutoff . ':' . $fan . ':' . $fan_mode . ($experimental ? ':clock_index:' . $clock_index : ''),
        'experimental' => $experimental,
        'clock_index' => $clock_index,
        'clock_mode' => $clock_mode,
        'clock' => $clock,
        'recover' => $recover,
        'cutoff' => $cutoff,
        'fan' => $fan,
        'fan_mode' => $fan_mode,
    );
}

function clock_time_profile_from_rows($rows) {
    if (empty($rows) || !isset($rows[0]['sample']) || !is_array($rows[0]['sample'])) {
        return null;
    }
    $profile = clock_sample_profile($rows[0]['sample']);
    $pool_parts = array();
    $clock_parts = array();
    foreach ($rows as $row) {
        $bid = isset($row['board_id']) ? (int)$row['board_id'] : 0;
        $s = isset($row['sample']) && is_array($row['sample']) ? $row['sample'] : array();
        $pool = isset($s['pool']) ? clean_clock_pool_url($s['pool']) : '';
        $pool_parts[] = $bid . '=' . $pool;
        $applied_clock = isset($s['cc']) ? (int)$s['cc'] : (isset($s['rc']) ? (int)$s['rc'] : $profile['clock']);
        $clock_parts[] = $bid . '=' . (!empty($s['xp']) ? 'clock_index:' . (int)$s['pi'] : $applied_clock);
    }
    sort($pool_parts, SORT_STRING);
    sort($clock_parts, SORT_STRING);
    $profile['pool_signature'] = implode('|', $pool_parts);
    $profile['applied_clock_signature'] = implode('|', $clock_parts);
    $profile['run_key'] = $profile['clock_mode'] . '|' . $profile['clock'] . '|' . $profile['applied_clock_signature'] . '|' . $profile['pool_signature'];
    return $profile;
}

function clock_sample_profile_matches($sample, $profile_key) {
    if ($profile_key === '') return true;
    if (is_array($sample) && isset($sample['prof']) && (string)$sample['prof'] === $profile_key) {
        return true;
    }
    $profile = clock_sample_profile($sample);
    return isset($profile['key']) && $profile['key'] === $profile_key;
}

function clock_aggregate_board($board_id, $samples, $include_live_rates = true) {
    if ($samples instanceof BSClockHistorySamples) {
        $first = $samples->at(0);
        $latest = $samples->at(count($samples) - 1);
    } else {
        usort($samples, function($a, $b) {
            return ((int)$a['t']) - ((int)$b['t']);
        });
        foreach ($samples as &$sample) {
            if (is_array($sample) && isset($sample['pool'])) {
                $sample['pool'] = clean_clock_pool_url($sample['pool']);
            }
        }
        unset($sample);
        $latest = end($samples);
        $first = isset($samples[0]) ? $samples[0] : array();
    }
    $sample_count = count($samples);
    $sum_mhs5s = 0.0;
    $sum_clock = 0.0;
    $sum_requested_clock = 0.0;
    $sum_temp = 0.0;
    $min_temp = null;
    $max_temp = null;
    $delta_a = 0;
    $delta_r = 0;
    $delta_hw = 0;
    $prev = null;

    foreach ($samples as $s) {
        $temp = isset($s['tmp']) ? (float)$s['tmp'] : 0.0;
        $sum_temp += $temp;
        if ($min_temp === null || $temp < $min_temp) $min_temp = $temp;
        if ($max_temp === null || $temp > $max_temp) $max_temp = $temp;
        $sum_mhs5s += isset($s['m5']) ? (float)$s['m5'] : 0.0;
        $sum_clock += isset($s['c']) ? (float)$s['c'] : 0.0;
        $sum_requested_clock += isset($s['rc']) ? (float)$s['rc'] : 0.0;

        if ($prev !== null) {
            $da = (isset($s['a']) ? (int)$s['a'] : 0) - (isset($prev['a']) ? (int)$prev['a'] : 0);
            $dr = (isset($s['r']) ? (int)$s['r'] : 0) - (isset($prev['r']) ? (int)$prev['r'] : 0);
            $dh = (isset($s['hw']) ? (int)$s['hw'] : 0) - (isset($prev['hw']) ? (int)$prev['hw'] : 0);
            if ($da > 0) $delta_a += $da;
            if ($dr > 0) $delta_r += $dr;
            if ($dh > 0) $delta_hw += $dh;
        }
        $prev = $s;
    }

    $shares = $delta_a + $delta_r;
    // Legacy raw logs are not synchronized measurement evidence. Only display
    // the current reducer windows when this history view is on that context.
    $current_rates = $include_live_rates ? bs_accepted_rates_by_board() : array();
    $current = isset($current_rates[$board_id]) ? $current_rates[$board_id] : array();
    $matching = isset($latest['t']) && abs(time() - $latest['t']) <= 120;
    foreach (array('pid', 'hs', 'ds', 'cg', 're', 'ee', 'xp', 'pi', 'scc', 'ep') as $key) {
        if (!isset($latest[$key], $current['context'][$key]) || (string)$latest[$key] !== (string)$current['context'][$key]) $matching = false;
    }
    $accepted_15m = $matching ? $current['15m'] : array('valid' => false);
    $accepted_1h = $matching ? $current['1h'] : array('valid' => false);
    return array(
        'id' => (int)$board_id,
        'status' => isset($latest['st']) ? $latest['st'] : '',
        'sample_count' => $sample_count,
        'first_seen' => isset($first['t']) ? (int)$first['t'] : 0,
        'last_seen' => isset($latest['t']) ? (int)$latest['t'] : 0,
        'clock' => isset($latest['c']) ? (int)$latest['c'] : 0,
        'reported_clock' => isset($latest['c']) ? (int)$latest['c'] : 0,
        'reported_clock_code' => isset($latest['fcc']) ? (int)$latest['fcc'] : 0,
        'sent_clock_index' => isset($latest['scc']) ? (int)$latest['scc'] : 0,
        'command_verified' => !empty($latest['cv']),
        'clock_mode' => (isset($latest['cm']) &&
            ($latest['cm'] === 'global' || $latest['cm'] === 'individual'))
            ? $latest['cm'] : 'incompatible',
        'requested_clock' => isset($latest['rc']) ? (int)$latest['rc'] : 0,
        'experimental' => !empty($latest['xp']),
        'requested_clock_index' => isset($latest['pi']) ? (int)$latest['pi'] : 0,
        'configured_clock' => isset($latest['cc']) ? (int)$latest['cc'] : (isset($latest['rc']) ? (int)$latest['rc'] : 0),
        'avg_clock' => $sample_count ? round($sum_clock / $sample_count, 1) : 0,
        'avg_requested_clock' => $sample_count ? round($sum_requested_clock / $sample_count, 1) : 0,
        'fan' => isset($latest['fan']) ? (int)$latest['fan'] : 0,
        'fan_mode' => isset($latest['fm']) ? (string)$latest['fm'] : 'manual',
        'recover' => isset($latest['rec']) ? (int)$latest['rec'] : 40,
        'cutoff' => isset($latest['cut']) ? (int)$latest['cut'] : 55,
        'temp' => isset($latest['tmp']) ? (float)$latest['tmp'] : 0,
        'min_temp' => $min_temp === null ? 0 : $min_temp,
        'avg_temp' => $sample_count ? round($sum_temp / $sample_count, 1) : 0,
        'max_temp' => $max_temp === null ? 0 : $max_temp,
        'mhs5s' => isset($latest['m5']) ? (float)$latest['m5'] : 0,
        'mhsav' => isset($latest['ma']) ? (float)$latest['ma'] : 0,
        'avg_mhs5s' => $sample_count ? round($sum_mhs5s / $sample_count, 1) : 0,
        'accepted_15m' => !empty($accepted_15m['valid']) ? $accepted_15m['ghs'] * 1000.0 : null,
        'accepted_1h' => !empty($accepted_1h['valid']) ? $accepted_1h['ghs'] * 1000.0 : null,
        'accepted_15m_measuring' => empty($accepted_15m['valid']),
        'accepted_1h_measuring' => empty($accepted_1h['valid']),
        'accepted_delta' => $delta_a,
        'rejected_delta' => $delta_r,
        'reject_pct' => $shares > 0 ? round(($delta_r / $shares) * 100, 3) : 0,
        'hw_delta' => $delta_hw,
        'utility' => isset($latest['u']) ? (float)$latest['u'] : 0,
        'primary_pool_no' => isset($latest['pp']) ? (int)$latest['pp'] : -1,
        'effective_pool_no' => isset($latest['ep']) ? (int)$latest['ep'] : -1,
        'failover_active' => !empty($latest['fo']),
        'pool_url' => isset($latest['pool']) ? clean_clock_pool_url($latest['pool']) : '',
        'last_share_time' => isset($latest['ls']) ? (int)$latest['ls'] : 0,
        'samples' => $samples,
    );
}

if (!function_exists('bs_firmware_job_active')) {
    function bs_firmware_job_active($fw_run_dir = '/run/blakestream-firmware') {
        $pid_path = $fw_run_dir . '/bkb-firmware.pid';
        if (!is_file($pid_path) || is_link($pid_path)) return false;
        $raw = bs_read_regular_file_bounded($pid_path, 64);
        $pid = is_string($raw) ? (int) trim($raw) : 0;
        return ($pid > 1 && is_dir('/proc/' . $pid));
    }
}

$response = array();

if (in_array($action, array('save_pools', 'save_assignments', 'restart', 'apply_clock_profile', 'save_clock_and_assignments', 'save_clock_rules', 'set_manual_fan'), true)) {
    $pool_lock_path = $RUNTIME_DIR . '/pool-settings.lock';
    $pool_lock = false;
    $pl_st = @lstat($pool_lock_path);
    $pl_safe = is_array($pl_st)
        ? (($pl_st['mode'] & 0170000) === 0100000 && $pl_st['nlink'] === 1)
        : (!is_link($pool_lock_path) && !file_exists($pool_lock_path));
    if ($pl_safe) {
        $old_umask = umask(0117);
        $pool_lock = @fopen($pool_lock_path, 'c+b');
        umask($old_umask);
        if ($pool_lock !== false) {
            $pl_fst = @fstat($pool_lock);
            $pl_st2 = @lstat($pool_lock_path);
            if (!is_array($pl_fst) || ($pl_fst['mode'] & 0170000) !== 0100000 || $pl_fst['nlink'] !== 1 ||
                !is_array($pl_st2) || ($pl_st2['mode'] & 0170000) !== 0100000 ||
                $pl_st2['dev'] !== $pl_fst['dev'] || $pl_st2['ino'] !== $pl_fst['ino']) {
                @fclose($pool_lock);
                $pool_lock = false;
            } elseif (($pl_fst['mode'] & 0777) !== 0660) {
                @chmod($pool_lock_path, 0660);
            }
        }
    }
    if ($pool_lock === false || !flock($pool_lock, LOCK_EX | LOCK_NB)) {
        if (is_resource($pool_lock)) @fclose($pool_lock);
        http_response_code(503);
        echo json_encode(array('error' => 'Pool settings are busy. Try again shortly.'));
        exit;
    }
    if (bs_firmware_job_active()) {
        flock($pool_lock, LOCK_UN);
        fclose($pool_lock);
        http_response_code(503);
        echo json_encode(array('error' => 'A firmware operation is in progress. Wait for it to finish before changing miner settings.'));
        exit;
    }
}

switch ($action) {
    case 'load_clock_profiles':
        $response = normalize_clock_profiles(read_json_file($CLOCK_PROFILES, array('profiles' => array())));
        if (isset($response['profiles']) && is_array($response['profiles'])) {
            $response['profiles'] = bk_clock_profiles_for_json($response['profiles']);
        }
        $response['mixed_algorithms_allowed'] = firmware_supports_mixed_algorithms($ETC);
        break;

    case 'save_clock_profiles':
        $payload = get_payload();
        if (!is_array($payload) || !isset($payload['profiles']) || !is_array($payload['profiles'])) {
            http_response_code(400);
            $response = array('error' => 'invalid payload: expected {profiles: [...]}');
            break;
        }
        $clean = normalize_clock_profiles($payload);
        if (isset($clean['error'])) {
            http_response_code(400);
            $response = $clean;
            break;
        }
        $encoded_profiles = bk_clock_profiles_for_json($clean['profiles']);
        $prof_snap = bk_snapshot_file($CLOCK_PROFILES);
        if (empty($prof_snap['ok'])) {
            http_response_code(500);
            $response = array('error' => 'failed to snapshot ' . $CLOCK_PROFILES);
            break;
        }
        $prof_pub = false;
        if (!write_json_file($CLOCK_PROFILES, array('profiles' => $encoded_profiles), false, $prof_pub)) {
            $rb = $prof_pub ? bk_rollback_all(array(array($CLOCK_PROFILES, $prof_snap))) : array('ok' => true, 'failed' => array());
            http_response_code(500);
            $response = bk_rollback_error('failed to write ' . $CLOCK_PROFILES, $rb);
            break;
        }
        $response = array(
            'ok' => true,
            'profiles' => $encoded_profiles,
            'mixed_algorithms_allowed' => firmware_supports_mixed_algorithms($ETC),
        );
        break;

    case 'load_clock_rules':
        $rules = bkb_normalize_clock_rules(read_json_file($CLOCK_RULES, array()));
        $response = bkb_clock_rules_for_json($rules);
        $response['mixed_algorithms_allowed'] = firmware_supports_mixed_algorithms($ETC);
        break;

    case 'save_clock_rules':
        if (!firmware_supports_mixed_algorithms($ETC)) {
            http_response_code(409);
            $response = array('ok' => false, 'code' => 'v2_firmware_required',
                'error' => 'Category/pool clock rules require Custom V2 firmware.');
            break;
        }
        $payload = get_payload();
        if (!is_array($payload)) {
            http_response_code(400);
            $response = array('ok' => false, 'error' => 'invalid payload');
            break;
        }
        $rule_input = isset($payload['rules']) && is_array($payload['rules']) ? $payload['rules'] : $payload;
        unset($rule_input['base_indices'], $rule_input['base_experimental']);
        $rule_err = bkb_clock_rules_error($rule_input);
        if ($rule_err !== null) {
            http_response_code(400);
            $response = array('ok' => false, 'error' => $rule_err);
            break;
        }
        $raw_catalog = read_json_file($SAVED_POOLS, array('categories' => array()));
        $cur_assign = read_json_file($ASSIGNMENTS, array('0' => null, '1' => null, '2' => null));
        if (!empty($payload['apply_now'])) {
            $conflict = pool_algorithm_conflict($cur_assign, $raw_catalog, true, true);
            if ($conflict !== null) {
                http_response_code(409);
                $conflict['ok'] = false;
                $response = $conflict;
                break;
            }
        }
        $existing_rules = bkb_normalize_clock_rules(read_json_file($CLOCK_RULES, array()));
        $norm_rules = bkb_normalize_clock_rules($rule_input);
        unset($norm_rules['base_indices'], $norm_rules['base_experimental']);
        if (isset($existing_rules['base_indices'])) {
            $norm_rules['base_indices'] = $existing_rules['base_indices'];
            $norm_rules['base_experimental'] = !empty($existing_rules['base_experimental']);
        }
        if (!empty($payload['apply_now'])) {
            $preview_catalog = normalize_saved_pools($raw_catalog);
            $preview_opts = read_json_file($MINER_OPTIONS, array());
            $preview_resolved = bkb_resolve_board_clock_rules($cur_assign, $preview_catalog, $norm_rules, $preview_opts);
            $exp_assign = (isset($payload['expected_assignments']) && is_array($payload['expected_assignments']))
                ? $payload['expected_assignments'] : null;
            $exp_indices = (isset($payload['expected_indices']) && is_array($payload['expected_indices']))
                ? $payload['expected_indices'] : null;
            $exp_assign_valid = ($exp_assign !== null && count($exp_assign) === 3);
            if ($exp_assign_valid) {
                foreach ($exp_assign as $ek => $ev) {
                    $ek_str = (string)$ek;
                    if ($ek_str !== '0' && $ek_str !== '1' && $ek_str !== '2') {
                        $exp_assign_valid = false;
                        break;
                    }
                }
            }
            if ($exp_assign_valid) {
                foreach (array('0', '1', '2') as $bid) {
                    if (!array_key_exists($bid, $exp_assign)) {
                        $exp_assign_valid = false;
                        break;
                    }
                    $v = $exp_assign[$bid];
                    if ($v !== null && !(is_string($v) && trim($v) !== '')) {
                        $exp_assign_valid = false;
                        break;
                    }
                }
            }
            $exp_indices_valid = ($exp_indices !== null && count($exp_indices) === 3);
            $exp_indices_int = array();
            if ($exp_indices_valid) {
                for ($i = 0; $i < 3; $i++) {
                    if (!array_key_exists($i, $exp_indices)) {
                        $exp_indices_valid = false;
                        break;
                    }
                    $v = $exp_indices[$i];
                    if (!is_int($v) || $v < 8 || $v > 32) {
                        $exp_indices_valid = false;
                        break;
                    }
                    $exp_indices_int[] = $v;
                }
            }
            if (!$exp_assign_valid || !$exp_indices_valid) {
                http_response_code(409);
                $response = array(
                    'ok' => false,
                    'conflict' => true,
                    'error' => 'Complete preview expectations are required before applying clock rules; reopen Apply Rules to review.',
                );
                break;
            }
            foreach (array('0', '1', '2') as $bid) {
                $cur_pri = assignment_primary_pool(isset($cur_assign[$bid]) ? $cur_assign[$bid] : null);
                $exp_raw = $exp_assign[$bid];
                $exp_pri = (is_string($exp_raw) && trim($exp_raw) !== '') ? $exp_raw : null;
                if ($cur_pri !== $exp_pri) {
                    http_response_code(409);
                    $response = array(
                        'ok' => false,
                        'conflict' => true,
                        'error' => 'Board pool assignments changed since preview; reopen Apply Rules to review.',
                    );
                    break 2;
                }
            }
            if ($exp_indices_int[0] !== (int)$preview_resolved['clock_indices'][0] ||
                $exp_indices_int[1] !== (int)$preview_resolved['clock_indices'][1] ||
                $exp_indices_int[2] !== (int)$preview_resolved['clock_indices'][2]) {
                http_response_code(409);
                $response = array(
                    'ok' => false,
                    'conflict' => true,
                    'error' => 'Clock rules or base clocks changed since preview; reopen Apply Rules to review.',
                );
                break;
            }
        }
        $json_rules = bkb_clock_rules_for_json($norm_rules);
        $rules_snap = bk_snapshot_file($CLOCK_RULES);
        $opts_snap = bk_snapshot_file($MINER_OPTIONS);
        if (empty($rules_snap['ok']) || empty($opts_snap['ok'])) {
            http_response_code(500);
            $response = array('ok' => false, 'error' => 'failed to snapshot existing clock configuration');
            break;
        }
        $rules_pub = false;
        if (!write_json_file($CLOCK_RULES, $json_rules, false, $rules_pub)) {
            $rb = $rules_pub ? bk_rollback_all(array(array($CLOCK_RULES, $rules_snap))) : array('ok' => true, 'failed' => array());
            http_response_code(500);
            $response = bk_rollback_error('failed to write ' . $CLOCK_RULES, $rb);
            break;
        }
        if (!empty($payload['apply_now'])) {
            $catalog = normalize_saved_pools($raw_catalog);
            $rule_res = bk_apply_clock_rules_to_options($CLOCK_RULES, $cur_assign, $catalog, $MINER_OPTIONS, $SCRIPTA_CONF, $ETC);
            if (!$rule_res['ok']) {
                $rb = bk_rollback_all(array(
                    array($MINER_OPTIONS, $opts_snap),
                    array($CLOCK_RULES, $rules_snap),
                ));
                http_response_code(500);
                $response = bk_rollback_error($rule_res['error'], $rb);
                break;
            }
            $json_rules = bkb_clock_rules_for_json(read_json_file($CLOCK_RULES, $norm_rules));
            if (!empty($rule_res['applied']) || !empty($rule_res['changed'])) {
                $response = restart_payload($LAUNCHER, array(
                    'rules' => $json_rules,
                    'options' => $rule_res['options'],
                    'clock_rules_applied' => (object)$rule_res['matched'],
                    'clock_indices' => $rule_res['clock_indices'],
                    'mixed_algorithms_allowed' => true,
                ));
                break;
            }
        }
        $response = array(
            'ok' => true,
            'restarted' => false,
            'rules' => $json_rules,
            'mixed_algorithms_allowed' => true,
        );
        break;

    case 'apply_clock_profile':
        $payload = get_payload();
        $profile_id = (is_array($payload) && isset($payload['id']) && is_string($payload['id'])) ? $payload['id'] : '';
        if ($profile_id === '') {
            http_response_code(400);
            $response = array('ok' => false, 'error' => 'missing profile id');
            break;
        }
        $loaded = normalize_clock_profiles(read_json_file($CLOCK_PROFILES, array('profiles' => array())));
        if (isset($loaded['error'])) {
            http_response_code(422);
            $response = array('ok' => false, 'error' => $loaded['error']);
            break;
        }
        $profile = null;
        foreach ($loaded['profiles'] as $cand) {
            if (isset($cand['id']) && $cand['id'] === $profile_id) {
                $profile = $cand;
                break;
            }
        }
        if ($profile === null) {
            http_response_code(404);
            $response = array('ok' => false, 'error' => 'clock profile not found');
            break;
        }
        $allow_clocks = firmware_supports_clocks($ETC);
        $allow_mixed = firmware_supports_mixed_algorithms($ETC);
        if (!empty($profile['experimental']) && !$allow_clocks) {
            http_response_code(409);
            $response = array('ok' => false, 'code' => 'firmware_required',
                'error' => 'Adjustable clocks require Custom V1 or Custom V2 firmware.');
            break;
        }
        $want_assignments = !empty($profile['include_assignments']) && isset($profile['board_assignments']) && is_array($profile['board_assignments']);
        if (is_array($payload) && array_key_exists('apply_assignments', $payload)) {
            $want_assignments = !empty($payload['apply_assignments']) && isset($profile['board_assignments']) && is_array($profile['board_assignments']);
        }
        $validated_assignments = null;
        $sanitized_failovers = 0;
        $raw_catalog = read_json_file($SAVED_POOLS, array('categories' => array()));
        if ($want_assignments) {
            if (!$allow_mixed) {
                http_response_code(409);
                $response = array('ok' => false, 'code' => 'v2_firmware_required',
                    'error' => 'Board algorithm/pool profiles require Custom V2 firmware.');
                break;
            }
            $check = bk_validate_profile_assignments($profile['board_assignments'], $raw_catalog, $allow_mixed);
            if (!$check['ok']) {
                http_response_code($check['status']);
                $response = $check['body'];
                break;
            }
            $validated_assignments = $check['assignments'];
            $sanitized_failovers = $check['sanitized_failovers'];
        } else {
            // Clock-only profile still queues a restart: validate persisted assignments against raw catalog.
            $cur_assign = read_json_file($ASSIGNMENTS, array('0' => null, '1' => null, '2' => null));
            $conflict = pool_algorithm_conflict($cur_assign, $raw_catalog, true, $allow_mixed);
            if ($conflict !== null) {
                http_response_code(409);
                $conflict['ok'] = false;
                $response = $conflict;
                break;
            }
        }
        $opt_updates = array(
            'baikal-options' => '400:' . (int)$profile['recover'] . ':' . (int)$profile['cutoff'],
            'baikal-clock-mode' => $profile['mode'],
            'blakestream-clock-scope' => $profile['scope'],
            'baikal-board-clocks' => implode(':', $profile['board_clocks']),
        );
        if (!empty($profile['experimental'])) {
            $opt_updates['baikal-experimental-clock-index'] = true;
            $opt_updates['baikal-board-clock-index'] = implode(':', $profile['clock_indices']);
        } else {
            $opt_updates['baikal-experimental-clock-index'] = null;
            $opt_updates['baikal-board-clock-index'] = null;
        }
        if (isset($profile['manual_fan'])) {
            $opt_updates['baikal-fan'] = (string)clamp_int($profile['manual_fan'], 70, 40, 100);
        }
        $fan_updates = array(
            'userAutoFanMin' => (int)$profile['fan_min'],
            'userAutoFanTarget' => (int)$profile['fan_target'],
            'userAutoFanMidTemp' => (int)$profile['fan_mid_temp'],
            'userAutoFanMidFan' => (int)$profile['fan_mid_fan'],
            'userAutoFanFull' => (int)$profile['fan_full'],
        );
        if (isset($profile['fan_mode'])) {
            $fan_updates['userAutoFan'] = ($profile['fan_mode'] === 'auto');
        }
        $assign_snap = bk_snapshot_file($ASSIGNMENTS);
        $opts_snap = bk_snapshot_file($MINER_OPTIONS);
        $fan_snap = bk_snapshot_file($SCRIPTA_CONF);
        $rules_snap = bk_snapshot_file($CLOCK_RULES);
        if (empty($assign_snap['ok']) || empty($opts_snap['ok']) || empty($fan_snap['ok']) || empty($rules_snap['ok'])) {
            http_response_code(500);
            $response = array('ok' => false, 'error' => 'failed to snapshot existing configuration before profile apply');
            break;
        }
        if ($validated_assignments !== null) {
            $assign_pub = false;
            if (!write_json_file($ASSIGNMENTS, $validated_assignments, true, $assign_pub)) {
                $rb = $assign_pub ? bk_rollback_all(array(array($ASSIGNMENTS, $assign_snap))) : array('ok' => true, 'failed' => array());
                http_response_code(500);
                $response = bk_rollback_error('failed to write ' . $ASSIGNMENTS, $rb);
                break;
            }
        }
        $opt_res = bk_apply_miner_options_atomic($MINER_OPTIONS, $opt_updates);
        if (!$opt_res['ok']) {
            $rb_pairs = array();
            if (!empty($opt_res['published'])) $rb_pairs[] = array($MINER_OPTIONS, $opts_snap);
            if ($validated_assignments !== null) $rb_pairs[] = array($ASSIGNMENTS, $assign_snap);
            $rb = !empty($rb_pairs) ? bk_rollback_all($rb_pairs) : array('ok' => true, 'failed' => array());
            http_response_code(500);
            $response = bk_rollback_error($opt_res['error'], $rb);
            break;
        }
        $fan_res = bk_apply_scripta_fan_atomic($SCRIPTA_CONF, $fan_updates);
        if (!$fan_res['ok']) {
            $rb_pairs = array(array($MINER_OPTIONS, $opts_snap));
            if (!empty($fan_res['published'])) $rb_pairs[] = array($SCRIPTA_CONF, $fan_snap);
            if ($validated_assignments !== null) $rb_pairs[] = array($ASSIGNMENTS, $assign_snap);
            $rb = bk_rollback_all($rb_pairs);
            http_response_code(500);
            $response = bk_rollback_error($fan_res['error'], $rb);
            break;
        }
        if (!bk_sync_clock_rules_base($CLOCK_RULES, $profile['clock_indices'], !empty($profile['experimental']))) {
            $rb_pairs = array(
                array($SCRIPTA_CONF, $fan_snap),
                array($MINER_OPTIONS, $opts_snap),
                array($CLOCK_RULES, $rules_snap),
            );
            if ($validated_assignments !== null) $rb_pairs[] = array($ASSIGNMENTS, $assign_snap);
            $rb = bk_rollback_all($rb_pairs);
            http_response_code(500);
            $response = bk_rollback_error('failed to update clock rule base', $rb);
            break;
        }
        $effective_assignments = ($validated_assignments !== null) ? $validated_assignments : $cur_assign;
        $all_boards_idle = true;
        foreach (array('0', '1', '2') as $bid) {
            $slot = isset($effective_assignments[$bid]) ? $effective_assignments[$bid] : null;
            if (assignment_primary_pool($slot) !== null) {
                $all_boards_idle = false;
                break;
            }
        }
        $extra = array(
            'profile' => bk_clock_profile_for_json($profile),
            'options' => $opt_res['options'],
            'settings' => $fan_res['settings'],
            'applied_settings' => $fan_updates,
            'assignments_applied' => ($validated_assignments !== null),
            'all_boards_idle' => $all_boards_idle,
            'sanitized_failovers' => $sanitized_failovers,
        );
        if ($validated_assignments !== null) {
            $extra['assignments'] = (object)$validated_assignments;
        }
        $response = restart_payload($LAUNCHER, $extra);
        break;

    case 'save_clock_and_assignments':
        $payload = get_payload();
        if (!is_array($payload)) {
            http_response_code(400);
            $response = array('ok' => false, 'error' => 'invalid payload');
            break;
        }
        $allow_clocks = firmware_supports_clocks($ETC);
        $allow_mixed = firmware_supports_mixed_algorithms($ETC);
        $experimental = !empty($payload['experimental']);
        if ($experimental && !$allow_clocks) {
            http_response_code(409);
            $response = array('ok' => false, 'code' => 'firmware_required',
                'error' => 'Adjustable clocks require Custom V1 or Custom V2 firmware.');
            break;
        }
        $mode = (isset($payload['mode']) && ($payload['mode'] === 'global' || $payload['mode'] === 'individual'))
            ? $payload['mode'] : 'global';
        $scope = (isset($payload['scope']) && ($payload['scope'] === 'global' || $payload['scope'] === 'individual'))
            ? $payload['scope'] : $mode;
        $indices = isset($payload['clock_indices']) && is_array($payload['clock_indices'])
            ? $payload['clock_indices'] : array(30, 30, 30);
        $probe = array(
            'version' => 2,
            'mapping' => 'bkb-v1-clock-index-1',
            'experimental' => $experimental,
            'mode' => $mode,
            'scope' => $scope,
            'clock_indices' => $indices,
        );
        $err = bkb_clock_profile_error($probe);
        if ($err !== null) {
            http_response_code(400);
            $response = array('ok' => false, 'error' => $err);
            break;
        }
        $recover = clamp_int(isset($payload['recover']) ? $payload['recover'] : 40, 40, 1, 99);
        $cutoff = clamp_int(isset($payload['cutoff']) ? $payload['cutoff'] : 55, 55, 1, 99);
        if ($recover >= $cutoff) {
            http_response_code(400);
            $response = array('ok' => false, 'error' => 'Recover temp must be below cutoff temp.');
            break;
        }
        $validated_assignments = null;
        $sanitized_failovers = 0;
        $raw_catalog = read_json_file($SAVED_POOLS, array('categories' => array()));
        if (isset($payload['assignments']) && is_array($payload['assignments'])) {
            if (!$allow_mixed) {
                http_response_code(409);
                $response = array('ok' => false, 'code' => 'v2_firmware_required',
                    'error' => 'Inline board pool/algorithm changes require Custom V2 firmware.');
                break;
            }
            $check = bk_validate_profile_assignments($payload['assignments'], $raw_catalog, $allow_mixed);
            if (!$check['ok']) {
                http_response_code($check['status']);
                $response = $check['body'];
                break;
            }
            $validated_assignments = $check['assignments'];
            $sanitized_failovers = $check['sanitized_failovers'];
        } else {
            // Combined save without assignments still queues a restart: validate current assignments.
            $cur_assign = read_json_file($ASSIGNMENTS, array('0' => null, '1' => null, '2' => null));
            $conflict = pool_algorithm_conflict($cur_assign, $raw_catalog, true, $allow_mixed);
            if ($conflict !== null) {
                http_response_code(409);
                $conflict['ok'] = false;
                $response = $conflict;
                break;
            }
        }
        $explicit_reset = array_key_exists('explicit_reset', $payload) ? (bool)$payload['explicit_reset'] : null;
        $edited_boards = null;
        if (isset($payload['edited_boards']) && is_array($payload['edited_boards']) && count($payload['edited_boards']) === 3) {
            $edited_boards = array(
                !empty($payload['edited_boards'][0]),
                !empty($payload['edited_boards'][1]),
                !empty($payload['edited_boards'][2]),
            );
        }
        $manual_base_indices = null;
        if (isset($payload['manual_base_indices']) && is_array($payload['manual_base_indices']) && count($payload['manual_base_indices']) === 3) {
            $manual_base_indices = array(null, null, null);
            for ($mb_i = 0; $mb_i < 3; $mb_i++) {
                if ($payload['manual_base_indices'][$mb_i] !== null && bkb_clock_index_valid($payload['manual_base_indices'][$mb_i])) {
                    $manual_base_indices[$mb_i] = (int)$payload['manual_base_indices'][$mb_i];
                }
            }
        }
        $old_options = read_json_file($MINER_OPTIONS, array());
        $old_assignments = read_json_file($ASSIGNMENTS, array('0' => null, '1' => null, '2' => null));
        $cur_catalog = normalize_saved_pools($raw_catalog);
        $effective_assignments = ($validated_assignments !== null)
            ? $validated_assignments
            : $old_assignments;
        $conf_for_rules = read_json_file($SCRIPTA_CONF, array());
        if ($validated_assignments !== null && $allow_mixed && $allow_clocks && is_array($conf_for_rules) && !empty($conf_for_rules['userAdjustableClocks'])) {
            $reconciled = bkb_reconcile_combined_clock_save(
                read_json_file($CLOCK_RULES, array()),
                $old_options,
                array_map('intval', $indices),
                $experimental,
                $mode,
                $scope,
                $effective_assignments,
                $cur_catalog,
                $explicit_reset,
                $edited_boards,
                $manual_base_indices,
                $old_assignments
            );
            $indices = $reconciled['clock_indices'];
            $experimental = $reconciled['experimental'];
            $mode = $reconciled['mode'];
            $scope = $reconciled['scope'];
        }
        $opt_updates = array(
            'baikal-options' => '400:' . $recover . ':' . $cutoff,
            'baikal-clock-mode' => $mode,
            'blakestream-clock-scope' => $scope,
            'baikal-board-clocks' => '400:400:400',
        );
        if ($experimental) {
            $opt_updates['baikal-experimental-clock-index'] = true;
            $opt_updates['baikal-board-clock-index'] = implode(':', array_map('intval', $indices));
        } else {
            $opt_updates['baikal-experimental-clock-index'] = null;
            $opt_updates['baikal-board-clock-index'] = null;
        }
        $assign_snap = bk_snapshot_file($ASSIGNMENTS);
        $opts_snap = bk_snapshot_file($MINER_OPTIONS);
        $rules_snap = bk_snapshot_file($CLOCK_RULES);
        if (empty($assign_snap['ok']) || empty($opts_snap['ok']) || empty($rules_snap['ok'])) {
            http_response_code(500);
            $response = array('ok' => false, 'error' => 'failed to snapshot existing configuration before save');
            break;
        }
        if ($validated_assignments !== null) {
            $assign_pub = false;
            if (!write_json_file($ASSIGNMENTS, $validated_assignments, true, $assign_pub)) {
                $rb = $assign_pub ? bk_rollback_all(array(array($ASSIGNMENTS, $assign_snap))) : array('ok' => true, 'failed' => array());
                http_response_code(500);
                $response = bk_rollback_error('failed to write ' . $ASSIGNMENTS, $rb);
                break;
            }
        }
        $opt_res = bk_apply_miner_options_atomic($MINER_OPTIONS, $opt_updates);
        if (!$opt_res['ok']) {
            $rb_pairs = array();
            if (!empty($opt_res['published'])) $rb_pairs[] = array($MINER_OPTIONS, $opts_snap);
            if ($validated_assignments !== null) $rb_pairs[] = array($ASSIGNMENTS, $assign_snap);
            $rb = !empty($rb_pairs) ? bk_rollback_all($rb_pairs) : array('ok' => true, 'failed' => array());
            http_response_code(500);
            $response = bk_rollback_error($opt_res['error'], $rb);
            break;
        }
        if (!bk_sync_clock_rules_base($CLOCK_RULES, $indices, $experimental, $old_options, $effective_assignments, $cur_catalog, $explicit_reset, $edited_boards, $manual_base_indices)) {
            $rb_pairs = array(
                array($MINER_OPTIONS, $opts_snap),
                array($CLOCK_RULES, $rules_snap),
            );
            if ($validated_assignments !== null) $rb_pairs[] = array($ASSIGNMENTS, $assign_snap);
            $rb = bk_rollback_all($rb_pairs);
            http_response_code(500);
            $response = bk_rollback_error('failed to update clock rule base', $rb);
            break;
        }
        $updated_rules = bkb_clock_rules_for_json(read_json_file($CLOCK_RULES, array()));
        $all_boards_idle = true;
        foreach (array('0', '1', '2') as $bid) {
            $slot = isset($effective_assignments[$bid]) ? $effective_assignments[$bid] : null;
            if (assignment_primary_pool($slot) !== null) {
                $all_boards_idle = false;
                break;
            }
        }
        $extra = array(
            'options' => $opt_res['options'],
            'rules' => $updated_rules,
            'assignments_applied' => ($validated_assignments !== null),
            'all_boards_idle' => $all_boards_idle,
            'sanitized_failovers' => $sanitized_failovers,
        );
        if ($validated_assignments !== null) {
            $extra['assignments'] = (object)$validated_assignments;
        }
        $response = restart_payload($LAUNCHER, $extra);
        break;

    case 'set_manual_fan':
        $payload = get_payload();
        $fan = null;
        if (is_array($payload) && isset($payload['fan'])) $fan = (int)$payload['fan'];
        if ($fan === null) {
            http_response_code(400);
            $response = array('error' => 'missing fan percent');
            break;
        }
        if ($fan < 40) $fan = 40;
        if ($fan > 100) $fan = 100;
        $persisted = bk_persist_manual_fan($MINER_OPTIONS, $fan);
        $response = array(
            'ok' => $persisted,
            'fan' => $fan,
            'applied_boards' => array(),
            'persisted' => $persisted,
            'deferred' => true,
            'errors' => $persisted ? array() : array('failed to write ' . $MINER_OPTIONS),
            'info' => array(array(
                'type' => $persisted ? 'success' : 'danger',
                'text' => $persisted
                    ? ('Fan saved at ' . $fan . '%. It applies on the next miner restart.')
                    : ('Fan save failed: failed to write ' . $MINER_OPTIONS),
            )),
        );
        break;

    case 'load_pools':
        $saved_pools = read_json_file($SAVED_POOLS, array('categories' => array()));
        $saved_pools_error = saved_pools_error($saved_pools);
        if ($saved_pools_error !== null) {
            if (($saved_pools_error === 'category has an invalid algorithm' ||
                 $saved_pools_error === 'pool has an invalid algorithm') &&
                saved_pools_error($saved_pools, true) === null) {
                // Restored pre-upgrade catalog with an unsupported legacy algorithm token:
                // labels/IDs/URLs/colors are valid, so expose it flagged so the operator
                // can edit or delete the affected entry instead of being locked out.
                $response = normalize_saved_pools_for_load($saved_pools);
                $response['mixed_algorithms_allowed'] = firmware_supports_mixed_algorithms($ETC);
                $response['unsupported_algorithms_present'] = true;
                break;
            }
            // Imported backups are checksummed but not trusted. Validate the
            // restored catalog again before exposing labels to the browser.
            http_response_code(422);
            $response = array(
                'error' => 'saved pool catalog rejected: ' . $saved_pools_error,
                'categories' => array(),
            );
            break;
        }
        $response = normalize_saved_pools($saved_pools);
        $response['mixed_algorithms_allowed'] = firmware_supports_mixed_algorithms($ETC);
        break;

    case 'save_pools':
        $payload = get_payload();
        $raw_existing_pools = read_json_file($SAVED_POOLS, array('categories' => array()));
        $explicit_delete_mode = false;
        $removed_pool_ids = array();
        if (is_array($payload) && array_key_exists('unassign_removed', $payload)) {
            http_response_code(400);
            $response = array('error' => 'use delete_category_id or delete_pool_id for atomic deletion');
            break;
        }
        if (is_array($payload) && (array_key_exists('delete_category_id', $payload) || array_key_exists('delete_pool_id', $payload))) {
            $has_cat_del = array_key_exists('delete_category_id', $payload);
            $has_pool_del = array_key_exists('delete_pool_id', $payload);
            if ($has_cat_del && $has_pool_del) {
                http_response_code(400);
                $response = array('error' => 'specify either delete_category_id or delete_pool_id');
                break;
            }
            $del_id_raw = $has_cat_del ? $payload['delete_category_id'] : $payload['delete_pool_id'];
            if (!bkb_nonempty_id($del_id_raw)) {
                http_response_code(400);
                $response = array('error' => 'invalid delete id');
                break;
            }
            $del_id = (string)$del_id_raw;
            // Normalize the locked server catalog using the exact same validated
            // representation that load_pools displays (including auto-split legacy
            // categories) so displayed IDs and slot colors match 1-to-1.
            $existing_err = saved_pools_error($raw_existing_pools);
            $delete_catalog = $raw_existing_pools;
            if ($existing_err === null) {
                $delete_catalog = normalize_saved_pools($raw_existing_pools);
            } elseif (($existing_err === 'category has an invalid algorithm' ||
                       $existing_err === 'pool has an invalid algorithm') &&
                      saved_pools_error($raw_existing_pools, true) === null) {
                $delete_catalog = saved_pools_strip_ui_flags(normalize_saved_pools_for_load($raw_existing_pools));
                $existing_err = null;
            }
            // Invalid catalogs can already contain duplicate targets on disk.
            // Check those raw IDs for ambiguity, but never edit a rejected catalog.
            $matches = saved_pools_delete_match_count($delete_catalog, $has_cat_del, $del_id);
            if ($matches > 1) {
                http_response_code(409);
                $response = array('error' => $has_cat_del ? 'ambiguous category id' : 'ambiguous pool id');
                break;
            }
            if ($existing_err !== null) {
                http_response_code(422);
                $response = array('error' => 'saved pool catalog rejected: ' . $existing_err);
                break;
            }
            if ($matches === 0) {
                http_response_code(404);
                $response = array('error' => $has_cat_del ? 'category not found' : 'pool not found');
                break;
            }
            $existing_cats = $delete_catalog['categories'];
            $next_cats = array();
            if ($has_cat_del) {
                $palette = saved_category_default_palette();
                $pcount = count($palette);
                foreach ($existing_cats as $c_idx => $cat) {
                    if ($cat['id'] === $del_id) {
                        $c_pools = (isset($cat['pools']) && is_array($cat['pools'])) ? $cat['pools'] : array();
                        foreach ($c_pools as $p) {
                            if (is_array($p) && array_key_exists('id', $p) && bkb_nonempty_id($p['id'])) {
                                $removed_pool_ids[(string)$p['id']] = true;
                            }
                        }
                        continue;
                    }
                    // Preserve legacy category slot color before removing an earlier category.
                    if (is_array($cat) && (!isset($cat['color']) || !saved_category_color_valid($cat['color']))) {
                        $cat['color'] = $palette[$c_idx % $pcount];
                    }
                    $next_cats[] = $cat;
                }
            } else {
                foreach ($existing_cats as $cat) {
                    if (is_array($cat) && isset($cat['pools']) && is_array($cat['pools'])) {
                        $kept = array();
                        foreach ($cat['pools'] as $p) {
                            if ($p['id'] === $del_id) {
                                $removed_pool_ids[$del_id] = true;
                                continue;
                            }
                            $kept[] = $p;
                        }
                        $cat['pools'] = $kept;
                    }
                    $next_cats[] = $cat;
                }
            }
            $payload = array('categories' => $next_cats);
            $explicit_delete_mode = true;
        }
        $saved_pools_error = saved_pools_error($payload);
        $legacy_repair_mode = false;
        if ($saved_pools_error !== null) {
            if (($saved_pools_error === 'category has an invalid algorithm' ||
                 $saved_pools_error === 'pool has an invalid algorithm') &&
                saved_pools_error($payload, true) === null &&
                saved_pools_incremental_legacy_allowed($payload, $raw_existing_pools)) {
                $legacy_repair_mode = true;
            } else {
                http_response_code(400);
                $response = array('error' => $saved_pools_error);
                break;
            }
        }
        if ($legacy_repair_mode) {
            $loaded_norm = normalize_saved_pools_for_load($payload);
            $payload = saved_pools_strip_ui_flags($loaded_norm);
        } else {
            $payload = normalize_saved_pools($payload);
        }
        if (count($payload['categories']) > 64) {
            http_response_code(400);
            $response = array('error' => 'too many categories');
            break;
        }
        // Light validation: each category needs id+name, each pool needs id+url
        foreach ($payload['categories'] as $cat) {
            if (!array_key_exists('id', $cat) || !bkb_nonempty_id($cat['id']) ||
                !isset($cat['name']) || !is_string($cat['name']) || trim($cat['name']) === '') {
                http_response_code(400);
                $response = array('error' => 'category missing id or name');
                break 2;
            }
            if (isset($cat['pools'])) {
                foreach ($cat['pools'] as $p) {
                    if (!array_key_exists('id', $p) || !bkb_nonempty_id($p['id']) ||
                        !isset($p['url']) || !is_string($p['url']) || trim($p['url']) === '') {
                        http_response_code(400);
                        $response = array('error' => 'pool in category "' . $cat['name'] . '" missing id or url');
                        break 3;
                    }
                }
            }
        }
        $saved_assignments = read_json_file($ASSIGNMENTS, array());
        $assignments_changed = false;
        if ($explicit_delete_mode) {
            // Apply explicit deletion IDs against the locked server catalog and
            // unassign ONLY boards referencing the explicitly deleted pool ID(s).
            $candidate_assignments = array();
            foreach (array('0', '1', '2') as $bid) {
                $v = isset($saved_assignments[$bid]) ? $saved_assignments[$bid] : null;
                $pri = null;
                $fo = null;
                if (is_array($v)) {
                    $pri = (isset($v['primary']) && is_string($v['primary']) && $v['primary'] !== '') ? $v['primary'] : null;
                    $fo = (isset($v['failover']) && is_string($v['failover']) && $v['failover'] !== '') ? $v['failover'] : null;
                } elseif (is_string($v) && $v !== '') {
                    $pri = $v;
                }
                if ($pri !== null && isset($removed_pool_ids[$pri])) {
                    $pri = null;
                    $fo = null;
                    $assignments_changed = true;
                } elseif ($fo !== null && isset($removed_pool_ids[$fo])) {
                    $fo = null;
                    $assignments_changed = true;
                }
                $candidate_assignments[$bid] = array('primary' => $pri, 'failover' => $fo);
            }
        } else {
            $candidate_assignments = $saved_assignments;
        }
        $assignment_clears = sanitize_same_endpoint_failovers($candidate_assignments, $payload);
        $allow_mixed = firmware_supports_mixed_algorithms($ETC);
        $conflict = pool_algorithm_conflict($candidate_assignments, $payload, true, $allow_mixed);
        if ($conflict !== null) {
            $cand_sets = pool_algorithm_conflict_sets($candidate_assignments, $payload, true, $allow_mixed);
            $exist_sets = pool_algorithm_conflict_sets($saved_assignments, $raw_existing_pools, true, $allow_mixed);
            if (!pool_conflict_sets_are_subset($cand_sets, $exist_sets)) {
                http_response_code(409);
                $response = $conflict;
                break;
            }
        }
        // Enforce shared 256 KiB serialized catalog limit matching build-miner-runtime.py,
        // bkb-firmware.sh, firmware-firstboot.py, and bs_read_regular_file_bounded().
        $encoded_flags = defined('JSON_PRETTY_PRINT') ? JSON_PRETTY_PRINT : 0;
        $encoded_pools_check = json_encode($payload, $encoded_flags);
        if (!is_string($encoded_pools_check) || strlen($encoded_pools_check) > 262144) {
            http_response_code(413);
            $response = array('error' => 'Saved pools catalog exceeds the 256 KiB runtime limit; remove unused pools or shorten descriptions.');
            break;
        }
        $pools_snap = bk_snapshot_file($SAVED_POOLS);
        $assign_snap = bk_snapshot_file($ASSIGNMENTS);
        $opts_snap = $assignments_changed ? bk_snapshot_file($MINER_OPTIONS) : array('ok' => true);
        $rules_snap = $assignments_changed ? bk_snapshot_file($CLOCK_RULES) : array('ok' => true);
        if (empty($pools_snap['ok']) || empty($assign_snap['ok']) || empty($opts_snap['ok']) || empty($rules_snap['ok'])) {
            http_response_code(500);
            $response = array('error' => 'failed to snapshot ' . $SAVED_POOLS);
            break;
        }
        $pools_pub = false;
        if (!write_json_file($SAVED_POOLS, $payload, false, $pools_pub)) {
            $rb = $pools_pub ? bk_rollback_all(array(array($SAVED_POOLS, $pools_snap))) : array('ok' => true, 'failed' => array());
            http_response_code(500);
            $response = bk_rollback_error('failed to write ' . $SAVED_POOLS, $rb);
            break;
        }
        if ($assignments_changed || $assignment_clears > 0) {
            $assign_pub = false;
            if (!write_json_file($ASSIGNMENTS, $candidate_assignments, true, $assign_pub)) {
                $rb_pairs = array(array($SAVED_POOLS, $pools_snap));
                if ($assign_pub) $rb_pairs[] = array($ASSIGNMENTS, $assign_snap);
                $rb = bk_rollback_all($rb_pairs);
                http_response_code(500);
                $response = bk_rollback_error('failed to write ' . $ASSIGNMENTS, $rb);
                break;
            }
        }
        if ($assignments_changed) {
            $extra = array(
                'catalog_only' => false,
                'categories' => $legacy_repair_mode ? $loaded_norm['categories'] : $payload['categories'],
                'assignments' => (object) $candidate_assignments,
                'sanitized_failovers' => $assignment_clears,
                'message' => 'Pools saved',
            );
            if ($legacy_repair_mode) {
                $extra['unsupported_algorithms_present'] = true;
            }
            $rule_res = bk_apply_clock_rules_to_options($CLOCK_RULES, $candidate_assignments, $payload, $MINER_OPTIONS, $SCRIPTA_CONF, $ETC);
            if (!$rule_res['ok']) {
                $rb = bk_rollback_all(array(
                    array($MINER_OPTIONS, $opts_snap),
                    array($CLOCK_RULES, $rules_snap),
                    array($ASSIGNMENTS, $assign_snap),
                    array($SAVED_POOLS, $pools_snap),
                ));
                http_response_code(500);
                $response = bk_rollback_error($rule_res['error'], $rb);
                break;
            }
            if (!empty($rule_res['applied']) || !empty($rule_res['changed'])) {
                $extra['clock_rules_applied'] = (object)$rule_res['matched'];
                $extra['clock_indices'] = $rule_res['clock_indices'];
                $extra['options'] = $rule_res['options'];
            }
            $response = restart_payload($LAUNCHER, $extra);
            break;
        }
        $response = array(
            'ok' => true,
            'catalog_only' => true,
            'categories' => $legacy_repair_mode ? $loaded_norm['categories'] : $payload['categories'],
            'sanitized_failovers' => $assignment_clears,
            'message' => 'Pools saved',
        );
        if ($explicit_delete_mode) {
            $response['assignments'] = (object) $candidate_assignments;
        }
        if ($legacy_repair_mode) {
            $response['unsupported_algorithms_present'] = true;
        }
        break;

    case 'load_assignments':
        // Per-board shape: {primary: pool-id|null, failover: pool-id|null}.
        // Coerce legacy string values to {primary, failover:null}.
        $raw = read_json_file($ASSIGNMENTS, array('0' => null, '1' => null, '2' => null));
        $a = array();
        foreach (array('0','1','2') as $bid) {
            $v = isset($raw[$bid]) ? $raw[$bid] : null;
            if (is_array($v)) {
                $a[$bid] = (object) array(
                    'primary'  => (isset($v['primary'])  && is_string($v['primary'])  && $v['primary']  !== '') ? $v['primary']  : null,
                    'failover' => (isset($v['failover']) && is_string($v['failover']) && $v['failover'] !== '') ? $v['failover'] : null,
                );
            } elseif (is_string($v) && $v !== '') {
                $a[$bid] = (object) array('primary' => $v, 'failover' => null);
            } else {
                $a[$bid] = (object) array('primary' => null, 'failover' => null);
            }
        }
        $response = (object) $a;
        break;

    case 'save_assignments':
        $payload = get_payload();
        if (!is_array($payload)) {
            http_response_code(400);
            $response = array('error' => 'invalid payload: expected {0:{primary,failover},...}');
            break;
        }
        // Normalize: each board gets a {primary, failover} object. Accept the
        // legacy string-shape too (auto-migrate on first save).
        $clean = array();
        foreach (array('0', '1', '2') as $bid) {
            $v = isset($payload[$bid]) ? $payload[$bid] : null;
            if (is_array($v)) {
                $clean[$bid] = array(
                    'primary'  => (isset($v['primary'])  && is_string($v['primary'])  && $v['primary']  !== '') ? $v['primary']  : null,
                    'failover' => (isset($v['failover']) && is_string($v['failover']) && $v['failover'] !== '') ? $v['failover'] : null,
                );
            } elseif (is_string($v) && $v !== '') {
                $clean[$bid] = array('primary' => $v, 'failover' => null);
            } else {
                $clean[$bid] = array('primary' => null, 'failover' => null);
            }
        }
        $catalog = read_json_file($SAVED_POOLS, array('categories' => array()));
        $sanitized_failovers = sanitize_same_endpoint_failovers($clean, $catalog);
        $conflict = pool_algorithm_conflict($clean, $catalog, true, firmware_supports_mixed_algorithms($ETC));
        if ($conflict !== null) {
            http_response_code(409);
            $response = $conflict;
            break;
        }
        $assign_snap = bk_snapshot_file($ASSIGNMENTS);
        $opts_snap = bk_snapshot_file($MINER_OPTIONS);
        $rules_snap = bk_snapshot_file($CLOCK_RULES);
        if (empty($assign_snap['ok']) || empty($opts_snap['ok']) || empty($rules_snap['ok'])) {
            http_response_code(500);
            $response = array('error' => 'failed to snapshot existing configuration before assignment save');
            break;
        }
        $assign_pub = false;
        if (!write_json_file($ASSIGNMENTS, $clean, true, $assign_pub)) {
            $rb = $assign_pub ? bk_rollback_all(array(array($ASSIGNMENTS, $assign_snap))) : array('ok' => true, 'failed' => array());
            http_response_code(500);
            $response = bk_rollback_error('failed to write ' . $ASSIGNMENTS, $rb);
            break;
        }
        $rule_extra = array(
            'assignments' => (object) $clean,
            'sanitized_failovers' => $sanitized_failovers,
        );
        $rule_res = bk_apply_clock_rules_to_options($CLOCK_RULES, $clean, $catalog, $MINER_OPTIONS, $SCRIPTA_CONF, $ETC);
        if (!$rule_res['ok']) {
            $rb = bk_rollback_all(array(
                array($MINER_OPTIONS, $opts_snap),
                array($CLOCK_RULES, $rules_snap),
                array($ASSIGNMENTS, $assign_snap),
            ));
            http_response_code(500);
            $response = bk_rollback_error($rule_res['error'], $rb);
            break;
        }
        if (!empty($rule_res['applied']) || !empty($rule_res['changed'])) {
            $rule_extra['clock_rules_applied'] = (object)$rule_res['matched'];
            $rule_extra['clock_indices'] = $rule_res['clock_indices'];
            $rule_extra['options'] = $rule_res['options'];
        }
        // ALWAYS trigger a full restart on assignment change. The runtime
        // config (which pools sgminer mines) is built from board-assignments.json,
        // so any change requires regenerating the root-owned runtime config
        // and restarting sgminer to pick it up.
        $response = restart_payload($LAUNCHER, $rule_extra);
        break;

    case 'load_runtime':
        $response = read_json_file($RUNTIME, array('error' => 'no runtime config (idle?)'));
        break;

    case 'restart':
        $cur_assign = read_json_file($ASSIGNMENTS, array());
        $raw_catalog = read_json_file($SAVED_POOLS, array());
        $conflict = pool_algorithm_conflict($cur_assign, $raw_catalog, false, firmware_supports_mixed_algorithms($ETC));
        if ($conflict !== null) {
            http_response_code(409);
            $response = $conflict;
            break;
        }
        $cur_catalog = normalize_saved_pools($raw_catalog);
        // Reconcile pending clock rule overlays / base restorations whenever a saved base exists
        // (covers deleting all rules OR deleting one applied rule while another rule survives).
        $pending_rules = bkb_normalize_clock_rules(read_json_file($CLOCK_RULES, array()));
        $restart_extra = array();
        if (isset($pending_rules['base_indices'])) {
            $opts_snap = bk_snapshot_file($MINER_OPTIONS);
            $rules_snap = bk_snapshot_file($CLOCK_RULES);
            if (empty($opts_snap['ok']) || empty($rules_snap['ok'])) {
                http_response_code(500);
                $response = array('ok' => false, 'error' => 'failed to snapshot clock configuration before restart');
                break;
            }
            $rule_res = bk_apply_clock_rules_to_options($CLOCK_RULES, $cur_assign, $cur_catalog, $MINER_OPTIONS, $SCRIPTA_CONF, $ETC);
            if (!$rule_res['ok']) {
                $rb = bk_rollback_all(array(
                    array($MINER_OPTIONS, $opts_snap),
                    array($CLOCK_RULES, $rules_snap),
                ));
                http_response_code(500);
                $response = bk_rollback_error($rule_res['error'], $rb);
                break;
            }
            if (!empty($rule_res['changed'])) {
                $restart_extra['clock_indices'] = $rule_res['clock_indices'];
                $restart_extra['options'] = $rule_res['options'];
            }
        }
        $response = restart_payload($LAUNCHER, $restart_extra);
        break;

    case 'status':
        $pools = read_json_file($SAVED_POOLS, array('categories' => array()));
        $assignments = read_json_file($ASSIGNMENTS, array());
        $runtime_exists = file_exists($RUNTIME);
        $cat_count = count($pools['categories']);
        $pool_count = 0;
        foreach ($pools['categories'] as $c) {
            if (isset($c['pools'])) $pool_count += count($c['pools']);
        }
        $assigned = 0;
        foreach ($assignments as $v) {
            if (assignment_primary_pool($v)) $assigned++;
        }
        $response = array(
            'categories' => $cat_count,
            'pools' => $pool_count,
            'boards_assigned' => $assigned,
            'boards_idle' => max(0, 3 - $assigned),
            'runtime_loaded' => $runtime_exists,
            'mixed_algorithms_allowed' => firmware_supports_mixed_algorithms($ETC),
        );
        break;

    case 'load_temp_state':
        $ts = read_json_file($TEMP_STATE, array());
        $tc = read_json_file($TEMP_CONFIG, array('enabled' => true, 'disable_at' => 80, 'recover_at' => 70));
        $response = array('state' => (object) $ts, 'config' => $tc);
        break;

    case 'load_failover_config':
        $fc = read_json_file($FAILOVER_CONFIG, array('enabled' => true, 'primary_quota_multiplier' => 10));
        $response = $fc;
        break;

    case 'save_failover_config':
        $payload = get_payload();
        if (!is_array($payload)) {
            http_response_code(400);
            $response = array('error' => 'invalid payload');
            break;
        }
        $clean = array(
            'enabled' => !empty($payload['enabled']),
            'primary_quota_multiplier' => max(1, (int) (isset($payload['primary_quota_multiplier']) ? $payload['primary_quota_multiplier'] : 10)),
        );
        if (!write_json_file($FAILOVER_CONFIG, $clean)) {
            http_response_code(500);
            $response = array('error' => 'failed to write ' . $FAILOVER_CONFIG);
            break;
        }
        $response = restart_payload($LAUNCHER, array('config' => $clean));
        break;

    case 'load_pool_history':
        session_write_close();
        $hours = isset($_GET['hours']) ? max(1, (int)$_GET['hours']) : 24;
        $cutoff = time() - ($hours * 3600);
        require_once __DIR__ . '/inc/pool-history.php';
        $response = bs_pool_history_view(read_json_file($POOL_HISTORY, array()), $hours, $cutoff);
        break;

    case 'clear_pool_history':
        $lock = bs_acquire_history_lock($RUNTIME_DIR . '/combined-history.lock');
        if ($lock === false) {
            http_response_code(503);
            $response = array('error' => 'Pool recorder is busy. Try again shortly.');
            break;
        }
        $cfg_error = false;
        $pool_path = '';
        try {
            $live_cfg = _bs_reload_persist_cfg($SCRIPTA_CONF);
            $pool_dir = _bs_persist_dir_strict($live_cfg, 'userPersistPoolHistory');
            if ($pool_dir === null) {
                $cfg_error = true;
                $cleared = false;
            } else {
                $pool_path = $pool_dir . '/pool-history.json';
                $empty = array('version' => 2, 'pools' => (object) array(), 'updated' => time());
                $cleared = write_json_file($pool_path, $empty);
            }
        } finally {
            @flock($lock, LOCK_UN);
            fclose($lock);
        }
        if ($cfg_error) {
            http_response_code(500);
            $response = array('error' => 'Could not safely read settings; pool history not cleared.');
            break;
        }
        if (!$cleared) {
            http_response_code(500);
            $response = array('error' => 'failed to write ' . $pool_path);
            break;
        }
        $response = array('ok' => true);
        break;

    case 'load_hashrate_history':
        session_write_close();
        // Per-board samples in the requested window. ?hours=N (default 1).
        $hours = isset($_GET['hours']) ? max(1, (int)$_GET['hours']) : 1;
        $cutoff = time() - ($hours * 3600);
        require_once __DIR__ . '/inc/hashrate-history.php';
        $saved = read_json_file($SAVED_POOLS, array('categories' => array()));
        // Map cleaned-url -> saved pool name for friendly labels.
        $pool_name_by_url = array();
        if (isset($saved['categories']) && is_array($saved['categories'])) {
            foreach ($saved['categories'] as $cat) {
                if (!isset($cat['pools']) || !is_array($cat['pools'])) continue;
                foreach ($cat['pools'] as $p) {
                    if (isset($p['url']) && isset($p['name'])) {
                        $pool_name_by_url[$p['url']] = $p['name'];
                    }
                }
            }
        }
        // php.ini output_buffering=On must not retain the complete response.
        // Leave bounded buffers and custom output handlers unchanged.
        while ($buffer = ob_get_status()) {
            if ($buffer['name'] !== 'default output handler' ||
                    ($buffer['chunk_size'] > 0 && $buffer['chunk_size'] <= 8192)) break;
            if (!@ob_end_flush()) break;
        }
        ob_start(null, 8192);
        bs_hashrate_history_emit($HASHRATE_HISTORY, $hours, $cutoff, $pool_name_by_url);
        exit;

    case 'load_failover_history':
        // Failover events filtered to ?hours=N (default 24). Returns closed
        // events sorted by start_ts desc plus the current in-progress `open`
        // map so the dashboard can show "still failing over" rows at the top.
        $hours = isset($_GET['hours']) ? max(1, (int)$_GET['hours']) : 24;
        $cutoff = time() - ($hours * 3600);
        $state = read_json_file($FAILOVER_EVENTS, array(
            'version' => 1, 'updated' => 0, 'open' => array(), 'events' => array()
        ));
        $events = isset($state['events']) && is_array($state['events']) ? $state['events'] : array();
        $window = array();
        foreach ($events as $e) {
            $ts = isset($e['end_ts']) ? (int)$e['end_ts'] : 0;
            if ($ts >= $cutoff) $window[] = $e;
        }
        usort($window, function($a, $b) {
            return ((int)$b['start_ts']) - ((int)$a['start_ts']);
        });
        $response = array(
            'events' => $window,
            'open' => isset($state['open']) && is_array($state['open']) ? array_values($state['open']) : array(),
            'window_hours' => $hours,
            'updated' => isset($state['updated']) ? (int)$state['updated'] : 0,
        );
        break;

    case 'clear_failover_history':
        // Wipes failover-events.json under the shared history lock, resolving the
        // live storage destination after locking so a concurrent migration cannot race.
        $lock = bs_acquire_history_lock($RUNTIME_DIR . '/combined-history.lock');
        if ($lock === false) {
            http_response_code(503);
            $response = array('error' => 'Failover recorder is busy. Try again shortly.');
            break;
        }
        $cfg_error = false;
        $failover_path = '';
        try {
            $live_cfg = _bs_reload_persist_cfg($SCRIPTA_CONF);
            $failover_dir = _bs_persist_dir_strict($live_cfg, 'userPersistFailoverHistory');
            if ($failover_dir === null) {
                $cfg_error = true;
                $cleared = false;
            } else {
                $failover_path = $failover_dir . '/failover-events.json';
                $empty = array(
                    'version' => 1,
                    'updated' => time(),
                    'max_age_seconds' => 7 * 86400,
                    'open' => (object) array(),
                    'events' => array(),
                );
                $cleared = write_json_file($failover_path, $empty);
            }
        } finally {
            @flock($lock, LOCK_UN);
            fclose($lock);
        }
        if ($cfg_error) {
            http_response_code(500);
            $response = array('error' => 'Could not safely read settings; failover history not cleared.');
            break;
        }
        if (!$cleared) {
            http_response_code(500);
            $response = array('error' => 'failed to write ' . $failover_path);
            break;
        }
        $response = array('ok' => true);
        break;

    case 'load_clock_history':
        session_write_close();
        $hours = isset($_GET['hours']) ? max(1, (int)$_GET['hours']) : 24;
        $cutoff = time() - ($hours * 3600);
        require_once __DIR__ . '/inc/clock-history-stream.php';
        bs_clock_history_emit($CLOCK_HISTORY_READ, $hours, $cutoff,
            $CLOCK_HISTORY_PERSIST_SD ? 'SD' : 'RAM');
        exit;

    case 'clear_clock_history':
        require_once __DIR__ . '/inc/clock-history-stream.php';
        $write_paths = $CLOCK_HISTORY_PERSIST_SD
            ? array($CLOCK_HISTORY_SD_BUFFER, $CLOCK_HISTORY_SD)
            : array($CLOCK_HISTORY_RAM);
        $resolve_clock_write = function () use ($SCRIPTA_CONF, $CLOCK_HISTORY_RAM, $CLOCK_HISTORY_SD, $CLOCK_HISTORY_SD_BUFFER) {
            $live_cfg = _bs_reload_persist_cfg($SCRIPTA_CONF);
            $sd_on = _bs_persist_bool_strict($live_cfg, 'userPersistClockHistory');
            if ($sd_on === null) return false;
            return $sd_on ? array($CLOCK_HISTORY_SD_BUFFER, $CLOCK_HISTORY_SD) : array($CLOCK_HISTORY_RAM);
        };
        if (!bs_clock_history_clear_all($write_paths, time(), $resolve_clock_write)) {
            http_response_code(500);
            $response = array('error' => 'failed to write clock history');
            break;
        }
        $response = array('ok' => true);
        break;

    case 'clear_clock_run':
        $payload = get_payload();
        if (!is_array($payload)) {
            http_response_code(400);
            $response = array('error' => 'invalid payload');
            break;
        }
        $start = isset($payload['start_ts']) ? (int)$payload['start_ts'] : 0;
        $end = isset($payload['end_ts']) ? (int)$payload['end_ts'] : 0;
        $profile_key = isset($payload['profile_key']) ? (string)$payload['profile_key'] : '';
        $run_key = isset($payload['run_key']) ? (string)$payload['run_key'] : '';
        if ($start <= 0 || $end < $start) {
            http_response_code(400);
            $response = array('error' => 'invalid run time range');
            break;
        }

        require_once __DIR__ . '/inc/clock-history-stream.php';
        $write_paths = $CLOCK_HISTORY_PERSIST_SD
            ? array($CLOCK_HISTORY_SD_BUFFER, $CLOCK_HISTORY_SD)
            : array($CLOCK_HISTORY_RAM);
        $resolve_clock_pair = function () use ($SCRIPTA_CONF, $CLOCK_HISTORY_RAM, $CLOCK_HISTORY_SD, $CLOCK_HISTORY_SD_BUFFER) {
            $live_cfg = _bs_reload_persist_cfg($SCRIPTA_CONF);
            $sd_on = _bs_persist_bool_strict($live_cfg, 'userPersistClockHistory');
            if ($sd_on === null) return false;
            $wpaths = $sd_on ? array($CLOCK_HISTORY_SD_BUFFER, $CLOCK_HISTORY_SD) : array($CLOCK_HISTORY_RAM);
            $rpath = $sd_on ? _bs_select_clock_sd_read($CLOCK_HISTORY_SD_BUFFER, $CLOCK_HISTORY_SD) : $CLOCK_HISTORY_RAM;
            return array($rpath, $wpaths);
        };
        $response = bs_clock_history_clear($CLOCK_HISTORY_READ, $write_paths, $start, $end,
            $profile_key, $run_key, time(), $resolve_clock_pair);
        if ($response === false) {
            http_response_code(500);
            $response = array('error' => 'failed to write clock history');
        }
        break;

    case 'sysstats':
        // Read /proc/meminfo and /proc/loadavg for the dashboard footer.
        require_once __DIR__ . '/inc/system-memory.php';
        $memory = system_memory_stats(@file_get_contents('/proc/meminfo'));
        $mem_total = $memory['total_kb'];
        $mem_used = $memory['used_kb'];
        $mem_available = $mem_total - $mem_used;
        $mem_pct = $memory['used_pct'];

        $load1 = 0; $load5 = 0; $load15 = 0;
        $loadavg = @file_get_contents('/proc/loadavg');
        if ($loadavg !== false) {
            $parts = preg_split('/\s+/', trim($loadavg));
            if (count($parts) >= 3) {
                $load1 = (float)$parts[0];
                $load5 = (float)$parts[1];
                $load15 = (float)$parts[2];
            }
        }

        // CPU core count (read once and cache via static would be nice but
        // PHP request lifecycle is short so just read it)
        $cores = 0;
        $cpuinfo = @file_get_contents('/proc/cpuinfo');
        if ($cpuinfo !== false) {
            $cores = preg_match_all('/^processor\s*:/m', $cpuinfo);
        }
        if ($cores < 1) $cores = 1;

        // Convert load average to CPU%: load/cores*100, capped at 100%.
        // Load > cores means queue is building up - we still cap at 100% for
        // display, but the raw load is exposed for tooltip.
        $cpu_pct_1 = min(100, max(0, round(($load1 / $cores) * 100)));
        $cpu_pct_5 = min(100, max(0, round(($load5 / $cores) * 100)));
        $cpu_pct_15 = min(100, max(0, round(($load15 / $cores) * 100)));

        // Process count
        $proc_count = 0;
        $procs = @scandir('/proc');
        if ($procs !== false) {
            foreach ($procs as $p) {
                if (ctype_digit($p)) $proc_count++;
            }
        }

        $response = array(
            'mem_total_kb' => $mem_total,
            'mem_used_kb' => $mem_used,
            'mem_available_kb' => $mem_available,
            'mem_pct' => $mem_pct,
            'mem_total_mb' => round($mem_total / 1024),
            'mem_used_mb' => round($mem_used / 1024),
            'load_1' => $load1,
            'load_5' => $load5,
            'load_15' => $load15,
            'cores' => $cores,
            'cpu_pct' => $cpu_pct_1,
            'cpu_pct_5' => $cpu_pct_5,
            'cpu_pct_15' => $cpu_pct_15,
            'procs' => $proc_count,
            'connection' => bs_connection_status(),
        );
        break;

    default:
        http_response_code(400);
        $response = array('error' => 'unknown action: ' . $action,
                          'verbs' => array('load_pools', 'save_pools', 'load_assignments',
                                           'save_assignments', 'load_runtime', 'restart', 'status',
                                           'load_clock_profiles', 'save_clock_profiles',
                                           'set_manual_fan',
                                           'load_pool_history', 'clear_pool_history',
                                           'load_hashrate_history',
                                           'load_failover_history', 'clear_failover_history'));
}

echo json_encode($response);
