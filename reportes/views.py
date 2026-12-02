"""Vistas delgadas: autorización, selección, servicios y descarga."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.utils.text import slugify
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .catalogo import EXPORTACIONES_EXCEL, REPORTES_PDF
from .forms import SeleccionProyectoForm
from .permisos import puede_generar, puede_ver_reportes
from .servicios.fechas import instante_reporte


def _configuracion_reportes():
    from configuracion.servicios import obtener_configuracion
    return obtener_configuracion('reportes')


def _empresa():
    from configuracion.servicios import obtener_empresa
    return obtener_empresa()


def _prefijo_archivo(empresa):
    nombre = getattr(empresa, 'nombre_comercial', '') or 'IIC INGENIEROS'
    return 'IIC' if nombre == 'IIC INGENIEROS' else (slugify(nombre)[:48] or 'empresa')


def _seleccion(request, obligatorio=False):
    form = SeleccionProyectoForm(request.GET)
    if not form.is_valid():
        raise Http404('El proyecto seleccionado no existe.')
    proyecto = form.cleaned_data['proyecto']
    if obligatorio and proyecto is None:
        raise Http404('Selecciona un proyecto para generar este reporte.')
    return proyecto


@login_required
@require_GET
@never_cache
def inicio(request):
    if not puede_ver_reportes(request.user):
        raise PermissionDenied('Tu cuenta no está autorizada para generar reportes.')
    configuracion = _configuracion_reportes()
    form = SeleccionProyectoForm(request.GET or None)
    proyecto = None
    valido = not form.is_bound or form.is_valid()
    if form.is_bound and valido:
        proyecto = form.cleaned_data['proyecto']
    return render(request, 'reportes/inicio.html', {
        'form': form, 'proyecto': proyecto, 'seleccion_valida': valido,
        'reportes_pdf': [r for r in REPORTES_PDF
                         if r['tipo'] in configuracion.tipos_habilitados
                         and puede_generar(request.user, r['tipo'])],
        'exportaciones': [r for r in EXPORTACIONES_EXCEL if puede_generar(request.user, r['tipo'])],
    }, status=200 if valido else 400)


@login_required
@require_GET
@never_cache
def descargar_pdf(request, tipo):
    if tipo not in {r['tipo'] for r in REPORTES_PDF}:
        raise Http404('Tipo de reporte no disponible.')
    if not puede_generar(request.user, tipo):
        raise PermissionDenied('No tienes permiso para descargar este reporte.')
    configuracion = _configuracion_reportes()
    if tipo not in configuracion.tipos_habilitados:
        raise Http404('Este reporte está deshabilitado en la configuración.')
    proyecto = _seleccion(request, obligatorio=tipo != 'materiales')
    from .servicios.datos import obtener_datos_materiales, obtener_datos_proyecto
    from .servicios.pdf import generar_pdf
    datos = obtener_datos_materiales(proyecto) if tipo == 'materiales' else obtener_datos_proyecto(proyecto)
    empresa = _empresa()
    archivo = generar_pdf(tipo, datos, empresa=empresa, configuracion=configuracion)
    alcance = f'proyecto-{proyecto.pk}' if proyecto else 'general'
    return FileResponse(archivo, as_attachment=True, content_type='application/pdf',
                        filename=f'{_prefijo_archivo(empresa)}-{tipo}-{alcance}-{instante_reporte():%Y%m%d}.pdf')


@login_required
@require_GET
@never_cache
def descargar_excel(request, tipo):
    if tipo not in {r['tipo'] for r in EXPORTACIONES_EXCEL}:
        raise Http404('Tipo de exportación no disponible.')
    if not puede_generar(request.user, tipo):
        raise PermissionDenied('No tienes permiso para exportar esta información.')
    proyecto = _seleccion(request)
    from .servicios.excel import generar_excel
    empresa = _empresa()
    archivo = generar_excel(tipo, proyecto, empresa=empresa, configuracion=_configuracion_reportes())
    alcance = f'proyecto-{proyecto.pk}' if proyecto else 'general'
    return FileResponse(archivo, as_attachment=True,
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        filename=f'{_prefijo_archivo(empresa)}-{tipo}-{alcance}-{instante_reporte():%Y%m%d}.xlsx')
