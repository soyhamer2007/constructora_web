from django.db.models import Sum

from asistente_ia.servicios.consultas import resolver_proyecto
from gastos.models import Gasto


def analizar_finanzas_proyecto(nombre_proyecto):

    proyecto, error = resolver_proyecto(nombre_proyecto)
    if error:
        return error


    gastos = Gasto.objects.filter(
        proyecto=proyecto
    ).exclude(estado="anulado")


    total = gastos.aggregate(
        suma=Sum("monto")
    )["suma"] or 0


    categorias = {}


    for gasto in gastos:

        categoria = gasto.get_categoria_display()


        if categoria not in categorias:

            categorias[categoria] = 0


        categorias[categoria] += float(
            gasto.monto
        )


    porcentaje_categoria = {}


    for categoria, monto in categorias.items():

        if total > 0:

            porcentaje_categoria[categoria] = round(
                (monto / float(total)) * 100,
                2
            )


    categoria_mayor = None


    if categorias:

        categoria_mayor = max(
            categorias,
            key=categorias.get
        )


    if total == 0:

        estado = "Sin información financiera suficiente"

        observacion = (
            "El proyecto no cuenta con gastos registrados."
        )

    else:

        estado = "Información financiera registrada"

        observacion = (
            f"La mayor concentración de gasto "
            f"corresponde a {categoria_mayor}."
        )


    return {

        "estado": "ok",

        "proyecto":
        proyecto.nombre,

        "total":
        float(total),

        "categorias":
        categorias,

        "porcentajes":
        porcentaje_categoria,

        "categoria_mayor":
        categoria_mayor,

        "estado_financiero":
        estado,

        "observacion":
        observacion

    }
