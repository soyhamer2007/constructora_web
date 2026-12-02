from django.contrib import admin
from .models import Material, MovimientoMaterial


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'nombre',
        'unidad_medida',
        'stock_actual',
        'stock_minimo',
        'estado',
        'fecha_registro',
    )

    search_fields = (
        'id',
        'nombre',
    )

    list_filter = (
        'estado',
        'unidad_medida',
    )



@admin.register(MovimientoMaterial)
class MovimientoMaterialAdmin(admin.ModelAdmin):
    list_display = (
        'material',
        'proyecto',
        'tipo',
        'cantidad',
        'fecha',
        'fecha_registro',
    )

    list_filter = (
        'tipo',
        'fecha',
        'proyecto',
    )

    search_fields = (
        'material__nombre',
        'material__id',
        'proyecto__nombre',
    )