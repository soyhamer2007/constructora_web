import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from iot_ambiental.services.desafio_mqtt import VerificadorDesafio


class DesafioMQTTTests(SimpleTestCase):
    def setUp(self):
        self.verificador = VerificadorDesafio('oficina/desafio', 'esp')
        self.cliente = MagicMock()
        self.cliente.publish.return_value = SimpleNamespace(rc=0)
        self.solicitud = {'version': 4, 'tipo': 'solicitar_desafio', 'simulado': True,
                          'dispositivo': 'esp', 'boot_id': 'a' * 32}

    def test_solo_acepta_un_desafio_reciente_del_mismo_arranque(self):
        with patch('iot_ambiental.services.desafio_mqtt.time.monotonic', return_value=100), \
             patch('iot_ambiental.services.desafio_mqtt.time.time', return_value=2000):
            self.verificador.responder(self.cliente, json.dumps(self.solicitud).encode())
        desafio = self.cliente.publish.call_args.args[1]
        self.cliente.publish.assert_called_once_with('oficina/desafio', desafio, qos=0, retain=False)
        with patch('iot_ambiental.services.desafio_mqtt.time.monotonic', return_value=105):
            self.assertEqual(self.verificador.verificar(desafio, 'a' * 32), 2000)
            self.assertIsNone(self.verificador.verificar(desafio, 'b' * 32))
            self.assertIsNone(self.verificador.verificar('0' * 32, 'a' * 32))
        with patch('iot_ambiental.services.desafio_mqtt.time.monotonic', return_value=121):
            self.assertIsNone(self.verificador.verificar(desafio, 'a' * 32))
        self.verificador.limpiar()
        self.assertFalse(self.verificador.pendientes)

    def test_rechaza_solicitud_ajena_y_claves_duplicadas(self):
        solicitud = dict(self.solicitud, dispositivo='otro')
        with self.assertRaises(ValidationError):
            self.verificador.responder(self.cliente, json.dumps(solicitud).encode())
        with self.assertRaises(ValidationError):
            self.verificador.responder(self.cliente, b'{"version":4,"version":4}')
        self.cliente.publish.assert_not_called()
