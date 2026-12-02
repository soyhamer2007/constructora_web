"""Consultas compuestas del chat; todos los datos son fixtures aislados."""
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from avance_obra.models import ActividadObra
from asignaciones.models import AsignacionProyecto
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from proyectos.models import Proyecto
from trabajadores.models import Trabajador
from usuarios.testing import crear_perfil_aprobado, crear_superusuario_prueba
from asistente_ia.servicios.analisis_operativo import analizar_operacion


CONSULTA_A = (
    'Actúa como un asistente inteligente especializado en supervisión y control de obras de construcción. '
    'Analiza los datos registrados en IIC INGENIEROS e identifica las principales alertas que requieren atención. '
    'Considera actividades atrasadas o que no cumplen sus fechas programadas, proyectos con bajo porcentaje de avance, '
    'gastos que requieren supervisión, materiales con existencias iguales o inferiores al stock mínimo y problemas '
    'relacionados con la asignación de trabajadores. Para cada alerta indica el proyecto involucrado, el problema '
    'identificado, su nivel de prioridad y una recomendación de solución. No inventes incidencias ni información que no esté registrada.'
)
CONSULTA_B = (
    'Analiza la información actual registrada en el sistema IIC INGENIEROS. Indícame cuántos proyectos existen, '
    'cuáles están en ejecución, cuáles están finalizados y cuáles están en planificación. También identifica las '
    'actividades registradas, sus porcentajes de avance, los gastos acumulados y el estado actual de los materiales. '
    'Utiliza exclusivamente la información disponible en la base de datos y no inventes ningún dato.'
)
CONSULTA_C = (
    'Analiza el estado general de IIC INGENIEROS y presenta un informe ejecutivo que contenga dos apartados: '
    'identificación de alertas prioritarias y evaluación de los proyectos mediante niveles de riesgo. Incluye los '
    'problemas detectados, los datos que justifican cada resultado y las recomendaciones de mejora. Utiliza información '
    'real de los módulos del sistema, no inventes datos y diferencia las lecturas simuladas del módulo IoT de los registros operativos.'
)


class AuditoriaOperativaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        hoy = timezone.localdate()
        cls.usuario = crear_superusuario_prueba(username='auditoria_operativa')
        cls.proyecto = Proyecto.objects.create(nombre='Edificio Ensayo', ubicacion='Lima', estado='ejecucion',
            fecha_inicio=hoy-timedelta(days=60), fecha_fin=hoy+timedelta(days=30), presupuesto_aprobado=100)
        Proyecto.objects.create(nombre='Obra Terminada', ubicacion='Lima', estado='finalizado', fecha_inicio=hoy-timedelta(days=60))
        Proyecto.objects.create(nombre='Obra Planificada', ubicacion='Lima', estado='planificacion', fecha_inicio=hoy)
        ActividadObra.objects.create(proyecto=cls.proyecto, nombre='Estructura vencida', estado='en_proceso',
            fecha_inicio=hoy-timedelta(days=30), fecha_fin_programada=hoy-timedelta(days=1), porcentaje_avance=40)
        Gasto.objects.create(proyecto=cls.proyecto, descripcion='Compra de prueba', categoria='materiales',
            monto=Decimal('150.00'), fecha=hoy, estado='registrado')
        Gasto.objects.create(proyecto=cls.proyecto, descripcion='Anulado', categoria='otros',
            monto=Decimal('999.00'), fecha=hoy, estado='anulado')
        material = Material.objects.create(nombre='Cemento de prueba', unidad_medida='bolsa', stock_actual=2, stock_minimo=3)
        MovimientoMaterial.objects.create(proyecto=cls.proyecto, material=material, tipo='salida', cantidad=1, fecha=hoy)

    def setUp(self):
        self.client.force_login(self.usuario)

    def preguntar(self, pregunta):
        respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': pregunta}),
                                    content_type='application/json')
        self.assertEqual(respuesta.status_code, 200)
        texto = respuesta.json()['respuesta']
        self.assertNotIn('es una empresa dedicada al desarrollo', texto.lower())
        return texto

    def test_consulta_a_alertas_con_evidencia(self):
        texto = self.preguntar(CONSULTA_A)
        self.assertIn('Estructura vencida', texto)
        self.assertIn('Cemento de prueba', texto)

    def test_consulta_b_estado_general_con_datos(self):
        texto = self.preguntar(CONSULTA_B)
        self.assertIn('Edificio Ensayo', texto)
        self.assertIn('150.00', texto)

    def test_consulta_c_informe_y_riesgo(self):
        texto = self.preguntar(CONSULTA_C)
        self.assertIn('Edificio Ensayo', texto)
        self.assertIn('alerta', texto.lower())
        self.assertIn('riesgo', texto.lower())

    def test_descripcion_empresarial_legitima(self):
        respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': '¿A qué se dedica IIC INGENIEROS?'}),
                                    content_type='application/json')
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('empresa dedicada', respuesta.json()['respuesta'])

    def test_datos_reales_de_las_fixtures_no_incluyen_gasto_anulado(self):
        texto = self.preguntar(CONSULTA_B)
        self.assertIn('150.00', texto)
        self.assertNotIn('999.00', texto)
        self.assertIn('40.00%', texto)
        self.assertIn('Finalizado: 1', texto)
        self.assertIn('En planificación: 1', texto)

    def test_consultas_simples_y_dictado_transcrito(self):
        texto = self.preguntar('Oye asistente, dime cuántos proyectos tenemos por favor')
        self.assertIn('Proyectos visibles: 3', texto)
        texto = self.preguntar('¿Cuál es el avance de las obras?')
        self.assertIn('Edificio Ensayo', texto)
        self.assertIn('40.00%', texto)
        self.assertIn('150.00', self.preguntar('¿Cuánto se ha gastado en general?'))
        texto = self.preguntar('¿Cuántos proyectos están en ejecución?')
        self.assertIn('Proyectos visibles: 1', texto)
        self.assertIn('Estados solicitados: En ejecución', texto)
        self.assertIn('Informe ejecutivo', self.preguntar('Prepara un informe ejecutivo'))
        self.assertIn('Alertas detectadas', self.preguntar('Analiza las principales alertas'))

    def test_actividades_pendientes_no_incluyen_las_en_proceso(self):
        hoy = timezone.localdate()
        ActividadObra.objects.create(proyecto=self.proyecto, nombre='Tarea pendiente', estado='pendiente',
            fecha_inicio=hoy, fecha_fin_programada=hoy + timedelta(days=2), porcentaje_avance=0)
        texto = self.preguntar('¿Qué actividades están pendientes?')
        self.assertIn('Tarea pendiente', texto)
        self.assertNotIn('Estructura vencida', texto)
        self.assertIn('Actividades pendientes: 1', texto)

    def test_stock_bajo_no_incluye_material_suficiente(self):
        Material.objects.create(nombre='Bloque suficiente', unidad_medida='unidad', stock_actual=10, stock_minimo=2)
        texto = self.preguntar('¿Qué materiales tienen stock bajo?')
        self.assertIn('Cemento de prueba', texto)
        self.assertNotIn('Bloque suficiente', texto)
        self.assertIn('almacén general', texto)

    def test_alerta_indica_si_existen_mas_proyectos_asociados(self):
        hoy = timezone.localdate()
        material = Material.objects.get(nombre='Cemento de prueba')
        for numero in range(4):
            proyecto = Proyecto.objects.create(nombre=f'Obra asociada {numero}', ubicacion='Lima',
                estado='ejecucion', fecha_inicio=hoy)
            MovimientoMaterial.objects.create(proyecto=proyecto, material=material, tipo='salida', cantidad=1, fecha=hoy)
        respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': CONSULTA_A}), content_type='application/json').json()
        alerta = next(a for a in respuesta['alertas'] if a['categoria'] == 'stock_minimo')
        self.assertIn('y otros proyectos visibles', alerta['proyecto'])
        self.assertNotIn('sin movimiento', alerta['proyecto'])

    def test_el_modelo_no_distingue_minimo_ausente_de_cero(self):
        campo = Material._meta.get_field('stock_minimo')
        self.assertFalse(campo.null)
        self.assertEqual(campo.default, 0)
        self.assertIn('no distingue un mínimo no definido', self.preguntar(CONSULTA_C))

    def test_sin_proyectos_ni_datos_no_inventa_alertas(self):
        resultado = analizar_operacion(usuario=self.usuario, proyectos=Proyecto.objects.none(),
            plan={'intencion': 'informe_ejecutivo', 'dominios': {'proyectos', 'actividades', 'finanzas', 'inventario', 'personal'}},
            alcance_proyecto=True)
        self.assertIn('No hay proyectos visibles', resultado['respuesta'])
        self.assertIn('No se identificaron alertas', resultado['respuesta'])
        self.assertIn('No hay actividades registradas', resultado['respuesta'])
        self.assertEqual(resultado['alertas'], [])

    def test_sin_actividades_ni_presupuesto_no_se_inventa_riesgo_o_sobrecosto(self):
        proyecto_sin_presupuesto = Proyecto.objects.get(nombre='Obra Planificada')
        Gasto.objects.create(proyecto=proyecto_sin_presupuesto, descripcion='Sin presupuesto comparable',
            categoria='otros', monto=500, fecha=timezone.localdate(), estado='registrado')
        respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': CONSULTA_C}), content_type='application/json').json()
        texto = respuesta['respuesta']
        self.assertIn('Obra Planificada: riesgo No evaluable', texto)
        self.assertIn('Presupuesto no registrado', texto)
        self.assertFalse(any(a['proyecto'] == 'Obra Planificada' and a['categoria'] == 'presupuesto_superado'
                             for a in respuesta['alertas']))

    def test_retraso_exige_fecha_vencida_y_actividad_incompleta(self):
        hoy = timezone.localdate()
        for nombre, estado, fin, avance in (
            ('Terminada a tiempo', 'finalizado', hoy-timedelta(days=3), 100),
            ('Actividad suspendida', 'suspendida', hoy-timedelta(days=3), 40),
            ('Actividad futura', 'pendiente', hoy+timedelta(days=3), 10),
        ):
            ActividadObra.objects.create(proyecto=self.proyecto, nombre=nombre, estado=estado,
                fecha_inicio=hoy-timedelta(days=10), fecha_fin_programada=fin, porcentaje_avance=avance)
        respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': CONSULTA_A}), content_type='application/json').json()
        vencidas = [a['descripcion'] for a in respuesta['alertas'] if a['categoria'] == 'actividad_vencida']
        self.assertEqual(len(vencidas), 1)
        self.assertIn('Estructura vencida', vencidas[0])

    def test_consultas_compuestas_no_invocan_proveedor_generativo(self):
        with patch('asistente_ia.servicios.gestor_conversacion.interpretar_intencion') as proveedor:
            with patch('asistente_ia.servicios.gestor_conversacion.responder_pregunta_abierta') as charla:
                for consulta in (CONSULTA_A, CONSULTA_B, CONSULTA_C):
                    self.preguntar(consulta)
        proveedor.assert_not_called()
        charla.assert_not_called()

    def test_fechas_nulas_y_nombre_nuevo_con_ano(self):
        hoy = timezone.localdate()
        Proyecto.objects.create(nombre='Obra Nueva 2026', ubicacion='Lima', estado='planificacion', fecha_inicio=hoy)
        texto = self.preguntar('Prepara un informe ejecutivo del proyecto Obra Nueva 2026')
        self.assertIn('Obra Nueva 2026', texto)
        self.assertIn('No evaluable', texto)
        self.assertNotIn('Edificio Ensayo', texto)

    def test_periodo_no_admitido_no_da_acumulados_como_si_fueran_del_periodo(self):
        for periodo in ('en 2025', 'ayer', 'en los últimos 30 días', 'desde 2026-10-01'):
            with self.subTest(periodo=periodo):
                texto = self.preguntar('Prepara un informe ejecutivo de proyectos ' + periodo)
                self.assertIn('no admite filtros por período', texto)
                self.assertNotIn('150.00', texto)

    def test_informe_de_proyectos_en_ejecucion_no_incluye_finalizados(self):
        texto = self.preguntar('Prepara un informe ejecutivo de proyectos en ejecución')
        self.assertIn('Estados solicitados: En ejecución', texto)
        self.assertIn('Edificio Ensayo', texto)
        self.assertNotIn('Obra Terminada', texto)
        self.assertNotIn('Obra Planificada', texto)

    def test_filtro_por_ubicacion_no_mezcla_otras_obras(self):
        hoy = timezone.localdate()
        Proyecto.objects.create(nombre='Proyecto Cusco Privado', ubicacion='Cusco', estado='ejecucion', fecha_inicio=hoy)
        texto = self.preguntar('Prepara un informe ejecutivo de proyectos en Lima')
        self.assertIn('Ubicación solicitada: Lima', texto)
        self.assertIn('Edificio Ensayo', texto)
        self.assertNotIn('Proyecto Cusco Privado', texto)

    def test_catalogo_restringido_no_fuga_proyectos_y_no_se_amplia_por_nombre(self):
        disponibles = Proyecto.objects.filter(pk=self.proyecto.pk)
        with patch('asistente_ia.servicios.asistente.proyectos_autorizados', return_value=disponibles):
            texto = self.preguntar(CONSULTA_B)
            self.assertIn('Edificio Ensayo', texto)
            self.assertNotIn('Obra Terminada', texto)
            texto = self.preguntar('Prepara un informe ejecutivo del proyecto Obra Terminada')
            self.assertIn('No pude identificar', texto)
            self.assertNotIn('Edificio Ensayo', texto)

    def test_distintos_roles_aplican_permiso_por_modulo(self):
        trabajador = Trabajador.objects.create(dni='77123456', nombres='Persona', apellidos='Prueba',
            cargo='Operario', tipo_trabajador='obra')
        AsignacionProyecto.objects.create(trabajador=trabajador, proyecto=self.proyecto, cargo_en_obra='Operario')
        for rol, prohibidos, permitidos in (
            ('supervisor', ('150.00', 'trabajadores distintos asignados'), ('sin permiso para consultar finanzas', 'Estructura vencida')),
            ('gerente', ('trabajadores distintos asignados',), ('150.00', 'sin permiso para consultar ambos módulos')),
            ('rrhh', ('150.00', 'Estructura vencida', 'Cemento de prueba'), ('Trabajadores registrados en el módulo: 1', 'trabajadores distintos asignados: 1', 'Edificio Ensayo: 1 asignaciones', 'sin permiso para consultar finanzas')),
        ):
            with self.subTest(rol=rol):
                usuario = get_user_model().objects.create_user(username='prueba_' + rol)
                crear_perfil_aprobado(usuario=usuario, rol=rol)
                self.client.force_login(usuario)
                texto = self.preguntar(CONSULTA_C)
                for fragmento in prohibidos:
                    self.assertNotIn(fragmento, texto)
                for fragmento in permitidos:
                    self.assertIn(fragmento, texto)

    def test_usuario_sin_permiso_y_sin_sesion(self):
        usuario = get_user_model().objects.create_user(username='sin_perfil')
        self.client.force_login(usuario)
        respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': CONSULTA_A}), content_type='application/json')
        self.assertEqual(respuesta.status_code, 403)
        self.client.logout()
        respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': CONSULTA_A}), content_type='application/json')
        self.assertEqual(respuesta.status_code, 302)

    def test_error_de_base_datos_es_seguro_y_registra_tipo(self):
        with patch('asistente_ia.servicios.gestor_conversacion.analizar_operacion',
                   side_effect=DatabaseError('SQL SECRETO ejemplo')):
            with self.assertLogs('asistente_ia.diagnostico', level='ERROR') as registro:
                respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': CONSULTA_A}), content_type='application/json')
        self.assertEqual(respuesta.status_code, 503)
        self.assertNotIn('SECRETO', respuesta.content.decode())
        self.assertTrue(any('DatabaseError' in linea for linea in registro.output))
        self.assertFalse(any('SECRETO' in linea for linea in registro.output))

    @override_settings(ASISTENTE_PRIORIDADES_ALERTAS={'actividad_vencida': 'alta'})
    def test_prioridad_solo_si_esta_configurada(self):
        respuesta = self.client.post(reverse('chat_ia'), data=json.dumps({'pregunta': CONSULTA_A}), content_type='application/json').json()
        alertas = {a['categoria']: a for a in respuesta['alertas']}
        self.assertEqual(alertas['actividad_vencida']['prioridad'], 'Alta')
        self.assertEqual(alertas['stock_minimo']['prioridad'], 'No configurada')

    def test_resumen_no_confunde_iot_simulado_con_registros_de_obra(self):
        texto = self.preguntar(CONSULTA_C)
        self.assertIn('no se consultó telemetría', texto)
        self.assertIn('pueden ser simuladas', texto)
