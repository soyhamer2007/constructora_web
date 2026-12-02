"""Hora de los informes de IIC, independiente de la zona global de Django."""
from zoneinfo import ZoneInfo

from django.utils import timezone


ZONA_REPORTES = ZoneInfo('America/Lima')


def instante_reporte():
    return timezone.now().astimezone(ZONA_REPORTES)
