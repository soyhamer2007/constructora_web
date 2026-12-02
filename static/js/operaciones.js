/* Read-only visual summaries from records already rendered by Django. */
(() => {
  'use strict';
  const money = new Intl.NumberFormat('es-PE', {style:'currency', currency:'PEN'});
  const date = new Intl.DateTimeFormat('es-PE', {day:'2-digit', month:'short', year:'numeric', timeZone:'UTC'});
  const materialRows = [...document.querySelectorAll('[data-material-stock]')];
  const notice = document.getElementById('material-stock-notice');
  if (notice) {
    const critical = materialRows.filter(row => Number(row.dataset.materialStock) <= Number(row.dataset.materialMin));
    if (critical.length) {
      notice.hidden = false;
      document.getElementById('material-stock-notice-title').textContent = `${critical.length} ${critical.length === 1 ? 'material requiere' : 'materiales requieren'} revisión de stock`;
      const names = critical.slice(0, 3).map(row => row.dataset.materialName).join(', ');
      document.getElementById('material-stock-notice-detail').textContent = `${names}${critical.length > 3 ? ` y ${critical.length - 3} más` : ''}. El stock alcanzó el mínimo definido en el inventario.`;
    }
  }

  const charts = document.getElementById('expense-charts');
  if (charts) {
    const records = [...document.querySelectorAll('[data-expense-amount]')].filter(row => row.dataset.expenseState !== 'anulado');
    const categories = new Map();
    const months = new Map();
    records.forEach(row => {
      const amount = Math.round(Number(row.dataset.expenseAmount) * 100);
      const category = row.dataset.expenseCategoryLabel;
      categories.set(category, (categories.get(category) || 0) + amount);
      months.set(row.dataset.expenseMonth, (months.get(row.dataset.expenseMonth) || 0) + amount);
    });
    const draw = (id, entries) => {
      const target = document.getElementById(id);
      const maximum = Math.max(0, ...entries.map(entry => entry[1]));
      if (!entries.length) {
        const empty = document.createElement('p');
        empty.className = 'operations-chart-empty';
        empty.textContent = 'Aún no hay gastos vigentes para mostrar.';
        target.append(empty);
        return;
      }
      entries.forEach(([label, amount]) => {
        const row = document.createElement('div'); row.className = 'operations-bar';
        const heading = document.createElement('div'); heading.className = 'operations-bar-label';
        const title = document.createElement('span'); title.textContent = label;
        const value = document.createElement('strong'); value.textContent = money.format(amount / 100);
        heading.append(title, value);
        const track = document.createElement('div'); track.className = 'operations-bar-track'; track.setAttribute('aria-hidden', 'true');
        const fill = document.createElement('span'); fill.className = 'operations-bar-fill';
        fill.style.width = `${maximum ? Math.max(0, amount) / maximum * 100 : 0}%`;
        track.append(fill); row.append(heading, track); target.append(row);
      });
    };
    draw('expense-category-chart', [...categories].sort((a,b) => b[1] - a[1]));
    const monthLabel = new Intl.DateTimeFormat('es-PE', {month:'short', year:'numeric', timeZone:'UTC'});
    draw('expense-month-chart', [...months].sort((a,b) => a[0].localeCompare(b[0])).slice(-6).map(([month, amount]) => [monthLabel.format(new Date(`${month}-01T00:00:00Z`)), amount]));
    charts.hidden = false;
  }

  const timeline = document.getElementById('activity-timeline');
  if (timeline) {
    const plans = [...timeline.querySelectorAll('[data-plan-start]')].map(row => ({
      row, start:Date.parse(`${row.dataset.planStart}T00:00:00Z`), end:Date.parse(`${row.dataset.planEnd}T00:00:00Z`)
    })).filter(plan => Number.isFinite(plan.start) && Number.isFinite(plan.end) && plan.end >= plan.start);
    if (plans.length) {
      const first = Math.min(...plans.map(plan => plan.start));
      const last = Math.max(...plans.map(plan => plan.end));
      const day = 86400000;
      const duration = last - first + day;
      document.getElementById('plan-first-date').textContent = date.format(first);
      document.getElementById('plan-last-date').textContent = date.format(last);
      plans.forEach(({row,start,end}) => {
        const bar = row.querySelector('.operations-plan-bar');
        bar.style.left = `${(start - first) / duration * 100}%`;
        bar.style.width = `${(end - start + day) / duration * 100}%`;
        row.querySelector('.operations-plan-progress').style.width = `${Math.max(0, Math.min(100, Number(row.dataset.planProgress)))}%`;
      });
      timeline.hidden = false;
    }
  }
})();
