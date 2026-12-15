"""O PDF de cada nota do PIS/Cofins (14/12/2026).

Pedido: "Permita baixar as Notas (em PDF)". A SEFAZ e o Ambiente Nacional entregam XML, não PDF, então o PDF é
montado aqui:

- NF-e: a DANFE de ``financeiro.danfe``, que precisa do XML completo (o resumo da SEFAZ não tem os itens);
- NFS-e: a DANFSe simplificada deste arquivo, com os dados do XML nacional e o QR Code da consulta pública;
- documento lançado: a nota ligada a ele, o XML anexado ou o próprio arquivo, se já for PDF ou imagem.
"""
import io
import logging
import re
import zipfile

from . import nota_fiscal
from .cnpj import formatar

logger = logging.getLogger(__name__)

CONSULTA_NFSE = 'https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave='


class SemPdf(Exception):
    """Esta nota não tem de onde tirar o PDF; a mensagem diz o motivo."""


# ── Uma nota ────────────────────────────────────────────────────────────────
def _numero(numero, chave=''):
    return ''.join(c for c in (numero or '') if c.isdigit()).lstrip('0') or chave[25:34].lstrip('0')


def pdf_do_xml(xml, cancelada=False, denegada=False):
    """(prefixo, número, bytes) do PDF de um XML de NF-e ou NFS-e."""
    texto = xml.decode('utf-8', 'replace') if isinstance(xml, bytes) else (xml or '')
    if '<infNFSe' in texto or ':infNFSe' in texto:
        dados = nota_fiscal.ler_nfse(xml)
        if not dados:
            raise SemPdf('o XML da NFS-e não abriu')
        return 'NFSe', dados['numero'], danfse(xml, cancelada=cancelada)
    if '<infNFe' not in texto and ':infNFe' not in texto:
        raise SemPdf('só há o resumo da SEFAZ: dê ciência da operação e use "Baixar XML completo"')
    from financeiro import danfe
    dados = nota_fiscal.ler_nfe(xml) or {}
    pdf = danfe.gerar(xml, cancelada=cancelada, previa='NF-E DENEGADA — SEM VALOR FISCAL' if denegada else '')
    return 'DANFE', str(dados.get('numero') or ''), pdf


def pdf_da_nota(nota):
    """(nome do arquivo, bytes) da NotaRecebida. Levanta SemPdf com o motivo."""
    xml = nota.xml_completo or (nota.xml_resumo if nota.tipo_documento == 'NFSE' else '')
    if not xml:
        raise SemPdf('só há o resumo da SEFAZ: dê ciência da operação e use "Baixar XML completo"')
    try:
        prefixo, _n, pdf = pdf_do_xml(xml, cancelada=nota.situacao == 'CANCELADA', denegada=nota.situacao == 'DENEGADA')
    except SemPdf:
        raise
    except Exception as exc:  # noqa: BLE001 — XML fora do leiaute não pode virar erro 500
        logger.exception('PDF da nota %s', nota.pk)
        raise SemPdf('o XML desta nota está fora do leiaute') from exc
    return f'{prefixo}-{_numero(nota.numero, nota.chave) or nota.pk}.pdf', pdf


def pdf_do_documento(documento):
    """(nome do arquivo, bytes) do documento lançado. Levanta SemPdf com o motivo."""
    motivo = 'o documento não tem arquivo'
    for nota in documento.notas_sefaz.all():
        try:
            return pdf_da_nota(nota)
        except SemPdf as exc:
            motivo = str(exc)
    if not documento.arquivo:
        raise SemPdf(motivo)
    nome = documento.nome_arquivo or documento.arquivo.name.rsplit('/', 1)[-1]
    base, _, ext = nome.rpartition('.')
    base, ext = base or nome, ext.lower()
    try:
        with documento.arquivo.open('rb') as f:
            conteudo = f.read()
    except Exception as exc:  # noqa: BLE001 — arquivo sumido do storage não derruba o pacote
        logger.warning('Arquivo do documento %s não abriu', documento.pk)
        raise SemPdf('o arquivo anexado não abriu') from exc
    if conteudo[:5] == b'%PDF-':
        return f'{base}.pdf', conteudo
    if ext == 'xml':
        try:
            prefixo, numero, pdf = pdf_do_xml(conteudo)
        except SemPdf:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning('XML do documento %s não virou PDF', documento.pk)
            raise SemPdf('o XML anexado está fora do leiaute') from exc
        return f'{prefixo}-{numero or documento.numero or documento.pk}.pdf', pdf
    try:
        from PIL import Image, ImageOps
        saida = io.BytesIO()
        ImageOps.exif_transpose(Image.open(io.BytesIO(conteudo))).convert('RGB').save(saida, 'PDF', resolution=150)
        return f'{base}.pdf', saida.getvalue()
    except Exception as exc:  # noqa: BLE001
        raise SemPdf(f'o arquivo anexado ({nome}) não vira PDF') from exc


# ── Várias num .zip ─────────────────────────────────────────────────────────
def zipar(arquivos, faltas=()):
    """O .zip com [(nome, bytes)], sem um nome cobrir o outro. ``faltas`` vira "NOTAS SEM PDF.txt"."""
    saida, usados = io.BytesIO(), set()
    with zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED) as z:
        for nome, conteudo in arquivos:
            nome = re.sub(r'[\\/:*?"<>|\r\n]+', '_', nome) or 'nota'
            base, ponto, ext = nome.rpartition('.')
            candidato, n = nome, 2
            while candidato.lower() in usados:
                candidato = f'{base} ({n}).{ext}' if ponto else f'{nome} ({n})'
                n += 1
            usados.add(candidato.lower())
            z.writestr(candidato, conteudo)
        if faltas:
            z.writestr('NOTAS SEM PDF.txt', ('Estas notas não entraram no pacote:\r\n\r\n'
                                             + '\r\n'.join(faltas) + '\r\n').encode('utf-8-sig'))
    return saida.getvalue()


# ── NFS-e (DANFSe simplificada) ─────────────────────────────────────────────
def _brl(valor):
    return '—' if valor is None else 'R$ ' + f'{valor:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def _doc(numero):
    numero = ''.join(c for c in numero or '' if c.isdigit())
    if len(numero) == 14:
        return formatar(numero)
    return f'{numero[:3]}.{numero[3:6]}.{numero[6:9]}-{numero[9:]}' if len(numero) == 11 else numero


def danfse(xml, cancelada=False):
    """PDF A4 da NFS-e nacional. O texto do serviço quebra de página sozinho quando é comprido."""
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    d = nota_fiscal.ler_nfse(xml)
    raiz = nota_fiscal._raiz(xml)
    inf = raiz.find('.//infNFSe')
    dps = inf.find('.//infDPS')
    t = nota_fiscal._t
    chave = ''.join(c for c in (inf.get('Id') or '') if c.isdigit() or c.isalpha())
    chave = chave[3:] if chave.upper().startswith('NFS') else chave

    cinza, borda = colors.HexColor('#6B7280'), colors.HexColor('#9CA3AF')
    rot = ParagraphStyle('rot', fontName='Helvetica', fontSize=6.5, leading=8, textColor=cinza)
    val = ParagraphStyle('val', fontName='Helvetica', fontSize=9, leading=11, wordWrap='CJK')
    forte = ParagraphStyle('forte', parent=val, fontName='Helvetica-Bold')
    titulo = ParagraphStyle('titulo', fontName='Helvetica-Bold', fontSize=13, leading=16)
    secao = ParagraphStyle('secao', fontName='Helvetica-Bold', fontSize=8, leading=10, textColor=colors.white)
    largura = A4[0] - 24 * mm

    def celula(rotulo, valor, estilo=val):
        return [Paragraph(escape(rotulo), rot), Paragraph(escape(str(valor or '—')), estilo)]

    def bloco(nome, linhas, colunas):
        dados = [[Paragraph(nome, secao)] + [''] * (colunas - 1)]
        estilo = [('SPAN', (0, 0), (-1, 0)), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#374151')),
                  ('BOX', (0, 0), (-1, -1), .6, borda), ('INNERGRID', (0, 1), (-1, -1), .4, borda),
                  ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('TOPPADDING', (0, 0), (-1, -1), 2.5),
                  ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5)]
        for linha in linhas:
            n = len(dados)
            if len(linha) < colunas:                       # a última célula ocupa o que sobrar
                estilo.append(('SPAN', (len(linha) - 1, n), (-1, n)))
            dados.append(list(linha) + [''] * (colunas - len(linha)))
        tabela = Table(dados, colWidths=[largura / colunas] * colunas)
        tabela.setStyle(TableStyle(estilo))
        return tabela

    def data(quando, hora=False):
        return quando.strftime('%d/%m/%Y %H:%M' if hora and hasattr(quando, 'hour') else '%d/%m/%Y') if quando else ''

    qr = QrCodeWidget(CONSULTA_NFSE + chave, barLevel='M')
    x0, y0, x1, y1 = qr.getBounds()
    lado = 26 * mm
    desenho = Drawing(lado, lado, transform=[lado / (x1 - x0), 0, 0, lado / (y1 - y0), 0, 0])
    desenho.add(qr)
    cabecalho = Table([[[Paragraph('NFS-e — Nota Fiscal de Serviço eletrônica', titulo),
                         Paragraph('Documento auxiliar, montado pelo portal a partir do XML da nota.', rot),
                         Spacer(1, 6), Paragraph('Chave de acesso', rot), Paragraph(escape(chave), forte)], desenho]],
                      colWidths=[largura - lado - 4, lado + 4])
    cabecalho.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                                   ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))

    prest, toma, ret = d['prestador'], d['tomador'], d['retencoes']
    endereco_toma = toma['endereco']
    solto = nota_fiscal._endereco(dps.find('toma/end')) if dps is not None else ''   # rua e número ficam fora do endNac
    if solto and solto not in endereco_toma:
        endereco_toma = ' · '.join(x for x in (solto, endereco_toma.strip(' ·')) if x)
    retido = {'1': 'Não retido', '2': 'Retido pelo tomador', '3': 'Retido pelo intermediário'}.get(
        t(dps, 'valores/trib/tribMun/tpRetISSQN'), '')
    partes = [cabecalho, Spacer(1, 8)]
    if cancelada:
        partes += [Paragraph('NOTA CANCELADA — SEM VALOR FISCAL',
                             ParagraphStyle('canc', parent=titulo, textColor=colors.HexColor('#B91C1C'))), Spacer(1, 6)]
    partes += [
        bloco('IDENTIFICAÇÃO', [
            [celula('Número da NFS-e', d['numero'], forte), celula('Competência', data(d['competencia'])),
             celula('Emissão', data(d['emissao'], True)), celula('DPS / série', ' / '.join(x for x in (t(dps, 'nDPS'), t(dps, 'serie')) if x))],
            [celula('Município emissor', d['local']), celula('Local da prestação', d['municipio_prestacao'])]], 4), Spacer(1, 6),
        bloco('PRESTADOR', [
            [celula('Nome / razão social', prest['nome'], forte), celula('CNPJ / CPF', _doc(prest['cnpj']))],
            [celula('Endereço', prest['endereco']), celula('Inscrição municipal · contato',
                                                          ' · '.join(x for x in (prest['im'], prest['fone'], prest['email']) if x))]], 2), Spacer(1, 6),
        bloco('TOMADOR', [
            [celula('Nome / razão social', toma['nome'], forte), celula('CNPJ / CPF', _doc(toma['cnpj']))],
            [celula('Endereço', endereco_toma)]], 2), Spacer(1, 8),
        Paragraph('SERVIÇO PRESTADO', ParagraphStyle('s', parent=forte, fontSize=8)), Spacer(1, 2),
        Paragraph(escape(' — '.join(x for x in (d['codigo_servico'], d['tributacao']) if x)) or '—', rot), Spacer(1, 2),
        Paragraph(escape(d['servico'] or '—'), val), Spacer(1, 8),
        bloco('VALORES', [
            [celula('Valor do serviço', _brl(d['valor_servico']), forte), celula('Base de cálculo', _brl(d['base_calculo'])),
             celula('Alíquota do ISS', f'{d["aliquota"]}%'.replace('.', ',') if d['aliquota'] else ''),
             celula('ISS', ' · '.join(x for x in (_brl(d['iss']) if d['iss'] is not None else '', retido) if x))],
            [celula('IRRF retido', _brl(ret['IRRF'])), celula('CSLL retida', _brl(ret['CSLL'])),
             celula('Contribuição previdenciária', _brl(ret['Contribuições'])),
             celula('VALOR LÍQUIDO', _brl(d['valor_liquido']), forte)]], 4)]
    complemento = ' '.join(t(dps, 'serv/infoCompl/xInfComp').split())
    if complemento:
        partes += [Spacer(1, 8), Paragraph('INFORMAÇÕES COMPLEMENTARES', ParagraphStyle('c', parent=forte, fontSize=8)),
                   Spacer(1, 2), Paragraph(escape(complemento), val)]

    def rodape(c, _doc_):
        c.saveState()
        if cancelada:
            c.setFillColorRGB(.96, .85, .85)
            c.setFont('Helvetica-Bold', 60)
            c.translate(A4[0] / 2, A4[1] / 2)
            c.rotate(40)
            c.drawCentredString(0, 0, 'CANCELADA')
            c.rotate(-40)
            c.translate(-A4[0] / 2, -A4[1] / 2)
        c.setFillColor(cinza)
        c.setFont('Helvetica', 6.5)
        c.drawString(12 * mm, 8 * mm, 'Confira a autenticidade em nfse.gov.br/ConsultaPublica com a chave de acesso ou pelo QR Code.')
        c.drawRightString(A4[0] - 12 * mm, 8 * mm, f'Página {c.getPageNumber()}')
        c.restoreState()

    saida = io.BytesIO()
    SimpleDocTemplate(saida, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=10 * mm, bottomMargin=14 * mm,
                      title=f'NFS-e {d["numero"]} — {prest["nome"]}', author=prest['nome']).build(
                          partes, onFirstPage=rodape, onLaterPages=rodape)
    return saida.getvalue()
