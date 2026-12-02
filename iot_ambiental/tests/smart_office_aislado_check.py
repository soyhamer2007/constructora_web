"""Ejecutar solo con SQLite en memoria y tablas creadas mediante schema_editor."""
import json
import unittest
import uuid
from datetime import timedelta
from types import SimpleNamespace

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import RequestFactory
from django.utils import timezone

from iot_ambiental.models import (AlertaAmbiental, DispositivoIoT, MedicionAmbiental,
                                 ReglaAlertaAmbiental, UbicacionOficina)
from iot_ambiental.views import smart_office_datos


class SmartOfficeAisladoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if connection.vendor != 'sqlite' or connection.settings_dict['NAME'] != ':memory:':
            raise RuntimeError('Estas pruebas requieren exclusivamente SQLite en memoria.')
        connection.disable_constraint_checking()
        with connection.schema_editor() as schema:
            for model in (UbicacionOficina, DispositivoIoT, MedicionAmbiental, ReglaAlertaAmbiental, AlertaAmbiental):
                schema.create_model(model)
        connection.disable_constraint_checking()
        cls.office = UbicacionOficina.objects.create(id=1, codigo='iic-smart-office', nombre='IIC SMART OFFICE')
        other = UbicacionOficina.objects.create(id=2, codigo='otra-oficina', nombre='Otra')
        cls.devices = []
        now = timezone.now()
        for key, kind, unit in [('temperatura', 'TEMPERATURA', '°C'), ('humedad', 'HUMEDAD', '%'),
                                ('iluminacion', 'ILUMINACION', '%'), ('movimiento', 'MOVIMIENTO', 'estado')]:
            device = DispositivoIoT.objects.create(ubicacion_oficina=cls.office, codigo='esp32-smart-office-01-'+key,
                nombre=key, tipo_sensor=kind, unidad_medida=unit, intervalo_segundos=5)
            cls.devices.append(device)
            MedicionAmbiental.objects.bulk_create([MedicionAmbiental(dispositivo=device, identificador_evento=uuid.uuid4(),
                valor=(i % 2 if key == 'movimiento' else i + 20), unidad_medida=unit,
                fecha_medicion=now-timedelta(minutes=10-i), fecha_recepcion=now-timedelta(minutes=10-i)) for i in range(10)])
        outsider = DispositivoIoT.objects.create(ubicacion_oficina=other, codigo='fuera', nombre='fuera',
            tipo_sensor='TEMPERATURA', unidad_medida='°C', intervalo_segundos=5)
        MedicionAmbiental.objects.create(dispositivo=outsider, identificador_evento=uuid.uuid4(), valor=50,
            unidad_medida='°C', fecha_medicion=now, fecha_recepcion=now)
        cls.factory = RequestFactory()
        cls.allowed = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=True, is_staff=True,
            perfil=SimpleNamespace(activo=True, rol='administrador', acceso_interno_autorizado=True))
        cls.denied = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=False,
            perfil=SimpleNamespace(activo=True, rol='rrhh'),
            solicitud_registro=SimpleNamespace(estado='aprobado', correo_verificado=True))

    def get(self, user=None, query=''):
        request = self.factory.get('/iot-ambiental/smart-office/datos/' + query, HTTP_HOST='localhost')
        request.user = user or self.allowed
        return smart_office_datos(request)

    def test_lecturas_y_aislamiento(self):
        payload = json.loads(self.get().content)
        self.assertEqual([s['total'] for s in payload['sensores']], [10]*4)
        self.assertTrue(all(s['limite_antiguedad_segundos'] == 30 for s in payload['sensores']))
        self.assertTrue(all(s['edad_recepcion_segundos'] > 30 and s['conexion_mqtt'] == 'NO_VERIFICADO' for s in payload['sensores']))
        self.assertEqual(sum(len(s['historial']) for s in payload['sensores']), 40)
        self.assertEqual([s['ultima']['valor'] for s in payload['sensores']], ['29.000', '29.000', '29.000', '1.000'])
        self.assertTrue(all(s['ultima']['origen'] == 'SIMULADO' for s in payload['sensores']))
        self.assertEqual(payload['alertas'], [])

    def test_permisos_y_filtro(self):
        with self.assertRaises(PermissionDenied): self.get(self.denied)
        anonymous = SimpleNamespace(is_authenticated=False)
        self.assertEqual(self.get(anonymous).status_code, 302)
        self.assertEqual(self.get(query='?periodo=invalido').status_code, 400)
        self.assertEqual(self.get(query='?periodo=24h').status_code, 200)

    def test_una_lectura_nueva_aparece_en_la_siguiente_consulta(self):
        device = self.devices[0]
        now = timezone.now()
        MedicionAmbiental.objects.create(dispositivo=device, identificador_evento=uuid.uuid4(),
            valor=31, unidad_medida='°C', fecha_medicion=now, fecha_recepcion=now)
        response = json.loads(self.get().content)
        result = response['sensores'][0]
        self.assertEqual(result['ultima']['valor'], '31.000')
        self.assertEqual(result['total'], 11)
        self.assertEqual(response['conexion_mqtt'], 'RECIBIENDO_CON_RETRASO')
        self.assertEqual(result['estado_sensor'], 'NO_VERIFICADO')
        self.assertFalse(result['ultima']['captura_verificada'])

    def test_actualizacion_solo_lectura_y_dispositivos_intactos(self):
        before = list(DispositivoIoT.objects.order_by('pk').values())
        statements = []
        def capture(execute, sql, params, many, context):
            statements.append(sql.strip().upper())
            return execute(sql, params, many, context)
        with connection.execute_wrapper(capture):
            first, second = self.get(), self.get()
        self.assertEqual([s['ultima']['id'] for s in json.loads(first.content)['sensores']],
                         [s['ultima']['id'] for s in json.loads(second.content)['sensores']])
        self.assertTrue(all(sql.startswith('SELECT') for sql in statements))
        self.assertEqual(before, list(DispositivoIoT.objects.order_by('pk').values()))

    @classmethod
    def tearDownClass(cls):
        connection.close()
