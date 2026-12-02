"""Verificaciones sin migraciones, exclusivamente en SQLite en memoria."""
import json
import time
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import RequestFactory
from iot_ambiental.models import (AlertaAmbiental, DispositivoIoT, EstadoEstacionOficina, MedicionAmbiental,
                                 PaqueteOficina, ReglaAlertaAmbiental, UbicacionOficina, ZonaProyecto)
from proyectos.models import Proyecto
from iot_ambiental.services.telemetria_v3 import procesar_v3, procesar_v4
from iot_ambiental.services.receptor_estado import guardar_estado
from iot_ambiental.views import smart_office_datos


def usuario_autorizado():
    return SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=True, is_staff=True,
                           perfil=SimpleNamespace(activo=True, rol='administrador', acceso_interno_autorizado=True))


class V3Aislado(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if connection.vendor != 'sqlite' or connection.settings_dict['NAME'] != ':memory:':
            raise RuntimeError('Solo SQLite en memoria.')
        with connection.schema_editor() as schema:
            for model in (Proyecto, ZonaProyecto, UbicacionOficina, DispositivoIoT, MedicionAmbiental, ReglaAlertaAmbiental,
                          AlertaAmbiental, PaqueteOficina, EstadoEstacionOficina):
                schema.create_model(model)
        connection.disable_constraint_checking()
        office = UbicacionOficina.objects.create(id=1, nombre='Oficina', codigo='iic-smart-office')
        for key, kind, unit in [('temperatura','TEMPERATURA','°C'), ('humedad','HUMEDAD','%'),
                                ('iluminacion','ILUMINACION','%'), ('movimiento','MOVIMIENTO','estado')]:
            DispositivoIoT.objects.create(ubicacion_oficina=office, codigo='esp32-smart-office-01-'+key, nombre=key,
                                          tipo_sensor=kind, unidad_medida=unit, intervalo_segundos=5)

    def setUp(self):
        AlertaAmbiental.objects.all().delete()
        MedicionAmbiental.objects.all().delete()
        PaqueteOficina.objects.all().delete()
        EstadoEstacionOficina.objects.all().delete()

    def setUp(self):
        AlertaAmbiental.objects.all().delete()
        MedicionAmbiental.objects.all().delete()
        PaqueteOficina.objects.all().delete()
        EstadoEstacionOficina.objects.all().delete()

    def paquete(self):
        return {'version': 3, 'simulado': True, 'dispositivo': 'ESP32-SMART-OFFICE-01', 'boot_id': uuid.uuid4().hex,
                'secuencia': 1, 'tiempo_ms': 5000, 'captura_unix': int(time.time()),
                'lecturas': {'temperatura': 24, 'humedad': 55, 'iluminacion': 75, 'movimiento': 1},
                'estado_lecturas': dict.fromkeys(('temperatura','humedad','iluminacion','movimiento'), 'ok'),
                'buzzer_activo': False}

    def procesar(self, data):
        return procesar_v3(json.dumps(data).encode(), 'tele', topico_autorizado='tele',
                           emisor='ESP32-SMART-OFFICE-01', prefijo='esp32-smart-office-01', ubicacion_oficina_id=1)

    def test_parcial_idempotencia_y_conflicto(self):
        p = self.paquete(); p['lecturas']['temperatura'] = None; p['estado_lecturas']['temperatura'] = 'fallo'
        antes = list(DispositivoIoT.objects.order_by('pk').values())
        original = self.procesar(p); self.assertEqual(len(original['mediciones']), 3)
        self.assertEqual(self.procesar(p)['mediciones'], [])
        p['lecturas']['humedad'] = 56
        with self.assertRaises(ValidationError): self.procesar(p)
        self.assertEqual(antes, list(DispositivoIoT.objects.order_by('pk').values()))
        self.assertTrue(all(m.origen_dato == 'SIMULADO' for m in MedicionAmbiental.objects.all()))

    def test_estado_retenido_online_y_lwt(self):
        now = int(time.time()); boot = uuid.uuid4().hex
        d = {'version':1, 'simulado':True, 'dispositivo':'ESP32-SMART-OFFICE-01', 'boot_id':boot, 'estado':'ONLINE',
             'emision_unix':now, 'captura_unix':now, 'secuencia_telemetria':1, 'captura_telemetria_unix':now,
             'estado_lecturas':dict.fromkeys(('temperatura','humedad','iluminacion','movimiento'), 'ok')}
        def guardar(data, retained=False):
            guardar_estado(json.dumps(data).encode(), 'estado', autorizado='estado', emisor='ESP32-SMART-OFFICE-01', oficina_id=1, retenido=retained)
        guardar(d, True); self.assertFalse(EstadoEstacionOficina.objects.exists())
        guardar(d); self.assertEqual(EstadoEstacionOficina.objects.get().estado, 'ONLINE')
        offline = {k:d[k] for k in ('version','simulado','dispositivo','boot_id')}; offline['estado']='OFFLINE'
        guardar(offline); self.assertEqual(EstadoEstacionOficina.objects.get().estado, 'OFFLINE')
        guardar(d); self.assertEqual(EstadoEstacionOficina.objects.get().estado, 'OFFLINE')

    def test_v3_llega_al_dashboard_correlacionado(self):
        p = self.paquete(); self.procesar(p); now = int(time.time())
        d = {'version':1, 'simulado':True, 'dispositivo':p['dispositivo'], 'boot_id':p['boot_id'], 'estado':'ONLINE',
             'emision_unix':now, 'captura_unix':now, 'secuencia_telemetria':1,
             'captura_telemetria_unix':p['captura_unix'], 'estado_lecturas':p['estado_lecturas']}
        guardar_estado(json.dumps(d).encode(), 'estado', autorizado='estado', emisor=p['dispositivo'], oficina_id=1, retenido=False)
        req = RequestFactory().get('/iot-ambiental/smart-office/datos/', HTTP_HOST='localhost')
        req.user = usuario_autorizado()
        with patch.dict('os.environ', {'SMART_OFFICE_ESTADO_HABILITADO':'1'}):
            result = json.loads(smart_office_datos(req).content)
        self.assertEqual(result['conexion_mqtt'], 'ONLINE')
        self.assertEqual([x['estado_sensor'] for x in result['sensores']], ['EN_VIVO']*4)

    def test_captura_reciente_sin_canal_de_estado(self):
        p = self.paquete(); self.procesar(p)
        req = RequestFactory().get('/iot-ambiental/smart-office/datos/', HTTP_HOST='localhost')
        req.user = usuario_autorizado()
        with patch.dict('os.environ', {'SMART_OFFICE_ESTADO_HABILITADO': '0'}):
            result = json.loads(smart_office_datos(req).content)
        self.assertEqual(result['conexion_mqtt'], 'RECIBIENDO')
        self.assertEqual([x['estado_sensor'] for x in result['sensores']], ['EN_VIVO'] * 4)
        self.assertTrue(all(x['ultima']['captura_verificada'] for x in result['sensores']))

    def test_reentrega_antigua_no_se_presenta_como_en_vivo(self):
        p = self.paquete(); p['captura_unix'] -= 60; self.procesar(p)
        req = RequestFactory().get('/iot-ambiental/smart-office/datos/', HTTP_HOST='localhost')
        req.user = usuario_autorizado()
        with patch.dict('os.environ', {'SMART_OFFICE_ESTADO_HABILITADO': '0'}):
            result = json.loads(smart_office_datos(req).content)
        self.assertEqual(result['conexion_mqtt'], 'RECIBIENDO_CON_RETRASO')
        self.assertTrue(all(x['estado_sensor'] != 'EN_VIVO' for x in result['sensores']))

    def test_v4_actualidad_con_reloj_de_simulador_atrasado(self):
        p = self.paquete(); p.update(version=4, desafio='a' * 32, captura_unix=int(time.time()) - 120)
        procesar_v4(json.dumps(p).encode(), 'tele', topico_autorizado='tele',
                    emisor='ESP32-SMART-OFFICE-01', prefijo='esp32-smart-office-01',
                    ubicacion_oficina_id=1, desafio_emitido=time.time())
        req = RequestFactory().get('/iot-ambiental/smart-office/datos/?solo_actual=1', HTTP_HOST='localhost')
        req.user = usuario_autorizado()
        with patch.dict('os.environ', {'SMART_OFFICE_ESTADO_HABILITADO': '0'}):
            result = json.loads(smart_office_datos(req).content)
        self.assertEqual(result['conexion_mqtt'], 'RECIBIENDO')
        self.assertTrue(all(s['estado_sensor'] == 'EN_VIVO' for s in result['sensores']))
        self.assertTrue(all(s['ultima']['actualidad_verificada'] for s in result['sensores']))
        self.assertTrue(all(not s['ultima']['captura_verificada'] for s in result['sensores']))
        self.assertTrue(all('historial' not in s for s in result['sensores']))
        self.assertNotIn('alertas', result)

    def test_v4_sin_desafio_no_inventa_actualidad(self):
        p = self.paquete(); p.update(version=4, desafio='a' * 32)
        procesar_v4(json.dumps(p).encode(), 'tele', topico_autorizado='tele',
                    emisor='ESP32-SMART-OFFICE-01', prefijo='esp32-smart-office-01', ubicacion_oficina_id=1)
        req = RequestFactory().get('/iot-ambiental/smart-office/datos/?solo_actual=1', HTTP_HOST='localhost')
        req.user = usuario_autorizado()
        with patch.dict('os.environ', {'SMART_OFFICE_ESTADO_HABILITADO': '0'}):
            result = json.loads(smart_office_datos(req).content)
        self.assertEqual(result['conexion_mqtt'], 'RECIBIENDO_CON_RETRASO')
        self.assertTrue(all(s['estado_sensor'] != 'EN_VIVO' for s in result['sensores']))
