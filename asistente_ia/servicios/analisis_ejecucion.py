"""Comparación descriptiva; no infiere productividad a partir de importes absolutos."""
from django.db.models import Avg, Sum
from asistente_ia.servicios.consultas import resolver_proyecto
from avance_obra.models import ActividadObra
from gastos.models import Gasto


def analizar_ejecucion_proyecto(nombre_proyecto):
    proyecto, error = resolver_proyecto(nombre_proyecto)
    if error:
        return error
    actividades = ActividadObra.objects.filter(proyecto=proyecto)
    avance = actividades.aggregate(promedio=Avg('porcentaje_avance'))['promedio']
    gasto = Gasto.objects.filter(proyecto=proyecto).exclude(estado='anulado').aggregate(total=Sum('monto'))['total']
    return {'estado': 'ok', 'proyecto': proyecto.nombre,
        'avance': float(avance) if avance is not None else None,
        'gasto': float(gasto) if gasto is not None else None,
        'actividades': actividades.count(),
        'evaluacion': 'El avance es una media simple de actividades. No existen ponderaciones físicas para comparar productividad con el gasto.',
        'recomendacion': 'Consultar el cronograma y el presupuesto aprobado. Los gastos registrados no acreditan pagos.'}
