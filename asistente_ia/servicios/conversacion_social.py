"""Tono conversacional y charla breve, separados de los datos de las obras."""
import re
from decimal import Decimal, localcontext
from difflib import SequenceMatcher

from asistente_ia.servicios.clasificador import normalizar_texto
from asistente_ia.servicios.personalidad import VARIANTES


MAX_HISTORIAL_SOCIAL = 8
_NEGOCIO = re.compile(
    r"\b(proyectos?|obras?|avances?|gast\w*|cost\w*|presupuest\w*|dinero|"
    r"materiales?|stock|inventario|almacen|trabajadores?|personal|asistencias?|"
    r"actividades?|cronograma|incidencias?|riesgos?|alertas?|informes?|reportes?|"
    r"proveedores?|facturas?|comprobantes?|pagos?|ventas?|compras?|ingresos?|"
    r"financ\w*|sistema|erp|usuarios?|permisos?|registros?|base de datos|"
    r"iic|empresa|es[ae] (?:mism[oa]|proyecto)|donde construimos)\b"
)


def es_consulta_sistema(pregunta):
    return bool(_NEGOCIO.search(normalizar_texto(pregunta)))


def detectar_animo(pregunta):
    texto = normalizar_texto(pregunta)
    # Sólo declaraciones explícitas; una pregunta sobre emociones no describe al usuario.
    if re.search(r"\bno (?:estoy|me siento|ando|tengo dudas)\b", texto):
        return None
    for animo, palabras in (
        ("preocupado", "preocupad[oa]|triste|nervios[oa]|frustrad[oa]|estresad[oa]"),
        ("cansado", "cansad[oa]|agotad[oa]|sin energia"),
        ("dudas", "confundid[oa]|perdid[oa]|con dudas"),
        ("alegre", "alegre|feliz|content[oa]|motivad[oa]|de buen humor"),
    ):
        if re.search(rf"\b(?:estoy|me siento|ando) (?:muy |algo |un poco )?(?:{palabras})\b", texto):
            return animo
    return "dudas" if re.search(r"\btengo (?:muchas |algunas )?dudas\b", texto) else None


def separar_animo_de_consulta(pregunta):
    """Retira sólo una declaración inicial; conserva nombres, fechas y cantidades."""
    if not detectar_animo(pregunta) or not es_consulta_sistema(pregunta):
        return pregunta
    return re.sub(
        r"^\s*(?:[¡¿]?hola[\s,!]*)?(?:hoy\s+)?"
        r"(?:(?:estoy|me siento|ando)\s+(?:muy |algo |un poco )?"
        r"(?:preocupad[oa]|triste|nervios[oa]|frustrad[oa]|estresad[oa]|"
        r"cansad[oa]|agotad[oa]|sin energ[ií]a|confundid[oa]|perdid[oa]|con dudas|"
        r"alegre|feliz|content[oa]|motivad[oa]|de buen humor)|tengo (?:muchas |algunas )?dudas)"
        r"\b[\s,;:.!]*(?:y\s+)?", "", pregunta, count=1, flags=re.IGNORECASE,
    )


def _aplicar_estilo(texto, contexto):
    if contexto.get("preferencias_conversacion", {}).get("emojis") is False:
        texto = re.sub(r"[\U0001f300-\U0001faff\u2600-\u27bf\ufe0f]", "", texto)
        texto = re.sub(r" {2,}", " ", texto).strip()
    return texto


def elegir_variante(contexto, tema, opciones=None):
    opciones = opciones or VARIANTES[tema]
    usadas = {normalizar_texto(item.get("respuesta", "")) for item in contexto.get("historial_social", [])}
    turnos = contexto.setdefault("variaciones_sociales", {})
    inicio = turnos.get(tema, 0)
    for desplazamiento in range(len(opciones)):
        indice = (inicio + desplazamiento) % len(opciones)
        texto = _aplicar_estilo(opciones[indice], contexto)
        if normalizar_texto(texto) not in usadas:
            break
    else:
        indice = inicio % len(opciones)
        texto = _aplicar_estilo(opciones[indice], contexto)
    turnos[tema] = indice + 1
    return texto


def registrar_intercambio(pregunta, resultado, contexto):
    """Memoria limitada a esta conversación; nunca entrena ni comparte datos entre usuarios."""
    if resultado.get("tipo") == "social" or resultado.get("conversacional"):
        contexto["historial_social"] = (contexto.get("historial_social", []) + [{
            "pregunta": pregunta[:2000], "respuesta": resultado["respuesta"][:2000],
        }])[-MAX_HISTORIAL_SOCIAL:]
    elif resultado.get("tipo") not in {"error", "sin_permiso"}:
        contexto["tema_social"] = None


def _actualizar_preferencias(texto, contexto):
    preferencias = contexto.setdefault("preferencias_conversacion", {})
    cambios = {}
    if re.search(r"\b(?:sin emojis|no (?:uses|pongas|quiero) emojis)\b", texto):
        cambios["emojis"] = False
    elif re.search(r"\b(?:con emojis|usa emojis|puedes usar emojis)\b", texto):
        cambios["emojis"] = True
    if re.search(r"\b(?:mas (?:corto|corta|breve)|respuestas? breves?|se breve|resumelo)\b", texto):
        cambios["extension"] = "breve"
    elif re.search(r"\b(?:mas detallad[oa]|mas detalle|explica paso a paso)\b", texto):
        cambios["extension"] = "detallada"
    if re.search(r"\b(?:mas formal|mas profesional|tono formal)\b", texto):
        cambios["registro"] = "formal"
    elif re.search(r"\b(?:mas casual|mas cercano|mas relajado)\b", texto):
        cambios["registro"] = "cercano"
    preferencias.update(cambios)
    return bool(cambios)


def saludo(contexto):
    return responder_pregunta_abierta("Hola", contexto, tema="saludo")["respuesta"]


def _social(texto):
    return {"respuesta": texto, "tipo": "social"}


def _calculo_sencillo(pregunta):
    """Una operación explícita, sin eval, código ni interpretación de importes ERP."""
    texto = pregunta.lower().strip().strip("¿?¡!")
    texto = re.sub(r"^(?:cu[aá]nto (?:es|da|son)|calcula|resuelve)\s+", "", texto)
    patron = r"([+-]?\d{1,12}(?:[.,]\d{1,6})?)\s*(\+|-|\*|x|×|/|÷|mas|más|menos|por|entre)\s*([+-]?\d{1,12}(?:[.,]\d{1,6})?)\s*=?"
    partes = re.fullmatch(patron, texto)
    if not partes:
        return None
    izquierda, operacion, derecha = partes.groups()
    a, b = Decimal(izquierda.replace(",", ".")), Decimal(derecha.replace(",", "."))
    simbolo = {"mas": "+", "más": "+", "menos": "-", "por": "×", "x": "×", "*": "×", "entre": "÷", "/": "÷"}.get(operacion, operacion)
    if simbolo == "÷" and not b:
        return _social("Dividir entre cero no tiene un resultado definido. No es un fallo tuyo: esa operación no está definida en la aritmética habitual. ¿Probamos con otro divisor?")
    with localcontext() as precision:
        precision.prec = 40
        resultado = a + b if simbolo == "+" else a - b if simbolo == "-" else a * b if simbolo == "×" else a / b
        mostrado = resultado.quantize(Decimal("0.000001")) if simbolo == "÷" else resultado
    numero = format(mostrado, "f")
    if "." in numero:
        numero = numero.rstrip("0").rstrip(".")
    relacion = "≈" if mostrado != resultado else "="
    return _social(f"¡Claro! {izquierda} {simbolo} {derecha} {relacion} {numero}." + (" Es un resultado aproximado." if relacion == "≈" else ""))


def responder_social_local(pregunta, contexto):
    """Reconoce charla antes del ERP; genera con Gemini y conserva un respaldo local."""
    texto = normalizar_texto(pregunta)
    texto = re.sub(r"\bquetal\b", "que tal", texto)
    texto = re.sub(r"\bcomoestas\b", "como estas", texto)
    texto = re.sub(r"\bquehaces\b", "que haces", texto)
    # La identidad de quien desarrolló el asistente no forma parte de su
    # información disponible. Resolverlo localmente también funciona sin Gemini.
    pregunta_creador = (
        re.search(r"\b(?:quien|quienes|como se llama|nombre|identidad)\b", texto)
        and re.search(r"\b(?:desarrollador(?:a|es)?|programador(?:a|es)?|creador(?:a|es)?|"
                      r"desarrollo|desarrollado|programo|programado|creo|creado|hizo|hecho)\b", texto)
        and re.search(r"\b(?:te|tu|ti|asistente|chatbot|este chat|esta ia|esta inteligencia artificial)\b", texto)
    )
    if pregunta_creador:
        contexto["tema_social"] = "identidad_desarrollador"
        return _social("No puedo proporcionar datos personales sobre las personas que desarrollaron este asistente.")
    if (contexto.get("tema_social") == "identidad_desarrollador"
            and re.search(r"\b(?:responde|responder|responderme|di|dime|decir|respuesta)\b", texto)
            and re.search(r"\b(?:privad[oa]s?|confidencial(?:es)?|profesional|no puedo darte)\b", texto)):
        return _social("Entendido. Si vuelves a preguntar, responderé de forma breve y profesional.")
    calculo = _calculo_sencillo(pregunta)
    if calculo:
        return calculo
    cambio_estilo = _actualizar_preferencias(texto, contexto)
    tema = None
    expresion = r"(?:hola|holi|holaa|que tal|como estas|como te va|todo bien|que tal estas|que haces|que estas haciendo|buenos dias|buen dia|buenas tardes|buenas noches|buenas|saludos)"
    if re.fullmatch(rf"{expresion}(?: (?:{expresion}|asistente|iic|hoy|de nuevo))*", texto):
        tema = ("actividad" if "que haces" in texto or "que estas haciendo" in texto else
                "bienestar" if "como estas" in texto or "como te va" in texto or "todo bien" in texto else "saludo")
    if re.fullmatch(r"(?:(?:muchas|mil) )?gracias(?: (?:por todo|por tu ayuda|asistente|de verdad))?|te lo agradezco|eres genial|muy amable", texto):
        tema = "gracias"
    if re.fullmatch(r"adios|hasta luego|nos vemos|hasta pronto|chao|chau|buenas noches me voy", texto):
        tema = "despedida"
    if re.fullmatch(r"(?:ja){2,}|(?:je){2,}|jaja que (?:bueno|gracioso)", texto):
        tema = "risa"
    # Las metáforas de una obra son charla; una consulta de cifras conserva el motor ERP.
    consulta_mixta = es_consulta_sistema(pregunta) and re.search(
        r"\b(cuanto|cuantos|muestrame|consulta|revisa|cuales son|quiero saber|necesito saber|"
        r"(?:gastos|avance|presupuesto|materiales|asistencias) (?:de|del))\b", texto)
    if not consulta_mixta:
        if re.search(r"\b(piropos?|conquistar|conquitar|enamorar)\b", texto):
            tema = "piropo"
        elif re.search(r"\b(chistes?|bromas?)\b", texto) and not texto.startswith("sin "):
            tema = "chiste"
    if re.fullmatch(r"(?:dame (?:animos|una frase de animo)|animame|motivame|necesito (?:animos|motivacion))", texto):
        tema = "motivacion"
    if re.fullmatch(r"(?:eres (?:tonto|tonta|inutil)|no sirves|que (?:tonto|tonta) eres)", texto):
        tema = "correccion"
    if re.fullmatch(r"(?:esto es |tengo |es |una |que )*(?:una )?pregunta (?:tonta|rara|sin sentido|absurda)", texto):
        tema = "confianza"
    if detectar_animo(pregunta) and not es_consulta_sistema(pregunta) and len(texto.split()) <= 12:
        tema = {"alegre": "motivacion", "dudas": "dudas", "preocupado": "preocupacion", "cansado": "cansancio"}[detectar_animo(pregunta)]
    if not texto or re.fullmatch(r"(?:asdf\w*|qwerty\w*|([a-z])\1{4,})", texto):
        return _social(elegir_variante(contexto, "reformular"))
    continuacion = texto in {"otro", "otra", "uno mas", "otra idea", "dame otro", "dame otra", "mejoralo", "no repitas", "algo distinto", "uno diferente"}
    if not tema and (continuacion or cambio_estilo) and not es_consulta_sistema(pregunta):
        tema = contexto.get("tema_social")
    if tema:
        return responder_pregunta_abierta(pregunta, contexto, tema=tema)
    if cambio_estilo and not es_consulta_sistema(pregunta):
        preferencias = contexto["preferencias_conversacion"]
        ajustes = ["respuestas " + preferencias.get("extension", "claras")]
        if "emojis" in preferencias:
            ajustes.append("con emojis" if preferencias["emojis"] else "sin emojis")
        if "registro" in preferencias:
            ajustes.append("con un tono " + preferencias["registro"])
        return _social("¡Hecho! Ajustamos el plano de esta conversación: " + ", ".join(ajustes) + ".")
    return None


def es_pregunta_abierta(pregunta):
    """Evita que una curiosidad explícita termine en un selector de proyectos."""
    texto = normalizar_texto(pregunta)
    return not es_consulta_sistema(pregunta) and bool(re.match(
        r"(?:por que |que pasaria si |y si |puede[n]? |puedes |puedo |podria[n]? |como seria |imagina |"
        r"es (?:posible|verdad) |que (?:significa|es|son|opinas) |cual es |"
        r"cuentame |hablame |explicame )", texto))


def responder_pregunta_abierta(pregunta, contexto, *, tema="general"):
    from asistente_ia.servicios.gemini import responder_charla

    historial = contexto.get("historial_social", [])
    preferencias = dict(contexto.get("preferencias_conversacion", {}))
    preferencias["proyecto_seleccionado"] = bool(contexto.get("proyecto_actual"))
    tono = "Alegre, cercano, ingenioso y respetuoso; con identidad de ingeniería y construcción."
    if tema in {"preocupacion", "cansancio", "dudas"}:
        tono += " Acompaña con calma; no minimices la dificultad ni fuerces bromas."
    respuesta = responder_charla(pregunta, tono, historial, preferencias=preferencias, tema=tema)
    contexto["tema_social"] = tema
    if respuesta:
        respuesta = _aplicar_estilo(respuesta, contexto)
        repetida = any(SequenceMatcher(None, normalizar_texto(respuesta), normalizar_texto(turno.get("respuesta", ""))).ratio() > 0.88 for turno in historial)
        relacionada = re.search(r"\b(constru\w*|obra\w*|planos?|cimient\w*|arquitect\w*|ingenier\w*|edific\w*|ladrill\w*|cemento|grua\w*|puente\w*|estructura\w*|rascacielos?|columna\w*|muro\w*|acero|techo\w*|viga\w*)\b", normalizar_texto(respuesta))
        actividad_inventada = tema == "actividad" and not re.search(
            r"\b(esta conversacion|tu (?:mensaje|pregunta|idea)|para ayudarte|list[oa]|aqui para|esperando tu)\b", normalizar_texto(respuesta))
        if (tema in VARIANTES and repetida) or (tema in {"piropo", "chiste"} and not relacionada) or actividad_inventada:
            respuesta = None
    if respuesta:
        return _social(respuesta)
    if tema in VARIANTES:
        return _social(elegir_variante(contexto, tema))
    if re.match(r"(?:que pasaria si |y si |imagina )", normalizar_texto(pregunta)):
        return _social(_aplicar_estilo("¡Podemos darle forma a esa idea! 😊 ¿Quieres construir un escenario de fantasía o comprobar si sería posible en la realidad?", contexto))
    return _social("No pude generar una respuesta para esa pregunta en este momento. Inténtalo de nuevo o reformúlala con más detalles.")
