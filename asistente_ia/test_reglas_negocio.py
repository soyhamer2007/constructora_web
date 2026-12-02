"""Regresiones de la frontera de datos y del razonamiento empresarial."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from proyectos.models import Proyecto

from asistente_ia.servicios.consultas import (
    buscar_proyecto, catalogo_proyectos, nombres_proyectos,
    obtener_avance_proyecto, obtener_datos_evaluacion, obtener_estado_proyecto,
    obtener_gastos_proyecto, obtener_materiales_bajo_stock, obtener_proyecto_por_id,
    obtener_riesgos_proyecto, obtener_trabajadores_proyecto, ubicacion_proyecto,
)
from asistente_ia.servicios.reglas_negocio import evaluar_estado_proyecto


class ReglasNegocioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = date(2026, 10, 12)
        cls.proyecto = Proyecto.objects.create(
            nombre="Construcción de un colegio", ubicacion="Lima",
            fecha_inicio=date(2026, 1, 1), fecha_fin=date(2026, 12, 31),
            estado="ejecucion",
        )
        cls.otro = Proyecto.objects.create(
            nombre="Construcción de un colegio", ubicacion="Callao",
            fecha_inicio=date(2026, 1, 1), estado="ejecucion",
        )
        cls.actividad = ActividadObra.objects.create(
            proyecto=cls.proyecto, nombre="Estructuras", fecha_inicio=date(2026, 1, 1),
            fecha_fin_programada=date(2026, 11, 30), porcentaje_avance=90,
            estado="en_proceso", responsable="Ingeniera residente",
        )
        Gasto.objects.create(
            proyecto=cls.proyecto, categoria="materiales", monto=500,
            descripcion="Acero", fecha=date(2026, 10, 1),
        )
        Gasto.objects.create(
            proyecto=cls.otro, categoria="materiales", monto=2000,
            descripcion="Compra en otra obra", fecha=date(2026, 10, 1),
        )

    def setUp(self):
        parche = patch("asistente_ia.servicios.consultas.timezone.localdate", return_value=self.hoy)
        parche.start()
        self.addCleanup(parche.stop)

    def test_evaluacion_combina_estado_avance_gasto_y_alertas_sin_ml(self):
        with patch("asistente_ia.servicios.riesgo_proyecto.predecir_riesgo") as predecir:
            resultado = evaluar_estado_proyecto(self.proyecto)
        predecir.assert_not_called()
        self.assertEqual(resultado["estado_proyecto"], "En ejecución")
        self.assertEqual(resultado["avance"], Decimal("90"))
        self.assertEqual(resultado["gasto"], Decimal("500"))
        self.assertEqual(resultado["alertas"], [])
        self.assertEqual(resultado["riesgo"], "Bajo")
        self.assertEqual(resultado["metodo_riesgo"], "reglas_operativas")

    def test_ausencia_actividades_no_se_confunde_con_cero_ni_ausencia_riesgos(self):
        resultado = evaluar_estado_proyecto(self.otro)
        self.assertIsNone(resultado["avance"])
        self.assertEqual(resultado["riesgo"], "No evaluable")
        self.assertTrue(any("No existen actividades" in alerta for alerta in resultado["alertas"]))
        self.assertFalse(any("No se identificaron alertas" in texto for texto in resultado["conclusiones"]))

    def test_avance_cero_es_un_valor_real(self):
        self.actividad.porcentaje_avance = 0
        self.actividad.save(update_fields=["porcentaje_avance"])
        resultado = evaluar_estado_proyecto(self.proyecto)
        self.assertEqual(resultado["avance"], Decimal("0"))
        self.assertEqual(resultado["actividades"], 1)
        self.assertNotEqual(resultado["riesgo"], "No evaluable")

    def test_detecta_actividad_vencida_aunque_no_este_marcada_retrasada(self):
        self.actividad.fecha_fin_programada = date(2026, 10, 11)
        self.actividad.save(update_fields=["fecha_fin_programada"])
        resultado = evaluar_estado_proyecto(self.proyecto)
        self.assertEqual(resultado["vencidas"], 1)
        self.assertEqual(resultado["retrasadas"], 0)
        self.assertEqual(resultado["riesgo"], "Alto")
        self.assertTrue(any("fecha programada vencida" in alerta for alerta in resultado["alertas_criticas"]))

    def test_actividad_finalizada_no_genera_aviso_de_vencimiento(self):
        self.actividad.estado = "finalizado"
        self.actividad.porcentaje_avance = 100
        self.actividad.fecha_fin_programada = date(2026, 1, 20)
        self.actividad.save()
        resultado = evaluar_estado_proyecto(self.proyecto)
        self.assertEqual(resultado["vencidas"], 0)
        self.assertFalse(resultado["alertas_criticas"])

    def test_responsables_y_plazo_proximo_producen_alertas_operativas(self):
        self.actividad.responsable = ""
        self.actividad.fecha_fin_programada = date(2026, 10, 15)
        self.actividad.save()
        resultado = evaluar_estado_proyecto(self.proyecto)
        self.assertEqual(resultado["proximas_vencer"], 1)
        self.assertEqual(resultado["sin_responsable"], 1)
        self.assertEqual(resultado["riesgo"], "Medio")

    def test_fecha_vencida_del_proyecto_activo_es_una_alerta(self):
        self.proyecto.fecha_fin = date(2026, 10, 11)
        self.proyecto.save(update_fields=["fecha_fin"])
        resultado = evaluar_estado_proyecto(self.proyecto)
        self.assertEqual(resultado["riesgo"], "Alto")
        self.assertTrue(any("su estado sigue activo" in alerta for alerta in resultado["alertas"]))

    def test_proyecto_finalizado_con_avance_incompleto_avisa_incoherencia(self):
        self.proyecto.estado = "finalizado"
        self.proyecto.save(update_fields=["estado"])
        resultado = evaluar_estado_proyecto(self.proyecto)
        self.assertTrue(any("figura finalizado" in alerta for alerta in resultado["alertas"]))

    def test_alertas_stock_solo_cuentan_materiales_asociados_sin_duplicar(self):
        material = Material.objects.create(
            nombre="Cemento", unidad_medida="bolsa", stock_actual=2, stock_minimo=3,
        )
        Material.objects.create(nombre="Otro", unidad_medida="unidad", stock_actual=0, stock_minimo=3)
        for cantidad in (1, 2):
            MovimientoMaterial.objects.create(
                proyecto=self.proyecto, material=material, tipo="salida",
                cantidad=cantidad, fecha=self.hoy,
            )
        self.assertEqual(evaluar_estado_proyecto(self.proyecto)["materiales_bajo_stock"], 1)
        self.assertEqual(evaluar_estado_proyecto(self.otro)["materiales_bajo_stock"], 0)

    def test_no_inventa_sobrecostos_al_aumentar_gasto(self):
        Gasto.objects.filter(proyecto=self.proyecto).update(monto=1000000)
        resultado = evaluar_estado_proyecto(self.proyecto)
        self.assertEqual(resultado["riesgo"], "Bajo")
        self.assertEqual(resultado["alertas"], [])
        self.assertTrue(any("No hay un presupuesto" in texto for texto in resultado["limitaciones"]))

    def test_evaluacion_agrupa_datos_en_consultas_constantes(self):
        with self.assertNumQueries(3):
            resultado = obtener_datos_evaluacion(self.proyecto)
        self.assertEqual(resultado["actividades"], 1)

    def test_servicios_nuevos_preservan_ambiguedad_de_nombres(self):
        for servicio in (
            obtener_avance_proyecto, obtener_gastos_proyecto, obtener_estado_proyecto,
            obtener_materiales_bajo_stock, obtener_trabajadores_proyecto,
            obtener_riesgos_proyecto, ubicacion_proyecto, evaluar_estado_proyecto,
        ):
            with self.subTest(servicio=servicio.__name__):
                self.assertEqual(servicio(self.proyecto.nombre)["estado"], "seleccion")

    def test_servicios_respetan_catalogo_restringido_incluso_con_instancia(self):
        scope = Proyecto.objects.filter(pk=self.proyecto.pk)
        for servicio in (
            obtener_avance_proyecto, obtener_gastos_proyecto, obtener_estado_proyecto,
            obtener_materiales_bajo_stock, obtener_trabajadores_proyecto,
            obtener_riesgos_proyecto, ubicacion_proyecto, evaluar_estado_proyecto,
        ):
            for referencia in (self.otro.pk, self.otro):
                with self.subTest(servicio=servicio.__name__, referencia=referencia):
                    self.assertEqual(servicio(referencia, proyectos=scope)["estado"], "error")
        self.assertEqual(obtener_gastos_proyecto(self.proyecto.nombre, proyectos=scope)["total"], 500)

    def test_helpers_no_amplian_catalogo_ni_revelan_homonimos(self):
        scope = Proyecto.objects.filter(pk=self.proyecto.pk)
        self.assertIs(catalogo_proyectos(scope), scope)
        self.assertIsNone(obtener_proyecto_por_id(self.otro.pk, proyectos=scope))
        self.assertEqual(nombres_proyectos([self.otro.pk], proyectos=scope), [])
        self.assertEqual(buscar_proyecto(self.proyecto.nombre, proyectos=scope), self.proyecto)
        self.assertEqual(ubicacion_proyecto(self.proyecto.pk)["ubicacion"], "Lima")

    def test_gastos_filtran_fecha_inclusiva_y_categoria_sin_perder_scope(self):
        for fecha, categoria, monto in (
            (date(2026, 9, 30), "materiales", 50),
            (date(2026, 10, 31), "materiales", 100),
            (date(2026, 11, 1), "materiales", 400),
            (date(2026, 10, 5), "transporte", 300),
        ):
            Gasto.objects.create(
                proyecto=self.proyecto, categoria=categoria, monto=monto,
                descripcion="Compra", fecha=fecha,
            )
        resultado = obtener_gastos_proyecto(self.proyecto, filtros={
            "fecha_desde": "2026-10-01", "fecha_hasta": "2026-10-31", "categoria": "materiales",
        })
        self.assertEqual(resultado["total"], Decimal("600"))
        self.assertEqual(obtener_gastos_proyecto(self.proyecto)["total"], Decimal("1350"))

    def test_filtros_de_gasto_invalidos_producen_error_controlado(self):
        for filtros in (
            {"fecha_desde": "2026-02-31"},
            {"fecha_desde": "2026-10-31", "fecha_hasta": "2026-10-01"},
            {"categoria": "categoria_inexistente"},
            {"categoria": ["materiales"]},
            {"categorias": "materiales"},
            {"categorias": []},
            {"categorias": ["materiales", "inexistente"]},
            {"categorias": ["materiales", None]},
            {"categoria": "materiales", "categorias": ["transporte"]},
            "2026-10-12",
        ):
            with self.subTest(filtros=filtros):
                self.assertEqual(obtener_gastos_proyecto(self.proyecto, filtros=filtros)["estado"], "error")

    def test_gastos_filtran_varias_categorias_y_fecha_con_total_exacto(self):
        for categoria, monto, fecha in (
            ("transporte", 300, date(2026, 10, 10)),
            ("seguridad", 900, date(2026, 10, 10)),
            ("materiales", 150, date(2026, 9, 15)),
        ):
            Gasto.objects.create(
                proyecto=self.proyecto, categoria=categoria, monto=monto,
                fecha=fecha, descripcion="Compra",
            )
        resultado = obtener_gastos_proyecto(self.proyecto, filtros={
            "categorias": ["materiales", "transporte"],
            "fecha_desde": "2026-10-01", "fecha_hasta": "2026-10-31",
        })
        self.assertEqual(resultado["total"], Decimal("800.00"))
        self.assertEqual(obtener_gastos_proyecto(self.proyecto, filtros={
            "categoria": "materiales",
        })["total"], Decimal("650.00"))

    def test_stock_global_con_scope_vacio_no_expone_materiales(self):
        Material.objects.create(nombre="Restringido", unidad_medida="bolsa", stock_actual=0, stock_minimo=3)
        self.assertEqual(obtener_materiales_bajo_stock(proyectos=Proyecto.objects.none())["materiales"], [])
