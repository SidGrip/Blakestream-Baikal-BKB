'use strict';

var assert = require('assert');
var fs = require('fs');
var path = require('path');
var vm = require('vm');
var root = path.resolve(__dirname, '..');
var source = fs.readFileSync(path.join(root, 'overlay/var/www/ng/controllers.js'), 'utf8');
var start = source.indexOf('  $scope.bsClockLimits =');
var end = source.indexOf('  $scope.bsCreateClockProfileId =', start);
assert(start >= 0 && end > start);
var errors = [], writes = [], confirm, confirmationText;
var parentScope = {options: [{key: 'baikal-options', value: '400:40:55'}]};
var scope = Object.assign(Object.create(parentScope), {
  settings: {},
  sync: function(key, value) { writes.push(JSON.parse(JSON.stringify(value))); },
  bsConfirm: function(text, apply) { confirm = apply; confirmationText = text; }
});
vm.runInNewContext(source.slice(start, end), {
  $scope: scope,
  angular: {isArray: Array.isArray, toJson: JSON.stringify, forEach: function(a, f) { a.forEach(f); }},
  Alertify: {log: {error: function(message) { errors.push(message); }}},
  console: console
});
scope.bsRefreshClockFromOptions();
assert.strictEqual(scope.bsClockSettingsChanged(), false);
scope.bsSaveClockSettings();
assert.strictEqual(scope.bsClockSaveConfirm.open, false, 'bsSaveClockSettings is a no-op when nothing changed');
assert.strictEqual(scope.bsGlobalClockIndex.mhz, 400, 'loading default must not expose the 480 bridge echo');
assert.deepStrictEqual([scope.bsBoardNominalMHz.board0, scope.bsBoardNominalMHz.board1, scope.bsBoardNominalMHz.board2], [400,400,400]);
scope.bsSelectClockMode('individual');
assert.strictEqual(scope.bsClockMode, 'individual');
scope.bsBoardClockIndex = {board0: 28, board1: 29, board2: 30};
scope.bsLinkedClockChanged(0, 'clock_index');
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, true, 'editing enables the override without a mode switch');
assert.deepStrictEqual(Array.from(scope.bsClockIndexValues()), [28, 29, 30]);
scope.bsSaveClockSettings();
assert.strictEqual(writes.length, 0, 'confirmation must precede experimental save');
assert.strictEqual(confirm, undefined, 'clock settings save flips inline instead of modal bsConfirm');
assert.strictEqual(scope.bsClockSaveConfirm.open, true, 'clock settings save opens inline flip panel');
assert.strictEqual(scope.bsClockSaveConfirm.experimental, true);
assert.strictEqual(scope.bsClockSaveConfirm.rows.length, 3);
scope.bsCancelClockSettingsSave();
assert.strictEqual(scope.bsClockSaveConfirm.open, false, 'Cancel flips back without saving');
assert.strictEqual(writes.length, 0);
scope.bsSaveClockSettings();
assert.strictEqual(scope.bsClockSaveConfirm.open, true);
scope.bsConfirmClockSettingsSave();
assert.strictEqual(scope.bsClockSaveConfirm.open, false);
assert.strictEqual(writes.length, 1);
assert.strictEqual(Object.prototype.hasOwnProperty.call(scope, 'options'), false, 'local clock helpers keep inherited options');
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-board-clock-index')].value, '28:29:30');
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-experimental-clock-index')].value, true);
scope.bsRefreshClockFromOptions();
assert.strictEqual(typeof scope.bsBoardClockIndex.board0, 'number', 'number input requires numeric model');
assert.strictEqual(scope.bsClockSettingsChanged(), false);
scope.bsBoardClockIndex.board0 = 27;
assert.strictEqual(scope.bsClockSettingsChanged(), true);
scope.bsBoardClockIndex.board0 = 28;
assert.strictEqual(scope.bsClockSettingsChanged(), false);

[null, undefined, true, '', '08', '29x', '29.5', ' 29', '29\n', 7, 33, 29.5, NaN, Infinity].forEach(function(value) {
  scope.bsBoardClockIndex.board0 = value;
  assert.strictEqual(scope.bsClockIndexValues(), null, 'must reject ' + String(value));
  scope.bsSaveClockSettings();
  assert.strictEqual(writes.length, 1, 'invalid input must not save');
});
scope.bsBoardClockIndex = {board0: 8, board1: 32, board2: '30'};
assert.deepStrictEqual(Array.from(scope.bsClockIndexValues()), [8, 32, 30]);
scope.bsSelectClockMode('global');
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, false, 'scope selection follows that scope\'s draft');
scope.bsDefaultClock('global');
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, false);
assert.deepStrictEqual(Array.from(scope.bsBoardClockIndex && [scope.bsBoardClockIndex.board0, scope.bsBoardClockIndex.board1, scope.bsBoardClockIndex.board2]), [8, 32, '30'], 'global default preserves individual drafts');
scope.bsSaveClockSettings();
assert.strictEqual(writes.length, 1, 'normal mode also requires confirmation');
assert.strictEqual(scope.bsClockSaveConfirm.open, true);
assert.strictEqual(scope.bsClockSaveConfirm.experimental, false);
scope.bsConfirmClockSettingsSave();
assert.strictEqual(writes.length, 2);
assert.strictEqual(scope.bsOptionIndex('baikal-board-clock-index'), -1);
assert.strictEqual(scope.bsOptionIndex('baikal-experimental-clock-index'), -1);
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-options')].value, '400:40:55');
scope.status = {minerUp: true, devs: [
  {ID: 0, SentClockIndex: 26, CommandVerified: true},
  {ID: 1, SentClockIndex: 30, CommandVerified: false},
  {ID: 2, SentClockIndex: 16, CommandVerified: true}
]};
scope.bsStatusReceivedAt = Date.now();
scope.bsSelectClockMode('individual');
assert.deepStrictEqual(Array.from(scope.bsClockIndexValues()), [8, 32, 30], 'scope changes preserve drafts instead of replacing them with telemetry');
assert.strictEqual(scope.bsClockCommandState(0), 'Sent Index 26 / confirmed');
assert.strictEqual(scope.bsClockCommandState(1), 'Sent Index 30 / unconfirmed');
scope.bsBoardClockIndex.board0 = 31;
assert.strictEqual(scope.bsClockIndexTrialState(0), 'Untested on this board');
scope.bsSaveClockSettings();
assert(scope.bsClockSaveConfirm.open === true);
assert(!scope.bsClockSaveConfirm.messageHtml.includes('(untested on this board)') && scope.bsClockSaveConfirm.messageHtml.includes('Index 26 &rarr; Index <b>31</b>'));
assert(!/\(un?confirmed\)|\(confirmed\)|\(unverified\)|\/ experimental/.test(scope.bsClockSaveConfirm.messageHtml));
assert.strictEqual(scope.bsClockSaveConfirm.rows[0].previous, 'Index 26');
assert.strictEqual(scope.bsClockSaveConfirm.rows[0].index, 31);
scope.bsBoardClockIndex.board0 = 32;
scope.bsConfirmClockSettingsSave();
assert.strictEqual(writes.length, 2, 'changed fields cannot alter a previously confirmed request');
scope.bsDefaultClock('individual');
assert.strictEqual(writes.length, 2, 'default only stages values');
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, false);
scope.bsSaveClockSettings();
assert.strictEqual(writes.length, 2, 'default save requires confirmation');
assert.strictEqual(scope.bsClockSaveConfirm.open, true);
scope.bsConfirmClockSettingsSave();
assert.strictEqual(writes.length, 3);
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, false);
assert.strictEqual(scope.bsOptionIndex('baikal-board-clock-index'), -1);
scope.bsStatusReceivedAt -= 121000;
assert.strictEqual(scope.bsClockCommandState(0), 'Command unavailable', 'stale commands are not confirmed');

var profileEnd = source.indexOf('  $scope.bsClampFanPercent =', end);
assert(profileEnd > end);
scope.bsNormalizeFanCurveValues = function() { return {min: 40, target: 45, midTemp: 47, midFan: 70, full: 50}; };
var profilePosts = [];
vm.runInNewContext(source.slice(end, profileEnd), {
  $scope: scope,
  angular: {isArray: Array.isArray},
  $http: {post: function(url, value) {
    profilePosts.push(JSON.parse(JSON.stringify(value)));
    return {success: function(fn) { fn({ok: true, profiles: value.profiles}); return {error: function() {}}; }};
  }},
  Alertify: {log: {error: function(message) { errors.push(message); }, success: function() {}}}
});
scope.bsClockProfileName = 'Board trial';
scope.bsClockMode = 'individual';
scope.bsExperimentalClockIndex.enabled = true;
scope.bsBoardClockIndex = {board0: 8, board1: 30, board2: 32};
scope.bsSaveClockProfile();
var saved = profilePosts[0].profiles[0];
assert.strictEqual(saved.version, 2);
assert.strictEqual(saved.mapping, 'bkb-v1-clock-index-1');
assert.strictEqual(saved.experimental, true);
assert.deepStrictEqual(saved.clock_indices, [8, 30, 32]);
assert.strictEqual(writes.length, 3, 'saving a profile does not apply clocks');
scope.bsBoardClockIndex.board0 = 20;
scope.bsApplyClockProfile();
assert.strictEqual(writes.length, 3, 'profile requires confirmation');
assert.strictEqual(confirm, undefined, 'profile apply flips inline instead of modal bsConfirm');
assert.strictEqual(scope.bsClockProfileApplyConfirm.open, true, 'profile apply opens inline card flip');
assert.strictEqual(scope.bsClockProfileApplyConfirm.experimental, true);
assert.strictEqual(scope.bsClockProfileApplyConfirm.rows.length, 3);
scope.bsCancelClockProfileApply();
assert.strictEqual(scope.bsClockProfileApplyConfirm.open, false, 'Cancel flips profile card back without saving');
assert.strictEqual(writes.length, 3);
scope.bsApplyClockProfile();
assert.strictEqual(scope.bsClockProfileApplyConfirm.open, true);
scope.bsConfirmClockProfileApply();
assert.strictEqual(scope.bsClockProfileApplyConfirm.open, false);
assert.strictEqual(writes.length, 5, 'settings and options are saved only after confirmation');
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-board-clock-index')].value, '8:30:32');
scope.bsClockProfiles[0].mapping = 'unknown';
scope.bsApplyClockProfile();
assert.strictEqual(writes.length, 5);
assert.strictEqual(scope.bsClockProfileApplyConfirm.open, false);
assert(errors[errors.length - 1].includes('unsupported mapping'));
// Delete profile flips inline within its own row:
var countBeforeDel = scope.bsClockProfiles.length;
scope.bsDeleteClockProfile();
assert.strictEqual(scope.bsClockProfileDeleteConfirm.open, true, 'delete profile opens inline row flip');
assert.strictEqual(scope.bsClockProfileDeleteConfirm.name, 'Board trial');
assert.strictEqual(scope.bsClockProfiles.length, countBeforeDel, 'delete does not remove before confirmation');
scope.bsCancelDeleteClockProfile();
assert.strictEqual(scope.bsClockProfileDeleteConfirm.open, false);
assert.strictEqual(scope.bsClockProfiles.length, countBeforeDel);
scope.bsDeleteClockProfile();
scope.bsConfirmDeleteClockProfile();
assert.strictEqual(scope.bsClockProfileDeleteConfirm.open, false);
assert.strictEqual(scope.bsClockProfiles.length, countBeforeDel - 1, 'profile deleted only after inline confirmation');
scope.bsClockProfiles = [{id: 'old', name: 'Normal legacy profile', clock: 400, mode: 'global'}];
scope.bsSelectedClockProfileId = 'old';
scope.bsApplyClockProfile();
assert.strictEqual(writes.length, 5);
assert.strictEqual(scope.bsClockProfileApplyConfirm.open, true);
assert.strictEqual(scope.bsClockProfileApplyConfirm.experimental, false);
scope.bsConfirmClockProfileApply();
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, false);
assert.strictEqual(scope.bsOptionIndex('baikal-board-clock-index'), -1);
assert.strictEqual(writes.length, 7);
var status = fs.readFileSync(path.join(root, 'overlay/var/www/partials/status.html'), 'utf8');
var history = fs.readFileSync(path.join(root, 'overlay/var/www/partials/clock-history.html'), 'utf8');
var miner = fs.readFileSync(path.join(root, 'overlay/var/www/partials/miner.html'), 'utf8');
var css = fs.readFileSync(path.join(root, 'overlay/var/www/css/blakestream-dark.css'), 'utf8');
var rateTooltip = css.match(/#statusDevs \.bs-rate-detail\.bs-tip\[data-tip\]::after\s*\{([^}]+)\}/);
assert(rateTooltip && /width:\s*max-content;/.test(rateTooltip[1]), 'rate tooltips fit their content');
assert(/white-space:\s*nowrap;/.test(rateTooltip[1]), 'rate tooltips remain on one line');
var deviceTable = status.slice(status.indexOf('id="statusDevs"'), status.indexOf('</table>', status.indexOf('id="statusDevs"')));
assert(!deviceTable.includes('bs-rate-source'), 'device rates and error counts have no permanent sublines');
assert(!deviceTable.includes('data-tip="Rejected:'));
assert(!deviceTable.includes('data-tip="HW errors:'));
assert(!miner.includes('name="clockPreset"'), 'no Normal/Custom selector');
assert(!miner.includes('bsRestoreNormalClock'), 'no separate Restore Normal button');
assert(miner.includes('aria-label="Default global clock"'));
assert(miner.includes('aria-label="Default individual clocks"'));
assert(miner.includes('bs-clock-flip-panel') && miner.includes('bsConfirmClockSettingsSave()') && miner.includes('bsCancelClockSettingsSave()'), 'Individual clock panel flips inline for save confirmation');
assert(!miner.includes('MHz estimates are performance-equivalent') && !miner.includes('bs-clock-confirm-note'), 'Inline clock confirm back face omits verbose disclaimer text');
assert(miner.includes('class="bs-clock-confirm-body"') && miner.indexOf('bs-clock-confirm-rows') < miner.indexOf('bs-clock-confirm-actions'), 'Inline clock confirm places compact board rows beside action buttons');
var clockFlipBackRule = css.match(/\.bs-clock-flip-back\s*\{([^}]+)\}/);
var clockConfirmRowsRule = css.match(/\.bs-clock-confirm-rows\s*\{([^}]+)\}/);
assert(clockFlipBackRule && /position:\s*absolute;/.test(clockFlipBackRule[1]), 'Clock flip back face is positioned inside front footprint without pushing layout down');
assert(clockConfirmRowsRule && /width:\s*fit-content;/.test(clockConfirmRowsRule[1]), 'Clock confirm board rows shrink-wrap to content width');
var clockOutputs = miner.match(/<output\b[^>]*class="bs-clock-estimate(?:\s+[^"]*)?"[^>]*>/g) || [];
assert.strictEqual(clockOutputs.length, 6, 'global and both board modes retain labeled readouts');
var ghsTipOutputs = 0;
clockOutputs.forEach(function(output) {
  assert(output.includes('aria-label='), 'readout remains accessible');
  if (output.includes('bsClockGHsAriaLabel(')) {
    ghsTipOutputs++;
    assert(/\bbs-tip\b/.test(output) && output.includes('data-tip=') && output.includes('tabindex="0"'),
      'Est. GH/s readout exposes focus-visible provenance tooltip');
  } else {
    assert(!/\bbs-tip\b|data-tip=|\btitle=|tabindex=/.test(output), 'Est. MHz readout has no hover or focus explanation');
  }
});
assert.strictEqual(ghsTipOutputs, 3, 'all three Est. GH/s readouts expose focus-visible provenance');
assert(!miner.includes('bsClockEstimateTip'), 'clock explanation is no longer rendered');
assert(!miner.includes('Unsaved settings'), 'amber save-button pulse is the only visible dirty-state indicator');
assert(miner.includes("'bs-needs-save': bsClockSettingsChanged()"), 'clock save-button pulse remains');
assert(miner.includes("!bsClockSettingsChanged()"), 'Save Clock Settings button stays disabled until settings change');
assert.strictEqual((miner.match(/class="bs-clock-index"/g) || []).length, 3, 'Index has its own frame in all modes');
assert(/\.bs-clock-readouts,\s*\.bs-linked-clock-pair \.bs-clock-index\s*\{[^}]*border: 1px solid/.test(css), 'Index and estimates share frame styling');
assert(!miner.includes('bsClockIndexTrialState'), 'no board qualification subline in clock controls');
assert.strictEqual((miner.match(/class="bs-clock-readouts"/g) || []).length, 3, 'global and both board modes have bordered estimates');
assert(miner.indexOf('aria-label="Global clock index"') < miner.indexOf("aria-label=\"{{bsClockGHsAriaLabel('global')}}\""));
assert(miner.indexOf("aria-label=\"{{bsClockGHsAriaLabel('global')}}\"") < miner.indexOf('aria-label="Global estimated MHz"'));
assert(!miner.includes('ng-disabled="!bsExperimentalClockIndex.enabled"'), 'active fields are always editable');
assert(status.includes('bsToggleDeviceClockView()'));
assert(status.includes('bsDeviceClockText(d)'));
var clockToggle = status.match(/<button[^>]*class="bs-device-clock-toggle"[\s\S]*?<\/button>/);
assert(clockToggle && !clockToggle[0].includes('data-tip='), 'clock toggle has no tooltip');
assert(!clockToggle[0].includes(' title='), 'clock toggle has no native tooltip');
var clockCell = status.match(/<td[^>]*class="bs-device-clock-cell"[\s\S]*?<\/td>/);
assert(clockCell && !clockCell[0].includes('data-tip='));
assert(!clockCell[0].includes(' title='), 'clock values have no native tooltip');
assert(history.includes('Index {{b.requested_clock_index}}'));
assert(history.includes('ng-if="!b.experimental"'));
assert(history.includes('ng-bind="bsClockRunLabel(run)"'));
assert(!history.includes('Experimental Index'));
assert(history.includes('bs-glass-page bs-history-page') && history.includes('bs-history-window-group') && history.includes('bs-toggle-switch-sm'), 'Clock History uses frosted glass toolbar, segmented window switcher and UTC pill switch');
var poolHistoryHtml = fs.readFileSync(path.join(root, 'overlay/var/www/partials/pool-history.html'), 'utf8');
var failoverHistoryHtml = fs.readFileSync(path.join(root, 'overlay/var/www/partials/failover-history.html'), 'utf8');
assert(poolHistoryHtml.includes('bs-glass-page bs-history-page') && poolHistoryHtml.includes('bs-history-table-card') && poolHistoryHtml.includes('bs-history-flip') && poolHistoryHtml.includes('bsConfirmClearPoolHistory()'), 'Pool History uses frosted glass card layout and inline flip clear confirmation');
assert(failoverHistoryHtml.includes('bs-glass-page bs-history-page') && failoverHistoryHtml.includes('bs-toggle-switch-sm') && failoverHistoryHtml.includes('bs-history-flip') && failoverHistoryHtml.includes('bsConfirmClearFailoverHistory()'), 'Failover History uses frosted glass card, UTC pill switch and inline flip clear confirmation');
assert(history.includes('bs-history-flip') && history.includes('bsConfirmClearClockHistory()') && history.includes('bsConfirmClearClockRun(run)'), 'Clock History uses inline flip clear confirmation for all and per-run clears');
assert(failoverHistoryHtml.includes('bs-tip bs-tip-down bs-tip-right') && history.includes('bs-tip bs-tip-down bs-tip-right'), 'History top-bar UTC and Export CSV tooltips open downward/inward below sticky navbar');
assert(css.includes('.bs-history-page .bs-history-table > thead > tr > th') && css.includes('.bs-history-page .bs-clock-run-state') && css.includes('.bs-history-flip.is-flipped .bs-history-flip-inner') && css.includes('.bs-btn-danger-glass'), 'History frosted glass, inline flip and red-tint glass confirm CSS rules exist');

var runScope = {status: {clockBaseline: {source: 'lab-example', algorithm: 'blake256r8', rows: [
  {clock_index: 27, estimated_mhz: 379.3},
  {clock_index: 28, estimated_mhz: 393.4}
]}}};
var labelStart = source.indexOf('  $scope.bsClockRunLabel =');
var labelEnd = source.indexOf('  var bsScheduleClockHistoryRefresh =', labelStart);
assert(labelStart >= 0 && labelEnd > labelStart);
vm.runInNewContext(source.slice(labelStart, labelEnd), {
  $scope: runScope, angular: {isArray: Array.isArray}
});
var board0 = {id: 0, experimental: true, sent_clock_index: 28, requested_clock_index: 27,
  command_verified: true, configured_clock: 400, reported_clock: 480};
var board1 = {id: 1, experimental: true, requested_clock_index: 27};
var defaultBoard = {id: 2, configured_clock: 400, reported_clock: 480};
assert.strictEqual(runScope.bsClockRunLabel({boards: [board0, board0]}), 'Index 28 | 393 MHz');
assert.strictEqual(runScope.bsClockRunLabel({boards: [board0, board1, defaultBoard]}),
  'B0 Index 28 | 393 MHz · B1 Index 27 | 379 MHz · B2 Index 30 | 400 MHz');
assert.strictEqual(runScope.bsClockRunLabel({boards: [defaultBoard]}), 'Index 30 | 400 MHz');
assert.strictEqual(runScope.bsClockRunLabel({boards: [board0, Object.assign({}, board1, {enabled:false})]}),
  'B0 Index 28 | 393 MHz · B1 —');
assert.strictEqual(runScope.bsClockRunLabel({clock: 400}), 'Index 30 | 400 MHz');
runScope.status = {};
assert.strictEqual(runScope.bsClockRunLabel({boards: [board0]}), 'Index 28',
  'a missing estimate must not substitute the configured or reported MHz');

for (var index = 8; index <= 32; index++) {
  assert.strictEqual(scope.bsNominalFromClockIndex(index), index === 30 ? 400 : null);
}
assert.strictEqual(scope.bsClockIndexFromNominal(400), 30);
assert.strictEqual(scope.bsClockIndexFromNominal('400'), 30);
[null, undefined, true, '', '0400', '400x', '400.0', ' 400', '400\n', 260, 390, 410, 440, 480, 500, NaN].forEach(function(value) {
  assert.strictEqual(scope.bsClockIndexFromNominal(value), null, 'invalid nominal MHz ' + String(value));
});
scope.bsExperimentalClockIndex.enabled = true;
scope.bsSelectClockMode('global');
scope.bsGlobalClockIndex.index = 26;
scope.bsLinkedClockChanged('global', 'clock_index');
assert.strictEqual(scope.bsGlobalClockIndex.index, 26);
assert.strictEqual(scope.bsGlobalClockIndex.mhz, null, 'unmapped Index must not borrow a bridge echo as MHz');
assert.deepStrictEqual(Array.from(scope.bsClockIndexValues()), [26, 26, 26]);
assert.strictEqual(scope.bsClockIndexTrialState(0), 'Preliminary board data');
assert.strictEqual(scope.bsClockIndexTrialState(1), 'Untested on this board');
assert.strictEqual(scope.bsClockIndexTrialState(2), 'Untested on this board');
scope.bsGlobalClockIndex.index = 30;
scope.bsLinkedClockChanged('global', 'clock_index');
assert.strictEqual(scope.bsGlobalClockIndex.mhz, 400);
scope.bsGlobalClockIndex.mhz = 400;
scope.bsLinkedClockChanged('global', 'mhz');
assert.strictEqual(scope.bsGlobalClockIndex.index, 30, '400 must always select the default Index, never 22');
scope.bsGlobalClockIndex.index = 22;
scope.bsLinkedClockChanged('global', 'clock_index');
var beforeGlobal = writes.length;
scope.bsSaveClockSettings();
assert.strictEqual(writes.length, beforeGlobal, 'editing and opening confirmation must not write');
assert.strictEqual(scope.bsClockSaveConfirm.open, true);
assert(scope.bsClockSaveConfirm.messageHtml.includes('individual commands'));
assert(scope.bsClockSaveConfirm.messageHtml.includes('not measured frequency.<br>Instability or hardware damage is possible.</p>'));
assert(scope.bsClockSaveConfirm.messageHtml.includes('MHz unmapped') && !scope.bsClockSaveConfirm.messageHtml.includes('null nominal'));
scope.bsConfirmClockSettingsSave();
assert.strictEqual(writes.length, beforeGlobal + 1);
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-clock-mode')].value, 'individual');
assert.strictEqual(scope.options[scope.bsOptionIndex('blakestream-clock-scope')].value, 'global');
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-board-clock-index')].value, '22:22:22');
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-options')].value, '400:40:55');
scope.bsRefreshClockFromOptions();
assert.strictEqual(scope.bsClockMode, 'global');
assert.strictEqual(scope.bsGlobalClockIndex.mhz, null, 'saved canonical Index 22 must stay 22 with unknown MHz');
assert.strictEqual(scope.bsGlobalClockIndex.index, 22);
assert.strictEqual(scope.bsClockSettingsChanged(), false);
scope.bsGlobalClockIndex.mhz = 441;
scope.bsLinkedClockChanged('global', 'mhz');
assert.strictEqual(scope.bsClockIndexValues(), null);
scope.bsSaveClockSettings();
assert.strictEqual(writes.length, beforeGlobal + 1, 'invalid MHz cannot leave an old Index ready to save');
scope.bsGlobalClockIndex.mhz = 400;
scope.bsLinkedClockChanged('global', 'mhz');
scope.bsSaveClockSettings();
var staleApply = scope.bsClockSaveConfirm.apply;
scope.bsGlobalClockIndex.mhz = null;
scope.bsLinkedClockChanged('global', 'mhz');
assert.strictEqual(scope.bsClockSaveConfirm.open, false, 'editing cancels open inline confirmation');
staleApply();
assert.strictEqual(writes.length, beforeGlobal + 1, 'stale confirmation cannot apply after paired edit');
scope.bsSelectClockMode('individual');
scope.bsBoardClockIndex.board1 = 21;
scope.bsLinkedClockChanged(1, 'clock_index');
assert.strictEqual(scope.bsBoardClockIndex.board1, 21);
assert.strictEqual(scope.bsBoardClockIndex.board0, 22);
scope.bsBoardClockIndex.board2 = 16;
scope.bsLinkedClockChanged(2, 'clock_index');
assert.strictEqual(scope.bsBoardNominalMHz.board2, null);
assert.deepStrictEqual(Array.from(scope.bsClockIndexValues()), [22, 21, 16]);
scope.bsSelectClockMode('global');
scope.bsGlobalClockIndex.index = 26;
scope.bsLinkedClockChanged('global', 'clock_index');
scope.bsClockProfileName = 'All boards Index 26';
scope.bsNewClockProfile();
scope.bsSaveClockProfile();
var globalProfile = scope.bsSelectedClockProfile();
assert.strictEqual(globalProfile.scope, 'global');
assert.strictEqual(globalProfile.mode, 'individual');
assert.deepStrictEqual(Array.from(globalProfile.clock_indices), [26, 26, 26]);
scope.bsApplyClockProfile();
assert.strictEqual(scope.bsClockProfileApplyConfirm.open, true);
scope.bsConfirmClockProfileApply();
assert.strictEqual(scope.bsClockMode, 'global');
assert.strictEqual(scope.bsGlobalClockIndex.mhz, null);
assert.strictEqual(scope.bsGlobalClockIndex.index, 26, 'profile indices must not be remapped by a label correction');
var beforeBadProfile = writes.length;
globalProfile.clock_indices = [26, 30, 26];
scope.bsApplyClockProfile();
assert.strictEqual(writes.length, beforeBadProfile);
assert(errors[errors.length - 1].includes('unsupported mapping'));
var resetWrites = writes.length;
scope.bsClock.recover = 41;
scope.bsClock.cutoff = 54;
scope.bsDefaultClock('individual');
assert.strictEqual(scope.bsGlobalClockIndex.index, 26, 'individual default preserves global draft');
assert.deepStrictEqual(Array.from(scope.bsClockIndexValues()), [30, 30, 30]);
assert.strictEqual(scope.bsClock.recover, 41);
assert.strictEqual(scope.bsClock.cutoff, 54);
scope.bsSelectClockMode('global');
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, true, 'switching back to a non-default draft requires the override');
scope.bsDefaultClock('global');
assert.strictEqual(writes.length, resetWrites);
scope.bsSaveClockSettings();
assert.strictEqual(writes.length, resetWrites);
assert.strictEqual(scope.bsClockSaveConfirm.open, true);
scope.bsConfirmClockSettingsSave();
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, false);
assert.strictEqual(scope.bsGlobalClockIndex.index, 30);
assert.strictEqual(scope.bsGlobalClockIndex.mhz, 400);
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-options')].value, '400:41:54');
assert.strictEqual(scope.bsOptionIndex('baikal-board-clock-index'), -1);
scope.bsGlobalClockIndex.mhz = '';
scope.bsLinkedClockChanged('global', 'mhz');
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, true, 'blank fields cannot silently select default');
scope.bsSaveClockSettings();
assert.strictEqual(writes.length, resetWrites + 1);

var statusStart = source.indexOf('  $scope.bsDeviceClockView =');
var statusEnd = source.indexOf('  // Blakestream-GaintB: load saved pools', statusStart);
var storedView;
function statusScope(storage) {
  var s = {};
  vm.runInNewContext(source.slice(statusStart, statusEnd), {$scope:s, localStorage:storage});
  return s;
}
var storage = {getItem:function() { return storedView; }, setItem:function(key, value) { storedView = value; }};
var display = statusScope(storage);
assert.strictEqual(display.bsDeviceClockView, 'clock');
assert.strictEqual(display.bsDeviceClockText({Clock:400,SentClockIndex:30}), '400MHz');
display.bsToggleDeviceClockView();
assert.strictEqual(display.bsDeviceClockText({Clock:400,SentClockIndex:30,RequestedClockIndex:22}), '30');
assert.strictEqual(statusScope(storage).bsDeviceClockView, 'clock_index', 'display selection survives reload');
[undefined, null, 0, 7, 33, true, '30x', '030', '30\n'].forEach(function(value) {
  assert.strictEqual(display.bsDeviceClockText({SentClockIndex:value,RequestedClockIndex:30}), '\u2014');
});
display.bsToggleDeviceClockView();
for (var sent = 8; sent <= 32; sent++) {
  assert.strictEqual(display.bsDeviceClockText({ExperimentalClock:true,SentClockIndex:sent}), sent === 30 ? '400MHz' : '\u2014');
}
assert.strictEqual(display.bsDeviceClockText({ExperimentalClock:true,SentClockIndex:8,EstimatedClockMHz:210.4}), '210MHz');
assert.strictEqual(display.bsDeviceClockText({ExperimentalClock:true,SentClockIndex:32,EstimatedClockMHz:418.7}), '419MHz');
[null, undefined, '210', 0, -1, Infinity, NaN].forEach(function(mhz) {
  assert.strictEqual(display.bsDeviceClockText({ExperimentalClock:true,SentClockIndex:8,EstimatedClockMHz:mhz}), '\u2014');
});
assert.strictEqual(display.bsDeviceClockText({ExperimentalClock:true,SentClockIndex:0,EstimatedClockMHz:210}), '\u2014');
assert.strictEqual(display.bsDeviceClockText({Clock:0}), '\u2014');
for (const view of ['clock', 'clock_index']) {
  display.bsDeviceClockView = view;
  assert.strictEqual(display.bsDeviceClockText({Enabled:'N', Clock:400, SentClockIndex:30}), '\u2014');
  assert.strictEqual(display.bsDeviceClockText({Enabled:'Y', EffectivePool:-1, Clock:400, SentClockIndex:30}), '\u2014');
  assert.strictEqual(display.bsDeviceClockText({Enabled:'Y', EffectivePool:0, Clock:400, SentClockIndex:30}),
    view === 'clock' ? '400MHz' : '30');
}
storedView = 'invalid';
assert.strictEqual(statusScope(storage).bsDeviceClockView, 'clock');
var denied = statusScope({getItem:function() { throw Error('denied'); },setItem:function() { throw Error('denied'); }});
denied.bsToggleDeviceClockView();
assert.strictEqual(denied.bsDeviceClockView, 'clock_index');
scope.status = {minerUp: true, clockBaseline: {source: 'lab-example', algorithm: 'blake256r8', rows: [
  {clock_index: 30, ghs: 60, estimated_mhz: 400, measured_boards: [0, 1, 2], accepted_shares: 2400, board_windows: 3, hw_errors: 0},
  {clock_index: 32, ghs: 66, estimated_mhz: 440, measured_boards: [1], accepted_shares: 850, board_windows: 1, hw_errors: 0}
]}, devs: [0, 1, 2].map(function(id) { return {ID: id, ClockBaselineCompatible: true}; })};
scope.bsStatusReceivedAt = Date.now();
scope.bsClockMode = 'global';
scope.bsGlobalClockIndex.index = 32;
scope.bsLinkedClockChanged('global', 'clock_index');
assert.strictEqual(scope.bsClockMHzText('global'), '440');
assert.strictEqual(scope.bsClockGHsText('global', true), '198.0');
assert.strictEqual(scope.bsClockGHsText('global', false), '66.0');
assert.strictEqual(scope.bsClockGHsText(0, false), '66.0', 'shared example applies to other boards');
assert.strictEqual(scope.bsClockIndexTrialState(0), 'Untested on this board');
assert.strictEqual(scope.bsClockIndexTrialState(1), 'Preliminary board data');
var previewRows = scope.bsClockPreview([32, 32, 32], true).split('<br>');
assert(!previewRows[0].includes('untested on this board'));
assert(!previewRows[1].includes('untested on this board'), 'confirmation omits board qualification labels');
assert(!previewRows[2].includes('untested on this board'));
assert(previewRows[0].includes('Index <b>32</b> 66.0 GH/s lab estimate / 440 MHz est.'), 'compact estimated-rate preview');
assert(!/unverified|confirmed|experimental/.test(previewRows.join('')), 'qualification detail is not repeated in each board row');
scope.status.clockBaseline.rows[1].estimated_mhz = null;
assert(scope.bsClockPreview([32, 32, 32], true).includes('66.0 GH/s lab estimate / MHz unmapped'), 'missing MHz is not invented');
scope.status.clockBaseline.rows[1].estimated_mhz = 440;
assert(scope.bsClockPreview([30, 30, 30], false).includes('60.0 GH/s lab estimate / 400 MHz'), 'stock anchor remains nominal 400');
var guide = fs.readFileSync(path.join(root, 'TECHNICAL-GUIDE.md'), 'utf8');
assert(guide.includes('not a measured all-board result'), 'global extrapolation stays documented');
assert(guide.includes('`measured_boards`') && guide.includes('`board_windows`') && guide.includes('`hw_errors`'), 'baseline provenance stays documented');
assert(guide.includes('The **Est. MHz** readout is unverified'), 'frequency caveat stays documented');
var clockState = scope.bsClockSettingsState(), writeCount = writes.length;
scope.status.clockBaseline.rows[1].estimated_mhz = 430;
scope.status.clockBaseline.rows[1].ghs = 64;
assert.strictEqual(scope.bsClockMHzText('global'), '430');
assert.strictEqual(scope.bsClockSettingsState(), clockState, 'estimate updates never dirty saved clocks');
assert.strictEqual(writes.length, writeCount, 'display helpers never write settings');
scope.status.devs[0].ClockBaselineCompatible = false;
assert.strictEqual(scope.bsClockGHsText('global', true), 'Unavailable', 'no partial global total');
scope.status.devs[0].ClockBaselineEditorReference = true;
assert.strictEqual(scope.bsClockGHsText('global', true), '192.0', 'development reference supports the Global preview');
assert.strictEqual(scope.bsClockMHzText(0), '430', 'development reference supports the board MHz preview');
scope.status.devs[0].ClockBaselineEditorReference = false;
assert.strictEqual(scope.bsClockGHsText(1, false), '64.0');
scope.bsClockMode = 'individual';
scope.bsBoardClockIndex = {board0: 30, board1: 32, board2: 16};
assert.strictEqual(scope.bsClockMHzText(0), '400', 'nominal stock anchor survives missing baseline');
assert.strictEqual(scope.bsClockGHsText(0, false), 'Unavailable');
assert.strictEqual(scope.bsClockMHzText(2), 'Unavailable', 'never interpolate untested settings');
scope.bsStatusReceivedAt = 0;
assert.strictEqual(scope.bsClockMHzText(1), 'Unavailable', 'stale live compatibility cannot support an estimate');
scope.assignments = {
  '0': {primary: 'primary', failover: null},
  '1': {primary: 'primary', failover: 'backup'},
  '2': {primary: 'primary', failover: null}
};
scope.savedPools = {categories: [{pools: [{id: 'primary', algo: 'blake256r8'}]}]};
assert.strictEqual(scope.bsClockMHzText(1), '430', 'saved algorithm supports a static lab reference without fresh telemetry');
scope.status.minerUp = false;
scope.status.devs = [];
scope.bsClockMode = 'global';
scope.bsGlobalClockIndex.index = 32;
assert.strictEqual(scope.bsClockGHsText('global', true), '192.0', 'baseline survives an API outage');
assert.strictEqual(scope.bsClockCommandState(1), 'Command unavailable', 'reference does not invent a sent command');
scope.assignments['1'].primary = null;
assert.strictEqual(scope.bsClockGHsText('global', true), '128.0', 'global total includes only assigned boards');
assert.strictEqual(scope.bsClockGHsText(1, false), '\u2014', 'failover alone does not enable a board');
assert.strictEqual(scope.bsClockMHzText(1), '\u2014', 'an idle board has no estimated clock');
assert.strictEqual(scope.bsClockCommandState(1), 'Idle');
assert(scope.bsClockPreview([32, 30, 32], true).includes('Board 1: Idle'));
scope.bsMinerTab = 'clocks';
scope.bsCaptureClockSettingsBaseline();
var idleDraft = scope.bsBoardClockIndex.board1;
scope.bsDefaultPartialClockMode();
assert.strictEqual(scope.bsClockMode, 'individual');
assert.strictEqual(scope.bsBoardClockIndex.board0, 32);
assert.strictEqual(scope.bsBoardClockIndex.board2, 32);
assert.strictEqual(scope.bsBoardClockIndex.board1, idleDraft);
assert.strictEqual(scope.bsClockSettingsChanged(), false, 'defaulting the view does not dirty clock settings');
assert.strictEqual(writes.length, writeCount, 'selecting the default view makes no writes');
scope.bsBoardClockIndex.board0 = 30;
scope.bsDefaultPartialClockMode();
assert.strictEqual(scope.bsBoardClockIndex.board0, 30, 'a live update leaves the current edit alone');
scope.bsBoardClockIndex.board1 = null;
assert.strictEqual(scope.bsClockIndexValues()[1], scope.bsSavedBoardClockIndex(1),
  'an incomplete draft for an idle board cannot block an active board save');
scope.bsBoardClockIndex.board1 = idleDraft;
scope.bsDefaultClock('individual');
assert.strictEqual(scope.bsBoardClockIndex.board1, idleDraft, 'individual default preserves the idle board setting');
scope.bsMinerTab = 'pools';
scope.bsClockMode = 'global';
scope.assignments['1'].primary = 'primary';
scope.savedPools.categories[0].pools[0].algo = 'x11';
assert.strictEqual(scope.bsClockGHsText('global', true), 'Unavailable', 'no estimate for an unsupported saved algorithm');
scope.savedPools.categories[0].pools[0].algo = 'blake256r8';
scope.bsStatusReceivedAt = Date.now();
scope.status.clockBaseline.algorithm = 'x11';
assert.strictEqual(scope.bsClockGHsText(1, false), 'Unavailable');
assert(miner.includes('aria-label="Global estimated MHz"') && miner.includes('bsClockGHsText(board, false)'));
assert(!miner.includes('ng-change="bsLinkedClockChanged(board, \'mhz\')"'), 'estimated MHz is read-only');

// V2-only multi-algo controls and template gating checks
assert(miner.includes('ng-if="bsClockMultiAlgoEnabled()"'), 'miner V2 board algo/pool controls are strictly V2-gated');
assert(miner.includes('bsClockProfileDraft.includeAssignments'), 'profile includeAssignments toggle present');
assert(miner.includes('bsSelectedProfileDetails()'), 'selected profile detail preview present');
assert(status.includes('ng-show="bsStatusProfileSwitcherVisible()"'), 'status quick profile switcher strictly V2-gated');
assert(status.includes('bsApplyStatusProfile()') && status.includes('bs-status-devices-flip') && status.includes('bsConfirmStatusProfile()') && status.includes('bsCancelStatusProfileConfirm()'), 'status quick profile apply flips device details inline');

// V1 vs V2 behavior in CtrlMiner clock/profile sandbox
var v2HttpPosts = [];
var v2Errors = [];
var v2Successes = [];
var v2Confirm = null;
var v2ConfirmText = '';
var v2Parent = {
  options: [
    {key: 'baikal-options', value: '400:40:55'},
    {key: 'baikal-fan', value: '75'},
    {key: 'scan-time', value: '92'}
  ]
};
var v2Scope = Object.assign(Object.create(v2Parent), {
  settings: {userAutoFan: false, userAutoFanMin: 40, userAutoFanTarget: 36, userAutoFanMidTemp: 43, userAutoFanMidFan: 75, userAutoFanFull: 50},
  savedPools: {
    mixed_algorithms_allowed: false,
    categories: [
      {id: 'cat-blc', name: 'BLC', algo: 'blake256r8', pools: [{id: 'blc-b0', name: 'BLC Main', algo: 'blake256r8'}]},
      {id: 'cat-dcr', name: 'DCR', algo: 'decred', pools: [{id: 'dcr-b1', name: 'DCR Main', algo: 'decred'}, {id: 'dcr-fb', name: 'DCR Backup', algo: 'decred'}]},
      {id: 'cat-sia', name: 'SIA', algo: 'sia', pools: [{id: 'sia-b2', name: 'SIA Main', algo: 'sia'}]}
    ]
  },
  assignments: {
    '0': {primary: 'blc-b0', failover: null},
    '1': {primary: 'dcr-b1', failover: 'dcr-fb'},
    '2': {primary: 'sia-b2', failover: null}
  },
  bsMixedAlgorithmsAllowed: function() { return !!v2Scope.savedPools.mixed_algorithms_allowed; },
  bsNormalizeFanCurveValues: function() { return {min: 40, target: 36, midTemp: 43, midFan: 75, full: 50}; },
  bsHtmlEscape: function(s) { return String(s || ''); },
  sync: function(key, value) { v2HttpPosts.push({url: 'sync:' + key, body: JSON.parse(JSON.stringify(value))}); },
  bsConfirm: function(text, apply) { v2ConfirmText = text; v2Confirm = apply; }
});
var appliedRuleOptions;
var v2Ctx = {
  $scope: v2Scope,
  angular: {isArray: Array.isArray, toJson: JSON.stringify, extend: Object.assign, forEach: function(a, f) { a.forEach(f); }},
  $http: {
    post: function(url, body) {
      v2HttpPosts.push({url: url, body: JSON.parse(JSON.stringify(body))});
      return {success: function(fn) {
        if (url.indexOf('save_clock_profiles') >= 0) fn({ok: true, profiles: body.profiles});
        else if (url.indexOf('save_clock_rules') >= 0) fn({ok: true, rules: body.rules, options: appliedRuleOptions});
        else if (url.indexOf('apply_clock_profile') >= 0) {
          var profileOptions = v2Scope.options.map(function(row) {
            return row.key === 'baikal-fan' ? {key: 'baikal-fan', value: '75'} : row;
          });
          fn({ok: true, options: profileOptions, settings: {userAutoFan: false}, assignments: v2Scope.assignments});
        }
        else if (url.indexOf('save_clock_and_assignments') >= 0) {
          var nextOpts = [
            {key: 'baikal-options', value: '400:' + body.recover + ':' + body.cutoff},
            {key: 'baikal-clock-mode', value: body.mode},
            {key: 'blakestream-clock-scope', value: body.scope},
            {key: 'baikal-fan', value: '75'}
          ];
          if (body.experimental) {
            nextOpts.push({key: 'baikal-experimental-clock-index', value: true});
            nextOpts.push({key: 'baikal-board-clock-index', value: body.clock_indices.join(':')});
          }
          fn({ok: true, options: nextOpts, assignments: body.assignments});
        }
        return {error: function() {}};
      }};
    }
  },
  Alertify: {log: {error: function(m) { v2Errors.push(m); }, success: function(m) { v2Successes.push(m); }}},
  console: console
};
vm.runInNewContext(source.slice(start, end), v2Ctx);
vm.runInNewContext(source.slice(end, profileEnd), v2Ctx);
v2Scope.bsRefreshClockFromOptions();
v2Scope.bsRebuildClockPoolChoices();
v2Scope.bsSyncClockBoardPoolsFromAssignments();

// On V1 firmware (mixed_algorithms_allowed === false):
assert.strictEqual(v2Scope.bsClockMultiAlgoEnabled(), false, 'V1 disables multi-algo clock controls');
v2Scope.bsClockProfiles = [{
  id: 'p-v2-only', version: 2, mapping: 'bkb-v1-clock-index-1', name: 'Mixed V2',
  experimental: true, mode: 'individual', scope: 'individual', clock_indices: [24, 28, 30],
  fan_mode: 'manual', manual_fan: 75, include_assignments: true,
  board_assignments: {
    '0': {primary: 'blc-b0', failover: null, algo: 'blake256r8', pool_name: 'BLC Main'},
    '1': {primary: 'dcr-b1', failover: 'dcr-fb', algo: 'decred', pool_name: 'DCR Main'},
    '2': {primary: null, failover: null, algo: null, pool_name: null}
  }
}];
v2Scope.bsSelectedClockProfileId = 'p-v2-only';
v2Scope.bsApplyClockProfile();
assert.strictEqual(v2HttpPosts.length, 0, 'V1 must refuse board-assignment profile');
assert(v2Errors[v2Errors.length - 1].includes('Custom V2 firmware'), 'V1 refusal explains Custom V2 requirement');

// Switch to V2 firmware:
v2Scope.savedPools.mixed_algorithms_allowed = true;
assert.strictEqual(v2Scope.bsClockMultiAlgoEnabled(), true, 'V2 enables multi-algo clock controls');
assert.strictEqual(v2Scope.bsClockPoolChoices.length, 4, 'grouped pool choices cached');
assert.strictEqual(v2Scope.bsClockBoardAlgoLabel(0), 'Blakecoin');
assert.strictEqual(v2Scope.bsClockBoardAlgoLabel(1), 'Decred');
assert.strictEqual(v2Scope.bsClockBoardAlgoLabel(2), 'Sia');
assert(v2Scope.bsClockGlobalAlgoSummary().includes('B0 BLC') && v2Scope.bsClockGlobalAlgoSummary().includes('B2 SIA'));
assert.strictEqual(v2Scope.bsClockSettingsChanged(), false);

// Inline board pool change + idle toggle + atomic save_clock_and_assignments:
v2Scope.bsClockMode = 'individual';
v2Scope.bsBoardClockIndex = {board0: 24, board1: 28, board2: 30};
v2Scope.bsClockBoardPools['2'] = '';
v2Scope.bsClockBoardPoolChanged(2);
assert.strictEqual(v2Scope.bsClockBoardIdle(2), true, 'clearing inline pool marks board idle');
assert.strictEqual(v2Scope.bsClockBoardAlgoLabel(2), 'Idle');
assert.strictEqual(v2Scope.bsClockBoardPoolsDirty(), true);
assert.strictEqual(v2Scope.bsClockSettingsChanged(), true, 'inline pool change marks clock settings dirty');
v2Scope.bsSaveClockSettings();
assert.strictEqual(v2Scope.bsClockSaveConfirm.open, true);
assert(v2Scope.bsClockSaveConfirm.messageHtml.includes('BLC Main') && v2Scope.bsClockSaveConfirm.messageHtml.includes('Board 2: Idle'));
assert(v2Scope.bsClockSaveConfirm.rows[0].poolLabel.includes('BLC Main') && v2Scope.bsClockSaveConfirm.rows[2].idle === true);
v2Scope.bsConfirmClockSettingsSave();
var atomicSave = v2HttpPosts.find(function(p) { return p.url === 'f_blakestream.php?action=save_clock_and_assignments'; });
assert(atomicSave, 'V2 dirty board pools save atomically via save_clock_and_assignments');
assert.strictEqual(atomicSave.body.assignments['0'].primary, 'blc-b0');
assert.strictEqual(atomicSave.body.assignments['1'].failover, 'dcr-fb', 'compatible failover preserved');
assert.strictEqual(atomicSave.body.assignments['2'].primary, null, 'cleared board saved as idle');
assert.deepStrictEqual(atomicSave.body.clock_indices, [24, 28, 30]);
assert.strictEqual(Object.prototype.hasOwnProperty.call(v2Scope, 'options'), false, 'atomic clock save keeps inherited options');
assert.strictEqual(v2Parent.options[v2Scope.bsOptionIndex('baikal-board-clock-index')].value, '24:28:30');
assert.strictEqual(v2Parent.options[v2Scope.bsOptionIndex('scan-time')].value, '92', 'clock save keeps unrelated edits');

// Save V2 profile with board pools & manual fan:
v2Scope.bsClockProfileName = 'Night Mixed';
v2Scope.bsSelectedClockProfileId = '';
v2Scope.bsClockProfileDraft.includeAssignments = true;
v2Scope.bsManualFan = 75;
v2Scope.bsSaveClockProfile();
var savedV2Post = v2HttpPosts[v2HttpPosts.length - 1];
assert.strictEqual(savedV2Post.url, 'f_blakestream.php?action=save_clock_profiles');
var savedV2 = savedV2Post.body.profiles[savedV2Post.body.profiles.length - 1];
assert.strictEqual(savedV2.include_assignments, true);
assert.strictEqual(savedV2.fan_mode, 'manual');
assert.strictEqual(savedV2.manual_fan, 75);
assert.strictEqual(savedV2.board_assignments['0'].primary, 'blc-b0');
assert.strictEqual(savedV2.board_assignments['2'].primary, null);
var summaryText = v2Scope.bsClockProfileSummary(savedV2);
assert(summaryText.includes('B0 BLC:24') && summaryText.includes('B1 DCR:28') && summaryText.includes('B2 Idle') && summaryText.includes('manual fan 75%'));
assert(v2Scope.bsSelectedProfileDetails().includes('BLC Main') && v2Scope.bsSelectedProfileDetails().includes('Manual Fan 75%'));

// Apply V2 profile atomically via apply_clock_profile (single restart):
v2Confirm = null; v2ConfirmText = '';
v2Scope.bsApplyClockProfile();
assert.strictEqual(v2Confirm, null, 'V2 profile apply flips inline instead of modal bsConfirm');
assert.strictEqual(v2Scope.bsClockProfileApplyConfirm.open, true, 'V2 profile apply opens inline card flip');
assert(v2Scope.bsClockProfileApplyConfirm.messageHtml.includes('one miner restart') && v2Scope.bsClockProfileApplyConfirm.messageHtml.includes('Manual Fan <b>75%</b>'));
assert(v2Scope.bsClockProfileApplyConfirm.meta.includes('Manual 75%'));
assert.strictEqual(v2Scope.bsClockProfileApplyConfirm.rows[0].poolLabel, 'BLC Main \u00b7 Blakecoin');
assert.strictEqual(v2Scope.bsClockProfileApplyConfirm.rows[2].idle, true);
v2Parent.options[v2Scope.bsOptionIndex('baikal-fan')].value = '72';
v2Scope.bsManualFan = 72;
v2Scope.bsConfirmClockProfileApply();
assert.strictEqual(Object.prototype.hasOwnProperty.call(v2Scope, 'options'), false, 'profile apply keeps inherited options');
assert.strictEqual(v2Parent.options[v2Scope.bsOptionIndex('baikal-fan')].value, '75');
assert.strictEqual(v2Scope.bsManualFan, 75, 'an explicit profile fan value still applies');
assert.strictEqual(v2Scope.bsClockProfileApplyConfirm.open, false);
var applyPost = v2HttpPosts[v2HttpPosts.length - 1];
assert.strictEqual(applyPost.url, 'f_blakestream.php?action=apply_clock_profile');
assert.strictEqual(applyPost.body.id, savedV2.id);
assert.strictEqual(applyPost.body.apply_assignments, true);

// Missing saved pool blocks apply client-side with clear message:
v2Scope.bsClockProfiles.push({
  id: 'p-missing', version: 2, mapping: 'bkb-v1-clock-index-1', name: 'Broken',
  experimental: false, mode: 'global', scope: 'global', clock_indices: [30, 30, 30],
  include_assignments: true,
  board_assignments: {
    '0': {primary: 'deleted-id', failover: null, algo: 'blake256r8', pool_name: 'Old Pool'},
    '1': {primary: null, failover: null, algo: null, pool_name: null},
    '2': {primary: null, failover: null, algo: null, pool_name: null}
  }
});
v2Scope.bsSelectedClockProfileId = 'p-missing';
var beforeMissingCount = v2HttpPosts.length;
v2Scope.bsApplyClockProfile();
assert.strictEqual(v2HttpPosts.length, beforeMissingCount, 'missing pool profile must not post');
assert(v2Errors[v2Errors.length - 1].includes('Old Pool'), 'missing pool error names missing pool');

// Status page quick Profile Switcher (V2-only visibility + label + atomic apply)
var statusProfStart = source.indexOf('  $scope.bsStatusClockProfiles = [];');
var statusProfEnd = source.indexOf('  $scope.bsLoadStatusPools = function()', statusProfStart);
assert(statusProfStart > 0 && statusProfEnd > statusProfStart, 'status profile switcher block found');
var spPosts = [];
var spConfirm = null;
var spScope = {
  settings: {userAdjustableClocks: true},
  status: {firmware: {clocks_supported: true}},
  savedPools: v2Scope.savedPools,
  bsMixedAlgorithmsAllowed: function() { return false; },
  bsPoolById: function(id) { return id === 'blc-b0' ? {id: 'blc-b0', name: 'BLC Main', algo: 'blake256r8'} : null; },
  bsHtmlEscape: function(s) { return String(s || ''); },
  bsCoerceAssignments: function(a) { return a; },
  bsRebuildBoardCategories: function() {},
  bsLoadStatusPools: function() {},
  bsConfirm: function(text, apply) { spConfirm = apply; }
};
var spPendingSuccess = null;
vm.runInNewContext(source.slice(statusProfStart, statusProfEnd), {
  $scope: spScope,
  angular: {isArray: Array.isArray, extend: Object.assign, copy: function(x) { return JSON.parse(JSON.stringify(x)); }},
  bsPoolAlgorithmLabel: function(a) { return a === 'blake256r8' ? 'Blakecoin' : a; },
  $http: {
    post: function(url, body) {
      spPosts.push({url: url, body: body});
      return {success: function(fn) { spPendingSuccess = fn; return {error: function() {}}; }};
    }
  },
  Alertify: {log: {error: function() {}, success: function() {}}}
});
spScope.bsStatusClockProfiles = [savedV2];
assert.strictEqual(spScope.bsStatusProfileSwitcherVisible(), false, 'Status profile switcher hidden on V1/Stock');
spScope.bsMixedAlgorithmsAllowed = function() { return true; };
assert.strictEqual(spScope.bsStatusProfileSwitcherVisible(), true, 'Status profile switcher shown on V2 when profiles exist');
spScope.settings.userAdjustableClocks = false;
assert.strictEqual(spScope.bsStatusProfileSwitcherVisible(), false, 'Status profile switcher hidden when clocks disabled');
spScope.settings.userAdjustableClocks = true;
assert.strictEqual(spScope.bsStatusProfileOptionLabel(savedV2), 'Night Mixed (BLC:24 / DCR:28 / Idle)');
spScope.bsStatusProfileId = savedV2.id;
spScope.bsPoolById = function(id) {
  if (id === 'blc-b0') return {id: 'blc-b0', name: 'BLC Main', algo: 'blake256r8'};
  if (id === 'dcr-b1') return {id: 'dcr-b1', name: 'DCR Main', algo: 'decred'};
  return null;
};
spScope.bsApplyStatusProfile();
assert.strictEqual(spConfirm, null, 'Status profile apply uses inline device flip instead of modal overlay');
assert.strictEqual(spScope.bsStatusProfileConfirm.open, true, 'Status profile apply opens inline device flip');
assert.strictEqual(spScope.bsStatusProfileConfirm.name, 'Night Mixed');
assert.strictEqual(spScope.bsStatusProfileConfirm.boards.length, 3);
assert.strictEqual(spScope.bsStatusProfileConfirm.boards[0].pool, 'BLC Main');
assert.strictEqual(spScope.bsStatusProfileConfirm.boards[0].index, 24);
assert.strictEqual(spScope.bsStatusProfileConfirm.boards[2].idle, true);
assert.strictEqual(spPosts.length, 0, 'Status profile apply waits for inline confirmation before posting');
spScope.bsCancelStatusProfileConfirm();
assert.strictEqual(spScope.bsStatusProfileConfirm.open, false, 'Cancel closes inline device flip');
assert.strictEqual(spScope.bsStatusProfileConfirm.name, 'Night Mixed', 'confirm summary stays rendered during close flip');
assert.strictEqual(spPosts.length, 0);
spScope.bsApplyStatusProfile();
const spSyncedFields = [];
spScope.settingsFeatures = {userAutoFan: false};
spScope.bsSaveUserSettingsBaselineField = function(field) {
  spSyncedFields.push(field);
  if (spScope.settingsFeatures && spScope.settingsFeatures.hasOwnProperty(field)) {
    spScope.settingsFeatures[field] = !!spScope.settings[field];
  }
};
spScope.bsConfirmStatusProfile();
assert.strictEqual(spScope.bsStatusProfileApplying, true, 'Status profile apply enters applying state while request is in flight');
assert.strictEqual(spScope.bsStatusProfileConfirm.open, true, 'Device card stays flipped with spinner while request is in flight');
spScope.bsCancelStatusProfileConfirm();
assert.strictEqual(spScope.bsStatusProfileConfirm.open, true, 'Cancel cannot close card while profile apply request is in flight');
spPendingSuccess({ok: true, settings: {userAutoFan: true, userAutoFanMin: 45}, assignments: {}});
assert.strictEqual(spScope.settings.userAutoFan, true, 'Status profile apply updates settings.userAutoFan');
assert.strictEqual(spScope.settingsFeatures.userAutoFan, true, 'Status profile apply syncs settingsFeatures.userAutoFan draft');
assert(spSyncedFields.includes('userAutoFan'), 'Status profile apply reconciles userAutoFan baseline');
assert.strictEqual(spScope.bsStatusProfileApplying, false);
assert.strictEqual(spScope.bsStatusProfileConfirm.open, false, 'Card flips back once server confirms apply');
assert.strictEqual(spScope.bsStatusProfileRestarting.active, true, 'Restarting pill appears after flip back until sgminer restarts');
assert.strictEqual(spScope.bsStatusProfileRestarting.name, 'Night Mixed');
assert.strictEqual(spScope.bsStatusProfileRestarting.sawDown, true, 'idle start initializes sawDown=true so first healthy poll clears restarting badge');
spScope.bsClearStatusProfileRestarting();
assert.strictEqual(spScope.bsStatusProfileRestarting.active, false);
assert.strictEqual(spPosts.length, 1);
assert.strictEqual(spPosts[0].url, 'f_blakestream.php?action=apply_clock_profile');
assert.strictEqual(spPosts[0].body.id, savedV2.id);

// Regression: deferred restart and all-idle profiles must NOT start the 25s restarting spinner.
spScope.bsApplyStatusProfile();
spScope.bsConfirmStatusProfile();
spPendingSuccess({ok: true, restarted: false, restart_pending: true, message: 'Restart deferred', settings: {}, assignments: {}});
assert.strictEqual(spScope.bsStatusProfileRestarting.active, false, 'restarted:false must not enter restarting spinner');
spScope.bsApplyStatusProfile();
spScope.bsConfirmStatusProfile();
spPendingSuccess({ok: true, restarted: true, settings: {}, assignments: {
  '0': {primary: null, failover: null},
  '1': {primary: null, failover: null},
  '2': {primary: null, failover: null}
}});
assert.strictEqual(spScope.bsStatusProfileRestarting.active, false, 'all-idle profile must not wait 25s for sgminer restart');
// Regression: clock-only profile (no assignments returned) on an already-idle miner skips 25s spinner.
const clockOnlyProf = Object.assign({}, savedV2, {id: 'clock-only-1', name: 'Clock Only', include_assignments: false});
spScope.bsStatusClockProfiles = [savedV2, clockOnlyProf];
spScope.bsStatusProfileId = clockOnlyProf.id;
spScope.assignments = {
  '0': {primary: null, failover: null},
  '1': {primary: null, failover: null},
  '2': {primary: null, failover: null}
};
spScope.bsApplyStatusProfile();
spScope.bsConfirmStatusProfile();
spPendingSuccess({ok: true, restarted: true, all_boards_idle: true, settings: {}});
assert.strictEqual(spScope.bsStatusProfileRestarting.active, false, 'clock-only profile on idle miner skips 25s restarting spinner');
// Also verify client fallback when server omits all_boards_idle and d.assignments on idle miner:
spScope.bsApplyStatusProfile();
spScope.bsConfirmStatusProfile();
spPendingSuccess({ok: true, restarted: true, settings: {}});
assert.strictEqual(spScope.bsStatusProfileRestarting.active, false, 'client idle fallback skips 25s spinner for clock-only profile');
// Regression: explicit server all_boards_idle: false must NOT be overridden by stale client all-idle snapshot.
spScope.bsApplyStatusProfile();
spScope.bsConfirmStatusProfile();
spPendingSuccess({ok: true, restarted: true, all_boards_idle: false, settings: {}});
assert.strictEqual(spScope.bsStatusProfileRestarting.active, true, 'explicit server all_boards_idle:false preserves restarting indicator even if client snapshot is all-idle');
spScope.bsClearStatusProfileRestarting();

// Regression: navigating away ($destroy) while Status profile apply is in flight
// MUST reconcile profile-owned Auto Fan settings/baseline while preserving unrelated unsaved Settings edits.
const navStart = source.indexOf('  $scope.bsStatusClockProfiles = [];');
const navEnd = source.indexOf('  // Refresh temp state', navStart);
const navDestroyStart = source.indexOf("  $scope.$on('$destroy', function(){", navEnd);
const navDestroyEnd = source.indexOf('  });', navDestroyStart) + 5;
assert(navStart > 0 && navDestroyStart > navEnd);
let navPendingSuccess = null;
let navDestroyCb = null;
let navTimers = 0;
const navSynced = [];
const navScope = {
  settings: {userAdjustableClocks: true, userAutoFan: false, userTimezone: 'America/Chicago', liveMax: 120, userDev: true},
  settingsFeatures: {userAutoFan: false, userDev: true},
  status: {firmware: {clocks_supported: true}},
  bsRestartUi: {clock: false, statusProfile: false},
  savedPools: v2Scope.savedPools,
  bsMixedAlgorithmsAllowed: function() { return true; },
  bsPoolById: function() { return {id: 'blc-b0', name: 'BLC Main', algo: 'blake256r8'}; },
  bsHtmlEscape: function(s) { return String(s || ''); },
  bsCoerceAssignments: function(a) { return a; },
  bsRebuildBoardCategories: function() {},
  bsLoadStatusPools: function() {},
  bsLoadTempState: function() {},
  bsSaveUserSettingsBaselineField: function(f) {
    navSynced.push(f);
    if (navScope.settingsFeatures.hasOwnProperty(f)) navScope.settingsFeatures[f] = !!navScope.settings[f];
  },
  $on: function(ev, cb) { if (ev === '$destroy') navDestroyCb = cb; }
};
const navTimeout = function() { navTimers++; return {}; };
navTimeout.cancel = function() {};
vm.runInNewContext(
  source.slice(navStart, navEnd) + '\n' + source.slice(navDestroyStart, navDestroyEnd),
  {
    $scope: navScope,
    $timeout: navTimeout,
    angular: {isArray: Array.isArray, extend: Object.assign, copy: function(x) { return JSON.parse(JSON.stringify(x)); }},
    bsPoolAlgorithmLabel: function(a) { return a; },
    $http: {
      get: function() { return {success: function() { return {error: function() {}}; }}; },
      post: function() { return {success: function(fn) { navPendingSuccess = fn; return {error: function() {}}; }}; }
    },
    Alertify: {log: {error: function() {}, success: function() {}, create: function() {}}}
  }
);
navScope.bsStatusClockProfiles = [savedV2];
navScope.bsStatusProfileId = savedV2.id;
navScope.bsApplyStatusProfile();
navScope.bsConfirmStatusProfile();
assert.strictEqual(navScope.bsRestartUi.statusProfile, true, 'Status profile apply exempts active progress UI from miner-down dimming');
navDestroyCb(); // User navigates to Settings and edits unrelated timezone/liveMax/userDev before server replies
assert.strictEqual(navScope.bsRestartUi.statusProfile, false, 'Status $destroy clears bsRestartUi.statusProfile');
navPendingSuccess({
  ok: true,
  settings: {userAutoFan: true, userAutoFanMin: 45, userTimezone: 'UTC', liveMax: 50, userDev: false},
  assignments: {'0': {primary: 'blc-b0', failover: null}, '1': {primary: null, failover: null}, '2': {primary: null, failover: null}}
});
assert.strictEqual(navScope.settings.userAutoFan, true, 'destroyed Status controller still updates shared settings.userAutoFan');
assert.strictEqual(navScope.settings.userAutoFanMin, 45, 'destroyed Status controller updates profile-owned fan curve fields');
assert.strictEqual(navScope.settingsFeatures.userAutoFan, true, 'destroyed Status controller still syncs settingsFeatures.userAutoFan draft');
assert.strictEqual(navScope.settings.userTimezone, 'America/Chicago', 'late profile response preserves unrelated userTimezone edit');
assert.strictEqual(navScope.settings.liveMax, 120, 'late profile response preserves unrelated liveMax edit');
assert.strictEqual(navScope.settings.userDev, true, 'late profile response preserves unrelated userDev edit');
assert(navSynced.includes('userAutoFan') && !navSynced.includes('userTimezone') && !navSynced.includes('liveMax') && !navSynced.includes('userDev'),
  'only profile-owned fields reconcile Settings baseline');
assert.strictEqual(navScope.bsStatusProfileRestarting.active, false, 'destroyed Status controller does not start restarting badge');
assert.strictEqual(navScope.bsRestartUi.statusProfile, false, 'late response after Status destroy keeps bsRestartUi.statusProfile false');
assert.strictEqual(navTimers, 0, 'destroyed Status controller schedules no post-destroy timer');
// Regression: legacy profile without fan_mode returns applied_settings without userAutoFan
// and must NOT overwrite a user's pending Auto Fan toggle draft on Settings.
navScope.settings.userAutoFan = false;
navScope.settingsFeatures.userAutoFan = false;
navSynced.length = 0;
navPendingSuccess({
  ok: true,
  settings: {userAutoFan: true, userAutoFanMin: 48, userTimezone: 'UTC'},
  applied_settings: {userAutoFanMin: 48, userAutoFanTarget: 36, userAutoFanMidTemp: 43, userAutoFanMidFan: 75, userAutoFanFull: 50},
  assignments: {'0': {primary: 'blc-b0', failover: null}, '1': {primary: null, failover: null}, '2': {primary: null, failover: null}}
});
assert.strictEqual(navScope.settings.userAutoFan, false, 'legacy profile without fan_mode preserves Auto Fan toggle draft');
assert.strictEqual(navScope.settingsFeatures.userAutoFan, false, 'legacy profile without fan_mode preserves settingsFeatures.userAutoFan draft');
assert.strictEqual(navScope.settings.userAutoFanMin, 48, 'legacy profile still syncs owned fan curve fields');
assert(!navSynced.includes('userAutoFan'), 'legacy profile without fan_mode does not touch userAutoFan baseline');

// SD-saved personal clock estimates in Clocks & Fan (15m & 50 shares gate + multi-algo)
assert(miner.includes('ng-if="bsClockControlsEnabled() && bsClockMultiAlgoEnabled()"'), 'Clock Rules form is strictly V2-gated');
assert(miner.includes('bsSaveClockRule()') && miner.includes('bsApplyClockRulesNow()'), 'Clock Rules actions wired');
v2Scope.bsClockBoardPools = {'0': 'blc-b0', '1': 'dcr-b1', '2': 'sia-b2'};
v2Scope.bsClockBoardPoolsLoaded = true;
v2Scope.bsClockMode = 'individual';
v2Scope.bsBoardClockIndex = {board0: 30, board1: 28, board2: 30};
v2Scope.status = {
  clockEstimates: {
    version: 1,
    min_seconds: 3600,
    entries: {
      '0:blake256r8:30': {board: 0, algo: 'blake256r8', clock_index: 30, seconds: 4200, accepted: 550, ghs: 64.12, qualified: true},
      '1:decred:28': {board: 1, algo: 'decred', clock_index: 28, seconds: 3600, accepted: 250, ghs: 53.24, qualified: true},
      '2:sia:30': {board: 2, algo: 'sia', clock_index: 30, seconds: 3000, accepted: 60, ghs: 27.08, qualified: false}
    }
  }
};
assert.strictEqual(v2Scope.bsClockGHsText(0, false), '64.1', 'qualified personal estimate overrides Blakecoin board');
assert.strictEqual(v2Scope.bsClockGHsText(1, false), '53.2', 'qualified personal estimate displays Decred GH/s');
assert.strictEqual(v2Scope.bsClockGHsText(2, false), 'Unavailable', 'unqualified (<1h) Sia stays Unavailable');
assert.strictEqual(v2Scope.bsClockGHsText('global', true), 'Unavailable', 'mixed algorithms never sum into Global total');
v2Scope.status.clockEstimates.entries['2:sia:30'] = {board: 2, algo: 'sia', clock_index: 30, seconds: 3600, accepted: 155, ghs: 27.08, qualified: true};
assert.strictEqual(v2Scope.bsClockGHsText(2, false), '27.1', 'qualified Sia estimate displays immediately');
assert(v2Scope.bsClockPreview([30, 28, 30], true).includes('53.2 GH/s recorded avg'), 'confirm preview uses recorded avg');

// Same algo across active boards sums into Global Est. GH/s (including sibling fallback)
v2Scope.bsClockBoardPools = {'0': 'dcr-b1', '1': 'dcr-b1', '2': ''};
v2Scope.bsClockMode = 'global';
v2Scope.bsGlobalClockIndex.index = 28;
assert.strictEqual(v2Scope.bsClockGHsText(0, false), '53.2', 'board without its own 1h entry falls back to sibling board avg');
v2Scope.status.clockEstimates.entries['0:decred:28'] = {board: 0, algo: 'decred', clock_index: 28, seconds: 3600, accepted: 280, ghs: 52.8, qualified: true};
assert.strictEqual(v2Scope.bsClockGHsText('global', true), '106.0', 'same-algo personal estimates sum for Global total');
assert.strictEqual(v2Scope.bsClockGHsText('global', false), '53.0', 'same-algo personal estimates average per active board');

// Category default vs specific pool override clock rules on V2 (including category colors)
v2Scope.savedPools.categories[1].color = '#109b6c';
v2Scope.bsClockRules = {version: 1, categories: {'cat-dcr': 28}, pools: {'dcr-b1': 24}};
v2Scope.bsRebuildClockPoolChoices();
assert.strictEqual(v2Scope.bsClockRuleChips.length, 2, 'rule chips built for category and pool');
assert.strictEqual(v2Scope.bsClockRuleChips[0].color, '#109b6c', 'category rule chip carries category color');
assert.strictEqual(v2Scope.bsClockRuleChips[1].color, '#109b6c', 'pool rule chip inherits category color');
var dcrChoice = v2Scope.bsClockPoolChoices.find(function(c) { return c.id === 'dcr-b1'; });
assert.strictEqual(dcrChoice.color, '#109b6c', 'board pool choice carries category color');
assert.strictEqual(dcrChoice.groupColor, '#109b6c', 'board pool optgroup carries category color');
assert.strictEqual(v2Scope.bsClockRuleForPool('dcr-b1').index, 24, 'specific pool override wins over category default');
assert.strictEqual(v2Scope.bsClockRuleForPool('dcr-fb').index, 28, 'other pool in category inherits category default');
assert.strictEqual(v2Scope.bsClockRuleForPool('blc-b0'), null, 'unmatched pool has no rule');

// Selecting a pool in Clocks & Fan auto-fills its rule index on that board
v2Scope.bsClockMode = 'individual';
v2Scope.bsBoardClockIndex = {board0: 30, board1: 30, board2: 30};
v2Scope.bsClockBoardPools = {'0': 'dcr-fb', '1': 'dcr-b1', '2': 'blc-b0'};
v2Scope.bsClockBoardPoolChanged(0);
v2Scope.bsClockBoardPoolChanged(1);
assert.strictEqual(v2Scope.bsBoardClockIndex.board0, 28, 'category rule auto-fills board 0 index');
assert.strictEqual(v2Scope.bsBoardClockIndex.board1, 24, 'pool override auto-fills board 1 index');
assert(v2Scope.bsClockBoardRuleNote(0).includes('Idx 28') && v2Scope.bsClockBoardRuleNote(1).includes('Idx 24'));

// Save & remove rule via save_clock_rules
v2Scope.bsClockRuleDraft = {target: 'cat:cat-sia', index: 31};
v2Scope.bsSaveClockRule();
var rulePost = v2HttpPosts[v2HttpPosts.length - 1];
assert.strictEqual(rulePost.url, 'f_blakestream.php?action=save_clock_rules');
assert.strictEqual(rulePost.body.apply_now, false);
assert.strictEqual(rulePost.body.rules.categories['cat-sia'], 31);

// Regression: switching from a ruled pool to an unruled pool in Clocks & Fan
// restores the board's base index instead of leaking the rule's index into the editor.
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {'dcr-b1': 32}, base_indices: [30, 30, 30], base_experimental: false};
v2Scope.assignments = {'0': {primary: 'blc-b0', failover: null}, '1': {primary: 'dcr-b1', failover: null}, '2': {primary: 'sia-b2', failover: null}};
v2Parent.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-experimental-clock-index', value: true},
  {key: 'baikal-board-clock-index', value: '30:32:30'}
];
v2Scope.bsRefreshClockFromOptions();
v2Scope.bsClockBoardPools = {'0': 'blc-b0', '1': 'dcr-b1', '2': 'sia-b2'};
assert.strictEqual(v2Scope.bsBoardClockIndex.board1, 32);
v2Scope.bsClockBoardPools['1'] = 'blc-b0';
v2Scope.bsClockBoardPoolChanged(1);
assert.strictEqual(v2Scope.bsBoardClockIndex.board1, 30, 'switching off ruled pool restores base index 30 instead of keeping 32');

// Removing the only rule keeps Apply Rules / Restore Base Clocks active when base_indices differs from saved options.
assert(miner.includes('ng-if="bsClockRuleChips.length || bsClockRulesNeedApply()"'), 'Apply Rules stays visible after removing last rule');
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {}, base_indices: [30, 30, 30], base_experimental: false};
v2Scope.bsRebuildClockRuleChoices();
assert.strictEqual(v2Scope.bsClockRuleChips.length, 0);
assert.strictEqual(v2Scope.bsClockRulesNeedApply(), true, 'pending base restoration still needs apply after last rule removed');
v2Confirm = null; v2ConfirmText = '';
v2Scope.bsApplyClockRulesNow();
assert.strictEqual(v2Confirm, null, 'Apply Rules flips inline instead of modal bsConfirm');
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.open, true, 'Apply Rules opens inline Restore Base Clocks flip');
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.title, 'Restore Base Clocks');
assert(v2Scope.bsClockRulesApplyConfirm.messageHtml.includes('restore base'), 'confirm flip notes restoring base clock index');
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.rows[1].state, 'restore');
v2Scope.bsCancelClockRulesApply();
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.open, false);
v2Scope.bsApplyClockRulesNow();
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.open, true);
v2Scope.bsConfirmClockRulesApply();
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.open, false);
var restoreRulePost = v2HttpPosts[v2HttpPosts.length - 1];
assert.strictEqual(restoreRulePost.url, 'f_blakestream.php?action=save_clock_rules');
assert.strictEqual(restoreRulePost.body.apply_now, true);
assert(!('base_indices' in restoreRulePost.body.rules), 'client never sends base_indices in save_clock_rules payload');

// Estimate provenance titles & aria-labels on Miner Clocks & Fan match Status stages/sources
v2Scope.bsClockBoardPools = {'0': 'blc-b0', '1': 'dcr-b1', '2': 'sia-b2'};
v2Scope.bsClockMode = 'individual';
v2Scope.bsBoardClockIndex = {board0: 30, board1: 28, board2: 30};
v2Scope.status.clockEstimates.entries['0:blake256r8:30'].stage = '4w';
v2Scope.status.clockEstimates.entries['1:decred:28'].stage = '1h';
assert.strictEqual(v2Scope.bsClockGHsTitle(0), 'Your history (4w finalized)');
assert.strictEqual(v2Scope.bsClockGHsTitle(1), 'Your history (1h)');
assert(v2Scope.bsClockGHsAriaLabel(0).includes('Your history (4w finalized)'));
assert(miner.includes('aria-label="{{bsClockGHsAriaLabel(board)}}"') && miner.includes("bsClockGHsTitle('global')"));

// Regression: switching a board off a ruled pool while in Global mode splits
// into Individual mode so Global mode never serializes the ruled index onto the unruled pool.
v2Scope.bsClockRules = {version: 1, categories: {'cat-blc': 32}, pools: {}, base_indices: [30, 30, 30], base_experimental: false};
v2Scope.assignments = {'0': {primary: 'blc-b0', failover: null}, '1': {primary: 'blc-b0', failover: null}, '2': {primary: 'blc-b0', failover: null}};
v2Scope.bsClockMode = 'global';
v2Scope.bsGlobalClockIndex = {index: 32};
v2Scope.bsBoardClockIndex = {board0: 32, board1: 32, board2: 32};
v2Scope.bsBoardNominalMHz = {board0: 400, board1: 400, board2: 400};
v2Scope.bsClockBoardPools = {'0': 'blc-b0', '1': 'dcr-b1', '2': 'blc-b0'};
v2Scope.bsClockBoardRuleApplied = {0: true, 1: true, 2: true};
v2Scope.bsClockBoardPoolChanged(1);
assert.strictEqual(v2Scope.bsClockMode, 'individual', 'switching off ruled pool in global mode splits into individual mode');
assert.strictEqual(v2Scope.bsBoardClockIndex.board1, 30, 'board switched off ruled pool restores base index 30');
assert.strictEqual(v2Scope.bsBoardClockIndex.board0, 32, 'remaining ruled board 0 keeps 32');
assert.strictEqual(v2Scope.bsBoardClockIndex.board2, 32, 'remaining ruled board 2 keeps 32');

// Regression: mixed 4w finalized + 1h provisional sibling blend never labels 4w finalized
v2Scope.status.clockEstimates.entries['0:decred:20'] = {
  board: 0, algo: 'decred', clock_index: 20, ghs: 44.0, seconds: 2419200, accepted: 50000, stage: '4w', finalized: true, qualified: true
};
v2Scope.status.clockEstimates.entries['1:decred:20'] = {
  board: 1, algo: 'decred', clock_index: 20, ghs: 42.0, seconds: 3600, accepted: 200, stage: '1h', finalized: false, qualified: true
};
v2Scope.bsClockBoardPools = {'0': 'blc-b0', '1': 'dcr-b1', '2': 'dcr-b1'};
var mixedSibUi = v2Scope.bsClockPersonalEstimate(20, 2);
assert(mixedSibUi && mixedSibUi.stage === '1h' && mixedSibUi.finalized === false,
  'Miner sibling blend mixing 4w finalized and 1h provisional does not report 4w finalized');

// Regression: verified default-index live Model fallback shared between Status & Miner,
// and Miner Est. GH/s readouts expose focus-visible provenance tooltips.
var origEstEntries = v2Scope.status.clockEstimates.entries;
v2Scope.status.minerUp = true;
v2Scope.bsStatusReceivedAt = Date.now();
v2Scope.status.clockBaseline = {source: 'lab-example', algorithm: 'blake256r8', rows: [
  {clock_index: 28, ghs: 57.5, estimated_mhz: 380},
  {clock_index: 30, ghs: 61.5, estimated_mhz: 400}
]};
v2Scope.status.clockEstimates = {version: 1, min_seconds: 3600, entries: {}};
v2Scope.status.devs = [
  {ID: 0, Enabled: 'Y', Algo: 'blake256r8', Clock: 400, RequestedClock: 400, ExperimentalClock: false, CommandVerified: true, ClockBaselineCompatible: true, EstimatedHashrate: 58400, EstimateSource: 'Model'},
  {ID: 1, Enabled: 'Y', Algo: 'decred', Clock: 400, SentClockIndex: 20, ExperimentalClock: true, CommandVerified: true, EstimatedHashrate: null, EstimateSource: 'Unavailable'},
  {ID: 2, Enabled: 'Y', Algo: 'sia', Clock: 400, SentClockIndex: 25, ExperimentalClock: true, CommandVerified: true, EstimatedHashrate: null, EstimateSource: 'Unavailable'}
];
v2Scope.bsClockMode = 'individual';
v2Scope.bsClockBoardPools = {'0': 'blc-b0', '1': 'dcr-b1', '2': 'sia-b2'};
v2Scope.bsBoardClockIndex = {board0: 30, board1: 20, board2: 25};
assert.strictEqual(v2Scope.bsClockGHsNumber(0), 58.4, 'default-index verified board shares live Model fallback with Status');
assert.strictEqual(v2Scope.bsClockGHsTitle(0), 'Model', 'default-index verified board provenance reports Model matching Status');
// Regression: preview & confirm rows label live Model fallback as Model (not recorded avg).
var modelPreviewHtml = v2Scope.bsClockPreview([30, 20, 25], false);
var modelPreviewRows = v2Scope.bsClockPreviewRows([30, 20, 25]);
assert(modelPreviewHtml.includes('58.4 GH/s Model') && !modelPreviewHtml.includes('58.4 GH/s recorded avg'),
  'bsClockPreview labels live Model fallback as Model');
assert.strictEqual(modelPreviewRows[0].estimateText, '58.4 GH/s Model',
  'bsClockPreviewRows labels live Model fallback as Model');
v2Scope.bsBoardClockIndex.board0 = 28;
assert.strictEqual(v2Scope.bsClockGHsTitle(0), 'Lab baseline', 'previewing non-live index still falls back to Lab baseline');
v2Scope.status.clockEstimates = {version: 1, min_seconds: 3600, entries: origEstEntries};
// Regression: pool-only switch onto a rule-30 pool keeps explicit_reset=false and edited_boards=false,
// while clicking Default sets explicit_reset=true and typing a clock index sets edited_boards[b]=true.
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {'blc-b0': 30, 'dcr-b1': 28}, base_indices: [26, 30, 30], base_experimental: true};
v2Scope.assignments = {'0': {primary: 'dcr-b1', failover: null}, '1': {primary: 'blc-b0', failover: null}, '2': {primary: 'blc-b0', failover: null}};
v2Parent.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-experimental-clock-index', value: true},
  {key: 'baikal-board-clock-index', value: '28:30:30'}
];
v2Scope.bsRefreshClockFromOptions();
v2Scope.bsClockBoardPools = {'0': 'blc-b0', '1': 'blc-b0', '2': 'blc-b0'};
v2Scope.bsClockBoardPoolChanged(0);
assert.strictEqual(v2Scope.bsExperimentalClockIndex.enabled, false, 'pool-only switch onto rule-30 pool produces stock effective draft');
assert.strictEqual(v2Scope.bsClockExplicitReset, false, 'pool-only switch does not mark explicit_reset');
assert.strictEqual(v2Scope.bsClockEditedBoards[0], false, 'pool-only switch does not mark board 0 explicitly edited');
assert.strictEqual(v2Scope.bsClockEditedBoards[1], false, 'pool-only switch does not mark board 1 explicitly edited');
assert.strictEqual(v2Scope.bsClockEditedBoards[2], false, 'pool-only switch does not mark board 2 explicitly edited');
v2Scope.bsDefaultClock('individual');
assert.strictEqual(v2Scope.bsClockExplicitReset, true, 'clicking Default marks explicit_reset');
v2Scope.bsBoardClockIndex.board0 = 27;
v2Scope.bsLinkedClockChanged(0, 'index');
assert.strictEqual(v2Scope.bsClockExplicitReset, false, 'typing a clock index clears explicit_reset');
assert.strictEqual(v2Scope.bsClockEditedBoards[0], true, 'typing a clock index marks that board explicitly edited');
assert.strictEqual(v2Scope.bsClockBoardManualBase[0], 27, 'typing a clock index records manual base 27');
// Regression:
// 1. Typing 27 then picking ruled pool dcr-b1 (rule 28) clears edited_boards[0] while keeping manual base 27!
v2Scope.bsClockBoardPools['0'] = 'dcr-b1';
v2Scope.bsClockBoardPoolChanged(0);
assert.strictEqual(v2Scope.bsBoardClockIndex.board0, 28, 'ruled pool applies rule index 28');
assert.strictEqual(v2Scope.bsClockEditedBoards[0], false, 'picking ruled pool clears edited_boards[0] so rule index is not saved as base');
assert.strictEqual(v2Scope.bsClockBoardManualBase[0], 27, 'pre-rule manual edit 27 is preserved as manual base');
// 2. Clicking Default then picking ruled pool clears explicit_reset so rule index 28 is applied!
v2Scope.bsDefaultClock('global');
assert.strictEqual(v2Scope.bsClockExplicitReset, true, 'global Default sets explicit_reset');
v2Scope.bsClockBoardPools['0'] = 'dcr-b1';
v2Scope.bsClockBoardPoolChanged(0);
assert.strictEqual(v2Scope.bsClockExplicitReset, false, 'picking pool after Default clears explicit_reset');
assert.strictEqual(v2Scope.bsBoardClockIndex.board0, 28, 'picking ruled pool after Default shows rule index 28');
assert.strictEqual(v2Scope.bsClockEditedBoards[0], false, 'picking ruled pool after Default clears edited_boards[0]');
assert.strictEqual(v2Scope.bsClockBoardManualBase[0], 30, 'manual base remains 30 from Default');
// 3. Individual Default with idle board 2 does NOT set explicit_reset and does not touch idle board 2!
v2Scope.bsRefreshClockFromOptions();
v2Scope.bsClockMode = 'individual';
v2Scope.bsClockBoardPools = {'0': 'blc-b0', '1': 'dcr-b1', '2': ''};
v2Scope.bsDefaultClock('individual');
assert.strictEqual(v2Scope.bsClockExplicitReset, false, 'individual Default with idle board does not set full explicit_reset');
assert.strictEqual(v2Scope.bsClockEditedBoards[0], true);
assert.strictEqual(v2Scope.bsClockEditedBoards[1], true);
assert.strictEqual(v2Scope.bsClockEditedBoards[2], false, 'idle board 2 is not marked edited by individual Default');
assert.strictEqual(v2Scope.bsClockBoardManualBase[2], null, 'idle board 2 manual base stays null');
// Regression:
// A. Pre-save type 26 -> pick ruled pool (rule 28) -> switch to unruled pool sia-b2 shows 26 in widget, confirm dialog, and save body!
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {'blc-b0': 30, 'dcr-b1': 28}, base_indices: [30, 30, 30], base_experimental: false};
v2Scope.assignments = {'0': {primary: 'blc-b0', failover: null}, '1': {primary: 'sia-b2', failover: null}, '2': {primary: 'sia-b2', failover: null}};
v2Parent.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-board-clocks', value: '400:400:400'}
];
v2Scope.bsSyncClockBoardPoolsFromAssignments();
v2Scope.bsRefreshClockFromOptions();
v2Scope.bsClockMode = 'individual';
v2Scope.bsBoardClockIndex.board0 = 26;
v2Scope.bsLinkedClockChanged(0, 'index');
v2Scope.bsClockBoardPools['0'] = 'dcr-b1';
v2Scope.bsClockBoardPoolChanged(0);
assert.strictEqual(v2Scope.bsBoardClockIndex.board0, 28, 'ruled pool temporarily shows rule 28');
v2Scope.bsClockBoardPools['0'] = 'sia-b2';
v2Scope.bsClockBoardPoolChanged(0);
assert.strictEqual(v2Scope.bsBoardClockIndex.board0, 26, 'leaving ruled pool before save restores unsaved manual base 26 instead of stale saved base 30');
assert.strictEqual(v2Scope.bsExperimentalClockIndex.enabled, true, 'leaving ruled pool before save preserves experimental=true for manual base 26');
var postsBeforeLeave = v2HttpPosts.length;
v2Scope.bsSaveClockSettings();
assert.strictEqual(v2Scope.bsClockSaveConfirm.open, true);
assert.strictEqual(v2Scope.bsClockSaveConfirm.experimental, true, 'confirm dialog reflects experimental manual base 26');
assert.strictEqual(v2Scope.bsClockSaveConfirm.rows[0].index, 26, 'confirm dialog shows board 0 index 26 matching server save');
v2Scope.bsConfirmClockSettingsSave();
assert.strictEqual(v2HttpPosts.length, postsBeforeLeave + 1);
var leavePost = v2HttpPosts[v2HttpPosts.length - 1];
assert.strictEqual(leavePost.url, 'f_blakestream.php?action=save_clock_and_assignments');
assert.deepStrictEqual(leavePost.body.clock_indices, [26, 30, 30]);
assert.strictEqual(leavePost.body.manual_base_indices[0], 26);
// B. Individual Default WITHOUT a pool change when board 0 already shows 30 under a rule (saved base 26)
//    enables Save and routes through save_clock_and_assignments (without assignments) preserving edit intent!
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {'blc-b0': 30}, base_indices: [26, 30, 24], base_experimental: true};
v2Scope.assignments = {'0': {primary: 'blc-b0', failover: null}, '1': {primary: 'sia-b2', failover: null}, '2': null};
v2Parent.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-board-clocks', value: '400:400:400'},
  {key: 'baikal-experimental-clock-index', value: true},
  {key: 'baikal-board-clock-index', value: '30:30:24'}
];
v2Scope.bsSyncClockBoardPoolsFromAssignments();
v2Scope.bsRefreshClockFromOptions();
assert.strictEqual(v2Scope.bsClockSettingsChanged(), false, 'clean baseline before Individual Default');
v2Scope.bsDefaultClock('individual');
assert.strictEqual(v2Scope.bsClockBoardPoolsDirty(), false, 'pools are unchanged');
assert.strictEqual(v2Scope.bsClockSettingsChanged(), true, 'Individual Default on rule-30 board with base 26 enables Save even without pool change');
var postsBeforeDefOnly = v2HttpPosts.length;
v2Scope.bsSaveClockSettings();
v2Scope.bsConfirmClockSettingsSave();
assert.strictEqual(v2HttpPosts.length, postsBeforeDefOnly + 1);
var defOnlyPost = v2HttpPosts[v2HttpPosts.length - 1];
assert.strictEqual(defOnlyPost.url, 'f_blakestream.php?action=save_clock_and_assignments', 'clock-only Individual Default on V2 routes through save_clock_and_assignments to preserve edit intent');
assert.strictEqual(Object.prototype.hasOwnProperty.call(defOnlyPost.body, 'assignments'), false, 'unchanged pools omit assignments key');
assert.strictEqual(defOnlyPost.body.explicit_reset, false);
assert.deepStrictEqual(defOnlyPost.body.edited_boards, [true, true, false]);
assert.deepStrictEqual(defOnlyPost.body.manual_base_indices, [30, 30, null]);
// C. Regression: $scope.sync() .error() surfaces HTTP 409 conflict messages in Alertify
var syncStart = source.indexOf('$scope.sync = function(');
var syncEnd = source.indexOf('$scope.syncDelay = function(', syncStart);
assert(syncStart > 0 && syncEnd > syncStart, 'locate $scope.sync implementation');
var syncAlerts = [];
var syncBroadcasts = [];
var syncScope = {settings: {}, options: [{key: 'baikal-options', value: '400:40:55'}], tick: function() {}, $broadcast: function(ev) { syncBroadcasts.push(ev); }};
var syncWin = {location: {href: ''}};
var syncCtx = {
  $scope: syncScope,
  $rootScope: {},
  $window: syncWin,
  angular: {isArray: Array.isArray, toJson: JSON.stringify, copy: function(x) { return JSON.parse(JSON.stringify(x)); }, forEach: function(a, f) { a.forEach(f); }},
  Alertify: {log: {create: function(t, m) { syncAlerts.push([t, m]); }, error: function(m) { syncAlerts.push(['error', m]); }}},
  $http: {
    post: function() {
      var okCbs = [];
      var errCbs = [];
      var req = {
        success: function(fn) { okCbs.push(fn); return req; },
        error: function(fn) { errCbs.push(fn); return req; }
      };
      req._ok = function(d) { okCbs.forEach(function(fn) { fn(d); }); };
      req._fail = function(d, s) { errCbs.forEach(function(fn) { fn(d, s); }); };
      return req;
    }
  }
};
vm.runInNewContext(source.slice(syncStart, syncEnd), syncCtx);
var syncReq409 = syncScope.sync('options', [{key: 'baikal-options', value: '400:40:55'}], 1);
syncReq409._fail({code: 'unsupported_algorithm', data: [{key: 'baikal-options', value: '400:40:55'}], info: [{type: 'error', text: 'An assigned pool uses an unsupported algorithm.'}]}, 409);
assert.deepStrictEqual(syncAlerts[0], ['error', 'An assigned pool uses an unsupported algorithm.'], '$scope.sync surfaces HTTP 409 d.info error in Alertify');
// Regression: JSON 401 redirects to login.php instead of taking the toast branch,
// and HTTP 200 options save error does NOT broadcast bsOptionsLoaded (preserving unsaved clock draft).
var syncReq401 = syncScope.sync('options', [{key: 'baikal-options', value: '400:40:55'}], 1);
syncReq401._fail({ok: false, error: 'not logged in'}, 401);
assert.strictEqual(syncWin.location.href, 'login.php', '$scope.sync redirects to login.php on JSON 401');
assert.strictEqual(syncAlerts.length, 1, 'JSON 401 redirects without falling through to toast branch');
var syncReq200Err = syncScope.sync('options', [{key: 'baikal-options', value: '400:40:55'}], 1);
syncReq200Err._ok({data: [{key: 'baikal-options', value: '400:40:55'}], info: [{type: 'error', text: 'Miner options save failed'}]});
assert.strictEqual(syncBroadcasts.length, 0, 'HTTP 200 options save error must not broadcast bsOptionsLoaded or reset clock draft');
var syncReq200Ok = syncScope.sync('options', [{key: 'baikal-options', value: '400:40:55'}], 1);
syncReq200Ok._ok({data: [{key: 'baikal-options', value: '400:40:55'}], info: [{type: 'success', text: 'Miner options saved'}]});
assert.deepStrictEqual(syncBroadcasts, ['bsOptionsLoaded'], 'HTTP 200 options save success broadcasts bsOptionsLoaded');
// Regression: switching board 0 to Idle after staging manual index 26 (directly or via ruled pool)
// aligns widget, confirm dialog, and save payload (clearing stale manual base/edit flag for the idled board).
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {'dcr-b1': 28}, base_indices: [30, 30, 30], base_experimental: false};
v2Scope.assignments = {'0': {primary: 'blc-b0', failover: null}, '1': {primary: 'sia-b2', failover: null}, '2': {primary: 'sia-b2', failover: null}};
v2Parent.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-board-clocks', value: '400:400:400'}
];
v2Scope.bsSyncClockBoardPoolsFromAssignments();
v2Scope.bsRefreshClockFromOptions();
v2Scope.bsClockMode = 'individual';
v2Scope.bsBoardClockIndex.board0 = 26;
v2Scope.bsLinkedClockChanged(0, 'index');
v2Scope.bsClockBoardPools['0'] = 'dcr-b1';
v2Scope.bsClockBoardPoolChanged(0);
v2Scope.bsClockBoardPools['0'] = '';
v2Scope.bsClockBoardPoolChanged(0);
assert.strictEqual(v2Scope.bsBoardClockIndex.board0, 30, 'switching to Idle restores saved base 30 instead of unsaved 26');
assert.strictEqual(v2Scope.bsExperimentalClockIndex.enabled, false, 'switching to Idle reflects stock non-experimental state');
assert.strictEqual(v2Scope.bsClockBoardManualBase[0], null, 'switching to Idle clears unsaved manual base on that board');
assert.strictEqual(v2Scope.bsClockEditedBoards[0], false, 'switching to Idle clears edited flag on that board');
var postsBeforeIdle = v2HttpPosts.length;
v2Scope.bsSaveClockSettings();
assert.strictEqual(v2Scope.bsClockSaveConfirm.experimental, false, 'confirm dialog shows stock for idled board');
v2Scope.bsConfirmClockSettingsSave();
assert.strictEqual(v2HttpPosts.length, postsBeforeIdle + 1);
var idlePost = v2HttpPosts[v2HttpPosts.length - 1];
assert.deepStrictEqual(idlePost.body.clock_indices, [30, 30, 30]);
assert.strictEqual(idlePost.body.experimental, false);
assert.deepStrictEqual(idlePost.body.edited_boards, [false, false, false]);
assert.deepStrictEqual(idlePost.body.manual_base_indices, [null, null, null]);
// Regression: board 0 already running on ruled pool dcr-b1 (index 28) with saved base 30,
// edited to 26 (clearing bsClockBoardRuleApplied), then immediately switched to Idle -> submits stock 30, NOT 28!
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {'dcr-b1': 28}, base_indices: [30, 30, 30], base_experimental: false};
v2Scope.assignments = {'0': {primary: 'dcr-b1', failover: null}, '1': {primary: 'sia-b2', failover: null}, '2': {primary: 'sia-b2', failover: null}};
v2Parent.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-board-clocks', value: '400:400:400'},
  {key: 'baikal-experimental-clock-index', value: true},
  {key: 'baikal-board-clock-index', value: '28:30:30'}
];
v2Scope.bsSyncClockBoardPoolsFromAssignments();
v2Scope.bsRefreshClockFromOptions();
v2Scope.bsBoardClockIndex.board0 = 26;
v2Scope.bsLinkedClockChanged(0, 'index');
v2Scope.bsClockBoardPools['0'] = '';
v2Scope.bsClockBoardPoolChanged(0);
assert.strictEqual(v2Scope.bsBoardClockIndex.board0, 30, 'idling a manually edited ruled board restores saved base 30 instead of saved ruled index 28');
assert.strictEqual(v2Scope.bsExperimentalClockIndex.enabled, false, 'idling a manually edited ruled board with stock base produces stock confirmation');
var postsBeforeRuledEditIdle = v2HttpPosts.length;
v2Scope.bsSaveClockSettings();
assert.strictEqual(v2Scope.bsClockSaveConfirm.experimental, false, 'confirm dialog shows Apply Clock Settings (stock), not Apply Custom Clock');
v2Scope.bsConfirmClockSettingsSave();
assert.strictEqual(v2HttpPosts.length, postsBeforeRuledEditIdle + 1);
var ruledEditIdlePost = v2HttpPosts[v2HttpPosts.length - 1];
assert.deepStrictEqual(ruledEditIdlePost.body.clock_indices, [30, 30, 30]);
assert.strictEqual(ruledEditIdlePost.body.experimental, false);
assert.deepStrictEqual(ruledEditIdlePost.body.edited_boards, [false, false, false]);
assert.deepStrictEqual(ruledEditIdlePost.body.manual_base_indices, [null, null, null]);
// Regression: Clock Rules confirmation snapshots its previewed rules, blocks Apply while busy,
// and cancels if rules or assignments change.
v2Scope.bsClockRulesBusy = false;
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {'dcr-b1': 28}};
v2Scope.assignments = {'0': {primary: 'dcr-b1', failover: null}, '1': {primary: null, failover: null}, '2': {primary: null, failover: null}};
v2Parent.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-board-clocks', value: '400:400:400'}
];
v2Scope.bsSyncClockBoardPoolsFromAssignments();
v2Scope.bsRefreshClockFromOptions();
v2Scope.bsClockRulesBusy = true;
v2Scope.bsApplyClockRulesNow();
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.open, false, 'busy rule persistence blocks opening Apply Rules');
v2Scope.bsClockRulesBusy = false;
v2Scope.bsApplyClockRulesNow();
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.open, true);
// Mutating live bsClockRules after opening confirmation must not alter the snapshotted payload submitted on confirm.
v2Scope.bsClockRules.pools['dcr-b1'] = 18;
const postsBeforeRuleSnap = v2HttpPosts.length;
v2Scope.bsConfirmClockRulesApply();
assert.strictEqual(v2HttpPosts.length, postsBeforeRuleSnap + 1);
const snapRuleBody = v2HttpPosts[v2HttpPosts.length - 1].body;
assert.strictEqual(snapRuleBody.rules.pools['dcr-b1'], 28,
  'confirmed Apply Rules submits the snapshotted rule value previewed to the user');
assert.deepStrictEqual(snapRuleBody.expected_assignments, {'0': 'dcr-b1', '1': null, '2': null},
  'confirmed Apply Rules sends previewed board assignments for server lock check');
assert.deepStrictEqual(snapRuleBody.expected_indices, [28, 30, 30],
  'confirmed Apply Rules sends previewed board indices for server lock check');
// Re-syncing assignments while Apply Rules confirmation is open invalidates the stale preview.
v2Scope.bsClockRules = {version: 1, categories: {}, pools: {'dcr-b1': 28}};
v2Scope.bsApplyClockRulesNow();
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.open, true);
v2Scope.bsSyncClockBoardPoolsFromAssignments();
assert.strictEqual(v2Scope.bsClockRulesApplyConfirm.open, false, 'assignment change cancels open Apply Rules confirmation');
// Regression: dirty unsaved pool selection MUST remain dirty after an
// independent Clock Rules options refresh (bsRefreshClockFromOptions) and become clean when reverted.
v2Scope.assignments = {'0': {primary: 'dcr-b1', failover: null}, '1': {primary: null, failover: null}, '2': {primary: null, failover: null}};
v2Parent.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-board-clocks', value: '400:400:400'}
];
v2Scope.bsSyncClockBoardPoolsFromAssignments();
v2Scope.bsRefreshClockFromOptions();
assert.strictEqual(v2Scope.bsClockSettingsChanged(), false, 'clean baseline before unsaved pool edit');
v2Scope.bsClockBoardPools['1'] = 'sia-b2';
assert.strictEqual(v2Scope.bsClockBoardPoolsDirty(), true);
assert.strictEqual(v2Scope.bsClockSettingsChanged(), true, 'unsaved pool edit enables Save Clock Settings');
// Independent Clock Rules apply returns updated options for board 0 without saving board 1 pool draft.
appliedRuleOptions = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-board-clocks', value: '400:400:400'},
  {key: 'baikal-experimental-clock-index', value: true},
  {key: 'baikal-board-clock-index', value: '28:30:30'}
];
v2Scope.bsPersistClockRules(v2Scope.bsClockRules, true, '', {
  expected_assignments: {'0': 'dcr-b1', '1': null, '2': null}, expected_indices: [28, 30, 30]
});
assert.strictEqual(Object.prototype.hasOwnProperty.call(v2Scope, 'options'), false, 'rule apply keeps inherited options');
assert.strictEqual(v2Parent.options[v2Scope.bsOptionIndex('baikal-board-clock-index')].value, '28:30:30');
assert.strictEqual(v2Scope.bsClockBoardPools['1'], 'sia-b2', 'unsaved board 1 pool draft preserved');
assert.strictEqual(v2Scope.bsClockSettingsChanged(), true, 'Save Clock Settings stays enabled for unsaved pool draft after options refresh');
v2Scope.bsClockBoardPools['1'] = '';
assert.strictEqual(v2Scope.bsClockSettingsChanged(), false, 'reverting pool draft back to saved state disables Save Clock Settings cleanly');
assert(miner.includes('class="bs-clock-estimate bs-tip" tabindex="0" data-tip="{{bsClockGHsTitle(board)}}" aria-label="{{bsClockGHsAriaLabel(board)}}"'),
  'Miner board Est. GH/s uses focus-visible tooltip with provenance');
assert(miner.includes('class="bs-clock-estimate bs-tip" tabindex="0" data-tip="{{bsClockGHsTitle(\'global\')}}" aria-label="{{bsClockGHsAriaLabel(\'global\')}}"'),
  'Miner global Est. GH/s uses focus-visible tooltip with provenance');
assert(miner.includes('bs-card-flip') && miner.includes('bs-inline-row-flip') &&
       miner.includes('bsConfirmClockProfileApply()') && miner.includes('bsConfirmDeleteClockProfile()') &&
       miner.includes('bsConfirmClockRulesApply()'),
  'Clock Profiles apply/delete and Clock Rules apply use inline flips');
var confirmRowsCss = css.match(/\.bs-clock-confirm-rows\s*\{([^}]+)\}/);
assert(confirmRowsCss && /font-size:\s*14px;/.test(confirmRowsCss[1]), 'Apply Clock Settings detail rows use enlarged 14px typography');
var readoutsCss = css.match(/\.bs-clock-readouts\s*\{([^}]+)\}/);
assert(readoutsCss && /grid-template-columns:\s*minmax\(0,\s*1fr\)\s+minmax\(0,\s*1fr\);/.test(readoutsCss[1]),
  'Est. GH/s and Est. MHz share equal width so Unavailable fits without clipping');
var estimateCss = css.match(/\.bs-clock-estimate\s*\{([^}]+)\}/);
var estimateTextCss = css.match(/\.bs-clock-estimate-text\s*\{([^}]+)\}/);
assert(estimateCss && !/overflow:\s*hidden/.test(estimateCss[1]) && /overflow:\s*visible;/.test(estimateCss[1]),
  'bs-clock-estimate tooltip host stays unclipped so ::after tooltips render freely');
assert(estimateTextCss && /overflow:\s*hidden;/.test(estimateTextCss[1]) && /text-overflow:\s*ellipsis;/.test(estimateTextCss[1]),
  'inner bs-clock-estimate-text handles truncation cleanly without clipping tooltips');
assert((miner.match(/class="bs-clock-estimate-text"/g) || []).length === 6,
  'all 6 clock estimate outputs wrap text in inner bs-clock-estimate-text span');
assert(css.includes('@media (max-width: 1199px)') && !css.includes('@media (max-width: 1160px)'),
  'clock grid breakpoint aligns with Bootstrap 1200px container breakpoint');
assert(css.includes('.bs-glass-page .bs-btn-accent.bs-btn-busy[disabled]') && miner.includes("'bs-btn-busy': bsClockSaving || bsClockRestarting.active"),
  'busy Save Clock Settings button retains high-contrast legibility');
assert(miner.includes('ng-click="bsSelectClockMode(\'global\')" ng-disabled="bsClockSaving"') &&
       miner.includes('ng-click="bsSelectClockMode(\'individual\')" ng-disabled="bsClockSaveConfirm.open || bsClockSaving"') &&
       miner.includes('ng-model="bsClock.recover" ng-change="bsCancelClockSettingsSave()" ng-disabled="bsClockSaving"') &&
       miner.includes('ng-model="bsClock.cutoff" ng-change="bsCancelClockSettingsSave()" ng-disabled="bsClockSaving"'),
  'scope radios and temperature inputs are locked during bsClockSaving');
assert(css.includes('.bs-clock-estimate.bs-clock-estimate-muted') && miner.includes('bs-clock-estimate-muted'),
  'Unavailable clock estimates use compact muted styling');

// Regression: strict ES5 in controllers.js (no Array.prototype.find) + miner-down exemption in index.php.
assert(!/\.(find|findIndex|includes|startsWith|endsWith)\(/.test(source),
  'overlay/var/www/ng/controllers.js must remain strict ES5 without ES2015 .find/.includes helpers');
const indexPhpSrc = fs.readFileSync(path.join(root, 'overlay/var/www/index.php'), 'utf8');
assert(indexPhpSrc.includes('down: status.minerDown && !bsRestartUi.clock && !bsRestartUi.statusProfile'),
  'index.php exempts active restart progress displays from ancestor .container.down dimming');

// Regression: Clock Control applying/restarting indicator lifecycle (save_clock_and_assignments + sync options + destroy).
assert(miner.includes('bs-clock-status-pill') && miner.includes('ng-show="bsClockSaving || bsClockRestarting.active"'),
  'Clock Control header shows applying/restarting indicator pill');
assert(miner.includes("bsClockSaving ? 'Applying...' : (bsClockRestarting.active ? 'Restarting...' : 'Save Clock Settings')"),
  'Save Clock Settings button shows live Applying.../Restarting... spinner state');
const clkWatches = {};
let clkDestroy = null;
let clkPendingPost = null;
let clkPendingSync = null;
let clkTimers = [];
const clkParent = {
  options: [
    {key: 'baikal-options', value: '400:40:55'},
    {key: 'baikal-clock-mode', value: 'individual'},
    {key: 'blakestream-clock-scope', value: 'individual'},
    {key: 'baikal-board-clocks', value: '400:400:400'},
    {key: 'baikal-fan', value: '75'}
  ],
  status: {minerUp: true, minerSession: 'sess-1'},
  bsRestartUi: {clock: false, statusProfile: false}
};
const clkScope = Object.create(clkParent);
Object.assign(clkScope, {
  bsMinerTab: 'clocks',
  settings: {userAutoFan: false},
  savedPools: v2Scope.savedPools,
  assignments: {'0': {primary: 'blc-b0', failover: null}, '1': {primary: 'dcr-b1', failover: null}, '2': {primary: null, failover: null}},
  bsMixedAlgorithmsAllowed: function() { return true; },
  bsNormalizeFanCurveValues: function() { return {min: 40, target: 36, midTemp: 43, midFan: 75, full: 50}; },
  bsHtmlEscape: function(s) { return String(s || ''); },
  $watch: function(expr, cb) { clkWatches[expr] = cb; },
  $on: function(ev, cb) { if (ev === '$destroy') clkDestroy = cb; },
  sync: function() {
    const req = {
      success: function(fn) { req._ok = fn; return req; },
      error: function(fn) { req._err = fn; return req; }
    };
    clkPendingSync = req;
    return req;
  }
});
const clkTimeout = function(fn) {
  const token = {fn: fn, cancelled: false};
  clkTimers.push(token);
  return token;
};
clkTimeout.cancel = function(tok) { if (tok) tok.cancelled = true; };
vm.runInNewContext(source.slice(start, end), {
  $scope: clkScope,
  $timeout: clkTimeout,
  angular: {isArray: Array.isArray, toJson: JSON.stringify, copy: function(x) { return JSON.parse(JSON.stringify(x)); }, extend: Object.assign, forEach: function(a, f) { a.forEach(f); }},
  $http: {
    post: function(url, body) {
      const req = {
        url: url, body: body,
        success: function(fn) { req._ok = fn; return req; },
        error: function(fn) { req._err = fn; return req; }
      };
      clkPendingPost = req;
      return req;
    }
  },
  Alertify: {log: {error: function() {}, success: function() {}, create: function() {}, log: function() {}}},
  console: console
});
clkScope.bsSyncClockBoardPoolsFromAssignments();
clkScope.bsRefreshClockFromOptions();
clkScope.bsBoardClockIndex.board0 = 26;
clkScope.bsLinkedClockChanged(0, 'clock_index');
clkScope.bsSaveClockSettings();
assert.strictEqual(clkScope.bsClockSaveConfirm.open, true);
clkScope.bsConfirmClockSettingsSave();
assert.strictEqual(clkScope.bsClockSaveConfirm.open, false, 'confirmation flips back immediately');
assert.strictEqual(clkScope.bsClockSaving, true, 'bsClockSaving shows Applying indicator immediately on confirm');
assert.strictEqual(clkParent.bsRestartUi.clock, true, 'bsRestartUi.clock exempts active Applying state from miner-down dimming');
assert.strictEqual(clkScope.bsClockRestarting.active, false);
clkPendingPost._ok({
  ok: true, restarted: true, all_boards_idle: false,
  options: [
    {key: 'baikal-options', value: '400:40:55'},
    {key: 'baikal-clock-mode', value: 'individual'},
    {key: 'blakestream-clock-scope', value: 'individual'},
    {key: 'baikal-board-clocks', value: '400:400:400'},
    {key: 'baikal-experimental-clock-index', value: true},
    {key: 'baikal-board-clock-index', value: '26:30:30'}
  ]
});
assert.strictEqual(clkScope.bsClockSaving, false, 'bsClockSaving clears once server responds');
assert.strictEqual(clkScope.bsClockRestarting.active, true, 'bsClockRestarting shows Restarting indicator until sgminer restarts');
assert.strictEqual(clkParent.bsRestartUi.clock, true, 'bsRestartUi.clock stays true while Restarting on clocks tab');
clkScope.bsMinerTab = 'pools';
clkScope.bsSyncClockRestartUi();
assert.strictEqual(clkParent.bsRestartUi.clock, false, 'switching away from clocks tab releases miner-down exemption');
clkScope.bsMinerTab = 'clocks';
clkScope.bsSyncClockRestartUi();
assert.strictEqual(clkParent.bsRestartUi.clock, true, 'returning to clocks tab restores miner-down exemption while Restarting');
assert.strictEqual(clkTimers.length, 1);
// Transient API blip followed by SAME minerSession must NOT clear Restarting prematurely,
// and must reset sawDown so a subsequent Up poll with missing minerSession also keeps Restarting active.
clkParent.status = {minerUp: false, minerDown: true, minerSession: ''};
clkWatches['status.minerUp']();
assert.strictEqual(clkScope.bsClockRestarting.sawDown, true);
assert.strictEqual(clkScope.bsClockRestarting.active, true);
clkParent.status = {minerUp: true, minerDown: false, minerSession: 'sess-1'};
clkWatches['status.minerSession']();
assert.strictEqual(clkScope.bsClockRestarting.active, true, 'same minerSession after transient down poll keeps Restarting active');
assert.strictEqual(clkScope.bsClockRestarting.sawDown, false, 'original minerSession returning clears stale sawDown');
clkParent.status = {minerUp: true, minerDown: false, minerSession: ''};
clkWatches['status.minerSession']();
assert.strictEqual(clkScope.bsClockRestarting.active, true, 'Up with missing session after original session returned does not clear Restarting early');
// Genuine new minerSession clears Restarting and cancels fallback timer.
clkParent.status = {minerUp: true, minerDown: false, minerSession: 'sess-2'};
clkWatches['status.minerSession']();
assert.strictEqual(clkScope.bsClockRestarting.active, false, 'new minerSession clears Restarting indicator');
assert.strictEqual(clkParent.bsRestartUi.clock, false, 'new minerSession clears bsRestartUi.clock');
assert.strictEqual(clkTimers[0].cancelled, true, 'fallback timeout cancelled when restart finishes');
// Fallback 25s timer expiry clears Restarting cleanly if no new session arrives.
clkScope.bsBoardClockIndex.board0 = 25;
clkScope.bsLinkedClockChanged(0, 'clock_index');
clkScope.bsSaveClockSettings();
clkScope.bsConfirmClockSettingsSave();
assert.strictEqual(clkScope.bsClockSaving, true);
// Mode switches and default actions are ignored while bsClockSaving is true.
clkScope.bsSelectClockMode('global');
assert.strictEqual(clkScope.bsClockMode, 'individual', 'bsSelectClockMode is ignored while bsClockSaving');
clkScope.bsDefaultClock('global');
assert.strictEqual(clkScope.bsBoardClockIndex.board0, 25, 'bsDefaultClock is ignored while bsClockSaving');
clkPendingPost._ok({ok: true, restarted: true, all_boards_idle: false, options: clkParent.options});
assert.strictEqual(clkScope.bsClockRestarting.active, true);
clkTimers[clkTimers.length - 1].fn();
assert.strictEqual(clkScope.bsClockRestarting.active, false, '25s fallback timeout clears Restarting indicator');
// all_boards_idle: true skips restarting indicator
clkScope.bsBoardClockIndex.board0 = 27;
clkScope.bsLinkedClockChanged(0, 'clock_index');
clkScope.bsSaveClockSettings();
clkScope.bsConfirmClockSettingsSave();
assert.strictEqual(clkScope.bsClockSaving, true);
clkPendingPost._ok({ok: true, restarted: true, all_boards_idle: true, options: clkParent.options});
assert.strictEqual(clkScope.bsClockSaving, false);
assert.strictEqual(clkScope.bsClockRestarting.active, false, 'all_boards_idle skips restarting indicator');
// restarted: false skips restarting indicator
clkScope.bsBoardClockIndex.board0 = 28;
clkScope.bsLinkedClockChanged(0, 'clock_index');
clkScope.bsSaveClockSettings();
clkScope.bsConfirmClockSettingsSave();
clkPendingPost._ok({ok: true, restarted: false, all_boards_idle: false, options: clkParent.options});
assert.strictEqual(clkScope.bsClockRestarting.active, false, 'restarted:false skips restarting indicator');
// HTTP error clears bsClockSaving cleanly
clkScope.bsBoardClockIndex.board0 = 29;
clkScope.bsLinkedClockChanged(0, 'clock_index');
clkScope.bsSaveClockSettings();
clkScope.bsConfirmClockSettingsSave();
assert.strictEqual(clkScope.bsClockSaving, true);
clkPendingPost._err({error: 'busy'});
assert.strictEqual(clkScope.bsClockSaving, false, 'error clears bsClockSaving cleanly');
// Temp-only sync('options') path sets bsClockSaving and transitions to bsClockRestarting
clkScope.bsSyncClockBoardPoolsFromAssignments();
clkScope.bsRefreshClockFromOptions();
clkScope.bsClock.recover = 41;
clkScope.bsSaveClockSettings();
clkScope.bsConfirmClockSettingsSave();
assert.strictEqual(clkScope.bsClockSaving, true, 'sync options path shows Applying indicator while in flight');
clkPendingSync._ok({restarted: true, all_boards_idle: false, info: [{type: 'success', text: 'Miner options saved'}]});
assert.strictEqual(clkScope.bsClockSaving, false);
assert.strictEqual(clkScope.bsClockRestarting.active, true, 'sync options path shows Restarting indicator until sgminer restarts');
// $destroy while Restarting is active cancels the active restart timer immediately.
const activeRestartTimer = clkTimers[clkTimers.length - 1];
assert.strictEqual(activeRestartTimer.cancelled, false, 'active restart timer is live before $destroy');
clkDestroy();
assert.strictEqual(clkScope.bsClockRestarting.active, false, '$destroy clears active restarting indicator');
assert.strictEqual(clkParent.bsRestartUi.clock, false, '$destroy clears bsRestartUi.clock');
assert.strictEqual(activeRestartTimer.cancelled, true, '$destroy cancels active restart timer');

// $destroy during in-flight save prevents late post-destroy timers while still merging shared options in place.
let clk2Destroy = null;
let clk2PendingPost = null;
const clk2Timers = [];
const clk2Parent = {
  options: [
    {key: 'baikal-options', value: '400:40:55'},
    {key: 'baikal-clock-mode', value: 'individual'},
    {key: 'blakestream-clock-scope', value: 'individual'},
    {key: 'baikal-board-clocks', value: '400:400:400'},
    {key: 'baikal-fan', value: '75'}
  ],
  status: {minerUp: true, minerSession: 'sess-1'},
  bsRestartUi: {clock: false, statusProfile: false}
};
const clk2Scope = Object.create(clk2Parent);
Object.assign(clk2Scope, {
  settings: {userAutoFan: false},
  savedPools: v2Scope.savedPools,
  assignments: {'0': {primary: 'blc-b0', failover: null}, '1': {primary: 'dcr-b1', failover: null}, '2': {primary: null, failover: null}},
  bsMixedAlgorithmsAllowed: function() { return true; },
  bsNormalizeFanCurveValues: function() { return {min: 40, target: 36, midTemp: 43, midFan: 75, full: 50}; },
  bsHtmlEscape: function(s) { return String(s || ''); },
  $watch: function() {},
  $on: function(ev, cb) { if (ev === '$destroy') clk2Destroy = cb; },
  sync: function() { return {success: function() { return this; }, error: function() { return this; }}; }
});
const clk2Timeout = function(fn) {
  const token = {fn: fn, cancelled: false};
  clk2Timers.push(token);
  return token;
};
clk2Timeout.cancel = function(tok) { if (tok) tok.cancelled = true; };
vm.runInNewContext(source.slice(start, end), {
  $scope: clk2Scope,
  $timeout: clk2Timeout,
  angular: {isArray: Array.isArray, toJson: JSON.stringify, copy: function(x) { return JSON.parse(JSON.stringify(x)); }, extend: Object.assign, forEach: function(a, f) { a.forEach(f); }},
  $http: {
    post: function(url, body) {
      const req = {
        url: url, body: body,
        success: function(fn) { req._ok = fn; return req; },
        error: function(fn) { req._err = fn; return req; }
      };
      clk2PendingPost = req;
      return req;
    }
  },
  Alertify: {log: {error: function() {}, success: function() {}, create: function() {}, log: function() {}}},
  console: console
});
clk2Scope.bsSyncClockBoardPoolsFromAssignments();
clk2Scope.bsRefreshClockFromOptions();
clk2Scope.bsBoardClockIndex.board0 = 24;
clk2Scope.bsLinkedClockChanged(0, 'clock_index');
clk2Scope.bsSaveClockSettings();
clk2Scope.bsConfirmClockSettingsSave();
assert.strictEqual(clk2Scope.bsClockSaving, true);
assert.strictEqual(clk2Parent.bsRestartUi.clock, true, 'original CtrlMiner sets bsRestartUi.clock while saving');
clk2Destroy();
assert.strictEqual(clk2Parent.bsRestartUi.clock, false, 'destroying original CtrlMiner releases bsRestartUi.clock');
// Simulate replacement CtrlMiner B taking ownership of bsRestartUi.clock before A's delayed responses arrive.
clk2Parent.bsRestartUi.clock = true;
clk2PendingPost._ok({
  ok: true, restarted: true, all_boards_idle: false,
  options: [
    {key: 'baikal-options', value: '400:40:55'},
    {key: 'baikal-clock-mode', value: 'individual'},
    {key: 'blakestream-clock-scope', value: 'individual'},
    {key: 'baikal-board-clocks', value: '400:400:400'},
    {key: 'baikal-experimental-clock-index', value: true},
    {key: 'baikal-board-clock-index', value: '24:30:30'}
  ]
});
assert.strictEqual(clk2Scope.bsClockSaving, false, 'late response clears bsClockSaving after destroy');
assert.strictEqual(clk2Scope.bsClockRestarting.active, false, 'late response after destroy does not start Restarting indicator');
assert.strictEqual(clk2Parent.bsRestartUi.clock, true, 'late success after destroy must NOT clear replacement CtrlMiner bsRestartUi.clock');
assert.strictEqual(clk2Timers.length, 0, 'late response after destroy schedules no timer');
assert(clk2Parent.options.some(function(o) { return o.key === 'baikal-board-clock-index' && o.value === '24:30:30'; }),
  'late response after destroy still updates inherited CtrlMain options in place');
// Delayed error callback from destroyed CtrlMiner A must also leave replacement B's bsRestartUi.clock intact.
clk2PendingPost._err({error: 'stale-timeout'});
assert.strictEqual(clk2Parent.bsRestartUi.clock, true, 'late error after destroy must NOT clear replacement CtrlMiner bsRestartUi.clock');
// Same check for temp-only sync('options') path: destroyed CtrlMiner A's delayed success/error leaves B's flag intact.
let clk3Destroy = null;
let clk3PendingSync = null;
const clk3Parent = {
  options: [
    {key: 'baikal-options', value: '400:40:55'},
    {key: 'baikal-clock-mode', value: 'individual'},
    {key: 'blakestream-clock-scope', value: 'individual'},
    {key: 'baikal-board-clocks', value: '400:400:400'},
    {key: 'baikal-fan', value: '75'}
  ],
  status: {minerUp: true, minerSession: 'sess-1'},
  bsRestartUi: {clock: false, statusProfile: false}
};
const clk3Scope = Object.create(clk3Parent);
Object.assign(clk3Scope, {
  settings: {userAutoFan: false},
  savedPools: v2Scope.savedPools,
  assignments: {'0': {primary: 'blc-b0', failover: null}, '1': {primary: null, failover: null}, '2': {primary: null, failover: null}},
  bsMixedAlgorithmsAllowed: function() { return true; },
  bsNormalizeFanCurveValues: function() { return {min: 40, target: 36, midTemp: 43, midFan: 75, full: 50}; },
  bsHtmlEscape: function(s) { return String(s || ''); },
  $watch: function() {},
  $on: function(ev, cb) { if (ev === '$destroy') clk3Destroy = cb; },
  sync: function() {
    const req = {
      success: function(fn) { req._ok = fn; return req; },
      error: function(fn) { req._err = fn; return req; }
    };
    clk3PendingSync = req;
    return req;
  }
});
vm.runInNewContext(source.slice(start, end), {
  $scope: clk3Scope,
  $timeout: clk2Timeout,
  angular: {isArray: Array.isArray, toJson: JSON.stringify, copy: function(x) { return JSON.parse(JSON.stringify(x)); }, extend: Object.assign, forEach: function(a, f) { a.forEach(f); }},
  $http: {post: function() { return {success: function() { return this; }, error: function() { return this; }}; }},
  Alertify: {log: {error: function() {}, success: function() {}, create: function() {}, log: function() {}}},
  console: console
});
clk3Scope.bsSyncClockBoardPoolsFromAssignments();
clk3Scope.bsRefreshClockFromOptions();
clk3Scope.bsClock.recover = 42;
clk3Scope.bsSaveClockSettings();
clk3Scope.bsConfirmClockSettingsSave();
assert.strictEqual(clk3Parent.bsRestartUi.clock, true);
clk3Destroy();
assert.strictEqual(clk3Parent.bsRestartUi.clock, false);
clk3Parent.bsRestartUi.clock = true;
clk3PendingSync._ok({restarted: true, all_boards_idle: false, info: [{type: 'success', text: 'Miner options saved'}]});
assert.strictEqual(clk3Parent.bsRestartUi.clock, true, 'late sync success after destroy preserves replacement CtrlMiner bsRestartUi.clock');
clk3PendingSync._err();
assert.strictEqual(clk3Parent.bsRestartUi.clock, true, 'late sync error after destroy preserves replacement CtrlMiner bsRestartUi.clock');

// Regression: Status profile restart also resets stale sawDown when original session returns.
const stWatchStart = source.indexOf('  $scope.bsStatusClockProfiles = [];');
const stWatchEnd = source.indexOf('  $scope.$on(\'$destroy\', function(){', stWatchStart);
assert(stWatchStart > 0 && stWatchEnd > stWatchStart);
const stWatches = {};
const stScope = {
  settings: {userAdjustableClocks: true, userAutoFan: false},
  status: {minerUp: true, minerDown: false, minerSession: 'sess-a', firmware: {clocks_supported: true}},
  bsRestartUi: {clock: false, statusProfile: false},
  savedPools: v2Scope.savedPools,
  assignments: {'0': {primary: 'blc-b0', failover: null}, '1': {primary: null, failover: null}, '2': {primary: null, failover: null}},
  bsMixedAlgorithmsAllowed: function() { return true; },
  bsPoolById: function() { return {id: 'blc-b0', name: 'BLC Main', algo: 'blake256r8'}; },
  bsHtmlEscape: function(s) { return String(s || ''); },
  bsCoerceAssignments: function(a) { return a; },
  bsRebuildBoardCategories: function() {},
  bsLoadStatusPools: function() {},
  bsLoadTempState: function() {},
  $watch: function(expr, cb) { stWatches[expr] = cb; }
};
let stPendingOk = null;
const stTimeout = function(fn) { return {fn: fn, cancelled: false}; };
stTimeout.cancel = function(t) { if (t) t.cancelled = true; };
vm.runInNewContext(source.slice(stWatchStart, stWatchEnd), {
  $scope: stScope,
  $timeout: stTimeout,
  angular: {isArray: Array.isArray, extend: Object.assign, copy: function(x) { return JSON.parse(JSON.stringify(x)); }},
  bsPoolAlgorithmLabel: function(a) { return a; },
  $http: {
    get: function() { return {success: function() { return {error: function() {}}; }}; },
    post: function() { return {success: function(fn) { stPendingOk = fn; return {error: function() {}}; }}; }
  },
  Alertify: {log: {error: function() {}, success: function() {}, create: function() {}}}
});
stScope.bsStatusClockProfiles = [savedV2];
stScope.bsStatusProfileId = savedV2.id;
stScope.bsApplyStatusProfile();
stScope.bsConfirmStatusProfile();
assert.strictEqual(stScope.bsRestartUi.statusProfile, true);
stPendingOk({ok: true, restarted: true, all_boards_idle: false, settings: {}});
assert.strictEqual(stScope.bsStatusProfileRestarting.active, true);
assert.strictEqual(stScope.bsRestartUi.statusProfile, true);
stScope.status = {minerUp: false, minerDown: true, minerSession: ''};
stWatches['status.minerDown']();
assert.strictEqual(stScope.bsStatusProfileRestarting.sawDown, true);
stScope.status = {minerUp: true, minerDown: false, minerSession: 'sess-a'};
stWatches['status.minerSession']();
assert.strictEqual(stScope.bsStatusProfileRestarting.active, true, 'Status profile keeps Restarting when original session returns');
assert.strictEqual(stScope.bsStatusProfileRestarting.sawDown, false, 'Status profile clears stale sawDown when original session returns');
stScope.status = {minerUp: true, minerDown: false, minerSession: ''};
stWatches['status.minerSession']();
assert.strictEqual(stScope.bsStatusProfileRestarting.active, true, 'Status profile does not clear Restarting early on missing session after original session returned');
stScope.status = {minerUp: true, minerDown: false, minerSession: 'sess-b'};
stWatches['status.minerSession']();
assert.strictEqual(stScope.bsStatusProfileRestarting.active, false, 'Status profile clears Restarting on new session');
assert.strictEqual(stScope.bsRestartUi.statusProfile, false, 'Status profile clears bsRestartUi.statusProfile on new session');

console.log('PASS Index controls, V2 multi-algo profiles, clock rules, SD estimates, status switcher, shared baseline estimates, compatibility, provenance, no writes and unchanged saved state');
