"""A janela "Ver detalhes" de um pilar em Resultados (23/12/2026): o cartão aberto, o dia a dia, quem vendeu e o que vendeu.

Nenhuma conta nova: tudo sai do mesmo ``Ctx`` (data, período e recorte) da página que está aberta atrás.
"""
from collections import defaultdict
from datetime import timedelta

from .indicadores import EM_QTD, ROTULO, cor, real_de, somar
from .painel import ICONE, TODOS, VAZIO, _quebras_dos_pilares, card_pilar
from .painel_ui import brl, num, pct, val

MAX_ITENS = 12
SEMANA = ('seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom')


def _altura(v, maior):
    return round(max(0, v) / maior * 100, 1) if maior else 0


def _dias(ctx, p, c):
    """Cada dia do dia 1 (ou do "De") até a data: vendido, acumulado e as metas dos dois."""
    fs = somar((f for f in ctx.fs_mes if f['pilar'] == p), lambda f: f['dia'])
    uteis, saida, ac, meta_ac = set(ctx.cal.dus), [], 0.0, 0.0
    for i in range((ctx.ref - ctx.cal.inicio).days + 1):
        d = ctx.cal.inicio + timedelta(days=i)
        v = real_de(fs.get(d, VAZIO), p)
        m = c['meta_du'] if d in uteis else 0.0
        ac, meta_ac = ac + v, meta_ac + m
        saida.append({'d': d, 'sem': SEMANA[d.weekday()], 'util': d in uteis, 'v': v, 'm': m, 'ac': ac, 'mac': meta_ac,
                      'v_t': val(p, v), 'm_t': val(p, m) if m else '', 'ac_t': val(p, ac), 'mac_t': val(p, meta_ac) if meta_ac else '',
                      'pct_t': pct(v / m) if m else '', 'pac_t': pct(ac / meta_ac) if meta_ac else ''})
    maior, maior_ac = max([max(x['v'], x['m']) for x in saida] or [0]), max([max(x['ac'], x['mac']) for x in saida] or [0])
    for x in saida:
        x.update({'h': _altura(x['v'], maior), 'hm': _altura(x['m'], maior), 'ha': _altura(x['ac'], maior_ac), 'hma': _altura(x['mac'], maior_ac),
                  'cor': cor(x['v'] / x['m']) if x['m'] else 'livre', 'cor_ac': cor(x['ac'] / x['mac']) if x['mac'] else 'livre'})
    return saida


def _quem(ctx, p, nivel):
    """Quem vendeu o pilar no recorte, do maior para o menor % da meta; o clique filtra a página por ele."""
    campo = {'cn': 'cn', 'loja': 'loja'}.get(nivel, 'coord')
    saida = []
    for r in ctx.resumo(nivel, [p]):
        c = r['c'][p]
        if not c['real'] and not c['meta']:
            continue
        at = c['ating_mes'] if ctx.de else c['proj_pct']
        saida.append({'nome': r['nome'], 'sub': r['sub'], 'real': c['real'], 'real_t': val(p, c['real']), 'meta_t': val(p, c['meta']) if c['meta'] else '',
                      'at': at if at is not None else -1, 'at_t': pct(at) if at is not None else 'sem meta', 'cor': cor(at),
                      'larg': round(min(1, at or 0) * 100), 'dia_t': val(p, c['gap_min']) if c['meta'] and c['falta'] and not ctx.de else '',
                      'q': {**ctx.p, campo: r['chave']}})
    return sorted(saida, key=lambda x: (-x['at'], -x['real'], x['nome']))


def _itens(ctx, p):
    """O que foi vendido, do maior para o menor (quantidade na Fixa, R$ nos outros)."""
    por = defaultdict(lambda: [0.0, 0, 0.0])
    for f in ctx.fs_mes:
        if f['pilar'] == p:
            x = por[f['nome'] or 'Sem nome']
            x[0] += f['qtd'] if p in EM_QTD else f['valor']
            x[1] += f['n']
            x[2] += f['valor']
    ordem = sorted(por.items(), key=lambda i: (-i[1][0], i[0]))
    if len(ordem) > MAX_ITENS:
        resto = ordem[MAX_ITENS - 1:]
        ordem = ordem[:MAX_ITENS - 1] + [(f'Outros {len(resto)}', [sum(x[1][k] for x in resto) for k in range(3)])]
    total, maior = sum(x[0] for _n, x in ordem), max([x[0] for _n, x in ordem] or [0])
    return [{'nome': n, 'larg': _altura(x[0], maior), 'v_t': val(p, x[0]), 'n_t': brl(x[2]) if p in EM_QTD else f'{num(x[1])} {"item" if x[1] == 1 else "itens"}',
             'pct_t': pct(x[0] / total) if total else ''} for n, x in ordem]


def janela(ctx, visao, p):
    todos = ctx.total(TODOS)
    c = todos[p]
    card = card_pilar(ctx, p, somar(ctx.fs_mes).get(p, VAZIO), c, real_de(ctx.somas_ant.get(p, VAZIO), p), _quebras_dos_pilares(ctx).get(p))
    nivel = 'cn' if visao == 'cn' else ('loja' if (ctx.rec.coord or ctx.rec.gerente) else 'coordenacao')
    rest, meta = ctx.cal.restantes, c['meta'] or 0
    ritmo = c['real'] / ctx.cal.decorridos if ctx.cal.decorridos else 0.0
    ese = None
    if meta and rest and not ctx.de:
        precisa = c['falta'] / rest
        teto = max(ritmo, precisa, c['meta_du']) * 2 or 1
        ese = {'real': c['real'], 'meta': meta, 'rest': rest, 'ritmo': ritmo, 'precisa': precisa, 'teto': teto, 'passo': teto / 200,
               'qtd': 1 if p in EM_QTD else 0, 'precisa_t': val(p, precisa), 'marca': _altura(precisa, teto)}
    dias = _dias(ctx, p, c)
    com = [d for d in dias if d['v'] > 0]
    melhor = max(com, key=lambda d: d['v']) if com else None
    i = TODOS.index(p)
    return {
        'p': p, 'rot': ROTULO[p], 'icone': ICONE.get(p, 'fa-circle'), 'c': card, 'quando': ctx.quando, 'recorte': ctx.rec.rotulo(), 'de': ctx.de,
        'anel': round(min(1, c['proj_pct'] or 0) * 100, 1), 'larg_real': round(min(1, c['real'] / meta) * 100, 1) if meta else 0,
        'larg_ate': round(min(1, c['meta_ate'] / meta) * 100, 1) if meta else 0, 'larg_proj': round(min(1, c['proj'] / meta) * 100, 1) if meta else 0,
        'meta_t': val(p, c['meta']) if meta else 'sem meta', 'real_t': val(p, c['real']), 'proj_t': val(p, c['proj']), 'falta_t': val(p, c['falta']),
        'ate_t': val(p, c['meta_ate']), 'dia_t': val(p, c['real_dia']), 'meta_dia_t': val(p, c['meta_du']), 'gap_t': val(p, c['gap_min']),
        'ating_mes': pct(c['ating_mes']), 'rest': rest, 'ese': ese,
        'dias': dias, 'melhor': melhor, 'dias_com': len(com), 'dias_meta': sum(1 for d in dias if d['m'] and d['v'] >= d['m']), 'dias_uteis': sum(1 for d in dias if d['m']),
        'quem': [] if ctx.rec.cn else _quem(ctx, p, nivel), 'quem_rot': {'cn': 'Consultores', 'loja': 'Lojas'}.get(nivel, 'Coordenações'),
        'itens': _itens(ctx, p),
        'pilares': [{'p': k, 'rot': ROTULO[k], 'icone': ICONE.get(k, 'fa-circle'), 'cor': cor(todos[k]['proj_pct']),
                     'pct': pct(todos[k]['proj_pct']) if todos[k]['meta'] else 'sem meta', 'ativo': k == p} for k in TODOS],
        'antes': TODOS[i - 1], 'depois': TODOS[(i + 1) % len(TODOS)],
    }
