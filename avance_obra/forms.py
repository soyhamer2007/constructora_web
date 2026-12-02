from django import forms
from django.utils import timezone

from proyectos.models import EvidenciaProyecto
from .models import ActividadObra, IncidenciaObra, SeguimientoIncidencia


class ActividadForm(forms.ModelForm):
    class Meta:
        model = ActividadObra
        fields = ['proyecto', 'nombre', 'descripcion', 'responsable', 'fecha_inicio',
                  'fecha_fin_programada', 'fecha_inicio_real', 'fecha_fin_real',
                  'porcentaje_avance', 'estado', 'observaciones']
        widgets = {campo: forms.DateInput(attrs={'type': 'date'}) for campo in (
            'fecha_inicio', 'fecha_fin_programada', 'fecha_inicio_real', 'fecha_fin_real',
        )}


class AvanceForm(forms.Form):
    actividad = forms.ModelChoiceField(queryset=ActividadObra.objects.select_related('proyecto').order_by('nombre'))
    fecha = forms.DateField(initial=timezone.localdate, widget=forms.DateInput(attrs={'type': 'date'}))
    porcentaje_nuevo = forms.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100)
    comentario = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 3}))

    def clean_fecha(self):
        fecha = self.cleaned_data['fecha']
        if fecha > timezone.localdate():
            raise forms.ValidationError('La fecha de un avance registrado no puede estar en el futuro.')
        return fecha


class IncidenciaForm(forms.ModelForm):
    class Meta:
        model = IncidenciaObra
        fields = ['titulo', 'descripcion', 'actividad', 'categoria', 'prioridad',
                  'responsable', 'fecha_limite', 'evidencias']
        widgets = {'fecha_limite': forms.DateInput(attrs={'type': 'date'}),
                   'descripcion': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *args, proyecto, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.proyecto = proyecto
        self.fields['actividad'].queryset = ActividadObra.objects.filter(proyecto=proyecto).order_by('nombre')
        self.fields['evidencias'].queryset = EvidenciaProyecto.objects.filter(proyecto=proyecto)
        self.fields['evidencias'].help_text = 'Selecciona fotografías existentes de este proyecto. Puedes subir más desde Evidencias.'


class SeguimientoForm(forms.ModelForm):
    class Meta:
        model = SeguimientoIncidencia
        fields = ['estado_nuevo', 'comentario']
        labels = {'estado_nuevo': 'Estado de la incidencia'}
        widgets = {'comentario': forms.Textarea(attrs={'rows': 4})}
