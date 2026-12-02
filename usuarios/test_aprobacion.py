from datetime import timedelta
from unittest.mock import patch
from smtplib import SMTPException

from django.contrib import admin
from django.contrib.auth.models import User, Permission
from django.core.exceptions import ValidationError, PermissionDenied
from django.test import TestCase, TransactionTestCase, Client, RequestFactory, override_settings
from django.db import connection, connections, close_old_connections
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.urls import reverse
from django.utils import timezone

from configuracion.models import AuditEvent
from .models import PerfilUsuario, SolicitudRegistro, CodigoVerificacion
from .permisos import cuenta_habilitada
from .servicios import resolver_solicitud, verificar_correo, emitir_codigo
from .testing import crear_perfil_aprobado


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AprobacionSeguraTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('administrador', password='ClaveSegura123!', email='admin@example.com')
        crear_perfil_aprobado(usuario=self.admin, rol='administrador')
        self.usuario = User.objects.create_user('solicitante', email='solicitante@example.com', password='ClaveSegura123!', is_active=False)
        PerfilUsuario.objects.create(usuario=self.usuario)
        self.solicitud = SolicitudRegistro.objects.create(usuario=self.usuario, nombre_completo='Solicitante', estado='pendiente_aprobacion', correo_verificado=True)

    def resolver(self, **datos):
        return resolver_solicitud(solicitud_id=self.solicitud.pk, actor=self.admin, **datos)

    def test_aprobar_asigna_rol_y_audita_sin_privilegios_django(self):
        self.resolver(decision='aprobar', rol='gerente')
        u = User.objects.get(pk=self.usuario.pk)
        self.assertTrue(cuenta_habilitada(u))
        self.assertEqual(u.perfil.rol, 'gerente')
        self.assertFalse(u.is_staff or u.is_superuser)
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.revisado_por, self.admin)
        self.assertEqual(self.solicitud.rol_asignado, 'gerente')
        self.assertIsNotNone(self.solicitud.fecha_revision)
        self.assertTrue(AuditEvent.objects.filter(usuario=self.admin, recurso=f'/usuarios/solicitudes/{self.solicitud.pk}/').exists())

    def test_rechazo_exige_motivo_y_desactiva(self):
        with self.assertRaises(ValidationError): self.resolver(decision='rechazar', motivo=' ')
        self.resolver(decision='rechazar', motivo='No corresponde a personal autorizado.')
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.estado, 'rechazado')
        self.assertEqual(self.solicitud.revisado_por, self.admin)
        self.assertFalse(cuenta_habilitada(User.objects.get(pk=self.usuario.pk)))
        self.assertFalse(PerfilUsuario.objects.get(usuario=self.usuario).activo)

    def test_no_aprueba_correo_sin_verificar(self):
        self.solicitud.correo_verificado = False
        self.solicitud.save()
        with self.assertRaises(ValidationError): self.resolver(decision='aprobar', rol='supervisor')

    def test_rol_vacio_o_inventado_no_se_asigna(self):
        for rol in ['', 'root', 'is_superuser']:
            with self.assertRaises(ValidationError): self.resolver(decision='aprobar', rol=rol)

    def test_decision_final_no_se_repite(self):
        self.resolver(decision='aprobar', rol='supervisor')
        for decision in ['aprobar', 'rechazar']:
            with self.assertRaises(ValidationError): self.resolver(decision=decision, rol='administrador', motivo='Cambio')

    def test_fallo_auditoria_revierte_toda_la_operacion(self):
        with patch('usuarios.servicios.AuditEvent.objects.create', side_effect=RuntimeError('fallo')):
            with self.assertRaises(RuntimeError): self.resolver(decision='aprobar', rol='supervisor')
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.estado, 'pendiente_aprobacion')
        self.assertFalse(User.objects.get(pk=self.usuario.pk).is_active)
        self.assertFalse(PerfilUsuario.objects.get(usuario=self.usuario).activo)

    def test_otros_roles_denegados_incluso_con_permisos_django(self):
        for rol in ['gerente', 'supervisor', 'rrhh']:
            u = User.objects.create_user(rol, is_staff=True)
            crear_perfil_aprobado(usuario=u, rol=rol)
            u.user_permissions.add(*Permission.objects.filter(content_type__app_label='usuarios'))
            self.client.force_login(u)
            for url in [reverse('solicitudes_acceso'), reverse('detalle_solicitud', args=[self.solicitud.pk]), '/admin/usuarios/solicitudregistro/']:
                self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(reverse('decidir_solicitud', args=[self.solicitud.pk]), {'decision':'aprobar','rol':'administrador','is_superuser':'1'}).status_code,403)
            with self.assertRaises(PermissionDenied): resolver_solicitud(solicitud_id=self.solicitud.pk, actor=u, decision='aprobar', rol='supervisor')

    def test_administrador_consulta_y_aprueba_por_post(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('solicitudes_acceso')), 'solicitante@example.com')
        self.assertContains(self.client.get(reverse('detalle_solicitud',args=[self.solicitud.pk])), 'Rol autorizado')
        url = reverse('decidir_solicitud', args=[self.solicitud.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {'decision':'aprobar','rol':'supervisor','is_staff':'1'}).status_code,302)
        self.assertFalse(User.objects.get(pk=self.usuario.pk).is_staff)

    def test_post_invalido_conserva_formulario(self):
        self.client.force_login(self.admin)
        url = reverse('decidir_solicitud', args=[self.solicitud.pk])
        for datos in [{'decision':'rechazar','motivo':''},{'decision':'aprobar','rol':'root'},{'decision':'borrar'}]:
            self.assertEqual(self.client.post(url, datos).status_code, 400)

    def test_csrf_obligatorio(self):
        client=Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(reverse('decidir_solicitud',args=[self.solicitud.pk]), {'decision':'aprobar','rol':'supervisor'}).status_code,403)

    def test_login_bloqueado_aunque_banderas_activas(self):
        User.objects.filter(pk=self.usuario.pk).update(is_active=True)
        PerfilUsuario.objects.filter(usuario=self.usuario).update(activo=True, rol='supervisor')
        self.client.post(reverse('login'), {'username':self.usuario.email,'password':'ClaveSegura123!'})
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_login_aprobado(self):
        self.resolver(decision='aprobar',rol='supervisor')
        self.assertEqual(self.client.post(reverse('login'), {'username':self.usuario.email,'password':'ClaveSegura123!'}).status_code,302)
        self.assertIn('_auth_user_id',self.client.session)

    def test_sesion_abierta_se_revoca(self):
        self.resolver(decision='aprobar',rol='supervisor')
        self.client.force_login(User.objects.get(pk=self.usuario.pk))
        SolicitudRegistro.objects.filter(pk=self.solicitud.pk).update(estado='rechazado')
        self.assertEqual(self.client.get(reverse('dashboard')).status_code,403)
        self.assertNotIn('_auth_user_id',self.client.session)

    def test_excepcion_interna_es_explicita_y_limitada(self):
        u=User.objects.create_superuser('interno','interno@example.com','ClaveSegura123!')
        p=PerfilUsuario.objects.create(usuario=u,rol='administrador',activo=True)
        self.assertFalse(cuenta_habilitada(User.objects.get(pk=u.pk)))
        p.acceso_interno_autorizado=True;p.save()
        self.assertTrue(cuenta_habilitada(User.objects.get(pk=u.pk)))
        self.assertEqual(self.client.post(reverse('login'),{'username':u.email,'password':'ClaveSegura123!'}).status_code,302)
        p.rol='rrhh';p.save()
        self.assertFalse(cuenta_habilitada(User.objects.get(pk=u.pk)))

    def test_staff_lector_no_tiene_acciones_ni_puede_invocarlas(self):
        self.admin.is_staff=True;self.admin.save()
        self.admin.user_permissions.add(Permission.objects.get(codename='view_solicitudregistro'))
        request=RequestFactory().get('/admin/usuarios/solicitudregistro/');request.user=self.admin
        ma=admin.site._registry[SolicitudRegistro]
        self.assertNotIn('aprobar_solicitudes',ma.get_actions(request))
        with self.assertRaises(PermissionDenied):ma.aprobar_solicitudes(request,SolicitudRegistro.objects.all())

    def test_admin_usuario_y_grupos_no_escalan_privilegios(self):
        self.admin.is_staff=True;self.admin.save()
        self.admin.user_permissions.add(*Permission.objects.filter(content_type__app_label='auth'))
        self.client.force_login(self.admin)
        for url in [f'/admin/auth/user/{self.admin.pk}/change/','/admin/auth/group/']:
            self.assertEqual(self.client.get(url).status_code,403)
            self.assertEqual(self.client.post(url,{'is_superuser':'1','is_staff':'1'}).status_code,403)

    def test_registro_ignora_privilegios_y_no_asigna_rol(self):
        response=self.client.post(reverse('registro'),{'nombre_completo':'Persona Nueva','email':'nueva@example.com','password1':'CimientoFuerte123!','password2':'CimientoFuerte123!','rol':'administrador','is_staff':'1','is_superuser':'1'})
        self.assertEqual(response.status_code,302)
        u=User.objects.get(email='nueva@example.com')
        self.assertEqual(u.perfil.rol,'')
        self.assertFalse(u.is_active or u.perfil.activo or u.is_staff or u.is_superuser)

    def test_error_de_correo_no_deja_cuenta_parcial(self):
        with patch('usuarios.views._enviar_codigo_verificacion',side_effect=SMTPException('fallo')):
            self.client.post(reverse('registro'),{'nombre_completo':'Persona Nueva','email':'error@example.com','password1':'CimientoFuerte123!','password2':'CimientoFuerte123!'})
        self.assertFalse(User.objects.filter(email='error@example.com').exists())

    def _pendiente_codigo(self):
        self.solicitud.estado='pendiente_verificacion';self.solicitud.correo_verificado=False;self.solicitud.save()
        return emitir_codigo(self.usuario.pk)

    def test_verificacion_correcta_e_incorrecta(self):
        codigo=self._pendiente_codigo()
        with self.assertRaises(ValidationError):verificar_correo(self.usuario.pk,'xxxxxx')
        verificar_correo(self.usuario.pk,codigo)
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.estado,'pendiente_aprobacion')
        self.assertFalse(User.objects.get(pk=self.usuario.pk).is_active)
        with self.assertRaises(ValidationError):verificar_correo(self.usuario.pk,codigo)

    def test_codigo_antiguo_no_revive_rechazados(self):
        codigo=self._pendiente_codigo()
        self.resolver(decision='rechazar',motivo='Solicitud no autorizada')
        with self.assertRaises(ValidationError):verificar_correo(self.usuario.pk,codigo)
        with self.assertRaises(ValidationError):emitir_codigo(self.usuario.pk,reenvio=True)
        self.solicitud.refresh_from_db();self.assertEqual(self.solicitud.estado,'rechazado')

    def test_codigo_antiguo_no_revierte_aprobacion(self):
        codigo=self._pendiente_codigo();verificar_correo(self.usuario.pk,codigo)
        self.resolver(decision='aprobar',rol='supervisor')
        with self.assertRaises(ValidationError):verificar_correo(self.usuario.pk,codigo)
        self.solicitud.refresh_from_db();self.assertEqual(self.solicitud.estado,'aprobado')

    def test_limite_de_intentos_y_vencimiento(self):
        codigo=self._pendiente_codigo()
        for _ in range(5):
            with self.assertRaises(ValidationError):verificar_correo(self.usuario.pk,'xxxxxx')
        with self.assertRaises(ValidationError):verificar_correo(self.usuario.pk,codigo)

    def test_codigo_vencido_no_verifica(self):
        codigo=self._pendiente_codigo()
        CodigoVerificacion.objects.filter(usuario=self.usuario).update(expira=timezone.now()-timedelta(seconds=1))
        with self.assertRaises(ValidationError):verificar_correo(self.usuario.pk,codigo)

    def test_codigo_no_se_expone_en_admin(self):
        codigo=self._pendiente_codigo()
        verificacion=CodigoVerificacion.objects.get(usuario=self.usuario)
        self.assertNotIn(codigo,str(verificacion))
        self.admin.is_staff=True;self.admin.is_superuser=True;self.admin.save()
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(f'/admin/usuarios/codigoverificacion/{verificacion.pk}/change/'),codigo)

    def test_detalle_historico_sin_revisor(self):
        self.solicitud.estado='aprobado';self.solicitud.save()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('detalle_solicitud',args=[self.solicitud.pk])), 'Registro anterior a la trazabilidad')

    def test_admin_login_no_omite_aprobacion(self):
        User.objects.filter(pk=self.usuario.pk).update(is_active=True,is_staff=True)
        PerfilUsuario.objects.filter(usuario=self.usuario).update(activo=True,rol='administrador')
        self.client.post('/admin/login/',{'username':self.usuario.username,'password':'ClaveSegura123!'})
        self.assertNotIn('_auth_user_id',self.client.session)

    def test_edicion_manual_admin_no_modifica_estado(self):
        self.admin.is_staff=True;self.admin.is_superuser=True;self.admin.save()
        self.client.force_login(self.admin)
        self.client.post(f'/admin/usuarios/solicitudregistro/{self.solicitud.pk}/change/',{'estado':'aprobado','correo_verificado':'1','_save':'Guardar'})
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.estado,'pendiente_aprobacion')
        self.client.post(f'/admin/auth/user/{self.usuario.pk}/change/',{'username':self.usuario.username,'is_active':'1','email':self.usuario.email,'_save':'Guardar'})
        self.assertFalse(User.objects.get(pk=self.usuario.pk).is_active)


class ConcurrenciaAprobacionTests(TransactionTestCase):
    def test_dos_decisiones_concurrentes_solo_confirman_una(self):
        if connection.vendor != 'postgresql':
            self.skipTest('El bloqueo real se verifica en PostgreSQL.')
        actor=User.objects.create_user('admin_concurrente')
        crear_perfil_aprobado(usuario=actor,rol='administrador')
        usuario=User.objects.create_user('pendiente_concurrente',is_active=False)
        PerfilUsuario.objects.create(usuario=usuario)
        solicitud=SolicitudRegistro.objects.create(usuario=usuario,nombre_completo='Concurrencia',estado='pendiente_aprobacion',correo_verificado=True)
        barrera=Barrier(2)
        def decidir(decision):
            close_old_connections()
            try:
                a=User.objects.get(pk=actor.pk)
                barrera.wait(timeout=10)
                try:
                    resolver_solicitud(solicitud_id=solicitud.pk,actor=a,decision=decision,rol='supervisor',motivo='Revisión concurrente')
                    return 'confirmada'
                except ValidationError:
                    return 'denegada'
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            resultados=list(pool.map(decidir,['aprobar','rechazar']))
        self.assertCountEqual(resultados,['confirmada','denegada'])
        solicitud.refresh_from_db();usuario.refresh_from_db()
        self.assertEqual(usuario.is_active,solicitud.estado=='aprobado')
        self.assertEqual(PerfilUsuario.objects.get(usuario=usuario).activo,usuario.is_active)
        self.assertEqual(AuditEvent.objects.filter(recurso=f'/usuarios/solicitudes/{solicitud.pk}/').count(),1)


class MigracionAprobacionTests(TransactionTestCase):
    def test_migracion_reversible_conserva_superadministrador_existente(self):
        from django.db.migrations.executor import MigrationExecutor
        anterior=[('usuarios','0006_alter_perfilusuario_rol_and_more')]
        actual=MigrationExecutor(connection).loader.graph.leaf_nodes('usuarios')
        try:
            executor=MigrationExecutor(connection)
            executor.migrate(anterior)
            apps=executor.loader.project_state(anterior).apps
            U=apps.get_model('auth','User');P=apps.get_model('usuarios','PerfilUsuario')
            u=U.objects.create(username='admin_anterior',password='!',is_active=True,is_staff=True,is_superuser=True)
            P.objects.create(usuario_id=u.pk,rol='administrador',activo=True)
            otro=U.objects.create(username='sin_solicitud',password='!',is_active=True)
            P.objects.create(usuario_id=otro.pk,rol='supervisor',activo=True)
            MigrationExecutor(connection).migrate(actual)
            self.assertTrue(cuenta_habilitada(User.objects.get(pk=u.pk)))
            self.assertFalse(cuenta_habilitada(User.objects.get(pk=otro.pk)))
            self.assertEqual(User.objects.get(pk=u.pk).password,'!')
        finally:
            MigrationExecutor(connection).migrate(actual)
