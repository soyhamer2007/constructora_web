"""Regresiones de consultas y formatos al separar el motor conversacional."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from asignaciones.models import AsignacionProyecto
from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from proyectos.models import Proyecto
from trabajadores.models import Trabajador

from asistente_ia.servicios.analisis_ejecucion import analizar_ejecucion_proyecto
from asistente_ia.servicios.analisis_financiero import analizar_finanzas_proyecto
from asistente_ia.servicios.alertas_proyecto import generar_alertas_proyecto
from asistente_ia.servicios.consultas import (
    avance_proyecto, buscar_proyecto, estado_proyecto, fecha_fin_proyecto,
    fecha_inicio_proyecto, gasto_por_proyecto, materiales_bajo_stock,
    trabajadores_por_proyecto,
)
from asistente_ia.servicios.evaluacion_proyecto import evaluar_proyecto
from asistente_ia.servicios.informe_proyecto import generar_informe_proyecto
from asistente_ia.servicios.motor_respuestas import INTENCIONES_PROYECTO, generar_respuesta
from asistente_ia.servicios.resumen import resumen_proyecto
from asistente_ia.servicios.riesgo_proyecto import _cargar_modelos_riesgo, obtener_datos_riesgo


class ConsultasPorIdentidadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fecha = date(2026, 1, 1)
        cls.proyecto = Proyecto.objects.create(
            nombre="Colegio", ubicacion="Lima", fecha_inicio=cls.fecha,
        )
        cls.homonimo = Proyecto.objects.create(
            nombre="Colegio", ubicacion="Callao", fecha_inicio=cls.fecha,
        )
        cls.parcial = Proyecto.objects.create(
            nombre="Colegio Norte", ubicacion="Trujillo", fecha_inicio=cls.fecha,
        )
        for proyecto, avance, monto in (
            (cls.proyecto, 20, 100), (cls.homonimo, 80, 200), (cls.parcial, 100, 900),
        ):
            ActividadObra.objects.create(
                proyecto=proyecto, nombre=f"Actividad {proyecto.pk}",
                fecha_inicio=cls.fecha, fecha_fin_programada=date(2026, 12, 31),
                porcentaje_avance=avance,
            )
            Gasto.objects.create(
                proyecto=proyecto, categoria="materiales", descripcion="Compra",
                monto=monto, fecha=cls.fecha,
            )
        trabajador = Trabajador.objects.create(
            dni="12345678", nombres="Ana", apellidos="Pérez", cargo="Ingeniera",
            tipo_trabajador="obra",
        )
        AsignacionProyecto.objects.create(
            proyecto=cls.proyecto, trabajador=trabajador, cargo_en_obra="Residente",
            fecha_inicio=cls.fecha,
        )

    def test_pk_e_instancia_aislan_gastos_y_avances_entre_homonimos(self):
        for referencia in (self.proyecto, self.proyecto.pk):
            with self.subTest(referencia=referencia):
                self.assertEqual(gasto_por_proyecto(referencia)["total"], Decimal("100"))
                self.assertEqual(avance_proyecto(referencia)["avance"], Decimal("20"))
                self.assertEqual(analizar_finanzas_proyecto(referencia)["total"], 100)
                self.assertEqual(analizar_ejecucion_proyecto(referencia)["gasto"], 100)
                self.assertEqual(obtener_datos_riesgo(referencia)["avance"], 20)
                self.assertEqual(resumen_proyecto(referencia)["gastos"], Decimal("100"))
                self.assertEqual(generar_informe_proyecto(referencia)["actividades"], 1)
                self.assertEqual(trabajadores_por_proyecto(referencia)["cantidad"], 1)

    def test_nombre_exacto_tiene_prioridad_sobre_parciales(self):
        unico = Proyecto.objects.create(nombre="Puente", ubicacion="Lima", fecha_inicio=self.fecha)
        Proyecto.objects.create(nombre="Puente vial", ubicacion="Lima", fecha_inicio=self.fecha)
        self.assertEqual(buscar_proyecto("Puente"), unico)
        self.assertEqual(buscar_proyecto("puente"), unico)
        self.assertEqual(buscar_proyecto("Norte"), self.parcial)

    def test_servicios_piden_seleccion_para_homonimos(self):
        servicios = (
            gasto_por_proyecto, avance_proyecto, analizar_finanzas_proyecto,
            analizar_ejecucion_proyecto, obtener_datos_riesgo, resumen_proyecto,
            generar_informe_proyecto, trabajadores_por_proyecto,
            generar_alertas_proyecto, evaluar_proyecto, materiales_bajo_stock,
            estado_proyecto, fecha_inicio_proyecto, fecha_fin_proyecto,
        )
        for servicio in servicios:
            with self.subTest(servicio=servicio.__name__):
                resultado = servicio("Colegio")
                self.assertEqual(resultado["estado"], "seleccion")
                self.assertEqual(len(resultado["opciones"]), 2)

    def test_alertas_solo_incluyen_actividades_del_proyecto_elegido(self):
        resultado = generar_alertas_proyecto(self.proyecto.pk)
        self.assertEqual(resultado["proyecto"], "Colegio")
        self.assertTrue(any(f"Actividad {self.proyecto.pk}" in alerta for alerta in resultado["alertas"]))
        self.assertFalse(any(f"Actividad {self.homonimo.pk}" in alerta for alerta in resultado["alertas"]))

    def test_materiales_filtra_asociaciones_sin_duplicar_stock_de_almacen(self):
        asociado = Material.objects.create(nombre="Cemento", unidad_medida="bolsa", stock_actual=2, stock_minimo=5)
        Material.objects.create(nombre="Acero", unidad_medida="barra", stock_actual=1, stock_minimo=3)
        for cantidad in (1, 2):
            MovimientoMaterial.objects.create(
                proyecto=self.proyecto, material=asociado, tipo="salida",
                cantidad=cantidad, fecha=self.fecha,
            )
        resultado = materiales_bajo_stock(self.proyecto.pk)
        self.assertEqual(len(resultado["materiales"]), 1)
        self.assertEqual(resultado["materiales"][0]["stock"], Decimal("2"))
        self.assertEqual(resultado["ambito"], "stock_almacen_materiales_asociados")
        self.assertEqual(len(materiales_bajo_stock()["materiales"]), 2)
        self.assertEqual(materiales_bajo_stock(self.homonimo)["materiales"], [])
        self.assertEqual(generar_informe_proyecto(self.proyecto)["materiales_bajo_stock"], 1)
        self.assertEqual(generar_informe_proyecto(self.homonimo)["materiales_bajo_stock"], 0)
        self.assertIn("stock bajo de almacén", generar_respuesta("materiales_bajo_stock", self.proyecto)["respuesta"])

    def test_todas_las_intenciones_conservan_respuesta_de_texto(self):
        with patch("asistente_ia.servicios.motor_respuestas.predecir_riesgo", return_value="bajo"), patch(
            "asistente_ia.servicios.evaluacion_proyecto.predecir_riesgo", return_value="bajo"
        ):
            for intencion in INTENCIONES_PROYECTO:
                with self.subTest(intencion=intencion):
                    resultado = generar_respuesta(intencion, self.proyecto)
                    self.assertEqual(set(resultado), {"respuesta"})
                    self.assertIsInstance(resultado["respuesta"], str)
                    self.assertIn("Colegio", resultado["respuesta"])

    def test_formato_avance_y_finanzas_simple_conservado(self):
        self.assertEqual(
            generar_respuesta("avance_proyecto", self.proyecto),
            {"respuesta": "El proyecto Colegio tiene un avance actual de 20%."},
        )
        self.assertEqual(
            generar_respuesta("analisis_financiero_proyecto", self.proyecto, "¿Cuánto dinero se gastó?"),
            {"respuesta": "El proyecto Colegio tiene un gasto acumulado de S/ 100.00."},
        )
        self.assertIn("Distribución de gastos:", generar_respuesta("analisis_financiero_proyecto", self.proyecto)["respuesta"])

    def test_informe_asigna_resultado_y_evaluacion_sin_actividades_no_falla(self):
        vacio = Proyecto.objects.create(nombre="Hotel", ubicacion="Lima", fecha_inicio=self.fecha)
        informe = generar_respuesta("informe_general_proyecto", vacio)["respuesta"]
        self.assertIn("Informe general del proyecto Hotel", informe)
        self.assertIn("Actividades registradas: 0", informe)
        with patch("asistente_ia.servicios.evaluacion_proyecto.predecir_riesgo", return_value="alto"):
            evaluacion = generar_respuesta("evaluacion_general_proyecto", vacio)["respuesta"]
        self.assertIn("No existen actividades registradas", evaluacion)

    def test_modelo_ausente_devuelve_mensaje_controlado(self):
        with patch("asistente_ia.servicios.riesgo_proyecto._cargar_modelos_riesgo", side_effect=FileNotFoundError):
            respuesta = generar_respuesta("riesgo_proyecto", self.proyecto)
        self.assertIn("modelo de riesgo no está disponible", respuesta["respuesta"])


class MotorGeneralTests(SimpleTestCase):
    def test_generales_no_requieren_proyecto_ni_base_de_datos(self):
        for intencion in ("saludo", "capacidades_asistente", "identidad_asistente", "ayuda_asistente"):
            with self.subTest(intencion=intencion):
                self.assertNotIn("Todavía", generar_respuesta(intencion)["respuesta"])

    def test_intencion_desconocida_y_proyecto_ausente_no_consultan_datos(self):
        self.assertIn("No encontré información suficiente", generar_respuesta("desconocida")["respuesta"])
        self.assertIn("Seleccione el proyecto", generar_respuesta("avance_proyecto")["respuesta"])

    def test_modelos_riesgo_se_cargan_una_vez_con_ruta_absoluta(self):
        _cargar_modelos_riesgo.cache_clear()
        self.addCleanup(_cargar_modelos_riesgo.cache_clear)
        with patch("joblib.load", side_effect=[object(), object()]) as cargar:
            primera = _cargar_modelos_riesgo()
            self.assertIs(_cargar_modelos_riesgo(), primera)
        self.assertEqual(cargar.call_count, 2)
        for llamada in cargar.call_args_list:
            self.assertTrue(Path(llamada.args[0]).is_absolute())
