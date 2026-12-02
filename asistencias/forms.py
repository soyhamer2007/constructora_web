from django import forms
from .models import Asistencia
from trabajadores.models import Trabajador
from proyectos.models import Proyecto
from .servicios import proyectos_del_trabajador, validar_destino, registrar_marcacion


class AsistenciaForm(forms.ModelForm):
    class Meta:
        model = Asistencia
        fields = ['trabajador', 'proyecto', 'tipo']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['trabajador'].queryset = Trabajador.objects.filter(estado='activo').order_by('apellidos')
        self.fields['proyecto'].required = False
        self.fields['proyecto'].queryset = Proyecto.objects.none()
        self.fields['proyecto'].label = 'Obra asignada'
        valor = self.data.get('trabajador') if self.is_bound else self.initial.get('trabajador')
        self.trabajador_actual = None
        if str(valor).isascii() and str(valor).isdigit() and len(str(valor)) <= 18:
            self.trabajador_actual = self.fields['trabajador'].queryset.filter(pk=valor).first()
        if self.trabajador_actual:
            self.fields['proyecto'].queryset = proyectos_del_trabajador(self.trabajador_actual)
            if self.is_bound and self.trabajador_actual.tipo_trabajador == 'administrativo':
                self.data = self.data.copy()
                self.data['proyecto'] = ''

    def clean(self):
        datos = super().clean()
        trabajador = datos.get('trabajador')
        if trabajador and 'proyecto' not in self.errors:
            datos['proyecto'] = validar_destino(trabajador, datos.get('proyecto'))
        return datos

    def save(self, commit=True):
        if not commit:
            return super().save(commit=False)
        self.instance = registrar_marcacion(
            trabajador_id=self.cleaned_data['trabajador'].pk,
            proyecto_id=getattr(self.cleaned_data.get('proyecto'), 'pk', None),
            tipo=self.cleaned_data['tipo'],
        )
        return self.instance
