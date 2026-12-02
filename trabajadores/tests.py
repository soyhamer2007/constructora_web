from datetime import date

from django.test import TestCase
from django.contrib.auth import get_user_model
from usuarios.models import PerfilUsuario
from django.urls import reverse

from asignaciones.models import AsignacionProyecto
from proyectos.models import Proyecto

from .models import Trabajador
from .forms import TrabajadorForm
from usuarios.testing import crear_perfil_aprobado


class PersonalAutorizadoTests(TestCase):
    def setUp(self):
        super().setUp()
        usuario = get_user_model().objects.create_user(username='rrhh_prueba')
        crear_perfil_aprobado(usuario=usuario, rol='rrhh')
        self.client.force_login(usuario)


class TrabajadorQRTests(PersonalAutorizadoTests):
    def setUp(self):
        super().setUp()
        self.trabajador = Trabajador.objects.create(
            dni='12345678',
            nombres='Ana',
            apellidos='García',
            cargo='Albañil',
            telefono='987654321',
            correo='ana@example.com',
            estado='activo',
        )

    def test_buscar_trabajadores_incluye_url_del_qr(self):
        response = self.client.get(reverse('buscar_trabajadores'), {'q': 'Ana'})

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertGreater(len(data['results']), 0)
        self.assertEqual(
            data['results'][0]['qr_url'],
            f'/trabajadores/qr/{self.trabajador.id}/'
        )


class ValidacionTrabajadorTests(PersonalAutorizadoTests):
    datos = {
        'dni': '01234567', 'telefono': '012345678', 'nombres': 'Ana',
        'apellidos': 'Perez', 'cargo': 'Gerente', 'estado': 'activo',
    }

    def test_crear_y_editar_con_longitud_exacta(self):
        response = self.client.post(reverse('nuevo_trabajador'), self.datos)
        self.assertEqual(response.status_code, 302)
        trabajador = Trabajador.objects.get()
        self.assertEqual(trabajador.dni, '01234567')
        self.assertEqual(trabajador.telefono, '012345678')
        response = self.client.post(reverse('editar_trabajador', args=[trabajador.pk]), {
            **self.datos, 'telefono': '987654321',
        })
        self.assertEqual(response.status_code, 302)
        trabajador.refresh_from_db()
        self.assertEqual(trabajador.telefono, '987654321')

    def test_rechaza_datos_invalidos_en_creacion_y_edicion(self):
        trabajador = Trabajador.objects.create(**self.datos)
        for campo, longitud in [('dni', 8), ('telefono', 9)]:
            for valor in ['', '1' * (longitud - 1), '1' * (longitud + 1),
                          'a' * longitud, '+' + '1' * (longitud - 1),
                          ' ' + '1' * (longitud - 1), '١' * longitud,
                          '1' * longitud + '\n']:
                for ruta in [reverse('nuevo_trabajador'), reverse('editar_trabajador', args=[trabajador.pk])]:
                    with self.subTest(campo=campo, valor=valor, ruta=ruta):
                        response = self.client.post(ruta, {**self.datos, campo: valor})
                        self.assertEqual(response.status_code, 200)
                        self.assertIn(campo, response.context['form'].errors)
                        self.assertContains(response, 'role="alert"')
                        self.assertContains(response, 'value="Ana"')
                        self.assertEqual(Trabajador.objects.count(), 1)
                        trabajador.refresh_from_db()
                        self.assertEqual(trabajador.dni, self.datos['dni'])
                        self.assertEqual(trabajador.telefono, self.datos['telefono'])

    def test_dni_duplicado_muestra_error(self):
        Trabajador.objects.create(**self.datos)
        form = TrabajadorForm(self.datos)
        self.assertFalse(form.is_valid())
        self.assertIn('dni', form.errors)


class ClasificacionTrabajadorTests(PersonalAutorizadoTests):
    datos = {
        'dni': '12345678', 'telefono': '987654321', 'nombres': 'Carlos',
        'apellidos': 'Perez', 'cargo': 'Obrero', 'estado': 'activo',
    }

    def crear_asignacion(self, trabajador, estado='activo'):
        proyecto = Proyecto.objects.create(
            nombre='Proyecto de prueba', ubicacion='Lima', fecha_inicio=date(2026, 1, 1),
        )
        return AsignacionProyecto.objects.create(
            trabajador=trabajador, proyecto=proyecto, cargo_en_obra='Oficial',
            fecha_inicio=date(2026, 1, 1), estado=estado,
            fecha_fin=date(2026, 2, 1) if estado == 'finalizado' else None,
        )

    def test_post_anterior_crea_administrativo_y_conserva_tipo_al_editar(self):
        response = self.client.post(reverse('nuevo_trabajador'), self.datos)
        self.assertEqual(response.status_code, 302)
        trabajador = Trabajador.objects.get()
        self.assertEqual(trabajador.tipo_trabajador, 'administrativo')
        trabajador.tipo_trabajador = 'obra'
        trabajador.save(update_fields=['tipo_trabajador'])
        response = self.client.post(reverse('editar_trabajador', args=[trabajador.pk]), {
            **self.datos, 'cargo': 'Oficial',
        })
        self.assertEqual(response.status_code, 302)
        trabajador.refresh_from_db()
        self.assertEqual(trabajador.tipo_trabajador, 'obra')
        self.assertEqual(trabajador.cargo, 'Oficial')

    def test_crea_obra_y_rechaza_tipo_desconocido(self):
        response = self.client.post(reverse('nuevo_trabajador'), {
            **self.datos, 'tipo_trabajador': 'obra',
        })
        self.assertEqual(response.status_code, 302)
        trabajador = Trabajador.objects.get()
        response = self.client.post(reverse('editar_trabajador', args=[trabajador.pk]), {
            **self.datos, 'tipo_trabajador': 'externo',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('tipo_trabajador', response.context['form'].errors)
        trabajador.refresh_from_db()
        self.assertEqual(trabajador.tipo_trabajador, 'obra')

    def test_busqueda_json_combina_tipo_estado_cargo_y_nombre(self):
        trabajador = Trabajador.objects.create(**self.datos, tipo_trabajador='obra')
        Trabajador.objects.create(**{**self.datos, 'dni': '87654321'})
        Trabajador.objects.create(**{
            **self.datos, 'dni': '87654322', 'tipo_trabajador': 'obra', 'estado': 'inactivo',
        })
        filtros = {'q': 'Carlos', 'tipo': 'obra', 'cargo': 'obrero', 'estado': 'activo'}
        response = self.client.get(reverse('buscar_trabajadores'), filtros)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 1)
        resultado = response.json()['results'][0]
        self.assertEqual(resultado['id'], trabajador.pk)
        self.assertEqual(resultado['tipo_trabajador'], 'obra')
        self.assertEqual(resultado['tipo_trabajador_display'], 'Obra')
        response = self.client.get(reverse('lista_trabajadores'), {**filtros, 'buscar': 'Carlos'})
        self.assertQuerySetEqual(response.context['trabajadores'], [trabajador])
        self.assertContains(response, 'Asignaciones a proyectos')

    def test_error_de_edicion_conserva_tipo_omitido_en_modal(self):
        trabajador = Trabajador.objects.create(**self.datos, tipo_trabajador='obra')
        response = self.client.post(reverse('editar_trabajador', args=[trabajador.pk]), {
            **self.datos, 'telefono': '123',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['tipo_trabajador_seleccionado'], 'obra')

    def test_asignacion_activa_impide_cambio_a_administrativo(self):
        trabajador = Trabajador.objects.create(**self.datos, tipo_trabajador='obra')
        self.crear_asignacion(trabajador)
        response = self.client.post(reverse('editar_trabajador', args=[trabajador.pk]), {
            **self.datos, 'tipo_trabajador': 'administrativo',
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('tipo_trabajador', response.context['form'].errors)
        trabajador.refresh_from_db()
        self.assertEqual(trabajador.tipo_trabajador, 'obra')

    def test_inactivacion_no_elimina_asignacion_y_conserva_tipo(self):
        trabajador = Trabajador.objects.create(**self.datos, tipo_trabajador='obra')
        asignacion = self.crear_asignacion(trabajador)
        response = self.client.post(reverse('editar_trabajador', args=[trabajador.pk]), {
            **self.datos, 'estado': 'inactivo', 'tipo_trabajador': 'obra',
        })
        self.assertEqual(response.status_code, 302)
        trabajador.refresh_from_db()
        self.assertEqual(trabajador.estado, 'inactivo')
        self.assertTrue(AsignacionProyecto.objects.filter(pk=asignacion.pk).exists())

    def test_historial_finalizado_permite_cambio_de_tipo_y_protege_borrado(self):
        trabajador = Trabajador.objects.create(**self.datos, tipo_trabajador='obra')
        asignacion = self.crear_asignacion(trabajador, 'finalizado')
        response = self.client.post(reverse('editar_trabajador', args=[trabajador.pk]), {
            **self.datos, 'tipo_trabajador': 'administrativo',
        })
        self.assertEqual(response.status_code, 302)
        trabajador.refresh_from_db()
        self.assertEqual(trabajador.tipo_trabajador, 'administrativo')
        response = self.client.post(reverse('eliminar_trabajador', args=[trabajador.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'asignaciones registradas')
        self.assertTrue(Trabajador.objects.filter(pk=trabajador.pk).exists())
        self.assertTrue(AsignacionProyecto.objects.filter(pk=asignacion.pk).exists())
