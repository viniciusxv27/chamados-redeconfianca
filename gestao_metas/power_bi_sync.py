"""Leva as metas de uma competência fechada para o mês em /power-bi/manage/metas/ (01/12/2026).

Pedido: "sempre que for editada a meta em /quadro-hc/ e tiver fechado a competência em /gestao-metas/,
deve sincronizar o mês em /power-bi/manage/metas/".

O mês do Power BI (GoalUpload ano/mês) é o que o comissionamento e o simulador leem. Aqui ele fica igual
ao Gerenciamento de metas, no formato da planilha "ARQUIVO DE METAS" que já era importada:

- META_PDV_REAL: a meta de cada loja por pilar (``MetaLoja.meta_final``; Fixa em quantidade), com
  ``CN`` = quantos consultores têm meta e a ``COORDENAÇÃO`` que a loja já tinha nas cargas;
- METAS_CN_REAL: a meta de cada consultor por pilar (``MetaConsultor``), com ``% CN``.

Troca só o que o portal tem: loja/pilar sem meta no Gerenciamento e loja/pilar ainda não dividida
entre consultores ficam como vieram da planilha. Meta zero (Sem meta) não vira linha. Não manda nada
ao MySQL: o botão "Sincronizar MySQL" da tela do Power BI continua sendo o passo seguinte.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from decimal import Decimal

from django.db import transaction

from .models import LojaMeta, MetaConsultor, MetaLoja

ROTULO = {'movel': 'MOVEL', 'fixa': 'FIXA', 'sva': 'SVA', 'seguros': 'SEGURO', 'smartphone': 'SMARTPHONE',
          'eletronicos': 'ELETRONICOS', 'essenciais': 'ESSENCIAIS'}
ORIGEM = 'Gerenciamento de metas · Quadro de HC'


def _norm(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).upper().split())


def _valor(numero, fixa):
    numero = Decimal(numero or 0)
    return int(numero) if fixa or numero == numero.to_integral_value() else float(numero)


def _nomes_da_loja(loja):
    nomes = {_norm(loja.nome), _norm(loja.chave)}
    nomes.update(_norm(x) for x in re.split(r'[,;\n]', loja.apelidos or '') if x.strip())
    return {n for n in nomes if n}


def _coordenacoes_conhecidas(atual_id):
    """{loja normalizada: COORDENAÇÃO} das cargas, a mais nova primeiro (a do mês vence)."""
    from power_bi.models import GoalEntry
    saida = {}
    for loja, dados in (GoalEntry.objects.filter(sheet_type=GoalEntry.SHEET_PDV_REAL)
                        .order_by('-upload__year', '-upload__month', '-id').values_list('store_name', 'row_data')[:3000]):
        coord = (dados or {}).get('COORDENAÇÃO')
        if coord:
            saida.setdefault(_norm(loja), coord)
    return saida


@transaction.atomic
def sincronizar(competencia, user=None) -> dict:
    """Escreve as metas da competência no mês do Power BI. Devolve um resumo do que trocou."""
    from power_bi.models import GoalEntry, GoalUpload
    ano, mes = competencia.mes.year, competencia.mes.month
    upload = GoalUpload.objects.select_for_update().filter(year=ano, month=mes).first()
    criado = upload is None
    if criado:
        upload = GoalUpload.objects.create(year=ano, month=mes, fixa_as_percentage=True, source_file_name=ORIGEM,
                                           uploaded_by=user if getattr(user, 'is_authenticated', False) else None)
    PDV, CN = GoalEntry.SHEET_PDV_REAL, GoalEntry.SHEET_CN_REAL
    existentes = list(upload.entries.all())
    nome_da_loja = {}  # norm → como está escrito na carga
    for e in existentes:
        nome_da_loja.setdefault(_norm(e.store_name), e.store_name)
    coordenacoes = _coordenacoes_conhecidas(upload.id)

    metas_loja = defaultdict(dict)
    for m in MetaLoja.objects.filter(competencia=competencia):
        if m.meta_final is not None:
            metas_loja[m.loja_id][m.pilar] = m.meta_final
    divisao = defaultdict(lambda: defaultdict(list))
    for mc in MetaConsultor.objects.filter(competencia=competencia).select_related('colaborador').order_by('id'):
        divisao[mc.loja_id][mc.pilar].append(mc)

    apagar, novas = [], []
    lojas_trocadas = consultores = 0
    for loja in LojaMeta.objects.filter(ativa=True).order_by('ordem', 'nome'):
        pilares_loja = metas_loja.get(loja.id) or {}
        pilares_cn = {p: lista for p, lista in (divisao.get(loja.id) or {}).items() if lista}
        if not pilares_loja and not pilares_cn:
            continue
        nomes = _nomes_da_loja(loja)
        chave = next((n for n in nomes if n in nome_da_loja), _norm(loja.nome))
        loja_nome = nome_da_loja.get(chave, loja.nome)
        coord = next((coordenacoes[n] for n in [chave, *nomes] if n in coordenacoes), '')
        da_loja = [e for e in existentes if _norm(e.store_name) in nomes or _norm(e.store_name) == chave]
        lojas_trocadas += 1

        # Consultores: quem tem meta (> 0) em cada pilar dividido.
        por_pessoa = {}
        for pilar, lista in pilares_cn.items():
            for mc in lista:
                if not mc.meta:
                    continue
                nome = (mc.colaborador.get_full_name() if mc.colaborador else '') or mc.colaborador_nome
                p = por_pessoa.setdefault(mc.colaborador_id or nome, {'nome': ' '.join(nome.upper().split()),
                                                                     'pct': mc.percentual, 'metas': {}})
                p['metas'][pilar] = mc.meta
        consultores += len(por_pessoa)
        # Nome do consultor como já estava na carga (o comissionamento casa pelo nome).
        nomes_cn = {_norm(e.user_name): e.user_name for e in da_loja if e.sheet_type == CN}
        for p in por_pessoa.values():
            p['nome'] = nomes_cn.get(_norm(p['nome']), p['nome'])

        if pilares_loja:
            apagar += [e.id for e in da_loja if e.sheet_type == PDV and e.pilar in {ROTULO[x] for x in pilares_loja}]
            n_cn = len(por_pessoa) or next((e.row_data.get('CN') for e in da_loja if e.sheet_type == PDV
                                            and isinstance(e.row_data, dict) and e.row_data.get('CN')), 0)
            linha = {'PDV': loja_nome, 'CN': n_cn, 'COORDENAÇÃO': coord}
            linha.update({ROTULO[p]: _valor(v, p == 'fixa') for p, v in pilares_loja.items()})
            for pilar, valor in pilares_loja.items():
                novas.append(GoalEntry(upload=upload, sheet_type=PDV, store_name=loja_nome, user_name='',
                                       pilar=ROTULO[pilar], goal_value=Decimal(valor), row_number=0, row_data=linha))
        if pilares_cn:
            apagar += [e.id for e in da_loja if e.sheet_type == CN and e.pilar in {ROTULO[x] for x in pilares_cn}]
            for p in por_pessoa.values():
                linha = {'PDV': loja_nome, 'CONSULTOR': p['nome'], '% CN': f"{p['pct']}%", 'COORDENAÇÃO': coord}
                linha.update({ROTULO[x]: _valor(v, x == 'fixa') for x, v in p['metas'].items()})
                for pilar, valor in p['metas'].items():
                    novas.append(GoalEntry(upload=upload, sheet_type=CN, store_name=loja_nome, user_name=p['nome'],
                                           pilar=ROTULO[pilar], goal_value=Decimal(valor), row_number=0,
                                           row_data=linha))
    GoalEntry.objects.filter(pk__in=apagar).delete()
    GoalEntry.objects.bulk_create(novas)
    # % CN no cadastro, como a importação da planilha faz (pela pessoa, sem casar nome).
    from users.models import User
    pcts = {}
    for mc in MetaConsultor.objects.filter(competencia=competencia, colaborador__isnull=False):
        pcts.setdefault(mc.colaborador_id, f'{mc.percentual}%')
    mudar = [u for u in User.objects.filter(pk__in=list(pcts)).only('id', 'pcn') if u.pcn != pcts[u.id]]
    for u in mudar:
        u.pcn = pcts[u.id]
    if mudar:
        User.objects.bulk_update(mudar, ['pcn'])
    if not criado and ORIGEM not in (upload.source_file_name or ''):
        upload.source_file_name = f'{upload.source_file_name} + {ORIGEM}'[:255]
    upload.save()  # updated_at novo: o simulador refaz o cache das metas
    return {'upload': upload.id, 'criado': criado, 'lojas': lojas_trocadas, 'consultores': consultores,
            'linhas': len(novas), 'removidas': len(apagar)}
