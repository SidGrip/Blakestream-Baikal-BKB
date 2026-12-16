<?php
function bkb_firmware_catalog() {
    return array(
        'stock' => array(
            'id' => 'stock',
            'label' => 'Stock (Factory)',
            'identity' => 'STOCK',
            'display_identity' => 'STOCK',
            'chip_md5' => 'd5f844be2952fd713717a71a67e2be61',
            'file' => 'stock.bin',
            'job_op' => 'revert',
            'runtime_action' => 'stock',
            'supports_clocks' => false,
            'supports_mixed_algo' => false,
            'is_dev' => false,
            'is_current_release' => false,
        ),
        'v1-dev' => array(
            'id' => 'v1-dev',
            'label' => 'Custom V1 (development)',
            'identity' => 'CUSTOM V1',
            'display_identity' => 'CUSTOM V1 (development)',
            'chip_md5' => '0e8467eddabf589ad94549a8d572c759',
            'file' => null,
            'job_op' => null,
            'runtime_action' => null,
            'supports_clocks' => true,
            'supports_mixed_algo' => false,
            'is_dev' => true,
            'is_current_release' => false,
        ),
        'v1' => array(
            'id' => 'v1',
            'label' => 'Custom V1 (Adjustable Clocks)',
            'identity' => 'CUSTOM V1',
            'display_identity' => 'CUSTOM V1',
            'chip_md5' => '18babe0c4c67d9146e230f9dc423f2f2',
            'file' => 'custom.bin',
            'job_op' => 'flash-custom',
            'runtime_action' => 'custom-v1',
            'supports_clocks' => true,
            'supports_mixed_algo' => false,
            'is_dev' => false,
            'is_current_release' => true,
        ),
        'v2' => array(
            'id' => 'v2',
            'label' => 'Custom V2 (Adjustable Clocks + Per Board Algo)',
            'identity' => 'CUSTOM V2',
            'display_identity' => 'CUSTOM V2',
            'chip_md5' => 'f3970aba479665c8677b75135eb2698b',
            'file' => 'custom-v2.bin',
            'job_op' => 'flash-custom-v2',
            'runtime_action' => 'custom-v2',
            'supports_clocks' => true,
            'supports_mixed_algo' => true,
            'is_dev' => false,
            'is_current_release' => true,
        ),
        'v2-dev' => array(
            'id' => 'v2-dev',
            'label' => 'Custom V2 (development)',
            'identity' => 'CUSTOM V2',
            'display_identity' => 'CUSTOM V2 (development)',
            'chip_md5' => 'baaa6c44cafaa87ebbf0ebc34804fb2b',
            'file' => null,
            'job_op' => null,
            'runtime_action' => null,
            'supports_clocks' => true,
            'supports_mixed_algo' => true,
            'is_dev' => true,
            'is_current_release' => false,
        ),
    );
}

function bkb_firmware_clock_images() {
    $out = array();
    foreach (bkb_firmware_catalog() as $entry) {
        if (!empty($entry['supports_clocks'])) {
            $out[$entry['chip_md5']] = $entry['identity'];
        }
    }
    return $out;
}

function bkb_firmware_mixed_algo_images() {
    $out = array();
    foreach (bkb_firmware_catalog() as $entry) {
        if (!empty($entry['supports_mixed_algo'])) {
            $out[$entry['chip_md5']] = $entry['identity'];
        }
    }
    return $out;
}

function bkb_firmware_match_entry($record) {
    if (!is_array($record) || !isset($record['identity'], $record['chip_md5']) ||
        !is_string($record['identity']) || !is_string($record['chip_md5'])) return null;
    $hash = strtolower($record['chip_md5']);
    foreach (bkb_firmware_catalog() as $entry) {
        if ($entry['chip_md5'] === $hash && $entry['identity'] === $record['identity']) {
            return $entry;
        }
    }
    return null;
}

function bkb_firmware_custom_variant($id) {
    if (!is_string($id)) return null;
    $catalog = bkb_firmware_catalog();
    if (!isset($catalog[$id]) || empty($catalog[$id]['supports_clocks']) || empty($catalog[$id]['job_op'])) {
        return null;
    }
    return $catalog[$id];
}

function bkb_firmware_variant_for_job_op($op) {
    if (!is_string($op) || $op === '') return null;
    foreach (bkb_firmware_catalog() as $entry) {
        if ($entry['job_op'] === $op) return $entry;
    }
    return null;
}

function bkb_firmware_variant_id($record) {
    $entry = bkb_firmware_match_entry($record);
    return $entry !== null ? $entry['id'] : 'unknown';
}

// A release label alone never enables clock or multi-algo controls: require the paired hash.
function bkb_firmware_supports_clocks($record) {
    $entry = bkb_firmware_match_entry($record);
    return $entry !== null && !empty($entry['supports_clocks']);
}

function bkb_firmware_supports_mixed_algo($record) {
    $entry = bkb_firmware_match_entry($record);
    return $entry !== null && !empty($entry['supports_mixed_algo']);
}

function bkb_firmware_is_dev($record) {
    $entry = bkb_firmware_match_entry($record);
    return $entry !== null && !empty($entry['is_dev']);
}

function bkb_firmware_is_current($record) {
    $entry = bkb_firmware_match_entry($record);
    return $entry !== null && !empty($entry['is_current_release']);
}

function bkb_firmware_display_record($record) {
    // Development images share the canonical release identity on disk; never show them as release.
    $entry = bkb_firmware_match_entry($record);
    if ($entry !== null && !empty($entry['is_dev'])) {
        $record['identity'] = $entry['display_identity'];
    }
    return $record;
}

function bkb_nonempty_id($value) {
    if (is_int($value)) return true;
    return is_string($value) && trim($value) !== '';
}

if (!function_exists('bs_acquire_pool_settings_lock')) {
    function bs_acquire_pool_settings_lock($path = '/run/blakestream/pool-settings.lock') {
        $st = @lstat($path);
        if (is_array($st)) {
            if (($st['mode'] & 0170000) !== 0100000 || $st['nlink'] !== 1) {
                return false;
            }
        } elseif (is_link($path) || file_exists($path)) {
            return false;
        }
        $old_umask = umask(0117);
        $fp = @fopen($path, 'c+b');
        umask($old_umask);
        if ($fp === false) return false;
        $fst = @fstat($fp);
        if (!is_array($fst) || ($fst['mode'] & 0170000) !== 0100000 || $fst['nlink'] !== 1) {
            @fclose($fp);
            return false;
        }
        $st2 = @lstat($path);
        if (!is_array($st2) || ($st2['mode'] & 0170000) !== 0100000 ||
            $st2['dev'] !== $fst['dev'] || $st2['ino'] !== $fst['ino']) {
            @fclose($fp);
            return false;
        }
        if (($fst['mode'] & 0777) !== 0660) {
            @chmod($path, 0660);
        }
        if (!flock($fp, LOCK_EX | LOCK_NB)) {
            fclose($fp);
            return false;
        }
        return $fp;
    }
}

if (!function_exists('bs_firmware_job_active')) {
    function bs_firmware_job_active($fw_run_dir = null) {
        if (!is_string($fw_run_dir) || $fw_run_dir === '') {
            $fw_run_dir = (isset($GLOBALS['BKB_FIRMWARE_RUN_DIR']) && is_string($GLOBALS['BKB_FIRMWARE_RUN_DIR']) && $GLOBALS['BKB_FIRMWARE_RUN_DIR'] !== '')
                ? $GLOBALS['BKB_FIRMWARE_RUN_DIR'] : '/run/blakestream-firmware';
        }
        $pid_path = $fw_run_dir . '/bkb-firmware.pid';
        $pid_st = @lstat($pid_path);
        if (is_array($pid_st) && ($pid_st['mode'] & 0170000) === 0100000 && $pid_st['nlink'] === 1 && $pid_st['size'] <= 64) {
            $raw = function_exists('bs_read_regular_file_bounded')
                ? bs_read_regular_file_bounded($pid_path, 64) : @file_get_contents($pid_path);
            $pid = is_string($raw) ? (int) trim($raw) : 0;
            if ($pid > 1 && is_dir('/proc/' . $pid)) return true;
        }
        // Also guard against active first-boot / hardware-swap reconciliation
        // AND pending ExecStopPost recovery while bkb-firstboot-active is fresh
        // (even after the original PID has exited and before recovery updates it).
        $fb_active = $fw_run_dir . '/bkb-firstboot-active';
        $fb_st = @lstat($fb_active);
        if (is_array($fb_st) && ($fb_st['mode'] & 0170000) === 0100000 && $fb_st['nlink'] === 1 && $fb_st['size'] <= 4096) {
            $fb_raw = function_exists('bs_read_regular_file_bounded')
                ? bs_read_regular_file_bounded($fb_active, 4096) : @file_get_contents($fb_active);
            $fb_data = is_string($fb_raw) ? @json_decode($fb_raw, true) : null;
            if (is_array($fb_data) && isset($fb_data['pid']) && is_int($fb_data['pid']) && $fb_data['pid'] > 1 && is_dir('/proc/' . $fb_data['pid'])) {
                return true;
            }
            if ((time() - (int) $fb_st['mtime']) <= 1200) {
                return true;
            }
        }
        $em_path = $fw_run_dir . '/bkb-firmware-emergency-hold';
        if (@lstat($em_path) !== false) return false;
        $phase_path = $fw_run_dir . '/bkb-firmware-phase';
        $ph_st = @lstat($phase_path);
        if (is_array($ph_st) && ($ph_st['mode'] & 0170000) === 0100000 && $ph_st['nlink'] === 1 && $ph_st['size'] <= 256) {
            $ph_raw = function_exists('bs_read_regular_file_bounded')
                ? bs_read_regular_file_bounded($phase_path, 256) : @file_get_contents($phase_path);
            if (is_string($ph_raw) && trim($ph_raw) === 'hold-failed') return false;
        }
        $lock_path = $fw_run_dir . '/bkb-firmware.lock';
        $lk_st = @lstat($lock_path);
        if (is_array($lk_st) && ($lk_st['mode'] & 0170000) === 0100000 && $lk_st['nlink'] === 1) {
            if ((time() - (int) $lk_st['mtime']) <= 1200) return true;
        }
        return false;
    }
}

function bkb_mixed_algorithm_assignments_active($etc_dir) {
    if ((!function_exists('bs_read_regular_file_bounded') || !function_exists('bs_path_definitely_absent')) &&
        is_readable(__DIR__ . '/experimental-clock.php')) {
        require_once __DIR__ . '/experimental-clock.php';
    }
    $assign_path = $etc_dir . '/board-assignments.json';
    $pools_path = $etc_dir . '/saved-pools.json';
    $assign_st = @lstat($assign_path);
    if ($assign_st === false) {
        if (function_exists('bs_path_definitely_absent') && bs_path_definitely_absent($assign_path)) {
            return false;
        }
        return true;
    }
    $assign_raw = function_exists('bs_read_regular_file_bounded')
        ? bs_read_regular_file_bounded($assign_path) : false;
    if (!is_string($assign_raw)) {
        return true;
    }
    // Require top-level JSON object AND nested object/string/null board slots
    // (rejecting JSON lists like {"0": ["x"]} to match Python dict validation).
    $assign_obj = @json_decode($assign_raw, false);
    if (!is_object($assign_obj)) {
        return true;
    }
    $assigned_primaries = array();
    foreach (array('0', '1', '2') as $bid) {
        if (!property_exists($assign_obj, $bid)) continue;
        $slot = $assign_obj->$bid;
        if ($slot === null) continue;
        if (is_object($slot)) {
            if (!property_exists($slot, 'primary') || $slot->primary === null) continue;
            if (!is_string($slot->primary)) return true;
            if ($slot->primary !== '') $assigned_primaries[] = $slot->primary;
        } elseif (is_string($slot)) {
            if ($slot !== '') $assigned_primaries[] = $slot;
        } else {
            return true;
        }
    }
    if (empty($assigned_primaries)) {
        return false;
    }
    $pools_st = @lstat($pools_path);
    if ($pools_st === false) {
        // Active board assignments with a missing or unreadable pool catalog cannot
        // be verified as single-algorithm; fail closed so downgrade requires consent.
        return true;
    }
    $pools_raw = function_exists('bs_read_regular_file_bounded')
        ? bs_read_regular_file_bounded($pools_path) : false;
    if (!is_string($pools_raw)) {
        return true;
    }
    // Require top-level JSON object AND JSON arrays (lists, not objects) for
    // categories and each category's pools (matching Python isinstance(..., list)).
    $saved_obj = @json_decode($pools_raw, false);
    if (!is_object($saved_obj) || !property_exists($saved_obj, 'categories') || !is_array($saved_obj->categories)) {
        return true;
    }
    $canonical = array(
        'blake256r8' => 'blake256r8',
        'blakecoin' => 'blake256r8',
        'blake256' => 'blake256r8',
        'decred' => 'decred',
        'blake256r14' => 'decred',
        'sia' => 'sia',
        'lbry' => 'lbry',
        'pascal' => 'pascal',
    );
    $pool_algos = array();
    foreach ($saved_obj->categories as $cat) {
        if (!is_object($cat)) continue;
        $raw_cat = property_exists($cat, 'algo') ? $cat->algo : null;
        $cat_algo = is_string($raw_cat) ? strtolower(trim($raw_cat)) : '';
        $cat_has_algo = ($raw_cat !== null && (!is_string($raw_cat) || $cat_algo !== ''));
        $pools = (property_exists($cat, 'pools') && is_array($cat->pools)) ? $cat->pools : array();
        foreach ($pools as $pool) {
            if (!is_object($pool) || !property_exists($pool, 'id') || !bkb_nonempty_id($pool->id)) continue;
            $pool_id = (string)$pool->id;
            $raw_pool = property_exists($pool, 'algo') ? $pool->algo : null;
            $pool_invalid = false;
            $resolved = 'blake256r8';
            if ($raw_pool !== null) {
                if (!is_string($raw_pool)) {
                    $pool_invalid = true;
                } else {
                    $p_norm = strtolower(trim($raw_pool));
                    if ($p_norm !== '') {
                        if (isset($canonical[$p_norm])) $resolved = $canonical[$p_norm];
                        else $pool_invalid = true;
                    }
                }
            }
            if ($pool_invalid) {
                $pool_algos[$pool_id] = null;
            } elseif ($cat_has_algo) {
                $pool_algos[$pool_id] = (is_string($raw_cat) && isset($canonical[$cat_algo])) ? $canonical[$cat_algo] : null;
            } else {
                $pool_algos[$pool_id] = $resolved;
            }
        }
    }
    $algos = array();
    $has_invalid = false;
    foreach ($assigned_primaries as $primary) {
        if (!array_key_exists($primary, $pool_algos) || $pool_algos[$primary] === null) {
            $has_invalid = true;
        } else {
            $algos[$pool_algos[$primary]] = true;
        }
    }
    return count($algos) > 1 || $has_invalid;
}
