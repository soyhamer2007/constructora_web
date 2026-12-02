(() => {
  'use strict';
  const root = document.querySelector('[data-qr-attendance]');
  if (!root) return;
  const estado = document.getElementById('qr-status');
  const resultado = document.getElementById('worker-result');
  const campo = document.getElementById('qr-project-field');
  const proyecto = document.getElementById('proyecto');
  const registrar = document.getElementById('qr-register');
  const siguiente = document.getElementById('qr-next');
  let ocupado = false, trabajador = null, guardando = false;

  async function guardar() {
    if (guardando || !trabajador) return;
    if (trabajador.requiere_proyecto && !proyecto.value) {
      estado.textContent = 'Selecciona una obra asignada antes de registrar.';
      proyecto.focus(); return;
    }
    guardando = true; registrar.disabled = true; siguiente.disabled = true;
    estado.textContent = 'Registrando asistencia…';
    try {
      const datos = new FormData();
      datos.append('trabajador_id', trabajador.id);
      if (trabajador.requiere_proyecto) datos.append('proyecto_id', proyecto.value);
      const response = await fetch(root.dataset.registerUrl, {
        method: 'POST', headers: {'X-CSRFToken': root.querySelector('[name=csrfmiddlewaretoken]').value}, body: datos,
      });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.mensaje || 'No se pudo registrar la asistencia.');
      estado.textContent = `${data.mensaje} ${data.hora} · ${data.proyecto || 'Oficina administrativa'}`;
      campo.hidden = true;
    } catch (error) {
      estado.textContent = `${error.message || 'No se pudo confirmar el registro.'} Consulta el historial antes de volver a escanear.`;
      // No reintentar automáticamente un POST cuya respuesta pudo perderse.
      campo.hidden = true;
    } finally { guardando = false; siguiente.hidden = false; siguiente.disabled = false; }
  }

  async function detectar(codigo) {
    if (ocupado) return;
    ocupado = true; siguiente.hidden = true; campo.hidden = true;
    estado.textContent = 'Identificando trabajador…';
    try {
      const response = await fetch(`${root.dataset.workerUrl}?trabajador_id=${encodeURIComponent(codigo.trim())}`);
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.mensaje || 'No se pudo identificar al trabajador.');
      trabajador = data.trabajador;
      resultado.style.display = 'block';
      document.getElementById('worker-name').textContent = `${trabajador.nombres} ${trabajador.apellidos}`;
      document.getElementById('worker-dni').textContent = trabajador.dni;
      document.getElementById('worker-cargo').textContent = trabajador.cargo;
      document.getElementById('worker-id').textContent = trabajador.id;
      document.getElementById('worker-area').textContent = trabajador.requiere_proyecto ? 'Personal de obra' : 'Oficina administrativa';
      if (!trabajador.requiere_proyecto) { await guardar(); return; }
      proyecto.replaceChildren(new Option('Selecciona la obra', ''));
      trabajador.proyectos.forEach(obra => proyecto.add(new Option(obra.nombre, String(obra.id))));
      if (trabajador.proyectos.length) {
        campo.hidden = false; proyecto.disabled = false; registrar.disabled = false;
        if (trabajador.proyectos.length === 1) proyecto.value = String(trabajador.proyectos[0].id);
        estado.textContent = 'Confirma la obra de esta jornada para registrar la asistencia.';
      } else {
        estado.textContent = 'No tiene una asignación vigente. Regístrala en Asignaciones antes de marcar asistencia.';
      }
      siguiente.hidden = false;
    } catch (error) {
      resultado.style.display = 'none';
      estado.textContent = error.message || 'No se pudo consultar al trabajador.';
      siguiente.hidden = false;
    }
  }
  registrar.addEventListener('click', guardar);
  siguiente.addEventListener('click', () => {
    if (guardando) return;
    ocupado = false; trabajador = null; campo.hidden = true;
    proyecto.disabled = true; proyecto.value = ''; siguiente.hidden = true;
    resultado.style.display = 'none'; estado.textContent = 'Esperando código QR…';
  });
  if (typeof Html5QrcodeScanner === 'undefined') {
    estado.textContent = 'No se pudo cargar el lector. Revisa la conexión o utiliza Registrar manualmente.'; return;
  }
  new Html5QrcodeScanner('reader', {fps: 10, qrbox: {width: 250, height: 250}}, false).render(detectar, () => {});
})();
