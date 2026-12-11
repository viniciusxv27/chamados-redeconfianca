"""Renova a versão do cache do Painel Diário/Parciais a cada gravação que muda os números (tempo real)."""
from django.db.models.signals import post_delete, post_save


def ligar():
    from gestao_metas.models import Competencia, LojaMeta, MetaConsultor, MetaLoja

    from .indicadores import tocar
    from .models import ContestacaoD1, Venda, VendaProduto, VendaServico, VerificacaoD1
    for modelo in (Venda, VendaProduto, VendaServico, VerificacaoD1, ContestacaoD1, MetaLoja, MetaConsultor, Competencia,
                   LojaMeta):
        post_save.connect(tocar, sender=modelo, dispatch_uid=f'painel-vendas-save-{modelo.__name__}', weak=False)
        post_delete.connect(tocar, sender=modelo, dispatch_uid=f'painel-vendas-delete-{modelo.__name__}', weak=False)
