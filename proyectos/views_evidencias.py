"""Detalle del proyecto y evidencias; las vistas CRUD existentes se conservan."""
import logging
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from django.utils.dateparse import parse_date
from django.utils import timezone
from configuracion.permisos import puede_consultar

from asignaciones.models import AsignacionProyecto
from reportes.permisos import puede_generar

from .forms import EvidenciaProyectoForm, CargaEvidenciasForm
from .models import EvidenciaProyecto, Proyecto
from .permisos import puede_eliminar_evidencia, puede_subir_evidencia, puede_ver_proyecto
from .servicios.evidencias import guardar_evidencia, guardar_lote_evidencias, resumen_evidencias

logger = logging.getLogger(__name__)
PESTANAS = (
    ('informacion', 'Información', 'info-circle'),
    ('equipo', 'Equipo', 'people'),
    ('gastos', 'Gastos', 'wallet2'),
    ('avance', 'Avance', 'graph-up-arrow'),
    ('evidencias', 'Evidencias', 'camera'),
    ('materiales', 'Materiales', 'box-seam'),
    ('asistencias', 'Asistencias', 'person-check'),
    ('incidencias', 'Incidencias', 'exclamation-triangle'),
    ('documentos', 'Informes', 'file-earmark-bar-graph'),
)
MODULOS_PESTANA = {
    'gastos': 'finanzas', 'equipo': 'asignaciones', 'avance': 'avance',
    'materiales': 'inventario', 'asistencias': 'asistencias', 'incidencias': 'incidencias',
}


def _proyecto_autorizado(request, id):
    if not puede_ver_proyecto(request.user):
        raise PermissionDenied('Tu cuenta no tiene acceso a los proyectos.')
    return get_object_or_404(Proyecto, pk=id)


def _contexto(request, proyecto, pestana):
    tabs = []
    for clave, nombre, icono in PESTANAS:
        if clave in MODULOS_PESTANA and not puede_consultar(request.user, MODULOS_PESTANA[clave]):
            continue
        tabs.append({
            'clave': clave, 'nombre': nombre, 'icono': icono,
            'url': reverse('detalle_proyecto', args=[proyecto.pk]) + f'?pestana={clave}',
        })
    contexto = {
        'proyecto': proyecto, 'pestana': pestana, 'tabs': tabs,
        'puede_subir': puede_subir_evidencia(request.user),
        'resumen_evidencias': resumen_evidencias(proyecto.pk),
        'promedio_avance': None, 'cantidad_equipo': None,
        'ver_avance': puede_consultar(request.user, 'avance'),
        'ver_equipo': puede_consultar(request.user, 'asignaciones'),
    }
    if contexto['ver_avance']:
        contexto['promedio_avance'] = proyecto.actividades_obra.aggregate(valor=Avg('porcentaje_avance'))['valor']
    if contexto['ver_equipo']:
        contexto['cantidad_equipo'] = AsignacionProyecto.objects.vigentes().filter(proyecto=proyecto).values('trabajador_id').distinct().count()
    return contexto


def _detalle(request, id, pestana):
    proyecto = _proyecto_autorizado(request, id)
    if pestana not in {clave for clave, _, _ in PESTANAS}:
        raise Http404('La sección solicitada no existe.')
    if pestana in MODULOS_PESTANA and not puede_consultar(request.user, MODULOS_PESTANA[pestana]):
        raise PermissionDenied('No tienes permiso para consultar esta sección.')
    contexto = _contexto(request, proyecto, pestana)
    if pestana == 'informacion':
        pass
    elif pestana == 'documentos':
        from reportes.catalogo import REPORTES_PDF, EXPORTACIONES_EXCEL
        from configuracion.servicios import obtener_configuracion
        habilitados = obtener_configuracion('reportes').tipos_habilitados
        contexto['informes_pdf'] = [r for r in REPORTES_PDF if r['tipo'] in habilitados and puede_generar(request.user, r['tipo'])]
        contexto['informes_excel'] = [r for r in EXPORTACIONES_EXCEL if puede_generar(request.user, r['tipo'])]
    else:
        if pestana == 'evidencias':
            categoria = request.GET.get('categoria', '')
            categorias = EvidenciaProyecto.Categoria.choices
            if categoria and categoria not in dict(categorias):
                raise Http404('La categoría de evidencia no existe.')
            registros = proyecto.evidencias.select_related('usuario')
            if categoria:
                registros = registros.filter(categoria=categoria)
            for parametro, lookup in [('desde', 'fecha_registro__date__gte'), ('hasta', 'fecha_registro__date__lte')]:
                valor = request.GET.get(parametro, '')
                if valor:
                    try:
                        fecha = parse_date(valor)
                    except ValueError:
                        fecha = None
                    if not fecha:
                        raise Http404('Fecha de evidencia inválida.')
                    registros = registros.filter(**{lookup: fecha})
                    contexto[parametro] = valor
            contexto.update({
                'categoria': categoria, 'categorias': categorias,
                'resumen_evidencias': resumen_evidencias(proyecto.pk),
            })
        elif pestana == 'equipo':
            registros = AsignacionProyecto.objects.vigentes().filter(proyecto=proyecto).select_related('trabajador').order_by('trabajador__apellidos', 'pk')
        elif pestana == 'gastos':
            registros = proyecto.gastos.filter(estado__in=('registrado', 'pagado'), fecha__lte=timezone.localdate()).order_by('-fecha', '-pk')
            total = registros.aggregate(valor=Sum('monto'))['valor']
            presupuesto = proyecto.presupuesto_aprobado
            contexto.update(total_gastos=total, presupuesto=presupuesto,
                saldo=presupuesto-total if presupuesto is not None and total is not None else None)
        elif pestana == 'materiales':
            registros = proyecto.movimientos_materiales.select_related('material').order_by('-fecha', '-pk')
        elif pestana == 'asistencias':
            registros = proyecto.asistencias.select_related('trabajador').order_by('-fecha_registro')
        elif pestana == 'incidencias':
            registros = proyecto.incidencias.select_related('actividad')
            from avance_obra.models import IncidenciaObra
            estado = request.GET.get('estado', '')
            if estado in dict(IncidenciaObra.ESTADOS):
                registros = registros.filter(estado=estado)
            contexto.update(estados_incidencia=IncidenciaObra.ESTADOS, estado_incidencia=estado)
        else:
            registros = proyecto.actividades_obra.order_by('fecha_fin_programada', 'pk')
        page_obj = Paginator(registros, 12 if pestana == 'evidencias' else 25).get_page(request.GET.get('page') or request.GET.get('pagina'))
        if pestana == 'evidencias':
            for evidencia in page_obj:
                evidencia.puede_eliminar = puede_eliminar_evidencia(request.user, evidencia)
        contexto['page_obj'] = page_obj
        parametros = request.GET.copy()
        parametros.pop('page', None)
        parametros.pop('pagina', None)
        parametros['pestana'] = pestana
        contexto['pagination_query'] = parametros.urlencode()
    return render(request, 'proyectos/detalle.html', contexto)


@login_required
@require_GET
@never_cache
def detalle_proyecto(request, id):
    return _detalle(request, id, request.GET.get('pestana', 'informacion'))


@login_required
@require_GET
@never_cache
def evidencias_proyecto(request, id):
    return _detalle(request, id, 'evidencias')


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
def subir_evidencia(request, id):
    proyecto = _proyecto_autorizado(request, id)
    if not puede_subir_evidencia(request.user):
        raise PermissionDenied('No tienes permiso para cargar evidencias.')
    form = CargaEvidenciasForm(request.POST, request.FILES, proyecto=proyecto) if request.method == 'POST' else CargaEvidenciasForm(proyecto=proyecto)
    if request.method == 'POST' and form.is_valid():
        try:
            guardar_lote_evidencias(form=form, proyecto=proyecto, usuario=request.user)
        except ValidationError as error:
            form.add_error(None, error)
        except OSError:
            logger.exception('No se pudo guardar una evidencia del proyecto %s', proyecto.pk)
            form.add_error(None, 'No se pudo guardar la imagen. Inténtalo nuevamente.')
        else:
            messages.success(request, 'La evidencia se guardó correctamente.')
            return redirect('evidencias_proyecto', id=proyecto.pk)
    contexto = _contexto(request, proyecto, 'evidencias')
    contexto['form'] = form
    return render(request, 'proyectos/evidencia_formulario.html', contexto)


@login_required
@require_GET
@never_cache
def detalle_evidencia(request, id, evidencia_id):
    proyecto = _proyecto_autorizado(request, id)
    evidencia = get_object_or_404(proyecto.evidencias.select_related('usuario'), pk=evidencia_id)
    contexto = _contexto(request, proyecto, 'evidencias')
    contexto.update({'evidencia': evidencia, 'puede_eliminar': puede_eliminar_evidencia(request.user, evidencia)})
    return render(request, 'proyectos/evidencia_detalle.html', contexto)


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
def eliminar_evidencia(request, id, evidencia_id):
    proyecto = _proyecto_autorizado(request, id)
    evidencia = get_object_or_404(proyecto.evidencias.select_related('usuario'), pk=evidencia_id)
    if not puede_eliminar_evidencia(request.user, evidencia):
        raise PermissionDenied('No tienes permiso para eliminar esta evidencia.')
    if request.method == 'POST':
        with transaction.atomic():
            evidencia.delete()
        messages.success(request, 'La evidencia se eliminó correctamente.')
        return redirect('evidencias_proyecto', id=proyecto.pk)
    contexto = _contexto(request, proyecto, 'evidencias')
    contexto['evidencia'] = evidencia
    return render(request, 'proyectos/evidencia_eliminar.html', contexto)


@login_required
@require_GET
@never_cache
def archivo_evidencia(request, id, evidencia_id, variante):
    proyecto = _proyecto_autorizado(request, id)
    evidencia = get_object_or_404(proyecto.evidencias, pk=evidencia_id)
    if variante not in ('original', 'miniatura'):
        raise Http404('Imagen no disponible.')
    archivo = evidencia.miniatura if variante == 'miniatura' and evidencia.miniatura else evidencia.imagen
    tipos = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp'}
    extension = '.' + archivo.name.rsplit('.', 1)[-1].lower()
    if extension not in tipos:
        raise Http404('Imagen no disponible.')
    try:
        stream = archivo.open('rb')
    except FileNotFoundError:
        raise Http404('El archivo de imagen no está disponible.')
    response = FileResponse(stream, content_type=tipos[extension], filename=f'evidencia-{evidencia.pk}{extension}')
    response['X-Content-Type-Options'] = 'nosniff'
    return response
