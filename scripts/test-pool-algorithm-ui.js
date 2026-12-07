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
const scope = {};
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
  ['  $scope.bsFailoverCategoriesForBoard = function', '  // Pools available in the FAILOVER dropdown'],
  ['  $scope.bsAssignBoard = function', '  // Revert pending changes'],
  ['  $scope.bsSavePoolsBlob = function', '  $scope.bsPoolOrderIsDirty ='],
  ['  $scope.bsCategoryById = function(catId, catalog)', '  // Returns a fresh poolDraft'],
  ['  $scope.bsHasNewCategoryName = function', '  $scope.bsMovePool = function'],
  ['  $scope.bsPoolFingerprint = function', '  $scope.bsEditPool = function'],
  ['  $scope.bsApplyDraftToTree = function', '  $scope.bsUniquePoolName = function'],
  ['  $scope.bsSavePoolDraft = function', '  $scope.bsSavePoolAsNew = function']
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
assert.equal(requests.length, 7);
assert.match(requests[6].url, /save_pools/);
assert.equal(requests[6].data.categories.length, 2);
requests[6].onSuccess({ok: true, categories: requests[6].data.categories});
requests[6].resolve();
assert.equal(scope.confirmDeleteCategoryId, null);
assert.equal(scope.editingPool, null);
assert.equal(scope.pendingEdits.p1, undefined);
assert.equal(requests.length, 8, 'unassigns affected boards after save_pools succeeds');
assert.match(requests[7].url, /save_assignments/);
assert.equal(requests[7].data['0'].primary, null);

// Drag-reordering categories moves category cleanly and persists via save_pools
assert.deepEqual(scope.savedPools.categories.map(c => c.id), ['cat-b2', 'cat-new']);
assert.equal(scope.bsReorderCategory(1, 0), true);
assert.equal(requests.length, 9);
assert.match(requests[8].url, /save_pools/);
assert.deepEqual(requests[8].data.categories.map(c => c.id), ['cat-new', 'cat-b2']);
requests[8].onSuccess({ok: true, categories: requests[8].data.categories});
requests[8].resolve();
assert.deepEqual(scope.savedPools.categories.map(c => c.id), ['cat-new', 'cat-b2']);

// Drag-reordering workers inside a category moves worker cleanly and persists via save_pools
scope.savedPools.categories[1].pools.push({id: 'p3', name: 'AT1', url: 'stratum+tcp://three.example:3334', algo: 'blake256r8'});
assert.deepEqual(scope.savedPools.categories[1].pools.map(p => p.id), ['p2', 'p3']);
assert.equal(scope.bsReorderPool('cat-b2', 1, 0), true);
assert.equal(requests.length, 10);
assert.match(requests[9].url, /save_pools/);
assert.deepEqual(requests[9].data.categories[1].pools.map(p => p.id), ['p3', 'p2']);
requests[9].onSuccess({ok: true, categories: requests[9].data.categories});
requests[9].resolve();
assert.deepEqual(scope.savedPools.categories[1].pools.map(p => p.id), ['p3', 'p2']);
console.log('PASS mixed-algorithm warning, blocked apply and pool edit, allowed batch switch, category algo edit, and save rejection retention');
