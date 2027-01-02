"""O quadro principal de /vendas/ (29/12/2026): as visões que passam sozinhas e os quatro quadros ao lado.

Pedido: "precisamos ter a vinheta com as informações passando: BSC PDV, Coordenação e CN, ofertas do dia, comunicados, ranking de
vendas, simulador de comissionamento, evolutivo dia a dia, crescimento MxM e AnoxAno; embaixo o nome de todas as visões para
clicar e travar", mais o detalhado de fibra. Ao lado: a posição no BSC, a receita por pilar, a comissão e os crescimentos.

Depois, no mesmo dia: o ranking separa serviços e produtos e mostra o valor de todos (só nesta visão; o consultor vê os cinco
primeiros e ele), o evolutivo filtra serviços ou produtos, o crescimento sai separado, e a fibra é a do Acompanhamento de Fibras.
Por fim, os dias zerados: a conta da página Zerados do Painel Diário. Em 02/01/2027 o ranking de vendas virou dois, o de serviços e o de
produtos, cada um com a sua ordem.

As contas são as do Painel Diário e do Simulador, no recorte de quem olha (``abertura.montar``). Visão que falha ou que o layout
do nível escondeu some da lista; a tela abre.
"""
import logging
from collections import Counter, defaultdict
from datetime import timedelta
from functools import cache
from urllib.parse import urlencode

from django.db.models import Count, Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from . import indicadores as ind
from . import meu_resultado as mr
from . import painel as pn
from .consultor_inicio import _nome as nome_de_gente
from .indicadores import PILARES, PRODUTOS, SERVICOS, Recorte, lojas, somar
from .painel_ui import brl, iniciais, num, pct, var

logger = logging.getLogger(__name__)
DIAS, LINHAS, OFERTAS, COMUNICADOS = 30, 6, 6, 5
PRIMEIROS = 5          # no ranking, o consultor vê os cinco primeiros e ele
CURTO = {'smartphone': 'Smart', 'eletronicos': 'Eletrôn.', 'essenciais': 'Essenc.'}      # o nome do pilar na coluna estreita
PARTES = [('servicos', 'Serviços', SERVICOS), ('produtos', 'Produtos', PRODUTOS)]
# (chave, nome, ícone, bloco do layout que também a esconde), na ordem do pedido.
VISOES = [('bsc_pdv', 'BSC PDV', 'fa-store', 'bsc_pdv'), ('bsc_coord', 'BSC Coordenação', 'fa-sitemap', 'bsc_coord'),
          ('bsc_cn', 'BSC CN', 'fa-medal', 'bsc_cn'), ('ofertas', 'Ofertas do dia', 'fa-tags', ''),
          ('comunicados', 'Comunicados', 'fa-bullhorn', ''), ('ranking_servicos', 'Ranking de Serviços', 'fa-trophy', 'ranking_dia'),
          ('ranking_produtos', 'Ranking de Produtos', 'fa-trophy', 'ranking_dia'),
          ('zerados', 'Dias zerados', 'fa-circle-exclamation', ''),
          ('comissao', 'Comissionamento', 'fa-coins', ''), ('evolutivo', 'Evolutivo dia a dia', 'fa-chart-column', ''),
          ('crescimento', 'Crescimento MxM e AxA', 'fa-arrow-trend-up', ''), ('fibra', 'Detalhado de fibra', 'fa-wifi', '')]
BLOCO_BSC = {'cn': ('bsc_cn', 'BSC CN'), 'loja': ('bsc_pdv', 'BSC PDV'), 'coordenacao': ('bsc_coord', 'BSC Coordenação')}


# ---------------------------------------------------------------------------
# Crescimento
# ---------------------------------------------------------------------------
def contra(agora, antes):
    """A comparação pronta para a tela: {txt, sobe, cai, antes}; sem base, um traço."""
    antes = antes or 0
    return {'txt': var(agora / antes - 1) if antes > 0 else '—', 'sobe': bool(antes > 0 and agora > antes), 'cai': bool(antes > 0 and agora < antes), 'antes': antes}


def crescimento(ctx):
    """Receita do mês contra a do mês passado e a do mesmo mês do ano passado, sempre até o mesmo dia: no total, em serviços, em
    produtos e em cada pilar."""
    mes, ant, ano = somar(ctx.fs_mes), ctx.somas_ant, ctx.somas_ano

    def linha(agora, a, b):
        return {'real': brl(agora), 'mxm': {**contra(agora, a), 'antes': brl(a)}, 'axa': {**contra(agora, b), 'antes': brl(b)}}

    def valor(s, p):
        return s[p]['valor'] if p in s else 0
    linhas = [{'p': p, 'rot': rot, **linha(valor(mes, p), valor(ant, p), valor(ano, p))} for p, rot in PILARES
              if valor(mes, p) or valor(ant, p) or valor(ano, p)]
    total = [sum(x['valor'] for x in s.values()) for s in (mes, ant, ano)]
    # Produto é tudo o que não é serviço: as duas partes somam o total.
    serv = [sum(valor(s, p) for p in SERVICOS) for s in (mes, ant, ano)]
    por_parte = {'servicos': serv, 'produtos': [t - s for t, s in zip(total, serv)]}
    partes = [{'k': k, 'rot': rot, **linha(*por_parte[k]), 'linhas': [x for x in linhas if x['p'] in quais]} for k, rot, quais in PARTES]
    return {**linha(*total), 'linhas': linhas, 'partes': partes, 'de_mes': f'{ctx.ant_inicio:%d/%m} a {ctx.ant:%d/%m}', 'de_ano': f'{ctx.ano_inicio:%d/%m} a {ctx.ano:%d/%m/%Y}'}


# ---------------------------------------------------------------------------
# As visões
# ---------------------------------------------------------------------------
def _evolutivo(user, ctx, escolha):
    """A receita de cada um dos últimos 30 dias; clicar no dia abre as vendas dele. O filtro de serviços e produtos troca as
    barras e os números na própria tela (inicio.js), por isso cada dia leva as duas partes e a dica de cada escolha."""
    from .models import Venda
    from .permissions import vendas_do_usuario
    por_dia = defaultdict(lambda: ([0.0, 0.0], (set(), set())))
    no_mes, no_dia = ([0.0, 0.0], (set(), set())), ([0.0, 0.0], (set(), set()))
    for fs, onde in ((ctx.fs_60, None), (ctx.fs_mes, no_mes), (ctx.fs_dia, no_dia)):
        for f in fs:
            valores, vendas = onde or por_dia[f['dia']]
            i = 0 if f['pilar'] in SERVICOS else 1
            valores[i] += f['valor']
            vendas[i].add(f['venda'])
    ds = [ctx.hoje - timedelta(days=i) for i in range(DIAS - 1, -1, -1)]
    pico = max((sum(por_dia[d][0]) for d in ds), default=0) or 1

    def dica(d, valor, n, do_que=''):
        return f'{d:%d/%m}: {brl(valor)}{do_que} em {n} {"venda" if n == 1 else "vendas"}'
    dias = []
    for d in ds:
        (serv, prod), (vs, vp) = por_dia[d]
        dias.append({'dia': d, 'serv': round(max(0, serv) / pico * 100, 1), 'prod': round(max(0, prod) / pico * 100, 1),
                     'vs': round(max(0, serv), 2), 'vp': round(max(0, prod), 2), 'dica': dica(d, serv + prod, len(vs | vp)),
                     'dica_s': dica(d, serv, len(vs), ' de serviços'), 'dica_p': dica(d, prod, len(vp), ' de produtos')})
    # Quantas vendas: todas as do recorte, também as que não entram em pilar (troca de chip, pré), como na lista de baixo.
    inicio, hoje = (timezone.make_aware(timezone.datetime(d.year, d.month, d.day)) for d in (ctx.cal.inicio, ctx.hoje))
    n = vendas_do_usuario(user, Venda.objects.filter(data_venda__gte=inicio)).filter(escolha.q).aggregate(
        mes=Count('pk'), hoje=Count('pk', filter=Q(data_venda__gte=hoje)))
    dec = ctx.cal.decorridos

    def numeros(k, rot, receita, no_hoje, n_mes, n_hoje):
        return {'k': k, 'rot': rot, 'receita': receita, 'hoje': no_hoje, 'proj': receita / dec * ctx.cal.total if dec else receita,
                'n_mes': n_mes, 'n_hoje': n_hoje}
    filtros = [numeros('', 'Tudo', sum(no_mes[0]), sum(no_dia[0]), n['mes'], n['hoje'])]
    filtros += [numeros(k, rot, no_mes[0][i], no_dia[0][i], len(no_mes[1][i]), len(no_dia[1][i])) for i, (k, rot, _ps) in enumerate(PARTES)]
    return {'dias': dias, **filtros[0], 'filtros': filtros}


def _ranking(user, ctx, papel, rede, parte):
    """Quem mais vendeu no mês em ``parte``: 'servicos' ou 'produtos' (tudo o que não é serviço). Rede: as lojas; coordenador: as da
    carteira; gerente: as lojas da rede, com a dele marcada; consultor: os cinco primeiros da rede e ele. O valor de todos aparece só
    aqui, a pedido (29/12/2026)."""
    so_cn, gerente = papel == mr.CN, papel == mr.GERENTE
    nivel = 'cn' if so_cn or not gerente and (ctx.rec.loja or ctx.rec.cn) else 'loja'
    campo = 'vend' if nivel == 'cn' else 'loja'
    soma = defaultdict(float)
    for f in rede.fs_mes:
        if f[campo] and (f['pilar'] in SERVICOS) == (parte == 'servicos'):
            soma[f[campo]] += f['valor']
    ordem = sorted(((k, round(v, 2)) for k, v in soma.items() if v > 0), key=lambda x: (-x[1], str(x[0])))
    lugar, antes = {}, None
    for i, (k, v) in enumerate(ordem, 1):
        lugar[k] = lugar[antes[0]] if antes and antes[1] == v else i
        antes = (k, v)
    eus, primeiros = {ctx.rec.cn or user.pk} if nivel == 'cn' else set(), 0
    if gerente:
        eus = {ctx.cn_info[ctx.rec.cn]['loja']} if ctx.rec.cn else set(ctx.lojas_rec)
    if so_cn or gerente or ctx.rec.vazio:
        # Consultor: os cinco primeiros e ele. Gerente: seis lojas; a dele entra no fim se não estiver entre elas.
        fora = [k for k in eus if k not in dict(ordem[:PRIMEIROS if so_cn else LINHAS])] if so_cn or gerente else []
        primeiros = PRIMEIROS if so_cn else LINHAS - len(fora)
        mostra = ordem[:primeiros] + sorted(((k, round(soma[k], 2)) for k in fora), key=lambda x: -x[1])
    else:
        dentro = set(ctx.cn_ids if nivel == 'cn' else ctx.lojas_rec)
        mostra = [x for x in ordem if x[0] in dentro][:LINHAS]
    info, L, fotos = rede.cn_info if nivel == 'cn' else {}, lojas(), ind.fotos_das_lojas() if nivel == 'loja' else {}
    maior, linhas = max((v for _k, v in mostra), default=0) or 1, []
    for k, v in mostra:
        if nivel == 'cn':
            i = info.get(k) or ind.pessoas([k]).get(k, {})       # quem ainda não vendeu nem tem meta não está nos do mês
            nome, sub, foto = nome_de_gente(i.get('nome', '—')), i.get('loja_nome', ''), i.get('foto', '')
        else:
            x = L.get(k, {})
            nome, sub, foto = nome_de_gente(x.get('nome', '—')), nome_de_gente(x.get('coord', '')), fotos.get(k, '')
        linhas.append({'pos': lugar.get(k, 0), 'nome': nome, 'sub': sub, 'foto': foto, 'ini': iniciais(nome), 'val': brl(v),
                       'larg': round(max(0, v) / maior * 100, 1), 'eu': k in eus})
    return {'parte': parte, 'linhas': linhas, 'nivel': nivel, 'de': len(ordem), 'primeiros': primeiros if so_cn or gerente else 0, 'dono': '' if not (so_cn or gerente) or not fora else 'você' if so_cn else 'a sua'}


def _zerados(user, ctx, papel):
    """Os dias do mês sem venda em cada pilar, a mesma conta da página Zerados do Painel. Uma pessoa: pilar a pilar, com há quantos dias
    ela não vende; gerente ou uma loja: os consultores; várias lojas: as lojas. Primeiro quem tem mais dias zerados. Só entra quem tem meta no
    mês, como no BSC: setor do escritório e quem não é do balcão ficariam sempre no topo."""
    alvo = ctx.rec.cn or (user.pk if papel == mr.CN else 0)
    nivel = 'cn' if alvo or ctx.rec.loja or papel == mr.GERENTE else 'loja'
    dus, vendeu, L = pn.dias_dos_zerados(ctx), pn.dias_vendidos(ctx, nivel, ctx.fs_mes), lojas()
    url = reverse('vendas:painel_pagina', args=['zerados']) + '?' + urlencode(
        {'ver': nivel, **{k: v for k, v in (('coord', ctx.rec.coord), ('loja', ctx.rec.loja), ('cn', ctx.rec.cn)) if v}})
    d = {'nivel': nivel, 'n': len(dus), 'ate': ctx.ref, 'url': url, 'pessoa': bool(alvo), 'linhas': []}

    def zerados(ch, p):
        return sum(1 for x in dus if x not in vendeu.get((ch, p), ()))

    def sem_fixa(ch):
        """Loja do interior não vende fibra: a Fixa zerada dela não é falta de venda."""
        return L.get(ch if nivel == 'loja' else ctx.cn_info.get(ch, {}).get('loja'), {}).get('sem_fibra') and not vendeu.get((ch, 'fixa'))

    def cor(n):
        return 'ok' if not n else 'ruim' if n == len(dus) else 'atencao'
    if alvo:
        antes = pn.dias_vendidos(ctx, 'cn', ctx.fs_60)
        for p, rot in PILARES:
            if p == 'fixa' and sem_fixa(alvo):
                continue
            n, seguidos = zerados(alvo, p), pn.sequencia_zerada(antes.get((alvo, p), set()), ctx.ref, ctx.hoje)
            d['linhas'].append({'nome': rot, 'ic': ind.ICONE.get(p, 'fa-circle'), 'n': n, 'cor': cor(n), 'larg': round(n / len(dus) * 100) if dus else 0,
                                'sub': 'vendeu no último dia' if not seguidos else 'há mais de 60 dias sem vender' if seguidos >= 60
                                else f'há {seguidos} {"dia" if seguidos == 1 else "dias"} sem vender'})
        d['linhas'].sort(key=lambda x: -x['n'])
        d['nada'] = sum(1 for x in dus if not any(x in vendeu.get((alvo, p), ()) for p, _r in PILARES))
        return d
    fotos, soma = ind.fotos_das_lojas() if nivel == 'loja' else {}, {p: [] for p, _r in PILARES}
    todos = ctx.membros(nivel)
    for ch, nome, sub in [m for m in todos if any(ctx.meta(nivel, m[0], p) is not None for p, _r in PILARES)] or todos:
        cels = []
        for p, rot in PILARES:
            n = None if p == 'fixa' and sem_fixa(ch) else zerados(ch, p)
            if n is not None:
                soma[p].append(n)
            cels.append({'rot': rot, 'n': n, 'cor': '' if n is None else cor(n)})
        nome = nome_de_gente(nome)
        d['linhas'].append({'nome': nome, 'sub': nome_de_gente(sub) if sub else '', 'ini': iniciais(nome), 'foto': fotos.get(ch, '') if nivel == 'loja' else ctx.cn_info[ch].get('foto', ''),
                            'cels': cels, 'total': sum(c['n'] or 0 for c in cels)})
    d['de'] = len(d['linhas'])
    d['linhas'] = sorted(d['linhas'], key=lambda x: (-x['total'], x['nome']))[:LINHAS]
    d['pilares'] = [{'rot': rot, 'curto': CURTO.get(p, rot), 'ic': ind.ICONE.get(p, 'fa-circle'), 'media': num(sum(soma[p]) / len(soma[p]), 1) if soma[p] else '—'}
                    for p, rot in PILARES]
    return d


def _comissao(user, ctx, papel, cartao):
    """A projeção do cartão, aberta: por pilar para uma pessoa; as maiores da equipe para quem tem equipe."""
    from . import projecao_comissao as pc
    d = {'c': cartao, 'linhas': [], 'por': ''}
    alvo = ctx.rec.cn or (user.pk if papel == mr.CN else 0)
    if alvo:
        linha = next((r for r in pc.linhas_visiveis(user, com_pilares=True) or [] if r['id'] == alvo), None)
        if linha:
            j = pc._da_pessoa(linha, 'movel', [p for p, _r in PILARES])
            d.update(por='por pilar', linhas=[{'nome': p['rot'], 'sub': f'{p["parte"]} da projeção' if p['parte'] else '', 'val': p['proj'], 'larg': p['larg'], 'ic': ind.ICONE.get(p['p'], 'fa-circle')}
                                              for p in j['pilares']])
        return d
    com = pn._comissao(ctx, 'cn')
    if com and com[0]:
        rede = pn.Ctx(ctx.ref, Recorte(), hoje=ctx.hoje) if ctx.rec.vazio else ctx
        meus = sorted(((k, float(v or 0)) for k, (v, _q) in com[0].items() if k in set(rede.cn_ids) and (v or 0) > 0), key=lambda x: (-x[1], x[0]))[:LINHAS - 1]
        maior = meus[0][1] if meus else 1
        d.update(por='maiores projeções', linhas=[
            {'nome': nome_de_gente(rede.cn_info[k]['nome']), 'sub': rede.cn_info[k]['loja_nome'], 'foto': rede.cn_info[k].get('foto', ''),
             'ini': iniciais(nome_de_gente(rede.cn_info[k]['nome'])), 'val': brl(v), 'larg': round(v / maior * 100)} for k, v in meus])
    return d


def _fibra(user, ctx):
    """O Acompanhamento de Fibras, resumido: as mesmas vendas e as mesmas situações da tela, no período em que ela abre (o mês), mais
    as instalações marcadas para hoje e amanhã. Quem não tem acesso àquela tela não tem a visão."""
    from acompanhamento_fibras.permissoes import fibras_do_usuario, normalizar_loja, pode_ver
    from acompanhamento_fibras.views import GRUPOS_RESUMO
    from fibras.models import Fibra
    from fibras.views import _filtrar_periodo, _periodo_padrao
    if not pode_ver(user):
        return None
    minhas, rec = fibras_do_usuario(user), ctx.rec
    if rec.cn:                      # um consultor: o Vivo GO guarda o vendedor pelo nome
        nome = ind.norm(ctx.cn_info[rec.cn]['nome'])
        candidatas = minhas.filter(vendedor__icontains=nome.split()[0]).values_list('pk', 'vendedor') if nome else []
        minhas = minhas.filter(pk__in=[pk for pk, v in candidatas if ind.norm(v) == nome])
    elif not rec.vazio:
        nomes = {normalizar_loja(lojas()[k]['nome']) for k in ctx.lojas_rec}
        minhas = minhas.filter(pdv__in=[p for p in Fibra.objects.order_by().values_list('pdv', flat=True).distinct() if normalizar_loja(p) in nomes])
    de, ate = _periodo_padrao()
    vendas = list(_filtrar_periodo(minhas, de, ate).order_by().values_list('status', 'pdv', 'vendedor'))
    conta, total = Counter(s for s, _p, _v in vendas), len(vendas)
    grupos = [{'k': k, 'rot': rot, 'n': sum(conta[s] for s in quais), 'pct': pct(sum(conta[s] for s in quais) / total) if total else ''}
              for k, rot, _ic, quais in GRUPOS_RESUMO]
    grupos.sort(key=lambda g: ('instalado', 'andamento', 'problema', 'cancelado').index(g['k']))
    maior = max(conta.values(), default=0) or 1
    abertas = next(quais for k, _r, _i, quais in GRUPOS_RESUMO if k == 'andamento')

    # Uma loja só: quem vendeu; várias: as lojas; um consultor: nada. Os links abrem o acompanhamento no mesmo recorte.
    pdvs = {p for _s, p, _v in vendas}
    campo = 0 if rec.cn else 2 if len(pdvs) == 1 else 1
    url, fixo = reverse('acompanhamento_fibras:kanban'), {}
    if rec.cn and rec.cn != user.pk and vendas:
        fixo = {'vendedor': vendas[0][2]}
    elif campo == 2 and pdvs != {''}:
        fixo = {'loja': next(iter(pdvs))}

    def abre(**mais):
        q = urlencode({**fixo, **{k: v for k, v in mais.items() if v}})
        return f'{url}?{q}' if q else url
    por = defaultdict(Counter)
    for v in vendas if campo else []:
        por[v[campo] or '—'][v[0]] += 1
    linhas = [{'nome': nome_de_gente(nome), 'n': c.total(), 'inst': c['instalado'], 'aberto': sum(c[s] for s in abertas),
               'url': abre(**{'loja' if campo == 1 else 'vendedor': '' if nome == '—' else nome})}
              for nome, c in sorted(por.items(), key=lambda x: (-x[1].total(), x[0]))[:LINHAS]]
    dias = []
    marcadas = Counter(minhas.filter(data_agendamento__in=[ctx.hoje, ctx.hoje + timedelta(days=1)]).order_by().values_list('data_agendamento', 'status'))
    for rot, dia in (('hoje', ctx.hoje), ('amanhã', ctx.hoje + timedelta(days=1))):
        do_dia = {s: n for (d, s), n in marcadas.items() if d == dia}
        dias.append({'rot': rot, 'dia': dia, 'url': abre(agenda=dia.isoformat()), 'n': sum(do_dia.values()), 'feitas': do_dia.get('instalado', 0),
                     'faltam': sum(n for s, n in do_dia.items() if s not in ('instalado', 'cancelado'))})
    return {'total': total, 'de': de, 'ate': min(ate, ctx.hoje) if ate else ctx.hoje, 'grupos': grupos, 'nivel': 'cn' if campo == 2 else 'loja', 'linhas': linhas, 'dias': dias,
            'situacoes': [{'k': k, 'rot': rot, 'n': conta[k], 'larg': round(conta[k] / maior * 100), 'url': abre(status=k)} for k, rot in Fibra.STATUS_CHOICES if conta[k]],
            'url': abre()}


def _ofertas(hoje):
    """As ofertas vigentes, uma de cada pilar por vez, sem repetir a que serve a mais de um. A Fixa é um quadro só, com as mais vendidas."""
    from . import ofertas as of
    por = {p: ([{'id': None, 'titulo': 'As mais vendidas na rede', 'resumo': '', 'ate': None, 'lista': x}] if x and x[0]['id'] is None else x)
           for p, x in of.por_pilar(hoje).items()}
    filas, vistas, saida = [(rot, list(por.get(p, []))) for p, rot in PILARES], set(), []
    while any(f for _r, f in filas) and len(saida) < OFERTAS:
        for rot, fila in filas:
            o = next((x for x in iter(lambda: fila.pop(0) if fila else None, None) if x['id'] not in vistas), None)
            if o and len(saida) < OFERTAS:
                vistas.add(o['id'])
                saida.append({**o, 'pilar': rot})
    return {'itens': saida}


def _comunicados(user):
    """Os últimos comunicados no ar para a pessoa, com o que ela ainda não leu marcado (a mesma regra da página de comunicados)."""
    from communications.models import Communication, CommunicationRead
    agora = timezone.now()
    itens = (Communication.objects.filter(Q(recipients=user) | Q(send_to_all=True)).filter(Q(active_from__isnull=True) | Q(active_from__lte=agora))
             .filter(Q(active_until__isnull=True) | Q(active_until__gte=agora)).distinct()
             .annotate(lido=Exists(CommunicationRead.objects.filter(communication=OuterRef('pk'), user=user)))
             .select_related('sender').order_by('-created_at')[:COMUNICADOS])
    return {'itens': [{'titulo': c.title, 'de': nome_de_gente((c.sender.get_full_name() or '').upper()), 'quando': c.created_at, 'novo': not c.lido,
                       'url': reverse('communications:communication_detail', args=[c.pk])} for c in itens], 'url': reverse('communications:communications_list')}


# ---------------------------------------------------------------------------
# O quadro e os quatro ao lado
# ---------------------------------------------------------------------------
def montar(user, ctx, papel, escolha, bsc, cartao_comissao, escondidos, seguro):
    """As visões na ordem do pedido. ``bsc(nivel)`` é o da abertura: cada conta é feita uma vez."""
    rede = cache(lambda: pn.Ctx(ctx.ref, Recorte(), hoje=ctx.hoje))         # a mesma para os dois rankings
    fazer = {
        'bsc_pdv': lambda: bsc('loja'), 'bsc_coord': lambda: bsc('coordenacao'), 'bsc_cn': lambda: bsc('cn'),
        'ofertas': lambda: _ofertas(ctx.hoje), 'comunicados': lambda: _comunicados(user),
        'ranking_servicos': lambda: _ranking(user, ctx, papel, rede(), 'servicos'),
        'ranking_produtos': lambda: _ranking(user, ctx, papel, rede(), 'produtos'),
        'zerados': lambda: _zerados(user, ctx, papel),
        'comissao': lambda: _comissao(user, ctx, papel, cartao_comissao) if cartao_comissao else None,
        'evolutivo': lambda: _evolutivo(user, ctx, escolha), 'crescimento': lambda: crescimento(ctx),
        'fibra': lambda: _fibra(user, ctx),
    }
    saida = []
    for k, nome, ic, bloco in VISOES:
        if bloco and bloco in escondidos:
            continue
        d = seguro(f'vinheta {k}', fazer[k])
        if d is not None:
            saida.append({'k': k, 'nome': nome, 'ic': ic, 'd': d})
    return saida


def quadros(ctx, bsc):
    """A posição no BSC, a receita por pilar e os crescimentos. A comissão é a de ``abertura.comissao``."""
    nivel = 'cn' if ctx.rec.cn else 'loja' if ctx.rec.loja else 'coordenacao' if not ctx.rec.vazio else ''
    d = bsc(nivel or 'loja')
    bloco, nome = BLOCO_BSC[nivel or 'loja']
    lider = d['linhas'][0]['nome'] if not nivel and d['linhas'] else ''
    # Três linhas do ranking no cartão: quem está logo acima e logo abaixo ou, na rede, os três primeiros.
    meu = next((i for i, x in enumerate(d['linhas']) if x['eu']), 0)
    perto = d['linhas'][max(0, min(meu - 1, len(d['linhas']) - 3)):][:3]
    mes = somar(ctx.fs_mes)
    linhas = [{'p': p, 'rot': rot, 'valor': mes[p]['valor'] if p in mes else 0} for p, rot in PILARES]
    maior = max((x['valor'] for x in linhas), default=0) or 1
    return {'bsc': {'pos': 1 if lider else d.get('pos', 0), 'bloco': bloco, 'nome': nome, 'sub': f'{lider} lidera o {nome}' if lider else nome, 'perto': perto},
            'pilares': [{**x, 'larg': round(max(0, x['valor']) / maior * 100)} for x in linhas], 'total': sum(f['valor'] for f in ctx.fs_mes),
            'crescimento': crescimento(ctx)}
