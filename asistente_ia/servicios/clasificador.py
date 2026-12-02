"""Intenciones independientes de las entidades registradas en la base de datos."""

import logging
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from pickle import UnpicklingError


logger = logging.getLogger(__name__)
BASE_IA = Path(__file__).resolve().parents[1]
MODELO = BASE_IA / "modelos_ia" / "conversacional" / "modelo_intencion.pkl"
VECTORIZADOR = BASE_IA / "modelos_ia" / "conversacional" / "vectorizador.pkl"
ALIASES_INTENCION = {
    "ayuda_asistente": "capacidades_asistente",
    "capacidades_ia": "capacidades_asistente",
    "capacidades": "capacidades_asistente",
    "identidad_ia": "identidad_asistente",
    "identidad": "identidad_asistente",
    "personalidad": "preguntas_personalidad",
}
# Correcciones limitadas al vocabulario de consulta, nunca a nombres de proyectos.
CORRECCIONES_CONSULTA = {
    "avace": "avance", "avanse": "avance", "avansado": "avanzado",
    "porcentje": "porcentaje", "gastoz": "gastos", "invercion": "inversion",
    "financera": "financiera", "finansiero": "financiero", "desgloze": "desglose",
    "jenral": "general", "ejecusion": "ejecucion", "ubicasion": "ubicacion",
    "uvicado": "ubicado", "direcion": "direccion", "direcsion": "direccion",
    "ubikacion": "ubicacion", "aletas": "alertas",
}


def normalizar_texto(texto):
    texto = unicodedata.normalize("NFKD", str(texto or "").lower())
    texto = "".join(letra for letra in texto if not unicodedata.combining(letra))
    return " ".join(re.sub(r"[^\w\s]", " ", texto).split())


def detectar_plan_operativo(pregunta):
    """Reconoce análisis globales compuestos antes de las respuestas generales.

    No modifica las reglas históricas por proyecto ni entrena nombres del ERP.
    Los dominios son una petición de lectura: el servicio verifica cada permiso.
    """
    texto = normalizar_texto(pregunta)
    if not texto or re.search(r"\b(borra|elimina|eliminar|modifica|actualiza|registra|asigna)\b", texto):
        return None
    patrones = {
        "proyectos": r"\b(proyectos?|obras?)\b",
        "actividades": r"\b(actividad(?:es)?|cronograma|avances?|porcentajes?|plazos?)\b",
        "finanzas": r"\b(gastos?|gastad[oa]s?|costos?|presupuestos?|finanzas?|inversion)\b",
        "inventario": r"\b(materiales?|inventario|almacen|stock|existencias|insumos)\b",
        "personal": r"\b(trabajadores?|personal|asignaciones?|asignacion|cuadrillas?)\b",
    }
    dominios = {nombre for nombre, patron in patrones.items() if re.search(patron, texto)}
    ambito_general = bool(re.search(r"\b(iic|sistema|empresa|constructora|proyectos|obras|general|global|todos|todas|conjunto|cartera)\b", texto))
    singular_explicito = bool(re.search(r"\b(?:del|de|de la|en|en el|en la|para|para el|para la|sobre|sobre el|sobre la) (?:proyecto|obra)\b", texto))
    pedido = bool(re.search(r"\b(analiza|analizar|analisis|identifica|identificar|evalua|evaluar|evaluacion|"
                            r"revisa|revisar|presenta|prepara|genera|muestra|muestrame|dame|indica|indicame|"
                            r"cuanto|cuanta|cuantos|cuantas|cual|cuales|que|estado|informe|reporte|alertas?)\b", texto))
    ejecutivo = bool(re.search(r"\b(informe|reporte) ejecutiv[oa]\b", texto))
    alertas = bool(re.search(r"\b(alertas?|advertencias?)\b", texto))
    riesgos = bool(re.search(r"\b(riesgos?|riesgosa)\b", texto))
    if ejecutivo and pedido:
        return {"intencion": "informe_ejecutivo", "dominios": set(patrones), "riesgos": True}
    if alertas and riesgos and pedido and (ambito_general or singular_explicito):
        return {"intencion": "informe_ejecutivo", "dominios": set(patrones), "riesgos": True}
    if alertas and pedido and (len(dominios) >= 2 or re.search(r"\b(principales|prioritarias?|generales?)\b", texto)):
        return {"intencion": "alertas_operativas", "dominios": dominios or set(patrones), "riesgos": False}
    if re.search(r"\b(cuantos|cuantas) proyectos\b", texto) and not singular_explicito:
        if len(dominios - {"proyectos"}) < 2 and not re.search(r"\b(actividad(?:es)?|gastos?|materiales?)\b", texto):
            return {"intencion": "conteo_proyectos", "dominios": {"proyectos"}, "riesgos": False}
    if re.search(r"\b(proyectos|obras)\b.*\b(atrasad[oa]s?|retrasad[oa]s?|necesitan supervision)\b", texto):
        return {"intencion": "alertas_operativas", "dominios": {"proyectos", "actividades"}, "riesgos": False}
    if riesgos and re.search(r"\b(proyectos|obras)\b", texto) and pedido:
        return {"intencion": "informe_ejecutivo", "dominios": set(patrones), "riesgos": True}
    alcance_global_explicito = bool(re.search(r"\b(iic|sistema|empresa|constructora|proyectos|obras|cartera)\b", texto))
    if pedido and ((ambito_general and len(dominios) >= 2) or
                   (alcance_global_explicito and re.search(r"\b(estado general|informe general|panorama general)\b", texto))):
        return {"intencion": "analisis_operativo", "dominios": dominios or set(patrones), "riesgos": False}
    if pedido and dominios == {"finanzas"} and re.search(r"\b(en general|en total|de la empresa|de la constructora)\b", texto):
        return {"intencion": "analisis_operativo", "dominios": dominios, "riesgos": False}
    if pedido and re.search(r"\b(que|cuales|muestra|muestrame) materiales\b", texto) and re.search(r"\b(stock|existencias|inventario)\b", texto) and not singular_explicito:
        return {"intencion": "inventario_general", "dominios": {"inventario"}, "riesgos": False,
                "solo_stock_bajo": bool(re.search(r"\b(bajo|minimo|escas[oa]s?)\b", texto))}
    if pedido and re.search(r"\b(que|cuales|muestra|muestrame) actividades\b", texto) and re.search(r"\b(pendientes?|vencidas?|atrasadas?)\b", texto) and not singular_explicito:
        filtro = "pendientes" if re.search(r"\bpendientes?\b", texto) else "vencidas"
        return {"intencion": "analisis_operativo", "dominios": {"actividades"},
                "riesgos": False, "filtro_actividades": filtro}
    return None


@lru_cache(maxsize=1)
def _cargar_modelos():
    """Las consultas explícitas funcionan incluso sin artefactos NLP instalados."""
    try:
        import joblib

        if MODELO.is_file() and VECTORIZADOR.is_file():
            return joblib.load(MODELO), joblib.load(VECTORIZADOR)
        # Mantiene operativas instalaciones con los artefactos anteriores.
        anteriores = BASE_IA / "modelos_ia"
        return (joblib.load(anteriores / "modelo_intencion.pkl"),
                joblib.load(anteriores / "vectorizador.pkl"))
    except (OSError, EOFError, ValueError, ImportError, AttributeError, UnpicklingError):
        logger.warning("No se pudo cargar el modelo NLP; se usarán reglas de intención.")
        return None, None


def detectar_intencion_por_reglas(pregunta):
    """Retorna una intención explícita o None, sin clasificar nombres mediante ML."""
    texto = normalizar_texto(pregunta)
    texto = " ".join(CORRECCIONES_CONSULTA.get(token, token) for token in texto.split())
    if re.search(r"\b(iic(?: ingenieros)?|la empresa)\b", texto) and re.search(
        r"\b(que es|quienes son|a que se dedica|informacion|describe|hablame|conocer|actividad)\b", texto
    ):
        return "informacion_empresa"
    if re.search(r"\b(sentimientos?|emociones?|genero|hombre o mujer|eres (un hombre|una mujer)|vida personal|te alegras|sientes|puedes sentir|te (aburres|enojas)|masculino o femenino)\b", texto):
        return "preguntas_personalidad"
    if re.search(
        r"\b(que (puedes|sabes) hacer|en que (me )?puedes ayudar|"
        r"que funciones tienes|que informacion (puedes consultar|tienes)|en que me ayudas|"
        r"para que sirve (este|el) asistente|tus capacidades)\b", texto
    ) or texto in {"ayuda", "ayudame", "capacidades"}:
        return "capacidades_asistente"

    if re.search(
        r"\b(quien eres|que eres|como te llamas|cual es tu nombre|presenta tu identidad|presentate|eres (una persona|humano|humana)|con quien estoy hablando|quien me esta respondiendo|eres (el asistente|la ia) de iic)\b",
        texto,
    ):
        return "identidad_asistente"

    # Un saludo que acompaña una consulta no debe ocultar la intención de negocio.
    saludo = r"(?:hola|holi|holaa|buenos dias|buen dia|buenas tardes|buenas noches|buenas|que tal|saludos|un saludo)"
    if re.fullmatch(
        rf"(?:muy )?{saludo}(?: (?:{saludo}|asistente|equipo|iic|a todos|de nuevo|"
        r"como estas|como te va|necesito ayuda|estoy aqui|podemos conversar|por aqui))*", texto
    ):
        return "saludo"

    if re.search(r"\b(propiedades|departamentos|inmuebles|viviendas|casas|unidades inmobiliarias)\b", texto):
        return "propiedades_disponibles"
    if re.search(r"\b(asistencias?|asistieron|asistio|marcajes?|marcaciones?|marcaron|marco|marcar|entradas y salidas|tardanzas?|llegaron tarde|llego tarde|faltaron|ausencias?|horas trabajadas|horas trabajaron|no registro (entrada|salida)|no marco (entrada|salida))\b", texto):
        return "asistencias_proyecto"
    if re.search(r"\bincidencias?\b", texto):
        return "incidencias_proyecto"
    if re.search(r"\bmaterial\b", texto):
        return "materiales_proyecto"
    if re.search(r"\b(presupuesto aprobado|saldo presupuestario|presupuesto disponible)\b", texto):
        return "presupuesto_proyecto"
    if re.search(
        r"\b(ubicacion|ubicad[oa]|direccion|localizacion|donde (esta|queda|se encuentra|se ubica)|"
        r"en que (lugar|zona|distrito|ciudad|region)|donde construimos|lugar de ejecucion)\b", texto
    ):
        return "ubicacion_proyecto"
    if re.search(r"\b(stock|inventario|reposicion|existencias)\b", texto):
        return "materiales_bajo_stock"
    if re.search(r"\b(seleccionar|elegir) (un |una |el |la )?(proyecto|obra)\b", texto):
        return "proyectos_estado"
    if re.search(r"\bactividades?\b.*\b(sin responsables?|no tienen responsable|requieren (atencion|seguimiento)|proximas a finalizar)\b", texto):
        return "alertas_proyecto"
    if re.search(r"\bactividades?\b", texto) and re.search(
        r"\b(atencion|asignar un responsable|proximas a vencer)\b", texto
    ):
        return "alertas_proyecto"

    # Peticiones específicas tienen prioridad sobre las palabras de sus indicadores.
    reglas_especificas = (
        (r"\b(riesgos?|riesgosa|problemas?|atrasos?|retrasos?|demoras?|retrasadas?)\b", "riesgo_proyecto"),
        (r"\b(alertas?|advertencias?|avisos)\b", "alertas_proyecto"),
        (r"\b(informe|reporte) (general|completo|integral)\b|\btoda la informacion\b",
         "informe_general_proyecto"),
        (r"\b(evaluacion (general|integral|completa|global)|estado general|situacion (actual|general|global)|diagnostico|en general)\b",
         "evaluacion_general_proyecto"),
        (r"\b(resumen|resume|sintesis|informacion resumida|datos principales)\b", "resumen_proyecto"),
    )
    for patron, intencion in reglas_especificas:
        if re.search(patron, texto):
            return intencion

    financiero = bool(re.search(
        r"\b(gastos?|gasto|gastad[oa]|gastando|gastamos|gastaron|costos?|inversion|invertid[oa]|invertimos|"
        r"dinero|presupuestos?|montos?|cuesta|costando|desembolsos?|desembolsado|egresos?|finanzas|financieramente|financier[oa]s?|economic[oa]s?)\b", texto
    ))
    avance_fisico = bool(re.search(
        r"\b(avances?|avanzar|avanzado|avanzo|avanzando|progres[oa]|progresado|fisic[oa]s?|fisicamente|construido|como va|como vamos|cuanto falta)\b", texto
    ))
    avance_financiero = bool(re.search(r"\bavance (financiero|economico)\b", texto))

    # Porcentaje del presupuesto es financiero; avance físico y gasto es comparación.
    if financiero and avance_fisico and not avance_financiero:
        return "comparacion_avance_gasto"
    if re.search(r"\bpresupuestos?\b", texto) and not re.search(
        r"\b(ejecutad[oa]|utilizo|utilizado|gastado|gastamos|rubros?|categorias?|porcentaje|analiza|analisis)\b", texto
    ):
        return "presupuesto_proyecto"

    if re.search(r"\b(desviaciones|desviacion)\b", texto):
        return "comparacion_avance_gasto"

    if financiero:
        if re.search(
            r"\b(analiza|analizar|analisis|evalua|evaluacion|revisa|finanzas|"
            r"distribuye|distribuyen|distribucion|categorias?|rubros?|desglose|composicion|concentrando|porcentajes|"
            r"financieramente|financier[oa]s?)\b", texto
        ) or re.search(r"\bporcentaje\b.*\bpresupuesto\b", texto):
            return "analisis_financiero_proyecto"
        return "gasto_por_proyecto"

    if avance_fisico or re.search(r"\b(porcentaje|ejecutad[oa])\b", texto):
        return "avance_proyecto"

    if re.search(
        r"\b(como (esta|estan|se encuentra|se encuentran) (el|la|este|esta|ese|esa) "
        r"(proyecto|obra|construccion)|salud (del proyecto|de la obra)|"
        r"evaluacion de (la obra|el proyecto)|evalua (integralmente|globalmente)|"
        r"analiza integralmente|conclusiones|valoracion general)\b", texto
    ):
        return "evaluacion_general_proyecto"

    if re.search(r"\b(informe|reporte)\b", texto):
        return "informe_general_proyecto"
    if re.search(r"\b(materiales?|inventario|stock|productos|insumos|existencias|reposicion|almacen)\b", texto):
        return "materiales_bajo_stock"
    if re.search(r"\b(trabajadores?|personal|obreros?|empleados?|cuadrilla|quienes trabajan|quien trabaja|personas trabajan)\b", texto):
        return "trabajadores_proyecto"
    if re.search(r"\b(fecha (de )?inicio|fecha inicial|inicio|comenzo|empezo|arranco|desde cuando (esta en marcha|existe ejecucion))\b", texto):
        return "fecha_inicio_proyecto"
    if re.search(r"\bya termino\b", texto):
        return "estado_proyecto"
    if re.search(r"\b(cuando|que dia)\b.*\b(finalizado|terminad[oa])\b", texto):
        return "fecha_fin_proyecto"
    if re.search(r"\b(fecha (de )?(fin|cierre)|fecha final|finalizacion|finalizara|finaliza|termina|termino|entrega|culmina|terminar|fin previsto)\b", texto):
        return "fecha_fin_proyecto"
    if re.search(r"\b(actividad|actividades|cronograma|gantt)\b", texto):
        return "actividades_proyecto"
    if re.search(r"\b(proyectos|obras)\b", texto) and re.search(
        r"\b(lista|listado|catalogo|todos|muestra|muestrame|registrad[oa]s|activ[oa]s|finalizad[oa]s|terminad[oa]s|ejecucion|tenemos|hay|disponibles|con estado|pendientes)\b", texto
    ):
        return "proyectos_estado"
    if re.search(r"\b(estado|situacion|fase|etapa|activ[oa]|finalizad[oa]|terminad[oa]|ejecucion|planificacion|cancelado)\b", texto):
        return "estado_proyecto"
    return None


def detectar_intencion(pregunta):
    """Aplica prioridades semánticas y conserva TF-IDF/ML para otras formulaciones."""
    texto = normalizar_texto(pregunta)
    if not texto or texto.isdigit():
        return "desconocida"

    plan = detectar_plan_operativo(pregunta)
    if plan:
        return plan["intencion"]

    intencion = detectar_intencion_por_reglas(pregunta)
    if intencion:
        return intencion

    modelo, vectorizador = _cargar_modelos()
    if modelo is None or vectorizador is None:
        return "desconocida"

    pregunta_vector = vectorizador.transform([str(pregunta)])
    # Naive Bayes asignaría una clase arbitraria a una pregunta sin vocabulario conocido.
    if pregunta_vector.nnz == 0:
        return "desconocida"

    if hasattr(modelo, "predict_proba"):
        probabilidades = sorted(modelo.predict_proba(pregunta_vector)[0], reverse=True)
        segunda = probabilidades[1] if len(probabilidades) > 1 else 0
        # Evita convertir preguntas ajenas al ERP en una consulta empresarial.
        # Son umbrales de abstención, no una garantía de precisión del modelo.
        if probabilidades[0] < 0.10 or probabilidades[0] - segunda < 0.02:
            return "desconocida"

    intencion = str(modelo.predict(pregunta_vector)[0])
    return ALIASES_INTENCION.get(intencion, intencion)
