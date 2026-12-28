"""Renova o cache do Painel Diário/Parciais a cada gravação que muda os números (tempo real).

Venda e auditoria renovam só o que depende de venda; meta, loja e foto da loja renovam tudo. Dentro de uma transação, renova de novo
no commit: quem lesse no meio guardaria o número antigo com a versão nova.
"""
from django.db import transaction
from django.db.models.signals import post_delete, post_save


def _ao_gravar(renovar):
    def receptor(using=None, **_kwargs):
        renovar()
        if transaction.get_connection(using).in_atomic_block:
            transaction.on_commit(renovar, using=using)
    return receptor


def ligar():
    from gestao_metas.models import Competencia, LojaMeta, MetaConsultor, MetaLoja
    from users.models import FotoSetor

    from .indicadores import tocar, tocar_vendas
    from .models import ContestacaoD1, Venda, VendaProduto, VendaServico, VerificacaoD1
    for receptor, modelos in ((_ao_gravar(tocar_vendas), (Venda, VendaProduto, VendaServico, VerificacaoD1, ContestacaoD1)),
                              (_ao_gravar(tocar), (MetaLoja, MetaConsultor, Competencia, LojaMeta, FotoSetor))):
        for modelo in modelos:
            post_save.connect(receptor, sender=modelo, dispatch_uid=f'painel-vendas-save-{modelo.__name__}', weak=False)
            post_delete.connect(receptor, sender=modelo, dispatch_uid=f'painel-vendas-delete-{modelo.__name__}', weak=False)
