"""Rangos técnicos del prototipo; no representan límites legales ni alertas."""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError


SENSORES = {
    "TEMPERATURA": ("°C", Decimal("-50"), Decimal("80")),
    "HUMEDAD": ("%", Decimal("0"), Decimal("100")),
    "PM25": ("µg/m³", Decimal("0"), Decimal("5000")),
    "PM10": ("µg/m³", Decimal("0"), Decimal("5000")),
    "RUIDO": ("dB", Decimal("0"), Decimal("180")),
    "ILUMINACION": ("%", Decimal("0"), Decimal("100")),
    "MOVIMIENTO": ("estado", Decimal("0"), Decimal("1")),
}


def validar_unidad(tipo, unidad):
    especificacion = SENSORES.get(tipo)
    if especificacion is None:
        raise ValidationError("Tipo de sensor no reconocido.")
    if unidad != especificacion[0]:
        raise ValidationError(f"La unidad para {tipo} debe ser {especificacion[0]}.")


def validar_valor(tipo, valor):
    especificacion = SENSORES.get(tipo)
    if especificacion is None:
        raise ValidationError("Tipo de sensor no reconocido.")
    try:
        if isinstance(valor, (float, bool)):
            raise ValueError
        valor = Decimal(valor)
        if not valor.is_finite():
            raise ValueError
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("El valor debe ser un decimal finito, no un número binario.")
    _, minimo, maximo = especificacion
    if not minimo <= valor <= maximo:
        raise ValidationError(f"Valor fuera del rango técnico de {minimo} a {maximo}.")
    if tipo == "MOVIMIENTO" and valor not in (Decimal("0"), Decimal("1")):
        raise ValidationError("El movimiento debe ser 0 o 1.")
    return valor
