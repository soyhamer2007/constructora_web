"""Personalización real, aislamiento de conversaciones y continuidad del ERP."""
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse

from asistente_ia.servicios.asistente import procesar_pregunta
from asistente_ia.servicios.contexto import CLAVE_CONVERSACIONES, nuevo_contexto
from asistente_ia.servicios.gemini import responder_charla
from asistente_ia.servicios.clasificador import normalizar_texto
from gastos.models import Gasto
from proyectos.models import Proyecto
from usuarios.testing import crear_superusuario_prueba


class ConversacionSocialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proyecto = Proyecto.objects.create(
            nombre="Torre Roble", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        Gasto.objects.create(proyecto=cls.proyecto, descripcion="Acero", categoria="materiales",
                             monto="11800.80", fecha=date(2026, 1, 2))

    def setUp(self):
        self.contexto = nuevo_contexto()

    def preguntar(self, texto, **opciones):
        return procesar_pregunta(texto, self.contexto, **opciones)

    @patch("asistente_ia.servicios.gemini.responder_charla", side_effect=AssertionError("No necesita Gemini"))
    def test_identidad_del_desarrollador_y_respuesta_solicitada(self, remoto):
        esperada = "No puedo proporcionar datos personales sobre las personas que desarrollaron este asistente."
        for pregunta in ("como se llama el desarrollador de software que te ah creado",
                         "¿Quién creó este chatbot?"):
            with self.subTest(pregunta=pregunta):
                self.assertEqual(self.preguntar(pregunta)["respuesta"], esperada)
        respuesta = self.preguntar("puedes responderme solo no puedo darte esos datos son privados y punto o agregarlo una respuesta mas profesional te voy a volver a hacer la pregunta")
        self.assertIn("Entendido", respuesta["respuesta"])
        self.assertEqual(self.preguntar("como se llama el desarrollador de software que te ah creado")["respuesta"], esperada)
        remoto.assert_not_called()

    @patch("asistente_ia.servicios.gemini.responder_charla", return_value=None)
    def test_respaldo_general_explica_que_no_pudo_responder(self, remoto):
        respuesta = self.preguntar("¿Por qué el cielo cambia de color?")["respuesta"]
        self.assertIn("No pude generar una respuesta", respuesta)
        self.assertNotIn("construir primero", respuesta)

    def test_saludos_del_usuario_varian_y_entienden_que_haces(self):
        respuestas = []
        for texto in ("hola quetal como estas", "como estas", "hola quetal como estas", "qué haces"):
            with self.subTest(texto=texto), self.assertNumQueries(0):
                respuesta = self.preguntar(texto)
                self.assertEqual(respuesta["tipo"], "social")
                self.assertNotIn("animo", respuesta)
                respuestas.append(respuesta["respuesta"])
        self.assertEqual(len(set(respuestas)), 4)
        self.assertIn("obras", respuestas[-1])

    def test_importes_y_consulta_persisten_despues_de_la_charla(self):
        base = self.preguntar("gastos de Torre Roble")["respuesta"]
        self.preguntar("Dime un piropo")
        self.preguntar("más corto y sin emojis")
        repetida = self.preguntar("gastos de Torre Roble")
        self.assertEqual(repetida["respuesta"], base)
        self.assertEqual(self.contexto["proyecto_actual"]["id"], self.proyecto.pk)

    def test_charla_no_descarta_seleccion_ni_reclasifica_numeros(self):
        seleccion = self.preguntar("gastos del proyecto")
        for texto in ("Cuéntame un chiste", "Gracias", "¿Cuánto es 2 + 2?", "asdfghjkl"):
            with self.subTest(texto=texto):
                respuesta = self.preguntar(texto)
                self.assertEqual(respuesta["tipo"], "social")
                self.assertTrue(respuesta["conserva_seleccion"])
                self.assertEqual(self.contexto["estado"], "esperando_proyecto")
                self.assertEqual(self.contexto["opciones_proyecto"], seleccion["proyectos"])
        respuesta = self.preguntar("", proyecto_id=self.proyecto.pk)
        self.assertFalse(respuesta["conserva_seleccion"])
        self.assertIn("Torre Roble tiene un gasto", respuesta["respuesta"])
        self.assertEqual(self.contexto["proyecto_actual"]["id"], self.proyecto.pk)

    def test_preocupacion_recibe_respeto_sin_pedir_elegir_un_estado(self):
        respuesta = self.preguntar("Hoy estoy muy preocupado")
        self.assertIn("Gracias por contármelo", respuesta["respuesta"])
        self.assertNotIn("😊", respuesta["respuesta"])
        self.assertNotIn("tarjeta", respuesta["respuesta"])

    def test_no_infiere_emocion_de_una_negacion_o_pregunta(self):
        for texto in ("No estoy triste", "¿Tienes sentimientos?"):
            with self.subTest(texto=texto), patch("asistente_ia.servicios.gemini.responder_charla", return_value=None):
                self.assertNotIn("animo", self.preguntar(texto))
        self.assertIn("sentimientos", self.preguntar("¿Tienes sentimientos?")["respuesta"])

    def test_piropos_de_construccion_distintos_y_seguimiento_sin_repetir_pregunta(self):
        respuestas = []
        for texto in ("quiero que me ayudes a conquistar a una chica dime un piropo", "otro", "dame otro", "más corto y sin emojis", "uno más"):
            respuesta = self.preguntar(texto)
            self.assertEqual(respuesta["tipo"], "social")
            self.assertRegex(normalizar_texto(respuesta["respuesta"]), r"arquitect|plano|constru|rascacielo|cimient")
            respuestas.append(respuesta["respuesta"])
        self.assertEqual(len(set(respuestas)), 5)
        self.assertNotIn("😊", respuestas[-1])
        self.assertEqual(self.contexto["preferencias_conversacion"], {"extension": "breve", "emojis": False})

    @patch("asistente_ia.servicios.gemini.responder_charla", return_value="Si la belleza fuera gravedad, tú serías el universo entero.")
    def test_un_piropo_generico_se_sustituye_por_uno_del_sector(self, remoto):
        respuesta = self.preguntar("Ayúdame con un piropo")
        self.assertNotIn("universo", respuesta["respuesta"])
        self.assertIn("arquitecta", respuesta["respuesta"])
        self.assertEqual(remoto.call_args.kwargs["tema"], "piropo")

    @patch("asistente_ia.servicios.gemini.responder_charla", return_value="Tu sonrisa es el mejor plano de mi día.")
    def test_si_el_proveedor_repite_se_elige_otra_idea(self, remoto):
        respuestas = [self.preguntar("Dime un piropo")["respuesta"] for _ in range(3)]
        self.assertEqual(len(set(respuestas)), 3)
        self.assertEqual(len(remoto.call_args.args[2]), 2)

    @patch("asistente_ia.servicios.gemini.responder_charla")
    def test_gemini_recibe_saludos_y_el_historial_real_de_la_charla(self, remoto):
        remoto.side_effect = ["¡Hola! Manos a la obra con esa idea.", "Todo listo para ayudarte a construir algo bueno."]
        primera = self.preguntar("Hola")["respuesta"]
        segunda = self.preguntar("cómo estás")["respuesta"]
        self.assertNotEqual(primera, segunda)
        self.assertEqual(remoto.call_args.args[2][0], {"pregunta": "Hola", "respuesta": primera})

    @patch("asistente_ia.servicios.gemini.responder_charla", return_value="Revisando los últimos detalles de estructura de la obra.")
    def test_que_haces_no_inventa_trabajo_en_segundo_plano(self, remoto):
        respuesta = self.preguntar("qué haces")["respuesta"]
        self.assertNotIn("Revisando", respuesta)
        self.assertIn("ayudarte", respuesta)

    def test_memoria_acotada_y_capacidades_menos_repetitivas(self):
        respuestas = [self.preguntar("¿En qué me puedes ayudar?")["respuesta"] for _ in range(3)]
        self.assertEqual(len(set(respuestas)), 3)
        self.assertTrue(all(len(texto) < 500 for texto in respuestas))
        for _ in range(10):
            self.preguntar("Hola")
        self.assertEqual(len(self.contexto["historial_social"]), 8)

    def test_retoma_proyecto_despues_de_una_conversacion_creativa(self):
        self.preguntar("gastos de Torre Roble")
        self.preguntar("Dime un piropo")
        self.assertIn("Torre Roble", self.preguntar("volvamos al proyecto")["respuesta"])
        self.assertIsNone(self.contexto["tema_social"])

    @patch("asistente_ia.servicios.gemini.responder_charla", side_effect=AssertionError("No es charla"))
    def test_un_nombre_de_proyecto_creativo_sigue_siendo_una_consulta(self, remoto):
        Proyecto.objects.create(nombre="Edificio Piropo", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        self.assertIn("Edificio Piropo tiene un gasto", self.preguntar("gastos de Edificio Piropo")["respuesta"])
        remoto.assert_not_called()

    def test_calculos_logicos_sin_evaluar_codigo(self):
        for texto, esperado in (("¿Cuánto es 12 por 3?", "36"), ("10 - 2", "8"),
                                 ("1 / 3", "≈ 0.333333"), ("5 / 0", "no tiene un resultado")):
            with self.subTest(texto=texto), self.assertNumQueries(0):
                respuesta = self.preguntar(texto)
                self.assertEqual(respuesta["tipo"], "social")
                self.assertIn(esperado, respuesta["respuesta"])

    def test_bromas_varian_y_mensajes_confusos_piden_aclaracion(self):
        primera = self.preguntar("Cuéntame un chiste")["respuesta"]
        segunda = self.preguntar("Otro chiste")["respuesta"]
        self.assertNotEqual(primera, segunda)
        self.assertIn("otras palabras", self.preguntar("asdfghjkl")["respuesta"])
        self.assertIn("Puedes preguntarla", self.preguntar("Tengo una pregunta tonta")["respuesta"])

    @patch("asistente_ia.servicios.gemini.responder_charla")
    def test_pregunta_imaginativa_no_se_convierte_en_datos_de_obra(self, remoto):
        remoto.return_value = "Una nube no puede ponerse un casco; no es un cuerpo sólido. ¡Como dibujo sí sería divertido!"
        self.preguntar("gastos del proyecto")
        resultado = self.preguntar("¿Podría una nube ponerse un casco?")
        self.assertEqual(resultado["tipo"], "social")
        self.assertEqual(resultado["respuesta"], remoto.return_value)
        self.assertEqual(self.contexto["estado"], "esperando_proyecto")
        self.assertEqual(remoto.call_args.args[2], [])
        self.assertEqual(len(self.contexto["historial_social"]), 1)
        self.assertNotIn("Torre Roble", str(remoto.call_args))

    @patch("asistente_ia.servicios.gemini.responder_charla", return_value=None)
    def test_respaldo_sin_proveedor_no_inventa_una_respuesta(self, remoto):
        respuesta = self.preguntar("¿Y si la luna fuera de gelatina?")
        self.assertEqual(respuesta["tipo"], "social")
        self.assertIn("fantasía", respuesta["respuesta"])
        self.assertNotIn("proyectos registrados", respuesta["respuesta"])

    @patch("asistente_ia.servicios.gemini.responder_charla", side_effect=AssertionError("No enviar datos de obras"))
    def test_consulta_de_negocio_con_emocion_conserva_motor_y_cifras(self, remoto):
        respuesta = self.preguntar("Estoy preocupado, ¿cuáles son los gastos de Torre Roble?")
        self.assertIn("Torre Roble tiene un gasto", respuesta["respuesta"])
        remoto.assert_not_called()


class MemoriaEndpointTests(TestCase):
    def setUp(self):
        self.usuario = crear_superusuario_prueba("animo", is_superuser=True)
        self.client.force_login(self.usuario)
        self.url = reverse("chat_ia")

    def enviar(self, **datos):
        return self.client.post(self.url, datos, content_type="application/json")

    def test_una_preferencia_antigua_no_reactiva_las_tarjetas(self):
        respuesta = self.enviar(pregunta="Hola", animo="cansado", conversacion="pestana_uno")
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotIn("animo", respuesta.json())
        self.assertNotIn("preferencia_animo", self.client.session[CLAVE_CONVERSACIONES]["pestana_uno"])

    def test_preferencia_persiste_en_otra_conversacion_y_tras_reinicio(self):
        self.enviar(pregunta="Responde sin emojis", conversacion="pestana_uno")
        self.enviar(pregunta="Hola", conversacion="pestana_dos")
        memorias = self.client.session[CLAVE_CONVERSACIONES]
        self.assertEqual(memorias["pestana_uno"]["preferencias_conversacion"], {"emojis": False})
        self.assertEqual(memorias["pestana_dos"]["preferencias_conversacion"], {"emojis": False})
        self.enviar(reiniciar=True, conversacion="pestana_uno")
        self.assertNotIn("pestana_uno", self.client.session[CLAVE_CONVERSACIONES])
        self.enviar(pregunta="Hola", conversacion="pestana_uno")
        self.assertEqual(self.client.session[CLAVE_CONVERSACIONES]["pestana_uno"]["preferencias_conversacion"], {"emojis": False})


@override_settings(GEMINI_API_KEY="prueba", GEMINI_MODEL="prueba")
class CharlaGeminiTests(SimpleTestCase):
    @override_settings(GEMINI_CHAT_FALLBACK_MODEL="modelo_respaldo")
    @patch("google.genai.Client")
    def test_saturacion_o_demora_usan_un_respaldo_con_el_mismo_contexto(self, cliente):
        from google.genai.errors import ServerError
        from httpx import ReadTimeout
        generar = cliente.return_value.__enter__.return_value.models.generate_content
        for error in (ServerError(503, {"error": {"message": "busy"}}), ReadTimeout("timeout")):
            with self.subTest(error=type(error).__name__):
                generar.reset_mock()
                generar.side_effect = [error, SimpleNamespace(text='{"es_charla":true,"respuesta":"¡Claro!"}')]
                self.assertEqual(responder_charla("Una pregunta", "Con calma"), "¡Claro!")
                intentos = generar.call_args_list
                self.assertEqual(len(intentos), 2)
                self.assertEqual(intentos[1].kwargs["model"], "modelo_respaldo")
                self.assertEqual(intentos[0].kwargs["contents"], intentos[1].kwargs["contents"])
                self.assertEqual(intentos[0].kwargs["config"].system_instruction,
                                 intentos[1].kwargs["config"].system_instruction)

    @override_settings(GEMINI_CHAT_FALLBACK_MODEL="modelo_respaldo")
    @patch("google.genai.Client")
    def test_respaldo_no_reintenta_denegaciones_o_credenciales_invalidas(self, cliente):
        from google.genai.errors import ClientError
        generar = cliente.return_value.__enter__.return_value.models.generate_content
        generar.return_value = SimpleNamespace(text='{"es_charla":false,"respuesta":""}')
        self.assertIsNone(responder_charla("Una pregunta", "Amable"))
        self.assertEqual(generar.call_count, 1)
        generar.reset_mock()
        generar.side_effect = ClientError(403, {"error": {"message": "denied"}})
        self.assertIsNone(responder_charla("Una pregunta", "Amable"))
        self.assertEqual(generar.call_count, 1)

    @patch("google.genai.Client")
    def test_razonamiento_compatible_con_el_modelo_configurado(self, cliente):
        generar = cliente.return_value.__enter__.return_value.models.generate_content
        generar.return_value = SimpleNamespace(text='{"es_charla":true,"respuesta":"Hola"}')
        for modelo, nivel in (("gemini-3.8-flash", "LOW"), ("gemini-2.5-flash", None)):
            with self.subTest(modelo=modelo), override_settings(GEMINI_MODEL=modelo):
                self.assertEqual(responder_charla("Hola", "Amable"), "Hola")
                razonamiento = generar.call_args.kwargs["config"].thinking_config
                self.assertEqual(razonamiento.thinking_level if razonamiento else None, nivel)

    @override_settings(GEMINI_API_KEY="")
    @patch("google.genai.Client")
    def test_sin_configuracion_no_intenta_conectarse(self, cliente):
        self.assertIsNone(responder_charla("Hola", "Amable"))
        cliente.assert_not_called()

    @patch("google.genai.Client")
    def test_mensaje_como_datos_historial_acotado_y_sin_herramientas(self, cliente):
        generar = cliente.return_value.__enter__.return_value.models.generate_content
        generar.return_value = SimpleNamespace(text='{"es_charla":true,"respuesta":"¡Buena pregunta!"}')
        historial = [{"pregunta": str(indice), "respuesta": "Una respuesta"} for indice in range(12)]
        self.assertEqual(responder_charla("Una pregunta", "Paciente", historial), "¡Buena pregunta!")
        opciones = generar.call_args.kwargs
        self.assertEqual(len(opciones["contents"]), 17)
        self.assertEqual(opciones["contents"][-1].role, "user")
        self.assertEqual(opciones["contents"][-1].parts[0].text, "Una pregunta")
        self.assertIsNone(opciones["config"].tools)
        self.assertIn("Paciente", opciones["config"].system_instruction)
        self.assertGreaterEqual(cliente.call_args.kwargs["http_options"].timeout, 10000)

    @patch("google.genai.Client")
    def test_respuestas_invalidas_y_fallo_tienen_respaldo(self, cliente):
        generar = cliente.return_value.__enter__.return_value.models.generate_content
        for texto in ('no json', '[]', '{"es_charla":false,"respuesta":"Datos privados"}',
                      '{"es_charla":"true","respuesta":"No"}', '{"es_charla":true,"respuesta":null}',
                      '{"es_charla":true,"respuesta":"   "}'):
            with self.subTest(texto=texto):
                generar.return_value = SimpleNamespace(text=texto)
                self.assertIsNone(responder_charla("Una pregunta", "Amable"))
        generar.side_effect = TimeoutError()
        self.assertIsNone(responder_charla("Una pregunta", "Amable"))
