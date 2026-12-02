"""Reglas compartidas por el registro manual y el lector QR."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from asignaciones.models import AsignacionProyecto
from proyectos.models import Proyecto
from trabajadores.models import Trabajador
from .models import Asistencia


def proyectos_del_trabajador(trabajador):
    if trabajador.tipo_trabajador != 'obra' or trabajador.estado != 'activo':
        return Proyecto.objects.none()
    ids = AsignacionProyecto.objects.vigentes().filter(trabajador=trabajador).values('proyecto_id')
    return Proyecto.objects.filter(pk__in=ids).order_by('nombre', 'pk')


def validar_destino(trabajador, proyecto):
    if trabajador.estado != 'activo':
        raise ValidationError('El trabajador está inactivo.')
    if trabajador.tipo_trabajador == 'administrativo':
        return None
    if trabajador.tipo_trabajador != 'obra':
        raise ValidationError('Revisa el tipo de trabajador antes de registrar su asistencia.')
    if proyecto is None:
        raise ValidationError({'proyecto': 'Selecciona una obra asignada al trabajador.'})
    if not proyectos_del_trabajador(trabajador).filter(pk=proyecto.pk).exists():
        raise ValidationError({'proyecto': 'El trabajador no tiene una asignación vigente en esta obra.'})
    return proyecto


@transaction.atomic
def registrar_marcacion(*, trabajador_id, proyecto_id=None, tipo=None):
    # Serializa marcaciones manuales y QR de una misma persona.
    trabajador = Trabajador.objects.select_for_update().get(pk=trabajador_id)
    proyecto = None
    if trabajador.tipo_trabajador == 'obra' and proyecto_id:
        proyecto = Proyecto.objects.filter(pk=proyecto_id).first()
        # Coordina con la edición/finalización de asignaciones: la vigencia
        # se vuelve a comprobar después de adquirir el bloqueo.
        AsignacionProyecto.objects.select_for_update().filter(
            trabajador=trabajador, proyecto_id=proyecto_id, estado='activo',
        ).first()
    proyecto = validar_destino(trabajador, proyecto)
    registros = Asistencia.objects.filter(
        trabajador=trabajador, proyecto=proyecto, fecha=timezone.localdate(),
    )
    tipos = set(registros.values_list('tipo', flat=True))
    if tipo is None:
        # Un QR que permanece delante de la cámara no debe marcar la salida
        # inmediatamente después de registrar la entrada.
        ultimo = registros.order_by('-fecha_registro').first()
        if ultimo and timezone.now() - ultimo.fecha_registro < timedelta(seconds=10):
            raise ValidationError('La marcación ya fue registrada hace unos segundos. Revisa el historial antes de repetirla.')
        tipo = 'entrada' if 'entrada' not in tipos else 'salida'
    if tipo not in dict(Asistencia.TIPO_REGISTRO):
        raise ValidationError({'tipo': 'Selecciona entrada o salida.'})
    if tipo in tipos:
        raise ValidationError('Esta marcación ya está registrada para la jornada.')
    if tipo == 'salida' and 'entrada' not in tipos:
        raise ValidationError('Registra primero la entrada de esta jornada.')
    asistencia = Asistencia.objects.create(trabajador=trabajador, proyecto=proyecto, tipo=tipo)
    return asistencia
