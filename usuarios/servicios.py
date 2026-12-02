"""Transiciones de acceso; todas las escrituras se coordinan por usuario."""
from datetime import timedelta
import re
import secrets

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from configuracion.models import AuditEvent, LoginAttempt
from .models import CodigoVerificacion, PerfilUsuario, SolicitudRegistro
from .permisos import puede_gestionar_solicitudes


def _bloquear_solicitud(pk):
    usuario_id = SolicitudRegistro.objects.values_list('usuario_id', flat=True).get(pk=pk)
    usuario = User.objects.select_for_update().get(pk=usuario_id)
    solicitud = SolicitudRegistro.objects.select_for_update().get(pk=pk, usuario=usuario)
    try:
        perfil = PerfilUsuario.objects.select_for_update().get(usuario=usuario)
    except PerfilUsuario.DoesNotExist:
        raise ValidationError('La cuenta no tiene perfil. Debe ser revisada antes de continuar.')
    return solicitud, usuario, perfil


@transaction.atomic
def resolver_solicitud(*, solicitud_id, actor, decision, rol='', motivo=''):
    if not actor or not actor.is_authenticated:
        raise PermissionDenied
    # Releer al actor impide autorizar con un perfil o permiso antiguo en memoria.
    actor = User.objects.select_for_update().get(pk=actor.pk)
    if not puede_gestionar_solicitudes(actor):
        raise PermissionDenied('Solo el administrador puede resolver solicitudes.')
    solicitud, usuario, perfil = _bloquear_solicitud(solicitud_id)
    if usuario.pk == actor.pk or usuario.is_staff or usuario.is_superuser or perfil.acceso_interno_autorizado:
        raise ValidationError('Esta cuenta no puede modificarse mediante una solicitud de acceso.')
    if decision == 'aprobar':
        if solicitud.estado != 'pendiente_aprobacion' or not solicitud.correo_verificado:
            raise ValidationError('Solo puedes aprobar una solicitud pendiente con correo verificado.')
        if rol not in dict(PerfilUsuario.ROLES):
            raise ValidationError('Selecciona un rol autorizado.')
        solicitud.estado = 'aprobado'
        solicitud.rol_asignado = rol
        solicitud.motivo_rechazo = ''
        perfil.rol = rol
        usuario.is_active = perfil.activo = True
    elif decision == 'rechazar':
        if solicitud.estado not in {'pendiente_verificacion', 'pendiente_aprobacion'}:
            raise ValidationError('Esta solicitud ya fue resuelta y no puede volver a rechazarse.')
        if solicitud.correo_verificado != (solicitud.estado == 'pendiente_aprobacion'):
            raise ValidationError('La verificación de esta solicitud es inconsistente. Revisa la cuenta.')
        motivo = motivo.strip()
        if not motivo or len(motivo) > 500:
            raise ValidationError('Indica un motivo de rechazo de hasta 500 caracteres.')
        solicitud.estado = 'rechazado'
        solicitud.rol_asignado = ''
        solicitud.motivo_rechazo = motivo
        perfil.rol = ''
        usuario.is_active = perfil.activo = False
    else:
        raise ValidationError('La decisión no es válida.')
    solicitud.revisado_por = actor
    solicitud.fecha_revision = timezone.now()
    solicitud.save(update_fields=['estado', 'rol_asignado', 'motivo_rechazo', 'revisado_por', 'fecha_revision'])
    usuario.save(update_fields=['is_active'])
    perfil.save(update_fields=['rol', 'activo'])
    CodigoVerificacion.objects.filter(usuario=usuario, usado=False).update(usado=True)
    AuditEvent.objects.create(
        usuario=actor, accion='cambio', recurso=f'/usuarios/solicitudes/{solicitud.pk}/',
        detalle=f'Solicitud #{solicitud.pk}: {solicitud.estado}. Rol: {solicitud.rol_asignado or "sin asignar"}.',
    )
    return solicitud


@transaction.atomic
def emitir_codigo(usuario_id, *, reenvio=False):
    usuario = User.objects.select_for_update().get(pk=usuario_id)
    solicitud = SolicitudRegistro.objects.select_for_update().get(usuario=usuario)
    if solicitud.estado != 'pendiente_verificacion' or solicitud.correo_verificado:
        raise ValidationError('Esta solicitud ya no admite códigos de verificación.')
    anterior = CodigoVerificacion.objects.filter(usuario=usuario).order_by('-fecha_creacion', '-pk').first()
    if reenvio and anterior and timezone.now() - anterior.fecha_creacion < timedelta(seconds=60):
        raise ValidationError('Puedes solicitar otro código en 60 segundos.')
    CodigoVerificacion.objects.filter(usuario=usuario, usado=False).update(usado=True)
    codigo = f'{secrets.randbelow(1_000_000):06d}'
    while anterior and codigo == anterior.codigo:
        codigo = f'{secrets.randbelow(1_000_000):06d}'
    CodigoVerificacion.objects.create(usuario=usuario, codigo=codigo, expira=timezone.now() + timedelta(minutes=5))
    return codigo


def verificar_correo(usuario_id, codigo):
    error = None
    with transaction.atomic():
        usuario = User.objects.select_for_update().get(pk=usuario_id)
        solicitud = SolicitudRegistro.objects.select_for_update().get(usuario=usuario)
        if solicitud.estado != 'pendiente_verificacion' or solicitud.correo_verificado:
            raise ValidationError('Esta solicitud ya no admite verificación. Consulta su estado con el administrador.')
        clave = salted_hmac('iic.verificacion', str(usuario_id), algorithm='sha256').hexdigest()
        intento, _ = LoginAttempt.objects.select_for_update().get_or_create(clave=clave)
        ahora = timezone.now()
        if intento.bloqueado_hasta and intento.bloqueado_hasta > ahora:
            error = 'Demasiados intentos. Espera 10 minutos antes de volver a verificar.'
        else:
            if intento.bloqueado_hasta:
                intento.intentos = 0
                intento.bloqueado_hasta = None
            verificacion = None
            if re.fullmatch(r'[0-9]{6}', codigo):
                verificacion = CodigoVerificacion.objects.select_for_update().filter(
                    usuario=usuario, codigo=codigo, usado=False, expira__gt=ahora,
                ).first()
            if verificacion is None:
                intento.intentos += 1
                if intento.intentos >= 5:
                    intento.bloqueado_hasta = ahora + timedelta(minutes=10)
                intento.save(update_fields=['intentos', 'bloqueado_hasta'])
                error = 'El código no es válido o ha vencido. Revisa el código o solicita uno nuevo.'
            else:
                verificacion.usado = True
                verificacion.save(update_fields=['usado'])
                solicitud.correo_verificado = True
                solicitud.estado = 'pendiente_aprobacion'
                solicitud.save(update_fields=['correo_verificado', 'estado'])
                intento.delete()
    # Fuera de atomic: los intentos fallidos deben persistir.
    if error:
        raise ValidationError(error)
    return solicitud


@transaction.atomic
def gestionar_cuenta(*, solicitud_id, actor, accion, motivo=''):
    """Baja con historial o eliminación exclusiva de cuentas rechazadas sin uso."""
    if not actor or not actor.is_authenticated:
        raise PermissionDenied
    usuario_id = SolicitudRegistro.objects.values_list('usuario_id', flat=True).get(pk=solicitud_id)
    # Orden estable también cuando dos administradores intentan darse de baja entre sí.
    bloqueados = {u.pk: u for u in User.objects.select_for_update().filter(
        pk__in=[actor.pk, usuario_id]).order_by('pk')}
    actor = bloqueados.get(actor.pk)
    if not actor or not puede_gestionar_solicitudes(actor):
        raise PermissionDenied('Solo el administrador puede gestionar estas cuentas.')
    solicitud, usuario, perfil = _bloquear_solicitud(solicitud_id)
    if usuario.pk == actor.pk or usuario.is_staff or usuario.is_superuser or perfil.acceso_interno_autorizado:
        raise ValidationError('No puedes realizar esta acción sobre tu propia cuenta ni sobre una cuenta administrativa interna.')
    if accion == 'retirar':
        if solicitud.estado != 'aprobado':
            raise ValidationError('Solo se puede retirar el acceso de una solicitud aprobada.')
        motivo = motivo.strip()
        if not motivo or len(motivo) > 500:
            raise ValidationError('Indica el motivo del retiro de acceso, con un máximo de 500 caracteres.')
        solicitud.estado = 'acceso_retirado'
        solicitud.acceso_retirado_por = actor
        solicitud.fecha_retiro_acceso = timezone.now()
        solicitud.motivo_retiro_acceso = motivo
        solicitud.save(update_fields=['estado', 'acceso_retirado_por', 'fecha_retiro_acceso', 'motivo_retiro_acceso'])
        usuario.is_active = False
        usuario.save(update_fields=['is_active'])
        perfil.activo = False
        perfil.save(update_fields=['activo'])
        CodigoVerificacion.objects.filter(usuario=usuario, usado=False).update(usado=True)
        AuditEvent.objects.create(usuario=actor, accion='cambio',
            recurso=f'/usuarios/solicitudes/{solicitud.pk}/',
            detalle=f'Acceso retirado al usuario #{usuario.pk}. Se conserva su historial y la aprobación original.')
        return
    if accion != 'eliminar' or solicitud.estado != 'rechazado':
        raise ValidationError('Solo se pueden eliminar cuentas rechazadas.')
    if usuario.is_active or perfil.activo or usuario.last_login is not None:
        raise ValidationError('Esta cuenta tiene activación o historial de uso. No se puede eliminar desde solicitudes.')
    descartables = {
        ('usuarios.perfilusuario', 'usuario'), ('usuarios.codigoverificacion', 'usuario'),
        ('usuarios.solicitudregistro', 'usuario'), ('configuracion.userpreference', 'usuario'),
        ('configuracion.notification', 'usuario'),
    }
    for relacion in User._meta.related_objects:
        if not (relacion.one_to_many or relacion.one_to_one):
            continue
        modelo, campo = relacion.related_model, relacion.field
        if (modelo._meta.label_lower, campo.name) in descartables:
            continue
        if modelo._base_manager.filter(**{campo.attname: usuario.pk}).exists():
            raise ValidationError('Esta cuenta tiene registros vinculados. Se conserva para proteger el historial del sistema.')
    AuditEvent.objects.create(usuario=actor, accion='eliminacion',
        recurso='/usuarios/solicitudes/',
        detalle=f'Cuenta rechazada eliminada: usuario #{usuario.pk}, solicitud #{solicitud.pk}.')
    usuario.delete()
