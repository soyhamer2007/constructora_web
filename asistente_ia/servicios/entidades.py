"""Resolución de proyectos desde el catálogo actual, sin entrenar nombres."""

import heapq
import json
import re
import unicodedata
from calendar import monthrange
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from rapidfuzz import fuzz

from proyectos.models import Proyecto
from asistente_ia.servicios.entidades_operativas import extraer_operativas


MAX_CANDIDATOS = 20
UMBRAL_SIMILITUD = 88
MARGEN_SIMILITUD = 8

# Vocabulario de la pregunta, nunca un catálogo de proyectos. Se conserva el
# interior de los nombres (por ejemplo, «Construcción de un colegio»).
_PALABRAS_CONSULTA = frozenset(
    "a al algo alguna algun ahora actual actualmente avance avances bajo bajos "
    "analisis analiza analizar asignado asignada asignados asignadas asistencia "
    "asistencias actividad actividades alerta alertas atraso atrasado retraso "
    "retrasado consumo consumido comparado comparar contra critico critica "
    "buenas buenos cambio cambiar como con conocer consulta consultar costo costos "
    "cual cuales cuanto cuanta cuantos cuantas de del detalles dia dias dime dinero "
    "el ella ello en es esa ese esta estado este esto estos estas evaluacion "
    "evaluar financiera financiero finanzas favor gasto gastos gastado gastada "
    "gasto gastaron gastamos general hola hay informe informacion inversion "
    "la las le lo los lleva llevamos mas material materiales me mi mis mostrar "
    "muestra necesito nivel obra obras o para pendiente porcentaje por presupuesto "
    "progreso proyecto proyectos puede puedes que quiero registrado registrados "
    "reporte resumen revisar riesgo riesgos saber sabes se seleccionado seleccionada "
    "seleccionar sobre son stock su sus tiene tienen total trabajador trabajadores "
    "un una uno ver va van y ya ejecutado ejecucion comparacion cuanto "
    "dame indica indicame informacion encuentra encuentran mismo misma cuanto "
    "llamado denominada denominado llamada "
    # Verbos, indicadores y complementos de las consultas soportadas. No son
    # nombres de proyectos; se eliminan sólo en los bordes de una referencia.
    "fecha fechas inicio inicial inicio fin final finalizacion finalizara termina "
    "termino entrega prevista desde cuando comenzo construccion construcciones "
    "compara corresponde relacion entre diferencia existe desviaciones fisico "
    "fisica economico economicos situacion diagnostico realiza genera detecta "
    "evalua revise revisa muestrame ha hemos han fue tiene tienen esta estan "
    "invertido inversion monto acumulado acumulada inversion cuesta avanzando "
    "avanzado avanzo avanzar falta faltan faltantes poco minimo debajo agotarse "
    "necesitan reposicion productos inventario criticos obreros personal quienes "
    "trabajan lista etapa fase activo activos finalizado terminada terminados "
    "terminado registrada registradas disponibles resumida datos principales "
    "completo completa integral toda si financieramente financiera financiera "
    "financieras financieros actuales evaluar evaluaciones presupuestal "
    "llevado realizado realizamos hacemos desea deseamos solicitamos favor "
    "hasta momento hoy ayer ultimo ultima ultimos ultimas tenemos nuestro nuestra "
    "estan ellas ellos esa ese esta aquel aquella ser sera sido hay haber "
    "cuentas costo costos cobrado registrada dinero ejecuciones porcentual "
    "porcentajes cuanto diagnosticar revisemos determinar necesito dime "
    "alarmas demoras demora atrasos retrasos problemas problema resumenes "
    "inversiones invertimos llevaban terminadas planificacion cancelados canceladas todo todas "
    "ubicacion ubicado ubicada ubicados ubicadas donde direccion situado situada localiza "
    "durante entre antes despues mes semana trimestre ano anos periodo rango solo solamente "
    "categoria rubro categorias rubros sobre superior inferior mayor menor menos igual "
    "asistieron asistio marcaron marco marcar marcacion marcaciones marcaje marcajes "
    "entrada entradas salida salidas faltaron faltas inasistencia inasistencias "
    "ausencia ausencias ausentes tardanza tardanzas tarde temprano llego llegaron horas trabajaron "
    "trabajada trabajadas registro registraron puntualidad porcentaje tasa "
    "contruccion construccion".split()
)


@lru_cache(maxsize=1)
def _vocabulario_consulta():
    """El banco contiene lenguaje de consulta genérico, nunca nombres del ERP.

    Complementa las palabras funcionales con verbos y variantes del mismo banco
    que alimenta el clasificador. Evita confundir «hemos», «fecha» o «invertido»
    con una nueva obra. El catálogo ORM no se cachea ni se usa para entrenar.
    """
    vocabulario = set(_PALABRAS_CONSULTA)
    ruta = Path(__file__).resolve().parents[1] / "dataset" / "intenciones.json"
    excluidas = {"saludo", "capacidades_asistente", "identidad_asistente",
                 "capacidades_ia", "identidad_ia", "preguntas_personalidad",
                 "informacion_empresa", "propiedades_disponibles"}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        for grupo in datos:
            if grupo["intencion"] not in excluidas:
                for pregunta in grupo["preguntas"]:
                    vocabulario.update(_normalizar(pregunta).split())
    except (OSError, ValueError, KeyError, TypeError):
        # Las reglas básicas de entidades siguen disponibles sin el dataset.
        pass
    return frozenset(vocabulario)


def _normalizar(texto):
    sin_tildes = "".join(
        letra for letra in unicodedata.normalize("NFKD", str(texto or ""))
        if not unicodedata.combining(letra)
    )
    return " ".join(re.findall(r"\w+", sin_tildes.casefold()))


def _referencia(texto):
    """Retira el marco de la pregunta, sin fragmentar nombres compuestos."""
    marcador = re.search(r"\b(?:proyecto|obra)\b\s+(.+)", texto)
    referencia = marcador.group(1) if marcador else texto
    palabras = referencia.split()
    vocabulario = _vocabulario_consulta()
    while palabras and palabras[0] in vocabulario:
        palabras.pop(0)
    while palabras and palabras[-1] in vocabulario:
        palabras.pop()
    return " ".join(palabras)


def _coincidencia_exacta(texto, nombre):
    # No permite «Hotel» dentro de «Hotelería» ni escoger «Hotel» cuando se
    # solicitó «Hotel desconocido». Los términos restantes deben ser consulta.
    patron = r"(?<!\w)" + re.escape(nombre) + r"(?!\w)"
    for coincidencia in re.finditer(patron, texto):
        resto = texto[:coincidencia.start()] + " " + texto[coincidencia.end():]
        if all(palabra in _vocabulario_consulta() for palabra in resto.split()):
            return True
    return False


def resolver_proyecto(texto, proyectos=None, *, contexto=None):
    """Devuelve una entidad inequívoca, candidatos acotados y señal de mención.

    ``proyectos`` puede ser un QuerySet ya filtrado por el llamador. Se consultan
    únicamente ID/nombre mediante iterator; el catálogo no se conserva entre
    peticiones. El recorrido cuesta O(N), adecuado para miles de registros sin
    migraciones ni extensiones PostgreSQL. Nunca se desambiguan nombres iguales.

    ``candidatos`` contiene como máximo 20 IDs para ofrecer selección, no una
    selección automática. Una mención sin coincidencia mantiene
    ``mencion_explicita=True`` para impedir reutilizar otro proyecto del contexto.
    """
    texto = _normalizar(texto)
    referencia = _referencia(texto)
    resultado = {"proyecto": None, "candidatos": [], "mencion_explicita": bool(referencia)}
    if not referencia:
        return resultado

    proyectos = Proyecto.objects.all() if proyectos is None else proyectos
    exactos = []
    abreviados = []
    longitud_exacta = 0
    aproximados = []
    numeros = re.findall(r"\d+", referencia)

    for identificador, nombre_original in proyectos.order_by("pk").values_list(
        "pk", "nombre"
    ).iterator(chunk_size=500):
        nombre = _normalizar(nombre_original)
        if not nombre or not any(p not in _vocabulario_consulta() for p in nombre.split()):
            continue
        if _coincidencia_exacta(texto, nombre):
            if len(nombre) > longitud_exacta:
                exactos = [identificador]
                longitud_exacta = len(nombre)
            elif len(nombre) == longitud_exacta and len(exactos) <= MAX_CANDIDATOS:
                exactos.append(identificador)
            continue

        palabras_referencia = set(referencia.split())
        nombre_reducido = _referencia(nombre)
        if (palabras_referencia and palabras_referencia <= set(nombre_reducido.split())
                and numeros == re.findall(r"\d+", nombre)
                and len(abreviados) <= MAX_CANDIDATOS):
            abreviados.append(identificador)
            continue

        # No se aproxima sobre la pregunta completa ni sobre fragmentos muy
        # cortos. Los números distinguen obras, etapas y lotes: deben coincidir.
        if min(len(referencia), len(nombre)) < 5 or numeros != re.findall(r"\d+", nombre):
            continue
        puntuacion = max(fuzz.ratio(referencia, nombre, score_cutoff=80),
                         fuzz.ratio(referencia, nombre_reducido, score_cutoff=80))
        if puntuacion:
            heapq.heappush(aproximados, (puntuacion, -identificador, identificador))
            if len(aproximados) > MAX_CANDIDATOS + 1:
                heapq.heappop(aproximados)

    if not exactos and abreviados:
        exactos = abreviados
    if exactos:
        if len(exactos) == 1:
            resultado["proyecto"] = proyectos.filter(pk=exactos[0]).first()
        else:
            resultado["candidatos"] = exactos[:MAX_CANDIDATOS]
            # El demostrativo sólo desambigua entre coincidencias reales de la
            # pregunta. Un contexto externo nunca amplía el catálogo autorizado.
            actual = (contexto or {}).get("proyecto_actual")
            identificador = actual.get("id") if isinstance(actual, dict) else actual
            if (isinstance(identificador, int) and not isinstance(identificador, bool)
                    and identificador in exactos
                    and re.search(r"\b(ese|esa|este|esta|mismo|misma)\b", texto)):
                resultado["proyecto"] = proyectos.filter(pk=identificador).first()
                resultado["candidatos"] = []
        return resultado

    aproximados.sort(reverse=True)
    if aproximados:
        mejor = aproximados[0][0]
        segundo = aproximados[1][0] if len(aproximados) > 1 else 0
        # Nombres cortos requieren más evidencia; «Sur» y «Surco» no son
        # intercambiables, y diferencias pequeñas deben pedir selección.
        umbral = 94 if len(referencia) < 7 else UMBRAL_SIMILITUD
        if mejor >= umbral and mejor - segundo >= MARGEN_SIMILITUD:
            resultado["proyecto"] = proyectos.filter(pk=aproximados[0][2]).first()
            resultado["aproximado"] = True
        else:
            resultado["candidatos"] = [
                identificador for puntuacion, _, identificador in aproximados
                if mejor - puntuacion < MARGEN_SIMILITUD
            ][:MAX_CANDIDATOS]
    return resultado


def obtener_proyecto_mencionado(texto, proyectos=None):
    """API histórica: nombre únicamente cuando la resolución es inequívoca."""
    proyecto = resolver_proyecto(texto, proyectos=proyectos)["proyecto"]
    return proyecto.nombre if proyecto is not None else None


def obtener_lista_proyectos(proyectos=None):
    """API histórica; el flujo conversacional usa el selector paginado."""
    proyectos = Proyecto.objects.all() if proyectos is None else proyectos
    return list(proyectos.values_list("nombre", flat=True))


_MESES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5,
    "junio": 6, "julio": 7, "agosto": 8, "septiembre": 9,
    "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
}
_PATRON_MES = "|".join(_MESES)
_CATEGORIAS_GASTO = {
    "materiales": r"materiales|insumos",
    "mano_obra": r"mano de obra|jornales",
    "transporte": r"transporte|fletes",
    "equipos": r"equipos(?: y maquinaria)?|maquinaria",
    "servicios": r"servicios",
    "seguridad": r"seguridad",
    "otros": r"otros",
}


def _texto_con_signos(texto):
    return "".join(
        letra for letra in unicodedata.normalize("NFKD", str(texto or "").casefold())
        if not unicodedata.combining(letra)
    )


def _sin_fragmentos(texto, fragmentos):
    """Conserva posiciones para no confundir una fecha con un número de obra."""
    caracteres = list(texto)
    for inicio, fin in fragmentos:
        caracteres[inicio:fin] = " " * (fin - inicio)
    return "".join(caracteres)


def _hoy_local():
    zona = ZoneInfo(getattr(settings, "ASISTENTE_TIME_ZONE", "America/Lima"))
    return timezone.now().astimezone(zona).date()


def _extraer_fechas(texto, hoy):
    """Fechas inclusivas ISO y periodos españoles, sin interpretar años sueltos.

    Las fechas imposibles y los rangos invertidos se reportan al gestor; nunca
    se ejecuta silenciosamente una consulta sin el filtro que pidió el usuario.
    """
    fechas, fragmentos, errores = [], [], []

    def ocupado(inicio, fin):
        return any(inicio < otro_fin and fin > otro_inicio for otro_inicio, otro_fin in fragmentos)

    def agregar(coincidencia, desde, hasta=None):
        fechas.append({"texto": coincidencia.group(), "desde": desde.isoformat(),
                       "hasta": (hasta or desde).isoformat(),
                       "tipo": "periodo" if hasta and hasta != desde else "fecha",
                       "_inicio": coincidencia.start(), "_fin": coincidencia.end()})
        fragmentos.append(coincidencia.span())

    def absoluta(coincidencia, ano, mes, dia):
        try:
            agregar(coincidencia, date(int(ano), int(mes), int(dia)))
        except ValueError:
            errores.append(f"La fecha «{coincidencia.group()}» no es válida.")
            fragmentos.append(coincidencia.span())

    # «Del 1 al 12 de octubre» es un único periodo, no un proyecto llamado «1».
    rango_dias = rf"\b(?:del|desde el|entre el|entre) (\d{{1,2}}) (?:al|hasta el|y el|y) (\d{{1,2}}) de ({_PATRON_MES})(?: (?:de |del )?(\d{{4}}))?\b"
    for coincidencia in re.finditer(rango_dias, texto):
        dia_inicial, dia_final, mes, ano = coincidencia.groups()
        try:
            desde = date(int(ano or hoy.year), _MESES[mes], int(dia_inicial))
            hasta = date(int(ano or hoy.year), _MESES[mes], int(dia_final))
            if desde > hasta:
                raise ValueError
            agregar(coincidencia, desde, hasta)
        except ValueError:
            errores.append(f"El periodo «{coincidencia.group()}» no es válido.")
            fragmentos.append(coincidencia.span())

    for coincidencia in re.finditer(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", texto):
        absoluta(coincidencia, *coincidencia.groups())
    for coincidencia in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", texto):
        if not ocupado(*coincidencia.span()):
            dia, mes, ano = coincidencia.groups()
            absoluta(coincidencia, ano, mes, dia)
    for coincidencia in re.finditer(rf"\b(\d{{1,2}}) de ({_PATRON_MES})(?: (?:de |del )?(\d{{4}}))?\b", texto):
        if ocupado(*coincidencia.span()):
            continue
        dia, mes, ano = coincidencia.groups()
        # «Puente 28 de Julio» es un nombre; «desde el 28 de julio» es una fecha.
        prefijo = texto[:coincidencia.start()]
        if not ano and not re.search(r"\b(el|desde|hasta|entre|al|del|dia)\s*$", prefijo):
            continue
        absoluta(coincidencia, ano or hoy.year, _MESES[mes], dia)

    for coincidencia in re.finditer(rf"\b({_PATRON_MES})(?: (?:de |del )?(\d{{4}}))?\b", texto):
        if ocupado(*coincidencia.span()):
            continue
        mes, ano = coincidencia.groups()
        if not ano and not re.search(r"\b(en|durante|desde|hasta|de|del|mes de)\s*$", texto[:coincidencia.start()]):
            continue
        # Evita fechas parciales de nombres como «Puente 28 de Julio».
        if re.search(r"\b\d{1,2} de\s*$", texto[:coincidencia.start()]):
            continue
        numero_ano, numero_mes = int(ano or hoy.year), _MESES[mes]
        try:
            agregar(coincidencia, date(numero_ano, numero_mes, 1),
                    date(numero_ano, numero_mes, monthrange(numero_ano, numero_mes)[1]))
        except ValueError:
            errores.append(f"El periodo «{coincidencia.group()}» no es válido.")
            fragmentos.append(coincidencia.span())

    for coincidencia in re.finditer(r"\b(?:en|durante|del ano|el ano|ano) (\d{4})\b", texto):
        if not ocupado(*coincidencia.span()):
            ano = int(coincidencia.group(1))
            try:
                agregar(coincidencia, date(ano, 1, 1), date(ano, 12, 31))
            except ValueError:
                errores.append(f"El periodo «{coincidencia.group()}» no es válido.")
                fragmentos.append(coincidencia.span())

    relativos = r"\b(hoy|ayer|anteayer|esta semana|semana actual|semana pasada|este mes|mes actual|mes pasado|mes anterior|este trimestre|trimestre actual|trimestre pasado|este ano|ano actual|ano pasado|ultimos? \d{1,4} dias?)\b"
    for coincidencia in re.finditer(relativos, texto):
        if ocupado(*coincidencia.span()):
            continue
        periodo = coincidencia.group()
        desde = hasta = hoy
        if periodo in {"ayer", "anteayer"}:
            desde = hasta = hoy - timedelta(days=1 if periodo == "ayer" else 2)
        elif "semana" in periodo:
            desde = hoy - timedelta(days=hoy.weekday())
            if "pasada" in periodo:
                desde -= timedelta(days=7)
            hasta = desde + timedelta(days=6)
        elif "trimestre" in periodo:
            mes = ((hoy.month - 1) // 3) * 3 + 1
            ano = hoy.year
            if "pasado" in periodo:
                mes -= 3
                if mes < 1:
                    mes += 12
                    ano -= 1
            desde = date(ano, mes, 1)
            hasta = date(ano, mes + 2, monthrange(ano, mes + 2)[1])
        elif "mes" in periodo:
            desde = hoy.replace(day=1)
            if "pasado" in periodo or "anterior" in periodo:
                desde = (desde - timedelta(days=1)).replace(day=1)
            hasta = desde.replace(day=monthrange(desde.year, desde.month)[1])
        elif "ano" in periodo:
            ano = hoy.year - (1 if "pasado" in periodo else 0)
            desde, hasta = date(ano, 1, 1), date(ano, 12, 31)
        elif periodo.startswith("ultimo"):
            cantidad = int(re.search(r"\d+", periodo).group())
            if cantidad < 1:
                errores.append("El periodo debe incluir al menos un día.")
                fragmentos.append(coincidencia.span())
                continue
            desde = hoy - timedelta(days=cantidad - 1)
        agregar(coincidencia, desde, hasta)

    fechas.sort(key=lambda elemento: elemento["_inicio"])
    filtros = {}
    if len(fechas) == 1:
        fecha = fechas[0]
        prefijo = texto[:fecha["_inicio"]]
        if re.search(r"\b(desde|a partir de)(?: el)?\s*$", prefijo):
            filtros["fecha_desde"] = fecha["desde"]
        elif re.search(r"\b(hasta)(?: el)?\s*$", prefijo):
            filtros["fecha_hasta"] = fecha["hasta"]
        elif re.search(r"\bantes de(?:l| el)?\s*$", prefijo):
            try:
                filtros["fecha_hasta"] = (date.fromisoformat(fecha["desde"]) - timedelta(days=1)).isoformat()
            except OverflowError:
                errores.append("La fecha solicitada está fuera del rango válido.")
        elif re.search(r"\bdespues de(?:l| el)?\s*$", prefijo):
            try:
                filtros["fecha_desde"] = (date.fromisoformat(fecha["hasta"]) + timedelta(days=1)).isoformat()
            except OverflowError:
                errores.append("La fecha solicitada está fuera del rango válido.")
        else:
            filtros.update(fecha_desde=fecha["desde"], fecha_hasta=fecha["hasta"])
    elif len(fechas) == 2:
        primera, segunda = fechas
        enlace = texto[primera["_fin"]:segunda["_inicio"]]
        if re.fullmatch(r"\s*(?:y|a|al|hasta|hasta el|y el|-)\s*", enlace):
            if primera["desde"] > segunda["hasta"]:
                errores.append("La fecha inicial debe ser anterior o igual a la fecha final.")
            else:
                filtros.update(fecha_desde=primera["desde"], fecha_hasta=segunda["hasta"])
        else:
            errores.append("Indique un único periodo con una fecha inicial y una fecha final.")
    elif len(fechas) > 2:
        errores.append("Indique un único periodo con una fecha inicial y una fecha final.")
    for fecha in fechas:
        fecha.pop("_inicio")
        fecha.pop("_fin")
    return fechas, filtros if not errores else {}, fragmentos, errores


def filtrar_proyectos_por_ubicacion(proyectos, ubicacion):
    """Filtra tildes y mayúsculas sin extensiones SQL ni consultas por fila.

    Lee sólo las ubicaciones distintas del catálogo autorizado; el resultado
    sigue siendo un QuerySet y puede paginarse/combinarse con otros filtros.
    """
    ubicacion = _normalizar(ubicacion)
    if not ubicacion:
        return proyectos
    nombres = [nombre for nombre in proyectos.order_by().values_list("ubicacion", flat=True).distinct()
               if ubicacion in _normalizar(nombre)]
    return proyectos.filter(ubicacion__in=nombres)


def _extraer_ubicacion(texto, proyectos):
    """El marcador aporta la intención geográfica, el ORM valida «en Lima».

    No hay catálogo geográfico hardcodeado y los nombres de ubicaciones no se
    incorporan al vocabulario de consulta ni al banco NLP.
    """
    patron = (
        r"\b(?P<marcador>(?:(?:ubicad[oa]s?|situad[oa]s?|localizad[oa]s?) en|"
        r"(?:distrito|ciudad|provincia|departamento) de|ubicacion|en))\s+"
        r"(?P<lugar>[a-z][a-z\s-]*?)(?=\s+(?:desde|hasta|durante|con|entre|"
        r"que|y (?:con|sin|de|del|los|las)|el \d|del \d|en (?:el|la|este|esta))\b|[?¿.,;!\d]|$)"
    )
    for coincidencia in re.finditer(patron, texto):
        lugar = coincidencia.group("lugar").strip()
        palabras = lugar.split()
        while palabras and palabras[-1] in _PALABRAS_CONSULTA:
            palabras.pop()
        lugar = " ".join(palabras)
        if not lugar or lugar in {"ejecucion", "planificacion", "materiales", "mano de obra", "general"}:
            continue
        explicito = coincidencia.group("marcador") != "en"
        listado = bool(re.search(r"\b(proyectos|obras)\b", texto))
        if explicito or listado or filtrar_proyectos_por_ubicacion(proyectos, lugar).exists():
            return lugar, coincidencia.span()
    return None, None


def _extraer_filtros(texto):
    filtros = {}
    if re.search(r"\bactiv[oa]s?\b", texto):
        filtros["estados"] = ["planificacion", "ejecucion"]
    estados = []
    for patron, estado in (
        (r"\bplanificacion\b", "planificacion"),
        (r"\b(?:ejecucion|en curso)\b", "ejecucion"),
        (r"\b(?:finalizad[oa]s?|terminad[oa]s?)\b", "finalizado"),
        (r"\bcancelad[oa]s?\b", "cancelado"),
    ):
        if re.search(patron, texto):
            estados.append(estado)
    if estados:
        filtros["estados"] = estados
    # La negación cambia el filtro; «no finalizados» nunca significa finalizados.
    excluidos = set()
    for patron, estado in ((r"finalizad[oa]s?|terminad[oa]s?", "finalizado"),
                          (r"cancelad[oa]s?", "cancelado"),
                          (r"en ejecucion", "ejecucion"),
                          (r"en planificacion", "planificacion")):
        if re.search(rf"\b(?:no|excepto|excluir|excluye|sin incluir) (?:los |las )?(?:{patron})\b", texto):
            excluidos.add(estado)
    if excluidos:
        filtros["estados"] = [estado for estado, _ in Proyecto.ESTADOS if estado not in excluidos]
    if re.search(r"\b(?:stock|inventario|existencias)\b.*\b(?:baj[oa]s?|minim[oa]s?|critic[oa]s?)\b", texto):
        filtros["stock_bajo"] = True
    # «Materiales de Hotel» no significa filtrar una consulta financiera.
    financiero = re.search(r"\b(?:gastos?|gastad[oa]|gastamos|invertido|costos?|inversion|categoria|rubro)\b", texto)
    if financiero:
        categorias = [clave for clave, patron in _CATEGORIAS_GASTO.items()
                      if re.search(rf"\b(?:en|de|por|categoria|rubro) (?:{patron})\b", texto)]
        if len(categorias) == 1:
            filtros["categoria"] = categorias[0]
        elif categorias:
            filtros["categorias"] = categorias
    return filtros


def _extraer_numeros(texto):
    numeros = []
    patron = r"(?<!\w)[+-]?(?:\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?)(?!\w)"
    for coincidencia in re.finditer(patron, texto):
        numero = coincidencia.group()
        if "," in numero and "." in numero:
            separador_decimal = "," if numero.rfind(",") > numero.rfind(".") else "."
            numero = numero.replace("." if separador_decimal == "," else ",", "").replace(",", ".")
        elif re.fullmatch(r"[+-]?\d{1,3}(?:[.,]\d{3})+", numero):
            numero = numero.replace(",", "").replace(".", "")
        else:
            numero = numero.replace(",", ".")
        numeros.append(float(numero) if "." in numero else int(numero))
    return numeros


def _tipo_consulta(texto):
    """Dato solicitado; el clasificador conserva la autoridad sobre la intención."""
    for patron, tipo in (
        (r"\b(?:donde|ubicacion|ubicad[oa]|direccion)\b", "ubicacion"),
        (r"\b(?:informe|reporte|evaluacion|resumen|como esta)\b", "evaluacion"),
        (r"\b(?:gastos?|gastado|invertido|dinero|costos?|inversion|presupuesto)\b", "gastos"),
        (r"\b(?:avance|porcentaje|progreso|ejecutado|como va|cuanto falta)\b", "avance"),
        (r"\b(?:stock|materiales|inventario)\b", "materiales"),
        (r"\b(?:trabajadores|personal|obreros)\b", "trabajadores"),
        (r"\b(?:riesgos?|alertas?|retrasos?)\b", "riesgos"),
        (r"\b(?:proyectos|obras)\b", "listado"),
        (r"\b(?:estado|fase|etapa|terminada|finalizado)\b", "estado"),
        (r"\b(?:fecha|inicio|fin|comenzo|entrega)\b", "fechas"),
    ):
        if re.search(patron, texto):
            return tipo
    return None


def extraer_entidades(texto, proyectos=None, *, contexto=None, fecha_referencia=None):
    """Analiza una pregunta sin ejecutar consultas empresariales ni mutar memoria.

    ``proyectos`` es el catálogo autorizado y siempre se preserva. Devuelve una
    instancia sólo ante coincidencia inequívoca; una pregunta sin nombre deja
    ``proyecto=None`` para que el gestor decida si reutiliza su contexto.
    Fechas/filtros son serializables y no se aplican silenciosamente a métricas:
    la capa de consultas decide qué filtros soporta para cada intención.
    """
    proyectos = Proyecto.objects.all() if proyectos is None else proyectos
    original = _texto_con_signos(texto)
    fechas, temporales, fragmentos, errores = _extraer_fechas(original, fecha_referencia or _hoy_local())
    sin_fechas = _sin_fragmentos(original, fragmentos)
    ubicacion, fragmento_ubicacion = _extraer_ubicacion(sin_fechas, proyectos)
    limpio = _sin_fragmentos(sin_fechas, [fragmento_ubicacion]) if fragmento_ubicacion else sin_fechas
    normalizado = _normalizar(limpio)
    filtros = _extraer_filtros(normalizado)
    filtros.update(temporales)
    if ubicacion:
        filtros["ubicacion"] = ubicacion
        catalogo = filtrar_proyectos_por_ubicacion(proyectos, ubicacion)
    else:
        catalogo = proyectos
    # Una categoría es filtro de gasto, nunca una parte del nombre de proyecto.
    for categoria in filtros.get("categorias", [filtros.get("categoria")]):
        if categoria:
            normalizado = re.sub(rf"\b(?:en|de|por|categoria|rubro) (?:{_CATEGORIAS_GASTO[categoria]})\b", " ", normalizado)
    operativas, normalizado = extraer_operativas(normalizado, catalogo)
    entidad = resolver_proyecto(normalizado, catalogo, contexto=contexto)
    entidad.update({
        "ubicacion": ubicacion, "fechas": fechas, "numeros": _extraer_numeros(sin_fechas),
        "filtros": filtros, "tipo_consulta": _tipo_consulta(_normalizar(original)),
        "referencia_contextual": bool(re.search(r"\b(?:ese|esa|este|esta|mismo|misma)\b", normalizado)),
        "errores": errores, "texto_consulta": " ".join(normalizado.split()),
        "entidades_operativas": operativas,
    })
    return entidad
