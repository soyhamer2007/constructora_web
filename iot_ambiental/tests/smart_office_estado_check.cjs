// Prueba del comportamiento visual sin navegador, red ni base de datos.
const assert = require('assert');
const vm = require('vm');
const fs = require('fs');
let now = 0;
const timers = [];
function element() { return {textContent: '', dataset: {}, hidden: false, disabled: false,
  classList: {add() {}, remove() {}}, addEventListener() {}, replaceChildren() {}, append() {}}; }
const cardParts = Object.fromEntries(['[data-value]', '[data-origin]', '[data-date]', '[data-age]', '[data-reading-status]', '[data-capture]', '[data-connection]'].map(k => [k, element()]));
const chartParts = Object.fromEntries(['[data-prev]', '[data-next]', '[data-page]', '[data-empty]'].map(k => [k, element()]));
const card = element(); card.querySelector = key => cardParts[key];
const panel = element(); panel.dataset.chart = 'movimiento'; panel.querySelector = key => chartParts[key];
const status = element(), period = element(), alerts = element(), mqttStatus = element(), mqttHelp = element(), mqttDot = element(); period.value = 'todo';
const root = {dataset: {url: '/datos/'}, querySelector(q) { return q.startsWith('[data-sensor=') ? card : panel; }, querySelectorAll() { return [panel]; }};
const latest = {id: 1, valor: '0.000', unidad: 'estado', origen: 'SIMULADO', fecha_recepcion: '2026-01-01T00:00:00Z'};
let payload = {sensores: [{clave: 'movimiento', nombre: 'Movimiento', ultima: latest, edad_recepcion_segundos: 5,
  limite_antiguedad_segundos: 15, historial: [], pagina: 1, total_paginas: 1, total: 1}], alertas: [], total_alertas: 0};
const context = {document: {getElementById(id) {return {'smart-office': root, 'office-period': period, 'office-refresh': status, 'office-alerts': alerts, 'office-mqtt': mqttStatus, 'office-mqtt-help': mqttHelp, 'office-mqtt-dot': mqttDot}[id];}, createElement: element},
  Intl, Date, Number, Object, Math, String, URLSearchParams, performance: {now: () => now},
  setInterval(fn, ms) { timers.push({fn, ms}); },
  fetch: async () => ({ok: true, headers: {get: () => 'application/json'}, json: async () => payload})};
vm.runInNewContext(fs.readFileSync('static/js/smart_office.js', 'utf8'), context);
async function run() {
  await new Promise(resolve => setImmediate(resolve));
  assert.match(cardParts['[data-value]'].textContent, /Último: no detectado/);
  assert.match(cardParts['[data-reading-status]'].textContent, /captura no verificada/);
  assert.equal(card.dataset.old, 'true');
  now = 11000; timers.find(t => t.ms === 500).fn();
  assert.equal(card.dataset.old, 'true');
  assert.match(cardParts['[data-reading-status]'].textContent, /DATOS ANTIGUOS/);
  assert.match(cardParts['[data-value]'].textContent, /Último: no detectado/);
  payload = {...payload, sensores: [{...payload.sensores[0], ultima: {...latest, id: 2, valor: '1.000'}, edad_recepcion_segundos: 1}]};
  timers.find(t => t.ms === 1000).fn();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(card.dataset.old, 'true');
  assert.match(cardParts['[data-value]'].textContent, /Último: detectado/);
  assert.match(cardParts['[data-reading-status]'].textContent, /no verificada/);
  assert.match(mqttHelp.textContent, /Wokwi/);
  payload = {...payload, conexion_mqtt: 'ONLINE', sensores: [{...payload.sensores[0], estado_sensor: 'EN_VIVO', edad_captura_segundos: 1}]};
  timers.find(t => t.ms === 1000).fn();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(card.dataset.old, 'false');
  assert.equal(cardParts['[data-reading-status]'].textContent, 'EN VIVO');
  assert.equal(cardParts['[data-origin]'].textContent, 'SIMULANDO');
  assert.equal(cardParts['[data-age]'].textContent, 'Actualización automática');
  assert.equal(mqttStatus.textContent, 'MQTT: ONLINE');
  assert.match(mqttHelp.textContent, /Se reciben lecturas/);
  assert.equal(mqttDot.dataset.state, 'ONLINE');
  now += 16000; timers.find(t => t.ms === 500).fn();
  assert.equal(card.dataset.old, 'true');
  assert.match(cardParts['[data-value]'].textContent, /Último: detectado/);
  console.log('OK: recepción reciente no verificada, antigüedad, fallo de señal y nueva lectura');
}
run().catch(error => { console.error(error); process.exitCode = 1; });
