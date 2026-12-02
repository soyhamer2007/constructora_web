from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from asistente_ia.models import IntercambioAsistente, MemoriaAsistente
from usuarios.testing import crear_superusuario_prueba


class MemoriaPersistenteTests(TestCase):
    def setUp(self):
        self.usuario = crear_superusuario_prueba(username="memoria", is_superuser=True)
        self.otro = crear_superusuario_prueba(username="otro_memoria", is_superuser=True)
        self.cliente = Client()
        self.cliente.force_login(self.usuario)
        self.url = reverse("chat_ia")

    def enviar(self, texto, cliente=None):
        return (cliente or self.cliente).post(self.url, {"pregunta": texto}, content_type="application/json")

    @patch("asistente_ia.servicios.gemini.responder_charla", return_value="Una respuesta de prueba.")
    def test_recuerda_conversaciones_y_preferencias_en_otra_sesion(self, remoto):
        self.enviar("sin emojis")
        self.enviar("Cuéntame sobre puentes colgantes")
        self.assertEqual(IntercambioAsistente.objects.filter(usuario=self.usuario).count(), 2)
        self.assertFalse(MemoriaAsistente.objects.get(usuario=self.usuario).preferencias["emojis"])
        nuevo = Client()
        nuevo.force_login(self.usuario)
        self.enviar("Explícame puentes colgantes", nuevo)
        argumentos = remoto.call_args
        self.assertTrue(any("puentes colgantes" in item["pregunta"] for item in argumentos.args[2]))
        self.assertFalse(argumentos.kwargs["preferencias"]["emojis"])

    @patch("asistente_ia.servicios.gemini.responder_charla", return_value="Respuesta social.")
    def test_otro_usuario_no_recibe_recuerdos_y_reinicio_no_borra_archivo(self, remoto):
        self.enviar("Cuéntame sobre volcanes")
        self.cliente.post(self.url, {"reiniciar": True}, content_type="application/json")
        self.assertEqual(IntercambioAsistente.objects.filter(usuario=self.usuario).count(), 1)
        cliente_otro = Client()
        cliente_otro.force_login(self.otro)
        self.enviar("Explícame volcanes", cliente_otro)
        self.assertEqual(remoto.call_args.args[2], [])

    @patch("asistente_ia.servicios.gemini.responder_charla", return_value="Respuesta social.")
    def test_nunca_envia_resultados_empresariales_como_memoria_social(self, remoto):
        IntercambioAsistente.objects.create(usuario=self.usuario, pregunta="gastos de proyecto", respuesta="dato privado", social=False)
        self.enviar("Cuéntame sobre proyectos imaginarios")
        # El filtro de negocio impide el enrutamiento a charla; probar además la carga directamente.
        from asistente_ia.servicios.memoria import cargar_memoria
        contexto = {}
        cargar_memoria(self.usuario, "dato privado", contexto)
        self.assertEqual(contexto["historial_social"], [])
