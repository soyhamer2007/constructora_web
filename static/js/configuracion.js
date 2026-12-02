/* Persistent preferences are supplied by Django. Preview never submits a form. */
(() => {
  'use strict';
  const ready = (callback) => document.readyState === 'loading'
    ? document.addEventListener('DOMContentLoaded', callback) : callback();
  ready(() => {
    const body = document.body;
    const preferencesNode = document.getElementById('erp-preferences');
    let preferences = {};
    if (preferencesNode) {
      try { preferences = JSON.parse(preferencesNode.textContent) || {}; }
      catch (_) { /* An invalid preference must not prevent access to settings. */ }
    }
    const themeSelect = document.querySelector('[data-settings-form] select[name="tema"]');
    const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
    const validTheme = (value) => ['claro', 'oscuro', 'automatico'].includes(value) ? value : 'claro';
    let selectedTheme = validTheme(preferences.tema);
    const savedTheme = selectedTheme;
    const applyTheme = () => {
      body.dataset.theme = selectedTheme === 'automatico'
        ? (systemTheme.matches ? 'oscuro' : 'claro') : selectedTheme;
      body.dataset.themePreference = selectedTheme;
    };
    applyTheme();
    systemTheme.addEventListener('change', () => { if (selectedTheme === 'automatico') applyTheme(); });
    if (preferencesNode) {
      const hasSidebar = Boolean(document.getElementById('app-sidebar')) && !body.classList.contains('app-module');
      body.classList.toggle('app-sidebar-compact', preferences.compact === true && hasSidebar);
      body.classList.toggle('table-compact', preferences.dense === true);
      body.dataset.pageSize = ['10', '25', '50', '100'].includes(String(preferences.pageSize)) ? String(preferences.pageSize) : '10';
    }
    themeSelect?.addEventListener('change', () => {
      selectedTheme = validTheme(themeSelect.value);
      applyTheme();
      const note = document.querySelector('[data-theme-preview-note]');
      if (note) note.hidden = selectedTheme === savedTheme;
    });

    const enhanceFields = (root) => {
      root.querySelectorAll('.settings-switch input[type="checkbox"]').forEach((input) => input.setAttribute('role', 'switch'));
      root.querySelectorAll('.settings-field--error').forEach((field) => {
        const error = field.querySelector('.settings-field-error[id]');
        field.querySelectorAll('input, select, textarea').forEach((input) => {
          input.setAttribute('aria-invalid', 'true');
          if (error) {
            const descriptions = new Set((input.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean));
            descriptions.add(error.id);
            input.setAttribute('aria-describedby', [...descriptions].join(' '));
          }
        });
      });
    };
    enhanceFields(document);
    document.querySelector('[data-error-summary]')?.focus();

    document.querySelectorAll('[data-catalog]').forEach((catalog) => {
      const list = catalog.querySelector('[data-catalog-list]');
      const template = catalog.querySelector('[data-catalog-template]');
      const button = catalog.querySelector('[data-catalog-add]');
      const total = document.getElementById(`id_${catalog.dataset.prefix}-TOTAL_FORMS`);
      const maxInput = document.getElementById(`id_${catalog.dataset.prefix}-MAX_NUM_FORMS`);
      if (!list || !template || !button || !total) return;
      const max = Number(maxInput?.value) || 1000;
      button.hidden = false;
      button.disabled = Number(total.value) >= max;
      button.addEventListener('click', () => {
        const index = Number(total.value);
        if (!Number.isSafeInteger(index) || index < 0 || index >= max) return;
        const fragmentTemplate = document.createElement('template');
        fragmentTemplate.innerHTML = template.innerHTML.replaceAll('__prefix__', String(index));
        const row = fragmentTemplate.content.querySelector('[data-catalog-row]');
        if (!row) return;
        const number = row.querySelector('[data-catalog-number]');
        if (number) number.textContent = String(index + 1);
        list.append(fragmentTemplate.content);
        total.value = String(index + 1);
        button.disabled = index + 1 >= max;
        enhanceFields(row);
        row.querySelector('input:not([type="hidden"]), select, textarea')?.focus();
        const status = catalog.querySelector('[data-catalog-status]');
        if (status) status.textContent = `Opción ${index + 1} añadida. Completa sus datos y guarda los cambios.`;
      });
    });
  });
})();
