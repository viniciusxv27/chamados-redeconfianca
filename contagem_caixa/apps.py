from django.apps import AppConfig


class ContagemCaixaConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'contagem_caixa'
    verbose_name = 'Contagem de Caixa'

    def ready(self):
        # A venda do portal muda o dia do caixa (Vendas Portal, ALLIED, Agoracred, Renova) — 22/12/2026.
        from .vendas_portal import conectar_sinais
        conectar_sinais()
