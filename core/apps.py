from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'
    
    def ready(self):
        """Importar signals quando o app estiver pronto"""
        import core.signals
        from core.desempenho import ligar_sinais
        ligar_sinais()
