"""O PDF de cada nota do PIS/Cofins (14/12/2026).

Pedido: "Permita baixar as Notas (em PDF)". A SEFAZ e o Ambiente Nacional entregam XML, não PDF, então o PDF é
montado aqui:

- NF-e: a DANFE de ``financeiro.danfe``, que precisa do XML completo (o resumo da SEFAZ não tem os itens);
- NFS-e: o DANFSe v2.1 de ``danfse``, o modelo nacional (a API que entregava o PDF foi suspensa em 03/08/2026);
- documento lançado: a nota ligada a ele, o XML anexado ou o próprio arquivo, se já for PDF ou imagem.
"""
import io
import logging
import re
import zipfile

from . import danfse, nota_fiscal

logger = logging.getLogger(__name__)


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
        return 'NFSe', dados['numero'], danfse.gerar(xml, cancelada=cancelada)
    if 'infnfse' in texto.lower():
        raise SemPdf('o XML é do modelo próprio da prefeitura, não da NFS-e nacional: baixe o PDF no site da prefeitura')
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
