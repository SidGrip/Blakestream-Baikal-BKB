<?php

function bs_pool_add_delta(&$totals, $previous, $sample) {
    if ($previous === null) return;
    for ($i = 1; $i <= 4; $i++) {
        $totals[$i - 1] += max(0, $sample[$i] - $previous[$i]);
    }
}

function bs_pool_sample_window($samples, $cutoff) {
    $first = null;
    $last = null;
    $count = 0;
    $totals = array(0, 0, 0, 0);
    foreach ($samples as $sample) {
        if (!isset($sample[0]) || $sample[0] < $cutoff) continue;
        if ($first === null) $first = $sample;
        bs_pool_add_delta($totals, $last, $sample);
        $last = $sample;
        $count++;
    }
    return array('first' => $first, 'last' => $last, 'count' => $count, 'positive' => $totals);
}

function bs_pool_history_window($pool, $cutoff, $version) {
    if ($version !== 2) {
        $samples = array();
        foreach (isset($pool['samples']) ? $pool['samples'] : array() as $row) {
            if (!isset($row['t']) || $row['t'] < $cutoff) continue;
            $samples[] = array($row['t'],
                isset($row['a']) ? $row['a'] : 0, isset($row['r']) ? $row['r'] : 0,
                isset($row['da']) ? $row['da'] : 0, isset($row['dr']) ? $row['dr'] : 0,
                isset($row['st']) ? $row['st'] : '', isset($row['best']) ? $row['best'] : 0);
        }
        return bs_pool_sample_window($samples, $cutoff);
    }

    $first = null;
    $last = null;
    $count = 0;
    $totals = array(0, 0, 0, 0);
    foreach (isset($pool['hours']) ? $pool['hours'] : array() as $hour) {
        if ($hour['start'] + 3600 <= $cutoff) continue;
        // Raw rows are stored as JSON text inside the file. Decode just the
        // partial hour at the cutoff, and reuse the saved deltas elsewhere.
        if ($hour['start'] < $cutoff) {
            $samples = json_decode($hour['samples'], true);
            if (!is_array($samples)) continue;
            $hour = bs_pool_sample_window($samples, $cutoff);
            if ($hour['count'] === 0) continue;
        }
        if ($first === null) $first = $hour['first'];
        bs_pool_add_delta($totals, $last, $hour['first']);
        for ($i = 0; $i < 4; $i++) $totals[$i] += $hour['positive'][$i];
        $last = $hour['last'];
        $count += $hour['count'];
    }
    return array('first' => $first, 'last' => $last, 'count' => $count, 'positive' => $totals);
}

function bs_pool_history_view($history, $hours, $cutoff) {
    $out = array();
    $version = isset($history['version']) ? $history['version'] : 0;
    if (isset($history['pools']) && is_array($history['pools'])) {
        foreach ($history['pools'] as $key => $pool) {
            $window = bs_pool_history_window($pool, $cutoff, $version);
            if (!$window['count']) continue;
            $first = $window['first'];
            $last = $window['last'];
            $out[] = array(
                'id' => $key,
                'name' => isset($pool['name']) ? $pool['name'] : $key,
                'category' => isset($pool['category']) ? $pool['category'] : '',
                'algo' => isset($pool['algo']) ? $pool['algo'] : '',
                'url' => isset($pool['url']) ? $pool['url'] : '',
                'window_hours' => $hours,
                'sample_count' => $window['count'],
                'accepted' => $window['positive'][0],
                'rejected' => $window['positive'][1],
                'diff_accepted' => $window['positive'][2],
                'diff_rejected' => $window['positive'][3],
                'last_status' => isset($last[5]) ? $last[5] : '',
                'last_best' => isset($last[6]) ? $last[6] : 0,
                'first_seen' => $first[0],
                'last_seen' => $last[0],
            );
        }
    }
    usort($out, function($a, $b) { return $b['accepted'] - $a['accepted']; });
    return array('pools' => $out, 'window_hours' => $hours,
        'updated' => isset($history['updated']) ? $history['updated'] : 0);
}
