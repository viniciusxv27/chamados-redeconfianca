"""Prévia de anexos Word (.docx), Excel (.xlsx) e CSV para o "Visualizar" do comunicado (09/12/2026).

Devolve só o começo do arquivo, em dados (a tela monta com textContent — nada do arquivo
vira HTML): planilha → {'tipo': 'tabela', 'abas': [{'nome', 'linhas', 'cortado'}]};
Word → {'tipo': 'texto', 'paragrafos': [...], 'cortado'}. O .doc e o .xls antigos são
binários e ficam só no download.
"""
import csv
import io
import zipfile
from xml.etree import ElementTree

MAX_LINHAS = 200
MAX_COLUNAS = 30
MAX_ABAS = 5
MAX_CELULA = 200
MAX_PARAGRAFOS = 400
# O XML do Word descompactado não passa disso (o anexo tem até 20 MB compactado; aqui
# barra arquivo que "explode" ao descompactar).
MAX_XML = 40 * 1024 * 1024

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def _texto(valor):
    if valor is None:
        return ''
    if hasattr(valor, 'strftime'):
        try:
            return valor.strftime('%d/%m/%Y %H:%M') if getattr(valor, 'hour', 0) or getattr(valor, 'minute', 0) \
                else valor.strftime('%d/%m/%Y')
        except Exception:  # noqa: BLE001
            return str(valor)
    if isinstance(valor, float):
        return (f'{valor:.2f}'.rstrip('0').rstrip('.') if valor != int(valor) else str(int(valor))).replace('.', ',')
    texto = str(valor)
    return texto if len(texto) <= MAX_CELULA else texto[:MAX_CELULA - 1] + '…'


def _aparar(linhas):
    """Tira colunas e linhas vazias do fim (planilha costuma vir com bordas em branco)."""
    while linhas and not any(linhas[-1]):
        linhas.pop()
    largura = max((max((i + 1 for i, v in enumerate(l) if v), default=0) for l in linhas), default=0)
    return [l[:largura] + [''] * (largura - len(l[:largura])) for l in linhas]


def previa_xlsx(arquivo):
    from openpyxl import load_workbook
    livro = load_workbook(arquivo, read_only=True, data_only=True)
    try:
        abas = []
        for aba in livro.worksheets[:MAX_ABAS]:
            linhas, cortado = [], False
            for n, linha in enumerate(aba.iter_rows(values_only=True)):
                if n >= MAX_LINHAS:
                    cortado = True
                    break
                linhas.append([_texto(v) for v in linha[:MAX_COLUNAS]])
            abas.append({'nome': aba.title, 'linhas': _aparar(linhas), 'cortado': cortado})
        return {'tipo': 'tabela', 'abas': abas, 'mais_abas': max(len(livro.worksheets) - MAX_ABAS, 0)}
    finally:
        livro.close()


def previa_csv(arquivo):
    bruto = arquivo.read(2 * 1024 * 1024)
    for codificacao in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            texto = bruto.decode(codificacao)
            break
        except UnicodeDecodeError as erro:
            if codificacao == 'utf-8-sig' and erro.start >= len(bruto) - 4:
                texto = bruto[:erro.start].decode(codificacao)  # o corte dos 2 MB caiu no meio de um acento
                break
            continue
    amostra = texto[:4096]
    try:
        dialeto = csv.Sniffer().sniff(amostra, delimiters=';,\t|')
    except csv.Error:
        class dialeto(csv.excel):  # noqa: N801 — sem mexer no csv.excel global
            delimiter = ';' if amostra.count(';') > amostra.count(',') else ','
    linhas, cortado = [], False
    for n, linha in enumerate(csv.reader(io.StringIO(texto), dialeto)):
        if n >= MAX_LINHAS:
            cortado = True
            break
        linhas.append([_texto(v) for v in linha[:MAX_COLUNAS]])
    return {'tipo': 'tabela', 'abas': [{'nome': '', 'linhas': _aparar(linhas), 'cortado': cortado}], 'mais_abas': 0}


def previa_docx(arquivo):
    with zipfile.ZipFile(arquivo) as pacote:
        info = pacote.getinfo('word/document.xml')
        if info.file_size > MAX_XML:
            return {'tipo': 'erro', 'mensagem': 'O documento é grande demais para a prévia. Baixe para abrir.'}
        xml = pacote.read(info)
    if b'<!DOCTYPE' in xml[:2048] or b'<!ENTITY' in xml[:4096]:
        raise ValueError('document.xml com DTD')  # Word não usa; barra "billion laughs"
    raiz = ElementTree.fromstring(xml)
    paragrafos, cortado = [], False
    for p in raiz.iter(W + 'p'):
        partes = []
        for no in p.iter():
            if no.tag == W + 't' and no.text:
                partes.append(no.text)
            elif no.tag == W + 'tab':
                partes.append('\t')
            elif no.tag in (W + 'br', W + 'cr'):
                partes.append('\n')
        texto = ''.join(partes).strip()
        if not texto:
            continue
        if len(paragrafos) >= MAX_PARAGRAFOS:
            cortado = True
            break
        paragrafos.append(texto)
    return {'tipo': 'texto', 'paragrafos': paragrafos, 'cortado': cortado}


def previa_do_arquivo(arquivo, extensao):
    # O storage (MinIO) entrega um arquivo que nem sempre aceita seek: o zip e o openpyxl
    # precisam de acesso aleatório, então lê para a memória (anexo tem até 20 MB).
    conteudo = io.BytesIO(arquivo.read())
    if extensao == '.xlsx':
        return previa_xlsx(conteudo)
    if extensao == '.csv':
        return previa_csv(conteudo)
    if extensao == '.docx':
        return previa_docx(conteudo)
    return {'tipo': 'erro', 'mensagem': 'Este tipo de arquivo não tem prévia. Baixe para abrir.'}
