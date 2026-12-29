"""As vendas do portal (/vendas/nova/) na Contagem de Caixa — 22/12/2026.

Pedido (/contagem-caixa/loja/<id>/):
- "Vivo go EA" vira "Vendas Portal": a soma do que foi pago em **Dinheiro** nas vendas da loja no dia, sem editar;
- "ALLIED (qtd.)": quantas vendas com **Renova Alied** (detalhe: nº do pedido e valor, com link para a venda);
- "Agoracred": quantos pagamentos em **Agora Cred** (detalhe: nº do contrato e valor);
- "Renova": quantos **Renova Vini**, cruzados com o checklist do /renova/ (o código RN-000123 da venda).

Agoracred e Renova continuam guardados em R$ no dia (``agoracred`` e ``renova``): são eles que saem do SAP na
divergência e da Entrada no saldo. A tela mostra a quantidade; o valor vem no detalhe.

Vale de ``INICIO`` em diante: até novembro/2026 o "Vivo go EA" era digitado (502 dias) e as lojas ainda não
lançavam tudo no portal — esses dias ficam como estão, só sem edição. Item excluído no D-1 não conta.

O dia é refeito quando uma venda muda (sinais em ``conectar_sinais``, depois do commit) e ao abrir a tela da loja
ou a visão geral (``sincronizar``) — nada aqui avisa gerente: o aviso continua saindo na importação do SAP.
"""
import logging
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)

ZERO = Decimal('0.00')
INICIO = date(2026, 12, 1)
_CODIGO_RENOVA = re.compile(r'(\d+)')


def automatico(data):
    """O dia é preenchido pelo portal (e não pela loja)?"""
    return data >= INICIO


def _url_venda(pk):
    return reverse('vendas:venda_detail', args=[pk])


def _renova_pk(codigo):
    m = _CODIGO_RENOVA.search(codigo or '')
    return int(m.group(1)) if m else None


def _vazio():
    return {'tem_venda': False, 'dinheiro': ZERO, 'dinheiro_vendas': 0, 'allied': [], 'agoracred': [], 'renova': [],
            'renova_sem_venda': []}


def detalhes(loja_ids, de, ate):
    """{(loja_id, data): o que o portal tem do dia} — poucas consultas, qualquer que seja o período."""
    from renova.models import Renova
    from vendas.models import PagamentoVenda, Venda, VendaProduto

    loja_ids = list(loja_ids)
    saida = defaultdict(_vazio)
    if not loja_ids or de > ate:
        return saida
    # As trazidas do Vivo GO não têm pagamento: contar com elas diria que o dia foi lançado no portal, com dinheiro zero.
    vendas = Venda.objects.do_portal().filter(loja_id__in=loja_ids, data_venda__date__range=(de, ate))
    for r in vendas.annotate(dia=TruncDate('data_venda')).values('loja_id', 'dia').annotate(n=Count('id')).order_by():
        saida[(r['loja_id'], r['dia'])]['tem_venda'] = True

    pagamentos = (PagamentoVenda.objects.filter(venda__in=vendas.values('pk'))
                  .annotate(dia=TruncDate('venda__data_venda')))
    for r in (pagamentos.filter(forma='DINHEIRO').values('venda__loja_id', 'dia')
              .annotate(s=Sum('valor'), n=Count('venda', distinct=True)).order_by()):
        d = saida[(r['venda__loja_id'], r['dia'])]
        d['dinheiro'] += r['s'] or ZERO
        d['dinheiro_vendas'] += r['n']
    # Venda de antes da divisão do pagamento (27/10/2026): a forma está só na própria venda.
    for v in (vendas.filter(forma_pagamento='DINHEIRO', pagamentos__isnull=True)
              .annotate(dia=TruncDate('data_venda')).prefetch_related('produtos')):
        d = saida[(v.loja_id, v.dia)]
        d['dinheiro'] += v.total or ZERO
        d['dinheiro_vendas'] += 1
    for p in (pagamentos.filter(forma='AGORACRED').values('venda__loja_id', 'dia', 'venda_id', 'valor', 'contrato')
              .order_by('venda_id', 'id')):
        saida[(p['venda__loja_id'], p['dia'])]['agoracred'].append(
            {'numero': (p['contrato'] or '').strip(), 'valor': p['valor'] or ZERO, 'venda': p['venda_id'],
             'url': _url_venda(p['venda_id'])})

    itens = (VendaProduto.objects.filter(Q(renova_vini=True) | Q(renova_alied=True), venda__in=vendas.values('pk'),
                                         d1_excluido=False)
             .annotate(dia=TruncDate('venda__data_venda'))
             .values('venda__loja_id', 'dia', 'venda_id', 'nome_produto', 'renova_vini', 'renova_vini_valor',
                     'renova_codigo', 'renova_alied', 'renova_alied_valor', 'renova_alied_pedido')
             .order_by('venda_id', 'id'))
    vinis = []
    for i in itens:
        chave = (i['venda__loja_id'], i['dia'])
        if i['renova_alied']:
            saida[chave]['allied'].append(
                {'numero': (i['renova_alied_pedido'] or '').strip(), 'valor': i['renova_alied_valor'] or ZERO,
                 'venda': i['venda_id'], 'url': _url_venda(i['venda_id']), 'aparelho': i['nome_produto']})
        if i['renova_vini']:
            linha = {'numero': (i['renova_codigo'] or '').strip(), 'valor': i['renova_vini_valor'] or ZERO,
                     'venda': i['venda_id'], 'url': _url_venda(i['venda_id']), 'aparelho': i['nome_produto'],
                     'renova': None}
            saida[chave]['renova'].append(linha)
            vinis.append(linha)

    # O cruzamento com o /renova/: o código da venda aponta o checklist; checklist aprovado da loja no dia sem
    # venda nenhuma apontando para ele também aparece (o aparelho entrou e a venda não registrou o Renova).
    pks = {pk for pk in (_renova_pk(l['numero']) for l in vinis) if pk}
    do_periodo = list(Renova.objects.filter(Q(pk__in=pks) | Q(loja_id__in=loja_ids, data_avaliacao__range=(de, ate)))
                      .only('id', 'loja_id', 'data_avaliacao', 'parecer', 'aprovacao', 'recebimento', 'modelo'))
    por_pk = {r.pk: r for r in do_periodo}
    usados = set()
    for linha in vinis:
        r = por_pk.get(_renova_pk(linha['numero']))
        if r is not None:
            usados.add(r.pk)
            linha['renova'] = _resumo_renova(r)
    for r in do_periodo:
        if r.pk in usados or r.loja_id not in loja_ids or not (de <= r.data_avaliacao <= ate):
            continue
        if r.parecer == 'NAO_APROVADO' or r.aprovacao == Renova.REPROVADA:
            continue
        saida[(r.loja_id, r.data_avaliacao)]['renova_sem_venda'].append(_resumo_renova(r))
    return saida


def _resumo_renova(r):
    return {'codigo': r.codigo, 'url': reverse('renova:detalhe', args=[r.pk]), 'situacao': r.get_aprovacao_display(),
            'recebimento': r.get_recebimento_display(), 'modelo': r.modelo}


def valores_do_dia(info):
    """Os campos do dia que vêm do portal.

    Dia sem nenhuma venda no portal fica sem Vendas Portal ("a contar" na visão geral), e não R$ 0: em dezembro/2026
    o portal tinha R$ 560 em dinheiro contra 337 dias com SAP — zerar poria o mês inteiro em Atenção e o popup de
    divergência na tela de todo gerente. Com alguma venda no portal, o dia é comparado de verdade (só PIX = R$ 0).
    """
    return {
        'valor_vivogo': info['dinheiro'] if info['tem_venda'] else None,
        'allied_qtd': len(info['allied']),
        'agoracred': sum((x['valor'] for x in info['agoracred']), ZERO),
        'renova': sum((x['valor'] for x in info['renova']), ZERO),
    }


def sincronizar(loja_ids, de, ate):
    """Regrava os dias de ``de`` a ``ate`` (a partir de INICIO, até hoje) com o que o portal tem. Devolve quantos mudaram."""
    from .models import ContagemCaixaDia
    from .servicos import recalcular_saldos

    hoje = timezone.localdate()
    de, ate = max(de, INICIO), min(ate, hoje)
    loja_ids = list(loja_ids)
    if de > ate or not loja_ids:
        return 0
    info = detalhes(loja_ids, de, ate)
    existentes = {(d.loja_id, d.data): d for d in
                  ContagemCaixaDia.objects.filter(loja_id__in=loja_ids, data__range=(de, ate))}
    mudou_desde, mudaram = {}, 0
    campos = ('valor_vivogo', 'allied_qtd', 'agoracred', 'renova')
    with transaction.atomic():
        for chave in set(existentes) | {k for k, v in info.items() if v['tem_venda'] or v['allied'] or v['agoracred']
                                        or v['renova']}:
            loja_id, dia = chave
            registro = existentes.get(chave)
            novos = valores_do_dia(info[chave] if chave in info else _vazio())
            if registro is None:
                if not any(novos.values()) and novos['valor_vivogo'] is None:
                    continue
                registro = ContagemCaixaDia(loja_id=loja_id, data=dia)
                for campo, valor in novos.items():
                    setattr(registro, campo, valor)
                registro.save()
            elif any(getattr(registro, c) != novos[c] for c in campos):
                for campo, valor in novos.items():
                    setattr(registro, campo, valor)
                registro.save(update_fields=[*campos, 'atualizado_em'])
            else:
                continue
            mudou_desde[loja_id] = min(dia, mudou_desde.get(loja_id, dia))
            mudaram += 1
        for loja_id, desde in mudou_desde.items():
            recalcular_saldos(loja_id, desde=desde)
    return mudaram


# ── Sinais: a venda mudou, o dia do caixa acompanha ─────────────────────────────

def _depois_do_commit(loja_id, data):
    if not loja_id or not data or not automatico(data):
        return

    def refazer():
        try:
            sincronizar([loja_id], data, data)
        except Exception:                                  # noqa: BLE001 — a venda nunca quebra por causa do caixa
            logger.warning('Contagem de caixa: dia %s da loja %s não refeito pelas vendas', data, loja_id, exc_info=True)

    transaction.on_commit(refazer)


def _dia(momento):
    if not momento:
        return None
    return timezone.localdate(momento) if timezone.is_aware(momento) else momento.date()


def _venda_antes(sender, instance, **kwargs):
    """Guarda a loja e o dia de antes: a venda que muda de dia ou de loja refaz os dois."""
    if instance.pk:
        antes = sender.objects.filter(pk=instance.pk).values('loja_id', 'data_venda').first()
        instance._caixa_antes = (antes['loja_id'], _dia(antes['data_venda'])) if antes else None


def _venda_salva(sender, instance, **kwargs):
    agora = (instance.loja_id, _dia(instance.data_venda))
    _depois_do_commit(*agora)
    antes = getattr(instance, '_caixa_antes', None)
    if antes and antes != agora:
        _depois_do_commit(*antes)


def _parte_da_venda(sender, instance, **kwargs):
    try:
        venda = instance.venda
    except Exception:                                      # noqa: BLE001 — a venda já foi apagada junto
        return
    _depois_do_commit(venda.loja_id, _dia(venda.data_venda))


def conectar_sinais():
    from django.db.models.signals import post_delete, post_save, pre_save
    from vendas.models import PagamentoVenda, Venda, VendaProduto

    pre_save.connect(_venda_antes, sender=Venda, dispatch_uid='caixa_venda_antes')
    post_save.connect(_venda_salva, sender=Venda, dispatch_uid='caixa_venda_salva')
    post_delete.connect(_venda_salva, sender=Venda, dispatch_uid='caixa_venda_apagada')
    for modelo in (PagamentoVenda, VendaProduto):
        post_save.connect(_parte_da_venda, sender=modelo, dispatch_uid=f'caixa_{modelo.__name__}_salvo')
        post_delete.connect(_parte_da_venda, sender=modelo, dispatch_uid=f'caixa_{modelo.__name__}_apagado')


def dias_da_tela(dias, loja_id):
    """Põe em cada dia da planilha (lista de ContagemCaixaDia) o detalhe do portal para o passar do mouse."""
    if not dias:
        return
    info = detalhes([loja_id], dias[0].data, dias[-1].data)
    for d in dias:
        d.portal = info[(loja_id, d.data)] if (loja_id, d.data) in info else _vazio()
        for chave in ('allied', 'agoracred', 'renova'):
            d.portal[f'{chave}_total'] = sum((x['valor'] for x in d.portal[chave]), ZERO)
        d.automatico = automatico(d.data)
