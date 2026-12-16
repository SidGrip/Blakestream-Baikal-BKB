'use strict';
const assert = require('assert'), fs = require('fs'), path = require('path'), vm = require('vm');
const source = fs.readFileSync(path.join(__dirname, '../overlay/var/www/ng/controllers.js'), 'utf8');
const start = source.indexOf('  var bsIntOr =');
const end = source.indexOf('  $scope.bsHeaderHashrate =', start);
let now = 100000;
const scope = {settings:{userAutoFan:true, userAutoFanMin:40}, status:{fanControl:{fan:70, status:'queued', pending:true}}};
const ctx = {$scope:scope, Date:{now:()=>now}};
vm.runInNewContext(source.slice(start, end), ctx);
scope.bsReceiveFanStatus({wait_seconds:60, pending:true, request_revision:'old'});
assert(!scope.bsAutoFanPending(), 'refresh and automatic adjustments do not start a countdown');
vm.runInNewContext("bsFanSavedRequest = {revision:'saved', deadline:Date.now()+60000};", ctx);
scope.bsReceiveFanStatus({wait_seconds:60, pending:true, request_revision:'saved'});
assert(scope.bsAutoFanPending());
assert.equal(scope.bsAutoFanLabel(), 'Updating Fan');
assert.equal(scope.bsAutoFanCountdown(), 60);
assert(!scope.bsAutoFanShowMin());
now += 12000;
assert.equal(scope.bsAutoFanCountdown(), 48);
scope.bsReceiveFanStatus({wait_seconds:48, pending:true, request_revision:'saved'});
assert.equal(scope.bsAutoFanCountdown(), 48, 'status polling does not restart the timer');
now += 60000;
assert.equal(scope.bsAutoFanCountdown(), 0);
assert.equal(scope.bsAutoFanLabel(), 'Updating Fan', 'no false completion at zero');
scope.status.fanControl = {fan:80, status:'ok', pending:false, request_revision:'saved'};
scope.bsReceiveFanStatus(scope.status.fanControl);
assert(!scope.bsAutoFanPending());
assert.equal(scope.bsAutoFanLabel(), 'Auto Fan');
assert.equal(scope.bsAutoFanActual(), 80);
assert(scope.bsAutoFanShowMin());
scope.status.fanControl = {fan:70, min_fan:20, status:'starting', pending:false};
assert.equal(scope.bsAutoFanLabel(), 'Updating Fan', 'startup recovery is not labeled as a fan fault');
assert.equal(scope.bsAutoFanActual(), 70, 'startup recovery preserves the reported fan speed');
assert(!scope.bsAutoFanPending(), 'automatic recovery does not start a save countdown');
assert.equal(scope.bsAutoFanState(), 'ramping');
scope.status.fanControl.status = 'error';
assert.equal(scope.bsAutoFanLabel(), 'Fan Error', 'real or persistent errors remain visible');
scope.status.fanControl.status = 'emergency';
assert.equal(scope.bsAutoFanLabel(), 'Emergency Fan', 'emergency indication is preserved');
scope.status.fanControl.status = 'ok';
assert.equal(scope.bsAutoFanLabel(), 'Auto Fan');
assert.equal(scope.bsAutoFanActual(), 70);
assert(scope.bsAutoFanShowMin());
vm.runInNewContext("bsFanSavedRequest = {revision:'new', deadline:Date.now()+60000};", ctx);
assert(scope.bsAutoFanPending(), 'save is pending before next status poll');
scope.bsReceiveFanStatus({request_revision:'old', wait_seconds:0});
assert(scope.bsAutoFanPending(), 'stale in-flight status cannot cancel the save');
scope.bsReceiveFanStatus({request_revision:'new', wait_seconds:0});
assert(scope.bsAutoFanPending(), 'missing acknowledgement cannot cancel the save');
scope.bsReceiveFanStatus({request_revision:'new', wait_seconds:0, pending:false});
assert(!scope.bsAutoFanPending());
scope.settings.userAutoFan = false;
scope.status.fanControl = {
  enabled:false, mode:'manual', status:'disabled', safety_override:false,
  fan:60, manual_fan:60, cutoff_temp:55, safety_start_temp:50, max_temp:42
};
assert(!scope.bsManualFanSafetyActive(), 'normal manual mode stays hidden');
assert(!scope.bsAutoFanStatusVisible());
scope.status.fanControl = {
  enabled:false, mode:'manual', status:'safety', safety_override:true,
  fan:85, manual_fan:60, cutoff_temp:55, safety_start_temp:50, max_temp:52.5,
  reason:'manual safety ramp 52.5 C (50.0-55.0 C)'
};
assert(scope.bsManualFanSafetyActive(), 'manual safety ramp activates pill');
assert(scope.bsAutoFanStatusVisible());
assert.equal(scope.bsAutoFanState(), 'ramping');
assert.equal(scope.bsAutoFanLabel(), 'Fan Safety');
assert(!scope.bsAutoFanShowMin());
assert(scope.bsAutoFanTooltip().indexOf('Manual Fan Safety Override: 85%') !== -1);
assert(scope.bsAutoFanTooltip().indexOf('manual 60%') !== -1);
assert(scope.bsAutoFanTooltip().indexOf('50 C to 55 C') !== -1);
scope.status.fanControl.status = 'emergency';
scope.status.fanControl.fan = 100;
assert.equal(scope.bsAutoFanState(), 'emergency');
assert.equal(scope.bsAutoFanLabel(), 'Emergency Fan');

scope.settings.userAutoFan = true;
scope.status.fanControl = {
  enabled:true, mode:'auto', status:'idle', fan:0, min_fan:40,
  target_temp:36, full_temp:50, emergency_temp:60,
  reason:'All boards idle (miner stopped)'
};
assert.strictEqual(scope.bsAutoFanIdle(), true, 'all-boards-idle reports idle Auto Fan state');
assert.equal(scope.bsAutoFanState(), 'idle');
assert.equal(scope.bsAutoFanLabel(), 'Auto Fan');
assert(scope.bsAutoFanShowMin());
assert(scope.bsAutoFanTooltip().indexOf('Auto Fan idle') === 0, 'idle tooltip explains Auto Fan is idle');
assert(scope.bsAutoFanTooltip().indexOf('All boards idle') !== -1);
const statusHtml = fs.readFileSync(path.join(__dirname, '../overlay/var/www/partials/status.html'), 'utf8');
assert(statusHtml.includes('bsAutoFanIdle()') && statusHtml.includes('>Idle<'), 'status.html renders Idle value for idle Auto Fan');
console.log('PASS fan countdown, pending after zero, status confirmation, manual safety ramp, idle state and save/status race');
