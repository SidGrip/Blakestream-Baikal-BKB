<?php
require dirname(__DIR__) . '/overlay/var/www/inc/firmware-identity.php';

function expect_identity($condition, $message) {
    if (!$condition) {
        fwrite(STDERR, 'FAIL: ' . $message . "\n");
        exit(1);
    }
}

$md5 = '0e8467eddabf589ad94549a8d572c759';
$v2_md5 = 'f3970aba479665c8677b75135eb2698b';
$v2_dev_md5 = 'baaa6c44cafaa87ebbf0ebc34804fb2b';
$current_releases = array(
    '18babe0c4c67d9146e230f9dc423f2f2' => true,
    $v2_md5 => true,
);
$mixed_algo_hashes = array(
    $v2_md5 => true,
    $v2_dev_md5 => true,
);
$dev_labels = array(
    '0e8467eddabf589ad94549a8d572c759' => 'CUSTOM V1 (development)',
    $v2_dev_md5 => 'CUSTOM V2 (development)',
);
foreach (bkb_firmware_clock_images() as $img_md5 => $label) {
    foreach (array($img_md5, strtoupper($img_md5)) as $hash) {
        $record = array('identity' => $label, 'chip_md5' => $hash, 'at' => 1234);
        $expected = $record;
        $current = isset($current_releases[$img_md5]);
        $mixed = isset($mixed_algo_hashes[$img_md5]);
        $is_dev = isset($dev_labels[$img_md5]);
        if ($is_dev) $expected['identity'] = $dev_labels[$img_md5];
        expect_identity(bkb_firmware_supports_clocks($record), 'supported image accepted: ' . $label);
        expect_identity(bkb_firmware_supports_mixed_algo($record) === $mixed, 'mixed algo gated to V2/V2-dev: ' . $img_md5);
        expect_identity(bkb_firmware_is_current($record) === $current, 'release distinguished by hash, not reused label');
        expect_identity(bkb_firmware_is_dev($record) === $is_dev, 'dev flag matches image hash: ' . $img_md5);
        expect_identity(bkb_firmware_display_record($record) === $expected,
            'label normalized without changing verification time/hash');
        expect_identity($record['identity'] === $label, 'original record left unchanged');
    }
}
foreach (array(
    null, false, '', array(),
    array('identity' => 'CUSTOM V1'),
    array('chip_md5' => $md5),
    array('identity' => 'CUSTOM V1', 'chip_md5' => 'wrong'),
    array('identity' => 'CUSTOM V2', 'chip_md5' => '18babe0c4c67d9146e230f9dc423f2f2'),
    array('identity' => 'CUSTOM V2', 'chip_md5' => '0e8467eddabf589ad94549a8d572c759'),
    array('identity' => 'CUSTOM V1', 'chip_md5' => $v2_md5),
    array('identity' => 'CUSTOM V1', 'chip_md5' => $v2_dev_md5),
    array('identity' => 'CUSTOM V2 (development)', 'chip_md5' => $v2_dev_md5),
    array('identity' => 'CUSTOM v1', 'chip_md5' => 'wrong'),
    array('identity' => 'CUSTOM v1', 'chip_md5' => $md5),
    array('identity' => 'CUSTOM V1', 'chip_md5' => array($md5)),
    array('identity' => array('CUSTOM V1'), 'chip_md5' => $md5),
    array('identity' => 'STOCK', 'chip_md5' => $md5),
    array('identity' => 'STOCK', 'chip_md5' => $v2_md5),
    array('identity' => 'CUSTOM v11', 'chip_md5' => $md5),
    array('identity' => 'CUSTOM v11', 'chip_md5' => 'c6d7b77d7bd2b3ca92ee289f848aab9a'),
    array('identity' => 'STOCK', 'chip_md5' => 'd5f844be2952fd713717a71a67e2be61'),
) as $record) {
    expect_identity(!bkb_firmware_is_current($record), 'invalid or older record cannot enable current firmware');
    expect_identity(!bkb_firmware_supports_clocks($record), 'invalid label/hash pair cannot enable clocks');
    expect_identity(!bkb_firmware_supports_mixed_algo($record), 'invalid label/hash pair cannot enable mixed algo');
    expect_identity(bkb_firmware_display_record($record) === $record, 'older/unknown record preserved');
}

$root = dirname(__DIR__);
foreach (array('f_dev.php', 'f_settings.php') as $file) {
    $source = file_get_contents($root . '/overlay/var/www/' . $file);
    expect_identity(strpos($source, "require_once __DIR__ . '/inc/firmware-identity.php';") !== false,
        $file . ' loads shared identity validation');
    expect_identity(strpos($source, 'bkb_firmware_supports_clocks(') !== false,
        $file . ' uses compatible identity validation');
}
foreach (array('f_blakestream.php', 'f_status.php') as $file) {
    $source = file_get_contents($root . '/overlay/var/www/' . $file);
    expect_identity(strpos($source, "require_once __DIR__ . '/inc/firmware-identity.php';") !== false,
        $file . ' loads shared identity validation');
    expect_identity(strpos($source, 'bkb_firmware_supports_mixed_algo(') !== false,
        $file . ' checks paired V2 identity for mixed algo');
}
expect_identity(md5_file($root . '/overlay/opt/scripta/firmware/custom.bin') === '18babe0c4c67d9146e230f9dc423f2f2',
    'staged V1 release image pinned');
expect_identity(hash_file('sha256', $root . '/overlay/opt/scripta/firmware/custom.bin') ===
    'd2a1a66db73e8fb95cc482962b64011226ded70f107eb6301808aef65e076c8a', 'V1 release SHA256');
expect_identity(hash_file('sha256', $root . '/firmware-custom/build/bkb-stm32f407-flash-clockmod-v1.bin') ===
    'd2a1a66db73e8fb95cc482962b64011226ded70f107eb6301808aef65e076c8a', 'reference matches V1 release');
expect_identity(md5_file($root . '/overlay/opt/scripta/firmware/custom-v2.bin') === $v2_md5,
    'staged V2 release image pinned');
expect_identity(hash_file('sha256', $root . '/overlay/opt/scripta/firmware/custom-v2.bin') ===
    '3f3e4f292ac91045235212754b4248f1c86ba5c93b007145d57e82e643b5f969', 'V2 release SHA256');
expect_identity(hash_file('sha256', $root . '/firmware-custom/build/bkb-stm32f407-flash-clockmod-v2.bin') ===
    '3f3e4f292ac91045235212754b4248f1c86ba5c93b007145d57e82e643b5f969', 'reference matches V2 release');
expect_identity(!file_exists($root . '/overlay/opt/scripta/firmware/custom-v2-dev.bin'),
    'development V2 image is not staged in shipped SD overlay');
expect_identity(bkb_firmware_custom_variant('v2-dev') === null,
    'development V2 image is not a web-flashable variant');
expect_identity(bkb_firmware_custom_variant('v1') !== null && bkb_firmware_custom_variant('v2') !== null,
    'release V1 and V2 remain web-flashable variants');
if (file_exists($root . '/firmware-custom/build/bkb-stm32f407-flash-clockmod-v2-dev.bin')) {
    expect_identity(hash_file('sha256', $root . '/firmware-custom/build/bkb-stm32f407-flash-clockmod-v2-dev.bin') ===
        'a909c020140856d042bd6b60045d3aeaf08ccdab50e5699ea2dede83321aa87a', 'local V2 dev build matches expected SHA256');
}
echo "Firmware identity: V1 and V2 release images pinned, V2-dev read-only recognition only (not staged in SD overlay) PASS\n";
