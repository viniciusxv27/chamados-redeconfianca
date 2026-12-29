"""Páginas do Painel Diário (/vendas/painel/) — o espelho do Power BI "Painel Diário – Acompanhamento Gerencial", em D0.

Cada página é uma função ``(ctx, visao) -> [blocos]``. As contas estão em ``indicadores``; o desenho em
``painel_ui`` e no template ``vendas/painel/_blocos.html``. O que o portal não tem (rota do Sniper)
aparece com o aviso de que não há fonte, no lugar de número inventado.
"""
import re
from collections import Counter, defaultdict
from datetime import timedelta
from functools import cached_property

from django.db.models import Min

from . import indicadores as ind
from .indicadores import (EM_QTD, ICONE, MICROS, MICROS_ELEGIVEL, PILARES, PRODUTOS, ROTULO, ROTULO_MICRO, SERVICOS, VAZIO,
                          Calendario, Periodo, conta, cor, lojas, mes_rotulo, pessoas, real_de, somar)
from .painel_ui import (C, C2, P, V, aviso, barras, brl, documento, grade, iniciais, kpis, num, pct, podio, secao,
                        so_colunas, svg_linhas, tabela, texto, trofeu, val, var)

TODOS = [p for p, _ in PILARES]


def e_aparelho(f):
    """Smartphone de verdade: desde 18/12/2026 o SIM Card soma no pilar Smartphones, mas não é aparelho (attach etc.)."""
    return f['pilar'] == 'smartphone' and f['sub'] != 'SIM Card'

SECOES = [
    ('PERFORMANCE', [('resultados', 'Resultados', 'fa-chart-pie'), ('evolutivo', 'Evolutivo', 'fa-chart-line'),
                     ('historico', 'Histórico Painel', 'fa-clock-rotate-left'),
                     ('produtividade', 'Produtividade', 'fa-gauge-high')]),
    # 22/12/2026: a página "Desafios" saiu; o desafio do Vale Saúde continua no fim da Matinal.
    ('RANKINGS', [('bsc', 'BSC', 'fa-trophy'), ('matinal', 'Matinal', 'fa-mug-hot')]),
    ('OPERAÇÃO DIÁRIA', [('zerados', 'Zerados', 'fa-circle-exclamation'), ('conferencia', 'Conferência D-1', 'fa-list-check'),
                         ('consultar', 'Consultar Vendas', 'fa-magnifying-glass'), ('attach', 'Attach', 'fa-paperclip')]),
    ('DETALHAMENTO', [('detalhado', 'Detalhado', 'fa-table'), ('detalhado-fixas', 'Detalhado Fixas', 'fa-wifi'),
                      ('novatos', 'Visão Novatos', 'fa-seedling'), ('operacoes', 'Operações', 'fa-gears')]),
]
DESCRICAO = {
    'resultados': 'Meta, real e projeção por pilar; por CN, PDV/coordenação, Sniper e fechamento.',
    'evolutivo': 'Receita e volume mês a mês, com a tendência.',
    'historico': 'Cada mês fechado: real × meta por pilar.',
    'produtividade': 'Vendas por dia útil e conversão, por CN e por loja.',
    'bsc': 'Pontuação ponderada por pilar e elegibilidade (7 de 7; 6 de 6 nas lojas do interior, sem Fixa).',
    'matinal': 'O roteiro da reunião: BSC, pilares, equipe, zerados, produtividade e desafio. Filtre a loja para ver os CNs dela.',
    'zerados': 'Quem está sem venda: no mês, no dia anterior (D-1) e há quantos dias.',
    'conferencia': 'Auditoria D-1: o que foi conferido, o problema e o impacto.',
    'consultar': 'Consulta venda a venda de serviços e produtos.',
    'attach': 'De cada 100 clientes que levaram smartphone, quantos levaram acessório ou eletrônico junto no mesmo dia.',
    'detalhado': 'Dia, até a data e mês. Clique no + da loja para abrir os CNs dela.',
    'detalhado-fixas': 'Altas de fibra por tipo, B2B, receita, ticket e canceladas.',
    'novatos': 'Quem entrou nos 120 dias antes do início do mês: meta, real e evolução.',
    'operacoes': 'CRM, VI (parceiros) e RFM dos clientes.',
}
VISOES = {
    'resultados': [('cn', 'Por CN'), ('coordenacao', 'PDV / Coordenação'), ('sniper', 'Por Sniper'),
                   ('fechamento', 'Fechamento')],
    'evolutivo': [('servicos', 'Serviços'), ('produtos', 'Produtos')],
    'produtividade': [('cn', 'Por CN'), ('loja', 'Por loja')],
    'bsc': [('cn', 'BSC CN'), ('loja', 'BSC PDV'), ('coordenacao', 'BSC Coordenador'), ('sniper', 'BSC Sniper')],
    'zerados': [('dias', 'Total mês (dias)'), ('mes', 'Mês'), ('dia', 'D-1'), ('corridos', 'Corridos')],
    'conferencia': [('servicos', 'Serviços · Análises'), ('produtos', 'Produtos · Análises'),
                    ('consultar-servicos', 'Consultar serviços'), ('consultar-produtos', 'Consultar produtos')],
    'consultar': [('servicos', 'Serviços'), ('produtos', 'Produtos')],
    'attach': [('loja', 'Loja'), ('cn', 'CN'), ('geral', 'Geral'), ('aparelho', 'Aparelho')],
    'detalhado': [('loja', 'Por loja e CN'), ('servico', 'Por serviço')],
    'detalhado-fixas': [('loja', 'Por loja'), ('cn', 'Por CN')],
    'operacoes': [('crm', 'CRM'), ('vi', 'VI'), ('rfm', 'RFM')],
}
# Sub-filtro "ver por" de algumas visões.
O_QUE = [('ate', '% da meta até a data'), ('proj', 'Projeção do mês (R$ e %)')]
VER = {'cn': O_QUE, 'coordenacao': O_QUE,
       'fechamento': [('cn', 'CN'), ('loja', 'Loja'), ('coordenacao', 'Coordenador')],
       'zerados': [('cn', 'CN'), ('loja', 'Loja')]}
PAGINAS = {slug: (rot, ic) for _s, ps in SECOES for slug, rot, ic in ps}


class Ctx:
    """Tudo o que uma página precisa: data, recorte, filtros e os fatos já filtrados (calculados uma vez)."""

    def __init__(self, ref, rec, pilar='', ver='', params=None, hoje=None, de=None, quem=None):
        # ``de``: o começo do filtro "De – até" (``ref`` é o fim); sem ele, é o mês até a data, como sempre foi.
        self.de = de
        self.ref, self.rec, self.pilar, self.ver = ref, rec, pilar, ver
        self.p = params or {}
        self.cal = Periodo(ref, de) if de else Calendario(ref)
        self.hoje = hoje or ref
        self.quem = quem   # quem está olhando: a comissão da Matinal só mostra o que o simulador mostra para a pessoa
        self.limite = 5000 if self.p.get('formato') == 'pdf' else 500   # linhas das consultas venda a venda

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
        return self.rec.filtrar(ind.fatos(self.ant_inicio, self.ant))

    @cached_property
    def somas_ant(self):
        return somar(self.fs_ant)

    @property
    def ant_inicio(self):
        return ind._um_mes_antes(self.de) if self.de else self.ant.replace(day=1)

    @property
    def quando(self):
        """"dez/26", ou "05/12 a 10/12" no filtro de período."""
        return f'{self.de:%d/%m} a {self.ref:%d/%m}' if self.de else mes_rotulo(self.ref)

    @cached_property
    def fs_60(self):
        return self.rec.filtrar(ind.fatos(self.ref - timedelta(days=60), self.ref))

    @cached_property
    def d1(self):
        """O D-1: o dia anterior à data escolhida (domingo não conta, como nos dias corridos sem venda)."""
        d = self.ref - timedelta(days=1)
        return d - timedelta(days=1) if d.weekday() == 6 else d

    @cached_property
    def fs_d1(self):
        return [f for f in self.fs_60 if f['dia'] == self.d1]

    @cached_property
    def mt(self):
        return ind.metas_do_periodo(self.de, self.ref) if self.de else ind.metas(self.cal.inicio)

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

    def total(self, pilares=TODOS, fs_dia=None):
        mes, dia = somar(self.fs_mes), somar(self.fs_dia if fs_dia is None else fs_dia)
        return {p: conta(real_de(mes.get(p, VAZIO), p), real_de(dia.get(p, VAZIO), p), self.rec.meta(self.mt, p), self.cal)
                for p in pilares}


def _cab_du(ctx):
    cal = ctx.cal
    if ctx.de:
        return kpis([('Período', ctx.quando, f'{(ctx.ref - ctx.de).days + 1} dia(s)'),
                     ('Dias úteis', str(len(cal.dus)), 'a meta do período é a do mês ÷ dias úteis do mês × estes dias'),
                     ('Recorte', ctx.rec.rotulo(), '')])
    return kpis([('Dias úteis até a data', str(cal.decorridos), f'de {cal.total} no mês'),
                 ('Restantes', str(cal.restantes), 'depois de hoje' if ctx.ref == ctx.hoje else 'depois da data'),
                 ('Recorte', ctx.rec.rotulo(), mes_rotulo(ctx.ref))])


# =============================================================================================
# HOME
# =============================================================================================
def _semaforo(titulo, pilares, c):
    """O mês de cada pilar num olhar só (as mesmas contas dos cartões de Resultados)."""
    return {'tipo': 'semaforo', 'titulo': titulo, 'itens': [
        {'p': p, 'rot': ROTULO[p], 'icone': ICONE.get(p, 'fa-circle'), 'cor': cor(c[p]['proj_pct']),
         'pct': pct(c[p]['proj_pct']), 'largura': round(min(1, c[p]['proj_pct'] or 0) * 100),
         'real': val(p, c[p]['real']), 'meta': val(p, c[p]['meta']), 'proj': val(p, c[p]['proj']),
         'falta': val(p, c[p]['falta']), 'sem_meta': c[p]['meta'] is None,
         # 17/12/2026: a barra anda sobre a projeção; "meta batida" quando o vendido já passou a meta.
         'batida': c[p]['meta'] is not None and (c[p]['falta'] or 0) <= 0,
         'excede': max(0, round(((c[p]['proj_pct'] or 0) - 1) * 100)) if c[p]['meta'] else 0} for p in pilares]}


def _receita(ctx, fs_dia, fs_mes):
    """(receita do dia, vendas do dia, receita do mês, vendas do mês, projeção do mês) dos itens."""
    dia, mes = sum(f['valor'] for f in fs_dia), sum(f['valor'] for f in fs_mes)
    proj = mes / ctx.cal.decorridos * ctx.cal.total if ctx.cal.decorridos else mes
    return dia, len({f['venda'] for f in fs_dia}), mes, len({f['venda'] for f in fs_mes}), proj


def p_home(ctx, _visao):
    c = ctx.total()
    na_meta = sum(1 for p in TODOS if (c[p]['proj_pct'] or 0) >= 1)
    dia, n_dia, mes, n_mes, proj = _receita(ctx, ctx.fs_dia, ctx.fs_mes)
    blocos = [kpis([('Receita do dia', brl(dia), f'{n_dia} venda(s) · {ctx.ref:%d/%m}'),
                    ('Receita no mês', brl(mes), f'{n_mes} venda(s) até a data'),
                    ('Pilares na meta' if ctx.de else 'Pilares projetando a meta', f'{na_meta}/7', ctx.rec.rotulo(), cor(na_meta / 7)),
                    ('Dias úteis', str(len(ctx.cal.dus)) if ctx.de else f'{ctx.cal.decorridos}/{ctx.cal.total}',
                     ctx.quando if ctx.de else f'{ctx.cal.restantes} restantes')],
                   'Receita total (serviços + produtos)')]
    # 15/12/2026: serviços de um lado, produtos do outro. Produtos = tudo o que não é serviço (inclui SIM Card e outros),
    # para as duas partes somarem a receita total.
    for titulo, pilares, e_servico, sub in (('Serviços', SERVICOS, True, 'Móvel, Fixa, Seguro e SVA'),
                                            ('Produtos', PRODUTOS, False, 'Smartphones, Eletrônicos, Essenciais e SIM Card')):
        meu = [[f for f in fs if (f['pilar'] in SERVICOS) == e_servico] for fs in (ctx.fs_dia, ctx.fs_mes)]
        dia, n_dia, mes_p, n_mes, proj = _receita(ctx, *meu)
        blocos.append(secao(titulo, sub))
        blocos.append(kpis([(f'Receita de {titulo.lower()} no dia', brl(dia), f'{n_dia} venda(s) · {ctx.ref:%d/%m}'),
                            (f'Receita de {titulo.lower()} no mês', brl(mes_p),
                             f'{n_mes} venda(s) · {pct(mes_p / mes)} da receita' if mes else 'sem venda no mês'),
                            ('Média por dia útil', brl(mes_p / ctx.cal.total), f'{len(ctx.cal.dus)} dia(s) úteis') if ctx.de else
                            ('Projeção da receita', brl(proj), 'no ritmo de hoje, até o fim do mês')]))
        blocos.append(_semaforo(f'{titulo}: como está cada pilar no mês', pilares, c))
    blocos.append({'tipo': 'home', 'secoes': [{'titulo': s, 'paginas': [{'slug': slug, 'rot': rot, 'ic': ic,
                                                                         'desc': DESCRICAO.get(slug, '')} for slug, rot, ic in ps]}
                                               for s, ps in SECOES]})
    return blocos


DESENHO = {'resultados': 'aneis', 'evolutivo': 'linha', 'historico': 'pares', 'produtividade': 'medidor', 'bsc': 'podio',
           'matinal': 'roteiro', 'zerados': 'grade', 'conferencia': 'roteiro', 'consultar': 'tabela', 'attach': 'pares',
           'detalhado': 'tabela', 'detalhado-fixas': 'linha', 'novatos': 'medidor', 'operacoes': 'aneis'}


def vinheta(ctx, link):
    """Os quadros que se revezam na capa (28/12/2026): comissionamento, BSC CN, BSC PDV, ranking do mês e do dia.

    Tudo no recorte de quem olha; quem só vê uma linha (o CN, o gerente na loja dele) vê também a posição dela na rede.
    A comissão é a do Simulador, com a mesma regra de quem vê o quê da Matinal, e só a projetada.
    """
    from .consultor_inicio import _nome as nome_de_gente
    from .desempenho_indicadores import _posicoes
    fotos_loja = ind.fotos_das_lojas()
    L = lojas()
    rede = Ctx(ctx.ref, ind.Recorte(), hoje=ctx.hoje, de=ctx.de)

    def linhas(nivel, valores, texto, todos=None):
        """``valores``: {chave: número} do recorte; ``todos``: os da rede, para dizer a posição nela."""
        ordem = sorted(((c, v) for c, v in valores.items() if v > 0), key=lambda x: (-x[1], str(x[0])))
        saida, pos, antes, fora = [], 0, None, todos if todos and len(ordem) < sum(1 for v in todos.values() if v > 0) else None
        for i, (c, v) in enumerate(ordem[:6], 1):
            pos, antes = (pos if antes is not None and round(v, 2) == antes else i), round(v, 2)
            if nivel == 'cn':
                info = ctx.cn_info[c]
                nome, sub, foto = nome_de_gente(info['nome']), info['loja_nome'], info.get('foto', '')
            else:
                nome, sub, foto = L[c]['nome'], L[c]['coord'], fotos_loja.get(c, '')
            n = 1 + sum(1 for x in fora.values() if round(x, 2) > round(v, 2)) if fora else 0
            saida.append({'pos': pos, 'nome': nome, 'sub': sub + (f' · {n}º na rede' if n else ''), 'foto': foto,
                          'ini': iniciais(nome), 'val': texto(v), 'larg': round(v / ordem[0][1] * 100), 'href': link(**{nivel: str(c)})})
        return saida

    def bsc(nivel):
        rk = ([(r['chave'], '', r['pont']) for r in ranking_bsc(rede, nivel)] if ctx.de else _posicoes(rede, nivel))
        todos = {r[0]: r[2] for r in rk}
        dentro = set(ctx.cn_ids if nivel == 'cn' else ctx.lojas_rec)
        return linhas(nivel, {c: v for c, v in todos.items() if c in dentro}, lambda v: num(v, 1) + ' pts', todos)
    # o ranking de vendas é por loja; dentro de uma loja, por CN (clicar filtra a capa inteira, como num BI)
    nivel = 'cn' if ctx.rec.loja or ctx.rec.cn or len(ctx.lojas_rec) == 1 else 'loja'
    campo = 'vend' if nivel == 'cn' else 'loja'
    membros = {c for c, _n, _s in ctx.membros(nivel)}

    def receita(fs, tudo):
        meu, todos = defaultdict(float), defaultdict(float)
        for f in fs:
            if f[campo] in membros:
                meu[f[campo]] += float(f['valor'])
        for f in tudo:
            if f[campo]:
                todos[f[campo]] += float(f['valor'])
        return linhas(nivel, meu, brl, todos)
    quem = 'CNs' if nivel == 'cn' else 'Lojas'
    mes = 'no período' if ctx.de else 'no mês'
    quadros = []
    com = None if ctx.de else _comissao(ctx, 'cn')
    if com is not None:
        meus = set(ctx.cn_ids)
        quadros.append({'k': 'comissao', 'rot': 'Comissionamento', 'ic': 'fa-coins', 'tit': 'Comissionamento',
                        'sub': 'Maiores projeções de comissão do mês, pelo Simulador',
                        'linhas': linhas('cn', {c: v for c, (v, _q) in com[0].items() if c in meus}, brl),
                        'vazio': com[1] if not com[0] else 'O Simulador ainda não tem comissão projetada neste recorte.'})
    quadros += [
        {'k': 'bsc-cn', 'rot': 'BSC CN', 'ic': 'fa-medal', 'tit': 'BSC CN', 'sub': f'Maiores pontuações dos consultores {mes}',
         'linhas': bsc('cn'), 'vazio': f'Nenhum consultor pontuou {mes} ainda.', 'pagina': 'bsc', 'q': link(visao='cn', cn='')},
        {'k': 'bsc-pdv', 'rot': 'BSC PDV', 'ic': 'fa-store', 'tit': 'BSC PDV', 'sub': f'Maiores pontuações das lojas {mes}',
         'linhas': bsc('loja'), 'vazio': f'Nenhuma loja pontuou {mes} ainda.', 'pagina': 'bsc', 'q': link(visao='loja', cn='')},
        {'k': 'mes', 'rot': 'Ranking do período' if ctx.de else 'Ranking do mês', 'ic': 'fa-trophy',
         'tit': 'Ranking do período' if ctx.de else 'Ranking do mês', 'sub': f'{quem} que mais venderam {mes}',
         'linhas': receita(ctx.fs_mes, rede.fs_mes), 'vazio': f'Nenhuma venda {mes}.'},
        {'k': 'dia', 'rot': 'Ranking do dia', 'ic': 'fa-bolt', 'tit': 'Ranking do dia', 'sub': f'{quem} que mais venderam em {ctx.ref:%d/%m}',
         'linhas': receita(ctx.fs_dia, rede.fs_dia), 'vazio': f'Nenhuma venda em {ctx.ref:%d/%m}.'}]
    return quadros


def inicio_tela(ctx, blocos, link):
    """A capa do Painel Diário na web (22/12/2026): os mesmos números dos blocos de ``p_home`` em forma de BI, mais a receita
    dia a dia e a vinheta. O app e o PDF continuam lendo os blocos. ``link(**muda)`` monta o endereço com o filtro."""
    total, _s1, _k_serv, sem_serv, _s2, _k_prod, sem_prod, home = blocos
    por_dia = defaultdict(lambda: [0, 0, set()])
    for f in ctx.fs_mes:
        d = por_dia[f['dia']]
        d[0 if f['pilar'] in SERVICOS else 1] += f['valor']
        d[2].add(f['venda'])
    # Uma barra por dia; período com mais de 62 dias vira uma barra por semana (7 dias), que abre aquela semana.
    todos = [ctx.cal.inicio + timedelta(days=i) for i in range((ctx.cal.fim - ctx.cal.inicio).days + 1)]
    passo = 1 if len(todos) <= 62 else 7
    grupos = [todos[i:i + passo] for i in range(0, len(todos), passo)]

    def soma_dias(ds):
        achados = [por_dia[d] for d in ds if d in por_dia]
        return sum(a[0] for a in achados), sum(a[1] for a in achados), len(set().union(*(a[2] for a in achados)))
    somas = [soma_dias(ds) for ds in grupos]
    pico = max((s[0] + s[1] for s in somas), default=0) or 1
    dias = []
    for ds, (serv, prod, vendas) in zip(grupos, somas):
        d, fim = ds[0], ds[-1]
        rot = f'{d:%d/%m}' if d == fim else f'{d:%d/%m} a {fim:%d/%m}'
        abre = link(data=d.isoformat(), de='', ate='') if d == fim else link(data='', de=d.isoformat(), ate=fim.isoformat())
        dias.append({'n': d.day if passo == 1 else f'{d:%d/%m}', 'futuro': d > ctx.ref, 'ref': d == ctx.ref and not ctx.de,
                     'serv': round(max(0, serv) / pico * 100, 1), 'prod': round(max(0, prod) / pico * 100, 1),
                     'href': '' if d > ctx.ref else abre,
                     'dica': f'{rot}|{brl(serv + prod)}|{vendas} venda(s) · serviços {brl(serv)} · produtos {brl(prod)}'})
    itens = sem_serv['itens'] + sem_prod['itens']
    return {
        'kpi': {'dia': total['itens'][0], 'mes': total['itens'][1], 'meta': total['itens'][2], 'uteis': total['itens'][3]},
        'uteis_pct': round(ctx.cal.decorridos / ctx.cal.total * 100) if ctx.cal.total else 0,
        'anel': [{'rot': i['rot'], 'cor': 'mut' if i['sem_meta'] else i['cor'], 'off': -10 * n, 'pct': 'sem meta' if i['sem_meta'] else i['pct']}
                 for n, i in enumerate(itens)],
        'dias': dias, 'pico': brl(pico) if por_dia else '',
        'vinheta': vinheta(ctx, link),
        'secoes': [{**sc, 'paginas': [{**p, 'desenho': DESENHO.get(p['slug'], 'tabela')} for p in sc['paginas']]} for sc in home['secoes']],
    }


# =============================================================================================
# PERFORMANCE
# =============================================================================================
def _qualidade(p, sm, c, cal):
    n = sm['n'] or 0
    if p == 'fixa' and isinstance(cal, Periodo):
        return [('Receita', brl(sm['valor'])), ('Ticket médio', brl(sm['valor'] / n, 2) if n else '—')]
    if p == 'fixa':
        proj_rec = (sm['valor'] / cal.decorridos * cal.total) if cal.decorridos else sm['valor']
        # Ticket (18/12/2026, item 19): receita com upgrade ÷ todos os itens da Fixa, upgrade junto.
        return [('Receita no mês', brl(sm['valor'])), ('Projeção da receita', brl(proj_rec)),
                ('Ticket médio', brl(sm['valor'] / n, 2) if n else '—')]
    return [('Ticket médio', brl(sm['valor'] / n, 2) if n else '—'), ('Itens vendidos no mês', num(n))]


def card_pilar(ctx, p, sm, c, ant_real, subs=None):
    """``subs``: quebras do pilar que vão no "Ver detalhes" ([{rot, linhas}]; TV e Banda Larga na Fixa, SIM Card em Smartphones)."""
    mxm = (c['real'] / ant_real - 1) if ant_real else None
    meta = c['meta']
    return {
        'p': p, 'rot': ROTULO[p], 'icone': ICONE.get(p, 'fa-circle'), 'sem_meta': meta is None,
        'proj_txt': pct(c['proj_pct']), 'proj_cor': cor(c['proj_pct']),
        'graus': min(360, round((c['proj_pct'] or 0) * 360)),
        # ``mes``: meta, vendido e projeção, nesta ordem (o app lê pela posição).
        'mes': [('Meta do mês', val(p, meta)), ('Vendido até a data', val(p, c['real'])), ('Projeção do mês', val(p, c['proj']))],
        'dia': [('Meta do dia', val(p, c['meta_du'])), (f'Vendido em {ctx.ref:%d/%m}', val(p, c['real_dia'])),
                ('Precisa vender por dia', val(p, c['gap_min']))],
        'ating': [('da meta até a data', pct(c['ating_ate']), cor(c['ating_ate'])),
                  ('da meta do dia', pct(c['ating_dia']), cor(c['ating_dia']))],
        'ating_larg': [round(min(1, c[k] or 0) * 100) for k in ('ating_ate', 'ating_dia')],
        'proj': val(p, c['proj']),
        'proj_receita': brl(sm['valor'] / ctx.cal.decorridos * ctx.cal.total if ctx.cal.decorridos else sm['valor'])
                        if p in EM_QTD else '',
        'qual': _qualidade(p, sm, c, ctx.cal),
        'falta': val(p, c['falta']), 'falta_pct': round(min(1, c['real'] / meta) * 100) if meta else 0,
        'mxm': var(mxm), 'mxm_cls': '' if mxm is None else ('sobe' if mxm >= 0 else 'desce'),
        'mxm_sub': (f'vs {ctx.ant_inicio:%d/%m} a {ctx.ant:%d/%m}' if ctx.de else f'vs {mes_rotulo(ctx.ant)} até dia {ctx.ant.day}'), 'axa': '—',
        'axa_sub': f'vs {mes_rotulo(ctx.ref.replace(day=1, year=ctx.ref.year - 1))} (sem vendas no portal)',
        'subs': subs or [],
    }


def _mini(ctx, rot, fs_mes, fs_dia, base_qtd, em_qtd=True):
    q = sum(f['qtd'] if em_qtd else f['n'] for f in fs_mes)
    v = sum(f['valor'] for f in fs_mes)
    qd = sum(f['qtd'] if em_qtd else f['n'] for f in fs_dia)
    cal = ctx.cal
    proj_q = q / cal.decorridos * cal.total if cal.decorridos else q
    proj_v = v / cal.decorridos * cal.total if cal.decorridos else v
    if ctx.de:
        return {'rot': rot, 'linhas': [('Vendido', num(q)), ('Receita', brl(v)), ('Ticket médio', brl(v / q, 2) if q else '—'),
                                       ('Participação', pct(q / base_qtd) if base_qtd else '—')]}
    return {'rot': rot, 'linhas': [('Real até a data', num(q) if em_qtd else brl(v)), ('Projeção receita', brl(proj_v)),
                                   ('Ticket médio', brl(v / q, 2) if q else '—'), (f'Real {ctx.ref:%d/%m}', num(qd)),
                                   ('Projeção volume', num(proj_q)), ('Participação', pct(q / base_qtd) if base_qtd else '—')]}


def _bloco_pilares(ctx, pilares, titulo, subs=None):
    c = ctx.total(pilares)
    mes, ant = somar(ctx.fs_mes), somar(ctx.fs_ant)
    subs = subs or {}
    return {'tipo': 'pilares', 'titulo': titulo,
            'cards': [card_pilar(ctx, p, mes.get(p, VAZIO), c[p], real_de(ant.get(p, VAZIO), p), subs.get(p)) for p in pilares]}


def _quebras_dos_pilares(ctx):
    """TV e Banda Larga (dentro da Fixa) e SIM Card (dentro de Smartphones), para o "Ver detalhes" do pilar."""
    fm = [f for f in ctx.fs_mes if f['pilar'] == 'fixa']
    fd = [f for f in ctx.fs_dia if f['pilar'] == 'fixa']
    base = sum(f['qtd'] for f in fm)
    base_bl = sum(f['qtd'] for f in fm if f['bl'])   # participação da TV: ÷ altas de banda larga (item 17)
    # SIM Card (18/12/2026, itens 3 e 18): está dentro de Smartphones; a representatividade é ÷ Smartphones.
    sm = [f for f in ctx.fs_mes if f['sub'] == 'SIM Card']
    sd = [f for f in ctx.fs_dia if f['sub'] == 'SIM Card']
    smart = sum(f['valor'] for f in ctx.fs_mes if f['pilar'] == 'smartphone')
    vs = sum(f['valor'] for f in sm)
    cal = ctx.cal
    linhas_sim = [('Real até a data', brl(vs)), (f'Real {ctx.ref:%d/%m}', brl(sum(f['valor'] for f in sd))),
                  ('Volume mês', num(sum(f['n'] for f in sm))), ('Representatividade', pct(vs / smart) if smart else '—'),
                  ('Projeção', brl(vs / cal.decorridos * cal.total if cal.decorridos else vs))]
    if ctx.de:
        linhas_sim = [('Vendido', brl(vs)), ('Volume', linhas_sim[2][1]), linhas_sim[3]]
    return {
        'fixa': [{**_mini(ctx, 'TV', [f for f in fm if f['tv']], [f for f in fd if f['tv']], base_bl), 'ic': 'fa-tv'},
                 {**_mini(ctx, 'Banda Larga', [f for f in fm if f['bl']], [f for f in fd if f['bl']], base), 'ic': 'fa-wifi'}],
        'smartphone': [{'rot': 'SIM Card', 'ic': 'fa-sim-card', 'linhas': linhas_sim}],
    }


def _tabela_pct(ctx, nivel, pilares, titulo, col_nome='Consultor'):
    """O % de cada pilar por CN/loja/coordenação; com ``ver=proj``, a projeção do mês em valor e em %."""
    projecao = ctx.ver == 'proj' and not ctx.de

    def cel(p, c):
        if not projecao:
            return P(c['ating_ate'])
        if c['proj_pct'] is None:
            return C(val(p, c['proj']) if c['real'] else '-', 'num mut')
        return C2(val(p, c['proj']), pct(c['proj_pct']), 'at-' + cor(c['proj_pct']), f'Meta do mês {val(p, c["meta"])}')
    linhas = []
    for r in ctx.resumo(nivel, pilares):
        if not any(r['s'][p]['n'] for p in pilares) and all(r['c'][p]['meta'] is None for p in pilares):
            continue
        # Clicar no nome filtra a página inteira por ele (22/12/2026); o CN escolhido vira uma aba no alto.
        linhas.append({'cels': [C(r['nome'], 'nome', titulo=r['sub']), r['sub']] + [cel(p, r['c'][p]) for p in pilares],
                       'q': {**ctx.p, {'cn': 'cn', 'loja': 'loja'}.get(nivel, 'coord'): r['chave']}})
    linhas.sort(key=lambda l: l['cels'][0]['v'])
    tot = ctx.total(pilares)
    return tabela(titulo, [(col_nome, 'txt'), ({'cn': 'Loja', 'coordenacao': 'Lojas'}.get(nivel, 'Coordenação'), 'txt')]
                  + [(ROTULO[p], 'num') for p in pilares], linhas,
                  total=[C('Total', 'nome'), ''] + [cel(p, tot[p]) for p in pilares], alinha=True,
                  sub='Clique no nome para ver a página só dele. ' + (
                       '% da meta do período. ' if ctx.de else 'Quanto cada um deve fechar no mês, no ritmo de hoje: valor projetado e % da meta. ' if projecao else
                       '% da meta até a data (meta do mês ÷ dias úteis × dias decorridos). ')
                  + '"-" = sem meta neste pilar (loja sem Fixa, por exemplo).')


def _kpis_projecao(ctx):
    """Projeção da receita de serviços e de produtos, em R$ e em % da meta (só dos pilares com meta em R$)."""
    c, itens = ctx.total(), []
    em = f'de {ctx.quando}' if ctx.de else 'até a data'
    for rot, pilares, e_servico in (('serviços', SERVICOS, True), ('produtos', PRODUTOS, False)):
        _d, _nd, mes, _nm, proj = _receita(ctx, [], [f for f in ctx.fs_mes if (f['pilar'] in SERVICOS) == e_servico])
        com = [p for p in pilares if p not in EM_QTD and c[p]['meta']]
        meta = sum(c[p]['meta'] for p in com)
        at = sum(c[p]['proj'] for p in com) / meta if meta else None
        itens.append((f'Receita de {rot}', brl(mes), em) if ctx.de else
                     (f'Projeção da receita de {rot}', brl(proj), f'vendido {brl(mes)} {em}'))
        itens.append((f'{"Vendido" if ctx.de else "Projeção"} × meta de {rot}', pct(at) if at is not None else '-',
                      f'{", ".join(ROTULO[p] for p in com)} · meta {brl(meta)}' if com else 'sem meta cadastrada', cor(at)))
    return kpis(itens, 'O resultado do período' if ctx.de else 'Como o mês deve fechar, no ritmo de hoje')


SEM_ROTA = ('A nota do Sniper vem da rota: quanto a loja vendeu no dia da visita (impacto, 70%) e quantas visitas foram feitas '
            '(aderência, 30%). O portal ainda não registra essas visitas, então não há nota nem ranking para mostrar aqui.')


def p_resultados(ctx, visao):
    visao = visao or 'cn'
    if visao == 'sniper':
        return [aviso('Resultados por Sniper', SEM_ROTA, 'fa-user-ninja')]
    if visao == 'fechamento':
        return p_fechamento(ctx)
    # 21/12/2026: os 7 pilares juntos (sem separar serviços e produtos), TV e Banda Larga no "Ver detalhes" da Fixa,
    # SIM Card no de Smartphones, e uma tabela só com todos os pilares.
    b = [_cab_du(ctx), _kpis_projecao(ctx), _bloco_pilares(ctx, TODOS, 'PILARES', subs=_quebras_dos_pilares(ctx))]
    nivel = 'cn' if visao == 'cn' else ('loja' if (ctx.rec.coord or ctx.rec.gerente) else 'coord')
    rot = {'cn': 'Consultor', 'loja': 'PDV', 'coord': 'Coordenação'}[nivel]
    b.append(_tabela_pct(ctx, nivel if nivel != 'coord' else 'coordenacao', TODOS, f'Detalhado por {rot}', rot))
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
        if ctx.de:
            so_colunas(tabs[-1], range(5), {2: 'Meta'})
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
            svg_linhas('Receita mês a mês', rot, [(ROTULO[p], receita[p]) for p in pilares], fmt=brl,
                       sub='Linha tracejada: tendência (só com um pilar escolhido)'),
            svg_linhas('Volume mês a mês', rot, [(ROTULO[p], volume[p]) for p in pilares], fmt=num),
            tabela('Valores', [('Mês', 'txt')] + [(ROTULO[p], 'num') for p in pilares],
                   [[m] + [C2(brl(receita[p][i]), num(volume[p][i]), 'num') for p in pilares] for i, m in enumerate(rot)],
                   sub='Em cima a receita, embaixo o volume.', alinha=True)]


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
            cel.append(C2(val(p, real), pct(at) if at is not None else '-', 'at-' + cor(at) if at is not None else 'mut',
                          titulo=f'Meta {val(p, meta)}'))
        linhas.append([C(mes_rotulo(m) + (' (em andamento)' if m == ctx.cal.inicio else ''), 'nome')] + cel)
    return [aviso('Histórico do painel', 'Cada mês com o real das vendas lançadas no portal × a meta da competência '
                  '(/gestao-metas/). O portal começou a registrar vendas em ' +
                  (prim.strftime('%d/%m/%Y') if prim else '—') + '; antes disso o histórico fica no Power BI.',
                  'fa-clock-rotate-left'),
            tabela('Vendido e % da meta, mês a mês', [('Mês', 'txt')] + [(ROTULO[p], 'num') for p in TODOS], linhas,
                   sub='Em cima o vendido no mês, embaixo quanto isso é da meta. "-" = sem meta no mês.', alinha=True)]


def _chave_prod(f):
    p = f['pilar']
    if p == 'fixa':
        return None if not f['qtd'] else ('fixa_b2b' if f['b2b'] else 'fixa_b2c')
    if p == 'movel':
        return 'controle' if f['sub'] == 'Controle' else 'pos'
    if p == 'smartphone':
        return p if e_aparelho(f) else None
    if p in ('eletronicos', 'essenciais', 'sva', 'seguros'):
        return p
    return None


LADO_PROD = {'smartphone', 'eletronicos', 'essenciais'}


def p_produtividade(ctx, visao):
    nivel = 'loja' if visao == 'loja' else 'cn'
    k = ctx.chave(nivel)
    cont = Counter()
    itens = Counter()        # conversão (item 13): itens do pilar ÷ total de itens do lado (serviços ou produtos)
    vendas_tot = defaultdict(set)
    for f in ctx.fs_mes:
        kk, ch = _chave_prod(f), k(f)
        if ch is None:
            continue
        vendas_tot[ch].add(f['venda'])
        lado = 'p' if f['pilar'] in LADO_PROD else ('s' if f['pilar'] in SERVICOS else None)
        if lado:
            itens[(ch, lado)] += f['n']
        if kk:
            cont[(ch, kk)] += f['qtd'] if kk.startswith('fixa') else f['n']
            itens[(ch, kk)] += f['n']
    du = ctx.cal.decorridos or 1
    rot = 'Consultor' if nivel == 'cn' else 'Loja'
    cols = [(rot, 'txt')] + [(r, 'num') for _k, r, _m in ind.META_PRODUTIVIDADE]
    meta_l = {'cels': [C('Meta', 'nome')] + [C(num(m, 2), 'num') for _k, _r, m in ind.META_PRODUTIVIDADE], 'cls': 'meta'}
    lin_p, lin_c = [meta_l], []
    ideal = ind.hc_ideal() if nivel == 'loja' else {}
    for chave, nome, _sub in ctx.membros(nivel):
        if not vendas_tot.get(chave):
            continue
        # Por loja (item 12): ÷ o maior entre os CNs da loja e a quantidade ideal (HC previsto do Quadro de HC).
        hc = max(ctx.mt['hc'].get(chave) or len({f['vend'] for f in ctx.fs_mes if f['loja'] == chave}) or 1,
                 ideal.get(chave, 0)) if nivel == 'loja' else 1
        cel = []
        for kk, _r, m in ind.META_PRODUTIVIDADE:
            v = cont[(chave, kk)] / du / hc
            cel.append(C(num(v, 2), 'num at-' + cor(v / m if m else None)))
        lin_p.append([C(nome, 'nome')] + cel)
        def conv(kk):
            base = itens[(chave, 'p' if kk in LADO_PROD else 's')]
            return C(pct(itens[(chave, kk)] / base) if base else '—', 'num')
        lin_c.append([C(nome, 'nome')] + [conv(kk) for kk, _r, _m in ind.META_PRODUTIVIDADE])
    sub = (f'Vendas por dia útil ({du} DU até a data)' + (' e por CN da loja: o maior entre os CNs com meta e a quantidade '
                                                          'ideal do HC previsto (Quadro de HC)' if nivel == 'loja' else ''))
    return [tabela('Produtividade', cols, lin_p, sub=sub, alinha=True),
            tabela('Conversão', cols, lin_c, alinha=True, sub='Itens de cada tipo ÷ total de itens do mesmo lado: serviços '
                                                 '(Fixa, Móvel, SVA e Seguros) ou produtos (Smartphone, Eletrônicos e Essenciais).')]


# =============================================================================================
# RANKINGS
# =============================================================================================
def ranking_bsc(ctx, nivel, ating_de='ating_ate', res=None):
    res = res if res is not None else ctx.resumo(nivel)
    saida = []
    for r in res:
        com_fibra = tem_fibra(ctx, nivel, r['chave'])
        at = {p: r['c'][p][ating_de] for p in TODOS}
        sem_meta = all(r['c'][p]['meta'] is None for p in TODOS)
        if sem_meta and not any(r['s'][p]['n'] for p in TODOS):
            continue
        if nivel == 'loja' and sem_meta:
            # 21/12/2026: setor do escritório que lançou venda (Ilha de Qualidade, Inteligência) não é PDV do BSC.
            continue
        pont, na_meta, eleg = ind.bsc(at, com_fibra)
        saida.append({**r, 'nivel': nivel, 'pont': pont, 'na_meta': na_meta, 'eleg': eleg, 'fibra': com_fibra, 'at': at})
    saida.sort(key=lambda x: -x['pont'])
    return saida


def tem_fibra(ctx, nivel, chave):
    """Pesos e elegibilidade com fibra? Não para as 8 lojas do interior (``LOJAS_SEM_FIBRA``), nem para o CN lotado nelas;
    a coordenação é com fibra se tiver alguma loja que vende fibra. Loja fora do cadastro de metas: pela meta da Fixa."""
    L = lojas()
    if nivel == 'loja':
        loja = chave
    elif nivel == 'cn':
        loja = ctx.cn_info.get(chave, {}).get('loja', '')
    else:
        return any(not L[k].get('sem_fibra') for k in ctx.lojas_rec if L[k]['coord'] == chave)
    if loja in L:
        return not L[loja].get('sem_fibra')
    return (ctx.meta(nivel, chave, 'fixa') or 0) > 0


def micros_do_mes(ctx, nivel):
    """{chave: {rótulos dos microindicadores de MICROS_ELEGIVEL que vendeu no mês}}."""
    k = ctx.chave(nivel)
    saida = defaultdict(set)
    for f in ctx.fs_mes:
        for rot, quais in MICROS_ELEGIVEL:
            if quais & set(f['micros']):
                saida[k(f)].add(rot)
    return saida


TXT_MICROS = ', '.join(rot for rot, _q in MICROS_ELEGIVEL)


# BSC PDV (18/12/2026): a imagem da situação pela posição da loja na rede — boa do 1º ao 7º, média do 8º ao 15º e
# ruim do 16º em diante (as três artes enviadas).
SITUACAO_BSC = [(7, 'boa', 'Situação boa'), (15, 'media', 'Situação média'), (None, 'ruim', 'Situação ruim')]


def situacao_bsc(pos):
    """(imagem, rótulo) da posição da loja no BSC da rede."""
    from django.templatetags.static import static
    for ate, arq, rot in SITUACAO_BSC:
        if ate is None or pos <= ate:
            return static(f'vendas/bsc_situacao/situacao-{arq}.jpg'), rot
    return '', ''


def _detalhe_bsc(r, cal, periodo=False):
    """O que abre ao clicar na linha do BSC (23/12/2026): por pilar, a meta, o realizado e a meta do dia já com o GAP."""
    linhas = []
    for p in TODOS:
        c = r['c'][p]
        if not c['meta']:
            linhas.append([ROTULO[p], 'sem meta', val(p, c['real'])] + ['-'] * (2 if periodo else 4))
            continue
        base = [ROTULO[p], val(p, c['meta']), val(p, c['real']), pct(c['ating_mes']), val(p, c['falta'])]
        linhas.append(base if periodo else base + [val(p, c['meta_du']), val(p, c['gap_min'])])
    if periodo:
        return {'cols': ['Pilar', 'Meta do período', 'Realizado', '% da meta', 'Falta'], 'linhas': linhas, 'nota': ''}
    return {'cols': ['Pilar', 'Meta do mês', 'Realizado', '% da meta', 'Falta', 'Meta do dia', 'Meta do dia com GAP'], 'linhas': linhas,
            'nota': f'Meta do dia com GAP = o que falta para a meta do mês dividido pelos {cal.restantes} dias úteis que restam; '
                    'nunca fica abaixo da meta do dia.'}


def _tabela_bsc(titulo, rk, col='PDV', classe='', lojas_de=None, estrelas=(), pesos='ambos', posicoes=None, ctx=None):
    """``lojas_de``: {chave: nome da loja} (coluna a mais, no BSC do CN). ``pesos``: ambos, com ou sem (fibra).
    ``posicoes``: {chave: posição na rede} — liga a coluna "Situação" com a imagem (BSC PDV)."""
    if classe == 'elegiveis':
        rk = [r for r in rk if r['eleg']]
    elif classe == 'nao':
        rk = [r for r in rk if not r['eleg']]

    quem = _quem_bsc(ctx, rk[0]['nivel'] if rk and 'nivel' in rk[0] else 'loja') if ctx else None

    def nome(r):
        cel = C(r['nome'], 'nome', titulo=r['sub'])
        if r['chave'] in estrelas:
            cel = {**C(f"{r['nome']} ★", 'nome', titulo='Vendeu todos os microindicadores do mês'), 'estrela': r['nome']}
        if quem:   # 29/12/2026: na página a foto, o nome e a loja vão juntos; o app e o PDF continuam lendo só o nome
            sub, foto = quem(r)
            cel['gente'] = {'nome': r['nome'], 'sub': sub, 'foto': foto, 'ini': iniciais(r['nome'])}
        return cel

    def peso(p):
        com, sem = f'c/ fibra {ind.PESOS_COM_FIBRA[p]}%', f's/ fibra {ind.PESOS_SEM_FIBRA[p]}%'
        return {'com': f'peso {ind.PESOS_COM_FIBRA[p]}%', 'sem': f'peso {ind.PESOS_SEM_FIBRA[p]}%'}.get(pesos, f'{com}\n{sem}')
    def situacao(r):
        pos = posicoes.get(r['chave'])
        img, rot = situacao_bsc(pos) if pos else ('', '')
        return {**C(f"{rot.replace('Situação ', '').capitalize()} · {pos}º na rede" if pos else '-', 'num situacao', titulo=f'{pos}º no BSC da rede' if pos else ''),
                'img': img}
    maior = max([r['pont'] for r in rk] + [1])
    linhas = [{'cels': [{**C(f'{i}º', f'pos t{i}' if i <= 3 else 'pos', 'fa-trophy' if i <= 3 else ''), 'trofeu': trofeu(i), 'lugar': i}, nome(r)]
               + ([lojas_de.get(r['chave'], '-')] if lojas_de is not None else [])
               + [{**C(num(r['pont'], 1), 'num forte'), 'barra': round(max(0, r['pont']) / maior * 100)}]
               + [P(r['at'][p]) for p in TODOS]
               + [C(f"{'SIM' if r['eleg'] else 'NÃO'} · {r['na_meta']}/{len(ind.pilares_bsc(r['fibra']))}", 'at-ok' if r['eleg'] else 'at-ruim')]
               + ([situacao(r)] if posicoes is not None else []),
               'cls': 'top' if i <= 3 else '', **({'det': _detalhe_bsc(r, ctx.cal, bool(ctx.de)), 'det_id': str(r['chave'])} if ctx else {})}
              for i, r in enumerate(rk, 1)]
    tb = tabela(titulo, [('#', 'num'), (col, 'txt')] + ([('Loja', 'txt')] if lojas_de is not None else [])
                + [('Pontuação', 'num')] + [(ROTULO[p], 'num', peso(p)) for p in TODOS] + [('Elegível', 'num')]
                + ([('Situação', 'num')] if posicoes is not None else []), linhas,
                sub='Pontuação = soma de (peso do pilar × % da meta até a data), com teto de 150% por pilar. Elegível: todos os '
                    'pilares na meta — 7 de 7 com a Fixa; nas lojas do interior, sem Fixa, 6 de 6.'
                    + (f' ★ = vendeu no mês todos os microindicadores: {TXT_MICROS}.' if lojas_de is not None else '')
                    + (' Situação pela posição na rede: boa do 1º ao 7º, média do 8º ao 15º e ruim do 16º em diante.'
                       if posicoes is not None else ''))
    if ctx:   # só na página: o app e o PDF não abrem a linha
        tb['dica'] = ('Clique na linha para ver a meta e o realizado de cada pilar.' if ctx.de
                      else 'Clique na linha para ver a meta do mês, o realizado e a meta com GAP de cada pilar.')
    com_loja = lojas_de is not None
    tb['classe'] = 'bsc bsc-cn' if com_loja else 'bsc'
    tb['larg'] = ([6, 22, 13] if com_loja else [6, 28]) + [8] * 8 + ([7] if com_loja else [10])
    if posicoes is not None:
        tb['larg'] = [5, 20] + [7] * 8 + [8, 11]
    return tb


def _quem_bsc(ctx, nivel):
    """função(linha do ranking) → (o que vai embaixo do nome, a foto), no pódio e na tabela."""
    chefes = ind.coordenadores() if nivel == 'coordenacao' else {}
    fotos = ind.fotos_das_lojas() if nivel == 'loja' else {}

    def quem(r):
        if nivel == 'cn':
            i = ctx.cn_info.get(r['chave'], {})
            return i.get('loja_nome') or r['sub'], i.get('foto', '')
        if nivel == 'coordenacao':
            chefe = chefes.get(r['chave'], {})
            return chefe.get('nome', r['sub']), chefe.get('foto', '')
        return r['sub'], fotos.get(r['chave'], '')
    return quem


def _podio_bsc(ctx, nivel, rk):
    quem = _quem_bsc(ctx, nivel)

    def item(r):
        sub, foto = quem(r)
        return r['nome'], sub if nivel != 'cn' else r['sub'], num(r['pont'], 1) + ' pts', foto
    return podio('Pódio do mês', [item(r) for r in rk[:3]], icone='fa-store' if nivel == 'loja' else '')


def p_bsc(ctx, visao):
    visao = visao or 'cn'
    if visao == 'sniper':
        equipe = ind.snipers()
        return [{'tipo': 'equipe', 'titulo': 'Nossos Snipers', 'app': [], 'itens': [
            {'nome': s['nome'], 'sub': f'Coordenação: {s["coord"]}' if s['coord'] else '', 'foto': s['foto'],
             'ini': iniciais(s['nome'])} for s in equipe]},
            aviso('Pódio e ranking do Sniper', SEM_ROTA, 'fa-route')]
    nivel = {'cn': 'cn', 'loja': 'loja', 'coordenacao': 'coordenacao'}[visao]
    rk = ranking_bsc(ctx, nivel)
    classe = ctx.p.get('classe', '')
    b = [_cab_du(ctx)]
    if rk:
        b.append(_podio_bsc(ctx, nivel, rk))
    # 21/12/2026: saiu o card "Quanto cada pilar vale na nota" — o peso de cada pilar já está no cabeçalho da tabela.
    col = {'cn': 'Consultor', 'loja': 'PDV', 'coordenacao': 'Coordenação'}[nivel]
    if nivel == 'loja':
        # A posição na rede é a de todas as lojas (sem o filtro de coordenação/loja), como no pódio da rede.
        rede = rk if ctx.rec.vazio else ranking_bsc(Ctx(ctx.ref, ind.Recorte(), hoje=ctx.hoje, de=ctx.de), 'loja')
        posicoes = {r['chave']: i for i, r in enumerate(rede, 1)}
        b.append(_tabela_bsc('BSC PDV · lojas com fibra', [r for r in rk if r['fibra']], col, classe, pesos='com', posicoes=posicoes,
                             ctx=ctx))
        b.append(_tabela_bsc('BSC PDV · lojas sem fibra', [r for r in rk if not r['fibra']], col, classe, pesos='sem',
                             posicoes=posicoes, ctx=ctx))
    elif nivel == 'cn':
        micros = micros_do_mes(ctx, 'cn')
        b.append(_tabela_bsc(f'BSC {col}', rk, col, classe, ctx=ctx,
                             lojas_de={r['chave']: ctx.cn_info.get(r['chave'], {}).get('loja_nome', '-') for r in rk},
                             estrelas={ch for ch, quais in micros.items() if len(quais) == len(MICROS_ELEGIVEL)}))
    else:
        b.append(_tabela_bsc(f'BSC {col}', rk, col, classe, ctx=ctx))
    return b


def desafio_vale_saude(ctx, nivel):
    """O desafio do Vale Saúde no fim da Matinal, por CN ou por loja: quantidade e Confianças."""
    fs = [f for f in ctx.fs_mes if 'vale_saude' in f['micros']]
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
        else:
            linhas.append([C(nome, 'nome'), L[chave]['coord'], C(num(q), 'num'), C(f'C$ {num(q * 100)}', 'num forte')])
    cols = {'cn': [('CN', 'txt'), ('Loja', 'txt'), ('Coordenador', 'txt')], 'loja': [('Loja', 'txt'), ('Coordenador', 'txt')]}[nivel] + [('Qtd vendida', 'num'), ('Confianças recebidas', 'num')]
    return tabela('Desafio Vale Saúde', cols, linhas, vazio='Ninguém vendeu ainda neste mês.')


# ---- Matinal: o roteiro da reunião, na ordem do Power BI -------------------------------------------------------------
RITMO = [('ok', 'Manter o ritmo', 'projeção de 105% da meta ou mais', 1.05, None),
         ('atencao', 'Precisa acelerar', 'projeção entre 90% e 105% da meta', .9, 1.05),
         ('ruim', 'Atenção prioritária', 'projeção abaixo de 90% da meta', None, .9)]


def cor_matinal(v):
    """As faixas da Matinal (18/12/2026, item 16): manter o ritmo acima de 105%, acelerar de 90% a 105%, atenção abaixo de 90%."""
    if v is None:
        return ''
    return 'ok' if v >= 1.05 else ('atencao' if v >= .9 else 'ruim')


def _curtos(nomes):
    """{nome: forma curta} — só o primeiro nome quando ninguém mais da lista tem o mesmo."""
    primeiros = Counter(n.split()[0] for n in nomes if n)
    return {n: n.split()[0].title() if primeiros[n.split()[0]] == 1 else ' '.join(n.split()[:2]).title() for n in nomes if n}


def _quem(ctx):
    """Na loja (ou CN) escolhida, o detalhe é por CN; na rede e na coordenação, por loja."""
    return 'cn' if (ctx.rec.loja or ctx.rec.cn) else 'loja'


def _situacao(ctx, p, c, d1, com, curto):
    """O retrato do pilar em frases curtas, para quem abre a linha do resumo estratégico."""
    nivel, x, d = _quem(ctx), c[p], d1[p]
    rest = ctx.cal.restantes
    frases = [f'Vendeu {val(p, x["real"])} da meta de {val(p, x["meta"])} ({pct(x["ating_mes"])}); até a data, o esperado era {val(p, x["meta_ate"])}.']
    if x['falta']:
        frases.append(f'Faltam {val(p, x["falta"])}: {val(p, x["gap"])} por dia nos {rest} dias úteis que restam. A meta de um dia é {val(p, x["meta_du"])}.'
                      if rest else f'Faltam {val(p, x["falta"])} e não há mais dia útil no mês.')
    else:
        frases.append('A meta do mês já foi batida.')
    frases.append(f'No ritmo de hoje, fecha o mês em {val(p, x["proj"])} ({pct(x["proj_pct"])} da meta).')
    frases.append(f'No D-1 ({ctx.d1:%d/%m}) vendeu {val(p, d["real_dia"])}, para uma meta de {val(p, d["meta_du"])}.')
    antes = real_de(ctx.somas_ant.get(p, VAZIO), p)
    frases.append(f'Contra o mês anterior até o mesmo dia ({val(p, antes)}): {var(x["real"] / antes - 1)}.' if antes
                  else 'No mês anterior, até o mesmo dia, não houve venda deste pilar.')
    if len(com) > 1:
        na = sum(1 for r in com if cor_matinal(r['c'][p]['proj_pct']) == 'ok')
        quem = 'vendedores' if nivel == 'cn' else 'lojas'
        frases.append(f'{na} de {len(com)} {quem} projetam a meta. Melhor: {curto[com[0]["nome"]]} ({pct(com[0]["c"][p]["proj_pct"])}); '
                      f'mais longe: {curto[com[-1]["nome"]]} ({pct(com[-1]["c"][p]["proj_pct"])}).')
    subs = Counter()
    for f in ctx.fs_mes:
        if f['pilar'] == p:
            subs[f['sub'] or 'Outros'] += f['qtd'] if p in EM_QTD else f['valor']
    tot = sum(subs.values())
    if tot > 0 and len(subs) > 1:
        frases.append('De onde veio a venda: ' + ', '.join(f'{s_} {pct(v / tot)}' for s_, v in subs.most_common(4) if v > 0) + '.')
    return frases


def _ofertas(ctx):
    """{pilar: ofertas vigentes da Vivo}; falha na leitura não derruba a Matinal."""
    from . import ofertas
    try:
        return ofertas.por_pilar(ctx.ref)
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception('Matinal: não deu para ler as ofertas')
        return {}


def resumo_estrategico(ctx, res=None):
    """Os pilares em três grupos pela projeção: quem puxa para cima, quem puxa para baixo (e quanto precisa por dia)."""
    nivel = _quem(ctx)
    res = res if res is not None else ctx.resumo(nivel)
    c, d1 = ctx.total(), d1_fixa_inteira(ctx.total(fs_dia=ctx.fs_d1))
    curto = _curtos([r['nome'] for r in res]) if nivel == 'cn' else {r['nome']: r['nome'].title() for r in res}
    grupos, ofertas = [], _ofertas(ctx)
    for cls, tit, sub, de, ate in RITMO:
        linhas = []
        for p in sorted((p for p in TODOS if c[p]['proj_pct'] is not None), key=lambda p: -c[p]['proj_pct']):
            pp = c[p]['proj_pct']
            if (de is not None and pp < de) or (ate is not None and pp >= ate):
                continue
            com = sorted((r for r in res if r['c'][p]['proj_pct'] is not None), key=lambda r: -r['c'][p]['proj_pct'])
            bons = [r for r in com if cor_matinal(r['c'][p]['proj_pct']) == 'ok']
            fracos = [r for r in reversed(com) if cor_matinal(r['c'][p]['proj_pct']) != 'ok']

            def nome(r):
                return f'{curto[r["nome"]]} {pct(r["c"][p]["proj_pct"])}'
            por_dia = val(p, c[p]['gap'])
            foco = ' e '.join(curto[r['nome']] for r in fracos[:2])
            if cls == 'ok':
                rec = 'Continuar oferecendo em todo atendimento.' + (f' {curto[bons[0]["nome"]]} é a referência' if bons else '') \
                    + (f'; apoiar {nome(fracos[0])}.' if bons and fracos else ('.' if bons else ''))
            elif cls == 'atencao':
                rec = f'Falta vender {por_dia} por dia útil até o fim do mês.' + (f' Acompanhar de perto {foco}.' if foco else '')
            else:
                rec = f'Montar um plano do dia{" com " + foco if foco else ""}: rever a abordagem, mirar {por_dia} por dia útil ' \
                      'e conferir no fim do dia.'
            at = d1[p]['ating_dia']
            linhas.append({'p': p, 'rot': ROTULO[p], 'icone': ICONE.get(p, 'fa-circle'), 'proj': pct(pp),
                           'falta': val(p, c[p]['falta']), 'bons': [nome(r) for r in bons],
                           'fracos': [f'{nome(r)} · {val(p, r["c"][p]["gap"])}/dia' for r in fracos],
                           'meta_d1': val(p, d1[p]['meta_du']), 'real_d1': val(p, d1[p]['real_dia']), 'pct_d1': pct(at),
                           'cor_d1': cor(at), 'rec': rec, 'situacao': _situacao(ctx, p, c, d1, com, curto),
                           'ofertas': ofertas.get(p, [])})
        if linhas:
            grupos.append({'tit': tit, 'sub': sub, 'cor': cls, 'linhas': linhas})
    if not grupos:
        return aviso('Resumo estratégico', 'Sem meta cadastrada no mês para este recorte: não dá para dizer quem está no ritmo.')
    return {'tipo': 'estrategico', 'titulo': '', 'grupos': grupos, 'd1': f'{ctx.d1:%d/%m}',
            'quem': 'Todos os vendedores' if nivel == 'cn' else 'Todas as lojas',
            'app': [texto('Resumo estratégico', [
                (g['tit'], [f'{l["rot"]}: projeção {l["proj"]} da meta, falta {l["falta"]}. {l["rec"]}' for l in g['linhas']],
                 g['cor']) for g in grupos])]}


def _bsc_da_loja(ctx):
    """O BSC da loja escolhida aberto: nota, posição entre todas as lojas e cada indicador com o peso dela."""
    rk = ranking_bsc(Ctx(ctx.ref, ind.Recorte(), hoje=ctx.hoje), 'loja')
    pos = next((i for i, r in enumerate(rk, 1) if r['chave'] == ctx.rec.loja), None)
    if pos is None:
        return aviso('BSC da loja', 'Esta loja ainda não tem meta nem venda no mês.')
    r = rk[pos - 1]
    pesos = ind.PESOS_COM_FIBRA if r['fibra'] else ind.PESOS_SEM_FIBRA
    fibra = 'com fibra' if r['fibra'] else 'sem fibra'
    status = {'ok': 'manter o ritmo', 'atencao': 'acelerar', 'ruim': 'atenção', '': 'sem meta'}
    linhas = [{'rot': ROTULO[p], 'icone': ICONE.get(p, 'fa-circle'), 'peso': f'{pesos[p]}%', 'pct': pct(r['at'][p]) if r['at'][p] is not None else '-',
               'cor': cor_matinal(r['at'][p]), 'larg': round(min(TETO_BARRA, r['at'][p] or 0) / TETO_BARRA * 100),
               'status': status[cor_matinal(r['at'][p])]} for p in TODOS]
    nota, lugar = num(r['pont'], 1) + '%', f'{pos}º de {len(rk)} lojas'
    eleg = f"{'SIM' if r['eleg'] else 'NÃO'} · {r['na_meta']}/{len(ind.pilares_bsc(r['fibra']))} pilares na meta"
    return {'tipo': 'bsc_loja', 'titulo': f'BSC · {r["nome"]}', 'nota': nota, 'lugar': lugar, 'trofeu': trofeu(pos), 'coord': r['sub'], 'fibra': fibra,
            'eleg': r['eleg'], 'eleg_txt': eleg, 'linhas': linhas, 'marca': round(100 / TETO_BARRA, 2),
            'app': [kpis([('Pontuação BSC', nota, lugar), ('Elegível', eleg, f'{r["sub"]} · pesos {fibra}',
                                                           'ok' if r['eleg'] else 'ruim')], f'BSC · {r["nome"]}'),
                    tabela('', [('Indicador', 'txt'), ('Peso', 'num'), ('Projeção', 'num')],
                           [[C(l['rot'], 'nome'), C(l['peso'], 'num'), C(l['pct'], 'at-' + l['cor'] if l['cor'] else 'mut')]
                            for l in linhas])]}


TETO_BARRA = 1.5   # a barra do indicador enche em 150% (o teto que conta na nota)


def d1_fixa_inteira(c):
    """No D-1 (Matinal), a meta do dia da Fixa é arredondada para cima (18/12/2026, item 20): {pilar: conta} ajustado."""
    import math
    x = c.get('fixa')
    if x and x['meta_du']:
        du = math.ceil(x['meta_du'] - 1e-9)
        c['fixa'] = {**x, 'meta_du': du, 'ating_dia': (x['real_dia'] / du) if du else None}
    return c


def _cada_pilar(ctx, res):
    """Como o recorte está em cada pilar: até a data, no mês e no D-1, com quem está melhor e pior."""
    c, d1 = ctx.total(), d1_fixa_inteira(ctx.total(fs_dia=ctx.fs_d1))
    curto = _curtos([r['nome'] for r in res]) if _quem(ctx) == 'cn' else {r['nome']: r['nome'].title() for r in res}
    linhas = []
    for p in TODOS:
        x = c[p]
        com = sorted((r for r in res if r['c'][p]['ating_ate'] is not None), key=lambda r: r['c'][p]['ating_ate'])

        def ponta(r, cls):
            return C(f'{curto[r["nome"]]} {pct(r["c"][p]["ating_ate"])}', cls)
        if not x['meta']:
            linhas.append([C(ROTULO[p], 'nome'), C('-', 'mut'), C(val(p, x['real']), 'num')] + [C('-', 'mut')] * 5
                          + [C(val(p, d1[p]['real_dia']), 'num')] + [C('-', 'mut')] * 3)
            continue
        linhas.append([C(ROTULO[p], 'nome'), C(val(p, x['meta_ate']), 'num'), C(val(p, x['real']), 'num'), P(x['ating_ate']),
                       C(val(p, x['meta']), 'num'), C(val(p, x['falta']), 'num ' + ('desce' if x['falta'] else 'sobe')),
                       C(val(p, x['gap']), 'num forte'), C(val(p, d1[p]['meta_du']), 'num'), C(val(p, d1[p]['real_dia']), 'num'),
                       P(d1[p]['ating_dia']), ponta(com[-1], 'sobe') if com else C('-', 'mut'),
                       ponta(com[0], 'desce') if len(com) > 1 else C('-', 'mut')])
    return tabela('Como está cada pilar', [
        ('Pilar', 'txt'), ('Meta até a data', 'num'), ('Vendido', 'num'), ('% até a data', 'num'), ('Meta do mês', 'num'),
        ('Falta', 'num'), ('Vender por dia', 'num'), ('Meta do D-1', 'num'), ('Vendido no D-1', 'num'), ('% D-1', 'num'),
        ('Melhor', 'num'), ('Pior', 'num')], linhas, larga=True, alinha=True,
        sub=f'D-1 = {ctx.d1:%d/%m}. "Vender por dia" é o que falta para a meta do mês dividido pelos dias úteis que sobram.')


def _mes_do_simulador():
    """O simulador só calcula o mês corrente."""
    from django.utils import timezone
    return timezone.localdate().replace(day=1)


def _comissao(ctx, nivel):
    """({chave: (projeção, de quem)}, nota) da comissão do simulador; None quando não há o que mostrar.
    28/12/2026: a garantida saiu da Matinal a pedido; fica só a projetada.

    No CN é a do vendedor; na loja, a do gerente de vendas dela. Cada um vê aqui o mesmo que vê na tabela do simulador
    (``_scope_rows``): superadmin tudo, coordenador e gerente as lojas deles, consultor só a dele.
    """
    if ctx.quem is None or ctx.cal.inicio != _mes_do_simulador():
        return None
    from simulator.services import ROLE_GERENTE

    from .projecao_comissao import linhas_visiveis
    linhas = linhas_visiveis(ctx.quem)
    if linhas is None:
        return {}, 'A comissão está sendo calculada; aparece aqui em um ou dois minutos.'
    if not linhas:
        return None
    if nivel == 'cn':
        return ({r['id']: (r['projecao'], '') for r in linhas},
                'Comissão projetada do vendedor, pelo simulador: se mantiver o ritmo até o fim do mês.')
    from django.contrib.auth import get_user_model
    da_loja = defaultdict(list)
    for r in linhas:
        if r['role_key'] == ROLE_GERENTE:
            da_loja[r['sector_id']].append(r)
    cargo = {pk: ind.norm(c) for pk, c in get_user_model().objects.filter(pk__in=[r['id'] for rs in da_loja.values() for r in rs])
             .values_list('pk', 'job_title')}

    def ordem(r):   # o gerente de vendas; sem ele, o geral; o operacional por último
        c = cargo.get(r['id'], '')
        return ('GERENTE DE VENDAS' in c, 'OPERACIONAL' not in c, r['projecao'])
    saida = {}
    for chave, setor in ((k, x['setor_id']) for k, x in lojas().items()):
        if da_loja.get(setor):
            r = max(da_loja[setor], key=ordem)
            saida[chave] = (r['projecao'], r['name'])
    return saida, 'Comissão projetada do gerente da loja, pelo simulador: se mantiver o ritmo até o fim do mês.'


def _desempenho(ctx, nivel, res):
    """As três tabelas por CN (ou loja): até a data, no D-1 e os microindicadores."""
    rot = 'CN' if nivel == 'cn' else 'Loja'
    com = [r for r in res if any(r['c'][p]['meta'] for p in TODOS) or any(r['s'][p]['n'] for p in TODOS)]
    d1 = {r['chave']: {**r, 'c': d1_fixa_inteira(dict(r['c']))} for r in ctx.resumo(nivel, fs_dia=ctx.fs_d1)}
    micros = micros_do_mes(ctx, nivel)

    comissao = _comissao(ctx, nivel)

    def dinheiro(r):
        v, quem = comissao[0].get(r['chave'], (None, ''))
        return [C(brl(v) if v is not None else '-', 'num forte' if v is not None else 'mut', titulo=quem)]

    def quadro(titulo, conta_rot, campo, fonte, sub, com_dinheiro=False):
        linhas = []
        for r in com:
            x = fonte(r)['c']
            metas = [p for p in TODOS if x[p]['meta']]
            linhas.append([C(r['nome'], 'nome', titulo=r['sub']),
                           C(f'{sum(1 for p in metas if (x[p][campo] or 0) >= 1)} de {len(metas)}', 'num forte')]
                          + [P(x[p][campo]) for p in TODOS] + (dinheiro(r) if com_dinheiro else []))
        return tabela(titulo, [(rot, 'txt'), (conta_rot, 'num')] + [(ROTULO[p], 'num') for p in TODOS]
                      + ([('Comissão projetada', 'num')] if com_dinheiro else []), linhas, sub=sub, alinha=True)
    lin_m = []
    for r in com:
        tem = micros.get(r['chave'], set())
        todos = len(tem) == len(MICROS_ELEGIVEL)
        lin_m.append([C(r['nome'], 'nome', titulo=r['sub']), C('SIM' if todos else 'NÃO', 'at-ok' if todos else 'at-ruim')]
                     + [C('Vendeu', 'at-ok') if m in tem else C('Zerado', 'at-ruim') for m, _q in MICROS_ELEGIVEL])
    return [quadro('1 · % da meta até a data', 'Na meta', 'ating_ate', lambda r: r,
                   'Acumulado do mês. "-" = sem meta no pilar.' + (f' {comissao[1]}' if comissao else ''), com_dinheiro=bool(comissao)),
            quadro('2 · % da meta no D-1', 'Bateu', 'ating_dia', lambda r: d1[r['chave']],
                   f'O resultado de {ctx.d1:%d/%m} contra a meta de um dia.'),
            tabela('3 · Microindicadores do mês', [(rot, 'txt'), ('Elegível', 'num')] + [(m, 'num') for m, _q in MICROS_ELEGIVEL],
                   lin_m, sub='Elegível = vendeu todos os microindicadores no mês.', alinha=True)]


def p_matinal(ctx, _visao):
    nivel = _quem(ctx)
    res = ctx.resumo(nivel)
    quem = 'CN' if nivel == 'cn' else 'loja'
    bsc = (_bsc_da_loja(ctx) if ctx.rec.loja else
           _tabela_bsc('BSC das lojas', ranking_bsc(ctx, 'loja', res=res if nivel == 'loja' else None), 'PDV', ctx=ctx))
    return ([_cab_du(ctx), secao('BSC', 'a nota da loja' if ctx.rec.loja else 'escolha uma loja no filtro para ver o BSC dela aberto'), bsc,
             secao('Resumo estratégico', 'o que está no ritmo e onde agir primeiro'), resumo_estrategico(ctx, res),
             secao('Atingimento por pilar'), _cada_pilar(ctx, res),
             secao(f'Desempenho por {quem}')] + _desempenho(ctx, nivel, res)
            + [secao('Zerados', 'dias seguidos sem venda')] + p_zerados(ctx, 'corridos', nivel)
            + [secao('Produtividade')] + p_produtividade(ctx, nivel)[:1]
            + [secao('Desafio')] + [desafio_vale_saude(ctx, nivel)])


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


def p_zerados(ctx, visao, nivel=None):
    visao = visao or 'dias'
    nivel = nivel or ('loja' if ctx.ver == 'loja' else 'cn')
    k = ctx.chave(nivel)
    fonte = {'corridos': ctx.fs_60, 'dia': ctx.fs_d1}.get(visao, ctx.fs_mes)
    dias = defaultdict(set)
    for f in fonte:
        ch = k(f)
        if ch is None:
            continue
        dias[(ch, f['pilar'])].add(f['dia'])
        for m in f['micros']:
            dias[(ch, m)].add(f['dia'])
    # Dias sem venda (18/12/2026, item 10): de segunda a sábado (feriado fora), não só os dias úteis.
    dus = [ctx.cal.inicio + timedelta(days=i) for i in range((ctx.ref - ctx.cal.inicio).days + 1)]
    dus = [d for d in dus if d.weekday() < 6 and d not in ind.livres(d.year)]
    colunas_p = TODOS
    colunas_m = [m for m, _r in MICROS]
    eleg = elegivel_zerados(ctx) if nivel == 'cn' else {}

    def cel(ch, chave_p):
        ds = dias.get((ch, chave_p), set())
        if visao == 'dias':
            n = sum(1 for d in dus if d not in ds)
            return C('Sem vendas' if n == len(dus) else num(n), 'num ' + ('at-ruim' if n == len(dus) else ('at-ok' if n == 0 else 'at-atencao')))
        if visao == 'mes':
            return C('Vendeu', 'at-ok') if ds else C('Zerado', 'at-ruim')
        if visao == 'dia':
            return C('Vendeu', 'at-ok') if ds else C('Sem vendas', 'at-ruim')
        n = sequencia_zerada(ds, ctx.ref, ctx.hoje)
        return C(f'{n}d' if n < 60 else '60d+', 'num ' + ('at-ok' if n == 0 else ('at-atencao' if n <= 2 else 'at-ruim')))
    rot = 'CN' if nivel == 'cn' else 'Loja'
    lin_p, lin_m = [], []
    for ch, nome, sub in ctx.membros(nivel):
        base = [C(nome, 'nome', titulo=sub)]
        lin_p.append(base + [cel(ch, p) for p in colunas_p]
                     + ([C('SIM' if eleg.get(ch) else 'NÃO', 'at-ok' if eleg.get(ch) else 'at-ruim')] if nivel == 'cn' else []))
        lin_m.append(base + [cel(ch, m) for m in colunas_m])
    desc = {'dias': f'Dias sem venda no mês, de segunda a sábado ({len(dus)} dias até {ctx.ref:%d/%m})', 'mes': 'Vendeu ou zerou no mês',
            'dia': f'Vendeu ou não em {ctx.d1:%d/%m} (D-1: o dia anterior à data escolhida, sem contar domingo)',
            'corridos': 'Dias seguidos sem venda até a data (domingo não conta)'}[visao]
    if nivel == 'cn':
        desc += ('. Elegível = vendeu no mês Móvel B2B, Vale Saúde, Seguro Residencial, Vivo Easy e Auto Monitoramento, mais a '
                 'Fibra B2B (nas lojas do interior, sem fibra, o Casa 5G).')
    return [tabela('Pilares', [(rot, 'txt')] + [(ROTULO[p], 'num') for p in colunas_p]
                   + ([('Elegível', 'num')] if nivel == 'cn' else []), lin_p, sub=desc, alinha=True),
            tabela('Microindicadores', [(rot, 'txt')] + [(ROTULO_MICRO[m], 'num') for m in colunas_m], lin_m, sub=desc, alinha=True)]


ELEGIVEL_ZERADOS = [('Móvel B2B', {'movel_b2b'}), ('Vale Saúde', {'vale_saude'}), ('Seguro Residencial', {'seguro_residencial'}),
                    ('Vivo Easy', {'easy_anual', 'easy_21'}), ('Auto Monitoramento', {'auto_monitoramento'})]


def elegivel_zerados(ctx):
    """{CN: elegível} da página Zerados (18/12/2026, item 11) — regra própria, não a do BSC: vendeu no mês os 5
    microindicadores de ``ELEGIVEL_ZERADOS`` e a Fibra B2B; na loja do interior (sem fibra), o Casa 5G no lugar dela."""
    L = lojas()
    tem = defaultdict(set)
    for f in ctx.fs_mes:
        if f['vend']:
            tem[f['vend']].update(f['micros'])
    saida = {}
    for uid in ctx.cn_ids:
        loja = ctx.cn_info.get(uid, {}).get('loja', '')
        fibra = 'casa_5g' if L.get(loja, {}).get('sem_fibra') else 'bl_b2b'
        saida[uid] = all(quais & tem[uid] for _r, quais in ELEGIVEL_ZERADOS) and fibra in tem[uid]
    return saida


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
        b = [kpis([('Vendas lançadas', num(len(vendas)), ctx.quando),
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
    from .contestacao_vivogo import chamados
    abertos = chamados({f['venda'] for f in fs})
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
        ch = abertos.get(f['venda'])
        linhas.append({'contestar': {'venda': f['venda'], 'item': f['item'], 'chamado': ch['id'] if ch and ch['aberto'] else ''}, 'cels': [
                       C(f'#{f["venda"]}', 'num'), C(documento(f['cli']), 'num'), f['dia'].strftime('%d/%m'), L.get(f['loja'], {}).get('nome', '—'),
                       nomes.get(f['vend'], {}).get('nome', '—'), C(f['nome'] or '', 'nome'), ROTULO.get(f['pilar'], f['pilar']),
                       C(brl(f['valor'], 2), 'num'), C(rot, cls), ', '.join(c.get('rotulo', '') for c in cs) or '—',
                       ', '.join(c.get('acao', '') for c in cs) or '—',
                       C(brl(v['depois'], 2) if status == 'DIVERGENTE' else '—', 'num'),
                       {**C(f'#{ch["id"]} · {ch["status"]}' if ch else '-', 'num'), 'chamado': ch['id'] if ch else ''}]})
    total = len(linhas)
    return [_filtros_conferencia(), {**tabela(f'Consultar vendas de {tipo} · {total} item(ns)',
                                           [('Nº venda', 'num'), ('CPF/CNPJ', 'num'), ('Data', 'txt'), ('Loja', 'txt'), ('Vendedor', 'txt'),
                                            ('Serviço' if tipo == 'servicos' else 'Produto', 'txt'), ('Pilar', 'txt'),
                                            ('Receita', 'num'), ('Situação', 'txt'), ('Motivo', 'txt'), ('Ação', 'txt'),
                                            ('Receita correta (venda)', 'num'), ('Contestação', 'num')], linhas[:ctx.limite],
                                           sub=f'Mostrando os {ctx.limite} primeiros.' if total > ctx.limite else ''),
                                    'dica': 'Clique na linha para contestar a venda: abre um chamado para a Ilha de Qualidade.'}]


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
        # 15/12/2026: o número da venda abre a linha e o CPF/CNPJ entrou no lugar do "Status D-1".
        base = [C(f'#{f["venda"]}', 'num'), L.get(f['loja'], {}).get('nome', '—'), nomes.get(f['vend'], {}).get('nome', '—'),
                C(f['nome'] or '', 'nome'), f['dia'].strftime('%d/%m/%Y'), ROTULO.get(f['pilar'], f['pilar'])]
        cpf, valor = C(documento(f['cli']), 'num'), C(brl(f['valor'], 2), 'num')
        linhas.append(base + ([cpf, valor] if tipo == 'servicos' else [valor, f['pagamento'] or '—', cpf, f['serial'] or '—']))
    tot = C(brl(sum(f['valor'] for f in fs), 2), 'num forte')
    cols = [('Nº venda', 'num'), ('Filial', 'txt'), ('Vendedor', 'txt'), ('Plano' if tipo == 'servicos' else 'Modelo comercial', 'txt'),
            ('Data da venda', 'txt'), ('Pilar', 'txt')]
    cols += ([('CPF/CNPJ', 'num'), ('Valor', 'num')] if tipo == 'servicos' else
             [('Valor da venda', 'num'), ('Pagamento', 'txt'), ('CPF/CNPJ', 'num'), ('Serial', 'txt')])
    total = [C(num(len({f['venda'] for f in fs})) + ' vendas', 'num'), C('Total', 'nome'), '', '', '', ''] \
        + (['', tot] if tipo == 'servicos' else [tot, '', '', ''])
    extra = {'tipo': 'filtros_extra', 'campos': [{'nome': 'venda', 'rot': 'Nº venda', 'tipo': 'texto'},
                                                 {'nome': 'dia', 'rot': 'Data', 'tipo': 'data'},
                                                 {'nome': 'plano', 'rot': 'Plano' if tipo == 'servicos' else 'Modelo',
                                                  'tipo': 'texto'}]}
    return [extra, tabela(f'Consulta de vendas · {"serviços" if tipo == "servicos" else "produtos"} · {len(linhas)} item(ns)',
                          cols, linhas[:ctx.limite], total=total,
                          sub=f'Mostrando os {ctx.limite} primeiros.' if len(linhas) > ctx.limite else '')]


ATTACH_SUBS = {'Capa', 'Película', 'Carregadores'}   # carregador e cabo caem em "Carregadores"


def vale_attach(f):
    """O item faz o attach (18/12/2026, item 14): capa, película, carregador, cabo ou eletrônico."""
    return (f['pilar'] == 'essenciais' and f['sub'] in ATTACH_SUBS) or f['pilar'] == 'eletronicos'


def p_attach(ctx, visao):
    """Attach por cliente (CPF/CNPJ) no mesmo dia, não por venda: quem leva o aparelho numa venda e a capa noutra conta."""
    visao = visao or 'loja'
    por_venda = defaultdict(list)
    for f in ctx.fs_mes:
        por_venda[(f['cli'], f['dia']) if f['cli'] else ('v', f['venda'])].append(f)
    if visao == 'aparelho':
        def chave(itens):
            return [f['nome'] for f in itens if e_aparelho(f)]
    elif visao == 'geral':
        def chave(itens):
            return [ctx.rec.rotulo()]
    elif visao == 'cn':
        def chave(itens):
            return [ctx.cn_info.get(next(f['vend'] for f in itens if e_aparelho(f)), {}).get('nome', '—')]
    else:
        L = lojas()

        def chave(itens):
            return [L.get(next(f['loja'] for f in itens if e_aparelho(f)), {}).get('nome', '—')]
    agg = defaultdict(lambda: Counter())
    for itens in por_venda.values():
        smart = sum(f['n'] for f in itens if e_aparelho(f))
        if not smart:
            continue
        for k in set(chave(itens)):
            a = agg[k]
            a['smart'] += smart
            a['vendas'] += 1
            if any(vale_attach(f) for f in itens):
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
                   sub='Attach = % dos clientes (CPF/CNPJ) que levaram smartphone e, no mesmo dia, capa, película, carregador, cabo '
                       'ou eletrônico (meta de referência 60%). Alça e outros acessórios aparecem, mas não fazem o attach.',
                   vazio='Nenhum smartphone vendido no mês com estes filtros.', alinha=True)]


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
    """Coordenação → loja → CN na mesma tabela: os CNs ficam fechados e abrem no + da loja (como no Power BI)."""
    if visao == 'servico':
        return _detalhado_servico(ctx)
    pilares = [ctx.pilar] if ctx.pilar in TODOS else TODOS
    L = lojas()
    res = {r['chave']: r for r in ctx.resumo('loja', pilares)}
    resc = {r['chave']: r for r in ctx.resumo('coordenacao', pilares)}
    da_loja = defaultdict(list)
    for r in ctx.resumo('cn', pilares):
        loja = ctx.cn_info[r['chave']]['loja']
        da_loja[loja if loja in res else ''].append(r)
    blocos = [_cab_du(ctx)]
    for p in pilares:
        linhas = []

        def cns(chave, p=p):
            """As linhas dos CNs da loja com meta ou venda no pilar, do maior para o menor % até a data."""
            com = [r for r in da_loja.get(chave, []) if r['s'][p]['n'] or r['c'][p]['meta'] is not None]
            com.sort(key=lambda r: -(r['c'][p]['ating_ate'] if r['c'][p]['ating_ate'] is not None else -1))
            return [{**_linha_det(r['nome'], p, r['c'][p], 'filho cn'), 'pai': f'{p}-{chave or "fora"}',
                     'q': {**ctx.p, 'cn': r['chave']}} for r in com]
        for coord in sorted(resc):
            linhas.append(_linha_det(coord, p, resc[coord]['c'][p], 'grupo'))
            for k in sorted((k for k in res if L[k]['coord'] == coord), key=lambda k: L[k]['nome']):
                filhos = cns(k)
                if res[k]['c'][p]['meta'] is None and not res[k]['c'][p]['real'] and not filhos:
                    continue
                linhas.append({**_linha_det(L[k]['nome'], p, res[k]['c'][p], 'filho'), 'abre': f'{p}-{k}' if filhos else ''})
                linhas += filhos
        soltos = cns('')
        if soltos:   # quem vendeu aqui e está lotado noutro lugar: aparece, mas a venda já está na linha da loja
            linhas.append({'cels': [C('CN DE OUTRO SETOR', 'nome')] + [C('')] * (len(COLS_DET) - 1), 'cls': 'grupo', 'abre': f'{p}-fora'})
            linhas += soltos
        tb = tabela(f'{ROTULO[p]} por loja', [('Coordenação / loja / CN', 'txt')] + COLS_DET[1:], linhas, larga=True, alinha=True,
                    total=_linha_det('Total', p, ctx.total([p])[p], 'total'))
        tb['arvore'] = any(l.get('abre') for l in linhas)
        if ctx.de:
            so_colunas(tb, [0, 4, 5, 6, 7], {4: 'Vendido', 5: 'Meta', 6: '% da meta', 7: 'Falta'})
        tb['aberta'] = bool(ctx.rec.loja or ctx.rec.cn)   # com a loja escolhida, os CNs dela já vêm abertos
        blocos.append(tb)
    return blocos


def detalhado_por_cn(ctx):
    """Cada CN do recorte: o % de todos os pilares numa tabela e, pilar a pilar, dia, até a data, projeção e mês.

    Usado em /vendas/resultado/ (14/12/2026); no Painel Diário os CNs abrem dentro da loja. Clicar no CN abre só ele.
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
        blocos.append(_sem_cifrao(tb) if linhas and p not in EM_QTD else tb)
    return blocos


def _sem_cifrao(tb):
    """28/12/2026: "R$" em 8 colunas não cabia na tela; ele vai para a linha de cima e, em cada valor, para a dica."""
    for linha in [*tb['linhas'], tb['total']]:
        for c in linha['cels']:
            if isinstance(c['v'], str) and 'R$ ' in c['v']:
                c['tit'], c['v'] = c['v'], c['v'].replace('R$ ', '')
    return {**tb, 'sub': 'Valores em reais (R$).'}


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
    tb = tabela('Receita por serviço',
                                 [('Pilar · subpilar · serviço', 'txt'), ('Real do dia', 'num'), ('Volume dia', 'num'),
                                  ('Meta do dia', 'num'), ('Ating. dia', 'num'), ('Real até a data', 'num'),
                                  ('Volume', 'num'), ('Meta até a data', 'num'), ('Ating.', 'num'), ('Faltam', 'num')],
                                 linhas, larga=True, alinha=True)
    return [_cab_du(ctx), so_colunas(tb, [0, 5, 6, 7, 8, 9], {5: 'Vendido', 7: 'Meta'}) if ctx.de else tb]


def p_detalhado_fixas(ctx, visao):
    nivel = 'cn' if visao == 'cn' else 'loja'
    k = ctx.chave(nivel)
    fx = [f for f in ctx.fs_mes if f['pilar'] == 'fixa']
    canceladas = ind.fibras_canceladas(ctx.cal.inicio, ctx.ref)
    agg = defaultdict(Counter)
    rec, rec_canc = defaultdict(float), defaultdict(float)
    rec_tudo = defaultdict(float)    # ticket (item 19): receita com upgrade ÷ todos os itens, upgrade junto
    for f in fx:
        ch = k(f)
        agg[ch][f['sub']] += 1
        agg[ch]['itens'] += 1
        rec_tudo[ch] += f['valor']
        if f['qtd']:
            agg[ch]['altas'] += 1
            if f['b2b']:
                agg[ch]['B2B'] += 1
            rec[ch] += f['valor']
            if f['item'] in canceladas:
                agg[ch]['canc'] += 1
                rec_canc[ch] += f['valor']
    subs = ['Alta BL', 'Portabilidade', 'Alta TV', 'Alta Fixo', 'Upgrade', 'B2B']

    def canc(qtd, valor):
        cls = 'num desce' if qtd else 'num'
        return [C(num(qtd), cls), C(brl(valor), cls)]
    linhas = []
    for ch, nome, sub in ctx.membros(nivel):
        meta = ctx.meta(nivel, ch, 'fixa')
        a = agg.get(ch, Counter())
        if not a and not meta:
            continue
        at = a['altas'] / meta if meta else None
        linhas.append([C(nome, 'nome', titulo=sub)] + [C(num(a[s]) if a[s] else '', 'num') for s in subs]
                      + [C(num(a['altas']), 'num forte'), C(num(meta) if meta else '-', 'num'), P(at),
                         C(brl(rec[ch]), 'num'), C(brl(rec_tudo[ch] / a['itens'], 2) if a['itens'] else '-', 'num')]
                      + canc(a['canc'], rec_canc[ch]))
    t = Counter(f['sub'] for f in fx)
    altas = [f for f in fx if f['qtd']]
    perdidas = [f for f in altas if f['item'] in canceladas]
    meta_t = ctx.rec.meta(ctx.mt, 'fixa')
    total = [C('Total', 'nome')] + [C(num(t[s] if s != 'B2B' else sum(1 for f in altas if f['b2b'])), 'num') for s in subs] \
        + [C(num(len(altas)), 'num forte'), C(num(meta_t) if meta_t else '-', 'num'), P(len(altas) / meta_t if meta_t else None),
           C(brl(sum(f['valor'] for f in altas)), 'num'),
           C(brl(sum(f['valor'] for f in fx) / len(fx), 2) if fx else '-', 'num')] + canc(len(perdidas), sum(f['valor'] for f in perdidas))
    perdida = sum(f['valor'] for f in perdidas)
    resumo = kpis([('Altas no mês', num(len(altas)), f'meta {num(meta_t)}' if meta_t else 'sem meta'),
                   ('Receita das altas', brl(sum(f['valor'] for f in altas))),
                   ('Canceladas', num(len(perdidas)), f'{pct(len(perdidas) / len(altas))} das altas' if altas else '',
                    'ruim' if perdidas else ''),
                   ('Receita cancelada', brl(perdida), 'das altas que foram canceladas', 'ruim' if perdidas else '')], 'Fixa no mês')
    return [_cab_du(ctx), resumo, tabela('Detalhado Fixas', [('CN' if nivel == 'cn' else 'Loja', 'txt')] + [(s, 'num') for s in subs]
                                 + [('Total altas', 'num'), ('Meta', 'num'), ('% meta', 'num'), ('Receita', 'num'),
                                    ('Ticket médio', 'num'), ('Canceladas', 'num'), ('Receita cancelada', 'num')], linhas,
                                 total=total, alinha=True, larga=True,
                                 sub='Upgrade = troca de plano da fibra (não soma na meta). Alta Fixo (voz) também não soma nas altas: '
                                     'o volume é banda larga + TV. Ticket médio = receita com upgrade ÷ todos os itens da Fixa. '
                                     'B2B = cliente com CNPJ. Canceladas = altas '
                                     'que o módulo Fibras (Esteira Vivo) marca como canceladas, achadas pelo número da ordem da '
                                     'venda; continuam dentro do total de altas e da receita. Alta sem número da ordem não dá para '
                                     'conferir.')]


NOVATO_DIAS = 120   # Classificação do HC: entrou nos 120 dias antes do início do mês (18/12/2026, item 21)


def _meta_do_novato(regra):
    """(texto, dica) da meta do CN pela proporção do Quadro de HC (18/12/2026, item 22): 60%, 80%, 100%, P ou sem meta."""
    if regra is None:
        return '100%', 'Meta cheia (nada escolhido no Quadro de HC)'
    if regra.modo == regra.SEM_META:
        return 'Sem meta', 'Sem meta no Quadro de HC'
    if regra.modo == regra.PROPORCIONAL:
        return 'P', regra.rotulo
    return f'{regra.percentual}%', f'Meta de {regra.percentual}% no Quadro de HC'


def _semana(ref):
    """(início, fim, dias) da semana de ``ref`` (segunda até ``ref``) e da semana anterior inteira (segunda a sábado)."""
    seg = ref - timedelta(days=ref.weekday())
    dias = sum(1 for i in range((ref - seg).days + 1) if (seg + timedelta(days=i)).weekday() < 6) or 1
    return (seg, ref, dias), (seg - timedelta(days=7), seg - timedelta(days=2), 6)


def p_novatos(ctx, _visao):
    p = ctx.pilar if ctx.pilar in TODOS else 'movel'
    limite = ctx.cal.inicio - timedelta(days=NOVATO_DIAS)
    atual, passada = _semana(ctx.ref)
    novos = [u for u in ctx.cn_ids if ctx.cn_info[u].get('admissao') and ctx.cn_info[u]['admissao'] >= limite]
    res = {r['chave']: r for r in ctx.resumo('cn', [p])}
    ant = somar(ctx.fs_ant, lambda f: (f['vend'], f['pilar']))
    semanas = defaultdict(lambda: [0.0, 0.0])
    for f in ctx.fs_60:
        if f['pilar'] != p:
            continue
        v = f['qtd'] if p in EM_QTD else f['valor']
        if atual[0] <= f['dia'] <= atual[1]:
            semanas[f['vend']][0] += v
        elif passada[0] <= f['dia'] <= passada[1]:
            semanas[f['vend']][1] += v
    from quadro_hc.servicos import metas_de_consultor
    regras = metas_de_consultor(novos)

    def ticket(sm):
        return sm['valor'] / sm['n'] if sm['n'] else None
    linhas = []
    for u in sorted(novos, key=lambda u: ctx.cn_info[u]['nome']):
        info = ctx.cn_info[u]
        c = res.get(u, {}).get('c', {}).get(p) or conta(0, 0, ctx.meta('cn', u, p), ctx.cal)
        sm = res.get(u, {}).get('s', {}).get(p, VAZIO)
        dias = (ctx.ref - info['admissao']).days
        # Semana × semana (item 23): média por dia da semana atual × da semana passada (segunda a sábado).
        media_a, media_b = semanas[u][0] / atual[2], semanas[u][1] / passada[2]
        # Mês × mês: ticket médio do mês × ticket médio do mês anterior até o mesmo dia.
        t_a, t_b = ticket(sm), ticket(ant.get((u, p), VAZIO))
        meta_txt, dica = _meta_do_novato(regras.get(u))
        linhas.append([C(info['nome'], 'nome'), info['loja_nome'], C(meta_txt, 'num forte', titulo=dica),
                       C(f'{dias} dias', 'num'), C(val(p, c['meta']), 'num'),
                       C(val(p, c['real']), 'num'), C(val(p, c['proj']), 'num'), P(c['proj_pct']), P(c['ating_mes']),
                       V((media_a / media_b - 1) if media_b else None), V((t_a / t_b - 1) if t_a and t_b else None)])
    return [aviso('Visão Novatos', f'CNs que entraram nos {NOVATO_DIAS} dias antes do início do mês (admissão desde '
                  f'{limite:%d/%m/%Y}, a classificação do HC), no pilar {ROTULO[p]}. Troque o pilar no filtro.', 'fa-seedling'),
            tabela(f'Novatos · {ROTULO[p]}', [('Nome', 'txt'), ('Loja', 'txt'), ('Meta', 'num'), ('Tempo de casa', 'num'),
                                              ('Meta mês', 'num'), ('Real até a data', 'num'), ('Projeção', 'num'),
                                              ('Projeção %', 'num'), ('Atingimento mês', 'num'),
                                              ('Semana × semana', 'num'), ('Mês × mês', 'num')], linhas,
                   vazio=f'Nenhum CN admitido desde {limite:%d/%m/%Y} neste recorte.', alinha=True,
                   sub='Meta = a proporção do CN no Quadro de HC: 60%, 80%, 100%, P (proporcional aos dias úteis) ou sem meta. '
                       'Semana × semana = média por dia da semana atual (segunda até a data) contra a da semana passada '
                       '(segunda a sábado). Mês × mês = ticket médio do mês contra o do mês anterior até o mesmo dia.')]


def _vendas_da_ilha(ctx, qual):
    """CRM ou VI: o que a Ilha de Qualidade registrou no mês, separado pelo vendedor da compra no Vivo GO (``ilha.origem``)."""
    from . import ilha
    rot, icone = {'crm': ('CRM', 'fa-address-book'), 'vi': ('VI', 'fa-handshake')}[qual]
    if not ctx.rec.vazio:
        return [aviso(f'Performance {rot}', f'As vendas de {rot} são registradas pelo setor {ilha.SETOR}, não por uma loja. '
                      'Elas aparecem para quem vê a rede, sem filtro de coordenação ou loja.', icone)]
    chave = ilha.loja_da_ilha()
    mes, ant = ([f for f in fs if f['loja'] == chave] for fs in (ctx.fs_mes, ctx.fs_ant))
    de_quem = ilha.origem(mes + ant)
    mes, ant = ([f for f in fs if de_quem[f['venda']][0] == qual] for fs in (mes, ant))
    como = (f'Vendas registradas no portal pelo setor {ilha.SETOR}. '
            + ('São de VI as que, no Vivo GO, estão no nome de um parceiro (IND).' if qual == 'vi' else
               'São de CRM as que, no Vivo GO, não estão no nome de um parceiro (IND).'))
    if not mes:
        return [aviso(f'Performance {rot}', f'{como} Nenhuma até {ctx.ref:%d/%m} neste mês.', icone)]

    def soma(fs):
        return sum(f['valor'] for f in fs)
    n, n_ant = len({f['venda'] for f in mes}), len({f['venda'] for f in ant})
    por = defaultdict(list)
    for f in mes:
        por[de_quem[f['venda']][1]].append(f)
    quem = 'Parceiro' if qual == 'vi' else 'Vendedor no Vivo GO'
    pilares = [p for p in TODOS + ['simcard', 'outros'] if any(f['pilar'] == p for f in mes)]
    nomes = [k for k in por if k != ilha.SEM_PAR]
    sem = len({f['venda'] for f in por.get(ilha.SEM_PAR, [])})
    cartoes = [('Vendas', num(n), f'{num(n_ant)} no mês anterior até o mesmo dia'),
               ('Receita', brl(soma(mes)), f'{brl(soma(ant))} no mês anterior até o mesmo dia'),
               ('Receita por venda', brl(soma(mes) / n)), ('Parceiros' if qual == 'vi' else 'Vendedores', num(len(nomes)), 'com venda no mês')]
    if qual == 'crm':
        cartoes.append((ilha.SEM_PAR, num(sem), f'sem compra do cliente a até {ilha.JANELA} dias', 'atencao' if sem else ''))

    def linha(nome, fs, cls='nome'):
        vs = len({f['venda'] for f in fs})
        return [C(nome, cls), C(num(vs), 'num forte')] + [C(num(q) if (q := sum(f['n'] for f in fs if f['pilar'] == p)) else '', 'num') for p in pilares] \
            + [C(brl(soma(fs)), 'num'), C(brl(soma(fs) / vs), 'num'), C(max(f['dia'] for f in fs).strftime('%d/%m'), 'num')]
    ordem = sorted(por.items(), key=lambda i: (i[0] == ilha.SEM_PAR, -len({f['venda'] for f in i[1]}), i[0]))
    itens = defaultdict(list)
    for f in mes:
        itens[(ROTULO.get(f['pilar'], f['pilar']), f['nome'] or '-')].append(f)
    return [kpis(cartoes, f'Performance {rot} · {ctx.quando}'),
            tabela(f'{rot} por {quem[0].lower() + quem[1:]}', [(quem, 'txt'), ('Vendas', 'num')] + [(ROTULO.get(p, p), 'num') for p in pilares]
                   + [('Receita', 'num'), ('Receita por venda', 'num'), ('Última venda', 'num')], [linha(k, fs) for k, fs in ordem],
                   total=linha('Total', mes), alinha=True, sub=f'{como} Nos pilares, a quantidade de itens.'),
            tabela(f'{rot} por serviço ou produto', [('Item', 'txt'), ('Pilar', 'txt'), ('Itens', 'num'), ('Receita', 'num')],
                   [[C(nome, 'nome'), pil, C(num(sum(f['n'] for f in fs)), 'num'), C(brl(soma(fs)), 'num')]
                    for (pil, nome), fs in sorted(itens.items(), key=lambda i: -soma(i[1]))], alinha=True)]


def p_operacoes(ctx, visao):
    visao = visao or 'rfm'
    if visao in ('crm', 'vi'):
        return _vendas_da_ilha(ctx, visao)
    fs = ctx.rec.filtrar(ind.fatos(ctx.ref - timedelta(days=RFM_JANELA), ctx.ref))
    cli = defaultdict(lambda: {'ult': None, 'vendas': set(), 'valor': 0.0, 'loja': ''})
    for f in fs:
        if not f['cli']:
            continue
        c = cli[f['cli']]
        c['ult'] = max(c['ult'] or f['dia'], f['dia'])
        c['vendas'].add(f['venda'])
        c['valor'] += f['valor']
        c['loja'] = f['loja']
    L = lojas()
    agg = defaultdict(Counter)
    val_seg = Counter()
    for c in cli.values():
        sg = segmento_rfm((ctx.ref - c['ult']).days, len(c['vendas']))
        agg[c['loja']][sg] += 1
        agg['__tot'][sg] += 1
        val_seg[sg] += c['valor']
    segs = [s_ for s_, _d in RFM_SEGMENTOS]
    linhas = [[C(L.get(l, {}).get('nome', '—'), 'nome')] + [C(num(a[s_]) if a[s_] else '', 'num') for s_ in segs]
              + [C(num(sum(a.values())), 'num forte')] for l, a in sorted(agg.items()) if l != '__tot']
    t = agg['__tot']
    return [kpis([(s_, num(t[s_]), brl(val_seg[s_])) for s_ in segs]),
            tabela('RFM dos clientes por loja', [('Loja', 'txt')] + [(s_, 'num', d) for s_, d in RFM_SEGMENTOS]
                   + [('Clientes', 'num')], linhas, larga=True,
                   total=[C('Total', 'nome')] + [C(num(t[s_]), 'num') for s_ in segs] + [C(num(sum(t.values())), 'num forte')],
                   sub='11 segmentos pela recência (dias desde a última compra, em faixas de 120, 300, 480 e 720 dias) e pela '
                       'frequência (nº de vendas). Só contagens: nenhum dado de cliente aparece.')]


# RFM (18/12/2026, item 24): nota de recência de 5 (até 120 dias) a 1 (mais de 720) e de frequência de 1 (1 compra) a 5
# (6 ou mais); os 11 segmentos do modelo RFM clássico.
RFM_FAIXAS = (120, 300, 480, 720)
RFM_JANELA = 900
RFM_SEGMENTOS = [
    ('Campeões', 'compraram há pouco e compram muito'), ('Fiéis', 'compram sempre'),
    ('Potenciais fiéis', 'recentes, com algumas compras'), ('Recentes', 'primeira compra há pouco'),
    ('Promissores', 'compra recente, ainda uma só'), ('Precisam de atenção', 'no meio do caminho'),
    ('Quase dormindo', 'esfriando, poucas compras'), ('Em risco', 'compravam bastante e sumiram'),
    ('Não pode perder', 'compravam muito e sumiram há tempo'), ('Hibernando', 'pouca compra, há muito tempo'),
    ('Perdidos', 'uma compra, há mais de 720 dias'),
]


def _nota_r(dias):
    return 5 - sum(1 for f in RFM_FAIXAS if dias > f)


def _nota_f(n):
    return 1 if n <= 1 else (2 if n == 2 else (3 if n == 3 else (4 if n <= 5 else 5)))


def segmento_rfm(dias, compras):
    """O segmento RFM pela recência (dias desde a última compra) e frequência (nº de vendas)."""
    r, f = _nota_r(dias), _nota_f(compras)
    if r == 5 and f >= 4 or r == 4 and f == 5:
        return 'Campeões'
    if r >= 3 and f >= 4:
        return 'Fiéis'
    if r >= 4 and f >= 2:
        return 'Potenciais fiéis'
    if r == 5:
        return 'Recentes'
    if r == 4:
        return 'Promissores'
    if r == 3 and f == 3:
        return 'Precisam de atenção'
    if r == 3:
        return 'Quase dormindo'
    if f == 5:
        return 'Não pode perder'
    if f >= 3:
        return 'Em risco'
    if r == 2:
        return 'Hibernando'
    return 'Perdidos'


PAGINA_FN = {
    'home': p_home, 'resultados': p_resultados, 'evolutivo': p_evolutivo, 'historico': p_historico,
    'produtividade': p_produtividade, 'bsc': p_bsc, 'matinal': p_matinal, 'zerados': p_zerados,
    'conferencia': p_conferencia, 'consultar': p_consultar, 'attach': p_attach,
    'detalhado': p_detalhado, 'detalhado-fixas': p_detalhado_fixas, 'novatos': p_novatos, 'operacoes': p_operacoes,
}
# Filtros que cada página mostra (além da data).
FILTROS = {
    'home': ['coord', 'loja', 'cn'], 'resultados': ['coord', 'loja', 'cn'], 'evolutivo': ['coord', 'loja', 'cn', 'pilar', 'periodo'],
    'historico': ['coord', 'loja', 'cn'], 'produtividade': ['coord', 'loja'], 'bsc': ['coord', 'loja', 'classe'],
    'matinal': ['coord', 'loja'], 'zerados': ['coord', 'loja'], 'conferencia': ['coord', 'loja', 'cn', 'pilar'],
    'consultar': ['coord', 'loja', 'cn', 'pilar'], 'attach': ['coord', 'loja', 'cn'],
    'detalhado': ['coord', 'loja', 'cn', 'pilar'], 'detalhado-fixas': ['coord', 'loja'], 'novatos': ['coord', 'loja', 'pilar'],
    'operacoes': ['coord', 'loja'],
}
# Páginas que aceitam o filtro "De – até" (22/12/2026). As outras têm o próprio tempo: mês a mês, a semana, o D-1 da reunião.
COM_PERIODO = {'home', 'resultados', 'produtividade', 'bsc', 'zerados', 'conferencia', 'consultar', 'attach', 'detalhado',
               'detalhado-fixas'}
_NO_PERIODO = [(re.compile(r'\bmês\b(?! anterior)'), 'período'), (re.compile(r' até a data\b'), ' no período')]


def dizer_periodo(x):
    """Com "De – até", os textos dos blocos dizem "período" no lugar de "mês" (menos o conteúdo das linhas das tabelas)."""
    if isinstance(x, str):
        if hasattr(x, '__html__'):   # svg pronto
            return x
        for er, novo in _NO_PERIODO:
            x = er.sub(novo, x)
        return x
    if isinstance(x, dict):
        if x.get('tipo') == 'home':
            return x
        return {k: v if k in ('linhas', 'total', 'q', 'href') and x.get('tipo') == 'tabela' or k in ('q', 'href') else dizer_periodo(v)
                for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return type(x)(dizer_periodo(v) for v in x)
    return x
