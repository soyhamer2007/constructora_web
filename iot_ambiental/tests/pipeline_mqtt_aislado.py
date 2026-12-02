"""Prueba real de broker local efímero + consumidor + SQLite compartido en memoria.

No usa constructora_db, credenciales reales ni migraciones. Requiere Mosquitto
instalado y cryptography disponible en el entorno virtual.
"""
import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
from django.conf import settings
settings.DATABASES['default'] = {'ENGINE': 'django.db.backends.sqlite3',
    'NAME': 'file:iic_isolated_mqtt?mode=memory&cache=shared', 'OPTIONS': {'uri': True}}
django.setup()

import datetime
import ipaddress
import json
import logging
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
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import paho.mqtt.client as mqtt
from django.db import connection, OperationalError
from django.test import RequestFactory
from iot_ambiental.management.commands.consumir_mqtt_ambiental import Command
from iot_ambiental.models import (AlertaAmbiental, DispositivoIoT, EstadoEstacionOficina, MedicionAmbiental,
    PaqueteOficina, ReglaAlertaAmbiental, UbicacionOficina, ZonaProyecto)
from iot_ambiental.views import smart_office_datos
from proyectos.models import Proyecto

BROKER = r'C:\Program Files\mosquitto\mosquitto.exe'
PASSWD = r'C:\Program Files\mosquitto\mosquitto_passwd.exe'
TEMA = 'prueba/iic/telemetria'
ESTADO = 'prueba/iic/estado'
EMISOR = 'ESP32-SMART-OFFICE-01'
PREFIJO = 'esp32-smart-office-01'


def crear_esquema():
    with connection.schema_editor() as schema:
        for model in (Proyecto, ZonaProyecto, UbicacionOficina, DispositivoIoT, MedicionAmbiental,
                      ReglaAlertaAmbiental, AlertaAmbiental, PaqueteOficina, EstadoEstacionOficina):
            schema.create_model(model)
    office = UbicacionOficina.objects.create(id=1, nombre='Oficina aislada', codigo='iic-smart-office')
    for key, kind, unit in [('temperatura', 'TEMPERATURA', '°C'), ('humedad', 'HUMEDAD', '%'),
                            ('iluminacion', 'ILUMINACION', '%'), ('movimiento', 'MOVIMIENTO', 'estado')]:
        DispositivoIoT.objects.create(ubicacion_oficina=office, codigo=PREFIJO+'-'+key, nombre=key,
            tipo_sensor=kind, unidad_medida=unit, intervalo_segundos=5)


def esperar(predicate, message):
    for _ in range(120):
        try:
            if predicate(): return
        except OperationalError as exc:
            if 'locked' not in str(exc).lower(): raise
        time.sleep(.05)
    raise AssertionError(message)


def ejecutar():
    crear_esquema()
    before = list(DispositivoIoT.objects.order_by('id').values())
    with tempfile.TemporaryDirectory(prefix='iic-pipeline-aislado-') as tmp:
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
        (p/'acl').write_text(f'user prueba\ntopic readwrite {TEMA}\ntopic readwrite {ESTADO}\n', encoding='utf8')
        with socket.socket() as sock: sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        posix = lambda x: str(x).replace('\\', '/')
        (p/'mosq.conf').write_text(f'listener {port} 127.0.0.1\nallow_anonymous false\npersistence false\n'
            f'cafile {posix(p/"ca.crt")}\ncertfile {posix(p/"ca.crt")}\nkeyfile {posix(p/"server.key")}\n'
            f'password_file {posix(p/"pw")}\nacl_file {posix(p/"acl")}\n', encoding='utf8')
        broker = subprocess.Popen([BROKER, '-c', str(p/'mosq.conf')], stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        publisher = None; consumer = None
        errors = []; telemetry_sub = threading.Event(); status_sub = threading.Event()
        class Handler(logging.Handler):
            def emit(self, record):
                msg = record.getMessage()
                if 'Suscripción MQTT confirmada por SUBACK' in msg: telemetry_sub.set()
                if 'SUBACK de estado confirmado' in msg: status_sub.set()
        handler = Handler(); logging.getLogger().addHandler(handler)
        try:
            for _ in range(100):
                if broker.poll() is not None: raise RuntimeError('El broker aislado no inició')
                try:
                    with socket.create_connection(('127.0.0.1', port), timeout=.1): break
                except OSError: time.sleep(.1)
            else: raise RuntimeError('Puerto aislado no disponible')
            for k, v in {'MQTT_MODE':'secure', 'MQTT_HOST':'localhost', 'MQTT_PORT':port, 'MQTT_USERNAME':'prueba',
                         'MQTT_PASSWORD':'temporal-aislada', 'MQTT_CA_FILE':str(p/'ca.crt'), 'MQTT_TOPIC':TEMA,
                         'MQTT_DEVICE':EMISOR, 'MQTT_DEVICE_PREFIX':PREFIJO}.items(): setattr(settings, k, v)
            def consume():
                try: Command()._consumir('iic-prueba-aislada', 2, 1, False, 3, 45, True, ESTADO)
                except Exception as exc: errors.append(repr(exc))
            consumer = threading.Thread(target=consume); consumer.start()
            assert telemetry_sub.wait(15) and status_sub.wait(15), 'SUBACK ausente'
            publisher = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='esp-aislada', protocol=mqtt.MQTTv311)
            publisher.username_pw_set('prueba', 'temporal-aislada'); publisher.tls_set(ca_certs=str(p/'ca.crt'), tls_version=ssl.PROTOCOL_TLS_CLIENT)
            boot = uuid.uuid4().hex; now = int(time.time())
            offline = {'version':1, 'simulado':True, 'dispositivo':EMISOR, 'boot_id':boot, 'estado':'OFFLINE'}
            publisher.will_set(ESTADO, json.dumps(offline), qos=1, retain=True)
            publisher.connect('localhost', port); publisher.loop_start()
            diagnostics = dict.fromkeys(('temperatura','humedad','iluminacion','movimiento'), 'ok')
            status = {**offline, 'estado':'ONLINE', 'emision_unix':now, 'captura_unix':now,
                      'secuencia_telemetria':1, 'captura_telemetria_unix':now, 'estado_lecturas':diagnostics}
            info=publisher.publish(ESTADO, json.dumps(status), qos=1, retain=True); info.wait_for_publish(10)
            assert info.is_published(), 'Estado sin PUBACK'
            esperar(lambda: EstadoEstacionOficina.objects.filter(ubicacion_id=1, estado='ONLINE').exists(), 'Estado no guardado')
            paquete = {'version':3, 'simulado':True, 'dispositivo':EMISOR, 'boot_id':boot, 'secuencia':1,
                'tiempo_ms':5000, 'captura_unix':now, 'lecturas':{'temperatura':27,'humedad':56,'iluminacion':70,'movimiento':1},
                'estado_lecturas':diagnostics, 'buzzer_activo':False}
            info=publisher.publish(TEMA, json.dumps(paquete), qos=1); info.wait_for_publish(10)
            assert info.is_published(), 'Telemetría sin PUBACK'
            req = RequestFactory().get('/iot-ambiental/smart-office/datos/', HTTP_HOST='localhost')
            req.user = SimpleNamespace(is_authenticated=True, is_active=True, is_superuser=True, is_staff=True,
                perfil=SimpleNamespace(activo=True, rol='administrador', acceso_interno_autorizado=True))
            esperar(lambda: MedicionAmbiental.objects.count() == 4, 'Mediciones iniciales ausentes')
            def dashboard():
                with patch.dict(os.environ, {'SMART_OFFICE_ESTADO_HABILITADO':'1'}): return json.loads(smart_office_datos(req).content)
            data=dashboard()
            assert data['conexion_mqtt']=='ONLINE' and all(s['estado_sensor']=='EN_VIVO' for s in data['sensores'])
            publisher._sock.shutdown(socket.SHUT_RDWR); publisher._sock.close(); publisher.loop_stop(); publisher = None
            esperar(lambda: EstadoEstacionOficina.objects.filter(ubicacion_id=1, estado='OFFLINE').exists(), 'LWT OFFLINE ausente')
            assert dashboard()['conexion_mqtt']=='OFFLINE'
            boot2=uuid.uuid4().hex; now2=int(time.time())
            publisher = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='esp-aislada-reconexion', protocol=mqtt.MQTTv311)
            publisher.username_pw_set('prueba', 'temporal-aislada'); publisher.tls_set(ca_certs=str(p/'ca.crt'), tls_version=ssl.PROTOCOL_TLS_CLIENT)
            publisher.connect('localhost', port); publisher.loop_start()
            status.update(boot_id=boot2, emision_unix=now2, captura_unix=now2, captura_telemetria_unix=now2)
            publisher.publish(ESTADO, json.dumps(status), qos=1).wait_for_publish(10)
            esperar(lambda: EstadoEstacionOficina.objects.filter(ubicacion_id=1, estado='ONLINE', boot_id=boot2).exists(), 'Reconexión ONLINE ausente')
            paquete.update(boot_id=boot2, captura_unix=now2); paquete['lecturas']['temperatura']=29
            payload=json.dumps(paquete)
            publisher.publish(TEMA, payload, qos=1).wait_for_publish(10)
            publisher.publish(TEMA, payload, qos=1).wait_for_publish(10)
            consumer.join(20); assert not consumer.is_alive() and not errors, errors
            assert MedicionAmbiental.objects.count() == 8
            assert before == list(DispositivoIoT.objects.order_by('id').values())
            data=dashboard()
            assert data['conexion_mqtt']=='ONLINE' and all(s['estado_sensor']=='EN_VIVO' for s in data['sensores'])
            assert data['sensores'][0]['ultima']['valor']=='29.000'
            print('APROBADO: TLS, SUBACK, QoS 1, LWT, reconexión, ocho mediciones, deduplicación y dashboard en aislamiento')
        finally:
            if publisher: publisher.disconnect(); publisher.loop_stop()
            if consumer and consumer.is_alive(): consumer.join(35)
            logging.getLogger().removeHandler(handler)
            broker.terminate(); broker.wait(timeout=10)


if __name__ == '__main__': ejecutar()
