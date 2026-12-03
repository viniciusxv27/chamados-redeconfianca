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


def pode_gerenciar(user):
    """Pode montar/editar escala de alguém (gerente de loja ou gestor global)."""
    return e_gestor_global(user) or e_gerente(user)


# ─── Quem cada gestor enxerga ────────────────────────────────────────────────

def setores_do_gerente(user):
    """IDs dos setores do gerente (principal + os do M2M)."""
    ids = set(user.sectors.values_list('id', flat=True))
    if getattr(user, 'sector_id', None):
        ids.add(user.sector_id)
    return ids


def colaboradores_geridos(user, setor_id=None):
    """Colaboradores que ``user`` pode escalar, opcionalmente filtrados por setor.

    Sempre PADRÃO, ativos e fora do grupo GERENTES — ninguém monta a escala de
    outro gerente. O gestor global vê todos; o gerente de loja, só os que
    dividem setor com ele.
    """
    from users.models import User as U

    try:
        setor_id = int(setor_id) if setor_id not in (None, '') else None
    except (TypeError, ValueError):
        setor_id = None

    qs = (U.objects.filter(hierarchy='PADRAO', is_active=True)
          .exclude(communication_groups__name__iexact=GERENTES_GROUP))

    if e_gestor_global(user):
        if setor_id:
            qs = qs.filter(Q(sector_id=setor_id) | Q(sectors__id=setor_id))
    else:
        setores = setores_do_gerente(user)
        if not setores:
            return U.objects.none()
        alvo = {setor_id} if (setor_id and setor_id in setores) else setores
        qs = qs.filter(Q(sector_id__in=alvo) | Q(sectors__id__in=alvo))

    return qs.select_related('sector').distinct().order_by('first_name', 'last_name')


def setores_para_filtro(user):
    """Setores que aparecem no filtro: todos para o global, os dele para o gerente."""
    from users.models import Sector
    if e_gestor_global(user):
        return Sector.objects.order_by('name')
    return Sector.objects.filter(id__in=setores_do_gerente(user)).order_by('name')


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

def setores_alvo(user, setor_id=None):
    """IDs dos setores cujas pessoas sem cadastro ``user`` enxerga; None = todos (gestor global sem filtro)."""
    try:
        setor_id = int(setor_id) if setor_id not in (None, '') else None
    except (TypeError, ValueError):
        setor_id = None
    if e_gestor_global(user):
        return {setor_id} if setor_id else None
    setores = setores_do_gerente(user)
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
    return colaboradores_geridos(user, setor_id=setor_id).filter(Q(sector_id=setor_id) | Q(sectors__id=setor_id))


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


def avulsas_da_semana(user, semana_inicio, setor_id=None):
    """Escalas de pessoas sem cadastro (só o nome) que ``user`` enxerga na semana."""
    from .models import Escala
    qs = Escala.objects.filter(colaborador__isnull=True, semana_inicio=semana_inicio)
    alvo = setores_alvo(user, setor_id)
    if alvo is not None:
        qs = qs.filter(setor_id__in=alvo)
    return qs.select_related('setor').order_by('nome_avulso', 'id')
