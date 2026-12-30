"""Dias úteis do mês para a meta "Proporcional" do quadro (01/12/2026).

Conta segunda a sábado (a loja abre no sábado) menos os feriados nacionais — fixos e a Sexta-feira Santa.
É só a sugestão do campo: na tela, o total do mês é editável (feriado municipal, loja que não abre sábado).
"""
from calendar import monthrange
from datetime import date, timedelta

FIXOS = {(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2), (11, 15), (11, 20), (12, 25)}


def pascoa(ano):
    """Domingo de Páscoa (algoritmo de Meeus/Butcher)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(ano, mes, dia)


def feriados(ano):
    return {date(ano, m, d) for m, d in FIXOS} | {pascoa(ano) - timedelta(days=2)}


def dias_uteis_do_mes(ano, mes):
    return dias_uteis_entre(date(ano, mes, 1), date(ano, mes, monthrange(ano, mes)[1]))


def dias_uteis_entre(inicio, fim):
    """Dias úteis de ``inicio`` a ``fim`` (os dois contam), no mesmo ano."""
    livres = feriados(inicio.year)
    dias = (inicio + timedelta(days=n) for n in range((fim - inicio).days + 1))
    return sum(1 for d in dias if d.weekday() < 6 and d not in livres)
