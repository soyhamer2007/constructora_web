"""Ejecución acotada del consumidor para la primera prueba autorizada."""
import os
import subprocess
import sys

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from iot_ambiental.services.configuracion_mqtt import validar_configuracion, version_contrato


def ejecutar_acotado(comando):
    # El hijo deja de admitir mensajes al vencer el plazo y termina la transacción en curso.
    return subprocess.run(comando, check=False)


class Command(BaseCommand):
    help = 'Ejecuta el consumidor durante un máximo de diez entregas o cinco minutos.'

    def handle(self, *args, **options):
        if os.getenv('DJANGO_SETTINGS_MODULE') != 'config.settings':
            raise CommandError('La prueba requiere config.settings.')
        db = settings.DATABASES['default']
        if db['ENGINE'] != 'django.db.backends.postgresql' or db['NAME'] != 'constructora_db':
            raise CommandError('La prueba requiere PostgreSQL y constructora_db.')
        try:
            if version_contrato() != 2 or validar_configuracion() != 1:
                raise CommandError('La prueba requiere contrato V2 y oficina 1.')
        except ImproperlyConfigured as exc:
            raise CommandError(str(exc)) from exc
        esperado = {
            'MQTT_MODE': 'secure', 'MQTT_HOST': 'localhost', 'MQTT_PORT': 8883,
            'MQTT_TOPIC': 'iic/smart-office/oficina-1/esp32-smart-office-01/telemetria',
            'MQTT_DEVICE': 'ESP32-SMART-OFFICE-01',
            'MQTT_DEVICE_PREFIX': 'esp32-smart-office-01', 'MQTT_USERNAME': 'django_iic',
        }
        if any(getattr(settings, nombre) != valor for nombre, valor in esperado.items()):
            raise CommandError('La configuración MQTT no coincide con la estación autorizada.')
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('SET TRANSACTION READ ONLY')
                cursor.execute('SELECT current_database()')
                if cursor.fetchone()[0] != 'constructora_db':
                    raise CommandError('La base PostgreSQL conectada no es constructora_db.')
        comando = [sys.executable, '-B', str(settings.BASE_DIR / 'manage.py'),
                   'consumir_mqtt_ambiental', '--recuperar-bd',
                   '--max-paquetes', '10', '--duracion-segundos', '300',
                   '--prueba-conservar-dispositivos']
        resultado = ejecutar_acotado(comando)
        if resultado.returncode:
            raise CommandError(f'El consumidor terminó con código {resultado.returncode}.')
