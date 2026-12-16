"""Dias úteis usados na projeção do simulador (16/12/2026).

O SUPERADMIN marca no calendário de /simulator/admin/dias-uteis/ os dias que contam em cada mês
(``CalendarioDiasUteis``). Mês sem calendário salvo segue o padrão: segunda a sexta, menos os
feriados nacionais.
"""
from calendar import monthrange
from datetime import date, timedelta

from quadro_hc.dias_uteis import pascoa

from .models import CalendarioDiasUteis
from .sql_realizado import memo_do_request

FIXOS = {
    (1, 1): 'Confraternização Universal',
    (4, 21): 'Tiradentes',
    (5, 1): 'Dia do Trabalho',
    (9, 7): 'Independência',
    (10, 12): 'N. S. Aparecida',
    (11, 2): 'Finados',
    (11, 15): 'Proclamação da República',
    (11, 20): 'Consciência Negra',
    (12, 25): 'Natal',
}


def feriados_nacionais(ano):
    """{data: nome}, com os móveis que o simulador sempre descontou (Carnaval e Corpus Christi)."""
    domingo = pascoa(ano)
    return {
        **{date(ano, m, d): nome for (m, d), nome in FIXOS.items()},
        domingo - timedelta(days=48): 'Carnaval (segunda)',
        domingo - timedelta(days=47): 'Carnaval (terça)',
        domingo - timedelta(days=2): 'Sexta-feira Santa',
        domingo + timedelta(days=60): 'Corpus Christi',
    }


def dias_padrao(ano, mes):
    livres = feriados_nacionais(ano)
    return [d for d in range(1, monthrange(ano, mes)[1] + 1)
            if date(ano, mes, d).weekday() < 5 and date(ano, mes, d) not in livres]


def dias_do_mes(ano, mes):
    """Os dias que contam no mês: o calendário salvo ou o padrão.

    Dentro do ``realized_prefetch`` (tabela da rede) a consulta sai uma vez só.
    """
    def ler():
        return CalendarioDiasUteis.objects.filter(ano=ano, mes=mes).values_list('dias_uteis', flat=True).first()

    return memo_do_request(('dias_uteis', ano, mes), ler) or dias_padrao(ano, mes)


def contar(dias, referencia):
    """(dias úteis até ontem, dias úteis do mês) na ``referencia``: hoje ainda não passou."""
    return sum(1 for d in dias if d < referencia.day), len(dias)


def dataset_com_outros_dias(dataset, atual):
    """O cache do dia foi calculado com outro calendário? Cache sem ``du`` é de antes: usou o padrão."""
    built_on = dataset.get('built_on')
    usado = dataset.get('du') or (contar(dias_padrao(built_on.year, built_on.month), built_on) if built_on else None)
    return usado is not None and tuple(usado) != tuple(atual)
