"""Páginas do Painel Diário (/vendas/painel/) — o espelho do Power BI "Painel Diário – Acompanhamento Gerencial", em D0.

Cada página é uma função ``(ctx, visao) -> [blocos]``. As contas estão em ``indicadores``; o desenho em
``painel_ui`` e no template ``vendas/painel/_blocos.html``. O que o portal não tem (Sniper, Oportunidade,
parceiros VI, CRM) aparece com o aviso de que não há fonte, no lugar de número inventado.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from functools import cached_property

from django.db.models import Min

from . import indicadores as ind
from .indicadores import (EM_QTD, ICONE, MICROS, PILARES, PRODUTOS, ROTULO, ROTULO_MICRO, SERVICOS, VAZIO,
                          Calendario, conta, cor, lojas, mes_rotulo, pessoas, real_de, somar)
from .painel_ui import (C, P, V, aviso, barras, brl, brlc, grade, kpis, num, pct, podio, svg_linhas, tabela,
                        texto, val, var)

TODOS = [p for p, _ in PILARES]

SECOES = [
    ('PERFORMANCE', [('resultados', 'Resultados', 'fa-chart-pie'), ('evolutivo', 'Evolutivo', 'fa-chart-line'),
                     ('historico', 'Histórico Painel', 'fa-clock-rotate-left'),
                     ('produtividade', 'Produtividade', 'fa-gauge-high')]),
    ('RANKINGS & DESAFIOS', [('bsc', 'BSC', 'fa-trophy'), ('desafios', 'Desafios', 'fa-flag-checkered'),
                             ('matinal', 'Matinal', 'fa-mug-hot')]),
    ('OPERAÇÃO DIÁRIA', [('zerados', 'Zerados', 'fa-circle-exclamation'), ('conferencia', 'Conferência D-1', 'fa-list-check'),
                         ('consultar', 'Consultar Vendas', 'fa-magnifying-glass'), ('oportunidade', 'Oportunidade', 'fa-bullseye'),
                         ('attach', 'Attach', 'fa-paperclip')]),
    ('DETALHAMENTO', [('detalhado', 'Detalhado', 'fa-table'), ('detalhado-fixas', 'Detalhado Fixas', 'fa-wifi'),
                      ('novatos', 'Visão Novatos', 'fa-seedling'), ('operacoes', 'Operações', 'fa-gears')]),
]
DESCRICAO = {
    'resultados': 'Meta, real e projeção por pilar; por CN, PDV/coordenação, Sniper e fechamento.',
    'evolutivo': 'Receita e volume mês a mês, com a tendência.',
    'historico': 'Cada mês fechado: real × meta por pilar.',
    'produtividade': 'Vendas por dia útil e conversão, por CN e por loja.',
    'bsc': 'Pontuação ponderada por pilar e elegibilidade (6 de 7).',
    'desafios': 'Vale Saúde e Fibra B2B: quantidade e Confianças.',
    'matinal': 'BSC das lojas e o resumo estratégico do dia.',
    'zerados': 'Quem está sem venda: no mês, no dia e há quantos dias.',
    'conferencia': 'Auditoria D-1: o que foi conferido, o problema e o impacto.',
    'consultar': 'Consulta venda a venda de serviços e produtos.',
    'oportunidade': 'Base de oportunidades de venda.',
    'attach': 'Acessórios e eletrônicos junto do smartphone.',
    'detalhado': 'Dia, até a data e mês por loja, por CN e por serviço.',
    'detalhado-fixas': 'Altas de fibra por tipo, B2B, receita e ticket.',
    'novatos': 'Quem tem até 90 dias de casa: meta, real e evolução.',
    'operacoes': 'CRM, VI (parceiros) e RFM dos clientes.',
}
VISOES = {
    'resultados': [('cn', 'Por CN'), ('coordenacao', 'PDV / Coordenação'), ('sniper', 'Por Sniper'),
                   ('fechamento', 'Fechamento')],
    'evolutivo': [('servicos', 'Serviços'), ('produtos', 'Produtos')],
    'produtividade': [('cn', 'Por CN'), ('loja', 'Por loja')],
    'bsc': [('cn', 'BSC CN'), ('loja', 'BSC PDV'), ('coordenacao', 'BSC Coordenador'), ('sniper', 'BSC Sniper')],
    'desafios': [('vale_saude', 'Vale Saúde'), ('fibra_b2b', 'Fibra B2B')],
    'zerados': [('dias', 'Total mês (dias)'), ('mes', 'Mês'), ('dia', 'Dia'), ('corridos', 'Corridos')],
    'conferencia': [('servicos', 'Serviços · Análises'), ('produtos', 'Produtos · Análises'),
                    ('consultar-servicos', 'Consultar serviços'), ('consultar-produtos', 'Consultar produtos')],
    'consultar': [('servicos', 'Serviços'), ('produtos', 'Produtos')],
    'attach': [('loja', 'Loja'), ('cn', 'CN'), ('geral', 'Geral'), ('aparelho', 'Aparelho')],
    'detalhado': [('loja', 'Por loja'), ('cn', 'Por CN'), ('servico', 'Por serviço')],
    'detalhado-fixas': [('loja', 'Por loja'), ('cn', 'Por CN')],
    'operacoes': [('crm', 'CRM'), ('vi', 'VI'), ('rfm', 'RFM')],
}
# Sub-filtro "ver por" de algumas visões.
VER = {'fechamento': [('cn', 'CN'), ('loja', 'Loja'), ('coordenacao', 'Coordenador')],
       'zerados': [('cn', 'CN'), ('loja', 'Loja')],
       'desafios': [('cn', 'CN'), ('loja', 'Loja'), ('coordenacao', 'Coordenador')]}
PAGINAS = {slug: (rot, ic) for _s, ps in SECOES for slug, rot, ic in ps}


class Ctx:
    """Tudo o que uma página precisa: data, recorte, filtros e os fatos já filtrados (calculados uma vez)."""

    def __init__(self, ref, rec, pilar='', ver='', params=None, hoje=None):
        self.ref, self.rec, self.pilar, self.ver = ref, rec, pilar, ver
        self.p = params or {}
        self.cal = Calendario(ref)
        self.hoje = hoje or ref

    @cached_property
    def fs_mes(self):
        return self.rec.filtrar(ind.fatos(self.cal.inicio, self.ref))

    @cached_property
    def fs_dia(self):
        return [f for f in self.fs_mes if f['dia'] == self.ref]

    @cached_property
    def ant(self):
        return self.cal.mes_anterior_mesmo_dia()

    @cached_property
    def fs_ant(self):
        return self.rec.filtrar(ind.fatos(self.ant.replace(day=1), self.ant))

    @cached_property
    def fs_60(self):
        return self.rec.filtrar(ind.fatos(self.ref - timedelta(days=60), self.ref))

    @cached_property
    def mt(self):
        return ind.metas(self.cal.inicio)

    @cached_property
    def lojas_rec(self):
        return self.rec.lojas()

    # ---- níveis (cn, loja, coordenacao) -------------------------------------------------------
    def chave(self, nivel):
        if nivel == 'cn':
            return lambda f: f['vend'] or None
        if nivel == 'loja':
            return lambda f: f['loja'] or None
        L = lojas()
        return lambda f: L.get(f['loja'], {}).get('coord') or None

    def meta(self, nivel, chave, pilar):
        mt = self.mt
        if nivel == 'cn':
            return mt['cn'].get((chave, pilar))
        if nivel == 'loja':
            return mt['loja'].get((chave, pilar))
        L = lojas()
        vals = [mt['loja'][(l, pilar)] for l in self.lojas_rec if L[l]['coord'] == chave and (l, pilar) in mt['loja']]
        return sum(vals) if vals else None

    @cached_property
    def cn_ids(self):
        if self.rec.cn:
            return [self.rec.cn]
        ls = set(self.lojas_rec)
        ids = {u for u, l in self.mt['cn_loja'].items() if l in ls} | {f['vend'] for f in self.fs_mes if f['vend']}
        return sorted(ids)

    @cached_property
    def cn_info(self):
        info = pessoas(self.cn_ids)
        L = lojas()
        for uid in self.cn_ids:
            i = info.setdefault(uid, {'nome': self.mt['cn_nome'].get(uid, f'#{uid}'), 'loja': '', 'admissao': None, 'foto': ''})
            i['loja'] = self.mt['cn_loja'].get(uid) or i.get('loja') or ''
            i['loja_nome'] = L.get(i['loja'], {}).get('nome', '—')
            i['coord'] = L.get(i['loja'], {}).get('coord', '—')
        return info

    def membros(self, nivel):
        """[(chave, nome, sub)] do nível dentro do recorte."""
        L = lojas()
        if nivel == 'cn':
            return sorted(((u, self.cn_info[u]['nome'], self.cn_info[u]['loja_nome']) for u in self.cn_ids),
                          key=lambda x: x[1])
        if nivel == 'loja':
            return [(k, L[k]['nome'], L[k]['coord']) for k in sorted(self.lojas_rec, key=lambda k: L[k]['nome'])]
        coords = sorted({L[k]['coord'] for k in self.lojas_rec})
        return [(c, c, f'{sum(1 for k in self.lojas_rec if L[k]["coord"] == c)} lojas') for c in coords]

    def resumo(self, nivel, pilares=TODOS, fs_mes=None, fs_dia=None):
        """[{chave, nome, sub, c: {pilar: conta}, s: {pilar: soma do mês}}] por membro do nível."""
        k = self.chave(nivel)
        mes = somar(self.fs_mes if fs_mes is None else fs_mes, lambda f: (k(f), f['pilar']))
        dia = somar(self.fs_dia if fs_dia is None else fs_dia, lambda f: (k(f), f['pilar']))
        saida = []
        for chave, nome, sub in self.membros(nivel):
            cs, ss = {}, {}
            for p in pilares:
                sm = mes.get((chave, p), VAZIO)
                cs[p] = conta(real_de(sm, p), real_de(dia.get((chave, p), VAZIO), p), self.meta(nivel, chave, p), self.cal)
                ss[p] = sm
            saida.append({'chave': chave, 'nome': nome, 'sub': sub, 'c': cs, 's': ss})
        return saida

    def total(self, pilares=TODOS):
        mes, dia = somar(self.fs_mes), somar(self.fs_dia)
        return {p: conta(real_de(mes.get(p, VAZIO), p), real_de(dia.get(p, VAZIO), p), self.rec.meta(self.mt, p), self.cal)
                for p in pilares}


def _cab_du(ctx):
    cal = ctx.cal
    return kpis([('Dias úteis até a data', str(cal.decorridos), f'de {cal.total} no mês'),
                 ('Restantes', str(cal.restantes), 'depois de hoje' if ctx.ref == ctx.hoje else 'depois da data'),
                 ('Recorte', ctx.rec.rotulo(), mes_rotulo(ctx.ref)),
                 ('Metas', 'carregadas' if ctx.mt['existe'] else 'sem competência', 'gestão de metas',
                  '' if ctx.mt['existe'] else 'ruim')])


# =============================================================================================
# HOME
# =============================================================================================
def p_home(ctx, _visao):
    tot = somar(ctx.fs_dia, lambda f: 'x')['x'] if ctx.fs_dia else VAZIO
    mes = somar(ctx.fs_mes, lambda f: 'x')['x'] if ctx.fs_mes else VAZIO
    c = ctx.total()
    na_meta = sum(1 for p in TODOS if (c[p]['proj_pct'] or 0) >= 1)
    blocos = [kpis([('Receita do dia', brl(tot['valor']), f'{len(tot["vendas"])} venda(s) · {ctx.ref:%d/%m}'),
                    ('Receita no mês', brlc(mes['valor']), f'{len(mes["vendas"])} venda(s) até a data'),
                    ('Pilares projetando a meta', f'{na_meta}/7', ctx.rec.rotulo(), cor(na_meta / 7)),
                    ('Dias úteis', f'{ctx.cal.decorridos}/{ctx.cal.total}', f'{ctx.cal.restantes} restantes')])]
    # 13/12/2026: o mês de cada pilar num olhar só (as mesmas contas dos cartões de Resultados).
    blocos.append({'tipo': 'semaforo', 'titulo': 'Como está cada pilar no mês', 'itens': [
        {'p': p, 'rot': ROTULO[p], 'icone': ICONE.get(p, 'fa-circle'), 'cor': cor(c[p]['proj_pct']),
         'pct': pct(c[p]['proj_pct']), 'largura': round(min(1, c[p]['proj_pct'] or 0) * 100),
         'real': val(p, c[p]['real'], True), 'meta': val(p, c[p]['meta'], True), 'proj': val(p, c[p]['proj'], True),
         'falta': val(p, c[p]['falta'], True), 'sem_meta': c[p]['meta'] is None}
        for p in TODOS]})
    blocos.append({'tipo': 'home', 'secoes': [{'titulo': s, 'paginas': [{'slug': slug, 'rot': rot, 'ic': ic,
                                                                         'desc': DESCRICAO.get(slug, '')} for slug, rot, ic in ps]}
                                               for s, ps in SECOES]})
    return blocos


# =============================================================================================
# PERFORMANCE
# =============================================================================================
def _qualidade(p, sm, c, cal):
    n = sm['n'] or 0
    if p == 'fixa':
        proj_rec = (sm['valor'] / cal.decorridos * cal.total) if cal.decorridos else sm['valor']
        return [('Real receita', brlc(sm['valor'])), ('Projeção receita', brlc(proj_rec)),
                ('Ticket médio', brl(sm['valor'] / sm['qtd'], 2) if sm['qtd'] else '—')]
    return [('Ticket médio', brl(sm['valor'] / n, 2) if n else '—'), ('Volume mês', num(n))]


def card_pilar(ctx, p, sm, c, ant_real):
    mxm = (c['real'] / ant_real - 1) if ant_real else None
    meta = c['meta']
    return {
        'p': p, 'rot': ROTULO[p], 'icone': ICONE.get(p, 'fa-circle'), 'sem_meta': meta is None,
        'proj_txt': pct(c['proj_pct']), 'proj_cor': cor(c['proj_pct']),
        'graus': min(360, round((c['proj_pct'] or 0) * 360)),
        'mes': [('Meta mês', val(p, meta, True)), ('Real até a data', val(p, c['real'], True)),
                ('Projeção', val(p, c['proj'], True))],
        'dia': [('Meta DU', val(p, c['meta_du'], True)), (f'Real {ctx.ref:%d/%m}', val(p, c['real_dia'], True)),
                ('Meta GAP', val(p, c['gap'], True))],
        'ating': [('x meta até a data', pct(c['ating_ate']), cor(c['ating_ate'])),
                  ('x meta do dia', pct(c['ating_dia']), cor(c['ating_dia']))],
        'qual': _qualidade(p, sm, c, ctx.cal),
        'falta': val(p, c['falta'], True), 'falta_pct': round(min(1, c['real'] / meta) * 100) if meta else 0,
        'mxm': var(mxm), 'mxm_cls': '' if mxm is None else ('sobe' if mxm >= 0 else 'desce'),
        'mxm_sub': f'vs {mes_rotulo(ctx.ant)} até dia {ctx.ant.day}', 'axa': '—',
        'axa_sub': f'vs {mes_rotulo(ctx.ref.replace(year=ctx.ref.year - 1))} (sem vendas no portal)',
    }


def _mini(ctx, rot, fs_mes, fs_dia, base_qtd, em_qtd=True):
    q = sum(f['qtd'] if em_qtd else f['n'] for f in fs_mes)
    v = sum(f['valor'] for f in fs_mes)
    qd = sum(f['qtd'] if em_qtd else f['n'] for f in fs_dia)
    cal = ctx.cal
    proj_q = q / cal.decorridos * cal.total if cal.decorridos else q
    proj_v = v / cal.decorridos * cal.total if cal.decorridos else v
    return {'rot': rot, 'linhas': [('Real até a data', num(q) if em_qtd else brlc(v)), ('Projeção receita', brlc(proj_v)),
                                   ('Ticket médio', brl(v / q, 2) if q else '—'), (f'Real {ctx.ref:%d/%m}', num(qd)),
                                   ('Projeção volume', num(proj_q)), ('Participação', pct(q / base_qtd) if base_qtd else '—')]}


def _bloco_pilares(ctx, pilares, titulo):
    c = ctx.total(pilares)
    mes, ant = somar(ctx.fs_mes), somar(ctx.fs_ant)
    return {'tipo': 'pilares', 'titulo': titulo,
            'cards': [card_pilar(ctx, p, mes.get(p, VAZIO), c[p], real_de(ant.get(p, VAZIO), p)) for p in pilares]}


def _tabela_pct(ctx, nivel, pilares, titulo, col_nome='Consultor'):
    linhas = []
    for r in ctx.resumo(nivel, pilares):
        if not any(r['s'][p]['n'] for p in pilares) and all(r['c'][p]['meta'] is None for p in pilares):
            continue
        linhas.append([C(r['nome'], 'nome', titulo=r['sub']), r['sub']] + [P(r['c'][p]['ating_ate']) for p in pilares])
    linhas.sort(key=lambda l: l[0]['v'])
    tot = ctx.total(pilares)
    return tabela(titulo, [(col_nome, 'txt'), ('Loja' if nivel == 'cn' else 'Coordenação', 'txt')]
                  + [(ROTULO[p], 'num') for p in pilares], linhas,
                  total=[C('Total', 'nome'), ''] + [P(tot[p]['ating_ate']) for p in pilares],
                  sub='% da meta até a data (meta do mês ÷ dias úteis × dias decorridos)')


def p_resultados(ctx, visao):
    visao = visao or 'cn'
    if visao == 'sniper':
        return [aviso('Resultados por Sniper', 'O portal ainda não tem o cadastro de Sniper (vendedor volante). '
                      'Quando houver, esta visão mostra os mesmos cartões por Sniper.', 'fa-user-ninja')]
    if visao == 'fechamento':
        return p_fechamento(ctx)
    b = [_cab_du(ctx), _bloco_pilares(ctx, SERVICOS, 'SERVIÇOS')]
    fm = [f for f in ctx.fs_mes if f['pilar'] == 'fixa']
    fd = [f for f in ctx.fs_dia if f['pilar'] == 'fixa']
    base = sum(f['qtd'] for f in fm)
    b.append({'tipo': 'minis', 'titulo': '', 'cards': [
        _mini(ctx, 'TV', [f for f in fm if f['tv']], [f for f in fd if f['tv']], base),
        _mini(ctx, 'Banda Larga', [f for f in fm if f['bl']], [f for f in fd if f['bl']], base)]})
    nivel = 'cn' if visao == 'cn' else ('loja' if (ctx.rec.coord or ctx.rec.gerente) else 'coord')
    rot = {'cn': 'Consultor', 'loja': 'PDV', 'coord': 'Coordenação'}[nivel]
    b.append(_tabela_pct(ctx, nivel if nivel != 'coord' else 'coordenacao', SERVICOS, f'Detalhado por {rot} · serviços', rot))
    b.append(_bloco_pilares(ctx, PRODUTOS, 'PRODUTOS'))
    sm = [f for f in ctx.fs_mes if f['pilar'] == 'simcard']
    sd = [f for f in ctx.fs_dia if f['pilar'] == 'simcard']
    eletr = sum(f['valor'] for f in ctx.fs_mes if f['pilar'] in ('eletronicos', 'simcard'))
    vs = sum(f['valor'] for f in sm)
    cal = ctx.cal
    b.append({'tipo': 'minis', 'titulo': '', 'cards': [{'rot': 'SIM Card', 'linhas': [
        ('Real até a data', brl(vs)), (f'Real {ctx.ref:%d/%m}', brl(sum(f['valor'] for f in sd))),
        ('Volume mês', num(sum(f['n'] for f in sm))), ('Representatividade', pct(vs / eletr) if eletr else '—'),
        ('Projeção', brl(vs / cal.decorridos * cal.total if cal.decorridos else vs))]}]})
    b.append(_tabela_pct(ctx, nivel if nivel != 'coord' else 'coordenacao', PRODUTOS, f'Detalhado por {rot} · produtos', rot))
    return b


def p_fechamento(ctx):
    nivel = {'cn': 'cn', 'loja': 'loja', 'coordenacao': 'coordenacao'}.get(ctx.ver or 'loja', 'loja')
    rot = {'cn': 'CN', 'loja': 'Loja', 'coordenacao': 'Coordenação'}[nivel]
    res = ctx.resumo(nivel)
    blocos = [_cab_du(ctx)]
    tabs = []
    for p in TODOS:
        linhas = []
        for r in sorted(res, key=lambda r: -(r['c'][p]['ating_ate'] if r['c'][p]['ating_ate'] is not None else -1)):
            c = r['c'][p]
            if c['meta'] is None and not c['real']:
                continue
            linhas.append([C(r['nome'], 'nome'), C(val(p, c['real']), 'num'), C(val(p, c['meta_ate']), 'num'),
                           C(val(p, c['falta_ate']), 'num'), P(c['ating_ate']), P(c['proj_pct'])])
        t = ctx.total([p])[p]
        tabs.append(tabela(ROTULO[p], [(rot, 'txt'), ('Real', 'num'), ('Meta até a data', 'num'), ('Faltante', 'num'),
                                       ('Atingimento', 'num'), ('Projeção meta mês', 'num')], linhas,
                           total=[C('Total', 'nome'), C(val(p, t['real']), 'num'), C(val(p, t['meta_ate']), 'num'),
                                  C(val(p, t['falta_ate']), 'num'), P(t['ating_ate']), P(t['proj_pct'])]))
    blocos.append(grade(tabs, 2))
    return blocos


def _meses(ate, quantos):
    saida, m = [], ate.replace(day=1)
    for _ in range(quantos):
        saida.append(m)
        m = (m - timedelta(days=1)).replace(day=1)
    return list(reversed(saida))


def _fim(m, ref):
    nxt = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
    return min(ref, nxt - timedelta(days=1))


def primeiro_mes():
    from .models import Venda
    return ind._guardado('primeiro', lambda: (Venda.objects.aggregate(m=Min('data_venda'))['m']))


def p_evolutivo(ctx, visao):
    visao = visao or 'servicos'
    pilares = [ctx.pilar] if ctx.pilar in TODOS else (SERVICOS if visao == 'servicos' else PRODUTOS)
    try:
        quantos = max(2, min(24, int(ctx.p.get('periodo') or 6)))
    except ValueError:
        quantos = 6
    meses = _meses(ctx.ref, quantos)
    prim = primeiro_mes()
    if prim:
        meses = [m for m in meses if m >= prim.date().replace(day=1)] or meses[-1:]
    receita, volume = defaultdict(list), defaultdict(list)
    for m in meses:
        s = somar(ctx.rec.filtrar(ind.fatos(m, _fim(m, ctx.ref))))
        for p in pilares:
            sm = s.get(p, VAZIO)
            receita[p].append(sm['valor'])
            volume[p].append(sm['qtd'] if p in EM_QTD else sm['n'])
    rot = [mes_rotulo(m) for m in meses]
    return [kpis([('Período', f'{rot[0]} a {rot[-1]}', f'{len(meses)} mês(es) com venda no portal'),
                  ('Recorte', ctx.rec.rotulo(), ', '.join(ROTULO[p] for p in pilares))]),
            svg_linhas('Receita mês a mês', rot, [(ROTULO[p], receita[p]) for p in pilares], fmt=brlc,
                       sub='Linha tracejada: tendência (só com um pilar escolhido)'),
            svg_linhas('Volume mês a mês', rot, [(ROTULO[p], volume[p]) for p in pilares], fmt=num),
            tabela('Valores', [('Mês', 'txt')] + [(ROTULO[p], 'num') for p in pilares],
                   [[m] + [C(f'{brlc(receita[p][i])} · {num(volume[p][i])}', 'num') for p in pilares] for i, m in enumerate(rot)],
                   sub='Receita · volume')]


def p_historico(ctx, _visao):
    prim = primeiro_mes()
    inicio = prim.date().replace(day=1) if prim else ctx.cal.inicio
    meses = []
    m = ctx.cal.inicio
    while m >= inicio and len(meses) < 24:
        meses.append(m)
        m = (m - timedelta(days=1)).replace(day=1)
    linhas = []
    for m in meses:
        fim = _fim(m, ctx.ref)
        s = somar(ctx.rec.filtrar(ind.fatos(m, fim)))
        mt = ind.metas(m)
        cel = []
        for p in TODOS:
            real = real_de(s.get(p, VAZIO), p)
            meta = (mt['cn'].get((ctx.rec.cn, p)) if ctx.rec.cn else
                    (lambda vs: sum(vs) if vs else None)([mt['loja'][(l, p)] for l in ctx.lojas_rec if (l, p) in mt['loja']]))
            at = real / meta if meta else None
            cel.append(C(f'{val(p, real, True)} · {pct(at)}', 'at-' + cor(at) if at is not None else 'mut',
                         titulo=f'Meta {val(p, meta)}'))
        linhas.append([C(mes_rotulo(m) + (' (em andamento)' if m == ctx.cal.inicio else ''), 'nome')] + cel)
    return [aviso('Histórico do painel', 'Cada mês com o real das vendas lançadas no portal × a meta da competência '
                  '(/gestao-metas/). O portal começou a registrar vendas em ' +
                  (prim.strftime('%d/%m/%Y') if prim else '—') + '; antes disso o histórico fica no Power BI.',
                  'fa-clock-rotate-left'),
            tabela('Real · % da meta, mês a mês', [('Mês', 'txt')] + [(ROTULO[p], 'num') for p in TODOS], linhas)]


def _chave_prod(f):
    p = f['pilar']
    if p == 'fixa':
        return None if not f['qtd'] else ('fixa_b2b' if f['b2b'] else 'fixa_b2c')
    if p == 'movel':
        return 'controle' if f['sub'] == 'Controle' else 'pos'
    if p in ('smartphone', 'eletronicos', 'essenciais', 'sva', 'seguros'):
        return p
    return None


def p_produtividade(ctx, visao):
    nivel = 'loja' if visao == 'loja' else 'cn'
    k = ctx.chave(nivel)
    cont = Counter()
    vendas_com = defaultdict(set)
    vendas_tot = defaultdict(set)
    for f in ctx.fs_mes:
        kk, ch = _chave_prod(f), k(f)
        if ch is None:
            continue
        vendas_tot[ch].add(f['venda'])
        if kk:
            cont[(ch, kk)] += f['qtd'] if kk.startswith('fixa') else f['n']
            vendas_com[(ch, kk)].add(f['venda'])
    du = ctx.cal.decorridos or 1
    rot = 'Consultor' if nivel == 'cn' else 'Loja'
    cols = [(rot, 'txt')] + [(r, 'num') for _k, r, _m in ind.META_PRODUTIVIDADE]
    meta_l = {'cels': [C('Meta', 'nome')] + [C(num(m, 2), 'num') for _k, _r, m in ind.META_PRODUTIVIDADE], 'cls': 'meta'}
    lin_p, lin_c = [meta_l], []
    for chave, nome, _sub in ctx.membros(nivel):
        if not vendas_tot.get(chave):
            continue
        hc = (ctx.mt['hc'].get(chave) or len({f['vend'] for f in ctx.fs_mes if f['loja'] == chave}) or 1) if nivel == 'loja' else 1
        cel = []
        for kk, _r, m in ind.META_PRODUTIVIDADE:
            v = cont[(chave, kk)] / du / hc
            cel.append(C(num(v, 2), 'num at-' + cor(v / m if m else None)))
        lin_p.append([C(nome, 'nome')] + cel)
        tot = len(vendas_tot[chave]) or 1
        lin_c.append([C(nome, 'nome')] + [C(pct(len(vendas_com[(chave, kk)]) / tot), 'num') for kk, _r, _m in ind.META_PRODUTIVIDADE])
    sub = (f'Vendas por dia útil ({du} DU até a data)' + (' e por CN da loja (HC da gestão de metas)' if nivel == 'loja' else ''))
    return [tabela('Produtividade', cols, lin_p, sub=sub),
            tabela('Conversão', cols, lin_c, sub='% das vendas (tickets) que levaram cada item — o portal não tem o '
                                                 'fluxo de atendimentos, então a base é o total de vendas.')]


# =============================================================================================
# RANKINGS & DESAFIOS
# =============================================================================================
def ranking_bsc(ctx, nivel, ating_de='ating_ate', res=None):
    res = res if res is not None else ctx.resumo(nivel)
    saida = []
    for r in res:
        com_fibra = (ctx.meta(nivel, r['chave'], 'fixa') or 0) > 0
        at = {p: r['c'][p][ating_de] for p in TODOS}
        if all(r['c'][p]['meta'] is None for p in TODOS) and not any(r['s'][p]['n'] for p in TODOS):
            continue
        pont, na_meta, eleg = ind.bsc(at, com_fibra)
        saida.append({**r, 'pont': pont, 'na_meta': na_meta, 'eleg': eleg, 'fibra': com_fibra, 'at': at})
    saida.sort(key=lambda x: -x['pont'])
    return saida


def _tabela_bsc(titulo, rk, col='PDV', classe=''):
    if classe == 'elegiveis':
        rk = [r for r in rk if r['eleg']]
    elif classe == 'nao':
        rk = [r for r in rk if not r['eleg']]
    linhas = [{'cels': [C(f'{i}º', 'pos'), C(r['nome'], 'nome', titulo=r['sub']), C(num(r['pont'], 1), 'num forte')]
               + [P(r['at'][p]) for p in TODOS]
               + [C(f"{'SIM' if r['eleg'] else 'NÃO'} · {r['na_meta']}/7", 'at-ok' if r['eleg'] else 'at-ruim')],
               'cls': 'top' if i <= 3 else ''} for i, r in enumerate(rk, 1)]
    return tabela(titulo, [('#', 'txt'), (col, 'txt'), ('Pontuação', 'num')] + [(ROTULO[p], 'num') for p in TODOS]
                  + [('Elegível', 'txt')], linhas,
                  sub='Pontuação = Σ peso do pilar × % da meta até a data (teto 150%). Elegível: 6 de 7 pilares na meta, '
                      'com Móvel obrigatório.')


def p_bsc(ctx, visao):
    visao = visao or 'cn'
    if visao == 'sniper':
        return [aviso('BSC Sniper', 'O portal ainda não tem o cadastro de Sniper; o ranking aparece quando houver.',
                      'fa-user-ninja')]
    nivel = {'cn': 'cn', 'loja': 'loja', 'coordenacao': 'coordenacao'}[visao]
    rk = ranking_bsc(ctx, nivel)
    classe = ctx.p.get('classe', '')
    b = [_cab_du(ctx)]
    if nivel == 'cn' and rk:
        b.append(podio('Pódio', [(r['nome'], r['sub'], num(r['pont'], 1) + ' pts', ctx.cn_info.get(r['chave'], {}).get('foto', ''))
                                 for r in rk[:3]]))
    b.append({'tipo': 'pesos', 'linhas': [{'rot': ROTULO[p], 'com': ind.PESOS_COM_FIBRA[p], 'sem': ind.PESOS_SEM_FIBRA[p]}
                                          for p in TODOS]})
    col = {'cn': 'Consultor', 'loja': 'PDV', 'coordenacao': 'Coordenação'}[nivel]
    if nivel == 'loja':
        b.append(_tabela_bsc('BSC PDV · com fibra', [r for r in rk if r['fibra']], col, classe))
        b.append(_tabela_bsc('BSC PDV · sem fibra', [r for r in rk if not r['fibra']], col, classe))
    else:
        b.append(_tabela_bsc(f'BSC {col}', rk, col, classe))
    return b


def p_desafios(ctx, visao):
    visao = visao or 'vale_saude'
    micro = 'vale_saude' if visao == 'vale_saude' else 'bl_b2b'
    nivel = {'cn': 'cn', 'loja': 'loja', 'coordenacao': 'coordenacao'}.get(ctx.ver or 'cn', 'cn')
    fs = [f for f in ctx.fs_mes if micro in f['micros']]
    k = ctx.chave(nivel)
    cont = Counter(k(f) for f in fs)
    L = lojas()
    linhas = []
    for chave, nome, sub in sorted(ctx.membros(nivel), key=lambda m: -cont.get(m[0], 0)):
        q = cont.get(chave, 0)
        if not q:
            continue
        if nivel == 'cn':
            info = ctx.cn_info.get(chave, {})
            linhas.append([C(nome, 'nome'), info.get('loja_nome', '—'), info.get('coord', '—'), C(num(q), 'num'),
                           C(f'C$ {num(q * 100)}', 'num forte')])
        elif nivel == 'loja':
            linhas.append([C(nome, 'nome'), L[chave]['coord'], C(num(q), 'num'), C(f'C$ {num(q * 100)}', 'num forte')])
        else:
            linhas.append([C(nome, 'nome'), C(num(q), 'num'), C(f'C$ {num(q * 100)}', 'num forte')])
    cols = {'cn': [('CN', 'txt'), ('Loja', 'txt'), ('Coordenador', 'txt')], 'loja': [('Loja', 'txt'), ('Coordenador', 'txt')],
            'coordenacao': [('Coordenação', 'txt')]}[nivel] + [('Qtd vendida', 'num'), ('Confianças recebidas', 'num')]
    tot = len(fs)
    regra = ('Cada Vale Saúde vendido vale C$ 100 (Confianças).' if micro == 'vale_saude' else
             'Cada Fibra B2B (banda larga para CNPJ) vendida vale C$ 100 (Confianças). Campanha desde 14/07/2026.')
    return [kpis([('Vendidos no mês', num(tot), mes_rotulo(ctx.ref)), ('Confianças distribuídas', f'C$ {num(tot * 100)}', regra)]),
            tabela('Desafio ' + ('Vale Saúde' if micro == 'vale_saude' else 'Fibra B2B'), cols, linhas,
                   vazio='Ninguém vendeu ainda neste mês.')]


def resumo_estrategico(ctx):
    c = ctx.total()
    bons = [f'{ROTULO[p]}: projeção {pct(c[p]["proj_pct"])} da meta' for p in TODOS if (c[p]['proj_pct'] or 0) >= 1]
    ruins = sorted([p for p in TODOS if c[p]['meta'] and (c[p]['proj_pct'] or 0) < 1], key=lambda p: c[p]['proj_pct'] or 0)
    atencao = [f'{ROTULO[p]}: projeção {pct(c[p]["proj_pct"])}; faltam {val(p, c[p]["falta"])} — '
               f'{val(p, c[p]["gap"])} por dia útil restante' for p in ruins]
    rec = []
    if ruins:
        pior = ruins[0]
        res = sorted((r for r in ctx.resumo('loja', [pior]) if r['c'][pior]['meta']),
                     key=lambda r: r['c'][pior]['ating_ate'] or 0)[:3]
        if res:
            rec.append(f'Foco em {ROTULO[pior]} nas lojas ' + ', '.join(f"{r['nome']} ({pct(r['c'][pior]['ating_ate'])})" for r in res) + '.')
    zer = [r['nome'] for r in ctx.resumo('loja') if not any(r['c'][p]['real_dia'] for p in TODOS)]
    if zer:
        rec.append(f'{len(zer)} loja(s) ainda sem venda em {ctx.ref:%d/%m}: ' + ', '.join(zer[:8]) + ('…' if len(zer) > 8 else '') + '.')
    return texto('Resumo estratégico', [('Manter o ritmo', bons or ['Nenhum pilar projetando a meta ainda.'], 'ok'),
                                        ('Pontos de atenção', atencao or ['Todos os pilares projetam a meta.'], 'atencao'),
                                        ('Recomendação', rec or ['Manter o acompanhamento diário.'], 'roxo')])


def p_matinal(ctx, _visao):
    rk = ranking_bsc(ctx, 'loja')
    return [_cab_du(ctx), _tabela_bsc('BSC das lojas', rk, 'PDV'), resumo_estrategico(ctx)]


# =============================================================================================
# OPERAÇÃO DIÁRIA
# =============================================================================================
def sequencia_zerada(dias_com_venda, ref, hoje, limite=60):
    """Dias seguidos sem venda até a data (domingo não conta; o dia em andamento só conta se já tiver venda)."""
    d = ref
    if ref == hoje and ref not in dias_com_venda:
        d = ref - timedelta(days=1)
    n = 0
    while n < limite:
        if d.weekday() == 6:
            d -= timedelta(days=1)
            continue
        if d in dias_com_venda:
            return n
        n += 1
        d -= timedelta(days=1)
    return n


def p_zerados(ctx, visao):
    visao = visao or 'dias'
    nivel = 'loja' if ctx.ver == 'loja' else 'cn'
    k = ctx.chave(nivel)
    fonte = ctx.fs_60 if visao == 'corridos' else ctx.fs_mes
    dias = defaultdict(set)
    for f in fonte:
        ch = k(f)
        if ch is None:
            continue
        dias[(ch, f['pilar'])].add(f['dia'])
        for m in f['micros']:
            dias[(ch, m)].add(f['dia'])
    dus = [d for d in ctx.cal.dus if d <= ctx.ref]
    colunas_p = TODOS
    colunas_m = [m for m, _r in MICROS]
    eleg = {}
    if nivel == 'cn':
        eleg = {r['chave']: r['eleg'] for r in ranking_bsc(ctx, 'cn')}

    def cel(ch, chave_p):
        ds = dias.get((ch, chave_p), set())
        if visao == 'dias':
            n = sum(1 for d in dus if d not in ds)
            return C('Sem vendas' if n == len(dus) else num(n), 'num ' + ('at-ruim' if n == len(dus) else ('at-ok' if n == 0 else 'at-atencao')))
        if visao == 'mes':
            return C('Vendeu', 'at-ok') if ds else C('Zerado', 'at-ruim')
        if visao == 'dia':
            return C('Vendeu', 'at-ok') if ctx.ref in ds else C('Sem vendas', 'at-ruim')
        n = sequencia_zerada(ds, ctx.ref, ctx.hoje)
        return C(f'{n}d' if n < 60 else '60d+', 'num ' + ('at-ok' if n == 0 else ('at-atencao' if n <= 2 else 'at-ruim')))
    rot = 'CN' if nivel == 'cn' else 'Loja'
    lin_p, lin_m = [], []
    for ch, nome, sub in ctx.membros(nivel):
        base = [C(nome, 'nome', titulo=sub)]
        lin_p.append(base + [cel(ch, p) for p in colunas_p]
                     + ([C('SIM' if eleg.get(ch) else 'NÃO', 'at-ok' if eleg.get(ch) else 'at-ruim')] if nivel == 'cn' else []))
        lin_m.append(base + [cel(ch, m) for m in colunas_m])
    desc = {'dias': f'Dias úteis sem venda no mês ({len(dus)} DU até {ctx.ref:%d/%m})', 'mes': 'Vendeu ou zerou no mês',
            'dia': f'Vendeu ou não em {ctx.ref:%d/%m}', 'corridos': 'Dias seguidos sem venda até a data (domingo não conta)'}[visao]
    return [tabela('Pilares', [(rot, 'txt')] + [(ROTULO[p], 'num') for p in colunas_p]
                   + ([('Elegível', 'txt')] if nivel == 'cn' else []), lin_p, sub=desc),
            tabela('Microindicadores', [(rot, 'txt')] + [(ROTULO_MICRO[m], 'num') for m in colunas_m], lin_m, sub=desc)]


def verificacoes(inicio, fim):
    """{venda_id: {status, revertida, antes, depois, correcoes, loja, vend}} das vendas do período."""
    def fazer():
        from .models import VerificacaoD1
        from django.utils import timezone
        from datetime import datetime, time
        tz = timezone.get_current_timezone()
        a = timezone.make_aware(datetime.combine(inicio, time.min), tz)
        b = timezone.make_aware(datetime.combine(fim + timedelta(days=1), time.min), tz)
        l_do_s = ind.loja_do_setor()
        saida = {}
        for v in VerificacaoD1.objects.filter(venda__data_venda__gte=a, venda__data_venda__lt=b).values(
                'venda_id', 'status', 'revertida', 'receita_antes', 'receita_depois', 'correcoes', 'venda__loja_id',
                'venda__vendedor_id', 'venda__data_venda'):
            saida[v['venda_id']] = {'status': 'CONTESTADA' if v['revertida'] else v['status'], 'revertida': v['revertida'],
                                    'antes': float(v['receita_antes'] or 0), 'depois': float(v['receita_depois'] or 0),
                                    'correcoes': v['correcoes'] or [], 'loja': l_do_s.get(v['venda__loja_id'], ''),
                                    'vend': v['venda__vendedor_id'], 'dia': timezone.localtime(v['venda__data_venda'], tz).date()}
        return saida
    return ind._guardado(f'verif:{inicio}:{fim}', fazer)


def p_conferencia(ctx, visao):
    visao = visao or 'servicos'
    if visao.startswith('consultar'):
        return _consulta_conferencia(ctx, 'produtos' if visao.endswith('produtos') else 'servicos')
    produtos = visao == 'produtos'
    lado = set(PRODUTOS + ['simcard', 'outros']) if produtos else set(SERVICOS)
    fs = [f for f in ctx.fs_mes if f['pilar'] in lado]
    vendas = {f['venda'] for f in fs}
    ver = {k: v for k, v in verificacoes(ctx.cal.inicio, ctx.ref).items() if k in vendas}
    L = lojas()
    if not produtos:
        prob = [v for v in ver.values() if v['status'] == 'DIVERGENTE']
        cai = sum(max(0, v['antes'] - v['depois']) for v in prob)
        ajuste = sum(v['depois'] - v['antes'] for v in prob)
        b = [kpis([('Vendas lançadas', num(len(vendas)), mes_rotulo(ctx.ref)),
                   ('Já conferidas', pct(len(ver) / len(vendas)) if vendas else '—', f'{len(ver)} vendas'),
                   ('Com problema', num(len(prob)), pct(len(prob) / len(ver)) + ' das conferidas' if ver else '', 'ruim' if prob else ''),
                   ('Receita que vai cair', brl(cai), 'correções que baixam a receita', 'ruim' if cai else ''),
                   ('Ajuste de receita', brl(ajuste), 'saldo das correções')])]
        por_loja = defaultdict(lambda: {'lanc': set(), 'conf': 0, 'prob': 0, 'var': 0.0, 'pil': Counter()})
        for f in fs:
            por_loja[f['loja']]['lanc'].add(f['venda'])
        pil_da_venda = defaultdict(set)
        for f in fs:
            pil_da_venda[f['venda']].add(f['pilar'])
        for vid, v in ver.items():
            x = por_loja[v['loja']]
            x['conf'] += 1
            if v['status'] == 'DIVERGENTE':
                x['prob'] += 1
                x['var'] += v['depois'] - v['antes']
                for p in pil_da_venda[vid]:
                    x['pil'][p] += 1
        linhas = []
        for loja, x in sorted(por_loja.items(), key=lambda i: i[1]['var']):
            lanc = len(x['lanc'])
            linhas.append([C(L.get(loja, {}).get('nome', loja or '—'), 'nome'), C(num(lanc), 'num'),
                           C(pct(x['conf'] / lanc) if lanc else '—', 'num'), C(num(x['prob']), 'num'),
                           C(pct(x['prob'] / x['conf']) if x['conf'] else '—', 'num heat-' + str(min(4, x['prob']))),
                           C(num(lanc - x['conf']), 'num')]
                          + [C(num(x['pil'][p]) if x['pil'][p] else '', 'num heat-' + str(min(4, x['pil'][p]))) for p in SERVICOS]
                          + [C(brl(x['var']), 'num ' + ('desce' if x['var'] < 0 else ''))])
        b.append(tabela('Lojas × problemas por pilar', [('Loja', 'txt'), ('Lançadas', 'num'), ('Conferidas', 'num'),
                                                        ('Com problema', 'num'), ('% problema', 'num'), ('Pendentes', 'num')]
                        + [(ROTULO[p], 'num') for p in SERVICOS] + [('Variação de receita', 'num')], linhas))
        por_vend = defaultdict(float)
        for v in prob:
            por_vend[v['vend']] += v['depois'] - v['antes']
        nomes = pessoas(list(por_vend))
        itens = sorted(((nomes.get(u, {}).get('nome', '—'), d) for u, d in por_vend.items()), key=lambda i: i[1])[:15]
        b.append(barras('Vendedores × variação de receita', itens, fmt=brl))
        return b
    # produtos
    tipos = Counter()
    por_loja_tipo = defaultdict(Counter)
    por_dia = Counter()
    corrigidas = nao_enc = 0
    impacto = 0.0
    for vid, v in ver.items():
        itens_p = [c for c in v['correcoes'] if str(c.get('item', '')).startswith('P')]
        if not itens_p:
            continue
        impacto += v['depois'] - v['antes']
        por_dia[v['dia']] += 1
        for c in itens_p:
            tipos[c.get('rotulo') or c.get('tipo')] += 1
            por_loja_tipo[v['loja']][c.get('rotulo') or c.get('tipo')] += 1
            if c.get('mudancas'):
                corrigidas += 1
            if c.get('tipo') == 'VENDA_INEXISTENTE':
                nao_enc += 1
    sem_serial = sum(1 for f in fs if f['pilar'] == 'smartphone' and not f['serial'])
    b = [kpis([('Apontamentos', num(sum(tipos.values())), f'{len(ver)} vendas conferidas'),
               ('Corrigidas na base', num(corrigidas), 'correção aplicada na venda'),
               ('Impacto na receita', brl(impacto), 'saldo', 'ruim' if impacto < 0 else ''),
               ('Não encontradas', num(nao_enc), 'venda inexistente'),
               ('Serial ausente', num(sem_serial), 'smartphone sem IMEI', 'atencao' if sem_serial else '')])]
    b.append(grade([barras('Apontamentos por tipo', list(tipos.most_common()), fmt=num),
                    barras('Apontamentos por loja', sorted(((L.get(l, {}).get('nome', l or '—'), sum(c.values()))
                                                            for l, c in por_loja_tipo.items()), key=lambda i: -i[1]), fmt=num)]))
    b.append(tabela('Apontamentos por dia', [('Dia', 'txt'), ('Vendas com apontamento', 'num')],
                    [[d.strftime('%d/%m'), C(num(n), 'num')] for d, n in sorted(por_dia.items())]))
    todos_tipos = [t for t, _n in tipos.most_common()]
    b.append(tabela('Mapa de calor · loja × tipo de erro', [('Loja', 'txt')] + [(t, 'num') for t in todos_tipos],
                    [[C(L.get(l, {}).get('nome', l or '—'), 'nome')] + [C(num(c[t]) if c[t] else '', 'num heat-' + str(min(4, c[t])))
                                                                        for t in todos_tipos]
                     for l, c in sorted(por_loja_tipo.items())], vazio='Nenhum apontamento em produtos no mês.'))
    return b


SITUACAO = {'PENDENTE': ('Pendente', 'mut'), 'CONFORME': ('Conforme', 'at-ok'), 'DIVERGENTE': ('Divergente', 'at-ruim'),
            'CONTESTADA': ('Contestada (desfeita)', 'at-atencao')}


def _consulta_conferencia(ctx, tipo):
    lado = set(PRODUTOS + ['simcard', 'outros']) if tipo == 'produtos' else set(SERVICOS)
    fs = [f for f in ctx.fs_mes if f['pilar'] in lado]
    ver = verificacoes(ctx.cal.inicio, ctx.ref)
    st = ctx.p.get('status', '')
    acao = ctx.p.get('acao', '')
    nvenda = ''.join(c for c in ctx.p.get('venda', '') if c.isdigit())
    L = lojas()
    nomes = pessoas({f['vend'] for f in fs})
    linhas = []
    for f in fs:
        v = ver.get(f['venda'], {})
        status = v.get('status', 'PENDENTE')
        cs = [c for c in v.get('correcoes', []) if c.get('item') in (f['item'], 'V')]
        if st and status != st:
            continue
        if acao and not any(c.get('tipo') == acao for c in cs):
            continue
        if nvenda and str(f['venda']) != nvenda:
            continue
        if ctx.pilar and f['pilar'] != ctx.pilar:
            continue
        rot, cls = SITUACAO.get(status, (status, ''))
        linhas.append([C(f'#{f["venda"]}', 'num'), f['dia'].strftime('%d/%m'), L.get(f['loja'], {}).get('nome', '—'),
                       nomes.get(f['vend'], {}).get('nome', '—'), C(f['nome'] or '', 'nome'), ROTULO.get(f['pilar'], f['pilar']),
                       C(brl(f['valor'], 2), 'num'), C(rot, cls), ', '.join(c.get('rotulo', '') for c in cs) or '—',
                       ', '.join(c.get('acao', '') for c in cs) or '—',
                       C(brl(v['depois'], 2) if status == 'DIVERGENTE' else '—', 'num')])
    total = len(linhas)
    return [_filtros_conferencia(), tabela(f'Consultar vendas de {tipo} · {total} item(ns)',
                                           [('Nº venda', 'num'), ('Data', 'txt'), ('Loja', 'txt'), ('Vendedor', 'txt'),
                                            ('Serviço' if tipo == 'servicos' else 'Produto', 'txt'), ('Pilar', 'txt'),
                                            ('Receita', 'num'), ('Situação', 'txt'), ('Motivo', 'txt'), ('Ação', 'txt'),
                                            ('Receita correta (venda)', 'num')], linhas[:500],
                                           sub='Mostrando os 500 primeiros.' if total > 500 else '')]


def _filtros_conferencia():
    from .d1 import CORRECOES
    return {'tipo': 'filtros_extra', 'campos': [
        {'nome': 'venda', 'rot': 'Nº venda', 'tipo': 'texto'},
        {'nome': 'status', 'rot': 'Status', 'tipo': 'select',
         'opcoes': [('', 'Todos')] + [(k, v[0]) for k, v in SITUACAO.items()]},
        {'nome': 'acao', 'rot': 'Ação necessária', 'tipo': 'select',
         'opcoes': [('', 'Todas')] + [(k, v[4]) for k, v in CORRECOES.items()]}]}


def p_consultar(ctx, visao):
    tipo = 'produtos' if visao == 'produtos' else 'servicos'
    lado = set(PRODUTOS + ['simcard', 'outros']) if tipo == 'produtos' else set(SERVICOS)
    try:
        dia = ctx.p.get('dia') and __import__('datetime').date.fromisoformat(ctx.p.get('dia'))
    except ValueError:
        dia = None
    nvenda = ''.join(c for c in ctx.p.get('venda', '') if c.isdigit())
    plano = ind.norm(ctx.p.get('plano', ''))
    L = lojas()
    fs = [f for f in ctx.fs_mes if f['pilar'] in lado and (not ctx.pilar or f['pilar'] == ctx.pilar)
          and (not dia or f['dia'] == dia) and (not nvenda or str(f['venda']) == nvenda)
          and (not plano or plano in ind.norm(f['nome']))]
    nomes = pessoas({f['vend'] for f in fs})
    linhas = []
    for f in fs:
        rot, cls = SITUACAO.get(f['d1'], (f['d1'], ''))
        base = [L.get(f['loja'], {}).get('nome', '—'), nomes.get(f['vend'], {}).get('nome', '—'), C(f'#{f["venda"]}', 'num')]
        if tipo == 'servicos':
            linhas.append(base + [C(f['nome'] or '', 'nome'), f['dia'].strftime('%d/%m/%Y'), ROTULO.get(f['pilar'], f['pilar']),
                                  C(rot, cls), C(brl(f['valor'], 2), 'num')])
        else:
            linhas.append(base + [C(f['nome'] or '', 'nome'), f['dia'].strftime('%d/%m/%Y'), ROTULO.get(f['pilar'], f['pilar']),
                                  C(brl(f['valor'], 2), 'num'), f['pagamento'] or '—', f['serial'] or '—'])
    tot = sum(f['valor'] for f in fs)
    if tipo == 'servicos':
        cols = [('Filial', 'txt'), ('Vendedor', 'txt'), ('Nº venda', 'num'), ('Plano', 'txt'), ('Data', 'txt'),
                ('Pilar', 'txt'), ('Status D-1', 'txt'), ('Valor', 'num')]
        total = [C('Total', 'nome'), '', C(num(len({f['venda'] for f in fs})) + ' vendas', 'num'), '', '', '', '',
                 C(brl(tot, 2), 'num forte')]
    else:
        cols = [('Filial', 'txt'), ('Vendedor', 'txt'), ('Nº venda', 'num'), ('Modelo comercial', 'txt'), ('Data venda', 'txt'),
                ('Pilar', 'txt'), ('Valor venda', 'num'), ('Pagamento', 'txt'), ('Serial', 'txt')]
        total = [C('Total', 'nome'), '', C(num(len({f['venda'] for f in fs})) + ' vendas', 'num'), '', '', '',
                 C(brl(tot, 2), 'num forte'), '', '']
    extra = {'tipo': 'filtros_extra', 'campos': [{'nome': 'venda', 'rot': 'Nº venda', 'tipo': 'texto'},
                                                 {'nome': 'dia', 'rot': 'Data', 'tipo': 'data'},
                                                 {'nome': 'plano', 'rot': 'Plano' if tipo == 'servicos' else 'Modelo',
                                                  'tipo': 'texto'}]}
    return [extra, tabela(f'Consulta de vendas · {"serviços" if tipo == "servicos" else "produtos"} · {len(linhas)} item(ns)',
                          cols, linhas[:500], total=total, sub='Mostrando os 500 primeiros.' if len(linhas) > 500 else '')]


def p_oportunidade(_ctx, _visao):
    return [aviso('Oportunidade', 'O portal ainda não recebe a base de oportunidades (clientes elegíveis a upgrade, '
                  'fibra e aparelho). Quando a base existir, esta página lista as oportunidades por loja e CN.', 'fa-bullseye')]


def p_attach(ctx, visao):
    visao = visao or 'loja'
    por_venda = defaultdict(list)
    for f in ctx.fs_mes:
        por_venda[f['venda']].append(f)
    if visao == 'aparelho':
        def chave(itens):
            return [f['nome'] for f in itens if f['pilar'] == 'smartphone']
    elif visao == 'geral':
        def chave(itens):
            return [ctx.rec.rotulo()]
    elif visao == 'cn':
        def chave(itens):
            return [ctx.cn_info.get(itens[0]['vend'], {}).get('nome', '—')]
    else:
        L = lojas()

        def chave(itens):
            return [L.get(itens[0]['loja'], {}).get('nome', '—')]
    agg = defaultdict(lambda: Counter())
    for itens in por_venda.values():
        smart = sum(f['n'] for f in itens if f['pilar'] == 'smartphone')
        if not smart:
            continue
        for k in set(chave(itens)):
            a = agg[k]
            a['smart'] += smart
            a['vendas'] += 1
            if any(f['pilar'] in ('essenciais', 'eletronicos') for f in itens):
                a['attach'] += 1
            for f in itens:
                if f['pilar'] == 'essenciais':
                    a[f['sub']] += f['n']
                elif f['pilar'] == 'eletronicos':
                    a['Eletrônicos'] += f['n']
                elif f['pilar'] == 'seguros' and f['sub'] == 'Celular':
                    a['Seguro'] += 1
    colunas = ['Capa', 'Alça', 'Película', 'Carregadores', 'Outros', 'Eletrônicos', 'Seguro']
    linhas = []
    for k, a in sorted(agg.items(), key=lambda i: -i[1]['smart']):
        at = a['attach'] / a['vendas'] if a['vendas'] else None
        linhas.append([C(k, 'nome'), C(num(a['smart']), 'num'), C(pct(at), 'num at-' + cor((at or 0) / .6))]
                      + [C(num(a[c]) if a[c] else '', 'num') for c in colunas])
    rot = {'loja': 'Loja', 'cn': 'CN', 'geral': 'Recorte', 'aparelho': 'Aparelho'}[visao]
    return [tabela(f'Attach por {rot.lower()}', [(rot, 'txt'), ('Smartphones', 'num'), ('Attach %', 'num')]
                   + [(c, 'num') for c in colunas], linhas,
                   sub='Attach = % das vendas com smartphone que levaram essencial ou eletrônico junto (meta de referência 60%).',
                   vazio='Nenhum smartphone vendido no mês com estes filtros.')]


# =============================================================================================
# DETALHAMENTO
# =============================================================================================
def _linha_det(nome, p, c, cls=''):
    return {'cels': [C(nome, 'nome'), C(val(p, c['real_dia']), 'num'), C(val(p, c['meta_du']), 'num'), P(c['ating_dia']),
                     C(val(p, c['real']), 'num'), C(val(p, c['meta_ate']), 'num'), P(c['ating_ate']),
                     C(val(p, c['falta_ate']), 'num'), C(val(p, c['proj']), 'num'), C(val(p, c['meta']), 'num'),
                     P(c['ating_mes']), C(val(p, c['falta']), 'num')], 'cls': cls}


COLS_DET = [('', 'txt'), ('Real do dia', 'num'), ('Meta do dia', 'num'), ('Ating. dia', 'num'), ('Real até a data', 'num'),
            ('Meta até a data', 'num'), ('% Ating. até a data', 'num'), ('Faltam até a data', 'num'), ('Projeção', 'num'),
            ('Meta mês', 'num'), ('% Ating. mês', 'num'), ('Faltam meta mês', 'num')]


def p_detalhado(ctx, visao):
    visao = visao or 'loja'
    if visao == 'servico':
        return _detalhado_servico(ctx)
    if visao == 'cn':
        return [_cab_du(ctx)] + detalhado_por_cn(ctx)
    pilares = [ctx.pilar] if ctx.pilar in TODOS else TODOS
    L = lojas()
    res = {r['chave']: r for r in ctx.resumo('loja', pilares)}
    resc = {r['chave']: r for r in ctx.resumo('coordenacao', pilares)}
    blocos = [_cab_du(ctx)]
    for p in pilares:
        linhas = []
        for coord in sorted(resc):
            linhas.append(_linha_det(coord, p, resc[coord]['c'][p], 'grupo'))
            for k in sorted((k for k in res if L[k]['coord'] == coord), key=lambda k: L[k]['nome']):
                if res[k]['c'][p]['meta'] is None and not res[k]['c'][p]['real']:
                    continue
                linhas.append(_linha_det('   ' + L[k]['nome'], p, res[k]['c'][p], 'filho'))
        t = ctx.total([p])[p]
        cols = [(f'Coordenação / loja', 'txt')] + COLS_DET[1:]
        tb = tabela(f'{ROTULO[p]} por loja', cols, [], larga=True)
        tb['linhas'] = linhas
        tb['total'] = _linha_det('Total', p, t, 'total')
        blocos.append(tb)
    return blocos


def detalhado_por_cn(ctx):
    """Cada CN do recorte: o % de todos os pilares numa tabela e, pilar a pilar, dia, até a data, projeção e mês.

    Usado no Painel Diário (Detalhado · Por CN) e em /vendas/resultado/ (14/12/2026). Clicar no CN abre só ele.
    """
    pilares = [ctx.pilar] if ctx.pilar in TODOS else TODOS
    L, no_recorte = lojas(), set(ctx.lojas_rec)
    cns = [r for r in ctx.resumo('cn', pilares)
           if any(r['s'][p]['n'] or r['c'][p]['meta'] is not None for p in pilares)]
    por_loja = defaultdict(list)
    for r in cns:
        loja = ctx.cn_info[r['chave']]['loja']
        por_loja[loja if loja in no_recorte else ''].append(r)
    ordem = sorted((k for k in por_loja if k), key=lambda k: L[k]['nome']) + ([''] if '' in por_loja else [])
    das_lojas = {r['chave']: r for r in ctx.resumo('loja', pilares)} if not ctx.rec.cn else {}
    total = ctx.total(pilares)

    def abre(r):
        return {**{k: v for k, v in ctx.p.items() if k != 'cn'}, 'cn': r['chave']}

    blocos = []
    if len(pilares) > 1:
        linhas = []
        for k in ordem:
            if len(ordem) > 1:
                cels = [P(das_lojas[k]['c'][p]['ating_ate']) if k in das_lojas else C('') for p in pilares]
                linhas.append({'cels': [C(L[k]['nome'] if k else 'DE OUTRA LOJA', 'nome')] + cels, 'cls': 'grupo'})
            for r in por_loja[k]:
                linhas.append({'cels': [C(r['nome'], 'nome')] + [P(r['c'][p]['ating_ate']) for p in pilares],
                               'cls': 'filho' if len(ordem) > 1 else '', 'q': abre(r)})
        tb = tabela('Todos os pilares por CN', [('Loja / CN' if len(ordem) > 1 else 'CN', 'txt')]
                    + [(ROTULO[p], 'num') for p in pilares], [], id='quadro-cn',
                    total=[C('Total', 'nome')] + [P(total[p]['ating_ate']) for p in pilares],
                    sub='Quanto cada CN já fez da meta até a data (meta do mês ÷ dias úteis × dias que já passaram). '
                        'Clique no nome para abrir só ele.')
        tb['linhas'] = linhas
        blocos.append(tb)
    for p in pilares:
        linhas = []
        for k in ordem:
            deste = [r for r in por_loja[k] if r['s'][p]['n'] or r['c'][p]['meta'] is not None]
            if not deste:
                continue
            if len(ordem) > 1:
                linhas.append(_linha_det(L[k]['nome'], p, das_lojas[k]['c'][p], 'grupo') if k in das_lojas
                              else {'cels': [C('DE OUTRA LOJA', 'nome')] + [C('')] * (len(COLS_DET) - 1), 'cls': 'grupo'})
            for r in sorted(deste, key=lambda r: -(r['c'][p]['ating_ate'] if r['c'][p]['ating_ate'] is not None else -1)):
                linhas.append({**_linha_det(r['nome'], p, r['c'][p], 'filho' if len(ordem) > 1 else ''), 'q': abre(r)})
        tb = tabela(f'{ROTULO[p]} por CN', [('Loja / CN' if len(ordem) > 1 else 'CN', 'txt')] + COLS_DET[1:], [], larga=True,
                    vazio='Ninguém com meta ou venda deste pilar no mês.')
        tb['linhas'] = linhas
        if linhas:
            tb['total'] = _linha_det('Total', p, total[p], 'total')
        blocos.append(tb)
    return blocos


def _detalhado_servico(ctx):
    mes = somar(ctx.fs_mes, lambda f: (f['pilar'], f['sub'], f['serv'] if f['serv'] != 'Produto' else ''))
    dia = somar(ctx.fs_dia, lambda f: (f['pilar'], f['sub'], f['serv'] if f['serv'] != 'Produto' else ''))
    tot = ctx.total()
    linhas = []
    for p in TODOS + ['simcard']:
        if p in tot:
            c = tot[p]
            sp_mes = somar([f for f in ctx.fs_mes if f['pilar'] == p]).get(p, VAZIO)
            sp_dia = somar([f for f in ctx.fs_dia if f['pilar'] == p]).get(p, VAZIO)
            linhas.append({'cels': [C(ROTULO[p], 'nome'), C(brl(sp_dia['valor']), 'num'), C(num(sp_dia['n']), 'num'),
                                    C(val(p, c['meta_du']), 'num'), P(c['ating_dia']), C(brl(sp_mes['valor']), 'num'),
                                    C(num(sp_mes['n']), 'num'), C(val(p, c['meta_ate']), 'num'), P(c['ating_ate']),
                                    C(val(p, c['falta_ate']), 'num')], 'cls': 'grupo'})
        else:
            sp = somar([f for f in ctx.fs_mes if f['pilar'] == p]).get(p)
            if not sp:
                continue
            linhas.append({'cels': [C(ROTULO[p], 'nome'), '', '', '', '', C(brl(sp['valor']), 'num'), C(num(sp['n']), 'num'),
                                    '', '', ''], 'cls': 'grupo'})
        subs = sorted({(k[1], k[2]) for k in mes if k[0] == p})
        for sub, serv in subs:
            sm, sd = mes[(p, sub, serv)], dia.get((p, sub, serv), VAZIO)
            nome = f'   {sub}' + (f' · {serv}' if serv else '')
            linhas.append({'cels': [C(nome, 'nome'), C(brl(sd['valor']), 'num'), C(num(sd['n']), 'num'), '', '',
                                    C(brl(sm['valor']), 'num'), C(num(sm['n']), 'num'), '', '', ''], 'cls': 'filho'})
    return [_cab_du(ctx), tabela('Receita por serviço',
                                 [('Pilar · subpilar · serviço', 'txt'), ('Real do dia', 'num'), ('Volume dia', 'num'),
                                  ('Meta do dia', 'num'), ('Ating. dia', 'num'), ('Real até a data', 'num'),
                                  ('Volume', 'num'), ('Meta até a data', 'num'), ('Ating.', 'num'), ('Faltam', 'num')],
                                 linhas, larga=True)]


def p_detalhado_fixas(ctx, visao):
    nivel = 'cn' if visao == 'cn' else 'loja'
    k = ctx.chave(nivel)
    fx = [f for f in ctx.fs_mes if f['pilar'] == 'fixa']
    agg = defaultdict(Counter)
    rec = defaultdict(float)
    for f in fx:
        ch = k(f)
        agg[ch][f['sub']] += 1
        if f['qtd']:
            agg[ch]['altas'] += 1
            if f['b2b']:
                agg[ch]['B2B'] += 1
            rec[ch] += f['valor']
    subs = ['Alta BL', 'Portabilidade', 'Alta TV', 'Alta Fixo', 'Upgrade', 'B2B']
    linhas = []
    for ch, nome, sub in ctx.membros(nivel):
        meta = ctx.meta(nivel, ch, 'fixa')
        a = agg.get(ch, Counter())
        if not a and not meta:
            continue
        at = a['altas'] / meta if meta else None
        linhas.append([C(nome, 'nome', titulo=sub)] + [C(num(a[s]) if a[s] else '', 'num') for s in subs]
                      + [C(num(a['altas']), 'num forte'), C(num(meta) if meta else '—', 'num'), P(at),
                         C(brl(rec[ch]), 'num'), C(brl(rec[ch] / a['altas'], 2) if a['altas'] else '—', 'num')])
    t = Counter(f['sub'] for f in fx)
    altas = sum(1 for f in fx if f['qtd'])
    meta_t = ctx.rec.meta(ctx.mt, 'fixa')
    total = [C('Total', 'nome')] + [C(num(t[s] if s != 'B2B' else sum(1 for f in fx if f['qtd'] and f['b2b'])), 'num') for s in subs] \
        + [C(num(altas), 'num forte'), C(num(meta_t) if meta_t else '—', 'num'), P(altas / meta_t if meta_t else None),
           C(brl(sum(f['valor'] for f in fx if f['qtd'])), 'num'), '']
    return [_cab_du(ctx), tabela('Detalhado Fixas', [('CN' if nivel == 'cn' else 'Loja', 'txt')] + [(s, 'num') for s in subs]
                                 + [('Total altas', 'num'), ('Meta', 'num'), ('% meta', 'num'), ('Receita', 'num'),
                                    ('Ticket médio', 'num')], linhas, total=total,
                                 sub='Upgrade = troca de plano da fibra (não soma na meta). B2B = cliente com CNPJ.')]


def p_novatos(ctx, _visao):
    p = ctx.pilar if ctx.pilar in TODOS else 'movel'
    limite = ctx.ref - timedelta(days=90)
    sem7 = (ctx.ref - timedelta(days=6), ctx.ref)
    sem_ant = (ctx.ref - timedelta(days=13), ctx.ref - timedelta(days=7))
    novos = [u for u in ctx.cn_ids if (ctx.cn_info[u].get('admissao') or limite - timedelta(days=1)) >= limite]
    res = {r['chave']: r for r in ctx.resumo('cn', [p])}
    ant = somar(ctx.fs_ant, lambda f: (f['vend'], f['pilar']))
    s60 = defaultdict(lambda: [0.0, 0.0])
    for f in ctx.fs_60:
        if f['pilar'] != p:
            continue
        v = f['qtd'] if p in EM_QTD else f['valor']
        if sem7[0] <= f['dia'] <= sem7[1]:
            s60[f['vend']][0] += v
        elif sem_ant[0] <= f['dia'] <= sem_ant[1]:
            s60[f['vend']][1] += v
    linhas = []
    for u in sorted(novos, key=lambda u: ctx.cn_info[u]['nome']):
        info = ctx.cn_info[u]
        c = res.get(u, {}).get('c', {}).get(p) or conta(0, 0, ctx.meta('cn', u, p), ctx.cal)
        dias = (ctx.ref - info['admissao']).days if info.get('admissao') else None
        a7, b7 = s60[u]
        real_ant = real_de(ant.get((u, p), VAZIO), p)
        meta_pct = (c['meta'] / ctx.rec.meta(ctx.mt, p)) if c['meta'] and ctx.rec.meta(ctx.mt, p) else None
        linhas.append([C(info['nome'], 'nome'), info['loja_nome'], C(pct(meta_pct, 1), 'num'),
                       C(f'{dias} dias' if dias is not None else '—', 'num'), C(val(p, c['meta']), 'num'),
                       C(val(p, c['real']), 'num'), C(val(p, c['proj']), 'num'), P(c['proj_pct']), P(c['ating_mes']),
                       V((a7 / b7 - 1) if b7 else None), V((c['real'] / real_ant - 1) if real_ant else None)])
    return [aviso('Visão Novatos', f'CNs com até 90 dias de casa (admissão desde {limite:%d/%m/%Y}), no pilar {ROTULO[p]}. '
                  'Troque o pilar no filtro.', 'fa-seedling'),
            tabela(f'Novatos · {ROTULO[p]}', [('Nome', 'txt'), ('Loja', 'txt'), ('Meta %', 'num'), ('Tempo de casa', 'num'),
                                              ('Meta mês', 'num'), ('Real até a data', 'num'), ('Projeção', 'num'),
                                              ('Projeção real', 'num'), ('Atingimento mês', 'num'),
                                              ('Semana × semana', 'num'), ('Mês × mês', 'num')], linhas,
                   vazio='Nenhum CN com até 90 dias de casa neste recorte.')]


def p_operacoes(ctx, visao):
    visao = visao or 'rfm'
    if visao == 'crm':
        return [aviso('Performance CRM', 'O portal não marca a origem CRM na venda. Quando a venda passar a guardar a '
                      'origem (campanha/CRM), esta visão mostra serviços e produtos vindos do CRM.', 'fa-address-book')]
    if visao == 'vi':
        return [aviso('Performance VI', 'As vendas de parceiros (IND-xxx) não são lançadas no portal; não há fonte para '
                      'esta visão.', 'fa-handshake')]
    fs = ctx.rec.filtrar(ind.fatos(ctx.ref - timedelta(days=180), ctx.ref))
    cli = defaultdict(lambda: {'ult': None, 'vendas': set(), 'valor': 0.0, 'loja': ''})
    for f in fs:
        if not f['cli']:
            continue
        c = cli[f['cli']]
        c['ult'] = max(c['ult'] or f['dia'], f['dia'])
        c['vendas'].add(f['venda'])
        c['valor'] += f['valor']
        c['loja'] = f['loja']

    def segmento(c):
        r = (ctx.ref - c['ult']).days
        fq = len(c['vendas'])
        if r <= 30 and fq >= 2:
            return 'Campeões'
        if fq >= 2 and r <= 60:
            return 'Fiéis'
        if fq >= 2:
            return 'Em risco'
        if r <= 30:
            return 'Novos'
        if r <= 60:
            return 'Potenciais'
        return 'Hibernando'
    segs = ['Campeões', 'Fiéis', 'Novos', 'Potenciais', 'Em risco', 'Hibernando']
    L = lojas()
    agg = defaultdict(Counter)
    val_seg = Counter()
    for c in cli.values():
        s = segmento(c)
        agg[c['loja']][s] += 1
        agg['__tot'][s] += 1
        val_seg[s] += c['valor']
    linhas = [[C(L.get(l, {}).get('nome', '—'), 'nome')] + [C(num(a[s]) if a[s] else '', 'num') for s in segs]
              + [C(num(sum(a.values())), 'num forte')] for l, a in sorted(agg.items()) if l != '__tot']
    t = agg['__tot']
    return [kpis([(s, num(t[s]), brlc(val_seg[s])) for s in segs]),
            tabela('RFM dos clientes por loja (últimos 180 dias)', [('Loja', 'txt')] + [(s, 'num') for s in segs]
                   + [('Clientes', 'num')], linhas,
                   total=[C('Total', 'nome')] + [C(num(t[s]), 'num') for s in segs] + [C(num(sum(t.values())), 'num forte')],
                   sub='Recência (dias desde a última compra), frequência (nº de vendas) e valor. Só contagens: nenhum '
                       'dado de cliente aparece.')]


PAGINA_FN = {
    'home': p_home, 'resultados': p_resultados, 'evolutivo': p_evolutivo, 'historico': p_historico,
    'produtividade': p_produtividade, 'bsc': p_bsc, 'desafios': p_desafios, 'matinal': p_matinal, 'zerados': p_zerados,
    'conferencia': p_conferencia, 'consultar': p_consultar, 'oportunidade': p_oportunidade, 'attach': p_attach,
    'detalhado': p_detalhado, 'detalhado-fixas': p_detalhado_fixas, 'novatos': p_novatos, 'operacoes': p_operacoes,
}
# Filtros que cada página mostra (além da data).
FILTROS = {
    'home': ['coord', 'loja', 'cn'], 'resultados': ['coord', 'loja', 'cn'], 'evolutivo': ['coord', 'loja', 'cn', 'pilar', 'periodo'],
    'historico': ['coord', 'loja', 'cn'], 'produtividade': ['coord', 'loja'], 'bsc': ['coord', 'loja', 'classe'],
    'desafios': ['coord', 'loja'], 'matinal': ['coord'], 'zerados': ['coord', 'loja'], 'conferencia': ['coord', 'loja', 'cn', 'pilar'],
    'consultar': ['coord', 'loja', 'cn', 'pilar'], 'oportunidade': [], 'attach': ['coord', 'loja', 'cn'],
    'detalhado': ['coord', 'loja', 'cn', 'pilar'], 'detalhado-fixas': ['coord', 'loja'], 'novatos': ['coord', 'loja', 'pilar'],
    'operacoes': ['coord', 'loja'],
}
