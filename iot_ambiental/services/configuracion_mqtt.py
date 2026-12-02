"""Comprobaciones de seguridad antes de abrir la conexión MQTT."""
import ipaddress
import os
import socket
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def version_contrato():
    version = os.getenv('MQTT_CONTRACT_VERSION', '1')
    if version not in ('1', '2'):
        raise ImproperlyConfigured('MQTT_CONTRACT_VERSION debe ser 1 o 2.')
    return int(version)


def validar_configuracion():
    modo = settings.MQTT_MODE
    if modo not in ('secure', 'demo'):
        raise ImproperlyConfigured('MQTT_MODE debe ser secure o demo.')
    if not settings.MQTT_HOST or not settings.MQTT_TOPIC or not settings.MQTT_DEVICE or not settings.MQTT_DEVICE_PREFIX:
        raise ImproperlyConfigured('Falta configurar host, tópico, emisor o prefijo MQTT.')
    if '+' in settings.MQTT_TOPIC or '#' in settings.MQTT_TOPIC:
        raise ImproperlyConfigured('El tópico debe ser exacto, sin comodines.')
    try:
        valor = settings.MQTT_ZONE_ID if version_contrato() == 1 else os.getenv('MQTT_OFFICE_ID', '')
        ubicacion = int(valor)
        if ubicacion <= 0:
            raise ValueError
    except (ValueError, TypeError):
        raise ImproperlyConfigured('Debe configurarse una zona V1 u oficina V2 autorizada.')
    if modo == 'demo':
        if not settings.MQTT_DEMO_ENABLED or not getattr(settings, 'IOT_DEMO_ISOLATED_SETTINGS', False):
            raise ImproperlyConfigured('Demostración requiere habilitación explícita y settings_iot_demo.')
        if settings.MQTT_HOST.lower() != 'broker.emqx.io':
            raise ImproperlyConfigured('El modo demo solo permite el broker de demostración configurado.')
    else:
        if not settings.MQTT_USERNAME or not settings.MQTT_PASSWORD or not settings.MQTT_CA_FILE:
            raise ImproperlyConfigured('Modo seguro requiere usuario, contraseña y CA para TLS.')
        try:
            direcciones = socket.getaddrinfo(settings.MQTT_HOST, settings.MQTT_PORT, type=socket.SOCK_STREAM)
            if not direcciones or any(not ipaddress.ip_address(x[4][0]).is_private for x in direcciones):
                raise ImproperlyConfigured('El broker seguro debe resolver solo a direcciones privadas.')
        except socket.gaierror as exc:
            raise ImproperlyConfigured('No se pudo resolver el broker privado.') from exc
    return ubicacion
