from django.contrib import admin

from .models import ZonaProyecto, DispositivoIoT, MedicionAmbiental, ReglaAlertaAmbiental, AlertaAmbiental
from .permissions import puede_administrar


class AmbientalAdmin(admin.ModelAdmin):
    def has_view_permission(self, request, obj=None):
        return puede_administrar(request.user, "consultar") and super().has_view_permission(request, obj)

    def has_add_permission(self, request):
        return puede_administrar(request.user, "crear") and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return puede_administrar(request.user, "editar") and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ZonaProyecto)
class ZonaAdmin(AmbientalAdmin):
    list_display = ("nombre", "codigo", "proyecto", "activa", "fecha_creacion")
    search_fields = ("nombre", "codigo", "proyecto__nombre")
    list_filter = ("activa",)
    list_select_related = ("proyecto",)


@admin.register(DispositivoIoT)
class DispositivoAdmin(AmbientalAdmin):
    list_display = ("codigo", "nombre", "zona", "tipo_sensor", "unidad_medida", "estado", "origen", "ultima_comunicacion")
    search_fields = ("codigo", "nombre", "zona__nombre", "zona__proyecto__nombre")
    list_filter = ("tipo_sensor", "estado", "origen")
    list_select_related = ("zona", "zona__proyecto")
    readonly_fields = ("origen", "ultima_comunicacion", "fecha_creacion")


@admin.register(MedicionAmbiental)
class MedicionAdmin(AmbientalAdmin):
    list_display = ("dispositivo", "valor", "unidad_medida", "fecha_medicion", "fecha_recepcion", "origen_dato")
    search_fields = ("dispositivo__codigo", "dispositivo__nombre", "dispositivo__zona__proyecto__nombre", "identificador_evento")
    list_filter = ("dispositivo__tipo_sensor", "origen_dato", "fecha_medicion")
    date_hierarchy = "fecha_medicion"
    list_select_related = ("dispositivo", "dispositivo__zona", "dispositivo__zona__proyecto")
    readonly_fields = tuple(field.name for field in MedicionAmbiental._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ReglaAlertaAmbiental)
class ReglaAdmin(AmbientalAdmin):
    list_display = ("zona", "tipo_sensor", "umbral_minimo", "umbral_maximo", "severidad", "activa")
    search_fields = ("zona__nombre", "zona__proyecto__nombre")
    list_filter = ("tipo_sensor", "severidad", "activa")
    list_select_related = ("zona", "zona__proyecto")


@admin.register(AlertaAmbiental)
class AlertaAdmin(AmbientalAdmin):
    list_display = ("dispositivo", "severidad", "estado", "fecha_deteccion", "fecha_resolucion")
    search_fields = ("dispositivo__codigo", "dispositivo__zona__proyecto__nombre")
    list_filter = ("dispositivo__tipo_sensor", "severidad", "estado", "fecha_deteccion")
    list_select_related = ("dispositivo", "dispositivo__zona", "dispositivo__zona__proyecto")
    readonly_fields = ("regla", "medicion", "dispositivo", "severidad", "mensaje", "fecha_deteccion")

    def has_add_permission(self, request):
        return False
