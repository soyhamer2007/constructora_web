"""Razonamiento empresarial explicable sobre indicadores reales del sistema.

La evaluación general funciona incluso sin artefactos de predicción. Sus niveles
son reglas operativas, no probabilidades ni una predicción del modelo de riesgo.
Este módulo no accede al ORM: todos los hechos vienen de ``consultas``.
"""

from asistente_ia.servicios.consultas import obtener_datos_evaluacion


def evaluar_indicadores(datos):
    """Reglas puras: facilitan auditar por qué se produjo cada advertencia."""
    if datos["estado"] != "ok":
        return datos
    alertas = []
    conclusiones = []
    factores = []
    criticas = []
    limitaciones = [
        "El avance es el promedio simple de las actividades registradas.",
        "No hay un presupuesto registrado para evaluar sobrecostos.",
    ]
    avance = datos["avance"]

    if not datos["actividades"]:
        mensaje = "No existen actividades registradas para evaluar el avance del proyecto."
        alertas.append(mensaje)
        conclusiones.append(mensaje)
        limitaciones.append("No hay datos de actividades para evaluar el riesgo operativo completo.")
    else:
        factores.append(f"Se evaluaron {datos['actividades']} actividades registradas.")
        conclusiones.append(f"El avance registrado de las actividades es {avance:.2f}%.")

    if datos["retrasadas"]:
        mensaje = f"Hay {datos['retrasadas']} actividades registradas como retrasadas."
        alertas.append(mensaje)
        criticas.append(mensaje)
    if datos["vencidas"]:
        mensaje = f"Hay {datos['vencidas']} actividades incompletas con fecha programada vencida."
        alertas.append(mensaje)
        criticas.append(mensaje)
    if datos["proximas_vencer"]:
        alertas.append(
            f"Hay {datos['proximas_vencer']} actividades incompletas que vencen en los próximos tres días."
        )
    if datos["sin_responsable"]:
        alertas.append(f"Hay {datos['sin_responsable']} actividades pendientes sin responsable asignado.")
    if datos["actividades_inconsistentes"]:
        alertas.append(
            f"Hay {datos['actividades_inconsistentes']} actividades con incoherencias entre su estado y porcentaje."
        )
    if datos["materiales_bajo_stock"]:
        alertas.append(
            f"Hay {datos['materiales_bajo_stock']} materiales asociados que alcanzaron o están por debajo "
            "del stock mínimo de almacén."
        )

    activo = datos["codigo_estado"] in {"planificacion", "ejecucion"}
    if activo and datos["fecha_fin"] and datos["fecha_fin"] < datos["fecha_consulta"]:
        mensaje = "La fecha de finalización registrada del proyecto ya pasó y su estado sigue activo."
        alertas.append(mensaje)
        criticas.append(mensaje)
    if datos["codigo_estado"] == "finalizado" and avance is not None and avance < 100:
        alertas.append("El proyecto figura finalizado, pero el avance registrado de sus actividades es menor al 100%.")
    elif activo and avance is not None and avance >= 100:
        alertas.append("Las actividades registran 100% de avance, pero el proyecto conserva un estado activo.")

    if datos["gastos_registrados"]:
        conclusiones.append(f"Se registran gastos acumulados por S/ {datos['gasto']:.2f}.")
    else:
        conclusiones.append("No existen gastos registrados actualmente.")
        limitaciones.append("La ausencia de gastos registrados no demuestra ausencia de costos reales.")

    if criticas:
        riesgo = "Alto"
        factores.extend(criticas)
    elif not datos["actividades"]:
        riesgo = "No evaluable"
        factores.append("Faltan actividades registradas para evaluar el riesgo operativo.")
    elif alertas:
        riesgo = "Medio"
        factores.extend(alertas)
    else:
        riesgo = "Bajo"
        conclusiones.append("No se identificaron alertas operativas con los datos registrados.")

    if alertas:
        conclusiones.append(f"Se identificaron {len(alertas)} advertencias que requieren revisión.")

    return {
        **datos,
        "alertas": alertas,
        "alertas_criticas": criticas,
        "conclusiones": conclusiones,
        "factores": factores,
        "riesgo": riesgo,
        "metodo_riesgo": "reglas_operativas",
        "limitaciones": limitaciones,
    }


def evaluar_estado_proyecto(proyecto, *, proyectos=None):
    """Estado, avance, gasto y alertas del mismo proyecto autorizado."""
    return evaluar_indicadores(obtener_datos_evaluacion(proyecto, proyectos=proyectos))


# Nombre explícito para nuevas integraciones, sin sustituir el servicio histórico
# evaluacion_proyecto.evaluar_proyecto que continúa disponible para predicción ML.
evaluar_proyecto = evaluar_estado_proyecto
