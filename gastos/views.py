from django.shortcuts import get_object_or_404, redirect, render
from django.core.paginator import Paginator
from configuracion.permisos import requiere_permiso
from proyectos.models import Proyecto
from .models import Gasto
from .forms import GastoForm


@requiere_permiso('finanzas')
def lista_gastos(request):
    gastos = Gasto.objects.select_related('proyecto').all()
    proyecto = request.GET.get('proyecto', '')
    if proyecto.isdigit():
        gastos = gastos.filter(proyecto_id=proyecto)
    categoria = request.GET.get('categoria', '')
    if categoria:
        gastos = gastos.filter(categoria=categoria)
    pagina = Paginator(gastos, 50).get_page(request.GET.get('page'))
    return render(request, 'gastos/lista.html', {'gastos': pagina, 'page_obj': pagina, 'server_pagination': True,
        'proyectos': Proyecto.objects.order_by('nombre')})


def _formulario(request, gasto=None):
    form = GastoForm(request.POST or None, instance=gasto)
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('lista_gastos')
    return render(request, 'components/model_form.html', {'form': form,
        'titulo': 'Editar gasto' if gasto else 'Registrar gasto', 'volver': 'lista_gastos'},
        status=400 if request.method == 'POST' else 200)


@requiere_permiso('finanzas', 'crear')
def nuevo_gasto(request):
    return _formulario(request)


@requiere_permiso('finanzas', 'editar')
def editar_gasto(request, id):
    return _formulario(request, get_object_or_404(Gasto, pk=id))


@requiere_permiso('finanzas', 'eliminar')
def eliminar_gasto(request, id):
    gasto = get_object_or_404(Gasto, pk=id)
    if request.method == 'POST':
        gasto.delete()
        return redirect('lista_gastos')
    return render(request, 'gastos/eliminar.html', {'gasto': gasto})
