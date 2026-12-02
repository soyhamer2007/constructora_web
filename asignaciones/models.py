from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class AsignacionProyectoQuerySet(models.QuerySet):
    def vigentes(self, fecha=None):
        """Asignaciones activas cuya duración incluye la fecha consultada."""
        fecha = fecha or timezone.localdate()
        return self.filter(
            estado='activo', fecha_inicio__lte=fecha,
        ).filter(Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=fecha))


class AsignacionProyecto(models.Model):
    class Estado(models.TextChoices):
        ACTIVO = 'activo', 'Activo'
        FINALIZADO = 'finalizado', 'Finalizado'

    trabajador = models.ForeignKey(
        'trabajadores.Trabajador',
        on_delete=models.PROTECT,
        related_name='asignaciones',
    )
    proyecto = models.ForeignKey(
        'proyectos.Proyecto',
        on_delete=models.PROTECT,
        related_name='asignaciones',
    )
    cargo_en_obra = models.CharField('Cargo en obra', max_length=100)
    fecha_inicio = models.DateField('Fecha de inicio', default=timezone.localdate)
    fecha_fin = models.DateField('Fecha de fin', blank=True, null=True)
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.ACTIVO,
    )

    objects = AsignacionProyectoQuerySet.as_manager()

    class Meta:
        ordering = ['-fecha_inicio', '-pk']
        verbose_name = 'Asignación a proyecto'
        verbose_name_plural = 'Asignaciones a proyectos'
        indexes = [
            models.Index(fields=['proyecto', 'estado'], name='asig_proyecto_estado_idx'),
            models.Index(fields=['trabajador', 'estado'], name='asig_trabajador_estado_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['trabajador', 'proyecto'],
                condition=Q(estado='activo'),
                name='asig_unica_activa_trab_proy',
                violation_error_message=(
                    'Este trabajador ya tiene una asignación activa en el proyecto.'
                ),
            ),
            models.CheckConstraint(
                condition=Q(estado__in=['activo', 'finalizado']),
                name='asig_estado_valido',
            ),
            models.CheckConstraint(
                condition=Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=F('fecha_inicio')),
                name='asig_fechas_validas',
            ),
            models.CheckConstraint(
                condition=~Q(estado='finalizado') | Q(fecha_fin__isnull=False),
                name='asig_finalizada_con_fin',
            ),
        ]

    def __str__(self):
        return f'{self.trabajador} — {self.proyecto} ({self.cargo_en_obra})'

    def clean(self):
        super().clean()
        errores = {}
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            errores['fecha_fin'] = 'La fecha de fin no puede ser anterior al inicio.'
        if self.estado == self.Estado.FINALIZADO and not self.fecha_fin:
            errores['fecha_fin'] = 'Indica la fecha de fin para finalizar la asignación.'

        # Una baja posterior del trabajador no impide corregir ni cerrar su historial.
        anterior = None
        if self.pk:
            anterior = type(self).objects.filter(pk=self.pk).values(
                'trabajador_id', 'proyecto_id', 'estado',
            ).first()
        requiere_trabajador_activo = self.estado == self.Estado.ACTIVO and (
            anterior is None
            or anterior['trabajador_id'] != self.trabajador_id
            or anterior['proyecto_id'] != self.proyecto_id
            or anterior['estado'] != self.Estado.ACTIVO
        )
        if requiere_trabajador_activo and self.trabajador_id:
            trabajador = self._meta.get_field('trabajador').remote_field.model.objects.filter(
                pk=self.trabajador_id,
            ).first()
            if trabajador is not None:
                if trabajador.tipo_trabajador != 'obra':
                    errores['trabajador'] = 'Solo se puede asignar personal de tipo Obra.'
                elif trabajador.estado != 'activo':
                    errores['trabajador'] = 'El trabajador debe estar activo para asignarlo.'
        if errores:
            raise ValidationError(errores)
