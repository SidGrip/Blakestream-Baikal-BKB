/* Dismiss action tooltips without moving keyboard focus. */
(function () {
    'use strict';

    var overflowTip;
    var overflowLabel;
    var overflowTrigger;

    function actionTip(target) {
        return target && target.closest ? target.closest('button.bs-tip, a.bs-tip') : null;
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
    }

    document.addEventListener('mouseover', function (event) {
        var label = event.target.closest('[data-bs-overflow-tip]');
        if (label) showOverflowTip(label, label);
    });
    document.addEventListener('focusin', function (event) {
        var trigger = event.target;
        if (!trigger.matches(':focus-visible')) return;
        var label = trigger.matches('[data-bs-overflow-tip], .bs-pool-category-toggle') &&
            (trigger.hasAttribute('data-bs-overflow-tip') ? trigger : trigger.querySelector('[data-bs-overflow-tip]'));
        if (label) showOverflowTip(label, trigger);
    });
    function exitOverflowTip(event) {
        if (overflowTrigger && overflowTrigger.contains(event.target) &&
            !overflowTrigger.contains(event.relatedTarget)) hideOverflowTip();
    }
    document.addEventListener('mouseout', exitOverflowTip);
    document.addEventListener('focusout', exitOverflowTip);
    document.addEventListener('click', hideOverflowTip);
    document.addEventListener('scroll', hideOverflowTip, true);
    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') hideOverflowTip();
    });
    window.addEventListener('resize', hideOverflowTip);
})();
