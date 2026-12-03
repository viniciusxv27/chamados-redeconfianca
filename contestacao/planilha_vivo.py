"""Planilha de contestação no formato da Vivo (CONT_B2C), gerada das vendas a contestar (03/12/2026).

Pedido: em /contestacao/gerenciar/vendas-a-contestar-vivo/ "Precisava que tivesse um botão com essas
informações" (anexo: "CONT_B2C - MOVEL - CR09260619.csv"). O arquivo sai igual ao da Vivo: separado por
";", em Windows-1252, valores com vírgula, as mesmas 18 colunas na mesma ordem.

De onde vem cada coluna:
* CNPJ — o da empresa (o arquivo da Vivo traz o mesmo em todas as linhas); dá para trocar na tela.
* PDV — "PDVPF" + ADABAS da loja (cadastro do setor), achada pela filial da venda.
* Motivo / Grupo Motivo / Observação — os textos do arquivo da Vivo; dá para trocar na tela.
* Comissão — Móvel vira "ALTA DE VOZ" (ou "UP DE VOZ" quando a venda fala em upgrade/migração);
  os outros pilares vão com o nome do pilar.
* Produto/Plano, Documento do Cliente, Linha, Data — da venda (documento e linha só com dígitos).
* Valor Assinatura/Face e Valor Correto — a receita da venda; Valor Recebido — o recebido (0 se não
  veio); Valor Contestado — a diferença.
"""
import csv
import io
import re
import unicodedata
from datetime import datetime, timedelta
from decimal import Decimal

CABECALHO = [
    'CNPJ', 'PDV', 'Motivo', 'Grupo Motivo', 'Comissao', 'Produto/Plano', 'Documento do Cliente', 'Linha',
    'Linha Provisoria', 'Pedido', 'Data do evento/Ativacao', 'Data Evento Estorno', 'Valor Assinatura/Face',
    'Valor Recebido/Valor Estornado', 'Valor Correto', 'Valor Contestado', 'Observacao', 'Protocolo',
]

CNPJ_PADRAO = '09163602000134'
MOTIVO_PADRAO = 'SERVICO NAO COMISSIONADO'
OBSERVACAO_PADRAO = 'SERVIÇO NÃO REMUNERADO'

# Situações que já não vão para a Vivo: pagas ou negadas.
SITUACOES = {
    'abertas': 'Ainda não pagas nem negadas',
    'todas': 'Todas',
}


def sem_acento(texto):
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in texto if not unicodedata.combining(c))


def chave_pilar(pilar):
    """'MÓVEL' e 'MOVEL' são o mesmo pilar."""
    return sem_acento(pilar).strip().upper()


def digitos(texto):
    return re.sub(r'\D', '', str(texto or ''))


def valor_br(v):
    return f'{Decimal(v or 0):.2f}'.replace('.', ',')


def data_br(texto):
    """A data da venda como dd/mm/aaaa (a base às vezes traz aaaa-mm-dd ou com hora)."""
    texto = str(texto or '').strip()
    if re.fullmatch(r'\d{5}', texto):  # número de série do Excel (46057 = 04/02/2026)
        return (datetime(1899, 12, 30) + timedelta(days=int(texto))).strftime('%d/%m/%Y')
    for fmt in ('%d/%m/%Y', '%Y-%m-%d', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M', '%Y-%m-%d %H:%M:%S', '%d/%m/%y'):
        try:
            return datetime.strptime(texto, fmt).strftime('%d/%m/%Y')
        except ValueError:
            continue
    return texto


def mes_da_venda(texto):
    """'aaaa-mm' da data da venda, ou '' se não der para ler."""
    d = data_br(texto)
    m = re.fullmatch(r'\d{2}/(\d{2})/(\d{4})', d)
    return f'{m.group(2)}-{m.group(1)}' if m else ''


def comissao(exclusao, contestacao=None):
    if chave_pilar(exclusao.pilar) == 'MOVEL':
        texto = sem_acento(' '.join([exclusao.plano_produto, exclusao.observacao,
                                     getattr(contestacao, 'reason', '') or ''])).upper()
        if re.search(r'\bUP\b|UPGRADE|MIGRA', texto):
            return 'UP DE VOZ'
        return 'ALTA DE VOZ'
    return sem_acento(exclusao.pilar).strip().upper()


def mapa_pdv():
    """[(nome normalizado do setor, 'PDVPF' + ADABAS)] dos setores com ADABAS."""
    from users.models import Sector

    from .views import _normalize_sector_name
    return [(_normalize_sector_name(s.name), 'PDVPF' + s.adabas.strip().upper())
            for s in Sector.objects.exclude(adabas='').only('name', 'adabas')]


def pdv_da_filial(filial, mapa):
    """O PDV da loja da filial; o casamento mais exato ganha ("CENTRO VIX" não pega "VIX" de outra)."""
    alvo = sem_acento(filial).strip().upper()
    if not alvo:
        return ''
    for nome, pdv in mapa:
        if nome and nome == alvo:
            return pdv
    candidatos = [(len(nome), pdv) for nome, pdv in mapa
                  if nome and (alvo.endswith(nome) or nome in alvo or alvo in nome)]
    return max(candidatos)[1] if candidatos else ''


def filtrar(qs, pilar='', mes='', situacao='abertas'):
    """Recorte da exportação: pilar (Móvel = MOVEL ou MÓVEL), mês da venda (aaaa-mm), situação."""
    if situacao != 'todas':
        qs = qs.exclude(status='denied').exclude(payment_status='paid')
    linhas = list(qs)
    if pilar:
        linhas = [c for c in linhas if chave_pilar(c.exclusion.pilar) == chave_pilar(pilar)]
    if mes:
        linhas = [c for c in linhas if mes_da_venda(c.exclusion.data_venda) == mes]
    return linhas


def gerar_csv(contestacoes, cnpj=CNPJ_PADRAO, motivo=MOTIVO_PADRAO, observacao=OBSERVACAO_PADRAO, protocolo=''):
    """Bytes do CSV (Windows-1252) e quantas vendas ficaram sem PDV."""
    mapa = mapa_pdv()
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=';', lineterminator='\r\n')
    w.writerow(CABECALHO)
    sem_pdv = 0
    for c in contestacoes:
        e = c.exclusion
        pdv = pdv_da_filial(e.filial, mapa)
        if not pdv:
            sem_pdv += 1
        receita = e.receita or Decimal('0')
        recebido = e.recebido if e.recebido is not None else Decimal('0')
        w.writerow([
            digitos(cnpj), pdv, motivo, motivo, comissao(e, c), e.plano_produto, digitos(e.cpf_cnpj),
            digitos(e.numero_acesso), '', '', data_br(e.data_venda), '', valor_br(receita), valor_br(recebido),
            valor_br(receita), valor_br(receita - recebido), observacao, protocolo,
        ])
    return saida.getvalue().encode('cp1252', errors='replace'), sem_pdv
