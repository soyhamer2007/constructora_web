"""Retira archivos únicamente cuando la eliminación queda confirmada en la BD."""
import logging

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import EvidenciaProyecto


logger = logging.getLogger(__name__)


@receiver(post_delete, sender=EvidenciaProyecto, dispatch_uid='proyectos.eliminar_archivos_evidencia')
def eliminar_archivos_evidencia(sender, instance, using, **kwargs):
    archivos = [(campo.storage, campo.name) for campo in (instance.imagen, instance.miniatura) if campo.name]

    def eliminar():
        for storage, nombre in archivos:
            try:
                storage.delete(nombre)
            except Exception:
                logger.exception('No se pudo eliminar el archivo de evidencia: %s', nombre)

    transaction.on_commit(eliminar, using=using)
