"""Exportaciones corporativas de los datos existentes, sin modificar registros."""

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
import math
import re

from django.db.models import Sum
from openpyxl import Workbook
from openpyxl.drawing.image import Image as ImagenExcel
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from asignaciones.models import AsignacionProyecto
from avance_obra.models import ActividadObra, RegistroAvance
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from trabajadores.models import Trabajador

from .fechas import instante_reporte


AZUL = '16324F'
GRIS = 'F0F3F7'
TEXTO = '24364B'
BORDE = 'DCE3EA'
MONEDA = '"S/ "#,##0.00;[Red]-"S/ "#,##0.00'
DECIMAL = '#,##0.00'
PORCENTAJE = '0.00%'
FECHA = 'dd/mm/yyyy'
FILA_CABECERA = 7
PRIMERA_FILA = FILA_CABECERA + 1
# XML 1.0 excluye controles, sustitutos aislados y los dos no caracteres BMP.
CARACTERES_XML_INVALIDOS = re.compile(
    r'[\x00-\x08\x0B\x0C\x0E-\x1F\uD800-\uDFFF\uFFFE\uFFFF]'
)
# 16 000 caracteres también caben cuando todos usan dos unidades UTF-16.
TAMANO_FRAGMENTO = 16000


class _Libro:
    """Aplica presentación y trata todo texto como dato literal, nunca fórmula."""

    def __init__(self, proyecto, *, empresa=None, configuracion=None):
        self.libro = Workbook()
        self.libro.remove(self.libro.active)
        self.empresa = empresa
        self.configuracion = configuracion
        self.nombre_empresa = getattr(empresa, 'nombre_comercial', '') or 'IIC INGENIEROS'
        self.encabezado = getattr(configuracion, 'encabezado', '')
        self.pie_pagina = getattr(configuracion, 'pie_pagina', '')
        self.libro.properties.creator = CARACTERES_XML_INVALIDOS.sub('', self.nombre_empresa)
        self.libro.properties.title = 'Reportes de proyectos'
        self.libro.properties.subject = CARACTERES_XML_INVALIDOS.sub(
            '', self.encabezado or 'Sistema inteligente de gestión de construcción',
        )
        self.proyecto = proyecto
        self.generado = instante_reporte()
        self.textos_extensos = []
        self.logo = self._logo()

    def _logo(self):
        if self.configuracion is not None and not self.configuracion.mostrar_logo:
            return None
        archivo = getattr(self.empresa, 'logo', None)
        if not archivo:
            return None
        try:
            with archivo.open('rb') as fuente:
                contenido = fuente.read(8 * 1024 * 1024 + 1)
            if len(contenido) <= 8 * 1024 * 1024:
                # Valida el contenido antes de incorporarlo a cada hoja.
                ImagenExcel(BytesIO(contenido))
                return contenido
        except (OSError, ValueError):
            return None
        return None

    @staticmethod
    def _texto_impresion(texto):
        # Excel interpreta &P, &N y otros códigos en encabezados. Los textos
        # configurables deben conservarse como texto literal también al imprimir.
        return CARACTERES_XML_INVALIDOS.sub('', texto)[:240].replace('&', '&&')

    def escribir(self, hoja, fila, columna, valor, formato=None):
        celda = hoja.cell(row=fila, column=columna)
        if isinstance(valor, str):
            valor = CARACTERES_XML_INVALIDOS.sub('', valor)
            if len(valor) > TAMANO_FRAGMENTO:
                original = valor
                self.textos_extensos.append((hoja.title, celda.coordinate, original))
                valor = (
                    original[:1000]
                    + '\n[Contenido completo conservado en la hoja Textos extensos; '
                    + f'celda {hoja.title}!{celda.coordinate}.]'
                )
            celda.value = valor
            # openpyxl infiere fórmulas a partir de '=' y errores de Excel como
            # '#REF!'. Fijar el tipo evita ambas interpretaciones sin alterar
            # el contenido, los ceros iniciales de DNI ni teléfonos con '+'.
            celda.data_type = 's'
        else:
            celda.value = valor
        if formato:
            celda.number_format = formato
        elif isinstance(valor, (date, datetime)):
            celda.number_format = FECHA
        celda.font = Font(name='Calibri', size=10, color=TEXTO)
        celda.alignment = Alignment(vertical='top', wrap_text=True)
        return celda

    def hoja(self, nombre, titulo, columnas, anchos, nota=''):
        hoja = self.libro.create_sheet(nombre)
        total_columnas = len(columnas)
        hoja.sheet_view.showGridLines = False
        hoja.sheet_properties.pageSetUpPr.fitToPage = True
        hoja.sheet_properties.outlinePr.summaryRight = False
        hoja.freeze_panes = f'A{PRIMERA_FILA}'
        hoja.print_options.horizontalCentered = True
        hoja.page_setup.orientation = 'landscape'
        hoja.page_setup.paperSize = hoja.PAPERSIZE_A3 if total_columnas > 10 else hoja.PAPERSIZE_A4
        hoja.page_setup.fitToWidth = 1
        hoja.page_setup.fitToHeight = 0
        hoja.page_margins = PageMargins(left=0.3, right=0.3, top=0.6, bottom=0.6)
        hoja.print_title_rows = f'1:{FILA_CABECERA}'
        hoja.oddHeader.center.text = self._texto_impresion(
            f'{self.nombre_empresa} | {self.encabezado or "Reportes"}',
        )
        hoja.oddHeader.center.size = 9
        hoja.oddHeader.center.font = 'Calibri,Bold'
        hoja.oddFooter.left.text = self._texto_impresion(
            self.pie_pagina or 'Generado por el sistema de gestión de proyectos',
        )
        hoja.oddFooter.left.size = 8
        hoja.oddFooter.right.text = 'Página &P de &N'
        hoja.oddFooter.right.size = 8

        alcance = f'Proyecto: {self.proyecto.nombre}' if self.proyecto else 'Alcance: todos los proyectos / registro general'
        identidad = [self.encabezado or 'Sistema inteligente de gestión integral de proyectos de construcción']
        for campo, etiqueta in (('razon_social', 'Razón social'), ('ruc', 'RUC'),
                                ('direccion', 'Dirección'), ('telefono', 'Teléfono'),
                                ('correo', 'Correo')):
            valor = getattr(self.empresa, campo, '')
            if valor:
                identidad.append(f'{etiqueta}: {valor}')
        textos = (
            self.nombre_empresa, titulo,
            '\n'.join(identidad),
            alcance,
            f'Generado: {self.generado:%d/%m/%Y %H:%M} (hora de Lima, UTC-05:00)',
            nota,
        )
        incluir_logo = bool(self.logo and total_columnas >= 4)
        for fila, valor in enumerate(textos, start=1):
            ultima_columna = total_columnas - 2 if incluir_logo and fila <= 2 else total_columnas
            hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=ultima_columna)
            celda = self.escribir(hoja, fila, 1, valor)
            if fila <= 2:
                celda.fill = PatternFill('solid', fgColor=AZUL)
                celda.font = Font(name='Calibri', size=19 if fila == 1 else 14, bold=True, color='FFFFFF')
            elif fila == 6:
                celda.font = Font(name='Calibri', size=9, italic=True, color='526779')
            hoja.row_dimensions[fila].height = 30 if fila <= 2 else (29 if fila == 6 else 22)
            if fila == 3 and len(identidad) > 1:
                hoja.row_dimensions[fila].height = 14 * len(identidad) + 8
        if incluir_logo:
            imagen = ImagenExcel(BytesIO(self.logo))
            proporcion = min(120 / imagen.width, 72 / imagen.height)
            imagen.width *= proporcion
            imagen.height *= proporcion
            hoja.add_image(imagen, f'{get_column_letter(total_columnas - 1)}1')
        for columna, (nombre_columna, ancho) in enumerate(zip(columnas, anchos), start=1):
            celda = self.escribir(hoja, FILA_CABECERA, columna, nombre_columna)
            celda.font = Font(name='Calibri', size=10, bold=True, color='FFFFFF')
            celda.fill = PatternFill('solid', fgColor=AZUL)
            celda.alignment = Alignment(vertical='center', wrap_text=True)
            hoja.column_dimensions[get_column_letter(columna)].width = ancho
        hoja.row_dimensions[FILA_CABECERA].height = 32
        return hoja

    def filas(self, hoja, datos, formatos=None):
        formatos = formatos or {}
        ultima = FILA_CABECERA
        for fila, valores in enumerate(datos, start=PRIMERA_FILA):
            ultima = fila
            lineas = 1
            for columna, valor in enumerate(valores, start=1):
                celda = self.escribir(hoja, fila, columna, valor, formatos.get(columna))
                celda.border = Border(bottom=Side(style='hair', color=BORDE))
                if fila % 2 == 0:
                    celda.fill = PatternFill('solid', fgColor=GRIS)
                if isinstance(celda.value, str):
                    ancho = hoja.column_dimensions[get_column_letter(columna)].width
                    lineas = max(lineas, sum(max(1, math.ceil(len(linea) / max(ancho - 2, 1))) for linea in celda.value.split('\n')))
            hoja.row_dimensions[fila].height = min(110, max(26, lineas * 14 + 8))
        ultima_columna = get_column_letter(hoja.max_column)
        hoja.auto_filter.ref = f'A{FILA_CABECERA}:{ultima_columna}{ultima}'
        if ultima == FILA_CABECERA:
            hoja.merge_cells(start_row=PRIMERA_FILA, start_column=1, end_row=PRIMERA_FILA, end_column=hoja.max_column)
            self.escribir(hoja, PRIMERA_FILA, 1, 'Sin registros para el alcance seleccionado.')
            hoja.row_dimensions[PRIMERA_FILA].height = 28
        return ultima

    def total(self, hoja, fila, columna, valor, etiqueta='TOTAL', formato=MONEDA):
        self.escribir(hoja, fila, 1, etiqueta)
        self.escribir(hoja, fila, columna, valor, formato)
        for celda in hoja[fila]:
            celda.fill = PatternFill('solid', fgColor=AZUL)
            celda.font = Font(name='Calibri', size=11, bold=True, color='FFFFFF')
        hoja.row_dimensions[fila].height = 28

    def guardar(self):
        if self.textos_extensos:
            hoja = self.hoja(
                'Textos extensos', 'Contenido íntegro de textos extensos',
                ['Hoja de origen', 'Celda', 'Parte', 'Contenido'], [26, 16, 12, 110],
                'Para reconstruir cada texto, concatenar sus partes en orden, sin añadir separadores.',
            )
            fragmentos = (
                (nombre, coordenada, parte + 1, texto[inicio:inicio + TAMANO_FRAGMENTO])
                for nombre, coordenada, texto in self.textos_extensos
                for parte, inicio in enumerate(range(0, len(texto), TAMANO_FRAGMENTO))
            )
            self.filas(hoja, fragmentos)
        for hoja in self.libro:
            hoja.print_area = f'A1:{get_column_letter(hoja.max_column)}{hoja.max_row}'
        salida = BytesIO()
        self.libro.save(salida)
        salida.seek(0)
        return salida


def _gastos(libro, proyecto):
    gastos = Gasto.objects.filter(estado__in=('registrado', 'pagado')).select_related('proyecto').order_by('fecha', 'pk')
    if proyecto is not None:
        gastos = gastos.filter(proyecto=proyecto)
    totales = {}
    detalle = []
    total = Decimal('0.00')
    for gasto in gastos.iterator():
        total += gasto.monto
        categoria = gasto.get_categoria_display()
        importe, cantidad = totales.get(categoria, (Decimal('0.00'), 0))
        totales[categoria] = (importe + gasto.monto, cantidad + 1)
        detalle.append((
            gasto.pk, gasto.proyecto.nombre, gasto.fecha, categoria,
            gasto.descripcion, gasto.proveedor, gasto.comprobante,
            gasto.get_estado_display(), gasto.monto, gasto.observaciones,
        ))
    hoja = libro.hoja(
        'Gastos', 'Gastos del proyecto',
        ['ID', 'Proyecto', 'Fecha', 'Categoría', 'Descripción', 'Proveedor', 'Comprobante', 'Estado', 'Monto (S/)', 'Observaciones'],
        [10, 30, 14, 25, 45, 30, 22, 18, 22, 48],
        'Incluye gastos registrados y pagados. Los gastos anulados se excluyen del detalle y de los totales.',
    )
    ultima = libro.filas(hoja, detalle, {9: MONEDA})
    libro.total(hoja, max(ultima, PRIMERA_FILA) + 2, 9, total)
    resumen = libro.hoja(
        'Resumen por categoría', 'Distribución financiera por categoría',
        ['Categoría', 'Gastos registrados', 'Monto (S/)', 'Participación'], [35, 25, 25, 25],
        'La participación se calcula sobre el total de gastos no anulados del alcance seleccionado.',
    )
    ultima = libro.filas(resumen, (
        (categoria, cantidad, importe, importe / total if total else Decimal('0'))
        for categoria, (importe, cantidad) in sorted(totales.items(), key=lambda item: (-item[1][0], item[0]))
    ), {3: MONEDA, 4: PORCENTAJE})
    libro.total(resumen, max(ultima, PRIMERA_FILA) + 2, 3, total)


def _materiales(libro, proyecto):
    salidas = MovimientoMaterial.objects.filter(tipo='salida')
    materiales = Material.objects.order_by('nombre', 'pk')
    if proyecto is not None:
        salidas = salidas.filter(proyecto=proyecto)
        materiales = materiales.filter(pk__in=salidas.values('material_id'))
    cantidades = dict(salidas.values('material_id').annotate(total=Sum('cantidad')).values_list('material_id', 'total'))
    hoja = libro.hoja(
        'Materiales', 'Inventario y utilización de materiales',
        ['ID', 'Material', 'Descripción', 'Unidad', 'Stock actual (global)', 'Stock mínimo (global)', 'Estado de inventario', 'Reposición hasta mínimo', 'Estado del material', 'Cantidad utilizada'],
        [10, 34, 46, 18, 22, 22, 24, 24, 22, 23],
        'El stock corresponde al almacén global. La utilización suma salidas del alcance seleccionado; no representa stock por proyecto.',
    )
    libro.filas(hoja, (
        (
            material.pk, material.nombre, material.descripcion, material.unidad_medida,
            material.stock_actual, material.stock_minimo,
            ('Sin stock' if material.stock_actual <= 0 else
             'Stock bajo' if material.stock_actual < material.stock_minimo else
             'En stock mínimo' if material.stock_actual == material.stock_minimo else 'Disponible'),
            max(material.stock_minimo - material.stock_actual, Decimal('0.00')),
            material.get_estado_display(), cantidades.get(material.pk, Decimal('0.00')),
        ) for material in materiales.iterator()
    ), {5: DECIMAL, 6: DECIMAL, 8: DECIMAL, 10: DECIMAL})
    for fila in range(PRIMERA_FILA, hoja.max_row + 1):
        estado = hoja.cell(fila, 7)
        if estado.value in {'Sin stock', 'Stock bajo', 'En stock mínimo'}:
            estado.fill = PatternFill('solid', fgColor='FDE8E8')
            estado.font = Font(name='Calibri', bold=True, color='9C2626', size=10)
    movimientos = libro.hoja(
        'Salidas de materiales', 'Detalle de materiales utilizados',
        ['ID', 'Fecha', 'Proyecto', 'Material', 'Unidad', 'Cantidad', 'Observaciones'],
        [10, 14, 34, 36, 18, 20, 65],
        'Solo movimientos de salida. No se suman unidades de medida diferentes.',
    )
    libro.filas(movimientos, (
        (
            salida.pk, salida.fecha, salida.proyecto.nombre if salida.proyecto else 'Sin proyecto',
            salida.material.nombre, salida.material.unidad_medida, salida.cantidad, salida.observaciones,
        ) for salida in salidas.select_related('material', 'proyecto').order_by('fecha', 'pk').iterator()
    ), {6: DECIMAL})


def _trabajadores(libro, proyecto):
    asignaciones = AsignacionProyecto.objects.vigentes(fecha=libro.generado.date())
    trabajadores = Trabajador.objects.order_by('apellidos', 'nombres', 'pk')
    if proyecto is not None:
        asignaciones = asignaciones.filter(proyecto=proyecto)
        trabajadores = trabajadores.filter(pk__in=asignaciones.values('trabajador_id'))
    hoja = libro.hoja(
        'Trabajadores', 'Directorio de trabajadores',
        ['ID', 'DNI', 'Nombres', 'Apellidos', 'Cargo', 'Tipo', 'Estado', 'Teléfono', 'Correo'],
        [10, 16, 29, 29, 30, 22, 18, 23, 40],
        'Personal con asignación vigente en el proyecto.' if proyecto is not None else 'Registro general, incluido personal sin asignación. Las asignaciones vigentes se detallan en una hoja independiente.',
    )
    libro.filas(hoja, (
        (trabajador.pk, trabajador.dni, trabajador.nombres, trabajador.apellidos,
         trabajador.cargo, trabajador.get_tipo_trabajador_display(), trabajador.get_estado_display(),
         trabajador.telefono, trabajador.correo)
        for trabajador in trabajadores.iterator()
    ), {2: '@', 8: '@'})
    detalle = libro.hoja(
        'Asignaciones', 'Asignaciones vigentes a proyectos',
        ['ID', 'Proyecto', 'DNI', 'Trabajador', 'Cargo en obra', 'Fecha de inicio', 'Fecha de fin', 'Estado de asignación', 'Estado del trabajador'],
        [10, 35, 16, 40, 30, 19, 19, 24, 24],
        'Asignaciones activas cuya duración incluye la fecha de consulta; respeta el criterio vigente del módulo de asignaciones.',
    )
    libro.filas(detalle, (
        (asignacion.pk, asignacion.proyecto.nombre, asignacion.trabajador.dni,
         str(asignacion.trabajador), asignacion.cargo_en_obra, asignacion.fecha_inicio,
         asignacion.fecha_fin, asignacion.get_estado_display(), asignacion.trabajador.get_estado_display())
        for asignacion in asignaciones.select_related('trabajador', 'proyecto').order_by('proyecto__nombre', 'trabajador__apellidos', 'pk').iterator()
    ), {3: '@'})


def _avances(libro, proyecto):
    actividades = ActividadObra.objects.select_related('proyecto').order_by('proyecto__nombre', 'fecha_inicio', 'pk')
    historial = RegistroAvance.objects.select_related('actividad__proyecto').order_by('actividad_id', 'fecha', 'pk')
    if proyecto is not None:
        actividades = actividades.filter(proyecto=proyecto)
        historial = historial.filter(actividad__proyecto=proyecto)
    hoja = libro.hoja(
        'Avances', 'Seguimiento de avance de obra',
        ['ID', 'Proyecto', 'Actividad', 'Descripción', 'Inicio', 'Fin programado', 'Avance', 'Estado', 'Responsable', 'Observaciones'],
        [10, 32, 34, 48, 15, 18, 17, 20, 30, 48],
        'El porcentaje refleja el avance registrado de cada actividad. El historial conserva todos sus registros originales.',
    )
    ultima = libro.filas(hoja, (
        (actividad.pk, actividad.proyecto.nombre, actividad.nombre, actividad.descripcion,
         actividad.fecha_inicio, actividad.fecha_fin_programada, actividad.porcentaje_avance / Decimal('100'),
         actividad.get_estado_display(), actividad.responsable, actividad.observaciones)
        for actividad in actividades.iterator()
    ), {7: PORCENTAJE})
    if ultima >= PRIMERA_FILA:
        hoja.conditional_formatting.add(
            f'G{PRIMERA_FILA}:G{ultima}',
            DataBarRule(start_type='num', start_value=0, end_type='num', end_value=1, color='648AAE', showValue=True),
        )
    detalle = libro.hoja(
        'Historial', 'Historial de actualizaciones de avance',
        ['ID', 'Proyecto', 'ID de actividad', 'Actividad', 'Fecha', 'Avance anterior', 'Avance nuevo', 'Comentario'],
        [10, 34, 18, 38, 16, 20, 20, 60],
        'Registros históricos completos del alcance seleccionado; no se reemplazan por el último avance.',
    )
    libro.filas(detalle, (
        (registro.pk, registro.actividad.proyecto.nombre, registro.actividad_id,
         registro.actividad.nombre, registro.fecha,
         registro.porcentaje_anterior / Decimal('100'), registro.porcentaje_nuevo / Decimal('100'), registro.comentario)
        for registro in historial.iterator()
    ), {6: PORCENTAJE, 7: PORCENTAJE})


def generar_excel(tipo, proyecto=None, *, empresa=None, configuracion=None):
    """Devuelve un XLSX en memoria, situado al inicio, global o de un proyecto.

    ``tipo`` admite gastos, materiales, trabajadores y avances. La autorización
    se valida en las vistas antes de invocar este servicio de solo lectura.
    """
    generadores = {
        'gastos': _gastos,
        'materiales': _materiales,
        'trabajadores': _trabajadores,
        'avances': _avances,
    }
    if tipo not in generadores:
        raise ValueError('Tipo de exportación Excel no válido.')
    libro = _Libro(proyecto, empresa=empresa, configuracion=configuracion)
    generadores[tipo](libro, proyecto)
    return libro.guardar()
