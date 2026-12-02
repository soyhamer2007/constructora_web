"""Formularios del registro fotográfico de proyectos."""
from django import forms

from .models import EvidenciaProyecto
from .servicios.evidencias import validar_imagen


class ImagenEvidenciaField(forms.FileField):
    """Comprueba el formato y los píxeles antes de decodificar la imagen completa."""

    def to_python(self, data):
        archivo = super().to_python(data)
        if archivo is not None:
            validar_imagen(archivo)
        return archivo


class EvidenciaProyectoForm(forms.ModelForm):
    imagen = ImagenEvidenciaField(
        label='Imagen',
        help_text='JPG, PNG o WebP. Máximo 8 MB y 24 megapíxeles.',
        widget=forms.ClearableFileInput(attrs={
            'accept': 'image/jpeg,image/png,image/webp',
            'class': 'form-control',
        }),
    )

    class Meta:
        model = EvidenciaProyecto
        fields = ['imagen', 'titulo', 'descripcion', 'categoria', 'actividad']
        labels = {'titulo': 'Título', 'descripcion': 'Descripción', 'categoria': 'Categoría'}
        widgets = {
            'titulo': forms.TextInput(attrs={
                'class': 'form-control', 'placeholder': 'Ej. Cimentación del bloque A',
            }),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 4,
                'placeholder': 'Describe el trabajo, los hallazgos o el avance registrado.',
            }),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, proyecto=None, **kwargs):
        super().__init__(*args, **kwargs)
        from avance_obra.models import ActividadObra
        self.fields['actividad'].queryset = (
            ActividadObra.objects.filter(proyecto=proyecto) if proyecto else ActividadObra.objects.none()
        )
        if proyecto:
            self.instance.proyecto = proyecto

    def clean_titulo(self):
        titulo = self.cleaned_data['titulo'].strip()
        if not titulo:
            raise forms.ValidationError('Indica un título para la evidencia.')
        return titulo


class MultiplesImagenesWidget(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultiplesImagenesField(forms.FileField):
    widget = MultiplesImagenesWidget(attrs={'accept': 'image/jpeg,image/png,image/webp'})

    def clean(self, data, initial=None):
        archivos = data if isinstance(data, (list, tuple)) else [data]
        if len(archivos) > 8:
            raise forms.ValidationError('Puedes subir hasta 8 imágenes por carga.')
        resultado = []
        for archivo in archivos:
            archivo = super().clean(archivo, initial)
            validar_imagen(archivo)
            resultado.append(archivo)
        return resultado


class CargaEvidenciasForm(forms.Form):
    imagen = MultiplesImagenesField(label='Fotografías', help_text='Hasta 8 imágenes, máximo 8 MB cada una.')
    titulo = forms.CharField(max_length=150, label='Título')
    descripcion = forms.CharField(required=False, label='Descripción', widget=forms.Textarea(attrs={'rows': 4}))
    categoria = forms.ChoiceField(choices=EvidenciaProyecto.Categoria.choices, label='Categoría')
    actividad = forms.ModelChoiceField(queryset=None, required=False)

    def __init__(self, *args, proyecto, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['actividad'].queryset = proyecto.actividades_obra.order_by('nombre')
