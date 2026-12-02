import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless
from unittest.mock import MagicMock, patch

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management import call_command, CommandError
from django.db import DatabaseError, close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings

from iot_ambiental.models import (AlertaAmbiental, DispositivoIoT, MedicionAmbiental,
                                  ReglaAlertaAmbiental, UbicacionOficina)
from iot_ambiental.services.adaptador_mqtt import SENSORES_V2, procesar_paquete
from iot_ambiental.services.configuracion_mqtt import validar_configuracion
from iot_ambiental.services.validacion import validar_valor


def mensaje():
    return {'version': 2, 'simulado': True, 'dispositivo': 'ESP32-OFFICE', 'boot_id': 'a' * 32,
            'secuencia': 22, 'tiempo_ms': 118602,
            'lecturas': {'temperatura': 26.84, 'humedad': 68.31, 'iluminacion': 72.5, 'movimiento': 1},
            'estado_lecturas': {'temperatura': 'ok', 'humedad': 'ok', 'iluminacion': 'ok', 'movimiento': 'ok'},
            'buzzer_activo': False}


def crear_dispositivos(oficina, prefijo='office'):
    for campo, (tipo, unidad) in SENSORES_V2.items():
        DispositivoIoT.objects.create(ubicacion_oficina=oficina, codigo=f'{prefijo}-{campo}',
            nombre=campo, tipo_sensor=tipo, unidad_medida=unidad, intervalo_segundos=5)


def procesar(datos, oficina, prefijo='office', **cambios):
    args = {'topico_autorizado': 'office/topic', 'emisor': 'ESP32-OFFICE',
            'ubicacion_oficina_id': oficina.pk, 'prefijo': prefijo, 'version_contrato': 2}
    args.update(cambios)
    return procesar_paquete(json.dumps(datos).encode(), 'office/topic', **args)


class MQTTV2Tests(TestCase):
    def setUp(self):
        self.oficina = UbicacionOficina.objects.create(nombre='Oficina', codigo='oficina')
        self.otra = UbicacionOficina.objects.create(nombre='Otra', codigo='otra')
        crear_dispositivos(self.oficina)

    def test_cuatro_mediciones_duplicado_y_alerta_aislada(self):
        regla = ReglaAlertaAmbiental.objects.create(ubicacion_oficina=self.oficina,
            tipo_sensor='ILUMINACION', umbral_minimo=Decimal('80'), severidad='ALTA')
        ReglaAlertaAmbiental.objects.create(ubicacion_oficina=self.otra,
            tipo_sensor='ILUMINACION', umbral_minimo=Decimal('80'), severidad='ALTA')
        ReglaAlertaAmbiental.objects.create(ubicacion_oficina=self.oficina,
            tipo_sensor='MOVIMIENTO', umbral_maximo=Decimal('0'), severidad='MEDIA')
        primera = procesar(mensaje(), self.oficina)
        segunda = procesar(mensaje(), self.oficina)
        self.assertEqual(MedicionAmbiental.objects.count(), 4)
        self.assertTrue(all(m['creada'] for m in primera['mediciones']))
        self.assertTrue(all(not m['creada'] for m in segunda['mediciones']))
        mediciones = {m.dispositivo.tipo_sensor: m for m in MedicionAmbiental.objects.select_related('dispositivo')}
        self.assertEqual({k: v.unidad_medida for k, v in mediciones.items()},
                         {'TEMPERATURA': '°C', 'HUMEDAD': '%', 'ILUMINACION': '%', 'MOVIMIENTO': 'estado'})
        self.assertEqual(len({m.fecha_medicion for m in mediciones.values()}), 1)
        self.assertTrue(all(m.origen_dato == 'SIMULADO' and m.metadatos['buzzer_activo'] is False for m in mediciones.values()))
        self.assertEqual(AlertaAmbiental.objects.count(), 2)
        self.assertEqual(regla.alertas.get().medicion_id, mediciones['ILUMINACION'].pk)
        self.assertFalse(AlertaAmbiental.objects.filter(regla__ubicacion_oficina=self.otra).exists())

    def test_rechaza_json_claves_tipos_estados_y_rangos(self):
        for campo, valor in [('temperatura', 81), ('humedad', 101), ('iluminacion', -1),
                             ('iluminacion', 101), ('movimiento', 0.5), ('movimiento', True),
                             ('movimiento', 1.0), ('temperatura', None), ('humedad', '50')]:
            data = mensaje(); data['lecturas'][campo] = valor
            with self.subTest(campo=campo, valor=valor), self.assertRaises(ValidationError):
                procesar(data, self.oficina)
        for campo, valor in [('version', True), ('version', 1), ('simulado', False),
                             ('dispositivo', 'intruso'), ('boot_id', 'incorrecto'), ('secuencia', -1),
                             ('tiempo_ms', True), ('buzzer_activo', 1), ('oficina', 3)]:
            data = mensaje(); data[campo] = valor
            with self.subTest(campo=campo), self.assertRaises(ValidationError):
                procesar(data, self.oficina)
        data = mensaje(); data['estado_lecturas']['temperatura'] = 'error'; data['lecturas']['temperatura'] = None
        with self.assertRaises(ValidationError): procesar(data, self.oficina)
        data = mensaje(); del data['lecturas']['humedad']
        with self.assertRaises(ValidationError): procesar(data, self.oficina)
        with self.assertRaises(ValidationError):
            procesar_paquete(b'{"version":2,"version":2}', 'office/topic', topico_autorizado='office/topic',
                emisor='ESP32-OFFICE', ubicacion_oficina_id=self.oficina.pk, prefijo='office', version_contrato=2)
        self.assertEqual(MedicionAmbiental.objects.count(), 0)

    def test_conflictos_reinicio_y_secuencia(self):
        procesar(mensaje(), self.oficina)
        for cambio in ('valor', 'buzzer', 'tiempo'):
            data = mensaje()
            if cambio == 'valor': data['lecturas']['movimiento'] = 0
            if cambio == 'buzzer': data['buzzer_activo'] = True
            if cambio == 'tiempo': data['tiempo_ms'] += 1
            with self.subTest(cambio=cambio), self.assertRaises(ValidationError):
                procesar(data, self.oficina)
        self.assertEqual(MedicionAmbiental.objects.count(), 4)
        data = mensaje(); data['boot_id'] = 'b' * 32
        procesar(data, self.oficina)
        data['secuencia'] += 1
        procesar(data, self.oficina)
        self.assertEqual(MedicionAmbiental.objects.count(), 12)

    def test_identidad_topico_ubicacion_inactiva_y_dispositivos(self):
        for cambios in ({'topico_autorizado': 'otro'}, {'emisor': 'otro'}, {'ubicacion_oficina_id': self.otra.pk},
                        {'ubicacion_oficina_id': 99999}):
            with self.subTest(cambios=cambios), self.assertRaises(ValidationError):
                procesar(mensaje(), self.oficina, **cambios)
        self.oficina.activa = False; self.oficina.save()
        with self.assertRaises(ValidationError): procesar(mensaje(), self.oficina)
        self.oficina.activa = True; self.oficina.save()
        DispositivoIoT.objects.filter(codigo='office-iluminacion').update(unidad_medida='dB')
        with self.assertRaises(ValidationError): procesar(mensaje(), self.oficina)
        self.assertEqual(MedicionAmbiental.objects.count(), 0)

    def test_transaccion_revierte_las_cuatro(self):
        from iot_ambiental.services.telemetria import registrar_medicion
        llamadas = 0
        def falla(**kwargs):
            nonlocal llamadas
            llamadas += 1
            if llamadas == 4: raise ValidationError('fallo')
            return registrar_medicion(**kwargs)
        with patch('iot_ambiental.services.adaptador_mqtt.registrar_medicion', side_effect=falla):
            with self.assertRaises(ValidationError): procesar(mensaje(), self.oficina)
        self.assertEqual(MedicionAmbiental.objects.count(), 0)

    def test_no_confunde_versiones_y_movimiento_discreto(self):
        with self.assertRaises(ValidationError):
            procesar_paquete(json.dumps(mensaje()).encode(), 'office/topic', topico_autorizado='office/topic',
                             emisor='ESP32-OFFICE', zona_id=1, prefijo='office')
        antiguo = {'simulado': True, 'dispositivo': 'ESP32-OFFICE', 'boot_id': 'a' * 32,
                   'secuencia': 22, 'tiempo_ms': 118602, 'escenario': 'normal',
                   'temperatura': 26.84, 'humedad': 68.31, 'pm25': 20, 'pm10': 30, 'ruido': 50}
        with self.assertRaises(ValidationError): procesar(antiguo, self.oficina)
        with self.assertRaises(ValidationError): validar_valor('MOVIMIENTO', Decimal('0.5'))
        self.assertEqual(validar_valor('MOVIMIENTO', 0), Decimal('0'))

    def test_estaciones_distintas_en_oficinas_distintas(self):
        crear_dispositivos(self.otra, 'office-b')
        primero = procesar(mensaje(), self.oficina)
        datos = mensaje(); datos['dispositivo'] = 'ESP32-OFFICE-B'
        segundo = procesar(datos, self.otra, prefijo='office-b', emisor='ESP32-OFFICE-B')
        self.assertNotEqual(primero['paquete'], segundo['paquete'])
        self.assertEqual(MedicionAmbiental.objects.filter(dispositivo__ubicacion_oficina=self.oficina).count(), 4)
        self.assertEqual(MedicionAmbiental.objects.filter(dispositivo__ubicacion_oficina=self.otra).count(), 4)

    def test_medicion_y_dispositivo_deben_coincidir(self):
        procesar(mensaje(), self.oficina)
        medicion = MedicionAmbiental.objects.get(dispositivo__codigo='office-temperatura')
        otro = DispositivoIoT.objects.get(codigo='office-humedad')
        regla = ReglaAlertaAmbiental.objects.create(ubicacion_oficina=self.oficina,
            tipo_sensor='HUMEDAD', umbral_maximo=Decimal('50'), severidad='ALTA')
        alerta = AlertaAmbiental(regla=regla, medicion=medicion, dispositivo=otro, severidad='ALTA', mensaje='x')
        with self.assertRaises(ValidationError): alerta.full_clean()

    @override_settings(MQTT_MODE='demo', MQTT_DEMO_ENABLED=True, IOT_DEMO_ISOLATED_SETTINGS=True,
                       MQTT_HOST='broker.emqx.io', MQTT_PORT=1883, MQTT_TOPIC='office/topic',
                       MQTT_DEVICE='ESP32-OFFICE', MQTT_DEVICE_PREFIX='office', MQTT_ZONE_ID='')
    def test_consumidor_v2_confirma_invalido_y_no_confirma_fallo_bd(self):
        cliente = MagicMock()
        cliente.ack.return_value = 0
        msg = MagicMock(topic='office/topic', payload=b'{}', qos=1, mid=7)
        def bucle(**kwargs):
            cliente.on_message(cliente, None, msg)
            cliente.ack.assert_called_once_with(7, 1)
            cliente.ack.reset_mock()
            with patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.procesar_paquete',
                       side_effect=DatabaseError('desconexion')):
                cliente.on_message(cliente, None, msg)
            cliente.ack.assert_not_called()
        cliente.loop_forever.side_effect = bucle
        with patch.dict('os.environ', {'MQTT_CONTRACT_VERSION': '2', 'MQTT_OFFICE_ID': str(self.oficina.pk)}), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.mqtt.Client', return_value=cliente), \
             patch('iot_ambiental.management.commands.consumir_mqtt_ambiental.close_old_connections'):
            with self.assertRaises(CommandError): call_command('consumir_mqtt_ambiental')

    @override_settings(MQTT_MODE='demo', MQTT_DEMO_ENABLED=True, IOT_DEMO_ISOLATED_SETTINGS=True,
                       MQTT_HOST='broker.emqx.io', MQTT_PORT=1883, MQTT_TOPIC='office/topic',
                       MQTT_DEVICE='ESP32-OFFICE', MQTT_DEVICE_PREFIX='office', MQTT_ZONE_ID='')
    def test_configuracion_v2_explicita(self):
        with patch.dict('os.environ', {'MQTT_CONTRACT_VERSION': '2', 'MQTT_OFFICE_ID': str(self.oficina.pk)}):
            self.assertEqual(validar_configuracion(), self.oficina.pk)
        with patch.dict('os.environ', {'MQTT_CONTRACT_VERSION': '2', 'MQTT_OFFICE_ID': ''}):
            with self.assertRaises(ImproperlyConfigured): validar_configuracion()


class ConcurrenciaV2Tests(TransactionTestCase):
    @skipUnless(connection.vendor == 'postgresql', 'Requiere PostgreSQL aislado')
    def test_paquete_concurrente(self):
        oficina = UbicacionOficina.objects.create(nombre='Concurrente', codigo='concurrente')
        crear_dispositivos(oficina)
        barrera = Barrier(2)
        def ejecutar(_):
            close_old_connections()
            try:
                barrera.wait(timeout=10)
                return procesar(mensaje(), oficina)
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultados = list(pool.map(ejecutar, range(2)))
        self.assertEqual(MedicionAmbiental.objects.count(), 4)
        self.assertEqual(sorted(sum(m['creada'] for m in r['mediciones']) for r in resultados), [0, 4])
