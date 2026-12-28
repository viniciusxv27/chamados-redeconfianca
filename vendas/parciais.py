"""Páginas das Parciais (/vendas/parciais/) — o espelho do parciais.redeconfianca.com.br, em D0.

A régua das Parciais é o dia: a "meta do dia" de cada loja é o que falta para a meta do mês dividido pelos
dias úteis que sobram contando hoje (o que a loja não fez ontem entra na meta de hoje). O Campeonato usa a
meta DU inicial (meta do mês ÷ dias úteis do mês), travada.
"""
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import cached_property

from . import indicadores as ind
from .indicadores import EM_QTD, PRODUTOS, ROTULO, SERVICOS, VAZIO, lojas, pessoas, real_de, somar
from .painel import TODOS, Ctx, sequencia_zerada
from .painel_ui import C, P, V, aviso, brl, donuts, grade, kpis, num, tabela, val

PAGINAS = [('indicadores', 'Resultados e Indicadores', 'fa-chart-column'), ('metas', 'Metas', 'fa-bullseye'),
           ('vendedor', 'Parcial por Vendedor', 'fa-user'), ('coordenador', 'Parcial por Coordenador', 'fa-sitemap'),
           ('gerentes', 'Gerentes', 'fa-user-tie')]
# A linha de baixo de cada página no menu das Parciais (18/12/2026, como no site antigo das Parciais).
SUB_PAGINA = {'indicadores': 'Desempenho do dia por pilar', 'metas': 'Acumulado do mês e PDV foco',
              'vendedor': 'Consultores (CN)', 'coordenador': 'Visão por carteira', 'gerentes': 'Parcial por loja'}
# 22/12/2026: Microindicadores, BSC D0 e Dias Zerados saíram a pedido (o BSC do mês segue no Painel Diário).
# 28/12/2026: a Meta Dia voltou, igual à do painel externo, e ganhou a Regressiva (meta do mês − real até a data).
ABAS = [('resultados', 'Resultados'), ('banda-larga', 'Banda Larga'), ('meta-dia', 'Meta Dia'), ('regressiva', 'Regressiva'),
        ('ranking', 'Ranking'), ('ppl', 'PPL'), ('campeonato', 'Campeonato')]
ABAS_META = ('meta-dia', 'regressiva')
VER_META = [('consolidado', 'Consolidado'), ('loja', 'Por loja'), ('cn', 'Por CN')]
DETALHE = {  # o que abre embaixo de cada pilar no detalhe do vendedor/loja
    'movel': ['Pós', 'Controle', 'Empresas'], 'fixa': ['Alta BL', 'Portabilidade', 'Alta TV', 'Alta Fixo', 'Upgrade'],
    'seguros': ['Celular', 'Residencial'], 'essenciais': ['Película', 'Capa', 'Alça', 'Carregadores', 'Outros'],
}


class PCtx(Ctx):
    def __init__(self, *args, base=None, foco=True, **kw):
        super().__init__(*args, **kw)
        # ``base``: o recorte do cargo de quem olha (28/12/2026; vazio = a rede). ``foco``: se cabe o PDV Foco.
        self.base, self.foco = base or ind.Recorte(), foco

    # ---- as linhas das tabelas: uma por loja; com um vendedor escolhido no filtro, uma só, a dele ----
    @property
    def nivel(self):
        return 'cn' if self.rec.cn else 'loja'

    @property
    def quem_rot(self):
        return 'CN' if self.rec.cn else 'Loja'

    @cached_property
    def chaves(self):
        return [self.rec.cn] if self.rec.cn else self.lojas_rec

    def _k(self, f):
        return f['vend' if self.rec.cn else 'loja']

    def nome_linha(self, k):
        return self.cn_info[k]['nome'] if self.rec.cn else lojas()[k]['nome']

    def coord_linha(self, k):
        return self.cn_info[k]['coord'] if self.rec.cn else lojas()[k]['coord']

    def hc_linha(self, k):
        return 1 if self.rec.cn else self.mt['hc'].get(k, 0)

    def meta_du(self, k, p):
        """A meta do mês ÷ dias úteis do mês, travada (a do Campeonato)."""
        meta = self.mt[self.nivel].get((k, p))
        return meta / self.cal.total if meta is not None and self.cal.total else None

    @cached_property
    def ate_ontem(self):
        """{(loja, pilar): soma} e {(cn, pilar): soma} do mês antes da data."""
        antes = [f for f in self.fs_mes if f['dia'] < self.ref]
        return (somar(antes, lambda f: (f['loja'], f['pilar'])), somar(antes, lambda f: (f['vend'], f['pilar'])))

    def meta_dia(self, nivel, chave, p):
        """Falta para a meta do mês ÷ dias úteis que sobram contando hoje."""
        if nivel == 'cn':
            meta = self.mt['cn'].get((chave, p))
            real = real_de(self.ate_ontem[1].get((chave, p), VAZIO), p)
        else:
            meta = self.mt['loja'].get((chave, p))
            real = real_de(self.ate_ontem[0].get((chave, p), VAZIO), p)
        if meta is None:
            return None
        return max(0.0, meta - real) / self.cal.restantes_com_hoje

    def meta_dia_lojas(self, ls, p):
        vs = [self.meta_dia('loja', l, p) for l in ls]
        vs = [v for v in vs if v is not None]
        return sum(vs) if vs else None

    def meta_dia_rec(self, p):
        if self.rec.cn:
            return self.meta_dia('cn', self.rec.cn, p)
        return self.meta_dia_lojas(self.lojas_rec, p)

    @cached_property
    def dia_loja(self):
        return somar(self.fs_dia, lambda f: (self._k(f), f['pilar']))

    @cached_property
    def semana_passada(self):
        d = self.ref - timedelta(days=7)
        return somar([f for f in self.fs_60 if f['dia'] == d], lambda f: (self._k(f), f['pilar']))

    @cached_property
    def media_mes(self):
        """Média por dia útil do mês antes de hoje (base do D0 × M0)."""
        dus = max(1, sum(1 for d in self.cal.dus if d < self.ref))
        s = self.ate_ontem[1 if self.rec.cn else 0]
        return {k: {'valor': v['valor'] / dus, 'qtd': v['qtd'] / dus, 'n': v['n'] / dus} for k, v in s.items()}

    @cached_property
    def dias_com_venda(self):
        d = defaultdict(set)
        for f in self.fs_60:
            d[(self._k(f), f['pilar'])].add(f['dia'])
        return d


def _var(a, b):
    return (a / b - 1) if b else None


# =============================================================================================
# Resultados e Indicadores
# =============================================================================================
def a_resultados(ctx):
    ls = ctx.chaves
    real_dia = somar(ctx.fs_dia)
    rosas, na_meta = [], 0
    for p in TODOS:
        md = ctx.meta_dia_rec(p)
        r = real_de(real_dia.get(p, VAZIO), p)
        at = (r / md) if md else (1.0 if md == 0 else None)
        if at is not None and at >= 1:
            na_meta += 1
        rosas.append((ROTULO[p], at, f'{val(p, r)} de {val(p, md)}',
                      {'ancora': f'pilar-{p}', 'real': val(p, r), 'meta': val(p, md)}))
    blocos = [donuts(f'Visão geral do dia · {na_meta}/7 na meta', rosas, sub=f'{ctx.rec.rotulo()} · {ctx.ref:%d/%m/%Y}',
                     selo=f'{na_meta}/7 na meta', titulo_tela='Visão geral do dia')]
    for p in TODOS:
        linhas = []
        dados = []
        for l in ls:
            md = ctx.meta_dia(ctx.nivel, l, p)
            r = real_de(ctx.dia_loja.get((l, p), VAZIO), p)
            if md is None and not r:
                continue
            at = (r / md) if md else None
            z = sequencia_zerada(ctx.dias_com_venda.get((l, p), set()), ctx.ref, ctx.hoje)
            d7 = real_de(ctx.semana_passada.get((l, p), VAZIO), p)
            m0 = real_de(ctx.media_mes.get((l, p), VAZIO), p)
            dados.append((at if at is not None else -1, l, r, md, z, d7, m0))
        dados.sort(key=lambda x: -x[0])
        for rank, (at, l, r, md, z, d7, m0) in enumerate(dados, 1):
            linhas.append([C(ctx.nome_linha(l), 'nome', titulo=ctx.coord_linha(l)), C(f'{rank}º', 'pos'), C(val(p, r), 'num'),
                           C(val(p, md), 'num gap' if md and r < md else 'num'),
                           C(val(p, r - (md or 0)), 'num ' + ('sobe' if r >= (md or 0) else 'desce')),
                           P(at if at >= 0 else None),
                           C(f'{z}d zerado' if z else '', 'zer ' + ('at-ruim' if z >= 3 else ('at-atencao' if z else ''))),
                           V(_var(r, d7)), V(_var(r, m0))])
        md_t = ctx.meta_dia_rec(p)
        r_t = real_de(real_dia.get(p, VAZIO), p)
        coord = defaultdict(lambda: [0.0, 0.0])
        for l in ls:
            coord[ctx.coord_linha(l)][0] += real_de(ctx.dia_loja.get((l, p), VAZIO), p)
            coord[ctx.coord_linha(l)][1] += ctx.meta_dia(ctx.nivel, l, p) or 0
        lin_c = [[C(c, 'nome'), C(val(p, v[0]), 'num'), C(val(p, v[1]), 'num'), P(v[0] / v[1] if v[1] else None)]
                 for c, v in sorted(coord.items())]
        blocos.append(grade([
            tabela(ROTULO[p], [(ctx.quem_rot, 'txt'), ('Rank', 'txt'), ('Realizado', 'num'), ('Meta', 'num'), ('Diferença', 'num'),
                               ('%', 'num'), ('Zerado', 'txt'), ('D0 × D-7', 'num'), ('D0 × M0', 'num')], linhas,
                   total=[C('Total', 'nome'), '', C(val(p, r_t), 'num'), C(val(p, md_t), 'num'),
                          C(val(p, r_t - (md_t or 0)), 'num'), P(r_t / md_t if md_t else None), '', '', ''], id=f'pilar-{p}',
                   sub='Meta do dia = falta para a meta do mês ÷ dias úteis restantes (com hoje). D-7: mesmo dia da semana '
                       'passada. M0: média por dia útil do mês.'),
            tabela('Por coordenação', [('Coordenação', 'txt'), ('Realizado', 'num'), ('Meta', 'num'), ('%', 'num')], lin_c,
                   total=[C('Rede' if ctx.rec.vazio else ctx.rec.rotulo(), 'nome'), C(val(p, r_t), 'num'),
                          C(val(p, md_t), 'num'), P(r_t / md_t if md_t else None)])], cols=0))
    return blocos


def a_banda_larga(ctx):
    L = lojas()
    bl = [f for f in ctx.fs_dia if f['pilar'] == 'fixa' and (f['bl'] or f['tv'])]
    d7 = ctx.ref - timedelta(days=7)
    bl7 = Counter(ctx._k(f) for f in ctx.fs_60 if f['dia'] == d7 and f['pilar'] == 'fixa' and f['bl'])
    dus_antes = max(1, sum(1 for d in ctx.cal.dus if d < ctx.ref))
    blm = Counter(ctx._k(f) for f in ctx.fs_mes if f['dia'] < ctx.ref and f['pilar'] == 'fixa' and f['bl'])
    hoje_bl = Counter(ctx._k(f) for f in bl if f['bl'])
    hoje_tv = Counter(ctx._k(f) for f in bl if f['tv'])
    linhas, por_coord = [], defaultdict(lambda: Counter())
    for l in sorted(ctx.chaves, key=lambda l: (ctx.coord_linha(l), -hoje_bl[l], ctx.nome_linha(l))):
        hc = ctx.hc_linha(l)
        md = ctx.meta_dia(ctx.nivel, l, 'fixa')
        linhas.append([C(ctx.nome_linha(l), 'nome', titulo=ctx.coord_linha(l)), C(num(hoje_bl[l]), 'num forte'), C(num(hoje_tv[l]), 'num'),
                       V(_var(hoje_bl[l], bl7[l])), V(_var(hoje_bl[l], blm[l] / dus_antes)), C(num(md, 1) if md is not None else '—', 'num'),
                       C(num(hc), 'num'), C(num(hoje_bl[l] / hc, 2) if hc else '—', 'num')])
        c = por_coord[ctx.coord_linha(l)]
        c['bl'] += hoje_bl[l]
        c['tv'] += hoje_tv[l]
        c['hc'] += hc
        c['meta'] += md or 0
    lin_c = [[C(k, 'nome'), C(num(c['bl']), 'num forte'), C(num(c['tv']), 'num'), C(num(c['meta'], 1), 'num'), C(num(c['hc']), 'num'),
              C(num(c['bl'] / c['hc'], 2) if c['hc'] else '—', 'num')] for k, c in sorted(por_coord.items())]
    tbl, ttv = sum(hoje_bl.values()), sum(hoje_tv.values())
    thc = sum(c['hc'] for c in por_coord.values())
    nomes = pessoas({f['vend'] for f in bl})
    acel = [[C(L.get(f['loja'], {}).get('nome', '—'), 'nome'), f'{f["dia"]:%d/%m} {f["hora"]}', nomes.get(f['vend'], {}).get('nome', '—'),
             'TV' if f['tv'] else 'BL'] for f in sorted(bl, key=lambda f: f['hora'], reverse=True)]
    return [kpis([('Banda larga hoje', num(tbl), ctx.rec.rotulo()), ('TV hoje', num(ttv)),
                  ('Meta do dia (Fixa)', num(ctx.meta_dia_rec('fixa'), 1) if ctx.meta_dia_rec('fixa') is not None else '—'),
                  ('Produtividade', num(tbl / thc, 2) if thc else '—', f'{thc} CNs')]),
            tabela('DESAFIO BL', [(ctx.quem_rot, 'txt'), ('BL', 'num'), ('TV', 'num'), ('D0 × D-7', 'num'), ('D0 × M0', 'num'),
                                  ('Meta', 'num'), ('HC', 'num'), ('Produtividade', 'num')], linhas,
                   total=[C('REDE' if ctx.rec.vazio else ctx.rec.rotulo(), 'nome'), C(num(tbl), 'num forte'), C(num(ttv), 'num'),
                          '', '', C(num(sum(c['meta'] for c in por_coord.values()), 1), 'num'), C(num(thc), 'num'),
                          C(num(tbl / thc, 2) if thc else '—', 'num')]),
            tabela('Por coordenação', [('Coordenação', 'txt'), ('BL', 'num'), ('TV', 'num'), ('Meta', 'num'), ('HC', 'num'),
                                       ('Produtividade', 'num')], lin_c),
            tabela('Quem já está acelerando!!!', [('Loja', 'txt'), ('Data:hora', 'txt'), ('Vendedor', 'txt'), ('', 'txt')], acel,
                   vazio='Nenhuma banda larga vendida hoje ainda.')]


def _data(txt, padrao):
    try:
        return date.fromisoformat(txt)
    except (TypeError, ValueError):
        return padrao


def a_ranking(ctx):
    rapido = ctx.p.get('rapido') or ''
    if rapido == 'dia':
        de = ate = ctx.ref
    elif rapido == '7':
        de, ate = ctx.ref - timedelta(days=6), ctx.ref
    elif rapido == 'mes':
        de, ate = ctx.cal.inicio, ctx.ref
    else:
        de = _data(ctx.p.get('de'), ctx.ref)
        ate = _data(ctx.p.get('ate'), ctx.ref)
    if de > ate:
        de, ate = ate, de
    if (ate - de).days > 92:
        de = ate - timedelta(days=92)
    p = ctx.pilar if ctx.pilar in TODOS else ''
    fs = ctx.rec.filtrar(ind.fatos(de, ate))
    tot_p = sum(f['valor'] for f in fs if f['pilar'] in PRODUTOS + ['simcard'])
    tot_s = sum(f['valor'] for f in fs if f['pilar'] in SERVICOS)
    tot_f = sum(f['qtd'] for f in fs if f['pilar'] == 'fixa')
    if p:
        fs = [f for f in fs if f['pilar'] == p]
    s = somar(fs, lambda f: f['vend'] or None)
    nomes = pessoas(list(s))
    L = lojas()
    rk = sorted(s.items(), key=lambda i: -(i[1]['qtd'] if p in EM_QTD else i[1]['valor']))
    linhas = [{'cels': [C(f'{i}º', 'pos'), C(nomes.get(u, {}).get('nome', '—'), 'nome'),
                        L.get(nomes.get(u, {}).get('loja', ''), {}).get('nome', '—'),
                        C(val(p, x['qtd']) if p in EM_QTD else brl(x['valor']), 'num forte'), C(num(len(x['vendas'])), 'num')],
               'cls': 'top' if i <= 3 else ''} for i, (u, x) in enumerate(rk, 1)]
    por_loja = sorted(somar(fs, lambda f: f['loja'] or None).items(), key=lambda i: -(i[1]['qtd'] if p in EM_QTD else i[1]['valor']))
    lin_l = [{'cels': [C(f'{i}º', 'pos'), C(L.get(k, {}).get('nome', '—'), 'nome'),
                       C(val(p, x['qtd']) if p in EM_QTD else brl(x['valor']), 'num forte'), C(num(len(x['vendas'])), 'num')],
              'cls': 'top' if i <= 3 else ''} for i, (k, x) in enumerate(por_loja, 1)]
    q = {k: v for k, v in ctx.p.items() if k not in ('rapido', 'de', 'ate')}
    chips = {'tipo': 'chips', 'itens': [{'rot': r, 'ativo': rapido == k, 'q': {**q, 'rapido': k}}
                                        for k, r in (('dia', 'Dia'), ('7', 'Últimos 7 dias'), ('mes', 'Mês até a data'))]}
    extra = {'tipo': 'filtros_extra', 'campos': [{'nome': 'de', 'rot': 'Dia inicial', 'tipo': 'data', 'valor': de.isoformat()},
                                                 {'nome': 'ate', 'rot': 'Dia final', 'tipo': 'data', 'valor': ate.isoformat()}]}
    return [extra, chips, kpis([('Produtos', brl(tot_p), f'{de:%d/%m} a {ate:%d/%m}'), ('Serviços', brl(tot_s)),
                                ('Fixa', num(tot_f), 'altas')]),
            tabela(f'Ranking de lojas · {ROTULO.get(p, "todos os pilares")}', [('#', 'txt'), ('Loja', 'txt'),
                                                                               ('Quantidade' if p in EM_QTD else 'Receita', 'num'),
                                                                               ('Vendas', 'num')], lin_l),
            tabela(f'Ranking de vendedores · {ROTULO.get(p, "todos os pilares")}', [('#', 'txt'), ('Vendedor', 'txt'),
                                                                                   ('Loja', 'txt'),
                                                                                   ('Quantidade' if p in EM_QTD else 'Receita', 'num'),
                                                                                   ('Vendas', 'num')], linhas)]


def a_ppl(_ctx):
    return [aviso('PPL', 'Nenhuma planilha de PPL foi carregada no portal. Quando houver, o acompanhamento aparece aqui.',
                  'fa-file-excel')]


def a_campeonato(ctx):
    linhas, detalhe = [], []
    for l in ctx.chaves:
        cels, gols = [], 0
        for p in TODOS:
            mdu = ctx.meta_du(l, p) or None
            r = real_de(ctx.dia_loja.get((l, p), VAZIO), p)
            gol = mdu is not None and r >= mdu and mdu > 0
            gols += gol
            cels.append(C('⚽ GOLL!!' if gol else f'{val(p, r)} / {val(p, mdu)}',
                          'at-ok forte' if gol else ('mut' if mdu is None else ''), titulo=f'Faltando {val(p, max(0.0, (mdu or 0) - r))}'))
            if len(ctx.chaves) == 1:
                detalhe.append([C(ROTULO[p], 'nome'), C(val(p, mdu), 'num'), C(val(p, r), 'num'),
                                C(val(p, max(0.0, (mdu or 0) - r)), 'num'), C('⚽ GOLL!!' if gol else '', 'at-ok forte')])
        if all(ctx.meta_du(l, p) is None for p in TODOS):
            continue
        linhas.append((gols, ctx.nome_linha(l), cels))
    linhas.sort(key=lambda x: (-x[0], x[1]))
    tab = tabela('Campeonato do dia', [('#', 'txt'), (ctx.quem_rot, 'txt'), ('Gols', 'num')] + [(ROTULO[p], 'num') for p in TODOS],
                 [{'cels': [C(f'{i}º', 'pos'), C(n, 'nome'), C(str(g), 'num forte')] + c, 'cls': 'top' if i <= 3 and g else ''}
                  for i, (g, n, c) in enumerate(linhas, 1)],
                 sub=f'Meta DU inicial (meta do mês ÷ {ctx.cal.total} dias úteis), travada. Gol = realizado do dia ≥ meta DU.')
    b = [tab]
    if detalhe:
        b.insert(0, tabela(f'{ctx.nome_linha(ctx.chaves[0])} · pilares', [('Pilar', 'txt'), ('Meta DU', 'num'), ('Realizado', 'num'),
                                                                        ('Faltando', 'num'), ('', 'txt')], detalhe))
    return b


# ---- Meta Dia e Regressiva: o mesmo quadro com duas contas (28/12/2026) -------------------------------------------------
def quadro_meta(ctx, regressiva=False):
    """O quadro das duas abas, em números; a web (``parciais_tela``), o PDF e o app só desenham.

    Meta Dia: a meta do dia, o vendido no dia e a diferença. Regressiva: a meta do mês, o vendido até a data e a
    diferença. ``falta`` é sempre meta − real: negativa quando passou, como no painel externo. ``ver``: um pilar por
    linha (consolidado), ou as lojas / os consultores no pilar escolhido, de quem mais falta para quem já bateu.
    """
    ver = ctx.p.get('ver')
    # com um vendedor no filtro só existe a visão dele
    ver = ver if ver in dict(VER_META) and not ctx.rec.cn else 'consolidado'
    fs = ctx.fs_mes if regressiva else ctx.fs_dia

    def linha(nome, meta, real, **mais):
        falta = meta - real if meta is not None else None
        return {'nome': nome, 'meta': meta, 'real': real, 'falta': falta, 'ok': falta is not None and falta < .005,
                'pct': real / meta if meta else None, 'sub': '', **mais}
    b = {'linhas': [], 'ver': ver, 'pilar': '', 'loja': '', 'total': None, 'regressiva': regressiva, 'restam': ctx.cal.restantes,
         'decorridos': ctx.cal.decorridos, 'dias': ctx.cal.total}
    if ver == 'consolidado':
        s = somar(fs)
        for p in TODOS:
            do_mes = ctx.rec.meta(ctx.mt, p) or None
            b['linhas'].append(linha(ROTULO[p], do_mes if regressiva or do_mes is None else ctx.meta_dia_rec(p), real_de(s.get(p, VAZIO), p), p=p))
        return b
    p = b['pilar'] = ctx.pilar if ctx.pilar in TODOS else TODOS[0]
    k = ctx.chave(ver)
    s = somar([f for f in fs if f['pilar'] == p], k)
    if ver == 'cn' and ctx.p.get('loja') in ctx.lojas_rec:
        b['loja'] = ctx.p['loja']
    linhas = []
    for chave, nome, sub in ctx.membros(ver):
        if b['loja'] and ctx.cn_info[chave]['loja'] != b['loja']:
            continue
        # meta do mês zerada (férias, afastamento) é não ter meta, não é meta batida
        do_mes = ctx.meta(ver, chave, p) or None
        meta = do_mes if regressiva or do_mes is None else ctx.meta_dia(ver, chave, p)
        real = real_de(s.get(chave, VAZIO), p)
        if meta is None and not real:
            continue
        linhas.append(linha(nome, meta, real, p=p, chave=chave, sub=sub if ver == 'cn' and not b['loja'] else ''))
    b['linhas'] = sorted(linhas, key=lambda x: (x['falta'] is None, -(x['falta'] or 0), x['nome']))
    metas = [x['meta'] for x in linhas if x['meta'] is not None]
    if linhas:
        b['total'] = linha('Total', sum(metas) if metas else None, sum(x['real'] for x in linhas), p=p)
    return b


def titulos_meta(b):
    """(título, coluna da meta, coluna do real, coluna da diferença) do quadro."""
    return (('Regressiva', 'Meta mês', 'Real até a data', 'Regressiva') if b['regressiva']
            else ('Meta Dia', 'Meta', 'Realizado', 'Faltando'))


def a_meta(ctx, regressiva=False):
    b = quadro_meta(ctx, regressiva)
    q = {k: v for k, v in ctx.p.items() if k != 'formato'}
    tit, c_meta, c_real, c_falta = titulos_meta(b)
    blocos = []
    if not ctx.rec.cn:
        blocos.append({'tipo': 'chips', 'itens': [{'rot': r, 'ativo': k == b['ver'], 'q': {**q, 'ver': k}} for k, r in VER_META]})
    onde = ctx.rec.rotulo()
    if b['ver'] != 'consolidado':
        blocos.append({'tipo': 'chips', 'itens': [{'rot': ROTULO[p], 'ativo': p == b['pilar'], 'q': {**q, 'ver': b['ver'], 'pilar': p}}
                                                  for p in TODOS]})
        if b['ver'] == 'cn' and len(ctx.lojas_rec) > 1:
            blocos.append({'tipo': 'filtros_extra', 'campos': [
                {'nome': 'loja', 'rot': 'Loja dos consultores', 'tipo': 'select', 'valor': b['loja'],
                 'opcoes': sorted(((l, lojas()[l]['nome']) for l in ctx.lojas_rec), key=lambda x: x[1])}]})
        onde = f"{ROTULO[b['pilar']]} · {lojas()[b['loja']]['nome'] if b['loja'] else onde}"

    def cels(x):
        return [C(x['nome'], 'nome', titulo=x['sub']), C(val(x['p'], x['meta']), 'num'), C(val(x['p'], x['real']), 'num'),
                C(val(x['p'], x['falta']), 'num ' + ('' if x['falta'] is None else 'at-ok' if x['ok'] else 'at-atencao')),
                P(x['pct'])]
    primeira = {'consolidado': 'Indicador', 'loja': 'Loja', 'cn': 'Consultor'}[b['ver']]
    sub = (f"Regressiva = meta do mês − real até {ctx.ref:%d/%m}; negativa = quanto passou. Restam {b['restam']} dias úteis."
           if regressiva else 'Meta do dia = falta para a meta do mês ÷ dias úteis restantes (com hoje). Faltando negativo = quanto passou.')
    blocos.append(tabela(f'{tit} · {onde}', [(primeira, 'txt'), (c_meta, 'num'), (c_real, 'num'), (c_falta, 'num'), ('%', 'num')],
                         [cels(x) for x in b['linhas']], total=cels(b['total']) if b['total'] else None, sub=sub))
    return blocos


def a_regressiva(ctx):
    return a_meta(ctx, regressiva=True)


ABA_FN = {'resultados': a_resultados, 'banda-larga': a_banda_larga, 'meta-dia': a_meta, 'regressiva': a_regressiva, 'ranking': a_ranking, 'ppl': a_ppl, 'campeonato': a_campeonato}


# =============================================================================================
# Outras páginas
# =============================================================================================
def pg_metas(ctx):
    ver = ctx.p.get('ver') or 'mensal'
    q = dict(ctx.p)
    chips = {'tipo': 'chips', 'itens': [{'rot': 'Meta Mensal', 'ativo': ver == 'mensal', 'q': {**q, 'ver': 'mensal'}},
                                        {'rot': 'PDV Foco', 'ativo': ver == 'foco', 'q': {**q, 'ver': 'foco'}}][:2 if ctx.foco else 1]}
    if ver == 'foco':
        L = lojas()
        res = ctx.resumo('loja')
        itens = []
        for r in res:
            com_meta = [p for p in TODOS if r['c'][p]['meta']]
            if not com_meta:
                continue
            pior = min(com_meta, key=lambda p: r['c'][p]['proj_pct'] or 0)
            media = sum(min(1.5, r['c'][p]['proj_pct'] or 0) for p in com_meta) / len(com_meta)
            itens.append((media, r, pior))
        itens.sort(key=lambda x: x[0])
        linhas = [[C(r['nome'], 'nome', titulo=L[r['chave']]['coord']), P(m), C(ROTULO[p], 'at-ruim'),
                   P(r['c'][p]['proj_pct']), C(val(p, r['c'][p]['falta']), 'num'), C(val(p, ctx.meta_dia('loja', r['chave'], p)), 'num')]
                  for m, r, p in itens[:10]]
        return [chips, tabela('PDV Foco · as 10 lojas mais longe da meta', [('Loja', 'txt'), ('Projeção média', 'num'),
                                                                             ('Pilar mais crítico', 'txt'), ('Projeção do pilar', 'num'),
                                                                             ('Falta no mês', 'num'), ('Precisa hoje', 'num')], linhas)]
    c = ctx.total()
    linhas = [[C(ROTULO[p], 'nome'), C(val(p, c[p]['meta']), 'num'), C(val(p, c[p]['real']), 'num'), P(c[p]['ating_mes']),
               C(val(p, c[p]['falta']), 'num'), C(val(p, c[p]['proj']), 'num'), P(c[p]['proj_pct'])] for p in TODOS]
    return [chips, tabela(f'Meta mensal · {ctx.rec.rotulo()}', [('Pilar', 'txt'), ('Meta', 'num'), ('Realizado', 'num'),
                                                               ('Atingimento', 'num'), ('Faltante', 'num'), ('Projeção', 'num'),
                                                               ('% projeção', 'num')], linhas)]


def _detalhe_pilares(ctx, fs_dia, fs_mes, meta_du_fn, titulo):
    dia = somar(fs_dia)
    sub_dia = somar(fs_dia, lambda f: (f['pilar'], f['sub']))
    mes = somar(fs_mes)
    linhas = []
    for p in TODOS:
        md = meta_du_fn(p)
        r = dia.get(p, VAZIO)
        rv = real_de(r, p)
        linhas.append({'cels': [C(ROTULO[p], 'nome'), C(val(p, md), 'num'), C(val(p, rv), 'num forte'), C(num(r['n']), 'num'),
                                P(rv / md if md else None), C(val(p, real_de(mes.get(p, VAZIO), p)), 'num')], 'cls': 'grupo'})
        for s in DETALHE.get(p, []):
            x = sub_dia.get((p, s))
            if x:
                linhas.append({'cels': [C('   ' + s, 'nome'), '', C(val(p, real_de(x, p)), 'num'), C(num(x['n']), 'num'), '', ''],
                               'cls': 'filho'})
        if p == 'fixa':
            b2b = [f for f in fs_dia if f['pilar'] == 'fixa' and f['b2b'] and f['qtd']]
            if b2b:
                linhas.append({'cels': [C('   BL B2B', 'nome'), '', C(num(len(b2b)), 'num'), C(num(len(b2b)), 'num'), '', ''],
                               'cls': 'filho'})
    return tabela(titulo, [('Pilar', 'txt'), ('Meta DU', 'num'), ('Realizado D0', 'num'), ('Quant.', 'num'), ('%', 'num'),
                           ('No mês', 'num')], linhas)


def pg_vendedor(ctx):
    uid = ctx.p.get('id', '')
    if uid.isdigit() and int(uid) in set(ctx.cn_ids) | {f['vend'] for f in ctx.fs_mes}:
        uid = int(uid)
        info = ctx.cn_info.get(uid) or pessoas([uid]).get(uid, {})
        fd = [f for f in ctx.fs_dia if f['vend'] == uid]
        fm = [f for f in ctx.fs_mes if f['vend'] == uid]
        total = sum(f['valor'] for f in fd)
        voltar = {'tipo': 'voltar', 'q': {k: v for k, v in ctx.p.items() if k != 'id'}, 'rot': 'Todos os vendedores'}
        return ([] if ctx.base.cn else [voltar]) + [   # o consultor só tem a dele: não há para onde voltar
                kpis([(info.get('nome', '—'), brl(total), f'{len({f["venda"] for f in fd})} venda(s) em {ctx.ref:%d/%m}'),
                      ('Loja', info.get('loja_nome') or lojas().get(info.get('loja', ''), {}).get('nome', '—'))]),
                _detalhe_pilares(ctx, fd, fm, lambda p: ctx.meta_dia('cn', uid, p), 'Parcial do vendedor')]
    busca = ind.norm(ctx.p.get('q', ''))
    dia = somar(ctx.fs_dia, lambda f: f['vend'] or None)
    linhas = []
    for u in ctx.cn_ids:
        info = ctx.cn_info[u]
        if busca and busca not in ind.norm(info['nome']):
            continue
        x = dia.get(u, VAZIO)
        q = {**ctx.p, 'id': str(u)}
        linhas.append({'cels': [C(info['nome'], 'nome link', titulo='Abrir a parcial'), info['loja_nome'], C(brl(x['valor']), 'num'),
                                C(num(len(x['vendas'])), 'num')], 'cls': '', 'q': q})
    linhas.sort(key=lambda l: l['cels'][0]['v'])
    t = tabela(f'Vendedores · {ctx.ref:%d/%m/%Y}', [('Vendedor', 'txt'), ('Loja', 'txt'), ('Receita do dia', 'num'),
                                                     ('Vendas', 'num')], [])
    t['linhas'] = [{'cels': [c if isinstance(c, dict) else C(c) for c in l['cels']], 'cls': '', 'q': l['q']} for l in linhas]
    return [{'tipo': 'filtros_extra', 'campos': [{'nome': 'q', 'rot': 'Buscar vendedor', 'tipo': 'texto'}]}, t]


def pg_coordenador(ctx):
    L = lojas()
    coord = ctx.p.get('c', '')
    coords = ind.coordenacoes()
    propria = not ctx.base.vazio   # o coordenador abre direto na carteira dele
    if propria or coord in coords:
        ls = ctx.base.lojas() if propria else [l for l in L if L[l]['coord'] == coord]
        coord = ctx.base.rotulo() if propria else coord
        fd = [f for f in ctx.fs_dia if f['loja'] in ls]
        fm = [f for f in ctx.fs_mes if f['loja'] in ls]
        lin = []
        for l in sorted(ls, key=lambda l: L[l]['nome']):
            cels = []
            for p in TODOS:
                md = ctx.meta_dia('loja', l, p)
                r = real_de(ctx.dia_loja.get((l, p), VAZIO), p)
                cels.append(P(r / md if md else None))
            lin.append([C(L[l]['nome'], 'nome')] + cels)
        voltar = {'tipo': 'voltar', 'q': {k: v for k, v in ctx.p.items() if k != 'c'}, 'rot': 'Todas as coordenações'}
        return ([] if propria else [voltar]) + [
                _detalhe_pilares(ctx, fd, fm, lambda p: ctx.meta_dia_lojas(ls, p), f'Coordenação {coord}'),
                tabela('Lojas · % da meta do dia', [('Loja', 'txt')] + [(ROTULO[p], 'num') for p in TODOS], lin)]
    dia = somar(ctx.fs_dia, lambda f: L.get(f['loja'], {}).get('coord'))
    t = tabela('Coordenações', [('Coordenação', 'txt'), ('Lojas', 'num'), ('Receita do dia', 'num'), ('Vendas', 'num')], [])
    t['linhas'] = [{'cels': [C(c, 'nome link'), C(num(sum(1 for l in L.values() if l['coord'] == c)), 'num'),
                             C(brl(dia.get(c, VAZIO)['valor']), 'num'), C(num(len(dia.get(c, VAZIO)['vendas'])), 'num')],
                    'cls': '', 'q': {**ctx.p, 'c': c}} for c in coords]
    return [t]


def pg_gerentes(ctx):
    L = lojas()
    G = ind.gerentes()
    loja = ctx.p.get('l', '')
    if loja in L:
        de = _data(ctx.p.get('de'), ctx.ref)
        ate = _data(ctx.p.get('ate'), ctx.ref)
        if de > ate:
            de, ate = ate, de
        if (ate - de).days > 92:
            de = ate - timedelta(days=92)
        fs = [f for f in ind.fatos(de, ate) if f['loja'] == loja]
        fm = [f for f in ind.fatos(ctx.cal.inicio, ctx.ref) if f['loja'] == loja]
        dias = max(1, sum(1 for d in ctx.cal.dus if de <= d <= ate)) if de != ate else 1
        ger = [g['nome'] for g in G.values() if loja in g['lojas']]
        return [{'tipo': 'voltar', 'q': {k: v for k, v in ctx.p.items() if k not in ('l', 'de', 'ate')}, 'rot': 'Todas as lojas'},
                {'tipo': 'filtros_extra', 'campos': [{'nome': 'de', 'rot': 'De', 'tipo': 'data', 'valor': de.isoformat()},
                                                     {'nome': 'ate', 'rot': 'Até', 'tipo': 'data', 'valor': ate.isoformat()},
                                                     {'nome': 'l', 'rot': '', 'tipo': 'oculto', 'valor': loja}]},
                kpis([(L[loja]['nome'], brl(sum(f['valor'] for f in fs)), f'{de:%d/%m} a {ate:%d/%m}'),
                      ('Gerente', ', '.join(ger) or '—', L[loja]['coord'])]),
                _detalhe_pilares(ctx, fs, fm, lambda p: (ctx.meta_dia('loja', loja, p) or 0) * dias if ctx.meta_dia('loja', loja, p) is not None else None,
                                 'Parcial da loja' + (f' · {dias} dia(s) útil(eis)' if de != ate else ''))]
    dia = somar(ctx.fs_dia, lambda f: f['loja'] or None)
    ger_da_loja = defaultdict(list)
    for g in G.values():
        for l in g['lojas']:
            ger_da_loja[l].append(g['nome'])
    t = tabela('Lojas', [('Loja', 'txt'), ('Gerente', 'txt'), ('Coordenação', 'txt'), ('Receita do dia', 'num'), ('Vendas', 'num')], [])
    t['linhas'] = [{'cels': [C(L[l]['nome'], 'nome link'), C(', '.join(ger_da_loja.get(l, [])) or '—'), C(L[l]['coord']),
                             C(brl(dia.get(l, VAZIO)['valor']), 'num'), C(num(len(dia.get(l, VAZIO)['vendas'])), 'num')],
                    'cls': '', 'q': {**ctx.p, 'l': l}} for l in sorted(ctx.lojas_rec, key=lambda l: L[l]['nome'])]
    return [t]


PAGINA_FN = {'metas': pg_metas, 'vendedor': pg_vendedor, 'coordenador': pg_coordenador, 'gerentes': pg_gerentes}
