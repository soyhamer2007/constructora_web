"""Prueba MQTT V4 con broker TLS y SQLite temporales, sin datos del ERP."""
import datetime
import ipaddress
import json
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import paho.mqtt.client as mqtt
from django.conf import settings
from django.test import RequestFactory
from django.utils import timezone

from .pipeline_mqtt_aislado import BROKER, PASSWD, TEMA, EMISOR, PREFIJO, crear_esquema, esperar
from iot_ambiental.management.commands.consumir_mqtt_ambiental import Command
from iot_ambiental.models import MedicionAmbiental
from iot_ambiental.views import smart_office_datos

DESAFIO = 'prueba/iic/desafio'


def ejecutar():
    crear_esquema()
    with tempfile.TemporaryDirectory(prefix='iic-v4-aislado-') as tmp:
        p = Path(tmp); key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = datetime.datetime.now(datetime.timezone.utc)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=1))
            .not_valid_after(now+datetime.timedelta(hours=1)).add_extension(x509.SubjectAlternativeName(
                [x509.DNSName('localhost'), x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), True).sign(key, hashes.SHA256()))
        (p/'ca.crt').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        (p/'server.key').write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
        subprocess.run([PASSWD, '-b', '-c', str(p/'pw'), 'prueba', 'temporal-aislada'], check=True, capture_output=True)
        (p/'acl').write_text(f'user prueba\ntopic readwrite {TEMA}\ntopic readwrite {DESAFIO}\n', encoding='utf8')
        with socket.socket() as sock: sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        posix = lambda x: str(x).replace('\\', '/')
        (p/'mosq.conf').write_text(f'listener {port} 127.0.0.1\nallow_anonymous false\npersistence false\n'
            f'cafile {posix(p/"ca.crt")}\ncertfile {posix(p/"ca.crt")}\nkeyfile {posix(p/"server.key")}\n'
            f'password_file {posix(p/"pw")}\nacl_file {posix(p/"acl")}\n', encoding='utf8')
        broker = subprocess.Popen([BROKER, '-c', str(p/'mosq.conf')], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        consumer = None; publisher = None; errors = []
        try:
            for _ in range(100):
                if broker.poll() is not None: raise RuntimeError('No inició el broker aislado')
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.1): break
                except OSError: time.sleep(.1)
            else: raise RuntimeError('Puerto aislado no disponible')
            for k, v in {'MQTT_MODE':'secure', 'MQTT_HOST':'localhost', 'MQTT_PORT':port, 'MQTT_USERNAME':'prueba',
                         'MQTT_PASSWORD':'temporal-aislada', 'MQTT_CA_FILE':str(p/'ca.crt'), 'MQTT_TOPIC':TEMA,
                         'MQTT_DEVICE':EMISOR, 'MQTT_DEVICE_PREFIX':PREFIJO}.items(): setattr(settings, k, v)
            def consume():
                try: Command()._consumir('iic-v4-aislado', 2, 1, False, 2, 40, False, '', DESAFIO)
                except Exception as exc: errors.append(repr(exc))
            consumer = threading.Thread(target=consume); consumer.start()
            recibido = threading.Event(); suscrito = threading.Event(); tokens = []
            publisher = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='esp-v4-aislado', protocol=mqtt.MQTTv311)
            publisher.username_pw_set('prueba', 'temporal-aislada'); publisher.tls_set(ca_certs=str(p/'ca.crt'), tls_version=ssl.PROTOCOL_TLS_CLIENT)
            publisher.on_connect = lambda cli, userdata, flags, reason, props: cli.subscribe(DESAFIO, qos=0)
            publisher.on_subscribe = lambda cli, userdata, mid, reasons, props: suscrito.set()
            def respuesta(cli, userdata, msg):
                tokens.append(msg.payload.decode()); recibido.set()
            publisher.on_message = respuesta
            publisher.connect('localhost', port); publisher.loop_start()
            assert suscrito.wait(10), 'No se suscribió el dispositivo al desafío'
            boot = uuid.uuid4().hex
            solicitud = {'version':4, 'tipo':'solicitar_desafio', 'simulado':True, 'dispositivo':EMISOR, 'boot_id':boot}
            # El consumidor puede estar completando el SUBACK; repetir la solicitud es inocuo.
            for _ in range(15):
                publisher.publish(TEMA, json.dumps(solicitud), qos=0)
                if recibido.wait(1): break
            assert recibido.is_set(), 'El servidor no respondió al desafío'
            paquete = {'version':4, 'simulado':True, 'dispositivo':EMISOR, 'boot_id':boot, 'secuencia':1,
                'tiempo_ms':2500, 'captura_unix':int(time.time())-120, 'desafio':tokens[-1],
                'lecturas':{'temperatura':27,'humedad':56,'iluminacion':70,'movimiento':1},
                'estado_lecturas':dict.fromkeys(('temperatura','humedad','iluminacion','movimiento'),'ok'), 'buzzer_activo':False}
            payload = json.dumps(paquete)
            publisher.publish(TEMA, payload, qos=1).wait_for_publish(10)
            esperar(lambda: MedicionAmbiental.objects.count() == 4, 'No llegaron las cuatro lecturas')
            req = RequestFactory().get('/iot-ambiental/smart-office/datos/?solo_actual=1', HTTP_HOST='localhost')
            req.user = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=True, is_staff=True,
                perfil=SimpleNamespace(activo=True, rol='administrador', acceso_interno_autorizado=True))
            with patch.dict('os.environ', {'SMART_OFFICE_ESTADO_HABILITADO':'0'}):
                data = json.loads(smart_office_datos(req).content)
                assert data['conexion_mqtt'] == 'RECIBIENDO'
                assert all(s['estado_sensor'] == 'EN_VIVO' for s in data['sensores'])
                with patch('iot_ambiental.views.timezone.now', return_value=timezone.now()+datetime.timedelta(seconds=21)):
                    stale = json.loads(smart_office_datos(req).content)
                assert all(s['estado_sensor'] != 'EN_VIVO' for s in stale['sensores'])
            publisher.publish(TEMA, payload, qos=1).wait_for_publish(10)
            consumer.join(20); assert not consumer.is_alive() and not errors, errors
            assert MedicionAmbiental.objects.count() == 4
            print('APROBADO: desafío MQTT, reloj atrasado, cuatro sensores en vivo, caducidad y deduplicación')
        finally:
            if publisher: publisher.disconnect(); publisher.loop_stop()
            if consumer and consumer.is_alive(): consumer.join(42)
            broker.terminate(); broker.wait(timeout=10)


if __name__ == '__main__': ejecutar()
