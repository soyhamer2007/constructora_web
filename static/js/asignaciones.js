(() => {
    'use strict';

    const page = document.querySelector('.asignaciones-page');
    if (!page) return;

    const rows = [...page.querySelectorAll('[data-assignment-row]')];
    const summary = {
        active: rows.filter(row => row.dataset.assignmentState === 'activo').length,
        workers: new Set(rows.map(row => row.dataset.assignmentWorker)).size,
        projects: new Set(rows.map(row => row.dataset.assignmentProject)).size,
    };
    page.querySelectorAll('[data-assignment-count]').forEach(counter => {
        counter.textContent = summary[counter.dataset.assignmentCount];
    });

})();
