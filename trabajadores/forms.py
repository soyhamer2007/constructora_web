from django import forms
from django.core.validators import RegexValidator

from .models import Trabajador


class TrabajadorForm(forms.ModelForm):
    tipo_trabajador = forms.ChoiceField(
        label='Tipo de trabajador',
        choices=Trabajador.TIPOS_TRABAJADOR,
        required=False,
        initial='administrativo',
    )

    dni = forms.CharField(
        label='DNI', min_length=8, max_length=8, strip=False,
        validators=[RegexValidator(r'\A[0-9]{8}\Z', 'El DNI debe tener exactamente 8 dígitos.')],
    )
    telefono = forms.CharField(
        label='Teléfono', min_length=9, max_length=9, strip=False,
        validators=[RegexValidator(r'\A[0-9]{9}\Z', 'El teléfono debe tener exactamente 9 dígitos.')],
    )

    class Meta:
        model = Trabajador
        fields = ['dni', 'nombres', 'apellidos', 'cargo', 'tipo_trabajador', 'telefono', 'correo', 'estado']

    def clean_tipo_trabajador(self):
        # Los clientes anteriores no enviaban este campo: conservar su valor.
        return self.cleaned_data.get('tipo_trabajador') or self.instance.tipo_trabajador
