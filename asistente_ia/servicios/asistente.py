"""Punto de entrada compatible con el chat y con integraciones Python."""
from copy import deepcopy
import logging
from time import time

from asistente_ia.servicios.contexto import (
    cargar_contexto, obtener_contexto, persistir_contexto, preparar_contexto, usar_contexto,
    sincronizar_estado,
)
from asistente_ia.servicios.gestor_conversacion import GestorConversacion
from asistente_ia.servicios.diagnostico import registrar_evento
from asistente_ia.servicios.permisos import proyectos_autorizados
from asistente_ia.servicios.conversacion_social import registrar_intercambio
from asistente_ia.servicios.memoria import cargar_memoria, guardar_memoria

logger = logging.getLogger("asistente_ia.diagnostico")


def procesar_pregunta(pregunta, contexto=None, *, sesion=None, proyectos=None,
                      usuario=None, conversacion=None, proyecto_id=None):
    """La vista aporta la sesión; scripts pueden aportar su propio diccionario.

    La forma histórica procesar_pregunta(texto) conserva el contexto local del
    llamador. Los servidores deben pasar siempre sesion o un contexto explícito.
    """
    actual = (cargar_contexto(sesion, conversacion=conversacion,
                             usuario_id=usuario.pk if usuario is not None else None)
              if sesion is not None else preparar_contexto(obtener_contexto(contexto)))
    if usuario is not None:
        permitidos = proyectos_autorizados(usuario)
        proyectos = permitidos if proyectos is None else proyectos.filter(pk__in=permitidos)
        if sesion is not None:
            cargar_memoria(usuario, pregunta, actual)
    with usar_contexto(actual):
        try:
            gestor = GestorConversacion(actual, proyectos=proyectos, usuario=usuario)
            respuesta = (gestor.seleccionar_por_id(proyecto_id) if proyecto_id is not None
                         else gestor.procesar(pregunta))
        except Exception as error:
            registrar_evento("error_respuesta", intencion=actual.get("intencion_actual"))
            # No guardar la excepción ni su traza: pueden contener SQL o datos privados.
            logger.error("asistente_error_tipo=%s", type(error).__name__)
            return {"respuesta": "No se pudo completar la consulta. Inténtelo nuevamente.",
                    "tipo": "error"}
    registrar_intercambio(pregunta, respuesta, actual)
    respuesta["conserva_seleccion"] = (
        actual.get("estado") == "esperando_proyecto" and respuesta.get("tipo") != "sin_permiso"
    )
    actual["ultima_respuesta"] = respuesta.get("respuesta", "")
    # Sólo JSON público; nunca instancias ORM, Decimal ni el catálogo completo.
    actual["ultimo_resultado"] = deepcopy(respuesta)
    sincronizar_estado(actual)
    actual["actualizado_en"] = time()
    if usuario is not None:
        actual["usuario_id"] = usuario.pk
    if sesion is not None:
        persistir_contexto(sesion, actual, conversacion=conversacion)
        if usuario is not None:
            guardar_memoria(usuario, conversacion, pregunta, respuesta, actual, proyecto_id)
    return respuesta

