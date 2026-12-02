from html.parser import HTMLParser
from unittest.mock import patch

import qrcode
from datetime import timedelta
from django.utils import timezone
from asignaciones.models import AsignacionProyecto
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from asistencias.models import Asistencia
from materiales.models import Material
from proyectos.models import Proyecto
from trabajadores.models import Trabajador
from usuarios.testing import crear_superusuario_prueba


class FilasTabla(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.filas = []
        self.fila = []
        self.celda = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.fila = []
        elif tag == 'td':
            self.celda = ''

    def handle_data(self, data):
        if self.celda is not None:
            self.celda += data

    def handle_endtag(self, tag):
        if tag == 'td':
            self.fila.append(self.celda.strip())
            self.celda = None
        elif tag == 'tr' and self.fila:
            self.filas.append(self.fila)


class IdentificadoresTests(TestCase):
    def setUp(self):
        self.usuario = crear_superusuario_prueba(username='prueba', is_superuser=True)
        self.client.force_login(self.usuario)

    casos = (
        (Trabajador, 'trabajador', 'trabajadores', {
            'dni': '74596820', 'nombres': 'Mateo', 'apellidos': 'Zuniga',
            'cargo': 'Gerente', 'estado': 'activo', 'telefono': '987654321',
        }),
        (Proyecto, 'proyecto', 'proyectos', {
            'nombre': 'Obra', 'descripcion': '', 'ubicacion': 'Lima',
            'fecha_inicio': '2026-09-21', 'estado': 'planificacion',
        }),
        (Material, 'material', 'materiales', {
            'nombre': 'Cemento', 'unidad_medida': 'bolsa',
            'stock_actual': '10', 'stock_minimo': '2', 'estado': 'activo',
        }),
    )

    def test_crear_editar_eliminar_sin_identificadores_manuales(self):
        for modelo, singular, plural, datos in self.casos:
            with self.subTest(modelo=modelo):
                self.assertNotIn('codigo', [f.name for f in modelo._meta.fields])
                response = self.client.post(reverse(f'nuevo_{singular}'), datos)
                self.assertEqual(response.status_code, 302)
                registro = modelo.objects.get()
                pk = registro.pk
                self.assertIsInstance(pk, int)
                form = self.client.get(reverse(f'editar_{singular}', args=[pk]), follow=True)
                self.assertEqual(form.status_code, 200)
                self.assertNotContains(form, 'name="codigo"')
                self.assertNotContains(form, 'name="id"')
                self.assertContains(form, f'value="{datos.get("dni", datos.get("nombre"))}"')
                response = self.client.post(reverse(f'editar_{singular}', args=[pk]), {
                    **datos, 'estado': 'inactivo' if singular != 'proyecto' else 'finalizado',
                    'id': pk + 1000,
                })
                self.assertEqual(response.status_code, 302)
                registro.refresh_from_db()
                self.assertEqual(registro.pk, pk)
                self.assertEqual(modelo.objects.count(), 1)
                self.assertEqual(registro.estado, 'finalizado' if singular == 'proyecto' else 'inactivo')
                confirmation = self.client.get(reverse(f'eliminar_{singular}', args=[pk]))
                self.assertEqual(confirmation.status_code, 200)
                self.assertTrue(modelo.objects.filter(pk=pk).exists())
                self.assertEqual(self.client.post(reverse(f'eliminar_{singular}', args=[pk])).status_code, 302)
                self.assertEqual(modelo.objects.filter(pk=pk).exists(), singular == 'material')

    def test_contadores_visuales_con_huecos_sin_renumerar_pk(self):
        for modelo, singular, plural, datos in self.casos:
            with self.subTest(modelo=modelo):
                registros = []
                for i in range(3):
                    valores = dict(datos)
                    if singular == 'trabajador':
                        valores['dni'] = str(74596820 + i)
                    registros.append(modelo.objects.create(**valores))
                registros[1].delete()
                response = self.client.get(reverse(f'lista_{plural}'))
                self.assertNotContains(response, 'name="codigo"')
                if singular == 'proyecto':
                    # El portafolio usa tarjetas con referencias persistentes, no filas numeradas.
                    for registro in (registros[0], registros[2]):
                        self.assertContains(response, f'data-project-card data-project-id="{registro.pk}"', count=1)
                        self.assertContains(response, f'PROYECTO #{registro.pk}')
                else:
                    self.assertContains(response, 'ID')
                    filas = FilasTabla(response.content.decode()).filas
                    self.assertEqual([fila[0] for fila in filas[:2]], ['1', '2'])
                self.assertSetEqual(set(modelo.objects.values_list('pk', flat=True)), {registros[0].pk, registros[2].pk})

    def test_qr_usa_pk_y_registra_asistencia(self):
        trabajador = Trabajador.objects.create(**self.casos[0][3], tipo_trabajador='obra')
        proyecto = Proyecto.objects.create(**self.casos[1][3])
        AsignacionProyecto.objects.create(trabajador=trabajador, proyecto=proyecto,
                                         cargo_en_obra='Operario', fecha_inicio=timezone.localdate())
        self.client.force_login(self.usuario)
        qr = qrcode.QRCode()
        with patch('trabajadores.views.qrcode.QRCode', return_value=qr):
            with patch.object(qr, 'add_data', wraps=qr.add_data) as add_data:
                response = self.client.get(reverse('generar_qr_trabajador', args=[trabajador.pk]))
                add_data.assert_called_once_with(str(trabajador.pk))
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertTrue(response.content.startswith(b'\x89PNG'))
        response = self.client.get(reverse('buscar_trabajador_qr'), {'trabajador_id': trabajador.pk})
        self.assertTrue(response.json()['ok'])
        self.assertEqual(response.json()['trabajador']['id'], trabajador.pk)
        self.assertNotIn('codigo', response.json()['trabajador'])
        for tipo in ['entrada', 'salida']:
            Asistencia.objects.filter(trabajador=trabajador).update(fecha_registro=timezone.now() - timedelta(minutes=1))
            response = self.client.post(reverse('registrar_asistencia_qr'), {
                'trabajador_id': trabajador.pk, 'proyecto_id': proyecto.pk,
            })
            self.assertEqual(response.json()['tipo'], tipo)
        self.assertEqual(Asistencia.objects.filter(trabajador_id=trabajador.pk, proyecto_id=proyecto.pk).count(), 2)
        for valor in ['', 'TR-001', '0', '-1', '1.2', '9' * 30, '9223372036854775808', str(trabajador.pk + 9999)]:
            with self.subTest(qr=valor):
                self.assertFalse(self.client.get(reverse('buscar_trabajador_qr'), {'trabajador_id': valor}).json()['ok'])
        trabajador.estado = 'inactivo'
        trabajador.save()
        self.assertFalse(self.client.get(reverse('buscar_trabajador_qr'), {'trabajador_id': trabajador.pk}).json()['ok'])
        response = self.client.get(reverse('buscar_trabajadores'), {'q': trabajador.dni})
        self.assertEqual(response.json()['results'][0]['id'], trabajador.pk)
        self.assertNotIn('codigo', response.json()['results'][0])
