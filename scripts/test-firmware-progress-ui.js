'use strict';
const assert = require('assert'), fs = require('fs'), path = require('path'), vm = require('vm');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'overlay/var/www/ng/controllers.js'), 'utf8');
const parent = {settings: {userAdjustableClocks: true}};
let requests = [], timers = [], closed = 0, saved = [], callback;
function timeout(fn) { timers.push(fn); return fn; }
timeout.cancel = () => {};
const http = {get: url => request(url), post: (url, body) => request(url, body)};
function request(url, body) {
  const item = {url, body}; requests.push(item);
  const chain = {success: fn => { item.success = fn; return chain; }, error: fn => { item.error = fn; return chain; }};
  return chain;
}
const context = {
  $scope: parent, $http: http, $timeout: timeout, $window: {location: {reload: () => {}}},
  bsSaveUserSettingsBaselineField: field => saved.push(field),
  document: {querySelector: () => null}, Alertify: {log: {create: () => {}}},
  angular: {extend: Object.assign}, Date, console
};
const start = source.indexOf('  $scope.settingsFirmware =');
const end = source.indexOf('  $scope.saveUserSettings =', start);
assert(start > 0 && end > start);
vm.runInNewContext(source.slice(start, end), context);
assert.equal(parent.devFirmwareRuntimeLabel('revert'), '~164s');
assert.equal(parent.devFirmwareRuntimeLabel('flash-custom'), '~164s');
assert.equal(parent.devFirmwareRuntimeLabel('verify'), '~45s');
parent.devFirmware.status = {flash_runtimes: {revert: {seconds: 165, measured: true}}};
parent.bsFirmwareStartJob('revert', {confirm: 'REVERT'}, 'Starting');
assert(parent.bsConfirmMsg.includes('Estimated total: ~165s'));
assert(parent.bsConfirmMsg.includes('last successful run on this miner'));
assert(timers.length > 1, 'elapsed ticker starts during a flash');
requests.at(-1).success({ok: true, started: true});
requests.at(-1).success({ok: true, running: true, op: 'revert', elapsed: 190,
  started_at: 1, runtime: {seconds: 165, measured: true}, progress: 'Reading <chip>'});
assert(parent.bsConfirmMsg.includes('190s elapsed'), 'server elapsed avoids client clock skew');
assert(parent.bsConfirmMsg.includes('Estimate exceeded; waiting for completion.'));
assert(parent.bsConfirmMsg.includes('Reading &lt;chip&gt;'), 'terminal output escaped');
assert(parent.bsConfirmMsg.includes('DO NOT POWER OFF'), 'progress dialog owns the power warning');
assert.equal(parent.bsConfirmShowCancel, false, 'flash cannot be aborted');

// Regression: transient unreadable-dir / empty progress polls must NEVER reset
// elapsed to 0s, wipe terminal text, or stall polling while leaving the overlay stuck.
timers[timers.length - 1]();
requests.at(-1).success({ok: false, transient: true, error: 'firmware runtime temporarily unavailable'});
assert(parent.settingsFirmware.overlay, 'overlay stays open during transient runtime error');
assert(parent.devFwProgress.text === 'Reading <chip>', 'transient error preserves terminal text');
assert(parent.devFwProgress.elapsed >= 189, 'transient error preserves elapsed time');

timers[timers.length - 1]();
requests.at(-1).success({ok: true, running: false, op: '', phase: 'done', started_at: 0, elapsed: 0, result: null, progress: ''});
assert(parent.settingsFirmware.overlay, 'single empty idle poll keeps overlay open for retry');
assert(parent.devFwProgress.text === 'Reading <chip>', 'empty idle poll does not wipe terminal text back to start message');
assert(parent.devFwProgress.elapsed >= 189, 'empty idle poll does not reset elapsed timer to 0s');

timers[timers.length - 1]();
requests.at(-1).success({ok: true, running: true, op: 'revert', phase: 'restart', started_at: 0, elapsed: 0, progress: ''});
assert(parent.devFwProgress.text === 'Reading <chip>', 'running poll with empty progress keeps previous terminal text');
assert(parent.devFwProgress.elapsed >= 189, 'running poll with zeroed started_at/elapsed does not reset timer');

let missedDone = 0, missedFail = null;
parent.bsFirmwareStartJob('revert', {confirm: 'REVERT'}, 'Flashing stock firmware...',
  () => { missedDone++; },
  d => { missedFail = d; });
requests.at(-1).success({ok: true, started: true});
for (let i = 0; i < 5; i++) {
  requests.at(-1).success({ok: true, running: false, op: '', phase: 'done', started_at: 0, elapsed: 0, result: null, progress: ''});
  if (i < 4) {
    assert.equal(parent.settingsFirmware.overlay, true, 'grace retry #' + (i + 1) + ' keeps polling');
    timers[timers.length - 1]();
  }
}
assert.equal(missedDone, 0);
assert(missedFail && missedFail.result && missedFail.result.ok === false, 'persistent missing job fails cleanly instead of locking overlay');
assert.equal(parent.settingsFirmware.overlay, false, 'persistent missing job closes overlay');
parent.bsSettingsFirmwareOverlayClose();

// Regression: an already-in-progress response observes passively without binding
// the rejected request's callbacks or reload action to a foreign job.
let foreignDone = 0, foreignFail = 0;
parent.bsFirmwareRequestReloadAfterResult();
parent.bsFirmwareStartJob('flash-custom-v2', {confirm: 'ENABLE', variant: 'v2'}, 'Flashing V2...',
  () => { foreignDone++; },
  () => { foreignFail++; });
requests.at(-1).success({ok: false, error: 'a firmware operation is already in progress'});
assert.equal(parent.bsFirmwareResultActions.reload, false, 'busy response clears rejected reload flag');
requests.at(-1).success({ok: true, running: false, op: 'verify', job_id: 'verify-100-aaaa',
  result: {ok: true, op: 'verify', job_id: 'verify-100-aaaa', chip_md5: 'f3970aba479665c8677b75135eb2698b'}});
assert.equal(foreignDone, 0, 'foreign verify completion must not trigger rejected flash-custom-v2 onDone');
assert.equal(foreignFail, 0, 'foreign verify completion must not trigger rejected flash-custom-v2 onFail');

// Regression: a result with a mismatched job_id must not fire this job's callback.
let idMismatchDone = 0, idMismatchFail = 0;
parent.bsFirmwareStartJob('revert', {confirm: 'REVERT'}, 'Flashing stock...',
  () => { idMismatchDone++; },
  () => { idMismatchFail++; });
requests.at(-1).success({ok: true, started: true, op: 'revert', job_id: 'revert-200-bbbb'});
requests.at(-1).success({ok: true, running: false, op: 'revert', job_id: 'revert-199-aaaa',
  result: {ok: true, op: 'revert', job_id: 'revert-199-aaaa'}});
assert.equal(idMismatchDone, 0, 'mismatched job_id must not invoke onDone');
assert.equal(idMismatchFail, 0, 'mismatched job_id must not invoke onFail');
assert.equal(saved.length, 1, 'passive revert completion still reconciles userAdjustableClocks baseline');
parent.bsSettingsFirmwareOverlayClose();

parent.devFwProgress = {cancelable: true, op: 'verify', text: 'Reading'};
parent.settingsFirmware.overlay = true;
const beforeAbort = requests.length;
parent.devFirmwareAbort();
parent.devFirmwareAbort();
assert.equal(requests.length, beforeAbort + 1, 'one abort request even with repeated clicks');
assert.equal(requests.at(-1).url, 'f_dev.php?action=firmware_abort');
assert.equal(parent.bsConfirmShowCancel, false, 'Abort is hidden while the request is pending');
assert(parent.bsConfirmMsg.includes('Canceling read.'));
requests.at(-1).success({ok: true});
assert.equal(requests.length, beforeAbort + 1, 'abort does not start a competing poller');
assert(parent.devFwProgress.abortRequested);
parent.bsSettingsFirmwareOverlayClose();

const child = Object.create(parent), shared = parent.devFirmware;
const devStart = source.indexOf('  // ---------- Firmware tab');
const devEnd = source.indexOf('  $scope.devLogJournalSources', devStart);
parent.bsSettingsFirmwareOverlayClose = () => closed++;
parent.bsFirmwareStartJob = (op, body, message, done, fail) => { callback = {op, done, fail}; };
parent.bsConfirm = (msg, go) => go();
vm.runInNewContext(source.slice(devStart, devEnd), Object.assign({}, context, {
  $scope: child, bsDevTabFirmware: () => {}
}));
assert.strictEqual(child.devFirmware, shared, 'Dev Tools retains parent firmware state');
assert.equal(child.devFirmware.selectedVariant, '', 'Target firmware starts unselected on placeholder');
assert.equal(child.devFirmwareSelectedVariantObj(), null, 'No variant object until user picks a target firmware');
const reqBeforePlaceholder = requests.length;
child.devFirmwareDryRunCustom();
assert.equal(requests.length, reqBeforePlaceholder, 'Validate is a no-op while Select Firmware placeholder is active');
child.devFirmwareStatus();
requests.at(-1).success({ok: true, ready: true, variants: [{id: 'v1', label: 'Custom V1', present: true}, {id: 'v2', label: 'Custom V2', present: true}]});
assert.equal(child.devFirmware.selectedVariant, '', 'Status refresh keeps Select Firmware placeholder unselected');
const targetIds = child.devFirmwareTargetOptions().map(o => o.id);
assert.deepEqual(targetIds, ['stock', 'v1', 'v2'], 'Target firmware dropdown includes Stock plus custom variants');
child.devFirmware.selectedVariant = 'stock';
assert.equal(child.devFirmwareSelectedOp(), 'revert', 'Stock selection maps to revert op');
assert.equal(child.devFirmwareValidateLabel(), 'Validate stock image');
const reqBeforeStockDry = requests.length;
child.devFirmwareDryRunSelected();
assert.equal(requests.length, reqBeforeStockDry + 1);
assert.equal(requests.at(-1).url, 'f_dev.php?action=firmware_revert');
child.devFirmwareVariantChanged();
// Regression: switching firmware variant while a dry-run is in flight ignores the stale response.
child.devFirmware.selectedVariant = 'v1';
child.devFirmwareDryRunCustom();
const staleDryReq = requests.at(-1);
child.devFirmware.selectedVariant = 'v2';
child.devFirmwareVariantChanged();
staleDryReq.success({ok: true, output: 'Dry run OK: V1'});
assert.equal(child.devFirmware.dryCustomOk, false, 'stale V1 dry-run response must not mark V2 validated');
assert.equal(child.devFirmware.dryCustomMsg, '');
child.devFirmware.selectedVariant = '';
const savedBeforeLoop = saved.length;
for (const [op, invoke, variant] of [
  ['revert', 'devFirmwareRevert', 'v1'],
  ['flash-custom', 'devFirmwareFlashCustom', 'v1'],
  ['flash-custom-v2', 'devFirmwareFlashCustom', 'v2'],
  ['verify', 'devFirmwareVerify', 'v1']
]) {
  child.devFirmware.selectedVariant = variant;
  child.devFirmware.dryOk = child.devFirmware.dryCustomOk = true;
  child.devFirmware.confirmText = 'REVERT'; child.devFirmware.enableText = 'ENABLE';
  child[invoke]();
  if (op === 'verify') {
    assert.strictEqual(child.devFirmwareVerifyConfirm.open, true, 'Verify chip flips inline instead of modal bsConfirm');
    child.devFirmwareVerifyConfirmGo();
    assert.strictEqual(child.devFirmwareVerifyConfirm.open, false);
  }
  assert.equal(callback.op, op);
  callback.done({result: {ok: true, op, elapsed: 170}, progress: 'verified'});
  if (op === 'revert') assert.equal(child.devFirmware.output, '', 'successful stock flash does not flash raw terminal log inside card');
  if (op.startsWith('flash-custom')) assert.equal(child.devFirmware.enableOutput, '', 'successful custom flash does not flash raw terminal log inside card');
  callback.fail({result: {ok: false, finished_at: 123, message: 'fixture failure'}, progress: 'failed log'});
  if (op === 'revert') assert.equal(child.devFirmware.output, 'failed log', 'failed stock flash retains diagnostic log');
  if (op.startsWith('flash-custom')) assert.equal(child.devFirmware.enableOutput, 'failed log', 'failed custom flash retains diagnostic log');
}
assert.equal(closed, 8, 'all completion and failure callbacks use the exported close action');
assert.equal(saved.length - savedBeforeLoop, 6, 'write completion and failure reconcile the saved settings baseline');
child.devFirmwareStatus();
requests.at(-1).error();
assert(child.devFirmware.statusError, 'failed status read has visible feedback');
child.devFirmwareStatus();
requests.at(-1).success({ok: true, ready: true});
assert.equal(child.devFirmware.statusError, '', 'status retry clears the error');
assert.equal(child.devFirmware.verifyError, 'fixture failure', 'verify failures stay next to the verify control');
child.devFirmwareVerify();
assert.strictEqual(child.devFirmwareVerifyConfirm.open, true);
child.devFirmwareVerifyCancel();
assert.strictEqual(child.devFirmwareVerifyConfirm.open, false);
child.devFirmwareVerify();
child.devFirmwareVerifyConfirmGo();
assert.equal(child.devFirmware.verifyError, '', 'verification retry clears the old error');
callback.fail({result: {ok: false, exit_code: 130, message: 'Bridge read canceled'}});
assert.equal(child.devFirmware.verifyCanceled, true, 'clean cancellation is informational');
assert.equal(child.devFirmware.verifyError, '');
child.devFirmwareVerify();
child.devFirmwareVerifyConfirmGo();
assert.equal(child.devFirmware.verifyCanceled, false, 'new verify clears the cancellation notice');
// Verify detecting STOCK reconciles settings.userAdjustableClocks OFF and updates baseline
child.settings = {userAdjustableClocks: true};
const savedBeforeVerifyStock = saved.length;
callback.done({result: {ok: true, op: 'verify', identity: 'STOCK', elapsed: 20}, progress: 'verified stock'});
assert.strictEqual(child.settings.userAdjustableClocks, false, 'Verify Stock clears stale userAdjustableClocks');
assert.strictEqual(saved.length, savedBeforeVerifyStock + 1, 'Verify Stock updates settings baseline');
requests.at(-1).success({ok: true, ready: true, clocks_supported: false});
// foreground flash failure with apply_pending=true OR no_state_change=true preserves userAdjustableClocks ON
for (const [kind, invoke, extra] of [
  ['apply_pending', 'devFirmwareFlashCustom', {apply_pending: true}],
  ['no_state_change', 'devFirmwareFlashCustom', {no_state_change: true}],
  ['apply_pending', 'devFirmwareRevert', {apply_pending: true}],
  ['no_state_change', 'devFirmwareRevert', {no_state_change: true}]
]) {
  child.settings = {userAdjustableClocks: true};
  child.devFirmware.selectedVariant = invoke === 'devFirmwareRevert' ? 'stock' : 'v2';
  child.devFirmware.dryOk = child.devFirmware.dryCustomOk = true;
  child.devFirmware.confirmText = 'REVERT'; child.devFirmware.enableText = 'ENABLE';
  const beforeSaved = saved.length;
  child[invoke]();
  callback.fail({result: Object.assign({ok: false, finished_at: 123, message: 'pending/rejected'}, extra), progress: ''});
  assert.strictEqual(child.settings.userAdjustableClocks, true, invoke + ' ' + kind + ' must preserve userAdjustableClocks ON');
  assert.strictEqual(saved.length, beforeSaved, invoke + ' ' + kind + ' must not mutate settings baseline');
  // follow-up devFirmwareStatus with apply_pending=true and clocks_supported=false must STILL preserve clocks ON
  requests.at(-1).success({ok: true, ready: true, clocks_supported: false, apply_pending: true});
  assert.strictEqual(child.settings.userAdjustableClocks, true, invoke + ' ' + kind + ' apply_pending status refresh must preserve userAdjustableClocks ON');
  assert.strictEqual(saved.length, beforeSaved, invoke + ' ' + kind + ' apply_pending status refresh must not mutate baseline');
  assert(child.devFirmware.statusError.includes('busy'), 'apply_pending status refresh shows actionable busy error');
}
// Once apply_pending clears and clocks_supported is false, devFirmwareStatus reconciles userAdjustableClocks OFF.
child.settings = {userAdjustableClocks: true};
const savedBeforeClearStatus = saved.length;
child.devFirmwareStatus();
requests.at(-1).success({ok: true, ready: true, clocks_supported: false, apply_pending: false});
assert.strictEqual(child.settings.userAdjustableClocks, false, 'settled clocks_supported=false clears userAdjustableClocks');
assert.strictEqual(saved.length, savedBeforeClearStatus + 1, 'settled clocks_supported=false updates baseline');
const template = fs.readFileSync(path.join(root, 'overlay/var/www/partials/dev-tools.html'), 'utf8');
assert(template.includes('bs-fw-identity-flip') && template.includes('devFirmwareVerifyConfirmGo()') && template.includes('devFirmwareVerifyCancel()'), 'Verify chip flips the installed bridge firmware identity section inline');
assert(!template.includes('bs-fw-terminal'), 'progress terminal appears only in the dialog');
assert(!template.includes('bs-fw-power-warning'), 'power warning appears only in the dialog');
assert(template.includes('<span>Firmware fingerprint</span>'));
assert(!template.includes('<details class="bs-fw-fingerprint"'), 'fingerprint is always visible');
assert(template.includes('<option value="">Select Firmware</option>'), 'Target firmware select exposes Select Firmware placeholder');
assert(template.includes('class="bs-fw-top-row"') && template.includes('devFirmwareTargetOptions()'), 'Installed and switch firmware cards share top row with unified Stock+Custom dropdown');
assert(template.includes('bs-disable-options="devFirmwareTargetOptions()"'), 'Target firmware select disables already-installed firmware option');
const directivesSrc = fs.readFileSync(path.join(root, 'overlay/var/www/ng/directives.js'), 'utf8');
assert(directivesSrc.includes(".directive('bsDisableOptions'") && directivesSrc.includes('opt.disabled = !!(list[idx] && list[idx].disabled)'), 'bsDisableOptions directive toggles disabled attribute on ng-options items');

// Regression: already-installed firmware is marked disabled and blocked from selection/validation/flash,
// while recovery/verification/reconcile hold keeps all targets selectable for recovery.
child.devFirmwareStatus();
requests.at(-1).success({
  ok: true, ready: true, last_identity: {identity: 'CUSTOM V2'},
  variants: [
    {id: 'v1', label: 'Custom V1', present: true, active: false},
    {id: 'v2', label: 'Custom V2', present: true, active: true}
  ]
});
const optsV2 = child.devFirmwareTargetOptions();
assert.strictEqual(optsV2[0].disabled, false, 'Stock remains selectable when Custom V2 is installed');
assert.strictEqual(optsV2[1].disabled, false, 'Custom V1 remains selectable when Custom V2 is installed');
assert.strictEqual(optsV2[2].disabled, true, 'Installed Custom V2 is disabled in target dropdown');
child.devFirmware.selectedVariant = 'v2';
assert.strictEqual(child.devFirmwareValidateDisabled(), true, 'Validate disabled for installed Custom V2');
const reqBeforeInstalled = requests.length;
child.devFirmwareDryRunSelected();
assert.strictEqual(requests.length, reqBeforeInstalled, 'Dry run refuses already-installed Custom V2');
child.devFirmwareVariantChanged();
assert.strictEqual(child.devFirmware.selectedVariant, '', 'Selecting disabled installed firmware resets to placeholder');

child.devFirmware.selectedVariant = 'stock';
child.devFirmwareStatus();
requests.at(-1).success({
  ok: true, ready: true, last_identity: {identity: 'STOCK'},
  variants: [
    {id: 'v1', label: 'Custom V1', present: true, active: false},
    {id: 'v2', label: 'Custom V2', present: true, active: false}
  ]
});
assert.strictEqual(child.devFirmware.selectedVariant, '', 'Status refresh clears selectedVariant when Stock is already installed');
assert.strictEqual(child.devFirmwareTargetOptions()[0].disabled, true, 'Installed Stock is disabled in target dropdown');

for (const holdFlag of ['recovery_required', 'verification_hold', 'reconcile_hold']) {
  const payload = {
    ok: true, ready: false, last_identity: {identity: 'CUSTOM V2'},
    variants: [
      {id: 'v1', label: 'Custom V1', present: true, active: false},
      {id: 'v2', label: 'Custom V2', present: true, active: true}
    ]
  };
  payload[holdFlag] = true;
  child.devFirmwareStatus();
  requests.at(-1).success(payload);
  assert(child.devFirmwareTargetOptions().every(o => !o.disabled), holdFlag + ' keeps all firmware targets selectable for recovery');
}
assert(!template.includes('Restore stock firmware'), 'Separate Restore stock firmware card is consolidated into Target firmware selector');
assert.equal((template.match(/bs-fw-mixed-alert/g) || []).length, 1, 'mixed-algorithm notice appears once above firmware action cards');
assert(!template.includes('before reverting to Stock') && !template.includes('before switching to Custom V1'),
  'duplicate per-card mixed-algorithm notices are removed');
for (const [kind, text, dryOk] of [['revert', 'REVERT', 'dryOk'], ['enable', 'ENABLE', 'dryCustomOk']]) {
  assert(template.includes('ng-show="devFirmware.' + dryOk + '"'));
  assert(template.includes('for="bs-fw-' + kind + '-confirm">Type <code>' + text + '</code> to confirm'));
  assert(template.includes("!='" + text + "' || devFwBusy()"));
}
const settingsHtml = fs.readFileSync(path.join(root, 'overlay/var/www/partials/settings.html'), 'utf8');
assert(settingsHtml.includes('Adjustable Clock Warning') && settingsHtml.includes('bs-feature-flip-back'), 'Adjustable Clock Warning renders inline inside flipped feature tile');
const indexHtml = fs.readFileSync(path.join(root, 'overlay/var/www/index.php'), 'utf8');
assert(indexHtml.includes('bs-fw-terminal-live') && indexHtml.includes('class="bs-fw-spinner"'), 'Firmware progress overlay renders persistent CSS ring spinner without innerHTML reset stutter');
const formatted = parent.bsFormatFirmwareProgress([
  'FLASH OK + VERIFIED: flash contents match the target (md5 d5f844be2952fd713717a71a67e2be61).',
  'Returning the chip to normal running mode...',
  '  Normal mode: True',
  'Miner restart deferred to the guarded firmware wrapper.',
  'explicit restart requested (locked)',
  'starting sgminer with runtime config: {"boards_assigned": 3, "boards_idle": 0, "runtime_pool_count": 3}',
  'sgminer started OK (api ready on port 4028 after 7s)',
  'RECOVERY REQUIRED: keep verbatim errors'
].join('\n'));
assert(formatted.includes('Firmware verified (MD5 d5f844be2952fd713717a71a67e2be61).'));
assert(formatted.includes('  Normal mode ready.'));
assert(!formatted.includes('guarded firmware wrapper') && !formatted.includes('runtime_pool_count'));
assert(formatted.includes('Restarting miner...') && formatted.includes('  Starting sgminer (3 active boards, 3 pools)...'));
assert(formatted.includes('  Miner is running (ready in 7s).'));
assert(formatted.includes('RECOVERY REQUIRED: keep verbatim errors'), 'error lines are never stripped');
console.log('PASS firmware timing, elapsed ticker, parent/child state, completion callbacks and warning layout');
