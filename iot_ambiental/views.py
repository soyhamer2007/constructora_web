"""Consultas de lectura: no reciben telemetría ni ejecutan cambios."""
from django.db.models import Exists, OuterRef, F
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET
from django.views.decorators.cache import never_cache
from django.shortcuts import render
from django.utils import timezone
from datetime import timedelta
import os

from configuracion.permisos import requiere_permiso
from .models import AlertaAmbiental, DispositivoIoT, MedicionAmbiental, UbicacionOficina, EstadoEstacionOficina
from .permissions import proyectos_autorizados
from .services.desafio_mqtt import VIGENCIA_DESAFIO_SEGUNDOS


# La política actual asigna permisos por rol, no por oficina. La estación piloto
# tiene un alcance fijo y nunca acepta una ubicación suministrada por el cliente.
OFICINA_SMART_ID = 1
SENSORES_SMART = (
    ("temperatura", "TEMPERATURA", "°C", "Temperatura"),
    ("humedad", "HUMEDAD", "%", "Humedad"),
    ("iluminacion", "ILUMINACION", "%", "Iluminación"),
    ("movimiento", "MOVIMIENTO", "estado", "Movimiento"),
)


def _oficina_smart():
    return get_object_or_404(UbicacionOficina, pk=OFICINA_SMART_ID, codigo="iic-smart-office")


@require_GET
@requiere_permiso("iot_ambiental", "consultar")
def smart_office(request):
    oficina = _oficina_smart()
    sensores = [{"clave": clave, "nombre": nombre, "unidad": unidad}
                for clave, _, unidad, nombre in SENSORES_SMART]
    return render(request, "iot_ambiental/smart_office.html", {"oficina": oficina, "sensores": sensores})


@require_GET
@requiere_permiso("iot_ambiental", "consultar")
@never_cache
def smart_office_datos(request):
    oficina = _oficina_smart()
    periodo = request.GET.get("periodo", "todo")
    periodos = {"todo": None, "24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
    if periodo not in periodos:
        return JsonResponse({"error": "Período inválido."}, status=400)
    solo_actual = request.GET.get('solo_actual') == '1'
    dispositivos = {d.codigo: d for d in DispositivoIoT.objects.filter(ubicacion_oficina=oficina,
                    codigo__in=[f"esp32-smart-office-01-{clave}" for clave, _, _, _ in SENSORES_SMART])}
    ahora = timezone.now()
    estado = None
    conexion = 'NO_VERIFICADO'
    if os.getenv('SMART_OFFICE_ESTADO_HABILITADO') == '1':
        estado = EstadoEstacionOficina.objects.filter(ubicacion=oficina, emisor='ESP32-SMART-OFFICE-01').first()
        if estado and 0 <= (ahora - estado.recibido).total_seconds() <= 15:
            conexion = 'ONLINE' if estado.estado == 'ONLINE' else 'OFFLINE'
    sensores = []
    lecturas_recientes = []
    for clave, tipo, unidad, nombre in SENSORES_SMART:
        dispositivo = dispositivos.get(f"esp32-smart-office-01-{clave}")
        # Rechazar asociaciones inconsistentes en lugar de atribuir una lectura a otro sensor.
        if dispositivo and (dispositivo.tipo_sensor != tipo or dispositivo.unidad_medida != unidad):
            dispositivo = None
        consulta = MedicionAmbiental.objects.filter(dispositivo=dispositivo) if dispositivo else MedicionAmbiental.objects.none()
        # El reloj del simulador puede atrasarse. La última entrega se ordena
        # por recepción, no por la hora que informó el dispositivo.
        ultima = consulta.order_by("-fecha_recepcion", "-pk").first()
        ahora = timezone.now()
        if estado and conexion == 'ONLINE':
            correlacionada = consulta.filter(metadatos__version=3, metadatos__boot_id=estado.boot_id,
                metadatos__secuencia=estado.datos.get('secuencia_telemetria')).first()
            if correlacionada:
                ultima = correlacionada
        def dato(m):
            return {"id": m.pk, "valor": str(m.valor), "unidad": m.unidad_medida,
                    "fecha_recepcion": m.fecha_recepcion.isoformat(), "fecha_medicion": m.fecha_medicion.isoformat(),
                    "captura_verificada": m.metadatos.get('fuente_fecha') == 'captura_dispositivo',
                    "actualidad_verificada": m.metadatos.get('desafio_emitido_unix') is not None,
                    "origen": m.origen_dato}
        sensor_estado = 'NO_VERIFICADO'
        captura_edad = None
        verificacion_edad = None
        # Wokwi puede simular más lento que el tiempo real bajo carga.
        limite_antiguedad = max(30, dispositivo.intervalo_segundos * 3) if dispositivo else 30
        edad_recepcion = max(0, (ahora - ultima.fecha_recepcion).total_seconds()) if ultima else None
        if estado and conexion == 'ONLINE':
            diagnostico = estado.datos.get('estado_lecturas', {}).get(clave)
            captura_diag = estado.datos.get('captura_unix', 0)
            if diagnostico == 'fallo' and 0 <= ahora.timestamp() - captura_diag <= 15:
                sensor_estado = 'LECTURA_FALLIDA'
            if ultima and ultima.metadatos.get('version') == 3:
                captura = ultima.metadatos.get('captura_unix', 0)
                captura_edad = max(0, ahora.timestamp() - captura) if captura else None
                if (diagnostico == 'ok' and captura and captura == estado.datos.get('captura_telemetria_unix')
                        and ultima.metadatos.get('boot_id') == estado.boot_id
                        and ultima.metadatos.get('secuencia') == estado.datos.get('secuencia_telemetria')
                        and 0 <= ahora.timestamp() - captura <= 15):
                    sensor_estado = 'EN_VIVO'
        # Sin un canal de presencia, una recepción reciente puede ser una
        # reentrega. Solo una captura V3 reciente acredita una lectura actual.
        if estado is None and ultima and ultima.metadatos.get('version') == 3:
            captura = ultima.metadatos.get('captura_unix', 0)
            if type(captura) is int and captura > 0:
                diferencia = ahora.timestamp() - captura
                captura_edad = max(0, diferencia)
                if (0 <= diferencia <= limite_antiguedad
                        and 0 <= edad_recepcion <= limite_antiguedad):
                    sensor_estado = 'EN_VIVO'
        if estado is None and ultima and ultima.metadatos.get('version') == 4:
            emitido = ultima.metadatos.get('desafio_emitido_unix')
            if type(emitido) in (int, float):
                diferencia = ahora.timestamp() - emitido
                verificacion_edad = max(0, diferencia)
                if (0 <= diferencia <= VIGENCIA_DESAFIO_SEGUNDOS
                        and 0 <= edad_recepcion <= limite_antiguedad):
                    sensor_estado = 'EN_VIVO'
        if conexion == 'OFFLINE':
            sensor_estado = 'DESCONECTADO'
        lecturas_recientes.append(bool(ultima and 0 <= edad_recepcion <= limite_antiguedad))
        sensor = {"clave": clave, "nombre": nombre, "unidad": unidad,
                         "dispositivo": dispositivo.codigo if dispositivo else None,
                         "intervalo_segundos": dispositivo.intervalo_segundos if dispositivo else None,
                         "limite_antiguedad_segundos": limite_antiguedad,
                         "edad_recepcion_segundos": edad_recepcion,
                         "conexion_mqtt": conexion, "estado_sensor": sensor_estado,
                         "edad_captura_segundos": captura_edad,
                         "edad_verificacion_segundos": verificacion_edad,
                         "limite_verificacion_segundos": VIGENCIA_DESAFIO_SEGUNDOS,
                         "ultima": dato(ultima) if ultima else None}
        if not solo_actual:
            historial = consulta
            if periodos[periodo] is not None:
                historial = historial.filter(fecha_recepcion__gte=ahora - periodos[periodo])
            # El historial tiene su propia paginación y no se consulta cada segundo.
            pagina = Paginator(historial.order_by("-fecha_recepcion", "-pk"), 200).get_page(request.GET.get(f"pagina_{clave}", 1))
            sensor.update({"historial": [dato(m) for m in reversed(pagina.object_list)],
                           "pagina": pagina.number, "total_paginas": pagina.paginator.num_pages,
                           "total": pagina.paginator.count})
        sensores.append(sensor)
    if estado is None:
        # RECIBIENDO describe actividad reciente, no afirma una conexión MQTT
        # permanente ni convierte una recepción V2 en captura verificada.
        conexion = ('RECIBIENDO' if any(s['estado_sensor'] == 'EN_VIVO' for s in sensores)
                    else 'RECIBIENDO_CON_RETRASO' if any(lecturas_recientes) else 'NO_VERIFICADO')
        for sensor in sensores:
            sensor['conexion_mqtt'] = conexion
    if solo_actual:
        return JsonResponse({"sensores": sensores, "conexion_mqtt": conexion})
    alertas = AlertaAmbiental.objects.filter(dispositivo__ubicacion_oficina=oficina,
        regla__ubicacion_oficina=oficina, medicion__dispositivo_id=F("dispositivo_id"))
    return JsonResponse({"sensores": sensores, "conexion_mqtt": conexion, "alertas": list(alertas.order_by("-fecha_deteccion", "-pk")[:20].values(
        "id", "mensaje", "estado", "severidad", "fecha_deteccion")), "total_alertas": alertas.count()})


@require_GET
@requiere_permiso("iot_ambiental", "consultar")
def dispositivos_proyecto(request, proyecto_id):
    proyecto = get_object_or_404(proyectos_autorizados(request.user), pk=proyecto_id)
    dispositivos = (DispositivoIoT.objects.filter(zona__proyecto=proyecto)
                    .select_related("zona")
                    .annotate(tiene_mediciones=Exists(MedicionAmbiental.objects.filter(dispositivo_id=OuterRef("pk"))))
                    .order_by("pk"))
    pagina = Paginator(dispositivos, 100).get_page(request.GET.get("page", 1))
    return JsonResponse({"proyecto": {"id": proyecto.pk, "nombre": proyecto.nombre},
                         "origen": "SIMULADO", "dispositivos": [
        {"id": d.pk, "codigo": d.codigo, "nombre": d.nombre, "zona": d.zona.nombre,
         "tipo_sensor": d.tipo_sensor, "unidad_medida": d.unidad_medida, "estado": d.estado,
         "origen": d.origen, "ultima_comunicacion": d.ultima_comunicacion,
         "tiene_mediciones": d.tiene_mediciones} for d in pagina.object_list
    ], "pagina": pagina.number, "total_paginas": pagina.paginator.num_pages,
                         "total": pagina.paginator.count})


@require_GET
@requiere_permiso("iot_ambiental", "consultar")
def mediciones_dispositivo(request, proyecto_id, dispositivo_id):
    dispositivo = get_object_or_404(
        DispositivoIoT.objects.select_related("zona"), pk=dispositivo_id,
        zona__proyecto_id=proyecto_id, zona__proyecto__in=proyectos_autorizados(request.user),
    )
    datos = MedicionAmbiental.objects.filter(dispositivo=dispositivo).order_by("-fecha_medicion", "-pk")
    pagina = Paginator(datos, 100).get_page(request.GET.get("page", 1))
    return JsonResponse({"dispositivo": dispositivo.codigo, "origen": "SIMULADO",
                         "mediciones": [{"identificador_evento": str(m.identificador_evento),
                                           "valor": str(m.valor), "unidad_medida": m.unidad_medida,
                                           "fecha_medicion": m.fecha_medicion,
                                           "fecha_recepcion": m.fecha_recepcion, "origen_dato": m.origen_dato}
                                          for m in pagina.object_list], "pagina": pagina.number,
                         "total_paginas": pagina.paginator.num_pages, "total": pagina.paginator.count})
