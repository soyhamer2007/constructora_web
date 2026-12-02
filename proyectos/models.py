from pathlib import PurePosixPath
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.utils import timezone


MAX_IMAGEN_BYTES = 8 * 1024 * 1024
MAX_IMAGEN_PIXELES = 24_000_000


def validar_tamano_imagen(archivo):
    """Límite compartido por el formulario y la validación del modelo."""
    if archivo.size > MAX_IMAGEN_BYTES:
        raise ValidationError('La imagen no puede superar los 8 MB.', code='imagen_grande')


def ruta_evidencia(instance, filename):
    """Nunca reutiliza nombres de archivo proporcionados por el usuario."""
    fecha = timezone.now()
    extension = PurePosixPath(filename).suffix.lower()
    return f'evidencias/{instance.proyecto_id}/{fecha:%Y/%m}/{uuid4().hex}{extension}'


class Proyecto(models.Model):

    ESTADOS = [
        ('planificacion', 'En planificación'),
        ('ejecucion', 'En ejecución'),
        ('finalizado', 'Finalizado'),
        ('cancelado', 'Cancelado'),
    ]

    nombre = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True)
    ubicacion = models.CharField(max_length=200)

    fecha_inicio = models.DateField()
    fecha_fin = models.DateField(null=True, blank=True)
    presupuesto_aprobado = models.DecimalField(
        'Presupuesto aprobado (S/)', max_digits=14, decimal_places=2,
        null=True, blank=True, validators=[MinValueValidator(0)],
        help_text='Dejar vacío cuando no se haya registrado un presupuesto aprobado.',
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default='planificacion'
    )

    fecha_registro = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.nombre

    def clean(self):
        super().clean()
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValidationError({'fecha_fin': 'La fecha final no puede ser anterior al inicio.'})


class EvidenciaProyecto(models.Model):
    """Registro fotográfico del proyecto; permanece aunque se elimine al usuario."""

    class Categoria(models.TextChoices):
        INICIO = 'inicio', 'Inicio de obra'
        AVANCE = 'avance', 'Avance de obra'
        MATERIALES = 'materiales', 'Materiales'
        INSPECCION = 'inspeccion', 'Inspección'
        FINALIZACION = 'finalizacion', 'Finalización'
        TERRENO = 'terreno', 'Estado inicial del terreno'
        INCIDENCIAS = 'incidencias', 'Incidencias'
        SEGURIDAD = 'seguridad', 'Seguridad'

    proyecto = models.ForeignKey(Proyecto, on_delete=models.CASCADE, related_name='evidencias')
    actividad = models.ForeignKey(
        'avance_obra.ActividadObra', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='evidencias',
    )
    imagen = models.ImageField(
        upload_to=ruta_evidencia,
        validators=[
            validar_tamano_imagen,
            FileExtensionValidator(allowed_extensions=['jpg', 'jpeg', 'png', 'webp']),
        ],
    )
    miniatura = models.ImageField(upload_to=ruta_evidencia, blank=True, editable=False)
    titulo = models.CharField('título', max_length=160)
    descripcion = models.TextField('descripción', blank=True)
    categoria = models.CharField(
        'categoría', max_length=20, choices=Categoria.choices, default=Categoria.AVANCE,
    )
    fecha_registro = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name='evidencias_cargadas', null=True, blank=True,
    )

    class Meta:
        ordering = ['-fecha_registro', '-pk']
        verbose_name = 'evidencia de proyecto'
        verbose_name_plural = 'evidencias de proyectos'
        indexes = [
            models.Index(fields=['proyecto', '-fecha_registro'], name='evid_proy_fecha_idx'),
            models.Index(fields=['proyecto', 'categoria'], name='evid_proy_categoria_idx'),
        ]

    def __str__(self):
        return f'{self.titulo} · {self.proyecto.nombre}'

    def clean(self):
        super().clean()
        if self.actividad_id and self.proyecto_id and self.actividad.proyecto_id != self.proyecto_id:
            raise ValidationError({'actividad': 'La actividad debe pertenecer al proyecto de la evidencia.'})
