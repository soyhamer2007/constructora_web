from django.contrib import admin
from .models import Asistencia


@admin.register(Asistencia)
class AsistenciaAdmin(admin.ModelAdmin):

    list_display = (
        'trabajador',
        'proyecto',
        'fecha',
        'hora',
        'tipo',
        'fecha_registro',
    )

    list_filter = (
        'tipo',
        'fecha',
        'proyecto',
    )

    search_fields = (
        'trabajador__dni',
        'trabajador__nombres',
        'trabajador__apellidos',
        'proyecto__nombre',
        'proyecto__id',
    )

    ordering = ('-fecha_registro',)