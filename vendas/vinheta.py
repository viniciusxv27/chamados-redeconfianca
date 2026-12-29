"""O quadro principal de /vendas/ (29/12/2026): as visões que passam sozinhas e os quatro quadros ao lado.

Pedido: "precisamos ter a vinheta com as informações passando: BSC PDV, Coordenação e CN, ofertas do dia, comunicados, ranking de
vendas, simulador de comissionamento, evolutivo dia a dia, crescimento MxM e AnoxAno; embaixo o nome de todas as visões para
clicar e travar", mais o detalhado de fibra. Ao lado: a posição no BSC, a receita por pilar, a comissão e os crescimentos.

As contas são as do Painel Diário e do Simulador, no recorte de quem olha (``abertura.montar``). Visão que falha ou que o layout
do nível escondeu some da lista; a tela abre.
"""
import logging
from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from . import indicadores as ind
from . import meu_resultado as mr
from . import painel as pn
from .consultor_inicio import _nome as nome_de_gente
from .indicadores import PILARES, SERVICOS, Recorte, cor, lojas, somar
from .painel_ui import brl, iniciais, num, pct, var

logger = logging.getLogger(__name__)
DIAS, LINHAS, OFERTAS, COMUNICADOS = 30, 6, 6, 5
# (chave, nome, ícone, bloco do layout que também a esconde), na ordem do pedido.
VISOES = [('bsc_pdv', 'BSC PDV', 'fa-store', 'bsc_pdv'), ('bsc_coord', 'BSC Coordenação', 'fa-sitemap', 'bsc_coord'),
          ('bsc_cn', 'BSC CN', 'fa-medal', 'bsc_cn'), ('ofertas', 'Ofertas do dia', 'fa-tags', ''),
          ('comunicados', 'Comunicados', 'fa-bullhorn', ''), ('ranking', 'Ranking de vendas', 'fa-trophy', 'ranking_dia'),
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
    """Receita do mês contra a do mês passado e a do mesmo mês do ano passado, sempre até o mesmo dia."""
    mes, ant, ano = somar(ctx.fs_mes), ctx.somas_ant, ctx.somas_ano

    def linha(agora, a, b):
        return {'real': brl(agora), 'mxm': {**contra(agora, a), 'antes': brl(a)}, 'axa': {**contra(agora, b), 'antes': brl(b)}}

    def valor(s, p):
        return s[p]['valor'] if p in s else 0
    linhas = [{'p': p, 'rot': rot, **linha(valor(mes, p), valor(ant, p), valor(ano, p))} for p, rot in PILARES
              if valor(mes, p) or valor(ant, p) or valor(ano, p)]
    total = [sum(x['valor'] for x in s.values()) for s in (mes, ant, ano)]
    return {**linha(*total), 'linhas': linhas, 'de_mes': f'{ctx.ant_inicio:%d/%m} a {ctx.ant:%d/%m}', 'de_ano': f'{ctx.ano_inicio:%d/%m} a {ctx.ano:%d/%m/%Y}'}


# ---------------------------------------------------------------------------
# As visões
# ---------------------------------------------------------------------------
def _evolutivo(user, ctx, escolha):
    """A receita de cada um dos últimos 30 dias; clicar no dia abre as vendas dele."""
    from .models import Venda
    from .permissions import vendas_do_usuario
    por_dia = defaultdict(lambda: [0.0, 0.0, set()])
    for f in ctx.fs_60:
        d = por_dia[f['dia']]
        d[0 if f['pilar'] in SERVICOS else 1] += f['valor']
        d[2].add(f['venda'])
    ds = [ctx.hoje - timedelta(days=i) for i in range(DIAS - 1, -1, -1)]
    pico = max((por_dia[d][0] + por_dia[d][1] for d in ds), default=0) or 1
    dias = []
    for d in ds:
        serv, prod, vendas = por_dia[d]
        dias.append({'dia': d, 'serv': round(max(0, serv) / pico * 100, 1), 'prod': round(max(0, prod) / pico * 100, 1),
                     'dica': f'{d:%d/%m}: {brl(serv + prod)} em {len(vendas)} {"venda" if len(vendas) == 1 else "vendas"}'})
    # Quantas vendas: todas as do recorte, também as que não entram em pilar (troca de chip, pré), como na lista de baixo.
    inicio, hoje = (timezone.make_aware(timezone.datetime(d.year, d.month, d.day)) for d in (ctx.cal.inicio, ctx.hoje))
    n = vendas_do_usuario(user, Venda.objects.filter(data_venda__gte=inicio)).filter(escolha.q).aggregate(
        mes=Count('pk'), hoje=Count('pk', filter=Q(data_venda__gte=hoje)))
    receita, dec = sum(f['valor'] for f in ctx.fs_mes), ctx.cal.decorridos
    return {'dias': dias, 'n_mes': n['mes'], 'n_hoje': n['hoje'], 'receita': receita, 'hoje': sum(f['valor'] for f in ctx.fs_dia),
            'proj': receita / dec * ctx.cal.total if dec else receita}


def _ranking(user, ctx, papel):
    """Quem mais vendeu no mês. Rede: as lojas; coordenador: as da carteira; gerente: os consultores dele; consultor: a rede, com
    o valor só na linha dele (consultor não vê o número do colega)."""
    rede = pn.Ctx(ctx.ref, Recorte(), hoje=ctx.hoje)
    so_cn = papel == mr.CN
    nivel = 'cn' if so_cn or ctx.rec.loja or ctx.rec.cn else 'loja'
    campo = 'vend' if nivel == 'cn' else 'loja'
    soma = defaultdict(float)
    for f in rede.fs_mes:
        if f[campo]:
            soma[f[campo]] += f['valor']
    ordem = sorted(((k, round(v, 2)) for k, v in soma.items() if v > 0), key=lambda x: (-x[1], str(x[0])))
    lugar, antes = {}, None
    for i, (k, v) in enumerate(ordem, 1):
        lugar[k] = lugar[antes[0]] if antes and antes[1] == v else i
        antes = (k, v)
    eu = ctx.rec.cn or user.pk
    if so_cn or ctx.rec.vazio:
        mostra = ordem[:LINHAS]
        if so_cn and eu in lugar and eu not in dict(mostra):
            mostra = mostra[:LINHAS - 1] + [(eu, soma[eu])]
    else:
        dentro = set(ctx.cn_ids if nivel == 'cn' else ctx.lojas_rec)
        mostra = [x for x in ordem if x[0] in dentro][:LINHAS]
    info, L, fotos = rede.cn_info if nivel == 'cn' else {}, lojas(), ind.fotos_das_lojas() if nivel == 'loja' else {}
    maior, linhas = max((v for _k, v in mostra), default=0) or 1, []
    for k, v in mostra:
        if nivel == 'cn':
            i = info.get(k, {})
            nome, sub, foto = nome_de_gente(i.get('nome', '—')), i.get('loja_nome', ''), i.get('foto', '')
        else:
            x = L.get(k, {})
            nome, sub, foto = nome_de_gente(x.get('nome', '—')), nome_de_gente(x.get('coord', '')), fotos.get(k, '')
        ve = not so_cn or k == eu
        linhas.append({'pos': lugar[k], 'nome': nome, 'sub': sub, 'foto': foto, 'ini': iniciais(nome), 'val': brl(v) if ve else '',
                       'larg': round(v / maior * 100) if ve and not so_cn else 0, 'eu': nivel == 'cn' and k == eu})
    return {'linhas': linhas, 'nivel': nivel, 'de': len(ordem)}


def _comissao(user, ctx, papel, cartao):
    """A projeção do cartão, aberta: por pilar para uma pessoa; as maiores da equipe para quem tem equipe."""
    from . import projecao_comissao as pc
    d = {'c': cartao, 'linhas': [], 'por': ''}
    alvo = ctx.rec.cn or (user.pk if papel == mr.CN else 0)
    if alvo:
        linha = next((r for r in pc.linhas_visiveis(user, com_pilares=True) or [] if r['id'] == alvo), None)
        if linha:
            j = pc._da_pessoa(linha, 'movel', [p for p, _r in PILARES])
            d.update(por='por pilar', linhas=[{'nome': p['rot'], 'sub': f'{p["gar"]} já garantidos', 'val': p['proj'], 'larg': p['larg'], 'ic': ind.ICONE.get(p['p'], 'fa-circle')}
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


def _fibra(ctx, cartao):
    """O Detalhado Fixas do Painel, resumido: altas, meta, receita, canceladas, cada tipo e as lojas (ou os consultores)."""
    fx = [f for f in ctx.fs_mes if f['pilar'] == 'fixa']
    altas = [f for f in fx if f['qtd']]
    canceladas = ind.fibras_canceladas(ctx.cal.inicio, ctx.ref) if altas else set()
    perdidas = [f for f in altas if f['item'] in canceladas]
    n = len(altas)
    d = {'altas': num(n), 'meta': cartao['meta'] if not cartao['sem_meta'] else '', 'pct': cartao['real_pct'], 'cor': cartao['cor'], 'falta': cartao['falta'],
         'batida': cartao['batida'], 'receita': brl(sum(f['valor'] for f in fx)), 'ticket': brl(sum(f['valor'] for f in fx) / len(fx), 2) if fx else '—',
         'canceladas': num(len(perdidas)), 'cancel_pct': pct(len(perdidas) / n) if n else '', 'tipos': cartao['tipos'], 'linhas': [], 'nivel': ''}
    if not ctx.rec.cn:
        nivel = 'cn' if len(ctx.lojas_rec) == 1 else 'loja'
        conta = defaultdict(int)
        k = ctx.chave(nivel)
        for f in altas:
            conta[k(f)] += 1
        gente = sorted(((conta[ch], ctx.meta(nivel, ch, 'fixa'), nome) for ch, nome, _s in ctx.membros(nivel) if conta.get(ch)), key=lambda x: (-x[0], x[2]))[:LINHAS - 1]
        d.update(nivel=nivel, linhas=[{'nome': nome_de_gente(nome), 'n': num(q), 'meta': num(m) if m else '', 'pct': pct(q / m) if m else '',
                                       'cor': cor(q / m / (ctx.cal.decorridos / ctx.cal.total)) if m and ctx.cal.decorridos else '',
                                       'larg': round(min(1, q / m) * 100) if m else 0} for q, m, nome in gente])
    return d


def _ofertas(hoje):
    """As ofertas vigentes, uma de cada pilar por vez, sem repetir a que serve a mais de um."""
    from . import ofertas as of
    por = of.por_pilar(hoje)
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
def montar(user, ctx, papel, escolha, bsc, cartoes, cartao_comissao, escondidos, seguro):
    """As visões na ordem do pedido. ``bsc(nivel)`` e ``cartoes()`` são os da abertura: cada conta é feita uma vez."""
    fazer = {
        'bsc_pdv': lambda: bsc('loja'), 'bsc_coord': lambda: bsc('coordenacao'), 'bsc_cn': lambda: bsc('cn'),
        'ofertas': lambda: _ofertas(ctx.hoje), 'comunicados': lambda: _comunicados(user), 'ranking': lambda: _ranking(user, ctx, papel),
        'comissao': lambda: _comissao(user, ctx, papel, cartao_comissao) if cartao_comissao else None,
        'evolutivo': lambda: _evolutivo(user, ctx, escolha), 'crescimento': lambda: crescimento(ctx),
        'fibra': lambda: _fibra(ctx, cartoes()['fixa']),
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
    mes = somar(ctx.fs_mes)
    linhas = [{'p': p, 'rot': rot, 'valor': mes[p]['valor'] if p in mes else 0} for p, rot in PILARES]
    maior = max((x['valor'] for x in linhas), default=0) or 1
    return {'bsc': {'pos': 1 if lider else d.get('pos', 0), 'bloco': bloco, 'nome': nome, 'sub': f'{lider} lidera o {nome}' if lider else nome},
            'pilares': [{**x, 'larg': round(max(0, x['valor']) / maior * 100)} for x in linhas], 'total': sum(f['valor'] for f in ctx.fs_mes),
            'crescimento': crescimento(ctx)}
