"""Alertas automáticos da escala da semana (10/12/2026).

Pedido: avisar quando houver "apenas um colaborador trabalhando em determinado horário (para shopping atenção a
abertura e fechamento descoberto)", quando "a jornada diária ultrapassar 8h24", quando houver "sete dias
consecutivos de trabalho sem folga" e quando "a carga horária semanal estiver acima ou abaixo do estabelecido".

O motor (``calcular``) trabalha só com as linhas da grade (as mesmas de ``views._montar_grade``): serve para a
tela, para os alertas ao vivo (o que está digitado, antes de salvar) e para o painel do DP.
"""
from datetime import time

LIMITE_DIA_MIN = 8 * 60 + 24
DIAS_NOME = ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo']


def _no_dia(d):
    """'na segunda (14/12)' / 'no sábado (19/12)'."""
    nome = DIAS_NOME[d.weekday()]
    return f"{'no' if d.weekday() >= 5 else 'na'} {nome} ({d:%d/%m})"

# Ordem de gravidade na tela.
TIPOS = {
    'descoberto': 'Loja sem ninguém',
    'uma_pessoa': 'Uma pessoa só',
    'jornada': 'Mais de 8h24 no dia',
    'sete_dias': '7 dias sem folga',
    'carga': 'Carga da semana',
}


def papel_gerencia(user):
    """'GO' (gerente operacional), 'GG' (gerente da loja) ou ''."""
    if user is None:
        return ''
    cargo = (getattr(user, 'job_title', '') or '').upper()
    if 'OPERACIONAL' in cargo and 'GERENTE' in cargo:
        return 'GO'
    if 'GERENTE' in cargo:
        return 'GG'
    from .escala import GERENTES_GROUP
    if getattr(user, 'pk', None) and user.communication_groups.filter(name__iexact=GERENTES_GROUP).exists():
        return 'GG'
    return ''


def horarios_das_lojas(setor_ids):
    """{setor_id: {'tipo': 'RUA'|'SHOPPING', 'dias': {0..6: (abre, fecha) ou None (fechada)}}}.

    Só entram as lojas com horário cadastrado; dia sem linha conta como fechado.
    """
    from .models import HorarioLoja
    ids = [i for i in set(setor_ids) if i]
    if not ids:
        return {}
    saida = {}
    for hl in HorarioLoja.objects.filter(setor_id__in=ids).prefetch_related('dias'):
        dias = {i: None for i in range(7)}
        for d in hl.dias.all():
            if not d.fechada and d.abre and d.fecha:
                dias[d.dia_semana] = (d.abre, d.fecha)
        saida[hl.setor_id] = {'tipo': hl.tipo, 'dias': dias}
    return saida


# ─── Contas ─────────────────────────────────────────────────────────────────

def _m(t):
    return t.hour * 60 + t.minute if t else None


def _hhmm(m):
    m = int(m) % (24 * 60) if m != 24 * 60 else m
    return f'{m // 60:02d}:{m % 60:02d}'


def _horas(m):
    h, r = divmod(int(m), 60)
    return f'{h}h{r:02d}' if r else f'{h}h'


def _trabalha(c):
    return c.get('tipo') == 'TRABALHO' and bool(_intervalos(c))


def _intervalos(c):
    """Pedaços do dia em minutos [(ini, fim)], sem o almoço; turno que vira a meia-noite vai até 24:00."""
    if c.get('tipo') not in ('TRABALHO', '', None):
        return []
    ent, sai = _m(c.get('entrada')), _m(c.get('saida'))
    alm, vol = _m(c.get('saida_almoco')), _m(c.get('volta_almoco'))
    pares = [(ent, alm), (vol, sai)] if (alm is not None and vol is not None) else [(ent, sai)]
    saida = []
    for i, f in pares:
        if i is None or f is None:
            continue
        if f <= i:
            f += 24 * 60
        saida.append((i, min(f, 24 * 60)))
    return saida


def _minutos_dia(c):
    return sum(f - i for i, f in _intervalos(c))


def _alerta(tipo, nivel, texto, chave=None, data=None, loja_id=None):
    return {'tipo': tipo, 'nivel': nivel, 'texto': texto, 'chave': chave, 'data': data, 'loja_id': loja_id}


def calcular(linhas, dias, horarios=None, anteriores=None, nomes_lojas=None):
    """Alertas da semana para as ``linhas`` da grade.

    ``horarios``: ``horarios_das_lojas`` (sem horário, a janela do dia vai da primeira entrada à última saída).
    ``anteriores``: {chave: [trabalhou?] dos 6 dias antes da segunda}, para os 7 dias seguidos.
    """
    horarios = horarios or {}
    anteriores = anteriores or {}
    nomes_lojas = nomes_lojas or {}
    alertas = []

    for ln in linhas:
        chave, nome = ln['chave'], ln['nome']
        celulas = ln['celulas']
        # Jornada do dia
        for c in celulas:
            m = _minutos_dia(c) if c.get('tipo') == 'TRABALHO' else 0
            if m > LIMITE_DIA_MIN:
                alertas.append(_alerta('jornada', 'alto',
                                       f'{nome}: {_horas(m)} {_no_dia(c["data"])}, passa de 8h24 por dia',
                                       chave, c['data'], ln.get('loja_id')))
        # Sete dias seguidos
        seq = list(anteriores.get(chave, []))[-6:]
        corrida = 0
        for x in seq:
            corrida = corrida + 1 if x else 0
        for c in celulas:
            corrida = corrida + 1 if _trabalha(c) else 0
            if corrida == 7:
                alertas.append(_alerta('sete_dias', 'alto',
                                       f'{nome}: 7 dias seguidos sem folga (até {DIAS_NOME[c["data"].weekday()]}, {c["data"]:%d/%m})', chave, c['data'], ln.get('loja_id')))
        # Carga da semana (semana vazia não conta: ainda não foi montada)
        total, meta = ln.get('minutos') or 0, ln.get('meta_minutos')
        if total and meta and total != meta:
            lado = 'acima' if total > meta else 'abaixo'
            alertas.append(_alerta('carga', 'medio', f'{nome}: {_horas(total)} na semana, {lado} da meta de '
                                                     f'{_horas(meta)}', chave, None, ln.get('loja_id')))

    # Cobertura: por loja e por dia
    por_loja = {}
    for ln in linhas:
        por_loja.setdefault(ln.get('loja_id'), []).append(ln)
    for loja_id, gente in por_loja.items():
        hl = horarios.get(loja_id)
        loja_nome = nomes_lojas.get(loja_id) or ''
        prefixo = f'{loja_nome}: ' if loja_nome else ''
        for i, d in enumerate(dias):
            pedacos = []
            for ln in gente:
                c = next((x for x in ln['celulas'] if x['data'] == d), None)
                if c and c.get('tipo') == 'TRABALHO':
                    pedacos += [(a, b, (ln['chave'], ln['nome'])) for a, b in _intervalos(c)]
            if hl is not None:
                janela = hl['dias'].get(d.weekday())
                if janela is None:
                    continue
                ini, fim = _m(janela[0]), _m(janela[1])
                if fim <= ini:
                    fim = 24 * 60
            else:
                if not pedacos:
                    continue
                ini, fim = min(p[0] for p in pedacos), max(p[1] for p in pedacos)
            dia_txt = _no_dia(d)
            for a, b, quem in _vazios(pedacos, ini, fim):
                if not quem:
                    if a == ini and b == fim:
                        rot = 'ninguém escalado com a loja aberta'
                    elif a == ini:
                        rot = 'abertura descoberta'
                    elif b == fim:
                        rot = 'fechamento descoberto'
                    else:
                        rot = 'ninguém na loja'
                    alertas.append(_alerta('descoberto', 'alto',
                                           f'{prefixo}{rot[0].upper() + rot[1:]} das {_hhmm(a)} às {_hhmm(b)} '
                                           f'{dia_txt}', None, d, loja_id))
                else:
                    alertas.append(_alerta('uma_pessoa', 'medio',
                                           f'{prefixo}só {quem[1]} das {_hhmm(a)} às {_hhmm(b)} {dia_txt}',
                                           None, d, loja_id))
    ordem = list(TIPOS)
    alertas.sort(key=lambda x: (ordem.index(x['tipo']), x['data'] or dias[0], x['texto']))
    return alertas


def _vazios(pedacos, ini, fim):
    """Trechos de [ini, fim) com 0 ou 1 pessoa: [(a, b, (chave, nome) ou None)], vizinhos iguais juntos."""
    marcos = {ini, fim}
    for a, b, _ in pedacos:
        if ini < a < fim:
            marcos.add(a)
        if ini < b < fim:
            marcos.add(b)
    marcos = sorted(marcos)
    saida = []
    for a, b in zip(marcos, marcos[1:]):
        quem = {n for x, y, n in pedacos if x <= a and y >= b}
        if len(quem) >= 2:
            continue
        nome = next(iter(quem)) if quem else None
        if saida and saida[-1][1] == a and saida[-1][2] == nome:
            saida[-1] = (saida[-1][0], b, nome)
        else:
            saida.append((a, b, nome))
    return saida


def resumo(alertas):
    """{'total': n, <tipo>: n, ...}."""
    saida = {'total': len(alertas)}
    for a in alertas:
        saida[a['tipo']] = saida.get(a['tipo'], 0) + 1
    return saida


# ─── Consultas em lote (para a grade e o painel do DP) ───────────────────────

def papeis(usuarios):
    """{user.pk: 'GG'|'GO'|''} numa consulta só (o grupo GERENTES conta como GG)."""
    from .escala import GERENTES_GROUP
    usuarios = [u for u in usuarios if u is not None]
    if not usuarios:
        return {}
    from django.contrib.auth import get_user_model
    no_grupo = set(get_user_model().objects.filter(
        pk__in=[u.pk for u in usuarios], communication_groups__name__iexact=GERENTES_GROUP)
        .values_list('pk', flat=True))
    saida = {}
    for u in usuarios:
        cargo = (u.job_title or '').upper()
        if 'GERENTE' in cargo and 'OPERACIONAL' in cargo:
            saida[u.pk] = 'GO'
        elif 'GERENTE' in cargo or u.pk in no_grupo:
            saida[u.pk] = 'GG'
        else:
            saida[u.pk] = ''
    return saida


def dias_anteriores(colaborador_ids, semana_inicio, modelos=None):
    """{str(colaborador_id): [trabalhou?] de terça a domingo da semana anterior} (para os 7 dias seguidos).

    Semana anterior salva vale o que foi salvo (dia sem linha = não trabalhou); sem nada salvo, vale o grupo.
    """
    from datetime import timedelta

    from . import modelos_escala
    from .models import Escala, EscalaDia

    ids = [i for i in colaborador_ids if i]
    if not ids:
        return {}
    modelos = modelos or {}
    antes = semana_inicio - timedelta(days=7)
    datas = [semana_inicio - timedelta(days=6 - i) for i in range(6)]
    salvas = set(Escala.objects.filter(colaborador_id__in=ids, semana_inicio=antes)
                 .values_list('colaborador_id', flat=True))
    feitos = {}
    for d in EscalaDia.objects.filter(escala__colaborador_id__in=ids, escala__semana_inicio=antes,
                                      data__in=datas).select_related('escala'):
        feitos[(d.escala.colaborador_id, d.data)] = d.tipo == 'TRABALHO' and d.minutos > 0
    saida = {}
    for uid in ids:
        if uid in salvas:
            saida[str(uid)] = [feitos.get((uid, d), False) for d in datas]
        elif uid in modelos:
            m = modelos[uid]
            celulas = [modelos_escala.celula_do_modelo(m, d) for d in datas]
            saida[str(uid)] = [(not c['folga']) and bool(c['entrada']) for c in celulas]
        else:
            saida[str(uid)] = [False] * 6
    return saida
