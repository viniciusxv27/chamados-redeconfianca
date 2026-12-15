"""Auditoria D-1 · produtividade de quem audita (14/12/2026, só SUPERADMIN).

Sai do histórico da esteira (``verificacao_vendas_log``): cada verificação salva à mão grava quem e quando, na hora de
Brasília. O que o portal grava sozinho (cruzamentos SVA e Fixa, planilha, valores originais) não é trabalho de auditoria
e aparece à parte.

Como conta, para os números sempre somarem:
- a venda entra uma vez por pessoa e por dia, na hora em que foi salva pela primeira vez naquele dia; corrigir e salvar
  de novo no mesmo dia não conta outra vez;
- serviço é cada item da venda (uma venda com Alta + SVA tem dois);
- tempo auditando soma os intervalos entre uma gravação e a seguinte; parada maior que ``PAUSA`` não entra. É com ele
  que sai o ritmo por hora.
"""
import datetime as dt
import json
from collections import Counter, defaultdict

from . import mysql as db
from . import regras

PAUSA = dt.timedelta(minutes=30)
MAXIMO_DE_DIAS = 366
# Cargas que o sistema antigo gravou como se fossem pessoas.
NAO_SAO_PESSOAS = ('Planilha ', 'Semear ')
AUTOMATICOS = {'CRUZAMENTO_SVA': 'Cruzamento SVA', 'CRUZAMENTO_FIXA': 'Cruzamento Fixa', 'PLANILHA': 'Planilha importada'}


def periodo(de, ate):
    """(de, até) lidos da tela; sem datas, o mês corrente até hoje. Levanta ValueError com o que falar."""
    hoje = regras.hoje()
    try:
        de = dt.date.fromisoformat(de) if de else hoje.replace(day=1)
        ate = dt.date.fromisoformat(ate) if ate else hoje
    except ValueError:
        raise ValueError('Data inválida.')
    if de > ate:
        raise ValueError('A data inicial é depois da final.')
    if (ate - de).days >= MAXIMO_DE_DIAS:
        raise ValueError('Escolha no máximo um ano.')
    return de, ate


def _pessoa(nome):
    return bool(nome) and not nome.startswith(NAO_SAO_PESSOAS)


def _venda(linha):
    """Nº da venda; a verificação reaberta saiu da tabela, então vem do que foi gravado no histórico."""
    if linha['id_venda']:
        return str(linha['id_venda'])
    try:
        return str(json.loads(linha['dados'] or '{}').get('id_venda') or '') or f's{linha["id_servico"]}'
    except (ValueError, AttributeError):
        return f's{linha["id_servico"]}'


def _ativo(horarios):
    """Segundos auditando, sem as pausas."""
    return sum((b - a).total_seconds() for a, b in zip(horarios, horarios[1:]) if b - a <= PAUSA)


def _ritmo(vendas, segundos):
    """Vendas por hora; com menos de 10 minutos seguidos a conta não diz nada."""
    return round(vendas * 3600 / segundos, 1) if segundos >= 600 else None


def montar(de, ate, usuario=''):
    linhas = db.consultar(
        "SELECT l.id_servico, l.evento, l.usuario, l.em, v.id_venda, v.status, "
        "CASE WHEN v.id_venda IS NULL THEN l.dados END AS dados "
        "FROM verificacao_vendas_log l LEFT JOIN verificacao_vendas v ON v.id_servico = l.id_servico "
        "WHERE l.em >= %s AND l.em < %s AND l.evento <> 'ORIGINAL' ORDER BY l.em, l.id",
        (dt.datetime.combine(de, dt.time()), dt.datetime.combine(ate + dt.timedelta(days=1), dt.time())))
    automaticos, outros, nomes = Counter(), defaultdict(Counter), set()
    turnos = defaultdict(lambda: {'horarios': [], 'vendas': {}, 'servicos': {}})   # (pessoa, dia) → o dia dela
    for linha in linhas:
        nome, evento = (linha['usuario'] or '').strip(), linha['evento']
        if evento in AUTOMATICOS:
            automaticos[AUTOMATICOS[evento]] += 1
            continue
        if not _pessoa(nome):
            continue
        if evento in ('SALVAR', 'CONTESTACAO', 'REABRIR'):
            nomes.add(nome)
        if usuario and nome != usuario:
            continue
        if evento != 'SALVAR':
            outros[nome][evento] += 1
            continue
        turno = turnos[(nome, linha['em'].date())]
        turno['horarios'].append(linha['em'])
        turno['vendas'].setdefault(_venda(linha), linha['em'])
        turno['servicos'][linha['id_servico']] = linha['status']

    por_dia, por_hora, detalhe = defaultdict(Counter), Counter(), []
    pessoas = defaultdict(lambda: {'vendas': 0, 'servicos': 0, 'divergencias': 0, 'segundos': 0, 'dias': 0, 'melhor': None})
    for (nome, dia), turno in sorted(turnos.items(), key=lambda x: (x[0][1], x[0][0])):
        vendas, segundos = len(turno['vendas']), _ativo(turno['horarios'])
        horas = Counter(em.hour for em in turno['vendas'].values())
        divergencias = sum(1 for s in turno['servicos'].values() if s == 'DIVERGENTE')
        por_hora.update(horas)
        por_dia[dia].update(horas)
        pico = max(horas, key=lambda h: (horas[h], -h))
        detalhe.append({'data': dia.isoformat(), 'usuario': nome, 'vendas': vendas, 'servicos': len(turno['servicos']),
                        'divergencias': divergencias, 'primeiro': turno['horarios'][0].strftime('%H:%M'),
                        'ultimo': turno['horarios'][-1].strftime('%H:%M'), 'minutos': round(segundos / 60),
                        'ritmo': _ritmo(vendas, segundos), 'pico': pico, 'pico_vendas': horas[pico]})
        p = pessoas[nome]
        p['vendas'] += vendas
        p['servicos'] += len(turno['servicos'])
        p['divergencias'] += divergencias
        p['segundos'] += segundos
        p['dias'] += 1
        if p['melhor'] is None or vendas > p['melhor']['vendas']:
            p['melhor'] = {'data': dia.isoformat(), 'vendas': vendas}

    def resumo(p, nome=''):
        eventos = outros.get(nome, Counter())
        return {'usuario': nome, 'vendas': p['vendas'], 'servicos': p['servicos'], 'divergencias': p['divergencias'],
                'dias': p['dias'], 'media_dia': round(p['vendas'] / p['dias'], 1) if p['dias'] else 0,
                'minutos': round(p['segundos'] / 60), 'ritmo': _ritmo(p['vendas'], p['segundos']), 'melhor': p['melhor'],
                'contestacoes': eventos['CONTESTACAO'], 'reaberturas': eventos['REABRIR']}

    lista = [resumo(pessoas[n], n) for n in (set(pessoas) | set(outros))]
    lista.sort(key=lambda x: (-x['vendas'], x['usuario']))
    soma = {k: sum(p[k] for p in pessoas.values()) for k in ('vendas', 'servicos', 'divergencias', 'segundos')}
    dias_trabalhados = len(por_dia)
    # O melhor dia do conjunto é o do total do dia, não o de uma pessoa.
    melhor = max(por_dia, key=lambda d: (sum(por_dia[d].values()), d)) if por_dia else None
    return {
        'de': de.isoformat(), 'ate': ate.isoformat(), 'usuario': usuario, 'nomes': sorted(nomes),
        'total': {'vendas': soma['vendas'], 'servicos': soma['servicos'], 'divergencias': soma['divergencias'],
                  'dias': dias_trabalhados,
                  'media_dia': round(soma['vendas'] / dias_trabalhados, 1) if dias_trabalhados else 0,
                  'minutos': round(soma['segundos'] / 60), 'ritmo': _ritmo(soma['vendas'], soma['segundos']),
                  'melhor': {'data': melhor.isoformat(), 'vendas': sum(por_dia[melhor].values())} if melhor else None,
                  'contestacoes': sum(c['CONTESTACAO'] for c in outros.values()),
                  'reaberturas': sum(c['REABRIR'] for c in outros.values())},
        'usuarios': lista,
        'horas': [por_hora[h] for h in range(24)],
        'dias': [{'data': d.isoformat(), 'vendas': sum(por_dia[d].values()) if d in por_dia else 0,
                  'horas': [por_dia[d][h] for h in range(24)] if d in por_dia else None}
                 for d in (de + dt.timedelta(days=i) for i in range((ate - de).days + 1))],
        'detalhe': detalhe[::-1],
        'automaticos': [{'nome': n, 'servicos': q} for n, q in automaticos.most_common()],
    }
