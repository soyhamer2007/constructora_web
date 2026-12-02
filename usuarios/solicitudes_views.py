from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django.db.models.deletion import ProtectedError

from .forms import AprobarSolicitudForm, RechazarSolicitudForm, GestionCuentaForm
from .models import SolicitudRegistro
from .permisos import requiere_administrador, accion_cuenta_disponible
from .servicios import resolver_solicitud, gestionar_cuenta


@requiere_administrador
@require_GET
def solicitudes(request):
    estado = request.GET.get('estado', '')
    q = request.GET.get('q', '').strip()[:150]
    registros = SolicitudRegistro.objects.select_related('usuario', 'usuario__perfil').order_by('-fecha_solicitud', '-pk')
    if estado in dict(SolicitudRegistro.ESTADOS):
        registros = registros.filter(estado=estado)
    if q:
        registros = registros.filter(Q(nombre_completo__icontains=q) | Q(usuario__email__icontains=q))
    pagina = Paginator(registros, 20).get_page(request.GET.get('page'))
    for solicitud in pagina:
        solicitud.accion_cuenta = accion_cuenta_disponible(solicitud, request.user)
    return render(request, 'usuarios/solicitudes.html', {
        'pagina': pagina,
        'estados': SolicitudRegistro.ESTADOS, 'estado': estado, 'q': q,
    })


def _detalle(request, solicitud, aprobar=None, rechazar=None, status=200):
    return render(request, 'usuarios/solicitud_detalle.html', {
        'solicitud': solicitud, 'aprobar': aprobar or AprobarSolicitudForm(),
        'rechazar': rechazar or RechazarSolicitudForm(),
        'pendiente': solicitud.estado in {'pendiente_verificacion', 'pendiente_aprobacion'},
        'accion_cuenta': accion_cuenta_disponible(solicitud, request.user),
    }, status=status)


@requiere_administrador
@require_GET
def detalle_solicitud(request, pk):
    return _detalle(request, get_object_or_404(SolicitudRegistro.objects.select_related('usuario', 'revisado_por'), pk=pk))


@requiere_administrador
@require_POST
def decidir_solicitud(request, pk):
    solicitud = get_object_or_404(SolicitudRegistro, pk=pk)
    decision = request.POST.get('decision')
    form = AprobarSolicitudForm(request.POST) if decision == 'aprobar' else RechazarSolicitudForm(request.POST)
    if decision not in {'aprobar', 'rechazar'}:
        form.add_error(None, 'La operación solicitada no es válida.')
    if form.is_valid():
        try:
            resolver_solicitud(solicitud_id=pk, actor=request.user, decision=decision, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, 'Solicitud aprobada. La cuenta ya puede iniciar sesión.' if decision == 'aprobar' else 'Solicitud rechazada. La cuenta permanece sin acceso.')
            return redirect('detalle_solicitud', pk=pk)
    solicitud.refresh_from_db()
    return _detalle(request, solicitud, aprobar=form if decision == 'aprobar' else None,
                    rechazar=form if decision != 'aprobar' else None, status=400)


@requiere_administrador
@require_http_methods(['GET', 'POST'])
def gestion_cuenta(request, pk, accion):
    from django.http import Http404
    solicitud = get_object_or_404(SolicitudRegistro.objects.select_related('usuario', 'usuario__perfil'), pk=pk)
    if accion not in {'eliminar', 'retirar'}:
        raise Http404
    form = GestionCuentaForm(request.POST if request.method == 'POST' else None, accion=accion)
    permitida = accion_cuenta_disponible(solicitud, request.user) == accion
    if request.method == 'POST' and form.is_valid():
        try:
            gestionar_cuenta(solicitud_id=pk, actor=request.user, accion=accion,
                            motivo=form.cleaned_data.get('motivo', ''))
        except ValidationError as exc:
            form.add_error(None, exc)
        except ProtectedError:
            form.add_error(None, 'La cuenta tiene registros vinculados y no puede eliminarse.')
        except SolicitudRegistro.DoesNotExist:
            raise Http404('La solicitud ya no está disponible.')
        else:
            messages.success(request, 'Cuenta rechazada eliminada.' if accion == 'eliminar'
                             else 'Acceso retirado. La persona ya no puede ingresar al sistema y su historial se conserva.')
            return redirect('solicitudes_acceso')
    return render(request, 'usuarios/gestion_cuenta.html', {
        'solicitud': solicitud, 'accion': accion, 'form': form, 'permitida': permitida,
    }, status=400 if request.method == 'POST' else 200)
