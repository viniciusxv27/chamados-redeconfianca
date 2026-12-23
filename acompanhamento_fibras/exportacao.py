"""O Excel do Acompanhamento de Fibras (16/12/2026: "exportar a informação com todos os dados necessários").

Uma linha por venda, com o que a ficha mostra: a venda, a instalação, o retorno da Ilha e os suportes abertos por
"Tratar Fibra". Histórico, suportes e carteiras saem em uma consulta cada, não uma por venda.
"""
from collections import Counter
from io import BytesIO

from django.db.models import Max
from django.http import HttpResponse
from django.utils import timezone

from fibras.models import Fibra, FibraStatusHistory

from .models import ObservacaoFibra, TratativaFibra
from .permissoes import normalizar_loja

DATA, QUANDO, DINHEIRO = 'DD/MM/YYYY', 'DD/MM/YYYY HH:MM', 'R$ #,##0.00'

# (título, largura, formato)
COLUNAS = [
    ('Nº da venda', 16, None), ('Protocolo', 18, None), ('ORDEM vinculada', 18, None),
    ('Cliente', 34, None), ('CPF / CNPJ', 18, None), ('Número de acesso', 18, None), ('Endereço', 44, None),
    ('Plano', 30, None), ('Serviço técnico', 22, None), ('Valor (R$)', 13, DINHEIRO),
    ('Carteira', 16, None), ('Loja', 24, None), ('Vendedor', 30, None), ('Data da venda', 14, DATA),
    ('Status', 24, None), ('Status definido à mão', 12, None), ('Status desde', 17, QUANDO),
    ('Agendamento', 14, DATA), ('Etapa da instalação', 26, None), ('SLA da agenda', 18, None), ('Motivo', 34, None),
    ('Retorno da Ilha', 46, None),
    ('Suporte aberto', 18, None), ('Suportes (total)', 11, None), ('Último suporte', 18, None),
    ('Situação do último suporte', 20, None), ('O que foi pedido', 46, None), ('Aberto por', 26, None),
    ('Aberto em', 17, QUANDO), ('Atualizado em', 17, QUANDO), ('Observações', 60, None),
]


def _hora(dt):
    """O Excel não aceita data com fuso: vai a hora local, sem ele."""
    return timezone.localtime(dt).replace(tzinfo=None, microsecond=0) if dt else None


def _carteira_por_loja():
    from quadro_hc.models import Carteira

    return {normalizar_loja(loja.name): c.nome
            for c in Carteira.objects.prefetch_related('lojas') for loja in c.lojas.all()}


def _linhas(fibras):
    ids = [f.id for f in fibras]
    desde = dict(FibraStatusHistory.objects.filter(fibra_id__in=ids).order_by()
                 .values_list('fibra_id').annotate(u=Max('alterado_em')))
    suportes = {}
    for t in (TratativaFibra.objects.filter(fibra_id__in=ids).select_related('chat', 'aberto_por')
              .order_by('-criado_em', '-id')):
        suportes.setdefault(t.fibra_id, []).append(t)
    observacoes = {}
    for o in ObservacaoFibra.objects.filter(fibra_id__in=ids).select_related('autor'):
        quem = (o.autor.get_full_name() if o.autor else '') or '—'
        observacoes.setdefault(o.fibra_id, []).append(f'{_hora(o.criado_em):%d/%m/%Y %H:%M} · {quem}: {o.texto}')
    carteiras = _carteira_por_loja()

    for f in fibras:
        meus = suportes.get(f.id, [])
        ultimo = meus[0] if meus else None
        aberto = next((t.chat.protocol for t in meus if t.chat and t.chat.status != 'FECHADO'), None)
        yield [
            f.numero_da_venda, f.numero_protocolo, f.ordem_vinculada,
            f.cliente, f.cpf_digitos, f.numero_acesso, f.endereco,
            f.plano, f.servico_tecnico, float(f.valor or 0),
            carteiras.get(normalizar_loja(f.pdv)), f.pdv, f.vendedor, f.data_da_venda,
            f.get_status_display(), 'Sim' if f.status_manual else None, _hora(desde.get(f.id)),
            f.data_agendamento, f.etapa_instalacao, f.sla_agenda, f.motivo_planilha,
            f.retorno_myrella,
            aberto, len(meus) or None, ultimo.chat.protocol if ultimo and ultimo.chat else None,
            (ultimo.chat.get_status_display() if ultimo.chat else 'Suporte apagado') if ultimo else None,
            ultimo.descricao if ultimo else None,
            (ultimo.aberto_por.get_full_name() if ultimo.aberto_por else None) if ultimo else None,
            _hora(ultimo.criado_em) if ultimo else None, _hora(f.last_synced_at),
            '\n'.join(observacoes.get(f.id, []))[:32000] or None,  # o Excel aceita 32.767 letras na célula
        ]


def _escrever(celula, valor):
    """Texto entra como texto: uma observação que comece com "=" não pode virar fórmula no Excel de quem abre."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    if isinstance(valor, str):
        valor = ILLEGAL_CHARACTERS_RE.sub('', valor)
        if not valor:
            return
        celula.value = valor
        celula.data_type = 's'
    elif valor is not None:
        celula.value = valor


def _cabecalho(aba, titulos):
    from openpyxl.styles import Alignment, Font, PatternFill

    for i, titulo in enumerate(titulos, 1):
        c = aba.cell(row=1, column=i, value=titulo)
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = PatternFill('solid', fgColor='2563EB')
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    aba.freeze_panes = 'A2'


def _resumo(aba, fibras, recorte):
    """Quantas vendas e quanto por situação e por loja, e os filtros com que o arquivo saiu."""
    from openpyxl.styles import Font

    negrito = Font(bold=True)
    _cabecalho(aba, ['Situação', 'Vendas', 'Valor (R$)'])
    for coluna, largura in (('A', 34), ('B', 34), ('C', 16)):
        aba.column_dimensions[coluna].width = largura

    def bloco(linha, ordem, chave):
        qtd, valor = Counter(), Counter()
        for f in fibras:
            qtd[chave(f)] += 1
            valor[chave(f)] += float(f.valor or 0)
        for nome in ordem(qtd):
            _escrever(aba.cell(row=linha, column=1), nome)
            aba.cell(row=linha, column=2, value=qtd[nome])
            aba.cell(row=linha, column=3, value=round(valor[nome], 2)).number_format = DINHEIRO
            linha += 1
        return linha

    linha = bloco(2, lambda q: [r for _k, r in Fibra.STATUS_CHOICES if q[r]], lambda f: f.get_status_display())
    for coluna, valor in ((1, 'Total'), (2, len(fibras)), (3, round(sum(float(f.valor or 0) for f in fibras), 2))):
        aba.cell(row=linha, column=coluna, value=valor).font = negrito
    aba.cell(row=linha, column=3).number_format = DINHEIRO

    linha += 2
    for coluna, titulo in ((1, 'Loja'), (2, 'Vendas'), (3, 'Valor (R$)')):
        aba.cell(row=linha, column=coluna, value=titulo).font = negrito
    linha = bloco(linha + 1, sorted, lambda f: f.pdv or 'Sem loja')

    linha += 1
    aba.cell(row=linha, column=1, value='Filtros usados').font = negrito
    for rotulo, valor in recorte + [('Gerado em', timezone.localtime().strftime('%d/%m/%Y %H:%M'))]:
        linha += 1
        _escrever(aba.cell(row=linha, column=1), rotulo)
        _escrever(aba.cell(row=linha, column=2), valor)


def planilha(qs, recorte):
    """``qs`` de Fibra já recortado → resposta com o .xlsx (abas Vendas e Resumo)."""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    fibras = list(qs)
    livro = Workbook()
    aba = livro.active
    aba.title = 'Vendas'
    _cabecalho(aba, [titulo for titulo, _l, _f in COLUNAS])
    aba.row_dimensions[1].height = 32
    for i, (_t, largura, _f) in enumerate(COLUNAS, 1):
        aba.column_dimensions[get_column_letter(i)].width = largura
    for n, valores in enumerate(_linhas(fibras), 2):
        for i, valor in enumerate(valores, 1):
            celula = aba.cell(row=n, column=i)
            _escrever(celula, valor)
            if valor is not None and COLUNAS[i - 1][2]:
                celula.number_format = COLUNAS[i - 1][2]
    aba.auto_filter.ref = f'A1:{get_column_letter(len(COLUNAS))}{max(len(fibras) + 1, 1)}'
    _resumo(livro.create_sheet('Resumo'), fibras, recorte)

    buffer = BytesIO()
    livro.save(buffer)
    resposta = HttpResponse(buffer.getvalue(),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    nome = f'acompanhamento_fibras_{timezone.localtime():%Y%m%d_%H%M}.xlsx'
    resposta['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resposta
