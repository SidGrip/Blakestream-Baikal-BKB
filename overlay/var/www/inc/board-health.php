<?php

function bs_board_health_snapshot($devs, $normalized = false,
    $fan_path = '/run/blakestream-control/fan-control-state.json', $now = null) {
    $rows = array();
    $now = $now === null ? time() : $now;
    $devs = isset($devs['DEVS']) && is_array($devs['DEVS']) ? $devs['DEVS'] : array();
    $fan_state = $devs ? @json_decode(@file_get_contents($fan_path), true) : null;
    $fan = isset($fan_state['fan']) ? (int)$fan_state['fan'] : null;
    $mhs5s = $normalized ? 'MHS5s' : 'MHS 5s';
    $mhsav = $normalized ? 'MHSav' : 'MHS av';
    $hw = $normalized ? 'HardwareErrors' : 'Hardware Errors';
    $share = $normalized ? 'LastShareTime' : 'Last Share Time';
    foreach ($devs as $dev) {
        if (!isset($dev['ASC'])) continue;
        $last_share = isset($dev[$share]) ? (int)$dev[$share] : 0;
        $rows[] = array(
            'id' => (int)$dev['ASC'],
            'enabled' => (isset($dev['Enabled']) && $dev['Enabled'] === 'Y'),
            'status' => isset($dev['Status']) ? $dev['Status'] : '',
            'temp' => isset($dev['Temperature']) ? (float)$dev['Temperature'] : 0,
            'mhs5s' => isset($dev[$mhs5s]) ? (float)$dev[$mhs5s] : 0,
            'mhsav' => isset($dev[$mhsav]) ? (float)$dev[$mhsav] : 0,
            'accepted' => isset($dev['Accepted']) ? (int)$dev['Accepted'] : 0,
            'rejected' => isset($dev['Rejected']) ? (int)$dev['Rejected'] : 0,
            'hw' => isset($dev[$hw]) ? (int)$dev[$hw] : 0,
            'last_share_age' => $last_share ? max(0, $now - $last_share) : -1,
            'fan' => $fan,
        );
    }
    return array('ok' => !empty($rows), 'boards' => $rows, 'generated_at' => $now);
}
