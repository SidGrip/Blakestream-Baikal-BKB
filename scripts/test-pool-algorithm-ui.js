'use strict';

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const web = path.join(__dirname, '..', 'overlay/var/www');
const source = fs.readFileSync(path.join(web, 'ng/controllers.js'), 'utf8');
const requests = [];
const alerts = [];
const angular = {
  copy(value) { return JSON.parse(JSON.stringify(value)); },
  extend: Object.assign,
  toJson: JSON.stringify,
  isArray: Array.isArray
};
const http = {
  get() { return {success() { return this; }, error() { return this; }}; },
  post(url, data) {
    const request = {
      url, data: angular.copy(data),
      success(fn) { this.onSuccess = fn; return this; },
      error(fn) { this.onError = fn; return this; },
      then(resolve, reject) { this.resolve = resolve; this.reject = reject; return this; }
    };
    requests.push(request);
    return request;
  }
};
const parentScope = {options: []};
const scope = Object.create(parentScope);
function install(start, end) {
  const from = source.indexOf(start);
  assert(from >= 0);
  const to = source.indexOf(end, from);
  assert(to > from);
  return source.slice(from, to);
}
const context = vm.createContext({angular, $scope: scope, $http: http,
  Alertify: {log: {log() {}, success() {}, error(message) { alerts.push(message); }}}});
vm.runInContext(source.slice(0, source.indexOf("angular.module('Scripta.controllers'")), context);
for (const [start, end] of [
  ['  $scope.bsAssignmentsOriginal = null;', '  // Header dropdown lane:'],
  ['  $scope.bsPoolById = function', '  // Effective category for a board'],
  ['  $scope.bsCategoryChanged = function', '  // Categories eligible for the FAILOVER dropdown:'],
  ['  $scope.bsFailoverCategoriesForBoard = function', '  // Pools available in the FAILOVER dropdown'],
  ['  $scope.bsAssignBoard = function', '  // Revert pending changes'],
  ['  $scope.bsSavePoolsBlob = function', '  $scope.bsPoolOrderIsDirty ='],
  ['  $scope.bsClockLimits =', '  $scope.bsCreateClockProfileId ='],
  ['  $scope.bsCategoryById = function(catId, catalog)', '  // Returns a fresh poolDraft'],
  ['  $scope.bsHasNewCategoryName = function', '  $scope.bsMovePool = function'],
  ['  $scope.bsPoolFingerprint = function', '  $scope.bsEditPool = function'],
  ['  $scope.bsApplyDraftToTree = function', '  $scope.bsUniquePoolName = function'],
  ['  $scope.bsSavePoolDraft = function', '  $scope.bsSavePoolAsNew = function'],
  ['  $scope.bsDeletePool = function', '  $scope.bsRestart = function']
]) vm.runInContext(install(start, end), context);

scope.savedPools = {categories: [
  {id: 'first', pools: [
    {id: 'a', name: 'First worker', url: 'stratum+tcp://one.example:3334'},
    {id: 's', name: 'Sia worker', url: 'stratum+tcp://sia.example:3334', algo: 'sia'}
  ]},
  {id: 'second', pools: [
    {id: 'b', name: 'Second worker', url: 'stratum+tcp://two.example:3334', algo: ' BLAKE256R8 '}
  ]}
]};
scope.assignments = {'0': {primary: 's'}, '1': {primary: 'b'}, '2': {primary: null}};
scope.bsAssignmentsOriginal = angular.copy(scope.assignments);
assert.match(scope.bsAssignmentAlgorithmWarning(), /Board 0: Sia\. Board 1: Blakecoin/);
const mainChoices = () => scope.bsPoolChoices(0, 'primary', scope.savedPools.categories[0].pools);
assert.strictEqual(mainChoices(), mainChoices(), 'repeated digests reuse the same choices');
assert.deepEqual(angular.copy(mainChoices()), [
  {id: 'a', label: 'First worker'},
  {id: 's', label: 'Sia worker'}
], 'worker dropdown lists workers directly without redundant bold algorithm headings');
scope.bsApplyAssignments();
assert.equal(requests.length, 0, 'mixed draft must not issue a save');
scope.assignments['0'].primary = 'a';
assert.equal(scope.bsAssignmentAlgorithmWarning(), '', 'same algorithm works across categories and idle boards');
assert.equal(scope.bsAssignmentsOriginal['0'].primary, 's', 'draft does not alter saved assignments');
scope.bsRebuildBoardCategories = scope.bsClearPrimaryEditors = function() {};
scope.bsApplyAssignments();
assert.match(requests[0].url, /save_assignments/);
requests[0].onSuccess({ok: true, restarted: true});
assert.equal(scope.bsAssignmentsOriginal['0'].primary, 'a');
scope.assignments['0'].failover = 's';
assert.match(scope.bsAssignmentAlgorithmWarning(), /Failover.*Board 0/);
scope.boardCategories = {failover: {'0': 'first'}};
scope.bsAssignBoard(0, 'primary');
assert.equal(scope.assignments['0'].failover, null);
scope.assignments['0'].primary = scope.assignments['1'].primary = 's';
scope.bsApplyAssignments();
assert.equal(requests.length, 2, 'coordinated switch issues one request');
assert.deepEqual(requests[1].data, scope.assignments);

scope.assignments['0'].primary = 'a';
scope.assignments['1'].primary = 'b';
scope.editingPool = scope.savedPools.categories[0].pools[0];
scope.poolDraft = Object.assign({categoryId: 'first'}, scope.editingPool, {algo: 'sia'});
scope.pendingEdits = {};
scope.bsCurrentDraftDirty = function() { return true; };
scope.bsFreshPoolDraft = function() { return {}; };
assert.match(scope.bsPoolEditAlgorithmWarning(), /Board 0: Sia\. Board 1: Blakecoin/);
assert(scope.bsSavePoolDraftDisabled());
scope.bsSavePoolDraft();
assert.equal(requests.length, 2);
scope.pendingEdits.b = Object.assign({}, scope.savedPools.categories[1].pools[0], {categoryId: 'second', algo: 'sia'});
assert.equal(scope.bsPoolEditAlgorithmWarning(), '', 'compatible batch is allowed');
scope.bsSavePoolDraft();
assert.equal(requests.length, 3);
assert.equal(scope.savedPools.categories[0].pools[0].algo, undefined, 'catalog only updates after success');
requests[2].onError({error: 'The board assignments changed.'});
requests[2].reject();
assert.equal(alerts.pop(), 'The board assignments changed.');
assert.equal(scope.poolDraft.algo, 'sia', 'rejected request retains editor');
assert.equal(scope.bsPoolSaveInProgress, false);
scope.bsSavePoolDraft();
requests[3].onSuccess({ok: true});
requests[3].resolve();
assert.equal(scope.savedPools.categories[0].pools.find(pool => pool.id === 'a').algo, 'sia');
assert.equal(scope.editingPool, null);

// Category-level algo workflows: add category with algo, edit category name/algo
// with conflict guard, move pool across categories, and failover category filter.
scope.bsUuid = prefix => prefix + '-new';
scope.savedPools = {categories: [
  {id: 'cat-b1', name: 'BLAKECOIN', algo: 'blake256r8', pools: [
    {id: 'p1', name: 'AT10', url: 'stratum+tcp://one.example:3334', algo: 'blake256r8'}
  ]},
  {id: 'cat-b2', name: 'Power sweep', algo: 'blake256r8', pools: [
    {id: 'p2', name: 'EU3', url: 'stratum+tcp://two.example:3334', algo: 'blake256r8'}
  ]}
]};
scope.assignments = {'0': {primary: 'p1', failover: null}, '1': {primary: 'p2', failover: null}, '2': {primary: null, failover: null}};
scope.boardCategories = {primary: {'0': 'cat-b1', '1': 'cat-b2', '2': ''}, failover: {'0': '', '1': '', '2': ''}};
scope.pendingEdits = {};
scope.editingPool = null;
scope.poolDraft = {categoryId: 'cat-b1'};
assert.equal(scope.bsPoolDraftAlgoDisplay(), 'Blakecoin (blake256r8)');
assert.deepEqual(context.BS_POOL_ALGORITHMS.map(a => a.value), ['blake256r8', 'decred', 'sia', 'lbry', 'pascal']);
assert.equal(context.bsPoolAlgorithmFullLabel('decred'), 'Decred (blake256r14)');

// Progressive add-category bar: name -> Algo overlay -> choose algo -> + submits and resets
scope.newCategoryName = '';
scope.newCategoryAlgo = '';
scope.newCategoryAlgoOpen = false;
assert.equal(scope.bsHasNewCategoryName(), false);
scope.newCategoryName = 'Sia Pool';
assert.equal(scope.bsHasNewCategoryName(), true);
assert.equal(scope.bsNewCategoryAlgoShortLabel(), 'Algo');
scope.bsAddCategory();
assert.equal(requests.length, 4, 'adding category before selecting algo opens menu instead of posting');
assert.equal(scope.newCategoryAlgoOpen, true);
scope.bsSelectNewCategoryAlgo('sia');
assert.equal(scope.newCategoryAlgo, 'sia');
assert.equal(scope.newCategoryAlgoOpen, false);
assert.equal(scope.bsNewCategoryAlgoShortLabel(), 'Sia');
scope.bsAddCategory();
assert.equal(requests.length, 5);
assert.equal(requests[4].data.categories[2].name, 'Sia Pool');
assert.equal(requests[4].data.categories[2].algo, 'sia');
assert.equal(requests[4].data.categories[2].color, context.BS_CATEGORY_COLORS[2], 'new category rotates to 3rd default color');
assert.equal(context.BS_CATEGORY_COLORS.length, 10, '10 rotating dual-mode category colors defined');
const rotated = [];
for (let k = 0; k < 12; k++) {
  const nextCol = context.bsNextRotatingCategoryColor(rotated);
  rotated.push({id: 'rot-' + k, name: 'Cat ' + k, color: nextCol});
}
assert.deepEqual(rotated.slice(0, 10).map(c => c.color), context.BS_CATEGORY_COLORS, 'first 10 new categories cover all 10 default colors in order');
assert.equal(rotated[10].color, context.BS_CATEGORY_COLORS[0], '11th category wraps cleanly to 1st default color');
assert.equal(rotated[11].color, context.BS_CATEGORY_COLORS[1], '12th category wraps cleanly to 2nd default color');
requests[4].onSuccess({ok: true, categories: requests[4].data.categories});
requests[4].resolve();
assert.equal(scope.newCategoryName, '');
assert.equal(scope.newCategoryAlgo, '');
assert.equal(scope.newCategoryAlgoOpen, false);
assert.equal(scope.savedPools.categories.length, 3);
assert.equal(scope.bsCategoryOptionLabel(scope.savedPools.categories[2]), 'Sia Pool (Sia)');
// Clearing category name resets picked algo and closes overlay
scope.newCategoryName = 'Temp';
scope.bsSelectNewCategoryAlgo('decred');
scope.bsToggleNewCategoryAlgoMenu();
assert.equal(scope.newCategoryAlgoOpen, true);
scope.newCategoryName = '   ';
scope.bsNewCategoryNameChanged();
assert.equal(scope.newCategoryAlgo, '');
assert.equal(scope.newCategoryAlgoOpen, false);

// Failover category dropdown hides incompatible Sia category for Blakecoin primary
assert.deepEqual(scope.bsFailoverCategoriesForBoard(0).map(c => c.id), ['cat-b1', 'cat-b2']);

// Moving an assigned Blakecoin pool to Sia category triggers algorithm conflict warning
scope.editingPool = scope.savedPools.categories[0].pools[0];
scope.poolDraft = Object.assign({categoryId: 'cat-b1'}, scope.editingPool);
scope.bsCurrentDraftDirty = function() { return scope.poolDraft.categoryId !== 'cat-b1'; };
scope.poolDraft.categoryId = 'cat-new';
scope.bsPoolDraftCategoryChanged();
assert.equal(scope.bsPoolDraftAlgoDisplay(), 'Sia (sia)');
assert.match(scope.bsPoolEditAlgorithmWarning(), /Board 0: Sia\. Board 1: Blakecoin/);
assert(scope.bsSavePoolDraftDisabled(), 'moving assigned pool to conflicting-algo category is blocked');
scope.editingPool = null;
scope.poolDraft = {};

// Editing category algo to Sia while Board 1 is still on cat-b2 (Blakecoin) must warn and block Save
scope.bsEditCategory(scope.savedPools.categories[0]);
scope.categoryDraft.algo = 'sia';
assert.match(scope.bsCategoryEditAlgorithmWarning(), /Board 0: Sia\. Board 1: Blakecoin/);
assert(scope.bsSaveCategoryDisabled());
scope.bsSaveCategoryEdit();
assert.equal(requests.length, 5, 'conflicting category algo edit must not post');

// Unassigning Board 1 makes editing cat-b1 to Decred compatible and propagates to all pools in cat-b1
scope.assignments['1'].primary = null;
scope.categoryDraft.name = 'DECRED MAIN';
scope.categoryDraft.algo = 'decred';
assert.equal(scope.bsCategoryEditAlgorithmWarning(), '');
assert.equal(scope.bsSaveCategoryDisabled(), false);
scope.bsSaveCategoryEdit();
assert.equal(requests.length, 6);
assert.equal(requests[5].data.categories[0].name, 'DECRED MAIN');
assert.equal(requests[5].data.categories[0].algo, 'decred');
assert.equal(requests[5].data.categories[0].pools[0].algo, 'decred');
requests[5].onSuccess({ok: true, categories: requests[5].data.categories});
requests[5].resolve();
assert.equal(scope.editingCategory, null);
assert.equal(scope.savedPools.categories[0].algo, 'decred');
assert.equal(scope.savedPools.categories[0].pools[0].algo, 'decred');
delete scope.savedPools.categories[0].pools[0].algo;
assert.deepEqual(angular.copy(scope.bsPoolChoices(0, 'primary', scope.savedPools.categories[0].pools)), [
  {id: 'p1', label: 'AT10'}
], 'pool choices omit redundant algorithm heading since category owns algo');

// Deleting a non-empty category flips the header inline (no modal overlay),
// confirms pool/board impact, saves catalog first, then unassigns affected boards.
scope.confirmDeleteCategoryId = null;
scope.editingPool = scope.savedPools.categories[0].pools[0];
scope.pendingEdits = {p1: {id: 'p1', name: 'Edited'}};
scope.bsRemoveCategory(scope.savedPools.categories[0]);
assert.equal(scope.confirmDeleteCategoryId, 'cat-b1', 'delete flips target category header');
assert.equal(scope.bsDeleteCategoryPrompt(scope.savedPools.categories[0]), 'Delete + idle bd 0?');
assert.equal(requests.length, 6, 'flipping header does not post yet');
scope.bsCancelDeleteCategory();
assert.equal(scope.confirmDeleteCategoryId, null, 'cancel flips header back');
scope.bsRemoveCategory(scope.savedPools.categories[0]);
scope.bsConfirmDeleteCategory(scope.savedPools.categories[0]);
assert.equal(requests.length, 7, 'category deletion sends ONE atomic save_pools request with delete_category_id');
assert.match(requests[6].url, /save_pools/);
assert.equal(requests[6].data.delete_category_id, 'cat-b1', 'atomic category deletion sends explicit delete_category_id instead of full catalog snapshot');
assert.equal(requests[6].data.categories, undefined, 'deletion must not submit a stale client catalog snapshot');
assert.equal(requests[6].data.assignments, undefined, 'deletion must not overwrite unrelated boards with a stale client assignment snapshot');
assert.equal(requests[6].data.unassign_removed, undefined, 'legacy unassign_removed is not sent');
requests[6].onSuccess({ok: true, categories: scope.savedPools.categories.filter(c => c.id !== 'cat-b1'), assignments: {
  '0': {primary: null, failover: null}, '1': scope.assignments['1'], '2': scope.assignments['2']
}});
requests[6].resolve();
assert.equal(scope.confirmDeleteCategoryId, null);
assert.equal(scope.editingPool, null);
assert.equal(scope.pendingEdits.p1, undefined);
assert.equal(requests.length, 7, 'no separate racing save_assignments request after atomic save_pools');
assert.equal(scope.assignments['0'].primary, null);

// Drag-reordering categories moves category cleanly and persists via save_pools
assert.deepEqual(scope.savedPools.categories.map(c => c.id), ['cat-b2', 'cat-new']);
assert.equal(scope.bsReorderCategory(1, 0), true);
assert.equal(requests.length, 8);
assert.match(requests[7].url, /save_pools/);
assert.deepEqual(requests[7].data.categories.map(c => c.id), ['cat-new', 'cat-b2']);
requests[7].onSuccess({ok: true, categories: requests[7].data.categories});
requests[7].resolve();
assert.deepEqual(scope.savedPools.categories.map(c => c.id), ['cat-new', 'cat-b2']);

// Drag-reordering workers inside a category moves worker cleanly and persists via save_pools
scope.savedPools.categories[1].pools.push({id: 'p3', name: 'AT1', url: 'stratum+tcp://three.example:3334', algo: 'blake256r8'});
assert.deepEqual(scope.savedPools.categories[1].pools.map(p => p.id), ['p2', 'p3']);
assert.equal(scope.bsReorderPool('cat-b2', 1, 0), true);
assert.equal(requests.length, 9);
assert.match(requests[8].url, /save_pools/);
assert.deepEqual(requests[8].data.categories[1].pools.map(p => p.id), ['p3', 'p2']);
requests[8].onSuccess({ok: true, categories: requests[8].data.categories});
requests[8].resolve();
assert.deepEqual(scope.savedPools.categories[1].pools.map(p => p.id), ['p3', 'p2']);

// Verified V2 firmware unlocks mixed primary algorithms while keeping per-board failover mismatch blocked.
scope.status = {mixedAlgorithmsAllowed: true};
scope.savedPools.categories[0].pools.push({id: 'ps1', name: 'Sia1', url: 'stratum+tcp://s.example:3334', algo: 'sia'});
scope.assignments = {'0': {primary: 'ps1', failover: null}, '1': {primary: 'p2', failover: null}, '2': {primary: null, failover: null}};
assert.equal(scope.bsAssignmentAlgorithmWarning(), '', 'V2 allows mixed primary algorithms across boards');
scope.assignments['0'].failover = 'p2';
assert.match(scope.bsAssignmentAlgorithmWarning(), /Failover.*Board 0/, 'V2 still blocks per-board failover algorithm mismatch');
scope.status.mixedAlgorithmsAllowed = false;
scope.assignments['0'].failover = null;
assert.match(scope.bsAssignmentAlgorithmWarning(), /Board 0: Sia\. Board 1: Blakecoin/, 'V1/Stock re-blocks mixed primary algorithms');
// Editing ONLY a category's color enables Save, live-previews bsCategoryNameStyle,
// persists normalized hex color, and propagates into Clocks & Fan choices/chips.
const targetCat = scope.savedPools.categories[0];
scope.bsEditCategory(targetCat);
assert.equal(scope.bsSaveCategoryDisabled(), true, 'unchanged category keeps Save disabled');
scope.bsSelectCategoryDraftColor('#E3641E');
assert.equal(scope.categoryDraft.color, '#e3641e');
assert.deepEqual(scope.bsCategoryNameStyle(targetCat, 0), {color: context.bsAccessibleCategoryColor('#e3641e', true)}, 'live preview uses contrast-adjusted draft color');
assert.equal(scope.bsSaveCategoryDisabled(), false, 'color-only edit enables Save');
scope.bsSaveCategoryEdit();
assert.equal(requests.length, 10);
assert.equal(requests[9].data.categories[0].color, '#e3641e');
requests[9].onSuccess({ok: true, categories: requests[9].data.categories});
requests[9].resolve();
assert.equal(scope.savedPools.categories[0].color, '#e3641e');

// Regression: bsAccessibleCategoryColor guarantees WCAG AA (>= 4.5:1)
// contrast for all 10 defaults plus extreme custom colors in BOTH dark glass and light mode.
const darkBgLum = context.bsRelativeLuminance(27, 37, 51);     // #1b2533 dark glass surface
const lightInsetLum = context.bsRelativeLuminance(237, 242, 248); // #edf2f8 light inset surface
const whiteLum = context.bsRelativeLuminance(255, 255, 255);      // #ffffff white surface
const testColors = context.BS_CATEGORY_COLORS.concat(['#000000', '#ffffff', '#112233', '#ffff00', '#cccccc', '#e3641e']);
for (const rawHex of testColors) {
  const darkHex = context.bsAccessibleCategoryColor(rawHex, true);
  const darkRgb = context.bsHexToRgb(darkHex);
  const darkRatio = context.bsContrastRatio(context.bsRelativeLuminance(darkRgb[0], darkRgb[1], darkRgb[2]), darkBgLum);
  assert(darkRatio >= 4.9, `dark mode contrast too low for ${rawHex} -> ${darkHex}: ${darkRatio.toFixed(2)}`);

  const lightHex = context.bsAccessibleCategoryColor(rawHex, false);
  const lightRgb = context.bsHexToRgb(lightHex);
  const lightLum = context.bsRelativeLuminance(lightRgb[0], lightRgb[1], lightRgb[2]);
  const insetRatio = context.bsContrastRatio(lightLum, lightInsetLum);
  const whiteRatio = context.bsContrastRatio(lightLum, whiteLum);
  assert(insetRatio >= 4.7 && whiteRatio >= 5.0, `light mode contrast too low for ${rawHex} -> ${lightHex}: inset=${insetRatio.toFixed(2)}, white=${whiteRatio.toFixed(2)}`);
}

// Regression: custom hex color must not skip an unused default color in rotation
const customRot = [
  {id: 'c0', name: 'Zero', color: context.BS_CATEGORY_COLORS[0]},
  {id: 'c1', name: 'Custom', color: '#123456'}
];
assert.equal(context.bsNextRotatingCategoryColor(customRot), context.BS_CATEGORY_COLORS[1],
  'custom non-palette color leaves rotation cursor unchanged so default #1 is not skipped');

// Regression: legacy uncolored categories resolve by full catalog ID
// and stamp explicit colors before reorder or delete so remaining colors never shift.
scope.savedPools = {categories: [
  {id: 'leg-0', name: 'Legacy 0', algo: 'blake256r8', pools: []},
  {id: 'leg-1', name: 'Legacy 1', algo: 'decred', pools: []},
  {id: 'leg-2', name: 'Legacy 2', algo: 'sia', pools: []}
]};
assert.equal(scope.bsCategoryColor(scope.savedPools.categories[2], 0), context.BS_CATEGORY_COLORS[2],
  'filtered list index 0 still resolves legacy category 2 to its full-catalog slot 2 color');
assert.equal(scope.bsReorderCategory(2, 0), true);
const reorderedCats = requests[requests.length - 1].data.categories;
assert.deepEqual(reorderedCats.map(c => [c.id, c.color]), [
  ['leg-2', context.BS_CATEGORY_COLORS[2]],
  ['leg-0', context.BS_CATEGORY_COLORS[0]],
  ['leg-1', context.BS_CATEGORY_COLORS[1]]
], 'reordering stamps legacy category colors before moving so colors stay stable');
requests[requests.length - 1].onSuccess({ok: true, categories: reorderedCats});
requests[requests.length - 1].resolve();

scope.savedPools = {categories: [
  {id: 'del-0', name: 'Del 0', algo: 'blake256r8', pools: []},
  {id: 'del-1', name: 'Del 1', algo: 'decred', pools: []}
]};
scope.bsConfirmDeleteCategory(scope.savedPools.categories[0]);
const delCatReq = requests[requests.length - 1];
assert.equal(delCatReq.data.delete_category_id, 'del-0', 'deleting category sends explicit delete_category_id');
assert.equal(delCatReq.data.categories, undefined, 'deleting category does not send stale catalog snapshot');
delCatReq.onSuccess({ok: true, categories: [
  {id: 'del-1', name: 'Del 1', algo: 'decred', color: context.BS_CATEGORY_COLORS[1], pools: []}
]});
delCatReq.resolve();
assert.equal(scope.savedPools.categories.length, 1);
assert.equal(scope.savedPools.categories[0].id, 'del-1');
assert.equal(scope.savedPools.categories[0].color, context.BS_CATEGORY_COLORS[1],
  'deleting preceding legacy category preserves server-stamped surviving category color');

// Regression: bsCategorySelectColors repaints on same-color group move & theme switch,
// bsAttachFlipFocus waits >=150ms, light navbar toggle hover has dark high-contrast text, and Status cards keep glass background.
const directivesSrc = fs.readFileSync(path.join(web, 'ng/directives.js'), 'utf8');
const cssSrc = fs.readFileSync(path.join(web, 'css/blakestream-dark.css'), 'utf8');
assert(directivesSrc.includes('return 310;') && directivesSrc.includes('prefers-reduced-motion: reduce') && directivesSrc.includes('userMovedFocusAway('),
  'flip focus waits past back-face opacity transition, respects reduced motion, and cancels if user tabbed away');
assert(cssSrc.includes('body.bs-dark .bs-pool-select option,\nbody.bs-dark .bs-pool-select optgroup {\n    background-color: #1b2533;'),
  'dark Status dropdown option background matches helper reference #1b2533 for >=4.5:1 WCAG AA contrast');
assert(directivesSrc.includes("window.addEventListener('bsThemeChanged', onThemeChanged)"),
  'select color directive repaints on live dark/light theme switch');
assert(directivesSrc.includes("(it.id || it.value || '') + ':' + (it.group || '')"),
  'select color watch signature includes item id and group label for same-color group repaints');
assert(cssSrc.includes('.bs-theme-toggle:focus-visible {\n    background-color: #e0f2fe;\n    border-color: #0284c7;\n    color: #0369a1;'),
  'light mode theme toggle hover/focus uses high-contrast dark sky text on light tint');
assert(cssSrc.includes('.bs-navbar-action:focus-visible {\n    background-color: #e0f2fe;\n    border-color: #0284c7;\n    color: #0369a1;'),
  'light mode navbar action hover/focus uses high-contrast dark sky text on light tint');
assert(cssSrc.includes('body.bs-dark .bs-status-page .bs-board-card,\nbody:not(.bs-dark) .bs-status-page .bs-board-card'),
  'Status hashrate cards beat legacy solid board-card specificity to keep frosted glass');
assert(cssSrc.includes('max-height: calc(100vh - 230px);') && cssSrc.includes('max-height: calc(100vh - 245px);'),
  'History scroll panes account for sticky header/footer/help to prevent double scrollbars');

// Execute bsCategorySelectColors directive live to prove:
// 1. same-color pool move into a new group triggers repaint
// 2. bsThemeChanged repaints options & select between dark and light contrast shades
// 3. filtered failover list resolves legacy uncolored category by full-catalog ID
const dirMap = {};
const dirChain = {
  directive(name, fn) { dirMap[name] = fn; return dirChain; }
};
let mockDark = true;
const winListeners = {};
vm.runInNewContext(directivesSrc, {
  angular: {module: () => dirChain, isArray: Array.isArray},
  window: {
    bsIsDarkTheme: () => mockDark,
    bsAccessibleCategoryColor: (h, d) => context.bsAccessibleCategoryColor(h, d),
    addEventListener: (ev, fn) => { winListeners[ev] = fn; },
    removeEventListener: (ev, fn) => { if (winListeners[ev] === fn) delete winListeners[ev]; }
  },
  document: {body: {classList: {contains: () => mockDark}}},
  Date,
  Highcharts: {setOptions() {}, Chart: function() {}},
  BlakestreamTZ: {format: () => ''}
});
let watchExpr = null, watchCb = null;
const fullCats = [
  {id: 'c0', name: 'Zero'},
  {id: 'c1', name: 'One'},
  {id: 'c2', name: 'Two'}
];
const dirScope = {
  list: [
    {id: 'p1', group: 'G1', groupColor: '#2589e8', color: '#2589e8'},
    {id: 'p2', group: 'G1', groupColor: '#2589e8', color: '#2589e8'}
  ],
  sel: 'p1',
  bsCategoryColor: (item) => {
    const idx = fullCats.findIndex(c => c.id === item.id);
    return context.bsCategoryColor(item, idx >= 0 ? idx : 0);
  },
  $eval: (expr) => expr === 'list' ? dirScope.list : (expr === 'sel' ? dirScope.sel : null),
  $evalAsync: (fn) => fn(),
  $watch: (expr, cb) => { watchExpr = expr; watchCb = cb; },
  $on: () => {}
};
const opt0 = {value: '0', selected: true, style: {color: ''}};
const opt1 = {value: '1', selected: false, style: {color: ''}};
const grp0 = {getAttribute: () => 'G1', style: {color: ''}};
const grp1 = {getAttribute: () => 'G2', style: {color: ''}};
const selectEl = {
  options: [opt0, opt1],
  style: {color: ''},
  querySelectorAll: () => [grp0, grp1]
};
const mockElem = Object.assign([selectEl], {on() {}, off() {}});
dirMap.bsCategorySelectColors()(dirScope, mockElem, {
  bsCategorySelectColors: 'list',
  ngModel: 'sel',
  bsSelectColorSelf: 'true'
});
const sigBefore = watchExpr();
watchCb();
const darkBlue = context.bsAccessibleCategoryColor('#2589e8', true);
const lightBlue = context.bsAccessibleCategoryColor('#2589e8', false);
assert.equal(opt0.style.color, darkBlue);
assert.equal(selectEl.style.color, darkBlue);
assert.equal(grp0.style.color, darkBlue);
// Move p2 into empty group G2 with the SAME custom color '#2589e8' -> signature MUST change & paint G2
dirScope.list[1].group = 'G2';
const sigAfterGroupMove = watchExpr();
assert.notEqual(sigAfterGroupMove, sigBefore, 'moving pool to same-colored group changes watch signature');
watchCb();
assert.equal(grp1.style.color, darkBlue, 'new same-colored optgroup painted after move');
// Switch theme dark -> light -> bsThemeChanged immediately repaints to light-mode contrast shade
mockDark = false;
winListeners.bsThemeChanged();
assert.equal(opt0.style.color, lightBlue, 'bsThemeChanged repaints option to light-mode contrast color');
assert.equal(selectEl.style.color, lightBlue, 'bsThemeChanged repaints select to light-mode contrast color');
assert.equal(grp1.style.color, lightBlue, 'bsThemeChanged repaints optgroup to light-mode contrast color');
// Filtered failover list containing only legacy slot-2 category resolves to slot-2 color, NOT slot-0
dirScope.list = [{id: 'c2', name: 'Two'}];
watchCb();
assert.equal(opt0.style.color, context.bsAccessibleCategoryColor(context.BS_CATEGORY_COLORS[2], false),
  'filtered failover dropdown resolves legacy category by catalog ID, not filtered index');

// Verify Status device/totals focus-visible tooltips & Clock History inline help placement
const statusHtml = fs.readFileSync(path.join(web, 'partials/status.html'), 'utf8');
assert(statusHtml.includes('ng-if="d.EstimatedHashrate!=null" class="bs-tip bs-rate-detail" tabindex="0" data-tip="{{bsEstimateTitle(d)}}" aria-label="{{bsEstimateAriaLabel(d)}}"'),
  'Status device estimate span uses focus-visible tooltip with provenance');
assert(statusHtml.includes('ng-if="status.dtot.EstimatedHashrate!=null" class="bs-tip bs-rate-detail" tabindex="0" data-tip="{{bsEstimateTitle(status.dtot)}}" aria-label="{{bsEstimateAriaLabel(status.dtot)}}"'),
  'Status totals estimate span uses focus-visible tooltip with provenance');
assert(statusHtml.includes("status.dtot.EstimateSource==='Mixed algorithms'\" class=\"bs-tip bs-rate-detail\" tabindex=\"0\" data-tip=\"{{bsEstimateTitle(status.dtot)}}\""),
  'Status totals em-dash exposes Mixed algorithms tooltip');
const clockHistHtml = fs.readFileSync(path.join(web, 'partials/clock-history.html'), 'utf8');
assert(clockHistHtml.indexOf('bs-clock-history-help-inline') > clockHistHtml.indexOf('<div class="bs-clock-history-data">'),
  'Clock History help sits inside the scroll container to prevent double scrollbars');

// Regression: single-algo category editor allows incremental mixed-algo repair
// (reducing 3 mixed primaries down to 2) instead of disabling Save when the warning string changes.
scope.status.mixedAlgorithmsAllowed = false;
scope.savedPools = {
  mixed_algorithms_allowed: false,
  categories: [
    {id: 'c-dcr', name: 'DCR', algo: 'decred', pools: [{id: 'p-dcr', name: 'D', url: 'stratum+tcp://d:3332', algo: 'decred'}]},
    {id: 'c-sia', name: 'SIA', algo: 'sia', pools: [{id: 'p-sia', name: 'S', url: 'stratum+tcp://s:3333', algo: 'sia'}]},
    {id: 'c-blc', name: 'BLC', algo: 'blake256r8', pools: [{id: 'p-blc', name: 'B', url: 'stratum+tcp://b:3331', algo: 'blake256r8'}]}
  ]
};
scope.assignments = {'0': {primary: 'p-dcr', failover: null}, '1': {primary: 'p-sia', failover: null}, '2': {primary: 'p-blc', failover: null}};
scope.bsEditCategory(scope.savedPools.categories[1]);
scope.categoryDraft.algo = 'blake256r8';
assert.equal(scope.bsCategoryEditAlgorithmWarning(), '', 'single-algo category editor allows repairing 3 mixed boards down to 2');
assert.equal(scope.bsSaveCategoryDisabled(), false, 'Save button stays enabled for incremental mixed-algo repair');
// Introducing a brand-new mixed conflict from all-same boards stays blocked
scope.savedPools.categories[0].algo = 'blake256r8';
scope.savedPools.categories[0].pools[0].algo = 'blake256r8';
scope.savedPools.categories[1].algo = 'blake256r8';
scope.savedPools.categories[1].pools[0].algo = 'blake256r8';
scope.bsEditCategory(scope.savedPools.categories[0]);
scope.categoryDraft.algo = 'decred';
assert(scope.bsCategoryEditAlgorithmWarning().length > 0, 'introducing a brand-new mixed conflict on single-algo firmware stays blocked');
assert.equal(scope.bsSaveCategoryDisabled(), true);

// Single-algo (V1/Stock) Status category sync + category-level mismatch Apply guard:
// Changing Board 0 from Blakecoin to Decred on V1/Stock automatically switches Boards 1 & 2
// to Decred too (clearing old pools/failovers); V2 leaves other boards independent; and
// mismatched selected category algos disable Apply even when one board's pool is idle.
scope.status.mixedAlgorithmsAllowed = false;
scope.savedPools = {
  mixed_algorithms_allowed: false,
  categories: [
    {id: 'c-blc', name: 'Blakecoin', algo: 'blake256r8', pools: [
      {id: 'blc-0', name: 'BLC 0', url: 'stratum+tcp://b:3331', algo: 'blake256r8'},
      {id: 'blc-1', name: 'BLC 1', url: 'stratum+tcp://b:3331', algo: 'blake256r8'},
      {id: 'blc-2', name: 'BLC 2', url: 'stratum+tcp://b:3331', algo: 'blake256r8'}
    ]},
    {id: 'c-blc2', name: 'Blakecoin Solo', algo: 'blake256r8', pools: [
      {id: 'blc-s0', name: 'BLC Solo', url: 'stratum+tcp://bs:3331', algo: 'blake256r8'}
    ]},
    {id: 'c-dcr', name: 'Decred', algo: 'decred', pools: [
      {id: 'dcr-0', name: 'DCR 0', url: 'stratum+tcp://d:3332', algo: 'decred'}
    ]}
  ]
};
scope.assignments = {
  '0': {primary: 'blc-0', failover: 'blc-s0'},
  '1': {primary: 'blc-1', failover: 'blc-s0'},
  '2': {primary: 'blc-2', failover: null}
};
scope.boardCategories = {
  primary: {'0': 'c-blc', '1': 'c-blc', '2': 'c-blc'},
  failover: {'0': 'c-blc2', '1': 'c-blc2', '2': ''}
};
// Same-algo category switch on V1 leaves other boards untouched
scope.boardCategories.primary['0'] = 'c-blc2';
scope.bsCategoryChanged(0, 'primary');
assert.equal(scope.boardCategories.primary['1'], 'c-blc', 'same-algo category switch keeps other boards untouched');
assert.equal(scope.assignments['1'].primary, 'blc-1');
// Different-algo category switch on V1 syncs all other different-algo boards to Decred
scope.boardCategories.primary['0'] = 'c-dcr';
scope.bsCategoryChanged(0, 'primary');
assert.equal(scope.boardCategories.primary['0'], 'c-dcr');
assert.equal(scope.boardCategories.primary['1'], 'c-dcr', 'V1/Stock switches board 1 category to Decred');
assert.equal(scope.boardCategories.primary['2'], 'c-dcr', 'V1/Stock switches board 2 category to Decred');
assert.equal(scope.assignments['0'].primary, null);
assert.equal(scope.assignments['1'].primary, null);
assert.equal(scope.assignments['2'].primary, null);
assert.equal(scope.assignments['1'].failover, null, 'incompatible failover cleared on synced board');
// If categories somehow disagree across boards (even with Board 0 pool idle), Apply is blocked!
scope.boardCategories.primary = {'0': 'c-dcr', '1': 'c-blc', '2': 'c-blc'};
scope.assignments = {'0': {primary: null, failover: null}, '1': {primary: 'blc-1', failover: null}, '2': {primary: 'blc-2', failover: null}};
assert.match(scope.bsAssignmentAlgorithmWarning(), /Board 0: Decred\. Boards 1, 2: Blakecoin/,
  'mismatched selected category algorithm blocks Apply & restart even while board 0 pool is idle');
const reqBeforeBlocked = requests.length;
scope.bsApplyAssignments();
assert.equal(requests.length, reqBeforeBlocked, 'bsApplyAssignments refuses mismatched selected category algos');
// On V2, changing Board 0 category to Decred leaves Boards 1 & 2 untouched on Blakecoin
scope.status.mixedAlgorithmsAllowed = true;
scope.savedPools.mixed_algorithms_allowed = true;
scope.boardCategories.primary = {'0': 'c-dcr', '1': 'c-blc', '2': 'c-blc'};
scope.assignments = {'0': {primary: 'blc-0', failover: null}, '1': {primary: 'blc-1', failover: null}, '2': {primary: 'blc-2', failover: null}};
scope.bsCategoryChanged(0, 'primary');
assert.equal(scope.boardCategories.primary['1'], 'c-blc', 'V2 keeps board 1 on Blakecoin');
assert.equal(scope.assignments['1'].primary, 'blc-1', 'V2 keeps board 1 pool assigned');
assert.equal(scope.bsAssignmentAlgorithmWarning(), '', 'V2 permits mixed categories');

// Regression: individual assigned pool deletion sends ONE atomic save_pools + assignments
// request and keeps local model intact until server commits.
scope.editingPool = {id: 'blc-1', name: 'BLC 1'};
scope.pendingEdits = {'blc-1': {id: 'blc-1', name: 'Dirty'}};
const reqBeforePoolDel = requests.length;
scope.bsDeletePool();
assert.equal(scope.bsPoolActionConfirm.open, true);
assert.equal(requests.length, reqBeforePoolDel);
scope.bsPoolActionConfirm.onConfirm();
assert.equal(requests.length, reqBeforePoolDel + 1, 'pool deletion sends single atomic save_pools request');
const poolDelReq = requests[requests.length - 1];
assert.match(poolDelReq.url, /save_pools/);
assert.equal(poolDelReq.data.delete_pool_id, 'blc-1', 'atomic pool deletion sends explicit delete_pool_id instead of full catalog snapshot');
assert.equal(poolDelReq.data.categories, undefined, 'pool deletion never submits a stale client catalog snapshot');
assert.equal(poolDelReq.data.assignments, undefined, 'pool deletion never submits a stale client assignment snapshot');
assert.equal(poolDelReq.data.unassign_removed, undefined, 'legacy unassign_removed is not sent');
assert(scope.savedPools.categories.some(c => (c.pools || []).some(p => p.id === 'blc-1')), 'local catalog unchanged before server confirms');
const serverCatsAfterPoolDel = angular.copy(scope.savedPools.categories);
serverCatsAfterPoolDel.forEach(c => { c.pools = (c.pools || []).filter(p => p.id !== 'blc-1'); });
serverCatsAfterPoolDel[0].pools.push({id: 'p-concurrent', name: 'Added in Tab 2', url: 'stratum+tcp://tab2.example:3334', algo: 'blake256r8'});
poolDelReq.onSuccess({ok: true, categories: serverCatsAfterPoolDel, assignments: {
  '0': scope.assignments['0'], '1': {primary: null, failover: null}, '2': scope.assignments['2']
}, options: [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-board-clock-index', value: '30:30:30'}
]});
poolDelReq.resolve();
assert(!scope.savedPools.categories.some(c => (c.pools || []).some(p => p.id === 'blc-1')), 'local catalog updates after server confirms');
assert(scope.savedPools.categories.some(c => (c.pools || []).some(p => p.id === 'p-concurrent')), 'concurrently added server pool is preserved on client refresh');
assert.equal(scope.assignments['1'].primary, null);
assert.equal(scope.editingPool, null);
assert.equal(scope.pendingEdits['blc-1'], undefined);
assert(Array.isArray(scope.options) && scope.options.some(o => o.key === 'baikal-board-clock-index' && o.value === '30:30:30'),
  'pool deletion reconciles server-returned clock options into $scope.options');

// The routed miner scope inherits options from CtrlMain. Use the actual
// editor refresh and confirm path to verify the effective next save.
const scanDraft = {key: 'scan-time', value: '91', description: 'Local edit'};
const fanOption = {key: 'baikal-fan', value: '73'};
const inheritedOptions = parentScope.options = [
  {key: 'baikal-options', value: '400:40:55'},
  {key: 'baikal-clock-mode', value: 'individual'},
  {key: 'blakestream-clock-scope', value: 'individual'},
  {key: 'baikal-experimental-clock-index', value: true},
  {key: 'baikal-board-clock-index', value: '28:30:30'},
  scanDraft, fanOption
];
scope.bsMinerTab = 'pools';
scope.bsMixedAlgorithmsAllowed = () => true;
scope.assignments = {'0': {primary: 'blc-0'}, '1': {primary: 'p-concurrent'}, '2': {primary: 'blc-2'}};
scope.bsClockRules = {categories: {}, pools: {'blc-0': 28}, base_indices: [30, 30, 30]};
scope.bsSyncClockBoardPoolsFromAssignments();
scope.bsRefreshClockFromOptions();
assert.strictEqual(scope.bsClockSettingsChanged(), false);
assert.strictEqual(scope.bsClockMode, 'individual');
assert.strictEqual(scope.bsClockBoardRuleApplied[0], true);
scope.bsClock.recover = 42;
scope.bsManualFan = 84;
scope.bsBoardClockIndex.board1 = 27;
scope.bsLinkedClockChanged(1, 'clock_index');
scope.bsClockBoardPools['2'] = 'blc-s0';
scope.bsClockBoardPoolChanged(2);
scope.bsSavePoolsBlob(true, null, null, {deletePoolId: 'blc-0'});
const optSyncReq = requests[requests.length - 1];
const remainingCats = angular.copy(scope.savedPools.categories);
remainingCats[0].pools = remainingCats[0].pools.filter(p => p.id !== 'blc-0');
optSyncReq.onSuccess({
  ok: true, categories: remainingCats,
  assignments: {'0': {primary: null}, '1': {primary: 'p-concurrent'}, '2': {primary: 'blc-2'}},
  options: [
    {key: 'baikal-options', value: '400:40:56'},
    {key: 'baikal-clock-mode', value: 'global'},
    {key: 'blakestream-clock-scope', value: 'global'},
    {key: 'baikal-board-clocks', value: '400:400:400'},
    {key: 'scan-time', value: '30'}, {key: 'baikal-fan', value: '70'},
    {key: 'no-submit-stale', value: true}
  ]
});
assert.strictEqual(Object.prototype.hasOwnProperty.call(scope, 'options'), false);
assert.strictEqual(parentScope.options, inheritedOptions);
assert.strictEqual(scope.options[scope.bsOptionIndex('scan-time')], scanDraft);
assert.strictEqual(scanDraft.value, '91');
assert.strictEqual(scope.bsOptionIndex('no-submit-stale'), -1, 'unrelated option removal remains pending');
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-fan')], fanOption);
assert.strictEqual(fanOption.value, '73');
assert.strictEqual(scope.bsManualFan, 84, 'manual fan draft survives clock refresh');
assert.strictEqual(scope.bsOptionIndex('baikal-experimental-clock-index'), -1);
assert.strictEqual(scope.bsOptionIndex('baikal-board-clock-index'), -1);
assert.strictEqual(scope.options[scope.bsOptionIndex('baikal-board-clocks')].value, '400:400:400');
assert.strictEqual(scope.options[scope.bsOptionIndex('blakestream-clock-scope')].value, 'global');
assert.strictEqual(scope.bsClock.recover, 42, 'unsaved Recover Temp survives pool delete');
assert.strictEqual(scope.bsClock.cutoff, 56, 'clean cutoff follows returned options');
assert.strictEqual(scope.bsClockBoardPools['0'], '', 'clean board follows server unassignment');
assert.strictEqual(scope.assignments['2'].primary, 'blc-2');
assert.strictEqual(scope.bsClockBoardPools['2'], 'blc-s0', 'other board keeps its pool draft');
assert.strictEqual(scope.bsClockMode, 'individual', 'edited board still controls its own index');
assert.strictEqual(scope.bsBoardClockIndex.board0, 30);
assert.strictEqual(scope.bsExperimentalClockIndex.enabled, true);
assert.deepStrictEqual(Array.from(scope.bsClockIndexValues()), [30, 27, 30]);
scope.bsSaveClockSettings();
scope.bsConfirmClockSettingsSave();
const nextSave = requests[requests.length - 1];
assert.match(nextSave.url, /save_clock_and_assignments/);
assert.deepStrictEqual(nextSave.data.clock_indices, [30, 27, 30]);
assert.deepStrictEqual(nextSave.data.edited_boards, [false, true, false]);
assert.deepStrictEqual(nextSave.data.manual_base_indices, [null, 27, null]);
assert.strictEqual(nextSave.data.scope, 'individual');
assert.strictEqual(nextSave.data.assignments['2'].primary, 'blc-s0');

// A subsequent parent reload must become visible immediately to CtrlMiner.
parentScope.options = [{key: 'baikal-options', value: '400:43:55'}];
scope.bsRefreshClockFromOptions();
assert.strictEqual(scope.bsClock.recover, 43);

// A catalog-only delete returns assignments too. Keep valid and Idle drafts,
// but restore the saved primary when the draft's category disappeared.
scope.assignments = {'0': {primary: 'blc-2'}, '1': {primary: 'p-concurrent'}, '2': {primary: 'blc-2'}};
scope.bsSyncClockBoardPoolsFromAssignments();
scope.bsClockRules.pools['dcr-0'] = 26;
scope.bsClockBoardPools['0'] = '';
scope.bsClockBoardPools['1'] = 'dcr-0';
scope.bsClockBoardPools['2'] = 'blc-s0';
[0, 1, 2].forEach(board => scope.bsClockBoardPoolChanged(board));
assert.strictEqual(scope.bsBoardClockIndex.board1, 26);
scope.bsSavePoolsBlob(true, null, null, {deleteCategoryId: 'c-dcr'});
const catalogOnly = requests[requests.length - 1];
catalogOnly.onSuccess({
  ok: true, catalog_only: true,
  categories: remainingCats.filter(c => c.id !== 'c-dcr'),
  assignments: angular.copy(scope.assignments)
});
assert.deepStrictEqual(angular.copy(scope.bsClockBoardPools), {'0': '', '1': 'p-concurrent', '2': 'blc-s0'});
assert.strictEqual(scope.bsBoardClockIndex.board1, 30, 'removed draft pool no longer controls the clock preview');
assert.strictEqual(scope.bsClockBoardRuleApplied[1], false);
assert.strictEqual(scope.bsClockBoardPoolsDirty(), true);
assert.strictEqual(scope.bsClockSettingsChanged(), true);

console.log('PASS mixed-algorithm V1 warning, V2 multi-algo allow + failover guard, batch switch, category algo/color edit, WCAG contrast, stability and save rejection retention');
