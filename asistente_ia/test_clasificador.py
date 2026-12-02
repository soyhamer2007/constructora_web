import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from asistente_ia.servicios import clasificador
from asistente_ia.servicios.entrenar_nlp import entrenar_modelo
from asistente_ia.servicios.respuestas_generales import responder_intencion_general


class ClasificadorTests(TestCase):
    def test_banco_sin_conflictos_con_reglas_prioritarias(self):
        datos = json.loads((clasificador.BASE_IA / "dataset" / "intenciones.json").read_text(encoding="utf-8"))
        ejemplos = {}
        for grupo in datos:
            for pregunta in grupo["preguntas"]:
                with self.subTest(pregunta=pregunta):
                    texto = clasificador.normalizar_texto(pregunta)
                    self.assertIn(ejemplos.get(texto), (None, grupo["intencion"]))
                    ejemplos[texto] = grupo["intencion"]
                    regla = clasificador.detectar_intencion_por_reglas(pregunta)
                    self.assertIn(regla, (None, grupo["intencion"]))

    def test_prioridad_avance_sin_consultar_modelo(self):
        preguntas = (
            "¿Cuál es el avance del proyecto?",
            "¿Qué porcentaje lleva la obra?",
            "Dime el progreso de la construcción",
            "¿Cuánto se ha ejecutado?",
            "Hola, quiero consultar el avance del proyecto",
            "AVANCE DEL PROYECTO",
        )
        with patch.object(clasificador, "_cargar_modelos") as cargar:
            for pregunta in preguntas:
                with self.subTest(pregunta=pregunta):
                    self.assertEqual(clasificador.detectar_intencion(pregunta), "avance_proyecto")
            cargar.assert_not_called()

    def test_conflictos_avance_finanzas_y_comparacion(self):
        casos = {
            "¿Cuánto dinero se gastó?": "gasto_por_proyecto",
            "Necesito saber los gastos del proyecto": "gasto_por_proyecto",
            "¿Cuánto se ha invertido?": "gasto_por_proyecto",
            "Analiza los costos registrados": "analisis_financiero_proyecto",
            "Qué porcentaje del presupuesto se ha ejecutado": "analisis_financiero_proyecto",
            "Cuál es el avance financiero": "analisis_financiero_proyecto",
            "Compara avance y gasto": "comparacion_avance_gasto",
            "Compara ejecución física y financiera": "comparacion_avance_gasto",
            "Evalúa si el gasto corresponde al avance": "comparacion_avance_gasto",
            "Analiza el riesgo por el gasto": "riesgo_proyecto",
            "Dame un informe completo del avance": "informe_general_proyecto",
            "Dame un informe del proyecto": "informe_general_proyecto",
            "Qué proyectos están activos": "proyectos_estado",
        }
        for pregunta, intencion in casos.items():
            with self.subTest(pregunta=pregunta):
                self.assertEqual(clasificador.detectar_intencion(pregunta), intencion)

    def test_generales_con_tildes_puntuacion_y_mayusculas(self):
        casos = {
            "¡Hola!": "saludo",
            "Buenos días": "saludo",
            "Buenas tardes": "saludo",
            "¿QUÉ PUEDES HACER?": "capacidades_asistente",
            "¿En qué me puedes ayudar?": "capacidades_asistente",
            "Hola, ¿quién eres?": "identidad_asistente",
            "¿Qué eres?": "identidad_asistente",
        }
        for pregunta, intencion in casos.items():
            with self.subTest(pregunta=pregunta):
                self.assertEqual(clasificador.detectar_intencion(pregunta), intencion)
                self.assertIsInstance(responder_intencion_general(intencion)["respuesta"], str)
        self.assertIn("Evaluaciones financieras", responder_intencion_general("ayuda_asistente")["respuesta"])
        self.assertIsNone(responder_intencion_general("avance_proyecto"))

    def test_reglas_no_inventan_intenciones_para_selecciones(self):
        for pregunta in ("3", "Colegio", "Puente vial", "Hotel", ""):
            with self.subTest(pregunta=pregunta):
                self.assertIsNone(clasificador.detectar_intencion_por_reglas(pregunta))

    def test_conserva_fallback_ml_y_alias_legacy(self):
        vector = SimpleNamespace(nnz=1)
        modelo, vectorizador = Mock(), Mock()
        vectorizador.transform.return_value = vector
        modelo.predict.return_value = ["ayuda_asistente"]
        modelo.predict_proba.return_value = [[0.1, 0.9]]
        with patch.object(clasificador, "_cargar_modelos", return_value=(modelo, vectorizador)):
            self.assertEqual(clasificador.detectar_intencion("orientame"), "capacidades_asistente")
        vectorizador.transform.assert_called_once_with(["orientame"])
        modelo.predict.assert_called_once_with(vector)

    def test_intencion_listado_se_conserva(self):
        modelo, vectorizador = Mock(), Mock()
        modelo.predict.return_value = ["proyectos_estado"]
        modelo.predict_proba.return_value = [[0.1, 0.9]]
        vectorizador.transform.return_value = SimpleNamespace(nnz=1)
        with patch.object(clasificador, "_cargar_modelos", return_value=(modelo, vectorizador)):
            self.assertEqual(clasificador.detectar_intencion("que obras hay"), "proyectos_estado")

    def test_vocabulario_desconocido_no_se_asigna_a_un_proyecto(self):
        modelo, vectorizador = Mock(), Mock()
        vectorizador.transform.return_value = SimpleNamespace(nnz=0)
        with patch.object(clasificador, "_cargar_modelos", return_value=(modelo, vectorizador)):
            self.assertEqual(clasificador.detectar_intencion("zzzzxyw"), "desconocida")
        modelo.predict.assert_not_called()

    def test_modelo_incierto_se_abstiene(self):
        modelo, vectorizador = Mock(), Mock()
        vectorizador.transform.return_value = SimpleNamespace(nnz=2)
        modelo.predict_proba.return_value = [[0.115, 0.11, 0.10]]
        with patch.object(clasificador, "_cargar_modelos", return_value=(modelo, vectorizador)):
            self.assertEqual(clasificador.detectar_intencion("capital de un pais"), "desconocida")
        modelo.predict.assert_not_called()

    def test_modelo_ausente_tiene_degradacion_controlada(self):
        clasificador._cargar_modelos.cache_clear()
        self.addCleanup(clasificador._cargar_modelos.cache_clear)
        with patch("joblib.load", side_effect=FileNotFoundError):
            with self.assertLogs(clasificador.logger, level="WARNING"):
                self.assertEqual(clasificador.detectar_intencion("orientame"), "desconocida")
        self.assertEqual(clasificador.detectar_intencion("avance"), "avance_proyecto")

    def test_vacio_y_numeros_no_cargan_modelo(self):
        with patch.object(clasificador, "_cargar_modelos") as cargar:
            for pregunta in (None, "", "  ", "3"):
                self.assertEqual(clasificador.detectar_intencion(pregunta), "desconocida")
            cargar.assert_not_called()

    def test_rutas_de_modelos_independientes_del_directorio_actual(self):
        for ruta in (clasificador.MODELO, clasificador.VECTORIZADOR):
            self.assertTrue(ruta.is_absolute())
            self.assertIn(clasificador.BASE_IA / "modelos_ia", ruta.parents)


class EntrenamientoTests(TestCase):
    def test_entrena_dataset_generico_y_recarga_artefactos(self):
        import joblib

        dataset = Path(clasificador.BASE_IA) / "dataset" / "intenciones.json"
        datos = json.loads(dataset.read_text(encoding="utf-8"))
        with TemporaryDirectory() as temporal:
            entrenar_modelo(dataset=dataset, directorio_salida=temporal)
            modelo = joblib.load(Path(temporal) / "modelo_intencion.pkl")
            vectorizador = joblib.load(Path(temporal) / "vectorizador.pkl")
            self.assertSetEqual(set(modelo.classes_), {item["intencion"] for item in datos})
            for pregunta, esperado in (
                ("quién eres", "identidad_asistente"),
                ("qué puedes hacer", "capacidades_asistente"),
                ("qué propiedades están disponibles", "propiedades_disponibles"),
            ):
                with self.subTest(pregunta=pregunta):
                    self.assertEqual(modelo.predict(vectorizador.transform([pregunta]))[0], esperado)
