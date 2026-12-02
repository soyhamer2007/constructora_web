"""Compatibilidad para selección numérica sobre la última página mostrada."""
import re

from proyectos.models import Proyecto
from asistente_ia.servicios.contexto import guardar_proyecto, obtener_contexto


def procesar_seleccion(texto, contexto=None, proyectos=None):
    contexto = obtener_contexto(contexto)
    texto = texto.strip()
    if contexto.get("estado") != "esperando_proyecto" or not re.fullmatch(r"[0-9]+", texto):
        return None
    opciones = contexto.get("opciones_proyecto", [])
    if len(texto) > 6 or not 1 <= int(texto) <= len(opciones):
        return {"error": "Seleccione un número válido de la página mostrada."}
    opcion = opciones[int(texto) - 1]
    queryset = Proyecto.objects.all() if proyectos is None else proyectos
    proyecto = queryset.filter(pk=opcion["id"]).first()
    if proyecto is None:
        return {"error": "El proyecto seleccionado ya no está disponible. Seleccione otro proyecto."}
    guardar_proyecto(proyecto, contexto)
    return {"proyecto": proyecto.nombre, "proyecto_id": proyecto.pk,
            "instancia": proyecto, "intencion": contexto.get("intencion_actual")}
