"""Registro de almacén con bloqueo de fila y aprobación sin descontar dos veces."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from materiales.models import Material, MovimientoMaterial
from .forms import MovementForm
from .models import MovementControl
from .servicios import obtener_configuracion, puede_administrar
from .permisos import puede_operar, requiere_permiso


def _aplicar(control, usuario):
    material = Material.objects.select_for_update().get(pk=control.material_id)
    inventario = obtener_configuracion('inventario')
    nuevo_stock = material.stock_actual + (control.cantidad if control.tipo == 'entrada' else -control.cantidad)
    if not inventario.permitir_negativos and nuevo_stock < 0:
        raise ValidationError('La salida supera el stock disponible. Las existencias negativas están desactivadas.')
    material.stock_actual = nuevo_stock
    material.full_clean()
    movimiento = MovimientoMaterial.objects.create(material=material, proyecto=control.proyecto,
        tipo=control.tipo, cantidad=control.cantidad, fecha=control.fecha, observaciones=control.observaciones)
    material.save(update_fields=['stock_actual'])
    control.movimiento = movimiento
    control.estado = 'aprobado'
    control.aprobado_por = usuario
    control.save()        
    return control


@transaction.atomic
def registrar_movimiento(*, datos, usuario):
    if not puede_operar(usuario, 'inventario', 'crear'):
        raise PermissionDenied
    config = obtener_configuracion('inventario')
    control = MovementControl(**datos, solicitado_por=usuario,
                              responsable=usuario if config.registrar_responsable else None)
    control.full_clean()
    if config.requerir_aprobacion and control.tipo == 'salida':
        control.save()
    else:
        _aplicar(control, usuario)
    return control


@login_required
@requiere_permiso('inventario', 'crear')
def nuevo_movimiento(request):
    form = MovementForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            control = registrar_movimiento(datos=form.cleaned_data, usuario=request.user)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, 'Salida enviada para aprobación.' if control.estado == 'pendiente' else 'Movimiento registrado.')
            return redirect('configuracion:movimientos')
    return render(request, 'configuracion/formulario.html', {'form': form, 'categoria': {
        'titulo': 'Movimiento de materiales', 'descripcion': 'Registra una entrada o solicita una salida de almacén.', 'icono': 'box-seam',
    }}, status=400 if request.method == 'POST' else 200)


@login_required
@requiere_permiso('inventario')
def pendientes(request):
    controles = MovementControl.objects.select_related('material', 'solicitado_por', 'responsable', 'proyecto')
    if not puede_administrar(request.user):
        controles = controles.filter(solicitado_por=request.user)
    return render(request, 'configuracion/movimientos.html', {'movimientos': controles.order_by('-pk')[:100],
                                                           'puede_administrar': puede_administrar(request.user)})


@login_required
@require_POST
def resolver_solicitud(request, pk, decision):
    if not puede_administrar(request.user):
        raise PermissionDenied
    with transaction.atomic():
        control = get_object_or_404(MovementControl.objects.select_for_update(), pk=pk)
        if control.estado != 'pendiente' or decision not in {'aprobar', 'rechazar'}:
            messages.error(request, 'La solicitud ya fue resuelta o la acción no es válida.')
        elif decision == 'rechazar':
            control.estado = 'rechazado'
            control.aprobado_por = request.user
            control.save(update_fields=['estado', 'aprobado_por'])
            messages.success(request, 'Solicitud rechazada. El stock no fue modificado.')
        elif control.solicitado_por_id == request.user.pk:
            messages.error(request, 'Otro administrador debe aprobar esta salida.')
        else:
            try:
                with transaction.atomic():
                    _aplicar(control, request.user)
            except ValidationError as exc:
                messages.error(request, ' '.join(exc.messages))
            else:
                messages.success(request, 'Salida aprobada y stock actualizado.')
    return redirect('configuracion:movimientos')
