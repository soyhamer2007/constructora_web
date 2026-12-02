'use strict';

const historialIA = [];
const prefijoHistorialIA = 'iic:asistente:v1:';
let claveHistorialIA = null;
let origenFocoIA = null;
let conversacionIA = null;

function abrirChatIA(pregunta) {
  const chat = document.getElementById('chat-ia');
  if (!chat) return;
  if (chat.hidden) origenFocoIA = document.activeElement;
  chat.hidden = false;
  const launcher = document.getElementById('boton-ia');
  if (launcher) launcher.setAttribute('aria-expanded', 'true');
  const campo = document.getElementById('chat-ia-pregunta');
  if (typeof pregunta === 'string' && pregunta) {
    window.iicVoz?.cancelar();
    campo.value = pregunta;
    ajustarCampoIA();
  }
  campo.focus();
  campo.setSelectionRange(campo.value.length, campo.value.length);
  const mensajes = document.getElementById('chat-ia-mensajes');
  mensajes.scrollTop = historialIA.length ? mensajes.scrollHeight : 0;
}

function cerrarChatIA() {
  window.iicVoz?.cancelar();
  window.iicLectura?.detener();
  const chat = document.getElementById('chat-ia');
  if (!chat || chat.dataset.fullPage === 'true') return;
  chat.hidden = true;
  const launcher = document.getElementById('boton-ia');
  if (launcher) launcher.setAttribute('aria-expanded', 'false');
  const destino = origenFocoIA && origenFocoIA.isConnected
    ? origenFocoIA : launcher;
  if (destino) destino.focus();
}

function ajustarCampoIA() {
  const campo = document.getElementById('chat-ia-pregunta');
  campo.style.height = 'auto';
  campo.style.height = Math.min(campo.scrollHeight, 110) + 'px';
}

function guardarHistorialIA() {
  if (!claveHistorialIA) return;
  try {
    sessionStorage.setItem(claveHistorialIA, JSON.stringify(historialIA.slice(-60)));
  } catch (_) {
    // Storage may be unavailable or full; the live conversation remains usable.
  }
}

function agregarMensaje(texto, tipo, guardar = true, seleccion = null, conservaSeleccion = false) {
  const mensajes = document.getElementById('chat-ia-mensajes');
  document.getElementById('chat-ia-bienvenida').hidden = true;
  const esUsuario = tipo === 'usuario';
  const mensaje = document.createElement('article');
  mensaje.className = 'chat-message ' + (esUsuario ? 'chat-message-user' : 'chat-message-ai');
  const avatar = document.createElement('span');
  avatar.className = 'chat-avatar';
  avatar.setAttribute('aria-hidden', 'true');
  avatar.textContent = esUsuario ? 'TÚ' : 'IA';
  const contenido = document.createElement('div');
  contenido.className = 'chat-message-content';
  const etiqueta = document.createElement('span');
  etiqueta.className = 'chat-message-label';
  etiqueta.textContent = esUsuario ? 'Tú' : 'Asistente IIC';
  const burbuja = document.createElement('p');
  burbuja.className = 'chat-bubble';
  // Responses and restored history are text, never executable markup.
  burbuja.textContent = texto;
  contenido.append(etiqueta, burbuja);
  mensaje.append(avatar, contenido);
  mensajes.appendChild(mensaje);
  mensajes.scrollTop = mensajes.scrollHeight;
  if (guardar) {
    historialIA.push({ texto, tipo: esUsuario ? 'usuario' : 'ia', conservaSeleccion, ...(seleccion ? { seleccion } : {}) });
    if (historialIA.length > 60) historialIA.splice(0, historialIA.length - 60);
    guardarHistorialIA();
  }
  return contenido;
}

function cargarHistorialIA() {
  const usuario = document.getElementById('chat-ia').dataset.userId;
  if (!usuario || !/^\d+$/.test(usuario)) return;
  claveHistorialIA = prefijoHistorialIA + usuario;
  const claveConversacion = claveHistorialIA + ':conversacion';
  try {
    // A second account in the same tab must never restore the previous account's chat.
    for (let i = sessionStorage.length - 1; i >= 0; i--) {
      const clave = sessionStorage.key(i);
      if (clave && clave.startsWith(prefijoHistorialIA) &&
          clave !== claveHistorialIA && clave !== claveConversacion) {
        sessionStorage.removeItem(clave);
      }
    }
    conversacionIA = sessionStorage.getItem(claveConversacion);
    if (!conversacionIA || !/^[A-Za-z0-9_-]{8,64}$/.test(conversacionIA)) {
      conversacionIA = crypto.randomUUID ? crypto.randomUUID() : (
        Date.now().toString(36) + Math.random().toString(36).slice(2)
      );
      sessionStorage.setItem(claveConversacion, conversacionIA);
    }
    const guardado = JSON.parse(sessionStorage.getItem(claveHistorialIA) || '[]');
    if (!Array.isArray(guardado)) return;
    const ultimos = guardado.slice(-60);
    let indiceSeleccion = -1;
    for (let i = ultimos.length - 1; i >= 0; i--) {
      const mensaje = ultimos[i];
      if (!mensaje || mensaje.tipo !== 'ia') continue;
      if (mensaje.seleccion) { indiceSeleccion = i; break; }
      if (mensaje.conservaSeleccion !== true) break;
    }
    for (const [indice, mensaje] of ultimos.entries()) {
      if (mensaje && typeof mensaje.texto === 'string' && mensaje.texto.length <= 50000 &&
          (mensaje.tipo === 'usuario' || mensaje.tipo === 'ia')) {
        const seleccion = indice === indiceSeleccion ? mensaje.seleccion : null;
        historialIA.push({ texto: mensaje.texto, tipo: mensaje.tipo, conservaSeleccion: mensaje.conservaSeleccion === true, ...(seleccion ? { seleccion } : {}) });
        const contenido = agregarMensaje(mensaje.texto, mensaje.tipo, false);
        if (seleccion) mostrarProyectosIA(seleccion, contenido);
      }
    }
  } catch (_) {
    // An invalid history or disabled storage must not prevent asking a question.
  }
  if (!conversacionIA) {
    conversacionIA = Date.now().toString(36) + Math.random().toString(36).slice(2);
  }
}

async function limpiarHistorialIA() {
  window.iicVoz?.cancelar();
  window.iicLectura?.detener();
  const enviar = document.getElementById('chat-ia-enviar');
  const limpiar = document.getElementById('chat-ia-limpiar');
  const form = document.getElementById('chat-ia-form');
  const estado = document.getElementById('chat-ia-estado');
  if (enviar.disabled) return;
  enviar.disabled = true;
  limpiar.disabled = true;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(form.action, {
      method: 'POST', credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]').value,
      },
      body: JSON.stringify({ reiniciar: true, conversacion: conversacionIA }), signal: controller.signal,
    });
    if (!response.ok || response.redirected) throw new Error('No se pudo reiniciar.');
  } catch (_) {
    estado.textContent = 'No se pudo reiniciar la conversación. Recarga la página e inténtalo nuevamente.';
    estado.classList.add('chat-error');
    return;
  } finally {
    clearTimeout(timeout);
    enviar.disabled = false;
    limpiar.disabled = false;
  }
  historialIA.length = 0;
  document.querySelectorAll('#chat-ia-mensajes .chat-message').forEach((mensaje) => mensaje.remove());
  document.getElementById('chat-ia-bienvenida').hidden = false;
  document.getElementById('chat-ia-estado').textContent = 'Conversación reiniciada.';
  document.getElementById('chat-ia-estado').classList.remove('chat-error');
  if (claveHistorialIA) {
    try { sessionStorage.removeItem(claveHistorialIA); } catch (_) { /* Storage is optional. */ }
  }
  document.getElementById('chat-ia-pregunta').focus();
}

function mostrarProyectosIA(datos, contenido) {
  if (datos.tipo !== 'seleccion_proyecto' || !Array.isArray(datos.proyectos)) return;
  if (!contenido || datos.proyectos.length === 0) return;
  const panel = document.createElement('section');
  panel.className = 'chat-project-picker';
  panel.setAttribute('aria-label', 'Seleccionar proyecto');
  const cabecera = document.createElement('div');
  cabecera.className = 'chat-project-heading';
  const titulo = document.createElement('strong');
  titulo.textContent = 'Selecciona un proyecto';
  const contador = document.createElement('span');
  const total = Number.isSafeInteger(datos.total_proyectos) ? datos.total_proyectos : datos.proyectos.length;
  contador.textContent = `${total} ${total === 1 ? 'proyecto' : 'proyectos'}`;
  cabecera.append(titulo, contador);
  panel.appendChild(cabecera);
  const opciones = document.createElement('div');
  opciones.className = 'chat-project-options';
  for (const [indice, proyecto] of datos.proyectos.entries()) {
    if (!Number.isSafeInteger(proyecto.id) || typeof proyecto.nombre !== 'string') continue;
    const boton = document.createElement('button');
    boton.type = 'button';
    boton.className = 'chat-project-option';
    const icono = document.createElement('span');
    icono.className = 'chat-project-icon';
    icono.setAttribute('aria-hidden', 'true');
    icono.textContent = String(indice + 1).padStart(2, '0');
    const detalle = document.createElement('span');
    detalle.className = 'chat-project-detail';
    const nombre = document.createElement('strong');
    nombre.textContent = proyecto.nombre;
    const ubicacion = document.createElement('small');
    ubicacion.textContent = typeof proyecto.ubicacion === 'string' && proyecto.ubicacion.trim()
      ? proyecto.ubicacion : 'Proyecto registrado';
    const flecha = document.createElement('span');
    flecha.className = 'chat-project-arrow';
    flecha.setAttribute('aria-hidden', 'true');
    flecha.textContent = '→';
    detalle.append(nombre, ubicacion);
    boton.append(icono, detalle, flecha);
    boton.addEventListener('click', () => enviarPreguntaIA(null, proyecto, panel));
    opciones.appendChild(boton);
  }
  panel.appendChild(opciones);
  const pie = document.createElement('div');
  pie.className = 'chat-project-footer';
  const ayuda = document.createElement('span');
  ayuda.textContent = 'También puedes escribir el nombre o número.';
  pie.appendChild(ayuda);
  const pagina = Number.isSafeInteger(datos.pagina) ? datos.pagina : 1;
  const paginas = Number.isSafeInteger(datos.total_paginas) ? datos.total_paginas : 1;
  if (paginas > 1) {
    const navegacion = document.createElement('div');
    navegacion.className = 'chat-project-pagination';
    for (const [etiqueta, comando, habilitado] of [
      ['Anterior', 'anterior', pagina > 1], ['Siguiente', 'siguiente', pagina < paginas],
    ]) {
      const boton = document.createElement('button');
      boton.type = 'button';
      boton.textContent = etiqueta;
      boton.disabled = !habilitado;
      boton.addEventListener('click', () => enviarPreguntaIA(null, null, panel, comando));
      navegacion.appendChild(boton);
    }
    const indicador = document.createElement('span');
    indicador.textContent = `${pagina} / ${paginas}`;
    navegacion.insertBefore(indicador, navegacion.lastChild);
    pie.appendChild(navegacion);
  }
  panel.appendChild(pie);
  contenido.appendChild(panel);
  const mensajes = document.getElementById('chat-ia-mensajes');
  mensajes.scrollTop = mensajes.scrollHeight;
}

async function enviarPreguntaIA(event, proyecto = null, opciones = null, textoForzado = null) {
  if (event) event.preventDefault();
  if (window.iicVoz?.activa) { window.iicVoz.detener(); return; }
  const form = document.getElementById('chat-ia-form');
  const campo = document.getElementById('chat-ia-pregunta');
  const enviar = document.getElementById('chat-ia-enviar');
  const limpiar = document.getElementById('chat-ia-limpiar');
  const estado = document.getElementById('chat-ia-estado');
  const escribiendo = document.getElementById('chat-ia-escribiendo');
  const pregunta = proyecto ? '' : (textoForzado || campo.value.trim());
  if ((!pregunta && !proyecto) || enviar.disabled) return;
  window.iicLectura?.detener();
  const estadosBotones = opciones ? Array.from(opciones.querySelectorAll('button'), (boton) => [boton, boton.disabled]) : [];
  estadosBotones.forEach(([boton]) => { boton.disabled = true; });

  const ultimoMensaje = historialIA[historialIA.length - 1];
  const reintentoPendiente = ultimoMensaje && ultimoMensaje.tipo === 'usuario' && ultimoMensaje.texto === pregunta;
  if (!proyecto && !reintentoPendiente) agregarMensaje(pregunta, 'usuario');
  if (!proyecto && !textoForzado) campo.value = '';
  ajustarCampoIA();
  enviar.disabled = true;
  limpiar.disabled = true;
  escribiendo.hidden = false;
  estado.classList.remove('chat-error');
  estado.textContent = 'Preparando tu respuesta…';
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 60000);

  try {
    const response = await fetch(form.action, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]').value,
      },
      body: JSON.stringify(proyecto
        ? { proyecto_id: proyecto.id, conversacion: conversacionIA }
        : { pregunta, conversacion: conversacionIA }),
      signal: controller.signal,
    });
    if (response.redirected || response.status === 401) {
      if (claveHistorialIA) {
        try { sessionStorage.removeItem(claveHistorialIA); } catch (_) { /* Storage is optional. */ }
      }
      throw new Error('Tu sesión ha expirado. Recarga la página e inicia sesión nuevamente.');
    }
    if (response.status === 403) {
      throw new Error('No tienes permiso para consultar esta información.');
    }
    if (!response.ok) throw new Error('No se pudo completar la consulta. Inténtalo nuevamente.');
    const datos = await response.json();
    if (!datos || typeof datos.respuesta !== 'string' || !datos.respuesta.trim()) {
      throw new Error('El servidor no devolvió una respuesta válida. Inténtalo nuevamente.');
    }
    if (proyecto) agregarMensaje(proyecto.nombre, 'usuario');
    const seleccion = datos.tipo === 'seleccion_proyecto' && Array.isArray(datos.proyectos) ? {
      tipo: datos.tipo, proyectos: datos.proyectos, pagina: datos.pagina,
      total_paginas: datos.total_paginas, total_proyectos: datos.total_proyectos,
    } : null;
    const conservaSeleccion = datos.conserva_seleccion === true;
    if (seleccion || !conservaSeleccion) {
      document.querySelectorAll('#chat-ia-mensajes .chat-project-picker').forEach((panel) => panel.remove());
    }
    const texto = seleccion && typeof datos.mensaje_visual === 'string' ? datos.mensaje_visual : datos.respuesta;
    const contenido = agregarMensaje(texto, 'ia', true, seleccion, conservaSeleccion);
    if (seleccion) mostrarProyectosIA(seleccion, contenido);
    window.iicLectura?.hablar(texto);
    estado.textContent = '';
  } catch (error) {
    estado.classList.add('chat-error');
    estado.textContent = error.name === 'AbortError'
      ? 'La consulta tardó demasiado. Inténtalo nuevamente.'
      : error instanceof TypeError || error instanceof SyntaxError
        ? 'No se pudo conectar con el asistente. Inténtalo nuevamente.'
        : error.message;
    estadosBotones.forEach(([boton, deshabilitado]) => { boton.disabled = deshabilitado; });
    if (!proyecto && !textoForzado && !campo.value) campo.value = pregunta;
    ajustarCampoIA();
  } finally {
    clearTimeout(timeout);
    enviar.disabled = false;
    limpiar.disabled = false;
    escribiendo.hidden = true;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const chat = document.getElementById('chat-ia');
  if (!chat) return;
  cargarHistorialIA();
  const launcher = document.getElementById('boton-ia');
  if (launcher) launcher.addEventListener('click', () => {
    if (chat.hidden) abrirChatIA();
    else cerrarChatIA();
  });
  const cerrar = document.getElementById('chat-ia-cerrar');
  if (cerrar) cerrar.addEventListener('click', cerrarChatIA);
  document.getElementById('chat-ia-limpiar').addEventListener('click', limpiarHistorialIA);
  document.getElementById('chat-ia-form').addEventListener('submit', enviarPreguntaIA);
  const ampliar = document.getElementById('chat-ia-ampliar');
  if (ampliar) ampliar.addEventListener('click', (event) => {
    const ampliado = chat.classList.toggle('chat-expanded');
    event.currentTarget.setAttribute('aria-pressed', String(ampliado));
    event.currentTarget.setAttribute('aria-label', ampliado ? 'Reducir conversación' : 'Ampliar conversación');
    event.currentTarget.title = ampliado ? 'Reducir conversación' : 'Ampliar conversación';
  });
  document.addEventListener('click', (event) => {
    const disparador = event.target.closest('[data-open-assistant], [data-assistant-question]');
    if (!disparador) return;
    event.preventDefault();
    abrirChatIA(disparador.dataset.assistantQuestion);
  });
  const campo = document.getElementById('chat-ia-pregunta');
  campo.addEventListener('input', ajustarCampoIA);
  campo.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      enviarPreguntaIA();
    }
  });
  if (chat.dataset.fullPage === 'true') {
    const parametros = new URLSearchParams(window.location.search);
    const consultas = {
      alertas: 'Revisa las alertas del proyecto ',
      evaluacion: 'Realiza una evaluación general del proyecto ',
    };
    const consulta = consultas[parametros.get('consulta')];
    if (typeof consulta === 'string') {
      const proyecto = (parametros.get('proyecto') || '').trim().slice(0, 200);
      abrirChatIA(consulta + proyecto);
    }
  }
  chat.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && chat.dataset.fullPage !== 'true') {
      event.preventDefault();
      cerrarChatIA();
    }
  });
});
