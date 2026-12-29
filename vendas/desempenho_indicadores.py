"""Os "Indicadores de desempenho" de /vendas/resultado/ (28/12/2026): como a pessoa (ou a equipe) está vendendo.

Os cartões dos pilares dizem quanto falta para a meta; aqui fica o jeito de vender: BSC e posição, ritmo por dia útil,
ticket, itens por venda, attach, microindicadores e dias sem venda. As contas são as do Painel Diário. Sai em blocos que
o PDF e o app já desenham.
"""
from collections import defaultdict

from . import indicadores as ind
from .indicadores import MICROS_ELEGIVEL, Calendario, Recorte, cor
from .painel_ui import C, P, V, brl, kpis, num, pct, tabela, var

ATTACH_REFERENCIA = .6


def medir(fs):
    """Vendas, valor, itens e attach de uma lista de fatos."""
    from .painel import e_aparelho, vale_attach
    vendas, clientes, valor, itens = set(), defaultdict(lambda: [False, False]), 0.0, 0
    for f in fs:
        vendas.add(f['venda'])
        valor += f['valor']
        itens += f['n']
        c = clientes[(f['cli'], f['dia']) if f['cli'] else ('v', f['venda'])]
        c[0] = c[0] or e_aparelho(f)
        c[1] = c[1] or vale_attach(f)
    com_aparelho = [c for c in clientes.values() if c[0]]
    n = len(vendas)
    return {'vendas': n, 'valor': valor, 'ticket': valor / n if n else None, 'itens': itens / n if n else None,
            'aparelhos': len(com_aparelho), 'com_attach': sum(1 for c in com_aparelho if c[1]),
            'attach': sum(1 for c in com_aparelho if c[1]) / len(com_aparelho) if com_aparelho else None}


def _posicoes(ctx, nivel):
    """[(chave, loja, pontuação, na meta, elegível, quantos pilares, {pilar: projeção ÷ meta}, com fibra)] da rede inteira, do 1º ao último."""
    from .painel import Ctx, ranking_bsc

    def fazer():
        rede = Ctx(ctx.ref, Recorte(), hoje=ctx.hoje)
        return [(r['chave'], rede.cn_info[r['chave']]['loja'] if nivel == 'cn' else r['chave'], r['pont'], r['na_meta'], r['eleg'],
                 len(ind.pilares_bsc(r['fibra'])), {p: r['c'][p]['proj_pct'] for p in r['at']}, r['fibra']) for r in ranking_bsc(rede, nivel)]
    return ind._guardado(f'posicoes_bsc2:{nivel}:{ctx.ref}:{ctx.hoje}', fazer)


def posicao(rk, chave):
    """(posição na rede, posição na loja, quantos na loja) de ``chave``; zeros se não está no ranking.

    Mesma pontuação, mesma posição: no começo do mês boa parte da rede está empatada em zero (28/12/2026)."""
    eu = next((r for r in rk if r[0] == chave), None)
    if eu is None:
        return 0, 0, 0
    da_loja = [r for r in rk if eu[1] and r[1] == eu[1]]

    def lugar(grupo):
        return 1 + sum(1 for r in grupo if round(r[2], 1) > round(eu[2], 1))
    return lugar(rk), lugar(da_loja) if da_loja else 0, len(da_loja)


def _bsc(ctx):
    """O número do BSC do CN ou da loja escolhida, com a posição; ``None`` na carteira e na rede."""
    nivel, chave = ('cn', ctx.rec.cn) if ctx.rec.cn else ('loja', ctx.rec.loja)
    if not chave:
        return None
    rk = _posicoes(ctx, nivel)
    pos, pos_loja, de_loja = posicao(rk, chave)
    if not pos:
        return ('Pontuação BSC', '—', 'sem meta nem venda no mês')
    _c, loja, pont, na_meta, eleg, de = next(r[:6] for r in rk if r[0] == chave)
    onde = f'{pos}º de {len(rk)} na rede'
    if nivel == 'cn' and loja:
        onde += f' · {pos_loja}º de {de_loja} na loja'
    return ('Pontuação BSC', num(pont, 1) + '%', f'{onde} · {na_meta} de {de} pilares no ritmo da meta', 'ok' if eleg else cor(pont / 100))


def _contra(agora, antes):
    return f'{var(agora / antes - 1)} contra o mês anterior' if agora is not None and antes else 'sem base no mês anterior'


def indicadores(ctx):
    from .painel import micros_do_mes, ranking_bsc, sequencia_zerada
    m, a = medir(ctx.fs_mes), medir(ctx.fs_ant)
    du, du_ant = ctx.cal.decorridos or 1, Calendario(ctx.ant).decorridos or 1
    ritmo, ritmo_ant = m['vendas'] / du, a['vendas'] / du_ant
    um_so = bool(ctx.rec.cn)
    itens = [_bsc(ctx),
             ('Vendas por dia útil', num(ritmo, 2), _contra(ritmo, ritmo_ant)),
             ('Ticket médio por venda', brl(m['ticket']), _contra(m['ticket'], a['ticket'])),
             ('Itens por venda', num(m['itens'], 1), _contra(m['itens'], a['itens'])),
             ('Attach', pct(m['attach']), (f'{num(m["com_attach"])} de {num(m["aparelhos"])} clientes de smartphone levaram acessório'
                                           if m['aparelhos'] else 'nenhum smartphone vendido no mês'),
              cor(m['attach'] / ATTACH_REFERENCIA) if m['attach'] is not None else ''),
             ('Vendido contra o mês anterior', var(m['valor'] / a['valor'] - 1) if a['valor'] else '—',
              f'{brl(a["valor"])} até {ctx.ant:%d/%m}')]
    micros = micros_do_mes(ctx, 'cn')
    dias = defaultdict(set)
    for f in ctx.fs_60:
        dias[f['vend']].add(f['dia'])
    todos = [rot for rot, _q in MICROS_ELEGIVEL]
    if um_so:
        tem = micros.get(ctx.rec.cn, set())
        falta = [rot for rot in todos if rot not in tem]
        parado = sequencia_zerada(dias[ctx.rec.cn], ctx.ref, ctx.hoje)
        itens += [('Microindicadores', f'{len(todos) - len(falta)} de {len(todos)}', f'falta: {", ".join(falta)}' if falta else 'vendeu todos',
                   'ok' if not falta else cor((len(todos) - len(falta)) / len(todos))),
                  ('Dias seguidos sem venda', num(parado), 'domingo não conta', 'ok' if not parado else ('atencao' if parado == 1 else 'ruim'))]
        return [kpis([i for i in itens if i], 'Indicadores de desempenho')]

    # Equipe: quem está completo, quem está parado e a tabela por CN.
    res = ctx.resumo('cn')
    pont = {r['chave']: r for r in ranking_bsc(ctx, 'cn', res=res)}
    por_cn, antes = defaultdict(list), defaultdict(float)
    for f in ctx.fs_mes:
        por_cn[f['vend']].append(f)
    for f in ctx.fs_ant:
        antes[f['vend']] += f['valor']
    linhas, completos, parados = [], 0, 0
    for r in sorted((x for x in res if x['chave'] in pont), key=lambda x: -pont[x['chave']]['pont']):
        k, b = r['chave'], pont[r['chave']]
        x, tem, parado = medir(por_cn[k]), len(micros.get(k, ())), sequencia_zerada(dias[k], ctx.ref, ctx.hoje)
        completos += tem == len(todos)
        parados += parado > 0
        linhas.append({'cels': [
            C(r['nome'], 'nome', titulo=r['sub']), C(num(b['pont'], 1) + '%', 'num at-' + (cor(b['pont'] / 100) or 'ruim')),
            C(f'{b["na_meta"]} de {len(ind.pilares_bsc(b["fibra"]))}', 'num'), C(num(x['vendas'] / du, 2), 'num'),
            C(brl(x['ticket']) if x['ticket'] is not None else '-', 'num'), C(num(x['itens'], 1) if x['itens'] is not None else '-', 'num'),
            P(x['attach']) if x['attach'] is None else C(pct(x['attach']), 'num at-' + cor(x['attach'] / ATTACH_REFERENCIA)),
            C(f'{tem} de {len(todos)}', 'num at-ok' if tem == len(todos) else 'num'),
            C(num(parado), 'num' + (' at-ruim' if parado > 1 else '')), V(x['valor'] / antes[k] - 1 if antes[k] else None)],
            'q': {**{a_: v for a_, v in ctx.p.items() if a_ != 'cn'}, 'cn': k}})
    if linhas:
        itens += [('CNs com todos os microindicadores', f'{completos} de {len(linhas)}', ', '.join(todos)),
                  ('CNs parados', f'{parados} de {len(linhas)}', 'um dia ou mais sem venda (domingo não conta)', 'ok' if not parados else 'atencao')]
    tb = tabela('Desempenho por CN', [('CN', 'txt'), ('BSC', 'num'), ('Pilares no ritmo', 'num'), ('Vendas por dia útil', 'num'),
                                      ('Ticket médio', 'num'), ('Itens por venda', 'num'), ('Attach', 'num'), ('Micro', 'num'),
                                      ('Dias sem venda', 'num'), ('Contra o mês anterior', 'num')], [], id='desempenho-cn',
                sub='Do maior para o menor BSC. Attach: referência de 60%. Clique no nome para abrir só ele.')
    tb['linhas'] = linhas
    return [kpis([i for i in itens if i], 'Indicadores de desempenho')] + ([tb] if linhas else [])
