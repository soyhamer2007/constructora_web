"""Contexto JSON por sesión; conserva las funciones históricas."""
from collections.abc import MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from time import time

from django.conf import settings

CLAVE_SESION = "asistente_ia_contexto"
CLAVE_CONVERSACIONES = "asistente_ia_conversaciones"
MAX_CONVERSACIONES = 8
NORMAL = "NORMAL"
ESPERANDO_PROYECTO = "ESPERANDO_PROYECTO"
ESPERANDO_CONFIRMACION = "ESPERANDO_CONFIRMACION"
ESPERANDO_FILTRO = "ESPERANDO_FILTRO"
ESPERANDO_DATOS = "ESPERANDO_DATOS"
_contexto_local = ContextVar("asistente_ia_contexto", default=None)


def nuevo_contexto():
    return {
        "proyecto_actual": None, "intencion_actual": None,
        "ultima_pregunta": None, "pregunta_pendiente": None,
        "ultima_consulta": None, "ultima_respuesta": None, "ultimo_resultado": None,
        "estado_conversacion": NORMAL, "proyecto_propuesto": None,
        "estados_proyectos": None, "ubicacion_proyectos": None,
        "filtros_consulta": {}, "datos_pendientes": None,
        "estado": "inactivo", "opciones_proyecto": [], "pagina": 1,
        "filtro_proyectos": "", "candidatos": None, "actualizado_en": time(),
        "historial_social": [], "preferencias_conversacion": {},
        "tema_social": None, "variaciones_sociales": {},
    }


def sincronizar_estado(contexto):
    """Conserva la clave histórica estado y expone estados del nuevo contrato."""
    contexto["estado_conversacion"] = {
        "esperando_proyecto": ESPERANDO_PROYECTO,
        "esperando_confirmacion": ESPERANDO_CONFIRMACION,
        "esperando_filtro": ESPERANDO_FILTRO,
        "esperando_datos": ESPERANDO_DATOS,
    }.get(contexto.get("estado"), NORMAL)
    contexto["ultima_consulta"] = contexto.get("ultima_pregunta")


def obtener_contexto(contexto=None):
    if contexto is not None:
        return contexto
    actual = _contexto_local.get()
    if actual is None:
        actual = nuevo_contexto()
        _contexto_local.set(actual)
    return actual


def preparar_contexto(contexto):
    """Caduca sólo la conversación, nunca la sesión autenticada."""
    ttl = getattr(settings, "ASISTENTE_CONTEXTO_TTL", 1800)
    actualizado = contexto.get("actualizado_en", 0)
    if not isinstance(actualizado, (int, float)) or time() - actualizado > ttl:
        contexto.clear()
    for clave in ("preferencia_animo", "animo_detectado", "ultimo_animo_respuesta", "turno_humor"):
        contexto.pop(clave, None)
    for clave, valor in nuevo_contexto().items():
        contexto.setdefault(clave, valor)
    return contexto


def cargar_contexto(sesion, *, conversacion=None, usuario_id=None):
    guardado = (sesion.get(CLAVE_CONVERSACIONES, {}).get(conversacion)
                if conversacion else sesion.get(CLAVE_SESION))
    if not isinstance(guardado, dict) or (
        usuario_id is not None and guardado.get("usuario_id") != usuario_id
    ):
        guardado = {}
    contexto = preparar_contexto(deepcopy(guardado))
    if usuario_id is not None:
        contexto["usuario_id"] = usuario_id
    return contexto


def persistir_contexto(sesion, contexto, *, conversacion=None):
    contexto["actualizado_en"] = time()
    # Reasignar la clave hace que SessionMiddleware guarde los cambios anidados.
    if not conversacion:
        sesion[CLAVE_SESION] = deepcopy(contexto)
        return
    conversaciones = dict(sesion.get(CLAVE_CONVERSACIONES, {}))
    conversaciones[conversacion] = deepcopy(contexto)
    conversaciones = dict(sorted(
        conversaciones.items(), key=lambda item: item[1].get("actualizado_en", 0),
        reverse=True,
    )[:MAX_CONVERSACIONES])
    sesion[CLAVE_CONVERSACIONES] = conversaciones


def reiniciar_conversacion(sesion, conversacion=None):
    if not conversacion:
        sesion.pop(CLAVE_SESION, None)
        return
    conversaciones = dict(sesion.get(CLAVE_CONVERSACIONES, {}))
    conversaciones.pop(conversacion, None)
    sesion[CLAVE_CONVERSACIONES] = conversaciones


@contextmanager
def usar_contexto(contexto):
    token = _contexto_local.set(contexto)
    try:
        yield contexto
    finally:
        _contexto_local.reset(token)


def guardar_proyecto(proyecto, contexto=None):
    if hasattr(proyecto, "pk"):
        proyecto = {"id": proyecto.pk, "nombre": proyecto.nombre}
    obtener_contexto(contexto)["proyecto_actual"] = proyecto


def obtener_proyecto_actual(contexto=None):
    proyecto = obtener_contexto(contexto)["proyecto_actual"]
    return proyecto.get("nombre") if isinstance(proyecto, dict) else proyecto


def guardar_intencion(intencion, contexto=None):
    obtener_contexto(contexto)["intencion_actual"] = intencion


def obtener_intencion_actual(contexto=None):
    return obtener_contexto(contexto)["intencion_actual"]


def guardar_pregunta(pregunta, contexto=None):
    obtener_contexto(contexto)["ultima_pregunta"] = pregunta


def obtener_pregunta(contexto=None):
    return obtener_contexto(contexto)["ultima_pregunta"]


def limpiar_contexto(contexto=None):
    actual = obtener_contexto(contexto)
    actual.clear()
    actual.update(nuevo_contexto())


class _ContextoCompatible(MutableMapping):
    """Adaptador de las claves antiguas, sin diccionario global compartido."""
    aliases = {"proyecto": "proyecto_actual", "intencion": "intencion_actual",
               "pregunta_original": "ultima_pregunta"}

    def __getitem__(self, clave):
        if clave == "proyecto":
            return obtener_proyecto_actual()
        return obtener_contexto()[self.aliases.get(clave, clave)]

    def __setitem__(self, clave, valor):
        obtener_contexto()[self.aliases.get(clave, clave)] = valor

    def __delitem__(self, clave):
        del obtener_contexto()[self.aliases.get(clave, clave)]

    def __iter__(self):
        return iter(self.aliases)

    def __len__(self):
        return len(self.aliases)


contexto_actual = _ContextoCompatible()
