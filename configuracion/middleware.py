"""Aplica las políticas del centro de configuración sin alterar las vistas."""
import math
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect, render
from django.http import HttpResponseForbidden
from django.urls import reverse
from django.utils import timezone

from .seguridad import (
    INICIO_SESION, ULTIMA_ACTIVIDAD, bloqueo_vigente, clave_intento,
    destino_inicial, iniciar_reloj_sesion, peticion_auditoria, registrar_auditoria,
    registrar_intento_fallido, registrar_senales,
)
from .servicios import obtener_configuracion, obtener_preferencias
from usuarios.permisos import cuenta_habilitada


class SeguridadConfiguracionMiddleware:
    sync_capable = True
    async_capable = False

    def __init__(self, get_response):
        self.get_response = get_response
        registrar_senales()   

    def __call__(self, request):
        request.configuracion_seguridad = obtener_configuracion("seguridad")
        request._config_acciones_auditoria = set()
        token = peticion_auditoria.set(request)
        try: 
            if request.user.is_authenticated:
                if not cuenta_habilitada(request.user):
                    logout(request)
                    messages.error(request, 'Tu cuenta no está habilitada para acceder. Contacta al administrador.', fail_silently=True)
                    return HttpResponseForbidden('Tu cuenta no está habilitada. Vuelve al inicio de sesión o contacta al administrador.')
                preferencias = obtener_preferencias(request.user)
                try:
                    timezone.activate(ZoneInfo(preferencias.zona_horaria))
                except (ZoneInfoNotFoundError, ValueError, TypeError):
                    timezone.activate(ZoneInfo("America/Lima"))
                if self._sesion_caducada(request):
                    logout(request)
                    messages.info(request, "La sesión ha caducado. Inicie sesión nuevamente.", fail_silently=True)
                    return redirect("login")
            respuesta = self.get_response(request)
            return self._finalizar(request, respuesta)
        finally:
            peticion_auditoria.reset(token)
            timezone.deactivate()

    def _sesion_caducada(self, request):
        ahora = timezone.now().timestamp()
        duracion = max(1, request.configuracion_seguridad.sesion_minutos * 60)
        inicio = request.session.get(INICIO_SESION)
        ultima = request.session.get(ULTIMA_ACTIVIDAD)
        if inicio is None and ultima is None:
            # Compatibilidad con sesiones anteriores a la instalación del módulo.
            iniciar_reloj_sesion(request, request.configuracion_seguridad)
            return False
        if any(not isinstance(valor, (int, float)) or not math.isfinite(valor)
               or valor > ahora + 60 for valor in (inicio, ultima)):
            return True
        if ahora - inicio >= duracion or ahora - ultima >= duracion:
            return True
        request.session[ULTIMA_ACTIVIDAD] = ahora
        # Mantiene un límite absoluto aunque se renueve la actividad en cada GET.
        request.session.set_expiry(max(1, math.ceil(duracion - (ahora - inicio))))
        return False

    def process_view(self, request, view_func, view_args, view_kwargs):
        resolucion = getattr(request, "resolver_match", None)
        if request.method != "POST" or getattr(resolucion, "url_name", "") != "login":
            return None
        request._config_login_intento = clave_intento(request)
        hasta = bloqueo_vigente(request._config_login_intento)
        if hasta:
            respuesta = render(request, "login.html", {
                "error": "Demasiados intentos de acceso. Espere unos minutos antes de intentarlo nuevamente."
            }, status=429)
            respuesta["Retry-After"] = str(max(1, math.ceil((hasta - timezone.now()).total_seconds())))
            return respuesta
        return None

    def _finalizar(self, request, respuesta):
        clave = getattr(request, "_config_login_intento", None)
        correcto = getattr(request, "_config_login_exitoso", False)
        if clave and not correcto and respuesta.status_code == 200:
            registrar_intento_fallido(clave, request.configuracion_seguridad)
        if correcto and respuesta.status_code in {302, 303} and respuesta.get("Location") == reverse("dashboard"):
            respuesta["Location"] = destino_inicial(request.user)
        if request.method == "POST" and 200 <= respuesta.status_code < 400 and not correcto:
            explicita = getattr(request, "auditoria_accion", None)
            if explicita in {"cambio", "eliminacion"}:
                request._config_acciones_auditoria.add(explicita)
            for accion in sorted(request._config_acciones_auditoria):
                registrar_auditoria(request, accion, request.configuracion_seguridad)
        return respuesta
