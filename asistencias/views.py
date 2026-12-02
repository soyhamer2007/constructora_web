from configuracion.permisos import requiere_permiso
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.db.models import Q
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.views.decorators.http import require_POST
from .servicios import proyectos_del_trabajador, registrar_marcacion
from django.core.paginator import Paginator
from .forms import AsistenciaForm
from .models import Asistencia
from trabajadores.models import Trabajador
from proyectos.models import Proyecto


@login_required
@requiere_permiso('asistencias', 'consultar')
def lista_asistencias(request):
    asistencias = Asistencia.objects.select_related(
        'trabajador',
        'proyecto'
    ).all()

    hoy = Asistencia.objects.filter(fecha=timezone.localdate())
    ultimas = hoy.order_by('trabajador_id', '-hora', '-pk').values('trabajador_id', 'tipo')
    estados = {}
    for registro in ultimas:
        estados.setdefault(registro['trabajador_id'], registro['tipo'])
    resumen = {'hoy': hoy.count(), 'presentes': sum(tipo == 'entrada' for tipo in estados.values()),
               'obras': hoy.exclude(proyecto=None).values('proyecto_id').distinct().count()}
    busqueda = request.GET.get('buscar', '').strip()[:150]
    tipo = request.GET.get('tipo', '')
    if busqueda:
        for palabra in busqueda.split():
            asistencias = asistencias.filter(Q(trabajador__nombres__icontains=palabra) |
                                            Q(trabajador__apellidos__icontains=palabra) | Q(trabajador__dni__icontains=palabra))
    if tipo in {'entrada', 'salida'}:
        asistencias = asistencias.filter(tipo=tipo)

    proyecto = request.GET.get('proyecto', '')
    ambito = request.GET.get('ambito', '')
    if ambito == 'oficina':
        asistencias = asistencias.filter(proyecto__isnull=True)
    elif ambito == 'obra':
        asistencias = asistencias.filter(proyecto__isnull=False)
    if proyecto.isascii() and proyecto.isdigit() and len(proyecto) <= 18:
        asistencias = asistencias.filter(proyecto_id=proyecto)
    asistencias = Paginator(asistencias, 50).get_page(request.GET.get('page'))
    return render(
        request,
        'asistencias/lista.html',
        {
            'asistencias': asistencias, 'ambito': ambito, 'proyecto_filtro': proyecto,
            'resumen': resumen, 'busqueda': busqueda, 'tipo_filtro': tipo,
            'page_obj': asistencias, 'server_pagination': True,
            'trabajadores': Trabajador.objects.filter(estado='activo').order_by('nombres'),
            'proyectos': Proyecto.objects.all().order_by('nombre'),
        }
    )


@login_required
@requiere_permiso('asistencias', 'crear')
def registrar_asistencia(request):
    form = AsistenciaForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            form.save()
        except ValidationError as exc:
            form.add_error(None, ' '.join(exc.messages))
        else:
            return redirect('lista_asistencias')
    return render(request, 'asistencias/registro.html', {'form': form,
        'titulo': 'Registrar asistencia', 'volver': 'lista_asistencias'},
        status=400 if request.method == 'POST' else 200)


@login_required
@requiere_permiso('asistencias', 'crear')
def escanear_qr(request):
    return render(request, 'asistencias/escanear_qr.html')


@login_required
@requiere_permiso('asistencias', 'consultar')
def buscar_trabajador_qr(request):

    trabajador_id = request.GET.get('trabajador_id', '').strip()

    if (not trabajador_id.isascii() or not trabajador_id.isdecimal()
            or len(trabajador_id) > 19
            or not 0 < int(trabajador_id) <= 9223372036854775807):
        return JsonResponse({
            'ok': False,
            'mensaje': 'El QR debe contener un ID de trabajador válido.'
        })

    try:
        trabajador = Trabajador.objects.get(
            pk=int(trabajador_id)
        )
    except Trabajador.DoesNotExist:
        return JsonResponse({
            'ok': False,
            'mensaje': 'No existe ningún trabajador con ese código QR.'
        })

    if trabajador.estado != 'activo':
        return JsonResponse({
            'ok': False,
            'mensaje': 'El trabajador está inactivo.'
        })

    return JsonResponse({
        'ok': True,
        'trabajador': {
            'id': trabajador.id,
            'dni': trabajador.dni,
            'nombres': trabajador.nombres,
            'apellidos': trabajador.apellidos,
            'cargo': trabajador.cargo,
            'tipo_trabajador': trabajador.tipo_trabajador,
            'requiere_proyecto': trabajador.tipo_trabajador == 'obra',
            'proyectos': list(proyectos_del_trabajador(trabajador).values('id', 'nombre')),

        }
    })

@login_required
@requiere_permiso('asistencias', 'crear')
@require_POST
def registrar_asistencia_qr(request):
    trabajador_id = request.POST.get('trabajador_id', '')
    proyecto_id = request.POST.get('proyecto_id', '')
    for valor in (trabajador_id, proyecto_id):
        if valor and (not valor.isascii() or not valor.isdecimal()
                      or len(valor) > 18 or int(valor) <= 0):
            return JsonResponse({'ok': False, 'mensaje': 'Identificadores inválidos.'}, status=400)
    if not trabajador_id:
        return JsonResponse({'ok': False, 'mensaje': 'No se recibió el trabajador.'}, status=400)
    try:
        asistencia = registrar_marcacion(trabajador_id=trabajador_id, proyecto_id=proyecto_id or None)
    except Trabajador.DoesNotExist:
        return JsonResponse({'ok': False, 'mensaje': 'El trabajador ya no está disponible.'}, status=404)
    except ValidationError as exc:
        return JsonResponse({'ok': False, 'mensaje': ' '.join(exc.messages)}, status=400)
    return JsonResponse({
        'ok': True, 'tipo': asistencia.tipo,
        'mensaje': f'{asistencia.get_tipo_display()} registrada correctamente.',
        'hora': asistencia.hora.strftime('%H:%M:%S'),
        'trabajador': str(asistencia.trabajador),
        'proyecto': asistencia.proyecto.nombre if asistencia.proyecto_id else None,
        'ambito': 'obra' if asistencia.proyecto_id else 'oficina',
    })
