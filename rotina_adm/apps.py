from django.apps import AppConfig


class RotinaAdmConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'rotina_adm'
    verbose_name = 'Rotina ADM'

    def ready(self):
        # Popup: contagem LVUT começada não se abandona (30/11/2026).
        from . import popup_checkers  # noqa: F401
