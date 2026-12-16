<?php
require_once __DIR__ . '/inc/web-auth.php';
require_once __DIR__ . '/inc/web-security.php';
require_once __DIR__ . '/inc/boot-status.php';
bs_secure_session_start();
if (!isset($_SESSION['_logged_'])) $_SESSION['_logged_'] = false;

$bootState = bs_boot_check_state();
if (!empty($bootState['checking'])) {
    http_response_code(503);
    header('Retry-After: 3');
    header('X-BKB-Boot-Check: 1');
    echo 0;
    return;
}

$configUipwd = '/opt/scripta/etc/uipasswd';
$securityLog = '/opt/scripta/var/security.log';
$throttlePath = bs_web_auth_throttle_path($securityLog);

if (!array_key_exists('userPassword', $_POST)) {
    echo 0;
    return;
}

$throttle = bs_web_auth_throttle_reserve($throttlePath, $_SERVER);
if (!$throttle['allowed']) {
    $retryAfter = max(1, (int)$throttle['retry_after']);
    http_response_code(429);
    header('Retry-After: ' . $retryAfter);
    $success = false;
} else {
    $password = $_POST['userPassword'];
    $success = bs_web_auth_check($configUipwd, $password);
    if ($success) {
        $success = session_regenerate_id(true);
        if ($success) {
            unset($_SESSION['web_csrf']);
            $_SESSION['_logged_'] = true;
            if (!bs_web_auth_throttle_record($throttlePath, $_SERVER, true, null, $throttle['reserved_ts'])) {
                error_log('Web authentication throttle reset failed');
            }
        }
    }
    if (!bs_web_auth_log($securityLog, $success, $_SERVER, $password)) {
        error_log('Web authentication audit update failed');
    }
}
echo $success ? 1 : 0;
