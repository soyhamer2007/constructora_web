/* Fit complete metric values to their cards, including live and filtered totals. */
(() => {
  'use strict';
  const root = document.getElementById('app-content');
  if (!root) return;
  const selector = '.ui-kpi > strong, .dash-kpi-value, .dash-finance-values strong, .office-value';
  const pending = new Set();
  const registered = new WeakSet();
  const widths = new WeakMap();
  const print = window.matchMedia('print');
  let frame = 0;

  function fit(value) {
    if (!value.isConnected || !value.clientWidth || print.matches) return;
    value.style.removeProperty('--fitted-font-size');
    value.classList.remove('metric-wrap');
    const available = value.clientWidth;
    const base = parseFloat(getComputedStyle(value).fontSize);
    const range = document.createRange();
    range.selectNodeContents(value);
    const required = range.getBoundingClientRect().width;
    if (required > available) {
      const size = Math.max(14, Math.floor(base * available / required * 10) / 10);
      value.style.setProperty('--fitted-font-size', `${size}px`);
    }
    // Exceptionally large totals remain fully visible on multiple lines.
    if (value.scrollWidth > available + 1) value.classList.add('metric-wrap');
  }
  function queue(value) {
    pending.add(value);
    if (!frame) frame = requestAnimationFrame(() => {
      frame = 0;
      pending.forEach(fit);
      pending.clear();
    });
  }
  const resize = typeof ResizeObserver === 'function' ? new ResizeObserver(entries => {
    entries.forEach(({target, contentRect}) => {
      if (widths.get(target) !== contentRect.width) {
        widths.set(target, contentRect.width);
        queue(target);
      }
    });
  }) : null;
  function register(value) {
    if (registered.has(value)) return;
    registered.add(value);
    value.dataset.fitValue = '';
    resize?.observe(value);
    queue(value);
  }
  function discover(node) {
    if (!(node instanceof Element)) return;
    if (node.matches(selector)) register(node);
    node.querySelectorAll(selector).forEach(register);
  }
  discover(root);
  new MutationObserver(records => records.forEach(record => {
    const target = record.target instanceof Element ? record.target : record.target.parentElement;
    const value = target?.closest(selector);
    if (value) queue(value);
    record.addedNodes.forEach(discover);
    record.removedNodes.forEach(node => {
      if (!(node instanceof Element)) return;
      if (node.matches(selector)) { resize?.unobserve(node); registered.delete(node); }
      node.querySelectorAll(selector).forEach(value => { resize?.unobserve(value); registered.delete(value); });
    });
  })).observe(root, {childList: true, subtree: true, characterData: true});
  if (!resize) window.addEventListener('resize', () => root.querySelectorAll(selector).forEach(queue));
  window.addEventListener('afterprint', () => root.querySelectorAll(selector).forEach(queue));
})();
