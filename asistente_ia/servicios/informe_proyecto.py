from django.db.models import Avg, Sum

from asistente_ia.servicios.consultas import materiales_bajo_stock, resolver_proyecto
from avance_obra.models import ActividadObra
from gastos.models import Gasto
from asistencias.models import Asistencia
from asignaciones.models import AsignacionProyecto



def generar_informe_proyecto(nombre_proyecto):


    proyecto, error = resolver_proyecto(nombre_proyecto)
    if error:
        return error



    # =========================
    # AVANCE
    # =========================

    actividades = ActividadObra.objects.filter(
        proyecto=proyecto
    )


    avance = actividades.aggregate(
        promedio=Avg(
            "porcentaje_avance"
        )
    )["promedio"] or 0



    cantidad_actividades = actividades.count()



    # =========================
    # GASTOS
    # =========================

    gastos = Gasto.objects.filter(
        proyecto=proyecto
    ).exclude(estado="anulado")


    total_gasto = gastos.aggregate(
        total=Sum(
            "monto"
        )
    )["total"] or 0



    # =========================
    # TRABAJADORES
    # =========================

    trabajadores = AsignacionProyecto.objects.filter(
        proyecto=proyecto,
        estado="activo"
    ).count()



    # =========================
    # ASISTENCIAS
    # =========================

    asistencias = Asistencia.objects.filter(
        proyecto=proyecto
    ).count()



    # =========================
    # MATERIALES BAJO STOCK
    # =========================

    materiales = len(materiales_bajo_stock(proyecto)["materiales"])



    return {

        "estado": "ok",

        "proyecto":
        proyecto.nombre,

        "ubicacion":
        proyecto.ubicacion,

        "estado_proyecto":
        proyecto.estado,

        "fecha_inicio":
        proyecto.fecha_inicio,

        "fecha_fin":
        proyecto.fecha_fin,

        "avance":
        float(avance),

        "actividades":
        cantidad_actividades,

        "gastos":
        float(total_gasto),

        "trabajadores":
        trabajadores,

        "asistencias":
        asistencias,

        "materiales_bajo_stock":
        materiales

    }
