import json
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import formulario_seccion, CatalogFormSet
from .models import SystemConfiguration, UserPreference, CatalogOption, Notification, AuditEvent
from .servicios import obtener_configuracion, obtener_empresa, obtener_preferencias, puede_administrar
from .notificaciones import TIPOS, notificaciones_visibles
from .permisos import puede_consultar


CATEGORIAS = [
    {'clave': 'preferencias', 'titulo': 'Preferencias del usuario', 'descripcion': 'Tu tema, navegación y forma de trabajar con los datos.', 'icono': 'sliders', 'personal': True},
    {'clave': 'empresa', 'titulo': 'Información empresarial', 'descripcion': 'Identidad, logo y datos de la constructora para sus documentos.', 'icono': 'buildings'},
    {'clave': 'proyectos', 'titulo': 'Proyectos y obras', 'descripcion': 'Estados de obra y umbrales para detectar desviaciones de avance.', 'icono': 'building-gear'},
    {'clave': 'inventario', 'titulo': 'Inventario y almacén', 'descripcion': 'Stock mínimo, responsables y aprobación de salidas de materiales.', 'icono': 'box-seam'},
    {'clave': 'finanzas', 'titulo': 'Configuración financiera', 'descripcion': 'Moneda, precisión y categorías de gastos de las obras.', 'icono': 'wallet2'},
    {'clave': 'notificaciones', 'titulo': 'Notificaciones', 'descripcion': 'Eventos que requieren atención y canales de comunicación.', 'icono': 'bell'},
    {'clave': 'seguridad', 'titulo': 'Seguridad y accesos', 'descripcion': 'Sesiones, contraseñas, intentos de acceso y auditoría.', 'icono': 'shield-lock'},
    {'clave': 'ia', 'titulo': 'Asistente IA', 'descripcion': 'Activa el asistente y programa análisis de proyectos.', 'icono': 'stars'},
    {'clave': 'reportes', 'titulo': 'Reportes y documentos', 'descripcion': 'Logo, encabezados y reportes PDF disponibles.', 'icono': 'file-earmark-bar-graph'},
    {'clave': 'evidencias', 'titulo': 'Evidencias de obra', 'descripcion': 'Categorías, formatos y tamaño de fotografías de campo.', 'icono': 'images'},
    {'clave': 'sistema', 'titulo': 'Sistema', 'descripcion': 'Identificación del espacio de gestión de la constructora.', 'icono': 'gear'},
]


@login_required
def inicio(request):
    return render(request, 'configuracion/inicio.html', {'categorias': CATEGORIAS,
        'puede_administrar': puede_administrar(request.user), 'empresa': obtener_empresa()})


@login_required
def seccion(request, clave):
    categoria = next((item for item in CATEGORIAS if item['clave'] == clave), None)
    if categoria is None:
        raise Http404('Categoría no disponible.')
    if clave != 'preferencias' and not puede_administrar(request.user):
        raise PermissionDenied('Solo los administradores pueden modificar la configuración empresarial.')
    instancia = obtener_preferencias(request.user) if clave == 'preferencias' else obtener_configuracion(clave)
    form = formulario_seccion(clave)(request.POST or None, request.FILES or None, instance=instancia)
    catalogo = None
    if clave in {'proyectos', 'finanzas', 'evidencias'}:
        catalogo = CatalogFormSet(request.POST if request.method == 'POST' else None,
            queryset=CatalogOption.objects.filter(ambito=clave), prefix='catalogo')
    if request.method == 'POST':
        valido = form.is_valid()
        if catalogo is not None:
            valido = catalogo.is_valid() and valido
        if valido:
            with transaction.atomic():
                SystemConfiguration.objects.get_or_create(pk=1)
                form.save()
                if catalogo is not None:
                    for opcion in catalogo.save(commit=False):
                        opcion.ambito = clave
                        opcion.sistema_id = 1
                        opcion.full_clean()
                        opcion.save()
            messages.success(request, 'Configuración guardada correctamente.')
            return redirect('configuracion:seccion', clave=clave)
    return render(request, 'configuracion/formulario.html', {'categoria': categoria, 'form': form,
        'catalogo': catalogo, 'puede_administrar': puede_administrar(request.user)}, status=400 if request.method == 'POST' else 200)


@login_required
@require_POST
def preferencias_rapidas(request):
    try:
        datos = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'error': 'Preferencias inválidas.'}, status=400)
    if not isinstance(datos, dict) or set(datos) - {'compact', 'dense', 'pageSize'}:
        return JsonResponse({'error': 'Preferencias inválidas.'}, status=400)
    if any(clave in datos and not isinstance(datos[clave], bool) for clave in ('compact', 'dense')):
        return JsonResponse({'error': 'Preferencias inválidas.'}, status=400)
    if 'pageSize' in datos and (type(datos['pageSize']) is not int or datos['pageSize'] not in {10, 25, 50}):
        return JsonResponse({'error': 'Cantidad de registros inválida.'}, status=400)
    preferencia = obtener_preferencias(request.user)
    for clave, campo in {'compact': 'menu_compacto', 'dense': 'tablas_compactas', 'pageSize': 'filas_por_pagina'}.items():
        if clave in datos:
            setattr(preferencia, campo, datos[clave])
    preferencia.full_clean()
    preferencia.save()
    return JsonResponse({'guardado': True})


@login_required
def notificaciones(request):
    avisos = notificaciones_visibles(request.user)
    estado = request.GET.get('estado', '')
    tipo = request.GET.get('tipo', '')
    if estado == 'pendientes':
        avisos = avisos.filter(leida=False)
    elif estado == 'leidas':
        avisos = avisos.filter(leida=True)
    if tipo:
        avisos = avisos.filter(tipo=tipo)
    pagina = Paginator(avisos, 20).get_page(request.GET.get('page'))
    parametros = request.GET.copy()
    parametros.pop('page', None)
    return render(request, 'configuracion/notificaciones.html', {
        'page_obj': pagina, 'estado': estado, 'tipo': tipo,
        'tipos': [(clave, etiqueta) for clave, (etiqueta, modulo) in TIPOS.items()
                  if puede_consultar(request.user, modulo)],
        'filtros_paginacion': parametros.urlencode(),
    })


@login_required
@require_POST
def marcar_leida(request, pk):
    notificacion = get_object_or_404(notificaciones_visibles(request.user), pk=pk)
    notificacion.leida = True
    notificacion.save(update_fields=['leida'])
    return redirect('configuracion:notificaciones')


@login_required
def auditoria(request):
    if not puede_administrar(request.user):
        raise PermissionDenied
    pagina = Paginator(AuditEvent.objects.select_related('usuario'), 30).get_page(request.GET.get('page'))
    return render(request, 'configuracion/auditoria.html', {'page_obj': pagina})
