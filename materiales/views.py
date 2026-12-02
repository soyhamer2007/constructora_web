from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.core.paginator import Paginator
from django.utils import timezone
from configuracion.permisos import requiere_permiso
from configuracion.inventario import nuevo_movimiento, registrar_movimiento
from proyectos.models import Proyecto
from .forms import MaterialForm
from .models import Material, MovimientoMaterial


@requiere_permiso('inventario')
def lista_materiales(request):
    materiales = Material.objects.order_by('-fecha_registro', '-pk')
    buscar = request.GET.get('buscar', '').strip()
    if buscar:
        materiales = materiales.filter(nombre__icontains=buscar)
    movimientos = MovimientoMaterial.objects.select_related('material', 'proyecto').order_by('-fecha', '-fecha_registro')[:20]
    pagina = Paginator(materiales, 50).get_page(request.GET.get('page'))
    return render(request, 'materiales/lista.html', {'materiales': pagina, 'page_obj': pagina, 'server_pagination': True,
        'movimientos': movimientos, 'proyectos': Proyecto.objects.order_by('nombre')})


def _formulario(request, material=None):
    form = MaterialForm(request.POST or None, instance=material)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            if material is None:
                inicial = form.cleaned_data['stock_actual']
                form.instance.stock_actual = 0
                material = form.save()
                if inicial:
                    registrar_movimiento(datos={'material': material, 'proyecto': None,
                        'tipo': 'entrada', 'cantidad': inicial, 'fecha': timezone.localdate(),
                        'observaciones': 'Existencias iniciales al registrar el material.'}, usuario=request.user)
            else:
                # Never overwrite concurrent stock updates with a stale model instance.
                actual = Material.objects.select_for_update().get(pk=material.pk)
                campos = [key for key in form.cleaned_data if key != 'stock_actual']
                for key in campos:
                    setattr(actual, key, form.cleaned_data[key])
                actual.save(update_fields=campos)
        return redirect('lista_materiales')
    return render(request, 'components/model_form.html', {'form': form,
        'titulo': 'Editar material' if material else 'Nuevo material', 'volver': 'lista_materiales'},
        status=400 if request.method == 'POST' else 200)


@requiere_permiso('inventario', 'crear')
def nuevo_material(request):
    return _formulario(request)


@requiere_permiso('inventario', 'editar')
def editar_material(request, id):
    return _formulario(request, get_object_or_404(Material, pk=id))


@requiere_permiso('inventario', 'eliminar')
def eliminar_material(request, id):
    material = get_object_or_404(Material, pk=id)
    if request.method == 'POST':
        if material.movimientos.exists() or material.movementcontrol_set.exists():
            messages.error(request, 'El material tiene movimientos; desactívalo para conservar su historial.')
        else:
            material.delete()
        return redirect('lista_materiales')
    return render(request, 'materiales/eliminar.html', {'material': material})


# Both URLs use the existing approval and row-locking service.
nuevo_movimiento_material = nuevo_movimiento
