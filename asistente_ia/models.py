from django.conf import settings
from django.db import models


class MemoriaAsistente(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memoria_asistente")
    preferencias = models.JSONField(default=dict, blank=True)
    actualizada = models.DateTimeField(auto_now=True)


class IntercambioAsistente(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="intercambios_asistente")
    conversacion = models.CharField(max_length=64, blank=True, db_index=True)
    pregunta = models.TextField(blank=True)
    respuesta = models.TextField(blank=True)
    tipo = models.CharField(max_length=64, blank=True)
    social = models.BooleanField(default=False)
    proyecto_seleccionado = models.PositiveBigIntegerField(null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["usuario", "social", "-id"], name="ia_mem_usuario_social_idx")]
