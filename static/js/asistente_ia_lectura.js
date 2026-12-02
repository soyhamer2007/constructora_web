'use strict';

(() => {
  const compatible = 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;
  let habilitada = true;
  let version = 0;
  let boton = null;
  let clave = null;

  function detener() {
    version++;
    if (compatible) window.speechSynthesis.cancel();
  }

  function elegirVoz() {
    const voces = window.speechSynthesis.getVoices();
    const espanolas = voces.filter(voz => /^es(?:[-_]|$)/i.test(voz.lang));
    return espanolas.find(voz => /^es[-_]pe$/i.test(voz.lang))
      || espanolas.find(voz => /^es[-_](mx|us|co|ar|cl)$/i.test(voz.lang))
      || espanolas[0] || null;
  }

  function fragmentos(texto) {
    // Las frases cortas evitan que algunos navegadores corten respuestas extensas.
    const partes = texto.replace(/\s+/g, ' ').trim().match(/[^.!?]+[.!?]?/g) || [];
    const resultado = [];
    for (const parte of partes) {
      const palabras = parte.trim().split(/\s+/);
      let trozo = '';
      for (const palabra of palabras) {
        if (trozo && (trozo.length + palabra.length + 1 > 180)) {
          resultado.push(trozo);
          trozo = '';
        }
        trozo += (trozo ? ' ' : '') + palabra;
      }
      if (trozo) resultado.push(trozo);
    }
    return resultado;
  }

  function hablar(texto) {
    const chat = document.getElementById('chat-ia');
    if (!compatible || !habilitada || !chat || chat.hidden || typeof texto !== 'string' || !texto.trim()) return;
    detener();
    const actual = version;
    const partes = fragmentos(texto);
    const voz = elegirVoz();
    let indice = 0;
    function siguiente() {
      if (actual !== version || !habilitada || indice >= partes.length) return;
      const mensaje = new window.SpeechSynthesisUtterance(partes[indice++]);
      mensaje.lang = voz?.lang || 'es-PE';
      if (voz) mensaje.voice = voz;
      mensaje.rate = 1.02;
      mensaje.pitch = 1.08;
      mensaje.onend = siguiente;
      mensaje.onerror = () => { /* La respuesta escrita permanece disponible. */ };
      try { window.speechSynthesis.speak(mensaje); } catch (_) { /* Reproducción no disponible. */ }
    }
    siguiente();
  }

  function actualizarBoton() {
    boton.setAttribute('aria-pressed', String(habilitada));
    const etiqueta = habilitada ? 'Silenciar respuestas de voz' : 'Activar respuestas de voz';
    boton.setAttribute('aria-label', etiqueta);
    boton.title = etiqueta;
  }

  window.iicLectura = {hablar, detener};
  document.addEventListener('DOMContentLoaded', () => {
    boton = document.getElementById('chat-ia-lectura');
    const chat = document.getElementById('chat-ia');
    if (!compatible || !boton || !chat) return;
    clave = 'iic:asistente:lectura:' + (chat.dataset.userId || 'usuario');
    try { habilitada = localStorage.getItem(clave) !== 'false'; } catch (_) { /* Preferencia opcional. */ }
    actualizarBoton();
    boton.hidden = false;
    boton.addEventListener('click', () => {
      habilitada = !habilitada;
      if (!habilitada) detener();
      try { localStorage.setItem(clave, String(habilitada)); } catch (_) { /* Preferencia opcional. */ }
      actualizarBoton();
    });
    // No dejar que el micrófono vuelva a capturar la voz del asistente.
    document.getElementById('chat-ia-microfono')?.addEventListener('click', detener);
    window.addEventListener('pagehide', detener);
  });
})();
