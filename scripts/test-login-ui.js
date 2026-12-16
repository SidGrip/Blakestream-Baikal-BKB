'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const web = path.join(__dirname, '..', 'overlay/var/www');
const login = fs.readFileSync(path.join(web, 'login.php'), 'utf8');
const css = fs.readFileSync(path.join(web, 'css/blakestream-dark.css'), 'utf8');

const indexPhp = fs.readFileSync(path.join(web, 'index.php'), 'utf8');

// Pre-paint theme & original lockscreen layout with frosted-glass styling
assert(login.includes('css/blakestream-dark.css?v=v24-multi-algo-97'), 'login loads bumped frosted-glass stylesheet');
assert(indexPhp.includes('css/blakestream-dark.css?v=v24-multi-algo-97'), 'index.php matches bumped stylesheet cache tag');
assert(login.includes('js/blakestream-theme.js?v=wifi-ui-1'), 'login loads pre-paint theme script');
assert(/<body[^>]*class="[^"]*lockscreen bs-login-page bs-dark/.test(login), 'login body keeps lockscreen shell and defaults to dark glass');
assert(login.indexOf('</head>') < login.indexOf('<body'), 'body follows head cleanly');
assert(!/<\/head>[\s\S]*?<div[\s\S]*?<body/.test(login), 'no stray markup outside <body>');
assert(login.includes('window.BlakestreamTheme.init();'), 'pre-paint theme init runs inside body');
assert(login.includes('class="blakestream-banner"'), 'login preserves original Blakestream banner');
assert(login.includes('class="bs-theme-toggle bs-login-theme-btn"'), 'login banner exposes dark/light theme toggle');

// Original compact lockscreen layout with Baikal BK-B Controller heading + inline password bar + arrow button
assert(login.includes('<div class="lockscreen-logo">') && login.includes('<span><b>Baikal</b> BK-B Controller</span>'),
  'login displays Baikal BK-B Controller heading in lockscreen logo');
assert(!login.includes('Multi-algorithm miner dashboard'),
  'login omits extra subtitle under heading');
assert(login.includes('<div class="lockscreen-item">') && login.includes('<form class="lockscreen-credentials"'),
  'login preserves original compact inline lockscreen-item bar');
assert(login.includes('<label class="sr-only" for="userPassword">Password</label>'), 'password input has accessible sr-only label');
assert(login.includes('id="formLogin"') && login.includes('id="userPassword"') && login.includes('id="loginbutton"'),
  'auth form element IDs remain intact');
assert(login.includes('class="bs-login-arrow"') && login.includes('<svg class="bs-login-arrow"'), 'inline SVG arrow submit button preserved without webfont lazy-load dependency');
assert(login.includes('id="bsLoginError"') && login.includes('role="alert"'), 'accessible inline error alert present');
assert(login.includes('url: "f_login.php"') && login.includes('bsNetworkLoginRedirect('),
  'login posts to f_login.php and preserves network redirect helper');
assert(login.includes('timeout: 15000'), 'login POST uses finite timeout so stalled requests restore arrow button');
assert(login.includes('xhr.status === 429') && login.includes("getResponseHeader('Retry-After')"),
  'login surfaces server-side rate-limit Retry-After guidance');
const keydownBlock = login.slice(login.indexOf("$pass.on('keydown'"), login.indexOf("$btn.on('click'"));
const submitBlock = login.slice(login.indexOf("$form.on('submit'"), login.indexOf("$pass.on('input'"));
const clickBlock = login.slice(login.indexOf("$btn.on('click'"));
assert(/e\.which == 13[\s\S]*?return false;/.test(keydownBlock) && !keydownBlock.includes('submitLogin()'),
  'Enter key in password field is blocked (explicit button click required)');
assert(!submitBlock.includes('submitLogin()'),
  'form submit event does not bypass explicit button click');
assert(clickBlock.includes('submitLogin()'),
  'arrow button click invokes submitLogin');
assert(login.includes("$_GET['network'] === '1'") && login.includes('index.php#/settings?section=network'),
  'network redirect allowlist preserved');
assert(!login.includes('networkConfirm'), 'login cannot confirm network changes');
assert(!login.includes('http://image.baikalminer.com'), 'dead factory banner URL absent');
assert(!/https?:\/\/[^'"]*(?:fonts\.googleapis|cdnjs|jsdelivr|unpkg)/.test(login), 'no external CDN or font requests');
assert(!login.includes('<style'), 'login styles live in shared cached stylesheet');

// Dark & light frosted-glass CSS rules with reduced-transparency fallback
assert(css.includes('body.bs-login-page') && css.includes('body.bs-dark.bs-login-page'),
  'light and dark frosted-glass login canvas rules present');
assert(css.includes('body.bs-login-page .lockscreen-item') && css.includes('backdrop-filter: blur(18px) saturate(145%)'),
  'frosted-glass lockscreen-item blur present');
assert(css.includes('body.bs-login-page .blakestream-banner,\n    body.bs-login-page .lockscreen-item,\n    .bs-login-footer'),
  'prefers-reduced-transparency fallback covers login surfaces');

assert(css.includes('body.bs-login-page .lockscreen-credentials .form-control::placeholder {\n    color: var(--bs-text-muted);\n    opacity: 1;'),
  'login placeholder uses full muted text opacity so light mode stays >=4.5:1 WCAG AA');

// Boot-time chip verification panel hides login form until verification finishes
assert(login.includes('id="bsBootVerifyPanel"') && login.includes('id="bsLoginFormWrap"'),
  'login renders boot-time chip verification panel alongside login form wrapper');
assert(login.includes('id="bsBootVerifySubLine1"') && login.includes('id="bsBootVerifySubLine2"') &&
  login.includes('Verifying Bridge Chip - Before Sign-In'),
  'boot verification panel renders centered two-line subtitle');
assert(login.includes('url: "f_boot_status.php"') && login.includes("getResponseHeader('X-BKB-Boot-Check') === '1'"),
  'login polls f_boot_status.php and handles 503 boot-check header');
assert(login.includes('class="bs-spinner"') && login.includes('Verifying Bridge Firmware'),
  'boot verification panel uses smooth spinner and clear heading');
assert(css.includes('.bs-login-boot-verify') && css.includes('body.bs-login-page .bs-login-boot-verify'),
  'frosted-glass and reduced-transparency CSS rules cover boot verification panel');
assert(!css.includes('--bs-glass-panel') && !css.includes('--bs-shadow-panel'),
  'boot verification card never references undefined --bs-glass-panel or --bs-shadow-panel CSS variables');
assert(css.includes('background-color: var(--bs-glass-bg);') && css.includes('box-shadow: var(--bs-shadow-card), var(--bs-glass-rim);'),
  'boot verification card uses defined --bs-glass-bg and --bs-shadow-card tokens');
assert(!/<div id="bsBootVerifyPanel"[^>]*aria-live/.test(login) &&
  /<p id="bsBootVerifyStage"[^>]*role="status"[^>]*aria-live="polite"[^>]*aria-atomic="true"/.test(login),
  'ARIA polite live region is scoped strictly to #bsBootVerifyStage outside the ticking elapsed timer');
assert(login.includes('window.performance.now'),
  'browser boot-check watchdog uses monotonic performance.now() when available');
assert(login.includes('class="bs-login-boot-warning">Do not power off</p>') && css.includes('.bs-login-boot-warning'),
  'boot verification panel highlights Do not power off in a centered red warning');
assert(css.includes('.ng-cloak,') && css.includes('display: none !important;'),
  'shared stylesheet defines .ng-cloak display:none so index.php overlays never flash before Angular boots');

// Execute inline login polling + 503 + timeout state machine in a mock DOM sandbox
const scriptMatch = login.match(/<script>\s*\$\(document\)\.ready\([\s\S]*?<\/script>/);
assert(scriptMatch, 'inline login script block present');
const inlineJs = scriptMatch[0]
  .replace(/^<script>/, '').replace(/<\/script>$/, '')
  .replace(/<\?php echo json_encode\(\$loginTarget\); \?>/, '"index.php"')
  .replace(/<\?php echo \$alreadyLogged \? 'true' : 'false'; \?>/, 'false')
  .replace(/<\?php echo \$bootChecking \? 'true' : 'false'; \?>/, 'true');

function makeEl(initialText) {
  return {
    _text: initialText || '',
    _writes: 0,
    _shown: true,
    _disabled: false,
    _focused: false,
    _handlers: {},
    text(v) {
      if (v === undefined) return this._text;
      this._text = String(v);
      this._writes += 1;
      return this;
    },
    show() { this._shown = true; return this; },
    hide() { this._shown = false; return this; },
    prop(k, v) { if (k === 'disabled') this._disabled = !!v; return this; },
    focus() { this._focused = true; return this; },
    select() { return this; },
    serialize() { return 'userPassword=baikal'; },
    on(ev, fn) { this._handlers[ev] = fn; return this; },
  };
}

const els = {
  '#formLogin': makeEl(),
  '#userPassword': makeEl(),
  '#loginbutton': makeEl(),
  '#bsLoginError': makeEl(),
  '#bsBootVerifyPanel': makeEl(),
  '#bsBootVerifySubLine1': makeEl('New miner hardware detected'),
  '#bsBootVerifySubLine2': makeEl('Verifying Bridge Chip - Before Sign-In'),
  '#bsBootVerifyStage': makeEl('Preparing bridge check...'),
  '#bsBootVerifyElapsed': makeEl(''),
  '#bsLoginFormWrap': makeEl(),
};
els['#bsLoginFormWrap']._shown = false;

let fakePerfMs = 1000;
let queuedTimer = null;
let ajaxQueue = [];
const sandbox = {
  document: {},
  window: { performance: { now: () => fakePerfMs } },
  setTimeout(fn) { queuedTimer = fn; return 1; },
  clearTimeout() { queuedTimer = null; },
  bsNetworkLoginRedirect() {},
  $: function(sel) {
    if (sel === sandbox.document) return { ready: (fn) => { sandbox._ready = fn; } };
    return els[sel] || makeEl();
  },
};
sandbox.$.ajax = function(opts) {
  const next = ajaxQueue.shift();
  assert(next, 'unexpected ajax call to ' + opts.url);
  assert.strictEqual(opts.url, next.expectUrl);
  if (next.ok) opts.success(next.data);
  else opts.error(next.xhr || {}, next.status || 'error');
};
vm.runInNewContext(inlineJs, sandbox);
sandbox._ready();

// 1. Pre-start response (elapsed: null) keeps elapsed blank and avoids redundant stage write when unchanged
ajaxQueue.push({ ok: true, expectUrl: 'f_boot_status.php',
  data: { checking: true, reason: 'hardware_swap', stage: 'Preparing bridge check...', elapsed: null } });
assert(queuedTimer, 'initial poll timer scheduled');
queuedTimer();
assert.strictEqual(els['#bsBootVerifyElapsed']._text, '', 'null elapsed renders blank without jump');
assert.strictEqual(els['#bsBootVerifyStage']._writes, 0, 'unchanged stage does not trigger redundant ARIA write');

// 2. Active poll updates stage once and renders 0s, then repeated same stage does not rewrite stage DOM
ajaxQueue.push({ ok: true, expectUrl: 'f_boot_status.php',
  data: { checking: true, reason: 'hardware_swap', stage: 'Reading bridge chip (pass 1 of 2)...', elapsed: 0 } });
queuedTimer();
assert.strictEqual(els['#bsBootVerifyStage']._text, 'Reading bridge chip (pass 1 of 2)...');
assert.strictEqual(els['#bsBootVerifyStage']._writes, 1);
assert.strictEqual(els['#bsBootVerifyElapsed']._text, '0s');

ajaxQueue.push({ ok: true, expectUrl: 'f_boot_status.php',
  data: { checking: true, reason: 'hardware_swap', stage: 'Reading bridge chip (pass 1 of 2)...', elapsed: 1 } });
queuedTimer();
assert.strictEqual(els['#bsBootVerifyStage']._writes, 1, 'same stage text not rewritten on subsequent tick');
assert.strictEqual(els['#bsBootVerifyElapsed']._text, '1s');

// 3. Completion reveals login form cleanly
ajaxQueue.push({ ok: true, expectUrl: 'f_boot_status.php', data: { checking: false, reason: null, stage: '', elapsed: 0 } });
queuedTimer();
assert.strictEqual(els['#bsBootVerifyPanel']._shown, false);
assert.strictEqual(els['#bsLoginFormWrap']._shown, true);
assert.strictEqual(els['#userPassword']._focused, true);

// 4. POST 503 + X-BKB-Boot-Check: 1 re-enters boot-check watch; monotonic timeout > 165s exits cleanly
ajaxQueue.push({
  ok: false, expectUrl: 'f_login.php',
  xhr: { status: 503, getResponseHeader: (h) => (h === 'X-BKB-Boot-Check' ? '1' : null) },
});
ajaxQueue.push({ ok: true, expectUrl: 'f_boot_status.php',
  data: { checking: true, reason: 'hardware_swap', stage: 'Connecting to bridge chip...', elapsed: 2 } });
els['#loginbutton']._handlers.click({ preventDefault() {} });
assert.strictEqual(els['#bsBootVerifyPanel']._shown, true);
assert.strictEqual(els['#bsLoginFormWrap']._shown, false);
assert.strictEqual(els['#bsBootVerifyElapsed']._text, '2s');
fakePerfMs += 190000;
queuedTimer();
assert.strictEqual(els['#bsBootVerifyPanel']._shown, false, 'monotonic watchdog ends boot check after 185s');
assert.strictEqual(els['#bsLoginFormWrap']._shown, true, 'login form revealed after watchdog timeout');
assert(els['#bsLoginError']._text.includes('could not be confirmed'), 'watchdog accurately describes uncertain status');

const devHtml = fs.readFileSync(path.join(web, 'partials/dev-tools.html'), 'utf8');
assert(devHtml.includes('incompatible clock settings or mixed board assignments will be cleared'),
  'Verify chip confirmation warns that incompatible settings or mixed assignments may be cleared');

console.log('PASS frosted-glass original-layout login.php, boot-check UI state machine, dark/light theme, accessibility, auth contract and cache tag');
