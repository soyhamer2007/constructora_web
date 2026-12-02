"""Informes compuestos de lectura, limitados al catálogo y a permisos del usuario."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Avg, Count, F, Q, Sum
from django.utils import timezone

from asignaciones.models import AsignacionProyecto
from avance_obra.models import ActividadObra
from gastos.models import Gasto
from materiales.models import Material, MovimientoMaterial
from proyectos.models import Proyecto
from trabajadores.models import Trabajador
from configuracion.permisos import puede_consultar

LIMITE = 20
LIMITE_POR_CATEGORIA = 4
LIMITES = {"proyectos": LIMITE, "actividades": LIMITE, "materiales": LIMITE, "alertas": LIMITE}


def _texto(valor):
    return " ".join(str(valor or "").split())[:150]


def _monto(valor):
    return f"S/ {Decimal(valor):.2f}"


def _prioridad(categoria):
    reglas = getattr(settings, "ASISTENTE_PRIORIDADES_ALERTAS", {})
    valor = reglas.get(categoria) if isinstance(reglas, dict) else None
    return str(valor).capitalize() if valor in {"baja", "media", "alta", "critica"} else "No configurada"


def _alerta(categoria, identificador, proyecto, descripcion, evidencia, criterio, recomendacion, hoy):
    return {"id": f"{categoria}-{identificador}", "categoria": categoria, "proyecto": proyecto,
            "descripcion": descripcion, "evidencia": evidencia, "criterio": criterio,
            "prioridad": _prioridad(categoria), "recomendacion": recomendacion,
            "fecha_evaluacion": hoy.isoformat()}


def analizar_operacion(*, usuario, proyectos, plan, pregunta="", alcance_proyecto=False, ubicacion=None):
    """Consulta hechos autorizados y distingue carencias de resultados negativos.

    La lista de proyectos es un QuerySet previamente autorizado por el gestor;
    no se consulta el catálogo global de obras ni se acepta un ID del usuario.
    """
    if usuario is None or not puede_consultar(usuario, "proyectos"):
        return {"respuesta": "No tiene permiso para consultar esta información.", "tipo": "sin_permiso"}

    dominios = set(plan["dominios"])
    tipo = plan["intencion"]
    informe = tipo == "informe_ejecutivo"
    pide_alertas = tipo in {"alertas_operativas", "informe_ejecutivo"}
    permisos = {modulo: puede_consultar(usuario, modulo) for modulo in
                ("avance", "finanzas", "inventario", "trabajadores", "asignaciones")}
    hoy = timezone.localdate()
    proyectos = proyectos.order_by("nombre", "pk")
    ids = proyectos.order_by().values("pk")
    total_proyectos = proyectos.count()
    estados = dict(proyectos.order_by().values("estado").annotate(total=Count("pk")).values_list("estado", "total"))
    estados_texto = "; ".join(f"{etiqueta}: {estados.get(clave, 0)}" for clave, etiqueta in Proyecto.ESTADOS)
    otros_estados = sum(total for clave, total in estados.items() if clave not in dict(Proyecto.ESTADOS))
    if otros_estados:
        estados_texto += f"; otros o no reconocidos: {otros_estados}"
    limitaciones = []
    alertas = []
    total_alertas = 0
    riesgos = []

    if tipo == "conteo_proyectos":
        alcance = f" Ubicación solicitada: {_texto(ubicacion)}." if ubicacion else ""
        if plan.get("estados_filtrados"):
            etiquetas = dict(Proyecto.ESTADOS)
            alcance += " Estados solicitados: " + ", ".join(etiquetas[estado] for estado in plan["estados_filtrados"]) + "."
        return {"respuesta": f"Proyectos visibles: {total_proyectos}. Distribución: {estados_texto}.{alcance}",
                "tipo": "analisis_operativo"}

    campos_proyecto = ["id", "nombre", "estado", "fecha_inicio", "fecha_fin"]
    if permisos["finanzas"] and "finanzas" in dominios:
        campos_proyecto.append("presupuesto_aprobado")
    filas_proyecto = list(proyectos.values(*campos_proyecto)[:LIMITE])
    ids_mostrados = [p["id"] for p in filas_proyecto]
    datos_actividad = {}
    datos_gasto = {}
    bajos_proyecto = {}
    actividades_total = 0
    materiales_total = 0
    materiales_bajos = 0
    asignaciones_total = None
    trabajadores_total = None
    trabajadores_registrados = None
    asignaciones_por_proyecto = {}
    detalle_actividades = []
    detalle_materiales = []
    detalle_categorias = []
    gastos_total = None
    gastos_cantidad = 0

    def agregar_registros(registros, construir):
        nonlocal total_alertas
        total_alertas += registros.count()
        espacio = min(LIMITE_POR_CATEGORIA, max(0, LIMITE - len(alertas)))
        if espacio:
            alertas.extend(construir(fila) for fila in registros[:espacio])

    if "actividades" in dominios:
        if not permisos["avance"]:
            limitaciones.append("Actividades y avance: sin permiso para consultar este módulo.")
        else:
            actividades = ActividadObra.objects.filter(proyecto_id__in=ids)
            incompleta = Q(porcentaje_avance__lt=100) & ~Q(estado__in=("finalizado", "suspendida"))
            vencida = Q(fecha_fin_programada__lt=hoy) & incompleta
            filtro_actividades = plan.get("filtro_actividades")
            if filtro_actividades == "pendientes":
                actividades = actividades.filter(estado="pendiente")
            elif filtro_actividades == "vencidas":
                actividades = actividades.filter(vencida)
            actividades_total = actividades.count()
            indicadores = (actividades.filter(proyecto_id__in=ids_mostrados).order_by().values("proyecto_id")
                .annotate(total=Count("pk"), avance=Avg("porcentaje_avance"),
                          vencidas=Count("pk", filter=vencida),
                          sin_responsable=Count("pk", filter=incompleta & (Q(responsable__isnull=True) | Q(responsable=""))),
                          proximas=Count("pk", filter=incompleta & Q(fecha_fin_programada__range=(hoy, hoy + timedelta(days=3))))))
            datos_actividad = {fila["proyecto_id"]: fila for fila in indicadores}
            if not actividades_total and not filtro_actividades:
                limitaciones.append("No hay actividades registradas; el avance y sus retrasos no son evaluables.")
            if tipo == "analisis_operativo":
                detalle_actividades = list(actividades.order_by("proyecto__nombre", "fecha_fin_programada", "pk").values(
                    "nombre", "proyecto__nombre", "estado", "porcentaje_avance", "fecha_inicio", "fecha_fin_programada", "fecha_fin_real")[:LIMITE])
            if pide_alertas:
                vencidas = actividades.filter(vencida).order_by("fecha_fin_programada", "pk").values(
                    "id", "nombre", "proyecto__nombre", "porcentaje_avance", "fecha_fin_programada")
                agregar_registros(vencidas, lambda a: _alerta("actividad_vencida", a["id"], _texto(a["proyecto__nombre"]),
                    f"Actividad {_texto(a['nombre'])} vencida y sin completar.",
                    f"Fin programado {a['fecha_fin_programada']}; avance registrado {a['porcentaje_avance']}%.",
                    "Plazo anterior a hoy, avance menor al 100% y estado distinto de finalizado o suspendida.",
                    "Revisar el cronograma y acordar una fecha de recuperación.", hoy))
                sin_responsable = actividades.filter(incompleta).filter(Q(responsable__isnull=True) | Q(responsable=""))
                sin_responsable = sin_responsable.order_by("proyecto__nombre", "pk").values("id", "nombre", "proyecto__nombre")
                agregar_registros(sin_responsable, lambda a: _alerta("actividad_sin_responsable", a["id"], _texto(a["proyecto__nombre"]),
                    f"Actividad {_texto(a['nombre'])} sin responsable registrado.",
                    "El campo responsable está vacío.", "Actividad incompleta con responsable vacío.",
                    "Revisar y registrar el responsable de la actividad.", hoy))
            limitaciones.append("El avance por proyecto es el promedio simple de sus actividades; no hay un umbral autorizado para calificarlo como bajo.")

    if "finanzas" in dominios:
        if not permisos["finanzas"]:
            limitaciones.append("Gastos y presupuestos: sin permiso para consultar finanzas.")
        else:
            gastos = Gasto.objects.filter(proyecto_id__in=ids, fecha__lte=hoy).exclude(estado="anulado")
            resumen = gastos.aggregate(total=Sum("monto"), cantidad=Count("pk"))
            gastos_total, gastos_cantidad = resumen["total"], resumen["cantidad"]
            datos_gasto = {f["proyecto_id"]: f for f in gastos.filter(proyecto_id__in=ids_mostrados).order_by()
                           .values("proyecto_id").annotate(total=Sum("monto"), cantidad=Count("pk"))}
            detalle_categorias = list(gastos.order_by().values("categoria").annotate(total=Sum("monto")).order_by("categoria"))
            if not gastos_cantidad:
                limitaciones.append("No hay gastos registrados hasta la fecha; esto no demuestra ausencia de costos reales.")
            if proyectos.filter(presupuesto_aprobado__isnull=True).exists():
                limitaciones.append("Los proyectos sin presupuesto aprobado registrado no permiten evaluar desviaciones presupuestarias.")
            if pide_alertas:
                comparables = (proyectos.filter(presupuesto_aprobado__isnull=False)
                    .annotate(gasto_total=Sum("gastos__monto", filter=Q(gastos__fecha__lte=hoy) & ~Q(gastos__estado="anulado")))
                    .filter(gasto_total__gt=F("presupuesto_aprobado")).order_by("nombre", "pk")
                    .values("id", "nombre", "presupuesto_aprobado", "gasto_total"))
                agregar_registros(comparables, lambda p: _alerta("presupuesto_superado", p["id"], _texto(p["nombre"]),
                    "Los gastos registrados superan el presupuesto aprobado.",
                    f"Gastos {_monto(p['gasto_total'])}; presupuesto {_monto(p['presupuesto_aprobado'])}; diferencia {_monto(p['gasto_total']-p['presupuesto_aprobado'])}.",
                    "Suma de gastos no anulados hasta hoy mayor al presupuesto registrado.",
                    "Revisar los gastos registrados y la aprobación presupuestaria.", hoy))

    if "inventario" in dominios:
        if not permisos["inventario"]:
            limitaciones.append("Materiales y existencias: sin permiso para consultar inventario.")
        else:
            materiales = Material.objects.filter(estado="activo")
            if alcance_proyecto:
                materiales = materiales.filter(movimientos__proyecto_id__in=ids).distinct()
            if plan.get("solo_stock_bajo"):
                materiales = materiales.filter(stock_minimo__isnull=False, stock_actual__lte=F("stock_minimo"))
            materiales_total = materiales.count()
            bajos = materiales.filter(stock_minimo__isnull=False, stock_actual__lte=F("stock_minimo"))
            materiales_bajos = bajos.count()
            if tipo in {"analisis_operativo", "inventario_general"}:
                detalle_materiales = list(materiales.order_by("nombre", "pk").values(
                    "id", "nombre", "unidad_medida", "stock_actual", "stock_minimo")[:LIMITE])
            if not materiales_total:
                limitaciones.append("No hay materiales activos registrados en el alcance consultado.")
            limitaciones.append("Las existencias son del almacén general; un movimiento vincula material y proyecto, pero no acredita stock exclusivo de obra.")
            limitaciones.append("El modelo registra stock mínimo por defecto en cero y no distingue un mínimo no definido de uno fijado en cero.")
            if pide_alertas:
                filas_bajas = list(bajos.order_by("nombre", "pk").values("id", "nombre", "unidad_medida", "stock_actual", "stock_minimo")[:LIMITE])
                total_alertas += materiales_bajos
                for material in filas_bajas[:min(LIMITE_POR_CATEGORIA, max(0, LIMITE-len(alertas)))]:
                    # Acotar por material evita que un límite compartido deje
                    # asociaciones de otros materiales sin revisar.
                    relacionados = list(MovimientoMaterial.objects.filter(material_id=material["id"], proyecto_id__in=ids)
                        .order_by("proyecto__nombre", "proyecto_id").values_list("proyecto__nombre", "proyecto_id")
                        .distinct()[:4])
                    proyecto = ", ".join(_texto(nombre) for nombre, _ in relacionados[:3]) if relacionados else "Almacén general; sin movimiento en proyectos visibles"
                    if len(relacionados) > 3:
                        proyecto += " y otros proyectos visibles"
                    alertas.append(_alerta("stock_minimo", material["id"], proyecto,
                        f"{_texto(material['nombre'])} en o por debajo del stock mínimo.",
                        f"Existencia general {material['stock_actual']} {_texto(material['unidad_medida'])}; mínimo {material['stock_minimo']}.",
                        "Stock actual menor o igual al mínimo registrado.",
                        "Revisar existencias y planificar la reposición si corresponde.", hoy))
            if informe:
                asociados = (MovimientoMaterial.objects.filter(proyecto_id__in=ids_mostrados, material__estado="activo",
                    material__stock_minimo__isnull=False, material__stock_actual__lte=F("material__stock_minimo"))
                    .order_by().values("proyecto_id").annotate(total=Count("material_id", distinct=True)))
                bajos_proyecto = {fila["proyecto_id"]: fila["total"] for fila in asociados}

    if "personal" in dominios:
        if not permisos["trabajadores"] or not permisos["asignaciones"]:
            limitaciones.append("Trabajadores y asignaciones: sin permiso para consultar ambos módulos.")
        else:
            if not alcance_proyecto:
                trabajadores_registrados = Trabajador.objects.count()
            asignaciones = AsignacionProyecto.objects.vigentes(hoy).filter(proyecto_id__in=ids)
            resumen = asignaciones.aggregate(total=Count("pk"), trabajadores=Count("trabajador_id", distinct=True))
            asignaciones_total, trabajadores_total = resumen["total"], resumen["trabajadores"]
            asignaciones_por_proyecto = {
                fila["proyecto_id"]: fila for fila in asignaciones.filter(proyecto_id__in=ids_mostrados)
                .order_by().values("proyecto_id").annotate(total=Count("pk"), trabajadores=Count("trabajador_id", distinct=True))
            }
            limitaciones.append("No hay reglas registradas de jornada o exclusividad para afirmar conflictos de asignación o falta de personal.")

    if pide_alertas and "proyectos" in dominios:
        plazos = (proyectos.filter(estado__in=("planificacion", "ejecucion"), fecha_fin__lt=hoy)
                  .order_by("fecha_fin", "pk").values("id", "nombre", "estado", "fecha_fin"))
        agregar_registros(plazos, lambda p: _alerta("proyecto_plazo_vencido", p["id"], _texto(p["nombre"]),
            "El plazo registrado del proyecto venció y el proyecto sigue activo.",
            f"Fecha final {p['fecha_fin']}; estado {dict(Proyecto.ESTADOS).get(p['estado'], p['estado'])}.",
            "Fecha final anterior a hoy y estado en planificación o ejecución.",
            "Revisar el estado y la fecha final del proyecto.", hoy))

    if pide_alertas and any(alerta["prioridad"] == "No configurada" for alerta in alertas):
        limitaciones.append("Las prioridades individuales requieren configuración explícita; no se asignan automáticamente.")

    nombres_estado = dict(Proyecto.ESTADOS)
    lineas = []
    if tipo == "alertas_operativas":
        lineas.append(f"Alertas operativas · evaluación {hoy.isoformat()}")
    elif informe:
        lineas.append(f"Informe ejecutivo · evaluación {hoy.isoformat()}")
    elif tipo == "inventario_general":
        lineas.append(f"Inventario del almacén · evaluación {hoy.isoformat()}")
    else:
        lineas.append(f"Estado general · evaluación {hoy.isoformat()}")
    if ubicacion:
        lineas.append(f"Ubicación solicitada: {_texto(ubicacion)}.")
    if plan.get("estados_filtrados"):
        etiquetas = dict(Proyecto.ESTADOS)
        lineas.append("Estados solicitados: " + ", ".join(etiquetas[estado] for estado in plan["estados_filtrados"]) + ".")

    if "proyectos" in dominios or informe:
        lineas.extend((f"Proyectos visibles: {total_proyectos}.", f"Distribución por estado: {estados_texto}."))
        if not total_proyectos:
            lineas.append("No hay proyectos visibles registrados para este usuario.")

    if tipo == "analisis_operativo" and filas_proyecto and "proyectos" in dominios:
        lineas.append("Proyectos:")
        for p in filas_proyecto:
            avance = datos_actividad.get(p["id"], {}).get("avance")
            detalle = f"• {_texto(p['nombre'])}: {nombres_estado.get(p['estado'], p['estado'])}; inicio {p['fecha_inicio']}; fin {p['fecha_fin'] or 'no registrado'}"
            if "actividades" in dominios and permisos["avance"]:
                detalle += f"; avance promedio {avance:.2f}%" if avance is not None else "; avance no disponible"
            if "finanzas" in dominios and permisos["finanzas"]:
                gasto = datos_gasto.get(p["id"])
                detalle += f"; gastos {_monto(gasto['total'])}" if gasto else "; sin gastos registrados"
                detalle += f"; presupuesto {_monto(p['presupuesto_aprobado'])}" if p["presupuesto_aprobado"] is not None else "; presupuesto no registrado"
            lineas.append(detalle + ".")
        if total_proyectos > LIMITE:
            lineas.append(f"Se muestran {LIMITE} de {total_proyectos} proyectos visibles.")

    if tipo == "analisis_operativo" and "actividades" in dominios and permisos["avance"]:
        filtro = plan.get("filtro_actividades")
        etiqueta = f"Actividades {filtro}" if filtro else "Actividades registradas"
        lineas.append(f"{etiqueta}: {actividades_total}.")
        estados_actividad = dict(ActividadObra.ESTADOS)
        for a in detalle_actividades:
            lineas.append(f"• {_texto(a['proyecto__nombre'])} · {_texto(a['nombre'])}: {estados_actividad.get(a['estado'], a['estado'])}; avance {a['porcentaje_avance']}%; inicio {a['fecha_inicio']}; fin programado {a['fecha_fin_programada']}; fin real {a['fecha_fin_real'] or 'no registrado'}.")
        if actividades_total > LIMITE:
            lineas.append(f"Se muestran {LIMITE} de {actividades_total} actividades.")

    if tipo == "analisis_operativo" and "finanzas" in dominios and permisos["finanzas"]:
        lineas.append(f"Gastos no anulados hasta hoy: {_monto(gastos_total)} ({gastos_cantidad} registros)." if gastos_total is not None else "Sin gastos registrados hasta hoy.")
        nombres_categoria = dict(Gasto.CATEGORIAS)
        for categoria in detalle_categorias:
            lineas.append(f"• {nombres_categoria.get(categoria['categoria'], categoria['categoria'])}: {_monto(categoria['total'])}.")

    if tipo in {"analisis_operativo", "inventario_general"} and "inventario" in dominios and permisos["inventario"]:
        if plan.get("solo_stock_bajo"):
            lineas.append(f"Materiales activos en o bajo el mínimo: {materiales_total}.")
        else:
            lineas.append(f"Materiales activos del almacén: {materiales_total}; en o bajo el mínimo: {materiales_bajos}.")
        for m in detalle_materiales:
            minimo = m["stock_minimo"] if m["stock_minimo"] is not None else "no registrado"
            lineas.append(f"• {_texto(m['nombre'])}: {m['stock_actual']} {_texto(m['unidad_medida'])}; mínimo {minimo}.")
        if materiales_total > LIMITE:
            lineas.append(f"Se muestran {LIMITE} de {materiales_total} materiales.")

    if "personal" in dominios and asignaciones_total is not None:
        if trabajadores_registrados is not None:
            lineas.append(f"Trabajadores registrados en el módulo: {trabajadores_registrados} (incluye personal sin asignación vigente).")
        lineas.append(f"Asignaciones vigentes en proyectos visibles: {asignaciones_total}; trabajadores distintos asignados: {trabajadores_total}.")
        if asignaciones_por_proyecto:
            lineas.append("Distribución de asignaciones vigentes por proyecto:")
            for proyecto in filas_proyecto:
                registro = asignaciones_por_proyecto.get(proyecto["id"])
                if registro:
                    lineas.append(f"• {_texto(proyecto['nombre'])}: {registro['total']} asignaciones; {registro['trabajadores']} trabajadores distintos.")
            if total_proyectos > LIMITE:
                lineas.append(f"La distribución muestra hasta {LIMITE} proyectos; el total incluye todos los visibles.")

    if pide_alertas:
        lineas.append("A. Alertas prioritarias:" if informe else "Alertas detectadas:")
        if not total_alertas:
            lineas.append("No se identificaron alertas conforme a los criterios evaluados y permisos disponibles.")
        for a in alertas:
            lineas.extend((f"• [{a['id']}] {a['proyecto']} · {a['descripcion']}",
                           f"  Evidencia: {a['evidencia']} Criterio: {a['criterio']}",
                           f"  Prioridad: {a['prioridad']}. Recomendación: {a['recomendacion']}"))
        if total_alertas > len(alertas):
            lineas.append(f"Se muestran {len(alertas)} de {total_alertas} alertas; consulte los módulos para el detalle completo.")

    if informe:
        lineas.append("B. Evaluación de riesgo operativo por proyecto:")
        for p in filas_proyecto:
            a = datos_actividad.get(p["id"])
            avance = a["avance"] if a else None
            criticos = []
            avisos = []
            if a and a["vencidas"]:
                criticos.append(f"{a['vencidas']} actividades vencidas sin completar")
            if p["estado"] in {"planificacion", "ejecucion"} and p["fecha_fin"] and p["fecha_fin"] < hoy:
                criticos.append("fecha final del proyecto vencida y estado activo")
            if a and a["sin_responsable"]:
                avisos.append(f"{a['sin_responsable']} actividades sin responsable")
            if a and a["proximas"]:
                avisos.append(f"{a['proximas']} actividades próximas a vencer")
            if bajos_proyecto.get(p["id"]):
                avisos.append(f"{bajos_proyecto[p['id']]} materiales asociados en o bajo el mínimo general")
            if criticos:
                nivel, causa = "Alto", "; ".join(criticos)
            elif not permisos["avance"] or not a:
                nivel, causa = "No evaluable", "sin actividades accesibles para evaluar el avance"
            elif avisos:
                nivel, causa = "Medio", "; ".join(avisos)
            else:
                nivel, causa = "Bajo", "sin alertas en los criterios operativos evaluados"
            avance_texto = f"{avance:.2f}% (promedio de actividades)" if avance is not None else "no disponible"
            gasto = datos_gasto.get(p["id"])
            linea = f"• {_texto(p['nombre'])}: riesgo {nivel}; estado {nombres_estado.get(p['estado'], p['estado'])}; avance {avance_texto}; {causa}."
            if "finanzas" in dominios and permisos["finanzas"]:
                linea += f" Gastos {_monto(gasto['total'])}." if gasto else " Sin gastos registrados."
                linea += f" Presupuesto {_monto(p['presupuesto_aprobado'])}." if p["presupuesto_aprobado"] is not None else " Presupuesto no registrado."
            linea += " Acción: revisar los factores indicados." if nivel in {"Alto", "Medio"} else " Acción: completar datos y revisar." if nivel == "No evaluable" else " Acción: mantener el seguimiento."
            lineas.append(linea)
            riesgos.append({"proyecto": _texto(p["nombre"]), "nivel": nivel, "justificacion": causa})
        if total_proyectos > LIMITE:
            lineas.append(f"Se muestran {LIMITE} de {total_proyectos} proyectos visibles.")
        limitaciones.append("Riesgo operativo basado en las reglas existentes de plazo, responsables y stock asociado disponible; no es riesgo de seguridad y salud ni predicción de accidentes. Finanzas y personal no determinan este nivel.")

    if any(palabra in pregunta.lower() for palabra in ("iot", "wokwi", "smart office")):
        limitaciones.append("Smart Office es independiente: no se consultó telemetría; sus lecturas pueden ser simuladas y no se mezclan con registros de obra.")
    if limitaciones:
        lineas.append("Alcance y limitaciones:")
        lineas.extend(f"• {texto}" for texto in dict.fromkeys(limitaciones))
    return {"respuesta": "\n".join(lineas), "tipo": "analisis_operativo",
            "alertas": alertas, "total_alertas": total_alertas, "riesgos": riesgos}
