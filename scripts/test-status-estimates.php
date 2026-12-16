<?php
define('BS_STATUS_LIB_ONLY', true);
require __DIR__ . '/../overlay/var/www/f_status.php';
require __DIR__ . '/../overlay/var/www/inc/clock-baseline.php';
require __DIR__ . '/../overlay/var/www/inc/clock-estimates.php';

function expect_estimate($condition, $message) {
    if (!$condition) throw new Exception($message);
}

$data = bs_clock_baseline_read(__DIR__ . '/../overlay/opt/scripta/etc/clock-baseline.json');
expect_estimate(count($data['rows']) === 25, 'all supported clock indices are bundled');
$current_host = hash_file('sha256', __DIR__ . '/../overlay/opt/scripta/bin/sgminer');
expect_estimate($current_host === hash_file('sha256', __DIR__ . '/../sgminer-build/sgminer.patched'), 'release host copies match');
expect_estimate(in_array($current_host, $data['compatible_host_sha256'], true), 'renamed host has explicit baseline compatibility');
$identity = array('identity' => 'CUSTOM V1', 'chip_md5' => $data['bridge_chip_md5']);
$stat = array('DiagHostSha256' => $data['host_sha256'], 'ChipCount' => 64,
    'Algo' => 'blake256r8', 'ExperimentalClock' => true, 'CommandVerified' => true,
    'SentClockIndex' => 8, 'RequestedClockIndex' => 32);
$dev = array('Enabled' => 'Y', 'EffectivePool' => 0, 'MHS5s' => 61321);
foreach ($data['rows'] as $row) {
    $stat['DiagHostSha256'] = $current_host;
    $stat['SentClockIndex'] = $row['clock_index'];
    $baseline = bs_clock_baseline_estimate($data, $stat, $identity);
    $fields = bs_status_estimate_fields($stat, $dev, $baseline, null);
    expect_estimate($fields['EstimatedHashrate'] === $row['ghs'] * 1000.0, 'baseline GH/s converted to MH/s');
    expect_estimate($fields['EstimatedClockMHz'] === $row['estimated_mhz'], 'performance-equivalent MHz');
    expect_estimate($fields['EstimateSource'] === 'Lab baseline', 'source metadata retained');
    expect_estimate($fields['EstimateSeconds'] === 0, 'baseline does not invent personal history');
    expect_estimate(!isset($fields['Accepted15m'], $fields['Clock']), 'raw telemetry and accepted work untouched');
}
$stat['SentClockIndex'] = 8;
$baseline = bs_clock_baseline_estimate($data, $stat, $identity);
expect_estimate($baseline['clock_index'] === 8, 'sent index wins over requested index');
$personal = array('ghs' => 31.75, 'seconds' => 22000);
$fields = bs_status_estimate_fields($stat, $dev, $baseline, $personal);
expect_estimate($fields['EstimatedHashrate'] === 31750.0 && $fields['EstimateSource'] === 'Your history', 'qualified personal history takes priority');
expect_estimate($fields['EstimateSeconds'] === 22000, 'personal duration retained');
expect_estimate($fields['EstimatedClockMHz'] === $baseline['estimated_mhz'], 'personal hashrate does not relabel MHz');
foreach (array('CommandVerified' => false, 'Algo' => 'x11', 'ChipCount' => 32,
    'DiagHostSha256' => str_repeat('0', 64), 'SentClockIndex' => 33) as $key => $bad) {
    $copy = $stat; $copy[$key] = $bad;
    expect_estimate(bs_clock_baseline_estimate($data, $copy, $identity) === null, 'incompatible context: ' . $key);
}
foreach (array(null, true, 8.5, '8', -1, 0) as $bad) {
    $copy = $stat; $copy['SentClockIndex'] = $bad;
    expect_estimate(bs_clock_baseline_estimate($data, $copy, $identity) === null, 'invalid sent index');
}
expect_estimate(bs_clock_baseline_estimate($data, $stat, array('identity' => 'STOCK')) === null, 'stock has no custom baseline');
expect_estimate(bs_clock_baseline_estimate(null, $stat, $identity) === null, 'missing file stays unavailable');
$fields = bs_status_estimate_fields($stat, $dev, null, null);
expect_estimate($fields['EstimatedHashrate'] === null && $fields['EstimatedClockMHz'] === null, 'no invented custom estimate');
$normal = $stat; $normal['ExperimentalClock'] = false;
$fields = bs_status_estimate_fields($normal, $dev, $baseline, null);
expect_estimate($fields['EstimatedHashrate'] === 61321.0 && $fields['EstimateSource'] === 'Model', 'normal model unchanged');
foreach (array('Enabled' => 'N', 'EffectivePool' => -1) as $key => $value) {
    $idle = $dev; $idle[$key] = $value;
    expect_estimate(bs_status_device_idle($idle), 'disabled and unrouted boards are idle');
    $fields = bs_status_estimate_fields($stat, $idle, $baseline, $personal);
    expect_estimate($fields['EstimatedHashrate'] === null && $fields['EstimateSource'] === 'Idle', 'idle boards show no active estimate');
}
expect_estimate(!bs_status_device_idle($dev), 'pool zero is an active route');
expect_estimate(!bs_status_device_idle(array('Enabled' => 'Y')), 'missing route on older telemetry does not imply idle');
$source = file_get_contents(__DIR__ . '/../overlay/var/www/f_status.php');
$start = strpos($source, '$devices = 0;');
$end = strpos($source, '$r[\'status\'][\'fanControl\']', $start);
expect_estimate($start !== false && $end !== false, 'status totals block found');
$totalsCode = substr($source, $start, $end - $start);
function header_totals($boards, $code) {
    $r = array('status' => array('devs' => $boards));
    eval($code);
    return $r['status']['dtot'];
}
$ready = array('Enabled'=>'Y', 'EffectivePool'=>0, 'MHS5s'=>60000, 'MHSav'=>60000,
    'Accepted'=>50, 'Rejected'=>0, 'HardwareErrors'=>0, 'Utility'=>1,
    'EstimatedHashrate'=>60000, 'EstimateSource'=>'Model', 'Accepted15m'=>59000,
    'Accepted1h'=>58000, 'Accepted15mSeconds'=>840, 'Accepted1hSeconds'=>3540,
    'Accepted15mMeasuring'=>false, 'Accepted1hMeasuring'=>false, 'Accepted1hFullWindow'=>true);
$totals = header_totals(array($ready, $ready), $totalsCode);
expect_estimate($totals['Accepted1hFullWindow'] && $totals['Accepted1h'] === 116000.0,
    'full hour uses every active board despite rolling interval jitter');
$stagedReady = $ready; $stagedReady['EstimateSource'] = 'Your history'; $stagedReady['EstimateStage'] = '1h';
$stagedTotals = header_totals(array($stagedReady, $stagedReady), $totalsCode);
expect_estimate($stagedTotals['EstimateStage'] === '1h', 'matching active board stages propagate to dtot EstimateStage');
$stagedMixed = $stagedReady; $stagedMixed['EstimateStage'] = '4w';
$stagedMixedTotals = header_totals(array($stagedReady, $stagedMixed), $totalsCode);
expect_estimate($stagedMixedTotals['EstimateStage'] === null, 'differing active board stages leave dtot EstimateStage null');
$partial = $ready; $partial['Accepted1hFullWindow'] = false;
expect_estimate(!header_totals(array($ready, $partial), $totalsCode)['Accepted1hFullWindow'], 'one immature board holds header at 15m');
$partial['Enabled'] = 'N';
expect_estimate(header_totals(array($ready, $partial), $totalsCode)['Accepted1hFullWindow'], 'disabled board does not hold active total');
$partial['Enabled'] = 'Y'; $partial['EffectivePool'] = -1;
expect_estimate(header_totals(array($ready, $partial), $totalsCode)['Accepted1hFullWindow'], 'route-idle board excluded');
$invalid = $ready; $invalid['Accepted1h'] = null;
expect_estimate(!header_totals(array($ready, $invalid), $totalsCode)['Accepted1hFullWindow'], 'missing measurement invalidates maturity');
expect_estimate(!header_totals(array(), $totalsCode)['Accepted1hFullWindow'], 'empty miner has no full hour');
$blake_board = $ready; $blake_board['Algo'] = 'blake256r8';
$sia_board = $ready; $sia_board['Algo'] = 'sia';
$mixed_totals = header_totals(array($blake_board, $sia_board), $totalsCode);
expect_estimate($mixed_totals['MixedAlgorithms'] === true, 'mixed active algorithms flagged');
expect_estimate($mixed_totals['ActiveAlgorithms'] === array('blake256r8', 'sia'), 'active algorithms collected');
expect_estimate($mixed_totals['EstimatedHashrate'] === null && $mixed_totals['EstimateSource'] === 'Mixed algorithms',
    'mixed algorithms suppress combined estimated hashrate');
expect_estimate($mixed_totals['Accepted15m'] === null && $mixed_totals['Accepted15mMeasuring'] === false,
    'mixed algorithms suppress 15m combined total without spinning Measuring');
expect_estimate($mixed_totals['Accepted1h'] === null && $mixed_totals['Accepted1hMeasuring'] === false && !$mixed_totals['Accepted1hFullWindow'],
    'mixed algorithms suppress 1h combined total');
$sia_idle = $sia_board; $sia_idle['Enabled'] = 'N';
$single_with_idle = header_totals(array($blake_board, $sia_idle), $totalsCode);
expect_estimate($single_with_idle['MixedAlgorithms'] === false && $single_with_idle['Accepted15m'] === 59000.0,
    'disabled board with another algorithm does not trigger mixed-algo suppression');

// Live/SD clock-estimates fallback populates Status ESTIMATE across all algorithms once qualified (>= 1h & 50 shares)
$est_fixture = array(
    'version' => 1,
    'entries' => (object)array(
        '0:blake256r8:30' => array('board' => 0, 'algo' => 'blake256r8', 'clock_index' => 30, 'seconds' => 7200.0, 'accepted' => 4200, 'ghs' => 61.43, 'stage' => '1h', 'qualified' => true, 'finalized' => false),
        '1:decred:20' => array('board' => 1, 'algo' => 'decred', 'clock_index' => 20, 'seconds' => 9600.0, 'accepted' => 12000, 'ghs' => 43.27, 'stage' => '1h', 'qualified' => true, 'finalized' => false),
        '1:decred:30' => array('board' => 1, 'algo' => 'decred', 'clock_index' => 30, 'seconds' => 17000.0, 'accepted' => 26000, 'ghs' => 52.63, 'stage' => '1h', 'qualified' => true, 'finalized' => false),
        '2:sia:25' => array('board' => 2, 'algo' => 'sia', 'clock_index' => 25, 'seconds' => 9600.0, 'accepted' => 1800, 'ghs' => 25.87, 'stage' => '1h', 'qualified' => true, 'finalized' => false),
        '2:sia:24' => array('board' => 2, 'algo' => 'sia', 'clock_index' => 24, 'seconds' => 3000.0, 'accepted' => 300, 'ghs' => 24.50, 'stage' => 'collecting', 'qualified' => false, 'finalized' => false),
    ),
);
$dcr_stat = array('Algo' => 'decred', 'ExperimentalClock' => true, 'CommandVerified' => true, 'SentClockIndex' => 20);
$dcr_personal = bs_clock_estimates_personal($est_fixture, 1, 'decred', $dcr_stat);
expect_estimate($dcr_personal !== null && $dcr_personal['ghs'] === 43.27 && $dcr_personal['seconds'] === 9600.0, 'qualified Decred clock estimate resolves');
$dcr_fields = bs_status_estimate_fields($dcr_stat, $dev, null, $dcr_personal);
expect_estimate($dcr_fields['EstimatedHashrate'] === 43270.0 && $dcr_fields['EstimateSource'] === 'Your history', 'Decred Status ESTIMATE populated from live/SD clockEstimates');
$dcr_b0_stat = array('Algo' => 'decred', 'ExperimentalClock' => true, 'CommandVerified' => true, 'SentClockIndex' => 30);
$dcr_b0_sib = bs_clock_estimates_personal($est_fixture, 0, 'decred', $dcr_b0_stat);
expect_estimate($dcr_b0_sib !== null && $dcr_b0_sib['ghs'] === 52.63 && !empty($dcr_b0_sib['sibling']) && $dcr_b0_sib['source'] === 'Sibling history', 'board without its own 1h entry falls back to sibling board recorded avg');
$dcr_b0_fields = bs_status_estimate_fields($dcr_b0_stat, $dev, null, $dcr_b0_sib);
expect_estimate($dcr_b0_fields['EstimateSource'] === 'Sibling history' && $dcr_b0_fields['EstimateSibling'] === true, 'Status labels sibling fallback as Sibling history');
$sia_stat = array('Algo' => 'sia', 'ExperimentalClock' => true, 'CommandVerified' => true, 'SentClockIndex' => 25);
$sia_personal = bs_clock_estimates_personal($est_fixture, 2, 'sia', $sia_stat);
$sia_fields = bs_status_estimate_fields($sia_stat, $dev, null, $sia_personal);
expect_estimate($sia_fields['EstimatedHashrate'] === 25870.0 && $sia_fields['EstimateSource'] === 'Your history' && $sia_fields['EstimateStage'] === '1h' && $sia_fields['EstimateSibling'] === false, 'Sia Status ESTIMATE populated from live/SD clockEstimates');
$sia_early = array('Algo' => 'sia', 'ExperimentalClock' => true, 'CommandVerified' => true, 'SentClockIndex' => 24);
expect_estimate(bs_clock_estimates_personal($est_fixture, 2, 'sia', $sia_early) === null, 'unqualified (<1h) clock estimate stays null');
$dcr_unverified = $dcr_stat; $dcr_unverified['CommandVerified'] = false;
expect_estimate(bs_clock_estimates_personal($est_fixture, 1, 'decred', $dcr_unverified) === null, 'unverified clock command does not reuse recorded estimate');
$blc_normal = array('Algo' => 'blake256r8', 'ExperimentalClock' => false, 'CommandVerified' => true, 'Clock' => 400);
$blc_personal = bs_clock_estimates_personal($est_fixture, 0, 'Blakecoin', $blc_normal);
expect_estimate($blc_personal !== null && $blc_personal['ghs'] === 61.43, 'default 400 MHz verified board resolves Index 30 recorded avg');
// Status must prefer staged clock_estimates (exact board, then qualified sibling) before legacy bs_measured_personal
// so Status and Miner -> Clocks & Fan follow the exact same fallback precedence.
expect_estimate(strpos($source, '$staged_personal = bs_clock_estimates_personal($clock_estimates, $board_id, $algo, $stat);') !== false
    && strpos($source, '$personal = ($staged_personal !== null)') !== false,
    'Status and Miner share exact->sibling staged clock_estimates fallback precedence');
expect_estimate(strpos($source, 'http_response_code(401);') !== false,
    'unauthenticated f_status.php returns HTTP 401');
echo "PASS dashboard baseline, personal priority, compatibility, mixed-algo totals and full-hour total guards\n";
