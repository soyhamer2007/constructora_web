from django.db.models import Sum, Avg

from asistente_ia.servicios.consultas import resolver_proyecto
from gastos.models import Gasto
from avance_obra.models import ActividadObra



def resumen_proyecto(nombre_proyecto):

    proyecto, error = resolver_proyecto(nombre_proyecto)
    if error:
        return error


    # Gastos

    gastos = Gasto.objects.filter(
        proyecto=proyecto
    ).exclude(estado="anulado").aggregate(
        total=Sum("monto")
    )


    total_gastos = gastos["total"] or 0



    # Avance

    avance = ActividadObra.objects.filter(
        proyecto=proyecto
    ).aggregate(
        promedio=Avg("porcentaje_avance")
    )


    porcentaje = avance["promedio"] or 0



    # Actividades

    cantidad_actividades = ActividadObra.objects.filter(
        proyecto=proyecto
    ).count()



    return {

        "estado": "ok",

        "proyecto": proyecto.nombre,

        "estado_proyecto": proyecto.get_estado_display(),

        "avance": porcentaje,

        "actividades": cantidad_actividades,

        "gastos": total_gastos

    }
