from django.contrib import admin
from .models import Proyecto


@admin.register(Proyecto)
class ProyectoAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'nombre',
        'ubicacion',
        'fecha_inicio',
        'fecha_fin',
        'estado',
    )

    search_fields = (
        'id',
        'nombre',
        'ubicacion',
    )

    list_filter = (
        'estado',
    )