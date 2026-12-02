"""Casos de aceptación empresarial ejecutados con registros reales de prueba."""
import json
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from proyectos.models import Proyecto
from asistente_ia.servicios.asistente import procesar_pregunta
from asistente_ia.servicios.contexto import CLAVE_SESION, nuevo_contexto
from usuarios.testing import crear_superusuario_prueba


class ConversacionEmpresarialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proyectos = [Proyecto.objects.create(
            nombre=nombre, ubicacion=ubicacion, estado="ejecucion", fecha_inicio=date(2026, 1, 1),
        ) for nombre, ubicacion in (
            ("Construcción de un colegio", "Lima"), ("Edificio Central", "Callao"),
            ("Puente Vial", "Arequipa"), ("Contruccion de un MiniMarket", "Av. Perú 450, Lima"),
        )]
        cls.minimarket = cls.proyectos[3]
        ActividadObra.objects.create(
            proyecto=cls.minimarket, nombre="Estructura", fecha_inicio=date(2026, 1, 1),
            fecha_fin_programada=date(2099, 12, 31), porcentaje_avance=90,
            responsable="Residente", estado="en_proceso",
        )
        for fecha, monto, categoria in (
            (date(2026, 9, 10), 200, "materiales"), (date(2026, 9, 15), 50, "transporte"),
            (date(2026, 10, 10), 250, "materiales"),
        ):
            Gasto.objects.create(proyecto=cls.minimarket, descripcion="Compra",
                                 categoria=categoria, monto=monto, fecha=fecha)

    def setUp(self):
        self.contexto = nuevo_contexto()

    def preguntar(self, texto, **opciones):
        return procesar_pregunta(texto, self.contexto, **opciones)

    def test_siete_casos_obligatorios_con_opcion_cuatro_y_memoria(self):
        seleccion = self.preguntar("¿Cuál es el avance del proyecto?")
        self.assertEqual(seleccion["tipo"], "seleccion_proyecto")
        self.assertEqual(seleccion["proyectos"][3]["id"], self.minimarket.pk)
        self.assertIn("90%", self.preguntar("4")["respuesta"])
        self.assertEqual(self.contexto["proyecto_actual"]["id"], self.minimarket.pk)
        self.assertIn("90%", self.preguntar("¿Cuánto porcentaje tiene?")["respuesta"])
        self.assertIn("500.00", self.preguntar("¿Cuánto hemos gastado?")["respuesta"])
        self.assertIn("Av. Perú 450, Lima", self.preguntar("¿Dónde está ubicado?")["respuesta"])
        with patch("asistente_ia.servicios.riesgo_proyecto._cargar_modelos_riesgo", side_effect=FileNotFoundError):
            evaluacion = self.preguntar("¿Cómo está la obra?")["respuesta"]
        for dato in (self.minimarket.nombre, "En ejecución", "90%", "500.00", "No se identificaron alertas"):
            self.assertIn(dato, evaluacion)
        capacidades = self.preguntar("¿Qué puedes hacer?")
        self.assertIn("Gastos", capacidades["respuesta"])
        self.assertEqual(self.contexto["proyecto_actual"]["id"], self.minimarket.pk)
        self.assertEqual(self.contexto["ultimo_resultado"], capacidades)
        json.dumps(self.contexto)

    def test_listado_activo_selecciona_cuatro_y_consulta_ubicacion(self):
        listado = self.preguntar("¿Qué proyectos están activos?")
        self.assertEqual(listado["total_proyectos"], 4)
        self.preguntar("4")
        self.assertIn("90%", self.preguntar("¿Qué porcentaje lleva?")["respuesta"])
        self.assertIn("Av. Perú", self.preguntar("¿Dónde queda esa obra?")["respuesta"])

    def test_nombre_dinamico_sin_reentrenar_y_cambio_explicito(self):
        nueva = Proyecto.objects.create(nombre="Centro Aurora", ubicacion="Cusco", fecha_inicio=date(2026, 1, 1))
        self.assertIn("Cusco", self.preguntar("¿Dónde está ubicado Centro Aurora?")["respuesta"])
        self.assertEqual(self.contexto["proyecto_actual"]["id"], nueva.pk)
        self.assertIn("Av. Perú", self.preguntar("¿Dónde está ubicado el MiniMarket?")["respuesta"])
        respuesta = self.preguntar("¿Dónde está ubicado el proyecto Galaxia inexistente?")
        self.assertEqual(respuesta["tipo"], "seleccion_proyecto")
        self.assertIsNone(self.contexto["proyecto_actual"])

    def test_gastos_filtrados_persisten_al_elegir_proyecto_y_no_contaminan_siguiente_consulta(self):
        respuesta = self.preguntar("¿Cuánto gastamos del 01/09/2026 al 30/09/2026?")
        self.assertEqual(respuesta["tipo"], "seleccion_proyecto")
        self.preguntar("Hola")
        respuesta = self.preguntar("4")["respuesta"]
        self.assertIn("250.00", respuesta)
        self.assertIn("2026-09-01", respuesta)
        self.assertIn("500.00", self.preguntar("¿Cuánto hemos gastado?")["respuesta"])
        self.assertIn("200.00", self.preguntar("Gastos de materiales del 01/09/2026 al 30/09/2026")["respuesta"])

    def test_fecha_invalida_solicita_datos_y_se_recupera_sin_perder_proyecto(self):
        self.preguntar("gastos de MiniMarket")
        respuesta = self.preguntar("¿Cuánto gastamos el 31/02/2026?")
        self.assertEqual(respuesta["tipo"], "solicitud_datos")
        self.assertEqual(self.contexto["estado_conversacion"], "ESPERANDO_DATOS")
        self.preguntar("¿Qué puedes hacer?")
        self.assertEqual(self.contexto["estado_conversacion"], "ESPERANDO_DATOS")
        self.assertIn("250.00", self.preguntar("del 01/09/2026 al 30/09/2026")["respuesta"])
        self.assertEqual(self.contexto["estado_conversacion"], "NORMAL")

    def test_filtro_ubicacion_y_estado_en_listado(self):
        Proyecto.objects.create(nombre="Torre Antigua", ubicacion="Lima", estado="finalizado", fecha_inicio=date(2026, 1, 1))
        resultado = self.preguntar("¿Qué proyectos están activos en Lima?")
        self.assertEqual({p["id"] for p in resultado["proyectos"]}, {self.proyectos[0].pk, self.minimarket.pk})
        self.assertEqual(self.preguntar("todos")["total_proyectos"], 5)

    def test_nueva_ubicacion_no_reutiliza_obra_fuera_del_filtro(self):
        self.preguntar("gastos de MiniMarket")
        resultado = self.preguntar("¿Cuánto hemos gastado en Callao?")
        self.assertEqual(resultado["tipo"], "seleccion_proyecto")
        self.assertEqual([p["id"] for p in resultado["proyectos"]], [self.proyectos[1].pk])
        self.assertNotIn("500.00", resultado["respuesta"])

    def test_continuacion_de_mes_conserva_categoria(self):
        self.preguntar("gastos de MiniMarket en materiales durante septiembre 2026")
        Gasto.objects.create(proyecto=self.minimarket, descripcion="Flete", categoria="transporte", monto=100, fecha=date(2026, 10, 15))
        respuesta = self.preguntar("¿Y en octubre 2026?")["respuesta"]
        self.assertIn("250.00", respuesta)
        self.assertEqual(self.contexto["filtros_consulta"]["categoria"], "materiales")
        self.assertEqual(self.contexto["filtros_consulta"]["fecha_desde"], "2026-10-01")

    def test_fecha_en_seleccion_por_nombre_sustituye_periodo_pendiente(self):
        self.preguntar("gastos durante septiembre 2026")
        respuesta = self.preguntar("MiniMarket en octubre 2026")["respuesta"]
        self.assertIn("250.00", respuesta)
        self.assertIn("2026-10-01", respuesta)

    def test_varias_categorias_excluyen_gastos_de_otras_categorias(self):
        self.preguntar("gastos de MiniMarket")
        Gasto.objects.create(proyecto=self.minimarket, descripcion="EPP", categoria="seguridad", monto=100, fecha=date(2026, 9, 15))
        respuesta = self.preguntar("gastos en materiales y en transporte durante septiembre 2026")["respuesta"]
        self.assertIn("250.00", respuesta)
        self.assertIn("materiales, transporte", respuesta)

    def test_ubicacion_sin_tildes_respeta_filtro(self):
        proyecto = Proyecto.objects.create(nombre="Torre Verde", ubicacion="Jesús María", fecha_inicio=date(2026, 1, 1))
        respuesta = self.preguntar("proyectos activos en Jesus Maria")
        self.assertEqual([p["id"] for p in respuesta["proyectos"]], [proyecto.pk])

    def test_catalogo_restringido_revalida_memoria_y_stock_global(self):
        self.preguntar("gastos de MiniMarket")
        permitidos = Proyecto.objects.filter(pk=self.proyectos[0].pk)
        respuesta = self.preguntar("¿Cuánto hemos gastado?", proyectos=permitidos)
        self.assertEqual(respuesta["tipo"], "seleccion_proyecto")
        self.assertEqual([p["id"] for p in respuesta["proyectos"]], [self.proyectos[0].pk])
        privado = Material.objects.create(nombre="Acero reservado", unidad_medida="barra", stock_actual=1, stock_minimo=5)
        MovimientoMaterial.objects.create(proyecto=self.minimarket, material=privado, tipo="salida", cantidad=1, fecha=date(2026, 1, 1))
        resultado = self.preguntar("materiales con stock bajo de todo el almacén", proyectos=permitidos)
        self.assertNotIn("Acero reservado", resultado["respuesta"])

    def test_resultado_se_guarda_en_sesion_como_json_y_se_actualiza_con_datos_reales(self):
        usuario = crear_superusuario_prueba(username="gerencia", is_superuser=True)
        self.client.force_login(usuario)
        url = reverse("chat_ia")
        primero = self.client.post(url, {"pregunta": "gastos de MiniMarket"}, content_type="application/json")
        self.assertEqual(primero.status_code, 200)
        self.assertEqual(self.client.session[CLAVE_SESION]["ultimo_resultado"], primero.json())
        Gasto.objects.create(proyecto=self.minimarket, descripcion="Nueva compra", categoria="equipos", monto=100, fecha=date(2026, 10, 12))
        siguiente = self.client.post(url, {"pregunta": "¿Cuánto hemos gastado?"}, content_type="application/json")
        self.assertIn("600.00", siguiente.json()["respuesta"])
