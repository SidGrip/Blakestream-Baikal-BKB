<?php
function bs_diagnostic_logs() {
    return array(
        'network-events.log' => array('key' => 'userNetworkLogTarget', 'source' => 'network_events'),
        'system-events.log' => array('key' => 'userSystemLogTarget', 'source' => 'system_events'),
        'cooling-events.log' => array('key' => 'userCoolingLogTarget', 'source' => 'cooling_events'),
        'lighttpd-error.log' => array('key' => 'userWebErrorLogTarget', 'source' => 'lighttpd'),
    );
}

function bs_diagnostic_path($name, $target) {
    return ($target === 'SD' ? '/opt/scripta/var/' : '/run/blakestream/') . $name;
}

function bs_diagnostic_target($spec, $cfg) {
    return isset($cfg[$spec['key']]) && $cfg[$spec['key']] === 'SD' ? 'SD' : 'RAM';
}

function bs_diagnostic_source_path($source, $cfg, $target = '') {
    foreach (bs_diagnostic_logs() as $name => $spec) {
        if ($source === $spec['source']) {
            return bs_diagnostic_path($name, $target === '' ? bs_diagnostic_target($spec, $cfg) : $target);
        }
    }
    return null;
}

function bs_diagnostic_managed_path($path) {
    foreach (bs_diagnostic_logs() as $name => $spec) {
        foreach (array('RAM', 'SD') as $target) {
            if ($path === bs_diagnostic_path($name, $target)) return true;
        }
    }
    return false;
}

function bs_diagnostic_lock() {
    $path = '/run/blakestream/diagnostic-logs.lock';
    if (function_exists('bs_acquire_pool_settings_lock')) {
        return bs_acquire_pool_settings_lock($path);
    }
    $st = @lstat($path);
    if (is_array($st)) {
        if (($st['mode'] & 0170000) !== 0100000 || $st['nlink'] !== 1) return false;
    } elseif (!_bs_diag_path_definitely_absent($path)) {
        return false;
    }
    $lock = @fopen($path, 'c+b');
    if (!$lock) return false;
    $fst = @fstat($lock);
    if (!is_array($fst) || ($fst['mode'] & 0170000) !== 0100000 || $fst['nlink'] !== 1) {
        @fclose($lock);
        return false;
    }
    if (!@flock($lock, LOCK_EX | LOCK_NB)) { fclose($lock); return false; }
    return $lock;
}

function bs_diagnostic_unlock($lock) {
    flock($lock, LOCK_UN);
    fclose($lock);
}

function bs_diagnostic_truncate_regular_safe($path) {
    $st = @lstat($path);
    if (is_array($st)) {
        if (($st['mode'] & 0170000) !== 0100000 || $st['nlink'] !== 1) return false;
    } elseif (!_bs_diag_path_definitely_absent($path)) {
        return false;
    }
    // Open with O_RDWR | O_CREAT ('c+b') so a FIFO cannot block open().
    $fp = @fopen($path, 'c+b');
    if ($fp === false) return false;
    $fst = @fstat($fp);
    $st2 = @lstat($path);
    if (!is_array($fst) || ($fst['mode'] & 0170000) !== 0100000 || $fst['nlink'] !== 1 ||
        !is_array($st2) || ($st2['mode'] & 0170000) !== 0100000 ||
        $st2['dev'] !== $fst['dev'] || $st2['ino'] !== $fst['ino']) {
        @fclose($fp);
        return false;
    }
    if (!@flock($fp, LOCK_EX | LOCK_NB)) {
        @fclose($fp);
        return false;
    }
    $ok = (@ftruncate($fp, 0) !== false && @fflush($fp) !== false);
    @flock($fp, LOCK_UN);
    @fclose($fp);
    return $ok ? 0 : false;
}

function _bs_diag_path_definitely_absent($path) {
    if (function_exists('bs_path_definitely_absent')) {
        return bs_path_definitely_absent($path);
    }
    if (!is_string($path) || $path === '') return false;
    $dir = dirname($path);
    $base = basename($path);
    if ($base === '' || $base === '.' || $base === '..') return false;
    $entries = @scandir($dir);
    if (!is_array($entries)) return false;
    return !in_array($base, $entries, true);
}

function bs_diagnostic_copy_regular_atomic($src, $dst, $require_src = false) {
    $dst_st = @lstat($dst);
    if (is_array($dst_st)) {
        if (($dst_st['mode'] & 0170000) !== 0100000 || $dst_st['nlink'] !== 1) return false;
    } elseif (!_bs_diag_path_definitely_absent($dst)) {
        return false;
    }
    $src_st = @lstat($src);
    $src_exists = is_array($src_st);
    if ($src_exists) {
        if (($src_st['mode'] & 0170000) !== 0100000 || $src_st['nlink'] !== 1) return false;
    } elseif ($require_src || !_bs_diag_path_definitely_absent($src)) {
        return false;
    }
    // Never overwrite an existing destination file with an empty file when source is absent.
    if (!$src_exists && is_array($dst_st)) {
        return true;
    }
    $dir = dirname($dst);
    if (!is_dir($dir) || is_link($dir)) return false;
    $tmp = @tempnam($dir, '.' . basename($dst) . '.tmp.');
    if ($tmp === false) return false;
    $out = @fopen($tmp, 'wb');
    if ($out === false) {
        @unlink($tmp);
        return false;
    }
    $ok = true;
    if ($src_exists) {
        // Open source with O_RDWR ('r+b') first so a local FIFO cannot block.
        $in = @fopen($src, 'r+b');
        if ($in === false && !@is_writable(dirname($src))) {
            $in = @fopen($src, 'rb');
        }
        if ($in === false) {
            $ok = false;
        } else {
            $in_fst = @fstat($in);
            if (!is_array($in_fst) || ($in_fst['mode'] & 0170000) !== 0100000 || $in_fst['nlink'] !== 1 ||
                $in_fst['dev'] !== $src_st['dev'] || $in_fst['ino'] !== $src_st['ino']) {
                $ok = false;
            } else {
                while (!feof($in)) {
                    $chunk = @fread($in, 65536);
                    if ($chunk === false) { $ok = false; break; }
                    if ($chunk !== '' && @fwrite($out, $chunk) !== strlen($chunk)) { $ok = false; break; }
                }
            }
            @fclose($in);
        }
    }
    if ($ok) $ok = (@fflush($out) !== false);
    if ($ok && function_exists('fsync')) $ok = (@fsync($out) !== false);
    if (@fclose($out) === false) $ok = false;
    if ($ok && !function_exists('fsync')) {
        if (function_exists('bs_fsync_path_compat')) {
            $ok = bs_fsync_path_compat($tmp);
        } elseif (is_executable('/bin/sync')) {
            $sync_out = array();
            $sync_rc = 1;
            @exec('/bin/sync ' . escapeshellarg($tmp) . ' 2>/dev/null', $sync_out, $sync_rc);
            $ok = ($sync_rc === 0);
        }
    }
    if (!$ok) {
        @unlink($tmp);
        return false;
    }
    @chmod($tmp, 0664);
    // Re-check destination is not a symlink/FIFO/directory before atomic rename.
    $dst_st2 = @lstat($dst);
    if (is_array($dst_st2)) {
        if (($dst_st2['mode'] & 0170000) !== 0100000 || $dst_st2['nlink'] !== 1) {
            @unlink($tmp);
            return false;
        }
    } elseif (!_bs_diag_path_definitely_absent($dst)) {
        @unlink($tmp);
        return false;
    }
    if (!@rename($tmp, $dst)) {
        @unlink($tmp);
        return false;
    }
    @chmod($dst, 0664);
    $dir_synced = true;
    if (function_exists('bs_fsync_path_compat')) {
        $dir_synced = bs_fsync_path_compat($dir);
    } elseif (function_exists('fsync')) {
        $dfd = @fopen($dir, 'r');
        $dir_synced = ($dfd !== false && @fsync($dfd) !== false && @fclose($dfd) !== false);
    } elseif (is_executable('/bin/sync')) {
        $sync_out = array();
        $sync_rc = 1;
        @exec('/bin/sync ' . escapeshellarg($dir) . ' 2>/dev/null', $sync_out, $sync_rc);
        $dir_synced = ($sync_rc === 0);
    }
    return $dir_synced;
}

function bs_diagnostic_clear($path) {
    if (!bs_diagnostic_managed_path($path)) return bs_diagnostic_truncate_regular_safe($path);
    $lock = bs_diagnostic_lock();
    if (!$lock) return false;
    try {
        return bs_diagnostic_truncate_regular_safe($path);
    } finally {
        bs_diagnostic_unlock($lock);
    }
}

function bs_diagnostic_set_target($name, $target, $config_path) {
    $specs = bs_diagnostic_logs();
    if (!isset($specs[$name]) || !in_array($target, array('RAM', 'SD'), true)) {
        return array('ok' => false, 'error' => 'Invalid log destination');
    }
    $lock = bs_diagnostic_lock();
    if (!$lock) return array('ok' => false, 'error' => 'Log collector is busy. Try again shortly.');
    $tmp = false;
    try {
        if (!function_exists('bs_read_regular_file_bounded') && is_readable(__DIR__ . '/experimental-clock.php')) {
            require_once __DIR__ . '/experimental-clock.php';
        }
        $raw = false;
        if (function_exists('bs_read_regular_file_bounded')) {
            $raw = bs_read_regular_file_bounded($config_path);
        } else {
            $cst = @lstat($config_path);
            if (is_array($cst) && ($cst['mode'] & 0170000) === 0100000 && $cst['nlink'] === 1 && $cst['size'] <= 262144) {
                $cfp = @fopen($config_path, 'r+b');
                if ($cfp === false && !@is_writable(dirname($config_path))) {
                    $cfp = @fopen($config_path, 'rb');
                }
                if ($cfp !== false) {
                    $cfst = @fstat($cfp);
                    if (is_array($cfst) && ($cfst['mode'] & 0170000) === 0100000 && $cfst['nlink'] === 1 &&
                        $cfst['dev'] === $cst['dev'] && $cfst['ino'] === $cst['ino'] && $cfst['size'] <= 262144) {
                        $buf = @fread($cfp, 262145);
                        if (is_string($buf) && strlen($buf) <= 262144) $raw = $buf;
                    }
                    @fclose($cfp);
                }
            }
        }
        if (!is_string($raw) || !is_object(@json_decode($raw, false))) {
            return array('ok' => false, 'error' => 'Settings unavailable');
        }
        $cfg = @json_decode($raw, true);
        if (!is_array($cfg)) return array('ok' => false, 'error' => 'Settings unavailable');
        $old = bs_diagnostic_target($specs[$name], $cfg);
        if ($old === $target) return array('ok' => true, 'key' => $specs[$name]['key'], 'target' => $target);
        $src = bs_diagnostic_path($name, $old);
        $dst = bs_diagnostic_path($name, $target);
        if (is_link($src) || is_link($dst)) return array('ok' => false, 'error' => 'Invalid log path');
        $src_st = @lstat($src);
        $dst_st = @lstat($dst);
        $src_had_file = is_array($src_st);
        $dst_had_file = is_array($dst_st);
        if (($src_had_file && (($src_st['mode'] & 0170000) !== 0100000 || (int)$src_st['nlink'] !== 1)) ||
            (!$src_had_file && !_bs_diag_path_definitely_absent($src)) ||
            ($dst_had_file && (($dst_st['mode'] & 0170000) !== 0100000 || (int)$dst_st['nlink'] !== 1)) ||
            (!$dst_had_file && !_bs_diag_path_definitely_absent($dst))) {
            return array('ok' => false, 'error' => 'Invalid log path');
        }
        // Keep an existing populated destination untouched when the source is absent or strictly
        // older, while preventing a 0-byte cleared inactive destination from erasing a populated active source.
        $src_populated = ($src_had_file && isset($src_st['size']) && (int)$src_st['size'] > 0);
        $dst_empty = ($dst_had_file && (!isset($dst_st['size']) || (int)$dst_st['size'] === 0));
        $should_copy = (!$dst_had_file) ||
            ($src_had_file && ((int)$src_st['mtime'] >= (int)$dst_st['mtime'])) ||
            ($src_populated && $dst_empty);
        if ($should_copy) {
            if (!bs_diagnostic_copy_regular_atomic($src, $dst, $src_had_file)) {
                return array('ok' => false, 'error' => $src_had_file ? 'Could not move log; original retained' : 'Destination is not writable');
            }
        }
        $cfg[$specs[$name]['key']] = $target;
        $encoded = json_encode($cfg, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES);
        if (!is_string($encoded)) {
            return array('ok' => false, 'error' => 'Settings write failed; original retained');
        }
        $cfg_ok = false;
        $cfg_published = false;
        if (function_exists('bs_write_bytes_durable_atomic')) {
            $cfg_ok = bs_write_bytes_durable_atomic($config_path, $encoded, 0664, true, $cfg_published);
        } else {
            $cfg_dir = dirname($config_path);
            $tmp = @tempnam($cfg_dir, 'scripta.conf.tmp.');
            if ($tmp !== false) {
                $tfp = @fopen($tmp, 'wb');
                $w_ok = false;
                if ($tfp !== false) {
                    $len = strlen($encoded);
                    $written = 0;
                    $w_ok = true;
                    while ($written < $len) {
                        $n = @fwrite($tfp, substr($encoded, $written));
                        if ($n === false || $n === 0) { $w_ok = false; break; }
                        $written += $n;
                    }
                    if ($w_ok) $w_ok = (@fflush($tfp) !== false);
                    if ($w_ok && function_exists('fsync')) $w_ok = (@fsync($tfp) !== false);
                    if (@fclose($tfp) === false) $w_ok = false;
                }
                if ($w_ok && !function_exists('fsync') && is_executable('/bin/sync')) {
                    $so = array(); $src_rc = 1;
                    @exec('/bin/sync ' . escapeshellarg($tmp) . ' 2>/dev/null', $so, $src_rc);
                    $w_ok = ($src_rc === 0);
                }
                if ($w_ok) {
                    @chmod($tmp, 0664);
                    if (@rename($tmp, $config_path)) {
                        $cfg_published = true;
                        @chmod($config_path, 0664);
                        if (function_exists('fsync')) {
                            $dfd = @fopen($cfg_dir, 'r');
                            $cfg_ok = ($dfd !== false && @fsync($dfd) !== false && @fclose($dfd) !== false);
                        } elseif (is_executable('/bin/sync')) {
                            $so = array(); $src_rc = 1;
                            @exec('/bin/sync ' . escapeshellarg($cfg_dir) . ' 2>/dev/null', $so, $src_rc);
                            $cfg_ok = ($src_rc === 0);
                        } else {
                            $cfg_ok = true;
                        }
                    }
                }
            }
        }
        if (!$cfg_ok) {
            if ($cfg_published) {
                $rb_ok = false;
                $rb_published = false;
                if (function_exists('bs_write_bytes_durable_atomic')) {
                    $rb_ok = bs_write_bytes_durable_atomic($config_path, $raw, 0664, true, $rb_published);
                } else {
                    $rb_dir = dirname($config_path);
                    $rb_tmp = @tempnam($rb_dir, 'scripta.conf.rb.');
                    if ($rb_tmp !== false && @file_put_contents($rb_tmp, $raw) === strlen($raw)) {
                        @chmod($rb_tmp, 0664);
                        if (@rename($rb_tmp, $config_path)) {
                            $rb_published = true;
                            @chmod($config_path, 0664);
                            if (function_exists('fsync')) {
                                $rdfd = @fopen($rb_dir, 'r');
                                if ($rdfd !== false) {
                                    $rb_ok = (@fsync($rdfd) !== false);
                                    if (@fclose($rdfd) === false) $rb_ok = false;
                                }
                            } else {
                                $rb_ok = true;
                            }
                        } else {
                            @unlink($rb_tmp);
                        }
                    } elseif ($rb_tmp !== false) {
                        @unlink($rb_tmp);
                    }
                }
                if (!$rb_ok) {
                    if ($rb_published) {
                        return array('ok' => false, 'rollback_sync_failed' => true, 'error' => 'Settings write failed (rolled back, but directory sync could not be confirmed); original retained');
                    }
                    return array('ok' => false, 'rollback_failed' => true, 'error' => 'Settings write failed (rollback also failed); original retained');
                }
            }
            return array('ok' => false, 'error' => 'Settings write failed; original retained');
        }
        if ($src_had_file) @unlink($src);
        return array('ok' => true, 'key' => $specs[$name]['key'], 'target' => $target, 'note' => 'Log moved to ' . $target);
    } finally {
        if ($tmp !== false && file_exists($tmp)) @unlink($tmp);
        bs_diagnostic_unlock($lock);
    }
}
