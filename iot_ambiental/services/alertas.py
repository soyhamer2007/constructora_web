"""Reglas configurables del prototipo: no son límites legales."""
from django.db import transaction
from django.db.models import Q

from iot_ambiental.models import AlertaAmbiental, ReglaAlertaAmbiental


@transaction.atomic
def evaluar_reglas(medicion):
    dispositivo = medicion.dispositivo
    reglas = ReglaAlertaAmbiental.objects.filter(
        zona_id=dispositivo.zona_id, ubicacion_oficina_id=dispositivo.ubicacion_oficina_id,
        tipo_sensor=dispositivo.tipo_sensor, activa=True,
    ).filter(Q(umbral_minimo__gt=medicion.valor) | Q(umbral_maximo__lt=medicion.valor))
    alertas = []
    for regla in reglas:
        alerta, _ = AlertaAmbiental.objects.get_or_create(
            regla=regla, medicion=medicion,
            defaults={"dispositivo": dispositivo, "severidad": regla.severidad,
                      "mensaje": (f"Medición simulada {medicion.valor} {medicion.unidad_medida} "
                                  f"fuera del umbral del prototipo: mínimo {regla.umbral_minimo if regla.umbral_minimo is not None else 'sin definir'}, "
                                  f"máximo {regla.umbral_maximo if regla.umbral_maximo is not None else 'sin definir'} {medicion.unidad_medida}.")},
        )
        alertas.append(alerta)
    return alertas
