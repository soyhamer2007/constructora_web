from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.contrib.auth.models import User, Group
from django.contrib.auth.admin import UserAdmin, GroupAdmin
from .forms import AccesoAdminForm
from .permisos import puede_gestionar_solicitudes

admin.site.login_form = AccesoAdminForm


class SoloAdministrador:
    def has_module_permission(self, request):
        return puede_gestionar_solicitudes(request.user) and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return puede_gestionar_solicitudes(request.user) and super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return puede_gestionar_solicitudes(request.user) and super().has_change_permission(request, obj)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class SoloSuperadministrador(SoloAdministrador):
    def has_module_permission(self, request):
        return request.user.is_superuser and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser and super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser and super().has_change_permission(request, obj)


class UsuarioInternoAdmin(SoloSuperadministrador, UserAdmin):
    # Activación, correo verificado y privilegios no son una aprobación de acceso.
    readonly_fields = ('is_active', 'email', 'is_staff', 'is_superuser', 'groups', 'user_permissions')


class GrupoInternoAdmin(SoloSuperadministrador, GroupAdmin):
    pass


admin.site.unregister(User)
admin.site.register(User, UsuarioInternoAdmin)
admin.site.unregister(Group)
admin.site.register(Group, GrupoInternoAdmin)

from .models import CodigoVerificacion, PerfilUsuario, SolicitudRegistro


@admin.register(PerfilUsuario)
class PerfilUsuarioAdmin(SoloAdministrador, admin.ModelAdmin):
    readonly_fields = tuple(f.name for f in PerfilUsuario._meta.fields)
    list_display = (
        'id',
        'usuario',
        'rol',
        'activo',
        'fecha_creacion',
    )

    list_filter = (
        'rol',
        'activo',
    )

    search_fields = (
        'usuario__username',
        'usuario__email',
        'usuario__first_name',
        'usuario__last_name',
    )


@admin.register(CodigoVerificacion)
class CodigoVerificacionAdmin(SoloAdministrador, admin.ModelAdmin):
    list_display = ('usuario', 'fecha_creacion', 'expira', 'usado')
    exclude = ('codigo',)
    list_filter = ('usado', 'fecha_creacion')
    search_fields = ('usuario__email',)
    readonly_fields = ('usuario', 'fecha_creacion', 'expira', 'usado')


@admin.register(SolicitudRegistro)
class SolicitudRegistroAdmin(SoloAdministrador, admin.ModelAdmin):
    readonly_fields = tuple(f.name for f in SolicitudRegistro._meta.fields)
    list_display = (
        'nombre_completo',
        'correo',
        'estado',
        'correo_verificado',
        'rol_usuario',
        'fecha_solicitud',
    )
    list_filter = ('estado', 'correo_verificado', 'usuario__perfil__rol')
    search_fields = ('nombre_completo', 'usuario__email')
    list_select_related = ('usuario', 'usuario__perfil')
    actions = ('aprobar_solicitudes', 'rechazar_solicitudes')

    @admin.display(description='Correo')
    def correo(self, obj):
        return obj.usuario.email

    @admin.display(description='Rol')
    def rol_usuario(self, obj):
        perfil = getattr(obj.usuario, 'perfil', None)
        if perfil is None:
            return 'Sin rol'
        return perfil.get_rol_display()

    def _revisar(self, request, queryset):
        if not self.has_change_permission(request):
            raise PermissionDenied
        if queryset.count() != 1:
            self.message_user(request, 'Selecciona una solicitud para revisar su rol o motivo de rechazo.', level='warning')
            return None
        # La decisión se confirma en la pantalla protegida, mediante el servicio común.
        return redirect(reverse('detalle_solicitud', args=[queryset.first().pk]))

    @admin.action(description='Revisar y aprobar solicitud', permissions=['change'])
    def aprobar_solicitudes(self, request, queryset):
        return self._revisar(request, queryset)

    @admin.action(description='Revisar y rechazar solicitud', permissions=['change'])
    def rechazar_solicitudes(self, request, queryset):
        return self._revisar(request, queryset)
