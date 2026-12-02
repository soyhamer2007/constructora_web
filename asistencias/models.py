from django.db import models
from django.core.exceptions import ValidationError
from trabajadores.models import Trabajador
from proyectos.models import Proyecto


class Asistencia(models.Model):

    TIPO_REGISTRO = [
        ('entrada', 'Entrada'),
        ('salida', 'Salida'),
    ]

    trabajador = models.ForeignKey(
        Trabajador,
        on_delete=models.CASCADE,
        related_name='asistencias'
    )

    proyecto = models.ForeignKey(
        Proyecto,
        on_delete=models.CASCADE,
        related_name='asistencias',
        null=True,
        blank=True,
    )

    fecha = models.DateField(
        auto_now_add=True
    )

    hora = models.TimeField(
        auto_now_add=True
    )

    tipo = models.CharField(
        max_length=10,
        choices=TIPO_REGISTRO
    )

    fecha_registro = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        ordering = ['-fecha_registro']

    def clean(self):
        super().clean()
        if not self.trabajador_id:
            return
        # Un cambio posterior del tipo de personal no reescribe asistencias
        # históricas. Las nuevas marcaciones sí deben respetar su tipo actual.
        if self.pk and type(self).objects.filter(
            pk=self.pk, trabajador_id=self.trabajador_id, proyecto_id=self.proyecto_id,
        ).exists():
            return
        from .servicios import validar_destino
        if self.trabajador.tipo_trabajador == 'administrativo' and self.proyecto_id:
            raise ValidationError({'proyecto': 'El personal de oficina registra asistencia sin proyecto.'})
        validar_destino(self.trabajador, self.proyecto)

    def __str__(self):
        return f"{self.trabajador} - {self.tipo} - {self.fecha}"
