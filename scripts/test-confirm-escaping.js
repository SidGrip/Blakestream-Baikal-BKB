'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'overlay/var/www/ng/controllers.js'), 'utf8');
const indexSource = fs.readFileSync(path.join(root, 'overlay/var/www/index.php'), 'utf8');
const minerSource = fs.readFileSync(path.join(root, 'overlay/var/www/partials/miner.html'), 'utf8');
const devSource = fs.readFileSync(path.join(root, 'overlay/var/www/partials/dev-tools.html'), 'utf8');
const start = source.indexOf('  function bsHtmlEscape(');
const end = source.indexOf('  function bsFirmwareTerminalScrollBottom(', start);
assert(start >= 0 && end > start);
const scope = {};
vm.runInNewContext(source.slice(start, end), {$scope: scope});
for (const payload of ['<img src=x onerror=alert(1)>', '" onfocus="alert(1)', "'>&<script>"]) {
  const escaped = scope.bsHtmlEscape(payload);
  assert(!/[<>]/.test(escaped), 'attacker markup is encoded');
  assert(escaped.includes('&'), 'escaping changed the payload');
}
for (const expression of [
  '$scope.bsHtmlEscape(label)',
  'bsHtmlEscape(title)',
  'bsHtmlEscape($scope.devFirmwareTimingText())',
  'bsHtmlEscape(text)',
  'bsHtmlEscape($scope.settingsFirmware.error)'
]) assert(source.includes(expression), 'dynamic confirmation sink escaped: ' + expression);
assert(devSource.includes('{{devStorageFileClearConfirm.shortPrompt}}') && devSource.includes('{{devStorageFileClearConfirm.detail}}') &&
       devSource.includes('{{devLogClearPrompt}}'),
       'inline dev-tools storage/log confirmations render dynamic paths through Angular text bindings');
assert(!devSource.includes('ng-bind-html-unsafe="devStorageFileClearConfirm') && !devSource.includes('ng-bind-html-unsafe="devLogClear'),
       'inline dev-tools confirmations never enter an unsafe HTML binding');
assert(minerSource.includes('{{bsClockProfileDeleteConfirm.name}}') && minerSource.includes('{{bsClockProfileApplyConfirm.name}}') &&
       minerSource.includes('{{bsPoolActionConfirm.promptText}}'),
       'inline miner confirmations render dynamic names through Angular text bindings');
assert(!minerSource.includes('ng-bind-html-unsafe="bsClockProfile') && !minerSource.includes('ng-bind-html-unsafe="bsPoolActionConfirm'),
       'inline miner confirmations never enter an unsafe HTML binding');
for (const removed of [
  '$scope.devApi.customCommand',
  '$scope.devApi.parameter',
  '$scope.devApiDisruptive'
]) assert(!source.includes(removed), 'removed unrestricted miner command UI stays absent: ' + removed);
assert(indexSource.includes('{{bsConfirmTitle}}'), 'confirmation title remains text-bound');
assert(!indexSource.includes('ng-bind-html-unsafe="bsConfirmTitle"'),
       'confirmation title never enters an unsafe HTML binding');
console.log('PASS confirmation HTML encoding for stored and runtime-supplied data');
