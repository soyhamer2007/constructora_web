"""Añade únicamente los permisos del desafío a los dos roles existentes.

La contraseña administrativa se entrega por IIC_MQTT_ADMIN_PASSWORD en el
proceso. No se escribe en disco ni se pasa como argumento de línea de órdenes.
Sin --aplicar solo consulta los roles y muestra el plan.
"""
import argparse
import json
import os
import queue
import threading
from pathlib import Path

import paho.mqtt.client as mqtt

TOPICO = 'iic/smart-office/oficina-1/esp32-smart-office-01/desafio'
CONTROL = '$CONTROL/dynamic-security/v1'
RESPONSE = CONTROL + '/response'
REGLAS = (('iic_django_read', 'publishClientSend'),
          ('iic_esp32_publish', 'subscribeLiteral'),
          ('iic_esp32_publish', 'publishClientReceive'))


def ejecutar(aplicar=False):
    password = os.environ.get('IIC_MQTT_ADMIN_PASSWORD')
    base = Path(os.environ['LOCALAPPDATA']) / 'IIC-Smart-Office' / 'broker-private'
    if not password or not (base / 'ca.crt').is_file():
        raise RuntimeError('Falta la credencial administrativa protegida o la CA local.')
    listo = threading.Event(); respuestas = queue.Queue(); errores = []
    cliente = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='iic-config-desafio-' + os.urandom(6).hex())
    cliente.username_pw_set('iic_admin', password)
    cliente.tls_set(ca_certs=str(base / 'ca.crt'))

    def conectado(cli, userdata, flags, reason, props):
        if reason.is_failure:
            errores.append('Autenticación administrativa rechazada.')
            listo.set()
        else:
            rc, _ = cli.subscribe(RESPONSE, qos=1)
            if rc != mqtt.MQTT_ERR_SUCCESS:
                errores.append('No se pudo solicitar la respuesta administrativa.')
                listo.set()

    def suscrito(cli, userdata, mid, reasons, props):
        if not reasons or any(r.is_failure for r in reasons):
            errores.append('Suscripción administrativa rechazada.')
        listo.set()

    def mensaje(cli, userdata, msg):
        try: respuestas.put(json.loads(msg.payload))
        except (ValueError, UnicodeError): errores.append('Respuesta administrativa inválida.')

    cliente.on_connect = conectado
    cliente.on_subscribe = suscrito
    cliente.on_message = mensaje
    cliente.connect('localhost', 8883, keepalive=30)
    cliente.loop_start()

    def comando(datos):
        info = cliente.publish(CONTROL, json.dumps({'commands': [datos]}), qos=1)
        info.wait_for_publish(timeout=10)
        if not info.is_published(): raise RuntimeError('No se pudo enviar el comando al broker.')
        try: respuesta = respuestas.get(timeout=10)
        except queue.Empty as exc: raise RuntimeError('No llegó respuesta del broker.') from exc
        elementos = respuesta.get('responses', [])
        if len(elementos) != 1 or elementos[0].get('command') != datos['command']:
            raise RuntimeError('Respuesta inesperada del broker.')
        if elementos[0].get('error'):
            raise RuntimeError('El broker rechazó el comando: ' + str(elementos[0]['error']))
        return elementos[0]

    def rol(nombre):
        respuesta = comando({'command': 'getRole', 'rolename': nombre})
        valor = respuesta.get('data', {}).get('role')
        if not isinstance(valor, dict) or valor.get('rolename') != nombre:
            raise RuntimeError('No se pudo verificar el rol ' + nombre)
        return valor

    añadidas = []
    try:
        if not listo.wait(10) or errores: raise RuntimeError(errores[0] if errores else 'Sin conexión administrativa.')
        roles = {nombre: rol(nombre) for nombre in {r[0] for r in REGLAS}}
        faltantes = []
        for nombre, tipo in REGLAS:
            coincidencias = [a for a in roles[nombre].get('acls', [])
                             if a.get('acltype') == tipo and a.get('topic') == TOPICO]
            if any(a.get('allow') is not True for a in coincidencias):
                raise RuntimeError('Existe una regla contraria; no se modificó.')
            if not coincidencias: faltantes.append((nombre, tipo))
        if not aplicar:
            print('Reglas exactas pendientes:', len(faltantes))
            for nombre, tipo in faltantes: print(nombre, tipo, TOPICO)
            return
        try:
            for nombre, tipo in faltantes:
                comando({'command':'addRoleACL', 'rolename':nombre, 'acltype':tipo,
                         'topic':TOPICO, 'priority':0, 'allow':True})
                añadidas.append((nombre, tipo))
            roles = {nombre: rol(nombre) for nombre in {r[0] for r in REGLAS}}
            for nombre, tipo in REGLAS:
                if not any(a.get('acltype') == tipo and a.get('topic') == TOPICO and a.get('allow') is True
                           for a in roles[nombre].get('acls', [])):
                    raise RuntimeError('No se pudo verificar una regla aplicada.')
        except Exception:
            for nombre, tipo in reversed(añadidas):
                try: comando({'command':'removeRoleACL', 'rolename':nombre, 'acltype':tipo, 'topic':TOPICO})
                except Exception as exc: print('No se pudo revertir una regla:', nombre, tipo, str(exc))
            raise
        print('Permisos del desafío verificados para los dos roles existentes.')
    finally:
        cliente.disconnect()
        cliente.loop_stop()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--aplicar', action='store_true')
    ejecutar(parser.parse_args().aplicar)
