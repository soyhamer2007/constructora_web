"""Registro transaccional de eventos simulados, sin transporte MQTT."""
import uuid
import json

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from iot_ambiental.models import DispositivoIoT, MedicionAmbiental
from .alertas import evaluar_reglas
from .validacion import validar_unidad, validar_valor


def identificar_dispositivo(codigo):
    if not isinstance(codigo, str) or not codigo or len(codigo) > 100:
        raise ValidationError("Código de dispositivo inválido.")
    dispositivo = DispositivoIoT.objects.select_related("zona", "zona__proyecto", "ubicacion_oficina").filter(codigo=codigo).first()
    if dispositivo is None:
        raise ValidationError("El dispositivo no está registrado.")
    return dispositivo


@transaction.atomic
def registrar_medicion(*, codigo_dispositivo, identificador_evento, valor, unidad_medida,
                       fecha_medicion, metadatos=None, actualizar_comunicacion=True):
    """Confirma el origen en servidor y rechaza reutilizar un UUID con otros datos.

    Esta función es interna; un futuro transporte debe autenticar y autorizar
    al emisor antes de llamarla. No recibe el origen desde el emisor.
    """
    if type(actualizar_comunicacion) is not bool:
        raise ValidationError('La opción de comunicación debe ser booleana.')
    try:
        evento = uuid.UUID(str(identificador_evento))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError({"identificador_evento": "Indique un UUID válido."})
    dispositivo = identificar_dispositivo(codigo_dispositivo)
    validar_unidad(dispositivo.tipo_sensor, unidad_medida)
    valor = validar_valor(dispositivo.tipo_sensor, valor)
    if not hasattr(fecha_medicion, "utcoffset") or timezone.is_naive(fecha_medicion):
        raise ValidationError({"fecha_medicion": "Indique una fecha con zona horaria."})
    if metadatos is None:
        metadatos = {}
    if not isinstance(metadatos, dict):
        raise ValidationError({"metadatos": "Los metadatos deben ser un objeto JSON."})
    try:
        serializados = json.dumps(metadatos, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise ValidationError({"metadatos": "Los metadatos deben contener JSON válido."})
    if len(serializados) > 8192:
        raise ValidationError({"metadatos": "Los metadatos no deben superar 8192 bytes."})
    datos = dict(dispositivo=dispositivo, identificador_evento=evento, valor=valor,
                 unidad_medida=unidad_medida, fecha_medicion=fecha_medicion,
                 origen_dato="SIMULADO", metadatos=metadatos)
    propuesta = MedicionAmbiental(**datos)
    # La unicidad se resuelve atómicamente en la base de datos.
    propuesta.full_clean(validate_unique=False, validate_constraints=False)
    existente = MedicionAmbiental.objects.filter(identificador_evento=evento).first()
    if existente:
        _verificar_repeticion(existente, propuesta)
        return existente, False
    ubicacion = dispositivo.zona if dispositivo.zona_id else dispositivo.ubicacion_oficina
    if dispositivo.estado != DispositivoIoT.Estado.ACTIVO or not ubicacion or not ubicacion.activa:
        raise ValidationError("El dispositivo o su ubicación no están activos para recibir mediciones.")
    medicion, creada = MedicionAmbiental.objects.get_or_create(
        identificador_evento=evento, defaults={k: v for k, v in datos.items() if k != "identificador_evento"})
    if not creada:
        _verificar_repeticion(medicion, propuesta)
        return medicion, False
    if actualizar_comunicacion:
        ahora = timezone.now()
        DispositivoIoT.objects.filter(pk=dispositivo.pk).filter(
            ultima_comunicacion__isnull=True).update(ultima_comunicacion=ahora)
        DispositivoIoT.objects.filter(pk=dispositivo.pk, ultima_comunicacion__lt=ahora).update(ultima_comunicacion=ahora)
    evaluar_reglas(medicion)
    return medicion, True


def _verificar_repeticion(existente, propuesta):
    campos = ("dispositivo_id", "valor", "unidad_medida", "fecha_medicion", "metadatos")
    if any(getattr(existente, campo) != getattr(propuesta, campo) for campo in campos):
        raise ValidationError({"identificador_evento": "El UUID ya pertenece a una medición diferente."})
