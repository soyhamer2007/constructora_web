import json
import re

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from asistente_ia.servicios.asistente import procesar_pregunta
from asistente_ia.servicios.contexto import reiniciar_conversacion
from configuracion.permisos import puede_consultar


@login_required
@require_POST
def chat_ia(request):
    if not puede_consultar(request.user, "proyectos"):
        return JsonResponse({"respuesta": "No tiene permiso para consultar el asistente."}, status=403)
    try:
        datos = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"respuesta": "Envíe una pregunta en formato JSON válido."}, status=400)
    if not isinstance(datos, dict):
        return JsonResponse({"respuesta": "Envíe un objeto con el campo pregunta."}, status=400)
    conversacion = datos.get("conversacion")
    if conversacion is not None and (
        not isinstance(conversacion, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", conversacion)
    ):
        return JsonResponse({"respuesta": "El identificador de conversación no es válido."}, status=400)
    if datos.get("reiniciar") is True:
        reiniciar_conversacion(request.session, conversacion)
        return JsonResponse({"respuesta": "Conversación reiniciada."})
    proyecto_id = datos.get("proyecto_id")
    if proyecto_id is not None and (type(proyecto_id) is not int or proyecto_id <= 0):
        return JsonResponse({"respuesta": "La selecci?n de proyecto no es v?lida."}, status=400)
    pregunta = datos.get("pregunta", "")
    if not isinstance(pregunta, str):
        return JsonResponse({"respuesta": "La pregunta debe ser texto."}, status=400)
    if len(pregunta) > 2000:
        return JsonResponse({"respuesta": "Escriba una pregunta de hasta 2000 caracteres."}, status=400)
    if not pregunta.strip() and proyecto_id is None:
        return JsonResponse({"respuesta": "Escribe una pregunta."})
    resultado = procesar_pregunta(
        pregunta, sesion=request.session, usuario=request.user, conversacion=conversacion,
        proyecto_id=proyecto_id,
    )
    estado = 403 if resultado.get("tipo") == "sin_permiso" else 503 if resultado.get("tipo") == "error" else 200
    return JsonResponse(resultado, status=estado)
