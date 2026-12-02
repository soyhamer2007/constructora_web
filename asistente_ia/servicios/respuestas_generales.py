"""Respuestas que no necesitan seleccionar un proyecto ni consultar su información."""
from django.conf import settings
import re
from asistente_ia.servicios.clasificador import ALIASES_INTENCION
from asistente_ia.servicios.clasificador import normalizar_texto
from asistente_ia.servicios.conversacion_social import elegir_variante, saludo


RESPUESTAS_GENERALES = {
    "identidad_asistente": (
        "Soy el asistente de IIC, una inteligencia artificial que te ayuda con tus proyectos "
        "y también puede conversar contigo. Puedes hacer preguntas con confianza; "
        "si algo no está claro, lo vemos juntos. 😊"
    ),
    "preguntas_personalidad": (
        "No tengo género ni sentimientos porque soy una inteligencia artificial. "
        "Pero sí puedo responder con cercanía y adaptar mi tono a lo que necesitas. "
        "Mi estilo es alegre y respetuoso, con los pies en la obra y las ideas claras."
    ),
}

DESCRIPCION_EMPRESA = (
    "IIC INGENIEROS es una empresa dedicada al desarrollo y gestión de proyectos "
    "de ingeniería y construcción."
)


def responder_sobre_ia(pregunta):
    """Explica la configuración sin afirmar disponibilidad ni mostrar credenciales."""
    texto = normalizar_texto(pregunta)
    if not re.search(r"\b(gemini|que api|que modelo|tu modelo|tu inteligencia artificial|"
                     r"como funciona tu inteligencia|conectad[oa] a internet|tienes memoria|"
                     r"como obtienes los datos|tus respuestas son reales|aprendes|vas aprendiendo|"
                     r"como te entrenan|estas aprendiendo)\b", texto):
        return None
    configurado = bool(getattr(settings, "GEMINI_API_KEY", "") and getattr(settings, "GEMINI_MODEL", ""))
    if re.search(r"\b(gemini|que api|que modelo|tu modelo)\b", texto):
        estado = ("Gemini está configurado para ayudar a interpretar consultas y mantener conversaciones informales. "
                  "Estar configurado no confirma que el servicio esté disponible en este momento."
                  if configurado else
                  "La integración con Gemini existe, pero no está configurada completamente; se utiliza el procesamiento local.")
        if configurado and re.search(r"\b(que modelo|tu modelo)\b", texto):
            estado += f" Modelo configurado: {settings.GEMINI_MODEL}."
            modelo_chat = getattr(settings, "GEMINI_CHAT_MODEL", "")
            if modelo_chat and modelo_chat != settings.GEMINI_MODEL:
                estado += f" Para conversar: {modelo_chat}."
        return {"respuesta": estado}
    if "internet" in texto:
        return {"respuesta": "No navego por Internet para responder tus consultas. Gemini puede requerir conexión cuando está configurado."}
    if re.search(r"memoria|aprend|entren", texto):
        return {"respuesta": "Guardo tus consultas y respuestas y recuerdo tus preferencias para conversaciones futuras. Recupero parte de la conversación anterior cuando puede ayudarme a responder. La selección activa de proyecto pertenece a la sesión; conversar conmigo no reentrena el modelo de Gemini."}
    return {"respuesta": "Consulto los datos registrados mediante servicios del sistema y permisos del usuario. Gemini ayuda a conversar con naturalidad, usando el contexto de esta conversación. Los importes y avances de tus obras siguen viniendo del sistema."}


def responder_intencion_general(intencion, contexto=None):
    """Devuelve una respuesta compatible con el asistente, o None si es de negocio."""
    intencion = ALIASES_INTENCION.get(intencion, intencion)
    contexto = contexto if contexto is not None else {}
    if intencion == "saludo":
        return {"respuesta": saludo(contexto), "conversacional": True}
    if intencion == "capacidades_asistente":
        opciones = (
            "¡Te ayudo a tener la obra más clara! Puedo consultar Estado de proyectos, Avance de obra, Gastos, materiales, personal y alertas, además de Evaluaciones financieras. También podemos aclarar ideas o hacer una pausa con humor de construcción. ¿Qué necesitas resolver?",
            "Podemos poner orden en tu obra: Estado de proyectos, Avance, Gastos, materiales, equipo y Evaluaciones financieras. Dime qué quieres revisar y seguimos con ese proyecto; si buscas una idea creativa, también le damos buenos cimientos.",
            "Mi fuerte es conectar la información de tus obras: Estado de proyectos, Avance, Gastos, materiales, personal y Evaluaciones financieras. Puedes pedirme un resumen, profundizar en un tema o conversar un momento sin perder el hilo de tu proyecto.",
        )
        return {"respuesta": elegir_variante(contexto, "capacidades", opciones), "conversacional": True}
    if intencion == "informacion_empresa":
        respuesta = (getattr(settings, "ASISTENTE_DESCRIPCION_EMPRESA", DESCRIPCION_EMPRESA)
                     if settings.configured else DESCRIPCION_EMPRESA)
        return {"respuesta": respuesta}
    respuesta = RESPUESTAS_GENERALES.get(intencion)
    return {"respuesta": respuesta} if respuesta else None
