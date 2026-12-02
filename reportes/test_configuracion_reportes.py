"""Personalización empresarial sin alterar datos, permisos ni formatos previos."""

from datetime import date
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from openpyxl import load_workbook
from PIL import Image

from proyectos.models import Proyecto
from usuarios.models import PerfilUsuario

from .servicios.excel import _Libro
from .servicios.pdf import generar_pdf
from .test_pdf import contenido_pdf, datos_pdf_ejemplo
from usuarios.testing import crear_perfil_aprobado


def empresa_ejemplo(**cambios):
    return SimpleNamespace(**{
        'nombre_comercial': 'Constructora Andina', 'razon_social': 'Andina SAC',
        'ruc': '20123456789', 'direccion': 'Av. Ingenieria 123',
        'telefono': '+51 900123456', 'correo': 'obras@andina.test', 'logo': None,
        **cambios,
    })


def configuracion_ejemplo(**cambios):
    return SimpleNamespace(**{
        'encabezado': 'CONTROL DE OBRAS', 'pie_pagina': 'DOCUMENTO INTERNO',
        'mostrar_logo': True, 'tipos_habilitados': ['general', 'financiero', 'avance', 'materiales'],
        **cambios,
    })


class LogoMemoria:
    """El mismo contrato de apertura que un FieldFile con cualquier storage."""

    def __init__(self):
        salida = BytesIO()
        Image.new('RGB', (40, 20), color='#16324f').save(salida, format='PNG')
        self.contenido = salida.getvalue()

    def open(self, modo):
        return BytesIO(self.contenido)


class BrandingReportesTests(SimpleTestCase):
    def test_pdf_utiliza_identidad_encabezado_pie_y_metadatos(self):
        pdf = generar_pdf(
            'general', datos_pdf_ejemplo(), empresa=empresa_ejemplo(),
            configuracion=configuracion_ejemplo(),
        ).read()
        contenido = contenido_pdf(pdf)
        for esperado in (b'Constructora Andina', b'Andina SAC', b'20123456789',
                         b'Av. Ingenieria 123', b'obras@andina.test',
                         b'CONTROL DE OBRAS', b'DOCUMENTO INTERNO'):
            self.assertIn(esperado, contenido)
        self.assertIn(b'/Author (Constructora Andina)', pdf)
        self.assertNotIn(b'IIC INGENIEROS', contenido)

    def test_pdf_respeta_logo_activado_y_desactivado(self):
        empresa = empresa_ejemplo(logo=LogoMemoria())
        for habilitado in (True, False):
            with self.subTest(habilitado=habilitado):
                pdf = generar_pdf(
                    'general', datos_pdf_ejemplo(), empresa=empresa,
                    configuracion=configuracion_ejemplo(mostrar_logo=habilitado),
                ).read()
                self.assertEqual(b'/Subtype /Image' in pdf, habilitado)

    def test_logo_retirado_del_storage_no_bloquea_pdf_ni_excel(self):
        with patch.object(LogoMemoria, 'open', side_effect=FileNotFoundError):
            empresa = empresa_ejemplo(logo=LogoMemoria())
            pdf = generar_pdf('general', datos_pdf_ejemplo(), empresa=empresa).read()
            self.assertTrue(pdf.startswith(b'%PDF-'))
            self.assertNotIn(b'/Subtype /Image', pdf)
            libro = _Libro(None, empresa=empresa)
            self.assertIsNone(libro.logo)

    def test_pdf_escapa_marcas_y_ajusta_encabezados_extensos(self):
        encabezado = ('<b>texto literal</b> & CONTROL ' * 30) + 'FIN_ENCABEZADO'
        pdf = generar_pdf(
            'general', datos_pdf_ejemplo(), empresa=empresa_ejemplo(),
            configuracion=configuracion_ejemplo(encabezado=encabezado),
        ).read()
        self.assertIn(b'FIN_ENCABEZADO', contenido_pdf(pdf))

    def test_tipo_pdf_deshabilitado_se_rechaza_en_renderizador(self):
        with self.assertRaisesMessage(ValueError, 'deshabilitado'):
            generar_pdf('general', datos_pdf_ejemplo(), configuracion=configuracion_ejemplo(tipos_habilitados=[]))

    def test_excel_mantiene_filas_y_tipos_con_identidad_y_logo(self):
        libro = _Libro(
            None, empresa=empresa_ejemplo(logo=LogoMemoria()),
            configuracion=configuracion_ejemplo(),
        )
        hoja = libro.hoja('Datos', 'Reporte', ['ID', 'Nombre', 'Monto', 'Fecha'], [10, 30, 20, 20])
        libro.filas(hoja, [(1, 'Registro', 100, date(2026, 10, 12))])
        resultado = load_workbook(libro.guardar())
        hoja = resultado['Datos']
        self.assertEqual(resultado.properties.creator, 'Constructora Andina')
        self.assertEqual(hoja['A1'].value, 'Constructora Andina')
        for esperado in ('CONTROL DE OBRAS', 'Andina SAC', '20123456789', 'obras@andina.test'):
            self.assertIn(esperado, hoja['A3'].value)
        self.assertEqual(hoja.oddFooter.left.text, 'DOCUMENTO INTERNO')
        self.assertEqual(hoja['A7'].value, 'ID')
        self.assertEqual(hoja['A8'].value, 1)
        self.assertEqual(hoja['C8'].data_type, 'n')
        self.assertEqual(len(hoja._images), 1)
        self.assertEqual(hoja.freeze_panes, 'A8')

    def test_excel_texto_configurable_no_se_interpreta_como_formula_ni_codigo_impresion(self):
        libro = _Libro(
            None, empresa=empresa_ejemplo(nombre_comercial='=1+1'),
            configuracion=configuracion_ejemplo(pie_pagina='Documento &P literal', mostrar_logo=False),
        )
        libro.hoja('Datos', 'Reporte', ['Dato', 'Valor'], [30, 30])
        hoja = load_workbook(libro.guardar())['Datos']
        self.assertEqual(hoja['A1'].value, '=1+1')
        self.assertEqual(hoja['A1'].data_type, 's')
        self.assertEqual(hoja.oddFooter.left.text, 'Documento &&P literal')
        self.assertEqual(hoja._images, [])


class ConfiguracionReportesHTTPTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proyecto = Proyecto.objects.create(
            nombre='Obra Empresarial', ubicacion='Lima', fecha_inicio=date(2026, 1, 1),
        )
        cls.admin = get_user_model().objects.create_user(username='admin_reportes_config')
        crear_perfil_aprobado(usuario=cls.admin, rol='administrador')
        cls.supervisor = get_user_model().objects.create_user(username='supervisor_reportes_config')
        crear_perfil_aprobado(usuario=cls.supervisor, rol='supervisor')

    def setUp(self):
        self.client.force_login(self.admin)
        self.configuracion = configuracion_ejemplo()
        for nombre, valor in (('_configuracion_reportes', self.configuracion), ('_empresa', empresa_ejemplo())):
            parche = patch('reportes.views.' + nombre, return_value=valor)
            parche.start()
            self.addCleanup(parche.stop)

    def test_tarjetas_y_descarga_respetan_reportes_deshabilitados(self):
        self.configuracion.tipos_habilitados = ['avance']
        respuesta = self.client.get(reverse('reportes:inicio'))
        self.assertEqual([item['tipo'] for item in respuesta.context['reportes_pdf']], ['avance'])
        with patch('reportes.servicios.datos.obtener_datos_proyecto') as obtener_datos:
            respuesta = self.client.get(reverse('reportes:pdf', args=['general']), {'proyecto': self.proyecto.pk})
        self.assertEqual(respuesta.status_code, 404)
        obtener_datos.assert_not_called()

    def test_configuracion_no_concede_permisos_financieros_al_supervisor(self):
        self.client.force_login(self.supervisor)
        with patch('reportes.views._configuracion_reportes') as configuracion:
            respuesta = self.client.get(reverse('reportes:pdf', args=['financiero']), {'proyecto': self.proyecto.pk})
        self.assertEqual(respuesta.status_code, 403)
        configuracion.assert_not_called()

    def test_vistas_pasan_snapshots_a_pdf_y_excel(self):
        for formato in ('pdf', 'excel'):
            with self.subTest(formato=formato):
                with patch('reportes.servicios.' + formato + '.generar_' + formato, return_value=BytesIO(b'archivo')) as generar:
                    respuesta = self.client.get(
                        reverse('reportes:' + formato, args=['materiales']),
                        {'proyecto': self.proyecto.pk},
                    )
                    self.assertEqual(respuesta.status_code, 200)
                    self.assertIn('constructora-andina-', respuesta['Content-Disposition'])
                    self.assertEqual(generar.call_args.kwargs['empresa'].ruc, '20123456789')
                    self.assertIs(generar.call_args.kwargs['configuracion'], self.configuracion)
                    b''.join(respuesta.streaming_content) if respuesta.streaming else None
