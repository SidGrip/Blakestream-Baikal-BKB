'use strict';

/* Directives */

// Highcharts treats incoming ms as UTC; BlakestreamTZ does the per-tick
// formatting in the user's selected zone (handles DST correctly).
if (typeof Highcharts !== 'undefined' && Highcharts.setOptions) {
  Highcharts.setOptions({global: {useUTC: true}});
}

angular.module('Scripta.directives', [])

// Sets background color by interpolating between green and red.
// Thinking about oth interpolation functions or maybe more colors
.directive('statusItem', function() {
  return function(scope, element, attrs) {
    var i=attrs.statusItem;
    var g=attrs.good; // Threshold good: green
    var b=attrs.bad; // Threshold bad: red

    function update(){
      var x=2*(i-g)/(b-g);
      x= x<0 ?0:x;
      x= x>2 ?2:x;
      element.css('background',(b==g)?'#666':'rgb('+Math.round(Math.min(x, 1)*(217-92)+92)+','+Math.round((2 - Math.max(x, 1)) * (184-83)+83)+',85)');
      element.css('color','#fff');
    }

    scope.$watch(attrs.good,       function(v) {g=v;update();});
    scope.$watch(attrs.bad,        function(v) {b=v;update();});
    scope.$watch(attrs.statusItem, function(v) {i=v;update();});
  }
})
// Toggles .active based on $location.path()
.directive('menuActive', function($rootScope,$location) {
  return function(scope, element, attrs) {
    $rootScope.$on('$routeChangeStart', function (event, next, current) {
      (element.children()[0].hash === '#'+$location.path()) ? element.addClass('active') : element.removeClass('active');
    });
  }
})

.directive('graphLive', function () {
  return {
    restrict: 'C',
    scope: {
      live: '='
    },
    controller: function ($scope, $element, $attrs) {
    },
    link: function (scope, element, attrs) {
      var chart = new Highcharts.Chart({
        chart: {
          renderTo: attrs.id,
          type: 'areaspline',
          spacingLeft: 0,
          spacingRight: 0
        },
        colors:   ['rgb(0,0,0)'],
        legend:   {enabled: false},
        subtitle: {text: ''},
        title: {
          text: 'Hashrate',
          align: 'center',
          verticalAlign: 'bottom',
        },
        xAxis: {
          type: 'datetime',
          minPadding: 0,
          maxPadding: 0,
          tickPixelInterval: 120
        },
        yAxis: {
          tickPixelInterval: 30,
          title: {
            text: ''
          },
          opposite: true
        },
        tooltip: {
          formatter: function() {
            var hs=this.y/1000,h=this.y+' ';
            if(hs > 10){h=hs.toPrecision(4)+' k';}hs/=1000;
            if(hs > 10){h=hs.toPrecision(4)+' M';}hs/=1000;
            if(hs > 10){h=hs.toPrecision(4)+' G';}hs/=1000;
            if(hs > 10){h=hs.toPrecision(4)+' T';}
            return BlakestreamTZ.format(this.x, 'yyyy-MM-dd HH:mm:ss') +'<br/>'+ h +'h/s';
          }
        },
        plotOptions: {
          areaspline: {
            fillOpacity: 0.1,
            marker: {
              enabled: false,
              states: {
                hover: {
                  enabled: true
                }
              }
            }
          }
        },
        series: [{
          name: 'hashrate',
          data: [[Date.now(),0]]
        }]
      });

var liveTrack=0;
scope.$watch('live', function (newlist) {
  var n=angular.copy(newlist);
  if(!n || !n.length)return;
  if(liveTrack<2){
    chart.series[0].setData(n);
  }
  else{
    chart.series[0].addPoint(n[n.length-1],true,n.length<chart.pointCount);
  }
  liveTrack=n.length;
}, true);
}
}
})

// Per-board hashrate areaspline. Rebuilds on theme toggle for clean colors.
.directive('bsHashrateChart', function () {
  var WINDOW_HOURS = {hour: 1, day: 24, week: 168};
  function chartTheme() {
    var dark = document.body && document.body.classList &&
               document.body.classList.contains('bs-dark');
    if (dark) {
      return {
        line:        '#4fc3f7',
        fillTop:     'rgba(79, 195, 247, 0.28)',
        fillBottom:  'rgba(79, 195, 247, 0.01)',
        axisLine:    'rgba(130, 175, 224, 0.24)',
        gridLine:    'rgba(130, 175, 224, 0.12)',
        labelColor:  '#98adc4',
        tooltipBg:   'rgba(16, 26, 40, 0.94)',
        tooltipText: '#eaf2fb'
      };
    }
    return {
      line:        '#4fc3f7',
      fillTop:     'rgba(2, 132, 199, 0.22)',
      fillBottom:  'rgba(2, 132, 199, 0.01)',
      axisLine:    'rgba(15, 35, 68, 0.16)',
      gridLine:    'rgba(15, 35, 68, 0.08)',
      labelColor:  '#54667b',
      tooltipBg:   'rgba(255, 255, 255, 0.95)',
      tooltipText: '#132032'
    };
  }
  return {
    restrict: 'A',
    scope: {
      boardData: '=',
      range: '@',
      experimental: '='
    },
    link: function (scope, element, attrs) {
      var chart = null;
      var rangeName = function () {
        var r = scope.boardData && scope.boardData.range ? scope.boardData.range : 'hour';
        return WINDOW_HOURS[r] ? r : 'hour';
      };
      var samplesInRange = function () {
        if (!scope.boardData) return [];
        var samples = (scope.experimental ? scope.boardData.accepted_samples : scope.boardData.samples) || [];
        var hours = WINDOW_HOURS[rangeName()];
        var cutoff = (Math.floor(Date.now() / 1000) - hours * 3600);
        var out = [];
        for (var i = 0; i < samples.length; i++) {
          var s = samples[i];
          if (s && s[0] >= cutoff) out.push([s[0] * 1000, s[1]]);
        }
        return out;
      };
      var rangeBounds = function () {
        var hours = WINDOW_HOURS[rangeName()];
        var now = Date.now();
        return {min: now - hours * 3600 * 1000, max: now};
      };
      var build = function () {
        var data = samplesInRange();
        var b = rangeBounds();
        if (chart) {
          chart.xAxis[0].setExtremes(b.min, b.max, false, false);
          chart.series[0].setData(data, true);
          return;
        }
        var t = chartTheme();
        chart = new Highcharts.Chart({
          chart: {
            renderTo: element[0],
            type: 'areaspline',
            backgroundColor: 'transparent',
            spacingLeft: 0,
            spacingRight: 0,
            spacingTop: 4,
            spacingBottom: 2,
            height: 150
          },
          colors: [t.line],
          credits: {enabled: false},
          legend: {enabled: false},
          title: {text: ''},
          subtitle: {text: ''},
          xAxis: {
            type: 'datetime',
            min: b.min,
            max: b.max,
            minPadding: 0,
            maxPadding: 0,
            tickPixelInterval: 100,
            lineColor: t.axisLine,
            tickColor: t.axisLine,
            labels: {
              style: {color: t.labelColor, fontSize: '10px'},
              formatter: function () {
                var range = WINDOW_HOURS[rangeName()];
                var fmt = (range <= 1) ? 'HH:mm' : (range <= 24) ? 'HH:mm' : 'yyyy-MM-dd';
                return BlakestreamTZ.format(this.value, fmt);
              }
            }
          },
          yAxis: {
            min: 0,
            tickPixelInterval: 35,
            title: {text: ''},
            gridLineColor: t.gridLine,
            labels: {
              style: {color: t.labelColor, fontSize: '10px'},
              formatter: function () {
                var v = this.value;
                if (v >= 1000) return (v / 1000).toFixed(1) + ' GH';
                return v + ' MH';
              }
            },
            opposite: true
          },
          tooltip: {
            backgroundColor: t.tooltipBg,
            borderColor: t.line,
            borderRadius: 7,
            borderWidth: 1,
            shadow: false,
            padding: 10,
            style: {color: t.tooltipText},
            formatter: function () {
              var v = this.y;
              var unit = ' MH/s';
              if (v >= 1000) { v = (v / 1000).toFixed(2); unit = ' GH/s'; }
              else { v = v.toFixed(0); }
              return BlakestreamTZ.format(this.x, 'yyyy-MM-dd HH:mm') + '<br/>' +
                (scope.experimental ? 'Accepted 15m: ' : 'Model: ') + '<b>' + v + unit + '</b>';
            }
          },
          plotOptions: {
            areaspline: {
              fillColor: {
                linearGradient: {x1: 0, y1: 0, x2: 0, y2: 1},
                stops: [
                  [0, t.fillTop],
                  [1, t.fillBottom]
                ]
              },
              lineWidth: 2,
              marker: {enabled: false, states: {hover: {enabled: true, radius: 3}}}
            }
          },
          series: [{name: 'Board ' + (scope.boardData ? scope.boardData.id : ''), data: data}]
        });
      };

      var rebuild = function () {
        if (chart) { chart.destroy(); chart = null; }
        build();
      };

      scope.$watch('boardData.samples', build);
      scope.$watch('boardData.accepted_samples', build);
      scope.$watch('experimental', rebuild);
      scope.$watch('boardData.range', build);
      scope.$on('bsTzChanged', function () { if (chart) build(); });

      var onThemeChanged = function () { rebuild(); };
      window.addEventListener('bsThemeChanged', onThemeChanged);

      scope.$on('$destroy', function () {
        window.removeEventListener('bsThemeChanged', onThemeChanged);
        if (chart) { chart.destroy(); chart = null; }
      });
    }
  };
})

// Auto-scroll a <pre> log pane to the bottom whenever its content changes,
// unless the user has scrolled up (then we hold position so they can read).
// Pass an expression that evaluates to true while polling is active; when
// it goes false (paused), we stop forcing the scroll.
.directive('bsAutoScroll', function () {
  return {
    restrict: 'A',
    link: function (scope, element, attrs) {
      var el = element[0];
      var stickToBottom = true;
      el.addEventListener('scroll', function () {
        var atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 8;
        stickToBottom = atBottom;
      });
      scope.$watch(function () { return el.textContent.length; }, function () {
        var active = scope.$eval(attrs.bsAutoScroll);
        if (active !== false && stickToBottom) {
          el.scrollTop = el.scrollHeight;
        }
      });
    }
  };
});

angular.module('Scripta.directives').directive('bsPoolCategoriesFit', ['$window', function($window) {
  return function(scope, element, attrs) {
    var list = element[0];
    var frame = null;
    var observer;
    var mutObserver;
    var minimumHeight = 160;
    var gapAboveFooter = 14;

    function fit() {
      frame = null;
      if (!list.getClientRects().length) return;
      var doc = $window.document;
      var footer = doc && doc.querySelector ? doc.querySelector('footer') : null;
      var footerHeight = footer ? Math.ceil(footer.getBoundingClientRect().height) : 38;
      var bottomChrome = 0;
      if ($window.getComputedStyle && list.parentNode) {
        var parentStyle = $window.getComputedStyle(list.parentNode);
        bottomChrome += (parseFloat(parentStyle.paddingBottom) || 0) + (parseFloat(parentStyle.borderBottomWidth) || 0);
      }
      var card = list.closest ? list.closest('.bs-ui-card') : null;
      if (card) bottomChrome += 2;
      var pageTop = list.getBoundingClientRect().top + $window.pageYOffset;
      var availableHeight = Math.floor($window.innerHeight - pageTop - footerHeight - bottomChrome - gapAboveFooter);
      var maxPx = Math.max(minimumHeight, availableHeight);
      var height = maxPx + 'px';
      if (list.style.getPropertyValue('--bs-pool-categories-height') !== height) {
        list.style.setProperty('--bs-pool-categories-height', height);
      }
      // Clear stale scroll offset and sticky scrollbar gutter when removing
      // categories or pools shrinks content back below maxPx.
      if (list.scrollHeight <= maxPx && list.scrollTop > 0) {
        list.scrollTop = 0;
      }
      if (list.offsetWidth > list.clientWidth && list.scrollHeight <= maxPx) {
        list.style.overflowY = 'hidden';
        void list.offsetHeight;
        list.style.overflowY = '';
      }
    }

    function scheduleFit() {
      if (frame === null) frame = $window.requestAnimationFrame(fit);
    }

    $window.addEventListener('resize', scheduleFit);
    if ($window.ResizeObserver) {
      observer = new $window.ResizeObserver(scheduleFit);
      observer.observe(list.parentNode);
      var docEl = $window.document;
      var headerEl = docEl && docEl.querySelector ? docEl.querySelector('header.main-header') : null;
      var footerEl = docEl && docEl.querySelector ? docEl.querySelector('footer') : null;
      if (headerEl) observer.observe(headerEl);
      if (footerEl) observer.observe(footerEl);
    }
    if ($window.MutationObserver) {
      mutObserver = new $window.MutationObserver(scheduleFit);
      mutObserver.observe(list, {childList: true, subtree: true});
    }
    scope.$watch('bsMinerTab', scheduleFit);
    scope.$watch('savedPools.categories.length', scheduleFit);
    scope.$watch('bsCollapsedPoolCategories', scheduleFit, true);
    scope.$watch(attrs.ngShow, scheduleFit);
    scope.$on('$destroy', function() {
      $window.removeEventListener('resize', scheduleFit);
      if (observer) observer.disconnect();
      if (mutObserver) mutObserver.disconnect();
      if (frame !== null) $window.cancelAnimationFrame(frame);
    });
  };
}]);

angular.module('Scripta.directives').directive('bsPoolChoiceHeadings', function() {
  return function(scope, element, attrs) {
    var select = element[0];
    scope.$watch(attrs.bsPoolChoiceHeadings, function(choices) {
      scope.$evalAsync(function() {
        angular.forEach(select.options, function(option) {
          if (!/^\d+$/.test(option.value)) return;
          var heading = !!(choices[option.value] && choices[option.value].heading);
          option.disabled = heading;
          option.classList.toggle('bs-pool-algo-heading', heading);
        });
      });
    });
  };
});

// Angular 1.1.5 has no ngBlur directive.
angular.module('Scripta.directives').directive('bsCommitOnBlur', function() {
  return function(scope, element, attrs) {
    var handler = function() {
      scope.$apply(function() { scope.$eval(attrs.bsCommitOnBlur); });
    };
    element.on('blur', handler);
    scope.$on('$destroy', function() { element.off('blur', handler); });
  };
});

// bsRange: make <input type="range"> reliably two-way bind on drag under the
// ancient AngularJS 1.1.5 (which has no native range-input handling). Updates
// the model on every 'input' (live drag) and 'change' (release).
angular.module('Scripta.directives').directive('bsRange', function() {
  return {
    restrict: 'A',
    require: 'ngModel',
    link: function(scope, element, attrs, ngModel) {
      var safeApply = function(fn) {
        var phase = scope.$root && scope.$root.$$phase;
        if (scope.$$phase || phase) { fn(); } else { scope.$apply(fn); }
      };
      var handler = function() {
        safeApply(function() { ngModel.$setViewValue(element.val()); });
      };
      element.on('input', handler);
      element.on('change', handler);
      scope.$on('$destroy', function() {
        element.off('input', handler);
        element.off('change', handler);
      });
    }
  };
});

// Inline confirmation flip focus manager: focuses Cancel when an inline flip
// opens, and returns focus to the triggering control when it closes (or on Escape).
function bsAttachFlipFocus($timeout, scope, element) {
  var el = element && element[0];
  if (!el || typeof document === 'undefined') return;
  var prevTrigger = null;
  var wasFlipped = !!(el.classList && el.classList.contains('is-flipped'));
  var focusTimer = null;

  var flipFocusDelay = function() {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      try {
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return 0;
      } catch (e) {}
    }
    if (el.classList) {
      if (el.classList.contains('bs-clock-flip-panel')) return 430;
      if (el.classList.contains('bs-card-flip')) return 430;
      if (el.classList.contains('bs-history-flip')) return 350;
      if (el.classList.contains('bs-inline-row-flip')) return 350;
    }
    return 310;
  };

  var userMovedFocusAway = function(origin) {
    var active = document.activeElement;
    if (!active || active === document.body || active === document.documentElement) return false;
    if (active === origin) return false;
    return true;
  };

  var BACK_FACE_SELECTOR = '.bs-history-flip-back, .bs-inline-row-flip-back, .bs-card-flip-back, .bs-clock-flip-back, .bs-pool-category-flip-back, .bs-pool-category-face-back, .bs-feature-flip-back';
  var FRONT_FACE_SELECTOR = '.bs-history-flip-front, .bs-inline-row-flip-front, .bs-card-flip-front, .bs-clock-flip-front, .bs-pool-category-flip-front, .bs-pool-category-face-front, .bs-feature-flip-front';
  function matchEl(node, selector) {
    if (!node || node.nodeType !== 1) return false;
    var fn = node.matches || node.msMatchesSelector || node.webkitMatchesSelector;
    return typeof fn === 'function' ? fn.call(node, selector) : false;
  }
  function findOwnFlipFace(root, selector) {
    if (!root) return null;
    var inner = null;
    if (root.children) {
      for (var i = 0; i < root.children.length; i++) {
        var child = root.children[i];
        if (child && child.className && /flip-inner/.test(String(child.className))) {
          inner = child;
          break;
        }
      }
    }
    var container = inner || root;
    if (container && container.children) {
      for (var j = 0; j < container.children.length; j++) {
        if (matchEl(container.children[j], selector)) return container.children[j];
      }
    }
    return root.querySelector ? root.querySelector(selector) : null;
  }

  var handleFlipState = function(isFlipped) {
    if (isFlipped === wasFlipped) return;
    wasFlipped = isFlipped;
    if (focusTimer) {
      $timeout.cancel(focusTimer);
      focusTimer = null;
    }
    var delay = flipFocusDelay();
    if (isFlipped) {
      prevTrigger = (document.activeElement && document.activeElement !== document.body)
        ? document.activeElement : null;
      var openOrigin = prevTrigger;
      focusTimer = $timeout(function() {
        focusTimer = null;
        if (!el.classList || !el.classList.contains('is-flipped')) return;
        if (userMovedFocusAway(openOrigin)) return;
        var back = findOwnFlipFace(el, BACK_FACE_SELECTOR);
        if (!back) return;
        var buttons = back.querySelectorAll('button:not([disabled])');
        var cancelBtn = null;
        for (var i = 0; i < buttons.length; i++) {
          if (/^\s*cancel\s*$/i.test(buttons[i].textContent || '')) {
            cancelBtn = buttons[i];
            break;
          }
        }
        if (!cancelBtn && buttons.length) cancelBtn = buttons[0];
        if (!cancelBtn) cancelBtn = back.querySelector('input:not([disabled]):not([type="hidden"])');
        if (cancelBtn && typeof cancelBtn.focus === 'function') {
          cancelBtn.focus();
        }
      }, delay, false);
    } else {
      var target = prevTrigger;
      var closeOrigin = document.activeElement;
      prevTrigger = null;
      focusTimer = $timeout(function() {
        focusTimer = null;
        if (el.classList && el.classList.contains('is-flipped')) return;
        if (userMovedFocusAway(closeOrigin)) return;
        if (target && document.body && document.body.contains(target) &&
            !target.disabled && typeof target.focus === 'function') {
          target.focus();
          return;
        }
        var front = findOwnFlipFace(el, FRONT_FACE_SELECTOR);
        var fallback = front && front.querySelector('button:not([disabled]), input:not([disabled]):not([type="hidden"]), a[href]');
        if (fallback && typeof fallback.focus === 'function') {
          fallback.focus();
        }
      }, delay, false);
    }
  };

  scope.$watch(function() {
    return !!(el.classList && el.classList.contains('is-flipped'));
  }, handleFlipState);

  scope.$on('$destroy', function() {
    if (focusTimer) {
      $timeout.cancel(focusTimer);
      focusTimer = null;
    }
    prevTrigger = null;
  });
}

angular.module('Scripta.directives')
.directive('bsHistoryFlip', function($timeout) {
  return {
    restrict: 'C',
    link: function(scope, element) { bsAttachFlipFocus($timeout, scope, element); }
  };
})
.directive('bsInlineRowFlip', function($timeout) {
  return {
    restrict: 'C',
    link: function(scope, element) { bsAttachFlipFocus($timeout, scope, element); }
  };
})
.directive('bsCardFlip', function($timeout) {
  return {
    restrict: 'C',
    link: function(scope, element) { bsAttachFlipFocus($timeout, scope, element); }
  };
})
.directive('bsClockFlip', function($timeout) {
  return {
    restrict: 'C',
    link: function(scope, element) { bsAttachFlipFocus($timeout, scope, element); }
  };
})
.directive('bsClockFlipPanel', function($timeout) {
  return {
    restrict: 'C',
    link: function(scope, element) { bsAttachFlipFocus($timeout, scope, element); }
  };
})
.directive('bsPoolCategoryFlip', function($timeout) {
  return {
    restrict: 'C',
    link: function(scope, element) { bsAttachFlipFocus($timeout, scope, element); }
  };
})
.directive('bsFeatureFlip', function($timeout) {
  return {
    restrict: 'C',
    link: function(scope, element) { bsAttachFlipFocus($timeout, scope, element); }
  };
})
.directive('bsColorInput', function() {
  return {
    restrict: 'A',
    require: 'ngModel',
    link: function(scope, element, attrs, ngModel) {
      var normalizeHex = function(raw) {
        var val = String(raw || '').trim().toLowerCase();
        return /^#[0-9a-f]{6}$/.test(val) ? val : undefined;
      };
      ngModel.$parsers.push(function(val) {
        return normalizeHex(val);
      });
      var syncFromDom = function() {
        var val = normalizeHex(element.val());
        if (!val || val === ngModel.$viewValue) return;
        var phase = scope.$root && scope.$root.$$phase;
        if (scope.$$phase || phase) ngModel.$setViewValue(val);
        else scope.$apply(function() { ngModel.$setViewValue(val); });
      };
      ngModel.$render = function() {
        var v = normalizeHex(ngModel.$viewValue);
        if (v && element.val() !== v) {
          element.val(v);
        }
      };
      scope.$evalAsync(function() { ngModel.$render(); });
      element.on('change', syncFromDom);
      scope.$on('$destroy', function() {
        element.off('change', syncFromDom);
      });
    }
  };
})
.directive('bsCategorySelectColors', function() {
  return function(scope, element, attrs) {
    var select = element[0];
    if (!select) return;
    var colorSelf = attrs.bsSelectColorSelf === 'true';

    var currentDark = function() {
      if (typeof window !== 'undefined' && typeof window.bsIsDarkTheme === 'function') {
        return window.bsIsDarkTheme();
      }
      return !!(typeof document !== 'undefined' && document.body && document.body.classList &&
                document.body.classList.contains('bs-dark'));
    };

    var toDisplayColor = function(rawHex, isDark) {
      if (!rawHex) return '';
      if (typeof window !== 'undefined' && typeof window.bsAccessibleCategoryColor === 'function') {
        return window.bsAccessibleCategoryColor(rawHex, isDark);
      }
      return rawHex;
    };

    var resolveRawColor = function(item, idx) {
      if (!item) return '';
      if (typeof item.color === 'string' && /^#[0-9a-f]{6}$/i.test(item.color.trim())) {
        return item.color.trim().toLowerCase();
      }
      if (typeof scope.bsCategoryColor === 'function') {
        return item.id ? scope.bsCategoryColor(item) : scope.bsCategoryColor(item, idx);
      }
      return '';
    };

    var applyColors = function() {
      var list = scope.$eval(attrs.bsCategorySelectColors);
      if (!angular.isArray(list)) list = [];
      var isDark = currentDark();
      var groupColors = Object.create(null);
      for (var i = 0; i < list.length; i++) {
        var item = list[i];
        if (item && item.group && item.groupColor && !groupColors[item.group]) {
          groupColors[item.group] = toDisplayColor(item.groupColor, isDark);
        }
      }
      var selectedColor = '';
      var opts = select.options || [];
      for (var j = 0; j < opts.length; j++) {
        var opt = opts[j];
        var col = '';
        if (/^\d+$/.test(opt.value)) {
          var idx = parseInt(opt.value, 10);
          col = toDisplayColor(resolveRawColor(list[idx], idx), isDark);
        }
        opt.style.color = col;
        if (opt.selected) selectedColor = col;
      }
      var groups = select.querySelectorAll('optgroup');
      for (var g = 0; g < groups.length; g++) {
        var lbl = groups[g].getAttribute('label') || '';
        groups[g].style.color = groupColors[lbl] || '';
      }
      if (colorSelf) {
        select.style.color = selectedColor;
      }
    };

    var schedule = function() {
      scope.$evalAsync(applyColors);
    };

    var onThemeChanged = function() {
      applyColors();
    };

    scope.$watch(function() {
      var list = scope.$eval(attrs.bsCategorySelectColors);
      var sel = attrs.ngModel ? scope.$eval(attrs.ngModel) : '';
      var themeKey = currentDark() ? 'D' : 'L';
      if (!angular.isArray(list)) return themeKey + ':0:' + sel;
      var parts = [themeKey, list.length, sel == null ? '' : String(sel)];
      for (var i = 0; i < list.length; i++) {
        var it = list[i];
        var key = it ? ((it.id || it.value || '') + ':' + (it.group || '')) : '';
        parts.push(key + ':' + resolveRawColor(it, i));
      }
      return parts.join('|');
    }, schedule);

    element.on('change', schedule);
    if (typeof window !== 'undefined' && window.addEventListener) {
      window.addEventListener('bsThemeChanged', onThemeChanged);
    }
    scope.$on('$destroy', function() {
      element.off('change', schedule);
      if (typeof window !== 'undefined' && window.removeEventListener) {
        window.removeEventListener('bsThemeChanged', onThemeChanged);
      }
    });
  };
})
.directive('bsDisableOptions', function() {
  return function(scope, element, attrs) {
    var select = element[0];
    if (!select) return;
    var applyDisabled = function() {
      var list = scope.$eval(attrs.bsDisableOptions);
      if (!angular.isArray(list)) list = [];
      var opts = select.options || [];
      for (var j = 0; j < opts.length; j++) {
        var opt = opts[j];
        if (/^\d+$/.test(opt.value)) {
          var idx = parseInt(opt.value, 10);
          opt.disabled = !!(list[idx] && list[idx].disabled);
        } else {
          opt.disabled = false;
        }
      }
    };
    var schedule = function() {
      scope.$evalAsync(applyDisabled);
    };
    scope.$watch(function() {
      var list = scope.$eval(attrs.bsDisableOptions);
      var sel = attrs.ngModel ? scope.$eval(attrs.ngModel) : '';
      var optLen = select.options ? select.options.length : 0;
      if (!angular.isArray(list)) return '0:' + optLen + ':' + sel;
      var parts = [list.length, optLen, sel == null ? '' : String(sel)];
      for (var i = 0; i < list.length; i++) {
        var it = list[i];
        parts.push(it ? ((it.id || '') + ':' + (it.disabled ? '1' : '0') + ':' + (it.active ? '1' : '0')) : '');
      }
      return parts.join('|');
    }, schedule);
    element.on('change', schedule);
    scope.$on('$destroy', function() {
      element.off('change', schedule);
    });
  };
});
