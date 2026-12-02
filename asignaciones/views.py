from configuracion.permisos import requiere_permiso
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from .forms import AsignacionProyectoForm, FiltroAsignacionesForm, FinalizarAsignacionForm
from .models import AsignacionProyecto


def _querystring(request):
    parametros = request.GET.copy()
    parametros.pop('page', None)
    return parametros.urlencode()


def _url_con_filtros(request, nombre, **kwargs):
    url = reverse(nombre, kwargs=kwargs or None)
    querystring = _querystring(request)
    return f'{url}?{querystring}' if querystring else url


def _render_lista(
    request, *, form=None, asignacion_edicion=None, asignacion_finalizar=None,
    finalizar_form=None, modal_abierto='',
):
    filtro_form = FiltroAsignacionesForm(request.GET)
    asignaciones = AsignacionProyecto.objects.select_related('trabajador', 'proyecto')
    if filtro_form.is_valid():
        filtros = filtro_form.cleaned_data
        for campo in ('proyecto', 'trabajador', 'estado'):
            if filtros.get(campo):
                asignaciones = asignaciones.filter(**{campo: filtros[campo]})
    else:
        asignaciones = asignaciones.none()
    page_obj = Paginator(asignaciones, 25).get_page(request.GET.get('page'))
    if form is None:
        inicial = {}
        if filtro_form.is_valid() and filtro_form.cleaned_data.get('proyecto'):
            inicial['proyecto'] = filtro_form.cleaned_data['proyecto']
        form = AsignacionProyectoForm(initial=inicial)
    form_action = (
        _url_con_filtros(request, 'asignaciones:editar', pk=asignacion_edicion.pk)
        if asignacion_edicion else _url_con_filtros(request, 'asignaciones:crear')
    )
    return render(request, 'asignaciones/lista.html', {
        'form': form,
        'asignacion_edicion': asignacion_edicion,
        'asignacion_finalizar': asignacion_finalizar,
        'finalizar_form': finalizar_form if finalizar_form is not None else FinalizarAsignacionForm(
            asignacion=asignacion_finalizar,
        ),
        'modal_abierto': modal_abierto,
        'form_action': form_action,
        'filtro_form': filtro_form,
        'asignaciones': page_obj,
        'page_obj': page_obj,
        'querystring': _querystring(request),
    })


def _guardar_formulario(form):
    try:
        with transaction.atomic():
            form.save()
    except IntegrityError:
        form.add_error(
            None, 'No se pudo guardar. Comprueba que el trabajador no tenga otra '
            'asignación activa en este proyecto y revisa las fechas.',
        )
        return False
    return True


@login_required
@require_GET
@requiere_permiso('asignaciones', 'consultar')
def lista_asignaciones(request):
    return _render_lista(request)


@login_required
@require_http_methods(['GET', 'POST'])
@requiere_permiso('asignaciones', 'crear')
def crear_asignacion(request):
    form = AsignacionProyectoForm(request.POST) if request.method == 'POST' else None
    if form is not None and form.is_valid() and _guardar_formulario(form):
        messages.success(request, 'Asignación creada correctamente.')
        return redirect(_url_con_filtros(request, 'asignaciones:lista'))
    return _render_lista(request, form=form, modal_abierto='asignacion-modal')


@login_required
@require_http_methods(['GET', 'POST'])
@requiere_permiso('asignaciones', 'editar')
def editar_asignacion(request, pk):
    if request.method == 'POST':
        with transaction.atomic():
            asignacion = get_object_or_404(AsignacionProyecto.objects.select_for_update(), pk=pk)
            form = AsignacionProyectoForm(request.POST, instance=asignacion)
            if form.is_valid() and _guardar_formulario(form):
                messages.success(request, 'Asignación actualizada correctamente.')
                return redirect(_url_con_filtros(request, 'asignaciones:lista'))
    else:
        asignacion = get_object_or_404(AsignacionProyecto, pk=pk)
        form = AsignacionProyectoForm(instance=asignacion)
    return _render_lista(
        request, form=form, asignacion_edicion=asignacion, modal_abierto='asignacion-modal',
    )


@login_required
@require_http_methods(['GET', 'POST'])
@requiere_permiso('asignaciones', 'editar')
def finalizar_asignacion(request, pk):
    if request.method == 'POST':
        with transaction.atomic():
            asignacion = get_object_or_404(AsignacionProyecto.objects.select_for_update(), pk=pk)
            if asignacion.estado == AsignacionProyecto.Estado.FINALIZADO:
                messages.info(request, 'Esta asignación ya estaba finalizada.')
                return redirect(_url_con_filtros(request, 'asignaciones:lista'))
            finalizar_form = FinalizarAsignacionForm(request.POST, asignacion=asignacion)
            if finalizar_form.is_valid():
                asignacion.fecha_fin = finalizar_form.cleaned_data['fecha_fin']
                asignacion.estado = AsignacionProyecto.Estado.FINALIZADO
                asignacion.save(update_fields=['fecha_fin', 'estado'])
                messages.success(request, 'Asignación finalizada. Se conserva su historial.')
                return redirect(_url_con_filtros(request, 'asignaciones:lista'))
    else:
        asignacion = get_object_or_404(
            AsignacionProyecto.objects.select_related('trabajador', 'proyecto'), pk=pk,
        )
        if asignacion.estado == AsignacionProyecto.Estado.FINALIZADO:
            messages.info(request, 'Esta asignación ya estaba finalizada.')
            return redirect(_url_con_filtros(request, 'asignaciones:lista'))
        finalizar_form = FinalizarAsignacionForm(asignacion=asignacion)
    return _render_lista(
        request, asignacion_finalizar=asignacion, finalizar_form=finalizar_form,
        modal_abierto='finalizar-modal',
    )
