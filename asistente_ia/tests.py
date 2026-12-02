"""Pruebas de conversación y del endpoint, con datos exclusivamente de prueba."""
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from avance_obra.models import ActividadObra
from gastos.models import Gasto
from proyectos.models import Proyecto
from asistente_ia.servicios.asistente import procesar_pregunta
from asistente_ia.servicios.contexto import CLAVE_SESION, nuevo_contexto
from usuarios.testing import crear_superusuario_prueba


class ConversacionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.proyectos = []
        for nombre, avance in (("Construcción de un colegio", 10),
                               ("Construcción de edificio", 40), ("Hotel", 60)):
            proyecto = Proyecto.objects.create(nombre=nombre, ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
            cls.proyectos.append(proyecto)
            ActividadObra.objects.create(
                proyecto=proyecto, nombre="Estructuras", fecha_inicio=date(2026, 1, 1),
                fecha_fin_programada=date(2026, 12, 31), porcentaje_avance=avance,
            )
        Gasto.objects.create(proyecto=cls.proyectos[2], descripcion="Insumos", categoria="materiales",
                             monto="350.00", fecha=date(2026, 1, 2))

    def setUp(self):
        self.contexto = nuevo_contexto()

    def preguntar(self, texto):
        return procesar_pregunta(texto, self.contexto)

    def test_caso_1_avance_sin_nombre_muestra_proyectos(self):
        respuesta = self.preguntar("¿Cuál es el avance del proyecto?")
        self.assertEqual(respuesta["tipo"], "seleccion_proyecto")
        self.assertEqual([p["id"] for p in respuesta["proyectos"]], [p.pk for p in self.proyectos])
        self.assertEqual(self.contexto["intencion_actual"], "avance_proyecto")
        self.assertEqual(self.contexto["estado"], "esperando_proyecto")

    def test_caso_2_numero_3_ejecuta_avance_sin_reclasificar(self):
        self.preguntar("¿Cuál es el avance del proyecto?")
        with patch("asistente_ia.servicios.gestor_conversacion.detectar_intencion", side_effect=AssertionError("No reclasificar")):
            respuesta = self.preguntar("3")
        self.assertIn("Hotel tiene un avance actual de 60%", respuesta["respuesta"])
        self.assertEqual(self.contexto["proyecto_actual"]["id"], self.proyectos[2].pk)
        self.assertEqual(self.contexto["ultima_pregunta"], "3")

    def test_caso_3_dinero_sin_contexto_solicita_proyecto(self):
        self.assertEqual(self.preguntar("¿Cuánto dinero se gastó?")["tipo"], "seleccion_proyecto")
        self.assertEqual(self.contexto["intencion_actual"], "gasto_por_proyecto")
        self.assertIn("350", self.preguntar("3")["respuesta"])

    def test_caso_4_capacidades(self):
        with self.assertNumQueries(0):
            respuesta = self.preguntar("¿Qué puedes hacer?")["respuesta"]
        self.assertIn("Avance", respuesta)
        self.assertIn("Gastos", respuesta)

    def test_caso_5_saludo(self):
        with self.assertNumQueries(0):
            respuesta = self.preguntar("Hola")["respuesta"]
        self.assertIn("Hola", respuesta)
        self.assertIn("IIC INGENIEROS", respuesta)

    def test_reutiliza_proyecto_en_pregunta_siguiente(self):
        self.preguntar("¿Cuál es el avance de Hotel?")
        self.assertIn("Hotel tiene un gasto acumulado de S/ 350", self.preguntar("¿Y los gastos?")["respuesta"])

    def test_referencias_conversacionales_de_segunda_solicitud(self):
        self.preguntar("¿Cuál es el avance del proyecto?")
        self.preguntar("3")
        self.assertIn("60%", self.preguntar("¿Cuánto porcentaje tiene?")["respuesta"])
        self.assertIn("350", self.preguntar("¿Cuánto gastamos en esa obra?")["respuesta"])
        self.assertIn("350", self.preguntar("¿Cuánto hemos gastado?")["respuesta"])
        self.assertEqual(self.contexto["estado_conversacion"], "NORMAL")
        self.assertEqual(self.contexto["ultima_consulta"], "¿Cuánto hemos gastado?")
        self.assertIn("350", self.contexto["ultima_respuesta"])
        self.assertIn("El proyecto seleccionado es Hotel", self.preguntar("esa obra")["respuesta"])

    def test_gastado_sin_contexto_y_estados_publicos(self):
        self.assertEqual(self.preguntar("¿Cuánto hemos gastado?")["tipo"], "seleccion_proyecto")
        self.assertEqual(self.contexto["estado_conversacion"], "ESPERANDO_PROYECTO")

    def test_listar_seleccionar_cinco_y_preguntar_avance(self):
        for nombre in ("Puente Sur", "Prueba de Hammer Edificios"):
            proyecto = Proyecto.objects.create(nombre=nombre, ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
            ActividadObra.objects.create(proyecto=proyecto, nombre="Estructura",
                fecha_inicio=date(2026, 1, 1), fecha_fin_programada=date(2026, 12, 31), porcentaje_avance=75)
        Proyecto.objects.create(nombre="Finalizado", estado="finalizado", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        respuesta = self.preguntar("¿Qué proyectos están activos?")
        self.assertEqual(respuesta["total_proyectos"], 5)
        self.assertIn("El proyecto seleccionado es Prueba de Hammer Edificios", self.preguntar("5")["respuesta"])
        self.assertIn("Prueba de Hammer Edificios tiene un avance actual de 75%",
                      self.preguntar("¿Cuánto porcentaje de avance tiene?")["respuesta"])

    def test_reconoce_referencias_cortas_del_colegio(self):
        for referencia in ("colegio", "obra del colegio", "proyecto colegio", "construcción del colegio"):
            with self.subTest(referencia=referencia):
                self.contexto = nuevo_contexto()
                self.assertIn("10%", self.preguntar("avance de " + referencia)["respuesta"])

    def test_consultas_explicitas_y_contextuales_para_todas_las_funciones(self):
        consultas = ("avance", "gastos", "análisis financiero", "riesgo", "materiales con stock mínimo",
                     "trabajadores", "estado", "informe general", "evaluación general",
                     "compara avance y gasto", "resumen", "fecha de inicio", "fecha de fin", "alertas")
        for consulta in consultas:
            with self.subTest(consulta=consulta), patch(
                "asistente_ia.servicios.gestor_conversacion.generar_respuesta", return_value={"respuesta": "consulta ejecutada"}
            ) as motor:
                self.contexto = nuevo_contexto()
                self.assertEqual(self.preguntar(consulta + " de Hotel")["respuesta"], "consulta ejecutada")
                self.assertEqual(self.preguntar("¿Y " + consulta + "?")["respuesta"], "consulta ejecutada")
                self.assertEqual(motor.call_count, 2)
                self.assertEqual(motor.call_args.args[1], self.proyectos[2])

    def test_confirmar_coincidencia_aproximada_y_rechazar(self):
        Proyecto.objects.create(nombre="Puente Vial", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        respuesta = self.preguntar("gastos de Puente Viall")
        self.assertEqual(respuesta["tipo"], "confirmacion_proyecto")
        self.assertEqual(self.contexto["estado_conversacion"], "ESPERANDO_CONFIRMACION")
        self.assertIn("Puente Vial tiene un gasto", self.preguntar("Sí.")["respuesta"])
        self.preguntar("gastos de Puente Viall")
        self.assertEqual(self.preguntar("no")["tipo"], "seleccion_proyecto")

    def test_solicitar_filtro_en_dos_turnos(self):
        self.preguntar("avance del proyecto")
        self.assertEqual(self.preguntar("buscar")["tipo"], "filtro_proyecto")
        self.assertEqual(self.contexto["estado_conversacion"], "ESPERANDO_FILTRO")
        self.assertEqual(self.preguntar("Hotel")["total_proyectos"], 1)
        self.assertIn("60%", self.preguntar("1")["respuesta"])
        Proyecto.objects.create(nombre="Hotel Progreso", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        self.preguntar("cambiar proyecto")
        self.preguntar("buscar")
        self.preguntar("Hola")
        self.assertEqual(self.contexto["estado_conversacion"], "ESPERANDO_FILTRO")
        self.assertEqual(self.preguntar("Hotel Progreso")["total_proyectos"], 1)
        self.assertEqual(self.contexto["intencion_actual"], "avance_proyecto")

    def test_homonimos_con_palabras_de_intencion_preservan_consulta(self):
        for _ in range(2):
            Proyecto.objects.create(nombre="Hotel Progreso", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        self.preguntar("gastos del proyecto")
        self.assertEqual(self.preguntar("Hotel Progreso")["tipo"], "seleccion_proyecto")
        self.assertEqual(self.contexto["intencion_actual"], "gasto_por_proyecto")
        self.assertEqual(self.preguntar("gastos de Hotel Progreso")["tipo"], "seleccion_proyecto")
        self.assertEqual(self.contexto["intencion_actual"], "gasto_por_proyecto")

    @override_settings(ASISTENTE_DESCRIPCION_EMPRESA="Descripción configurada de IIC.")
    def test_empresa_y_personalidad_no_necesitan_proyectos(self):
        with self.assertNumQueries(0):
            self.assertEqual(self.preguntar("¿Qué es IIC INGENIEROS?")["respuesta"], "Descripción configurada de IIC.")
            self.assertIn("inteligencia artificial", self.preguntar("¿Eres una persona?")["respuesta"])
            self.assertIn("género", self.preguntar("¿Eres hombre o mujer?")["respuesta"])
            self.assertIn("sentimientos", self.preguntar("¿Tienes sentimientos?")["respuesta"])
            self.assertIn("Estado de proyectos", self.preguntar("¿En qué me ayudas?")["respuesta"])

    def test_inventario_global_conserva_consulta_sin_proyecto(self):
        respuesta = self.preguntar("materiales con stock bajo de todo el almacén")
        self.assertNotIn("tipo", respuesta)
        self.assertIn("No existen materiales", respuesta["respuesta"])
        self.assertIsNone(self.contexto["proyecto_actual"])

    def test_ayuda_no_descarta_consulta_pendiente(self):
        self.preguntar("¿Cuál es el avance del proyecto?")
        self.preguntar("¿Qué puedes hacer?")
        self.assertIn("40%", self.preguntar("2")["respuesta"])

    def test_cambiar_intencion_durante_seleccion(self):
        self.preguntar("¿Cuál es el avance del proyecto?")
        self.preguntar("Necesito saber los gastos del proyecto")
        self.assertIn("350", self.preguntar("3")["respuesta"])

    def test_seleccion_por_nombre_preserva_intencion(self):
        self.preguntar("¿Cuál es el avance del proyecto?")
        self.assertIn("Hotel tiene un avance actual de 60%", self.preguntar("Hotel")["respuesta"])

    def test_nombre_inexistente_no_hereda_proyecto_anterior(self):
        self.preguntar("avance de Hotel")
        respuesta = self.preguntar("avance del proyecto Aeropuerto Zafiro")
        self.assertEqual(respuesta["tipo"], "seleccion_proyecto")
        self.assertIsNone(self.contexto["proyecto_actual"])

    def test_nombre_con_palabra_de_intencion_no_altera_consulta(self):
        proyecto = Proyecto.objects.create(nombre="Hotel Progreso", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        respuesta = self.preguntar("gastos del proyecto Hotel Progreso")
        self.assertIn("gasto acumulado", respuesta["respuesta"])
        self.assertEqual(self.contexto["intencion_actual"], "gasto_por_proyecto")
        self.assertEqual(self.contexto["proyecto_actual"]["id"], proyecto.pk)

    def test_opciones_invalidas_no_pierden_intencion(self):
        self.preguntar("avance del proyecto")
        for numero in ("0", "-1", "99999"):
            self.assertEqual(self.preguntar(numero)["tipo"], "seleccion_proyecto")
            self.assertEqual(self.contexto["intencion_actual"], "avance_proyecto")
        self.assertIn("40%", self.preguntar("2")["respuesta"])

    def test_numero_sin_consulta_no_selecciona(self):
        self.assertIn("Primero indique", self.preguntar("3")["respuesta"])
        self.assertIsNone(self.contexto["proyecto_actual"])

    def test_todas_las_intenciones_reanudan_consulta_original(self):
        consultas = {
            "avance del proyecto": "avance_proyecto", "gastos del proyecto": "gasto_por_proyecto",
            "análisis financiero del proyecto": "analisis_financiero_proyecto",
            "riesgo del proyecto": "riesgo_proyecto", "materiales con bajo stock": "materiales_bajo_stock",
            "trabajadores del proyecto": "trabajadores_proyecto", "estado del proyecto": "estado_proyecto",
            "informe general del proyecto": "informe_general_proyecto",
            "evaluación general del proyecto": "evaluacion_general_proyecto",
            "compara avance y gasto del proyecto": "comparacion_avance_gasto",
            "resumen del proyecto": "resumen_proyecto", "fecha de inicio del proyecto": "fecha_inicio_proyecto",
            "fecha de fin del proyecto": "fecha_fin_proyecto", "alertas del proyecto": "alertas_proyecto",
        }
        for pregunta, intencion in consultas.items():
            with self.subTest(intencion=intencion):
                contexto = nuevo_contexto()
                respuesta = procesar_pregunta(pregunta, contexto)
                self.assertEqual(respuesta["tipo"], "seleccion_proyecto")
                with patch("asistente_ia.servicios.gestor_conversacion.generar_respuesta", return_value={"respuesta": "ok"}) as motor:
                    procesar_pregunta("3", contexto)
                motor.assert_called_once_with(intencion, self.proyectos[2], pregunta)

    @override_settings(ASISTENTE_PROYECTOS_POR_PAGINA=2)
    def test_paginacion_y_filtrado_con_indices_locales(self):
        respuesta = self.preguntar("avance del proyecto")
        self.assertEqual(len(respuesta["proyectos"]), 2)
        self.assertEqual(self.preguntar("siguiente")["pagina"], 2)
        self.assertIn("Hotel tiene un avance actual de 60%", self.preguntar("1")["respuesta"])
        self.preguntar("cambiar proyecto")
        filtrado = self.preguntar("buscar edificio")
        self.assertEqual(filtrado["total_proyectos"], 1)
        self.assertIn("40%", self.preguntar("1")["respuesta"])

    def test_seleccion_guarda_ids_ante_eliminacion_anterior(self):
        self.preguntar("avance del proyecto")
        Proyecto.objects.filter(pk=self.proyectos[0].pk).delete()
        self.assertIn("40%", self.preguntar("2")["respuesta"])

    def test_proyecto_seleccionado_eliminado_se_recupera(self):
        self.preguntar("avance del proyecto")
        Proyecto.objects.filter(pk=self.proyectos[1].pk).delete()
        respuesta = self.preguntar("2")
        self.assertEqual(respuesta["tipo"], "seleccion_proyecto")
        self.assertIn("ya no está disponible", respuesta["respuesta"])

    def test_caducidad_de_contexto(self):
        self.preguntar("avance de Hotel")
        self.contexto["actualizado_en"] = 0
        self.assertEqual(self.preguntar("gastos del proyecto")["tipo"], "seleccion_proyecto")

    def test_cancelar_y_reiniciar(self):
        self.preguntar("avance del proyecto")
        self.preguntar("cancelar")
        self.assertIsNone(self.contexto["intencion_actual"])
        self.preguntar("avance de Hotel")
        self.preguntar("nueva conversación")
        self.assertIsNone(self.contexto["proyecto_actual"])

    def test_catalogo_vacio(self):
        respuesta = procesar_pregunta("avance del proyecto", nuevo_contexto(), proyectos=Proyecto.objects.none())
        self.assertIn("No existen proyectos", respuesta["respuesta"])

    def test_selector_limita_opciones_y_consultas_con_mil_proyectos(self):
        Proyecto.objects.bulk_create([
            Proyecto(nombre=f"Obra vial {i}", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
            for i in range(1000)
        ])
        from asistente_ia.servicios.selector_proyecto import solicitar_seleccion_proyecto
        with self.assertNumQueries(2):
            respuesta = solicitar_seleccion_proyecto(self.contexto)
        self.assertEqual(respuesta["total_proyectos"], 1003)
        self.assertEqual(len(self.contexto["opciones_proyecto"]), 10)
        self.assertEqual(len(respuesta["proyectos"]), 10)


class ChatSesionTests(TestCase):
    def setUp(self):
        self.usuario = crear_superusuario_prueba(username="consulta", password="prueba", is_superuser=True)
        self.client.force_login(self.usuario)
        self.proyecto = Proyecto.objects.create(nombre="Puente Vial", ubicacion="Lima", fecha_inicio=date(2026, 1, 1))
        self.url = reverse("chat_ia")

    def preguntar(self, texto, cliente=None):
        return (cliente or self.client).post(self.url, {"pregunta": texto}, content_type="application/json")

    def test_dos_sesiones_mismo_usuario_no_comparten_memoria(self):
        segunda = Client()
        segunda.force_login(self.usuario)
        self.preguntar("gastos de Puente Vial")
        respuesta = self.preguntar("gastos del proyecto", segunda)
        self.assertEqual(respuesta.json()["tipo"], "seleccion_proyecto")
        self.assertIsNotNone(self.client.session[CLAVE_SESION]["proyecto_actual"])
        self.assertIsNone(segunda.session[CLAVE_SESION]["proyecto_actual"])

    def test_dos_usuarios_no_comparten_memoria(self):
        otro = crear_superusuario_prueba(username="otro", is_superuser=True)
        segunda = Client()
        segunda.force_login(otro)
        self.preguntar("gastos de Puente Vial")
        self.assertEqual(self.preguntar("gastos", segunda).json()["tipo"], "seleccion_proyecto")

    def test_seleccion_persiste_entre_peticiones_y_reinicio(self):
        self.assertEqual(self.preguntar("gastos del proyecto").json()["tipo"], "seleccion_proyecto")
        self.assertIn("Puente Vial tiene un gasto", self.preguntar("1").json()["respuesta"])
        self.client.post(self.url, {"reiniciar": True}, content_type="application/json")
        self.assertNotIn(CLAVE_SESION, self.client.session)
        self.assertEqual(self.preguntar("gastos").json()["tipo"], "seleccion_proyecto")

    def test_boton_reanuda_y_conserva_proyecto(self):
        self.preguntar("avance del proyecto")
        respuesta = self.client.post(self.url, {"proyecto_id": self.proyecto.pk}, content_type="application/json")
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("avance", respuesta.json()["respuesta"])
        self.assertIn("Puente Vial", self.preguntar("gastos").json()["respuesta"])
        repetido = self.client.post(self.url, {"proyecto_id": self.proyecto.pk}, content_type="application/json")
        self.assertEqual(repetido.json()["tipo"], "seleccion_invalida")

    def test_boton_rechaza_id_no_mostrado_y_formato_invalido(self):
        self.preguntar("avance del proyecto")
        respuesta = self.client.post(self.url, {"proyecto_id": self.proyecto.pk + 999}, content_type="application/json")
        self.assertEqual(respuesta.json()["tipo"], "seleccion_invalida")
        for valor in (True, "1", -1):
            respuesta = self.client.post(self.url, {"proyecto_id": valor}, content_type="application/json")
            self.assertEqual(respuesta.status_code, 400)

    def test_boton_revalida_proyecto_autorizado(self):
        self.preguntar("avance del proyecto")
        with patch("asistente_ia.servicios.asistente.proyectos_autorizados", return_value=Proyecto.objects.none()):
            respuesta = self.client.post(self.url, {"proyecto_id": self.proyecto.pk}, content_type="application/json")
        self.assertNotIn("avance actual", respuesta.json()["respuesta"])

    def test_json_invalido_y_limites(self):
        for datos in ("{", "[]", '{"pregunta": 3}', '{"pregunta": null}'):
            with self.subTest(datos=datos):
                self.assertEqual(self.client.post(self.url, datos, content_type="application/json").status_code, 400)
        self.assertEqual(self.preguntar("a" * 2001).status_code, 400)
        self.assertEqual(self.preguntar("  ").status_code, 200)

    def test_autenticacion_post_y_csrf_se_conservan(self):
        self.assertEqual(Client().post(self.url, {}).status_code, 302)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.usuario)
        self.assertEqual(self.preguntar("Hola", cliente).status_code, 403)
