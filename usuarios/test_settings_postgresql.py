"""Pruebas PostgreSQL en una base nueva y aislada por ejecución."""
import uuid
from config.settings import *  # noqa: F403

DATABASES['default']['TEST'] = {'NAME': 'test_iic_acceso_' + uuid.uuid4().hex[:12]}
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
GEMINI_API_KEY = ''
GEMINI_MODEL = ''
GEMINI_CHAT_MODEL = ''
GEMINI_CHAT_FALLBACK_MODEL = ''
