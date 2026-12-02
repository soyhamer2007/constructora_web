"""Acceso a los datos empresariales, separado del diálogo y del razonamiento.

Los servicios históricos conservan sus contratos. ``proyectos`` permite aportar
un QuerySet autorizado: ninguna resolución por nombre, PK o instancia sale de
ese catálogo. Sin ese argumento se conserva el catálogo global del sistema.
"""

from datetime import date, datetime, timedelta

from django.db.models import Avg, Count, F, Q, Sum
from django.utils import timezone

from asignaciones.models import AsignacionProyecto
from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material
from proyectos.models import Proyecto


def catalogo_proyectos(proyectos=None):
    """Devuelve el catálogo del llamador sin ampliarlo ni evaluarlo."""
    return Proyecto.objects.all() if proyectos is None else proyectos


def obtener_proyecto_por_id(identificador, *, proyectos=None):
    if not isinstance(identificador, int) or isinstance(identificador, bool):
        return None
    return catalogo_proyectos(proyectos).filter(pk=identificador).first()


def nombres_proyectos(identificadores, *, proyectos=None):
    return list(catalogo_proyectos(proyectos).filter(
        pk__in=identificadores,
    ).values_list("nombre", flat=True))


def buscar_proyecto(nombre, *, proyectos=None):
    """Acepta Proyecto, PK entero o nombre histórico; conserva las ambigüedades.

    Un nombre exacto tiene prioridad sobre coincidencias parciales. Los PK deben
    llegar como enteros: una cadena numérica puede ser el nombre de una obra.
    """
    if isinstance(nombre, Proyecto):
        if nombre.pk is None:
            return None
        if proyectos is None:
            return nombre
        return obtener_proyecto_por_id(nombre.pk, proyectos=proyectos)
    if isinstance(nombre, int) and not isinstance(nombre, bool):
        return obtener_proyecto_por_id(nombre, proyectos=proyectos)
    if not isinstance(nombre, str) or not nombre.strip():
        return None
    catalogo = catalogo_proyectos(proyectos)
    resultados = list(catalogo.filter(nombre__iexact=nombre.strip()).order_by("pk"))
    if not resultados:
        resultados = list(catalogo.filter(nombre__icontains=nombre.strip()).order_by("pk"))
    if len(resultados) == 1:
        return resultados[0]
    return resultados or None


def resolver_proyecto(referencia, *, proyectos=None):
    """Devuelve (proyecto, error) sin escoger arbitrariamente entre homónimos."""
    proyecto = buscar_proyecto(referencia, proyectos=proyectos)
    if proyecto is None:
        return None, {
            "estado": "error",
            "mensaje": "No encontré el proyecto solicitado.",
        }
    if isinstance(proyecto, list):
        return None, {
            "estado": "seleccion",
            "mensaje": "Encontré varios proyectos. Seleccione el proyecto que desea consultar.",
            "opciones": [f"{p.pk} - {p.nombre}" for p in proyecto],
        }
    return proyecto, None


def _filtrar_gastos(gastos, filtros):
    """Aplica únicamente filtros conocidos; nunca construye lookups del usuario."""
    filtros = filtros or {}
    if not isinstance(filtros, dict):
        return None, {"estado": "error", "mensaje": "Indique filtros válidos para consultar los gastos."}
    fechas = {}
    for clave in ("fecha_desde", "fecha_hasta"):
        valor = filtros.get(clave)
        if valor is None:
            continue
        try:
            if isinstance(valor, datetime):
                valor = valor.date()
            elif not isinstance(valor, date):
                valor = date.fromisoformat(valor)
        except (TypeError, ValueError):
            return None, {"estado": "error", "mensaje": "Indique una fecha válida para consultar los gastos."}
        fechas[clave] = valor
    if fechas.get("fecha_desde") and fechas.get("fecha_hasta"):
        if fechas["fecha_desde"] > fechas["fecha_hasta"]:
            return None, {"estado": "error", "mensaje": "La fecha inicial no puede ser posterior a la fecha final."}
    if "fecha_desde" in fechas:
        gastos = gastos.filter(fecha__gte=fechas["fecha_desde"])
    if "fecha_hasta" in fechas:
        gastos = gastos.filter(fecha__lte=fechas["fecha_hasta"])
    categoria = filtros.get("categoria")
    categorias = filtros.get("categorias")
    if categorias is not None:
        if (not isinstance(categorias, list) or not categorias
                or any(not isinstance(valor, str) or valor not in dict(Gasto.CATEGORIAS)
                       for valor in categorias)):
            return None, {
                "estado": "error",
                "mensaje": "Indique una lista de categorías de gastos registradas.",
            }
        if categoria:
            return None, {
                "estado": "error",
                "mensaje": "Indique una categoría o una lista de categorías, sin combinar ambos filtros.",
            }
        gastos = gastos.filter(categoria__in=categorias)
    if categoria:
        if not isinstance(categoria, str) or categoria not in dict(Gasto.CATEGORIAS):
            return None, {"estado": "error", "mensaje": "Indique una categoría de gastos registrada."}
        gastos = gastos.filter(categoria=categoria)
    return gastos, None


def gasto_por_proyecto(nombre_proyecto, *, filtros=None, proyectos=None):
    proyecto, error = resolver_proyecto(nombre_proyecto, proyectos=proyectos)
    if error:
        return error
    gastos, error = _filtrar_gastos(Gasto.objects.filter(proyecto=proyecto).exclude(estado="anulado"), filtros)
    if error:
        return error
    monto = gastos.aggregate(suma=Sum("monto"))["suma"] or 0
    return {"estado": "ok", "proyecto": proyecto.nombre, "total": monto}


def materiales_bajo_stock(proyecto=None, *, proyectos=None):
    """Stock de almacén; opcionalmente solo materiales con movimientos en la obra.

    Los modelos existentes no almacenan stock por proyecto. El filtro identifica
    materiales asociados, pero las cantidades siguen siendo las del almacén.
    Sin argumentos se conserva la consulta global histórica.
    """
    materiales = Material.objects.filter(stock_actual__lte=F("stock_minimo"))
    if proyecto is not None:
        proyecto, error = resolver_proyecto(proyecto, proyectos=proyectos)
        if error:
            return error
        materiales = materiales.filter(movimientos__proyecto=proyecto).distinct()
    elif proyectos is not None:
        materiales = materiales.filter(movimientos__proyecto__in=proyectos).distinct()
    resultado = {
        "estado": "ok",
        "materiales": [
            {"nombre": material.nombre, "stock": material.stock_actual, "minimo": material.stock_minimo}
            for material in materiales.order_by("nombre", "pk")
        ],
    }
    if proyecto is not None:
        resultado["proyecto"] = proyecto.nombre
        resultado["ambito"] = "stock_almacen_materiales_asociados"
    return resultado


def avance_proyecto(nombre_proyecto, *, proyectos=None):
    proyecto, error = resolver_proyecto(nombre_proyecto, proyectos=proyectos)
    if error:
        return error
    avance = ActividadObra.objects.filter(proyecto=proyecto).aggregate(
        avance=Avg("porcentaje_avance")
    )["avance"]
    if avance is None:
        return {"estado": "error", "mensaje": "No encontré avance registrado para ese proyecto."}
    return {"estado": "ok", "proyecto": proyecto.nombre, "avance": avance}


def fecha_inicio_proyecto(nombre_proyecto, *, proyectos=None):
    proyecto, error = resolver_proyecto(nombre_proyecto, proyectos=proyectos)
    if error:
        return error
    return {"estado": "ok", "proyecto": proyecto.nombre, "fecha_inicio": proyecto.fecha_inicio}


def estado_proyecto(nombre_proyecto, *, proyectos=None):
    proyecto, error = resolver_proyecto(nombre_proyecto, proyectos=proyectos)
    if error:
        return error
    return {"estado": "ok", "proyecto": proyecto.nombre, "estado_proyecto": proyecto.get_estado_display()}


def ubicacion_proyecto(nombre_proyecto, *, proyectos=None):
    proyecto, error = resolver_proyecto(nombre_proyecto, proyectos=proyectos)
    if error:
        return error
    return {"estado": "ok", "proyecto": proyecto.nombre, "ubicacion": proyecto.ubicacion}


def fecha_fin_proyecto(nombre_proyecto, *, proyectos=None):
    proyecto, error = resolver_proyecto(nombre_proyecto, proyectos=proyectos)
    if error:
        return error
    return {"estado": "ok", "proyecto": proyecto.nombre, "fecha_fin": proyecto.fecha_fin}


def trabajadores_por_proyecto(nombre_proyecto, *, proyectos=None):
    proyecto, error = resolver_proyecto(nombre_proyecto, proyectos=proyectos)
    if error:
        return error
    asignaciones = AsignacionProyecto.objects.filter(
        proyecto=proyecto, estado="activo"
    ).select_related("trabajador")
    trabajadores = [
        {
            "nombre": f"{asignacion.trabajador.nombres} {asignacion.trabajador.apellidos}",
            "cargo": asignacion.cargo_en_obra,
        }
        for asignacion in asignaciones
    ]
    return {
        "estado": "ok",
        "proyecto": proyecto.nombre,
        "cantidad": len(trabajadores),
        "trabajadores": trabajadores,
    }


def obtener_avance_proyecto(proyecto, *, proyectos=None):
    return avance_proyecto(proyecto, proyectos=proyectos)


def obtener_gastos_proyecto(proyecto, *, filtros=None, proyectos=None):
    return gasto_por_proyecto(proyecto, filtros=filtros, proyectos=proyectos)


def obtener_estado_proyecto(proyecto, *, proyectos=None):
    return estado_proyecto(proyecto, proyectos=proyectos)


def obtener_materiales_bajo_stock(proyecto=None, *, proyectos=None):
    return materiales_bajo_stock(proyecto, proyectos=proyectos)


def obtener_trabajadores_proyecto(proyecto, *, proyectos=None):
    return trabajadores_por_proyecto(proyecto, proyectos=proyectos)


def obtener_riesgos_proyecto(proyecto, *, proyectos=None):
    """Datos para la predicción existente; la carga ML pertenece a su servicio."""
    from asistente_ia.servicios.riesgo_proyecto import obtener_datos_riesgo

    proyecto, error = resolver_proyecto(proyecto, proyectos=proyectos)
    return error or obtener_datos_riesgo(proyecto)


def obtener_datos_evaluacion(proyecto, *, proyectos=None):
    """Indicadores verificables para reglas de negocio, sin inferencias ML.

    El avance es la media simple usada por los módulos existentes. Se conserva
    ``None`` cuando faltan actividades para distinguir ausencia de datos de 0%.
    No hay presupuesto ni ponderaciones de actividades en los modelos actuales.
    """
    proyecto, error = resolver_proyecto(proyecto, proyectos=proyectos)
    if error:
        return error
    hoy = timezone.localdate()
    pendiente = ~Q(estado="finalizado") & Q(porcentaje_avance__lt=100)
    indicadores = ActividadObra.objects.filter(proyecto=proyecto).aggregate(
        actividades=Count("pk"),
        avance=Avg("porcentaje_avance"),
        retrasadas=Count("pk", filter=Q(estado="retrasado") & pendiente),
        vencidas=Count("pk", filter=Q(fecha_fin_programada__lt=hoy) & pendiente),
        proximas_vencer=Count("pk", filter=Q(
            fecha_fin_programada__range=(hoy, hoy + timedelta(days=3)),
        ) & pendiente),
        sin_responsable=Count("pk", filter=(Q(responsable__isnull=True) | Q(responsable="")) & pendiente),
        actividades_inconsistentes=Count("pk", filter=(
            Q(estado="finalizado", porcentaje_avance__lt=100)
            | (~Q(estado="finalizado") & Q(porcentaje_avance__gte=100))
            | Q(porcentaje_avance__lt=0) | Q(porcentaje_avance__gt=100)
        )),
    )
    gastos = Gasto.objects.filter(proyecto=proyecto).exclude(estado="anulado").aggregate(
        gasto=Sum("monto"), gastos_registrados=Count("pk"),
    )
    return {
        "estado": "ok", "proyecto": proyecto.nombre, "proyecto_id": proyecto.pk,
        "estado_proyecto": proyecto.get_estado_display(), "codigo_estado": proyecto.estado,
        "ubicacion": proyecto.ubicacion, "fecha_inicio": proyecto.fecha_inicio,
        "fecha_fin": proyecto.fecha_fin, "fecha_consulta": hoy,
        **indicadores, "gasto": gastos["gasto"] or 0,
        "gastos_registrados": gastos["gastos_registrados"],
        "materiales_bajo_stock": Material.objects.filter(
            stock_actual__lte=F("stock_minimo"), movimientos__proyecto=proyecto,
        ).distinct().count(),
    }
