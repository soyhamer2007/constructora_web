import threading
import time
from unittest.mock import MagicMock, patch

from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.db import DatabaseError
from django.test import SimpleTestCase, override_settings


@override_settings(
    MQTT_MODE='secure', MQTT_HOST='localhost', MQTT_PORT=8883,
    MQTT_TOPIC='office/topic', MQTT_DEVICE='ESP32-OFFICE',
    MQTT_DEVICE_PREFIX='office', MQTT_USERNAME='test',
    MQTT_PASSWORD='test', MQTT_CA_FILE='test-ca',
)
class MQTTLimitesTests(SimpleTestCase):
    def ejecutar(self, cliente, **opciones):
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.validar_configuracion', return_value=1), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.version_contrato', return_value=2), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.mqtt.Client', return_value=cliente), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.close_old_connections'):
            call_command('consumir_mqtt_ambiental', **opciones)

    def test_limite_cuenta_validos_y_rechazados_sin_procesar_el_siguiente(self):
        cliente = MagicMock()
        cliente.ack.return_value = 0
        mensaje = MagicMock(topic='office/topic', payload=b'{}', qos=1, mid=7)
        cliente.loop_start.side_effect = lambda: [cliente.on_message(cliente, None, mensaje) for _ in range(4)]
        resultado = {'paquete': 'p', 'mediciones': [{'creada': True}]}
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.procesar_paquete',
                   side_effect=[resultado, ValidationError('inválido'), resultado]) as procesar:
            self.ejecutar(cliente, max_paquetes=3)
        self.assertEqual(procesar.call_count, 3)
        self.assertEqual(cliente.ack.call_count, 3)
        cliente.disconnect.assert_called()

    def test_limite_de_tiempo_detiene_aunque_no_lleguen_paquetes(self):
        cliente = MagicMock()
        fin = threading.Event()
        cliente.disconnect.side_effect = lambda: fin.set()
        self.ejecutar(cliente, duracion_segundos=1)
        self.assertTrue(fin.is_set())
        cliente.ack.assert_not_called()

    def test_error_de_bd_en_ultimo_paquete_no_se_oculta_ni_confirma(self):
        cliente = MagicMock()
        mensaje = MagicMock(topic='office/topic', payload=b'{}', qos=1, mid=7)
        cliente.loop_start.side_effect = lambda: cliente.on_message(cliente, None, mensaje)
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.procesar_paquete',
                   side_effect=DatabaseError('caída')):
            with self.assertRaisesMessage(CommandError, 'Fallo de base de datos'):
                self.ejecutar(cliente, recuperar_bd=True, max_paquetes=1)
        cliente.ack.assert_not_called()

    def test_rechaza_limites_no_positivos(self):
        for opciones in ({'max_paquetes': 0}, {'duracion_segundos': -1}):
            with self.subTest(opciones=opciones), self.assertRaises(CommandError):
                self.ejecutar(MagicMock(), **opciones)

    def test_error_al_encolar_ack_no_se_presenta_como_exito(self):
        cliente = MagicMock()
        cliente.ack.return_value = 4
        mensaje = MagicMock(topic='office/topic', payload=b'{}', qos=1, mid=7)
        cliente.loop_start.side_effect = lambda: cliente.on_message(cliente, None, mensaje)
        resultado = {'paquete': 'p', 'mediciones': [{'creada': True}]}
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.procesar_paquete', return_value=resultado):
            with self.assertRaisesMessage(CommandError, 'No se pudo encolar el ACK MQTT'):
                self.ejecutar(cliente, max_paquetes=1)

    def comprobar_transaccion_al_vencer(self, error):
        cliente = MagicMock()
        mensaje = MagicMock(topic='office/topic', payload=b'{}', qos=1, mid=7)
        iniciada, liberar = threading.Event(), threading.Event()
        eventos, errores, hilos_red = [], [], []

        def procesar(*args, **kwargs):
            iniciada.set()
            if not liberar.wait(5):
                raise RuntimeError('La prueba no liberó la transacción.')
            if error:
                eventos.append('rollback')
                raise DatabaseError('caída')
            eventos.append('commit')
            return {'paquete': 'p', 'mediciones': [{'creada': True}]}

        def iniciar_red():
            hilo = threading.Thread(target=lambda: cliente.on_message(cliente, None, mensaje))
            hilos_red.append(hilo)
            hilo.start()

        def detener_red():
            hilos_red[0].join(5)
            self.assertFalse(hilos_red[0].is_alive())

        cliente.loop_start.side_effect = iniciar_red
        cliente.loop_stop.side_effect = detener_red
        cliente.ack.side_effect = lambda *args: eventos.append('ack') or 0
        cliente.disconnect.side_effect = lambda: eventos.append('disconnect')

        def ejecutar():
            try:
                self.ejecutar(cliente, duracion_segundos=1)
            except CommandError as exc:
                errores.append(str(exc))

        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.procesar_paquete', side_effect=procesar):
            hilo = threading.Thread(target=ejecutar)
            hilo.start()
            try:
                self.assertTrue(iniciada.wait(3))
                time.sleep(1.3)
                self.assertTrue(hilo.is_alive())
                self.assertEqual(eventos, [])
            finally:
                liberar.set()
                hilo.join(5)
            self.assertFalse(hilo.is_alive())
        if error:
            self.assertEqual(eventos[:2], ['rollback', 'disconnect'])
            self.assertNotIn('ack', eventos)
            self.assertEqual(errores, ['Fallo de base de datos'])
        else:
            self.assertEqual(eventos[:3], ['commit', 'ack', 'disconnect'])
            self.assertEqual(errores, [])

    def test_tiempo_vencido_espera_commit_y_ack_antes_de_desconectar(self):
        self.comprobar_transaccion_al_vencer(error=False)

    def test_tiempo_vencido_espera_rollback_y_no_confirma(self):
        self.comprobar_transaccion_al_vencer(error=True)
