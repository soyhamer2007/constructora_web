"""Ejecuta consultas y presenta resultados; no modifica memoria conversacional."""

from asistente_ia.servicios.analisis_ejecucion import analizar_ejecucion_proyecto
from asistente_ia.servicios.analisis_financiero import analizar_finanzas_proyecto
from asistente_ia.servicios.alertas_proyecto import generar_alertas_proyecto
from asistente_ia.servicios.consultas import (
    avance_proyecto,
    estado_proyecto,
    fecha_fin_proyecto,
    fecha_inicio_proyecto,
    gasto_por_proyecto,
    materiales_bajo_stock,
    trabajadores_por_proyecto,
    ubicacion_proyecto,
    resolver_proyecto,
)
from asistente_ia.servicios.reglas_negocio import evaluar_estado_proyecto
from asistente_ia.servicios.explicador_riesgo import explicar_riesgo
from asistente_ia.servicios.informe_proyecto import generar_informe_proyecto
from asistente_ia.servicios.resumen import resumen_proyecto
from asistente_ia.servicios.respuestas_generales import responder_intencion_general
from asistente_ia.servicios.permisos import puede_consultar
from asistente_ia.servicios.consultas_empresariales import (
    actividades_proyecto, asistencias_proyecto, materiales_proyecto,
    presupuesto_proyecto, incidencias_proyecto,
)
from asistente_ia.servicios.riesgo_proyecto import (
    ModeloRiesgoNoDisponible,
    obtener_datos_riesgo,
    predecir_riesgo,
)


INTENCIONES_PROYECTO = frozenset({
    "actividades_proyecto", "asistencias_proyecto", "materiales_proyecto",
    "presupuesto_proyecto", "incidencias_proyecto",
    "avance_proyecto",
    "gasto_por_proyecto",
    "analisis_financiero_proyecto",
    "riesgo_proyecto",
    "materiales_bajo_stock",
    "trabajadores_proyecto",
    "estado_proyecto",
    "ubicacion_proyecto",
    "informe_general_proyecto",
    "evaluacion_general_proyecto",
    "comparacion_avance_gasto",
    "resumen_proyecto",
    "fecha_inicio_proyecto",
    "fecha_fin_proyecto",
    "alertas_proyecto",
})


def _lineas(elementos, prefijo):
    return "\n".join(prefijo + elemento for elemento in elementos)


def _formatear_respuesta(intencion, resultado, pregunta):
    proyecto = resultado.get("proyecto", "")
    if "texto" in resultado:
        return resultado["texto"]
    if intencion == "gasto_por_proyecto":
        respuesta = f"El proyecto {proyecto} tiene un gasto acumulado de S/ {resultado['total']:.2f}."
        filtros = resultado.get("filtros") or {}
        if filtros:
            limites = []
            if filtros.get("fecha_desde"):
                limites.append(f"desde {filtros['fecha_desde']}")
            if filtros.get("fecha_hasta"):
                limites.append(f"hasta {filtros['fecha_hasta']}")
            if filtros.get("categoria"):
                limites.append(f"en {filtros['categoria'].replace('_', ' ')}")
            if filtros.get("categorias"):
                limites.append("en " + ", ".join(categoria.replace("_", " ") for categoria in filtros["categorias"]))
            respuesta += " Filtros aplicados: " + ", ".join(limites) + "."
        return respuesta
    if intencion == "avance_proyecto":
        return f"El proyecto {proyecto} tiene un avance actual de {float(resultado['avance']):.0f}%."
    if intencion == "estado_proyecto":
        return f"El proyecto {proyecto} se encuentra en estado: {resultado['estado_proyecto']}."
    if intencion == "ubicacion_proyecto":
        if not resultado["ubicacion"]:
            return f"El proyecto {proyecto} no tiene una ubicación registrada."
        return f"El proyecto {proyecto} está ubicado en {resultado['ubicacion']}."
    if intencion == "fecha_inicio_proyecto":
        return f"La obra {proyecto} inició el día {resultado['fecha_inicio']}."
    if intencion == "fecha_fin_proyecto":
        if resultado["fecha_fin"] is None:
            return f"El proyecto {proyecto} no tiene una fecha de finalización registrada."
        return f"La fecha de finalización del proyecto {proyecto} es {resultado['fecha_fin']}."
    if intencion == "resumen_proyecto":
        return (
            f"Resumen del proyecto {proyecto}:\n\n"
            f"Estado: {resultado['estado_proyecto']}\n"
            f"Avance actual: {float(resultado['avance']):.0f}%\n"
            f"Actividades registradas: {resultado['actividades']}\n"
            f"Gasto acumulado: S/ {float(resultado['gastos']):.2f}"
        )
    if intencion == "materiales_bajo_stock":
        if not resultado["materiales"]:
            if proyecto:
                return (
                    f"No existen materiales asociados al proyecto {proyecto} "
                    "por debajo del stock mínimo de almacén."
                )
            return "No existen materiales por debajo del stock mínimo."
        encabezado = "Materiales con stock bajo:\n\n"
        if proyecto:
            encabezado = (
                f"Materiales asociados al proyecto {proyecto} con stock bajo de almacén:\n\n"
            )
        return encabezado + "".join(
            f"• {material['nombre']} (Stock actual: {material['stock']} - mínimo: {material['minimo']})\n"
            for material in resultado["materiales"]
        )
    if intencion == "trabajadores_proyecto":
        if resultado["cantidad"] == 0:
            return f"El proyecto {proyecto} no tiene trabajadores asignados actualmente."
        trabajadores = "".join(
            f"• {trabajador['nombre']} - {trabajador['cargo']}\n"
            for trabajador in resultado["trabajadores"]
        )
        return (
            f"Trabajadores asignados al proyecto {proyecto}:\n\n"
            f"{trabajadores}\nTotal trabajadores: {resultado['cantidad']}"
        )
    if intencion == "riesgo_proyecto":
        analisis = explicar_riesgo(resultado, predecir_riesgo(resultado))
        factores = _lineas(analisis["factores"], "✓ ")
        recomendaciones = _lineas(analisis["recomendacion"], "✓ ")
        return (
            f"Análisis del proyecto {proyecto}:\n\n"
            f"Nivel de riesgo: {analisis['riesgo']}\n\n"
            f"Factores evaluados:\n{factores}\n\n"
            f"Datos del proyecto:\n"
            f"• Avance actual: {resultado['avance']}%\n"
            f"• Retrasos registrados: {resultado['retrasos']}\n"
            f"• Gasto acumulado: S/ {resultado['gasto']:.2f}\n\n"
            f"Recomendación:\n{recomendaciones}"
        )
    if intencion == "analisis_financiero_proyecto":
        palabras_gasto = (
            "cuánto", "cuanto", "cuánto dinero", "cuanto dinero",
            "gastado", "gasto total", "cuál es el gasto", "cual es el gasto",
        )
        if any(palabra in pregunta.lower() for palabra in palabras_gasto):
            return f"El proyecto {proyecto} tiene un gasto acumulado de S/ {resultado['total']:.2f}."
        distribucion = "".join(
            f"• {categoria}: S/ {monto:.2f} ({resultado['porcentajes'].get(categoria, 0)}%)\n"
            for categoria, monto in resultado["categorias"].items()
        )
        return (
            f"Análisis financiero del proyecto {proyecto}:\n\n"
            f"Gasto acumulado: S/ {resultado['total']:.2f}\n\n"
            f"Distribución de gastos:\n{distribucion}"
            f"\nEstado financiero:\n{resultado['estado_financiero']}\n\n"
            f"Observación:\n{resultado['observacion']}"
        )
    if intencion == "comparacion_avance_gasto":
        evaluacion = resultado["evaluacion"]
        if resultado["avance"] == 0:
            evaluacion = "No existe información suficiente de avance de obra."
        elif resultado["gasto"] == 0:
            evaluacion = "Existe avance registrado, pero no hay gastos asociados."
        return (
            f"Análisis de ejecución del proyecto {proyecto}:\n\n"
            f"Avance físico: {resultado['avance']}%\n\n"
            f"Gasto acumulado: S/ {resultado['gasto']:.2f}\n\n"
            f"Actividades registradas: {resultado['actividades']}\n\n"
            f"Evaluación:\n{evaluacion}"
        )
    if intencion == "informe_general_proyecto":
        return (
            f"Informe general del proyecto {proyecto}:\n\n"
            f"Estado: {resultado['estado_proyecto']}\n"
            f"Ubicación: {resultado['ubicacion']}\n\n"
            f"Fecha inicio: {resultado['fecha_inicio']}\n"
            f"Fecha fin: {resultado['fecha_fin']}\n\n"
            f"Avance actual: {resultado['avance']}%\n"
            f"Actividades registradas: {resultado['actividades']}\n\n"
            f"Gasto acumulado: S/ {resultado['gastos']:.2f}\n"
            f"Trabajadores asignados: {resultado['trabajadores']}\n"
            f"Asistencias registradas: {resultado['asistencias']}\n\n"
            f"Materiales asociados con bajo stock de almacén: {resultado['materiales_bajo_stock']}"
        )
    if intencion == "alertas_proyecto":
        alertas = _lineas(resultado["alertas"], "⚠ ")
        recomendaciones = _lineas(resultado["recomendaciones"], "✓ ")
        return (
            f"Alertas del proyecto {proyecto}:\n\n{alertas}\n\n"
            f"Recomendaciones:\n{recomendaciones}"
        )
    if intencion == "evaluacion_general_proyecto":
        alertas = (_lineas(resultado["alertas"], "⚠ ")
                   or "No se identificaron alertas operativas con los datos registrados.")
        conclusiones = _lineas(resultado["conclusiones"], "✓ ")
        avance = ("Sin avance registrado" if resultado["avance"] is None
                  else f"{float(resultado['avance']):g}%")
        return (
            f"Evaluación general del proyecto {proyecto}:\n\n"
            f"Estado: {resultado['estado_proyecto']}\n\n"
            f"Avance físico: {avance}\n\n"
            f"Gasto acumulado: S/ {resultado['gasto']:.2f}\n\n"
            f"Riesgo según indicadores registrados: {resultado['riesgo']}\n\n"
            f"Alertas detectadas:\n{alertas}\n\n"
            f"Conclusiones:\n{conclusiones}"
        )
    raise ValueError(f"Intención sin formato: {intencion}")


def generar_respuesta(intencion, proyecto=None, pregunta="", *, filtros=None, proyectos=None, usuario=None):
    """Devuelve el contrato histórico {respuesta: texto} para cada consulta.

    El gestor resuelve el proyecto y las selecciones antes de invocar el motor.
    También se admiten nombres y PK para llamadas de servicios preexistentes.
    """
    if usuario is not None and not puede_consultar(usuario, intencion):
        return {"respuesta": "No tiene permiso para consultar esta información.", "tipo": "sin_permiso"}
    consultas = {
        "actividades_proyecto": actividades_proyecto,
        "asistencias_proyecto": asistencias_proyecto,
        "materiales_proyecto": materiales_proyecto,
        "presupuesto_proyecto": presupuesto_proyecto,
        "incidencias_proyecto": incidencias_proyecto,
        "avance_proyecto": avance_proyecto,
        "gasto_por_proyecto": gasto_por_proyecto,
        "analisis_financiero_proyecto": analizar_finanzas_proyecto,
        "riesgo_proyecto": obtener_datos_riesgo,
        "materiales_bajo_stock": materiales_bajo_stock,
        "trabajadores_proyecto": trabajadores_por_proyecto,
        "estado_proyecto": estado_proyecto,
        "ubicacion_proyecto": ubicacion_proyecto,
        "informe_general_proyecto": generar_informe_proyecto,
        "evaluacion_general_proyecto": evaluar_estado_proyecto,
        "comparacion_avance_gasto": analizar_ejecucion_proyecto,
        "resumen_proyecto": resumen_proyecto,
        "fecha_inicio_proyecto": fecha_inicio_proyecto,
        "fecha_fin_proyecto": fecha_fin_proyecto,
        "alertas_proyecto": generar_alertas_proyecto,
    }
    consulta = consultas.get(intencion)
    if consulta is None:
        return responder_intencion_general(intencion) or {
            "respuesta": "No encontré información suficiente. Puedo ayudarte consultando los proyectos registrados."
        }
    if proyecto is None and intencion != "materiales_bajo_stock":
        return {
            "respuesta": "No encontré suficiente información. Seleccione el proyecto que desea consultar."
        }
    try:
        if proyecto is not None and proyectos is not None:
            proyecto, error = resolver_proyecto(proyecto, proyectos=proyectos)
            if error:
                return {"respuesta": error["mensaje"]}
        temporales = {clave: valor for clave, valor in (filtros or {}).items()
                      if clave in {"fecha_desde", "fecha_hasta", "categoria", "categorias"}}
        if temporales and intencion not in {"gasto_por_proyecto", "asistencias_proyecto"}:
            return {"respuesta": (
                "Puedo filtrar los gastos por fecha y categoría. Para esta consulta dispongo "
                "del estado actual registrado; solicítelo sin el período o consulte los gastos de ese período."
            )}
        if intencion in {"actividades_proyecto", "asistencias_proyecto", "materiales_proyecto",
                         "presupuesto_proyecto", "incidencias_proyecto"}:
            if intencion == "asistencias_proyecto":
                resultado = consulta(proyecto, filtros=filtros, pregunta=pregunta)
            else:
                resultado = consulta(proyecto, filtros=filtros)
        elif intencion == "materiales_bajo_stock" and proyectos is not None:
            resultado = consulta(proyecto, proyectos=proyectos)
        else:
            resultado = (consulta(proyecto, filtros=temporales) if temporales else consulta(proyecto))
        if temporales and resultado.get("estado") == "ok":
            resultado = {**resultado, "filtros": temporales}
        if resultado["estado"] != "ok":
            respuesta = resultado.get("mensaje", "No encontré información.")
            if resultado.get("opciones"):
                respuesta += "\n" + "\n".join(resultado["opciones"])
            return {"respuesta": respuesta}
        return {"respuesta": _formatear_respuesta(intencion, resultado, pregunta or "")}
    except ModeloRiesgoNoDisponible as exc:
        return {"respuesta": str(exc)}
