"""Eventos de negocio diferidos hasta confirmar la transacción."""
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.urls import reverse


def despues_de_guardar(funcion):
    # Una notificación fallida no revierte una operación ya confirmada.
    transaction.on_commit(funcion, robust=True)


@receiver(post_save, sender='gastos.Gasto', dispatch_uid='configuracion_gasto')
def nuevo_gasto(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        from .notificaciones import crear_notificacion
        despues_de_guardar(lambda: crear_notificacion('nuevo_gasto', 'Nuevo gasto registrado',
            f'Se registró un gasto de S/ {instance.monto} en el proyecto {instance.proyecto_id}.',
            clave_evento=f'gasto:{instance.pk}', enlace=reverse('detalle_proyecto', args=[instance.proyecto_id]) + '?pestana=gastos#finanzas'))
    if not raw:
        from .notificaciones import verificar_presupuesto
        despues_de_guardar(lambda: verificar_presupuesto(instance.proyecto_id))


@receiver(post_save, sender='proyectos.EvidenciaProyecto', dispatch_uid='configuracion_evidencia')
def nueva_evidencia(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        from .notificaciones import crear_notificacion
        despues_de_guardar(lambda: crear_notificacion('nueva_evidencia', 'Nueva evidencia de obra',
            f'Se registró la evidencia «{instance.titulo}» en el proyecto {instance.proyecto_id}.',
            clave_evento=f'evidencia:{instance.pk}',
            enlace=reverse('detalle_evidencia', args=[instance.proyecto_id, instance.pk]), prioridad='baja'))


@receiver(post_save, sender='materiales.Material', dispatch_uid='configuracion_stock')
def cambio_stock(sender, instance, raw=False, **kwargs):
    if not raw:
        from .notificaciones import verificar_stock
        despues_de_guardar(lambda: verificar_stock(instance.pk))


@receiver(post_save, sender='avance_obra.ActividadObra', dispatch_uid='configuracion_retraso')
def cambio_actividad(sender, instance, raw=False, **kwargs):
    if not raw:
        from .notificaciones import verificar_actividad
        despues_de_guardar(lambda: verificar_actividad(instance.pk))


@receiver(post_save, sender='avance_obra.IncidenciaObra', dispatch_uid='configuracion_incidencia')
def cambio_incidencia(sender, instance, raw=False, **kwargs):
    if not raw:
        from .notificaciones import verificar_incidencia
        despues_de_guardar(lambda: verificar_incidencia(instance.pk))


@receiver(post_save, sender='configuracion.MovementControl', dispatch_uid='configuracion_solicitud')
def solicitud_material(sender, instance, raw=False, **kwargs):
    if not raw and instance.estado == 'pendiente':
        from .notificaciones import crear_notificacion
        despues_de_guardar(lambda: crear_notificacion(
            'solicitud_material', 'Salida de material pendiente',
            f'Solicitud #{instance.pk}: {instance.cantidad} de {instance.material.nombre}.',
            clave_evento=f'solicitud:{instance.pk}', enlace=reverse('configuracion:movimientos'),
        ))
