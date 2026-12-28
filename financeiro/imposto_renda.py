"""Imposto de renda de um pagamento a pessoa física, para o lançamento de despesa (28/12/2026).

Mesma conta do simulador da Receita, cálculo mensal
(https://www27.receita.fazenda.gov.br/simulador-irpf/):

1. deduções = previdência oficial + dependentes + pensão alimentícia + outras, ou o desconto simplificado
   mensal — vale o maior;
2. base = rendimento − dedução; o imposto é progressivo, faixa a faixa;
3. redução da Lei nº 15.270/2025 pelo rendimento (zera até R$ 5.000 e diminui até R$ 7.350);
4. centavos truncados, como lá.

Quando sair a tabela de um ano novo, acrescente em ``TABELAS``: ano sem tabela usa a última cadastrada, e a
tela diz qual.
"""
from decimal import ROUND_DOWN, Decimal as D

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from .permissoes import exige

ZERO, CENTAVO = D('0.00'), D('0.01')
VALOR_MAXIMO = D('9999999999.99')        # o que cabe no valor do título
MAX_DEPENDENTES = 50

TABELAS = {
    2026: {
        # (até quanto da base, alíquota em %); None = sem teto.
        'faixas': ((D('2428.80'), D('0')), (D('2826.65'), D('7.5')), (D('3751.05'), D('15')),
                   (D('4664.68'), D('22.5')), (None, D('27.5'))),
        'dependente': D('189.59'),
        'simplificado': D('607.20'),
        # (rendimento até, valor, coeficiente): redução = valor − coeficiente × rendimento.
        'reducao': ((D('5000.00'), D('312.89'), ZERO), (D('7350.00'), D('978.62'), D('0.133145'))),
    },
}


def _trunca(valor):
    return D(valor).quantize(CENTAVO, rounding=ROUND_DOWN)


def ano_da_tabela(ano):
    """A tabela do ano ou, sem ela, a última antes dele (a mais antiga, para ano anterior a todas)."""
    return max((a for a in TABELAS if a <= ano), default=min(TABELAS))


def calcular(rendimento, previdencia=ZERO, dependentes=0, pensao=ZERO, outras=ZERO, ano=None):
    usada = ano_da_tabela(ano or timezone.localdate().year)
    tabela = TABELAS[usada]
    deducoes = previdencia + dependentes * tabela['dependente'] + pensao + outras
    simplificado = deducoes <= tabela['simplificado']
    deducao = tabela['simplificado'] if simplificado else deducoes
    base = max(rendimento - deducao, ZERO)

    bruto, piso, faixa = ZERO, ZERO, ZERO
    for teto, aliquota in tabela['faixas']:
        if base > piso:
            bruto += (min(base, teto) if teto is not None else base) * aliquota / 100 - piso * aliquota / 100
            faixa = aliquota
        if teto is None or base <= teto:
            break
        piso = teto

    reducao = ZERO
    for limite, valor, coeficiente in tabela['reducao']:
        if rendimento <= limite:
            reducao = min(max(valor - coeficiente * rendimento, ZERO), bruto)
            break
    imposto = _trunca(bruto - reducao)
    return {
        'tabela': usada, 'rendimento': rendimento.quantize(CENTAVO), 'deducoes': deducoes.quantize(CENTAVO),
        'deducao': deducao.quantize(CENTAVO), 'simplificado': simplificado, 'base': base.quantize(CENTAVO),
        'aliquota': faixa, 'reducao': _trunca(reducao), 'imposto': imposto,
        'aliquota_efetiva': _trunca(imposto / rendimento * 100) if rendimento else ZERO,
        'liquido': (rendimento - imposto).quantize(CENTAVO),
    }


def _brl(valor):
    return 'R$ ' + f'{valor:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def memoria(r):
    """A conta em uma linha, para a Observação do título."""
    deducao = f'{"desconto simplificado" if r["simplificado"] else "deduções"} {_brl(r["deducao"])}'
    return (f'IR calculado (tabela mensal {r["tabela"]}): rendimento {_brl(r["rendimento"])}, {deducao}, '
            f'base {_brl(r["base"])}, imposto {_brl(r["imposto"])}, líquido {_brl(r["liquido"])}.')


@login_required
@exige('pagar.editar')
@require_POST
def calcular_ir(request):
    """{rendimento, previdencia, dependentes, pensao, outras, vencimento} → a conta. Não grava nada."""
    from .views import Invalido, dinheiro
    p = request.POST
    try:
        valores = {}
        for campo, nome in (('rendimento', 'rendimento bruto'), ('previdencia', 'valor da previdência'),
                            ('pensao', 'valor da pensão'), ('outras', 'valor das outras deduções')):
            valor = dinheiro(p.get(campo), obrigatorio=campo == 'rendimento', campo=nome)
            if not valor.is_finite() or not ZERO <= valor <= VALOR_MAXIMO:
                raise Invalido(f'Confira o {nome}.')
            valores[campo] = valor
        if not valores['rendimento']:
            raise Invalido('Informe o rendimento bruto.')
        dependentes = (p.get('dependentes') or '0').strip() or '0'
        if not (dependentes.isascii() and dependentes.isdigit()) or int(dependentes) > MAX_DEPENDENTES:
            raise Invalido('Dependentes: informe a quantidade, em número inteiro.')
    except Invalido as exc:
        return JsonResponse({'ok': False, 'erro': str(exc)}, status=400)
    try:
        vencimento = parse_date(p.get('vencimento') or '')
    except ValueError:
        vencimento = None
    ano = (vencimento or timezone.localdate()).year
    r = calcular(dependentes=int(dependentes), ano=ano, **valores)
    aviso = '' if r['tabela'] == ano else f'A tabela de {ano} não está cadastrada: conta feita com a de {r["tabela"]}.'
    resposta = JsonResponse({'ok': True, 'aviso': aviso, 'memoria': memoria(r),
                             **{k: (str(v) if isinstance(v, D) else v) for k, v in r.items()}})
    resposta['Cache-Control'] = 'private, no-store'
    return resposta
