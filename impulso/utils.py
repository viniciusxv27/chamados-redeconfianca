"""Permissões, descoberta de usuários e cálculo de faixas do módulo IMPULSO."""
import re
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.shortcuts import redirect

from .models import GRUPO_ADM_LOJAS, GRUPO_GESTOR, GRUPOS_ADM, Faixa

User = get_user_model()


# ---------------------------------------------------------------------------
# Papéis / permissões
# ---------------------------------------------------------------------------
def _q_grupo(campo, nomes):
    """Filtro pelo nome do grupo, aceitando vários nomes.

    Ignora maiúsculas e espaços nas pontas: em /users/manage/groups/ o grupo
    foi cadastrado como "ADM's LOJAS " (com espaço no fim), ninguém vê a
    diferença, e um `iexact` deixaria os seis ADMs fora do módulo.
    """
    q = Q()
    for nome in ((nomes,) if isinstance(nomes, str) else nomes):
        q |= Q(**{f'{campo}__iregex': r'^\s*' + re.escape(nome.strip()) + r'\s*$'})
    return q


def _in_group(user, group_name):
    """Membro de um CommunicationGroup (gerenciado em /users/manage/groups/).

    `group_name` pode ser um nome ou uma tupla de nomes (basta estar em um).
    """
    return user.communication_groups.filter(_q_grupo('name', group_name)).exists()


def is_impulso_manager(user):
    """Gestor do Impulso: superuser ou membro de GESTORES (IMPULSO)."""
    if not (user and user.is_authenticated):
        return False
    if user.is_superuser:
        return True
    # O Kanban já sabe a resposta e a deixa no usuário enquanto monta os cards:
    # sem isso eram duas consultas por card (pode_excluir e pode_gerenciar).
    ja_sabido = getattr(user, '_impulso_gestor_neste_kanban', None)
    if ja_sabido is not None:
        return ja_sabido
    from users.module_access import user_has_module
    return _in_group(user, GRUPO_GESTOR) or user_has_module(user, 'impulso.gestor')


def e_superadmin(user):
    """Topo do portal: superuser ou hierarquia SUPERADMIN.

    É quem aprova a conclusão de projeto foco. Fica aqui, e não solto na view,
    porque o modelo (`ProjetoFoco.pode_decidir`) responde a mesma pergunta — e
    duas verdades sobre quem decide é como aparece o botão que dá erro.
    """
    return bool(user and user.is_authenticated
                and (user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'))


def _sem_acento(texto):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFKD', texto or '') if not unicodedata.combining(c)).strip().lower()


SETOR_INTELIGENCIA = 'inteligencia'
_CHAVE_SETOR_INTELIGENCIA = 'impulso:setor_inteligencia_id'


def setor_inteligencia_id():
    """Id do setor "Inteligência" (sem olhar acento nem maiúsculas), guardado no cache por 1 h."""
    from django.core.cache import cache
    sid = cache.get(_CHAVE_SETOR_INTELIGENCIA)
    if sid is None:
        from users.models import Sector
        sid = next((i for i, nome in Sector.objects.values_list('id', 'name')
                    if _sem_acento(nome) == SETOR_INTELIGENCIA), 0)
        cache.set(_CHAVE_SETOR_INTELIGENCIA, sid, 3600)
    return sid or None


def ve_projetos_inteligencia(user):
    """Quem usa o quadro "Projetos da Inteligência" do Kanban: o setor Inteligência e o SUPERADMIN.

    O setor é o principal (`user.sector`), como no resto do portal: o M2M
    `sectors` do escritório costuma ter muitos setores e abriria o quadro para
    quem não é do time. Quem não tem setor nem é SUPERADMIN sai sem ir ao banco.
    """
    if not (user and user.is_authenticated):
        return False
    if e_superadmin(user):
        return True
    sector_id = getattr(user, 'sector_id', None)
    return bool(sector_id) and sector_id == setor_inteligencia_id()


def is_impulso_member(user):
    """Pode acessar o módulo: SUPERADMIN, ESCRITÓRIO (ADM), gestor do Impulso ou quem tem o módulo liberado.

    SUPERADMIN aqui é o do portal — `is_superuser` **ou** a hierarquia. Só o
    flag do Django deixava de fora quem administra o portal sem ser superuser,
    e era isso que impedia o SUPERADMIN de avaliar a atividade de alguém.
    """
    if not (user and user.is_authenticated):
        return False
    if e_superadmin(user):
        return True
    from users.module_access import user_has_module
    return (_in_group(user, GRUPOS_ADM) or _in_group(user, GRUPO_GESTOR)
            or user_has_module(user, 'impulso'))


def get_superadmins():
    """Os SUPERADMIN ativos, para avisar quem tem uma conclusão esperando."""
    return (User.objects.filter(is_active=True)
            .filter(Q(is_superuser=True) | Q(hierarchy='SUPERADMIN'))
            .distinct().order_by('first_name', 'last_name'))


def get_colaboradores():
    """Usuários ativos do ESCRITÓRIO (ADM) — alvos de metas/feedbacks."""
    return (User.objects.filter(is_active=True)
            .filter(_q_grupo('communication_groups__name', GRUPOS_ADM))
            .distinct().order_by('first_name', 'last_name'))


def get_participantes_impulso():
    """Todos que entram no Impulso (a mesma regra de `is_impulso_member`), em consulta.

    ESCRITÓRIO (ADM), gestores do Impulso, SUPERADMIN e quem
    recebeu o módulo individualmente.
    """
    return (User.objects.filter(is_active=True)
            .filter(_q_grupo('communication_groups__name', GRUPOS_ADM)
                    | _q_grupo('communication_groups__name', GRUPO_GESTOR)
                    | Q(is_superuser=True) | Q(hierarchy='SUPERADMIN')
                    | Q(module_accesses__module_key='impulso'))
            .distinct().order_by('first_name', 'last_name'))


def get_gestores():
    return (User.objects.filter(is_active=True)
            .filter(_q_grupo('communication_groups__name', GRUPO_GESTOR))
            .distinct().order_by('first_name', 'last_name'))


def get_gestores_para_quem_cria(user):
    """Gestores que quem cria a meta pode pôr como "Gestor responsável".

    Os do grupo GESTORES (IMPULSO) e, sendo ele gestor do Impulso, ele mesmo —
    também quando é gestor pelo módulo de acesso ou superuser e não está no
    grupo. Sem isso a pessoa não se achava na lista e a meta ia para o primeiro
    gestor dela. Pedido (08/12/2026): "Quando um gestor qualquer estiver
    criando uma meta ele deve poder colocar ele mesmo como gestor".
    """
    gestores = get_gestores()
    if not is_impulso_manager(user):
        return gestores
    return (User.objects.filter(Q(id__in=gestores.values('id')) | Q(id=user.id))
            .order_by('first_name', 'last_name'))


def get_adms_lojas():
    """Usuários ativos de ADM's LOJAS, enquanto o grupo participa do Impulso (desde 23/12/2026, não: lista vazia).

    Para eles, qualquer pessoa do Impulso cria atividade e escolhe, entre todos
    os gestores, quem aprova e avalia — as lojas não têm gestor do Impulso
    próprio, e a demanda vem do escritório inteiro.
    """
    if GRUPO_ADM_LOJAS not in GRUPOS_ADM:
        return User.objects.none()
    return (User.objects.filter(is_active=True)
            .filter(_q_grupo('communication_groups__name', GRUPO_ADM_LOJAS))
            .distinct().order_by('first_name', 'last_name'))


def setores_do_usuario(user):
    """Todos os setores da pessoa: o principal e os vinculados.

    O cadastro tem os dois campos — ``sector`` (principal, por compatibilidade)
    e ``sectors`` (os vinculados). Olhar só o principal fazia um gestor de três
    lojas responder por uma; quem está atrelado a um setor responde por ele.
    """
    if not (user and getattr(user, 'is_authenticated', False)):
        return set()

    ids = set()
    principal = getattr(user, 'sector_id', None)
    if principal:
        ids.add(principal)
    try:
        ids.update(user.sectors.values_list('id', flat=True))
    except Exception:
        pass
    return ids


def get_gestores_do_setor(user):
    """Gestores do Impulso que dividem ALGUM setor com o usuário.

    É a regra de quem pode receber a solicitação de meta de um colaborador.
    Basta um setor em comum — de qualquer um dos lados, principal ou vinculado.
    Usuário sem setor nenhum, ou setor sem gestor cadastrado, devolve vazio: a
    tela explica o que fazer em vez de oferecer um gestor de outra área.
    """
    ids = setores_do_usuario(user)
    if not ids:
        return User.objects.none()
    return (get_gestores()
            .filter(Q(sector_id__in=ids) | Q(sectors__id__in=ids))
            .exclude(id=user.id)
            .distinct())


def gestor_responsavel(colaborador, exceto=None):
    """O gestor do Impulso que responde pelo colaborador, ou None.

    A mesma régua de `get_gestores_do_setor` (um setor em comum), com
    preferência pelo gestor do SETOR PRINCIPAL do colaborador; havendo mais de
    um, o primeiro em ordem alfabética. `exceto` tira quem está criando — ele
    não vira o gestor de si mesmo por acaso.
    """
    if colaborador is None:
        return None
    gestores = get_gestores_do_setor(colaborador)
    if exceto is not None:
        gestores = gestores.exclude(id=exceto.id)
    gestores = list(gestores)
    principal = getattr(colaborador, 'sector_id', None)
    for g in gestores:
        if principal and g.sector_id == principal:
            return g
    return gestores[0] if gestores else None


def get_colaboradores_do_gestor(gestor):
    """Colaboradores que o gestor atende: os de qualquer setor atrelado a ele.

    Superadmin e gestor sem setor nenhum atendem todo mundo — tirar o acesso de
    quem não tem setor preenchido quebraria o módulo para o administrador.
    """
    base = get_colaboradores()
    if not (gestor and getattr(gestor, 'is_authenticated', False)):
        return base.none()
    if gestor.is_superuser:
        return base

    ids = setores_do_usuario(gestor)
    if not ids:
        return base
    return base.filter(Q(sector_id__in=ids) | Q(sectors__id__in=ids)).distinct()


def ideias_do_impulso():
    """As ideias avaliadas no Impulso. As dos ADMs das lojas são da Missão Guardião (rotina_adm/guardiao_ideias.py)."""
    from rotina_adm.guardiao_ideias import fora_do_impulso

    from .models import Ideia
    return fora_do_impulso(Ideia.objects.all())


def guardiao_usa_o_inovar_de_la(view_func):
    """O Guardião que não é do Impulso cai na aba Inovar da Missão Guardião (avisos, app e atalhos antigos)."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if request.user.is_authenticated and not is_impulso_member(request.user):
            from rotina_adm.permissoes import papel
            if papel(request.user):
                ideia_id = kwargs.get('ideia_id')
                return (redirect('rotina_adm:guardiao_ideia_editar', pk=ideia_id) if ideia_id
                        else redirect('rotina_adm:guardiao_inovar'))
        return view_func(request, *args, **kwargs)
    return _wrapped


def impulso_member_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not is_impulso_member(request.user):
            messages.error(request, 'Você não tem acesso ao módulo Impulso.')
            return redirect('home')
        return view_func(request, *args, **kwargs)
    return _wrapped


def impulso_member_or_superadmin_required(view_func):
    """Quem é do módulo — e o SUPERADMIN, mesmo sem acesso ao Impulso.

    A conclusão de projeto foco é decidida por ele, e o aviso que ele recebe
    aponta para a tela do projeto: dos dez SUPERADMIN, só três são superuser e
    entrariam no módulo. Sem isto, sete deles receberiam "aprove isto" e
    bateriam num "você não tem acesso". Não muda o menu de ninguém — o módulo
    continua aparecendo só para quem é do Impulso.
    """
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not (is_impulso_member(request.user) or e_superadmin(request.user)):
            messages.error(request, 'Você não tem acesso ao módulo Impulso.')
            return redirect('home')
        return view_func(request, *args, **kwargs)
    return _wrapped


def pode_gerir_ciclos(user):
    """Quem abre, fecha e reabre ciclo e mês do Impulso.

    O gestor do Impulso **ou** o SUPERADMIN do portal. Sem a segunda metade,
    quem administra o portal mas não está no grupo GESTORES (IMPULSO) não
    conseguia encerrar o mês — o botão nem aparecia na tela do ciclo, e o POST
    direto era recusado. É a mesma régua já usada para avaliar a meta.
    """
    return is_impulso_manager(user) or e_superadmin(user)


def impulso_ciclos_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not pode_gerir_ciclos(request.user):
            messages.error(request, 'Ação disponível para gestores do Impulso e SUPERADMIN.')
            return redirect('impulso:dashboard')
        return view_func(request, *args, **kwargs)
    return _wrapped


def impulso_manager_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not is_impulso_manager(request.user):
            messages.error(request, 'Ação disponível apenas para gestores do Impulso.')
            return redirect('impulso:dashboard')
        return view_func(request, *args, **kwargs)
    return _wrapped


# ---------------------------------------------------------------------------
# ACOMPANHAMENTO — faixas / medalhas
# ---------------------------------------------------------------------------
# Regra: Impulso = 100% | Ouro >= 90% | Prata > 70% até 89,99% | Bronze = 0% a 70%.
FAIXA_IMPULSO = Faixa.IMPULSO
FAIXA_OURO = Faixa.OURO
FAIXA_PRATA = Faixa.PRATA
FAIXA_BRONZE = Faixa.BRONZE

# Confianças (C$) creditadas por mês premiado, pagas ao encerrar o ciclo.
CONFIANCAS_POR_MES = 100
FAIXAS_PREMIADAS = (FAIXA_IMPULSO, FAIXA_OURO)

FAIXAS = [
    {'nome': FAIXA_IMPULSO, 'label': 'Impulso', 'regra': '100%', 'cor': '#2563EB',
     'bg': 'bg-blue-100', 'text': 'text-blue-800', 'ring': 'ring-blue-300',
     'grad': 'from-blue-500 to-indigo-600', 'icon': 'fas fa-bolt', 'premiada': True},
    {'nome': FAIXA_OURO, 'label': 'Ouro', 'regra': 'A partir de 90%', 'cor': '#D4AF37',
     'bg': 'bg-amber-100', 'text': 'text-amber-800', 'ring': 'ring-amber-300',
     'grad': 'from-amber-400 to-yellow-500', 'icon': 'fas fa-trophy', 'premiada': True},
    {'nome': FAIXA_PRATA, 'label': 'Prata', 'regra': 'Acima de 70% até 89,99%', 'cor': '#94A3B8',
     'bg': 'bg-slate-200', 'text': 'text-slate-700', 'ring': 'ring-slate-300',
     'grad': 'from-slate-300 to-slate-500', 'icon': 'fas fa-medal', 'premiada': False},
    {'nome': FAIXA_BRONZE, 'label': 'Bronze', 'regra': 'De 0% a 70%', 'cor': '#B45309',
     'bg': 'bg-orange-100', 'text': 'text-orange-800', 'ring': 'ring-orange-300',
     'grad': 'from-orange-400 to-amber-700', 'icon': 'fas fa-award', 'premiada': False},
]


def faixa_info(nome):
    for f in FAIXAS:
        if f['nome'] == nome:
            return f
    return FAIXAS[-1]  # Bronze


def faixa_por_score(score):
    """Score 0-100 -> faixa. Impulso exige os 100 pontos."""
    try:
        s = float(score or 0)
    except (TypeError, ValueError):
        s = 0.0
    if s >= 100:
        return FAIXA_IMPULSO
    if s >= 90:                      # 90% em diante é Ouro; Prata vai até 89,99%
        return FAIXA_OURO
    if s > 70:
        return FAIXA_PRATA
    return FAIXA_BRONZE


def calcular_faixa(colaborador, inicio=None, fim=None):
    """Atalho: pontuação do colaborador no período (padrão = mês corrente)."""
    from .scoring import calcular_pontuacao
    return calcular_pontuacao(colaborador, inicio=inicio, fim=fim)
