"""DANFE em PDF (retrato, A4) gerada do XML da NF-e — autorizada (nfeProc) ou prévia.

Segue o leiaute do Manual de Orientação do Contribuinte (o mesmo dos conversores
de XML para DANFE): canhoto, identificação do emitente, quadro DANFE (entrada/
saída, número, série, folha), código de barras CODE-128C da chave, natureza da
operação e protocolo, inscrições, destinatário, fatura/duplicatas, cálculo do
imposto (9 colunas por linha), transportador e volumes, produtos/serviços (15
colunas), cálculo do ISSQN e dados adicionais. As folhas seguintes repetem o
cabeçalho e continuam os itens. Homologação e prévia saem com a marca "SEM VALOR
FISCAL"; nota cancelada, com "CANCELADA".
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from lxml import etree
from reportlab.graphics.barcode import code128
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

NS = 'http://www.portalfiscal.inf.br/nfe'
LARGURA, ALTURA = A4
MARGEM = 6 * mm
UTIL = LARGURA - 2 * MARGEM
FONTE, NEGRITO = 'Helvetica', 'Helvetica-Bold'
LINHA = 7.2 * mm          # altura das caixas comuns
ROTULO = 5.0              # fonte dos rótulos
TITULO_H = 9              # altura do título de cada bloco
ITEM_FONTE, ITEM_LINHA = 5.8, 6.6
ADIC_H = 30 * mm          # quadro de dados adicionais


def _t(el, caminho):
    if el is None:
        return ''
    achado = el.find('/'.join(f'{{{NS}}}{p}' for p in caminho.split('/')))
    return (achado.text or '').strip() if achado is not None and achado.text else ''


def _q(el, tag):
    return el.find(f'{{{NS}}}{tag}') if el is not None else None


def _moeda(valor):
    try:
        numero = Decimal(valor or '0')
    except InvalidOperation:
        return valor
    return f'{numero:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _numero(valor, casas=4):
    if valor in (None, ''):
        return ''
    try:
        numero = Decimal(valor)
    except InvalidOperation:
        return valor
    texto = f'{numero:,.{casas}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    if ',' in texto:
        inteiro, frac = texto.split(',')
        frac = frac.rstrip('0').ljust(2, '0')
        texto = f'{inteiro},{frac}'
    return texto


def _peso(valor):
    return _numero(valor, 3) if valor else ''


def _doc(valor):
    d = ''.join(c for c in (valor or '') if c.isdigit())
    if len(d) == 14:
        return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}'
    if len(d) == 11:
        return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}'
    return valor or ''


def _data(valor, hora=False):
    if not valor:
        return ''
    try:
        momento = datetime.fromisoformat(valor)
    except ValueError:
        return valor[11:19] if hora else (valor[8:10] + '/' + valor[5:7] + '/' + valor[:4] if len(valor) >= 10 else valor)
    return momento.strftime('%H:%M:%S' if hora else '%d/%m/%Y')


def _cep(valor):
    return f'{valor[:5]}-{valor[5:]}' if len(valor) == 8 else valor


def _fone(valor):
    d = ''.join(c for c in (valor or '') if c.isdigit())
    if len(d) == 10:
        return f'({d[:2]}) {d[2:6]}-{d[6:]}'
    if len(d) == 11:
        return f'({d[:2]}) {d[2:7]}-{d[7:]}'
    return valor or ''


def _chave_formatada(chave):
    return ' '.join(chave[i:i + 4] for i in range(0, len(chave), 4))


def _numero_nf(valor):
    try:
        return f'{int(valor or 0):011,d}'.replace(',', '.')
    except ValueError:
        return valor


def _serie(valor):
    try:
        return f'{int(valor or 0):03d}'
    except ValueError:
        return valor


def _ler_xml(xml_texto):
    """Aceita texto ou bytes, com ou sem declaração/BOM (a declaração de encoding não vale para texto)."""
    if isinstance(xml_texto, bytes):
        try:
            xml_texto = xml_texto.decode('utf-8')
        except UnicodeDecodeError:
            xml_texto = xml_texto.decode('latin-1')
    xml_texto = xml_texto.lstrip('﻿').strip()
    xml_texto = re.sub(r'^<\?xml[^>]*\?>', '', xml_texto).strip()
    return etree.fromstring(xml_texto.encode('utf-8'), parser=etree.XMLParser(huge_tree=True, resolve_entities=False))


def _encaixar(texto, fonte, tamanho, largura, minimo=4.6):
    """Diminui a fonte até caber numa linha; se nem assim couber, corta com reticências."""
    texto = str(texto)
    while tamanho > minimo and stringWidth(texto, fonte, tamanho) > largura:
        tamanho -= 0.2
    if stringWidth(texto, fonte, tamanho) > largura:
        while texto and stringWidth(texto + '…', fonte, tamanho) > largura:
            texto = texto[:-1]
        texto += '…'
    return texto, tamanho


class _Desenho:
    def __init__(self, c):
        self.c = c

    def caixa(self, x, y, w, h, rotulo='', valor='', tamanho=7.6, negrito=False, alinhar='esq', varias=False):
        """y é o topo da caixa (de cima para baixo). ``varias``: o valor quebra em linhas a partir do topo."""
        c = self.c
        c.setLineWidth(0.5)
        c.rect(x, y - h, w, h)
        if rotulo:
            texto, tam = _encaixar(rotulo.upper(), FONTE, ROTULO, w - 2.4)
            c.setFont(FONTE, tam)
            c.drawString(x + 1.2, y - 5.6, texto)
        if valor in ('', None):
            return
        fonte = NEGRITO if negrito else FONTE
        if varias:
            topo = y - (12 if rotulo else 3)
            disponivel = topo - (y - h) - 1.5
            linhas = simpleSplit(str(valor), fonte, tamanho, w - 3)
            while tamanho > 4.8 and len(linhas) * (tamanho + 1) > disponivel:
                tamanho -= 0.2
                linhas = simpleSplit(str(valor), fonte, tamanho, w - 3)
            caber = max(1, int(disponivel // (tamanho + 1)))
            if len(linhas) > caber:
                linhas = linhas[:caber]
                linhas[-1] = _encaixar(linhas[-1] + ' (continua no XML)', fonte, tamanho, w - 3, minimo=tamanho)[0]
            c.setFont(fonte, tamanho)
            for i, linha in enumerate(linhas):
                c.drawString(x + 1.5, topo - i * (tamanho + 1), linha)
            return
        texto, tam = _encaixar(valor, fonte, tamanho, w - 3)
        c.setFont(fonte, tam)
        base = y - h + 2.6
        if alinhar == 'dir':
            c.drawRightString(x + w - 1.5, base, texto)
        elif alinhar == 'centro':
            c.drawCentredString(x + w / 2, base, texto)
        else:
            c.drawString(x + 1.5, base, texto)

    def linha_de_caixas(self, y, celulas, h=LINHA):
        """celulas: (fração da largura, rótulo, valor, opções). Desenha da esquerda para a direita."""
        x = MARGEM
        total = sum(f for f, *_ in celulas)
        for i, (fracao, rotulo, valor, *op) in enumerate(celulas):
            w = UTIL * fracao / total if i < len(celulas) - 1 else MARGEM + UTIL - x
            self.caixa(x, y, w, h, rotulo, valor, **(op[0] if op else {}))
            x += w
        return y - h

    def titulo(self, y, texto):
        self.c.setFont(NEGRITO, 6.2)
        self.c.drawString(MARGEM, y - 6.8, texto.upper())
        return y - TITULO_H


COLUNAS = [  # rótulo, peso da largura, alinhamento
    ('CÓDIGO\nPRODUTO', 40, 'esq'), ('DESCRIÇÃO DO PRODUTO / SERVIÇO', 150, 'esq'), ('NCM/SH', 30, 'centro'),
    ('O/CST', 19, 'centro'), ('CFOP', 19, 'centro'), ('UN', 17, 'centro'), ('QUANT.', 30, 'dir'),
    ('VALOR\nUNIT.', 34, 'dir'), ('VALOR\nTOTAL', 35, 'dir'), ('VALOR\nDESC.', 28, 'dir'), ('B.CÁLC.\nICMS', 33, 'dir'),
    ('VALOR\nICMS', 30, 'dir'), ('VALOR\nIPI', 27, 'dir'), ('ALÍQ.\nICMS', 19, 'dir'), ('ALÍQ.\nIPI', 19, 'dir'),
]
_ESCALA = UTIL / sum(w for _, w, _ in COLUNAS)
LARGURAS = [w * _ESCALA for _, w, _ in COLUNAS]


def _itens(inf):
    linhas = []
    for det in inf.findall(f'{{{NS}}}det'):
        prod, imposto = _q(det, 'prod'), _q(det, 'imposto')
        icms = _q(imposto, 'ICMS')
        grupo = icms[0] if icms is not None and len(icms) else None
        cst = (_t(grupo, 'orig') + (_t(grupo, 'CST') or _t(grupo, 'CSOSN'))) if grupo is not None else ''
        ipi = _q(_q(imposto, 'IPI'), 'IPITrib')
        descricao = _t(prod, 'xProd')
        if _t(det, 'infAdProd'):
            descricao += '\n' + _t(det, 'infAdProd')
        bc_icms = _t(grupo, 'vBC')
        linhas.append([
            _t(prod, 'cProd'), descricao, _t(prod, 'NCM'), cst, _t(prod, 'CFOP'), _t(prod, 'uCom'),
            _numero(_t(prod, 'qCom')), _numero(_t(prod, 'vUnCom'), 10), _moeda(_t(prod, 'vProd')),
            _moeda(_t(prod, 'vDesc')) if _t(prod, 'vDesc') else '0,00',
            _moeda(bc_icms) if bc_icms else '0,00', _moeda(_t(grupo, 'vICMS')) if _t(grupo, 'vICMS') else '0,00',
            _moeda(_t(ipi, 'vIPI')) if _t(ipi, 'vIPI') else '0,00',
            _numero(_t(grupo, 'pICMS'), 2) if _t(grupo, 'pICMS') else '0,00',
            _numero(_t(ipi, 'pIPI'), 2) if _t(ipi, 'pIPI') else '0,00',
        ])
    return linhas


def _quebrar(texto, fonte, tamanho, largura):
    """simpleSplit quebra só em espaço; palavra maior que a coluna (código, xPed…) é cortada por letra."""
    linhas = []
    for linha in simpleSplit(texto, fonte, tamanho, largura) or ['']:
        while stringWidth(linha, fonte, tamanho) > largura and len(linha) > 1:
            corte = len(linha) - 1
            while corte > 1 and stringWidth(linha[:corte], fonte, tamanho) > largura:
                corte -= 1
            linhas.append(linha[:corte])
            linha = linha[corte:]
        linhas.append(linha)
    return linhas


def _partes_do_item(valores):
    partes = []
    for v, largura in zip(valores, LARGURAS):
        trechos = []
        for pedaco in str(v).split('\n'):
            trechos += _quebrar(pedaco, FONTE, ITEM_FONTE, largura - 2.4)
        partes.append(trechos)
    return partes


def _altura_item(valores):
    return max(len(p) for p in _partes_do_item(valores)) * ITEM_LINHA + 2.4


def gerar(xml_texto, previa='', correcoes=None, cancelada=False):
    """PDF (bytes). ``previa``: texto da faixa quando a nota não está autorizada.
    ``cancelada``: marca d'água "CANCELADA" (a nota foi cancelada depois de autorizada)."""
    raiz = _ler_xml(xml_texto)
    if raiz.find(f'.//{{{NS}}}infNFe') is None:
        raise ValueError('O XML não é de uma NF-e (sem infNFe).')
    # Primeira passada só conta as folhas; a segunda desenha com o total certo ("Folha 1/3").
    _, folhas = _desenhar(raiz, previa, correcoes, cancelada, folhas=0)
    pdf, _ = _desenhar(raiz, previa, correcoes, cancelada, folhas=folhas)
    return pdf


def _desenhar(raiz, previa, correcoes, cancelada, folhas):
    inf = raiz.find(f'.//{{{NS}}}infNFe')
    prot = raiz.find(f'.//{{{NS}}}protNFe/{{{NS}}}infProt')
    ide, emit, dest = _q(inf, 'ide'), _q(inf, 'emit'), _q(inf, 'dest')
    total = inf.find(f'{{{NS}}}total/{{{NS}}}ICMSTot')
    issqn = inf.find(f'{{{NS}}}total/{{{NS}}}ISSQNtot')
    chave = (inf.get('Id') or '')[3:]
    if len(chave) != 44 and prot is not None and len(_t(prot, 'chNFe')) == 44:
        chave = _t(prot, 'chNFe')
    homologacao = _t(ide, 'tpAmb') == '2'
    linhas_itens = _itens(inf)

    saida = io.BytesIO()
    c = canvas.Canvas(saida, pagesize=A4)
    c.setTitle(f'DANFE NF-e {_t(ide, "nNF")} — {_t(emit, "xNome")}')
    c.setAuthor(_t(emit, 'xNome'))
    c.setSubject(f'Chave de acesso {chave}')
    d = _Desenho(c)
    numero, serie = _numero_nf(_t(ide, 'nNF')), _serie(_t(ide, 'serie'))

    def marca_dagua():
        if not (homologacao or previa or cancelada):
            return
        c.saveState()
        c.setFillColorRGB(0.86, 0.86, 0.86) if not cancelada else c.setFillColorRGB(0.93, 0.78, 0.78)
        c.setFont(NEGRITO, 64 if cancelada else 46)
        c.translate(LARGURA / 2, ALTURA / 2 - 40)
        c.rotate(40)
        c.drawCentredString(0, 0, 'CANCELADA' if cancelada else 'SEM VALOR FISCAL')
        c.restoreState()
        faixa = previa or ('NF-E CANCELADA PELO EMITENTE' if cancelada
                           else 'EMITIDA EM AMBIENTE DE HOMOLOGAÇÃO — SEM VALOR FISCAL')
        c.setFont(NEGRITO, 7.5)
        c.setFillColorRGB(0.75, 0.1, 0.1)
        c.drawCentredString(LARGURA / 2, ALTURA - MARGEM + 2.5, faixa)
        c.setFillColorRGB(0, 0, 0)

    def rodape(folha):
        c.setFont(FONTE, 5)
        c.setFillColorRGB(0.35, 0.35, 0.35)
        c.drawString(MARGEM, 2.6 * mm, f'DANFE gerada a partir do XML da NF-e · impressa em '
                     f'{datetime.now().strftime("%d/%m/%Y %H:%M")}')
        c.drawRightString(MARGEM + UTIL, 2.6 * mm, f'Folha {folha}/{folhas or "?"}')
        c.setFillColorRGB(0, 0, 0)

    def cabecalho(y, folha):
        """Emitente | DANFE | código de barras; natureza e protocolo; inscrições."""
        h = 32 * mm
        w_emit, w_danfe = UTIL * 0.385, UTIL * 0.165
        w_barra = UTIL - w_emit - w_danfe
        x = MARGEM
        c.setLineWidth(0.5)
        c.rect(x, y - h, w_emit, h)
        c.setFont(FONTE, ROTULO)
        c.drawString(x + 1.2, y - 5.6, 'IDENTIFICAÇÃO DO EMITENTE')
        nome = _t(emit, 'xNome')
        tam = 10
        linhas_nome = simpleSplit(nome, NEGRITO, tam, w_emit - 8)
        while len(linhas_nome) > 2 and tam > 7:
            tam -= 0.5
            linhas_nome = simpleSplit(nome, NEGRITO, tam, w_emit - 8)
        c.setFont(NEGRITO, tam)
        topo = y - 20
        for i, linha in enumerate(linhas_nome[:3]):
            c.drawCentredString(x + w_emit / 2, topo - i * (tam + 1.5), linha)
        end = _q(emit, 'enderEmit')
        endereco = [
            ', '.join(p for p in (_t(end, 'xLgr'), _t(end, 'nro'), _t(end, 'xCpl')) if p),
            ' - '.join(p for p in (_t(end, 'xBairro'), f"CEP {_cep(_t(end, 'CEP'))}" if _t(end, 'CEP') else '') if p),
            f"{_t(end, 'xMun')} - {_t(end, 'UF')}",
            f"Fone: {_fone(_t(end, 'fone'))}" if _t(end, 'fone') else '',
        ]
        base = topo - len(linhas_nome[:3]) * (tam + 1.5) - 4
        for i, linha in enumerate(p for p in endereco if p):
            texto, t2 = _encaixar(linha, FONTE, 7, w_emit - 6)
            c.setFont(FONTE, t2)
            c.drawCentredString(x + w_emit / 2, base - i * 8.4, texto)
        x += w_emit
        c.rect(x, y - h, w_danfe, h)
        meio = x + w_danfe / 2
        c.setFont(NEGRITO, 13)
        c.drawCentredString(meio, y - 13, 'DANFE')
        c.setFont(FONTE, 6)
        c.drawCentredString(meio, y - 20.5, 'DOCUMENTO AUXILIAR DA')
        c.drawCentredString(meio, y - 27, 'NOTA FISCAL ELETRÔNICA')
        c.setFont(FONTE, 6.6)
        c.drawString(x + 5, y - 38, '0 - ENTRADA')
        c.drawString(x + 5, y - 46, '1 - SAÍDA')
        c.rect(x + w_danfe - 20, y - 48.5, 13, 13)
        c.setFont(NEGRITO, 10)
        c.drawCentredString(x + w_danfe - 13.5, y - 45.3, _t(ide, 'tpNF'))
        c.setFont(NEGRITO, 8.4)
        c.drawCentredString(meio, y - 61, f'Nº {numero}')
        c.drawCentredString(meio, y - 70.5, f'SÉRIE {serie}')
        c.setFont(FONTE, 7.2)
        c.drawCentredString(meio, y - 80, f'FOLHA {folha}/{folhas or "?"}')
        x += w_danfe
        c.rect(x, y - h, w_barra, h)
        if len(chave) == 44 and chave.isdigit():
            largura_barra = 0.27 * mm
            barra = code128.Code128(chave, barHeight=11.5 * mm, barWidth=largura_barra, quiet=False)
            if barra.width > w_barra - 10:
                largura_barra *= (w_barra - 10) / barra.width
                barra = code128.Code128(chave, barHeight=11.5 * mm, barWidth=largura_barra, quiet=False)
            barra.drawOn(c, x + (w_barra - barra.width) / 2, y - 14 * mm)
        c.line(x, y - 15.5 * mm, x + w_barra, y - 15.5 * mm)
        c.setFont(FONTE, ROTULO)
        c.drawString(x + 1.2, y - 15.5 * mm - 5.6, 'CHAVE DE ACESSO')
        c.setFont(NEGRITO, 8)
        c.drawCentredString(x + w_barra / 2, y - 15.5 * mm - 14.5, _chave_formatada(chave))
        c.line(x, y - 23 * mm, x + w_barra, y - 23 * mm)
        c.setFont(FONTE, 6.8)
        c.drawCentredString(x + w_barra / 2, y - 23 * mm - 10, 'Consulta de autenticidade no portal nacional da NF-e')
        c.drawCentredString(x + w_barra / 2, y - 23 * mm - 18.5,
                            'www.nfe.fazenda.gov.br/portal ou no site da Sefaz Autorizadora')
        y -= h
        protocolo = ''
        if prot is not None and _t(prot, 'nProt'):
            protocolo = f"{_t(prot, 'nProt')} - {_data(_t(prot, 'dhRecbto'))} {_data(_t(prot, 'dhRecbto'), hora=True)}"
        y = d.linha_de_caixas(y, [
            (0.55, 'Natureza da operação', _t(ide, 'natOp')),
            (0.45, 'Protocolo de autorização de uso', protocolo or (previa or 'SEM PROTOCOLO DE AUTORIZAÇÃO'),
             {'negrito': True, 'alinhar': 'centro'}),
        ])
        y = d.linha_de_caixas(y, [
            (1, 'Inscrição estadual', _t(emit, 'IE')),
            (1, 'Inscrição estadual do subst. trib.', _t(emit, 'IEST')),
            (1, 'CNPJ / CPF', _doc(_t(emit, 'CNPJ') or _t(emit, 'CPF'))),
        ])
        return y

    def cabecalho_itens(y):
        y = d.titulo(y, 'Dados dos produtos / serviços')
        x = MARGEM
        h = 13
        c.setLineWidth(0.5)
        for (rotulo, _w, _a), largura in zip(COLUNAS, LARGURAS):
            c.rect(x, y - h, largura, h)
            partes = rotulo.split('\n')
            for j, parte in enumerate(partes):
                texto, tam = _encaixar(parte, FONTE, 5, largura - 1.6)
                c.setFont(FONTE, tam)
                yy = y - (8 if len(partes) == 1 else 5.4 + j * 5.4)
                c.drawCentredString(x + largura / 2, yy, texto)
            x += largura
        return y - h

    def corpo_itens(topo, fundo):
        """Linhas verticais das colunas do topo até o fundo da área (como no papel)."""
        c.setLineWidth(0.5)
        c.rect(MARGEM, fundo, UTIL, topo - fundo)
        x = MARGEM
        c.setLineWidth(0.3)
        for largura in LARGURAS[:-1]:
            x += largura
            c.line(x, topo, x, fundo)

    def linha_item(y, valores, ultima_linha_da_area):
        partes = _partes_do_item(valores)
        altura = max(len(p) for p in partes) * ITEM_LINHA + 2.4
        x = MARGEM
        for i, (p, largura) in enumerate(zip(partes, LARGURAS)):
            alinhar = COLUNAS[i][2]
            for j, trecho in enumerate(p):
                yy = y - 6.6 - j * ITEM_LINHA
                fonte = FONTE
                c.setFont(fonte, ITEM_FONTE)
                if alinhar == 'dir':
                    c.drawRightString(x + largura - 1.2, yy, trecho)
                elif alinhar == 'centro':
                    c.drawCentredString(x + largura / 2, yy, trecho)
                else:
                    c.drawString(x + 1.2, yy, trecho)
            x += largura
        if not ultima_linha_da_area:
            c.saveState()
            c.setStrokeColorRGB(0.72, 0.72, 0.72)
            c.setLineWidth(0.25)
            c.setDash(1, 1.5)
            c.line(MARGEM, y - altura, MARGEM + UTIL, y - altura)
            c.restoreState()
        return y - altura

    # ── Folha 1 ──
    marca_dagua()
    y = ALTURA - MARGEM
    # Canhoto
    h = 15 * mm
    w_num = UTIL * 0.17
    w_txt = UTIL - w_num
    c.setLineWidth(0.5)
    c.rect(MARGEM, y - h, w_txt, h)
    c.setFont(FONTE, 5.6)
    end_dest = _q(dest, 'enderDest')
    recebemos = (f"RECEBEMOS DE {_t(emit, 'xNome')} OS PRODUTOS E/OU SERVIÇOS CONSTANTES DA NOTA FISCAL ELETRÔNICA "
                 f"INDICADA AO LADO. EMISSÃO: {_data(_t(ide, 'dhEmi'))} - VALOR TOTAL: R$ {_moeda(_t(total, 'vNF'))} - "
                 f"DESTINATÁRIO: {_t(dest, 'xNome')} - "
                 f"{', '.join(p for p in (_t(end_dest, 'xLgr'), _t(end_dest, 'nro'), _t(end_dest, 'xBairro')) if p)} "
                 f"{_t(end_dest, 'xMun')}-{_t(end_dest, 'UF')}").upper()
    for i, linha in enumerate(simpleSplit(recebemos, FONTE, 5.6, w_txt - 4)[:3]):
        c.drawString(MARGEM + 2, y - 6.5 - i * 6.3, linha)
    c.line(MARGEM, y - 7.6 * mm, MARGEM + w_txt, y - 7.6 * mm)
    c.line(MARGEM + w_txt * 0.25, y - 7.6 * mm, MARGEM + w_txt * 0.25, y - h)
    c.setFont(FONTE, ROTULO)
    c.drawString(MARGEM + 1.2, y - 7.6 * mm - 5.6, 'DATA DE RECEBIMENTO')
    c.drawString(MARGEM + w_txt * 0.25 + 1.2, y - 7.6 * mm - 5.6, 'IDENTIFICAÇÃO E ASSINATURA DO RECEBEDOR')
    c.rect(MARGEM + w_txt, y - h, w_num, h)
    c.setFont(NEGRITO, 10)
    c.drawCentredString(MARGEM + w_txt + w_num / 2, y - 12, 'NF-e')
    c.setFont(NEGRITO, 8)
    c.drawCentredString(MARGEM + w_txt + w_num / 2, y - 24, f'Nº {numero}')
    c.drawCentredString(MARGEM + w_txt + w_num / 2, y - 34, f'SÉRIE {serie}')
    y -= h
    c.setDash(3, 2)
    c.setLineWidth(0.4)
    c.line(MARGEM, y - 3.5, MARGEM + UTIL, y - 3.5)
    c.setDash()
    y -= 7
    y = cabecalho(y, 1)

    # Destinatário / remetente
    y = d.titulo(y, 'Destinatário / remetente')
    y = d.linha_de_caixas(y, [
        (0.60, 'Nome / razão social', _t(dest, 'xNome')),
        (0.24, 'CNPJ / CPF', _doc(_t(dest, 'CNPJ') or _t(dest, 'CPF') or _t(dest, 'idEstrangeiro')), {'alinhar': 'centro'}),
        (0.16, 'Data da emissão', _data(_t(ide, 'dhEmi')), {'alinhar': 'centro'}),
    ])
    y = d.linha_de_caixas(y, [
        (0.46, 'Endereço', ', '.join(p for p in (_t(end_dest, 'xLgr'), _t(end_dest, 'nro'), _t(end_dest, 'xCpl')) if p)),
        (0.26, 'Bairro / distrito', _t(end_dest, 'xBairro')),
        (0.12, 'CEP', _cep(_t(end_dest, 'CEP')), {'alinhar': 'centro'}),
        (0.16, 'Data da saída/entrada', _data(_t(ide, 'dhSaiEnt')), {'alinhar': 'centro'}),
    ])
    y = d.linha_de_caixas(y, [
        (0.38, 'Município', _t(end_dest, 'xMun')),
        (0.06, 'UF', _t(end_dest, 'UF'), {'alinhar': 'centro'}),
        (0.18, 'Fone / fax', _fone(_t(end_dest, 'fone')), {'alinhar': 'centro'}),
        (0.22, 'Inscrição estadual', _t(dest, 'IE'), {'alinhar': 'centro'}),
        (0.16, 'Hora da saída/entrada', _data(_t(ide, 'dhSaiEnt'), hora=True), {'alinhar': 'centro'}),
    ])

    # Fatura / duplicatas
    cobr = _q(inf, 'cobr')
    if cobr is not None:
        y = d.titulo(y, 'Fatura / duplicata')
        fat = _q(cobr, 'fat')
        duplicatas = cobr.findall(f'{{{NS}}}dup')
        if duplicatas:
            por_linha = 7
            w = UTIL / por_linha
            for i in range(0, len(duplicatas), por_linha):
                for j, dup in enumerate(duplicatas[i:i + por_linha]):
                    x = MARGEM + j * w
                    c.setLineWidth(0.5)
                    c.rect(x, y - 21, w, 21)
                    for k, (rot, val) in enumerate((('Núm.', _t(dup, 'nDup')), ('Venc.', _data(_t(dup, 'dVenc'))),
                                                    ('Valor', 'R$ ' + _moeda(_t(dup, 'vDup'))))):
                        c.setFont(FONTE, 5.4)
                        c.drawString(x + 1.5, y - 6 - k * 6.4, rot)
                        texto, tam = _encaixar(val, NEGRITO, 6.4, w - 20)
                        c.setFont(NEGRITO, tam)
                        c.drawRightString(x + w - 1.5, y - 6 - k * 6.4, texto)
                y -= 21
        elif fat is not None:
            y = d.linha_de_caixas(y, [
                (1, 'Número da fatura', _t(fat, 'nFat')),
                (1, 'Valor original', _moeda(_t(fat, 'vOrig')), {'alinhar': 'dir'}),
                (1, 'Desconto', _moeda(_t(fat, 'vDesc')), {'alinhar': 'dir'}),
                (1, 'Valor líquido', _moeda(_t(fat, 'vLiq')), {'alinhar': 'dir'}),
            ])

    # Cálculo do imposto
    y = d.titulo(y, 'Cálculo do imposto')
    din = {'alinhar': 'dir'}
    y = d.linha_de_caixas(y, [
        (1.1, 'Base de cálc. do ICMS', _moeda(_t(total, 'vBC')), din),
        (1, 'Valor do ICMS', _moeda(_t(total, 'vICMS')), din),
        (1.1, 'Base de cálc. ICMS S.T.', _moeda(_t(total, 'vBCST')), din),
        (1, 'Valor do ICMS subst.', _moeda(_t(total, 'vST')), din),
        (1, 'V. imp. importação', _moeda(_t(total, 'vII')), din),
        (1, 'V. ICMS UF remet.', _moeda(_t(total, 'vICMSUFRemet')), din),
        (1, 'V. FCP UF dest.', _moeda(_t(total, 'vFCPUFDest')), din),
        (1, 'Valor do PIS', _moeda(_t(total, 'vPIS')), din),
        (1.15, 'V. total produtos', _moeda(_t(total, 'vProd')), {'alinhar': 'dir', 'negrito': True}),
    ])
    y = d.linha_de_caixas(y, [
        (1.1, 'Valor do frete', _moeda(_t(total, 'vFrete')), din),
        (1, 'Valor do seguro', _moeda(_t(total, 'vSeg')), din),
        (1.1, 'Desconto', _moeda(_t(total, 'vDesc')), din),
        (1, 'Outras despesas', _moeda(_t(total, 'vOutro')), din),
        (1, 'Valor total IPI', _moeda(_t(total, 'vIPI')), din),
        (1, 'V. ICMS UF dest.', _moeda(_t(total, 'vICMSUFDest')), din),
        (1, 'V. tot. trib.', _moeda(_t(total, 'vTotTrib')), din),
        (1, 'Valor da COFINS', _moeda(_t(total, 'vCOFINS')), din),
        (1.15, 'V. total da nota', _moeda(_t(total, 'vNF')), {'alinhar': 'dir', 'negrito': True}),
    ])

    # Transportador / volumes
    y = d.titulo(y, 'Transportador / volumes transportados')
    modalidades = {'0': '0-Por conta do Remet', '1': '1-Por conta do Dest', '2': '2-Por conta de Terceiros',
                   '3': '3-Próprio por conta do Remet', '4': '4-Próprio por conta do Dest', '9': '9-Sem Transporte'}
    transp = _q(inf, 'transp')
    transporta = _q(transp, 'transporta')
    veiculo = _q(transp, 'veicTransp')
    volumes = transp.findall(f'{{{NS}}}vol') if transp is not None else []

    def soma(tag):
        valores = [_t(v, tag) for v in volumes if _t(v, tag)]
        if not valores:
            return ''
        try:
            return str(sum(Decimal(v) for v in valores))
        except InvalidOperation:
            return valores[0]

    primeiro = volumes[0] if volumes else None
    y = d.linha_de_caixas(y, [
        (0.30, 'Nome / razão social', _t(transporta, 'xNome')),
        (0.17, 'Frete por conta', modalidades.get(_t(transp, 'modFrete'), _t(transp, 'modFrete'))),
        (0.11, 'Código ANTT', _t(veiculo, 'RNTC'), {'alinhar': 'centro'}),
        (0.11, 'Placa do veículo', _t(veiculo, 'placa'), {'alinhar': 'centro'}),
        (0.05, 'UF', _t(veiculo, 'UF'), {'alinhar': 'centro'}),
        (0.26, 'CNPJ / CPF', _doc(_t(transporta, 'CNPJ') or _t(transporta, 'CPF')), {'alinhar': 'centro'}),
    ])
    y = d.linha_de_caixas(y, [
        (0.47, 'Endereço', _t(transporta, 'xEnder')),
        (0.22, 'Município', _t(transporta, 'xMun')),
        (0.05, 'UF', _t(transporta, 'UF'), {'alinhar': 'centro'}),
        (0.26, 'Inscrição estadual', _t(transporta, 'IE'), {'alinhar': 'centro'}),
    ])
    y = d.linha_de_caixas(y, [
        (0.12, 'Quantidade', _numero(soma('qVol'), 0) if soma('qVol') else '', {'alinhar': 'dir'}),
        (0.17, 'Espécie', _t(primeiro, 'esp')),
        (0.17, 'Marca', _t(primeiro, 'marca')),
        (0.17, 'Numeração', _t(primeiro, 'nVol')),
        (0.185, 'Peso bruto', _peso(soma('pesoB')), {'alinhar': 'dir'}),
        (0.185, 'Peso líquido', _peso(soma('pesoL')), {'alinhar': 'dir'}),
    ])

    # Itens: a área vai do cabeçalho da tabela até o rodapé (ISSQN + dados adicionais na folha 1).
    tem_issqn = issqn is not None and any(_t(issqn, t) for t in ('vServ', 'vBC', 'vISS'))
    fundo_primeira = MARGEM + ADIC_H + TITULO_H + (LINHA + TITULO_H if tem_issqn else 0)
    y = cabecalho_itens(y)
    topo_area, folha = y, 1
    restante = list(linhas_itens)
    while True:
        fundo = fundo_primeira if folha == 1 else MARGEM + 4
        while restante and y - _altura_item(restante[0]) >= fundo:
            item = restante.pop(0)
            proxima_cabe = bool(restante) and y - _altura_item(item) - _altura_item(restante[0]) >= fundo
            y = linha_item(y, item, ultima_linha_da_area=not proxima_cabe)
        if restante and y == topo_area and folha > 1:
            # Um item maior que a folha inteira: desenha assim mesmo para não travar.
            y = linha_item(y, restante.pop(0), ultima_linha_da_area=True)
        corpo_itens(topo_area, fundo)
        if folha == 1:
            _rodape_primeira(c, d, inf, issqn if tem_issqn else None, emit, previa, correcoes, homologacao, cancelada)
        rodape(folha)
        if not restante:
            break
        c.showPage()
        folha += 1
        marca_dagua()
        y = cabecalho(ALTURA - MARGEM, folha)
        y = cabecalho_itens(y)
        topo_area = y
    c.showPage()
    c.save()
    return saida.getvalue(), folha


def _rodape_primeira(c, d, inf, issqn, emit, previa, correcoes, homologacao, cancelada):
    y = MARGEM + ADIC_H + TITULO_H
    if issqn is not None:
        y += LINHA + TITULO_H
        y = d.titulo(y, 'Cálculo do ISSQN')
        y = d.linha_de_caixas(y, [
            (1, 'Inscrição municipal', _t(emit, 'IM')),
            (1, 'Valor total dos serviços', _moeda(_t(issqn, 'vServ')), {'alinhar': 'dir'}),
            (1, 'Base de cálculo do ISSQN', _moeda(_t(issqn, 'vBC')), {'alinhar': 'dir'}),
            (1, 'Valor do ISSQN', _moeda(_t(issqn, 'vISS')), {'alinhar': 'dir'}),
        ])
    y = d.titulo(y, 'Dados adicionais')
    textos = []
    adic = _q(inf, 'infAdic')
    if _t(adic, 'infAdFisco'):
        textos.append('Inf. fisco: ' + _t(adic, 'infAdFisco'))
    if _t(adic, 'infCpl'):
        textos.append(_t(adic, 'infCpl'))
    for obs in (adic.findall(f'{{{NS}}}obsCont') if adic is not None else []):
        textos.append(f"{obs.get('xCampo') or ''}: {_t(obs, 'xTexto')}".strip(': '))
    for ref in inf.findall(f'{{{NS}}}ide/{{{NS}}}NFref/{{{NS}}}refNFe'):
        if ref.text and ref.text not in ' '.join(textos):
            textos.append(f'NF-e referenciada: {_chave_formatada(ref.text)}')
    for correcao in correcoes or []:
        textos.append(f'Carta de correção {correcao}')
    if homologacao:
        textos.append('NF-e emitida em ambiente de homologação — sem valor fiscal.')
    if cancelada:
        textos.append('NF-e cancelada pelo emitente.')
    if previa:
        textos.append(previa)
    d.caixa(MARGEM, y, UTIL * 0.68, ADIC_H, 'Informações complementares', ' · '.join(textos), tamanho=6.4,
            varias=True)
    d.caixa(MARGEM + UTIL * 0.68, y, UTIL * 0.32, ADIC_H, 'Reservado ao fisco', '')
