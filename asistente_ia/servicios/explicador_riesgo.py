def explicar_riesgo(datos, riesgo):

    factores = []

    recomendaciones = []


    # Evaluación de avance

    if datos["avance"] < 40:

        factores.append(
            "El avance del proyecto es bajo."
        )

        recomendaciones.append(
            "Revisar el cronograma de actividades."
        )


    elif datos["avance"] >= 70:

        factores.append(
            "El proyecto presenta un avance adecuado."
        )


    # Evaluación de retrasos

    if datos["retrasos"] > 0:

        factores.append(
            f"Se encontraron {datos['retrasos']} actividades retrasadas."
        )

        recomendaciones.append(
            "Analizar las actividades pendientes."
        )


    else:

        factores.append(
            "No existen actividades retrasadas registradas."
        )


    # Evaluación de gastos

    if datos["gasto"] > 100000:

        factores.append(
            "El gasto acumulado es elevado."
        )

        recomendaciones.append(
            "Revisar el control presupuestal."
        )


    else:

        factores.append(
            "El gasto registrado se encuentra dentro del rango analizado."
        )


    # Recomendación final

    if not recomendaciones:

        recomendaciones.append(
            "Mantener seguimiento periódico del proyecto."
        )


    return {

        "riesgo": riesgo.upper(),

        "factores": factores,

        "recomendacion": recomendaciones

    }