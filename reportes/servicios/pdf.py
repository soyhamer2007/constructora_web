"""Documentos empresariales en PDF, sin consultas ni modificaciones de datos.

Los datos se obtienen en ``datos.py`` y se reciben como una instantánea. Esto
mantiene la presentación independiente de las reglas de negocio y de la BD.
"""

from collections import Counter
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import re
from xml.sax.saxutils import escape

from django.conf import settings
from django.contrib.staticfiles import finders
from django.utils import timezone
import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    KeepInFrame,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .fechas import ZONA_REPORTES


AZUL = colors.HexColor("#142D4E")
AZUL_MEDIO = colors.HexColor("#35648C")
GRIS = colors.HexColor("#596779")
FONDO = colors.HexColor("#F1F5F9")
BORDE = colors.HexColor("#DCE4ED")
TEXTO = colors.HexColor("#243447")
ROJO = colors.HexColor("#A4333D")
VERDE = colors.HexColor("#18735A")
ANCHO = A4[0] - 36 * mm
SISTEMA = "Sistema de Gestión Integral de Proyectos"
TITULOS = {
    "general": "Reporte general del proyecto",
    "financiero": "Análisis financiero del proyecto",
    "avance": "Reporte de avance de obra",
    "materiales": "Reporte de materiales e inventario",
}


def _fuentes():
    """Incrusta las fuentes incluidas en ReportLab, sin servicios externos."""
    carpeta = Path(reportlab.__file__).parent / "fonts"
    for nombre, archivo in (("IIC", "Vera.ttf"), ("IIC-Bold", "VeraBd.ttf")):
        if nombre not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(nombre, str(carpeta / archivo)))
    pdfmetrics.registerFontFamily("IIC", normal="IIC", bold="IIC-Bold")


def _estilos():
    _fuentes()
    base = getSampleStyleSheet()
    estilos = {}
    configuraciones = {
        "titulo": dict(fontName="IIC-Bold", fontSize=22, leading=28, textColor=AZUL,
                       spaceAfter=9),
        "subtitulo": dict(fontSize=11, leading=16, textColor=GRIS, spaceAfter=12),
        "seccion": dict(fontName="IIC-Bold", fontSize=12, leading=17, textColor=AZUL,
                        spaceBefore=18, spaceAfter=9, keepWithNext=True),
        "texto": dict(fontSize=9, leading=14, textColor=TEXTO, spaceAfter=6),
        "nota": dict(fontSize=8, leading=12, textColor=GRIS, spaceAfter=7),
        "celda": dict(fontSize=8, leading=12, textColor=TEXTO),
        "cabecera": dict(fontName="IIC-Bold", fontSize=7.8, leading=11,
                         textColor=colors.white),
        "etiqueta": dict(fontSize=8, leading=12, textColor=GRIS),
        "valor": dict(fontName="IIC-Bold", fontSize=18, leading=24, textColor=AZUL),
    }
    for nombre, opciones in configuraciones.items():
        estilos[nombre] = ParagraphStyle(
            "IIC-" + nombre, parent=base["Normal"], fontName="IIC",
            alignment=TA_LEFT, splitLongWords=True, **{
                clave: valor for clave, valor in opciones.items() if clave != "fontName"
            },
        )
        estilos[nombre].fontName = opciones.get("fontName", "IIC")
    return estilos


def _texto(valor):
    """Escapa marcado y quita controles no imprimibles de contenido registrado."""
    contenido = str(valor) if valor is not None and valor != "" else "No registrado"
    contenido = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\uD800-\uDFFF\uFFFE\uFFFF]", "", contenido)
    # El motor NLP puede entregar indicadores emoji; el PDF usa indicadores propios.
    contenido = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", contenido)
    return escape(contenido).replace("\r\n", "\n").replace("\n", "<br/>")


def _p(valor, estilos, estilo="celda"):
    return Paragraph(_texto(valor), estilos[estilo])


def _numero(valor):
    return f"{Decimal(str(valor or 0)):,.2f}"


def _dinero(valor):
    return "S/ " + _numero(valor)


def _porcentaje(valor):
    return _numero(valor) + " %"


def _fecha(valor):
    return valor.strftime("%d/%m/%Y") if valor else "No registrada"


def _fecha_generacion(valor):
    if timezone.is_aware(valor):
        valor = valor.astimezone(ZONA_REPORTES)
    return valor.strftime("%d/%m/%Y · %H:%M") + " (Lima, UTC-05:00)"


def _logo(empresa=None, configuracion=None):
    if configuracion is not None and not configuracion.mostrar_logo:
        return None
    archivo = getattr(empresa, "logo", None)
    if archivo:
        # Usa el storage de Django; no supone rutas locales ni descarga URLs.
        try:
            with archivo.open("rb") as fuente:
                contenido = fuente.read(8 * 1024 * 1024 + 1)
            if len(contenido) > 8 * 1024 * 1024:
                return None
            return ImageReader(BytesIO(contenido))
        except (OSError, ValueError):
            # Un archivo retirado del storage no debe impedir descargar datos.
            return None
    encontrado = finders.find("logo.png")
    if encontrado:
        return ImageReader(encontrado)
    # STATIC_ROOT permite también generar informes en despliegues con collectstatic.
    candidatos = [Path(settings.BASE_DIR) / "img" / "logo.png"]
    if settings.STATIC_ROOT:
        candidatos.insert(0, Path(settings.STATIC_ROOT) / "logo.png")
    for candidato in candidatos:
        if candidato.is_file():
            return ImageReader(str(candidato))
    return None


class BarraAvance(Flowable):
    """Indicador vectorial legible tanto en pantalla como impreso."""

    def __init__(self, porcentaje, width=80, height=23, color=AZUL_MEDIO):
        super().__init__()
        self.width = width
        self.height = height
        self.porcentaje = Decimal(str(porcentaje or 0))
        self.color = color

    def draw(self):
        c = self.canv
        c.setFillColor(TEXTO)
        c.setFont("IIC-Bold", 8)
        c.drawString(0, self.height - 9, _porcentaje(self.porcentaje))
        c.setFillColor(BORDE)
        c.roundRect(0, 0, self.width, 5, 2, stroke=0, fill=1)
        longitud = self.width * float(max(0, min(100, self.porcentaje))) / 100
        if longitud:
            c.setFillColor(self.color)
            c.roundRect(0, 0, longitud, 5, min(2, longitud / 2), stroke=0, fill=1)


class DistribucionGastos(Flowable):
    """Gráfico de barras vectorial; no requiere matplotlib ni archivos temporales."""

    def __init__(self, categorias):
        super().__init__()
        self.categorias = categorias
        self.width = ANCHO
        self.height = 20 + 34 * len(categorias)

    def draw(self):
        c = self.canv
        etiqueta = 137
        ancho_barra = self.width - etiqueta - 62
        for indice, categoria in enumerate(self.categorias):
            y = self.height - 24 - indice * 34
            c.setFont("IIC", 8)
            c.setFillColor(TEXTO)
            c.drawString(0, y + 3, str(categoria["nombre"]))
            c.setFillColor(FONDO)
            c.roundRect(etiqueta, y, ancho_barra, 13, 3, stroke=0, fill=1)
            proporcion = float(max(0, min(100, categoria["porcentaje"]))) / 100
            if proporcion:
                c.setFillColor(AZUL if indice % 2 == 0 else AZUL_MEDIO)
                c.roundRect(etiqueta, y, ancho_barra * proporcion, 13,
                            min(3, ancho_barra * proporcion / 2), stroke=0, fill=1)
            c.setFont("IIC-Bold", 8)
            c.setFillColor(AZUL)
            c.drawRightString(self.width, y + 3, _porcentaje(categoria["porcentaje"]))


def _tabla(cabeceras, filas, anchos, estilos, criticos=()):
    """Repite cabecera y divide celdas extensas sin perder datos al paginar."""
    contenido = [[_p(valor, estilos, "cabecera") for valor in cabeceras]]
    contenido.extend([
        [valor if isinstance(valor, Flowable) else _p(valor, estilos) for valor in fila]
        for fila in filas
    ])
    tabla = Table(contenido, colWidths=anchos, repeatRows=1,
                  hAlign="LEFT", splitByRow=1, splitInRow=1)
    reglas = [
        ("BACKGROUND", (0, 0), (-1, 0), AZUL),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, FONDO]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, AZUL),
        ("LINEBELOW", (0, 1), (-1, -1), 0.35, BORDE),
    ]
    for indice in criticos:
        reglas.append(("BACKGROUND", (0, indice + 1), (-1, indice + 1),
                       colors.HexColor("#FFF1F2")))
    tabla.setStyle(TableStyle(reglas))
    return tabla


def _indicadores(indicadores, estilos):
    ancho = ANCHO / len(indicadores)
    tabla = Table([
        [[_p(valor, estilos, "valor"), _p(etiqueta, estilos, "etiqueta")]
         for etiqueta, valor in indicadores]
    ], colWidths=[ancho] * len(indicadores), hAlign="LEFT")
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), FONDO),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDE),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
    ]))
    return tabla


def _seccion(historia, titulo, estilos):
    historia.append(_p(titulo, estilos, "seccion"))


def _informacion(historia, datos, estilos):
    proyecto = datos.get("proyecto")
    if proyecto is None:
        historia.append(_p("Alcance: inventario general de la empresa.", estilos, "texto"))
        return
    _seccion(historia, "01 / Información del proyecto", estilos)
    filas = [
        ("Nombre", proyecto.nombre),
        ("Ubicación", proyecto.ubicacion),
        ("Estado", proyecto.get_estado_display()),
        ("Fecha de inicio", _fecha(proyecto.fecha_inicio)),
        ("Fecha de fin", _fecha(proyecto.fecha_fin)),
    ]
    historia.append(_tabla(["Dato", "Información"], filas,
                           [ANCHO * .27, ANCHO * .73], estilos))
    historia.append(Spacer(1, 9))
    historia.append(_p("Descripción", estilos, "etiqueta"))
    historia.append(_p(proyecto.descripcion or "Sin descripción registrada.", estilos, "texto"))


def _actividades(historia, datos, estilos, detalle=False):
    actividades = datos.get("actividades", [])
    if not actividades:
        historia.append(_p("No hay actividades registradas para este proyecto.", estilos, "texto"))
        return
    conteo = Counter(actividad.get_estado_display() for actividad in actividades)
    historia.append(_p(" · ".join(f"{estado}: {cantidad}" for estado, cantidad in conteo.items()),
                       estilos, "nota"))
    filas = []
    for actividad in actividades:
        filas.append([
            actividad.nombre,
            actividad.get_estado_display(),
            _fecha(actividad.fecha_inicio),
            _fecha(actividad.fecha_fin_programada),
            BarraAvance(actividad.porcentaje_avance, width=68,
                        color=ROJO if actividad.estado == "retrasado" else AZUL_MEDIO),
        ])
    historia.append(_tabla(["Actividad", "Estado", "Inicio", "Fin previsto", "Avance"],
                           filas, [ANCHO - 322, 83, 77, 77, 85], estilos))
    if detalle:
        _seccion(historia, "Responsables y observaciones", estilos)
        for numero, actividad in enumerate(actividades, 1):
            # Se deja el contenido largo fuera de una única fila indivisible.
            historia.append(KeepTogether([
                _p(f"{numero:02d}. {actividad.nombre}", estilos, "seccion"),
                _p(f"Responsable: {actividad.responsable or 'No registrado'}", estilos, "texto"),
            ]))
            if actividad.descripcion:
                historia.append(_p(actividad.descripcion, estilos, "texto"))
            historia.append(_p("Observaciones: " + (actividad.observaciones or "Sin observaciones registradas."),
                               estilos, "texto"))


def _categorias(historia, datos, estilos, grafico=False):
    categorias = datos.get("categorias", [])
    if not categorias:
        historia.append(_p("No hay gastos vigentes registrados para este proyecto.", estilos, "texto"))
        return
    filas = [[categoria["nombre"], _dinero(categoria["monto"]),
              _porcentaje(categoria["porcentaje"])] for categoria in categorias]
    filas.append(["TOTAL", _dinero(datos.get("total_gastos", 0)),
                  "100.00 %" if datos.get("total_gastos", 0) > 0 else "0.00 %"])
    historia.append(_tabla(["Categoría de gasto", "Importe", "Distribución"], filas,
                           [ANCHO * .46, ANCHO * .29, ANCHO * .25], estilos))
    if grafico and datos.get("total_gastos", 0) > 0:
        _seccion(historia, "Distribución porcentual del gasto", estilos)
        historia.append(DistribucionGastos(categorias))


def _materiales(historia, datos, estilos, detalle=False):
    materiales = datos.get("materiales", [])
    proyecto = datos.get("proyecto")
    historia.append(_p(
        "El stock actual y mínimo corresponden al inventario global de la empresa. "
        + ("El consumo mostrado corresponde a las salidas de material registradas para este proyecto."
           if proyecto else "El consumo mostrado suma las salidas registradas en el inventario."),
        estilos, "nota",
    ))
    if not materiales:
        historia.append(_p("No hay materiales con movimientos asociados al proyecto."
                           if proyecto else "No hay materiales registrados.", estilos, "texto"))
        return
    filas = []
    criticos = []
    for indice, item in enumerate(materiales):
        material = item["material"]
        if item["critico"]:
            criticos.append(indice)
        filas.append([
            f"{material.nombre}\nUnidad: {material.unidad_medida}",
            _numero(item["cantidad_utilizada"]),
            _numero(material.stock_actual),
            _numero(material.stock_minimo),
            f"{item['estado_stock']}\n{material.get_estado_display()}",
        ])
    historia.append(_tabla(["Material / unidad", "Utilizado", "Stock actual", "Stock mínimo", "Estado"],
                           filas, [ANCHO * .32, ANCHO * .15, ANCHO * .15,
                                   ANCHO * .15, ANCHO * .23], estilos, criticos))
    if detalle:
        _seccion(historia, "Materiales críticos y reposición", estilos)
        if not criticos:
            historia.append(_p("No se identificaron materiales con stock en el umbral mínimo o por debajo de él.",
                               estilos, "texto"))
        else:
            filas = []
            for indice in criticos:
                item = materiales[indice]
                material = item["material"]
                recomendacion = (
                    f"Reponer al menos {_numero(item['reposicion'])} {material.unidad_medida} "
                    "para alcanzar el stock mínimo."
                    if item["reposicion"] > 0 else
                    "En el umbral mínimo. Revisar demanda y programar reposición."
                )
                filas.append([material.nombre, item["estado_stock"], recomendacion])
            historia.append(_tabla(["Material", "Situación", "Acción recomendada"], filas,
                                   [ANCHO * .29, ANCHO * .23, ANCHO * .48], estilos))


def _inteligencia(historia, datos, estilos):
    _seccion(historia, "Alertas inteligentes", estilos)
    if datos.get("riesgo"):
        historia.append(_p(f"Nivel de riesgo identificado: {datos['riesgo']}", estilos, "texto"))
    for indice, alerta in enumerate(datos.get("alertas") or ["No se identificaron alertas en el análisis disponible."], 1):
        historia.append(_p(f"{indice:02d}. {alerta}", estilos, "texto"))
    _seccion(historia, "Conclusiones y recomendaciones", estilos)
    for indice, conclusion in enumerate(datos.get("conclusiones") or ["Sin recomendaciones disponibles para este proyecto."], 1):
        historia.append(_p(f"{indice:02d}. {conclusion}", estilos, "texto"))
    if datos.get("nota_ia"):
        historia.append(_p(datos["nota_ia"], estilos, "nota"))


def _general(historia, datos, estilos):
    historia.append(_indicadores([
        ("Gasto vigente acumulado", _dinero(datos["total_gastos"])),
        ("Avance promedio", _porcentaje(datos["avance"])),
        ("Trabajadores asignados", str(datos["trabajadores_count"])),
    ], estilos))
    _informacion(historia, datos, estilos)
    _seccion(historia, "02 / Avance de obra", estilos)
    historia.append(_p("El avance corresponde al promedio simple de las actividades registradas.", estilos, "nota"))
    _actividades(historia, datos, estilos)
    _seccion(historia, "03 / Información financiera", estilos)
    _categorias(historia, datos, estilos)
    historia.append(_p("Importes expresados en soles (PEN). Se excluyen gastos anulados; "
                       "el total incluye los estados registrado y pagado.", estilos, "nota"))
    _seccion(historia, "04 / Recursos del proyecto", estilos)
    historia.append(_p(f"Trabajadores con asignación vigente: {datos['trabajadores_count']}. "
                       f"Registros de asistencia: {datos.get('asistencias_count', 0)}.", estilos, "texto"))
    _materiales(historia, datos, estilos)
    _inteligencia(historia, datos, estilos)


def _financiero(historia, datos, estilos):
    historia.append(_indicadores([
        ("Total de gastos vigentes", _dinero(datos["total_gastos"])),
        ("Gastos registrados", str(len(datos.get("gastos", [])))),
        ("Categorías con gastos", str(len(datos.get("categorias", [])))),
    ], estilos))
    _informacion(historia, datos, estilos)
    _seccion(historia, "02 / Gastos por categoría", estilos)
    _categorias(historia, datos, estilos, grafico=True)
    _seccion(historia, "03 / Detalle de gastos", estilos)
    gastos = datos.get("gastos", [])
    if gastos:
        filas = [[
            _fecha(gasto.fecha),
            f"{gasto.descripcion}\nProveedor: {gasto.proveedor or 'No registrado'}"
            f"\nComprobante: {gasto.comprobante or 'No registrado'}",
            gasto.get_categoria_display(), gasto.get_estado_display(), _dinero(gasto.monto),
        ] for gasto in gastos]
        historia.append(_tabla(["Fecha", "Descripción / comprobante", "Categoría", "Estado", "Importe"],
                               filas, [75, ANCHO - 309, 76, 67, 91], estilos))
    else:
        historia.append(_p("No hay gastos vigentes registrados.", estilos, "texto"))
    historia.append(_p("Importes en soles (PEN). Los gastos anulados no se incluyen. "
                       "Los gastos registrados y pagados forman parte del total; "
                       "este informe no representa un estado de pagos ni una comparación contra presupuesto.",
                       estilos, "nota"))
    _seccion(historia, "04 / Observación del análisis inteligente", estilos)
    historia.append(_p(datos.get("observacion_financiera") or "Sin observación financiera disponible.",
                       estilos, "texto"))
    if datos.get("nota_ia"):
        historia.append(_p(datos["nota_ia"], estilos, "nota"))


def _avance(historia, datos, estilos):
    actividades = datos.get("actividades", [])
    historia.append(_indicadores([
        ("Avance promedio", _porcentaje(datos["avance"])),
        ("Actividades registradas", str(len(actividades))),
        ("Actividades finalizadas", str(sum(a.estado == "finalizado" for a in actividades))),
    ], estilos))
    _informacion(historia, datos, estilos)
    _seccion(historia, "02 / Seguimiento de actividades", estilos)
    historia.append(_p("Avance calculado como el promedio simple de los porcentajes registrados. "
                       "Las fechas de fin de actividad son las programadas.", estilos, "nota"))
    _actividades(historia, datos, estilos, detalle=True)


def _inventario(historia, datos, estilos):
    materiales = datos.get("materiales", [])
    historia.append(_indicadores([
        ("Materiales incluidos", str(len(materiales))),
        ("Materiales críticos", str(sum(item["critico"] for item in materiales))),
        ("Con déficit de stock", str(sum(item["reposicion"] > 0 for item in materiales))),
    ], estilos))
    _informacion(historia, datos, estilos)
    _seccion(historia, "02 / Inventario y consumo" if datos.get("proyecto") else "01 / Inventario y consumo", estilos)
    _materiales(historia, datos, estilos, detalle=True)


def generar_pdf(tipo, datos, *, empresa=None, configuracion=None):
    """Genera un PDF completo y devuelve un buffer abierto listo para FileResponse.

    ``tipo`` debe ser general, financiero, avance o materiales. Salvo el inventario
    general, los reportes requieren un proyecto seleccionado en la capa de datos.
    """
    if tipo not in TITULOS:
        raise ValueError("Tipo de reporte PDF no válido.")
    if tipo != "materiales" and datos.get("proyecto") is None:
        raise ValueError("Este reporte requiere un proyecto.")
    if configuracion is not None and tipo not in configuracion.tipos_habilitados:
        raise ValueError("Este tipo de reporte está deshabilitado en la configuración.")

    estilos = _estilos()
    nombre_empresa = getattr(empresa, "nombre_comercial", "") or "IIC INGENIEROS"
    encabezado = getattr(configuracion, "encabezado", "") or SISTEMA
    pie_pagina = getattr(configuracion, "pie_pagina", "")
    estilo_marca = ParagraphStyle(
        "marca-empresa", parent=estilos["texto"], fontName="IIC-Bold",
        fontSize=12, leading=15, alignment=TA_RIGHT, textColor=AZUL,
    )
    estilo_encabezado = ParagraphStyle(
        "marca-encabezado", parent=estilos["nota"], alignment=TA_RIGHT,
        fontSize=7.7, leading=10,
    )
    buffer = BytesIO()
    documento = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm,
        topMargin=39 * mm, bottomMargin=22 * mm,
        title=TITULOS[tipo], author=nombre_empresa, subject=encabezado,
        pageCompression=1,
    )
    logo = _logo(empresa, configuracion)
    generado = _fecha_generacion(datos["generado_en"])

    def decorar_pagina(canvas, doc):
        canvas.saveState()
        ancho_pagina, alto_pagina = A4
        if logo:
            canvas.drawImage(logo, 18 * mm, alto_pagina - 28 * mm,
                             width=37 * mm, height=19 * mm,
                             preserveAspectRatio=True, anchor="c", mask="auto")
        inicio_marca = 62 * mm if logo else 18 * mm
        ancho_marca = ancho_pagina - 18 * mm - inicio_marca
        bloque_marca = KeepInFrame(ancho_marca, 21 * mm, [
            Paragraph(_texto(nombre_empresa), estilo_marca),
            Paragraph(_texto(encabezado), estilo_encabezado),
        ], mode="shrink", hAlign="RIGHT")
        _, alto_marca = bloque_marca.wrapOn(canvas, ancho_marca, 21 * mm)
        bloque_marca.drawOn(canvas, inicio_marca, alto_pagina - 8 * mm - alto_marca)
        canvas.setStrokeColor(AZUL)
        canvas.setLineWidth(1.2)
        canvas.line(18 * mm, alto_pagina - 32 * mm, ancho_pagina - 18 * mm, alto_pagina - 32 * mm)
        canvas.setStrokeColor(BORDE)
        canvas.setLineWidth(.6)
        canvas.line(18 * mm, 17 * mm, ancho_pagina - 18 * mm, 17 * mm)
        canvas.setFont("IIC", 7)
        canvas.setFillColor(GRIS)
        texto_pie = pie_pagina or nombre_empresa + " · " + generado
        bloque_pie = KeepInFrame(ANCHO - 55, 10 * mm, [
            _p(texto_pie, estilos, "nota"),
        ], mode="shrink")
        bloque_pie.wrapOn(canvas, ANCHO - 55, 10 * mm)
        bloque_pie.drawOn(canvas, 18 * mm, 5 * mm)
        canvas.drawRightString(ancho_pagina - 18 * mm, 12 * mm, f"Página {doc.page}")
        canvas.restoreState()

    proyecto = datos.get("proyecto")
    historia = [
        _p(TITULOS[tipo], estilos, "titulo"),
        _p(proyecto.nombre if proyecto else "Inventario general de la empresa", estilos, "subtitulo"),
        _p("Fecha de generación: " + generado, estilos, "nota"),
        Spacer(1, 9),
    ]
    identidad = []
    for campo, etiqueta in (("razon_social", "Razón social"), ("ruc", "RUC"),
                            ("direccion", "Dirección"), ("telefono", "Teléfono"),
                            ("correo", "Correo")):
        valor = getattr(empresa, campo, "")
        if valor:
            identidad.append(f"{etiqueta}: {valor}")
    if identidad:
        historia.append(_p("\n".join(identidad), estilos, "nota"))
        historia.append(Spacer(1, 7))
    {
        "general": _general,
        "financiero": _financiero,
        "avance": _avance,
        "materiales": _inventario,
    }[tipo](historia, datos, estilos)
    documento.build(historia, onFirstPage=decorar_pagina, onLaterPages=decorar_pagina)
    buffer.seek(0)
    return buffer
