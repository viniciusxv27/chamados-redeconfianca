from django.apps import AppConfig


class AdvertenciasConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'advertencias'
    verbose_name = 'Advertências'

    def ready(self):
        from . import signals  # noqa: F401 — liga o chamado à advertência
