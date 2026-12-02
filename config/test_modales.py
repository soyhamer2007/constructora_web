"""Integration contracts used by the shared, progressively enhanced form modal.

Run with asistente_ia.test_settings to use an in-memory test database. Uploaded
files always live in TemporaryDirectory, independently of production storage.
"""
from datetime import timedelta
from decimal import Decimal
from html.parser import HTMLParser
from io import BytesIO
from tempfile import TemporaryDirectory

from PIL import Image
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from avance_obra.models import ActividadObra, RegistroAvance
from gastos.models import Gasto
from materiales.models import Material
from proyectos.models import EvidenciaProyecto, Proyecto
from usuarios.models import PerfilUsuario
from usuarios.testing import crear_perfil_aprobado


class FormMarkup(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.modal_sizes = []
        self.field_names = set()
        self.multipart = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'data-modal-content' in attrs:
            self.modal_sizes.append(attrs.get('data-modal-size'))
        if tag in {'input', 'select', 'textarea'} and attrs.get('name'):
            self.field_names.add(attrs['name'])
        if tag == 'form' and attrs.get('enctype') == 'multipart/form-data':
            self.multipart = True


def fotografia(nombre='obra.png'):
    stream = BytesIO()
    Image.new('RGB', (80, 60), '#a3a3a3').save(stream, 'PNG')
    return SimpleUploadedFile(nombre, stream.getvalue(), content_type='image/png')


class ModalFormIntegrationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media = TemporaryDirectory(prefix='iic-modal-tests-')
        cls.media_settings = override_settings(MEDIA_ROOT=cls.media.name)
        cls.media_settings.enable()

    @classmethod
    def tearDownClass(cls):
        cls.media_settings.disable()
        cls.media.cleanup()
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.admin = get_user_model().objects.create_user(username='modal_admin')
        crear_perfil_aprobado(usuario=cls.admin, rol='administrador', activo=True)
        cls.rrhh = get_user_model().objects.create_user(username='modal_rrhh')
        crear_perfil_aprobado(usuario=cls.rrhh, rol='rrhh', activo=True)
        cls.project = Proyecto.objects.create(
            nombre='Proyecto modal', ubicacion='Lima', fecha_inicio=cls.today,
        )
        cls.activity = ActividadObra.objects.create(
            proyecto=cls.project, nombre='Actividad modal', fecha_inicio=cls.today,
            fecha_fin_programada=cls.today + timedelta(days=10), porcentaje_avance=25,
            estado='en_proceso',
        )
        cls.expense = Gasto.objects.create(
            proyecto=cls.project, categoria='materiales', descripcion='Gasto modal',
            monto='20.00', fecha=cls.today,
        )
        cls.material = Material.objects.create(
            nombre='Material modal', unidad_medida='bolsa', stock_actual=10, stock_minimo=2,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def project_data(self, **changes):
        data = {'nombre': 'Proyecto nuevo', 'ubicacion': 'Callao', 'descripcion': 'Prueba modal',
                'fecha_inicio': self.today.isoformat(), 'fecha_fin': '', 'estado': 'planificacion',
                'presupuesto_aprobado': '1500.50'}
        return data | changes

    def activity_data(self, **changes):
        data = {'proyecto': self.project.pk, 'nombre': 'Nueva actividad', 'fecha_inicio': self.today.isoformat(),
                'fecha_fin_programada': (self.today + timedelta(days=10)).isoformat(),
                'porcentaje_avance': '0', 'estado': 'pendiente', 'responsable': 'Equipo de prueba'}
        return data | changes

    def expense_data(self, **changes):
        return {'proyecto': self.project.pk, 'categoria': 'materiales', 'descripcion': 'Compra de prueba',
                'monto': '150.25', 'fecha': self.today.isoformat(), 'estado': 'registrado'} | changes

    def material_data(self, **changes):
        return {'nombre': 'Material nuevo', 'unidad_medida': 'bolsa', 'stock_actual': '12.50',
                'stock_minimo': '3', 'estado': 'activo', 'descripcion': 'Material de prueba'} | changes

    def form_routes(self):
        return [
            ('nuevo_proyecto', (), {'nombre', 'ubicacion', 'fecha_inicio', 'estado'}),
            ('editar_proyecto', (self.project.pk,), {'nombre', 'ubicacion', 'fecha_inicio', 'estado'}),
            ('nueva_actividad', (), {'proyecto', 'nombre', 'fecha_fin_programada', 'porcentaje_avance'}),
            ('editar_actividad', (self.activity.pk,), {'proyecto', 'nombre', 'porcentaje_avance'}),
            ('registrar_avance', (), {'actividad', 'fecha', 'porcentaje_nuevo'}),
            ('nuevo_gasto', (), {'proyecto', 'monto', 'categoria'}),
            ('editar_gasto', (self.expense.pk,), {'proyecto', 'monto', 'categoria'}),
            ('nuevo_material', (), {'nombre', 'stock_actual', 'stock_minimo'}),
            ('editar_material', (self.material.pk,), {'nombre', 'stock_actual', 'stock_minimo'}),
            ('nuevo_movimiento_material', (), {'material', 'cantidad', 'tipo'}),
            ('subir_evidencia', (self.project.pk,), {'imagen', 'titulo', 'categoria', 'actividad'}),
        ]

    def test_get_proporciona_formulario_extraible_con_campos_y_csrf(self):
        for name, args, names in self.form_routes():
            with self.subTest(name=name):
                response = self.client.get(reverse(name, args=args), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
                self.assertEqual(response.status_code, 200)
                markup = FormMarkup(response.content.decode())
                self.assertTrue(markup.modal_sizes, 'Falta el contenedor data-modal-content')
                self.assertTrue(all(size in {'small', 'standard', 'medium', 'large'} for size in markup.modal_sizes))
                self.assertTrue((names | {'csrfmiddlewaretoken'}) <= markup.field_names)
                if name == 'subir_evidencia':
                    self.assertTrue(markup.multipart)

    def test_proyecto_crear_editar_y_validar_sin_perder_datos(self):
        url = reverse('nuevo_proyecto')
        response = self.client.post(url, self.project_data())
        self.assertRedirects(response, reverse('lista_proyectos'), fetch_redirect_response=False)
        project = Proyecto.objects.get(nombre='Proyecto nuevo')
        self.assertEqual(project.presupuesto_aprobado, Decimal('1500.50'))
        url = reverse('editar_proyecto', args=[project.pk])
        response = self.client.post(url, self.project_data(nombre='Nombre corregido'))
        self.assertRedirects(response, reverse('lista_proyectos'), fetch_redirect_response=False)
        response = self.client.post(url, self.project_data(nombre='Edición rechazada', estado='desconocido'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.context['datos']['nombre'], 'Edición rechazada')
        self.assertTrue(response.context['errores'])
        project.refresh_from_db()
        self.assertEqual(project.nombre, 'Nombre corregido')

    def test_actividad_crear_editar_y_proteger_avance(self):
        response = self.client.post(reverse('nueva_actividad'), self.activity_data())
        self.assertRedirects(response, reverse('lista_avances'), fetch_redirect_response=False)
        activity = ActividadObra.objects.get(nombre='Nueva actividad')
        response = self.client.post(reverse('editar_actividad', args=[activity.pk]),
                                    self.activity_data(nombre='Actividad corregida', porcentaje_avance='85'))
        self.assertRedirects(response, reverse('lista_avances'), fetch_redirect_response=False)
        activity.refresh_from_db()
        self.assertEqual(activity.nombre, 'Actividad corregida')
        self.assertEqual(activity.porcentaje_avance, 0)

    def test_actividad_invalida_conserva_campos_sin_crear_registro(self):
        count = ActividadObra.objects.count()
        response = self.client.post(reverse('nueva_actividad'), self.activity_data(
            nombre='Actividad con error', fecha_fin_programada=(self.today - timedelta(days=1)).isoformat(),
        ))
        self.assertEqual(response.status_code, 400)
        self.assertIn('fecha_fin_programada', response.context['form'].errors)
        self.assertEqual(response.context['form']['nombre'].value(), 'Actividad con error')
        self.assertEqual(ActividadObra.objects.count(), count)

    def test_registrar_avance_preserva_historial_y_rechaza_fecha_futura(self):
        data = {'actividad': self.activity.pk, 'porcentaje_nuevo': '50', 'fecha': self.today.isoformat(),
                'comentario': 'Avance comprobado'}
        response = self.client.post(reverse('registrar_avance'), data | {'fecha': (self.today + timedelta(days=1)).isoformat()})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(RegistroAvance.objects.exists())
        response = self.client.post(reverse('registrar_avance'), data)
        self.assertRedirects(response, reverse('lista_avances'), fetch_redirect_response=False)
        self.activity.refresh_from_db()
        self.assertEqual(self.activity.porcentaje_avance, 50)
        record = RegistroAvance.objects.get(actividad=self.activity)
        self.assertEqual(record.porcentaje_anterior, 25)
        self.assertEqual(record.comentario, 'Avance comprobado')

    def test_gasto_crear_editar_y_rechazar_importe_invalido(self):
        response = self.client.post(reverse('nuevo_gasto'), self.expense_data())
        self.assertRedirects(response, reverse('lista_gastos'), fetch_redirect_response=False)
        expense = Gasto.objects.get(descripcion='Compra de prueba')
        url = reverse('editar_gasto', args=[expense.pk])
        response = self.client.post(url, self.expense_data(monto='175.00'))
        self.assertEqual(response.status_code, 302)
        response = self.client.post(url, self.expense_data(monto='-1', descripcion='Conservar este dato'))
        self.assertEqual(response.status_code, 400)
        self.assertIn('monto', response.context['form'].errors)
        self.assertEqual(response.context['form']['descripcion'].value(), 'Conservar este dato')
        expense.refresh_from_db()
        self.assertEqual(expense.monto, Decimal('175.00'))

    def test_material_crear_con_movimiento_y_editar_sin_alterar_stock(self):
        response = self.client.post(reverse('nuevo_material'), self.material_data())
        self.assertRedirects(response, reverse('lista_materiales'), fetch_redirect_response=False)
        material = Material.objects.get(nombre='Material nuevo')
        self.assertEqual(material.stock_actual, Decimal('12.50'))
        self.assertEqual(material.movimientos.get().cantidad, Decimal('12.50'))
        url = reverse('editar_material', args=[material.pk])
        response = self.client.post(url, self.material_data(nombre='Material corregido', stock_actual='999'))
        self.assertEqual(response.status_code, 302)
        material.refresh_from_db()
        self.assertEqual(material.nombre, 'Material corregido')
        self.assertEqual(material.stock_actual, Decimal('12.50'))
        response = self.client.post(url, self.material_data(stock_minimo='-1'))
        self.assertEqual(response.status_code, 400)
        self.assertIn('stock_minimo', response.context['form'].errors)

    def test_subida_multiple_conserva_archivos_autor_y_actividad(self):
        response = self.client.post(reverse('subir_evidencia', args=[self.project.pk]), {
            'titulo': 'Fotos del avance', 'categoria': 'avance', 'actividad': self.activity.pk,
            'imagen': [fotografia('uno.png'), fotografia('dos.png')], 'usuario': self.rrhh.pk,
        })
        self.assertRedirects(response, reverse('evidencias_proyecto', args=[self.project.pk]), fetch_redirect_response=False)
        self.assertEqual(self.project.evidencias.count(), 2)
        for evidence in self.project.evidencias.all():
            self.assertEqual(evidence.usuario, self.admin)
            self.assertEqual(evidence.actividad, self.activity)
            self.assertTrue(evidence.imagen.storage.exists(evidence.imagen.name))
            self.assertTrue(evidence.miniatura.storage.exists(evidence.miniatura.name))

    def test_movimiento_rechaza_salida_excesiva_y_registra_entrada(self):
        url = reverse('nuevo_movimiento_material')
        data = {'material': self.material.pk, 'proyecto': self.project.pk, 'tipo': 'salida',
                'cantidad': '11', 'fecha': self.today.isoformat(), 'observaciones': 'Revisión de existencias'}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.context['form'].non_field_errors())
        self.material.refresh_from_db()
        self.assertEqual(self.material.stock_actual, 10)
        self.assertFalse(self.material.movimientos.exists())
        response = self.client.post(url, data | {'tipo': 'entrada', 'cantidad': '3'})
        self.assertRedirects(response, reverse('configuracion:movimientos'), fetch_redirect_response=False)
        self.material.refresh_from_db()
        self.assertEqual(self.material.stock_actual, 13)
        self.assertEqual(self.material.movimientos.get().proyecto, self.project)

    def test_subida_invalida_devuelve_formulario_200_y_conserva_texto(self):
        response = self.client.post(reverse('subir_evidencia', args=[self.project.pk]), {
            'titulo': 'Título que debe conservarse', 'categoria': 'avance',
            'imagen': SimpleUploadedFile('falsa.png', b'no es una imagen', content_type='image/png'),
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('imagen', response.context['form'].errors)
        self.assertEqual(response.context['form']['titulo'].value(), 'Título que debe conservarse')
        self.assertFalse(EvidenciaProyecto.objects.exists())

    def test_subida_rechaza_actividad_de_otro_proyecto(self):
        other = Proyecto.objects.create(nombre='Proyecto ajeno', ubicacion='Lima', fecha_inicio=self.today)
        response = self.client.post(reverse('subir_evidencia', args=[other.pk]), {
            'titulo': 'Relación inválida', 'categoria': 'avance', 'actividad': self.activity.pk,
            'imagen': fotografia(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn('actividad', response.context['form'].errors)
        self.assertFalse(EvidenciaProyecto.objects.exists())

    def test_los_formularios_exigen_csrf_y_aceptan_el_token_recibido(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        for name, args, _ in self.form_routes():
            with self.subTest(name=name):
                self.assertEqual(client.post(reverse(name, args=args), {}).status_code, 403)
        client.get(reverse('nuevo_proyecto'))
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        response = client.post(reverse('nuevo_proyecto'), self.project_data(csrfmiddlewaretoken=token))
        self.assertRedirects(response, reverse('lista_proyectos'), fetch_redirect_response=False)

    def test_los_permisos_siguen_aplicandose_a_get_y_post_ajax(self):
        self.client.force_login(self.rrhh)
        for name, args, _ in self.form_routes():
            with self.subTest(name=name):
                url = reverse(name, args=args)
                self.assertEqual(self.client.get(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)
                self.assertEqual(self.client.post(url, {}, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)

    def test_sesion_anonima_redirige_al_login(self):
        self.client.logout()
        for name, args, _ in self.form_routes():
            with self.subTest(name=name):
                response = self.client.get(reverse(name, args=args), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith(reverse('login')))
