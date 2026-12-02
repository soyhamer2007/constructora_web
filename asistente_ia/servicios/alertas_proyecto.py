from django.utils import timezone

from avance_obra.models import ActividadObra
from asistente_ia.servicios.consultas import resolver_proyecto



def generar_alertas_proyecto(nombre_proyecto):

    proyecto, error = resolver_proyecto(nombre_proyecto)
    if error:
        return error
    actividades = ActividadObra.objects.filter(proyecto=proyecto).order_by("pk")

    if not actividades.exists():

        return {
            "estado": "error",
            "mensaje":
            "No existen actividades registradas para este proyecto."
        }

    alertas = []
    recomendaciones = []
    fecha_actual = timezone.localdate()
    for actividad in actividades:

        # RESPONSABLE

        if not actividad.responsable:

            alertas.append(
                f"La actividad {actividad.nombre} "
                "no tiene responsable asignado."
            )

            recomendaciones.append(
                "Asignar responsables para mejorar "
                "el seguimiento de actividades."
            )


        # AVANCE

        if actividad.porcentaje_avance < 50:

            alertas.append(
                f"La actividad {actividad.nombre} "
                f"presenta un avance de "
                f"{actividad.porcentaje_avance}%."
            )

            recomendaciones.append(
                "Realizar seguimiento al avance "
                "de la actividad."
            )


        # FECHA

        if actividad.fecha_fin_programada:


            dias_restantes = (
                actividad.fecha_fin_programada
                -
                fecha_actual
            ).days


            if dias_restantes <= 3 and dias_restantes >= 0:

                alertas.append(
                    f"La actividad {actividad.nombre} "
                    "está próxima a su fecha programada "
                    "de finalización."
                )

                recomendaciones.append(
                    "Verificar cumplimiento del cronograma."
                )


    return {

        "estado": "ok",

        "proyecto":
        proyecto.nombre,

        "alertas":
        list(dict.fromkeys(alertas)),

        "recomendaciones":
        list(dict.fromkeys(recomendaciones))

    }
