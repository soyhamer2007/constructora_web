from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from proyectos.models import Proyecto
from usuarios.models import PerfilUsuario
from .forms import MontoGastoField
from .models import Gasto
from usuarios.testing import crear_perfil_aprobado


class MontoGastoFieldTests(SimpleTestCase):
    def setUp(self):
        self.field = MontoGastoField(max_digits=12, decimal_places=2)

    def test_miles_y_centavos_se_convierten_sin_cambiar_el_importe(self):
        casos = {
            '10.500': '10500', '10,500': '10500', '10500': '10500',
            '10.500,50': '10500.50', '10,500.50': '10500.50',
            '11.800.80': '11800.80', '11,800,80': '11800.80',
            '10.500.50': '10500.50', '10,500,50': '10500.50',
            '11.800.8': '11800.80', '11,800,8': '11800.80',
            '10500.50': '10500.50', '10500,50': '10500.50',
            '11800.': '11800', '11800,': '11800', '11.800.': '11800',
            '10.50': '10.50', '10,50': '10.50', '10,5': '10.50',
            '0.01': '0.01', '0,01': '0.01', '.50': '0.50', ',50': '0.50',
            '1.234.567,89': '1234567.89', '1,234,567.89': '1234567.89',
            '1.234.567.89': '1234567.89', '1,234,567,89': '1234567.89',
            '10 500,50': '10500.50', '10\u00a0500.50': '10500.50',
            '1\u202f234\u202f567,89': '1234567.89', ' 10.500,50 ': '10500.50',
            '9.999.999.999,99': '9999999999.99',
            '9.999.999.999.99': '9999999999.99',
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(self.field.clean(entrada), Decimal(esperado))

    def test_rechaza_agrupaciones_incorrectas_y_precision_excesiva(self):
        for entrada in ('10.50.0', '1,23,456', '10 50', '.', ',', '+.', '10..',
                        '1 23 456,78', '1000.123', '0.001', '0.500', '10.500,501',
                        '1,234.5678', 'NaN', 'Infinity', '1e5', 'S/ diez', '', ' '):
            with self.subTest(entrada=entrada):
                with self.assertRaises(ValidationError):
                    self.field.clean(entrada)

    def test_respeta_la_capacidad_decimal_del_registro(self):
        for entrada in ('10.000.000.000', '10000000000.00'):
            with self.subTest(entrada=entrada):
                with self.assertRaises(ValidationError):
                    self.field.clean(entrada)


class RegistroMontoGastoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user('gastos_montos')
        crear_perfil_aprobado(usuario=cls.usuario, rol='administrador', activo=True)
        cls.fecha = timezone.localdate()
        cls.proyecto = Proyecto.objects.create(
            nombre='Obra de prueba de importes', ubicacion='Lima', fecha_inicio=cls.fecha,
        )

    def setUp(self):
        self.client.force_login(self.usuario)

    def datos(self, monto, **cambios):
        return {'proyecto': self.proyecto.pk, 'categoria': 'materiales',
                'descripcion': 'Compra de fierros', 'monto': monto,
                'fecha': self.fecha.isoformat(), 'estado': 'pagado'} | cambios

    def test_registra_miles_y_centavos_desde_el_formulario_del_modal(self):
        for entrada, esperado in (('10.500', '10500.00'), ('10.500,50', '10500.50'),
                                  ('11.800.80', '11800.80'), ('11,800,80', '11800.80'),
                                  ('10,500.50', '10500.50'), ('0,01', '0.01')):
            with self.subTest(entrada=entrada):
                respuesta = self.client.post(reverse('nuevo_gasto'), self.datos(entrada),
                                             HTTP_X_REQUESTED_WITH='XMLHttpRequest')
                self.assertRedirects(respuesta, reverse('lista_gastos'), fetch_redirect_response=False)
                self.assertEqual(Gasto.objects.latest('pk').monto, Decimal(esperado))

    def test_editar_conserva_centavos_y_acepta_importes_con_miles(self):
        gasto = Gasto.objects.create(proyecto=self.proyecto, categoria='materiales',
                                    descripcion='Compra original', monto=Decimal('10500.50'), fecha=self.fecha)
        url = reverse('editar_gasto', args=[gasto.pk])
        respuesta = self.client.get(url)
        campo = respuesta.context['form']['monto']
        self.assertIn('type="text"', str(campo))
        self.assertIn('inputmode="decimal"', str(campo))
        self.assertNotIn('placeholder=', str(campo))
        self.assertFalse(campo.help_text)
        self.assertIn('value="10500.50"', str(campo))
        self.assertIn(f'value="{self.fecha.isoformat()}"', str(respuesta.context['form']['fecha']))
        respuesta = self.client.post(url, self.datos(str(campo.value())))
        self.assertEqual(respuesta.status_code, 302)
        gasto.refresh_from_db()
        self.assertEqual(gasto.monto, Decimal('10500.50'))
        respuesta = self.client.post(url, self.datos('25.750.75'))
        self.assertEqual(respuesta.status_code, 302)
        gasto.refresh_from_db()
        self.assertEqual(gasto.monto, Decimal('25750.75'))

    def test_error_en_otro_campo_conserva_el_monto_escrito(self):
        respuesta = self.client.post(reverse('nuevo_gasto'), self.datos('11.800.80', fecha='incorrecta'))
        self.assertEqual(respuesta.status_code, 400)
        form = respuesta.context['form']
        self.assertNotIn('monto', form.errors)
        self.assertEqual(form['monto'].value(), '11.800.80')
        self.assertEqual(form.cleaned_data['monto'], Decimal('11800.80'))
        self.assertFalse(Gasto.objects.exists())

    def test_rechaza_importes_invalidos_sin_crear_registros(self):
        for entrada in ('0', '-10.500', '10.500,501', '10.000.000.000'):
            with self.subTest(entrada=entrada):
                respuesta = self.client.post(reverse('nuevo_gasto'), self.datos(entrada))
                self.assertEqual(respuesta.status_code, 400)
                self.assertIn('monto', respuesta.context['form'].errors)
                self.assertEqual(respuesta.context['form']['monto'].value(), entrada)
                self.assertFalse(Gasto.objects.exists())
