"""Adaptación de paquetes MQTT al servicio transaccional existente."""
import json
import re
import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from iot_ambiental.models import DispositivoIoT, MedicionAmbiental, UbicacionOficina
from .telemetria import registrar_medicion
from .validacion import validar_valor

SENSORES = {
    'temperatura': ('TEMPERATURA', '°C'),
    'humedad': ('HUMEDAD', '%'),
    'pm25': ('PM25', 'µg/m³'),
    'pm10': ('PM10', 'µg/m³'),
    'ruido': ('RUIDO', 'dB'),
}
NAMESPACE = uuid.UUID('331bf0e6-5cc7-50e5-8a9c-eed99fbaf630')
MAX_BYTES = 4096
SENSORES_V2 = {
    'temperatura': ('TEMPERATURA', '°C'),
    'humedad': ('HUMEDAD', '%'),
    'iluminacion': ('ILUMINACION', '%'),
    'movimiento': ('MOVIMIENTO', 'estado'),
}
NAMESPACE_V2 = uuid.uuid5(NAMESPACE, 'smart-office-v2')


def _pares(pares):
    resultado = {}
    for clave, valor in pares:
        if clave in resultado:
            raise ValueError('Clave JSON repetida')
        resultado[clave] = valor
    return resultado


def procesar_paquete(payload, topico, *, topico_autorizado, emisor, prefijo,
                     zona_id=None, ubicacion_oficina_id=None, version_contrato=1,
                     actualizar_comunicacion=True):
    """La versión autorizada pertenece a la configuración, no al emisor."""
    if type(version_contrato) is not int or version_contrato not in (1, 2):
        raise ValidationError('Versión de contrato no autorizada.')
    if type(actualizar_comunicacion) is not bool:
        raise ValidationError('La opción de comunicación debe ser booleana.')
    if version_contrato == 1:
        if not actualizar_comunicacion:
            raise ValidationError('La conservación de dispositivos solo está disponible para V2.')
        if ubicacion_oficina_id is not None or type(zona_id) is not int or zona_id <= 0:
            raise ValidationError('V1 requiere una zona de proyecto.')
        return _procesar_v1(payload, topico, topico_autorizado=topico_autorizado,
                            emisor=emisor, zona_id=zona_id, prefijo=prefijo)
    if zona_id is not None:
        raise ValidationError('V2 requiere una ubicación de oficina.')
    return _procesar_v2(payload, topico, topico_autorizado=topico_autorizado,
                        emisor=emisor, ubicacion_oficina_id=ubicacion_oficina_id, prefijo=prefijo,
                        actualizar_comunicacion=actualizar_comunicacion)


def _procesar_v1(payload, topico, *, topico_autorizado, emisor, zona_id, prefijo):
    if topico != topico_autorizado:
        raise ValidationError('Tópico no autorizado.')
    if not isinstance(payload, bytes) or len(payload) > MAX_BYTES:
        raise ValidationError('Tamaño o formato del mensaje inválido.')
    try:
        datos = json.loads(payload.decode('utf-8'), parse_float=Decimal,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()),
                           object_pairs_hook=_pares)
    except (UnicodeError, ValueError, RecursionError):
        raise ValidationError('JSON inválido.')
    obligatorios = {'simulado', 'dispositivo', 'boot_id', 'secuencia', 'tiempo_ms', 'escenario', *SENSORES}
    if not isinstance(datos, dict) or not obligatorios <= datos.keys() or datos.keys() - obligatorios - {'fecha_medicion'}:
        raise ValidationError('Campos del mensaje inválidos.')
    if datos['simulado'] is not True or datos['dispositivo'] != emisor:
        raise ValidationError('Origen simulado o emisor no autorizado.')
    boot = datos['boot_id']
    if not isinstance(boot, str) or not re.fullmatch(r'[0-9a-f]{32}', boot):
        raise ValidationError('boot_id debe contener 32 caracteres hexadecimales minúsculos.')
    for campo in ('secuencia', 'tiempo_ms'):
        if type(datos[campo]) is not int or not 0 <= datos[campo] <= 4294967295:
            raise ValidationError(f'{campo} inválido.')
    if not isinstance(datos['escenario'], str) or not re.fullmatch(r'[a-z0-9_-]{1,64}', datos['escenario']):
        raise ValidationError('Escenario inválido.')
    if any(type(datos[campo]) not in (int, Decimal) for campo in SENSORES):
        raise ValidationError('Las variables deben ser números JSON.')
    valores = {campo: validar_valor(tipo, datos[campo]) for campo, (tipo, _) in SENSORES.items()}
    fecha = None
    if 'fecha_medicion' in datos:
        fecha_texto = datos['fecha_medicion']
        try:
            fecha = parse_datetime(fecha_texto) if isinstance(fecha_texto, str) else None
        except ValueError:
            fecha = None
        if fecha is None or timezone.is_naive(fecha):
            raise ValidationError('Fecha de medición inválida o sin zona horaria.')
    identidad = json.dumps([emisor, boot, datos['secuencia']], ensure_ascii=True, separators=(',', ':'))
    paquete_id = uuid.uuid5(NAMESPACE, identidad)
    eventos = {campo: uuid.uuid5(paquete_id, tipo) for campo, (tipo, _) in SENSORES.items()}
    metadatos = {'dispositivo': emisor, 'boot_id': boot, 'secuencia': datos['secuencia'],
                 'tiempo_ms': datos['tiempo_ms'], 'escenario': datos['escenario'], 'topico': topico,
                 'fuente_fecha': 'dispositivo' if fecha else 'recepcion_servidor'}
    with transaction.atomic():
        # Serialize all retries of one packet, including across PostgreSQL processes.
        if connection.vendor == 'postgresql':
            clave = int.from_bytes(paquete_id.bytes[:8], 'big', signed=True)
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock(%s)', [clave])
        codigos = {campo: f'{prefijo}-{campo}' for campo in SENSORES}
        dispositivos = {d.codigo: d for d in DispositivoIoT.objects.filter(codigo__in=codigos.values()).select_related('zona')}
        for campo, (tipo, unidad) in SENSORES.items():
            d = dispositivos.get(codigos[campo])
            if d is None or d.zona_id != zona_id or d.tipo_sensor != tipo or d.unidad_medida != unidad:
                raise ValidationError('Dispositivo lógico, tipo, unidad o zona no autorizados.')
        existentes = list(MedicionAmbiental.objects.filter(identificador_evento__in=eventos.values()))
        if existentes and fecha is None:
            fecha = existentes[0].fecha_medicion
        if fecha is None:
            fecha = timezone.now()
        resultados = []
        for campo, (_, unidad) in SENSORES.items():
            medicion, creada = registrar_medicion(codigo_dispositivo=codigos[campo],
                identificador_evento=eventos[campo], valor=valores[campo], unidad_medida=unidad,
                fecha_medicion=fecha, metadatos=metadatos)
            resultados.append({'campo': campo, 'id': medicion.pk, 'evento': str(eventos[campo]), 'creada': creada})
        return {'paquete': str(paquete_id), 'mediciones': resultados}


def _procesar_v2(payload, topico, *, topico_autorizado, emisor, ubicacion_oficina_id, prefijo,
                 actualizar_comunicacion):
    if topico != topico_autorizado or not isinstance(emisor, str) or not emisor:
        raise ValidationError('Tópico o emisor no autorizado.')
    if type(ubicacion_oficina_id) is not int or ubicacion_oficina_id <= 0:
        raise ValidationError('Ubicación de oficina no autorizada.')
    if not isinstance(prefijo, str) or not prefijo or not isinstance(payload, bytes) or len(payload) > MAX_BYTES:
        raise ValidationError('Configuración o tamaño de mensaje inválido.')
    try:
        datos = json.loads(payload.decode('utf-8'), parse_float=Decimal,
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError()), object_pairs_hook=_pares)
    except (UnicodeError, ValueError, RecursionError):
        raise ValidationError('JSON inválido.')
    campos = {'version', 'simulado', 'dispositivo', 'boot_id', 'secuencia', 'tiempo_ms',
              'lecturas', 'estado_lecturas', 'buzzer_activo'}
    if not isinstance(datos, dict) or set(datos) != campos:
        raise ValidationError('Campos V2 inválidos.')
    if type(datos['version']) is not int or datos['version'] != 2:
        raise ValidationError('Versión V2 inválida.')
    if datos['simulado'] is not True or datos['dispositivo'] != emisor:
        raise ValidationError('Origen simulado o emisor no autorizado.')
    boot = datos['boot_id']
    if not isinstance(boot, str) or not re.fullmatch(r'[0-9a-f]{32}', boot):
        raise ValidationError('boot_id debe contener 32 caracteres hexadecimales minúsculos.')
    for campo in ('secuencia', 'tiempo_ms'):
        if type(datos[campo]) is not int or not 0 <= datos[campo] <= 4294967295:
            raise ValidationError(f'{campo} inválido.')
    lecturas, estados = datos['lecturas'], datos['estado_lecturas']
    if not isinstance(lecturas, dict) or set(lecturas) != set(SENSORES_V2):
        raise ValidationError('Las cuatro lecturas son obligatorias.')
    if not isinstance(estados, dict) or set(estados) != set(SENSORES_V2) or any(v != 'ok' for v in estados.values()):
        raise ValidationError('Todas las lecturas deben tener estado ok.')
    if type(datos['buzzer_activo']) is not bool:
        raise ValidationError('El estado del buzzer debe ser booleano.')
    if any(type(lecturas[campo]) not in (int, Decimal) for campo in SENSORES_V2):
        raise ValidationError('Las variables deben ser números JSON.')
    if type(lecturas['movimiento']) is not int or lecturas['movimiento'] not in (0, 1):
        raise ValidationError('El movimiento debe ser el entero 0 o 1.')
    valores = {campo: validar_valor(tipo, lecturas[campo]) for campo, (tipo, _) in SENSORES_V2.items()}
    identidad = json.dumps([emisor, boot, datos['secuencia']], ensure_ascii=True, separators=(',', ':'))
    paquete_id = uuid.uuid5(NAMESPACE_V2, identidad)
    eventos = {campo: uuid.uuid5(paquete_id, tipo) for campo, (tipo, _) in SENSORES_V2.items()}
    metadatos = {'version': 2, 'dispositivo': emisor, 'boot_id': boot, 'secuencia': datos['secuencia'],
                 'tiempo_ms': datos['tiempo_ms'], 'topico': topico, 'fuente_fecha': 'recepcion_servidor',
                 'estado_lecturas': estados, 'buzzer_activo': datos['buzzer_activo']}
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            clave = int.from_bytes(paquete_id.bytes[:8], 'big', signed=True)
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock(%s)', [clave])
        if not UbicacionOficina.objects.filter(pk=ubicacion_oficina_id, activa=True).exists():
            raise ValidationError('Ubicación de oficina inexistente o inactiva.')
        codigos = {campo: f'{prefijo}-{campo}' for campo in SENSORES_V2}
        dispositivos = {d.codigo: d for d in DispositivoIoT.objects.filter(codigo__in=codigos.values())}
        for campo, (tipo, unidad) in SENSORES_V2.items():
            d = dispositivos.get(codigos[campo])
            if (d is None or d.ubicacion_oficina_id != ubicacion_oficina_id or d.zona_id is not None
                    or d.tipo_sensor != tipo or d.unidad_medida != unidad):
                raise ValidationError('Dispositivo lógico, tipo, unidad u oficina no autorizados.')
        existentes = list(MedicionAmbiental.objects.filter(identificador_evento__in=eventos.values()))
        fecha = existentes[0].fecha_medicion if existentes else timezone.now()
        resultados = []
        for campo, (_, unidad) in SENSORES_V2.items():
            medicion, creada = registrar_medicion(codigo_dispositivo=codigos[campo],
                identificador_evento=eventos[campo], valor=valores[campo], unidad_medida=unidad,
                fecha_medicion=fecha, metadatos=metadatos,
                actualizar_comunicacion=actualizar_comunicacion)
            resultados.append({'campo': campo, 'id': medicion.pk, 'evento': str(eventos[campo]), 'creada': creada})
        return {'version': 2, 'paquete': str(paquete_id), 'mediciones': resultados}
