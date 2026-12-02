"""Indicadores ejecutivos con ámbitos y fechas explícitos.

Cada agregado usa una sola relación para evitar multiplicar gastos por actividades.
El avance es la media simple de actividades por proyecto, no avance físico ponderado.
El presupuesto siempre se compara con gastos acumulados hasta la fecha de corte;
el filtro desde/hasta solo delimita los movimientos y su evolución temporal.
"""
from datetime import date

from django import forms
from django.db.models import Avg, Count, ExpressionWrapper, F, FloatField, Q, Sum
from django.db.models.functions import TruncMonth
from django.urls import reverse
from django.utils import timezone

from avance_obra.models import ActividadObra, IncidenciaObra
from configuracion.permisos import puede_consultar, puede_operar
from gastos.models import Gasto
from materiales.models import Material
from proyectos.models import Proyecto
from trabajadores.models import Trabajador
from asistencias.models import Asistencia


class FiltroDashboard(forms.Form):
    proyecto = forms.ModelChoiceField(
        queryset=Proyecto.objects.order_by("nombre", "pk"),
        required=False, empty_label="Todos los proyectos",
    )
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get("desde"), datos.get("hasta")
        if desde and hasta and desde > hasta:
            raise forms.ValidationError("La fecha inicial no puede superar la fecha final.")
        if hasta and hasta > timezone.localdate():
            self.add_error("hasta", "La fecha de corte no puede ser futura.")
        if desde and desde > timezone.localdate():
            self.add_error("desde", "La fecha inicial no puede ser futura.")
        return datos


def _serie_mensual(filas, desde, hasta):
    """Calendario acotado: un mes sin registros conserva None, nunca un cero inventado."""
    if not filas:
        return [], []
    valores = {fila["mes"].strftime("%Y-%m"): float(fila["total"]) for fila in filas}
    primer_mes = desde or min(fila["mes"] for fila in filas)
    fin = hasta.year * 12 + hasta.month - 1
    inicio = max(primer_mes.year * 12 + primer_mes.month - 1, fin - 119)
    meses = [date(indice // 12, indice % 12 + 1, 1).strftime("%Y-%m") for indice in range(inicio, fin + 1)]
    return meses, [valores.get(mes) for mes in meses]


def construir_dashboard(usuario, parametros):
    hoy = timezone.localdate()
    form = FiltroDashboard(parametros)
    valido = form.is_valid()
    filtros = form.cleaned_data if valido else {}
    proyecto = filtros.get("proyecto")
    desde, hasta = filtros.get("desde"), filtros.get("hasta") or hoy
    permisos = {modulo: puede_consultar(usuario, modulo) for modulo in (
        "finanzas", "inventario", "avance", "incidencias", "trabajadores", "asistencias",
    )}
    proyectos = Proyecto.objects.order_by("nombre", "pk")
    if not valido:
        proyectos = proyectos.none()
    elif proyecto:
        proyectos = proyectos.filter(pk=proyecto.pk)
    ids = proyectos.values("pk")
    estados = dict(proyectos.order_by().values("estado").annotate(total=Count("pk")).values_list("estado", "total"))
    datos = {
        "filtro_dashboard": form, "filtro_valido": valido, "fecha_corte": hasta,
        "periodo_desde": desde, "proyecto_seleccionado": proyecto,
        "permisos_dashboard": permisos,
        "puede_crear_proyecto": puede_operar(usuario, "proyectos", "crear"),
        "proyectos": proyectos[:50], "total_proyectos": sum(estados.values()),
        "proyectos_activos": estados.get("ejecucion", 0),
        "proyectos_finalizados": estados.get("finalizado", 0),
        "proyectos_planificacion": estados.get("planificacion", 0),
        "obras_retrasadas": None, "materiales_stock_bajo": None,
        "dashboard_chart_data": {
            "proyectos_labels": [label for _, label in Proyecto.ESTADOS],
            "proyectos": [estados.get(valor, 0) for valor, _ in Proyecto.ESTADOS],
        },
    }
    graficos = datos["dashboard_chart_data"]
    if permisos["avance"]:
        actividades = ActividadObra.objects.filter(proyecto__in=ids)
        # El vencimiento depende del plazo, no de un estado manual ni de un % bajo.
        vencidas = actividades.filter(
            fecha_fin_programada__lt=hoy, porcentaje_avance__lt=100,
        ).exclude(estado__in=["finalizado", "suspendida", "suspendido"])
        progreso = list(actividades.values("proyecto_id", "proyecto__nombre").annotate(
            promedio=Avg("porcentaje_avance"), cantidad=Count("pk"),
        ).order_by("proyecto__nombre", "proyecto_id")[:12])
        datos.update({
            "obras_retrasadas": vencidas.count(),
            "proyectos_vencidos": vencidas.values("proyecto_id").distinct().count(),
            "actividades_en_proceso": actividades.filter(estado="en_proceso").count(),
            "proyectos_con_avance": actividades.values("proyecto_id").distinct().count(),
            "avance_promedio_obras": actividades.aggregate(media=Avg("porcentaje_avance"))["media"],
            "avance_por_proyecto": progreso,
            "actividades_vencidas": vencidas.select_related("proyecto").order_by("fecha_fin_programada")[:8],
        })
        # Grupos excluyentes, incluso si hay estados históricos incoherentes con el porcentaje.
        completadas_q = Q(estado="finalizado") | Q(porcentaje_avance__gte=100)
        incompletas = actividades.exclude(completadas_q)
        suspendidas = incompletas.filter(estado__in=["suspendido", "suspendida"]).count()
        vigentes = incompletas.exclude(estado__in=["suspendido", "suspendida"]).exclude(pk__in=vencidas.values("pk"))
        pendientes = vigentes.filter(estado="pendiente").count()
        en_proceso = vigentes.exclude(estado="pendiente").count()
        completadas = actividades.filter(completadas_q).count()
        datos.update(total_actividades=actividades.count(), actividades_completadas=completadas)
        graficos.update({
            "avance_proyecto_labels": [p["proyecto__nombre"] for p in progreso],
            "avance_proyecto_valores": [float(p["promedio"]) for p in progreso],
            "avance_proyecto_urls": [reverse("detalle_proyecto", args=[p["proyecto_id"]]) for p in progreso],
            "estados_distribucion_labels": ["Pendientes", "En curso", "Completadas", "Vencidas", "Suspendidas"],
            "estados_distribucion_valores": [pendientes, en_proceso, completadas, datos["obras_retrasadas"], suspendidas],
        })
    if permisos["finanzas"]:
        gastos = Gasto.objects.filter(proyecto__in=ids, fecha__lte=hasta).exclude(estado="anulado")
        periodo = gastos.filter(fecha__gte=desde) if desde else gastos
        datos["monto_total_gastos"] = periodo.aggregate(total=Sum("monto"))["total"]
        datos["total_gastos"] = periodo.count()
        por_mes = list(periodo.annotate(mes=TruncMonth("fecha")).values("mes").annotate(
            total=Sum("monto"),
        ).order_by("-mes")[:120])
        por_mes.reverse()
        meses_gastos, montos_gastos = _serie_mensual(por_mes, desde, hasta)
        categorias = list(periodo.values("categoria").annotate(total=Sum("monto")).order_by("categoria"))
        nombres = dict(Gasto.CATEGORIAS)
        presupuestados = proyectos.filter(presupuesto_aprobado__isnull=False)
        presupuesto = presupuestados.aggregate(total=Sum("presupuesto_aprobado"))["total"]
        acumulado = gastos.filter(proyecto__in=presupuestados.values("pk")).aggregate(total=Sum("monto"))["total"]
        # Un saldo requiere al menos un gasto registrado; ausencia no equivale a cero confirmado.
        saldo = presupuesto - acumulado if presupuesto is not None and acumulado is not None else None
        datos.update({
            "presupuesto_total": presupuesto,
            "proyectos_sin_presupuesto": proyectos.filter(presupuesto_aprobado__isnull=True).count(),
            "gasto_acumulado_presupuestado": acumulado, "saldo_presupuestario": saldo,
            "desviacion_monetaria": -saldo if saldo is not None else None,
            "desviacion_porcentual": (-saldo / presupuesto * 100) if saldo is not None and presupuesto else None,
            "ejecucion_presupuestaria_porcentaje": acumulado / presupuesto * 100 if acumulado is not None and presupuesto else None,
        })
        comparacion = list(presupuestados.values("pk", "nombre", "presupuesto_aprobado")[:12])
        gastos_comparacion = dict(gastos.filter(proyecto_id__in=[p["pk"] for p in comparacion]).values(
            "proyecto_id",
        ).annotate(total=Sum("monto")).values_list("proyecto_id", "total"))
        graficos.update({
            "gastos_meses": meses_gastos,
            "gastos_montos": montos_gastos,
            "gastos_categorias": [nombres.get(fila["categoria"], fila["categoria"]) for fila in categorias],
            "gastos_por_categoria": [float(fila["total"]) for fila in categorias],
            "presupuesto_labels": [p["nombre"] for p in comparacion],
            "presupuesto_valores": [float(p["presupuesto_aprobado"]) for p in comparacion],
            "presupuesto_gastos": [float(gastos_comparacion[p["pk"]]) if p["pk"] in gastos_comparacion else None for p in comparacion],
            "presupuesto_urls": [reverse("detalle_proyecto", args=[p["pk"]]) for p in comparacion],
        })
    if permisos["inventario"]:
        # Es un almacén global: no se atribuye su saldo a una obra por sus movimientos.
        materiales = Material.objects.filter(estado="activo") if valido else Material.objects.none()
        bajos = materiales.filter(stock_actual__lt=F("stock_minimo"))
        datos.update({
            "total_materiales": materiales.count(), "materiales_stock_bajo": bajos.count(),
            "materiales_sin_stock": materiales.filter(stock_actual__lte=0).count(),
            "materiales_en_minimo": materiales.filter(stock_actual=F("stock_minimo"), stock_actual__gt=0).count(),
            "materiales_bajo_minimo_positivo": bajos.filter(stock_actual__gt=0).count(),
            "materiales_suficientes": materiales.filter(stock_actual__gt=F("stock_minimo")).filter(stock_actual__gt=0).count(),
            "materiales_criticos": bajos.order_by("stock_actual", "nombre")[:12],
        })
        graficos["stock"] = [{
            "nombre": m.nombre, "actual": float(m.stock_actual), "minimo": float(m.stock_minimo),
            "unidad": m.unidad_medida,
        } for m in datos["materiales_criticos"]]
        graficos["inventario_estados"] = ["Sin stock", "Bajo mínimo", "En el mínimo", "Suficiente"]
        graficos["inventario_por_estado"] = [datos[clave] for clave in (
            "materiales_sin_stock", "materiales_bajo_minimo_positivo", "materiales_en_minimo", "materiales_suficientes",
        )]
        cobertura = bajos.filter(stock_minimo__gt=0).annotate(cobertura_porcentaje=ExpressionWrapper(
            F("stock_actual") * 100.0 / F("stock_minimo"), output_field=FloatField(),
        )).order_by("cobertura_porcentaje", "nombre", "pk")[:12]
        graficos["stock_cobertura"] = [{
            "nombre": m.nombre, "actual": float(m.stock_actual), "minimo": float(m.stock_minimo),
            "unidad": m.unidad_medida, "cobertura_porcentaje": m.cobertura_porcentaje,
        } for m in cobertura]
    if permisos["trabajadores"]:
        trabajadores = Trabajador.objects.all() if valido else Trabajador.objects.none()
        datos.update({
            "total_trabajadores": trabajadores.count(),
            "trabajadores_activos": trabajadores.filter(estado="activo").count(),
        })
    if permisos["asistencias"]:
        asistencias = Asistencia.objects.filter(proyecto__in=ids, fecha__lte=hasta)
        if desde:
            asistencias = asistencias.filter(fecha__gte=desde)
        datos["total_asistencias"] = asistencias.count()
        mensual = list(asistencias.annotate(mes=TruncMonth("fecha")).values("mes").annotate(
            total=Count("pk"),
        ).order_by("-mes")[:120])
        mensual.reverse()
        graficos["meses"], graficos["asistencias"] = _serie_mensual(mensual, desde, hasta)
    if permisos["incidencias"]:
        todas_incidencias = IncidenciaObra.objects.filter(proyecto__in=ids)
        incidencias = todas_incidencias.filter(estado__in=["abierta", "en_atencion"])
        datos["incidencias_pendientes"] = incidencias.count()
        datos["total_incidencias"] = todas_incidencias.count()
        prioridades = dict(incidencias.order_by().values("prioridad").annotate(total=Count("pk")).values_list("prioridad", "total"))
        graficos["incidencias_prioridades"] = [etiqueta for _, etiqueta in IncidenciaObra.PRIORIDADES]
        graficos["incidencias_por_prioridad"] = [prioridades.get(valor, 0) for valor, _ in IncidenciaObra.PRIORIDADES]
        datos["incidencias_urgentes"] = incidencias.select_related("proyecto").order_by(
            F("fecha_limite").asc(nulls_last=True), "-fecha_registro",
        )[:8]
    return datos
