<?php

require_once(__DIR__ . '/../overlay/var/www/inc/dev-activity.php');
require_once(__DIR__ . '/../overlay/var/www/inc/firmware-identity.php');

function fail_test($message) {
    fwrite(STDERR, "FAIL: " . $message . "\n");
    exit(1);
}

function expect($cond, $msg) {
    if (!$cond) fail_test($msg);
}

function grid_csv($base) {
    $cells = array();
    for ($i = 0; $i < 64; $i++) $cells[] = (string) ($base + $i);
    return implode(',', $cells);
}

function matrix_grid($base) {
    $grid = array();
    for ($u = 0; $u < 4; $u++) {
        $grid[$u] = array();
        for ($c = 0; $c < 16; $c++) $grid[$u][$c] = $base + ($u * 16) + $c;
    }
    return $grid;
}

function wire_row($board) {
    return array(
        'ID' => 'BKLU' . $board,
        'DiagBoard' => $board,
        'Chip Count' => 64,
        'StartupSuccessCount' => 56 + $board,
        'AsicVersion' => 1,
        'DiagInfoValid' => 1,
        'DiagLastInfoOk' => 1,
        'DiagLastResultOk' => 0,
        'LocalNoncesRaw' => grid_csv($board),
        'LocalErrorsRaw' => implode(',', array_fill(0, 64, '0')),
        'DiagInvalidId' => 7,
        'DiagInvalidWorkIdx' => 8,
        'DiagReplyMismatch' => 4,
        'DiagUsbTxErrors' => 9,
        'DiagUsbRxErrors' => 10,
        'DiagUptimeUs' => 11,
        'DiagPid' => 123,
        'DiagStartUnix' => 1790640000,
        'DiagSnapMonoUs' => 60000000 + $board,
        'DiagStatEpoch' => 2,
        'DiagRouteEpoch' => 3,
        'DiagEnableEpoch' => 4,
        'RequestedClock' => 400,
        'CommandVerified' => false,
        'AttemptedClockCode' => 30,
        'SentClockIndex' => 30,
        'BridgeStatusEcho' => 400,
        'BridgeStatusEchoCode' => 30,
        'DiagTraceEnabled' => 1,
        'DiagTraceLive' => 100 + $board,
        'DiagTraceUsed' => 68000 + (680 * $board),
        'DiagTraceCapacity' => 2097120,
        'DiagTraceOverwritten' => 0,
        'DiagTraceDropped' => 0,
        'DiagTraceRecorded' => 100 + $board,
        'Password' => 'SENTINEL-PASSWORD-bkb',
        'User' => 'SENTINEL-USER-bkb',
        'Worker' => 'SENTINEL-WORKER-bkb',
    );
}

expect(dev_activity_nonneg(0) === '0', 'explicit int 0 must stay 0');
expect(dev_activity_nonneg('0') === '0', 'explicit string 0 must stay 0');
expect(dev_activity_nonneg(null) === null, 'null counter stays null');
expect(dev_activity_nonneg(1.5) === null, 'float rejected');
expect(dev_activity_nonneg(-1) === null, 'negative rejected');
expect(dev_activity_nonneg('01') === null, 'leading zero rejected');
expect(dev_activity_nonneg(true) === null, 'bool rejected by nonneg');

$decoded = dev_activity_decode_json('{"big":18446744073709551615,"mid":2147483648,"frac":1.5}', 8);
expect(is_array($decoded), 'bigint json decoded');
expect(is_string($decoded['big']) && $decoded['big'] === '18446744073709551615', 'uint64 max stays a decimal string');
expect(!is_float($decoded['big']) && !is_float($decoded['mid']), 'bigint decode must not produce floats');
expect(dev_activity_nonneg($decoded['big']) === '18446744073709551615', 'uint64 max accepted');
expect(dev_activity_nonneg($decoded['mid']) === '2147483648', 'above int32 accepted');
expect(dev_activity_nonneg($decoded['frac']) === null, 'decoded fraction rejected');

$deep = array('v' => 1);
$node = &$deep;
for ($i = 0; $i < 20; $i++) {
    $node['n'] = array();
    $node = &$node['n'];
}
expect(dev_activity_decode_json(json_encode($deep), 16) === null, 'over-deep json rejected');
unset($node);

$wire_raw = json_encode(array('STATS' => array(wire_row(0), wire_row(1), wire_row(2))));
$wire = dev_activity_parse_stats(dev_activity_decode_json($wire_raw, 512));
expect($wire['boards'][2]['nonce'][3][15] === '65', 'LocalNoncesRaw board 2 last cell');
expect($wire['boards'][2]['error'][0][0] === '0', 'explicit grid zero stays 0');
expect($wire['boards'][2]['usb']['tx_error'] === '9', 'DiagUsbTxErrors');
expect($wire['boards'][2]['usb']['rx_error'] === '10', 'DiagUsbRxErrors');
expect($wire['boards'][2]['discard']['reply_mismatch'] === '4', 'DiagReplyMismatch');
expect($wire['boards'][2]['timing']['uptime_us'] === '11', 'DiagUptimeUs');
expect($wire['boards'][2]['last_info_ok'] === 1, 'DiagLastInfoOk 1');
expect($wire['boards'][0]['last_result_ok'] === 0, 'DiagLastResultOk 0 stays 0');
expect($wire['trace']['enabled'] === true, 'DiagTraceEnabled 1 is on');
expect($wire['trace']['recorded'] === '102', 'latest trace row wins when counts increase');
expect($wire['trace']['live'] === '102', 'latest live count kept');
expect($wire['boards'][2]['asic_count'] === '64', 'chip count');
expect($wire['boards'][2]['asic_count_r'] === '58', 'startup success');
expect($wire['boards'][2]['attempted_clock_index'] === '30', 'attempted clock_index');
expect($wire['boards'][2]['last_ack'] === '30', 'last ack from SentClockIndex');
expect($wire['boards'][2]['command_verified'] === false, 'CommandVerified false');
$wire_json = json_encode($wire);
expect(strpos($wire_json, 'SENTINEL-PASSWORD-bkb') === false, 'password absent');
expect(strpos($wire_json, 'SENTINEL-USER-bkb') === false, 'user absent');
expect(strpos($wire_json, 'SENTINEL-WORKER-bkb') === false, 'worker absent');
expect(!array_key_exists('ready', $wire['trace']), 'trace has no ready field');

$empty_grid = wire_row(0);
$empty_grid['LocalNoncesRaw'] = '';
$empty_parsed = dev_activity_parse_board_fields($empty_grid);
expect($empty_parsed['nonce'] === null, 'empty LocalNoncesRaw is unavailable');

$short = wire_row(0);
$short['LocalNoncesRaw'] = '1,2,3';
expect(dev_activity_parse_board_fields($short)['nonce'] === null, 'short grid is null');

$bad_cell = implode(',', array_fill(0, 63, '0')) . ',x';
$bad = wire_row(0);
$bad['LocalNoncesRaw'] = $bad_cell;
expect(dev_activity_parse_board_fields($bad)['nonce'] === null, 'one bad cell nulls the grid');

$matrix = wire_row(0);
$matrix['LocalNoncesRaw'] = matrix_grid(2);
$matrix_parsed = dev_activity_parse_board_fields($matrix);
expect($matrix_parsed['nonce'][3][15] === '65', '4x16 grid parses');

$conflict = wire_row(0);
$conflict['NonceGrid'] = grid_csv(10);
expect(dev_activity_parse_board_fields($conflict)['nonce'] === null, 'LocalNoncesRaw conflict has no fallback');

$alias = wire_row(0);
$alias['AsicCountR'] = 3;
$alias['asic_count_r'] = 4;
expect(dev_activity_parse_board_fields($alias)['asic_count_r'] === null, 'alias conflict is null');

$invalid_info = wire_row(0);
$invalid_info['DiagInfoValid'] = 0;
$invalid_info['Chip Count'] = 64;
$invalid_info['StartupSuccessCount'] = 64;
$invalid_info['AsicVersion'] = 3;
$invalid_info['BridgeStatusEcho'] = 400;
$invalid_info['BridgeStatusEchoCode'] = 20;
$invalid_parsed = dev_activity_parse_board_fields($invalid_info);
expect($invalid_parsed['asic_count'] === null, 'info_valid 0 nulls chip count');
expect($invalid_parsed['asic_count_r'] === null, 'info_valid 0 nulls startup success');
expect($invalid_parsed['asic_ver'] === null, 'info_valid 0 nulls asic version');
expect($invalid_parsed['bridge_status_echo'] === null, 'info_valid 0 nulls echo');
expect($invalid_parsed['bridge_status_echo_code'] === null, 'info_valid 0 nulls echo code');
expect($invalid_parsed['requested_clock'] === '400', 'requested clock is not gated by info_valid');

$zero_info = array(
    'DiagInfoValid' => 1,
    'StartupSuccessCount' => 0,
    'BridgeStatusEchoCode' => 0,
    'Chip Count' => 0,
);
$zero_parsed = dev_activity_parse_board_fields($zero_info);
expect($zero_parsed['asic_count_r'] === '0', 'info_valid 1 keeps startup success 0');
expect($zero_parsed['bridge_status_echo_code'] === '0', 'info_valid 1 keeps echo code 0');
expect($zero_parsed['asic_count'] === '0', 'info_valid 1 keeps chip count 0');

$clocks = array(
    'AttemptedClockCode' => 31,
    'SentClockIndex' => 30,
    'BridgeStatusEchoCode' => 22,
    'DiagInfoValid' => 1,
);
$clock_parsed = dev_activity_parse_board_fields($clocks);
expect($clock_parsed['attempted_clock_index'] === '31', 'attempted clock_index is not the ack');
expect($clock_parsed['last_ack'] === '30', 'last ack is SentClockIndex');
expect($clock_parsed['bridge_status_echo_code'] === '22', 'echo is not last ack');

$unset_ack = array('SentClockIndex' => 0, 'BridgeStatusEchoCode' => 22, 'DiagInfoValid' => 1);
$unset_parsed = dev_activity_parse_board_fields($unset_ack);
expect($unset_parsed['last_ack'] === null, 'SentClockIndex 0 is not an ack');
expect($unset_parsed['bridge_status_echo_code'] === '22', 'echo is not copied into last ack');

$acked_blocks = array('AckedClockCode' => 0, 'SentClockIndex' => 30);
expect(dev_activity_parse_board_fields($acked_blocks)['last_ack'] === null, 'present unusable AckedClockCode does not fall back');

$attempt_unset = array('AttemptedClockCode' => -1, 'SentClockIndex' => 30);
expect(dev_activity_parse_board_fields($attempt_unset)['attempted_clock_index'] === null, 'attempted -1 is unavailable');
expect(dev_activity_parse_board_fields($attempt_unset)['last_ack'] === '30', 'ack still comes from SentClockIndex');

expect(dev_activity_parse_board_fields(array('CommandVerified' => false))['command_verified'] === false, 'false stays false');
expect(dev_activity_parse_board_fields(array('CommandVerified' => true))['command_verified'] === true, 'true stays true');
expect(dev_activity_parse_board_fields(array('StartupSuccessCount' => 1))['command_verified'] === null, 'missing CommandVerified stays null');
expect(dev_activity_parse_board_fields(array('CommandVerified' => 0))['command_verified'] === null, '0 is not a bool');
expect(dev_activity_parse_board_fields(array('CommandVerified' => 1))['command_verified'] === null, '1 is not a bool');
expect(dev_activity_parse_board_fields(array('AppliedClockValid' => true, 'StartupSuccessCount' => 1))['command_verified'] === null, 'AppliedClockValid is not CommandVerified');
expect(dev_activity_parse_board_fields(array('Requested Clock' => 250, 'StartupSuccessCount' => 1))['requested_clock'] === null, 'prose clock name is not RequestedClock');

expect(dev_activity_parse_board_fields(array('DiagTraceEnabled' => 0, 'DiagSnapMonoUs' => 1))['last_info_ok'] === null, 'missing last info stays null');
$trace_off = dev_activity_parse_stats(array('STATS' => array(array(
    'ID' => 'BKLU0', 'DiagBoard' => 0, 'DiagTraceEnabled' => 0, 'DiagSnapMonoUs' => 5,
    'DiagTraceLive' => 0, 'DiagTraceRecorded' => 0,
))));
expect($trace_off['trace']['enabled'] === false, 'DiagTraceEnabled 0 is off');
expect($trace_off['trace']['recorded'] === '0', 'trace recorded 0 stays 0');
$trace_absent = dev_activity_parse_stats(array('STATS' => array(array('ID' => 'BKLU0', 'StartupSuccessCount' => 1))));
expect($trace_absent['trace']['enabled'] === null, 'absent trace enabled stays null');

$same_snap = dev_activity_parse_stats(array('STATS' => array(
    array('ID' => 'BKLU0', 'DiagBoard' => 0, 'DiagSnapMonoUs' => 5, 'DiagTraceEnabled' => 1, 'DiagTraceRecorded' => 1, 'DiagTraceLive' => 1),
    array('ID' => 'BKLU1', 'DiagBoard' => 1, 'DiagSnapMonoUs' => 5, 'DiagTraceEnabled' => 1, 'DiagTraceRecorded' => 2, 'DiagTraceLive' => 1),
)));
expect($same_snap['trace']['recorded'] === null, 'same snap disagreement is unavailable');
expect($same_snap['trace']['enabled'] === null, 'same snap disagreement nulls the whole tuple');
expect($same_snap['trace']['live'] === null, 'same snap disagreement does not keep a partial');

$skip_snap = dev_activity_parse_stats(array('STATS' => array(
    array('ID' => 'BKLU0', 'DiagBoard' => 0, 'DiagTraceEnabled' => 1, 'DiagTraceRecorded' => 1),
    array('ID' => 'BKLU1', 'DiagBoard' => 1, 'DiagSnapMonoUs' => 50, 'DiagTraceEnabled' => 1, 'DiagTraceRecorded' => 7, 'DiagTraceLive' => 7),
)));
expect($skip_snap['trace']['recorded'] === '7', 'row without snap is ignored');

$mapped = dev_activity_parse_stats(array('STATS' => array(
    array('ID' => 'BKLU0', 'DiagBoard' => 2, 'StartupSuccessCount' => 9),
)));
expect($mapped['boards'][2]['present'] === true && $mapped['boards'][2]['asic_count_r'] === '9', 'DiagBoard wins over BKLU id');
expect($mapped['boards'][0]['present'] === false, 'BKLU0 is not used when DiagBoard disagrees');
expect(count($mapped['boards']) === 3, 'three boards');

$bad_board = dev_activity_parse_stats(array('STATS' => array(
    array('ID' => 'BKLU0', 'DiagBoard' => 5, 'StartupSuccessCount' => 9),
)));
expect($bad_board['boards'][0]['present'] === false, 'out of range DiagBoard does not fall back');
expect($bad_board['extension'] === true, 'DiagBoard still marks the extension');

$export_bad = dev_activity_parse_stats(array('STATS' => array(array(
    'ID' => 'BKLU0', 'DiagSnapMonoUs' => 9, 'DiagTraceEnabled' => 1, 'DiagTraceRecorded' => 1,
    'DiagTraceExport' => '/etc/passwd',
))));
expect($export_bad['trace']['export'] === null, 'unexpected export path is not surfaced');
$export_ok = dev_activity_parse_stats(array('STATS' => array(array(
    'ID' => 'BKLU0', 'DiagSnapMonoUs' => 9, 'DiagTraceEnabled' => 1, 'DiagTraceRecorded' => 1,
    'DiagTraceExport' => '/tmp/bkb-diag-trace.bin',
))));
expect($export_ok['trace']['export'] === '/tmp/bkb-diag-trace.bin', 'allowlisted export path is kept');

$legacy = dev_activity_build(array('STATS' => array(array(
    'ID' => 'BKLU0', 'Chip Count' => 64, 'RequestedClock' => 400, 'CommandVerified' => true,
))), null, 'csrf', null);
expect($legacy['support'] === 'legacy' && $legacy['ok'] === true && $legacy['error'] === null, 'old clock keys are legacy');
expect(count($legacy['boards']) === 3, 'legacy still emits 3 boards');

$live_only = dev_activity_build(array('STATS' => array(array(
    'ID' => 'BKLU0', 'DiagBoard' => 0, 'LocalNoncesRaw' => grid_csv(0), 'DiagInvalidId' => 9,
))), null, 'csrf', null);
expect($live_only['support'] === 'ok', 'LocalNoncesRaw marks support ok');
expect($live_only['trace_api'] === true, 'trace api is available');

$collector = dev_activity_parse_collector(array(
    'v' => 1,
    'updated' => 50,
    'boards' => array(array(
        'id' => 0,
        'sample' => array(
            'a' => 'POOL-ACCEPTED-SENTINEL',
            'pool' => 'POOL-URL-SENTINEL',
            'wk' => 'WORKER-SENTINEL',
            'ac' => 64,
            'sc' => 0,
            'cv' => 0,
            'diag' => array('invalid_id' => 4),
            'LocalNoncesRaw' => grid_csv(3),
        ),
    )),
));
expect(is_array($collector), 'collector v1 parses');
expect($collector['boards'][0]['discard']['invalid_id'] === '4', 'collector discard parsed');
expect($collector['boards'][0]['nonce'] === null, 'collector grid is not activity data');
expect($collector['boards'][0]['epoch']['pid'] === null, 'collector epoch is not activity data');
expect($collector['boards'][0]['last_ack'] === null, 'collector sent code 0 does not fill last ack');
expect($collector['boards'][0]['command_verified'] === false, 'collector cv 0 is a real false');
expect(dev_activity_parse_collector(array('v' => '1', 'boards' => array())) === null, 'string schema version ignored');

$gap = dev_activity_build(array('STATS' => array(array(
    'ID' => 'BKLU0', 'DiagBoard' => 0, 'StartupSuccessCount' => 1,
))), $collector, 'csrf', null);
expect($gap['boards'][0]['discard']['invalid_id'] === null, 'collector does not backfill results');
expect($gap['boards'][0]['asic_count'] === null, 'collector does not backfill chip count');
expect($gap['boards'][0]['command_verified'] === null, 'collector does not backfill command verified');
expect($gap['boards'][0]['requested_clock'] === null, 'collector does not backfill clock');
expect($gap['sources']['collector'] === true && $gap['sources']['collector_at'] === 50, 'collector is freshness metadata only');
$gap_json = json_encode($gap);
expect(strpos($gap_json, 'POOL-ACCEPTED-SENTINEL') === false, 'pool accepted sentinel absent');
expect(strpos($gap_json, 'POOL-URL-SENTINEL') === false, 'pool url sentinel absent');

$kept = dev_activity_build(array('STATS' => array(array(
    'ID' => 'BKLU0', 'DiagBoard' => 0, 'StartupSuccessCount' => 1, 'DiagInvalidId' => 9,
    'LocalNoncesRaw' => grid_csv(1),
    'CommandVerified' => true,
    'DiagPid' => 5, 'DiagStartUnix' => 6, 'DiagStatEpoch' => 1, 'DiagRouteEpoch' => 1, 'DiagEnableEpoch' => 1,
))), $collector, 'csrf', null);
expect($kept['boards'][0]['discard']['invalid_id'] === '9', 'live discard beats collector');
expect($kept['boards'][0]['nonce'][0][0] === '1', 'collector grid does not override live');
expect($kept['boards'][0]['command_verified'] === true, 'live CommandVerified beats collector bit');
expect($kept['boards'][0]['epoch']['pid'] === '5', 'collector does not supply epoch');

$blocked = dev_activity_build(array('STATS' => array(array(
    'ID' => 'BKLU0', 'DiagBoard' => 0, 'DiagInfoValid' => 0, 'Chip Count' => 0, 'StartupSuccessCount' => 1,
))), $collector, 'csrf', null);
expect($blocked['boards'][0]['asic_count'] === null, 'info_valid 0 stays null without collector backfill');

$down = dev_activity_build(null, $collector, 'csrf', 'sgminer api unreachable');
expect($down['ok'] === false && $down['support'] === 'unreachable', 'unreachable support');
expect($down['sources']['collector'] === false, 'unreachable does not apply collector');
expect($down['boards'][0]['discard']['invalid_id'] === null, 'unreachable does not show stale discard');
expect($down['boards'][0]['present'] === false, 'unreachable boards are absent');

$big_raw = '{"STATS":[{"ID":"BKLU1","DiagBoard":1,"DiagSnapMonoUs":10,"DiagTraceEnabled":1,"DiagTraceRecorded":18446744073709551615,"DiagTraceLive":2147483648,"DiagUsbTxErrors":2147483648}]}';
$big = dev_activity_parse_stats(dev_activity_decode_json($big_raw, 512));
expect($big['trace']['recorded'] === '18446744073709551615', 'live uint64 trace counter stays decimal');
expect($big['trace']['live'] === '2147483648', 'live counter above int32 stays decimal');
expect($big['boards'][1]['usb']['tx_error'] === '2147483648', 'usb counter above int32 stays decimal');

$tok = dev_activity_csrf_mint();
expect(is_string($tok) && preg_match('/^[0-9a-f]{64}$/', $tok) === 1, 'csrf token is 64 hex chars');
expect(dev_activity_csrf_accept($tok, $tok) === true, 'matching csrf accepted');
expect(dev_activity_csrf_accept($tok, str_repeat('ab', 32)) === false, 'wrong csrf rejected');
$get = dev_activity_parse_mutation('GET', '', 0, $tok);
expect($get['ok'] === false && $get['status'] === 405, 'GET mutation rejected');
$extra = dev_activity_parse_mutation('POST', json_encode(array('csrf' => $tok, 'op' => 'enable', 'path' => '/tmp/x')), 80, $tok);
expect($extra['ok'] === false && $extra['status'] === 400, 'extra path key rejected');
$bad_op = dev_activity_parse_mutation('POST', json_encode(array('csrf' => $tok, 'op' => 'enable-now')), 80, $tok);
expect($bad_op['ok'] === false && $bad_op['status'] === 400, 'bad op rejected');
$bad_tok = dev_activity_parse_mutation('POST', json_encode(array('csrf' => str_repeat('a', 64), 'op' => 'enable')), 90, $tok);
expect($bad_tok['ok'] === false && $bad_tok['status'] === 403, 'bad token rejected');
$good = dev_activity_parse_mutation('POST', json_encode(array('op' => 'clear', 'csrf' => $tok)), 90, $tok);
expect($good['ok'] === true && $good['op'] === 'clear', 'strict csrf and op accepted');

$spec = dev_activity_trace_spec('enable');
expect(is_array($spec) && $spec['command'] === 'bkbtrace' && $spec['parameter'] === 'on', 'enable maps to constrained trace on');
expect(dev_activity_trace_spec('disable')['parameter'] === 'off', 'disable maps to constrained trace off');
expect(dev_activity_trace_spec('clear')['parameter'] === 'clear', 'clear maps to constrained trace clear');
expect(dev_activity_trace_spec('export')['parameter'] === 'export', 'export maps to constrained trace export');
expect(dev_activity_trace_spec('download') === null, 'download is not an API mutation');
expect(dev_activity_mutation_kind('download') === 'file', 'download is a file op');
expect(dev_activity_read_command() === 'stats', 'read command is stats');
expect(dev_activity_sgminer_allowed('stats', '') === true, 'stats allowed');
foreach (array('on', 'off', 'clear', 'export') as $trace_op) {
    expect(dev_activity_sgminer_allowed('bkbtrace', $trace_op) === true, 'exact trace op allowed: ' . $trace_op);
}
foreach (array('', 'enable', 'on,extra', 'on ', "on\n", '0,diag-trace,on') as $trace_op) {
    expect(dev_activity_sgminer_allowed('bkbtrace', $trace_op) === false, 'non-canonical trace op rejected');
}
expect(dev_activity_sgminer_allowed('ascset', '0,diag-trace,on') === false, 'generic trace ascset rejected');
expect(dev_activity_sgminer_allowed('ascset', '0,fan,80') === false, 'fan rejected');
expect(dev_activity_sgminer_allowed('ascset', '0,reapply-clock,400') === false, 'reapply-clock rejected');
expect(dev_activity_sgminer_allowed('ascidentify', '0') === false, 'ascidentify rejected');

expect(dev_activity_export_paths() === array('/run/blakestream/bkb-diag-trace.bin', '/tmp/bkb-diag-trace.bin'), 'only two export paths');
expect(dev_activity_export_path_for_run_dir(true) === '/run/blakestream/bkb-diag-trace.bin', 'real run dir selects /run');
expect(dev_activity_export_path_for_run_dir(false) === '/tmp/bkb-diag-trace.bin', 'missing run dir selects /tmp');
expect(dev_activity_collector_candidates_for(true) === array('/run/blakestream/bkb-diagnostics-latest.json'), 'collector path');
expect(dev_activity_collector_candidates_for(false) === array(), 'no collector outside a real run dir');
expect(dev_activity_path_allowed('/tmp/../tmp/bkb-diag-trace.bin', array('/tmp/../tmp/bkb-diag-trace.bin')) === false, 'traversal rejected');
expect(dev_activity_open_export('/tmp/not-the-trace.bin', dev_activity_export_paths(), 100)['error'] === 'rejected', 'non-allowlisted path rejected');

$tmp = sys_get_temp_dir() . '/bkb-ui-export-' . getmypid() . '-' . mt_rand();
expect(mkdir($tmp), 'temp dir');
function dev_activity_test_rm($dir) {
    $list = @scandir($dir);
    if (!is_array($list)) return;
    foreach ($list as $name) {
        if ($name === '.' || $name === '..') continue;
        $path = $dir . '/' . $name;
        if (is_link($path) || is_file($path)) @unlink($path);
        elseif (is_dir($path)) dev_activity_test_rm($path);
    }
    @rmdir($dir);
}
register_shutdown_function(function () use (&$tmp) {
    if (is_string($tmp) && is_dir($tmp)) dev_activity_test_rm($tmp);
});

$real_dir = $tmp . '/run';
$link_dir = $tmp . '/run-link';
expect(mkdir($real_dir), 'real dir');
expect(symlink($real_dir, $link_dir), 'dir symlink');
expect(dev_activity_run_dir_is_real($real_dir) === true, 'real directory accepted');
expect(dev_activity_run_dir_is_real($link_dir) === false, 'directory symlink rejected');

$good_path = $tmp . '/trace.bin';
$payload = "BKBTRACE1\n{\"enabled\":0}\n";
expect(file_put_contents($good_path, $payload) === strlen($payload), 'write trace');
$good_real = realpath($good_path);
$opened = dev_activity_open_export($good_real, array($good_real), dev_activity_export_max_bytes());
expect($opened['ok'] === true && $opened['size'] === strlen($payload), 'good trace opens');
if ($opened['fp']) fclose($opened['fp']);

$link_file = $tmp . '/trace-link.bin';
expect(symlink($good_path, $link_file), 'file symlink');
$linked = dev_activity_open_export($link_file, array($link_file), dev_activity_export_max_bytes());
expect($linked['ok'] === false && $linked['error'] === 'rejected', 'symlink export rejected');

$big_path = $tmp . '/big.bin';
$big_body = "BKBTRACE1\n" . str_repeat('x', 32);
expect(file_put_contents($big_path, $big_body) !== false, 'write oversize');
$big_real = realpath($big_path);
$over = dev_activity_open_export($big_real, array($big_real), 20);
expect($over['ok'] === false && $over['error'] === 'rejected', 'oversize export rejected');

$bad_magic_path = $tmp . '/bad.bin';
expect(file_put_contents($bad_magic_path, "NOTTRACE1\nhello") !== false, 'write bad magic');
$bad_real = realpath($bad_magic_path);
$bad_open = dev_activity_open_export($bad_real, array($bad_real), dev_activity_export_max_bytes());
expect($bad_open['ok'] === false && $bad_open['error'] === 'rejected', 'bad magic rejected');

$col_path = $tmp . '/latest.json';
$col_body = '{"v":1,"updated":60,"boards":[{"id":0,"sample":{"DiagInvalidId":18446744073709551615}}]}';
expect(file_put_contents($col_path, $col_body) !== false, 'write collector');
$col_real = realpath($col_path);
$col_read = dev_activity_read_collector_file($col_real, $col_real, dev_activity_collector_max_bytes());
expect(is_array($col_read) && $col_read['boards'][0]['discard']['invalid_id'] === '18446744073709551615', 'collector file keeps uint64 decimal');
expect(dev_activity_read_collector_file($col_real, $col_real . '-other', 1000) === null, 'collector allowlist mismatch ignored');

$root = dirname(__DIR__);
$fdev = file_get_contents($root . '/overlay/var/www/f_dev.php');
$ctrl = file_get_contents($root . '/overlay/var/www/ng/controllers.js');
$html = file_get_contents($root . '/overlay/var/www/partials/dev-tools.html');
$index = file_get_contents($root . '/overlay/var/www/index.php');
$app = file_get_contents($root . '/overlay/var/www/ng/app.js');
expect(is_string($fdev) && is_string($ctrl) && is_string($html) && is_string($index) && is_string($app), 'source files readable');

$fw = strpos($fdev, '$settingsFirmwareActions = array(');
$fw_end = strpos($fdev, ');', $fw);
$fw_block = substr($fdev, $fw, $fw_end - $fw);
expect(strpos($fw_block, 'activity') === false, 'activity is not a firmware action');

$act = strpos($fdev, "case 'activity':");
$act_end = strpos($fdev, "case 'activity_trace':");
$act_slice = substr($fdev, $act, $act_end - $act);
$act_code = preg_replace('/\/\*.*?\*\//s', '', $act_slice);
$act_code = preg_replace('/\/\/.*$/m', '', $act_code);
expect(strpos($act_slice, 'dev_activity_read_command') !== false, 'activity uses the read command');
expect(strpos($act_slice, 'dev_activity_decode_json') !== false, 'activity decodes with bigint strings');
expect(strpos($act_code, 'bkbtrace') === false && strpos($act_code, 'ascset') === false && strpos($act_code, 'ascidentify') === false, 'activity case does not call a mutation verb');
expect(strpos($act_code, 'json_decode') === false, 'activity case does not raw-decode json');

$tr = strpos($fdev, "case 'activity_trace':");
$tr_end = strpos($fdev, 'default:', $tr);
$tr_slice = substr($fdev, $tr, $tr_end - $tr);
$open_at = strpos($tr_slice, 'dev_activity_open_selected_export');
$api_at = strpos($tr_slice, 'sgminer_api_exchange');
expect($open_at !== false && $api_at !== false && $open_at < $api_at, 'download opens the fixed file before any mutation API call');
expect(strpos($tr_slice, 'dev_activity_decode_json') !== false, 'trace response uses bigint decode');
expect(strpos($tr_slice, 'dev_activity_read_stream') !== false && strpos($tr_slice, '4097') !== false, 'trace body read is capped');
expect(strpos($tr_slice, 'file_get_contents') === false, 'trace body is not an unbounded read');
expect(strpos($act_slice, 'dev_activity_read_stream') === false, 'stats GET does not read a request body');

$stream = fopen('php://temp', 'rb+');
expect(is_resource($stream), 'temp stream');
fwrite($stream, str_repeat('Z', 5000));
rewind($stream);
$capped = dev_activity_read_stream($stream, 4097);
expect(strlen($capped) === 4097, 'read stops at 4097 bytes');
$rest = stream_get_contents($stream);
expect(strlen($rest) === 5000 - 4097, 'bytes past the cap stay unread');
fclose($stream);
$short = fopen('php://temp', 'rb+');
fwrite($short, 'abc');
rewind($short);
expect(dev_activity_read_stream($short, 4097) === 'abc', 'short body is unchanged');
fclose($short);
$too_big = dev_activity_parse_mutation('POST', str_repeat('x', 4097), 0, $tok);
expect($too_big['ok'] === false && $too_big['status'] === 413, '4097 byte body is rejected');

$csrf_at = strpos($fdev, '$_SESSION[\'dev_csrf\']');
$close_at = strpos($fdev, 'session_write_close');
expect($csrf_at !== false && $close_at !== false && $csrf_at < $close_at, 'csrf is minted before the session lock drops');

expect(strpos($ctrl, 'activity: true') === false, 'activity is not a separate dev tab');
expect(strpos($ctrl, 'createPoll') !== false, 'activity poll uses the cancellable poller');
expect(strpos($ctrl, '$timeout.cancel') !== false, 'activity timer is cancelled');
expect(strpos($ctrl, "if (tab === 'boards') devActivityStart();") !== false, 'boards tab starts activity polling');
expect(strpos($ctrl, "else devActivityStop();") !== false, 'leaving boards stops activity polling');
expect(strpos($ctrl, "return \$scope.bsViewTab('dev');") !== false, 'Dev Tools uses login-scoped tab memory');
expect(strpos($ctrl, 'devActivityPoller.leave') !== false, 'leave stops the poller');
expect(strpos($ctrl, 'devActivityPoller.destroy') !== false, 'destroy tears the poller down');
expect(strpos($ctrl, 'devBoardsGen') === false, 'board health does not keep a second poller');
expect(strpos($ctrl, 'pendingTrace') === false, 'trace commands are not queued behind GET');
expect(strpos($ctrl, "get('f_dev.php?action=activity')") !== false, 'poll GET stays on the read endpoint');
expect(strpos($ctrl, "get('f_dev.php?action=board_health')") !== false, 'health read stays on board_health');
require_once $root . '/overlay/var/www/inc/board-health.php';
$health_fan = tempnam(sys_get_temp_dir(), 'board-health-');
file_put_contents($health_fan, '{"fan":0}');
$device = array('ASC' => 2, 'Enabled' => 'Y', 'EffectivePool' => -1, 'Status' => 'Sick',
    'Temperature' => 56, 'MHS 5s' => 82.25, 'MHS av' => 103.5, 'Accepted' => 17,
    'Rejected' => 2, 'Hardware Errors' => 3, 'Last Share Time' => 950);
$normalized = array();
foreach ($device as $key => $value) $normalized[str_replace(' ', '', $key)] = $value;
$health = bs_board_health_snapshot(array('DEVS' => array($normalized)), true, $health_fan, 1000);
expect($health === bs_board_health_snapshot(array('DEVS' => array($device)), false, $health_fan, 1000),
    'Status and direct Health generate the same shape and values');
expect($health['boards'][0]['mhs5s'] === 82.25 && $health['boards'][0]['status'] === 'Sick',
    'Status snapshot uses driver health before idle presentation overrides');
expect($health['boards'][0]['fan'] === 0 && $health['boards'][0]['last_share_age'] === 50,
    'zero commanded fan and last-share age are preserved');
unlink($health_fan);
$health = bs_board_health_snapshot(array('DEVS' => array(array('ASC' => 0))), false, $health_fan, 1000);
expect($health['boards'][0]['fan'] === null && $health['boards'][0]['last_share_age'] === -1,
    'missing fan and share remain unavailable');
expect(bs_board_health_snapshot(null, true, $health_fan, 1000) ===
    array('ok' => false, 'boards' => array(), 'generated_at' => 1000), 'no driver rows stays unavailable');
$board_status_source = file_get_contents($root . '/overlay/var/www/f_status.php');
expect(strpos($board_status_source, 'bs_board_health_snapshot($devs') < strpos($board_status_source, '$route_idle'),
    'Status shares the snapshot before altering display data');
expect(strpos($html, 'ng-switch-when="activity"') === false, 'activity is not a separate panel');
expect(strpos($html, 'ng-switch-when="boards"') !== false, 'unified boards panel exists');
expect(strpos($html, 'devMinerRestart()') === false, 'restart is not exposed through the raw miner API');
expect(strpos($html, 'devBoardSet(') === false, 'board mutations are not exposed through the raw miner API');
expect(strpos($html, 'Locally valid nonces / local errors · not pool-accepted') !== false, 'local contribution legend');
expect(strpos($html, 'bs-activity-k">Results') !== false, 'results group is not labeled discard');
expect(strpos($html, 'Unattributed IDs') !== false, 'unattributed id label');
expect(strpos($html, 'bs-activity-k">Discard') === false, 'activity group is not Discard');
expect(strpos($html, 'Work wait max (lifetime)') !== false, 'lifetime max is labeled');
$css = file_get_contents($root . '/overlay/var/www/css/blakestream-dark.css');
expect(strpos($css, 'width: 7.5rem;') !== false && strpos($css, 'width: 127.5rem;') !== false, 'grid cells fit a uint32');
expect(strpos($css, '4.75rem') === false, 'narrow activity tracks are gone');
$helper = file_get_contents($root . '/overlay/var/www/inc/dev-activity.php');
expect(strpos($helper, 'dev_activity_fill_board') === false, 'collector backfill helper is gone');
$js_at = strpos($index, 'ng/dev-activity.js');
$ctrl_at = strpos($index, 'ng/controllers.js');
expect($js_at !== false && $ctrl_at !== false && $js_at < $ctrl_at, 'activity helper loads before the controller');
expect(strpos($app, '20260930-ui-backup') !== false, 'partial cache tag bumped');
expect(strpos($app, 'v24-multi-algo-99') !== false, 'v2.4 partial cache tag bumped');
expect(strpos($index, 'ng/controllers.js?v=v24-multi-algo-99') !== false, 'controller cache tag bumped');
expect(strpos($index, 'blakestream-dark.css?v=v24-multi-algo-97') !== false, 'css cache tag bumped');
$fdev = file_get_contents($root . '/overlay/var/www/f_dev.php');
expect(strpos($fdev, 'function firmware_all_boards_idle(') !== false, 'all-idle firmware readiness helper exists');
expect(strpos($fdev, "(\$mining || \$all_idle)") !== false, 'intentional all-idle boards keep firmware flashing ready');
$fw_fn_start = strpos($fdev, 'function firmware_mixed_algorithm_assignments_active(');
$fw_fn_end = strpos($fdev, 'function firmware_write_identity(', $fw_fn_start);
expect($fw_fn_start !== false && $fw_fn_end !== false, 'firmware helper range located');
if (!function_exists('read_json')) {
    function read_json($path, $default = null) {
        if (!file_exists($path)) return $default;
        $d = @json_decode(@file_get_contents($path), true);
        return $d === null ? $default : $d;
    }
}
require_once $root . '/overlay/var/www/inc/experimental-clock.php';
eval(substr($fdev, $fw_fn_start, $fw_fn_end - $fw_fn_start));
$fw_tmp = sys_get_temp_dir() . '/bkb-fw-helper-test-' . getmypid();
@mkdir($fw_tmp, 0700, true);
try {
    expect(firmware_all_boards_idle($fw_tmp) === false, 'missing assignments file is not intentional idle');
    file_put_contents($fw_tmp . '/board-assignments.json', json_encode(array(
        '0' => array('primary' => null, 'failover' => null),
        '1' => array('primary' => null, 'failover' => null),
        '2' => array('primary' => null, 'failover' => null),
    ), JSON_FORCE_OBJECT));
    expect(firmware_all_boards_idle($fw_tmp) === true, 'all-null boards detected as intentional idle');
    file_put_contents($fw_tmp . '/saved-pools.json', json_encode(array('categories' => array(
        array('name' => 'SIA', 'algo' => 'sia', 'pools' => array(
            array('id' => 'p_sia'),
            array('id' => 'p_bad', 'algo' => 'x11'),
        )),
        array('name' => 'BLC', 'algo' => 'blakecoin', 'pools' => array(
            array('id' => 'p_blc'),
        )),
    ))));
    file_put_contents($fw_tmp . '/board-assignments.json', json_encode(array(
        '0' => array('primary' => 'p_bad', 'failover' => null),
        '1' => array('primary' => null, 'failover' => null),
        '2' => array('primary' => null, 'failover' => null),
    ), JSON_FORCE_OBJECT));
    expect(firmware_all_boards_idle($fw_tmp) === false, 'assigned board is not idle');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'invalid explicit legacy pool algo under valid category triggers clear warning');
    file_put_contents($fw_tmp . '/board-assignments.json', json_encode(array(
        '0' => array('primary' => 'p_sia', 'failover' => null),
        '1' => array('primary' => 'p_sia', 'failover' => null),
        '2' => array('primary' => null, 'failover' => null),
    ), JSON_FORCE_OBJECT));
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === false, 'single valid algo is not mixed');
    file_put_contents($fw_tmp . '/board-assignments.json', json_encode(array(
        '0' => array('primary' => 'p_sia', 'failover' => null),
        '1' => array('primary' => 'p_blc', 'failover' => null),
        '2' => array('primary' => null, 'failover' => null),
    ), JSON_FORCE_OBJECT));
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'mixed algos detected');
    // Regression: legacy string pool ID "0" must NOT be skipped by PHP empty().
    file_put_contents($fw_tmp . '/saved-pools.json', json_encode(array('categories' => array(
        array('name' => 'SIA', 'algo' => 'sia', 'pools' => array(array('id' => '0'))),
        array('name' => 'BLC', 'algo' => 'blakecoin', 'pools' => array(array('id' => 'p_blc'))),
    ))));
    file_put_contents($fw_tmp . '/board-assignments.json', json_encode(array(
        '0' => array('primary' => '0', 'failover' => null),
        '1' => array('primary' => 'p_blc', 'failover' => null),
        '2' => array('primary' => null, 'failover' => null),
    ), JSON_FORCE_OBJECT));
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'legacy pool ID "0" participates in mixed-algorithm warning parity');

    // Regression: executed PHP tests for strict boolean allow_mixed_clear,
    // uniform pool-settings.lock acquisition across verify/revert/V2 flashes, Clear All destination
    // expectation validation, and Clock Rules resolution for legacy string ID "0".
    $fw_lock_start = strpos($fdev, 'function firmware_acquire_pool_lock(');
    $fw_lock_end = strpos($fdev, 'function firmware_job_start(', $fw_lock_start);
    expect($fw_lock_start !== false && $fw_lock_end !== false, 'firmware lock helper range located');
    if (!function_exists('firmware_audit')) {
        function firmware_audit($msg) { /* test stub */ }
    }
    eval(substr($fdev, $fw_lock_start, $fw_lock_end - $fw_lock_start));
    $lock_file = $fw_tmp . '/pool-settings.lock';
    $started_ops = array();
    $starter = function($op) use (&$started_ops, $lock_file) {
        $probe = @fopen($lock_file, 'c');
        $probe_locked = ($probe !== false) ? flock($probe, LOCK_EX | LOCK_NB) : false;
        if ($probe !== false) {
            if ($probe_locked) flock($probe, LOCK_UN);
            fclose($probe);
        }
        $started_ops[] = array('op' => $op, 'lock_held' => !$probe_locked);
        return array('ok' => true, 'started' => true, 'op' => $op);
    };
    // Missing or non-boolean allow_mixed_clear must reject with HTTP 409 without invoking starter.
    foreach (array(array(), array('allow_mixed_clear' => false), array('allow_mixed_clear' => 'false'), array('allow_mixed_clear' => 'true'), array('allow_mixed_clear' => 1), array('allow_mixed_clear' => array(true))) as $bad_body) {
        $rej = firmware_start_job_under_pool_lock('revert', 'firmware-revert start', true, $bad_body, $fw_tmp, $lock_file, $starter);
        expect($rej['http'] === 409 && $rej['body']['code'] === 'mixed_assignments_ack_required', 'strict boolean consent rejects non-true allow_mixed_clear');
    }
    expect(count($started_ops) === 0, 'rejected consent never starts firmware job');
    // Strict boolean true passes and holds pool-settings.lock across job acceptance.
    $ok_rev = firmware_start_job_under_pool_lock('revert', 'firmware-revert start', true, array('allow_mixed_clear' => true), $fw_tmp, $lock_file, $starter);
    expect($ok_rev['http'] === 200 && count($started_ops) === 1 && $started_ops[0]['lock_held'] === true, 'strict boolean true starts revert while holding pool lock');
    // Held pool-settings.lock blocks verify, revert, AND flash-custom-v2 uniformly (HTTP 503).
    $held = fopen($lock_file, 'c');
    expect($held !== false && flock($held, LOCK_EX | LOCK_NB), 'test lock acquired');
    foreach (array(array('verify', false), array('revert', true), array('flash-custom-v2', false)) as $pair) {
        $busy = firmware_start_job_under_pool_lock($pair[0], 'test', $pair[1], array('allow_mixed_clear' => true), $fw_tmp, $lock_file, $starter);
        expect($busy['http'] === 503, 'held pool lock blocks ' . $pair[0] . ' with HTTP 503');
    }
    flock($held, LOCK_UN);
    fclose($held);
    // Verify flash-custom-v2 succeeds once pool lock is free and holds the lock during start.
    $ok_v2 = firmware_start_job_under_pool_lock('flash-custom-v2', 'test', false, array(), $fw_tmp, $lock_file, $starter);
    expect($ok_v2['http'] === 200 && count($started_ops) === 2 && $started_ops[1]['op'] === 'flash-custom-v2' && $started_ops[1]['lock_held'] === true, 'V2 flash holds pool lock during start');
    // Regression: pool-settings.lock is restricted to 0660 (no world bits), including tightening an existing 0644 file.
    clearstatcache(true, $lock_file);
    expect((fileperms($lock_file) & 0007) === 0, 'pool-settings.lock created without world permissions');
    chmod($lock_file, 0644);
    $tight_fp = firmware_acquire_pool_lock($lock_file);
    expect($tight_fp !== false, 're-acquired lock');
    flock($tight_fp, LOCK_UN);
    fclose($tight_fp);
    clearstatcache(true, $lock_file);
    expect((fileperms($lock_file) & 0777) === 0660, 'existing 0644 pool-settings.lock tightened to 0660');
    // Regression: unreadable/non-writable/corrupt/list/unresolved board-assignments.json or saved-pools.json
    // MUST fail closed (return true) starting from a SINGLE-ALGO (non-mixed) baseline so tests cannot pass by accident.
    $single_pools = json_encode(array('categories' => array(
        array('name' => 'SIA', 'algo' => 'sia', 'pools' => array(array('id' => 'p_sia'))),
    )));
    $single_assign = json_encode(array(
        '0' => array('primary' => 'p_sia', 'failover' => null),
        '1' => array('primary' => null, 'failover' => null),
        '2' => array('primary' => null, 'failover' => null),
    ), JSON_FORCE_OBJECT);
    file_put_contents($fw_tmp . '/saved-pools.json', $single_pools);
    file_put_contents($fw_tmp . '/board-assignments.json', $single_assign);
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === false, 'single-algo baseline is not mixed');

    file_put_contents($fw_tmp . '/board-assignments.json', '{corrupt json');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'corrupt board-assignments.json fails closed');
    file_put_contents($fw_tmp . '/board-assignments.json', '["p_sia"]');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'top-level JSON list board-assignments.json fails closed');
    file_put_contents($fw_tmp . '/board-assignments.json', '{"0":["not-an-object"],"1":null,"2":null}');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'nested JSON list board slot fails closed');
    file_put_contents($fw_tmp . '/board-assignments.json', json_encode(array(
        '0' => array('primary' => 'p_missing_from_catalog', 'failover' => null),
        '1' => array('primary' => null, 'failover' => null),
        '2' => array('primary' => null, 'failover' => null),
    ), JSON_FORCE_OBJECT));
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'unresolved active primary pool ID fails closed');
    file_put_contents($fw_tmp . '/board-assignments.json', $single_assign);
    unlink($fw_tmp . '/saved-pools.json');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'missing saved-pools.json with single active assignment fails closed');
    file_put_contents($fw_tmp . '/saved-pools.json', $single_pools);
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === false, 'restored single-algo baseline returns false');
    if (!function_exists('posix_geteuid') || posix_geteuid() !== 0) {
        chmod($fw_tmp . '/board-assignments.json', 0444);
        expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'read-only single-algo board-assignments.json in writable dir fails closed');
        chmod($fw_tmp . '/board-assignments.json', 0644);
        chmod($fw_tmp . '/saved-pools.json', 0444);
        expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'read-only saved-pools.json with single active assignment fails closed');
        chmod($fw_tmp . '/saved-pools.json', 0644);
        $unreadable_dir = $fw_tmp . '/no-access-etc';
        @mkdir($unreadable_dir, 0700);
        file_put_contents($unreadable_dir . '/board-assignments.json', $single_assign);
        chmod($unreadable_dir, 0000);
        expect(firmware_mixed_algorithm_assignments_active($unreadable_dir) === true, 'stat/access error on unreadable etc dir fails closed');
        chmod($unreadable_dir, 0700);
        @unlink($unreadable_dir . '/board-assignments.json');
        @rmdir($unreadable_dir);
    }
    $assign_real = $fw_tmp . '/board-assignments-real.json';
    rename($fw_tmp . '/board-assignments.json', $assign_real);
    symlink($assign_real, $fw_tmp . '/board-assignments.json');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'symlink single-algo board-assignments.json fails closed');
    unlink($fw_tmp . '/board-assignments.json');
    rename($assign_real, $fw_tmp . '/board-assignments.json');
    file_put_contents($fw_tmp . '/saved-pools.json', '{corrupt json');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'corrupt saved-pools.json with active assignment fails closed');
    // JSON-object categories or pools must fail closed (matching Python list requirement)
    file_put_contents($fw_tmp . '/saved-pools.json', '{"categories":{"0":{"algo":"sia","pools":[{"id":"p_sia"}]}}}');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'JSON-object categories fails closed');
    file_put_contents($fw_tmp . '/saved-pools.json', '{"categories":[{"algo":"sia","pools":{"0":{"id":"p_sia"}}}]}');
    expect(firmware_mixed_algorithm_assignments_active($fw_tmp) === true, 'JSON-object pools fails closed');
    file_put_contents($fw_tmp . '/saved-pools.json', $single_pools);

    // Regression: FIFO at pool-settings.lock must fail closed immediately under an independent process timeout.
    $fifo_lock = $fw_tmp . '/fifo-pool.lock';
    $mkfifo_ok = function_exists('posix_mkfifo') ? @posix_mkfifo($fifo_lock, 0660) : false;
    if (!$mkfifo_ok) {
        @exec('mkfifo -m 0660 ' . escapeshellarg($fifo_lock));
        $mkfifo_ok = file_exists($fifo_lock);
    }
    expect($mkfifo_ok, 'created FIFO for pool lock test');
    $fifo_probe = $fw_tmp . '/fifo-probe.php';
    file_put_contents($fifo_probe, '<?php
require_once ' . var_export($root . '/overlay/var/www/inc/firmware-identity.php', true) . ';
$fdev = file_get_contents(' . var_export($root . '/overlay/var/www/f_dev.php', true) . ');
$s = strpos($fdev, "function firmware_acquire_pool_lock(");
$e = strpos($fdev, "function firmware_job_start(", $s);
function firmware_audit($m) {}
eval(substr($fdev, $s, $e - $s));
$ok = (firmware_acquire_pool_lock(' . var_export($fifo_lock, true) . ') === false);
$res = firmware_start_job_under_pool_lock("revert", "test", true, array("allow_mixed_clear" => true), ' . var_export($fw_tmp, true) . ', ' . var_export($fifo_lock, true) . ', function($op) { return array("ok" => true); });
echo ($ok && $res["http"] === 503) ? "FIFO_OK" : "FIFO_BAD";
');
    $fifo_out = array();
    $fifo_rc = 1;
    exec('timeout 5 ' . escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg($fifo_probe), $fifo_out, $fifo_rc);
    @unlink($fifo_probe);
    @unlink($fifo_lock);
    expect($fifo_rc === 0 && implode('', $fifo_out) === 'FIFO_OK', 'FIFO pool lock rejected promptly under independent 5s timeout');

    // Regression: bs_firmware_job_active() detects active firmware-firstboot.py via bkb-firstboot-active.
    $fb_run = $fw_tmp . '/fb-run';
    @mkdir($fb_run, 0700);
    expect(bs_firmware_job_active($fb_run) === false, 'empty firmware runtime is idle');
    file_put_contents($fb_run . '/bkb-firstboot-active', json_encode(array('pid' => getmypid(), 'reason' => 'hardware_swap')));
    expect(bs_firmware_job_active($fb_run) === true, 'active bkb-firstboot-active blocks concurrent settings mutations');
    // fresh bkb-firstboot-active with dead PID still guards ExecStopPost recovery window
    file_put_contents($fb_run . '/bkb-firstboot-active', json_encode(array('pid' => 999999, 'reason' => 'hardware_swap')));
    expect(bs_firmware_job_active($fb_run) === true, 'fresh bkb-firstboot-active with dead PID still blocks concurrent mutations during recovery window');
    @unlink($fb_run . '/bkb-firstboot-active');
    @rmdir($fb_run);

    // Regression: storage_set_target guards BOTH diagnostic and standard branches with pool lock + active-firmware check.
    $storage_start = strpos($fdev, "case 'storage_set_target':");
    $storage_end = strpos($fdev, "case 'file_download':", $storage_start);
    $storage_slice = substr($fdev, $storage_start, $storage_end - $storage_start);
    $diag_pos = strpos($storage_slice, 'bs_diagnostic_set_target(');
    expect($diag_pos !== false && strpos(substr($storage_slice, 0, $diag_pos), 'firmware_acquire_pool_lock()') !== false &&
           strpos(substr($storage_slice, 0, $diag_pos), 'bs_firmware_job_active()') !== false,
           'storage_set_target diagnostic branch acquires pool lock and checks active firmware before bs_diagnostic_set_target');
    expect(strpos($storage_slice, 'bs_path_definitely_absent($SCRIPTA_CONF)') !== false, 'storage_set_target fails closed instead of erasing scripta.conf');

    // Clear All destination helper rejects missing/malformed targets and accepts RAM/SD only.
    foreach (array(array(), array('expected_measured_target' => ''), array('expected_measured_target' => 'UNKNOWN'), array('expected_measured_target' => null), array('expected_measured_target' => true)) as $bad_target) {
        expect(firmware_storage_clear_all_expected_target($bad_target) === null, 'invalid Clear All expected_measured_target rejected');
    }
    expect(firmware_storage_clear_all_expected_target(array('expected_measured_target' => 'RAM')) === 'RAM', 'RAM Clear All expectation accepted');
    expect(firmware_storage_clear_all_expected_target(array('expected_measured_target' => 'SD')) === 'SD', 'SD Clear All expectation accepted');
    // Clock rules resolve legacy string category/pool ID "0" cleanly.
    require_once $root . '/overlay/var/www/inc/experimental-clock.php';
    $zero_res = bkb_resolve_board_clock_rules(
        array('0' => array('primary' => '0', 'failover' => null), '1' => null, '2' => null),
        array('categories' => array(array('id' => '0', 'name' => 'Zero', 'pools' => array(array('id' => '0'))))),
        array('version' => 1, 'categories' => array('0' => 24), 'pools' => array()),
        array()
    );
    expect($zero_res['clock_indices'][0] === 24, 'Clock Rules resolves legacy category/pool ID "0"');
} finally {
    @unlink($fw_tmp . '/pool-settings.lock');
    @unlink($fw_tmp . '/board-assignments.json');
    @unlink($fw_tmp . '/saved-pools.json');
    @rmdir($fw_tmp);
}

// V2 and V2-dev bridge telemetry parsing & diagnostic labels
$v2_row = wire_row(1);
$v2_row['FWV'] = 33; // 0x21 (Custom V2 dev)
$v2_row['BridgeMultiAlgo'] = 1;
$v2_row['BridgeDevMode'] = 1;
$v2_row['Algo'] = 'sia';
$v2_row['BoardAlgoCode'] = 52; // 0x34
$v2_row['AlgoSwitches'] = 4;
$v2_row['MixedAlgoBlocked'] = 0;
$v2_row['BridgeSetOptionDiagCode'] = 0xB5; // host 1 unit 1 not ready
$v2_parsed = dev_activity_parse_board_fields($v2_row);
expect($v2_parsed['fw_ver'] === '33', 'V2-dev FWV parsed');
expect($v2_parsed['bridge_multi_algo'] === true, 'BridgeMultiAlgo true');
expect($v2_parsed['bridge_dev_mode'] === true, 'BridgeDevMode true');
expect($v2_parsed['algo'] === 'sia', 'Board Algo parsed');
expect($v2_parsed['board_algo_code'] === '52', 'BoardAlgoCode parsed');
expect($v2_parsed['algo_switches'] === '4', 'AlgoSwitches parsed');
expect($v2_parsed['mixed_algo_blocked'] === '0', 'MixedAlgoBlocked 0 stays decimal string 0');
expect($v2_parsed['set_option_diag_code'] === '181', 'BridgeSetOptionDiagCode 0xB5 parsed');
expect($v2_parsed['set_option_diag_label'] === 'host 1 unit 1 not ready', 'V2-dev diag label for 0xB5');
expect(dev_activity_v2_diag_label('0') === null, 'diag code 0 has no error label');
expect(dev_activity_v2_diag_label((string) 0xE0) === 'bad host index', 'diag label 0xE0');
expect(dev_activity_v2_diag_label((string) 0xE1) === 'bad dest selector', 'diag label 0xE1');
expect(dev_activity_v2_diag_label((string) 0xE2) === 'bad clock code', 'diag label 0xE2');
expect(dev_activity_v2_diag_label((string) 0xA1) === 'host 1 state gate rejected', 'diag label 0xA1');
expect(dev_activity_v2_diag_label((string) 0xD3) === 'SPI board sender failed (mask 0x3)', 'diag label 0xD3');
expect(dev_activity_safe_label('<script>') === null, 'unsafe Algo label rejected');

$v2_invalid = $v2_row;
$v2_invalid['DiagInfoValid'] = 0;
$v2_invalid_parsed = dev_activity_parse_board_fields($v2_invalid);
expect($v2_invalid_parsed['fw_ver'] === null, 'DiagInfoValid 0 nulls fw_ver');
expect($v2_invalid_parsed['bridge_multi_algo'] === null, 'DiagInfoValid 0 nulls bridge_multi_algo');
expect($v2_invalid_parsed['bridge_dev_mode'] === null, 'DiagInfoValid 0 nulls bridge_dev_mode');
expect($v2_invalid_parsed['set_option_diag_code'] === '181', 'SET_OPTION diag code stays available even when info_valid is 0');

echo "ok\n";
