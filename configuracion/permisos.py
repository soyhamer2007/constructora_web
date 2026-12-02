"""Permisos por los roles existentes; no concede privilegios por ser staff.

El esquema actual no relaciona cuentas con proyectos concretos. Estos permisos
son de módulo para toda la empresa, no una asignación individual de obras.
"""
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.contrib.auth.decorators import login_required

from proyectos.permisos import _rol_activo


MATRIZ = {
    "iot_ambiental": {
        "consultar": {"administrador", "gerente", "supervisor"},
        "crear": {"administrador", "gerente"},
        "editar": {"administrador", "gerente"},
        "eliminar": set(),
    },
    "proyectos": {
        "consultar": {"administrador", "gerente", "supervisor", "rrhh"},
        "crear": {"administrador", "gerente", "supervisor"},
        "editar": {"administrador", "gerente", "supervisor"},
        "eliminar": {"administrador", "gerente"},
    },
    "finanzas": {
        "consultar": {"administrador", "gerente"},
        "crear": {"administrador", "gerente"},
        "editar": {"administrador", "gerente"},
        "eliminar": {"administrador", "gerente"},
        "exportar": {"administrador", "gerente"},
    },
    "inventario": {
        "consultar": {"administrador", "gerente", "supervisor"},
        "crear": {"administrador", "gerente", "supervisor"},
        "editar": {"administrador", "gerente", "supervisor"},
        "eliminar": {"administrador", "gerente"},
        "aprobar": {"administrador"},
        "exportar": {"administrador", "gerente", "supervisor"},
    },
    "avance": {
        "consultar": {"administrador", "gerente", "supervisor"},
        "crear": {"administrador", "gerente", "supervisor"},
        "editar": {"administrador", "gerente", "supervisor"},
        "eliminar": {"administrador", "gerente"},
        "exportar": {"administrador", "gerente", "supervisor"},
    },
    "incidencias": {
        "consultar": {"administrador", "gerente", "supervisor"},
        "crear": {"administrador", "gerente", "supervisor"},
        "editar": {"administrador", "gerente", "supervisor"},
        "eliminar": {"administrador", "gerente"},
    },
    "trabajadores": {
        accion: {"administrador", "rrhh"}
        for accion in ("consultar", "crear", "editar", "eliminar", "exportar")
    },
    "asistencias": {
        accion: {"administrador", "rrhh"}
        for accion in ("consultar", "crear", "editar", "eliminar", "exportar")
    },
    "asignaciones": {
        accion: {"administrador", "rrhh"}
        for accion in ("consultar", "crear", "editar", "eliminar", "exportar")
    },
}


def puede_operar(usuario, modulo, accion="consultar"):
    return _rol_activo(usuario) in MATRIZ.get(modulo, {}).get(accion, set())


def puede_consultar(usuario, modulo):
    return puede_operar(usuario, modulo, "consultar")


def requiere_permiso(modulo, accion="consultar"):
    """Usar debajo de login_required para conservar el flujo de autenticación."""
    def decorar(vista):
        @wraps(vista)
        def protegida(request, *args, **kwargs):
            if not puede_operar(request.user, modulo, accion):
                raise PermissionDenied("Tu rol no está autorizado para esta operación.")
            return vista(request, *args, **kwargs)
        return login_required(protegida)
    return decorar
