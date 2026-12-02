document.addEventListener('DOMContentLoaded', () => {
  'use strict';
  const root = document.querySelector('.dashboard-executive');
  if (!root) return;
  const links = [...root.querySelectorAll('.dash-section-nav a')];
  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      const active = entries.filter(entry => entry.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)[0];
      if (!active) return;
      links.forEach(link => {
        const selected = link.hash === `#${active.target.id}`;
        link.classList.toggle('is-active', selected);
        if (selected) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
      });
    }, {rootMargin: '-80px 0px -45% 0px', threshold: 0});
    root.querySelectorAll('.dash-section').forEach(section => observer.observe(section));
  }
  const element = document.getElementById('dashboard-chart-data');
  const fallback = (region, title, detail) => {
    region.querySelector('.dash-chart-fallback strong').textContent = title;
    region.querySelector('.dash-chart-fallback span').textContent = detail;
  };
  if (!element || typeof Chart === 'undefined') {
    root.querySelectorAll('[data-chart-region]').forEach(region => fallback(region, 'Gráfico no disponible', 'No se pudo cargar la biblioteca. Puedes consultar los registros desde el módulo correspondiente.'));
    return;
  }
  let data;
  try { data = JSON.parse(element.textContent); } catch (_) { return; }
  const palette = {
    blue: '#A47D43',
    teal: '#4D7E78',
    slate: '#AFBAC0',
    red: '#B96554',
    amber: '#CC9D53',
    violet: '#6A8090',
    cyan: '#74836A',
    series: ['#A47D43', '#4D7E78', '#6A8090', '#B96554', '#CC9D53', '#74836A'],
  };
  const money = new Intl.NumberFormat('es-PE', {style: 'currency', currency: 'PEN'});
  const compact = new Intl.NumberFormat('es-PE', {notation: 'compact', maximumFractionDigits: 1});
  const number = new Intl.NumberFormat('es-PE', {maximumFractionDigits: 1});
  const printMedia = window.matchMedia('print');
  const isDark = () => !printMedia.matches && document.body.dataset.theme === 'oscuro';
  const color = () => isDark() ? '#A8BAB5' : '#56666D';
  const ink = () => isDark() ? '#EFF3EF' : '#26363D';
  const panel = () => isDark() ? '#243238' : '#FFFFFF';
  const grid = () => isDark() ? '#ffffff0d' : '#2131380C';
  const instances = [];
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 11;
  Chart.defaults.color = color();
  Chart.defaults.borderColor = grid();
  const options = {
    responsive: true, maintainAspectRatio: false,
    animation: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? false : {duration: 500},
    interaction: {mode: 'index', intersect: false},
    layout: {padding: {top: 6}},
    plugins: {
      legend: {position: 'bottom', labels: {color: color(), usePointStyle: true, pointStyle: 'circle', boxWidth: 7, boxHeight: 7, padding: 16, font: {size: 10}}},
      tooltip: {backgroundColor: '#1E2C32', titleColor: '#EFF3EF', bodyColor: '#EFF3EF', borderColor: '#41545A', borderWidth: 1, padding: 12, cornerRadius: 8, boxPadding: 5},
    },
  };
  const axes = (currency = false) => ({
    x: {grid: {display: false}, border: {display: false}, ticks: {color: color(), maxRotation: 0, autoSkip: true, maxTicksLimit: 7}},
    y: {beginAtZero: true, grid: {color: grid(), drawTicks: false}, border: {display: false}, ticks: {color: color(), padding: 10, precision: currency ? undefined : 0, maxTicksLimit: 6, callback: v => currency ? `S/ ${compact.format(v)}` : number.format(v)}},
  });
  const centerPlugin = {
    id: 'centerLabel',
    afterDraw(instance, _, settings) {
      if (!settings?.text || instance.config.type !== 'doughnut') return;
      const arc = instance.getDatasetMeta(0).data[0];
      if (!arc) return;
      const {ctx} = instance;
      ctx.save(); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillStyle = ink(); ctx.font = `700 26px ${Chart.defaults.font.family}`;
      ctx.fillText(settings.text, arc.x, arc.y - 6, arc.innerRadius * 1.8);
      ctx.fillStyle = color(); ctx.font = `11px ${Chart.defaults.font.family}`;
      ctx.fillText(settings.caption, arc.x, arc.y + 19, arc.innerRadius * 1.8);
      ctx.restore();
    },
  };
  const valuePlugin = {
    id: 'barValues',
    afterDatasetsDraw(instance, _, settings) {
      if (!settings?.enabled) return;
      const {ctx, chartArea} = instance;
      ctx.save(); ctx.font = `600 11px ${Chart.defaults.font.family}`; ctx.fillStyle = ink(); ctx.textBaseline = 'middle';
      instance.getDatasetMeta(0).data.forEach((bar, index) => {
        const value = instance.data.datasets[0].data[index];
        if (value === null || value === undefined) return;
        const text = `${number.format(value)}%`;
        const width = ctx.measureText(text).width;
        const x = Math.min(bar.x + 8, chartArea.right - width - 2);
        ctx.fillText(text, Math.max(x, chartArea.left + 4), bar.y);
      });
      ctx.restore();
    },
  };
  const chart = (id, labels, datasets, config = {}, needsPositive = false) => {
    const canvas = document.getElementById(id);
    if (!canvas) return;
    const region = canvas.closest('[data-chart-region]');
    const present = datasets.some(dataset => dataset.data.some(value => value !== null && value !== undefined && Number.isFinite(Number(value)) && (!needsPositive || Number(value) > 0)));
    if (!labels?.length || !present) {
      fallback(region, 'Sin información registrada', id === 'stock-coverage-chart' ? 'No hay materiales bajo el mínimo con un umbral positivo registrado.' : 'Los registros de esta selección aparecerán aquí cuando estén disponibles.');
      return;
    }
    try {
      // Reveal before Chart.js measures its parent. Hide again if initialization fails.
      region.classList.add('is-ready');
      const instance = new Chart(canvas, {type: 'bar', data: {labels, datasets}, options, plugins: [centerPlugin, valuePlugin], ...config});
      canvas.setAttribute('aria-label', `${canvas.getAttribute('aria-label')}. ${labels.map((label, index) => `${label}: ${datasets.map(dataset => dataset.data[index] === null ? 'sin registro' : number.format(dataset.data[index])).join(' / ')}`).join('; ')}`);
      instances.push(instance);
      return instance;
    } catch (_) {
      region.classList.remove('is-ready');
      fallback(region, 'Gráfico no disponible', 'Puedes consultar los registros desde el módulo correspondiente.');
    }
  };
  const doughnut = (id, labels, values, colors, caption, currency = false) => {
    const total = (values || []).reduce((sum, value) => sum + (value || 0), 0);
    return chart(id, labels, [{data: values || [], backgroundColor: colors, borderWidth: 3, borderColor: panel(), hoverOffset: 4, borderRadius: 3}], {
      type: 'doughnut', options: {...options, cutout: '76%', interaction: {mode: 'nearest', intersect: true},
        plugins: {...options.plugins,
          centerLabel: {text: currency ? `S/ ${compact.format(total)}` : number.format(total), caption},
          legend: {...options.plugins.legend, onClick: () => {}},
          tooltip: {...options.plugins.tooltip, callbacks: {label: context => ` ${currency ? money.format(context.parsed) : number.format(context.parsed)} · ${number.format(context.parsed / total * 100)}%`}},
        }},
    }, true);
  };
  const linkOptions = urls => ({
    onClick: (_, elements) => {
      const url = elements.length && urls?.[elements[0].index];
      if (typeof url === 'string' && url.startsWith('/') && !url.startsWith('//')) window.location.assign(url);
    },
    onHover: (event, elements) => { if (event.native?.target) event.native.target.style.cursor = elements.length ? 'pointer' : 'default'; },
  });
  const percentAxes = {
    x: {min: 0, max: 110, grid: {color: grid(), drawTicks: false}, border: {display: false}, ticks: {color: color(), stepSize: 25, callback: value => value <= 100 ? `${value}%` : ''}},
    y: {grid: {display: false}, border: {display: false}, ticks: {color: color(), autoSkip: false, callback: function(value) { const label = this.getLabelForValue(value); return label.length > 26 ? `${label.slice(0, 25)}…` : label; }}},
  };
  const resizeRows = (id, count) => {
    const region = document.getElementById(id)?.closest('[data-chart-region]');
    if (region) region.style.height = `${Math.max(265, count * 35 + 40)}px`;
  };
  resizeRows('advance-project-chart', data.avance_proyecto_labels?.length || 0);
  chart('advance-project-chart', data.avance_proyecto_labels, [{label: 'Media de actividades', data: data.avance_proyecto_valores || [], backgroundColor: (data.avance_proyecto_labels || []).map((_, index) => palette.series[index % palette.series.length]), borderRadius: 7, borderSkipped: false, maxBarThickness: 16}], {
    options: {...options, indexAxis: 'y', scales: percentAxes, ...linkOptions(data.avance_proyecto_urls),
      plugins: {...options.plugins, legend: {display: false}, barValues: {enabled: true}, tooltip: {...options.plugins.tooltip, callbacks: {label: context => ` Media de actividades: ${number.format(context.parsed.x)}%`}}}},
  });
  doughnut('projects-chart', data.proyectos_labels, data.proyectos, [palette.slate, palette.blue, palette.teal, palette.red], 'proyectos');
  const financeOptions = {...options, scales: axes(true), plugins: {...options.plugins, tooltip: {...options.plugins.tooltip, callbacks: {label: context => ` ${context.dataset.label}: ${money.format(context.parsed.y)}`}}}};
  const month = value => {
    const [year, monthNumber] = value.split('-');
    return new Date(Number(year), Number(monthNumber) - 1, 1).toLocaleDateString('es-PE', {month: 'short', year: '2-digit'});
  };
  chart('expense-chart', data.gastos_meses?.map(month), [{label: 'Gastos registrados', data: data.gastos_montos || [], borderColor: palette.blue, backgroundColor: context => {
    const {chart: instance} = context;
    if (!instance.chartArea) return `${palette.blue}18`;
    const gradient = instance.ctx.createLinearGradient(0, instance.chartArea.top, 0, instance.chartArea.bottom);
    gradient.addColorStop(0, `${palette.blue}38`); gradient.addColorStop(1, `${palette.blue}02`); return gradient;
  }, pointRadius: 4, pointHoverRadius: 6, pointBackgroundColor: palette.blue, pointBorderColor: panel(), pointBorderWidth: 2, borderWidth: 2.5, fill: true, tension: 0, spanGaps: false}], {type: 'line', options: {...financeOptions, plugins: {...financeOptions.plugins, legend: {display: false}}}});
  chart('budget-chart', data.presupuesto_labels, [{label: 'Presupuesto vigente', data: data.presupuesto_valores || [], backgroundColor: palette.blue, borderRadius: 6, borderSkipped: false, maxBarThickness: 30}, {label: 'Gasto acumulado', data: data.presupuesto_gastos || [], backgroundColor: palette.teal, borderRadius: 6, borderSkipped: false, maxBarThickness: 30}], {options: {...financeOptions, ...linkOptions(data.presupuesto_urls), scales: {...financeOptions.scales, x: {...financeOptions.scales.x, ticks: {...financeOptions.scales.x.ticks, callback: function(value) { const label = this.getLabelForValue(value); return label.length > 21 ? `${label.slice(0, 20)}…` : label; }}}}}});
  doughnut('expense-category-chart', data.gastos_categorias, data.gastos_por_categoria, [palette.blue, palette.teal, palette.violet, palette.amber, palette.cyan, palette.slate], 'gasto registrado', true);
  doughnut('advance-states-chart', data.estados_distribucion_labels, data.estados_distribucion_valores, [palette.slate, palette.blue, palette.teal, palette.red, palette.amber], 'actividades');
  doughnut('inventory-chart', data.inventario_estados, data.inventario_por_estado, [palette.red, palette.amber, palette.blue, palette.teal], 'materiales');
  chart('incident-priority-chart', data.incidencias_prioridades, [{label: 'Incidencias pendientes', data: data.incidencias_por_prioridad || [], backgroundColor: [palette.blue, palette.violet, palette.amber, palette.red], borderRadius: 6, borderSkipped: false, maxBarThickness: 40}], {options: {...options, scales: axes(), plugins: {...options.plugins, legend: {display: false}}}}, true);
  const stock = data.stock_cobertura || [];
  resizeRows('stock-coverage-chart', stock.length);
  chart('stock-coverage-chart', stock.map(item => item.nombre), [
    {label: 'Disponible', data: stock.map(item => item.cobertura_porcentaje), backgroundColor: palette.blue, borderRadius: 6, borderSkipped: false, maxBarThickness: 16, grouped: false, order: 1},
    {label: 'Mínimo requerido', data: stock.map(() => 100), backgroundColor: isDark() ? '#ffffff10' : '#1C1C1C08', borderRadius: 4, maxBarThickness: 18, grouped: false, order: 2},
  ], {options: {...options, indexAxis: 'y', scales: {...percentAxes, x: {...percentAxes.x, min: Math.min(0, ...stock.map(item => item.cobertura_porcentaje))}}, plugins: {...options.plugins, barValues: {enabled: true}, legend: {display: false}, tooltip: {...options.plugins.tooltip, filter: item => item.datasetIndex === 0, callbacks: {label: context => {
    const item = stock[context.dataIndex];
    return [` Disponible: ${number.format(item.actual)} ${item.unidad}`, ` Mínimo: ${number.format(item.minimo)} ${item.unidad}`, ` Cobertura: ${number.format(item.cobertura_porcentaje)}%`];
  }}}}}});
  chart('attendance-chart', data.meses?.map(month), [{label: 'Entradas y salidas', data: data.asistencias || [], backgroundColor: palette.blue, borderRadius: 6, borderSkipped: false, maxBarThickness: 36}], {options: {...options, scales: axes(), plugins: {...options.plugins, legend: {display: false}}}});
  // Preferences can change without reloading the dashboard.
  const updateTheme = () => {
    Chart.defaults.color = color(); Chart.defaults.borderColor = grid();
    instances.forEach(instance => {
      const settings = instance.options;
      if (settings.plugins.legend.labels) settings.plugins.legend.labels.color = color();
      Object.values(settings.scales || {}).forEach(scale => {
        if (scale.ticks) scale.ticks.color = color();
        if (scale.grid) scale.grid.color = grid();
      });
      if (instance.config.type === 'doughnut') instance.data.datasets[0].borderColor = panel();
      if (instance.config.type === 'line') instance.data.datasets[0].pointBorderColor = panel();
      instance.update('none');
    });
  };
  new MutationObserver(updateTheme).observe(document.body, {attributes: true, attributeFilter: ['data-theme']});
  printMedia.addEventListener('change', updateTheme);
  window.addEventListener('beforeprint', () => { updateTheme(); instances.forEach(instance => instance.resize(600, 280)); });
  window.addEventListener('afterprint', () => { updateTheme(); instances.forEach(instance => instance.resize()); });
});
