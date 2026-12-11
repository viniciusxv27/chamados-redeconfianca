"""Peças de tela do Painel Diário e das Parciais: formatação e os "blocos" que o template desenha.

Cada página monta uma lista de blocos (dicts) e o template ``vendas/painel/_blocos.html`` desenha cada um
pelo ``tipo``: kpis, pilares, minis, tabela, podio, svg, barras, donuts, aviso, texto, grade.
"""
from html import escape

from django.utils.safestring import mark_safe

from .indicadores import EM_QTD, cor

ICONE_COR = {'ok': 'fa-circle-check', 'atencao': 'fa-circle-exclamation', 'ruim': 'fa-circle-xmark'}
CORES = ['#7E22CE', '#0EA5E9', '#F59E0B', '#10B981', '#EF4444', '#6366F1', '#EC4899', '#14B8A6']


def _milhar(v, casas=0):
    txt = f'{v:,.{casas}f}'
    return txt.replace(',', 'X').replace('.', ',').replace('X', '.')


def brl(v, casas=0):
    if v is None:
        return '—'
    return ('-' if v < 0 else '') + 'R$ ' + _milhar(abs(v), casas)


def brlc(v):
    """Compacto para os cartões: R$ 12,3 mil · R$ 1,2 mi."""
    if v is None:
        return '—'
    a = abs(v)
    if a >= 1_000_000:
        return ('-' if v < 0 else '') + f'R$ {_milhar(a / 1_000_000, 1)} mi'
    if a >= 10_000:
        return ('-' if v < 0 else '') + f'R$ {_milhar(a / 1000, 1)} mil'
    return brl(v)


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


def val(pilar, v, compacto=False):
    if pilar in EM_QTD:
        return num(v, 0 if v is None or float(v).is_integer() else 1)
    return brlc(v) if compacto else brl(v)


def C(v, cls='', ic='', titulo=''):
    return {'v': v, 'cls': cls, 'ic': ic, 'tit': titulo}


def P(p, mostrar=True):
    """Célula de atingimento: % com o ícone (✓ na meta, ! perto, ✕ longe)."""
    c = cor(p)
    return C(pct(p) if mostrar else '', 'at-' + c if c else 'mut', ICONE_COR.get(c, ''))


def V(v):
    """Célula de variação colorida (verde subiu, vermelho caiu)."""
    if v is None:
        return C('—', 'mut')
    return C(var(v), 'sobe' if v > 0 else ('desce' if v < 0 else ''))


def tabela(titulo, cols, linhas, total=None, sub='', vazio='Nada para mostrar com estes filtros.', larga=False, id=''):
    """cols: [(rótulo, 'txt'|'num')]; linhas: [[célula|str]] ou {'cels': [...], 'cls': ''}."""
    def lin(x):
        if isinstance(x, dict) and 'cels' in x:
            return {'cels': [c if isinstance(c, dict) else C(c) for c in x['cels']], 'cls': x.get('cls', '')}
        return {'cels': [c if isinstance(c, dict) else C(c) for c in x], 'cls': ''}
    return {'tipo': 'tabela', 'titulo': titulo, 'sub': sub, 'larga': larga, 'id': id,
            'cols': [{'rot': r, 'cls': k} for r, k in cols], 'linhas': [lin(x) for x in linhas],
            'total': lin(total) if total else None, 'vazio': vazio}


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


def donuts(titulo, itens, sub=''):
    """itens: [(rótulo, fração, legenda)]."""
    return {'tipo': 'donuts', 'titulo': titulo, 'sub': sub,
            'itens': [{'rot': r, 'pct': None if p is None else round(p * 100), 'graus': 0 if p is None else min(360, round(p * 360)),
                       'txt': pct(p), 'sub': s, 'cor': cor(p)} for r, p, s in itens]}


def texto(titulo, grupos):
    """grupos: [(subtítulo, [frases], cor)]."""
    return {'tipo': 'texto', 'titulo': titulo, 'grupos': [{'tit': g[0], 'itens': g[1], 'cor': g[2]} for g in grupos]}


def svg_linhas(titulo, rotulos, series, fmt=brl, tendencia=True, sub=''):
    """Gráfico de linhas (mês a mês). series: [(nome, [valores])]."""
    w, h, pe, pd, pt, pb = 760, 260, 70, 20, 20, 40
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
        partes.append(f'<polyline points="{pts}" fill="none" stroke="{corl}" stroke-width="2.5"/>')
        for i, v in enumerate(vs):
            partes.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3.5" fill="{corl}"><title>{escape(nome)} · '
                          f'{escape(rotulos[i])}: {escape(fmt(v))}</title></circle>')
        if vs:
            partes.append(f'<text x="{x(n - 1) - 4:.1f}" y="{y(vs[-1]) - 8:.1f}" text-anchor="end" class="rot" '
                          f'fill="{corl}">{escape(fmt(vs[-1]))}</text>')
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
    return {'tipo': 'svg', 'titulo': titulo, 'sub': sub, 'svg': mark_safe(''.join(partes)), 'legenda': legenda}


def podio(titulo, itens):
    """itens: [(nome, sub, valor, foto)] — os 3 primeiros."""
    saida = []
    for i, (nome, sub, v, foto) in enumerate(itens[:3]):
        ini = ''.join(p[0] for p in nome.split()[:2]) if nome else '?'
        saida.append({'pos': i + 1, 'nome': nome, 'sub': sub, 'val': v, 'foto': foto, 'ini': ini})
    # ordem visual 2 · 1 · 3
    ordem = [x for x in (saida[1:2] + saida[:1] + saida[2:3])]
    return {'tipo': 'podio', 'titulo': titulo, 'itens': ordem}
