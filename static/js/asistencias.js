/* Reconocimiento de personal en página completa y en los modales existentes. */
(() => {
  'use strict';
  function iniciar(root) {
    root.querySelectorAll('[data-attendance-form]').forEach(form => {
      if (form.dataset.attendanceReady) return;
      form.dataset.attendanceReady = 'true';
      const trabajador = form.elements.trabajador;
      const proyecto = form.elements.proyecto;
      const grupo = form.querySelector('[data-attendance-project]');
      const estado = form.querySelector('[data-attendance-status]');
      let peticion = 0, cargando = false, valido = false;
      async function actualizar() {
        const numero = ++peticion;
        const anterior = proyecto.value;
        proyecto.replaceChildren(new Option('Selecciona la obra', ''));
        grupo.hidden = true; proyecto.disabled = true; proyecto.required = false;
        valido = false; cargando = Boolean(trabajador.value);
        estado.textContent = cargando ? 'Consultando tipo de trabajador…' : 'Selecciona al trabajador para identificar su lugar de asistencia.';
        if (!trabajador.value) return;
        try {
          const response = await fetch(`${form.dataset.workerUrl}?trabajador_id=${encodeURIComponent(trabajador.value)}`);
          const data = await response.json();
          if (numero !== peticion || !form.isConnected) return;
          if (!response.ok || !data.ok) throw new Error(data.mensaje || 'No se pudo consultar al trabajador.');
          const persona = data.trabajador;
          if (!persona.requiere_proyecto) {
            estado.textContent = 'Oficina administrativa · registra su asistencia sin proyecto.';
            valido = true;
          } else {
            grupo.hidden = false; proyecto.disabled = false; proyecto.required = true;
            persona.proyectos.forEach(obra => proyecto.add(new Option(obra.nombre, String(obra.id))));
            if (persona.proyectos.some(obra => String(obra.id) === anterior)) proyecto.value = anterior;
            else if (persona.proyectos.length === 1) proyecto.value = String(persona.proyectos[0].id);
            valido = persona.proyectos.length > 0;
            estado.textContent = valido ? 'Personal de obra · confirma el proyecto de esta jornada.' : 'Este trabajador no tiene una asignación vigente. Regístrala en Asignaciones antes de marcar asistencia.';
          }
        } catch (error) {
          if (numero === peticion) estado.textContent = error.message || 'No se pudo consultar al trabajador. Vuelve a seleccionarlo.';
        } finally { if (numero === peticion) cargando = false; }
      }
      trabajador.addEventListener('change', actualizar);
      form.addEventListener('submit', event => {
        if (cargando || !valido) { event.preventDefault(); event.stopImmediatePropagation(); estado.focus(); }
      });
      estado.tabIndex = -1;
      actualizar();
    });
  }
  document.addEventListener('DOMContentLoaded', () => iniciar(document));
  document.addEventListener('iic:modal-ready', event => iniciar(event.detail.root));
})();
