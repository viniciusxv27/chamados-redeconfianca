"""Peças de tela do Painel Diário e das Parciais: formatação e os "blocos" que o template desenha.

Cada página monta uma lista de blocos (dicts) e o template ``vendas/painel/_blocos.html`` desenha cada um
pelo ``tipo``: kpis, pilares, minis, tabela, podio, svg, barras, donuts, aviso, texto, grade, secao…
Bloco que o app ainda não conhece leva em ``app`` os blocos equivalentes (``api_mobile/modulos/vendas_resultado``).

22/12/2026: valor em R$ sempre por extenso e com os centavos (R$ 20.000,00, nunca "R$ 20 mil") e célula sem conta possível mostra "-".
"""
from html import escape

from django.utils.safestring import mark_safe

from .indicadores import EM_QTD, cor

ICONE_COR = {'ok': 'fa-circle-check', 'atencao': 'fa-circle-exclamation', 'ruim': 'fa-circle-xmark'}
CORES = ['#7E22CE', '#0EA5E9', '#F59E0B', '#10B981', '#EF4444', '#6366F1', '#EC4899', '#14B8A6']


def _milhar(v, casas=0):
    txt = f'{v:,.{casas}f}'
    return txt.replace(',', 'X').replace('.', ',').replace('X', '.')


def brl(v, casas=2):
    if v is None:
        return '—'
    return ('-' if v < 0 else '') + 'R$ ' + _milhar(abs(v), casas)


def num(v, casas=0):
    if v is None:
        return '—'
    return _milhar(v, casas)


def pct(v, casas=0):
    if v is None:
        return '—'
    return _milhar(v * 100, casas) + '%'


def var(v):
    """Variação: +12% / -3%."""
    if v is None:
        return '—'
    return ('+' if v > 0 else '') + _milhar(v * 100, 0) + '%'


def val(pilar, v):
    if pilar in EM_QTD:
        return num(v, 0 if v is None or float(v).is_integer() else 1)
    return brl(v)


def documento(digitos):
    """CPF ou CNPJ com a pontuação; outro tamanho sai como está."""
    d = digitos or ''
    if len(d) == 11:
        return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}'
    if len(d) == 14:
        return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}'
    return d or '-'


def C(v, cls='', ic='', titulo=''):
    return {'v': v, 'cls': cls, 'ic': ic, 'tit': titulo}


def C2(em_cima, embaixo, cls='', titulo=''):
    """Célula de duas linhas (valor em cima, % embaixo). O app, que só lê ``v``, mostra "valor · %"."""
    return {**C(f'{em_cima} · {embaixo}', cls, titulo=titulo), 'l1': em_cima, 'l2': embaixo}


def P(p, mostrar=True):
    """Célula de atingimento: % com o ícone (✓ na meta, ! perto, ✕ longe); sem meta, "-"."""
    c = cor(p)
    if p is None:
        return C('-', 'mut')
    return C(pct(p) if mostrar else '', 'at-' + c if c else 'mut', ICONE_COR.get(c, ''))


def V(v):
    """Célula de variação colorida (verde subiu, vermelho caiu)."""
    if v is None:
        return C('—', 'mut')
    return C(var(v), 'sobe' if v > 0 else ('desce' if v < 0 else 'igual'))


# Colunas que levam R$ com centavos ("R$ 4.470.000,00") e as que só levam porcentagem.
_COL_VALOR = ('Real', 'Meta do', 'Meta até', 'Meta mês', 'Falta', 'Vend', 'Projeção', 'Receita', 'Ticket')


def _peso(rot):
    """Quanto da largura a coluna de número leva: porcentagem é curta; R$ com centavos é comprido."""
    if '%' in rot or rot.startswith('Ating'):
        return .76
    return 1.08 if rot.startswith(_COL_VALOR) else 1


def _larguras(cols):
    """% de cada coluna, só pelo título dela (o mesmo pilar cai no mesmo lugar em qualquer tabela)."""
    n_num = sum(1 for c in cols if c[1] != 'txt')
    n_txt = len(cols) - n_num - 1
    num_l = min(17.0, (84.0 if n_num > 9 and not n_txt else 74.0) / n_num) if n_num else 0
    txt_l = min(16.0, (100 - num_l * n_num) / (n_txt + 1)) if n_txt > 0 else 0
    peso = sum(_peso(c[0]) for c in cols if c[1] != 'txt') / n_num if n_num else 1
    return [round(100 - num_l * n_num - txt_l * n_txt, 2) if i == 0
            else round(num_l * _peso(c[0]) / peso if c[1] != 'txt' else txt_l, 2) for i, c in enumerate(cols)]


def tabela(titulo, cols, linhas, total=None, sub='', vazio='Nada para mostrar com estes filtros.', larga=False, id='',
           alinha=False):
    """cols: [(rótulo, 'txt'|'num', linha de baixo?)]; linhas: [[célula|str]] ou {'cels': [...], 'cls': ''}.

    ``alinha``: largura fixa por coluna — os pilares ficam um embaixo do outro em todas as linhas e tabelas.
    """
    texto_na_col = {i for i, c in enumerate(cols) if c[1] == 'txt'}

    def lin(x):
        resto = {}
        if isinstance(x, dict) and 'cels' in x:
            resto, x = {k: v for k, v in x.items() if k != 'cels'}, x['cels']
        cels = [dict(c) if isinstance(c, dict) else C(c) for c in x]
        for i, c in enumerate(cels):
            if i in texto_na_col:
                c['al'] = 'esq'
        return {'cls': '', **resto, 'cels': cels}
    return {'tipo': 'tabela', 'titulo': titulo, 'sub': sub, 'larga': larga, 'id': id,
            'cols': [{'rot': c[0], 'cls': c[1], 'sub': c[2] if len(c) > 2 else ''} for c in cols],
            'larg': _larguras(cols) if alinha else [], 'linhas': [lin(x) for x in linhas],
            'total': lin(total) if total else None, 'vazio': vazio}


def so_colunas(tb, quais, rotulos=None):
    """A mesma tabela só com as colunas ``quais`` (posições); ``rotulos``: {posição: nome novo}."""
    rotulos = rotulos or {}
    tb['cols'] = [{**tb['cols'][i], 'rot': rotulos.get(i, tb['cols'][i]['rot'])} for i in quais]
    for l in tb['linhas'] + ([tb['total']] if tb['total'] else []):
        l['cels'] = [l['cels'][i] for i in quais]
    if tb['larg']:
        larg = [tb['larg'][i] for i in quais]
        tb['larg'] = [round(x * 100 / sum(larg), 2) for x in larg]
    return tb


def secao(titulo, sub=''):
    """Título que separa as partes de uma página comprida (Matinal)."""
    return {'tipo': 'secao', 'titulo': titulo, 'sub': sub, 'app': []}


def kpis(itens, titulo=''):
    return {'tipo': 'kpis', 'titulo': titulo, 'itens': [{'rot': i[0], 'val': i[1], 'sub': i[2] if len(i) > 2 else '',
                                                         'cor': i[3] if len(i) > 3 else ''} for i in itens]}


def aviso(titulo, txt, icone='fa-circle-info'):
    return {'tipo': 'aviso', 'titulo': titulo, 'txt': txt, 'icone': icone}


def grade(blocos, cols=2):
    return {'tipo': 'grade', 'blocos': [b for b in blocos if b], 'cols': cols}


def barras(titulo, itens, fmt=brl, sub='', cor_fn=None):
    """itens: [(rótulo, valor, sub?)] — barras horizontais proporcionais ao maior |valor|."""
    maior = max((abs(i[1]) for i in itens), default=0) or 1
    return {'tipo': 'barras', 'titulo': titulo, 'sub': sub,
            'itens': [{'rot': i[0], 'val': fmt(i[1]), 'pct': round(abs(i[1]) / maior * 100),
                       'sub': i[2] if len(i) > 2 else '', 'neg': i[1] < 0,
                       'cor': cor_fn(i) if cor_fn else ''} for i in itens]}


def donuts(titulo, itens, sub='', selo='', titulo_tela=''):
    """itens: [(rótulo, fração, legenda)] ou [(rótulo, fração, legenda, extra)].

    18/12/2026 (visual das Parciais): ``extra`` pode trazer ``ancora`` (o cartão leva à tabela do pilar), ``real`` e
    ``meta`` (o vendido em destaque e "de R$ meta" embaixo). ``selo`` ("3/7 na meta") vai no canto do bloco e
    ``titulo_tela`` troca o título só na tela — o PDF e o app continuam com ``titulo``.
    """
    saida = []
    for it in itens:
        r, p, s = it[:3]
        extra = it[3] if len(it) > 3 else {}
        saida.append({'rot': r, 'pct': None if p is None else round(p * 100), 'graus': 0 if p is None else min(360, round(p * 360)),
                      'txt': pct(p), 'sub': s, 'cor': cor(p), **extra})
    return {'tipo': 'donuts', 'titulo': titulo, 'sub': sub, 'selo': selo, 'titulo_tela': titulo_tela, 'itens': saida}


def texto(titulo, grupos):
    """grupos: [(subtítulo, [frases], cor)]."""
    return {'tipo': 'texto', 'titulo': titulo, 'grupos': [{'tit': g[0], 'itens': g[1], 'cor': g[2]} for g in grupos]}


def svg_linhas(titulo, rotulos, series, fmt=brl, tendencia=True, sub=''):
    """Gráfico de linhas (mês a mês). series: [(nome, [valores])]."""
    w, h, pe, pd, pt, pb = 760, 260, 112, 20, 20, 40   # 112: cabe "R$ 2.200.906,00" no eixo
    todos = [v for _n, vs in series for v in vs if v is not None]
    if not rotulos or not todos:
        return aviso(titulo, 'Sem vendas no período escolhido.')
    maior = max(todos) or 1
    n = len(rotulos)

    def x(i):
        return pe + (w - pe - pd) * (i / (n - 1) if n > 1 else .5)

    def y(v):
        return pt + (h - pt - pb) * (1 - (v or 0) / maior)
    partes = [f'<svg viewBox="0 0 {w} {h}" class="pn-svg" role="img" aria-label="{escape(titulo)}">']
    for k in range(5):
        vy = maior * k / 4
        partes.append(f'<line x1="{pe}" x2="{w - pd}" y1="{y(vy):.1f}" y2="{y(vy):.1f}" class="grade"/>'
                      f'<text x="{pe - 8}" y="{y(vy) + 4:.1f}" text-anchor="end" class="eixo">{escape(fmt(vy))}</text>')
    for i, r in enumerate(rotulos):
        partes.append(f'<text x="{x(i):.1f}" y="{h - 14}" text-anchor="middle" class="eixo">{escape(r)}</text>')
    for si, (nome, vs) in enumerate(series):
        corl = CORES[si % len(CORES)]
        pts = ' '.join(f'{x(i):.1f},{y(v):.1f}' for i, v in enumerate(vs))
        if len(vs) > 1:
            partes.append(f'<polygon class="area" points="{x(0):.1f},{y(0):.1f} {pts} {x(len(vs) - 1):.1f},{y(0):.1f}" fill="{corl}" opacity=".12"/>')
        partes.append(f'<polyline class="linha" pathLength="1" points="{pts}" fill="none" stroke="{corl}" stroke-width="2.5"/>')
        for i, v in enumerate(vs):
            # o <g> é a dica da tela (bi.js); o app lê o <title> do ponto (api_mobile/modulos/vendas_resultado.py)
            partes.append(f'<g data-bi-dica="{escape(nome)} · {escape(rotulos[i])}|{escape(fmt(v))}|">'
                          f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3.5" fill="{corl}"><title>{escape(nome)} · '
                          f'{escape(rotulos[i])}: {escape(fmt(v))}</title></circle></g>')
    # O valor do último ponto de cada linha: valores próximos se afastam para um não ficar em cima do outro.
    piso = h - pb + 14
    for y_ant, si in sorted(((y(vs[-1]) - 8, si) for si, (_n, vs) in enumerate(series) if vs), reverse=True):
        ry = min(y_ant, piso - 14)
        piso = ry
        partes.append(f'<text x="{x(n - 1) - 4:.1f}" y="{ry:.1f}" text-anchor="end" class="rot" '
                      f'fill="{CORES[si % len(CORES)]}">{escape(fmt(series[si][1][-1]))}</text>')
    if tendencia and n >= 2:
        tot = [sum((vs[i] or 0) for _n, vs in series) for i in range(n)] if len(series) > 1 else series[0][1]
        mx = (n - 1) / 2
        my = sum(tot) / n
        den = sum((i - mx) ** 2 for i in range(n)) or 1
        b = sum((i - mx) * (tot[i] - my) for i in range(n)) / den
        a = my - b * mx
        if len(series) == 1:
            partes.append(f'<line x1="{x(0):.1f}" y1="{y(a):.1f}" x2="{x(n - 1):.1f}" y2="{y(a + b * (n - 1)):.1f}" '
                          'class="tend"><title>Tendência</title></line>')
    partes.append('</svg>')
    legenda = [{'nome': nome, 'cor': CORES[i % len(CORES)]} for i, (nome, _v) in enumerate(series)]
    return {'tipo': 'svg', 'titulo': titulo, 'sub': sub, 'svg': mark_safe(''.join(partes)), 'legenda': legenda,
            'rotulos': rotulos, 'valores': [list(vs) for _n, vs in series], 'fmt': fmt}   # os três: para o PDF


def iniciais(nome):
    return ''.join(p[0] for p in nome.split()[:2]) if nome else '?'


TROFEUS = {1: 'ouro', 2: 'prata', 3: 'bronze'}


def trofeu(pos):
    """A imagem do troféu do 1º, 2º e 3º lugar (17/12/2026, as artes enviadas para o BSC); '' depois do 3º."""
    from django.templatetags.static import static
    return static(f'vendas/trofeus/trofeu-{TROFEUS[pos]}.webp') if pos in TROFEUS else ''


def podio(titulo, itens, icone=''):
    """itens: [(nome, sub, valor, foto)] — os 3 primeiros. ``icone`` no lugar da foto (loja não tem foto)."""
    saida = []
    for i, (nome, sub, v, foto) in enumerate(itens[:3]):
        saida.append({'pos': i + 1, 'nome': nome, 'sub': sub, 'val': v, 'foto': foto, 'ini': iniciais(nome), 'icone': icone,
                      'trofeu': trofeu(i + 1)})
    # ordem visual 2 · 1 · 3
    ordem = [x for x in (saida[1:2] + saida[:1] + saida[2:3])]
    return {'tipo': 'podio', 'titulo': titulo, 'itens': ordem}
