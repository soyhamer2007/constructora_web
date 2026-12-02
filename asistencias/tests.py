from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import connection, close_old_connections
from django.test import TestCase, TransactionTestCase, Client
from django.urls import reverse
from django.utils import timezone

from asignaciones.models import AsignacionProyecto
from proyectos.models import Proyecto
from trabajadores.models import Trabajador
from usuarios.testing import crear_perfil_aprobado
from .models import Asistencia
from .forms import AsistenciaForm
from .servicios import registrar_marcacion


class AsistenciasPersonalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor = User.objects.create_user('rrhh_asistencias')
        crear_perfil_aprobado(usuario=cls.actor, rol='rrhh')
        cls.oficina = Trabajador.objects.create(dni='10000001', nombres='Ana', apellidos='Oficina', cargo='Contabilidad')
        cls.obra = Trabajador.objects.create(dni='10000002', nombres='Luis', apellidos='Obra', cargo='Operario', tipo_trabajador='obra')
        cls.proyecto = Proyecto.objects.create(nombre='Proyecto asignado', ubicacion='Lima', fecha_inicio=timezone.localdate())
        cls.otro = Proyecto.objects.create(nombre='Otra obra', ubicacion='Lima', fecha_inicio=timezone.localdate())
        cls.asignacion = AsignacionProyecto.objects.create(trabajador=cls.obra, proyecto=cls.proyecto, cargo_en_obra='Operario')

    def setUp(self):
        self.client.force_login(self.actor)

    def qr(self, trabajador=None, **datos):
        return self.client.post(reverse('registrar_asistencia_qr'), {'trabajador_id': (trabajador or self.oficina).pk, **datos})

    def test_consulta_identifica_oficina_sin_obras(self):
        data = self.client.get(reverse('buscar_trabajador_qr'), {'trabajador_id': self.oficina.pk}).json()['trabajador']
        self.assertFalse(data['requiere_proyecto'])
        self.assertEqual(data['tipo_trabajador'], 'administrativo')
        self.assertEqual(data['proyectos'], [])

    def test_consulta_obra_solo_asignaciones_vigentes(self):
        AsignacionProyecto.objects.create(trabajador=self.obra, proyecto=self.otro, cargo_en_obra='Oficial', fecha_inicio=timezone.localdate() + timedelta(days=1))
        data = self.client.get(reverse('buscar_trabajador_qr'), {'trabajador_id': self.obra.pk}).json()['trabajador']
        self.assertTrue(data['requiere_proyecto'])
        self.assertEqual(data['proyectos'], [{'id': self.proyecto.pk, 'nombre': self.proyecto.nombre}])

    def test_oficina_qr_entrada_salida_sin_proyecto(self):
        self.assertEqual(self.qr().json()['tipo'], 'entrada')
        Asistencia.objects.update(fecha_registro=timezone.now() - timedelta(hours=1))
        self.assertEqual(self.qr().json()['tipo'], 'salida')
        self.assertEqual(Asistencia.objects.filter(proyecto__isnull=True).count(), 2)
        self.assertEqual(self.qr().status_code, 400)
        self.assertEqual(Asistencia.objects.count(), 2)

    def test_oficina_ignora_proyecto_inyectado_y_tipo_del_cliente(self):
        response = self.qr(proyecto_id=self.proyecto.pk, tipo_trabajador='obra')
        self.assertTrue(response.json()['ok'])
        self.assertIsNone(Asistencia.objects.get().proyecto_id)

    def test_manual_oficina_sin_proyecto(self):
        response = self.client.post(reverse('registrar_asistencia'), {'trabajador': self.oficina.pk, 'tipo': 'entrada'})
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Asistencia.objects.get().proyecto_id)

    def test_manual_oficina_no_adjunta_proyecto_ajeno(self):
        form = AsistenciaForm({'trabajador': self.oficina.pk, 'tipo': 'entrada', 'proyecto': self.otro.pk})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.save().proyecto_id)

    def test_obra_manual_y_qr_validan_asignacion(self):
        for proyecto in ('', str(self.otro.pk), '999999'):
            with self.subTest(proyecto=proyecto):
                self.assertEqual(self.qr(self.obra, proyecto_id=proyecto).status_code, 400)
                response = self.client.post(reverse('registrar_asistencia'), {'trabajador': self.obra.pk, 'tipo': 'entrada', 'proyecto': proyecto})
                self.assertEqual(response.status_code, 400)
        self.assertFalse(Asistencia.objects.exists())
        self.assertTrue(self.qr(self.obra, proyecto_id=self.proyecto.pk).json()['ok'])
        self.assertEqual(Asistencia.objects.get().proyecto_id, self.proyecto.pk)

    def test_manual_obra_valida(self):
        response = self.client.post(reverse('registrar_asistencia'), {'trabajador': self.obra.pk, 'tipo': 'entrada', 'proyecto': self.proyecto.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Asistencia.objects.get().proyecto_id, self.proyecto.pk)

    def test_validacion_modelo_tambien_protege_formularios_admin(self):
        for trabajador, proyecto in ((self.oficina, self.proyecto), (self.obra, None), (self.obra, self.otro)):
            with self.assertRaises(ValidationError):
                Asistencia(trabajador=trabajador, proyecto=proyecto, tipo='entrada').clean()
        Asistencia(trabajador=self.oficina, tipo='entrada').clean()
        Asistencia(trabajador=self.obra, proyecto=self.proyecto, tipo='entrada').clean()

    def test_asignacion_finalizada_futura_y_vencida_no_permiten_registro(self):
        hoy = timezone.localdate()
        for cambios in (
            {'estado': 'finalizado', 'fecha_fin': hoy},
            {'estado': 'activo', 'fecha_inicio': hoy + timedelta(days=1), 'fecha_fin': None},
            {'estado': 'activo', 'fecha_inicio': hoy - timedelta(days=2), 'fecha_fin': hoy - timedelta(days=1)},
        ):
            AsignacionProyecto.objects.filter(pk=self.asignacion.pk).update(**cambios)
            self.assertEqual(self.qr(self.obra, proyecto_id=self.proyecto.pk).status_code, 400)
        self.assertFalse(Asistencia.objects.exists())

    def test_asignacion_revalidada_despues_de_cargar_formulario(self):
        form = AsistenciaForm({'trabajador': self.obra.pk, 'tipo': 'entrada', 'proyecto': self.proyecto.pk})
        self.assertTrue(form.is_valid())
        AsignacionProyecto.objects.filter(pk=self.asignacion.pk).update(estado='finalizado', fecha_fin=timezone.localdate())
        with self.assertRaises(ValidationError): form.save()
        self.assertFalse(Asistencia.objects.exists())

    def test_inactivos_no_marcan(self):
        Trabajador.objects.filter(pk=self.oficina.pk).update(estado='inactivo')
        self.assertEqual(self.qr().status_code, 400)
        self.assertFalse(self.client.get(reverse('buscar_trabajador_qr'), {'trabajador_id': self.oficina.pk}).json()['ok'])
        self.assertFalse(AsistenciaForm({'trabajador': self.oficina.pk, 'tipo': 'entrada'}).is_valid())

    def test_qr_repetido_no_marca_salida_inmediata(self):
        self.qr()
        self.assertEqual(self.qr().status_code, 400)
        self.assertEqual(list(Asistencia.objects.values_list('tipo', flat=True)), ['entrada'])

    def test_manual_no_duplica_ni_permite_salida_sin_entrada(self):
        url = reverse('registrar_asistencia')
        self.assertEqual(self.client.post(url, {'trabajador': self.oficina.pk, 'tipo': 'salida'}).status_code, 400)
        self.qr()
        self.assertEqual(self.client.post(url, {'trabajador': self.oficina.pk, 'tipo': 'entrada'}).status_code, 400)
        self.assertEqual(Asistencia.objects.count(), 1)

    def test_ids_invalidos_y_metodo_no_mutan(self):
        self.assertEqual(self.client.get(reverse('registrar_asistencia_qr')).status_code, 405)
        for valor in ('abc', '-1', '9' * 30, ''):
            self.assertEqual(self.client.post(reverse('registrar_asistencia_qr'), {'trabajador_id': valor}).status_code, 400)
        self.assertFalse(Asistencia.objects.exists())

    def test_permisos_y_csrf(self):
        for rol in ('supervisor', 'gerente'):
            actor = User.objects.create_user(rol)
            crear_perfil_aprobado(usuario=actor, rol=rol)
            self.client.force_login(actor)
            self.assertEqual(self.qr().status_code, 403)
            self.assertEqual(self.client.get(reverse('buscar_trabajador_qr'), {'trabajador_id': self.oficina.pk}).status_code, 403)
        protegido = Client(enforce_csrf_checks=True)
        protegido.force_login(self.actor)
        self.assertEqual(protegido.post(reverse('registrar_asistencia_qr'), {'trabajador_id': self.oficina.pk}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.qr().status_code, 302)
        self.assertFalse(Asistencia.objects.exists())

    def test_lista_filtra_lugar_y_conserva_historial_al_cambiar_tipo(self):
        oficina = registrar_marcacion(trabajador_id=self.oficina.pk)
        obra = registrar_marcacion(trabajador_id=self.obra.pk, proyecto_id=self.proyecto.pk)
        # El historial se clasifica por el lugar registrado, no por el cargo actual.
        Trabajador.objects.filter(pk=self.obra.pk).update(tipo_trabajador='administrativo')
        response = self.client.get(reverse('lista_asistencias'), {'ambito': 'oficina'})
        self.assertEqual(list(response.context['asistencias']), [oficina])
        self.assertContains(response, 'Oficina administrativa')
        response = self.client.get(reverse('lista_asistencias'), {'ambito': 'obra'})
        self.assertEqual(list(response.context['asistencias']), [obra])

    def test_directorio_separado_conserva_filtros_y_asignaciones(self):
        response = self.client.get(reverse('lista_trabajadores'))
        grupos = response.context['grupos_personal']
        self.assertEqual(grupos[0]['trabajadores'], [self.oficina])
        self.assertEqual(grupos[1]['trabajadores'], [self.obra])
        self.assertContains(response, 'data-worker-body="administrativo"')
        self.assertContains(response, 'data-worker-body="obra"')
        data = self.client.get(reverse('buscar_trabajadores'), {'tipo': 'obra'}).json()
        self.assertEqual(data['count'], 1)
        self.assertIn(self.proyecto.nombre, data['html'])
        self.assertNotIn('Ana', data['html'])


@skipUnless(connection.vendor == 'postgresql', 'Requiere bloqueo real en PostgreSQL')
class ConcurrenciaAsistenciaTests(TransactionTestCase):
    def test_dos_lecturas_simultaneas_registran_una_sola_entrada(self):
        trabajador = Trabajador.objects.create(dni='90000001', nombres='Prueba', apellidos='Concurrente', cargo='Oficina')
        barrera = Barrier(2)
        def marcar():
            close_old_connections()
            try:
                barrera.wait(timeout=10)
                try:
                    registrar_marcacion(trabajador_id=trabajador.pk)
                    return 'ok'
                except ValidationError:
                    return 'repetida'
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultados = list(pool.map(lambda _: marcar(), range(2)))
        self.assertCountEqual(resultados, ['ok', 'repetida'])
        self.assertEqual(list(Asistencia.objects.values_list('tipo', flat=True)), ['entrada'])
