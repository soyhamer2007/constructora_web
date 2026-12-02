import re

from django import forms
from configuracion.servicios import opciones_catalogo
from .models import Gasto


class MontoGastoField(forms.DecimalField):
    """Acepta importes escritos con miles y centavos sin redondear el valor."""

    default_error_messages = {
        'invalid': 'Ingresa un monto válido.',
    }

    def to_python(self, value):
        if isinstance(value, str) and value.strip():
            value = value.strip().replace('\u00a0', ' ').replace('\u202f', ' ')
            # Los miles se agrupan de tres en tres. El último punto o coma
            # puede indicar centavos, aunque también se haya usado para miles.
            partes = re.fullmatch(
                r'(?P<signo>[+-]?)'
                r'(?P<entero>[0-9]+|[1-9][0-9]{0,2}(?P<grupo>[., ])[0-9]{3}'
                r'(?:(?P=grupo)[0-9]{3})*)?'
                r'(?:[.,](?P<centavos>[0-9]{0,2}))?',
                value,
            )
            if not partes or not (partes['entero'] or partes['centavos']):
                raise forms.ValidationError(self.error_messages['invalid'], code='invalid')
            entero = re.sub(r'[., ]', '', partes['entero'] or '0')
            value = partes['signo'] + entero
            if partes['centavos']:
                value += '.' + partes['centavos']
        return super().to_python(value)


class GastoForm(forms.ModelForm):
    categoria = forms.ChoiceField()

    class Meta:
        model = Gasto
        fields = ['proyecto', 'categoria', 'descripcion', 'monto', 'fecha',
                  'proveedor', 'comprobante', 'estado', 'observaciones']
        field_classes = {'monto': MontoGastoField}
        widgets = {'fecha': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
                   'monto': forms.TextInput(attrs={'inputmode': 'decimal'}),
                   'observaciones': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['categoria'].choices = opciones_catalogo(
            'finanzas', actual=self.instance.categoria if self.instance.pk else None,
        )

    def _get_validation_exclusions(self):
        # El catálogo de configuración valida las categorías administrativas.
        return super()._get_validation_exclusions() | {'categoria'}

    def clean_monto(self):
        monto = self.cleaned_data['monto']
        if monto <= 0:
            raise forms.ValidationError('El importe debe ser mayor que cero.')
        return monto
