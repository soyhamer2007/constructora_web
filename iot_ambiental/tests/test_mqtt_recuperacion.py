import subprocess
import sys
import uuid
from unittest.mock import MagicMock, call, patch

from django.core.management import call_command, CommandError
from django.db import DatabaseError
from django.test import SimpleTestCase, override_settings

from iot_ambiental.services.bloqueo_consumidor import bloquear_consumidor


@override_settings(
    MQTT_MODE='secure', MQTT_HOST='localhost', MQTT_PORT=8883,
    MQTT_TOPIC='office/topic', MQTT_DEVICE='ESP32-OFFICE',
    MQTT_DEVICE_PREFIX='office', MQTT_USERNAME='test',
    MQTT_PASSWORD='test', MQTT_CA_FILE='test-ca',
)
class MQTTRecuperacionTests(SimpleTestCase):
    def ejecutar(self, cliente, **opciones):
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.validar_configuracion', return_value=1), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.version_contrato', return_value=2), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.mqtt.Client', return_value=cliente), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.close_old_connections'):
            call_command('consumir_mqtt_ambiental', **opciones)

    def test_reintenta_solo_bd_con_espera_progresiva_y_misma_identidad(self):
        cliente = MagicMock()
        cliente.ack.return_value = 0
        mensaje = MagicMock(topic='office/topic', payload=b'{}', qos=1, mid=7)
        cliente.loop_forever.side_effect = lambda **kw: cliente.on_message(cliente, None, mensaje)
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.procesar_paquete',
                   side_effect=[DatabaseError('caída') for _ in range(8)] +
                               [{'paquete': 'p', 'mediciones': [{'creada': True}]}]), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.time.sleep') as dormir:
            self.ejecutar(cliente, recuperar_bd=True)
        self.assertEqual(dormir.call_args_list, [call(n) for n in (1, 2, 4, 8, 16, 32, 60, 60)])
        self.assertEqual(cliente.connect_async.call_count, 9)
        cliente.ack.assert_called_once_with(7, 1)

    def test_fallo_de_ack_detiene_consumidor_permanente(self):
        cliente = MagicMock()
        cliente.ack.return_value = 4
        mensaje = MagicMock(topic='office/topic', payload=b'{}', qos=1, mid=7)
        cliente.loop_forever.side_effect = lambda **kw: cliente.on_message(cliente, None, mensaje)
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.procesar_paquete',
                   return_value={'paquete': 'p', 'mediciones': [{'creada': True}]}):
            with self.assertRaisesMessage(CommandError, 'No se pudo encolar el ACK MQTT'):
                self.ejecutar(cliente, recuperar_bd=True)
        cliente.ack.assert_called_once_with(7, 1)
        cliente.disconnect.assert_called()

    def test_sin_opcion_se_detiene_en_error_de_bd(self):
        cliente = MagicMock()
        mensaje = MagicMock(topic='office/topic', payload=b'{}', qos=1, mid=7)
        cliente.loop_forever.side_effect = lambda **kw: cliente.on_message(cliente, None, mensaje)
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.procesar_paquete',
                   side_effect=DatabaseError('caída')), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.time.sleep') as dormir:
            with self.assertRaisesMessage(CommandError, 'Fallo de base de datos'):
                self.ejecutar(cliente)
        dormir.assert_not_called()
        cliente.ack.assert_not_called()

    def test_bloqueo_impide_otro_proceso_local_y_se_libera(self):
        identidad = 'iic-test-' + uuid.uuid4().hex
        codigo = (
            'import sys\n'
            'from iot_ambiental.services.bloqueo_consumidor import bloquear_consumidor, ConsumidorYaActivo\n'
            'try:\n'
            ' with bloquear_consumidor(sys.argv[1]): pass\n'
            'except ConsumidorYaActivo: sys.exit(7)\n'
        )
        with bloquear_consumidor(identidad):
            otro = subprocess.run([sys.executable, '-B', '-c', codigo, identidad],
                                  capture_output=True, timeout=15)
            self.assertEqual(otro.returncode, 7)
        otro = subprocess.run([sys.executable, '-B', '-c', codigo, identidad],
                              capture_output=True, timeout=15)
        self.assertEqual(otro.returncode, 0, otro.stderr.decode(errors='replace'))
