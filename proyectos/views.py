from configuracion.permisos import requiere_permiso
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from configuracion.permisos import puede_operar
from django.shortcuts import render, redirect, get_object_or_404
from .models import Proyecto


@requiere_permiso('proyectos', 'consultar')
def lista_proyectos(request):

    proyectos = Proyecto.objects.all().order_by('-fecha_registro', '-pk')

    return render(
        request,
        'proyectos/lista.html',
        {
            'proyectos': proyectos
        }
    )


def _formulario_proyecto(request, proyecto=None):
    from configuracion.servicios import opciones_catalogo

    estados = opciones_catalogo('proyectos', actual=proyecto.estado if proyecto else None)
    campos = ('nombre', 'descripcion', 'ubicacion', 'fecha_inicio', 'fecha_fin', 'estado')
    puede_finanzas = puede_operar(request.user, 'finanzas', 'editar')
    if puede_finanzas:
        campos += ('presupuesto_aprobado',)
    datos = {}
    for campo in campos:
        valor = getattr(proyecto, campo, '') if proyecto else ''
        datos[campo] = valor.isoformat() if hasattr(valor, 'isoformat') else (valor or '')
    errores = []
    if request.method == 'POST':
        datos = {campo: request.POST.get(campo, '') for campo in campos}
        if datos['estado'] not in dict(estados):
            errores.append('Selecciona un estado de proyecto habilitado.')
        else:
            instancia = proyecto or Proyecto()
            for campo in campos:
                setattr(instancia, campo, datos[campo] or None if campo in {'fecha_fin', 'presupuesto_aprobado'} else datos[campo])
            try:
                # El catálogo administrativo valida el estado; el modelo sigue
                # validando fechas, longitudes y los demás datos del proyecto.
                instancia.full_clean(exclude=['estado'])
            except ValidationError as error:
                errores.extend(error.messages)
            else:
                instancia.save()
                return redirect('lista_proyectos')
    return render(request, 'proyectos/formulario.html', {
        'proyecto': proyecto, 'datos': datos, 'estados': estados, 'errores': errores,
        'puede_finanzas': puede_finanzas,
    }, status=400 if errores else 200)


@requiere_permiso('proyectos', 'crear')
def nuevo_proyecto(request):
    return _formulario_proyecto(request)


@requiere_permiso('proyectos', 'editar')
def editar_proyecto(request, id):
    proyecto = get_object_or_404(Proyecto, id=id)
    return _formulario_proyecto(request, proyecto)


@requiere_permiso('proyectos', 'eliminar')
def eliminar_proyecto(request, id):

    proyecto = get_object_or_404(Proyecto, id=id)

    if request.method == 'POST':
        if (proyecto.actividades_obra.exists() or proyecto.evidencias.exists()
                or proyecto.asistencias.exists() or proyecto.movimientos_materiales.exists()):
            return render(request, 'proyectos/eliminar.html', {
                'proyecto': proyecto, 'error': 'Este proyecto tiene historial operativo. Cambia su estado para conservarlo.',
            }, status=400)
        try:
            proyecto.delete()
        except ProtectedError:
            return render(request, 'proyectos/eliminar.html', {
                'proyecto': proyecto, 'error': 'El proyecto tiene registros relacionados que deben conservarse.',
            }, status=400)
        return redirect('lista_proyectos')

    return render(
        request,
        'proyectos/eliminar.html',
        {
            'proyecto': proyecto
        }
    )
