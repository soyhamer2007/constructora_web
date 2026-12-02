import logging
import json
import os
import threading
import time
import uuid

import paho.mqtt.client as mqtt
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections

from iot_ambiental.services.adaptador_mqtt import procesar_paquete
from iot_ambiental.services.configuracion_mqtt import validar_configuracion, version_contrato
from iot_ambiental.services.bloqueo_consumidor import bloquear_consumidor, ConsumidorYaActivo
from iot_ambiental.services.telemetria_v3 import procesar_v3, procesar_v4
from iot_ambiental.services.receptor_estado import ReceptorEstado
from iot_ambiental.services.desafio_mqtt import VerificadorDesafio

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Consume telemetría ambiental simulada en un proceso independiente.'

    def add_arguments(self, parser):
        parser.add_argument('--recuperar-bd', action='store_true',
                            help='Reintenta errores de base de datos con espera progresiva.')
        parser.add_argument('--max-paquetes', type=int, default=None,
                            help='Detiene el consumidor después de recibir esta cantidad de paquetes.')
        parser.add_argument('--duracion-segundos', type=int, default=None,
                            help='Solicita la detención después de esta cantidad de segundos.')
        parser.add_argument('--prueba-conservar-dispositivos', action='store_true',
                            help='En la prueba piloto acotada, no actualiza los dispositivos existentes.')

    def handle(self, *args, **options):
        for nombre in ('max_paquetes', 'duracion_segundos'):
            valor = options[nombre]
            if valor is not None and (type(valor) is not int or valor <= 0):
                raise CommandError(f'{nombre} debe ser un entero positivo.')
        try:
            version = version_contrato()
            ubicacion = validar_configuracion()
        except ImproperlyConfigured as exc:
            raise CommandError(str(exc)) from exc
        conservar = options['prueba_conservar_dispositivos']
        topico_estado = os.getenv('MQTT_STATUS_TOPIC', '')
        topico_desafio = os.getenv('MQTT_CHALLENGE_TOPIC', '')
        if topico_estado and (version != 2 or settings.MQTT_MODE != 'secure' or topico_estado == settings.MQTT_TOPIC
                              or '+' in topico_estado or '#' in topico_estado):
            raise CommandError('El tópico de estado requiere una oficina V2 segura y un tópico exacto independiente.')
        if topico_desafio and (version != 2 or settings.MQTT_MODE != 'secure'
                or not settings.MQTT_TOPIC.endswith('/telemetria')
                or topico_desafio != settings.MQTT_TOPIC.rsplit('/', 1)[0] + '/desafio'
                or topico_desafio == topico_estado):
            raise CommandError('El desafío requiere un tópico exacto de la estación segura.')
        if conservar:
            esperado = {
                'MQTT_MODE': 'secure', 'MQTT_HOST': 'localhost', 'MQTT_PORT': 8883,
                'MQTT_TOPIC': 'iic/smart-office/oficina-1/esp32-smart-office-01/telemetria',
                'MQTT_DEVICE': 'ESP32-SMART-OFFICE-01',
                'MQTT_DEVICE_PREFIX': 'esp32-smart-office-01', 'MQTT_USERNAME': 'django_iic',
            }
            if (version != 2 or ubicacion != 1 or not options['recuperar_bd']
                    or options['max_paquetes'] != 10 or options['duracion_segundos'] != 300
                    or any(getattr(settings, nombre) != valor for nombre, valor in esperado.items())):
                raise CommandError('La conservación de dispositivos requiere la prueba piloto V2 acotada.')
        if settings.MQTT_MODE == 'demo':
            self.stderr.write(self.style.WARNING('DEMOSTRACIÓN: broker público sin autenticación del emisor; solo datos sintéticos y base aislada.'))
        # Identidad estable para que el broker pueda conservar la sesión QoS 1.
        identidad = f'{settings.MQTT_HOST}|{settings.MQTT_TOPIC}|{ubicacion}|{settings.MQTT_DEVICE_PREFIX}'
        if version == 2:
            identidad += '|v2'
        client_id = 'iot-' + uuid.uuid5(uuid.NAMESPACE_URL, identidad).hex
        try:
            with bloquear_consumidor(client_id):
                self._consumir(client_id, version, ubicacion, options['recuperar_bd'],
                               options['max_paquetes'], options['duracion_segundos'], conservar, topico_estado,
                               topico_desafio)
        except ConsumidorYaActivo as exc:
            raise CommandError(str(exc)) from exc

    def _consumir(self, client_id, version, ubicacion, recuperar_bd, max_paquetes, duracion_segundos,
                  conservar_dispositivos, topico_estado='', topico_desafio=''):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id,
                             clean_session=False, protocol=mqtt.MQTTv311, manual_ack=True)
        if settings.MQTT_MODE == 'secure':
            client.username_pw_set(settings.MQTT_USERNAME, settings.MQTT_PASSWORD)
            client.tls_set(ca_certs=settings.MQTT_CA_FILE)
        client.reconnect_delay_set(min_delay=1, max_delay=60)
        fallo = []
        procesados = [0]
        recibidos = [0]
        detener = threading.Event()
        suscripcion_pendiente = [None]
        verificador = VerificadorDesafio(topico_desafio, settings.MQTT_DEVICE) if topico_desafio else None

        def on_connect(cli, userdata, flags, reason_code, properties):
            suscripcion_pendiente[0] = None
            if reason_code.is_failure:
                logger.error('Conexión MQTT rechazada: %s', reason_code)
                return
            resultado, mid = cli.subscribe(settings.MQTT_TOPIC, qos=1)
            if resultado != mqtt.MQTT_ERR_SUCCESS:
                logger.error('No se pudo suscribir: %s', resultado)
                fallo.append('No se pudo solicitar la suscripción MQTT')
                cli.disconnect()
            else:
                suscripcion_pendiente[0] = mid
                logger.warning('MQTT conectado y suscripción solicitada.')

        def on_subscribe(cli, userdata, mid, reason_codes, properties):
            if mid != suscripcion_pendiente[0] or suscripcion_pendiente[0] is None:
                logger.warning('SUBACK inesperado para mensaje %s.', mid)
                return
            suscripcion_pendiente[0] = None
            if len(reason_codes) != 1 or reason_codes[0].is_failure or reason_codes[0].value != 1:
                logger.error('Suscripción MQTT rechazada o sin QoS 1: %s', reason_codes)
                fallo.append('Suscripción MQTT rechazada o sin QoS 1')
                cli.disconnect()
                return
            logger.warning('Suscripción MQTT confirmada por SUBACK con QoS 1: %s', settings.MQTT_TOPIC)

        def on_disconnect(cli, userdata, flags, reason_code, properties):
            if verificador:
                verificador.limpiar()
            logger.warning('MQTT desconectado: %s', reason_code)

        def on_message(cli, userdata, msg):
            if detener.is_set() or (max_paquetes is not None and recibidos[0] >= max_paquetes):
                cli.disconnect()
                return
            try:
                datos_mensaje = json.loads(msg.payload) if version == 2 and len(msg.payload) <= 4096 else None
            except (ValueError, UnicodeError, AttributeError, RecursionError):
                datos_mensaje = None
            if (verificador and isinstance(datos_mensaje, dict) and datos_mensaje.get('version') == 4
                    and datos_mensaje.get('tipo') == 'solicitar_desafio'):
                try:
                    if msg.topic != settings.MQTT_TOPIC or msg.retain:
                        raise ValidationError('Solicitud retenida o tópico no autorizado.')
                    verificador.responder(cli, msg.payload)
                except ValidationError as exc:
                    logger.warning('Solicitud de actualidad rechazada: %s', exc)
                if msg.qos > 0 and cli.ack(msg.mid, msg.qos) != mqtt.MQTT_ERR_SUCCESS:
                    fallo.append('No se pudo encolar el ACK MQTT')
                    cli.disconnect()
                return
            recibidos[0] += 1
            limite_alcanzado = max_paquetes is not None and recibidos[0] >= max_paquetes
            close_old_connections()
            try:
                argumentos = {'zona_id': ubicacion} if version == 1 else {
                    'ubicacion_oficina_id': ubicacion, 'version_contrato': 2}
                if version == 2:
                    argumentos['actualizar_comunicacion'] = False
                version_mensaje = datos_mensaje.get('version') if isinstance(datos_mensaje, dict) else None
                if type(version_mensaje) is int and version_mensaje == 3:
                    resultado = procesar_v3(msg.payload, msg.topic, topico_autorizado=settings.MQTT_TOPIC,
                        emisor=settings.MQTT_DEVICE, prefijo=settings.MQTT_DEVICE_PREFIX, ubicacion_oficina_id=ubicacion)
                elif type(version_mensaje) is int and version_mensaje == 4:
                    emitido = (verificador.verificar(datos_mensaje.get('desafio'), datos_mensaje.get('boot_id'))
                               if verificador else None)
                    resultado = procesar_v4(msg.payload, msg.topic, topico_autorizado=settings.MQTT_TOPIC,
                        emisor=settings.MQTT_DEVICE, prefijo=settings.MQTT_DEVICE_PREFIX,
                        ubicacion_oficina_id=ubicacion, desafio_emitido=emitido)
                else:
                    resultado = procesar_paquete(msg.payload, msg.topic, topico_autorizado=settings.MQTT_TOPIC,
                        emisor=settings.MQTT_DEVICE, prefijo=settings.MQTT_DEVICE_PREFIX, **argumentos)
                procesados[0] += 1
                logger.info('Paquete %s procesado: %s', resultado['paquete'],
                            sum(m['creada'] for m in resultado['mediciones']))
                if max_paquetes is not None:
                    logger.warning('Prueba: paquete %s procesado; mediciones nuevas: %s.',
                                   resultado['paquete'], sum(m['creada'] for m in resultado['mediciones']))
            except ValidationError as exc:
                # Poison messages are acknowledged; their rejection is logged.
                logger.warning('Mensaje MQTT rechazado: %s', exc)
            except DatabaseError:
                logger.exception('Error de base de datos; se detiene el consumidor sin confirmar el mensaje.')
                fallo.append('Fallo de base de datos')
                if limite_alcanzado:
                    detener.set()
                cli.disconnect()
                return
            except Exception:
                logger.exception('Error inesperado; se detiene el consumidor sin confirmar el mensaje.')
                fallo.append('Fallo inesperado')
                cli.disconnect()
                return
            finally:
                close_old_connections()
            if msg.qos > 0:
                estado_ack = cli.ack(msg.mid, msg.qos)
                if estado_ack != mqtt.MQTT_ERR_SUCCESS:
                    logger.error('No se pudo encolar el ACK MQTT: %s', estado_ack)
                    fallo.append('No se pudo encolar el ACK MQTT')
                    cli.disconnect()
                    return
                if max_paquetes is not None or duracion_segundos is not None:
                    logger.warning('ACK MQTT encolado después del procesamiento: mensaje %s.', msg.mid)
            if limite_alcanzado:
                detener.set()
                logger.warning('Límite de %s paquetes recibidos alcanzado.', max_paquetes)
                cli.disconnect()

        client.on_connect = on_connect
        client.on_subscribe = on_subscribe
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        espera = 1
        temporizador = None

        def terminar_por_tiempo():
            detener.set()
            logger.warning('Tiempo máximo de %s segundos alcanzado.', duracion_segundos)

        if duracion_segundos is not None:
            temporizador = threading.Timer(duracion_segundos, terminar_por_tiempo)
            temporizador.daemon = True
            temporizador.start()
        try:
            while not detener.is_set():
                fallo.clear()
                inicio_procesados = procesados[0]
                receptor = None
                try:
                    if topico_estado:
                        def fallo_estado(motivo):
                            fallo.append(motivo)
                            client.disconnect()
                        receptor = ReceptorEstado(settings, ubicacion, topico_estado, fallo_estado)
                        receptor.iniciar()
                    client.connect_async(settings.MQTT_HOST, settings.MQTT_PORT, keepalive=60)
                    if max_paquetes is not None or duracion_segundos is not None:
                        client.loop_start()
                        try:
                            while not detener.is_set() and not fallo:
                                detener.wait(0.2)
                        finally:
                            client.loop_stop()
                            client.disconnect()
                    else:
                        client.loop_forever(retry_first_connection=True)
                finally:
                    if receptor:
                        receptor.cerrar()
                    client.disconnect()
                if detener.is_set():
                    if fallo:
                        raise CommandError(fallo[0])
                    return
                if not fallo:
                    return
                if not recuperar_bd or fallo[0] != 'Fallo de base de datos':
                    raise CommandError(fallo[0])
                if procesados[0] > inicio_procesados:
                    espera = 1
                logger.warning('Reintentando tras fallo de base de datos en %s segundos.', espera)
                if duracion_segundos is None:
                    time.sleep(espera)
                else:
                    detener.wait(espera)
                espera = min(espera * 2, 60)
        except KeyboardInterrupt:
            self.stdout.write('Deteniendo consumidor MQTT.')
        finally:
            if temporizador is not None:
                temporizador.cancel()
