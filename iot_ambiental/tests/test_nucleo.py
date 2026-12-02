import uuid
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from iot_ambiental.admin import MedicionAdmin
from iot_ambiental.models import (AlertaAmbiental, DispositivoIoT, MedicionAmbiental,
                                 ReglaAlertaAmbiental, TipoSensor, ZonaProyecto)
from iot_ambiental.services.alertas import evaluar_reglas
from iot_ambiental.services.telemetria import registrar_medicion
from proyectos.models import Proyecto
from usuarios.models import PerfilUsuario
from usuarios.testing import crear_perfil_aprobado


class NucleoAmbientalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proyecto = Proyecto.objects.create(nombre="Obra A", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        cls.otro = Proyecto.objects.create(nombre="Obra B", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        cls.zona = ZonaProyecto.objects.create(proyecto=cls.proyecto, nombre="Zona Norte", codigo="norte")
        cls.dispositivo = DispositivoIoT.objects.create(
            zona=cls.zona, codigo="sensor-norte", nombre="Temperatura", tipo_sensor=TipoSensor.TEMPERATURA,
            unidad_medida="°C", intervalo_segundos=60)
        cls.fecha = timezone.now()

    def registrar(self, **cambios):
        datos = {"codigo_dispositivo": self.dispositivo.codigo, "identificador_evento": uuid.uuid4(),
                 "valor": Decimal("25.500"), "unidad_medida": "°C", "fecha_medicion": self.fecha}
        datos.update(cambios)
        return registrar_medicion(**datos)

    def test_unicidad_zona_por_proyecto_en_base(self):
        ZonaProyecto.objects.create(proyecto=self.otro, nombre="Otra", codigo="norte")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ZonaProyecto.objects.bulk_create([ZonaProyecto(proyecto=self.proyecto, nombre="Duplicada", codigo="norte")])

    def test_no_borra_historial_protegido(self):
        self.registrar()
        for objeto in (self.proyecto, self.zona, self.dispositivo):
            with self.subTest(objeto=type(objeto).__name__), self.assertRaises(ProtectedError):
                objeto.delete()

    def test_valida_origen_unidades_rangos_y_formato(self):
        casos = ({"valor": Decimal("81")}, {"valor": Decimal("NaN")}, {"valor": 25.0},
                 {"unidad_medida": "%"}, {"fecha_medicion": datetime(2026, 1, 1)},
                 {"identificador_evento": "no-es-uuid"}, {"metadatos": [1]},
                 {"codigo_dispositivo": "desconocido"})
        for cambios in casos:
            with self.subTest(cambios=cambios), self.assertRaises(ValidationError):
                self.registrar(**cambios)
        medicion, creada = self.registrar(valor=Decimal("-50"))
        self.assertTrue(creada)
        self.assertEqual(medicion.origen_dato, "SIMULADO")
        with self.assertRaises(IntegrityError), transaction.atomic():
            MedicionAmbiental.objects.filter(pk=medicion.pk).update(origen_dato="REAL")

    def test_reglas_y_rangos_son_validados(self):
        regla = ReglaAlertaAmbiental(zona=self.zona, tipo_sensor=TipoSensor.TEMPERATURA, severidad="MEDIA")
        with self.assertRaises(ValidationError):
            regla.full_clean()
        regla.umbral_minimo, regla.umbral_maximo = Decimal("50"), Decimal("20")
        with self.assertRaises(ValidationError):
            regla.full_clean()
        regla.umbral_minimo, regla.umbral_maximo = Decimal("-51"), Decimal("20")
        with self.assertRaises(ValidationError):
            regla.full_clean()
        regla.umbral_minimo = Decimal("10")
        regla.full_clean()
        regla.save()

    def test_cinco_tipos_y_unidades(self):
        sensores = ((TipoSensor.TEMPERATURA, "°C", "-50", "80"),
                    (TipoSensor.HUMEDAD, "%", "0", "100"),
                    (TipoSensor.PM25, "µg/m³", "0", "5000"),
                    (TipoSensor.PM10, "µg/m³", "0", "5000"),
                    (TipoSensor.RUIDO, "dB", "0", "180"))
        for tipo, unidad, minimo, maximo in sensores:
            with self.subTest(tipo=tipo):
                dispositivo = DispositivoIoT.objects.create(zona=self.zona, codigo="tipo-" + tipo.lower(),
                    nombre=tipo, tipo_sensor=tipo, unidad_medida=unidad, intervalo_segundos=30)
                for valor in (minimo, maximo):
                    medicion, creada = self.registrar(codigo_dispositivo=dispositivo.codigo,
                                                      unidad_medida=unidad, valor=Decimal(valor))
                    self.assertTrue(creada)
                    self.assertEqual(medicion.dispositivo_id, dispositivo.pk)
                with self.assertRaises(ValidationError):
                    self.registrar(codigo_dispositivo=dispositivo.codigo, unidad_medida=unidad,
                                   valor=Decimal(maximo) + 1)

    def test_control_de_metadatos_y_edicion_historica(self):
        for metadatos in ({"dato": float("nan")}, {"dato": "x" * 8200}):
            with self.subTest(metadatos=str(metadatos)[:30]), self.assertRaises(ValidationError):
                self.registrar(metadatos=metadatos)
        medicion, _ = self.registrar()
        medicion.valor = Decimal("40")
        with self.assertRaises(ValidationError):
            medicion.save()
        medicion.refresh_from_db()
        self.assertEqual(medicion.valor, Decimal("25.500"))

    def test_repeticion_idempotente_y_conflicto(self):
        evento = uuid.uuid4()
        primera, creada = self.registrar(identificador_evento=evento)
        repetida, nueva = self.registrar(identificador_evento=evento)
        self.assertTrue(creada)
        self.assertFalse(nueva)
        self.assertEqual(primera.pk, repetida.pk)
        with self.assertRaises(ValidationError):
            self.registrar(identificador_evento=evento, valor=Decimal("26"))
        self.assertEqual(MedicionAmbiental.objects.count(), 1)

    def test_error_en_evaluacion_revierte_medicion_y_comunicacion(self):
        with patch("iot_ambiental.services.telemetria.evaluar_reglas", side_effect=RuntimeError("fallo simulado")):
            with self.assertRaises(RuntimeError):
                self.registrar()
        self.assertFalse(MedicionAmbiental.objects.exists())
        self.dispositivo.refresh_from_db()
        self.assertIsNone(self.dispositivo.ultima_comunicacion)

    def test_alerta_trazable_unica_y_umbrales_estrictos(self):
        regla = ReglaAlertaAmbiental.objects.create(zona=self.zona, tipo_sensor=TipoSensor.TEMPERATURA,
                                                    umbral_maximo=Decimal("25"), severidad="ALTA")
        medicion, _ = self.registrar()
        alerta = AlertaAmbiental.objects.get()
        self.assertEqual((alerta.regla_id, alerta.medicion_id, alerta.dispositivo_id),
                         (regla.pk, medicion.pk, self.dispositivo.pk))
        self.assertIn("simulada", alerta.mensaje)
        evaluar_reglas(medicion)
        self.assertEqual(AlertaAmbiental.objects.count(), 1)
        self.registrar(valor=Decimal("25"))
        self.assertEqual(AlertaAmbiental.objects.count(), 1)

    def test_no_registra_desactivados_pero_acepta_reintento(self):
        evento = uuid.uuid4()
        primera, _ = self.registrar(identificador_evento=evento)
        self.dispositivo.estado = "INACTIVO"
        self.dispositivo.save(update_fields=["estado"])
        self.assertEqual(self.registrar(identificador_evento=evento)[0].pk, primera.pk)
        with self.assertRaises(ValidationError):
            self.registrar()

    def test_ignora_reglas_desactivadas_y_otras_zonas(self):
        ReglaAlertaAmbiental.objects.create(zona=self.zona, tipo_sensor=TipoSensor.TEMPERATURA,
            umbral_maximo=Decimal("20"), severidad="ALTA", activa=False)
        otra_zona = ZonaProyecto.objects.create(proyecto=self.proyecto, nombre="Sur", codigo="sur")
        ReglaAlertaAmbiental.objects.create(zona=otra_zona, tipo_sensor=TipoSensor.TEMPERATURA,
            umbral_maximo=Decimal("20"), severidad="ALTA")
        self.registrar()
        self.assertFalse(AlertaAmbiental.objects.exists())

    def test_rechaza_alerta_de_otro_dispositivo(self):
        medicion, _ = self.registrar()
        otro = DispositivoIoT.objects.create(zona=self.zona, codigo="otro", nombre="Otro",
            tipo_sensor=TipoSensor.TEMPERATURA, unidad_medida="°C", intervalo_segundos=60)
        regla = ReglaAlertaAmbiental.objects.create(zona=self.zona, tipo_sensor=TipoSensor.TEMPERATURA,
            umbral_maximo=Decimal("20"), severidad="ALTA")
        alerta = AlertaAmbiental(regla=regla, medicion=medicion, dispositivo=otro,
                                 severidad="ALTA", mensaje="Simulado")
        with self.assertRaises(ValidationError):
            alerta.full_clean()

    def test_no_reasigna_zona_o_dispositivo_con_historial(self):
        self.registrar()
        self.zona.proyecto = self.otro
        with self.assertRaises(ValidationError):
            self.zona.full_clean()
        self.dispositivo.tipo_sensor = TipoSensor.HUMEDAD
        self.dispositivo.unidad_medida = "%"
        with self.assertRaises(ValidationError):
            self.dispositivo.full_clean()

    def test_admin_no_edita_ni_elimina_mediciones(self):
        usuario = get_user_model().objects.create_superuser(username="admin_iot", password="prueba")
        crear_perfil_aprobado(usuario=usuario, rol="administrador")
        request = RequestFactory().get("/admin/")
        request.user = usuario
        modelo_admin = MedicionAdmin(MedicionAmbiental, admin.site)
        self.assertTrue(modelo_admin.has_view_permission(request))
        self.assertFalse(modelo_admin.has_add_permission(request))
        self.assertFalse(modelo_admin.has_change_permission(request))
        self.assertFalse(modelo_admin.has_delete_permission(request))

    def test_permisos_y_proyecto_con_historial_aislado(self):
        self.registrar()
        url = reverse("iot_ambiental:dispositivos_proyecto", args=[self.proyecto.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        for rol, estado in (("administrador", 200), ("gerente", 200), ("supervisor", 200), ("rrhh", 403)):
            usuario = get_user_model().objects.create_user(username="iot_" + rol, password="prueba")
            crear_perfil_aprobado(usuario=usuario, rol=rol, activo=True)
            self.client.force_login(usuario)
            respuesta = self.client.get(url)
            self.assertEqual(respuesta.status_code, estado)
            if estado == 200:
                self.assertTrue(respuesta.json()["dispositivos"][0]["tiene_mediciones"])
                with patch("iot_ambiental.views.proyectos_autorizados", return_value=Proyecto.objects.filter(pk=self.otro.pk)):
                    self.assertEqual(self.client.get(url).status_code, 404)
                historia = reverse("iot_ambiental:mediciones_dispositivo", args=[self.otro.pk, self.dispositivo.pk])
                self.assertEqual(self.client.get(historia).status_code, 404)
            self.client.logout()

    def test_dispositivo_sin_mediciones_y_api_solo_lectura(self):
        usuario = get_user_model().objects.create_superuser(username="lector_iot", password="prueba")
        crear_perfil_aprobado(usuario=usuario, rol="administrador")
        self.client.force_login(usuario)
        url = reverse("iot_ambiental:dispositivos_proyecto", args=[self.proyecto.pk])
        datos = self.client.get(url).json()
        self.assertFalse(datos["dispositivos"][0]["tiene_mediciones"])
        self.assertEqual(datos["dispositivos"][0]["origen"], "SIMULADO")
        self.assertEqual(self.client.post(url).status_code, 405)
        url_historia = reverse("iot_ambiental:mediciones_dispositivo", args=[self.proyecto.pk, self.dispositivo.pk])
        self.assertEqual(self.client.get(url_historia).json()["mediciones"], [])
