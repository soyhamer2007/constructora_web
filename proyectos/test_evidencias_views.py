"""Pruebas de los flujos y límites de acceso de las evidencias fotográficas."""
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from usuarios.models import PerfilUsuario
from .models import EvidenciaProyecto, Proyecto
from usuarios.testing import crear_perfil_aprobado


def imagen_prueba():
    stream = BytesIO()
    Image.new('RGB', (100, 70), '#f59e0b').save(stream, 'PNG')
    return SimpleUploadedFile('obra.png', stream.getvalue(), content_type='image/png')


class EvidenciasViewsTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media = TemporaryDirectory()
        cls.media_settings = override_settings(MEDIA_ROOT=cls.media.name)
        cls.media_settings.enable()

    @classmethod
    def tearDownClass(cls):
        cls.media_settings.disable()
        cls.media.cleanup()
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.proyecto = Proyecto.objects.create(nombre='Colegio', ubicacion='Lima', fecha_inicio=date(2026, 1, 1))
        cls.otro_proyecto = Proyecto.objects.create(nombre='Colegio', ubicacion='Callao', fecha_inicio=date(2026, 1, 1))
        cls.usuarios = {}
        for nombre, rol in [('admin', 'administrador'), ('supervisor', 'supervisor'), ('otro', 'supervisor'), ('rrhh', 'rrhh')]:
            usuario = get_user_model().objects.create_user(username=nombre)
            crear_perfil_aprobado(usuario=usuario, rol=rol, activo=True)
            cls.usuarios[nombre] = usuario

    def setUp(self):
        self.client.force_login(self.usuarios['admin'])

    def url(self, nombre, evidencia=None, proyecto=None, variante=None):
        kwargs = {'id': (proyecto or self.proyecto).pk}
        if evidencia:
            kwargs['evidencia_id'] = evidencia.pk
        if variante:
            kwargs['variante'] = variante
        return reverse(nombre, kwargs=kwargs)

    def cargar(self, **datos):
        payload = {'titulo': 'Proceso de cimentación', 'descripcion': 'Inspección de obra',
                   'categoria': 'avance', 'imagen': imagen_prueba()}
        payload.update(datos)
        response = self.client.post(self.url('subir_evidencia'), payload)
        self.assertRedirects(response, self.url('evidencias_proyecto'))
        return self.proyecto.evidencias.latest('pk')

    def test_carga_asigna_proyecto_y_autor_del_servidor_y_genera_miniatura(self):
        evidencia = self.cargar(proyecto=self.otro_proyecto.pk, usuario=self.usuarios['otro'].pk)
        self.assertEqual(evidencia.proyecto, self.proyecto)
        self.assertEqual(evidencia.usuario, self.usuarios['admin'])
        self.assertTrue(evidencia.imagen.storage.exists(evidencia.imagen.name))
        self.assertTrue(evidencia.miniatura.storage.exists(evidencia.miniatura.name))
        self.assertEqual(self.otro_proyecto.evidencias.count(), 0)

    def test_anonimo_no_puede_ver_galeria_detalle_ni_archivos(self):
        evidencia = self.cargar()
        self.client.logout()
        for nombre in ('detalle_proyecto', 'evidencias_proyecto', 'subir_evidencia'):
            self.assertEqual(self.client.get(self.url(nombre)).status_code, 302)
        for variante in ('original', 'miniatura'):
            self.assertEqual(self.client.get(self.url('archivo_evidencia', evidencia, variante=variante)).status_code, 302)

    def test_fotos_y_acciones_no_aceptan_id_de_otro_proyecto(self):
        evidencia = self.cargar()
        for nombre in ('detalle_evidencia', 'eliminar_evidencia'):
            self.assertEqual(self.client.get(self.url(nombre, evidencia, self.otro_proyecto)).status_code, 404)
        self.assertEqual(self.client.get(self.url('archivo_evidencia', evidencia, self.otro_proyecto, 'original')).status_code, 404)

    def test_rrhh_consulta_pero_no_carga_borra_ni_ve_gastos(self):
        evidencia = self.cargar()
        self.client.force_login(self.usuarios['rrhh'])
        self.assertEqual(self.client.get(self.url('evidencias_proyecto')).status_code, 200)
        self.assertEqual(self.client.get(self.url('subir_evidencia')).status_code, 403)
        self.assertEqual(self.client.post(self.url('eliminar_evidencia', evidencia)).status_code, 403)
        self.assertEqual(self.client.get(self.url('detalle_proyecto'), {'pestana': 'gastos'}).status_code, 403)

    def test_supervisor_solo_elimina_evidencias_propias(self):
        ajena = self.cargar()
        self.client.force_login(self.usuarios['supervisor'])
        propia = self.cargar()
        self.assertEqual(self.client.post(self.url('eliminar_evidencia', ajena)).status_code, 403)
        self.assertEqual(self.client.post(self.url('eliminar_evidencia', propia)).status_code, 302)
        self.assertTrue(EvidenciaProyecto.objects.filter(pk=ajena.pk).exists())

    def test_perfil_inactivo_y_sin_perfil_no_acceden(self):
        usuario = self.usuarios['supervisor']
        usuario.perfil.activo = False
        usuario.perfil.save()
        self.client.force_login(usuario)
        self.assertEqual(self.client.get(self.url('evidencias_proyecto')).status_code, 403)
        self.client.force_login(get_user_model().objects.create_user(username='sinperfil'))
        self.assertEqual(self.client.get(self.url('detalle_proyecto')).status_code, 403)

    def test_eliminacion_get_solo_confirma_post_limpia_archivos(self):
        evidencia = self.cargar()
        nombres = [evidencia.imagen.name, evidencia.miniatura.name]
        storage = evidencia.imagen.storage
        self.assertEqual(self.client.get(self.url('eliminar_evidencia', evidencia)).status_code, 200)
        self.assertTrue(EvidenciaProyecto.objects.filter(pk=evidencia.pk).exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(self.url('eliminar_evidencia', evidencia)).status_code, 302)
        self.assertFalse(EvidenciaProyecto.objects.filter(pk=evidencia.pk).exists())
        self.assertTrue(all(not storage.exists(nombre) for nombre in nombres))

    def test_post_sin_csrf_no_carga_ni_elimina(self):
        evidencia = self.cargar()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.usuarios['admin'])
        self.assertEqual(client.post(self.url('subir_evidencia'), {'titulo': 'Sin token', 'categoria': 'avance', 'imagen': imagen_prueba()}).status_code, 403)
        self.assertEqual(client.post(self.url('eliminar_evidencia', evidencia)).status_code, 403)
        self.assertEqual(self.proyecto.evidencias.count(), 1)

    def test_imagen_falsa_muestra_error_y_no_persiste(self):
        response = self.client.post(self.url('subir_evidencia'), {
            'titulo': 'Inválido', 'categoria': 'avance',
            'imagen': SimpleUploadedFile('falsa.png', b'<script>alert(1)</script>', content_type='image/png'),
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors.get('imagen'))
        self.assertFalse(self.proyecto.evidencias.exists())

    def test_archivo_se_entrega_privado_y_con_mime_real(self):
        evidencia = self.cargar()
        for variante, tipo in [('original', 'image/png'), ('miniatura', 'image/jpeg')]:
            response = self.client.get(self.url('archivo_evidencia', evidencia, variante=variante))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], tipo)
            self.assertIn('no-store', response['Cache-Control'])
            self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
            self.assertTrue(b''.join(response.streaming_content))

    def test_filtro_y_paginacion_sin_mezclar_proyectos(self):
        self.cargar(categoria='inspeccion', titulo='Inspección propia')
        for numero in range(13):
            EvidenciaProyecto.objects.create(proyecto=self.proyecto, titulo=f'Avance {numero}', categoria='avance', imagen='no-se-solicita.png')
        EvidenciaProyecto.objects.create(proyecto=self.otro_proyecto, titulo='Evidencia ajena', categoria='avance', imagen='no-se-solicita.png')
        response = self.client.get(self.url('evidencias_proyecto'), {'categoria': 'avance'})
        self.assertEqual(response.context['page_obj'].paginator.count, 13)
        self.assertEqual(len(response.context['page_obj']), 12)
        self.assertNotContains(response, 'Evidencia ajena')
        self.assertEqual(self.client.get(self.url('evidencias_proyecto'), {'categoria': 'inexistente'}).status_code, 404)

    def test_cinco_pestanas_y_enlace_desde_tarjeta(self):
        for pestana in ('informacion', 'equipo', 'gastos', 'avance', 'evidencias'):
            with self.subTest(pestana=pestana):
                response = self.client.get(self.url('detalle_proyecto'), {'pestana': pestana})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'Evidencias')
                self.assertContains(response, 'Materiales')
                self.assertContains(response, 'Analizar este proyecto con IA')
        response = self.client.get(reverse('lista_proyectos'))
        self.assertContains(response, self.url('evidencias_proyecto'))
        self.assertContains(response, 'Vista tarjetas')
        self.assertContains(response, 'Vista tabla')
        self.assertContains(response, 'Consultar gastos')
        self.assertContains(response, 'Analizar')
        self.assertEqual(self.client.get(self.url('detalle_proyecto'), {'pestana': 'otra'}).status_code, 404)

    def test_texto_de_usuario_se_escapa(self):
        self.cargar(titulo='<script>no ejecutar</script>')
        response = self.client.get(self.url('evidencias_proyecto'))
        self.assertContains(response, '&lt;script&gt;no ejecutar&lt;/script&gt;')
        self.assertNotContains(response, '<script>no ejecutar</script>')
