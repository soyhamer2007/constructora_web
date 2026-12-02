"""Permisos por intención alineados con la política central del sistema."""
from configuracion.permisos import puede_consultar as puede_consultar_modulo


PERMISOS = {
    # El análisis global verifica además cada módulo antes de consultarlo.
    **dict.fromkeys(("analisis_operativo", "alertas_operativas", "informe_ejecutivo",
                     "conteo_proyectos", "inventario_general"), ("proyectos",)),
    "avance_proyecto": ("avance",),
    "actividades_proyecto": ("avance",),
    "materiales_bajo_stock": ("inventario",),
    "materiales_proyecto": ("inventario",),
    "incidencias_proyecto": ("incidencias",),
    "trabajadores_proyecto": ("trabajadores",),
    "asistencias_proyecto": ("asistencias",),
    **dict.fromkeys((
        "gasto_por_proyecto", "presupuesto_proyecto", "analisis_financiero_proyecto",
        "comparacion_avance_gasto", "comparacion_proyectos", "riesgo_proyecto",
        "evaluacion_general_proyecto", "resumen_proyecto", "alertas_proyecto",
    ), ("finanzas", "avance")),
    "informe_general_proyecto": ("finanzas", "avance", "trabajadores", "asistencias"),
    **dict.fromkeys((
        "proyectos_estado", "estado_proyecto", "ubicacion_proyecto",
        "fecha_inicio_proyecto", "fecha_fin_proyecto",
    ), ("proyectos",)),
}


def puede_consultar(usuario, intencion):
    """Una intención nueva queda denegada hasta definir los módulos que lee."""
    modulos = PERMISOS.get(intencion)
    return bool(modulos) and all(puede_consultar_modulo(usuario, modulo) for modulo in modulos)


def proyectos_autorizados(usuario):
    """El esquema actual concede lectura global por rol, sin ACL por obra."""
    from proyectos.models import Proyecto

    return (Proyecto.objects.all() if puede_consultar_modulo(usuario, "proyectos")
            else Proyecto.objects.none())
