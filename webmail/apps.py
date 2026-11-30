import logging

from django.apps import AppConfig


class WebmailConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'webmail'
    verbose_name = 'E-mail'

    def ready(self):
        # Aviso de e-mail novo (push): a vigia roda só nos workers do gunicorn (ver
        # webmail/avisos.py). Nunca derruba a subida do portal.
        try:
            from . import avisos
            avisos.garantir_vigia()
        except Exception:                                           # noqa: BLE001
            logging.getLogger('webmail.avisos').exception('A vigia de e-mail novo não ligou')
