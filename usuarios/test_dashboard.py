from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from avance_obra.models import ActividadObra, IncidenciaObra
from gastos.models import Gasto
from materiales.models import Material
from proyectos.models import Proyecto
from usuarios.models import PerfilUsuario
from .dashboard import construir_dashboard
from usuarios.testing import crear_perfil_aprobado


class DashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user("direccion")
        crear_perfil_aprobado(usuario=cls.usuario, rol="gerente")
        cls.hoy = timezone.localdate()
        cls.proyecto = Proyecto.objects.create(
            nombre="Obra homónima", ubicacion="Lima", fecha_inicio=cls.hoy,
            estado="ejecucion", presupuesto_aprobado=Decimal("1000"),
        )
        cls.otro = Proyecto.objects.create(
            nombre="Obra homónima", ubicacion="Cusco", fecha_inicio=cls.hoy, estado="finalizado",
        )
        for avance in [20, 80]:
            ActividadObra.objects.create(proyecto=cls.proyecto, nombre=f"Etapa {avance}",
                fecha_inicio=cls.hoy - timedelta(days=10), fecha_fin_programada=cls.hoy - timedelta(days=1),
                porcentaje_avance=avance, estado="en_proceso")
        for i in range(12):
            Gasto.objects.create(proyecto=cls.proyecto, categoria="materiales",
                descripcion=f"Registro {i}", monto=10, fecha=cls.hoy)
        Gasto.objects.create(proyecto=cls.proyecto, categoria="otros", descripcion="Anulado",
            monto=500, fecha=cls.hoy, estado="anulado")

    def test_agrega_todas_las_actividades_y_gastos_sin_multiplicarlos(self):
        datos = construir_dashboard(self.usuario, {})
        self.assertEqual(datos["proyectos_activos"], 1)
        self.assertEqual(datos["monto_total_gastos"], Decimal("120"))
        self.assertEqual(datos["saldo_presupuestario"], Decimal("880"))
        self.assertEqual(datos["dashboard_chart_data"]["avance_proyecto_valores"], [50.0])
        self.assertEqual(datos["proyectos_vencidos"], 1)
        self.assertEqual(datos["obras_retrasadas"], 2)
        self.assertEqual(sum(datos["dashboard_chart_data"]["gastos_montos"]), 120)
        self.assertEqual(datos["proyectos_sin_presupuesto"], 1)

    def test_filtra_por_id_y_no_por_nombre(self):
        datos = construir_dashboard(self.usuario, {"proyecto": self.otro.pk})
        self.assertEqual(datos["total_proyectos"], 1)
        self.assertIsNone(datos["monto_total_gastos"])
        self.assertIsNone(datos["presupuesto_total"])
        self.assertEqual(datos["dashboard_chart_data"]["avance_proyecto_valores"], [])

    def test_periodo_no_recorta_gasto_de_comparacion_presupuestaria(self):
        Gasto.objects.create(proyecto=self.proyecto, categoria="otros", descripcion="Anterior",
            monto=50, fecha=self.hoy - timedelta(days=5))
        datos = construir_dashboard(self.usuario, {"desde": self.hoy.isoformat()})
        self.assertEqual(datos["monto_total_gastos"], 120)
        self.assertEqual(datos["gasto_acumulado_presupuestado"], 170)

    def test_fechas_invalidas_no_exponen_todos_los_datos(self):
        datos = construir_dashboard(self.usuario, {"desde": "incorrecto"})
        self.assertFalse(datos["filtro_valido"])
        self.assertEqual(datos["total_proyectos"], 0)
        self.assertIsNone(datos["monto_total_gastos"])

    def test_supervisor_no_recibe_finanzas_en_html_ni_json(self):
        self.usuario.perfil.rol = "supervisor"
        self.usuario.perfil.save()
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse("dashboard"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotIn("monto_total_gastos", respuesta.context)
        self.assertNotContains(respuesta, "presupuesto_valores")
        self.assertNotContains(respuesta, "Control presupuestario")

    def test_dashboard_principal_no_muestra_formulario_ni_panel_presupuestario(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse("dashboard"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotContains(respuesta, "Aplicar filtros")
        self.assertNotContains(respuesta, "Control presupuestario")

    def test_dashboard_sin_botones_de_accion_conserva_chatbot(self):
        self.client.force_login(self.usuario)
        for rol in ("gerente", "rrhh"):
            self.usuario.perfil.rol = rol
            self.usuario.perfil.save()
            respuesta = self.client.get(reverse("dashboard"))
            self.assertEqual(respuesta.status_code, 200)
            for elemento in ("dash-heading-actions", "dash-kpi-link", 'id="dashboard-print"', reverse("nuevo_proyecto")):
                self.assertNotContains(respuesta, elemento)
            self.assertContains(respuesta, 'id="boton-ia"')

    def test_presupuesto_cero_no_divide_por_cero(self):
        self.proyecto.presupuesto_aprobado = 0
        self.proyecto.save()
        datos = construir_dashboard(self.usuario, {})
        self.assertIsNone(datos["desviacion_porcentual"])
        self.assertEqual(datos["saldo_presupuestario"], -120)

    def test_dashboard_vacio_renderiza(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse("dashboard"), {"proyecto": self.otro.pk})
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Sin información registrada")

    def test_proyectos_del_mismo_estado_se_cuentan_sin_sobrescribirse(self):
        for nombre in ["Obra A", "Obra B"]:
            Proyecto.objects.create(nombre=nombre, ubicacion="Lima", fecha_inicio=self.hoy, estado="ejecucion")
        datos = construir_dashboard(self.usuario, {})
        self.assertEqual(datos["proyectos_activos"], 3)
        self.assertEqual(datos["total_proyectos"], 4)
        self.assertEqual(sum(datos["dashboard_chart_data"]["proyectos"]), 4)

    def test_meses_sin_registros_son_huecos_y_no_ceros(self):
        Gasto.objects.all().delete()
        for fecha, monto in [(date(2025, 1, 3), 15), (date(2025, 3, 3), 25)]:
            Gasto.objects.create(proyecto=self.proyecto, categoria="otros", monto=monto, fecha=fecha, descripcion="Gasto")
        datos = construir_dashboard(self.usuario, {"desde": "2025-01-01", "hasta": "2025-03-31"})
        self.assertEqual(datos["dashboard_chart_data"]["gastos_meses"], ["2025-01", "2025-02", "2025-03"])
        self.assertEqual(datos["dashboard_chart_data"]["gastos_montos"], [15.0, None, 25.0])

    def test_actividad_solo_aparece_en_una_situacion(self):
        for estado, porcentaje in [("pendiente", 100), ("suspendida", 100), ("suspendida", 40), ("retrasado", 40), ("pendiente", 0)]:
            ActividadObra.objects.create(proyecto=self.proyecto, nombre=estado, estado=estado,
                porcentaje_avance=porcentaje, fecha_inicio=self.hoy, fecha_fin_programada=self.hoy + timedelta(days=10))
        datos = construir_dashboard(self.usuario, {})
        self.assertEqual(datos["total_actividades"], 7)
        self.assertEqual(datos["actividades_completadas"], 2)
        self.assertEqual(datos["dashboard_chart_data"]["estados_distribucion_valores"], [1, 1, 2, 2, 1])

    def test_avance_y_presupuesto_cero_se_conservan_como_datos(self):
        ActividadObra.objects.create(proyecto=self.otro, nombre="Sin iniciar", porcentaje_avance=0,
            fecha_inicio=self.hoy, fecha_fin_programada=self.hoy + timedelta(days=1))
        self.otro.presupuesto_aprobado = 0
        self.otro.save()
        graficos = construir_dashboard(self.usuario, {"proyecto": self.otro.pk})["dashboard_chart_data"]
        self.assertEqual(graficos["avance_proyecto_valores"], [0.0])
        self.assertEqual(graficos["presupuesto_valores"], [0.0])
        self.assertEqual(graficos["presupuesto_gastos"], [None])

    def test_inventario_tiene_grupos_excluyentes_y_cobertura_por_unidad(self):
        for nombre, unidad, actual, minimo in [("A", "kg", 0, 10), ("B", "bolsas", 5, 10), ("C", "m³", 10, 10), ("D", "u", 20, 10), ("E", "u", 0, 0)]:
            Material.objects.create(nombre=nombre, unidad_medida=unidad, stock_actual=actual, stock_minimo=minimo)
        self.usuario.perfil.rol = "administrador"
        self.usuario.perfil.save()
        datos = construir_dashboard(self.usuario, {})
        graficos = datos["dashboard_chart_data"]
        self.assertEqual(graficos["inventario_por_estado"], [2, 1, 1, 1])
        self.assertEqual(sum(graficos["inventario_por_estado"]), datos["total_materiales"])
        self.assertEqual([(item["cobertura_porcentaje"], item["unidad"]) for item in graficos["stock_cobertura"]], [(0.0, "kg"), (50.0, "bolsas")])

    def test_prioridades_de_incidencias_excluyen_resueltas_y_otras_obras(self):
        for proyecto, prioridad, estado in [(self.proyecto, "alta", "abierta"), (self.proyecto, "alta", "en_atencion"), (self.proyecto, "critica", "resuelta"), (self.otro, "critica", "abierta")]:
            IncidenciaObra.objects.create(proyecto=proyecto, prioridad=prioridad, estado=estado, titulo="Revisión", descripcion="Inspección")
        datos = construir_dashboard(self.usuario, {"proyecto": self.proyecto.pk})
        self.assertEqual(datos["dashboard_chart_data"]["incidencias_por_prioridad"], [0, 0, 2, 0])
        self.assertEqual(datos["incidencias_pendientes"], 2)

    def test_rrhh_no_recibe_graficos_financieros_ni_de_inventario(self):
        self.usuario.perfil.rol = "rrhh"
        self.usuario.perfil.save()
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse("dashboard"))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'id="attendance-chart"')
        for clave in ["presupuesto_valores", "gastos_montos", "stock_cobertura", "incidencias_por_prioridad"]:
            self.assertNotContains(respuesta, clave)

    def test_usuario_sin_perfil_no_accede_al_dashboard(self):
        sin_perfil = get_user_model().objects.create_user("sin_perfil")
        self.client.force_login(sin_perfil)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 403)
