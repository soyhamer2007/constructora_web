// La consulta rápida debe actualizar tarjeta y gráfica sin recargar el historial.
const assert = require('assert');
const vm = require('vm');
const fs = require('fs');
let now = 100, latest = 1;
const timers = [], urls = [], instances = [];
function element() { return {textContent: '', dataset: {}, hidden: false, disabled: false,
  classList: {add() {}, remove() {}}, addEventListener() {}, replaceChildren() {}, append() {}}; }
const cardParts = Object.fromEntries(['[data-value]', '[data-origin]', '[data-date]', '[data-age]',
  '[data-reading-status]', '[data-capture]', '[data-connection]'].map(k => [k, element()]));
const chartParts = Object.fromEntries(['[data-prev]', '[data-next]', '[data-page]', '[data-empty]', 'canvas'].map(k => [k, element()]));
const card = element(); card.querySelector = key => cardParts[key];
const panel = element(); panel.dataset.chart = 'temperatura'; panel.querySelector = key => chartParts[key];
const period = element(), status = element(), alerts = element(), mqttStatus = element(), help = element(), dot = element(); period.value = 'todo';
const root = {dataset:{url:'/datos/'}, querySelector(q) {return q.startsWith('[data-sensor=') ? card : panel;}, querySelectorAll() {return [panel];}};
class Chart {
  static defaults = {font:{}};
  constructor(canvas, config) { this.data = config.data; instances.push(this); }
  update() {}
}
const measurement = n => ({id:n, valor:String(20+n), unidad:'°C', origen:'SIMULADO',
  fecha_recepcion:`2026-01-01T00:00:0${n}Z`, fecha_medicion:`2026-01-01T00:00:0${n}Z`, actualidad_verificada:true});
const context = {document:{getElementById(id) {return {'smart-office':root,'office-period':period,'office-refresh':status,
  'office-alerts':alerts,'office-mqtt':mqttStatus,'office-mqtt-help':help,'office-mqtt-dot':dot}[id];},createElement:element},
  Chart, getComputedStyle:() => ({fontFamily:'sans-serif'}), Intl, Date, Number, Object, Math, String, URLSearchParams,
  performance:{now:() => now}, setInterval(fn, ms) {timers.push({fn, ms});},
  fetch:async url => {urls.push(url); const sensor={clave:'temperatura',nombre:'Temperatura',ultima:measurement(latest),
    estado_sensor:'EN_VIVO',conexion_mqtt:'RECIBIENDO',edad_recepcion_segundos:1,edad_verificacion_segundos:2,
    limite_antiguedad_segundos:30,limite_verificacion_segundos:20};
    const data = url.includes('solo_actual=1') ? {sensores:[sensor],conexion_mqtt:'RECIBIENDO'} :
      {sensores:[{...sensor,historial:[measurement(latest)],pagina:1,total_paginas:1,total:1}],conexion_mqtt:'RECIBIENDO',alertas:[],total_alertas:0};
    return {ok:true,headers:{get:()=>'application/json'},json:async()=>data};}};
vm.runInNewContext(fs.readFileSync('static/js/smart_office.js','utf8'),context);
async function run() {
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(cardParts['[data-origin]'].textContent,'SIMULANDO');
  assert.equal(cardParts['[data-reading-status]'].textContent,'EN VIVO');
  assert.equal(cardParts['[data-age]'].textContent,'Actualización automática');
  latest=2; now+=1000; timers.find(t=>t.ms===1000).fn();
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(urls[1],/solo_actual=1/);
  assert.match(cardParts['[data-value]'].textContent,/22/);
  assert.deepEqual(Array.from(instances[0].data.datasets[0].data),[21,22]);
  now+=21000; timers.find(t=>t.ms===500).fn();
  assert.notEqual(cardParts['[data-reading-status]'].textContent,'EN VIVO');
  assert.equal(cardParts['[data-origin]'].textContent,'SIMULADO');
  console.log('OK: actualización rápida, gráfica, SIMULANDO y caducidad');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
