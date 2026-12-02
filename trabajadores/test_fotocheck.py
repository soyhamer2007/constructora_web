from unittest.mock import patch
from django.urls import reverse
from .tests import PersonalAutorizadoTests
from .models import Trabajador


class FotocheckTests(PersonalAutorizadoTests):
    def setUp(self):
        super().setUp()
        self.persona = Trabajador.objects.create(dni='12345678', nombres='María José', apellidos='Pérez Salazar', cargo='Administración')

    def test_descarga_pdf_y_conserva_codigo_qr(self):
        with patch('trabajadores.fotocheck.qrcode.QRCode.add_data', autospec=True) as datos:
            response = self.client.get(reverse('descargar_fotocheck', args=[self.persona.pk]))
            self.assertEqual(datos.call_args.args[1], str(self.persona.pk))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'%PDF-'))
        self.assertIn('attachment;', response['Content-Disposition'])
        self.assertEqual(response['Cache-Control'], 'private, no-store')

    def test_descarga_solo_dentro_de_vista_qr(self):
        url = reverse('descargar_fotocheck', args=[self.persona.pk])
        lista = self.client.get(reverse('lista_trabajadores'))
        self.assertNotContains(lista, url)
        self.assertContains(lista, reverse('ver_credencial', args=[self.persona.pk]))
        vista = self.client.get(reverse('ver_credencial', args=[self.persona.pk]))
        self.assertContains(vista, url)
        self.assertContains(vista, 'María José')
        self.assertContains(vista, '12345678')

    def test_requiere_login(self):
        self.client.logout()
        for nombre in ('descargar_fotocheck', 'ver_credencial'):
            self.assertEqual(self.client.get(reverse(nombre, args=[self.persona.pk])).status_code, 302)

    def test_nombres_extensos_y_caracteres_html(self):
        self.persona.nombres = ('María & Ana <Prueba> ' * 5)[:100]
        self.persona.cargo = 'Coordinación administrativa y contable ' * 2
        self.persona.save()
        self.assertEqual(self.client.get(reverse('descargar_fotocheck', args=[self.persona.pk])).status_code, 200)
