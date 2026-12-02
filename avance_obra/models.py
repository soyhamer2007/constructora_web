from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.utils import timezone
from proyectos.models import Proyecto


class ActividadObra(models.Model):

    ESTADOS = [
        ('pendiente', 'Pendiente'),
        ('en_proceso', 'En proceso'),
        ('finalizado', 'Finalizado'),
        ('retrasado', 'Retrasado'),
        ('suspendida', 'Suspendida'),
    ]

    proyecto = models.ForeignKey(
        Proyecto,
        on_delete=models.CASCADE,
        related_name='actividades_obra'
    )

    nombre = models.CharField(
        max_length=150
    )

    descripcion = models.TextField(
        blank=True,
        null=True
    )

    fecha_inicio = models.DateField()

    fecha_fin_programada = models.DateField()
    fecha_inicio_real = models.DateField(null=True, blank=True)
    fecha_fin_real = models.DateField(null=True, blank=True)

    porcentaje_avance = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default='pendiente'
    )

    responsable = models.CharField(
        max_length=150,
        blank=True,
        null=True
    )

    observaciones = models.TextField(
        blank=True,
        null=True
    )

    fecha_registro = models.DateTimeField(
        auto_now_add=True
    )


    def __str__(self):
        return f"{self.nombre} - {self.proyecto.nombre}"

    @property
    def vencida(self):
        return (
            self.fecha_fin_programada < timezone.localdate()
            and self.porcentaje_avance < 100
            and self.estado not in {'finalizado', 'suspendida'}
        )

    @property
    def duracion(self):
        return (self.fecha_fin_programada - self.fecha_inicio).days + 1

    def clean(self):
        super().clean()
        errores = {}
        if self.fecha_inicio and self.fecha_fin_programada and self.fecha_fin_programada < self.fecha_inicio:
            errores['fecha_fin_programada'] = 'El fin programado no puede ser anterior al inicio.'
        if self.fecha_fin_real and not self.fecha_inicio_real:
            errores['fecha_inicio_real'] = 'Registra el inicio real antes de indicar la finalización real.'
        if self.fecha_inicio_real and self.fecha_fin_real and self.fecha_fin_real < self.fecha_inicio_real:
            errores['fecha_fin_real'] = 'El fin real no puede ser anterior al inicio real.'
        if self.porcentaje_avance is not None:
            if self.estado == 'finalizado' and self.porcentaje_avance != 100:
                errores['porcentaje_avance'] = 'Una actividad finalizada debe tener 100 % de avance.'
            if self.porcentaje_avance == 100 and self.estado != 'finalizado':
                errores['estado'] = 'Selecciona Finalizado cuando el avance sea 100 %.'
        if errores:
            raise ValidationError(errores)



class RegistroAvance(models.Model):

    actividad = models.ForeignKey(
        ActividadObra,
        on_delete=models.CASCADE,
        related_name='historial_avances'
    )

    fecha = models.DateField(
        default=timezone.localdate
    )

    porcentaje_anterior = models.DecimalField(
        max_digits=5,
        decimal_places=2
    )

    porcentaje_nuevo = models.DecimalField(
        max_digits=5,
        decimal_places=2
    )

    comentario = models.TextField(
        blank=True,
        null=True
    )


    def __str__(self):
        return f"{self.actividad.nombre} - {self.porcentaje_nuevo}%"


class IncidenciaObra(models.Model):
    """Una incidencia no equivale a una actividad ni a una fotografía."""

    CATEGORIAS = [
        ('tecnica', 'Técnica'), ('seguridad', 'Seguridad'), ('materiales', 'Materiales'),
        ('calidad', 'Calidad'), ('otros', 'Otros'),
    ]
    PRIORIDADES = [('baja', 'Baja'), ('media', 'Media'), ('alta', 'Alta'), ('critica', 'Crítica')]
    ESTADOS = [('abierta', 'Abierta'), ('en_atencion', 'En atención'),
               ('resuelta', 'Resuelta'), ('cerrada', 'Cerrada')]

    proyecto = models.ForeignKey(Proyecto, on_delete=models.PROTECT, related_name='incidencias')
    actividad = models.ForeignKey(ActividadObra, on_delete=models.SET_NULL, null=True, blank=True, related_name='incidencias')
    titulo = models.CharField(max_length=160)
    descripcion = models.TextField()
    categoria = models.CharField(max_length=20, choices=CATEGORIAS, default='tecnica')
    prioridad = models.CharField(max_length=10, choices=PRIORIDADES, default='media')
    responsable = models.CharField(max_length=150, blank=True)
    fecha_limite = models.DateField(null=True, blank=True)
    estado = models.CharField(max_length=15, choices=ESTADOS, default='abierta')
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    evidencias = models.ManyToManyField('proyectos.EvidenciaProyecto', blank=True, related_name='incidencias')

    class Meta:
        ordering = ['-fecha_registro', '-pk']
        indexes = [models.Index(fields=['proyecto', 'estado', 'fecha_limite'], name='incidencia_proy_estado_idx')]

    @property
    def vencida(self):
        return bool(self.fecha_limite and self.fecha_limite < timezone.localdate()
                    and self.estado not in {'resuelta', 'cerrada'})

    def clean(self):
        super().clean()
        if self.actividad_id and self.proyecto_id and self.actividad.proyecto_id != self.proyecto_id:
            raise ValidationError({'actividad': 'La actividad debe pertenecer al proyecto de la incidencia.'})

    def __str__(self):
        return self.titulo


class SeguimientoIncidencia(models.Model):
    incidencia = models.ForeignKey(IncidenciaObra, on_delete=models.CASCADE, related_name='seguimientos')
    comentario = models.TextField()
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    estado_anterior = models.CharField(max_length=15, choices=IncidenciaObra.ESTADOS)
    estado_nuevo = models.CharField(max_length=15, choices=IncidenciaObra.ESTADOS)
    fecha_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha_registro', '-pk']
