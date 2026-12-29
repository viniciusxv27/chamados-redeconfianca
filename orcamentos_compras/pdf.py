"""O orçamento de compra em PDF, com a marca da Rede Confiança e os botões de resposta (29/12/2026).

É o que vai para o grupo do WhatsApp. Os botões são links para ``/orcamentos-compras/<id>/responder/``: o portal abre com a
resposta marcada, a pessoa confirma e fica registrado quem foi (o PDF é o mesmo para o grupo inteiro, então quem diz quem
respondeu é o login do portal).
"""
import io
import logging
import os
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, NextPageTemplate, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)

from .models import PedidoCompra as P
from .models import RespostaCompra as R

logger = logging.getLogger(__name__)

LARANJA, AZUL, NOITE = HexColor('#FF6B35'), HexColor('#2C3E50'), HexColor('#17222E')
TINTA, SUAVE, LINHA, FUNDO = HexColor('#1F2933'), HexColor('#66727F'), HexColor('#E1E6EB'), HexColor('#F5F7F9')
VERDE, VERMELHO, CINZA = HexColor('#15803D'), HexColor('#B91C1C'), HexColor('#475569')
COR_PRIORIDADE = {P.URGENTE: HexColor('#B91C1C'), P.ALTA: HexColor('#C2410C'), P.MEDIA: HexColor('#A16207'), P.BAIXA: HexColor('#15803D')}
COR_STATUS = {P.PENDENTE: AZUL, P.APROVADO: VERDE, P.NEGADO: VERMELHO, P.PARALISADO: CINZA}
LARG, ALT = A4
MARGEM = 36
UTIL = LARG - 2 * MARGEM
MAX_FOTOS = 3
FONTE, NEGRITO = 'OC', 'OC-Bold'


def _fontes():
    if FONTE not in pdfmetrics.getRegisteredFontNames():
        pasta = os.path.join(settings.BASE_DIR, 'static', 'fonts')
        pdfmetrics.registerFont(TTFont(FONTE, os.path.join(pasta, 'DejaVuSans.ttf')))
        pdfmetrics.registerFont(TTFont(NEGRITO, os.path.join(pasta, 'DejaVuSans-Bold.ttf')))
        pdfmetrics.registerFontFamily(FONTE, normal=FONTE, bold=NEGRITO, italic=FONTE, boldItalic=NEGRITO)


def _estilo(tamanho=9, cor=TINTA, negrito=False, entre=None, **kw):
    return ParagraphStyle('oc', fontName=NEGRITO if negrito else FONTE, fontSize=tamanho, leading=entre or tamanho * 1.35, textColor=cor, **kw)


def _limpo(texto):
    """Só o que a fonte desenha (emoji viraria quadrado), já escapado para o Paragraph."""
    glifos = pdfmetrics.getFont(FONTE).face.charToGlyph
    return escape(''.join(c for c in str(texto or '') if c in '\n\t' or ord(c) in glifos)).strip()


def _par(texto, *a, **kw):
    return Paragraph(_limpo(texto).replace('\n', '<br/>'), _estilo(*a, **kw))


def nome_do_pdf(pedido):
    return f'Orcamento-{pedido.pk}-{slugify(pedido.titulo)[:50] or "compra"}.pdf'


def _brl(v):
    from .servicos import brl
    return brl(v)


def _quando(dt):
    return f'{timezone.localtime(dt):%d/%m/%Y às %H:%M}' if dt else '—'


# ---------------------------------------------------------------------------
# Peças
# ---------------------------------------------------------------------------
def _botao(c, x, y, larg, alt, texto, url, cor, vazado=False, tamanho=9.5):
    c.saveState()
    c.setStrokeColor(cor)
    c.setFillColor(white if vazado else cor)
    c.setLineWidth(1.2)
    c.roundRect(x, y, larg, alt, 7, stroke=1, fill=1)
    c.setFillColor(cor if vazado else white)
    c.setFont(NEGRITO, tamanho)
    c.drawCentredString(x + larg / 2, y + alt / 2 - tamanho * .36, texto)
    c.restoreState()
    c.linkURL(url, (x, y, x + larg, y + alt), relative=1, thickness=0)


def _pilula(c, x, y, texto, cor, cheia=True, tamanho=7.6):
    larg = pdfmetrics.stringWidth(texto, NEGRITO, tamanho) + 16
    c.saveState()
    c.setFillColor(cor if cheia else white)
    c.setStrokeColor(cor)
    c.roundRect(x, y, larg, 15, 7.5, stroke=1, fill=1)
    c.setFillColor(white if cheia else cor)
    c.setFont(NEGRITO, tamanho)
    c.drawString(x + 8, y + 4.8, texto)
    c.restoreState()
    return larg


class Pilulas(Flowable):
    def __init__(self, itens):
        super().__init__()
        self.itens = itens

    def wrap(self, larg, _alt):
        return larg, 15

    def draw(self):
        x = 0
        for texto, cor, cheia in self.itens:
            x += _pilula(self.canv, x, 0, texto, cor, cheia) + 6


class Fotos(Flowable):
    """As fotos da descrição lado a lado, cada uma inteira dentro do seu quadro; o toque abre o orçamento no portal."""

    def __init__(self, imagens, url):
        super().__init__()
        self.imagens, self.url = imagens, url

    def wrap(self, larg, _alt):
        self.larg, self.alt = larg, 98
        return larg, self.alt

    def draw(self):
        c, vao = self.canv, 8
        lado = (self.larg - vao * (MAX_FOTOS - 1)) / MAX_FOTOS
        for i, img in enumerate(self.imagens):
            x = i * (lado + vao)
            w, h = img.getSize()
            escala = min((lado - 8) / w, (self.alt - 8) / h)
            c.setFillColor(FUNDO)
            c.setStrokeColor(LINHA)
            c.roundRect(x, 0, lado, self.alt, 7, stroke=1, fill=1)
            c.drawImage(img, x + (lado - w * escala) / 2, (self.alt - h * escala) / 2, w * escala, h * escala)
            c.linkURL(self.url, (x, 0, x + lado, self.alt), relative=1, thickness=0)


class CartaoOpcao(Flowable):
    """Um orçamento: fornecedor, preços, entrega e, com o pedido em aberto, o botão que aprova aquele."""

    BOTAO = 118

    def __init__(self, o, menor, escolhido, url):
        super().__init__()
        self.o, self.url = o, url
        self.cor = VERDE if escolhido else LARANJA if menor else HexColor('#B8C2CC')
        self.selo = ('ESCOLHIDO', VERDE) if escolhido else ('MENOR PREÇO', LARANJA) if menor else None
        arquivos = [a['nome'] for a in o.lista_anexos]
        notas = [_limpo(o.observacao)] if o.observacao else []
        if arquivos:
            notas.append(f'<b>{len(arquivos)} {"anexo" if len(arquivos) == 1 else "anexos"} no portal:</b> ' + _limpo(', '.join(arquivos)[:240]))
        self.nota = Paragraph('<br/>'.join(notas), _estilo(8, SUAVE)) if notas else None

    def wrap(self, larg, _alt):
        self.larg = larg
        selo = pdfmetrics.stringWidth(self.selo[0], NEGRITO, 7.6) + 26 if self.selo else 0
        self.nome = _par(self.o.fornecedor, 11.5, negrito=True)
        self.h_nome = self.nome.wrap(larg - 52 - selo, 400)[1]
        self.h_nota = self.nota.wrap(larg - 34, 400)[1] + 7 if self.nota else 0
        self.alt = 10 + max(self.h_nome, 20) + 8 + 36 + self.h_nota + 9
        return larg, self.alt

    def draw(self):
        c, o, topo = self.canv, self.o, self.alt
        c.setFillColor(white)
        c.setStrokeColor(self.cor if self.selo else LINHA)
        c.setLineWidth(1.3 if self.selo else .9)
        c.roundRect(0, 0, self.larg, topo, 9, stroke=1, fill=1)
        c.saveState()
        borda = c.beginPath()
        borda.roundRect(0, 0, self.larg, topo, 9)
        c.clipPath(borda, stroke=0, fill=0)
        c.setFillColor(self.cor)
        c.rect(0, 0, 5, topo, stroke=0, fill=1)
        c.restoreState()
        y = topo - 10 - max(self.h_nome, 20)
        c.setFillColor(AZUL)
        c.circle(27, topo - 20, 10, stroke=0, fill=1)
        c.setFillColor(white)
        c.setFont(NEGRITO, 10)
        c.drawCentredString(27, topo - 23.6, str(o.ordem))
        self.nome.drawOn(c, 44, topo - 12 - self.h_nome)
        if self.selo:
            larg = pdfmetrics.stringWidth(self.selo[0], NEGRITO, 7.6) + 16
            _pilula(c, self.larg - larg - 12, topo - 27, *self.selo)
        y -= 8
        util = self.larg - 34 - (self.BOTAO + 10 if self.url else 0)
        parc = f'{o.parcelas}x de {_brl(o.valor_parcela)}' if o.valor_parcelado is not None and (o.parcelas or 1) > 1 else ''
        colunas = [('À VISTA', _brl(o.valor_avista), ''), ('PARCELADO', _brl(o.valor_parcelado), parc), ('ENTREGA', o.prazo_entrega or '—', '')]
        for i, (rotulo, valor, sub) in enumerate(colunas):
            x, larg = 17 + util * i / 3, util / 3 - 8
            c.setFillColor(SUAVE)
            c.setFont(NEGRITO, 6.6)
            c.drawString(x, y - 7, rotulo)
            if i < 2:
                tam = 12.5
                while tam > 8 and pdfmetrics.stringWidth(valor, NEGRITO, tam) > larg:
                    tam -= .5
                c.setFillColor(TINTA if valor != '—' else SUAVE)
                c.setFont(NEGRITO, tam)
                c.drawString(x, y - 22, valor)
                c.setFillColor(SUAVE)
                c.setFont(FONTE, 7.6)
                c.drawString(x, y - 33, sub)
            else:
                texto = _par(valor, 9, negrito=valor != '—', entre=10.5)
                h = texto.wrap(larg + 6, 30)[1]
                if h > 24:
                    texto = _par(valor, 7, entre=8.2)
                    h = texto.wrap(larg + 6, 30)[1]
                texto.drawOn(c, x, y - 11 - h)
        if self.url:
            _botao(c, self.larg - self.BOTAO - 12, y - 32, self.BOTAO, 28, '✓  Aprovar este', self.url, VERDE)
        if self.nota:
            self.nota.drawOn(c, 17, 9)


class Botoes(Flowable):
    """A linha de botões: [(texto, url, cor, vazado)]."""

    def __init__(self, itens):
        super().__init__()
        self.itens = itens

    def wrap(self, larg, _alt):
        self.larg = larg
        return larg, 32

    def draw(self):
        vao = 10
        larg = (self.larg - vao * (len(self.itens) - 1)) / len(self.itens)
        for i, (texto, url, cor, vazado) in enumerate(self.itens):
            _botao(self.canv, i * (larg + vao), 0, larg, 32, texto, url, cor, vazado)


class _Canvas(canvas.Canvas):
    """Escreve o rodapé no fim, quando já se sabe quantas páginas são."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._paginas = []

    def showPage(self):
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        agora = _quando(timezone.now())
        for i, estado in enumerate(self._paginas, start=1):
            self.__dict__.update(estado)
            self.setStrokeColor(LINHA)
            self.setLineWidth(.7)
            self.line(MARGEM, 34, LARG - MARGEM, 34)
            self.setFillColor(SUAVE)
            self.setFont(FONTE, 7.2)
            self.drawString(MARGEM, 22, 'Rede Confiança · Orçamentos de Compras')
            self.drawRightString(LARG - MARGEM, 22, f'Gerado em {agora} · página {i} de {len(self._paginas)}')
            super().showPage()
        super().save()


def _topo(pedido, alt):
    """A faixa da marca. Na primeira página, alta e com a logo; nas outras, fina."""
    def desenhar(c, _doc):
        c.saveState()
        faixa = c.beginPath()
        faixa.rect(0, ALT - alt, LARG, alt)
        c.clipPath(faixa, stroke=0, fill=0)
        c.linearGradient(0, ALT, LARG, ALT - alt, (NOITE, AZUL))
        c.setFillColor(LARANJA)
        ponta = c.beginPath()
        ponta.moveTo(LARG - alt * .42, ALT)
        ponta.lineTo(LARG, ALT)
        ponta.lineTo(LARG, ALT - alt)
        ponta.close()
        c.drawPath(ponta, stroke=0, fill=1)
        c.restoreState()
        c.setFillColor(LARANJA)
        c.rect(0, ALT - alt - 3, LARG, 3, stroke=0, fill=1)
        logo = os.path.join(settings.BASE_DIR, 'static', 'images', 'logo-horizontal.png')
        h = alt * .58
        if os.path.exists(logo):
            c.drawImage(logo, MARGEM - 4, ALT - alt / 2 - h / 2, h * 600 / 210, h, mask='auto')
        c.setFillColor(white)
        x = LARG - MARGEM - alt * .42
        if alt > 60:
            c.setFont(FONTE, 8)
            c.drawRightString(x, ALT - alt / 2 + 11, 'ORÇAMENTO DE COMPRA')
            c.setFont(NEGRITO, 25)
            c.drawRightString(x, ALT - alt / 2 - 17, f'#{pedido.pk}')
        else:
            c.setFont(NEGRITO, 10)
            c.drawRightString(x, ALT - alt / 2 - 3.5, f'Orçamento #{pedido.pk}')
    return desenhar


def _fotos(anexos):
    """As imagens da descrição, reduzidas; a que não abrir fica só na lista de anexos."""
    from PIL import Image, ImageOps
    prontas = []
    for a in anexos:
        if len(prontas) == MAX_FOTOS:
            break
        if not a.imagem:
            continue
        try:
            with a.arquivo.open('rb') as arq, Image.open(arq) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail((900, 900))
                if img.mode in ('RGBA', 'LA', 'P'):
                    img = img.convert('RGBA')
                    chapa = Image.new('RGB', img.size, 'white')
                    chapa.paste(img, mask=img.split()[-1])
                    img = chapa
                saida = io.BytesIO()
                img.convert('RGB').save(saida, 'JPEG', quality=82)
        except Exception:  # noqa: BLE001 — uma foto ruim não impede o orçamento de ir
            logger.warning('Orçamentos de compras: a foto %s não entrou no PDF', a.pk, exc_info=True)
            continue
        saida.seek(0)
        prontas.append(ImageReader(saida))
    return prontas


def _titulo(texto):
    return Paragraph(f'<font color="#FF6B35">■</font>  {_limpo(texto)}', _estilo(11.5, AZUL, negrito=True, spaceBefore=4, spaceAfter=7))


def _faixa(partes, cor, fundo):
    t = Table([[partes]], colWidths=[UTIL])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), fundo), ('LINEBEFORE', (0, 0), (0, -1), 4, cor), ('ROUNDEDCORNERS', [6, 6, 6, 6]),
                           ('LEFTPADDING', (0, 0), (-1, -1), 14), ('RIGHTPADDING', (0, 0), (-1, -1), 12),
                           ('TOPPADDING', (0, 0), (-1, -1), 9), ('BOTTOMPADDING', (0, 0), (-1, -1), 10)]))
    return t


def _rastro(respostas):
    cab = [_par(x, 7, white, negrito=True) for x in ('Quem', 'Resposta', 'Orçamento', 'Quando', 'Por onde')]
    linhas = [cab]
    for r in respostas:
        resposta = r.rotulo if r.tipo != R.REABERTURA else 'Reabriu'
        linhas.append([_par(r.nome or '—', 8, negrito=True), _par(resposta + (' (voto)' if r.tipo == R.VOTO else ''), 8, COR_STATUS.get(r.resposta, CINZA), negrito=True),
                       _par(r.fornecedor or '—', 8), _par(_quando(r.em), 8), _par(r.get_origem_display() or '—', 8)])
    t = Table(linhas, colWidths=[UTIL * x for x in (.27, .19, .22, .19, .13)], repeatRows=1)
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), AZUL), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LINEBELOW', (0, 1), (-1, -1), .6, LINHA),
                           ('LEFTPADDING', (0, 0), (-1, -1), 8), ('RIGHTPADDING', (0, 0), (-1, -1), 5), ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
    return t


# ---------------------------------------------------------------------------
# O documento
# ---------------------------------------------------------------------------
def gerar_pdf(pedido):
    """Os bytes do PDF: pronto para responder enquanto o pedido está em aberto; depois, com a resposta e quem a deu."""
    from .servicos import link, nome
    _fontes()
    opcoes = list(pedido.opcoes.prefetch_related('anexos'))
    anexos = list(pedido.anexos.all())
    respostas = list(pedido.respostas.all())
    aberto = pedido.status == P.PENDENTE
    portal = link(pedido)

    def responder(resposta, opcao=None):
        return link(pedido, 'responder', r=resposta, **({'o': opcao.pk} if opcao else {}))

    h = [Pilulas([(f'Prioridade {pedido.get_prioridade_display().lower()}', COR_PRIORIDADE.get(pedido.prioridade, CINZA), True),
                  (pedido.get_status_display(), COR_STATUS.get(pedido.status, CINZA), False)]), Spacer(1, 9),
         _par(pedido.titulo, 17, AZUL, negrito=True, entre=21), Spacer(1, 4),
         _par(f'Pedido por {nome(pedido.criado_por)} em {_quando(pedido.criado_em)}', 8.4, SUAVE), Spacer(1, 11)]
    if not aberto:
        cor = COR_STATUS[pedido.status]
        texto = pedido.get_status_display() + (f': {pedido.opcao_aprovada.fornecedor}, {_brl(pedido.opcao_aprovada.menor_valor)}' if pedido.opcao_aprovada else '')
        partes = [_par(texto, 13, cor, negrito=True), _par(f'Respondido por {nome(pedido.decidido_por)} em {_quando(pedido.decidido_em)}', 8.6, TINTA)]
        if pedido.decisao_obs:
            partes += [Spacer(1, 3), _par(f'“{pedido.decisao_obs}”', 9, TINTA)]
        h += [_faixa(partes, cor, FUNDO), Spacer(1, 11)]
    if pedido.descricao:
        h += [_par(pedido.descricao[:2500], 9.6, TINTA, entre=14), Spacer(1, 10)]
    fotos = _fotos(anexos)
    if fotos:
        h += [Fotos(fotos, portal), Spacer(1, 6)]
    if anexos:
        nomes = _limpo(', '.join(a.titulo for a in anexos)[:300])
        h += [Paragraph(f'<b>{len(anexos)} {"anexo" if len(anexos) == 1 else "anexos"}:</b> {nomes} · <a href="{escape(portal)}" color="#C2410C"><b>abrir no portal</b></a>', _estilo(8, SUAVE)), Spacer(1, 10)]

    valores = [o.menor_valor for o in opcoes if o.menor_valor is not None]
    menor, maior = min(valores, default=None), max(valores, default=None)
    h.append(_titulo('Compare os orçamentos' if len(opcoes) > 1 else 'Orçamento'))
    if len(valores) > 1 and maior > menor:
        barato = next(o for o in opcoes if o.menor_valor == menor)
        h += [_par(f'O menor é {barato.fornecedor}, {_brl(menor)}: {_brl(maior - menor)} a menos que o mais caro ({(maior - menor) / maior * 100:.0f}%).', 8.8, SUAVE), Spacer(1, 8)]
    for o in opcoes:
        h += [CartaoOpcao(o, len(opcoes) > 1 and o.menor_valor == menor, o.pk == pedido.opcao_aprovada_id, responder(P.APROVADO, o) if aberto else ''), Spacer(1, 7)]
    if aberto:
        h.append(KeepTogether([Spacer(1, 3), Botoes([('✕  Negar', responder(P.NEGADO), VERMELHO, True), ('Paralisar', responder(P.PARALISADO), CINZA, True),
                                                     ('Abrir no portal', portal, AZUL, False)]), Spacer(1, 8),
                               _par('Toque em um botão: o portal abre com a resposta marcada e é só confirmar. Fica registrado quem respondeu, o dia e a hora. Quem responde é a Diretoria.', 8, SUAVE)]))
    if respostas:
        h += [Spacer(1, 12), CondPageBreak(90), _titulo('Quem respondeu'), _rastro(respostas)]
    if not aberto:
        h += [Spacer(1, 14), Botoes([('Abrir no portal', portal, AZUL, False)])]

    saida = io.BytesIO()
    doc = BaseDocTemplate(saida, pagesize=A4, title=f'Orçamento de compra #{pedido.pk}: {pedido.titulo}', author='Rede Confiança', subject='Orçamentos de Compras')
    zero = {'leftPadding': 0, 'rightPadding': 0, 'topPadding': 0, 'bottomPadding': 0}
    doc.addPageTemplates([
        PageTemplate('primeira', [Frame(MARGEM, 44, UTIL, ALT - 44 - 84 - 21, **zero)], onPage=_topo(pedido, 84)),
        PageTemplate('demais', [Frame(MARGEM, 44, UTIL, ALT - 44 - 42 - 21, **zero)], onPage=_topo(pedido, 42))])
    doc.build([NextPageTemplate('demais'), *h], canvasmaker=_Canvas)
    return saida.getvalue()
