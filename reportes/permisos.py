"""Autorización centralizada; ser staff no concede acceso por sí solo."""
from django.core.exceptions import ObjectDoesNotExist
from usuarios.permisos import cuenta_habilitada

ROLES_POR_REPORTE = {
    'general': {'administrador', 'gerente'},
    'financiero': {'administrador', 'gerente'},
    'gastos': {'administrador', 'gerente'},
    'avance': {'administrador', 'gerente', 'supervisor'},
    'avances': {'administrador', 'gerente', 'supervisor'},
    'materiales': {'administrador', 'gerente', 'supervisor'},
    'trabajadores': {'administrador', 'rrhh'},
}


def puede_generar(usuario, tipo):
    if tipo not in ROLES_POR_REPORTE or not cuenta_habilitada(usuario):
        return False
    if usuario.is_superuser:
        return True
    try:
        perfil = usuario.perfil
    except ObjectDoesNotExist:
        return False
    return perfil.activo and perfil.rol in ROLES_POR_REPORTE[tipo]


def puede_ver_reportes(usuario):
    return any(puede_generar(usuario, tipo) for tipo in ROLES_POR_REPORTE)
