"""Exportar meta no modelo METAS-CN (08/12/2026).

Pedido: "em /gestao-metas/{data}/importar-power-bi/ colocar um botão de exportar meta (modelo anexado)".
O modelo (metas.xlsx) tem a tabela ``METAS_CN`` na aba METAS-CN — consultor, PDV, % meta e, por indicador,
META / M_DU (meta por dia útil) / M_ACUM (o que já devia ter feito até ontem) — e a aba PREMISSAS com o
calendário do mês. Aqui sai o mesmo formato com as metas da prévia da importação (o que vai para o Power BI):

- META_MOVEL = pilar Móvel; META_PÓS = 33% e META_CONTROLE = 67% dela (fórmulas, como no modelo);
- APARELHO = Smartphone, ACESSORIO = Essenciais, SEGURO = Seguros, SVA, ELETRONICOS e FIXA;
- M_DU e M_ACUM ficam em fórmula sobre a PREMISSAS: dia útil = segunda a sexta, menos feriado nacional e
  24/12 e 31/12 (como no modelo); a coluna DU é editável (feriado municipal) e a referência é ontem (D-1).
"""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from quadro_hc.dias_uteis import feriados

MOEDA = '_-"R$"\\ * #,##0.00_-;\\-"R$"\\ * #,##0.00_-;_-"R$"\\ * "-"??_-;_-@_-'
DIAS = ('Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom')
# (rótulo no modelo, pilar do portal); PÓS e CONTROLE saem da meta do Móvel.
INDICADORES = [('PÓS', None), ('CONTROLE', None), ('MOVEL', 'movel'), ('FIXA', 'fixa'),
               ('APARELHO', 'smartphone'), ('ACESSORIO', 'essenciais'), ('SEGURO', 'seguros'),
               ('SVA', 'sva'), ('ELETRONICOS', 'eletronicos')]
FATIA = {'PÓS': Decimal('0.33'), 'CONTROLE': Decimal('0.67')}
# Células da PREMISSAS usadas nas fórmulas.
DU_MES, DU_FEITOS, DU_FALTAM = 'PREMISSAS!$B$4', 'PREMISSAS!$B$5', 'PREMISSAS!$B$6'
LINHA_CAL = 9          # primeira linha do calendário na PREMISSAS


def dia_util(dia):
    """Segunda a sexta, menos feriado nacional, 24/12 e 31/12 — o calendário do modelo."""
    return dia.weekday() < 5 and dia not in feriados(dia.year) and (dia.month, dia.day) not in {(12, 24), (12, 31)}


def _cabecalho():
    cab = ['CONSULTOR', 'PDV', '% META']
    for rotulo, _p in INDICADORES:
        cab += [f'META_{rotulo}', f'M_DU_{rotulo}', f'M_ACUM_{rotulo}']
    return cab + ['COORDENAÇÃO']


def _pct(valor):
    if valor in (None, ''):
        return ''
    try:
        d = Decimal(str(valor))
    except Exception:  # noqa: BLE001
        return str(valor)
    return f'{d.normalize():f}%'.replace('.', ',')


def _numero(valor):
    if valor in (None, ''):
        return None
    d = Decimal(str(valor))
    return int(d) if d == d.to_integral_value() else float(d)


def _premissas(ws, mes):
    ws['A1'] = f'Calendário de {mes:%m/%Y}'
    ws['A1'].font = Font(bold=True, size=12)
    ws['A2'] = 'DU = 1 é dia útil (segunda a sexta, sem feriado nacional, 24/12 e 31/12). Feriado municipal: ponha 0.'
    ws['A2'].font = Font(italic=True, color='666666')
    ultimo = monthrange(mes.year, mes.month)[1]
    fim = LINHA_CAL + ultimo - 1
    faixa_du, faixa_data = f'$C${LINHA_CAL}:$C${fim}', f'$A${LINHA_CAL}:$A${fim}'
    rotulos = [('Referência (ontem)', '=TODAY()-1'),
               ('DU do mês', f'=SUM({faixa_du})'),
               ('DU até a referência', f'=SUMIFS({faixa_du},{faixa_data},"<="&B3)'),
               ('DU que faltam', '=B4-B5')]
    for i, (rotulo, formula) in enumerate(rotulos, start=3):
        ws.cell(row=i, column=1, value=rotulo).font = Font(bold=True)
        ws.cell(row=i, column=2, value=formula)
    ws['B3'].number_format = 'DD/MM/YYYY'
    for j, rotulo in enumerate(('Data', 'Dia', 'DU', 'DU acumulado'), start=1):
        c = ws.cell(row=LINHA_CAL - 1, column=j, value=rotulo)
        c.font, c.fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='660099')
    for n in range(1, ultimo + 1):
        dia, linha = date(mes.year, mes.month, n), LINHA_CAL + n - 1
        ws.cell(row=linha, column=1, value=dia).number_format = 'DD/MM/YYYY'
        ws.cell(row=linha, column=2, value=DIAS[dia.weekday()])
        ws.cell(row=linha, column=3, value=1 if dia_util(dia) else 0)
        ws.cell(row=linha, column=4, value=f'=C{linha}' if n == 1 else f'=D{linha - 1}+C{linha}')
    for col, largura in zip('ABCD', (24, 14, 8, 14)):
        ws.column_dimensions[col].width = largura


def gerar(competencia, previa):
    """O .xlsx no modelo METAS-CN a partir de ``power_bi_sync.previa`` (bytes)."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'METAS-CN'
    cab = _cabecalho()
    ws.append(cab)
    coluna = {nome: i for i, nome in enumerate(cab, start=1)}
    linha = 1
    for item in previa.get('previa') or []:
        for c in item['consultores']:
            linha += 1
            metas = {p: m['novo'] for p, m in (c.get('metas') or {}).items()}
            ws.cell(row=linha, column=1, value=c['nome'])
            ws.cell(row=linha, column=2, value=item['loja_nome'])
            ws.cell(row=linha, column=3, value=_pct(c.get('pct')))
            ws.cell(row=linha, column=coluna['COORDENAÇÃO'], value=item.get('coordenacao') or '')
            movel = get_column_letter(coluna['META_MOVEL'])
            for rotulo, pilar in INDICADORES:
                cm, cd, ca = coluna[f'META_{rotulo}'], coluna[f'M_DU_{rotulo}'], coluna[f'M_ACUM_{rotulo}']
                m = f'{get_column_letter(cm)}{linha}'
                if pilar is None:                       # PÓS / CONTROLE: fatia do Móvel
                    if 'movel' not in metas:
                        continue
                    ws.cell(row=linha, column=cm, value=f'={movel}{linha}*{FATIA[rotulo]}')
                    du = f'({DU_MES}-1)'                # como no modelo (PREMISSAS!M37 = DU do mês - 1)
                else:
                    valor = _numero(metas.get(pilar))
                    if valor is None:
                        continue
                    ws.cell(row=linha, column=cm, value=valor)
                    du = DU_MES
                ws.cell(row=linha, column=cd, value=f'=IFERROR(IF({m}>=0,{m}/{du},{m}/{DU_FALTAM}),"")')
                if rotulo == 'MOVEL':                   # no modelo, o acumulado do Móvel é Pós + Controle
                    pos = get_column_letter(coluna['M_ACUM_PÓS'])
                    ctrl = get_column_letter(coluna['M_ACUM_CONTROLE'])
                    ws.cell(row=linha, column=ca, value=f'={ctrl}{linha}+{pos}{linha}')
                elif rotulo == 'FIXA':
                    ws.cell(row=linha, column=ca, value=f'=IFERROR(ROUNDUP({m}/{DU_MES}*{DU_FEITOS},0),"")')
                else:
                    ws.cell(row=linha, column=ca, value=f'=IFERROR({m}/{DU_MES}*{DU_FEITOS},"")')
            for nome, col in coluna.items():
                if nome.startswith(('META_', 'M_DU_', 'M_ACUM_')) and not nome.endswith('_FIXA'):
                    ws.cell(row=linha, column=col).number_format = MOEDA
            ws.cell(row=linha, column=coluna['M_DU_FIXA']).number_format = '0.00'
    if linha == 1:                                      # tabela do Excel precisa de uma linha
        linha = 2
    tabela = Table(displayName='METAS_CN', ref=f'A1:{get_column_letter(len(cab))}{linha}')
    tabela.tableStyleInfo = TableStyleInfo(name='TableStyleMedium12', showRowStripes=True)
    ws.add_table(tabela)
    for i, nome in enumerate(cab, start=1):
        ws.cell(row=1, column=i).alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = 34 if nome == 'CONSULTOR' else (
            24 if nome in ('PDV', 'COORDENAÇÃO') else (9 if nome == '% META' else 15))
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = 'C2'
    _premissas(wb.create_sheet('PREMISSAS'), competencia.mes)
    saida = BytesIO()
    wb.save(saida)
    return saida.getvalue()
