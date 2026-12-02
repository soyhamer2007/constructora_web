"""Pruebas de las políticas en peticiones reales y en validación Django."""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.http import HttpResponse, HttpResponseRedirect
from django.test import Client, TestCase, override_settings
from django.urls import include, path, reverse
from django.utils import timezone

from usuarios.models import PerfilUsuario
from .models import AuditEvent, LoginAttempt, SecurityConfiguration, SystemConfiguration, UserPreference
from .seguridad import (
    ConfiguredPasswordValidator, INICIO_SESION, ULTIMA_ACTIVIDAD,
    peticion_auditoria,
)
from usuarios.testing import crear_perfil_aprobado


def _consulta(request):
    return HttpResponse(timezone.get_current_timezone_name())


def _cambio(request, token=None):
    usuario = get_user_model().objects.get(pk=request.user.pk)
    usuario.first_name = "Actualizado"
    usuario.save(update_fields=["first_name"])
    return HttpResponseRedirect("/seguridad/prueba/consulta/")


def _eliminacion(request):
    UserPreference.objects.filter(usuario=request.user).delete()
    return HttpResponse(status=204)


def _fallo(request):
    return HttpResponse("Formulario inválido", status=200)


def _excepcion(request):
    raise RuntimeError("Fallo de prueba")


urlpatterns = [
    path("seguridad/prueba/consulta/", _consulta, name="seguridad_consulta"),
    path("seguridad/prueba/cambio/", _cambio, name="seguridad_cambio"),
    path("seguridad/prueba/token/<str:token>/", _cambio, name="seguridad_token"),
    path("seguridad/prueba/eliminacion/", _eliminacion, name="seguridad_eliminacion"),
    path("seguridad/prueba/fallo/", _fallo, name="seguridad_fallo"),
    path("seguridad/prueba/excepcion/", _excepcion, name="seguridad_excepcion"),
    path("", include("config.urls")),
]


_MIDDLEWARE = [nombre for nombre in settings.MIDDLEWARE
               if nombre != "configuracion.middleware.SeguridadConfiguracionMiddleware"]
_MIDDLEWARE.append("configuracion.middleware.SeguridadConfiguracionMiddleware")


@override_settings(ROOT_URLCONF=__name__, MIDDLEWARE=_MIDDLEWARE)
class SeguridadMiddlewareTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sistema = SystemConfiguration.objects.create(pk=1)
        cls.configuracion = SecurityConfiguration.objects.create(sistema=sistema, intentos_maximos=3)
        cls.usuario = get_user_model().objects.create_user(
            username="seguridad", email="seguridad@example.com", password="ClaveSegura123!",
        )
        crear_perfil_aprobado(usuario=cls.usuario, rol="administrador", activo=True)

    def login(self, password="ClaveSegura123!", email="seguridad@example.com", cliente=None):
        return (cliente or self.client).post(reverse("login"), {"username": email, "password": password})

    def test_login_original_audita_sin_secretos_y_fija_reloj(self):
        respuesta = self.login()
        self.assertRedirects(respuesta, reverse("dashboard"), fetch_redirect_response=False)
        self.assertIn(INICIO_SESION, self.client.session)
        self.assertIn(ULTIMA_ACTIVIDAD, self.client.session)
        evento = AuditEvent.objects.get(accion="login")
        self.assertEqual(evento.usuario, self.usuario)
        self.assertNotIn("ClaveSegura", evento.detalle + evento.recurso)
        self.assertNotIn(self.usuario.email, evento.detalle + evento.recurso)

    def test_bloqueo_tras_fallos_persiste_entre_sesiones_y_no_guarda_correo(self):
        for _ in range(3):
            self.assertEqual(self.login(password="incorrecta").status_code, 200)
        intento = LoginAttempt.objects.get()
        self.assertEqual(intento.intentos, 3)
        self.assertEqual(len(intento.clave), 64)
        self.assertNotIn("seguridad", intento.clave)
        respuesta = self.login(cliente=Client(), email="SEGURIDAD@example.com")
        self.assertEqual(respuesta.status_code, 429)
        self.assertGreater(int(respuesta["Retry-After"]), 0)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_cuenta_inexistente_tambien_se_bloquea_sin_revelar_registro(self):
        for _ in range(3):
            self.login(password="incorrecta", email="desconocido@example.com")
        self.assertEqual(self.login(email="desconocido@example.com").status_code, 429)

    def test_login_correcto_limpia_contador_y_bloqueo_caduca(self):
        self.login(password="incorrecta")
        self.login()
        self.assertFalse(LoginAttempt.objects.exists())
        self.client.logout()
        for _ in range(3):
            self.login(password="incorrecta")
        LoginAttempt.objects.update(bloqueado_hasta=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.login().status_code, 302)
        self.assertFalse(LoginAttempt.objects.exists())

    def test_csrf_rechazado_no_incrementa_contador(self):
        cliente = Client(enforce_csrf_checks=True)
        self.assertEqual(self.login(password="incorrecta", cliente=cliente).status_code, 403)
        self.assertFalse(LoginAttempt.objects.exists())

    def test_caducidad_absoluta_aunque_exista_actividad_reciente(self):
        self.client.force_login(self.usuario)
        sesion = self.client.session
        sesion[INICIO_SESION] = (timezone.now() - timedelta(minutes=31)).timestamp()
        sesion[ULTIMA_ACTIVIDAD] = timezone.now().timestamp()
        sesion.save()
        respuesta = self.client.get(reverse("seguridad_consulta"))
        self.assertRedirects(respuesta, reverse("login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_caducidad_por_inactividad_y_configuracion_actual(self):
        self.client.force_login(self.usuario)
        SecurityConfiguration.objects.update(sesion_minutos=5)
        sesion = self.client.session
        sesion[INICIO_SESION] = timezone.now().timestamp()
        sesion[ULTIMA_ACTIVIDAD] = (timezone.now() - timedelta(minutes=6)).timestamp()
        sesion.save()
        self.assertEqual(self.client.get(reverse("seguridad_consulta")).status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sesiones_anteriores_adoptan_reloj_sin_desconectar(self):
        self.client.force_login(self.usuario)
        sesion = self.client.session
        sesion.pop(INICIO_SESION, None)
        sesion.pop(ULTIMA_ACTIVIDAD, None)
        sesion.save()
        self.assertEqual(self.client.get(reverse("seguridad_consulta")).status_code, 200)
        self.assertIn(INICIO_SESION, self.client.session)

    def test_zona_horaria_se_activa_solo_dentro_peticion(self):
        self.client.force_login(self.usuario)
        respuesta = self.client.get(reverse("seguridad_consulta"))
        self.assertContains(respuesta, "America/Lima")
        self.assertEqual(timezone.get_current_timezone_name(), settings.TIME_ZONE)
        self.assertIsNone(peticion_auditoria.get())

    def test_vista_inicial_proyectos_y_asistente(self):
        preferencia = UserPreference.objects.create(usuario=self.usuario, vista_inicial="proyectos")
        self.assertEqual(self.login()["Location"], reverse("lista_proyectos"))
        self.client.logout()
        preferencia.vista_inicial = "asistente"
        preferencia.save(update_fields=["vista_inicial"])
        self.assertEqual(self.login()["Location"], reverse("dashboard") + "?modulo=asistente")

    def test_audita_mutaciones_post_y_eliminaciones_sin_datos_enviados(self):
        self.client.force_login(self.usuario)
        UserPreference.objects.create(usuario=self.usuario)
        AuditEvent.objects.all().delete()
        self.client.post(reverse("seguridad_cambio") + "?password=secreto", {"password": "MuySecreta!", "token": "privado"})
        cambio = AuditEvent.objects.get(accion="cambio")
        self.assertEqual(cambio.recurso, "seguridad/prueba/cambio/")
        self.assertNotIn("secreto", cambio.detalle + cambio.recurso)
        self.assertNotIn("MuySecreta", cambio.detalle + cambio.recurso)
        self.client.post(reverse("seguridad_eliminacion"))
        self.assertEqual(AuditEvent.objects.filter(accion="eliminacion").count(), 1)

    def test_get_y_post_sin_mutacion_no_crean_auditoria(self):
        self.client.force_login(self.usuario)
        AuditEvent.objects.all().delete()
        self.client.get(reverse("seguridad_cambio"))
        self.client.post(reverse("seguridad_consulta"))
        self.client.post(reverse("seguridad_fallo"))
        self.assertFalse(AuditEvent.objects.exists())

    def test_auditoria_conserva_marcador_de_token_no_valor_secreto(self):
        self.client.force_login(self.usuario)
        AuditEvent.objects.all().delete()
        self.client.post(reverse("seguridad_token", args=["credencial-privada"]))
        evento = AuditEvent.objects.get()
        self.assertIn("<str:token>", evento.recurso)
        self.assertNotIn("credencial-privada", evento.recurso)

    def test_interruptores_de_auditoria_tienen_efecto(self):
        SecurityConfiguration.objects.update(auditar_login=False, auditar_cambios=False, auditar_eliminaciones=False)
        self.login()
        UserPreference.objects.create(usuario=self.usuario)
        self.client.post(reverse("seguridad_cambio"))
        self.client.post(reverse("seguridad_eliminacion"))
        self.assertFalse(AuditEvent.objects.exists())

    def test_excepciones_limpian_contexto_de_peticion_y_zona(self):
        self.client.force_login(self.usuario)
        with self.assertRaises(RuntimeError):
            self.client.get(reverse("seguridad_excepcion"))
        self.assertIsNone(peticion_auditoria.get())
        self.assertEqual(timezone.get_current_timezone_name(), settings.TIME_ZONE)


class PasswordPolicyTests(TestCase):
    def setUp(self):
        sistema = SystemConfiguration.objects.create(pk=1)
        self.configuracion = SecurityConfiguration.objects.create(
            sistema=sistema, minimo_caracteres=12, requerir_numeros=True, requerir_simbolos=True,
        )

    def test_validador_dinamico_acumula_reglas(self):
        validador = ConfiguredPasswordValidator()
        with self.assertRaises(ValidationError) as error:
            validador.validate("corta")
        self.assertEqual(len(error.exception.error_list), 3)
        validador.validate("ClaveLarga123!")
        self.configuracion.minimo_caracteres = 20
        self.configuracion.save(update_fields=["minimo_caracteres"])
        with self.assertRaises(ValidationError):
            validador.validate("ClaveLarga123!")

    def test_espacio_no_cuenta_como_simbolo(self):
        with self.assertRaisesMessage(ValidationError, "símbolo"):
            ConfiguredPasswordValidator().validate("Clave larga 123")

    @override_settings(AUTH_PASSWORD_VALIDATORS=[{"NAME": "configuracion.seguridad.ConfiguredPasswordValidator"}])
    def test_integracion_validate_password_y_ayuda(self):
        with self.assertRaises(ValidationError):
            validate_password("SoloLetrasLargas")
        validate_password("ClaveLarga123!")
        self.assertIn("12", ConfiguredPasswordValidator().get_help_text())
