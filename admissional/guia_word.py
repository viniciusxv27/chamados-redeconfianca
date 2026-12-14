"""A guia nos modelos Word do convênio (14/12/2026).

Pedido: "Precisa usar os modelos em anexo, alterando somente os dados em vermelho com os do perfil criado".

``modelos_guia/<modelo>.docx`` são os quatro arquivos enviados (Serra, Vila Velha, Cariacica e Vitória) com
``{{CAMPO}}`` no lugar de cada texto em vermelho; o resto do arquivo é o original. Preencher é só trocar a marca pelo
dado: posição, fonte, cor, logotipo e textos da clínica ficam como no modelo. Cada marca aparece duas vezes nas caixas
de texto (a versão nova e a de compatibilidade do Word) e as duas precisam do mesmo dado.
"""
import io
import re
import zipfile
from pathlib import Path

PASTA = Path(__file__).resolve().parent / 'modelos_guia'
MODELOS = [('serra', 'Convênio Serra'), ('vitoria', 'Convênio Vitória'), ('cariacica', 'Convênio Cariacica'),
           ('vila_velha', 'Convênio Vila Velha')]
ROTULOS = dict(MODELOS)
CONTENT_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
CNPJ_DO_MODELO = '39.410.478/0001-25'   # Mastercel: está em preto nos quatro modelos, não muda
CONTATO_DP = '27 99501-5177'            # o telefone que vinha nos modelos, para quem emite sem telefone no cadastro

# (chave em ``dados``, rótulo na tela, marca no modelo): tudo o que estava em vermelho, menos a data de comparecimento.
CAMPOS = [
    ('nome', 'Funcionário', 'NOME'), ('cargo', 'Cargo', 'CARGO'), ('rg', 'RG', 'RG'), ('cpf', 'CPF', 'CPF'),
    ('setor_guia', 'Setor', 'SETOR'), ('nascimento', 'Data de nascimento', 'NASCIMENTO'),
    ('responsavel', 'Responsável pela emissão', 'RESPONSAVEL'), ('resp_telefone', 'Telefone', 'TELEFONE'),
    ('resp_celular', 'Celular', 'CELULAR'), ('emissao', 'Data de emissão', 'EMISSAO'),
]
MAIUSCULAS = {'NOME', 'CARGO', 'SETOR', 'RESPONSAVEL'}
# Largura útil (pontos) do campo no modelo: texto mais largo que isso quebraria de linha e a caixa o cortaria.
LARGURA = {'NOME': {'vitoria': 214, '': 264}, 'CARGO': {'vitoria': 180, '': 162}, 'SETOR': {'vitoria': 180, '': 163}}
MENOR_FONTE = 10                        # em meios-pontos: 5 pt

_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_MARCA = re.compile(r'\{\{([A-Z]+)\}\}')


def _so_texto(valor):
    """Sem os caracteres de controle que o XML não aceita."""
    return re.sub(r'[\x00-\x1f\x7f\ufffe\uffff\ud800-\udfff]+', ' ', str(valor or '')).strip()


def setor_da_guia(u):
    """O "Setor" do modelo: quem é de loja sai como COMERCIAL (ou ADMINISTRATIVO); os demais, o setor do cadastro."""
    from quadro_hc.servicos import e_loja
    if 'administrativ' in (u.job_title or '').lower():
        return 'ADMINISTRATIVO'
    if not u.sector_id:
        return ''
    return 'COMERCIAL' if e_loja(u.sector) else u.sector.name.strip().upper()


def _encaixar(run, texto, limite):
    """Diminui a fonte do trecho até o texto caber na largura do campo."""
    from lxml import etree
    from reportlab.pdfbase.pdfmetrics import stringWidth
    rpr = run.find(f'{_W}rPr')
    sz = rpr.find(f'{_W}sz') if rpr is not None else None
    meios = int(sz.get(f'{_W}val')) if sz is not None else 22   # sem tamanho no trecho, vale o padrão do modelo (11 pt)
    # Verdana negrito, a fonte mais larga dos modelos, mede uns 13% a mais que a Helvetica negrito (a que dá para medir aqui).
    largura = stringWidth(texto, 'Helvetica-Bold', 1) * 1.14
    cabe = int(2 * limite / largura) if largura else meios
    if cabe >= meios or rpr is None:
        return
    novo = str(max(cabe, MENOR_FONTE))
    for nome in ('sz', 'szCs'):
        el = rpr.find(f'{_W}{nome}')
        if el is None:
            el = etree.Element(f'{_W}{nome}')
            # A ordem dos filhos de rPr é fixa no formato: os tamanhos vêm antes destes.
            depois = [x for x in rpr if etree.QName(x).localname in (
                ('szCs',) if nome == 'sz' else ()) + ('highlight', 'u', 'effect', 'bdr', 'shd', 'fitText', 'vertAlign',
                                                     'rtl', 'cs', 'em', 'lang', 'eastAsianLayout', 'specVanish', 'oMath')]
            if depois:
                depois[0].addprevious(el)
            else:
                rpr.append(el)
        el.set(f'{_W}val', novo)


def gerar(dados):
    """Os bytes do .docx preenchido. ``dados['modelo']`` diz o modelo; os demais, as chaves de ``CAMPOS``."""
    from lxml import etree
    modelo = dados['modelo']
    if modelo not in ROTULOS:
        raise ValueError(f'Modelo de guia desconhecido: {modelo}')
    valores = {marca: _so_texto(dados.get(chave)) for chave, _r, marca in CAMPOS}
    valores['COMPARECIMENTO'] = _so_texto(dados.get('data_br'))
    for marca in MAIUSCULAS:
        valores[marca] = valores[marca].upper()
    saida = io.BytesIO()
    with zipfile.ZipFile(PASTA / f'{modelo}.docx') as z, zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED) as novo:
        for item in z.infolist():
            conteudo = z.read(item.filename)
            if item.filename == 'word/document.xml':
                raiz = etree.fromstring(conteudo)
                for t in raiz.iter(f'{_W}t'):
                    achou = _MARCA.search(t.text or '')
                    if not achou:
                        continue
                    marca = achou.group(1)
                    t.text = t.text.replace(achou.group(0), valores[marca])
                    if marca in LARGURA:
                        _encaixar(t.getparent(), t.text, LARGURA[marca].get(modelo, LARGURA[marca]['']))
                conteudo = etree.tostring(raiz, xml_declaration=True, encoding='UTF-8', standalone=True)
            novo.writestr(item.filename, conteudo)
    return saida.getvalue()


def nome_do_arquivo(dados):
    """O nome que os modelos já usavam: CONVENIO SERRA - GUIA DE ENCAMINHAMENTO - NOME - REDE CONFIANCA.docx."""
    from .categorias import chave
    convenio = chave(ROTULOS[dados['modelo']]).upper()
    nome = re.sub(r'[^A-Z0-9 ]+', '', chave(dados.get('nome') or 'colaborador').upper()).strip() or 'COLABORADOR'
    return f'{convenio} - GUIA DE ENCAMINHAMENTO - {nome} - REDE CONFIANCA.docx'
