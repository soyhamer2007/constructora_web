from datetime import timedelta

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import CodigoVerificacion, PerfilUsuario, SolicitudRegistro
from usuarios.testing import crear_perfil_aprobado


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AutenticacionRegistroTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(
            username='admin',
            email='admin@iicingenieros.com',
            password='ClaveSegura123!',
        )
        crear_perfil_aprobado(
            usuario=self.usuario,
            rol='administrador',
            activo=True,
        )

    def test_login_con_email_y_contrasena_autorizado(self):
        respuesta = self.client.post(reverse('login'), {
            'username': 'admin@iicingenieros.com',
            'password': 'ClaveSegura123!',
        })

        self.assertRedirects(respuesta, reverse('dashboard'))
        self.assertTrue('_auth_user_id' in self.client.session)

    def test_registro_envia_codigo_y_verifica_correo(self):
        respuesta = self.client.post(reverse('registro'), {
            'nombre_completo': 'Nuevo Usuario',
            'email': 'nuevo@iicingenieros.com',
            'password1': 'NuevaClaveSegura123!A',
            'password2': 'NuevaClaveSegura123!A',
        })

        self.assertRedirects(respuesta, reverse('verificar_codigo'))
        self.assertEqual(len(mail.outbox), 1)

        usuario = User.objects.get(email='nuevo@iicingenieros.com')
        self.assertFalse(usuario.is_active)
        self.assertFalse(usuario.perfil.activo)
        self.assertNotEqual(usuario.username, 'nuevo@iicingenieros.com')
        self.assertTrue(SolicitudRegistro.objects.filter(usuario=usuario, estado='pendiente_verificacion').exists())

        codigo = CodigoVerificacion.objects.get(usuario=usuario)
        respuesta = self.client.post(reverse('verificar_codigo'), {'codigo': codigo.codigo})

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Correo verificado correctamente')
        self.assertTrue(SolicitudRegistro.objects.get(usuario=usuario).correo_verificado)
        self.assertEqual(SolicitudRegistro.objects.get(usuario=usuario).estado, 'pendiente_aprobacion')
        self.assertFalse(User.objects.get(pk=usuario.pk).is_active)

    def test_reenvio_de_codigo_invalida_el_anterior_y_aplica_espera(self):
        self.client.post(reverse('registro'), {
            'nombre_completo': 'Usuario Reenvio',
            'email': 'reenvio@iicingenieros.com',
            'password1': 'NuevaClaveSegura123!A',
            'password2': 'NuevaClaveSegura123!A',
        })

        usuario = User.objects.get(email='reenvio@iicingenieros.com')
        codigo_original = CodigoVerificacion.objects.get(usuario=usuario)

        respuesta = self.client.post(reverse('reenviar_codigo'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Puedes solicitar otro código en 60 segundos')

        CodigoVerificacion.objects.filter(pk=codigo_original.pk).update(fecha_creacion=timezone.now() - timedelta(seconds=61))
        session = self.client.session
        session['ultimo_codigo_enviado'] = (timezone.now() - timedelta(seconds=61)).isoformat()
        session.save()

        respuesta = self.client.post(reverse('reenviar_codigo'))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(CodigoVerificacion.objects.filter(usuario=usuario).count(), 2)
        self.assertEqual(CodigoVerificacion.objects.filter(usuario=usuario, usado=True).count(), 1)
        self.assertNotEqual(CodigoVerificacion.objects.filter(usuario=usuario).latest('fecha_creacion').codigo, codigo_original.codigo)
