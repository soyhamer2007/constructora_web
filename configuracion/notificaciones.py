"""Bandeja interna con destinatarios autorizados y eventos idempotentes."""
from hashlib import sha256

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone

from .models import Notification
from .permisos import puede_consultar
from .servicios import obtener_configuracion


TIPOS = {
    'stock_bajo': ('Inventario', 'inventario'),
    'nuevo_gasto': ('Gastos', 'finanzas'),
    'retraso_proyecto': ('Cronograma', 'avance'),
    'nueva_evidencia': ('Evidencias', 'proyectos'),
    'alerta_ia': ('Análisis IA', 'finanzas'),
    'incidencia_pendiente': ('Incidencias', 'incidencias'),
    'presupuesto_excedido': ('Presupuesto', 'finanzas'),
    'solicitud_material': ('Solicitudes de almacén', 'inventario'),
}


def crear_notificacion(tipo, titulo, mensaje, *, clave_evento=None, enlace='', prioridad='media'):
    """No envía correo ni crea tareas. Un evento solo se entrega una vez por usuario."""
    config = obtener_configuracion('notificaciones')
    if tipo not in TIPOS or not getattr(config, tipo, False) or not config.dentro_sistema:
        return 0
    valores = dict(tipo=tipo, titulo=titulo, mensaje=mensaje, enlace=enlace, prioridad=prioridad)
    Notification(**valores).clean()
    if prioridad not in dict(Notification._meta.get_field('prioridad').choices):
        raise ValidationError('Prioridad no válida.')
    clave = clave_evento or sha256(f'{tipo}|{titulo}|{mensaje}|{enlace}'.encode()).hexdigest()
    if len(clave) > 160:
        clave = sha256(clave.encode()).hexdigest()
    usuarios = get_user_model().objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(perfil__activo=True),
    ).select_related('perfil').distinct()
    creadas = 0
    for usuario in usuarios:
        if not puede_consultar(usuario, TIPOS[tipo][1]):
            continue
        if tipo == 'solicitud_material' and not (usuario.is_superuser or usuario.perfil.rol == 'administrador'):
            continue
        _, creado = Notification.objects.get_or_create(
            usuario=usuario, clave_evento=clave, defaults=valores,
        )
        creadas += creado
    return creadas


def notificaciones_visibles(usuario):
    tipos = [tipo for tipo, (_, modulo) in TIPOS.items() if puede_consultar(usuario, modulo)]
    return Notification.objects.filter(usuario=usuario, tipo__in=tipos)


def verificar_stock(material_id):
    from materiales.models import Material
    material = Material.objects.filter(pk=material_id).first()
    if material is None:
        return
    minimo = max(material.stock_minimo, obtener_configuracion('inventario').stock_minimo_global)
    if material.stock_actual <= minimo:
        crear_notificacion(
            'stock_bajo', 'Material sin stock' if material.stock_actual <= 0 else 'Material con stock bajo',
            f'{material.nombre}: {material.stock_actual} {material.unidad_medida}. Umbral de alerta: {minimo}.',
            clave_evento=f'stock:{material.pk}:{timezone.localdate()}',
            enlace=reverse('lista_materiales'),
            prioridad='critica' if material.stock_actual <= 0 else 'media',
        )


def verificar_actividad(actividad_id):
    from avance_obra.models import ActividadObra
    actividad = ActividadObra.objects.filter(pk=actividad_id).first()
    hoy = timezone.localdate()
    if (actividad is None or not actividad.fecha_fin_programada
            or actividad.fecha_fin_programada >= hoy
            or actividad.estado in {'finalizado', 'suspendido', 'suspendida'}
            or actividad.porcentaje_avance >= 100):
        return
    crear_notificacion(
        'retraso_proyecto', 'Actividad vencida',
        f'La actividad «{actividad.nombre}» venció el {actividad.fecha_fin_programada:%d/%m/%Y}.',
        clave_evento=f'actividad:{actividad.pk}:vencida:{actividad.fecha_fin_programada}',
        enlace=reverse('detalle_proyecto', args=[actividad.proyecto_id]) + '?pestana=avance#cronograma',
        prioridad='alta',
    )


def verificar_presupuesto(proyecto_id):
    from gastos.models import Gasto
    from proyectos.models import Proyecto
    proyecto = Proyecto.objects.filter(pk=proyecto_id).first()
    presupuesto = getattr(proyecto, 'presupuesto_aprobado', None)
    if presupuesto is None:
        return
    gasto = Gasto.objects.filter(proyecto=proyecto, estado__in=['registrado', 'pagado']).aggregate(total=Sum('monto'))['total']
    umbral = obtener_configuracion('finanzas').umbral_presupuesto
    excedido = gasto is not None and gasto > presupuesto
    proximo = gasto is not None and presupuesto > 0 and gasto * 100 >= presupuesto * umbral
    if excedido or proximo:
        crear_notificacion(
            'presupuesto_excedido', 'Presupuesto excedido' if excedido else 'Gasto próximo al presupuesto',
            f'{proyecto.nombre}: gastos registrados S/ {gasto:,.2f}; presupuesto S/ {presupuesto:,.2f}.',
            clave_evento=f'presupuesto:{proyecto.pk}:{excedido}:{timezone.localdate()}',
            enlace=reverse('detalle_proyecto', args=[proyecto.pk]) + '?pestana=gastos#finanzas',
            prioridad='critica' if excedido else 'alta',
        )


def verificar_incidencia(incidencia_id):
    from avance_obra.models import IncidenciaObra
    incidencia = IncidenciaObra.objects.filter(pk=incidencia_id).first()
    if incidencia and incidencia.estado in {'abierta', 'en_atencion'}:
        crear_notificacion(
            'incidencia_pendiente', 'Incidencia pendiente',
            f'{incidencia.titulo}: {incidencia.get_estado_display()}.',
            clave_evento=f'incidencia:{incidencia.pk}:{incidencia.estado}:{incidencia.prioridad}',
            enlace=reverse('detalle_proyecto', args=[incidencia.proyecto_id]) + '#incidencias',
            prioridad=incidencia.prioridad,
        )
