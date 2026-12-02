"""Pruebas con imágenes reales y almacenamiento temporal; no usa archivos de usuarios."""
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from proyectos.forms import EvidenciaProyectoForm
from proyectos.models import EvidenciaProyecto, Proyecto
from proyectos.permisos import puede_eliminar_evidencia, puede_subir_evidencia, puede_ver_proyecto
from proyectos.servicios.evidencias import guardar_evidencia, resumen_evidencias
from usuarios.models import PerfilUsuario
from usuarios.testing import crear_perfil_aprobado


def archivo_imagen(*, formato='PNG', nombre='foto.png', size=(80, 40), modo='RGB', color='white', exif=None):
    contenido = BytesIO()
    opciones = {'exif': exif} if exif is not None else {}
    Image.new(modo, size, color).save(contenido, format=formato, **opciones)
    return SimpleUploadedFile(nombre, contenido.getvalue(), content_type='image/png')


def formulario(archivo=None, **datos):
    return EvidenciaProyectoForm(
        data={'titulo': 'Cimentación del bloque A', 'descripcion': 'Avance registrado.', 'categoria': 'avance', **datos},
        files={'imagen': archivo if archivo is not None else archivo_imagen()},
    )


class ValidacionImagenTests(SimpleTestCase):
    def test_rechaza_archivo_disfrazado_de_imagen(self):
        form = formulario(SimpleUploadedFile('foto.jpg', b'<script>alert(1)</script>', content_type='image/jpeg'))
        self.assertFalse(form.is_valid())
        self.assertIn('imagen', form.errors)

    def test_rechaza_gif_aunque_se_llame_jpg(self):
        form = formulario(archivo_imagen(formato='GIF', nombre='foto.jpg'))
        self.assertFalse(form.is_valid())
        self.assertIn('Solo se admiten', str(form.errors))

    def test_acepta_jpg_png_y_webp_reales(self):
        for formato, nombre in [('JPEG', 'foto.jpg'), ('PNG', 'foto.png'), ('WEBP', 'foto.webp')]:
            with self.subTest(formato=formato):
                form = formulario(archivo_imagen(formato=formato, nombre=nombre))
                self.assertTrue(form.is_valid(), form.errors)

    def test_rechaza_mas_de_8_mb_antes_de_decodificar(self):
        archivo = SimpleUploadedFile('foto.jpg', b'x' * (8 * 1024 * 1024 + 1))
        form = formulario(archivo)
        self.assertFalse(form.is_valid())
        self.assertIn('8 MB', str(form.errors))

    def test_rechaza_mas_de_24_megapixeles(self):
        form = formulario(archivo_imagen(modo='1', size=(6001, 4000)))
        self.assertFalse(form.is_valid())
        self.assertIn('24 megapíxeles', str(form.errors))

    def test_rechaza_imagen_corrupta(self):
        archivo = archivo_imagen(formato='JPEG', nombre='foto.jpg')
        archivo = SimpleUploadedFile('foto.jpg', archivo.read()[:100])
        form = formulario(archivo)
        self.assertFalse(form.is_valid())

    def test_archivo_titulo_y_categoria_son_obligatorios(self):
        form = EvidenciaProyectoForm(data={'titulo': '   ', 'categoria': 'desconocida'})
        self.assertFalse(form.is_valid())
        self.assertEqual(set(form.errors), {'imagen', 'titulo', 'categoria'})


class EvidenciasServiciosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user('supervisor_evidencias')
        crear_perfil_aprobado(usuario=cls.usuario, rol='supervisor')
        cls.otro_usuario = get_user_model().objects.create_user('otro_supervisor_evidencias')
        crear_perfil_aprobado(usuario=cls.otro_usuario, rol='supervisor')
        cls.proyecto = Proyecto.objects.create(nombre='Colegio', ubicacion='Lima', fecha_inicio=date(2026, 10, 1))
        cls.otro_proyecto = Proyecto.objects.create(nombre='Colegio anexo', ubicacion='Lima', fecha_inicio=date(2026, 10, 1))

    def setUp(self):
        temporal = TemporaryDirectory(prefix='iic-evidencias-test-')
        self.addCleanup(temporal.cleanup)
        self.media = Path(temporal.name)
        configuracion = override_settings(MEDIA_ROOT=temporal.name)
        configuracion.enable()
        self.addCleanup(configuracion.disable)

    def guardar(self, archivo=None, proyecto=None, **datos):
        return guardar_evidencia(
            form=formulario(archivo, **datos), proyecto=proyecto or self.proyecto, usuario=self.usuario,
        )

    def test_asigna_proyecto_autor_y_ruta_sin_usar_datos_del_cliente(self):
        evidencia = self.guardar(proyecto_id=self.otro_proyecto.pk, usuario=self.otro_usuario.pk)
        self.assertEqual(evidencia.proyecto_id, self.proyecto.pk)
        self.assertEqual(evidencia.usuario_id, self.usuario.pk)
        self.assertTrue(evidencia.imagen.name.startswith(f'evidencias/{self.proyecto.pk}/'))
        self.assertNotIn('foto', evidencia.imagen.name)
        self.assertTrue(evidencia.imagen.storage.exists(evidencia.imagen.name))
        self.assertTrue(evidencia.miniatura.storage.exists(evidencia.miniatura.name))

    def test_normaliza_orientacion_y_elimina_metadatos(self):
        exif = Image.Exif()
        exif[274] = 6  # Orientación de cámara: rotar 90 grados.
        exif[315] = 'Dato privado del autor'
        evidencia = self.guardar(archivo_imagen(formato='JPEG', nombre='camara.jpg', size=(60, 30), exif=exif))
        with evidencia.imagen.open('rb') as archivo, Image.open(archivo) as imagen:
            self.assertEqual(imagen.size, (30, 60))
            self.assertEqual(dict(imagen.getexif()), {})
            self.assertEqual(imagen.format, 'JPEG')

    def test_miniatura_conserva_proporcion_y_transparencia_sobre_blanco(self):
        evidencia = self.guardar(archivo_imagen(size=(1000, 800), modo='RGBA', color=(0, 0, 0, 0)))
        with evidencia.imagen.open('rb') as archivo, Image.open(archivo) as imagen:
            self.assertEqual(imagen.size, (1000, 800))
            self.assertEqual(imagen.mode, 'RGBA')
        with evidencia.miniatura.open('rb') as archivo, Image.open(archivo) as imagen:
            self.assertEqual(imagen.format, 'JPEG')
            self.assertEqual(imagen.size, (600, 480))
            self.assertEqual(imagen.getpixel((0, 0)), (255, 255, 255))

    def test_formato_final_corresponde_al_contenido_real(self):
        evidencia = self.guardar(archivo_imagen(formato='PNG', nombre='foto.jpg'))
        self.assertTrue(evidencia.imagen.name.endswith('.png'))

    def test_error_de_base_de_datos_limpia_ambos_archivos(self):
        with patch.object(EvidenciaProyecto, 'save', side_effect=IntegrityError('Fallo simulado')):
            with self.assertRaises(IntegrityError):
                self.guardar()
        self.assertFalse(EvidenciaProyecto.objects.exists())
        self.assertEqual([ruta for ruta in self.media.rglob('*') if ruta.is_file()], [])

    def test_error_al_guardar_miniatura_limpia_la_imagen(self):
        storage = EvidenciaProyecto._meta.get_field('imagen').storage
        guardar_original = storage.save
        contador = 0

        def guardar_archivo(*args, **kwargs):
            nonlocal contador
            contador += 1
            if contador == 2:
                raise OSError('Fallo simulado de almacenamiento')
            return guardar_original(*args, **kwargs)

        with patch.object(storage, 'save', side_effect=guardar_archivo):
            with self.assertRaises(OSError):
                self.guardar()
        self.assertFalse(EvidenciaProyecto.objects.exists())
        self.assertEqual([ruta for ruta in self.media.rglob('*') if ruta.is_file()], [])

    def test_archivos_se_eliminan_solo_despues_del_commit(self):
        evidencia = self.guardar()
        storage, imagen, miniatura = evidencia.imagen.storage, evidencia.imagen.name, evidencia.miniatura.name
        with self.captureOnCommitCallbacks(execute=True):
            evidencia.delete()
            self.assertTrue(storage.exists(imagen))
            self.assertTrue(storage.exists(miniatura))
        self.assertFalse(storage.exists(imagen))
        self.assertFalse(storage.exists(miniatura))

    def test_rollback_de_eliminacion_conserva_fila_y_archivos(self):
        evidencia = self.guardar()
        pk, storage, imagen = evidencia.pk, evidencia.imagen.storage, evidencia.imagen.name
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(ValueError):
                with transaction.atomic():
                    evidencia.delete()
                    raise ValueError('Revertir eliminación')
        self.assertEqual(callbacks, [])
        self.assertTrue(EvidenciaProyecto.objects.filter(pk=pk).exists())
        self.assertTrue(storage.exists(imagen))

    def test_eliminar_proyecto_limpia_archivos_de_evidencias_en_cascada(self):
        evidencia = self.guardar()
        storage, nombre = evidencia.imagen.storage, evidencia.imagen.name
        with self.captureOnCommitCallbacks(execute=True):
            self.proyecto.delete()
        self.assertFalse(EvidenciaProyecto.objects.exists())
        self.assertFalse(storage.exists(nombre))

    def test_eliminar_usuario_conserva_evidencia_sin_autor(self):
        evidencia = self.guardar()
        self.usuario.delete()
        evidencia.refresh_from_db()
        self.assertIsNone(evidencia.usuario_id)
        self.assertTrue(evidencia.imagen.storage.exists(evidencia.imagen.name))

    def test_resumen_usa_id_exacto_y_categorias(self):
        self.guardar(categoria='inicio')
        ultima = self.guardar(categoria='avance')
        self.guardar(proyecto=self.otro_proyecto, categoria='materiales')
        resumen = resumen_evidencias(self.proyecto.pk)
        self.assertEqual(resumen['cantidad'], 2)
        self.assertEqual(resumen['ultima_evidencia'], ultima)
        self.assertEqual(resumen['fecha_actualizacion'], ultima.fecha_actualizacion)
        cantidades = {fila['categoria']: fila['cantidad'] for fila in resumen['por_categoria']}
        self.assertEqual(cantidades, {'inicio': 1, 'avance': 1, 'materiales': 0, 'inspeccion': 0, 'finalizacion': 0, 'terreno': 0, 'incidencias': 0, 'seguridad': 0})
        vacio = resumen_evidencias(999999)
        self.assertEqual(vacio['cantidad'], 0)
        self.assertIsNone(vacio['ultima_evidencia'])
        self.assertIsNone(vacio['fecha_actualizacion'])

    def test_permisos_y_propiedad(self):
        evidencia = self.guardar()
        self.assertTrue(puede_ver_proyecto(self.usuario))
        self.assertTrue(puede_subir_evidencia(self.usuario))
        self.assertTrue(puede_eliminar_evidencia(self.usuario, evidencia))
        self.assertFalse(puede_eliminar_evidencia(self.otro_usuario, evidencia))
        self.assertFalse(puede_ver_proyecto(AnonymousUser()))
        with self.assertRaises(PermissionDenied):
            guardar_evidencia(form=formulario(), proyecto=self.proyecto, usuario=AnonymousUser())
        self.usuario.perfil.rol = 'rrhh'
        self.assertTrue(puede_ver_proyecto(self.usuario))
        self.assertFalse(puede_subir_evidencia(self.usuario))
        self.usuario.perfil.rol = 'gerente'
        self.assertTrue(puede_eliminar_evidencia(self.usuario, EvidenciaProyecto(usuario=self.otro_usuario)))
        self.usuario.perfil.activo = False
        self.assertFalse(puede_ver_proyecto(self.usuario))
        self.usuario.is_superuser = True
        self.assertFalse(puede_ver_proyecto(self.usuario))
        self.usuario.is_active = False
        self.assertFalse(puede_ver_proyecto(self.usuario))

    def test_staff_sin_perfil_no_obtiene_acceso(self):
        usuario = get_user_model().objects.create_user('staff_sin_perfil', is_staff=True)
        self.assertFalse(puede_ver_proyecto(usuario))
        self.assertFalse(puede_subir_evidencia(usuario))
