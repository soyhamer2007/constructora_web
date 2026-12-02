"""Cobertura HTTP de permisos, descargas y selección inequívoca de proyectos."""
from datetime import date, datetime, timezone as datetime_timezone
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from gastos.models import Gasto
from proyectos.models import Proyecto
from usuarios.models import PerfilUsuario

from .catalogo import EXPORTACIONES_EXCEL, REPORTES_PDF
from .permisos import puede_generar
from .test_pdf import contenido_pdf
from usuarios.testing import crear_perfil_aprobado
from usuarios.testing import crear_superusuario_prueba


class ReportesHTTPTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proyecto = Proyecto.objects.create(
            nombre='Obra homónima', ubicacion='UBICACION_PROPIA', fecha_inicio=date(2026, 1, 1),
        )
        cls.otro = Proyecto.objects.create(
            nombre='Obra homónima', ubicacion='UBICACION_AJENA', fecha_inicio=date(2026, 1, 1),
        )
        for proyecto, monto, descripcion in (
            (cls.proyecto, '12.30', 'GASTO_PROPIO'), (cls.otro, '999.90', 'GASTO_AJENO'),
        ):
            Gasto.objects.create(proyecto=proyecto, categoria='materiales', descripcion=descripcion,
                                 monto=monto, fecha=date(2026, 1, 2))
        cls.usuarios = {}
        for rol in ('administrador', 'gerente', 'supervisor', 'rrhh'):
            usuario = get_user_model().objects.create_user(username=rol)
            crear_perfil_aprobado(usuario=usuario, rol=rol)
            cls.usuarios[rol] = usuario
        cls.sin_perfil = get_user_model().objects.create_user(username='staff_sin_perfil', is_staff=True)
        cls.superusuario = crear_superusuario_prueba(username='superusuario', is_superuser=True)

    def destinos(self):
        yield reverse('reportes:inicio')
        for formato, catalogo in (('pdf', REPORTES_PDF), ('excel', EXPORTACIONES_EXCEL)):
            for reporte in catalogo:
                yield reverse(f'reportes:{formato}', args=[reporte['tipo']])

    def test_todos_los_endpoints_exigen_autenticacion(self):
        for url in self.destinos():
            with self.subTest(url=url):
                respuesta = self.client.get(url)
                self.assertEqual(respuesta.status_code, 302)
                self.assertIn(reverse('login'), respuesta['Location'])

    def test_staff_sin_perfil_no_concede_acceso(self):
        self.client.force_login(self.sin_perfil)
        for url in self.destinos():
            with self.subTest(url=url):
                self.client.force_login(self.sin_perfil)
                self.assertEqual(self.client.get(url, {'proyecto': self.proyecto.pk}).status_code, 403)
                self.assertNotIn('_auth_user_id', self.client.session)

    def test_matriz_de_roles_se_valida_en_servidor_y_tarjetas(self):
        esperados = {
            'administrador': {'general', 'financiero', 'avance', 'materiales', 'gastos', 'trabajadores', 'avances'},
            'gerente': {'general', 'financiero', 'avance', 'materiales', 'gastos', 'avances'},
            'supervisor': {'avance', 'materiales', 'avances'},
            'rrhh': {'trabajadores'},
        }
        for rol, permitidos in esperados.items():
            self.client.force_login(self.usuarios[rol])
            inicio = self.client.get(reverse('reportes:inicio'))
            self.assertEqual(inicio.status_code, 200)
            visibles = {reporte['tipo'] for reporte in inicio.context['reportes_pdf'] + inicio.context['exportaciones']}
            self.assertEqual(visibles, permitidos)
            for formato, catalogo in (('pdf', REPORTES_PDF), ('excel', EXPORTACIONES_EXCEL)):
                for reporte in catalogo:
                    tipo = reporte['tipo']
                    with self.subTest(rol=rol, formato=formato, tipo=tipo):
                        respuesta = self.client.get(reverse(f'reportes:{formato}', args=[tipo]), {'proyecto': self.proyecto.pk})
                        self.assertEqual(respuesta.status_code, 200 if tipo in permitidos else 403)
                        b''.join(respuesta.streaming_content) if respuesta.streaming else None

    def test_superusuario_aprobado_accede(self):
        self.client.force_login(self.superusuario)
        for url in self.destinos():
            with self.subTest(url=url):
                respuesta = self.client.get(url, {'proyecto': self.proyecto.pk})
                self.assertEqual(respuesta.status_code, 200)
                b''.join(respuesta.streaming_content) if respuesta.streaming else None

    def test_perfil_inactivo_deniega_descargas_y_cuenta_inactiva_no_autentica(self):
        usuario = self.usuarios['administrador']
        PerfilUsuario.objects.filter(usuario=usuario).update(activo=False)
        self.client.force_login(usuario)
        for url in self.destinos():
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(url, {'proyecto': self.proyecto.pk}).status_code, 403)
            self.assertNotIn('_auth_user_id', self.client.session)
        self.superusuario.is_active = False
        self.superusuario.save(update_fields=['is_active'])
        self.client.force_login(self.superusuario)
        self.assertEqual(self.client.get(reverse('reportes:inicio')).status_code, 302)
        self.assertFalse(puede_generar(self.superusuario, 'general'))

    def test_ids_invalidos_no_producen_descargas_generales(self):
        self.client.force_login(self.usuarios['administrador'])
        for valor in ('no-numero', '-1', '99999999', '1.5', '9' * 100):
            with self.subTest(valor=valor):
                self.assertEqual(self.client.get(reverse('reportes:inicio'), {'proyecto': valor}).status_code, 400)
                for formato, tipo in (('pdf', 'materiales'), ('excel', 'gastos')):
                    respuesta = self.client.get(reverse(f'reportes:{formato}', args=[tipo]), {'proyecto': valor})
                    self.assertEqual(respuesta.status_code, 404)

    def test_pdf_de_proyecto_exige_seleccion_y_rechaza_tipos_desconocidos(self):
        self.client.force_login(self.usuarios['administrador'])
        for tipo in ('general', 'financiero', 'avance'):
            self.assertEqual(self.client.get(reverse('reportes:pdf', args=[tipo])).status_code, 404)
        for formato in ('pdf', 'excel'):
            self.assertEqual(self.client.get(reverse(f'reportes:{formato}', args=['usuarios'])).status_code, 404)

    def test_endpoints_solo_admiten_get(self):
        self.client.force_login(self.usuarios['administrador'])
        for url in self.destinos():
            self.assertEqual(self.client.post(url, {'proyecto': self.proyecto.pk}).status_code, 405)

    def test_attachment_tipo_y_no_cache_de_los_ocho_formatos(self):
        self.client.force_login(self.usuarios['administrador'])
        for formato, catalogo, mime in (
            ('pdf', REPORTES_PDF, 'application/pdf'),
            ('excel', EXPORTACIONES_EXCEL, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
        ):
            for reporte in catalogo:
                tipo = reporte['tipo']
                with self.subTest(formato=formato, tipo=tipo):
                    respuesta = self.client.get(reverse(f'reportes:{formato}', args=[tipo]), {'proyecto': self.proyecto.pk})
                    self.assertEqual(respuesta['Content-Type'], mime)
                    extension = 'pdf' if formato == 'pdf' else 'xlsx'
                    self.assertIn(f'IIC-{tipo}-proyecto-{self.proyecto.pk}-', respuesta['Content-Disposition'])
                    self.assertIn(f'.{extension}', respuesta['Content-Disposition'])
                    self.assertTrue(respuesta['Content-Disposition'].startswith('attachment;'))
                    self.assertIn('no-store', respuesta['Cache-Control'])
                    contenido = b''.join(respuesta.streaming_content)
                    self.assertTrue(contenido.startswith(b'%PDF-' if formato == 'pdf' else b'PK'))

    def test_homonimos_no_mezclan_contenido_en_pdf_ni_excel(self):
        self.client.force_login(self.usuarios['administrador'])
        seleccion = self.client.get(reverse('reportes:inicio'))
        self.assertContains(seleccion, f'{self.proyecto.nombre} · {self.proyecto.ubicacion} (#{self.proyecto.pk})')
        self.assertContains(seleccion, f'{self.otro.nombre} · {self.otro.ubicacion} (#{self.otro.pk})')
        respuesta = self.client.get(reverse('reportes:pdf', args=['financiero']), {'proyecto': self.proyecto.pk})
        contenido = contenido_pdf(b''.join(respuesta.streaming_content))
        self.assertIn(b'UBICACION_PROPIA', contenido)
        self.assertIn(b'GASTO_PROPIO', contenido)
        self.assertNotIn(b'UBICACION_AJENA', contenido)
        self.assertNotIn(b'GASTO_AJENO', contenido)
        respuesta = self.client.get(reverse('reportes:excel', args=['gastos']), {'proyecto': self.proyecto.pk})
        libro = load_workbook(BytesIO(b''.join(respuesta.streaming_content)))
        self.assertEqual(libro['Gastos']['E8'].value, 'GASTO_PROPIO')
        self.assertNotIn('GASTO_AJENO', [celda.value for fila in libro['Gastos'] for celda in fila])

    def test_permisos_se_comprueban_antes_de_generar_archivos(self):
        self.client.force_login(self.usuarios['rrhh'])
        with patch('reportes.servicios.pdf.generar_pdf') as pdf, patch('reportes.servicios.excel.generar_excel') as excel:
            self.client.get(reverse('reportes:pdf', args=['financiero']), {'proyecto': self.proyecto.pk})
            self.client.get(reverse('reportes:excel', args=['gastos']), {'proyecto': self.proyecto.pk})
            pdf.assert_not_called()
            excel.assert_not_called()

    def test_supervisor_no_recibe_importes_en_reporte_de_avance(self):
        self.client.force_login(self.usuarios['supervisor'])
        respuesta = self.client.get(reverse('reportes:pdf', args=['avance']), {'proyecto': self.proyecto.pk})
        contenido = contenido_pdf(b''.join(respuesta.streaming_content))
        self.assertNotIn(b'12.30', contenido)
        self.assertNotIn(b'GASTO_PROPIO', contenido)
        self.assertNotIn(b'GASTO_AJENO', contenido)

    def test_descargas_usan_fecha_lima_en_cambio_de_dia_utc(self):
        instante = datetime(2026, 10, 7, 2, 30, tzinfo=datetime_timezone.utc)
        with patch('django.utils.timezone.now', return_value=instante):
            self.client.force_login(self.usuarios['administrador'])
            respuesta = self.client.get(reverse('reportes:pdf', args=['general']), {'proyecto': self.proyecto.pk})
            self.assertIn('-20261006.pdf', respuesta['Content-Disposition'])
            contenido = contenido_pdf(b''.join(respuesta.streaming_content))
            self.assertIn(b'06/10/2026', contenido)
            self.assertIn(b'21:30', contenido)
            respuesta = self.client.get(reverse('reportes:excel', args=['gastos']), {'proyecto': self.proyecto.pk})
            self.assertIn('-20261006.xlsx', respuesta['Content-Disposition'])
            libro = load_workbook(BytesIO(b''.join(respuesta.streaming_content)))
            self.assertIn('06/10/2026 21:30', libro['Gastos']['A5'].value)
