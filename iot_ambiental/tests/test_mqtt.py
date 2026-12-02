import json
from io import StringIO
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from unittest.mock import MagicMock

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.db import connection, close_old_connections
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from iot_ambiental.models import AlertaAmbiental, DispositivoIoT, MedicionAmbiental, ReglaAlertaAmbiental, ZonaProyecto
from iot_ambiental.services.adaptador_mqtt import SENSORES, procesar_paquete
from iot_ambiental.services.configuracion_mqtt import validar_configuracion
from proyectos.models import Proyecto


class MQTTTests(TestCase):
    def setUp(self):
        proyecto = Proyecto.objects.create(nombre='Demo', ubicacion='Lima', fecha_inicio=date(2026, 1, 1))
        self.zona = ZonaProyecto.objects.create(proyecto=proyecto, nombre='Demo', codigo='demo')
        for campo, (tipo, unidad) in SENSORES.items():
            DispositivoIoT.objects.create(zona=self.zona, codigo='demo-' + campo, nombre=campo,
                                         tipo_sensor=tipo, unidad_medida=unidad, intervalo_segundos=5)
        self.datos = {'simulado': True, 'dispositivo': 'ESP32', 'boot_id': 'a' * 32, 'secuencia': 1,
                      'tiempo_ms': 1000, 'escenario': 'normal', 'temperatura': 26.84,
                      'humedad': 68.31, 'pm25': 27.32, 'pm10': 78.69, 'ruido': 62.46}

    def procesar(self, datos=None, topico='demo/topic', payload=None):
        return procesar_paquete(payload if payload is not None else json.dumps(datos or self.datos).encode(), topico,
            topico_autorizado='demo/topic', emisor='ESP32', zona_id=self.zona.pk, prefijo='demo')

    def test_cinco_y_duplicado_alerta(self):
        ReglaAlertaAmbiental.objects.create(zona=self.zona, tipo_sensor='TEMPERATURA',
                                             umbral_maximo=Decimal('25'), severidad='ALTA')
        primera = self.procesar()
        segunda = self.procesar()
        self.assertEqual(MedicionAmbiental.objects.count(), 5)
        self.assertEqual(AlertaAmbiental.objects.count(), 1)
        self.assertTrue(all(x['creada'] for x in primera['mediciones']))
        self.assertTrue(all(not x['creada'] for x in segunda['mediciones']))
        self.assertEqual({m.fecha_medicion for m in MedicionAmbiental.objects.all()}.__len__(), 1)
        self.assertTrue(all(m.origen_dato == 'SIMULADO' for m in MedicionAmbiental.objects.all()))

    def test_conflicto_y_nuevo_arranque(self):
        self.procesar()
        datos = dict(self.datos, ruido=90)
        with self.assertRaises(ValidationError):
            self.procesar(datos)
        self.assertEqual(MedicionAmbiental.objects.count(), 5)
        datos['boot_id'] = 'b' * 32
        self.procesar(datos)
        self.assertEqual(MedicionAmbiental.objects.count(), 10)

    def test_json_campos_y_origen(self):
        invalidos = [b'{', b'x' * 4097, b'{"a":1,"a":2}', b'[]']
        for payload in invalidos:
            with self.subTest(payload=payload[:20]), self.assertRaises(ValidationError):
                self.procesar(payload=payload)
        for cambios in ({'simulado': False}, {'dispositivo': 'otro'}, {'boot_id': 'mal'},
                        {'secuencia': True}, {'tiempo_ms': -1}, {'ruido': '55'}, {'pm25': -1},
                        {'humedad': 101}, {'temperatura': float('nan')}):
            with self.subTest(cambios=cambios), self.assertRaises(ValidationError):
                self.procesar(dict(self.datos, **cambios))
        incompleto = self.datos.copy()
        del incompleto['pm10']
        with self.assertRaises(ValidationError):
            self.procesar(incompleto)
        with self.assertRaises(ValidationError):
            self.procesar(topico='otro')
        self.assertEqual(MedicionAmbiental.objects.count(), 0)

    def test_dispositivos_y_zona(self):
        DispositivoIoT.objects.filter(codigo='demo-ruido').delete()
        with self.assertRaises(ValidationError):
            self.procesar()
        self.assertEqual(MedicionAmbiental.objects.count(), 0)
        DispositivoIoT.objects.filter(codigo='demo-pm10').update(unidad_medida='mal')
        with self.assertRaises(ValidationError):
            self.procesar()

    def test_reversion_fallo_servicio(self):
        from iot_ambiental.services.telemetria import registrar_medicion
        llamadas = 0
        def falla(**kwargs):
            nonlocal llamadas
            llamadas += 1
            if llamadas == 4:
                raise ValidationError('fallo')
            return registrar_medicion(**kwargs)
        with patch('iot_ambiental.services.adaptador_mqtt.registrar_medicion', side_effect=falla):
            with self.assertRaises(ValidationError):
                self.procesar()
        self.assertEqual(MedicionAmbiental.objects.count(), 0)

    def test_fechas(self):
        self.procesar(dict(self.datos, fecha_medicion='2026-01-01T00:00:00Z'))
        medicion = MedicionAmbiental.objects.first()
        self.assertEqual(medicion.fecha_medicion.year, 2026)
        self.assertNotEqual(medicion.fecha_medicion, medicion.fecha_recepcion)
        self.assertEqual(medicion.metadatos['tiempo_ms'], 1000)
        self.procesar(dict(self.datos, fecha_medicion='2026-01-01T00:00:00Z'))

    @override_settings(MQTT_MODE='demo', MQTT_DEMO_ENABLED=False, MQTT_HOST='broker.emqx.io',
                       MQTT_TOPIC='demo/topic', MQTT_DEVICE='ESP32', MQTT_DEVICE_PREFIX='demo', MQTT_ZONE_ID='1')
    def test_demo_no_habilitado_por_defecto(self):
        with self.assertRaises(ImproperlyConfigured):
            validar_configuracion()

    @override_settings(MQTT_MODE='demo', MQTT_DEMO_ENABLED=True, IOT_DEMO_ISOLATED_SETTINGS=True,
                       MQTT_HOST='broker.emqx.io', MQTT_PORT=1883, MQTT_TOPIC='demo/topic',
                       MQTT_DEVICE='ESP32', MQTT_DEVICE_PREFIX='demo', MQTT_ZONE_ID='1')
    def test_conexion_reconexion_y_qos(self):
        cliente = MagicMock()
        cliente.ack.return_value = 0
        cliente.subscribe.return_value = (0, 1)
        motivo = MagicMock(is_failure=False)
        def bucle(**kwargs):
            cliente.on_connect(cliente, None, None, motivo, None)
            cliente.on_disconnect(cliente, None, None, 'desconectado', None)
            cliente.on_connect(cliente, None, None, motivo, None)
            mensaje = MagicMock(topic='demo/topic', payload=json.dumps(self.datos).encode(), qos=0, mid=1)
            cliente.on_message(cliente, None, mensaje)
            cliente.ack.assert_not_called()
            mensaje.qos = 1
            cliente.on_message(cliente, None, mensaje)
        cliente.loop_forever.side_effect = bucle
        with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.mqtt.Client', return_value=cliente), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.close_old_connections'):
            with self.settings(MQTT_ZONE_ID=str(self.zona.pk)):
                call_command('consumir_mqtt_ambiental')
        self.assertEqual(cliente.subscribe.call_count, 2)
        cliente.ack.assert_called_once_with(1, 1)
        self.assertEqual(MedicionAmbiental.objects.count(), 5)

    @override_settings(IOT_DEMO_ISOLATED_SETTINGS=True)
    def test_provision_seca_y_confirmada_idempotente(self):
        proyecto = self.zona.proyecto
        opciones = {'proyecto_id': proyecto.pk, 'zona': 'otra-demo', 'prefijo': 'otra', 'stdout': StringIO()}
        call_command('provisionar_iot_demo', dry_run=True, **opciones)
        self.assertFalse(ZonaProyecto.objects.filter(codigo='otra-demo').exists())
        call_command('provisionar_iot_demo', confirmar=True, **opciones)
        call_command('provisionar_iot_demo', confirmar=True, **opciones)
        self.assertEqual(DispositivoIoT.objects.filter(codigo__startswith='otra-').count(), 5)


class ConcurrenciaPostgresTests(TransactionTestCase):
    @skipUnless(connection.vendor == 'postgresql', 'Requiere PostgreSQL desechable')
    def test_reentrega_concurrente(self):
        proyecto = Proyecto.objects.create(nombre='Concurrente', ubicacion='Lima', fecha_inicio=date(2026, 1, 1))
        zona = ZonaProyecto.objects.create(proyecto=proyecto, nombre='Demo', codigo='concurrente')
        for campo, (tipo, unidad) in SENSORES.items():
            DispositivoIoT.objects.create(zona=zona, codigo='conc-' + campo, nombre=campo,
                tipo_sensor=tipo, unidad_medida=unidad, intervalo_segundos=5)
        datos = {'simulado': True, 'dispositivo': 'ESP32', 'boot_id': 'b' * 32, 'secuencia': 1,
                 'tiempo_ms': 1, 'escenario': 'normal', 'temperatura': 23, 'humedad': 50,
                 'pm25': 10, 'pm10': 20, 'ruido': 40}
        barrera = Barrier(2)
        def ejecutar():
            close_old_connections()
            try:
                barrera.wait(timeout=10)
                return procesar_paquete(json.dumps(datos).encode(), 'demo', topico_autorizado='demo',
                                        emisor='ESP32', zona_id=zona.pk, prefijo='conc')
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as ejecutor:
            resultados = list(ejecutor.map(lambda _: ejecutar(), range(2)))
        self.assertEqual(MedicionAmbiental.objects.count(), 5)
        self.assertEqual(sorted(sum(m['creada'] for m in r['mediciones']) for r in resultados), [0, 5])
