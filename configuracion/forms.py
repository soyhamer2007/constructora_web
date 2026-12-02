from decimal import Decimal
from django import forms
from django.core.exceptions import ValidationError
from PIL import Image, UnidentifiedImageError

from . import models
from .servicios import SECCIONES


class CompanyForm(forms.ModelForm):
    class Meta:
        model = models.CompanyConfiguration
        exclude = ['sistema']

    def clean_logo(self):
        archivo = self.cleaned_data.get('logo')
        if not archivo or not hasattr(archivo, 'content_type'):
            return archivo
        if archivo.size > 8 * 1024 * 1024:
            raise ValidationError('El logo no puede superar 8 MB.')
        try:
            with Image.open(archivo) as imagen:
                if imagen.format not in {'JPEG', 'PNG', 'WEBP'} or imagen.width * imagen.height > 24_000_000:
                    raise ValidationError('Use un logo JPG, PNG o WebP de hasta 24 megapíxeles.')
                imagen.verify()
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            raise ValidationError('El logo no es una imagen válida.') from exc
        finally:
            archivo.seek(0)
        return archivo


class ReportForm(forms.ModelForm):
    tipos_habilitados = forms.MultipleChoiceField(label='Reportes PDF disponibles', required=False,
        choices=[('general', 'Informe de proyecto'), ('financiero', 'Reporte financiero'), ('avance', 'Reporte de avance'), ('materiales', 'Reporte de materiales')], widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = models.ReportConfiguration
        exclude = ['sistema']


class EvidenceForm(forms.ModelForm):
    formatos = forms.MultipleChoiceField(label='Formatos admitidos', choices=[('jpg', 'JPG'), ('png', 'PNG'), ('webp', 'WEBP')], widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = models.EvidenceConfiguration
        exclude = ['sistema']


class NotificationForm(forms.ModelForm):
    class Meta:
        model = models.NotificationConfiguration
        exclude = ['sistema', 'correo_electronico']

    def save(self, commit=True):
        # No hay un trabajador de cola ni tarea de correo desplegados.
        instancia = super().save(commit=False)
        instancia.correo_electronico = False
        if commit:
            instancia.save()
        return instancia


class CatalogForm(forms.ModelForm):
    class Meta:
        model = models.CatalogOption
        fields = ['codigo', 'nombre', 'activo', 'orden']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['codigo'].disabled = True


class BaseCatalogFormSet(forms.BaseModelFormSet):
    def clean(self):
        super().clean()
        codigos = [form.cleaned_data.get('codigo') for form in self.forms if form.cleaned_data]
        if len(codigos) != len(set(codigos)):
            raise ValidationError('Cada código del catálogo debe ser único.')
        if not any(form.cleaned_data.get('activo') for form in self.forms if form.cleaned_data):
            raise ValidationError('Mantenga al menos una opción activa.')


CatalogFormSet = forms.modelformset_factory(models.CatalogOption, form=CatalogForm,
    formset=BaseCatalogFormSet, extra=0, max_num=100, validate_max=True)


def formulario_seccion(clave):
    if clave == 'empresa':
        return CompanyForm
    if clave == 'reportes':
        return ReportForm
    if clave == 'evidencias':
        return EvidenceForm
    if clave == 'notificaciones':
        return NotificationForm
    modelo = models.UserPreference if clave == 'preferencias' else SECCIONES[clave]
    return forms.modelform_factory(modelo, exclude=['usuario'] if clave == 'preferencias' else ['sistema'])


class MovementForm(forms.ModelForm):
    class Meta:
        model = models.MovementControl
        fields = ['material', 'proyecto', 'tipo', 'cantidad', 'fecha', 'observaciones']
        widgets = {'fecha': forms.DateInput(attrs={'type': 'date'}), 'observaciones': forms.Textarea(attrs={'rows': 3})}

    def clean_cantidad(self):
        cantidad = self.cleaned_data['cantidad']
        if cantidad <= Decimal('0'):
            raise ValidationError('La cantidad debe ser mayor que cero.')
        return cantidad
