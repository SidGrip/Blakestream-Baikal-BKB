'use strict';
const assert = require('assert'), fs = require('fs'), path = require('path'), vm = require('vm');
const root = path.join(__dirname, '..', 'overlay/var/www');
const source = fs.readFileSync(path.join(root, 'ng/controllers.js'), 'utf8');
const header = {};
const headerStart = source.indexOf('  $scope.bsHeaderHashrate =');
vm.runInNewContext(source.slice(headerStart, source.indexOf('  // Get status and save in scope', headerStart)), {$scope:header});
const total = {EstimatedHashrate:168000, MHS5s:999999, Accepted15m:160000,
  Accepted15mMeasuring:true, Accepted1h:155000, Accepted1hMeasuring:false, Accepted1hFullWindow:false};
assert.equal(header.bsHeaderHashrate(total), 168000);
total.Accepted15mMeasuring = false;
assert.equal(header.bsHeaderHashrate(total), 160000);
total.Accepted1hFullWindow = true;
assert.equal(header.bsHeaderHashrate(total), 155000);
total.Accepted1h = 0;
assert.equal(header.bsHeaderHashrate(total), 0, 'zero measured work is not replaced with an estimate');
total.Accepted1hMeasuring = true;
total.Accepted15m = 0;
assert.equal(header.bsHeaderHashrate(total), 0);
for (const invalid of [null, undefined, NaN, Infinity, -1, '1200']) {
  total.Accepted15m = invalid;
  assert.equal(header.bsHeaderHashrate(total), 168000);
  assert.equal(header.bsHeaderHashrate({EstimatedHashrate:invalid}), null);
}
assert(source.includes('$scope.bsHeaderHashrate($scope.status.dtot)'));
const start = source.indexOf('  $scope.bsBoardExperimentalClockIndex =');
const end = source.indexOf('  // Live effective-pool name', start);
const scope = {status:{minerUp:true,devs:[{ID:1, ExperimentalClock:true, EstimatedHashrate:32100, Accepted15m:null}]}};
vm.runInNewContext(source.slice(start, end), {$scope:scope});
assert(scope.bsBoardExperimentalClockIndex(1));
assert.equal(scope.bsBoardHashrate(1), 32100, 'baseline headline does not wait for accepted work');
assert.equal(scope.bsBoardHashrate(0), null);
scope.status.devs[0].Accepted15m = 63250;
assert.equal(scope.bsBoardHashrate(1), 32100, 'accepted work stays separate from headline');
scope.status.devs[0].Enabled = 'N';
assert.equal(scope.bsBoardHashrate(1), 0);
scope.status.devs[0].Enabled = 'Y';
scope.status.devs[0].EffectivePool = -1;
assert.equal(scope.bsBoardHashrate(1), 0);
scope.status.devs[0].EffectivePool = 0;
for (const invalid of [null, undefined, '32100', -1, NaN, Infinity]) {
  scope.status.devs[0].EstimatedHashrate = invalid;
  assert.equal(scope.bsBoardHashrate(1), null);
}
scope.status.minerUp = false;
assert.equal(scope.bsBoardHashrate(1), 0, 'offline miner cannot reuse historical rate');
assert.equal(scope.bsAcceptedCoverage({Accepted15mSeconds:480}, '15m'), '8.0 / 15 min sampled (partial window)');
assert.equal(scope.bsAcceptedCoverage({Accepted15mSeconds:900}, '15m'), '');
assert.equal(scope.bsAcceptedCoverage({Accepted1hSeconds:3600}, '1h'), '');
assert.equal(scope.bsAcceptedCoverage({}, '1h'), 'Waiting for accepted work');
assert.equal(scope.bsEstimateTitle({EstimatedHashrate: 61640, EstimateSource: 'Your history', EstimateStage: '1h'}), 'Your history (1h)');
assert.equal(scope.bsEstimateTitle({EstimatedHashrate: 43120, EstimateSource: 'Your history', EstimateStage: '4w'}), 'Your history (4w finalized)');
assert.equal(scope.bsEstimateTitle({EstimatedHashrate: 52630, EstimateSource: 'Sibling history', EstimateStage: '1h'}), 'Sibling history (1h)');
assert.equal(scope.bsEstimateTitle({EstimatedHashrate: 61500, EstimateSource: 'Lab baseline', EstimateStage: null}), 'Lab baseline');
assert.equal(scope.bsEstimateTitle({EstimatedHashrate: null, EstimateSource: 'Idle'}), '');
assert.equal(scope.bsEstimateTitle({EstimatedHashrate: null, EstimateSource: 'Mixed algorithms'}), 'Mixed algorithms');
assert.equal(scope.bsEstimateAriaLabel({EstimatedHashrate: 52630, EstimateSource: 'Sibling history', EstimateStage: '1h'}), 'Estimate 52.63 Gh/s — Sibling history (1h)');
assert.equal(scope.bsEstimateAriaLabel({EstimatedHashrate: null, EstimateSource: 'Idle'}), 'Estimated hashrate unavailable');
assert.equal(scope.bsEstimateAriaLabel({EstimatedHashrate: null, EstimateSource: 'Mixed algorithms'}), 'Estimated hashrate unavailable — Mixed algorithms');
const html = fs.readFileSync(path.join(root, 'partials/status.html'), 'utf8');
assert(html.includes('class="bs-status-fw-indicator"') && html.includes('status.firmware.identity'), 'Status header shows centered active firmware indicator');
assert(!html.includes('Index test') && !html.includes('bs-clock-index-test-tag'));
assert(html.includes('bsBoardHashrate(board.id)|mhs'));
assert(!html.includes('bsBoardAcceptedRate'));
assert(!/bs-device-clock-toggle[^>]*data-tip/.test(html));
assert(!/bs-device-clock-cell[\s\S]*?<\/td>/.exec(html)[0].includes('data-tip'));
assert(!html.includes('data-tip="Source:'));
assert(/<div class="bs-pools-wrapper">\s*<table/.test(html), 'pool table scrolls within the dashboard');
assert.equal((html.match(/class="bs-pool-text" tabindex="0"/g) || []).length, 2);
assert(html.includes('class="bs-pool-text-short" ng-bind="row.p.URL|cleanPoolUrl:true"'));
assert(html.includes('class="bs-pool-text-full" aria-hidden="true" ng-bind="row.p.URL|cleanPoolUrl"'));
assert(html.includes('class="bs-pool-text-full" aria-hidden="true" ng-bind="row.p.User"'));
assert(!html.includes('bs-pools-scrollbar'));
assert(/<button[^>]*ng-click="bsSwitchAllToPool\(row\.p\)"[^>]*class="[^"]*bs-tip-right/.test(html),
  'the rightmost Pools action tooltip opens inward');
assert(!/bs-hashrate-graph[^>]+ng-if/.test(html));
assert(!/bs-range-tabs[^>]+ng-if/.test(html));
assert(!html.includes('data-tip="HW errors:') && !html.includes('data-tip="Rejected:'));
assert(!html.includes('<th title=') && !html.includes('<div title='));
const charts = [], definitions = {}, chain = {directive(name, factory) {
  if (typeof factory === 'function') definitions[name] = factory();
  return chain;
}};
vm.runInNewContext(fs.readFileSync(path.join(root, 'ng/directives.js'), 'utf8'), {
  angular:{module:()=>chain}, Date,
  document:{body:{classList:{contains:()=>true}}},
  window:{addEventListener(){}, removeEventListener(){}},
  Highcharts:{setOptions(){}, Chart:function(options) {
    this.options = options; this.xAxis = [{setExtremes(){}}];
    this.series = [{setData(data){ options.series[0].data = data; }}];
    this.destroy = function(){ this.destroyed = true; }; charts.push(this);
  }}, BlakestreamTZ:{format:()=>''}
});
const now = Math.floor(Date.now()/1000), watches = {};
const boardScope = {experimental:false, boardData:{id:1, range:'hour', samples:[[now,56000]], accepted_samples:[[now-60,null],[now,63250]]},
  $watch(key, fn){watches[key]=fn;}, $on(){}};
definitions.bsHashrateChart.link(boardScope, [{}], {});
watches['boardData.samples']();
assert.equal(charts[0].options.series[0].data[0][1], 56000);
boardScope.experimental = true; watches.experimental();
assert(charts[0].destroyed);
assert.equal(charts[1].options.series[0].data[0][1], null);
assert.equal(charts[1].options.series[0].data[1][1], 63250);
assert(charts[1].options.tooltip.formatter.call({x:now, y:63250}).includes('Accepted 15m:'));
assert.equal(charts[1].options.tooltip.borderColor, '#4fc3f7');
const listeners = {}, classes = new Set();
const tip = {
  classList:{add:name=>classes.add(name), remove:name=>classes.delete(name)},
  contains:node=>node===tip || node===icon
};
const icon = {closest:()=>tip};
vm.runInNewContext(fs.readFileSync(path.join(root, 'js/blakestream-tooltips.js'), 'utf8'), {
  document:{addEventListener:(name, handler)=>{
    const previous = listeners[name];
    listeners[name] = previous ? event => { previous(event); handler(event); } : handler;
  }},
  window:{addEventListener:()=>{}}
});
listeners.click({target:icon});
assert(classes.has('bs-tip-dismissed'), 'clicking a nested icon dismisses its action tooltip');
listeners.mouseout({target:icon, relatedTarget:tip});
assert(classes.has('bs-tip-dismissed'), 'moving within the action does not reopen the tooltip');
listeners.mouseout({target:icon, relatedTarget:null});
assert(!classes.has('bs-tip-dismissed'), 'leaving the action enables the next hover');
listeners.click({target:icon, detail:0});
assert(classes.has('bs-tip-dismissed'), 'keyboard activation also dismisses the tooltip');
listeners.focusout({target:icon, relatedTarget:null});
assert(!classes.has('bs-tip-dismissed'), 'returning keyboard focus can show the tooltip again');
listeners.click({target:{closest:()=>null}});
const css = fs.readFileSync(path.join(root, 'css/blakestream-dark.css'), 'utf8');
assert(!/\.bs-tip[^\n]*:focus::/.test(css), 'pointer focus must not keep tooltips open');
assert(css.includes('.bs-tip[data-tip]:focus-visible::after'));
assert(fs.readFileSync(path.join(root, 'index.php'), 'utf8').includes('js/blakestream-tooltips.js?v='));
assert(html.includes('bs-glass-page bs-status-page') && html.includes('bs-board-metric-row'), 'Status uses frosted glass page and inline board metric/range row');
assert(html.includes('bs-status-devices-card') && html.includes('bs-status-pools-card'), 'Devices and Pools are framed in frosted glass cards');
assert.equal(charts[1].options.chart.height, 150, 'Per-board charts use compact 150px height');
assert(css.includes('.bs-status-page .bs-hashrate-graph') && css.includes('height: 150px;'), 'Status CSS matches compact chart height');
assert(css.includes('border-right-color: #070b12;') && css.includes('border-top-color: #070b12;'), 'Status tables keep crisp dark column and row dividers');
assert(css.includes('.bs-status-page #statusDevs td.danger') && css.includes('color: #fb923c !important;'), 'Status warning/success states color text cleanly without cell background blocks');
assert(css.includes('.bs-pool-text-overlay') && css.includes('html.bs-pool-text-js .bs-pool-text:hover .bs-pool-text-full'), 'Pool URL/User hover popover uses fixed body overlay so table scrollbars never trigger');
assert(html.includes('class="bs-tip bs-rate-detail" tabindex="0" data-tip="{{bsEstimateTitle(d)}}" aria-label="{{bsEstimateAriaLabel(d)}}"'),
  'Status Estimate cell exposes focus-visible tooltip and accessible source/stage detail');
// Regression: Status scroll-table tooltips render as fixed body overlays clamped to narrow viewports.
assert(css.includes('html.bs-pool-text-js .bs-devices-wrapper .bs-tip[data-tip]:hover::after'),
  'CSS delegates Status scroll-table tooltips to fixed body overlay when JS is active');
const narrowListeners = {};
const appended = [];
const mockDoc = {
  documentElement: {clientWidth: 320, clientHeight: 600, classList: {add: ()=>{}}},
  body: {appendChild: el => { appended.push(el); return el; }},
  createElement: () => ({
    className: '', textContent: '', style: {}, offsetWidth: 200, offsetHeight: 28,
    setAttribute: ()=>{},
    remove: function() { const i = appended.indexOf(this); if (i >= 0) appended.splice(i, 1); }
  }),
  addEventListener: (name, handler) => {
    const prev = narrowListeners[name];
    narrowListeners[name] = prev ? ev => { prev(ev); handler(ev); } : handler;
  }
};
const edgeEstimate = {
  classList: {contains: ()=>false},
  getAttribute: k => (k === 'data-tip' ? 'Your history (4w finalized)' : null),
  getBoundingClientRect: () => ({left: 260, top: 120, bottom: 138, width: 52, height: 18}),
  closest: sel => (sel === '.bs-tip[data-tip]' ? edgeEstimate : (sel.includes('.bs-devices-wrapper') ? {} : null)),
  matches: sel => (sel === ':focus-visible'),
  hasAttribute: () => false,
  contains: n => n === edgeEstimate
};
vm.runInNewContext(fs.readFileSync(path.join(root, 'js/blakestream-tooltips.js'), 'utf8'), {
  document: mockDoc,
  window: {addEventListener: ()=>{}, innerWidth: 320, innerHeight: 600}
});
narrowListeners.focusin({target: edgeEstimate});
assert.equal(appended.length, 1, 'keyboard focus on Status estimate inside scroll table renders fixed body overlay');
assert.equal(appended[0].className, 'bs-tip-overlay');
assert.equal(appended[0].textContent, 'Your history (4w finalized)');
assert.equal(appended[0].style.left, '112px', 'tooltip near right table edge is clamped inside 320px viewport (320 - 200 - 8)');
narrowListeners.focusout({target: edgeEstimate, relatedTarget: null});
assert.equal(appended.length, 0, 'blur dismisses fixed Status estimate tooltip');
// Native [title] attributes across the UI render with the shared frosted-glass .bs-tip-overlay and suppress browser popups.
let nativeTitleAttr = 'Show password';
const titleBtn = {
  tagName: 'BUTTON',
  classList: {contains: ()=>false},
  hasAttribute: k => k === 'title' && nativeTitleAttr !== null,
  getAttribute: k => (k === 'title' ? nativeTitleAttr : null),
  setAttribute: (k, v) => { if (k === 'title') nativeTitleAttr = v; },
  removeAttribute: k => { if (k === 'title') nativeTitleAttr = null; },
  getBoundingClientRect: () => ({left: 100, top: 80, bottom: 110, width: 34, height: 30}),
  closest: sel => (sel === '[title]' ? titleBtn : null),
  contains: n => n === titleBtn
};
narrowListeners.mouseover({target: titleBtn});
assert.equal(appended.length, 1, 'hovering [title] renders custom frosted-glass tooltip overlay');
assert.equal(appended[0].textContent, 'Show password');
assert.equal(nativeTitleAttr, null, 'native browser title attribute is temporarily suppressed while hovered');
narrowListeners.mouseout({target: titleBtn, relatedTarget: null});
assert.equal(appended.length, 0, 'mouseout dismisses custom tooltip overlay');
assert.equal(nativeTitleAttr, 'Show password', 'native title attribute is restored on mouseout');
const terminalIframe = {
  tagName: 'IFRAME',
  getAttribute: k => (k === 'title' ? 'SSH terminal' : null),
  closest: sel => (sel === '[title]' ? terminalIframe : null),
  contains: n => n === terminalIframe
};
narrowListeners.mouseover({target: terminalIframe});
assert.equal(appended.length, 0, 'iframe accessibility titles never render hover tooltips');

// Regression: detached tooltip trigger & route hashchange remove orphan overlay and restore native title.
let detachedConnected = true;
let detachedTitle = 'Stale row tip';
const detachedBtn = {
  tagName: 'BUTTON',
  classList: {contains: ()=>false},
  hasAttribute: k => k === 'title' && detachedTitle !== null,
  getAttribute: k => (k === 'title' ? detachedTitle : null),
  setAttribute: (k, v) => { if (k === 'title') detachedTitle = v; },
  removeAttribute: k => { if (k === 'title') detachedTitle = null; },
  getBoundingClientRect: () => ({left: 80, top: 80, bottom: 110, width: 32, height: 24}),
  closest: sel => (sel === '[title]' ? detachedBtn : null),
  contains: n => n === detachedBtn
};
const winListeners = {};
let mutCb = null, mutDisconnected = 0;
const detAppended = [];
const detListeners = {};
const detDoc = {
  documentElement: {clientWidth: 800, clientHeight: 600, classList: {add: ()=>{}}},
  body: {
    appendChild: el => { detAppended.push(el); return el; },
    contains: el => (el === detachedBtn ? detachedConnected : false)
  },
  createElement: () => ({
    className: '', textContent: '', style: {}, offsetWidth: 100, offsetHeight: 24,
    setAttribute: ()=>{},
    remove: function() { const i = detAppended.indexOf(this); if (i >= 0) detAppended.splice(i, 1); }
  }),
  addEventListener: (name, handler) => {
    const prev = detListeners[name];
    detListeners[name] = prev ? ev => { prev(ev); handler(ev); } : handler;
  }
};
vm.runInNewContext(fs.readFileSync(path.join(root, 'js/blakestream-tooltips.js'), 'utf8'), {
  document: detDoc,
  window: {addEventListener: (k, fn) => { winListeners[k] = fn; }, innerWidth: 800, innerHeight: 600},
  MutationObserver: class { constructor(cb) { mutCb = cb; } observe() {} disconnect() { mutDisconnected++; } }
});
detListeners.mouseover({target: detachedBtn});
assert.equal(detAppended.length, 1);
assert.equal(detachedTitle, null);
detachedConnected = false;
mutCb();
assert.equal(detAppended.length, 0, 'detaching active tooltip trigger removes orphan overlay');
assert.equal(detachedTitle, 'Stale row tip', 'detaching active tooltip trigger restores native title');
assert(mutDisconnected >= 1, 'MutationObserver disconnects when no overlay is active');
detachedConnected = true;
detListeners.mouseover({target: detachedBtn});
assert.equal(detAppended.length, 1);
winListeners.hashchange();
assert.equal(detAppended.length, 0, 'hashchange clears active tooltip overlays on route switch');
assert.equal(detachedTitle, 'Stale row tip', 'hashchange restores native title');

// Regression: flip focus scopes to direct face, registers bsFeatureFlip,
// cleans tab confirmations, and overrides glass .btn backdrop-filter inside inline row flips.
const directivesCode = fs.readFileSync(path.join(root, 'ng/directives.js'), 'utf8');
assert(directivesCode.includes('function findOwnFlipFace(') && directivesCode.includes(".directive('bsFeatureFlip'"),
  'directives.js scopes flip focus to direct face and registers bsFeatureFlip');
const ctrlCode = fs.readFileSync(path.join(root, 'ng/controllers.js'), 'utf8');
assert(ctrlCode.includes('cancelPendingSettingsFlips()') && ctrlCode.includes("bsCancelDeleteCategory === 'function'"),
  'Settings and Miner tab switches cancel pending flip confirmations');
assert(css.includes('.bs-glass-page .bs-inline-row-flip .btn {\n    backdrop-filter: none;'),
  'inline row flip buttons override .bs-glass-page .btn backdrop-filter with higher specificity');
console.log('PASS clock-adjusted headlines, accepted history, tooltip-free clocks/rates, action-tooltip dismissal and frosted glass Status dashboard');
