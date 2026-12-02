"""Configuración explícita para una base PostgreSQL de demostración separada."""
import os
from django.core.exceptions import ImproperlyConfigured
from .settings import *  # noqa: F403

demo_name = os.getenv('MQTT_DEMO_DB_NAME', '').strip()
if not demo_name or demo_name == DATABASES['default']['NAME']:  # noqa: F405
    raise ImproperlyConfigured('MQTT_DEMO_DB_NAME debe ser una base distinta de DB_NAME.')
DATABASES = {'default': dict(DATABASES['default'], NAME=demo_name)}  # noqa: F405
DATABASES['default']['USER'] = os.getenv('MQTT_DEMO_DB_USER') or DATABASES['default']['USER']
DATABASES['default']['PASSWORD'] = os.getenv('MQTT_DEMO_DB_PASSWORD') or DATABASES['default']['PASSWORD']
IOT_DEMO_ISOLATED_SETTINGS = True
