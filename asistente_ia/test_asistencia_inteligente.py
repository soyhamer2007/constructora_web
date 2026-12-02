from datetime import date

from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.urls import reverse

from asistencias.models import Asistencia
from asistente_ia.servicios.asistente import procesar_pregunta
from asistente_ia.servicios.contexto import nuevo_contexto
from asistente_ia.servicios.consultas_empresariales import asistencias_proyecto
from proyectos.models import Proyecto
from trabajadores.models import Trabajador
from usuarios.testing import crear_superusuario_prueba


class AsistenciaInteligenteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proyecto = Proyecto.objects.create(nombre="Hotel", ubicacion="Lima", fecha_inicio=date(2024, 1, 1))
        cls.otros = Proyecto.objects.create(nombre="Torre", ubicacion="Lima", fecha_inicio=date(2024, 1, 1))
        cls.ana = Trabajador.objects.create(dni="12345678", nombres="Ana", apellidos="Rios", cargo="Obrera")
        cls.luis = Trabajador.objects.create(dni="87654321", nombres="Luis", apellidos="Diaz", cargo="Obrero")
        cls.marca(cls.ana, cls.proyecto, "entrada", date(2026, 10, 1))
        cls.marca(cls.ana, cls.proyecto, "salida", date(2026, 10, 1))
        cls.marca(cls.luis, cls.proyecto, "entrada", date(2026, 10, 1))
        cls.marca(cls.luis, cls.otros, "salida", date(2026, 10, 1))
        cls.marca(cls.ana, cls.proyecto, "entrada", date(2026, 9, 1))

    @staticmethod
    def marca(trabajador, proyecto, tipo, fecha):
        marca = Asistencia.objects.create(trabajador=trabajador, proyecto=proyecto, tipo=tipo)
        Asistencia.objects.filter(pk=marca.pk).update(fecha=fecha)

    def consultar(self, pregunta, filtros=None):
        return asistencias_proyecto(self.proyecto, pregunta=pregunta, filtros=filtros or {})["texto"]

    def test_entradas_distintas_en_periodo_y_proyecto(self):
        resultado = self.consultar("¿Cuántos asistieron?", {"fecha_desde": "2026-10-01", "fecha_hasta": "2026-10-31"})
        self.assertIn("entrada registrada: 2", resultado)
        self.assertIn("2026-10-01", resultado)

    def test_incompletas_no_son_ausencias_y_respetan_proyecto(self):
        resultado = self.consultar("¿Quién no marcó salida?", {"fecha_desde": "2026-10-01", "fecha_hasta": "2026-10-31"})
        self.assertIn("Luis Diaz", resultado)
        self.assertNotIn("Ana Rios", resultado)
        self.assertIn("no confirma una ausencia", resultado)

    def test_entrada_pero_no_salida_e_incompletas(self):
        filtros = {"fecha_desde": "2026-10-01", "fecha_hasta": "2026-10-31"}
        for consulta in ("¿Quiénes tienen entrada pero no salida?", "¿Hay marcaciones incompletas?"):
            with self.subTest(consulta=consulta):
                resultado = self.consultar(consulta, filtros)
                self.assertIn("Luis Diaz", resultado)
                self.assertIn("sin salida", resultado)
                self.assertNotIn("Ana Rios", resultado)

    def test_quienes_asistieron_muestra_personas_con_entrada(self):
        resultado = self.consultar("¿Quiénes asistieron?", {"fecha_desde": "2026-10-01", "fecha_hasta": "2026-10-31"})
        self.assertIn("Ana Rios", resultado)
        self.assertIn("Luis Diaz", resultado)

    def test_no_inventa_faltas_tardanzas_horas_ni_porcentajes(self):
        for pregunta, frase in (("¿Quiénes faltaron?", "no registra ausencias"),
                                ("¿Quién llegó tarde?", "no registra horarios"),
                                ("¿Cuántas horas trabajaron?", "No es posible calcular"),
                                ("¿Qué porcentaje de asistencia?", "No se puede calcular")):
            with self.subTest(pregunta=pregunta):
                self.assertIn(frase, self.consultar(pregunta))

    def test_se_conserva_proyecto_y_continuacion_de_periodo(self):
        contexto = nuevo_contexto()
        procesar_pregunta("gastos de Hotel", contexto)
        resultado = procesar_pregunta("asistencia de este mes", contexto)
        self.assertIn("Hotel", resultado["respuesta"])
        resultado = procesar_pregunta("¿Y el mes pasado?", contexto)
        self.assertIn("Hotel", resultado["respuesta"])
        self.assertEqual(contexto["intencion_actual"], "asistencias_proyecto")
        self.assertEqual(contexto["proyecto_actual"]["id"], self.proyecto.pk)

    def test_continuacion_preserva_tipo_de_consulta(self):
        contexto = nuevo_contexto()
        procesar_pregunta("gastos de Hotel", contexto)
        primera = procesar_pregunta("¿Cuántos asistieron este mes?", contexto)
        self.assertIn("entrada registrada", primera["respuesta"])
        siguiente = procesar_pregunta("¿Y el mes pasado?", contexto)
        self.assertIn("entrada registrada", siguiente["respuesta"])

    def test_preguntas_de_asistencia_reutilizan_proyecto(self):
        for pregunta, esperado in (("¿Quiénes faltaron ayer?", "ausencias confirmadas"),
                                   ("¿Quién llegó tarde esta semana?", "tardanzas"),
                                   ("¿Quién no marcó salida?", "Marcaciones sin salida"),
                                   ("¿Cuántas horas trabajaron?", "horas trabajadas")):
            with self.subTest(pregunta=pregunta):
                contexto = nuevo_contexto()
                procesar_pregunta("gastos de Hotel", contexto)
                respuesta = procesar_pregunta(pregunta, contexto)
                self.assertIn(esperado, respuesta["respuesta"])

    def test_asistencia_sin_permiso_no_expone_marcaciones(self):
        from usuarios.testing import crear_perfil_aprobado
        usuario = get_user_model().objects.create_user(username="supervisor", password="prueba")
        crear_perfil_aprobado(usuario=usuario, rol="supervisor")
        self.client.force_login(usuario)
        respuesta = self.client.post(reverse("chat_ia"), {"pregunta": "asistencia de Hotel"},
                                     content_type="application/json")
        self.assertEqual(respuesta.status_code, 403)
        self.assertNotIn("Ana Rios", respuesta.json()["respuesta"])

    def test_escenario_completo_con_boton_y_contexto(self):
        usuario = crear_superusuario_prueba(username="admin_prueba", is_superuser=True)
        self.client.force_login(usuario)
        url = reverse("chat_ia")
        def enviar(datos):
            return self.client.post(url, {**datos, "conversacion": "prueba_2026"}, content_type="application/json").json()
        seleccion = enviar({"pregunta": "¿Cuál es el avance del proyecto?"})
        self.assertEqual(seleccion["tipo"], "seleccion_proyecto")
        self.assertIn(self.proyecto.pk, [p["id"] for p in seleccion["proyectos"]])
        self.assertNotIn("(ID", seleccion["mensaje_visual"])
        enviar({"proyecto_id": self.proyecto.pk})
        for pregunta in ("¿Cuántos asistieron esta semana?", "¿Y el mes pasado?",
                         "¿Quién no marcó salida?", "¿Quiénes llegaron tarde esta semana?",
                         "¿Cuál es el porcentaje de asistencia?"):
            with self.subTest(pregunta=pregunta):
                resultado = enviar({"pregunta": pregunta})
                self.assertIn("Hotel", resultado["respuesta"])
                self.assertNotEqual(resultado.get("tipo"), "seleccion_proyecto")
        self.assertIn("Gemini", enviar({"pregunta": "¿Tienes una API integrada con Gemini?"})["respuesta"])

    @override_settings(GEMINI_API_KEY="secreto_de_prueba", GEMINI_MODEL="modelo_de_prueba")
    def test_pregunta_gemini_no_expone_clave_ni_afirma_disponibilidad(self):
        contexto = nuevo_contexto()
        procesar_pregunta("gastos de Hotel", contexto)
        respuesta = procesar_pregunta("¿Tienes Gemini integrado?", contexto)["respuesta"]
        self.assertIn("configurado", respuesta)
        self.assertIn("no confirma", respuesta)
        self.assertNotIn("secreto_de_prueba", respuesta)
        self.assertEqual(contexto["proyecto_actual"]["id"], self.proyecto.pk)
