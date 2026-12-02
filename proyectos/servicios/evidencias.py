"""Validación, almacenamiento y consultas del registro fotográfico."""
from io import BytesIO
import logging
import warnings

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Count, Max
from PIL import Image, ImageOps, UnidentifiedImageError

from proyectos.models import EvidenciaProyecto, MAX_IMAGEN_PIXELES, validar_tamano_imagen
from proyectos.permisos import puede_subir_evidencia


logger = logging.getLogger(__name__)
FORMATOS = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}


def validar_imagen(archivo):
    """Valida el contenido real, no el MIME declarado ni solamente la extensión."""
    validar_tamano_imagen(archivo)
    try:
        archivo.seek(0)
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(archivo) as imagen:
                if imagen.format not in FORMATOS:
                    raise ValidationError('Solo se admiten imágenes JPG, PNG o WebP.')
                if imagen.width * imagen.height > MAX_IMAGEN_PIXELES:
                    raise ValidationError('La imagen no puede superar los 24 megapíxeles.')
                if getattr(imagen, 'is_animated', False):
                    raise ValidationError('Selecciona una fotografía estática, sin animación.')
                imagen.verify()
            archivo.seek(0)
            with Image.open(archivo) as imagen:
                imagen.load()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise ValidationError('El archivo no es una imagen válida o está dañado.') from exc
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValidationError('La imagen no puede superar los 24 megapíxeles.') from exc
    finally:
        archivo.seek(0)


def _preparar_imagen(archivo):
    """Orienta la foto, elimina metadatos y crea una miniatura sin deformarla."""
    validar_imagen(archivo)
    try:
        with Image.open(archivo) as original:
            formato = original.format
            orientada = ImageOps.exif_transpose(original)
            modo = 'RGBA' if 'A' in orientada.getbands() or 'transparency' in orientada.info else 'RGB'
            if formato == 'JPEG':
                modo = 'RGB'
            imagen = orientada.convert(modo)
            # Una imagen nueva evita que Pillow vuelva a incorporar EXIF, GPS o perfiles.
            limpia = Image.new(modo, imagen.size)
            limpia.paste(imagen)
            contenido = BytesIO()
            opciones = {'quality': 90} if formato in {'JPEG', 'WEBP'} else {}
            limpia.save(contenido, format=formato, **opciones)
            miniatura = limpia.copy()
            miniatura.thumbnail((640, 480), Image.Resampling.LANCZOS)
            if miniatura.mode == 'RGBA':
                fondo = Image.new('RGB', miniatura.size, 'white')
                fondo.paste(miniatura, mask=miniatura.getchannel('A'))
                miniatura = fondo
            contenido_miniatura = BytesIO()
            miniatura.save(contenido_miniatura, format='JPEG', quality=85, optimize=True)
            return (
                ContentFile(contenido.getvalue(), name=f'evidencia.{FORMATOS[formato]}'),
                ContentFile(contenido_miniatura.getvalue(), name='miniatura.jpg'),
            )
    finally:
        archivo.seek(0)


def guardar_evidencia(*, form, proyecto, usuario):
    """Asigna proyecto y autor en el servidor y compensa archivos si falla la BD.

    Debe llamarse como operación de escritura de la vista, sin envolverla en otra
    transacción que pueda revertirse después de devolver la instancia.
    """
    if not puede_subir_evidencia(usuario):
        raise PermissionDenied('No tienes permiso para cargar evidencias.')
    if not form.is_valid():
        raise ValueError('No se puede guardar un formulario de evidencia inválido.')
    if form.instance.pk:
        raise ValueError('Este servicio registra nuevas evidencias; no reemplaza archivos existentes.')
    imagen, miniatura = _preparar_imagen(form.cleaned_data['imagen'])
    evidencia = form.save(commit=False)
    evidencia.proyecto = proyecto
    evidencia.usuario = usuario
    guardados = []
    try:
        with transaction.atomic():
            evidencia.imagen.save(imagen.name, imagen, save=False)
            guardados.append((evidencia.imagen.storage, evidencia.imagen.name))
            evidencia.miniatura.save(miniatura.name, miniatura, save=False)
            guardados.append((evidencia.miniatura.storage, evidencia.miniatura.name))
            evidencia.full_clean()
            evidencia.save()
        return evidencia
    except Exception:
        for storage, nombre in guardados:
            try:
                storage.delete(nombre)
            except Exception:
                logger.exception('No se pudo retirar un archivo de una carga fallida: %s', nombre)
        raise


def resumen_evidencias(proyecto_id):
    """Datos estructurados por ID exacto, reutilizables por futuras consultas de IA."""
    evidencias = EvidenciaProyecto.objects.filter(proyecto_id=proyecto_id)
    resumen = evidencias.aggregate(cantidad=Count('pk'), fecha_actualizacion=Max('fecha_actualizacion'))
    cantidades = dict(evidencias.order_by().values_list('categoria').annotate(cantidad=Count('pk')))
    return {
        **resumen,
        'ultima_evidencia': evidencias.select_related('usuario').first(),
        'por_categoria': [
            {'categoria': categoria, 'nombre': nombre, 'cantidad': cantidades.get(categoria, 0)}
            for categoria, nombre in EvidenciaProyecto.Categoria.choices
        ],
    }


def guardar_lote_evidencias(*, form, proyecto, usuario):
    """Valida todo el lote y compensa únicamente sus archivos nuevos si falla."""
    from proyectos.forms import EvidenciaProyectoForm
    if not form.is_valid():
        raise ValidationError('La carga contiene datos inválidos.')
    datos = form.cleaned_data
    formularios = []
    for indice, archivo in enumerate(datos['imagen'], start=1):
        titulo = datos['titulo']
        if len(datos['imagen']) > 1:
            titulo = f'{titulo} ({indice})'
        individual = EvidenciaProyectoForm(
            {'titulo': titulo, 'descripcion': datos['descripcion'], 'categoria': datos['categoria'],
             'actividad': datos['actividad'].pk if datos.get('actividad') else ''},
            {'imagen': archivo}, proyecto=proyecto,
        )
        if not individual.is_valid():
            raise ValidationError([mensaje for errores in individual.errors.values() for mensaje in errores])
        formularios.append(individual)
    guardadas = []
    try:
        with transaction.atomic():
            for individual in formularios:
                guardadas.append(guardar_evidencia(form=individual, proyecto=proyecto, usuario=usuario))
        return guardadas
    except Exception:
        for evidencia in guardadas:
            for archivo in (evidencia.imagen, evidencia.miniatura):
                if archivo.name:
                    try:
                        archivo.storage.delete(archivo.name)
                    except OSError:
                        logger.error('No se pudo compensar un archivo de carga múltiple.')
        raise
