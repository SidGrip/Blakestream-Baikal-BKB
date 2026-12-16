'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const createViews = require('./test-view-session');
const root = path.resolve(__dirname, '..');
const read = p => fs.readFileSync(path.join(root, p), 'utf8');
const code = read('overlay/var/www/ng/controllers.js');
const start = code.indexOf(".controller('CtrlMiner'");
assert(start >= 0);
const body = code.slice(code.indexOf('{', start) + 1, code.indexOf('  $scope.cgminer', start));
const storage = {};
const window = {localStorage: {
  getItem: key => storage[key],
  setItem: (key, value) => { storage[key] = value; }
}};
function controller(browser) {
  const scope = Object.assign(createViews(storage), {
    status: {},
    bsDefaultPartialClockMode() { assert.equal(this.bsMinerTab, 'clocks'); }
  });
  vm.runInNewContext(body, {$scope: scope, $window: browser});
  return scope;
}
const scope = controller(window);
assert.equal(scope.bsClockControlsEnabled(), false);
scope.settings = {userAdjustableClocks: true};
assert.equal(scope.bsClockControlsEnabled(), true, 'server-filtered settings allow clocks before firmware details load');
scope.devFirmware = {status: {custom_active: false, last_identity: {identity: 'STOCK'}}};
assert.equal(scope.bsClockControlsEnabled(), false, 'stock hides clocks even with a stale enabled setting');
scope.devFirmware.status.custom_active = true;
assert.equal(scope.bsClockControlsEnabled(), true);
scope.devFirmware.status = {custom_active: false, clocks_supported: true, is_dev: true, last_identity: {identity: 'CUSTOM V2 (development)'}};
assert.equal(scope.bsClockControlsEnabled(), true, 'V2 dev enables clocks via clocks_supported');
scope.devFirmware.status = {custom_active: false, clocks_supported: false, last_identity: {identity: 'STOCK'}};
assert.equal(scope.bsClockControlsEnabled(), false, 'stock with clocks_supported false hides clocks');
scope.devFirmware.status = {custom_active: true, clocks_supported: true};
scope.settings.userAdjustableClocks = false;
assert.equal(scope.bsClockControlsEnabled(), false, 'V1 with clocks disabled is Fan only');
assert.equal(scope.bsMinerTab, 'pools');
for (const tab of ['clocks', 'sgminer', 'pools']) {
  scope.bsSelectMinerTab(tab);
  assert.equal(scope.bsMinerTab, tab);
}
scope.bsSelectMinerTab('invalid');
assert.equal(scope.bsMinerTab, 'pools');
scope.bsSelectMinerTab('sgminer');
storage.bsMinerTab = 'clocks';
assert.equal(controller(window).bsMinerTab, 'sgminer', 'entering Miner remembers its tab');
storage.bsMinerTab = 'invalid';
assert.equal(controller(window).bsMinerTab, 'sgminer', 'legacy local storage does not override session tabs');
const restarted = controller(window);
restarted.bsObserveMinerSession('boot:1:100');
restarted.bsSelectMinerTab('clocks');
restarted.bsObserveMinerSession(null);
restarted.bsObserveMinerSession('boot:2:200');
assert.equal(restarted.bsMinerTab, 'clocks', 'restart status must not switch the mounted tab');
assert.equal(controller(window).bsMinerTab, 'clocks', 'browser refresh reopens Clocks & Fan');
const unavailable = controller({get localStorage() { throw Error('storage blocked'); }});
unavailable.bsSelectMinerTab('clocks');
assert.equal(unavailable.bsMinerTab, 'clocks');
const html = read('overlay/var/www/partials/miner.html');
assert(html.includes('placeholder="e.g. Blakecoin Pool"'), 'pool name example uses Pool');
assert(!html.includes('Blakecoin Devnet'), 'pool name example must not imply a devnet');
assert(!/ng-(?:if|switch).*bsMinerTab/.test(html), 'forms must stay mounted');
assert.equal((html.match(/role="tab"/g) || []).length, 3);
assert.equal((html.match(/role="tabpanel"/g) || []).length, 3);
for (const tab of ['pools', 'clocks', 'sgminer']) {
  assert(html.includes('aria-controls="miner-' + tab + '"'));
  assert(html.includes('aria-labelledby="miner-' + tab + '-tab"'));
  assert(html.includes("ng-show=\"bsMinerTab === '" + tab + "'\""));
}
assert(html.includes('Clocks &amp; Fan'));
assert(html.includes("bsClockControlsEnabled() ? 'Clocks &amp; Fan' : 'Fan'"));
assert.equal((html.match(/ng-show="bsClockControlsEnabled\(\)"/g) || []).length, 2);
assert(!html.includes('bsSgminerOptionsOpen'));
const sgminer = html.indexOf('<section id="miner-sgminer"');
assert(html.indexOf('cgminerHardCtl') > sgminer);
assert(html.indexOf('name="optionForm"') > sgminer);
assert(html.includes('ng-click="optionRemove($index)"'), 'legacy unsupported options can be removed but not added');
const clocks = html.indexOf('<section id="miner-clocks"');
assert(html.indexOf('name="clockForm"') > clocks);
assert(html.indexOf('name="clockForm"') < sgminer);
console.log('PASS Miner default tab, unavailable storage, mounted forms and command ownership');
const poolStart = code.indexOf('  $scope.bsLoadPools = function()', start);
const poolEnd = code.indexOf('  $scope.bsLoadAssignments =', poolStart);
const categoryStart = code.indexOf('  $scope.bsCollapsedPoolCategories =', start);
const categoryEnd = code.indexOf('  $scope.assignments =', categoryStart);
vm.runInNewContext(code.slice(categoryStart, categoryEnd), {$scope: scope});
assert.equal(scope.bsCollapsedPoolCategories['category-a'], undefined, 'categories open by default');
scope.bsTogglePoolCategory('category-a');
scope.bsTogglePoolCategory('category-b');
scope.bsTogglePoolCategory('category-a');
assert.equal(scope.bsCollapsedPoolCategories['category-a'], undefined);
assert.equal(scope.bsCollapsedPoolCategories['category-b'], true, 'each category toggles independently');
assert(html.includes('aria-expanded="{{!bsCollapsedPoolCategories[cat.id]}}"'));
assert(html.includes('ng-show="!bsCollapsedPoolCategories[cat.id]"'));
assert(html.indexOf('placeholder="New category name"') < html.indexOf('class="bs-pool-categories"'));
assert(html.includes('bsToggleNewCategoryAlgoMenu($event)'), 'new category bar reveals algo overlay button');
assert(html.includes('bs-category-algo-menu'), 'new category algo dropdown overlay present');
assert(html.includes('bsSelectNewCategoryAlgo(a.value, $event)'), 'algo overlay options select category algorithm');
assert(html.includes('ng-show="bsHasNewCategoryName() && newCategoryAlgo"'), 'add category submit appears after choosing algo');
assert(html.includes('bs-category-algo-pill'), 'category header displays algorithm badge');
assert(html.includes('ng-click="bsEditCategory(cat, $event)"'), 'category header allows editing category');
assert(html.includes('ng-click="bsRemoveCategory(cat, $event)"'), 'category header always shows delete button');
assert(html.includes('bs-pool-category-flip'), 'category delete flips header inline instead of modal overlay');
assert(html.includes('ng-click="bsConfirmDeleteCategory(cat, $event)"'), 'flipped header confirms deletion inline');
assert(html.includes('ng-mousedown="bsCategoryDragMouseDown(cat, $index, $event)"'), 'press-and-hold drags category order');
assert(html.includes('ng-mousedown="bsPoolDragMouseDown(cat, $index, $event)"'), 'press-and-hold drags worker order inside category');
assert(!html.includes('bs-pool-reorder'), 'old worker up/down reorder buttons replaced by drag reorder');
assert(!html.includes('bs-save-order-btn'), 'manual Save Order button replaced by auto-save on drop');
const directivesJs = read('overlay/var/www/ng/directives.js');
assert(directivesJs.includes("scope.$watch('savedPools.categories.length', scheduleFit)"), 'category list fit refits on category count changes');
assert(directivesJs.includes("list.style.overflowY = 'hidden'"), 'category list fit clears sticky scrollbar gutter when content shrinks');
assert(!html.includes('Delete empty category'), 'delete button is not restricted to empty categories');
assert(!html.includes('data-tip="Delete category"'), 'delete button has no tooltip overlay');
assert(html.includes("ng-class=\"{'bs-needs-save': !bsSaveCategoryDisabled()}\""), 'category save button pulses when dirty and valid');
assert(html.includes('bs-tip-to-left'), 'category action tooltips open to the left');
assert(html.includes('bs-category-edit-box'), 'inline category editor present');
assert(!html.includes('ng-model="poolDraft.algo"'), 'pool form no longer edits algo per worker');
assert(html.includes('bsPoolDraftAlgoDisplay()'), 'pool form shows read-only inherited algo');
assert(html.includes('ng-change="bsPoolDraftCategoryChanged()"'), 'switching pool category syncs inherited algo');
const statusHtml = read('overlay/var/www/partials/status.html');
assert(statusHtml.includes('bsCategoryOptionLabel(c)'), 'status category selects display category algo');
assert(statusHtml.includes('bsFailoverCategoriesForBoard(d.ID)'), 'status failover category select filters by primary algo');
const notifications = [];
let poolSuccess, poolFailure;
scope.savedPools = {categories: []};
scope.poolDraft = {};
vm.runInNewContext(code.slice(poolStart, poolEnd), {
  $scope: scope,
  angular: {isArray: Array.isArray},
  Alertify: {log: {
    create: (type, message) => notifications.push([type, message]),
    error: message => notifications.push(['error', message])
  }},
  $http: {get: url => {
    assert.equal(url, 'f_blakestream.php?action=load_pools');
    return {success: callback => {
      poolSuccess = callback;
      return {error: callback => { poolFailure = callback; }};
    }};
  }}
});
scope.bsLoadPools();
const catalog = {categories: [{id: 'category', pools: [{id: 'pool'}]}]};
poolSuccess(catalog);
assert.strictEqual(scope.savedPools, catalog);
assert.equal(scope.poolDraft.categoryId, 'category');
assert.deepEqual(notifications.pop(), ['info', 'Pools config loaded']);
poolSuccess({categories: []});
assert.deepEqual(notifications.pop(), ['info', 'Pools config loaded'], 'empty catalog is valid');
for (const response of [null, {error: 'fixture'}, {categories: {}}]) {
  const before = scope.savedPools;
  poolSuccess(response);
  assert.strictEqual(scope.savedPools, before, 'bad response preserves the displayed catalog');
  assert.deepEqual(notifications.pop(), ['error', 'Failed to load saved pools']);
}
poolFailure();
assert.deepEqual(notifications.pop(), ['error', 'Failed to load saved pools']);
const initStart = code.indexOf('  // Auto-load on controller init', start);
const initEnd = code.indexOf('  $scope.optionAdd', initStart);
const loads = [];
vm.runInNewContext(code.slice(initStart, initEnd), {$scope: {
  sync: what => loads.push(what), bsLoadPools: () => loads.push('saved pools'),
  bsLoadAssignments: () => {}, bsLoadClockProfiles: () => {}
}});
assert.deepEqual(loads, ['options', 'saved pools'], 'load the pool catalog used by the page');
console.log('PASS pool catalog load, empty catalog, failures and legacy config independence');
const fanStart = code.indexOf('  $scope.bsClampManualFan = function');
const fanEnd = code.indexOf('  // Manual fan:', fanStart);
const limits = code.match(/\$scope\.bsManualFanLimits = (\{[^;]+\});/);
assert(limits);
vm.runInNewContext('$scope.bsManualFanLimits = ' + limits[1] + ';' + code.slice(fanStart, fanEnd), {$scope:scope});
for (const [value, expected] of [[0,40],[-1,40],[39,40],[40,40],[70,70],[100,100],[101,100],['bad',70]]) {
  assert.equal(scope.bsClampManualFan(value), expected);
}
const manual = html.slice(html.indexOf('<form name="manualFanForm"'), html.indexOf('<form name="clockProfileForm"'));
assert(manual.includes('min="40" max="100"'), 'manual slider starts at 40%');
const pattern = new RegExp(manual.match(/ng-pattern="\/(.*?)\/"/)[1]);
for (const value of ['0','39','101','40.5','']) assert(!pattern.test(value), 'invalid manual percentage: '+value);
for (const value of ['40','70','100']) assert(pattern.test(value));
console.log('PASS manual fan slider, typed values and clamp enforce 40-100%');
const autoLimits = code.match(/\$scope\.bsFanCurveLimits = (\{[^;]+\});/);
const autoStart = code.indexOf('  $scope.bsClampFanPercent = function');
const autoEnd = code.indexOf('  $scope.bsNormalizeFanCurve = function', autoStart);
scope.bsParseInt = (value, fallback) => isNaN(parseInt(value, 10)) ? fallback : parseInt(value, 10);
vm.runInNewContext('$scope.bsFanCurveLimits = ' + autoLimits[1] + ';' + code.slice(autoStart, autoEnd), {$scope:scope});
assert.equal(scope.bsNormalizeFanCurveValues({}).min, 40, 'automatic default stays 40');
for (const [min, expected] of [[0,20],[19,20],[20,20],[30,30],[40,40],[101,100]]) {
  assert.equal(scope.bsNormalizeFanCurveValues({min}).min, expected);
}
assert(code.includes('settings.userAutoFanMin = Math.max(20, $scope.bsFanYToPct(pt.y))'));
console.log('PASS automatic fan allows 20% without changing default or manual minimum');
assert.deepEqual(JSON.parse(JSON.stringify(scope.bsNormalizeFanCurveValues({}))),
  {min:40, target:36, midTemp:43, midFan:75, full:50});
for (const target of [0, 19, 20, 120, 999]) {
  const curve = scope.bsNormalizeFanCurveValues({target, midTemp:0});
  assert(curve.target >= 20 && curve.midTemp > curve.target && curve.midTemp < curve.full);
}
const normalizeStart = code.indexOf('  $scope.bsNormalizeFanCurve = function');
const normalizeEnd = code.indexOf("  $scope.$on('bsOptionsLoaded'", normalizeStart);
vm.runInNewContext(code.slice(normalizeStart, normalizeEnd), {$scope:scope});
scope.settings = {userAutoFanMin:'40', userAutoFanTarget:'36', userAutoFanMidTemp:'43',
  userAutoFanMidFan:'75', userAutoFanFull:'50'};
const autoHtml = html.slice(html.indexOf('<form name="fanCurveForm"'), html.indexOf('<form name="manualFanForm"'));
assert(!autoHtml.includes('ng-change="bsStageFanCurve()"'), 'typing must not normalize partial values');
assert.equal((autoHtml.match(/bs-commit-on-blur="bsStageFanCurve\(\)"/g) || []).length, 5);
scope.bsStageFanCurve();
assert.equal(scope.settings.userAutoFanMin, 40);
assert.equal(scope.settings.userAutoFanMidFan, 75);
scope.settings.userAutoFanTarget = '19';
scope.settings.userAutoFanMidTemp = '0';
scope.bsStageFanCurve();
assert.equal(scope.settings.userAutoFanTarget, 20);
assert.equal(scope.settings.userAutoFanMidTemp, 21);
let saves = 0;
scope.sync = () => { saves++; };
scope.fanCurveForm = {$invalid:true, $setPristine() {}};
scope.bsSaveFanCurve();
assert.equal(saves, 0, 'invalid drafts cannot be saved programmatically');
scope.fanCurveForm.$invalid = false;
scope.bsSaveFanCurve();
assert.equal(saves, 1);
for (const model of ['bsClock.recover', 'bsClock.cutoff']) {
  const input = html.match(new RegExp('<input[^>]+ng-model="' + model.replace('.', '\\.') + '"[^>]*>'))[0];
  assert(input.includes('maxlength="2"'));
  const valid = new RegExp(input.match(/ng-pattern="\/(.*?)\/"/)[1]);
  assert(valid.test('40') && valid.test('55') && !valid.test('100'));
}
console.log('PASS fan defaults, blur-only normalization, temperature floors and two-digit protection fields');
const css = read('overlay/var/www/css/blakestream-dark.css');
assert(html.includes('bs-miner-page') && html.includes('bs-glass-page'), 'Miner tab wrapped in shared glass page container');
assert(html.includes('bs-miner-tabs'), 'Miner tab bar uses refined underline tab class');
for (const cls of ['bs-pools-card', 'bs-pool-editor-card', 'bs-sgminer-card', 'bs-clock-lower-grid', 'bs-clock-profile-edit', 'bs-clock-profile-btns', 'bs-clock-temp-inputs']) {
  assert(html.includes(cls), 'Miner markup retains ' + cls);
}
assert(html.includes('class="bs-clock-form bs-clock-settings-form bs-ui-card"'), 'Clock Control uses card container');
assert(html.includes('class="bs-clock-form bs-fan-curve-form bs-ui-card"'), 'Auto Fan Curve uses card container');
assert(html.includes('class="bs-clock-form bs-manual-fan-form bs-ui-card"'), 'Manual Fan uses card container');
assert(css.includes(':root {') && css.includes('--bs-surface:') && css.includes('body.bs-dark {'), 'shared light and dark theme tokens exist');
assert(css.includes('.bs-clock-lower-grid > :only-child'), 'V1 Clock Profiles card expands cleanly when Clock Rules is hidden');
const uiCardRule = css.match(/\.bs-ui-card\s*\{([^}]+)\}/);
assert(uiCardRule && !/overflow\s*:\s*hidden/.test(uiCardRule[1]), 'UI cards do not clip tooltips or dropdown overlays');
const shellBodyRule = css.match(/body\.layout-top-nav\s*\{([^}]+)\}/);
assert(shellBodyRule && /padding-bottom:\s*0;/.test(shellBodyRule[1]) && /overflow-x:\s*clip;/.test(shellBodyRule[1]) && /overflow-y:\s*visible;/.test(shellBodyRule[1]), 'app shell uses flex column with clip/visible overflow and zero bottom scroll gap');
const stickyFooterRule = css.match(/body\.layout-top-nav\s*>\s*footer\s*\{([^}]+)\}/);
assert(stickyFooterRule && /position:\s*sticky;/.test(stickyFooterRule[1]) && /bottom:\s*0;/.test(stickyFooterRule[1]), 'footer stays pinned at viewport bottom without scrolling past');
assert(directivesJs.includes("querySelector('footer')"), 'Saved Pools height measures actual footer height dynamically');
assert(directivesJs.includes("querySelector('header.main-header')"), 'Saved Pools height observes header changes too');
assert(html.includes('<h3 class="sr-only">Miner</h3>'), 'Miner heading stays screen-reader accessible without repeating navbar title');
assert(css.includes('body:not(.bs-dark) .bs-miner-page .bs-miner-tabs > li.active > a'), 'Light active Miner tab overrides legacy cyan inset underline');
const reducedTrans = css.match(/@media \(prefers-reduced-transparency: reduce\)\s*\{([\s\S]*?)\n\}/);
assert(reducedTrans && /\.bs-ui-card,\s*body\.bs-dark\.layout-top-nav > \.main-header,\s*body\.layout-top-nav > footer\s*\{[^}]*backdrop-filter:\s*none;[^}]*background:\s*var\(--bs-surface\)\s*!important;/.test(reducedTrans[1]), 'reduced transparency clears blur and forces opaque surfaces cleanly');
assert(html.includes('bs-sgminer-cols') && html.includes('bs-sgminer-val') && !html.slice(html.indexOf('name="optionForm"')).includes('input-group'), 'SGMINER rows use dedicated grid with rounded inputs');
assert(css.includes('.bs-sgminer-val') && css.includes('minmax(360px, 3.2fr)'), 'SGMINER value column provides wide room for long options like api-groups');
const pageHeadRule = css.match(/\.bs-page-head\s*\{([^}]+)\}/);
assert(pageHeadRule && /position:\s*sticky;/.test(pageHeadRule[1]) && /top:\s*var\(--bs-header-h,\s*50px\);/.test(pageHeadRule[1]), 'Submenu page heads stay sticky below main header');
assert(html.includes('bs-pool-form-actions-wrap') && html.includes('bsConfirmPoolAction()') && html.includes('bsCancelPoolActionConfirm()'), 'Pool editor Delete and Discard changes flip inline in the action bar');
assert(html.includes('bs-sgminer-opt-flip') && html.includes('bs-sgminer-opt-fields') && html.includes('bsConfirmOptionRemove()') && html.includes('bsCancelOptionRemove()'), 'SGMINER option Remove flips value/description/Remove inline for confirmation');
assert(html.indexOf('class="form-control bs-sgminer-key"') < html.indexOf('bs-sgminer-opt-flip'), 'SGMINER option name column stays static outside the flip region');
const optStart = code.indexOf('  $scope.bsSgminerRemoveConfirm =');
const optEnd = code.indexOf('  $scope.filterOption =', optStart);
assert(optStart > 0 && optEnd > optStart, 'SGMINER option remove flip handlers found');
let optDirty = 0;
const optScope = {
  options: [{key: 'scan-time', value: '20'}, {key: 'no-submit-stale', value: 'true'}],
  optionForm: {$setDirty: () => { optDirty++; }, $setPristine: () => {}},
  sync: () => {}
};
vm.runInNewContext(code.slice(optStart, optEnd), {$scope: optScope, angular: {isArray: Array.isArray}});
optScope.optionRemove(0);
assert.strictEqual(optScope.options.length, 2, 'Remove does not splice option before confirmation');
assert.strictEqual(optScope.bsSgminerRemoveConfirm.option.key, 'scan-time');
optScope.bsCancelOptionRemove();
assert.strictEqual(optScope.bsSgminerRemoveConfirm.option, null);
assert.strictEqual(optScope.options.length, 2);
optScope.optionRemove(0);
optScope.bsConfirmOptionRemove();
assert.strictEqual(optScope.bsSgminerRemoveConfirm.option, null);
assert.strictEqual(optScope.options.length, 1, 'Option removed only after inline confirmation');
assert.strictEqual(optScope.options[0].key, 'no-submit-stale');
assert.strictEqual(optDirty, 1);
console.log('PASS Miner modern card structure, shared theme tokens, sticky footer shell, wide SGMINER values, and non-clipping surfaces');
