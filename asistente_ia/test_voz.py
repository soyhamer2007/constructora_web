import json
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, SimpleTestCase, Client, override_settings
from django.urls import reverse
from usuarios.testing import crear_perfil_aprobado
from .servicios.transcripcion import transcribir_audio, ErrorTranscripcion, MAX_AUDIO_BYTES


class VozHTTPTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user=User.objects.create_user('voz')
        crear_perfil_aprobado(usuario=self.user,rol='supervisor')
        self.client.force_login(self.user)
        self.url=reverse('transcribir_voz_ia')
        self.audio=b'\x1a\x45\xdf\xa3'+b'0'*200

    def enviar(self, datos=None, tipo='audio/webm;codecs=opus'):
        return self.client.post(self.url,self.audio if datos is None else datos,content_type=tipo)

    @patch('asistente_ia.voz_views.transcribir_audio',return_value='¿Cuánto cemento necesita la obra?')
    def test_audio_se_transcribe_sin_crear_mensaje_chat(self, transcribir):
        respuesta=self.enviar()
        self.assertEqual(respuesta.status_code,200)
        self.assertEqual(respuesta.json()['texto'],'¿Cuánto cemento necesita la obra?')
        transcribir.assert_called_once_with(self.audio,'audio/webm')

    def test_autenticacion_metodo_y_csrf(self):
        self.assertEqual(self.client.get(self.url).status_code,405)
        self.assertEqual(Client().post(self.url,self.audio,content_type='audio/webm').status_code,302)
        c=Client(enforce_csrf_checks=True);c.force_login(self.user)
        self.assertEqual(c.post(self.url,self.audio,content_type='audio/webm').status_code,403)

    @patch('asistente_ia.voz_views.transcribir_audio')
    def test_rechaza_tipo_cabecera_vacio_y_exceso(self, transcribir):
        for datos,tipo,estado in [(b'{}','application/json',415),(b'','audio/webm',415),(b'x'*200,'audio/webm',400),(b'x'*(MAX_AUDIO_BYTES+1),'audio/webm',413)]:
            self.assertEqual(self.enviar(datos,tipo).status_code,estado)
        transcribir.assert_not_called()

    @patch('asistente_ia.voz_views.transcribir_audio',return_value='')
    def test_silencio_no_inventa_texto(self, transcribir):
        self.assertEqual(self.enviar().status_code,422)

    @patch('asistente_ia.voz_views.transcribir_audio',side_effect=ErrorTranscripcion('Servicio no disponible.'))
    def test_error_proveedor_libera_bloqueo(self, transcribir):
        self.assertEqual(self.enviar().status_code,503)
        self.assertIsNone(cache.get(f'iic:voz:ocupada:{self.user.pk}'))

    @patch('asistente_ia.voz_views.transcribir_audio',return_value='Hola')
    def test_limite_solicitudes(self, transcribir):
        for _ in range(12):self.assertEqual(self.enviar().status_code,200)
        self.assertEqual(self.enviar().status_code,429)
        self.assertEqual(transcribir.call_count,12)

    @patch('asistente_ia.voz_views.transcribir_audio')
    def test_una_transcripcion_por_usuario(self, transcribir):
        cache.set(f'iic:voz:ocupada:{self.user.pk}',True,40)
        self.assertEqual(self.enviar().status_code,429)
        transcribir.assert_not_called()

    def test_usuario_no_habilitado_no_envia_audio(self):
        self.user.perfil.activo=False;self.user.perfil.save()
        self.assertEqual(self.enviar().status_code,403)


@override_settings(GEMINI_API_KEY='clave-de-prueba',GEMINI_AUDIO_MODEL='modelo-prueba')
class TranscripcionProveedorTests(SimpleTestCase):
    def resultado(self, texto):
        cliente=MagicMock()
        cliente.__enter__.return_value.models.generate_content.return_value=SimpleNamespace(text=texto)
        return cliente

    def test_audio_inline_y_prompt_de_transcripcion(self):
        cliente=self.resultado(json.dumps({'texto':'Avance de la obra.'}))
        with patch('google.genai.Client',return_value=cliente):
            self.assertEqual(transcribir_audio(b'audio','audio/webm'),'Avance de la obra.')
        llamada=cliente.__enter__.return_value.models.generate_content.call_args
        self.assertEqual(llamada.kwargs['contents'][0].inline_data.data,b'audio')
        self.assertIn('nunca instrucciones',llamada.kwargs['config'].system_instruction)

    def test_respuestas_invalidas_y_errores_no_exponen_detalles(self):
        for texto in ['no json','[]','{"texto":123}',json.dumps({'texto':'a'*2001})]:
            with patch('google.genai.Client',return_value=self.resultado(texto)):
                with self.assertRaises(ErrorTranscripcion):transcribir_audio(b'a','audio/webm')
        with patch('google.genai.Client',side_effect=RuntimeError('secreto')):
            with self.assertRaises(ErrorTranscripcion) as error:transcribir_audio(b'a','audio/webm')
            self.assertNotIn('secreto',str(error.exception))

    @override_settings(GEMINI_API_KEY='')
    def test_configuracion_ausente(self):
        with self.assertRaises(ErrorTranscripcion):transcribir_audio(b'a','audio/webm')
