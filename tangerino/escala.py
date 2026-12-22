"""Regras de acesso e consultas da Escala (quadro semanal montado no portal).

Três papéis, um só lugar:

* **Gerente** — quem está no grupo GERENTES. Monta a escala da própria loja:
  colaboradores PADRÃO que dividem setor com ele e não são, eles mesmos,
  gerentes.
* **Gestor global** — o SUPERADMIN e quem ele indicar em ``EscalaConfig``.
  Enxerga e edita a escala de qualquer setor.
* **Colaborador** — vê só a própria escala, sem editar (tratado na view).

A escala é independente do Tangerino: não fala com a API, então funciona mesmo
com a integração fora do ar.
"""
import calendar
from datetime import date, timedelta

from django.db.models import Q

# Grupo de comunicação (/users/manage/groups/) que reúne os gerentes de loja.
# Casado por nome, como o resto do sistema faz com GERENTES (ver
# ``User.can_create_contestations``): renomear na tela é raro e o nome é o que
# as pessoas reconhecem.
GERENTES_GROUP = 'GERENTES'


# ─── Papéis ──────────────────────────────────────────────────────────────────

def e_gerente(user):
    """Está no grupo GERENTES (monta a escala da própria loja)."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    return user.communication_groups.filter(name__iexact=GERENTES_GROUP).exists()


def e_gestor_global(user):
    """Enxerga/edita a escala de todos os setores.

    SUPERADMIN, a hierarquia ADMINISTRAÇÃO (ver User.can_manage_rh) e quem for
    indicado em EscalaConfig. O gerente de loja continua vendo só a dele.
    """
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    if getattr(user, 'can_manage_rh', lambda: False)():
        return True
    from .models import EscalaConfig
    return EscalaConfig.get().gestores.filter(pk=user.pk).exists()


# ─── Regra única: quem vê e quem edita cada parte (09/12/2026) ───────────────
# Pedido: "Eu posso, como superadmin também, definir quem vai poder ver o quê, de todas as partes, e também
# preciso que os coordenadores das carteiras possam definir as escalas das suas lojas, assim como os gerentes".

TODAS = 'TODAS'
AREAS = ('semana', 'grupos', 'pedidos', 'solides')


def lojas_do_coordenador(user):
    """Lojas das carteiras do Quadro de HC que ``user`` coordena."""
    from quadro_hc.models import Carteira
    return set(Carteira.objects.filter(coordenador=user).values_list('lojas', flat=True)) - {None}


def aceita_abaixo_da_carga(user, setor_id):
    """Pode salvar a semana abaixo da carga da loja (22/12/2026): o coordenador da carteira dessa loja, o DP, o gestor
    global e o SUPERADMIN. Acima da carga continua recusado para todo mundo; o gerente segue com a carga exata.

    Pedido: "A folga do pessoal de Miracema continua com erro, libere para o coordenador editar com - da carga horaria
    mesmo" (a folga extra numa semana com feriado deixava a pessoa abaixo das 42h e o salvar recusava).
    """
    from . import modelos_escala
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    memo = user.__dict__.setdefault('_escala_menos', {})
    if 'acima' not in memo:
        memo['acima'] = bool(modelos_escala.e_superadmin(user) or e_gestor_global(user) or modelos_escala.e_dp(user))
        memo['coordena'] = lojas_do_coordenador(user)
    return memo['acima'] or (setor_id is not None and int(setor_id) in memo['coordena'])


def _calcular_lojas(user, area, acao):
    from . import modelos_escala
    from .models import AcessoEscala

    if modelos_escala.e_superadmin(user):
        return TODAS
    if e_gestor_global(user) and (area in ('semana', 'grupos') or (area, acao) == ('pedidos', 'ver')):
        return TODAS
    if area in ('grupos', 'pedidos', 'solides') and modelos_escala.e_dp(user):
        return TODAS
    lojas = set()
    if area == 'semana':
        if e_gerente(user):
            lojas |= setores_do_gerente(user)
        lojas |= lojas_do_coordenador(user)
    if (area, acao) == ('grupos', 'ver') and e_gerente(user):
        # O gerente vê os grupos da loja dele (11/12/2026); editar, só o que o grupo liberar (partes_do_gerente).
        lojas |= setores_do_gerente(user)
    acesso = AcessoEscala.objects.filter(user=user, ativo=True).first()
    if acesso:
        chaves = set(acesso.permissoes or [])
        if f'{area}.{acao}' in chaves or f'{area}.editar' in chaves:
            if acesso.alcance == AcessoEscala.REDE:
                return TODAS
            lojas |= set(acesso.lojas.values_list('id', flat=True))
    return lojas


def lojas_permitidas(user, area, acao='ver'):
    """``TODAS`` ou o conjunto de ids das lojas em que ``user`` pode ``acao`` (ver/editar) na ``area``.

    Soma as fontes: SUPERADMIN (tudo); gestor global (semana, grupos e ver os pedidos); DP (grupos,
    pedidos e Sólides); gerente (semana das lojas dele); coordenador (semana das lojas da carteira);
    liberação do SUPERADMIN (``AcessoEscala``: editar inclui ver; alcance "lojas" sem loja = nenhuma).
    Guardado no próprio objeto do usuário (vale para a requisição).
    """
    if not (user and getattr(user, 'is_authenticated', False)):
        return set()
    memo = user.__dict__.setdefault('_escala_lojas', {})
    chave = (area, acao)
    if chave not in memo:
        memo[chave] = _calcular_lojas(user, area, acao)
    return memo[chave]


PARTES_DO_GRUPO = ('horarios', 'pessoas')


def partes_editaveis(user, modelo):
    """O que ``user`` pode mexer no grupo ``modelo`` (11/12/2026).

    ``set(PARTES_DO_GRUPO) | {'tudo'}`` para quem edita os grupos da loja (coordenador, DP, SUPERADMIN, liberação);
    para o gerente da loja, só o que o grupo liberou (``gerente_horarios``/``gerente_pessoas``); senão, vazio.
    """
    editar = lojas_permitidas(user, 'grupos', 'editar')
    if editar == TODAS or (modelo.setor_id and modelo.setor_id in editar):
        return {'tudo', *PARTES_DO_GRUPO}
    if not modelo.pk or not modelo.setor_id or not e_gerente(user) or modelo.setor_id not in setores_do_gerente(user):
        return set()
    return ({'horarios'} if modelo.gerente_horarios else set()) | ({'pessoas'} if modelo.gerente_pessoas else set())


def pode(user, area, acao='ver', setor_id=None):
    """Tem alguma loja (ou a loja ``setor_id``) com ``acao`` na ``area``."""
    lojas = lojas_permitidas(user, area, acao)
    if lojas == TODAS:
        return True
    if setor_id is None:
        return bool(lojas)
    try:
        return int(setor_id) in lojas
    except (TypeError, ValueError):
        return False


def pode_ver_semana(user):
    return pode(user, 'semana', 'ver')


def pode_gerenciar(user):
    """Pode montar/editar a escala da semana de alguém."""
    return pode(user, 'semana', 'editar')


# ─── Quem cada gestor enxerga ────────────────────────────────────────────────

def setores_do_gerente(user):
    """IDs dos setores do gerente (principal + os do M2M)."""
    ids = set(user.sectors.values_list('id', flat=True))
    if getattr(user, 'sector_id', None):
        ids.add(user.sector_id)
    return ids


def colaboradores_geridos(user, setor_id=None, acao='editar'):
    """Colaboradores que ``user`` pode escalar, opcionalmente filtrados por setor.

    Sempre PADRÃO e ativos. Desde 10/12/2026 o gerente da loja (GG) e o gerente
    operacional (GO) também entram ("Inclusão dos GGs e GOs na escala para
    acompanhamento e controle geral"). O gestor global vê todos; o gerente de
    loja, só os que dividem setor com ele.
    """
    from users.models import User as U

    try:
        setor_id = int(setor_id) if setor_id not in (None, '') else None
    except (TypeError, ValueError):
        setor_id = None

    qs = U.objects.filter(hierarchy='PADRAO', is_active=True)

    setores = lojas_permitidas(user, 'semana', acao)
    if setores == TODAS:
        if setor_id:
            qs = qs.filter(Q(sector_id=setor_id) | Q(sectors__id=setor_id))
    else:
        if not setores:
            return U.objects.none()
        alvo = {setor_id} if (setor_id and setor_id in setores) else setores
        qs = qs.filter(Q(sector_id__in=alvo) | Q(sectors__id__in=alvo))

    return qs.select_related('sector').distinct().order_by('first_name', 'last_name')


def pessoas_das_lojas(lojas):
    """Quem entra na escala das ``lojas`` (``TODAS`` ou conjunto de ids): PADRÃO e ativos (GG e GO inclusive)."""
    from users.models import User as U
    qs = U.objects.filter(hierarchy='PADRAO', is_active=True)
    if lojas != TODAS:
        if not lojas:
            return U.objects.none()
        qs = qs.filter(sector_id__in=lojas)
    return qs.select_related('sector').order_by('first_name', 'last_name')


def setores_para_filtro(user, acao='ver'):
    """Lojas que aparecem no filtro da escala da semana: as que ``user`` pode ver (ou editar)."""
    from users.models import Sector
    lojas = lojas_permitidas(user, 'semana', acao)
    if lojas == TODAS:
        return Sector.objects.order_by('name')
    return Sector.objects.filter(id__in=lojas).order_by('name')


# ─── Semanas ─────────────────────────────────────────────────────────────────

def monday_of(d):
    """A segunda-feira da semana que contém ``d``."""
    return d - timedelta(days=d.weekday())


def semanas_do_mes(ano, mes):
    """As semanas (segunda a domingo) que tocam o mês, numeradas 1..N.

    A primeira pode começar no fim do mês anterior — é a "semana 1" que contém
    o dia 1º. A tela mostra o intervalo de datas, então não há ambiguidade.
    """
    primeiro = date(ano, mes, 1)
    ultimo = date(ano, mes, calendar.monthrange(ano, mes)[1])
    seg = monday_of(primeiro)
    semanas, numero = [], 0
    while seg <= ultimo:
        numero += 1
        semanas.append({'inicio': seg, 'fim': seg + timedelta(days=6), 'numero': numero})
        seg += timedelta(days=7)
    return semanas


def mes_de_referencia(semana_inicio):
    """O mês 'dono' da semana: o da quinta-feira (convenção ISO).

    Assim uma semana que começa dia 30 mas cai quase toda no mês seguinte é
    listada no mês certo pelo seletor.
    """
    quinta = semana_inicio + timedelta(days=3)
    return quinta.year, quinta.month


# ─── Pessoas sem cadastro no portal (só o nome) ─────────────────────────────

def setores_alvo(user, setor_id=None, acao='editar'):
    """IDs dos setores cujas pessoas sem cadastro ``user`` enxerga; None = todos (acesso à rede, sem filtro)."""
    try:
        setor_id = int(setor_id) if setor_id not in (None, '') else None
    except (TypeError, ValueError):
        setor_id = None
    setores = lojas_permitidas(user, 'semana', acao)
    if setores == TODAS:
        return {setor_id} if setor_id else None
    return {setor_id} if (setor_id and setor_id in setores) else setores


def usuarios_para_atrelar(user, setor_id):
    """Usuários do portal a que uma pessoa sem cadastro do setor ``setor_id`` pode ser atrelada (03/12/2026).

    Pedido: "Quando o usuário não tiver cadastro, devo poder atrelar ele a qualquer usuário do portal
    (usuário PADRÃO, somente do setor dele)". Os mesmos que ``user`` escala (PADRÃO, ativos, fora do
    GERENTES), só os do setor da pessoa (principal ou adicional).
    """
    from users.models import User as U
    if not setor_id:
        return U.objects.none()
    alvo = setores_alvo(user, setor_id)
    if alvo is not None and setor_id not in alvo:
        return U.objects.none()
    # GG e GO entram na escala desde 10/12/2026, mas a pessoa sem cadastro é alguém novo: não vira o gerente.
    return (colaboradores_geridos(user, setor_id=setor_id).filter(Q(sector_id=setor_id) | Q(sectors__id=setor_id))
            .exclude(communication_groups__name__iexact=GERENTES_GROUP))


def atrelar_avulsa(avulsa, usuario, autor=None):
    """Passa a pessoa sem cadastro para o cadastro de ``usuario``: todas as semanas dela (mesmo nome e setor).

    Semana em que o usuário ainda não tinha escala: a escala vira dele. Semana em que já tinha: os dias que
    ele não tinha preenchidos vêm da pessoa sem cadastro (o que já estava no cadastro fica) e a linha sem
    cadastro some. Devolve quantas semanas passaram.
    """
    from django.db import transaction

    from .models import Escala, EscalaDia
    with transaction.atomic():
        semanas = list(Escala.objects.select_for_update().filter(
            colaborador__isnull=True, setor_id=avulsa.setor_id, nome_avulso__iexact=avulsa.nome_avulso)
            .order_by('semana_inicio', 'id'))
        passaram = 0
        for e in semanas:
            destino = Escala.objects.filter(colaborador=usuario, semana_inicio=e.semana_inicio).first()
            if destino is None:
                e.colaborador = usuario
                e.nome_avulso = ''
                e.setor = None
                e.atualizado_por = autor
                e.save(update_fields=['colaborador', 'nome_avulso', 'setor', 'atualizado_por', 'atualizado_em'])
                passaram += 1
                continue
            ja = {d.data: d for d in destino.dias.all()}
            for dia in e.dias.all():
                if not dia.preenchido:
                    continue
                atual = ja.get(dia.data)
                if atual is not None and atual.preenchido:
                    continue
                if atual is not None:
                    atual.delete()
                EscalaDia.objects.filter(pk=dia.pk).update(escala=destino)
            destino.atualizado_por = autor
            destino.save(update_fields=['atualizado_por', 'atualizado_em'])
            e.delete()
            passaram += 1
    return passaram


def avulsas_da_semana(user, semana_inicio, setor_id=None, acao='editar'):
    """Escalas de pessoas sem cadastro (só o nome) que ``user`` enxerga na semana."""
    from .models import Escala
    qs = Escala.objects.filter(colaborador__isnull=True, semana_inicio=semana_inicio)
    alvo = setores_alvo(user, setor_id, acao=acao)
    if alvo is not None:
        qs = qs.filter(setor_id__in=alvo)
    return qs.select_related('setor').order_by('nome_avulso', 'id')
