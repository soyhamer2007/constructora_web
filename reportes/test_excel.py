"""Comprueba contenido, alcance y seguridad de los archivos XLSX reales."""

from datetime import timedelta
from decimal import Decimal

from django.test import SimpleTestCase, TestCase
from openpyxl import load_workbook

from asignaciones.models import AsignacionProyecto
from avance_obra.models import ActividadObra, RegistroAvance
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from proyectos.models import Proyecto
from trabajadores.models import Trabajador

from .servicios.excel import _Libro, generar_excel
from .servicios.fechas import instante_reporte


def filas_datos(hoja):
    """Los IDs distinguen las filas de detalle de notas y totales."""
    return [fila for fila in hoja.iter_rows(min_row=8, values_only=True) if isinstance(fila[0], int)]


class ExportacionesExcelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hoy = instante_reporte().date()
        cls.proyecto = Proyecto.objects.create(nombre='Obra Lima', ubicacion='Lima', fecha_inicio=cls.hoy)
        cls.otro = Proyecto.objects.create(nombre='Obra Callao', ubicacion='Callao', fecha_inicio=cls.hoy)

    def abrir(self, tipo, proyecto=None):
        salida = generar_excel(tipo, proyecto)
        self.assertEqual(salida.tell(), 0)
        return load_workbook(salida)

    def gasto(self, **cambios):
        return Gasto.objects.create(**{
            'proyecto': self.proyecto, 'categoria': 'materiales',
            'descripcion': 'Compra', 'monto': Decimal('10.10'), 'fecha': self.hoy,
            **cambios,
        })

    def test_gastos_aisla_proyecto_excluye_anulados_y_suma_decimales(self):
        self.gasto()
        self.gasto(monto=Decimal('20.20'), estado='pagado', categoria='mano_obra')
        self.gasto(monto=Decimal('900.00'), estado='anulado')
        self.gasto(proyecto=self.otro, monto=Decimal('500.00'))
        libro = self.abrir('gastos', self.proyecto)
        detalle = filas_datos(libro['Gastos'])
        self.assertEqual(len(detalle), 2)
        self.assertEqual({fila[1] for fila in detalle}, {'Obra Lima'})
        self.assertEqual(libro['Gastos'].cell(libro['Gastos'].max_row, 9).value, 30.3)
        self.assertEqual(libro['Resumen por categoría'].cell(libro['Resumen por categoría'].max_row, 3).value, 30.3)
        self.assertAlmostEqual(sum(libro['Resumen por categoría'].cell(fila, 4).value for fila in (8, 9)), 1)
        self.assertEqual(libro['Gastos']['C8'].value.date(), self.hoy)
        self.assertEqual(libro['Gastos']['I8'].data_type, 'n')
        self.assertEqual(libro['Gastos'].freeze_panes, 'A8')
        self.assertEqual(libro['Gastos'].auto_filter.ref, 'A7:J9')
        self.assertIn('&P', libro['Gastos'].oddFooter.right.text)

    def test_datos_usuario_no_se_interpretan_como_formulas(self):
        self.gasto(
            descripcion='=HYPERLINK("https://example.invalid","abrir")',
            proveedor='+SUM(1,2)', comprobante='@SUM(A1:A2)', observaciones='-10+20',
        )
        self.proyecto.nombre = '=1+1'
        self.proyecto.save(update_fields=['nombre'])
        libro = self.abrir('gastos', self.proyecto)
        for hoja in libro:
            for fila in hoja:
                for celda in fila:
                    self.assertNotEqual(celda.data_type, 'f')
        self.assertEqual(libro['Gastos']['B8'].value, '=1+1')
        self.assertEqual(libro['Gastos']['E8'].data_type, 's')
        self.assertEqual(libro['Gastos']['F8'].value, '+SUM(1,2)')
        self.assertEqual(libro['Gastos']['G8'].value, '@SUM(A1:A2)')
        self.assertEqual(libro['Gastos']['J8'].value, '-10+20')

    def test_materiales_suma_salidas_sin_duplicar_ni_mezclar_proyectos(self):
        material = Material.objects.create(nombre='Cemento', unidad_medida='bolsa', stock_actual=3, stock_minimo=5)
        otro_material = Material.objects.create(nombre='Arena', unidad_medida='m3', stock_actual=100, stock_minimo=10)
        for proyecto, tipo, cantidad in (
            (self.proyecto, 'salida', '2.10'), (self.proyecto, 'salida', '3.20'),
            (self.proyecto, 'entrada', '100'), (self.otro, 'salida', '70'),
        ):
            MovimientoMaterial.objects.create(material=material, proyecto=proyecto, tipo=tipo, cantidad=Decimal(cantidad), fecha=self.hoy)
        MovimientoMaterial.objects.create(material=otro_material, proyecto=self.otro, tipo='salida', cantidad=4, fecha=self.hoy)
        libro = self.abrir('materiales', self.proyecto)
        filas = filas_datos(libro['Materiales'])
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0][1], 'Cemento')
        self.assertEqual(filas[0][4:8], (3, 5, 'Stock bajo', 2))
        self.assertEqual(filas[0][9], 5.3)
        self.assertEqual(len(filas_datos(libro['Salidas de materiales'])), 2)
        self.assertIn('global', libro['Materiales']['E7'].value)
        self.assertEqual(len(filas_datos(self.abrir('materiales')['Materiales'])), 2)

    def test_trabajadores_global_incluye_no_asignados_y_proyecto_solo_vigentes(self):
        obrero = Trabajador.objects.create(dni='00000001', nombres='Ana', apellidos='Pérez', cargo='Oficial', tipo_trabajador='obra', telefono='+51999888777')
        oficina = Trabajador.objects.create(dni='00000002', nombres='Luis', apellidos='Gómez', cargo='Contador')
        futuro = Trabajador.objects.create(dni='00000003', nombres='Pedro', apellidos='Salas', cargo='Oficial', tipo_trabajador='obra')
        pasado = Trabajador.objects.create(dni='00000004', nombres='María', apellidos='Torres', cargo='Oficial', tipo_trabajador='obra')
        AsignacionProyecto.objects.create(trabajador=obrero, proyecto=self.proyecto, cargo_en_obra='Oficial', fecha_inicio=self.hoy)
        AsignacionProyecto.objects.create(trabajador=obrero, proyecto=self.otro, cargo_en_obra='Oficial', fecha_inicio=self.hoy)
        AsignacionProyecto.objects.create(trabajador=futuro, proyecto=self.proyecto, cargo_en_obra='Oficial', fecha_inicio=self.hoy + timedelta(days=1))
        AsignacionProyecto.objects.create(trabajador=pasado, proyecto=self.proyecto, cargo_en_obra='Oficial', fecha_inicio=self.hoy - timedelta(days=5), fecha_fin=self.hoy - timedelta(days=1))
        libro = self.abrir('trabajadores', self.proyecto)
        filas = filas_datos(libro['Trabajadores'])
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0][1], '00000001')
        self.assertEqual(libro['Trabajadores']['B8'].data_type, 's')
        self.assertEqual(filas[0][7], '+51999888777')
        self.assertEqual(len(filas_datos(libro['Asignaciones'])), 1)
        todos = filas_datos(self.abrir('trabajadores')['Trabajadores'])
        self.assertEqual(len(todos), 4)
        self.assertIn(oficina.pk, [fila[0] for fila in todos])

    def test_avances_conserva_todo_historial_del_proyecto_y_tipos_numericos(self):
        actividad = ActividadObra.objects.create(proyecto=self.proyecto, nombre='Cimientos', fecha_inicio=self.hoy, fecha_fin_programada=self.hoy + timedelta(days=8), porcentaje_avance=Decimal('37.50'), estado='en_proceso', responsable='Ana')
        otra = ActividadObra.objects.create(proyecto=self.otro, nombre='Muros', fecha_inicio=self.hoy, fecha_fin_programada=self.hoy)
        RegistroAvance.objects.create(actividad=actividad, porcentaje_anterior=0, porcentaje_nuevo=20, comentario='Primer avance')
        RegistroAvance.objects.create(actividad=actividad, porcentaje_anterior=20, porcentaje_nuevo=Decimal('37.50'), comentario='Segundo avance')
        RegistroAvance.objects.create(actividad=otra, porcentaje_anterior=0, porcentaje_nuevo=90)
        libro = self.abrir('avances', self.proyecto)
        self.assertEqual(len(filas_datos(libro['Avances'])), 1)
        self.assertEqual(libro['Avances']['G8'].value, 0.375)
        self.assertEqual(libro['Avances']['G8'].number_format, '0.00%')
        self.assertEqual(len(libro['Avances'].conditional_formatting), 1)
        registros = filas_datos(libro['Historial'])
        self.assertEqual(len(registros), 2)
        self.assertEqual(registros[0][5:8], (0, 0.2, 'Primer avance'))
        self.assertEqual(registros[1][5:8], (0.2, 0.375, 'Segundo avance'))

    def test_exportaciones_vacias_son_libros_validos(self):
        for tipo in ('gastos', 'materiales', 'trabajadores', 'avances'):
            with self.subTest(tipo=tipo):
                libro = self.abrir(tipo, self.proyecto)
                self.assertEqual(filas_datos(libro.worksheets[0]), [])
                self.assertIn('Sin registros', libro.worksheets[0]['A8'].value)

    def test_textos_largos_se_conservan_integros_por_partes(self):
        texto = '=Inicio ' + ('Descripción íntegra de ejecución. ' * 1800) + ' FIN'
        self.gasto(observaciones=texto)
        libro = self.abrir('gastos', self.proyecto)
        self.assertIn('Textos extensos', libro['Gastos']['J8'].value)
        partes = list(libro['Textos extensos'].iter_rows(min_row=8, values_only=True))
        self.assertTrue(all(fila[:2] == ('Gastos', 'J8') for fila in partes))
        self.assertEqual(''.join(fila[3] for fila in partes), texto)
        self.assertEqual(libro['Textos extensos']['D8'].data_type, 's')

    def test_stock_en_umbral_minimo_se_identifica_sin_inventar_deficit(self):
        Material.objects.create(nombre='En mínimo', unidad_medida='bolsa', stock_actual=5, stock_minimo=5)
        libro = self.abrir('materiales')
        self.assertEqual(libro['Materiales']['G8'].value, 'En stock mínimo')
        self.assertEqual(libro['Materiales']['H8'].value, 0)
        self.assertEqual(libro['Materiales']['G8'].fill.fgColor.rgb, '00FDE8E8')


class SeguridadExcelTests(SimpleTestCase):
    def test_elimina_caracteres_xml_invalidos_y_preserva_texto_literal(self):
        libro = _Libro(None)
        hoja = libro.hoja('Prueba', 'Prueba', ['Texto', 'Otro'], [50, 20])
        libro.filas(hoja, [('=1+1\x00\x01\x0B\ud800\ufffe\uffff\nLínea\t final', '#REF!')])
        hoja = load_workbook(libro.guardar()).active
        self.assertEqual(hoja['A8'].value, '=1+1\nLínea\t final')
        self.assertEqual(hoja['A8'].data_type, 's')
        self.assertEqual(hoja['B8'].value, '#REF!')
        self.assertEqual(hoja['B8'].data_type, 's')

    def test_tipo_desconocido_se_rechaza_antes_de_consultar(self):
        with self.assertRaisesMessage(ValueError, 'Tipo de exportación Excel no válido.'):
            generar_excel('usuarios')
