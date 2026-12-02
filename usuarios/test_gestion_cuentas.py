from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User, Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from configuracion.models import AuditEvent
from .models import PerfilUsuario, SolicitudRegistro, CodigoVerificacion
from .servicios import gestionar_cuenta, resolver_solicitud, verificar_correo
from .testing import crear_perfil_aprobado


class GestionCuentasTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin_bajas', password='Seguro123!A')
        crear_perfil_aprobado(usuario=self.admin, rol='administrador')
        self.empleado = User.objects.create_user('empleado', email='empleado@example.com', password='Seguro123!A')
        crear_perfil_aprobado(usuario=self.empleado, rol='supervisor')
        self.aprobada = SolicitudRegistro.objects.get(usuario=self.empleado)
        self.aprobada.fecha_revision = timezone.now() - timedelta(days=15)
        self.aprobada.revisado_por = self.admin
        self.aprobada.save()
        self.rechazado = User.objects.create_user('rechazado', is_active=False)
        PerfilUsuario.objects.create(usuario=self.rechazado)
        self.rechazada = SolicitudRegistro.objects.create(usuario=self.rechazado,
            nombre_completo='Cuenta rechazada', estado='rechazado', correo_verificado=True, motivo_rechazo='No autorizado')
        self.codigo = CodigoVerificacion.objects.create(usuario=self.rechazado, codigo='123456', expira=timezone.now()+timedelta(minutes=5))
        self.client.force_login(self.admin)

    def url(self, solicitud, accion):
        return reverse('gestionar_cuenta', args=[solicitud.pk, accion])

    def retirar(self, **extra):
        return gestionar_cuenta(solicitud_id=self.aprobada.pk, actor=self.admin,
                               accion='retirar', motivo='Fin de la relación laboral', **extra)

    def eliminar(self):
        return gestionar_cuenta(solicitud_id=self.rechazada.pk, actor=self.admin, accion='eliminar')

    def test_lista_muestra_acciones_correspondientes_y_protege_cuenta_propia(self):
        respuesta = self.client.get(reverse('solicitudes_acceso'))
        self.assertContains(respuesta, self.url(self.aprobada, 'retirar'))
        self.assertContains(respuesta, self.url(self.rechazada, 'eliminar'))
        self.assertNotContains(respuesta, self.url(self.aprobada, 'eliminar'))
        self.assertNotContains(respuesta, self.url(self.admin.solicitud_registro, 'retirar'))

    def test_get_solo_muestra_confirmacion(self):
        for solicitud, accion in [(self.aprobada, 'retirar'), (self.rechazada, 'eliminar')]:
            self.assertContains(self.client.get(self.url(solicitud, accion)), 'Confirmo esta acción')
            self.assertTrue(User.objects.filter(pk=solicitud.usuario_id).exists())
        self.aprobada.refresh_from_db()
        self.assertEqual(self.aprobada.estado, 'aprobado')

    def test_eliminar_rechazado_borra_cuenta_perfil_solicitud_y_codigos(self):
        pk = self.rechazado.pk
        self.assertRedirects(self.client.post(self.url(self.rechazada, 'eliminar'), {'confirmar':'on'}), reverse('solicitudes_acceso'))
        self.assertFalse(User.objects.filter(pk=pk).exists())
        self.assertFalse(PerfilUsuario.objects.filter(usuario_id=pk).exists())
        self.assertFalse(SolicitudRegistro.objects.filter(usuario_id=pk).exists())
        self.assertFalse(CodigoVerificacion.objects.filter(usuario_id=pk).exists())
        self.assertTrue(AuditEvent.objects.filter(usuario=self.admin, accion='eliminacion', detalle__contains=f'usuario #{pk}').exists())
        self.assertTrue(User.objects.filter(pk=self.empleado.pk).exists())

    def test_retirar_conserva_cuenta_historial_y_aprobacion(self):
        fecha_original = self.aprobada.fecha_revision
        evento = AuditEvent.objects.create(usuario=self.empleado, accion='cambio', recurso='/proyectos/')
        self.retirar()
        self.aprobada.refresh_from_db(); self.empleado.refresh_from_db(); evento.refresh_from_db()
        self.assertEqual(self.aprobada.estado, 'acceso_retirado')
        self.assertFalse(self.empleado.is_active)
        self.assertFalse(PerfilUsuario.objects.get(usuario=self.empleado).activo)
        self.assertEqual(self.aprobada.fecha_revision, fecha_original)
        self.assertEqual(self.aprobada.revisado_por, self.admin)
        self.assertEqual(self.aprobada.rol_asignado, 'supervisor')
        self.assertEqual(evento.usuario_id, self.empleado.pk)
        self.assertEqual(self.aprobada.acceso_retirado_por, self.admin)
        self.assertIsNotNone(self.aprobada.fecha_retiro_acceso)
        self.assertEqual(self.aprobada.motivo_retiro_acceso, 'Fin de la relación laboral')

    def test_post_retiro_y_detalle_del_motivo(self):
        respuesta = self.client.post(self.url(self.aprobada, 'retirar'), {'confirmar':'on','motivo':'Contrato finalizado'})
        self.assertRedirects(respuesta, reverse('solicitudes_acceso'))
        detalle = self.client.get(reverse('detalle_solicitud', args=[self.aprobada.pk]))
        self.assertContains(detalle, 'Contrato finalizado')
        self.assertContains(detalle, 'Acceso retirado')
        self.assertNotContains(detalle, self.url(self.aprobada, 'retirar'))

    def test_retiro_bloquea_sesion_previa_y_login(self):
        empleado = Client(); empleado.force_login(self.empleado)
        self.retirar()
        self.assertEqual(empleado.get(reverse('dashboard')).status_code, 302)
        nuevo = Client()
        nuevo.post(reverse('login'), {'username':self.empleado.email, 'password':'Seguro123!A'})
        self.assertNotIn('_auth_user_id', nuevo.session)

    def test_reactivar_banderas_no_restituye_acceso(self):
        self.retirar()
        User.objects.filter(pk=self.empleado.pk).update(is_active=True)
        PerfilUsuario.objects.filter(usuario=self.empleado).update(activo=True)
        cliente = Client(); cliente.force_login(User.objects.get(pk=self.empleado.pk))
        self.assertEqual(cliente.get(reverse('dashboard')).status_code, 403)

    def test_motivo_confirmacion_y_csrf_obligatorios(self):
        for datos in [{'motivo':'Fin de contrato'}, {'confirmar':'on'}, {'confirmar':'on','motivo':' '}]:
            self.assertEqual(self.client.post(self.url(self.aprobada, 'retirar'), datos).status_code, 400)
        self.assertEqual(self.client.post(self.url(self.rechazada, 'eliminar'), {}).status_code, 400)
        cliente = Client(enforce_csrf_checks=True); cliente.force_login(self.admin)
        self.assertEqual(cliente.post(self.url(self.rechazada, 'eliminar'), {'confirmar':'on'}).status_code, 403)
        self.aprobada.refresh_from_db(); self.assertEqual(self.aprobada.estado,'aprobado')

    def test_otros_roles_no_pueden_consultar_ni_ejecutar(self):
        for rol in ['gerente', 'supervisor', 'rrhh']:
            usuario = User.objects.create_user(rol)
            crear_perfil_aprobado(usuario=usuario, rol=rol)
            usuario.user_permissions.add(*Permission.objects.filter(content_type__app_label='usuarios'))
            cliente = Client(); cliente.force_login(usuario)
            for solicitud, accion in [(self.aprobada, 'retirar'), (self.rechazada, 'eliminar')]:
                self.assertEqual(cliente.get(self.url(solicitud, accion)).status_code, 403)
                self.assertEqual(cliente.post(self.url(solicitud, accion), {'confirmar':'on','motivo':'Fin'}).status_code, 403)
                with self.assertRaises(PermissionDenied):
                    gestionar_cuenta(solicitud_id=solicitud.pk, actor=usuario, accion=accion, motivo='Fin')

    def test_cuentas_protegidas_y_propia_no_pueden_darse_de_baja(self):
        with self.assertRaises(ValidationError):
            gestionar_cuenta(solicitud_id=self.admin.solicitud_registro.pk, actor=self.admin, accion='retirar', motivo='Fin')
        for campo in ['is_staff', 'is_superuser']:
            User.objects.filter(pk=self.empleado.pk).update(**{campo:True})
            with self.assertRaises(ValidationError): self.retirar()
            User.objects.filter(pk=self.empleado.pk).update(**{campo:False})
        PerfilUsuario.objects.filter(usuario=self.empleado).update(acceso_interno_autorizado=True)
        with self.assertRaises(ValidationError): self.retirar()

    def test_no_elimina_aprobados_ni_retira_rechazados(self):
        with self.assertRaises(ValidationError):
            gestionar_cuenta(solicitud_id=self.aprobada.pk, actor=self.admin, accion='eliminar')
        with self.assertRaises(ValidationError):
            gestionar_cuenta(solicitud_id=self.rechazada.pk, actor=self.admin, accion='retirar', motivo='Fin')

    def test_no_elimina_cuentas_con_actividad(self):
        evento = AuditEvent.objects.create(usuario=self.rechazado, accion='cambio', recurso='/trabajadores/')
        with self.assertRaises(ValidationError): self.eliminar()
        self.assertTrue(AuditEvent.objects.filter(pk=evento.pk, usuario=self.rechazado).exists())
        self.assertTrue(User.objects.filter(pk=self.rechazado.pk).exists())

    def test_no_elimina_cuenta_que_ya_inicio_sesion(self):
        User.objects.filter(pk=self.rechazado.pk).update(last_login=timezone.now())
        with self.assertRaises(ValidationError): self.eliminar()

    def test_retiro_invalida_codigos_y_no_se_puede_aprobar_de_nuevo(self):
        codigo = CodigoVerificacion.objects.create(usuario=self.empleado, codigo='444444', expira=timezone.now()+timedelta(minutes=5))
        self.retirar(); codigo.refresh_from_db(); self.assertTrue(codigo.usado)
        with self.assertRaises(ValidationError): verificar_correo(self.empleado.pk, codigo.codigo)
        with self.assertRaises(ValidationError):
            resolver_solicitud(solicitud_id=self.aprobada.pk, actor=self.admin, decision='aprobar', rol='supervisor')
        with self.assertRaises(ValidationError): self.retirar()

    def test_fallo_auditoria_revierte_retiro_y_eliminacion(self):
        with patch('usuarios.servicios.AuditEvent.objects.create', side_effect=RuntimeError('fallo')):
            with self.assertRaises(RuntimeError): self.retirar()
            with self.assertRaises(RuntimeError): self.eliminar()
        self.aprobada.refresh_from_db(); self.assertEqual(self.aprobada.estado,'aprobado')
        self.assertTrue(User.objects.get(pk=self.empleado.pk).is_active)
        self.assertTrue(User.objects.filter(pk=self.rechazado.pk).exists())

    def test_filtro_y_acciones_finales(self):
        self.retirar()
        respuesta = self.client.get(reverse('solicitudes_acceso'), {'estado':'acceso_retirado'})
        self.assertContains(respuesta, 'empleado@example.com')
        self.assertNotContains(respuesta, 'Cuenta rechazada')
        self.assertNotContains(respuesta, self.url(self.aprobada, 'retirar'))
