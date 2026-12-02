from django import forms
from .models import Material


class MaterialForm(forms.ModelForm):
    class Meta:
        model = Material
        fields = ['nombre', 'descripcion', 'unidad_medida', 'stock_actual', 'stock_minimo', 'estado']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['stock_minimo'].min_value = 0
        self.fields['stock_actual'].min_value = 0
        if self.instance.pk:
            self.fields['stock_actual'].disabled = True
            self.fields['stock_actual'].help_text = 'El stock se modifica mediante movimientos con trazabilidad.'

    def clean_stock_minimo(self):
        valor = self.cleaned_data['stock_minimo']
        if valor < 0:
            raise forms.ValidationError('El stock mínimo no puede ser negativo.')
        return valor

    def clean_stock_actual(self):
        valor = self.cleaned_data['stock_actual']
        if valor < 0:
            raise forms.ValidationError('El stock inicial no puede ser negativo.')
        return valor
