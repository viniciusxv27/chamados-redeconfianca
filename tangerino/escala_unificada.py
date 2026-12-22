"""A escala da semana (/ponto/escala/) e os grupos (/ponto/escala/grupos/) contando a mesma história (14/12/2026).

Pedido: "Esse é o modelo antigo, adapte as regras dos horários de 40h e 42h semanais, e pegue tudo que foi criado
nessa parte e jogue para /ponto/escala/grupos/, visando organizar a escala e bater, tanto para quem vê em uma visão
e em outra".

- **O que vale no dia** (``celula``): o que foi salvo na semana; dia em branco, ou semana sem nada salvo, vale o grupo
  da pessoa. As duas telas, o app e o assistente leem daqui.
- **Carga da semana** (``carga``, ``erro_da_semana``): a da loja, exata — ES 40h, RJ e SP 42h. Feriado parado vale um
  dia (8h no ES, 8h24 em RJ e SP). Vale das semanas a partir de ``CARGA_DESDE``; as de antes ficam como foram salvas.
- **Grupos pela semana** (``montar_grupos``): quem tem a semana montada e não está em grupo entra num grupo da loja
  com os mesmos horários e folgas.
"""
from collections import Counter
from datetime import date, timedelta
from functools import lru_cache

from django.db import transaction

from . import feriados, modelos_escala
from .models import Escala, EscalaDia, ModeloEscala, ModeloEscalaDia, ModeloEscalaPessoa, minutos_do_dia

CARGA_DESDE = date(2026, 12, 14)
DIAS_DE_TRABALHO = 5
CAMPOS = ('entrada', 'saida_almoco', 'volta_almoco', 'saida')


# ─── O que vale no dia ───────────────────────────────────────────────────────

def vale_a_regra(segunda):
    return segunda >= CARGA_DESDE


def celula(ed, modelo, data, completar=True):
    """O dia ``data`` de uma pessoa, no formato das células da grade.

    ``ed``: o ``EscalaDia`` salvo (ou None). Sem ele, e com ``completar``, vale o dia do grupo (``do_grupo``).
    """
    if ed is not None and ed.preenchido:
        return {'data': data, **{c: getattr(ed, c) for c in CAMPOS}, 'folga': ed.folga, 'feriado': ed.feriado,
                'tipo': ed.tipo, 'minutos': ed.minutos, 'horas': ed.minutos / 60, 'observacao': ed.observacao,
                'do_grupo': False}
    if modelo is not None and completar:
        m = modelos_escala.celula_do_modelo(modelo, data)
        minutos = minutos_do_dia(m['entrada'], m['saida_almoco'], m['volta_almoco'], m['saida'], m['folga'])
        return {'data': data, **{c: m[c] for c in CAMPOS}, 'folga': m['folga'], 'feriado': False,
                'tipo': 'FOLGA' if m['folga'] else 'TRABALHO', 'minutos': minutos, 'horas': minutos / 60,
                'observacao': '', 'do_grupo': True}
    return {'data': data, **dict.fromkeys(CAMPOS), 'folga': False, 'feriado': False, 'tipo': '', 'minutos': 0,
            'horas': 0, 'observacao': '', 'do_grupo': False}


def celulas_da_semana(por_data, modelo, dias):
    """As 7 células de uma pessoa. ``por_data``: {data: EscalaDia}. Devolve (células, veio tudo do grupo?).

    Desde ``CARGA_DESDE``, dia em branco numa semana já salva também vale o do grupo; nas de antes fica em branco.
    """
    tem_algo = any(x is not None and x.preenchido for x in por_data.values())
    completar = not tem_algo or vale_a_regra(dias[0])
    return [celula(por_data.get(d), modelo, d, completar) for d in dias], modelo is not None and not tem_algo


def grupo_para_a_grade(modelo, dias):
    """{data ISO: o dia do grupo} para o editor da semana: limpar um dia volta ao que o grupo manda."""
    hora = lambda t: t.strftime('%H:%M') if t else ''  # noqa: E731
    return {c['data'].isoformat(): {'tipo': c['tipo'], **{k: hora(c[k]) for k in CAMPOS}}
            for c in (celula(None, modelo, d) for d in dias)}


def celulas_do_post(planos, modelo, segunda):
    """As células do que foi digitado. ``planos``: [(data, folga, feriado, (entrada, sa, va, saída), preenchido)]."""
    saida = []
    for data, folga, feriado, horarios, _tem in planos:
        livre = folga or feriado
        ed = EscalaDia(data=data, folga=folga and not feriado, feriado=feriado,
                       **dict(zip(CAMPOS, (None,) * 4 if livre else horarios)))
        saida.append(celula(ed, modelo, data, vale_a_regra(segunda)))
    return saida


def mesma_semana(a, b):
    """As duas listas de células mostram os mesmos tipos e horários?"""
    olhar = lambda c: (c['tipo'], *(c[k] for k in CAMPOS))  # noqa: E731
    return [olhar(x) for x in a] == [olhar(x) for x in b]


def meta(setor, segunda, celulas, outra):
    """Minutos que a semana precisa fechar: a carga da loja; sem ela, ``outra`` (grupo, gravada ou padrão)."""
    c = carga(setor, segunda, celulas)
    return c['meta'] if c else outra


def semana_da_pessoa(user, segunda):
    """A semana de uma pessoa como ela vê (portal, app e assistente): {'celulas', 'minutos', 'meta', 'tem_escala'}."""
    dias = [segunda + timedelta(days=i) for i in range(7)]
    obj = Escala.objects.filter(colaborador=user, semana_inicio=segunda).prefetch_related('dias').first()
    modelo = modelos_escala.modelos_das_pessoas([user.pk]).get(user.pk)
    celulas, _ = celulas_da_semana({d.data: d for d in obj.dias.all()} if obj else {}, modelo, dias)
    metas = {user.pk: modelo.minutos_na_data(segunda)} if modelo else {}
    outra = modelos_escala.meta_da_escala(obj, metas) if obj else metas.get(user.pk, modelos_escala.minutos_padrao())
    return {'celulas': celulas, 'minutos': sum(c['minutos'] for c in celulas),
            'meta': meta(user.sector, segunda, celulas, outra), 'tem_escala': any(c['tipo'] for c in celulas)}


# ─── Carga da semana ─────────────────────────────────────────────────────────

@lru_cache(maxsize=32)
def _feriados_da_uf(ano, uf):
    return frozenset(f['d'] for f in feriados.com_nome(ano, (uf,)))


def feriados_da_semana(segunda, uf):
    """Datas (ISO) de segunda a sábado que são feriado na ``uf``: domingo não tira dia de trabalho de ninguém."""
    dias = [segunda + timedelta(days=i) for i in range(6)]
    return [d.isoformat() for d in dias if d.isoformat() in _feriados_da_uf(d.year, uf)]


def carga(setor, segunda, celulas):
    """A carga da loja nesta semana, ou None (loja sem estado conhecido, ou semana de antes da regra).

    ``celulas``: os 7 dias, com ``data``, ``tipo`` e ``minutos``. Feriado marcado desconta um dia da carga; quem fechou
    a carga cheia nos outros dias também está certo. Folga em cima de um feriado aceita os dois jeitos.
    """
    if not vale_a_regra(segunda):
        return None
    horas, uf = modelos_escala.carga_exigida(setor)
    if not horas:
        return None
    base, credito = horas * 60, horas * 60 // DIAS_DE_TRABALHO
    oficiais = set(feriados_da_semana(segunda, uf))
    total = sum(c['minutos'] for c in celulas)
    uteis = [c for c in celulas if c['data'].weekday() < 6]
    marcados = sum(1 for c in uteis if c['tipo'] == 'FERIADO')
    folgas = sum(1 for c in uteis if c['tipo'] == 'FOLGA' and c['data'].isoformat() in oficiais)
    aceitas = [base - k * credito for k in range(marcados + folgas + 1)]
    meta = total if total in aceitas else base - marcados * credito
    return {'horas': horas, 'uf': uf, 'base': base, 'credito': credito, 'feriados': sorted(oficiais), 'total': total,
            'meta': meta, 'vazios': sum(1 for c in uteis if not c['tipo'])}


def dias_para_copiar(dias, setor, modelo, segunda):
    """Os dias da semana anterior que vão para a de ``segunda``, e a carga como ela fica: (dias, carga).

    Feriado da semana passada não segue para um dia comum quando a pessoa tem grupo: ali vale o dia do grupo.
    """
    alvo = lambda d: segunda + timedelta(days=d.data.weekday())  # noqa: E731
    uf = modelos_escala.carga_exigida(setor)[1]
    if modelo is not None and uf and vale_a_regra(segunda):
        oficiais = feriados_da_semana(segunda, uf)
        dias = [d for d in dias if not d.feriado or alvo(d).isoformat() in oficiais]
    planos = {alvo(d): (alvo(d), d.folga, d.feriado, tuple(getattr(d, c) for c in CAMPOS), True) for d in dias}
    vazio = (False, False, (None,) * 4, False)
    semana = [segunda + timedelta(days=i) for i in range(7)]
    return dias, carga(setor, segunda, celulas_do_post([planos.get(d, (d, *vazio)) for d in semana], modelo, segunda))


def erro_da_semana(c, aceita_menos=False):
    """Por que a semana não pode ser salva ('' = pode). ``c`` vem de ``carga``.

    Ninguém trabalhando (férias, afastamento) passa. Semana com dia em branco passa enquanto não estoura: ainda está
    sendo montada, e aparece como abaixo da carga. ``aceita_menos`` (coordenador, DP, gestor, SUPERADMIN — ver
    ``escala.aceita_abaixo_da_carga``, 22/12/2026): abaixo da carga também passa; acima, nunca.
    """
    if c is None or not c['total'] or c['total'] == c['meta']:
        return ''
    dif = c['total'] - c['meta']
    if dif < 0 and (c['vazios'] or aceita_menos):
        return ''
    h = modelos_escala._hmin
    feriado = f', já descontado o feriado das {c["horas"]}h' if c['meta'] != c['base'] else ''
    return f'{h(c["total"])}, {h(dif)} a {"mais" if dif > 0 else "menos"} que as {h(c["meta"])} ({c["uf"]}{feriado})'


# ─── Calendário dos grupos com a semana de verdade ───────────────────────────

def _dia_json(c):
    """Um dia para o calendário: 0 folga, 1 feriado, None em branco, ou {'t': [[início, fim]…]} em minutos."""
    if c['tipo'] == 'FERIADO':
        return 1
    if c['tipo'] == 'FOLGA':
        return 0
    if not (c['entrada'] and c['saida']):
        return None
    m = lambda t: t.hour * 60 + t.minute  # noqa: E731
    pares = ([(c['entrada'], c['saida_almoco']), (c['volta_almoco'], c['saida'])]
             if c['saida_almoco'] and c['volta_almoco'] else [(c['entrada'], c['saida'])])
    turnos, antes = [], 0
    for a, b in pares:
        i, f = m(a), m(b)
        i += 1440 if i < antes else 0
        f += 1440 if f < i else 0
        turnos.append([i, f])
        antes = f
    return {'t': turnos}


def _semana_json(escala, modelo):
    por_data = {d.data: d for d in escala.dias.all()}
    if not any(d.preenchido for d in por_data.values()):
        return None
    dias = [escala.semana_inicio + timedelta(days=i) for i in range(7)]
    semana = [_dia_json(c) for c in celulas_da_semana(por_data, modelo, dias)[0]]
    if modelo is not None and semana == [_dia_json(celula(None, modelo, d)) for d in dias]:
        return None  # igual ao grupo: o calendário já desenha pelo grupo
    return semana


def com_a_semana(unida, modelos, lojas=None, desde=None):
    """Põe em ``unida`` (``dados_visao_unida``) as pessoas com as semanas salvas e o grupo "Sem grupo" de cada loja.

    ``lojas``: ids das lojas de quem está sem grupo (``'TODAS'`` = todas; None = não traz, é o consultor vendo só o
    grupo dele). Cada grupo ganha ``gente``: [{'n': nome, 's': {'AAAA-MM-DD' (segunda): 7 dias}}], só com as semanas
    diferentes do grupo.
    """
    from django.contrib.auth import get_user_model

    por_id = {g['id']: g for g in unida}
    modelo_de, gente = {}, {}
    for m in modelos:
        if m.pk not in por_id:
            continue
        por_id[m.pk]['gente'] = []
        for p in m.pessoas.all():
            if p.colaborador.is_active:
                modelo_de[p.colaborador_id] = m
                gente[p.colaborador_id] = {'n': _nome(p.colaborador), 's': {}}
                por_id[m.pk]['gente'].append(gente[p.colaborador_id])
    qs = Escala.objects.prefetch_related('dias')
    if desde:
        qs = qs.filter(semana_inicio__gte=desde)
    for e in qs.filter(colaborador_id__in=list(modelo_de)):
        semana = _semana_json(e, modelo_de[e.colaborador_id])
        if semana:
            gente[e.colaborador_id]['s'][e.semana_inicio.isoformat()] = semana
    avulsos = {}
    if lojas is not None:
        User = get_user_model()
        fora = User.objects.filter(is_active=True, hierarchy='PADRAO').exclude(modelo_escala__modelo__inativo=False)
        sem_cadastro = qs.filter(colaborador__isnull=True, setor__isnull=False).select_related('setor')
        if lojas != 'TODAS':
            fora, sem_cadastro = fora.filter(sector_id__in=lojas), sem_cadastro.filter(setor_id__in=lojas)
        fechadas = modelos_escala.lojas_fechadas()
        for e in qs.filter(colaborador__in=fora).select_related('colaborador__sector'):
            avulsos.setdefault((e.colaborador.sector, e.colaborador_id), (_nome(e.colaborador), []))[1].append(e)
        for e in sem_cadastro:
            avulsos.setdefault((e.setor, e.nome_avulso.lower()), (e.nome_avulso, []))[1].append(e)
        for (setor, _), (nome, escalas) in avulsos.items():
            semanas = {e.semana_inicio.isoformat(): s for e in escalas if (s := _semana_json(e, None))}
            if not setor or setor.pk in fechadas or not semanas:
                continue
            g = por_id.get(-setor.pk)
            if g is None:
                g = por_id[-setor.pk] = {
                    'id': -setor.pk, 'nome': 'Sem grupo', 'cor': '#64748B', 'loja': setor.pk, 'loja_nome': setor.name,
                    'semanas': 1, 'ciclo': CARGA_DESDE.isoformat(), 'horas': 0, 'dias': {}, 'feriados': {},
                    'sem_grupo': True, 'gente': []}
                unida.append(g)
            g['gente'].append({'n': nome, 's': semanas})
    for g in unida:
        g.setdefault('gente', []).sort(key=lambda p: p['n'])
        g['membros'] = [p['n'] for p in g['gente']]
        g['pessoas'] = len(g['gente'])
    return unida


def _nome(u):
    return (u.get_full_name() or u.username).strip()


# ─── Grupos montados pela semana ─────────────────────────────────────────────

NOMES_DIAS = ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo']


def _semana_padrao(escalas, setor, atual):
    """A semana comum da pessoa: [(entrada, saída almoço, volta, saída) ou None] × 7, ou None se nenhuma fecha.

    Primeiro as semanas sem feriado (da atual em diante, depois as anteriores); depois a que tem um dia só em branco;
    por fim as de feriado, pondo no feriado o horário que a pessoa costuma fazer (ou folga). Só vale a que fecha a carga.
    """
    horas, uf = modelos_escala.carga_exigida(setor)
    if not horas:
        return None
    exata = horas * 60
    ordem = sorted(escalas, key=lambda e: (e.semana_inicio < atual, abs((e.semana_inicio - atual).days)))
    lidas = []
    for e in ordem:
        por_data = {d.data: d for d in e.dias.all()}
        lidas.append((e, [celula(por_data.get(e.semana_inicio + timedelta(days=i)), None,
                                 e.semana_inicio + timedelta(days=i)) for i in range(7)]))
    turno = lambda c: tuple(c[k] for k in CAMPOS) if c['tipo'] == 'TRABALHO' and c['entrada'] and c['saida'] else None  # noqa: E731
    minutos = lambda dias: sum(minutos_do_dia(*d) for d in dias if d)  # noqa: E731

    def tentar(trocar, por_comum):
        for e, cels in lidas:
            alvo = [i for i, c in enumerate(cels) if trocar(e, c)]
            dias = [turno(c) for c in cels]
            comuns = Counter(d for d in dias if d).most_common(1)
            if not comuns or (trocar is not nada and len(alvo) != 1):
                continue
            if trocar is nada and any(c['tipo'] == 'FERIADO' for c in cels):
                continue
            for i in alvo:
                no_dia = Counter(t for _, outra in lidas_todas if (t := turno(outra[i]))).most_common(1)
                dias[i] = (no_dia or comuns)[0][0] if por_comum else None
            if minutos(dias) == exata:
                return dias
        return None

    nada = lambda e, c: False  # noqa: E731
    em_branco = lambda e, c: c['data'].weekday() < 6 and not c['tipo']  # noqa: E731
    feriado = lambda e, c: c['tipo'] == 'FERIADO'  # noqa: E731
    sem_feriado = [(e, c) for e, c in lidas if not feriados_da_semana(e.semana_inicio, uf)]
    com_feriado = [(e, c) for e, c in lidas if feriados_da_semana(e.semana_inicio, uf)]
    lidas_todas, lidas = lidas, sem_feriado
    achou = tentar(nada, False) or tentar(em_branco, True)
    if achou:
        return achou
    lidas = com_feriado
    return tentar(feriado, True) or tentar(feriado, False) or tentar(nada, False)


def _chave(dias):
    """O que faz duas pessoas serem do mesmo grupo: as folgas, a entrada e a saída de cada dia.

    O almoço fica de fora, porque a equipe reveza o almoço dentro do mesmo turno; o de cada um continua na semana dele.
    """
    return tuple((d[0], d[3]) if d else None for d in dias)


def _chave_do_grupo(modelo):
    if modelo.n_semanas > 1:
        return None
    celulas = [modelos_escala.celula_do_modelo(modelo, CARGA_DESDE + timedelta(days=i)) for i in range(7)]
    return tuple(None if c['folga'] else (c['entrada'], c['saida']) for c in celulas)


def _nome_do_grupo(dias, usados):
    comum = Counter(d for d in dias if d).most_common(1)[0][0]
    faixa = f'{comum[0]:%H:%M}–{comum[3]:%H:%M}'
    folgas = [NOMES_DIAS[i] for i in range(6) if dias[i] is None]
    if folgas == ['sábado']:
        quando = 'Segunda a sexta'
    elif folgas:
        quando = 'Folga ' + ' e '.join(folgas)
    else:
        quando = 'Segunda a sábado'
    if dias[6] is not None:
        quando += ', com domingo'
    outros = [(i, d) for i, d in enumerate(dias[:5]) if d and (d[0], d[3]) != (comum[0], comum[3])]
    if len(outros) == 1:
        i, d = outros[0]
        faixa += f' ({modelos_escala.DIAS_CURTOS[i]} {d[0]:%H:%M})'
    elif outros:
        faixa += ' e outros horários'
    base, n = f'{quando} · {faixa}', 1
    nome = base
    while nome.lower() in usados:
        n += 1
        nome = f'{base} ({n})'
    usados.add(nome.lower())
    return nome


def montar_grupos(setor_ids=None, autor=None, aplicar=False, hoje=None):
    """Põe em grupo quem tem a semana montada e está sem grupo. Devolve uma lista, loja por loja.

    Pessoas da mesma loja com as mesmas folgas, entradas e saídas ficam no mesmo grupo; se a loja já tem um grupo igual, entram
    nele. Quem já está num grupo não muda. Sem ``aplicar`` só mostra o que faria:
    [{'setor', 'grupos': [{'nome', 'pessoas', 'ja_existe', 'pk'}], 'ficaram': [(nome, motivo)]}].
    """
    from django.contrib.auth import get_user_model
    from django.utils import timezone

    hoje = hoje or timezone.localdate()
    atual = hoje - timedelta(days=hoje.weekday())
    fechadas = modelos_escala.lojas_fechadas()
    pessoas = (get_user_model().objects.filter(is_active=True, hierarchy='PADRAO', sector__isnull=False)
               .exclude(modelo_escala__modelo__inativo=False).exclude(sector_id__in=fechadas).select_related('sector')
               .order_by('sector__name', 'first_name', 'last_name'))
    if setor_ids is not None:
        pessoas = pessoas.filter(sector_id__in=list(setor_ids))
    pessoas = {u.pk: u for u in pessoas if modelos_escala.carga_exigida(u.sector)[0]}
    escalas = {}
    for e in (Escala.objects.filter(colaborador_id__in=list(pessoas), semana_inicio__gte=atual - timedelta(days=14))
              .prefetch_related('dias')):
        if any(d.preenchido for d in e.dias.all()):
            escalas.setdefault(e.colaborador_id, []).append(e)

    lojas = {}
    for uid, u in pessoas.items():
        if uid not in escalas:
            continue
        loja = lojas.setdefault(u.sector_id, {'setor': u.sector, 'padroes': {}, 'ficaram': []})
        dias = _semana_padrao(escalas[uid], u.sector, atual)
        if dias is None:
            loja['ficaram'].append((_nome(u), 'nenhuma semana fecha a carga da loja'))
        else:
            loja['padroes'].setdefault(_chave(dias), []).append((u, tuple(dias)))

    saida = []
    with transaction.atomic():
        for sid, loja in sorted(lojas.items(), key=lambda x: x[1]['setor'].name):
            da_loja = list(ModeloEscala.objects.filter(setor_id=sid).prefetch_related('dias'))
            usados = {m.nome.lower() for m in da_loja}
            iguais = {}
            for m in da_loja:
                if not m.inativo and (chave := _chave_do_grupo(m)):
                    iguais.setdefault(chave, m)
            grupos = []
            for chave, quem in sorted(loja['padroes'].items(), key=lambda x: -len(x[1])):
                gente = [u for u, _ in quem]
                dias = Counter(d for _, d in quem).most_common(1)[0][0]  # o almoço mais comum do grupo
                modelo = iguais.get(chave)
                nome = modelo.nome if modelo else _nome_do_grupo(dias, usados)
                if aplicar:
                    if modelo is None:
                        modelo = _criar(nome, sid, dias, autor, hoje)
                    for u in gente:
                        ModeloEscalaPessoa.objects.update_or_create(
                            colaborador_id=u.pk, defaults={'modelo': modelo, 'definido_por': autor})
                grupos.append({'nome': nome, 'pessoas': [_nome(u) for u in gente], 'ja_existe': chave in iguais,
                               'pk': modelo.pk if modelo else None})
            saida.append({'setor': loja['setor'], 'grupos': grupos, 'ficaram': loja['ficaram']})
    return saida


def _criar(nome, setor_id, dias, autor, hoje):
    modelo = ModeloEscala.objects.create(
        nome=nome, setor_id=setor_id, cor=modelos_escala.cor_livre(setor_id), criado_por=autor, atualizado_por=autor,
        descricao=f'Montado pela escala da semana em {hoje:%d/%m/%Y}')
    linhas = []
    for i, d in enumerate(dias):
        x = ModeloEscalaDia(modelo=modelo, semana=1, dia_semana=i, folga=d is None)
        if d:
            entrada, saida_almoco, volta_almoco, saida = d
            if saida_almoco and volta_almoco:
                x.entrada1, x.saida1, x.entrada2, x.saida2 = entrada, saida_almoco, volta_almoco, saida
            else:
                x.entrada1, x.saida1 = entrada, saida
        linhas.append(x)
    ModeloEscalaDia.objects.bulk_create(linhas)
    return modelo
