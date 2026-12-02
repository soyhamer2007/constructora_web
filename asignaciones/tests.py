from datetime import timedelta
from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from proyectos.models import Proyecto
from usuarios.models import PerfilUsuario
from trabajadores.models import Trabajador

from .forms import AsignacionProyectoForm
from .models import AsignacionProyecto
from usuarios.testing import crear_perfil_aprobado


class AsignacionesTests(TestCase):
    """Los registros de prueba solo se crean en la base temporal de Django."""

    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.usuario = get_user_model().objects.create_user(username='asignaciones_test')
        crear_perfil_aprobado(usuario=cls.usuario, rol='rrhh')
        cls.obrero = Trabajador.objects.create(
            dni='10000001', nombres='Personal', apellidos='Obra', cargo='Obrero',
            tipo_trabajador='obra', estado='activo',
        )
        cls.administrativo = Trabajador.objects.create(
            dni='10000002', nombres='Personal', apellidos='Oficina', cargo='Administrador',
        )
        cls.inactivo = Trabajador.objects.create(
            dni='10000003', nombres='Personal', apellidos='Inactivo', cargo='Obrero',
            tipo_trabajador='obra', estado='inactivo',
        )
        cls.proyecto = Proyecto.objects.create(
            nombre='Proyecto de prueba A', ubicacion='Lima', fecha_inicio=cls.hoy,
        )
        cls.otro_proyecto = Proyecto.objects.create(
            nombre='Proyecto de prueba B', ubicacion='Lima', fecha_inicio=cls.hoy,
        )

    def setUp(self):
        self.client.force_login(self.usuario)

    def datos(self, **cambios):
        return {
            'trabajador': self.obrero.pk,
            'proyecto': self.proyecto.pk,
            'cargo_en_obra': 'Oficial',
            'fecha_inicio': self.hoy.isoformat(),
            'fecha_fin': '',
            'estado': 'activo',
            **cambios,
        }

    def asignacion(self, **cambios):
        return AsignacionProyecto.objects.create(**{
            'trabajador': self.obrero, 'proyecto': self.proyecto,
            'cargo_en_obra': 'Obrero', 'fecha_inicio': self.hoy, **cambios,
        })

    def test_crear_editar_y_listar_sin_duplicar_trabajador(self):
        response = self.client.post(reverse('asignaciones:crear'), self.datos())
        self.assertEqual(response.status_code, 302)
        asignacion = AsignacionProyecto.objects.get()
        pk = asignacion.pk
        response = self.client.post(
            reverse('asignaciones:editar', args=[pk]), self.datos(cargo_en_obra='Supervisor'),
        )
        self.assertEqual(response.status_code, 302)
        asignacion.refresh_from_db()
        self.assertEqual(asignacion.pk, pk)
        self.assertEqual(asignacion.trabajador_id, self.obrero.pk)
        self.assertEqual(asignacion.cargo_en_obra, 'Supervisor')
        self.assertEqual(Trabajador.objects.count(), 3)
        self.obrero.refresh_from_db()
        self.assertEqual(self.obrero.cargo, 'Obrero')
        response = self.client.get(reverse('asignaciones:lista'), {'proyecto': self.proyecto.pk})
        self.assertContains(response, 'Supervisor')
        self.assertContains(response, 'Personal Obra')

    def test_finalizar_conserva_historial_y_permite_otra_asignacion(self):
        asignacion = self.asignacion()
        response = self.client.post(reverse('asignaciones:finalizar', args=[asignacion.pk]), {
            'fecha_fin': self.hoy.isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        asignacion.refresh_from_db()
        self.assertEqual(asignacion.estado, 'finalizado')
        self.assertEqual(asignacion.fecha_fin, self.hoy)
        response = self.client.post(reverse('asignaciones:crear'), self.datos())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.obrero.asignaciones.count(), 2)
        self.assertEqual(self.obrero.asignaciones.filter(estado='finalizado').count(), 1)

    def test_un_trabajador_puede_participar_en_proyectos_distintos(self):
        self.asignacion()
        response = self.client.post(
            reverse('asignaciones:crear'), self.datos(proyecto=self.otro_proyecto.pk),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.obrero.asignaciones.count(), 2)

    def test_rechaza_duplicado_activo_en_formulario_y_base(self):
        self.asignacion()
        response = self.client.post(reverse('asignaciones:crear'), self.datos())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertContains(response, 'role="alert"')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.asignacion()
        self.assertEqual(AsignacionProyecto.objects.count(), 1)

    def test_no_permite_nuevas_asignaciones_activas_de_oficina_o_inactivos(self):
        for trabajador in (self.administrativo, self.inactivo):
            with self.subTest(trabajador=trabajador):
                form = AsignacionProyectoForm(self.datos(trabajador=trabajador.pk))
                self.assertFalse(form.is_valid())
                self.assertIn('trabajador', form.errors)
                asignacion = AsignacionProyecto(
                    trabajador=trabajador, proyecto=self.proyecto,
                    cargo_en_obra='Cargo', fecha_inicio=self.hoy,
                )
                with self.assertRaises(ValidationError):
                    asignacion.full_clean()

    def test_editar_relacion_de_personal_inactivado_conserva_historial(self):
        asignacion = self.asignacion()
        self.obrero.estado = 'inactivo'
        self.obrero.save()
        form = AsignacionProyectoForm(self.datos(cargo_en_obra='Oficial'), instance=asignacion)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(AsignacionProyecto.objects.get().trabajador_id, self.obrero.pk)

    def test_valida_fechas_y_cierre_en_formulario(self):
        for cambios in (
            {'fecha_fin': (self.hoy - timedelta(days=1)).isoformat()},
            {'estado': 'finalizado', 'fecha_fin': ''},
            {'estado': 'desconocido'},
        ):
            with self.subTest(cambios=cambios):
                form = AsignacionProyectoForm(self.datos(**cambios))
                self.assertFalse(form.is_valid())

    def test_traslado_y_reactivacion_exigen_personal_activo(self):
        asignacion = self.asignacion()
        self.obrero.estado = 'inactivo'
        self.obrero.save()
        form = AsignacionProyectoForm(
            self.datos(proyecto=self.otro_proyecto.pk), instance=asignacion,
        )
        self.assertFalse(form.is_valid())
        self.assertIn('trabajador', form.errors)
        asignacion.refresh_from_db()
        asignacion.estado = 'finalizado'
        asignacion.fecha_fin = self.hoy
        asignacion.save()
        form = AsignacionProyectoForm(self.datos(), instance=asignacion)
        self.assertFalse(form.is_valid())
        self.assertIn('trabajador', form.errors)

    def test_reactivar_no_puede_duplicar_asignacion_activa(self):
        finalizada = self.asignacion(estado='finalizado', fecha_fin=self.hoy)
        self.asignacion()
        response = self.client.post(
            reverse('asignaciones:editar', args=[finalizada.pk]), self.datos(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        finalizada.refresh_from_db()
        self.assertEqual(finalizada.estado, 'finalizado')
        self.assertEqual(finalizada.fecha_fin, self.hoy)

    def test_campos_y_etiquetas_de_modales_tienen_ids_unicos(self):
        class IdentificadoresHTML(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids = []

            def handle_starttag(self, tag, attrs):
                self.ids.extend(value for key, value in attrs if key == 'id')

        asignacion = self.asignacion()
        for ruta in (
            reverse('asignaciones:crear'),
            reverse('asignaciones:editar', args=[asignacion.pk]),
            reverse('asignaciones:finalizar', args=[asignacion.pk]),
        ):
            with self.subTest(ruta=ruta):
                response = self.client.get(ruta)
                parser = IdentificadoresHTML()
                parser.feed(response.content.decode())
                self.assertEqual(len(parser.ids), len(set(parser.ids)))

    def test_base_rechaza_fechas_inconsistentes_y_estado_invalido(self):
        for cambios in (
            {'fecha_fin': self.hoy - timedelta(days=1)},
            {'estado': 'finalizado'},
            {'estado': 'desconocido'},
        ):
            with self.subTest(cambios=cambios):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    self.asignacion(**cambios)

    def test_finalizar_no_admite_fecha_anterior_al_inicio(self):
        asignacion = self.asignacion()
        response = self.client.post(reverse('asignaciones:finalizar', args=[asignacion.pk]), {
            'fecha_fin': (self.hoy - timedelta(days=1)).isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['finalizar_form'].errors)
        asignacion.refresh_from_db()
        self.assertEqual(asignacion.estado, 'activo')

    def test_get_de_finalizacion_no_modifica_datos(self):
        asignacion = self.asignacion()
        response = self.client.get(reverse('asignaciones:finalizar', args=[asignacion.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'csrfmiddlewaretoken')
        asignacion.refresh_from_db()
        self.assertEqual(asignacion.estado, 'activo')

    def test_finalizacion_repetida_no_cambia_historial(self):
        asignacion = self.asignacion(estado='finalizado', fecha_fin=self.hoy)
        self.client.post(reverse('asignaciones:finalizar', args=[asignacion.pk]), {
            'fecha_fin': (self.hoy + timedelta(days=1)).isoformat(),
        })
        asignacion.refresh_from_db()
        self.assertEqual(asignacion.fecha_fin, self.hoy)

    def test_filtros_y_parametros_invalidos(self):
        primera = self.asignacion()
        self.asignacion(proyecto=self.otro_proyecto, estado='finalizado', fecha_fin=self.hoy)
        response = self.client.get(reverse('asignaciones:lista'), {
            'proyecto': self.proyecto.pk, 'trabajador': self.obrero.pk, 'estado': 'activo',
        })
        self.assertEqual(list(response.context['asignaciones']), [primera])
        for valor in ('invalido', '999999999999999999999999999999', '-1'):
            response = self.client.get(reverse('asignaciones:lista'), {'proyecto': valor})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(list(response.context['asignaciones']), [])

    def test_consulta_vigentes_para_futura_ia(self):
        vigente = self.asignacion()
        self.asignacion(proyecto=self.otro_proyecto, fecha_inicio=self.hoy + timedelta(days=1))
        self.asignacion(estado='finalizado', fecha_fin=self.hoy)
        self.assertEqual(list(AsignacionProyecto.objects.vigentes()), [vigente])
        self.assertEqual(self.proyecto.asignaciones.vigentes().count(), 1)

    def test_vigentes_incluye_ultimo_dia_y_excluye_plazo_vencido(self):
        ultima_fecha = self.asignacion(fecha_fin=self.hoy)
        self.asignacion(
            proyecto=self.otro_proyecto,
            fecha_inicio=self.hoy - timedelta(days=10),
            fecha_fin=self.hoy - timedelta(days=1),
        )
        self.assertEqual(list(AsignacionProyecto.objects.vigentes()), [ultima_fecha])

    def test_relaciones_protegen_historial(self):
        self.asignacion()
        with self.assertRaises(ProtectedError):
            self.obrero.delete()
        with self.assertRaises(ProtectedError):
            self.proyecto.delete()
        self.assertEqual(AsignacionProyecto.objects.count(), 1)

    def test_requiere_sesion_en_todas_las_rutas(self):
        asignacion = self.asignacion()
        self.client.logout()
        rutas = [reverse('asignaciones:lista'), reverse('asignaciones:crear')]
        rutas += [reverse(f'asignaciones:{accion}', args=[asignacion.pk]) for accion in ('editar', 'finalizar')]
        for ruta in rutas:
            for metodo in (self.client.get, self.client.post):
                with self.subTest(ruta=ruta, metodo=metodo):
                    self.assertEqual(metodo(ruta).status_code, 302)
        self.assertEqual(AsignacionProyecto.objects.count(), 1)

    def test_csrf_obligatorio_para_mutaciones(self):
        asignacion = self.asignacion()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.usuario)
        for ruta in (
            reverse('asignaciones:crear'),
            reverse('asignaciones:editar', args=[asignacion.pk]),
            reverse('asignaciones:finalizar', args=[asignacion.pk]),
        ):
            self.assertEqual(client.post(ruta, self.datos()).status_code, 403)
        client.get(reverse('asignaciones:crear'))
        response = client.post(reverse('asignaciones:crear'), {
            **self.datos(proyecto=self.otro_proyecto.pk),
            'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
        })
        self.assertEqual(response.status_code, 302)
