"""Datos explícitos de aprobación para las pruebas de los módulos existentes."""
from django.contrib.auth import get_user_model
from .models import PerfilUsuario, SolicitudRegistro


def crear_perfil_aprobado(**datos):
    datos.setdefault('activo', True)
    perfil = PerfilUsuario.objects.create(**datos)
    SolicitudRegistro.objects.get_or_create(usuario=perfil.usuario, defaults={
        'nombre_completo': perfil.usuario.get_full_name() or perfil.usuario.username,
        'estado': 'aprobado', 'correo_verificado': True, 'rol_asignado': perfil.rol,
    })
    return perfil


def crear_superusuario_prueba(*args, **kwargs):
    usuario = get_user_model().objects.create_user(*args, **kwargs)
    crear_perfil_aprobado(usuario=usuario, rol='administrador')
    return usuario
