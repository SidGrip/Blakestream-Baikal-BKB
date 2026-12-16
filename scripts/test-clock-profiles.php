<?php
require dirname(__DIR__) . '/overlay/var/www/inc/experimental-clock.php';

// Load only the pure normalizer; no session, API requests or filesystem writes.
$source = file_get_contents(dirname(__DIR__) . '/overlay/var/www/f_blakestream.php');
$start = strpos($source, 'function clamp_int(');
$end = strpos($source, '// Actions are selected only by the query key', $start);
if ($start === false || $end === false) exit(1);
eval(substr($source, $start, $end - $start));
$labelStart = strpos($source, 'function saved_label_valid(');
$labelEnd = strpos($source, 'function bk_sgminer_api(', $labelStart);
if ($labelStart === false || $labelEnd === false) exit(1);
eval(substr($source, $labelStart, $labelEnd - $labelStart));
function profile_expect($ok, $message) {
    if (!$ok) { fwrite(STDERR, 'FAIL: ' . $message . "\n"); exit(1); }
}
$profile = array('id' => 'trial', 'version' => 2, 'mapping' => 'bkb-v1-clock-index-1',
    'name' => 'Trial', 'experimental' => true, 'mode' => 'individual', 'clock_indices' => array(8, 30, 32));
foreach (array('<img src=x>', '{{7*7}}', "bad\nname") as $badName) {
    $badProfile = $profile; $badProfile['name'] = $badName;
    profile_expect(bkb_clock_profile_error($badProfile) !== null, 'active markup profile name rejected');
}
profile_expect(saved_pools_error(array('categories' => array(array(
    'id' => 'cat-1', 'name' => 'SAFE & SOUND', 'algo' => 'sia', 'pools' => array())))) === null, 'normal category with algo accepted');
foreach (array('<img src=x>', '{{7*7}}', "bad\nname") as $badName) {
    profile_expect(saved_pools_error(array('categories' => array(array(
        'id' => 'cat-1', 'name' => $badName, 'pools' => array())))) !== null,
        'active markup category name rejected');
}
foreach (array('<script>', 'bad algo', str_repeat('a', 33), 42) as $badAlgo) {
    profile_expect(saved_pools_error(array('categories' => array(array(
        'id' => 'cat-1', 'name' => 'SAFE', 'algo' => $badAlgo, 'pools' => array())))) !== null,
        'invalid category algo rejected');
}
profile_expect(saved_pools_error(array('categories' => array(array(
    'id' => 'cat-1', 'name' => 'SAFE', 'algo' => 'sia', 'color' => '#2589E8', 'pools' => array())))) === null,
    'valid 6-digit hex category color accepted');
foreach (array('red', '#fff', '#12345g', 'rgb(1,2,3)', '#2589e8;background:url(x)', 123) as $badColor) {
    profile_expect(saved_pools_error(array('categories' => array(array(
        'id' => 'cat-1', 'name' => 'SAFE', 'algo' => 'sia', 'color' => $badColor, 'pools' => array())))) !== null,
        'invalid category color rejected');
}
$colorNorm = normalize_saved_pools(array('categories' => array(
    array('id' => 'cat-col', 'name' => 'Colored', 'algo' => 'sia', 'color' => ' #2589E8 ', 'pools' => array()),
    array('id' => 'cat-empty-col', 'name' => 'Blank', 'algo' => 'sia', 'color' => '', 'pools' => array()),
)));
profile_expect($colorNorm['categories'][0]['color'] === '#2589e8', 'category color normalized to lowercase hex');
profile_expect(!array_key_exists('color', $colorNorm['categories'][1]), 'blank category color stripped on normalize');
$legacyMixed = array('categories' => array(
    array('id' => 'cat-mix', 'name' => 'MIXED', 'pools' => array(
        array('id' => 'p1', 'name' => 'One', 'url' => 'stratum+tcp://one.example:3334'),
        array('id' => 'p2', 'name' => 'Two', 'url' => 'stratum+tcp://two.example:3334', 'algo' => ' SIA '),
        array('id' => 'p3', 'name' => 'Three', 'url' => 'stratum+tcp://three.example:3334', 'algo' => 'decred'),
    )),
    array('id' => 'cat-empty', 'name' => 'EMPTY', 'pools' => array()),
));
$migrated = normalize_saved_pools($legacyMixed);
profile_expect(count($migrated['categories']) === 4, 'legacy mixed category splits into one category per algo');
profile_expect($migrated['categories'][0]['id'] === 'cat-mix' && $migrated['categories'][0]['algo'] === 'blake256r8'
    && count($migrated['categories'][0]['pools']) === 1 && $migrated['categories'][0]['pools'][0]['id'] === 'p1',
    'first algo group retains original category and pool id');
profile_expect($migrated['categories'][1]['id'] === 'cat-mix-sia' && $migrated['categories'][1]['name'] === 'MIXED (Sia)'
    && $migrated['categories'][1]['algo'] === 'sia' && $migrated['categories'][1]['pools'][0]['id'] === 'p2'
    && $migrated['categories'][1]['pools'][0]['algo'] === 'sia',
    'second algo group splits cleanly preserving pool id');
profile_expect($migrated['categories'][2]['id'] === 'cat-mix-decred' && $migrated['categories'][2]['name'] === 'MIXED (Decred)'
    && $migrated['categories'][2]['algo'] === 'decred' && $migrated['categories'][2]['pools'][0]['id'] === 'p3',
    'third algo group splits cleanly preserving pool id');
profile_expect($migrated['categories'][3]['id'] === 'cat-empty' && $migrated['categories'][3]['algo'] === 'blake256r8',
    'empty legacy category defaults to blake256r8');
profile_expect(normalize_saved_pools($migrated) === $migrated, 'normalized saved pools round trip idempotently');
$catOverride = normalize_saved_pools(array('categories' => array(
    array('id' => 'cat-sia', 'name' => 'SIA', 'algo' => ' SIA ', 'pools' => array(
        array('id' => 'p1', 'name' => 'Worker 1', 'url' => 'stratum+tcp://s.example:3334', 'algo' => 'blake256r8'),
        array('id' => 'p2', 'name' => 'Worker 2', 'url' => 'stratum+tcp://s2.example:3334'),
    )),
)));
profile_expect(count($catOverride['categories']) === 1 && $catOverride['categories'][0]['algo'] === 'sia'
    && $catOverride['categories'][0]['pools'][0]['algo'] === 'sia'
    && $catOverride['categories'][0]['pools'][1]['algo'] === 'sia',
    'explicit category algo propagates to every pool in the category');
profile_expect(strpos($source, '$saved_pools_error = saved_pools_error($saved_pools);') !== false,
    'restored saved pools are revalidated on load');
profile_expect(strpos($source, "'categories' => array(),") !== false,
    'invalid restored pools fail closed without labels');
$clean = normalize_clock_profiles(array('profiles' => array($profile)));
profile_expect(!isset($clean['error']), 'valid profile');
profile_expect($clean['profiles'][0]['clock_indices'] === array(8, 30, 32), 'raw indices retained');
profile_expect($clean['profiles'][0]['experimental'] === true, 'mode retained');
profile_expect($clean['profiles'][0]['mode'] === 'individual', 'experimental actual mode stays individual');
profile_expect($clean['profiles'][0]['scope'] === 'individual', 'legacy experimental scope follows actual mode');
profile_expect($clean['profiles'][0]['version'] === 2, 'version stays 2');
profile_expect($clean['profiles'][0]['mapping'] === 'bkb-v1-clock-index-1', 'mapping stays bkb-v1-clock-index-1');
profile_expect(normalize_clock_profiles($clean) === $clean, 'round trip idempotent');
foreach (array(null, false, 8.5, '08', '30x', "30\n", 7, 33, array()) as $bad) {
    $p = $profile;
    $p['clock_indices'][0] = $bad;
    profile_expect(isset(normalize_clock_profiles(array('profiles' => array($p)))['error']), 'bad index rejected');
}
foreach (array('mapping' => 'future', 'version' => 3, 'experimental' => 'true', 'mode' => 'global',
              'clock_indices' => array(30, 30)) as $key => $bad) {
    $p = $profile; $p[$key] = $bad;
    profile_expect(bkb_clock_profile_error($p) !== null, 'bad ' . $key);
}
$p = $profile; unset($p['mapping']);
profile_expect(bkb_clock_profile_error($p) !== null, 'experimental mapping required');
$p = $profile; $p['experimental'] = false;
profile_expect(bkb_clock_profile_error($p) !== null, 'normal cannot carry non-30 indices');
$legacy = normalize_clock_profiles(array('profiles' => array(array('id' => 'old', 'clock' => 400))));
foreach (array(0 => 20, 20 => 20, 30 => 30, 40 => 40, 101 => 100) as $minimum => $expected) {
    $auto = normalize_clock_profiles(array('profiles' => array(array('id'=>'fan', 'fan_min'=>$minimum))));
    profile_expect($auto['profiles'][0]['fan_min'] === $expected, 'auto profile floor independent of manual fan');
}
profile_expect($legacy['profiles'][0]['fan_min'] === 40, 'auto profile default stays 40');
foreach (array('fan_target'=>36, 'fan_mid_temp'=>43, 'fan_mid_fan'=>75, 'fan_full'=>50,
    'recover'=>40, 'cutoff'=>55) as $key=>$value) {
    profile_expect($legacy['profiles'][0][$key] === $value, 'default profile '.$key);
}
$cold = normalize_clock_profiles(array('profiles'=>array(array('id'=>'cold', 'fan_target'=>0,
    'fan_mid_temp'=>0, 'recover'=>40, 'cutoff'=>120))));
profile_expect($cold['profiles'][0]['fan_target'] === 20, 'profile target floor');
profile_expect($cold['profiles'][0]['fan_mid_temp'] === 21, 'profile midpoint floor and ordering');
profile_expect($cold['profiles'][0]['cutoff'] === 99, 'profile two-digit protection limit');
profile_expect($legacy['profiles'][0]['experimental'] === false, 'legacy remains normal');
profile_expect($legacy['profiles'][0]['clock_indices'] === array(30, 30, 30), 'normal 400 means 30, not 22');
profile_expect($legacy['profiles'][0]['mode'] === 'global', 'legacy normal mode stays global');
profile_expect($legacy['profiles'][0]['scope'] === 'global', 'legacy normal scope follows global mode');
profile_expect($legacy['profiles'][0]['version'] === 2 && $legacy['profiles'][0]['mapping'] === 'bkb-v1-clock-index-1',
    'legacy migration keeps version 2 mapping');
profile_expect(normalize_clock_profiles($legacy) === $legacy, 'legacy scope round trip');
$legacyIndividual = normalize_clock_profiles(array('profiles' => array(
    array('id' => 'old-i', 'clock' => 400, 'mode' => 'individual'))));
profile_expect($legacyIndividual['profiles'][0]['scope'] === 'individual', 'legacy individual scope follows mode');
profile_expect($legacyIndividual['profiles'][0]['clock_indices'] === array(30, 30, 30), 'individual normal stays Index 30');

$global = $profile;
$global['clock_indices'] = array(29, '29', 29);
$global['scope'] = 'global';
$globalClean = normalize_clock_profiles(array('profiles' => array($global)));
profile_expect(!isset($globalClean['error']), 'experimental global scope with equal indices');
profile_expect($globalClean['profiles'][0]['scope'] === 'global', 'explicit global scope preserved');
profile_expect($globalClean['profiles'][0]['mode'] === 'individual', 'global scope does not change actual mode');
profile_expect($globalClean['profiles'][0]['clock_indices'] === array(29, 29, 29), 'equal indices canonicalized');
profile_expect(normalize_clock_profiles($globalClean) === $globalClean, 'global scope round trip');

$individual = $profile;
$individual['scope'] = 'individual';
$individualClean = normalize_clock_profiles(array('profiles' => array($individual)));
profile_expect($individualClean['profiles'][0]['scope'] === 'individual', 'explicit individual scope preserved');
profile_expect($individualClean['profiles'][0]['clock_indices'] === array(8, 30, 32), 'unequal indices preserved');
profile_expect(normalize_clock_profiles($individualClean) === $individualClean, 'individual scope round trip');

$mixed = array('id' => 'mix', 'clock' => 400, 'mode' => 'global', 'scope' => 'individual', 'experimental' => false);
$mixedClean = normalize_clock_profiles(array('profiles' => array($mixed)));
profile_expect($mixedClean['profiles'][0]['scope'] === 'individual', 'explicit normal scope is not rewritten');
profile_expect($mixedClean['profiles'][0]['mode'] === 'global', 'explicit normal mode is not rewritten');
profile_expect($mixedClean['profiles'][0]['clock_indices'] === array(30, 30, 30), 'normal scope migration stays Index 30');
profile_expect(normalize_clock_profiles($mixedClean) === $mixedClean, 'mixed normal scope round trip');

$unequal = $profile;
$unequal['scope'] = 'global';
profile_expect(bkb_clock_profile_error($unequal) === 'Experimental global scope requires equal clock indices',
    'experimental global scope rejects unequal indices');
profile_expect(isset(normalize_clock_profiles(array('profiles' => array($unequal)))['error']),
    'unequal global scope is not saved');

$actualGlobal = $profile;
$actualGlobal['mode'] = 'global';
$actualGlobal['scope'] = 'global';
$actualGlobal['clock_indices'] = array(30, 30, 30);
profile_expect(bkb_clock_profile_error($actualGlobal) ===
    'Experimental profile requires version 2, current mapping and individual mode',
    'global actual mode experimental still rejected');

foreach (array('linked', 'GLOBAL', 'global ', true, 1, null, 400, '480', '') as $badScope) {
    $p = $profile;
    $p['scope'] = $badScope;
    profile_expect(bkb_clock_profile_error($p) === 'Clock scope must be global or individual',
        'unknown profile scope rejected');
}

// V2 multi-algo profile schema (fan_mode, manual_fan, include_assignments, board_assignments)
$v2Profile = array(
    'id' => 'v2-mixed',
    'version' => 2,
    'mapping' => 'bkb-v1-clock-index-1',
    'name' => 'Mixed BLC/DCR/Idle',
    'experimental' => true,
    'mode' => 'individual',
    'scope' => 'individual',
    'clock_indices' => array(24, 28, 30),
    'fan_mode' => 'manual',
    'manual_fan' => 75,
    'include_assignments' => true,
    'board_assignments' => array(
        '0' => array('primary' => 'blc-b0', 'failover' => null, 'algo' => 'BLAKE256R8', 'pool_name' => 'BLC Main'),
        '1' => array('primary' => 'dcr-b1', 'failover' => 'dcr-fb', 'algo' => 'decred', 'pool_name' => 'DCR Main'),
        '2' => array('primary' => null, 'failover' => null, 'algo' => null, 'pool_name' => null),
    ),
);
profile_expect(bkb_clock_profile_error($v2Profile) === null, 'valid V2 multi-algo profile accepted');
$v2Clean = normalize_clock_profiles(array('profiles' => array($v2Profile)));
profile_expect(!isset($v2Clean['error']), 'valid V2 multi-algo profile normalizes cleanly');
$v2Out = $v2Clean['profiles'][0];
profile_expect($v2Out['fan_mode'] === 'manual' && $v2Out['manual_fan'] === 75, 'V2 manual fan mode and percent retained');
profile_expect($v2Out['include_assignments'] === true, 'V2 include_assignments retained');
profile_expect($v2Out['board_assignments']['0']['primary'] === 'blc-b0'
    && $v2Out['board_assignments']['0']['algo'] === 'blake256r8'
    && $v2Out['board_assignments']['1']['failover'] === 'dcr-fb'
    && $v2Out['board_assignments']['2']['primary'] === null, 'V2 board_assignments canonicalized');
profile_expect(normalize_clock_profiles($v2Clean) === $v2Clean, 'V2 profile round trips idempotently');

// Legacy profile does NOT acquire V2 optional keys unexpectedly
profile_expect(!array_key_exists('include_assignments', $legacy['profiles'][0])
    && !array_key_exists('board_assignments', $legacy['profiles'][0])
    && !array_key_exists('fan_mode', $legacy['profiles'][0]),
    'legacy profile stays free of optional V2 keys');

// V2 auto fan mode without board assignments
$v2Auto = $profile;
$v2Auto['fan_mode'] = 'auto';
$v2Auto['include_assignments'] = false;
profile_expect(bkb_clock_profile_error($v2Auto) === null, 'V2 auto fan clocks-only profile accepted');

// Reject malformed V2 profile fields and XSS in pool_name
foreach (array('turbo', '', true, 1) as $badFanMode) {
    $p = $v2Profile; $p['fan_mode'] = $badFanMode;
    profile_expect(bkb_clock_profile_error($p) !== null, 'invalid fan_mode rejected');
}
foreach (array(39, 101, '70x', 70.5, false, '') as $badManualFan) {
    $p = $v2Profile; $p['manual_fan'] = $badManualFan;
    profile_expect(bkb_clock_profile_error($p) !== null, 'invalid manual_fan rejected');
}
foreach (array('true', 1, null) as $badInc) {
    $p = $v2Profile; $p['include_assignments'] = $badInc;
    profile_expect(bkb_clock_profile_error($p) !== null, 'non-boolean include_assignments rejected');
}
$missingBa = $v2Profile;
unset($missingBa['board_assignments']);
profile_expect(bkb_clock_profile_error($missingBa) !== null, 'include_assignments without board_assignments rejected');

$extraBa = $v2Profile;
$extraBa['board_assignments']['3'] = array('primary' => null, 'failover' => null);
profile_expect(bkb_clock_profile_error($extraBa) !== null, 'extra board key rejected');

$sameFailover = $v2Profile;
$sameFailover['board_assignments']['1']['failover'] = 'dcr-b1';
profile_expect(bkb_clock_profile_error($sameFailover) !== null, 'failover equal to primary rejected');

$failoverWithoutPri = $v2Profile;
$failoverWithoutPri['board_assignments']['2']['failover'] = 'dcr-fb';
profile_expect(bkb_clock_profile_error($failoverWithoutPri) !== null, 'failover without primary rejected');

foreach (array('../etc/passwd', 'pool id', '<script>', str_repeat('p', 129)) as $badPoolId) {
    $p = $v2Profile; $p['board_assignments']['0']['primary'] = $badPoolId;
    profile_expect(bkb_clock_profile_error($p) !== null, 'unsafe board primary pool id rejected');
}
foreach (array('scrypt', 'x11', '<svg>', 123) as $badBoardAlgo) {
    $p = $v2Profile; $p['board_assignments']['0']['algo'] = $badBoardAlgo;
    profile_expect(bkb_clock_profile_error($p) !== null, 'unsupported board algo rejected');
}
foreach (array('<img src=x>', '{{7*7}}', "bad\nname", str_repeat('a', 65)) as $badPoolName) {
    $p = $v2Profile; $p['board_assignments']['0']['pool_name'] = $badPoolName;
    profile_expect(bkb_clock_profile_error($p) !== null, 'unsafe board pool_name rejected');
}

// Verify new atomic endpoints are registered as CSRF/Origin-protected mutations
profile_expect(strpos($source, "'apply_clock_profile'") !== false
    && strpos($source, "'save_clock_and_assignments'") !== false,
    'atomic V2 profile endpoints registered in f_blakestream.php');
$mutStart = strpos($source, '$mutationActions = array(');
$mutEnd = strpos($source, ');', $mutStart);
$mutBlock = ($mutStart !== false && $mutEnd !== false) ? substr($source, $mutStart, $mutEnd - $mutStart) : '';
profile_expect(strpos($mutBlock, "'apply_clock_profile'") !== false
    && strpos($mutBlock, "'save_clock_and_assignments'") !== false,
    'atomic V2 endpoints require POST + CSRF + Origin');

// Evaluate bk_validate_profile_assignments and its pure helpers
$poolHelperStart = strpos($source, 'function assignment_primary_pool(');
$poolHelperEnd = strpos($source, 'function clamp_int(', $poolHelperStart);
$valStart = strpos($source, 'function bk_validate_profile_assignments(');
$valEnd = strpos($source, 'function clock_sample_profile(', $valStart);
profile_expect($poolHelperStart !== false && $poolHelperEnd !== false && $valStart !== false && $valEnd !== false,
    'profile assignment validation helpers located');
eval(substr($source, $poolHelperStart, $poolHelperEnd - $poolHelperStart));
eval(substr($source, $valStart, $valEnd - $valStart));

$catalog = array('categories' => array(
    array('id' => 'c-blc', 'name' => 'BLC', 'algo' => 'blake256r8', 'pools' => array(
        array('id' => 'blc-b0', 'name' => 'BLC Main', 'url' => 'stratum+tcp://192.168.1.221:3331', 'algo' => 'blake256r8'),
    )),
    array('id' => 'c-dcr', 'name' => 'DCR', 'algo' => 'decred', 'pools' => array(
        array('id' => 'dcr-b1', 'name' => 'DCR Main', 'url' => 'stratum+tcp://192.168.1.221:3332', 'algo' => 'decred'),
        array('id' => 'dcr-fb', 'name' => 'DCR Backup', 'url' => 'stratum+tcp://192.168.1.221:3399', 'algo' => 'decred'),
    )),
    array('id' => 'c-sia', 'name' => 'SIA', 'algo' => 'sia', 'pools' => array(
        array('id' => 'sia-b2', 'name' => 'SIA Main', 'url' => 'stratum+tcp://192.168.1.221:3333', 'algo' => 'sia'),
    )),
));

$v2ValidRes = bk_validate_profile_assignments($v2Out['board_assignments'], $catalog, true);
profile_expect($v2ValidRes['ok'] === true && $v2ValidRes['assignments']['0']['primary'] === 'blc-b0'
    && $v2ValidRes['assignments']['1']['failover'] === 'dcr-fb'
    && $v2ValidRes['assignments']['2']['primary'] === null,
    'V2 allows mixed primary algorithms with valid failover');

$v1MixedRes = bk_validate_profile_assignments($v2Out['board_assignments'], $catalog, false);
profile_expect($v1MixedRes['ok'] === false && $v1MixedRes['status'] === 409
    && $v1MixedRes['body']['code'] === 'mixed_primary_algorithms',
    'V1 rejects mixed primary algorithms in profile');

$missingPoolAssign = $v2Out['board_assignments'];
$missingPoolAssign['0']['primary'] = 'deleted-pool-id';
$missingRes = bk_validate_profile_assignments($missingPoolAssign, $catalog, true);
profile_expect($missingRes['ok'] === false && $missingRes['status'] === 409
    && $missingRes['body']['code'] === 'missing_profile_pools'
    && count($missingRes['body']['missing_pools']) === 1
    && $missingRes['body']['missing_pools'][0]['board'] === 0,
    'missing primary pool returns HTTP 409 missing_profile_pools');

$missingFailoverAssign = $v2Out['board_assignments'];
$missingFailoverAssign['1']['failover'] = 'deleted-backup';
$missingFoRes = bk_validate_profile_assignments($missingFailoverAssign, $catalog, true);
profile_expect($missingFoRes['ok'] === true && $missingFoRes['assignments']['1']['failover'] === null
    && $missingFoRes['sanitized_failovers'] === 1,
    'missing optional failover pool is safely cleared instead of blocking apply');

$crossAlgoFo = $v2Out['board_assignments'];
$crossAlgoFo['1']['failover'] = 'sia-b2';
$crossFoRes = bk_validate_profile_assignments($crossAlgoFo, $catalog, true);
profile_expect($crossFoRes['ok'] === false && $crossFoRes['status'] === 409
    && $crossFoRes['body']['code'] === 'failover_algorithm_mismatch',
    'cross-algorithm failover rejected even on V2');

$jsonProfiles = json_encode(bk_clock_profiles_for_json($v2Clean['profiles']));
profile_expect(strpos($jsonProfiles, '"board_assignments":{"0":{') !== false,
    'board_assignments serializes as a keyed JSON object');

// V2 per-category default clock + optional per-pool override rules
$rulesPayload = array(
    'version' => 1,
    'categories' => array('c-dcr' => 28, 'c-blc' => '26'),
    'pools' => array('dcr-b1' => 24),
);
profile_expect(bkb_clock_rules_error($rulesPayload) === null, 'valid category and pool clock rules accepted');
$normRules = bkb_normalize_clock_rules($rulesPayload);
profile_expect($normRules['categories']['c-dcr'] === 28 && $normRules['categories']['c-blc'] === 26
    && $normRules['pools']['dcr-b1'] === 24, 'clock rules normalize indices to ints');
$jsonRules = json_encode(bkb_clock_rules_for_json(array()));
profile_expect(strpos($jsonRules, '"categories":{},"pools":{}') !== false, 'empty clock rules serialize as JSON objects');

foreach (array(
    array('version' => 2),
    array('categories' => array('bad id!' => 28)),
    array('categories' => array('c-dcr' => 7)),
    array('categories' => array('c-dcr' => 33)),
    array('pools' => array('dcr-b1' => '28x')),
    array('pools' => 'not-an-array'),
) as $badRule) {
    profile_expect(bkb_clock_rules_error($badRule) !== null, 'invalid clock rules rejected');
}

// Pool override takes precedence over category default; unmatched board retains current index
$curOpts = array(
    array('key' => 'baikal-experimental-clock-index', 'value' => true),
    array('key' => 'baikal-board-clock-index', 'value' => '30:30:22'),
);
$ruleAssign = array(
    '0' => array('primary' => 'blc-b0', 'failover' => null),
    '1' => array('primary' => 'dcr-b1', 'failover' => null),
    '2' => array('primary' => 'sia-b2', 'failover' => null),
);
$resolved = bkb_resolve_board_clock_rules($ruleAssign, $catalog, $normRules, $curOpts);
profile_expect($resolved['applied'] === true
    && $resolved['clock_indices'] === array(26, 24, 22)
    && $resolved['matched']['0']['scope'] === 'category'
    && $resolved['matched']['1']['scope'] === 'pool'
    && !isset($resolved['matched']['2'])
    && $resolved['experimental'] === true
    && $resolved['mode'] === 'individual'
    && $resolved['scope'] === 'individual',
    'pool override beats category default and unmatched board keeps current index');

// Second pool in same DCR category falls back to category default (28)
$ruleAssign2 = array(
    '0' => array('primary' => 'dcr-fb', 'failover' => null),
    '1' => array('primary' => 'dcr-b1', 'failover' => null),
    '2' => array('primary' => null, 'failover' => null),
);
$resolved2 = bkb_resolve_board_clock_rules($ruleAssign2, $catalog, $normRules, array());
profile_expect($resolved2['clock_indices'] === array(28, 24, 30)
    && $resolved2['matched']['0']['scope'] === 'category'
    && $resolved2['matched']['1']['scope'] === 'pool',
    'other pools in category inherit category default while pool override wins for dcr-b1');

profile_expect(strpos($mutBlock, "'save_clock_rules'") !== false, 'save_clock_rules requires POST + CSRF + Origin');

// PHP clock-estimates reader (RAM preferred when newer, SD fallback across reboot)
require dirname(__DIR__) . '/overlay/var/www/inc/clock-estimates.php';
$estTmp = sys_get_temp_dir() . '/bkb-est-php-' . getmypid();
@mkdir($estTmp, 0775, true);
$sdEst = $estTmp . '/sd.json';
$ramEst = $estTmp . '/ram.json';
file_put_contents($sdEst, json_encode(array(
    'version' => 1, 'updated' => 1000, 'flushed' => 1000,
    'entries' => array('1:decred:28' => array(
        'board' => 1, 'algo' => 'Decred', 'clock_index' => 28,
        'seconds' => 3600, 'accepted' => 80, 'hw' => 0, 'ghs' => 53.25,
    )),
)));
$fromSd = bs_clock_estimates_read($ramEst, $sdEst);
$sdArr = (array)$fromSd['entries'];
profile_expect(isset($sdArr['1:decred:28']) && $sdArr['1:decred:28']['qualified'] === true
    && $sdArr['1:decred:28']['stage'] === '1h' && $sdArr['1:decred:28']['finalized'] === false
    && $sdArr['1:decred:28']['ghs'] === 53.25, 'clock estimates fall back to SD after reboot');
file_put_contents($ramEst, json_encode(array(
    'version' => 1, 'updated' => 1200, 'flushed' => 1000,
    'entries' => array('1:decred:28' => array(
        'board' => 1, 'algo' => 'decred', 'clock_index' => 28,
        'seconds' => 2419200, 'accepted' => 50000, 'hw' => 0, 'ghs' => 54.1, 'finalized' => true,
    )),
)));
$fromRam = bs_clock_estimates_read($ramEst, $sdEst);
$ramArr = (array)$fromRam['entries'];
profile_expect($ramArr['1:decred:28']['ghs'] === 54.1 && $ramArr['1:decred:28']['stage'] === '4w'
    && $ramArr['1:decred:28']['finalized'] === true, 'newer RAM live estimates win over older SD flush and preserve finalized 4w state');

// Regression: higher revision in RAM beats future wall-clock timestamp on SD
file_put_contents($sdEst, json_encode(array(
    'version' => 1, 'revision' => 5, 'updated' => 9999999999, 'flushed' => 9999999999,
    'entries' => array('1:decred:28' => array(
        'board' => 1, 'algo' => 'decred', 'clock_index' => 28,
        'seconds' => 3600, 'accepted' => 80, 'hw' => 0, 'ghs' => 50.0,
    )),
)));
file_put_contents($ramEst, json_encode(array(
    'version' => 1, 'revision' => 6, 'updated' => 1000, 'flushed' => 9999999999,
    'entries' => array('1:decred:28' => array(
        'board' => 1, 'algo' => 'decred', 'clock_index' => 28,
        'seconds' => 7200, 'accepted' => 160, 'hw' => 0, 'ghs' => 52.5,
    )),
)));
$revWin = bs_clock_estimates_read($ramEst, $sdEst);
$revArr = (array)$revWin['entries'];
profile_expect($revArr['1:decred:28']['ghs'] === 52.5, 'higher revision in RAM wins over future wall-clock timestamp on SD');
@unlink($sdEst); @unlink($ramEst); @rmdir($estTmp);

// Regression: moving off a ruled pool or clearing the last rule restores base_indices
$rulesWithBase = bkb_normalize_clock_rules(array(
    'version' => 1,
    'categories' => array(),
    'pools' => array('dcr-b1' => 32),
    'base_indices' => array(30, 30, 30),
    'base_experimental' => false,
));
$optsAfterRule = array(
    array('key' => 'baikal-experimental-clock-index', 'value' => true),
    array('key' => 'baikal-board-clock-index', 'value' => '30:32:30'),
);
$movedOffRule = bkb_resolve_board_clock_rules(
    array('0' => array('primary' => 'blc-b0', 'failover' => null),
          '1' => array('primary' => 'sia-b2', 'failover' => null),
          '2' => array('primary' => null, 'failover' => null)),
    $catalog, $rulesWithBase, $optsAfterRule);
profile_expect($movedOffRule['applied'] === false && $movedOffRule['changed'] === true
    && $movedOffRule['clock_indices'] === array(30, 30, 30) && $movedOffRule['experimental'] === false,
    'moving board off ruled pool restores base index instead of leaking Index 32');

$removedLastRule = bkb_normalize_clock_rules(array(
    'version' => 1,
    'categories' => array(),
    'pools' => array(),
    'base_indices' => array(28, 29, 30),
    'base_experimental' => true,
));
$afterLastRemoved = bkb_resolve_board_clock_rules($ruleAssign, $catalog, $removedLastRule, $optsAfterRule);
profile_expect($afterLastRemoved['changed'] === true
    && $afterLastRemoved['clock_indices'] === array(28, 29, 30) && $afterLastRemoved['experimental'] === true,
    'deleting last clock rule restores saved manual/profile base_indices');

// Regression: transactional rollback guards present in apply_clock_profile & save_clock_and_assignments
profile_expect(strpos($source, 'function bk_snapshot_file(') !== false
    && strpos($source, 'function bk_restore_file(') !== false
    && strpos($source, 'function bk_rollback_all(') !== false
    && strpos($source, "'set_manual_fan'") !== false,
    'multi-file profile/clock saves snapshot, share pool-settings.lock with manual fan, and check rollback');

// Regression: strict 5-algo allowlist and blake256r14 -> decred canonicalization
profile_expect(bkb_canonical_pool_algo('blake256r14') === 'decred', 'blake256r14 canonicalizes to decred');
profile_expect(bkb_canonical_pool_algo('BLAKECOIN') === 'blake256r8', 'blakecoin canonicalizes to blake256r8');
profile_expect(bkb_canonical_pool_algo('x11') === null && bkb_canonical_pool_algo('scrypt') === null, 'unsupported algos rejected');
foreach (array('x11', 'scrypt', 'sha256', 'groestl') as $unsupportedAlgo) {
    profile_expect(saved_pools_error(array('categories' => array(array(
        'id' => 'cat-bad', 'name' => 'Bad', 'algo' => $unsupportedAlgo, 'pools' => array())))) !== null,
        'saved_pools_error rejects unsupported category algo: ' . $unsupportedAlgo);
    profile_expect(saved_pools_error(array('categories' => array(array(
        'id' => 'cat-ok', 'name' => 'Ok', 'algo' => 'decred', 'pools' => array(
            array('id' => 'p1', 'name' => 'P1', 'url' => 'stratum+tcp://a.example:3332', 'algo' => $unsupportedAlgo)
        ))))) !== null, 'saved_pools_error rejects unsupported pool algo: ' . $unsupportedAlgo);
}
$r14Norm = normalize_saved_pools(array('categories' => array(
    array('id' => 'cat-dcr', 'name' => 'DCR', 'algo' => 'blake256r14', 'pools' => array(
        array('id' => 'p-dcr', 'name' => 'DCR 1', 'url' => 'stratum+tcp://dcr.example:3332', 'algo' => 'blake256r14'),
    )),
)));
profile_expect($r14Norm['categories'][0]['algo'] === 'decred'
    && $r14Norm['categories'][0]['pools'][0]['algo'] === 'decred',
    'normalize_saved_pools canonicalizes blake256r14 to decred');

// Regression: invalid UTF-8 rejected in names/URLs and write_json_file aborts without truncating
profile_expect(saved_pools_error(array('categories' => array(array(
    'id' => 'cat-utf8', 'name' => "Bad\xFFName", 'algo' => 'sia', 'pools' => array())))) !== null,
    'invalid UTF-8 category name rejected');
profile_expect(saved_pools_error(array('categories' => array(array(
    'id' => 'cat-utf8', 'name' => 'Valid', 'algo' => 'sia', 'pools' => array(
        array('id' => 'p1', 'name' => 'Ok', 'url' => "stratum+tcp://\xFF.example:3333")
    ))))) !== null, 'invalid UTF-8 pool URL rejected');
$writeStart = strpos($source, 'function bk_write_bytes_atomic(');
$writeEnd = strpos($source, 'function write_json_files(', $writeStart);
profile_expect($writeStart !== false && $writeEnd !== false, 'atomic json writer located');
eval(substr($source, $writeStart, $writeEnd - $writeStart));
$utfTmp = sys_get_temp_dir() . '/bkb-utf8-' . getmypid();
@mkdir($utfTmp, 0775, true);
$utfFile = $utfTmp . '/saved-pools.json';
file_put_contents($utfFile, '{"categories":[{"id":"orig"}]}');
profile_expect(write_json_file($utfFile, array('bad' => "\xFF\xFE")) === false,
    'write_json_file fails closed when json_encode fails on invalid UTF-8');
profile_expect(file_get_contents($utfFile) === '{"categories":[{"id":"orig"}]}',
    'failed write_json_file leaves original file intact');
$snapOk = bk_snapshot_file($utfFile);
profile_expect(!empty($snapOk['ok']) && $snapOk['exists'] === true, 'valid snapshot reports ok=true');
$snapMissing = bk_snapshot_file($utfTmp . '/absent.json');
profile_expect(!empty($snapMissing['ok']) && $snapMissing['exists'] === false, 'absent file snapshot reports ok=true, exists=false');
$rbErr = bk_rollback_error('write failed', array('ok' => false, 'failed' => array($utfFile)));
profile_expect(!empty($rbErr['rollback_failed']) && strpos($rbErr['error'], 'rollback failed') !== false,
    'rollback failure is explicitly surfaced in error response');
@unlink($utfFile); @rmdir($utfTmp);

// Regression: bkb_merge_clock_rules_base preserves base_indices across unrelated saves and rule overlays
$existingRulesWithBase = array(
    'version' => 1,
    'categories' => array(),
    'pools' => array('dcr-b1' => 32),
    'base_indices' => array(30, 30, 30),
    'base_experimental' => false,
);
$optsRuled = array(
    array('key' => 'baikal-experimental-clock-index', 'value' => true),
    array('key' => 'baikal-board-clock-index', 'value' => '30:32:30'),
);
$unrelatedSave = bkb_merge_clock_rules_base($existingRulesWithBase, $optsRuled, array(30, 32, 30), true, null, null);
profile_expect($unrelatedSave['changed'] === false && $unrelatedSave['rules']['base_indices'] === array(30, 30, 30)
    && $unrelatedSave['rules']['base_experimental'] === false,
    'unrelated Settings options save must not clobber base_indices with active rule overlay');
$board0Edit = bkb_merge_clock_rules_base($existingRulesWithBase, $optsRuled, array(26, 32, 30), true, $ruleAssign, $catalog);
profile_expect($board0Edit['changed'] === true && $board0Edit['rules']['base_indices'] === array(26, 30, 30),
    'editing board 0 while board 1 stays on ruled index 32 preserves board 1 base 30');
$rulesNoBaseYet = array('version' => 1, 'categories' => array(), 'pools' => array('dcr-b1' => 32));
$optsStock = array(array('key' => 'baikal-options', 'value' => '400:40:55'));
$switchedToRuled = bkb_merge_clock_rules_base($rulesNoBaseYet, $optsStock, array(30, 32, 30), true, $ruleAssign, $catalog);
profile_expect($switchedToRuled['rules']['base_indices'] === array(30, 30, 30)
    && $switchedToRuled['rules']['base_experimental'] === false,
    'saving inline board switch to ruled pool preserves pre-rule base 30 instead of saving 32 as base');

// Regression: save_clock_rules strips client-supplied base_indices
profile_expect(strpos($source, "unset(\$rule_input['base_indices'], \$rule_input['base_experimental']);") !== false,
    'save_clock_rules strips client-supplied base_indices before normalization');

// Regression: missing base_indices with already-overlaid options never bakes overlay as base
$alreadyOverlaidSave = bkb_merge_clock_rules_base($rulesNoBaseYet, $optsRuled, array(30, 32, 30), true, $ruleAssign, $catalog);
profile_expect($alreadyOverlaidSave['changed'] === false,
    'unrelated save with missing base_indices does not invent base from already-overlaid options');
$alreadyOverlaidEditB0 = bkb_merge_clock_rules_base($rulesNoBaseYet, $optsRuled, array(26, 32, 30), true, $ruleAssign, $catalog);
profile_expect($alreadyOverlaidEditB0['changed'] === true && $alreadyOverlaidEditB0['rules']['base_indices'] === array(26, 30, 30),
    'editing board 0 when rules lacked base_indices defaults already-overlaid board 1 base to 30, not 32');

// Regression: sibling blend mixing 4w finalized + 1h provisional never labels 4w finalized
$mixedSibEstimates = array(
    'version' => 1,
    'min_seconds' => 3600,
    'entries' => array(
        '0:decred:20' => array('board' => 0, 'algo' => 'decred', 'clock_index' => 20, 'ghs' => 44.0, 'seconds' => 2419200, 'accepted' => 50000, 'stage' => '4w', 'finalized' => true, 'qualified' => true),
        '1:decred:20' => array('board' => 1, 'algo' => 'decred', 'clock_index' => 20, 'ghs' => 42.0, 'seconds' => 3600, 'accepted' => 200, 'stage' => '1h', 'finalized' => false, 'qualified' => true),
    ),
);
$mixedSibResult = bs_clock_estimates_personal($mixedSibEstimates, 2, 'decred', array('ExperimentalClock' => true, 'SentClockIndex' => 20, 'CommandVerified' => true));
profile_expect($mixedSibResult !== null && $mixedSibResult['stage'] === '1h' && $mixedSibResult['finalized'] === false,
    'sibling blend with mixed 4w finalized and 1h provisional uses weakest stage and finalized=false');
$allFinalSibEstimates = array(
    'version' => 1,
    'min_seconds' => 3600,
    'entries' => array(
        '0:decred:20' => array('board' => 0, 'algo' => 'decred', 'clock_index' => 20, 'ghs' => 44.0, 'seconds' => 2419200, 'accepted' => 50000, 'stage' => '4w', 'finalized' => true, 'qualified' => true),
        '1:decred:20' => array('board' => 1, 'algo' => 'decred', 'clock_index' => 20, 'ghs' => 42.0, 'seconds' => 2419200, 'accepted' => 50000, 'stage' => '4w', 'finalized' => true, 'qualified' => true),
    ),
);
$allFinalSibResult = bs_clock_estimates_personal($allFinalSibEstimates, 2, 'decred', array('ExperimentalClock' => true, 'SentClockIndex' => 20, 'CommandVerified' => true));
profile_expect($allFinalSibResult !== null && $allFinalSibResult['stage'] === '4w' && $allFinalSibResult['finalized'] === true,
    'sibling blend where all contributors are 4w finalized reports stage=4w and finalized=true');

// Regression: pool_algorithm returns null for unsupported algo and legacy load allows safe edit/removal
profile_expect(pool_algorithm(array('id' => 'p-bad', 'algo' => 'x11'), array('algo' => 'x11')) === null,
    'pool_algorithm returns null for unsupported algorithm instead of raw string');
profile_expect(pool_algorithm(array('id' => 'p-bad', 'algo' => 'x11'), array('algo' => 'blake256r8')) === null,
    'pool_algorithm returns null when pool algo is unsupported even under a valid category algo');
profile_expect(saved_pools_error(array('categories' => array(array(
    'id' => 'cat-leg', 'name' => 'Legacy', 'algo' => 'x11', 'pools' => array(
        array('id' => 'p-leg', 'name' => 'Leg 1', 'url' => 'stratum+tcp://leg.example:3333', 'algo' => 'x11')
    )))), true) === null,
    'saved_pools_error with allow_legacy_algo accepts safe alphanumeric legacy algo token');
profile_expect(saved_pools_error(array('categories' => array(array(
    'id' => 'cat-xss', 'name' => 'Legacy', 'algo' => '<script>', 'pools' => array()))), true) !== null,
    'saved_pools_error with allow_legacy_algo still rejects unsafe characters in algo');

// Regression: server-side reconciliation of deleted rule on combined save
// and missing-base resolve never baking an already-overlaid live index into base_indices.
$delRuleState = array(
    'version' => 1, 'categories' => array(), 'pools' => array('dcr-b1' => 32),
    'base_indices' => array(30, 30, 30), 'base_experimental' => false,
);
$oldOptsStale = array(
    array('key' => 'baikal-experimental-clock-index', 'value' => true),
    array('key' => 'baikal-board-clock-index', 'value' => '28:32:30'),
);
$recDeleted = bkb_reconcile_combined_clock_save(
    $delRuleState, $oldOptsStale, array(28, 32, 30), true, 'individual', 'individual', $ruleAssign, $catalog
);
profile_expect($recDeleted['reconciled'] === true && $recDeleted['clock_indices'] === array(30, 32, 30),
    'deleted rule board not explicitly edited reconciles back to base 30 instead of carrying 28');
$recExplicit = bkb_reconcile_combined_clock_save(
    $delRuleState, $oldOptsStale, array(26, 32, 30), true, 'individual', 'individual', $ruleAssign, $catalog
);
profile_expect($recExplicit['clock_indices'] === array(26, 32, 30),
    'explicit board clock edit is preserved during combined save reconciliation');
$noBaseResolve = bkb_resolve_board_clock_rules($ruleAssign, $catalog, $rulesNoBaseYet, $optsRuled);
profile_expect($noBaseResolve['changed'] === false && $noBaseResolve['base_indices'] === array(30, 30, 30),
    'missing-base rule resolve never seeds base_indices from an already-overlaid rule value');

// Regression: pool-only switch onto a pool ruled at stock 30 (while other boards are 30)
// produces stock effective options without wiping saved base_indices [26, 30, 30].
$r5Rules = array(
    'version' => 1, 'categories' => array(), 'pools' => array('blc-b0' => 30, 'dcr-b1' => 28),
    'base_indices' => array(26, 30, 30), 'base_experimental' => true,
);
$r5OldOpts = array(
    array('key' => 'baikal-experimental-clock-index', 'value' => true),
    array('key' => 'baikal-board-clock-index', 'value' => '28:30:30'),
);
$r5AssignRule30 = array(
    '0' => array('primary' => 'blc-b0', 'failover' => null),
    '1' => array('primary' => null, 'failover' => null),
    '2' => array('primary' => null, 'failover' => null),
);
$r5Reconciled = bkb_reconcile_combined_clock_save(
    $r5Rules, $r5OldOpts, array(30, 30, 30), false, 'individual', 'individual',
    $r5AssignRule30, $catalog, false, array(false, false, false)
);
profile_expect($r5Reconciled['clock_indices'] === array(30, 30, 30) && $r5Reconciled['experimental'] === false,
    'pool-only switch onto rule-30 pool keeps effective options at stock 30');
$r5Merged = bkb_merge_clock_rules_base(
    $r5Rules, $r5OldOpts, array(30, 30, 30), false,
    $r5AssignRule30, $catalog, false, array(false, false, false)
);
profile_expect($r5Merged['rules']['base_indices'] === array(26, 30, 30) && $r5Merged['rules']['base_experimental'] === true,
    'pool-only switch onto rule-30 pool preserves saved base_indices [26,30,30] and base_experimental=true');
$r5ExplicitReset = bkb_merge_clock_rules_base(
    $r5Rules, $r5OldOpts, array(30, 30, 30), false,
    $r5AssignRule30, $catalog, true, array(true, true, true)
);
profile_expect($r5ExplicitReset['rules']['base_indices'] === array(30, 30, 30) && $r5ExplicitReset['rules']['base_experimental'] === false,
    'explicit Default reset clears saved base_indices to [30,30,30] and base_experimental=false');

// Regression: post-rename dir-sync failure sets $published=true
// and bk_restore_file restores original bytes cleanly even while dir sync fails.
if (!function_exists('posix_geteuid') || posix_geteuid() !== 0) {
    $syncDir = sys_get_temp_dir() . '/bkb-dirsync-test-' . getmypid();
    @mkdir($syncDir, 0755, true);
    $syncFile = $syncDir . '/options.json';
    file_put_contents($syncFile, '{"original":1}');
    $snap = bk_snapshot_file($syncFile);
    chmod($syncDir, 0300);
    $pub = false;
    try {
        $ok = bk_write_bytes_atomic($syncFile, '{"new":2}', 0664, true, $pub);
        profile_expect($ok === false && $pub === true,
            'post-rename dir-sync failure returns false and marks published=true');
        $rb = bk_rollback_all(array(array($syncFile, $snap)));
        profile_expect(!empty($rb['ok']), 'bk_rollback_all restores published file despite failing dir-sync');
    } finally {
        chmod($syncDir, 0755);
    }
    profile_expect(file_get_contents($syncFile) === '{"original":1}',
        'post-rename dir-sync rollback leaves exact pre-save bytes on disk');
    @unlink($syncFile);
    @rmdir($syncDir);
    echo "PASS post-rename dir-sync fault-injection rollback (f_blakestream)\n";
}

echo "PASS versioned clock profiles, legacy migration, V2 multi-algo schema, rules, estimates and strict indices\n";
