(() => {
    'use strict';
    const cards = [...document.querySelectorAll('[data-project-card]')];
    const rows = [...document.querySelectorAll('[data-project-row]')];
    const rowsById = new Map(rows.map(row => [row.dataset.projectId, row]));
    document.querySelectorAll('[data-project-count]').forEach(counter => {
        counter.textContent = cards.filter(card => card.dataset.projectState === counter.dataset.projectCount).length;
    });
    if (!cards.length) return;

    const number = new Intl.NumberFormat('es-PE', { maximumFractionDigits: 1 });
    cards.forEach((card, index) => {
        card.dataset.projectOrder = index;
        const values = [...card.querySelectorAll('[data-progress-value]')]
            .map(value => Number(value.dataset.progressValue)).filter(Number.isFinite);
        card.dataset.projectProgress = values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : -1;
        if (values.length) {
            const progress = Number(card.dataset.projectProgress);
            const bar = card.querySelector('[data-progress-bar]');
            bar.value = Math.max(0, Math.min(100, progress));
            bar.hidden = false;
            card.querySelector('[data-progress-label]').textContent = `${number.format(progress)} %`;
        }
        const progressLabel = card.querySelector('[data-progress-label]').textContent.trim();
        const tableProgress = rowsById.get(card.dataset.projectId)?.querySelector('[data-project-table-progress]');
        if (tableProgress) tableProgress.textContent = progressLabel === '—' ? 'Sin datos' : progressLabel;
    });

    const search = document.getElementById('project-search');
    const state = document.getElementById('project-state');
    const sort = document.getElementById('project-sort');
    const grid = document.getElementById('project-grid');
    const tableView = document.getElementById('project-table-view');
    const tableBody = tableView.querySelector('tbody');
    const normalize = value => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('es').trim();
    const render = () => {
        const query = normalize(search.value);
        let count = 0;
        cards.forEach(card => {
            const visible = normalize(card.dataset.projectSearch).includes(query) && (!state.value || card.dataset.projectState === state.value);
            card.hidden = !visible;
            const row = rowsById.get(card.dataset.projectId);
            if (row) row.hidden = !visible;
            if (visible) count++;
        });
        const ordered = [...cards].sort((a, b) => {
            if (sort.value === 'name') return a.dataset.projectName.localeCompare(b.dataset.projectName, 'es');
            if (sort.value === 'progress') return Number(b.dataset.projectProgress) - Number(a.dataset.projectProgress);
            return Number(a.dataset.projectOrder) - Number(b.dataset.projectOrder);
        });
        ordered.forEach(card => grid.appendChild(card));
        ordered.forEach(card => {
            const row = rowsById.get(card.dataset.projectId);
            if (row) tableBody.appendChild(row);
        });
        document.getElementById('project-result-count').textContent = `${count} de ${cards.length} proyectos`;
        document.getElementById('project-no-results').hidden = count !== 0;
    };
    document.querySelectorAll('[data-project-view]').forEach(button => {
        button.addEventListener('click', () => {
            const showTable = button.dataset.projectView === 'table';
            grid.hidden = showTable;
            tableView.hidden = !showTable;
            document.querySelectorAll('[data-project-view]').forEach(viewButton => {
                viewButton.setAttribute('aria-pressed', String(viewButton === button));
            });
        });
    });
    search.addEventListener('input', render);
    state.addEventListener('change', render);
    sort.addEventListener('change', render);
    document.getElementById('project-clear').addEventListener('click', () => {
        search.value = '';
        state.value = '';
        sort.value = 'recent';
        render();
        search.focus();
    });
})();
