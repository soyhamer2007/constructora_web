from django.test import SimpleTestCase
from django.urls import reverse, resolve


class MaterialesUrlsTests(SimpleTestCase):
    def test_url_materiales_existe(self):
        url = reverse('lista_materiales')
        self.assertEqual(resolve(url).view_name, 'lista_materiales')

    def test_url_nuevo_material_existe(self):
        url = reverse('nuevo_material')
        self.assertEqual(resolve(url).view_name, 'nuevo_material')

    def test_url_nuevo_movimiento_material_existe(self):
        url = reverse('nuevo_movimiento_material')
        self.assertEqual(resolve(url).view_name, 'nuevo_movimiento_material')
