from django.contrib import messages
from django.core.exceptions import ValidationError, PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from configuracion.permisos import requiere_permiso, puede_operar
from proyectos.models import Proyecto
from .forms import ActividadForm, AvanceForm, IncidenciaForm, SeguimientoForm
from .models import ActividadObra, RegistroAvance, IncidenciaObra
from .servicios import guardar_avance


@requiere_permiso('avance')
def lista_avances(request):
    actividades = ActividadObra.objects.select_related('proyecto').order_by('fecha_inicio', 'pk')
    proyecto = request.GET.get('proyecto', '')
    if proyecto.isdigit():
        actividades = actividades.filter(proyecto_id=proyecto)
    estado = request.GET.get('estado', '')
    vencidas = Q(fecha_fin_programada__lt=timezone.localdate(), porcentaje_avance__lt=100) & ~Q(estado__in=['finalizado', 'suspendida'])
    if estado == 'vencida':
        actividades = actividades.filter(vencidas)
    elif estado in dict(ActividadObra.ESTADOS):
        actividades = actividades.filter(estado=estado)
    resumen = actividades.aggregate(promedio=Avg('porcentaje_avance'), total=Count('pk'),
        vencidas=Count('pk', filter=vencidas), finalizadas=Count('pk', filter=Q(estado='finalizado')))
    historial = RegistroAvance.objects.filter(actividad__in=actividades).select_related('actividad', 'actividad__proyecto').order_by('-fecha', '-pk')[:10]
    pagina = Paginator(actividades, 50).get_page(request.GET.get('page'))
    return render(request, 'avance_obra/lista.html', {
        'actividades': pagina, 'page_obj': pagina, 'server_pagination': True, 'resumen': resumen,
        'historial': historial, 'proyectos': Proyecto.objects.order_by('nombre'),
        'estados': ActividadObra.ESTADOS, 'proyecto_filtro': proyecto, 'estado_filtro': estado,
        'puede_editar': puede_operar(request.user, 'avance', 'crear'),
    })


@requiere_permiso('avance', 'crear')
def nueva_actividad(request):
    form = ActividadForm(request.POST or None, initial={'proyecto': request.GET.get('proyecto')})
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('lista_avances')
    return render(request, 'avance_obra/formulario.html', {
        'form': form, 'titulo': 'Nueva actividad', 'volver': 'lista_avances',
    }, status=400 if request.method == 'POST' else 200)


@requiere_permiso('avance', 'editar')
def editar_actividad(request, id):
    actividad = get_object_or_404(ActividadObra, pk=id)
    form = ActividadForm(request.POST or None, instance=actividad)
    form.fields['porcentaje_avance'].disabled = True
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('lista_avances')
    return render(request, 'avance_obra/formulario.html', {
        'form': form, 'titulo': 'Editar actividad', 'volver': 'lista_avances',
    }, status=400 if request.method == 'POST' else 200)


@requiere_permiso('avance', 'editar')
def registrar_avance(request):
    form = AvanceForm(request.POST or None, initial={'actividad': request.GET.get('actividad')})
    if request.method == 'POST' and form.is_valid():
        datos = form.cleaned_data
        try:
            guardar_avance(actividad_id=datos['actividad'].pk, porcentaje_nuevo=datos['porcentaje_nuevo'],
                           fecha=datos['fecha'], comentario=datos['comentario'])
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return redirect('lista_avances')
    return render(request, 'avance_obra/formulario.html', {
        'form': form, 'titulo': 'Registrar avance', 'volver': 'lista_avances',
    }, status=400 if request.method == 'POST' else 200)


@requiere_permiso('incidencias', 'crear')
def nueva_incidencia(request, proyecto_id):
    proyecto = get_object_or_404(Proyecto, pk=proyecto_id)
    form = IncidenciaForm(request.POST or None, proyecto=proyecto)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            form.instance.registrado_por = request.user
            incidencia = form.save()
        messages.success(request, 'La incidencia quedó registrada.')
        return redirect('detalle_incidencia', id=incidencia.pk)
    return render(request, 'avance_obra/formulario.html', {
        'form': form, 'titulo': 'Registrar incidencia', 'proyecto': proyecto,
    }, status=400 if request.method == 'POST' else 200)


@requiere_permiso('incidencias')
def detalle_incidencia(request, id):
    incidencia = get_object_or_404(IncidenciaObra.objects.select_related('proyecto', 'actividad', 'registrado_por'), pk=id)
    form = SeguimientoForm(request.POST or None, initial={'estado_nuevo': incidencia.estado})
    if request.method == 'POST':
        if not puede_operar(request.user, 'incidencias', 'editar'):
            raise PermissionDenied
        if form.is_valid():
            with transaction.atomic():
                incidencia = IncidenciaObra.objects.select_for_update().get(pk=id)
                seguimiento = form.save(commit=False)
                seguimiento.incidencia = incidencia
                seguimiento.autor = request.user
                seguimiento.estado_anterior = incidencia.estado
                seguimiento.save()
                incidencia.estado = seguimiento.estado_nuevo
                incidencia.save(update_fields=['estado', 'fecha_actualizacion'])
            messages.success(request, 'Seguimiento registrado.')
            return redirect('detalle_incidencia', id=id)
    return render(request, 'avance_obra/incidencia_detalle.html', {
        'incidencia': incidencia, 'form': form,
        'seguimientos': incidencia.seguimientos.select_related('autor')[:100],
        'evidencias': incidencia.evidencias.all(),
        'puede_editar': puede_operar(request.user, 'incidencias', 'editar'),
    }, status=400 if request.method == 'POST' else 200)
