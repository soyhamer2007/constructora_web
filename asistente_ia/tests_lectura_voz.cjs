const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function elemento() {
  return {hidden: true, dataset: {}, atributos: {}, eventos: {},
    setAttribute(clave, valor) { this.atributos[clave] = valor; },
    addEventListener(nombre, fn) { this.eventos[nombre] = fn; }};
}
const boton = elemento();
const microfono = elemento();
const chat = elemento();
chat.hidden = false;
chat.dataset.userId = '1';
const elementos = {'chat-ia-lectura': boton, 'chat-ia-microfono': microfono, 'chat-ia': chat};
let iniciar;
const document = {getElementById: id => elementos[id],
  addEventListener: (nombre, fn) => { if (nombre === 'DOMContentLoaded') iniciar = fn; }};
const pronunciados = [];
let cancelaciones = 0;
const vozPeru = {lang: 'es-PE'};
const vozIngles = {lang: 'en-US'};
const speechSynthesis = {getVoices: () => [vozIngles, vozPeru],
  speak: mensaje => pronunciados.push(mensaje), cancel: () => cancelaciones++};
class SpeechSynthesisUtterance { constructor(text) { this.text = text; } }
const window = {speechSynthesis, SpeechSynthesisUtterance, addEventListener() {}};
const valores = {};
const localStorage = {getItem: clave => valores[clave], setItem: (clave, valor) => { valores[clave] = valor; }};
vm.runInNewContext(fs.readFileSync('static/js/asistente_ia_lectura.js', 'utf8'), {window, document, localStorage});
iniciar();
assert.equal(boton.hidden, false);
assert.equal(boton.atributos['aria-pressed'], 'true');
window.iicLectura.hablar('Hola. ¿Cómo estás?');
assert.equal(pronunciados[0].text, 'Hola.');
assert.equal(pronunciados[0].voice, vozPeru);
pronunciados[0].onend();
assert.equal(pronunciados[1].text, '¿Cómo estás?');
boton.eventos.click();
assert.equal(boton.atributos['aria-pressed'], 'false');
assert.equal(valores['iic:asistente:lectura:1'], 'false');
window.iicLectura.hablar('Silencio');
assert.equal(pronunciados.length, 2);
boton.eventos.click();
window.iicLectura.hablar('Respuesta nueva. Segunda frase.');
const anterior = pronunciados[2];
microfono.eventos.click();
anterior.onend();
assert.equal(pronunciados.length, 3);
assert.ok(cancelaciones >= 3);
chat.hidden = true;
window.iicLectura.hablar('Chat cerrado');
assert.equal(pronunciados.length, 3);
