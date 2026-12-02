"""Pruebas de aislamiento y coherencia de los datos publicados en reportes."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from asignaciones.models import AsignacionProyecto
from asistencias.models import Asistencia
from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from proyectos.models import Proyecto
from trabajadores.models import Trabajador

from .servicios.datos import obtener_datos_materiales, obtener_datos_proyecto
from .servicios.inteligencia import obtener_analisis_inteligente
from .servicios.fechas import instante_reporte


class DatosReportesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = instante_reporte().date()
        cls.proyecto = Proyecto.objects.create(
            nombre="Obra homónima", ubicacion="Lima",
            fecha_inicio=cls.hoy - timedelta(days=20),
        )
        cls.otro_proyecto = Proyecto.objects.create(
            nombre="Obra homónima", ubicacion="Arequipa", fecha_inicio=cls.hoy,
        )

    def setUp(self):
        predictor = patch(
            "reportes.servicios.inteligencia._predecir_riesgo", return_value="alto",
        )
        self.predictor = predictor.start()
        self.addCleanup(predictor.stop)

    def actividad(self, **cambios):
        return ActividadObra.objects.create(**{
            "proyecto": self.proyecto,
            "nombre": "Actividad propia",
            "fecha_inicio": self.hoy,
            "fecha_fin_programada": self.hoy + timedelta(days=10),
            "porcentaje_avance": Decimal("25"),
            "responsable": "Responsable asignado",
            **cambios,
        })

    def gasto(self, **cambios):
        return Gasto.objects.create(**{
            "proyecto": self.proyecto, "categoria": "materiales",
            "descripcion": "Gasto vigente", "monto": Decimal("100.00"),
            "fecha": self.hoy, "estado": "registrado", **cambios,
        })

    def trabajador(self, numero=1):
        return Trabajador.objects.create(
            dni=f"{numero:08d}", nombres="Trabajador", apellidos=str(numero),
            tipo_trabajador="obra", cargo="Operario",
        )

    def material(self, **cambios):
        return Material.objects.create(**{
            "nombre": "Cemento", "unidad_medida": "bolsa",
            "stock_actual": Decimal("3.00"), "stock_minimo": Decimal("5.00"),
            **cambios,
        })

    def movimiento(self, material, **cambios):
        return MovimientoMaterial.objects.create(**{
            "material": material, "proyecto": self.proyecto, "tipo": "salida",
            "cantidad": Decimal("2.00"), "fecha": self.hoy, **cambios,
        })

    def test_proyectos_homonimos_no_comparten_datos_ni_alertas(self):
        actividad = self.actividad(porcentaje_avance=Decimal("30"))
        self.actividad(
            proyecto=self.otro_proyecto, nombre="ACTIVIDAD AJENA",
            porcentaje_avance=Decimal("90"), responsable="",
        )
        gasto = self.gasto(monto=Decimal("50.00"))
        self.gasto(proyecto=self.otro_proyecto, monto=Decimal("900.00"))
        trabajador = self.trabajador()
        Asistencia.objects.create(
            proyecto=self.proyecto, trabajador=trabajador, tipo="entrada",
        )
        Asistencia.objects.create(
            proyecto=self.otro_proyecto, trabajador=trabajador, tipo="entrada",
        )

        datos = obtener_datos_proyecto(self.proyecto)

        self.assertEqual(datos["actividades"], [actividad])
        self.assertEqual(datos["gastos"], [gasto])
        self.assertEqual(datos["avance"], Decimal("30"))
        self.assertEqual(datos["total_gastos"], Decimal("50.00"))
        self.assertEqual(datos["asistencias_count"], 1)
        self.assertFalse(any("ACTIVIDAD AJENA" in alerta for alerta in datos["alertas"]))

    def test_total_y_distribucion_excluyen_anulados_y_preservan_decimales(self):
        self.gasto(monto=Decimal("100.10"))
        self.gasto(monto=Decimal("49.90"), estado="pagado")
        self.gasto(monto=Decimal("50.00"), categoria="transporte")
        self.gasto(monto=Decimal("9999.99"), categoria="equipos", estado="anulado")

        datos = obtener_datos_proyecto(self.proyecto)

        self.assertEqual(datos["total_gastos"], Decimal("200.00"))
        self.assertIsInstance(datos["total_gastos"], Decimal)
        self.assertEqual(len(datos["gastos"]), 3)
        self.assertEqual(datos["categorias"], [
            {"nombre": "Materiales", "monto": Decimal("150.00"), "porcentaje": Decimal("75.00")},
            {"nombre": "Transporte", "monto": Decimal("50.00"), "porcentaje": Decimal("25.00")},
        ])
        self.assertIn("Materiales", datos["observacion_financiera"])
        self.assertIn("75.00%", datos["observacion_financiera"])

    def test_asignaciones_respetan_estado_fechas_y_limites_inclusivos(self):
        casos = [
            {"fecha_inicio": self.hoy},
            {"fecha_inicio": self.hoy - timedelta(days=1), "fecha_fin": self.hoy},
            {"fecha_inicio": self.hoy + timedelta(days=1)},
            {"fecha_inicio": self.hoy - timedelta(days=2), "fecha_fin": self.hoy - timedelta(days=1)},
            {"fecha_inicio": self.hoy, "fecha_fin": self.hoy, "estado": "finalizado"},
            {"fecha_inicio": self.hoy, "proyecto": self.otro_proyecto},
        ]
        asignaciones = []
        for numero, cambios in enumerate(casos, start=1):
            asignaciones.append(AsignacionProyecto.objects.create(**{
                "proyecto": self.proyecto, "trabajador": self.trabajador(numero),
                "cargo_en_obra": "Operario", "estado": "activo", **cambios,
            }))

        datos = obtener_datos_proyecto(self.proyecto)

        self.assertEqual(datos["trabajadores_count"], 2)
        self.assertCountEqual(datos["asignaciones"], asignaciones[:2])
        with self.assertNumQueries(0):
            nombres = [str(asignacion.trabajador) for asignacion in datos["asignaciones"]]
        self.assertEqual(len(nombres), 2)

    def test_materiales_suman_solo_salidas_propias_y_muestran_stock_global(self):
        material = self.material()
        self.movimiento(material, cantidad=Decimal("2.25"))
        self.movimiento(material, cantidad=Decimal("1.75"))
        self.movimiento(material, proyecto=self.otro_proyecto, cantidad=Decimal("100"))
        self.movimiento(material, tipo="entrada", cantidad=Decimal("200"))
        self.movimiento(material, proyecto=None, cantidad=Decimal("300"))
        solo_entrada = self.material(nombre="Material sin consumo")
        self.movimiento(solo_entrada, tipo="entrada")

        datos = obtener_datos_materiales(self.proyecto)

        self.assertEqual(datos["stock_count"], 1)
        self.assertEqual(datos["criticos_count"], 1)
        fila = datos["materiales"][0]
        self.assertEqual(fila["material"].pk, material.pk)
        self.assertEqual(fila["cantidad_utilizada"], Decimal("4.00"))
        self.assertEqual(fila["material"].stock_actual, Decimal("3.00"))
        self.assertEqual(fila["reposicion"], Decimal("2.00"))
        material.refresh_from_db()
        self.assertEqual(material.stock_actual, Decimal("3.00"))

    def test_inventario_global_incluye_minimo_cero_e_inactivos_sin_movimientos(self):
        minimo = self.material(nombre="En límite", stock_actual=Decimal("5"))
        agotado = self.material(nombre="Agotado", stock_actual=Decimal("0"))
        inactivo = self.material(nombre="Inactivo", estado="inactivo")
        disponible = self.material(nombre="Disponible", stock_actual=Decimal("12"))

        datos = obtener_datos_materiales()
        filas = {fila["material"].pk: fila for fila in datos["materiales"]}

        self.assertIsNone(datos["proyecto"])
        self.assertEqual(datos["stock_count"], 4)
        self.assertEqual(datos["criticos_count"], 3)
        self.assertTrue(filas[minimo.pk]["critico"])
        self.assertEqual(filas[minimo.pk]["estado_stock"], "En stock mínimo")
        self.assertEqual(filas[minimo.pk]["reposicion"], Decimal("0"))
        self.assertEqual(filas[agotado.pk]["estado_stock"], "Sin stock")
        self.assertEqual(filas[agotado.pk]["reposicion"], Decimal("5"))
        self.assertEqual(filas[inactivo.pk]["material"].estado, "inactivo")
        self.assertFalse(filas[disponible.pk]["critico"])
        self.assertTrue(all(fila["cantidad_utilizada"] == 0 for fila in filas.values()))

    def test_proyecto_vacio_es_descargable_sin_inventar_riesgo(self):
        datos = obtener_datos_proyecto(self.proyecto)

        self.assertEqual(datos["avance"], Decimal("0"))
        self.assertEqual(datos["total_gastos"], Decimal("0"))
        self.assertEqual(datos["materiales"], [])
        self.assertEqual(datos["categorias"], [])
        self.assertEqual(datos["trabajadores_count"], 0)
        self.assertEqual(datos["alertas"], [])
        self.assertIsNone(datos["riesgo"])
        self.assertTrue(any("Registrar actividades" in texto for texto in datos["conclusiones"]))
        self.assertTrue(timezone.is_aware(datos["generado_en"]))
        self.predictor.assert_not_called()

    def test_predictor_recibe_metricas_exactas_y_reutiliza_el_explicador(self):
        self.actividad(porcentaje_avance=Decimal("20"), estado="retrasado")
        self.actividad(porcentaje_avance=Decimal("40"))
        self.gasto(monto=Decimal("100"))
        self.gasto(monto=Decimal("900"), estado="anulado")

        datos = obtener_datos_proyecto(self.proyecto)

        self.predictor.assert_called_once_with({
            "estado": "ok", "proyecto": self.proyecto.nombre,
            "avance": 30.0, "retrasos": 1, "gasto": 100.0, "dias": 20,
        })
        self.assertEqual(datos["riesgo"], "ALTO")
        self.assertIn("Revisar el cronograma de actividades.", datos["conclusiones"])
        self.assertIn("modelo predictivo existente", datos["nota_ia"])

    def test_fallos_del_modelo_se_registran_y_conservan_el_reporte_operativo(self):
        self.actividad(responsable="")
        self.gasto()
        datos = obtener_datos_proyecto(self.proyecto)

        for error in (FileNotFoundError("modelo ausente"), ImportError("dependencia ausente"), ValueError("modelo incompatible")):
            with self.subTest(error=type(error).__name__):
                self.predictor.side_effect = error
                with self.assertLogs("reportes.servicios.inteligencia", level="ERROR") as registros:
                    with self.assertNumQueries(0):
                        analisis = obtener_analisis_inteligente(datos)
                self.assertIsNone(analisis["riesgo"])
                self.assertIn("no disponible", analisis["nota_ia"])
                self.assertTrue(analisis["alertas"])
                self.assertTrue(analisis["conclusiones"])
                self.assertIn("Materiales", analisis["observacion_financiera"])
                self.assertIn(str(self.proyecto.pk), registros.output[0])

    def test_alertas_detectan_plazos_stock_y_deduplican_recomendaciones(self):
        self.actividad(nombre="Sin responsable A", responsable="")
        self.actividad(nombre="Sin responsable B", responsable=" ")
        self.actividad(nombre="Próxima", fecha_fin_programada=self.hoy + timedelta(days=2))
        self.actividad(nombre="Vencida", fecha_fin_programada=self.hoy - timedelta(days=1))
        self.actividad(
            nombre="Terminada", estado="finalizado", porcentaje_avance=Decimal("100"),
            fecha_fin_programada=self.hoy - timedelta(days=1),
        )
        self.movimiento(self.material())

        datos = obtener_datos_proyecto(self.proyecto)

        self.assertTrue(any("Próxima" in alerta and "próxima" in alerta for alerta in datos["alertas"]))
        self.assertTrue(any("Vencida" in alerta and "retraso" in alerta for alerta in datos["alertas"]))
        self.assertFalse(any("Terminada" in alerta for alerta in datos["alertas"]))
        self.assertTrue(any("inventario global" in alerta for alerta in datos["alertas"]))
        self.assertEqual(len(datos["conclusiones"]), len(set(datos["conclusiones"])))

    def test_total_cero_no_produce_division_por_cero_ni_porcentajes_engañosos(self):
        self.gasto(monto=Decimal("0"))

        datos = obtener_datos_proyecto(self.proyecto)

        self.assertEqual(datos["total_gastos"], Decimal("0"))
        self.assertEqual(datos["categorias"][0]["porcentaje"], Decimal("0"))
        self.assertIn("no se calcula", datos["observacion_financiera"])
