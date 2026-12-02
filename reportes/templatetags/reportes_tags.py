from django import template
from reportes.permisos import puede_ver_reportes

register = template.Library()


@register.simple_tag
def acceso_reportes(usuario):
    return puede_ver_reportes(usuario)
