(() => {
  const root = document.getElementById('smart-office');
  if (!root) return;
  if (typeof Chart !== 'undefined') Chart.defaults.font.family = getComputedStyle(root).fontFamily;
  const period = document.getElementById('office-period');
  const status = document.getElementById('office-refresh');
  const mqttStatus = document.getElementById('office-mqtt');
  const mqttHelp = document.getElementById('office-mqtt-help');
  const mqttDot = document.getElementById('office-mqtt-dot');
  const pages = Object.create(null), charts = Object.create(null), reception = Object.create(null), chartLastIds = Object.create(null);
  const colors = {temperatura: '#B96554', humedad: '#4D7E78', iluminacion: '#A47D43', movimiento: '#6A8090'};
  const formatter = new Intl.DateTimeFormat('es-PE', {dateStyle: 'short', timeStyle: 'medium'});
  let loading = false;
  let lastResponse = null;
  let lastHistory = 0;
  let historyPending = true;
  function setMqtt(state) {
    const value = state || 'NO_VERIFICADO';
    mqttStatus.textContent = `MQTT: ${value.replaceAll('_', ' ')}`;
    mqttDot.dataset.state = value;
    mqttHelp.textContent = value === 'RECIBIENDO' || value === 'ONLINE'
      ? 'Se reciben lecturas de la estación simulada.'
      : value === 'OFFLINE' ? 'La estación está desconectada.'
      : value === 'RECIBIENDO_CON_RETRASO' ? 'Llegan lecturas, pero aún no se ha confirmado que sean actuales.'
      : 'Sin lecturas recientes. Comprueba que Wokwi esté iniciado y visible.';
  }
  const date = value => formatter.format(new Date(value));
  function age(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    if (seconds < 60) return `hace ${seconds} s`;
    if (seconds < 3600) return `hace ${Math.floor(seconds / 60)} min`;
    if (seconds < 86400) return `hace ${Math.floor(seconds / 3600)} h`;
    return `hace ${Math.floor(seconds / 86400)} días`;
  }
  function draw(sensor) {
    const card = root.querySelector(`[data-sensor="${sensor.clave}"]`);
    const m = sensor.ultima;
    card.dataset.sensorState = sensor.estado_sensor || 'NO_VERIFICADO';
    card.querySelector('[data-value]').textContent = m ? (sensor.clave === 'movimiento' ? `${sensor.estado_sensor === 'EN_VIVO' ? '' : 'Último: '}${Number(m.valor) === 1 ? 'detectado' : 'no detectado'}` : `${Number(m.valor).toLocaleString('es-PE', {maximumFractionDigits: 3})} ${m.unidad}`) : '—';
    card.querySelector('[data-date]').textContent = m ? `Recepción: ${date(m.fecha_recepcion)}` : 'Recepción: —';
    reception[sensor.clave] = m ? {seconds: sensor.edad_recepcion_segundos,
      capture: sensor.edad_captura_segundos, state: sensor.estado_sensor, movement: Number(m.valor),
      proof: sensor.edad_verificacion_segundos, proofLimit: sensor.limite_verificacion_segundos,
      origin: m.origen, captured: m.captura_verificada, captureDate: m.fecha_medicion,
      limit: sensor.limite_antiguedad_segundos, at: performance.now()} : null;
    card.querySelector('[data-origin]').textContent = m ? m.origen : 'Sin lecturas';
    card.querySelector('[data-connection]').textContent = `Conexión MQTT: ${(sensor.conexion_mqtt || 'NO VERIFICADO').replaceAll('_', ' ')}`;
    updateAge(sensor.clave);
  }
  function drawHistory(sensor) {
    const panel = root.querySelector(`[data-chart="${sensor.clave}"]`);
    pages[sensor.clave] = sensor.pagina;
    panel.querySelector('[data-page]').textContent = `Página ${sensor.pagina} de ${sensor.total_paginas} · ${sensor.total} lecturas`;
    panel.querySelector('[data-prev]').disabled = sensor.pagina <= 1;
    panel.querySelector('[data-next]').disabled = sensor.pagina >= sensor.total_paginas;
    panel.querySelector('[data-empty]').textContent = typeof Chart === 'undefined' ? 'No se pudo cargar la biblioteca de gráficas.' : 'Sin lecturas para este período.';
    panel.querySelector('[data-empty]').hidden = sensor.historial.length > 0 && typeof Chart !== 'undefined';
    if (typeof Chart === 'undefined') return;
    const labels = sensor.historial.map(m => date(m.fecha_recepcion));
    const values = sensor.historial.map(m => Number(m.valor));
    chartLastIds[sensor.clave] = sensor.historial.length ? sensor.historial[sensor.historial.length - 1].id : null;
    if (!charts[sensor.clave]) {
      const movement = sensor.clave === 'movimiento';
      charts[sensor.clave] = new Chart(panel.querySelector('canvas'), {
        type: 'line', data: {labels, datasets: [{label: sensor.nombre, data: values,
          borderColor: colors[sensor.clave], borderWidth: 3, fill: true,
          backgroundColor: `${colors[sensor.clave]}1c`, cubicInterpolationMode: 'monotone',
          tension: 0.35, stepped: movement, pointRadius: values.length === 1 ? 4 : 0,
          pointHoverRadius: 5, pointHitRadius: 12}]},
        options: {responsive: true, maintainAspectRatio: false, animation: false,
          interaction: {intersect: false, mode: 'index'},
          plugins: {legend: {display: false}, tooltip: {backgroundColor: '#102b40', padding: 12, displayColors: false}},
          scales: {x: {grid: {display: false}, border: {display: false}, ticks: {color: '#8291a3', maxTicksLimit: 4, maxRotation: 0}},
            y: {border: {display: false}, grid: {color: '#edf2f6'}, ticks: {color: '#8291a3', maxTicksLimit: 5, ...(movement ? {stepSize: 1} : {})},
              ...(movement ? {min: 0, max: 1} : {grace: '10%'})}}}
      });
    } else { charts[sensor.clave].data.labels = labels; charts[sensor.clave].data.datasets[0].data = values; charts[sensor.clave].data.datasets[0].pointRadius = values.length === 1 ? 4 : 0; charts[sensor.clave].update('none'); }
  }
  function appendLatest(sensor) {
    const chart = charts[sensor.clave], m = sensor.ultima;
    if (!chart || !m || (pages[sensor.clave] || 1) !== 1 || chartLastIds[sensor.clave] === m.id) return;
    chartLastIds[sensor.clave] = m.id;
    chart.data.labels.push(date(m.fecha_recepcion));
    chart.data.datasets[0].data.push(Number(m.valor));
    if (chart.data.labels.length > 200) { chart.data.labels.shift(); chart.data.datasets[0].data.shift(); }
    chart.data.datasets[0].pointRadius = chart.data.labels.length === 1 ? 4 : 0;
    root.querySelector(`[data-chart="${sensor.clave}"]`).querySelector('[data-empty]').hidden = true;
    chart.update('none');
  }
  function updateAge(key) {
    const card = root.querySelector(`[data-sensor="${key}"]`);
    const item = reception[key];
    const label = card.querySelector('[data-reading-status]');
    if (!item) {
      card.querySelector('[data-age]').textContent = 'Antigüedad de recepción: —';
      card.querySelector('[data-capture]').textContent = 'Captura: —';
      label.textContent = card.dataset.sensorState === 'LECTURA_FALLIDA' ? 'LECTURA FALLIDA · sin lectura previa' : 'Sin lectura registrada';
      card.dataset.old = 'true';
      return;
    }
    const seconds = item.seconds + (performance.now() - item.at) / 1000;
    const captureAge = item.capture === null || item.capture === undefined ? null : item.capture + (performance.now() - item.at) / 1000;
    const proofAge = item.proof === null || item.proof === undefined ? null : item.proof + (performance.now() - item.at) / 1000;
    const live = item.state === 'EN_VIVO' && seconds <= item.limit &&
      (proofAge !== null ? proofAge <= item.proofLimit : captureAge === null || captureAge <= item.limit);
    if (key === 'movimiento') card.querySelector('[data-value]').textContent = `${live ? '' : 'Último: '}${item.movement === 1 ? 'detectado' : 'no detectado'}`;
    const old = seconds > item.limit || (captureAge !== null && captureAge > item.limit);
    card.querySelector('[data-origin]').textContent = live ? 'SIMULANDO' : item.origin;
    card.querySelector('[data-capture]').textContent = live && proofAge !== null ? 'Muestra actual verificada' : item.captured ? `Captura: ${date(item.captureDate)}` : 'Captura: no verificada';
    card.querySelector('[data-age]').textContent = live ? 'Actualización automática' : captureAge !== null ? `Antigüedad de captura: ${age(captureAge)}` : `Antigüedad de recepción: ${age(seconds)}`;
    label.textContent = live ? 'EN VIVO' : item.state === 'LECTURA_FALLIDA' && (performance.now() - item.at) / 1000 <= item.limit ? 'LECTURA FALLIDA' : item.state === 'DESCONECTADO' && (performance.now() - item.at) / 1000 <= item.limit ? 'DESCONECTADO · ÚLTIMA LECTURA' : seconds <= item.limit && old ? 'LECTURA CON RETRASO' : old ? 'SIN SEÑAL DE LECTURAS · DATOS ANTIGUOS' : 'Última lectura recibida · captura no verificada';
    label.dataset.state = live ? 'vivo' : old ? 'antigua' : 'no-verificada';
    card.dataset.old = String(!live);
  }
  async function refresh() {
    if (loading) return;
    loading = true;
    const full = historyPending || lastHistory === 0 || performance.now() - lastHistory >= 10000;
    if (full) historyPending = false;
    try {
      const params = new URLSearchParams({periodo: period.value});
      Object.entries(pages).forEach(([key, value]) => params.set(`pagina_${key}`, value));
      if (!full) params.set('solo_actual', '1');
      const response = await fetch(`${root.dataset.url}?${params}`, {credentials: 'same-origin', cache: 'no-store', headers: {'Accept': 'application/json'}});
      if (!response.ok || !(response.headers.get('content-type') || '').includes('application/json')) throw new Error('consulta no disponible');
      const data = await response.json();
      lastResponse = performance.now();
      setMqtt(data.conexion_mqtt);
      data.sensores.forEach(sensor => { draw(sensor); if (full) drawHistory(sensor); else appendLatest(sensor); });
      if (full) {
        lastHistory = performance.now() || 1;
        const list = document.getElementById('office-alerts'); list.replaceChildren();
        if (!data.alertas.length) { const li = document.createElement('li'); li.textContent = 'No existen alertas registradas.'; list.append(li); }
        data.alertas.forEach(a => { const li = document.createElement('li'); li.textContent = `${date(a.fecha_deteccion)} · ${a.severidad} · ${a.estado} · ${a.mensaje}`; list.append(li); });
        if (data.total_alertas > data.alertas.length) { const li = document.createElement('li'); li.textContent = `Mostrando las 20 alertas más recientes de ${data.total_alertas}.`; list.append(li); }
      }
      status.textContent = `Consulta actualizada: ${formatter.format(new Date())}`; status.classList.remove('office-error');
    } catch (_) { if (full) historyPending = true; status.textContent = 'No se pudo actualizar. Se conservan las últimas lecturas mostradas.'; status.classList.add('office-error'); }
    finally { loading = false; }
  }
  period.addEventListener('change', () => { Object.keys(pages).forEach(k => { pages[k] = 1; }); historyPending = true; refresh(); });
  root.querySelectorAll('[data-chart]').forEach(panel => {
    const key = panel.dataset.chart;
    panel.querySelector('[data-prev]').addEventListener('click', () => { pages[key] = Math.max(1, (pages[key] || 1) - 1); historyPending = true; refresh(); });
    panel.querySelector('[data-next]').addEventListener('click', () => { pages[key] = (pages[key] || 1) + 1; historyPending = true; refresh(); });
  });
  refresh(); setInterval(refresh, 1000);
  setInterval(() => {
    Object.keys(reception).forEach(updateAge);
    if (lastResponse !== null && performance.now() - lastResponse > 15000) {
      setMqtt('NO_VERIFICADO');
    }
  }, 500);
})();
