"""La política actual es global por rol, sin ACL individual por proyecto."""
from configuracion.permisos import puede_consultar, puede_operar
from proyectos.models import Proyecto


def proyectos_autorizados(usuario):
    if puede_consultar(usuario, "iot_ambiental") and puede_consultar(usuario, "proyectos"):
        return Proyecto.objects.all()
    return Proyecto.objects.none()


def puede_administrar(usuario, accion):
    return puede_operar(usuario, "iot_ambiental", accion) and puede_consultar(usuario, "proyectos")
