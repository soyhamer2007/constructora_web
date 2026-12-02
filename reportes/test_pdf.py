"""Pruebas del documento final, sin depender de datos ni servicios externos."""

from base64 import a85decode
from datetime import date
from decimal import Decimal
import re
import zlib

from django.test import SimpleTestCase
from django.utils import timezone

from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material
from proyectos.models import Proyecto

from .servicios.pdf import _estilos, _p, generar_pdf


def datos_pdf_ejemplo():
    proyecto = Proyecto(
        nombre="Ampliación de oficinas IIC", descripcion="Obra civil y equipamiento.",
        ubicacion="Lima, Perú", fecha_inicio=date(2026, 1, 15),
        fecha_fin=date(2026, 12, 15), estado="ejecucion",
    )
    actividad = ActividadObra(
        proyecto=proyecto, nombre="Cimentación y estructura", fecha_inicio=date(2026, 1, 15),
        fecha_fin_programada=date(2026, 8, 15), porcentaje_avance=Decimal("62.50"),
        estado="en_proceso", responsable="Ing. Ana Pérez", observaciones="Control de calidad conforme.",
    )
    gasto = Gasto(
        proyecto=proyecto, categoria="materiales", descripcion="Cemento y agregados",
        monto=Decimal("12850.50"), fecha=date(2026, 5, 1), proveedor="Proveedor A & B",
        comprobante="F001-000123", estado="pagado",
    )
    material = Material(nombre="Cemento Portland", unidad_medida="bolsas",
                        stock_actual=Decimal("8"), stock_minimo=Decimal("20"), estado="activo")
    return {
        "proyecto": proyecto, "generado_en": timezone.now(),
        "actividades": [actividad], "avance": Decimal("62.50"), "gastos": [gasto],
        "total_gastos": Decimal("12850.50"),
        "categorias": [{"nombre": "Materiales", "monto": Decimal("12850.50"),
                        "porcentaje": Decimal("100")}],
        "asignaciones": [], "trabajadores_count": 7, "asistencias_count": 83,
        "materiales": [{"material": material, "cantidad_utilizada": Decimal("65"),
                        "critico": True, "reposicion": Decimal("12"), "estado_stock": "Stock bajo"}],
        "alertas": ["Cemento Portland presenta stock bajo."],
        "conclusiones": ["Programar la reposición de materiales críticos."],
        "observacion_financiera": "La mayor concentración del gasto corresponde a materiales.",
        "riesgo": "Medio", "nota_ia": "Análisis basado en registros del proyecto.",
    }


def contenido_pdf(pdf):
    """Lee los flujos de texto generados por ReportLab para comprobar su contenido."""
    contenido = []
    for flujo in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        flujo = flujo.strip()
        try:
            if flujo.endswith(b"~>"):
                flujo = a85decode(flujo, adobe=True)
            descomprimido = zlib.decompress(flujo)
            if b'BT ' in descomprimido:
                contenido.append(descomprimido)
        except (ValueError, zlib.error):
            continue
    return b"\n".join(contenido)


class ReportesPDFTests(SimpleTestCase):
    def test_cuatro_reportes_contienen_datos_y_encabezado(self):
        for tipo in ("general", "financiero", "avance", "materiales"):
            with self.subTest(tipo=tipo):
                resultado = generar_pdf(tipo, datos_pdf_ejemplo())
                self.assertEqual(resultado.tell(), 0)
                pdf = resultado.read()
                self.assertTrue(pdf.startswith(b"%PDF-"))
                self.assertIn(b"%%EOF", pdf[-20:])
                contenido = contenido_pdf(pdf)
                self.assertIn(b"IIC INGENIEROS", contenido)
                self.assertIn(b"oficinas IIC", contenido)
                if tipo in ("general", "financiero"):
                    self.assertIn(b"12,850.50", contenido)
                if tipo in ("general", "avance"):
                    self.assertIn(b"62.50", contenido)
                if tipo in ("general", "materiales"):
                    self.assertIn(b"Cemento Portland", contenido)

    def test_reportes_sin_movimientos_y_inventario_global(self):
        datos = datos_pdf_ejemplo()
        datos.update(actividades=[], gastos=[], categorias=[], materiales=[],
                     avance=Decimal("0"), total_gastos=Decimal("0"), alertas=[], conclusiones=[])
        for tipo in ("general", "financiero", "avance", "materiales"):
            with self.subTest(tipo=tipo):
                self.assertTrue(generar_pdf(tipo, datos).read().startswith(b"%PDF-"))
        globales = {"proyecto": None, "generado_en": timezone.now(), "materiales": []}
        contenido = contenido_pdf(generar_pdf("materiales", globales).read())
        self.assertIn(b"Inventario general de la empresa", contenido)

    def test_tablas_largas_repiten_cabeceras_y_no_pierden_ultima_fila(self):
        datos = datos_pdf_ejemplo()
        datos["gastos"] = [Gasto(
            proyecto=datos["proyecto"], categoria="materiales", descripcion=f"Registro financiero {i:03d}",
            monto=Decimal("100"), fecha=date(2026, 5, 1), estado="registrado",
        ) for i in range(100)]
        pdf = generar_pdf("financiero", datos).read()
        self.assertGreater(len(re.findall(rb"/Type\s*/Page\b", pdf)), 3)
        contenido = contenido_pdf(pdf)
        self.assertIn(b"Registro financiero 000", contenido)
        self.assertIn(b"Registro financiero 099", contenido)
        self.assertGreater(contenido.count(b"Importe"), 2)

    def test_textos_extensos_y_marcado_se_imprimen_sin_interpretarse(self):
        datos = datos_pdf_ejemplo()
        datos["proyecto"].descripcion = "<script>alert('texto');</script> & <b>literal</b>\n" * 200
        datos["proyecto"].descripcion += "FIN_DESCRIPCION_EXTENSA"
        datos["actividades"][0].observaciones = "Observación de obra <control> & calidad.\n" * 200
        datos["actividades"][0].observaciones += "FIN_OBSERVACION_EXTENSA"
        contenido = contenido_pdf(generar_pdf("avance", datos).read())
        self.assertIn(b"FIN_DESCRIPCION_EXTENSA", contenido)
        self.assertIn(b"FIN_OBSERVACION_EXTENSA", contenido)
        # ReportLab puede dividir un mismo texto entre varias instrucciones Tj.
        # La representación del párrafo conserva las etiquetas como texto literal.
        parrafo = _p("<script>texto</script> & <b>literal</b>", _estilos())
        self.assertEqual(parrafo.getPlainText(), "<script>texto</script> & <b>literal</b>")

    def test_tipo_invalido_y_proyecto_requerido(self):
        with self.assertRaises(ValueError):
            generar_pdf("invalido", {})
        with self.assertRaises(ValueError):
            generar_pdf("general", {"proyecto": None})

    def test_celda_financiera_extensa_se_divide_sin_perder_contenido(self):
        datos = datos_pdf_ejemplo()
        datos['gastos'][0].descripcion = ('Cemento, acero y control de recepción. ' * 500) + 'FIN_GASTO_EXTENSO'
        contenido = contenido_pdf(generar_pdf('financiero', datos).read())
        self.assertIn(b'FIN_GASTO_EXTENSO', contenido)
        self.assertGreater(contenido.count(b'Importe'), 2)

    def test_controles_invalidos_y_sustitutos_unicode_no_impiden_descargar(self):
        datos = datos_pdf_ejemplo()
        datos['proyecto'].descripcion = 'Descripción válida\x00\ud800\ufffe\uffff FIN_TEXTO'
        contenido = contenido_pdf(generar_pdf('general', datos).read())
        self.assertIn(b'FIN_TEXTO', contenido)
