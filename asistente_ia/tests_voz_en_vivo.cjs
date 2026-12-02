// Simula el reconocimiento del navegador sin necesitar un micrófono físico.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Elemento {
  constructor() {
    this.handlers = {};
    this.classList = {add() {}, remove() {}, toggle() {}};
    this.disabled = false;
    this.hidden = false;
    this.value = '';
    this.maxLength = 2000;
    this.selectionStart = 0;
    this.selectionEnd = 0;
    this.attributes = {};
  }
  addEventListener(nombre, fn) { this.handlers[nombre] = fn; }
  setAttribute(nombre, valor) { this.attributes[nombre] = valor; }
  dispatchEvent() {}
}
const ids = Object.fromEntries([
  'chat-ia-microfono', 'chat-ia-pregunta', 'chat-ia', 'chat-ia-enviar',
  'chat-ia-voz-estado', 'chat-ia-voz-parcial', 'chat-ia-estado',
].map(id => [id, new Elemento()]));
let reconocimiento;
class Reconocimiento {
  constructor() { reconocimiento = this; }
  start() {}
  stop() { this.onend(); }
  abort() {}
}
const document = {
  getElementById: id => ids[id],
  addEventListener: (nombre, fn) => { if (nombre === 'DOMContentLoaded') fn(); },
};
const window = {SpeechRecognition: Reconocimiento, isSecureContext: true, addEventListener() {}};
const contexto = {document, window, navigator: {}, MutationObserver: class { observe() {} },
  Event: class {}, setTimeout, clearTimeout};
vm.runInNewContext(fs.readFileSync('static/js/asistente_ia_voz.js', 'utf8'), contexto);
const boton = ids['chat-ia-microfono'];
const campo = ids['chat-ia-pregunta'];
campo.value = 'Revisar obra'; campo.selectionStart = 7; campo.selectionEnd = 7;
boton.handlers.click();
assert.equal(reconocimiento.interimResults, true);
assert.equal(reconocimiento.continuous, true);
assert.equal(window.iicVoz.activa, true);
reconocimiento.onresult({results: [[{transcript: 'el avance'}]]});
assert.equal(campo.value, 'Revisar el avance obra');
reconocimiento.onresult({results: [[{transcript: 'los gastos'}]]});
assert.equal(campo.value, 'Revisar los gastos obra');
boton.handlers.click();
assert.equal(window.iicVoz.activa, false);
assert.equal(campo.readOnly, undefined);
assert.equal(campo.value, 'Revisar los gastos obra');
boton.handlers.click();
reconocimiento.onerror({error: 'not-allowed'});
assert.match(ids['chat-ia-estado'].textContent, /Permite el acceso/);
assert.equal(window.iicVoz.activa, false);
