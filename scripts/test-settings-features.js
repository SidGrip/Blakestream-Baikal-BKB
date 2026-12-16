'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'overlay/var/www/ng/controllers.js'), 'utf8');
const start = source.indexOf(".controller('CtrlMain'");
const body = source.slice(source.indexOf('{', start) + 1, source.indexOf('  // Footer system stats', start));
const keys = ['userAdjustableClocks', 'userAutoFan', 'userDev'];
const copy = value => JSON.parse(JSON.stringify(value));
const scope = {}, requests = [], messages = [];
const angular = {
  copy, toJson: JSON.stringify, equals: (a, b) => JSON.stringify(a) === JSON.stringify(b),
  forEach: (value, fn) => Object.keys(value).forEach(key => fn(value[key], key))
};
function request(method, url, data, options) {
  const success = [], error = [];
  const req = {method, url, data, options, success(fn) { success.push(fn); return req; }, error(fn) { error.push(fn); return req; },
    resolve(data) { success.forEach(fn => fn(data)); }, reject(data) { error.forEach(fn => fn(data)); }};
  requests.push(req);
  return req;
}
function timeout() {}
timeout.cancel = () => {};
const window = {document:{body:{getAttribute:() => 'test'}}, sessionStorage:{getItem:() => null}};
vm.runInNewContext(body, {$scope:scope, $rootScope:{}, $http:{
    get:(url, options) => request('GET', url, undefined, options),
    post:(url, data, options) => request('POST', url, data, options)
  }, $window:window,
  $timeout:timeout, angular, Alertify:{log:{create:(type, text) => messages.push({type, text})}}});
scope.tick = () => {};
const off = {userAdjustableClocks:false, userAutoFan:false, userDev:false, userDevLogTarget:'SD'};
const on = Object.assign({}, off, {userAdjustableClocks:true, userAutoFan:true, userDev:true});
function load(data) { scope.sync('settings').resolve({data:copy(data)}); }
function assertFeatures(expected, message) {
  keys.forEach(key => assert.strictEqual(scope.settings[key], expected, message + ': ' + key));
}
load(off);
keys.forEach(key => { scope.settingsFeatures[key] = true; });
assertFeatures(false, 'checking draft does not activate');
assert(scope.bsUserSettingsDirty());
assert.strictEqual(scope.settings.userDevLogTarget, 'SD', 'draft does not change logging');
scope.adjustableClocksToggleChanged();
assert.strictEqual(scope.bsFeatureConfirm.clocksOpen, true, 'clocks toggle flips inline warning when saved off');
assert.strictEqual(scope.bsConfirmShow, false, 'inline flip replaces modal overlay');
assert.strictEqual(scope.bsFeatureConfirmPending(), true, 'save stays disabled while inline warning is open');
const reqBeforeClocksGate = requests.length;
scope.saveUserSettings();
assert.strictEqual(requests.length, reqBeforeClocksGate, 'saveUserSettings refuses to run before inline confirm');
scope.cancelAdjustableClocksToggle();
assert.strictEqual(scope.bsFeatureConfirm.clocksOpen, false);
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, false);
scope.autoFanToggleChanged();
assert.strictEqual(scope.bsFeatureConfirm.autoFanOpen, true, 'auto fan toggle flips inline warning when saved off');
assert.strictEqual(scope.bsFeatureConfirmPending(), true);
const reqBeforeFanGate = requests.length;
scope.saveUserSettings();
assert.strictEqual(requests.length, reqBeforeFanGate, 'saveUserSettings refuses to run while auto fan confirm is open');
scope.cancelAutoFanToggle();
assert.strictEqual(scope.bsFeatureConfirm.autoFanOpen, false);
assert.strictEqual(scope.settingsFeatures.userAutoFan, false);
assertFeatures(false, 'cancelling stays disabled');

// Confirming inline toggles unlocks Save Settings cleanly.
scope.settingsFeatures.userAutoFan = true;
scope.autoFanToggleChanged();
assert.strictEqual(scope.bsFeatureConfirm.autoFanOpen, true);
scope.bsFeatureConfirm.autoFanAck = true;
scope.confirmAutoFanToggle();
assert.strictEqual(scope.bsFeatureConfirm.autoFanOpen, false);
assert.strictEqual(scope.bsFeatureConfirmPending(), false);

// Plain saves must not activate until their response confirms persistence.
scope.saveUserSettings();
const pending = requests[requests.length - 1];
assert.strictEqual(pending.method, 'POST');
const submitted = JSON.parse(new URLSearchParams(pending.data).get('settings'));
assert.strictEqual(submitted.userDev, true);
assert.strictEqual(submitted.userAutoFan, true);
assertFeatures(false, 'pending save stays disabled');
assert(scope.settingsFirmwareBusy());
const count = requests.length;
scope.saveUserSettings();
assert.strictEqual(requests.length, count, 'no duplicate pending save');
pending.resolve({data:submitted, settingsSaved:false, info:[{type:'error', text:'write failed'}]});
assertFeatures(false, 'failed write never publishes response draft');
assert(scope.bsUserSettingsDirty(), 'failed save keeps draft dirty');
assert(!scope.settingsFirmwareBusy());
scope.saveUserSettings();
requests[requests.length - 1].reject();
assertFeatures(false, 'HTTP failure does not activate');
assert(!scope.settingsFirmwareBusy());
scope.saveUserSettings();
requests[requests.length - 1].resolve(false);
assertFeatures(false, 'expired login does not activate');
assert(scope.bsUserSettingsDirty());
scope.saveUserSettings();
requests[requests.length - 1].resolve({data:submitted, settingsSaved:true});
assert.strictEqual(scope.settings.userAutoFan, true);
assert.strictEqual(scope.settings.userDev, true);
assert(!scope.bsUserSettingsDirty());

// Firmware checks and their result are distinct from saving the toggle.
load(off);
scope.settingsFeatures.userAdjustableClocks = true;
scope.saveUserSettings();
assert(requests[requests.length - 1].url.includes('firmware_status'));
assertFeatures(false, 'firmware check does not activate');
requests[requests.length - 1].resolve({ok:true, custom_present:true, encoder_ready:true, custom_active:true});
const clockSave = requests[requests.length - 1];
assert.strictEqual(clockSave.method, 'POST');
assert.strictEqual(clockSave.url, 'f_settings.php');
assertFeatures(false, 'firmware readiness does not activate before save');
clockSave.resolve({data:off, settingsSaved:false});
assertFeatures(false, 'failed clock save stays disabled');
assert(scope.bsUserSettingsDirty());
scope.saveUserSettings();
requests[requests.length - 1].resolve({ok:true, custom_present:true, encoder_ready:true, custom_active:true});
requests[requests.length - 1].resolve({data:Object.assign({}, off, {userAdjustableClocks:true}), settingsSaved:true});
assert.strictEqual(scope.settings.userAdjustableClocks, true);
assert(!scope.bsUserSettingsDirty());

load(on);
const stockFirmware = {ok:true, active_variant:'stock', clocks_supported:false, ready:true};
const v2Firmware = {ok:true, active_variant:'v2', clocks_supported:true, ready:true};
scope.devFirmware.status = stockFirmware;
// Toggling OFF then back ON before Save Settings when already saved ON must NOT re-trigger warnings.
scope.settingsFeatures.userAutoFan = false;
scope.autoFanToggleChanged();
scope.settingsFeatures.userAutoFan = true;
scope.autoFanToggleChanged();
assert.strictEqual(scope.bsFeatureConfirm.autoFanOpen, false, 'already-saved-ON Auto Fan does not re-open warning');
scope.settingsFeatures.userAdjustableClocks = false;
scope.adjustableClocksToggleChanged();
scope.settingsFeatures.userAdjustableClocks = true;
scope.adjustableClocksToggleChanged();
assert.strictEqual(scope.bsFeatureConfirm.clocksOpen, false, 'already-saved-ON Adjustable Clocks does not re-open warning');
keys.forEach(key => { scope.settingsFeatures[key] = false; });
assertFeatures(true, 'unchecking draft does not deactivate');
scope.saveUserSettings();
assertFeatures(true, 'pending disable retains applied state');
assert.strictEqual(requests.at(-1).url, 'f_dev.php?action=firmware_status');
requests.at(-1).resolve(stockFirmware);
assert.strictEqual(requests.at(-1).url, 'f_settings.php', 'verified stock needs only a settings save');
requests[requests.length - 1].resolve({data:off, settingsSaved:true});
assertFeatures(false, 'successful save disables');
keys.forEach(key => { scope.settingsFeatures[key] = true; });
load(off);
assert(!scope.bsUserSettingsDirty(), 'reload discards draft');
assertFeatures(false, 'reload uses saved state');

scope.settingsFeatures.userDev = true;
scope.sync('settings', scope.settings);
const otherSave = JSON.parse(new URLSearchParams(requests[requests.length - 1].data).get('settings'));
assert.strictEqual(otherSave.userDev, false, 'unrelated settings save excludes feature draft');
scope.settings.userAdjustableClocks = true;
scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, true, 'persisted firmware action updates its draft');
assert.strictEqual(scope.settingsFeatures.userDev, true, 'field update preserves other drafts');

// A stock restore is a distinct state change that requires consent and Save.
load(on);
scope.devFirmware.status = null;
scope.status.firmware = {variant:'v2', clocks_supported:true};
assert.strictEqual(scope.bsSettingsCurrentFirmwareLabel(), 'V2', 'installed V2 is shown with clocks already enabled');
assert(scope.bsSettingsFirmwareCustomActive());
const beforeRestore = requests.length;
scope.settingsFeatures.userAdjustableClocks = false;
scope.adjustableClocksToggleChanged();
assert(scope.bsFeatureConfirm.clocksOpen, 'turning clocks off on V2 opens the restore warning');
scope.saveUserSettings();
assert.strictEqual(requests.length, beforeRestore, 'open confirmation blocks every save and flash request');
scope.bsFeatureConfirmKeydown({key:'Escape'});
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, true, 'cancel keeps Adjustable Clocks enabled');
assert.strictEqual(requests.length, beforeRestore, 'cancel starts no firmware operation');

function confirmRestore() {
  scope.settingsFeatures.userAdjustableClocks = false;
  scope.adjustableClocksToggleChanged();
  assert(scope.bsFeatureConfirm.clocksOpen);
  scope.bsFeatureConfirm.clocksAck = true;
  scope.confirmAdjustableClocksToggle();
  assert(!scope.bsFeatureConfirmPending());
  assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, false, 'confirmed restore keeps the off draft');
}

confirmRestore();
assert.strictEqual(requests.length, beforeRestore, 'confirmation only stages the restore');
assert.strictEqual(scope.bsFeatureConfirm.clocksAckMixed, false, 'initial confirmation did not know mixed assignments were active');
scope.saveUserSettings();
const statusBeforeMixed = requests.length;
requests.at(-1).resolve(Object.assign({}, v2Firmware, {mixed_assignments_active:true}));
assert.strictEqual(requests.length, statusBeforeMixed, 'newly discovered mixed assignments must NOT flash before user sees and re-acknowledges warning');
assert.strictEqual(scope.bsFeatureConfirm.clocksOpen, true, 'mixed-assignment discovery re-opens confirmation flip with warning');
assert.strictEqual(scope.bsFeatureConfirm.clocksAck, false, 'mixed-assignment discovery clears prior confirmation');
assert.strictEqual(scope.bsSettingsMixedAssignmentsActive(), true);
scope.bsFeatureConfirm.clocksAck = true;
scope.confirmAdjustableClocksToggle();
assert.strictEqual(scope.bsFeatureConfirm.clocksAckMixed, true, 're-confirmation records explicit mixed-pool warning acknowledgement');
scope.saveUserSettings();
requests.at(-1).resolve(Object.assign({}, v2Firmware, {mixed_assignments_active:true}));
assert.strictEqual(requests.at(-1).url, 'f_dev.php?action=firmware_revert', 'after re-acknowledging mixed warning, revert proceeds');
assert.strictEqual(requests.at(-1).data.confirm, 'REVERT');
assert.strictEqual(requests.at(-1).data.allow_mixed_clear, true, 'acknowledged mixed clear is sent to server gate');
requests.at(-1).reject({error:'temporary busy'});
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, true, 'failed restore reverts draft');

// Regression (server-side gate): if a concurrent tab saves mixed assignments between
// status check and firmware_revert, server 409 mixed_assignments_ack_required re-opens consent flip.
scope.devFirmware.status = null;
scope.status.firmware = {variant:'v2', clocks_supported:true, mixed_assignments_active:false};
confirmRestore();
assert.strictEqual(scope.bsFeatureConfirm.clocksAckMixed, false);
scope.saveUserSettings();
requests.at(-1).resolve(v2Firmware);
assert.strictEqual(requests.at(-1).url, 'f_dev.php?action=firmware_revert');
assert.strictEqual(requests.at(-1).data.allow_mixed_clear, false);
requests.at(-1).reject({ok:false, code:'mixed_assignments_ack_required', mixed_assignments_active:true, error:'Mixed active'});
assert.strictEqual(scope.bsFeatureConfirm.clocksOpen, true, '409 mixed_assignments_ack_required re-opens confirmation flip');
assert.strictEqual(scope.bsFeatureConfirm.clocksAck, false);
assert.strictEqual(scope.bsSettingsMixedAssignmentsActive(), true);
scope.cancelAdjustableClocksToggle();

// When status.firmware already reports mixed_assignments_active, the first confirmation displays the warning and proceeds on Save.
scope.devFirmware.status = null;
scope.status.firmware = {variant:'v2', clocks_supported:true, mixed_assignments_active:true};
assert.strictEqual(scope.bsSettingsMixedAssignmentsActive(), true);
confirmRestore();
assert.strictEqual(scope.bsFeatureConfirm.clocksAckMixed, true);
scope.saveUserSettings();
requests.at(-1).resolve(Object.assign({}, v2Firmware, {mixed_assignments_active:true}));
assert.strictEqual(requests.at(-1).url, 'f_dev.php?action=firmware_revert');
requests.at(-1).reject({error:'temporary busy'});
scope.status.firmware = {variant:'v2', clocks_supported:true, mixed_assignments_active:false};

// If the installed firmware changed after rendering, require the same consent.
scope.devFirmware.status = stockFirmware;
scope.settingsFeatures.userAdjustableClocks = false;
scope.adjustableClocksToggleChanged();
assert(!scope.bsFeatureConfirmPending());
scope.saveUserSettings();
requests.at(-1).resolve(v2Firmware);
assert(scope.bsFeatureConfirmPending(), 'fresh custom status prompts before any flash');
assert.strictEqual(requests.at(-1).method, 'GET');
scope.cancelAdjustableClocksToggle();

confirmRestore();
scope.saveUserSettings();
requests.at(-1).resolve(v2Firmware);
assert.strictEqual(requests.at(-1).url, 'f_dev.php?action=firmware_revert');
assert.strictEqual(requests.at(-1).data.confirm, 'REVERT');
requests.at(-1).reject({error:'Board assignment changed'});
assert(scope.bsConfirmMsg.includes('Board assignment changed'));
assert.strictEqual(scope.settings.userAdjustableClocks, true, 'a refused job keeps the saved setting');
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, true);

confirmRestore();
scope.settingsFeatures.userAutoFan = false;
scope.saveUserSettings();
requests.at(-1).resolve(v2Firmware);
const flashing = requests.at(-1);
assert.strictEqual(flashing.url, 'f_dev.php?action=firmware_revert');
assert.strictEqual(scope.settings.userAdjustableClocks, true, 'flash starts before the off setting is saved');
flashing.resolve({ok:true, started:true});
const progress = requests.at(-1);
assert.strictEqual(progress.url, 'f_dev.php?action=firmware_progress');
progress.resolve({ok:true, result:{ok:true, op:'revert'}});
const restoreSave = requests.at(-1);
assert.strictEqual(restoreSave.url, 'f_settings.php');
const restoredSettings = JSON.parse(new URLSearchParams(restoreSave.data).get('settings'));
assert.strictEqual(restoredSettings.userAdjustableClocks, false, 'save follows verified stock restoration');
assert.strictEqual(restoredSettings.userAutoFan, false, 'restoring firmware preserves other settings drafts');
requests.at(-2).resolve(stockFirmware);
restoreSave.resolve({data:restoredSettings, settingsSaved:true});
assert.strictEqual(scope.bsSettingsCurrentFirmwareLabel(), 'Stock');
assert(!scope.bsSettingsFirmwareCustomActive());
assert(!scope.bsUserSettingsDirty());

// Regression: custom flash succeeding with clocks_enable_failed=true must keep
// Adjustable Clocks OFF, surface the failure, NOT auto-POST f_settings.php enabling clocks,
// and suppress page auto-reload.
scope.bsFirmwareRequestReloadAfterResult();
assert.strictEqual(
  scope.bsFirmwareShouldReloadAfterResult({ok:true, op:'flash-custom-v2', clocks_enable_failed:true}),
  false,
  'clocks_enable_failed suppresses post-flash auto-reload'
);
scope.bsFirmwareClearReloadAfterResult();
scope.settings.userAdjustableClocks = false;
scope.settingsFeatures.userAdjustableClocks = true;
scope.devFirmware.status = stockFirmware;
scope.bsFeatureConfirm.clocksOpen = false;
scope.bsFeatureConfirm.clocksAck = true;
const reqCountBeforeClockFail = requests.length;
scope.saveUserSettings();
requests.at(-1).resolve(Object.assign({}, stockFirmware, {
  custom_present:true,
  encoder_ready:true,
  last_identity:{identity:'STOCK'}
}));
const customFlashReq = requests.at(-1);
assert.strictEqual(customFlashReq.url, 'f_dev.php?action=firmware_flash_custom', 'starts custom firmware flash from Stock');
customFlashReq.resolve({ok:true, started:true, op:'flash-custom-v2', job_id:'job-cf-1'});
const customProgReq = requests.at(-1);
assert.strictEqual(customProgReq.url, 'f_dev.php?action=firmware_progress');
customProgReq.resolve({
  ok:true,
  result:{ok:true, op:'flash-custom-v2', job_id:'job-cf-1', elapsed:140, clocks_enable_failed:true}
});
const postFailRequests = requests.slice(reqCountBeforeClockFail).filter(r => r.url === 'f_settings.php');
assert.strictEqual(postFailRequests.length, 0, 'clocks_enable_failed must NOT auto-POST f_settings.php enabling clocks');
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, false, 'draft stays OFF when clocks_enable_failed');
assert.strictEqual(scope.settings.userAdjustableClocks, false, 'saved state stays OFF when clocks_enable_failed');
assert(scope.settingsFirmware.error.indexOf('remains OFF') !== -1, 'surfaces clocks_enable_failed warning');
requests.at(-1).resolve(v2Firmware);

// Regression: saving an unrelated Settings preference while stale tab has
// userAdjustableClocks=true (e.g. after Verify detected Stock in another tab) MUST save
// via f_settings.php and MUST NEVER initiate firmware_flash_custom.
load(on);
scope.devFirmware.status = stockFirmware;
scope.settingsFeatures.userDev = false;
const reqBeforeStaleSave = requests.length;
scope.saveUserSettings();
const staleSaveReq = requests.at(-1);
assert.strictEqual(staleSaveReq.url, 'f_settings.php', 'unrelated save with clocks already ON posts f_settings.php directly, never flashes');
assert.strictEqual(
  requests.slice(reqBeforeStaleSave).filter(r => r.url.indexOf('firmware_flash_custom') !== -1).length,
  0,
  'unrelated Settings save must never call firmware_flash_custom'
);
staleSaveReq.resolve({data:Object.assign({}, off, {userAutoFan:true, userDev:false}), settingsSaved:true});
assert.strictEqual(scope.settings.userAdjustableClocks, false, 'server response reconciles stale clock flag OFF');

// Regression: toggling OFF -> ON without clocksAck must NOT flash Stock firmware.
load(off);
scope.devFirmware.status = stockFirmware;
scope.settingsFeatures.userAdjustableClocks = true;
scope.bsFeatureConfirm.clocksOpen = false;
scope.bsFeatureConfirm.clocksAck = false;
const reqBeforeUnackedOn = requests.length;
scope.saveUserSettings();
requests.at(-1).resolve(Object.assign({}, stockFirmware, {
  custom_present:true,
  encoder_ready:true,
  last_identity:{identity:'STOCK'}
}));
assert.strictEqual(
  requests.slice(reqBeforeUnackedOn).filter(r => r.url.indexOf('firmware_flash_custom') !== -1).length,
  0,
  'OFF -> ON without clocksAck must not flash Stock firmware'
);
assert.strictEqual(scope.bsFeatureConfirm.clocksOpen, true, 'unacknowledged OFF -> ON re-opens confirmation flip');
scope.cancelAdjustableClocksToggle();

// Regression: firmware_progress reporting apply_pending=true keeps polling
// instead of prematurely closing the overlay and invoking completion callbacks.
load(on);
scope.devFirmware.status = v2Firmware;
confirmRestore();
scope.saveUserSettings();
requests.at(-1).resolve(v2Firmware);
requests.at(-1).resolve({ok:true, started:true, op:'revert', job_id:'job-ap-1'});
const apPoll1 = requests.at(-1);
assert.strictEqual(apPoll1.url, 'f_dev.php?action=firmware_progress');
const reqBeforeApplyPending = requests.length;
apPoll1.resolve({ok:true, running:false, apply_pending:true, op:'revert', result:{ok:true, op:'revert', job_id:'job-ap-1', apply_pending:true}});
assert.strictEqual(scope.settingsFirmware.overlay, true, 'overlay stays open while apply_pending=true');
assert.strictEqual(scope.settingsFirmware.phaseTitle, 'Finalizing Settings', 'overlay shows Finalizing Settings during apply_pending');
assert.strictEqual(
  requests.slice(reqBeforeApplyPending).filter(r => r.url === 'f_settings.php').length,
  0,
  'apply_pending=true does not prematurely invoke completion save'
);
scope.bsFirmwarePollJob();
requests.at(-1).resolve({ok:true, running:false, apply_pending:false, op:'revert', result:{ok:true, op:'revert', job_id:'job-ap-1'}});
assert.strictEqual(requests.at(-1).url, 'f_settings.php', 'completion proceeds once apply_pending clears');
requests.at(-2).resolve(stockFirmware);
requests.at(-1).resolve({data:off, settingsSaved:true});

// Regression: reconnected firmware job (no foreground callbacks) completing
// with ok=true and clocks_enable_failed=true keeps clocks OFF and emits a warning.
load(on);
const msgBeforeReconnect = messages.length;
scope.devFirmwareResumeJob();
requests.at(-1).resolve({ok:true, running:true, op:'flash-custom-v2', phase:'write', progress:'flashing...'});
requests.at(-1).resolve({
  ok:true,
  running:false,
  op:'flash-custom-v2',
  result:{ok:true, op:'flash-custom-v2', clocks_enable_failed:true, message:'clocks could not be enabled'}
});
assert.strictEqual(scope.settings.userAdjustableClocks, false, 'reconnected clocks_enable_failed keeps saved clocks OFF');
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, false, 'reconnected clocks_enable_failed keeps draft clocks OFF');
assert(messages.slice(msgBeforeReconnect).some(m => m.type === 'warning' && m.text.indexOf('clocks could not be enabled') !== -1),
  'reconnected clocks_enable_failed logs warning centrally');
requests.at(-1).resolve(v2Firmware);

// Regression: bsFirmwareResumeJob resumes polling when running=false and apply_pending=true.
load(off);
scope.devFirmwareResumeJob();
const resumePendReq = requests.at(-1);
assert.strictEqual(resumePendReq.url, 'f_dev.php?action=firmware_progress');
resumePendReq.resolve({
  ok: true,
  running: false,
  apply_pending: true,
  op: 'flash-custom-v2',
  job_id: 'job-resume-ap-1',
  result: {ok: true, op: 'flash-custom-v2', job_id: 'job-resume-ap-1', apply_pending: true}
});
assert.strictEqual(scope.settingsFirmware.overlay, true, 'resume during apply_pending opens overlay');
assert.strictEqual(scope.settingsFirmware.phaseTitle, 'Finalizing Settings', 'resume during apply_pending shows Finalizing Settings');
const resumePoll1 = requests.at(-1);
assert.strictEqual(resumePoll1.url, 'f_dev.php?action=firmware_progress', 'resume during apply_pending starts poll loop');
// Regression: passive completion with clocks_enabled=true reconciles saved/draft clocks ON
// while preserving unrelated dirty settings drafts (e.g. userTimezone).
scope.settings.userTimezone = 'America/Chicago';
resumePoll1.resolve({
  ok: true,
  running: false,
  apply_pending: false,
  op: 'flash-custom-v2',
  job_id: 'job-resume-ap-1',
  result: {ok: true, op: 'flash-custom-v2', job_id: 'job-resume-ap-1', clocks_enabled: true}
});
assert.strictEqual(scope.settings.userAdjustableClocks, true, 'passive clocks_enabled updates saved clocks ON');
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, true, 'passive clocks_enabled updates draft clocks ON');
assert.strictEqual(scope.settingsMaster.userAdjustableClocks, true, 'passive clocks_enabled updates baseline ON');
assert.strictEqual(scope.settings.userTimezone, 'America/Chicago', 'passive completion preserves unrelated unsaved settings');
assert.strictEqual(scope.bsUserSettingsDirty(), true, 'unrelated dirty timezone remains dirty');
requests.at(-1).resolve(v2Firmware);

// Regression: passive completion with clocks_disabled=true and failed verify cap_cleared=true set clocks OFF.
load(on);
scope.devFirmwareResumeJob();
requests.at(-1).resolve({ok: true, running: true, op: 'revert', phase: 'write', progress: 'reverting...'});
requests.at(-1).resolve({ok: true, running: false, op: 'revert', result: {ok: true, op: 'revert', clocks_disabled: true}});
assert.strictEqual(scope.settings.userAdjustableClocks, false, 'passive clocks_disabled reconciles clocks OFF');
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, false, 'passive clocks_disabled reconciles draft OFF');
requests.at(-1).resolve(stockFirmware);

load(on);
scope.devFirmwareResumeJob();
requests.at(-1).resolve({ok: true, running: true, op: 'verify', phase: 'read', progress: 'verifying...'});
requests.at(-1).resolve({ok: true, running: false, op: 'verify', result: {ok: false, op: 'verify', cap_cleared: true, message: 'unknown chip'}});
assert.strictEqual(scope.settings.userAdjustableClocks, false, 'passive failed verify cap_cleared reconciles clocks OFF');
assert.strictEqual(scope.settingsFeatures.userAdjustableClocks, false, 'passive failed verify cap_cleared reconciles draft OFF');
requests.at(-1).resolve(stockFirmware);

// Regression: REAL bsSaveUserSettingsBaselineField updates settingsMaster for ALL 9 storage keys.
load(off);
const storageTargetUpdates = {
  userDevLogTarget: 'RAM',
  userNetworkLogTarget: 'SD',
  userSystemLogTarget: 'SD',
  userCoolingLogTarget: 'SD',
  userWebErrorLogTarget: 'SD',
  userChartsSaveTo: 'SD',
  userPersistPoolHistory: true,
  userPersistFailoverHistory: true,
  userPersistClockHistory: true
};
Object.keys(storageTargetUpdates).forEach(field => {
  scope.settings[field] = storageTargetUpdates[field];
  assert.strictEqual(scope.bsUserSettingsDirty(), true, field + ' is tracked in settings snapshot before baseline update');
  scope.bsSaveUserSettingsBaselineField(field);
  assert.strictEqual(scope.settingsMaster[field], storageTargetUpdates[field],
    'real bsSaveUserSettingsBaselineField mutates settingsMaster.' + field);
  assert.strictEqual(scope.bsUserSettingsDirty(), false, field + ' baseline update clears dirty flag');
});

const html = fs.readFileSync(path.join(root, 'overlay/var/www/partials/settings.html'), 'utf8');
const devEndpoint = fs.readFileSync(path.join(root, 'overlay/var/www/f_dev.php'), 'utf8');
const settingsFirmwareActions = devEndpoint.match(/\$settingsFirmwareActions = array\(([\s\S]*?)\);/);
assert(settingsFirmwareActions && settingsFirmwareActions[1].includes("'firmware_revert' => true"),
  'firmware restore is available from Settings with Dev Tools off');
keys.forEach(key => {
  assert(html.includes('ng-model="settingsFeatures.' + key + '"'));
  assert(!html.includes('ng-model="settings.' + key + '"'));
});
assert(html.includes('bs-feature-flip') && html.includes('confirmAdjustableClocksToggle()') && html.includes('confirmAutoFanToggle()'),
  'Adjustable Clocks and Auto Fan tiles use inline flip confirmation toggles');
assert(html.includes('ng-disabled="settingsFirmwareBusy() || bsFeatureConfirmPending()"'),
  'Save Settings stays disabled while a feature confirmation flip is open');
assert(html.includes('Restore Stock Firmware?') && html.includes('Save and Restore Stock'), 'stock restore is labelled before saving');
assert(html.includes('Pending flash to Stock') && html.includes('bs-feature-tile-pending'), 'confirmed stock restore shows visible pending state on the tile until saved or toggled back on');
assert(html.includes("bsSettingsCurrentFirmwareLabel() + ' Firmware'"), 'installed firmware is visible on the tile');
console.log('PASS feature drafts, save success/failure, firmware checks, stock restore, cancellation, reload and unrelated saves');
