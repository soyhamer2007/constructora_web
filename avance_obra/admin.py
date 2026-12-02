from django.contrib import admin
from django import forms
from .models import ActividadObra, RegistroAvance


class ActividadObraForm(forms.ModelForm):

    class Meta:
        model = ActividadObra
        fields = '__all__'
        widgets = {
            'fecha_inicio': forms.DateInput(
                format='%d/%m/%Y',
                attrs={'type': 'date'}
            ),
            'fecha_fin_programada': forms.DateInput(
                format='%d/%m/%Y',
                attrs={'type': 'date'}
            ),
        }


@admin.register(ActividadObra)
class ActividadObraAdmin(admin.ModelAdmin):

    form = ActividadObraForm

    list_display = (
        'nombre',
        'proyecto',
        'porcentaje_avance',
        'estado',
        'fecha_inicio',
        'fecha_fin_programada',
    )

    list_filter = (
        'estado',
        'proyecto',
    )

    search_fields = (
        'nombre',
        'proyecto__nombre',
    )


@admin.register(RegistroAvance)
class RegistroAvanceAdmin(admin.ModelAdmin):

    list_display = (
        'actividad',
        'fecha',
        'porcentaje_anterior',
        'porcentaje_nuevo',
    )

    list_filter = (
        'fecha',
    )

    search_fields = (
        'actividad__nombre',
    )