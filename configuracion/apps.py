from django.apps import AppConfig


class ConfiguracionConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'configuracion'
    verbose_name = 'Configuración empresarial'

    def ready(self):
        from . import signals  # noqa: F401
        from .seguridad import registrar_senales
        registrar_senales()
