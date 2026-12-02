from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, override_settings


@override_settings(
    MQTT_MODE='secure', MQTT_HOST='localhost', MQTT_PORT=8883,
    MQTT_TOPIC='office/topic', MQTT_DEVICE='ESP32-OFFICE',
    MQTT_DEVICE_PREFIX='office', MQTT_USERNAME='test',
    MQTT_PASSWORD='test', MQTT_CA_FILE='test-ca',
)
class MQTTSubackTests(SimpleTestCase):
    def ejecutar(self, bucle):
        cliente = MagicMock()
        cliente.subscribe.return_value = (0, 41)
        cliente.loop_forever.side_effect = lambda **kwargs: bucle(cliente)
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.validar_configuracion', return_value=1), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.version_contrato', return_value=2), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.mqtt.Client', return_value=cliente):
            call_command('consumir_mqtt_ambiental')
        return cliente

    @staticmethod
    def conectar(cliente):
        cliente.on_connect(cliente, None, None, SimpleNamespace(is_failure=False), None)

    def test_suback_aceptado_con_qos_1(self):
        def bucle(cliente):
            self.conectar(cliente)
            cliente.on_subscribe(cliente, None, 41, [SimpleNamespace(is_failure=False, value=1)], None)
        with self.assertLogs('iot_ambiental.management.commands.consumir_mqtt_ambiental', level='INFO') as logs:
            cliente = self.ejecutar(bucle)
        self.assertTrue(any('confirmada por SUBACK con QoS 1' in line for line in logs.output))
        cliente.subscribe.assert_called_once_with('office/topic', qos=1)

    def test_suback_rechazado_o_qos_degradado_detiene_consumidor(self):
        for razon in (SimpleNamespace(is_failure=True, value=128),
                      SimpleNamespace(is_failure=False, value=0)):
            with self.subTest(razon=razon.value):
                def bucle(cliente):
                    self.conectar(cliente)
                    cliente.on_subscribe(cliente, None, 41, [razon], None)
                    cliente.disconnect.assert_called()
                with self.assertRaisesMessage(CommandError, 'Suscripción MQTT rechazada o sin QoS 1'):
                    self.ejecutar(bucle)

    def test_suback_ajeno_no_confirma_suscripcion(self):
        def bucle(cliente):
            self.conectar(cliente)
            cliente.on_subscribe(cliente, None, 42, [SimpleNamespace(is_failure=False, value=1)], None)
            cliente.on_subscribe(cliente, None, 41, [SimpleNamespace(is_failure=False, value=1)], None)
        with self.assertLogs('iot_ambiental.management.commands.consumir_mqtt_ambiental', level='INFO') as logs:
            self.ejecutar(bucle)
        self.assertTrue(any('SUBACK inesperado' in line for line in logs.output))
        self.assertTrue(any('confirmada por SUBACK con QoS 1' in line for line in logs.output))

    def test_error_al_solicitar_suscripcion_detiene_consumidor(self):
        def bucle(cliente):
            cliente.subscribe.return_value = (1, None)
            self.conectar(cliente)
            cliente.disconnect.assert_called()
        with self.assertRaisesMessage(CommandError, 'No se pudo solicitar la suscripción MQTT'):
            self.ejecutar(bucle)
