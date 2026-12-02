document.addEventListener('DOMContentLoaded', () => {
  const searchInput = document.getElementById('trabajador-search');
  const clearButton = document.getElementById('clear-search');
  const loading = document.getElementById('search-loading');
  const tableBody = document.getElementById('trabajadores-grupos');
  const emptyState = document.getElementById('empty-state');
  const resultsCount = document.getElementById('results-count');
  const tipoFilter = document.getElementById('tipo-filter');
  const cargoFilter = document.getElementById('cargo-filter');
  const estadoFilter = document.getElementById('estado-filter');
  const clearFiltersButton = document.getElementById('clear-filters');
  let currentRequest = 0;

  if (!searchInput || !tableBody) return;

  const showLoading = (isVisible) => {
    if (loading) {
      loading.classList.toggle('hidden', !isVisible);
    }
  };

  const updateResultsCount = (count) => {
    if (resultsCount) {
      resultsCount.textContent = `${count} trabajadores encontrados`;
    }
  };

  const updateSummary = () => {
    const rows = [...tableBody.querySelectorAll('[data-worker-id]')];
    document.getElementById('worker-total').textContent = rows.length;
    document.getElementById('worker-active').textContent = rows.filter(row => row.dataset.estado === 'activo').length;
    document.getElementById('worker-onsite').textContent = rows.filter(row => row.dataset.tipo === 'obra').length;
    document.getElementById('worker-assigned').textContent = rows.filter(row => row.querySelector('.worker-project-list a')).length;
  };
  const renderRows = (data) => {
    // Fragmento HTML escapado por Django: ambas tablas conservan sus acciones y filtros.
    tableBody.innerHTML = data.html;
    emptyState?.classList.toggle('hidden', data.count > 0);
    updateResultsCount(data.count);
    updateSummary();
  };

  const searchWorkers = () => {
    const params = new URLSearchParams({
      q: searchInput.value.trim(),
      tipo: tipoFilter?.value || '',
      cargo: cargoFilter?.value || '',
      estado: estadoFilter?.value || ''
    });
    const requestNumber = ++currentRequest;
    const url = `/trabajadores/buscar/?${params}`;
    showLoading(true);

    fetch(url, {
      headers: { 'X-Requested-With': 'XMLHttpRequest' }
    })
      .then((response) => {
        if (!response.ok) throw new Error('No se pudo obtener la lista de trabajadores.');
        return response.json();
      })
      .then((data) => {
        if (requestNumber !== currentRequest) return;
        renderRows(data);
      })
      .catch(() => {
        if (requestNumber !== currentRequest) return;
        if (resultsCount) resultsCount.textContent = 'No se pudo actualizar la lista. Intenta buscar nuevamente.';
      })
      .finally(() => {
        if (requestNumber === currentRequest) showLoading(false);
      });
  };

  searchInput.addEventListener('input', () => {
    clearTimeout(searchInput._debounceTimer);
    searchInput._debounceTimer = setTimeout(searchWorkers, 200);
  });

  [tipoFilter, cargoFilter, estadoFilter].forEach((filter) => {
    filter?.addEventListener('change', () => {
      clearTimeout(searchInput._debounceTimer);
      searchWorkers();
    });
  });

  if (clearButton) {
    clearButton.addEventListener('click', () => {
      searchInput.value = '';
      clearTimeout(searchInput._debounceTimer);
      searchWorkers();
      searchInput.focus();
    });
  }

  clearFiltersButton?.addEventListener('click', () => {
    searchInput.value = '';
    [tipoFilter, cargoFilter, estadoFilter].forEach((filter) => {
      if (filter) filter.value = '';
    });
    clearTimeout(searchInput._debounceTimer);
    searchWorkers();
  });

  updateSummary();

  // No reconstruir la tabla automáticamente al cargar la página.
  // Django ya entrega las filas completas, incluyendo el botón QR.
});
