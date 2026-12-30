"""Metas do mês no Quadro de HC, depois do fechamento da competência (01/12/2026).

Pedido: "Após o fechamento da competência em /gestao-metas/, em /quadro-hc/ deve aparecer as metas de
cada um e ser possível quem mexe no quadro editar as metas de qualquer pilar de cada usuário manualmente
e ir informando se falta valor em meta para loja e tudo; sempre que for editada a meta em /quadro-hc/ e
tiver fechado a competência, deve sincronizar o mês em /power-bi/manage/metas/. Somente consegue editar
em /quadro-hc/ a meta do mês."

- A competência é a do mês corrente (``Competencia.mes`` = dia 1 deste mês) e só aparece fechada.
- A meta de cada consultor é a ``MetaConsultor`` (a divisão do Gerenciamento de metas; ao fechar, quem
  não tinha divisão ganha a do quadro). Aqui se edita valor a valor.
- Cada loja mostra, por pilar, a meta da loja (``MetaLoja.meta_final``), quanto já está distribuído e
  quanto falta (ou sobra). O topo do quadro resume as lojas com falta.
- Cada gravação fica no histórico do Gerenciamento de metas e sincroniza o mês no Power BI
  (``gestao_metas.power_bi_sync``).
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import DatabaseError, transaction
from django.utils import timezone

from .servicos import ErroQuadro, dados_da_meta, metas_de_consultor, nome_completo

MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']


def competencia_do_mes(hoje=None):
    from gestao_metas.models import Competencia
    hoje = hoje or timezone.localdate()
    return Competencia.objects.filter(mes=date(hoje.year, hoje.month, 1)).first()


def na_divisao_do_mes(pessoa, hoje=None) -> bool:
    from .servicos import _na_divisao_do_mes
    return bool(_na_divisao_do_mes([pessoa.id], hoje or timezone.localdate()))


def _situacao(total, soma, fixa):
    if total is None:
        return {'situacao': 'sem_meta', 'falta': None, 'sobra': None}
    dif = Decimal(soma) - Decimal(total)
    tolerancia = Decimal('0.5') if fixa else Decimal('0.01')
    if abs(dif) < tolerancia:
        return {'situacao': 'ok', 'falta': Decimal(0), 'sobra': Decimal(0)}
    return {'situacao': 'falta' if dif < 0 else 'sobra', 'falta': max(-dif, Decimal(0)), 'sobra': max(dif, Decimal(0))}


def _valor_campo(valor, fixa):
    """Decimal → texto do <input>: sem milhar, vírgula decimal só quando há centavos."""
    if valor is None:
        return ''
    valor = Decimal(valor)
    if fixa or valor == valor.to_integral_value():
        return str(int(valor))
    return f'{valor:.2f}'.replace('.', ',')


def montar(dados_quadro, hoje=None):
    """Põe ``b['metas_mes']`` em cada loja do quadro e devolve o resumo do topo (ou None: não há o que mostrar)."""
    from gestao_metas.models import PILARES, LojaMeta, MetaConsultor, MetaLoja
    try:
        with transaction.atomic():
            comp = competencia_do_mes(hoje)
            if not comp or not comp.fechada:
                return None
            lojas = {}
            for loja in LojaMeta.objects.filter(ativa=True, setor__isnull=False).order_by('ordem', 'nome'):
                lojas.setdefault(loja.setor_id, loja)
            metas_loja = {(m.loja_id, m.pilar): m.meta_final for m in MetaLoja.objects.filter(competencia=comp)}
            por_loja = defaultdict(lambda: defaultdict(dict))
            nomes = {}
            for mc in MetaConsultor.objects.filter(competencia=comp).order_by('id'):
                if mc.colaborador_id:
                    por_loja[mc.loja_id][mc.colaborador_id][mc.pilar] = mc.meta
                    nomes[mc.colaborador_id] = mc.colaborador_nome
    except DatabaseError:
        return None

    fora_ids = {uid for d in por_loja.values() for uid in d}
    from users.models import User
    fora_users = {u.id: u for u in User.objects.filter(pk__in=fora_ids)}
    metas_pessoa = metas_de_consultor(fora_ids)
    com_falta, com_sobra, n_lojas = [], [], 0
    for c in dados_quadro['carteiras']:
        for b in c['lojas']:
            loja = lojas.get(b['setor'].id)
            if not loja:
                continue
            n_lojas += 1
            gravadas = por_loja.get(loja.id, {})
            linhas = []
            no_quadro = [p for p in b['pessoas'] if p['e_consultor']]
            ids_quadro = {p['id'] for p in no_quadro}
            for p in no_quadro:
                linhas.append({'id': p['id'], 'nome': p['nome'], 'rotulo': p['meta_rotulo'], 'no_quadro': True,
                               'metas': gravadas.get(p['id'], {})})
            # Desligados do mês (só vêm no quadro do SUPERADMIN): ainda dá para distribuir a meta com eles (30/12/2026).
            saiu = {p['id']: p for p in b.get('desligados') or [] if p.get('recebe_meta')}
            for uid, metas in gravadas.items():
                if uid in ids_quadro:
                    continue
                u = fora_users.get(uid)
                linhas.append({'id': uid, 'nome': nome_completo(u) if u else nomes.get(uid, ''), 'no_quadro': False,
                               'rotulo': dados_da_meta(metas_pessoa.get(uid))['meta_rotulo'], 'metas': metas,
                               'desligado': saiu[uid]['desligado'] if uid in saiu else None})
            for uid, p in saiu.items():
                if uid not in gravadas:
                    linhas.append({'id': uid, 'nome': p['nome'], 'no_quadro': False, 'rotulo': p['meta_rotulo'],
                                   'metas': {}, 'desligado': p['desligado']})
            pilares = []
            for chave, nome in PILARES:
                fixa = chave == 'fixa'
                total = metas_loja.get((loja.id, chave))
                soma = sum((l['metas'].get(chave) or Decimal(0) for l in linhas), Decimal(0))
                pilares.append({'chave': chave, 'nome': nome, 'fixa': fixa, 'total': total, 'soma': soma,
                                **_situacao(total, soma, fixa)})
            for linha in linhas:
                linha['valores'] = [{'pilar': p['chave'], 'fixa': p['fixa'],
                                     'campo': _valor_campo(linha['metas'].get(p['chave']), p['fixa'])} for p in pilares]
            faltando = [p['nome'] for p in pilares if p['situacao'] == 'falta']
            sobrando = [p['nome'] for p in pilares if p['situacao'] == 'sobra']
            b['metas_mes'] = {'loja': loja, 'pilares': pilares, 'linhas': linhas, 'faltando': faltando,
                              'sobrando': sobrando}
            if faltando:
                com_falta.append({'setor': b['setor'].id, 'nome': b['setor'].name, 'pilares': faltando})
            if sobrando:
                com_sobra.append({'setor': b['setor'].id, 'nome': b['setor'].name, 'pilares': sobrando})
    return {'competencia': comp, 'mes_nome': f'{MESES[comp.mes.month - 1]}/{comp.mes.year}', 'lojas': n_lojas,
            'com_falta': com_falta, 'com_sobra': com_sobra}


def _resumo_pilar(comp, loja, pilar):
    """O que a tela do quadro precisa para redesenhar uma loja/pilar: os campos de cada um e a falta/sobra."""
    from gestao_metas.models import PILARES_DICT, MetaConsultor, MetaLoja
    fixa = pilar == 'fixa'
    total = (MetaLoja.objects.filter(competencia=comp, loja=loja, pilar=pilar)
             .values_list('nova_meta' if fixa else 'meta', flat=True).first())
    campos = {mc.colaborador_id: _valor_campo(mc.meta, fixa)
              for mc in MetaConsultor.objects.filter(competencia=comp, loja=loja, pilar=pilar, colaborador__isnull=False)}
    soma = sum(MetaConsultor.objects.filter(competencia=comp, loja=loja, pilar=pilar).values_list('meta', flat=True),
               Decimal(0))
    sit = _situacao(total, soma, fixa)
    return {'setor': loja.setor_id, 'pilar': pilar, 'pilar_nome': PILARES_DICT.get(pilar, pilar), 'fixa': fixa,
            'campos': {str(k): v for k, v in campos.items()}, 'total': float(total) if total is not None else None,
            'soma': float(soma), 'situacao': sit['situacao'], 'falta': float(sit['falta'] or 0),
            'sobra': float(sit['sobra'] or 0)}


@transaction.atomic
def depois_da_regra(pessoa, autor, hoje=None):
    """A regra de meta (% meta) de um CN mudou no quadro: a meta das lojas/pilares dele é dividida de novo
    pela regra nova e o Power BI recebe o mês. None = nada a refazer.

    03/12/2026, 1ª versão: só a competência do mês corrente e só fechada.
    03/12/2026, pedido "Ao alterar a % meta de algum CN, deve sincronizar as metas e ja atualizar e refletir em
    /gestao-metas/ e /metas/": vale para toda competência deste mês em diante que já tenha divisão (aberta ou
    fechada) — /gestao-metas/ mostra a divisão nova na hora; a fechada também vai para /power-bi/metas/ (a
    aberta vai quando for fechada, como sempre). Entra também a loja do quadro em que ele ainda não estava na
    divisão (ex.: chegou depois da divisão).
    30/12/2026: quem foi desligado neste mês também entra (ou muda) na divisão, só na competência do mês em que saiu."""
    from gestao_metas import power_bi_sync
    from gestao_metas.models import Competencia, LojaMeta, MetaConsultor
    from gestao_metas.servicos import aplicar_regras_de_meta

    from .servicos import consultores_por_setor, desligados_para_meta

    hoje = hoje or timezone.localdate()
    comps = list(Competencia.objects.filter(mes__gte=date(hoje.year, hoje.month, 1)).order_by('mes'))
    if not comps:
        return None
    por_setor = consultores_por_setor(hoje)
    setores_dele = {sid for sid, lista in por_setor.items() if any(c['user'].id == pessoa.id for c in lista)}
    lojas_do_quadro = set(LojaMeta.objects.filter(setor_id__in=setores_dele, ativa=True).values_list('id', flat=True))
    atual = competencia_do_mes(hoje)
    total, pilares, meses, sync_atual = 0, [], [], None
    for comp in comps:
        lojas = lojas_do_quadro | set(MetaConsultor.objects.filter(competencia=comp, colaborador=pessoa)
                                      .values_list('loja_id', flat=True))
        if not setores_dele:
            saiu_de = {sid for sid, lista in desligados_para_meta(comp.mes, hoje).items()
                       if any(c['user'].id == pessoa.id for c in lista)}
            lojas |= set(LojaMeta.objects.filter(setor_id__in=saiu_de, ativa=True).values_list('id', flat=True))
        if not lojas:
            continue
        refeitas = aplicar_regras_de_meta(comp, autor, lojas=lojas, hoje=hoje, por_setor=por_setor,
                                          pessoa_id=pessoa.id)
        if not refeitas:
            continue
        sync = power_bi_sync.sincronizar(comp, autor) if comp.fechada else None
        total += len(refeitas)
        meses.append({'mes': f'{MESES[comp.mes.month - 1]}/{comp.mes.year}', 'refeitas': len(refeitas),
                      'fechada': comp.fechada, 'power_bi': bool(sync)})
        if atual and comp.pk == atual.pk:
            sync_atual = sync
            if comp.fechada:  # só a do mês fechada aparece nos cards do quadro
                pilares = [_resumo_pilar(comp, loja, pilar) for loja, pilar in refeitas]
    if not total:
        return None
    return {'refeitas': total, 'pilares': pilares, 'power_bi': sync_atual, 'competencias': meses}


def _numero(texto, fixa):
    s = re.sub(r'[^\d,.\-]', '', str(texto or ''))
    if not s:
        return None
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    elif re.fullmatch(r'-?\d{1,3}(\.\d{3})+', s):
        s = s.replace('.', '')
    try:
        valor = Decimal(s)
    except InvalidOperation:
        raise ErroQuadro('Valor de meta inválido.')
    if valor < 0:
        raise ErroQuadro('A meta não pode ser negativa.')
    if fixa and valor != valor.to_integral_value():
        raise ErroQuadro('A Fixa é em quantidade: use número inteiro.')
    return valor.quantize(Decimal(1) if fixa else Decimal('0.01'))


@transaction.atomic
def salvar(dados: dict, autor, hoje=None) -> dict:
    """Grava a meta de um consultor num pilar (a do mês, com a competência fechada) e sincroniza o Power BI."""
    from gestao_metas import power_bi_sync
    from gestao_metas.models import PILARES_DICT, LojaMeta, MetaConsultor, MetaLoja
    from gestao_metas.servicos import registrar
    from users.models import User

    comp = competencia_do_mes(hoje)
    if not comp:
        raise ErroQuadro('Este mês ainda não tem competência no Gerenciamento de metas.')
    pedida = str(dados.get('competencia') or '').strip()
    if pedida and pedida != comp.codigo:
        raise ErroQuadro(f'Só a meta do mês ({comp.mes:%m/%Y}) pode ser editada no quadro.')
    if not comp.fechada:
        raise ErroQuadro('A competência do mês ainda está aberta: a meta de cada um aparece aqui depois do fechamento.')
    pilar = str(dados.get('pilar') or '')
    if pilar not in PILARES_DICT:
        raise ErroQuadro('Pilar desconhecido.')
    loja = LojaMeta.objects.filter(ativa=True, setor_id=dados.get('setor') or 0).first() \
        if str(dados.get('setor') or '').isdigit() else None
    if not loja:
        raise ErroQuadro('Esta loja não está no Gerenciamento de metas.')
    pessoa = User.objects.filter(pk=dados.get('colaborador') or 0).first() \
        if str(dados.get('colaborador') or '').isdigit() else None
    if not pessoa:
        raise ErroQuadro('Colaborador não encontrado.')
    fixa = pilar == 'fixa'
    valor = _numero(dados.get('meta'), fixa)
    total = (MetaLoja.objects.filter(competencia=comp, loja=loja, pilar=pilar)
             .values_list('nova_meta' if fixa else 'meta', flat=True).first())
    nome = nome_completo(pessoa)
    # Regra de algum CN mudou depois da divisão: refaz a loja/pilar pela regra de hoje ANTES do valor
    # digitado (senão a sincronização logo abaixo refaria e apagaria o que acabou de ser digitado).
    from gestao_metas.servicos import aplicar_regras_de_meta
    aplicar_regras_de_meta(comp, autor, lojas=[loja.id], pilares=[pilar], hoje=hoje)
    qs = MetaConsultor.objects.select_for_update().filter(competencia=comp, loja=loja, pilar=pilar)
    atual = qs.filter(colaborador=pessoa).first()
    antes = atual.meta if atual else None
    if valor is None:
        if atual:
            atual.delete()
    else:
        mp = metas_de_consultor([pessoa.id]).get(pessoa.id)
        pct = int(round(mp.fator)) if mp else 100
        MetaConsultor.objects.update_or_create(
            competencia=comp, loja=loja, pilar=pilar, colaborador=pessoa,
            defaults={'colaborador_nome': (pessoa.get_full_name() or pessoa.username)[:200], 'meta': valor,
                      'percentual': pct, 'meta_loja': Decimal(total or 0),
                      'qtd_consultores': max(qs.count(), 1),
                      'gerado_por': autor if getattr(autor, 'is_authenticated', False) else None})
    if (antes is None) != (valor is None) or (antes is not None and Decimal(antes) != valor):
        registrar(comp, loja, pilar, 'meta_consultor', f'{nome}: {antes}' if antes is not None else '',
                  f'{nome}: {valor}' if valor is not None else f'{nome}: sem meta', autor, 'Quadro de HC (à mão)')
    soma = sum(qs.values_list('meta', flat=True), Decimal(0))
    sync = power_bi_sync.sincronizar(comp, autor)
    sit = _situacao(total, soma, fixa)
    return {'pilar': pilar, 'pilar_nome': PILARES_DICT[pilar], 'fixa': fixa, 'meta': _valor_campo(valor, fixa),
            'total': float(total) if total is not None else None, 'soma': float(soma),
            'situacao': sit['situacao'], 'falta': float(sit['falta'] or 0), 'sobra': float(sit['sobra'] or 0),
            'power_bi': sync, 'msg': f'{nome} · {PILARES_DICT[pilar]}: meta salva e mês sincronizado no Power BI.'}
