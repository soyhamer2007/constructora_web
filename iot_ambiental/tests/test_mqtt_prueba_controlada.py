import json
import tempfile
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.test import TestCase, SimpleTestCase, override_settings
from django.utils import timezone

from iot_ambiental.models import AlertaAmbiental, DispositivoIoT, MedicionAmbiental, UbicacionOficina
from iot_ambiental.services.adaptador_mqtt import SENSORES_V2, procesar_paquete


TOPICO = 'iic/smart-office/oficina-1/esp32-smart-office-01/telemetria'
PREFIJO = 'esp32-smart-office-01'
EMISOR = 'ESP32-SMART-OFFICE-01'


def paquete():
    return {
        'version': 2, 'simulado': True, 'dispositivo': EMISOR, 'boot_id': 'a' * 32,
        'secuencia': 1, 'tiempo_ms': 5000,
        'lecturas': {'temperatura': 26, 'humedad': 55, 'iluminacion': 75, 'movimiento': 0},
        'estado_lecturas': {'temperatura': 'ok', 'humedad': 'ok', 'iluminacion': 'ok', 'movimiento': 'ok'},
        'buzzer_activo': False,
    }


def procesar(datos, **opciones):
    return procesar_paquete(json.dumps(datos).encode(), TOPICO, topico_autorizado=TOPICO,
                            emisor=EMISOR, prefijo=PREFIJO, ubicacion_oficina_id=1,
                            version_contrato=2, **opciones)


class ConservacionDispositivosTests(TestCase):
    def setUp(self):
        oficina = UbicacionOficina.objects.create(id=1, nombre='Oficina aislada', codigo='aislada')
        for campo, (tipo, unidad) in SENSORES_V2.items():
            DispositivoIoT.objects.create(ubicacion_oficina=oficina, codigo=f'{PREFIJO}-{campo}',
                nombre=campo, tipo_sensor=tipo, unidad_medida=unidad, intervalo_segundos=5)
        anterior = timezone.now() - timedelta(days=1)
        DispositivoIoT.objects.filter(codigo__in=[f'{PREFIJO}-temperatura', f'{PREFIJO}-movimiento']).update(
            ultima_comunicacion=anterior)

    def dispositivos(self):
        return list(DispositivoIoT.objects.order_by('pk').values())

    def test_v2_conserva_todos_los_campos_y_deduplica(self):
        antes = self.dispositivos()
        primera = procesar(paquete(), actualizar_comunicacion=False)
        repetida = procesar(paquete(), actualizar_comunicacion=False)
        self.assertEqual(antes, self.dispositivos())
        self.assertEqual(len(antes), 4)
        self.assertEqual(MedicionAmbiental.objects.count(), 4)
        self.assertTrue(all(x['creada'] for x in primera['mediciones']))
        self.assertFalse(any(x['creada'] for x in repetida['mediciones']))
        self.assertTrue(all(m.origen_dato == 'SIMULADO' for m in MedicionAmbiental.objects.all()))
        self.assertEqual(AlertaAmbiental.objects.count(), 0)
        cambiado = paquete(); cambiado['lecturas']['humedad'] = 56
        with self.assertRaises(ValidationError):
            procesar(cambiado, actualizar_comunicacion=False)
        self.assertEqual(antes, self.dispositivos())
        self.assertEqual(MedicionAmbiental.objects.count(), 4)

    def test_flujo_normal_sigue_actualizando_comunicacion(self):
        antes = self.dispositivos()
        procesar(paquete())
        despues = self.dispositivos()
        self.assertTrue(all(x['ultima_comunicacion'] is not None for x in despues))
        self.assertTrue(all(a['ultima_comunicacion'] != b['ultima_comunicacion']
                            for a, b in zip(antes, despues)))

    def test_fallo_revierte_mediciones_y_conserva_dispositivos(self):
        from iot_ambiental.services.telemetria import registrar_medicion
        antes = self.dispositivos()
        llamadas = 0

        def fallar(**kwargs):
            nonlocal llamadas
            llamadas += 1
            if llamadas == 3:
                raise ValidationError('fallo inducido')
            return registrar_medicion(**kwargs)

        with patch('iot_ambiental.services.adaptador_mqtt.registrar_medicion', side_effect=fallar):
            with self.assertRaises(ValidationError):
                procesar(paquete(), actualizar_comunicacion=False)
        self.assertEqual(MedicionAmbiental.objects.count(), 0)
        self.assertEqual(antes, self.dispositivos())

    @override_settings(MQTT_MODE='secure', MQTT_HOST='localhost', MQTT_PORT=8883,
                       MQTT_TOPIC=TOPICO, MQTT_DEVICE=EMISOR, MQTT_DEVICE_PREFIX=PREFIJO,
                       MQTT_USERNAME='django_iic', MQTT_PASSWORD='test', MQTT_CA_FILE='test')
    def test_comando_controlado_conserva_dispositivos_y_confirma_entregas(self):
        antes = self.dispositivos()
        cliente = MagicMock()
        cliente.ack.return_value = 0
        mensaje = MagicMock(topic=TOPICO, payload=json.dumps(paquete()).encode(), qos=1, mid=7)
        cliente.loop_start.side_effect = lambda: [cliente.on_message(cliente, None, mensaje) for _ in range(10)]
        # La prueba usa la misma identidad que la oficina real, pero no debe
        # competir con el bloqueo del consumidor que está funcionando.
        with tempfile.TemporaryDirectory(prefix='iic-test-bloqueo-') as directorio, \
             patch('iot_ambiental.services.bloqueo_consumidor.tempfile.gettempdir', return_value=directorio), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.validar_configuracion', return_value=1), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.version_contrato', return_value=2), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.mqtt.Client', return_value=cliente), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.close_old_connections'):
            call_command('consumir_mqtt_ambiental', recuperar_bd=True, max_paquetes=10,
                         duracion_segundos=300, prueba_conservar_dispositivos=True)
        self.assertEqual(cliente.ack.call_count, 10)
        self.assertEqual(MedicionAmbiental.objects.count(), 4)
        self.assertEqual(antes, self.dispositivos())


@override_settings(MQTT_MODE='secure', MQTT_HOST='localhost', MQTT_PORT=8883,
                   MQTT_TOPIC=TOPICO, MQTT_DEVICE=EMISOR, MQTT_DEVICE_PREFIX=PREFIJO,
                   MQTT_USERNAME='django_iic', MQTT_PASSWORD='test', MQTT_CA_FILE='test')
class AlcanceControladoTests(SimpleTestCase):
    def test_rechaza_modo_no_acotado_zona_y_version_historica(self):
        casos = [
            (2, 1, {'recuperar_bd': True, 'max_paquetes': 10}),
            (2, 1, {'recuperar_bd': True, 'max_paquetes': 11, 'duracion_segundos': 300}),
            (2, 1, {'recuperar_bd': False, 'max_paquetes': 10, 'duracion_segundos': 300}),
            (2, 2, {'recuperar_bd': True, 'max_paquetes': 10, 'duracion_segundos': 300}),
            (1, 1, {'recuperar_bd': True, 'max_paquetes': 10, 'duracion_segundos': 300}),
        ]
        for version, ubicacion, opciones in casos:
            with self.subTest(version=version, ubicacion=ubicacion, opciones=opciones), \
                 patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.validar_configuracion', return_value=ubicacion), \
                 patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.version_contrato', return_value=version), \
                 patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.mqtt.Client') as cliente:
                with self.assertRaisesMessage(CommandError, 'requiere la prueba piloto V2 acotada'):
                    call_command('consumir_mqtt_ambiental', prueba_conservar_dispositivos=True, **opciones)
                cliente.assert_not_called()

    def test_v1_no_admite_excepcion_de_conservacion(self):
        with self.assertRaisesMessage(ValidationError, 'solo está disponible para V2'):
            procesar_paquete(b'{}', 'test', topico_autorizado='test', emisor='ESP32',
                             prefijo='test', zona_id=1, version_contrato=1,
                             actualizar_comunicacion=False)
