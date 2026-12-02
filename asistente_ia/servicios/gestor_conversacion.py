"""Transiciones de conversación independientes del NLP y de las consultas."""
import re

from asistente_ia.servicios.analizador_pregunta import analizar_pregunta
from asistente_ia.servicios.clasificador import (
    detectar_intencion, detectar_intencion_por_reglas, detectar_plan_operativo, normalizar_texto,
)
from asistente_ia.servicios.contexto import guardar_proyecto, limpiar_contexto
from asistente_ia.servicios.entidades import filtrar_proyectos_por_ubicacion
from asistente_ia.servicios.consultas import (
    catalogo_proyectos, obtener_proyecto_por_id, resolver_proyecto,
)
from asistente_ia.servicios.manejo_contexto import procesar_seleccion
from asistente_ia.servicios.motor_respuestas import INTENCIONES_PROYECTO, generar_respuesta
from asistente_ia.servicios.respuestas_generales import responder_intencion_general, responder_sobre_ia
from asistente_ia.servicios.selector_proyecto import solicitar_seleccion_proyecto
from asistente_ia.servicios.permisos import puede_consultar
from asistente_ia.servicios.diagnostico import registrar_evento
from asistente_ia.servicios.gemini import interpretar_intencion
from asistente_ia.servicios.analisis_operativo import analizar_operacion
from asistente_ia.servicios.conversacion_social import (
    es_consulta_sistema, es_pregunta_abierta, responder_pregunta_abierta,
    responder_social_local, separar_animo_de_consulta,
)

INTENCIONES_CON_PROYECTO = INTENCIONES_PROYECTO | {"proyectos_estado"}
SIN_INFORMACION = (
    "Necesito un poco más de contexto para ayudarte bien. "
    "¿Qué te gustaría saber del proyecto? Podemos revisar avances, gastos o materiales."
)


def _normalizar(texto):
    return normalizar_texto(texto)


class GestorConversacion:
    def __init__(self, contexto, proyectos=None, usuario=None):
        self.contexto = contexto
        self.usuario = usuario
        self.proyectos = catalogo_proyectos(proyectos)
        self.catalogo_restringido = proyectos is not None

    def _denegacion(self, intencion):
        if self.usuario is not None and not puede_consultar(self.usuario, intencion):
            registrar_evento("permiso_denegado", intencion=intencion)
            # No conserva resultados de una consulta tras revocarse su permiso.
            self.contexto.update({"ultimo_resultado": None, "ultima_respuesta": None})
            return {"respuesta": "No tiene permiso para consultar esta información.",
                    "tipo": "sin_permiso"}
        return None

    def _ejecutar_plan_operativo(self, plan, pregunta):
        denegacion = self._denegacion(plan["intencion"])
        if denegacion:
            return denegacion
        if self.usuario is None:
            return {"respuesta": "No tiene permiso para consultar esta información.", "tipo": "sin_permiso"}
        texto = normalizar_texto(pregunta)
        periodo = re.search(
            r"\b(?:hoy|ayer|anteayer|manana|esta semana|semana pasada|este mes|mes pasado|"
            r"mes anterior|este ano|ano pasado|ano anterior|ultim[oa]s? \d+ (?:dias|semanas|meses|anos)|"
            r"(?:en|de|del|desde|hasta|durante|entre) (?:el |la |los |las |ano |mes de )?"
            r"(?:20\d{2}|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre))\b",
            texto,
        )
        fecha_explicita = re.search(r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}[/.-]\d{1,2}[/.-]\d{1,2})\b", pregunta)
        if periodo or fecha_explicita:
            return {"respuesta": "El análisis global utiliza los datos acumulados hasta hoy y todavía no admite filtros por período. Consulte el período por proyecto para obtener cifras precisas.",
                    "tipo": "solicitud_datos"}
        proyectos = self.proyectos
        alcance_proyecto = False
        ubicacion = None
        referencia = re.search(r"\b(?:del|de|de la|en|en el|en la|para|para el|para la|sobre|sobre el|sobre la)\s+"
                               r"(?:proyecto|obra)\s+([^,.;:?!]+)", pregunta, flags=re.IGNORECASE)
        if referencia:
            from asistente_ia.servicios.entidades import resolver_proyecto as resolver_entidad
            entidad = resolver_entidad("proyecto " + referencia.group(1), proyectos=proyectos, contexto=self.contexto)
            proyecto = entidad.get("proyecto")
            if proyecto is None or entidad.get("aproximado"):
                return {"respuesta": "No pude identificar de forma inequívoca un proyecto disponible. Indique su nombre exacto.",
                        "tipo": "solicitud_datos"}
            proyectos = proyectos.filter(pk=proyecto.pk)
            alcance_proyecto = True
        elif re.search(r"\b(?:este|ese|mismo|esta|esa|misma) (?:proyecto|obra)\b", texto):
            proyecto = self._proyecto_recordado()
            if proyecto is None:
                return {"respuesta": "Indique el proyecto que desea analizar.", "tipo": "solicitud_datos"}
            proyectos = proyectos.filter(pk=proyecto.pk)
            alcance_proyecto = True
        # Una ubicación expresa limita el mismo catálogo autorizado, nunca lo amplía.
        lugar = re.search(
            r"\b(?:proyectos|obras)(?:\s+(?:activ[oa]s|registrad[oa]s|ubicad[oa]s))?\s+en\s+"
            r"(?:la\s+ciudad\s+de\s+|el\s+distrito\s+de\s+)?"
            r"([a-záéíóúñü]+(?:\s+[a-záéíóúñü]+)*?)"
            r"(?=\s+(?:y|con|que|para|cuales|cuáles|sus|del|de los|en el|en la)\b|[.,;:?!]|$)",
            pregunta, flags=re.IGNORECASE,
        )
        if lugar and normalizar_texto(lugar.group(1)) not in {
            "ejecucion", "planificacion", "curso", "general", "el sistema", "la empresa", "iic",
        }:
            ubicacion = lugar.group(1).strip()
            proyectos = filtrar_proyectos_por_ubicacion(proyectos, ubicacion)
            alcance_proyecto = True
        if plan["intencion"] == "conteo_proyectos":
            estados = set()
            if re.search(r"\b(?:en ejecucion|ejecucion|ejecutandose)\b", texto):
                estados.add("ejecucion")
            if re.search(r"\b(?:en planificacion|planificacion|planificad[oa]s?)\b", texto):
                estados.add("planificacion")
            if re.search(r"\b(?:finalizad[oa]s?|terminad[oa]s?)\b", texto):
                estados.add("finalizado")
            if re.search(r"\bcancelad[oa]s?\b", texto):
                estados.add("cancelado")
            if re.search(r"\bactiv[oa]s?\b", texto):
                estados.update(("planificacion", "ejecucion"))
            if estados:
                proyectos = proyectos.filter(estado__in=estados)
                plan = {**plan, "estados_filtrados": sorted(estados)}
        else:
            # Aplicar un estado sólo cuando califica directamente a «proyectos/obras».
            # Una pregunta que pide una distribución por varios estados conserva
            # el catálogo completo y muestra las categorías por separado.
            estados = set()
            calificativo = re.search(r"\b(?:proyectos|obras)(?: que)?(?: estan)?\s+"
                r"(en ejecucion|en planificacion|finalizad[oa]s?|terminad[oa]s?|cancelad[oa]s?|activ[oa]s?)\b", texto)
            if calificativo:
                estado = calificativo.group(1)
                if estado == "en ejecucion":
                    estados.add("ejecucion")
                elif estado == "en planificacion":
                    estados.add("planificacion")
                elif estado.startswith(("finalizad", "terminad")):
                    estados.add("finalizado")
                elif estado.startswith("cancelad"):
                    estados.add("cancelado")
                else:
                    estados.update(("planificacion", "ejecucion"))
            if estados:
                proyectos = proyectos.filter(estado__in=estados)
                plan = {**plan, "estados_filtrados": sorted(estados)}
                alcance_proyecto = True
        resultado = analizar_operacion(usuario=self.usuario, proyectos=proyectos, plan=plan,
                                       pregunta=pregunta, alcance_proyecto=alcance_proyecto, ubicacion=ubicacion)
        self.contexto.update({"estado": "listo", "intencion_actual": plan["intencion"],
                              "pregunta_pendiente": None, "opciones_proyecto": [], "candidatos": None,
                              "filtro_proyectos": "", "pagina": 1, "filtros_consulta": {}, "datos_pendientes": None})
        return resultado

    def _seleccionar(self, **opciones):
        denegacion = self._denegacion(self.contexto.get("intencion_actual"))
        if denegacion:
            return denegacion
        if opciones.get("candidatos"):
            registrar_evento("proyecto_ambiguo", intencion=self.contexto.get("intencion_actual"))
        opciones.setdefault("estados", self.contexto.get("estados_proyectos"))
        opciones.setdefault("ubicacion", self.contexto.get("ubicacion_proyectos")
                            or (self.contexto.get("filtros_consulta") or {}).get("ubicacion"))
        return solicitar_seleccion_proyecto(self.contexto, proyectos=self.proyectos, **opciones)

    def _pagina_actual(self, mensaje=None, desplazamiento=0):
        return self._seleccionar(
            pagina=max(1, self.contexto.get("pagina", 1) + desplazamiento),
            filtro=self.contexto.get("filtro_proyectos", ""),
            candidatos=self.contexto.get("candidatos"), mensaje=mensaje,
        )

    def _ejecutar(self, proyecto):
        intencion = self.contexto.get("intencion_actual")
        if intencion not in INTENCIONES_CON_PROYECTO:
            return {"respuesta": "Indique qué desea consultar del proyecto: avance, gastos, estado o informe."}
        denegacion = self._denegacion(intencion)
        if denegacion:
            return denegacion
        pregunta = self.contexto.get("pregunta_pendiente") or self.contexto.get("ultima_pregunta", "")
        filtros = self.contexto.get("filtros_consulta") or {}
        # Mantiene la firma histórica cuando la pregunta no trae filtros.
        opciones = {"filtros": filtros} if filtros else {}
        if self.usuario is not None:
            opciones.update({"usuario": self.usuario, "proyectos": self.proyectos})
        respuesta = ({"respuesta": f"El proyecto seleccionado es {proyecto.nombre}. Puede consultar su avance, gastos, ubicación o estado."}
                     if intencion == "proyectos_estado" else generar_respuesta(intencion, proyecto, pregunta, **opciones))
        guardar_proyecto(proyecto, self.contexto)
        self.contexto.update({"estado": "listo", "pregunta_pendiente": None,
                              "opciones_proyecto": [], "candidatos": None,
                              "filtro_proyectos": "", "pagina": 1,
                              "estados_proyectos": None, "ubicacion_proyectos": None,
                              "proyecto_propuesto": None, "datos_pendientes": None})
        return respuesta

    def seleccionar_por_id(self, proyecto_id):
        """S?lo acepta opciones vigentes mostradas y vuelve a verificar permisos."""
        if self.contexto.get("estado") != "esperando_proyecto":
            return {"respuesta": "La selecci?n ya no est? activa. Solicite el proyecto nuevamente.",
                    "tipo": "seleccion_invalida"}
        ids = {opcion["id"] for opcion in self.contexto.get("opciones_proyecto", [])}
        if type(proyecto_id) is not int or proyecto_id not in ids:
            return {"respuesta": "El proyecto no est? disponible en esta selecci?n.",
                    "tipo": "seleccion_invalida"}
        proyecto = obtener_proyecto_por_id(proyecto_id, proyectos=self.proyectos)
        if proyecto is None:
            return self._seleccionar(mensaje="Ese proyecto ya no est? disponible. Seleccione otro proyecto.")
        return self._ejecutar(proyecto)

    def _resolver_entidad(self, entidad):
        proyecto = entidad["proyecto"]
        if entidad.get("aproximado"):
            self.contexto.update({"estado": "esperando_confirmacion",
                                  "proyecto_actual": None,
                                  "proyecto_propuesto": {"id": proyecto.pk, "nombre": proyecto.nombre}})
            return {"respuesta": f"¿Se refiere al proyecto {proyecto.nombre}? Responda «sí» para consultar o «no» para elegir otro.",
                    "tipo": "confirmacion_proyecto"}
        return self._ejecutar(proyecto)

    def _proyecto_recordado(self):
        actual = self.contexto.get("proyecto_actual")
        proyectos = self.proyectos
        ubicacion = (self.contexto.get("filtros_consulta") or {}).get("ubicacion")
        if ubicacion:
            proyectos = filtrar_proyectos_por_ubicacion(proyectos, ubicacion)
        if isinstance(actual, dict):
            return obtener_proyecto_por_id(actual.get("id"), proyectos=proyectos)
        # Compatibilidad con guardar_proyecto(nombre) de integraciones anteriores.
        if isinstance(actual, str):
            proyecto, error = resolver_proyecto(actual, proyectos=proyectos)
            return None if error else proyecto
        if isinstance(actual, int):
            return obtener_proyecto_por_id(actual, proyectos=proyectos)
        return None

    def _completar_filtros(self, nuevos):
        """Una continuación sustituye el periodo y conserva los otros filtros."""
        filtros = dict(self.contexto.get("filtros_consulta") or {})
        if {"fecha_desde", "fecha_hasta"} & nuevos.keys():
            filtros.pop("fecha_desde", None)
            filtros.pop("fecha_hasta", None)
        if {"categoria", "categorias"} & nuevos.keys():
            filtros.pop("categoria", None)
            filtros.pop("categorias", None)
        filtros.update(nuevos)
        return filtros

    def procesar(self, pregunta):
        if not isinstance(pregunta, str) or not pregunta.strip():
            return {"respuesta": "Escriba una pregunta."}
        pregunta = pregunta.strip()
        if len(pregunta) > 2000:
            return {"respuesta": "Escriba una pregunta de hasta 2000 caracteres."}
        self.contexto["ultima_pregunta"] = pregunta
        comando = _normalizar(pregunta)
        if comando in {"nueva conversacion", "reiniciar", "limpiar conversacion"}:
            limpiar_contexto(self.contexto)
            return {"respuesta": "La conversación se ha reiniciado. Indique qué desea consultar."}
        if comando == "cancelar":
            self.contexto.update({"estado": "listo", "intencion_actual": None,
                                  "pregunta_pendiente": None, "opciones_proyecto": [],
                                  "candidatos": None, "filtro_proyectos": "", "pagina": 1,
                                  "estados_proyectos": None, "ubicacion_proyectos": None,
                                  "proyecto_propuesto": None, "filtros_consulta": {},
                                  "datos_pendientes": None})
            return {"respuesta": "Consulta cancelada. Indique qué desea consultar."}
        if comando in {"cambiar proyecto", "otro proyecto"}:
            self.contexto["proyecto_actual"] = None
            if self.contexto.get("intencion_actual") in INTENCIONES_CON_PROYECTO:
                return self._seleccionar()
            return {"respuesta": "Indique qué desea consultar del nuevo proyecto: avance, gastos, estado o informe."}
        if comando in {"volvamos al proyecto", "retomemos el proyecto", "sigamos con la obra", "volvamos a la obra"}:
            self.contexto["tema_social"] = None
            if self.contexto.get("estado") == "esperando_proyecto":
                return self._pagina_actual(mensaje="¡Retomemos la obra! Elige el proyecto y seguimos con tu consulta.")
            proyecto = self._proyecto_recordado()
            if proyecto is not None:
                return {"respuesta": f"¡Retomemos la obra! El proyecto seleccionado es {proyecto.nombre}. ¿Revisamos sus avances, gastos o materiales?"}
            return {"respuesta": "¡Volvamos a la obra! Dime qué proyecto y qué información quieres revisar."}
        if comando in {"esa obra", "ese proyecto", "la misma obra", "el mismo proyecto"}:
            proyecto = self._proyecto_recordado()
            if proyecto is not None:
                return {"respuesta": f"El proyecto seleccionado es {proyecto.nombre}. Indique qué desea consultar."}
            self.contexto.setdefault("pregunta_pendiente", pregunta)
            if self.contexto.get("intencion_actual") not in INTENCIONES_CON_PROYECTO:
                self.contexto["intencion_actual"] = "proyectos_estado"
            return self._seleccionar()

        # Una solicitud compuesta explícita tiene prioridad sobre la descripción
        # de la empresa y no pasa por Gemini ni por el selector de un solo dominio.
        plan = detectar_plan_operativo(pregunta)
        if plan:
            return self._ejecutar_plan_operativo(plan, pregunta)

        social = responder_social_local(pregunta, self.contexto)
        if social:
            # La charla y el ánimo no cancelan una selección ni cambian sus permisos.
            return social
        estado = self.contexto.get("estado")
        if estado == "esperando_confirmacion":
            if comando in {"si", "si por favor", "confirmar", "correcto"}:
                propuesto = self.contexto.get("proyecto_propuesto") or {}
                proyecto = obtener_proyecto_por_id(propuesto.get("id"), proyectos=self.proyectos)
                if proyecto is not None:
                    return self._ejecutar(proyecto)
                return self._seleccionar(mensaje="Ese proyecto ya no está disponible. Seleccione otro proyecto.")
            if comando in {"no", "otro", "no es ese"}:
                self.contexto["proyecto_propuesto"] = None
                return self._seleccionar()
        esperando = estado in {"esperando_proyecto", "esperando_confirmacion", "esperando_filtro"}
        if estado == "esperando_filtro":
            general = responder_sobre_ia(pregunta) or responder_intencion_general(detectar_intencion_por_reglas(pregunta), self.contexto)
            if general:
                return general
            # La respuesta llena el filtro solicitado, incluso si el nombre
            # contiene palabras como «Progreso» o «Inversión».
            filtro = pregunta.split(maxsplit=1)[1] if comando.startswith("buscar ") else pregunta
            return self._seleccionar(filtro=filtro)
        if re.fullmatch(r"[+-]?[0-9]+", pregunta):
            if not esperando:
                return {"respuesta": "Primero indique qué desea consultar para mostrarle los proyectos disponibles."}
            seleccion = procesar_seleccion(pregunta, self.contexto, self.proyectos)
            if not seleccion or "error" in seleccion:
                return self._pagina_actual((seleccion or {}).get("error", "Seleccione un número válido de la página mostrada."))
            return self._ejecutar(seleccion["instancia"])
        if esperando:
            if comando in {"siguiente", "mas", "ver mas"}:
                return self._pagina_actual(desplazamiento=1)
            if comando == "anterior":
                return self._pagina_actual(desplazamiento=-1)
            if comando in {"todos", "ver todos"}:
                self.contexto["filtros_consulta"].pop("ubicacion", None)
                return self._seleccionar(estados=None, ubicacion=None)
            if comando in {"buscar", "filtrar"}:
                self.contexto["estado"] = "esperando_filtro"
                return {"respuesta": "Escriba el nombre o parte del nombre del proyecto que desea buscar.",
                        "tipo": "filtro_proyecto"}
            if comando.startswith("buscar "):
                return self._seleccionar(filtro=pregunta.split(maxsplit=1)[1])

        general = responder_sobre_ia(pregunta) or responder_intencion_general(detectar_intencion_por_reglas(pregunta), self.contexto)
        if general:
            # Un saludo o ayuda no descarta la consulta que espera proyecto.
            return general
        analisis = analizar_pregunta(separar_animo_de_consulta(pregunta), proyectos=self.proyectos, contexto=self.contexto)
        entidad = analisis["entidades"]
        regla = analisis["regla"]
        filtros = entidad.get("filtros") or {}
        errores = entidad.get("errores") or []
        intencion = analisis["intencion"]
        if (es_pregunta_abierta(pregunta) and entidad["proyecto"] is None
                and not entidad["candidatos"]
                and not filtros and not errores and not entidad.get("fechas")):
            return responder_pregunta_abierta(pregunta, self.contexto)
        if (intencion == "asistencias_proyecto"
                and self.contexto.get("intencion_actual") == "asistencias_proyecto"
                and not (entidad.get("fechas") or errores)):
            anteriores = self.contexto.get("filtros_consulta") or {}
            for clave in ("fecha_desde", "fecha_hasta"):
                if clave in anteriores:
                    filtros.setdefault(clave, anteriores[clave])
        # La IA s?lo propone una etiqueta del cat?logo; entidades, permisos y
        # consultas siguen siendo responsabilidad de los servicios locales.
        if not esperando and regla is None and intencion == "desconocida":
            if es_consulta_sistema(pregunta):
                intencion = interpretar_intencion(pregunta, INTENCIONES_CON_PROYECTO) or intencion
        # «¿Y en septiembre?» completa una consulta de gastos. Nunca se
        # interpreta una fecha aislada como número de selección de proyecto.
        completa_fechas = (
            regla is None and (entidad.get("fechas") or errores)
            and self.contexto.get("intencion_actual") in {"gasto_por_proyecto", "asistencias_proyecto"}
            and (not entidad["mencion_explicita"] or entidad["proyecto"] is not None)
        )
        if completa_fechas:
            intencion = self.contexto["intencion_actual"]
            regla = intencion
            filtros = self._completar_filtros(filtros)
        trabajador = (entidad.get("entidades_operativas") or {}).get("trabajador")
        if intencion == "asistencias_proyecto" and trabajador:
            if not trabajador.get("id"):
                return {"respuesta": "No pude identificar de forma inequívoca al trabajador. Indique su nombre completo.",
                        "tipo": "solicitud_datos"}
            filtros["trabajador_id"] = trabajador["id"]
        if errores and intencion in INTENCIONES_CON_PROYECTO:
            self.contexto.update({"estado": "esperando_datos", "intencion_actual": intencion,
                                  "pregunta_pendiente": pregunta, "datos_pendientes": "fechas",
                                  "filtros_consulta": {clave: valor for clave, valor in filtros.items()
                                                        if clave not in {"fecha_desde", "fecha_hasta"}}})
            if entidad["proyecto"] is not None and not entidad.get("aproximado"):
                guardar_proyecto(entidad["proyecto"], self.contexto)
            elif entidad["mencion_explicita"]:
                self.contexto["proyecto_actual"] = None
            return {"respuesta": " ".join(errores) + " Indique un período válido, por ejemplo del 01/09/2026 al 30/09/2026.",
                    "tipo": "solicitud_datos"}
        if esperando and regla is None:
            if filtros:
                self.contexto["filtros_consulta"] = self._completar_filtros(filtros)
            if entidad["proyecto"] is not None:
                return self._resolver_entidad(entidad)
            return self._seleccionar(
                candidatos=entidad["candidatos"] or None,
                mensaje=SIN_INFORMACION + " Seleccione el proyecto que desea consultar.",
            )

        general = responder_intencion_general(intencion, self.contexto)
        if general:
            return general
        if intencion not in INTENCIONES_CON_PROYECTO:
            if (not es_consulta_sistema(pregunta) and entidad["proyecto"] is None
                    and not entidad["candidatos"] and not filtros and not errores):
                return responder_pregunta_abierta(pregunta, self.contexto)
            registrar_evento("no_comprendida")
            return {"respuesta": SIN_INFORMACION}
        denegacion = self._denegacion(intencion)
        if denegacion:
            return denegacion
        if intencion == "materiales_bajo_stock" and re.search(
            r"\b(todo el almacen|del almacen|inventario (general|global)|stock (general|global)|todos los materiales)\b",
            normalizar_texto(pregunta),
        ) and not entidad["mencion_explicita"]:
            opciones = {"proyectos": self.proyectos} if self.catalogo_restringido else {}
            if self.usuario is not None:
                opciones["usuario"] = self.usuario
            return generar_respuesta(intencion, None, pregunta, **opciones)
        pregunta_base = (self.contexto.get("pregunta_base") or pregunta) if completa_fechas else pregunta
        self.contexto.update({"intencion_actual": intencion, "pregunta_pendiente": pregunta_base,
                              "pregunta_base": pregunta_base,
                              "filtros_consulta": filtros, "datos_pendientes": None})
        if intencion == "proyectos_estado":
            return self._seleccionar(estados=filtros.get("estados"), ubicacion=filtros.get("ubicacion"),
                                     mensaje="Muestro los proyectos registrados. Seleccione el proyecto que desea consultar.")
        self.contexto["estados_proyectos"] = None
        self.contexto["ubicacion_proyectos"] = None
        proyecto = entidad["proyecto"]
        if proyecto is None and (entidad["candidatos"] or entidad["mencion_explicita"]):
            self.contexto["proyecto_actual"] = None
            return self._seleccionar(
                candidatos=entidad["candidatos"] or None,
                mensaje=SIN_INFORMACION + " Seleccione el proyecto que desea consultar.",
            )
        if proyecto is None:
            proyecto = self._proyecto_recordado()
        if proyecto is None:
            self.contexto["proyecto_actual"] = None
            return self._seleccionar()
        if entidad["proyecto"] is not None:
            return self._resolver_entidad(entidad)
        return self._ejecutar(proyecto)
