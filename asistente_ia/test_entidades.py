from datetime import date
import json
from pathlib import Path

from django.test import TestCase

from proyectos.models import Proyecto

from .servicios.entidades import (
    extraer_entidades,
    obtener_lista_proyectos,
    obtener_proyecto_mencionado,
    resolver_proyecto,
)


class ResolverProyectoTests(TestCase):
    def test_banco_generico_no_introduce_entidades_y_minimo_30_ejemplos(self):
        ruta = Path(__file__).resolve().parent / "dataset" / "intenciones.json"
        grupos = json.loads(ruta.read_text(encoding="utf-8"))
        excluidas = {"saludo", "capacidades_asistente", "identidad_asistente", "preguntas_personalidad",
                     "informacion_empresa", "propiedades_disponibles"}
        for grupo in grupos:
            self.assertGreaterEqual(len(set(grupo["preguntas"])), 30, grupo["intencion"])
            if grupo["intencion"] in excluidas:
                continue
            for pregunta in grupo["preguntas"]:
                with self.subTest(pregunta=pregunta), self.assertNumQueries(0):
                    self.assertFalse(resolver_proyecto(pregunta)["mencion_explicita"])

    def crear(self, nombre):
        return Proyecto.objects.create(
            nombre=nombre, ubicacion="Lima", fecha_inicio=date(2026, 1, 1),
        )

    def test_preguntas_genericas_no_eligen_entidades(self):
        for nombre in ("Avance", "Gastos", "Proyecto", "Hotel"):
            self.crear(nombre)
        for texto in (
            "¿Cuál es el avance del proyecto?", "¿Cuánto dinero se gastó?",
            "Necesito saber los gastos del proyecto", "¿Y su presupuesto?",
            "¿Cómo va la obra?", "¿Cuánto lleva gastado?", "", None,
            "¿Y el análisis financiero?", "¿Tiene riesgo de retraso?",
            "Trabajadores asignados al proyecto", "Materiales con bajo stock",
            "Estado del proyecto", "Informe general del proyecto",
            "Evaluación general del proyecto", "Comparación de avance y gasto",
        ):
            with self.subTest(texto=texto), self.assertNumQueries(0):
                self.assertEqual(resolver_proyecto(texto), {
                    "proyecto": None, "candidatos": [], "mencion_explicita": False,
                })

    def test_nombre_completo_tildes_y_fronteras_de_palabra(self):
        self.crear("Hotel")
        esperado = self.crear("Hotel Miraflóres")
        with self.assertNumQueries(2):
            resultado = resolver_proyecto("¿Cuál es el avance de HOTEL MIRAFLORES?")
        self.assertEqual(resultado["proyecto"], esperado)
        self.assertTrue(resultado["mencion_explicita"])
        self.assertIsNone(resolver_proyecto("gastos de hotelería")["proyecto"])
        self.assertIsNone(resolver_proyecto("avance del proyecto Hotel inexistente")["proyecto"])

    def test_nombres_con_vocabulario_de_consulta_conservan_su_identidad(self):
        esperado = self.crear("Progreso Norte")
        self.assertEqual(resolver_proyecto("avance de Progreso Norte")["proyecto"], esperado)

    def test_proyectos_nuevos_se_reconocen_sin_cache_o_entrenamiento(self):
        self.assertIsNone(resolver_proyecto("avance de Puente Vial")["proyecto"])
        esperado = self.crear("Puente Vial")
        self.assertEqual(resolver_proyecto("avance de Puente Vial")["proyecto"], esperado)
        esperado.nombre = "Puente Central"
        esperado.save(update_fields=["nombre"])
        self.assertIsNone(resolver_proyecto("avance de Puente Vial")["proyecto"])
        self.assertEqual(resolver_proyecto("avance de Puente Central")["proyecto"], esperado)

    def test_fuzzy_acepta_error_claro_sin_elegir_nombre_cercano(self):
        esperado = self.crear("Puente Vial")
        self.crear("Hospital Norte")
        self.assertEqual(resolver_proyecto("avance del proyecto Puente Viall")["proyecto"], esperado)

    def test_fuzzy_ambiguo_pide_seleccion(self):
        norte = self.crear("Colegio Norte A")
        sur = self.crear("Colegio Norte B")
        resultado = resolver_proyecto("avance de Colegio Norte C")
        self.assertIsNone(resultado["proyecto"])
        self.assertCountEqual(resultado["candidatos"], [norte.pk, sur.pk])

    def test_numeros_de_etapas_no_son_errores_tipograficos(self):
        self.crear("Puente vial etapa 10001")
        resultado = resolver_proyecto("avance de Puente vial etapa 10002")
        self.assertIsNone(resultado["proyecto"])
        self.assertEqual(resultado["candidatos"], [])
        self.assertTrue(resultado["mencion_explicita"])

    def test_duplicados_no_se_eligen_y_candidatos_son_acotados(self):
        proyectos = [self.crear("Colegio Central") for _ in range(25)]
        resultado = resolver_proyecto("gastos de Colegio Central")
        self.assertIsNone(resultado["proyecto"])
        self.assertEqual(resultado["candidatos"], [p.pk for p in proyectos[:20]])
        self.assertIsNone(obtener_proyecto_mencionado("Colegio Central"))

    def test_queryset_limita_catalogo_y_no_deja_escapar_proyectos(self):
        permitido = self.crear("Hotel Norte")
        self.crear("Hotel Sur")
        catalogo = Proyecto.objects.filter(pk=permitido.pk)
        self.assertEqual(resolver_proyecto("Hotel Norte", catalogo)["proyecto"], permitido)
        resultado = resolver_proyecto("Hotel Sur", catalogo)
        self.assertIsNone(resultado["proyecto"])
        self.assertTrue(resultado["mencion_explicita"])

    def test_mencion_inexistente_no_equivale_a_pregunta_generica(self):
        self.crear("Hotel")
        resultado = resolver_proyecto("gastos del proyecto Aeropuerto del Pacífico")
        self.assertIsNone(resultado["proyecto"])
        self.assertEqual(resultado["candidatos"], [])
        self.assertTrue(resultado["mencion_explicita"])

    def test_catalogo_de_miles_se_recorre_con_consultas_constantes(self):
        Proyecto.objects.bulk_create([
            Proyecto(nombre=f"Obra industrial {i}", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
            for i in range(1200)
        ])
        with self.assertNumQueries(2):
            resultado = resolver_proyecto("avance del proyecto Obra industrial 1199")
        self.assertEqual(resultado["proyecto"].nombre, "Obra industrial 1199")

    def test_apis_historicas_conservan_nombre_y_lista(self):
        proyecto = self.crear("Construcción de un colegio")
        self.assertEqual(obtener_proyecto_mencionado("avance de Construccion de un colegio"), proyecto.nombre)
        self.assertEqual(obtener_lista_proyectos(), [proyecto.nombre])


class ExtraerEntidadesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.colegio = Proyecto.objects.create(
            nombre="Construcción de un colegio", ubicacion="Lima",
            fecha_inicio=date(2026, 1, 1), estado="ejecucion",
        )
        cls.minimarket = Proyecto.objects.create(
            nombre="Contruccion de un MiniMarket", ubicacion="Arequipa",
            fecha_inicio=date(2026, 2, 1), estado="planificacion",
        )

    def extraer(self, pregunta, **opciones):
        return extraer_entidades(pregunta, fecha_referencia=date(2026, 10, 12), **opciones)

    def test_variantes_naturales_resuelven_mismo_proyecto(self):
        for referencia in ("colegio", "obra colegio", "construcción colegio", "ese colegio", "la obra del colegio"):
            with self.subTest(referencia=referencia):
                entidad = self.extraer("¿Cuánto avance tiene " + referencia + "?")
                self.assertEqual(entidad["proyecto"], self.colegio)
                self.assertEqual(entidad["tipo_consulta"], "avance")

    def test_ubicacion_solicitada_no_se_confunde_con_nombre(self):
        entidad = self.extraer("¿Dónde está ubicado el MiniMarket?")
        self.assertEqual(entidad["proyecto"], self.minimarket)
        self.assertEqual(entidad["tipo_consulta"], "ubicacion")
        self.assertIsNone(entidad["ubicacion"])

    def test_pregunta_generica_deja_memoria_al_gestor(self):
        entidad = self.extraer("¿Cuánto porcentaje tiene?", contexto={
            "proyecto_actual": {"id": self.colegio.pk, "nombre": self.colegio.nombre},
        })
        self.assertIsNone(entidad["proyecto"])
        self.assertFalse(entidad["mencion_explicita"])

    def test_demostrativo_desambigua_solo_proyecto_recordado_valido(self):
        otro = Proyecto.objects.create(nombre="Colegio Central", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        contexto = {"proyecto_actual": {"id": self.colegio.pk, "nombre": self.colegio.nombre}}
        ambiguo = self.extraer("avance del colegio", contexto=contexto)
        self.assertIsNone(ambiguo["proyecto"])
        self.assertCountEqual(ambiguo["candidatos"], [self.colegio.pk, otro.pk])
        entidad = self.extraer("avance de ese colegio", contexto=contexto)
        self.assertEqual(entidad["proyecto"], self.colegio)
        self.assertTrue(entidad["referencia_contextual"])
        entidad = self.extraer("avance de ese colegio", contexto=contexto,
                               proyectos=Proyecto.objects.filter(pk=otro.pk))
        self.assertEqual(entidad["proyecto"], otro)
        self.assertNotEqual(entidad["proyecto"], self.colegio)

    def test_ubicacion_y_estado_filtran_entidades_sin_catalogos_manuales(self):
        entidad = self.extraer("¿Qué proyectos activos hay en Arequipa?")
        self.assertEqual(entidad["ubicacion"], "arequipa")
        self.assertEqual(entidad["filtros"]["estados"], ["planificacion", "ejecucion"])
        self.assertEqual(entidad["tipo_consulta"], "listado")
        self.assertFalse(entidad["mencion_explicita"])
        otro = Proyecto.objects.create(nombre="Colegio Central", ubicacion="Cusco", fecha_inicio=date(2026, 1, 1))
        entidad = self.extraer("avance del colegio en Cusco")
        self.assertEqual(entidad["proyecto"], otro)

    def test_ubicacion_nunca_amplia_queryset_autorizado(self):
        entidad = self.extraer("avance del colegio ubicado en Lima",
                               proyectos=Proyecto.objects.filter(pk=self.minimarket.pk))
        self.assertIsNone(entidad["proyecto"])
        self.assertEqual(entidad["candidatos"], [])
        self.assertTrue(entidad["mencion_explicita"])

    def test_ubicaciones_dinamicas_normalizan_tildes_y_nombres_compuestos(self):
        self.colegio.ubicacion = "Distrito de Jesús María, Lima"
        self.colegio.save(update_fields=["ubicacion"])
        entidad = self.extraer("avance del colegio en Jesus Maria")
        self.assertEqual(entidad["proyecto"], self.colegio)
        self.assertEqual(entidad["ubicacion"], "jesus maria")
        from .servicios.entidades import filtrar_proyectos_por_ubicacion
        with self.assertNumQueries(2):
            self.assertEqual(list(filtrar_proyectos_por_ubicacion(Proyecto.objects.all(), "JESUS MARIA")), [self.colegio])

    def test_negacion_de_estados_no_invierte_el_filtro_solicitado(self):
        entidad = self.extraer("proyectos no finalizados")
        self.assertNotIn("finalizado", entidad["filtros"]["estados"])
        self.assertIn("ejecucion", entidad["filtros"]["estados"])

    def test_rango_fechas_no_se_confunde_con_nombre_ni_numeros(self):
        entidad = self.extraer("gastos del colegio desde el 01/10/2026 hasta el 12/10/2026")
        self.assertEqual(entidad["proyecto"], self.colegio)
        self.assertEqual(entidad["filtros"], {"fecha_desde": "2026-10-01", "fecha_hasta": "2026-10-12"})
        self.assertEqual(entidad["numeros"], [])
        self.assertEqual(entidad["errores"], [])
        self.assertEqual(len(entidad["fechas"]), 2)

    def test_fechas_espanolas_iso_y_periodos_relativos(self):
        ejemplos = (
            ("el 12 de octubre de 2026", "2026-10-12", "2026-10-12"),
            ("el 2026-10-12", "2026-10-12", "2026-10-12"),
            ("ayer", "2026-10-11", "2026-10-11"),
            ("este mes", "2026-10-01", "2026-10-31"),
            ("el mes pasado", "2026-09-01", "2026-09-30"),
            ("la semana pasada", "2026-10-05", "2026-10-11"),
            ("los últimos 7 días", "2026-10-06", "2026-10-12"),
            ("en septiembre de 2026", "2026-09-01", "2026-09-30"),
            ("del 1 al 12 de octubre de 2026", "2026-10-01", "2026-10-12"),
            ("este trimestre", "2026-10-01", "2026-12-31"),
            ("el trimestre pasado", "2026-07-01", "2026-09-30"),
            ("durante 2025", "2025-01-01", "2025-12-31"),
        )
        for periodo, desde, hasta in ejemplos:
            with self.subTest(periodo=periodo):
                entidad = self.extraer("gastos del colegio " + periodo)
                self.assertEqual(entidad["filtros"].get("fecha_desde"), desde)
                self.assertEqual(entidad["filtros"].get("fecha_hasta"), hasta)
                self.assertEqual(entidad["proyecto"], self.colegio)

    def test_limites_abiertos_exclusivos_y_cambio_de_ano(self):
        for periodo, filtros in (
            ("desde el 2026-01-01", {"fecha_desde": "2026-01-01"}),
            ("hasta el 2026-01-01", {"fecha_hasta": "2026-01-01"}),
            ("antes del 2026-01-01", {"fecha_hasta": "2025-12-31"}),
            ("después del 2026-12-31", {"fecha_desde": "2027-01-01"}),
        ):
            with self.subTest(periodo=periodo):
                self.assertEqual(self.extraer("gastos del colegio " + periodo)["filtros"], filtros)
        entidad = extraer_entidades("gastos mes pasado", fecha_referencia=date(2026, 1, 2))
        self.assertEqual(entidad["filtros"], {"fecha_desde": "2025-12-01", "fecha_hasta": "2025-12-31"})

    def test_fechas_invalidas_e_invertidas_no_generan_filtro(self):
        for periodo in ("el 31/02/2026", "desde 12/10/2026 hasta 01/10/2026", "los últimos 0 días"):
            with self.subTest(periodo=periodo):
                entidad = self.extraer("gastos del colegio " + periodo)
                self.assertTrue(entidad["errores"])
                self.assertNotIn("fecha_desde", entidad["filtros"])
                self.assertNotIn("fecha_hasta", entidad["filtros"])

    def test_fecha_en_nombre_y_numero_de_etapa_conservan_identidad(self):
        puente = Proyecto.objects.create(nombre="Puente 28 de Julio", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        etapa = Proyecto.objects.create(nombre="Colegio etapa 2", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        self.assertEqual(self.extraer("avance de Puente 28 de Julio")["proyecto"], puente)
        entidad = self.extraer("gastos de Colegio etapa 2 este mes")
        self.assertEqual(entidad["proyecto"], etapa)
        self.assertEqual(entidad["numeros"], [2])

    def test_categorias_reales_solo_se_extraen_con_referencia_financiera(self):
        for categoria, frase in (("materiales", "materiales"), ("mano_obra", "mano de obra"),
                                 ("transporte", "fletes"), ("equipos", "maquinaria"),
                                 ("servicios", "servicios"), ("seguridad", "seguridad"), ("otros", "otros")):
            with self.subTest(categoria=categoria):
                entidad = self.extraer("gastos del colegio en " + frase + " este mes")
                self.assertEqual(entidad["filtros"].get("categoria"), categoria)
                self.assertEqual(entidad["proyecto"], self.colegio)
        self.assertNotIn("categoria", self.extraer("materiales del colegio")["filtros"])

    def test_numeros_decimales_y_millares(self):
        entidad = self.extraer("gastos superiores a S/ 1,250.50 con 50% y 12,5 unidades")
        self.assertEqual(entidad["numeros"], [1250.5, 50, 12.5])

    def test_catalogo_de_mil_no_produce_n_mas_uno(self):
        Proyecto.objects.bulk_create([
            Proyecto(nombre=f"Torre sector {i}", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
            for i in range(1000)
        ])
        with self.assertNumQueries(2):
            entidad = self.extraer("gastos de Torre sector 999 este mes")
        self.assertEqual(entidad["proyecto"].nombre, "Torre sector 999")
