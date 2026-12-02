"""Comprueba actualidad sin depender del reloj simulado de la ESP32."""
import json
import re
import secrets
import time
from collections import OrderedDict

import paho.mqtt.client as mqtt
from django.core.exceptions import ValidationError

from .adaptador_mqtt import _pares


VIGENCIA_DESAFIO_SEGUNDOS = 20


class VerificadorDesafio:
    def __init__(self, topico, emisor):
        self.topico = topico
        self.emisor = emisor
        self.pendientes = OrderedDict()

    def limpiar(self):
        self.pendientes.clear()

    def responder(self, cliente, payload):
        if not isinstance(payload, bytes) or len(payload) > 512:
            raise ValidationError('Solicitud de verificación inválida.')
        try:
            solicitud = json.loads(payload.decode('utf-8'), object_pairs_hook=_pares,
                                   parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise ValidationError('Solicitud de verificación inválida.') from exc
        if (not isinstance(solicitud, dict)
                or set(solicitud) != {'version', 'tipo', 'simulado', 'dispositivo', 'boot_id'}
                or type(solicitud['version']) is not int or solicitud['version'] != 4
                or solicitud['tipo'] != 'solicitar_desafio' or solicitud['simulado'] is not True
                or solicitud['dispositivo'] != self.emisor
                or not isinstance(solicitud['boot_id'], str)
                or not re.fullmatch(r'[0-9a-f]{32}', solicitud['boot_id'])):
            raise ValidationError('Solicitud de verificación no autorizada.')
        ahora_mono, ahora_unix = time.monotonic(), time.time()
        while self.pendientes:
            _, (_, emitido, _) = next(iter(self.pendientes.items()))
            if ahora_mono - emitido <= VIGENCIA_DESAFIO_SEGUNDOS and len(self.pendientes) < 128:
                break
            self.pendientes.popitem(last=False)
        desafio = secrets.token_hex(16)
        self.pendientes[desafio] = (solicitud['boot_id'], ahora_mono, ahora_unix)
        resultado = cliente.publish(self.topico, desafio, qos=0, retain=False)
        if resultado.rc != mqtt.MQTT_ERR_SUCCESS:
            self.pendientes.pop(desafio, None)
            raise ValidationError('No se pudo enviar el desafío de actualidad.')

    def verificar(self, desafio, boot_id):
        if not isinstance(desafio, str) or not re.fullmatch(r'[0-9a-f]{32}', desafio):
            return None
        pendiente = self.pendientes.get(desafio)
        if not pendiente or pendiente[0] != boot_id:
            return None
        edad = time.monotonic() - pendiente[1]
        return pendiente[2] if 0 <= edad <= VIGENCIA_DESAFIO_SEGUNDOS else None
