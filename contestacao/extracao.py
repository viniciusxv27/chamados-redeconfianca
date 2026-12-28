"""Excel com tudo o que foi contestado na base de exclusão (28/12/2026).

Pedido: em /contestacao/gerenciar "Preciso de uma opção para extrair tudo que foi contestado na base de exclusão".

Uma linha por contestação, em qualquer situação: primeiro as colunas da base de exclusão, depois as da contestação. A
contestação de valor (BASE_PAGAMENTO) fica de fora. O período é a rodada atual (a mesma régua da tela), um mês de
abertura ou todo o histórico.
"""
import datetime
import io
import re

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import TipoBase
from .planilha_vivo import data_br

RODADA, TUDO = 'rodada', 'tudo'


def _nome(user):
    return (user.get_full_name() or user.username) if user else ''


def _quando(valor):
    """O Excel não aceita fuso: vai a hora de Brasília, sem ele."""
    return timezone.localtime(valor).replace(tzinfo=None) if valor else None


def _decisao(c):
    """Pendente nasce com "Aprovar" gravado; só é decisão depois que o gestor aprovou."""
    return c.get_approval_mode_display() if c.status in ('accepted', 'confirmed') else ''


def _situacao(c):
    from .views import _status_label
    return _status_label(c.status)


def _pagamento(c):
    from .views import _payment_status_label
    return '' if c.payment_status == 'not_applicable' else _payment_status_label(c.payment_status)


# (título, largura, valor)
COLUNAS = [
    ('Filial', 24, lambda c: c.exclusion.filial),
    ('Vendedor', 30, lambda c: c.exclusion.vendedor),
    ('Receita', 13, lambda c: c.exclusion.receita),
    ('Pilar', 14, lambda c: c.exclusion.pilar),
    ('Gerente', 26, lambda c: c.exclusion.gerente),
    ('Coordenação', 22, lambda c: c.exclusion.coordenacao),
    ('Nº da Venda', 18, lambda c: c.exclusion.numero_venda),
    ('Data da Venda', 14, lambda c: data_br(c.exclusion.data_venda)),
    ('Nome Cliente', 30, lambda c: c.exclusion.nome_cliente),
    ('CPF/CNPJ', 19, lambda c: c.exclusion.cpf_cnpj),
    ('Plano/Produto', 30, lambda c: c.exclusion.plano_produto),
    ('IMEI', 19, lambda c: c.exclusion.imei),
    ('Número Acesso', 17, lambda c: c.exclusion.numero_acesso),
    ('Motivo da exclusão', 34, lambda c: c.exclusion.observacao),
    ('Nº da contestação', 12, lambda c: c.pk),
    ('Situação', 14, _situacao),
    ('Pagamento', 22, _pagamento),
    ('Decisão', 20, _decisao),
    ('Motivo da contestação', 44, lambda c: c.reason),
    ('Tem evidência', 11, lambda c: 'Sim' if c.attachment else 'Não'),
    ('Anexo veio errado', 11, lambda c: 'Sim' if c.attachment_wrong else 'Não'),
    ('Solicitante', 28, lambda c: _nome(c.requester)),
    ('Contestada em', 17, lambda c: _quando(c.created_at)),
    ('Gestor', 28, lambda c: _nome(c.reviewed_by)),
    ('Analisada em', 17, lambda c: _quando(c.reviewed_at)),
    ('Parecer do gestor', 40, lambda c: c.review_notes),
    ('De acordo de', 28, lambda c: _nome(c.confirmed_by)),
    ('De acordo em', 17, lambda c: _quando(c.confirmed_at)),
    ('Parecer do gerente', 40, lambda c: c.confirmation_notes),
    ('Paga em', 17, lambda c: _quando(c.paid_at)),
    ('Receita antes da edição', 14, lambda c: c.sale_value_original if c.sale_value_was_edited else None),
]


def da_base_de_exclusao(qs):
    return qs.filter(exclusion__record_type=TipoBase.EXCLUSAO)


def periodo_pedido(texto):
    """'rodada', 'tudo' ou 'AAAA-MM'. O que não der para ler vira a rodada atual."""
    texto = (texto or '').strip()
    if texto == TUDO:
        return TUDO
    if re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', texto):
        return texto
    return RODADA


def recortar(qs, periodo, loja='', rodada=None):
    """``rodada``: o Q da rodada atual (``views._rodada_atual``); None quando nada foi sincronizado ainda."""
    qs = da_base_de_exclusao(qs)
    if periodo == RODADA:
        qs = qs.filter(rodada) if rodada is not None else qs
    elif periodo != TUDO:
        ano, mes = periodo.split('-')
        qs = qs.filter(created_at__year=int(ano), created_at__month=int(mes))
    if loja:
        qs = qs.filter(exclusion__filial__iexact=loja)
    return qs


def opcoes(escopo, rodada=None):
    """O que a janela oferece: quantas há na rodada e no total, os meses e as lojas com contestação."""
    qs = da_base_de_exclusao(escopo).order_by()
    return {'rodada': recortar(qs, RODADA, rodada=rodada).count(), 'tudo': qs.count(),
            'meses': [timezone.localtime(m).date() if isinstance(m, datetime.datetime) else m
                      for m in qs.datetimes('created_at', 'month', order='DESC')],
            'lojas': list(qs.exclude(exclusion__filial='').values_list('exclusion__filial', flat=True)
                          .distinct().order_by('exclusion__filial'))}


def gerar_xlsx(contestacoes):
    livro = Workbook()
    aba = livro.active
    aba.title = 'Contestadas'
    aba.append([titulo for titulo, _largura, _valor in COLUNAS])
    for celula in aba[1]:
        celula.font = Font(bold=True, color='FFFFFF')
        celula.fill = PatternFill('solid', fgColor='4F46E5')
        celula.alignment = Alignment(vertical='center', wrap_text=True)
    for linha, c in enumerate(contestacoes, 2):
        for coluna, (_titulo, _largura, valor) in enumerate(COLUNAS, 1):
            v = valor(c)
            if v is None or v == '':
                continue
            if isinstance(v, str):
                v = ILLEGAL_CHARACTERS_RE.sub('', v)
            celula = aba.cell(linha, coluna, v)
            if isinstance(v, str):
                celula.data_type = 's'                  # texto que começa com "=" não vira fórmula
            elif isinstance(v, datetime.datetime):
                celula.number_format = 'dd/mm/yyyy hh:mm'
            elif not isinstance(v, int):
                celula.number_format = '#,##0.00'
    for n, (_titulo, largura, _valor) in enumerate(COLUNAS, 1):
        aba.column_dimensions[get_column_letter(n)].width = largura
    aba.row_dimensions[1].height = 32
    aba.freeze_panes = 'A2'
    aba.auto_filter.ref = aba.dimensions
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()
