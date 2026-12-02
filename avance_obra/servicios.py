"""Actualizaciones atómicas del avance y del historial."""
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import ActividadObra, RegistroAvance


@transaction.atomic
def guardar_avance(*, actividad_id, porcentaje_nuevo, fecha, comentario=''):
    actividad = ActividadObra.objects.select_for_update().get(pk=actividad_id)
    if RegistroAvance.objects.filter(actividad=actividad, fecha__gt=fecha).exists():
        raise ValidationError('Existe un avance posterior. Registra una fecha igual o posterior al último avance.')
    if fecha < actividad.fecha_inicio:
        raise ValidationError('El avance no puede ser anterior al inicio de la actividad.')
    anterior = actividad.porcentaje_avance
    if porcentaje_nuevo < anterior and not comentario.strip():
        raise ValidationError('Describe el motivo de la corrección al reducir el avance.')
    actividad.porcentaje_avance = porcentaje_nuevo
    actividad.estado = 'finalizado' if porcentaje_nuevo == 100 else (
        'suspendida' if actividad.estado == 'suspendida' else 'en_proceso' if porcentaje_nuevo > 0 else 'pendiente'
    )
    actividad.full_clean()
    registro = RegistroAvance(
        actividad=actividad, fecha=fecha, porcentaje_anterior=anterior,
        porcentaje_nuevo=porcentaje_nuevo, comentario=comentario,
    )
    registro.full_clean()
    registro.save()
    actividad.save(update_fields=['porcentaje_avance', 'estado'])
    return registro
