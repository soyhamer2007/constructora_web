/* Progressive enhancements shared by authenticated Django templates. */
(() => {
  'use strict';
  const ready = (callback) => document.readyState === 'loading'
    ? document.addEventListener('DOMContentLoaded', callback) : callback();
  ready(() => {
    const body = document.body;
    const normalize = (value) => String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
    const storageKey = `iic.interface.${body.dataset.userId || 'session'}`;
    let preferences = {};
    try { preferences = JSON.parse(localStorage.getItem(storageKey)) || {}; } catch (_) { /* Storage is optional. */ }
    const serverPreferences = document.getElementById('erp-preferences');
    if (serverPreferences) { try { preferences = JSON.parse(serverPreferences.textContent); } catch (_) { /* Defaults remain available. */ } }
    let initializedPreferences = false;
    let pendingPreferences = Promise.resolve();
    const savePreferences = () => {
      try { localStorage.setItem(storageKey, JSON.stringify(preferences)); } catch (_) { /* Private mode. */ }
      if (!initializedPreferences || !body.dataset.preferencesUrl) return;
      const payload = JSON.stringify({ compact: preferences.compact === true, dense: preferences.dense === true, pageSize: Number(preferences.pageSize || 10) });
      pendingPreferences = pendingPreferences.catch(() => {}).then(async () => {
        const status = document.getElementById('app-preferences-status');
        try {
          const response = await fetch(body.dataset.preferencesUrl, { method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content }, body: payload });
          if (!response.ok || response.redirected) throw new Error('No se guardó la preferencia');
          if (status) status.textContent = 'Preferencias guardadas en tu cuenta.';
        } catch (_) { if (status) status.textContent = 'No se pudo guardar en tu cuenta. Revisa la conexión e inténtalo otra vez.'; }
      });
    };
    const sidebar = document.getElementById('app-sidebar');
    const hasSidebar = Boolean(sidebar) && !body.classList.contains('app-module');
    const collapse = document.getElementById('app-collapse');
    const compactSetting = document.getElementById('app-setting-sidebar');
    const densitySetting = document.getElementById('app-setting-density');
    const pageSizeSetting = document.getElementById('app-setting-pagesize');
    const setCompact = (compact) => {
      body.classList.toggle('app-sidebar-compact', compact && hasSidebar);
      compactSetting.checked = compact;
      if (collapse) {
        collapse.setAttribute('aria-expanded', String(!compact));
        collapse.setAttribute('aria-label', compact ? 'Expandir menú lateral' : 'Contraer menú lateral');
        collapse.title = compact ? 'Expandir menú' : 'Contraer menú';
      }
      preferences.compact = compact;
      savePreferences();
    };
    setCompact(preferences.compact === true);
    body.classList.toggle('table-compact', preferences.dense === true);
    densitySetting.checked = preferences.dense === true;
    pageSizeSetting.value = ['10', '25', '50'].includes(String(preferences.pageSize)) ? String(preferences.pageSize) : '10';
    initializedPreferences = true;
    collapse?.addEventListener('click', () => setCompact(!body.classList.contains('app-sidebar-compact')));
    compactSetting.addEventListener('change', () => setCompact(compactSetting.checked));
    densitySetting.addEventListener('change', () => {
      preferences.dense = densitySetting.checked;
      body.classList.toggle('table-compact', preferences.dense);
      savePreferences();
    });

    const toggle = document.querySelector('.app-mobile-menu');
    const backdrop = document.querySelector('.app-backdrop');
    const setMobileMenu = (open, returnFocus = false) => {
      if (!hasSidebar || !toggle || !backdrop) return;
      body.classList.toggle('app-sidebar-open', open);
      backdrop.hidden = !open;
      toggle.setAttribute('aria-expanded', String(open));
      if (open) sidebar.querySelector('a')?.focus();
      else if (returnFocus) toggle.focus();
    };
    toggle?.addEventListener('click', () => setMobileMenu(!body.classList.contains('app-sidebar-open')));
    backdrop?.addEventListener('click', () => setMobileMenu(false, true));
    sidebar?.addEventListener('click', (event) => {
      if (event.target.closest('a, [data-open-assistant], [data-open-settings]')) setMobileMenu(false);
    });
    window.matchMedia('(min-width: 1025px)').addEventListener('change', (event) => { if (event.matches) setMobileMenu(false); });
    // Standalone modules keep a non-rendered navigation index for global search.
    const navigationRoot = sidebar?.querySelector('.app-navigation') || document.getElementById('app-navigation-index')?.content;
    const navigation = [...(navigationRoot?.querySelectorAll('a') || [])];
    // Preserve bookmarks to former dashboard sections as full module navigation.
    const legacyModules = { '#alertas-inteligentes': 'alertas', '#evaluacion-proyectos': 'evaluacion', '#movimientos-materiales': 'materiales' };
    const legacyModule = legacyModules[location.hash];
    const dashboardLink = navigation.find((link) => link.dataset.nav === 'dashboard');
    if (legacyModule && dashboardLink && location.pathname === new URL(dashboardLink.getAttribute('href'), location.href).pathname && !new URLSearchParams(location.search).has('modulo')) {
      const destination = navigation.find((link) => link.dataset.nav === legacyModule);
      if (destination) { location.replace(destination.href); return; }
    }
    const markNavigation = () => {
      const currentModule = new URLSearchParams(location.search).get('modulo');
      const modulePages = ['alertas', 'evaluacion', 'asistente'];
      navigation.forEach((link) => {
        const destination = new URL(link.getAttribute('href'), location.href);
        const targetModule = destination.searchParams.get('modulo');
        const matches = targetModule
          ? location.pathname === destination.pathname && currentModule === targetModule
          : link.dataset.nav === 'dashboard'
            ? location.pathname === destination.pathname && !modulePages.includes(currentModule)
            : location.pathname.startsWith(destination.pathname);
        link.classList.toggle('active', Boolean(matches));
        if (matches) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
      });
    };
    markNavigation();
    window.addEventListener('hashchange', markNavigation);

    const settings = document.getElementById('app-settings');
    document.querySelectorAll('[data-open-settings]').forEach((button) => button.addEventListener('click', () => {
      document.querySelectorAll('.app-dropdown[open]').forEach((item) => { item.open = false; });
      settings.showModal();
    }));
    settings.addEventListener('click', (event) => {
      const rect = settings.getBoundingClientRect();
      if (event.target === settings && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)) settings.close();
    });
    document.querySelectorAll('.app-dropdown').forEach((dropdown) => dropdown.addEventListener('toggle', () => {
      if (dropdown.open) document.querySelectorAll('.app-dropdown').forEach((other) => { if (other !== dropdown) other.open = false; });
    }));

    const tables = [];
    document.querySelectorAll('table[data-table-tools], table[data-table-external]').forEach((table, tableIndex) => {
      if (table.dataset.tableExternal === 'server' || !table.tBodies.length) return;
      const external = table.hasAttribute('data-table-external');
      const tbody = table.tBodies[0];
      const wrapper = table.parentElement.matches('.table-wrap, .project-table-wrap, .gasto-table-wrap, .expense-table-wrap, .table-responsive') ? table.parentElement : table;
      let rows = [], filtered = [], currentPage = 1;
      const toolbar = document.createElement('div');
      toolbar.className = 'table-toolbar';
      const searchLabel = document.createElement('label');
      searchLabel.className = 'table-search';
      const searchIcon = document.createElement('i');
      searchIcon.className = 'bi bi-search'; searchIcon.setAttribute('aria-hidden', 'true');
      const input = document.createElement('input');
      input.type = 'search'; input.placeholder = 'Buscar en esta tabla…'; input.setAttribute('aria-label', 'Buscar en esta tabla');
      searchLabel.append(searchIcon, input);
      toolbar.append(searchLabel);
      const filters = [];
      if (!external) {
        [...(table.tHead?.rows[0]?.cells || [])].forEach((header, index) => {
          if (!/^(estado|stock|categoria|proyecto|tipo|cargo)$/.test(normalize(header.textContent))) return;
          const select = document.createElement('select');
          select.setAttribute('aria-label', `Filtrar por ${header.textContent.trim().toLowerCase()}`);
          const option = document.createElement('option');
          option.value = ''; option.textContent = `${header.textContent.trim()}: todos`;
          select.append(option);
          const values = [...new Set([...tbody.rows].filter((row) => !row.querySelector('[colspan]')).map((row) => row.cells[index]?.textContent.trim()).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'es'));
          values.forEach((value) => { const option = document.createElement('option'); option.value = value; option.textContent = value; select.append(option); });
          if (values.length) { toolbar.append(select); filters.push({ index, select }); }
        });
        wrapper.before(toolbar);
      }
      const empty = document.createElement('p');
      empty.className = 'table-no-results'; empty.textContent = 'No hay registros que coincidan con tu búsqueda.'; empty.hidden = true;
      const pagination = document.createElement('div');
      pagination.className = 'table-pagination'; pagination.setAttribute('aria-label', 'Paginación de tabla');
      const counter = document.createElement('span'); counter.setAttribute('role', 'status');
      const size = document.createElement('select'); size.setAttribute('aria-label', 'Filas por página');
      [10, 25, 50].forEach((count) => { const option = document.createElement('option'); option.value = String(count); option.textContent = `${count} por página`; size.append(option); });
      size.value = pageSizeSetting.value;
      const previous = document.createElement('button'); previous.type = 'button'; previous.className = 'table-page-button'; previous.textContent = '‹'; previous.setAttribute('aria-label', 'Página anterior');
      const next = document.createElement('button'); next.type = 'button'; next.className = 'table-page-button'; next.textContent = '›'; next.setAttribute('aria-label', 'Página siguiente');
      const position = document.createElement('span');
      pagination.append(counter, size, previous, position, next);
      wrapper.after(empty, pagination);
      const render = () => {
        const query = normalize(input.value);
        filtered = rows.filter((row) => normalize(row.textContent).includes(query) && filters.every(({index, select}) => !select.value || row.cells[index]?.textContent.trim() === select.value));
        const perPage = Number(size.value);
        const pages = Math.max(1, Math.ceil(filtered.length / perPage));
        currentPage = Math.min(Math.max(1, currentPage), pages);
        const first = (currentPage - 1) * perPage;
        const matching = new Set(filtered);
        const visible = new Set(filtered.slice(first, first + perPage));
        rows.forEach((row) => {
          row.hidden = !visible.has(row);
          row.toggleAttribute('data-table-page-hidden', matching.has(row) && !visible.has(row));
        });
        counter.textContent = filtered.length ? `${first + 1}–${Math.min(first + perPage, filtered.length)} de ${filtered.length} registros` : '0 registros';
        position.textContent = `${currentPage} / ${pages}`;
        previous.disabled = currentPage <= 1; next.disabled = currentPage >= pages;
        empty.hidden = filtered.length > 0 || rows.length === 0;
        pagination.hidden = rows.length === 0;
      };
      const refresh = () => { rows = [...tbody.rows].filter((row) => row.cells.length > 1 && !row.querySelector('[colspan]')); currentPage = 1; render(); };
      input.addEventListener('input', () => { currentPage = 1; render(); });
      filters.forEach(({select}) => select.addEventListener('change', () => { currentPage = 1; render(); }));
      size.addEventListener('change', () => { currentPage = 1; render(); });
      previous.addEventListener('click', () => { currentPage--; render(); });
      next.addEventListener('click', () => { currentPage++; render(); });
      refresh();
      new MutationObserver(refresh).observe(tbody, { childList: true });
      tables.push({ table, getRows: () => rows, setSize: (value) => { size.value = value; currentPage = 1; render(); }, reveal: (row) => {
        const section = row.closest('details');
        if (section) section.open = true;
        input.value = ''; filters.forEach(({select}) => { select.value = ''; });
        currentPage = Math.floor(rows.indexOf(row) / Number(size.value)) + 1; render();
        row.id ||= `app-search-row-${tableIndex}-${rows.indexOf(row)}`;
        row.scrollIntoView({ block: 'center', behavior: 'smooth' });
        row.tabIndex = -1; row.focus({ preventScroll: true }); row.classList.remove('app-row-highlight');
        requestAnimationFrame(() => row.classList.add('app-row-highlight'));
      } });
    });
    pageSizeSetting.addEventListener('change', () => {
      preferences.pageSize = Number(pageSizeSetting.value); savePreferences();
      tables.forEach((table) => table.setSize(pageSizeSetting.value));
    });

    const search = document.getElementById('app-search');
    const results = document.getElementById('app-search-results');
    const closeSearch = () => { results.hidden = true; search.setAttribute('aria-expanded', 'false'); };
    const showSearch = () => {
      const query = normalize(search.value);
      results.replaceChildren();
      if (!query) { closeSearch(); return; }
      const description = document.createElement('p'); description.textContent = 'Módulos y registros de esta página'; results.append(description);
      let matches = 0;
      navigation.filter((link) => normalize(`${link.textContent} ${link.dataset.keywords || ''}`).includes(query)).forEach((link) => {
        const result = document.createElement('a'); result.href = link.href; result.textContent = link.textContent.trim();
        result.addEventListener('click', closeSearch); results.append(result); matches++;
      });
      tables.filter((controller) => controller.table.dataset.globalSearch !== 'off').forEach((controller) => controller.getRows().filter((row) => normalize(row.textContent).includes(query)).slice(0, 5).forEach((row) => {
        if (matches >= 15) return;
        const result = document.createElement('button'); result.type = 'button';
        result.textContent = [...row.cells].slice(0, 4).map((cell) => cell.textContent.trim()).join(' · ').slice(0, 115);
        result.addEventListener('click', () => { controller.reveal(row); closeSearch(); }); results.append(result); matches++;
      }));
      [...document.querySelectorAll('[data-project-card]')].filter((card) => normalize(card.dataset.projectSearch).includes(query)).slice(0, 5).forEach((card) => {
        if (matches >= 15) return;
        const result = document.createElement('button'); result.type = 'button';
        result.textContent = card.dataset.projectName;
        result.addEventListener('click', () => {
          const projectSearch = document.getElementById('project-search');
          const projectState = document.getElementById('project-state');
          if (projectState) projectState.value = '';
          if (projectSearch) { projectSearch.value = card.dataset.projectName; projectSearch.dispatchEvent(new Event('input')); }
          closeSearch(); card.tabIndex = -1;
          card.scrollIntoView({ block: 'center', behavior: 'smooth' }); card.focus({ preventScroll: true });
        });
        results.append(result); matches++;
      });
      if (!matches) { const message = document.createElement('p'); message.textContent = 'Sin coincidencias. Prueba con proyectos, personal o materiales.'; results.append(message); }
      results.hidden = false; search.setAttribute('aria-expanded', 'true');
    };
    search.addEventListener('input', showSearch);
    search.addEventListener('focus', () => { if (search.value) showSearch(); });
    search.addEventListener('keydown', (event) => {
      if (event.key === 'ArrowDown' || event.key === 'Enter') { event.preventDefault(); results.querySelector('a,button')?.focus(); }
    });
    document.addEventListener('click', (event) => {
      if (!event.target.closest('.app-global-search')) closeSearch();
      document.querySelectorAll('.app-dropdown[open]').forEach((dropdown) => { if (!dropdown.contains(event.target)) dropdown.open = false; });
    });
    document.addEventListener('keydown', (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); search.focus(); search.select(); }
      if (event.key === 'Escape') {
        closeSearch();
        if (body.classList.contains('app-sidebar-open')) setMobileMenu(false, true);
        document.querySelectorAll('.app-dropdown[open]').forEach((dropdown) => { dropdown.open = false; dropdown.querySelector('summary').focus(); });
      }
      if (event.key === 'Tab' && hasSidebar && body.classList.contains('app-sidebar-open')) {
        const elements = [...sidebar.querySelectorAll('a,button')].filter((element) => element.getClientRects().length);
        if (event.shiftKey && document.activeElement === elements[0]) { event.preventDefault(); elements.at(-1).focus(); }
        else if (!event.shiftKey && document.activeElement === elements.at(-1)) { event.preventDefault(); elements[0].focus(); }
      }
    });
    document.querySelectorAll('form').forEach((form) => {
      form.addEventListener('invalid', () => form.classList.add('app-was-validated'), true);
    });
  });
})();
