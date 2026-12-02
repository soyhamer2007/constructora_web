"""Datos de reportes, consultados por identidad del proyecto y sin mutaciones.

El inventario representa existencias globales. La cantidad utilizada en una obra
se obtiene exclusivamente de sus movimientos de salida. Los importes excluyen
gastos anulados, siguiendo el criterio del dashboard.
"""

from decimal import Decimal

from django.db.models import Q, Sum

from asignaciones.models import AsignacionProyecto
from asistencias.models import Asistencia
from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material

from .inteligencia import obtener_analisis_inteligente
from .fechas import instante_reporte


CERO = Decimal("0")
CIEN = Decimal("100")


def _materiales_reporte(proyecto=None):
    """Agrupa salidas sin confundir inventario global con stock de una obra."""
    filtro = Q(movimientos__tipo="salida")
    if proyecto is not None:
        filtro &= Q(movimientos__proyecto_id=proyecto.pk)

    materiales = Material.objects.annotate(
        cantidad_utilizada=Sum("movimientos__cantidad", filter=filtro),
    ).order_by("nombre", "pk")
    if proyecto is not None:
        materiales = materiales.filter(cantidad_utilizada__isnull=False)

    filas = []
    for material in materiales:
        critico = material.stock_actual <= material.stock_minimo
        if material.stock_actual <= 0:
            estado_stock = "Sin stock"
        elif material.stock_actual < material.stock_minimo:
            estado_stock = "Stock bajo"
        elif material.stock_actual == material.stock_minimo:
            estado_stock = "En stock mínimo"
        else:
            estado_stock = "Disponible"

        filas.append({
            "material": material,
            "cantidad_utilizada": material.cantidad_utilizada or CERO,
            "critico": critico,
            "reposicion": max(material.stock_minimo - material.stock_actual, CERO),
            "estado_stock": estado_stock,
        })
    return filas


def obtener_datos_materiales(proyecto=None):
    """Retorna inventario global o materiales con salidas en una obra concreta."""
    materiales = _materiales_reporte(proyecto)
    return {
        "proyecto": proyecto,
        "generado_en": instante_reporte(),
        "materiales": materiales,
        "stock_count": len(materiales),
        "criticos_count": sum(fila["critico"] for fila in materiales),
    }


def obtener_datos_proyecto(proyecto):
    """Construye una instantánea de lectura para PDF, Excel y análisis.

    Recibe una instancia persistida de Proyecto. No resuelve proyectos por
    nombre, de modo que proyectos homónimos permanecen completamente aislados.
    Las asignaciones vigentes respetan tanto el estado como sus fechas.
    """
    generado_en = instante_reporte()
    actividades = list(ActividadObra.objects.filter(
        proyecto_id=proyecto.pk,
    ).order_by("fecha_inicio", "pk"))
    gastos = list(Gasto.objects.filter(
        proyecto_id=proyecto.pk,
        estado__in=("registrado", "pagado"),
    ).order_by("fecha", "pk"))
    total_gastos = sum((gasto.monto for gasto in gastos), CERO)
    avance = (
        sum((actividad.porcentaje_avance for actividad in actividades), CERO)
        / Decimal(len(actividades))
        if actividades else CERO
    )

    montos = {}
    for gasto in gastos:
        nombre = gasto.get_categoria_display()
        montos[nombre] = montos.get(nombre, CERO) + gasto.monto
    categorias = [
        {
            "nombre": nombre,
            "monto": monto,
            "porcentaje": (
                (monto * CIEN / total_gastos).quantize(Decimal("0.01"))
                if total_gastos > 0 else CERO
            ),
        }
        for nombre, monto in sorted(montos.items(), key=lambda fila: (-fila[1], fila[0]))
    ]

    asignaciones = list(AsignacionProyecto.objects.vigentes(
        fecha=generado_en.date(),
    ).filter(proyecto_id=proyecto.pk).select_related("trabajador").order_by(
        "trabajador__apellidos", "trabajador__nombres", "pk",
    ))
    datos = {
        "proyecto": proyecto,
        "generado_en": generado_en,
        "actividades": actividades,
        "avance": avance,
        "gastos": gastos,
        "total_gastos": total_gastos,
        "categorias": categorias,
        "asignaciones": asignaciones,
        "trabajadores_count": len({fila.trabajador_id for fila in asignaciones}),
        "asistencias_count": Asistencia.objects.filter(proyecto_id=proyecto.pk).count(),
        "materiales": _materiales_reporte(proyecto),
    }
    datos.update(obtener_analisis_inteligente(datos))
    return datos
