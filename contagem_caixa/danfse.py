"""DANFSe v2.1 — o PDF da NFS-e nacional, montado do XML da nota (15/12/2026).

Pedido: "gere o PDF das notas como NFSE normal mesmo, seguindo site nfse.gov.br/consultapublica".

O Ambiente Nacional não entrega mais o PDF: a Nota Técnica SE/CGNFS-e nº 008 (v1.03, de 02/12/2026) suspendeu em
03/08/2026 a API do DANFSe (adn.nfse.gov.br/danfse) e mandou cada sistema gerar o seu, num modelo único. Este arquivo
segue o "Anexo I — Modelo de DANFSe Padrão" dela: a ordem dos blocos e dos campos, os tamanhos (em centímetros), o
sombreado, o QR Code, a folha única em A4 e as linhas que podem sumir (notas 1 a 14 do item 2.4.5).

Regra que manda em tudo: só sai o que está no XML; campo sem informação sai com um traço. O nome do município vem da
tabela do IBGE publicada com a documentação da NFS-e (dados/municipios_ibge.json), porque o XML só traz o código.
Os XMLs 1.00, 1.01 e 1.02 mudaram o nome ou o lugar de alguns campos: por isso vários caminhos para o mesmo dado.
"""
import functools
import io
import json
import pathlib
import unicodedata
from decimal import Decimal, InvalidOperation

from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel
from reportlab.lib.colors import CMYKColor, HexColor, black
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from . import nota_fiscal

CONSULTA = 'https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave='
FONTE, NEGRITO = 'Helvetica', 'Helvetica-Bold'        # as equivalentes da Arial que todo leitor de PDF tem
CINZA = CMYKColor(0, 0, 0, .05)                        # "cinza claro, 5% de densidade"
COLUNAS = (.30, 5.41, 10.51, 15.62)                    # esquerda de cada coluna, em cm
LARGURA_COLUNA, LARGURA, FIM = 5.09, 20.40, 29.40
LINHA, RESUMIDO, ENTRELINHA = .645, .34, .285          # altura da linha de campos, do bloco só com aviso e do texto
TRACO = '-'

# Descrições do leiaute DPS/NFS-e 1.02 (Anexo I, 10/12/2026) e do leiaute da reforma (Anexo VI, v1.04).
AMBIENTE_GERADOR = {'1': 'Sistema Próprio do Município', '2': 'Sefin Nacional NFS-e'}
TIPO_AMBIENTE = {'1': 'Produção', '2': 'Homologação'}
EMITENTE = {'1': 'Prestador', '2': 'Tomador', '3': 'Intermediário'}
SITUACAO = {'100': 'NFS-e Gerada', '102': 'NFS-e de Decisão Judicial ou Administrativa', '103': 'NFS-e Avulsa', '107': 'NFS-e MEI'}
FINALIDADE = {'0': 'NFS-e regular', '1': 'NFS-e de crédito', '2': 'NFS-e de débito'}
SIMPLES = {'1': 'Não Optante', '2': 'Optante - Microempreendedor Individual (MEI)',
           '3': 'Optante - Microempresa ou Empresa de Pequeno Porte (ME/EPP)', '4': 'Pendente'}
APURACAO_SN = {
    '1': 'Regime de apuração dos tributos federais e municipal pelo SN',
    '2': 'Regime de apuração dos tributos federais pelo SN e o ISSQN pela NFS-e conforme respectiva legislação municipal do tributo',
    '3': 'Regime de apuração dos tributos federais e municipal pela NFS-e conforme respectivas legislações federal e municipal'}
APURACAO_IBSCBS = {'1': 'IBS e CBS apurados pelo SN', '2': 'CBS apurada pelo SN e IBS apurado pelo regime regular',
                   '3': 'IBS e CBS apurados pelo regime regular'}
REGIME_ESPECIAL = {'0': 'Nenhum', '1': 'Ato Cooperado (Cooperativa)', '2': 'Estimativa', '3': 'Microempresa Municipal',
                   '4': 'Notário ou Registrador', '5': 'Profissional Autônomo', '6': 'Sociedade de Profissionais', '9': 'Outros'}
TRIBUTACAO_ISSQN = {'1': 'Operação tributável', '2': 'Imunidade', '3': 'Exportação de serviço', '4': 'Não Incidência'}
IMUNIDADE = {'0': 'Imunidade (tipo não informado na nota de origem)', '1': 'Patrimônio, renda ou serviços, uns dos outros',
             '2': 'Entidades religiosas e templos de qualquer culto', '3': 'Patrimônio, renda ou serviços dos partidos políticos',
             '4': 'Livros, jornais, periódicos e o papel destinado a sua impressão',
             '5': 'Fonogramas e videofonogramas musicais produzidos no Brasil'}
SUSPENSAO = {'1': 'Exigibilidade Suspensa por Decisão Judicial', '2': 'Exigibilidade Suspensa por Processo Administrativo'}
BENEFICIO = {'1': 'Isenção', '2': 'Redução da BC em percentual', '3': 'Redução da BC em R$', '4': 'Alíquota Diferenciada'}
RETENCAO_ISSQN = {'1': 'Não Retido', '2': 'Retido pelo tomador', '3': 'Retido pelo Intermediário'}
RETENCAO_FEDERAL = {
    '0': 'PIS/COFINS/CSLL Não Retidos', '1': 'PIS/COFINS Retido', '2': 'PIS/COFINS Não Retido', '3': 'PIS/COFINS/CSLL Retidos',
    '4': 'PIS/COFINS Retidos, CSLL Não Retido', '5': 'PIS Retido, COFINS/CSLL Não Retido',
    '6': 'COFINS Retido, PIS/CSLL Não Retido', '7': 'PIS Não Retido, COFINS/CSLL Retidos',
    '8': 'PIS/COFINS Não Retidos, CSLL Retido', '9': 'COFINS Não Retido, PIS/CSLL Retidos'}
ATIVIDADE_SN = {
    '07': 'Prestação de serviços, cessão de direitos, de uso ou de espaço com incidência do ISS, tributados exclusivamente pelo Anexo III.',
    '08': 'Prestação de serviços contábeis autorizados a pagar o ISS em valor fixo em guia do Município - Anexo III.',
    '09': 'Prestação de serviços - Sujeitos ao Fator “R” – Anexo III ou V.',
    '10': 'Prestação de serviços de transporte municipal de passageiros relacionados no subitem 16.01 da LC 116/2003 - Anexo III.',
    '11': 'Locação de bens móveis e operações com serviços, bens imateriais e direitos, sem incidência de ISS - Anexo III.',
    '12': 'Prestação de serviços da construção civil relacionados nos subitens 7.02 e 7.05 da LC 116/2003 - Anexo III.',
    '13': 'Prestação de serviços da construção civil relacionados nos subitens 7.02 e 7.05 da LC 116/2003 - Anexo IV.',
    '14': 'Prestação de serviços - Anexo IV.', '90': 'Operações não tributadas.'}


@functools.lru_cache(maxsize=1)
def _municipios():
    return json.loads((pathlib.Path(__file__).parent / 'dados' / 'municipios_ibge.json').read_text('utf-8'))


# ── Ler e formatar ──────────────────────────────────────────────────────────
def _limpo(texto):
    """O texto com o que a fonte do PDF sabe desenhar (letra fora do alfabeto ocidental perde o acento ou vira "?")."""
    saida = []
    for letra in unicodedata.normalize('NFC', texto or ''):
        if letra == '\n' or (letra.isprintable() and letra.encode('cp1252', 'ignore')):
            saida.append(letra)
        elif letra.isspace():
            saida.append(' ')
        elif letra.isprintable():
            saida.append(unicodedata.normalize('NFKD', letra).encode('cp1252', 'ignore').decode('cp1252') or '?')
    return ''.join(saida)


def _t(el, *caminhos):
    """O primeiro dos caminhos que tem texto."""
    for caminho in caminhos:
        achado = nota_fiscal._t(el, caminho)
        if achado:
            return achado
    return ''


def _n(el, *caminhos):
    try:
        return Decimal(_t(el, *caminhos))
    except InvalidOperation:
        return None


def _soma(*valores):
    presentes = [v for v in valores if v is not None]
    return sum(presentes, Decimal(0)) if presentes else None


def _numero(valor):
    return f'{valor:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def _rs(valor):
    return TRACO if valor is None else f'R$ {_numero(valor)}'


def _pc(valor):
    return TRACO if valor is None else f'{_numero(valor)}%'


def _junta(*partes):
    """As partes separadas por barra; com todas vazias, um traço só."""
    return ' / '.join(p or TRACO for p in partes) if any(p and p != TRACO for p in partes) else TRACO


def _de(tabela, codigo):
    return tabela.get(codigo, codigo)


def _documento(el):
    """CNPJ (também o alfanumérico), CPF ou NIF formatado."""
    c, f = _t(el, 'CNPJ'), _t(el, 'CPF')
    if len(c) == 14:
        return f'{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}'
    return f'{f[:3]}.{f[3:6]}.{f[6:9]}-{f[9:]}' if len(f) == 11 else c or f or _t(el, 'NIF')


def _telefone(numero):
    d = ''.join(x for x in numero if x.isdigit())
    return f'({d[:2]}) {d[2:-4]}-{d[-4:]}' if len(d) in (10, 11) else numero


def _quando(texto, hora=False):
    valor = nota_fiscal._data(texto)
    return valor.strftime('%d/%m/%Y %H:%M:%S' if hora and hasattr(valor, 'hour') else '%d/%m/%Y') if valor else texto


def _cep(cep):
    return f'{cep[:2]}.{cep[2:5]}-{cep[5:]}' if len(cep) == 8 and cep.isdigit() else cep


def _mascara(codigo, *tamanhos):
    if len(codigo) != sum(tamanhos):
        return codigo
    partes, i = [], 0
    for n in tamanhos:
        partes.append(codigo[i:i + n])
        i += n
    return '.'.join(partes)


def _municipio(codigo, nome=''):
    """"Município / UF": o nome do XML, se vier, tem preferência; a UF sai do código."""
    da_tabela = _municipios().get(codigo, '')
    if nome and da_tabela and '/' not in nome:
        return f'{nome} / {da_tabela.rsplit(" / ", 1)[1]}'
    return nome or da_tabela


def _rua(end):
    return ', '.join(x for x in (_t(end, c) for c in ('xLgr', 'nro', 'xCpl', 'xBairro')) if x)


def _pessoa(dps, tag, emit=None):
    """Quem está na DPS. Quando é o próprio emitente da nota, o que faltar sai de infNFSe/emit."""
    el = dps.find(tag) if dps is not None else None
    if el is None and emit is None:
        return None
    end = el.find('end') if el is not None else None
    nac, ext = (end.find('endNac'), end.find('endExt')) if end is not None else (None, None)
    if end is None and emit is not None:
        end = nac = emit.find('enderNac')
    if ext is not None:
        municipio, postal = _junta(_t(ext, 'xCidade'), _t(ext, 'cPais')), _t(ext, 'cEndPost')
    else:
        codigo = _t(nac, 'cMun')
        municipio, postal = _municipio(codigo), _junta(codigo, _cep(_t(nac, 'CEP')))
    return {'doc': _documento(el) or _documento(emit), 'im': _t(el, 'IM') or _t(emit, 'IM'),
            'fone': _telefone(_t(el, 'fone') or _t(emit, 'fone')), 'nome': _t(el, 'xNome') or _t(emit, 'xNome'),
            'municipio': municipio, 'postal': postal, 'endereco': _rua(end), 'email': _t(el, 'email') or _t(emit, 'email')}


def _tem(*valores):
    return any(v not in (None, '', TRACO) for v in valores)


# ── Os blocos ───────────────────────────────────────────────────────────────
# Um bloco é o texto de um aviso ou uma lista de linhas; uma linha é uma lista de (coluna, quantas colunas, rótulo,
# valor). Valor None marca o título do bloco (sombreado); rótulo vazio, a linha da descrição do código de tributação.
def _bloco_pessoa(titulo, p, com_im=True):
    primeira = [(0, 1, titulo, None), (1, 1, 'CNPJ / CPF / NIF', p['doc'])]
    if com_im:
        primeira.append((2, 1, 'Indicador Municipal (Inscrição)', p['im']))
    return [primeira + [(3, 1, 'Telefone', p['fone'])],
            [(0, 2, 'Nome / Nome Empresarial', p['nome']), (2, 1, 'Município / Sigla UF', p['municipio']),
             (3, 1, 'Código IBGE / CEP', p['postal'])],
            [(0, 2, 'Endereço', p['endereco']), (2, 2, 'E-mail', p['email'])]]


def _pessoas_e_servico(inf, dps):
    """Os blocos que vêm antes da descrição do serviço."""
    emit, quem = inf.find('emit'), _t(dps, 'tpEmit') or '1'
    prest = _pessoa(dps, 'prest', emit if quem == '1' else None)
    toma = _pessoa(dps, 'toma', emit if quem == '2' else None)
    interm = _pessoa(dps, 'interm', emit if quem == '3' else None)
    dest = _pessoa(dps, 'IBSCBS/dest') or _pessoa(dps, 'dest')
    regime = 'prest/regTrib/'
    blocos = []
    if prest:
        blocos.append(_bloco_pessoa('PRESTADOR / FORNECEDOR', prest) + [[
            (0, 1, 'Simples Nacional na Data de Competência', _de(SIMPLES, _t(dps, regime + 'opSimpNac'))),
            (1, 2, 'Regime de Apuração Tributária pelo SN', _de(APURACAO_SN, _t(dps, regime + 'regApTribSN'))),
            (3, 1, 'Reg. Apur. Tributária pelo SN para IBS/CBS', _de(APURACAO_IBSCBS, _t(dps, regime + 'regApIBSCBSSN')))]])
    blocos.append(_bloco_pessoa('TOMADOR / ADQUIRENTE', toma) if toma
                  else 'TOMADOR/ADQUIRENTE DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e')
    if dest:
        blocos.append(_bloco_pessoa('DESTINATÁRIO DA OPERAÇÃO', dest, com_im=False))
    elif toma and _t(dps, 'indDest', 'IBSCBS/indDest') == '0':
        blocos.append('O DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE DA OPERAÇÃO')
    else:
        blocos.append('DESTINATÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e')
    blocos.append(_bloco_pessoa('INTERMEDIÁRIO DA OPERAÇÃO', interm) if interm
                  else 'INTERMEDIÁRIO DA OPERAÇÃO NÃO IDENTIFICADO NA NFS-e')

    serv, lugar = 'serv/cServ/', _t(dps, 'serv/locPrest/cLocPrestacao')
    pais = _t(dps, 'serv/locPrest/cPaisPrestacao') or ('BR' if lugar in _municipios() else '')
    servico = [[(0, 1, 'SERVIÇO PRESTADO', None),
                (1, 1, 'Código de Tributação Nacional / Municipal',
                 _junta(_mascara(_t(dps, serv + 'cTribNac'), 2, 2, 2), _t(dps, serv + 'cTribMun'))),
                (2, 1, 'Código da NBS', _mascara(_t(dps, serv + 'cNBS'), 1, 4, 2, 2)),
                (3, 1, 'Local da Prestação / Sigla UF / País', _junta(_municipio(lugar, _t(inf, 'xLocPrestacao')), pais))],
               [(0, 4, '', _t(inf, 'xTribMun', 'xTribNac'))]]
    if _t(dps, serv + 'cAtvSN'):
        servico.append([(0, 4, 'Código da Atividade do Simples Nacional', _de(ATIVIDADE_SN, _t(dps, serv + 'cAtvSN')))])
    return blocos + [servico]


def _municipal(inf, dps):
    mun = 'valores/trib/tribMun/'
    if _t(dps, mun + 'tribISSQN') == '4':
        return 'TRIBUTAÇÃO MUNICIPAL (ISSQN) - OPERAÇÃO NÃO SUJEITA AO ISSQN'
    incidencia = _t(inf, 'cLocIncid')
    pais = _t(dps, mun + 'cPaisResult') or ('BR' if incidencia in _municipios() else '')
    linhas = [[(0, 1, 'TRIBUTAÇÃO MUNICIPAL (ISSQN)', None),
               (1, 1, 'Tipo de Tributação do ISSQN', _de(TRIBUTACAO_ISSQN, _t(dps, mun + 'tribISSQN'))),
               (2, 2, 'Município / Sigla UF / País de Incidência do ISSQN', _junta(_municipio(incidencia, _t(inf, 'xLocIncid')), pais))]]
    regime, imunidade, suspensao, processo = (_t(dps, c) for c in (
        'prest/regTrib/regEspTrib', mun + 'tpImunidade', mun + 'exigSusp/tpSusp', mun + 'exigSusp/nProcesso'))
    if _tem(regime, imunidade, suspensao, processo):
        linhas.append([(0, 1, 'Regime Especial de Tributação do ISSQN', _de(REGIME_ESPECIAL, regime)),
                       (1, 1, 'Tipo de Imunidade do ISSQN', _de(IMUNIDADE, imunidade)),
                       (2, 1, 'Suspensão da Exigibilidade do ISSQN', _de(SUSPENSAO, suspensao)),
                       (3, 1, 'Número Processo Suspensão', processo)])
    beneficio = _n(inf, 'valores/vCalcBM')
    if beneficio is None:
        beneficio = _n(dps, mun + 'BM/vRedBCBM')
    ajustes = _n(dps, 'valores/vAjusteBC/vAjusteBCISSQN', 'valores/vDedRed/vDR')
    if ajustes is None:
        ajustes = _soma(_n(inf, 'valores/vCalcAjusteBCISSQN', 'valores/vCalcDR'),
                        _n(inf, 'IBSCBS/valores/vCalcAjusteBCIBSCBS', 'IBSCBS/valores/vCalcReeRepRes'))
    desconto, tipo_bm = _n(dps, 'valores/vDescCondIncond/vDescIncond'), _t(inf, 'valores/tpBM')
    if _tem(tipo_bm, beneficio, ajustes, desconto):
        linhas.append([(0, 1, 'Benefício Municipal', _de(BENEFICIO, tipo_bm)), (1, 1, 'Cálculo do BM', _rs(beneficio)),
                       (2, 1, 'Total de Ajustes (Deduções/Reduções)', _rs(ajustes)), (3, 1, 'Desconto Incondicionado', _rs(desconto))])
    linhas.append([(0, 1, 'BC ISSQN', _rs(_n(inf, 'valores/vBC'))), (1, 1, 'Alíquota Aplicada', _pc(_n(inf, 'valores/pAliqAplic'))),
                   (2, 1, 'Retenção do ISSQN', _de(RETENCAO_ISSQN, _t(dps, mun + 'tpRetISSQN'))),
                   (3, 1, 'ISSQN Apurado', _rs(_n(inf, 'valores/vISSQN')))])
    return linhas


def _federal(dps, pis, cofins):
    """Com PIS/COFINS retido (tipo 1), os dois entram na soma das retidas e zeram na apuração própria."""
    fed = 'valores/trib/tribFed/'
    csll, tipo = _n(dps, fed + 'vRetCSLL'), _t(dps, fed + 'piscofins/tpRetPisCofins')
    linhas = [[(0, 1, 'TRIBUTAÇÃO FEDERAL (EXCETO CBS)', None), (1, 1, 'IRRF', _rs(_n(dps, fed + 'vRetIRRF'))),
               (2, 1, 'Contribuição Previdenciária - Retida', _rs(_n(dps, fed + 'vRetCP'))),
               (3, 1, 'Contribuições Sociais - Retidas', _rs(_soma(csll, pis, cofins) if tipo == '1' else csll))]]
    if _t(dps, 'dCompet')[:4] <= '2026':                         # a nota técnica tira esta linha a partir de 2027
        if tipo == '1':
            pis = cofins = Decimal(0)
        linhas.append([(0, 1, 'PIS - Débito Apuração Própria', _rs(pis)), (1, 1, 'COFINS - Débito Apuração Própria', _rs(cofins)),
                       (2, 2, 'Descrição Contrib. Sociais - Retidas', _de(RETENCAO_FEDERAL, tipo))])
    return linhas


def _ibs_cbs(inf, dps, g, pis, cofins):
    trib, ajuste = 'IBSCBS/valores/trib/', None
    if g is not None:
        ajuste = _soma(_n(dps, 'valores/vDescCondIncond/vDescIncond'), _n(g, 'valores/vCalcAjusteBCIBSCBS', 'valores/vCalcReeRepRes'),
                       _n(inf, 'valores/vISSQN'), pis, cofins, _n(dps, 'valores/vAjusteBC/vAjusteBCIBSCBSComExt'))
    local = _t(g, 'cLocalidadeIncid')

    def pc(caminho):
        return _pc(_n(g, 'valores/' + caminho))

    def rs(caminho):
        return _rs(_n(g, 'totCIBS/' + caminho))

    return [
        [(0, 1, 'TRIBUTAÇÃO IBS / CBS', None),
         (1, 1, 'CST / cClassTrib', _junta(_t(dps, trib + 'gIBSCBS/CST', trib + 'CST'), _t(dps, trib + 'gIBSCBS/cClassTrib', trib + 'cClassTrib'))),
         (2, 2, 'Indicador de Operação / Código IBGE Incidência / Município Incidência / Sigla UF',
          _junta(_t(dps, 'IBSCBS/cIndOp'), local, _municipio(local, _t(g, 'xLocalidadeIncid'))))],
        [(0, 1, 'Ajustes da Base de Cálculo', _rs(None if ajuste is None else abs(ajuste))),
         (1, 1, 'Base de Cálculo Após Ajustes', _rs(_n(g, 'valores/vBC'))),
         (2, 1, 'Red. Alíquota IBS / Red. Alíquota CBS', _junta(pc('uf/pRedAliqUF'), pc('mun/pRedAliqMun'), pc('fed/pRedAliqCBS'))),
         (3, 1, 'Alíquota - IBS UF / IBS Mun', _junta(pc('uf/pIBSUF'), pc('mun/pIBSMun')))],
        [(0, 1, 'Alíq. Efetiva Municipal - IBS', pc('mun/pAliqEfetMun')), (1, 1, 'Valor Apurado Municipal - IBS', rs('gIBS/gIBSMunTot/vIBSMun')),
         (2, 1, 'Alíq. Efetiva Estadual - IBS', pc('uf/pAliqEfetUF')), (3, 1, 'Valor Apurado Estadual - IBS', rs('gIBS/gIBSUFTot/vIBSUF'))],
        [(0, 1, 'Valor Total Apurado - IBS', rs('gIBS/vIBSTot')), (1, 1, 'Alíquota - CBS', pc('fed/pCBS')),
         (2, 1, 'Alíquota Efetiva - CBS', pc('fed/pAliqEfetCBS')), (3, 1, 'Valor Total Apurado - CBS', rs('gCBS/vCBS'))]]


def _simples(dps, g):
    """Some para quem não é optante e quando o XML não traz nenhum dos valores."""
    receita = _n(g, 'valores/vReceitaBrutaSN')
    p_ibs, v_ibs, p_cbs, v_cbs = (_n(g, f'totCIBS/gTribSN/{c}') for c in ('pIBSSN', 'vIBSSN', 'pCBSSN', 'vCBSSN'))
    if _t(dps, 'prest/regTrib/opSimpNac') == '1' or not _tem(receita, p_ibs, v_ibs, p_cbs, v_cbs):
        return None
    linhas = [[(0, 1, 'SIMPLES NACIONAL', None), (1, 1, 'Receita Bruta no Simples Nacional', _rs(receita))]]
    if _tem(p_ibs, v_ibs, p_cbs, v_cbs):
        linhas.append([(0, 1, 'Alíq. Total do IBS no Simples Nacional', _pc(p_ibs)), (1, 1, 'Valor Apurado do IBS no Simples Nacional', _rs(v_ibs)),
                       (2, 1, 'Alíq. da CBS no Simples Nacional', _pc(p_cbs)), (3, 1, 'Valor Apurado da CBS no Simples Nacional', _rs(v_cbs))])
    return linhas


def _tributos_e_valores(inf, dps):
    """Os blocos que vêm depois da descrição do serviço."""
    g = inf.find('IBSCBS')
    pis, cofins = (_n(dps, f'valores/trib/tribFed/piscofins/{c}') for c in ('vPis', 'vCofins'))
    liquido, total, desconto = _n(inf, 'valores/vLiq'), _n(g, 'totCIBS/vTotNF'), 'valores/vDescCondIncond/'
    valores = [
        [(0, 1, 'VALOR TOTAL DA NFS-e', None), (1, 1, 'VALOR DA OPERAÇÃO / SERVIÇO', _rs(_n(dps, 'valores/vServPrest/vServ'))),
         (2, 1, 'Desconto Incondicionado', _rs(_n(dps, desconto + 'vDescIncond'))),
         (3, 1, 'Desconto Condicionado', _rs(_n(dps, desconto + 'vDescCond')))],
        [(0, 1, 'Total das Retenções (ISSQN / Federais)', _rs(_n(inf, 'valores/vTotalRet'))), (1, 1, 'VALOR LÍQUIDO DA NFS-e', _rs(liquido)),
         (2, 1, 'Total do IBS/CBS', _rs(_soma(_n(g, 'totCIBS/gIBS/vIBSTot'), _n(g, 'totCIBS/gCBS/vCBS')))),
         (3, 1, 'VALOR LÍQUIDO DA NFS-e + IBS/CBS', _rs(liquido if total is None else total))]]
    blocos = [_municipal(inf, dps), _federal(dps, pis, cofins), _ibs_cbs(inf, dps, g, pis, cofins), _simples(dps, g), valores]
    return [b for b in blocos if b]


def _complementares(inf, dps):
    """(a informação livre do contribuinte, as demais, a linha fixa dos totais aproximados)."""
    resto = []

    def junta(rotulo, valor):
        if valor:
            resto.append(f'{rotulo}: {" ".join(valor.split())}')

    junta('NFS-e Subst.', _t(dps, 'subst/chSubstda'))
    junta('Doc. Ref.', _t(dps, 'serv/infoCompl/docRef'))
    for nome, caminho in (('Obra', 'serv/obra'), ('Imóvel', 'IBSCBS/imovel')):
        grupo = dps.find(caminho) if dps is not None else None
        junta(f'Inf. {nome} - Cód. Obra', _t(grupo, 'cObra'))
        junta(f'Inf. {nome} - CIB', _t(grupo, 'cCIB', 'gUnidImob/cCIB'))
        junta(f'Inf. {nome} - Endereço', _rua(grupo.find('end')) if grupo is not None else '')
        junta(f'Inf. {nome} - CEP', _cep(_t(grupo, 'end/CEP')))
        junta(f'Inf. {nome} - CEP Ext.', _t(grupo, 'end/endExt/cEndPost'))
        junta('Insc. Imob.', _t(grupo, 'inscImobFisc', 'gUnidImob/inscImobFisc'))
    evento = dps.find('serv/atvEvento') if dps is not None else None
    if evento is not None:
        junta('Cod. Evt.', _t(evento, 'idAtvEvt'))
        junta('Inf. Evento - Nome', _t(evento, 'xNome'))
        junta('Inf. Evento - Período', ' a '.join(_quando(x) for x in (_t(evento, 'dtIni'), _t(evento, 'dtFim')) if x))
        junta('Inf. Evento - Endereço', _rua(evento.find('end')))
        junta('Inf. Evento - CEP', _cep(_t(evento, 'end/CEP')))
    junta('Doc. Tec.', _t(dps, 'serv/infoCompl/idDocTec'))
    junta('Núm. Ped.', _t(dps, 'serv/infoCompl/xPed'))
    itens = dps.findall('serv/infoCompl/gItemPed/xItemPed') if dps is not None else []
    junta('Item Ped.', ', '.join(x.text.strip() for x in itens if x.text))
    junta('Inf. A. T. Mun.', _t(inf, 'xOutInf'))

    tot = 'valores/trib/totTrib/'
    if _n(dps, tot + 'pTotTribSN') is not None:
        totais = f'Alíquota no Simples Nacional: {_pc(_n(dps, tot + "pTotTribSN"))}'
    else:
        partes = []
        for nome, sufixo in (('Federais', 'Fed'), ('Estaduais', 'Est'), ('Municipais', 'Mun')):
            valor = _n(dps, f'{tot}vTotTrib/vTotTrib{sufixo}')
            partes.append(f'{nome}: {_pc(_n(dps, f"{tot}pTotTrib/pTotTrib{sufixo}")) if valor is None else _rs(valor)}')
        totais = 'Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012: ' + '; '.join(partes)
    return _t(dps, 'serv/infoCompl/xInfComp'), resto, totais


# ── Desenhar ────────────────────────────────────────────────────────────────
def _cabe(texto, fonte, tamanho, largura):
    """O texto numa linha só, com reticências se passar."""
    texto = ' '.join(_limpo(texto).split())
    if stringWidth(texto, fonte, tamanho) <= largura:
        return texto
    while texto and stringWidth(texto + '...', fonte, tamanho) > largura:
        texto = texto[:-1]
    return texto.rstrip() + '...'


def _quebra(texto, maximo=None):
    """As linhas de 7 pontos do texto corrido; passando do ``maximo``, a última termina em reticências."""
    largura = (LARGURA - .4) * cm
    linhas = [x for x in simpleSplit(_limpo(texto), FONTE, 7, largura) if x.strip()]
    if maximo is not None and len(linhas) > maximo:
        linhas = linhas[:max(maximo, 1)]
        ultima = linhas[-1].rstrip('. ')
        while stringWidth(ultima + '...', FONTE, 7) > largura:
            ultima = ultima[:-1]
        linhas[-1] = ultima + '...'
    return linhas


class _Folha:
    """O canvas com as medidas da nota técnica: em centímetros, contados do alto da página."""

    def __init__(self, titulo, autor):
        self.saida = io.BytesIO()
        self.c = canvas.Canvas(self.saida, pagesize=A4)
        self.c.setTitle(titulo)
        self.c.setAuthor(autor)
        self.c.setSubject('DANFSe v2.1 gerado pelo portal a partir do XML da NFS-e (NT SE/CGNFS-e nº 008)')

    def texto(self, x, y, conteudo, fonte=FONTE, tamanho=7, cor=black, centro=False):
        self.c.setFont(fonte, tamanho)
        self.c.setFillColor(cor)
        (self.c.drawCentredString if centro else self.c.drawString)(x * cm, A4[1] - y * cm, conteudo)

    def fundo(self, x, y, largura, altura):
        self.c.setFillColor(CINZA)
        self.c.rect(x * cm, A4[1] - (y + altura) * cm, largura * cm, altura * cm, stroke=0, fill=1)

    def risco(self, y):
        self.c.setLineWidth(.5)
        self.c.setStrokeColor(black)
        self.c.line(COLUNAS[0] * cm, A4[1] - y * cm, (COLUNAS[0] + LARGURA) * cm, A4[1] - y * cm)

    def campo(self, y, coluna, vao, rotulo, valor, sombra=False):
        x, largura, titulo = COLUNAS[coluna], LARGURA_COLUNA * vao, valor is None
        if titulo or sombra or rotulo == 'VALOR LÍQUIDO DA NFS-e + IBS/CBS':
            self.fundo(x, y + .02, largura, LINHA - .04)
        tamanho = 7 if rotulo.replace('NFS-e', '').isupper() and rotulo not in ('IRRF', 'BC ISSQN', 'CNPJ / CPF / NIF') else 6
        dentro = (largura - .25) * cm
        self.texto(x + .19, y + .25, _cabe(rotulo, NEGRITO, tamanho, dentro), NEGRITO, tamanho)
        if not titulo:
            self.texto(x + .19, y + .53, _cabe(valor or TRACO, FONTE, 7, dentro))

    def bloco(self, y, bloco):
        """Desenha e devolve onde ele termina."""
        self.risco(y)
        if isinstance(bloco, str):
            self.texto(COLUNAS[0] + LARGURA / 2, y + .25, bloco, NEGRITO, 7, centro=True)
            return y + RESUMIDO
        for linha in bloco:
            if linha[0][2]:
                for campo in linha:
                    self.campo(y, *campo)
            else:
                self.texto(COLUNAS[0] + .19, y + .25, _cabe(linha[0][3] or TRACO, FONTE, 7, (LARGURA - .4) * cm))
            y += _altura_linha(linha)
        return y


def _altura_linha(linha):
    return LINHA if linha[0][2] else .38


def _altura(bloco):
    return RESUMIDO if isinstance(bloco, str) else sum(map(_altura_linha, bloco))


def _logo(f):
    """O símbolo da NFS-e desenhado com letras: o PDF não depende de imagem de fora."""
    x = COLUNAS[0] + .19
    for letras, tamanho, cor in (('NFS', 23, '#5B8F5F'), ('e', 21, '#2E4A8B')):
        f.texto(x, 1.16, letras, NEGRITO, tamanho, HexColor(cor))
        x += stringWidth(letras, NEGRITO, tamanho) / cm
    f.texto(x + .12, .87, 'Nota Fiscal de', FONTE, 6.5, HexColor('#5F6B7A'))
    f.texto(x + .12, 1.14, 'Serviço eletrônica', FONTE, 6.5, HexColor('#5F6B7A'))


def _qr_code(f, texto, x, y, lado):
    """Desenhado direto no canvas, uma faixa por vez: o componente pronto do reportlab leva o dobro do tempo da nota."""
    qr = QRCode(None, QRErrorCorrectLevel.L)
    qr.addData(texto)
    qr.make()
    ponto, faixas = lado * cm / qr.getModuleCount(), f.c.beginPath()
    for i, linha in enumerate(qr.modules):
        inicio = None
        for j, escuro in enumerate(list(linha) + [False]):
            if escuro and inicio is None:
                inicio = j
            elif not escuro and inicio is not None:
                faixas.rect(x * cm + inicio * ponto, A4[1] - y * cm - (i + 1) * ponto, (j - inicio) * ponto, ponto)
                inicio = None
    f.c.setFillColor(black)
    f.c.drawPath(faixas, stroke=0, fill=1)


def _topo(f, inf, dps, chave):
    """O cabeçalho e a identificação da nota, com o QR Code da consulta pública."""
    f.fundo(COLUNAS[0], .30, LARGURA, 1.16)
    _logo(f)
    centro, x = COLUNAS[1] + 10.19 / 2, COLUNAS[3]
    f.texto(centro, .66, 'DANFSe v2.1', NEGRITO, 9, centro=True)
    f.texto(centro, 1.01, 'Documento Auxiliar da NFS-e', NEGRITO, 9, centro=True)
    if _t(dps, 'tpAmb') == '2':
        f.texto(centro, 1.36, 'NFS-e SEM VALIDADE JURÍDICA', NEGRITO, 9, CMYKColor(0, 1, 1, 0), centro=True)
    if not _t(dps, 'serv/cServ/cTribNac').startswith('99'):
        municipio = 'Município: ' + _junta(_t(inf, 'xLocEmi'), _t(inf, 'emit/enderNac/UF'))
        for i, parte in enumerate(simpleSplit(_limpo(municipio), FONTE, 8, 4.9 * cm)[:2]):
            f.texto(x, .58 + i * .30, parte, FONTE, 8)
    f.texto(x, 1.15, 'Ambiente Gerador: ' + (_de(AMBIENTE_GERADOR, _t(inf, 'ambGer')) or TRACO), FONTE, 6)
    f.texto(x, 1.39, 'Tipo de Ambiente: ' + (_de(TIPO_AMBIENTE, _t(dps, 'tpAmb')) or TRACO), FONTE, 6)
    f.risco(1.47)
    f.campo(1.50, 0, 3, 'CHAVE DE ACESSO DA NFS-e', chave)
    for y, campos in (
        (2.21, (('NÚMERO DA NFS-e', _t(inf, 'nNFSe')), ('COMPETÊNCIA DA NFS-e', _quando(_t(dps, 'dCompet'))),
                ('DATA E HORA DA EMISSÃO DA NFS-e', _quando(_t(inf, 'dhProc'), True)))),
        (2.92, (('NÚMERO DA DPS', _t(dps, 'nDPS')), ('SÉRIE DA DPS', _t(dps, 'serie')),
                ('DATA E HORA DA EMISSÃO DA DPS', _quando(_t(dps, 'dhEmi'), True)))),
        (3.63, (('EMITENTE DA NFS-e', _de(EMITENTE, _t(dps, 'tpEmit'))), ('SITUAÇÃO DA NFS-e', _de(SITUACAO, _t(inf, 'cStat'))),
                ('FINALIDADE', _de(FINALIDADE, _t(dps, 'finNFSe', 'IBSCBS/finNFSe')))))):
        for i, (rotulo, valor) in enumerate(campos):
            f.campo(y, i, 1, rotulo, valor, sombra=rotulo == 'EMITENTE DA NFS-e')
    if chave:
        _qr_code(f, CONSULTA + chave, 17.40, 1.65, 1.60)
    for i, parte in enumerate(('A autenticidade desta NFS-e pode ser verificada', 'pela leitura deste código QR ou pela consulta da',
                               'chave de acesso no portal nacional da NFS-e')):
        f.texto(15.80, 3.58 + i * .25, parte, FONTE, 6)


def _textos(inf, dps, linhas):
    """(descrição do serviço, informações complementares) já quebradas, repartindo as ``linhas`` livres da folha."""
    descricao = _t(dps, 'serv/cServ/xDescServ') or TRACO
    if len(descricao) > 1300:
        descricao = descricao[:1297].rstrip() + '...'
    livre, resto, totais = _complementares(inf, dps)
    livre, quanto = ' '.join(livre.split()), min(len(livre), 2000)

    def informacoes():
        texto = livre if quanto >= len(livre) else livre[:quanto].rstrip() + '...'
        partes = ([f'Inf. Cont.: {texto}'] if quanto else []) + resto
        return (_quebra(' | '.join(partes)) if partes else []) + _quebra(totais)

    servico, complemento = _quebra(descricao), informacoes()
    if len(servico) + len(complemento) > linhas:                # não coube: primeiro tira as quebras de quem digitou
        servico = _quebra(' '.join(descricao.split()))
        teto = max(linhas - len(servico), linhas // 2)
        while quanto and len(complemento) > teto:               # depois encurta só o texto livre, como manda a nota técnica
            quanto = max(quanto - 40, 0)
            complemento = informacoes()
        servico = _quebra(' '.join(descricao.split()), linhas - len(complemento))
    return servico, complemento


def gerar(xml, cancelada=False):
    """Os bytes do PDF, sempre numa folha só. ValueError se o XML não for de uma NFS-e nacional."""
    raiz = nota_fiscal._raiz(xml)
    inf = raiz.find('.//infNFSe') if raiz is not None else None
    if inf is None:
        raise ValueError('não é o XML de uma NFS-e nacional')
    dps = inf.find('.//infDPS')
    chave = inf.get('Id') or ''
    chave = chave[3:] if chave.upper().startswith('NFS') else chave
    f = _Folha(f'DANFSe {_t(inf, "nNFSe")} - {_t(inf, "emit/xNome")}', _t(inf, 'emit/xNome'))
    _topo(f, inf, dps, chave)

    inicio, rotulo_servico, rotulo_info = 4.36, .41, .75
    antes, depois = _pessoas_e_servico(inf, dps), _tributos_e_valores(inf, dps)
    sobra = FIM - inicio - rotulo_servico - rotulo_info - sum(map(_altura, antes + depois))
    servico, complemento = _textos(inf, dps, int(sobra / ENTRELINHA))
    y = inicio
    for bloco in antes:
        y = f.bloco(y, bloco)
    f.texto(COLUNAS[0] + .19, y + .25, 'Descrição do Serviço', NEGRITO, 6)
    for i, parte in enumerate(servico):
        f.texto(COLUNAS[0] + .19, y + .53 + i * ENTRELINHA, parte)
    y += rotulo_servico + len(servico) * ENTRELINHA
    for bloco in depois:
        y = f.bloco(y, bloco)
    f.risco(y)
    f.texto(COLUNAS[0] + .19, y + .28, 'INFORMAÇÕES COMPLEMENTARES', NEGRITO, 7)
    for i, parte in enumerate(complemento):
        f.texto(COLUNAS[0] + .19, y + .62 + i * ENTRELINHA, parte)

    c = f.c
    c.setLineWidth(1)
    c.setStrokeColor(black)
    c.rect(.18 * cm, .18 * cm, A4[0] - .36 * cm, A4[1] - .36 * cm)
    if cancelada:
        c.saveState()
        c.setFillColor(CMYKColor(0, 0, 0, .35))
        c.setFillAlpha(.55)
        c.translate(A4[0] / 2, A4[1] / 2)
        c.rotate(50)
        c.setFont(FONTE, 90)
        c.drawCentredString(0, -30, 'CANCELADA')
        c.restoreState()
    c.showPage()
    c.save()
    return f.saida.getvalue()
