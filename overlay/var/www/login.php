<?php
// Blakestream-GaintB login page (rebranded from factory Baikal Scripta).
// The factory version fetched a remote banner image from the now-dead vendor
// host on every request, producing PHP warnings. We render a local
// frosted-glass banner and lockscreen instead.

require_once __DIR__ . '/inc/web-security.php';
require_once __DIR__ . '/inc/boot-status.php';
bs_secure_session_start();
$loginTarget = isset($_GET['network']) && $_GET['network'] === '1' ? 'index.php#/settings?section=network' : 'index.php';
$alreadyLogged = isset($_SESSION['_logged_']) && ($_SESSION['_logged_'] === true);
$bootCheck = bs_boot_check_state();
$bootChecking = !empty($bootCheck['checking']);
if ($alreadyLogged && !$bootChecking) {
        header('location: ' . $loginTarget);
        exit();
}
$bootSubLine1 = (isset($bootCheck['reason']) && $bootCheck['reason'] === 'hardware_swap')
        ? 'New miner hardware detected'
        : 'First-boot check';
$bootSubLine2 = 'Verifying Bridge Chip - Before Sign-In';
$bootStage = !empty($bootCheck['stage']) ? $bootCheck['stage'] : 'Checking bridge chip firmware...';
$bootElapsed = (isset($bootCheck['elapsed']) && is_numeric($bootCheck['elapsed'])) ? max(0, (int)$bootCheck['elapsed']) : null;
?>
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Blakestream-GaintB v2.4 &mdash; Sign In</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="description" content="Blakestream miner controller">
  <meta name="author" content="Blakestream">
  <link rel="shortcut icon" type="image/x-icon" href="img/favicon.ico" />
  <link href="css/bootstrap.min.css" rel="stylesheet">
  <link href="css/font-awesome.min.css" rel="stylesheet">
  <link rel="stylesheet" href="css/ionicons.min.css">
  <link rel="stylesheet" href="css/AdminLTE.min.css">
  <link href="css/alertify.css" rel="stylesheet">
  <link href="css/blakestream-dark.css?v=v24-multi-algo-97" rel="stylesheet">
  <script src="js/blakestream-theme.js?v=wifi-ui-1"></script>
</head>
<body class="hold-transition lockscreen bs-login-page bs-dark">
<script>window.BlakestreamTheme.init();</script>
  <header class="blakestream-banner">
    <h1><b>Blake</b>stream<span class="bs-banner-sub">-GaintB</span></h1>
    <p>Custom firmware for Baikal BK-B &mdash; v2.4</p>
    <button class="bs-theme-toggle bs-login-theme-btn" type="button"
      aria-label="Toggle dark / light mode" data-tip="Toggle dark / light mode"
      onclick="if(window.BlakestreamTheme){window.BlakestreamTheme.toggle();}else{document.body.classList.toggle('bs-dark');try{localStorage.setItem('bsTheme',document.body.classList.contains('bs-dark')?'dark':'light');}catch(e){}}">☾</button>
  </header>

  <main class="bs-login-main">
    <div class="lockscreen-wrapper">
      <div class="lockscreen-logo">
        <span><b>Baikal</b> BK-B Controller</span>
      </div>

      <div id="bsBootVerifyPanel" class="bs-login-boot-verify"<?php echo $bootChecking ? '' : ' style="display:none;"'; ?>>
        <div class="bs-login-boot-head">
          <span class="bs-spinner" aria-hidden="true"></span>
          <span class="bs-login-boot-title">Verifying Bridge Firmware</span>
          <span id="bsBootVerifyElapsed" class="bs-login-boot-elapsed"><?php echo ($bootElapsed !== null && $bootElapsed > 0) ? ($bootElapsed . 's') : ''; ?></span>
        </div>
        <p id="bsBootVerifySub" class="bs-login-boot-sub">
          <span id="bsBootVerifySubLine1" class="bs-login-boot-sub-line"><?php echo htmlspecialchars($bootSubLine1, ENT_QUOTES, 'UTF-8'); ?></span>
          <span id="bsBootVerifySubLine2" class="bs-login-boot-sub-line"><?php echo htmlspecialchars($bootSubLine2, ENT_QUOTES, 'UTF-8'); ?></span>
        </p>
        <p id="bsBootVerifyStage" class="bs-login-boot-stage" role="status" aria-live="polite" aria-atomic="true"><?php echo htmlspecialchars($bootStage, ENT_QUOTES, 'UTF-8'); ?></p>
        <p class="bs-login-boot-note">This read-only check takes about 20 seconds.</p>
        <p class="bs-login-boot-warning">Do not power off</p>
      </div>

      <div id="bsLoginFormWrap"<?php echo $bootChecking ? ' style="display:none;"' : ''; ?>>
        <div class="lockscreen-item">
          <form class="lockscreen-credentials" name="formLogin" id="formLogin" method="post" autocomplete="off">
            <label class="sr-only" for="userPassword">Password</label>
            <div class="input-group">
              <input type="password" placeholder="Password" id="userPassword" name="userPassword"
                     class="form-control" autocomplete="current-password" autofocus>
              <div class="input-group-btn">
                <button class="btn" id="loginbutton" type="button" aria-label="Sign in">
                  <svg class="bs-login-arrow" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <line x1="3" y1="8" x2="13" y2="8"></line>
                    <polyline points="8.5 3.5 13 8 8.5 12.5"></polyline>
                  </svg>
                </button>
              </div>
            </div>
          </form>
        </div>

        <div id="bsLoginError" class="bs-login-error" role="alert" aria-live="assertive" style="display:none;"></div>
      </div>
    </div>
  </main>

  <footer class="bs-login-footer">
    <div class="container text-center">
      <p>
        <a href='https://github.com/SidGrip/Blakestream-Baikal-BKB' target='_blank' rel='noopener noreferrer'>Blakestream-GaintB v2.4</a>
        &middot; Based on Baikal&rsquo;s fork of <a href='http://www.lateralfactory.com/' target='_blank' rel='noopener noreferrer'>Lateral Factory</a>&rsquo;s <a href='http://www.lateralfactory.com/scripta/' target='_blank' rel='noopener noreferrer'>Scripta</a>
        &middot; GPLv3
      </p>
    </div>
  </footer>
  <script src="js/alertify.min.js"></script>
  <script src="js/blakestream-alertify-safe.js?v=20261024-text-only"></script>
  <script src="js/jquery.min.js"></script>
  <script src="js/network-login.js?v=20260929-network-compact"></script>
  <script src="js/bootstrap.min.js"></script>
  <script>
      $(document).ready(function() {
		var $form = $('#formLogin');
		var $pass = $('#userPassword');
		var $btn = $('#loginbutton');
		var $err = $('#bsLoginError');
		var $bootPanel = $('#bsBootVerifyPanel');
		var $bootSubLine1 = $('#bsBootVerifySubLine1');
		var $bootSubLine2 = $('#bsBootVerifySubLine2');
		var $bootStage = $('#bsBootVerifyStage');
		var $bootElapsed = $('#bsBootVerifyElapsed');
		var $loginWrap = $('#bsLoginFormWrap');
		var loginTarget = <?php echo json_encode($loginTarget); ?>;
		var alreadyLogged = <?php echo $alreadyLogged ? 'true' : 'false'; ?>;
		var bootChecking = <?php echo $bootChecking ? 'true' : 'false'; ?>;
		function monotonicNowMs() {
			if (window.performance && typeof window.performance.now === 'function') {
				return window.performance.now();
			}
			return Date.now ? Date.now() : (new Date().getTime());
		}

		var bootPollTimer = null;
		var bootFailCount = 0;
		var bootWatchStart = monotonicNowMs();
		var lastBootSub1 = $bootSubLine1.text();
		var lastBootStage = $bootStage.text();
		var busy = false;

		function showError(msg) {
			$err.text(msg).show();
		}

		function clearError() {
			$err.hide().text('');
		}

		function bootSubLine1ForReason(reason) {
			return (reason === 'hardware_swap')
				? 'New miner hardware detected'
				: 'First-boot check';
		}

		function finishBootCheck(timedOut) {
			if (bootPollTimer) {
				clearTimeout(bootPollTimer);
				bootPollTimer = null;
			}
			bootChecking = false;
			if (alreadyLogged) {
				bsNetworkLoginRedirect(loginTarget);
				return;
			}
			$bootPanel.hide();
			$loginWrap.show();
			if (timedOut) {
				showError("Bridge check status could not be confirmed. You may try signing in; sign-in will stay paused if the check is still active.");
			} else {
				clearError();
			}
			$pass.focus();
		}

		function pollBootStatus() {
			if (!bootChecking) return;
			if ((monotonicNowMs() - bootWatchStart) > 185000) {
				finishBootCheck(true);
				return;
			}
			$.ajax({
				type: "GET",
				url: "f_boot_status.php",
				dataType: "json",
				cache: false,
				timeout: 5000,
				success: function(data) {
					bootFailCount = 0;
					if (!data || !data.checking) {
						finishBootCheck(false);
						return;
					}
					var nextSub1 = bootSubLine1ForReason(data.reason);
					if (nextSub1 !== lastBootSub1) {
						lastBootSub1 = nextSub1;
						$bootSubLine1.text(nextSub1);
					}
					var nextStage = data.stage || 'Checking bridge chip firmware...';
					if (nextStage !== lastBootStage) {
						lastBootStage = nextStage;
						$bootStage.text(nextStage);
					}
					if (data.elapsed === null || data.elapsed === undefined || data.elapsed === '') {
						$bootElapsed.text('');
					} else {
						var sec = parseInt(data.elapsed, 10);
						$bootElapsed.text((sec >= 0 && !isNaN(sec)) ? (sec + 's') : '');
					}
					bootPollTimer = setTimeout(pollBootStatus, 1000);
				},
				error: function() {
					bootFailCount += 1;
					if (bootFailCount >= 6) {
						finishBootCheck(true);
						return;
					}
					bootPollTimer = setTimeout(pollBootStatus, 1500);
				}
			});
		}

		function startBootCheckWatch(immediate) {
			bootChecking = true;
			bootFailCount = 0;
			bootWatchStart = monotonicNowMs();
			clearError();
			$loginWrap.hide();
			$bootPanel.show();
			if (bootPollTimer) {
				clearTimeout(bootPollTimer);
				bootPollTimer = null;
			}
			if (immediate) {
				pollBootStatus();
			} else {
				bootPollTimer = setTimeout(pollBootStatus, 1000);
			}
		}

		function submitLogin() {
			if (busy || bootChecking) return;
			busy = true;
			clearError();
			$btn.prop('disabled', true);
			var sData = $form.serialize();
			$.ajax({
				type: "POST",
				url: "f_login.php",
				data: sData,
				timeout: 15000,
				success: function(returnMessage) {
					if (returnMessage == 1) {
						bsNetworkLoginRedirect(loginTarget);
					} else {
						busy = false;
						$btn.prop('disabled', false);
						showError("Incorrect password");
						$pass.focus().select();
					}
				},
				error: function(xhr, status) {
					busy = false;
					$btn.prop('disabled', false);
					if (xhr && xhr.status === 503 && xhr.getResponseHeader && xhr.getResponseHeader('X-BKB-Boot-Check') === '1') {
						startBootCheckWatch(true);
						return;
					}
					if (xhr && xhr.status === 429) {
						var retry = parseInt(xhr.getResponseHeader && xhr.getResponseHeader('Retry-After'), 10);
						showError((retry > 0)
							? ("Too many failed attempts. Try again in " + retry + "s.")
							: "Too many failed attempts. Please wait and try again.");
					} else if (status === 'timeout') {
						showError("Login request timed out. Please try again.");
					} else {
						showError("Unable to reach controller. Please try again.");
					}
					$pass.focus();
				}
			});
		}

		$form.on('submit', function(e) {
			e.preventDefault();
			return false;
		});

		$pass.on('input', clearError);

		$pass.on('keydown', function(e) {
			if (e.which == 13) {
				e.preventDefault();
				e.stopPropagation();
				return false;
			}
		});

		$btn.on('click', function(e) {
			e.preventDefault();
			submitLogin();
		});

		if (bootChecking) {
			startBootCheckWatch(false);
		}
	});
  </script>
</body>
</html>
