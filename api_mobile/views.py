"""API do app mobile — /api/mobile/v1/.

Reaproveita as regras do portal (quem vê qual chamado, quem comenta, quais
comunicados chegam a quem, bloqueios de férias/jornada/curso/trilha) em vez de
reescrevê-las. Cada endpoint diz de onde veio a regra.
"""
import logging

from django.contrib.auth import authenticate
from django.core.paginator import EmptyPage, Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import (api_view, authentication_classes, parser_classes,
                                       permission_classes, throttle_classes)
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from core.middleware import log_action

from . import dados
from .autenticacao import TokenMobileAuthentication
from .models import TokenMobile
from .permissoes import SemBloqueio, bloqueio_do_usuario, e_superadmin

logger = logging.getLogger(__name__)

TAMANHO_PAGINA = 20
RECONHECIMENTOS_NA_HOME = 12
MAX_ANEXO = 50 * 1024 * 1024
MAX_ANEXOS = 5


class TentativasDeLogin(SimpleRateThrottle):
    """No máximo 10 tentativas de login por minuto por IP (o portal web não tem trava nenhuma)."""
    rate = '10/min'
    scope = 'mobile_login'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


def _pagina(request, queryset):
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    paginador = Paginator(queryset, TAMANHO_PAGINA)
    try:
        pagina = paginador.page(numero)
    except EmptyPage:
        return [], {'pagina': numero, 'total': paginador.count, 'tem_mais': False}
    return list(pagina.object_list), {'pagina': numero, 'total': paginador.count,
                                      'tem_mais': pagina.has_next()}


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


# ── Sessão ────────────────────────────────────────────────────────────────────

@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([TentativasDeLogin])
def login(request):
    """E-mail + senha, como no portal (users.views.login_view). Devolve o token do aparelho."""
    email = (request.data.get('email') or '').strip()
    senha = request.data.get('senha') or ''
    if not email or not senha:
        return _erro('Informe e-mail e senha.')
    user = authenticate(request._request, username=email, password=senha)
    if user is None or not user.is_active:
        return _erro('E-mail ou senha inválidos.', status.HTTP_401_UNAUTHORIZED)
    _, token = TokenMobile.emitir(
        user, dispositivo=request.data.get('dispositivo') or '',
        plataforma=request.data.get('plataforma') or '', versao_app=request.data.get('versao_app') or '')
    log_action(user, 'USER_LOGIN', 'Login no app mobile', request)
    return Response({'token': token, 'usuario': dados.pessoa(request, user, completo=True),
                     'bloqueio': bloqueio_do_usuario(user, usar_cache=False)})


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([IsAuthenticated])
def logout(request):
    request.auth.revogar()
    return Response({'ok': True})


# ── Push no celular ───────────────────────────────────────────────────────────
# O aparelho manda o token do Expo depois que a pessoa deixa o app notificar. Fica
# preso à sessão (PushMobile → TokenMobile): sair do app apaga junto. O envio é o
# api_mobile/push.py, que espelha no celular tudo o que cai no sino do portal.

@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([IsAuthenticated])
def push_registrar(request):
    from .models import PushMobile
    from .push import token_valido

    token = (request.data.get('token') or '').strip()
    if not token_valido(token):
        return _erro('Token de notificação inválido.')
    plataforma = (request.data.get('plataforma') or request.auth.plataforma or '')[:20]
    with transaction.atomic():
        # O aparelho trocou de dono (outra pessoa entrou nele): o endereço sai da sessão antiga.
        PushMobile.objects.filter(token_expo=token).exclude(sessao=request.auth).delete()
        PushMobile.objects.update_or_create(sessao=request.auth,
                                            defaults={'token_expo': token, 'plataforma': plataforma})
    return Response({'ok': True})


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([IsAuthenticated])
def push_desregistrar(request):
    from .models import PushMobile
    PushMobile.objects.filter(sessao=request.auth).delete()
    return Response({'ok': True})


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([IsAuthenticated])
def eu(request):
    """Perfil + bloqueio atual. Responde mesmo bloqueado: é por aqui que o app sabe o motivo."""
    user = request.user
    return Response({'usuario': dados.pessoa(request, user, completo=True),
                     'bloqueio': bloqueio_do_usuario(user, usar_cache=request.query_params.get('atualizar') != '1'),
                     'notificacoes_nao_lidas': _nao_lidas(user)})


# ── Início ────────────────────────────────────────────────────────────────────

def chamados_visiveis(user):
    """A base da lista de chamados da web (tickets.views.tickets_list_view), sem os filtros da tela."""
    from tickets.models import Ticket
    from tickets.permissions import chamados_restritos, filtro_do_padrao_restrito, setores_do_usuario

    if user.can_view_all_tickets():
        return Ticket.objects.all()
    atendo = Q(assigned_to=user) | Q(additional_assignments__user=user, additional_assignments__is_active=True)
    if chamados_restritos(user):
        return Ticket.objects.filter(filtro_do_padrao_restrito(user)).distinct()
    if user.can_view_sector_tickets():
        return Ticket.objects.filter(Q(created_by=user) | Q(sector_id__in=setores_do_usuario(user)) | atendo).distinct()
    return Ticket.objects.filter(Q(created_by=user) | atendo).distinct()


def comunicados_visiveis(user):
    """Os da home do portal (communications.views.home_feed): para todos ou para a pessoa."""
    from communications.models import Communication
    return (Communication.objects.filter(Q(send_to_all=True) | Q(recipients=user)).distinct()
            .select_related('sender', 'sender__sector').prefetch_related('images', 'liked_by'))


def _marcas_de_comunicados(user, comunicados):
    from communications.models import CommunicationRead
    ids = [c.pk for c in comunicados]
    lidos = dict(CommunicationRead.objects.filter(user=user, communication_id__in=ids)
                 .values_list('communication_id', 'status'))
    curtidos = set(user.liked_communications.filter(id__in=ids).values_list('id', flat=True))
    return lidos, curtidos


def _saudacao():
    """Bom dia / Boa tarde / Boa noite pela hora do portal (communications.views._saudacao)."""
    try:
        from communications.views import _saudacao as saudacao_do_portal
        return saudacao_do_portal()
    except Exception:  # noqa: BLE001
        return 'Olá'


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def inicio(request):
    from communications.popup_checkers import comunicados_pendentes

    user = request.user
    meus = chamados_visiveis(user)
    contagem = meus.aggregate(
        abertos_por_mim=Count('id', filter=Q(created_by=user, status__in=dados.STATUS_EM_ABERTO), distinct=True),
        comigo=Count('id', filter=(Q(assigned_to=user) | Q(additional_assignments__user=user,
                                                           additional_assignments__is_active=True))
                     & Q(status__in=dados.STATUS_EM_ABERTO), distinct=True),
        aguardando_minha_aprovacao=Count('id', filter=Q(created_by=user, status='RESOLVIDO'), distinct=True),
        atrasados=Count('id', filter=Q(status__in=dados.STATUS_EM_ABERTO, due_date__lt=timezone.now()), distinct=True),
    )
    recentes = list(meus.filter(Q(created_by=user) | Q(assigned_to=user))
                    .select_related('sector', 'category', 'created_by', 'assigned_to',
                                    'created_by__sector', 'assigned_to__sector')
                    .order_by('-updated_at')[:5])
    base = comunicados_visiveis(user).order_by('-created_at')
    fixados = list(base.filter(is_pinned=True)[:3])
    novos = list(base.filter(is_pinned=False)[:6])
    # Reconhecimento (antes "Elogios Recentes"): os mesmos 12 mais recentes da faixa da home do
    # portal e o total da rede (communications.views.home_feed, 23/11/2026).
    total_reconhecimentos = 0
    try:
        from compliments.models import Compliment
        ativos = Compliment.objects.filter(is_active=True)
        elogios = list(ativos.select_related('from_user', 'from_user__sector', 'to_user', 'to_user__sector', 'to_sector')
                       .order_by('-created_at')[:RECONHECIMENTOS_NA_HOME])
        total_reconhecimentos = ativos.count()
    except Exception:  # noqa: BLE001 — sem o app de elogios a home segue
        elogios = []
    lidos, curtidos = _marcas_de_comunicados(user, fixados + novos)
    # Nenhum popup nem trava para o SUPERADMIN (portal_popups/context_processors.py, 23/11/2026): o
    # aviso de comunicado obrigatório também não aparece para ele; em troca, como o botão da home do
    # portal, ele vê quantos avisos deixaram de aparecer.
    superadmin = e_superadmin(user)
    pendentes = [] if superadmin else list(comunicados_pendentes(user).values('id', 'title')[:5])
    avisos_ocultos = []
    if superadmin:
        try:
            from portal_popups.context_processors import avisos_ocultos_do_superadmin
            avisos_ocultos = [{'titulo': a['titulo'], 'texto': dados.texto_do_html(a.get('texto') or '', 200),
                               'url': a.get('url') or None, 'rotulo': a.get('rotulo') or 'Abrir',
                               'bloqueante': bool(a.get('bloqueante'))}
                              for a in avisos_ocultos_do_superadmin(user)]
        except Exception:  # noqa: BLE001 — a lista é só informativa
            avisos_ocultos = []
    return Response({
        'usuario': dados.pessoa(request, user, completo=True),
        'chamados': contagem,
        'chamados_recentes': [dados.chamado_resumo(request, t) for t in recentes],
        'comunicados_fixados': [dados.comunicado_resumo(request, c, lidos, curtidos) for c in fixados],
        'comunicados': [dados.comunicado_resumo(request, c, lidos, curtidos) for c in novos],
        'elogios': [dados.elogio(request, e) for e in elogios],
        'total_reconhecimentos': total_reconhecimentos,
        'saudacao': _saudacao(),
        'avisos_ocultos': avisos_ocultos,
        # Saldo C$ no cartão do perfil: a home do portal esconde de PADRÃO, ADMINISTRATIVO e SUPERVISOR.
        'saldo_cs': (str(user.balance_cs) if user.hierarchy not in ('PADRAO', 'ADMINISTRATIVO', 'SUPERVISOR')
                     and getattr(user, 'balance_cs', None) is not None else None),
        # Quem cria comunicado na web (communications.views.create_communication_view).
        'pode_criar_comunicado': bool(user.can_create_communications()),
        'comunicados_obrigatorios': [{'id': c['id'], 'titulo': c['title']} for c in pendentes],
        'notificacoes_nao_lidas': _nao_lidas(user),
    })


# ── Chamados ──────────────────────────────────────────────────────────────────

def _pode_comentar(user, ticket):
    """A mesma pergunta de tickets.views.add_comment_view."""
    from tickets.permissions import e_auxiliar_administrativo, pode_ver_chamado, setores_pelo_setor
    if e_auxiliar_administrativo(user):
        return pode_ver_chamado(user, ticket)
    return bool(
        user.can_view_all_tickets()
        or (user.can_view_sector_tickets() and ticket.sector_id == user.sector_id
            and ticket.sector_id in setores_pelo_setor(user))
        or ticket.created_by_id == user.id
        or user in ticket.get_all_assigned_users())


@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def chamados(request):
    if request.method == 'POST':
        return _abrir_chamado(request)
    user = request.user
    p = request.query_params
    setor = p.get('setor') if str(p.get('setor') or '').isdigit() else ''
    categoria = p.get('categoria') if str(p.get('categoria') or '').isdigit() else ''
    responsavel = p.get('responsavel') or ''
    avancado = user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']   # tickets_list_view: can_use_advanced_filters
    base = chamados_visiveis(user)
    # O SUPERVISOR que filtra por setor/categoria/responsável enxerga o resultado mesmo fora dos
    # setores dele (tickets.views.tickets_list_view: supervisor_cross_sector_active).
    from tickets.permissions import e_auxiliar_administrativo
    if user.hierarchy == 'SUPERVISOR' and (setor or categoria or responsavel) and not e_auxiliar_administrativo(user):
        from tickets.models import Ticket
        base = Ticket.objects.all()
    visiveis = chamados_visiveis(user)
    qs = base.select_related('sector', 'category', 'created_by', 'assigned_to',
                             'created_by__sector', 'assigned_to__sector')
    escopo = p.get('escopo') or 'todos'

    def filtrar_escopo(qs):
        if escopo == 'meus':
            return qs.filter(created_by=user)
        if escopo == 'comigo':
            return qs.filter(Q(assigned_to=user) | Q(additional_assignments__user=user,
                                                     additional_assignments__is_active=True))
        if escopo == 'setor':
            # "Do meu setor" (origem=setor da web): os setores da pessoa, menos os que ela abriu.
            from tickets.permissions import setores_do_usuario
            return qs.filter(sector_id__in=setores_do_usuario(user)).exclude(created_by=user)
        return qs

    busca = (p.get('busca') or '').strip()

    def filtrar_busca(qs):
        if not busca:
            return qs
        filtro = Q(title__icontains=busca) | Q(description__icontains=busca)
        if busca.lstrip('#').isdigit():
            filtro |= Q(pk=int(busca.lstrip('#')))
        return qs.filter(filtro)

    qs = filtrar_escopo(qs)
    situacao = p.get('situacao') or 'abertos'
    if situacao == 'abertos':
        qs = qs.filter(status__in=dados.STATUS_EM_ABERTO)
    elif situacao == 'concluidos':
        qs = qs.filter(status__in=dados.STATUS_CONCLUIDOS)
    status_exatos = [x for x in (p.get('status') or '').split(',') if x in (
        'ABERTO', 'EM_ANDAMENTO', 'RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO', 'AGUARDANDO_APROVACAO', 'REABERTO')]
    if status_exatos:
        qs = qs.filter(status__in=status_exatos)
    # URGENTE: o cartão "Urgentes" da web (tickets.views._cartoes_da_lista) filtra por ele.
    prioridade = p.get('prioridade') if p.get('prioridade') in ('BAIXA', 'MEDIA', 'ALTA', 'CRITICA', 'URGENTE') else ''
    if prioridade:
        qs = qs.filter(priority=prioridade)
    if setor:
        # Setor: SUPERVISOR para cima filtra qualquer um; os outros só os próprios (tickets_list_view).
        from tickets.permissions import setores_do_usuario
        if avancado or user.can_view_all_tickets() or int(setor) in setores_do_usuario(user):
            qs = qs.filter(sector_id=setor)
    if categoria:
        qs = qs.filter(category_id=categoria)
    # Etiquetas: o chamado precisa ter TODAS as marcadas (tickets_list_view).
    for tag in [x for x in (p.get('tags') or '').split(',') if x.isdigit()]:
        qs = qs.filter(tags__id=tag)
    from django.utils.dateparse import parse_date
    if parse_date(p.get('de') or ''):
        qs = qs.filter(created_at__date__gte=parse_date(p.get('de')))
    if parse_date(p.get('ate') or ''):
        qs = qs.filter(created_at__date__lte=parse_date(p.get('ate')))
    if avancado:
        if responsavel == 'sem':
            qs = qs.filter(assigned_to__isnull=True)
        elif responsavel.isdigit():
            qs = qs.filter(assigned_to_id=responsavel)
        if p.get('atrasados') == '1':
            qs = qs.filter(due_date__lt=timezone.now()).exclude(status__in=['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO'])
    qs = filtrar_busca(qs).distinct()
    itens, pagina = _pagina(request, qs.order_by('-updated_at', '-id'))
    saida = {'resultados': [dados.chamado_resumo(request, t) for t in itens], **pagina}
    if pagina['pagina'] == 1:
        # Os números do topo de /tickets/ (cc064e37), que também filtram com um toque.
        saida['cartoes'] = _cartoes_da_lista(
            filtrar_busca(filtrar_escopo(visiveis)), situacao, status_exatos, prioridade,
            avancado and p.get('atrasados') == '1', avancado)
    return Response(saida)


def _cartoes_da_lista(escopo, situacao, status_exatos, prioridade, atrasados, avancado):
    """Os cartões do topo da lista da web (``tickets.views._cartoes_da_lista``: mesma conta, mesma ordem, mesmo
    "Atrasados" só para SUPERVISOR e acima), com o filtro de cada um nos parâmetros do app: ``status`` (vírgulas,
    com ``situacao=todos``), ``prioridade`` e ``atrasados=1``. Contam o que a pessoa enxerga no escopo e com a busca;
    os outros filtros ficam de fora, porque tocar no cartão troca esses filtros (como na web)."""
    from urllib.parse import parse_qs

    from tickets.views import _cartoes_da_lista as cartoes_da_web

    atual = (sorted(status_exatos), prioridade or '', bool(atrasados))
    saida = []
    for c in cartoes_da_web(escopo, '', '', 25, status_exatos, prioridade, 'yes' if atrasados else '', avancado):
        q = parse_qs(c['url'].lstrip('?'))
        filtro = {'situacao': 'todos', 'status': ','.join(q.get('status', [])),
                  'prioridade': (q.get('prioridade') or [''])[0], 'atrasados': '1' if q.get('overdue') else ''}
        chave = (sorted(q.get('status', [])), filtro['prioridade'], bool(filtro['atrasados']))
        saida.append({
            'rotulo': c['rotulo'], 'n': c['n'], 'ajuda': c['ajuda'],
            'icone': _ICONE_CARTAO.get(c['rotulo'], 'ticket-outline'),
            'filtro': {k: v for k, v in filtro.items() if v},
            'ativo': chave == atual and (any(chave) or situacao == 'todos'),
        })
    return saida


_ICONE_CARTAO = {'Total': 'ticket-outline', 'Pendentes': 'hourglass-outline', 'Abertos': 'folder-open-outline',
                 'Em andamento': 'cog-outline', 'Urgentes': 'warning-outline', 'Atrasados': 'time-outline'}


def _abrir_chamado(request):
    """As regras de tickets.views.ticket_create_fixed_view: setor + categoria (ou "para uma pessoa",
    que dispensa a categoria), cópia para alguém, loja/local obrigatório na Manutenção,
    responsável no local e telefone.

    Formulário padronizado (13/12/2026, tickets/formularios.py): se a categoria tem formulário e o app
    manda ``campos`` ({chave: valor}, objeto ou JSON; arquivos em ``campo_<chave>``), valida igual à
    web e monta a descrição pelos campos (``descricao`` vira "Informações adicionais"). Sem ``campos``
    segue o texto livre de sempre, enquanto a categoria permitir o modelo antigo."""
    import json

    from django.contrib.auth import get_user_model
    from django.utils.html import escape, linebreaks

    from tickets import formularios

    from tickets.models import Category, Ticket, TicketAssignment, TicketAttachment, TicketLog
    from users.models import Sector

    user = request.user
    titulo = (request.data.get('titulo') or '').strip()
    descricao = (request.data.get('descricao') or '').strip()
    prioridade = request.data.get('prioridade') or 'MEDIA'
    local = (request.data.get('local') or '').strip() or None
    erros = {}
    if not titulo:
        erros['titulo'] = 'Dê um título ao chamado.'
    elif len(titulo) > 200:
        erros['titulo'] = 'Use no máximo 200 caracteres.'
    setor = Sector.objects.filter(pk=request.data.get('setor') or 0).first()
    if setor is None:
        erros['setor'] = 'Escolha o setor.'
    ativos = get_user_model().objects.filter(is_active=True).exclude(pk=user.pk)
    para_pessoa = ativos.filter(pk=request.data.get('para_pessoa') or 0).first()
    if request.data.get('para_pessoa') and para_pessoa is None:
        erros['para_pessoa'] = 'Pessoa não encontrada.'
    copia = ativos.filter(pk=request.data.get('copia') or 0).first()
    categoria = (Category.objects.filter(pk=request.data.get('categoria') or 0, sector=setor, is_active=True).first()
                 if setor else None)
    # Categoria só é obrigatória quando o chamado é para o setor inteiro (ticket_create_fixed_view).
    if setor and categoria is None and para_pessoa is None:
        erros['categoria'] = 'Escolha a categoria.'
    campos_form = formularios.campos_da_categoria(categoria)
    enviados = request.data.get('campos')
    if isinstance(enviados, str):
        try:
            enviados = json.loads(enviados or '{}')
        except ValueError:
            enviados = None
            erros['campos'] = 'Envio dos campos inválido.'
    usar_form = bool(campos_form) and (isinstance(enviados, dict) or not categoria.permitir_modelo_antigo)
    respostas = []
    if usar_form:
        dados_form = {f'campo_{k}': v for k, v in (enviados if isinstance(enviados, dict) else {}).items()
                      if isinstance(v, (str, int, float))}
        respostas, erros_form = formularios.ler_respostas(campos_form, dados_form, request.FILES)
        erros.update({f'campo_{k}': v for k, v in erros_form.items()})
    elif not descricao:
        erros['descricao'] = 'Descreva o que precisa.'
    if setor and setor.name.strip().lower() in ('manutenção', 'manutencao') and not local:
        erros['local'] = 'Informe a loja/local para a Manutenção.'
    if prioridade not in dict(Ticket.PRIORITY_CHOICES):
        erros['prioridade'] = 'Prioridade inválida.'
    arquivos = request.FILES.getlist('anexos')
    if len(arquivos) > MAX_ANEXOS:
        erros['anexos'] = f'Envie no máximo {MAX_ANEXOS} arquivos.'
    elif any(a.size > MAX_ANEXO for a in arquivos):
        erros['anexos'] = 'Cada arquivo pode ter até 50 MB.'
    if erros:
        return _erro('Confira os campos destacados.', campos=erros)

    if usar_form:
        descricao = formularios.descricao_html(respostas, linebreaks(escape(descricao)) if descricao else '')
    with transaction.atomic():
        ticket = Ticket.objects.create(
            title=titulo, description=descricao, sector=setor, category=categoria, created_by=user,
            requires_approval=bool(categoria and categoria.requires_approval),
            assigned_to=para_pessoa,
            solution_time_hours=(categoria.default_solution_time_hours if categoria else None) or 24,
            priority=prioridade, store_location=local,
            responsible_person=(request.data.get('responsavel_local') or '').strip() or None,
            phone=(request.data.get('telefone') or '').strip() or None)
        if copia:
            TicketAssignment.objects.create(ticket=ticket, user=copia, assigned_by=user, is_active=True)
        for arquivo in arquivos:
            TicketAttachment.objects.create(
                ticket=ticket, file=arquivo, original_filename=arquivo.name, file_size=arquivo.size,
                content_type=getattr(arquivo, 'content_type', '') or '', uploaded_by=user)
        if respostas:
            formularios.gravar_respostas(ticket, respostas, user)
        TicketLog.objects.create(ticket=ticket, user=user, new_status='ABERTO', observation='Chamado criado')
    log_action(user, 'TICKET_CREATE', f'Chamado criado pelo app: #{ticket.id} - {ticket.title}', request)
    ticket = Ticket.objects.select_related('sector', 'category', 'created_by', 'assigned_to').get(pk=ticket.pk)
    return Response(dados.chamado_resumo(request, ticket), status=status.HTTP_201_CREATED)


def acoes_do_chamado(user, ticket):
    """O que a pessoa pode fazer no chamado — as mesmas condições da tela de detalhe da web
    (tickets.views.ticket_detail_view e templates/tickets/detail.html:444-690). Quem decide de
    verdade continua sendo a view web de cada ação, chamada pelo app (api_mobile/nucleo_chamados.py)."""
    from tickets.permissions import e_auxiliar_administrativo, setores_pelo_setor

    atendentes = ticket.get_all_assigned_users()
    sou_responsavel = ticket.assigned_to_id == user.id
    sou_atendente = user in atendentes
    setor_ou_todos = user.can_view_sector_tickets() or user.can_view_all_tickets()
    setores = setores_pelo_setor(user)
    pode_anexar = bool(user.can_view_all_tickets()
                       or (user.can_view_sector_tickets() and ticket.sector_id in setores)
                       or ticket.created_by_id == user.id or sou_responsavel or sou_atendente
                       or e_auxiliar_administrativo(user))     # só chega aqui o chamado que ele enxerga
    # "Ações Rápidas" (detail.html:653): setor/atendente, com o chamado ainda não fechado.
    painel = bool((user.can_view_sector_tickets() or sou_responsavel or sou_atendente) and ticket.status != 'FECHADO')
    pode_resolver = painel and ((ticket.status == 'EM_ANDAMENTO' and sou_responsavel) or setor_ou_todos)
    concluido = ticket.status in ('RESOLVIDO', 'FECHADO', 'AGUARDANDO_APROVACAO', 'ENCERRADO_SEM_SOLUCAO')
    proximos = []
    if painel and ticket.status not in ('FECHADO', 'RESOLVIDO'):   # "Atualizar Status" (detail.html:679 e :964-972)
        if ticket.status == 'ABERTO':
            proximos.append({'valor': 'EM_ANDAMENTO', 'rotulo': 'Em andamento'})
        if ticket.status == 'EM_ANDAMENTO':
            proximos.append({'valor': 'ABERTO', 'rotulo': 'Aberto'})
        proximos.append({'valor': 'FECHADO', 'rotulo': 'Fechar (Admin)'})
    return {
        'assumir': bool(ticket.can_assume(user)),
        'atribuir': bool(user.can_view_sector_tickets() or user.can_view_all_tickets() or sou_responsavel),
        'anexar': pode_anexar,
        'etiquetar': bool(user.can_view_all_tickets() or ticket.created_by_id == user.id or sou_responsavel
                          or user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']),
        'prioridade': bool(sou_responsavel or sou_atendente),
        # Aprovar / reprovar a solução: só quem abriu, com o chamado resolvido (detail.html:466).
        'aprovar_solucao': bool(ticket.status == 'RESOLVIDO' and ticket.created_by_id == user.id),
        'resolver': bool(pode_resolver),
        'encerrar_sem_solucao': bool(pode_resolver and ticket.status != 'ENCERRADO_SEM_SOLUCAO'),
        'reabrir': bool(concluido and (sou_responsavel or setor_ou_todos)),
        'mudar_status': proximos,
        # Responder (detail.html:692): fora de fechado/resolvido/aguardando aprovação.
        'responder': bool(_pode_comentar(user, ticket)
                          and ticket.status not in ('FECHADO', 'AGUARDANDO_APROVACAO', 'RESOLVIDO')),
        'editar': user.hierarchy == 'SUPERADMIN',     # tickets.views.ticket_edit_view
        'excluir': user.hierarchy == 'SUPERADMIN',    # tickets.views.ticket_delete_view
        'despesa': _despesa_do_chamado(user, ticket),
        'gasto_cartao': _gasto_cartao_do_chamado(user, ticket),
    }


def _gasto_cartao_do_chamado(user, ticket):
    """"Importar gasto no cartão" (tickets/gasto_cartao.py, 15/12/2026): chamado da categoria 99 (Compras no Cartão de
    Crédito), para quem gere os cartões, concilia cartões no Financeiro ou lança contas a pagar. O pop-up (campos lidos
    do chamado, cartões ativos, anexos) é o da web: o app abre o chamado no portal. ``ja`` = o gasto que já saiu dele."""
    try:
        from tickets import gasto_cartao as gc
        if not gc.e_cartao(ticket) or not gc.pode_importar_gasto(user):
            return None
        ja = gc.gasto_do_chamado(ticket)       # as mesmas perguntas de gc.contexto_do_chamado, sem ler o chamado
    except Exception:  # noqa: BLE001 — o detalhe do chamado nunca cai por causa do botão
        return None
    from django.urls import reverse
    return {'pode': True, 'ja': ({'id': ja.pk, 'final': ja.cartao.last4, 'cartao_id': ja.cartao_id,
                                  'url_web': reverse('financeiro:cartoes_credito') + f'?gasto={ja.pk}#gasto-{ja.pk}'}
                                 if ja else None)}


def _despesa_do_chamado(user, ticket):
    """"Inserir despesa através deste chamado" (tickets/conta_pagar.py, 10/12/2026): Contas a Pagar e Compras no
    Cartão, só para quem lança contas a pagar no Financeiro (pagar.editar). O pop-up (plano de contas, parcelas,
    rateio) é o da web: o app abre o chamado no portal. ``ja`` = o título que já saiu do chamado."""
    try:
        from tickets import conta_pagar as cp
        if not cp.e_conta_pagar(ticket) or not cp.pode_importar(user):
            return None
        ja = cp.titulo_importado(ticket)
    except Exception:  # noqa: BLE001 — o detalhe do chamado nunca cai por causa do botão
        return None
    from django.urls import reverse
    return {'pode': True, 'ja': ({'id': ja.pk, 'rotulo': cp._numero_do_titulo(ja),
                                  'url_web': reverse('financeiro:titulo', args=[ja.pk])} if ja else None)}


def detalhe_do_chamado(request, ticket):
    from tickets.models import Ticket

    user = request.user
    comentarios = ticket.comments.select_related('user', 'user__sector', 'excluido_por').order_by('created_at')
    anexos = ticket.attachments.select_related('uploaded_by').order_by('uploaded_at')
    logs = ticket.logs.select_related('user').order_by('-created_at')[:50]
    status_nome = dict(Ticket.STATUS_CHOICES)

    def comentario(c):
        excluido = c.excluido_em is not None
        ve_texto = not excluido or c.pode_ver_original(user)
        return {
            'id': c.pk, 'texto': c.comment if ve_texto else '', 'tipo': c.comment_type,
            'tipo_nome': c.get_comment_type_display(),
            'autor': dados.pessoa(request, c.user), 'criado_em': dados.iso(c.created_at),
            'sou_eu': c.user_id == user.id,
            'pode_excluir': c.pode_excluir(user),
            'excluido': excluido,
            'excluido_info': ((f'Excluído por {c.excluido_por.get_full_name() if c.excluido_por else "—"} em '
                               f'{timezone.localtime(c.excluido_em).strftime("%d/%m/%Y %H:%M")}'
                               + (f' · {c.motivo_exclusao}' if c.motivo_exclusao else '')) if excluido else None),
        }

    return {
        **dados.chamado_resumo(request, ticket),
        'descricao': ticket.description,
        'solucao': ticket.solution or None,
        'local': ticket.store_location or None,
        'responsavel_local': getattr(ticket, 'responsible_person', None) or None,
        'telefone': getattr(ticket, 'phone', None) or None,
        'setor_id': ticket.sector_id,
        'categoria_id': ticket.category_id,
        'motivo_encerramento': ticket.get_motivo_encerramento_display() if ticket.motivo_encerramento else None,
        'detalhe_encerramento': ticket.detalhe_encerramento or None,
        'auxiliares': [dados.pessoa(request, u) for u in ticket.get_all_assigned_users()
                       if u and u.pk != ticket.assigned_to_id],
        'tags': [{'id': t.pk, 'nome': t.nome, 'cor': getattr(t, 'cor', None)} for t in ticket.tags.all()],
        # Excluído continua na conversa como registro (quem, quando); o texto só para quem pode ver.
        'comentarios': [comentario(c) for c in comentarios],
        'anexos': [{
            'id': a.pk, 'nome': a.original_filename, 'tamanho': a.file_size,
            'tipo': a.content_type, 'url': dados.url_absoluta(request, a.file),
            'enviado_em': dados.iso(a.uploaded_at),
            'enviado_por': a.uploaded_by.get_full_name() if a.uploaded_by_id else None,
            'pode_apagar': a.pode_apagar(user),
        } for a in anexos],
        'historico': [{
            'id': lg.pk, 'de': status_nome.get(lg.old_status) if lg.old_status else None,
            'para': status_nome.get(lg.new_status, lg.new_status), 'observacao': lg.observation or '',
            'quem': lg.user.get_full_name() if lg.user_id else None, 'em': dados.iso(lg.created_at),
        } for lg in logs],
        'pode_comentar': _pode_comentar(user, ticket),
        'acoes': acoes_do_chamado(user, ticket),
        'url_web': f'/tickets/{ticket.pk}/',
    }


def chamado_visivel_ou_404(user, pk):
    from tickets.models import Ticket
    from tickets.permissions import pode_ver_chamado

    ticket = get_object_or_404(
        Ticket.objects.select_related('sector', 'category', 'created_by', 'assigned_to',
                                      'created_by__sector', 'assigned_to__sector'), pk=pk)
    if not pode_ver_chamado(user, ticket):
        raise Http404
    return ticket


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def chamado(request, pk):
    try:
        ticket = chamado_visivel_ou_404(request.user, pk)
    except Http404:
        return _erro('Você não tem acesso a este chamado.', status.HTTP_404_NOT_FOUND)
    # Abrir conta como visto, como na web (ticket_detail_view → mark_as_viewed).
    ticket.mark_as_viewed(request.user)
    return Response(detalhe_do_chamado(request, ticket))


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def chamado_comentar(request, pk):
    from tickets.models import Ticket, TicketComment

    ticket = get_object_or_404(Ticket, pk=pk)
    if not _pode_comentar(request.user, ticket):
        return _erro('Você não pode comentar neste chamado.', status.HTTP_403_FORBIDDEN)
    texto = (request.data.get('texto') or '').strip()
    if not texto:
        return _erro('Escreva o comentário.')
    # "Tipo de Resposta" da web (detail.html:700): Comentário ou Acompanhamento. Atribuir é outra
    # rota (nucleo_chamados.atribuir), que passa pela mesma add_comment_view.
    tipo = request.data.get('tipo') if request.data.get('tipo') in ('COMMENT', 'FOLLOW_UP') else 'COMMENT'
    comentario = TicketComment.objects.create(ticket=ticket, user=request.user, comment=texto,
                                              comment_type=tipo)
    log_action(request.user, 'TICKET_COMMENT', f'Comentário adicionado ao chamado #{ticket.id} (app)', request)
    return Response({'id': comentario.pk, 'texto': comentario.comment, 'tipo': tipo,
                     'tipo_nome': comentario.get_comment_type_display(),
                     'autor': dados.pessoa(request, request.user), 'criado_em': dados.iso(comentario.created_at),
                     'sou_eu': True, 'pode_excluir': True, 'excluido': False, 'excluido_info': None},
                    status=status.HTTP_201_CREATED)


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def setores(request):
    """Setores que recebem chamado (os que têm categoria ativa)."""
    from users.models import Sector
    lista = (Sector.objects.filter(category__is_active=True).distinct().order_by('name')
             .values('id', 'name'))
    return Response([{'id': s['id'], 'nome': s['name']} for s in lista])


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def categorias(request):
    """O mesmo de /tickets/api/categories-by-sector/. ``formulario`` (13/12/2026): os campos do
    formulário padronizado da categoria (None = texto livre), no formato de tickets.formularios."""
    from tickets.formularios import formulario_json
    from tickets.models import Category
    lista = Category.objects.filter(sector_id=request.query_params.get('setor') or 0, is_active=True).order_by('name')
    return Response([{'id': c.pk, 'nome': c.name, 'descricao_padrao': c.default_description or '',
                      'horas_solucao': c.default_solution_time_hours, 'formulario': formulario_json(c)}
                     for c in lista])


# ── Comunicados ───────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def comunicados(request):
    qs = comunicados_visiveis(request.user)
    if request.query_params.get('fixados') == 'nao':   # o "Feed de Comunicados" da home (sem os fixados)
        qs = qs.filter(is_pinned=False)
    itens, pagina = _pagina(request, qs.order_by('-is_pinned', '-created_at'))
    lidos, curtidos = _marcas_de_comunicados(request.user, itens)
    return Response({'resultados': [dados.comunicado_resumo(request, c, lidos, curtidos) for c in itens], **pagina})


def _comunicado_visivel(user, pk):
    return get_object_or_404(comunicados_visiveis(user), pk=pk)


def _pode_ver_destinatarios(user, c):
    """SUPERADMIN e quem enviou (communications.views._pode_ver_status_dos_destinatarios)."""
    from communications.views import _pode_ver_status_dos_destinatarios
    return _pode_ver_status_dos_destinatarios(user, c)


def _comunicado_aberto_para(user, pk):
    """O comunicado que a pessoa abre: os que chegam a ela e — como na web, que abre qualquer
    comunicado — os que ela pode acompanhar (quem enviou e o SUPERADMIN), mesmo sem ser destinatária."""
    from communications.models import Communication

    c = comunicados_visiveis(user).filter(pk=pk).first()
    if c is not None:
        return c, True
    c = (Communication.objects.select_related('sender', 'sender__sector')
         .prefetch_related('images', 'liked_by').filter(pk=pk).first())
    if c is None or not _pode_ver_destinatarios(user, c):
        raise Http404
    return c, False


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def comunicado(request, pk):
    from communications.models import CommunicationRead

    c, destinatario = _comunicado_aberto_para(request.user, pk)
    # Abrir conta como visualizado, como no portal (communication_detail_view).
    CommunicationRead.objects.get_or_create(communication=c, user=request.user)
    c.viewed_by.add(request.user)
    lidos, curtidos = _marcas_de_comunicados(request.user, [c])
    imagens = [dados.url_absoluta(request, c.image)] if c.image else []
    imagens += [dados.url_absoluta(request, i.image) for i in c.images.all().order_by('order') if i.e_imagem]
    return Response({
        **dados.comunicado_resumo(request, c, lidos, curtidos),
        'texto': dados.texto_do_html(c.message),
        'imagens': [i for i in imagens if i],
        # Status de cada destinatário (ciente, dúvida, abriu, não abriu): só SUPERADMIN e quem enviou.
        'pode_ver_destinatarios': _pode_ver_destinatarios(request.user, c),
        # Quem só acompanha (enviou / SUPERADMIN fora da lista) não marca "Estou ciente".
        'sou_destinatario': destinatario,
        # Editar e excluir: quem enviou ou o SUPERADMIN (edit/delete_communication_view).
        'pode_editar': bool(c.sender_id == request.user.id or request.user.hierarchy == 'SUPERADMIN'),
        'total_comentarios': c.comments.count(),
        'visualizacoes': c.viewed_by.count(),
    })


SITUACOES_DO_DESTINATARIO = ('ESTOU_CIENTE', 'ESTOU_COM_DUVIDA', 'ABRIU', 'NAO_ABRIU')


def _sem_acento(texto):
    import unicodedata
    return ''.join(ch for ch in unicodedata.normalize('NFKD', str(texto or '')) if not unicodedata.combining(ch)).lower()


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def comunicado_destinatarios(request, pk):
    """Status de cada destinatário do comunicado — o painel do detalhe na web
    (communications.views._status_dos_destinatarios), com filtro por situação, busca e páginas.
    Só para o SUPERADMIN e quem enviou; para os outros o comunicado "não existe" aqui (404)."""
    from communications.models import Communication, CommunicationRead
    from communications.views import _status_dos_destinatarios

    c = get_object_or_404(Communication, pk=pk)
    if not _pode_ver_destinatarios(request.user, c):
        raise Http404
    leituras = CommunicationRead.objects.filter(communication=c).select_related('user', 'user__sector')
    linhas, contagem = _status_dos_destinatarios(c, leituras)
    situacao = request.query_params.get('situacao') or ''
    if situacao in SITUACOES_DO_DESTINATARIO:
        linhas = [x for x in linhas if x['status'] == situacao]
    busca = _sem_acento((request.query_params.get('busca') or '').strip())
    if busca:
        def bate(x):
            u = x['user']
            alvo = ' '.join([u.get_full_name() or '', u.email or '', getattr(u, 'job_title', '') or '',
                             u.sector.name if u.sector_id else ''])
            return all(t in _sem_acento(alvo) for t in busca.split())
        linhas = [x for x in linhas if bate(x)]
    itens, pagina = _pagina(request, linhas)
    return Response({
        'contagem': {'ciente': contagem.get('aware', 0), 'duvida': contagem.get('with_doubt', 0),
                     'abriu': contagem.get('opened', 0), 'nao_abriu': contagem.get('not_viewed', 0),
                     'total': contagem.get('total', 0)},
        'situacoes': [{'valor': v, 'rotulo': r} for v, r in (
            ('', 'Todos'), ('ESTOU_CIENTE', 'Ciente'), ('ESTOU_COM_DUVIDA', 'Com dúvida'),
            ('ABRIU', 'Abriu, sem marcar'), ('NAO_ABRIU', 'Não abriu'))],
        'resultados': [{
            'pessoa': {**dados.pessoa(request, x['user']), 'cargo': getattr(x['user'], 'job_title', '') or None},
            'situacao': x['status'], 'situacao_nome': x['status_display'],
            'aberto_em': dados.iso(x['aberto_em']), 'respondido_em': dados.iso(x['respondido_em']),
        } for x in itens],
        # A planilha (CSV) continua no portal: o detalhe da web exporta com ?exportar=status.
        'url_csv': f'/communications/{c.pk}/?exportar=status',
        **pagina,
    })


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def comunicado_situacao(request, pk):
    """'Estou ciente' / 'Estou com dúvida' (communications.views.update_communication_status)."""
    from communications.models import CommunicationRead

    c = _comunicado_visivel(request.user, pk)
    situacao = request.data.get('situacao')
    if situacao not in ('ESTOU_CIENTE', 'ESTOU_COM_DUVIDA'):
        return _erro('Situação inválida.')
    leitura, _ = CommunicationRead.objects.get_or_create(communication=c, user=request.user)
    leitura.status = situacao
    leitura.save()
    return Response({'situacao': situacao})


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def comunicado_curtir(request, pk):
    c = _comunicado_visivel(request.user, pk)
    if c.liked_by.filter(pk=request.user.pk).exists():
        c.liked_by.remove(request.user)
        curti = False
    else:
        c.liked_by.add(request.user)
        curti = True
    return Response({'curti': curti, 'curtidas': c.liked_by.count()})


# ── Reconhecimento (mural) ───────────────────────────────────────────────────

POR_PAGINA_DO_MURAL = 24


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def reconhecimentos(request):
    """O Mural de Reconhecimento (compliments.views.mural, só @login_required): todos os
    reconhecimentos da rede, filtro Todos/Para mim/Meu setor/Que eu fiz (``ver``), busca (``q``)
    e páginas de 24 — o filtro é o ``_mural_filtrado`` do portal, chamado daqui."""
    from compliments.models import Compliment
    from compliments.views import FILTROS_DO_MURAL, _mural_filtrado

    qs, ver, busca = _mural_filtrado(request._request)
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    paginador = Paginator(qs.select_related('from_user__sector'), POR_PAGINA_DO_MURAL)
    try:
        pagina = paginador.page(numero)
        itens, tem_mais = list(pagina.object_list), pagina.has_next()
    except EmptyPage:
        itens, tem_mais = [], False
    saida = {'resultados': [dados.elogio(request, e) for e in itens], 'pagina': numero,
             'total': paginador.count, 'tem_mais': tem_mais, 'ver': ver, 'busca': busca}
    if numero == 1:
        # Os números do topo do mural (só na 1ª página: o "Carregar mais" não precisa).
        hoje = timezone.localdate()
        ativos = Compliment.objects.filter(is_active=True)
        saida['numeros'] = {
            'total': ativos.count(),
            'no_mes': ativos.filter(created_at__year=hoje.year, created_at__month=hoje.month).count(),
            'para_mim': ativos.filter(to_user=request.user).count(),
        }
        saida['filtros'] = [{'valor': v, 'rotulo': r} for v, r in FILTROS_DO_MURAL]
    return Response(saida)


# ── Notificações ──────────────────────────────────────────────────────────────
# Há dois sistemas no portal: o do sino (notifications.UserNotification) e o
# antigo core.Notification (cursos, documentos, caixa). O app junta os dois; o id
# leva o prefixo da origem ("p-" sino, "c-" antigo).

def _nao_lidas(user):
    from core.models import Notification
    from notifications.models import UserNotification
    return (UserNotification.objects.filter(user=user, is_read=False).count()
            + Notification.objects.filter(user=user, is_read=False).count())


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def notificacoes(request):
    from core.models import Notification
    from notifications.models import UserNotification

    user = request.user
    itens = []
    for un in (UserNotification.objects.filter(user=user).select_related('notification')
               .order_by('-created_at')[:50]):
        n = un.notification
        itens.append({'id': f'p-{un.pk}', 'titulo': n.title, 'mensagem': dados.texto_do_html(n.message, 400),
                      'tipo': n.notification_type, 'lida': un.is_read, 'criada_em': dados.iso(un.created_at),
                      'link': n.action_url or None})
    for n in Notification.objects.filter(user=user).order_by('-created_at')[:50]:
        itens.append({'id': f'c-{n.pk}', 'titulo': n.title, 'mensagem': dados.texto_do_html(n.message, 400),
                      'tipo': n.notification_type, 'lida': n.is_read, 'criada_em': dados.iso(n.created_at),
                      'link': n.related_url or None})
    itens.sort(key=lambda i: i['criada_em'] or '', reverse=True)
    return Response({'resultados': itens[:50], 'nao_lidas': _nao_lidas(user)})


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def notificacao_lida(request, ident):
    from core.models import Notification
    from notifications.models import UserNotification

    origem, _, numero = ident.partition('-')
    if not numero.isdigit() or origem not in ('p', 'c'):
        return _erro('Notificação inválida.', status.HTTP_404_NOT_FOUND)
    modelo = UserNotification if origem == 'p' else Notification
    item = get_object_or_404(modelo, pk=int(numero), user=request.user)
    if not item.is_read:
        item.mark_as_read()
    return Response({'ok': True, 'nao_lidas': _nao_lidas(request.user)})


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def notificacoes_lidas(request):
    from core.models import Notification
    from notifications.models import UserNotification

    agora = timezone.now()
    UserNotification.objects.filter(user=request.user, is_read=False).update(is_read=True, read_at=agora)
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True, read_at=agora)
    return Response({'ok': True, 'nao_lidas': 0})


# ── Módulos ───────────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def modulos(request):
    """Os módulos que a pessoa pode abrir — cada um pela regra do próprio app (api_mobile/modulos)."""
    from .modulos import modulos_do_usuario
    return Response(modulos_do_usuario(request.user))
