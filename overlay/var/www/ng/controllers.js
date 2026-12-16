'use strict';

/* Controllers */

var BS_POOL_ALGORITHMS = [
  {value: 'blake256r8', label: 'Blakecoin (blake256r8)', shortLabel: 'Blakecoin', detail: 'blake256r8'},
  {value: 'decred', label: 'Decred (blake256r14)', shortLabel: 'Decred', detail: 'blake256r14'},
  {value: 'sia', label: 'Sia (sia)', shortLabel: 'Sia', detail: 'sia'},
  {value: 'lbry', label: 'LBRY (lbry)', shortLabel: 'LBRY', detail: 'lbry'},
  {value: 'pascal', label: 'Pascal (pascal)', shortLabel: 'Pascal', detail: 'pascal'}
];

// 10 maximally distinct default category colors tuned for readability in both
// dark-glass panels/dropdowns and light mode surfaces.
var BS_CATEGORY_COLORS = [
  '#2589e8', // Sky Blue
  '#109b6c', // Emerald
  '#c87d0a', // Amber Gold
  '#e5484d', // Coral Red
  '#9263f2', // Violet
  '#0c96aa', // Teal Cyan
  '#dd4b8d', // Rose Pink
  '#659614', // Olive Lime
  '#e3641e', // Tangerine
  '#c054d8'  // Orchid
];

function bsNormalizeCategoryColor(val) {
  if (typeof val !== 'string') return '';
  var s = val.trim().toLowerCase();
  return /^#[0-9a-f]{6}$/.test(s) ? s : '';
}

function bsIsDarkTheme() {
  if (typeof document !== 'undefined' && document.body && document.body.classList) {
    return document.body.classList.contains('bs-dark');
  }
  return true;
}

function bsHexToRgb(hex) {
  var norm = bsNormalizeCategoryColor(hex);
  if (!norm) return null;
  return [
    parseInt(norm.slice(1, 3), 16),
    parseInt(norm.slice(3, 5), 16),
    parseInt(norm.slice(5, 7), 16)
  ];
}

function bsRgbToHex(r, g, b) {
  var clamp = function(v) {
    var n = Math.round(v);
    if (n < 0) n = 0;
    if (n > 255) n = 255;
    return (n < 16 ? '0' : '') + n.toString(16);
  };
  return '#' + clamp(r) + clamp(g) + clamp(b);
}

function bsRelativeLuminance(r, g, b) {
  var lin = function(ch) {
    var s = ch / 255;
    return s <= 0.03928 ? (s / 12.92) : Math.pow((s + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function bsContrastRatio(l1, l2) {
  var hi = l1 > l2 ? l1 : l2;
  var lo = l1 > l2 ? l2 : l1;
  return (hi + 0.05) / (lo + 0.05);
}

function bsRgbToHsl(r, g, b) {
  var rn = r / 255, gn = g / 255, bn = b / 255;
  var max = Math.max(rn, gn, bn), min = Math.min(rn, gn, bn);
  var h = 0, s = 0, l = (max + min) / 2;
  if (max !== min) {
    var d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    if (max === rn) h = (gn - bn) / d + (gn < bn ? 6 : 0);
    else if (max === gn) h = (bn - rn) / d + 2;
    else h = (rn - gn) / d + 4;
    h /= 6;
  }
  return [h, s, l];
}

function bsHslToRgb(h, s, l) {
  if (s === 0) {
    var v = l * 255;
    return [v, v, v];
  }
  var hue2rgb = function(p, q, t) {
    if (t < 0) t += 1;
    if (t > 1) t -= 1;
    if (t < 1 / 6) return p + (q - p) * 6 * t;
    if (t < 1 / 2) return q;
    if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6;
    return p;
  };
  var q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  var p = 2 * l - q;
  return [
    hue2rgb(p, q, h + 1 / 3) * 255,
    hue2rgb(p, q, h) * 255,
    hue2rgb(p, q, h - 1 / 3) * 255
  ];
}

// Keep the user's chosen category hue while guaranteeing WCAG AA text contrast
// on both dark-glass panels (#1b2533) and light card/dropdown surfaces (#edf2f8/#fff).
var _bsAccessibleColorCache = {};
var _bsAccessibleColorCacheSize = 0;
function bsAccessibleCategoryColor(hex, isDark) {
  var norm = bsNormalizeCategoryColor(hex);
  if (!norm) return '';
  var dark = (isDark === undefined) ? bsIsDarkTheme() : !!isDark;
  var cacheKey = norm + (dark ? '|d' : '|l');
  if (Object.prototype.hasOwnProperty.call(_bsAccessibleColorCache, cacheKey)) {
    return _bsAccessibleColorCache[cacheKey];
  }
  var rgb = bsHexToRgb(norm);
  if (!rgb) return norm;
  var bgLum = dark ? bsRelativeLuminance(27, 37, 51) : bsRelativeLuminance(237, 242, 248);
  var target = dark ? 5.0 : 4.8;
  var fgLum = bsRelativeLuminance(rgb[0], rgb[1], rgb[2]);
  var out = norm;
  if (!(bsContrastRatio(fgLum, bgLum) >= target && (dark ? fgLum > bgLum : fgLum < bgLum))) {
    var hsl = bsRgbToHsl(rgb[0], rgb[1], rgb[2]);
    var h = hsl[0], s = hsl[1];
    if (dark) {
      var lo = Math.max(hsl[2], 0.30), hi = 0.96, best = hi;
      for (var i = 0; i < 20; i++) {
        var mid = (lo + hi) / 2;
        var cand = bsHslToRgb(h, s, mid);
        var lum = bsRelativeLuminance(cand[0], cand[1], cand[2]);
        if (bsContrastRatio(lum, bgLum) >= target && lum > bgLum) {
          best = mid;
          hi = mid;
        } else {
          lo = mid;
        }
      }
      var darkRgb = bsHslToRgb(h, s, best);
      out = bsRgbToHex(darkRgb[0], darkRgb[1], darkRgb[2]);
    } else {
      var lLo = 0.04, lHi = Math.min(hsl[2], 0.65), lBest = lLo;
      for (var j = 0; j < 20; j++) {
        var lMid = (lLo + lHi) / 2;
        var lCand = bsHslToRgb(h, s, lMid);
        var lLum = bsRelativeLuminance(lCand[0], lCand[1], lCand[2]);
        if (bsContrastRatio(lLum, bgLum) >= target && lLum < bgLum) {
          lBest = lMid;
          lLo = lMid;
        } else {
          lHi = lMid;
        }
      }
      var lightRgb = bsHslToRgb(h, s, lBest);
      out = bsRgbToHex(lightRgb[0], lightRgb[1], lightRgb[2]);
    }
  }
  if (_bsAccessibleColorCacheSize >= 256) {
    _bsAccessibleColorCache = {};
    _bsAccessibleColorCacheSize = 0;
  }
  _bsAccessibleColorCache[cacheKey] = out;
  _bsAccessibleColorCacheSize++;
  return out;
}

function bsStampCategoryColors(catalog) {
  var cats = (catalog && Array.isArray(catalog.categories)) ? catalog.categories : [];
  for (var i = 0; i < cats.length; i++) {
    if (cats[i] && !bsNormalizeCategoryColor(cats[i].color)) {
      cats[i].color = bsCategoryColor(cats[i], i);
    }
  }
  return catalog;
}

if (typeof window !== 'undefined') {
  window.bsAccessibleCategoryColor = bsAccessibleCategoryColor;
  window.bsIsDarkTheme = bsIsDarkTheme;
}

function bsCategoryColor(category, fallbackIndex) {
  var explicit = bsNormalizeCategoryColor(category && category.color);
  if (explicit) return explicit;
  var idx = (typeof fallbackIndex === 'number' && isFinite(fallbackIndex) && fallbackIndex >= 0)
    ? Math.floor(fallbackIndex) : 0;
  return BS_CATEGORY_COLORS[idx % BS_CATEGORY_COLORS.length];
}

function bsCategoryColorInCatalog(catId, catalog) {
  var cats = (catalog && catalog.categories) || [];
  for (var i = 0; i < cats.length; i++) {
    if (cats[i] && cats[i].id === catId) {
      return bsCategoryColor(cats[i], i);
    }
  }
  return '';
}

function bsNextRotatingCategoryColor(categories) {
  var cats = Array.isArray(categories) ? categories : [];
  var n = BS_CATEGORY_COLORS.length;
  var counts = [];
  for (var k = 0; k < n; k++) counts[k] = 0;
  var lastIdx = -1;
  for (var i = 0; i < cats.length; i++) {
    var col = bsCategoryColor(cats[i], i);
    var pIdx = BS_CATEGORY_COLORS.indexOf(col);
    if (pIdx >= 0) {
      counts[pIdx]++;
      lastIdx = pIdx;
    }
  }
  var minCount = counts[0];
  for (var m = 1; m < n; m++) {
    if (counts[m] < minCount) minCount = counts[m];
  }
  var start = (lastIdx + 1) % n;
  for (var step = 0; step < n; step++) {
    var cand = (start + step) % n;
    if (counts[cand] === minCount) return BS_CATEGORY_COLORS[cand];
  }
  return BS_CATEGORY_COLORS[cats.length % n];
}

function bsSavedCategoryAlgorithm(category) {
  if (category && typeof category.algo === 'string' && category.algo.trim()) {
    return category.algo.trim().toLowerCase();
  }
  var pools = (category && category.pools) || [];
  if (pools.length && pools[0] && typeof pools[0].algo === 'string' && pools[0].algo.trim()) {
    return pools[0].algo.trim().toLowerCase();
  }
  return 'blake256r8';
}

function bsSavedPoolAlgorithm(pool, category) {
  if (category && typeof category.algo === 'string' && category.algo.trim()) {
    return category.algo.trim().toLowerCase();
  }
  return (pool && typeof pool.algo === 'string' && pool.algo.trim().toLowerCase()) || 'blake256r8';
}

function bsPoolAlgorithmLabel(algo) {
  var key = (typeof algo === 'string' && algo.trim().toLowerCase()) || 'blake256r8';
  for (var i = 0; i < BS_POOL_ALGORITHMS.length; i++) {
    if (BS_POOL_ALGORITHMS[i].value === key) return BS_POOL_ALGORITHMS[i].shortLabel;
  }
  return key;
}

function bsPoolAlgorithmFullLabel(algo) {
  var key = (typeof algo === 'string' && algo.trim().toLowerCase()) || 'blake256r8';
  for (var i = 0; i < BS_POOL_ALGORITHMS.length; i++) {
    if (BS_POOL_ALGORITHMS[i].value === key) return BS_POOL_ALGORITHMS[i].label;
  }
  return key;
}

function bsPoolAlgorithmConflictSets(assignments, catalog, edits, options) {
  var allowMixedPrimary = !!(options && options.allowMixedPrimary);
  var pools = Object.create(null);
  var categoriesById = Object.create(null);
  ((catalog && catalog.categories) || []).forEach(function(category) {
    if (category && category.id) categoriesById[category.id] = category;
    (category.pools || []).forEach(function(pool) {
      pools[pool.id] = {pool: pool, category: category};
    });
  });
  var effectiveAlgo = function(poolId) {
    var entry = pools[poolId];
    if (!entry) return '';
    var edit = edits && edits[poolId];
    if (edit) {
      var targetCat = (edit.categoryId && categoriesById[edit.categoryId]) || entry.category;
      return bsSavedPoolAlgorithm(edit, targetCat);
    }
    return bsSavedPoolAlgorithm(entry.pool, entry.category);
  };
  var primariesByAlgo = Object.create(null);
  var primariesByBoard = Object.create(null);
  var failovers = [];
  var failoversByBoard = Object.create(null);
  ['0', '1', '2'].forEach(function(board) {
    var slot = assignments && assignments[board];
    var primary = typeof slot === 'string' ? slot : slot && slot.primary;
    if (!primary || !pools[primary]) return;
    var algo = effectiveAlgo(primary);
    primariesByBoard[board] = algo;
    (primariesByAlgo[algo] || (primariesByAlgo[algo] = [])).push(board);
    var backup = slot && slot.failover;
    if (backup && pools[backup]) {
      var failoverAlgo = effectiveAlgo(backup);
      if (failoverAlgo !== algo) {
        failoversByBoard[board] = algo + '->' + failoverAlgo;
        failovers.push('Board ' + board + ' (' + bsPoolAlgorithmLabel(algo) + ' main, ' + bsPoolAlgorithmLabel(failoverAlgo) + ' failover)');
      }
    }
  });
  var algorithms = Object.keys(primariesByAlgo);
  var mixed = !allowMixedPrimary && algorithms.length > 1;
  return {
    primariesByAlgo: primariesByAlgo,
    primariesByBoard: primariesByBoard,
    algorithms: algorithms,
    mixed: mixed,
    failovers: failovers,
    failoversByBoard: failoversByBoard
  };
}

function bsPoolConflictSetsAreSubset(candidate, existing) {
  var b;
  for (b in candidate.failoversByBoard) {
    if (existing.failoversByBoard[b] !== candidate.failoversByBoard[b]) return false;
  }
  if (candidate.mixed) {
    if (!existing.mixed) return false;
    for (b in candidate.primariesByBoard) {
      var algo = candidate.primariesByBoard[b];
      var sameAsExisting = existing.primariesByBoard[b] === algo;
      var repairedIntoExisting = existing.algorithms.indexOf(algo) >= 0 &&
        candidate.algorithms.length <= existing.algorithms.length;
      if (!sameAsExisting && !repairedIntoExisting) return false;
    }
  }
  return true;
}

function bsPoolAlgorithmConflict(assignments, catalog, edits, options) {
  var sets = bsPoolAlgorithmConflictSets(assignments, catalog, edits, options);
  if (sets.mixed) {
    return 'All assigned boards must mine the same algorithm. ' + sets.algorithms.map(function(algo) {
      var boards = sets.primariesByAlgo[algo];
      return (boards.length === 1 ? 'Board ' : 'Boards ') + boards.join(', ') + ': ' + bsPoolAlgorithmLabel(algo);
    }).join('. ') + '.' + (sets.failovers.length ? ' Incompatible failover: ' + sets.failovers.join('. ') + '.' : '');
  }
  return sets.failovers.length ? 'Failover must use the same algorithm as its main pool. ' + sets.failovers.join('. ') + '.' : '';
}

angular.module('Scripta.controllers', [])


// Main: stores status
.controller('CtrlMain', function($scope,$rootScope,$http,$timeout,$window,$filter) {
  var bsViewDefaults = {miner:'pools', settings:'scripta', dev:'boards'};
  var bsViewAllowed = {miner:['pools','clocks','sgminer'], settings:['scripta','mining','network','wifi'],
    dev:['boards','logs','network','api','firmware']};
  var bsViewLogin = $window.document.body.getAttribute('data-view-session');
  var bsViews = {login:bsViewLogin, minerSession:null, tabs:{}};
  try {
    var savedViews = JSON.parse($window.sessionStorage.getItem('bsViewState') || 'null');
    if (savedViews && savedViews.login === bsViewLogin && savedViews.tabs && typeof savedViews.tabs === 'object') bsViews = savedViews;
  } catch (e) {}
  function bsSaveViews() {
    try { $window.sessionStorage.setItem('bsViewState', JSON.stringify(bsViews)); } catch (e) {}
  }
  $scope.bsViewTab = function(section) {
    var tab = bsViews.tabs[section];
    return bsViewAllowed[section].indexOf(tab) >= 0 ? tab : bsViewDefaults[section];
  };
  $scope.bsRememberViewTab = function(section, tab) {
    if (!bsViewAllowed[section] || bsViewAllowed[section].indexOf(tab) < 0) return;
    bsViews.tabs[section] = tab;
    bsSaveViews();
  };
  $scope.bsObserveMinerSession = function(session) {
    if (typeof session !== 'string' || !session) return;
    if (bsViews.minerSession && bsViews.minerSession !== session) {
      // Settings saves can restart sgminer while the user is still editing
      // clocks or advanced options. Keep the Miner tab in this login.
      var minerTab = $scope.bsViewTab('miner');
      var devTab = $scope.bsViewTab('dev');
      bsViews.tabs = {miner:minerTab};
      if (devTab === 'firmware') bsViews.tabs.dev = devTab;
      $scope.$broadcast('bsViewTabsReset');
    }
    bsViews.minerSession = session;
    bsSaveViews();
  };

  // Settings
  $scope.settings={};
  $scope.settingsMaster=null;
  // Feature checkboxes stay drafts until the server confirms a settings save.
  $scope.settingsFeatures={userAdjustableClocks:false, userAutoFan:false, userDev:false};
  $scope.bsFeatureConfirm={clocksOpen:false, clocksAck:false, clocksAckMixed:false, autoFanOpen:false, autoFanAck:false};
  $scope.userSettingsSaving=false;
  // Pools
  $scope.pools={};
  $scope.options=[];
  // Status
  $scope.status={};
  $scope.bsRestartUi={clock:false, statusProfile:false};
  $scope.status.extra=true; // Request extra data
  $scope.title="Miner interface initialization";
  // Refresh
  $scope.intervalAuto = true; // Automatically adjust interval
  $scope.intervalMax = 20; // Default refresh rate
  // Live graph
  $scope.live=[];
  $scope.settings.liveMax=50;
  $scope.upLast=0;
  $scope.downLast=0;
  // Alerts
  Alertify.log.delay=10000;

  $scope.bsLogout = function() {
    $http.post('f_logout.php', {}).then(function() {
      $window.location.href = 'login.php';
    }, function() {
      Alertify.log.error('Logout failed');
    });
  };

  // Sync settings
  // Note: not possible to remove settings!
  $scope.sync = function(action,data,alert) {
    action = action || 'settings';
    if (action !== 'pass') data = data || 'load';
    var loading = action !== 'pass' && data === 'load';
    var request = loading
      ? $http.get('f_settings.php?'+encodeURIComponent(action)+'='+encodeURIComponent(angular.toJson('load')))
      : $http.post('f_settings.php', encodeURIComponent(action) + '=' + encodeURIComponent(angular.toJson(data)), {
          headers: {'Content-Type': 'application/x-www-form-urlencoded'}
        });
    request.success(function(d){
      if(d && d.info){
        angular.forEach(d.info, function(v,k) {Alertify.log.create(v.type, v.text);});
      }
      if(action=='settings'){
        if (!bsSettingsResponseApplied(d)) return;
        $scope.settings=angular.copy(d['data']);
        if ($scope.settings) {
          if ($scope.settings.liveMax === undefined) {
            $scope.settings.liveMax = 50;
          }
          if ($scope.settings.userCharts === undefined) {
            $scope.settings.userCharts = true;
          }
          if ($scope.settings.userChartsSaveTo === undefined) {
            $scope.settings.userChartsSaveTo = 'RAM';
          }
          if ($scope.settings.userPersistPoolHistory === undefined) {
            $scope.settings.userPersistPoolHistory = false;
          }
          if ($scope.settings.userPersistFailoverHistory === undefined) {
            $scope.settings.userPersistFailoverHistory = false;
          }
          if ($scope.settings.userPersistClockHistory === undefined) {
            $scope.settings.userPersistClockHistory = false;
          }
          if ($scope.settings.userAdjustableClocks === undefined) {
            $scope.settings.userAdjustableClocks = false;
          }
          if ($scope.settings.userAutoFan === undefined) {
            $scope.settings.userAutoFan = false;
          }
          if ($scope.settings.userAutoFanMin === undefined) {
            $scope.settings.userAutoFanMin = 40;
          }
          if ($scope.settings.userAutoFanTarget === undefined) {
            $scope.settings.userAutoFanTarget = 36;
          }
          if ($scope.settings.userAutoFanFull === undefined) {
            $scope.settings.userAutoFanFull = 50;
          }
          if ($scope.settings.userAutoFanMidTemp === undefined) {
            $scope.settings.userAutoFanMidTemp = bsDefaultAutoFanMidTemp($scope.settings);
          }
          if ($scope.settings.userAutoFanMidFan === undefined) {
            $scope.settings.userAutoFanMidFan = bsDefaultAutoFanMidFan($scope.settings);
          }
          if ($scope.settings.userAutoFanEmergency === undefined) {
            $scope.settings.userAutoFanEmergency = 60;
          }
          if ($scope.settings.userDev === undefined) {
            $scope.settings.userDev = false;
          }
          if ($scope.settings.userDevLogTarget === undefined) {
            $scope.settings.userDevLogTarget = 'RAM';
          }
        }
        $rootScope.settings = $scope.settings;
        bsSaveUserSettingsBaseline();
        if (d.fanRequest) {
          bsFanSavedRequest = {revision:d.fanRequest, deadline:Date.now() + 60000};
          $scope.tick(true);
        }
      }
      else if(action=='pools'){
        $scope.pools=d['data'];
      }
      else if(action=='options'){
        var optionsSaveFailed = !loading && d && angular.isArray(d.info) &&
          d.info.some(function(v) { return v && v.type === 'error'; });
        if (d && angular.isArray(d.data)) {
          $scope.options = d['data'];
        } else if (!optionsSaveFailed) {
          $scope.options = [];
        }
        if (!optionsSaveFailed) {
          $scope.$broadcast('bsOptionsLoaded');
        }
      }
      else if(action=='timezone'){
        $scope.settings.date=d.data.date;
      }
    });
    if (request && typeof request.error === 'function') {
      request.error(function(d, status) {
        if (status === 401) {
          $window.location.href = 'login.php';
          return;
        }
        if (action == 'options' && !loading && d && angular.isArray(d.data)) {
          $scope.options = d['data'];
        }
        if (d && angular.isArray(d.info) && d.info.length) {
          angular.forEach(d.info, function(v) {
            if (v && v.text) Alertify.log.create(v.type || 'error', v.text);
          });
        } else if (d && d.error) {
          Alertify.log.create('error', d.error);
        } else if (!loading) {
          Alertify.log.create('error', 'Failed to save ' + action + (status ? ' (HTTP ' + status + ')' : ''));
        }
      });
    }
    return request;
  }
  $scope.syncDelay = function(ms,action,data,alert) {
    action = action || 'settings';
    data = data || false;
    ms = ms || 1000;
    var syncNow = function(){
      $scope.sync(action,data,alert);
    }
    return $timeout(syncNow, ms);
  }

  function bsUserSettingsInt(value, fallback) {
    if (value === undefined || value === null || value === '') return '';
    var n = parseInt(value, 10);
    return isNaN(n) ? fallback : n;
  }

  function bsUserSettingsBool(value) {
    return !!value;
  }

  function bsFanSettingInt(value, fallback) {
    var n = parseInt(value, 10);
    return isNaN(n) ? fallback : n;
  }

  function bsDefaultAutoFanMidTemp(settings) {
    settings = settings || {};
    var target = bsFanSettingInt(settings.userAutoFanTarget, 36);
    var full = bsFanSettingInt(settings.userAutoFanFull, 50);
    return Math.round(target + ((full - target) / 2));
  }

  function bsDefaultAutoFanMidFan(settings) {
    settings = settings || {};
    var min = bsFanSettingInt(settings.userAutoFanMin, 40);
    return Math.max(min, 75);
  }

  function bsUserSettingsSnapshot(settings) {
    settings = settings || {};
    return {
      liveMax: bsUserSettingsInt(settings.liveMax, 50),
      userTimezone: settings.userTimezone || '',
      userAdjustableClocks: bsUserSettingsBool(settings.userAdjustableClocks),
      userAutoFan: bsUserSettingsBool(settings.userAutoFan),
      userDev: bsUserSettingsBool(settings.userDev),
      userDevLogTarget: settings.userDevLogTarget || 'RAM',
      userNetworkLogTarget: settings.userNetworkLogTarget || 'RAM',
      userSystemLogTarget: settings.userSystemLogTarget || 'RAM',
      userCoolingLogTarget: settings.userCoolingLogTarget || 'RAM',
      userWebErrorLogTarget: settings.userWebErrorLogTarget || 'RAM',
      userChartsSaveTo: settings.userChartsSaveTo || 'RAM',
      userPersistPoolHistory: bsUserSettingsBool(settings.userPersistPoolHistory),
      userPersistFailoverHistory: bsUserSettingsBool(settings.userPersistFailoverHistory),
      userPersistClockHistory: bsUserSettingsBool(settings.userPersistClockHistory)
    };
  }

  function bsSettingsResponseApplied(data) {
    return !!(data && data.data && typeof data.data === 'object' && data.settingsSaved !== false);
  }

  function bsUserSettingsForSave() {
    var settings = angular.copy($scope.settings);
    angular.forEach($scope.settingsFeatures, function(value, key) {
      settings[key] = value;
    });
    return settings;
  }

  function bsSaveUserSettingsBaseline() {
    $scope.settingsMaster = angular.copy(bsUserSettingsSnapshot($scope.settings));
    angular.forEach($scope.settingsFeatures, function(value, key) {
      $scope.settingsFeatures[key] = $scope.settingsMaster[key];
    });
    if ($scope.bsFeatureConfirm) {
      $scope.bsFeatureConfirm.clocksOpen = false;
      $scope.bsFeatureConfirm.clocksAck = false;
      $scope.bsFeatureConfirm.clocksAckMixed = false;
      $scope.bsFeatureConfirm.autoFanOpen = false;
      $scope.bsFeatureConfirm.autoFanAck = false;
    }
  }

  function bsSaveUserSettingsBaselineField(field) {
    var snap = bsUserSettingsSnapshot($scope.settings);
    if (!$scope.settingsMaster) {
      $scope.settingsMaster = angular.copy(snap);
    } else if (snap.hasOwnProperty(field)) {
      $scope.settingsMaster[field] = snap[field];
    }
    if ($scope.settingsFeatures && $scope.settingsFeatures.hasOwnProperty(field)) {
      $scope.settingsFeatures[field] = snap[field];
    }
    if ($scope.bsFeatureConfirm) {
      if (field === 'userAdjustableClocks') {
        $scope.bsFeatureConfirm.clocksOpen = false;
        $scope.bsFeatureConfirm.clocksAck = false;
        $scope.bsFeatureConfirm.clocksAckMixed = false;
      } else if (field === 'userAutoFan') {
        $scope.bsFeatureConfirm.autoFanOpen = false;
        $scope.bsFeatureConfirm.autoFanAck = false;
      }
    }
  }

  $scope.bsUserSettingsDirty = function() {
    if (!$scope.settingsMaster || !$scope.settings) return false;
    return !angular.equals(bsUserSettingsSnapshot(bsUserSettingsForSave()), $scope.settingsMaster);
  };

  function bsMarkUserSettingsFormsPristine() {
    $timeout(function() {
      if ($scope.formUser) {
        if ($scope.formUser.$setPristine) $scope.formUser.$setPristine();
        if ($scope.formUser.$setUntouched) $scope.formUser.$setUntouched();
      }
      if ($scope.formUser2) {
        if ($scope.formUser2.$setPristine) $scope.formUser2.$setPristine();
        if ($scope.formUser2.$setUntouched) $scope.formUser2.$setUntouched();
      }
    }, 50);
  }

  $scope.bsFeatureConfirmPending = function() {
    return !!($scope.bsFeatureConfirm && ($scope.bsFeatureConfirm.clocksOpen || $scope.bsFeatureConfirm.autoFanOpen));
  };

  $scope.adjustableClocksToggleChanged = function() {
    if (!$scope.settings) return;
    var enabled = !!$scope.settings.userAdjustableClocks;
    var requested = $scope.settingsFeatures.userAdjustableClocks;
    $scope.bsFeatureConfirm.clocksAck = false;
    $scope.bsFeatureConfirm.clocksAckMixed = false;
    $scope.bsFeatureConfirm.clocksOpen = requested !== enabled &&
      (requested || $scope.bsSettingsCurrentFirmwareLabel() !== 'Stock');
  };

  $scope.confirmAdjustableClocksToggle = function() {
    if (!$scope.bsFeatureConfirm.clocksOpen || !$scope.bsFeatureConfirm.clocksAck) return;
    $scope.bsFeatureConfirm.clocksAckMixed = $scope.bsSettingsMixedAssignmentsActive();
    $scope.bsFeatureConfirm.clocksOpen = false;
  };

  $scope.cancelAdjustableClocksToggle = function() {
    if ($scope.bsFeatureConfirm) {
      $scope.bsFeatureConfirm.clocksOpen = false;
      $scope.bsFeatureConfirm.clocksAck = false;
      $scope.bsFeatureConfirm.clocksAckMixed = false;
    }
    $scope.settingsFeatures.userAdjustableClocks = !!$scope.settings.userAdjustableClocks;
  };

  $scope.settingsFirmware = {checking: false, message: '', error: '', overlay: false, phaseTitle: '', selectedVariant: 'v2'};
  $scope.devFirmware = {status: null, verifying: false, reverting: false, flashingCustom: false, jobRunning: false, flashRuntimeLabel: '~164s', selectedVariant: ''};
  $scope.bsMixedAlgorithmsAllowed = function() {
    var fw = $scope.devFirmware && $scope.devFirmware.status;
    if (fw && typeof fw.mixed_algorithms_supported === 'boolean') return fw.mixed_algorithms_supported;
    if ($scope.status && typeof $scope.status.mixedAlgorithmsAllowed === 'boolean') return $scope.status.mixedAlgorithmsAllowed;
    if ($scope.savedPools && typeof $scope.savedPools.mixed_algorithms_allowed === 'boolean') return $scope.savedPools.mixed_algorithms_allowed;
    return false;
  };
  $scope.bsSettingsCurrentFirmwareLabel = function() {
    var devFw = $scope.devFirmware && $scope.devFirmware.status;
    var stFw = $scope.status && $scope.status.firmware;
    var variant = devFw ? devFw.active_variant : stFw && stFw.variant;
    var identity = devFw ? devFw.last_identity && devFw.last_identity.identity : stFw && stFw.identity;
    var isDev = devFw ? devFw.is_dev : stFw && stFw.is_dev;
    if (variant === 'unknown') return 'Unverified';
    if (variant === 'v2-dev' || isDev) return 'V2 (dev)';
    if (variant === 'v2' || (!variant && identity === 'CUSTOM V2')) return 'V2';
    if (variant === 'v1' || (!variant && identity === 'CUSTOM V1')) return 'V1';
    if (variant === 'stock' || (!variant && identity === 'STOCK')) return 'Stock';
    return 'Unverified';
  };
  $scope.bsSettingsFirmwareCustomActive = function() {
    var devFw = $scope.devFirmware && $scope.devFirmware.status;
    if (devFw && typeof devFw.clocks_supported === 'boolean') return devFw.clocks_supported;
    var stFw = $scope.status && $scope.status.firmware;
    if (stFw && typeof stFw.clocks_supported === 'boolean') return stFw.clocks_supported;
    return false;
  };
  $scope.bsSettingsMixedAssignmentsActive = function() {
    var devFw = $scope.devFirmware && $scope.devFirmware.status;
    if (devFw && typeof devFw.mixed_assignments_active === 'boolean') return devFw.mixed_assignments_active;
    var stFw = $scope.status && $scope.status.firmware;
    if (stFw && typeof stFw.mixed_assignments_active === 'boolean') return stFw.mixed_assignments_active;
    return false;
  };
  function bsFirmwareOpForVariant(variant) {
    if (variant === 'v2') return 'flash-custom-v2';
    return 'flash-custom';
  }
  function bsFirmwareVariantLabel(variant) {
    if (variant === 'v2') return 'Custom V2 (Adjustable Clocks + Per Board Algo)';
    return 'Custom V1 (Adjustable Clocks)';
  }
  $scope.bsFirmwareOpForVariant = bsFirmwareOpForVariant;
  $scope.bsFirmwareVariantLabel = bsFirmwareVariantLabel;
  $scope.bsSaveUserSettingsBaselineField = bsSaveUserSettingsBaselineField;
  $scope.devFirmwareRuntime = function(op) {
    var f = $scope.devFirmware || {}, p = $scope.devFwProgress || {};
    var runtimes = f.status && f.status.flash_runtimes;
    var sample = p.op === op && p.runtime ? p.runtime : (runtimes && runtimes[op]);
    if (sample && Number(sample.seconds) >= 1 && Number(sample.seconds) <= 3600) return sample;
    return {seconds: op === 'verify' ? 45 : 164, measured: false};
  };
  $scope.devFirmwareRuntimeLabel = function(op) {
    return '~' + Math.round($scope.devFirmwareRuntime(op).seconds) + 's';
  };
  $scope.devFirmwareTimingText = function() {
    var p = $scope.devFwProgress || {};
    if (!p.op) return '';
    var sample = $scope.devFirmwareRuntime(p.op);
    var text = 'Estimated total: ' + $scope.devFirmwareRuntimeLabel(p.op);
    text += sample.measured ? ' (last successful run on this miner).' : ' (baseline; actual time varies).';
    if (p.elapsed > sample.seconds) text += ' Estimate exceeded; waiting for completion.';
    return text;
  };
  $scope.bsFirmwareResultActions = {reload: false};
  $scope.devFwProgress = {text: '', startMs: 0, elapsed: 0, cancelable: false};
  var bsSettingsFirmwareTimer = null;
  var bsFirmwarePollTimer = null;
  var bsFirmwareScrollTimer = null;
  var bsFirmwareJobDone = null;
  var bsFirmwareJobFail = null;
  var bsFirmwareJobId = '';
  var bsFirmwareJobOp = '';
  var bsFirmwarePollGen = 0;
  var bsFirmwareMissingPolls = 0;
  var bsFirmwareApplyPendingPolls = 0;
  $scope.devFwDfuBusy = function () {
    var f = $scope.devFirmware || {};
    return !!(f.verifying || f.reverting || f.flashingCustom || f.jobRunning);
  };
  $scope.devFwBusy = function () {
    var sf = $scope.settingsFirmware || {};
    return !!($scope.devFwDfuBusy() || sf.checking);
  };
  $scope.bsFirmwareRequestReloadAfterResult = function() {
    if (!$scope.bsFirmwareResultActions) {
      $scope.bsFirmwareResultActions = {reload: false};
    }
    $scope.bsFirmwareResultActions.reload = true;
  };
  $scope.bsFirmwareClearReloadAfterResult = function() {
    if (!$scope.bsFirmwareResultActions) {
      $scope.bsFirmwareResultActions = {reload: false};
      return;
    }
    $scope.bsFirmwareResultActions.reload = false;
  };
  $scope.bsFirmwareShouldReloadAfterResult = function(result) {
    return !!($scope.bsFirmwareResultActions &&
      $scope.bsFirmwareResultActions.reload &&
      result && result.ok &&
      !result.clocks_enable_failed &&
      (result.op === 'revert' || result.op === 'flash-custom' ||
       result.op === 'flash-custom-v2'));
  };
  $scope.settingsFirmwareBusy = function() {
    var sf = $scope.settingsFirmware || {};
    var dfuBusy = (typeof $scope.devFwDfuBusy === 'function') ? $scope.devFwDfuBusy() : false;
    return !!($scope.userSettingsSaving || sf.checking || dfuBusy);
  };
  $scope.settingsFirmwareProgressTitle = function() {
    var sf = $scope.settingsFirmware || {};
    if (sf.overlay && sf.phaseTitle) return sf.phaseTitle;
    var f = $scope.devFirmware || {};
    if (sf.checking) return 'Checking Bridge Chip';
    if ($scope.devFwProgress && $scope.devFwProgress.phaseTitle) return $scope.devFwProgress.phaseTitle;
    if (f.verifying) return 'DFU verify in progress';
    if (f.flashingCustom) return 'DFU flash in progress';
    if (f.reverting) return 'DFU flash in progress';
    return 'Firmware operation in progress';
  };
  function bsFormatFirmwareProgress(raw) {
    if (typeof raw !== 'string' || !raw) return raw || '';
    var lines = raw.split(/\r?\n/);
    var out = [];
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      var trimmed = line.trim();
      if (!trimmed) {
        if (out.length && out[out.length - 1] !== '') out.push('');
        continue;
      }
      if (/^Miner restart deferred to the guarded firmware wrapper\.?$/i.test(trimmed)) {
        continue;
      }
      var flashOk = /^FLASH OK \+ VERIFIED:\s*flash contents match the target \(md5 ([0-9a-f]+)\)\.?$/i.exec(trimmed);
      if (flashOk) {
        out.push('Firmware verified (MD5 ' + flashOk[1] + ').');
        continue;
      }
      var verifyOk = /^VERIFY READ OK:\s*chip md5 ([0-9a-f]+)$/i.exec(trimmed);
      if (verifyOk) {
        out.push('Chip read verified (MD5 ' + verifyOk[1] + ').');
        continue;
      }
      if (/^Normal mode:\s*True$/i.test(trimmed)) {
        out.push('  Normal mode ready.');
        continue;
      }
      if (/^Normal mode:\s*False$/i.test(trimmed)) {
        out.push('  Waiting for normal mode...');
        continue;
      }
      if (/^explicit restart requested(?:\s*\(locked\))?$/i.test(trimmed)) {
        out.push('Restarting miner...');
        continue;
      }
      var startMatch = /^starting sgminer with runtime config:\s*(\{.*\})$/i.exec(trimmed);
      if (startMatch) {
        var summary = '  Starting sgminer...';
        try {
          var cfg = JSON.parse(startMatch[1]);
          var assigned = Number(cfg.boards_assigned) || 0;
          var idle = Number(cfg.boards_idle) || 0;
          var pools = Number(cfg.runtime_pool_count || cfg.unique_pools) || 0;
          var parts = [];
          if (assigned > 0) parts.push(assigned + ' active ' + (assigned === 1 ? 'board' : 'boards'));
          if (idle > 0) parts.push(idle + ' idle');
          if (pools > 0) parts.push(pools + ' ' + (pools === 1 ? 'pool' : 'pools'));
          if (parts.length) summary = '  Starting sgminer (' + parts.join(', ') + ')...';
        } catch (e) {}
        out.push(summary);
        continue;
      }
      if (/^no boards assigned to any pool/i.test(trimmed)) {
        out.push('  All boards are idle — miner left stopped.');
        continue;
      }
      var apiOk = /^sgminer started OK \(api ready on port \d+ after (\d+s)\)$/i.exec(trimmed);
      if (apiOk) {
        out.push('  Miner is running (ready in ' + apiOk[1] + ').');
        continue;
      }
      if (/^sgminer started OK/i.test(trimmed)) {
        out.push('  Miner is running.');
        continue;
      }
      out.push(line);
    }
    return out.join('\n');
  }
  $scope.bsFormatFirmwareProgress = bsFormatFirmwareProgress;
  $scope.bsFwOverlay = {title: '', elapsed: 0, timing: '', abortText: '', text: ''};
  $scope.settingsFirmwareProgressText = function() {
    var p = $scope.devFwProgress || {};
    var sf = $scope.settingsFirmware || {};
    return bsFormatFirmwareProgress(p.text || sf.message || 'starting...');
  };
  function bsHtmlEscape(text) {
    return String(text || '').replace(/[&<>"']/g, function(c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }
  $scope.bsHtmlEscape = bsHtmlEscape;
  function bsFirmwareTerminalScrollBottom() {
    if (bsFirmwareScrollTimer) $timeout.cancel(bsFirmwareScrollTimer);
    bsFirmwareScrollTimer = $timeout(function() {
      bsFirmwareScrollTimer = null;
      var el = document.querySelector('.bs-modal-overlay .bs-fw-terminal-live .bs-fw-terminal-body') ||
        document.querySelector('.bs-modal-overlay .bs-fw-terminal-body');
      if (el) el.scrollTop = el.scrollHeight;
    }, 0, false);
  }
  function bsSettingsFirmwareOverlayUpdate() {
    var sf = $scope.settingsFirmware || {};
    if (!sf.overlay) return;
    var elapsed = ($scope.devFwProgress && $scope.devFwProgress.elapsed) ? $scope.devFwProgress.elapsed : 0;
    var title = $scope.settingsFirmwareProgressTitle();
    var text = $scope.settingsFirmwareProgressText();
    var progress = $scope.devFwProgress || {};
    var abortText = progress.abortError || (progress.abortRequested || progress.abortPending
      ? 'Canceling read. Waiting for the bridge and miner to recover.' : '');
    $scope.bsFwOverlay.title = title;
    $scope.bsFwOverlay.elapsed = elapsed;
    $scope.bsFwOverlay.timing = $scope.devFirmwareTimingText();
    $scope.bsFwOverlay.abortText = abortText;
    $scope.bsFwOverlay.text = text;
    $scope.bsConfirmTitle = title;
    $scope.bsConfirmBoxClass = 'bs-modal-warn bs-modal-firmware-progress';
    $scope.bsConfirmTitleClass = '';
    var canAbort = !!(progress.cancelable && !progress.abortPending && !progress.abortRequested);
    $scope.bsConfirmShowCancel = canAbort;
    $scope.bsConfirmShowOk = false;
    $scope.bsConfirmLockBackdrop = true;
    $scope._bsConfirmOnYes = null;
    $scope._bsConfirmOnNo = canAbort ? $scope.devFirmwareAbort : null;
    $scope.bsConfirmNoLabel = canAbort ? 'Abort Read' : 'Cancel';
    $scope.bsConfirmMsg =
      '<div class="bs-fw-terminal">' +
      '<div class="bs-fw-terminal-head"><span class="bs-fw-spinner" aria-hidden="true"></span> ' +
      bsHtmlEscape(title) + ' — ' + elapsed + 's elapsed · mining may pause, do not power off</div>' +
      ($scope.devFirmwareTimingText() ? '<div class="bs-fw-terminal-timing">' + bsHtmlEscape($scope.devFirmwareTimingText()) + '</div>' : '') +
      (abortText ? '<div class="bs-fw-terminal-timing" role="status">' + bsHtmlEscape(abortText) + '</div>' : '') +
      '<pre class="bs-fw-terminal-body">' + bsHtmlEscape(text) + '</pre>' +
      '</div>' +
      '<div class="bs-fw-power-warning">DO NOT POWER OFF</div>';
    $scope.bsConfirmShow = true;
    bsFirmwareTerminalScrollBottom();
  }
  function bsSettingsFirmwareOverlayTick() {
    var sf = $scope.settingsFirmware || {};
    if (!sf.overlay) return;
    if ($scope.devFwProgress && $scope.devFwProgress.startMs) {
      $scope.devFwProgress.elapsed = Math.round((Date.now() - $scope.devFwProgress.startMs) / 1000);
    }
    bsSettingsFirmwareOverlayUpdate();
    bsSettingsFirmwareTimer = $timeout(bsSettingsFirmwareOverlayTick, 1000);
  }
  function bsSettingsFirmwareOverlayOpen(message) {
    $scope.settingsFirmware.overlay = true;
    bsSettingsFirmwareOverlayUpdate();
    if (bsSettingsFirmwareTimer) $timeout.cancel(bsSettingsFirmwareTimer);
    bsSettingsFirmwareTimer = $timeout(bsSettingsFirmwareOverlayTick, 1000);
  }
  function bsSettingsFirmwareOverlayClose() {
    if (bsSettingsFirmwareTimer) {
      $timeout.cancel(bsSettingsFirmwareTimer);
      bsSettingsFirmwareTimer = null;
    }
    if (bsFirmwareScrollTimer) {
      $timeout.cancel(bsFirmwareScrollTimer);
      bsFirmwareScrollTimer = null;
    }
    if ($scope.settingsFirmware) {
      $scope.settingsFirmware.overlay = false;
      $scope.settingsFirmware.checking = false;
      $scope.settingsFirmware.phaseTitle = '';
    }
    if ($scope.bsFwOverlay) {
      $scope.bsFwOverlay.title = '';
      $scope.bsFwOverlay.elapsed = 0;
      $scope.bsFwOverlay.timing = '';
      $scope.bsFwOverlay.abortText = '';
      $scope.bsFwOverlay.text = '';
    }
    $scope.bsConfirmShow = false;
    $scope.bsConfirmLockBackdrop = false;
    $scope.bsConfirmBoxClass = '';
    $scope.bsConfirmTitleClass = '';
    $scope.bsConfirmTitle = '';
    $scope.bsConfirmMsg = '';
    $scope.bsConfirmShowCancel = true;
    $scope.bsConfirmShowOk = true;
    $scope.bsConfirmNoLabel = '';
    $scope._bsConfirmOnYes = null;
    $scope._bsConfirmOnNo = null;
  }
  function bsSettingsFirmwareStart(message, checking, title) {
    $scope.settingsFirmware.error = '';
    $scope.settingsFirmware.message = message || '';
    $scope.settingsFirmware.phaseTitle = title || '';
    $scope.settingsFirmware.checking = !!checking;
    $scope.devFwProgress = {text: message || '', startMs: Date.now(), elapsed: 0, cancelable: false};
    bsSettingsFirmwareOverlayOpen(message);
  }
  function bsSettingsFirmwareStop() {
    if ($scope.settingsFirmware) $scope.settingsFirmware.checking = false;
  }
  function bsSettingsFirmwareError(message, title) {
    $scope.settingsFirmware.error = message || 'Firmware check failed';
    bsSettingsFirmwareOverlayClose();
    $scope.bsAlert('<p>' + bsHtmlEscape($scope.settingsFirmware.error) + '</p>', {
      title: title,
      boxClass: 'bs-modal-warn',
      yesLabel: 'OK'
    });
    Alertify.log.create('error', $scope.settingsFirmware.error);
  }
  function bsSettingsFirmwareFail(message) {
    $scope.devFirmware.verifying = false;
    $scope.devFirmware.flashingCustom = false;
    $scope.settingsFeatures.userAdjustableClocks = false;
    bsSettingsFirmwareError(message, 'Adjustable Clocks Not Enabled');
  }
  function bsSettingsFirmwareUpdateStatus(d) {
    if (!$scope.devFirmware) $scope.devFirmware = {};
    if (d && d.ok) {
      $scope.devFirmware.status = d;
      $scope.devFirmware.flashRuntimeLabel = d.flash_runtime_label || $scope.devFirmware.flashRuntimeLabel || '~164s';
      $scope.devFirmware.statusError = d.apply_pending
        ? 'Host settings finalization is still busy; refresh Firmware status shortly.' : '';
    }
  }
  function bsSaveAdjustableClockSettingOn(message) {
    bsSettingsFirmwareStop();
    $scope.settingsFeatures.userAdjustableClocks = true;
    $scope.settingsFirmware.phaseTitle = 'Saving Settings';
    $scope.settingsFirmware.message = 'Firmware ready; saving settings...';
    bsSettingsFirmwareOverlayUpdate();
    $scope.userSettingsSaving = true;
    var req = $scope.sync('settings', bsUserSettingsForSave(), 1);
    if (req && req.success) {
      req.success(function(d) {
        $scope.userSettingsSaving = false;
        bsSettingsFirmwareOverlayClose();
        if (!bsSettingsResponseApplied(d)) return;
        bsMarkUserSettingsFormsPristine();
        if (message && $scope.settings.userAdjustableClocks) Alertify.log.create('success', message);
      });
      req.error(function() {
        $scope.userSettingsSaving = false;
        bsSettingsFirmwareOverlayClose();
      });
    }
  }
  function bsWaitForCustomFirmwareThenSave(message, attemptsLeft) {
    attemptsLeft = (attemptsLeft === undefined) ? 4 : attemptsLeft;
    $scope.settingsFirmware.phaseTitle = 'Checking Bridge Chip';
    $scope.settingsFirmware.message = 'Confirming adjustable-clock firmware is active...';
    if (!$scope.settingsFirmware.overlay) {
      bsSettingsFirmwareOverlayOpen($scope.settingsFirmware.message);
    } else {
      bsSettingsFirmwareOverlayUpdate();
    }
    $http.get('f_dev.php?action=firmware_status').success(function(d) {
      bsSettingsFirmwareUpdateStatus(d);
      if (d && d.ok && (d.clocks_supported === true || d.custom_active === true)) {
        bsSaveAdjustableClockSettingOn(message);
        return;
      }
      if (attemptsLeft > 0) {
        $timeout(function() {
          bsWaitForCustomFirmwareThenSave(message, attemptsLeft - 1);
        }, 1000);
        return;
      }
      bsSettingsFirmwareFail('Firmware flash finished, but adjustable-clock firmware was not confirmed active');
    }).error(function() {
      if (attemptsLeft > 0) {
        $timeout(function() {
          bsWaitForCustomFirmwareThenSave(message, attemptsLeft - 1);
        }, 1000);
        return;
      }
      bsSettingsFirmwareFail('firmware status request failed after flash');
    });
  }
  function bsSaveSettingsPlain() {
    $scope.userSettingsSaving = true;
    var req = $scope.sync('settings', bsUserSettingsForSave(), 1);
    if (req && req.success) {
      req.success(function(d) {
        $scope.userSettingsSaving = false;
        if (!bsSettingsResponseApplied(d)) return;
        bsMarkUserSettingsFormsPristine();
      });
      req.error(function() { $scope.userSettingsSaving = false; });
    }
  }
  function bsFirmwareTitleFor(op, phase) {
    if (phase === 'recovery-required') return 'Bridge Recovery Required';
    if (phase === 'restart') return 'Restarting Miner';
    if (op === 'verify') return 'Reading Bridge Chip';
    if (op === 'flash-custom') {
      return phase === 'starting' ? 'Starting Custom V1 Flash' : 'Flashing Custom V1 Firmware';
    }
    if (op === 'flash-custom-v2') {
      return phase === 'starting' ? 'Starting Custom V2 Flash' : 'Flashing Custom V2 Firmware';
    }
    if (op === 'revert') {
      return phase === 'starting' ? 'Starting Stock Firmware Flash' : 'Flashing Stock Firmware';
    }
    return 'Firmware Operation';
  }
  function bsFirmwareSetBusy(op, running) {
    if (!$scope.devFirmware) $scope.devFirmware = {};
    $scope.devFirmware.jobRunning = !!running;
    $scope.devFirmware.jobOp = running ? op : '';
    $scope.devFirmware.verifying = !!(running && op === 'verify');
    $scope.devFirmware.flashingCustom = !!(running && (op === 'flash-custom' || op === 'flash-custom-v2'));
    $scope.devFirmware.reverting = !!(running && op === 'revert');
  }
  function bsFirmwareFinishJob(d) {
    var result = d && d.result ? d.result : null;
    var expectedJobId = bsFirmwareJobId;
    var expectedOp = bsFirmwareJobOp;
    var matchesJob = true;
    if (expectedJobId && result && result.job_id && result.job_id !== expectedJobId) {
      matchesJob = false;
    } else if (expectedOp && result && result.op && result.op !== expectedOp) {
      matchesJob = false;
    }
    var cb = matchesJob ? ((result && result.ok) ? bsFirmwareJobDone : bsFirmwareJobFail) : null;
    var reloadAfterResult = matchesJob && $scope.bsFirmwareShouldReloadAfterResult(result);
    bsFirmwarePollGen += 1;
    bsFirmwareMissingPolls = 0;
    bsFirmwareApplyPendingPolls = 0;
    if (bsFirmwarePollTimer) {
      $timeout.cancel(bsFirmwarePollTimer);
      bsFirmwarePollTimer = null;
    }
    if (bsSettingsFirmwareTimer) {
      $timeout.cancel(bsSettingsFirmwareTimer);
      bsSettingsFirmwareTimer = null;
    }
    if (bsFirmwareScrollTimer) {
      $timeout.cancel(bsFirmwareScrollTimer);
      bsFirmwareScrollTimer = null;
    }
    bsSettingsFirmwareOverlayClose();
    bsFirmwareJobDone = null;
    bsFirmwareJobFail = null;
    bsFirmwareJobId = '';
    bsFirmwareJobOp = '';
    bsFirmwareSetBusy((result && result.op) || (d && d.op) || '', false);
    try {
      if (cb) {
        cb(d);
      } else if (result) {
        bsSettingsFirmwareOverlayClose();
        var passiveOp = result.op || (d && d.op) || '';
        var isCustomFlashOp = (passiveOp === 'flash-custom' || passiveOp === 'flash-custom-v2');
        var isNonCustomVerify = (passiveOp === 'verify' && result.identity &&
            ((result.identity + '').toUpperCase().indexOf('CUSTOM') === -1));
        if (result.ok && result.clocks_enable_failed) {
          var warnMsg = result.message || 'Firmware installed, but Adjustable Clocks could not be enabled automatically and remains OFF.';
          if ($scope.settings) $scope.settings.userAdjustableClocks = false;
          if ($scope.settingsFeatures) $scope.settingsFeatures.userAdjustableClocks = false;
          bsSaveUserSettingsBaselineField('userAdjustableClocks');
          if ($scope.devFirmware) $scope.devFirmware.enableError = warnMsg;
          if (typeof $scope.devFirmwareStatus === 'function') $scope.devFirmwareStatus();
          else $http.get('f_dev.php?action=firmware_status').success(bsSettingsFirmwareUpdateStatus);
          if (typeof Alertify !== 'undefined' && Alertify.log && typeof Alertify.log.create === 'function') {
            Alertify.log.create('warning', warnMsg);
          }
        } else {
          if (result.ok && (result.clocks_enabled || isCustomFlashOp)) {
            if ($scope.settings) $scope.settings.userAdjustableClocks = true;
            if ($scope.settingsFeatures) $scope.settingsFeatures.userAdjustableClocks = true;
            bsSaveUserSettingsBaselineField('userAdjustableClocks');
          } else if (result.ok && (result.clocks_disabled || passiveOp === 'revert' || isNonCustomVerify)) {
            if ($scope.settings) $scope.settings.userAdjustableClocks = false;
            if ($scope.settingsFeatures) $scope.settingsFeatures.userAdjustableClocks = false;
            bsSaveUserSettingsBaselineField('userAdjustableClocks');
          } else if (!result.ok && !result.apply_pending && !result.no_state_change && (result.cap_cleared || result.cap_clear_failed ||
              passiveOp === 'revert' || isCustomFlashOp ||
              (passiveOp === 'verify' && result.cap_synced && isNonCustomVerify))) {
            if ($scope.settings) $scope.settings.userAdjustableClocks = false;
            if ($scope.settingsFeatures) $scope.settingsFeatures.userAdjustableClocks = false;
            bsSaveUserSettingsBaselineField('userAdjustableClocks');
          }
          if (typeof $scope.devFirmwareStatus === 'function') $scope.devFirmwareStatus();
          else $http.get('f_dev.php?action=firmware_status').success(bsSettingsFirmwareUpdateStatus);
          if (!result.ok && typeof Alertify !== 'undefined' && Alertify.log && typeof Alertify.log.create === 'function') {
            Alertify.log.create('error', result.message || 'firmware operation failed');
          }
        }
      }
    } finally {
      if (reloadAfterResult) {
        $scope.bsFirmwareClearReloadAfterResult();
        $timeout(function() {
          $window.location.reload(true);
        }, 800);
      } else if (result) {
        $scope.bsFirmwareClearReloadAfterResult();
      }
    }
  }
  function bsFirmwarePollJob(gen) {
    if (gen === undefined) gen = bsFirmwarePollGen;
    $http.get('f_dev.php?action=firmware_progress').success(function(d) {
      if (gen !== bsFirmwarePollGen) return;
      if (!(d && d.ok)) {
        bsFirmwarePollTimer = $timeout(function() { bsFirmwarePollJob(gen); }, 1500);
        return;
      }
      if (!$scope.devFwProgress) $scope.devFwProgress = {};
      if (!d.running && !d.result) {
        bsFirmwareMissingPolls += 1;
        if (bsFirmwareMissingPolls < 5) {
          bsFirmwarePollTimer = $timeout(function() { bsFirmwarePollJob(gen); }, 1500);
          return;
        }
        var lostOp = $scope.devFwProgress.op || ($scope.devFirmware && $scope.devFirmware.jobOp) || '';
        bsSettingsFirmwareOverlayClose();
        bsFirmwareFinishJob({
          op: lostOp,
          progress: $scope.devFwProgress.text || '',
          result: {
            ok: false,
            op: lostOp,
            message: 'Firmware job status unavailable; check Firmware status before retrying.'
          }
        });
        return;
      }
      bsFirmwareMissingPolls = 0;
      if (typeof d.progress === 'string' && d.progress.length > 0) {
        $scope.devFwProgress.text = d.progress;
      } else if (typeof $scope.devFwProgress.text !== 'string') {
        $scope.devFwProgress.text = '';
      }
      $scope.devFwProgress.cancelable = !!d.cancelable;
      $scope.devFwProgress.abortRequested = !!d.abort_requested;
      if (d.abort_requested) $scope.devFwProgress.abortError = '';
      if (d.phase) $scope.devFwProgress.phase = d.phase;
      if (d.op) $scope.devFwProgress.op = d.op;
      if (d.runtime) $scope.devFwProgress.runtime = d.runtime;
      $scope.devFwProgress.phaseTitle = bsFirmwareTitleFor($scope.devFwProgress.op || d.op || '', d.phase || '');
      if (typeof d.elapsed === 'number' && (d.started_at > 0 || d.elapsed > 0)) {
        $scope.devFwProgress.startMs = Date.now() - Math.max(0, d.elapsed) * 1000;
      } else if (d.started_at > 0) {
        $scope.devFwProgress.startMs = d.started_at * 1000;
      }
      $scope.devFwProgress.elapsed = Math.round((Date.now() - ($scope.devFwProgress.startMs || Date.now())) / 1000);
      if (d.running) {
        bsFirmwareSetBusy($scope.devFwProgress.op || d.op || '', true);
        $scope.settingsFirmware.overlay = true;
        $scope.settingsFirmware.checking = false;
        $scope.settingsFirmware.phaseTitle = $scope.devFwProgress.phaseTitle;
        bsSettingsFirmwareOverlayUpdate();
        bsFirmwarePollTimer = $timeout(function() { bsFirmwarePollJob(gen); }, 1500);
        return;
      }
      if (d.result) {
        if (d.apply_pending || d.result.apply_pending) {
          bsFirmwareApplyPendingPolls += 1;
          if (bsFirmwareApplyPendingPolls < 15) {
            $scope.settingsFirmware.overlay = true;
            $scope.settingsFirmware.checking = false;
            $scope.settingsFirmware.phaseTitle = 'Finalizing Settings';
            $scope.devFwProgress.phaseTitle = 'Finalizing Settings';
            bsSettingsFirmwareOverlayUpdate();
            bsFirmwarePollTimer = $timeout(function() { bsFirmwarePollJob(gen); }, 1000);
            return;
          }
          var pendingRes = angular.copy(d.result);
          pendingRes.ok = false;
          pendingRes.apply_pending = true;
          pendingRes.message = 'Firmware finished, but host settings reconciliation is still busy; refresh Firmware status before making changes.';
          bsSettingsFirmwareOverlayClose();
          bsFirmwareFinishJob({
            op: d.op || pendingRes.op || '',
            progress: (typeof d.progress === 'string' && d.progress.length > 0) ? d.progress : ($scope.devFwProgress.text || ''),
            result: pendingRes
          });
          return;
        }
        bsFirmwareApplyPendingPolls = 0;
        $scope.devFwProgress.cancelable = false;
        if (typeof d.progress === 'string' && d.progress.length > 0) {
          $scope.devFwProgress.text = d.progress;
        }
        bsSettingsFirmwareOverlayClose();
        bsFirmwareFinishJob(d);
        return;
      }
    }).error(function() {
      if (gen !== bsFirmwarePollGen) return;
      bsFirmwarePollTimer = $timeout(function() { bsFirmwarePollJob(gen); }, 2000);
    });
  }
  function bsFirmwareWaitForJob(onDone, onFail, jobMeta) {
    bsFirmwareJobDone = onDone || null;
    bsFirmwareJobFail = onFail || null;
    bsFirmwareJobId = (jobMeta && jobMeta.jobId) ? String(jobMeta.jobId) : '';
    bsFirmwareJobOp = (jobMeta && jobMeta.op) ? String(jobMeta.op) : '';
    bsFirmwareMissingPolls = 0;
    bsFirmwareApplyPendingPolls = 0;
    bsFirmwarePollGen += 1;
    var gen = bsFirmwarePollGen;
    if (bsFirmwarePollTimer) {
      $timeout.cancel(bsFirmwarePollTimer);
      bsFirmwarePollTimer = null;
    }
    bsFirmwarePollJob(gen);
  }
  function bsFirmwareStartJob(op, body, startMessage, onDone, onFail) {
    var action = (op === 'verify') ? 'firmware_verify' : (op === 'revert' ? 'firmware_revert' : 'firmware_flash_custom');
    bsFirmwareSetBusy(op, true);
    $scope.devFwProgress = {op: op, text: startMessage || '', startMs: Date.now(), elapsed: 0, cancelable: false, phaseTitle: bsFirmwareTitleFor(op, 'starting')};
    $scope.settingsFirmware.phaseTitle = $scope.devFwProgress.phaseTitle;
    $scope.settingsFirmware.message = startMessage || '';
    $scope.settingsFirmware.overlay = true;
    bsSettingsFirmwareOverlayOpen(startMessage);
    $http.post('f_dev.php?action=' + action, body || {}).success(function(d) {
      if (d && d.ok && d.started) {
        bsFirmwareWaitForJob(onDone, onFail, {op: d.op || op, jobId: d.job_id || ''});
        return;
      }
      if (d && d.error === 'a firmware operation is already in progress') {
        $scope.bsFirmwareClearReloadAfterResult();
        if (typeof Alertify !== 'undefined' && Alertify.log && typeof Alertify.log.create === 'function') {
          Alertify.log.create('warning', 'Another firmware operation is already in progress; showing live progress.');
        }
        // Observe the running job passively; never bind this rejected request's callbacks to a foreign job.
        bsFirmwareWaitForJob(null, null, null);
        return;
      }
      bsFirmwareSetBusy(op, false);
      if (onFail) onFail({result: {ok: false, op: op, code: (d && d.code) || '', message: (d && d.error) || 'firmware job did not start'}, progress: (d && d.raw) || ''});
    }).error(function(d) {
      bsFirmwareSetBusy(op, false);
      if (onFail) onFail({result: {ok: false, op: op, code: (d && d.code) || '', message: (d && d.error) || 'firmware job request failed'}, progress: ''});
    });
  }
  $scope.devFirmwareAbort = function () {
    var progress = $scope.devFwProgress;
    if (!progress || !progress.cancelable || progress.abortPending || progress.abortRequested) return;
    progress.abortPending = true;
    progress.abortError = '';
    bsSettingsFirmwareOverlayOpen();
    function abortReply(d) {
      if ($scope.devFwProgress !== progress || !$scope.settingsFirmware.overlay) return;
      progress.abortPending = false;
      if (d && d.ok) {
        progress.abortRequested = true;
        progress.cancelable = false;
      } else {
        progress.abortError = (d && d.error) || 'Could not cancel the read. Check the current job status.';
      }
      bsSettingsFirmwareOverlayUpdate();
    }
    $http.post('f_dev.php?action=firmware_abort', {abort: true}).success(function (d) {
      abortReply(d);
    }).error(function () {
      abortReply(null);
    });
  };
  function bsFirmwareResumeJob() {
    $http.get('f_dev.php?action=firmware_progress').success(function (d) {
      var pendingApply = !!(d && d.ok && !d.running &&
          (d.apply_pending || (d.result && d.result.apply_pending)));
      if (!(d && d.ok && (d.running || pendingApply))) return;
      if (bsFirmwareJobDone || bsFirmwareJobFail || bsFirmwarePollTimer ||
          ($scope.devFirmware && $scope.devFirmware.jobRunning)) {
        return;
      }
      var op = d.op || (d.result && d.result.op) || '';
      var jobId = d.job_id || (d.result && d.result.job_id) || '';
      if (!$scope.devFwProgress) $scope.devFwProgress = {};
      $scope.devFwProgress.text = d.progress || (pendingApply ? 'Finalizing host settings...' : 'Firmware operation in progress...');
      $scope.devFwProgress.op = op;
      $scope.devFwProgress.runtime = d.runtime || null;
      $scope.devFwProgress.startMs = typeof d.elapsed === 'number' ? Date.now() - Math.max(0, d.elapsed) * 1000 : (d.started_at ? d.started_at * 1000 : Date.now());
      $scope.devFwProgress.cancelable = !pendingApply && !!d.cancelable;
      $scope.devFwProgress.phaseTitle = pendingApply ? 'Finalizing Settings' : bsFirmwareTitleFor(op, d.phase || '');
      $scope.settingsFirmware.overlay = true;
      $scope.settingsFirmware.phaseTitle = $scope.devFwProgress.phaseTitle;
      bsFirmwareSetBusy(op, true);
      bsSettingsFirmwareOverlayOpen();
      bsFirmwareWaitForJob(null, null, {op: op, jobId: jobId});
    });
  }
  $scope.devFirmwareResumeJob = bsFirmwareResumeJob;
  $scope.bsFirmwarePollJob = bsFirmwarePollJob;
  $scope.bsFirmwareStartJob = bsFirmwareStartJob;
  $scope.bsSettingsFirmwareOverlayClose = bsSettingsFirmwareOverlayClose;
  $timeout(bsFirmwareResumeJob, 1000);
  function bsSettingsFirmwareVerifyThenEnable() {
    if (!$scope.devFirmware) $scope.devFirmware = {};
    $scope.devFirmware.error = '';
    bsFirmwareStartJob('verify', {}, 'Reading bridge-chip firmware...', function(d) {
      var result = d && d.result ? d.result : {};
      if (typeof $scope.devFirmwareStatus === 'function') $scope.devFirmwareStatus();
      var identity = ((result.identity || '') + '').toUpperCase();
      if (identity.indexOf('CUSTOM') !== -1) {
        bsSaveAdjustableClockSettingOn('Adjustable clock firmware is already active');
      } else if (identity === 'STOCK') {
        if (($scope.settings && $scope.settings.userAdjustableClocks) ||
            !($scope.bsFeatureConfirm && $scope.bsFeatureConfirm.clocksAck)) {
          bsSettingsFirmwareOverlayClose();
          if ($scope.settings) $scope.settings.userAdjustableClocks = false;
          bsSaveUserSettingsBaselineField('userAdjustableClocks');
          bsSettingsFirmwareFail('Bridge chip is running Stock firmware; toggle Adjustable Clocks ON and confirm before flashing.');
          return;
        }
        bsSettingsFirmwareFlashCustom();
      } else {
        bsSettingsFirmwareFail('Firmware identity is unknown; use Dev Tools to verify or restore firmware before enabling Adjustable Clocks');
      }
    }, function(d) {
      var result = d && d.result ? d.result : {};
      bsSettingsFirmwareFail(result.message || 'firmware verify failed');
    });
  }
  function bsSettingsFirmwareFlashCustom(variant) {
    if (!$scope.devFirmware) $scope.devFirmware = {};
    var target = (variant === 'v1' || variant === 'v2') ? variant :
      (($scope.settingsFirmware && $scope.settingsFirmware.selectedVariant === 'v1') ? 'v1' : 'v2');
    var op = bsFirmwareOpForVariant(target);
    var label = bsFirmwareVariantLabel(target);
    $scope.devFirmware.enableError = '';
    $scope.devFirmware.enableOutput = '';
    bsFirmwareStartJob(op, {confirm: 'ENABLE', variant: target}, 'Flashing ' + label + ' firmware...', function(d) {
      var result = d && d.result ? d.result : {};
      if (result.elapsed) $scope.devFirmware.flashRuntimeLabel = '~' + result.elapsed + 's';
      if (result.clocks_enable_failed) {
        if ($scope.settings) $scope.settings.userAdjustableClocks = false;
        bsSaveUserSettingsBaselineField('userAdjustableClocks');
        $http.get('f_dev.php?action=firmware_status').success(bsSettingsFirmwareUpdateStatus);
        bsSettingsFirmwareFail(
          result.message || (label + ' firmware installed, but Adjustable Clocks could not be enabled automatically and remains OFF.')
        );
        return;
      }
      $scope.settingsFeatures.userAdjustableClocks = true;
      bsWaitForCustomFirmwareThenSave(label + ' firmware is active');
    }, function(d) {
      var result = d && d.result ? d.result : {};
      bsSettingsFirmwareFail(result.message || (label + ' firmware flash failed'));
    });
  }
  function bsSettingsRestoreStock() {
    function failed(message) {
      $scope.cancelAdjustableClocksToggle();
      bsSettingsFirmwareError(message, 'Stock Firmware Restore Failed');
    }
    bsSettingsFirmwareStart('Checking bridge-chip firmware state...', true, 'Checking Bridge Chip');
    $http.get('f_dev.php?action=firmware_status').success(function(d) {
      if (!(d && d.ok)) {
        failed((d && d.error) || 'Could not check the installed firmware.');
        return;
      }
      bsSettingsFirmwareUpdateStatus(d);
      if (d.active_variant === 'stock') {
        bsSettingsFirmwareOverlayClose();
        bsSaveSettingsPlain();
        return;
      }
      if (d.clocks_supported !== true) {
        failed('Firmware identity is unverified. Check the Firmware tab in Dev Tools.');
        return;
      }
      if (!$scope.bsFeatureConfirm.clocksAck ||
          (d.mixed_assignments_active === true && !$scope.bsFeatureConfirm.clocksAckMixed)) {
        bsSettingsFirmwareOverlayClose();
        $scope.adjustableClocksToggleChanged();
        return;
      }
      if (d.ready !== true) {
        failed('The controller is not ready to flash stock firmware. Check the Firmware tab in Dev Tools.');
        return;
      }
      bsFirmwareStartJob('revert', {confirm: 'REVERT', allow_mixed_clear: !!$scope.bsFeatureConfirm.clocksAckMixed}, 'Flashing stock firmware...', function(job) {
        if (job.result.op !== 'revert') {
          failed('The completed job did not restore stock firmware. Check the Firmware tab in Dev Tools.');
          return;
        }
        $scope.settings.userAdjustableClocks = false;
        bsSaveUserSettingsBaselineField('userAdjustableClocks');
        $http.get('f_dev.php?action=firmware_status').success(bsSettingsFirmwareUpdateStatus);
        bsSaveSettingsPlain();
      }, function(job) {
        var result = job.result || {};
        if (result.code === 'mixed_assignments_ack_required') {
          if (!$scope.devFirmware.status) $scope.devFirmware.status = {};
          $scope.devFirmware.status.mixed_assignments_active = true;
          bsSettingsFirmwareOverlayClose();
          $scope.adjustableClocksToggleChanged();
          $http.get('f_dev.php?action=firmware_status').success(bsSettingsFirmwareUpdateStatus);
          return;
        }
        if (result.op === 'revert' && result.finished_at && !result.apply_pending && !result.no_state_change) {
          $scope.settings.userAdjustableClocks = false;
          bsSaveUserSettingsBaselineField('userAdjustableClocks');
        }
        $http.get('f_dev.php?action=firmware_status').success(bsSettingsFirmwareUpdateStatus);
        failed(result.message || 'Could not restore stock firmware.');
      });
    }).error(function() {
      failed('Could not check the installed firmware.');
    });
  }
  $scope.saveUserSettings = function() {
    if (!$scope.settings || $scope.settingsFirmwareBusy() || $scope.bsFeatureConfirmPending()) return;
    if (!$scope.settingsFeatures.userAdjustableClocks) {
      if ($scope.settings.userAdjustableClocks) {
        bsSettingsRestoreStock();
      } else {
        bsSaveSettingsPlain();
      }
      return;
    }
    // Saving unrelated settings while Adjustable Clocks is already saved ON must
    // never initiate a bridge firmware flash (even if another tab or manual Verify
    // switched the bridge to Stock; server-side f_settings.php reconciles safely).
    if ($scope.settings.userAdjustableClocks) {
      bsSaveSettingsPlain();
      return;
    }
    bsSettingsFirmwareStart('Checking bridge-chip firmware state...', true, 'Checking Bridge Chip');
    $http.get('f_dev.php?action=firmware_status').success(function(d) {
      bsSettingsFirmwareStop();
      if (!(d && d.ok)) {
        bsSettingsFirmwareFail((d && d.error) || 'firmware status check failed');
        return;
      }
      bsSettingsFirmwareUpdateStatus(d);
      if (!d.custom_present) {
        bsSettingsFirmwareFail('adjustable-clock firmware image is not staged');
        return;
      }
      if (!d.encoder_ready) {
        bsSettingsFirmwareFail('corrected sgminer clock encoder is not deployed');
        return;
      }
      if (d.clocks_supported === true || d.custom_active === true) {
        bsSaveAdjustableClockSettingOn('Adjustable clock firmware is already active');
        return;
      }
      if (!($scope.bsFeatureConfirm && $scope.bsFeatureConfirm.clocksAck)) {
        bsSettingsFirmwareOverlayClose();
        $scope.adjustableClocksToggleChanged();
        return;
      }
      var identity = d.last_identity && d.last_identity.identity ? (d.last_identity.identity + '').toUpperCase() : '';
      if (identity === 'STOCK') {
        bsSettingsFirmwareFlashCustom();
      } else {
        bsSettingsFirmwareVerifyThenEnable();
      }
    }).error(function() {
      bsSettingsFirmwareFail('firmware status request failed');
    });
  };

  $scope.autoFanToggleChanged = function() {
    if (!$scope.settings) return;
    if (!$scope.settingsFeatures.userAutoFan || $scope.settings.userAutoFan) {
      $scope.bsFeatureConfirm.autoFanOpen = false;
      $scope.bsFeatureConfirm.autoFanAck = false;
      return;
    }
    $scope.bsFeatureConfirm.autoFanAck = false;
    $scope.bsFeatureConfirm.autoFanOpen = true;
  };

  $scope.confirmAutoFanToggle = function() {
    if (!$scope.bsFeatureConfirm || !$scope.bsFeatureConfirm.autoFanAck) return;
    $scope.bsFeatureConfirm.autoFanOpen = false;
    $scope.settingsFeatures.userAutoFan = true;
    if ($scope.settings && $scope.settings.userAutoFanMin < 20) $scope.settings.userAutoFanMin = 20;
  };

  $scope.cancelAutoFanToggle = function() {
    if ($scope.bsFeatureConfirm) {
      $scope.bsFeatureConfirm.autoFanOpen = false;
      $scope.bsFeatureConfirm.autoFanAck = false;
    }
    $scope.settingsFeatures.userAutoFan = false;
  };

  $scope.bsFeatureConfirmKeydown = function(ev) {
    if (!ev || (ev.key !== 'Escape' && ev.keyCode !== 27)) return;
    if ($scope.bsFeatureConfirm && $scope.bsFeatureConfirm.clocksOpen) $scope.cancelAdjustableClocksToggle();
    if ($scope.bsFeatureConfirm && $scope.bsFeatureConfirm.autoFanOpen) $scope.cancelAutoFanToggle();
  };

  // ============================================================================
  // Blakestream-GaintB: in-page confirm modal (replaces browser confirm/alert)
  // Bound to overlay in index.php. Use bsConfirm(msg, onYes [, opts]) anywhere.
  // ============================================================================
  $scope.bsConfirmShow = false;
  $scope.bsConfirmMsg = '';
  $scope.bsConfirmTitle = '';
  $scope.bsConfirmBoxClass = '';
  $scope.bsConfirmTitleClass = '';
  $scope.bsConfirmYesLabel = '';
  $scope.bsConfirmNoLabel = '';
  $scope.bsConfirmShowCancel = true;
  $scope.bsConfirmShowOk = true;
  $scope.bsConfirmLockBackdrop = false;
  $scope._bsConfirmOnYes = null;
  $scope._bsConfirmOnNo = null;

  $scope.bsConfirm = function(msg, onYes, opts) {
    opts = opts || {};
    $scope.bsConfirmMsg = msg;
    $scope.bsConfirmTitle = opts.title || '';
    $scope.bsConfirmBoxClass = opts.boxClass || '';
    $scope.bsConfirmTitleClass = opts.titleClass || '';
    $scope.bsConfirmYesLabel = opts.yesLabel || 'OK';
    $scope.bsConfirmNoLabel = opts.noLabel || 'Cancel';
    $scope.bsConfirmShowCancel = (opts.showCancel !== false);
    $scope.bsConfirmShowOk = (opts.showOk !== false);
    $scope.bsConfirmLockBackdrop = (opts.lockBackdrop === true);
    $scope._bsConfirmOnYes = onYes || null;
    $scope._bsConfirmOnNo = opts.onNo || null;
    $scope.bsConfirmShow = true;
  };
  // bsAlert: info-only, no Cancel button
  $scope.bsAlert = function(msg, opts) {
    opts = opts || {};
    opts.showCancel = false;
    opts.yesLabel = opts.yesLabel || 'OK';
    $scope.bsConfirm(msg, null, opts);
  };
  $scope.bsConfirmOk = function() {
    $scope.bsConfirmShow = false;
    $scope.bsConfirmLockBackdrop = false;
    $scope.bsConfirmBoxClass = '';
    $scope.bsConfirmTitleClass = '';
    $scope.bsConfirmShowOk = true;
    var cb = $scope._bsConfirmOnYes;
    $scope._bsConfirmOnYes = null;
    $scope._bsConfirmOnNo = null;
    if (typeof cb === 'function') cb();
  };
  $scope.bsConfirmBackdrop = function() {
    if ($scope.bsConfirmLockBackdrop) return;
    $scope.bsConfirmCancel();
  };
  $scope.bsConfirmCancel = function() {
    $scope.bsConfirmShow = false;
    $scope.bsConfirmLockBackdrop = false;
    $scope.bsConfirmBoxClass = '';
    $scope.bsConfirmTitleClass = '';
    $scope.bsConfirmShowOk = true;
    var cb = $scope._bsConfirmOnNo;
    $scope._bsConfirmOnYes = null;
    $scope._bsConfirmOnNo = null;
    if (typeof cb === 'function') cb();
  };

  // Footer system stats (memory, load).
  $scope.bsSysStats = {mem_pct: 0, mem_used_mb: 0, mem_total_mb: 0};
  $scope.bsConnectionIcon = function() {
    var type = ($scope.bsSysStats.connection || {}).type;
    return {wifi: 'fa-wifi', ethernet: 'bs-ethernet-icon', other: 'fa-exchange', none: 'fa-unlink'}[type] || 'fa-question-circle';
  };
  $scope.bsConnectionLabel = function() {
    var connection = $scope.bsSysStats.connection || {};
    var label = {wifi: 'Wi-Fi', ethernet: 'Ethernet', other: 'Network', none: 'No default network route'}[connection.type];
    return label ? label + (connection.interface ? ': ' + connection.interface : '') : 'Connection status unavailable';
  };
  $scope.bsLoadSysStats = function() {
    $http.get('f_blakestream.php?action=sysstats').success(function(d) {
      if (d) $scope.bsSysStats = d;
    }).error(function() { $scope.bsSysStats.connection = {type: 'unknown'}; });
  };
  $scope.bsLoadSysStats();

  // Timezone: push settings.userTimezone into BlakestreamTZ so charts and
  // bsTzDate-filtered timestamps re-render in the chosen zone.
  // bsTzNonce is passed as the third argument to the bsTzDate filter so the
  // filter re-runs (and cells re-render) when the timezone or UTC toggle
  // changes. Without this, the filter is cached on input identity and stale.
  $scope.bsTzNonce = 0;
  $scope.$watch('settings.userTimezone', function(tz) {
    if (typeof BlakestreamTZ === 'undefined' || !tz) return;
    BlakestreamTZ.setZone(tz);
    $scope.bsTzNonce++;
    $scope.$broadcast('bsTzChanged');
  });
  $scope.$watch('settings.userShowSystemTime', function() {
    $scope.bsTzNonce++;
    $scope.$broadcast('bsTzChanged');
  });

  // Per-board hashrate history. Poller fetches the full 7-day window once
  // a minute; each card filters to its own selected range client-side.
  $scope.bsHashrate = {boards: []};
  $scope.bsHashrateUpdated = 0;
  $scope.bsHashrateWindow = 168;
  // Per-board range selection persists in localStorage across reloads / re-logins.
  var BS_RANGES_KEY = 'bsHashrateRanges';
  var bsHashrateRanges = (function () {
    try { return JSON.parse(localStorage.getItem(BS_RANGES_KEY) || '{}') || {}; }
    catch (e) { return {}; }
  })();
  var saveRanges = function () {
    try { localStorage.setItem(BS_RANGES_KEY, JSON.stringify(bsHashrateRanges)); }
    catch (e) { /* best-effort */ }
  };
  var bsHashrateTimer = null;

  var bsChartsEnabled = function () {
    return !$scope.settings || $scope.settings.userCharts !== false;
  };

  $scope.bsLoadHashrateHistory = function(hours) {
    if (!bsChartsEnabled()) return;
    var h = hours || $scope.bsHashrateWindow || 168;
    $http.get('f_blakestream.php?action=load_hashrate_history&hours=' + h).success(function(d) {
      if (!d || !d.boards || d.boards.length === 0) return;
      $scope.bsHashrateUpdated = d.updated || 0;
      // Mutate in place to keep ng-repeat track-by-id stable.
      var prevById = {};
      angular.forEach($scope.bsHashrate.boards, function(b) { prevById[b.id] = b; });
      var next = [];
      angular.forEach(d.boards, function(srv) {
        var prev = prevById[srv.id];
        var b = prev || {id: srv.id, range: bsHashrateRanges[srv.id] || 'hour'};
        b.id = srv.id;
        b.enabled = srv.enabled;
        b.primary_pool_no = srv.primary_pool_no;
        b.effective_pool_no = srv.effective_pool_no;
        b.failover_active = srv.failover_active;
        b.pool_url = srv.pool_url;
        b.pool_name = srv.pool_name;
        b.samples = srv.samples;
        b.accepted_samples = srv.accepted_samples || [];
        b.current_mhs5s = (srv.samples && srv.samples.length > 0) ? srv.samples[srv.samples.length - 1][1] : 0;
        if (!b.range) b.range = bsHashrateRanges[srv.id] || 'hour';
        next.push(b);
      });
      $scope.bsHashrate.boards = next;
    });
  };

  $scope.bsSetBoardRange = function(board, range) {
    board.range = range;
    bsHashrateRanges[board.id] = range;
    saveRanges();
  };

  var bsHashratePoll = function() {
    if (!bsChartsEnabled()) {
      bsHashrateTimer = null;
      return;
    }
    $scope.bsLoadHashrateHistory();
    bsHashrateTimer = $timeout(bsHashratePoll, 60000);
  };
  bsHashratePoll();

  // Synthesise bsHashrate.boards from the live status.devs payload so the
  // Per-Board Hashrate cards render the moment sgminer reports devices,
  // instead of waiting up to 60s for the next cron-driven recorder sample.
  // The next bsLoadHashrateHistory poll merges real samples into these
  // placeholder cards (matched by id) without losing card identity.
  var bsSyncBoardsFromDevs = function() {
    if (!bsChartsEnabled()) return;
    if (!$scope.status || !$scope.status.devs || $scope.status.devs.length === 0) return;
    if ($scope.bsHashrate.boards && $scope.bsHashrate.boards.length > 0) return;
    var next = [];
    angular.forEach($scope.status.devs, function(d) {
      var bid = parseInt(d.ID, 10);
      next.push({
        id: bid,
        enabled: d.Enabled === 'Y',
        current_mhs5s: d.MHS5s || 0,
        pool_name: '',
        samples: [],
        range: bsHashrateRanges[bid] || 'hour'
      });
    });
    $scope.bsHashrate.boards = next;
  };

  // Watch for sgminer coming up (post-restart). When minerUp flips to true,
  // synthesise cards immediately and refetch history at +5s and +30s so the
  // first recorder sample is picked up without waiting for the regular poll.
  $scope.$watch('status.minerUp', function(newVal, oldVal) {
    if (newVal === true) {
      bsSyncBoardsFromDevs();
      if (oldVal === false) {
        $timeout(function() { $scope.bsLoadHashrateHistory(); }, 5000);
        $timeout(function() { $scope.bsLoadHashrateHistory(); }, 30000);
      }
    }
  });

  // Charts toggle is now purely visual — the ng-if on the chart cards
  // (status.html) hides them when userCharts is false. The hashrate poller
  // keeps running regardless so re-enabling Charts shows live data with no
  // gaps. No-op kept on ng-change so the form-dirty pattern still fires.
  $scope.bsToggleCharts = function() {};

  // Sync settings
  $scope.sync('settings')

  var bsIntOr = function(value, fallback) {
    var parsed = parseInt(value, 10);
    return isNaN(parsed) ? fallback : parsed;
  };

  var bsPositiveIntOr = function(value, fallback) {
    var parsed = bsIntOr(value, fallback);
    return parsed > 0 ? parsed : fallback;
  };

  $scope.bsManualFanSafetyActive = function() {
    var fanControl = ($scope.status && $scope.status.fanControl) || {};
    var st = (fanControl.status || '').toLowerCase();
    return !($scope.settings && $scope.settings.userAutoFan) &&
      (fanControl.safety_override === true || st === 'safety' || st === 'emergency');
  };

  $scope.bsAutoFanStatusVisible = function() {
    return !!($scope.settings && $scope.settings.userAutoFan) || $scope.bsManualFanSafetyActive();
  };

  var bsFanSavedRequest = null;
  $scope.bsReceiveFanStatus = function(fanControl) {
    if (!fanControl || !bsFanSavedRequest || fanControl.request_revision !== bsFanSavedRequest.revision) return;
    if (fanControl.pending === false) {
      bsFanSavedRequest = null;
    } else if (fanControl.pending === true) {
      var remaining = Math.max(0, Number(fanControl.wait_seconds) || 0) * 1000;
      bsFanSavedRequest.deadline = Math.min(bsFanSavedRequest.deadline, Date.now() + remaining);
    }
  };
  $scope.bsAutoFanPending = function() {
    return !!bsFanSavedRequest;
  };
  $scope.bsAutoFanCountdown = function() {
    var deadline = bsFanSavedRequest ? bsFanSavedRequest.deadline : 0;
    return Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
  };

  $scope.bsAutoFanMin = function() {
    var fanControl = $scope.status.fanControl || {};
    return bsPositiveIntOr(fanControl.min_fan, bsPositiveIntOr($scope.settings.userAutoFanMin, 40));
  };

  $scope.bsAutoFanActual = function() {
    var fanControl = $scope.status.fanControl || {};
    return bsPositiveIntOr(fanControl.fan, $scope.bsAutoFanMin());
  };

  $scope.bsAutoFanActualRaised = function() {
    return $scope.bsAutoFanActual() > $scope.bsAutoFanMin();
  };

  var bsFanFloatOrZero = function(value) {
    var parsed = parseFloat(value);
    return isNaN(parsed) ? 0 : parsed;
  };

  var bsFanTemp = function(value) {
    var temp = bsFanFloatOrZero(value);
    if (!temp) return '';
    return (Math.round(temp * 10) / 10) + ' C';
  };

  $scope.bsAutoFanIdle = function() {
    var fanControl = $scope.status.fanControl || {};
    return !$scope.bsAutoFanPending() && (fanControl.status || '').toLowerCase() === 'idle';
  };

  $scope.bsAutoFanState = function() {
    var fanControl = $scope.status.fanControl || {};
    var status = (fanControl.status || '').toLowerCase();
    var actual = $scope.bsAutoFanActual();
    var min = $scope.bsAutoFanMin();
    var maxTemp = bsFanFloatOrZero(fanControl.max_temp);
    var fullTemp = bsFanFloatOrZero(fanControl.full_temp);
    var emergencyTemp = bsFanFloatOrZero(fanControl.emergency_temp);
    if (status === 'emergency') return 'emergency';
    if ($scope.bsManualFanSafetyActive()) return actual >= 100 ? 'full' : 'ramping';
    if (emergencyTemp && maxTemp >= emergencyTemp) return 'emergency';
    if ($scope.bsAutoFanPending() || status === 'starting') return 'ramping';
    if (status === 'idle') return 'idle';
    if (actual >= 100 || (fullTemp && maxTemp >= fullTemp)) return 'full';
    if (actual > min) return 'ramping';
    return 'normal';
  };

  $scope.bsAutoFanStatusClass = function() {
    return 'bs-auto-fan-state-' + $scope.bsAutoFanState();
  };

  $scope.bsAutoFanLabel = function() {
    var fanControl = $scope.status.fanControl || {};
    if ($scope.bsAutoFanState() === 'emergency') return 'Emergency Fan';
    if ($scope.bsManualFanSafetyActive()) return 'Fan Safety';
    if ($scope.bsAutoFanPending() || fanControl.status === 'starting') return 'Updating Fan';
    if ((fanControl.status || '').toLowerCase() === 'error') return 'Fan Error';
    return 'Auto Fan';
  };

  $scope.bsAutoFanShowMin = function() {
    return !!($scope.settings && $scope.settings.userAutoFan) &&
      !$scope.bsAutoFanPending() && $scope.bsAutoFanState() !== 'emergency';
  };

  $scope.bsAutoFanTooltip = function() {
    var fanControl = $scope.status.fanControl || {};
    if ($scope.bsManualFanSafetyActive()) {
      var mparts = ['Manual Fan Safety Override: ' + $scope.bsAutoFanActual() + '%'];
      if (fanControl.manual_fan) mparts.push('manual ' + fanControl.manual_fan + '%');
      var mhottest = bsFanTemp(fanControl.max_temp);
      var mstart = bsFanTemp(fanControl.safety_start_temp);
      var mcut = bsFanTemp(fanControl.cutoff_temp);
      if (mhottest) mparts.push('hottest ' + mhottest);
      if (mstart && mcut) mparts.push('safety ramp ' + mstart + ' to ' + mcut);
      if (fanControl.reason) mparts.push(fanControl.reason);
      return mparts.join(' - ');
    }
    var parts = [$scope.bsAutoFanIdle() ? 'Auto Fan idle' : ('Actual ' + $scope.bsAutoFanActual() + '%')];
    parts.push('min ' + $scope.bsAutoFanMin() + '%');
    var hottest = bsFanTemp(fanControl.max_temp);
    var target = bsFanTemp(fanControl.target_temp);
    var mid = bsFanTemp(fanControl.mid_temp);
    var midFan = bsPositiveIntOr(fanControl.mid_fan, 0);
    var full = bsFanTemp(fanControl.full_temp);
    var emergency = bsFanTemp(fanControl.emergency_temp);
    if (hottest) parts.push('hottest ' + hottest);
    if (target) parts.push('target ' + target);
    if (mid && midFan) parts.push('mid ' + midFan + '% at ' + mid);
    if (full) parts.push('full fan ' + full);
    if (emergency) parts.push('emergency ' + emergency);
    if (fanControl.reason) parts.push(fanControl.reason);
    return parts.join(' - ');
  };

  $scope.bsHeaderHashrate = function(total) {
    total = total || {};
    if (total.MixedAlgorithms === true) return null;
    var valid = function(value) { return typeof value === 'number' && isFinite(value) && value >= 0; };
    if (total.Accepted1hFullWindow === true && total.Accepted1hMeasuring === false && valid(total.Accepted1h)) {
      return total.Accepted1h;
    }
    if (total.Accepted15mMeasuring === false && valid(total.Accepted15m)) return total.Accepted15m;
    return valid(total.EstimatedHashrate) ? total.EstimatedHashrate : null;
  };

  // Get status and save in scope
  var bsStatusRequestSerial = 0;
  var bsStatusAppliedSerial = 0;
  $scope.tick = function(once,all) {
    var serial = ++bsStatusRequestSerial;
    $http.get('f_status.php?'+($scope.settings.userDeveloper?'dev=1&':'')+(all||$scope.status.extra?'all=1':'')).success(function(d){
      if (serial < bsStatusAppliedSerial) return;
      bsStatusAppliedSerial = serial;
      if(d.info){
        angular.forEach(d.info, function(v,k) {Alertify.log.create(v.type, v.text);});
      }
      // Update status
      angular.forEach(d.status, function(v,k) {$scope.status[k]=v;});
      if (!d.status || !d.status.boardHealth) $scope.status.boardHealth = null;
      $scope.bsObserveMinerSession(d.status && d.status.minerSession);
      $scope.bsReceiveFanStatus(d.status && d.status.fanControl);
      if (d.status && d.status.devs) $scope.bsStatusReceivedAt = Date.now();
      // Title
      var headerRate = $scope.bsHeaderHashrate($scope.status.dtot);
      var headerText = ($scope.status.dtot && $scope.status.dtot.MixedAlgorithms)
        ? 'Mixed'
        : (headerRate === null ? '\u2014' : $filter('mhs')(headerRate)+'h');
      $scope.title=$scope.status.minerDown?'Miner DOWN -':'['+headerText+'] ['+$scope.status.dtot.devices+' dev]';
      // Live Graphs
      $scope.live.push([Date.now(),1000000*$scope.status.dtot.MHS5s]);
      // Stop requesting extra data
      $scope.status.extra=false;
    })
    .error(function(){
      if (serial < bsStatusAppliedSerial) return;
      bsStatusAppliedSerial = serial;
      $scope.status.boardHealth = null;
      // Title
      $scope.title='Scripta DOWN -';
      // Live Graphs
      $scope.live.push([Date.now(),0]);
    })
    .then(function(){
      if($scope.live.length>$scope.settings.liveMax){
        $scope.live=$scope.live.slice(-$scope.settings.liveMax);
      }
      // Manage interval
      if($scope.interval<$scope.intervalMax){
        $scope.interval++;
      }
      // Refresh memory stats on the same cadence as the dashboard
      $scope.bsLoadSysStats();
    });
  }

  $scope.intervalSet = function(num) {
    if(num<2){
      $scope.intervalAuto=!$scope.intervalAuto;
      if($scope.intervalAuto) $scope.interval=1;
    }
    else{
      $scope.intervalMax=num;
      $scope.interval=num;
    }
  };
  var count = function () {
    $timeout(count, 1000);
    if($scope.counter>0){
      $scope.counter--;
    }
    else{
      $scope.counter=$scope.interval-1;
      $scope.tick();
    }
  };
  count();
  
  $scope.$watch('title', function(b,a) {
    $window.document.title=b+' Scripta';
  });
  
  $scope.$watch('intervalAuto', function(b,a) {
    if (b === a) return;
    Alertify.log.info('Automatic refresh rate '+(b?'en':'dis')+'abled');
  });
  
  $scope.$watch('intervalMax', function(b,a) {
    if (b === a) return;
    Alertify.log.info('Refresh rate is now '+b);
    if($scope.counter>b){
      $scope.counter=0;
    }
    $scope.status.extra=true;
  });

  $scope.$watch('status.minerDown', function(b,a) {
    if (b === a) return;
    if(b){
      $scope.upLast=Date.now();
      if (a === false) Alertify.log.error('Miner seems down');
    }
    else{
      $scope.downLast=Date.now();
      if (a === true) Alertify.log.success('Miner is up!');
    }
    $scope.interval=1;
    $scope.counter=0;
    $scope.status.extra=true;
  });

  var bsSyncHeaderHeight = function() {
    if (!$window || !$window.document || !$window.document.querySelector) return;
    var hdr = $window.document.querySelector('.main-header.scripta-trigger');
    if (!hdr || !hdr.getBoundingClientRect) return;
    var h = Math.round(hdr.getBoundingClientRect().height);
    if (h > 0 && $window.document.documentElement && $window.document.documentElement.style) {
      $window.document.documentElement.style.setProperty('--bs-header-h', Math.max(0, h - 1) + 'px');
    }
  };
  bsSyncHeaderHeight();
  if (typeof $timeout === 'function') $timeout(bsSyncHeaderHeight, 50);
  $scope.$on('$routeChangeSuccess', bsSyncHeaderHeight);
  if ($window && $window.addEventListener) {
    $window.addEventListener('resize', bsSyncHeaderHeight);
    $scope.$on('$destroy', function() {
      if ($window.removeEventListener) $window.removeEventListener('resize', bsSyncHeaderHeight);
    });
  }
})


.controller('CtrlStatus', function($scope,$http,$timeout) {
  $scope.status.extra=true;
  $scope.num=0;

  $scope.bsDeviceClockView = (function() {
    try { return localStorage.getItem('bsDeviceClockView') === 'clock_index' ? 'clock_index' : 'clock'; }
    catch (e) { return 'clock'; }
  })();
  $scope.bsToggleDeviceClockView = function() {
    $scope.bsDeviceClockView = $scope.bsDeviceClockView === 'clock_index' ? 'clock' : 'clock_index';
    try { localStorage.setItem('bsDeviceClockView', $scope.bsDeviceClockView); }
    catch (e) { /* best-effort */ }
  };
  $scope.bsDeviceClockText = function(device) {
    device = device || {};
    if (device.Enabled === 'N' || (device.EffectivePool != null && device.EffectivePool < 0)) return '\u2014';
    var raw = device.SentClockIndex;
    var valid = (typeof raw === 'number' || typeof raw === 'string') &&
      /^(?:[89]|[12][0-9]|3[0-2])$/.test(String(raw));
    if ($scope.bsDeviceClockView === 'clock_index') return valid ? String(raw) : '\u2014';
    if (device.ExperimentalClock) {
      if (!valid) return '\u2014';
      if (Number(raw) === 30) return '400MHz';
      var mhz = device.EstimatedClockMHz;
      return typeof mhz === 'number' && isFinite(mhz) && mhz > 0
        ? Math.round(mhz) + 'MHz' : '\u2014';
    }
    var clock = device.Clock;
    return (typeof clock === 'number' || typeof clock === 'string') &&
      /^[1-9][0-9]*$/.test(String(clock)) ? clock + 'MHz' : '\u2014';
  };

  // Blakestream-GaintB: load saved pools + per-board assignments so the
  // Devices table can render a per-board pool dropdown.
  $scope.savedPools = $scope.savedPools || {categories: []};
  // Per-board assignment shape: {primary: "pool-id"|null, failover: "pool-id"|null}
  $scope.assignments = $scope.assignments || {
    "0": {primary: null, failover: null},
    "1": {primary: null, failover: null},
    "2": {primary: null, failover: null}
  };
  // Snapshot of last-saved assignments — used to detect unsaved changes and revert
  $scope.bsAssignmentsOriginal = null;
  $scope.bsAssignmentsDirty = false;
  $scope.bsAssignmentAlgorithmWarning = function() {
    var allowMixed = (typeof $scope.bsMixedAlgorithmsAllowed === 'function' && $scope.bsMixedAlgorithmsAllowed()) ||
      !!($scope.status && $scope.status.mixedAlgorithmsAllowed) ||
      !!($scope.savedPools && $scope.savedPools.mixed_algorithms_allowed);
    var conflict = bsPoolAlgorithmConflict($scope.assignments, $scope.savedPools, null, {allowMixedPrimary: allowMixed});
    if (conflict) return conflict;
    if (!allowMixed && $scope.boardCategories && $scope.boardCategories.primary) {
      var byAlgo = Object.create(null);
      ['0', '1', '2'].forEach(function(bid) {
        var slot = $scope.assignments && $scope.assignments[bid];
        var pri = slot && slot.primary;
        var algo = '';
        if (pri) {
          var pool = $scope.bsPoolById ? $scope.bsPoolById(pri) : null;
          if (pool) algo = bsSavedPoolAlgorithm(pool, $scope.bsPoolCategoryById ? $scope.bsPoolCategoryById(pri) : null);
        } else {
          var catId = $scope.boardCategories.primary[bid];
          var cat = (catId && $scope.bsCategoryById) ? $scope.bsCategoryById(catId) : null;
          if (cat) algo = bsSavedCategoryAlgorithm(cat);
        }
        if (algo) (byAlgo[algo] || (byAlgo[algo] = [])).push(bid);
      });
      var algos = Object.keys(byAlgo);
      if (algos.length > 1) {
        return 'All assigned boards must mine the same algorithm. ' + algos.map(function(a) {
          var boards = byAlgo[a];
          return (boards.length === 1 ? 'Board ' : 'Boards ') + boards.join(', ') + ': ' + bsPoolAlgorithmLabel(a);
        }).join('. ') + '.';
      }
    }
    return '';
  };
  var bsPoolChoiceCache = Object.create(null);
  $scope.bsPoolChoices = function(board, lane, pools) {
    var key = board + ':' + lane;
    var inputs = pools.map(function(pool) {
      return [pool.id, pool.name || pool.url];
    });
    var signature = JSON.stringify(inputs);
    var cached = bsPoolChoiceCache[key];
    if (cached && cached.signature === signature) return cached.choices;
    var choices = inputs.map(function(pool) {
      return {id: pool[0], label: pool[1]};
    });
    bsPoolChoiceCache[key] = {signature: signature, choices: choices};
    return choices;
  };
  $scope.bsCategoryOptionLabel = function(cat) {
    if (!cat) return '';
    return cat.name + ' (' + bsPoolAlgorithmLabel(bsSavedCategoryAlgorithm(cat)) + ')';
  };
  $scope.bsPrimaryEditorOpen = {};
  // Header dropdown lane: 'primary' (default) or 'failover'. Persists across reloads.
  $scope.bsAssignmentsView = (function() {
    try { return localStorage.getItem('bsAssignmentsView') || 'primary'; }
    catch (e) { return 'primary'; }
  })();
  $scope.bsSetAssignmentsView = function(v) {
    $scope.bsAssignmentsView = (v === 'failover') ? 'failover' : 'primary';
    try { localStorage.setItem('bsAssignmentsView', $scope.bsAssignmentsView); }
    catch (e) { /* best-effort */ }
  };
  $scope.bsShowPrimaryEditor = function(boardId, event) {
    if (event) {
      event.preventDefault();
      event.stopPropagation();
    }
    $scope.bsPrimaryEditorOpen[String(boardId)] = true;
    $scope.bsSetAssignmentsView('primary');
  };
  $scope.bsPrimaryEditorVisible = function(boardId) {
    return !!($scope.bsPrimaryEditorOpen && $scope.bsPrimaryEditorOpen[String(boardId)]);
  };
  $scope.bsClearPrimaryEditors = function() {
    $scope.bsPrimaryEditorOpen = {};
  };
  // Per-board, per-lane "current category selection" — drives the cascading
  // pool dropdown's filter. Independent for primary vs failover view.
  $scope.boardCategories = {
    primary:  {"0": "", "1": "", "2": ""},
    failover: {"0": "", "1": "", "2": ""}
  };
  // Coerce legacy string-shape assignments to {primary, failover:null}.
  $scope.bsCoerceAssignments = function(raw) {
    var out = {};
    var ids = ['0','1','2'];
    for (var i = 0; i < ids.length; i++) {
      var b = ids[i];
      var v = raw && raw[b];
      if (v && typeof v === 'object') {
        out[b] = {
          primary:  (typeof v.primary  === 'string' && v.primary)  ? v.primary  : null,
          failover: (typeof v.failover === 'string' && v.failover) ? v.failover : null
        };
      } else if (typeof v === 'string' && v) {
        out[b] = {primary: v, failover: null};
      } else {
        out[b] = {primary: null, failover: null};
      }
    }
    return out;
  };

  // Look up which category contains a given pool id
  $scope.bsCategoryOfPool = function(poolId) {
    if (!poolId || !$scope.savedPools || !$scope.savedPools.categories) return '';
    for (var c = 0; c < $scope.savedPools.categories.length; c++) {
      var cat = $scope.savedPools.categories[c];
      for (var p = 0; p < (cat.pools || []).length; p++) {
        if (cat.pools[p].id === poolId) return cat.id;
      }
    }
    return '';
  };

  // Sync boardCategories from current assignments (call after loading) for both lanes.
  $scope.bsRebuildBoardCategories = function() {
    ['0','1','2'].forEach(function(b) {
      var slot = $scope.assignments && $scope.assignments[b];
      var pp = slot && slot.primary;
      var fp = slot && slot.failover;
      $scope.boardCategories.primary[b]  = pp ? $scope.bsCategoryOfPool(pp) : '';
      $scope.boardCategories.failover[b] = fp ? $scope.bsCategoryOfPool(fp) : '';
    });
  };

  // Pools belonging to a given category id (for the second dropdown)
  $scope.bsPoolsInCategory = function(catId) {
    if (!catId || !$scope.savedPools || !$scope.savedPools.categories) return [];
    for (var c = 0; c < $scope.savedPools.categories.length; c++) {
      if ($scope.savedPools.categories[c].id === catId) {
        return $scope.savedPools.categories[c].pools || [];
      }
    }
    return [];
  };

  $scope.bsPoolById = function(poolId) {
    if (!poolId || !$scope.savedPools || !$scope.savedPools.categories) return null;
    for (var c = 0; c < $scope.savedPools.categories.length; c++) {
      var pools = $scope.savedPools.categories[c].pools || [];
      for (var p = 0; p < pools.length; p++) {
        if (pools[p].id === poolId) return pools[p];
      }
    }
    return null;
  };

  $scope.bsPoolCategoryById = function(poolId) {
    if (!poolId || !$scope.savedPools || !$scope.savedPools.categories) return null;
    for (var c = 0; c < $scope.savedPools.categories.length; c++) {
      var cat = $scope.savedPools.categories[c];
      var pools = cat.pools || [];
      for (var p = 0; p < pools.length; p++) {
        if (pools[p].id === poolId) return cat;
      }
    }
    return null;
  };

  $scope.bsCategoryById = function(catId) {
    if (!catId || !$scope.savedPools || !$scope.savedPools.categories) return null;
    for (var c = 0; c < $scope.savedPools.categories.length; c++) {
      if ($scope.savedPools.categories[c].id === catId) return $scope.savedPools.categories[c];
    }
    return null;
  };

  $scope.bsCategoryColor = function(cat, idx) {
    if (!cat) return '';
    var cats = ($scope.savedPools && $scope.savedPools.categories) || [];
    var catIdx = -1;
    if (cat.id) {
      for (var i = 0; i < cats.length; i++) {
        if (cats[i] && cats[i].id === cat.id) { catIdx = i; break; }
      }
    }
    if (catIdx < 0) catIdx = cats.indexOf(cat);
    if (catIdx < 0 && typeof idx === 'number' && idx >= 0) catIdx = idx;
    return bsCategoryColor(cat, catIdx >= 0 ? catIdx : 0);
  };

  $scope.bsCategoryValueStyle = function(catId) {
    if (!catId) return null;
    var color = bsCategoryColorInCatalog(catId, $scope.savedPools);
    var display = color ? bsAccessibleCategoryColor(color) : '';
    return display ? {color: display} : null;
  };

  $scope.bsPoolEndpointKey = function(pool) {
    var url = pool && pool.url ? String(pool.url) : '';
    if (!url) return '';
    url = url.trim();
    url = url.replace(/^https?:\/\//i, '');
    url = url.replace(/^quota:\d+;/i, '');
    url = url.replace(/^stratum\+(tcp|ssl|tls):\/\//i, '');
    url = url.split('/')[0];
    if (url.indexOf('@') >= 0) url = url.split('@').pop();
    return url.replace(/\/+$/g, '').toLowerCase();
  };

  // Effective category for a board+lane: single-category installs auto-select;
  // multi-category uses the user's per-lane category dropdown.
  $scope.bsEffectiveCategory = function(boardId, lane) {
    lane = (lane === 'failover') ? 'failover' : 'primary';
    if ($scope.savedPools && $scope.savedPools.categories &&
        $scope.savedPools.categories.length === 1) {
      return $scope.savedPools.categories[0].id;
    }
    return $scope.boardCategories[lane][String(boardId)];
  };

  // Category dropdown changed — clear the pool selection in the same lane
  // so the user picks afresh from the new category. Mark dirty.
  $scope.bsCategoryChanged = function(boardId, lane) {
    lane = (lane === 'failover') ? 'failover' : 'primary';
    var bid = String(boardId);
    if ($scope.assignments && $scope.assignments[bid]) {
      $scope.assignments[bid][lane] = null;
      if (lane === 'primary') {
        $scope.assignments[bid].failover = null;
        if ($scope.boardCategories && $scope.boardCategories.failover) {
          $scope.boardCategories.failover[bid] = '';
        }
      }
    }
    var allowMixed = (typeof $scope.bsMixedAlgorithmsAllowed === 'function' && $scope.bsMixedAlgorithmsAllowed()) ||
      !!($scope.status && $scope.status.mixedAlgorithmsAllowed) ||
      !!($scope.savedPools && $scope.savedPools.mixed_algorithms_allowed);
    if (lane === 'primary' && !allowMixed && $scope.boardCategories && $scope.boardCategories.primary) {
      var selectedCatId = $scope.boardCategories.primary[bid] || '';
      var selectedCat = (selectedCatId && $scope.bsCategoryById) ? $scope.bsCategoryById(selectedCatId) : null;
      if (selectedCat) {
        var nextAlgo = bsSavedCategoryAlgorithm(selectedCat);
        ['0', '1', '2'].forEach(function(otherBid) {
          if (otherBid === bid) return;
          var otherCatId = $scope.boardCategories.primary[otherBid] || '';
          var otherCat = (otherCatId && $scope.bsCategoryById) ? $scope.bsCategoryById(otherCatId) : null;
          var otherPri = $scope.assignments && $scope.assignments[otherBid] && $scope.assignments[otherBid].primary;
          var otherPool = (otherPri && $scope.bsPoolById) ? $scope.bsPoolById(otherPri) : null;
          var otherAlgo = otherPool
            ? bsSavedPoolAlgorithm(otherPool, $scope.bsPoolCategoryById ? $scope.bsPoolCategoryById(otherPri) : null)
            : (otherCat ? bsSavedCategoryAlgorithm(otherCat) : '');
          if (otherAlgo && otherAlgo !== nextAlgo) {
            $scope.boardCategories.primary[otherBid] = selectedCatId;
            if ($scope.assignments && $scope.assignments[otherBid]) {
              $scope.assignments[otherBid].primary = null;
              $scope.assignments[otherBid].failover = null;
            }
            if ($scope.boardCategories.failover) {
              $scope.boardCategories.failover[otherBid] = '';
            }
          }
        });
      }
    }
    $scope.bsAssignmentsDirty = true;
  };

  // Categories eligible for the FAILOVER dropdown: categories matching the
  // board's primary algorithm (preserving the currently selected category if any).
  $scope.bsFailoverCategoriesForBoard = function(boardId) {
    var bid = String(boardId);
    var cats = ($scope.savedPools && $scope.savedPools.categories) || [];
    var slot = $scope.assignments && $scope.assignments[bid];
    var primary = slot && slot.primary;
    if (!primary) return cats;
    var primaryPool = $scope.bsPoolById(primary);
    if (!primaryPool) return cats;
    var primaryAlgo = bsSavedPoolAlgorithm(primaryPool, $scope.bsPoolCategoryById(primary));
    var currentCatId = $scope.boardCategories && $scope.boardCategories.failover && $scope.boardCategories.failover[bid];
    var out = [];
    for (var c = 0; c < cats.length; c++) {
      var cat = cats[c];
      var catHasAlgo = typeof cat.algo === 'string' && cat.algo.trim() !== '';
      var matches = catHasAlgo
        ? (bsSavedCategoryAlgorithm(cat) === primaryAlgo)
        : (cat.pools || []).some(function(p) { return bsSavedPoolAlgorithm(p, cat) === primaryAlgo; });
      if (matches || (currentCatId && cat.id === currentCatId)) {
        out.push(cat);
      }
    }
    return out;
  };

  // Pools available in the FAILOVER dropdown for a board: only same-algo as
  // that board's primary, excluding the primary itself. Returns [] if the
  // primary isn't set yet (UI disables the dropdown in that case).
  $scope.bsFailoverPoolsForBoard = function(boardId) {
    var bid = String(boardId);
    var slot = $scope.assignments && $scope.assignments[bid];
    var primary = slot && slot.primary;
    if (!primary || !$scope.savedPools || !$scope.savedPools.categories) return [];
    // Look up primary's algo and endpoint. Failover must be a different
    // stratum endpoint, even if username/password differ.
    var primaryAlgo = null;
    var primaryEndpoint = '';
    var primaryPool = $scope.bsPoolById(primary);
    var primaryCat = $scope.bsPoolCategoryById(primary);
    if (primaryPool) {
      primaryAlgo = bsSavedPoolAlgorithm(primaryPool, primaryCat);
      primaryEndpoint = $scope.bsPoolEndpointKey(primaryPool);
    }
    if (!primaryAlgo) return [];
    // Collect all same-algo pools in the user-selected failover category,
    // dropping the primary itself.
    var catId = $scope.bsEffectiveCategory(bid, 'failover');
    var targetCat = $scope.bsCategoryById(catId);
    var inCat = $scope.bsPoolsInCategory(catId);
    var out = [];
    for (var i = 0; i < inCat.length; i++) {
      if (inCat[i].id !== primary &&
          bsSavedPoolAlgorithm(inCat[i], targetCat) === primaryAlgo &&
          (!primaryEndpoint || $scope.bsPoolEndpointKey(inCat[i]) !== primaryEndpoint)) {
        out.push(inCat[i]);
      }
    }
    return out;
  };

  // True if the board has a primary pool set (so the failover dropdown should
  // be enabled). Used by the partial's ng-disabled binding.
  $scope.bsHasPrimary = function(boardId) {
    var slot = $scope.assignments && $scope.assignments[String(boardId)];
    return !!(slot && slot.primary);
  };

  // True if any board has currently failed-over and is mining on this pool
  // (i.e. this pool is the *destination* of an active failover, not the
  // dead primary). Used to highlight the row yellow in the Pools table.
  $scope.bsPoolIsActiveFailover = function(poolNo) {
    var devs = $scope.status && $scope.status.devs;
    if (!devs) return false;
    for (var i = 0; i < devs.length; i++) {
      var d = devs[i];
      if (d && d.FailoverActive && d.EffectivePool === poolNo) return true;
    }
    return false;
  };

  // Pools-table filter predicate. Keep a pool visible if ANY of:
  //   - some board is currently routing to it (EffectivePool === POOL), OR
  //   - it's been administratively disabled (Status === 'Disabled') so the
  //     user can still see + re-enable it greyed out.
  // Hides backup pools that sgminer keeps stratum-subscribed (under
  // load-balance) but no board is actually consuming.
  $scope.bsPoolIsCurrentlyServing = function(p) {
    if (!p) return false;
    if (p.Status === 'Disabled') return true;
    var devs = $scope.status && $scope.status.devs;
    if (!devs) return false;
    for (var i = 0; i < devs.length; i++) {
      if (devs[i] && devs[i].EffectivePool === p.POOL) return true;
    }
    return false;
  };

  // Build the per-row list for the Pools table. A single physical pool may
  // appear TWICE — once as a board's primary (normal styling) and once as a
  // failover destination for a different board (yellow). Disabled pools
  // appear once with the muted/grey styling. This separates roles so the
  // user can see at a glance "AT1 is serving as both primary and failover".
  //
  // Keep this as cached scope data, not a function called by ng-repeat.
  // Returning fresh row objects during digest makes Angular's collection
  // watcher think the list changed forever, causing "$digest iterations
  // reached" on the main page.
  $scope.bsPoolRows = [];
  $scope.bsAllPoolsDisabled = false;
  $scope.bsRebuildPoolDisplayRows = function() {
    var pools = $scope.status && $scope.status.pools;
    var devs  = $scope.status && $scope.status.devs;
    if (!pools) {
      $scope.bsPoolRows = [];
      $scope.bsAllPoolsDisabled = false;
      return;
    }
    var rows = [];
    for (var i = 0; i < pools.length; i++) {
      var p = pools[i];
      if (!p) continue;
      if (p.Status === 'Disabled') {
        // Show the disabled row only when at least one of this pool's
        // primary-assigned boards is currently orphaned (EffectivePool < 0).
        // If failover absorbed every affected board, the row is just clutter.
        var orphans = [];
        if (devs) {
          for (var k = 0; k < devs.length; k++) {
            var d2 = devs[k];
            if (d2 && d2.PrimaryPool === p.POOL && (d2.EffectivePool === undefined || d2.EffectivePool < 0)) {
              orphans.push(d2.ID);
            }
          }
        }
        if (orphans.length > 0) rows.push({p: p, role: 'disabled', boards: orphans, key: p.POOL + ':disabled'});
        continue;
      }
      var primaryBoards = [];
      var failoverBoards = [];
      if (devs) {
        for (var j = 0; j < devs.length; j++) {
          var d = devs[j];
          if (!d || d.EffectivePool !== p.POOL) continue;
          if (d.FailoverActive) failoverBoards.push(d.ID);
          else primaryBoards.push(d.ID);
        }
      }
      if (primaryBoards.length)  rows.push({p: p, role: 'primary',  boards: primaryBoards, key: p.POOL + ':primary'});
      if (failoverBoards.length) rows.push({p: p, role: 'failover', boards: failoverBoards, key: p.POOL + ':failover'});
    }
    // Stable order by smallest board ID in the row, so bd0's row is always
    // first, bd1's next, etc. — regardless of which pool number is actually
    // hosting that board. Disabled (no-board) rows sink to the bottom.
    rows.sort(function (a, b) {
      var aDis = a.role === 'disabled', bDis = b.role === 'disabled';
      if (aDis && !bDis) return 1;
      if (bDis && !aDis) return -1;
      var aMin = (a.boards && a.boards.length) ? Math.min.apply(null, a.boards) : 999;
      var bMin = (b.boards && b.boards.length) ? Math.min.apply(null, b.boards) : 999;
      return aMin - bMin;
    });
    $scope.bsPoolRows = rows;
    $scope.bsAllPoolsDisabled = rows.length > 0;
    for (var r = 0; r < rows.length; r++) {
      if (rows[r].role !== 'disabled') {
        $scope.bsAllPoolsDisabled = false;
        break;
      }
    }
  };
  $scope.$watch('status.pools', function() {
    $scope.bsRebuildPoolDisplayRows();
  });
  $scope.$watch('status.devs', function() {
    $scope.bsRebuildPoolDisplayRows();
  });

  // Live failover state for a specific board (drives the per-board chart's
  // FAILOVER chip). Reads status.devs which updates on the fast tick cycle,
  // not the 60s hashrate-history poll.
  $scope.bsBoardFailoverActive = function(boardId) {
    var devs = $scope.status && $scope.status.devs;
    if (!devs) return false;
    var bid = parseInt(boardId, 10);
    for (var i = 0; i < devs.length; i++) {
      var d = devs[i];
      if (d && d.ID === bid) return !!d.FailoverActive;
    }
    return false;
  };

  $scope.bsBoardExperimentalClockIndex = function(boardId) {
    var devs = ($scope.status && $scope.status.devs) || [];
    for (var i = 0; i < devs.length; i++) {
      if (devs[i] && devs[i].ID === Number(boardId)) return !!devs[i].ExperimentalClock;
    }
    return false;
  };

  $scope.bsBoardHashrate = function(boardId) {
    if (!$scope.status || !$scope.status.minerUp) return 0;
    var devs = ($scope.status && $scope.status.devs) || [];
    for (var i = 0; i < devs.length; i++) {
      var dev = devs[i];
      if (!dev || dev.ID !== Number(boardId)) continue;
      if (dev.Enabled === 'N' || (dev.EffectivePool != null && dev.EffectivePool < 0)) return 0;
      var rate = dev.EstimatedHashrate;
      return typeof rate === 'number' && isFinite(rate) && rate >= 0 ? rate : null;
    }
    return null;
  };

  $scope.bsAcceptedCoverage = function(device, window) {
    var seconds = device && device['Accepted' + window + 'Seconds'];
    var target = window === '15m' ? 15 : 60;
    if (!seconds) return 'Waiting for accepted work';
    if (seconds >= target * 60) return '';
    return (seconds / 60).toFixed(1) + ' / ' + target + ' min sampled (partial window)';
  };

  $scope.bsEstimateTitle = function(device) {
    if (!device) return '';
    if (device.EstimatedHashrate == null) {
      return (device.EstimateSource === 'Mixed algorithms') ? 'Mixed algorithms' : '';
    }
    var src = (typeof device.EstimateSource === 'string' && device.EstimateSource) ? device.EstimateSource : 'Model';
    var stage = (typeof device.EstimateStage === 'string' && device.EstimateStage)
      ? ' (' + (device.EstimateStage === '4w' ? '4w finalized' : device.EstimateStage) + ')'
      : '';
    return src + stage;
  };

  $scope.bsEstimateAriaLabel = function(device) {
    if (!device || device.EstimatedHashrate == null) {
      return (device && device.EstimateSource === 'Mixed algorithms')
        ? 'Estimated hashrate unavailable — Mixed algorithms'
        : 'Estimated hashrate unavailable';
    }
    var rate = Number(device.EstimatedHashrate);
    var rateText = (isFinite(rate) && rate >= 0)
      ? (rate >= 1000 ? (rate / 1000).toFixed(2) + ' Gh/s' : rate.toFixed(2) + ' Mh/s')
      : 'unavailable';
    var detail = $scope.bsEstimateTitle(device);
    return 'Estimate ' + rateText + (detail ? ' — ' + detail : '');
  };

  // Live effective-pool name for a board, looked up via the live status.devs
  // EffectivePool number → status.pools[i].URL → saved-pool name. Used in
  // the per-board hashrate card so the displayed pool flips to the failover
  // pool the moment sgminer routes a board there, instead of waiting up to
  // 60s for the next recorder sample.
  $scope.bsBoardCurrentPoolName = function(boardId) {
    var devs = $scope.status && $scope.status.devs;
    var pools = $scope.status && $scope.status.pools;
    if (!devs || !pools) return null;
    var bid = parseInt(boardId, 10);
    var dev = null;
    for (var i = 0; i < devs.length; i++) {
      if (devs[i] && devs[i].ID === bid) { dev = devs[i]; break; }
    }
    if (!dev) return null;
    var effNo = dev.EffectivePool;
    if (effNo === undefined || effNo === null || effNo < 0) return null;
    var pool = null;
    for (var j = 0; j < pools.length; j++) {
      if (pools[j] && pools[j].POOL === effNo) { pool = pools[j]; break; }
    }
    if (!pool) return null;
    // Strip the "quota:N;" / "http://" prefixes sgminer adds to the URL,
    // then look up by cleaned URL in savedPools for the user-friendly name.
    var url = String(pool.URL || '').replace(/^https?:\/\//, '').replace(/^quota:\d+;/, '');
    if ($scope.savedPools && $scope.savedPools.categories) {
      for (var c = 0; c < $scope.savedPools.categories.length; c++) {
        var cat = $scope.savedPools.categories[c];
        var ps = (cat && cat.pools) || [];
        for (var k = 0; k < ps.length; k++) {
          if (ps[k] && ps[k].url === url) return ps[k].name || url;
        }
      }
    }
    return pool.Name || url;
  };

  $scope.bsTempState = {};
  $scope.bsTempConfig = {enabled: true, disable_at: 80, recover_at: 70};

  $scope.bsLoadTempState = function() {
    $http.get('f_blakestream.php?action=load_temp_state').success(function(d) {
      if (d) {
        if (d.state) $scope.bsTempState = d.state;
        if (d.config) $scope.bsTempConfig = d.config;
      }
    });
  };

  $scope.bsBoardDisabled = function(boardId) {
    var s = $scope.bsTempState && $scope.bsTempState[String(boardId)];
    return !!(s && s.disabled);
  };
  $scope.bsBoardDisabledReason = function(boardId) {
    var s = $scope.bsTempState && $scope.bsTempState[String(boardId)];
    return (s && s.reason) || '';
  };

  $scope.bsStatusClockProfiles = [];
  $scope.bsStatusProfileId = '';
  $scope.bsStatusProfileApplying = false;
  $scope.bsStatusProfileRestarting = {active: false, name: '', preSession: '', sawDown: false};
  var bsStatusRestartTimer = null;
  var bsStatusDestroyed = false;
  var bsStatusOwnsRestartUi = false;
  function bsSyncStatusProfileRestartUi() {
    if (bsStatusDestroyed || !$scope.bsRestartUi) return;
    var want = !!($scope.bsStatusProfileApplying || ($scope.bsStatusProfileRestarting && $scope.bsStatusProfileRestarting.active));
    if (want) {
      $scope.bsRestartUi.statusProfile = true;
      bsStatusOwnsRestartUi = true;
    } else if (bsStatusOwnsRestartUi) {
      $scope.bsRestartUi.statusProfile = false;
      bsStatusOwnsRestartUi = false;
    }
  }
  $scope.bsClearStatusProfileRestarting = function() {
    if (bsStatusRestartTimer && typeof $timeout === 'function' && $timeout.cancel) {
      $timeout.cancel(bsStatusRestartTimer);
    }
    bsStatusRestartTimer = null;
    if ($scope.bsStatusProfileRestarting) {
      $scope.bsStatusProfileRestarting.active = false;
      $scope.bsStatusProfileRestarting.preSession = '';
      $scope.bsStatusProfileRestarting.sawDown = false;
    }
    bsSyncStatusProfileRestartUi();
  };
  $scope.bsStatusProfileConfirm = {
    open: false,
    profileId: '',
    name: '',
    includeAssignments: false,
    experimental: false,
    boards: [],
    temps: '',
    fan: ''
  };

  $scope.bsCancelStatusProfileConfirm = function() {
    if (!$scope.bsStatusProfileConfirm || $scope.bsStatusProfileApplying) return;
    $scope.bsStatusProfileConfirm.open = false;
  };

  $scope.bsStatusProfileAlgoTag = function(algo) {
    var a = String(algo || '').trim().toLowerCase();
    var map = {blake256r8: 'BLC', blakecoin: 'BLC', decred: 'DCR', blake256r14: 'DCR', sia: 'SIA', lbry: 'LBC', pascal: 'PASC'};
    return map[a] || (a ? a.toUpperCase() : 'Idle');
  };

  $scope.bsStatusProfileSwitcherVisible = function() {
    var fw = $scope.status && $scope.status.firmware;
    var clocksOk = !!($scope.settings && $scope.settings.userAdjustableClocks) &&
      (!fw || fw.clocks_supported !== false);
    return clocksOk &&
      typeof $scope.bsMixedAlgorithmsAllowed === 'function' &&
      $scope.bsMixedAlgorithmsAllowed() &&
      angular.isArray($scope.bsStatusClockProfiles) &&
      $scope.bsStatusClockProfiles.length > 0;
  };

  $scope.bsStatusProfileOptionLabel = function(p) {
    if (!p) return '';
    var indices = angular.isArray(p.clock_indices) && p.clock_indices.length === 3 ? p.clock_indices : [30, 30, 30];
    if (p.include_assignments && p.board_assignments) {
      var parts = [];
      for (var i = 0; i < 3; i++) {
        var slot = p.board_assignments[String(i)];
        if (slot && slot.primary) {
          parts.push($scope.bsStatusProfileAlgoTag(slot.algo) + ':' + indices[i]);
        } else {
          parts.push('Idle');
        }
      }
      return p.name + ' (' + parts.join(' / ') + ')';
    }
    var idxText = p.experimental ? ('Idx ' + (p.scope === 'global' ? indices[0] : indices.join('/'))) : 'Idx 30';
    return p.name + ' (' + idxText + ')';
  };

  $scope.bsApplyStatusProfile = function() {
    if (!$scope.bsStatusProfileId || $scope.bsStatusProfileApplying ||
        ($scope.bsStatusProfileRestarting && $scope.bsStatusProfileRestarting.active)) return;
    var profile = null;
    for (var i = 0; i < $scope.bsStatusClockProfiles.length; i++) {
      if ($scope.bsStatusClockProfiles[i] && $scope.bsStatusClockProfiles[i].id === $scope.bsStatusProfileId) {
        profile = $scope.bsStatusClockProfiles[i];
        break;
      }
    }
    if (!profile) return;
    if (profile.include_assignments && !$scope.bsMixedAlgorithmsAllowed()) {
      Alertify.log.error('Board pool/algorithm profiles require Custom V2 firmware.');
      return;
    }
    var indices = angular.isArray(profile.clock_indices) && profile.clock_indices.length === 3 ? profile.clock_indices : [30, 30, 30];
    var missing = [];
    var boards = [];
    for (var b = 0; b < 3; b++) {
      var bid = String(b);
      if (profile.include_assignments && profile.board_assignments) {
        var slot = profile.board_assignments[bid];
        if (slot && slot.primary) {
          var livePool = $scope.bsPoolById ? $scope.bsPoolById(slot.primary) : null;
          if ($scope.savedPools && angular.isArray($scope.savedPools.categories) && !livePool) {
            missing.push('Board ' + b + ' (' + (slot.pool_name || slot.primary) + ')');
          }
          var pLabel = (livePool && livePool.name) || slot.pool_name || slot.primary;
          var aLabel = bsPoolAlgorithmLabel(slot.algo || (livePool && livePool.algo) || '');
          boards.push({board: b, idle: false, pool: pLabel, algo: aLabel, index: indices[b]});
        } else {
          boards.push({board: b, idle: true, pool: '', algo: '', index: indices[b]});
        }
      } else {
        boards.push({board: b, idle: false, pool: '', algo: '', index: indices[b]});
      }
    }
    if (missing.length) {
      Alertify.log.error('Saved pool missing for ' + missing.join(', ') + '. Re-save profile in Miner -> Clocks & Fan.');
      return;
    }
    var fanSummary = profile.fan_mode === 'manual'
      ? ('Manual Fan ' + (profile.manual_fan || 70) + '%')
      : (profile.fan_mode === 'auto'
          ? ('Auto Fan ' + profile.fan_min + '% @ ' + profile.fan_target + '\u00b0C \u2192 100% @ ' + profile.fan_full + '\u00b0C')
          : ('Fan curve ' + profile.fan_min + '% @ ' + profile.fan_target + '\u00b0C \u2192 100% @ ' + profile.fan_full + '\u00b0C'));

    $scope.bsStatusProfileConfirm = {
      open: true,
      profileId: profile.id,
      name: profile.name,
      includeAssignments: !!profile.include_assignments,
      experimental: !!profile.experimental,
      boards: boards,
      temps: profile.recover + ' / ' + profile.cutoff + ' \u00b0C',
      fan: fanSummary
    };
  };

  $scope.bsConfirmStatusProfile = function() {
    var pending = $scope.bsStatusProfileConfirm;
    if (!pending || !pending.open || !pending.profileId || $scope.bsStatusProfileApplying) return;
    var profileId = pending.profileId;
    var profileName = pending.name;
    var includeAssignments = !!pending.includeAssignments;
    var preSession = ($scope.status && $scope.status.minerSession) || '';
    var preMinerUp = !!($scope.status && $scope.status.minerUp === true);
    $scope.bsStatusProfileApplying = true;
    bsSyncStatusProfileRestartUi();
    $http.post('f_blakestream.php?action=apply_clock_profile', {
      id: profileId,
      apply_assignments: includeAssignments
    }).success(function(d) {
      var appliedSettings = (d && d.ok)
        ? ((d.applied_settings && typeof d.applied_settings === 'object') ? d.applied_settings : d.settings)
        : null;
      if (appliedSettings && $scope.settings) {
        var profileSettingKeys = [
          'userAutoFan', 'userAutoFanMin', 'userAutoFanTarget',
          'userAutoFanMidTemp', 'userAutoFanMidFan', 'userAutoFanFull'
        ];
        for (var pk = 0; pk < profileSettingKeys.length; pk++) {
          var sKey = profileSettingKeys[pk];
          if (!Object.prototype.hasOwnProperty.call(appliedSettings, sKey)) continue;
          $scope.settings[sKey] = appliedSettings[sKey];
          if (typeof $scope.bsSaveUserSettingsBaselineField === 'function') {
            $scope.bsSaveUserSettingsBaselineField(sKey);
          } else if (sKey === 'userAutoFan' && $scope.settingsFeatures) {
            $scope.settingsFeatures.userAutoFan = !!appliedSettings.userAutoFan;
          }
        }
      }
      if (bsStatusDestroyed) return;
      $scope.bsStatusProfileApplying = false;
      bsSyncStatusProfileRestartUi();
      $scope.bsCancelStatusProfileConfirm();
      if (!d || !d.ok) {
        Alertify.log.error((d && d.error) || 'Failed to apply profile');
        return;
      }
      var serverIdleKnown = (typeof d.all_boards_idle === 'boolean');
      var appliedAllIdle = serverIdleKnown ? d.all_boards_idle : false;
      if (d.assignments) {
        var hasBoardKeys = Object.prototype.hasOwnProperty.call(d.assignments, '0') ||
          Object.prototype.hasOwnProperty.call(d.assignments, '1') ||
          Object.prototype.hasOwnProperty.call(d.assignments, '2');
        $scope.assignments = $scope.bsCoerceAssignments(d.assignments);
        $scope.bsAssignmentsOriginal = angular.copy($scope.assignments);
        $scope.bsAssignmentsDirty = false;
        $scope.bsRebuildBoardCategories();
        if (!serverIdleKnown && hasBoardKeys) {
          appliedAllIdle = ['0', '1', '2'].every(function(bid) {
            var slot = $scope.assignments[bid];
            return !(slot && slot.primary);
          });
        }
      } else if (!serverIdleKnown && !includeAssignments && $scope.assignments &&
          (Object.prototype.hasOwnProperty.call($scope.assignments, '0') ||
           Object.prototype.hasOwnProperty.call($scope.assignments, '1') ||
           Object.prototype.hasOwnProperty.call($scope.assignments, '2'))) {
        appliedAllIdle = ['0', '1', '2'].every(function(bid) {
          var slot = $scope.assignments[bid];
          return !(slot && slot.primary);
        });
      }
      $scope.bsClearStatusProfileRestarting();
      if (d.restarted === false) {
        var pendingMsg = d.message || ('Profile saved: ' + profileName + (d.restart_pending ? ' (miner restart pending)' : ' (miner not restarted)'));
        if (Alertify.log && typeof Alertify.log.create === 'function') {
          Alertify.log.create('warning', pendingMsg);
        } else if (Alertify.log && typeof Alertify.log.log === 'function') {
          Alertify.log.log(pendingMsg);
        } else if (Alertify.log && typeof Alertify.log.error === 'function') {
          Alertify.log.error(pendingMsg);
        }
      } else if (appliedAllIdle) {
        Alertify.log.success('Profile applied: ' + profileName + ' (all boards idle)');
      } else {
        $scope.bsStatusProfileRestarting = {active: true, name: profileName, preSession: preSession, sawDown: !preMinerUp};
        bsSyncStatusProfileRestartUi();
        if (typeof $timeout === 'function') {
          bsStatusRestartTimer = $timeout(function() {
            bsStatusRestartTimer = null;
            $scope.bsClearStatusProfileRestarting();
          }, 25000);
        }
        if (typeof bsCheckStatusProfileRestartDone === 'function') bsCheckStatusProfileRestartDone();
        Alertify.log.success('Profile applied: ' + profileName + ' (miner restarting)');
      }
      $scope.bsLoadStatusPools();
    }).error(function(d) {
      if (bsStatusDestroyed) return;
      $scope.bsStatusProfileApplying = false;
      bsSyncStatusProfileRestartUi();
      $scope.bsCancelStatusProfileConfirm();
      Alertify.log.error((d && d.error) || 'Failed to apply profile');
    });
  };

  $scope.bsLoadStatusPools = function() {
    $http.get('f_blakestream.php?action=load_pools').success(function(d) {
      if (d && d.categories) {
        $scope.savedPools = d;
        $scope.bsRebuildBoardCategories();
      }
    });
    $http.get('f_blakestream.php?action=load_assignments').success(function(d) {
      if (d) {
        $scope.assignments = $scope.bsCoerceAssignments(d);
        $scope.bsAssignmentsOriginal = angular.copy($scope.assignments);
        $scope.bsAssignmentsDirty = false;
        $scope.bsRebuildBoardCategories();
      }
    });
    $http.get('f_blakestream.php?action=load_clock_profiles').success(function(d) {
      $scope.bsStatusClockProfiles = (d && angular.isArray(d.profiles)) ? d.profiles : [];
      var found = false;
      for (var i = 0; i < $scope.bsStatusClockProfiles.length; i++) {
        if ($scope.bsStatusClockProfiles[i] && $scope.bsStatusClockProfiles[i].id === $scope.bsStatusProfileId) {
          found = true; break;
        }
      }
      if (!found) {
        $scope.bsStatusProfileId = '';
        $scope.bsCancelStatusProfileConfirm();
      }
    });
    $scope.bsLoadTempState();
  };
  $scope.bsLoadStatusPools();

  // Refresh temp state on each tick (piggybacks on the existing timer)
  var bsStatusOnThemeChanged = function() {
    var phase = $scope.$root && $scope.$root.$$phase;
    if ($scope.$$phase || phase) $scope.$evalAsync();
    else $scope.$apply();
  };
  var bsStatusOnKeyDown = function(e) {
    if ((e.key === 'Escape' || e.keyCode === 27) &&
        !$scope.bsStatusProfileApplying &&
        $scope.bsStatusProfileConfirm && $scope.bsStatusProfileConfirm.open) {
      var phase = $scope.$root && $scope.$root.$$phase;
      if ($scope.$$phase || phase) $scope.bsCancelStatusProfileConfirm();
      else $scope.$apply(function() { $scope.bsCancelStatusProfileConfirm(); });
    }
  };
  function bsCheckStatusProfileRestartDone() {
    var r = $scope.bsStatusProfileRestarting;
    if (!r || !r.active) return;
    var st = $scope.status || {};
    if (st.minerUp === false || st.minerDown === true) {
      r.sawDown = true;
      return;
    }
    var curSession = st.minerSession || '';
    if (st.minerUp === true) {
      if (r.preSession && curSession) {
        if (curSession !== r.preSession) $scope.bsClearStatusProfileRestarting();
        else r.sawDown = false;
      } else if (r.sawDown) {
        $scope.bsClearStatusProfileRestarting();
      }
    }
  }
  $scope.$watch('status.minerSession', bsCheckStatusProfileRestartDone);
  $scope.$watch('status.minerUp', bsCheckStatusProfileRestartDone);
  $scope.$watch('status.minerDown', bsCheckStatusProfileRestartDone);
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('bsThemeChanged', bsStatusOnThemeChanged);
  }
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', bsStatusOnKeyDown);
  }
  $scope.$on('$destroy', function(){
    bsStatusDestroyed = true;
    $scope.bsClearStatusProfileRestarting();
    if (bsStatusOwnsRestartUi && $scope.bsRestartUi) {
      $scope.bsRestartUi.statusProfile = false;
    }
    bsStatusOwnsRestartUi = false;
    if (typeof window !== 'undefined' && window.removeEventListener) {
      window.removeEventListener('bsThemeChanged', bsStatusOnThemeChanged);
    }
    if (typeof document !== 'undefined' && document.removeEventListener) {
      document.removeEventListener('keydown', bsStatusOnKeyDown);
    }
  });
  var origTick = $scope.tick;
  if (typeof origTick === 'function') {
    $scope.tick = function(once, all) {
      $scope.bsLoadTempState();
      return origTick(once, all);
    };
  }

  // Flat list of saved pools, used by the per-board dropdown
  $scope.bsFlatPools = function() {
    var out = [];
    if (!$scope.savedPools || !$scope.savedPools.categories) return out;
    $scope.savedPools.categories.forEach(function(cat) {
      (cat.pools || []).forEach(function(p) {
        out.push({id: p.id, name: p.name, category: cat.name});
      });
    });
    return out;
  };

  // Per-board pool dropdown change — defer the save. The user batches up
  // multiple changes and clicks "Apply changes" below the table to commit.
  // When the primary changes, silently clear the existing failover if its
  // algo no longer matches the new primary's algo.
  $scope.bsAssignBoard = function(boardId, lane) {
    lane = (lane === 'failover') ? 'failover' : 'primary';
    var bid = String(boardId);
    var sameEndpoint = function(primaryId, failoverId) {
      var primaryPool = $scope.bsPoolById(primaryId);
      var failoverPool = $scope.bsPoolById(failoverId);
      var primaryEndpoint = $scope.bsPoolEndpointKey(primaryPool);
      var failoverEndpoint = $scope.bsPoolEndpointKey(failoverPool);
      return primaryEndpoint && failoverEndpoint && primaryEndpoint === failoverEndpoint;
    };
    if (lane === 'primary') {
      var slot = $scope.assignments && $scope.assignments[bid];
      if (slot && slot.failover) {
        var primaryPool = $scope.bsPoolById(slot.primary);
        var failoverPool = $scope.bsPoolById(slot.failover);
        if (!primaryPool ||
            (failoverPool &&
             bsSavedPoolAlgorithm(primaryPool, $scope.bsPoolCategoryById(slot.primary)) !==
             bsSavedPoolAlgorithm(failoverPool, $scope.bsPoolCategoryById(slot.failover))) ||
            sameEndpoint(slot.primary, slot.failover)) {
          slot.failover = null;
          $scope.boardCategories.failover[bid] = '';
        }
      }
    } else if (lane === 'failover') {
      var failoverSlot = $scope.assignments && $scope.assignments[bid];
      if (failoverSlot && failoverSlot.primary && failoverSlot.failover &&
          sameEndpoint(failoverSlot.primary, failoverSlot.failover)) {
        failoverSlot.failover = null;
        Alertify.log.error('Failover must use a different stratum endpoint than the main pool');
      }
    }
    $scope.bsAssignmentsDirty = true;
  };

  // Apply all pending board assignment changes at once.
  $scope.bsApplyAssignments = function() {
    if (!$scope.assignments || $scope.bsAssignmentAlgorithmWarning()) return;
    $http.post('f_blakestream.php?action=save_assignments', $scope.assignments)
      .success(function(d) {
        if (d.ok) {
          if (d.assignments) {
            $scope.assignments = $scope.bsCoerceAssignments(d.assignments);
            $scope.bsRebuildBoardCategories();
          }
          $scope.bsAssignmentsOriginal = angular.copy($scope.assignments);
          $scope.bsAssignmentsDirty = false;
          $scope.bsClearPrimaryEditors();
          if (d.sanitized_failovers) {
            Alertify.log.log('Removed failover using the same stratum endpoint as main pool');
          }
          var autoClockNote = '';
          if (d.clock_rules_applied && typeof d.clock_rules_applied === 'object') {
            var acParts = [];
            ['0', '1', '2'].forEach(function(bid) {
              var m = d.clock_rules_applied[bid];
              if (m && m.index) acParts.push('B' + bid + ' Idx ' + m.index);
            });
            if (acParts.length) autoClockNote = ' · Auto-clock: ' + acParts.join(', ');
          }
          if (d.restarted === false) Alertify.log.log((d.message || 'Assignments saved; miner restart pending') + autoClockNote);
          else Alertify.log.success('Assignments saved, miner restarting' + autoClockNote);
        } else {
          Alertify.log.error('Save failed: ' + (d.error || 'unknown'));
        }
      })
      .error(function(d) {
        Alertify.log.error(d && d.error || 'Failed to save assignments');
      });
  };

  // Revert pending changes back to the last-saved snapshot.
  $scope.bsRevertAssignments = function() {
    if (!$scope.bsAssignmentsOriginal) return;
    $scope.assignments = angular.copy($scope.bsAssignmentsOriginal);
    $scope.bsRebuildBoardCategories();
    $scope.bsAssignmentsDirty = false;
    $scope.bsClearPrimaryEditors();
  };

  // Helper to look up the pool name for a given pool id (used in templates)
  $scope.bsPoolName = function(pid) {
    if (!pid) return '— idle —';
    var pools = $scope.bsFlatPools();
    for (var i = 0; i < pools.length; i++) {
      if (pools[i].id === pid) return pools[i].name;
    }
    return '(deleted)';
  };

  // Restart all (used by the global Restart button on the Status page)
  $scope.bsRestart = function() {
    $http.post('f_blakestream.php?action=restart', {}).success(function(d) {
      if (d.ok && d.restarted === false) Alertify.log.log(d.message || 'Miner restart pending');
      else if (d.ok) Alertify.log.success('Miner restarting');
      else Alertify.log.error('Restart failed: ' + (d.error || 'unknown'));
    }).error(function(d) {
      Alertify.log.error(d && d.error || 'Restart failed');
    });
  };

  // Match a sgminer-API pool object back to one of our saved pools.
  // sgminer prefixes the URL with `http://quota:N;` (see cleanPoolUrl filter),
  // so we strip those before comparing.
  $scope.bsFindSavedByUrl = function(sgPool) {
    if (!sgPool || !sgPool.URL) return null;
    var cleanUrl = sgPool.URL.replace(/^https?:\/\//, '').replace(/^quota:\d+;/, '');
    if (!$scope.savedPools || !$scope.savedPools.categories) return null;
    for (var c = 0; c < $scope.savedPools.categories.length; c++) {
      var cat = $scope.savedPools.categories[c];
      for (var p = 0; p < (cat.pools || []).length; p++) {
        if (cat.pools[p].url === cleanUrl) return cat.pools[p];
      }
    }
    return null;
  };

  // SWITCH TO button: assign ALL 3 boards to this pool as their primary.
  // Preserves existing failover assignments (cleared only if wrong-algo).
  $scope.bsSwitchAllToPool = function(sgPool) {
    var match = $scope.bsFindSavedByUrl(sgPool);
    if (!match) {
      Alertify.log.error('Could not find saved pool matching this row');
      return;
    }
    $scope.assignments = $scope.assignments || {};
    ['0','1','2'].forEach(function(b) {
      if (!$scope.assignments[b]) $scope.assignments[b] = {primary: null, failover: null};
      $scope.assignments[b].primary = match.id;
      $scope.bsAssignBoard(b, 'primary');  // re-validate failover algo
    });
    $scope.bsApplyAssignments();
  };

  // DISABLE button: any board currently using this pool (as primary OR failover)
  // gets that lane cleared.
  $scope.bsDisablePool = function(sgPool) {
    var match = $scope.bsFindSavedByUrl(sgPool);
    if (!match) {
      Alertify.log.error('Could not find saved pool matching this row');
      return;
    }
    var changed = 0;
    $scope.assignments = $scope.assignments || {};
    ['0','1','2'].forEach(function(b) {
      var slot = $scope.assignments[b];
      if (!slot) return;
      if (slot.primary === match.id)  { slot.primary  = null; changed++; }
      if (slot.failover === match.id) { slot.failover = null; changed++; }
    });
    if (changed === 0) {
      Alertify.log.log('No boards were using ' + match.name);
      return;
    }
    $http.post('f_blakestream.php?action=save_assignments', $scope.assignments)
      .success(function(d) {
        if (d.ok && d.restarted === false) Alertify.log.log(d.message || 'Assignments saved; miner restart pending');
        else if (d.ok) Alertify.log.success('Disabled ' + match.name + ' on ' + changed + ' board(s)');
        else Alertify.log.error('Save failed: ' + (d.error || 'unknown'));
      });
  };

  $scope.cgminer = function(command,parameter) {
    $scope.tick();

    var execute = function(){
        var cmd = command || 'summary', param = parameter || '';
        var reads = ['summary', 'devs', 'pools', 'stats', 'version', 'config', 'coin', 'check'];
        var request = reads.indexOf(cmd) >= 0
          ? $http.get('f_miner.php?command=' + encodeURIComponent(cmd))
          : $http.post('f_miner.php', {command:cmd, parameter:param});
        request.success(function(d){
            if(d.info){
                angular.forEach(d.info, function(v,k) {Alertify.log.create(v.type, v.text);});
            }
            $scope.tick();
        });
    }
    $timeout(execute, 1000);
  };


})


.controller('CtrlMiner', function($scope,$http,$timeout,$window) {
  $scope.status.extra=true;
  $scope.bsMinerTab = $scope.bsViewTab('miner');
  $scope.$on('bsViewTabsReset', function() {
    $scope.bsMinerTab = $scope.bsViewTab('miner');
    if (typeof $scope.bsSyncClockRestartUi === 'function') $scope.bsSyncClockRestartUi();
  });
  $scope.bsSelectMinerTab = function(tab) {
    if (['pools', 'clocks', 'sgminer'].indexOf(tab) < 0) return;
    $scope.bsMinerTab = tab;
    $scope.bsRememberViewTab('miner', tab);
    if (typeof $scope.bsSyncClockRestartUi === 'function') $scope.bsSyncClockRestartUi();
    if (tab === 'clocks') $scope.bsDefaultPartialClockMode();
    else {
      if (typeof $scope.bsCancelClockSettingsSave === 'function') $scope.bsCancelClockSettingsSave();
      if (typeof $scope.bsCancelDeleteClockProfile === 'function') $scope.bsCancelDeleteClockProfile();
      if (typeof $scope.bsCancelClockProfileApply === 'function') $scope.bsCancelClockProfileApply();
      if (typeof $scope.bsCancelClockRulesApply === 'function') $scope.bsCancelClockRulesApply();
    }
    if (tab !== 'pools') {
      if (typeof $scope.bsCancelPoolActionConfirm === 'function') $scope.bsCancelPoolActionConfirm();
      if (typeof $scope.bsCancelDeleteCategory === 'function') $scope.bsCancelDeleteCategory();
      else $scope.confirmDeleteCategoryId = null;
    }
    if (tab !== 'sgminer' && typeof $scope.bsCancelOptionRemove === 'function') {
      $scope.bsCancelOptionRemove();
    }
  };

  $scope.bsClockControlsEnabled = function() {
    var firmware = $scope.devFirmware && $scope.devFirmware.status;
    var fwAllows = !firmware || firmware.clocks_supported === true ||
      (firmware.clocks_supported === undefined && firmware.custom_active === true);
    return !!($scope.settings && $scope.settings.userAdjustableClocks && fwAllows);
  };

  $scope.cgminer = function(command,parameter) {
    $scope.tick();

    var execute = function(){
      var cmd = command || 'summary', param = parameter || '';
      var reads = ['summary', 'devs', 'pools', 'stats', 'version', 'config', 'coin', 'check'];
      var request = reads.indexOf(cmd) >= 0
        ? $http.get('f_miner.php?command=' + encodeURIComponent(cmd))
        : $http.post('f_miner.php', {command:cmd, parameter:param});
      request.success(function(d){
        if(d.info){
          angular.forEach(d.info, function(v,k) {Alertify.log.create(v.type, v.text);});
        }
        $scope.tick();
      });
    }
    $timeout(execute, 1000);
  };

 $scope.cgminerHardCtl = function(command) {
    $scope.tick();

    var execute = function(){
      $http.post('f_blakestream.php?action=restart', {}).success(function(d){
        if(d.info){
          angular.forEach(d.info, function(v,k) {Alertify.log.create(v.type, v.text);});
        }
        $scope.tick();
      });
    }
    $timeout(execute, 1000);
  };

  $scope.poolAdd = function(a) {
    a = a || {};
    $scope.pools.push(a);
    $scope.poolForm.$setDirty()
  };
  $scope.poolRemove = function(index) {
    $scope.pools.splice(index,1);
    $scope.poolForm.$setDirty()
  };
  $scope.poolSave = function() {
    $scope.sync('pools',$scope.pools,1);
    $scope.poolForm.$setPristine();
  };
  $scope.poolBack = function() {
    $scope.sync('pools',0,1);
    $scope.poolForm.$setPristine();
  };

  // ============================================================================
  // Blakestream-GaintB: saved-pools / categories / board-assignments
  // Talks to f_blakestream.php (separate from f_settings.php to keep additive
  // code isolated from upstream Scripta).
  // ============================================================================

  $scope.savedPools = {categories: []};
  $scope.bsCollapsedPoolCategories = Object.create(null);
  $scope.bsTogglePoolCategory = function(id) {
    if ($scope.bsSuppressNextCategoryClick) {
      $scope.bsSuppressNextCategoryClick = false;
      return;
    }
    if ($scope.bsCollapsedPoolCategories[id]) delete $scope.bsCollapsedPoolCategories[id];
    else $scope.bsCollapsedPoolCategories[id] = true;
  };
  $scope.assignments = {};
  $scope.editingPool = null;
  $scope.editingCategory = null;
  $scope.categoryDraft = null;
  $scope.confirmDeleteCategoryId = null;
  $scope.bsCategoryDrag = {active: false, fromIndex: -1, dropSlot: -1};
  $scope.bsSuppressNextCategoryClick = false;
  $scope.bsPoolDrag = {active: false, catId: null, fromIndex: -1, dropSlot: -1};
  $scope.bsSuppressNextPoolClick = false;
  $scope.bsPoolAlgorithms = BS_POOL_ALGORITHMS;
  $scope.newCategoryName = '';
  $scope.newCategoryAlgo = '';
  $scope.newCategoryAlgoOpen = false;
  $scope.bsPoolOrderDirty = {};
  $scope.bsPoolSaveInProgress = false;

  var bsCategoryDragHoldTimer = null;
  var bsCategoryDragContainer = null;
  var bsCategoryDragStartX = 0;
  var bsCategoryDragStartY = 0;
  var bsCategoryDragMoved = false;

  var bsClearCategoryDragBodyClass = function() {
    if ($window && $window.document && $window.document.body && $window.document.body.classList) {
      $window.document.body.classList.remove('bs-dragging-category');
      $window.document.body.classList.remove('bs-dragging-category-moving');
    }
  };

  var bsCancelCategoryDrag = function(resetSuppress) {
    if (bsCategoryDragHoldTimer) {
      $timeout.cancel(bsCategoryDragHoldTimer);
      bsCategoryDragHoldTimer = null;
    }
    bsCategoryDragContainer = null;
    bsCategoryDragMoved = false;
    bsClearCategoryDragBodyClass();
    $scope.bsCategoryDrag.active = false;
    $scope.bsCategoryDrag.fromIndex = -1;
    $scope.bsCategoryDrag.dropSlot = -1;
    if (resetSuppress) $scope.bsSuppressNextCategoryClick = false;
    if ($window && $window.document && $window.document.removeEventListener) {
      $window.document.removeEventListener('mousemove', bsOnCategoryDragMove);
      $window.document.removeEventListener('mouseup', bsOnCategoryDragUp);
      $window.removeEventListener('blur', bsOnCategoryDragBlur);
    }
  };

  var bsComputeCategoryDropSlot = function(clientY) {
    if (!bsCategoryDragContainer) return -1;
    var items = bsCategoryDragContainer.querySelectorAll('.bs-pool-category');
    if (!items || !items.length) return -1;
    for (var i = 0; i < items.length; i++) {
      var rect = items[i].getBoundingClientRect();
      if (clientY < rect.top + (rect.height / 2)) {
        return i;
      }
    }
    return items.length;
  };

  var bsOnCategoryDragMove = function(ev) {
    if (!$scope.bsCategoryDrag.active) {
      // Cancel pending hold if the pointer drifts significantly before the hold fires
      if (Math.abs(ev.clientX - bsCategoryDragStartX) > 6 || Math.abs(ev.clientY - bsCategoryDragStartY) > 6) {
        if (bsCategoryDragHoldTimer) {
          $timeout.cancel(bsCategoryDragHoldTimer);
          bsCategoryDragHoldTimer = null;
        }
        bsCancelCategoryDrag(true);
      }
      return;
    }
    ev.preventDefault();
    if (!bsCategoryDragMoved && (Math.abs(ev.clientX - bsCategoryDragStartX) > 2 || Math.abs(ev.clientY - bsCategoryDragStartY) > 2)) {
      bsCategoryDragMoved = true;
      if ($window && $window.document && $window.document.body && $window.document.body.classList) {
        $window.document.body.classList.add('bs-dragging-category-moving');
      }
    }
    // Gentle auto-scroll near top/bottom edge of scrollable category list
    if (bsCategoryDragContainer) {
      var crect = bsCategoryDragContainer.getBoundingClientRect();
      if (ev.clientY < crect.top + 28) bsCategoryDragContainer.scrollTop -= 10;
      else if (ev.clientY > crect.bottom - 28) bsCategoryDragContainer.scrollTop += 10;
    }
    var nextSlot = bsComputeCategoryDropSlot(ev.clientY);
    if (nextSlot !== $scope.bsCategoryDrag.dropSlot) {
      $scope.$apply(function() {
        $scope.bsCategoryDrag.dropSlot = nextSlot;
      });
    }
  };

  var bsOnCategoryDragUp = function() {
    var wasActive = $scope.bsCategoryDrag.active;
    var fromIndex = $scope.bsCategoryDrag.fromIndex;
    var dropSlot = $scope.bsCategoryDrag.dropSlot;
    $scope.$apply(function() {
      bsCancelCategoryDrag(false);
      if (wasActive) {
        $scope.bsSuppressNextCategoryClick = true;
        $timeout(function() { $scope.bsSuppressNextCategoryClick = false; }, 0);
        if (fromIndex >= 0 && dropSlot >= 0 && dropSlot !== fromIndex && dropSlot !== fromIndex + 1) {
          var targetIndex = dropSlot > fromIndex ? dropSlot - 1 : dropSlot;
          $scope.bsReorderCategory(fromIndex, targetIndex);
        }
      }
    });
  };

  var bsOnCategoryDragBlur = function() {
    if (!$scope.bsCategoryDrag.active && !bsCategoryDragHoldTimer) return;
    $scope.$apply(function() {
      bsCancelCategoryDrag(true);
    });
  };

  $scope.bsCategoryDragMouseDown = function(cat, index, $event) {
    if (!$event || $event.button !== 0) return;
    if ($scope.bsPoolSaveInProgress) return;
    if ($scope.confirmDeleteCategoryId === (cat && cat.id)) return;
    var cats = ($scope.savedPools && $scope.savedPools.categories) || [];
    if (cats.length < 2) return;
    bsCancelCategoryDrag(true);
    bsCategoryDragStartX = $event.clientX;
    bsCategoryDragStartY = $event.clientY;
    var el = $event.currentTarget || $event.target;
    while (el && !(el.classList && el.classList.contains('bs-pool-categories'))) {
      el = el.parentNode;
    }
    bsCategoryDragContainer = el;
    if ($window && $window.document && $window.document.addEventListener) {
      $window.document.addEventListener('mousemove', bsOnCategoryDragMove);
      $window.document.addEventListener('mouseup', bsOnCategoryDragUp);
      $window.addEventListener('blur', bsOnCategoryDragBlur);
    }
    bsCategoryDragHoldTimer = $timeout(function() {
      bsCategoryDragHoldTimer = null;
      if ($scope.bsPendingEditCount && $scope.bsPendingEditCount() > 0) {
        Alertify.log.error('Update or cancel pending pool edits before reordering');
        bsCancelCategoryDrag(true);
        return;
      }
      $scope.confirmDeleteCategoryId = null;
      $scope.editingCategory = null;
      $scope.categoryDraft = null;
      $scope.bsCategoryDrag.active = true;
      $scope.bsCategoryDrag.fromIndex = index;
      $scope.bsCategoryDrag.dropSlot = index;
      if ($window && $window.document && $window.document.body && $window.document.body.classList) {
        $window.document.body.classList.add('bs-dragging-category');
      }
    }, 180);
  };

  $scope.bsCategoryDropClass = function(index) {
    if (!$scope.bsCategoryDrag.active) return '';
    var from = $scope.bsCategoryDrag.fromIndex;
    var slot = $scope.bsCategoryDrag.dropSlot;
    var cats = ($scope.savedPools && $scope.savedPools.categories) || [];
    if (slot < 0 || slot === from || slot === from + 1) return '';
    if (slot < cats.length && slot === index) return 'before';
    if (slot === cats.length && index === cats.length - 1) return 'after';
    return '';
  };

  var bsPoolDragHoldTimer = null;
  var bsPoolDragListEl = null;
  var bsPoolDragScrollEl = null;
  var bsPoolDragStartX = 0;
  var bsPoolDragStartY = 0;
  var bsPoolDragMoved = false;

  var bsCancelPoolDrag = function(resetSuppress) {
    if (bsPoolDragHoldTimer) {
      $timeout.cancel(bsPoolDragHoldTimer);
      bsPoolDragHoldTimer = null;
    }
    bsPoolDragListEl = null;
    bsPoolDragScrollEl = null;
    bsPoolDragMoved = false;
    bsClearCategoryDragBodyClass();
    $scope.bsPoolDrag.active = false;
    $scope.bsPoolDrag.catId = null;
    $scope.bsPoolDrag.fromIndex = -1;
    $scope.bsPoolDrag.dropSlot = -1;
    if (resetSuppress) $scope.bsSuppressNextPoolClick = false;
    if ($window && $window.document && $window.document.removeEventListener) {
      $window.document.removeEventListener('mousemove', bsOnPoolDragMove);
      $window.document.removeEventListener('mouseup', bsOnPoolDragUp);
      $window.removeEventListener('blur', bsOnPoolDragBlur);
    }
  };

  var bsComputePoolDropSlot = function(clientY) {
    if (!bsPoolDragListEl) return -1;
    var items = bsPoolDragListEl.querySelectorAll('.bs-pool-item');
    if (!items || !items.length) return -1;
    for (var i = 0; i < items.length; i++) {
      var rect = items[i].getBoundingClientRect();
      if (clientY < rect.top + (rect.height / 2)) {
        return i;
      }
    }
    return items.length;
  };

  var bsOnPoolDragMove = function(ev) {
    if (!$scope.bsPoolDrag.active) {
      if (Math.abs(ev.clientX - bsPoolDragStartX) > 6 || Math.abs(ev.clientY - bsPoolDragStartY) > 6) {
        bsCancelPoolDrag(true);
      }
      return;
    }
    ev.preventDefault();
    if (!bsPoolDragMoved && (Math.abs(ev.clientX - bsPoolDragStartX) > 2 || Math.abs(ev.clientY - bsPoolDragStartY) > 2)) {
      bsPoolDragMoved = true;
      if ($window && $window.document && $window.document.body && $window.document.body.classList) {
        $window.document.body.classList.add('bs-dragging-category-moving');
      }
    }
    if (bsPoolDragScrollEl) {
      var crect = bsPoolDragScrollEl.getBoundingClientRect();
      if (ev.clientY < crect.top + 28) bsPoolDragScrollEl.scrollTop -= 10;
      else if (ev.clientY > crect.bottom - 28) bsPoolDragScrollEl.scrollTop += 10;
    }
    var nextSlot = bsComputePoolDropSlot(ev.clientY);
    if (nextSlot !== $scope.bsPoolDrag.dropSlot) {
      $scope.$apply(function() {
        $scope.bsPoolDrag.dropSlot = nextSlot;
      });
    }
  };

  var bsOnPoolDragUp = function() {
    var wasActive = $scope.bsPoolDrag.active;
    var catId = $scope.bsPoolDrag.catId;
    var fromIndex = $scope.bsPoolDrag.fromIndex;
    var dropSlot = $scope.bsPoolDrag.dropSlot;
    $scope.$apply(function() {
      bsCancelPoolDrag(false);
      if (wasActive) {
        $scope.bsSuppressNextPoolClick = true;
        $timeout(function() { $scope.bsSuppressNextPoolClick = false; }, 0);
        if (catId && fromIndex >= 0 && dropSlot >= 0 && dropSlot !== fromIndex && dropSlot !== fromIndex + 1) {
          var targetIndex = dropSlot > fromIndex ? dropSlot - 1 : dropSlot;
          $scope.bsReorderPool(catId, fromIndex, targetIndex);
        }
      }
    });
  };

  var bsOnPoolDragBlur = function() {
    if (!$scope.bsPoolDrag.active && !bsPoolDragHoldTimer) return;
    $scope.$apply(function() {
      bsCancelPoolDrag(true);
    });
  };

  $scope.bsPoolDragMouseDown = function(cat, index, $event) {
    if (!$event || $event.button !== 0) return;
    if ($scope.bsPoolSaveInProgress) return;
    if (!cat || !angular.isArray(cat.pools) || cat.pools.length < 2) return;
    bsCancelPoolDrag(true);
    bsPoolDragStartX = $event.clientX;
    bsPoolDragStartY = $event.clientY;
    var el = $event.currentTarget || $event.target;
    var listEl = null;
    var scrollEl = null;
    while (el) {
      if (!listEl && el.classList && el.classList.contains('list-group')) listEl = el;
      if (!scrollEl && el.classList && el.classList.contains('bs-pool-categories')) {
        scrollEl = el;
        break;
      }
      el = el.parentNode;
    }
    bsPoolDragListEl = listEl;
    bsPoolDragScrollEl = scrollEl;
    if ($window && $window.document && $window.document.addEventListener) {
      $window.document.addEventListener('mousemove', bsOnPoolDragMove);
      $window.document.addEventListener('mouseup', bsOnPoolDragUp);
      $window.addEventListener('blur', bsOnPoolDragBlur);
    }
    bsPoolDragHoldTimer = $timeout(function() {
      bsPoolDragHoldTimer = null;
      if ($scope.bsPendingEditCount && $scope.bsPendingEditCount() > 0) {
        Alertify.log.error('Update or cancel pending pool edits before reordering');
        bsCancelPoolDrag(true);
        return;
      }
      $scope.confirmDeleteCategoryId = null;
      $scope.bsPoolDrag.active = true;
      $scope.bsPoolDrag.catId = cat.id;
      $scope.bsPoolDrag.fromIndex = index;
      $scope.bsPoolDrag.dropSlot = index;
      if ($window && $window.document && $window.document.body && $window.document.body.classList) {
        $window.document.body.classList.add('bs-dragging-category');
      }
    }, 180);
  };

  $scope.bsPoolDropClass = function(catId, index) {
    if (!$scope.bsPoolDrag.active || $scope.bsPoolDrag.catId !== catId) return '';
    var from = $scope.bsPoolDrag.fromIndex;
    var slot = $scope.bsPoolDrag.dropSlot;
    var cat = $scope.bsCategoryById(catId);
    var pools = (cat && cat.pools) || [];
    if (slot < 0 || slot === from || slot === from + 1) return '';
    if (slot < pools.length && slot === index) return 'before';
    if (slot === pools.length && index === pools.length - 1) return 'after';
    return '';
  };

  var bsOnNewCategoryDocClick = function(ev) {
    if (!$scope.newCategoryAlgoOpen) return;
    var el = ev && ev.target;
    while (el) {
      if (el.classList && el.classList.contains('bs-add-pool-category')) return;
      el = el.parentNode;
    }
    $scope.$apply(function() {
      $scope.newCategoryAlgoOpen = false;
    });
  };
  var bsOnNewCategoryKeydown = function(ev) {
    if (!$scope.newCategoryAlgoOpen && !$scope.confirmDeleteCategoryId &&
        !$scope.bsCategoryDrag.active && !$scope.bsPoolDrag.active &&
        !($scope.bsPoolActionConfirm && $scope.bsPoolActionConfirm.open) &&
        !($scope.bsSgminerRemoveConfirm && $scope.bsSgminerRemoveConfirm.option) &&
        !($scope.bsClockSaveConfirm && $scope.bsClockSaveConfirm.open) &&
        !($scope.bsClockProfileDeleteConfirm && $scope.bsClockProfileDeleteConfirm.open) &&
        !($scope.bsClockProfileApplyConfirm && $scope.bsClockProfileApplyConfirm.open) &&
        !($scope.bsClockRulesApplyConfirm && $scope.bsClockRulesApplyConfirm.open)) return;
    if (ev && (ev.key === 'Escape' || ev.keyCode === 27)) {
      $scope.$apply(function() {
        $scope.newCategoryAlgoOpen = false;
        $scope.confirmDeleteCategoryId = null;
        if (typeof $scope.bsCancelPoolActionConfirm === 'function') $scope.bsCancelPoolActionConfirm();
        if (typeof $scope.bsCancelOptionRemove === 'function') $scope.bsCancelOptionRemove();
        if (typeof $scope.bsCancelClockSettingsSave === 'function') $scope.bsCancelClockSettingsSave();
        if (typeof $scope.bsCancelDeleteClockProfile === 'function') $scope.bsCancelDeleteClockProfile();
        if (typeof $scope.bsCancelClockProfileApply === 'function') $scope.bsCancelClockProfileApply();
        if (typeof $scope.bsCancelClockRulesApply === 'function') $scope.bsCancelClockRulesApply();
        if ($scope.bsCategoryDrag.active || bsCategoryDragHoldTimer) {
          bsCancelCategoryDrag(false);
          $scope.bsSuppressNextCategoryClick = true;
        }
        if ($scope.bsPoolDrag.active || bsPoolDragHoldTimer) {
          bsCancelPoolDrag(false);
          $scope.bsSuppressNextPoolClick = true;
        }
      });
    }
  };
  var bsMinerOnThemeChanged = function() {
    var phase = $scope.$root && $scope.$root.$$phase;
    if ($scope.$$phase || phase) $scope.$evalAsync();
    else $scope.$apply();
  };
  if ($window && $window.document && $window.document.addEventListener) {
    $window.document.addEventListener('click', bsOnNewCategoryDocClick);
    $window.document.addEventListener('keydown', bsOnNewCategoryKeydown);
    if ($window.addEventListener) $window.addEventListener('bsThemeChanged', bsMinerOnThemeChanged);
    $scope.$on('$destroy', function() {
      bsCancelCategoryDrag(true);
      bsCancelPoolDrag(true);
      $window.document.removeEventListener('click', bsOnNewCategoryDocClick);
      $window.document.removeEventListener('keydown', bsOnNewCategoryKeydown);
      if ($window.removeEventListener) $window.removeEventListener('bsThemeChanged', bsMinerOnThemeChanged);
    });
  }

  $scope.bsCategoryById = function(catId, catalog) {
    var cats = ((catalog || $scope.savedPools) && (catalog || $scope.savedPools).categories) || [];
    if (!catId) return null;
    for (var i = 0; i < cats.length; i++) {
      if (cats[i] && cats[i].id === catId) return cats[i];
    }
    return null;
  };

  $scope.bsCategoryAlgoLabel = function(cat) {
    return bsPoolAlgorithmLabel(bsSavedCategoryAlgorithm(cat));
  };

  $scope.bsCategoryColorPalette = BS_CATEGORY_COLORS;

  $scope.bsCategoryColor = function(cat, idx, catalog) {
    if (!cat) return '';
    var src = catalog || $scope.savedPools;
    var cats = (src && src.categories) || [];
    var catIdx = -1;
    if (cat.id) {
      for (var i = 0; i < cats.length; i++) {
        if (cats[i] && cats[i].id === cat.id) { catIdx = i; break; }
      }
    }
    if (catIdx < 0) catIdx = cats.indexOf(cat);
    if (catIdx < 0 && typeof idx === 'number' && idx >= 0) catIdx = idx;
    return bsCategoryColor(cat, catIdx >= 0 ? catIdx : 0);
  };

  $scope.bsCategoryNameStyle = function(cat, idx) {
    if (!cat) return null;
    var color = ($scope.editingCategory && $scope.editingCategory.id === cat.id &&
                 $scope.categoryDraft && bsNormalizeCategoryColor($scope.categoryDraft.color))
      ? bsNormalizeCategoryColor($scope.categoryDraft.color)
      : $scope.bsCategoryColor(cat, idx);
    var display = color ? bsAccessibleCategoryColor(color) : '';
    return display ? {color: display} : null;
  };

  $scope.bsSelectCategoryDraftColor = function(hex) {
    if (!$scope.categoryDraft) return;
    var norm = bsNormalizeCategoryColor(hex);
    if (norm) $scope.categoryDraft.color = norm;
  };

  $scope.bsCategoryOptionLabel = function(cat) {
    if (!cat) return '';
    return cat.name + ' (' + bsPoolAlgorithmLabel(bsSavedCategoryAlgorithm(cat)) + ')';
  };

  var bsCustomCategoryAlgoOptions = Object.create(null);
  $scope.bsCategoryAlgoOptions = function(currentAlgo) {
    var norm = (typeof currentAlgo === 'string' && currentAlgo.trim().toLowerCase()) || '';
    if (!norm) return BS_POOL_ALGORITHMS;
    for (var i = 0; i < BS_POOL_ALGORITHMS.length; i++) {
      if (BS_POOL_ALGORITHMS[i].value === norm) return BS_POOL_ALGORITHMS;
    }
    if (!bsCustomCategoryAlgoOptions[norm]) {
      bsCustomCategoryAlgoOptions[norm] = BS_POOL_ALGORITHMS.concat([{value: norm, label: norm, shortLabel: norm}]);
    }
    return bsCustomCategoryAlgoOptions[norm];
  };

  $scope.bsPoolDraftAlgoDisplay = function() {
    if (!$scope.poolDraft || !$scope.poolDraft.categoryId) {
      return '\u2014 Choose a category \u2014';
    }
    var cat = $scope.bsCategoryById($scope.poolDraft.categoryId);
    if (cat) return bsPoolAlgorithmFullLabel(bsSavedCategoryAlgorithm(cat));
    return bsPoolAlgorithmFullLabel($scope.poolDraft.algo);
  };

  $scope.bsPoolDraftCategoryChanged = function() {
    if (!$scope.poolDraft || !$scope.poolDraft.categoryId) return;
    var cat = $scope.bsCategoryById($scope.poolDraft.categoryId);
    if (cat) {
      $scope.poolDraft.algo = bsSavedCategoryAlgorithm(cat);
    }
  };

  // Returns a fresh poolDraft for the Add Pool form. Auto-selects the
  // category when there is exactly one (no point making the user click
  // through a single-option dropdown).
  $scope.bsFreshPoolDraft = function() {
    var d = {algo: 'blake256r8', pass: 'x', extranonce: false};
    var cats = ($scope.savedPools && $scope.savedPools.categories) || [];
    if (cats.length === 1 && cats[0] && cats[0].id) {
      d.categoryId = cats[0].id;
      d.algo = bsSavedCategoryAlgorithm(cats[0]);
    }
    return d;
  };

  $scope.poolDraft = $scope.bsFreshPoolDraft();

  // UUID-ish helper (no crypto needed, just unique enough within the catalog)
  $scope.bsUuid = function(prefix) {
    return (prefix || 'id') + '-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2,8);
  };

  $scope.bsLoadPools = function() {
    $http.get('f_blakestream.php?action=load_pools').success(function(d) {
      if (d && angular.isArray(d.categories)) {
        $scope.savedPools = d;
        $scope.bsPoolOrderDirty = {};
        if ($scope.bsRebuildClockPoolChoices) $scope.bsRebuildClockPoolChoices();
        Alertify.log.create('info', 'Pools config loaded');
        // After categories load, if the Add Pool form is open with no
        // category yet picked, auto-select the only category if there's
        // exactly one. Doesn't override an in-progress edit.
        if (!$scope.editingPool && $scope.poolDraft && !$scope.poolDraft.categoryId
            && d.categories.length === 1 && d.categories[0].id) {
          $scope.poolDraft.categoryId = d.categories[0].id;
          if (typeof d.categories[0].algo === 'string' && d.categories[0].algo.trim()) {
            $scope.poolDraft.algo = d.categories[0].algo.trim().toLowerCase();
          }
        }
      } else {
        Alertify.log.error('Failed to load saved pools');
      }
    }).error(function() {
      Alertify.log.error('Failed to load saved pools');
    });
  };

  $scope.bsLoadAssignments = function() {
    $http.get('f_blakestream.php?action=load_assignments').success(function(d) {
      if (d) {
        $scope.assignments = d;
        if ($scope.bsSyncClockBoardPoolsFromAssignments) $scope.bsSyncClockBoardPoolsFromAssignments();
      }
    });
  };

  $scope.bsSavePoolsBlob = function(silent, catalog, onSaved, saveOpts) {
    var payload;
    if (saveOpts && saveOpts.deleteCategoryId !== undefined && saveOpts.deleteCategoryId !== null) {
      payload = {delete_category_id: String(saveOpts.deleteCategoryId)};
    } else if (saveOpts && saveOpts.deletePoolId !== undefined && saveOpts.deletePoolId !== null) {
      payload = {delete_pool_id: String(saveOpts.deletePoolId)};
    } else {
      payload = catalog || $scope.savedPools;
    }
    return $http.post('f_blakestream.php?action=save_pools', payload)
      .success(function(d) {
        if (d && d.ok) {
          // Compare drafts with the previous assignments and options before
          // installing the new catalog and the server's saved values.
          var hasOptions = angular.isArray(d.options);
          var clockDraftState = hasOptions ? bsCapturePoolSaveClockDraft() : null;
          var poolDrafts = d.assignments ? $scope.bsClockBoardPoolDrafts() : {};
          if (angular.isArray(d.categories)) {
            $scope.savedPools = angular.extend({}, catalog || $scope.savedPools || {}, {categories: d.categories});
          } else if (catalog) {
            $scope.savedPools = catalog;
          }
          if (d.assignments) {
            $scope.assignments = typeof $scope.bsCoerceAssignments === 'function'
              ? $scope.bsCoerceAssignments(d.assignments) : d.assignments;
            $scope.bsSyncClockBoardPoolsFromAssignments(poolDrafts);
          }
          if (hasOptions) {
            $scope.bsMergeClockOptions(d.options);
            $scope.bsRefreshClockFromOptions(true);
            // A refresh resets rule previews to saved assignments. Reapply
            // surviving dropdown edits before restoring manual overrides.
            Object.keys($scope.bsClockBoardPoolDrafts()).forEach(function(bid) {
              $scope.bsClockBoardPoolChanged(Number(bid));
            });
            if (clockDraftState) bsRestorePoolSaveClockDraft(clockDraftState);
          } else {
            // A catalog-only deletion can still invalidate a draft pool's
            // rule preview. Recompute just those boards that lost a draft.
            Object.keys(poolDrafts).forEach(function(bid) {
              if ($scope.bsClockBoardPools[bid] !== poolDrafts[bid] &&
                  !$scope.bsClockExplicitReset && !$scope.bsClockEditedBoards[bid]) {
                $scope.bsClockBoardPoolChanged(Number(bid));
              }
            });
          }
          if ($scope.bsRebuildClockPoolChoices) $scope.bsRebuildClockPoolChoices();
          $scope.bsPoolOrderDirty = {};
          if (onSaved) onSaved(d);
        }
        if (!silent) {
          if (d.ok) Alertify.log.success(d.message || 'Pools saved');
          else Alertify.log.error('Save failed: ' + (d.error || 'unknown'));
        }
      })
      .error(function(d) {
        Alertify.log.error(d && d.error || 'Failed to save pools');
      });
  };

  $scope.bsPoolOrderIsDirty = function(catId) {
    return !!($scope.bsPoolOrderDirty && catId && $scope.bsPoolOrderDirty[catId]);
  };

  $scope.bsSavePoolOrder = function(cat) {
    if (!cat || !$scope.bsPoolOrderIsDirty(cat.id)) return;
    $scope.bsSavePoolsBlob();
  };

  $scope.bsHasNewCategoryName = function() {
    return !!($scope.newCategoryName && $scope.newCategoryName.trim());
  };

  $scope.bsNewCategoryAlgoShortLabel = function() {
    if (!$scope.newCategoryAlgo) return 'Algo';
    return bsPoolAlgorithmLabel($scope.newCategoryAlgo);
  };

  $scope.bsNewCategoryNameChanged = function() {
    if (!$scope.bsHasNewCategoryName()) {
      $scope.newCategoryAlgo = '';
      $scope.newCategoryAlgoOpen = false;
    }
  };

  $scope.bsToggleNewCategoryAlgoMenu = function($event) {
    if ($event) {
      $event.preventDefault();
      $event.stopPropagation();
    }
    if (!$scope.bsHasNewCategoryName()) return;
    $scope.newCategoryAlgoOpen = !$scope.newCategoryAlgoOpen;
  };

  $scope.bsSelectNewCategoryAlgo = function(algo, $event) {
    if ($event) {
      $event.preventDefault();
      $event.stopPropagation();
    }
    $scope.newCategoryAlgo = bsSavedCategoryAlgorithm({algo: algo});
    $scope.newCategoryAlgoOpen = false;
  };

  $scope.bsNewCategoryKeyup = function($event) {
    if (!$event) return;
    if ($event.keyCode === 27) {
      $scope.newCategoryAlgoOpen = false;
      return;
    }
    if ($event.keyCode !== 13) return;
    if (!$scope.bsHasNewCategoryName()) return;
    if (!$scope.newCategoryAlgo) {
      $scope.newCategoryAlgoOpen = true;
      return;
    }
    $scope.bsAddCategory();
  };

  $scope.bsAddCategory = function() {
    if ($scope.bsPoolSaveInProgress) return;
    var name = ($scope.newCategoryName || '').trim();
    if (!name) return;
    if (!$scope.newCategoryAlgo) {
      $scope.newCategoryAlgoOpen = true;
      return;
    }
    var catalog = angular.copy($scope.savedPools || {categories: []});
    if (!angular.isArray(catalog.categories)) catalog.categories = [];
    // Check duplicate name
    for (var i = 0; i < catalog.categories.length; i++) {
      if (catalog.categories[i].name.toLowerCase() === name.toLowerCase()) {
        Alertify.log.error('Category "' + name + '" already exists');
        return;
      }
    }
    var algo = bsSavedCategoryAlgorithm({algo: $scope.newCategoryAlgo});
    var newCat = {
      id: $scope.bsUuid('cat'),
      name: name,
      algo: algo,
      color: bsNextRotatingCategoryColor(catalog.categories),
      pools: []
    };
    catalog.categories.push(newCat);
    $scope.bsPoolSaveInProgress = true;
    $scope.bsSavePoolsBlob(false, catalog, function() {
      $scope.newCategoryName = '';
      $scope.newCategoryAlgo = '';
      $scope.newCategoryAlgoOpen = false;
      if (!$scope.editingPool && $scope.poolDraft && !$scope.poolDraft.categoryId &&
          $scope.savedPools.categories.length === 1) {
        $scope.poolDraft.categoryId = newCat.id;
        $scope.poolDraft.algo = newCat.algo;
      }
    }).then(function() { $scope.bsPoolSaveInProgress = false; },
            function() { $scope.bsPoolSaveInProgress = false; });
  };

  $scope.bsEditCategory = function(cat, $event) {
    if ($event) {
      $event.preventDefault();
      $event.stopPropagation();
    }
    if (!cat) return;
    if ($scope.editingCategory && $scope.editingCategory.id === cat.id) {
      $scope.bsCancelCategoryEdit();
      return;
    }
    if ($scope.bsPendingEditCount && $scope.bsPendingEditCount() > 0) {
      Alertify.log.error('Update or cancel pending pool edits before editing a category');
      return;
    }
    $scope.confirmDeleteCategoryId = null;
    $scope.editingCategory = cat;
    $scope.categoryDraft = {
      id: cat.id,
      name: cat.name,
      algo: bsSavedCategoryAlgorithm(cat),
      color: $scope.bsCategoryColor(cat)
    };
  };

  $scope.bsCancelCategoryEdit = function() {
    $scope.editingCategory = null;
    $scope.categoryDraft = null;
  };

  $scope.bsCategoryEditDuplicateName = function() {
    if (!$scope.editingCategory || !$scope.categoryDraft) return false;
    var name = ($scope.categoryDraft.name || '').trim().toLowerCase();
    if (!name) return false;
    var cats = ($scope.savedPools && $scope.savedPools.categories) || [];
    for (var i = 0; i < cats.length; i++) {
      if (cats[i].id !== $scope.categoryDraft.id &&
          String(cats[i].name || '').trim().toLowerCase() === name) {
        return true;
      }
    }
    return false;
  };

  $scope.bsCategoryEditCatalog = function() {
    var catalog = angular.copy($scope.savedPools || {categories: []});
    if (!$scope.categoryDraft || !angular.isArray(catalog.categories)) return catalog;
    var name = ($scope.categoryDraft.name || '').trim();
    var algo = bsSavedCategoryAlgorithm({algo: $scope.categoryDraft.algo});
    var color = bsNormalizeCategoryColor($scope.categoryDraft.color);
    for (var i = 0; i < catalog.categories.length; i++) {
      var c = catalog.categories[i];
      if (c.id === $scope.categoryDraft.id) {
        if (name) c.name = name;
        c.algo = algo;
        if (color) c.color = color;
        var pools = c.pools || [];
        for (var j = 0; j < pools.length; j++) {
          pools[j].algo = algo;
        }
        break;
      }
    }
    return catalog;
  };

  $scope.bsCategoryEditAlgorithmWarning = function() {
    if (!$scope.editingCategory || !$scope.categoryDraft) return '';
    var allowMixed = (typeof $scope.bsMixedAlgorithmsAllowed === 'function' && $scope.bsMixedAlgorithmsAllowed()) ||
      !!($scope.status && $scope.status.mixedAlgorithmsAllowed) ||
      !!($scope.savedPools && $scope.savedPools.mixed_algorithms_allowed);
    var opts = {allowMixedPrimary: allowMixed};
    var candidate = $scope.bsCategoryEditCatalog();
    var conflict = bsPoolAlgorithmConflict($scope.assignments, candidate, null, opts);
    if (!conflict) return '';
    var candSets = bsPoolAlgorithmConflictSets($scope.assignments, candidate, null, opts);
    var existSets = bsPoolAlgorithmConflictSets($scope.assignments, $scope.savedPools, null, opts);
    return bsPoolConflictSetsAreSubset(candSets, existSets) ? '' : conflict;
  };

  $scope.bsSaveCategoryDisabled = function() {
    if (!$scope.editingCategory || !$scope.categoryDraft || $scope.bsPoolSaveInProgress) return true;
    var name = ($scope.categoryDraft.name || '').trim();
    if (!name) return true;
    if ($scope.bsCategoryEditDuplicateName()) return true;
    var orig = $scope.bsCategoryById($scope.categoryDraft.id);
    if (!orig) return true;
    var nextAlgo = bsSavedCategoryAlgorithm({algo: $scope.categoryDraft.algo});
    var origColor = $scope.bsCategoryColor(orig);
    var nextColor = bsNormalizeCategoryColor($scope.categoryDraft.color) || origColor;
    if (name === String(orig.name || '').trim() &&
        nextAlgo === bsSavedCategoryAlgorithm(orig) &&
        nextColor === origColor) return true;
    return !!$scope.bsCategoryEditAlgorithmWarning();
  };

  $scope.bsSaveCategoryEdit = function() {
    if ($scope.bsPoolSaveInProgress || !$scope.editingCategory || !$scope.categoryDraft) return;
    var name = ($scope.categoryDraft.name || '').trim();
    if (!name) {
      Alertify.log.error('Category name required');
      return;
    }
    if ($scope.bsCategoryEditDuplicateName()) {
      Alertify.log.error('Category "' + name + '" already exists');
      return;
    }
    if ($scope.bsCategoryEditAlgorithmWarning()) return;
    var catId = $scope.categoryDraft.id;
    var nextAlgo = bsSavedCategoryAlgorithm({algo: $scope.categoryDraft.algo});
    var catalog = $scope.bsCategoryEditCatalog();
    $scope.bsPoolSaveInProgress = true;
    $scope.bsSavePoolsBlob(false, catalog, function() {
      if ($scope.poolDraft && $scope.poolDraft.categoryId === catId) {
        $scope.poolDraft.algo = nextAlgo;
      }
      $scope.editingCategory = null;
      $scope.categoryDraft = null;
    }).then(function() { $scope.bsPoolSaveInProgress = false; },
            function() { $scope.bsPoolSaveInProgress = false; });
  };

  $scope.bsCategoryAssignedBoards = function(cat) {
    var pools = (cat && cat.pools) || [];
    var poolIdSet = Object.create(null);
    for (var i = 0; i < pools.length; i++) {
      if (pools[i] && pools[i].id) poolIdSet[pools[i].id] = true;
    }
    var assignedBoards = [];
    for (var bid in $scope.assignments) {
      if (!$scope.assignments.hasOwnProperty(bid)) continue;
      var slot = $scope.assignments[bid];
      if (slot && (poolIdSet[slot.primary] || poolIdSet[slot.failover])) {
        assignedBoards.push(bid);
      }
    }
    return assignedBoards;
  };

  $scope.bsDeleteCategoryPrompt = function(cat) {
    if (!cat) return 'Delete?';
    var pools = cat.pools || [];
    if (pools.length === 0) return 'Delete category?';
    var boards = $scope.bsCategoryAssignedBoards(cat);
    if (boards.length > 0) {
      return 'Delete + idle bd ' + boards.join(',') + '?';
    }
    return 'Delete + ' + pools.length + (pools.length === 1 ? ' pool?' : ' pools?');
  };

  $scope.bsRemoveCategory = function(cat, $event) {
    if ($event) {
      $event.preventDefault();
      $event.stopPropagation();
    }
    if (!cat || $scope.bsPoolSaveInProgress) return;
    $scope.editingCategory = null;
    $scope.categoryDraft = null;
    $scope.confirmDeleteCategoryId = cat.id;
  };

  $scope.bsCancelDeleteCategory = function($event) {
    if ($event) {
      $event.preventDefault();
      $event.stopPropagation();
    }
    $scope.confirmDeleteCategoryId = null;
  };

  $scope.bsConfirmDeleteCategory = function(cat, $event) {
    if ($event) {
      $event.preventDefault();
      $event.stopPropagation();
    }
    if (!cat || $scope.bsPoolSaveInProgress) return;
    var pools = cat.pools || [];
    var poolIdSet = Object.create(null);
    for (var i = 0; i < pools.length; i++) {
      if (pools[i] && pools[i].id) poolIdSet[pools[i].id] = true;
    }
    var deletedIdx = -1;
    var existingCats = ($scope.savedPools && $scope.savedPools.categories) || [];
    for (var dIdx = 0; dIdx < existingCats.length; dIdx++) {
      if (existingCats[dIdx] && existingCats[dIdx].id === cat.id) { deletedIdx = dIdx; break; }
    }
    $scope.bsPoolSaveInProgress = true;
    $scope.bsSavePoolsBlob(false, null, function() {
      $scope.confirmDeleteCategoryId = null;
      for (var pid in poolIdSet) {
        if (poolIdSet[pid]) delete $scope.pendingEdits[pid];
      }
      if ($scope.editingCategory && $scope.editingCategory.id === cat.id) {
        $scope.editingCategory = null;
        $scope.categoryDraft = null;
      }
      if ($scope.editingPool && poolIdSet[$scope.editingPool.id]) {
        $scope.editingPool = null;
        $scope.poolDraft = $scope.bsFreshPoolDraft();
      } else if ($scope.poolDraft && $scope.poolDraft.categoryId === cat.id) {
        $scope.poolDraft.categoryId = '';
      }
      if (typeof $timeout === 'function' && typeof document !== 'undefined') {
        $timeout(function() {
          var toggles = document.querySelectorAll('.bs-pool-category-toggle');
          var focusTarget = null;
          if (toggles && toggles.length) {
            var nextPos = deletedIdx >= 0 ? Math.min(deletedIdx, toggles.length - 1) : 0;
            focusTarget = toggles[nextPos];
          } else {
            focusTarget = document.querySelector('.bs-add-category-input');
          }
          if (focusTarget && typeof focusTarget.focus === 'function') focusTarget.focus();
        }, 80, false);
      }
    }, {deleteCategoryId: cat.id}).then(function() { $scope.bsPoolSaveInProgress = false; },
            function() { $scope.bsPoolSaveInProgress = false; });
  };

  $scope.bsReorderCategory = function(fromIndex, toIndex) {
    if ($scope.bsPoolSaveInProgress) return false;
    if ($scope.bsPendingEditCount && $scope.bsPendingEditCount() > 0) {
      Alertify.log.error('Update or cancel pending pool edits before reordering');
      return false;
    }
    var catalog = bsStampCategoryColors(angular.copy($scope.savedPools || {categories: []}));
    var cats = catalog.categories;
    if (!angular.isArray(cats) || fromIndex === toIndex ||
        fromIndex < 0 || fromIndex >= cats.length ||
        toIndex < 0 || toIndex >= cats.length) {
      return false;
    }
    var moved = cats.splice(fromIndex, 1)[0];
    cats.splice(toIndex, 0, moved);
    $scope.bsPoolSaveInProgress = true;
    $scope.bsSavePoolsBlob(false, catalog).then(
      function() { $scope.bsPoolSaveInProgress = false; },
      function() { $scope.bsPoolSaveInProgress = false; }
    );
    return true;
  };

  $scope.bsReorderPool = function(catId, fromIndex, toIndex) {
    if ($scope.bsPoolSaveInProgress) return false;
    if ($scope.bsPendingEditCount && $scope.bsPendingEditCount() > 0) {
      Alertify.log.error('Update or cancel pending pool edits before reordering');
      return false;
    }
    var catalog = angular.copy($scope.savedPools || {categories: []});
    var targetCat = $scope.bsCategoryById(catId, catalog);
    var pools = targetCat && targetCat.pools;
    if (!angular.isArray(pools) || fromIndex === toIndex ||
        fromIndex < 0 || fromIndex >= pools.length ||
        toIndex < 0 || toIndex >= pools.length) {
      return false;
    }
    var moved = pools.splice(fromIndex, 1)[0];
    pools.splice(toIndex, 0, moved);
    $scope.bsPoolSaveInProgress = true;
    $scope.bsSavePoolsBlob(false, catalog).then(
      function() { $scope.bsPoolSaveInProgress = false; },
      function() { $scope.bsPoolSaveInProgress = false; }
    );
    return true;
  };

  $scope.bsMovePool = function(cat, index, delta, $event) {
    if ($event) {
      $event.preventDefault();
      $event.stopPropagation();
    }
    if (!cat || !angular.isArray(cat.pools)) return;
    var target = index + delta;
    if (index < 0 || target < 0 || target >= cat.pools.length) return;

    if ($scope.bsPendingEditCount && $scope.bsPendingEditCount() > 0) {
      Alertify.log.error('Update or cancel pending pool edits before reordering');
      return;
    }

    var moved = cat.pools.splice(index, 1)[0];
    cat.pools.splice(target, 0, moved);
    $scope.bsPoolOrderDirty[cat.id] = true;
  };

  // Blakestream-GaintB: multi-pool batch edit.
  // pendingEdits is a map of poolId -> draftSnapshot for pools the user has
  // edited and then SWITCHED AWAY from (without clicking Update Pool yet).
  // The currently-loaded poolDraft is the "live" edit. When the user clicks
  // Update Pool / Update All Pools, we commit the live draft to pendingEdits
  // (if dirty) and then apply all entries in batch.
  $scope.pendingEdits = {};

  // Snapshot helper: extract just the editable fields from a saved pool object
  // so we can compare apples to apples against poolDraft.
  $scope.bsPoolFingerprint = function(p) {
    if (!p) return '';
    var cat = p.categoryId ? $scope.bsCategoryById(p.categoryId) : null;
    return JSON.stringify({
      name: p.name || '',
      url: p.url || '',
      algo: bsSavedPoolAlgorithm(p, cat),
      user: p.user || '',
      pass: p.pass || 'x',
      extranonce: !!p.extranonce,
      categoryId: p.categoryId || ''
    });
  };

  // Locate the original (saved-on-disk) pool by id and return its category id too.
  $scope.bsFindOriginalPool = function(poolId) {
    if (!poolId || !$scope.savedPools || !$scope.savedPools.categories) return null;
    for (var i = 0; i < $scope.savedPools.categories.length; i++) {
      var cat = $scope.savedPools.categories[i];
      var pools = cat.pools || [];
      for (var j = 0; j < pools.length; j++) {
        if (pools[j].id === poolId) {
          return angular.extend({}, pools[j], {
            categoryId: cat.id,
            algo: bsSavedPoolAlgorithm(pools[j], cat)
          });
        }
      }
    }
    return null;
  };

  // Is the current poolDraft different from the on-disk version?
  $scope.bsCurrentDraftDirty = function() {
    if (!$scope.editingPool || !$scope.poolDraft || !$scope.poolDraft.id) return false;
    var orig = $scope.bsFindOriginalPool($scope.poolDraft.id);
    return $scope.bsPoolFingerprint($scope.poolDraft) !== $scope.bsPoolFingerprint(orig);
  };

  // Has this specific pool got pending edits (either committed to pendingEdits
  // or it's the live draft and currently dirty)?
  $scope.bsPoolHasPendingEdits = function(poolId) {
    if (!poolId) return false;
    if ($scope.pendingEdits[poolId]) return true;
    if ($scope.editingPool && $scope.editingPool.id === poolId &&
        $scope.bsCurrentDraftDirty()) return true;
    return false;
  };

  // Commit current poolDraft to pendingEdits if dirty. Called whenever the
  // user is about to switch away from the current edit.
  $scope.bsCommitCurrentToPending = function() {
    if (!$scope.editingPool || !$scope.poolDraft.id) return;
    if ($scope.bsCurrentDraftDirty()) $scope.pendingEdits[$scope.poolDraft.id] = angular.copy($scope.poolDraft);
    else delete $scope.pendingEdits[$scope.poolDraft.id];
  };

  // How many pools have pending edits in total (committed + currently dirty)?
  $scope.bsPendingEditCount = function() {
    var n = 0;
    for (var k in $scope.pendingEdits) { if ($scope.pendingEdits.hasOwnProperty(k)) n++; }
    if ($scope.editingPool && $scope.bsCurrentDraftDirty() &&
        !$scope.pendingEdits[$scope.editingPool.id]) n++;
    return n;
  };

  // Label the save button accordingly.
  $scope.bsUpdatePoolLabel = function() {
    if (!$scope.editingPool) return 'Save Pool';
    var n = $scope.bsPendingEditCount();
    if (n > 1) return 'Update All Pools (' + n + ')';
    return 'Update Pool';
  };

  $scope.bsPoolDraftValid = function() {
    return !!($scope.poolDraft && $scope.poolDraft.name && $scope.poolDraft.url && $scope.poolDraft.categoryId);
  };

  $scope.bsSavePoolDraftDisabled = function() {
    if ($scope.bsPoolSaveInProgress) return true;
    if (!$scope.bsPoolDraftValid()) return true;
    if (!$scope.editingPool) return false;
    return $scope.bsPendingEditCount() < 1 || !!$scope.bsPoolEditAlgorithmWarning();
  };

  $scope.bsPoolEditAlgorithmWarning = function() {
    if (!$scope.editingPool) return '';
    var allowMixed = (typeof $scope.bsMixedAlgorithmsAllowed === 'function' && $scope.bsMixedAlgorithmsAllowed()) ||
      !!($scope.status && $scope.status.mixedAlgorithmsAllowed) ||
      !!($scope.savedPools && $scope.savedPools.mixed_algorithms_allowed);
    var opts = {allowMixedPrimary: allowMixed};
    var edits = angular.extend(Object.create(null), $scope.pendingEdits);
    if ($scope.bsCurrentDraftDirty()) edits[$scope.poolDraft.id] = $scope.poolDraft;
    else delete edits[$scope.poolDraft.id];
    var conflict = bsPoolAlgorithmConflict($scope.assignments, $scope.savedPools, edits, opts);
    return conflict !== bsPoolAlgorithmConflict($scope.assignments, $scope.savedPools, null, opts) ? conflict : '';
  };

  $scope.bsSavePoolAsNewDisabled = function() {
    if (!$scope.editingPool || !$scope.bsPoolDraftValid()) return true;
    return !$scope.bsCurrentDraftDirty();
  };

  $scope.bsPoolActionConfirm = {
    open: false,
    kind: '',
    promptText: '',
    yesLabel: '',
    noLabel: '',
    onConfirm: null
  };

  $scope.bsCancelPoolActionConfirm = function() {
    if (!$scope.bsPoolActionConfirm) return;
    $scope.bsPoolActionConfirm.open = false;
    $scope.bsPoolActionConfirm.kind = '';
    $scope.bsPoolActionConfirm.onConfirm = null;
  };

  $scope.bsConfirmPoolAction = function() {
    var fn = $scope.bsPoolActionConfirm && $scope.bsPoolActionConfirm.onConfirm;
    if (!$scope.bsPoolActionConfirm || !$scope.bsPoolActionConfirm.open || typeof fn !== 'function') return;
    $scope.bsCancelPoolActionConfirm();
    fn();
  };

  $scope.bsEditPool = function(pool, cat) {
    if ($scope.bsSuppressNextPoolClick) {
      $scope.bsSuppressNextPoolClick = false;
      return;
    }
    $scope.bsCancelPoolActionConfirm();
    $scope.confirmDeleteCategoryId = null;
    $scope.editingCategory = null;
    $scope.categoryDraft = null;
    // Commit the previous edit (if any) before switching
    $scope.bsCommitCurrentToPending();

    $scope.editingPool = pool;

    // If this pool already has pending edits, restore them. Otherwise load fresh.
    if ($scope.pendingEdits[pool.id]) {
      $scope.poolDraft = angular.copy($scope.pendingEdits[pool.id]);
    } else {
      $scope.poolDraft = {
        id: pool.id,
        name: pool.name,
        categoryId: cat.id,
        url: pool.url,
        algo: bsSavedPoolAlgorithm(pool, cat),
        user: pool.user,
        pass: pool.pass,
        extranonce: pool.extranonce
      };
    }
  };

  $scope.bsCancelEdit = function() {
    var n = $scope.bsPendingEditCount();
    var doReset = function() {
      $scope.pendingEdits = {};
      $scope.editingPool = null;
      $scope.poolDraft = $scope.bsFreshPoolDraft();
    };
    if (n > 1) {
      $scope.bsPoolActionConfirm = {
        open: true,
        kind: 'discard',
        promptText: 'Discard pending edits to ' + n + ' pools?',
        yesLabel: 'Discard',
        noLabel: 'Keep editing',
        onConfirm: doReset
      };
    } else {
      $scope.bsCancelPoolActionConfirm();
      doReset();
    }
  };

  // Apply a single draft snapshot back into savedPools.categories.
  // Mutates savedPools in place. Returns true on success.
  $scope.bsApplyDraftToTree = function(d, catalog) {
    if (!d || !d.name || !d.url || !d.categoryId) return false;
    var categories = (catalog || $scope.savedPools || {}).categories;
    var targetCat = null;
    if (angular.isArray(categories)) {
      for (var ci = 0; ci < categories.length; ci++) {
        if (categories[ci] && categories[ci].id === d.categoryId) {
          targetCat = categories[ci];
          break;
        }
      }
    }
    if (!targetCat) return false;
    var newPool = {
      id: d.id || $scope.bsUuid('pool'),
      name: d.name,
      url: d.url,
      algo: (targetCat && typeof targetCat.algo === 'string' && targetCat.algo.trim())
        ? bsSavedCategoryAlgorithm(targetCat)
        : bsSavedPoolAlgorithm(d),
      user: d.user || '',
      pass: d.pass || 'x',
      extranonce: !!d.extranonce
    };
    if (d.id) {
      // Update in place. Move between categories if needed.
      for (var i = 0; i < categories.length; i++) {
        var cat = categories[i];
        for (var j = 0; j < cat.pools.length; j++) {
          if (cat.pools[j].id === d.id) {
            cat.pools.splice(j, 1);
            break;
          }
        }
      }
    }
    if (!targetCat.pools) targetCat.pools = [];
    targetCat.pools.push(newPool);
    return true;
  };

  $scope.bsUniquePoolName = function(baseName, categoryId) {
    var base = (baseName || 'Pool').trim();
    var cats = ($scope.savedPools && $scope.savedPools.categories) || [];
    var targetCat = null;
    for (var i = 0; i < cats.length; i++) {
      if (cats[i].id === categoryId) {
        targetCat = cats[i];
        break;
      }
    }
    if (!targetCat) return base;

    var used = {};
    angular.forEach(targetCat.pools || [], function(pool) {
      used[String(pool.name || '').toLowerCase()] = true;
    });
    if (!used[base.toLowerCase()]) return base;

    var name = base + ' copy';
    var n = 2;
    while (used[name.toLowerCase()]) {
      name = base + ' copy ' + n;
      n++;
    }
    return name;
  };

  $scope.bsSavePoolDraft = function() {
    $scope.bsCancelPoolActionConfirm();
    if ($scope.bsPoolSaveInProgress) return;
    var d = $scope.poolDraft;
    if (!d.name || !d.url || !d.categoryId) {
      Alertify.log.error('Name, URL and Category required');
      return;
    }

    if (!$scope.editingPool) {
      // ADD path. New pools are not batched — saved immediately, alone.
      var addCatalog = angular.copy($scope.savedPools || {categories: []});
      if (!$scope.bsApplyDraftToTree(d, addCatalog)) {
        Alertify.log.error('Could not save pool (category not found)');
        return;
      }
      $scope.bsPoolSaveInProgress = true;
      $scope.bsSavePoolsBlob(false, addCatalog, function() {
        $scope.pendingEdits = {};
        $scope.editingPool = null;
        $scope.poolDraft = $scope.bsFreshPoolDraft();
      }).then(function() { $scope.bsPoolSaveInProgress = false; },
              function() { $scope.bsPoolSaveInProgress = false; });
      return;
    }

    // UPDATE path. Commit the live draft if dirty, then apply ALL pending
    // edits across pools in a single save.
    if ($scope.bsPoolEditAlgorithmWarning()) return;
    $scope.bsCommitCurrentToPending();

    var catalog = angular.copy($scope.savedPools);
    var failed = [];
    for (var pid in $scope.pendingEdits) {
      if (!$scope.pendingEdits.hasOwnProperty(pid)) continue;
      if (!$scope.bsApplyDraftToTree($scope.pendingEdits[pid], catalog)) {
        failed.push(pid);
      }
    }

    if (failed.length > 0) {
      Alertify.log.error('Could not apply ' + failed.length + ' pool change(s)');
      return;
    }

    $scope.bsPoolSaveInProgress = true;
    $scope.bsSavePoolsBlob(false, catalog, function() {
      $scope.pendingEdits = {};
      $scope.editingPool = null;
      $scope.poolDraft = $scope.bsFreshPoolDraft();
    }).then(function() { $scope.bsPoolSaveInProgress = false; },
            function() { $scope.bsPoolSaveInProgress = false; });
  };

  $scope.bsSavePoolAsNew = function() {
    $scope.bsCancelPoolActionConfirm();
    if (!$scope.editingPool || $scope.bsPoolSaveInProgress) return;
    if (!$scope.bsCurrentDraftDirty()) {
      Alertify.log.error('Change the pool form before saving as new');
      return;
    }
    var d = angular.copy($scope.poolDraft || {});
    if (!d.name || !d.url || !d.categoryId) {
      Alertify.log.error('Name, URL and Category required');
      return;
    }

    var orig = $scope.bsFindOriginalPool($scope.editingPool.id);
    if (orig && (orig.name || '') === (d.name || '')) {
      d.name = $scope.bsUniquePoolName(d.name, d.categoryId);
    }
    delete d.id;

    var saveNewCatalog = angular.copy($scope.savedPools || {categories: []});
    if (!$scope.bsApplyDraftToTree(d, saveNewCatalog)) {
      Alertify.log.error('Could not save new pool (category not found)');
      return;
    }

    var sourcePoolId = $scope.editingPool.id;
    $scope.bsPoolSaveInProgress = true;
    $scope.bsSavePoolsBlob(false, saveNewCatalog, function() {
      delete $scope.pendingEdits[sourcePoolId];
      $scope.editingPool = null;
      $scope.poolDraft = $scope.bsFreshPoolDraft();
      if ($scope.poolForm) $scope.poolForm.$setPristine();
    }).then(function() { $scope.bsPoolSaveInProgress = false; },
            function() { $scope.bsPoolSaveInProgress = false; });
  };

  $scope.bsDeletePool = function() {
    if (!$scope.editingPool) return;
    var pid = $scope.editingPool.id;
    var pname = $scope.editingPool.name;

    // Find any board referencing this pool as primary or failover
    var assignedBoards = [];
    for (var bid in $scope.assignments) {
      var slot = $scope.assignments[bid];
      if (slot && (slot.primary === pid || slot.failover === pid)) assignedBoards.push(bid);
    }

    var doDelete = function() {
      if ($scope.bsPoolSaveInProgress) return;
      $scope.bsPoolSaveInProgress = true;
      $scope.bsSavePoolsBlob(false, null, function() {
        delete $scope.pendingEdits[pid];
        $scope.editingPool = null;
        $scope.poolDraft = $scope.bsFreshPoolDraft();
      }, {deletePoolId: pid}).then(function() { $scope.bsPoolSaveInProgress = false; },
              function() { $scope.bsPoolSaveInProgress = false; });
    };

    if (assignedBoards.length > 0) {
      $scope.bsPoolActionConfirm = {
        open: true,
        kind: 'delete',
        promptText: 'Delete \u201c' + pname + '\u201d? Assigned to board(s) ' + assignedBoards.join(', ') + ' (will become idle).',
        yesLabel: 'Confirm Delete',
        noLabel: 'Cancel',
        onConfirm: doDelete
      };
    } else {
      $scope.bsPoolActionConfirm = {
        open: true,
        kind: 'delete',
        promptText: 'Delete pool \u201c' + pname + '\u201d?',
        yesLabel: 'Confirm Delete',
        noLabel: 'Cancel',
        onConfirm: doDelete
      };
    }
  };

  $scope.bsRestart = function() {
    $http.post('f_blakestream.php?action=restart', {}).success(function(d) {
      if (d.ok && d.restarted === false) Alertify.log.log(d.message || 'Miner restart pending');
      else if (d.ok) Alertify.log.success('Miner restarting');
      else Alertify.log.error('Restart failed: ' + (d.error || 'unknown'));
    });
  };

  $scope.bsClockLimits = {min: 400, max: 400};
  $scope.bsValidatedClocks = [400];
  $scope.bsClockTempLimits = {min: 1, max: 99};
  $scope.bsFanCurveLimits = {minFan: 20, maxFan: 100, minTemp: 20, maxTemp: 120};
  $scope.bsClockMode = 'global';
  $scope.bsClock = {mhz: 400, recover: 40, cutoff: 55};
  $scope.bsBoardClocks = {board0: 400, board1: 400, board2: 400};
  $scope.bsExperimentalClockIndex = {enabled: false};
  $scope.bsBoardClockIndex = {board0: 30, board1: 30, board2: 30};
  $scope.bsGlobalClockIndex = {index: 30, mhz: 400};
  $scope.bsBoardNominalMHz = {board0: 400, board1: 400, board2: 400};
  $scope.bsClockMapping = 'bkb-v1-clock-index-1';
  $scope.bsClockIndexObserved = [[8, 16, 22, 26, 30], [8, 16, 22, 30], [8, 16, 22, 30]];
  $scope.bsManualFanLimits = {min: 40, max: 100};
  $scope.bsManualFan = 70;
  $scope.bsClockProfiles = [];
  $scope.bsSelectedClockProfileId = '';
  $scope.bsClockProfileName = '';
  $scope.bsClockProfileLimit = 24;
  $scope.bsClockProfileDraft = {includeAssignments: true};
  $scope.bsClockBoardPools = {'0': '', '1': '', '2': ''};
  $scope.bsClockBoardPoolsLoaded = false;
  $scope.bsClockPoolChoices = [];

  $scope.bsClockMultiAlgoEnabled = function() {
    return typeof $scope.bsMixedAlgorithmsAllowed === 'function' && !!$scope.bsMixedAlgorithmsAllowed();
  };

  $scope.bsClockAlgoLabel = function(algo) {
    var a = String(algo || '').trim().toLowerCase();
    var map = {
      blake256r8: 'Blakecoin',
      blakecoin: 'Blakecoin',
      decred: 'Decred',
      blake256r14: 'Decred',
      sia: 'Sia',
      lbry: 'LBRY',
      pascal: 'Pascal'
    };
    return map[a] || (a ? a : 'Idle');
  };

  $scope.bsClockAlgoCanonical = function(algo) {
    var a = String(algo || '').trim().toLowerCase();
    var map = {
      blake256r8: 'blake256r8',
      blakecoin: 'blake256r8',
      decred: 'decred',
      blake256r14: 'decred',
      sia: 'sia',
      lbry: 'lbry',
      pascal: 'pascal'
    };
    return map[a] || null;
  };

  $scope.bsClockAlgoShortTag = function(algo) {
    var a = String(algo || '').trim().toLowerCase();
    var map = {
      blake256r8: 'BLC',
      blakecoin: 'BLC',
      decred: 'DCR',
      blake256r14: 'DCR',
      sia: 'SIA',
      lbry: 'LBC',
      pascal: 'PASC'
    };
    return map[a] || (a ? a.toUpperCase() : 'Idle');
  };

  $scope.bsClockRules = {version: 1, categories: {}, pools: {}};
  $scope.bsClockRulesBusy = false;
  $scope.bsClockRuleChoices = [];
  $scope.bsClockRuleChips = [];
  $scope.bsClockRuleDraft = {target: '', index: 30};
  $scope.bsClockBoardBaseDraft = {0: null, 1: null, 2: null};
  $scope.bsClockBoardManualBase = {0: null, 1: null, 2: null};
  $scope.bsClockBoardIdleRestored = {0: null, 1: null, 2: null};
  $scope.bsClockBoardRuleApplied = {0: false, 1: false, 2: false};
  $scope.bsClockExplicitReset = false;
  $scope.bsClockEditedBoards = {0: false, 1: false, 2: false};

  $scope.bsClockCategoryColor = function(cat, idx) {
    if (typeof $scope.bsCategoryColor === 'function') return $scope.bsCategoryColor(cat, idx);
    if (typeof bsCategoryColor === 'function') return bsCategoryColor(cat, idx);
    if (cat && typeof cat.color === 'string' && /^#[0-9a-f]{6}$/i.test(cat.color.trim())) {
      return cat.color.trim().toLowerCase();
    }
    return '';
  };

  $scope.bsClockFindPoolMeta = function(poolId) {
    if (!poolId || !$scope.savedPools || !angular.isArray($scope.savedPools.categories)) return null;
    for (var i = 0; i < $scope.savedPools.categories.length; i++) {
      var cat = $scope.savedPools.categories[i];
      var catAlgo = (cat && typeof cat.algo === 'string' && cat.algo.trim()) ? cat.algo.trim().toLowerCase() : '';
      var pools = (cat && angular.isArray(cat.pools)) ? cat.pools : [];
      for (var j = 0; j < pools.length; j++) {
        if (pools[j] && pools[j].id === poolId) {
          var pAlgo = catAlgo || (typeof pools[j].algo === 'string' && pools[j].algo.trim() ? pools[j].algo.trim().toLowerCase() : 'blake256r8');
          return {
            id: pools[j].id,
            name: pools[j].name || pools[j].id,
            algo: pAlgo,
            categoryId: (cat && cat.id) || '',
            categoryName: (cat && cat.name) || '',
            color: $scope.bsClockCategoryColor(cat, i)
          };
        }
      }
    }
    return null;
  };

  $scope.bsClockFindCategoryMeta = function(catId) {
    if (!catId || !$scope.savedPools || !angular.isArray($scope.savedPools.categories)) return null;
    for (var i = 0; i < $scope.savedPools.categories.length; i++) {
      var cat = $scope.savedPools.categories[i];
      if (cat && cat.id === catId) {
        var catAlgo = (typeof cat.algo === 'string' && cat.algo.trim()) ? cat.algo.trim().toLowerCase() : 'blake256r8';
        return {id: cat.id, name: cat.name || cat.id, algo: catAlgo, color: $scope.bsClockCategoryColor(cat, i)};
      }
    }
    return null;
  };

  $scope.bsRebuildClockRuleChoices = function() {
    var choices = [];
    var cats = ($scope.savedPools && angular.isArray($scope.savedPools.categories)) ? $scope.savedPools.categories : [];
    for (var i = 0; i < cats.length; i++) {
      var cat = cats[i];
      if (!cat || !cat.id) continue;
      var catAlgo = (typeof cat.algo === 'string' && cat.algo.trim()) ? cat.algo.trim().toLowerCase() : 'blake256r8';
      choices.push({
        value: 'cat:' + cat.id,
        label: (cat.name || cat.id) + ' (' + $scope.bsClockAlgoLabel(catAlgo) + ')',
        group: 'Categories (all pools in category)',
        color: $scope.bsClockCategoryColor(cat, i)
      });
    }
    for (var c = 0; c < cats.length; c++) {
      var ct = cats[c];
      if (!ct) continue;
      var ctColor = $scope.bsClockCategoryColor(ct, c);
      var pools = angular.isArray(ct.pools) ? ct.pools : [];
      for (var p = 0; p < pools.length; p++) {
        var pl = pools[p];
        if (!pl || !pl.id) continue;
        choices.push({
          value: 'pool:' + pl.id,
          label: (pl.name || pl.id) + ' \u2014 ' + (ct.name || 'Pools'),
          group: 'Specific Pools (overrides category)',
          color: ctColor
        });
      }
    }
    $scope.bsClockRuleChoices = choices;

    var chips = [];
    var r = $scope.bsClockRules || {};
    var rcats = r.categories || {};
    var rpools = r.pools || {};
    Object.keys(rcats).sort().forEach(function(cid) {
      var idx = Number(rcats[cid]);
      if (!$scope.bsValidClockIndex(idx)) return;
      var cMeta = $scope.bsClockFindCategoryMeta(cid);
      chips.push({
        key: 'cat:' + cid,
        scope: 'cat',
        id: cid,
        scopeLabel: 'Category',
        label: cMeta ? cMeta.name : cid,
        color: cMeta ? cMeta.color : '',
        index: idx
      });
    });
    Object.keys(rpools).sort().forEach(function(pid) {
      var idx = Number(rpools[pid]);
      if (!$scope.bsValidClockIndex(idx)) return;
      var pMeta = $scope.bsClockFindPoolMeta(pid);
      chips.push({
        key: 'pool:' + pid,
        scope: 'pool',
        id: pid,
        scopeLabel: 'Pool',
        label: pMeta ? pMeta.name : pid,
        color: pMeta ? pMeta.color : '',
        index: idx
      });
    });
    $scope.bsClockRuleChips = chips;
  };

  $scope.bsClockRuleForPool = function(poolId) {
    if (!poolId || !$scope.bsClockRules) return null;
    var rpools = $scope.bsClockRules.pools || {};
    if (Object.prototype.hasOwnProperty.call(rpools, poolId) && $scope.bsValidClockIndex(rpools[poolId])) {
      var pm = $scope.bsClockFindPoolMeta(poolId);
      return {scope: 'pool', id: poolId, label: (pm && pm.name) || poolId, color: (pm && pm.color) || '', index: Number(rpools[poolId])};
    }
    var meta = $scope.bsClockFindPoolMeta(poolId);
    var rcats = $scope.bsClockRules.categories || {};
    if (meta && meta.categoryId && Object.prototype.hasOwnProperty.call(rcats, meta.categoryId) &&
        $scope.bsValidClockIndex(rcats[meta.categoryId])) {
      return {scope: 'category', id: meta.categoryId, label: meta.categoryName || meta.categoryId, color: meta.color || '', index: Number(rcats[meta.categoryId])};
    }
    return null;
  };

  $scope.bsClockBoardRuleInfo = function(board) {
    if (!$scope.bsClockMultiAlgoEnabled()) return null;
    var bid = String(board);
    var pid = $scope.bsClockBoardPoolsLoaded
      ? (($scope.bsClockBoardPools && $scope.bsClockBoardPools[bid]) || '')
      : (($scope.assignments && $scope.assignments[bid] && $scope.assignments[bid].primary) || '');
    if (!pid) return null;
    return $scope.bsClockRuleForPool(pid);
  };

  $scope.bsClockBoardRuleNote = function(board) {
    var rule = $scope.bsClockBoardRuleInfo(board);
    if (!rule) return '';
    return 'Rule: ' + rule.label + ' (Idx ' + rule.index + ')';
  };

  $scope.bsClockBoardRuleLabel = function(board) {
    var rule = $scope.bsClockBoardRuleInfo(board);
    return rule ? rule.label : '';
  };

  $scope.bsClockBoardRuleIndex = function(board) {
    var rule = $scope.bsClockBoardRuleInfo(board);
    return rule ? rule.index : '';
  };

  $scope.bsClockBoardRuleColorStyle = function(board) {
    var rule = $scope.bsClockBoardRuleInfo(board);
    var display = (rule && rule.color) ? bsAccessibleCategoryColor(rule.color) : '';
    return display ? {color: display} : null;
  };

  $scope.bsClockRuleChipColorStyle = function(chip) {
    var display = (chip && chip.color) ? bsAccessibleCategoryColor(chip.color) : '';
    return display ? {color: display} : null;
  };

  $scope.bsSelectClockRuleChip = function(chip) {
    if (!chip) return;
    $scope.bsClockRuleDraft = {target: chip.key, index: chip.index};
  };

  $scope.bsSavedClockOptionsState = function() {
    var indices = [30, 30, 30];
    var eidx = $scope.bsOptionIndex('baikal-experimental-clock-index');
    var pidx = $scope.bsOptionIndex('baikal-board-clock-index');
    var exp = eidx >= 0 && ($scope.options[eidx].value === true || $scope.options[eidx].value === 'true');
    if (exp && pidx >= 0) {
      var parts = String($scope.options[pidx].value).split(':');
      if (parts.length === 3) {
        for (var i = 0; i < 3; i++) {
          if ($scope.bsValidClockIndex(parts[i])) indices[i] = Number(parts[i]);
        }
      }
    }
    return {indices: indices, experimental: exp};
  };

  $scope.bsResolveClockRulesPreview = function() {
    var saved = $scope.bsSavedClockOptionsState();
    var rules = $scope.bsClockRules || {};
    var rcats = rules.categories || {};
    var rpools = rules.pools || {};
    var hasRules = (Object.keys(rcats).length > 0 || Object.keys(rpools).length > 0);
    var hasBase = angular.isArray(rules.base_indices) && rules.base_indices.length === 3 &&
      rules.base_indices.every(function(v) { return $scope.bsValidClockIndex(v); });
    var baseIndices = hasBase ? rules.base_indices.map(Number) : saved.indices.slice();
    var baseExp = hasBase ? !!rules.base_experimental : saved.experimental;
    var nextIndices = baseIndices.slice();
    var matched = {};
    var matchedCount = 0;
    for (var i = 0; i < 3; i++) {
      var bid = String(i);
      var slot = ($scope.assignments || {})[bid];
      var pid = (slot && typeof slot === 'object' && slot.primary) ? slot.primary : (typeof slot === 'string' ? slot : '');
      if (!pid) continue;
      var rule = $scope.bsClockRuleForPool(pid);
      if (rule && $scope.bsValidClockIndex(rule.index)) {
        nextIndices[i] = Number(rule.index);
        matched[bid] = rule;
        matchedCount++;
      }
    }
    var nextExp = baseExp || nextIndices[0] !== 30 || nextIndices[1] !== 30 || nextIndices[2] !== 30;
    var changed = (hasRules || hasBase) && (
      nextExp !== saved.experimental ||
      nextIndices[0] !== saved.indices[0] ||
      nextIndices[1] !== saved.indices[1] ||
      nextIndices[2] !== saved.indices[2]
    );
    return {
      hasRules: hasRules,
      hasBase: hasBase,
      baseIndices: baseIndices,
      baseExp: baseExp,
      curIndices: saved.indices,
      curExp: saved.experimental,
      nextIndices: nextIndices,
      nextExp: nextExp,
      matched: matched,
      matchedCount: matchedCount,
      changed: changed
    };
  };

  $scope.bsClockRulesNeedApply = function() {
    if (!$scope.bsClockMultiAlgoEnabled() || !$scope.bsMinerOptionsReady()) return false;
    return !!$scope.bsResolveClockRulesPreview().changed;
  };

  $scope.bsRebuildClockPoolChoices = function() {
    var out = [];
    var cats = ($scope.savedPools && angular.isArray($scope.savedPools.categories)) ? $scope.savedPools.categories : [];
    for (var i = 0; i < cats.length; i++) {
      var cat = cats[i];
      if (!cat) continue;
      var catAlgo = (typeof cat.algo === 'string' && cat.algo.trim()) ? cat.algo.trim().toLowerCase() : 'blake256r8';
      var catColor = $scope.bsClockCategoryColor(cat, i);
      var groupLabel = (cat.name || 'Pools') + ' (' + $scope.bsClockAlgoLabel(catAlgo) + ')';
      var pools = angular.isArray(cat.pools) ? cat.pools : [];
      for (var j = 0; j < pools.length; j++) {
        var p = pools[j];
        if (!p || !p.id) continue;
        out.push({
          id: p.id,
          label: p.name || p.id,
          group: groupLabel,
          groupColor: catColor,
          color: catColor,
          algo: catAlgo
        });
      }
    }
    $scope.bsClockPoolChoices = out;
    $scope.bsRebuildClockRuleChoices();
  };

  var bsAssignedClockPool = function(bid) {
    var slot = ($scope.assignments || {})[bid];
    if (slot && typeof slot === 'object' && slot.primary) return String(slot.primary);
    return typeof slot === 'string' ? slot : '';
  };

  $scope.bsClockBoardPoolDrafts = function() {
    var drafts = {};
    if (!$scope.bsClockMultiAlgoEnabled() || !$scope.bsClockBoardPoolsLoaded) return drafts;
    for (var i = 0; i < 3; i++) {
      var bid = String(i);
      var draft = String(($scope.bsClockBoardPools && $scope.bsClockBoardPools[bid]) || '');
      if (draft !== bsAssignedClockPool(bid)) drafts[bid] = draft;
    }
    return drafts;
  };

  $scope.bsSyncClockBoardPoolsFromAssignments = function(drafts) {
    var next = {'0': '', '1': '', '2': ''};
    for (var i = 0; i < 3; i++) {
      var bid = String(i);
      var draft = drafts && drafts[bid];
      // An explicit Idle selection is also a valid pending change.
      next[bid] = draft === '' || (draft && $scope.bsClockFindPoolMeta(draft))
        ? draft : bsAssignedClockPool(bid);
    }
    $scope.bsClockBoardPools = next;
    $scope.bsClockBoardPoolsLoaded = true;
    if (typeof $scope.bsCancelClockRulesApply === 'function') $scope.bsCancelClockRulesApply();
    if (!$scope.bsClockSettingsChanged()) $scope.bsCaptureClockSettingsBaseline();
  };

  $scope.bsClockBoardBaseIndexFor = function(board) {
    if ($scope.bsClockBoardManualBase && $scope.bsValidClockIndex($scope.bsClockBoardManualBase[board])) {
      return Number($scope.bsClockBoardManualBase[board]);
    }
    var rules = $scope.bsClockRules || {};
    if (angular.isArray(rules.base_indices) && rules.base_indices.length === 3 &&
        $scope.bsValidClockIndex(rules.base_indices[board])) {
      return Number(rules.base_indices[board]);
    }
    if ($scope.bsClockBoardBaseDraft && $scope.bsValidClockIndex($scope.bsClockBoardBaseDraft[board])) {
      return Number($scope.bsClockBoardBaseDraft[board]);
    }
    return 30;
  };

  $scope.bsClockBoardPoolChanged = function(board) {
    if (!$scope.bsClockMultiAlgoEnabled()) return;
    if (typeof $scope.bsCancelClockSettingsSave === 'function') $scope.bsCancelClockSettingsSave();
    // Picking a pool supersedes any prior Default-button full-reset intent.
    $scope.bsClockExplicitReset = false;
    var bid = String(board);
    var pid = ($scope.bsClockBoardPools && $scope.bsClockBoardPools[bid]) || '';
    var savedPid = bsAssignedClockPool(bid);
    var savedRule = savedPid ? $scope.bsClockRuleForPool(savedPid) : null;
    var curIdx = $scope.bsBoardClockIndex['board' + board];
    var wasRuled = !!($scope.bsClockBoardRuleApplied && $scope.bsClockBoardRuleApplied[board]) ||
      !!(savedRule && $scope.bsValidClockIndex(curIdx) && Number(curIdx) === Number(savedRule.index));
    if (pid) {
      if ($scope.bsClockBoardIdleRestored) $scope.bsClockBoardIdleRestored[board] = null;
      var rule = $scope.bsClockRuleForPool(pid);
      if (rule && $scope.bsValidClockIndex(rule.index)) {
        if (!wasRuled && $scope.bsValidClockIndex(curIdx)) {
          $scope.bsClockBoardBaseDraft[board] = Number(curIdx);
        }
        if ($scope.bsClockMode === 'global') {
          var gIdx = $scope.bsValidClockIndex($scope.bsGlobalClockIndex.index) ? Number($scope.bsGlobalClockIndex.index) : 30;
          [0, 1, 2].forEach(function(b) {
            if (b !== board && !$scope.bsClockBoardIdle(b)) {
              $scope.bsBoardClockIndex['board' + b] = gIdx;
              $scope.bsBoardNominalMHz['board' + b] = $scope.bsNominalFromClockIndex(gIdx);
            }
          });
          if (gIdx !== rule.index) $scope.bsClockMode = 'individual';
        }
        $scope.bsBoardClockIndex['board' + board] = rule.index;
        $scope.bsBoardNominalMHz['board' + board] = $scope.bsNominalFromClockIndex(rule.index);
        $scope.bsClockBoardRuleApplied[board] = true;
        $scope.bsClockEditedBoards[board] = false;
      } else {
        if (wasRuled) {
          var baseIdx = $scope.bsClockBoardBaseIndexFor(board);
          if ($scope.bsClockMode === 'global') {
            var gIdxUnruled = $scope.bsValidClockIndex($scope.bsGlobalClockIndex.index) ? Number($scope.bsGlobalClockIndex.index) : 30;
            if (gIdxUnruled !== baseIdx) {
              [0, 1, 2].forEach(function(b) {
                if (b !== board && !$scope.bsClockBoardIdle(b)) {
                  $scope.bsBoardClockIndex['board' + b] = gIdxUnruled;
                  $scope.bsBoardNominalMHz['board' + b] = $scope.bsNominalFromClockIndex(gIdxUnruled);
                }
              });
              $scope.bsClockMode = 'individual';
            }
          }
          $scope.bsBoardClockIndex['board' + board] = baseIdx;
          $scope.bsBoardNominalMHz['board' + board] = $scope.bsNominalFromClockIndex(baseIdx);
          $scope.bsClockEditedBoards[board] = false;
        } else if (!$scope.bsValidClockIndex(curIdx)) {
          $scope.bsBoardClockIndex['board' + board] = 30;
          $scope.bsBoardNominalMHz['board' + board] = 400;
          $scope.bsClockEditedBoards[board] = false;
        }
        $scope.bsClockBoardRuleApplied[board] = false;
      }
    } else {
      // Idling a board discards any unsaved manual clock edit on that board so the
      // idle preview, confirmation dialog, and server-side save stay aligned.
      if ($scope.bsClockBoardManualBase) $scope.bsClockBoardManualBase[board] = null;
      if ($scope.bsClockBoardBaseDraft) $scope.bsClockBoardBaseDraft[board] = null;
      if ($scope.bsClockEditedBoards) $scope.bsClockEditedBoards[board] = false;
      var savedRules = $scope.bsClockRules || {};
      var hasSavedBase = angular.isArray(savedRules.base_indices) && savedRules.base_indices.length === 3 &&
        $scope.bsValidClockIndex(savedRules.base_indices[board]);
      var savedBoardIdx = $scope.bsSavedBoardClockIndex(board);
      var idleBase = hasSavedBase
        ? Number(savedRules.base_indices[board])
        : (savedRule && savedBoardIdx === Number(savedRule.index) ? 30 : savedBoardIdx);
      if ($scope.bsClockBoardIdleRestored) $scope.bsClockBoardIdleRestored[board] = idleBase;
      if ($scope.bsClockMode === 'global') {
        var gIdxIdle = $scope.bsValidClockIndex($scope.bsGlobalClockIndex.index) ? Number($scope.bsGlobalClockIndex.index) : 30;
        if (gIdxIdle !== idleBase) {
          [0, 1, 2].forEach(function(b) {
            if (b !== board && !$scope.bsClockBoardIdle(b)) {
              $scope.bsBoardClockIndex['board' + b] = gIdxIdle;
              $scope.bsBoardNominalMHz['board' + b] = $scope.bsNominalFromClockIndex(gIdxIdle);
            }
          });
          $scope.bsClockMode = 'individual';
        }
      }
      $scope.bsBoardClockIndex['board' + board] = idleBase;
      $scope.bsBoardNominalMHz['board' + board] = $scope.bsNominalFromClockIndex(idleBase);
      $scope.bsClockBoardRuleApplied[board] = false;
    }
    $scope.bsUpdateClockOverride();
    if ($scope.clockForm) $scope.clockForm.$setDirty();
  };

  $scope.bsClockBoardPoolsDirty = function() {
    return Object.keys($scope.bsClockBoardPoolDrafts()).length > 0;
  };

  $scope.bsBuildNextBoardAssignments = function() {
    var out = {};
    for (var i = 0; i < 3; i++) {
      var bid = String(i);
      var pri = ($scope.bsClockBoardPools && $scope.bsClockBoardPools[bid]) ? String($scope.bsClockBoardPools[bid]) : null;
      var savedSlot = ($scope.assignments || {})[bid];
      var savedFo = (savedSlot && typeof savedSlot === 'object' && savedSlot.failover) ? String(savedSlot.failover) : null;
      var fo = null;
      if (pri && savedFo && savedFo !== pri) {
        var priMeta = $scope.bsClockFindPoolMeta(pri);
        var foMeta = $scope.bsClockFindPoolMeta(savedFo);
        if (priMeta && foMeta && priMeta.algo === foMeta.algo) {
          fo = savedFo;
        }
      }
      out[bid] = {primary: pri, failover: fo};
    }
    return out;
  };

  $scope.bsClockBoardAlgoLabel = function(board) {
    var bid = String(board);
    var poolId = ($scope.bsClockMultiAlgoEnabled() && $scope.bsClockBoardPoolsLoaded)
      ? (($scope.bsClockBoardPools && $scope.bsClockBoardPools[bid]) || '')
      : (($scope.assignments && $scope.assignments[bid] && $scope.assignments[bid].primary) || '');
    if (poolId) {
      var meta = $scope.bsClockFindPoolMeta(poolId);
      if (meta) return $scope.bsClockAlgoLabel(meta.algo);
    } else if ($scope.bsClockMultiAlgoEnabled() && $scope.bsClockBoardPoolsLoaded) {
      return 'Idle';
    }
    var live = $scope.bsLiveClockBoard(board);
    if (live && live.Algo && live.Algo !== 'None') return $scope.bsClockAlgoLabel(live.Algo);
    return 'Idle';
  };

  $scope.bsClockGlobalAlgoSummary = function() {
    var algos = [];
    var parts = [];
    for (var i = 0; i < 3; i++) {
      var lbl = $scope.bsClockBoardAlgoLabel(i);
      if (lbl !== 'Idle') {
        if (algos.indexOf(lbl) < 0) algos.push(lbl);
        parts.push('B' + i + ' ' + $scope.bsClockAlgoShortTag(lbl === 'Blakecoin' ? 'blake256r8' : lbl));
      } else {
        parts.push('B' + i + ' Idle');
      }
    }
    if (!algos.length) return 'All boards idle';
    if (algos.length === 1 && parts.every(function(p) { return p.indexOf('Idle') < 0; })) {
      return 'All boards: ' + algos[0];
    }
    return 'Active: ' + parts.join(' \u00b7 ');
  };

  $scope.bsOptionIndex = function(key) {
    if (!angular.isArray($scope.options)) return -1;
    for (var i = 0; i < $scope.options.length; i++) {
      if ($scope.options[i] && $scope.options[i].key === key) return i;
    }
    return -1;
  };

  var bsClockOptionKeys = [
    'baikal-options', 'baikal-clock-mode', 'blakestream-clock-scope',
    'baikal-board-clocks', 'baikal-experimental-clock-index', 'baikal-board-clock-index'
  ];

  // CtrlMain owns the array and replaces it on Reload Options. Mutate only
  // the affected rows so CtrlMiner keeps inheriting it and other edits survive.
  var bsReplaceOptionKeys = function(keys, rows) {
    var options = $scope.options;
    if (!angular.isArray(options)) return;
    var pending = Object.create(null);
    rows.forEach(function(row) {
      if (row && keys.indexOf(row.key) >= 0) pending[row.key] = row;
    });
    for (var i = options.length - 1; i >= 0; i--) {
      var key = options[i] && options[i].key;
      if (keys.indexOf(key) < 0) continue;
      if (pending[key]) {
        options[i] = pending[key];
        delete pending[key];
      } else {
        options.splice(i, 1);
      }
    }
    keys.forEach(function(key) {
      if (pending[key]) options.push(pending[key]);
    });
  };

  $scope.bsMergeClockOptions = function(rows, includeManualFan) {
    bsReplaceOptionKeys(includeManualFan ? bsClockOptionKeys.concat('baikal-fan') : bsClockOptionKeys, rows);
  };

  $scope.bsMinerOptionsReady = function() {
    return angular.isArray($scope.options) && $scope.options.length > 0;
  };

  $scope.bsParseInt = function(value, fallback) {
    var parsed = parseInt(value, 10);
    return isNaN(parsed) ? fallback : parsed;
  };

  $scope.bsClampClock = function(value) {
    var clock = $scope.bsParseInt(value, 400);
    return $scope.bsValidatedClocks.indexOf(clock) >= 0 ? clock : 400;
  };

  $scope.bsNormalizeClockMode = function(value, hasLegacyBoardClocks) {
    if (value === 'global' || value === 'individual') return value;
    return hasLegacyBoardClocks ? 'individual' : 'global';
  };

  $scope.bsEffectiveGlobalClock = function() {
    return $scope.bsExperimentalClockIndex.enabled ? $scope.bsGlobalClockIndex.mhz : 400;
  };

  $scope.bsSelectClockMode = function(mode) {
    if ($scope.bsClockSaving) return;
    mode = $scope.bsNormalizeClockMode(mode, false);
    if (typeof $scope.bsCancelClockSettingsSave === 'function') $scope.bsCancelClockSettingsSave();
    if ($scope.bsClockMode === mode) return;
    $scope.bsClockMode = mode;
    $scope.bsUpdateClockOverride();
    if ($scope.clockForm) $scope.clockForm.$setDirty();
  };

  $scope.bsClockModePanelKeydown = function(mode, ev) {
    if (!ev || (ev.keyCode !== 13 && ev.keyCode !== 32)) return;
    ev.preventDefault();
    $scope.bsSelectClockMode(mode);
  };

  $scope.bsNormalizeBoardClock = function(value, fallback) {
    var clock = $scope.bsParseInt(value, fallback);
    return $scope.bsValidatedClocks.indexOf(clock) >= 0 ? clock : 400;
  };

  $scope.bsUpdateClockOverride = function() {
    var values = $scope.bsClockIndexValues();
    // Invalid drafts stay on the strict validation path, never fall back to default.
    $scope.bsExperimentalClockIndex.enabled = !values || values.some(function(value) { return value !== 30; });
  };

  $scope.bsValidClockIndex = function(value) {
    return (typeof value === 'number' || typeof value === 'string') &&
      /^(?:[89]|[12][0-9]|3[0-2])$/.test(String(value));
  };

  $scope.bsClockIndexValues = function() {
    if ($scope.bsClockMode === 'global') {
      var index = $scope.bsGlobalClockIndex.index;
      return $scope.bsValidClockIndex(index) ? [Number(index), Number(index), Number(index)] : null;
    }
    var values = [];
    for (var i = 0; i < 3; i++) {
      var raw = $scope.bsClockBoardIdle(i)
        ? ($scope.bsClockBoardIdleRestored && $scope.bsValidClockIndex($scope.bsClockBoardIdleRestored[i])
            ? $scope.bsClockBoardIdleRestored[i]
            : $scope.bsSavedBoardClockIndex(i))
        : $scope.bsBoardClockIndex['board' + i];
      if (!$scope.bsValidClockIndex(raw)) return null;
      values.push(Number(raw));
    }
    return values;
  };

  $scope.bsSavedBoardClockIndex = function(board) {
    var option = $scope.bsOptionIndex('baikal-board-clock-index');
    var value = option < 0 ? 30 : String($scope.options[option].value).split(':')[board];
    return $scope.bsValidClockIndex(value) ? Number(value) : 30;
  };

  $scope.bsNominalFromClockIndex = function(value) {
    // Firmware echoes (including 480 for index 30) are not public MHz labels.
    return $scope.bsValidClockIndex(value) && Number(value) === 30 ? 400 : null;
  };

  $scope.bsClockIndexFromNominal = function(value) {
    return (typeof value === 'number' || typeof value === 'string') && String(value) === '400' ? 30 : null;
  };

  $scope.bsRefreshNominalClocks = function() {
    $scope.bsGlobalClockIndex.mhz = $scope.bsNominalFromClockIndex($scope.bsGlobalClockIndex.index);
    [0, 1, 2].forEach(function(i) {
      $scope.bsBoardNominalMHz['board' + i] = $scope.bsNominalFromClockIndex($scope.bsBoardClockIndex['board' + i]);
    });
  };

  $scope.bsLinkedClockChanged = function(board, source) {
    if ($scope.bsClockSaving) return;
    if (typeof $scope.bsCancelClockSettingsSave === 'function') $scope.bsCancelClockSettingsSave();
    $scope.bsClockExplicitReset = false;
    if (board === 'global') {
      if (source === 'mhz') $scope.bsGlobalClockIndex.index = $scope.bsClockIndexFromNominal($scope.bsGlobalClockIndex.mhz);
      else $scope.bsGlobalClockIndex.mhz = $scope.bsNominalFromClockIndex($scope.bsGlobalClockIndex.index);
      if ($scope.bsValidClockIndex($scope.bsGlobalClockIndex.index)) {
        var gVal = Number($scope.bsGlobalClockIndex.index);
        [0, 1, 2].forEach(function(b) {
          $scope.bsClockBoardBaseDraft[b] = gVal;
          $scope.bsClockBoardManualBase[b] = gVal;
          $scope.bsClockBoardRuleApplied[b] = false;
          $scope.bsClockEditedBoards[b] = true;
        });
      }
    } else {
      var key = 'board' + board;
      if (source === 'mhz') $scope.bsBoardClockIndex[key] = $scope.bsClockIndexFromNominal($scope.bsBoardNominalMHz[key]);
      else $scope.bsBoardNominalMHz[key] = $scope.bsNominalFromClockIndex($scope.bsBoardClockIndex[key]);
      if ($scope.bsValidClockIndex($scope.bsBoardClockIndex[key])) {
        var bVal = Number($scope.bsBoardClockIndex[key]);
        $scope.bsClockBoardBaseDraft[board] = bVal;
        $scope.bsClockBoardManualBase[board] = bVal;
      }
      $scope.bsClockBoardRuleApplied[board] = false;
      $scope.bsClockEditedBoards[board] = true;
    }
    $scope.bsUpdateClockOverride();
    if ($scope.clockForm) $scope.clockForm.$setDirty();
  };

  $scope.bsClockRuntimeMode = function() {
    // All-boards custom is a batch of existing per-board commands, not dest=1.
    return $scope.bsExperimentalClockIndex.enabled ? 'individual' : $scope.bsClockMode;
  };

  $scope.bsEnsureClockScopeOption = function(scope) {
    bsReplaceOptionKeys(['blakestream-clock-scope'], [
      {key: 'blakestream-clock-scope', value: scope, description: 'Clock control scope (presentation only)'}
    ]);
  };

  $scope.bsLiveClockBoard = function(board) {
    var age = Date.now() - ($scope.bsStatusReceivedAt || 0);
    var maxAge = Math.max(30000, Math.min(120000, (Number($scope.intervalMax) || 20) * 2000));
    if (age < 0 || age > maxAge || !$scope.status || !$scope.status.minerUp) return null;
    var devs = $scope.status.devs || [];
    for (var i = 0; i < devs.length; i++) {
      if (devs[i] && Number(devs[i].ID) === board) return devs[i];
    }
    return null;
  };

  $scope.bsClockCommandState = function(board) {
    if ($scope.bsClockBoardIdle(board)) return 'Idle';
    var live = $scope.bsLiveClockBoard(board);
    if (!live || !$scope.bsValidClockIndex(live.SentClockIndex)) return 'Command unavailable';
    return 'Sent Index ' + live.SentClockIndex + (live.CommandVerified ? ' / confirmed' : ' / unconfirmed');
  };

  $scope.bsClockBoardIdle = function(board) {
    if ($scope.bsClockMultiAlgoEnabled() && $scope.bsClockBoardPoolsLoaded) {
      return !($scope.bsClockBoardPools && $scope.bsClockBoardPools[String(board)]);
    }
    var assigned = ($scope.assignments || {})[String(board)];
    if (assigned && !assigned.primary) return true;
    var live = $scope.bsLiveClockBoard(board);
    return !!live && (live.Enabled === 'N' || (live.EffectivePool != null && live.EffectivePool < 0));
  };

  $scope.bsClockActiveBoards = function() {
    return [0, 1, 2].filter(function(board) { return !$scope.bsClockBoardIdle(board); });
  };

  $scope.bsDefaultPartialClockMode = function() {
    if ($scope.bsMinerTab !== 'clocks' || $scope.bsClockMode !== 'global' ||
        !$scope.bsMinerOptionsReady() || $scope.bsClockSettingsChanged()) return;
    var active = $scope.bsClockActiveBoards();
    if (active.length === 0 || active.length === 3) return;
    active.forEach(function(board) {
      $scope.bsBoardClockIndex['board' + board] = $scope.bsGlobalClockIndex.index;
    });
    $scope.bsClockMode = 'individual';
    $scope.bsRefreshNominalClocks();
    $scope.bsUpdateClockOverride();
    $scope.bsCaptureClockSettingsBaseline();
  };

  $scope.bsClockBaselineRow = function(index, board) {
    var data = $scope.status && $scope.status.clockBaseline;
    if (!$scope.bsValidClockIndex(index) || !data || data.source !== 'lab-example' ||
        data.algorithm !== 'blake256r8' || !angular.isArray(data.rows)) return null;
    var boards = board === 'global' ? $scope.bsClockActiveBoards() : [board];
    if (!boards.length || !boards.every(function(id) {
      if ($scope.bsClockBoardIdle(id)) return false;
      var live = $scope.bsLiveClockBoard(id);
      if (live) return live.ClockBaselineCompatible === true || live.ClockBaselineEditorReference === true;
      // A stopped miner has no live command telemetry; its published lab
      // reference can still be shown for the saved, supported pool algorithm.
      var assigned = ($scope.assignments || {})[String(id)];
      var primary = assigned && assigned.primary;
      if (!primary) return false;
      var categories = ($scope.savedPools && $scope.savedPools.categories) || [];
      return categories.some(function(category) {
        return (category.pools || []).some(function(pool) {
          var algo = String((category && category.algo) || pool.algo || 'blake256r8').trim().toLowerCase();
          return pool.id === primary && (algo === 'blake256r8' || algo === 'blakecoin');
        });
      });
    })) return null;
    for (var i = 0; i < data.rows.length; i++) {
      if (data.rows[i].clock_index === Number(index)) return data.rows[i];
    }
    return null;
  };

  $scope.bsClockDisplayIndex = function(board) {
    return board === 'global' || $scope.bsClockMode === 'global'
      ? $scope.bsGlobalClockIndex.index : $scope.bsBoardClockIndex['board' + board];
  };

  $scope.bsClockEstimate = function(board) {
    return $scope.bsClockBaselineRow($scope.bsClockDisplayIndex(board), board);
  };

  $scope.bsClockMHzText = function(board) {
    if (board !== 'global' && $scope.bsClockBoardIdle(board)) return '\u2014';
    if (board === 'global' && !$scope.bsClockActiveBoards().length) return 'Unavailable';
    var index = $scope.bsClockDisplayIndex(board), row = $scope.bsClockEstimate(board);
    if ($scope.bsValidClockIndex(index) && Number(index) === 30) return '400';
    return row && typeof row.estimated_mhz === 'number' && isFinite(row.estimated_mhz)
      ? String(Math.round(row.estimated_mhz)) : 'Unavailable';
  };

  $scope.bsClockBoardAlgoCanonical = function(board) {
    var bid = String(board);
    var poolId = ($scope.bsClockMultiAlgoEnabled() && $scope.bsClockBoardPoolsLoaded)
      ? (($scope.bsClockBoardPools && $scope.bsClockBoardPools[bid]) || '')
      : (($scope.assignments && $scope.assignments[bid] && $scope.assignments[bid].primary) || '');
    if (poolId) {
      var meta = $scope.bsClockFindPoolMeta(poolId);
      if (meta && meta.algo) return $scope.bsClockAlgoCanonical(meta.algo);
    } else if ($scope.bsClockMultiAlgoEnabled() && $scope.bsClockBoardPoolsLoaded) {
      return null;
    }
    var live = $scope.bsLiveClockBoard(board);
    if (live && live.Algo && live.Algo !== 'None') return $scope.bsClockAlgoCanonical(live.Algo);
    return null;
  };

  $scope.bsClockPersonalEstimate = function(index, board) {
    if (!$scope.bsValidClockIndex(index)) return null;
    if (board !== 0 && board !== 1 && board !== 2) return null;
    if ($scope.bsClockBoardIdle(board)) return null;
    var algo = $scope.bsClockBoardAlgoCanonical(board);
    if (!algo) return null;
    var idxNum = Number(index);
    var estData = $scope.status && $scope.status.clockEstimates;
    if (estData && estData.entries && typeof estData.entries === 'object') {
      var minSec = Number(estData.min_seconds) >= 3600 ? Number(estData.min_seconds) : 3600;
      var isGood = function(e) {
        return !!(e && e.qualified === true && Number(e.seconds) >= minSec && Number(e.accepted) >= 50 &&
          typeof e.ghs === 'number' && isFinite(e.ghs) && e.ghs > 0);
      };
      var exact = estData.entries[board + ':' + algo + ':' + idxNum];
      if (isGood(exact)) {
        return {
          board: board, algo: algo, clock_index: idxNum,
          ghs: exact.ghs, seconds: Number(exact.seconds) || 0, accepted: Number(exact.accepted) || 0,
          stage: exact.stage || '1h', finalized: !!exact.finalized,
          qualified: true, sibling: false, source: 'Your history'
        };
      }
      var wSum = 0, secSum = 0, accSum = 0, sibCount = 0;
      var stageRank = {'1h': 1, '2w': 2, '4w': 3};
      var blendStage = null;
      var allFinalized = true;
      for (var b = 0; b <= 2; b++) {
        if (b === board) continue;
        var sib = estData.entries[b + ':' + algo + ':' + idxNum];
        if (!isGood(sib)) continue;
        var s = Number(sib.seconds);
        wSum += sib.ghs * s;
        secSum += s;
        accSum += Number(sib.accepted) || 0;
        var st = (sib.stage && stageRank[sib.stage]) ? sib.stage : '1h';
        if (blendStage === null || stageRank[st] < stageRank[blendStage]) blendStage = st;
        if (!sib.finalized) allFinalized = false;
        sibCount++;
      }
      if (secSum > 0 && wSum > 0 && sibCount > 0) {
        if (!blendStage) blendStage = '1h';
        if (blendStage === '4w' && !allFinalized) blendStage = '2w';
        return {
          board: board, algo: algo, clock_index: idxNum,
          ghs: Math.round((wSum / secSum) * 100) / 100,
          seconds: secSum, accepted: accSum,
          stage: blendStage, finalized: allFinalized,
          qualified: true, sibling: true, source: 'Sibling history'
        };
      }
    }
    // Legacy fixed-diff-32 personal history or verified default-index live Model fallback
    // when no staged estimate exists (matches f_status.php precedence when live board is on
    // the exact same board, algorithm, and clock index).
    var live = $scope.bsLiveClockBoard(board);
    if (live && live.CommandVerified &&
        (live.EstimateSource === 'Your history' || (!live.ExperimentalClock && live.EstimateSource === 'Model')) &&
        typeof live.EstimatedHashrate === 'number' && isFinite(live.EstimatedHashrate) && live.EstimatedHashrate > 0) {
      var liveAlgo = live.Algo && live.Algo !== 'None' ? $scope.bsClockAlgoCanonical(live.Algo) : null;
      var liveIdx = $scope.bsValidClockIndex(live.SentClockIndex) ? Number(live.SentClockIndex)
        : (!live.ExperimentalClock && (Number(live.Clock) === 400 || Number(live.RequestedClock) === 400) ? 30 : null);
      if (liveAlgo === algo && liveIdx === idxNum) {
        return {
          board: board, algo: algo, clock_index: idxNum,
          ghs: Math.round((live.EstimatedHashrate / 1000) * 100) / 100,
          seconds: Number(live.EstimateSeconds) || 0,
          stage: live.EstimateStage || null,
          finalized: false,
          qualified: true, sibling: false,
          source: live.EstimateSource
        };
      }
    }
    return null;
  };

  $scope.bsClockGHsTitle = function(board) {
    if (board !== 'global') {
      if ($scope.bsClockBoardIdle(board)) return 'Idle';
      var idx = $scope.bsClockDisplayIndex(board);
      var personal = $scope.bsClockPersonalEstimate(idx, board);
      if (personal) {
        var st = personal.stage ? (' (' + (personal.stage === '4w' ? '4w finalized' : personal.stage) + ')') : '';
        var src = personal.source || (personal.sibling ? 'Sibling history' : 'Your history');
        return src + st;
      }
      var row = $scope.bsClockEstimate(board);
      return (row && typeof row.ghs === 'number' && isFinite(row.ghs) && row.ghs > 0) ? 'Lab baseline' : 'Unavailable';
    }
    var active = $scope.bsClockActiveBoards();
    if (!active.length) return 'Unavailable';
    var algos = [], sources = [];
    for (var i = 0; i < active.length; i++) {
      var bid = active[i];
      var a = $scope.bsClockBoardAlgoCanonical(bid);
      if (a && algos.indexOf(a) < 0) algos.push(a);
      var src = $scope.bsClockGHsTitle(bid);
      if (src && sources.indexOf(src) < 0) sources.push(src);
    }
    if (algos.length > 1) return 'Mixed algorithms';
    return sources.length === 1 ? sources[0] : (sources.length > 1 ? 'Mixed sources' : 'Unavailable');
  };

  $scope.bsClockGHsAriaLabel = function(board) {
    var text = $scope.bsClockGHsText(board, board === 'global');
    var detail = $scope.bsClockGHsTitle(board);
    var prefix = board === 'global' ? 'Global estimated GH/s' : ('Board ' + board + ' estimated GH/s');
    return prefix + ': ' + text + (detail && detail !== text ? ' (' + detail + ')' : '');
  };

  $scope.bsClockGHsNumber = function(board) {
    if ($scope.bsClockBoardIdle(board)) return null;
    var idx = $scope.bsClockDisplayIndex(board);
    var personal = $scope.bsClockPersonalEstimate(idx, board);
    if (personal) return personal.ghs;
    var row = $scope.bsClockEstimate(board);
    return row && typeof row.ghs === 'number' && isFinite(row.ghs) && row.ghs > 0 ? row.ghs : null;
  };

  $scope.bsClockGHsText = function(board, total) {
    if (board !== 'global') {
      if ($scope.bsClockBoardIdle(board)) return '\u2014';
      var val = $scope.bsClockGHsNumber(board);
      return val !== null ? val.toFixed(1) : 'Unavailable';
    }
    var active = $scope.bsClockActiveBoards();
    if (!active.length) return 'Unavailable';
    var algos = [];
    var hasPersonal = false;
    var values = [];
    for (var i = 0; i < active.length; i++) {
      var bid = active[i];
      var a = $scope.bsClockBoardAlgoCanonical(bid);
      if (a && algos.indexOf(a) < 0) algos.push(a);
      if ($scope.bsClockPersonalEstimate($scope.bsClockDisplayIndex('global'), bid)) hasPersonal = true;
      values.push($scope.bsClockGHsNumber(bid));
    }
    if (algos.length > 1) return 'Unavailable';
    if (hasPersonal) {
      if (values.every(function(v) { return v !== null; })) {
        var sum = values.reduce(function(acc, v) { return acc + v; }, 0);
        return (total ? sum : (sum / active.length)).toFixed(1);
      }
      return 'Unavailable';
    }
    var row = $scope.bsClockEstimate('global');
    return row && typeof row.ghs === 'number' && isFinite(row.ghs) && row.ghs > 0
      ? (row.ghs * (total ? active.length : 1)).toFixed(1) : 'Unavailable';
  };

  $scope.bsClockIndexTrialState = function(board) {
    var values = $scope.bsClockIndexValues();
    var value = values ? values[board] : null;
    if (!$scope.bsValidClockIndex(value)) return 'Enter 8-32';
    var row = $scope.bsClockBaselineRow(value, board);
    var observed = row ? row.measured_boards : null;
    return (observed ? observed.indexOf(board) >= 0 : $scope.bsClockIndexObserved[board].indexOf(Number(value)) >= 0)
      ? 'Preliminary board data' : 'Untested on this board';
  };

  $scope.bsClockPersonalEstimateLabel = function(personalEst) {
    if (!personalEst) return '';
    if (personalEst.source === 'Model') return 'Model';
    return personalEst.sibling ? 'sibling history' : 'recorded avg';
  };

  $scope.bsClockPreview = function(indices, experimental) {
    var rows = [];
    var showPools = $scope.bsClockMultiAlgoEnabled() && $scope.bsClockBoardPoolsLoaded;
    for (var i = 0; i < 3; i++) {
      if ($scope.bsClockBoardIdle(i)) {
        rows.push('Board ' + i + ': Idle');
        continue;
      }
      var live = $scope.bsLiveClockBoard(i);
      var previous = live && $scope.bsValidClockIndex(live.SentClockIndex)
        ? 'Index ' + live.SentClockIndex
        : 'unavailable';
      var nominal = $scope.bsNominalFromClockIndex(indices[i]);
      var personalEst = $scope.bsClockPersonalEstimate(indices[i], i);
      var estimate = $scope.bsClockBaselineRow(indices[i], i);
      var estimateText = personalEst
        ? ' ' + personalEst.ghs.toFixed(1) + ' GH/s ' + $scope.bsClockPersonalEstimateLabel(personalEst)
        : (estimate ? ' ' + estimate.ghs.toFixed(1) + ' GH/s lab estimate' : '');
      var mhzText = nominal !== null ? nominal + ' MHz' :
        (estimate && estimate.estimated_mhz !== null ? Math.round(estimate.estimated_mhz) + ' MHz est.' : 'MHz unmapped');
      var poolTag = '';
      if (showPools) {
        var pid = $scope.bsClockBoardPools[String(i)];
        var meta = $scope.bsClockFindPoolMeta(pid);
        if (meta) {
          var esc = typeof $scope.bsHtmlEscape === 'function' ? $scope.bsHtmlEscape : function(s) { return String(s); };
          poolTag = ' [' + esc(meta.name) + ' &middot; ' + esc($scope.bsClockAlgoLabel(meta.algo)) + ']';
        }
      }
      rows.push('Board ' + i + poolTag + ': ' + previous + ' &rarr; Index <b>' + indices[i] + '</b>' +
        estimateText + ' / ' + mhzText);
    }
    return '<p>' + rows.join('<br>') + '</p>';
  };

  $scope.bsClockPreviewRows = function(indices) {
    var rows = [];
    var showPools = $scope.bsClockMultiAlgoEnabled() && $scope.bsClockBoardPoolsLoaded;
    for (var i = 0; i < 3; i++) {
      if ($scope.bsClockBoardIdle(i)) {
        rows.push({board: i, idle: true});
        continue;
      }
      var live = $scope.bsLiveClockBoard(i);
      var previous = live && $scope.bsValidClockIndex(live.SentClockIndex)
        ? 'Index ' + live.SentClockIndex
        : 'unavailable';
      var nominal = $scope.bsNominalFromClockIndex(indices[i]);
      var personalEst = $scope.bsClockPersonalEstimate(indices[i], i);
      var estimate = $scope.bsClockBaselineRow(indices[i], i);
      var estimateText = personalEst
        ? personalEst.ghs.toFixed(1) + ' GH/s ' + $scope.bsClockPersonalEstimateLabel(personalEst)
        : (estimate ? estimate.ghs.toFixed(1) + ' GH/s lab estimate' : '');
      var mhzText = nominal !== null ? nominal + ' MHz' :
        (estimate && estimate.estimated_mhz !== null ? Math.round(estimate.estimated_mhz) + ' MHz est.' : 'MHz unmapped');
      var poolLabel = '';
      if (showPools) {
        var pid = $scope.bsClockBoardPools[String(i)];
        var meta = $scope.bsClockFindPoolMeta(pid);
        if (meta) {
          poolLabel = meta.name + ' \u00b7 ' + $scope.bsClockAlgoLabel(meta.algo);
        }
      }
      rows.push({
        board: i,
        idle: false,
        poolLabel: poolLabel,
        previous: previous,
        index: indices[i],
        estimateText: estimateText,
        mhzText: mhzText
      });
    }
    return rows;
  };

  $scope.bsClockSaving = false;
  $scope.bsClockRestarting = {active: false, preSession: '', sawDown: false};
  var bsClockRestartTimer = null;
  var bsMinerClockDestroyed = false;
  var bsClockOwnsRestartUi = false;

  $scope.bsSyncClockRestartUi = function() {
    if (bsMinerClockDestroyed || !$scope.bsRestartUi) return;
    var onClocksTab = ($scope.bsMinerTab === undefined || $scope.bsMinerTab === 'clocks');
    var want = onClocksTab &&
      !!($scope.bsClockSaving || ($scope.bsClockRestarting && $scope.bsClockRestarting.active));
    if (want) {
      $scope.bsRestartUi.clock = true;
      bsClockOwnsRestartUi = true;
    } else if (bsClockOwnsRestartUi) {
      $scope.bsRestartUi.clock = false;
      bsClockOwnsRestartUi = false;
    }
  };

  $scope.bsClearClockRestarting = function() {
    if (bsClockRestartTimer && typeof $timeout !== 'undefined' && $timeout && typeof $timeout.cancel === 'function') {
      $timeout.cancel(bsClockRestartTimer);
    }
    bsClockRestartTimer = null;
    if ($scope.bsClockRestarting) {
      $scope.bsClockRestarting.active = false;
      $scope.bsClockRestarting.preSession = '';
      $scope.bsClockRestarting.sawDown = false;
    }
    $scope.bsSyncClockRestartUi();
  };

  function bsCheckClockRestartDone() {
    var r = $scope.bsClockRestarting;
    if (!r || !r.active) return;
    var st = $scope.status || {};
    if (st.minerUp === false || st.minerDown === true) {
      r.sawDown = true;
      return;
    }
    var curSession = st.minerSession || '';
    if (st.minerUp === true) {
      if (r.preSession && curSession) {
        if (curSession !== r.preSession) $scope.bsClearClockRestarting();
        else r.sawDown = false;
      } else if (r.sawDown) {
        $scope.bsClearClockRestarting();
      }
    }
  }

  function bsStartClockRestarting(preSession, preMinerUp) {
    $scope.bsClearClockRestarting();
    if (bsMinerClockDestroyed) return;
    $scope.bsClockRestarting = {active: true, preSession: preSession || '', sawDown: !preMinerUp};
    $scope.bsSyncClockRestartUi();
    if (typeof $timeout === 'function') {
      bsClockRestartTimer = $timeout(function() {
        bsClockRestartTimer = null;
        $scope.bsClearClockRestarting();
      }, 25000);
    }
    bsCheckClockRestartDone();
  }

  if (typeof $scope.$watch === 'function') {
    $scope.$watch('status.minerSession', bsCheckClockRestartDone);
    $scope.$watch('status.minerUp', bsCheckClockRestartDone);
    $scope.$watch('status.minerDown', bsCheckClockRestartDone);
  }
  if (typeof $scope.$on === 'function') {
    $scope.$on('$destroy', function() {
      bsMinerClockDestroyed = true;
      $scope.bsClearClockRestarting();
      if (bsClockOwnsRestartUi && $scope.bsRestartUi) {
        $scope.bsRestartUi.clock = false;
      }
      bsClockOwnsRestartUi = false;
    });
  }

  $scope.bsClockSaveConfirm = {
    open: false,
    title: '',
    experimental: false,
    mode: 'individual',
    recover: null,
    cutoff: null,
    rows: [],
    messageHtml: '',
    apply: null
  };

  $scope.bsCancelClockSettingsSave = function() {
    if (!$scope.bsClockSaveConfirm) return;
    $scope.bsClockSaveConfirm.open = false;
    $scope.bsClockSaveConfirm.apply = null;
  };

  $scope.bsConfirmClockSettingsSave = function() {
    var fn = $scope.bsClockSaveConfirm && $scope.bsClockSaveConfirm.apply;
    if (!$scope.bsClockSaveConfirm || !$scope.bsClockSaveConfirm.open || typeof fn !== 'function') return;
    $scope.bsCancelClockSettingsSave();
    fn();
  };

  $scope.bsDefaultClock = function(mode) {
    if ($scope.bsClockSaving) return;
    $scope.bsCancelClockSettingsSave();
    $scope.bsClockMode = $scope.bsNormalizeClockMode(mode, false);
    if ($scope.bsClockMode === 'global') {
      $scope.bsClockExplicitReset = true;
      $scope.bsGlobalClockIndex = {index: 30, mhz: 400};
      [0, 1, 2].forEach(function(board) {
        $scope.bsClockBoardBaseDraft[board] = 30;
        $scope.bsClockBoardManualBase[board] = 30;
        $scope.bsClockBoardRuleApplied[board] = false;
        $scope.bsClockEditedBoards[board] = true;
      });
    } else {
      var activeBoards = $scope.bsClockActiveBoards();
      // Only treat individual Default as a full reset when all 3 boards are active;
      // otherwise reset only active boards so idle boards preserve their saved bases.
      $scope.bsClockExplicitReset = (activeBoards.length === 3);
      activeBoards.forEach(function(board) {
        $scope.bsBoardClockIndex['board' + board] = 30;
        $scope.bsBoardNominalMHz['board' + board] = 400;
        $scope.bsClockBoardBaseDraft[board] = 30;
        $scope.bsClockBoardManualBase[board] = 30;
        $scope.bsClockBoardRuleApplied[board] = false;
        $scope.bsClockEditedBoards[board] = true;
      });
    }
    $scope.bsClock.mhz = 400;
    $scope.bsBoardClocks = {board0: 400, board1: 400, board2: 400};
    $scope.bsUpdateClockOverride();
    if ($scope.clockForm) $scope.clockForm.$setDirty();
  };

  $scope.bsEnsureExperimentalOptions = function(enabled, values) {
    bsReplaceOptionKeys(['baikal-experimental-clock-index', 'baikal-board-clock-index'], enabled ? [
      {key: 'baikal-experimental-clock-index', value: true, description: 'Explicit experimental clock index control'},
      {key: 'baikal-board-clock-index', value: values.join(':'), description: 'Board 0:1:2 clock indices, not MHz'}
    ] : []);
  };

  $scope.bsBoardClockArray = function(boardClocks, fallback) {
    boardClocks = boardClocks || {};
    fallback = $scope.bsClampClock(fallback);
    return [
      $scope.bsNormalizeBoardClock(boardClocks.board0, fallback),
      $scope.bsNormalizeBoardClock(boardClocks.board1, fallback),
      $scope.bsNormalizeBoardClock(boardClocks.board2, fallback)
    ];
  };

  $scope.bsBoardClockObject = function(values, fallback) {
    values = angular.isArray(values) ? values : [];
    fallback = $scope.bsClampClock(fallback);
    return {
      board0: $scope.bsNormalizeBoardClock(values[0], fallback),
      board1: $scope.bsNormalizeBoardClock(values[1], fallback),
      board2: $scope.bsNormalizeBoardClock(values[2], fallback)
    };
  };

  $scope.bsParseBaikalBoardClocks = function(value, fallback) {
    var text = (value === undefined || value === null) ? '' : String(value);
    var parts = text.split(':');
    if (parts.length !== 3) parts = [fallback, fallback, fallback];
    return $scope.bsBoardClockObject(parts, fallback);
  };

  $scope.bsClampTemp = function(value, fallback) {
    var temp = $scope.bsParseInt(value, fallback);
    if (temp < $scope.bsClockTempLimits.min) temp = $scope.bsClockTempLimits.min;
    if (temp > $scope.bsClockTempLimits.max) temp = $scope.bsClockTempLimits.max;
    return temp;
  };

  $scope.bsNormalizeClockTemps = function(parsed) {
    parsed.recover = $scope.bsClampTemp(parsed.recover, 40);
    parsed.cutoff = $scope.bsClampTemp(parsed.cutoff, 55);
    if (parsed.recover >= parsed.cutoff) {
      parsed.recover = 40;
      parsed.cutoff = 55;
    }
    return parsed;
  };

  $scope.bsParseBaikalOptions = function(value) {
    var parsed = {clock: 400, recover: 40, cutoff: 55};
    var text = (value === undefined || value === null) ? '' : String(value);
    var parts = text.split(':');

    if (parts.length >= 3) {
      parsed.clock = $scope.bsParseInt(parts[0], parsed.clock);
      parsed.recover = $scope.bsParseInt(parts[1], parsed.recover);
      parsed.cutoff = $scope.bsParseInt(parts[2], parsed.cutoff);
    } else if (parts.length >= 2 && text !== '') {
      // Backward-compatible old format: recover:cutoff.
      parsed.recover = $scope.bsParseInt(parts[0], parsed.recover);
      parsed.cutoff = $scope.bsParseInt(parts[1], parsed.cutoff);
    } else if (parts.length === 1 && parts[0] !== '') {
      parsed.clock = $scope.bsParseInt(parts[0], parsed.clock);
    }

    parsed.clock = $scope.bsClampClock(parsed.clock);
    return $scope.bsNormalizeClockTemps(parsed);
  };

  $scope.bsClockSettingsState = function(excludePools) {
    if (!$scope.bsClock || !$scope.bsBoardClocks) return null;
    var text = function(value) {
      return (value === undefined || value === null) ? '' : String(value).trim();
    };
    var baseOverrideSig = null;
    if ($scope.bsClockMultiAlgoEnabled()) {
      var rules = $scope.bsClockRules || {};
      var hasRules = !!(
        (rules.categories && Object.keys(rules.categories).length) ||
        (rules.pools && Object.keys(rules.pools).length)
      );
      var hasManualBase = [0, 1, 2].some(function(b) {
        return $scope.bsClockBoardManualBase && $scope.bsValidClockIndex($scope.bsClockBoardManualBase[b]);
      });
      if (hasRules && ($scope.bsClockExplicitReset || hasManualBase)) {
        var savedBase = (angular.isArray(rules.base_indices) && rules.base_indices.length === 3)
          ? rules.base_indices.map(Number) : [30, 30, 30];
        var savedBaseExp = !!rules.base_experimental;
        var nextBase = $scope.bsClockExplicitReset
          ? [30, 30, 30]
          : [0, 1, 2].map(function(b) {
              var mv = $scope.bsClockBoardManualBase && $scope.bsClockBoardManualBase[b];
              return $scope.bsValidClockIndex(mv) ? Number(mv) : savedBase[b];
            });
        var allManualStock = [0, 1, 2].every(function(b) {
          var mv = $scope.bsClockBoardManualBase && $scope.bsClockBoardManualBase[b];
          return $scope.bsValidClockIndex(mv) && Number(mv) === 30;
        });
        var nextBaseExp = $scope.bsClockExplicitReset
          ? false
          : (nextBase[0] !== 30 || nextBase[1] !== 30 || nextBase[2] !== 30
              ? true
              : (savedBaseExp && !allManualStock));
        if (nextBase[0] !== savedBase[0] || nextBase[1] !== savedBase[1] ||
            nextBase[2] !== savedBase[2] || nextBaseExp !== savedBaseExp) {
          baseOverrideSig = [nextBase[0], nextBase[1], nextBase[2], nextBaseExp];
        }
      }
    }
    return angular.toJson([
      $scope.bsNormalizeClockMode($scope.bsClockMode, false),
      text($scope.bsClock.mhz),
      text($scope.bsClock.recover),
      text($scope.bsClock.cutoff),
      text($scope.bsBoardClocks.board0),
      text($scope.bsBoardClocks.board1),
      text($scope.bsBoardClocks.board2),
      !!$scope.bsExperimentalClockIndex.enabled,
      $scope.bsExperimentalClockIndex.enabled ? $scope.bsClockIndexValues() : null,
      $scope.bsExperimentalClockIndex.enabled ? ($scope.bsClockMode === 'global'
        ? text($scope.bsGlobalClockIndex.mhz)
        : [0, 1, 2].map(function(i) { return text($scope.bsBoardNominalMHz['board' + i]); })) : null,
      (!excludePools && $scope.bsClockBoardPoolsDirty())
        ? [text($scope.bsClockBoardPools['0']), text($scope.bsClockBoardPools['1']), text($scope.bsClockBoardPools['2'])]
        : null,
      baseOverrideSig
    ]);
  };

  $scope.bsCaptureClockSettingsBaseline = function() {
    // Keep the clock/temp baseline independent of pending board-pool drafts so
    // an independent options refresh (e.g., Clock Rules apply) never absorbs an
    // unsaved pool selection as clean.
    $scope.bsClockSettingsBaseline = $scope.bsClockSettingsState(true);
    if ($scope.clockForm) $scope.clockForm.$setPristine();
  };

  $scope.bsClockSettingsChanged = function() {
    var current = $scope.bsClockSettingsState();
    return $scope.bsClockSettingsBaseline !== undefined &&
           current !== null &&
           current !== $scope.bsClockSettingsBaseline;
  };

  var bsSavedClockTemps = function() {
    var idx = $scope.bsOptionIndex('baikal-options');
    return $scope.bsParseBaikalOptions(idx >= 0 ? $scope.options[idx].value : '');
  };

  var bsSavedClockScope = function() {
    var scopeIdx = $scope.bsOptionIndex('blakestream-clock-scope');
    var scope = scopeIdx >= 0 ? $scope.options[scopeIdx].value : '';
    if (scope === 'global' || scope === 'individual') return scope;
    var modeIdx = $scope.bsOptionIndex('baikal-clock-mode');
    return $scope.bsNormalizeClockMode(modeIdx >= 0 ? $scope.options[modeIdx].value : '',
      $scope.bsOptionIndex('baikal-board-clocks') >= 0);
  };

  var bsCapturePoolSaveClockDraft = function() {
    if (!$scope.bsClockSettingsChanged()) return null;
    var saved = bsSavedClockTemps();
    return {
      recoverDirty: String($scope.bsClock.recover) !== String(saved.recover),
      cutoffDirty: String($scope.bsClock.cutoff) !== String(saved.cutoff),
      recover: $scope.bsClock.recover,
      cutoff: $scope.bsClock.cutoff,
      modeDirty: $scope.bsClockMode !== bsSavedClockScope(),
      mode: $scope.bsClockMode,
      globalIdx: $scope.bsGlobalClockIndex.index,
      boardIdx: angular.copy($scope.bsBoardClockIndex),
      edited: angular.copy($scope.bsClockEditedBoards),
      manualBase: angular.copy($scope.bsClockBoardManualBase),
      reset: $scope.bsClockExplicitReset
    };
  };

  var bsRestorePoolSaveClockDraft = function(draft) {
    if (draft.recoverDirty) $scope.bsClock.recover = draft.recover;
    if (draft.cutoffDirty) $scope.bsClock.cutoff = draft.cutoff;
    var anyBoardEdited = [0, 1, 2].some(function(b) { return draft.edited[b]; });
    // Removing a rule can make the saved indices equal and the server scope
    // global. Individual edits only affect the next save in individual mode.
    if (draft.modeDirty || (anyBoardEdited && draft.mode === 'individual')) {
      $scope.bsClockMode = draft.mode;
    }
    if (draft.reset) {
      $scope.bsClockExplicitReset = true;
      $scope.bsExperimentalClockIndex.enabled = false;
      $scope.bsGlobalClockIndex.index = 30;
      $scope.bsBoardClockIndex = {board0: 30, board1: 30, board2: 30};
    } else if (anyBoardEdited) {
      if ($scope.bsClockMode === 'global') $scope.bsGlobalClockIndex.index = draft.globalIdx;
      [0, 1, 2].forEach(function(b) {
        if (!draft.edited[b]) return;
        $scope.bsBoardClockIndex['board' + b] = draft.boardIdx['board' + b];
        $scope.bsClockEditedBoards[b] = true;
        $scope.bsClockBoardManualBase[b] = draft.manualBase[b];
        if (draft.manualBase[b] !== null) $scope.bsClockBoardBaseDraft[b] = draft.manualBase[b];
        $scope.bsClockBoardRuleApplied[b] = false;
      });
      $scope.bsUpdateClockOverride();
    }
    $scope.bsRefreshNominalClocks();
  };

  $scope.bsRefreshClockFromOptions = function(preserveManualFan) {
    var parsed = bsSavedClockTemps();
    var bidx = $scope.bsOptionIndex('baikal-board-clocks');
    $scope.bsClockMode = bsSavedClockScope();
    $scope.bsClock = {
      mhz: parsed.clock,
      recover: parsed.recover,
      cutoff: parsed.cutoff
    };
    $scope.bsBoardClocks = $scope.bsParseBaikalBoardClocks(
      bidx >= 0 ? $scope.options[bidx].value : '',
      400
    );
    var eidx = $scope.bsOptionIndex('baikal-experimental-clock-index');
    var pidx = $scope.bsOptionIndex('baikal-board-clock-index');
    $scope.bsExperimentalClockIndex.enabled = eidx >= 0 &&
      ($scope.options[eidx].value === true || $scope.options[eidx].value === 'true');
    var clock_index = pidx >= 0 ? String($scope.options[pidx].value).split(':') : ['30', '30', '30'];
    clock_index = clock_index.map(function(value) {
      return $scope.bsValidClockIndex(value) ? Number(value) : null;
    });
    $scope.bsBoardClockIndex = {board0: clock_index[0], board1: clock_index[1], board2: clock_index[2]};
    $scope.bsClockExplicitReset = false;
    $scope.bsClockEditedBoards = {0: false, 1: false, 2: false};
    $scope.bsClockBoardManualBase = {0: null, 1: null, 2: null};
    $scope.bsClockBoardIdleRestored = {0: null, 1: null, 2: null};
    [0, 1, 2].forEach(function(b) {
      var pid = bsAssignedClockPool(String(b));
      var rule = pid ? $scope.bsClockRuleForPool(pid) : null;
      var rules = $scope.bsClockRules || {};
      var hasBase = angular.isArray(rules.base_indices) && rules.base_indices.length === 3 &&
        $scope.bsValidClockIndex(rules.base_indices[b]);
      $scope.bsClockBoardBaseDraft[b] = hasBase ? Number(rules.base_indices[b]) : clock_index[b];
      $scope.bsClockBoardRuleApplied[b] = !!(rule && $scope.bsValidClockIndex(clock_index[b]) && Number(clock_index[b]) === Number(rule.index));
    });
    $scope.bsGlobalClockIndex.index = clock_index.length === 3 && clock_index.every(function(value) { return value === clock_index[0]; }) ? clock_index[0] : 30;
    $scope.bsRefreshNominalClocks();
    var fidx = $scope.bsOptionIndex('baikal-fan');
    if (!preserveManualFan && fidx >= 0) $scope.bsManualFan = $scope.bsClampManualFan($scope.options[fidx].value);
    $scope.bsCaptureClockSettingsBaseline();
    $scope.bsDefaultPartialClockMode();
  };

  $scope.bsClampManualFan = function(value) {
    var n = parseInt(value, 10);
    if (isNaN(n)) n = 70;
    if (n < $scope.bsManualFanLimits.min) n = $scope.bsManualFanLimits.min;
    if (n > $scope.bsManualFanLimits.max) n = $scope.bsManualFanLimits.max;
    return n;
  };

  // Manual fan: persist baikal-fan. Live manual fan control is disabled until
  // the sgminer driver path is proven safe.
  $scope.bsApplyManualFan = function() {
    var fan = $scope.bsClampManualFan($scope.bsManualFan);
    $scope.bsManualFan = fan;
    $http.post('f_blakestream.php?action=set_manual_fan', {fan: fan}).success(function(d) {
      if (d && d.info) {
        angular.forEach(d.info, function(i) {
          var level = (i.type === 'success') ? 'success' : 'error';
          if (Alertify && Alertify.log && Alertify.log[level]) Alertify.log[level](i.text);
        });
      }
      var fidx = $scope.bsOptionIndex('baikal-fan');
      if (fidx >= 0) { $scope.options[fidx].value = String(fan); }
      else if (angular.isArray($scope.options)) {
        $scope.options.push({key: 'baikal-fan', value: String(fan), description: 'BK-B manual fan percent'});
      }
      if ($scope.manualFanForm) $scope.manualFanForm.$setPristine();
    }).error(function() {
      if (Alertify && Alertify.log) Alertify.log.error('Fan apply request failed');
    });
  };

  // ---- Option C: visual fan-curve graph (temp X, fan% Y, draggable points) ----
  $scope.bsFanGraph = {w: 360, h: 126, padL: 38, padR: 14, padT: 10, padB: 22, tMin: 20, tMax: 80};
  $scope.bsFanGraphYTicks = [0, 25, 50, 75, 100];
  $scope.bsFanGraphXTicks = [20, 35, 50, 65, 80];

  $scope.bsFanGraphPlot = function() {
    var g = $scope.bsFanGraph;
    return {x: g.padL, y: g.padT, w: g.w - g.padL - g.padR, h: g.h - g.padT - g.padB};
  };
  $scope.bsFanTempToX = function(t) {
    var g = $scope.bsFanGraph, p = $scope.bsFanGraphPlot();
    t = Math.max(g.tMin, Math.min(g.tMax, t));
    return p.x + (t - g.tMin) / (g.tMax - g.tMin) * p.w;
  };
  $scope.bsFanPctToY = function(f) {
    var p = $scope.bsFanGraphPlot();
    f = Math.max(0, Math.min(100, f));
    return p.y + (100 - f) / 100 * p.h;
  };
  $scope.bsFanXToTemp = function(x) {
    var g = $scope.bsFanGraph, p = $scope.bsFanGraphPlot();
    return Math.round(Math.max(g.tMin, Math.min(g.tMax, g.tMin + (x - p.x) / p.w * (g.tMax - g.tMin))));
  };
  $scope.bsFanYToPct = function(y) {
    var p = $scope.bsFanGraphPlot();
    return Math.round(Math.max(0, Math.min(100, 100 - (y - p.y) / p.h * 100)));
  };
  $scope.bsFanCurveModel = function() {
    return $scope.bsNormalizeFanCurveValues({
      min: $scope.settings.userAutoFanMin,
      target: $scope.settings.userAutoFanTarget,
      midTemp: $scope.settings.userAutoFanMidTemp,
      midFan: $scope.settings.userAutoFanMidFan,
      full: $scope.settings.userAutoFanFull
    });
  };
  $scope.bsFanCurvePoints = function() {
    var p = $scope.bsFanGraphPlot(), m = $scope.bsFanCurveModel();
    var yMin = $scope.bsFanPctToY(m.min), yMid = $scope.bsFanPctToY(m.midFan), yTop = $scope.bsFanPctToY(100);
    return p.x + ',' + yMin + ' ' +
           $scope.bsFanTempToX(m.target) + ',' + yMin + ' ' +
           $scope.bsFanTempToX(m.midTemp) + ',' + yMid + ' ' +
           $scope.bsFanTempToX(m.full) + ',' + yTop + ' ' +
           (p.x + p.w) + ',' + yTop;
  };
  $scope.bsFanHandleTarget = function() {
    var m = $scope.bsFanCurveModel();
    return {x: $scope.bsFanTempToX(m.target), y: $scope.bsFanPctToY(m.min)};
  };
  $scope.bsFanHandleFull = function() {
    var m = $scope.bsFanCurveModel();
    return {x: $scope.bsFanTempToX(m.full), y: $scope.bsFanPctToY(100)};
  };
  $scope.bsFanHandleMid = function() {
    var m = $scope.bsFanCurveModel();
    return {x: $scope.bsFanTempToX(m.midTemp), y: $scope.bsFanPctToY(m.midFan)};
  };
  $scope.bsFanGraphYLabelY = function(pct) { return $scope.bsFanPctToY(pct) + 3; };
  $scope.bsFanGraphXLabelX = function(t) { return $scope.bsFanTempToX(t); };

  $scope.bsFanCurveDragStart = function(which, ev) {
    if (ev && ev.preventDefault) ev.preventDefault();
    var svg = ev.target.ownerSVGElement || ev.target;
    var toSvg = function(e) {
      var rect = svg.getBoundingClientRect();
      var vw = (svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.width) || rect.width;
      var vh = (svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.height) || rect.height;
      var cx = (e.touches ? e.touches[0].clientX : e.clientX);
      var cy = (e.touches ? e.touches[0].clientY : e.clientY);
      return {x: (cx - rect.left) * vw / rect.width, y: (cy - rect.top) * vh / rect.height};
    };
    var move = function(e) {
      var pt = toSvg(e);
      $scope.$apply(function() {
        if (which === 'target') {
          $scope.settings.userAutoFanTarget = $scope.bsFanXToTemp(pt.x);
          $scope.settings.userAutoFanMin = Math.max(20, $scope.bsFanYToPct(pt.y));
          if ((parseInt($scope.settings.userAutoFanMidTemp, 10) || 0) <= $scope.settings.userAutoFanTarget) {
            $scope.settings.userAutoFanMidTemp = $scope.settings.userAutoFanTarget + 1;
          }
          if ((parseInt($scope.settings.userAutoFanFull, 10) || 0) <= $scope.settings.userAutoFanMidTemp) {
            $scope.settings.userAutoFanFull = $scope.settings.userAutoFanMidTemp + 1;
          }
        } else if (which === 'mid') {
          var midTemp = $scope.bsFanXToTemp(pt.x);
          var target = parseInt($scope.settings.userAutoFanTarget, 10) || 36;
          var full = parseInt($scope.settings.userAutoFanFull, 10) || 50;
          if (midTemp <= target) midTemp = target + 1;
          if (midTemp >= full) midTemp = full - 1;
          $scope.settings.userAutoFanMidTemp = midTemp;
          $scope.settings.userAutoFanMidFan = Math.max($scope.settings.userAutoFanMin || 40,
                                                       Math.min(100, $scope.bsFanYToPct(pt.y)));
          if ((parseInt($scope.settings.userAutoFanMidFan, 10) || 0) < (parseInt($scope.settings.userAutoFanMin, 10) || 40)) {
            $scope.settings.userAutoFanMidFan = $scope.settings.userAutoFanMin;
          }
        } else {
          var f = $scope.bsFanXToTemp(pt.x);
          var mid = parseInt($scope.settings.userAutoFanMidTemp, 10) || bsDefaultAutoFanMidTemp($scope.settings);
          if (f <= mid) f = mid + 1;
          $scope.settings.userAutoFanFull = f;
        }
        if ($scope.bsStageFanCurve) $scope.bsStageFanCurve();
        if ($scope.fanCurveForm) $scope.fanCurveForm.$setDirty();
      });
    };
    var up = function() {
      document.removeEventListener('mousemove', move);
      document.removeEventListener('mouseup', up);
      document.removeEventListener('touchmove', move);
      document.removeEventListener('touchend', up);
    };
    document.addEventListener('mousemove', move);
    document.addEventListener('mouseup', up);
    document.addEventListener('touchmove', move, {passive: false});
    document.addEventListener('touchend', up);
  };

  $scope.bsBaikalOptionsValue = function() {
    $scope.bsClock = $scope.bsNormalizeClockTemps({
      mhz: $scope.bsClampClock($scope.bsClock.mhz),
      recover: $scope.bsClock.recover,
      cutoff: $scope.bsClock.cutoff
    });
    return $scope.bsClampClock($scope.bsClock.mhz) + ':' +
           $scope.bsParseInt($scope.bsClock.recover, 40) + ':' +
           $scope.bsParseInt($scope.bsClock.cutoff, 55);
  };

  $scope.bsPrepareClockValues = function(mhz, recover, cutoff) {
    var rawClock = $scope.bsParseInt(mhz, 400);
    var clock = $scope.bsClampClock(rawClock);
    var normalized = $scope.bsNormalizeClockTemps({
      mhz: clock,
      recover: recover,
      cutoff: cutoff
    });
    normalized.mhz = clock;
    return {
      rawClock: rawClock,
      clock: clock,
      recover: normalized.recover,
      cutoff: normalized.cutoff,
      clockClamped: rawClock !== clock,
      value: clock + ':' + normalized.recover + ':' + normalized.cutoff
    };
  };

  $scope.bsPreparedClockSave = function() {
    return $scope.bsPrepareClockValues($scope.bsClock.mhz, $scope.bsClock.recover, $scope.bsClock.cutoff);
  };

  $scope.bsApplyPreparedClockSettingsSave = function(prepared, boardPrepared, mode) {
    if ($scope.bsClockSaving) return;
    if (!$scope.bsMinerOptionsReady()) {
      Alertify.log.error('Miner options are still loading');
      return;
    }
    mode = $scope.bsNormalizeClockMode(mode, false);
    var clock_index = $scope.bsClockIndexValues();
    if ($scope.bsExperimentalClockIndex.enabled && !clock_index) {
      Alertify.log.error('Only default 400 MHz is mapped. Enter Index 8-32 for other settings.');
      return;
    }
    var preSession = ($scope.status && $scope.status.minerSession) || '';
    var preMinerUp = !!($scope.status && $scope.status.minerUp === true);
    $scope.bsClock = {
      mhz: prepared.clock,
      recover: prepared.recover,
      cutoff: prepared.cutoff
    };
    $scope.bsClockMode = mode;
    $scope.bsBoardClocks = $scope.bsBoardClockObject(boardPrepared.values, 400);
    var poolsDirty = $scope.bsClockBoardPoolsDirty();
    var hasClockIntent = !!$scope.bsClockExplicitReset ||
      [0, 1, 2].some(function(b) {
        return !!($scope.bsClockEditedBoards && $scope.bsClockEditedBoards[b]) ||
          ($scope.bsClockBoardManualBase && $scope.bsValidClockIndex($scope.bsClockBoardManualBase[b]));
      });
    if ($scope.bsClockMultiAlgoEnabled() && (poolsDirty || hasClockIntent) && typeof $http !== 'undefined' && $http && $http.post) {
      var saveBody = {
        experimental: !!$scope.bsExperimentalClockIndex.enabled,
        explicit_reset: !!$scope.bsClockExplicitReset,
        edited_boards: [0, 1, 2].map(function(b) {
          if ($scope.bsClockMode !== 'global' && $scope.bsClockBoardIdle(b)) return false;
          return !!($scope.bsClockEditedBoards && $scope.bsClockEditedBoards[b]);
        }),
        manual_base_indices: [0, 1, 2].map(function(b) {
          if ($scope.bsClockMode !== 'global' && $scope.bsClockBoardIdle(b)) return null;
          var v = $scope.bsClockBoardManualBase && $scope.bsClockBoardManualBase[b];
          return $scope.bsValidClockIndex(v) ? Number(v) : null;
        }),
        mode: $scope.bsClockRuntimeMode(),
        scope: mode,
        clock_indices: $scope.bsExperimentalClockIndex.enabled ? clock_index : [30, 30, 30],
        recover: prepared.recover,
        cutoff: prepared.cutoff
      };
      if (poolsDirty) {
        saveBody.assignments = $scope.bsBuildNextBoardAssignments();
      }
      $scope.bsClearClockRestarting();
      $scope.bsClockSaving = true;
      $scope.bsSyncClockRestartUi();
      $http.post('f_blakestream.php?action=save_clock_and_assignments', saveBody).success(function(d) {
        $scope.bsClockSaving = false;
        $scope.bsSyncClockRestartUi();
        if (!d || !d.ok) {
          if (!bsMinerClockDestroyed) {
            Alertify.log.error((d && d.error) || 'Failed to save clock and board settings');
          }
          return;
        }
        if (angular.isArray(d.options)) $scope.bsMergeClockOptions(d.options);
        if (d.assignments) $scope.assignments = d.assignments;
        if (d.rules && typeof d.rules === 'object') {
          $scope.bsClockRules = $scope.bsNormalizeClientClockRules(d.rules);
          $scope.bsRebuildClockRuleChoices();
        }
        $scope.bsSyncClockBoardPoolsFromAssignments();
        $scope.bsRefreshClockFromOptions(true);
        if ($scope.clockForm) $scope.clockForm.$setPristine();
        if (bsMinerClockDestroyed) return;
        var serverIdleKnown = (typeof d.all_boards_idle === 'boolean');
        var appliedAllIdle = serverIdleKnown ? d.all_boards_idle : false;
        if (!serverIdleKnown && $scope.assignments &&
            (Object.prototype.hasOwnProperty.call($scope.assignments, '0') ||
             Object.prototype.hasOwnProperty.call($scope.assignments, '1') ||
             Object.prototype.hasOwnProperty.call($scope.assignments, '2'))) {
          appliedAllIdle = ['0', '1', '2'].every(function(bid) {
            var slot = $scope.assignments[bid];
            return !(slot && slot.primary);
          });
        }
        if (d.restarted === false) {
          $scope.bsClearClockRestarting();
          var pendingMsg = d.message || ((poolsDirty ? 'Clock & board settings saved' : 'Clock settings saved') +
            (d.restart_pending ? ' (miner restart pending)' : ' (miner not restarted)'));
          if (Alertify.log && typeof Alertify.log.create === 'function') Alertify.log.create('warning', pendingMsg);
          else if (Alertify.log && typeof Alertify.log.log === 'function') Alertify.log.log(pendingMsg);
          else if (Alertify.log && typeof Alertify.log.error === 'function') Alertify.log.error(pendingMsg);
        } else if (appliedAllIdle) {
          $scope.bsClearClockRestarting();
          Alertify.log.success(poolsDirty ? 'Clock & board settings saved (all boards idle)' : 'Clock settings saved (all boards idle)');
        } else {
          bsStartClockRestarting(preSession, preMinerUp);
          Alertify.log.success(poolsDirty ? 'Clock & board settings saved (miner restarting)' : 'Clock settings saved (miner restarting)');
        }
      }).error(function(d) {
        $scope.bsClockSaving = false;
        $scope.bsSyncClockRestartUi();
        if (bsMinerClockDestroyed) return;
        Alertify.log.error((d && d.error) || 'Failed to save clock and board settings');
      });
      return;
    }
    $scope.bsEnsureClockModeOption($scope.bsClockRuntimeMode());
    $scope.bsEnsureClockScopeOption(mode);
    $scope.bsEnsureBaikalOption(prepared.value);
    $scope.bsEnsureBoardClockOption(boardPrepared.value);
    $scope.bsEnsureExperimentalOptions($scope.bsExperimentalClockIndex.enabled, clock_index);
    $scope.bsClearClockRestarting();
    $scope.bsClockSaving = true;
    $scope.bsSyncClockRestartUi();
    var syncReq = $scope.sync('options',$scope.options,1);
    if (syncReq && typeof syncReq.success === 'function') {
      syncReq.success(function(d) {
        $scope.bsClockSaving = false;
        $scope.bsSyncClockRestartUi();
        if (d && angular.isArray(d.info) && d.info.some(function(v) { return v && v.type === 'error'; })) return;
        if (bsMinerClockDestroyed) return;
        if ($scope.optionForm) $scope.optionForm.$setPristine();
        if ($scope.clockForm) $scope.clockForm.$setPristine();
        var optAllIdle = (d && typeof d.all_boards_idle === 'boolean') ? d.all_boards_idle : false;
        if (!(d && d.restarted === false) && !optAllIdle) {
          bsStartClockRestarting(preSession, preMinerUp);
        }
      });
      if (typeof syncReq.error === 'function') {
        syncReq.error(function() {
          $scope.bsClockSaving = false;
          $scope.bsSyncClockRestartUi();
        });
      }
    } else {
      $scope.bsClockSaving = false;
      $scope.bsSyncClockRestartUi();
      if ($scope.optionForm) $scope.optionForm.$setPristine();
      if ($scope.clockForm) $scope.clockForm.$setPristine();
    }
  };

  $scope.bsEnsureClockModeOption = function(value) {
    if (!angular.isArray($scope.options)) return;
    var idx = $scope.bsOptionIndex('baikal-clock-mode');
    if (idx >= 0) {
      $scope.options[idx].value = value;
      if (!$scope.options[idx].description) {
        $scope.options[idx].description = 'BK-B clock application mode (global or individual)';
      }
    } else {
      $scope.options.push({
        key: 'baikal-clock-mode',
        value: value,
        description: 'BK-B clock application mode (global or individual)'
      });
    }
  };

  $scope.bsEnsureBaikalOption = function(value) {
    if (!angular.isArray($scope.options)) return;
    var idx = $scope.bsOptionIndex('baikal-options');
    if (idx >= 0) {
      $scope.options[idx].value = value;
      if (!$scope.options[idx].description) {
        $scope.options[idx].description = 'BK-B ASIC clock MHz:recover temp:cutoff temp';
      }
    } else {
      $scope.options.push({
        key: 'baikal-options',
        value: value,
        description: 'BK-B ASIC clock MHz:recover temp:cutoff temp'
      });
    }
  };

  $scope.bsEnsureBoardClockOption = function(value) {
    if (!angular.isArray($scope.options)) return;
    var idx = $scope.bsOptionIndex('baikal-board-clocks');
    if (idx >= 0) {
      $scope.options[idx].value = value;
      if (!$scope.options[idx].description) {
        $scope.options[idx].description = 'Advanced per-board applied clocks MHz (board0:board1:board2)';
      }
    } else {
      $scope.options.push({
        key: 'baikal-board-clocks',
        value: value,
        description: 'Advanced per-board applied clocks MHz (board0:board1:board2)'
      });
    }
  };

  $scope.bsPrepareBoardClockValues = function() {
    var fallback = $scope.bsClampClock($scope.bsClock.mhz);
    var raw = [
      $scope.bsParseInt($scope.bsBoardClocks.board0, fallback),
      $scope.bsParseInt($scope.bsBoardClocks.board1, fallback),
      $scope.bsParseInt($scope.bsBoardClocks.board2, fallback)
    ];
    var values = [
      $scope.bsNormalizeBoardClock(raw[0], fallback),
      $scope.bsNormalizeBoardClock(raw[1], fallback),
      $scope.bsNormalizeBoardClock(raw[2], fallback)
    ];
    var adjusted = [];
    for (var i = 0; i < values.length; i++) {
      if (raw[i] !== values[i]) adjusted.push('Board ' + i + ': ' + raw[i] + ' to ' + values[i] + ' MHz');
    }
    return {
      raw: raw,
      values: values,
      adjusted: adjusted,
      value: values.join(':')
    };
  };

  $scope.bsSaveClockSettings = function() {
    if ($scope.bsClockSaving || !$scope.bsClockSettingsChanged()) return;
    var prepared = $scope.bsPreparedClockSave();
    var boardPrepared = $scope.bsPrepareBoardClockValues();
    var mode = $scope.bsNormalizeClockMode($scope.bsClockMode, false);
    var experimental = !!$scope.bsExperimentalClockIndex.enabled;
    var clock_index = experimental ? $scope.bsClockIndexValues() : [30, 30, 30];
    var requestedState = $scope.bsClockSettingsState();
    var saveClockSettings = function() {
      if (requestedState !== $scope.bsClockSettingsState()) {
        Alertify.log.error('Clock settings changed. Review and confirm again.');
        return;
      }
      $scope.bsApplyPreparedClockSettingsSave(prepared, boardPrepared, mode);
    };
    if (experimental && !clock_index) {
      Alertify.log.error('Only default 400 MHz is mapped. Enter Index 8-32 for other settings.');
      return;
    }
    if (prepared.clockClamped || boardPrepared.adjusted.length) {
      Alertify.log.error('Use the Index fields to adjust clocks. Default uses Index 30.');
      return;
    }
    var messageHtml = $scope.bsClockPreview(clock_index, experimental) +
      (experimental ? '<p>MHz estimates are performance-equivalent, not measured frequency.<br>Instability or hardware damage is possible.</p>' +
        (mode === 'global' ? '<p>All boards receive the same setting through individual commands.</p>' : '') :
        '<p>Default Index 30 is unchanged; the old 400 preset label used this same setting.</p>') +
      '<p>Temperature limits: ' + prepared.recover + ' / ' + prepared.cutoff + ' C.</p>';
    $scope.bsClockSaveConfirm = {
      open: true,
      title: experimental ? 'Apply Custom Clock' : 'Apply Clock Settings',
      experimental: experimental,
      mode: mode,
      recover: prepared.recover,
      cutoff: prepared.cutoff,
      rows: $scope.bsClockPreviewRows(clock_index),
      messageHtml: messageHtml,
      apply: saveClockSettings
    };
  };

  $scope.bsStageClockOption = function() {
    // Input edits are local until explicitly confirmed.
  };

  $scope.bsOptionChanged = function(option) {
    if (option && bsClockOptionKeys.indexOf(option.key) >= 0) {
      $scope.bsRefreshClockFromOptions();
    }
  };

  $scope.bsCreateClockProfileId = function() {
    return 'cp-' + (new Date().getTime()).toString(36) + '-' + Math.floor(Math.random() * 10000).toString(36);
  };

  $scope.bsNormalizeClockProfile = function(profile) {
    profile = profile || {};
    var clock = $scope.bsClampClock(profile.clock);
    var hasBoardClocks = profile.board_clocks !== undefined && profile.board_clocks !== null;
    var mode = $scope.bsNormalizeClockMode(profile.mode, hasBoardClocks);
    var boardClockSource = angular.isArray(profile.board_clocks)
      ? $scope.bsBoardClockObject(profile.board_clocks, clock)
      : (profile.board_clocks || {});
    var boardClocks = $scope.bsBoardClockArray(boardClockSource, clock);
    var temps = $scope.bsNormalizeClockTemps({
      recover: profile.recover,
      cutoff: profile.cutoff
    });
    var fanCurve = $scope.bsNormalizeFanCurveValues({
      min: profile.fan_min,
      target: profile.fan_target,
      midTemp: profile.fan_mid_temp,
      midFan: profile.fan_mid_fan,
      full: profile.fan_full
    });
    var name = ((profile.name === undefined || profile.name === null) ? '' : String(profile.name)).replace(/\s+/g, ' ').trim();
    if (!name) name = profile.experimental === true ? 'Custom Clock' : 'Normal';
    if (name.length > 48) name = name.substr(0, 48);
    var out = {
      version: 2,
      mapping: profile.mapping || $scope.bsClockMapping,
      experimental: profile.experimental === true,
      clock_indices: profile.experimental === true ? profile.clock_indices : [30, 30, 30],
      id: profile.id || $scope.bsCreateClockProfileId(),
      name: name,
      mode: mode,
      scope: profile.scope || mode,
      clock: clock,
      board_clocks: boardClocks,
      recover: temps.recover,
      cutoff: temps.cutoff,
      fan_min: fanCurve.min,
      fan_target: fanCurve.target,
      fan_mid_temp: fanCurve.midTemp,
      fan_mid_fan: fanCurve.midFan,
      fan_full: fanCurve.full,
      updated: $scope.bsParseInt(profile.updated, Math.floor(Date.now() / 1000))
    };
    if (profile.fan_mode === 'auto' || profile.fan_mode === 'manual') {
      out.fan_mode = profile.fan_mode;
    }
    if (profile.manual_fan !== undefined && profile.manual_fan !== null) {
      out.manual_fan = $scope.bsClampManualFan(profile.manual_fan);
    }
    if (typeof profile.include_assignments === 'boolean') {
      out.include_assignments = profile.include_assignments;
    }
    if (profile.board_assignments && typeof profile.board_assignments === 'object') {
      var cleanBa = {};
      for (var b = 0; b < 3; b++) {
        var bid = String(b);
        var slot = profile.board_assignments[bid];
        if (slot && typeof slot === 'object' && slot.primary) {
          cleanBa[bid] = {
            primary: String(slot.primary),
            failover: slot.failover ? String(slot.failover) : null,
            algo: slot.algo ? String(slot.algo).trim().toLowerCase() : null,
            pool_name: slot.pool_name ? String(slot.pool_name).trim().substr(0, 64) : null
          };
        } else {
          cleanBa[bid] = {primary: null, failover: null, algo: null, pool_name: null};
        }
      }
      out.board_assignments = cleanBa;
    }
    return out;
  };

  $scope.bsFindClockProfileIndex = function(id) {
    if (!angular.isArray($scope.bsClockProfiles)) return -1;
    for (var i = 0; i < $scope.bsClockProfiles.length; i++) {
      if ($scope.bsClockProfiles[i] && $scope.bsClockProfiles[i].id === id) return i;
    }
    return -1;
  };

  $scope.bsSelectedClockProfile = function() {
    var idx = $scope.bsFindClockProfileIndex($scope.bsSelectedClockProfileId);
    return idx >= 0 ? $scope.bsClockProfiles[idx] : null;
  };

  $scope.bsClockProfileSummary = function(profile) {
    profile = $scope.bsNormalizeClockProfile(profile);
    var fanText;
    if (profile.fan_mode === 'manual' && profile.manual_fan) {
      fanText = 'manual fan ' + profile.manual_fan + '%';
    } else {
      fanText = (profile.fan_mode === 'auto' ? 'auto fan ' : 'fan ') +
        profile.fan_min + '% ' + profile.fan_target + ' C > ' +
        profile.fan_mid_fan + '% @ ' + profile.fan_mid_temp + ' C > 100% @ ' +
        profile.fan_full + ' C';
    }
    if (profile.include_assignments && profile.board_assignments) {
      var indices = profile.clock_indices || [30, 30, 30];
      var boardParts = [];
      for (var i = 0; i < 3; i++) {
        var slot = profile.board_assignments[String(i)];
        if (slot && slot.primary) {
          boardParts.push('B' + i + ' ' + $scope.bsClockAlgoShortTag(slot.algo) + ':' + indices[i]);
        } else {
          boardParts.push('B' + i + ' Idle');
        }
      }
      return profile.name + ' - ' + boardParts.join(' / ') + ', ' +
             profile.recover + '/' + profile.cutoff + ' C, ' + fanText;
    }
    return profile.name + ' - ' + (profile.scope === 'global' ? 'all boards' : 'individual') + ', ' +
           (profile.experimental ? 'Index ' + (profile.clock_indices || []).join('/') : 'Normal (Index 30)') + ', ' +
           profile.recover + '/' + profile.cutoff + ' C, ' + fanText;
  };

  $scope.bsSelectedProfileDetails = function() {
    var profile = $scope.bsSelectedClockProfile();
    if (!profile) return '';
    profile = $scope.bsNormalizeClockProfile(profile);
    var parts = [];
    if (profile.include_assignments && profile.board_assignments) {
      var indices = profile.clock_indices || [30, 30, 30];
      for (var i = 0; i < 3; i++) {
        var slot = profile.board_assignments[String(i)];
        if (slot && slot.primary) {
          var liveMeta = $scope.bsClockFindPoolMeta(slot.primary);
          var pName = (liveMeta && liveMeta.name) || slot.pool_name || slot.primary;
          parts.push('B' + i + ': ' + pName + ' (' + $scope.bsClockAlgoLabel(slot.algo) + ', Idx ' + indices[i] + ')');
        } else {
          parts.push('B' + i + ': Idle');
        }
      }
    } else {
      parts.push('Clocks: ' + (profile.experimental ? 'Index ' + (profile.clock_indices || []).join('/') : 'Normal (Index 30)'));
    }
    if (profile.fan_mode === 'manual' && profile.manual_fan) {
      parts.push('Manual Fan ' + profile.manual_fan + '%');
    } else if (profile.fan_mode === 'auto') {
      parts.push('Auto Fan ' + profile.fan_min + '%-' + '100%');
    }
    return parts.join(' \u00b7 ');
  };

  $scope.bsLoadClockProfiles = function() {
    $http.get('f_blakestream.php?action=load_clock_profiles').success(function(d) {
      if (d && d.error) Alertify.log.error('Clock profiles: ' + d.error);
      $scope.bsClockProfiles = (d && angular.isArray(d.profiles)) ? d.profiles : [];
      if ($scope.bsFindClockProfileIndex($scope.bsSelectedClockProfileId) < 0) {
        $scope.bsSelectedClockProfileId = '';
      }
    });
  };

  $scope.bsPersistClockProfiles = function(successText) {
    $http.post('f_blakestream.php?action=save_clock_profiles', {
      profiles: $scope.bsClockProfiles || []
    }).success(function(d) {
      if (!d || !d.ok) {
        Alertify.log.error('Clock profiles save failed');
        return;
      }
      if (d && angular.isArray(d.profiles)) {
        $scope.bsClockProfiles = d.profiles;
      }
      if (successText) Alertify.log.success(successText);
    }).error(function(d) {
      Alertify.log.error('Clock profiles save failed: ' + ((d && d.error) || 'request failed'));
    });
  };

  $scope.bsClockProfileDeleteConfirm = {open: false, id: '', name: ''};

  $scope.bsCancelDeleteClockProfile = function() {
    if (!$scope.bsClockProfileDeleteConfirm) return;
    $scope.bsClockProfileDeleteConfirm.open = false;
    $scope.bsClockProfileDeleteConfirm.id = '';
    $scope.bsClockProfileDeleteConfirm.name = '';
  };

  $scope.bsConfirmDeleteClockProfile = function() {
    if (!$scope.bsClockProfileDeleteConfirm || !$scope.bsClockProfileDeleteConfirm.open) return;
    var id = $scope.bsClockProfileDeleteConfirm.id;
    $scope.bsCancelDeleteClockProfile();
    var idx = $scope.bsFindClockProfileIndex(id);
    if (idx < 0) return;
    $scope.bsClockProfiles.splice(idx, 1);
    $scope.bsSelectedClockProfileId = '';
    $scope.bsClockProfileName = '';
    $scope.bsPersistClockProfiles('Clock profile deleted');
  };

  $scope.bsClockProfileApplyConfirm = {
    open: false,
    name: '',
    experimental: false,
    meta: '',
    rows: [],
    messageHtml: '',
    apply: null
  };

  $scope.bsCancelClockProfileApply = function() {
    if (!$scope.bsClockProfileApplyConfirm) return;
    $scope.bsClockProfileApplyConfirm.open = false;
    $scope.bsClockProfileApplyConfirm.apply = null;
  };

  $scope.bsConfirmClockProfileApply = function() {
    var fn = $scope.bsClockProfileApplyConfirm && $scope.bsClockProfileApplyConfirm.apply;
    if (!$scope.bsClockProfileApplyConfirm || !$scope.bsClockProfileApplyConfirm.open || typeof fn !== 'function') return;
    $scope.bsCancelClockProfileApply();
    fn();
  };

  $scope.bsClockRulesApplyConfirm = {
    open: false,
    title: '',
    yesLabel: '',
    isRestoreOnly: false,
    rows: [],
    messageHtml: '',
    apply: null
  };

  $scope.bsCancelClockRulesApply = function() {
    if (!$scope.bsClockRulesApplyConfirm) return;
    $scope.bsClockRulesApplyConfirm.open = false;
    $scope.bsClockRulesApplyConfirm.apply = null;
  };

  $scope.bsConfirmClockRulesApply = function() {
    var fn = $scope.bsClockRulesApplyConfirm && $scope.bsClockRulesApplyConfirm.apply;
    if (!$scope.bsClockRulesApplyConfirm || !$scope.bsClockRulesApplyConfirm.open || typeof fn !== 'function') return;
    $scope.bsCancelClockRulesApply();
    fn();
  };

  $scope.bsClockProfileSelectedChanged = function() {
    $scope.bsCancelDeleteClockProfile();
    $scope.bsCancelClockProfileApply();
    var profile = $scope.bsSelectedClockProfile();
    $scope.bsClockProfileName = profile ? profile.name : '';
    if ($scope.bsClockMultiAlgoEnabled() && $scope.bsClockProfileDraft) {
      $scope.bsClockProfileDraft.includeAssignments = profile ? !!profile.include_assignments : true;
    }
  };

  $scope.bsNewClockProfile = function() {
    $scope.bsCancelDeleteClockProfile();
    $scope.bsCancelClockProfileApply();
    $scope.bsSelectedClockProfileId = '';
    $scope.bsClockProfileName = '';
    if ($scope.bsClockMultiAlgoEnabled() && $scope.bsClockProfileDraft) {
      $scope.bsClockProfileDraft.includeAssignments = true;
    }
  };

  $scope.bsBuildProfileBoardAssignments = function() {
    var next = $scope.bsBuildNextBoardAssignments();
    var out = {};
    for (var i = 0; i < 3; i++) {
      var bid = String(i);
      var slot = next[bid];
      if (slot && slot.primary) {
        var meta = $scope.bsClockFindPoolMeta(slot.primary);
        out[bid] = {
          primary: slot.primary,
          failover: slot.failover || null,
          algo: (meta && meta.algo) || null,
          pool_name: (meta && meta.name) || slot.primary
        };
      } else {
        out[bid] = {primary: null, failover: null, algo: null, pool_name: null};
      }
    }
    return out;
  };

  $scope.bsCurrentClockProfile = function() {
    var prepared = $scope.bsPreparedClockSave();
    var fanCurve = $scope.bsNormalizeFanCurveValues({
      min: $scope.settings.userAutoFanMin,
      target: $scope.settings.userAutoFanTarget,
      midTemp: $scope.settings.userAutoFanMidTemp,
      midFan: $scope.settings.userAutoFanMidFan,
      full: $scope.settings.userAutoFanFull
    });
    var raw = {
      mapping: $scope.bsClockMapping,
      experimental: !!$scope.bsExperimentalClockIndex.enabled,
      clock_indices: $scope.bsClockIndexValues(),
      name: $scope.bsClockProfileName,
      mode: $scope.bsClockRuntimeMode(),
      scope: $scope.bsClockMode,
      clock: prepared.clock,
      board_clocks: $scope.bsBoardClockArray($scope.bsBoardClocks, prepared.clock),
      recover: prepared.recover,
      cutoff: prepared.cutoff,
      fan_min: fanCurve.min,
      fan_target: fanCurve.target,
      fan_mid_temp: fanCurve.midTemp,
      fan_mid_fan: fanCurve.midFan,
      fan_full: fanCurve.full,
      updated: Math.floor(Date.now() / 1000)
    };
    if ($scope.bsClockMultiAlgoEnabled()) {
      raw.fan_mode = $scope.settings && $scope.settings.userAutoFan ? 'auto' : 'manual';
      raw.manual_fan = $scope.bsClampManualFan($scope.bsManualFan);
      raw.include_assignments = !!($scope.bsClockProfileDraft && $scope.bsClockProfileDraft.includeAssignments);
      if (raw.include_assignments) {
        raw.board_assignments = $scope.bsBuildProfileBoardAssignments();
      }
    }
    return $scope.bsNormalizeClockProfile(raw);
  };

  $scope.bsSaveClockProfile = function() {
    $scope.bsCancelDeleteClockProfile();
    $scope.bsCancelClockProfileApply();
    if ($scope.bsExperimentalClockIndex.enabled && !$scope.bsClockIndexValues()) {
      Alertify.log.error('Enter a clock index from 8 to 32 for each board');
      return;
    }
    var profile = $scope.bsCurrentClockProfile();
    var selectedIdx = $scope.bsFindClockProfileIndex($scope.bsSelectedClockProfileId);
    if (selectedIdx >= 0) {
      profile.id = $scope.bsClockProfiles[selectedIdx].id;
      $scope.bsClockProfiles[selectedIdx] = profile;
    } else {
      profile.id = $scope.bsCreateClockProfileId();
      $scope.bsClockProfiles.push(profile);
      if ($scope.bsClockProfiles.length > $scope.bsClockProfileLimit) {
        $scope.bsClockProfiles.shift();
      }
    }
    $scope.bsSelectedClockProfileId = profile.id;
    $scope.bsClockProfileName = profile.name;
    $scope.bsPersistClockProfiles('Clock profile saved: ' + profile.name);
  };

  $scope.bsDeleteClockProfile = function() {
    var profile = $scope.bsSelectedClockProfile();
    if (!profile) return;
    $scope.bsCancelClockProfileApply();
    $scope.bsClockProfileDeleteConfirm = {
      open: true,
      id: profile.id,
      name: profile.name
    };
  };

  $scope.bsApplyClockProfile = function() {
    var profile = $scope.bsSelectedClockProfile();
    if (!profile) return;
    if ((profile.version !== undefined && profile.version !== 2) ||
        (profile.mapping !== undefined && profile.mapping !== $scope.bsClockMapping) ||
        (profile.scope !== undefined && profile.scope !== 'global' && profile.scope !== 'individual') ||
        (profile.experimental !== undefined && typeof profile.experimental !== 'boolean') ||
        (profile.experimental && (profile.version !== 2 || profile.mapping !== $scope.bsClockMapping ||
          profile.mode !== 'individual' || !angular.isArray(profile.clock_indices) ||
          profile.clock_indices.length !== 3 || !profile.clock_indices.every($scope.bsValidClockIndex) ||
          (profile.scope === 'global' && !profile.clock_indices.every(function(value) {
            return Number(value) === Number(profile.clock_indices[0]);
          }))))) {
      Alertify.log.error('This profile has an unsupported mapping or invalid clock indices');
      return;
    }
    if (profile.include_assignments && !$scope.bsClockMultiAlgoEnabled()) {
      Alertify.log.error('Board pool/algorithm profiles require Custom V2 firmware.');
      return;
    }
    profile = $scope.bsNormalizeClockProfile(profile);
    profile.clock_indices = profile.clock_indices.map(Number);
    var useAtomicV2 = $scope.bsClockMultiAlgoEnabled() &&
      (profile.include_assignments || profile.fan_mode !== undefined || profile.manual_fan !== undefined);
    if (useAtomicV2 && profile.include_assignments && profile.board_assignments &&
        $scope.savedPools && angular.isArray($scope.savedPools.categories)) {
      var missing = [];
      for (var m = 0; m < 3; m++) {
        var slot = profile.board_assignments[String(m)];
        if (slot && slot.primary && !$scope.bsClockFindPoolMeta(slot.primary)) {
          missing.push('Board ' + m + ' (' + (slot.pool_name || slot.primary) + ')');
        }
      }
      if (missing.length) {
        Alertify.log.error('Saved pool missing for ' + missing.join(', ') + '. Update or re-save this profile.');
        return;
      }
    }
    var prepared = $scope.bsPrepareClockValues(profile.clock, profile.recover, profile.cutoff);
    var profileBoardClocks = $scope.bsBoardClockObject(profile.board_clocks, prepared.clock);
    var profileBoardValues = $scope.bsBoardClockArray(profileBoardClocks, prepared.clock);
    var applyProfile = function() {
      if (!$scope.bsMinerOptionsReady()) {
        Alertify.log.error('Miner options are still loading');
        return;
      }
      if (useAtomicV2 && typeof $http !== 'undefined' && $http && $http.post) {
        $http.post('f_blakestream.php?action=apply_clock_profile', {
          id: profile.id,
          apply_assignments: !!profile.include_assignments
        }).success(function(d) {
          if (!d || !d.ok) {
            Alertify.log.error((d && d.error) || 'Failed to apply profile');
            return;
          }
          var appliesManualFan = profile.manual_fan !== undefined;
          if (angular.isArray(d.options)) $scope.bsMergeClockOptions(d.options, appliesManualFan);
          var minerAppliedSettings = (d.applied_settings && typeof d.applied_settings === 'object')
            ? d.applied_settings : d.settings;
          if (minerAppliedSettings && $scope.settings) {
            var minerProfileKeys = [
              'userAutoFan', 'userAutoFanMin', 'userAutoFanTarget',
              'userAutoFanMidTemp', 'userAutoFanMidFan', 'userAutoFanFull'
            ];
            for (var mk = 0; mk < minerProfileKeys.length; mk++) {
              var mKey = minerProfileKeys[mk];
              if (!Object.prototype.hasOwnProperty.call(minerAppliedSettings, mKey)) continue;
              $scope.settings[mKey] = minerAppliedSettings[mKey];
              if (typeof $scope.bsSaveUserSettingsBaselineField === 'function') {
                $scope.bsSaveUserSettingsBaselineField(mKey);
              } else if (mKey === 'userAutoFan' && $scope.settingsFeatures) {
                $scope.settingsFeatures.userAutoFan = !!minerAppliedSettings.userAutoFan;
              }
            }
          }
          if (d.assignments) {
            $scope.assignments = d.assignments;
            $scope.bsSyncClockBoardPoolsFromAssignments();
          }
          $scope.bsRefreshClockFromOptions(!appliesManualFan);
          if ($scope.clockForm) $scope.clockForm.$setPristine();
          if ($scope.fanCurveForm) $scope.fanCurveForm.$setPristine();
          if (appliesManualFan && $scope.manualFanForm) $scope.manualFanForm.$setPristine();
          Alertify.log.success('Profile applied: ' + profile.name + ' (miner restarting)');
        }).error(function(d) {
          Alertify.log.error((d && d.error) || 'Failed to apply profile');
        });
        return;
      }
      $scope.bsClock = {
        mhz: prepared.clock,
        recover: prepared.recover,
        cutoff: prepared.cutoff
      };
      $scope.bsClockMode = profile.scope;
      $scope.bsBoardClocks = profileBoardClocks;
      $scope.bsExperimentalClockIndex.enabled = profile.experimental;
      $scope.bsBoardClockIndex = {board0: profile.clock_indices[0], board1: profile.clock_indices[1], board2: profile.clock_indices[2]};
      $scope.bsGlobalClockIndex.index = profile.clock_indices.every(function(value) { return value === profile.clock_indices[0]; })
        ? profile.clock_indices[0] : 30;
      $scope.bsRefreshNominalClocks();
      $scope.settings.userAutoFanMin = profile.fan_min;
      $scope.settings.userAutoFanTarget = profile.fan_target;
      $scope.settings.userAutoFanMidTemp = profile.fan_mid_temp;
      $scope.settings.userAutoFanMidFan = profile.fan_mid_fan;
      $scope.settings.userAutoFanFull = profile.fan_full;
      $scope.bsEnsureClockModeOption(profile.mode);
      $scope.bsEnsureClockScopeOption(profile.scope);
      $scope.bsEnsureBaikalOption(prepared.value);
      $scope.bsEnsureBoardClockOption(profileBoardValues.join(':'));
      $scope.bsEnsureExperimentalOptions(profile.experimental, profile.clock_indices);
      $scope.sync('settings', $scope.settings, 1);
      $scope.sync('options',$scope.options,1);
      if ($scope.optionForm) $scope.optionForm.$setPristine();
      if ($scope.clockForm) $scope.clockForm.$setPristine();
      if ($scope.fanCurveForm) $scope.fanCurveForm.$setPristine();
    };
    var previewHtml;
    var confirmRows = [];
    var fanMeta = profile.fan_mode === 'manual'
      ? ('Manual ' + (profile.manual_fan || 70) + '%')
      : ('Auto ' + profile.fan_min + '\u2013100% (' + profile.fan_target + '/' + profile.fan_full + '\u00b0C)');
    var meta = profile.recover + '/' + profile.cutoff + ' \u00b0C \u00b7 ' + fanMeta;
    if (useAtomicV2 && profile.include_assignments && profile.board_assignments) {
      var esc = typeof $scope.bsHtmlEscape === 'function' ? $scope.bsHtmlEscape : function(s) { return String(s); };
      var pRows = [];
      for (var bi = 0; bi < 3; bi++) {
        var bSlot = profile.board_assignments[String(bi)];
        if (bSlot && bSlot.primary) {
          var bMeta = $scope.bsClockFindPoolMeta(bSlot.primary);
          var bPoolName = (bMeta && bMeta.name) || bSlot.pool_name || bSlot.primary;
          var bAlgoName = $scope.bsClockAlgoLabel(bSlot.algo || (bMeta && bMeta.algo) || '');
          pRows.push('Board ' + bi + ': <b>' + esc(bPoolName) + '</b> (' + esc(bAlgoName) +
                     ') &middot; Index <b>' + profile.clock_indices[bi] + '</b>');
          confirmRows.push({
            board: bi,
            idle: false,
            poolLabel: bPoolName + ' \u00b7 ' + bAlgoName,
            index: profile.clock_indices[bi],
            estimateText: '',
            mhzText: ''
          });
        } else {
          pRows.push('Board ' + bi + ': <b>Idle</b>');
          confirmRows.push({board: bi, idle: true});
        }
      }
      var fanLine = profile.fan_mode === 'manual'
        ? ('Manual Fan <b>' + (profile.manual_fan || 70) + '%</b>')
        : ('Auto Fan <b>' + profile.fan_min + '% @ ' + profile.fan_target + 'C &rarr; 100% @ ' + profile.fan_full + 'C</b>');
      previewHtml = '<p>' + pRows.join('<br>') + '</p>' +
        '<p>Temps: <b>' + profile.recover + ' / ' + profile.cutoff + ' C</b> &middot; ' + fanLine + '</p>' +
        '<p>Applies board pools, clocks, temperatures, and fan settings in one miner restart.</p>';
    } else {
      for (var pi = 0; pi < 3; pi++) {
        if ($scope.bsClockBoardIdle && $scope.bsClockBoardIdle(pi)) {
          confirmRows.push({board: pi, idle: true});
          continue;
        }
        var pNom = $scope.bsNominalFromClockIndex ? $scope.bsNominalFromClockIndex(profile.clock_indices[pi]) : null;
        var pPers = $scope.bsClockPersonalEstimate ? $scope.bsClockPersonalEstimate(profile.clock_indices[pi], pi) : null;
        var pBase = $scope.bsClockBaselineRow ? $scope.bsClockBaselineRow(profile.clock_indices[pi], pi) : null;
        var pEstText = pPers ? (pPers.ghs.toFixed(1) + ' GH/s') : (pBase ? (pBase.ghs.toFixed(1) + ' GH/s est.') : '');
        var pMhzText = pNom !== null ? (pNom + ' MHz') :
          (pBase && pBase.estimated_mhz !== null ? (Math.round(pBase.estimated_mhz) + ' MHz est.') : '');
        confirmRows.push({
          board: pi,
          idle: false,
          poolLabel: '',
          index: profile.clock_indices[pi],
          estimateText: pEstText,
          mhzText: pMhzText
        });
      }
      previewHtml = $scope.bsClockPreview(profile.clock_indices, profile.experimental) +
        '<p>Apply saved temperature limits' +
        (profile.fan_mode === 'manual' ? (' and Manual Fan ' + (profile.manual_fan || 70) + '%') : ' and fan curve') +
        ' with this profile?</p>';
    }
    $scope.bsCancelDeleteClockProfile();
    $scope.bsClockProfileApplyConfirm = {
      open: true,
      name: profile.name,
      experimental: !!profile.experimental,
      meta: meta,
      rows: confirmRows,
      messageHtml: previewHtml,
      apply: applyProfile
    };
  };

  $scope.bsNormalizeClientClockRules = function(raw) {
    var out = {
      version: 1,
      categories: (raw && raw.categories && typeof raw.categories === 'object' && !angular.isArray(raw.categories)) ? raw.categories : {},
      pools: (raw && raw.pools && typeof raw.pools === 'object' && !angular.isArray(raw.pools)) ? raw.pools : {}
    };
    if (raw && angular.isArray(raw.base_indices) && raw.base_indices.length === 3 &&
        raw.base_indices.every(function(v) { return $scope.bsValidClockIndex(v); })) {
      out.base_indices = raw.base_indices.map(Number);
      out.base_experimental = !!raw.base_experimental;
    }
    return out;
  };

  $scope.bsLoadClockRules = function() {
    if (typeof $http === 'undefined' || !$http || !$http.get) return;
    $http.get('f_blakestream.php?action=load_clock_rules').success(function(d) {
      if (d && typeof d === 'object') {
        $scope.bsClockRules = $scope.bsNormalizeClientClockRules(d);
        $scope.bsRebuildClockRuleChoices();
        if (typeof $scope.bsCancelClockRulesApply === 'function') $scope.bsCancelClockRulesApply();
      }
    });
  };

  $scope.bsPersistClockRules = function(nextRules, applyNow, successText, previewGuard) {
    if ($scope.bsClockRulesBusy || typeof $http === 'undefined' || !$http || !$http.post) return;
    var payloadRules = {
      version: 1,
      categories: (nextRules && nextRules.categories && typeof nextRules.categories === 'object') ? nextRules.categories : {},
      pools: (nextRules && nextRules.pools && typeof nextRules.pools === 'object') ? nextRules.pools : {}
    };
    var body = {
      rules: payloadRules,
      apply_now: !!applyNow
    };
    if (applyNow && previewGuard) {
      if (previewGuard.expected_assignments) body.expected_assignments = previewGuard.expected_assignments;
      if (previewGuard.expected_indices) body.expected_indices = previewGuard.expected_indices;
    }
    $scope.bsClockRulesBusy = true;
    $http.post('f_blakestream.php?action=save_clock_rules', body).success(function(d) {
      $scope.bsClockRulesBusy = false;
      if (!d || !d.ok) {
        Alertify.log.error((d && d.error) || 'Failed to save clock rules');
        if (d && d.conflict) {
          if (typeof $scope.bsLoadClockRules === 'function') $scope.bsLoadClockRules();
          if (typeof $scope.bsLoadAssignments === 'function') $scope.bsLoadAssignments();
        }
        return;
      }
      if (d.rules && typeof d.rules === 'object') {
        $scope.bsClockRules = $scope.bsNormalizeClientClockRules(d.rules);
      } else {
        $scope.bsClockRules = $scope.bsNormalizeClientClockRules(nextRules);
      }
      $scope.bsRebuildClockRuleChoices();
      if (typeof $scope.bsCancelClockRulesApply === 'function') $scope.bsCancelClockRulesApply();
      if (angular.isArray(d.options)) {
        $scope.bsMergeClockOptions(d.options);
        $scope.bsRefreshClockFromOptions(true);
      }
      if (successText) Alertify.log.success(successText);
    }).error(function(d) {
      $scope.bsClockRulesBusy = false;
      Alertify.log.error((d && d.error) || 'Failed to save clock rules');
      if (d && d.conflict) {
        if (typeof $scope.bsLoadClockRules === 'function') $scope.bsLoadClockRules();
        if (typeof $scope.bsLoadAssignments === 'function') $scope.bsLoadAssignments();
      }
    });
  };

  $scope.bsSaveClockRule = function() {
    $scope.bsCancelClockRulesApply();
    if (!$scope.bsClockMultiAlgoEnabled()) {
      Alertify.log.error('Category/pool clock rules require Custom V2 firmware.');
      return;
    }
    var target = $scope.bsClockRuleDraft && String($scope.bsClockRuleDraft.target || '');
    var idx = $scope.bsClockRuleDraft ? $scope.bsClockRuleDraft.index : null;
    if (!target || (target.indexOf('cat:') !== 0 && target.indexOf('pool:') !== 0)) {
      Alertify.log.error('Choose a category or specific pool first');
      return;
    }
    if (!$scope.bsValidClockIndex(idx)) {
      Alertify.log.error('Enter a clock index from 8 to 32');
      return;
    }
    var numIdx = Number(idx);
    var next = {
      version: 1,
      categories: angular.extend({}, ($scope.bsClockRules && $scope.bsClockRules.categories) || {}),
      pools: angular.extend({}, ($scope.bsClockRules && $scope.bsClockRules.pools) || {})
    };
    var colon = target.indexOf(':');
    var scope = target.slice(0, colon);
    var id = target.slice(colon + 1);
    if (scope === 'cat') next.categories[id] = numIdx;
    else next.pools[id] = numIdx;
    $scope.bsPersistClockRules(next, false, 'Clock rule saved (Index ' + numIdx + ')');
  };

  $scope.bsRemoveClockRule = function(chip) {
    $scope.bsCancelClockRulesApply();
    if (!chip || !$scope.bsClockMultiAlgoEnabled()) return;
    var next = {
      version: 1,
      categories: angular.extend({}, ($scope.bsClockRules && $scope.bsClockRules.categories) || {}),
      pools: angular.extend({}, ($scope.bsClockRules && $scope.bsClockRules.pools) || {})
    };
    if (chip.scope === 'cat') delete next.categories[chip.id];
    else delete next.pools[chip.id];
    var emptyAfter = (Object.keys(next.categories).length === 0 && Object.keys(next.pools).length === 0);
    var msg = emptyAfter
      ? ('Clock rule removed: ' + chip.label + ' (click Apply Rules to restore base clocks)')
      : ('Clock rule removed: ' + chip.label);
    $scope.bsPersistClockRules(next, false, msg);
  };

  $scope.bsApplyClockRulesNow = function() {
    if ($scope.bsClockRulesBusy || !$scope.bsClockMultiAlgoEnabled() || !$scope.bsMinerOptionsReady()) return;
    var esc = typeof $scope.bsHtmlEscape === 'function' ? $scope.bsHtmlEscape : function(s) { return String(s); };
    var preview = $scope.bsResolveClockRulesPreview();
    if (!preview.matchedCount && !preview.changed) {
      var activeCats = [];
      for (var ci = 0; ci < 3; ci++) {
        var cSlot = ($scope.assignments || {})[String(ci)];
        var cPid = (cSlot && typeof cSlot === 'object' && cSlot.primary) ? cSlot.primary : (typeof cSlot === 'string' ? cSlot : '');
        if (!cPid) continue;
        var cMeta = $scope.bsClockFindPoolMeta ? $scope.bsClockFindPoolMeta(cPid) : null;
        var cLabel = cMeta && cMeta.categoryName ? cMeta.categoryName : '';
        if (cLabel && activeCats.indexOf(cLabel) < 0) activeCats.push(cLabel);
      }
      Alertify.log.error(activeCats.length
        ? ('No active board matches a saved clock rule (running: ' + activeCats.join(', ') + ')')
        : 'No active board matches a saved clock rule');
      return;
    }
    var rows = [];
    var confirmRows = [];
    for (var i = 0; i < 3; i++) {
      var bid = String(i);
      var slot = ($scope.assignments || {})[bid];
      var pid = (slot && typeof slot === 'object' && slot.primary) ? slot.primary : (typeof slot === 'string' ? slot : '');
      var rule = preview.matched[bid];
      if (!pid && preview.nextIndices[i] === preview.curIndices[i]) {
        rows.push('Board ' + i + ': Idle');
        confirmRows.push({board: i, state: 'idle'});
        continue;
      }
      if (rule) {
        rows.push('Board ' + i + ': <b>Index ' + rule.index + '</b> (' + esc(rule.scope === 'pool' ? 'Pool: ' : 'Category: ') + esc(rule.label) + ')');
        confirmRows.push({
          board: i,
          state: 'rule',
          index: rule.index,
          badge: (rule.scope === 'pool' ? 'Pool: ' : 'Cat: ') + rule.label
        });
      } else if (preview.nextIndices[i] !== preview.curIndices[i]) {
        rows.push('Board ' + i + ': <b>Index ' + preview.nextIndices[i] + '</b> (restore base)');
        confirmRows.push({board: i, state: 'restore', index: preview.nextIndices[i]});
      } else {
        rows.push('Board ' + i + ': unchanged');
        confirmRows.push({board: i, state: 'unchanged'});
      }
    }
    var isRestoreOnly = (preview.matchedCount === 0);
    var confirmedRules = {
      version: 1,
      categories: angular.extend({}, ($scope.bsClockRules && $scope.bsClockRules.categories) || {}),
      pools: angular.extend({}, ($scope.bsClockRules && $scope.bsClockRules.pools) || {})
    };
    var expectedAssign = {};
    for (var ea = 0; ea < 3; ea++) {
      var eBid = String(ea);
      var eSlot = ($scope.assignments || {})[eBid];
      expectedAssign[eBid] = (eSlot && typeof eSlot === 'object' && eSlot.primary) ? String(eSlot.primary) : (typeof eSlot === 'string' && eSlot ? eSlot : null);
    }
    var confirmedPreview = {
      expected_assignments: expectedAssign,
      expected_indices: preview.nextIndices.map(function(v) { return Number(v); })
    };
    $scope.bsClockRulesApplyConfirm = {
      open: true,
      title: isRestoreOnly ? 'Restore Base Clocks' : 'Apply Clock Rules',
      yesLabel: isRestoreOnly ? 'Restore clocks' : 'Apply rules',
      isRestoreOnly: isRestoreOnly,
      rows: confirmRows,
      messageHtml: '<p>' + rows.join('<br>') + '</p><p>' +
        (isRestoreOnly
          ? 'Restores your saved base clock indices in one miner restart.'
          : 'Applies matching category/pool clock rules in one miner restart.') +
        '</p>',
      apply: function() {
        $scope.bsPersistClockRules(
          confirmedRules,
          true,
          isRestoreOnly ? 'Base clocks restored (miner restarting)' : 'Clock rules applied (miner restarting)',
          confirmedPreview
        );
      }
    };
  };

  $scope.bsClampFanPercent = function(value, fallback) {
    var percent = $scope.bsParseInt(value, fallback);
    if (percent < $scope.bsFanCurveLimits.minFan) percent = $scope.bsFanCurveLimits.minFan;
    if (percent > $scope.bsFanCurveLimits.maxFan) percent = $scope.bsFanCurveLimits.maxFan;
    return percent;
  };

  $scope.bsClampFanTemp = function(value, fallback) {
    var temp = $scope.bsParseInt(value, fallback);
    if (temp < $scope.bsFanCurveLimits.minTemp) temp = $scope.bsFanCurveLimits.minTemp;
    if (temp > $scope.bsFanCurveLimits.maxTemp) temp = $scope.bsFanCurveLimits.maxTemp;
    return temp;
  };

  $scope.bsNormalizeFanCurveValues = function(values) {
    values = values || {};
    var fanMin = $scope.bsClampFanPercent(values.min, 40);
    var fanTarget = $scope.bsClampFanTemp(values.target, 36);
    var fanFull = $scope.bsClampFanTemp(values.full, 50);
    if (fanFull <= fanTarget + 1) {
      fanFull = Math.min($scope.bsFanCurveLimits.maxTemp, fanTarget + 2);
      if (fanFull <= fanTarget + 1) {
        fanTarget = Math.max($scope.bsFanCurveLimits.minTemp, fanFull - 2);
      }
    }
    var defaultMidTemp = Math.round(fanTarget + ((fanFull - fanTarget) / 2));
    var defaultMidFan = Math.max(fanMin, 75);
    var fanMidTemp = $scope.bsClampFanTemp(values.midTemp, defaultMidTemp);
    var fanMidFan = $scope.bsClampFanPercent(values.midFan, defaultMidFan);
    if (fanMidTemp <= fanTarget) fanMidTemp = fanTarget + 1;
    if (fanMidTemp >= fanFull) fanMidTemp = fanFull - 1;
    if (fanMidFan < fanMin) fanMidFan = fanMin;
    return {
      min: fanMin,
      target: fanTarget,
      midTemp: fanMidTemp,
      midFan: fanMidFan,
      full: fanFull
    };
  };

  $scope.bsNormalizeFanCurve = function() {
    if (!$scope.settings) return;
    var curve = $scope.bsNormalizeFanCurveValues({
      min: $scope.settings.userAutoFanMin,
      target: $scope.settings.userAutoFanTarget,
      midTemp: $scope.settings.userAutoFanMidTemp,
      midFan: $scope.settings.userAutoFanMidFan,
      full: $scope.settings.userAutoFanFull
    });
    $scope.settings.userAutoFanMin = curve.min;
    $scope.settings.userAutoFanTarget = curve.target;
    $scope.settings.userAutoFanMidTemp = curve.midTemp;
    $scope.settings.userAutoFanMidFan = curve.midFan;
    $scope.settings.userAutoFanFull = curve.full;
  };

  $scope.bsStageFanCurve = function() {
    if (!$scope.settings) return;
    if ($scope.settings.userAutoFanMin === undefined ||
        $scope.settings.userAutoFanTarget === undefined ||
        $scope.settings.userAutoFanMidTemp === undefined ||
        $scope.settings.userAutoFanMidFan === undefined ||
        $scope.settings.userAutoFanFull === undefined) return;
    $scope.bsNormalizeFanCurve();
  };

  $scope.bsSaveFanCurve = function() {
    if ($scope.fanCurveForm && $scope.fanCurveForm.$invalid) return;
    $scope.bsNormalizeFanCurve();
    $scope.sync('settings', $scope.settings, 1);
    if ($scope.fanCurveForm) $scope.fanCurveForm.$setPristine();
  };

  $scope.$on('bsOptionsLoaded', function() {
    $scope.bsRefreshClockFromOptions();
  });
  $scope.$watch(function() {
    return $scope.bsMinerTab === 'clocks' ? $scope.bsClockActiveBoards().join(',') : null;
  }, $scope.bsDefaultPartialClockMode);

  // Auto-load on controller init
  $scope.sync('options');
  $scope.bsLoadPools();
  $scope.bsLoadAssignments();
  $scope.bsLoadClockProfiles();
  if ($scope.bsLoadClockRules) $scope.bsLoadClockRules();

  $scope.optionAdd = function(a) {
    a = a || {};
    if (!angular.isArray($scope.options)) return;
    $scope.options.push(a);
    $scope.optionForm.$setDirty()
  };
  $scope.bsSgminerRemoveConfirm = {option: null, index: -1};
  $scope.bsCancelOptionRemove = function() {
    if (!$scope.bsSgminerRemoveConfirm) return;
    $scope.bsSgminerRemoveConfirm.option = null;
    $scope.bsSgminerRemoveConfirm.index = -1;
  };
  $scope.optionRemove = function(index) {
    if (!angular.isArray($scope.options) || index < 0 || index >= $scope.options.length) return;
    $scope.bsSgminerRemoveConfirm = {option: $scope.options[index], index: index};
  };
  $scope.bsConfirmOptionRemove = function() {
    var pending = $scope.bsSgminerRemoveConfirm;
    if (!pending || !pending.option || !angular.isArray($scope.options)) return;
    var idx = $scope.options.indexOf(pending.option);
    $scope.bsCancelOptionRemove();
    if (idx < 0) return;
    $scope.options.splice(idx, 1);
    if ($scope.optionForm) $scope.optionForm.$setDirty();
  };
  $scope.optionSave = function() {
    $scope.bsCancelOptionRemove();
    $scope.sync('options',$scope.options,1);
    $scope.optionForm.$setPristine();
  };
  $scope.optionBack = function() {
    $scope.bsCancelOptionRemove();
    $scope.sync('options',0,1);
    $scope.optionForm.$setPristine();
  };

  $scope.filterOption = function(){
      return function(option) {
          return option.key.indexOf("api") == -1;
      }
  }
})


.controller('CtrlSettings', function($scope,$window,$location) {
  $scope.status.extra=true;
  $scope.bsSettingsTab = $scope.bsViewTab('settings');
  function cancelPendingSettingsFlips() {
    if ($scope.bsFeatureConfirm && $scope.bsFeatureConfirm.clocksOpen && typeof $scope.cancelAdjustableClocksToggle === 'function') {
      $scope.cancelAdjustableClocksToggle();
    }
    if ($scope.bsFeatureConfirm && $scope.bsFeatureConfirm.autoFanOpen && typeof $scope.cancelAutoFanToggle === 'function') {
      $scope.cancelAutoFanToggle();
    }
  }
  $scope.$on('bsViewTabsReset', function() {
    $scope.bsSettingsTab = $scope.bsViewTab('settings');
    if ($scope.bsSettingsTab !== 'scripta') cancelPendingSettingsFlips();
  });
  $scope.bsSelectSettingsTab = function(tab) {
    if (['scripta', 'mining', 'network', 'wifi'].indexOf(tab) < 0) return;
    if (tab !== 'scripta') cancelPendingSettingsFlips();
    $scope.bsSettingsTab = tab;
    $scope.bsRememberViewTab('settings', tab);
  };
  $scope.bsSelectSettingsTab($location.search().section);
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function' && typeof $scope.$on === 'function') {
    var onSettingsKeyDown = function(e) {
      if ((e.key === 'Escape' || e.keyCode === 27) &&
          $scope.bsFeatureConfirm && ($scope.bsFeatureConfirm.clocksOpen || $scope.bsFeatureConfirm.autoFanOpen)) {
        var phase = $scope.$root && $scope.$root.$$phase;
        if ($scope.$$phase || phase) $scope.bsFeatureConfirmKeydown(e);
        else $scope.$apply(function() { $scope.bsFeatureConfirmKeydown(e); });
      }
    };
    document.addEventListener('keydown', onSettingsKeyDown);
    $scope.$on('$destroy', function() {
      document.removeEventListener('keydown', onSettingsKeyDown);
      cancelPendingSettingsFlips();
    });
  } else if (typeof $scope.$on === 'function') {
    $scope.$on('$destroy', cancelPendingSettingsFlips);
  }
  $scope.bsReloadSettingsTab = function() {
    if ($scope.bsSettingsTab === 'network') $scope.$broadcast('bsNetworkReload');
    else if ($scope.bsSettingsTab === 'wifi') $scope.$broadcast('bsWifiReload');
    else $scope.sync('settings', 0, 1);
  };
})


.controller('CtrlPoolHistory', function($scope, $http) {
  // Per-pool aggregate stats over a configurable window. Data is recorded
  // every 5 minutes by /opt/scripta/bin/pool-history-recorder.py. Storage
  // follows Settings > Persist History > Pool. Loaded via f_blakestream.php.
  $scope.bsPoolHistory = [];
  $scope.bsHistoryWindow = 24;
  $scope.bsHistoryUpdated = 0;
  $scope.bsPoolClearConfirm = false;
  $scope.bsPoolClearing = false;

  $scope.bsLoadPoolHistory = function(hours) {
    var h = hours || $scope.bsHistoryWindow || 24;
    $scope.bsPoolClearConfirm = false;
    $http.get('f_blakestream.php?action=load_pool_history&hours=' + h).success(function(d) {
      if (d) {
        $scope.bsPoolHistory = d.pools || [];
        $scope.bsHistoryWindow = d.window_hours;
        $scope.bsHistoryUpdated = d.updated;
      }
    }).error(function() {
      Alertify.log.error('Failed to load pool history');
    });
  };

  $scope.bsClearPoolHistory = function() {
    if (!$scope.bsPoolHistory || !$scope.bsPoolHistory.length || $scope.bsPoolClearing) return;
    $scope.bsPoolClearConfirm = true;
  };

  $scope.bsCancelClearPoolHistory = function() {
    if ($scope.bsPoolClearing) return;
    $scope.bsPoolClearConfirm = false;
  };

  $scope.bsConfirmClearPoolHistory = function() {
    if ($scope.bsPoolClearing) return;
    $scope.bsPoolClearing = true;
    $http.post('f_blakestream.php?action=clear_pool_history').success(function(d) {
      $scope.bsPoolClearing = false;
      $scope.bsPoolClearConfirm = false;
      if (d && d.ok) {
        Alertify.log.success('Pool history cleared');
        $scope.bsLoadPoolHistory($scope.bsHistoryWindow);
      } else {
        Alertify.log.error('Clear failed: ' + ((d && d.error) || 'unknown'));
      }
    }).error(function() {
      $scope.bsPoolClearing = false;
      $scope.bsPoolClearConfirm = false;
      Alertify.log.error('Clear failed');
    });
  };

  var bsPoolKeydown = function(e) {
    if (e.key === 'Escape' && $scope.bsPoolClearConfirm && !$scope.bsPoolClearing) {
      $scope.$apply(function() { $scope.bsPoolClearConfirm = false; });
    }
  };
  document.addEventListener('keydown', bsPoolKeydown);
  $scope.$on('$destroy', function() {
    document.removeEventListener('keydown', bsPoolKeydown);
  });

  $scope.bsLoadPoolHistory(24);
})




.controller('CtrlFailoverHistory', function($scope, $http, $filter) {
  // Per-board failover events over a configurable window. Backing data is
  // written every minute by /opt/scripta/bin/failover-history-recorder.py.
  $scope.bsFailoverEvents = [];
  $scope.bsFailoverOpen = [];
  $scope.bsFailoverWindow = 168;
  $scope.bsFailoverUpdated = 0;
  $scope.bsFailoverClearConfirm = false;
  $scope.bsFailoverClearing = false;

  $scope.bsLoadFailoverHistory = function(hours) {
    var h = hours || $scope.bsFailoverWindow;
    $scope.bsFailoverClearConfirm = false;
    $http.get('f_blakestream.php?action=load_failover_history&hours=' + h).success(function(d) {
      if (!d) return;
      $scope.bsFailoverEvents = d.events || [];
      $scope.bsFailoverOpen = d.open || [];
      $scope.bsFailoverWindow = d.window_hours || h;
      $scope.bsFailoverUpdated = d.updated || 0;
    }).error(function() {
      Alertify.log.error('Failed to load failover history');
    });
  };

  $scope.bsClearFailoverHistory = function() {
    if ((!$scope.bsFailoverEvents.length && !$scope.bsFailoverOpen.length) || $scope.bsFailoverClearing) return;
    $scope.bsFailoverClearConfirm = true;
  };

  $scope.bsCancelClearFailoverHistory = function() {
    if ($scope.bsFailoverClearing) return;
    $scope.bsFailoverClearConfirm = false;
  };

  $scope.bsConfirmClearFailoverHistory = function() {
    if ($scope.bsFailoverClearing) return;
    $scope.bsFailoverClearing = true;
    $http.post('f_blakestream.php?action=clear_failover_history').success(function(d) {
      $scope.bsFailoverClearing = false;
      $scope.bsFailoverClearConfirm = false;
      if (d && d.ok) {
        Alertify.log.success('Failover history cleared');
        $scope.bsLoadFailoverHistory($scope.bsFailoverWindow);
      } else {
        Alertify.log.error('Clear failed: ' + ((d && d.error) || 'unknown'));
      }
    }).error(function() {
      $scope.bsFailoverClearing = false;
      $scope.bsFailoverClearConfirm = false;
      Alertify.log.error('Clear failed');
    });
  };

  var bsFailoverKeydown = function(e) {
    if (e.key === 'Escape' && $scope.bsFailoverClearConfirm && !$scope.bsFailoverClearing) {
      $scope.$apply(function() { $scope.bsFailoverClearConfirm = false; });
    }
  };
  document.addEventListener('keydown', bsFailoverKeydown);
  $scope.$on('$destroy', function() {
    document.removeEventListener('keydown', bsFailoverKeydown);
  });

  // Currently-active (in-progress) duration in seconds for an open event.
  $scope.bsFailoverOpenDuration = function(evt) {
    if (!evt || !evt.start_ts) return 0;
    return Math.max(0, Math.floor(Date.now() / 1000) - evt.start_ts);
  };

  // Build CSV from the in-memory event list and trigger a browser download.
  // Pulls from the same arrays the table renders, so it works regardless of
  // RAM-vs-SD storage location for the source file.
  $scope.bsExportFailoverHistory = function() {
    var fmtTs = function(ts) {
      if (!ts) return '';
      if (typeof BlakestreamTZ !== 'undefined') {
        return BlakestreamTZ.format(1000 * ts, 'yyyy-MM-dd HH:mm:ss');
      }
      return new Date(1000 * ts).toISOString();
    };
    var fmtDur = $filter('duration');
    var esc = function(v) {
      var s = (v == null) ? '' : String(v);
      return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    };
    var rows = [['Board','Failed Over From','Failed Over To','Started','Ended','Duration']];
    angular.forEach($scope.bsFailoverOpen || [], function(e) {
      rows.push([e.board_id,
                 e.primary_pool_name || e.primary_pool_url || '',
                 e.effective_pool_name || e.effective_pool_url || '',
                 fmtTs(e.start_ts),
                 'in progress',
                 fmtDur($scope.bsFailoverOpenDuration(e))]);
    });
    angular.forEach($scope.bsFailoverEvents || [], function(e) {
      rows.push([e.board_id,
                 e.primary_pool_name || e.primary_pool_url || '',
                 e.effective_pool_name || e.effective_pool_url || '',
                 fmtTs(e.start_ts),
                 fmtTs(e.end_ts),
                 fmtDur(e.duration_seconds)]);
    });
    var csv = rows.map(function(r) { return r.map(esc).join(','); }).join('\n');
    var blob = new Blob([csv], {type: 'text/csv;charset=utf-8'});
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = 'failover-history-' + new Date().toISOString().slice(0,10) + '.csv';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  $scope.bsLoadFailoverHistory();
})


.controller('CtrlClockHistory', function($scope, $http, $filter, $timeout) {
  // Clock changes and the latest saved telemetry for each run.
  $scope.bsClockRuns = [];
  $scope.bsClockWindow = 24;
  $scope.bsClockUpdated = 0;
  $scope.bsClockClearConfirm = false;
  $scope.bsClockClearing = false;
  $scope.bsClockRunClearKey = null;
  $scope.bsClockRunClearing = false;
  var bsClockHistoryTimer = null;

  $scope.bsClockRunId = function(run) {
    if (!run) return '';
    return (run.run_key || '') + '|' + (run.start_ts || 0) + '|' + (run.end_ts || 0);
  };

  $scope.bsClockRunLabel = function(run) {
    var baseline = $scope.status && $scope.status.clockBaseline;
    var rows = baseline && baseline.source === 'lab-example' &&
      baseline.algorithm === 'blake256r8' && angular.isArray(baseline.rows) ? baseline.rows : [];
    var nominalLabel = function(mhz) {
      if (mhz === 400) return 'Index 30 | 400 MHz';
      return mhz > 0 ? mhz + ' MHz' : '';
    };
    var boards = run.boards || [];
    if (!boards.length) return run.experimental ? '' : nominalLabel(run.clock);

    var labels = boards.map(function(board) {
      if (board.enabled === false) return '';
      if (!board.experimental) return nominalLabel(board.configured_clock || run.clock);
      var index = board.command_verified && board.sent_clock_index >= 8 && board.sent_clock_index <= 32
        ? board.sent_clock_index : board.requested_clock_index;
      if (!(index >= 8 && index <= 32)) return '';
      if (index === 30) return nominalLabel(400);
      var row = rows.filter(function(entry) { return entry.clock_index === index; })[0];
      var mhz = row && row.estimated_mhz;
      return 'Index ' + index + (typeof mhz === 'number' && isFinite(mhz) && mhz > 0
        ? ' | ' + Math.round(mhz) + ' MHz' : '');
    });
    if (labels.every(function(label) { return label === labels[0]; })) return labels[0];
    return boards.map(function(board, i) {
      return 'B' + board.id + ' ' + (labels[i] || '—');
    }).join(' · ');
  };

  var bsClockHistoryDestroyed = false;

  var bsScheduleClockHistoryRefresh = function() {
    if (bsClockHistoryDestroyed) return;
    if (bsClockHistoryTimer) {
      $timeout.cancel(bsClockHistoryTimer);
    }
    bsClockHistoryTimer = $timeout(function() {
      bsClockHistoryTimer = null;
      if (bsClockHistoryDestroyed) return;
      $scope.bsLoadClockHistory($scope.bsClockWindow || 24, true);
    }, 60000);
  };

  var bsClockKeydown = function(e) {
    if (e.key === 'Escape' && (($scope.bsClockClearConfirm && !$scope.bsClockClearing) || ($scope.bsClockRunClearKey && !$scope.bsClockRunClearing))) {
      $scope.$apply(function() {
        if (!$scope.bsClockClearing) $scope.bsClockClearConfirm = false;
        if (!$scope.bsClockRunClearing) $scope.bsClockRunClearKey = null;
      });
    }
  };
  document.addEventListener('keydown', bsClockKeydown);

  $scope.$on('$destroy', function() {
    bsClockHistoryDestroyed = true;
    document.removeEventListener('keydown', bsClockKeydown);
    if (bsClockHistoryTimer) {
      $timeout.cancel(bsClockHistoryTimer);
      bsClockHistoryTimer = null;
    }
  });

  $scope.bsLoadClockHistory = function(hours, isAuto) {
    if (bsClockHistoryDestroyed) return;
    var h = hours || $scope.bsClockWindow || 24;
    if (!isAuto) {
      $scope.bsClockClearConfirm = false;
      $scope.bsClockRunClearKey = null;
    }
    $http.get('f_blakestream.php?action=load_clock_history&hours=' + h).success(function(d) {
      if (bsClockHistoryDestroyed) return;
      if (!d) {
        bsScheduleClockHistoryRefresh();
        return;
      }
      $scope.bsClockRuns = d.runs || [];
      $scope.bsClockWindow = d.window_hours || h;
      $scope.bsClockUpdated = d.updated || 0;
      if (!$scope.bsClockRuns.length) {
        $scope.bsClockClearConfirm = false;
        $scope.bsClockRunClearKey = null;
      }
      bsScheduleClockHistoryRefresh();
    }).error(function() {
      if (bsClockHistoryDestroyed) return;
      Alertify.log.error('Failed to load clock history');
      bsScheduleClockHistoryRefresh();
    });
  };

  $scope.bsClearClockHistory = function() {
    if (!$scope.bsClockRuns.length || $scope.bsClockClearing) return;
    $scope.bsClockRunClearKey = null;
    $scope.bsClockClearConfirm = true;
  };

  $scope.bsCancelClearClockHistory = function() {
    if ($scope.bsClockClearing) return;
    $scope.bsClockClearConfirm = false;
  };

  $scope.bsConfirmClearClockHistory = function() {
    if ($scope.bsClockClearing) return;
    $scope.bsClockClearing = true;
    $http.post('f_blakestream.php?action=clear_clock_history').success(function(d) {
      $scope.bsClockClearing = false;
      $scope.bsClockClearConfirm = false;
      if (d && d.ok) {
        Alertify.log.success('Clock history cleared');
        $scope.bsLoadClockHistory($scope.bsClockWindow);
      } else {
        Alertify.log.error('Clear failed: ' + ((d && d.error) || 'unknown'));
      }
    }).error(function() {
      $scope.bsClockClearing = false;
      $scope.bsClockClearConfirm = false;
      Alertify.log.error('Clear failed');
    });
  };

  $scope.bsClearClockRun = function(run) {
    if (!run || $scope.bsClockRunClearing) return;
    $scope.bsClockClearConfirm = false;
    $scope.bsClockRunClearKey = $scope.bsClockRunId(run);
  };

  $scope.bsCancelClearClockRun = function() {
    if ($scope.bsClockRunClearing) return;
    $scope.bsClockRunClearKey = null;
  };

  $scope.bsConfirmClearClockRun = function(run) {
    if (!run || $scope.bsClockRunClearing) return;
    $scope.bsClockRunClearing = true;
    $http.post('f_blakestream.php?action=clear_clock_run', {
      start_ts: run.start_ts || 0,
      end_ts: run.end_ts || run.start_ts || 0,
      profile_key: run.profile_key || '',
      run_key: run.run_key || ''
    }).success(function(d) {
      $scope.bsClockRunClearing = false;
      $scope.bsClockRunClearKey = null;
      if (d && d.ok) {
        Alertify.log.success('Clock run cleared');
        $scope.bsLoadClockHistory($scope.bsClockWindow);
      } else {
        Alertify.log.error('Clear failed: ' + ((d && d.error) || 'unknown'));
      }
    }).error(function() {
      $scope.bsClockRunClearing = false;
      $scope.bsClockRunClearKey = null;
      Alertify.log.error('Clear failed');
    });
  };

  $scope.bsClockSampleRows = function() {
    var rows = [];
    angular.forEach($scope.bsClockRuns || [], function(run) {
      angular.forEach(run.boards || [], function(board) {
        angular.forEach(board.samples || [], function(s) {
          rows.push({
            run_id: run.id,
            run_active: run.active ? 'yes' : 'no',
            run_start: run.start_ts || 0,
            run_end: run.end_ts || 0,
            run_clock: run.clock || '',
            run_recover: run.recover || '',
            run_cutoff: run.cutoff || '',
            run_fan: run.fan || '',
            run_fan_mode: run.fan_mode || '',
            board_id: board.id,
            t: s.t || 0,
            reported_clock: s.c || '',
            requested_clock: s.xp ? '' : (s.rc || ''),
            configured_clock: s.xp ? '' : (s.cc || ''),
            experimental: s.xp ? 'yes' : 'no',
            requested_clock_index: s.xp ? s.pi : '',
            reported_clock_code: s.fcc || '',
            sent_clock_index: s.scc || '',
            command_verified: s.cv ? 'yes' : 'no',
            clock_mode: s.cm || 'global',
            recover: s.rec || run.recover || '',
            cutoff: s.cut || run.cutoff || '',
            fan: s.fan || '',
            fan_mode: s.fm || board.fan_mode || run.fan_mode || '',
            temp: s.tmp || '',
            mhs5s: s.xp ? '' : (s.m5 || ''),
            mhsav: s.xp ? '' : (s.ma || ''),
            accepted: s.a || 0,
            rejected: s.r || 0,
            hw: s.hw || 0,
            utility: s.u || '',
            primary_pool_no: s.pp,
            effective_pool_no: s.ep,
            failover_active: s.fo ? 'yes' : 'no',
            status: s.st || '',
            last_share_time: s.ls || 0,
            pool_url: s.pool || ''
          });
        });
      });
    });
    rows.sort(function(a, b) {
      if (a.t === b.t) return a.board_id - b.board_id;
      return a.t - b.t;
    });
    return rows;
  };

  $scope.bsExportClockHistory = function() {
    var fmtTs = function(ts) {
      if (!ts) return '';
      if (typeof BlakestreamTZ !== 'undefined') {
        return BlakestreamTZ.format(1000 * ts, 'yyyy-MM-dd HH:mm:ss');
      }
      return new Date(1000 * ts).toISOString();
    };
    var esc = function(v) {
      var s = (v == null) ? '' : String(v);
      return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    };
    var includeDevFields = !!($scope.settings && $scope.settings.userDev);
    var headers = [
      'Time','Run','Run Active','Run Start','Run End','Board',
      'Clock Mode','Requested MHz','Configured MHz','Experimental Index','Requested clock index','Command Verified'
    ];
    if (includeDevFields) {
      headers.push('Bridge Status Echo MHz', 'Bridge Status Echo Code', 'Sent Clock Index');
    }
    headers = headers.concat([
      'Recover Temp','Cutoff Temp','Fan %','Fan Mode','Temp C',
      'Hashrate 5s MH/s','Hashrate Avg MH/s','Accepted','Rejected',
      'HW Errors','Utility','Primary Pool','Effective Pool','Failover',
      'Status','Last Share Time','Pool URL'
    ]);
    var rows = [headers];
    angular.forEach($scope.bsClockSampleRows(), function(r) {
      var row = [
        fmtTs(r.t), r.run_id, r.run_active, fmtTs(r.run_start), fmtTs(r.run_end), r.board_id,
        r.clock_mode, r.requested_clock, r.configured_clock, r.experimental, r.requested_clock_index, r.command_verified
      ];
      if (includeDevFields) {
        row.push(r.reported_clock, r.reported_clock_code, r.sent_clock_index);
      }
      row = row.concat([
        r.recover, r.cutoff, r.fan, r.fan_mode, r.temp,
        r.mhs5s, r.mhsav, r.accepted, r.rejected, r.hw, r.utility,
        r.primary_pool_no, r.effective_pool_no, r.failover_active,
        r.status, fmtTs(r.last_share_time), r.pool_url
      ]);
      rows.push(row);
    });
    var csv = rows.map(function(r) { return r.map(esc).join(','); }).join('\n');
    var blob = new Blob([csv], {type: 'text/csv;charset=utf-8'});
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = 'clock-history-' + new Date().toISOString().slice(0,10) + '.csv';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  $scope.bsLoadClockHistory(24);
})


.controller('CtrlTerminal', function($scope) {
  $scope.bsTerminalReconnectConfirm = false;
  if (typeof document !== 'undefined' && document.body && document.body.classList) {
    document.body.classList.add('bs-route-terminal');
  }

  var bsStyleTerminalFrame = function() {
    var f = document.getElementById('shellinaboxframe');
    if (!f) return;
    try {
      var doc = f.contentDocument || (f.contentWindow && f.contentWindow.document);
      if (!doc || !doc.head) return;
      var style = doc.getElementById('bs-terminal-scrollbar-style');
      if (!style) {
        style = doc.createElement('style');
        style.id = 'bs-terminal-scrollbar-style';
        doc.head.appendChild(style);
      }
      style.textContent =
        'html,body,#vt100 #scrollable{color-scheme:dark;scrollbar-width:thin;scrollbar-color:#4fc3f7 #0f1722;}' +
        '#vt100 #scrollable::-webkit-scrollbar{width:10px;height:10px;}' +
        '#vt100 #scrollable::-webkit-scrollbar-track{background:#0f1722;border-left:1px solid #1e2d40;}' +
        '#vt100 #scrollable::-webkit-scrollbar-thumb{background:linear-gradient(180deg,#4fc3f7,#29b6f6);border:2px solid #0f1722;border-radius:6px;box-shadow:inset 0 0 0 1px rgba(79,195,247,0.35);}' +
        '#vt100 #scrollable::-webkit-scrollbar-thumb:hover{background:linear-gradient(180deg,#6fd1ff,#4fc3f7);}' +
        '#vt100 #scrollable::-webkit-scrollbar-corner{background:#0f1722;}';
    } catch (e) {}
  };

  var bsTerminalFrame = document.getElementById('shellinaboxframe');
  if (bsTerminalFrame) {
    bsTerminalFrame.addEventListener('load', bsStyleTerminalFrame);
    bsStyleTerminalFrame();
  }

  $scope.bsRequestTerminalReconnect = function() {
    $scope.bsTerminalReconnectConfirm = true;
  };

  $scope.bsCancelTerminalReconnect = function() {
    $scope.bsTerminalReconnectConfirm = false;
  };

  $scope.bsConfirmTerminalReconnect = function() {
    $scope.bsTerminalReconnectConfirm = false;
    var f = document.getElementById('shellinaboxframe');
    if (!f) return;
    try {
      if (f.contentWindow) {
        f.contentWindow.onbeforeunload = null;
        f.contentWindow.location.replace('/terminal/');
        return;
      }
    } catch (e) {}
    f.src = '/terminal/';
  };

  var bsTerminalKeydown = function(e) {
    if (e.key === 'Escape' && $scope.bsTerminalReconnectConfirm) {
      $scope.$apply(function() { $scope.bsTerminalReconnectConfirm = false; });
    }
  };
  document.addEventListener('keydown', bsTerminalKeydown);
  $scope.$on('$destroy', function() {
    if (typeof document !== 'undefined' && document.body && document.body.classList) {
      document.body.classList.remove('bs-route-terminal');
    }
    if (bsTerminalFrame) bsTerminalFrame.removeEventListener('load', bsStyleTerminalFrame);
    document.removeEventListener('keydown', bsTerminalKeydown);
  });
})


.controller('CtrlDevTools', function($scope, $http, $timeout) {
  var bsDevTabs = {boards: true, logs: true, network: true, api: true, firmware: true};
  $scope.bsDevTabOrder = ['boards', 'logs', 'network', 'api', 'firmware'];
  function bsDevTabLoad() {
    return $scope.bsViewTab('dev');
  }
  function bsDevTabSave(tab) {
    if (!bsDevTabs[tab]) return;
    $scope.bsRememberViewTab('dev', tab);
  }
  $scope.bsDevTabKeydown = function($event, currentTab) {
    if (!$event) return;
    var code = $event.keyCode || $event.which;
    var order = $scope.bsDevTabOrder;
    var pos = order.indexOf(currentTab);
    if (pos < 0) pos = 0;
    var nextPos = -1;
    if (code === 39) nextPos = (pos + 1) % order.length;
    else if (code === 37) nextPos = (pos - 1 + order.length) % order.length;
    else if (code === 36) nextPos = 0;
    else if (code === 35) nextPos = order.length - 1;
    if (nextPos < 0) return;
    $event.preventDefault();
    var nextTab = order[nextPos];
    $scope.devTab = nextTab;
    bsDevTabSave(nextTab);
    if (typeof $timeout === 'function' && typeof document !== 'undefined') {
      $timeout(function() {
        var btn = document.getElementById('bs-dev-tab-' + nextTab);
        if (btn && typeof btn.focus === 'function') btn.focus();
      }, 0, false);
    }
  };
  function bsDevTabFirmware() {
    $scope.devTab = 'firmware';
    bsDevTabSave('firmware');
  }
  $scope.devTab = bsDevTabLoad();
  if (typeof document !== 'undefined' && document.body && document.body.classList) {
    if ($scope.devTab === 'api') document.body.classList.add('bs-route-dev-api');
    else document.body.classList.remove('bs-route-dev-api');
  }
  $scope.$on('bsViewTabsReset', function() { $scope.devTab = bsDevTabLoad(); });

  // ---------- Logs panel ----------
  $scope.devLogSources = [
    {id: 'sgminer',         label: 'sgminer'},
    {id: 'network_events',  label: 'Network / Wi-Fi'},
    {id: 'system_events',   label: 'System events'},
    {id: 'cooling_events',  label: 'Fan / temperature'},
    {id: 'recorder',        label: 'recorder syslog (bs-*)'},
    {id: 'syslog',          label: 'syslog (full)'},
    {id: 'kern',            label: 'kern.log'},
    {id: 'daemon',          label: 'daemon.log'},
    {id: 'auth',            label: 'auth.log'},
    {id: 'ssh',             label: 'ssh.log'},
    {id: 'lighttpd',        label: 'Web server errors'},
    {id: 'lighttpd_access', label: 'lighttpd access'},
    {id: 'temp_state',      label: 'temp-state.json'},
    {id: 'firmware_progress', label: 'Firmware DFU progress'},
    {id: 'firmware_firstboot', label: 'Firmware first-boot'}
  ];
  // Dropdown list = base sources + a transient "viewed file" entry (storage view).
  $scope.devLogSourceList = $scope.devLogSources.slice();
  $scope.devLogTargetOptions = ['SD', 'RAM'];
  $scope.devLogRamCap = '4 MiB';

  // ---------- Logs -> Storage panel (per-file size + RAM/SD headroom) ----------
  $scope.devStorage = {ram: [], sd: [], unified: [], ram_total: 0, sd_total: 0, ram_df: null, sd_df: null, updated: 0, loading: false, error: ''};
  $scope.devStoragePrev = {};   // path -> previous {size} for growth markers
  $scope.devMeasured = {contexts: [], boards: {}};
  $scope.devMeasuredCsrf = '';
  $scope.devMeasuredBusy = false;
  $scope.devMeasuredVisible = false;
  $scope.devMeasuredFilter = {board: 'all'};
  var devStorageRequest = 0;

  $scope.devMeasuredRows = function() {
    var board = $scope.devMeasuredFilter.board;
    return ($scope.devMeasured.contexts || []).filter(function(c) {
      return board === 'all' || (c.context && String(c.context.board) === board);
    });
  };
  $scope.devMeasuredDownload = function(format) {
    return 'f_dev.php?action=measured_rates_download&format=' + encodeURIComponent(format) +
      '&board=' + encodeURIComponent($scope.devMeasuredFilter.board);
  };
  $scope.devMeasuredUpdate = function(op, argument) {
    if ($scope.devMeasuredBusy || devToolsDestroyed) return;
    if (op === 'target') {
      if (typeof $scope.devStorageClearAllCancel === 'function') $scope.devStorageClearAllCancel();
      if (typeof $scope.devStorageClearCancel === 'function') $scope.devStorageClearCancel();
    }
    $scope.devMeasuredBusy = true;
    devStorageRequest++;
    $http.post('f_dev.php?action=measured_rates_update', {
      op: op, argument: argument || '', csrf: $scope.devMeasuredCsrf || ($scope.devActivity && $scope.devActivity.csrf) || ''
    }).success(function(d) {
      if (devToolsDestroyed) return;
      $scope.devMeasuredBusy = false;
      if (!d || !d.ok) Alertify.log.error((d && d.error) || 'Measured rates update failed');
      else if (op === 'reset-board') Alertify.log.success('Board ' + argument + ' measured history reset');
      $scope.devStorageLoad();
    }).error(function() {
      if (devToolsDestroyed) return;
      $scope.devMeasuredBusy = false;
      Alertify.log.error('Measured rates request failed');
      $scope.devStorageLoad();
    });
  };
  $scope.devMeasuredClearConfirm = {open: false, detail: ''};
  $scope.devMeasuredClear = function() {
    if ($scope.devMeasuredBusy) return;
    $scope.devMeasuredClearConfirm = {
      open: true,
      detail: 'Clear all personal measured-rate history and buffered measurements? Current rate windows will restart. Miner counters, clocks and lab references stay unchanged.'
    };
  };
  $scope.devMeasuredClearCancel = function() {
    if (!$scope.devMeasuredClearConfirm) return;
    $scope.devMeasuredClearConfirm.open = false;
  };
  $scope.devMeasuredClearConfirmGo = function() {
    if (!$scope.devMeasuredClearConfirm || !$scope.devMeasuredClearConfirm.open || $scope.devMeasuredBusy) return;
    $scope.devMeasuredClearCancel();
    $scope.devMeasuredUpdate('clear');
  };
  $scope.devMeasuredResetConfirm = {board: null, detail: ''};
  $scope.devMeasuredResetBoard = function(board) {
    if ([0, 1, 2].indexOf(board) < 0 || $scope.devMeasuredBusy) return;
    $scope.devMeasuredResetConfirm = {
      board: board,
      detail: 'Register a replacement for Board ' + board + '? Clears its personal measured-rate history and current rate windows (cannot be undone). Other boards stay unchanged. Mining, miner counters, clock settings and lab references are not reset.'
    };
  };
  $scope.devMeasuredResetBoardCancel = function() {
    $scope.devMeasuredResetConfirm = {board: null, detail: ''};
  };
  $scope.devMeasuredResetBoardConfirm = function() {
    var board = $scope.devMeasuredResetConfirm && $scope.devMeasuredResetConfirm.board;
    if ([0, 1, 2].indexOf(board) < 0 || $scope.devMeasuredBusy) return;
    $scope.devMeasuredResetBoardCancel();
    $scope.devMeasuredUpdate('reset-board', String(board));
  };

  $scope.bsHumanBytes = function (n) {
    n = Number(n) || 0;
    if (n < 1024) return n + ' B';
    var u = ['KiB', 'MiB', 'GiB', 'TiB'], i = -1;
    do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
    return (n >= 100 ? Math.round(n) : n.toFixed(1)) + ' ' + u[i];
  };
  $scope.devCapPct = function (f) {
    if (!f || !f.cap_bytes) return 0;
    return Math.min(100, Math.round(f.size / f.cap_bytes * 100));
  };
  $scope.devDfClass = function (df) {
    if (!df) return '';
    if (df.pct >= 92) return 'danger';
    if (df.pct >= 80) return 'warning';
    return '';
  };
  $scope.devStorageDisplayName = function (name) {
    var names = {'sgminer.log': 'sgminer', 'network-events.log': 'Network / Wi-Fi',
      'system-events.log': 'System events', 'cooling-events.log': 'Fan / temperature',
      'lighttpd-error.log': 'Web server errors'};
    return names[name] || name;
  };
  $scope.devLogsRefresh = function () {
    if (devToolsDestroyed) return;
    $scope.devStorageLoad();
    $scope.devRecordersRefresh();
  };
  $scope.devStorageLoad = function () {
    var request = ++devStorageRequest;
    $scope.devStorage.loading = true;
    $http.get('f_dev.php?action=storage').success(function (d) {
      if (devToolsDestroyed || request !== devStorageRequest) return;
      $scope.devStorage.loading = false;
      if (!d || !d.ok) { $scope.devStorage.error = (d && d.error) || 'storage read failed'; return; }
      if (devToolsDestroyed) return;
      $scope.devMeasured = d.measured || {contexts: [], boards: {}};
      $scope.devMeasuredCsrf = d.csrf || '';
      if ($scope.devStorageClearAllConfirm && $scope.devStorageClearAllConfirm.side) {
        var liveTarget = ($scope.devMeasured && ($scope.devMeasured.target === 'RAM' || $scope.devMeasured.target === 'SD'))
          ? $scope.devMeasured.target : '';
        if (($scope.devStorageClearAllConfirm.expectedMeasuredTarget || '') !== liveTarget) {
          $scope.devStorageClearAllCancel();
        }
      }
      $scope.devStorage.error = '';
      var prev = $scope.devStoragePrev, next = {};
      angular.forEach([].concat(d.ram, d.sd), function (f) {
        next[f.path] = f.size;
        f.grew = (prev[f.path] !== undefined && f.size > prev[f.path]) ? (f.size - prev[f.path]) : 0;
      });
      $scope.devStoragePrev = next;
      // merge into one row per logical file: RAM + SD side by side, a single
      // Save-to selector. lighttpd's SD name has a slash; normalize to match RAM.
      var byName = {}, order = [];
      var addSide = function (side, f) {
        var key = (f.name || '').replace('lighttpd/', 'lighttpd-');
        if (!byName[key]) { byName[key] = {name: key, ram: null, sd: null, target_key: null, target: 'RAM'}; order.push(key); }
        byName[key][side] = f;
        if (f.recorder_id) byName[key].recorder_id = f.recorder_id;
        if (f.target_key) { byName[key].target_key = f.target_key; byName[key].target = f.target; }
      };
      angular.forEach(d.ram, function (f) { addSide('ram', f); });
      angular.forEach(d.sd, function (f) { addSide('sd', f); });
      $scope.devStorage.unified = order.map(function (k) { return byName[k]; });
      $scope.devStorage.ram = d.ram;
      $scope.devStorage.sd = d.sd;
      $scope.devStorage.ram_total = d.ram_total_bytes;
      $scope.devStorage.sd_total = d.sd_total_bytes;
      $scope.devStorage.ram_df = d.ram_df;
      $scope.devStorage.sd_df = d.sd_df;
      $scope.devStorage.updated = d.generated_at;
    }).error(function () {
      if (devToolsDestroyed || request !== devStorageRequest) return;
      $scope.devStorage.loading = false;
      $scope.devStorage.error = 'storage request failed';
    });
  };
  // per-row RAM/SD selector: writes the file's location setting; the recorder
  // moves it (and the old-location cleanup deletes the stale copy) next run.
  $scope.devStorageSetTarget = function (f) {
    if (!f || !f.target_key || f.saving) return;
    if (typeof $scope.devStorageClearAllCancel === 'function') $scope.devStorageClearAllCancel();
    if (typeof $scope.devStorageClearCancel === 'function') $scope.devStorageClearCancel();
    if (f.target_key === 'measured-rates') {
      var target = f.target;
      var current = $scope.devMeasured.target || 'RAM';
      if ($scope.devMeasuredBusy || target === current) {
        f.target = current;
        return;
      }
      $scope.devMeasuredUpdate('target', target);
      return;
    }
    f.saving = true;
    $http.post('f_dev.php?action=storage_set_target', {file: f.target_key, target: f.target, csrf: $scope.devMeasuredCsrf}).success(function (d) {
      f.saving = false;
      if (devToolsDestroyed) return;
      if (d && !d.ok && typeof Alertify !== 'undefined' && Alertify.log) Alertify.log.error(d.error || 'target change failed');
      if (d && d.ok && d.key) {
        if (/^user(Dev|Network|System|Cooling|WebError)LogTarget$/.test(d.key)) {
          if ($scope.settings) $scope.settings[d.key] = d.target;
          if ($scope.bsSaveUserSettingsBaselineField) $scope.bsSaveUserSettingsBaselineField(d.key);
          var source = $scope.devLog.source || '';
          if ($scope.devLog.mode === 'log' && (source === 'path:/run/blakestream/' + f.target_key || source === 'path:/opt/scripta/var/' + f.target_key)) {
            $scope.devStorageView({name: f.target_key, present: true, clearable: true,
              path: (d.target === 'SD' ? '/opt/scripta/var/' : '/run/blakestream/') + f.target_key});
          } else if ($scope.devLog.mode === 'log' && ((f.ram && source === f.ram.view) || (f.sd && source === f.sd.view))) {
            $scope.devLogReset();
          }
        } else if (d.key === 'userChartsSaveTo') {
          if ($scope.settings) $scope.settings.userChartsSaveTo = d.target;
          if ($scope.bsSaveUserSettingsBaselineField) $scope.bsSaveUserSettingsBaselineField('userChartsSaveTo');
        } else if (/^userPersist(Pool|Failover|Clock)History$/.test(d.key)) {
          if ($scope.settings) $scope.settings[d.key] = (d.target === 'SD');
          if ($scope.bsSaveUserSettingsBaselineField) $scope.bsSaveUserSettingsBaselineField(d.key);
        }
      }
      $timeout($scope.devStorageLoad, 1500);
    }).error(function () {
      f.saving = false;
      if (devToolsDestroyed) return;
      if (typeof Alertify !== 'undefined' && Alertify.log) Alertify.log.error('Log destination update failed');
      $scope.devStorageLoad();
    });
  };
  $scope.devStorageClearAllAllowed = function () {
    return !!($scope.devMeasured && ($scope.devMeasured.target === 'RAM' || $scope.devMeasured.target === 'SD'));
  };
  $scope.devStorageClearAllConfirm = {side: '', shortPrompt: '', detail: '', expectedMeasuredTarget: '', go: null};
  $scope.devStorageClearAllCancel = function () {
    $scope.devStorageClearAllConfirm = {side: '', shortPrompt: '', detail: '', expectedMeasuredTarget: '', go: null};
  };
  $scope.devStorageClearAllConfirmGo = function () {
    var fn = $scope.devStorageClearAllConfirm && $scope.devStorageClearAllConfirm.go;
    if (typeof fn !== 'function') return;
    $scope.devStorageClearAllCancel();
    fn();
  };
  $scope.devStorageClearAll = function (side) {
    if (!$scope.devStorageClearAllAllowed()) {
      if (typeof Alertify !== 'undefined' && Alertify.log && typeof Alertify.log.error === 'function') {
        Alertify.log.error('Measured Rates destination is unavailable; refresh Storage before running Clear All');
      }
      return;
    }
    var sd = (side === 'SD');
    var expectedTarget = $scope.devMeasured.target;
    var shortPrompt = sd ? 'Clear SD & prune security?' : 'Clear all RAM files?';
    var detail = sd
      ? 'Clear all clearable files on the SD card (logs + history) and prune security.log to the last 7 days.'
      : 'Clear all clearable files in RAM (logs + history).';
    if (expectedTarget === side) {
      detail += ' Measured Rates and its pending buffer will also be cleared; current rate windows will restart.';
    } else if (!sd && expectedTarget === 'SD') {
      detail += ' Pending measured rates will be saved to SD first; SD measurement history stays intact.';
    }
    var go = function () {
      var body = {side: side, csrf: $scope.devMeasuredCsrf};
      if (expectedTarget) body.expected_measured_target = expectedTarget;
      $http.post('f_dev.php?action=storage_clear_all', body).success(function (d) {
        if (typeof Alertify !== 'undefined' && Alertify.log) {
          if (d && d.ok) {
            var m = 'Cleared ' + d.cleared + ' ' + side + ' file(s)';
            if (d.pruned) m += '; pruned security.log (kept ' + d.pruned.kept + ', removed ' + d.pruned.removed + ')';
            Alertify.log.success(m);
          } else { Alertify.log.error((d && d.error) || 'Clear all had errors'); }
        }
        $scope.devStorageLoad();
      }).error(function (d) {
        if (typeof Alertify !== 'undefined' && Alertify.log) {
          Alertify.log.error((d && d.error) || 'Clear all had errors');
        }
        $scope.devStorageLoad();
      });
    };
    $scope.devStorageClearAllConfirm = {
      side: side,
      shortPrompt: shortPrompt,
      detail: detail,
      expectedMeasuredTarget: expectedTarget,
      go: go
    };
  };
  // "view" selects the file in the EXISTING log viewer below (no separate pane).
  $scope.devStorageView = function (f) {
    if (!f || !f.present) return;
    $scope.devLog.paused = false;
    $scope.devMeasuredVisible = f.view === 'measured-rates';
    $scope.devLogReset();
    if ($scope.devMeasuredVisible) return;
    if (f.view === 'sgminer') {
      $scope.devLogSourceList = $scope.devLogSources.slice();
      $scope.devLog.source = 'sgminer';
      $scope.devLogReset();
      return;
    }
    var where = (f.path.indexOf('/run/') === 0) ? 'RAM' : 'SD';
    var id = 'path:' + f.path;
    $scope.devLogSourceList = $scope.devLogSources.slice();
    $scope.devLogSourceList.push({
      id: id,
      label: $scope.devStorageDisplayName(f.name) + ' (' + where + ')',
      clearable: !!f.clearable,
      history: /(?:hashrate-history|pool-history|failover-events|clock-history).*\.json$/.test(f.name)
    });
    $scope.devLog.source = id;
    $scope.devLogReset();
  };
  $scope.devStorageFileKey = function (f) {
    if (!f) return '';
    return f.path || (f.view ? ('view:' + f.view + ':' + (f.name || '')) : (f.name || ''));
  };
  $scope.devStorageFileClearConfirm = {key: '', shortPrompt: '', detail: '', go: null};
  $scope.devStorageClearCancel = function () {
    if (!$scope.devStorageFileClearConfirm) return;
    $scope.devStorageFileClearConfirm.key = '';
    $scope.devStorageFileClearConfirm.go = null;
  };
  $scope.devStorageClearConfirmGo = function () {
    var fn = $scope.devStorageFileClearConfirm && $scope.devStorageFileClearConfirm.go;
    if (typeof fn !== 'function') return;
    $scope.devStorageClearCancel();
    fn();
  };
  $scope.devStorageClear = function (f) {
    if (!f || !f.clearable) return;
    var key = $scope.devStorageFileKey(f);
    if (!key) return;
    if (f.view === 'measured-rates') {
      if ($scope.devMeasuredBusy) return;
      $scope.devStorageFileClearConfirm = {
        key: key,
        shortPrompt: 'Clear Measured Rates?',
        detail: 'Clear all personal measured-rate history and buffered measurements? Current rate windows will restart. Miner counters, clocks and lab references stay unchanged.',
        go: function () { $scope.devMeasuredUpdate('clear'); }
      };
      return;
    }
    var onSd = (f.path.indexOf('/run/') !== 0);
    $scope.devStorageFileClearConfirm = {
      key: key,
      shortPrompt: onSd ? 'Clear SD file?' : 'Clear file?',
      detail: 'Truncate ' + f.path + ' to 0 bytes?' + (onSd ? ' This file is on the SD card.' : ''),
      go: function () {
        $http.post('f_dev.php?action=storage_clear', {path: f.path}).success(function (d) {
          if (d && d.ok) { $scope.devStorageLoad(); }
          else if (typeof Alertify !== 'undefined' && Alertify.log) Alertify.log.error((d && d.error) || 'clear failed');
        });
      }
    };
  };
  // Storage keeps its own cadence. Board health is read on the activity poller
  // so the unified Boards tab does not run a second timer.
  $scope.devStorageGen = 0;

  $scope.devActivityUnits = [0, 1, 2, 3];
  $scope.devActivityChips = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15];
  $scope.devActivityBoardIds = [0, 1, 2];
  $scope.devActivity = {
    board: 'all',
    mode: 'totals',
    boards: [],
    deltas: {},
    baseline: null,
    trace: {},
    support: '',
    traceApi: false,
    csrf: '',
    state: 'loading',
    error: '',
    loading: false,
    busy: false,
    updated: 0
  };
  $scope.devBoards = {rows: [], updated: 0, error: '', loading: false};
  var devHealthGen = 0;
  var devToolsDestroyed = false;
  var devStorageTimer = null;
  function devHealthDrop() {
    devHealthGen++;
    if (devToolsDestroyed) return;
    $scope.devBoards.loading = false;
  }
  function devBoardsApply(d) {
    if (d && d.ok) {
      $scope.devBoards.rows = d.boards;
      $scope.devBoards.updated = d.generated_at;
      $scope.devBoards.error = '';
    } else {
      $scope.devBoards.error = (d && d.error) || 'no board data';
    }
  }
  function devBoardsUseStatus() {
    var snapshot = $scope.status && $scope.status.boardHealth;
    var age = Date.now() - ($scope.bsStatusReceivedAt || 0);
    var maxAge = Math.max(7000, Math.min(25000, (Number($scope.interval) || 0) * 1000 + 2500));
    if (!snapshot || age < 0 || age > maxAge) return false;
    if (snapshot.generated_at < $scope.devBoards.updated) return true;
    devHealthDrop();
    devBoardsApply(snapshot);
    return true;
  }
  $scope.$watch('bsStatusReceivedAt', function() {
    if (!devToolsDestroyed && $scope.devTab === 'boards') devBoardsUseStatus();
  });
  function devBoardsLoad(force) {
    if (devToolsDestroyed || $scope.devTab !== 'boards') return;
    if ($scope.devBoards.loading || (!force && devBoardsUseStatus())) return;
    var gen = ++devHealthGen;
    $scope.devBoards.loading = true;
    $http.get('f_dev.php?action=board_health').success(function (d) {
      // A newer read, a tab leave, or controller destroy owns the screen.
      if (devToolsDestroyed || gen !== devHealthGen || $scope.devTab !== 'boards') return;
      $scope.devBoards.loading = false;
      devBoardsApply(d);
    }).error(function () {
      if (devToolsDestroyed || gen !== devHealthGen || $scope.devTab !== 'boards') return;
      $scope.devBoards.loading = false;
      $scope.devBoards.error = 'request failed';
    });
  }
  $scope.devBoardsLoad = devBoardsLoad;
  function devActivityApply(d, err) {
    if (err || !d) {
      $scope.devActivity.state = 'failed';
      $scope.devActivity.error = err || 'activity request failed';
      return;
    }
    if (d.csrf) $scope.devActivity.csrf = d.csrf;
    if (d.support) $scope.devActivity.support = d.support;
    if (d.trace_api !== undefined) $scope.devActivity.traceApi = !!d.trace_api;
    if (d.ok !== false && d.support !== 'unreachable' && angular.isArray(d.boards) && window.bsDevActivity) {
      var win = window.bsDevActivity.deltaWindow($scope.devActivity.baseline, d.boards);
      $scope.devActivity.boards = d.boards;
      $scope.devActivity.trace = d.trace || {};
      $scope.devActivity.updated = d.generated_at || 0;
      $scope.devActivity.baseline = win.baseline;
      $scope.devActivity.deltas = win.deltas;
      $scope.devActivity.state = window.bsDevActivity.viewState(d);
      $scope.devActivity.error = '';
      return;
    }
    $scope.devActivity.state = 'failed';
    $scope.devActivity.error = d.error || err || 'activity request failed';
  }
  var devActivityPoller = (window.bsDevActivity && window.bsDevActivity.createPoll) ? window.bsDevActivity.createPoll({
    schedule: function (fn, ms) { return $timeout(fn, ms); },
    cancel: function (timer) { $timeout.cancel(timer); },
    request: function (done) {
      $scope.devActivity.loading = true;
      devBoardsLoad();
      $http.get('f_dev.php?action=activity')
        .success(function (d) { done(d, null); })
        .error(function () { done(null, 'activity request failed'); });
    },
    apply: function (d, err) {
      if (devToolsDestroyed || $scope.devTab !== 'boards') return;
      $scope.devActivity.loading = false;
      devActivityApply(d, err);
    },
    onStart: function () {
      $scope.devActivity.baseline = null;
      $scope.devActivity.deltas = {};
      $scope.devActivity.state = 'loading';
      $scope.devActivity.error = '';
    }
  }) : null;
  function devActivityPoll() {
    if (!devActivityPoller) {
      $scope.devActivity.state = 'failed';
      $scope.devActivity.error = 'activity helper missing';
      devBoardsLoad();
      return;
    }
    devActivityPoller.poll();
  }
  function devActivityStart() {
    if (!devActivityPoller) {
      $scope.devActivity.state = 'failed';
      $scope.devActivity.error = 'activity helper missing';
      devBoardsLoad();
      return;
    }
    devActivityPoller.start();
  }
  function devActivityStop() {
    devHealthDrop();
    if (devActivityPoller) devActivityPoller.leave();
  }
  function devActivityMutate(op, done) {
    if ($scope.devActivityLocked()) return;
    $scope.devActivity.busy = true;
    $http.post('f_dev.php?action=activity_trace', {csrf: $scope.devActivity.csrf, op: op})
      .success(function (d) {
        if (!d || d.ok === false) {
          $scope.devActivity.busy = false;
          $scope.devActivity.state = 'failed';
          $scope.devActivity.error = (d && d.error) || 'trace request failed';
          return;
        }
        if (d.csrf) $scope.devActivity.csrf = d.csrf;
        if (done) done(d);
        else {
          $scope.devActivity.busy = false;
          $scope.devActivity.error = '';
          devActivityPoll();
        }
      })
      .error(function () {
        $scope.devActivity.busy = false;
        $scope.devActivity.state = 'failed';
        $scope.devActivity.error = 'trace request failed';
      });
  }
  function devActivityDownload() {
    var xhr = new XMLHttpRequest();
    xhr.open('POST', 'f_dev.php?action=activity_trace', true);
    xhr.responseType = 'blob';
    xhr.setRequestHeader('Content-Type', 'application/json');
    if (typeof window.BKB_CSRF_TOKEN === 'string') xhr.setRequestHeader('X-BKB-CSRF', window.BKB_CSRF_TOKEN);
    xhr.onload = function () {
      var type = xhr.getResponseHeader('Content-Type') || '';
      $scope.$apply(function () {
        $scope.devActivity.busy = false;
        if (xhr.status !== 200 || type.indexOf('application/json') !== -1) {
          $scope.devActivity.state = 'failed';
          $scope.devActivity.error = 'trace download failed';
          return;
        }
        var url = (window.URL || window.webkitURL).createObjectURL(xhr.response);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'bkb-diag-trace.bin';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        (window.URL || window.webkitURL).revokeObjectURL(url);
        devActivityPoll();
      });
    };
    xhr.onerror = function () {
      $scope.$apply(function () {
        $scope.devActivity.busy = false;
        $scope.devActivity.state = 'failed';
        $scope.devActivity.error = 'trace download failed';
      });
    };
    xhr.send(JSON.stringify({csrf: $scope.devActivity.csrf, op: 'download'}));
  }
  $scope.devActivityRefresh = function () {
    devBoardsLoad(true);
    devActivityPoll();
  };
  $scope.devActivityShowBoard = function (b) {
    if (!b) return false;
    if ($scope.devActivity.board === 'all') return true;
    return $scope.devActivity.board === b.id || String($scope.devActivity.board) === String(b.id);
  };
  $scope.devActivityNum = function (v) {
    if (!window.bsDevActivity) return '\u2014';
    var s = window.bsDevActivity.subCount(v, '0');
    return s === null ? '\u2014' : s;
  };
  $scope.devActivityYn = function (v) {
    if (v === true || v === 1 || v === '1') return 'Yes';
    if (v === false || v === 0 || v === '0') return 'No';
    return '\u2014';
  };
  $scope.devActivityCell = function (b, kind, u, c) {
    var grid;
    var row;
    if ($scope.devActivity.mode === 'deltas') {
      row = $scope.devActivity.deltas[b.id];
      grid = row ? row[kind] : null;
    } else {
      grid = b ? b[kind] : null;
    }
    if (!grid || !grid[u]) return '\u2014';
    return $scope.devActivityNum(grid[u][c]);
  };
  $scope.devActivityTiming = function (b, field) {
    if (!window.bsDevActivity || !b) return '\u2014';
    return window.bsDevActivity.timingText($scope.devActivity.mode, b, $scope.devActivity.deltas[b.id], field);
  };
  $scope.devActivityCounter = function (b, group, field) {
    var src;
    if ($scope.devActivity.mode === 'deltas') {
      if (group === 'timing' && field === 'poll_gap_us_last') return '\u2014';
      src = $scope.devActivity.deltas[b.id];
      if (!src || !src[group]) return '\u2014';
      return $scope.devActivityNum(src[group][field]);
    }
    if (!b || !b[group]) return '\u2014';
    return $scope.devActivityNum(b[group][field]);
  };
  $scope.devActivityFwText = function (b) {
    if (!b || b.fw_ver === null || b.fw_ver === undefined) return '\u2014';
    var n = Number(b.fw_ver);
    if (!isFinite(n)) return String(b.fw_ver);
    var hex = '0x' + n.toString(16).toUpperCase();
    if (b.bridge_dev_mode === true) return hex + ' (V2 dev)';
    if (b.bridge_multi_algo === true) return hex + ' (V2)';
    return hex;
  };
  $scope.devActivityLocked = function () {
    if (!window.bsDevActivity || !window.bsDevActivity.traceLocked) return true;
    return window.bsDevActivity.traceLocked($scope.devActivity);
  };
  $scope.devActivityTraceToggle = function (ev) {
    if (ev && ev.preventDefault) ev.preventDefault();
    var on = $scope.devActivity.trace && $scope.devActivity.trace.enabled === true;
    if (ev && ev.target) ev.target.checked = on;
    if ($scope.devActivityLocked()) return;
    devActivityMutate(on ? 'disable' : 'enable');
  };
  $scope.devActivityTrace = function (op) {
    if (op !== 'enable' && op !== 'disable') return;
    devActivityMutate(op);
  };
  $scope.devActivityClearConfirm = false;
  $scope.devActivityClear = function () {
    if ($scope.devActivityLocked()) return;
    $scope.devActivityClearConfirm = true;
  };
  $scope.devActivityClearCancel = function () {
    $scope.devActivityClearConfirm = false;
  };
  $scope.devActivityConfirmClear = function () {
    if ($scope.devActivityLocked()) return;
    $scope.devActivityClearConfirm = false;
    devActivityMutate('clear');
  };
  $scope.devActivityExport = function () {
    devActivityMutate('export', function () { devActivityDownload(); });
  };

  $scope.$watch('devTab', function (tab) {
    if (tab === 'activity') {
      devActivityStop();
      $scope.devTab = 'boards';
      return;
    }
    if (!bsDevTabs[tab]) {
      $scope.devTab = 'boards';
      return;
    }
    bsDevTabSave(tab);
    if (typeof document !== 'undefined' && document.body && document.body.classList) {
      if (tab === 'api') document.body.classList.add('bs-route-dev-api');
      else document.body.classList.remove('bs-route-dev-api');
    }
    $scope.devActivityClearConfirm = false;
    $scope.devLogClearConfirm = false;
    $scope.devLogClearPrompt = '';
    $scope.devLogClearTarget = null;
    if (typeof $scope.devStorageClearAllCancel === 'function') $scope.devStorageClearAllCancel();
    if (typeof $scope.devStorageClearCancel === 'function') $scope.devStorageClearCancel();
    if (typeof $scope.devMeasuredClearCancel === 'function') $scope.devMeasuredClearCancel();
    if (typeof $scope.devMeasuredResetBoardCancel === 'function') $scope.devMeasuredResetBoardCancel();
    if (typeof $scope.devFirmwareVerifyCancel === 'function') $scope.devFirmwareVerifyCancel();
    $scope.devStorageGen++;
    if (devStorageTimer && $timeout.cancel) {
      $timeout.cancel(devStorageTimer);
      devStorageTimer = null;
    }
    if (tab === 'boards') devActivityStart();
    else devActivityStop();
    if (tab === 'logs') {
      var gen = $scope.devStorageGen;
      var tick = function () {
        if (devToolsDestroyed || gen !== $scope.devStorageGen) return;
        $scope.devLogsRefresh();
        devStorageTimer = $timeout(function () {
          devStorageTimer = null;
          tick();
        }, 60000);
      };
      tick();
    }
    if (tab === 'firmware') $scope.devFirmwareStatus();
  });

  // ---------- Firmware tab (bridge-chip identity + reversible revert) ----------
  $scope.devFirmware = $scope.devFirmware || {};
  angular.extend($scope.devFirmware, angular.extend({status: null, verifying: false, reverting: false, dryOk: false, dryMsg: '', confirmText: '', output: '', error: '',
    flashingCustom: false, dryCustomOk: false, dryCustomMsg: '', enableText: '', enableOutput: '', enableError: '',
    selectedVariant: '', verifyError: '', verifyCanceled: false, statusError: '', flashRuntimeLabel: '~164s'}, $scope.devFirmware));
  // While a DFU op runs, poll the on-device progress log + tick an elapsed timer
  // so the terminal overlay shows live stages and never looks frozen.
  $scope.devFwProgressPoll = function () {
    $scope.bsFirmwarePollJob();
  };
  $scope.devFwProgressStart = function (initialText) {
    $scope.devFwProgress = {text: initialText || '', startMs: Date.now(), elapsed: 0, cancelable: false};
  };
  $scope.devFirmwareVariants = function () {
    var st = $scope.devFirmware && $scope.devFirmware.status;
    if (st && st.variants && st.variants.length) return st.variants;
    return [
      {id: 'v1', label: 'Custom V1 (Adjustable Clocks)', job_op: 'flash-custom', present: !!(st && st.custom_present), supports_clocks: true, supports_mixed_algo: false, is_dev: false},
      {id: 'v2', label: 'Custom V2 (Adjustable Clocks + Per Board Algo)', job_op: 'flash-custom-v2', present: !!(st && st.custom_present), supports_clocks: true, supports_mixed_algo: true, is_dev: false}
    ];
  };
  $scope.devFirmwareTargetOptions = function () {
    var st = $scope.devFirmware && $scope.devFirmware.status;
    var inHold = !!(st && (st.recovery_required || st.verification_hold || st.reconcile_hold));
    var stockPresent = !!(st && (st.ready || st.recovery_required || (st.checks && st.checks[0] && st.checks[0].ok)));
    var stockActive = !!(st && !inHold && st.last_identity && st.last_identity.identity === 'STOCK');
    var opts = [{
      id: 'stock',
      label: 'Stock Firmware (Factory)',
      job_op: 'revert',
      present: stockPresent,
      active: stockActive,
      disabled: stockActive,
      supports_clocks: false,
      supports_mixed_algo: false,
      is_dev: false,
      is_stock: true
    }];
    var variants = $scope.devFirmwareVariants();
    for (var i = 0; i < variants.length; i++) {
      var v = angular.extend({}, variants[i]);
      v.active = !!(v.active && !inHold);
      v.disabled = v.active;
      opts.push(v);
    }
    return opts;
  };
  $scope.devFirmwareSelectedVariantObj = function () {
    var id = ($scope.devFirmware && $scope.devFirmware.selectedVariant) || '';
    if (!id) return null;
    var list = $scope.devFirmwareTargetOptions();
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === id) return list[i];
    }
    return null;
  };
  var devFirmwareDryRunGen = 0;
  $scope.devFirmwareVariantChanged = function () {
    devFirmwareDryRunGen += 1;
    var sel = $scope.devFirmwareSelectedVariantObj();
    if (sel && sel.disabled) {
      $scope.devFirmware.selectedVariant = '';
    }
    $scope.devFirmware.dryOk = false;
    $scope.devFirmware.dryMsg = '';
    $scope.devFirmware.confirmText = '';
    $scope.devFirmware.error = '';
    $scope.devFirmware.output = '';
    $scope.devFirmware.dryCustomOk = false;
    $scope.devFirmware.dryCustomMsg = '';
    $scope.devFirmware.enableText = '';
    $scope.devFirmware.enableError = '';
    $scope.devFirmware.enableOutput = '';
  };
  $scope.devFirmwareSelectedOp = function () {
    var v = $scope.devFirmwareSelectedVariantObj();
    return (v && v.job_op) || '';
  };
  $scope.devFirmwareValidateDisabled = function () {
    if ($scope.devFwBusy()) return true;
    var sel = $scope.devFirmwareSelectedVariantObj();
    if (!sel || sel.disabled) return true;
    var st = $scope.devFirmware && $scope.devFirmware.status;
    if (sel.id === 'stock') return !(st && (st.ready || st.recovery_required || st.verification_hold));
    return !sel.present;
  };
  $scope.devFirmwareValidateLabel = function () {
    var id = ($scope.devFirmware && $scope.devFirmware.selectedVariant) || '';
    if (id === 'stock') return 'Validate stock image';
    if (id === 'v1') return 'Validate V1 image';
    if (id === 'v2') return 'Validate V2 image';
    return 'Validate image';
  };
  $scope.devFirmwareDryRunSelected = function () {
    var sel = $scope.devFirmwareSelectedVariantObj();
    if (!sel || sel.disabled) return;
    if (sel.id === 'stock') {
      $scope.devFirmwareDryRun();
      return;
    }
    $scope.devFirmwareDryRunCustom();
  };
  $scope.devFirmwareStatus = function () {
    $scope.devFirmware.statusError = '';
    $http.get('f_dev.php?action=firmware_status').success(function (d) {
      if (d && d.ok) {
        $scope.devFirmware.status = d;
        $scope.devFirmware.flashRuntimeLabel = d.flash_runtime_label || '~164s';
        if (!d.apply_pending && d.clocks_supported === false && $scope.settings && $scope.settings.userAdjustableClocks) {
          $scope.settings.userAdjustableClocks = false;
          if ($scope.bsSaveUserSettingsBaselineField) $scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
        }
        if (d.apply_pending) {
          $scope.devFirmware.statusError = 'Host settings finalization is still busy; refresh Firmware status shortly.';
        }
        if ($scope.devFirmware.selectedVariant) {
          var sel = $scope.devFirmwareSelectedVariantObj();
          if (!sel || sel.disabled) {
            $scope.devFirmware.selectedVariant = '';
            $scope.devFirmwareVariantChanged();
          }
        }
      } else {
        $scope.devFirmware.statusError = 'Could not load firmware status.';
      }
    }).error(function () {
      $scope.devFirmware.statusError = 'Could not load firmware status.';
    });
  };
  $scope.devFirmwareVerifyConfirm = {open: false, pause: '', go: null};
  $scope.devFirmwareVerifyCancel = function () {
    $scope.devFirmwareVerifyConfirm = {open: false, pause: '', go: null};
  };
  $scope.devFirmwareVerifyConfirmGo = function () {
    var fn = $scope.devFirmwareVerifyConfirm && $scope.devFirmwareVerifyConfirm.go;
    if (!$scope.devFirmwareVerifyConfirm || !$scope.devFirmwareVerifyConfirm.open || typeof fn !== 'function') return;
    $scope.devFirmwareVerifyCancel();
    fn();
  };
  $scope.devFirmwareVerify = function () {
    bsDevTabFirmware();
    var go = function () {
      $scope.devFirmware.verifyError = '';
      $scope.devFirmware.verifyCanceled = false;
      $scope.bsFirmwareStartJob('verify', {}, 'Reading bridge-chip firmware...', function (d) {
        $scope.bsSettingsFirmwareOverlayClose();
        var result = d && d.result ? d.result : {};
        var id = ((result.identity || '') + '').toUpperCase();
        if (id && id.indexOf('CUSTOM') === -1) {
          if ($scope.settings) $scope.settings.userAdjustableClocks = false;
          if ($scope.bsSaveUserSettingsBaselineField) $scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
        }
        $scope.devFirmwareStatus();
      }, function (d) {
        $scope.bsSettingsFirmwareOverlayClose();
        var result = d && d.result ? d.result : {};
        if (result.exit_code === 130 && result.message === 'Bridge read canceled') {
          $scope.devFirmware.verifyCanceled = true;
        } else {
          $scope.devFirmware.verifyError = result.message || 'Could not verify the bridge.';
        }
        if (!result.apply_pending && !result.no_state_change &&
            (result.cap_cleared || result.cap_clear_failed ||
            (result.cap_synced && ((result.identity || '') + '').toUpperCase().indexOf('CUSTOM') === -1))) {
          if ($scope.settings) $scope.settings.userAdjustableClocks = false;
          if ($scope.bsSaveUserSettingsBaselineField) $scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
        }
        $scope.devFirmwareStatus();
      });
    };
    var pause = $scope.devFirmwareRuntimeLabel('verify');
    $scope.devFirmwareVerifyConfirm = {open: true, pause: pause, go: go};
  };
  $scope.devFirmwareDryRun = function () {
    bsDevTabFirmware();
    var opts = $scope.devFirmwareTargetOptions();
    if (opts[0] && opts[0].disabled) return;
    var gen = ++devFirmwareDryRunGen;
    var requestedVariant = ($scope.devFirmware && $scope.devFirmware.selectedVariant) || '';
    $scope.devFirmware.error = '';
    $http.post('f_dev.php?action=firmware_revert', {dry_run: true}).success(function (d) {
      if (gen !== devFirmwareDryRunGen || (($scope.devFirmware && $scope.devFirmware.selectedVariant) || '') !== requestedVariant) return;
      $scope.devFirmware.dryOk = !!(d && d.ok);
      $scope.devFirmware.dryMsg = (d && d.output) || '';
      if (!$scope.devFirmware.dryOk) $scope.devFirmware.error = (d && d.error) || 'dry run failed';
    }).error(function () {
      if (gen !== devFirmwareDryRunGen || (($scope.devFirmware && $scope.devFirmware.selectedVariant) || '') !== requestedVariant) return;
      $scope.devFirmware.dryOk = false;
      $scope.devFirmware.error = 'dry run request failed';
    });
  };
  $scope.devFirmwareRevert = function () {
    bsDevTabFirmware();
    var opts = $scope.devFirmwareTargetOptions();
    if ((opts[0] && opts[0].disabled) || !$scope.devFirmware.dryOk || $scope.devFirmware.confirmText !== 'REVERT') return;
    var allowMixedClear = !!($scope.devFirmware.status && $scope.devFirmware.status.mixed_assignments_active);
    var go = function () {
      $scope.devFirmware.error = '';
      $scope.devFirmware.output = '';
      $scope.bsFirmwareRequestReloadAfterResult();
      $scope.bsFirmwareStartJob('revert', {confirm: 'REVERT', allow_mixed_clear: allowMixedClear}, 'Flashing stock firmware...', function (d) {
        $scope.bsSettingsFirmwareOverlayClose();
        var result = d && d.result ? d.result : {};
        $scope.devFirmware.output = '';
        $scope.devFirmware.confirmText = ''; $scope.devFirmware.dryOk = false;
        $scope.devFirmware.selectedVariant = '';
        if (result.elapsed) $scope.devFirmware.flashRuntimeLabel = '~' + result.elapsed + 's';
        if ($scope.settings) $scope.settings.userAdjustableClocks = false;
        $scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
        $scope.devFirmwareStatus();
      }, function (d) {
        $scope.bsSettingsFirmwareOverlayClose();
        $scope.bsFirmwareClearReloadAfterResult();
        var result = d && d.result ? d.result : {};
        $scope.devFirmware.output = (d && d.progress) || '';
        $scope.devFirmware.error = result.message || 'revert reported no success';
        if (result.finished_at && !result.apply_pending && !result.no_state_change) {
          if ($scope.settings) $scope.settings.userAdjustableClocks = false;
          $scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
        }
        $scope.devFirmwareStatus();
      });
    };
    var pause = $scope.devFirmwareRuntimeLabel('revert');
    var mixedNote = ($scope.devFirmware.status && $scope.devFirmware.status.mixed_assignments_active)
      ? '<p>Mixed board algorithms are active &mdash; board pool assignments will be cleared to <b>Idle</b> automatically before restarting.</p>' : '';
    var msg = '<p style="text-align:center">This flashes the <b>stock</b> firmware back onto the STM32F407 bridge chip.</p>' +
              '<p>Take a validated pre-flash backup, write the stock image, and read-back-verifies (reversible).</p>' +
              mixedNote +
              '<p style="text-align:center">Estimated total: ' + pause + ', including backup, write, readback and restart.<br>Do not power off while the operation is running.</p>';
    if (typeof $scope.bsConfirm === 'function') {
      $scope.bsConfirm(msg, go, {title: 'Revert chip to stock', boxClass: 'bs-modal-warn', lockBackdrop: true, yesLabel: 'Flash stock now', noLabel: 'Cancel'});
    } else if (window.confirm('Flash stock firmware now? Mining pauses ' + pause + '.')) { go(); }
  };
  $scope.devFirmwareDryRunCustom = function () {
    bsDevTabFirmware();
    var variant = ($scope.devFirmware && $scope.devFirmware.selectedVariant) || '';
    var sel = $scope.devFirmwareSelectedVariantObj();
    if (!variant || variant === 'stock' || (sel && sel.disabled)) return;
    var gen = ++devFirmwareDryRunGen;
    $scope.devFirmware.enableError = '';
    $http.post('f_dev.php?action=firmware_flash_custom', {dry_run: true, variant: variant}).success(function (d) {
      if (gen !== devFirmwareDryRunGen || ($scope.devFirmware && $scope.devFirmware.selectedVariant) !== variant) return;
      $scope.devFirmware.dryCustomOk = !!(d && d.ok);
      $scope.devFirmware.dryCustomMsg = (d && d.output) || '';
      if (!$scope.devFirmware.dryCustomOk) $scope.devFirmware.enableError = (d && d.error) || 'dry run failed';
    }).error(function () {
      if (gen !== devFirmwareDryRunGen || ($scope.devFirmware && $scope.devFirmware.selectedVariant) !== variant) return;
      $scope.devFirmware.dryCustomOk = false;
      $scope.devFirmware.enableError = 'dry run request failed';
    });
  };
  $scope.devFirmwareFlashCustom = function () {
    bsDevTabFirmware();
    var variant = ($scope.devFirmware && $scope.devFirmware.selectedVariant) || '';
    var sel = $scope.devFirmwareSelectedVariantObj();
    if (!variant || variant === 'stock' || (sel && sel.disabled) || !$scope.devFirmware.dryCustomOk || $scope.devFirmware.enableText !== 'ENABLE') return;
    var op = $scope.bsFirmwareOpForVariant ? $scope.bsFirmwareOpForVariant(variant) : 'flash-custom';
    var label = $scope.bsFirmwareVariantLabel ? $scope.bsFirmwareVariantLabel(variant) : 'Custom V1 (Adjustable Clocks)';
    var shortName = variant === 'v2' ? 'V2' : 'V1';
    var allowMixedClear = !!(variant === 'v1' && $scope.devFirmware.status && $scope.devFirmware.status.mixed_assignments_active);
    var go = function () {
      $scope.devFirmware.enableError = '';
      $scope.devFirmware.enableOutput = '';
      $scope.bsFirmwareRequestReloadAfterResult();
      $scope.bsFirmwareStartJob(op, {confirm: 'ENABLE', variant: variant, allow_mixed_clear: allowMixedClear}, 'Flashing ' + label + ' firmware...', function (d) {
        $scope.bsSettingsFirmwareOverlayClose();
        var result = d && d.result ? d.result : {};
        $scope.devFirmware.enableOutput = '';
        $scope.devFirmware.enableText = ''; $scope.devFirmware.dryCustomOk = false;
        $scope.devFirmware.selectedVariant = '';
        if (result.elapsed) $scope.devFirmware.flashRuntimeLabel = '~' + result.elapsed + 's';
        if (result.clocks_enable_failed) {
          if ($scope.settings) $scope.settings.userAdjustableClocks = false;
          if ($scope.settingsFeatures) $scope.settingsFeatures.userAdjustableClocks = false;
          $scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
          $scope.devFirmware.enableError = result.message || (label + ' firmware installed, but Adjustable Clocks could not be enabled automatically and remains OFF.');
          if (typeof Alertify !== 'undefined' && Alertify.log && typeof Alertify.log.create === 'function') {
            Alertify.log.create('warning', $scope.devFirmware.enableError);
          }
        } else {
          if ($scope.settings) $scope.settings.userAdjustableClocks = true;
          $scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
        }
        $scope.devFirmwareStatus();
      }, function (d) {
        $scope.bsSettingsFirmwareOverlayClose();
        $scope.bsFirmwareClearReloadAfterResult();
        var result = d && d.result ? d.result : {};
        $scope.devFirmware.enableOutput = (d && d.progress) || '';
        $scope.devFirmware.enableError = result.message || 'flash reported no success';
        if (result.finished_at && !result.apply_pending && !result.no_state_change) {
          if ($scope.settings) $scope.settings.userAdjustableClocks = false;
          $scope.bsSaveUserSettingsBaselineField('userAdjustableClocks');
        }
        $scope.devFirmwareStatus();
      });
    };
    var pause = $scope.devFirmwareRuntimeLabel(op);
    var mixedNote = (variant === 'v1' && $scope.devFirmware.status && $scope.devFirmware.status.mixed_assignments_active)
      ? '<p>Mixed board algorithms are active &mdash; board pool assignments will be cleared to <b>Idle</b> automatically before restarting.</p>' : '';
    var msg = '<p style="text-align:center">This flashes the <b>' + $scope.bsHtmlEscape(label) + '</b> firmware onto the STM32F407 bridge chip.</p>' +
              '<p>Take a validated pre-flash backup, write the image, and read-back-verifies (reversible).</p>' +
              mixedNote +
              '<p style="text-align:center">Estimated total: ' + pause + ', including backup, write, readback and restart.<br>Do not power off while the operation is running.</p>';
    if (typeof $scope.bsConfirm === 'function') {
      $scope.bsConfirm(msg, go, {title: 'Flash ' + shortName + ' firmware', boxClass: 'bs-modal-warn', lockBackdrop: true, yesLabel: 'Flash ' + shortName + ' now', noLabel: 'Cancel'});
    } else if (window.confirm('Flash ' + label + ' firmware now? Mining pauses ' + pause + '.')) { go(); }
  };
  $scope.devLogJournalSources = {
    recorder: true,
    syslog: true,
    kern: true,
    daemon: true,
    auth: true,
    ssh: true
  };
  $scope.devLog = {
    mode: 'log',
    source: 'sgminer',
    text: '',
    offset: 0,
    paused: false,
    status: '',
    filter: '',
    seen: {},
    seenOrder: []
  };
  $scope.devLog.format = 'readable';
  var devLogGeneration = 0;
  var devLogFilePending = null;
  $scope.devLogIsClock = function () {
    return /^path:.*\/clock-history(?:-sd-buffer)?\.json$/.test($scope.devLog.source || '');
  };
  $scope.devLogSetFormat = function (format) {
    if (format !== 'raw' && format !== 'readable') return;
    if ($scope.devLog.format === format) return;
    $scope.devLog.format = format;
    $scope.devLogReset();
  };
  $scope.devLogFileDownload = function () {
    return 'f_dev.php?action=file_download&path=' + encodeURIComponent(($scope.devLog.source || '').slice(5));
  };

  $scope.devLogReset = function () {
    devLogGeneration++;
    $scope.devLog.mode = 'log';
    $scope.devLog.text = '';
    $scope.devLog.offset = 0;
    $scope.devLog.status = '';
    $scope.devLog.seen = {};
    $scope.devLog.seenOrder = [];
    $scope.devLogClearConfirm = false;
    $scope.devLogClearPrompt = '';
    $scope.devLogClearTarget = null;
  };
  $scope.devLogIsSecurity = function () { return $scope.devLog.source === 'path:/opt/scripta/var/security.log'; };
  $scope.devLogIsSsh = function () { return $scope.devLog.source === 'ssh'; };
  $scope.devLogIsPruneOnly = function () { return $scope.devLogIsSecurity() || $scope.devLogIsSsh(); };
  $scope.devLogCurrentOption = function () {
    var current = null;
    angular.forEach($scope.devLogSourceList, function (s) {
      if (s.id === $scope.devLog.source) current = s;
    });
    return current;
  };
  $scope.devLogCanClear = function () {
    if ($scope.devLogIsPruneOnly()) return false;
    if ($scope.devLog.source === 'firmware_progress' || $scope.devLog.source === 'firmware_firstboot') return false;
    if ($scope.devLog.source.indexOf('path:') === 0) {
      var opt = $scope.devLogCurrentOption();
      return !!(opt && opt.clearable);
    }
    return true;
  };
  $scope.devLogClearLabel = function () {
    var opt = $scope.devLogCurrentOption();
    return (opt && opt.history) ? 'Clear History' : 'Clear Logs';
  };
  $scope.devLogClear = function () {
    $scope.devLog.text = '';
    $scope.devLog.status = '';
  };
  $scope.devLogClearConfirm = false;
  $scope.devLogClearPrompt = '';
  $scope.devLogClearDetail = '';
  $scope.devLogClearBtnLabel = 'Clear';
  $scope.devLogClearTarget = null;
  $scope.devLogClearing = false;
  $scope.devLogPrune = function () {
    if ($scope.devLogClearing) return;
    var ssh = $scope.devLogIsSsh();
    $scope.devLogClearTarget = {prune: true, ssh: ssh};
    $scope.devLogClearPrompt = 'Prune ' + (ssh ? 'ssh.log' : 'security.log') + ' (keep 7d)?';
    $scope.devLogClearDetail = 'Prune ' + (ssh ? 'ssh.log' : 'security.log') + ' to retain the latest 7 days?' +
      (ssh ? ' The shared system journal is not erased.' : '');
    $scope.devLogClearBtnLabel = 'Prune';
    $scope.devLogClearConfirm = true;
  };
  $scope.devLogClearSource = function () {
    if ($scope.devLogClearing) return;
    var src = $scope.devLog.source || 'sgminer';
    var target = $scope.devLogTargetForSource();
    var label = src;
    angular.forEach($scope.devLogSourceList, function (s) {
      if (s.id === src) label = s.label;
    });
    var prompt = ($scope.devLogClearLabel() === 'Clear History' ? 'Clear history for ' : 'Clear logs for ') + label + '?';
    if ($scope.devLogJournalSources[src]) {
      prompt = 'Clear view for ' + label + '?';
    }
    $scope.devLogClearTarget = {src: src, target: target, label: label};
    $scope.devLogClearPrompt = prompt;
    $scope.devLogClearDetail = prompt;
    $scope.devLogClearBtnLabel = 'Clear';
    $scope.devLogClearConfirm = true;
  };
  $scope.devLogClearCancel = function () {
    $scope.devLogClearConfirm = false;
    $scope.devLogClearTarget = null;
  };
  $scope.devLogConfirmClear = function () {
    var pending = $scope.devLogClearTarget;
    if (!pending || $scope.devLogClearing) return;
    $scope.devLogClearing = true;
    $scope.devLogClearConfirm = false;
    $scope.devLogClearTarget = null;
    if (pending.prune) {
      var ssh = !!pending.ssh;
      var request = ssh ? {source: 'ssh', days: 7} : {path: '/opt/scripta/var/security.log', days: 7};
      $http.post('f_dev.php?action=log_prune', request)
        .success(function (d) {
          $scope.devLogClearing = false;
          if (d && d.ok) {
            if (typeof Alertify !== 'undefined' && Alertify.log) {
              if (ssh) Alertify.log.success(d.note || 'SSH view retains the latest 7 days');
              else Alertify.log.success('Pruned security.log: kept ' + d.kept + ', removed ' + d.removed + ' older than ' + d.days + ' days');
            }
            $scope.devLogReset();
            $scope.devStorageLoad();
          } else if (typeof Alertify !== 'undefined' && Alertify.log) {
            Alertify.log.error('Prune failed: ' + ((d && d.error) || 'unknown'));
          }
        })
        .error(function (d) {
          $scope.devLogClearing = false;
          if (typeof Alertify !== 'undefined' && Alertify.log) {
            Alertify.log.error('Prune failed: ' + ((d && d.error) || 'request failed'));
          }
        });
      return;
    }
    $http.post('f_dev.php?action=log_clear', {source: pending.src, target: pending.target})
      .success(function (d) {
        $scope.devLogClearing = false;
        if (d && d.ok) {
          $scope.devLogReset();
          $scope.devStorageLoad();
          Alertify.log.success((d.note || 'Cleared log') + ': ' + (d.path || pending.label));
        } else {
          Alertify.log.error('Clear failed: ' + ((d && d.error) || 'unknown'));
        }
      })
      .error(function (d) {
        $scope.devLogClearing = false;
        Alertify.log.error('Clear failed: ' + ((d && d.error) || 'request failed'));
      });
  };
  $scope.devLogTargetChanged = function () {
    $scope.devLogReset();
    $scope.sync('settings', $scope.settings, 1);
  };
  $scope.devLogTargetForSource = function () {
    return ($scope.devLog.source === 'sgminer') ? ($scope.settings.userDevLogTarget || 'RAM') : '';
  };

  var devLogPoll = function () {
    if ($scope.devTab !== 'logs' || $scope.devLog.mode !== 'log' || $scope.devLog.paused || $scope.devMeasuredVisible) return;
    var src = $scope.devLog.source || 'sgminer';
    if (src.indexOf('path:') === 0) {
      var vp = src.slice(5);
      var format = $scope.devLogIsClock() ? $scope.devLog.format : 'raw';
      var generation = devLogGeneration;
      var filter = $scope.devLog.filter;
      var key = JSON.stringify([generation, src, format, filter]);
      if (devLogFilePending === key) return;
      devLogFilePending = key;
      var current = function () {
        return !devLogDestroyed && $scope.devLog.mode === 'log' && !$scope.devMeasuredVisible && $scope.devTab === 'logs' && !$scope.devLog.paused &&
          generation === devLogGeneration && $scope.devLog.source === src &&
          (!$scope.devLogIsClock() || $scope.devLog.format === format) && $scope.devLog.filter === filter;
      };
      $http.get('f_dev.php?action=file_view', {params: {path: vp, format: format}}).success(function (d) {
        if (devLogFilePending === key) devLogFilePending = null;
        if (!current()) return;
        if (!d || !d.ok) { $scope.devLog.text = ''; $scope.devLog.status = (d && d.error) || 'view failed'; return; }
        var t = d.text || '(empty)';
        if ($scope.devLog.filter) {
          var ff = $scope.devLog.filter.toLowerCase();
          t = t.split('\n').filter(function (l) { return l.toLowerCase().indexOf(ff) >= 0; }).join('\n');
        }
        $scope.devLog.text = t;
        $scope.devLog.status = d.format === 'readable'
          ? 'UTC / ' + (d.rows || 0) + ' records' + (d.truncated ? ' / recent records only' : '')
          : 'viewing ' + d.path + (d.truncated ? ' / raw tail: last ' + Math.round(d.shown / 1024) + ' KiB of ' + Math.round(d.size / 1024) + ' KiB' : '');
      }).error(function () {
        if (devLogFilePending === key) devLogFilePending = null;
        if (current()) { $scope.devLog.text = ''; $scope.devLog.status = 'view request failed'; }
      });
      return;
    }
    var target = (src === 'sgminer') ? ($scope.settings.userDevLogTarget || 'RAM') : '';
    var tailGeneration = devLogGeneration;
    $http.get('f_dev.php?action=log_tail&source=' + encodeURIComponent(src)
              + '&target=' + encodeURIComponent(target)
              + '&offset=' + ($scope.devLog.offset || 0))
      .success(function (d) {
        var currentSrc = $scope.devLog.source || 'sgminer';
        var currentTarget = (currentSrc === 'sgminer') ? ($scope.settings.userDevLogTarget || 'RAM') : '';
        if (devLogDestroyed || $scope.devLog.mode !== 'log' || $scope.devMeasuredVisible || $scope.devLog.paused ||
            tailGeneration !== devLogGeneration || src !== currentSrc || target !== currentTarget) return;
        if (!d || !d.ok) {
          $scope.devLog.status = (d && d.error) ? d.error : 'tail failed';
          return;
        }
        if (typeof d.next_offset === 'number') $scope.devLog.offset = d.next_offset;
        if (d.lines && d.lines.length) {
          var incoming = d.lines;
          if (src === 'sgminer') {
            incoming = d.lines.filter(function (line) {
              if ($scope.devLog.seen[line]) return false;
              $scope.devLog.seen[line] = true;
              $scope.devLog.seenOrder.push(line);
              if ($scope.devLog.seenOrder.length > 2000) {
                delete $scope.devLog.seen[$scope.devLog.seenOrder.shift()];
              }
              return true;
            });
          }
          var add = incoming.join('\n');
          if ($scope.devLog.filter) {
            var f = $scope.devLog.filter.toLowerCase();
            add = incoming.filter(function (l) { return l.toLowerCase().indexOf(f) >= 0; }).join('\n');
          }
          if (add) $scope.devLog.text += (($scope.devLog.text && !$scope.devLog.text.match(/\n$/)) ? '\n' : '') + add + '\n';
          var max = 200000;
          if ($scope.devLog.text.length > max) {
            $scope.devLog.text = $scope.devLog.text.slice($scope.devLog.text.length - max);
          }
        }
        $scope.devLog.status = 'reading ' + d.path + ' @ ' + d.next_offset + (d.offset_unit === 'lines' ? ' lines' : 'B');
      })
      .error(function () {
        var currentSrc = $scope.devLog.source || 'sgminer';
        var currentTarget = (currentSrc === 'sgminer') ? ($scope.settings.userDevLogTarget || 'RAM') : '';
        if (devLogDestroyed || $scope.devLog.mode !== 'log' || $scope.devMeasuredVisible || $scope.devLog.paused ||
            tailGeneration !== devLogGeneration || src !== currentSrc || target !== currentTarget) return;
        $scope.devLog.status = 'tail request failed';
      });
  };
  var devLogTimer = null;
  var devLogDestroyed = false;
  var devLogSchedule = function () {
    if (devLogDestroyed) return;
    devLogTimer = $timeout(function () {
      devLogPoll();
      devLogSchedule();
    }, 2000);
  };
  var onDevFlipKeyDown = null;
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    onDevFlipKeyDown = function (e) {
      if ((e.key === 'Escape' || e.keyCode === 27) &&
          ($scope.devActivityClearConfirm || $scope.devLogClearConfirm ||
           ($scope.devStorageClearAllConfirm && $scope.devStorageClearAllConfirm.side) ||
           ($scope.devStorageFileClearConfirm && $scope.devStorageFileClearConfirm.key) ||
           ($scope.devMeasuredClearConfirm && $scope.devMeasuredClearConfirm.open) ||
           ($scope.devMeasuredResetConfirm && $scope.devMeasuredResetConfirm.board !== null) ||
           ($scope.devFirmwareVerifyConfirm && $scope.devFirmwareVerifyConfirm.open))) {
        $scope.$apply(function () {
          $scope.devActivityClearConfirm = false;
          $scope.devLogClearConfirm = false;
          $scope.devLogClearTarget = null;
          if (typeof $scope.devStorageClearAllCancel === 'function') $scope.devStorageClearAllCancel();
          if (typeof $scope.devStorageClearCancel === 'function') $scope.devStorageClearCancel();
          if (typeof $scope.devMeasuredClearCancel === 'function') $scope.devMeasuredClearCancel();
          if (typeof $scope.devMeasuredResetBoardCancel === 'function') $scope.devMeasuredResetBoardCancel();
          if (typeof $scope.devFirmwareVerifyCancel === 'function') $scope.devFirmwareVerifyCancel();
        });
      }
    };
    document.addEventListener('keydown', onDevFlipKeyDown);
  }
  $scope.$on('$destroy', function () {
    devLogDestroyed = true;
    devToolsDestroyed = true;
    if (typeof document !== 'undefined' && document.body && document.body.classList) {
      document.body.classList.remove('bs-route-dev-api');
    }
    $scope.devStorageGen++;
    if (devStorageTimer && $timeout.cancel) {
      $timeout.cancel(devStorageTimer);
      devStorageTimer = null;
    }
    if (onDevFlipKeyDown && typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
      document.removeEventListener('keydown', onDevFlipKeyDown);
    }
    if (devLogTimer) $timeout.cancel(devLogTimer);
    devHealthDrop();
    if (devActivityPoller) devActivityPoller.destroy();
  });
  devLogPoll();
  devLogSchedule();

  // ---------- Network probe ----------
  // ---------- Diagnostics: paste-safe state snapshot ----------
  $scope.devSnap = {text: '', loading: false};
  $scope.devSnapshot = function () {
    if (devToolsDestroyed || $scope.devSnap.loading) return;
    $scope.devMeasuredVisible = false;
    $scope.devLogReset();
    $scope.devLog.mode = 'snapshot';
    $scope.devLog.text = 'Collecting...';
    var generation = devLogGeneration;
    $scope.devSnap.loading = true; $scope.devSnap.text = '';
    $http.get('f_dev.php?action=state_snapshot').success(function (d) {
      if (devToolsDestroyed) return;
      $scope.devSnap.loading = false;
      $scope.devSnap.text = (d && d.ok) ? d.text : ('snapshot failed: ' + ((d && d.error) || 'unknown'));
      if ($scope.devLog.mode === 'snapshot' && generation === devLogGeneration) $scope.devLog.text = $scope.devSnap.text;
    }).error(function () {
      if (devToolsDestroyed) return;
      $scope.devSnap.loading = false; $scope.devSnap.text = 'snapshot request failed';
      if ($scope.devLog.mode === 'snapshot' && generation === devLogGeneration) $scope.devLog.text = $scope.devSnap.text;
    });
  };
  $scope.devSnapshotCopy = function () {
    var ta = document.createElement('textarea');
    ta.value = $scope.devSnap.text;
    ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.focus(); ta.select();
    try { document.execCommand('copy'); if (typeof Alertify !== 'undefined' && Alertify.log) Alertify.log.success('Snapshot copied to clipboard'); }
    catch (e) { if (typeof Alertify !== 'undefined' && Alertify.log) Alertify.log.error('Copy failed — select the text and copy manually'); }
    document.body.removeChild(ta);
  };

  $scope.devProbeRunning = false;
  $scope.devProbeResults = [];
  $scope.devProbeUpdated = 0;
  $scope.devProbeLoaded = false;
  $scope.devProbePending = 0;
  var devProbeGeneration = 0;
  $scope.$on('$destroy', function () { devProbeGeneration++; });
  $scope.devProbeRun = function () {
    if ($scope.devProbeRunning || devToolsDestroyed) return;
    var generation = ++devProbeGeneration;
    $scope.devProbeRunning = true;
    $http.get('f_dev.php?action=network_pools').success(function (d) {
      if (devToolsDestroyed || generation !== devProbeGeneration) return;
      if (!d || !d.ok || !angular.isArray(d.pools)) {
        $scope.devProbeRunning = false;
        Alertify.log.error('Network probe failed: ' + ((d && d.error) || 'unknown'));
        return;
      }
      // Render unique endpoints first, then fill each row as its probe returns.
      $scope.devProbeResults = d.pools.map(function (p) {
        return {name: p.name, profileCount: p.profile_count || 1, key: p.key, host: p.host, port: p.port,
          endpoint: (p.host.indexOf(':') < 0 ? p.host : '[' + p.host + ']') + ':' + p.port, probing: true};
      });
      $scope.devProbeLoaded = true;
      var pending = $scope.devProbeResults.length;
      $scope.devProbePending = pending;
      $scope.devProbeUpdated = 0;
      if (!pending) { $scope.devProbeRunning = false; return; }
      var done = function (i, result) {
        if (devToolsDestroyed || generation !== devProbeGeneration) return;
        var row = $scope.devProbeResults[i];
        row.probing = false;
        if (result && result.key === row.key) {
          row.tcp = result.tcp;
          row.icmp = result.icmp;
          row.latency = result.latency;
        } else {
          row.probeFailed = true;
        }
        $scope.devProbePending = --pending;
        if (!pending) {
          $scope.devProbeRunning = false;
          $scope.devProbeUpdated = Math.floor(Date.now() / 1000);
        }
      };
      angular.forEach($scope.devProbeResults, function (row, i) {
        $http.get('f_dev.php?action=network_probe&endpoint=' + encodeURIComponent(row.key))
          .success(function (pr) { done(i, (pr && pr.ok) ? pr.result : null); })
          .error(function () { done(i, null); });
      });
    }).error(function () {
      if (devToolsDestroyed || generation !== devProbeGeneration) return;
      $scope.devProbeRunning = false;
      Alertify.log.error('Network probe request failed');
    });
  };

  // ---------- API console ----------
  $scope.devApiCommonCommands = [
    'summary', 'stats', 'coin', 'pools', 'devs', 'devdetails', 'config',
    'asccount', 'notify', 'version'
  ];
  $scope.devApi = {
    command: 'summary',
    response: '',
    updated: 0,
    history: []
  };
  $scope.devApiRun = function () {
    var cmd = ($scope.devApi.command || '').trim();
    if (!cmd) return;
    $http.post('f_dev.php?action=sgminer_api', {command: cmd})
        .success(function (d) {
          if (d && d.ok) {
            $scope.devApi.response = (typeof d.response === 'string') ? d.response : JSON.stringify(d.response, null, 2);
            $scope.devApi.updated = Math.floor(Date.now() / 1000);
            $scope.devApi.history.unshift({command: cmd});
            if ($scope.devApi.history.length > 10) $scope.devApi.history.pop();
          } else {
            $scope.devApi.response = 'ERROR: ' + ((d && d.error) || 'unknown');
          }
        })
        .error(function () {
          $scope.devApi.response = 'ERROR: request failed';
        });
  };
  $scope.devApiCopy = function () {
    var t = $scope.devApi.response || '';
    if (!t) return;
    var ta = document.createElement('textarea');
    ta.value = t;
    ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.focus(); ta.select();
    try { document.execCommand('copy'); if (typeof Alertify !== 'undefined' && Alertify.log) Alertify.log.success('API response copied'); }
    catch (e) { if (typeof Alertify !== 'undefined' && Alertify.log) Alertify.log.error('Copy failed — select the text and copy manually'); }
    document.body.removeChild(ta);
  };

  // ---------- Recorders ----------
  $scope.devRecorders = [];
  $scope.devRecordersById = {};
  $scope.devRecordersUpdated = 0;
  $scope.devRecorderRunOutput = '';
  $scope.devRecordersCron = true;
  $scope.devRecordersAllOk = true;
  $scope.devRecordersLoading = false;
  $scope.devRecordersError = '';
  $scope.devRecorderRunning = false;
  $scope.devRecorderWarning = function () {
    if ($scope.devRecordersError) return 'Collector status unavailable.';
    if (!$scope.devRecordersUpdated) return '';
    if (!$scope.devRecordersCron) return 'History collection stopped: scheduler is not running.';
    var warnings = [];
    angular.forEach($scope.devRecorders, function (recorder) {
      if (recorder.health === 'error') warnings.push(recorder.name + ': failed');
      else if (recorder.health === 'stale') warnings.push(recorder.name + ': not updating');
      else if (recorder.health === 'waiting') warnings.push(recorder.name + ': waiting for update');
    });
    return warnings.join('; ');
  };
  $scope.devRecorderWaitingOnly = function () {
    if ($scope.devRecordersError || !$scope.devRecordersUpdated || !$scope.devRecordersCron) return false;
    var waiting = false, failed = false;
    angular.forEach($scope.devRecorders, function (recorder) {
      if (recorder.health === 'waiting') waiting = true;
      if (recorder.health === 'error' || recorder.health === 'stale') failed = true;
    });
    return waiting && !failed;
  };
  $scope.devRecordersRefresh = function () {
    if (devToolsDestroyed || $scope.devRecordersLoading || $scope.devRecorderRunning) return;
    $scope.devRecordersLoading = true;
    $http.get('f_dev.php?action=recorder_health').success(function (d) {
      if (devToolsDestroyed) return;
      $scope.devRecordersLoading = false;
      if (d && d.ok && angular.isArray(d.recorders)) {
        $scope.devRecordersError = '';
        $scope.devRecorders = d.recorders;
        $scope.devRecordersById = {};
        angular.forEach(d.recorders, function (r) { $scope.devRecordersById[r.id] = r; });
        $scope.devRecordersCron = d.cron_up;
        $scope.devRecordersAllOk = d.all_ok;
        $scope.devRecordersUpdated = Math.floor(Date.now() / 1000);
      } else {
        $scope.devRecordersError = (d && d.error) || 'Recorder health unavailable';
      }
    }).error(function () {
      if (devToolsDestroyed) return;
      $scope.devRecordersLoading = false;
      $scope.devRecordersError = 'Recorder health request failed';
    });
  };
  $scope.devRecorderRun = function (r) {
    if (devToolsDestroyed || !r || r.running || $scope.devRecorderRunning || $scope.devRecordersLoading) return;
    $scope.devRecorderRunning = true;
    r.running = true;
    $scope.devMeasuredVisible = false;
    $scope.devLogReset();
    $scope.devLog.mode = 'recorder';
    $scope.devLog.status = r.name;
    var generation = devLogGeneration;
    $scope.devRecorderRunOutput = 'Running ' + r.name + '…\n';
    $scope.devLog.text = $scope.devRecorderRunOutput;
    $http.post('f_dev.php?action=recorder_run', {which: r.id}).success(function (d) {
      if (devToolsDestroyed) return;
      $scope.devRecorderRunning = false;
      r.running = false;
      if (d && d.ok) {
        $scope.devRecorderRunOutput += (d.output || '(no output)') + '\n[exit ' + d.exit + ']';
        $scope.devLogsRefresh();
      } else {
        $scope.devRecorderRunOutput += 'ERROR: ' + ((d && d.error) || 'unknown');
      }
      if ($scope.devLog.mode === 'recorder' && generation === devLogGeneration) $scope.devLog.text = $scope.devRecorderRunOutput;
    }).error(function () {
      if (devToolsDestroyed) return;
      $scope.devRecorderRunning = false;
      r.running = false;
      $scope.devRecorderRunOutput += 'ERROR: request failed';
      if ($scope.devLog.mode === 'recorder' && generation === devLogGeneration) $scope.devLog.text = $scope.devRecorderRunOutput;
    });
  };
})


.controller('CtrlBackup', function($scope,$http,$timeout) {
  $scope.backupName = GetDateTime();
  $scope.backups = [];
  $scope.restoring = 0;
  $scope.backupBusy = false;
  $scope.backupCsrf = '';
  $scope.bsBackupDeleteConfirm = false;
  $scope.bsBackupDeleteTarget = '';
  $scope.bsBackupRestoreConfirm = false;
  $scope.bsBackupRestoreTarget = '';
  $scope.bsBackupConfirmMode = 'delete';
  $scope.bsBackupConfirmLabel = '';
  function clearDeleteConfirm() {
    $scope.bsBackupDeleteConfirm = false;
    $scope.bsBackupDeleteTarget = '';
    $scope.bsBackupRestoreConfirm = false;
    $scope.bsBackupRestoreTarget = '';
  }
  function backupResult(d) {
    if (d && d.csrf) $scope.backupCsrf = d.csrf;
    if (d && d.info) angular.forEach(d.info, function(v) { Alertify.log.create(v.type, v.text); });
    if (!d || d.ok !== true) {
      if (!d || !d.info) Alertify.log.create('danger', (d && d.error) || 'Backup operation failed');
      return false;
    }
    return true;
  }
  function backupMutation(fields) {
    var parts = [];
    angular.forEach(fields, function(value, key) {
      parts.push(encodeURIComponent(key) + '=' + encodeURIComponent(value));
    });
    return $http.post('f_backup.php', parts.join('&'), {
      headers: {'Content-Type': 'application/x-www-form-urlencoded'}
    });
  }
  $scope.bsBackupNow = function() {
    if (!$scope.backupName) $scope.backupName = GetDateTime();
    return $scope.backupLocal();
  };
  $scope.bsBackupExportNow = function() {
    if (!$scope.backupName) $scope.backupName = GetDateTime();
    return $scope.backupExport();
  };

  $scope.backupLocal = function() {
    if ($scope.backupBusy || !$scope.backupCsrf) return null;
    clearDeleteConfirm();
    $scope.backupBusy = true;
    return backupMutation({name:$scope.backupName, backup:'[]', csrf:$scope.backupCsrf}).then(function(response) {
      $scope.backupBusy = false;
      var ok = backupResult(response.data);
      if (ok) $scope.reload();
      return ok;
    }, function(response) {
      $scope.backupBusy = false;
      backupResult(response.data);
      return false;
    });
  };

  $scope.backupExport = function() {
    var name = $scope.backupName, request = $scope.backupLocal();
    if (request) return request.then(function(ok) { if (ok) $scope.exportZip(name); });
  };

  $scope.exportZip = function(name) {
    var selected = $scope.backups[$scope.restoring];
    name = name || (selected && selected.dir);
    if (name && !$scope.backupBusy) window.location.href='f_backup.php?export='+encodeURIComponent(name);
  };

  $scope.backupImport = function(file) {
    if (!file || $scope.backupBusy || !$scope.backupCsrf) return;
    if (file.size > 16 * 1024 * 1024) {
      Alertify.log.create('danger', 'Backup archive exceeds 16 MiB'); return;
    }
    var form = new FormData();
    form.append('file', file);
    form.append('csrf', $scope.backupCsrf);
    clearDeleteConfirm();
    $scope.backupBusy = true;
    $http.post('f_backup.php', form, {transformRequest:angular.identity, headers:{'Content-Type':undefined}}).then(function(response) {
      $scope.backupBusy = false;
      if (backupResult(response.data)) $scope.reload();
    }, function(response) {
      $scope.backupBusy = false;
      backupResult(response.data);
    });
  };
  $scope.bsChooseBackupFile = function() {
    if (!$scope.backupBusy && $scope.backupCsrf) document.getElementById('bsBackupFile').click();
  };

  $scope.choose = function(i) {
    $scope.restoring=i;
  };

  $scope.restore = function() {
    var selected = $scope.backups[$scope.restoring];
    if (!selected || $scope.backupBusy || !$scope.backupCsrf) return;
    clearDeleteConfirm();
    $scope.bsBackupConfirmMode = 'restore';
    $scope.bsBackupConfirmLabel = selected.dir;
    $scope.bsBackupRestoreTarget = selected.dir;
    $scope.bsBackupRestoreConfirm = true;
  };

  $scope.bsConfirmRestoreBackup = function() {
    var target = $scope.bsBackupRestoreTarget;
    if (!target || $scope.backupBusy || !$scope.backupCsrf) return;
    $scope.backupBusy = true;
    clearDeleteConfirm();
    backupMutation({restore:target, csrf:$scope.backupCsrf}).then(function(response) {
      $scope.backupBusy = false;
      if (!backupResult(response.data)) return;
      $scope.syncDelay(300,'settings');
      $scope.syncDelay(600,'pools');
      $scope.syncDelay(900,'options');
      $timeout(function() {
        $http.post('f_blakestream.php?action=restart', {}).success(function(d) {
          if (d && d.info) {
            angular.forEach(d.info, function(v) { Alertify.log.create(v.type, v.text); });
          } else if (d && d.ok && d.restarted) {
            Alertify.log.create('info', 'Miner: restart triggered');
          } else if (d && d.ok && d.restart_pending) {
            Alertify.log.create('warning', d.message || 'Miner restart pending; automatic helper repair will retry shortly');
          } else if (d && d.ok === false) {
            Alertify.log.create('danger', d.error || 'Settings restored, but miner restart failed');
          }
        }).error(function() { Alertify.log.create('danger', 'Settings restored, but miner restart failed'); });
      }, 900);
    }, function(response) {
      $scope.backupBusy = false;
      backupResult(response.data);
    });
  };

  $scope.reload = function(wait) {
    wait=wait||0;
    clearDeleteConfirm();
    var syncNow = function(){
      $http.get('f_backup.php').success(function(d){
        if (d.csrf) $scope.backupCsrf = d.csrf;
        if(d.data){
          // Blakestream-GaintB: hide the factory Example and Nicehash-SMA
          // backups - they were Baikal demo configs that are no longer
          // relevant for a Blakecoin miner.
          $scope.backups = d.data.filter(function(b){
            return b.dir !== 'Example' && b.dir !== 'Nicehash-SMA';
          });
          if ($scope.restoring >= $scope.backups.length) {
            $scope.restoring = 0;
          }
          // Seed renameInput from the currently selected backup so the
          // user can edit it in place
          if ($scope.backups[$scope.restoring]) {
            $scope.renameInput = $scope.backups[$scope.restoring].dir;
          } else {
            $scope.renameInput = '';
          }
        }
      }).error(function(d) { backupResult(d); });
    }
    $timeout(syncNow, wait);
  };

  // Blakestream-GaintB: also seed renameInput when the user picks a different
  // backup from the list, so the rename field reflects the current selection.
  var origChoose = $scope.choose;
  $scope.choose = function(i) {
    origChoose(i);
    clearDeleteConfirm();
    if ($scope.backups[i]) {
      $scope.renameInput = $scope.backups[i].dir;
    }
  };

  $scope.bsDeleteBackup = function() {
    var sel = $scope.backups[$scope.restoring];
    if (!sel || $scope.backupBusy || !$scope.backupCsrf) return;
    clearDeleteConfirm();
    $scope.bsBackupConfirmMode = 'delete';
    $scope.bsBackupConfirmLabel = sel.dir;
    $scope.bsBackupDeleteTarget = sel.dir;
    $scope.bsBackupDeleteConfirm = true;
  };

  $scope.bsCancelBackupConfirm = function() {
    clearDeleteConfirm();
  };

  $scope.bsCancelDeleteBackup = function() {
    clearDeleteConfirm();
  };

  $scope.bsConfirmDeleteBackup = function() {
    var target = $scope.bsBackupDeleteTarget;
    if (!target || $scope.backupBusy || !$scope.backupCsrf) return;
    $scope.backupBusy = true;
    clearDeleteConfirm();
    backupMutation({delete:target, csrf:$scope.backupCsrf}).then(function(response) {
      $scope.backupBusy = false;
      if (backupResult(response.data)) { $scope.restoring = 0; $scope.reload(); }
    }, function(response) {
      $scope.backupBusy = false;
      backupResult(response.data);
    });
  };

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function' && typeof $scope.$on === 'function') {
    var onBackupKeyDown = function(e) {
      if ((e.key === 'Escape' || e.keyCode === 27) && ($scope.bsBackupDeleteConfirm || $scope.bsBackupRestoreConfirm)) {
        $scope.$apply(function() { clearDeleteConfirm(); });
      }
    };
    document.addEventListener('keydown', onBackupKeyDown);
    $scope.$on('$destroy', function() {
      document.removeEventListener('keydown', onBackupKeyDown);
    });
  }

  $scope.bsRenameBackup = function() {
    var sel = $scope.backups[$scope.restoring];
    if (!sel || $scope.backupBusy || !$scope.backupCsrf) return;
    clearDeleteConfirm();
    var newName = ($scope.renameInput || '').trim();
    if (!newName) {
      Alertify.log.create('danger', 'Rename: name cannot be empty');
      return;
    }
    if (newName === sel.dir) {
      return;  // no-op
    }
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(newName)) {
      Alertify.log.create('danger',
        'Rename: only letters, numbers, dot, dash, underscore (max 64 chars)');
      return;
    }
    $scope.backupBusy = true;
    backupMutation({rename:sel.dir, to:newName, csrf:$scope.backupCsrf}).then(function(response) {
      $scope.backupBusy = false;
      if (backupResult(response.data)) $scope.reload();
    }, function(response) {
      $scope.backupBusy = false;
      backupResult(response.data);
    });
  };

  $scope.reload();
});



function GetDateTime() {
  var now = new Date();
  return [[now.getFullYear(),AddZero(now.getMonth() + 1),AddZero(now.getDate())].join(''), [AddZero(now.getHours()), AddZero(now.getMinutes())].join('')].join('-');
}

function AddZero(num) {
  return (num >= 0 && num < 10) ? '0' + num : num + '';
}
