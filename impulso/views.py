"""Views do módulo IMPULSO.

Blocos: dashboard, CONFIAR (metas/kanban/feedback), CONECTAR (conteúdos/projeto foco),
INOVAR (ideias) e ACOMPANHAMENTO (faixas).
"""
import json
import logging
from datetime import date, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.models import NotificationMixin

from . import ai
from . import filtros as filtros_impulso
from .ai import generate_feedback_summary
from . import ciclos as ciclos_service
from .regras_por_usuario import vincula_ao_gestor_do_colaborador
from .models import (
    FAIXAS_DA_NOTA,
    AcessoAutoriaIdeia,
    IdeiaAnexo,
    Ciclo, CicloMes, ConclusaoConteudo, ConteudoConectar, EntregaConteudo,
    ExcecaoAssiduidade, Ideia, entregas_disponiveis,
    ImpulsoFeedback,
    Meta, MetaAnexo, MetaComentario, MetaItem, MetaVisualizacao, PontuacaoMensal,
    ProjetoAnexo, ProjetoFoco, RascunhoDecisaoIdeia, TarefaProjeto,
)
from .scoring import (calcular_pontuacao, filtros_de_tarefa_do_mes, linhas_detalhadas, periodo_do_mes,
                      ordenar_ranking)
from .views_projetos_intel import ESTAGIOS as ESTAGIOS_INTEL, projetos_do_quadro
from .utils import (
    FAIXAS, calcular_faixa, e_superadmin, faixa_info, get_adms_lojas, get_colaboradores,
    guardiao_usa_o_inovar_de_la, ideias_do_impulso,
    impulso_ciclos_required, pode_gerir_ciclos,
    get_gestores, get_gestores_para_quem_cria, get_superadmins,
    get_colaboradores_do_gestor, get_gestores_do_setor, gestor_responsavel,
    is_impulso_manager, impulso_manager_required, impulso_member_required,
    impulso_member_or_superadmin_required,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _int_or_none(value, lo=None, hi=None):
    try:
        v = int(value)
    except (TypeError, ValueError):
        return None
    if lo is not None and v < lo:
        return None
    if hi is not None and v > hi:
        return None
    return v


# Tamanho das colunas de link do Impulso (migração 0026). Antes eram 200 e um link de
# campanha (utm_, _hsenc…) derrubava a tela com erro 500 ao gravar.
LIMITE_DO_LINK = 2000

logger = logging.getLogger(__name__)


def _notify(users, title, message, url):
    try:
        NotificationMixin.create_notifications_for_users(
            users=list(users), title=title, message=message,
            notification_type='SYSTEM', related_url=url,
        )
    except Exception:
        pass


def _metas_do_usuario(user, so_aprovadas=True):
    """Metas que o usuário pode ver no Kanban.

    Por padrão traz só as aprovadas: solicitação pendente ou recusada não é
    tarefa, é pedido — vive na tela de solicitações.
    """
    if user.is_superuser:
        qs = Meta.objects.all()
    elif is_impulso_manager(user):
        # O gestor responde por TODOS os setores atrelados a ele — principal e
        # secundários. Antes ele só via meta em que era o gestor do registro:
        # gente do setor secundário aparecia no seletor e sumia ao ser
        # escolhida, porque a meta dela tinha outro gestor.
        equipe = list(get_colaboradores_do_gestor(user).values_list('id', flat=True))
        qs = Meta.objects.filter(Q(gestor=user) | Q(colaborador=user)
                                 | Q(participantes=user)
                                 | Q(colaborador_id__in=equipe)).distinct()
    else:
        # Meta compartilhada aparece no Kanban de quem participa dela também.
        qs = Meta.objects.filter(Q(colaborador=user) | Q(participantes=user)).distinct()
    return qs.filter(aprovacao=Meta.Aprovacao.APROVADA) if so_aprovadas else qs


def _pode_ver_meta(user, meta):
    # SUPERADMIN do portal (por hierarquia, nem sempre `is_superuser`) enxerga
    # qualquer meta: é ele quem avalia e aprova no lugar do gestor ausente.
    return (e_superadmin(user) or meta.gestor_id == user.id
            # Quem acompanha o "A fazer Vinicius" (User 47) abre tudo o que ele criou.
            or (user.id in IDS_A_FAZER_VINICIUS_MARCADO and meta.created_by_id == ID_VINICIUS)
            or meta.colaborador_id == user.id
            or meta.solicitada_por_id == user.id
            # Gestor abre a meta de quem está em qualquer setor dele — senão a
            # meta aparece no Kanban e dá "sem permissão" ao clicar.
            or (is_impulso_manager(user)
                and get_colaboradores_do_gestor(user)
                .filter(id=meta.colaborador_id).exists())
            # Participante também é responsável pela meta: precisa abrir,
            # comentar e marcar os itens do to-do.
            or meta.participantes.filter(id=user.id).exists()
            # Quem foi chamado para tocar junto abre a meta para decidir: sem
            # isto o convite levava a uma tela que a pessoa não podia ver.
            or meta.parcerias.filter(convidado_id=user.id, status='PENDENTE').exists())


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@impulso_member_required
def dashboard(request):
    user = request.user
    gestor = is_impulso_manager(user)
    hoje = timezone.localdate()

    metas = _metas_do_usuario(user)
    minhas_metas = Meta.objects.filter(colaborador=user)

    proximas = (minhas_metas.exclude(status=Meta.Status.CONCLUIDA)
                .order_by('prazo')[:5])
    atrasadas = [m for m in minhas_metas.exclude(status=Meta.Status.CONCLUIDA)
                 if m.is_overdue]

    dados_faixa = calcular_pontuacao(user)

    context = {
        'is_gestor': gestor,
        'total_metas': metas.count(),
        'metas_pendentes': metas.exclude(status=Meta.Status.CONCLUIDA).count(),
        'metas_concluidas': metas.filter(status=Meta.Status.CONCLUIDA).count(),
        'proximas_atividades': proximas,
        'atrasadas': atrasadas,
        'minha_faixa': dados_faixa,
        'minhas_linhas': linhas_detalhadas(dados_faixa),
        'ciclo_ativo': Ciclo.objects.filter(status=Ciclo.Status.ABERTO).first(),
        'faixa_info': faixa_info(dados_faixa['faixa']),
        'feedbacks_recebidos': ImpulsoFeedback.objects.filter(colaborador=user).count(),
        'minhas_ideias': Ideia.objects.filter(autor=user).count(),
        'minhas_tarefas_abertas': TarefaProjeto.objects.filter(
            responsavel=user).exclude(status=TarefaProjeto.Status.CONCLUIDA).count(),
        'active_tab': 'dashboard',
    }
    if gestor:
        context['metas_aguardando_avaliacao'] = Meta.objects.filter(
            gestor=user, status=Meta.Status.ENTREGUE).count()
        context['ideias_novas'] = ideias_do_impulso().filter(status=Ideia.Status.NOVA).count()
    return render(request, 'impulso/dashboard.html', context)


# ---------------------------------------------------------------------------
# CONFIAR — Metas / Kanban
# ---------------------------------------------------------------------------
def _por_prazo(metas, hoje=None):
    """Reparte as metas em faixas de vencimento, para a pessoa se organizar.

    Não é agenda: é o corte que responde "o que vence hoje, o que vence amanhã
    e o que já passou do prazo". As faixas vazias não aparecem na tela — uma
    coluna cheia de títulos sem nada embaixo atrapalha mais do que ajuda.
    """
    hoje = hoje or timezone.localdate()
    amanha = hoje + timedelta(days=1)
    fim_da_semana = hoje + timedelta(days=7)

    faixas = [
        {'chave': 'atrasadas', 'titulo': 'Atrasadas', 'icone': 'fa-triangle-exclamation',
         'cor': 'text-red-700', 'fundo': 'bg-red-50', 'borda': 'border-red-200',
         'teste': lambda p: p < hoje},
        {'chave': 'hoje', 'titulo': 'Vence hoje', 'icone': 'fa-bolt',
         'cor': 'text-orange-700', 'fundo': 'bg-orange-50', 'borda': 'border-orange-200',
         'teste': lambda p: p == hoje},
        {'chave': 'amanha', 'titulo': 'Vence amanhã', 'icone': 'fa-sun',
         'cor': 'text-amber-700', 'fundo': 'bg-amber-50', 'borda': 'border-amber-200',
         'teste': lambda p: p == amanha},
        {'chave': 'semana', 'titulo': 'Próximos 7 dias', 'icone': 'fa-calendar-week',
         'cor': 'text-blue-700', 'fundo': 'bg-blue-50', 'borda': 'border-blue-200',
         'teste': lambda p: amanha < p <= fim_da_semana},
        {'chave': 'depois', 'titulo': 'Mais para frente', 'icone': 'fa-calendar',
         'cor': 'text-gray-500', 'fundo': 'bg-gray-50', 'borda': 'border-gray-200',
         'teste': lambda p: p > fim_da_semana},
    ]

    grupos = []
    for faixa in faixas:
        do_grupo = sorted((m for m in metas if m.prazo and faixa['teste'](m.prazo)),
                          key=lambda m: (m.prazo, m.titulo))
        if not do_grupo:
            continue
        for m in do_grupo:
            m.dias_para_o_prazo = (m.prazo - hoje).days
        grupos.append(dict(faixa, metas=do_grupo, n=len(do_grupo)))

    sem_prazo = [m for m in metas if not m.prazo]
    if sem_prazo:
        grupos.append({'chave': 'sem_prazo', 'titulo': 'Sem prazo', 'icone': 'fa-circle-question',
                       'cor': 'text-gray-400', 'fundo': 'bg-gray-50', 'borda': 'border-gray-200',
                       'metas': sem_prazo, 'n': len(sem_prazo)})
    return grupos


# Filtros que o Kanban entende. Ficam listados aqui porque o "Voltar" da tela
# da meta reconstrói a URL a partir da sessão — só o que está nesta tupla é
# guardado, então filtro novo precisa ser acrescentado junto.
# O Voltar da meta precisa devolver o Kanban exatamente como estava — inclusive
# o filtro por nome e setor, senão a pessoa perde a busca a cada card aberto.
# A coluna à parte do SUPERADMIN: o "A Fazer" do que o Vinicius criou (User 41).
PARAM_A_FAZER_VINICIUS = 'a_fazer_vinicius'
ID_VINICIUS = 41
# Quem abre o Kanban com a caixa já marcada (17/11/2026: pedido para o User 47).
# Desmarcar manda `a_fazer_vinicius=0`, então a escolha dele vale até voltar a marcar.
IDS_A_FAZER_VINICIUS_MARCADO = frozenset({47})


def _ve_a_fazer_vinicius(user):
    """Quem tem a caixa "A fazer Vinicius": o SUPERADMIN e quem abre com ela marcada."""
    return e_superadmin(user) or user.id in IDS_A_FAZER_VINICIUS_MARCADO


def _a_fazer_vinicius_marcado(request):
    """A caixa está marcada? Sem o parâmetro na URL, vale o padrão da pessoa."""
    if not _ve_a_fazer_vinicius(request.user):
        return False
    valor = request.GET.get(PARAM_A_FAZER_VINICIUS)
    if valor is None:
        return request.user.id in IDS_A_FAZER_VINICIUS_MARCADO
    return valor == '1'

FILTROS_KANBAN = ('colaborador', 'criadas_por_mim', 'criado_por', PARAM_A_FAZER_VINICIUS, filtros_impulso.PARAM_NOME,
                  filtros_impulso.PARAM_SETOR, filtros_impulso.PARAM_MES)
CHAVE_FILTROS_KANBAN = 'impulso_kanban_filtros'


def _guardar_filtros_kanban(request):
    """Lembra como o Kanban estava, para o Voltar da meta devolver igual."""
    escolhidos = {c: request.GET[c] for c in FILTROS_KANBAN
                  if (request.GET.get(c) or '').strip()}
    # O Kanban abre no mês atual e "Todos os meses" chega como `mes=` vazio: o
    # vazio também é escolha. Sem guardá-lo, o Voltar reabriria no mês atual.
    mes = request.GET.get(filtros_impulso.PARAM_MES)
    if mes is not None:
        mes = mes.strip()
        escolhidos[filtros_impulso.PARAM_MES] = mes if filtros_impulso.periodo_do_mes(mes) else ''
    request.session[CHAVE_FILTROS_KANBAN] = escolhidos
    return escolhidos


def _url_kanban(request):
    """O Kanban com os filtros que a pessoa tinha escolhido.

    Guardar na sessão em vez de carregar a query na URL de cada card resolve
    também quem chegou na meta por notificação ou link direto: o Voltar leva de
    volta para a tela de onde a pessoa saiu, não para a lista sem filtro.
    """
    base = reverse('impulso:metas_kanban')
    guardados = request.session.get(CHAVE_FILTROS_KANBAN) or {}
    limpos = {c: str(v) for c, v in guardados.items()
              if c in FILTROS_KANBAN and (str(v).strip() or c == filtros_impulso.PARAM_MES)}
    return f'{base}?{urlencode(limpos)}' if limpos else base


# A coluna "Concluída" junta o mês inteiro (1.215 cards num mês de 28/10/2026):
# abre com estes e o resto vem por "Mostrar mais", sem recarregar a página.
CONCLUIDAS_POR_VEZ = 40


def _criado_por_do_kanban(request):
    """O id do filtro "Criado por" — None para quem não é SUPERADMIN."""
    if not e_superadmin(request.user):
        return None
    return _int_or_none(request.GET.get('criado_por'), lo=1)


def _criadores_de_metas(user):
    """Quem criou alguma meta que esta pessoa enxerga no Kanban (o seletor "Criado por")."""
    ids = _metas_do_usuario(user).exclude(created_by=None).values('created_by_id')
    return User.objects.filter(id__in=ids).order_by('first_name', 'last_name', 'email')


def _metas_do_kanban(request, base=None):
    """(queryset, filtros, colaborador_id): o recorte do Kanban, igual na tela e no "Mostrar mais".

    ``base``: de onde partir (padrão: as metas que a pessoa vê). O "A fazer Vinicius"
    passa a dele para receber os mesmos filtros da tela (24/11/2026).
    """
    user = request.user
    metas = (_metas_do_usuario(user) if base is None else base).select_related('colaborador', 'gestor')

    colaborador_id = _int_or_none(request.GET.get('colaborador'))
    if colaborador_id:
        metas = metas.filter(colaborador_id=colaborador_id)
    # "Criadas por mim": o que esta pessoa pôs no Kanban dos outros (e no próprio).
    if request.GET.get('criadas_por_mim') == '1':
        metas = metas.filter(created_by=user)
    # "Criado por": só o SUPERADMIN escolhe de quem. Para os demais o parâmetro
    # é ignorado — a lista de quem não é SUPERADMIN não muda por URL.
    criado_por_id = _criado_por_do_kanban(request)
    if criado_por_id:
        metas = metas.filter(created_by_id=criado_por_id)

    # Nome e setor valem para o responsável ou para o gestor da meta: quem
    # digita o nome de um gestor quer as metas que ele acompanha, não zero.
    # Sem mês na URL, o Kanban abre no mês atual; "Todos os meses" segue no seletor.
    f = filtros_impulso.ler(request, mes_padrao=filtros_impulso.mes_atual())
    metas = filtros_impulso.por(metas, f, ['colaborador', 'gestor'])
    # O mês corta pelo prazo: a pergunta do Kanban é "o que vence quando",
    # não "o que foi cadastrado quando". No mês corrente entra também o que está
    # em aberto com prazo depois do fim do mês: o seletor não oferece meses à
    # frente, e a meta criada hoje para a semana que vem sumia de todo Kanban (30/10/2026).
    if f['inicio'] and f['mes'] == filtros_impulso.mes_atual():
        metas = metas.filter(Q(prazo__gte=f['inicio'], prazo__lte=f['fim'])
                             | (Q(prazo__gt=f['fim']) & ~Q(status=Meta.Status.CONCLUIDA)))
    else:
        metas = filtros_impulso.por_mes(metas, f, 'prazo')
    return metas, f, colaborador_id


def _marcar_cards(metas, user, gestor):
    """O que cada card mostra e permite — resolvido aqui, porque o template não passa argumentos.

    Devolve a equipe do gestor (o modal de duplicar usa).
    """
    vistas = {v.meta_id: v.visto_em for v in
              MetaVisualizacao.objects.filter(user=user, meta__in=metas)}
    _preparar_cards(metas, user, vistas)
    # A equipe do gestor sai numa consulta só, não uma por card.
    equipe_ids = (set(get_colaboradores_do_gestor(user).values_list('id', flat=True))
                  if gestor else set())
    # Metas de outra pessoa em que esta participa (aceitou o convite ou foi
    # incluída): o card diz de quem é — no Kanban de quem não é gestor o nome do
    # dono nem aparecia, e a tarefa do colega parecia dela.
    em_parceria = set(Meta.participantes.through.objects
                      .filter(user_id=user.id, meta_id__in=[m.id for m in metas])
                      .values_list('meta_id', flat=True))
    user._impulso_gestor_neste_kanban = gestor
    try:
        _regras_dos_cards(metas, user, gestor, equipe_ids, em_parceria)
    finally:
        del user._impulso_gestor_neste_kanban
    return equipe_ids


def _regras_dos_cards(metas, user, gestor, equipe_ids, em_parceria):
    for m in metas:
        m.em_parceria = m.id in em_parceria and m.colaborador_id != user.id
        m.pode_apagar = m.pode_excluir(user, equipe_ids=equipe_ids)
        # Mesma régua da tela da meta: quem GERENCIA, duplica. O ponto focal
        # edita o texto da própria atividade, mas não põe cópia no Kanban dos outros.
        m.pode_duplicar = m.pode_gerenciar(user, equipe_ids=equipe_ids)
        # Sem a edição, quem responde pela atividade pede a cópia ao gestor. No
        # Kanban de quem não é gestor todo card já é dele (dono ou participante),
        # então isto não custa uma consulta por card.
        m.duplicar_por_pedido = (not m.pode_duplicar) and (not gestor or m.colaborador_id == user.id)
        m.tem_novidade = any(m.novidades.values())
        m.feitos, m.total_itens = m.progresso_itens


ORDEM_DA_PRIORIDADE = {Meta.Prioridade.CRITICA: 0, Meta.Prioridade.ALTA: 1, Meta.Prioridade.MEDIA: 2, Meta.Prioridade.BAIXA: 3}


def _por_entrega_e_prioridade(metas):
    """O que vence antes vem primeiro; no mesmo dia, o mais urgente."""
    return sorted(metas, key=lambda m: (m.prazo, ORDEM_DA_PRIORIDADE.get(m.prioridade, 2), m.id))


def _prioridade_do_post(request, padrao=Meta.Prioridade.MEDIA):
    valor = request.POST.get('prioridade') or ''
    return valor if valor in Meta.Prioridade.values else padrao


def _ordem_das_concluidas(metas):
    return metas.order_by('-prazo', '-id')


def _espelho_rotina_adm(request, f, colaborador_id):
    """Check-list da Rotina ADM marcado, como cartões só de leitura no Kanban (12/11/2026).

    A coluna é a de ``rotina_adm.espelho.COLUNA``: "Entregue (aguardando avaliação)"
    desde 23/11/2026 (antes ficavam em "Concluída", sem ninguém ter avaliado).

    Não é Meta: não pontua, não arrasta, não conta no total da coluna. Some com os
    filtros de quem criou (o check-list não tem criador). Ver rotina_adm/espelho.py.
    """
    if request.GET.get('criadas_por_mim') == '1' or _criado_por_do_kanban(request):
        return None
    try:
        from rotina_adm.espelho import cartoes_do_kanban
        with transaction.atomic():
            return cartoes_do_kanban(request.user, f, colaborador_id)
    except Exception:  # noqa: BLE001 — o Kanban não cai por causa do espelho
        logger.exception('Espelho da Rotina ADM no Kanban falhou')
        return None


@impulso_member_required
def metas_kanban(request):
    user = request.user
    gestor = is_impulso_manager(user)
    escolhidos = _guardar_filtros_kanban(request)
    qs, f, colaborador_id = _metas_do_kanban(request)

    # Concluída é contada inteira, mas só os primeiros cards vêm agora.
    abertas = _por_entrega_e_prioridade(qs.exclude(status=Meta.Status.CONCLUIDA).prefetch_related('itens'))
    concluidas_qs = _ordem_das_concluidas(qs.filter(status=Meta.Status.CONCLUIDA))
    total_concluidas = concluidas_qs.count()
    concluidas = list(concluidas_qs.prefetch_related('itens')[:CONCLUIDAS_POR_VEZ])
    metas = abertas + concluidas
    equipe_ids = _marcar_cards(metas, user, gestor)

    # Com "A fazer Vinicius" marcado entra o que ele criou e ainda não foi concluído,
    # SOMADO aos outros filtros da tela — colaborador, criado por, criadas por mim, nome,
    # setor e mês (24/11/2026: "deve somar aos outros filtros"; antes, de 05/11, ignorava
    # todos e trazia tudo dele de qualquer mês). O que está em A Fazer vai para a
    # coluna "A Fazer Vinicius"; o resto fica na coluna do SEU status (17/11/2026),
    # sempre com o card vermelho. Cada card aparece uma vez só; concluída segue o
    # recorte da "Concluída" (paginada) e fica vermelha se for dele.
    a_fazer_vinicius = _a_fazer_vinicius_marcado(request)
    dele = []
    if a_fazer_vinicius:
        ja_na_tela = {m.id: m for m in metas}
        # Quem abre com a caixa marcada (User 47) vê TODAS as do Vinicius, mesmo as
        # de colaborador fora da equipe dele (17/11/2026: "liberar todas").
        base = (Meta.objects.filter(aprovacao=Meta.Aprovacao.APROVADA) if user.id in IDS_A_FAZER_VINICIUS_MARCADO
                else _metas_do_usuario(user))
        base, _f, _c = _metas_do_kanban(request, base=base)
        dele = _por_entrega_e_prioridade(
            base.prefetch_related('itens')
            .filter(created_by_id=ID_VINICIUS).exclude(status=Meta.Status.CONCLUIDA))
        # Só os que o recorte da tela não trouxe passam pelo _marcar_cards de novo.
        novos = [m for m in dele if m.id not in ja_na_tela]
        if novos:
            _marcar_cards(novos, user, gestor)
        dele = [ja_na_tela.get(m.id, m) for m in dele]
        for m in metas:
            m.card_vinicius = m.created_by_id == ID_VINICIUS
        for m in dele:
            m.card_vinicius = True
    ids_dele = {m.id for m in dele}
    colunas = []
    for status in Meta.KANBAN_STATUSES:
        do_status = [m for m in metas if m.status == status.value and m.id not in ids_dele]
        dele_no_status = [m for m in dele if m.status == status.value]
        e_concluida = status == Meta.Status.CONCLUIDA
        if a_fazer_vinicius and status == Meta.Status.A_FAZER:
            colunas.append({'status': status.value, 'label': 'A Fazer Vinicius', 'metas': dele_no_status,
                            'total': len(dele_no_status), 'restantes': 0, 'grupos': _por_prazo(dele_no_status),
                            'destaque': True})
        elif dele_no_status:
            do_status = _por_entrega_e_prioridade(do_status + dele_no_status)
        colunas.append({
            'status': status.value,
            'label': status.label,
            'metas': do_status,
            'total': total_concluidas if e_concluida else len(do_status),
            'restantes': (total_concluidas - len(do_status)) if e_concluida else 0,
            # A coluna "A Fazer" ganha o corte por prazo: a pergunta de quem
            # abre o Kanban de manhã é "o que vence hoje?", e uma pilha única
            # não responde isso.
            'grupos': _por_prazo(do_status) if status == Meta.Status.A_FAZER else None,
        })

    # Contador do sino de solicitações: o gestor vê o que precisa decidir; o
    # colaborador vê o que ainda está esperando resposta.
    pendentes = Meta.objects.filter(aprovacao=Meta.Aprovacao.PENDENTE)
    if gestor:
        pendentes = pendentes if user.is_superuser else pendentes.filter(gestor=user)
    else:
        pendentes = pendentes.filter(solicitada_por=user)

    context = {
        'colunas': colunas,
        'convites': _convites_pendentes(user),
        'is_gestor': gestor,
        'colaboradores': get_colaboradores() if gestor else None,
        'colaborador_id': colaborador_id,
        # Para o duplicar: fora da área de quem duplica, a cópia vai para aprovação.
        'equipe_ids': equipe_ids,
        'solicitacoes_pendentes': pendentes.count(),
        'active_tab': 'confiar',
        # Trocar o colaborador no seletor não pode desfazer a busca nem o mês.
        'manter_no_colaborador': {c: v for c, v in escolhidos.items() if c != 'colaborador'},
        'criadas_por_mim': request.GET.get('criadas_por_mim') == '1',
        # Filtro "Criado por": só o SUPERADMIN vê o seletor (e só para ele vale).
        'filtra_criador': e_superadmin(user),
        'mostra_a_fazer_vinicius': _ve_a_fazer_vinicius(user),
        'a_fazer_vinicius': a_fazer_vinicius,
        'criadores': _criadores_de_metas(user) if e_superadmin(user) else None,
        'criado_por_id': _criado_por_do_kanban(request),
        'eu_superadmin': e_superadmin(request.user),
        'manter_no_criador': {c: v for c, v in escolhidos.items() if c != 'criado_por'},
        # O "Mostrar mais" pede as próximas com os mesmos filtros da tela.
        'query_kanban': request.GET.urlencode(),
        'concluidas_por_vez': CONCLUIDAS_POR_VEZ,
        # Quadro "Projetos da Inteligência": None (e nenhuma consulta) para quem não é do setor.
        'projetos_intel': projetos_do_quadro(user),
        'estagios_intel': ESTAGIOS_INTEL,
        # Check-list da Rotina ADM feito pela pessoa: cartões que não pontuam, em "aguardando avaliação".
        'espelho_rotina_adm': _espelho_rotina_adm(request, f, colaborador_id),
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/metas_kanban.html', context)


@impulso_member_required
def metas_kanban_concluidas(request):
    """As próximas concluídas do Kanban (o "Mostrar mais"), já em HTML de card."""
    from django.template.loader import render_to_string

    user = request.user
    gestor = is_impulso_manager(user)
    inicio = max(_int_or_none(request.GET.get('inicio')) or 0, 0)
    qs, _f, _c = _metas_do_kanban(request)
    concluidas_qs = _ordem_das_concluidas(qs.filter(status=Meta.Status.CONCLUIDA))
    total = concluidas_qs.count()
    metas = list(concluidas_qs.prefetch_related('itens')[inicio:inicio + CONCLUIDAS_POR_VEZ])
    _marcar_cards(metas, user, gestor)
    if _a_fazer_vinicius_marcado(request):
        for m in metas:
            m.card_vinicius = m.created_by_id == ID_VINICIUS
    # Um render só: por card, os processadores de contexto do portal rodariam de novo a cada um.
    html = render_to_string('impulso/_cards_concluidas.html',
                            {'metas': metas, 'col': {'status': Meta.Status.CONCLUIDA.value},
                             'eu_superadmin': e_superadmin(request.user)}, request=request)
    return JsonResponse({'ok': True, 'html': html, 'proximo': inicio + len(metas),
                         'restantes': max(total - inicio - len(metas), 0)})


def _preparar_cards(metas, user, vistas):
    """Novidades e "o que some junto" de todos os cards em quatro consultas.

    Antes cada card fazia as suas (visto por último, três contagens de novidade
    e mais três do aviso de exclusão): com o Kanban inteiro de quem vê todas as
    metas, eram milhares de idas ao banco e a tela levava minutos. A conta é a
    mesma de ``Meta.novidades_para`` e ``Meta.impacto_da_exclusao``.
    """
    from collections import Counter, defaultdict

    from django.db.models import Count

    from .models import MetaAnexo, MetaComentario

    ids = [m.id for m in metas]
    comentarios, anexos = defaultdict(list), defaultdict(list)
    for meta_id, autor_id, quando in (MetaComentario.objects.filter(meta_id__in=ids)
                                      .values_list('meta_id', 'autor_id', 'criado_em')):
        comentarios[meta_id].append((autor_id, quando))
    for meta_id, autor_id, quando in (MetaAnexo.objects.filter(meta_id__in=ids)
                                      .values_list('meta_id', 'enviado_por_id', 'enviado_em')):
        anexos[meta_id].append((autor_id, quando))
    ocorrencias = Counter(dict(Meta.objects.filter(recorrencia_de_id__in=ids).values('recorrencia_de_id')
                               .annotate(n=Count('id')).values_list('recorrencia_de_id', 'n')))

    def novos(registros, desde):
        return sum(1 for autor, quando in registros if autor != user.id and (not desde or quando > desde))

    for m in metas:
        desde = vistas.get(m.id)
        itens = m.itens.all()                         # prefetch: o to-do também dá o progresso
        m.novidades = {
            'comentarios': novos(comentarios[m.id], desde),
            'anexos': novos(anexos[m.id], desde),
            'itens': sum(1 for i in itens if i.concluido and i.concluido_por_id != user.id
                         and (not desde or (i.concluido_em and i.concluido_em > desde))),
            'entregue': bool(m.entregue_em and (not desde or m.entregue_em > desde)
                             and m.status == Meta.Status.ENTREGUE),
        }
        m._impacto_pronto = {'anexos': len(anexos[m.id]), 'comentarios': len(comentarios[m.id]),
                             'avaliada': m.is_avaliada, 'ocorrencias': ocorrencias[m.id]}


def _convites_pendentes(user):
    """Convites de parceria esperando a resposta desta pessoa.

    Ficam fora do filtro de mês e de nome do Kanban: são pedidos para ela
    responder, não tarefas do mês. Antes só chegavam pelo sino — e quem não
    clicou na notificação nunca soube que tinha sido chamado. Solicitação que
    o gestor recusou não vira tarefa de ninguém, então o convite dela some.
    """
    from .models import ParceriaMeta

    return list(ParceriaMeta.objects
                .filter(convidado=user, status=ParceriaMeta.Status.PENDENTE)
                .exclude(meta__aprovacao=Meta.Aprovacao.RECUSADA)
                .select_related('meta', 'meta__colaborador', 'convidado_por')
                .order_by('meta__prazo', '-criado_em'))


def _prazo_em_dia_util(prazo, apenas_dias_uteis):
    """(prazo ajustado, aviso ou None).

    Com "somente dias úteis", um prazo escolhido no sábado ou domingo anda para
    a segunda — a mesma regra das repetições, aplicada já na primeira. Avisar é
    obrigatório: a pessoa digitou uma data e vai ver outra.
    """
    if not (prazo and apenas_dias_uteis) or prazo.weekday() < 5:
        return prazo, None
    from .models import proximo_dia_util
    ajustado = proximo_dia_util(prazo)
    return ajustado, (f'O prazo {prazo:%d/%m/%Y} caía no fim de semana e passou para '
                      f'{ajustado:%d/%m/%Y} (somente dias úteis).')


def _gestores_da_area_por_colaborador(quem):
    """{id do colaborador: [{id, nome}]} — os gestores do Impulso de cada área, menos `quem`.

    A mesma régua de ``get_gestores_do_setor`` (algum setor em comum, principal
    ou vinculado), montada para todos de uma vez: uma consulta por colaborador
    deixaria a tela de criação lenta para quem enxerga a rede inteira.
    """
    from collections import defaultdict

    def setores(qs):
        mapa = defaultdict(set)
        for uid, sid in qs.values_list('id', 'sector_id'):
            if sid:
                mapa[uid].add(sid)
        for uid, sid in User.sectors.through.objects.filter(
                user_id__in=qs.values('id')).values_list('user_id', 'sector_id'):
            mapa[uid].add(sid)
        return mapa

    gestores_qs = get_gestores().exclude(id=quem.id)
    gestores = list(gestores_qs)
    setores_g = setores(gestores_qs)
    colaboradores = get_colaboradores()
    setores_c = setores(colaboradores)
    mapa = {}
    for cid in colaboradores.values_list('id', flat=True):
        meus = setores_c.get(cid)
        if not meus:
            continue
        mapa[str(cid)] = [{'id': g.id, 'nome': g.get_full_name() or g.email}
                          for g in gestores if g.id != cid and setores_g.get(g.id, set()) & meus]
    return mapa


def _gestor_responsavel_por_colaborador(quem):
    """{id do colaborador: {id, nome}} — o que `utils.gestor_responsavel` escolheria, para todos de uma vez.

    Só para quem está em CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR: a tela
    mostra (e trava) o gestor que o servidor vai gravar ao escolher o colaborador.
    """
    if not vincula_ao_gestor_do_colaborador(quem.id):
        return {}
    area = _gestores_da_area_por_colaborador(quem)
    setor_g = dict(get_gestores().values_list('id', 'sector_id'))
    mapa = {}
    for cid, setor in get_colaboradores().filter(id__in=[int(c) for c in area]).values_list('id', 'sector_id'):
        lista = area.get(str(cid)) or []
        if not lista:
            continue
        do_principal = [g for g in lista if setor and setor_g.get(g['id']) == setor]
        mapa[str(cid)] = (do_principal or lista)[0]
    return mapa


def _tarefa_da_agenda(user, tarefa_id):
    """Tarefa de uma ata de reunião (agenda) que `user` enxerga, ou None.

    Da tela da transcrição sai o "Enviar para o Impulso de <pessoa>": o
    formulário de meta abre preenchido com a tarefa e a meta guarda de onde veio.
    Só vale tarefa de transcrição que a pessoa pode ver.
    """
    try:
        tarefa_id = int(tarefa_id)
    except (TypeError, ValueError):
        return None
    from agenda.views import _visible_transcriptions_for_user   # tardio: evita import circular
    from core.models import TaskActivity
    return (TaskActivity.objects
            .filter(pk=tarefa_id,
                    source_transcription__in=_visible_transcriptions_for_user(user))
            .first())


def _tarefa_ja_no_impulso(request, pessoa, tarefa):
    """Se a tarefa já está no Impulso da pessoa (meta não recusada), leva até ela.

    A mesma regra do "Importar para o Impulso": a mesma pessoa não recebe a
    mesma tarefa duas vezes. Quem não pode abrir a meta volta para a reunião.
    """
    if pessoa is None or tarefa is None:
        return None
    from .importacao import importacoes_vivas
    existente = importacoes_vivas(pessoa, [tarefa.pk]).get(tarefa.pk)
    if existente is None:
        return None
    messages.info(request, f'Esta tarefa já está no Impulso de {pessoa.get_full_name() or pessoa.email}.')
    if _pode_ver_meta(request.user, existente):
        return redirect('impulso:meta_detail', meta_id=existente.id)
    origem = tarefa.source_transcription.first()
    return redirect(f'/agenda/transcricoes/{origem.pk}/' if origem else 'impulso:metas_kanban')


def _voltar_ao_form_da_meta(request):
    """Volta ao formulário depois de um erro sem perder a tarefa da agenda."""
    url = reverse('impulso:meta_create')
    tarefa = request.POST.get('tarefa')
    if tarefa and str(tarefa).isdigit():
        url += '?' + urlencode({'tarefa': tarefa, 'colaborador': request.POST.get('colaborador') or ''})
    return redirect(url)


def _contexto_do_form_da_meta(request, sou_gestor, sou_superadmin, sou_adm_loja, adms_lojas,
                               gestores_do_setor):
    """O que a tela "Nova meta" mostra: (contexto, None) — ou (None, redirect) quando a tarefa
    da agenda já está no Impulso da pessoa. Separado da view para o app (api_mobile) usar o mesmo.
    """
    # Para o gestor, a tela precisa saber quem é de outra área: essa demanda
    # não entra na fila direto, vai para aprovação de lá. Mandamos o mapa
    # pronto para o formulário avisar na hora da escolha, em vez de a pessoa
    # descobrir depois de salvar.
    fora_da_area = {}
    if sou_gestor:
        meus = set(get_colaboradores_do_gestor(request.user).values_list('id', flat=True))
        adms = set(adms_lojas.values_list('id', flat=True))
        for c in get_colaboradores().exclude(id__in=meus).select_related('sector'):
            if c.id in adms:
                # ADM de loja não vai para o gestor da área: quem aprova é o
                # "Gestor responsável" escolhido no próprio formulário.
                fora_da_area[str(c.id)] = {'area': c.sector.name if c.sector_id else 'sem setor',
                                           'adm_loja': True}
                continue
            aprovadores = [
                {'id': g.id, 'nome': g.get_full_name() or g.email}
                for g in get_gestores_do_setor(c).exclude(id=request.user.id)
            ]
            fora_da_area[str(c.id)] = {
                'area': c.sector.name if c.sector_id else 'sem setor',
                'gestores': aprovadores,
            }

    # "Enviar para o Impulso de <pessoa>" (tela da transcrição): abre preenchido
    # com a tarefa e a pessoa escolhida. Quem pode criar para quem segue as
    # regras de sempre — a pessoa só vem marcada se estiver na lista da tela.
    tarefa_agenda = _tarefa_da_agenda(request.user, request.GET.get('tarefa'))
    preenchido = {}
    if tarefa_agenda is not None:
        hoje = timezone.localdate()
        prazo_tarefa = tarefa_agenda.due_date
        if prazo_tarefa is not None and hasattr(prazo_tarefa, 'date'):
            prazo_tarefa = timezone.localtime(prazo_tarefa).date() if timezone.is_aware(prazo_tarefa) else prazo_tarefa.date()
        preenchido = {
            'titulo': (tarefa_agenda.title or '')[:200],
            'descricao': tarefa_agenda.description or tarefa_agenda.title or '',
            'prazo': prazo_tarefa if prazo_tarefa and prazo_tarefa >= hoje else None,
        }
    try:
        preencher_colaborador = int(request.GET.get('colaborador') or 0)
    except ValueError:
        preencher_colaborador = 0
    if tarefa_agenda is not None and preencher_colaborador:
        ja_tem = _tarefa_ja_no_impulso(
            request, User.objects.filter(pk=preencher_colaborador).first(), tarefa_agenda)
        if ja_tem is not None:
            return None, ja_tem

    context = {
        'tarefa_agenda': tarefa_agenda,
        'preenchido': preenchido,
        'preencher_colaborador': preencher_colaborador,
        'sou_gestor': sou_gestor,
        'sou_superadmin': sou_superadmin,
        # SUPERADMIN gestor que pede aprovação sendo ele o gestor responsável:
        # a meta vai para um gestor da área do colaborador — a tela oferece quem.
        'gestores_da_area_sa': (_gestores_da_area_por_colaborador(request.user)
                                if sou_superadmin and sou_gestor else {}),
        'sou_adm_loja': sou_adm_loja,
        # Criador que não escolhe o gestor (regras_por_usuario): o de cada colaborador.
        'gestor_auto': _gestor_responsavel_por_colaborador(request.user) if sou_gestor else {},
        'colaboradores': get_colaboradores() if sou_gestor else None,
        # Chamar colega do setor para fazer junto — vale para todo mundo, não
        # só para o gestor: quem toca a tarefa é quem sabe com quem vai tocar.
        'colegas_parceria': _colegas_para_parceria(request.user),
        'gestores_do_setor': gestores_do_setor,
        # Gestor responsável: quem cria também aparece, mesmo fora do grupo.
        'gestores': get_gestores_para_quem_cria(request.user),
        # Quem não é gestor escolhe para quem é a atividade: ele mesmo ou alguém
        # de ADM's LOJAS.
        'adms_lojas': (None if sou_gestor
                       else adms_lojas.exclude(id=request.user.id).select_related('sector')),
        'fora_da_area': fora_da_area,
        'setor': getattr(request.user, 'sector', None),
        'prioridades': Meta.Prioridade.choices,
        'recorrencias': Meta.Recorrencia.choices,
        'hoje': timezone.localdate(),
        'active_tab': 'confiar',
    }
    return context, None


@impulso_member_required
def meta_create(request):
    """Cria a meta (gestor) ou solicita uma ao gestor do próprio setor (colaborador).

    Para quem está em ADM's LOJAS vale outra régua: qualquer pessoa do Impulso
    cria a atividade para eles e escolhe, entre todos os gestores, quem aprova e
    avalia. As lojas não têm gestor do Impulso próprio e a demanda vem do
    escritório inteiro. Se quem cria não é o gestor escolhido (nem responde pela
    área), a atividade espera a aprovação dele antes de entrar no Kanban.
    """
    sou_gestor = is_impulso_manager(request.user)
    sou_superadmin = e_superadmin(request.user)
    adms_lojas = get_adms_lojas()
    sou_adm_loja = adms_lojas.filter(id=request.user.id).exists()
    # ADM de loja pedindo para si também escolhe qualquer gestor — a mesma régua
    # de quem cria para ele. Os demais pedem ao gestor do próprio setor.
    gestores_do_setor = get_gestores() if sou_adm_loja else get_gestores_do_setor(request.user)

    if request.method == 'POST':
        titulo = (request.POST.get('titulo') or '').strip()
        descricao = (request.POST.get('descricao') or '').strip()
        recorrencia = request.POST.get('recorrencia') or Meta.Recorrencia.UNICA
        prazo = parse_date(request.POST.get('prazo') or '')
        if recorrencia not in Meta.Recorrencia.values:
            recorrencia = Meta.Recorrencia.UNICA
        # "Somente dias úteis" só faz sentido para o que se repete.
        apenas_dias_uteis = (recorrencia != Meta.Recorrencia.UNICA
                             and request.POST.get('apenas_dias_uteis') == 'on')
        prazo, aviso_dia_util = _prazo_em_dia_util(prazo, apenas_dias_uteis)

        # SUPERADMIN escolhe se a meta passa pelo gestor ("Enviar para aprovação
        # do Gestor"). Desmarcado — o padrão — ela já nasce aprovada por ele,
        # registrada como se ele tivesse aprovado. De quem não é SUPERADMIN o
        # campo é ignorado: o fluxo dele continua o de sempre.
        sa_pede_aprovacao = sou_superadmin and request.POST.get('enviar_aprovacao') == 'on'
        sa_direto = sou_superadmin and not sa_pede_aprovacao
        sa_encaminhou = False    # SUPERADMIN pediu aprovação de meta que entraria direto

        fora_da_area = False
        pedido_adm = False       # atividade para ADM de loja esperando o gestor escolhido aprovar
        if sou_gestor:
            colaborador = get_colaboradores().filter(
                id=_int_or_none(request.POST.get('colaborador'))).first()

            # Quem responde pela meta pode ser outro gestor: é ele quem avalia
            # no fim e quem aparece no card. Antes o criador ficava amarrado a
            # si mesmo, e uma área com dois gestores não tinha como registrar
            # de quem a atividade era de verdade.
            #
            # A lista é validada no servidor: só gestor do Impulso entra, e a
            # falta de escolha (ou uma escolha inválida) cai em quem criou.
            escolhido = get_gestores_para_quem_cria(request.user).filter(
                id=_int_or_none(request.POST.get('gestor'))).first()
            gestor = escolhido or request.user
            # Quem está em regras_por_usuario.CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR
            # não escolhe: a atividade fica com o gestor responsável do colaborador
            # (o do setor dele). Sem gestor na área, vale o escolhido de sempre.
            responsavel = (gestor_responsavel(colaborador, exceto=request.user)
                           if vincula_ao_gestor_do_colaborador(request.user.id) else None)
            if responsavel is not None:
                gestor = responsavel

            # Demanda para gente de OUTRA área não entra na fila direto: quem
            # responde pela área do colaborador precisa aprovar. Sem isso, um
            # gestor encheria a agenda da equipe de outro sem ele saber.
            # O SUPERADMIN que cria direto dispensa a trava: a aprovação é dele.
            if colaborador is not None and not sa_direto:
                da_minha_area = (get_colaboradores_do_gestor(request.user)
                                 .filter(id=colaborador.id).exists())
                if not da_minha_area and adms_lojas.filter(id=colaborador.id).exists():
                    # ADM de loja de fora da área: a escolha livre de gestor
                    # vale — é ele quem aprova e avalia. Escolhendo a si mesmo,
                    # quem cria já é a aprovação.
                    fora_da_area = pedido_adm = gestor.id != request.user.id
                elif not da_minha_area:
                    gestores_da_area = get_gestores_do_setor(colaborador).exclude(
                        id=request.user.id)
                    if not gestores_da_area.exists():
                        messages.error(
                            request,
                            f'{colaborador.get_full_name() or colaborador.email} é de outra '
                            f'área e não há gestor do Impulso cadastrado nela para aprovar '
                            f'a demanda. Fale com o RH para ajustar o cadastro.')
                        return _voltar_ao_form_da_meta(request)
                    # Fora da área, a escolha livre acima não vale: quem fica
                    # com a meta é um gestor da área do colaborador, que é
                    # quem precisa aprovar. Deixar o criador apontar alguém de
                    # fora anularia justamente essa trava.
                    aprovador = gestores_da_area.filter(
                        id=_int_or_none(request.POST.get('gestor_aprovador'))).first()
                    gestor = responsavel or aprovador or gestores_da_area.first()
                    fora_da_area = True

            # SUPERADMIN marcou "Enviar para aprovação do Gestor" numa meta que
            # entraria direto: vai para o gestor responsável escolhido — ou, se
            # ele escolheu a si mesmo, para um gestor da área do colaborador.
            if sa_pede_aprovacao and colaborador is not None and not fora_da_area:
                if gestor.id == request.user.id:
                    gestores_da_area = get_gestores_do_setor(colaborador).exclude(
                        id=request.user.id)
                    if not gestores_da_area.exists():
                        messages.error(
                            request,
                            f'Não há gestor do Impulso na área de '
                            f'{colaborador.get_full_name() or colaborador.email} para aprovar. '
                            f'Escolha outro gestor responsável ou desmarque '
                            f'"Enviar para aprovação do Gestor".')
                        return _voltar_ao_form_da_meta(request)
                    gestor = (gestores_da_area.filter(
                        id=_int_or_none(request.POST.get('gestor_aprovador'))).first()
                        or gestores_da_area.first())
                fora_da_area = sa_encaminhou = True
        else:
            alvo_id = _int_or_none(request.POST.get('colaborador'))
            if alvo_id and alvo_id != request.user.id:
                # Para outra pessoa, só quem está em ADM's LOJAS — e sempre com
                # a aprovação do gestor escolhido (qualquer um do Impulso), que
                # também avalia a entrega no fim.
                colaborador = adms_lojas.filter(id=alvo_id).first()
                if colaborador is None:
                    messages.error(request, "Para outra pessoa, a atividade só pode ser criada "
                                            "para quem está em ADM's LOJAS." if adms_lojas.exists()
                                   else 'A atividade só pode ser criada para você mesmo.')
                    return _voltar_ao_form_da_meta(request)
                gestor = get_gestores().filter(
                    id=_int_or_none(request.POST.get('gestor_aprovador'))).first()
                if not gestor:
                    messages.error(request, 'Escolha o gestor que vai aprovar e avaliar a atividade.')
                    return _voltar_ao_form_da_meta(request)
                # SUPERADMIN criando direto: já nasce aprovada por ele.
                pedido_adm = precisa_aprovacao = not sa_direto
            else:
                # Para si mesmo: pede ao gestor do SEU setor (ADM de loja, a
                # qualquer gestor). Não dá para criar tarefa para terceiros fora
                # de ADM's LOJAS.
                colaborador = request.user
                gestor = gestores_do_setor.filter(
                    id=_int_or_none(request.POST.get('gestor'))).first()
                if not gestor:
                    messages.error(request, 'Escolha o gestor.' if sou_adm_loja
                                   else 'Escolha um gestor do seu setor.')
                    return _voltar_ao_form_da_meta(request)

                # A pessoa decide se a atividade dela precisa passar pelo gestor.
                # Sem autorização, ela entra no Kanban na hora.
                #
                # O gestor continua registrado mesmo quando a autorização é
                # dispensada: é ele quem avalia a meta no fim, e sem esse vínculo a
                # atividade não teria como ser concluída nem valer nota.
                precisa_aprovacao = (request.POST.get('precisa_aprovacao') or 'sim') != 'nao'
                if sou_superadmin:
                    # Para o SUPERADMIN quem decide é a caixa "Enviar para
                    # aprovação do Gestor", não o rádio.
                    precisa_aprovacao = sa_pede_aprovacao

        if not (colaborador and titulo and descricao and prazo):
            campo = 'colaborador, título, descrição e prazo' if sou_gestor else 'título, descrição e prazo'
            messages.error(request, f'Preencha {campo}.')
            return _voltar_ao_form_da_meta(request)

        # O `min` do campo de data é só sugestão do navegador — um POST direto
        # passa por cima dele. Meta que nasce vencida entraria no Kanban já na
        # coluna de atrasadas, sem ninguém ter como cumpri-la.
        hoje = timezone.localdate()
        if prazo < hoje:
            messages.error(request, 'O prazo não pode ser anterior a hoje.')
            return _voltar_ao_form_da_meta(request)
        foto, audio, erro_midia = _midia_da_descricao(request)
        if erro_midia:
            messages.error(request, erro_midia)
            return _voltar_ao_form_da_meta(request)

        # Veio de uma tarefa da agenda: a mesma pessoa não recebe a mesma
        # tarefa duas vezes enquanto a primeira vale (a regra do "Importar").
        tarefa_origem = _tarefa_da_agenda(request.user, request.POST.get('tarefa'))
        ja_tem = _tarefa_ja_no_impulso(request, colaborador, tarefa_origem)
        if ja_tem is not None:
            return ja_tem

        # Gestor criando para a própria área: aprovada. Para outra área, vai
        # para o gestor de lá. Colaborador: depende do que ele escolheu.
        ja_aprovada = (sou_gestor and not fora_da_area) or (not sou_gestor and not precisa_aprovacao)
        # SUPERADMIN criando direto: a aprovação fica registrada como dele,
        # do mesmo jeito que o "aprovar" da solicitação grava.
        aprovada_pelo_sa = sa_direto and ja_aprovada
        meta = Meta.objects.create(
            gestor=gestor, colaborador=colaborador, titulo=titulo,
            descricao=descricao, recorrencia=recorrencia, prazo=prazo,
            prioridade=_prioridade_do_post(request),
            descricao_foto=foto, descricao_audio=audio,
            apenas_dias_uteis=apenas_dias_uteis,
            aprovacao=Meta.Aprovacao.APROVADA if ja_aprovada else Meta.Aprovacao.PENDENTE,
            solicitada_por=request.user if (fora_da_area or not sou_gestor) else None,
            decidida_por=request.user if aprovada_pelo_sa else None,
            decidida_em=timezone.now() if aprovada_pelo_sa else None,
            created_by=request.user,
            tarefa_origem=tarefa_origem,
        )
        if aviso_dia_util:
            messages.info(request, aviso_dia_util)

        # Outros responsáveis pela mesma meta (só o gestor escolhe).
        if sou_gestor:
            outros = get_colaboradores().filter(
                id__in=request.POST.getlist('participantes')).exclude(id=colaborador.id)
            if outros:
                meta.participantes.set(outros)
                _notify(outros, 'Você foi incluído em uma meta',
                        f'"{meta.titulo}" também é sua responsabilidade.',
                        f'/impulso/metas/{meta.id}/')

        # Parceria: quem toca a meta pode chamar um colega do setor para fazer
        # junto. É convite — quem foi chamado aceita ou não.
        _convidar_parceiros(meta, request.POST.getlist('parceiros'), request.user)

        # To-do da meta: uma linha por passo, na ordem em que foram digitados.
        passos = [t.strip() for t in request.POST.getlist('itens') if t.strip()]
        if passos:
            MetaItem.objects.bulk_create([
                MetaItem(meta=meta, texto=p[:300], ordem=n, criado_por=request.user)
                for n, p in enumerate(passos)
            ])

        quem = request.user.get_full_name() or request.user.email
        if pedido_adm:
            # Só o gestor escolhido é avisado: é ele quem aprova e avalia. O ADM
            # fica sabendo quando a atividade entrar no Kanban dele.
            nome = colaborador.get_full_name() or colaborador.email
            _notify([gestor], 'Nova atividade para aprovar',
                    f'{quem} criou "{meta.titulo}" para {nome}, com você para aprovar '
                    f'e avaliar. Aprove ou recuse.',
                    f'/impulso/metas/{meta.id}/')
            messages.success(
                request,
                f'Atividade enviada para {gestor.get_full_name() or gestor.email} aprovar. '
                f'Ela entra no Kanban de {nome} depois disso — acompanhe em Solicitações.')
        elif sa_encaminhou:
            # SUPERADMIN pediu a aprovação: só o gestor que vai decidir é avisado.
            nome = colaborador.get_full_name() or colaborador.email
            _notify([gestor], 'Nova atividade para aprovar',
                    f'{quem} criou "{meta.titulo}" para {nome} e pediu a sua aprovação. '
                    f'Aprove ou recuse.',
                    f'/impulso/metas/{meta.id}/')
            messages.success(
                request,
                f'Meta enviada para {gestor.get_full_name() or gestor.email} aprovar. '
                f'Ela entra no Kanban de {nome} depois disso — acompanhe em Solicitações.')
        elif aprovada_pelo_sa and not sou_gestor and colaborador.id != request.user.id:
            # SUPERADMIN (sem ser gestor) criando direto para um ADM de loja: a
            # meta já está no Kanban dele e o gestor escolhido avalia no fim.
            nome = colaborador.get_full_name() or colaborador.email
            _notify([colaborador], 'Nova meta atribuída',
                    f'"{meta.titulo}" foi atribuída a você.',
                    f'/impulso/metas/{meta.id}/')
            _notify([gestor], 'Meta criada no seu nome',
                    f'{quem} criou "{meta.titulo}" para {nome} com você como gestor '
                    f'responsável, já aprovada. A avaliação no fim é sua.',
                    f'/impulso/metas/{meta.id}/')
            messages.success(request, f'Atividade criada e já aprovada — está no Kanban de {nome}.')
        elif sou_gestor and fora_da_area:
            # A área de destino decide; quem pediu fica sabendo que está parado.
            _notify(list(get_gestores_do_setor(colaborador).exclude(id=request.user.id)),
                    'Demanda de outra área para aprovar',
                    f'{quem} pediu a meta "{meta.titulo}" para '
                    f'{colaborador.get_full_name() or colaborador.email}, da sua área. '
                    f'Aprove ou recuse.',
                    f'/impulso/metas/{meta.id}/')
            messages.success(
                request,
                f'{colaborador.get_full_name() or colaborador.email} é de outra área — '
                f'a demanda foi enviada para o gestor da área dele aprovar. '
                f'Ela entra no Kanban depois disso.')
        elif sou_gestor:
            _notify([colaborador], 'Nova meta atribuída',
                    f'"{meta.titulo}" foi atribuída a você.',
                    f'/impulso/metas/{meta.id}/')
            if gestor.id != request.user.id:
                # Ele vai avaliar esta meta no fim: não pode descobrir isso
                # só quando ela aparecer no acompanhamento dele.
                _notify([gestor], 'Meta criada no seu nome',
                        f'{request.user.get_full_name() or request.user.email} criou '
                        f'"{meta.titulo}" com você como gestor responsável. '
                        f'A avaliação no fim é sua.',
                        f'/impulso/metas/{meta.id}/')
            messages.success(
                request,
                'Meta criada com sucesso.' if gestor.id == request.user.id else
                f'Meta criada com {gestor.get_full_name() or gestor.email} como gestor responsável.')
        elif precisa_aprovacao:
            _notify([gestor], 'Nova solicitação de meta',
                    f'{quem} pediu a meta "{meta.titulo}". Aprove ou recuse.',
                    f'/impulso/metas/{meta.id}/')
            messages.success(
                request, 'Solicitação enviada. Ela entra no seu Kanban assim que o gestor aprovar.')
        else:
            # Avisa mesmo sem pedir nada: o gestor vai avaliar esta meta no fim
            # e não pode ser pego de surpresa por uma atividade que apareceu
            # sozinha no acompanhamento dele.
            _notify([gestor], 'Nova atividade criada pelo colaborador',
                    f'{quem} criou "{meta.titulo}" sem pedir autorização. '
                    f'A avaliação no fim continua sendo sua.',
                    f'/impulso/metas/{meta.id}/')
            messages.success(request, 'Atividade criada e já disponível no seu Kanban.')
        # "Salvar e criar outra": volta ao formulário em branco, já com o mesmo
        # colaborador, para cadastrar a próxima sem refazer a escolha. A tarefa
        # da agenda não vai junto — cada meta fica ligada só à sua.
        if request.POST.get('criar_outra') == '1':
            url = reverse('impulso:meta_create')
            return redirect(url + '?' + urlencode({'colaborador': colaborador.id}))
        return redirect('impulso:meta_detail', meta_id=meta.id)

    context, ja_tem = _contexto_do_form_da_meta(request, sou_gestor, sou_superadmin, sou_adm_loja,
                                                adms_lojas, gestores_do_setor)
    if ja_tem is not None:
        return ja_tem
    return render(request, 'impulso/meta_form.html', context)


@require_POST
@impulso_member_required
def meta_decidir(request, meta_id):
    """Gestor aprova ou recusa uma solicitação do colaborador."""
    meta = get_object_or_404(Meta, id=meta_id)
    if not meta.pode_decidir(request.user):
        messages.error(request, 'Apenas o gestor escolhido pode decidir esta solicitação.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    decisao = request.POST.get('decisao')
    # Pedido feito por outra pessoa (ex.: atividade para um ADM de loja): o
    # colaborador não pediu nada, então "sua meta" não serve — e quem pediu
    # também precisa da resposta (avisado depois de salvar).
    pediu = meta.solicitada_por if meta.solicitada_por_id not in (None, meta.colaborador_id) else None
    de_quem = pediu and (pediu.get_full_name() or pediu.email)
    if decisao == 'aprovar':
        meta.aprovacao = Meta.Aprovacao.APROVADA
        aviso = ('Solicitação aprovada', f'Sua meta "{meta.titulo}" foi aprovada e já está no Kanban.')
        if pediu:
            aviso = ('Solicitação aprovada', f'"{meta.titulo}", pedida por {de_quem} para você, '
                                             f'foi aprovada e já está no seu Kanban.')
        retorno = 'Solicitação aprovada. A meta entrou no Kanban do colaborador.'
    elif decisao == 'recusar':
        meta.aprovacao = Meta.Aprovacao.RECUSADA
        meta.motivo_recusa = (request.POST.get('motivo_recusa') or '').strip()
        motivo = f' Motivo: {meta.motivo_recusa}' if meta.motivo_recusa else ''
        aviso = ('Solicitação recusada', f'Sua meta "{meta.titulo}" foi recusada.{motivo}')
        if pediu:
            aviso = ('Solicitação recusada', f'"{meta.titulo}", que {de_quem} pediu para você, foi recusada.{motivo}')
        retorno = 'Solicitação recusada.'
    else:
        messages.error(request, 'Decisão inválida.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    if meta.duplicada_de_id:
        # "Sua meta foi aprovada" confundiria com a atividade original, que
        # continua como estava: o aviso diz que o que se decidiu foi a cópia.
        base = f'Seu pedido para duplicar "{meta.duplicada_de.titulo}"'
        if decisao == 'aprovar':
            aviso = ('Duplicação aprovada',
                     f'{base} foi aprovado. A cópia "{meta.titulo}" já está no Kanban.')
        else:
            motivo = f' Motivo: {meta.motivo_recusa}' if meta.motivo_recusa else ''
            aviso = ('Duplicação recusada', f'{base} foi recusado.{motivo}')

    meta.decidida_por = request.user
    meta.decidida_em = timezone.now()
    meta.save(update_fields=['aprovacao', 'motivo_recusa', 'decidida_por',
                             'decidida_em', 'updated_at'])
    url = f'/impulso/metas/{meta.id}/'
    _notify([meta.colaborador], aviso[0], aviso[1], url)
    if pediu:
        nome = meta.colaborador.get_full_name() or meta.colaborador.email
        decidiu = request.user.get_full_name() or request.user.email
        if decisao == 'aprovar':
            _notify([pediu], 'Pedido aprovado',
                    f'"{meta.titulo}", que você pediu para {nome}, foi aprovada por {decidiu} '
                    f'e já está no Kanban.', url)
        else:
            motivo = f' Motivo: {meta.motivo_recusa}' if meta.motivo_recusa else ''
            _notify([pediu], 'Pedido recusado',
                    f'"{meta.titulo}", que você pediu para {nome}, foi recusada por {decidiu}.{motivo}', url)
    messages.success(request, retorno)
    return redirect('impulso:meta_detail', meta_id=meta.id)


@require_POST
@impulso_member_required
def meta_item_toggle(request, item_id):
    """Marca/desmarca um passo do to-do da meta."""
    item = get_object_or_404(MetaItem.objects.select_related('meta'), id=item_id)
    meta = item.meta
    responsaveis = {u.id for u in meta.responsaveis}
    if not (request.user.id in responsaveis or meta.gestor_id == request.user.id
            or request.user.is_superuser):
        return JsonResponse({'ok': False, 'error': 'sem permissão'}, status=403)

    item.concluido = not item.concluido
    item.concluido_em = timezone.now() if item.concluido else None
    item.concluido_por = request.user if item.concluido else None
    item.save(update_fields=['concluido', 'concluido_em', 'concluido_por'])

    feitos, total = meta.progresso_itens
    return JsonResponse({'ok': True, 'concluido': item.concluido,
                         'feitos': feitos, 'total': total})


@require_POST
@impulso_member_required
def meta_item_add(request, meta_id):
    """Acrescenta um passo ao to-do de uma meta já criada."""
    meta = get_object_or_404(Meta, id=meta_id)
    if not (meta.gestor_id == request.user.id or meta.colaborador_id == request.user.id
            or request.user.is_superuser):
        messages.error(request, 'Sem permissão.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    texto = (request.POST.get('texto') or '').strip()
    if texto:
        ultima = meta.itens.order_by('-ordem').first()
        MetaItem.objects.create(meta=meta, texto=texto[:300], criado_por=request.user,
                                ordem=(ultima.ordem + 1) if ultima else 0)
        messages.success(request, 'Item adicionado ao to-do.')
    return redirect('impulso:meta_detail', meta_id=meta.id)


def _pode_mexer_no_item(user, item):
    """Quem edita ou apaga um passo do to-do.

    O to-do é o combinado da meta: quem responde por ela (gestor, colaborador,
    participante) mexe nos passos. Quem só olha, não — apagar um passo some com
    o registro de quem o marcou e quando.
    """
    meta = item.meta
    return (user.is_superuser
            or meta.gestor_id == user.id
            or meta.colaborador_id == user.id
            or meta.participantes.filter(id=user.id).exists())


@require_POST
@impulso_member_required
def meta_item_editar(request, item_id):
    """Corrige o texto de um passo do to-do."""
    item = get_object_or_404(MetaItem.objects.select_related('meta'), id=item_id)
    if not _pode_mexer_no_item(request.user, item):
        messages.error(request, 'Você não pode editar este passo.')
        return redirect('impulso:meta_detail', meta_id=item.meta_id)

    texto = (request.POST.get('texto') or '').strip()
    if not texto:
        messages.error(request, 'O passo não pode ficar sem texto.')
        return redirect('impulso:meta_detail', meta_id=item.meta_id)

    item.texto = texto[:300]
    item.save(update_fields=['texto'])
    messages.success(request, 'Passo atualizado.')
    return redirect('impulso:meta_detail', meta_id=item.meta_id)


@require_POST
@impulso_member_required
def meta_item_excluir(request, item_id):
    """Remove um passo do to-do."""
    item = get_object_or_404(MetaItem.objects.select_related('meta'), id=item_id)
    if not _pode_mexer_no_item(request.user, item):
        messages.error(request, 'Você não pode excluir este passo.')
        return redirect('impulso:meta_detail', meta_id=item.meta_id)

    meta_id = item.meta_id
    texto = item.texto
    item.delete()
    messages.success(request, f'Passo “{texto}” removido.')
    return redirect('impulso:meta_detail', meta_id=meta_id)


@require_POST
@impulso_member_required
def meta_excluir(request, meta_id):
    """Apaga a meta. O gestor que a criou ou aprovou, ou o dono que a cadastrou e não começou.

    A permissão é conferida no servidor, não só escondendo o ícone: sem isso,
    um POST direto apagaria meta alheia.
    """
    meta = get_object_or_404(Meta, id=meta_id)
    if not meta.pode_excluir(request.user):
        messages.error(request, 'Você só pode excluir atividades que cadastrou e que ainda estão em "A Fazer".')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    titulo = meta.titulo
    colaborador = meta.colaborador
    era_avaliada = meta.is_avaliada
    gestor_da_meta = meta.gestor
    meta.delete()          # anexos e comentários caem junto (CASCADE)

    # Quem é avisado é sempre o outro lado: o dono que apaga o próprio cadastro avisa o gestor.
    avisar = gestor_da_meta if colaborador.id == request.user.id else colaborador
    if avisar and avisar.id != request.user.id:
        _notify([avisar], 'Meta removida',
                f'A meta "{titulo}" foi removida por '
                f'{request.user.get_full_name() or request.user.email}.',
                '/impulso/metas/')
    if era_avaliada:
        messages.warning(
            request,
            f'Meta "{titulo}" excluída. Ela já estava avaliada, então a pontuação '
            f'do mês de {colaborador.get_full_name() or colaborador.email} foi recalculada.')
    else:
        messages.success(request, f'Meta "{titulo}" excluída.')
    return redirect('impulso:metas_kanban')


@impulso_member_required
def meta_solicitacoes(request):
    """Fila de solicitações aguardando decisão.

    O gestor vê o que espera a decisão dele e também o que ele mesmo pediu para
    outra pessoa (ex.: atividade para um ADM de loja, com outro gestor aprovando)
    — cada linha diz se ali ele decide ou só acompanha.
    """
    if is_impulso_manager(request.user):
        pendentes = Meta.objects.filter(aprovacao=Meta.Aprovacao.PENDENTE)
        if not request.user.is_superuser:
            pendentes = pendentes.filter(Q(gestor=request.user) | Q(solicitada_por=request.user))
        titulo = 'Solicitações para aprovar'
    else:
        pendentes = Meta.objects.filter(solicitada_por=request.user,
                                        aprovacao=Meta.Aprovacao.PENDENTE)
        titulo = 'Minhas solicitações aguardando aprovação'

    decididas = Meta.objects.filter(
        aprovacao__in=[Meta.Aprovacao.RECUSADA],
    ).filter(Q(gestor=request.user) | Q(solicitada_por=request.user))

    f = filtros_impulso.ler(request)
    alvos = ['colaborador', 'solicitada_por']
    pendentes = filtros_impulso.por_mes(
        filtros_impulso.por(pendentes, f, alvos), f, 'prazo')
    decididas = filtros_impulso.por_mes(
        filtros_impulso.por(decididas, f, alvos), f, 'prazo')[:20]

    pendentes = list(pendentes.select_related('colaborador', 'gestor', 'solicitada_por',
                                              'duplicada_de'))
    for m in pendentes:
        m.decide_aqui = m.pode_decidir(request.user)

    context = {
        'titulo': titulo,
        'pendentes': pendentes,
        'recusadas': decididas.select_related('colaborador', 'gestor', 'decidida_por'),
        'is_gestor': is_impulso_manager(request.user),
        'active_tab': 'confiar',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/meta_solicitacoes.html', context)


def _colegas_para_parceria(user):
    """Quem pode ser chamado para tocar a meta junto: qualquer pessoa do Impulso.

    Antes era só o setor de quem chama; a parceria passou a valer entre setores
    (18/11/2026). Os colegas do próprio setor vêm primeiro na lista, e cada um
    leva o setor para a tela mostrar e a busca achar.
    """
    from django.db.models import Case, IntegerField, Value, When

    from .utils import get_participantes_impulso

    colegas = get_participantes_impulso().exclude(id=user.id).select_related('sector')
    if getattr(user, 'sector_id', None):
        colegas = colegas.annotate(_do_meu_setor=Case(
            When(sector_id=user.sector_id, then=Value(0)), default=Value(1),
            output_field=IntegerField())).order_by('_do_meu_setor', 'first_name', 'last_name')
    return colegas


def _convidar_parceiros(meta, ids, quem):
    """Cria os convites de parceria e avisa quem foi chamado."""
    from .models import ParceriaMeta

    escolhidos = _colegas_para_parceria(quem).filter(
        id__in=[i for i in ids if str(i).isdigit()]).exclude(id=meta.colaborador_id)
    convidados = []
    for colega in escolhidos:
        _convite, criado = ParceriaMeta.objects.get_or_create(
            meta=meta, convidado=colega,
            defaults={'convidado_por': quem})
        if criado:
            convidados.append(colega)
    if convidados:
        _notify(convidados, 'Convite de parceria em uma meta',
                f'{quem.get_full_name() or quem.email} chamou você para fazer '
                f'"{meta.titulo}" em conjunto.',
                f'/impulso/metas/{meta.id}/')
    return len(convidados)


@require_POST
@impulso_member_required
def meta_convidar_parceiro(request, meta_id):
    """Chama uma ou mais pessoas do Impulso para tocar a meta junto."""
    meta = get_object_or_404(Meta, id=meta_id)
    if not (meta.colaborador_id == request.user.id or meta.gestor_id == request.user.id
            or is_impulso_manager(request.user)):
        messages.error(request, 'Só quem toca a meta (ou o gestor) chama parceiro.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    quantos = _convidar_parceiros(meta, request.POST.getlist('parceiros'), request.user)
    messages.success(request, f'{quantos} convite(s) enviado(s).' if quantos
                     else 'Nenhum convite novo — essas pessoas já foram chamadas.')
    return redirect('impulso:meta_detail', meta_id=meta.id)


@require_POST
@impulso_member_required
def meta_responder_parceria(request, parceria_id):
    """O convidado aceita ou recusa a parceria.

    Aceitar coloca a pessoa em `participantes`: daí ela vê a meta e marca os
    itens do to-do, que é o que significa tocar junto.
    """
    from .models import ParceriaMeta

    convite = get_object_or_404(ParceriaMeta.objects.select_related('meta'), id=parceria_id)
    if convite.convidado_id != request.user.id:
        messages.error(request, 'Este convite não é seu.')
        return redirect('impulso:metas_kanban')
    if not convite.esta_pendente:
        messages.info(request, 'Este convite já foi respondido.')
        return redirect('impulso:meta_detail', meta_id=convite.meta_id)

    aceitou = (request.POST.get('resposta') or '') == 'aceitar'
    convite.status = (ParceriaMeta.Status.ACEITA if aceitou
                      else ParceriaMeta.Status.RECUSADA)
    convite.respondido_em = timezone.now()
    convite.save(update_fields=['status', 'respondido_em'])

    if aceitou:
        convite.meta.participantes.add(request.user)
    else:
        convite.meta.participantes.remove(request.user)

    quem = request.user.get_full_name() or request.user.email
    avisar = [u for u in (convite.convidado_por, convite.meta.colaborador) if u]
    _notify(avisar, 'Resposta ao convite de parceria',
            f'{quem} {"aceitou" if aceitou else "recusou"} tocar '
            f'"{convite.meta.titulo}" em conjunto.',
            f'/impulso/metas/{convite.meta_id}/')
    messages.success(request, f'Você entrou em "{convite.meta.titulo}".' if aceitou
                     else f'Convite para "{convite.meta.titulo}" recusado.')
    # Respondido do painel de convites do Kanban, volta para o Kanban; o resto
    # segue para a meta. Só caminho interno: o `next` vem do formulário.
    destino = request.POST.get('next') or ''
    if destino.startswith('/impulso/metas/') and url_has_allowed_host_and_scheme(
            destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(destino)
    return redirect('impulso:meta_detail', meta_id=convite.meta_id)


@impulso_member_required
def meta_detail(request, meta_id):
    meta = get_object_or_404(
        Meta.objects.select_related('colaborador', 'gestor', 'avaliado_por', 'duplicada_de'),
        id=meta_id)
    if not _pode_ver_meta(request.user, meta):
        messages.error(request, 'Você não tem acesso a esta meta.')
        return redirect('impulso:metas_kanban')

    # Abriu a meta = viu o que havia até agora. É o marco que apaga o aviso
    # de novidade no card do Kanban.
    MetaVisualizacao.objects.update_or_create(
        meta=meta, user=request.user, defaults={'visto_em': timezone.now()})

    # O template não consegue chamar método com argumento, então cada anexo já
    # chega sabendo se esta pessoa pode mexer nele.
    anexos = list(meta.anexos.select_related('enviado_por'))
    for anexo in anexos:
        anexo.meta = meta  # a meta já está carregada; evita uma consulta por anexo
        anexo.pode_mexer = _pode_mexer_no_anexo(request.user, anexo)

    itens = list(meta.itens.select_related('concluido_por', 'criado_por'))
    pode_mexer_itens = (request.user.is_superuser
                        or meta.gestor_id == request.user.id
                        or meta.colaborador_id == request.user.id
                        or meta.participantes.filter(id=request.user.id).exists())

    from .models import ParceriaMeta
    parcerias = list(ParceriaMeta.objects.filter(meta=meta)
                     .select_related('convidado', 'convidado_por'))
    meu_convite = next((p for p in parcerias
                        if p.convidado_id == request.user.id and p.esta_pendente), None)
    ja_convidados = {p.convidado_id for p in parcerias}
    pode_chamar_parceiro = (meta.colaborador_id == request.user.id
                            or meta.gestor_id == request.user.id
                            or is_impulso_manager(request.user))

    pode_editar_participantes = (meta.gestor_id == request.user.id
                                 or request.user.is_superuser)
    pode_editar_meta = meta.pode_editar(request.user)
    pode_duplicar_meta = meta.pode_gerenciar(request.user)
    # Atividade que nasceu de uma ideia aprovada: o dono é o ponto focal dela.
    sou_ponto_focal = meta.e_ponto_focal(request.user)

    context = {
        'meta': meta,
        # Parceria: quem já está junto, quem foi chamado e quem dá para chamar.
        'parcerias': parcerias,
        'meu_convite': meu_convite,
        'pode_chamar_parceiro': pode_chamar_parceiro,
        'colegas_parceria': (_colegas_para_parceria(request.user)
                             .exclude(id__in=ja_convidados)
                             .exclude(id=meta.colaborador_id)
                             if pode_chamar_parceiro else []),
        'itens': itens,
        'pode_mexer_itens': pode_mexer_itens,
        'participantes': meta.participantes.all(),
        'pode_editar_participantes': pode_editar_participantes,
        # Só o gestor precisa da lista inteira de gente para o seletor.
        'candidatos': (get_colaboradores().exclude(id=meta.colaborador_id)
                       if pode_editar_participantes else None),
        'participantes_ids': list(meta.participantes.values_list('id', flat=True)),
        'anexos': anexos,
        'comentarios': meta.comentarios.select_related('autor'),
        # Quem faz a "Avaliação do gestor": o gestor da meta e qualquer SUPERADMIN.
        'is_gestor_da_meta': meta.gestor_id == request.user.id or e_superadmin(request.user),
        'is_colaborador_da_meta': meta.colaborador_id == request.user.id,
        'pode_decidir': meta.pode_decidir(request.user),
        'pode_editar_meta': pode_editar_meta,
        'pode_excluir_meta': meta.pode_excluir(request.user),
        'pode_duplicar_meta': pode_duplicar_meta,
        'sou_ponto_focal': sou_ponto_focal,
        'ideia_de_origem': meta.ideias_originadas.first(),
        # Duplicar escolhendo para quem vai a cópia: a lista só vai para quem edita.
        'colaboradores_duplicar': get_colaboradores() if pode_duplicar_meta else None,
        'equipe_ids': (set(get_colaboradores_do_gestor(request.user).values_list('id', flat=True))
                       if pode_editar_meta else set()),
        'pode_solicitar_duplicacao': meta.pode_solicitar_duplicacao(request.user),
        'proxima_ocorrencia': meta.ocorrencias.first(),
        'notas_range': range(0, 6),
        'url_voltar': _url_kanban(request),
        'active_tab': 'confiar',
    }
    return render(request, 'impulso/meta_detail.html', context)


def _move_livre(user, meta):
    """O SUPERADMIN que criou a meta arrasta o card para qualquer coluna (pedido de 03/12/2026)."""
    return bool(user and meta.created_by_id and meta.created_by_id == user.id and e_superadmin(user))


@require_POST
@impulso_member_required
def meta_update_status(request, meta_id):
    meta = get_object_or_404(Meta, id=meta_id)
    if not _pode_ver_meta(request.user, meta):
        return JsonResponse({'ok': False, 'error': 'sem permissão'}, status=403)

    # 03/12/2026: o SUPERADMIN que criou a meta move o card para qualquer coluna, inclusive tirando de Concluída.
    livre = _move_livre(request.user, meta)
    if not meta.vale_pontos and not livre:
        return JsonResponse(
            {'ok': False, 'error': 'Esta meta ainda não foi aprovada pelo gestor.'}, status=400)

    novo = request.POST.get('status') or ''
    permitidos = [Meta.Status.A_FAZER, Meta.Status.EM_ANDAMENTO, Meta.Status.ENTREGUE]
    if livre:
        permitidos = list(Meta.Status)
    if novo not in [s.value for s in permitidos]:
        return JsonResponse(
            {'ok': False, 'error': 'Status inválido. A conclusão é feita na avaliação do gestor.'},
            status=400)

    antes = meta.status
    meta.status = novo
    avisados = []
    reaberta = _desfazer_avaliacao_ao_reabrir(meta, antes)
    if novo == Meta.Status.ENTREGUE and not meta.entregue_em:
        meta.entregue_em = timezone.now()
        avisados = _gestores_da_meta(meta)
        _notify(avisados, 'Meta entregue',
                f'"{meta.titulo}" foi marcada como entregue.',
                f'/impulso/metas/{meta.id}/')
    meta.save(update_fields=['status', 'entregue_em', 'updated_at'] + reaberta)
    _avisar_criador_superadmin(meta, request.user, antes, avisados)
    proxima = meta.criar_proxima_ocorrencia() if novo == Meta.Status.ENTREGUE else None
    momento = meta.momento_da_conclusao or {}
    return JsonResponse({'ok': True, 'status': meta.status,
                         'hora': momento.get('texto', ''), 'hora_dica': momento.get('dica', ''),
                         'proxima': proxima.prazo.strftime('%d/%m/%Y') if proxima else ''})


FOTO_DESCRICAO = ('jpg', 'jpeg', 'png', 'webp', 'gif', 'heic', 'heif')
AUDIO_DESCRICAO = ('mp3', 'm4a', 'aac', 'ogg', 'oga', 'opus', 'webm', 'wav', 'mp4')
FOTO_DESCRICAO_MAX = 10 * 1024 * 1024
AUDIO_DESCRICAO_MAX = 25 * 1024 * 1024


def _midia_da_descricao(request):
    """(foto, áudio, erro) da descrição da meta — os dois opcionais."""
    def ext(arquivo):
        return arquivo.name.rsplit('.', 1)[-1].lower() if '.' in arquivo.name else ''

    foto, audio = request.FILES.get('descricao_foto'), request.FILES.get('descricao_audio')
    if foto and (ext(foto) not in FOTO_DESCRICAO or not (foto.content_type or 'image/').startswith('image/')):
        return None, None, 'A foto da descrição precisa ser uma imagem (JPG, PNG, WEBP, GIF ou HEIC).'
    if foto and foto.size > FOTO_DESCRICAO_MAX:
        return None, None, f'A foto tem {foto.size / 1024 / 1024:.1f} MB; o limite é 10 MB.'
    if audio and ext(audio) not in AUDIO_DESCRICAO:
        return None, None, 'O áudio da descrição precisa ser MP3, M4A, AAC, OGG, OPUS, WEBM ou WAV.'
    if audio and audio.size > AUDIO_DESCRICAO_MAX:
        return None, None, f'O áudio tem {audio.size / 1024 / 1024:.1f} MB; o limite é 25 MB.'
    return foto, audio, None


def _gestores_da_meta(meta):
    return [meta.gestor] if meta.gestor_id else []


CAMPOS_DA_AVALIACAO = ['nota_qualidade', 'nota_prazo', 'avaliacao_comentario', 'avaliado_em', 'avaliado_por']


def _desfazer_avaliacao_ao_reabrir(meta, antes):
    """Meta que sai de "Concluída" (arrastada no Kanban ou entregue de novo) volta a esperar avaliação.

    01/12/2026: as notas antigas ficavam gravadas — o "Avaliar" sumia (a tela só o mostra para meta sem nota),
    ninguém conseguia aprovar de novo e a nota que foi desfeita ainda entrava na pontuação do mês.
    Devolve os campos a gravar.
    """
    if antes != Meta.Status.CONCLUIDA or meta.status == Meta.Status.CONCLUIDA:
        return []
    meta.nota_qualidade = meta.nota_prazo = None
    meta.avaliacao_comentario = ''
    meta.avaliado_em = None
    meta.avaliado_por = None
    return list(CAMPOS_DA_AVALIACAO)


def _avisar_criador_superadmin(meta, ator, antes, ja_avisados=()):
    """O SUPERADMIN que criou a meta acompanha cada mudança de status dela (28/10/2026).

    Não avisa quem mexeu nem quem já recebeu o aviso desta mesma mudança (o gestor da meta).
    """
    criador = meta.created_by
    if (not criador or not e_superadmin(criador) or criador.id == getattr(ator, 'id', None)
            or antes == meta.status or criador.id in {u.id for u in ja_avisados if u}):
        return
    rotulos = dict(Meta.Status.choices)
    quem = (ator.get_full_name() or ator.email) if ator else 'alguém'
    _notify([criador], f'Meta {rotulos.get(meta.status, meta.status).lower()}',
            f'"{meta.titulo}" ({meta.colaborador.get_full_name() or meta.colaborador.email}): '
            f'{rotulos.get(antes, antes)} → {rotulos.get(meta.status, meta.status)}, por {quem}.',
            f'/impulso/metas/{meta.id}/')


@require_POST
@impulso_member_required
def meta_entregar(request, meta_id):
    meta = get_object_or_404(Meta, id=meta_id)
    if not (meta.colaborador_id == request.user.id or request.user.is_superuser):
        messages.error(request, 'Apenas o colaborador da meta pode entregá-la.')
        return redirect('impulso:meta_detail', meta_id=meta.id)
    if not meta.vale_pontos:
        messages.error(request, 'Esta meta ainda não foi aprovada pelo gestor.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    link = (request.POST.get('entrega_link') or '').strip()
    if link:
        meta.entrega_link = link
    antes = meta.status
    meta.status = Meta.Status.ENTREGUE
    meta.entregue_em = timezone.now()
    reaberta = _desfazer_avaliacao_ao_reabrir(meta, antes)
    meta.save(update_fields=['entrega_link', 'status', 'entregue_em', 'updated_at'] + reaberta)
    _notify(_gestores_da_meta(meta), 'Meta entregue',
            f'"{meta.titulo}" foi entregue por {request.user.get_full_name() or request.user.email}.',
            f'/impulso/metas/{meta.id}/')
    _avisar_criador_superadmin(meta, request.user, antes, _gestores_da_meta(meta))
    proxima = meta.criar_proxima_ocorrencia()
    messages.success(request, 'Meta marcada como entregue.' + (
        f' A próxima já está no Kanban, com prazo {proxima.prazo:%d/%m/%Y}.' if proxima else ''))
    return redirect('impulso:meta_detail', meta_id=meta.id)


@require_POST
@impulso_member_required          # quem pode avaliar é decidido logo abaixo
def meta_avaliar(request, meta_id):
    meta = get_object_or_404(Meta, id=meta_id)
    # O gestor da meta avalia; o SUPERADMIN também, em qualquer meta — sem isso
    # a avaliação fica parada quando o gestor sai, muda de área ou está fora.
    if not (meta.gestor_id == request.user.id or e_superadmin(request.user)):
        messages.error(request, 'Apenas o gestor da meta (ou um SUPERADMIN) pode avaliá-la.')
        return redirect('impulso:meta_detail', meta_id=meta.id)
    if not meta.vale_pontos:
        messages.error(request, 'Aprove a solicitação antes de avaliar a meta.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    nota_q = _int_or_none(request.POST.get('nota_qualidade'), 0, 5)
    nota_p = _int_or_none(request.POST.get('nota_prazo'), 0, 5)
    if nota_q is None or nota_p is None:
        messages.error(request, 'Informe as duas notas (0 a 5).')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    meta.nota_qualidade = nota_q
    meta.nota_prazo = nota_p
    meta.avaliacao_comentario = (request.POST.get('avaliacao_comentario') or '').strip()
    meta.avaliado_em = timezone.now()
    meta.avaliado_por = request.user
    antes = meta.status
    meta.status = Meta.Status.CONCLUIDA
    meta.save()
    _notify([meta.colaborador], 'Meta avaliada',
            f'Sua meta "{meta.titulo}" foi avaliada: qualidade {nota_q}/5, prazo {nota_p}/5.',
            f'/impulso/metas/{meta.id}/')
    _avisar_criador_superadmin(meta, request.user, antes, [meta.colaborador])

    # Recorrência: a próxima normalmente já saiu na entrega; isto cobre a avaliada sem passar por ela.
    proxima = meta.criar_proxima_ocorrencia()
    if proxima:
        _notify([meta.colaborador], 'Tarefa recorrente reaberta',
                f'"{proxima.titulo}" voltou para o Kanban com prazo '
                f'{proxima.prazo.strftime("%d/%m/%Y")}.',
                f'/impulso/metas/{proxima.id}/')
        messages.success(
            request,
            f'Avaliação registrada. Como a meta é {meta.get_recorrencia_display().lower()}, '
            f'a próxima ocorrência já foi criada com prazo {proxima.prazo.strftime("%d/%m/%Y")}.')
    else:
        messages.success(request, 'Avaliação registrada e meta concluída.')
    return redirect('impulso:meta_detail', meta_id=meta.id)


# Imagem colada (Ctrl+V) no card de anexos: vem de print de tela ou "copiar
# imagem", então só entra imagem e com limite de tamanho.
COLAR_MAX_BYTES = 10 * 1024 * 1024
COLAR_EXTENSOES = ('png', 'jpg', 'jpeg', 'gif', 'webp')


def _erro_da_imagem_colada(arquivo):
    """O que impede a imagem colada de virar anexo — ou None."""
    if arquivo is None:
        return 'Nenhuma imagem chegou. Copie a imagem e cole de novo.'
    extensao = arquivo.name.rsplit('.', 1)[-1].lower() if '.' in arquivo.name else ''
    if not (arquivo.content_type or '').startswith('image/') or extensao not in COLAR_EXTENSOES:
        return 'Aqui só entra imagem (PNG, JPG, GIF ou WEBP).'
    if arquivo.size > COLAR_MAX_BYTES:
        return 'A imagem passa de 10 MB.'
    return None


@require_POST
@impulso_member_required
def meta_add_anexo(request, meta_id):
    meta = get_object_or_404(Meta, id=meta_id)
    # A imagem colada sobe por fetch: responde JSON e a tela troca só a lista.
    por_fetch = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    if not _pode_ver_meta(request.user, meta):
        if por_fetch:
            return JsonResponse({'ok': False, 'error': 'Sem permissão.'}, status=403)
        messages.error(request, 'Sem permissão.')
        return redirect('impulso:metas_kanban')

    titulo = (request.POST.get('titulo') or '').strip()
    url = (request.POST.get('url') or '').strip()
    arquivo = request.FILES.get('arquivo')

    if request.POST.get('colada'):
        erro = _erro_da_imagem_colada(arquivo)
        if erro:
            if por_fetch:
                return JsonResponse({'ok': False, 'error': erro}, status=400)
            messages.error(request, erro)
            return redirect('impulso:meta_detail', meta_id=meta.id)
        # O arquivo é salvo com nome aleatório: sem título, a lista mostraria só isso.
        titulo = titulo or f'Imagem colada em {timezone.localtime():%d/%m/%Y %H:%M}'
        url = ''

    if arquivo:
        anexo = MetaAnexo.objects.create(
            meta=meta, tipo=MetaAnexo.Tipo.ARQUIVO, titulo=titulo,
            arquivo=arquivo, enviado_por=request.user)
        mensagem = 'Arquivo anexado.'
    elif url:
        anexo = MetaAnexo.objects.create(
            meta=meta, tipo=MetaAnexo.Tipo.LINK, titulo=titulo,
            url=url, enviado_por=request.user)
        mensagem = 'Link anexado.'
    else:
        if por_fetch:
            return JsonResponse({'ok': False, 'error': 'Envie um arquivo ou informe um link.'}, status=400)
        messages.error(request, 'Envie um arquivo ou informe um link.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    if por_fetch:
        return JsonResponse({'ok': True, 'id': anexo.id, 'nome': anexo.nome_exibicao, 'mensagem': mensagem})
    messages.success(request, mensagem)
    return redirect('impulso:meta_detail', meta_id=meta.id)


@impulso_member_required
def meta_editar(request, meta_id):
    """Edita título, descrição, prazo e recorrência de uma atividade do Confiar."""
    meta = get_object_or_404(Meta, id=meta_id)
    if not meta.pode_editar(request.user):
        messages.error(request, 'Você não pode editar esta atividade.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    # O prazo foi o combinado na aprovação da ideia: quem o muda é quem
    # gerencia a atividade, não quem a executa.
    gerencia = meta.pode_gerenciar(request.user)
    # Exceção: quem cadastrou a própria atividade e não começou corrige o prazo, dentro do mesmo mês
    # (mudar de mês tiraria a meta da conta do mês sem o gestor decidir).
    corrige_cadastro = not gerencia and meta.dono_corrige_cadastro(request.user)
    manda_no_prazo = gerencia or corrige_cadastro
    # Atividade de quem está em regras_por_usuario.CRIADORES_COM_PRAZO_TRAVADO:
    # a data é a da criação, para todo mundo (recorrência continua editável).
    prazo_travado = meta.prazo_travado
    # E, por cima de tudo, o prazo só é alterado por quem criou a atividade (21/12/2026).
    muda_prazo = manda_no_prazo and meta.pode_mudar_prazo(request.user)

    if request.method == 'POST':
        titulo = (request.POST.get('titulo') or '').strip()
        descricao = (request.POST.get('descricao') or '').strip()
        prazo = (parse_date(request.POST.get('prazo') or '')
                 if muda_prazo else meta.prazo)
        recorrencia = ((request.POST.get('recorrencia') or meta.recorrencia)
                       if manda_no_prazo else meta.recorrencia)

        if not titulo or not prazo:
            messages.error(request, 'Título e prazo são obrigatórios.')
            return redirect('impulso:meta_editar', meta_id=meta.id)
        if corrige_cadastro and meta.vale_pontos and (prazo.year, prazo.month) != (meta.prazo.year, meta.prazo.month):
            messages.error(request, 'Você pode corrigir o prazo dentro do mesmo mês. Para outro mês, fale com o gestor.')
            return redirect('impulso:meta_editar', meta_id=meta.id)
        if recorrencia not in Meta.Recorrencia.values:
            recorrencia = meta.recorrencia
        apenas_dias_uteis = ((recorrencia != Meta.Recorrencia.UNICA
                              and request.POST.get('apenas_dias_uteis') == 'on')
                             if manda_no_prazo else meta.apenas_dias_uteis)
        if not muda_prazo:
            aviso_dia_util = None    # nem o "somente dias úteis" anda com a data de quem não pode mudá-la
        else:
            prazo, aviso_dia_util = _prazo_em_dia_util(prazo, apenas_dias_uteis)

        # O prazo pode ir para trás numa edição — a atividade já existe e às
        # vezes o combinado mudou. O que não pode é nascer vencida, e isso a
        # tela de criação já barra.
        foto, audio, erro_midia = _midia_da_descricao(request)
        if erro_midia:
            messages.error(request, erro_midia)
            return redirect('impulso:meta_editar', meta_id=meta.id)
        prioridade_antes = meta.prioridade
        antes = {'titulo': meta.titulo, 'descricao': meta.descricao, 'prazo': meta.prazo,
                 'midia': (meta.descricao_foto.name, meta.descricao_audio.name)}
        # O arquivo antigo fica no armazenamento: a repetição ou a cópia da meta pode apontar para ele.
        if foto:
            meta.descricao_foto = foto
        elif request.POST.get('tirar_foto') == '1':
            meta.descricao_foto = None
        if audio:
            meta.descricao_audio = audio
        elif request.POST.get('tirar_audio') == '1':
            meta.descricao_audio = None
        meta.titulo = titulo[:200]
        meta.descricao = descricao
        meta.prazo = prazo
        meta.prioridade = _prioridade_do_post(request, meta.prioridade)
        meta.recorrencia = recorrencia
        meta.apenas_dias_uteis = apenas_dias_uteis
        meta.save(update_fields=['titulo', 'descricao', 'prazo', 'prioridade', 'recorrencia',
                                 'apenas_dias_uteis', 'descricao_foto', 'descricao_audio'])
        if aviso_dia_util:
            messages.info(request, aviso_dia_util)

        # Mudança de meta alheia vira comentário: quem toca a atividade não pode
        # descobrir por acaso que o prazo mudou.
        mudou = []
        if antes['titulo'] != meta.titulo:
            mudou.append(f'título: "{antes["titulo"]}" → "{meta.titulo}"')
        if antes['descricao'] != meta.descricao:
            mudou.append('descrição atualizada')
        if antes['midia'] != (meta.descricao_foto.name, meta.descricao_audio.name):
            mudou.append('foto/áudio da descrição atualizados')
        if prioridade_antes != meta.prioridade:
            mudou.append(f'prioridade: {meta.get_prioridade_display()}')
        if antes['prazo'] != meta.prazo:
            mudou.append(f'prazo: {antes["prazo"]:%d/%m/%Y} → {meta.prazo:%d/%m/%Y}')
        if mudou:
            quem = request.user.get_full_name() or request.user.email
            MetaComentario.objects.create(
                meta=meta, autor=request.user,
                mensagem=f'{quem} editou a atividade — ' + '; '.join(mudou))
            # O dono mexendo no texto da própria meta: o gestor fica sabendo.
            avisar = list(meta.responsaveis)
            if meta.gestor_id and meta.gestor not in avisar:
                avisar.append(meta.gestor)
            _notify([u for u in avisar if u.id != request.user.id],
                    'Atividade alterada',
                    f'"{meta.titulo}" foi editada por {quem}.',
                    f'/impulso/metas/{meta.id}/')

        messages.success(request, 'Atividade atualizada.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    return render(request, 'impulso/meta_editar.html', {
        'meta': meta,
        'recorrencias': Meta.Recorrencia.choices,
        'prioridades': Meta.Prioridade.choices,
        'corrige_cadastro': corrige_cadastro,
        'manda_no_prazo': manda_no_prazo,
        'prazo_travado': prazo_travado,
        'muda_prazo': muda_prazo,
        'sou_ponto_focal': meta.e_ponto_focal(request.user),
        'sou_dono_so_texto': not manda_no_prazo and meta.dono_edita_texto(request.user),
        'ideia_de_origem': meta.ideias_originadas.first(),
        'active_tab': 'confiar',
    })


@require_POST
@impulso_member_required
def meta_duplicar(request, meta_id):
    """Cria uma cópia da atividade com os passos e a descrição.

    Copia o que descreve o trabalho — título, descrição, prazo, recorrência,
    responsáveis e o to-do inteiro. Não copia o que é histórico daquela
    execução: status, entrega, avaliação, nota, comentários e anexos. A cópia
    nasce "A fazer" e já aprovada, e a tela abre na edição — duplicar existe
    justamente para mudar alguma coisa antes de valer.

    Quem duplica escolhe para qual colaborador vai a cópia (vem marcado o da
    original). Trocar de colaborador segue a régua de criar meta: da própria
    área entra no Kanban na hora; de outra área vira demanda para o gestor de lá
    aprovar.
    """
    original = get_object_or_404(Meta, id=meta_id)
    if not original.pode_gerenciar(request.user):
        # Sem a edição, quem responde pela atividade ainda pode pedir a cópia:
        # vai para a tela do pedido, que manda para o gestor aprovar.
        if original.pode_solicitar_duplicacao(request.user):
            return redirect('impulso:meta_duplicar_solicitar', meta_id=original.id)
        messages.error(request, 'Você não pode duplicar esta atividade.')
        return redirect('impulso:meta_detail', meta_id=original.id)

    # Para quem vai a cópia. Sem escolha, fica com o colaborador da original — o
    # duplicar de sempre. Uma escolha que não é colaborador do Impulso não vira
    # "o de sempre" calada: a pessoa pediu outra coisa.
    escolhido = _int_or_none(request.POST.get('colaborador'))
    colaborador = original.colaborador
    if escolhido and escolhido != original.colaborador_id:
        colaborador = get_colaboradores().filter(id=escolhido).first()
        if colaborador is None:
            messages.error(request, 'Escolha um colaborador do Impulso para receber a cópia.')
            return redirect('impulso:meta_detail', meta_id=original.id)
    trocou = colaborador.id != original.colaborador_id
    nome = colaborador.get_full_name() or colaborador.email

    # Trocar para gente de OUTRA área segue a trava de criar meta: a cópia vira
    # demanda para o gestor de lá aprovar, e é ele quem fica com a meta.
    gestor = original.gestor
    fora_da_area = False
    if trocou and not get_colaboradores_do_gestor(request.user).filter(id=colaborador.id).exists():
        gestores_da_area = get_gestores_do_setor(colaborador).exclude(id=request.user.id)
        if not gestores_da_area.exists():
            messages.error(
                request,
                f'{nome} é de outra área e não há gestor do Impulso cadastrado nela para aprovar '
                f'a demanda. Fale com o RH para ajustar o cadastro.')
            return redirect('impulso:meta_detail', meta_id=original.id)
        gestor = gestores_da_area.first()
        fora_da_area = True

    titulo = f'Cópia de {original.titulo}'[:200]

    # Prazo no passado viraria card nascendo atrasado; puxa para hoje.
    hoje = timezone.localdate()
    prazo = original.prazo if original.prazo and original.prazo >= hoje else hoje
    prazo, _aviso = _prazo_em_dia_util(prazo, original.apenas_dias_uteis)

    copia = Meta.objects.create(
        gestor=gestor,
        colaborador=colaborador,
        titulo=titulo,
        descricao=original.descricao,
        descricao_foto=original.descricao_foto.name or None,
        descricao_audio=original.descricao_audio.name or None,
        recorrencia=original.recorrencia,
        apenas_dias_uteis=original.apenas_dias_uteis,
        prazo=prazo,
        prioridade=original.prioridade,
        aprovacao=Meta.Aprovacao.PENDENTE if fora_da_area else Meta.Aprovacao.APROVADA,
        solicitada_por=request.user if fora_da_area else None,
        created_by=request.user,
        duplicada_de=original,
    )
    # Quem recebe a cópia não fica também como "outro responsável" nela.
    copia.participantes.set(original.participantes.exclude(id=colaborador.id))

    passos = list(original.itens.order_by('ordem', 'id'))
    if passos:
        MetaItem.objects.bulk_create([
            MetaItem(meta=copia, texto=p.texto, ordem=n, criado_por=request.user)
            for n, p in enumerate(passos)
        ])

    quem = request.user.get_full_name() or request.user.email
    if fora_da_area:
        _notify(list(get_gestores_do_setor(colaborador).exclude(id=request.user.id)),
                'Demanda de outra área para aprovar',
                f'{quem} duplicou "{original.titulo}" para {nome}, da sua área. Aprove ou recuse.',
                f'/impulso/metas/{copia.id}/')
        messages.success(
            request,
            f'{nome} é de outra área — a cópia foi enviada para o gestor da área dele aprovar e '
            f'entra no Kanban depois disso. Ajuste o que precisar e salve.')
    else:
        if trocou:
            _notify([colaborador], 'Nova meta atribuída',
                    f'"{copia.titulo}" foi atribuída a você.',
                    f'/impulso/metas/{copia.id}/')
            if gestor.id != request.user.id:
                # Ele avalia a cópia no fim: não pode descobrir isso só no acompanhamento.
                _notify([gestor], 'Meta criada no seu nome',
                        f'{quem} duplicou "{original.titulo}" para {nome} com você como '
                        f'gestor responsável. A avaliação no fim é sua.',
                        f'/impulso/metas/{copia.id}/')
        messages.success(
            request,
            f'Atividade duplicada com {len(passos)} passo(s)'
            + (f' para {nome}' if trocou else '') + '. Ajuste o que precisar e salve.')
    # Quem duplicou criou a cópia, então pode editá-la (inclusive a pendente).
    return redirect('impulso:meta_editar', meta_id=copia.id)


@impulso_member_required
def meta_duplicar_solicitar(request, meta_id):
    """Quem não edita a atividade pede para duplicá-la; o gestor aprova.

    A cópia nasce PENDENTE, para a própria pessoa, com a descrição, a
    recorrência e os passos do original — e sem os outros participantes: o
    colaborador não põe tarefa no Kanban de ninguém (a mesma regra de criar
    meta). Título, prazo e gestor são escolhidos por quem pede, porque é o que
    muda de uma execução para a outra e ele não pode editar a cópia depois.
    """
    original = get_object_or_404(Meta.objects.select_related('gestor'), id=meta_id)
    if original.pode_gerenciar(request.user):
        # Quem edita duplica direto, sem pedido.
        return redirect('impulso:meta_detail', meta_id=original.id)
    if not original.pode_solicitar_duplicacao(request.user):
        messages.error(request, 'Você não pode duplicar esta atividade.')
        return redirect('impulso:metas_kanban')

    gestores = get_gestores_do_setor(request.user)
    ja_pedida = Meta.objects.filter(duplicada_de=original, solicitada_por=request.user,
                                    aprovacao=Meta.Aprovacao.PENDENTE).first()
    passos = list(original.itens.order_by('ordem', 'id'))
    hoje = timezone.localdate()

    if request.method == 'POST':
        # Um pedido por vez da mesma atividade: segura também o clique duplo.
        if ja_pedida:
            messages.error(request, 'Você já pediu a duplicação desta atividade — '
                                    'aguarde o gestor decidir.')
            return redirect('impulso:meta_detail', meta_id=ja_pedida.id)

        titulo = (request.POST.get('titulo') or '').strip()[:200]
        prazo = parse_date(request.POST.get('prazo') or '')
        gestor = gestores.filter(id=_int_or_none(request.POST.get('gestor'))).first()
        if not titulo or not prazo:
            messages.error(request, 'Informe o título e o prazo da cópia.')
            return redirect('impulso:meta_duplicar_solicitar', meta_id=original.id)
        if prazo < hoje:
            messages.error(request, 'O prazo não pode ser anterior a hoje.')
            return redirect('impulso:meta_duplicar_solicitar', meta_id=original.id)
        if not gestor:
            messages.error(request, 'Escolha um gestor do seu setor.')
            return redirect('impulso:meta_duplicar_solicitar', meta_id=original.id)
        prazo, aviso_dia_util = _prazo_em_dia_util(prazo, original.apenas_dias_uteis)

        copia = Meta.objects.create(
            gestor=gestor, colaborador=request.user, titulo=titulo,
            descricao=original.descricao, recorrencia=original.recorrencia,
            descricao_foto=original.descricao_foto.name or None,
            descricao_audio=original.descricao_audio.name or None,
            apenas_dias_uteis=original.apenas_dias_uteis, prazo=prazo, prioridade=original.prioridade,
            aprovacao=Meta.Aprovacao.PENDENTE, solicitada_por=request.user,
            created_by=request.user, duplicada_de=original,
        )
        if passos:
            MetaItem.objects.bulk_create([
                MetaItem(meta=copia, texto=p.texto, ordem=n, criado_por=request.user)
                for n, p in enumerate(passos)
            ])

        quem = request.user.get_full_name() or request.user.email
        _notify([gestor], 'Pedido de duplicação de meta',
                f'{quem} pediu para duplicar "{original.titulo}" como "{copia.titulo}". '
                f'Aprove ou recuse.',
                f'/impulso/metas/{copia.id}/')
        if aviso_dia_util:
            messages.info(request, aviso_dia_util)
        messages.success(
            request,
            f'Pedido de duplicação enviado para {gestor.get_full_name() or gestor.email}. '
            f'A cópia entra no seu Kanban assim que ele aprovar.')
        return redirect('impulso:meta_detail', meta_id=copia.id)

    return render(request, 'impulso/meta_duplicar_solicitar.html', {
        'original': original,
        'gestores': gestores,
        'gestor_padrao': gestores.filter(id=original.gestor_id).first() or gestores.first(),
        'titulo_sugerido': f'Cópia de {original.titulo}'[:200],
        'prazo_sugerido': original.prazo if original.prazo and original.prazo >= hoje else hoje,
        'hoje': hoje,
        'passos': passos,
        'ja_pedida': ja_pedida,
        'active_tab': 'confiar',
    })


@impulso_member_required
def conteudo_editar(request, conteudo_id):
    """Edita um curso, vídeo ou POP do Conectar.

    O SUPERADMIN e o gestor editam tudo. Quem enviou o POP/vídeo edita o que é
    dele — arquivo, título, descrição e link —, mas não mexe em obrigatoriedade,
    público nem período: o formulário nem mostra, e o POST ignora.
    """
    conteudo = get_object_or_404(ConteudoConectar, id=conteudo_id)
    if not conteudo.pode_editar(request.user):
        messages.error(request, 'Só quem enviou o POP, o SUPERADMIN ou um gestor do Impulso pode editar.')
        return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)
    completa = conteudo.pode_excluir(request.user)

    if request.method == 'POST':
        titulo = (request.POST.get('titulo') or '').strip()
        if not titulo:
            messages.error(request, 'Informe o título.')
            return redirect('impulso:conteudo_editar', conteudo_id=conteudo.id)
        if len((request.POST.get('url') or '').strip()) > LIMITE_DO_LINK:
            messages.error(request, f'O link passa de {LIMITE_DO_LINK} caracteres — encurte (tire os parâmetros de rastreio).')
            return redirect('impulso:conteudo_editar', conteudo_id=conteudo.id)

        grupo = (request.POST.get('grupo') or conteudo.grupo) if completa else conteudo.grupo
        if grupo not in dict(ConteudoConectar.GRUPOS):
            grupo = conteudo.grupo

        novo_arquivo = request.FILES.get('arquivo')
        novo_video = request.FILES.get('video')
        conteudo.tipo = _tipo_do_grupo(
            grupo,
            documento=novo_arquivo or conteudo.documento,
            video=novo_video or conteudo.arquivo_de_video,
            atual=conteudo.tipo)
        conteudo.titulo = titulo[:200]
        conteudo.descricao = (request.POST.get('descricao') or '').strip()
        conteudo.url = (request.POST.get('url') or '').strip()
        if completa:
            conteudo.obrigatorio = bool(request.POST.get('obrigatorio'))
            conteudo.exige_entrega = bool(request.POST.get('exige_entrega'))
            conteudo.inicio = parse_date(request.POST.get('inicio') or '') or None
            conteudo.fim = parse_date(request.POST.get('fim') or '') or None

        # Troca cada anexo e apaga o antigo — deixar os dois ocupa espaço e
        # ninguém volta para o anterior.
        antigos = []
        if novo_arquivo:
            antigos.append(conteudo.arquivo)
            conteudo.arquivo = novo_arquivo
        if novo_video:
            antigos.append(conteudo.video)
            conteudo.video = novo_video
        if request.POST.get('remover_video') and not novo_video:
            antigos.append(conteudo.video)
            conteudo.video = None
        conteudo.save()
        for antigo in antigos:
            if antigo:
                antigo.delete(save=False)

        if completa:
            antes = set(conteudo.obrigatorio_para.values_list('id', flat=True))
            ids = request.POST.getlist('obrigatorio_para')
            escolhidos = get_colaboradores().filter(id__in=ids)
            conteudo.obrigatorio_para.set(escolhidos)
            novos = [u for u in escolhidos if u.id not in antes]
            if novos:
                _notify(novos, f'Novo {conteudo.get_tipo_display().lower()} obrigatório',
                        f'"{conteudo.titulo}" foi atribuído a você.'
                        + (' Anexe a entrega (arquivo ou link) para concluir.'
                           if conteudo.exige_entrega else ''),
                        f'/impulso/conectar/{conteudo.id}/')

        messages.success(request, 'Conteúdo atualizado.')
        return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)

    return render(request, 'impulso/conteudo_form.html', {
        'conteudo': conteudo,
        'is_gestor': is_impulso_manager(request.user),
        'campos_do_gestor': completa,
        'grupos': ConteudoConectar.GRUPOS,
        'colaboradores': _colaboradores_para_atribuir() if completa else None,
        'marcados': set(conteudo.obrigatorio_para.values_list('id', flat=True)),
        'active_tab': 'conectar',
    })


def _pode_mexer_no_anexo(user, anexo):
    """Quem edita ou apaga um anexo.

    Quem anexou mexe no que é seu; o gestor da meta e o superusuário mexem em
    qualquer um, porque respondem pela meta. Colega participante não apaga
    anexo de outro — remover arquivo é irreversível.
    """
    return (user.is_superuser
            or anexo.enviado_por_id == user.id
            or anexo.meta.gestor_id == user.id)


@require_POST
@impulso_member_required
def meta_participantes_editar(request, meta_id):
    """Troca quem mais responde pela meta. Só o gestor dela (ou superusuário).

    A troca vira comentário na meta: entrar e sair de uma responsabilidade é o
    tipo de mudança que ninguém deve descobrir por acaso.
    """
    meta = get_object_or_404(Meta, id=meta_id)
    if not (meta.gestor_id == request.user.id or request.user.is_superuser):
        messages.error(request, 'Apenas o gestor da meta muda os responsáveis.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    antes = set(meta.participantes.values_list('id', flat=True))
    escolhidos = get_colaboradores().filter(
        id__in=request.POST.getlist('participantes')).exclude(id=meta.colaborador_id)
    depois = {u.id for u in escolhidos}

    if antes == depois:
        messages.info(request, 'Nada mudou nos responsáveis.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    meta.participantes.set(escolhidos)

    User = get_user_model()
    entraram = list(User.objects.filter(id__in=depois - antes))
    sairam = list(User.objects.filter(id__in=antes - depois))

    if entraram:
        _notify(entraram, 'Você foi incluído em uma meta',
                f'"{meta.titulo}" também é sua responsabilidade.',
                f'/impulso/metas/{meta.id}/')
    if sairam:
        _notify(sairam, 'Você saiu de uma meta',
                f'Você não é mais responsável por "{meta.titulo}".',
                '/impulso/metas/')

    partes = []
    if entraram:
        partes.append('incluiu ' + ', '.join(u.get_full_name() or u.email for u in entraram))
    if sairam:
        partes.append('removeu ' + ', '.join(u.get_full_name() or u.email for u in sairam))
    MetaComentario.objects.create(
        meta=meta, autor=request.user,
        mensagem='Responsáveis: ' + ' e '.join(partes) + '.')

    messages.success(request, 'Responsáveis atualizados.')
    return redirect('impulso:meta_detail', meta_id=meta.id)


@require_POST
@impulso_member_required
def meta_anexo_editar(request, meta_id, anexo_id):
    """Renomeia o anexo e, se for link, permite corrigir a URL."""
    meta = get_object_or_404(Meta, id=meta_id)
    anexo = get_object_or_404(MetaAnexo, id=anexo_id, meta=meta)

    if not _pode_ver_meta(request.user, meta) or not _pode_mexer_no_anexo(request.user, anexo):
        messages.error(request, 'Você não pode editar este anexo.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    anexo.titulo = (request.POST.get('titulo') or '').strip()[:200]

    if anexo.tipo == MetaAnexo.Tipo.LINK:
        nova_url = (request.POST.get('url') or '').strip()
        if not nova_url:
            messages.error(request, 'O link não pode ficar vazio.')
            return redirect('impulso:meta_detail', meta_id=meta.id)
        anexo.url = nova_url

    # Troca do arquivo: o antigo sai do storage para não virar lixo.
    novo_arquivo = request.FILES.get('arquivo')
    if novo_arquivo and anexo.tipo == MetaAnexo.Tipo.ARQUIVO:
        antigo = anexo.arquivo
        anexo.arquivo = novo_arquivo
        anexo.save()
        if antigo:
            antigo.delete(save=False)
        messages.success(request, 'Arquivo substituído.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    anexo.save()
    messages.success(request, 'Anexo atualizado.')
    return redirect('impulso:meta_detail', meta_id=meta.id)


@require_POST
@impulso_member_required
def meta_anexo_excluir(request, meta_id, anexo_id):
    """Remove o anexo e o arquivo correspondente do storage."""
    meta = get_object_or_404(Meta, id=meta_id)
    anexo = get_object_or_404(MetaAnexo, id=anexo_id, meta=meta)

    if not _pode_ver_meta(request.user, meta) or not _pode_mexer_no_anexo(request.user, anexo):
        messages.error(request, 'Você não pode excluir este anexo.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    nome = anexo.nome_exibicao
    arquivo = anexo.arquivo if anexo.tipo == MetaAnexo.Tipo.ARQUIVO else None
    anexo.delete()
    if arquivo:
        # Só depois de apagar a linha: se o delete do banco falhar, o arquivo
        # continua lá e nada fica órfão pelo contrário.
        arquivo.delete(save=False)

    messages.success(request, f'“{nome}” foi excluído.')
    return redirect('impulso:meta_detail', meta_id=meta.id)


@require_POST
@impulso_member_required
def meta_add_comentario(request, meta_id):
    meta = get_object_or_404(Meta, id=meta_id)
    if not _pode_ver_meta(request.user, meta):
        messages.error(request, 'Sem permissão.')
        return redirect('impulso:metas_kanban')

    mensagem = (request.POST.get('mensagem') or '').strip()
    if mensagem:
        MetaComentario.objects.create(meta=meta, autor=request.user, mensagem=mensagem)
        # Notifica a outra ponta (gestor <-> colaborador).
        destinatarios = []
        if request.user.id != meta.colaborador_id:
            destinatarios.append(meta.colaborador)
        if meta.gestor_id and request.user.id != meta.gestor_id:
            destinatarios.append(meta.gestor)
        if destinatarios:
            _notify(destinatarios, 'Novo comentário em meta',
                    f'{request.user.get_full_name() or request.user.email} comentou em "{meta.titulo}".',
                    f'/impulso/metas/{meta.id}/')
    return redirect('impulso:meta_detail', meta_id=meta.id)


@require_POST
@impulso_member_required
def meta_excluir_comentario(request, comentario_id):
    """Apaga um comentário da tarefa.

    Quem apaga: o autor do comentário, o gestor da meta ou um superusuário.
    Colega nenhum apaga o comentário do outro — num histórico de tarefa isso
    seria reescrever o que a outra pessoa disse.
    """
    comentario = get_object_or_404(
        MetaComentario.objects.select_related('meta'), id=comentario_id)
    meta = comentario.meta

    pode = (request.user.is_superuser
            or comentario.autor_id == request.user.id
            or meta.gestor_id == request.user.id)
    if not pode:
        messages.error(request, 'Você só pode excluir os seus próprios comentários.')
        return redirect('impulso:meta_detail', meta_id=meta.id)

    comentario.delete()
    messages.success(request, 'Comentário excluído.')
    return redirect('impulso:meta_detail', meta_id=meta.id)


@impulso_member_required
def minhas_atividades(request):
    """Próximas atividades e prazos.

    O colaborador vê as dele. O gestor vê as dele e as da equipe — sem isso o
    filtro por nome não teria o que filtrar, e "o que vence essa semana" é
    pergunta de quem acompanha, não só de quem executa.
    """
    gestor = is_impulso_manager(request.user)
    metas = Meta.objects.exclude(status=Meta.Status.CONCLUIDA)
    if gestor:
        equipe = get_colaboradores_do_gestor(request.user).values_list('id', flat=True)
        metas = metas.filter(Q(colaborador=request.user)
                             | Q(colaborador_id__in=list(equipe))
                             | Q(gestor=request.user)).distinct()
    else:
        metas = metas.filter(colaborador=request.user)

    f = filtros_impulso.ler(request)
    metas = filtros_impulso.por(metas, f, ['colaborador', 'gestor'])
    metas = filtros_impulso.por_mes(metas, f, 'prazo')

    context = {
        'metas': metas.select_related('colaborador', 'gestor').order_by('prazo'),
        'hoje': timezone.localdate(),
        'is_gestor': gestor,
        'active_tab': 'confiar',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/minhas_atividades.html', context)


# ---------------------------------------------------------------------------
# CONFIAR — Feedback mensal
# ---------------------------------------------------------------------------
@impulso_member_required
def assiduidade(request):
    """A assiduidade do mês, lida do ponto eletrônico.

    Mostra a conta inteira — dias completos, ajustes usados e o que ainda dá
    para corrigir. O colaborador vê a dele; o gestor vê a equipe, porque
    ajuste vencendo é coisa que alguém precisa cobrar antes de virar perda.
    """
    from .assiduidade_ponto import (LIMITE_AJUSTES_MES, PONTOS_ASSIDUIDADE,
                                    nota_assiduidade_ponto)

    hoje = timezone.localdate()
    mes = _int_or_none(request.GET.get('mes'), 1, 12) or hoje.month
    ano = _int_or_none(request.GET.get('ano'), 2000, 2100) or hoje.year

    def _linha(pessoa):
        resposta = nota_assiduidade_ponto(pessoa, ano, mes)
        if resposta is None:
            return {'pessoa': pessoa, 'sem_ponto': True}
        pontos, maximo, detalhe = resposta
        return {'pessoa': pessoa, 'pontos': pontos, 'maximo': maximo,
                'detalhe': detalhe, 'sem_ponto': False}

    minha = _linha(request.user)

    f = filtros_impulso.ler(request)

    equipe = None
    if is_impulso_manager(request.user) or request.user.is_superuser:
        # A equipe do gestor são os colaboradores dos setores atrelados a ele —
        # todos eles, não só o setor principal. Gestor sem setor cadastrado (e o
        # superadmin) continua vendo a rede inteira, senão a tela nasceria vazia
        # para quem administra o módulo.
        pessoas = filtros_impulso.pessoas(
            get_colaboradores_do_gestor(request.user), f)
        equipe = [_linha(u) for u in pessoas
                  if u.id != request.user.id and u.tangerino_employee_id]
        equipe = [l for l in equipe if not l['sem_ponto']]
        # Quem perdeu ponto aparece primeiro; depois quem está no limite.
        equipe.sort(key=lambda l: (l['pontos'] > 0,
                                   -(l['detalhe'].get('total_ajustes') or 0),
                                   l['pessoa'].first_name))

    return render(request, 'impulso/assiduidade.html', {
        'minha': minha,
        'equipe': equipe,
        'mes': mes, 'ano': ano,
        'hoje': hoje,
        'primeiro_do_mes': date(ano, mes, 1),
        'meses': list(enumerate(
            ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho',
             'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'], start=1)),
        'anos': list(range(hoje.year - 1, hoje.year + 1)),
        'limite_ajustes': LIMITE_AJUSTES_MES,
        'pontos_max': PONTOS_ASSIDUIDADE,
        'is_gestor': is_impulso_manager(request.user),
        'pode_excecao': request.user.is_superuser,
        'excecoes': ExcecaoAssiduidade.objects.filter(
            data__year=ano, data__month=mes).select_related('criado_por'),
        'active_tab': 'confiar',
        **filtros_impulso.contexto(request, f),
    })


@impulso_member_required
@require_POST
def assiduidade_excecao_add(request):
    """Libera o ajuste de um dia. Só o SUPERADMIN.

    Mexe na nota de todo mundo naquele mês, então não passa de superadmin nem
    para gestor do módulo.
    """
    if not request.user.is_superuser:
        messages.error(request, 'Apenas o superadmin cria exceção de assiduidade.')
        return redirect('impulso:assiduidade')

    dia = parse_date((request.POST.get('data') or '').strip())
    motivo = (request.POST.get('motivo') or '').strip()

    if not dia:
        messages.error(request, 'Escolha o dia da exceção.')
        return redirect(_url_assiduidade(request))
    if not motivo:
        # Sem motivo, em três meses ninguém lembra por que o dia foi liberado.
        messages.error(request, 'Escreva o motivo — ele aparece na tela para todo mundo.')
        return redirect(_url_assiduidade(request))

    _, criada = ExcecaoAssiduidade.objects.get_or_create(
        data=dia, defaults={'motivo': motivo[:200], 'criado_por': request.user})
    if criada:
        messages.success(
            request, f'{dia:%d/%m/%Y} virou exceção: o ajuste desse dia deixa de contar.')
    else:
        messages.info(request, f'{dia:%d/%m/%Y} já era uma exceção.')
    return redirect(_url_assiduidade(request, dia))


@impulso_member_required
@require_POST
def assiduidade_excecao_excluir(request, excecao_id):
    """Desfaz a exceção — o ajuste daquele dia volta a contar."""
    if not request.user.is_superuser:
        messages.error(request, 'Apenas o superadmin mexe nas exceções de assiduidade.')
        return redirect('impulso:assiduidade')

    excecao = get_object_or_404(ExcecaoAssiduidade, id=excecao_id)
    dia = excecao.data
    excecao.delete()
    messages.success(request, f'{dia:%d/%m/%Y} deixou de ser exceção — '
                              'o ajuste desse dia volta a contar.')
    return redirect(_url_assiduidade(request, dia))


def _url_assiduidade(request, dia=None):
    """Volta para o mês que a pessoa estava vendo, não para o mês corrente."""
    mes = _int_or_none(request.POST.get('mes') or request.GET.get('mes'), 1, 12)
    ano = _int_or_none(request.POST.get('ano') or request.GET.get('ano'), 2000, 2100)
    if dia is not None and not (mes and ano):
        mes, ano = dia.month, dia.year
    base = reverse('impulso:assiduidade')
    return f'{base}?mes={mes}&ano={ano}' if (mes and ano) else base


@impulso_member_required
def feedback_list(request):
    """Feedbacks do Impulso = os aplicados em /feedback/ (04/12/2026: "os feedbacks aplicados lá contam").

    Antes a lista lia o registro próprio do Impulso (ImpulsoFeedback, vazio), enquanto a pontuação
    já vinha do formulário FM-005 de /feedback/. Agora a lista é o que pontua: cada feedback com a
    nota (0-100), se garante os pontos e por qual caminho — a mesma conta de ``avaliar_feedback``.

    Quem vê o quê: superadmin, a empresa inteira; gestor, os que aplicou e os da equipe;
    colaborador, os que recebeu (sem a nota, como em /feedback/).
    """
    from feedback.models import Feedback as FeedbackFormal

    from .scoring import (FEEDBACK_NOTA_MINIMA, avaliar_feedback, feedback_vale_mais,
                          notas_anteriores, pt)

    user = request.user
    gestor = is_impulso_manager(user)
    tudo = user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'
    so_os_meus = not (tudo or gestor)

    if tudo:
        universo = FeedbackFormal.objects.all()
    elif gestor:
        equipe = list(get_colaboradores_do_gestor(user).values_list('id', flat=True))
        universo = FeedbackFormal.objects.filter(Q(evaluator=user) | Q(evaluatee_id__in=equipe))
    else:
        universo = FeedbackFormal.objects.filter(evaluatee=user)
    feedbacks = universo.select_related('evaluatee', 'evaluator')

    # ── Filtros ─────────────────────────────────────────────────────────────
    colaborador_id = _int_or_none(request.GET.get('colaborador'))
    gestor_id = _int_or_none(request.GET.get('gestor'))
    mes = (request.GET.get('mes') or '').strip()          # 'YYYY-MM'
    situacao = (request.GET.get('situacao') or '').strip()
    busca = (request.GET.get('q') or '').strip()

    if colaborador_id:
        feedbacks = feedbacks.filter(evaluatee_id=colaborador_id)
    if gestor_id and not so_os_meus:
        feedbacks = feedbacks.filter(evaluator_id=gestor_id)
    if mes:
        try:
            ano_f, mes_f = mes.split('-')
            feedbacks = feedbacks.filter(data__year=int(ano_f), data__month=int(mes_f))
        except (ValueError, TypeError):
            mes = ''
    if busca:
        feedbacks = feedbacks.filter(
            Q(evaluatee__first_name__icontains=busca)
            | Q(evaluatee__last_name__icontains=busca)
            | Q(evaluatee__email__icontains=busca)
            | Q(evaluator__first_name__icontains=busca)
            | Q(evaluator__last_name__icontains=busca)
            | Q(pontos_fortes__icontains=busca)
            | Q(oportunidades_melhoria__icontains=busca))

    # (nome `filtro_pessoa` e não `f`: `f` é a variável dos comprehensions abaixo.)
    filtro_pessoa = filtros_impulso.ler(request)
    if filtro_pessoa['setor']:
        feedbacks = filtros_impulso.por(
            feedbacks, {'nome': '', 'setor': filtro_pessoa['setor'], 'ativo': True}, 'evaluatee')

    lista = list(feedbacks.order_by('-data', '-created_at'))

    # ── A conta da pontuação, em lote ───────────────────────────────────────
    anteriores = notas_anteriores(lista)
    for fb in lista:
        fb.avaliacao = avaliar_feedback(fb, anterior=anteriores.get(fb.id))
        fb.conta_no_mes = False
    # Vale um por pessoa e mês — escolhido entre TODOS os dela no mês, não só os filtrados.
    meses_pessoas = {(fb.evaluatee_id, fb.data.year, fb.data.month) for fb in lista}
    escolhido_do_mes = {}
    if meses_pessoas:
        do_mes = [fb for fb in (FeedbackFormal.objects
                                .filter(evaluatee_id__in={m[0] for m in meses_pessoas},
                                        data__gte=min(date(a, m, 1) for _, a, m in meses_pessoas))
                                .order_by('-data', '-created_at'))
                  if (fb.evaluatee_id, fb.data.year, fb.data.month) in meses_pessoas]
        notas_do_mes = notas_anteriores(do_mes)
        for fb in do_mes:
            dados = avaliar_feedback(fb, anterior=notas_do_mes.get(fb.id))
            if dados is None:
                continue
            chave = (fb.evaluatee_id, fb.data.year, fb.data.month)
            atual = escolhido_do_mes.get(chave)
            if feedback_vale_mais(dados, atual[1] if atual else None):
                escolhido_do_mes[chave] = (fb.id, dados)
    for fb in lista:
        escolhido = escolhido_do_mes.get((fb.evaluatee_id, fb.data.year, fb.data.month))
        fb.conta_no_mes = bool(escolhido and escolhido[0] == fb.id)
        fb.pontos = pt('feedback', fb.evaluatee) if (fb.conta_no_mes and fb.avaliacao['atingiu']) else 0

    if situacao == 'garante':
        lista = [fb for fb in lista if fb.avaliacao and fb.avaliacao['atingiu']]
    elif situacao == 'nao_garante':
        lista = [fb for fb in lista if fb.avaliacao and not fb.avaliacao['atingiu']]
    elif situacao == 'sem_nota':
        lista = [fb for fb in lista if fb.avaliacao is None]
    elif situacao == 'conta':
        lista = [fb for fb in lista if fb.conta_no_mes]
    else:
        situacao = ''

    # ── Panorama ────────────────────────────────────────────────────────────
    avaliados = [fb.avaliacao for fb in lista if fb.avaliacao]
    notas = [d['nota'] for d in avaliados]
    resumo = {
        'total': len(lista),
        'pessoas': len({fb.evaluatee_id for fb in lista}),
        'media': round(sum(notas) / len(notas), 1) if notas else None,
        'garantem': sum(1 for d in avaliados if d['atingiu']),
        'nao_garantem': sum(1 for d in avaliados if not d['atingiu']),
        'sem_nota': sum(1 for fb in lista if fb.avaliacao is None),
        'pontos_no_mes': sum(fb.pontos for fb in lista),
        'minimo': FEEDBACK_NOTA_MINIMA,
        'pontos': pt('feedback'),
    }

    context = {
        'feedbacks': lista,
        'resumo': resumo,
        'is_gestor': gestor,
        've_tudo': tudo,
        'so_os_meus': so_os_meus,
        'colaboradores': (User.objects.filter(id__in=universo.values_list('evaluatee_id', flat=True))
                          .order_by('first_name', 'last_name')) if not so_os_meus else None,
        'gestores': (User.objects.filter(id__in=universo.values_list('evaluator_id', flat=True))
                     .order_by('first_name', 'last_name')) if not so_os_meus else None,
        'meses': sorted({d.strftime('%Y-%m') for d in universo.values_list('data', flat=True) if d},
                        reverse=True),
        'f_colaborador': colaborador_id, 'f_gestor': gestor_id,
        'f_mes': mes, 'f_situacao': situacao, 'f_busca': busca,
        'tem_filtro': any([colaborador_id, gestor_id, mes, situacao, busca,
                           filtro_pessoa['setor']]),
        'active_tab': 'confiar',
        **filtros_impulso.contexto(request, filtro_pessoa),
    }
    return render(request, 'impulso/feedback_list.html', context)


@impulso_manager_required
def feedback_create(request):
    if request.method == 'POST':
        colaborador_id = _int_or_none(request.POST.get('colaborador'))
        colaborador = get_colaboradores().filter(id=colaborador_id).first()
        ref = request.POST.get('referencia_mes') or ''  # 'YYYY-MM'
        pontos_fortes = (request.POST.get('pontos_fortes') or '').strip()
        pontos_melhoria = (request.POST.get('pontos_melhoria') or '').strip()
        comentario = (request.POST.get('comentario') or '').strip()

        ref_date = None
        try:
            ano, mes = ref.split('-')
            ref_date = date(int(ano), int(mes), 1)
        except (ValueError, AttributeError):
            ref_date = None

        if not (colaborador and ref_date and pontos_fortes and pontos_melhoria):
            messages.error(request, 'Preencha colaborador, mês, pontos fortes e pontos a melhorar.')
            return redirect('impulso:feedback_create')

        fb = ImpulsoFeedback.objects.create(
            gestor=request.user, colaborador=colaborador, referencia_mes=ref_date,
            pontos_fortes=pontos_fortes, pontos_melhoria=pontos_melhoria,
            comentario=comentario)
        # Resumo IA (best-effort).
        try:
            generate_feedback_summary(fb)
        except Exception:
            pass
        _notify([colaborador], 'Novo feedback mensal',
                f'Você recebeu um feedback referente a {ref_date:%m/%Y}.',
                f'/impulso/feedbacks/{fb.id}/')
        messages.success(request, 'Feedback registrado.')
        return redirect('impulso:feedback_detail', fb_id=fb.id)

    context = {
        'colaboradores': get_colaboradores(),
        'mes_atual': timezone.localdate().strftime('%Y-%m'),
        'active_tab': 'confiar',
    }
    return render(request, 'impulso/feedback_form.html', context)


@impulso_member_required
def feedback_detail(request, fb_id):
    fb = get_object_or_404(
        ImpulsoFeedback.objects.select_related('colaborador', 'gestor'), id=fb_id)
    if not (request.user.is_superuser or fb.gestor_id == request.user.id
            or fb.colaborador_id == request.user.id):
        messages.error(request, 'Você não tem acesso a este feedback.')
        return redirect('impulso:feedback_list')

    # Gera a análise sob demanda sempre que ainda não houver uma.
    #
    # Antes a condição também exigia `not fb.ai_summary_error`: bastava uma
    # falha para o feedback ficar sem análise para sempre, porque toda visita
    # seguinte via o erro gravado e desistia. Agora abrir o feedback é uma nova
    # chance — e a própria geração já tenta várias vezes por dentro.
    ai.garantir_resumo(fb)

    context = {
        'fb': fb,
        'is_gestor_do_fb': fb.gestor_id == request.user.id or request.user.is_superuser,
        'active_tab': 'confiar',
    }
    return render(request, 'impulso/feedback_detail.html', context)


@require_POST
@impulso_manager_required
def feedback_regenerar_ia(request, fb_id):
    fb = get_object_or_404(ImpulsoFeedback, id=fb_id)
    if not (fb.gestor_id == request.user.id or request.user.is_superuser):
        messages.error(request, 'Sem permissão.')
        return redirect('impulso:feedback_detail', fb_id=fb.id)
    try:
        if generate_feedback_summary(fb, force=True):
            fb.refresh_from_db()
            nota = f' Nota da IA: {fb.nota_ia}.' if fb.nota_ia is not None else ''
            messages.success(request, f'Análise da IA atualizada.{nota}')
        else:
            messages.error(
                request,
                f'A IA não respondeu depois de {ai.TENTATIVAS} tentativas. '
                f'Último erro: {fb.ai_summary_error or "desconhecido"}')
    except Exception as exc:
        messages.error(request, f'Não foi possível gerar a análise agora: {exc}')
    return redirect('impulso:feedback_detail', fb_id=fb.id)


# ---------------------------------------------------------------------------
# CONECTAR — Conteúdos (cursos/vídeos/POPs)
# ---------------------------------------------------------------------------
def conteudos_para(user, gestor=False):
    """Conteúdos do CONECTAR que esta pessoa precisa fazer.

    A regra vem do próprio cadastro do conteúdo:

    * ``obrigatorio_para`` com pessoas → aparece só para elas;
    * ``obrigatorio_para`` vazio → vale para toda a equipe, como já dizia o
      texto de ajuda do campo (por isso o vazio continua aparecendo para todos:
      mudar isso sumiria com todo o conteúdo já cadastrado).

    Gestor vê tudo — é quem sobe e acompanha o material dos outros.
    """
    base = ConteudoConectar.objects.filter(ativo=True)
    if gestor:
        return base
    # `criado_por` entra na conta para quem sobe um POP não perder o próprio
    # material de vista quando ele é direcionado a outra pessoa.
    return base.filter(
        Q(obrigatorio_para__isnull=True)
        | Q(obrigatorio_para=user)
        | Q(criado_por=user)
    ).distinct()


def pode_ver_conteudo(user, conteudo):
    """A pessoa foi designada para este conteúdo (ou é gestor)?"""
    if is_impulso_manager(user):
        return True
    if not conteudo.ativo:
        return False
    if conteudo.criado_por_id == user.pk:
        return True
    designados = conteudo.obrigatorio_para.all()
    if not designados:
        return True
    return any(u.pk == user.pk for u in designados)


def _estado_da_conclusao(conclusao):
    """'aprovado' | 'recusado' | 'aguardando' | 'falta_concluir' | 'pendente' — o selo do card."""
    if conclusao is None:
        return 'pendente'
    if conclusao.concluido and conclusao.aprovacao == ConclusaoConteudo.Aprovacao.APROVADA:
        return 'aprovado'
    if conclusao.aprovacao == ConclusaoConteudo.Aprovacao.RECUSADA:
        return 'recusado'
    if conclusao.concluido:
        return 'aguardando'
    # Assistiu o vídeo inteiro ou já anexou e não apertou "Marcar como concluído":
    # para quem fez, isso é "feito" — o card avisa o que falta em vez de "Pendente".
    if conclusao.video_concluido:
        return 'falta_concluir'
    return 'pendente'


def _status_do_card(conteudo, user, filtradas=None):
    """De quem é o status mostrado no card do Conectar, e qual é.

    04/12/2026 ("tem os que a pessoa concluiu aparecendo como pendente"): o card
    mostrava sempre a conclusão de QUEM ESTÁ OLHANDO. O gestor abria um POP que
    a Ana subiu e concluiu — e via "Pendente", porque o gestor não fez. Agora:

    - conteúdo dirigido a outras pessoas (não a quem olha) → status delas;
    - gestor filtrando por nome/setor (``filtradas`` = {id: User}) → status de
      quem o filtro achou entre os destinatários;
    - o resto (é para mim, ou para toda a equipe sem filtro) → o meu status.

    Devolve {'estado', 'quem' (nome de uma pessoa, ou None = eu),
    'total', 'aprovados', 'aguardando'} — total > 1 vira "x/y concluíram".
    """
    designados = {u.pk: u for u in conteudo.obrigatorio_para.all()}
    if filtradas is not None:
        alvos = ({i: u for i, u in designados.items() if i in filtradas} if designados
                 else dict(filtradas))
        if not alvos:
            alvos = designados
    elif designados and user.pk not in designados:
        alvos = designados
    else:
        alvos = None

    if not alvos:
        return {'estado': _estado_da_conclusao(getattr(conteudo, 'minha_conclusao', None)),
                'quem': None, 'total': 1, 'aprovados': 0, 'aguardando': 0}

    por_pessoa = {cc.user_id: cc for cc in conteudo.conclusoes.all() if cc.user_id in alvos}
    estados = [_estado_da_conclusao(por_pessoa.get(i)) for i in alvos]
    if len(alvos) == 1:
        pessoa = next(iter(alvos.values()))
        return {'estado': estados[0], 'quem': pessoa.first_name or pessoa.get_full_name() or pessoa.email,
                'total': 1, 'aprovados': 0, 'aguardando': 0}
    aprovados = estados.count('aprovado')
    aguardando = estados.count('aguardando')
    if aprovados == len(estados):
        estado = 'aprovado'
    elif aprovados or aguardando:
        estado = 'equipe'
    else:
        estado = 'pendente'
    return {'estado': estado, 'quem': None, 'total': len(estados),
            'aprovados': aprovados, 'aguardando': aguardando}


@impulso_member_required
def conectar_list(request):
    user = request.user
    gestor = is_impulso_manager(user)
    conteudos = (conteudos_para(user, gestor)
                 .prefetch_related('conclusoes', 'obrigatorio_para'))

    # Nome e setor aqui procuram POR PESSOA: "o que foi dirigido à Ana", não
    # "o conteúdo chamado Ana". Quem procura conteúdo tem o título na tela.
    f = filtros_impulso.ler(request)
    if f['nome'] or f['setor']:
        # O conteúdo "para toda a equipe" (sem destinatário) também é da pessoa procurada — e conta
        # na pontuação dela. Sem ele aqui, a lista mostrava 3 POPs e o acompanhamento contava 4.
        da_pessoa = set(filtros_impulso.por(conteudos, f, 'obrigatorio_para').values_list('id', flat=True))
        para_todos = set(conteudos.filter(obrigatorio_para__isnull=True).values_list('id', flat=True))
        conteudos = conteudos.filter(id__in=da_pessoa | para_todos)
    # Conteúdo sem período vale sempre e continua aparecendo no mês filtrado —
    # é a maior parte do catálogo, sumir com ele esvaziaria a tela.
    conteudos = filtros_impulso.por_periodo(conteudos, f, 'inicio', 'fim')

    # status de conclusão do usuário atual
    minhas = {c.conteudo_id: c for c in
              ConclusaoConteudo.objects.filter(user=user)}

    # A permissão de excluir é resolvida aqui, uma vez por card: o template não
    # chama método com argumento, e repetir a regra no HTML criaria uma segunda
    # verdade sobre quem pode o quê.
    # Dois grupos, não três: POP e vídeo ensinam a mesma coisa em formatos
    # diferentes, e separá-los fazia a pessoa concluir o PDF sem ver o vídeo.
    grupos = {ConteudoConectar.GRUPO_CURSO: [],
              ConteudoConectar.GRUPO_POP_VIDEO: []}
    # Gestor procurando por pessoa: o card mostra o status de quem foi achado.
    filtradas = None
    if gestor and (f['nome'] or f['setor']):
        filtradas = {u.pk: u for u in filtros_impulso.pessoas(
            get_user_model().objects.filter(is_active=True), f).only('id', 'first_name', 'last_name', 'email')}
    for c in conteudos:
        c.minha_conclusao = minhas.get(c.id)
        c.status_card = _status_do_card(c, user, filtradas)
        c.pode_apagar = c.pode_excluir(user)
        c.editavel = c.pode_apagar or c.pode_editar(user)
        c.impacto = c.impacto_da_exclusao if c.pode_apagar else None
        grupos[c.grupo].append(c)

    # Fila de conferência: o que a equipe marcou como feito e ainda ninguém
    # olhou. É o que faltava para o gestor saber o que está DE FATO concluído —
    # antes, "marcado" e "conferido" eram a mesma coisa na tela.
    a_conferir = []
    if gestor:
        pendentes = (ConclusaoConteudo.objects
                     .filter(concluido=True,
                             aprovacao=ConclusaoConteudo.Aprovacao.PENDENTE)
                     .select_related('user', 'conteudo')
                     .order_by('concluido_em'))
        equipe = set(get_colaboradores_do_gestor(user).values_list('id', flat=True))
        for c in pendentes:
            if not (user.is_superuser or c.user_id in equipe):
                continue
            if not filtros_impulso.combina(c.user, f):
                continue
            if f['inicio'] and not (
                    c.concluido_em and f['inicio'] <= timezone.localtime(
                        c.concluido_em).date() <= f['fim']):
                continue
            a_conferir.append(c)

    # O que o próprio usuário mandou e está esperando (ou foi recusado).
    minhas_aguardando = [c for c in minhas.values() if c.aguardando]
    minhas_recusadas = [c for c in minhas.values()
                        if c.aprovacao == ConclusaoConteudo.Aprovacao.RECUSADA]

    context = {
        'cursos': grupos[ConteudoConectar.GRUPO_CURSO],
        'videos_pops': grupos[ConteudoConectar.GRUPO_POP_VIDEO],
        'is_gestor': gestor,
        'a_conferir': a_conferir,
        'minhas_aguardando': minhas_aguardando,
        'minhas_recusadas': minhas_recusadas,
        'active_tab': 'conectar',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/conectar_list.html', context)


@impulso_member_required
@require_POST
def conclusao_decidir(request, conclusao_id):
    """Gestor aprova ou recusa uma conclusão do Conectar.

    Mesma mecânica do `meta_decidir` do Confiar: quem decide não é quem fez, a
    recusa exige motivo, e a pessoa é avisada nos dois casos — descobrir a
    recusa só no fechamento do mês seria tarde para refazer.
    """
    conclusao = get_object_or_404(
        ConclusaoConteudo.objects.select_related('user', 'conteudo'), id=conclusao_id)
    # O painel de conferência decide sem recarregar a página.
    por_fetch = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    def erro(mensagem, status=400):
        if por_fetch:
            return JsonResponse({'ok': False, 'error': mensagem}, status=status)
        messages.error(request, mensagem)
        return redirect('impulso:conectar_list')

    if not conclusao.pode_decidir(request.user):
        return erro('Você não confere esta conclusão.', 403)

    decisao = request.POST.get('decisao')
    if decisao not in ('aprovar', 'recusar'):
        return erro('Decisão inválida.')

    observacao = (request.POST.get('observacao') or '').strip()
    if decisao == 'recusar' and not observacao:
        return erro('Escreva o motivo da recusa — é o que a pessoa lê '
                    'para corrigir e reenviar.')

    conclusao.aprovacao = (ConclusaoConteudo.Aprovacao.APROVADA if decisao == 'aprovar'
                           else ConclusaoConteudo.Aprovacao.RECUSADA)
    conclusao.observacao = observacao[:2000]
    conclusao.decidida_por = request.user
    conclusao.decidida_em = timezone.now()
    conclusao.save(update_fields=['aprovacao', 'observacao', 'decidida_por', 'decidida_em'])

    titulo = conclusao.conteudo.titulo
    if decisao == 'aprovar':
        _notify([conclusao.user], 'Conteúdo aprovado',
                f'"{titulo}" foi conferido e aprovado. Os pontos valem neste mês.',
                '/impulso/conectar/')
        messages.success(request, f'"{titulo}" aprovado para '
                                  f'{conclusao.user.get_full_name() or conclusao.user.email}.')
    else:
        _notify([conclusao.user], 'Conteúdo recusado',
                f'"{titulo}" não foi aprovado. {observacao} '
                f'Corrija e marque como concluído de novo.',
                '/impulso/conectar/')
        messages.success(request, f'"{titulo}" recusado — a pessoa foi avisada do motivo.')

    if por_fetch:
        return JsonResponse({
            'ok': True,
            'id': conclusao.id,
            'aprovacao': conclusao.aprovacao,
            'rotulo': conclusao.get_aprovacao_display(),
            'decidida_por': (request.user.get_full_name() or request.user.email),
            'decidida_em': timezone.localtime(conclusao.decidida_em).strftime('%d/%m/%Y %H:%M'),
            'observacao': conclusao.observacao,
        })
    return redirect('impulso:conectar_list')


def _separar_anexos(enviados, documento_unico=None, video_unico=None):
    """Divide o que foi enviado em (documento, vídeo, resto).

    O modelo guarda um documento e um vídeo; o resto vira item de entrega.
    ``documento_unico``/``video_unico`` são os campos antigos de um arquivo só,
    que continuam funcionando (formulário do gestor e POST sem JavaScript).
    """
    documento, video, extras = documento_unico, video_unico, []
    for anexo in enviados or []:
        nome = (anexo.name or '').lower()
        e_video = nome.endswith(EntregaConteudo.EXTENSOES_VIDEO)
        if e_video and video is None:
            video = anexo
        elif not e_video and documento is None:
            documento = anexo
        else:
            extras.append(anexo)
    return documento, video, extras


def _marcar_entregue(conteudo, user):
    """A conclusão de ``user`` no conteúdo, entregue e na fila de conferência."""
    conclusao, _ = ConclusaoConteudo.objects.get_or_create(conteudo=conteudo, user=user)
    conclusao.concluido = True
    conclusao.concluido_em = timezone.now()
    conclusao.aprovacao = ConclusaoConteudo.Aprovacao.PENDENTE
    conclusao.decidida_por = None
    conclusao.decidida_em = None
    conclusao.observacao = ''
    conclusao.save()
    return conclusao


def _entregar_o_que_subiu(request, conteudo, extras, parceiros=()):
    """Marca como entregue o que a pessoa acabou de subir para si mesma.

    O material do conteúdo é a própria entrega — não é copiado para outro
    arquivo. O que sobrou dos dois campos do modelo entra como item.

    ``parceiros``: quem fez junto (19/11/2026). Cada um ganha a própria
    conclusão com o mesmo material, e o gestor confere um por um.
    """
    conclusao = _marcar_entregue(conteudo, request.user)
    for anexo in extras:
        EntregaConteudo.objects.create(
            conclusao=conclusao, arquivo=anexo, titulo=(anexo.name or '')[:200])
    for parceiro in parceiros:
        _marcar_entregue(conteudo, parceiro)

    quem = request.user.get_full_name() or request.user.email
    if parceiros:
        _notify(list(parceiros), 'Você foi chamado para um conteúdo do Conectar',
                f'{quem} incluiu você em "{conteudo.titulo}", feito em conjunto. '
                f'A entrega já está na fila de conferência do gestor.',
                f'/impulso/conectar/{conteudo.id}/')
    try:
        avisar = {}
        for pessoa in [request.user, *parceiros]:
            for g in get_gestores_do_setor(pessoa):
                avisar[g.id] = g
        if avisar:
            junto = (f' (junto com {", ".join(p.get_full_name() or p.email for p in parceiros)})'
                     if parceiros else '')
            _notify(list(avisar.values()), 'Entrega aguardando conferência',
                    f'{quem} subiu "{conteudo.titulo}"{junto} e está esperando a sua conferência.',
                    '/impulso/conectar/conferir/')
    except Exception:                                       # aviso nunca derruba
        pass
    return conclusao


def _colaboradores_para_atribuir():
    """Quem pode receber um conteúdo, agrupado por loja na tela.

    Ordenado por setor e nome porque o formulário usa ``{% regroup %}``: sem a
    ordem, a mesma loja apareceria em vários blocos.
    """
    return (get_colaboradores().select_related('sector')
            .order_by('sector__name', 'first_name', 'last_name'))


def _tipo_do_grupo(grupo, documento=None, video=None, atual=None):
    """Traduz o grupo escolhido na tela para o `tipo` guardado no banco.

    O grupo "Vídeo e POP" é um só para quem usa, mas a coluna `tipo` continua
    com os dois valores — a pontuação e os conteúdos já cadastrados dependem
    dela. Com anexo de vídeo e nenhum documento é VIDEO; caso contrário POP.
    Como os dois caem no mesmo grupo em toda parte, a diferença é invisível.
    """
    if grupo == ConteudoConectar.GRUPO_CURSO:
        return ConteudoConectar.Tipo.CURSO
    if documento:
        return ConteudoConectar.Tipo.POP
    if video:
        return ConteudoConectar.Tipo.VIDEO
    if atual and atual != ConteudoConectar.Tipo.CURSO:
        return atual
    return ConteudoConectar.Tipo.POP


def _mes_inteiro(dia):
    """(primeiro, último) dia do mês de ``dia``."""
    import calendar
    return dia.replace(day=1), dia.replace(day=calendar.monthrange(dia.year, dia.month)[1])


@impulso_member_required
def conteudo_create(request):
    """Gestor cria curso ou vídeo/POP; a equipe sobe vídeo/POP."""
    gestor = is_impulso_manager(request.user)
    if request.method == 'POST':
        grupo = request.POST.get('grupo') or ConteudoConectar.GRUPO_POP_VIDEO
        if grupo not in dict(ConteudoConectar.GRUPOS):
            grupo = ConteudoConectar.GRUPO_POP_VIDEO
        if not gestor and grupo != ConteudoConectar.GRUPO_POP_VIDEO:
            messages.error(request, 'A equipe só pode subir POPs e vídeos.')
            return redirect('impulso:conteudo_create')

        titulo = (request.POST.get('titulo') or '').strip()
        if not titulo:
            messages.error(request, 'Informe o título.')
            return redirect('impulso:conteudo_create')
        if len((request.POST.get('url') or '').strip()) > LIMITE_DO_LINK:
            messages.error(request, f'O link passa de {LIMITE_DO_LINK} caracteres — encurte (tire os parâmetros de rastreio).')
            return redirect('impulso:conteudo_create')

        # Quem sobe pode mandar quantos arquivos quiser: o primeiro documento e
        # o primeiro vídeo são o material do conteúdo; o resto vira item da
        # entrega (nada se perde por só haver dois campos no modelo).
        documento, video, extras = _separar_anexos(
            request.FILES.getlist('arquivos'),
            request.FILES.get('arquivo'), request.FILES.get('video'))
        for anexo in [documento, video] + extras:
            problema = _erro_da_entrega(anexo) if anexo else None
            if problema:
                messages.error(request, problema)
                return redirect('impulso:conteudo_create')
        tipo = _tipo_do_grupo(grupo, documento, video)

        inicio = parse_date(request.POST.get('inicio') or '') or None
        fim = parse_date(request.POST.get('fim') or '') or None
        if not gestor:
            # Quem sobe para si mesmo: sai obrigatório, exigindo entrega e com o mês
            # inteiro de período — sem início e fim o vídeo/POP não pontuava em mês
            # nenhum (impulso/scoring.py). O próprio material é a entrega, então
            # precisa vir pelo menos um: documento, vídeo ou link.
            if not (documento or video or extras or (request.POST.get('url') or '').strip()):
                messages.error(request, 'Anexe o documento, o vídeo ou informe o link do que você fez.')
                return redirect('impulso:conteudo_create')
            mes_inicio, mes_fim = _mes_inteiro(timezone.localdate())
            inicio, fim = inicio or mes_inicio, fim or mes_fim
            if fim < inicio:
                messages.error(request, 'O fim do período está antes do início.')
                return redirect('impulso:conteudo_create')

        conteudo = ConteudoConectar.objects.create(
            tipo=tipo, titulo=titulo,
            descricao=(request.POST.get('descricao') or '').strip(),
            url=(request.POST.get('url') or '').strip(),
            arquivo=documento,
            video=video,
            obrigatorio=bool(request.POST.get('obrigatorio')) if gestor else True,
            exige_entrega=bool(request.POST.get('exige_entrega')) if gestor else True,
            inicio=inicio,
            fim=fim,
            criado_por=request.user,
            criado_por_equipe=not gestor,
        )
        if gestor:
            ids = [i for i in (request.POST.getlist('obrigatorio_para') or [])]
            if ids:
                conteudo.obrigatorio_para.set(
                    get_colaboradores().filter(id__in=ids))
                _notify(conteudo.obrigatorio_para.all(),
                        f'Novo {conteudo.get_tipo_display().lower()} obrigatório',
                        f'"{conteudo.titulo}" foi atribuído a você.'
                        + (' Anexe a entrega (arquivo ou link) para concluir.'
                           if conteudo.exige_entrega else ''),
                        f'/impulso/conectar/{conteudo.id}/')
            messages.success(request, 'Conteúdo publicado.')
        else:
            # O colaborador sobe para ele mesmo: o conteúdo já sai atrelado a
            # ele e a entrega entra na fila de conferência na mesma hora. Antes
            # ele subia e ainda precisava abrir o conteúdo para "marcar como
            # concluído" — duas etapas para a mesma coisa.
            # Quem fez junto (19/11/2026): qualquer pessoa do Impulso, como na parceria da meta.
            parceiros = list(_colegas_para_parceria(request.user).filter(
                id__in=[i for i in request.POST.getlist('parceiros') if str(i).isdigit()]))
            conteudo.obrigatorio_para.set([request.user, *parceiros])
            _entregar_o_que_subiu(request, conteudo, extras, parceiros)
            messages.success(request, 'Enviado! Sua entrega está aguardando a conferência do gestor.'
                             + (f' {len(parceiros)} pessoa(s) entraram junto com você.' if parceiros else ''))
        return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)

    periodo_inicio, periodo_fim = _mes_inteiro(timezone.localdate())
    context = {
        'is_gestor': gestor,
        'campos_do_gestor': gestor,
        # O período já vem com o mês inteiro atual (dá para mudar).
        'periodo_inicio': periodo_inicio,
        'periodo_fim': periodo_fim,
        'grupos': ConteudoConectar.GRUPOS,
        'colaboradores': _colaboradores_para_atribuir() if gestor else None,
        # Quem sobe para si chama quem fez junto (qualquer pessoa do Impulso).
        'colegas_parceria': None if gestor else _colegas_para_parceria(request.user),
        'active_tab': 'conectar',
    }
    return render(request, 'impulso/conteudo_form.html', context)


@impulso_member_required
def conteudo_detail(request, conteudo_id):
    conteudo = get_object_or_404(ConteudoConectar, id=conteudo_id)
    # Sumir da lista sem fechar o detalhe seria esconder, não restringir: o
    # endereço do conteúdo é sequencial e fácil de adivinhar.
    if not pode_ver_conteudo(request.user, conteudo):
        messages.error(request, 'Este conteúdo não foi direcionado para você.')
        return redirect('impulso:conectar_list')

    conclusao = ConclusaoConteudo.objects.filter(
        conteudo=conteudo, user=request.user).first()
    gestor = is_impulso_manager(request.user)
    context = {
        'conteudo': conteudo,
        'conclusao': conclusao,
        'meus_itens': conclusao.itens_entregues() if conclusao else [],
        # Item entregue só sai antes de alguém aprovar: depois disso ele é a
        # prova do ponto que já valeu.
        'pode_mexer_na_entrega': bool(conclusao and not conclusao.aprovada),
        'notas_curso': range(ConclusaoConteudo.NOTA_CURSO_MIN, ConclusaoConteudo.NOTA_CURSO_MAX + 1),
        'is_gestor': gestor,
        # O prefetch só entra quando a tabela já existe: no servidor que ainda
        # não rodou o migrate, a consulta derrubaria a tela.
        'conclusoes': (conteudo.conclusoes.select_related('user')
                       .prefetch_related(*(['entregas'] if entregas_disponiveis() else []))
                       if gestor else None),
        'pode_apagar': conteudo.pode_excluir(request.user),
        'pode_editar': conteudo.pode_editar(request.user),
        'impacto': conteudo.impacto_da_exclusao,
        'active_tab': 'conectar',
    }
    return render(request, 'impulso/conteudo_detail.html', context)


@require_POST
@impulso_member_required
def conteudo_excluir(request, conteudo_id):
    """Tira um curso/vídeo/POP do ar de vez.

    Some com as conclusões junto (CASCADE) — e conclusão é ponto do mês de
    quem fez. Por isso a tela mostra o tamanho do estrago antes de perguntar,
    e o aviso vai para quem já tinha concluído.
    """
    conteudo = get_object_or_404(ConteudoConectar, id=conteudo_id)
    if not conteudo.pode_excluir(request.user):
        messages.error(request, 'Só o SUPERADMIN ou um gestor do Impulso pode excluir conteúdo.')
        return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)

    titulo = conteudo.titulo
    impacto = conteudo.impacto_da_exclusao
    concluintes = list(User.objects.filter(
        id__in=conteudo.conclusoes.filter(concluido=True).values_list('user_id', flat=True)))

    conteudo.delete()

    if concluintes:
        _notify(concluintes, 'Conteúdo removido do Conectar',
                f'"{titulo}" foi removido pelo gestor. A conclusão que você tinha '
                f'nele deixa de contar na pontuação do mês.',
                '/impulso/conectar/')

    if impacto['concluidos']:
        messages.warning(
            request,
            f'"{titulo}" excluído. {impacto["concluidos"]} pessoa(s) já tinham concluído — '
            f'a pontuação do mês delas foi recalculada.')
    else:
        messages.success(request, f'"{titulo}" excluído.')
    return redirect('impulso:conectar_list')


@require_POST
@impulso_member_required
def conteudo_progresso_video(request, conteudo_id):
    """Recebe o avanço da reprodução e guarda até onde a pessoa assistiu.

    O navegador avisa a cada poucos segundos. O servidor só aceita avanço
    compatível com o tempo real decorrido: sem isso, bastaria mandar
    "assisti tudo" de uma vez e o vídeo obrigatório viraria enfeite.
    """
    conteudo = get_object_or_404(ConteudoConectar, id=conteudo_id)
    if not pode_ver_conteudo(request.user, conteudo):
        return JsonResponse({'ok': False, 'erro': 'Conteúdo não direcionado para você.'}, status=403)
    if not conteudo.video_reproduzivel:
        return JsonResponse({'ok': False, 'erro': 'Conteúdo não é um vídeo do portal.'}, status=400)

    try:
        posicao = float(request.POST.get('posicao') or 0)
        duracao = float(request.POST.get('duracao') or 0)
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'erro': 'Progresso inválido.'}, status=400)

    conclusao, _ = ConclusaoConteudo.objects.get_or_create(
        conteudo=conteudo, user=request.user)

    agora = timezone.now()
    if duracao > 0:
        conclusao.video_duracao = duracao

    # Quanto tempo real passou desde o último aviso? O avanço não pode ser
    # maior que isso (com folga para latência e para o primeiro aviso).
    if conclusao.video_atualizado_em:
        decorrido = (agora - conclusao.video_atualizado_em).total_seconds()
    else:
        decorrido = 30
    teto = conclusao.video_assistido_ate + max(decorrido * 1.5, 5)

    if posicao > conclusao.video_assistido_ate:
        conclusao.video_assistido_ate = min(posicao, teto)

    alvo = (conclusao.video_duracao or 0) * ConclusaoConteudo.FRACAO_PARA_CONCLUIR
    if alvo and conclusao.video_assistido_ate >= alvo:
        conclusao.video_concluido = True

    conclusao.video_atualizado_em = agora
    conclusao.save(update_fields=['video_assistido_ate', 'video_duracao',
                                  'video_concluido', 'video_atualizado_em'])
    return JsonResponse({
        'ok': True,
        'assistido_ate': round(conclusao.video_assistido_ate, 1),
        'video_concluido': conclusao.video_concluido,
    })


@require_POST
@impulso_member_required
def conteudo_concluir(request, conteudo_id):
    conteudo = get_object_or_404(ConteudoConectar, id=conteudo_id)
    if not pode_ver_conteudo(request.user, conteudo):
        messages.error(request, 'Este conteúdo não foi direcionado para você.')
        return redirect('impulso:conectar_list')

    conclusao, _ = ConclusaoConteudo.objects.get_or_create(
        conteudo=conteudo, user=request.user)

    # Vídeo do portal só conclui depois de assistido — conferido aqui, não só
    # escondendo o botão na tela.
    if conteudo.video_reproduzivel and not conclusao.video_concluido:
        falta = max(0, (conclusao.video_duracao or 0) - conclusao.video_assistido_ate)
        messages.error(
            request,
            'Assista o vídeo até o fim para concluir.'
            + (f' Faltam cerca de {int(falta // 60)}min{int(falta % 60):02d}s.' if falta else ''))
        return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)

    # Curso (04/12/2026): o que aprendeu, o que vai implementar e a nota —
    # conferido antes de gravar qualquer anexo, para o erro não deixar meia entrega.
    relato_curso = None
    if conteudo.tipo == ConteudoConectar.Tipo.CURSO:
        relato_curso, problema = _ler_relato_do_curso(request.POST)
        if problema:
            messages.error(request, problema)
            return redirect(reverse('impulso:conteudo_detail', args=[conteudo.id]) + '#relatoCurso')

    # Anexos mandados no mesmo envio do "concluir" (quem não usa o botão de
    # anexar item a item, ou quem está sem JavaScript).
    novos = request.FILES.getlist('arquivos')
    link = (request.POST.get('url') or '').strip()
    for arquivo in novos[:ENTREGA_MAX_POR_ENVIO]:
        problema = _erro_da_entrega(arquivo)
        if problema:
            messages.error(request, problema)
            return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)
        EntregaConteudo.objects.create(
            conclusao=conclusao, arquivo=arquivo, titulo=(arquivo.name or '')[:200])
    if link:
        EntregaConteudo.objects.create(conclusao=conclusao, url=link)

    # Conteúdo que cobra entrega não fecha na palavra: sem nenhum item anexado,
    # não há o que conferir.
    if conteudo.exige_entrega and not conclusao.tem_entrega:
        messages.error(request, 'Este conteúdo pede entrega: anexe pelo menos um '
                                'arquivo ou link antes de concluir.')
        return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)

    conclusao.concluido = True
    conclusao.concluido_em = timezone.now()
    if relato_curso:
        conclusao.aprendizado = relato_curso['aprendizado']
        conclusao.aplicacao = relato_curso['aplicacao']
        conclusao.nota_curso = relato_curso['nota_curso']
    certificado = request.FILES.get('certificado')
    if certificado:
        conclusao.certificado = certificado

    # Reenvio depois de recusa volta para a fila: sem isso, quem foi recusado
    # ficaria recusado para sempre, mesmo tendo corrigido.
    conclusao.aprovacao = ConclusaoConteudo.Aprovacao.PENDENTE
    conclusao.decidida_por = None
    conclusao.decidida_em = None
    conclusao.observacao = ''
    conclusao.save()

    # Avisa quem confere: fila que ninguém sabe que encheu não é fila.
    try:
        gestores = get_gestores_do_setor(request.user)
        if gestores.exists():
            _notify(list(gestores), 'Conteúdo aguardando conferência',
                    f'{request.user.get_full_name() or request.user.email} concluiu '
                    f'"{conteudo.titulo}". Confira para os pontos valerem.',
                    '/impulso/conectar/')
    except Exception:                                       # aviso nunca derruba
        pass

    messages.success(request, 'Conteúdo marcado como concluído. '
                              'Os pontos entram quando o gestor conferir.')
    return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)


def _ler_relato_do_curso(dados):
    """({'aprendizado', 'aplicacao', 'nota_curso'}, None) ou (None, mensagem de erro)."""
    minimo = ConclusaoConteudo.MINIMO_RELATO_CURSO
    aprendizado = (dados.get('aprendizado') or '').strip()[:4000]
    aplicacao = (dados.get('aplicacao') or '').strip()[:4000]
    if len(aprendizado) < minimo:
        return None, f'Conte o que você aprendeu no curso (pelo menos {minimo} caracteres).'
    if len(aplicacao) < minimo:
        return None, f'Conte o que vai implementar no dia a dia (pelo menos {minimo} caracteres).'
    bruto = (dados.get('nota_curso') or '').strip()
    try:
        nota = int(bruto)
    except ValueError:
        return None, 'Dê uma nota de 0 a 10 para o curso.'
    if not ConclusaoConteudo.NOTA_CURSO_MIN <= nota <= ConclusaoConteudo.NOTA_CURSO_MAX:
        return None, 'Dê uma nota de 0 a 10 para o curso.'
    return {'aprendizado': aprendizado, 'aplicacao': aplicacao, 'nota_curso': nota}, None


@impulso_member_required
def conectar_conferir(request):
    """Painel de quem confere: quem fez, como fez — e quem ainda não fez.

    A fila antiga vivia espremida no topo do catálogo e cada decisão
    recarregava a página inteira. Aqui a conferência é a tela: as entregas
    aparecem com prévia (imagem e vídeo abrem na hora), a decisão vai por
    fetch, e uma segunda aba mostra a cobertura por conteúdo — quem recebeu,
    quem entregou e quem está devendo.
    """
    user = request.user
    if not is_impulso_manager(user):
        messages.error(request, 'A conferência é dos gestores do Impulso.')
        return redirect('impulso:conectar_list')

    equipe = get_colaboradores_do_gestor(user)
    equipe_ids = set(equipe.values_list('id', flat=True))

    conclusoes = (ConclusaoConteudo.objects
                  .filter(concluido=True)
                  .select_related('user', 'user__sector', 'conteudo', 'decidida_por')
                  .prefetch_related(*(['entregas'] if entregas_disponiveis() else []))
                  .order_by('-concluido_em'))
    if not user.is_superuser:
        conclusoes = conclusoes.filter(user_id__in=equipe_ids)

    linhas = []
    for c in conclusoes:
        pessoa = c.user
        itens = c.itens_entregues()
        linhas.append({
            'id': c.id,
            'pessoa': pessoa.get_full_name() or pessoa.email,
            'iniciais': (f"{(pessoa.first_name or '')[:1]}{(pessoa.last_name or '')[:1]}"
                         .strip().upper() or (pessoa.email or '?')[:1].upper()),
            'loja': getattr(pessoa.sector, 'name', '') or '',
            'conteudo': c.conteudo.titulo,
            'conteudo_id': c.conteudo_id,
            'rotulo': c.conteudo.rotulo,
            'quando': c.concluido_em,
            'status': c.aprovacao,
            'observacao': c.observacao,
            'decidida_por': (c.decidida_por.get_full_name() or c.decidida_por.email)
                            if c.decidida_por else '',
            'decidida_em': c.decidida_em,
            'itens': itens,
            'pode_decidir': c.pode_decidir(user),
            'video_ok': c.video_concluido,
            # Curso: o relato e a nota entram na conferência (04/12/2026).
            'relato': c if (c.conteudo.tipo == ConteudoConectar.Tipo.CURSO and c.aprendizado) else None,
        })

    # ── Cobertura por conteúdo: o outro lado da mesma pergunta ──────────────
    # "Quem fez" só faz sentido ao lado de "quem não fez": sem isto o gestor vê
    # a fila esvaziar e não percebe quem nunca entregou.
    conteudos = (ConteudoConectar.objects.filter(ativo=True)
                 .prefetch_related('obrigatorio_para', 'conclusoes__user')
                 .order_by('titulo'))
    cobertura = []
    for conteudo in conteudos:
        dirigido = [u for u in conteudo.obrigatorio_para.all()
                    if user.is_superuser or u.id in equipe_ids]
        para_todos = not conteudo.obrigatorio_para.all()
        alvo = list(equipe) if para_todos else dirigido
        if not alvo:
            continue
        feitas = {c.user_id: c for c in conteudo.conclusoes.all() if c.concluido}
        entregaram = [u for u in alvo if u.id in feitas]
        faltam = [u for u in alvo if u.id not in feitas]
        aprovadas = sum(1 for u in entregaram
                        if feitas[u.id].aprovacao == ConclusaoConteudo.Aprovacao.APROVADA)
        cobertura.append({
            'id': conteudo.id,
            'titulo': conteudo.titulo,
            'rotulo': conteudo.rotulo,
            'exige_entrega': conteudo.exige_entrega,
            'para_todos': para_todos,
            'alvo': len(alvo),
            'entregaram': len(entregaram),
            'aprovadas': aprovadas,
            'aguardando': sum(1 for u in entregaram
                              if feitas[u.id].aprovacao == ConclusaoConteudo.Aprovacao.PENDENTE),
            'faltam': faltam,
            'percentual': round(100 * len(entregaram) / len(alvo)) if alvo else 0,
        })
    cobertura.sort(key=lambda c: (c['percentual'], -len(c['faltam'])))

    aguardando = [l for l in linhas if l['status'] == ConclusaoConteudo.Aprovacao.PENDENTE]
    context = {
        'linhas': linhas,
        'cobertura': cobertura,
        'total_aguardando': len(aguardando),
        'total_aprovadas': sum(1 for l in linhas
                               if l['status'] == ConclusaoConteudo.Aprovacao.APROVADA),
        'total_recusadas': sum(1 for l in linhas
                               if l['status'] == ConclusaoConteudo.Aprovacao.RECUSADA),
        'total_devendo': sum(len(c['faltam']) for c in cobertura),
        'conteudo_options': sorted({l['conteudo'] for l in linhas}),
        'loja_options': sorted({l['loja'] for l in linhas if l['loja']}),
        'active_tab': 'conectar',
    }
    return render(request, 'impulso/conectar_conferir.html', context)


# ── Entregas do Conectar ───────────────────────────────────────────────────
# A entrega é o que a pessoa mostra de que fez: certificado, foto, vídeo,
# planilha, link. Cabe mais de um, de formatos diferentes.
# 300 MB desde 22/12/2026 (era 100). Pedido: "Aumente o limite de Envio de video para 300MB".
ENTREGA_MAX_BYTES = 300 * 1024 * 1024
ENTREGA_MAX_POR_ENVIO = 20


def _erro_da_entrega(arquivo):
    """O que impede este arquivo de virar entrega — ou None."""
    if not arquivo.name:
        return 'Arquivo sem nome.'
    if arquivo.size <= 0:
        return f'"{arquivo.name}" chegou vazio.'
    if arquivo.size > ENTREGA_MAX_BYTES:
        return (f'"{arquivo.name}" tem {arquivo.size / 1024 / 1024:.0f} MB — o limite '
                f'por arquivo é {ENTREGA_MAX_BYTES // 1024 // 1024} MB.')
    return None


def _entrega_json(entrega):
    return {'id': entrega.id, 'nome': entrega.nome, 'especie': entrega.especie,
            'link': entrega.link}


@require_POST
@impulso_member_required
def entrega_add(request, conteudo_id):
    """Anexa à própria entrega: vários arquivos de uma vez e/ou um link.

    Sobe por fetch (a tela troca só a lista) e também funciona sem JavaScript,
    caindo no redirect com mensagem.
    """
    por_fetch = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    conteudo = get_object_or_404(ConteudoConectar, id=conteudo_id)

    def erro(mensagem, status=400):
        if por_fetch:
            return JsonResponse({'ok': False, 'error': mensagem}, status=status)
        messages.error(request, mensagem)
        return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)

    if not pode_ver_conteudo(request.user, conteudo):
        return erro('Este conteúdo não foi direcionado para você.', 403)

    conclusao, _ = ConclusaoConteudo.objects.get_or_create(
        conteudo=conteudo, user=request.user)
    # Depois de aprovada, a entrega é a prova do ponto que já valeu: mexer nela
    # mudaria o que o gestor conferiu.
    if conclusao.aprovada:
        return erro('Esta entrega já foi aprovada. Fale com quem conferiu para reabrir.')

    arquivos = request.FILES.getlist('arquivos') or request.FILES.getlist('arquivo')
    url = (request.POST.get('url') or '').strip()
    descricao = (request.POST.get('titulo') or '').strip()[:200]

    if not arquivos and not url:
        return erro('Escolha um arquivo ou informe um link.')
    if len(arquivos) > ENTREGA_MAX_POR_ENVIO:
        return erro(f'Envie até {ENTREGA_MAX_POR_ENVIO} arquivos por vez.')
    for arquivo in arquivos:
        problema = _erro_da_entrega(arquivo)
        if problema:
            return erro(problema)

    criadas = []
    for arquivo in arquivos:
        criadas.append(EntregaConteudo.objects.create(
            conclusao=conclusao, arquivo=arquivo,
            # O arquivo é guardado com nome de uuid; sem isto a lista mostraria
            # o uuid para quem entregou e para quem confere.
            titulo=descricao or (arquivo.name or '')[:200]))
    if url:
        criadas.append(EntregaConteudo.objects.create(
            conclusao=conclusao, url=url, titulo=descricao))

    # Reenvio depois de recusa volta para a fila — quem corrigiu precisa ser
    # conferido de novo, senão a recusa vira definitiva.
    if conclusao.concluido and conclusao.aprovacao == ConclusaoConteudo.Aprovacao.RECUSADA:
        conclusao.aprovacao = ConclusaoConteudo.Aprovacao.PENDENTE
        conclusao.decidida_por = None
        conclusao.decidida_em = None
        conclusao.save(update_fields=['aprovacao', 'decidida_por', 'decidida_em'])

    if por_fetch:
        return JsonResponse({'ok': True, 'itens': [_entrega_json(e) for e in criadas],
                             'total': len(conclusao.itens_entregues()),
                             'concluido': conclusao.concluido})
    messages.success(request, f'{len(criadas)} item(ns) anexado(s) à sua entrega.')
    return redirect('impulso:conteudo_detail', conteudo_id=conteudo.id)


@require_POST
@impulso_member_required
def entrega_remover(request, entrega_id):
    """Tira um item da própria entrega, enquanto ela não foi aprovada."""
    por_fetch = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    entrega = get_object_or_404(
        EntregaConteudo.objects.select_related('conclusao'), id=entrega_id)
    conteudo_id = entrega.conclusao.conteudo_id

    if not entrega.pode_remover(request.user):
        if por_fetch:
            return JsonResponse({'ok': False, 'error': 'Você não pode remover este item.'},
                                status=403)
        messages.error(request, 'Você não pode remover este item.')
        return redirect('impulso:conteudo_detail', conteudo_id=conteudo_id)

    if entrega.arquivo:
        entrega.arquivo.delete(save=False)       # tira do storage, não só do banco
    entrega.delete()

    if por_fetch:
        return JsonResponse({'ok': True})
    messages.success(request, 'Item removido da entrega.')
    return redirect('impulso:conteudo_detail', conteudo_id=conteudo_id)


# ---------------------------------------------------------------------------
# CONECTAR — Projeto Foco
# ---------------------------------------------------------------------------
@impulso_member_or_superadmin_required
def projeto_foco_list(request):
    user = request.user
    gestor = is_impulso_manager(user)
    if gestor:
        projetos = ProjetoFoco.objects.all()
    else:
        projetos = ProjetoFoco.objects.filter(membros=user, ativo=True)

    # Achar o projeto pelo nome de quem está nele: é assim que o gestor procura
    # ("o projeto do Lucas"), não pelo título, que ele nem sempre lembra.
    f = filtros_impulso.ler(request)
    projetos = filtros_impulso.por(projetos, f, 'membros')
    # O mês do projeto é o das tarefas dele: um projeto que corre de março a
    # maio precisa aparecer nos três meses, não só no que foi criado. Tarefa
    # entregue no mês também traz o projeto — é onde ela pontua.
    if f['inicio']:
        projetos = projetos.filter(
            Q(tarefas__prazo__gte=f['inicio'], tarefas__prazo__lte=f['fim'])
            | Q(tarefas__concluida_em__date__gte=f['inicio'],
                tarefas__concluida_em__date__lte=f['fim'])
            | Q(criado_em__date__gte=f['inicio'], criado_em__date__lte=f['fim'])
        ).distinct()

    # A fila de aprovação não entra no filtro de mês: conclusão esperando
    # decisão é tarefa de quem abre a tela, e escondê-la porque o filtro está
    # em outro mês é o jeito mais fácil de deixar um projeto parado.
    a_aprovar = []
    if e_superadmin(user):
        a_aprovar = list(ProjetoFoco.objects
                         .filter(concluido=True,
                                 aprovacao=ProjetoFoco.Aprovacao.PENDENTE)
                         .select_related('concluido_por')
                         .order_by('concluido_em'))

    context = {
        'projetos': projetos.prefetch_related('membros', 'tarefas').distinct(),
        'is_gestor': gestor,
        'a_aprovar': a_aprovar,
        'active_tab': 'conectar',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/projeto_list.html', context)


@impulso_manager_required
def projeto_foco_create(request):
    if request.method == 'POST':
        nome = (request.POST.get('nome') or '').strip()
        if not nome:
            messages.error(request, 'Informe o nome do projeto.')
            return redirect('impulso:projeto_foco_create')
        projeto = ProjetoFoco.objects.create(
            nome=nome, descricao=(request.POST.get('descricao') or '').strip(),
            criado_por=request.user)
        ids = request.POST.getlist('membros')
        if ids:
            membros = get_colaboradores().filter(id__in=ids)
            projeto.membros.set(membros)
            _notify(membros, 'Adicionado a projeto foco',
                    f'Você faz parte do projeto "{projeto.nome}".',
                    f'/impulso/conectar/projetos/{projeto.id}/')
        messages.success(request, 'Projeto foco criado.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)

    context = {
        'colaboradores': get_colaboradores(),
        'active_tab': 'conectar',
    }
    return render(request, 'impulso/projeto_form.html', context)


@impulso_manager_required
def projeto_foco_edit(request, projeto_id):
    """Altera nome, descrição e equipe do projeto foco.

    Quem sai da equipe perde as tarefas do projeto? Não: as tarefas ficam,
    porque são histórico de trabalho feito. O que muda é quem passa a ver o
    projeto e a receber tarefas novas.
    """
    projeto = get_object_or_404(ProjetoFoco, id=projeto_id)

    if request.method == 'POST':
        nome = (request.POST.get('nome') or '').strip()
        if not nome:
            messages.error(request, 'Informe o nome do projeto.')
            return redirect('impulso:projeto_foco_edit', projeto_id=projeto.id)

        projeto.nome = nome
        projeto.descricao = (request.POST.get('descricao') or '').strip()
        projeto.ativo = request.POST.get('ativo') == 'on'
        projeto.save(update_fields=['nome', 'descricao', 'ativo'])

        antes = set(projeto.membros.values_list('id', flat=True))
        ids = request.POST.getlist('membros')
        novos_membros = get_colaboradores().filter(id__in=ids)
        projeto.membros.set(novos_membros)
        depois = {u.id for u in novos_membros}

        # Só avisa quem entrou agora — quem já estava não precisa de aviso.
        entraram = [u for u in novos_membros if u.id not in antes]
        if entraram:
            _notify(entraram, 'Adicionado a projeto foco',
                    f'Você faz parte do projeto "{projeto.nome}".',
                    f'/impulso/conectar/projetos/{projeto.id}/')
        sairam = antes - depois
        if sairam:
            from django.contrib.auth import get_user_model
            _notify(list(get_user_model().objects.filter(id__in=sairam)),
                    'Removido de projeto foco',
                    f'Você não faz mais parte do projeto "{projeto.nome}".',
                    '/impulso/conectar/projetos/')

        messages.success(request, 'Projeto atualizado.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)

    return render(request, 'impulso/projeto_form.html', {
        'projeto': projeto,
        'colaboradores': get_colaboradores(),
        'membros_ids': set(projeto.membros.values_list('id', flat=True)),
        'active_tab': 'conectar',
    })


@impulso_member_or_superadmin_required
def projeto_foco_detail(request, projeto_id):
    projeto = get_object_or_404(ProjetoFoco, id=projeto_id)
    gestor = is_impulso_manager(request.user)
    # O SUPERADMIN abre qualquer projeto: é dele a decisão sobre a conclusão, e
    # é para cá que aponta o aviso que ele recebe.
    if not (gestor or e_superadmin(request.user)
            or projeto.membros.filter(id=request.user.id).exists()):
        messages.error(request, 'Você não faz parte deste projeto.')
        return redirect('impulso:projeto_foco_list')

    # Quem decide a conclusão precisa ver o que foi entregue — por isso o
    # SUPERADMIN enxerga a lista inteira, mesmo sem ser gestor. Mexer no status
    # continua sendo do gestor e do responsável (tarefa_update_status).
    ve_todas_tarefas = gestor or e_superadmin(request.user)
    tarefas = projeto.tarefas.select_related('responsavel')
    if not ve_todas_tarefas:
        # Membro vê apenas as tarefas destinadas a ele.
        tarefas = tarefas.filter(responsavel=request.user)

    anexos = list(projeto.anexos.select_related('enviado_por'))
    for a in anexos:
        a.pode_apagar = a.pode_mexer(request.user)

    membros = list(projeto.membros.all())
    ids_equipe = {m.id for m in membros}
    tarefas = list(tarefas)
    for tarefa in tarefas:
        # Quem saiu da equipe continua dono da tarefa: o formulário precisa
        # mostrá-lo, senão salvar outra coisa tiraria o responsável sem aviso.
        tarefa.responsavel_fora_da_equipe = bool(
            tarefa.responsavel_id and tarefa.responsavel_id not in ids_equipe)

    feitas, total_tarefas = projeto.progresso_tarefas
    context = {
        'projeto': projeto,
        'tarefas': tarefas,
        'is_gestor': gestor,
        'pode_editar_tarefas': ve_todas_tarefas,
        'membros': membros,
        'anexos': anexos,
        'status_choices': TarefaProjeto.Status.choices,
        'tarefas_feitas': feitas,
        'tarefas_total': total_tarefas,
        'tudo_entregue': projeto.tudo_entregue,
        'pode_decidir': projeto.pode_decidir(request.user),
        've_todas_tarefas': ve_todas_tarefas,
        'active_tab': 'conectar',
    }
    return render(request, 'impulso/projeto_detail.html', context)


def _pode_ver_projeto(user, projeto):
    """Quem abre o projeto: gestor do Impulso ou membro dele."""
    return (is_impulso_manager(user)
            or projeto.membros.filter(id=user.id).exists())


@require_POST
@impulso_member_required
def projeto_anexo_add(request, projeto_id):
    """Anexa arquivo ou link ao projeto foco.

    Quem participa do projeto anexa: o material do projeto é de quem toca o
    projeto, não só de quem o criou.
    """
    projeto = get_object_or_404(ProjetoFoco, id=projeto_id)
    if not _pode_ver_projeto(request.user, projeto):
        messages.error(request, 'Você não faz parte deste projeto.')
        return redirect('impulso:projeto_foco_list')

    titulo = (request.POST.get('titulo') or '').strip()[:200]
    url = (request.POST.get('url') or '').strip()
    arquivo = request.FILES.get('arquivo')

    if arquivo:
        ProjetoAnexo.objects.create(
            projeto=projeto, tipo=ProjetoAnexo.Tipo.ARQUIVO, titulo=titulo,
            arquivo=arquivo, enviado_por=request.user)
        messages.success(request, 'Arquivo anexado ao projeto.')
    elif url:
        ProjetoAnexo.objects.create(
            projeto=projeto, tipo=ProjetoAnexo.Tipo.LINK, titulo=titulo,
            url=url[:200], enviado_por=request.user)
        messages.success(request, 'Link anexado ao projeto.')
    else:
        messages.error(request, 'Envie um arquivo ou informe um link.')
    return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)


@require_POST
@impulso_member_required
def projeto_anexo_excluir(request, projeto_id, anexo_id):
    """Remove o anexo e o arquivo correspondente do storage."""
    projeto = get_object_or_404(ProjetoFoco, id=projeto_id)
    anexo = get_object_or_404(ProjetoAnexo, id=anexo_id, projeto=projeto)

    if not _pode_ver_projeto(request.user, projeto) or not anexo.pode_mexer(request.user):
        messages.error(request, 'Você não pode excluir este anexo.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)

    nome = anexo.nome_exibicao
    arquivo = anexo.arquivo if anexo.tipo == ProjetoAnexo.Tipo.ARQUIVO else None
    anexo.delete()
    if arquivo:
        # Só depois de apagar a linha: se o banco falhar, o arquivo continua
        # lá e nada fica órfão pelo contrário.
        arquivo.delete(save=False)

    messages.success(request, f'“{nome}” foi excluído.')
    return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)


@require_POST
@impulso_manager_required
def projeto_foco_concluir(request, projeto_id):
    """Encerra (ou reabre) um projeto foco.

    É aqui que sai a segunda metade dos pontos do Projeto FOCO: entregar a
    própria tarefa vale metade, o projeto sair vale a outra. Por isso a
    conclusão é um ato de quem responde pelo projeto, e não uma dedução de
    "todas as tarefas concluídas" — a última tarefa marcada por engano não
    pode fechar o projeto e pagar todo mundo.
    """
    projeto = get_object_or_404(ProjetoFoco, id=projeto_id)
    reabrir = bool(request.POST.get('reabrir'))

    if reabrir:
        if not projeto.concluido:
            messages.info(request, 'Este projeto não está concluído.')
            return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)
        aprovada = projeto.pagou_conclusao
        projeto.concluido = False
        projeto.concluido_em = None
        projeto.concluido_por = None
        # Reabrir zera a conferência: quando for concluído de novo, é uma
        # entrega nova, e ela volta para a mesa do SUPERADMIN.
        projeto.aprovacao = ProjetoFoco.Aprovacao.PENDENTE
        projeto.decidida_por = None
        projeto.decidida_em = None
        projeto.observacao = ''
        projeto.save(update_fields=['concluido', 'concluido_em', 'concluido_por',
                                    'aprovacao', 'decidida_por', 'decidida_em', 'observacao'])
        messages.warning(
            request,
            f'"{projeto.nome}" foi reaberto' + (
                ' — os pontos pela conclusão saem da pontuação do mês '
                'de quem tem tarefa nele.' if aprovada
                else ' — a conclusão que estava esperando aprovação foi cancelada.'))
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)

    if projeto.concluido:
        messages.info(request, 'Este projeto já está concluído.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)

    projeto.concluido = True
    projeto.concluido_em = timezone.now()
    projeto.concluido_por = request.user
    # Conclusão reenviada depois de uma reprovação recomeça limpa: o motivo
    # antigo ficaria na tela falando de uma entrega que já foi corrigida.
    projeto.aprovacao = ProjetoFoco.Aprovacao.PENDENTE
    projeto.decidida_por = None
    projeto.decidida_em = None
    projeto.observacao = ''
    projeto.save(update_fields=['concluido', 'concluido_em', 'concluido_por',
                                'aprovacao', 'decidida_por', 'decidida_em', 'observacao'])

    # Ninguém da equipe é avisado agora: os pontos só entram quando o
    # SUPERADMIN aprovar, e avisar antes faria a nota "subir" duas vezes na
    # cabeça de quem lê. Quem recebe o aviso é quem tem a decisão na mão.
    decisores = list(get_superadmins())
    if decisores:
        _notify(decisores, 'Conclusão de projeto para aprovar',
                f'"{projeto.nome}" foi concluído por '
                f'{request.user.get_full_name() or request.user.email} e espera '
                f'sua aprovação.',
                f'/impulso/conectar/projetos/{projeto.id}/')

    messages.success(
        request,
        f'"{projeto.nome}" foi enviado para aprovação — a metade dos pontos pela '
        f'conclusão entra quando um SUPERADMIN aprovar.')
    return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)


@require_POST
@impulso_member_or_superadmin_required
def projeto_foco_decidir(request, projeto_id):
    """SUPERADMIN aprova, aprova parcialmente ou reprova a conclusão de um projeto foco.

    Mesma mecânica do `conclusao_decidir` do Conectar: quem decide não é quem
    entregou, a reprovação exige motivo e quem precisa saber é avisado. A
    diferença é o alcance — aqui a decisão mexe na pontuação do mês de todo
    mundo que tem tarefa no projeto, por isso ela é do SUPERADMIN.
    """
    projeto = get_object_or_404(
        ProjetoFoco.objects.select_related('concluido_por', 'criado_por'), id=projeto_id)

    if not projeto.pode_decidir(request.user):
        messages.error(request, 'Você não aprova a conclusão deste projeto.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)

    decisao = request.POST.get('decisao')
    if decisao not in ('aprovar', 'parcial', 'reprovar'):
        messages.error(request, 'Decisão inválida.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)

    observacao = (request.POST.get('observacao') or '').strip()
    if decisao == 'reprovar' and not observacao:
        messages.error(request, 'Escreva o motivo da reprovação — é o que o gestor '
                                'lê para corrigir e concluir de novo.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)
    if decisao == 'parcial' and not observacao:
        messages.error(request, 'Escreva o motivo da aprovação parcial — é o que explica '
                                'à equipe por que a conclusão valeu só metade.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)

    envolvidos = list(User.objects.filter(
        id__in=projeto.tarefas.exclude(responsavel__isnull=True)
                             .values_list('responsavel_id', flat=True)))
    projeto.observacao = observacao[:2000]
    projeto.decidida_por = request.user
    projeto.decidida_em = timezone.now()
    campos = ['aprovacao', 'observacao', 'decidida_por', 'decidida_em']

    if decisao == 'aprovar':
        projeto.aprovacao = ProjetoFoco.Aprovacao.APROVADA
        projeto.save(update_fields=campos)
        # Só agora os pontos existem — é este o aviso que explica a nota.
        if envolvidos:
            _notify(envolvidos, 'Projeto foco concluído',
                    f'"{projeto.nome}" foi concluído e aprovado. A metade dos pontos '
                    f'do Projeto FOCO pela conclusão entra na sua pontuação do mês.',
                    f'/impulso/conectar/projetos/{projeto.id}/')
        messages.success(
            request,
            f'"{projeto.nome}" aprovado — {len(envolvidos)} pessoa(s) recebem a '
            f'metade dos pontos pela conclusão.')
    elif decisao == 'parcial':
        # O projeto fica encerrado: o que foi entregue foi aceito, só que vale menos.
        projeto.aprovacao = ProjetoFoco.Aprovacao.PARCIAL
        projeto.save(update_fields=campos)
        avisar = {u.id: u for u in envolvidos}
        avisar.update({u.id: u for u in (projeto.concluido_por, projeto.criado_por)
                       if u and u.id != request.user.id})
        if avisar:
            _notify(list(avisar.values()), 'Projeto foco aprovado parcialmente',
                    f'A conclusão de "{projeto.nome}" foi aprovada parcialmente: só metade '
                    f'dos pontos pela conclusão entra na pontuação do mês. {observacao}',
                    f'/impulso/conectar/projetos/{projeto.id}/')
        messages.success(
            request,
            f'"{projeto.nome}" aprovado parcialmente — {len(envolvidos)} pessoa(s) recebem '
            f'metade dos pontos pela conclusão.')
    else:
        # Reprovar devolve o projeto para "em andamento": dizer "concluído" na
        # tela de quem tem tarefa nele, sem os pontos, seria a pior das duas
        # informações. O que foi entregue continua entregue; o projeto é que
        # ainda não fechou.
        projeto.aprovacao = ProjetoFoco.Aprovacao.RECUSADA
        projeto.concluido = False
        projeto.save(update_fields=campos + ['concluido'])
        avisar = [u for u in ({projeto.concluido_por} | {projeto.criado_por})
                  if u and u.id != request.user.id]
        if avisar:
            _notify(avisar, 'Conclusão de projeto reprovada',
                    f'A conclusão de "{projeto.nome}" não foi aprovada. {observacao} '
                    f'Corrija e conclua de novo.',
                    f'/impulso/conectar/projetos/{projeto.id}/')
        messages.success(request, f'Conclusão de "{projeto.nome}" reprovada — o projeto '
                                  'voltou a ficar em andamento'
                                  + (' e o gestor foi avisado.' if avisar else '.'))
    return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)


@require_POST
@impulso_manager_required
def tarefa_create(request, projeto_id):
    projeto = get_object_or_404(ProjetoFoco, id=projeto_id)
    titulo = (request.POST.get('titulo') or '').strip()
    if not titulo:
        messages.error(request, 'Informe o título da tarefa.')
        return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)
    responsavel_id = _int_or_none(request.POST.get('responsavel'))
    responsavel = projeto.membros.filter(id=responsavel_id).first()
    tarefa = TarefaProjeto.objects.create(
        projeto=projeto, titulo=titulo,
        descricao=(request.POST.get('descricao') or '').strip(),
        responsavel=responsavel,
        prazo=parse_date(request.POST.get('prazo') or '') or None,
        criado_por=request.user)
    if responsavel:
        _notify([responsavel], 'Nova tarefa em projeto foco',
                f'"{tarefa.titulo}" foi atribuída a você em {projeto.nome}.',
                f'/impulso/conectar/projetos/{projeto.id}/')
    messages.success(request, 'Tarefa adicionada.')
    return redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)


@require_POST
@impulso_member_or_superadmin_required
def tarefa_edit(request, tarefa_id):
    """Edita a tarefa inteira: título, descrição, quem faz, prazo e status (gestor e SUPERADMIN).

    Trocar quem faz leva a tarefa — e os pontos dela — para a outra pessoa; as
    duas são avisadas. A data da entrega só muda se o status mudar
    (``TarefaProjeto.save``).
    """
    tarefa = get_object_or_404(
        TarefaProjeto.objects.select_related('projeto', 'responsavel'), id=tarefa_id)
    projeto = tarefa.projeto
    destino = redirect('impulso:projeto_foco_detail', projeto_id=projeto.id)
    if not (is_impulso_manager(request.user) or e_superadmin(request.user)):
        messages.error(request, 'Sem permissão para editar esta tarefa.')
        return destino

    titulo = (request.POST.get('titulo') or '').strip()[:200]
    if not titulo:
        messages.error(request, 'Informe o título da tarefa. Nada foi alterado.')
        return destino
    status = request.POST.get('status') or tarefa.status
    if status not in TarefaProjeto.Status.values:
        messages.error(request, 'Status inválido. Nada foi alterado.')
        return destino
    prazo_bruto = (request.POST.get('prazo') or '').strip()
    try:
        prazo = parse_date(prazo_bruto) if prazo_bruto else None
    except ValueError:
        prazo = None
    if prazo_bruto and prazo is None:
        messages.error(request, 'Prazo inválido. Nada foi alterado.')
        return destino

    anterior = tarefa.responsavel
    responsavel = None
    responsavel_bruto = (request.POST.get('responsavel') or '').strip()
    if responsavel_bruto:
        if anterior and responsavel_bruto == str(anterior.id):
            responsavel = anterior          # continua com quem está, mesmo que tenha saído da equipe
        else:
            responsavel = projeto.membros.filter(id=_int_or_none(responsavel_bruto)).first()
            if responsavel is None:
                messages.error(request, 'Escolha alguém da equipe do projeto. Nada foi alterado.')
                return destino

    novos = {'titulo': titulo, 'descricao': (request.POST.get('descricao') or '').strip(),
             'responsavel': responsavel, 'prazo': prazo, 'status': status}
    mudou = [c for c, v in novos.items() if getattr(tarefa, c) != v]
    if not mudou:
        messages.info(request, 'Nada mudou na tarefa.')
        return destino
    for campo in mudou:
        setattr(tarefa, campo, novos[campo])
    tarefa.save(update_fields=mudou)

    link = f'/impulso/conectar/projetos/{projeto.id}/'
    if 'responsavel' in mudou:
        if responsavel and responsavel != request.user:
            _notify([responsavel], 'Nova tarefa em projeto foco',
                    f'"{tarefa.titulo}" foi atribuída a você em {projeto.nome}.', link)
        if anterior and anterior != request.user:
            _notify([anterior], 'Tarefa de projeto foco repassada',
                    f'"{tarefa.titulo}", em {projeto.nome}, não está mais com você.', link)
    elif responsavel and responsavel != request.user:
        _notify([responsavel], 'Tarefa de projeto foco alterada',
                f'"{tarefa.titulo}", em {projeto.nome}, foi alterada. Confira os detalhes e o prazo.', link)
    messages.success(request, 'Tarefa atualizada.')
    return destino


@require_POST
@impulso_member_required
def tarefa_update_status(request, tarefa_id):
    tarefa = get_object_or_404(TarefaProjeto.objects.select_related('projeto'), id=tarefa_id)
    gestor = is_impulso_manager(request.user)
    if not (gestor or tarefa.responsavel_id == request.user.id):
        messages.error(request, 'Sem permissão para alterar esta tarefa.')
        return redirect('impulso:projeto_foco_detail', projeto_id=tarefa.projeto_id)
    novo = request.POST.get('status') or ''
    if novo in TarefaProjeto.Status.values:
        tarefa.status = novo
        tarefa.save(update_fields=['status'])
        messages.success(request, 'Status da tarefa atualizado.')
    destino = request.POST.get('next') or ''
    if destino == 'minhas':
        return redirect('impulso:minhas_tarefas')
    return redirect('impulso:projeto_foco_detail', projeto_id=tarefa.projeto_id)


@impulso_member_required
def minhas_tarefas(request):
    """Tarefas dos projetos foco.

    Cada um vê as suas; o gestor vê também as da equipe, senão o filtro por
    nome não teria o que filtrar e ninguém saberia o que está parado com quem.
    """
    gestor = is_impulso_manager(request.user)
    tarefas = TarefaProjeto.objects.all()
    if gestor:
        equipe = list(get_colaboradores_do_gestor(request.user)
                      .values_list('id', flat=True))
        tarefas = tarefas.filter(Q(responsavel=request.user)
                                 | Q(responsavel_id__in=equipe)).distinct()
    else:
        tarefas = tarefas.filter(responsavel=request.user)

    f = filtros_impulso.ler(request)
    tarefas = filtros_impulso.por(tarefas, f, 'responsavel')
    if f['inicio']:
        # As do mês são as que contam na pontuação dele: entregues no mês, ou
        # pendentes com prazo no mês.
        feita_no_mes, devida_no_mes = filtros_de_tarefa_do_mes(f['inicio'], f['fim'])
        tarefas = tarefas.filter(feita_no_mes | devida_no_mes)

    context = {
        'tarefas': tarefas.select_related('projeto', 'responsavel')
                          .order_by('status', 'prazo'),
        'is_gestor': gestor,
        'active_tab': 'conectar',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/minhas_tarefas.html', context)


# ---------------------------------------------------------------------------
# INOVAR — Ideias
# ---------------------------------------------------------------------------
@guardiao_usa_o_inovar_de_la
@impulso_member_required
def inovar_list(request):
    """Ideias: cada um vê as suas; o gestor avalia sem saber de quem é.

    O colaborador nunca vê ideia de outro. O gestor precisa ver o conteúdo
    para aprovar — mas não a autoria: assim a avaliação é da ideia, não de
    quem escreveu. O nome só aparece na própria ideia de quem está olhando.
    """
    user = request.user
    gestor = is_impulso_manager(user)
    # Liberado em /impulso/inovar/adm/: além de ver as ideias, vê de quem são.
    ve_autoria = AcessoAutoriaIdeia.pode_ver(user)
    if gestor or ve_autoria:
        ideias = ideias_do_impulso()
    else:
        # Quem foi incluído na ideia também precisa vê-la: é dela que vêm os
        # pontos dele. Sem isso, a pessoa ganharia a nota sem saber por quê.
        ideias = Ideia.objects.filter(Q(autor=user) | Q(participantes=user)).distinct()

    # Mês sim, nome não: filtrar as ideias por período é útil e não diz nada
    # sobre quem escreveu. Um campo de nome aqui entregaria a autoria.
    f = filtros_impulso.ler(request)
    ideias = filtros_impulso.por_mes(ideias, f, 'criado_em__date')

    # Filtros da própria tela. Status e impacto não dizem nada sobre quem
    # escreveu — por isso podem existir aqui, enquanto busca por nome não pode.
    status_filtro = (request.GET.get('status') or '').strip().upper()
    if status_filtro in Ideia.Status.values:
        ideias = ideias.filter(status=status_filtro)
    impacto = (request.GET.get('impacto') or '').strip()
    if impacto:
        ideias = ideias.filter(setor_impacto__icontains=impacto)
    tipo_filtro = (request.GET.get('tipo') or '').strip().upper()
    if tipo_filtro in Ideia.Tipo.values:
        ideias = ideias.filter(tipo=tipo_filtro)
    else:
        tipo_filtro = ''
    pendentes_primeiro = (request.GET.get('ordem') or '') == 'antigas'
    ideias = ideias.order_by('criado_em' if pendentes_primeiro else '-criado_em')

    lista = list(ideias.select_related('autor').prefetch_related('participantes', 'anexos'))
    ids_participando = set()
    for ideia in lista:
        equipe = list(ideia.participantes.all())
        # O nome aparece quando a ideia é de quem está vendo — ou quando a
        # pessoa foi liberada para ver a autoria.
        ideia.mostrar_autor = (ideia.autor_id == user.id)
        ideia.autor_visivel = ideia.autor if (ve_autoria and not ideia.mostrar_autor) else None
        ideia.sou_participante = any(p.id == user.id for p in equipe)
        # A autoria fica escondida do gestor de propósito — os nomes de quem
        # participou seguem a mesma regra, senão a anonimidade cairia por aí.
        ideia.equipe_visivel = equipe if (ideia.mostrar_autor or ve_autoria) else []
        if ideia.sou_participante:
            ids_participando.add(ideia.id)

    # O que este gestor já escolheu e ainda não aplicou volta preenchido.
    guardados = _rascunhos_validos(request.user) if gestor else []
    na_lista = {i.id for i in lista}
    context = {
        'rascunhos': {r.ideia_id: {'decisao': r.decisao, 'resposta': r.resposta, 'executor': r.executor_id,
                                   'prazo': r.prazo.isoformat() if r.prazo else ''}
                      for r in guardados if r.ideia_id in na_lista},
        'rascunhos_fora': sum(1 for r in guardados if r.ideia_id not in na_lista),
        'ideias': lista,
        'is_gestor': gestor,
        've_autoria': ve_autoria,
        'status_choices': Ideia.Status.choices,
        # Aprovar exige escolher quem executa e até quando.
        'colaboradores': get_colaboradores() if gestor else None,
        'hoje': timezone.localdate(),
        'active_tab': 'inovar',
        'status_filtro': status_filtro,
        'impacto_filtro': impacto,
        'tipo_filtro': tipo_filtro,
        'tipos': Ideia.Tipo.choices,
        'ordem_filtro': 'antigas' if pendentes_primeiro else '',
        'filtro_ativo': bool(status_filtro or impacto or tipo_filtro or pendentes_primeiro),
        # Os setores de impacto que já foram usados, para escolher em vez de
        # digitar — o campo é livre e cada um escreve de um jeito.
        'impactos': sorted({(i.setor_impacto or '').strip()
                            for i in lista if (i.setor_impacto or '').strip()}),
        'nao_decididas': sum(1 for i in lista if i.status == Ideia.Status.NOVA),
        **filtros_impulso.contexto_mes(request, f),
    }
    return render(request, 'impulso/inovar_list.html', context)


@impulso_member_or_superadmin_required
def inovar_adm(request):
    """Tela escondida: quem pode ver de quem é cada ideia.

    Não sai em menu nenhum e não tem link em lugar nenhum — quem não é
    SUPERADMIN recebe 404, e não "sem permissão": uma tela escondida que diz
    "você não pode" deixa de estar escondida.

    A ideia é avaliada sem autor; aqui o SUPERADMIN abre a autoria para uma
    pessoa de cada vez, dizendo por quê, e a lista mostra quem liberou e
    quando — tirar o acesso é um clique.
    """
    if not e_superadmin(request.user):
        raise Http404

    def _numero(campo):
        """Id vindo do formulário — vazio ou torto não pode virar erro 500."""
        valor = (request.POST.get(campo) or '').strip()
        return int(valor) if valor.isdigit() else 0

    if request.method == 'POST':
        if request.POST.get('acao') == 'remover':
            acesso = (AcessoAutoriaIdeia.objects.filter(pk=_numero('acesso'))
                      .select_related('user').first())
            if acesso:
                nome = acesso.user.full_name or acesso.user.get_username()
                acesso.delete()
                messages.success(request, f'{nome} não vê mais de quem são as ideias.')
            else:
                messages.error(request, 'Esse acesso já não existe.')
            return redirect('impulso:inovar_adm')

        pessoa = User.objects.filter(pk=_numero('pessoa'), is_active=True).first()
        if not pessoa:
            messages.error(request, 'Escolha uma pessoa ativa.')
            return redirect('impulso:inovar_adm')
        if e_superadmin(pessoa):
            messages.info(request, f'{pessoa.full_name} já vê a autoria por ser SUPERADMIN.')
            return redirect('impulso:inovar_adm')
        acesso, criado = AcessoAutoriaIdeia.objects.update_or_create(
            user=pessoa,
            defaults={'motivo': (request.POST.get('motivo') or '').strip()[:200],
                      'liberado_por': request.user})
        messages.success(request, (
            f'{pessoa.full_name} passa a ver de quem é cada ideia.' if criado
            else f'Acesso de {pessoa.full_name} atualizado.'))
        return redirect('impulso:inovar_adm')

    acessos = (AcessoAutoriaIdeia.objects
               .select_related('user', 'user__sector', 'liberado_por')
               .order_by('user__first_name', 'user__last_name'))
    liberados = {a.user_id for a in acessos}
    return render(request, 'impulso/inovar_adm.html', {
        'acessos': acessos,
        'pessoas': (User.objects.filter(is_active=True).select_related('sector')
                    .exclude(id__in=liberados).order_by('first_name', 'last_name')),
        'total_ideias': Ideia.objects.count(),
        'autores': Ideia.objects.values('autor_id').distinct().count(),
        'active_tab': 'inovar',
    })


def _participantes_da_ideia(request, autor):
    """Quem mais assina a ideia, dentro do limite.

    Devolve (pessoas, erro). O autor sai da lista mesmo se vier marcado: ele já
    pontua como autor, e contá-lo de novo gastaria uma das três vagas à toa.
    """
    escolhidos = get_colaboradores().filter(
        id__in=request.POST.getlist('participantes')).exclude(id=autor.id)

    if escolhidos.count() > Ideia.MAX_PARTICIPANTES:
        return None, (f'Escolha no máximo {Ideia.MAX_PARTICIPANTES} pessoas além de você. '
                      'O limite existe para a ideia ter donos claros.')
    return list(escolhidos), ''


def _campos_da_ideia(request, atual=None):
    """Lê o formulário da ideia. Devolve (campos, erro).

    Sem `tipo` no POST, a edição mantém o tipo atual: o assistente edita só o
    texto, e um projeto não pode virar melhoria contínua por omissão.
    """
    tipo = (request.POST.get('tipo') or '').strip().upper()
    if tipo not in Ideia.Tipo.values:
        tipo = atual.tipo if atual is not None else Ideia.Tipo.MELHORIA
    campos = {
        'tipo': tipo,
        'descricao': (request.POST.get('descricao') or '').strip(),
        'setor_impacto': (request.POST.get('setor_impacto') or '').strip(),
        'motivo': (request.POST.get('motivo') or '').strip(),
        'como_funciona_hoje': '',
        'como_deveria_ser': '',
    }
    projeto = tipo == Ideia.Tipo.PROJETO
    if projeto:
        for campo in ('como_funciona_hoje', 'como_deveria_ser'):
            valor = request.POST.get(campo)
            if valor is None and atual is not None:
                valor = getattr(atual, campo)
            campos[campo] = (valor or '').strip()

    if not (campos['descricao'] and campos['setor_impacto'] and campos['motivo']):
        return None, ('Preencha o resumo do projeto, o setor de impacto e o motivo.' if projeto
                      else 'Preencha a ideia, o setor de impacto e o motivo.')
    if projeto and not (campos['como_funciona_hoje'] and campos['como_deveria_ser']):
        return None, 'Projeto precisa dizer como funciona hoje e como deveria ser.'
    return campos, ''


def _form_da_ideia(request, ideia, autor, escolhidos_ids):
    """O formulário da ideia — novo, edição ou de volta com o que foi digitado.

    Quando a validação recusa, a tela volta preenchida em vez de redirecionar:
    o projeto pede quatro textos, e perder tudo por um campo vazio desanima
    justamente quem se deu ao trabalho de detalhar.
    """
    return render(request, 'impulso/ideia_form.html', {
        'ideia': ideia,
        'active_tab': 'inovar',
        'candidatos': get_colaboradores().exclude(id=autor.id),
        'escolhidos_ids': escolhidos_ids,
        'max_participantes': Ideia.MAX_PARTICIPANTES,
        'tipos': Ideia.Tipo.choices,
    })


def _ideia_com_o_digitado(campos_post, ideia=None):
    """Uma Ideia (não salva) com o que veio no POST, para devolver o formulário."""
    rascunho = ideia or Ideia()
    for campo in ('descricao', 'setor_impacto', 'motivo', 'como_funciona_hoje', 'como_deveria_ser'):
        setattr(rascunho, campo, (campos_post.get(campo) or '').strip())
    tipo = (campos_post.get('tipo') or '').strip().upper()
    if tipo in Ideia.Tipo.values:
        rascunho.tipo = tipo
    return rascunho


ANEXOS_POR_IDEIA = 5
ANEXO_IDEIA_MAX = 25 * 1024 * 1024
ANEXO_IDEIA_TIPOS = ('pdf', 'doc', 'docx', 'xls', 'xlsx', 'csv', 'ppt', 'pptx', 'txt', 'jpg', 'jpeg', 'png', 'webp', 'gif', 'mp4', 'zip')


def _erro_dos_anexos_da_ideia(request, ja_tem=0):
    arquivos = request.FILES.getlist('anexos')
    if ja_tem + len(arquivos) > ANEXOS_POR_IDEIA:
        return f'Cada ideia aceita até {ANEXOS_POR_IDEIA} arquivos.'
    for arquivo in arquivos:
        if arquivo.name.rsplit('.', 1)[-1].lower() not in ANEXO_IDEIA_TIPOS:
            return f'"{arquivo.name}": esse tipo de arquivo não é aceito.'
        if arquivo.size > ANEXO_IDEIA_MAX:
            return f'"{arquivo.name}" tem {arquivo.size / 1024 / 1024:.1f} MB; o limite é 25 MB.'
    return ''


def _guardar_anexos_da_ideia(request, ideia):
    for arquivo in request.FILES.getlist('anexos'):
        IdeiaAnexo.objects.create(ideia=ideia, arquivo=arquivo, nome=arquivo.name[:200])


def _escolhidos_no_post(request):
    return [int(i) for i in request.POST.getlist('participantes') if str(i).isdigit()]


@guardiao_usa_o_inovar_de_la
@impulso_member_required
def ideia_create(request):
    if request.method == 'POST':
        campos, erro = _campos_da_ideia(request)
        # O limite é conferido no servidor, não só escondendo caixas na tela:
        # um POST direto passaria por cima do contador do formulário.
        participantes, erro_pessoas = (None, '') if erro else _participantes_da_ideia(request, request.user)
        if erro or erro_pessoas:
            messages.error(request, erro or erro_pessoas)
            return _form_da_ideia(request, _ideia_com_o_digitado(request.POST), request.user,
                                  _escolhidos_no_post(request))

        erro_anexo = _erro_dos_anexos_da_ideia(request)
        if erro_anexo:
            messages.error(request, erro_anexo)
            return _form_da_ideia(request, _ideia_com_o_digitado(request.POST), request.user,
                                  _escolhidos_no_post(request))

        ideia = Ideia.objects.create(autor=request.user, **campos)
        _guardar_anexos_da_ideia(request, ideia)

        if participantes:
            ideia.participantes.set(participantes)
            _notify(participantes, 'Você entrou em uma ideia',
                    f'{request.user.get_full_name() or request.user.email} incluiu você na ideia '
                    f'sobre "{ideia.setor_impacto}". Ela conta pontos para você também.',
                    '/impulso/inovar/')

        messages.success(
            request,
            ('Projeto enviado. Obrigado por inovar!' if ideia.e_projeto else 'Ideia enviada. Obrigado por inovar!')
            + (f' {len(participantes)} pessoa(s) incluída(s).' if participantes else ''))
        return redirect('impulso:inovar_list')

    return _form_da_ideia(request, None, request.user, [])


@guardiao_usa_o_inovar_de_la
@impulso_member_required
def ideia_edit(request, ideia_id):
    """O autor edita a própria ideia enquanto ela não foi decidida."""
    ideia = get_object_or_404(Ideia, id=ideia_id)

    if ideia.autor_id != request.user.id and not request.user.is_superuser:
        messages.error(request, 'Você só pode editar as suas próprias ideias.')
        return redirect('impulso:inovar_list')
    if not ideia.editavel:
        messages.error(
            request,
            f'Esta ideia já foi {ideia.get_status_display().lower()} e não pode mais ser editada.')
        return redirect('impulso:inovar_list')

    if request.method == 'POST':
        campos, erro = _campos_da_ideia(request, atual=ideia)
        participantes, erro_pessoas = (None, '') if erro else _participantes_da_ideia(request, ideia.autor)
        if erro or erro_pessoas:
            messages.error(request, erro or erro_pessoas)
            # Sem salvar: a instância só carrega o digitado de volta para a tela.
            return _form_da_ideia(request, _ideia_com_o_digitado(request.POST, ideia), ideia.autor,
                                  _escolhidos_no_post(request))

        ideia.anexos.filter(id__in=[int(i) for i in request.POST.getlist('tirar_anexo') if i.isdigit()]).delete()
        erro_anexo = _erro_dos_anexos_da_ideia(request, ja_tem=ideia.anexos.count())
        if erro_anexo:
            messages.error(request, erro_anexo)
            return _form_da_ideia(request, _ideia_com_o_digitado(request.POST, ideia), ideia.autor,
                                  _escolhidos_no_post(request))

        for campo, valor in campos.items():
            setattr(ideia, campo, valor)
        ideia.save(update_fields=list(campos) + ['atualizado_em'])
        _guardar_anexos_da_ideia(request, ideia)

        # Avisa só quem entrou agora: quem já estava não precisa de outro aviso.
        antes = set(ideia.participantes.values_list('id', flat=True))
        ideia.participantes.set(participantes)
        novos = [p for p in participantes if p.id not in antes]
        if novos:
            _notify(novos, 'Você entrou em uma ideia',
                    f'{ideia.autor.get_full_name() or ideia.autor.email} incluiu você na ideia '
                    f'sobre "{ideia.setor_impacto}". Ela conta pontos para você também.',
                    '/impulso/inovar/')

        messages.success(request, 'Ideia atualizada.')
        return redirect('impulso:inovar_list')

    return _form_da_ideia(request, ideia, ideia.autor,
                          list(ideia.participantes.values_list('id', flat=True)))


@require_POST
@impulso_manager_required
def ideia_update_status(request, ideia_id):
    """Decide a ideia e, quando aprovada, abre a atividade de quem vai executar.

    Aprovar era só trocar um rótulo: a ideia virava "Aprovada" e morria ali.
    Agora a aprovação nomeia **executor e prazo**, e a ideia entra no Kanban do
    Confiar como atividade dele — já aprovada, porque quem decidiu foi o gestor.
    """
    ideia = get_object_or_404(Ideia, id=ideia_id)
    novo = request.POST.get('status') or ''
    if novo in Ideia.Status.values:
        ideia.status = novo
    ideia.resposta_gestor = (request.POST.get('resposta_gestor') or '').strip()

    aprovando = ideia.status == Ideia.Status.APROVADA
    executor = get_colaboradores().filter(
        id=_int_or_none(request.POST.get('executor'))).first()
    prazo = parse_date(request.POST.get('prazo') or '') or None

    if aprovando:
        # As duas coisas juntas: executor sem prazo é intenção, prazo sem
        # executor é lembrete. A tela pede as duas, o servidor confere.
        if not executor or not prazo:
            messages.error(request, 'Para aprovar, escolha quem vai executar e até quando.')
            return redirect('impulso:inovar_list')
        if prazo < timezone.localdate():
            messages.error(request, 'O prazo já passou — escolha uma data de hoje em diante.')
            return redirect('impulso:inovar_list')
        ideia.executor = executor
        ideia.prazo = prazo

    ideia.save(update_fields=['status', 'resposta_gestor', 'executor', 'prazo', 'atualizado_em'])
    aviso = _aplicar_decisao_da_ideia(ideia, aprovando, executor, prazo, request.user)
    if aprovando:
        messages.success(request, aviso + (executor.get_full_name() or executor.email)
                         + f', com prazo em {prazo.strftime("%d/%m/%Y")}.')
    else:
        messages.success(request, 'Ideia atualizada.')

    _notify([ideia.autor], 'Atualização na sua ideia',
            f'Sua ideia sobre "{ideia.setor_impacto}" agora está: {ideia.get_status_display()}.',
            '/impulso/inovar/')
    return redirect('impulso:inovar_list')


def _guardar_rascunho(usuario, ideia, decisao, resposta, executor_id, prazo):
    """Grava (ou tira, com a decisão em branco) a escolha de uma ideia."""
    if decisao not in ('segue', 'nao'):
        RascunhoDecisaoIdeia.objects.filter(usuario=usuario, ideia=ideia).delete()
        return None
    rascunho, _ = RascunhoDecisaoIdeia.objects.update_or_create(
        usuario=usuario, ideia=ideia,
        defaults={'decisao': decisao, 'resposta': resposta, 'executor_id': executor_id, 'prazo': prazo,
                  'status_da_ideia': ideia.status})
    return rascunho


def _rascunhos_validos(usuario):
    """As decisões guardadas. A ideia que mudou de situação nesse meio-tempo (outro gestor decidiu) perde o rascunho."""
    validos = []
    vencidos = []
    for r in RascunhoDecisaoIdeia.objects.filter(usuario=usuario).select_related('ideia'):
        (vencidos if r.status_da_ideia != r.ideia.status else validos).append(r)
    if vencidos:
        RascunhoDecisaoIdeia.objects.filter(pk__in=[r.pk for r in vencidos]).delete()
    return validos


@require_POST
@impulso_manager_required
def inovar_rascunho(request):
    """Salva a decisão assim que ela é escolhida na tela."""
    try:
        corpo = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'erro': 'Envio inválido.'}, status=400)
    ideia = Ideia.objects.filter(id=_int_or_none(corpo.get('ideia'))).first()
    if ideia is None:
        return JsonResponse({'ok': False, 'erro': 'Ideia não encontrada.'}, status=404)
    executor_id = get_colaboradores().filter(id=_int_or_none(corpo.get('executor'))).values_list('id', flat=True).first()
    prazo = parse_date(str(corpo.get('prazo') or '')) or None
    _guardar_rascunho(request.user, ideia, str(corpo.get('decisao') or ''), str(corpo.get('resposta') or '').strip(), executor_id, prazo)
    return JsonResponse({'ok': True})


@require_POST
@impulso_manager_required
def inovar_decidir_lote(request):
    """Decide várias ideias de uma vez.

    Era uma por uma: abrir, escolher executor e prazo, salvar, voltar, repetir.
    Com dez ideias na fila ninguém fazia. Aqui cada linha diz se a ideia
    **segue** (e com quem e até quando) ou **não segue**; o que ficar em branco
    não é decidido — sair sem opinião sobre uma ideia é uma resposta legítima.

    O que não passa na conferência não derruba o resto: as outras decisões
    valem e a tela diz, por ideia, o que faltou.
    """
    marcadas = [i for i in request.POST.getlist('ideia') if str(i).isdigit()]
    if not marcadas:
        messages.info(request, 'Nenhuma ideia marcada para decidir.')
        return redirect('impulso:inovar_list')

    ideias = {i.id: i for i in Ideia.objects.filter(id__in=marcadas)}
    colaboradores = get_colaboradores()
    hoje = timezone.localdate()
    aprovadas = recusadas = 0
    problemas = []

    # Primeiro guarda tudo o que chegou: se algo der errado daqui em diante, nada se perde.
    for ideia_id in marcadas:
        ideia = ideias.get(int(ideia_id))
        if ideia is not None:
            _guardar_rascunho(request.user, ideia, (request.POST.get(f'decisao_{ideia_id}') or '').strip(),
                              (request.POST.get(f'resposta_{ideia_id}') or '').strip(),
                              colaboradores.filter(id=_int_or_none(request.POST.get(f'executor_{ideia_id}'))).values_list('id', flat=True).first(),
                              parse_date(request.POST.get(f'prazo_{ideia_id}') or '') or None)

    def _feita(ideia):
        RascunhoDecisaoIdeia.objects.filter(usuario=request.user, ideia=ideia).delete()

    for ideia_id in marcadas:
        ideia = ideias.get(int(ideia_id))
        if ideia is None:
            continue
        decisao = (request.POST.get(f'decisao_{ideia_id}') or '').strip()
        if decisao not in ('segue', 'nao'):
            continue

        resposta = (request.POST.get(f'resposta_{ideia_id}') or '').strip()
        if decisao == 'nao':
            ideia.status = Ideia.Status.ARQUIVADA
            ideia.resposta_gestor = resposta
            ideia.save(update_fields=['status', 'resposta_gestor', 'atualizado_em'])
            _feita(ideia)
            _notify([ideia.autor], 'Atualização na sua ideia',
                    f'Sua ideia sobre "{ideia.setor_impacto}" agora está: '
                    f'{ideia.get_status_display()}.', '/impulso/inovar/')
            recusadas += 1
            continue

        executor = colaboradores.filter(
            id=_int_or_none(request.POST.get(f'executor_{ideia_id}'))).first()
        prazo = parse_date(request.POST.get(f'prazo_{ideia_id}') or '') or None
        if not executor or not prazo:
            problemas.append(f'“{ideia.titulo_da_atividade()}”: falta quem executa ou o prazo')
            continue
        if prazo < hoje:
            problemas.append(f'“{ideia.titulo_da_atividade()}”: o prazo já passou')
            continue

        ideia.status = Ideia.Status.APROVADA
        ideia.resposta_gestor = resposta
        ideia.executor = executor
        ideia.prazo = prazo
        # Junto: a ideia não fica "aprovada" sem a atividade do executor. Se falhar, as outras seguem e esta fica guardada.
        try:
            with transaction.atomic():
                ideia.save(update_fields=['status', 'resposta_gestor', 'executor', 'prazo', 'atualizado_em'])
                _aplicar_decisao_da_ideia(ideia, True, executor, prazo, request.user)
        except Exception:  # noqa: BLE001
            logger.exception('Inovar: falha ao aprovar a ideia %s no lote', ideia.id)
            problemas.append(f'“{ideia.titulo_da_atividade()}”: não consegui abrir a atividade, tente de novo')
            continue
        _feita(ideia)
        _notify([ideia.autor], 'Atualização na sua ideia',
                f'Sua ideia sobre "{ideia.setor_impacto}" agora está: '
                f'{ideia.get_status_display()}.', '/impulso/inovar/')
        aprovadas += 1

    if aprovadas or recusadas:
        partes = []
        if aprovadas:
            partes.append(f'{aprovadas} aprovada(s), com a atividade já aberta')
        if recusadas:
            partes.append(f'{recusadas} recusada(s)')
        messages.success(request, 'Decisões aplicadas: ' + ' · '.join(partes) + '.')
    if problemas:
        messages.warning(request, 'Ficaram sem decidir (continuam guardadas na lista) — ' + '; '.join(problemas[:5])
                         + ('…' if len(problemas) > 5 else ''))
    if not (aprovadas or recusadas or problemas):
        messages.info(request, 'Nenhuma decisão foi preenchida.')
    return redirect('impulso:inovar_list')


def _aplicar_decisao_da_ideia(ideia, aprovando, executor, prazo, quem):
    """Abre (ou remaneja) a atividade do executor quando a ideia é aprovada.

    Mora fora da view porque a decisão acontece em dois lugares: uma ideia por
    vez e o lote — e as duas precisam fazer exatamente a mesma coisa.
    """
    if not aprovando:
        return ''

    meta = ideia.meta_gerada
    if meta is None:
        meta = Meta.objects.create(
            gestor=quem, colaborador=executor,
            titulo=ideia.titulo_da_atividade(),
            descricao=ideia.descricao_da_atividade(),
            prazo=prazo,
            # Quem decidiu é o gestor: a atividade já nasce valendo, sem
            # passar por uma segunda aprovação.
            aprovacao=Meta.Aprovacao.APROVADA,
            created_by=quem,
        )
        ideia.meta_gerada = meta
        ideia.save(update_fields=['meta_gerada', 'atualizado_em'])
        aviso = 'Ideia aprovada e atividade criada para '
    else:
        # Decidir de novo (trocou o executor ou o prazo) move a atividade que
        # já existe, em vez de abrir uma segunda para a mesma ideia.
        meta.colaborador = executor
        meta.prazo = prazo
        meta.descricao = ideia.descricao_da_atividade()
        meta.save(update_fields=['colaborador', 'prazo', 'descricao', 'updated_at'])
        aviso = 'Ideia atualizada e atividade remanejada para '

    _notify([executor], 'Nova atividade: ideia aprovada',
            f'"{meta.titulo}" entrou nas suas atividades, com prazo em '
            f'{prazo.strftime("%d/%m/%Y")}.',
            reverse('impulso:meta_detail', args=[meta.id]))
    return aviso


# ---------------------------------------------------------------------------
# ACOMPANHAMENTO — Faixas, ranking e detalhamento
# ---------------------------------------------------------------------------
def _periodo_do_acompanhamento():
    """(início, fim, CicloMes): o mês do ciclo ainda não finalizado, ou o do calendário sem ciclo aberto."""
    mes = ciclos_service.mes_em_conferencia()
    inicio, fim = ciclos_service.periodo_do_mes_obj(mes) if mes else periodo_do_mes()
    return inicio, fim, mes


@impulso_member_required
def acompanhamento(request):
    """Pontuação do mês em conferência (ao vivo) + ranking + faixas."""
    f = filtros_impulso.ler(request)
    colaboradores = filtros_impulso.pessoas(get_colaboradores(), f)
    inicio, fim, mes_ciclo = _periodo_do_acompanhamento()
    ranking = []
    for c in colaboradores:
        dados = calcular_pontuacao(c, inicio=inicio, fim=fim)
        ranking.append({'user': c, 'dados': dados, 'faixa': faixa_info(dados['faixa'])})
    # A ordem e o desempate (assiduidade → metas concluídas → ideias
    # aprovadas) moram no scoring, junto do cálculo que os alimenta.
    ranking = ordenar_ranking(ranking)

    minha = calcular_pontuacao(request.user, inicio=inicio, fim=fim)
    context = {
        'mes_ciclo': mes_ciclo,
        'mes_atrasado': bool(mes_ciclo and fim < timezone.localdate()),
        'ranking': ranking,
        'minha': minha,
        'minha_faixa_info': faixa_info(minha['faixa']),
        'minhas_linhas': linhas_detalhadas(minha),
        'faixas': FAIXAS,
        'ciclo_ativo': Ciclo.objects.filter(status=Ciclo.Status.ABERTO).first(),
        'is_gestor': is_impulso_manager(request.user),
        'active_tab': 'acompanhamento',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/acompanhamento.html', context)


@impulso_member_or_superadmin_required
def detalhe_colaborador(request, user_id):
    """Detalhamento da pontuação de um colaborador (por medalha/mês)."""
    alvo = get_object_or_404(get_colaboradores(), id=user_id)
    if not (is_impulso_manager(request.user) or e_superadmin(request.user) or alvo.id == request.user.id):
        messages.error(request, 'Você só pode ver o seu próprio detalhamento.')
        return redirect('impulso:acompanhamento')

    # Histórico já fechado
    historico = (PontuacaoMensal.objects.filter(user=alvo)
                 .select_related('mes', 'mes__ciclo', 'setor', 'user')
                 .order_by('-mes__referencia'))

    # ?mes= manda na tela inteira: mês finalizado mostra o que foi salvo; aberto, a conta ao vivo dele.
    # Sem o parâmetro, o mês em conferência (o mesmo do acompanhamento).
    mes_escolhido = CicloMes.objects.select_related('ciclo').filter(id=_int_or_none(request.GET.get('mes'))).first()
    snapshot = historico.filter(mes=mes_escolhido).first() if mes_escolhido and mes_escolhido.is_fechado else None
    if snapshot:
        atual = ciclos_service.dados_da_pontuacao(snapshot)
    else:
        if mes_escolhido:
            inicio, fim = ciclos_service.periodo_do_mes_obj(mes_escolhido)
        else:
            inicio, fim, _mes = _periodo_do_acompanhamento()
        atual = calcular_pontuacao(alvo, inicio=inicio, fim=fim)

    context = {
        'mes_escolhido': mes_escolhido,
        'alvo': alvo,
        'atual': atual,
        'atual_faixa': faixa_info(atual['faixa']),
        'linhas': linhas_detalhadas(atual),
        'historico': historico,
        'snapshot': snapshot,
        'snapshot_faixa': faixa_info(snapshot.faixa) if snapshot else None,
        'snapshot_itens': ciclos_service.itens_da_pontuacao(snapshot) if snapshot else [],
        'ajuste': ((snapshot.detalhes or {}).get('ajuste_manual') if snapshot else None),
        'pode_ajustar': bool(snapshot and e_superadmin(request.user) and snapshot.mes.is_fechado
                             and not snapshot.mes.ciclo.confiancas_creditadas
                             and snapshot.mes.ciclo.status != snapshot.mes.ciclo.Status.ENCERRADO),
        'medalhas': [{'p': p, 'faixa': faixa_info(p.faixa)} for p in historico],
        'is_gestor': is_impulso_manager(request.user),
        'active_tab': 'acompanhamento',
    }
    return render(request, 'impulso/detalhe_colaborador.html', context)


@impulso_member_or_superadmin_required
@require_POST
def ajustar_pontuacao(request, user_id, mes_id):
    """SUPERADMIN muda, item a item, os pontos de um mês fechado (quem ficou por pouco)."""
    destino = f"{reverse('impulso:detalhe_colaborador', args=[user_id])}?mes={mes_id}"
    if not e_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN ajusta a pontuação manualmente.')
        return redirect(destino)
    pontuacao = get_object_or_404(PontuacaoMensal.objects.select_related('mes__ciclo', 'user'),
                                  user_id=user_id, mes_id=mes_id)
    try:
        if request.POST.get('acao') == 'desfazer':
            pontuacao = ciclos_service.desfazer_ajuste(pontuacao, request.user)
            messages.success(request, f'Ajuste desfeito: voltou aos {pontuacao.total:g} pontos calculados '
                                      f'({pontuacao.get_faixa_display()}).')
        else:
            valores = {campo: request.POST.get(campo) for campo, _, _ in ciclos_service.CAMPOS_PONTOS}
            pontuacao = ciclos_service.ajustar_pontuacao(pontuacao, valores, request.POST.get('motivo'),
                                                         request.user)
            messages.success(request, f'Pontuação ajustada: {pontuacao.total:g} pontos, '
                                      f'{pontuacao.percentual:g}% — {pontuacao.get_faixa_display()}.')
    except ciclos_service.AjusteRecusado as exc:
        messages.error(request, str(exc))
    return redirect(destino)


# ---------------------------------------------------------------------------
# ACOMPANHAMENTO — Ciclos
# ---------------------------------------------------------------------------
@impulso_member_required
def ciclo_list(request):
    context = {
        'ciclos': Ciclo.objects.prefetch_related('meses'),
        'is_gestor': pode_gerir_ciclos(request.user),
        'active_tab': 'acompanhamento',
    }
    return render(request, 'impulso/ciclo_list.html', context)


@impulso_ciclos_required
def ciclo_create(request):
    if request.method == 'POST':
        nome = (request.POST.get('nome') or '').strip()
        inicio = parse_date(request.POST.get('inicio') or '')
        fim = parse_date(request.POST.get('fim') or '')
        if not (nome and inicio and fim):
            messages.error(request, 'Informe nome, início e fim do ciclo.')
            return redirect('impulso:ciclo_create')
        if fim < inicio:
            messages.error(request, 'O fim do ciclo não pode ser anterior ao início.')
            return redirect('impulso:ciclo_create')

        ciclo = Ciclo.objects.create(
            nome=nome, inicio=inicio, fim=fim, criado_por=request.user)
        qtd = ciclos_service.criar_meses(ciclo)
        messages.success(request, f'Ciclo "{ciclo.nome}" iniciado com {qtd} mês(es).')
        return redirect('impulso:ciclo_detail', ciclo_id=ciclo.id)

    hoje = timezone.localdate()
    context = {
        'hoje': hoje,
        'sugestao_nome': f'Ciclo {hoje:%m/%Y}',
        'active_tab': 'acompanhamento',
    }
    return render(request, 'impulso/ciclo_form.html', context)


@impulso_member_required
def ciclo_detail(request, ciclo_id):
    ciclo = get_object_or_404(Ciclo.objects.prefetch_related('meses'), id=ciclo_id)
    meses = list(ciclo.meses.all())
    resumo = ciclos_service.resumo_ciclo(ciclo)

    # O resumo do ciclo é montado em memória (agrega vários meses), então o
    # filtro é aplicado sobre a lista pronta, com a mesma régua do banco.
    f = filtros_impulso.ler(request)
    resumo = filtros_impulso.lista(resumo, f, lambda linha: linha['user'])

    context = {
        'ciclo': ciclo,
        'meses': meses,
        'resumo': [{**linha, 'faixa_info': faixa_info(linha['faixa'])} for linha in resumo],
        'tem_mes_aberto': any(not m.is_fechado for m in meses),
        'is_gestor': pode_gerir_ciclos(request.user),
        'active_tab': 'acompanhamento',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/ciclo_detail.html', context)


@impulso_member_required
def ciclo_exportar(request, ciclo_id):
    """O resultado do ciclo em Excel (22/12/2026): em cada mês a faixa, os pontos e o %; no fim as médias.

    A mesma lista da tela (ordem pela média, filtro de nome/setor). Mês sem nota da pessoa fica vazio e a média é só dos
    meses que ela tem — a régua do ``resumo_ciclo``.
    """
    import openpyxl
    from django.http import HttpResponse
    from django.utils.formats import date_format
    from django.utils.text import capfirst, slugify
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    ciclo = get_object_or_404(Ciclo.objects.prefetch_related('meses'), id=ciclo_id)
    meses = sorted(ciclo.meses.all(), key=lambda m: m.referencia)
    f = filtros_impulso.ler(request)
    resumo = filtros_impulso.lista(ciclos_service.resumo_ciclo(ciclo), f, lambda linha: linha['user'])

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Resultado do ciclo'
    ws.append([f'{ciclo.nome} — {ciclo.inicio:%d/%m/%Y} a {ciclo.fim:%d/%m/%Y}'])
    ws['A1'].font = Font(bold=True, size=13)
    ws.append([f'Exportado em {timezone.localtime():%d/%m/%Y %H:%M}'
               + (' · com o filtro da tela' if f['ativo'] else '')])
    ws.append([])
    rotulos = [capfirst(date_format(m.referencia, 'F/Y')) for m in meses]
    cabecalho = ['Posição', 'Colaborador', 'Cargo', 'Setor']
    for rotulo in rotulos:
        cabecalho += [f'{rotulo} — Faixa', f'{rotulo} — Pontos', f'{rotulo} — %']
    cabecalho += ['Meses com nota', 'Média (%)', 'Média de pontos', 'Faixa final', 'Nota total', 'C$']
    ws.append(cabecalho)
    linha_cab = ws.max_row
    for celula in ws[linha_cab]:
        celula.font = Font(bold=True, color='FFFFFF')
        celula.fill = PatternFill('solid', fgColor='EA580C')
        celula.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    for posicao, linha in enumerate(resumo, 1):
        user = linha['user']
        por_mes = {p.mes_id: p for p in linha['meses']}
        ultimo = linha['meses'][-1] if linha['meses'] else None
        setor = (ultimo.setor if ultimo and ultimo.setor_id else None) or user.sector
        valores = [posicao, user.get_full_name() or user.email, user.job_title or '', setor.name if setor else '']
        for m in meses:
            p = por_mes.get(m.id)
            valores += ([faixa_info(p.faixa)['label'], p.total, p.percentual] if p else [None, None, None])
        qtd = len(linha['meses'])
        valores += [qtd, linha['media_percentual'], round(linha['total'] / qtd, 2) if qtd else None,
                    faixa_info(linha['faixa'])['label'], linha['total'], linha['confiancas']]
        ws.append(valores)

    for i, titulo in enumerate(cabecalho, 1):
        ws.column_dimensions[get_column_letter(i)].width = 32 if titulo == 'Colaborador' else (
            24 if titulo in ('Cargo', 'Setor') else 14)
        if titulo.endswith('%') or titulo == 'Média (%)':
            for (celula,) in ws.iter_rows(min_row=linha_cab + 1, min_col=i, max_col=i):
                celula.number_format = '0.0'
    ws.row_dimensions[linha_cab].height = 32
    ws.freeze_panes = ws.cell(row=linha_cab + 1, column=3)

    resposta = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="resultado-{slugify(ciclo.nome) or ciclo.pk}.xlsx"'
    wb.save(resposta)
    return resposta


def _linhas_do_mes(mes):
    """As pontuações do mês na ordem do ranking — a mesma nas duas telas do mês.

    Pontuação e, no empate, o desempate do ranking ao vivo (menos ajustes de
    ponto, mais metas, mais ideias aprovadas, nome). Os três números vêm do
    snapshot (`detalhes`). Só por `-percentual`, quem empatava saía na ordem que o
    banco devolvesse, e a tabela do mês e o ranking mostravam ordens diferentes.
    """
    def desempate(p):
        d = p.detalhes or {}
        assiduidade = d.get('assiduidade') or {}
        return {
            'ajustes': (assiduidade.get('total_ajustes')
                        if assiduidade.get('fonte') == 'ponto' else None),
            'metas_concluidas': (d.get('metas') or {}).get('concluidas', 0),
            'ideias_aprovadas': (d.get('inovar') or {}).get('aprovadas', 0),
        }

    pontuacoes = mes.pontuacoes.select_related('user', 'setor')
    return ordenar_ranking([{'p': p, 'user': p.user, 'faixa': faixa_info(p.faixa),
                             'dados': {'percentual': p.percentual, 'desempate': desempate(p)}}
                            for p in pontuacoes])


@impulso_member_required
def mes_detail(request, mes_id):
    mes = get_object_or_404(CicloMes.objects.select_related('ciclo', 'recalculado_por'), id=mes_id)

    f = filtros_impulso.ler(request)
    linhas = filtros_impulso.lista(_linhas_do_mes(mes), f, lambda linha: linha['user'])

    context = {
        'mes': mes,
        'ciclo': mes.ciclo,
        'pontuacoes': linhas,
        'setores': ciclos_service.setores_do_mes(mes),
        'is_gestor': pode_gerir_ciclos(request.user),
        'active_tab': 'acompanhamento',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/mes_detail.html', context)


@impulso_member_required
def mes_ranking(request, mes_id):
    """O ranking do mês fechado, em tela cheia, para mostrar e compartilhar.

    É a tela que se abre depois de finalizar o mês: pódio, medalhas e a lista
    completa. Fica separada do detalhamento porque o uso é outro — esta é para
    projetar na reunião e mandar no grupo.
    """
    mes = get_object_or_404(CicloMes.objects.select_related('ciclo', 'recalculado_por'), id=mes_id)
    # A mesma ordem da tabela "Pontuação dos colaboradores" em mes_detail.
    linhas = _linhas_do_mes(mes)

    f = filtros_impulso.ler(request)
    linhas = filtros_impulso.lista(linhas, f, lambda linha: linha['user'])

    # Posição e atraso da animação saem daqui prontos: no template eles seriam
    # conta dentro do laço, e o Django não faz conta.
    for i, linha in enumerate(linhas):
        linha['posicao'] = i + 1
        linha['atraso'] = min(i, 24) * 40

    def iniciais(nome):
        partes = (nome or '?').split()
        return ''.join(p[0] for p in partes[:2]).upper()

    context = {
        'mes': mes,
        'ciclo': mes.ciclo,
        'linhas': linhas,
        'podio': linhas[:3],
        'demais': linhas[3:],
        'setores': ciclos_service.setores_do_mes(mes),
        'premiados': [l for l in linhas if l['p'].confiancas_previstas],
        # O que a imagem compartilhável desenha — só o pódio, sem dado sensível.
        'dados_json': [{
            'nome': l['user'].get_full_name() or l['user'].email,
            'iniciais': iniciais(l['user'].get_full_name() or l['user'].email),
            'pct': int(l['p'].percentual or 0),
            'faixa': l['faixa']['label'],
        } for l in linhas[:3]],
        'is_gestor': pode_gerir_ciclos(request.user),
        'pode_recalcular': (e_superadmin(request.user) and mes.is_fechado
                            and not mes.ciclo.confiancas_creditadas
                            and mes.ciclo.status != Ciclo.Status.ENCERRADO),
        'active_tab': 'acompanhamento',
        **filtros_impulso.contexto(request, f),
    }
    return render(request, 'impulso/mes_ranking.html', context)


@require_POST
@impulso_member_required
def mes_recalcular(request, mes_id):
    """SUPERADMIN refaz a conta do mês fechado, sem reabrir (ciclos.recalcular_mes_fechado)."""
    mes = get_object_or_404(CicloMes.objects.select_related('ciclo'), id=mes_id)
    if not e_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN recalcula um mês fechado.')
        return redirect('impulso:mes_ranking', mes_id=mes.id)
    try:
        r = ciclos_service.recalcular_mes_fechado(mes, request.user)
    except ciclos_service.AjusteRecusado as exc:
        messages.error(request, str(exc))
        return redirect('impulso:mes_ranking', mes_id=mes.id)
    texto = f'Pontos de {mes.referencia:%m/%Y} recalculados para {r["pessoas"]} colaborador(es). '
    if r['mudancas']:
        exemplos = '; '.join(f'{m["nome"]}: {m["de"]:.0f}% → {m["para"]:.0f}%' for m in r['mudancas'][:6])
        mais = f' e mais {len(r["mudancas"]) - 6}' if len(r['mudancas']) > 6 else ''
        texto += f'{len(r["mudancas"])} mudaram — {exemplos}{mais}.'
    else:
        texto += 'Ninguém mudou de pontuação.'
    if r['ajustes_mantidos']:
        texto += f' {r["ajustes_mantidos"]} ajuste(s) manual(is) continuam valendo.'
    messages.success(request, texto)
    return redirect('impulso:mes_ranking', mes_id=mes.id)


@require_POST
@impulso_ciclos_required
def mes_fechar(request, mes_id):
    mes = get_object_or_404(CicloMes.objects.select_related('ciclo'), id=mes_id)
    if mes.is_fechado:
        messages.info(request, 'Este mês já está fechado.')
    else:
        qtd = ciclos_service.fechar_mes(mes, request.user)
        messages.success(
            request, f'Mês {mes.referencia:%m/%Y} fechado — {qtd} colaborador(es) pontuado(s).')
        # Fechou: o que se quer ver em seguida é o resultado, não o formulário.
        return redirect('impulso:mes_ranking', mes_id=mes.id)
    return redirect('impulso:mes_detail', mes_id=mes.id)


@require_POST
@impulso_ciclos_required
def mes_reabrir(request, mes_id):
    mes = get_object_or_404(CicloMes, id=mes_id)
    if mes.ciclo.status == Ciclo.Status.ENCERRADO:
        messages.error(request, 'Não é possível reabrir um mês de ciclo encerrado.')
    else:
        ciclos_service.reabrir_mes(mes)
        messages.success(request, f'Mês {mes.referencia:%m/%Y} reaberto para recálculo.')
    return redirect('impulso:mes_detail', mes_id=mes.id)


@require_POST
@impulso_ciclos_required
def ciclo_encerrar(request, ciclo_id):
    ciclo = get_object_or_404(Ciclo, id=ciclo_id)
    if not ciclo.is_aberto:
        messages.info(request, 'Este ciclo já está encerrado.')
        return redirect('impulso:ciclo_detail', ciclo_id=ciclo.id)
    if ciclo.meses.filter(status=CicloMes.Status.ABERTO).exists():
        messages.error(request, 'Feche todos os meses antes de encerrar o ciclo.')
        return redirect('impulso:ciclo_detail', ciclo_id=ciclo.id)

    creditados = ciclos_service.encerrar_ciclo(ciclo, request.user)
    total = sum(c['valor'] for c in creditados) if creditados else 0
    messages.success(
        request,
        f'Ciclo encerrado. {len(creditados)} colaborador(es) receberam {total} C$ no total.')
    for item in creditados:
        _notify([item['user']], 'Prêmio do Impulso',
                f"Você recebeu {item['valor']} C$ pelo ciclo {ciclo.nome}. Parabéns!",
                '/impulso/acompanhamento/')
    return redirect('impulso:ciclo_detail', ciclo_id=ciclo.id)


@require_POST
@impulso_member_required
def meta_solicitacao_cancelar(request, meta_id):
    """Quem pediu a meta desiste dela, enquanto ainda está pendente."""
    meta = get_object_or_404(Meta, id=meta_id)

    if not meta.pode_cancelar_solicitacao(request.user):
        # Mensagem diferente para cada caso: "não pode" sem dizer por quê é o
        # tipo de resposta que faz a pessoa tentar de novo achando que é bug.
        if meta.solicitada_por_id != request.user.id:
            messages.error(request, 'Só quem fez a solicitação pode cancelá-la.')
        else:
            messages.error(request, 'Esta solicitação já foi decidida pelo gestor — '
                                    'fale com ele para remover a meta.')
        return redirect('impulso:meta_solicitacoes')

    titulo = meta.titulo
    gestor = meta.gestor
    meta.delete()

    if gestor:
        # O gestor tem essa solicitação na fila dele; sumir sem aviso o deixaria
        # procurando algo que não existe mais.
        _notify([gestor], 'Solicitação cancelada',
                f'{request.user.get_full_name() or request.user.email} cancelou o pedido '
                f'da meta "{titulo}".',
                '/impulso/metas/solicitacoes/')

    messages.success(request, f'Solicitação "{titulo}" cancelada.')
    return redirect('impulso:meta_solicitacoes')


@require_POST
@impulso_member_required
def meta_itens_reordenar(request, meta_id):
    """Grava a nova ordem do to-do.

    Recebe a lista completa de ids na ordem desejada, em vez de "sobe um" /
    "desce um": arrastar já produz a lista pronta, e gravar tudo de uma vez
    evita ficar com metade da ordem aplicada se algo falhar no meio.

    Ids de outra meta são descartados em silêncio — não é erro do usuário, é
    tentativa de mexer no que não é dele.
    """
    meta = get_object_or_404(Meta, id=meta_id)

    dono = (request.user.is_superuser
            or meta.gestor_id == request.user.id
            or meta.colaborador_id == request.user.id
            or meta.participantes.filter(id=request.user.id).exists())
    if not dono:
        return JsonResponse({'ok': False, 'erro': 'Você não pode reordenar este to-do.'},
                            status=403)

    try:
        pedidos = [int(x) for x in request.POST.getlist('ordem')]
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'erro': 'Ordem inválida.'}, status=400)

    itens = {i.id: i for i in MetaItem.objects.filter(meta=meta)}
    if not itens:
        return JsonResponse({'ok': True, 'itens': 0})

    # A ordem final é a pedida, seguida do que não veio na lista — assim nenhum
    # passo desaparece se a tela mandar uma lista incompleta.
    vistos, sequencia = set(), []
    for item_id in pedidos:
        if item_id in itens and item_id not in vistos:
            vistos.add(item_id)
            sequencia.append(itens[item_id])
    sequencia.extend(i for i in
                     sorted(itens.values(), key=lambda x: (x.ordem, x.id))
                     if i.id not in vistos)

    for posicao, item in enumerate(sequencia):
        item.ordem = posicao
    MetaItem.objects.bulk_update(sequencia, ['ordem'])

    return JsonResponse({'ok': True, 'itens': len(sequencia)})


@impulso_member_required
def pesos_editar(request):
    """A régua dos 100 pontos: quanto vale cada tarefa dos 3 pilares.

    Só o SUPERADMIN. Mexer aqui muda a nota de todo mundo no ciclo, então a
    tela recusa salvar enquanto a soma não fechar em 100 — régua que não fecha
    faria a faixa "Impulso 100%" ser inatingível ou barata demais, e ninguém
    perceberia até o fim do mês.
    """
    from decimal import Decimal, InvalidOperation

    from .models import PesosImpulso
    from .scoring import limpar_cache_pesos

    if not request.user.is_superuser:
        messages.error(request, 'Apenas o SUPERADMIN altera a pontuação das tarefas.')
        return redirect('impulso:acompanhamento')

    # Sem `usuario` na URL, a tela edita a régua geral — a que vale para quem
    # não tem a própria. Com `usuario`, edita só a daquela pessoa.
    alvo = None
    alvo_id = _int_or_none(request.GET.get('usuario') or request.POST.get('usuario'))
    if alvo_id:
        alvo = get_colaboradores().filter(id=alvo_id).first()
        if alvo is None:
            messages.error(request, 'Colaborador não encontrado no Impulso.')
            return redirect('impulso:pesos_editar')

    config = PesosImpulso.para(alvo) if alvo else PesosImpulso.get()
    propria = PesosImpulso.propria_de(alvo) if alvo else None

    if request.method == 'POST':
        valores, ativos, erro = {}, {}, ''
        for campo, rotulo, _pilar, _padrao in PesosImpulso.ITENS:
            ligado = request.POST.get(f'ativo_{campo}') == 'on'
            ativos[campo] = ligado
            bruto = (request.POST.get(f'peso_{campo}') or '').strip().replace(',', '.')
            try:
                valor = Decimal(bruto or '0')
            except InvalidOperation:
                erro = f'"{bruto}" não é um valor válido em {rotulo}.'
                break
            if valor < 0:
                erro = f'{rotulo} não pode ser negativo.'
                break
            valores[campo] = valor

        if not erro:
            soma = sum((v for c, v in valores.items() if ativos[c]), Decimal('0'))
            if soma != PesosImpulso.TOTAL_ESPERADO:
                erro = (f'As tarefas ligadas somam {soma}, não {PesosImpulso.TOTAL_ESPERADO}. '
                        f'Redistribua os pontos antes de salvar.')

        if erro:
            messages.error(request, erro)
            # Devolve o que a pessoa digitou, para ela não redigitar tudo.
            return render(request, 'impulso/pesos.html', {
                'config': config, 'alvo': alvo, 'propria': propria,
                'colaboradores': get_colaboradores(),
                'com_regua_propria': _com_regua_propria(),
                'blocos': _blocos_digitados(valores, ativos, config),
                'total_digitado': sum((v for c, v in valores.items()
                                       if ativos.get(c)), Decimal('0')),
                'active_tab': 'acompanhamento',
            })

        # Voltar para a régua geral é apagar a linha da pessoa: sem linha, ela
        # volta a seguir a geral sozinha, e a geral segue evoluindo para ela.
        if alvo and request.POST.get('usar_geral') == 'on':
            PesosImpulso.objects.filter(usuario=alvo).delete()
            limpar_cache_pesos(alvo)
            messages.success(
                request,
                f'{alvo.get_full_name() or alvo.email} volta a seguir a régua geral.')
            return redirect(f'{reverse("impulso:pesos_editar")}?usuario={alvo.id}')

        if alvo and config.usuario_id != alvo.id:
            # Primeira vez que esta pessoa ganha régua própria: parte da geral.
            config = PesosImpulso(usuario=alvo)

        for campo, valor in valores.items():
            setattr(config, campo, valor)
        config.ativos = ativos
        config.atualizado_por = request.user
        config.save()
        limpar_cache_pesos(alvo)

        desligadas = [r for c, r, _p, _d in PesosImpulso.ITENS if not ativos[c]]
        de_quem = (f' de {alvo.get_full_name() or alvo.email}' if alvo
                   else ' geral (vale para quem não tem a própria)')
        recado = f'Pontuação{de_quem} salva.'
        if desligadas:
            recado += f' Fora da conta: {", ".join(desligadas)}.'
        messages.success(request, recado)
        destino = reverse('impulso:pesos_editar')
        return redirect(f'{destino}?usuario={alvo.id}' if alvo else destino)

    return render(request, 'impulso/pesos.html', {
        'config': config, 'alvo': alvo, 'propria': propria,
        'colaboradores': get_colaboradores(),
        'com_regua_propria': _com_regua_propria(),
        'blocos': config.por_pilar(),
        'total_digitado': config.total,
        'active_tab': 'acompanhamento',
    })


def _com_regua_propria():
    """Quem já tem régua própria — a tela lista para não virar caixa-preta."""
    from .models import PesosImpulso

    return (PesosImpulso.objects.filter(usuario__isnull=False)
            .select_related('usuario').order_by('usuario__first_name'))


def _blocos_digitados(valores, ativos, config):
    """Redesenha a tela com o que a pessoa acabou de digitar."""
    from .models import PesosImpulso

    rotulos = dict(PesosImpulso.PILARES)
    saida = []
    for pilar in rotulos:
        itens = [
            {'campo': c, 'rotulo': r,
             'valor': valores.get(c, getattr(config, c)),
             'ativo': ativos.get(c, True),
             'peso': valores.get(c, getattr(config, c)) if ativos.get(c) else 0}
            for c, r, p, _ in PesosImpulso.ITENS if p == pilar
        ]
        saida.append({'pilar': pilar, 'rotulo': rotulos[pilar], 'itens': itens,
                      'total': sum(i['peso'] for i in itens)})
    return saida
