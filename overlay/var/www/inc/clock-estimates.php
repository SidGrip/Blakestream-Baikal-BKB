<?php

function bs_clock_estimates_canonical_algo($value) {
    if (!is_string($value)) return null;
    $a = strtolower(trim($value));
    $map = array(
        'blake256r8' => 'blake256r8',
        'blakecoin' => 'blake256r8',
        'decred' => 'decred',
        'blake256r14' => 'decred',
        'sia' => 'sia',
        'lbry' => 'lbry',
        'pascal' => 'pascal',
    );
    return isset($map[$a]) ? $map[$a] : null;
}

function bs_clock_estimates_parse_file($path) {
    if (!is_string($path) || $path === '' || !is_file($path) || is_link($path)) return null;
    $raw = @file_get_contents($path, false, null, 0, 131073);
    if (!is_string($raw) || strlen($raw) > 131072) return null;
    $data = @json_decode($raw, true);
    if (!is_array($data) || !isset($data['version'], $data['entries']) ||
        (int)$data['version'] !== 1 || !is_array($data['entries'])) {
        return null;
    }
    $min_seconds = 3600;
    $stage_2w_seconds = 1209600;
    $stage_4w_seconds = 2419200;
    $min_accepted = 50;
    $updated = (isset($data['updated']) && is_numeric($data['updated'])) ? (int)$data['updated'] : 0;
    $flushed = (isset($data['flushed']) && is_numeric($data['flushed'])) ? (int)$data['flushed'] : 0;
    $revision = (isset($data['revision']) && is_numeric($data['revision']) && !is_bool($data['revision'])) ? max(0, (int)$data['revision']) : 0;
    $flushed_revision = (isset($data['flushed_revision']) && is_numeric($data['flushed_revision']) && !is_bool($data['flushed_revision'])) ? max(0, (int)$data['flushed_revision']) : 0;
    $entries = array();
    foreach ($data['entries'] as $entry) {
        if (!is_array($entry) || count($entries) >= 512) continue;
        if (!isset($entry['board'], $entry['algo'], $entry['clock_index'],
                   $entry['seconds'], $entry['accepted'], $entry['ghs'])) continue;
        if (is_bool($entry['board']) || is_bool($entry['clock_index']) ||
            !is_numeric($entry['board']) || !is_numeric($entry['clock_index'])) continue;
        $board = (int)$entry['board'];
        $idx = (int)$entry['clock_index'];
        $algo = bs_clock_estimates_canonical_algo($entry['algo']);
        if ($board < 0 || $board > 2 || $idx < 8 || $idx > 32 || $algo === null) continue;
        if (is_bool($entry['seconds']) || is_bool($entry['accepted']) || is_bool($entry['ghs']) ||
            !is_numeric($entry['seconds']) || !is_numeric($entry['accepted']) || !is_numeric($entry['ghs'])) continue;
        $seconds = (float)$entry['seconds'];
        $accepted = (int)$entry['accepted'];
        $ghs = (float)$entry['ghs'];
        $hw = (isset($entry['hw']) && is_numeric($entry['hw']) && !is_bool($entry['hw'])) ? max(0, (int)$entry['hw']) : 0;
        if (!is_finite($seconds) || $seconds < 0 || !is_finite($ghs) || $ghs < 0 || $accepted < 0) continue;
        $qualified = ($seconds >= $min_seconds && $accepted >= $min_accepted && $ghs > 0);
        $finalized = $qualified && (!empty($entry['finalized']) || $seconds >= $stage_4w_seconds);
        $stage = 'collecting';
        if ($qualified) {
            $stage = $finalized ? '4w' : ($seconds >= $stage_2w_seconds ? '2w' : '1h');
        }
        $key = $board . ':' . $algo . ':' . $idx;
        $entries[$key] = array(
            'board' => $board,
            'algo' => $algo,
            'clock_index' => $idx,
            'seconds' => round($seconds, 1),
            'accepted' => $accepted,
            'hw' => $hw,
            'ghs' => round($ghs, 2),
            'stage' => $stage,
            'qualified' => $qualified,
            'finalized' => $finalized,
            'updated' => (isset($entry['updated']) && is_numeric($entry['updated'])) ? (int)$entry['updated'] : $updated,
        );
    }
    return array(
        'version' => 1,
        'revision' => $revision,
        'flushed_revision' => $flushed_revision,
        'updated' => $updated,
        'flushed' => $flushed,
        'min_seconds' => $min_seconds,
        'min_accepted' => $min_accepted,
        'entries' => (object)$entries,
    );
}

function bs_clock_estimates_read($live_path = '/run/blakestream/clock-estimates-live.json',
                                 $sd_path = '/opt/scripta/var/clock-estimates.json') {
    $live = bs_clock_estimates_parse_file($live_path);
    $sd = bs_clock_estimates_parse_file($sd_path);
    if ($live !== null && $sd === null) {
        return $live;
    }
    if ($live !== null && $sd !== null) {
        $live_rev = isset($live['revision']) ? (int)$live['revision'] : 0;
        $sd_rev = isset($sd['revision']) ? (int)$sd['revision'] : 0;
        if ($live_rev !== $sd_rev) {
            return ($live_rev > $sd_rev) ? $live : $sd;
        }
        if ($live_rev > 0 || $live['updated'] >= $sd['updated']) {
            return $live;
        }
        return $sd;
    }
    if ($sd !== null) {
        return $sd;
    }
    return array(
        'version' => 1,
        'revision' => 0,
        'flushed_revision' => 0,
        'updated' => 0,
        'flushed' => 0,
        'min_seconds' => 3600,
        'min_accepted' => 50,
        'entries' => (object)array(),
    );
}

function bs_clock_estimates_entry_valid($e) {
    if (!is_array($e) || empty($e['qualified']) || !isset($e['ghs'], $e['seconds'])) return false;
    $ghs = (float)$e['ghs'];
    $seconds = (float)$e['seconds'];
    return is_finite($ghs) && $ghs > 0 && is_finite($seconds) && $seconds >= 3600.0;
}

function bs_clock_estimates_personal($clock_estimates, $board, $algo, $stat) {
    if (!is_array($clock_estimates) || !isset($clock_estimates['entries'])) return null;
    if (!is_array($stat) || empty($stat['CommandVerified'])) return null;
    if (is_bool($board) || !is_numeric($board)) return null;
    $board = (int)$board;
    if ($board < 0 || $board > 2) return null;
    $canonical = bs_clock_estimates_canonical_algo($algo);
    if ($canonical === null) return null;
    $sent = isset($stat['SentClockIndex']) ? $stat['SentClockIndex'] : null;
    $idx = null;
    if (!is_bool($sent) && is_numeric($sent) && (int)$sent == $sent) {
        $cand = (int)$sent;
        if ($cand >= 8 && $cand <= 32) $idx = $cand;
    }
    if ($idx === null && empty($stat['ExperimentalClock'])) {
        $clock = isset($stat['Clock']) && is_numeric($stat['Clock']) ? (int)$stat['Clock'] : 0;
        $req = isset($stat['RequestedClock']) && is_numeric($stat['RequestedClock']) ? (int)$stat['RequestedClock'] : 0;
        if ($clock === 400 || $req === 400) $idx = 30;
    }
    if ($idx === null) return null;
    $entries = is_object($clock_estimates['entries'])
        ? get_object_vars($clock_estimates['entries'])
        : (is_array($clock_estimates['entries']) ? $clock_estimates['entries'] : array());
    $key = $board . ':' . $canonical . ':' . $idx;
    if (isset($entries[$key]) && bs_clock_estimates_entry_valid($entries[$key])) {
        $e = $entries[$key];
        return array(
            'ghs' => (float)$e['ghs'],
            'seconds' => (float)$e['seconds'],
            'accepted' => isset($e['accepted']) ? (int)$e['accepted'] : 0,
            'stage' => isset($e['stage']) ? $e['stage'] : '1h',
            'finalized' => !empty($e['finalized']),
            'source' => 'Your history',
        );
    }
    $w_sum = 0.0;
    $sec_sum = 0.0;
    $acc_sum = 0;
    $stage_rank = array('1h' => 1, '2w' => 2, '4w' => 3);
    $blend_stage = null;
    $all_finalized = true;
    $sib_count = 0;
    for ($b = 0; $b <= 2; $b++) {
        if ($b === $board) continue;
        $skey = $b . ':' . $canonical . ':' . $idx;
        if (!isset($entries[$skey]) || !bs_clock_estimates_entry_valid($entries[$skey])) continue;
        $se = $entries[$skey];
        $sec = (float)$se['seconds'];
        $w_sum += (float)$se['ghs'] * $sec;
        $sec_sum += $sec;
        $acc_sum += isset($se['accepted']) ? (int)$se['accepted'] : 0;
        $st = (isset($se['stage']) && isset($stage_rank[$se['stage']])) ? $se['stage'] : '1h';
        if ($blend_stage === null || $stage_rank[$st] < $stage_rank[$blend_stage]) {
            $blend_stage = $st;
        }
        if (empty($se['finalized'])) $all_finalized = false;
        $sib_count++;
    }
    if ($sec_sum > 0 && $w_sum > 0 && $sib_count > 0) {
        if ($blend_stage === null) $blend_stage = '1h';
        if ($blend_stage === '4w' && !$all_finalized) $blend_stage = '2w';
        return array(
            'ghs' => round($w_sum / $sec_sum, 2),
            'seconds' => $sec_sum,
            'accepted' => $acc_sum,
            'stage' => $blend_stage,
            'finalized' => $all_finalized,
            'sibling' => true,
            'source' => 'Sibling history',
        );
    }
    return null;
}
