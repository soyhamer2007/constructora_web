"""Adaptador del análisis existente para una instantánea exacta del proyecto.

Los servicios conversacionales buscan proyectos por fragmentos de nombre. El
reporte trabaja con registros ya acotados por PK y reutiliza el predictor y su
explicador sin modificar el asistente ni cargar el clasificador NLP.
"""

import logging

from asistente_ia.servicios.explicador_riesgo import explicar_riesgo


logger = logging.getLogger(__name__)


def _predecir_riesgo(datos):
    """Carga dependencias de aprendizaje automático únicamente al utilizarlas."""
    from asistente_ia.servicios.riesgo_proyecto import predecir_riesgo

    return predecir_riesgo(datos)


def _unicos(mensajes):
    """Conserva un orden estable y elimina recomendaciones repetidas."""
    return list(dict.fromkeys(mensajes))


def obtener_analisis_inteligente(datos):
    """Devuelve alertas, conclusiones y riesgo sin nuevas consultas por nombre.

    Los errores de dependencias o del modelo predictivo se registran y degradan
    solamente esa sección. Las reglas operativas siguen disponibles; nunca se
    presenta un riesgo estimado como si procediera del modelo entrenado.
    """
    proyecto = datos["proyecto"]
    actividades = datos["actividades"]
    hoy = datos["generado_en"].date()
    alertas = []
    conclusiones = []

    for actividad in actividades:
        if not (actividad.responsable or "").strip():
            alertas.append(
                f"La actividad {actividad.nombre} no tiene responsable asignado."
            )
            conclusiones.append(
                "Asignar responsables para mejorar el seguimiento de actividades."
            )
        if actividad.porcentaje_avance < 50:
            alertas.append(
                f"La actividad {actividad.nombre} presenta un avance de "
                f"{actividad.porcentaje_avance:.2f}%."
            )
            conclusiones.append("Realizar seguimiento al avance de las actividades.")

        pendiente = actividad.estado != "finalizado" and actividad.porcentaje_avance < 100
        dias_restantes = (
            (actividad.fecha_fin_programada - hoy).days
            if actividad.fecha_fin_programada else None
        )
        if pendiente and dias_restantes is not None and 0 <= dias_restantes <= 3:
            alertas.append(
                f"La actividad {actividad.nombre} está próxima a su fecha "
                "programada de finalización."
            )
            conclusiones.append("Verificar el cumplimiento del cronograma.")
        if actividad.estado == "retrasado" or (
            pendiente and dias_restantes is not None and dias_restantes < 0
        ):
            alertas.append(f"La actividad {actividad.nombre} registra un retraso.")
            conclusiones.append("Revisar las actividades retrasadas y actualizar su planificación.")

    for fila in datos["materiales"]:
        if fila["critico"]:
            material = fila["material"]
            alertas.append(
                f"{material.nombre}: inventario global en nivel crítico "
                f"({material.stock_actual:.2f} {material.unidad_medida}; "
                f"mínimo {material.stock_minimo:.2f})."
            )
            conclusiones.append("Programar la reposición de los materiales en nivel crítico.")

    if not actividades:
        conclusiones.append(
            "Registrar actividades de obra para evaluar el avance y el riesgo del proyecto."
        )
    elif datos["avance"] < 50:
        conclusiones.append(
            "El proyecto presenta un avance menor al 50%; requiere seguimiento continuo."
        )
    else:
        conclusiones.append("El proyecto presenta un avance significativo de ejecución.")

    if datos["gastos"]:
        conclusiones.append(
            f"Los gastos vigentes acumulados ascienden a S/ {datos['total_gastos']:,.2f}."
        )
    else:
        conclusiones.append("No existen gastos vigentes registrados actualmente.")

    if datos["categorias"] and datos["total_gastos"] > 0:
        mayor = max(datos["categorias"], key=lambda categoria: categoria["monto"])
        observacion_financiera = (
            f"La mayor concentración del gasto corresponde a {mayor['nombre']}, "
            f"con S/ {mayor['monto']:,.2f} ({mayor['porcentaje']:.2f}% del total vigente)."
        )
    elif datos["gastos"]:
        observacion_financiera = (
            "El total de gastos vigentes no es positivo; no se calcula una distribución porcentual."
        )
    else:
        observacion_financiera = "El proyecto no cuenta con gastos vigentes registrados."

    riesgo = None
    nota_ia = (
        "Alertas y recomendaciones basadas en las reglas del análisis inteligente. "
        "El modelo predictivo requiere actividades registradas."
    )
    if actividades:
        metricas = {
            "estado": "ok",
            "proyecto": proyecto.nombre,
            "avance": float(datos["avance"]),
            "retrasos": sum(actividad.estado == "retrasado" for actividad in actividades),
            "gasto": float(datos["total_gastos"]),
            "dias": (hoy - proyecto.fecha_inicio).days,
        }
        try:
            prediccion = _predecir_riesgo(metricas)
            explicacion = explicar_riesgo(metricas, prediccion)
        except Exception:
            logger.exception("Análisis predictivo no disponible para el proyecto %s", proyecto.pk)
            nota_ia = (
                "Análisis predictivo no disponible. Se muestran alertas y recomendaciones "
                "basadas en las reglas del análisis inteligente y en los registros del proyecto."
            )
        else:
            riesgo = explicacion["riesgo"]
            conclusiones.extend(explicacion["recomendacion"])
            nota_ia = (
                "Riesgo estimado mediante el modelo predictivo existente. Alertas y "
                "recomendaciones basadas en los registros del proyecto; gastos anulados excluidos."
            )

    return {
        "alertas": _unicos(alertas),
        "conclusiones": _unicos(conclusiones),
        "observacion_financiera": observacion_financiera,
        "riesgo": riesgo,
        "nota_ia": nota_ia,
    }
