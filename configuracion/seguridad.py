"""Políticas dinámicas de contraseña, bloqueo y auditoría del ERP."""
from contextvars import ContextVar
from datetime import timedelta

from django.contrib.auth.signals import user_logged_in
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AuditEvent, LoginAttempt
from .servicios import obtener_configuracion, obtener_preferencias


INICIO_SESION = "_iic_sesion_inicio"
ULTIMA_ACTIVIDAD = "_iic_sesion_actividad"
peticion_auditoria = ContextVar("iic_peticion_auditoria", default=None)


class ConfiguredPasswordValidator:
    """Lee la política vigente al validar, incluso si cambió en este proceso."""

    def validate(self, password, user=None):
        configuracion = obtener_configuracion("seguridad")
        errores = []
        if len(password) < configuracion.minimo_caracteres:
            errores.append(ValidationError(
                "La contraseña debe tener al menos %(minimo)s caracteres.",
                code="password_too_short", params={"minimo": configuracion.minimo_caracteres},
            ))
        if configuracion.requerir_numeros and not any(letra.isdigit() for letra in password):
            errores.append(ValidationError("La contraseña debe incluir al menos un número.", code="password_number_required"))
        if configuracion.requerir_simbolos and not any(not letra.isalnum() and not letra.isspace() for letra in password):
            errores.append(ValidationError("La contraseña debe incluir al menos un símbolo.", code="password_symbol_required"))
        if errores:
            raise ValidationError(errores)

    def get_help_text(self):
        configuracion = obtener_configuracion("seguridad")
        reglas = [f"Debe tener al menos {configuracion.minimo_caracteres} caracteres"]
        if configuracion.requerir_numeros:
            reglas.append("incluir un número")
        if configuracion.requerir_simbolos:
            reglas.append("incluir un símbolo")
        return ", ".join(reglas) + "."


def clave_intento(request):
    """No persiste correos, contraseñas ni direcciones IP en el contador."""
    identificador = request.POST.get("username", "").strip().casefold()
    # El identificador funciona entre IP y sesiones; cambiar de red no evita
    # el bloqueo. Para formularios vacíos se usa la conexión, nunca X-Forwarded-For.
    valor = "cuenta:" + identificador if identificador else "conexion:" + request.META.get("REMOTE_ADDR", "")
    return salted_hmac("iic.login.attempt", valor, algorithm="sha256").hexdigest()


def bloqueo_vigente(clave, ahora=None):
    ahora = ahora or timezone.now()
    return LoginAttempt.objects.filter(clave=clave, bloqueado_hasta__gt=ahora).values_list("bloqueado_hasta", flat=True).first()


def registrar_intento_fallido(clave, configuracion, ahora=None):
    """La fila bloqueada serializa incrementos en PostgreSQL entre workers."""
    ahora = ahora or timezone.now()
    with transaction.atomic():
        intento, _ = LoginAttempt.objects.select_for_update().get_or_create(clave=clave)
        if intento.bloqueado_hasta:
            if intento.bloqueado_hasta > ahora:
                return intento
            intento.intentos = 0
            intento.bloqueado_hasta = None
        intento.intentos += 1
        if intento.intentos >= configuracion.intentos_maximos:
            intento.bloqueado_hasta = ahora + timedelta(minutes=configuracion.bloqueo_minutos)
        intento.save(update_fields=["intentos", "bloqueado_hasta"])
        return intento


def iniciar_reloj_sesion(request, configuracion=None):
    configuracion = configuracion or obtener_configuracion("seguridad")
    ahora = timezone.now().timestamp()
    request.session[INICIO_SESION] = ahora
    request.session[ULTIMA_ACTIVIDAD] = ahora
    request.session.set_expiry(max(1, configuracion.sesion_minutos * 60))


def destino_inicial(usuario):
    preferencia = obtener_preferencias(usuario)
    if preferencia.vista_inicial == "proyectos":
        return reverse("lista_proyectos")
    dashboard = reverse("dashboard")
    return dashboard + "?modulo=asistente" if preferencia.vista_inicial == "asistente" else dashboard


def _recurso(request):
    resolucion = getattr(request, "resolver_match", None)
    # La plantilla de la ruta conserva <token>/<uid> como marcadores y evita
    # almacenar credenciales de restablecimiento o parámetros de consulta.
    return str(getattr(resolucion, "route", None) or request.path)[:200]


def registrar_auditoria(request, accion, configuracion=None):
    configuracion = configuracion or obtener_configuracion("seguridad")
    habilitado = {
        "login": configuracion.auditar_login,
        "cambio": configuracion.auditar_cambios,
        "eliminacion": configuracion.auditar_eliminaciones,
    }.get(accion, False)
    if not habilitado or not getattr(getattr(request, "user", None), "is_authenticated", False):
        return
    AuditEvent.objects.create(
        usuario=request.user, accion=accion, recurso=_recurso(request),
        detalle="Inicio de sesión correcto." if accion == "login" else f"Operación registrada mediante {request.method}.",
    )


def _login_correcto(sender, request, user, **kwargs):
    if request is None:
        return
    request._config_login_exitoso = True
    configuracion = getattr(request, "configuracion_seguridad", None) or obtener_configuracion("seguridad")
    iniciar_reloj_sesion(request, configuracion)
    if request.method == "POST":
        LoginAttempt.objects.filter(clave=clave_intento(request)).delete()
    registrar_auditoria(request, "login", configuracion)


def _marcar_mutacion(sender, accion):
    request = peticion_auditoria.get()
    if request is None or request.method != "POST" or not getattr(request.user, "is_authenticated", False):
        return
    if sender._meta.label_lower in {"configuracion.auditevent", "configuracion.loginattempt", "configuracion.notification", "sessions.session", "admin.logentry"}:
        return
    resolucion = getattr(request, "resolver_match", None)
    if getattr(resolucion, "url_name", "") in {"login", "logout"}:
        return
    request._config_acciones_auditoria.add(accion)


def _guardar(sender, raw=False, **kwargs):
    if not raw:
        _marcar_mutacion(sender, "cambio")


def _eliminar(sender, **kwargs):
    _marcar_mutacion(sender, "eliminacion")


def registrar_senales():
    """Idempotente para AppConfig.ready, WSGI/ASGI y pruebas aisladas."""
    user_logged_in.connect(_login_correcto, dispatch_uid="iic.configuracion.login", weak=False)
    post_save.connect(_guardar, dispatch_uid="iic.configuracion.auditoria.save", weak=False)
    post_delete.connect(_eliminar, dispatch_uid="iic.configuracion.auditoria.delete", weak=False)
