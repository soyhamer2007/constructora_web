"""Reglas explícitas de acceso al registro fotográfico."""
from django.core.exceptions import ObjectDoesNotExist
from usuarios.permisos import cuenta_habilitada


ROLES_LECTURA = {'administrador', 'gerente', 'supervisor', 'rrhh'}
ROLES_CARGA = {'administrador', 'gerente', 'supervisor'}


def _rol_activo(usuario):
    if not cuenta_habilitada(usuario):
        return None
    if usuario.is_superuser:
        return 'administrador'
    try:
        perfil = usuario.perfil
    except ObjectDoesNotExist:
        return None
    return perfil.rol if perfil.activo else None


def puede_ver_proyecto(usuario):
    return _rol_activo(usuario) in ROLES_LECTURA


def puede_subir_evidencia(usuario):
    return _rol_activo(usuario) in ROLES_CARGA


def puede_eliminar_evidencia(usuario, evidencia):
    rol = _rol_activo(usuario)
    return rol in {'administrador', 'gerente'} or (
        rol == 'supervisor' and evidencia.usuario_id == usuario.pk
    )
