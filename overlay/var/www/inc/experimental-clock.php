<?php
function bkb_clock_profile_pool_id_valid($value) {
    return is_string($value) && preg_match('/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/D', $value) === 1;
}

function bkb_canonical_pool_algo($value) {
    if (!is_string($value)) return null;
    $algo = strtolower(trim($value));
    if ($algo === '') return 'blake256r8';
    $map = array(
        'blake256r8' => 'blake256r8',
        'blakecoin' => 'blake256r8',
        'blake256' => 'blake256r8',
        'decred' => 'decred',
        'blake256r14' => 'decred',
        'sia' => 'sia',
        'lbry' => 'lbry',
        'pascal' => 'pascal',
    );
    return isset($map[$algo]) ? $map[$algo] : null;
}

function bkb_clock_profile_algo_valid($value) {
    return is_string($value) && trim($value) !== '' && bkb_canonical_pool_algo($value) !== null;
}

function bkb_clock_profile_error($profile) {
    if (!is_array($profile)) return 'Invalid clock profile';
    if (array_key_exists('name', $profile) &&
        (!is_string($profile['name']) || strlen($profile['name']) > 48 ||
         preg_match('/[<>{}\x00-\x1f\x7f]/', $profile['name']) === 1))
        return 'Clock profile name is invalid';
    if (array_key_exists('version', $profile) && $profile['version'] !== 2)
        return 'Unsupported clock profile version';
    if (array_key_exists('mapping', $profile) && $profile['mapping'] !== 'bkb-v1-clock-index-1')
        return 'Unsupported clock mapping';
    if (array_key_exists('experimental', $profile) && !is_bool($profile['experimental']))
        return 'Experimental must be a boolean';
    if (array_key_exists('scope', $profile) &&
        (!is_string($profile['scope']) ||
         ($profile['scope'] !== 'global' && $profile['scope'] !== 'individual')))
        return 'Clock scope must be global or individual';
    if (array_key_exists('fan_mode', $profile) &&
        (!is_string($profile['fan_mode']) ||
         ($profile['fan_mode'] !== 'auto' && $profile['fan_mode'] !== 'manual')))
        return 'Fan mode must be auto or manual';
    if (array_key_exists('manual_fan', $profile) &&
        ((!is_int($profile['manual_fan']) && !is_string($profile['manual_fan'])) ||
         !preg_match('/\A(?:[4-9][0-9]|100)\z/', (string)$profile['manual_fan'])))
        return 'Manual fan must be an integer from 40 to 100';
    if (array_key_exists('include_assignments', $profile) && !is_bool($profile['include_assignments']))
        return 'include_assignments must be a boolean';
    if (!empty($profile['include_assignments']) &&
        (!array_key_exists('board_assignments', $profile) || !is_array($profile['board_assignments'])))
        return 'Board assignments are required when include_assignments is true';
    if (array_key_exists('board_assignments', $profile) && $profile['board_assignments'] !== null) {
        if (!is_array($profile['board_assignments']))
            return 'Board assignments must be an object keyed by board 0, 1, 2';
        foreach ($profile['board_assignments'] as $bid => $slot) {
            $bkey = (string)$bid;
            if ($bkey !== '0' && $bkey !== '1' && $bkey !== '2')
                return 'Board assignments may only contain boards 0, 1, 2';
            if ($slot === null) continue;
            if (!is_array($slot)) return 'Invalid board assignment slot';
            $pri = array_key_exists('primary', $slot) ? $slot['primary'] : null;
            $fo = array_key_exists('failover', $slot) ? $slot['failover'] : null;
            if ($pri !== null && !bkb_clock_profile_pool_id_valid($pri))
                return 'Invalid primary pool id in profile';
            if ($fo !== null && !bkb_clock_profile_pool_id_valid($fo))
                return 'Invalid failover pool id in profile';
            if ($fo !== null && $pri === null)
                return 'Failover pool requires a primary pool';
            if ($fo !== null && $pri !== null && $fo === $pri)
                return 'Failover pool must differ from primary pool';
            if (array_key_exists('algo', $slot) && $slot['algo'] !== null &&
                !bkb_clock_profile_algo_valid($slot['algo']))
                return 'Invalid board algorithm in profile';
            if (array_key_exists('pool_name', $slot) && $slot['pool_name'] !== null &&
                (!is_string($slot['pool_name']) || strlen($slot['pool_name']) > 64 ||
                 preg_match('/[<>{}\x00-\x1f\x7f]/', $slot['pool_name']) === 1))
                return 'Invalid board pool name in profile';
        }
    }
    $experimental = !empty($profile['experimental']);
    if ($experimental && (!isset($profile['version'], $profile['mapping'], $profile['mode']) ||
        $profile['version'] !== 2 || $profile['mapping'] !== 'bkb-v1-clock-index-1' || $profile['mode'] !== 'individual'))
        return 'Experimental profile requires version 2, current mapping and individual mode';
    if ($experimental || array_key_exists('clock_indices', $profile)) {
        if (!isset($profile['clock_indices']) || !is_array($profile['clock_indices']) ||
            array_keys($profile['clock_indices']) !== array(0, 1, 2))
            return 'Expected three clock indices';
        foreach ($profile['clock_indices'] as $index) {
            if ((!is_int($index) && !is_string($index)) ||
                !preg_match('/\A(?:[89]|[12][0-9]|3[0-2])\z/', (string)$index))
                return 'clock indices must be integers from 8 to 32';
            if (!$experimental && (int)$index !== 30)
                return 'Normal 400 uses clock index 30';
        }
        if ($experimental && array_key_exists('scope', $profile) && $profile['scope'] === 'global') {
            $first = (int)$profile['clock_indices'][0];
            if ((int)$profile['clock_indices'][1] !== $first || (int)$profile['clock_indices'][2] !== $first)
                return 'Experimental global scope requires equal clock indices';
        }
    }
    return null;
}

function bkb_strip_experimental_options($options) {
    $out = array();
    if (!is_array($options)) return $out;
    foreach ($options as $option) {
        if (is_array($option) && isset($option['key']) &&
            ($option['key'] === 'baikal-experimental-clock-index' || $option['key'] === 'baikal-board-clock-index' ||
             $option['key'] === 'blakestream-clock-scope'))
            continue;
        $out[] = $option;
    }
    return $out;
}

function bs_path_definitely_absent($path) {
    if (!is_string($path) || $path === '') return false;
    $dir = dirname($path);
    $base = basename($path);
    if ($base === '' || $base === '.' || $base === '..') return false;
    $entries = @scandir($dir);
    if (!is_array($entries)) return false;
    return !in_array($base, $entries, true);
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
    // Open with O_RDWR | O_CREAT ('c+b') so a local FIFO cannot block open().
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

function bs_read_regular_file_bounded($path, $maxBytes = 262144) {
    if (!is_string($path) || $path === '') return false;
    $st = @lstat($path);
    if (!is_array($st)) return false;
    if (($st['mode'] & 0170000) !== 0100000 || $st['nlink'] !== 1 || $st['size'] > $maxBytes) {
        return false;
    }
    // Open with O_RDWR ('r+b') first: on Linux, O_RDWR never blocks on a FIFO
    // (a writable FIFO opens immediately and is rejected by fstat; a read-only
    // FIFO fails immediately with EACCES). Only fall back to 'rb' when the
    // parent directory is NOT writable by the current process (preventing a
    // local same-UID FIFO swap between lstat and fopen).
    $fp = @fopen($path, 'r+b');
    if ($fp === false && !@is_writable(dirname($path))) {
        $fp = @fopen($path, 'rb');
    }
    if ($fp === false) return false;
    $fst = @fstat($fp);
    if (!is_array($fst) || ($fst['mode'] & 0170000) !== 0100000 || $fst['nlink'] !== 1 ||
        $fst['dev'] !== $st['dev'] || $fst['ino'] !== $st['ino'] || $fst['size'] > $maxBytes) {
        @fclose($fp);
        return false;
    }
    $raw = @fread($fp, $maxBytes + 1);
    @fclose($fp);
    if (!is_string($raw) || strlen($raw) > $maxBytes) return false;
    return $raw;
}

if (!function_exists('bs_read_regular_file_tail')) {
function bs_read_regular_file_tail($path, $limit = 8192) {
    if (!is_string($path) || $path === '' || $limit <= 0) return false;
    $st = @lstat($path);
    if (!is_array($st) || ($st['mode'] & 0170000) !== 0100000 || $st['nlink'] !== 1) {
        return false;
    }
    $fp = @fopen($path, 'r+b');
    if ($fp === false && !@is_writable(dirname($path))) {
        $fp = @fopen($path, 'rb');
    }
    if ($fp === false) return false;
    $fst = @fstat($fp);
    if (!is_array($fst) || ($fst['mode'] & 0170000) !== 0100000 || $fst['nlink'] !== 1 ||
        $fst['dev'] !== $st['dev'] || $fst['ino'] !== $st['ino']) {
        @fclose($fp);
        return false;
    }
    $size = isset($fst['size']) ? (int)$fst['size'] : 0;
    $truncated = false;
    if ($size > $limit) {
        if (@fseek($fp, $size - $limit, SEEK_SET) !== 0) {
            @fclose($fp);
            return false;
        }
        $truncated = true;
    }
    $buf = '';
    while (!feof($fp) && strlen($buf) < $limit) {
        $chunk = @fread($fp, $limit - strlen($buf));
        if ($chunk === false) {
            @fclose($fp);
            return false;
        }
        if ($chunk === '') break;
        $buf .= $chunk;
    }
    @fclose($fp);
    return $truncated ? ("…\n" . $buf) : $buf;
}
}

if (!function_exists('bs_fsync_path_compat')) {
function bs_fsync_path_compat($path) {
    if (!is_string($path) || $path === '') return false;
    if (function_exists('fsync')) {
        $fp = @fopen($path, 'r');
        if ($fp === false) return false;
        $ok = (@fsync($fp) !== false);
        if (@fclose($fp) === false) $ok = false;
        return $ok;
    }
    if (is_executable('/bin/sync')) {
        $out = array();
        $rc = 1;
        @exec('/bin/sync ' . escapeshellarg($path) . ' 2>/dev/null', $out, $rc);
        return ($rc === 0);
    }
    return true;
}
}

if (!function_exists('bs_write_bytes_durable_atomic')) {
function bs_write_bytes_durable_atomic($path, $bytes, $mode = 0664, $require_dir_sync = true, &$published = null) {
    $published = false;
    if (!is_string($path) || $path === '' || !is_string($bytes)) return false;
    $dir = dirname($path);
    if (!$dir || is_link($dir) || !is_dir($dir) || !is_writable($dir)) return false;
    $dst_st = @lstat($path);
    if (is_array($dst_st)) {
        if (($dst_st['mode'] & 0170000) !== 0100000 || (int)$dst_st['nlink'] !== 1) return false;
    } elseif (is_link($path) || file_exists($path)) {
        return false;
    }
    $rand = function_exists('random_bytes')
        ? bin2hex(random_bytes(8))
        : (function_exists('openssl_random_pseudo_bytes')
            ? bin2hex(openssl_random_pseudo_bytes(8))
            : str_replace('.', '', uniqid('', true)));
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
    if (!function_exists('fsync') && !bs_fsync_path_compat($tmp)) {
        @unlink($tmp);
        return false;
    }
    @chmod($tmp, $mode);
    $dst_st2 = @lstat($path);
    if (is_array($dst_st2)) {
        if (($dst_st2['mode'] & 0170000) !== 0100000 || (int)$dst_st2['nlink'] !== 1) {
            @unlink($tmp);
            return false;
        }
    } elseif (is_link($path) || file_exists($path)) {
        @unlink($tmp);
        return false;
    }
    if (!@rename($tmp, $path)) {
        @unlink($tmp);
        return false;
    }
    $published = true;
    @chmod($path, $mode);
    if ($require_dir_sync && !bs_fsync_path_compat($dir)) {
        error_log('blakestream: directory sync failed after rename for ' . $path);
        return false;
    }
    return true;
}
}

if (!function_exists('bs_acquire_history_lock')) {
function bs_acquire_history_lock($path = '/run/blakestream/combined-history.lock') {
    if (!is_string($path) || $path === '') return false;
    $dir = dirname($path);
    if (!$dir || is_link($dir) || !is_dir($dir)) return false;
    $st = @lstat($path);
    if (is_array($st)) {
        if (($st['mode'] & 0170000) !== 0100000 || (int)$st['nlink'] !== 1) return false;
    } elseif (is_link($path) || file_exists($path)) {
        return false;
    }
    $old_umask = umask(0117);
    $fp = @fopen($path, 'c+b');
    umask($old_umask);
    if ($fp === false) return false;
    $fst = @fstat($fp);
    if (!is_array($fst) || ($fst['mode'] & 0170000) !== 0100000 || (int)$fst['nlink'] !== 1) {
        @fclose($fp);
        return false;
    }
    $st2 = @lstat($path);
    if (!is_array($st2) || ($st2['mode'] & 0170000) !== 0100000 ||
        $st2['dev'] !== $fst['dev'] || $st2['ino'] !== $fst['ino']) {
        @fclose($fp);
        return false;
    }
    if (!@flock($fp, LOCK_EX | LOCK_NB)) {
        @fclose($fp);
        return false;
    }
    return $fp;
}
}

function bkb_clear_experimental_options($path) {
    $raw = bs_read_regular_file_bounded($path);
    if ($raw === false) return false;
    $options = @json_decode($raw, true);
    if (!is_array($options)) return false;
    foreach ($options as $option) {
        if (!is_array($option) || !isset($option['key'])) return false;
    }
    $clean = bkb_strip_experimental_options($options);
    if ($clean === $options) return true;
    $encoded = json_encode($clean, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES);
    if ($encoded === false) return false;
    $tmp = @tempnam(dirname($path), 'miner.options.clock_index.');
    if ($tmp === false) return false;
    $mode = @fileperms($path);
    if (@file_put_contents($tmp, $encoded) !== strlen($encoded) ||
        !@chmod($tmp, $mode === false ? 0664 : ($mode & 0777)) ||
        !@rename($tmp, $path)) {
        @unlink($tmp);
        return false;
    }
    $verifyRaw = bs_read_regular_file_bounded($path);
    return ($verifyRaw !== false && @json_decode($verifyRaw, true) === $clean);
}

function bkb_clock_index_valid($value) {
    return (is_int($value) || is_string($value)) &&
        preg_match('/\A(?:[89]|[12][0-9]|3[0-2])\z/', (string)$value) === 1;
}

function bkb_clock_rules_error($rules) {
    if (!is_array($rules)) return 'Invalid clock rules payload';
    if (array_key_exists('version', $rules) && (int)$rules['version'] !== 1)
        return 'Unsupported clock rules version';
    if (array_key_exists('categories', $rules) && $rules['categories'] !== null) {
        if (!is_array($rules['categories'])) return 'Category clock rules must be an object';
        if (count($rules['categories']) > 64) return 'Too many category clock rules';
        foreach ($rules['categories'] as $cid => $idx) {
            if (!bkb_clock_profile_pool_id_valid((string)$cid))
                return 'Invalid category id in clock rules';
            if (!bkb_clock_index_valid($idx))
                return 'Category clock index must be an integer from 8 to 32';
        }
    }
    if (array_key_exists('pools', $rules) && $rules['pools'] !== null) {
        if (!is_array($rules['pools'])) return 'Pool clock rules must be an object';
        if (count($rules['pools']) > 512) return 'Too many pool clock rules';
        foreach ($rules['pools'] as $pid => $idx) {
            if (!bkb_clock_profile_pool_id_valid((string)$pid))
                return 'Invalid pool id in clock rules';
            if (!bkb_clock_index_valid($idx))
                return 'Pool clock index must be an integer from 8 to 32';
        }
    }
    return null;
}

function bkb_extract_clock_state_from_options($options) {
    $indices = array(30, 30, 30);
    $cur_exp = false;
    $cur_idx_str = '';
    if (is_array($options)) {
        foreach ($options as $opt) {
            if (!is_array($opt) || !isset($opt['key'])) continue;
            if ($opt['key'] === 'baikal-experimental-clock-index') {
                $cur_exp = ($opt['value'] === true || $opt['value'] === 'true' || $opt['value'] === 1 || $opt['value'] === '1');
            } elseif ($opt['key'] === 'baikal-board-clock-index' && isset($opt['value'])) {
                $cur_idx_str = (string)$opt['value'];
            }
        }
    }
    if ($cur_exp && $cur_idx_str !== '') {
        $parts = explode(':', $cur_idx_str);
        if (count($parts) === 3) {
            for ($i = 0; $i < 3; $i++) {
                if (bkb_clock_index_valid($parts[$i])) $indices[$i] = (int)$parts[$i];
            }
        }
    }
    return array(
        'indices' => $indices,
        'experimental' => $cur_exp,
    );
}

function bkb_normalize_clock_rules($raw) {
    $cats = array();
    $pools = array();
    $base_indices = null;
    $base_experimental = false;
    if (is_array($raw)) {
        if (isset($raw['categories']) && is_array($raw['categories'])) {
            foreach ($raw['categories'] as $cid => $idx) {
                $k = (string)$cid;
                if (bkb_clock_profile_pool_id_valid($k) && bkb_clock_index_valid($idx)) {
                    $cats[$k] = (int)$idx;
                }
            }
        }
        if (isset($raw['pools']) && is_array($raw['pools'])) {
            foreach ($raw['pools'] as $pid => $idx) {
                $k = (string)$pid;
                if (bkb_clock_profile_pool_id_valid($k) && bkb_clock_index_valid($idx)) {
                    $pools[$k] = (int)$idx;
                }
            }
        }
        if (isset($raw['base_indices']) && is_array($raw['base_indices']) && count($raw['base_indices']) === 3) {
            $b = array_values($raw['base_indices']);
            if (bkb_clock_index_valid($b[0]) && bkb_clock_index_valid($b[1]) && bkb_clock_index_valid($b[2])) {
                $base_indices = array((int)$b[0], (int)$b[1], (int)$b[2]);
                $base_experimental = !empty($raw['base_experimental']) ||
                    ($base_indices[0] !== 30 || $base_indices[1] !== 30 || $base_indices[2] !== 30);
            }
        }
    }
    ksort($cats, SORT_STRING);
    ksort($pools, SORT_STRING);
    $out = array(
        'version' => 1,
        'categories' => $cats,
        'pools' => $pools,
    );
    if ($base_indices !== null) {
        $out['base_indices'] = $base_indices;
        $out['base_experimental'] = $base_experimental;
    }
    return $out;
}

function bkb_clock_rules_for_json($rules) {
    $norm = bkb_normalize_clock_rules($rules);
    $out = array(
        'version' => 1,
        'categories' => (object)$norm['categories'],
        'pools' => (object)$norm['pools'],
    );
    if (isset($norm['base_indices'])) {
        $out['base_indices'] = $norm['base_indices'];
        $out['base_experimental'] = !empty($norm['base_experimental']);
    }
    return $out;
}

function bkb_resolve_board_clock_rules($assignments, $catalog, $rules, $current_options) {
    $norm = bkb_normalize_clock_rules($rules);
    $pool_to_cat = array();
    if (is_array($catalog) && isset($catalog['categories']) && is_array($catalog['categories'])) {
        foreach ($catalog['categories'] as $cat) {
            if (!is_array($cat) || !array_key_exists('id', $cat)) continue;
            $cid_ok = is_int($cat['id']) || (is_string($cat['id']) && trim($cat['id']) !== '');
            if (!$cid_ok) continue;
            $cid = (string)$cat['id'];
            $plist = (isset($cat['pools']) && is_array($cat['pools'])) ? $cat['pools'] : array();
            foreach ($plist as $p) {
                if (is_array($p) && array_key_exists('id', $p) && (is_int($p['id']) || (is_string($p['id']) && trim($p['id']) !== ''))) {
                    $pool_to_cat[(string)$p['id']] = $cid;
                }
            }
        }
    }
    $cur_state = bkb_extract_clock_state_from_options($current_options);
    $had_base = isset($norm['base_indices']) && is_array($norm['base_indices']);
    if ($had_base) {
        $base_indices = $norm['base_indices'];
        $base_exp = !empty($norm['base_experimental']);
    } else {
        $base_indices = $cur_state['indices'];
        $base_exp = $cur_state['experimental'];
    }
    $indices = $base_indices;
    $matched = array();
    for ($b = 0; $b < 3; $b++) {
        $bid = (string)$b;
        $slot = (is_array($assignments) && array_key_exists($bid, $assignments))
            ? $assignments[$bid]
            : ((is_array($assignments) && array_key_exists($b, $assignments)) ? $assignments[$b] : null);
        $pri = null;
        if (is_array($slot) && isset($slot['primary']) && is_string($slot['primary']) && $slot['primary'] !== '') {
            $pri = $slot['primary'];
        } elseif (is_string($slot) && $slot !== '') {
            $pri = $slot;
        }
        if ($pri === null) continue;
        if (isset($norm['pools'][$pri])) {
            $idx = (int)$norm['pools'][$pri];
            $indices[$b] = $idx;
            $matched[$bid] = array('scope' => 'pool', 'id' => $pri, 'index' => $idx);
        } elseif (isset($pool_to_cat[$pri]) && isset($norm['categories'][$pool_to_cat[$pri]])) {
            $cid = $pool_to_cat[$pri];
            $idx = (int)$norm['categories'][$cid];
            $indices[$b] = $idx;
            $matched[$bid] = array('scope' => 'category', 'id' => $cid, 'index' => $idx);
        }
    }
    if (!$had_base) {
        for ($b = 0; $b < 3; $b++) {
            $bid = (string)$b;
            if (isset($matched[$bid]) && $cur_state['indices'][$b] === (int)$matched[$bid]['index']) {
                // Never seed a missing base from an already-overlaid rule value.
                $base_indices[$b] = 30;
            }
        }
        $base_exp = ($base_indices !== array(30, 30, 30));
    }
    $experimental = $base_exp || ($indices[0] !== 30 || $indices[1] !== 30 || $indices[2] !== 30);
    $all_equal = ($indices[0] === $indices[1] && $indices[1] === $indices[2]);
    $scope = $all_equal ? 'global' : 'individual';
    $mode = $experimental ? 'individual' : $scope;
    $changed = ($indices !== $cur_state['indices']) || ($experimental !== $cur_state['experimental']);
    return array(
        'applied' => !empty($matched),
        'changed' => $changed,
        'matched' => $matched,
        'base_indices' => $base_indices,
        'base_experimental' => $base_exp,
        'clock_indices' => $indices,
        'experimental' => $experimental,
        'mode' => $mode,
        'scope' => $scope,
    );
}

// Reconcile a combined clock + assignment save server-side so a deleted Clock Rule
// cannot carry its stale persisted index onto an unruled pool when the user did not
// explicitly edit that board's clock index, and so a pool-only switch onto a pool
// ruled at stock 30 does not look like an explicit reset of saved base_indices.
function bkb_reconcile_combined_clock_save($raw_rules, $old_options, $submitted_indices,
                                           $submitted_exp, $submitted_mode, $submitted_scope,
                                           $assignments, $catalog,
                                           $explicit_reset = null, $edited_boards = null,
                                           $manual_base_indices = null, $old_assignments = null) {
    $norm = bkb_normalize_clock_rules($raw_rules);
    $has_rules = (!empty($norm['categories']) || !empty($norm['pools']));
    $had_base = isset($norm['base_indices']) && is_array($norm['base_indices']);
    $sub_idx = array((int)$submitted_indices[0], (int)$submitted_indices[1], (int)$submitted_indices[2]);
    $sub_exp = (bool)$submitted_exp;
    if (!$has_rules && !$had_base) {
        return array(
            'clock_indices' => $sub_idx,
            'experimental' => $sub_exp,
            'mode' => $submitted_mode,
            'scope' => $submitted_scope,
            'reconciled' => false,
        );
    }
    $old_clk = bkb_extract_clock_state_from_options($old_options);
    $has_explicit_edit_flags = is_array($edited_boards) && count($edited_boards) === 3;
    $has_manual_base = is_array($manual_base_indices) && count($manual_base_indices) === 3;
    $is_explicit_reset = ($explicit_reset !== null)
        ? (bool)$explicit_reset
        : ($old_clk['experimental'] && !$sub_exp);
    // Explicit reset to stock defaults always wins.
    if ($is_explicit_reset) {
        return array(
            'clock_indices' => array(30, 30, 30),
            'experimental' => false,
            'mode' => $submitted_mode,
            'scope' => $submitted_scope,
            'reconciled' => false,
        );
    }
    $resolved = bkb_resolve_board_clock_rules($assignments, $catalog, $norm, $old_options);
    $matched = isset($resolved['matched']) && is_array($resolved['matched']) ? $resolved['matched'] : array();
    $out_idx = $sub_idx;
    $reconciled = false;
    for ($b = 0; $b < 3; $b++) {
        $bid = (string)$b;
        $explicit_edit = $has_explicit_edit_flags
            ? !empty($edited_boards[$b])
            : ($sub_idx[$b] !== $old_clk['indices'][$b]);
        if ($explicit_edit) continue;
        // Preserve a previously saved manual override on a board whose primary pool did not change.
        if (is_array($old_assignments)) {
            $old_slot = isset($old_assignments[$bid]) ? $old_assignments[$bid] : null;
            $new_slot = isset($assignments[$bid]) ? $assignments[$bid] : null;
            $old_pri = is_array($old_slot) ? (isset($old_slot['primary']) ? $old_slot['primary'] : null)
                : (is_string($old_slot) && $old_slot !== '' ? $old_slot : null);
            $new_pri = is_array($new_slot) ? (isset($new_slot['primary']) ? $new_slot['primary'] : null)
                : (is_string($new_slot) && $new_slot !== '' ? $new_slot : null);
            if ($old_pri === $new_pri && $had_base && $sub_idx[$b] === $old_clk['indices'][$b] &&
                $sub_idx[$b] === (int)$norm['base_indices'][$b]) {
                continue;
            }
        }
        if (isset($matched[$bid])) {
            $rule_idx = (int)$matched[$bid]['index'];
            if ($out_idx[$b] !== $rule_idx) {
                $out_idx[$b] = $rule_idx;
                $reconciled = true;
            }
        } elseif ($has_manual_base && $manual_base_indices[$b] !== null && bkb_clock_index_valid($manual_base_indices[$b])) {
            $mb = (int)$manual_base_indices[$b];
            if ($out_idx[$b] !== $mb) {
                $out_idx[$b] = $mb;
                $reconciled = true;
            }
        } elseif ($had_base) {
            $base_val = (int)$norm['base_indices'][$b];
            if ($out_idx[$b] !== $base_val) {
                $out_idx[$b] = $base_val;
                $reconciled = true;
            }
        }
    }
    if (!$reconciled) {
        return array(
            'clock_indices' => $sub_idx,
            'experimental' => $sub_exp,
            'mode' => $submitted_mode,
            'scope' => $submitted_scope,
            'reconciled' => false,
        );
    }
    $base_exp = $had_base ? !empty($norm['base_experimental']) : $old_clk['experimental'];
    $out_exp = ($out_idx !== array(30, 30, 30)) || ($base_exp && empty($matched));
    $all_equal = ($out_idx[0] === $out_idx[1] && $out_idx[1] === $out_idx[2]);
    $out_scope = $all_equal ? $submitted_scope : 'individual';
    $out_mode = $out_exp ? ($all_equal ? $submitted_mode : 'individual') : 'global';
    if (!$out_exp) $out_scope = 'global';
    return array(
        'clock_indices' => $out_idx,
        'experimental' => $out_exp,
        'mode' => $out_mode,
        'scope' => $out_scope,
        'reconciled' => true,
    );
}

// Compute updated clock-rules restoration base without letting unrelated option
// saves or active rule overlays overwrite the operator's underlying base clocks.
function bkb_merge_clock_rules_base($raw_rules, $old_options, $new_indices, $new_experimental,
                                    $assignments = null, $catalog = null,
                                    $explicit_reset = null, $edited_boards = null,
                                    $manual_base_indices = null) {
    $norm = bkb_normalize_clock_rules($raw_rules);
    $old_clk = bkb_extract_clock_state_from_options($old_options);
    $new_idx = array((int)$new_indices[0], (int)$new_indices[1], (int)$new_indices[2]);
    $new_exp = (bool)$new_experimental;
    $clocks_changed = ($new_idx !== $old_clk['indices']) || ($new_exp !== $old_clk['experimental']);
    $has_rules = (!empty($norm['categories']) || !empty($norm['pools']));
    $had_base = isset($norm['base_indices']) && is_array($norm['base_indices']);
    $has_explicit_edit_flags = is_array($edited_boards) && count($edited_boards) === 3;
    $has_manual_base = is_array($manual_base_indices) && count($manual_base_indices) === 3;
    $any_manual_base = false;
    if ($has_manual_base) {
        for ($mb_i = 0; $mb_i < 3; $mb_i++) {
            if ($manual_base_indices[$mb_i] !== null && bkb_clock_index_valid($manual_base_indices[$mb_i])) {
                $any_manual_base = true;
                break;
            }
        }
    }
    $any_explicit_board_edit = $has_explicit_edit_flags &&
        (!empty($edited_boards[0]) || !empty($edited_boards[1]) || !empty($edited_boards[2]));
    $is_explicit_reset = ($explicit_reset !== null)
        ? (bool)$explicit_reset
        : ($old_clk['experimental'] && !$new_exp);

    if (!$has_rules) {
        if (!$had_base || (!$clocks_changed && !$is_explicit_reset && !$any_explicit_board_edit && !$any_manual_base)) {
            return array('rules' => $norm, 'changed' => false);
        }
        unset($norm['base_indices'], $norm['base_experimental']);
        return array('rules' => $norm, 'changed' => true);
    }

    if (!$clocks_changed && $assignments === null && !$is_explicit_reset && !$any_explicit_board_edit && !$any_manual_base) {
        return array('rules' => $norm, 'changed' => false);
    }

    $matched = array();
    if (is_array($assignments) && is_array($catalog)) {
        $resolved = bkb_resolve_board_clock_rules($assignments, $catalog, $norm, $old_options);
        if (isset($resolved['matched']) && is_array($resolved['matched'])) {
            $matched = $resolved['matched'];
        }
    }

    if (!$had_base && !$clocks_changed && !$is_explicit_reset && !$any_explicit_board_edit && !$any_manual_base) {
        return array('rules' => $norm, 'changed' => false);
    }

    $base = $had_base ? $norm['base_indices'] : $old_clk['indices'];
    $base_exp = $had_base ? !empty($norm['base_experimental']) : $old_clk['experimental'];

    if ($is_explicit_reset) {
        $base = array(30, 30, 30);
        $base_exp = false;
    } else {
        for ($b = 0; $b < 3; $b++) {
            $bid = (string)$b;
            if ($has_manual_base && $manual_base_indices[$b] !== null && bkb_clock_index_valid($manual_base_indices[$b])) {
                $base[$b] = (int)$manual_base_indices[$b];
                continue;
            }
            $board_edited = $has_explicit_edit_flags
                ? !empty($edited_boards[$b])
                : ($new_idx[$b] !== $old_clk['indices'][$b]);
            $is_rule_value = isset($matched[$bid]) && ((int)$matched[$bid]['index'] === $new_idx[$b]);
            if ($is_rule_value && !($has_explicit_edit_flags && $board_edited)) {
                // If no prior base was recorded and the pre-save options already matched
                // the rule overlay, do not bake the overlaid rule value into base_indices.
                if (!$had_base && $old_clk['indices'][$b] === (int)$matched[$bid]['index']) {
                    $base[$b] = 30;
                }
                continue;
            }
            if ($board_edited || !$had_base) {
                $base[$b] = $new_idx[$b];
            }
        }
        $all_manual_stock = $has_manual_base && $base === array(30, 30, 30) &&
            $manual_base_indices[0] !== null && (int)$manual_base_indices[0] === 30 &&
            $manual_base_indices[1] !== null && (int)$manual_base_indices[1] === 30 &&
            $manual_base_indices[2] !== null && (int)$manual_base_indices[2] === 30;
        $base_exp = ($base !== array(30, 30, 30)) ||
            (!$all_manual_stock && $base_exp && ($new_exp || ($explicit_reset === false && !empty($matched))));
    }

    if (!$had_base && empty($matched) && !$clocks_changed && !$is_explicit_reset && !$any_explicit_board_edit && !$any_manual_base) {
        return array('rules' => $norm, 'changed' => false);
    }

    $changed = !$had_base ||
        ($norm['base_indices'] !== $base) ||
        (!empty($norm['base_experimental']) !== $base_exp);
    $norm['base_indices'] = $base;
    $norm['base_experimental'] = $base_exp;
    return array('rules' => $norm, 'changed' => $changed);
}
