"""Assiduidade do Guardião (missão 11, Ciclo 1 — dez/2026): os dias do ponto que entram na conta.

Fonte: as mesmas linhas do relatório de ponto (``tangerino.pendencias``): previsto pela jornada, escala ou
costume, sem feriado, férias, atestado e folga (dia abonado não é elegível e não prejudica ninguém).

- **Assiduidade**: dias elegíveis com batida ÷ dias elegíveis. Dia previsto sem nenhuma batida é falta.
- **Pontualidade**: dias trabalhados sem atraso nem saída antecipada ÷ dias trabalhados. O atraso é o que faltou
  para a jornada prevista do dia, com a tolerância de 10 minutos (CLT) que o portal já usa. Dia com batida
  esquecida fica fora desta conta: as horas dele não dizem nada.

Só dia fechado conta (até ontem) e só o que já foi sincronizado da Sólides. O DP corrige no ponto (abono, ajuste)
e a nota acompanha.
"""
import hashlib
import logging

from django.core.cache import cache

logger = logging.getLogger(__name__)

# Motivos por que a pessoa não tem conta: sem ponto na Sólides, dispensada de bater, ponto não sincronizado.
SEM_PONTO, DISPENSADO, SEM_DADOS = 'sem_ponto', 'dispensado', 'sem_dados'


def _vazio():
    return {'motivo': '', 'elegiveis': 0, 'cumpridos': 0, 'trabalhados': 0, 'conformes': 0, 'faltas': [],
            'atrasos': [], 'esquecidos': []}


def contar_linhas(linhas, tolerancia=None):
    """{user_id: conta} a partir das linhas de ``pendencias.linhas_do_periodo``."""
    from tangerino import pendencias
    tolerancia = pendencias.TOLERANCIA_ABSENTEISMO if tolerancia is None else tolerancia
    contas = {}
    for l in linhas:
        if not l['previsto_segundos']:
            continue                                    # folga, feriado, férias, atestado: não é dia elegível
        c = contas.setdefault(l['usuario'].pk, _vazio())
        c['elegiveis'] += 1
        motivos = ' '.join(l['pendencias'])
        if 'nenhuma batida' in motivos:
            c['faltas'].append(l['data'])
            continue
        c['cumpridos'] += 1
        if 'Faltou' in motivos or 'em aberto' in motivos:
            c['esquecidos'].append(l['data'])
            continue
        c['trabalhados'] += 1
        faltou = l['previsto_segundos'] - l['trabalhado_segundos']
        if faltou > tolerancia:
            c['atrasos'].append((l['data'], faltou // 60))
        else:
            c['conformes'] += 1
    return contas


def contar(pessoas, inicio, ate):
    """{user_id: conta} dos dias de ``inicio`` a ``ate``; ``motivo`` diz por que não há conta. Guardado 10 min."""
    saida = {}
    com_ponto = []
    for p in pessoas:
        if getattr(p, 'tangerino_employee_id', None):
            com_ponto.append(p)
        else:
            saida[p.pk] = {**_vazio(), 'motivo': SEM_PONTO}
    if not com_ponto:
        return saida
    if ate < inicio:
        saida.update({p.pk: _vazio() for p in com_ponto})       # mês começou hoje: nenhum dia fechado ainda
        return saida
    assinatura = hashlib.sha1(','.join(str(p.pk) for p in sorted(com_ponto, key=lambda p: p.pk)).encode()).hexdigest()[:12]
    chave = f'rotina_adm:guardiao:ponto:v1:{inicio:%Y%m%d}:{ate:%Y%m%d}:{assinatura}'
    guardado = cache.get(chave)
    if guardado is None:
        from tangerino import pendencias
        from tangerino.models import GRUPO_SEM_PONTO_ID, CoberturaPonto
        from users.models import User
        dispensados = set(User.objects.filter(pk__in=[p.pk for p in com_ponto],
                                              communication_groups=GRUPO_SEM_PONTO_ID).values_list('pk', flat=True))
        cobertura = CoberturaPonto.mapa([p.tangerino_employee_id for p in com_ponto])
        contas = contar_linhas(pendencias.linhas_do_periodo(inicio, ate, usuarios=com_ponto, buscar=False))
        guardado = {}
        for p in com_ponto:
            faixa = cobertura.get(p.tangerino_employee_id)
            if p.pk in dispensados:
                guardado[p.pk] = {**_vazio(), 'motivo': DISPENSADO}
            elif p.pk in contas:
                guardado[p.pk] = contas[p.pk]
            elif faixa and faixa[0] <= inicio and faixa[1] >= ate:
                guardado[p.pk] = _vazio()               # ponto em dia e nenhum dia elegível (férias, afastamento)
            else:
                guardado[p.pk] = {**_vazio(), 'motivo': SEM_DADOS}
        cache.set(chave, guardado, 600)
    saida.update(guardado)
    return saida
