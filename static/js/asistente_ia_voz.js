'use strict';

document.addEventListener('DOMContentLoaded', () => {
  const boton = document.getElementById('chat-ia-microfono');
  const campo = document.getElementById('chat-ia-pregunta');
  if (!boton || !campo) return;
  const chat = document.getElementById('chat-ia');
  const enviar = document.getElementById('chat-ia-enviar');
  const estado = document.getElementById('chat-ia-voz-estado');
  const parcial = document.getElementById('chat-ia-voz-parcial');
  const estadoChat = document.getElementById('chat-ia-estado');
  const Reconocimiento = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (Reconocimiento && window.isSecureContext) {
    iniciarDictadoEnVivo(Reconocimiento, {boton, campo, chat, enviar, estado, estadoChat});
    return;
  }
  const medidor = document.createElement('meter');
  medidor.min = 0; medidor.max = 100; medidor.value = 0;
  medidor.className = 'chat-voice-level';
  medidor.setAttribute('aria-label', 'Volumen recibido del micrófono');
  medidor.hidden = true;
  let sesion = null;
  const MAX_BYTES = 1500000;
  const tipos = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
  const mime = window.MediaRecorder && tipos.find(t => MediaRecorder.isTypeSupported(t));
  function aviso(texto, error = false) {
    estado.textContent = texto;
    estado.classList.toggle('chat-voice-error', error);
    if (error && estadoChat) {
      estadoChat.textContent = texto;
      estadoChat.classList.add('chat-error');
    }
  }
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !mime) {
    const mensaje = !window.isSecureContext
      ? 'El micrófono requiere HTTPS o localhost. Abre el sistema con una conexión segura.'
      : 'Este navegador no permite grabar audio compatible. Actualízalo o utiliza Chrome o Edge.';
    boton.disabled = enviar.disabled;
    boton.title = mensaje;
    boton.addEventListener('click', () => aviso(mensaje, true));
    new MutationObserver(() => { boton.disabled = enviar.disabled; })
      .observe(enviar, {attributes: true, attributeFilter: ['disabled']});
    return;
  }
  function liberar(actual) {
    clearTimeout(actual.permiso); clearTimeout(actual.limite); clearTimeout(actual.red);
    clearTimeout(actual.esperaStop); clearInterval(actual.nivel);
    actual.stream?.getTracks().forEach(track => { track.onended = null; track.stop(); });
    if (actual.audioContext && actual.audioContext.state !== 'closed') actual.audioContext.close().catch(() => {});
  }
  function finalizar(actual, mensaje, error = false) {
    if (sesion !== actual) return;
    sesion = null;
    actual.controller.abort();
    if (actual.grabador?.state !== 'inactive') { try { actual.grabador?.stop(); } catch (_) {} }
    liberar(actual);
    campo.readOnly = actual.soloLectura;
    enviar.disabled = actual.enviarDeshabilitado;
    boton.disabled = enviar.disabled;
    boton.classList.remove('is-listening');
    boton.setAttribute('aria-pressed', 'false');
    boton.setAttribute('aria-label', 'Dictar pregunta por voz');
    boton.title = 'Dictar pregunta por voz';
    medidor.hidden = true; medidor.value = 0;
    parcial.hidden = true; parcial.textContent = '';
    aviso(mensaje, error);
  }
  function cancelar() {
    if (sesion) finalizar(sesion, 'Micrófono apagado. Tu texto se conserva.');
  }
  async function transcribir(actual) {
    clearTimeout(actual.esperaStop);
    liberar(actual);
    medidor.hidden = true;
    if (sesion !== actual) return;
    const audio = new Blob(actual.partes, {type: actual.grabador.mimeType || mime});
    actual.partes = [];
    if (audio.size < 128 || audio.size > MAX_BYTES) {
      finalizar(actual, 'No recibimos un audio válido. Graba una pregunta breve y vuelve a intentarlo.', true);
      return;
    }
    actual.fase = 'transcribiendo';
    boton.setAttribute('aria-label', 'Cancelar transcripción');
    boton.title = 'Cancelar transcripción';
    aviso('Convirtiendo tu voz en texto…');
    actual.red = setTimeout(() => finalizar(actual, 'La transcripción tardó demasiado. Vuelve a intentarlo.', true), 35000);
    try {
      const respuesta = await fetch(boton.dataset.transcripcionUrl, {
        method: 'POST', credentials: 'same-origin',
        headers: {'Content-Type': audio.type,
          'X-CSRFToken': document.querySelector('#chat-ia-form [name=csrfmiddlewaretoken]').value},
        body: audio, signal: actual.controller.signal,
      });
      if (sesion !== actual) return;
      if (respuesta.redirected || respuesta.status === 401 || respuesta.status === 403) {
        throw new Error('Tu sesión no permite esta consulta. Recarga la página e inicia sesión.');
      }
      const datos = await respuesta.json();
      if (!respuesta.ok) throw new Error(datos.error || 'No se pudo transcribir la grabación.');
      if (typeof datos.texto !== 'string' || !datos.texto.trim() || datos.texto.length > 2000) {
        throw new Error('No se reconoció una frase clara. Acércate al micrófono y vuelve a intentarlo.');
      }
      const inicio = actual.prefijo + (actual.prefijo && !/\s$/.test(actual.prefijo) ? ' ' : '');
      const fin = (actual.sufijo && !/^[\s,.!?;:]/.test(actual.sufijo) ? ' ' : '') + actual.sufijo;
      if (inicio.length + datos.texto.length + fin.length > campo.maxLength) {
        throw new Error('El dictado supera el espacio disponible. Recorta tu pregunta y graba una frase más breve.');
      }
      campo.value = inicio + datos.texto.trim() + fin;
      campo.dispatchEvent(new Event('input', {bubbles: true}));
      finalizar(actual, 'Dictado listo. Revisa el texto y pulsa Enviar.');
      if (!chat.hidden) campo.focus();
    } catch (error) {
      if (sesion === actual) finalizar(actual,
        error instanceof TypeError || error instanceof SyntaxError
          ? 'No se pudo conectar para transcribir. Tu texto se conserva; vuelve a intentarlo.' : error.message, true);
    }
  }
  function detener() {
    if (!sesion) return;
    const actual = sesion;
    if (actual.fase !== 'grabando') { cancelar(); return; }
    actual.fase = 'deteniendo';
    clearTimeout(actual.limite); clearInterval(actual.nivel);
    aviso('Terminando la grabación…');
    actual.esperaStop = setTimeout(() => finalizar(actual, 'No se pudo completar la grabación. Inténtalo de nuevo.', true), 4000);
    try { actual.grabador.stop(); } catch (_) { finalizar(actual, 'La grabación se interrumpió. Vuelve a intentarlo.', true); }
  }
  window.iicVoz = {get activa() {return !!sesion;}, detener, cancelar};
  boton.disabled = enviar.disabled;
  new MutationObserver(() => { if (!sesion) boton.disabled = enviar.disabled; })
    .observe(enviar, {attributes: true, attributeFilter: ['disabled']});
  boton.addEventListener('click', async () => {
    if (sesion) { detener(); return; }
    if (enviar.disabled || chat.hidden) return;
    if (campo.value.length >= campo.maxLength) { aviso('Recorta la pregunta antes de dictar.', true); return; }
    const actual = {fase: 'permiso', partes: [], bytes: 0, controller: new AbortController(),
      prefijo: campo.value.slice(0, campo.selectionStart), sufijo: campo.value.slice(campo.selectionEnd),
      soloLectura: campo.readOnly, enviarDeshabilitado: enviar.disabled};
    sesion = actual;
    campo.readOnly = true; enviar.disabled = true;
    boton.setAttribute('aria-pressed', 'true');
    boton.setAttribute('aria-label', 'Cancelar activación del micrófono');
    aviso('Permite el uso del micrófono en el aviso de tu navegador.');
    actual.permiso = setTimeout(() => finalizar(actual,
      'El navegador no dio acceso al micrófono. Revisa el permiso junto a la dirección de la página y vuelve a pulsarlo.', true), 15000);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({audio: {
        echoCancellation: true, noiseSuppression: true, autoGainControl: true,
      }, video: false});
      if (sesion !== actual) { stream.getTracks().forEach(t => t.stop()); return; }
      clearTimeout(actual.permiso); actual.stream = stream;
      stream.getAudioTracks().forEach(track => { track.onended = () => {
        if (sesion === actual) finalizar(actual, 'El micrófono se desconectó. Revisa el dispositivo y vuelve a intentarlo.', true);
      }; });
      actual.grabador = new MediaRecorder(stream, {mimeType: mime, audioBitsPerSecond: 64000});
      actual.grabador.ondataavailable = (evento) => {
        if (sesion !== actual || !evento.data.size) return;
        actual.bytes += evento.data.size;
        if (actual.bytes > MAX_BYTES) { finalizar(actual, 'La grabación excedió el tamaño permitido. Graba una pregunta más breve.', true); return; }
        actual.partes.push(evento.data);
      };
      actual.grabador.onerror = () => finalizar(actual, 'No se pudo grabar el micrófono. Revisa el dispositivo y vuelve a intentarlo.', true);
      actual.grabador.onstop = () => transcribir(actual);
      actual.grabador.start(250);
      actual.fase = 'grabando'; actual.inicio = Date.now();
      boton.classList.add('is-listening');
      boton.setAttribute('aria-label', 'Terminar grabación y transcribir');
      boton.title = 'Terminar grabación y transcribir';
      aviso('Micrófono activo. Habla y vuelve a pulsarlo para transcribir.');
      try {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        actual.audioContext = new AudioContext();
        actual.audioContext.resume().catch(() => {});
        if (sesion !== actual || actual.fase !== 'grabando') return;
        const analizador = actual.audioContext.createAnalyser();
        analizador.fftSize = 256;
        actual.audioContext.createMediaStreamSource(stream).connect(analizador);
        actual.analizador = analizador;
        actual.muestras = new Uint8Array(analizador.fftSize);
        medidor.hidden = false;
      } catch (_) { /* La captura sigue funcionando aunque no haya medidor. */ }
      if (sesion !== actual) return;
      actual.nivel = setInterval(() => {
        if (sesion !== actual) return;
        const segundos = Math.floor((Date.now() - actual.inicio) / 1000);
        if (actual.analizador) {
          actual.analizador.getByteTimeDomainData(actual.muestras);
          const rms = Math.sqrt(actual.muestras.reduce((s,v) => s + ((v-128)/128)**2,0) / actual.muestras.length);
          medidor.value = Math.min(100, rms * 600);
          if (rms > .006) actual.hayVolumen = true;
        }
        aviso(segundos > 5 && actual.analizador && !actual.hayVolumen
          ? `Grabando · ${segundos} s. No detecto volumen: revisa el micrófono seleccionado.`
          : `Grabando · ${segundos} / 45 s. Pulsa el micrófono para transcribir.`);
      }, 500);
      actual.limite = setTimeout(detener, 45000);
    } catch (error) {
      if (sesion !== actual) return;
      const errores = {
        NotAllowedError: 'El micrófono está bloqueado. Permite su uso en el navegador y en los ajustes de privacidad del dispositivo.',
        NotFoundError: 'No se encontró un micrófono. Conecta uno y vuelve a intentarlo.',
        NotReadableError: 'No se puede abrir el micrófono. Cierra otras aplicaciones que lo estén usando e inténtalo de nuevo.',
      };
      finalizar(actual, errores[error.name] || 'No se pudo activar el micrófono. Revisa sus permisos y vuelve a intentarlo.', true);
    }
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancelar(); });
  window.addEventListener('pagehide', cancelar);
  new MutationObserver(() => { if (chat.hidden) cancelar(); })
    .observe(chat, {attributes: true, attributeFilter: ['hidden']});
});

function iniciarDictadoEnVivo(Reconocimiento, {boton, campo, chat, enviar, estado, estadoChat}) {
  let sesion = null;

  function aviso(texto, error = false) {
    estado.textContent = texto;
    if (estadoChat && error) {
      estadoChat.textContent = texto;
      estadoChat.classList.add('chat-error');
    }
  }

  function mostrar(actual, texto) {
    const antes = actual.prefijo + (actual.prefijo && texto && !/\s$/.test(actual.prefijo) ? ' ' : '');
    const despues = (actual.sufijo && texto && !/^[\s,.!?;:]/.test(actual.sufijo) ? ' ' : '') + actual.sufijo;
    const espacio = Math.max(0, campo.maxLength - antes.length - despues.length);
    campo.value = antes + texto.slice(0, espacio) + despues;
    campo.dispatchEvent(new Event('input', {bubbles: true}));
    if (texto.length > espacio) detener();
  }

  function finalizar(actual, mensaje, error = false) {
    if (sesion !== actual) return;
    sesion = null;
    clearTimeout(actual.espera);
    clearTimeout(actual.reinicio);
    campo.readOnly = actual.soloLectura;
    enviar.disabled = actual.enviarDeshabilitado;
    boton.disabled = enviar.disabled;
    boton.classList.remove('is-listening');
    boton.setAttribute('aria-pressed', 'false');
    boton.setAttribute('aria-label', 'Dictar pregunta por voz');
    boton.title = 'Dictar pregunta por voz';
    aviso(mensaje, error);
  }

  function detener() {
    const actual = sesion;
    if (!actual || actual.deteniendo) return;
    actual.deteniendo = true;
    clearTimeout(actual.reinicio);
    try { actual.reconocimiento.stop(); } catch (_) { finalizar(actual, 'Dictado finalizado.'); return; }
    actual.espera = setTimeout(() => finalizar(actual, 'Dictado finalizado.'), 2000);
  }

  function cancelar() {
    const actual = sesion;
    if (!actual) return;
    finalizar(actual, 'Micrófono apagado.');
    try { actual.reconocimiento.abort(); } catch (_) { /* Ya terminó. */ }
  }

  window.iicVoz = {get activa() { return !!sesion; }, detener, cancelar};
  boton.disabled = enviar.disabled;
  new MutationObserver(() => { if (!sesion) boton.disabled = enviar.disabled; })
    .observe(enviar, {attributes: true, attributeFilter: ['disabled']});

  boton.addEventListener('click', () => {
    if (sesion) { detener(); return; }
    if (enviar.disabled || chat.hidden) return;
    if (campo.value.length >= campo.maxLength) {
      aviso('Recorta la pregunta antes de dictar.', true);
      return;
    }
    if (estadoChat) { estadoChat.textContent = ''; estadoChat.classList.remove('chat-error'); }
    const reconocimiento = new Reconocimiento();
    reconocimiento.lang = 'es-PE';
    reconocimiento.continuous = true;
    reconocimiento.interimResults = true;
    reconocimiento.maxAlternatives = 1;
    const actual = {
      reconocimiento, deteniendo: false, acumulado: '', ultimo: '',
      prefijo: campo.value.slice(0, campo.selectionStart),
      sufijo: campo.value.slice(campo.selectionEnd),
      soloLectura: campo.readOnly, enviarDeshabilitado: enviar.disabled,
    };
    sesion = actual;
    campo.readOnly = true;
    enviar.disabled = true;
    boton.classList.add('is-listening');
    boton.setAttribute('aria-pressed', 'true');
    boton.setAttribute('aria-label', 'Detener dictado');
    boton.title = 'Detener dictado';
    aviso('Micrófono activo.');
    reconocimiento.onresult = (evento) => {
      if (sesion !== actual) return;
      let texto = '';
      for (let i = 0; i < evento.results.length; i++) texto += evento.results[i][0].transcript;
      actual.ultimo = texto.trim();
      mostrar(actual, [actual.acumulado, actual.ultimo].filter(Boolean).join(' '));
    };
    reconocimiento.onerror = (evento) => {
      if (sesion !== actual) return;
      if (evento.error === 'no-speech') return;
      const mensajes = {
        'not-allowed': 'Permite el acceso al micrófono en el navegador para usar el dictado.',
        'service-not-allowed': 'El servicio de reconocimiento de voz no está disponible en este navegador.',
        'audio-capture': 'No se pudo acceder al micrófono. Comprueba que esté conectado.',
        'network': 'El reconocimiento de voz necesita conexión. Comprueba tu conexión e inténtalo de nuevo.',
      };
      finalizar(actual, mensajes[evento.error] || 'No se pudo reconocer la voz. Inténtalo de nuevo.', true);
    };
    reconocimiento.onend = () => {
      if (sesion !== actual) return;
      if (actual.deteniendo) { finalizar(actual, 'Dictado finalizado.'); return; }
      actual.acumulado = [actual.acumulado, actual.ultimo].filter(Boolean).join(' ');
      actual.ultimo = '';
      actual.reinicio = setTimeout(() => {
        if (sesion !== actual || actual.deteniendo) return;
        try { reconocimiento.start(); } catch (_) { finalizar(actual, 'No se pudo continuar el dictado. Inténtalo de nuevo.', true); }
      }, 250);
    };
    try { reconocimiento.start(); } catch (_) { finalizar(actual, 'No se pudo activar el micrófono. Inténtalo de nuevo.', true); }
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancelar(); });
  window.addEventListener('pagehide', cancelar);
  new MutationObserver(() => { if (chat.hidden) cancelar(); })
    .observe(chat, {attributes: true, attributeFilter: ['hidden']});
}
