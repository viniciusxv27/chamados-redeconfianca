"""Renova o cache do Painel Diário/Parciais a cada gravação que muda os números (tempo real).

Venda e auditoria renovam só o que depende de venda; meta, loja e foto da loja renovam tudo. Dentro de uma transação, renova de novo
no commit: quem lesse no meio guardaria o número antigo com a versão nova. Venda trazida do Vivo GO que alguém corrige ou
apaga renova também o mês dela na carga (vendas/carga_vivogo.py).
"""
from functools import partial

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.utils import timezone


def _ao_gravar(renovar):
    def receptor(instance=None, using=None, **_kwargs):
        faz, mes = renovar, _mes_da_carga(instance)
        if mes:
            from .indicadores import tocar_carga
            faz = partial(tocar_carga, mes)
        faz()
        if transaction.get_connection(using).in_atomic_block:
            transaction.on_commit(faz, using=using)
    return receptor


def _mes_da_carga(instance):
    """O mês da venda, se ela veio do Vivo GO. Do item, só quando a venda já está na memória: sem consulta a mais."""
    from .models import Venda
    venda = instance if isinstance(instance, Venda) else getattr(instance, '_state', None) and instance._state.fields_cache.get('venda')
    if getattr(venda, 'origem', '') != 'VIVOGO' or not hasattr(venda.data_venda, 'astimezone'):
        return None
    return timezone.localtime(venda.data_venda).date().replace(day=1)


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
