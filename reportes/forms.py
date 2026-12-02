from django import forms
from proyectos.models import Proyecto


class ProyectoChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, proyecto):
        return f'{proyecto.nombre} · {proyecto.ubicacion} (#{proyecto.pk})'


class SeleccionProyectoForm(forms.Form):
    proyecto = ProyectoChoiceField(
        queryset=Proyecto.objects.order_by('nombre', 'pk'), required=False,
        empty_label='Todos los proyectos / inventario general', label='Proyecto',
        widget=forms.Select(attrs={'class': 'reports-select'}),
        error_messages={'invalid_choice': 'Selecciona un proyecto válido.'},
    )
