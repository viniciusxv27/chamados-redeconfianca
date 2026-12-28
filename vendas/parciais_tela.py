"""O que as telas de /vendas/parciais/ desenham na web (22/12/2026), no mesmo desenho do painel externo das parciais.

Os blocos de ``parciais.py`` continuam valendo para o PDF e para o app; aqui as MESMAS contas (``PCtx``) saem no
formato das telas de lá: coordenações e total dentro da tabela do pilar, a loja que abre os consultores, o ranking em
barras por produto, o campeonato em um quadro por loja e os cartões de vendedor, coordenador e loja.

``tela(pagina, aba, ctx)`` devolve ``{'modelo': <pedaço do template>, ...}``.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from urllib.parse import urlencode

from . import indicadores as ind
from .indicadores import EM_QTD, ICONE, PRODUTOS, ROTULO, SERVICOS, VAZIO, cor, lojas, pessoas, real_de, somar
from .painel import TODOS, sequencia_zerada
from .painel_ui import brl, iniciais, num, pct
from .parciais import DETALHE, VER_META, _data, _var, quadro_meta, titulos_meta

CLASSE = {'ok': 'is-ok', 'atencao': 'is-warn', 'ruim': 'is-bad', '': ''}
CORES = {'smartphone': '#7c3aed', 'eletronicos': '#0ea5e9', 'essenciais': '#f59e0b', 'movel': '#660099',
         'seguros': '#ef4444', 'sva': '#ec4899', 'fixa': '#10b981'}


def v2(p, v):
    """Como no painel das parciais: dinheiro com centavos, Fixa em quantidade."""
    if v is None:
        return '—'
    if p in EM_QTD:
        return num(v, 0 if float(v).is_integer() else 1)
    return brl(v, 2)


def _anel(p):
    return {'pct': pct(p) if p is not None else '—', 'g': 0 if p is None else round(min(1, max(0, p)) * 100),
            'cls': CLASSE[cor(p)], 'longo': p is not None and p >= 1}


def _seta(v):
    if v is None:
        return {'txt': '—', 'cls': 'neutral', 'ic': ''}
    txt = f'{round(v * 100)}%'
    if v > 0:
        return {'txt': txt, 'cls': 'positive', 'ic': 'fa-circle-up', 'm': 'up'}
    if v < 0:
        return {'txt': txt, 'cls': 'negative', 'ic': 'fa-circle-down', 'm': 'down'}
    return {'txt': '0%', 'cls': 'neutral', 'ic': 'fa-circle-minus', 'm': 'flat'}


def _linha(p, nome, r, md, d7, m0, *, mdu=None, zerado=0, chave=''):
    """Uma linha da tabela do pilar. Diferença = meta − realizado (negativa quando passou), como no painel de lá."""
    at = (r / md) if md else None
    gap = bool(md and mdu is not None and md > mdu + 0.005)
    return {'chave': chave, 'nome': nome, 'v': r, 'real': v2(p, r), 'meta': v2(p, md), 'gap': gap, 'at': at,
            'tit': f'Meta do dia com o que ficou para trás: {v2(p, md)} | Meta por dia útil: {v2(p, mdu)}' if gap
                   else f'Meta do dia: {v2(p, md)}',
            'dif': v2(p, md - r) if md is not None else '—', 'zerado': zerado, 'd7': _seta(_var(r, d7)),
            'm0': _seta(_var(r, m0)), **_anel(at)}


def _ordem(x):
    """Maior % da meta primeiro; quem não tem meta mas vendeu vem antes de quem está em 0%."""
    return (-(x['at'] or 0), -x['v'], x['nome'])


def _mdu(ctx, l, p):
    return ctx.meta_du(l, p)


def _soma(vs):
    vs = [v for v in vs if v is not None]
    return sum(vs) if vs else None


def resultados(ctx):
    ls = ctx.chaves   # as lojas, ou o vendedor escolhido no filtro
    na_meta, resumo, pilares = 0, [], []
    for p in TODOS:
        real = {l: real_de(ctx.dia_loja.get((l, p), VAZIO), p) for l in ls}
        meta = {l: ctx.meta_dia(ctx.nivel, l, p) for l in ls}
        d7 = {l: real_de(ctx.semana_passada.get((l, p), VAZIO), p) for l in ls}
        m0 = {l: real_de(ctx.media_mes.get((l, p), VAZIO), p) for l in ls}

        def junta(quais, nome):
            return _linha(p, nome, sum(real[l] for l in quais), _soma(meta[l] for l in quais), sum(d7[l] for l in quais),
                          sum(m0[l] for l in quais), mdu=_soma(_mdu(ctx, l, p) for l in quais))
        # quem não tem meta nem venda no pilar não entra (loja sem fibra na Fixa)
        linhas = [_linha(p, ctx.nome_linha(l), real[l], meta[l], d7[l], m0[l], mdu=_mdu(ctx, l, p), chave=l,
                         zerado=sequencia_zerada(ctx.dias_com_venda.get((l, p), set()), ctx.ref, ctx.hoje))
                  for l in ls if meta[l] is not None or real[l]]
        linhas.sort(key=_ordem)
        com_linha = {x['chave'] for x in linhas}
        grupos = defaultdict(list)
        for l in ls:
            if l in com_linha:
                grupos[ctx.coord_linha(l)].append(l)
        coords = sorted((junta(q, c) for c, q in grupos.items()), key=_ordem)
        total = junta(list(ls), 'TOTAL REDE' if ctx.rec.vazio else 'TOTAL')
        if ctx.rec.cn or ctx.rec.gerente:   # recorte de pessoa: a mesma conta do cartão do app
            total = _linha(p, total['nome'], sum(real.values()), ctx.meta_dia_rec(p), sum(d7.values()), sum(m0.values()))
        na_meta += total['at'] is not None and total['at'] >= 1
        resumo.append({**total, 'p': p, 'rot': ROTULO[p]})
        pilares.append({'p': p, 'rot': ROTULO[p], 'linhas': linhas, 'coords': coords if len(coords) > 1 else [], 'total': total})
    return {'modelo': 'resultados', 'quem': ctx.quem_rot, 'clica': not ctx.rec.cn, 'resumo': resumo, 'na_meta': f'{na_meta}/{len(TODOS)}', 'pilares': pilares}


def consultores(ctx, loja, p):
    """Os CNs da loja no pilar (a janela que abre ao clicar na loja)."""
    d7 = ctx.ref - timedelta(days=7)
    dus = max(1, sum(1 for d in ctx.cal.dus if d < ctx.ref))
    dia = somar(ctx.fs_dia, lambda f: (f['vend'], f['pilar']))
    sem = somar([f for f in ctx.fs_60 if f['dia'] == d7], lambda f: (f['vend'], f['pilar']))
    linhas = []
    for u in ctx.cn_ids:
        r, md = real_de(dia.get((u, p), VAZIO), p), ctx.meta_dia('cn', u, p)
        if md is None and not r:
            continue
        linhas.append(_linha(p, ctx.cn_info[u]['nome'], r, md, real_de(sem.get((u, p), VAZIO), p),
                             real_de(ctx.ate_ontem[1].get((u, p), VAZIO), p) / dus))
    linhas.sort(key=_ordem)
    return {'loja': lojas()[loja]['nome'], 'pilar': ROTULO[p], 'linhas': linhas}


def banda_larga(ctx):
    L, nome = lojas(), ctx.nome_linha
    bl = [f for f in ctx.fs_dia if f['pilar'] == 'fixa' and (f['bl'] or f['tv'])]
    d7 = ctx.ref - timedelta(days=7)
    bl7 = Counter(ctx._k(f) for f in ctx.fs_60 if f['dia'] == d7 and f['pilar'] == 'fixa' and f['bl'])
    dus = max(1, sum(1 for d in ctx.cal.dus if d < ctx.ref))
    blm = Counter(ctx._k(f) for f in ctx.fs_mes if f['dia'] < ctx.ref and f['pilar'] == 'fixa' and f['bl'])
    hbl, htv = Counter(ctx._k(f) for f in bl if f['bl']), Counter(ctx._k(f) for f in bl if f['tv'])

    def lin(rot, ls, cls=''):
        n, tv, hc = sum(hbl[l] for l in ls), sum(htv[l] for l in ls), sum(ctx.hc_linha(l) for l in ls)
        md = _soma(ctx.meta_dia(ctx.nivel, l, 'fixa') for l in ls)
        return {'nome': rot, 'bl': n, 'tv': tv, 'd7': _seta(_var(n, sum(bl7[l] for l in ls))),
                'm0': _seta(_var(n, sum(blm[l] for l in ls) / dus)), 'meta': num(md, 1) if md is not None else '—', 'hc': hc,
                'prod': num(n / hc, 2) if hc else '—', 'cls': cls}
    # loja sem meta de Fixa e sem venda (interior) não entra no desafio
    vivas = [l for l in ctx.chaves if hbl[l] or htv[l] or ctx.meta_dia(ctx.nivel, l, 'fixa')]
    com = sorted((l for l in vivas if hbl[l] or htv[l]), key=lambda l: (-hbl[l], -htv[l], nome(l)))
    sem = sorted((l for l in vivas if l not in com), key=nome)
    grupos = defaultdict(list)
    for l in vivas:
        grupos[ctx.coord_linha(l)].append(l)
    linhas = [lin(nome(l), [l]) for l in com] + [lin(nome(l), [l], 'bl-row-zero-bg') for l in sem]
    if len(grupos) > 1:
        linhas += [lin(c, q, 'bl-row-area') for c, q in sorted(grupos.items())]
    nomes = pessoas({f['vend'] for f in bl})
    return {'modelo': 'banda_larga', 'quem': ctx.quem_rot, 'linhas': linhas, 'total': lin('REDE' if ctx.rec.vazio else ctx.rec.rotulo(), vivas),
            'zeradas': len(sem), 'acelerando': [
                {'loja': L.get(f['loja'], {}).get('nome', '—'), 'dia': f['dia'], 'hora': f['hora'],
                 'nome': nomes.get(f['vend'], {}).get('nome', '—'), 'tv': f['tv']}
                for f in sorted(bl, key=lambda f: f['hora'], reverse=True)]}


def periodo_ranking(ctx):
    rapido = ctx.p.get('rapido') or ''
    if rapido == 'dia':
        de = ate = ctx.ref
    elif rapido == '7':
        de, ate = ctx.ref - timedelta(days=6), ctx.ref
    elif rapido == 'mes':
        de, ate = ctx.cal.inicio, ctx.ref
    else:
        de, ate = _data(ctx.p.get('de'), ctx.ref), _data(ctx.p.get('ate'), ctx.ref)
    if de > ate:
        de, ate = ate, de
    return max(de, ate - timedelta(days=92)), ate


def ranking(ctx):
    """Barras empilhadas por loja (ou por CN, quando o escopo é uma loja só): Produtos, Serviços e Fixa."""
    de, ate = periodo_ranking(ctx)
    fs = ctx.rec.filtrar(ind.fatos(de, ate))
    L = lojas()
    por_cn = len(ctx.lojas_rec) == 1
    ver = ctx.p.get('por') if ctx.p.get('por') in ('cn', 'loja') else ('cn' if por_cn else 'loja')
    chave = 'vend' if ver == 'cn' else 'loja'
    s = somar(fs, lambda f: (f[chave], f['pilar']))
    donos = {k for k, _p in s if k}
    nomes = pessoas(list(donos)) if ver == 'cn' else {}
    cartoes = []
    for titulo, icone, ps in (('Produtos', 'fa-box-open', PRODUTOS), ('Serviços', 'fa-tower-broadcast', ['movel', 'seguros', 'sva']),
                              ('Fixa (fibras)', 'fa-wifi', ['fixa'])):
        ps = [p for p in ps if not ctx.pilar or p == ctx.pilar]
        if not ps:
            continue
        linhas = []
        for k in donos:
            partes = [(p, real_de(s.get((k, p), VAZIO), p)) for p in ps]
            t = sum(v for _p, v in partes if v > 0)
            if t:
                linhas.append({'total': t, 'nome': nomes.get(k, {}).get('nome', '—') if ver == 'cn' else L.get(k, {}).get('nome', '—'),
                               'partes': [{'rot': ROTULO[p], 'v': v, 'cor': CORES[p]} for p, v in partes if v > 0]})
        linhas.sort(key=lambda x: (-x['total'], x['nome']))
        maior = linhas[0]['total'] if linhas else 1
        for x in linhas:
            x['txt'] = v2(ps[0], x['total'])
            for q in x['partes']:
                q['w'] = round(q['v'] / maior * 100, 2)
                q['txt'] = v2(ps[0], q['v'])
        tot = {p: sum(real_de(s.get((k, p), VAZIO), p) for k in donos) for p in ps}
        cartoes.append({'titulo': titulo, 'icone': icone, 'total': v2(ps[0], sum(tot.values())), 'linhas': linhas,
                        'legenda': [{'rot': ROTULO[p], 'cor': CORES[p], 'v': v2(p, tot[p])} for p in ps]})
    q = {k: v for k, v in ctx.p.items() if k not in ('rapido', 'de', 'ate', 'formato')}
    rapido = ctx.p.get('rapido') or ''
    return {'modelo': 'ranking', 'cartoes': cartoes, 'de': de, 'ate': ate, 'por': ver, 'unico': len(cartoes) == 1,
            'pilar': ctx.pilar, 'produtos': [(p, ROTULO[p]) for p in PRODUTOS], 'servicos': [(p, ROTULO[p]) for p in SERVICOS],
            'atalhos': [{'rot': r, 'ativo': k == rapido, 'href': _href({**q, 'rapido': k})}
                        for k, r in (('dia', 'Dia'), ('7', 'Últimos 7 dias'), ('mes', 'Mês até a data'))],
            'quem': [{'rot': r, 'ativo': k == ver, 'href': _href({**q, 'por': k, 'rapido': rapido, 'de': ctx.p.get('de'), 'ate': ctx.p.get('ate')})}
                     for k, r in (('loja', 'Lojas'), ('cn', 'Consultores'))]}


def campeonato(ctx):
    quadros, gols_total = [], 0
    for l in ctx.chaves:
        if all(_mdu(ctx, l, p) is None for p in TODOS):
            continue
        linhas, gols = [], 0
        for p in TODOS:
            mdu = _mdu(ctx, l, p)
            if not mdu:
                continue
            r = real_de(ctx.dia_loja.get((l, p), VAZIO), p)
            gol = r >= mdu
            gols += gol
            linhas.append({'rot': ROTULO[p], 'meta': v2(p, mdu), 'real': v2(p, r) if r else '', 'falta': v2(p, mdu - r), 'gol': gol})
        gols_total += gols
        quadros.append({'nome': ctx.nome_linha(l), 'gols': gols, 'linhas': linhas})
    quadros.sort(key=lambda x: (-x['gols'], x['nome']))
    return {'modelo': 'campeonato', 'quadros': quadros, 'gols': gols_total, 'dias': ctx.cal.total, 'escopo': ctx.rec.rotulo()}


def _tiles(ctx, real, meta_dia, conta):
    """Os sete anéis do detalhe: o dia em cima e a projeção do mês embaixo."""
    saida = []
    for p in TODOS:
        md, r, c = meta_dia(p), real(p), conta(p)
        if md is None and not r and not (c and c['real']):
            continue
        proj = c['proj_pct'] if c else None
        saida.append({'rot': ROTULO[p], 'real': v2(p, r), 'meta': v2(p, md), **_anel(r / md if md else None),
                      'batida': bool(c and c['meta'] and c['real'] >= c['meta']), 'proj': pct(proj) if proj is not None else '—',
                      'proj_cls': CLASSE[cor(proj)], 'proj_v': v2(p, c['proj']) if c else '—', 'mes_meta': v2(p, c['meta']) if c else '—'})
    return saida


def _grupos(fs, meta_dia, meta_du):
    dia, sub = somar(fs), somar(fs, lambda f: (f['pilar'], f['sub']))
    grupos = []
    for titulo, icone, ps in (('Serviços', 'fa-tower-broadcast', SERVICOS), ('Produtos', 'fa-box', PRODUTOS)):
        quadros = []
        for p in ps:
            md, s = meta_dia(p), dia.get(p, VAZIO)
            r = real_de(s, p)
            itens = [{'nome': n, 'real': v2(p, real_de(sub[(p, n)], p)) if (p, n) in sub else v2(p, 0),
                      'n': sub[(p, n)]['n'] if (p, n) in sub else 0} for n in DETALHE.get(p, [])]
            b2b = sum(1 for f in fs if p == 'fixa' and f['pilar'] == 'fixa' and f['b2b'] and f['qtd'])
            if b2b:
                itens.append({'nome': 'Banda Larga B2B', 'real': str(b2b), 'n': b2b})
            if not itens:
                itens = [{'nome': ROTULO[p], 'real': v2(p, r), 'n': s['n']}]
            mdu = meta_du(p)
            quadros.append({'rot': ROTULO[p], 'icone': ICONE.get(p, 'fa-circle'), 'itens': itens, 'meta': v2(p, md), 'real': v2(p, r),
                            'n': s['n'], 'bateu': bool(md) and r >= md, 'gap': bool(md and mdu and md > mdu + 0.005)})
        grupos.append({'titulo': titulo, 'icone': icone, 'quadros': quadros})
    return grupos


def _href(q):
    return '?' + urlencode({k: v for k, v in q.items() if v not in ('', None)})


def _sem(ctx, *chaves):
    return _href({k: v for k, v in ctx.p.items() if k not in chaves})


def metas(ctx):
    ver = 'foco' if ctx.p.get('ver') == 'foco' else 'mensal'
    c = ctx.total()
    b = {'modelo': 'metas', 'ver': ver, 'abas': [{'rot': r, 'ativo': k == ver, 'href': _href({**ctx.p, 'ver': k})}
                                                  for k, r in (('mensal', 'Meta Mensal'), ('foco', 'PDV Foco')) if k == 'mensal' or ctx.foco]}
    if ver == 'mensal':
        b['linhas'] = [{'rot': ROTULO[p], 'meta': v2(p, c[p]['meta']), 'real': v2(p, c[p]['real']), 'falta': v2(p, c[p]['falta']),
                        'proj': v2(p, c[p]['proj']), **_anel(c[p]['ating_mes'])} for p in TODOS]
        return b
    L, itens = lojas(), []
    for r in ctx.resumo('loja'):
        com = [p for p in TODOS if r['c'][p]['meta']]
        if not com:
            continue
        media = sum(min(1.5, r['c'][p]['proj_pct'] or 0) for p in com) / len(com)
        pior = sorted(com, key=lambda p: r['c'][p]['proj_pct'] or 0)[:3]
        itens.append({'nome': r['nome'], 'sub': L[r['chave']]['coord'], 'media': media, **_anel(media), 'piores': [
            {'rot': ROTULO[p], 'falta': v2(p, r['c'][p]['falta']), 'hoje': v2(p, ctx.meta_dia('loja', r['chave'], p)),
             **_anel(r['c'][p]['proj_pct'])} for p in pior], 'href': _href({'data': ctx.p.get('data'), 'escopo': ctx.p.get('escopo'),
                                                                          'l': r['chave']})})
    b['foco'] = sorted(itens, key=lambda x: (x['media'], x['nome']))[:10]
    return b


def meta(ctx, regressiva=False):
    """Meta Dia e Regressiva: a mesma tabela no PC e no celular (28/12/2026)."""
    b = quadro_meta(ctx, regressiva)
    L, q = lojas(), {k: v for k, v in ctx.p.items() if k != 'formato'}
    tit, c_meta, c_real, c_falta = titulos_meta(b)

    def lin(x):
        return {**x, 'meta': v2(x['p'], x['meta']), 'real': v2(x['p'], x['real']), 'falta': v2(x['p'], x['falta']),
                'tem': x['falta'] is not None, 'pct': pct(x['pct']) if x['pct'] is not None else '—',
                # a loja abre os consultores dela no mesmo pilar
                'href': _href({**q, 'ver': 'cn', 'pilar': b['pilar'], 'loja': x['chave']}) if b['ver'] == 'loja' else ''}
    com_meta = [x for x in b['linhas'] if x['falta'] is not None]
    onde = 'Rede' if ctx.rec.vazio else ctx.rec.rotulo()
    if b['loja']:
        onde = L[b['loja']]['nome']
    return {'modelo': 'meta', 'regressiva': regressiva, 'ver': b['ver'], 'pilar': b['pilar'], 'loja': b['loja'],
            'tit': tit, 'cols': (c_meta, c_real, c_falta), 'onde': f"{ROTULO[b['pilar']].upper()} · {onde}" if b['pilar'] else onde,
            'primeira': {'consolidado': 'Indicador', 'loja': 'Loja', 'cn': 'Consultor'}[b['ver']],
            'linhas': [lin(x) for x in b['linhas']], 'total': lin({**b['total'], 'chave': ''}) if b['total'] else None,
            'na_meta': sum(x['ok'] for x in com_meta), 'de': len(com_meta),
            'grupo': {'consolidado': 'pilares', 'loja': 'lojas', 'cn': 'consultores'}[b['ver']],
            'restam': b['restam'], 'decorridos': b['decorridos'], 'dias': b['dias'],
            'vers': [] if ctx.rec.cn else [{'rot': r, 'ativo': k == b['ver'], 'href': _href({**q, 'ver': k})} for k, r in VER_META],
            'pilares': [{'rot': ROTULO[p].upper(), 'ativo': p == b['pilar'], 'href': _href({**q, 'ver': b['ver'], 'pilar': p})}
                        for p in TODOS] if b['pilar'] else [],
            'lojas': sorted(((l, L[l]['nome']) for l in ctx.lojas_rec), key=lambda x: x[1])
                     if b['ver'] == 'cn' and len(ctx.lojas_rec) > 1 else []}


def regressiva(ctx):
    return meta(ctx, regressiva=True)


def ppl(_ctx):
    return {'modelo': 'ppl'}


def vendedor(ctx):
    uid = ctx.p.get('id', '')
    if uid.isdigit() and int(uid) in set(ctx.cn_ids) | {f['vend'] for f in ctx.fs_mes}:
        uid = int(uid)
        info = ctx.cn_info.get(uid) or pessoas([uid]).get(uid, {})
        fd = [f for f in ctx.fs_dia if f['vend'] == uid]
        c = next((r['c'] for r in ctx.resumo('cn') if r['chave'] == uid), None)
        dia = somar(fd)
        md = lambda p: ctx.meta_dia('cn', uid, p)  # noqa: E731
        mdu = lambda p: (ctx.mt['cn'].get((uid, p)) or 0) / ctx.cal.total  # noqa: E731
        return {'modelo': 'detalhe', 'nome': info.get('nome', '—'), 'sub': info.get('loja_nome') or '',
                'voltar': '' if ctx.base.cn else _sem(ctx, 'id'), 'chave': ('id', uid),
                'tiles': _tiles(ctx, lambda p: real_de(dia.get(p, VAZIO), p), md, lambda p: c[p] if c else None),
                'grupos': _grupos(fd, md, mdu)}
    busca = ind.norm(ctx.p.get('q', ''))
    grupos = defaultdict(list)
    dia = somar(ctx.fs_dia, lambda f: f['vend'] or None)
    for u in ctx.cn_ids:
        i = ctx.cn_info[u]
        if busca and busca not in ind.norm(i['nome']) and busca not in ind.norm(i['loja_nome']):
            continue
        grupos[i['loja_nome']].append({'nome': i['nome'], 'sub': i['loja_nome'], 'icone': 'fa-user', 'href': _href({**ctx.p, 'id': u}),
                                       'dia': brl(dia.get(u, VAZIO)['valor']) if u in dia else ''})
    lista = [{'titulo': k, 'itens': sorted(v, key=lambda x: x['nome'])} for k, v in sorted(grupos.items())]
    return {'modelo': 'lista', 'grupos': lista, 'conta': sum(len(g['itens']) for g in lista),
            'chamada': 'Selecione o consultor para ver a parcial do dia.', 'vazio': 'Nenhum consultor com essa busca.'}


def coordenador(ctx):
    L, c = lojas(), ctx.p.get('c', '')
    propria = not ctx.base.vazio   # o coordenador abre direto na carteira dele (28/12/2026)
    if propria or c in ind.coordenacoes():
        c = ctx.base.rotulo() if propria else c
        # a carteira escolhida manda, mesmo com outro escopo no filtro
        ctx = type(ctx)(ctx.ref, ctx.base if propria else ind.Recorte(coord=c), pilar=ctx.pilar, params=ctx.p, hoje=ctx.hoje, base=ctx.base)
        ls = list(ctx.lojas_rec)
        dia, tot = somar(ctx.fs_dia), ctx.total()
        md = lambda p: ctx.meta_dia_lojas(ls, p)  # noqa: E731
        lin = [{'nome': L[l]['nome'], 'cels': [_anel((real_de(ctx.dia_loja.get((l, p), VAZIO), p) / m) if m else None)
                                               for p in TODOS for m in [ctx.meta_dia('loja', l, p)]]}
               for l in sorted(ls, key=lambda l: L[l]['nome'])]
        return {'modelo': 'detalhe', 'nome': c, 'sub': f'{len(ls)} loja(s) na carteira', 'voltar': '' if propria else _sem(ctx, 'c'), 'chave': ('' if propria else 'c', c),
                'tiles': _tiles(ctx, lambda p: real_de(dia.get(p, VAZIO), p), md, lambda p: tot[p]),
                'grupos': _grupos(ctx.fs_dia, md, lambda p: _soma(_mdu(ctx, l, p) for l in ls)),
                'lojas': {'cols': [ROTULO[p] for p in TODOS], 'linhas': lin}}
    itens = [{'nome': n, 'sub': f'{sum(1 for l in L.values() if l["coord"] == n)} lojas', 'icone': 'fa-users', 'href': _href({**ctx.p, 'c': n})}
             for n in ind.coordenacoes()]
    return {'modelo': 'lista', 'grupos': [{'titulo': 'Coordenadores', 'itens': itens}], 'conta': len(itens),
            'chamada': 'Selecione o coordenador para ver o consolidado da carteira.', 'vazio': 'Nenhuma coordenação.'}


def gerentes(ctx):
    L, loja = lojas(), ctx.p.get('l', '')
    if loja in L:
        de, ate = _data(ctx.p.get('de'), ctx.ref), _data(ctx.p.get('ate'), ctx.ref)
        if de > ate:
            de, ate = ate, de
        de = max(de, ate - timedelta(days=92))
        ctx = type(ctx)(ctx.ref, ind.Recorte(loja=loja), pilar=ctx.pilar, params=ctx.p, hoje=ctx.hoje, base=ctx.base)
        fs = ctx.rec.filtrar(ind.fatos(de, ate))
        dias = max(1, sum(1 for d in ctx.cal.dus if de <= d <= ate)) if de != ate else 1
        dia, tot = somar(fs), ctx.total()

        def md(p):
            m = ctx.meta_dia('loja', loja, p)
            return m * dias if m is not None else None
        ger = [g['nome'] for g in ind.gerentes().values() if loja in g['lojas']]
        return {'modelo': 'detalhe', 'nome': L[loja]['nome'], 'sub': ' · '.join(x for x in (', '.join(ger), L[loja]['coord']) if x),
                'voltar': _sem(ctx, 'l', 'de', 'ate'), 'periodo': {'de': de, 'ate': ate, 'l': loja},
                'tiles': _tiles(ctx, lambda p: real_de(dia.get(p, VAZIO), p), md, lambda p: tot[p]),
                'grupos': _grupos(fs, md, lambda p: (_mdu(ctx, loja, p) or 0) * dias)}
    com_meta = {l for l, _p in ctx.mt['loja']}   # setor do escritório que lançou venda não é loja para acompanhar
    itens = [{'nome': L[l]['nome'], 'sub': '', 'ini': iniciais(L[l]['nome']), 'href': _href({**ctx.p, 'l': l})}
             for l in sorted(ctx.lojas_rec, key=lambda l: L[l]['nome']) if l in com_meta or not com_meta]
    return {'modelo': 'lista', 'busca': 'Buscar loja…', 'grupos': [{'titulo': '', 'itens': itens}], 'conta': len(itens),
            'chamada': 'Selecione uma loja para acompanhar os pilares em tempo real.', 'vazio': 'Nenhuma loja neste escopo.'}


ABAS = {'resultados': resultados, 'banda-larga': banda_larga, 'meta-dia': meta, 'regressiva': regressiva, 'ranking': ranking, 'ppl': ppl, 'campeonato': campeonato}
PAGINAS = {'metas': metas, 'vendedor': vendedor, 'coordenador': coordenador, 'gerentes': gerentes}


def tela(pagina, aba, ctx):
    return (ABAS[aba] if pagina == 'indicadores' else PAGINAS[pagina])(ctx)
