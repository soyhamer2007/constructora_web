from pathlib import Path
from uuid import uuid4
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from django.db import models


def ruta_logo(instance, filename):
    return f'empresa/{uuid4().hex}{Path(filename).suffix.lower()}'


def formatos_imagen():
    return ['jpg', 'png', 'webp']


def tipos_reportes():
    return ['general', 'financiero', 'avance', 'materiales']


class SystemConfiguration(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    nombre_sistema = models.CharField('Nombre del sistema', max_length=100, default='Gestión de construcción')
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name='configuracion_un_sistema')]

    def __str__(self):
        return self.nombre_sistema


class ConfiguracionSeccion(models.Model):
    sistema = models.OneToOneField(SystemConfiguration, on_delete=models.CASCADE, primary_key=True, default=1)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class CompanyConfiguration(ConfiguracionSeccion):
    nombre_comercial = models.CharField('Nombre comercial', max_length=120, default='IIC INGENIEROS')
    razon_social = models.CharField('Razón social', max_length=180, blank=True)
    ruc = models.CharField('RUC', max_length=11, blank=True, validators=[RegexValidator(r'^\d{11}$', 'El RUC debe tener 11 dígitos.')])
    direccion = models.CharField('Dirección', max_length=240, blank=True)
    telefono = models.CharField('Teléfono', max_length=30, blank=True)
    correo = models.EmailField('Correo empresarial', blank=True)
    logo = models.ImageField('Logo de la empresa', upload_to=ruta_logo, blank=True)


class ProjectConfiguration(ConfiguracionSeccion):
    desviacion_amarilla = models.PositiveSmallIntegerField('Desviación amarilla (puntos porcentuales)', default=10, validators=[MinValueValidator(1), MaxValueValidator(100)], help_text='Diferencia entre el avance registrado y el esperado por las fechas programadas.')
    retraso_critico_dias = models.PositiveSmallIntegerField('Retraso crítico (días)', default=7, validators=[MinValueValidator(1), MaxValueValidator(365)])


class InventoryConfiguration(ConfiguracionSeccion):
    stock_minimo_global = models.DecimalField('Stock mínimo global', max_digits=10, decimal_places=2, default=5, validators=[MinValueValidator(0)], help_text='Umbral de alerta complementario al mínimo individual de cada material.')
    permitir_negativos = models.BooleanField('Permitir existencias negativas', default=False)
    requerir_aprobacion = models.BooleanField('Requerir aprobación para salidas', default=False)
    registrar_responsable = models.BooleanField('Registrar responsable del movimiento', default=True)


class FinancialConfiguration(ConfiguracionSeccion):
    moneda = models.CharField('Moneda', max_length=3, choices=[('PEN', 'Soles — S/')], default='PEN')
    decimales = models.PositiveSmallIntegerField('Decimales', choices=[(2, '2 decimales')], default=2, help_text='Coincide con la precisión de los importes registrados en el sistema.')
    umbral_presupuesto = models.PositiveSmallIntegerField('Alerta de presupuesto utilizado (%)', default=90, validators=[MinValueValidator(1), MaxValueValidator(100)])


class NotificationConfiguration(ConfiguracionSeccion):
    stock_bajo = models.BooleanField('Stock bajo', default=True)
    nuevo_gasto = models.BooleanField('Nuevo gasto registrado', default=True)
    retraso_proyecto = models.BooleanField('Retraso de proyecto', default=True)
    nueva_evidencia = models.BooleanField('Nueva evidencia de obra', default=True)
    alerta_ia = models.BooleanField('Nueva alerta IA', default=True)
    incidencia_pendiente = models.BooleanField('Incidencias pendientes', default=True)
    presupuesto_excedido = models.BooleanField('Alertas de presupuesto', default=True)
    solicitud_material = models.BooleanField('Solicitudes de material pendientes', default=True)
    dentro_sistema = models.BooleanField('Notificaciones dentro del sistema', default=True)
    correo_electronico = models.BooleanField('Notificaciones por correo electrónico', default=False, help_text='Los mensajes se envían desde la cola de notificaciones a los administradores activos.')


class AIConfiguration(ConfiguracionSeccion):
    habilitado = models.BooleanField('Activar asistente IA', default=True)
    nivel_respuesta = models.CharField('Nivel de respuesta', max_length=15, choices=[('basico', 'Básico'), ('detallado', 'Detallado'), ('ejecutivo', 'Ejecutivo')], default='detallado')
    alertas_automaticas = models.BooleanField('Generar alertas automáticamente', default=False)
    analisis_financiero = models.BooleanField('Generar análisis financiero', default=False)
    evaluacion_riesgos = models.BooleanField('Generar evaluación de riesgos', default=False)
    frecuencia = models.CharField('Frecuencia', max_length=10, choices=[('diario', 'Diaria'), ('semanal', 'Semanal')], default='diario')


class SecurityConfiguration(ConfiguracionSeccion):
    sesion_minutos = models.PositiveSmallIntegerField('Tiempo máximo de sesión (minutos)', default=30, validators=[MinValueValidator(5), MaxValueValidator(1440)])
    minimo_caracteres = models.PositiveSmallIntegerField('Longitud mínima de contraseña', default=8, validators=[MinValueValidator(8), MaxValueValidator(128)])
    requerir_numeros = models.BooleanField('Requerir números', default=False)
    requerir_simbolos = models.BooleanField('Requerir símbolos', default=False)
    intentos_maximos = models.PositiveSmallIntegerField('Intentos fallidos antes de bloqueo', default=5, validators=[MinValueValidator(3), MaxValueValidator(20)])
    bloqueo_minutos = models.PositiveSmallIntegerField('Duración del bloqueo (minutos)', default=15, validators=[MinValueValidator(1), MaxValueValidator(1440)])
    auditar_login = models.BooleanField('Registrar inicios de sesión', default=True)
    auditar_cambios = models.BooleanField('Registrar cambios', default=True)
    auditar_eliminaciones = models.BooleanField('Registrar eliminaciones', default=True)


class ReportConfiguration(ConfiguracionSeccion):
    encabezado = models.CharField('Encabezado de reportes', max_length=180, default='Sistema Integral de Gestión de Proyectos')
    pie_pagina = models.CharField('Pie de página', max_length=200, default='IIC INGENIEROS · Documento de gestión interna')
    mostrar_logo = models.BooleanField('Mostrar logo empresarial', default=True)
    tipos_habilitados = models.JSONField('Reportes PDF disponibles', default=tipos_reportes)


class EvidenceConfiguration(ConfiguracionSeccion):
    tamano_maximo_mb = models.PositiveSmallIntegerField('Tamaño máximo de imagen (MB)', default=8, validators=[MinValueValidator(1), MaxValueValidator(8)], help_text='El límite de seguridad del almacenamiento actual es 8 MB.')
    formatos = models.JSONField('Formatos de imagen', default=formatos_imagen)


class UserPreference(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='preferencia_erp')
    menu_compacto = models.BooleanField('Menú compacto', default=False)
    tablas_compactas = models.BooleanField('Tablas compactas', default=False)
    filas_por_pagina = models.PositiveSmallIntegerField('Registros por página', choices=[(10, '10'), (25, '25'), (50, '50')], default=10)
    tema = models.CharField('Tema', max_length=12, choices=[('claro', 'Claro'), ('oscuro', 'Oscuro'), ('automatico', 'Automático')], default='claro')
    idioma = models.CharField('Idioma', max_length=5, choices=[('es', 'Español')], default='es')
    formato_fecha = models.CharField('Formato de fecha', max_length=12, choices=[('DD/MM/YYYY', 'DD/MM/YYYY')], default='DD/MM/YYYY')
    zona_horaria = models.CharField('Zona horaria', max_length=40, choices=[('America/Lima', 'Perú — Lima')], default='America/Lima')
    vista_inicial = models.CharField('Vista inicial', max_length=15, choices=[('dashboard', 'Dashboard'), ('proyectos', 'Proyectos'), ('asistente', 'Asistente IA')], default='dashboard')
    actualizado_en = models.DateTimeField(auto_now=True)


class CatalogOption(models.Model):
    sistema = models.ForeignKey(SystemConfiguration, on_delete=models.CASCADE, default=1)
    ambito = models.CharField(max_length=15, choices=[('proyectos', 'Estados de proyecto'), ('finanzas', 'Categorías de gasto'), ('evidencias', 'Categorías de evidencia')])
    codigo = models.SlugField('Código estable', max_length=20, help_text='Código único; no se modifica después de crearlo.')
    nombre = models.CharField('Nombre', max_length=80)
    activo = models.BooleanField('Activo', default=True)
    orden = models.PositiveSmallIntegerField('Orden', default=0)

    class Meta:
        ordering = ['orden', 'pk']
        constraints = [models.UniqueConstraint(fields=['sistema', 'ambito', 'codigo'], name='configuracion_catalogo_codigo')]


class Notification(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notificaciones_erp')
    tipo = models.CharField(max_length=30)
    titulo = models.CharField(max_length=160)
    mensaje = models.TextField()
    prioridad = models.CharField(max_length=10, default='media', choices=[
        ('baja', 'Baja'), ('media', 'Media'), ('alta', 'Alta'), ('critica', 'Crítica'),
    ])
    enlace = models.CharField(max_length=300, blank=True)
    clave_evento = models.CharField(max_length=160, null=True, blank=True)
    leida = models.BooleanField(default=False)
    enviar_correo = models.BooleanField(default=False)
    enviada_en = models.DateTimeField(null=True, blank=True)
    intentos_envio = models.PositiveSmallIntegerField(default=0)
    error_envio = models.CharField(max_length=300, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creado_en', '-pk']
        indexes = [models.Index(fields=['usuario', 'leida'], name='config_notif_usuario_leida')]
        constraints = [models.UniqueConstraint(
            fields=['usuario', 'clave_evento'], name='config_notificacion_evento_unico',
        )]

    def clean(self):
        super().clean()
        if self.enlace and (not self.enlace.startswith('/') or self.enlace.startswith('//')
                            or '\\' in self.enlace):
            raise ValidationError({'enlace': 'El destino debe ser una ruta interna del sistema.'})


class AuditEvent(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    accion = models.CharField(max_length=20)
    recurso = models.CharField(max_length=200)
    detalle = models.CharField(max_length=500, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creado_en', '-pk']


class LoginAttempt(models.Model):
    clave = models.CharField(max_length=64, unique=True)
    intentos = models.PositiveIntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)


class MovementControl(models.Model):
    movimiento = models.OneToOneField('materiales.MovimientoMaterial', on_delete=models.CASCADE, null=True, blank=True)
    material = models.ForeignKey('materiales.Material', on_delete=models.PROTECT)
    proyecto = models.ForeignKey('proyectos.Proyecto', on_delete=models.PROTECT, null=True, blank=True)
    solicitado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='movimientos_solicitados')
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='movimientos_responsable')
    aprobado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='movimientos_aprobados')
    tipo = models.CharField(max_length=10, choices=[('entrada', 'Entrada'), ('salida', 'Salida')])
    cantidad = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    fecha = models.DateField()
    observaciones = models.TextField(blank=True)
    estado = models.CharField(max_length=10, default='pendiente', choices=[('pendiente', 'Pendiente'), ('aprobado', 'Aprobado'), ('rechazado', 'Rechazado')])
    creado_en = models.DateTimeField(auto_now_add=True)


class AnalysisRun(models.Model):
    proyecto = models.ForeignKey('proyectos.Proyecto', on_delete=models.CASCADE)
    periodo = models.DateField()
    tipo = models.CharField(max_length=20)
    resultado = models.JSONField(default=dict)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['proyecto', 'periodo', 'tipo'], name='config_analisis_periodo_unico')]
