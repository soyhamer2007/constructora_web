"""Validación sin efectos del protocolo experimental de presencia de Smart Office.

No habilita ninguna suscripción ni almacena estado. El transporte que lo use
debe acreditar que la suscripción es efímera y no contiene entregas en cola.
"""
import json
import re

from django.core.exceptions import ValidationError

SENSORES = frozenset(('temperatura', 'humedad', 'iluminacion', 'movimiento'))
ESTADOS_LECTURA = frozenset(('ok', 'fallo', 'no_disponible'))


def _pares(pares):
    resultado = {}
    for clave, valor in pares:
        if clave in resultado:
            raise ValueError('Clave duplicada')
        resultado[clave] = valor
    return resultado


def validar_estado(payload, *, topico, topico_autorizado, emisor, ahora_unix,
                   tolerancia_reloj=30):
    if topico != topico_autorizado or not isinstance(payload, bytes) or len(payload) > 1024:
        raise ValidationError('Tópico o tamaño de estado no autorizado.')
    try:
        datos = json.loads(payload.decode('utf-8'), object_pairs_hook=_pares,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValidationError('JSON de estado inválido.') from exc
    comunes = {'version', 'simulado', 'dispositivo', 'boot_id', 'estado'}
    if not isinstance(datos, dict) or not comunes <= set(datos):
        raise ValidationError('Campos de estado incompletos.')
    if type(datos['version']) is not int or datos['version'] != 1 or datos['simulado'] is not True or datos['dispositivo'] != emisor:
        raise ValidationError('Versión u origen no autorizado.')
    if not isinstance(datos['boot_id'], str) or not re.fullmatch(r'[0-9a-f]{32}', datos['boot_id']):
        raise ValidationError('Identidad de arranque inválida.')
    if datos['estado'] == 'OFFLINE':
        if set(datos) != comunes:
            raise ValidationError('Campos OFFLINE inválidos.')
    elif datos['estado'] == 'ONLINE':
        if set(datos) != comunes | {'emision_unix', 'captura_unix', 'secuencia_telemetria',
                                    'captura_telemetria_unix', 'estado_lecturas'}:
            raise ValidationError('Campos ONLINE inválidos.')
        for campo in ('emision_unix', 'captura_unix', 'captura_telemetria_unix'):
            valor = datos[campo]
            if type(valor) is not int or valor < 0 or valor > ahora_unix + tolerancia_reloj:
                raise ValidationError('Reloj del estado inválido.')
        if (type(datos['secuencia_telemetria']) is not int or not 0 <= datos['secuencia_telemetria'] <= 4294967295
                or datos['emision_unix'] < 1704067200
                or datos['captura_unix'] > datos['emision_unix'] + tolerancia_reloj
                or datos['captura_telemetria_unix'] > datos['emision_unix'] + tolerancia_reloj
                or (datos['secuencia_telemetria'] == 0 and datos['captura_telemetria_unix'] != 0)):
            raise ValidationError('Orden temporal del estado inválido.')
        estados = datos['estado_lecturas']
        if not isinstance(estados, dict) or set(estados) != SENSORES or any(not isinstance(v, str) or v not in ESTADOS_LECTURA for v in estados.values()):
            raise ValidationError('Diagnóstico de sensores inválido.')
    else:
        raise ValidationError('Estado no reconocido.')
    return datos


def estado_verificable(datos, *, ahora_unix, max_edad, es_retenido, suscripcion_efimera,
                       boot_actual=None):
    """Un estado retenido o una sesión con cola no son evidencia en vivo."""
    if es_retenido or not suscripcion_efimera:
        return 'NO_VERIFICADO'
    if datos['estado'] == 'OFFLINE':
        return 'DESCONECTADO' if boot_actual == datos['boot_id'] else 'NO_VERIFICADO'
    if not 0 <= ahora_unix - datos['emision_unix'] <= max_edad:
        return 'NO_VERIFICADO'
    return 'ONLINE'


def captura_actual_verificable(datos, metadatos_medicion, *, ahora_unix, max_edad,
                               es_retenido, suscripcion_efimera):
    """Correlaciona la muestra exacta, nunca la fecha de recepción del servidor."""
    if estado_verificable(datos, ahora_unix=ahora_unix, max_edad=max_edad,
                          es_retenido=es_retenido, suscripcion_efimera=suscripcion_efimera) != 'ONLINE':
        return None
    if (not isinstance(metadatos_medicion, dict)
            or metadatos_medicion.get('boot_id') != datos['boot_id']
            or type(metadatos_medicion.get('secuencia')) is not int
            or metadatos_medicion['secuencia'] != datos['secuencia_telemetria']
            or datos['secuencia_telemetria'] == 0):
        return None
    captura = datos['captura_telemetria_unix']
    if captura < 1704067200 or not 0 <= ahora_unix - captura <= max_edad:
        return None
    return captura
