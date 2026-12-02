"""Paquetes parciales de oficina: captura real, huella e idempotencia."""
import hashlib
import json
import re
import uuid
from datetime import datetime, timezone as utc
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from iot_ambiental.models import DispositivoIoT, PaqueteOficina, UbicacionOficina
from .adaptador_mqtt import MAX_BYTES, SENSORES_V2, _pares
from .telemetria import registrar_medicion
from .validacion import validar_valor

NAMESPACE_V3 = uuid.UUID('9ac4e253-f51c-5f99-bf58-d183a3429a61')
NAMESPACE_V4 = uuid.UUID('44b49937-a3a9-43ab-b3b8-66d556b29d14')


def procesar_v3(payload, topico, *, topico_autorizado, emisor, prefijo, ubicacion_oficina_id):
    return _procesar(payload, topico, topico_autorizado=topico_autorizado, emisor=emisor,
                     prefijo=prefijo, ubicacion_oficina_id=ubicacion_oficina_id, version=3)


def procesar_v4(payload, topico, *, topico_autorizado, emisor, prefijo, ubicacion_oficina_id,
                 desafio_emitido=None):
    return _procesar(payload, topico, topico_autorizado=topico_autorizado, emisor=emisor,
                     prefijo=prefijo, ubicacion_oficina_id=ubicacion_oficina_id, version=4,
                     desafio_emitido=desafio_emitido)


def _procesar(payload, topico, *, topico_autorizado, emisor, prefijo, ubicacion_oficina_id,
              version, desafio_emitido=None):
    if topico != topico_autorizado or not isinstance(payload, bytes) or len(payload) > MAX_BYTES:
        raise ValidationError('Tópico o tamaño inválido.')
    try:
        datos = json.loads(payload.decode('utf-8'), parse_float=Decimal, object_pairs_hook=_pares,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValidationError('JSON inválido.') from exc
    campos = {'version', 'simulado', 'dispositivo', 'boot_id', 'secuencia', 'tiempo_ms',
              'captura_unix', 'lecturas', 'estado_lecturas', 'buzzer_activo'}
    if version == 4:
        campos.add('desafio')
    if not isinstance(datos, dict) or set(datos) != campos or type(datos['version']) is not int or datos['version'] != version:
        raise ValidationError('Contrato de telemetría inválido.')
    if datos['simulado'] is not True or datos['dispositivo'] != emisor or type(ubicacion_oficina_id) is not int or ubicacion_oficina_id <= 0:
        raise ValidationError('Emisor u oficina no autorizados.')
    if not isinstance(datos['boot_id'], str) or not re.fullmatch(r'[0-9a-f]{32}', datos['boot_id']):
        raise ValidationError('boot_id inválido.')
    for campo in ('secuencia', 'tiempo_ms'):
        if type(datos[campo]) is not int or not 0 <= datos[campo] <= 4294967295:
            raise ValidationError('Secuencia o tiempo inválido.')
    captura = datos['captura_unix']
    limite_reloj = int(timezone.now().timestamp()) + 30 if version == 3 else 4102444800
    if type(captura) is not int or captura < 0 or captura > limite_reloj:
        raise ValidationError('Reloj de captura inválido.')
    if captura and captura < 1704067200:
        raise ValidationError('Reloj de captura no sincronizado.')
    if version == 4 and (not isinstance(datos['desafio'], str)
                         or not re.fullmatch(r'(?:[0-9a-f]{32})?', datos['desafio'])):
        raise ValidationError('Desafío de actualidad inválido.')
    lecturas, estados = datos['lecturas'], datos['estado_lecturas']
    if not isinstance(lecturas, dict) or set(lecturas) != set(SENSORES_V2) or not isinstance(estados, dict) or set(estados) != set(SENSORES_V2):
        raise ValidationError('Faltan sensores.')
    if type(datos['buzzer_activo']) is not bool:
        raise ValidationError('Estado de buzzer inválido.')
    valores = {}
    for campo, (tipo, _) in SENSORES_V2.items():
        estado, valor = estados[campo], lecturas[campo]
        if estado not in ('ok', 'fallo', 'no_disponible'):
            raise ValidationError('Diagnóstico inválido.')
        if estado != 'ok':
            if valor is not None:
                raise ValidationError('Una lectura fallida debe ser null.')
            continue
        if type(valor) not in (int, Decimal) or (campo == 'movimiento' and (type(valor) is not int or valor not in (0, 1))):
            raise ValidationError('Lectura inválida.')
        valores[campo] = validar_valor(tipo, valor)
    identidad = json.dumps([emisor, datos['boot_id'], datos['secuencia']], separators=(',', ':'))
    paquete_id = uuid.uuid5(NAMESPACE_V3 if version == 3 else NAMESPACE_V4, identidad)
    huella = hashlib.sha256(payload).hexdigest()
    metadatos = {'version': version, 'dispositivo': emisor, 'boot_id': datos['boot_id'],
                 'secuencia': datos['secuencia'], 'tiempo_ms': datos['tiempo_ms'],
                 'topico': topico, 'fuente_fecha': 'captura_dispositivo' if version == 3 and captura else 'recepcion_sin_reloj',
                 'captura_unix': captura, 'estado_lecturas': estados, 'buzzer_activo': datos['buzzer_activo']}
    if version == 4 and desafio_emitido is not None:
        metadatos['desafio_emitido_unix'] = desafio_emitido
    with transaction.atomic():
        if connection.vendor == 'postgresql':
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock(%s)', [int.from_bytes(paquete_id.bytes[:8], 'big', signed=True)])
        oficina = UbicacionOficina.objects.filter(pk=ubicacion_oficina_id, activa=True).first()
        if not oficina:
            raise ValidationError('Oficina inactiva o inexistente.')
        codigos = {campo: f'{prefijo}-{campo}' for campo in SENSORES_V2}
        dispositivos = {d.codigo: d for d in DispositivoIoT.objects.filter(codigo__in=codigos.values())}
        for campo, (tipo, unidad) in SENSORES_V2.items():
            d = dispositivos.get(codigos[campo])
            if not d or d.ubicacion_oficina_id != oficina.pk or d.zona_id is not None or d.tipo_sensor != tipo or d.unidad_medida != unidad:
                raise ValidationError('Dispositivo o ubicación no autorizados.')
        anterior = PaqueteOficina.objects.filter(identificador=paquete_id).first()
        if anterior:
            if anterior.huella != huella or anterior.ubicacion_id != oficina.pk:
                raise ValidationError('Identidad de paquete conflictiva.')
            return {'version': version, 'paquete': str(paquete_id), 'mediciones': []}
        PaqueteOficina.objects.create(identificador=paquete_id, ubicacion=oficina, huella=huella)
        # El reloj de Wokwi puede avanzar más lento; V4 usa recepción como
        # aproximación, y conserva el reloj informado solo como metadato.
        fecha = datetime.fromtimestamp(captura, tz=utc.utc) if version == 3 and captura else timezone.now()
        resultado = []
        for campo, valor in valores.items():
            tipo, unidad = SENSORES_V2[campo]
            medicion, creada = registrar_medicion(codigo_dispositivo=codigos[campo],
                identificador_evento=uuid.uuid5(paquete_id, tipo), valor=valor, unidad_medida=unidad,
                fecha_medicion=fecha, metadatos=metadatos, actualizar_comunicacion=False)
            resultado.append({'campo': campo, 'id': medicion.pk, 'creada': creada})
        return {'version': version, 'paquete': str(paquete_id), 'mediciones': resultado}
