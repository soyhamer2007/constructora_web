"""Una política de habilitación para el login, las sesiones y los permisos ERP."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied

from .models import PerfilUsuario


def cuenta_habilitada(usuario):
    if not usuario or not usuario.is_authenticated or not usuario.is_active:
        return False
    try:
        perfil = usuario.perfil
    except (ObjectDoesNotExist, AttributeError):
        return False
    if not perfil.activo or perfil.rol not in dict(PerfilUsuario.ROLES):
        return False
    try:
        solicitud = usuario.solicitud_registro
    except (ObjectDoesNotExist, AttributeError):
        # No basta con ser superusuario: la excepción debe estar autorizada.
        return bool(
            getattr(perfil, 'acceso_interno_autorizado', False)
            and usuario.is_superuser and usuario.is_staff
            and perfil.rol == 'administrador'
        )
    return solicitud.estado == 'aprobado' and solicitud.correo_verificado


def puede_gestionar_solicitudes(usuario):
    return cuenta_habilitada(usuario) and usuario.perfil.rol == 'administrador'


def accion_cuenta_disponible(solicitud, actor):
    usuario = solicitud.usuario
    perfil = getattr(usuario, 'perfil', None)
    if (not puede_gestionar_solicitudes(actor) or usuario.pk == actor.pk
            or usuario.is_staff or usuario.is_superuser or perfil is None
            or perfil.acceso_interno_autorizado):
        return ''
    return {'aprobado': 'retirar', 'rechazado': 'eliminar'}.get(solicitud.estado, '')


def requiere_administrador(vista):
    @login_required
    @wraps(vista)
    def protegida(request, *args, **kwargs):
        if not puede_gestionar_solicitudes(request.user):
            raise PermissionDenied('Solo un administrador autorizado puede gestionar solicitudes de acceso.')
        return vista(request, *args, **kwargs)
    return protegida
