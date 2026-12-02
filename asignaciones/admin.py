from django.contrib import admin

from .forms import AsignacionProyectoForm
from .models import AsignacionProyecto


@admin.register(AsignacionProyecto)
class AsignacionProyectoAdmin(admin.ModelAdmin):
    form = AsignacionProyectoForm
    list_display = ('trabajador', 'proyecto', 'cargo_en_obra', 'fecha_inicio', 'fecha_fin', 'estado')
    list_filter = ('estado', 'proyecto')
    search_fields = ('trabajador__dni', 'trabajador__nombres', 'trabajador__apellidos', 'proyecto__nombre')
    list_select_related = ('trabajador', 'proyecto')
    date_hierarchy = 'fecha_inicio'

    def has_delete_permission(self, request, obj=None):
        # Las asignaciones se finalizan; no se borra el historial laboral.
        return False
