/* Dismiss action tooltips without moving keyboard focus. */
(function () {
    'use strict';

    var overflowTip;
    var overflowLabel;
    var overflowTrigger;
    var poolTip;
    var poolTrigger;
    var tableTip;
    var tableTrigger;
    var savedTitleEl;
    var savedTitleText;
    var tipObserver = null;

    function isConnectedTrigger(el) {
        return !!(el && document.body && document.body.contains(el));
    }

    function stopTipObserverIfIdle() {
        if (!overflowTip && !poolTip && !tableTip && tipObserver) {
            try { tipObserver.disconnect(); } catch (e) {}
            tipObserver = null;
        }
    }

    function pruneDetachedTips() {
        if (overflowTrigger && !isConnectedTrigger(overflowTrigger)) hideOverflowTip();
        if (poolTrigger && !isConnectedTrigger(poolTrigger)) hidePoolTip();
        if (tableTrigger && !isConnectedTrigger(tableTrigger)) hideTableTip();
        stopTipObserverIfIdle();
    }

    function startTipObserver() {
        if (tipObserver || typeof MutationObserver !== 'function' || !document.body) return;
        try {
            tipObserver = new MutationObserver(pruneDetachedTips);
            tipObserver.observe(document.body, {childList: true, subtree: true});
        } catch (e) {
            tipObserver = null;
        }
    }

    function hideAllTips() {
        hideOverflowTip();
        hidePoolTip();
        hideTableTip();
    }

    if (document.documentElement && document.documentElement.classList) {
        document.documentElement.classList.add('bs-pool-text-js');
    }

    function actionTip(target) {
        return target && target.closest ? target.closest('button.bs-tip, a.bs-tip') : null;
    }

    function tableScrollTip(target) {
        if (!target || !target.closest) return null;
        var tipEl = target.closest('.bs-tip[data-tip]');
        if (!tipEl || !tipEl.closest) return null;
        if (tipEl.tagName && String(tipEl.tagName).toUpperCase() === 'INPUT') return tipEl;
        if (tipEl.closest('.bs-devices-wrapper, .bs-pools-wrapper, .bs-wifi-list, .bs-storage-tables, .bs-inline-row-flip, .bs-history-confirm-bar, .bs-pool-category-flip')) {
            return tipEl;
        }
        return null;
    }

    function nativeTitleTip(target) {
        if (!target || !target.closest) return null;
        var el = target.closest('[title]');
        if (!el) return null;
        if (el.tagName && String(el.tagName).toUpperCase() === 'IFRAME') return null;
        return el;
    }

    function restoreNativeTitle() {
        if (!savedTitleEl) return;
        try {
            if ((!savedTitleEl.hasAttribute || !savedTitleEl.hasAttribute('title')) && savedTitleEl.setAttribute) {
                savedTitleEl.setAttribute('title', savedTitleText);
            }
        } catch (e) {}
        savedTitleEl = savedTitleText = null;
    }

    function hideTableTip() {
        restoreNativeTitle();
        if (!tableTip) return;
        tableTip.remove();
        tableTip = tableTrigger = null;
        stopTipObserverIfIdle();
    }

    function showTableTip(trigger, fromNativeTitle) {
        if (!trigger || !document.body) return;
        if (trigger === tableTrigger && tableTip) return;
        if (trigger.classList && trigger.classList.contains('bs-tip-dismissed')) return;
        var rawText = '';
        if (trigger.getAttribute) {
            rawText = fromNativeTitle ? (trigger.getAttribute('title') || '') : (trigger.getAttribute('data-tip') || '');
        }
        var text = rawText.trim();
        if (!text) return;

        hideTableTip();
        if (fromNativeTitle) {
            savedTitleEl = trigger;
            savedTitleText = rawText;
            if (trigger.removeAttribute) trigger.removeAttribute('title');
        }
        var margin = 8;
        var bounds = trigger.getBoundingClientRect();
        var viewport = document.documentElement;
        tableTrigger = trigger;
        tableTip = document.createElement('span');
        tableTip.className = 'bs-tip-overlay';
        tableTip.setAttribute('aria-hidden', 'true');
        tableTip.textContent = text;
        tableTip.style.left = '0px';
        tableTip.style.top = '0px';
        document.body.appendChild(tableTip);

        var tipW = tableTip.offsetWidth;
        var tipH = tableTip.offsetHeight;
        var vw = (viewport && viewport.clientWidth) || window.innerWidth || 1024;
        var vh = (viewport && viewport.clientHeight) || window.innerHeight || 768;
        var centerX = bounds.left + (bounds.width / 2) - (tipW / 2);
        var x = Math.max(margin, Math.min(centerX, Math.max(margin, vw - tipW - margin)));
        var y = bounds.top - tipH - margin;
        if (y < margin) y = bounds.bottom + margin;
        y = Math.max(margin, Math.min(y, Math.max(margin, vh - tipH - margin)));
        tableTip.style.left = x + 'px';
        tableTip.style.top = y + 'px';
        startTipObserver();
    }

    document.addEventListener('click', function (event) {
        var tip = actionTip(event.target);
        if (tip) tip.classList.add('bs-tip-dismissed');
    });

    function resetTip(event) {
        var tip = actionTip(event.target);
        if (tip && !tip.contains(event.relatedTarget)) tip.classList.remove('bs-tip-dismissed');
    }

    document.addEventListener('mouseout', resetTip);
    document.addEventListener('focusout', resetTip);

    function hideOverflowTip() {
        if (!overflowTip) return;
        overflowTip.remove();
        overflowTip = overflowLabel = overflowTrigger = null;
        stopTipObserverIfIdle();
    }

    function labelOverflows(label) {
        var lines = label.querySelectorAll('[data-bs-overflow-text]');
        return Array.prototype.some.call(lines.length ? lines : [label], function (line) {
            return line.scrollWidth > line.clientWidth;
        });
    }

    function showOverflowTip(label, trigger) {
        if (label === overflowLabel && trigger === overflowTrigger) return;
        hideOverflowTip();
        if (!label || !labelOverflows(label)) return;
        var text = label.getAttribute('data-bs-overflow-tip').trim();
        if (!text) return;

        var margin = 8;
        var bounds = label.getBoundingClientRect();
        var viewport = document.documentElement;
        overflowLabel = label;
        overflowTrigger = trigger;
        overflowTip = document.createElement('span');
        overflowTip.className = 'bs-tip-overlay';
        overflowTip.setAttribute('aria-hidden', 'true');
        overflowTip.textContent = text;
        overflowTip.style.left = '0';
        overflowTip.style.top = '0';
        document.body.appendChild(overflowTip);

        var x = Math.min(bounds.left, viewport.clientWidth - overflowTip.offsetWidth - margin);
        var y = bounds.top - overflowTip.offsetHeight - margin;
        if (y < margin) y = bounds.bottom + margin;
        overflowTip.style.left = Math.max(margin, x) + 'px';
        overflowTip.style.top = Math.max(margin, Math.min(y, viewport.clientHeight - overflowTip.offsetHeight - margin)) + 'px';
        startTipObserver();
    }

    function hidePoolTip() {
        if (!poolTip) return;
        poolTip.remove();
        poolTip = poolTrigger = null;
        stopTipObserverIfIdle();
    }

    function showPoolTip(trigger) {
        if (!trigger || !document.body) return;
        if (trigger === poolTrigger && poolTip) return;
        var fullEl = trigger.querySelector('.bs-pool-text-full');
        if (!fullEl) return;
        var fullText = (fullEl.textContent || '').trim();
        if (!fullText) return;
        var shortEl = trigger.querySelector('.bs-pool-text-short');
        var shortText = shortEl ? (shortEl.textContent || '').trim() : '';
        var overflows = shortEl ? (shortEl.scrollWidth > shortEl.clientWidth + 1) : true;
        if (!overflows && fullText === shortText) return;

        hidePoolTip();
        var margin = 8;
        var bounds = trigger.getBoundingClientRect();
        var viewport = document.documentElement;
        poolTrigger = trigger;
        poolTip = document.createElement('span');
        poolTip.className = 'bs-pool-text-overlay';
        poolTip.textContent = fullText;
        poolTip.style.left = '0px';
        poolTip.style.top = '0px';
        document.body.appendChild(poolTip);

        var tipW = poolTip.offsetWidth;
        var tipH = poolTip.offsetHeight;
        var maxX = Math.max(margin, viewport.clientWidth - tipW - margin);
        var maxY = Math.max(margin, viewport.clientHeight - tipH - margin);
        var x = Math.max(margin, Math.min(bounds.left, maxX));
        var y = Math.max(margin, Math.min(bounds.top + (bounds.height - tipH) / 2, maxY));
        poolTip.style.left = x + 'px';
        poolTip.style.top = y + 'px';
        startTipObserver();
    }

    document.addEventListener('mouseover', function (event) {
        pruneDetachedTips();
        var label = event.target && event.target.closest ? event.target.closest('[data-bs-overflow-tip]') : null;
        if (label) showOverflowTip(label, label);
        var pool = event.target && event.target.closest ? event.target.closest('.bs-pool-text') : null;
        if (pool) showPoolTip(pool);
        if (tableTrigger && tableTip && tableTrigger.contains && tableTrigger.contains(event.target)) {
            return;
        }
        var tblTip = tableScrollTip(event.target);
        if (tblTip) {
            showTableTip(tblTip, false);
        } else {
            var natTip = nativeTitleTip(event.target);
            if (natTip) showTableTip(natTip, true);
        }
    });
    document.addEventListener('focusin', function (event) {
        var trigger = event.target;
        if (!trigger || !trigger.matches) return;
        if (trigger.matches('.bs-pool-text') && trigger.matches(':focus-visible')) {
            showPoolTip(trigger);
        }
        if (!trigger.matches(':focus-visible')) return;
        var tblTip = tableScrollTip(trigger);
        if (tblTip) {
            showTableTip(tblTip, false);
        } else {
            var natTip = nativeTitleTip(trigger);
            if (natTip) showTableTip(natTip, true);
        }
        var label = trigger.matches('[data-bs-overflow-tip], .bs-pool-category-toggle') &&
            (trigger.hasAttribute('data-bs-overflow-tip') ? trigger : trigger.querySelector('[data-bs-overflow-tip]'));
        if (label) showOverflowTip(label, trigger);
    });
    function exitOverflowTip(event) {
        if (overflowTrigger && overflowTrigger.contains(event.target) &&
            !overflowTrigger.contains(event.relatedTarget)) hideOverflowTip();
        if (poolTrigger && poolTip) {
            var fromPool = poolTrigger.contains(event.target) || poolTip.contains(event.target);
            var toPool = event.relatedTarget && (poolTrigger.contains(event.relatedTarget) || poolTip.contains(event.relatedTarget));
            if (fromPool && !toPool) hidePoolTip();
        }
        if (tableTrigger && tableTrigger.contains(event.target) &&
            !tableTrigger.contains(event.relatedTarget)) hideTableTip();
    }
    document.addEventListener('mouseout', exitOverflowTip);
    document.addEventListener('focusout', exitOverflowTip);
    document.addEventListener('click', function (event) {
        hideOverflowTip();
        hideTableTip();
        if (poolTip && event.target && !poolTip.contains(event.target) && (!poolTrigger || !poolTrigger.contains(event.target))) {
            hidePoolTip();
        }
    });
    document.addEventListener('scroll', hideAllTips, true);
    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') hideAllTips();
    });
    window.addEventListener('resize', hideAllTips);
    window.addEventListener('hashchange', hideAllTips);
    window.addEventListener('popstate', hideAllTips);
})();
