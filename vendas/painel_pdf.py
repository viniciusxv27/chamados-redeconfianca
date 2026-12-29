"""O PDF do Painel Diário, das Parciais e do Detalhado por CN (botão "Exportar PDF").

O botão antes era a impressão do navegador, e saía errado: folha em pé, com o topo e os botões do portal, a primeira
página quase vazia e a tabela larga cortada no meio (no Detalhado, 6 das 12 colunas: a área que rola na tela não rola no
papel). Aqui (15/12/2026) o servidor desenha os **mesmos blocos** que a tela recebeu, já com os filtros dela, em A4 deitado: tabela
inteira, cabeçalho repetido em cada folha, letra menor quando a tabela é larga e as cores do semáforo.
"""
import io
import re
from xml.sax.saxutils import escape

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from django.utils.text import slugify
from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import CondPageBreak, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PAGINA = landscape(A4)
MARGEM = 26
LARGURA = PAGINA[0] - 2 * MARGEM
_hex = colors.HexColor
ROXO, ROXO_CL, TXT, MUT, LINHA, FUNDO = (_hex(c) for c in ('#7e22ce', '#f5edfc', '#1f2430', '#6b7280', '#d9d9e3', '#f6f5fa'))
COR = {'ok': _hex('#15803d'), 'atencao': _hex('#b45309'), 'ruim': _hex('#c62828')}
COR_CL = {'ok': _hex('#e8f6ee'), 'atencao': _hex('#fff4e0'), 'ruim': _hex('#fdecec')}
SITUACAO = {'ok': 'vai bater a meta', 'atencao': 'perto da meta', 'ruim': 'longe da meta', '': 'sem meta'}
N, B = 'PnTexto', 'PnForte'


def _fontes():
    if N not in pdfmetrics.getRegisteredFontNames():
        pasta = settings.BASE_DIR / 'static' / 'fonts'
        pdfmetrics.registerFont(TTFont(N, str(pasta / 'DejaVuSans.ttf')))
        pdfmetrics.registerFont(TTFont(B, str(pasta / 'DejaVuSans-Bold.ttf')))


def _p(txt, tam=8, forte=False, cor=TXT, centro=False, entre=1.25):
    nome = f'pn{tam}{forte}{cor.hexval()}{centro}'
    return Paragraph(escape(str(txt)).replace('\n', '<br/>'), ParagraphStyle(
        nome, fontName=B if forte else N, fontSize=tam, leading=tam * entre, textColor=cor,
        alignment=TA_CENTER if centro else 0, splitLongWords=1))


def _cor_de(cls):
    m = re.search(r'\bat-(ok|atencao|ruim)\b', cls or '')
    if m:
        return m.group(1)
    return 'ok' if re.search(r'\bsobe\b', cls or '') else ('ruim' if re.search(r'\bdesce\b', cls or '') else '')


# ── Tabela: a letra diminui até caber; nada fica de fora ─────────────────────

def _tabela(cols, linhas, total=None):
    """``cols``: [{'rot', 'cls', 'sub'}]; ``linhas``: [{'cels', 'cls'}], o formato do bloco ``tabela``."""
    n = len(cols)
    esq = [c['cls'] == 'txt' for c in cols]
    cab = [c['rot'] + (f"\n{c['sub']}" if c.get('sub') else '') for c in cols]
    todas = linhas + ([{**total, 'cls': 'total'}] if total else [])

    def txt(c):
        v = '' if c.get('v') is None else str(c['v'])
        return f"{c['l1']}\n{c['l2']}" if c.get('l1') else v
    textos = [[txt(c) for c in l['cels']] + [''] * (n - len(l['cels'])) for l in todas]

    def natural(tam):
        saida = []
        for i in range(n):
            # o cabeçalho quebra por palavra; nome e descrição podem quebrar a partir de 150 pontos
            maior = max([pdfmetrics.stringWidth(w, B, tam) for w in cols[i]['rot'].split() + (cols[i].get('sub') or '').split('\n')] or [0])
            corpo = max([pdfmetrics.stringWidth(p, B, tam) for l in textos for p in l[i].split('\n')] or [0])
            saida.append(max(maior, min(corpo, 150) if esq[i] else corpo) + 7)
        return saida
    for tam in (8, 7.5, 7, 6.5, 6, 5.5, 5, 4.5):
        ws = natural(tam)
        if sum(ws) <= LARGURA:
            break
    sobra = LARGURA - sum(ws)
    if sobra < 0:
        ws = [w * LARGURA / sum(ws) for w in ws]
    else:
        ws = [w + sobra / n for w in ws]

    est = [('FONT', (0, 0), (-1, -1), N, tam, tam * 1.25), ('TEXTCOLOR', (0, 0), (-1, -1), TXT), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
           ('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('BACKGROUND', (0, 0), (-1, 0), ROXO), ('LEFTPADDING', (0, 0), (-1, -1), 3),
           ('RIGHTPADDING', (0, 0), (-1, -1), 3), ('TOPPADDING', (0, 0), (-1, -1), 2.2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2.6),
           ('LINEBELOW', (0, 0), (-1, -1), .3, LINHA)]
    est += [('ALIGN', (i, 0), (i, -1), 'LEFT') for i in range(n) if esq[i]]
    dados = [[_p(c, tam, True, colors.white, not esq[i]) for i, c in enumerate(cab)]]
    for r, (l, ts) in enumerate(zip(todas, textos), 1):
        cls = l.get('cls', '')
        if 'grupo' in cls:
            est += [('BACKGROUND', (0, r), (-1, r), ROXO_CL), ('FONTNAME', (0, r), (-1, r), B)]
        elif cls == 'total':
            est += [('BACKGROUND', (0, r), (-1, r), FUNDO), ('FONTNAME', (0, r), (-1, r), B), ('LINEABOVE', (0, r), (-1, r), .8, MUT)]
        elif r % 2 == 0:
            est.append(('BACKGROUND', (0, r), (-1, r), _hex('#fbfafd')))
        recuo = 18 if re.search(r'\bcn\b', cls) else (9 if 'filho' in cls else 0)
        if recuo:
            est.append(('LEFTPADDING', (0, r), (0, r), 3 + recuo))
        linha = []
        for i, t in enumerate(ts):
            c = l['cels'][i] if i < len(l['cels']) else {}
            cor, forte = _cor_de(c.get('cls')), bool(re.search(r'\b(nome|forte)\b|at-', c.get('cls') or '')) and not (recuo == 18 and i == 0)
            if cor:
                est.append(('TEXTCOLOR', (i, r), (i, r), COR[cor]))
            if forte:
                est.append(('FONTNAME', (i, r), (i, r), B))
            largura = max(pdfmetrics.stringWidth(p, B, tam) for p in t.split('\n')) + 6 + (recuo if i == 0 else 0)
            linha.append(t if largura <= ws[i] + .5 else _p(t, tam, forte, COR.get(cor, TXT), not esq[i]))
        dados.append(linha)
    return Table(dados, colWidths=ws, repeatRows=1, style=TableStyle(est), splitByRow=1)


def _titulo(b):
    saida = []
    if b.get('titulo'):
        saida.append(_p(b['titulo'].upper(), 9, True, ROXO))
    if b.get('sub'):
        saida.append(_p(b['sub'], 7, cor=MUT))
    return saida + ([Spacer(1, 4)] if saida else [])


def _cel(v, cls=''):
    return {'v': v, 'cls': cls}


def _cols(*rots):
    return [{'rot': r, 'cls': 'txt' if i == 0 else 'num'} for i, r in enumerate(rots)]


def _lado_a_lado(quadros, por_linha, cor_da_borda):
    """Cartões em grade. ``quadros``: [(lista de flowables, cor)]."""
    w = LARGURA / por_linha
    linhas = [quadros[i:i + por_linha] for i in range(0, len(quadros), por_linha)]
    est = [('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 7), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
           ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]
    for r, l in enumerate(linhas):
        for c, (_f, cor) in enumerate(l):
            est += [('BOX', (c, r), (c, r), .4, LINHA), ('LINEBEFORE', (c, r), (c, r), 2.4, COR.get(cor, cor_da_borda))]
            if cor in COR_CL:
                est.append(('BACKGROUND', (c, r), (c, r), COR_CL[cor]))
    dados = [[f for f, _c in l] + [''] * (por_linha - len(l)) for l in linhas]
    return Table(dados, colWidths=[w] * por_linha, style=TableStyle(est))


# ── Um desenho por tipo de bloco ─────────────────────────────────────────────

def _kpis(b):
    quadros = [([_p(k['rot'], 6.5, cor=MUT), _p(k['val'], 13, True, COR.get(k['cor'], TXT)), _p(k['sub'], 6.5, cor=MUT)], k['cor'])
               for k in b['itens']]
    return [KeepTogether(_titulo(b) + [_lado_a_lado(quadros, max(2, min(6, len(quadros))), ROXO)])]


def _semaforo(b):
    linhas = [{'cels': [_cel(i['rot'], 'nome'), _cel(i['pct'] if not i['sem_meta'] else '-', f'at-{i["cor"]}' if i['cor'] else ''),
                        _cel(SITUACAO[i['cor']], f'at-{i["cor"]}' if i['cor'] else ''), _cel(i['real']), _cel(i['meta']), _cel(i['falta']),
                        _cel(i['proj'])]} for i in b['itens']]
    return _titulo(b) + [_tabela(_cols('Pilar', 'Projeção', 'Situação', 'Vendido no mês', 'Meta do mês', 'Falta', 'Deve fechar em'), linhas)]


def _pilares(b):
    linhas, qual = [], []
    for c in b['cards']:
        at = [_cel(v, f'at-{cr}' if cr else '') for _r, v, cr in c['ating']]
        linhas.append({'cels': [_cel(c['rot'], 'nome'), _cel(c['proj_txt'], f'at-{c["proj_cor"]}' if c['proj_cor'] else '')]
                       + [_cel(v) for _r, v in c['mes']] + [_cel(c['falta']), at[0]] + [_cel(v) for _r, v in c['dia']]
                       + [at[1], _cel(c['mxm'], c['mxm_cls'])]})
        qual.append({'cels': [_cel(c['rot'], 'nome'), _cel('   ·   '.join(f'{r}: {v}' for r, v in c['qual']))]})
        for sub in c.get('subs') or []:   # 21/12/2026: TV e Banda Larga (Fixa) e SIM Card (Smartphones) saíram dos minis
            qual.append({'cels': [_cel(f"{c['rot']} · {sub['rot']}", 'nome'),
                                  _cel('   ·   '.join(f'{r}: {v}' for r, v in sub['linhas']))]})
    tit = {'titulo': b.get('titulo') or 'Pilares'}
    return _titulo(tit) + [
        _tabela(_cols('Pilar', 'Projeção × meta', 'Meta do mês', 'Vendido até a data', 'Projeção do mês', 'Falta', '% até a data',
                      'Meta do dia', 'Vendido no dia', 'Vender por dia', '% do dia', 'Mês × mês'), linhas),
        Spacer(1, 5), _tabela([{'rot': 'Pilar', 'cls': 'txt'}, {'rot': 'Qualidade da venda', 'cls': 'txt'}], qual)]


def _minis(b):
    rots = [r for r, _v in b['cards'][0]['linhas']] if b['cards'] else []
    return [_tabela(_cols('', *rots), [{'cels': [_cel(m['rot'], 'nome')] + [_cel(v) for _r, v in m['linhas']]} for m in b['cards']])] if rots else []


def _podio(b):
    medalha = {1: _hex('#e0a100'), 2: _hex('#8391a5'), 3: _hex('#b87333')}
    itens = sorted(b['itens'], key=lambda i: i['pos'])
    quadros = [([_p(f'{i["pos"]}º lugar', 10, True, medalha[i['pos']]), _p(i['nome'], 9, True), _p(i['sub'], 7, cor=MUT),
                 _p(i['val'], 11, True, ROXO)], '') for i in itens]
    return [KeepTogether(_titulo(b) + [_lado_a_lado(quadros, 3, ROXO)])] if quadros else []


def _pesos(b):
    cab = [{'rot': 'Quanto cada pilar vale na nota do BSC', 'cls': 'txt'}] + [{'rot': l['rot'], 'cls': 'num'} for l in b['linhas']]
    return [_tabela(cab, [{'cels': [_cel(rot, 'nome')] + [_cel(f'{l[k]}%' if l[k] else '-', 'forte') for l in b['linhas']]}
                          for rot, k in (('Loja COM fibra (tem meta de Fixa)', 'com'), ('Loja SEM fibra', 'sem'))])]


def _grafico(b):
    """O mesmo gráfico de linhas da tela."""
    w, h, pe, pb, pt = LARGURA, 158, 78, 22, 12
    d = Drawing(w, h)
    rot, series, fmt = b['rotulos'], b['valores'], b['fmt']
    maior = max([v for s in series for v in s if v] or [1]) or 1
    n = len(rot)

    def x(i):
        return pe + (w - pe - 30) * (i / (n - 1) if n > 1 else .5)

    def y(v):
        return pb + (h - pb - pt) * (v or 0) / maior
    for k in range(5):
        vy = maior * k / 4
        d.add(Line(pe, y(vy), w - 10, y(vy), strokeColor=LINHA, strokeWidth=.4))
        d.add(String(pe - 5, y(vy) - 2, fmt(vy), fontName=N, fontSize=6.5, fillColor=MUT, textAnchor='end'))
    for i, r in enumerate(rot):
        d.add(String(x(i), 8, r, fontName=N, fontSize=6.5, fillColor=MUT, textAnchor='middle'))
    for leg, s in zip(b['legenda'], series):
        cor = _hex(leg['cor'])
        if n > 1:
            d.add(PolyLine([c for i, v in enumerate(s) for c in (x(i), y(v))], strokeColor=cor, strokeWidth=1.6))
        for i, v in enumerate(s):
            d.add(Circle(x(i), y(v), 2.2, fillColor=cor, strokeColor=cor))
    legenda = Paragraph('&nbsp;&nbsp;&nbsp;'.join(f'<font color="{l["cor"]}">●</font> {escape(l["nome"])}' for l in b['legenda']),
                        ParagraphStyle('leg', fontName=N, fontSize=7, textColor=TXT))
    return [KeepTogether(_titulo(b) + [legenda, d])]


def _barras(b):
    linhas = []
    for i in b['itens']:
        d = Drawing(260, 7)
        d.add(Rect(0, 0, 260, 7, fillColor=FUNDO, strokeWidth=0, strokeColor=None))
        d.add(Rect(0, 0, 2.6 * i['pct'], 7, strokeWidth=0, strokeColor=None,
                   fillColor=COR['ruim'] if i['neg'] else COR.get(i['cor'], ROXO)))
        linhas.append([_p(i['rot'], 7.5), d, _p(i['val'], 7.5, True)])
    if not linhas:
        return _titulo(b) + [_p('Nada para mostrar.', 8, cor=MUT)]
    return _titulo(b) + [Table(linhas, colWidths=[LARGURA - 430, 270, 160], style=TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('TOPPADDING', (0, 0), (-1, -1), 1.5), ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5)]))]


def _donuts(b):
    return _titulo(b) + [_tabela(_cols('', 'Quanto da meta', ''), [
        {'cels': [_cel(i['rot'], 'nome'), _cel(i['txt'], f'at-{i["cor"]}' if i['cor'] else ''), _cel(i['sub'])]} for i in b['itens']])]


def _aviso(b):
    return [_lado_a_lado([([_p(b['titulo'], 9, True), _p(b['txt'], 8, cor=MUT)], '')], 1, ROXO)]


def _texto(b):
    saida = _titulo(b)
    for g in b['grupos']:
        saida.append(_p(g['tit'], 9, True, COR.get(g['cor'], ROXO)))
        saida += [_p(f'•  {i}', 8) for i in g['itens']] + [Spacer(1, 4)]
    return saida


def _estrategico(b):
    saida = []
    for g in b['grupos']:
        linhas = []
        for l in g['linhas']:
            linhas.append([
                [_p(l['rot'], 8.5, True), _p(l['proj'], 15, True, COR[g['cor']]), _p(f'falta {l["falta"]} no mês', 7, cor=MUT)],
                [_p(', '.join(l['bons']) or 'ninguém projeta a meta ainda', 7, cor=COR['ok'] if l['bons'] else MUT)],
                [_p(', '.join(l['fracos']) or f'{b["quem"]} no ritmo', 7, cor=COR['ruim'] if l['fracos'] else MUT)],
                [_p(l['pct_d1'], 10, True, COR.get(l['cor_d1'], TXT)), _p(f'{l["real_d1"]} de {l["meta_d1"]}', 6.5, cor=MUT)],
                [_p(l['rec'], 7.5)]])
        cab = [_p(t, 7, True, colors.white) for t in ('Pilar (projeção)', 'Puxam para cima', 'Precisam de apoio (quanto por dia)',
                                                      f'D-1 ({b["d1"]})', 'O que fazer')]
        saida += [CondPageBreak(90), _p(f'{g["tit"].upper()}  —  {g["sub"]}', 9, True, COR[g['cor']]), Spacer(1, 3),
                  Table([cab] + linhas, colWidths=[LARGURA * f for f in (.14, .24, .31, .1, .21)], repeatRows=1, style=TableStyle([
                      ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BACKGROUND', (0, 0), (-1, 0), COR[g['cor']]),
                      ('LINEBELOW', (0, 0), (-1, -1), .4, LINHA)]), splitInRow=1), Spacer(1, 8)]
    return saida


def _equipe(b):
    return _titulo(b) + [_tabela([{'rot': 'Nome', 'cls': 'txt'}, {'rot': '', 'cls': 'txt'}],
                                 [{'cels': [_cel(i['nome'], 'nome'), _cel(i['sub'])]} for i in b['itens']])]


DESENHO = {'kpis': _kpis, 'semaforo': _semaforo, 'pilares': _pilares, 'minis': _minis, 'podio': _podio, 'pesos': _pesos, 'svg': _grafico,
           'barras': _barras, 'donuts': _donuts, 'aviso': _aviso, 'texto': _texto, 'estrategico': _estrategico, 'equipe': _equipe}
SO_NA_TELA = {'chips', 'voltar', 'home', 'filtros_extra'}   # navegação: não faz sentido no papel


def _blocos(blocos):
    saida = []
    for b in blocos:
        t = b.get('tipo')
        if t in SO_NA_TELA:
            continue
        if t == 'grade':
            saida += _blocos(b['blocos'])
            continue
        if t == 'bsc_loja':
            saida += _blocos(b['app'])
            continue
        if t == 'secao':
            saida += [CondPageBreak(110), Spacer(1, 4), _p(b['titulo'], 13, True, ROXO)] + ([_p(b['sub'], 7.5, cor=MUT)] if b['sub'] else []) \
                + [Spacer(1, 5)]
            continue
        if t == 'tabela':
            linhas = [l for l in b['linhas'] if not l.get('so_tela')]      # o detalhe que só cabe abrindo na tela
            corpo = [_tabela(b['cols'], linhas, b['total'])] if linhas else [_p(b['vazio'], 8, cor=MUT)]
            saida += [CondPageBreak(80)] + _titulo(b) + corpo + [Spacer(1, 10)]
            continue
        saida += DESENHO[t](b) + [Spacer(1, 10)]
    return saida


def _nome_da_tela(contexto):
    """As Parciais não têm título próprio: "Parciais · Campeonato"."""
    pagina = next((rot for slug, rot, _ic in contexto.get('paginas') or [] if slug == contexto.get('pagina')), '')
    return contexto.get('titulo') or ' · '.join(x for x in ('Parciais', pagina) if x)


def montar(contexto):
    """Os bytes do PDF da página que está no ``contexto`` da tela."""
    _fontes()
    agora = contexto.get('agora') or timezone.localtime()
    escolhas = [v['rot'] for k in ('visoes', 'vers', 'abas') for v in contexto.get(k) or [] if v.get('ativo')]
    f = contexto.get('f') or {}
    nome_pilar = dict(contexto.get('op_pilar') or []).get(f.get('pilar') or contexto.get('pilar') or '')
    sub = ' · '.join(x for x in [f'Dia {contexto["ref"]:%d/%m/%Y}', contexto.get('recorte', ''), *escolhas, nome_pilar] if x)
    titulo = _nome_da_tela(contexto)
    corpo = [_p(titulo, 17, True, ROXO), _p(sub, 9, True)]
    if contexto.get('descricao'):
        corpo.append(_p(contexto['descricao'], 7.5, cor=MUT))
    if not contexto.get('tem_meta', True):
        corpo.append(_p(f'Sem metas cadastradas para {contexto.get("mes_nome", "o mês")}: os percentuais ficam em branco.', 8, True, COR['atencao']))
    corpo.append(Spacer(1, 8))
    corpo += _blocos(contexto['blocos'])

    def rodape(tela, doc):
        tela.saveState()
        tela.setFont(N, 6.5)
        x = MARGEM
        for cor, rot in (('ok', 'na meta'), ('atencao', 'perto (70% ou mais)'), ('ruim', 'longe (menos de 70%)')):
            tela.setFillColor(COR[cor])
            tela.circle(x + 3, 15.2, 2.6, stroke=0, fill=1)
            tela.setFillColor(MUT)
            tela.drawString(x + 9, 13, rot)
            x += 20 + pdfmetrics.stringWidth(rot, N, 6.5)
        tela.drawCentredString(PAGINA[0] / 2, 13, f'Rede Confiança · Vendas · {titulo}')
        tela.drawRightString(PAGINA[0] - MARGEM, 13, f'gerado em {agora:%d/%m/%Y às %H:%M} · página {doc.page}')
        tela.restoreState()
    saida = io.BytesIO()
    SimpleDocTemplate(saida, pagesize=PAGINA, leftMargin=MARGEM, rightMargin=MARGEM, topMargin=24, bottomMargin=28,
                      title=f'{titulo} · {sub}', author='Rede Confiança').build(corpo, onFirstPage=rodape, onLaterPages=rodape)
    return saida.getvalue()


def resposta(contexto):
    nome = slugify(f'{_nome_da_tela(contexto)} {contexto.get("recorte", "")} {contexto["ref"]:%d-%m-%Y}')
    r = HttpResponse(montar(contexto), content_type='application/pdf')
    r['Content-Disposition'] = f'attachment; filename="{nome}.pdf"'
    r['X-Content-Type-Options'] = 'nosniff'
    return r
