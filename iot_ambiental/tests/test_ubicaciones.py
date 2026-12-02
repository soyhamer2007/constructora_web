import uuid
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from iot_ambiental.models import (AlertaAmbiental, DispositivoIoT, MedicionAmbiental,
    ReglaAlertaAmbiental, UbicacionOficina, ZonaProyecto)
from iot_ambiental.services.telemetria import registrar_medicion
from proyectos.models import Proyecto


class UbicacionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proyecto = Proyecto.objects.create(nombre='Obra', ubicacion='Lima', fecha_inicio=date(2026, 1, 1))
        cls.zona = ZonaProyecto.objects.create(proyecto=cls.proyecto, nombre='Zona', codigo='zona')
        cls.oficina = UbicacionOficina.objects.create(nombre='Oficina A', codigo='oficina-a')
        cls.otra = UbicacionOficina.objects.create(nombre='Oficina B', codigo='oficina-b')

    def dispositivo(self, codigo, **ubicacion):
        return DispositivoIoT.objects.create(codigo=codigo, nombre=codigo, tipo_sensor='TEMPERATURA',
                                             unidad_medida='°C', intervalo_segundos=5, **ubicacion)

    def regla(self, **ubicacion):
        return ReglaAlertaAmbiental.objects.create(tipo_sensor='TEMPERATURA', umbral_maximo=Decimal('25'),
                                                    severidad='ALTA', **ubicacion)

    def medir(self, dispositivo, evento=None):
        return registrar_medicion(codigo_dispositivo=dispositivo.codigo, identificador_evento=evento or uuid.uuid4(),
                                 valor=Decimal('30'), unidad_medida='°C', fecha_medicion=timezone.now())

    def test_ubicaciones_validas(self):
        proyecto = self.dispositivo('proyecto', zona=self.zona)
        oficina = self.dispositivo('oficina', ubicacion_oficina=self.oficina)
        regla_proyecto = self.regla(zona=self.zona)
        regla_oficina = self.regla(ubicacion_oficina=self.oficina)
        self.assertEqual((proyecto.zona_id, proyecto.ubicacion_oficina_id), (self.zona.pk, None))
        self.assertEqual((oficina.zona_id, oficina.ubicacion_oficina_id), (None, self.oficina.pk))
        self.assertEqual((regla_proyecto.zona_id, regla_proyecto.ubicacion_oficina_id), (self.zona.pk, None))
        self.assertEqual((regla_oficina.zona_id, regla_oficina.ubicacion_oficina_id), (None, self.oficina.pk))

    def test_ubicaciones_invalidas_modelo_y_base(self):
        for clase, datos in (
            (DispositivoIoT, dict(codigo='sensor', nombre='Sensor', tipo_sensor='TEMPERATURA', unidad_medida='°C', intervalo_segundos=5)),
            (ReglaAlertaAmbiental, dict(tipo_sensor='TEMPERATURA', umbral_maximo=Decimal('25'), severidad='ALTA')),
        ):
            for ubicacion in ({}, {'zona': self.zona, 'ubicacion_oficina': self.oficina}):
                with self.subTest(clase=clase.__name__, ubicacion=ubicacion):
                    instancia = clase(**datos, **ubicacion)
                    with self.assertRaises(ValidationError):
                        instancia.full_clean()
                    with self.assertRaises(IntegrityError), transaction.atomic():
                        clase.objects.bulk_create([instancia])

    def test_alertas_aisladas_y_proyecto_compatible(self):
        proyecto = self.dispositivo('proyecto', zona=self.zona)
        oficina = self.dispositivo('oficina', ubicacion_oficina=self.oficina)
        regla_proyecto = self.regla(zona=self.zona)
        regla_oficina = self.regla(ubicacion_oficina=self.oficina)
        self.regla(ubicacion_oficina=self.otra)
        medicion_proyecto, creada = self.medir(proyecto)
        self.assertTrue(creada)
        medicion_oficina, creada = self.medir(oficina)
        self.assertTrue(creada)
        self.assertEqual(set(AlertaAmbiental.objects.values_list('regla_id', 'medicion_id', 'dispositivo_id')),
                         {(regla_proyecto.pk, medicion_proyecto.pk, proyecto.pk),
                          (regla_oficina.pk, medicion_oficina.pk, oficina.pk)})
        self.assertEqual(medicion_proyecto.dispositivo.zona.proyecto_id, self.proyecto.pk)
        self.assertEqual(medicion_oficina.dispositivo.ubicacion_oficina_id, self.oficina.pk)

    def test_validacion_alertas_no_mezcla_oficinas_ni_dispositivos(self):
        dispositivo = self.dispositivo('oficina', ubicacion_oficina=self.oficina)
        otro = self.dispositivo('otro', ubicacion_oficina=self.oficina)
        regla = self.regla(ubicacion_oficina=self.otra)
        medicion, _ = self.medir(dispositivo)
        alerta = AlertaAmbiental(regla=regla, medicion=medicion, dispositivo=dispositivo, severidad='ALTA', mensaje='x')
        with self.assertRaises(ValidationError):
            alerta.full_clean()
        alerta.regla = self.regla(ubicacion_oficina=self.oficina)
        alerta.dispositivo = otro
        with self.assertRaises(ValidationError):
            alerta.full_clean()

    def test_protege_historial_y_ubicacion_inactiva(self):
        dispositivo = self.dispositivo('oficina', ubicacion_oficina=self.oficina)
        regla = self.regla(ubicacion_oficina=self.oficina)
        self.medir(dispositivo)
        with self.assertRaises(ProtectedError):
            self.oficina.delete()
        dispositivo.ubicacion_oficina = self.otra
        with self.assertRaises(ValidationError):
            dispositivo.save()
        regla.ubicacion_oficina = self.otra
        with self.assertRaises(ValidationError):
            regla.save()
        self.oficina.activa = False
        self.oficina.save()
        with self.assertRaises(ValidationError):
            self.medir(DispositivoIoT.objects.get(pk=dispositivo.pk))
        self.assertEqual(MedicionAmbiental.objects.count(), 1)
