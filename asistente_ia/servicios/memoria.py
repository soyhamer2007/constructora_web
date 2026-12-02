"""Historial persistente y recuerdos conversacionales aislados por usuario."""
import re

from django.db.models import Q

from asistente_ia.models import IntercambioAsistente, MemoriaAsistente
from asistente_ia.servicios.clasificador import normalizar_texto


def cargar_memoria(usuario, pregunta, contexto):
    memoria = MemoriaAsistente.objects.filter(usuario=usuario).first()
    if memoria:
        contexto["preferencias_conversacion"] = {
            **contexto.get("preferencias_conversacion", {}), **memoria.preferencias,
        }
    # No reutilizar resultados empresariales que podrían estar desactualizados
    # o requerir permisos que hayan sido revocados.
    palabras = [p for p in re.findall(r"\w+", normalizar_texto(pregunta)) if len(p) >= 5][:8]
    base = IntercambioAsistente.objects.filter(usuario=usuario, social=True)
    filtro = Q()
    for palabra in palabras:
        filtro |= Q(pregunta__icontains=palabra) | Q(respuesta__icontains=palabra)
    relevantes = list(base.filter(filtro).order_by("-id")[:4]) if palabras else []
    recientes = list(base.order_by("-id")[:4])
    turnos = {item.pk: item for item in relevantes + recientes}
    contexto["historial_social"] = [
        {"pregunta": item.pregunta, "respuesta": item.respuesta}
        for item in sorted(turnos.values(), key=lambda item: item.pk)
    ]


def guardar_memoria(usuario, conversacion, pregunta, respuesta, contexto, proyecto_id=None):
    social = respuesta.get("tipo") == "social" or bool(respuesta.get("conversacional"))
    IntercambioAsistente.objects.create(
        usuario=usuario, conversacion=conversacion or "", pregunta=pregunta,
        respuesta=respuesta.get("respuesta", ""), tipo=respuesta.get("tipo", ""),
        social=social, proyecto_seleccionado=proyecto_id,
    )
    MemoriaAsistente.objects.update_or_create(
        usuario=usuario, defaults={"preferencias": contexto.get("preferencias_conversacion", {})},
    )
