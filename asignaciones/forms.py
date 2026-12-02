from django import forms
from django.db.models import Q
from django.utils import timezone

from proyectos.models import Proyecto
from trabajadores.models import Trabajador

from .models import AsignacionProyecto


class TrabajadorChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f'{obj.apellidos}, {obj.nombres} — DNI {obj.dni}'


class AsignacionProyectoForm(forms.ModelForm):
    trabajador = TrabajadorChoiceField(
        queryset=Trabajador.objects.none(), label='Trabajador',
        empty_label='Selecciona un trabajador',
    )

    class Meta:
        model = AsignacionProyecto
        fields = ['trabajador', 'proyecto', 'cargo_en_obra', 'fecha_inicio', 'fecha_fin', 'estado']
        widgets = {
            'fecha_inicio': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'fecha_fin': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'cargo_en_obra': forms.TextInput(attrs={'placeholder': 'Ej. Obrero, Oficial, Supervisor'}),
        }
        help_texts = {
            'fecha_fin': 'Opcional mientras la asignación esté activa.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        candidatos = Q(tipo_trabajador='obra', estado='activo')
        if self.instance.pk:
            candidatos |= Q(pk=self.instance.trabajador_id)
        self.fields['trabajador'].queryset = Trabajador.objects.filter(candidatos).order_by(
            'apellidos', 'nombres', 'pk',
        )
        self.fields['trabajador'].help_text = 'Selecciona personal de obra activo.'
        self.fields['proyecto'].queryset = Proyecto.objects.order_by('nombre', 'pk')
        self.fields['proyecto'].empty_label = 'Selecciona un proyecto'
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'


class FinalizarAsignacionForm(forms.Form):
    fecha_fin = forms.DateField(
        label='Fecha de fin',
        widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}),
    )

    def __init__(self, *args, asignacion=None, **kwargs):
        kwargs.setdefault('auto_id', 'finalizar_%s')
        super().__init__(*args, **kwargs)
        self.asignacion = asignacion
        fecha = timezone.localdate()
        if asignacion:
            fecha = max(fecha, asignacion.fecha_inicio)
        self.fields['fecha_fin'].initial = fecha

    def clean_fecha_fin(self):
        fecha_fin = self.cleaned_data['fecha_fin']
        if self.asignacion and fecha_fin < self.asignacion.fecha_inicio:
            raise forms.ValidationError('La fecha de fin no puede ser anterior al inicio.')
        return fecha_fin


class FiltroAsignacionesForm(forms.Form):
    proyecto = forms.ModelChoiceField(
        queryset=Proyecto.objects.order_by('nombre', 'pk'), required=False,
        empty_label='Todos los proyectos', label='Proyecto',
    )
    trabajador = TrabajadorChoiceField(
        queryset=Trabajador.objects.order_by('apellidos', 'nombres', 'pk'), required=False,
        empty_label='Todos los trabajadores', label='Trabajador',
    )
    estado = forms.ChoiceField(
        choices=[('', 'Todos los estados'), *AsignacionProyecto.Estado.choices],
        required=False, label='Estado',
    )

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('auto_id', 'filtro_%s')
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'
