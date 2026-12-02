"""Catálogo visual; cada descarga comprueba sus permisos en el servidor."""
REPORTES_PDF = (
    {'tipo': 'general', 'titulo': 'Reporte general', 'icono': 'file-earmark-richtext',
     'descripcion': 'Una visión completa de la obra: avances, gastos, recursos y recomendaciones del análisis inteligente.'},
    {'tipo': 'financiero', 'titulo': 'Reporte financiero', 'icono': 'pie-chart',
     'descripcion': 'Gastos por categoría, distribución gráfica y detalle de movimientos para revisar las finanzas del proyecto.'},
    {'tipo': 'avance', 'titulo': 'Reporte de avance', 'icono': 'bar-chart-steps',
     'descripcion': 'Actividades, responsables, fechas y progreso de ejecución para dar seguimiento al trabajo en obra.'},
    {'tipo': 'materiales', 'titulo': 'Reporte de materiales', 'icono': 'boxes',
     'descripcion': 'Existencias, niveles mínimos y necesidades de reposición. Con una obra seleccionada, incluye sus materiales utilizados.'},
)
EXPORTACIONES_EXCEL = (
    {'tipo': 'gastos', 'titulo': 'Gastos', 'icono': 'wallet2', 'descripcion': 'Detalle y resumen por categoría.'},
    {'tipo': 'materiales', 'titulo': 'Materiales', 'icono': 'box-seam', 'descripcion': 'Inventario y movimientos de salida.'},
    {'tipo': 'trabajadores', 'titulo': 'Trabajadores', 'icono': 'people', 'descripcion': 'Personal y asignaciones vigentes.'},
    {'tipo': 'avances', 'titulo': 'Avances', 'icono': 'graph-up-arrow', 'descripcion': 'Actividades e historial de progreso.'},
)
