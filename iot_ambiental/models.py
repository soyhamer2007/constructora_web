from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from .services.validacion import validar_unidad, validar_valor


class TipoSensor(models.TextChoices):
    TEMPERATURA = "TEMPERATURA", "Temperatura"
    HUMEDAD = "HUMEDAD", "Humedad relativa"
    PM25 = "PM25", "PM2.5"
    PM10 = "PM10", "PM10"
    RUIDO = "RUIDO", "Ruido"
    ILUMINACION = "ILUMINACION", "Iluminación"
    MOVIMIENTO = "MOVIMIENTO", "Movimiento"


class ZonaProyecto(models.Model):
    proyecto = models.ForeignKey("proyectos.Proyecto", on_delete=models.PROTECT, related_name="zonas_ambientales")
    nombre = models.CharField(max_length=150)
    codigo = models.SlugField(max_length=80)
    descripcion = models.TextField(blank=True)
    activa = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["proyecto_id", "nombre", "pk"]
        constraints = [models.UniqueConstraint(fields=["proyecto", "codigo"], name="iot_zona_codigo_por_proyecto")]

    def clean(self):
        super().clean()
        if self.pk:
            anterior = type(self).objects.filter(pk=self.pk).values_list("proyecto_id", flat=True).first()
            if anterior and anterior != self.proyecto_id and (self.dispositivos.exists() or self.reglas_ambientales.exists()):
                raise ValidationError({"proyecto": "No se puede trasladar una zona con dispositivos o reglas."})

    def __str__(self):
        return f"{self.proyecto} · {self.nombre}"

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class UbicacionOficina(models.Model):
    nombre = models.CharField(max_length=150)
    codigo = models.SlugField(max_length=80, unique=True)
    descripcion = models.TextField(blank=True)
    activa = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nombre", "pk"]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class EstadoEstacionOficina(models.Model):
    """Presencia observada por una suscripción de estado sin sesión persistente."""
    ubicacion = models.OneToOneField(UbicacionOficina, on_delete=models.PROTECT, related_name='estado_estacion')
    emisor = models.CharField(max_length=100)
    boot_id = models.CharField(max_length=32)
    estado = models.CharField(max_length=16)
    recibido = models.DateTimeField()
    datos = models.JSONField(default=dict)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(estado__in=['ONLINE', 'OFFLINE']),
                                              name='iot_estacion_estado_valido')]


class PaqueteOficina(models.Model):
    """Huella transaccional de un paquete, incluso cuando ninguna lectura es válida."""
    identificador = models.UUIDField(unique=True)
    ubicacion = models.ForeignKey(UbicacionOficina, on_delete=models.PROTECT)
    huella = models.CharField(max_length=64)
    recibido = models.DateTimeField(default=timezone.now)


def validar_ubicacion_exclusiva(instancia):
    if (instancia.zona_id is None) == (instancia.ubicacion_oficina_id is None):
        raise ValidationError("Seleccione exactamente una zona de proyecto o una ubicación de oficina.")


class DispositivoIoT(models.Model):
    class Estado(models.TextChoices):
        ACTIVO = "ACTIVO", "Activo"
        INACTIVO = "INACTIVO", "Inactivo"
        MANTENIMIENTO = "MANTENIMIENTO", "Mantenimiento"
        DESCONECTADO = "DESCONECTADO", "Desconectado"

    zona = models.ForeignKey(ZonaProyecto, on_delete=models.PROTECT, related_name="dispositivos", null=True, blank=True)
    ubicacion_oficina = models.ForeignKey(UbicacionOficina, on_delete=models.PROTECT,
                                          related_name="dispositivos", null=True, blank=True)
    codigo = models.SlugField(max_length=100, unique=True)
    nombre = models.CharField(max_length=150)
    tipo_sensor = models.CharField(max_length=15, choices=TipoSensor.choices)
    unidad_medida = models.CharField(max_length=12)
    estado = models.CharField(max_length=15, choices=Estado.choices, default=Estado.ACTIVO)
    origen = models.CharField(max_length=12, default="SIMULADO", editable=False)
    intervalo_segundos = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    ultima_comunicacion = models.DateTimeField(null=True, blank=True, editable=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["codigo"]
        constraints = [
            models.CheckConstraint(condition=Q(origen="SIMULADO"), name="iot_dispositivo_simulado"),
            models.CheckConstraint(condition=Q(intervalo_segundos__gte=1), name="iot_intervalo_positivo"),
            models.CheckConstraint(condition=Q(tipo_sensor__in=TipoSensor.values), name="iot_dispositivo_tipo_valido"),
            models.CheckConstraint(condition=Q(estado__in=["ACTIVO", "INACTIVO", "MANTENIMIENTO", "DESCONECTADO"]), name="iot_dispositivo_estado_valido"),
            models.CheckConstraint(condition=(Q(zona__isnull=False, ubicacion_oficina__isnull=True) | Q(zona__isnull=True, ubicacion_oficina__isnull=False)), name="iot_disp_ubicacion_exclusiva"),
        ]
        indexes = [models.Index(fields=["zona", "tipo_sensor", "estado"], name="iot_disp_zona_tipo_estado"),
                   models.Index(fields=["ubicacion_oficina", "tipo_sensor", "estado"], name="iot_disp_ofic_tipo_estado")]

    def clean(self):
        super().clean()
        validar_ubicacion_exclusiva(self)
        if self.origen != "SIMULADO":
            raise ValidationError({"origen": "Solo se admiten dispositivos simulados."})
        if self.tipo_sensor and self.unidad_medida:
            try:
                validar_unidad(self.tipo_sensor, self.unidad_medida)
            except ValidationError as exc:
                raise ValidationError({"unidad_medida": exc.messages}) from exc
        if self.pk:
            anterior = type(self).objects.filter(pk=self.pk).values("zona_id", "ubicacion_oficina_id", "tipo_sensor", "unidad_medida").first()
            if anterior and self.mediciones.exists() and any(
                anterior[campo] != getattr(self, campo) for campo in ("zona_id", "ubicacion_oficina_id", "tipo_sensor", "unidad_medida")
            ):
                raise ValidationError("No se puede cambiar la zona, tipo o unidad de un dispositivo con historial.")

    def __str__(self):
        return f"{self.nombre} ({self.codigo}, simulado)"

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class MedicionAmbiental(models.Model):
    dispositivo = models.ForeignKey(DispositivoIoT, on_delete=models.PROTECT, related_name="mediciones")
    identificador_evento = models.UUIDField(unique=True)
    valor = models.DecimalField(max_digits=12, decimal_places=3)
    unidad_medida = models.CharField(max_length=12)
    fecha_medicion = models.DateTimeField()
    fecha_recepcion = models.DateTimeField(default=timezone.now, editable=False)
    origen_dato = models.CharField(max_length=12, default="SIMULADO", editable=False)
    metadatos = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-fecha_medicion", "-pk"]
        constraints = [models.CheckConstraint(condition=Q(origen_dato="SIMULADO"), name="iot_medicion_simulada")]
        indexes = [models.Index(fields=["dispositivo", "-fecha_medicion"], name="iot_med_disp_fecha")]

    def clean(self):
        super().clean()
        if self.origen_dato != "SIMULADO":
            raise ValidationError({"origen_dato": "Solo se admiten mediciones simuladas."})
        if self.fecha_medicion and timezone.is_naive(self.fecha_medicion):
            raise ValidationError({"fecha_medicion": "Indique una fecha con zona horaria."})
        if not isinstance(self.metadatos, dict):
            raise ValidationError({"metadatos": "Los metadatos deben ser un objeto JSON."})
        if self.dispositivo_id:
            try:
                validar_unidad(self.dispositivo.tipo_sensor, self.unidad_medida)
                validar_valor(self.dispositivo.tipo_sensor, self.valor)
            except ValidationError as exc:
                raise ValidationError({"valor": exc.messages}) from exc

    def __str__(self):
        return f"{self.dispositivo.codigo}: {self.valor} {self.unidad_medida} (simulado)"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Las mediciones históricas no se pueden modificar.")
        # La base de datos resuelve la unicidad ante inserciones concurrentes.
        self.full_clean(validate_unique=False, validate_constraints=False)
        return super().save(*args, **kwargs)


class ReglaAlertaAmbiental(models.Model):
    class Severidad(models.TextChoices):
        BAJA = "BAJA", "Baja"
        MEDIA = "MEDIA", "Media"
        ALTA = "ALTA", "Alta"
        CRITICA = "CRITICA", "Crítica"

    zona = models.ForeignKey(ZonaProyecto, on_delete=models.PROTECT, related_name="reglas_ambientales", null=True, blank=True)
    ubicacion_oficina = models.ForeignKey(UbicacionOficina, on_delete=models.PROTECT,
                                          related_name="reglas_ambientales", null=True, blank=True)
    tipo_sensor = models.CharField(max_length=15, choices=TipoSensor.choices)
    umbral_minimo = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    umbral_maximo = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    severidad = models.CharField(max_length=10, choices=Severidad.choices)
    activa = models.BooleanField(default=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(umbral_minimo__isnull=False) | Q(umbral_maximo__isnull=False), name="iot_regla_algun_umbral"),
            models.CheckConstraint(condition=Q(umbral_minimo__isnull=True) | Q(umbral_maximo__isnull=True) | Q(umbral_minimo__lte=F("umbral_maximo")), name="iot_regla_orden_umbrales"),
            models.CheckConstraint(condition=Q(tipo_sensor__in=TipoSensor.values), name="iot_regla_tipo_valido"),
            models.CheckConstraint(condition=Q(severidad__in=["BAJA", "MEDIA", "ALTA", "CRITICA"]), name="iot_regla_severidad_valida"),
            models.CheckConstraint(condition=(Q(zona__isnull=False, ubicacion_oficina__isnull=True) | Q(zona__isnull=True, ubicacion_oficina__isnull=False)), name="iot_regla_ubicacion_exclusiva"),
        ]
        indexes = [models.Index(fields=["zona", "tipo_sensor", "activa"], name="iot_regla_zona_tipo_activa"),
                   models.Index(fields=["ubicacion_oficina", "tipo_sensor", "activa"], name="iot_regla_ofic_tipo_activa")]

    def clean(self):
        super().clean()
        validar_ubicacion_exclusiva(self)
        if self.umbral_minimo is None and self.umbral_maximo is None:
            raise ValidationError("Configure al menos un umbral.")
        for campo in ("umbral_minimo", "umbral_maximo"):
            valor = getattr(self, campo)
            if valor is not None and self.tipo_sensor:
                try:
                    validar_valor(self.tipo_sensor, valor)
                except ValidationError as exc:
                    raise ValidationError({campo: exc.messages}) from exc
        if self.umbral_minimo is not None and self.umbral_maximo is not None and self.umbral_minimo > self.umbral_maximo:
            raise ValidationError("El umbral mínimo no puede superar al máximo.")
        if self.pk:
            anterior = type(self).objects.filter(pk=self.pk).values("zona_id", "ubicacion_oficina_id", "tipo_sensor").first()
            if anterior and self.alertas.exists() and any(
                anterior[campo] != getattr(self, campo) for campo in ("zona_id", "ubicacion_oficina_id", "tipo_sensor")
            ):
                raise ValidationError("No se puede cambiar la zona o tipo de una regla con alertas.")

    def __str__(self):
        return f"{self.zona if self.zona_id else self.ubicacion_oficina} · {self.get_tipo_sensor_display()}"

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class AlertaAmbiental(models.Model):
    class Estado(models.TextChoices):
        ACTIVA = "ACTIVA", "Activa"
        ATENDIDA = "ATENDIDA", "Atendida"
        RESUELTA = "RESUELTA", "Resuelta"

    regla = models.ForeignKey(ReglaAlertaAmbiental, on_delete=models.PROTECT, related_name="alertas")
    medicion = models.ForeignKey(MedicionAmbiental, on_delete=models.PROTECT, related_name="alertas")
    dispositivo = models.ForeignKey(DispositivoIoT, on_delete=models.PROTECT, related_name="alertas")
    severidad = models.CharField(max_length=10, choices=ReglaAlertaAmbiental.Severidad.choices)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ACTIVA)
    mensaje = models.TextField()
    fecha_deteccion = models.DateTimeField(default=timezone.now, editable=False)
    fecha_resolucion = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha_deteccion", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["regla", "medicion"], name="iot_alerta_unica_regla_medicion"),
            models.CheckConstraint(condition=Q(estado__in=["ACTIVA", "ATENDIDA", "RESUELTA"]), name="iot_alerta_estado_valido"),
            models.CheckConstraint(condition=Q(severidad__in=["BAJA", "MEDIA", "ALTA", "CRITICA"]), name="iot_alerta_severidad_valida"),
        ]
        indexes = [models.Index(fields=["estado", "-fecha_deteccion"], name="iot_alerta_estado_fecha")]

    def clean(self):
        super().clean()
        if self.medicion_id and self.dispositivo_id and self.medicion.dispositivo_id != self.dispositivo_id:
            raise ValidationError("La medición no pertenece al dispositivo indicado.")
        if self.regla_id and self.dispositivo_id and (
            self.regla.zona_id != self.dispositivo.zona_id
            or self.regla.ubicacion_oficina_id != self.dispositivo.ubicacion_oficina_id
            or self.regla.tipo_sensor != self.dispositivo.tipo_sensor
        ):
            raise ValidationError("La regla no corresponde a la zona y tipo del dispositivo.")
        if self.estado == self.Estado.RESUELTA and not self.fecha_resolucion:
            raise ValidationError({"fecha_resolucion": "Indique la fecha de resolución."})
        if self.estado != self.Estado.RESUELTA and self.fecha_resolucion:
            raise ValidationError({"fecha_resolucion": "Solo las alertas resueltas tienen fecha de resolución."})

    def __str__(self):
        return f"{self.dispositivo.codigo} · {self.get_estado_display()}"
