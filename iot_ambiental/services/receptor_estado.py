"""Suscripción efímera: un estado retenido no acredita conectividad actual."""
import logging
import time
import uuid

import paho.mqtt.client as mqtt
from django.core.exceptions import ValidationError
from django.db import DatabaseError, close_old_connections, transaction
from django.utils import timezone

from iot_ambiental.models import EstadoEstacionOficina, UbicacionOficina
from .protocolo_estado import validar_estado

logger = logging.getLogger(__name__)


def guardar_estado(payload, topico, *, autorizado, emisor, oficina_id, retenido):
    datos = validar_estado(payload, topico=topico, topico_autorizado=autorizado,
                           emisor=emisor, ahora_unix=int(time.time()))
    if retenido:
        return
    ahora = timezone.now()
    if datos['estado'] == 'ONLINE' and not 0 <= int(ahora.timestamp()) - datos['emision_unix'] <= 15:
        return
    with transaction.atomic():
        oficina = UbicacionOficina.objects.select_for_update().filter(pk=oficina_id, activa=True).first()
        if oficina is None:
            raise ValidationError('Oficina no autorizada.')
        previo = EstadoEstacionOficina.objects.filter(ubicacion=oficina).first()
        if datos['estado'] == 'OFFLINE':
            if not previo or previo.boot_id != datos['boot_id'] or previo.emisor != emisor:
                return
            previo.estado = 'OFFLINE'
            previo.recibido = ahora
            previo.save(update_fields=['estado', 'recibido'])
            return
        if previo and previo.emisor != emisor:
            raise ValidationError('Estación no autorizada para esta oficina.')
        if previo and previo.estado == 'OFFLINE' and datos['boot_id'] == previo.boot_id and datos['emision_unix'] <= int(previo.recibido.timestamp()):
            return
        if previo and previo.estado == 'ONLINE' and previo.boot_id == datos['boot_id'] and datos['emision_unix'] <= previo.datos.get('emision_unix', 0):
            return
        EstadoEstacionOficina.objects.update_or_create(ubicacion=oficina, defaults={
            'emisor': emisor, 'boot_id': datos['boot_id'], 'estado': 'ONLINE',
            'recibido': ahora, 'datos': datos})


class ReceptorEstado:
    def __init__(self, settings, oficina, topico, fallo):
        self.topico, self.oficina, self.settings, self.fallo = topico, oficina, settings, fallo
        self.mid = None
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
            client_id='iot-estado-' + uuid.uuid4().hex, clean_session=True,
            protocol=mqtt.MQTTv311, manual_ack=True)
        self.client.username_pw_set(settings.MQTT_USERNAME, settings.MQTT_PASSWORD)
        self.client.tls_set(ca_certs=settings.MQTT_CA_FILE)
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        self.client.on_connect = self.conectar
        self.client.on_subscribe = self.confirmar
        self.client.on_message = self.mensaje

    def conectar(self, cli, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.fallo('No se pudo autenticar el receptor de estado')
            return
        rc, self.mid = cli.subscribe(self.topico, qos=1)
        if rc != mqtt.MQTT_ERR_SUCCESS:
            self.fallo('No se pudo solicitar la suscripción de estado')

    def confirmar(self, cli, userdata, mid, reasons, properties):
        if mid != self.mid or len(reasons) != 1 or reasons[0].is_failure or reasons[0].value != 1:
            self.fallo('SUBACK de estado rechazado o sin QoS 1')
        else:
            logger.warning('SUBACK de estado confirmado con QoS 1.')

    def mensaje(self, cli, userdata, msg):
        close_old_connections()
        try:
            guardar_estado(msg.payload, msg.topic, autorizado=self.topico, emisor=self.settings.MQTT_DEVICE,
                           oficina_id=self.oficina, retenido=msg.retain)
        except ValidationError:
            logger.warning('Estado MQTT inválido rechazado.')
        except DatabaseError:
            logger.exception('No se pudo guardar el estado; no se confirma el mensaje.')
            self.fallo('Fallo de base de datos')
            return
        finally:
            close_old_connections()
        if msg.qos and cli.ack(msg.mid, msg.qos) != mqtt.MQTT_ERR_SUCCESS:
            self.fallo('No se pudo encolar el ACK de estado')

    def iniciar(self):
        self.client.connect_async(self.settings.MQTT_HOST, self.settings.MQTT_PORT, keepalive=60)
        self.client.loop_start()

    def cerrar(self):
        self.client.disconnect()
        self.client.loop_stop()
