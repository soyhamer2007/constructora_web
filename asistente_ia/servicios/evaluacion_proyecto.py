from asistente_ia.servicios.riesgo_proyecto import (
    obtener_datos_riesgo,
    predecir_riesgo
)

from asistente_ia.servicios.explicador_riesgo import (
    explicar_riesgo
)

from asistente_ia.servicios.alertas_proyecto import (
    generar_alertas_proyecto
)


def evaluar_proyecto(nombre_proyecto):


    datos_riesgo = obtener_datos_riesgo(
        nombre_proyecto
    )


    if datos_riesgo["estado"] != "ok":
        return datos_riesgo



    riesgo = predecir_riesgo(
        datos_riesgo
    )


    analisis_riesgo = explicar_riesgo(
        datos_riesgo,
        riesgo
    )


    alertas = generar_alertas_proyecto(
        nombre_proyecto
    )



    conclusiones = []
    if alertas["estado"] != "ok":
        conclusiones.append(alertas["mensaje"])



    # Evaluación del avance

    if datos_riesgo["avance"] < 50:

        conclusiones.append(
            "El proyecto presenta un avance menor al 50%, por lo que requiere seguimiento continuo."
        )


    else:

        conclusiones.append(
            "El proyecto presenta un avance significativo."
        )



    # Evaluación del gasto

    if datos_riesgo["gasto"] > 0:

        conclusiones.append(
            f"Se registran gastos acumulados por S/ {datos_riesgo['gasto']:.2f}."
        )


    else:

        conclusiones.append(
            "No existen gastos registrados actualmente."
        )



    # Evaluación de alertas

    if alertas["estado"] == "ok":

        cantidad_alertas = len(
            alertas["alertas"]
        )


        if cantidad_alertas > 0:

            conclusiones.append(
                f"Se identificaron {cantidad_alertas} alertas que requieren revisión."
            )

        else:

            conclusiones.append(
                "No se identificaron alertas operativas."
            )



    return {


        "estado":
        "ok",


        "proyecto":
        datos_riesgo["proyecto"],


        "avance":
        datos_riesgo["avance"],


        "gasto":
        datos_riesgo["gasto"],


        "riesgo":
        analisis_riesgo["riesgo"],


        "factores":
        analisis_riesgo["factores"],


        "alertas":
        alertas.get("alertas", [alertas.get("mensaje", "Sin información de alertas.")]),


        "conclusiones":
        conclusiones

    }
