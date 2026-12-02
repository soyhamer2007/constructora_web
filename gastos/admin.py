from django.contrib import admin
from .models import Gasto


@admin.register(Gasto)
class GastoAdmin(admin.ModelAdmin):

    list_display = (
        'id',
        'proyecto',
        'categoria',
        'descripcion',
        'monto',
        'fecha',
        'proveedor',
        'estado',
    )

    list_filter = (
        'categoria',
        'estado',
        'fecha',
        'proyecto',
    )

    search_fields = (
        'descripcion',
        'proveedor',
        'comprobante',
    )

    ordering = (
        '-fecha',
        '-id',
    )

    readonly_fields = (
        'fecha_creacion',
        'fecha_actualizacion',
    )