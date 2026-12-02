from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class PerfilUsuario(models.Model):
    ROLES = [
        ('administrador', 'Administrador'),
        ('gerente', 'Gerente'),
        ('supervisor', 'Supervisor'),
        ('rrhh', 'Recursos Humanos'),
    ]

    usuario = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='perfil'
    )

    rol = models.CharField(
        max_length=20,
        choices=ROLES,
        default='',
        blank=True,
    )

    activo = models.BooleanField(default=False)
    # Solo se concede a la cuenta interna existente mediante la migración.
    acceso_interno_autorizado = models.BooleanField(default=False, editable=False)

    fecha_creacion = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"{self.usuario.get_full_name() or self.usuario.username} - {self.get_rol_display()}"


class CodigoVerificacion(models.Model):

    usuario = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='codigos_verificacion'
    )

    codigo = models.CharField(
        max_length=6
    )

    fecha_creacion = models.DateTimeField(
        auto_now_add=True
    )

    expira = models.DateTimeField(default=timezone.now)

    usado = models.BooleanField(
        default=False
    )

    def __str__(self):
        return f"Verificación de {self.usuario.email}"


class SolicitudRegistro(models.Model):
    ESTADOS = [
        ('pendiente_verificacion', 'Pendiente de verificación'),
        ('pendiente_aprobacion', 'Pendiente de aprobación'),
        ('aprobado', 'Aprobado'),
        ('rechazado', 'Rechazado'),
        ('acceso_retirado', 'Acceso retirado'),
    ]

    usuario = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='solicitud_registro',
    )
    nombre_completo = models.CharField(max_length=150)
    estado = models.CharField(
        max_length=25,
        choices=ESTADOS,
        default='pendiente_verificacion',
    )
    correo_verificado = models.BooleanField(default=False)
    fecha_solicitud = models.DateTimeField(auto_now_add=True)
    fecha_revision = models.DateTimeField(null=True, blank=True)
    revisado_por = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='solicitudes_revisadas', editable=False,
    )
    rol_asignado = models.CharField(max_length=20, choices=PerfilUsuario.ROLES, blank=True, default='', editable=False)
    motivo_rechazo = models.CharField(max_length=500, blank=True, default='', editable=False)
    acceso_retirado_por = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='accesos_retirados', editable=False,
    )
    fecha_retiro_acceso = models.DateTimeField(null=True, blank=True, editable=False)
    motivo_retiro_acceso = models.CharField(max_length=500, blank=True, default='', editable=False)

    def __str__(self):
        return f'{self.nombre_completo} - {self.usuario.email} - {self.get_estado_display()}'
