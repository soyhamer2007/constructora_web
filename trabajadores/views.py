from configuracion.permisos import requiere_permiso
from django.shortcuts import render, redirect, get_object_or_404
from django.db.models import Q, Prefetch
from django.template.loader import render_to_string
from asignaciones.models import AsignacionProyecto
from django.db.models.deletion import ProtectedError
from django.http import JsonResponse
from django.urls import reverse
from .models import Trabajador
from .forms import TrabajadorForm
import qrcode
from .fotocheck import generar_fotocheck
from io import BytesIO
from django.http import HttpResponse


def filtrar_trabajadores(request, busqueda):
    trabajadores = Trabajador.objects.all().order_by('-fecha_registro', '-pk')
    if busqueda:
        trabajadores = trabajadores.filter(
            Q(dni__icontains=busqueda) |
            Q(nombres__icontains=busqueda) |
            Q(apellidos__icontains=busqueda)
        )
    for parametro, campo in [
        ('tipo', 'tipo_trabajador'), ('estado', 'estado'), ('cargo', 'cargo__iexact'),
    ]:
        valor = request.GET.get(parametro, '').strip()
        if valor:
            trabajadores = trabajadores.filter(**{campo: valor})
    return trabajadores.prefetch_related(Prefetch(
        'asignaciones', queryset=AsignacionProyecto.objects.vigentes().select_related('proyecto'),
        to_attr='asignaciones_vigentes',
    ))


def grupos_personal(trabajadores):
    return [
        {'tipo': tipo, 'titulo': titulo, 'descripcion': descripcion,
         'trabajadores': [persona for persona in trabajadores if persona.tipo_trabajador == tipo]}
        for tipo, titulo, descripcion in [
            ('administrativo', 'Personal de oficina', 'Equipo administrativo. Registra asistencia sin proyecto.'),
            ('obra', 'Personal de obra', 'Equipo operativo y sus asignaciones vigentes a proyectos.'),
        ]
    ]


@requiere_permiso('trabajadores', 'consultar')
def lista_trabajadores(request, form=None, trabajador_edicion=None):

    busqueda = request.GET.get('buscar', '').strip()

    trabajadores = filtrar_trabajadores(request, busqueda)

    if form is None and request.GET.get('modal') == 'editar':
        trabajador_edicion = get_object_or_404(Trabajador, pk=request.GET.get('id'))

    return render(
        request,
        'trabajadores/lista.html',
        {
            'trabajadores': trabajadores,
            'grupos_personal': grupos_personal(trabajadores),
            'busqueda': busqueda,
            'tipo_filtro': request.GET.get('tipo', ''),
            'estado_filtro': request.GET.get('estado', ''),
            'cargo_filtro': request.GET.get('cargo', '').lower(),
            'cargos': Trabajador.objects.order_by('cargo').values_list('cargo', flat=True).distinct(),
            'trabajador_edicion': trabajador_edicion,
            'datos_trabajador': form.data if form is not None else trabajador_edicion,
            'tipo_trabajador_seleccionado': (
                form.data.get('tipo_trabajador') or form.instance.tipo_trabajador
                if form is not None
                else trabajador_edicion.tipo_trabajador if trabajador_edicion else 'administrativo'
            ),
            'form': form,
        }
    )


@requiere_permiso('trabajadores', 'consultar')
def buscar_trabajadores(request):
    query = (request.GET.get('q') or '').strip()
    trabajadores = filtrar_trabajadores(request, query)

    resultados = []
    for trabajador in trabajadores:
        resultados.append({
            'id': trabajador.id,
            'dni': trabajador.dni,
            'nombres': trabajador.nombres,
            'apellidos': trabajador.apellidos,
            'cargo': trabajador.cargo,
            'tipo_trabajador': trabajador.tipo_trabajador,
            'tipo_trabajador_display': trabajador.get_tipo_trabajador_display(),
            'telefono': trabajador.telefono or '--',
            'correo': trabajador.correo or '--',
            'estado': trabajador.estado,
            'fecha_registro': trabajador.fecha_registro.strftime('%d/%m/%Y'),
            'nombre_completo': f'{trabajador.nombres} {trabajador.apellidos}',
            'qr_url': f'/trabajadores/qr/{trabajador.id}/',
        })

    return JsonResponse({
        'count': len(resultados),
        'results': resultados,
        'html': render_to_string('trabajadores/_grupos.html', {
            'grupos_personal': grupos_personal(trabajadores),
        }, request=request),
    })


@requiere_permiso('trabajadores', 'crear')
def nuevo_trabajador(request):
    if request.method == 'POST':
        form = TrabajadorForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('lista_trabajadores')
        return lista_trabajadores(request, form=form)

    return redirect(f"{reverse('lista_trabajadores')}?modal=crear")


@requiere_permiso('trabajadores', 'editar')
def editar_trabajador(request, id):
    trabajador = get_object_or_404(Trabajador, id=id)
    if request.method == 'POST':
        form = TrabajadorForm(request.POST, instance=trabajador)
        if form.is_valid():
            form.save()
            return redirect('lista_trabajadores')
        return lista_trabajadores(request, form=form, trabajador_edicion=trabajador)

    return redirect(f"{reverse('lista_trabajadores')}?modal=editar&id={trabajador.id}")


@requiere_permiso('trabajadores', 'eliminar')
def eliminar_trabajador(request, id):

    trabajador = get_object_or_404(Trabajador, id=id)

    if request.method == 'POST':
        try:
            trabajador.delete()
        except ProtectedError:
            return render(request, 'trabajadores/confirmar_eliminacion.html', {
                'trabajador': trabajador,
                'error': (
                    'Este trabajador tiene asignaciones registradas y no se puede eliminar. '
                    'Puede cambiar su estado a Inactivo para conservar su historial.'
                ),
            })
        return redirect('lista_trabajadores')

    return render(request, 'trabajadores/confirmar_eliminacion.html', {'trabajador': trabajador})

@requiere_permiso('trabajadores', 'consultar')
def generar_qr_trabajador(request, id):

    trabajador = get_object_or_404(Trabajador, id=id)

    # El QR contiene la llave primaria automática del trabajador.
    contenido = str(trabajador.pk)

    qr = qrcode.QRCode(
        version=1,
        box_size=10,
        border=4
    )

    qr.add_data(contenido)
    qr.make(fit=True)

    imagen = qr.make_image()

    buffer = BytesIO()
    imagen.save(buffer, format='PNG')

    return HttpResponse(
        buffer.getvalue(),
        content_type='image/png'
    )


@requiere_permiso('trabajadores', 'consultar')
def descargar_fotocheck(request, id):
    trabajador = get_object_or_404(Trabajador, pk=id)
    response = HttpResponse(generar_fotocheck(trabajador), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="fotocheck-{trabajador.pk}.pdf"'
    response['Cache-Control'] = 'private, no-store'
    return response


@requiere_permiso('trabajadores', 'consultar')
def ver_credencial(request, id):
    return render(request, 'trabajadores/credencial.html', {
        'trabajador': get_object_or_404(Trabajador, pk=id),
    })
