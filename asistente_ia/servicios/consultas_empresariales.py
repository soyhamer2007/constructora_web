"""Consultas de lectura con filtros permitidos y resultados del ORM."""
from decimal import Decimal
import re

from django.db.models import Count, Sum, Q
from django.utils import timezone

from asistencias.models import Asistencia
from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material
from asistente_ia.servicios.clasificador import normalizar_texto

LIMITE = 30


def _resultado(proyecto, lineas):
    return {"estado": "ok", "proyecto": proyecto.nombre, "texto": "\n".join(lineas)}


def presupuesto_proyecto(proyecto, *, filtros=None):
    datos = Gasto.objects.filter(proyecto=proyecto).exclude(estado="anulado").aggregate(total=Sum("monto"), cantidad=Count("pk"))
    total = datos["total"] or Decimal("0")
    presupuesto = proyecto.presupuesto_aprobado
    lineas = [f"Control financiero del proyecto {proyecto.nombre}:"]
    if presupuesto is None:
        lineas.append("Presupuesto aprobado: Sin información registrada.")
    else:
        lineas.extend((
            f"Presupuesto aprobado: S/ {presupuesto:.2f}.",
            f"Saldo presupuestario (presupuesto − gastos): S/ {presupuesto - total:.2f}.",
            f"Desviación (gastos − presupuesto): S/ {total - presupuesto:.2f}.",
            ("Desviación porcentual: no calculable porque el presupuesto es cero."
             if presupuesto == 0 else
             f"Desviación porcentual: {(total - presupuesto) / presupuesto * 100:.2f}%."),
        ))
    lineas.append(f"Gastos registrados: S/ {total:.2f} ({datos['cantidad']} registros).")
    if not datos["cantidad"]:
        lineas.append("Sin información de gastos registrada; no equivale a confirmar que no hubo gastos.")
    lineas.append("Los gastos registrados no acreditan pagos realizados.")
    return _resultado(proyecto, lineas)


def actividades_proyecto(proyecto, *, filtros=None):
    filtros = filtros or {}
    actividades = ActividadObra.objects.filter(proyecto=proyecto)
    if filtros.get("actividad_id"):
        actividades = actividades.filter(pk=filtros["actividad_id"])
    total = actividades.count()
    lineas = [f"Actividades del proyecto {proyecto.nombre} ({total}):"]
    if not total:
        lineas.append("Sin información de actividades registrada.")
    for actividad in actividades.order_by("fecha_inicio", "pk")[:LIMITE]:
        vencida = (actividad.fecha_fin_programada < timezone.localdate()
                   and actividad.porcentaje_avance < 100
                   and actividad.estado not in {"finalizado", "suspendida"})
        lineas.append(
            f"• {actividad.nombre}: {actividad.porcentaje_avance:g}%; "
            f"{'Vencida' if vencida else actividad.get_estado_display()}; "
            f"prevista del {actividad.fecha_inicio} al {actividad.fecha_fin_programada}; "
            f"responsable: {actividad.responsable or 'Sin información registrada'}."
        )
    if total > LIMITE:
        lineas.append(f"Se muestran las primeras {LIMITE}. Consulte el cronograma para ver todas.")
    return _resultado(proyecto, lineas)


def asistencias_proyecto(proyecto, *, filtros=None, pregunta=""):
    filtros = filtros or {}
    registros = Asistencia.objects.filter(proyecto=proyecto)
    if filtros.get("trabajador_id"):
        registros = registros.filter(trabajador_id=filtros["trabajador_id"])
    for campo, lookup in (("fecha_desde", "fecha__gte"), ("fecha_hasta", "fecha__lte")):
        if filtros.get(campo):
            registros = registros.filter(**{lookup: filtros[campo]})
    texto = normalizar_texto(pregunta)
    periodo = (f" Período: {filtros.get('fecha_desde', 'sin inicio')} a "
               f"{filtros.get('fecha_hasta', 'sin fin')}." if
               filtros.get("fecha_desde") or filtros.get("fecha_hasta") else " En todos los registros disponibles.")
    if re.search(r"\b(tardanza|tardanzas|tarde|temprano|puntualidad)\b", texto):
        return _resultado(proyecto, [f"Asistencia de {proyecto.nombre}.{periodo}",
            "No se pueden determinar tardanzas ni llegadas tempranas: el sistema no registra horarios ni tolerancias de asistencia."])
    if re.search(r"\b(faltaron|faltas|inasistencia|inasistencias|ausencia|ausencias|ausentes)\b", texto):
        return _resultado(proyecto, [f"Asistencia de {proyecto.nombre}.{periodo}",
            "El sistema no registra ausencias confirmadas ni un calendario de jornadas; una marcación faltante no demuestra una falta."])
    if re.search(r"\b(horas|hora trabajada|jornada trabajada)\b", texto):
        return _resultado(proyecto, [f"Asistencia de {proyecto.nombre}.{periodo}",
            "No es posible calcular horas trabajadas de forma fiable: no hay reglas registradas para turnos, pausas o jornadas entre días."])
    if re.search(r"\b(porcentaje|tasa)\b", texto):
        return _resultado(proyecto, [f"Asistencia de {proyecto.nombre}.{periodo}",
            "No se puede calcular un porcentaje de asistencia fiable sin un calendario de jornadas esperadas y estados de ausencia."])
    incompleta = re.search(r"\b(incomplet[oa]s?|marcaciones pendientes|registros pendientes)\b", texto)
    marca_ausente = re.search(r"\b(?:no(?: (?:marco|marcaron|registr[oa]|registraron|tiene|tienen))?|sin|falta de|faltante|olvidaron registrar)\b.*?\b(entrada|salida)\b", texto)
    if incompleta or marca_ausente:
        falta = marca_ausente.group(1) if marca_ausente else None
        grupos = (registros.values("fecha", "trabajador_id", "trabajador__nombres", "trabajador__apellidos")
                  .annotate(entradas=Count("pk", filter=Q(tipo="entrada")),
                            salidas=Count("pk", filter=Q(tipo="salida")))
                  .order_by("-fecha", "trabajador__apellidos", "trabajador_id"))
        grupos = (grupos.filter(**{"entradas" if falta == "entrada" else "salidas": 0})
                  if falta else grupos.filter(Q(entradas=0) | Q(salidas=0)))
        total = grupos.count()
        lineas = [f"Marcaciones {'sin ' + falta if falta else 'incompletas'} en {proyecto.nombre}.{periodo}",
                  f"Días por trabajador con la otra marca registrada: {total}."]
        for grupo in grupos[:LIMITE]:
            detalle = "sin entrada" if not grupo["entradas"] else "sin salida"
            lineas.append(f"• {grupo['fecha']} · {grupo['trabajador__nombres']} {grupo['trabajador__apellidos']} · {detalle}.")
        if total > LIMITE:
            lineas.append(f"Se muestran los primeros {LIMITE} casos.")
        lineas.append("No incluye personas sin ninguna marca y no confirma una ausencia.")
        return _resultado(proyecto, lineas)
    if re.search(r"\b(asistieron|asistio|marcaron|marco|entrada|entradas)\b", texto):
        entradas = registros.filter(tipo="entrada")
        cantidad = entradas.values("trabajador_id").distinct().count()
        lineas = [f"Asistencia de {proyecto.nombre}.{periodo}",
            f"Trabajadores distintos con al menos una entrada registrada: {cantidad}.",
            "Es un recuento de marcaciones, no de jornadas completas ni de ausencias."]
        if re.search(r"\b(quien|quienes|lista|muestra|muestrame)\b", texto):
            personas = (entradas.values("trabajador_id", "trabajador__nombres", "trabajador__apellidos")
                        .order_by("trabajador__apellidos", "trabajador__nombres", "trabajador_id").distinct())
            for persona in personas[:LIMITE]:
                lineas.append(f"• {persona['trabajador__nombres']} {persona['trabajador__apellidos']}.")
            if cantidad > LIMITE:
                lineas.append(f"Se muestran los primeros {LIMITE} trabajadores.")
        return _resultado(proyecto, lineas)
    resumen = registros.aggregate(
        registros=Count("pk"), trabajadores=Count("trabajador_id", distinct=True),
    )
    entradas = registros.filter(tipo="entrada").values("trabajador_id").distinct().count()
    salidas = registros.filter(tipo="salida").values("trabajador_id").distinct().count()
    lineas = [f"Asistencias del proyecto {proyecto.nombre}.{periodo}",
              f"Registros: {resumen['registros']}; trabajadores distintos: {resumen['trabajadores']}.",
              f"Trabajadores con entrada registrada: {entradas}; con salida registrada: {salidas}."]
    if not resumen["registros"]:
        lineas.append("Sin información de asistencias registrada para los filtros solicitados.")
    for dato in registros.select_related("trabajador").order_by("-fecha", "-hora", "-pk")[:LIMITE]:
        lineas.append(f"• {dato.fecha} {dato.hora:%H:%M} · {dato.trabajador} · {dato.get_tipo_display()}.")
    if resumen["registros"] > LIMITE:
        lineas.append(f"Se muestran los últimos {LIMITE} registros.")
    lineas.append("Los marcajes de entrada y salida no equivalen a días ni horas trabajadas.")
    return _resultado(proyecto, lineas)


def materiales_proyecto(proyecto, *, filtros=None):
    filtros = filtros or {}
    materiales = Material.objects.filter(movimientos__proyecto=proyecto).distinct()
    if filtros.get("material_id"):
        materiales = materiales.filter(pk=filtros["material_id"])
    total = materiales.count()
    lineas = [
        f"Materiales asociados al proyecto {proyecto.nombre} ({total}):",
        "Las cantidades corresponden al almacén general; no representan stock exclusivo de la obra.",
    ]
    for material in materiales.order_by("nombre", "pk")[:LIMITE]:
        lineas.append(
            f"• {material.nombre}: {material.stock_actual:g} {material.unidad_medida}; "
            f"mínimo: {material.stock_minimo:g}."
        )
    if not total:
        lineas.append("Sin movimientos de materiales registrados para esta consulta.")
    if total > LIMITE:
        lineas.append(f"Se muestran los primeros {LIMITE} materiales.")
    return _resultado(proyecto, lineas)


def incidencias_proyecto(proyecto, *, filtros=None):
    from avance_obra.models import IncidenciaObra

    filtros = filtros or {}
    incidencias = IncidenciaObra.objects.filter(proyecto=proyecto)
    if filtros.get("actividad_id"):
        incidencias = incidencias.filter(actividad_id=filtros["actividad_id"])
    total = incidencias.count()
    pendientes = incidencias.exclude(estado__in=("resuelta", "cerrada")).count()
    lineas = [
        f"Incidencias del proyecto {proyecto.nombre}: {total} registradas; {pendientes} pendientes."
    ]
    for incidencia in incidencias.order_by("-fecha_registro", "-pk")[:LIMITE]:
        lineas.append(
            f"• {incidencia.titulo}: {incidencia.get_estado_display()}; "
            f"prioridad {incidencia.get_prioridad_display()}; "
            f"fecha límite: {incidencia.fecha_limite or 'Sin información registrada'}."
        )
    if not total:
        lineas.append("Sin incidencias registradas.")
    if total > LIMITE:
        lineas.append(f"Se muestran las últimas {LIMITE} incidencias.")
    return _resultado(proyecto, lineas)
