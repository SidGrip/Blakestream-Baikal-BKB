<?php
// Read-only boot-time bridge firmware verification status helper.
// Safe for unauthenticated login-page polling: never exposes hashes,
// filesystem paths, credentials, or miner configuration details.

function bs_boot_valid_hw_id($raw) {
    if (!is_string($raw)) return null;
    $cleaned = strtolower(trim($raw));
    $len = strlen($cleaned);
    if ($len < 8 || $len > 64) return null;
    if (preg_match('/^[0-9a-f]+$/', $cleaned) !== 1) return null;
    if (preg_match('/^0+$/', $cleaned) === 1) return null;
    return $cleaned;
}

if (!function_exists('bs_boot_read_controller_id')) {
function bs_boot_read_controller_id($sunxiPath = '/sys/class/sunxi_info/sys_info', $cpuinfoPath = '/proc/cpuinfo') {
    $sources = array(
        array($sunxiPath, 'sunxi_chipid'),
        array($cpuinfoPath, 'serial'),
    );
    foreach ($sources as $src) {
        $path = $src[0];
        $field = $src[1];
        if (!is_string($path) || $path === '' || is_link($path) || !is_file($path) || !is_readable($path)) {
            continue;
        }
        $lines = @file($path, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        if (!is_array($lines)) continue;
        foreach ($lines as $line) {
            $pos = strpos($line, ':');
            if ($pos === false) continue;
            $key = strtolower(trim(substr($line, 0, $pos)));
            if ($key !== $field) continue;
            $cid = bs_boot_valid_hw_id(substr($line, $pos + 1));
            if ($cid !== null) return $cid;
        }
    }
    return null;
}
}

function bs_boot_read_uptime($uptimePath = '/proc/uptime') {
    if (!is_string($uptimePath) || $uptimePath === '' || is_link($uptimePath) || !is_readable($uptimePath)) {
        return null;
    }
    $raw = @file_get_contents($uptimePath);
    if (!is_string($raw) || trim($raw) === '') return null;
    $parts = preg_split('/\s+/', trim($raw));
    if (!is_array($parts) || !isset($parts[0]) || !is_numeric($parts[0])) return null;
    $val = (float)$parts[0];
    return $val >= 0.0 ? $val : null;
}

function bs_boot_stage_from_progress($progressPath = '/run/blakestream-firmware/bkb-firmware-progress.log', $phase = '') {
    if ($phase === 'applying') {
        return 'Updating controller settings...';
    }
    if (is_string($progressPath) && $progressPath !== '' && !is_link($progressPath) && is_file($progressPath) && is_readable($progressPath)) {
        $size = @filesize($progressPath);
        if ($size !== false && $size > 0) {
            $fh = @fopen($progressPath, 'rb');
            if ($fh !== false) {
                $readBytes = 8192;
                if ($size > $readBytes) @fseek($fh, -$readBytes, SEEK_END);
                $tail = @fread($fh, $readBytes);
                @fclose($fh);
                if (is_string($tail) && $tail !== '') {
                    if (strpos($tail, 'Returning the chip to normal running mode') !== false) {
                        return 'Restarting bridge chip...';
                    }
                    $reads = substr_count($tail, 'Reading the chip');
                    if ($reads >= 2) {
                        return 'Reading bridge chip (pass 2 of 2)...';
                    }
                    if ($reads === 1) {
                        return 'Reading bridge chip (pass 1 of 2)...';
                    }
                    if (strpos($tail, 'Putting the bridge chip into update') !== false ||
                        strpos($tail, 'Update mode ready') !== false) {
                        return 'Connecting to bridge chip...';
                    }
                    if (strpos($tail, 'Pausing the miner') !== false) {
                        return 'Preparing bridge check...';
                    }
                }
            }
        }
    }
    if ($phase === 'starting') {
        return 'Preparing bridge check...';
    }
    return 'Checking bridge chip firmware...';
}

function bs_boot_read_json_safe($path) {
    if (!is_string($path) || $path === '' || is_link($path) || !is_file($path) || !is_readable($path)) {
        return null;
    }
    $raw = @file_get_contents($path);
    if (!is_string($raw) || $raw === '') return null;
    $decoded = @json_decode($raw, true);
    return is_array($decoded) ? $decoded : null;
}

function bs_boot_pid_is_firstboot($pid, $procRoot = '/proc') {
    $pidInt = (int)$pid;
    if ($pidInt <= 0) return false;
    $procDir = rtrim((string)$procRoot, '/') . '/' . $pidInt;
    if (!is_dir($procDir)) return false;
    $cmdlinePath = $procDir . '/cmdline';
    if (!is_file($cmdlinePath) || !is_readable($cmdlinePath)) {
        return false;
    }
    $raw = @file_get_contents($cmdlinePath);
    if (!is_string($raw) || $raw === '') return false;
    $cmdline = str_replace("\0", ' ', $raw);
    return strpos($cmdline, 'firmware-firstboot.py') !== false;
}

function bs_boot_pid_alive($pid) {
    return bs_boot_pid_is_firstboot($pid);
}

function bs_boot_check_state($opts = array()) {
    $statusPath = isset($opts['status_path']) ? $opts['status_path'] : '/run/blakestream-firmware/bkb-boot-check.json';
    $bootDonePath = isset($opts['boot_done_path']) ? $opts['boot_done_path'] : '/run/blakestream-firmware/bkb-boot-check.done';
    $progressPath = isset($opts['progress_path']) ? $opts['progress_path'] : '/run/blakestream-firmware/bkb-firmware-progress.log';
    $pendingPath = isset($opts['pending_path']) ? $opts['pending_path'] : '/var/lib/blakestream-firstboot/firmware-firstboot.pending';
    $swapPendingPath = isset($opts['swap_pending_path']) ? $opts['swap_pending_path'] : '/var/lib/blakestream-firstboot/hardware-swap.pending';
    $resultPath = isset($opts['result_path']) ? $opts['result_path'] : '/var/lib/blakestream-firstboot/result.json';
    $recoveryPath = isset($opts['recovery_path']) ? $opts['recovery_path'] : '/var/lib/blakestream-firstboot/firmware-recovery-required';
    $fwDir = isset($opts['fw_dir']) ? rtrim((string)$opts['fw_dir'], '/') : '/opt/scripta/firmware';
    $sunxiPath = isset($opts['sunxi_path']) ? $opts['sunxi_path'] : '/sys/class/sunxi_info/sys_info';
    $cpuinfoPath = isset($opts['cpuinfo_path']) ? $opts['cpuinfo_path'] : '/proc/cpuinfo';
    $uptimePath = isset($opts['uptime_path']) ? $opts['uptime_path'] : '/proc/uptime';
    $now = isset($opts['now']) ? (int)$opts['now'] : time();
    $earlyWindow = isset($opts['early_boot_window']) ? (int)$opts['early_boot_window'] : 150;
    $pidAliveFn = (isset($opts['pid_alive_fn']) && is_callable($opts['pid_alive_fn']))
        ? $opts['pid_alive_fn'] : 'bs_boot_pid_is_firstboot';

    $idle = array(
        'checking' => false,
        'reason' => null,
        'stage' => '',
        'elapsed' => 0,
    );

    // Never block login when a recovery hold requires operator sign-in.
    if (is_string($recoveryPath) && $recoveryPath !== '' && file_exists($recoveryPath)) {
        return $idle;
    }

    $uptime = bs_boot_read_uptime($uptimePath);

    // Primary signal: active boot-check status file with a live firstboot PID
    // and strictly valid, non-future start timestamps across every provided
    // clock source so malformed or future-dated records never block login.
    $active = bs_boot_read_json_safe($statusPath);
    if (is_array($active) && !empty($active['checking']) && isset($active['pid'])) {
        $pid = (int)$active['pid'];
        $tsInvalid = false;
        $uptimeElapsed = null;
        $wallElapsed = null;
        if (array_key_exists('started_uptime', $active)) {
            if (!is_numeric($active['started_uptime'])) {
                $tsInvalid = true;
            } else {
                $su = (float)$active['started_uptime'];
                if ($su < 0.0 || ($uptime !== null && $su > $uptime)) {
                    $tsInvalid = true;
                } elseif ($uptime !== null) {
                    $uptimeElapsed = max(0, (int)floor($uptime - $su));
                }
            }
        }
        if (array_key_exists('started_at', $active)) {
            if (!is_numeric($active['started_at'])) {
                $tsInvalid = true;
            } else {
                $sa = (int)$active['started_at'];
                if ($sa <= 0 || $sa > $now) {
                    $tsInvalid = true;
                } else {
                    $wallElapsed = max(0, $now - $sa);
                }
            }
        }
        $elapsed = !$tsInvalid ? ($uptimeElapsed !== null ? $uptimeElapsed : $wallElapsed) : null;
        if ($pid > 0 && $elapsed !== null && $elapsed >= 0 && $elapsed <= 180 && call_user_func($pidAliveFn, $pid)) {
            $reason = (isset($active['reason']) && $active['reason'] === 'hardware_swap')
                ? 'hardware_swap' : 'firstboot';
            $phase = (isset($active['phase']) && is_string($active['phase'])) ? $active['phase'] : '';
            return array(
                'checking' => true,
                'reason' => $reason,
                'stage' => bs_boot_stage_from_progress($progressPath, $phase),
                'elapsed' => $elapsed,
            );
        }
    }

    // Secondary signal: early-boot window before firmware-firstboot.py publishes status.
    // Keep elapsed=null until verification actually starts so the UI timer never
    // jumps backward when transitioning from uptime to verification elapsed seconds.
    if ($uptime !== null && $uptime < (float)$earlyWindow) {
        // Check the web-readable volatile completion marker FIRST so a completed
        // run (including a failed swap that retained root-only 0600 hardware-swap.pending)
        // never keeps operator sign-in blocked for the 150s early-boot window.
        $doneMeta = bs_boot_read_json_safe($bootDonePath);
        if (is_array($doneMeta) && isset($doneMeta['done']) && $doneMeta['done'] === true) {
            return $idle;
        }
        $hasSwapPending = is_string($swapPendingPath) && $swapPendingPath !== '' && !is_link($swapPendingPath) && is_file($swapPendingPath);
        if ($hasSwapPending) {
            return array(
                'checking' => true,
                'reason' => 'hardware_swap',
                'stage' => 'New miner hardware detected — preparing bridge check...',
                'elapsed' => null,
            );
        }
        $hasCustomMarkers = false;
        $hasEmergencyMarker = false;
        if ($fwDir !== '') {
            foreach (array('BRIDGE_GLOBAL_V1_READY', 'BRIDGE_GLOBAL_V11_READY', 'BRIDGE_MULTI_ALGO_V2_READY') as $m) {
                $mp = $fwDir . '/' . $m;
                $mst = @lstat($mp);
                if (is_array($mst)) {
                    $hasCustomMarkers = true;
                    if ((($mst['mode'] & 0170000) !== 0100000) || (int)$mst['size'] === 0) {
                        $hasEmergencyMarker = true;
                    }
                } elseif (is_link($mp)) {
                    $hasCustomMarkers = true;
                    $hasEmergencyMarker = true;
                }
            }
        }
        if ($hasEmergencyMarker) {
            return array(
                'checking' => true,
                'reason' => 'hardware_swap',
                'stage' => 'New miner hardware detected — preparing bridge check...',
                'elapsed' => null,
            );
        }
        $hasResult = is_string($resultPath) && $resultPath !== '' && !is_link($resultPath) && is_file($resultPath);
        $hasPending = is_string($pendingPath) && $pendingPath !== '' && !is_link($pendingPath) && is_file($pendingPath);
        if ($hasPending && !$hasResult) {
            return array(
                'checking' => true,
                'reason' => 'firstboot',
                'stage' => 'Preparing bridge firmware check...',
                'elapsed' => null,
            );
        }
        if ($hasResult) {
            $saved = bs_boot_read_json_safe($resultPath);
            $savedCid = (is_array($saved) && isset($saved['controller_id']))
                ? bs_boot_valid_hw_id($saved['controller_id']) : null;
            $currentCid = bs_boot_read_controller_id($sunxiPath, $cpuinfoPath);
            if (is_array($saved) && !empty($saved['recovery_required'])) {
                $retryReason = ((isset($saved['reason']) && $saved['reason'] === 'hardware_swap') ||
                    $currentCid === null || $savedCid === null || $savedCid !== $currentCid)
                    ? 'hardware_swap' : 'firstboot';
                return array(
                    'checking' => true,
                    'reason' => $retryReason,
                    'stage' => $retryReason === 'hardware_swap'
                        ? 'New miner hardware detected — preparing bridge check...'
                        : 'Preparing bridge firmware check...',
                    'elapsed' => null,
                );
            }
            $failedClosedWithoutId = (is_array($saved) && $currentCid === null && $savedCid === null &&
                !$hasCustomMarkers &&
                isset($saved['ok']) && $saved['ok'] === false &&
                isset($saved['reason']) && $saved['reason'] === 'firstboot' &&
                empty($saved['recovery_required']) && empty($saved['mixed_cleanup_error']) &&
                empty($saved['reset_failed']));
            $sameControllerFailed = (is_array($saved) && $currentCid !== null && $savedCid !== null &&
                $savedCid === $currentCid &&
                !(isset($saved['ok']) && $saved['ok'] === true) &&
                ((isset($saved['reason']) && $saved['reason'] === 'hardware_swap') ||
                 !empty($saved['mixed_cleanup_error']) || !empty($saved['reset_failed']) || $hasCustomMarkers));
            if (!is_array($saved) || $sameControllerFailed ||
                (!$failedClosedWithoutId && ($currentCid === null || $savedCid === null || $savedCid !== $currentCid))) {
                return array(
                    'checking' => true,
                    'reason' => 'hardware_swap',
                    'stage' => 'New miner hardware detected — preparing bridge check...',
                    'elapsed' => null,
                );
            }
        } elseif ($hasCustomMarkers) {
            return array(
                'checking' => true,
                'reason' => 'hardware_swap',
                'stage' => 'New miner hardware detected — preparing bridge check...',
                'elapsed' => null,
            );
        }
    }

    return $idle;
}

// Mirror firmware-firstboot.py --check-required so authenticated Dev Tools /
// Settings status agrees with the miner launcher guard on every hold condition
// (including durable result.json reset_failed, recovery_required, corrupt
// result, controller_id mismatch, and emergency 0-byte markers).
function bs_boot_reconcile_hold_state($opts = array()) {
    $resultPath = isset($opts['result_path']) ? $opts['result_path'] : '/var/lib/blakestream-firstboot/result.json';
    $pendingPath = isset($opts['pending_path']) ? $opts['pending_path'] : '/var/lib/blakestream-firstboot/firmware-firstboot.pending';
    $swapPendingPath = isset($opts['swap_pending_path']) ? $opts['swap_pending_path'] : '/var/lib/blakestream-firstboot/hardware-swap.pending';
    $recoveryPath = isset($opts['recovery_path']) ? $opts['recovery_path'] : '/var/lib/blakestream-firstboot/firmware-recovery-required';
    $emergencyPath = isset($opts['emergency_hold_path']) ? $opts['emergency_hold_path'] : '/run/blakestream-firmware/bkb-firmware-emergency-hold';
    $phasePath = isset($opts['phase_path']) ? $opts['phase_path'] : '/run/blakestream-firmware/bkb-firmware-phase';
    $activePath = isset($opts['active_path']) ? $opts['active_path'] : '/run/blakestream-firmware/bkb-firstboot-active';
    $bootDonePath = isset($opts['boot_done_path']) ? $opts['boot_done_path'] : '/run/blakestream-firmware/bkb-boot-check.done';
    $fwDir = isset($opts['fw_dir']) ? rtrim((string)$opts['fw_dir'], '/') : '/opt/scripta/firmware';
    $sunxiPath = isset($opts['sunxi_path']) ? $opts['sunxi_path'] : '/sys/class/sunxi_info/sys_info';
    $cpuinfoPath = isset($opts['cpuinfo_path']) ? $opts['cpuinfo_path'] : '/proc/cpuinfo';

    $recoveryRequired = is_string($recoveryPath) && $recoveryPath !== '' && (file_exists($recoveryPath) || is_link($recoveryPath));
    $emergencyHold = is_string($emergencyPath) && $emergencyPath !== '' && (file_exists($emergencyPath) || is_link($emergencyPath));
    if (!$emergencyHold && is_string($phasePath) && $phasePath !== '' && !is_link($phasePath) && is_file($phasePath) && is_readable($phasePath)) {
        $phaseRaw = @file_get_contents($phasePath);
        if (is_string($phaseRaw) && trim($phaseRaw) === 'hold-failed') {
            $emergencyHold = true;
        }
    }
    $firstbootActive = is_string($activePath) && $activePath !== '' && (file_exists($activePath) || is_link($activePath));
    $swapPending = is_string($swapPendingPath) && $swapPendingPath !== '' && (file_exists($swapPendingPath) || is_link($swapPendingPath));

    $hasCustomMarkers = false;
    $zeroByteMarker = false;
    if ($fwDir !== '') {
        foreach (array('BRIDGE_GLOBAL_V1_READY', 'BRIDGE_GLOBAL_V11_READY', 'BRIDGE_MULTI_ALGO_V2_READY') as $m) {
            $mp = $fwDir . '/' . $m;
            $mst = @lstat($mp);
            if (is_array($mst)) {
                $hasCustomMarkers = true;
                if ((($mst['mode'] & 0170000) !== 0100000) || (int)$mst['size'] === 0) {
                    $zeroByteMarker = true;
                }
            } elseif (is_link($mp)) {
                $hasCustomMarkers = true;
                $zeroByteMarker = true;
            }
        }
    }

    $resultHold = false;
    $reason = '';
    $resultExists = is_string($resultPath) && $resultPath !== '' && (file_exists($resultPath) || is_link($resultPath));
    if ($resultExists) {
        $saved = bs_boot_read_json_safe($resultPath);
        if (!is_array($saved)) {
            $resultHold = true;
            $reason = 'corrupt_result';
        } elseif (!empty($saved['recovery_required'])) {
            $resultHold = true;
            $reason = 'recovery_required';
        } elseif (!empty($saved['reset_failed'])) {
            $resultHold = true;
            $reason = 'reset_failed';
        } elseif (!empty($saved['mixed_cleanup_error'])) {
            $resultHold = true;
            $reason = 'mixed_cleanup_error';
        } else {
            $savedCid = isset($saved['controller_id']) ? bs_boot_valid_hw_id($saved['controller_id']) : null;
            $currentCid = bs_boot_read_controller_id($sunxiPath, $cpuinfoPath);
            if ($currentCid !== null && $savedCid !== null && $savedCid === $currentCid) {
                $okSaved = (isset($saved['ok']) && $saved['ok'] === true);
                $safeNonSwapFail = ((!isset($saved['reason']) || $saved['reason'] !== 'hardware_swap') && !$hasCustomMarkers);
                if (!$okSaved && !$safeNonSwapFail) {
                    $resultHold = true;
                    $reason = 'reconcile_required';
                }
            } elseif ($currentCid === null && $savedCid === null) {
                $bootDoneMeta = bs_boot_read_json_safe($bootDonePath);
                $bootVerifiedOk = (is_array($bootDoneMeta) &&
                    isset($bootDoneMeta['done']) && $bootDoneMeta['done'] === true &&
                    isset($bootDoneMeta['ok']) && $bootDoneMeta['ok'] === true);
                $okThisBoot = (isset($saved['ok']) && $saved['ok'] === true && $bootVerifiedOk);
                $failedClosedWithoutId = (isset($saved['ok']) && $saved['ok'] === false &&
                    isset($saved['reason']) && $saved['reason'] === 'firstboot' && !$hasCustomMarkers);
                if (!$okThisBoot && !$failedClosedWithoutId) {
                    $resultHold = true;
                    $reason = 'reconcile_required';
                }
            } else {
                $resultHold = true;
                $reason = 'hardware_swap';
            }
        }
    } else {
        $hasPending = is_string($pendingPath) && $pendingPath !== '' && (file_exists($pendingPath) || is_link($pendingPath));
        if ($hasPending) {
            $resultHold = true;
            $reason = 'firstboot_pending';
        } elseif ($hasCustomMarkers) {
            $resultHold = true;
            $reason = 'unverified_markers';
        }
    }

    if ($zeroByteMarker && $reason === '') {
        $reason = 'emergency_marker';
    }
    $verificationHold = ($swapPending || $emergencyHold || $firstbootActive || $zeroByteMarker || $resultHold);
    return array(
        'recovery_required' => $recoveryRequired,
        'emergency_hold' => $emergencyHold,
        'firstboot_active' => $firstbootActive,
        'swap_pending' => $swapPending,
        'zero_byte_marker' => $zeroByteMarker,
        'result_hold' => $resultHold,
        'verification_hold' => $verificationHold,
        'reason' => $reason,
    );
}
