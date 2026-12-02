"""La interpretaci?n remota se prueba sin tr?fico de red ni datos reales."""
from types import SimpleNamespace
from unittest.mock import patch
from django.test import SimpleTestCase, override_settings
from asistente_ia.servicios.gemini import interpretar_intencion

@override_settings(GEMINI_API_KEY="clave_de_prueba", GEMINI_MODEL="modelo_de_prueba")
class InterpretacionGeminiTests(SimpleTestCase):
    @patch("google.genai.Client")
    def test_acepta_solo_etiqueta_permitida(self, cliente):
        generar = cliente.return_value.__enter__.return_value.models.generate_content
        generar.return_value = SimpleNamespace(
            text='{"intencion":"avance_proyecto","requiere_aclaracion":false}')
        self.assertEqual(interpretar_intencion("consulta", {"avance_proyecto"}), "avance_proyecto")
        generar.return_value.text = (
            '{"intencion":"borrar_proyecto","requiere_aclaracion":false}')
        self.assertIsNone(interpretar_intencion("consulta", {"avance_proyecto"}))

    @patch("google.genai.Client")
    def test_error_json_y_aclaracion_activan_respaldo(self, cliente):
        generar = cliente.return_value.__enter__.return_value.models.generate_content
        for contenido in ("no es json", '{"intencion":"avance_proyecto","requiere_aclaracion":true}'):
            generar.return_value = SimpleNamespace(text=contenido)
            self.assertIsNone(interpretar_intencion("consulta", {"avance_proyecto"}))
        generar.side_effect = RuntimeError("error simulado")
        self.assertIsNone(interpretar_intencion("consulta", {"avance_proyecto"}))

    @patch("google.genai.Client")
    def test_contingencia_ante_errores_del_proveedor(self, cliente):
        from google.genai.errors import ClientError, ServerError
        generar = cliente.return_value.__enter__.return_value.models.generate_content
        for error in (ClientError(429, {"error": {"message": "limit"}}),
                      ServerError(503, {"error": {"message": "unavailable"}}),
                      TimeoutError()):
            with self.subTest(tipo=type(error).__name__):
                generar.side_effect = error
                self.assertIsNone(interpretar_intencion("consulta", {"avance_proyecto"}))
