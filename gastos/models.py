from django.db import models
from proyectos.models import Proyecto


class Gasto(models.Model):

    CATEGORIAS = [
        ('materiales', 'Materiales'),
        ('mano_obra', 'Mano de obra'),
        ('transporte', 'Transporte'),
        ('equipos', 'Equipos y maquinaria'),
        ('servicios', 'Servicios'),
        ('seguridad', 'Seguridad'),
        ('otros', 'Otros'),
    ]

    ESTADOS = [
        ('registrado', 'Registrado'),
        ('pagado', 'Pagado'),
        ('anulado', 'Anulado'),
    ]

    proyecto = models.ForeignKey(
        Proyecto,
        on_delete=models.PROTECT,
        related_name='gastos',
        verbose_name='Proyecto'
    )

    categoria = models.CharField(
        max_length=30,
        choices=CATEGORIAS,
        verbose_name='Categoría'
    )

    descripcion = models.CharField(
        max_length=255,
        verbose_name='Descripción'
    )

    monto = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        verbose_name='Monto'
    )

    fecha = models.DateField(
        verbose_name='Fecha'
    )

    proveedor = models.CharField(
        max_length=150,
        blank=True,
        null=True,
        verbose_name='Proveedor'
    )

    comprobante = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        verbose_name='Comprobante'
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default='registrado',
        verbose_name='Estado'
    )

    observaciones = models.TextField(
        blank=True,
        null=True,
        verbose_name='Observaciones'
    )

    fecha_creacion = models.DateTimeField(
        auto_now_add=True
    )

    fecha_actualizacion = models.DateTimeField(
        auto_now=True
    )

    class Meta:
        ordering = ['-fecha', '-id']
        verbose_name = 'Gasto'
        verbose_name_plural = 'Gastos'

    def __str__(self):
        return f'{self.descripcion} - S/ {self.monto}'