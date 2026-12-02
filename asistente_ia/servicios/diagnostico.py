"""Eventos operativos sin preguntas, respuestas, nombres ni excepciones crudas."""
import logging

logger = logging.getLogger("asistente_ia.diagnostico")
EVENTOS = {"no_comprendida", "proyecto_ambiguo", "entidad_ambigua", "permiso_denegado", "error_respuesta"}


def registrar_evento(evento, *, intencion=None):
    if evento not in EVENTOS:
        return
    from asistente_ia.servicios.permisos import PERMISOS

    intencion = intencion if intencion in PERMISOS else "desconocida"
    logger.warning("asistente_evento=%s intencion=%s", evento, intencion)
