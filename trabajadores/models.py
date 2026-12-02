from django.core.exceptions import ValidationError
from django.db import models


class Trabajador(models.Model):

    TIPOS_TRABAJADOR = [
        ('administrativo', 'Administrativo'),
        ('obra', 'Obra'),
    ]

    ESTADOS = [
        ('activo', 'Activo'),
        ('inactivo', 'Inactivo'),
    ]

    dni = models.CharField(
        max_length=8,
        unique=True
    )

    nombres = models.CharField(
        max_length=100
    )

    apellidos = models.CharField(
        max_length=100
    )

    cargo = models.CharField(
        max_length=100
    )

    tipo_trabajador = models.CharField(
        max_length=20,
        choices=TIPOS_TRABAJADOR,
        default='administrativo',
    )

    telefono = models.CharField(
        max_length=20,
        blank=True,
        null=True
    )

    correo = models.EmailField(
        blank=True,
        null=True
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default='activo'
    )

    fecha_registro = models.DateTimeField(
        auto_now_add=True
    )

    def clean(self):
        super().clean()
        if (
            self.pk
            and self.tipo_trabajador == 'administrativo'
            and self.asignaciones.filter(estado='activo').exists()
        ):
            raise ValidationError({
                'tipo_trabajador': (
                    'Finalice las asignaciones activas antes de cambiar '
                    'el trabajador a administrativo.'
                ),
            })

    def __str__(self):
        return f"{self.nombres} {self.apellidos}"
