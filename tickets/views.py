from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.db import models
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.conf import settings
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from .models import (Ticket, Category, TicketLog, TicketComment, Webhook, TicketView,
                     TicketAssignment, TicketTag)
from .permissions import (ForaDoPadraoRestrito, chamados_restritos, e_auxiliar_administrativo, filtro_do_padrao_restrito,
                          pode_ver_chamado, setores_pelo_setor)
from .serializers import TicketSerializer, CategorySerializer, TicketLogSerializer, TicketCommentSerializer, WebhookSerializer
from users.models import Sector, User
from core.middleware import log_action
from . import formularios
import csv
import io
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
import logging

logger = logging.getLogger(__name__)


# Extensões de vídeo aceitas nos anexos (mesma lista usada na abertura do chamado).
VIDEO_EXTENSIONS = ('.mp4', '.mov', '.avi', '.mkv', '.webm', '.mpeg', '.mpg', '.3gp', '.m4v')


def _arquivo_e_video(arquivo):
    """Detecta vídeo pela extensão (o MIME vem vazio/errado em vários navegadores)."""
    nome = (getattr(arquivo, 'name', '') or '').lower()
    if nome.endswith(VIDEO_EXTENSIONS):
        return True
    tipo = (getattr(arquivo, 'content_type', '') or '').lower()
    return tipo.startswith('video/')


# Chave da lista filtrada guardada na sessão. O botão "Voltar" do detalhe
# precisa dela porque as ações do chamado (concluir, mudar status, comentar)
# redirecionam para o próprio detalhe e derrubam o `?next=` da URL — sem isso,
# depois de concluir um chamado a pessoa voltava para a lista sem os filtros.
SESSAO_LISTA_CHAMADOS = 'tickets_ultima_lista'


def _retorno_seguro(url, padrao='/tickets/'):
    """Só devolve caminho interno do próprio portal.

    O `next` chega pela URL e é usado tanto em href quanto em redirect: aceitar
    endereço absoluto abriria um redirecionamento para fora do site.
    """
    if not url:
        return padrao
    url = url.strip()
    # Barra dupla ou barra invertida no começo viram "//site.com" no navegador.
    if not url.startswith('/') or url.startswith('//') or url.startswith('/\\'):
        return padrao
    return url


def _cartoes_da_lista(escopo, origem, search, per_page, status, prioridade, overdue, com_atrasados):
    """Os cartões do topo de /tickets/ (Total, Pendentes, Abertos...): quantos são e o link que filtra.

    Contam o que a pessoa enxerga na aba aberta (``origem``) e com a busca digitada; os outros filtros
    ficam de fora, porque clicar no cartão troca esses filtros. Uma consulta só para todos os números.
    """
    from urllib.parse import urlencode

    conta = lambda q=None: models.Count('pk', filter=q) if q is not None else models.Count('pk')  # noqa: E731
    encerrados = ['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO']
    n = Ticket.objects.filter(pk__in=escopo.order_by().values('pk')).aggregate(
        total=conta(),
        abertos=conta(models.Q(status='ABERTO')),
        andamento=conta(models.Q(status='EM_ANDAMENTO')),
        urgentes=conta(models.Q(priority='URGENTE')),
        atrasados=conta(models.Q(due_date__lt=timezone.now()) & ~models.Q(status__in=encerrados)),
    )
    cartoes = [
        ('Total', 'fa-ticket-alt', n['total'], {}, 'Todos os chamados que você enxerga'),
        ('Pendentes', 'fa-hourglass-half', n['abertos'] + n['andamento'], {'status': ['ABERTO', 'EM_ANDAMENTO']},
         'Abertos e em andamento'),
        ('Abertos', 'fa-folder-open', n['abertos'], {'status': ['ABERTO']}, 'Ainda ninguém começou'),
        ('Em andamento', 'fa-cogs', n['andamento'], {'status': ['EM_ANDAMENTO']}, 'Alguém já está cuidando'),
        ('Urgentes', 'fa-triangle-exclamation', n['urgentes'], {'prioridade': 'URGENTE'}, 'Com prioridade urgente'),
    ]
    if com_atrasados:   # o filtro de prazo só vale para SUPERVISOR e acima
        cartoes.append(('Atrasados', 'fa-clock', n['atrasados'], {'overdue': 'yes'}, 'Passaram do prazo'))
    fixos = {k: v for k, v in (('origem', origem), ('search', search), ('per_page', per_page if per_page != 25 else ''))
             if v}
    atual = {k: v for k, v in (('status', sorted(status)), ('prioridade', prioridade), ('overdue', overdue)) if v}
    return [{'rotulo': rotulo, 'icone': icone, 'n': quantos, 'ajuda': ajuda, 'ativo': atual == filtro,
             'url': '?' + urlencode({**fixos, **filtro}, doseq=True)}
            for rotulo, icone, quantos, filtro, ajuda in cartoes]


@login_required
def tickets_list_view(request):
    user = request.user

    # Guarda a lista como ela está agora (filtros, busca, página) para o
    # detalhe saber para onde voltar depois de qualquer ação.
    request.session[SESSAO_LISTA_CHAMADOS] = request.get_full_path()
    
    # Filtros de pesquisa
    search = request.GET.get('search', '')
    status_filter = request.GET.getlist('status')  # Mudado para getlist para múltiplos valores
    origem_filter = request.GET.get('origem', '')
    categoria_filter = request.GET.get('categoria', '')
    # Etiquetas: várias de uma vez, e o chamado precisa ter TODAS as marcadas —
    # quem procura "nota fiscal + reembolso" quer os dois, não a soma.
    tag_filter = [v for v in request.GET.getlist('tag') if str(v).isdigit()]
    setor_filter = request.GET.get('setor', '')
    prioridade_filter = request.GET.get('prioridade', '')
    carteira_filter = request.GET.get('carteira', '')
    atribuidos_filter = request.GET.get('atribuidos', '')  # Novo filtro para chamados atribuídos
    
    # Filtros avançados para SUPERADMIN - definir logo no início
    created_by_filter = request.GET.get('created_by', '')
    created_by_sector_filter = request.GET.get('created_by_sector', '')
    assigned_to_filter = request.GET.get('assigned_to', '')
    date_from_filter = request.GET.get('date_from', '')
    date_to_filter = request.GET.get('date_to', '')
    user_hierarchy_filter = request.GET.get('user_hierarchy', '')
    has_attachments_filter = request.GET.get('has_attachments', '')
    has_comments_filter = request.GET.get('has_comments', '')
    overdue_filter = request.GET.get('overdue', '')
    duplicates_filter = request.GET.get('duplicates', '')

    # Filtro "Loja" (múltipla seleção) - setores cujo nome contém "Loja"
    loja_filter = request.GET.getlist('loja')

    # Capacidade de usar os filtros avançados (antes restritos ao SUPERADMIN).
    # SUPERVISOR e ADMIN passam a ter os mesmos filtros do SUPERADMIN.
    can_use_advanced_filters = user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']

    # Para SUPERVISOR: quando um filtro que "aponta" para setor/loja/usuário está ativo,
    # a busca deve mostrar os chamados correspondentes MESMO que o supervisor não tenha
    # acesso àquele setor. Nesse caso, a base de chamados é expandida para todos.
    # (ADMIN/SUPERADMIN já enxergam todos os chamados por padrão.)
    supervisor_cross_sector_active = (
        user.hierarchy == 'SUPERVISOR' and any([
            setor_filter,
            loja_filter,
            created_by_sector_filter,
            categoria_filter,
            created_by_filter,
            assigned_to_filter,
            user_hierarchy_filter,
        ])
    )

    # Filtro base: TODOS os usuários sempre veem seus próprios chamados
    base_filter = models.Q(created_by=user)
    
    # Filtrar tickets baseado na hierarquia do usuário
    if user.can_view_all_tickets():
        # Admin vê todos os tickets (incluindo fechados)
        tickets = Ticket.objects.all()
    elif chamados_restritos(user):
        # PADRÃO fora do grupo GERENTES: o que abriu, o que atende (responsável,
        # auxiliar ou cópia) e o setor de atendimento — a fila da loja não.
        # O filtro é aqui, na base: busca, abas, contadores e paginação saem dela.
        tickets = Ticket.objects.filter(filtro_do_padrao_restrito(user)).distinct()
    elif user.can_view_sector_tickets():
        # Supervisores veem: seus próprios tickets + TODOS os tickets dos setores (independente de atribuição) + tickets atribuídos
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)

        tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets
            models.Q(sector__in=user_sectors) |  # TODOS os tickets dos setores
            models.Q(assigned_to=user) |  # Tickets atribuídos diretamente a mim
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)  # Atribuições adicionais
        ).distinct()
    else:
        # Usuários comuns veem: seus próprios tickets + tickets do setor (sem atribuição específica) + tickets atribuídos
        # Excluindo tickets fechados
        tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets
            models.Q(sector=user.sector, assigned_to__isnull=True) |  # Tickets do setor SEM atribuição específica
            models.Q(assigned_to=user) |  # Tickets atribuídos diretamente a mim
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)  # Atribuições adicionais
        ).exclude(status='FECHADO').distinct()

    # O que a pessoa enxerga sem filtro nenhum: base dos números do topo.
    visiveis = tickets
    if supervisor_cross_sector_active and not chamados_restritos(user) and not user.can_view_all_tickets():
        # Supervisor filtrando por setor/loja/solicitante/responsável: liberar todos os
        # chamados para que o resultado do filtro apareça mesmo em setores sem acesso direto.
        tickets = Ticket.objects.all()
    
    # Aplicar filtros adicionais
    
    # Filtro por origem
    def filtrar_origem(qs):
        if origem_filter == 'meus':
            return qs.filter(created_by=user)
        if origem_filter == 'setor':
            # Tickets dos setores do usuário (excluindo os próprios)
            meus_setores = list(user.sectors.all())
            if user.sector:
                meus_setores.append(user.sector)
            return qs.filter(sector__in=meus_setores).exclude(created_by=user)
        return qs

    tickets = filtrar_origem(tickets)
    
    # Filtro por chamados atribuídos (atribuído a mim)
    if atribuidos_filter == 'sim':
        tickets = tickets.filter(
            models.Q(assigned_to=user) |
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)
        ).distinct()
    
    # Filtro por status - suporte para múltiplos valores
    if status_filter:
        if 'abertos' in status_filter:
            tickets = tickets.filter(status='ABERTO')
        elif 'nao_resolvidos' in status_filter:
            tickets = tickets.exclude(status__in=['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO'])
        else:
            # Filtrar por múltiplos status específicos
            valid_statuses = [s for s in status_filter if s in ['ABERTO', 'EM_ANDAMENTO', 'RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO']]
            if valid_statuses:
                tickets = tickets.filter(status__in=valid_statuses)
    
    # Filtro por categoria - SUPERADMINs podem filtrar por qualquer categoria
    if categoria_filter:
        if user.hierarchy == 'SUPERADMIN' or user.can_view_all_tickets():
            # SUPERADMIN pode filtrar por qualquer categoria
            tickets = tickets.filter(category_id=categoria_filter)
        else:
            # Outros usuários só podem filtrar pelas categorias que têm acesso
            tickets = tickets.filter(category_id=categoria_filter)
    
    if tag_filter:
        for tag_id in tag_filter:
            tickets = tickets.filter(tags__id=tag_id)
        tickets = tickets.distinct()

    # Filtro por setor - SUPERVISOR e acima podem filtrar por qualquer setor
    if setor_filter:
        if user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN'] or user.can_view_all_tickets():
            # SUPERVISOR/ADMIN/SUPERADMIN podem filtrar por qualquer setor
            tickets = tickets.filter(sector_id=setor_filter)
        else:
            # Outros usuários só podem filtrar pelos setores que têm acesso
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            sector_ids = [s.id for s in user_sectors] if user_sectors else []
            if int(setor_filter) in sector_ids:
                tickets = tickets.filter(sector_id=setor_filter)

    # Filtro por Loja (múltipla seleção) - SUPERVISOR e acima
    if loja_filter and can_use_advanced_filters:
        loja_ids = [int(x) for x in loja_filter if str(x).isdigit()]
        if loja_ids:
            tickets = tickets.filter(sector_id__in=loja_ids)

    # Filtro por prioridade
    if prioridade_filter:
        tickets = tickets.filter(priority=prioridade_filter)
    
    # Filtro por carteira específica (chamados direcionados PARA setores da carteira selecionada)
    if carteira_filter:
        from communications.models import CommunicationGroup
        try:
            # Buscar o grupo de carteira específico pelo ID
            carteira_group = CommunicationGroup.objects.get(id=carteira_filter)
            
            # Obter usuários deste grupo de carteira
            carteira_users = carteira_group.members.filter(is_active=True)
            
            # Obter setores onde os usuários da carteira trabalham (corrigir relacionamentos)
            carteira_sectors = Sector.objects.filter(
                models.Q(users__in=carteira_users) |  # Setores ManyToMany
                models.Q(primary_users__in=carteira_users)  # Setor principal (ForeignKey)
            ).distinct()
            
            
            
            # Filtrar chamados que foram direcionados PARA os setores da carteira
            # OU que foram atribuídos a usuários da carteira
            tickets = tickets.filter(
                models.Q(sector__in=carteira_sectors) |  # Chamados para setores da carteira
                models.Q(assigned_to__in=carteira_users) |  # Chamados atribuídos a usuários da carteira
                models.Q(additional_assignments__user__in=carteira_users, additional_assignments__is_active=True)  # Atribuições adicionais
            ).distinct()
            
            
            
        except CommunicationGroup.DoesNotExist:
            pass
        except Exception as e:
            pass
    
    # Filtro por setor do solicitante - disponível apenas para SUPERVISOR e acima
    # IMPORTANTE: Este filtro deve ser aplicado ANTES da paginação
    if created_by_sector_filter and user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']:
        # Filtrar apenas pelo setor PRINCIPAL do usuário que criou o chamado
        tickets = tickets.filter(created_by__sector_id=created_by_sector_filter)
    
    # Filtro por data - disponível para TODOS os usuários
    # IMPORTANTE: Estes filtros devem ser aplicados ANTES da paginação
    if date_from_filter:
        from django.utils.dateparse import parse_date
        date_from = parse_date(date_from_filter)
        if date_from:
            tickets = tickets.filter(created_at__date__gte=date_from)
    
    if date_to_filter:
        from django.utils.dateparse import parse_date
        date_to = parse_date(date_to_filter)
        if date_to:
            tickets = tickets.filter(created_at__date__lte=date_to)
    
    # Filtro por pesquisa
    def filtrar_busca(qs):
        if not search:
            return qs
        return qs.filter(
            models.Q(title__icontains=search) |
            models.Q(description__icontains=search) |
            models.Q(id__icontains=search)
        )

    tickets = filtrar_busca(tickets)
    
    # Aplicar filtros avançados para SUPERVISOR/ADMIN/SUPERADMIN (antes da paginação)
    if can_use_advanced_filters:
        # Filtro por usuário que criou
        if created_by_filter:
            tickets = tickets.filter(created_by_id=created_by_filter)
        
        # Filtro por responsável
        if assigned_to_filter:
            if assigned_to_filter == 'unassigned':
                tickets = tickets.filter(assigned_to__isnull=True)
            else:
                tickets = tickets.filter(assigned_to_id=assigned_to_filter)
        
        # Filtro por hierarquia do usuário
        if user_hierarchy_filter:
            tickets = tickets.filter(created_by__hierarchy=user_hierarchy_filter)
        
        # Filtro por anexos
        if has_attachments_filter == 'yes':
            tickets = tickets.filter(attachments__isnull=False).distinct()
        elif has_attachments_filter == 'no':
            tickets = tickets.filter(attachments__isnull=True)
        
        # Filtro por comentários
        if has_comments_filter == 'yes':
            tickets = tickets.filter(comments__isnull=False).distinct()
        elif has_comments_filter == 'no':
            tickets = tickets.filter(comments__isnull=True)
        
        # Filtro por prazo (em atraso)
        if overdue_filter:
            now = timezone.now()
            if overdue_filter == 'yes':
                # Tickets em atraso (não resolvidos e com data de vencimento passada)
                tickets = tickets.filter(
                    models.Q(due_date__lt=now) & 
                    ~models.Q(status__in=['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO'])
                )
            elif overdue_filter == 'no':
                # Tickets no prazo
                tickets = tickets.filter(
                    models.Q(due_date__gte=now) | 
                    models.Q(status__in=['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO'])
                )
        
        # Filtro por títulos duplicados
        if duplicates_filter == 'yes':
            # Encontrar títulos que aparecem mais de uma vez
            from django.db.models import Count
            duplicate_titles = Ticket.objects.values('title').annotate(
                title_count=Count('id')
            ).filter(title_count__gt=1).values_list('title', flat=True)
            tickets = tickets.filter(title__in=list(duplicate_titles))
    
    # Aplicar ordenação por data de atualização (mais recente primeiro)
    # As etiquetas aparecem em cada linha da lista: sem o prefetch seriam
    # tantas consultas quanto chamados na página.
    tickets = (tickets.select_related('category', 'sector', 'created_by', 'assigned_to')
               .prefetch_related('tags').order_by('-updated_at'))

    # Configurar paginação - permite escolher quantidade por página
    per_page = request.GET.get('per_page', '25')
    try:
        per_page = int(per_page)
        if per_page not in [25, 50, 100, 200]:
            per_page = 25
    except (ValueError, TypeError):
        per_page = 25
    
    paginator = Paginator(tickets, per_page)
    page = request.GET.get('page')
    
    try:
        tickets_page = paginator.page(page)
    except PageNotAnInteger:
        # Se a página não for um inteiro, mostrar a primeira página
        tickets_page = paginator.page(1)
    except EmptyPage:
        # Se a página estiver fora do range, mostrar a última página
        tickets_page = paginator.page(paginator.num_pages)
    
    # Preservar parâmetros de filtro para a paginação
    filter_params = {}
    if per_page != 25:
        filter_params['per_page'] = per_page
    if search:
        filter_params['search'] = search
    if status_filter:
        # Para múltiplos valores, precisamos tratá-los de forma especial na URL
        for status in status_filter:
            filter_params.setdefault('status', []).append(status)
    if origem_filter:
        filter_params['origem'] = origem_filter
    if categoria_filter:
        filter_params['categoria'] = categoria_filter
    if tag_filter:
        filter_params['tag'] = tag_filter
    if setor_filter:
        filter_params['setor'] = setor_filter
    if prioridade_filter:
        filter_params['prioridade'] = prioridade_filter
    if carteira_filter:
        filter_params['carteira'] = carteira_filter
    if atribuidos_filter:
        filter_params['atribuidos'] = atribuidos_filter
    if loja_filter:
        for loja_id in loja_filter:
            filter_params.setdefault('loja', []).append(loja_id)

    # Filtros de data disponíveis para TODOS os usuários
    if date_from_filter:
        filter_params['date_from'] = date_from_filter
    if date_to_filter:
        filter_params['date_to'] = date_to_filter
    
    # Filtro por setor solicitante - disponível apenas para SUPERVISOR e acima
    if created_by_sector_filter and user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']:
        filter_params['created_by_sector'] = created_by_sector_filter
    
    # Filtros avançados para SUPERVISOR/ADMIN/SUPERADMIN
    if can_use_advanced_filters:
        if created_by_filter:
            filter_params['created_by'] = created_by_filter
        if assigned_to_filter:
            filter_params['assigned_to'] = assigned_to_filter
        if user_hierarchy_filter:
            filter_params['user_hierarchy'] = user_hierarchy_filter
        if has_attachments_filter:
            filter_params['has_attachments'] = has_attachments_filter
        if has_comments_filter:
            filter_params['has_comments'] = has_comments_filter
        if overdue_filter:
            filter_params['overdue'] = overdue_filter
        if duplicates_filter:
            filter_params['duplicates'] = duplicates_filter
    
    # Converter parâmetros para query string
    # doseq=True permite múltiplos valores para o mesmo parâmetro (ex: status=ABERTO&status=EM_ANDAMENTO)
    from urllib.parse import urlencode
    filter_query_string = urlencode(filter_params, doseq=True)
    
    # Obter categorias e setores do usuário para os filtros
    user_sectors = list(user.sectors.all())
    if user.sector:
        user_sectors.append(user.sector)
    
    # Remover duplicatas
    user_sectors = list(set(user_sectors))

    # Verificar se é solicitação de exportação (apenas para SUPERADMIN)
    export_format = request.GET.get('export', '')
    if export_format and user.hierarchy == 'SUPERADMIN':
        if export_format == 'csv':
            return export_tickets_csv(tickets)
        elif export_format == 'xlsx':
            return export_tickets_xlsx(tickets)

    # Obter categorias e setores baseado na hierarquia do usuário
    try:
        # Todos os setores para filtro de setor solicitante (disponível para SUPERVISOR e acima)
        if can_use_advanced_filters:
            all_sectors_for_filter = Sector.objects.all().order_by('name')
        else:
            all_sectors_for_filter = []

        # Setores "Loja" para o filtro de loja (múltipla seleção) - SUPERVISOR e acima
        if can_use_advanced_filters:
            loja_sectors = Sector.objects.filter(name__icontains='Loja').order_by('name')
        else:
            loja_sectors = []

        if can_use_advanced_filters:
            # SUPERVISOR/ADMIN/SUPERADMIN podem ver e filtrar por todas as categorias e setores
            user_categories = Category.objects.all().order_by('sector__name', 'name')
            all_categories = Category.objects.all().order_by('sector__name', 'name')
            all_sectors = Sector.objects.all().order_by('name')
            all_users = User.objects.filter(is_active=True).order_by('first_name', 'last_name')
        else:
            # Usuários normais veem apenas as categorias dos seus setores
            user_categories = Category.objects.filter(sector__in=user_sectors).order_by('sector__name', 'name')
            all_categories = user_categories  # Mesma coisa para usuários normais
            all_sectors = user_sectors
            all_users = []  # Usuários normais não precisam desta lista

        # Obter grupos de carteira para todos os usuários (busca case-insensitive)
        from communications.models import CommunicationGroup
        carteira_groups = CommunicationGroup.objects.filter(name__icontains='carteira').order_by('name')

    except Exception as e:
        # Em caso de erro, usar valores padrão vazios
        logger.warning(f"Erro ao carregar categorias e setores: {str(e)}")
        user_categories = []
        all_categories = []
        all_sectors = []
        all_users = []
        carteira_groups = []
        all_sectors_for_filter = []
        loja_sectors = []
    
    # Obter nomes para exibição dos filtros aplicados
    categoria_name = ''
    setor_name = ''
    created_by_name = ''
    assigned_to_name = ''
    created_by_sector_name = ''
    
    if categoria_filter:
        try:
            categoria_obj = Category.objects.get(id=categoria_filter)
            categoria_name = categoria_obj.name
        except Category.DoesNotExist:
            pass
    
    if setor_filter:
        try:
            setor_obj = Sector.objects.get(id=setor_filter)
            setor_name = setor_obj.name
        except Sector.DoesNotExist:
            pass
    
    # Nome do setor solicitante - disponível apenas para SUPERVISOR e acima
    if created_by_sector_filter and user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']:
        try:
            created_by_sector_obj = Sector.objects.get(id=created_by_sector_filter)
            created_by_sector_name = created_by_sector_obj.name
        except Sector.DoesNotExist:
            pass
    
    if created_by_filter and user.hierarchy == 'SUPERADMIN':
        try:
            created_by_obj = User.objects.get(id=created_by_filter)
            created_by_name = created_by_obj.get_full_name()
        except User.DoesNotExist:
            pass
    
    if assigned_to_filter and user.hierarchy == 'SUPERADMIN':
        if assigned_to_filter == 'unassigned':
            assigned_to_name = 'Não Atribuído'
        else:
            try:
                assigned_to_obj = User.objects.get(id=assigned_to_filter)
                assigned_to_name = assigned_to_obj.get_full_name()
            except User.DoesNotExist:
                pass
    
    context = {
        'tickets': tickets_page,
        'user': user,
        'search': search,
        'status': status_filter,
        'origem': origem_filter,
        'categoria': categoria_filter,
        'tag': tag_filter,
        'tags_marcadas': [int(v) for v in tag_filter],
        'tags_disponiveis': TicketTag.objects.filter(ativa=True),
        'setor': setor_filter,
        'prioridade': prioridade_filter,
        'carteira': carteira_filter,
        'atribuidos': atribuidos_filter,
        'loja': loja_filter,
        'loja_sectors': loja_sectors,
        'categoria_name': categoria_name,
        'setor_name': setor_name,
        'user_categories': user_categories,
        'user_sectors': user_sectors,
        'carteira_groups': carteira_groups,
        'paginator': paginator,
        'page_obj': tickets_page,
        'per_page': per_page,
        # Filtro por setor solicitante - disponível para SUPERVISOR e acima
        'created_by_sector': created_by_sector_filter if user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN'] else '',
        'created_by_sector_name': created_by_sector_name,
        'all_sectors_for_filter': all_sectors_for_filter,
        # Filtros avançados para SUPERADMIN
        'created_by': created_by_filter,
        'assigned_to': assigned_to_filter,
        'date_from': date_from_filter,
        'date_to': date_to_filter,
        'user_hierarchy': user_hierarchy_filter,
        'has_attachments': has_attachments_filter,
        'has_comments': has_comments_filter,
        'overdue': overdue_filter,
        'duplicates': duplicates_filter,
        'created_by_name': created_by_name,
        'assigned_to_name': assigned_to_name,
        # Capacidades de filtro (SUPERVISOR/ADMIN/SUPERADMIN têm os filtros avançados)
        'can_use_advanced_filters': can_use_advanced_filters,
        'can_filter_all_sectors': can_use_advanced_filters,
        # Dados completos para SUPERVISOR/ADMIN/SUPERADMIN
        'all_categories': all_categories if can_use_advanced_filters else user_categories,
        'all_sectors': all_sectors if can_use_advanced_filters else user_sectors,
        'all_users': all_users if can_use_advanced_filters else [],
        # Parâmetros de filtro para preservar na paginação
        'filter_query_string': filter_query_string,
        'filter_params': filter_params,
        # Data atual para verificar tickets atrasados no template
        'now': timezone.now(),
        # Números do topo, que também são filtros de um clique
        'cartoes': _cartoes_da_lista(filtrar_busca(filtrar_origem(visiveis)), origem_filter, search, per_page,
                                     status_filter, prioridade_filter, overdue_filter, can_use_advanced_filters),
    }
    return render(request, 'tickets/list.html', context)


@login_required
def tickets_history_view(request):
    """View para mostrar histórico de chamados concluídos"""
    user = request.user

    # O histórico também é uma lista com filtros: quem abre um chamado a partir
    # daqui espera voltar para cá, e não para a lista de ativos.
    request.session[SESSAO_LISTA_CHAMADOS] = request.get_full_path()
    
    # Filtro base: TODOS os usuários sempre veem seus próprios chamados fechados
    base_filter = models.Q(created_by=user, status='FECHADO')
    
    # Filtrar apenas tickets fechados baseado na hierarquia do usuário
    if user.can_view_all_tickets():
        # Admin vê todos os tickets fechados
        tickets = Ticket.objects.filter(status='FECHADO')
    elif chamados_restritos(user):
        # PADRÃO fora do grupo GERENTES: o mesmo recorte da lista, só os fechados.
        tickets = Ticket.objects.filter(filtro_do_padrao_restrito(user), status='FECHADO').distinct()
    elif user.can_view_sector_tickets():
        # Supervisores veem: próprios tickets fechados + tickets fechados dos setores + atribuídos fechados
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
            
        tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets fechados
            models.Q(sector__in=user_sectors, status='FECHADO') |
            models.Q(assigned_to=user, status='FECHADO')
        ).distinct()
    else:
        # Usuários comuns veem: próprios tickets fechados + atribuídos fechados
        tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets fechados
            models.Q(assigned_to=user, status='FECHADO') |
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True, status='FECHADO')
        ).distinct()
    
    # Aplicar ordenação
    tickets = tickets.order_by('-closed_at')
    
    # Configurar paginação
    paginator = Paginator(tickets, 10)  # 15 tickets por página
    page = request.GET.get('page')
    
    try:
        tickets_page = paginator.page(page)
    except PageNotAnInteger:
        # Se a página não for um inteiro, mostrar a primeira página
        tickets_page = paginator.page(1)
    except EmptyPage:
        # Se a página estiver fora do range, mostrar a última página
        tickets_page = paginator.page(paginator.num_pages)
    
    context = {
        'tickets': tickets_page,
        'user': user,
        'is_history': True,
        'paginator': paginator,
        'page_obj': tickets_page,
    }
    return render(request, 'tickets/history.html', context)


@login_required
def ticket_delete_view(request, ticket_id):
    """View para exclusão de tickets - apenas SUPERADMIN"""
    user = request.user
    
    # Verificar se é SUPERADMIN
    if user.hierarchy != 'SUPERADMIN':
        messages.error(request, 'Você não tem permissão para excluir chamados.')
        return redirect('tickets_list')
    
    ticket = get_object_or_404(Ticket, id=ticket_id)
    
    if request.method == 'POST':
        ticket_id_str = f"#{ticket.id}"
        ticket_title = ticket.title
        
        # Registrar log antes de excluir
        log_action(
            user, 
            'TICKET_DELETE', 
            f'Chamado excluído: {ticket_id_str} - {ticket_title}',
            request
        )
        
        # Excluir o ticket (isso também excluirá registros relacionados via CASCADE)
        ticket.delete()
        
        messages.success(request, f'Chamado {ticket_id_str} - "{ticket_title}" excluído com sucesso!')
        
        # Retornar para a página anterior se especificado, senão para a lista
        next_url = request.POST.get('next') or request.GET.get('next')
        if next_url:
            return redirect(_retorno_seguro(next_url))
        return redirect('tickets_list')
    
    # Para GET, redireciona para a lista (exclusão deve ser via POST)
    return redirect('tickets_list')


@login_required
def tickets_bulk_delete_view(request):
    """View para exclusão em lote de tickets - apenas SUPERADMIN"""
    user = request.user
    
    # Verificar se é SUPERADMIN
    if user.hierarchy != 'SUPERADMIN':
        return JsonResponse({'success': False, 'error': 'Sem permissão'}, status=403)
    
    if request.method == 'POST':
        import json
        try:
            data = json.loads(request.body)
            ticket_ids = data.get('ticket_ids', [])
            
            if not ticket_ids:
                return JsonResponse({'success': False, 'error': 'Nenhum ticket selecionado'}, status=400)
            
            # Buscar tickets
            tickets = Ticket.objects.filter(id__in=ticket_ids)
            count = tickets.count()
            
            if count == 0:
                return JsonResponse({'success': False, 'error': 'Nenhum ticket encontrado'}, status=404)
            
            # Registrar log
            ticket_ids_str = ', '.join([f'#{t.id}' for t in tickets])
            log_action(
                user, 
                'TICKET_BULK_DELETE', 
                f'{count} chamados excluídos em lote: {ticket_ids_str}',
                request
            )
            
            # Excluir tickets
            tickets.delete()
            
            return JsonResponse({
                'success': True, 
                'message': f'{count} chamado(s) excluído(s) com sucesso!',
                'deleted_count': count
            })
            
        except json.JSONDecodeError:
            return JsonResponse({'success': False, 'error': 'Dados inválidos'}, status=400)
        except Exception as e:
            return JsonResponse({'success': False, 'error': str(e)}, status=500)
    
    return JsonResponse({'success': False, 'error': 'Método não permitido'}, status=405)


@login_required
def ticket_edit_view(request, ticket_id):
    """View para edição completa de tickets - apenas SUPERADMIN"""
    user = request.user
    
    # Verificar se é SUPERADMIN
    if user.hierarchy != 'SUPERADMIN':
        messages.error(request, 'Você não tem permissão para editar chamados.')
        return redirect('tickets_list')
    
    ticket = get_object_or_404(Ticket, id=ticket_id)
    
    if request.method == 'POST':
        # Capturar valores antigos para log
        old_values = {
            'title': ticket.title,
            'description': ticket.description,
            'sector': ticket.sector.name,
            'category': ticket.category.name if ticket.category else None,
            'status': ticket.status,
            'priority': ticket.priority,
            'assigned_to': ticket.assigned_to.get_full_name() if ticket.assigned_to else None,
            'store_location': ticket.store_location,
        }
        
        # Atualizar campos
        ticket.title = request.POST.get('title', ticket.title)
        ticket.description = request.POST.get('description', ticket.description)
        
        sector_id = request.POST.get('sector')
        if sector_id:
            ticket.sector = get_object_or_404(Sector, id=sector_id)
        
        category_id = request.POST.get('category', '').strip()
        if category_id:
            ticket.category = get_object_or_404(Category, id=category_id)
        else:
            ticket.category = None
        
        ticket.status = request.POST.get('status', ticket.status)
        ticket.priority = request.POST.get('priority', ticket.priority)
        
        assigned_to_id = request.POST.get('assigned_to', '').strip()
        if assigned_to_id:
            ticket.assigned_to = get_object_or_404(User, id=assigned_to_id)
        else:
            ticket.assigned_to = None
        
        ticket.store_location = request.POST.get('store_location', '').strip() or None
        ticket.responsible_person = request.POST.get('responsible_person', '').strip() or None
        ticket.phone = request.POST.get('phone', '').strip() or None
        ticket.solution = request.POST.get('solution', '').strip() or ''
        
        # Atualizar datas de status se necessário
        if ticket.status in ['RESOLVIDO', 'FECHADO'] and not ticket.resolved_at:
            ticket.resolved_at = timezone.now()
        if ticket.status == 'FECHADO' and not ticket.closed_at:
            ticket.closed_at = timezone.now()
        
        ticket.save()
        
        # Criar log de alteração
        changes = []
        new_values = {
            'title': ticket.title,
            'description': ticket.description,
            'sector': ticket.sector.name,
            'category': ticket.category.name if ticket.category else None,
            'status': ticket.status,
            'priority': ticket.priority,
            'assigned_to': ticket.assigned_to.get_full_name() if ticket.assigned_to else None,
            'store_location': ticket.store_location,
        }
        
        for key, old_val in old_values.items():
            new_val = new_values.get(key)
            if old_val != new_val:
                changes.append(f"{key}: {old_val} → {new_val}")
        
        if changes:
            TicketLog.objects.create(
                ticket=ticket,
                user=user,
                old_status=old_values['status'],
                new_status=ticket.status,
                observation=f"Chamado editado por SUPERADMIN. Alterações: {'; '.join(changes)}"
            )
            
            log_action(
                user, 
                'TICKET_EDIT', 
                f'Chamado #{ticket.id} editado: {"; ".join(changes)}',
                request
            )
        
        messages.success(request, f'Chamado #{ticket.id} atualizado com sucesso!')
        
        next_url = request.POST.get('next') or request.GET.get('next')
        if next_url:
            return redirect(_retorno_seguro(next_url))
        return redirect('ticket_detail', ticket_id=ticket.id)
    
    # GET - Carregar formulário de edição
    sectors = Sector.objects.all().order_by('name')
    categories = Category.objects.all().order_by('sector__name', 'name')
    users = User.objects.filter(is_active=True).order_by('first_name', 'last_name')
    
    context = {
        'ticket': ticket,
        'sectors': sectors,
        'categories': categories,
        'users': users,
        'status_choices': Ticket.STATUS_CHOICES,
        'priority_choices': Ticket.PRIORITY_CHOICES,
    }
    return render(request, 'tickets/edit.html', context)


@login_required
def ticket_detail_view(request, ticket_id):
    ticket = get_object_or_404(Ticket, id=ticket_id)
    user = request.user
    
    # Verificar permissão para visualizar o ticket. Os setores já vêm
    # recortados para o PADRÃO restrito (sem as lojas): o chamado da loja aberto
    # por outra pessoa não abre nem digitando a URL.
    setores_visiveis = setores_pelo_setor(user)

    can_view = pode_ver_chamado(user, ticket)
    
    if not can_view:
        messages.error(request, 'Você não tem permissão para visualizar este chamado.')
        return redirect('tickets_list')
    
    # Processar upload de arquivos via POST
    if request.method == 'POST' and 'upload_files' in request.POST:
        # Verificar permissão para adicionar arquivos
        can_upload = (
            user.can_view_all_tickets() or
            (user.can_view_sector_tickets() and ticket.sector_id in setores_visiveis) or
            ticket.created_by == user or
            ticket.assigned_to == user or
            user in ticket.get_all_assigned_users() or
            e_auxiliar_administrativo(user)              # já passou pelo can_view
        )
        
        if not can_upload:
            messages.error(request, 'Você não tem permissão para adicionar arquivos neste chamado.')
            return redirect('ticket_detail', ticket_id=ticket.id)
        
        # Processar arquivos anexados
        from .models import TicketAttachment
        attachments = request.FILES.getlist('new_attachments')
        
        if not attachments:
            messages.error(request, 'Nenhum arquivo foi selecionado.')
            return redirect('ticket_detail', ticket_id=ticket.id)
        
        uploaded_count = 0
        for attachment in attachments:
            # Vídeo tem limite maior (mesma regra da abertura do chamado).
            eh_video = _arquivo_e_video(attachment)
            limite = (100 if eh_video else 50) * 1024 * 1024
            if attachment.size > limite:
                messages.warning(
                    request,
                    f'Arquivo "{attachment.name}" é muito grande '
                    f'(máximo {100 if eh_video else 50}MB). Arquivo ignorado.'
                )
                continue


            TicketAttachment.objects.create(
                ticket=ticket,
                file=attachment,
                original_filename=attachment.name,
                file_size=attachment.size,
                content_type=attachment.content_type,
                uploaded_by=user
            )
            uploaded_count += 1
        
        if uploaded_count > 0:
            # Adicionar comentário informativo sobre os arquivos adicionados
            TicketComment.objects.create(
                ticket=ticket,
                user=user,
                comment=f'{uploaded_count} arquivo(s) adicionado(s) ao chamado.',
                comment_type='COMMENT'
            )
            
            messages.success(request, f'{uploaded_count} arquivo(s) adicionado(s) com sucesso!')
            log_action(
                user, 
                'TICKET_ATTACHMENT', 
                f'{uploaded_count} arquivo(s) adicionado(s) ao chamado #{ticket.id}',
                request
            )
        
        return redirect('ticket_detail', ticket_id=ticket.id)
    
    # Marcar como visualizado
    ticket.mark_as_viewed(user)
    
    # Verificar se pode assumir o chamado
    can_assume = ticket.can_assume(user)
    
    # Verificar se pode atribuir outros usuários
    can_assign = (
        user.can_view_sector_tickets() or 
        user.can_view_all_tickets() or
        ticket.assigned_to == user
    )
    
    # Verificar se pode fazer upload de arquivos
    can_upload = (
        user.can_view_all_tickets() or
        (user.can_view_sector_tickets() and ticket.sector_id in setores_visiveis) or
        ticket.created_by == user or
        ticket.assigned_to == user or
        user in ticket.get_all_assigned_users()
    )
    
    # Buscar usuários para atribuição (todos os setores) - sempre disponível
    sector_users = User.objects.filter(is_active=True).exclude(id=user.id).order_by('sector__name', 'first_name')
    
    # URL de retorno do botão "Voltar": o `next` da vez, e na falta dele a
    # última lista que a pessoa viu. É a sessão que segura os filtros depois de
    # concluir o chamado, porque aí o redirect volta ao detalhe sem `next`.
    from urllib.parse import unquote
    next_url = _retorno_seguro(
        unquote(request.GET.get('next', '') or '')
        or request.session.get(SESSAO_LISTA_CHAMADOS, ''))
    
    context = {
        'ticket': ticket,
        'logs': ticket.logs.all(),
        'comments': ticket.comments.all(),
        # Etiquetar é tarefa de quem atende: quem mexe no chamado etiqueta.
        'pode_etiquetar': (user.can_view_all_tickets()
                           or ticket.created_by_id == user.id
                           or ticket.assigned_to_id == user.id
                           or user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']),
        'tags_disponiveis': TicketTag.objects.filter(ativa=True),
        'user': user,
        'can_assume': can_assume,
        'can_assign': can_assign,
        'can_upload': can_upload,
        'anexos_que_pode_apagar': {a.id for a in ticket.attachments.all() if a.pode_apagar(user)},
        'can_delete_attachments': user.can_delete_ticket_attachments(),
        'assigned_users': ticket.get_all_assigned_users(),
        'additional_assignments': ticket.additional_assignments.filter(is_active=True).select_related('user', 'assigned_by'),
        'sector_users': sector_users,
        'next_url': next_url,
        'motivos_encerramento': Ticket.MOTIVO_ENCERRAMENTO_CHOICES,
    }
    # Categoria "Contas a Pagar": botão "Importar Conta a Pagar" (vira título em /financeiro/pagar/).
    from .conta_pagar import contexto_do_chamado
    context['conta_pagar'] = contexto_do_chamado(ticket, user)
    from .gasto_cartao import contexto_do_chamado as contexto_gasto_cartao
    context['gasto_cartao'] = contexto_gasto_cartao(ticket, user)
    context.update(_advertencia_do_chamado(ticket, user))
    return render(request, 'tickets/detail.html', context)


def _advertencia_do_chamado(ticket, user):
    """Chamado de advertência: o andamento dela aparece no chamado (módulo /advertencias/)."""
    try:
        from advertencias.models import Advertencia
        from advertencias.permissoes import pode_ver
        from django.db import transaction
        with transaction.atomic():
            adv = (Advertencia.objects.select_related('colaborador', 'colaborador__sector')
                   .filter(ticket=ticket).first())
        return {'advertencia': adv, 'advertencia_modulo': bool(adv) and pode_ver(user)}
    except Exception:  # noqa: BLE001 — a tela do chamado abre mesmo sem o módulo
        logger.exception('Advertência do chamado #%s', ticket.pk)
        return {}


def _contexto_advertencia():
    """Novo chamado: o bloco "Dados da medida disciplinar" (só na categoria disciplinar)."""
    try:
        from advertencias.models import Advertencia
        from advertencias.servicos import categorias_disciplinares
        return {'adv_categorias': [str(i) for i in categorias_disciplinares()],
                'adv_colaboradores': (User.objects.filter(is_active=True).select_related('sector')
                                      .order_by('first_name', 'last_name')),
                'adv_motivos': Advertencia.MOTIVOS}
    except Exception:  # noqa: BLE001
        logger.exception('Advertências: bloco do novo chamado')
        return {}


@login_required
def delete_attachment_view(request, ticket_id, attachment_id):
    """Remove um anexo: SUPERVISOR para cima, ou quem anexou, por tempo limitado."""
    user = request.user
    ticket = get_object_or_404(Ticket, id=ticket_id)

    if request.method != 'POST':
        return redirect('ticket_detail', ticket_id=ticket.id)

    from .models import TicketAttachment
    attachment = get_object_or_404(TicketAttachment, id=attachment_id, ticket=ticket)
    if not attachment.pode_apagar(user):
        messages.error(request, f'Quem anexou pode remover o arquivo em até {TicketAttachment.HORAS_PARA_APAGAR} horas, '
                                'com o chamado em andamento. Depois disso, peça a um supervisor.')
        return redirect('ticket_detail', ticket_id=ticket.id)
    filename = attachment.original_filename

    # Remover o arquivo do storage e o registro
    try:
        attachment.file.delete(save=False)
    except Exception:
        pass
    attachment.delete()

    # Registrar comentário informativo e log
    TicketComment.objects.create(
        ticket=ticket,
        user=user,
        comment=f'Anexo removido: {filename}',
        comment_type='COMMENT'
    )

    log_action(
        user,
        'TICKET_ATTACHMENT',
        f'Anexo removido do chamado #{ticket.id}: {filename}',
        request
    )

    messages.success(request, f'Anexo "{filename}" removido com sucesso.')
    return redirect('ticket_detail', ticket_id=ticket.id)


@login_required
def assume_ticket_view(request, ticket_id):
    """Assumir um chamado"""
    if request.method == 'POST':
        ticket = get_object_or_404(Ticket, id=ticket_id)
        comment = request.POST.get('comment', '')
        
        if ticket.assume_ticket(request.user, comment):
            messages.success(request, f'Chamado #{ticket.id} assumido com sucesso!')
            log_action(
                request.user, 
                'TICKET_ASSUME', 
                f'Chamado #{ticket.id} assumido',
                request
            )
        else:
            messages.error(request, 'Não foi possível assumir este chamado.')
        
        return redirect('ticket_detail', ticket_id=ticket.id)
    
    return redirect('tickets_list')


@login_required
def update_priority_view(request, ticket_id):
    """Atualizar prioridade do chamado (apenas para o responsável)"""
    if request.method == 'POST':
        ticket = get_object_or_404(Ticket, id=ticket_id)
        user = request.user
        
        # Verificar se o usuário é o responsável ou auxiliar do chamado
        is_assigned = (ticket.assigned_to == user or user in ticket.get_all_assigned_users())
        
        if not is_assigned:
            messages.error(request, 'Apenas o responsável pelo chamado pode alterar a prioridade.')
            return redirect('ticket_detail', ticket_id=ticket.id)
        
        new_priority = request.POST.get('priority', '').strip()
        
        # Validar prioridade
        valid_priorities = ['BAIXA', 'MEDIA', 'ALTA', 'CRITICA']
        if new_priority not in valid_priorities:
            messages.error(request, 'Prioridade inválida.')
            return redirect('ticket_detail', ticket_id=ticket.id)
        
        old_priority = ticket.get_priority_display()
        old_priority_value = ticket.priority
        ticket.priority = new_priority
        ticket.save()
        
        # Registrar no log
        TicketComment.objects.create(
            ticket=ticket,
            user=user,
            comment=f'Prioridade alterada de {old_priority} para {ticket.get_priority_display()}',
            comment_type='PRIORITY_CHANGE'
        )
        
        # Notificar usuários envolvidos sobre a mudança de prioridade
        try:
            from notifications.services import notification_service, NotificationType, NotificationChannel
            
            # Coletar usuários envolvidos (criador + atribuídos)
            involved_users = set()
            if ticket.created_by and ticket.created_by != user:
                involved_users.add(ticket.created_by)
            if ticket.assigned_to and ticket.assigned_to != user:
                involved_users.add(ticket.assigned_to)
            for aux_user in ticket.get_all_assigned_users():
                if aux_user != user:
                    involved_users.add(aux_user)
            
            if involved_users:
                # Definir ícone baseado na nova prioridade
                priority_icons = {
                    'BAIXA': '🟢',
                    'MEDIA': '🟡', 
                    'ALTA': '🟠',
                    'CRITICA': '🔴'
                }
                icon = priority_icons.get(new_priority, '📋')
                
                notification_service.send_notification(
                    recipients=list(involved_users),
                    title=f'{icon} Prioridade Alterada - Chamado #{ticket.id}',
                    message=f'{user.get_full_name() or user.username} alterou a prioridade de "{old_priority}" para "{ticket.get_priority_display()}"',
                    notification_type=NotificationType.TICKET_STATUS_CHANGED,
                    channels=[NotificationChannel.IN_APP, NotificationChannel.PUSH, NotificationChannel.ONESIGNAL],
                    action_url=f'/tickets/{ticket.id}/',
                    priority='ALTA' if new_priority in ['ALTA', 'CRITICA'] else 'NORMAL',
                    icon='fas fa-exclamation-triangle',
                    extra_data={
                        'ticket_id': ticket.id,
                        'old_priority': old_priority_value,
                        'new_priority': new_priority,
                        'changed_by': user.id
                    },
                    created_by=user
                )
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f'Erro ao enviar notificação de mudança de prioridade: {e}')
        
        messages.success(request, f'Prioridade alterada para {ticket.get_priority_display()}.')
        log_action(
            user, 
            'TICKET_PRIORITY_CHANGE', 
            f'Prioridade do chamado #{ticket.id} alterada para {ticket.get_priority_display()}',
            request
        )
        
        return redirect('ticket_detail', ticket_id=ticket.id)
    
    return redirect('tickets_list')


@login_required
@login_required
@require_POST
def excluir_comentario_view(request, comment_id):
    """Apaga um comentário do chamado — sem tirar do histórico.

    O registro continua na conversa mostrando quem escreveu, quando e quem
    apagou. Some o texto para quem não responde pelo chamado; some o comentário
    de vez, nunca.
    """
    comentario = get_object_or_404(
        TicketComment.objects.select_related('ticket', 'user'), id=comment_id)
    ticket = comentario.ticket

    # O PADRÃO restrito não mexe em chamado que deixou de enxergar, nem no
    # comentário que ele mesmo deixou lá quando ainda via a fila da loja.
    if chamados_restritos(request.user) and not pode_ver_chamado(request.user, ticket):
        messages.error(request, 'Você não tem permissão para visualizar este chamado.')
        return redirect('tickets_list')

    if not comentario.pode_excluir(request.user):
        messages.error(request, 'Você não pode excluir este comentário.')
        return redirect('ticket_detail', ticket_id=ticket.id)

    comentario.excluido_em = timezone.now()
    comentario.excluido_por = request.user
    comentario.motivo_exclusao = (request.POST.get('motivo') or '').strip()[:200]
    comentario.save(update_fields=['excluido_em', 'excluido_por', 'motivo_exclusao'])

    log_action(request.user, 'TICKET_COMMENT_DELETE',
               f'Comentário {comentario.id} do chamado #{ticket.id} excluído '
               f'(autor: {comentario.user.full_name})', request)

    messages.success(request, 'Comentário excluído. O registro fica no histórico do chamado.')
    return redirect('ticket_detail', ticket_id=ticket.id)


def add_comment_view(request, ticket_id):
    """Adicionar comentário ao chamado"""
    if request.method == 'POST':
        ticket = get_object_or_404(Ticket, id=ticket_id)
        if e_auxiliar_administrativo(request.user) and not pode_ver_chamado(request.user, ticket):
            messages.error(request, 'Você não tem permissão para visualizar este chamado.')
            return redirect('tickets_list')
        comment_text = request.POST.get('comment')
        comment_type = request.POST.get('comment_type', 'COMMENT')
        # Suporte para múltiplos usuários (select multiple)
        assigned_user_ids = request.POST.getlist('assigned_to')
        
        # Verificar permissão para comentar. "Pelo setor" exclui a loja do
        # PADRÃO restrito (setores_pelo_setor), como na tela de detalhe.
        can_comment = (
            request.user.can_view_all_tickets() or
            (request.user.can_view_sector_tickets() and ticket.sector == request.user.sector
             and ticket.sector_id in setores_pelo_setor(request.user)) or
            ticket.created_by == request.user or
            request.user in ticket.get_all_assigned_users() or
            e_auxiliar_administrativo(request.user)      # já passou pelo pode_ver_chamado acima
        )
        
        if not can_comment:
            messages.error(request, 'Você não tem permissão para comentar neste chamado.')
            return redirect('ticket_detail', ticket_id=ticket.id)
        
        if not comment_text:
            messages.error(request, 'Comentário é obrigatório.')
            return redirect('ticket_detail', ticket_id=ticket.id)
        
        # Criar comentário principal
        comment = TicketComment.objects.create(
            ticket=ticket,
            user=request.user,
            comment=comment_text,
            comment_type=comment_type
        )
        
        # Se é uma atribuição, adicionar usuários (suporte para múltiplos)
        if comment_type == 'ASSIGNMENT' and assigned_user_ids:
            from users.models import User
            assigned_users = User.objects.filter(id__in=assigned_user_ids)
            assigned_names = []
            
            for assigned_user in assigned_users:
                ticket.assign_additional_user(assigned_user, request.user, comment_text)
                assigned_names.append(assigned_user.full_name)
            
            # Atualizar o comentário principal com a lista de usuários atribuídos
            if len(assigned_names) > 1:
                comment.comment = f"{comment_text}\n\nUsuários atribuídos: {', '.join(assigned_names)}"
                comment.save()
            elif len(assigned_names) == 1:
                # Para manter compatibilidade, atribui ao primeiro usuário se for apenas um
                comment.assigned_to = assigned_users.first()
                comment.save()
        
        if comment_type == 'ASSIGNMENT' and assigned_user_ids:
            count = len(assigned_user_ids)
            if count > 1:
                messages.success(request, f'{count} usuários atribuídos com sucesso!')
            else:
                messages.success(request, 'Usuário atribuído com sucesso!')
        else:
            messages.success(request, 'Comentário adicionado com sucesso!')
        
        log_action(
            request.user, 
            'TICKET_COMMENT', 
            f'Comentário adicionado ao chamado #{ticket.id}',
            request
        )
        
        return redirect('ticket_detail', ticket_id=ticket.id)
    
    return redirect('tickets_list')


@login_required
def update_ticket_status_view(request, ticket_id):
    """Atualizar status do chamado"""
    if request.method == 'POST':
        ticket = get_object_or_404(Ticket, id=ticket_id)
        new_status = request.POST.get('status')
        observation = request.POST.get('observation', '')
        solution = request.POST.get('solution', '')
        
        if e_auxiliar_administrativo(request.user) and not pode_ver_chamado(request.user, ticket):
            messages.error(request, 'Você não tem permissão para visualizar este chamado.')
            return redirect('tickets_list')

        # Verificar permissão para atualizar. "Pelo setor" exclui a loja do
        # PADRÃO restrito (setores_pelo_setor), como na tela de detalhe.
        can_update = (
            request.user.can_view_all_tickets() or
            (request.user.can_view_sector_tickets() and ticket.sector == request.user.sector
             and ticket.sector_id in setores_pelo_setor(request.user)) or
            ticket.assigned_to == request.user or
            request.user in ticket.get_all_assigned_users() or
            ticket.created_by == request.user  # Criador pode aprovar/reprovar
        )
        
        if not can_update:
            messages.error(request, 'Você não tem permissão para atualizar este chamado.')
            return redirect('ticket_detail', ticket_id=ticket.id)
        
        if not new_status:
            messages.error(request, 'Status é obrigatório.')
            return redirect('ticket_detail', ticket_id=ticket.id)
        
        old_status = ticket.status
        ticket.status = new_status
        
        if new_status == 'RESOLVIDO':
            ticket.resolved_at = timezone.now()
            if solution:
                ticket.solution = solution
            else:
                messages.error(request, 'Solução é obrigatória para marcar como resolvido.')
                return redirect('ticket_detail', ticket_id=ticket.id)
            
            # Se a categoria não requer aprovação ou não tem categoria, fechar direto
            if not ticket.category or not ticket.category.requires_approval:
                ticket.status = 'FECHADO'
                ticket.closed_at = timezone.now()
        elif new_status == 'FECHADO':
            ticket.closed_at = timezone.now()
        elif new_status == 'ENCERRADO_SEM_SOLUCAO':
            # Encerra sem entrar na conta de resolvidos. O motivo é obrigatório:
            # um chamado que some da fila sem explicação vira dúvida depois.
            motivo = request.POST.get('motivo_encerramento', '')
            validos = dict(Ticket.MOTIVO_ENCERRAMENTO_CHOICES)
            if motivo not in validos:
                messages.error(request, 'Escolha o motivo do encerramento sem solução.')
                return redirect('ticket_detail', ticket_id=ticket.id)
            detalhe = (request.POST.get('detalhe_encerramento') or '').strip()
            if motivo == 'OUTRO' and not detalhe:
                messages.error(request, 'Descreva o motivo quando escolher "Outro motivo".')
                return redirect('ticket_detail', ticket_id=ticket.id)

            ticket.motivo_encerramento = motivo
            ticket.detalhe_encerramento = detalhe
            ticket.encerrado_sem_solucao_em = timezone.now()
            ticket.encerrado_sem_solucao_por = request.user
            ticket.closed_at = timezone.now()
            ticket.resolved_at = None        # não é resolução
            if not observation:
                observation = f'Encerrado sem solução: {validos[motivo]}' + (
                    f' — {detalhe}' if detalhe else '')
        elif new_status in ('EM_ANDAMENTO', 'REABERTO') and old_status in [
                'RESOLVIDO', 'FECHADO', 'AGUARDANDO_APROVACAO', 'ENCERRADO_SEM_SOLUCAO']:
            # Reabertura do chamado - limpar campos de resolução se necessário
            if old_status in ['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO']:
                ticket.resolved_at = None
                ticket.closed_at = None
                ticket.motivo_encerramento = ''
                ticket.detalhe_encerramento = ''
                ticket.encerrado_sem_solucao_em = None
                ticket.encerrado_sem_solucao_por = None
        
        ticket.save()
        
        # Criar log
        TicketLog.objects.create(
            ticket=ticket,
            user=request.user,
            old_status=old_status,
            new_status=new_status,
            observation=observation
        )
        
        # Criar comentário se houver observação
        if observation:
            comment_type = 'STATUS_CHANGE'
            if new_status == 'FECHADO' and old_status == 'RESOLVIDO':
                comment_type = 'COMMENT'
                observation = f"Solução aprovada pelo usuário. {observation}"
            elif new_status == 'EM_ANDAMENTO' and old_status in ['RESOLVIDO', 'FECHADO', 'AGUARDANDO_APROVACAO']:
                comment_type = 'COMMENT'
                if old_status == 'RESOLVIDO':
                    observation = f"Solução reprovada pelo usuário. Motivo: {observation}"
                else:
                    observation = f"Chamado reaberto. Motivo: {observation}"
                
            TicketComment.objects.create(
                ticket=ticket,
                user=request.user,
                comment=observation,
                comment_type=comment_type
            )
        
        # Mensagem de sucesso personalizada
        if ticket.status == 'FECHADO' and old_status == 'RESOLVIDO':
            # Fechamento direto sem aprovação
            messages.success(request, f'Chamado #{ticket.id} resolvido e fechado automaticamente (categoria não requer aprovação do usuário).')
        elif new_status == 'RESOLVIDO' and ticket.category and ticket.category.requires_approval:
            messages.success(request, f'Chamado #{ticket.id} marcado como resolvido. Aguardando aprovação do usuário.')
        elif new_status == 'FECHADO':
            messages.success(request, f'Chamado #{ticket.id} fechado com sucesso!')
        elif new_status == 'EM_ANDAMENTO' and old_status in ['RESOLVIDO', 'FECHADO', 'AGUARDANDO_APROVACAO']:
            messages.warning(request, f'Chamado #{ticket.id} foi reaberto e retornou para "Em Andamento".')
        else:
            messages.success(request, f'Status do chamado #{ticket.id} atualizado com sucesso!')
        
        log_action(
            request.user, 
            'TICKET_UPDATE', 
            f'Status do chamado #{ticket.id} alterado: {old_status} → {new_status}',
            request
        )
        
        return redirect('ticket_detail', ticket_id=ticket.id)
    
    return redirect('tickets_list')


@login_required
def ticket_create_view(request):
    if request.method == 'POST':
        title = request.POST.get('title')
        description = request.POST.get('description')
        sector_id = request.POST.get('sector')
        category_id = request.POST.get('category', '').strip() or None
        specific_user_id = request.POST.get('specific_user', '').strip() or None
        requires_approval = request.POST.get('requires_approval') == 'on'
        approval_user_id = request.POST.get('approval_user', '').strip() or None
        
        # Validar que a descrição não está vazia
        if not description or description.strip() == '':
            messages.error(request, 'O campo Mensagem é obrigatório.')
            sectors = Sector.objects.all()
            users = User.objects.filter(is_active=True).exclude(id=request.user.id).order_by('sector__name', 'first_name')
            return render(request, 'tickets/create.html', {
                'sectors': sectors,
                'users': users,
                'title': title,
                'sector_id': sector_id,
                'category_id': category_id,
            })
        
        # Validar categoria: obrigatória apenas se não houver usuário específico
        if not specific_user_id and not category_id:
            messages.error(request, 'Categoria é obrigatória quando o chamado é para o setor inteiro.')
            sectors = Sector.objects.all()
            users = User.objects.filter(is_active=True).exclude(id=request.user.id).order_by('sector__name', 'first_name')
            return render(request, 'tickets/create.html', {
                'sectors': sectors,
                'users': users,
                'title': title,
                'sector_id': sector_id,
                'category_id': category_id,
            })
        
        sector = get_object_or_404(Sector, id=sector_id)
        category = get_object_or_404(Category, id=category_id) if category_id else None
        
        # Novos campos opcionais
        store_location = request.POST.get('store_location', '').strip() or None
        responsible_person = request.POST.get('responsible_person', '').strip() or None
        phone = request.POST.get('phone', '').strip() or None
        
        # Criar ticket
        ticket = Ticket.objects.create(
            title=title,
            description=description,
            sector=sector,
            category=category,
            created_by=request.user,
            requires_approval=requires_approval or (category.requires_approval if category else False),
            approval_user_id=approval_user_id if approval_user_id else None,
            solution_time_hours=int(request.POST.get('solution_time_hours', 24)),
            priority=request.POST.get('priority', 'MEDIA'),
            store_location=store_location,
            responsible_person=responsible_person,
            phone=phone,
            assigned_to_id=specific_user_id if specific_user_id else None
        )
        
        # Processar arquivos anexados
        from .models import TicketAttachment
        attachments = request.FILES.getlist('attachments')
        for attachment in attachments:
            TicketAttachment.objects.create(
                ticket=ticket,
                file=attachment,
                original_filename=attachment.name,
                file_size=attachment.size,
                content_type=attachment.content_type,
                uploaded_by=request.user
            )
        
        # Criar log inicial
        TicketLog.objects.create(
            ticket=ticket,
            user=request.user,
            new_status='ABERTO',
            observation='Chamado criado'
        )
        
        log_action(
            request.user, 
            'TICKET_CREATE', 
            f'Chamado criado: #{ticket.id} - {ticket.title}',
            request
        )
        
        if attachments:
            messages.success(request, f'Chamado #{ticket.id} criado com sucesso! {len(attachments)} arquivo(s) anexado(s).')
        else:
            messages.success(request, f'Chamado #{ticket.id} criado com sucesso!')
        return redirect('ticket_detail', ticket_id=ticket.id)
    
    sectors = Sector.objects.all()
    # Buscar todos os usuários ativos para seleção
    users = User.objects.filter(is_active=True).exclude(id=request.user.id).order_by('sector__name', 'first_name')
    context = {
        'sectors': sectors,
        'users': users,
    }
    return render(request, 'tickets/create.html', context)


def get_categories_by_sector(request):
    sector_id = request.GET.get('sector_id')
    if sector_id:
        categories = Category.objects.filter(sector_id=sector_id, is_active=True)
        data = [{'id': cat.id, 'name': cat.name, 'default_description': cat.default_description,
                 'default_solution_time_hours': cat.default_solution_time_hours,
                 'formulario': formularios.formulario_json(cat)} for cat in categories]
        return JsonResponse({'categories': data})
    return JsonResponse({'categories': []})


def get_users_by_sector(request):
    """API para retornar todos os usuários de um setor específico"""
    sector_id = request.GET.get('sector_id')
    if sector_id:
        users = User.objects.filter(sector_id=sector_id, is_active=True).order_by('first_name', 'last_name')
        data = [{'id': user.id, 'name': f'{user.first_name} {user.last_name}'} for user in users]
        return JsonResponse({'users': data})
    return JsonResponse({'users': []})


from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from .models import Ticket, Category, TicketLog, TicketComment, Webhook
from .serializers import TicketSerializer, CategorySerializer, TicketLogSerializer, TicketCommentSerializer, WebhookSerializer
from users.models import Sector
from core.middleware import log_action


@login_required
def tickets_list_view_duplicate(request):
    user = request.user
    
    # Filtro base: TODOS os usuários sempre veem seus próprios chamados
    base_filter = models.Q(created_by=user)
    
    # Filtrar tickets baseado na hierarquia do usuário
    if user.can_view_all_tickets():
        tickets = Ticket.objects.all()
    elif user.can_view_sector_tickets():
        # Ver tickets dos setores + próprios tickets + atribuídos
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
        tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets
            models.Q(sector__in=user_sectors) |
            models.Q(assigned_to=user)
        ).distinct()
    else:
        tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets
            models.Q(assigned_to=user) |
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)
        ).exclude(status='FECHADO').distinct()
    
    context = {
        'tickets': tickets.order_by('-updated_at'),
        'user': user,
    }
    return render(request, 'tickets/list.html', context)


class TicketViewSet(viewsets.ModelViewSet):
    queryset = Ticket.objects.all()
    serializer_class = TicketSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        user = self.request.user
        
        # Filtro base: TODOS os usuários sempre veem seus próprios chamados
        base_filter = models.Q(created_by=user)
        
        if user.can_view_all_tickets():
            return Ticket.objects.all()
        elif chamados_restritos(user):
            # PADRÃO fora do grupo GERENTES: o mesmo recorte da lista. Como
            # get_object() parte daqui, update_status/add_comment de chamado
            # fora do recorte respondem 404.
            return Ticket.objects.filter(filtro_do_padrao_restrito(user)).distinct()
        elif user.can_view_sector_tickets():
            # Ver tickets dos setores + próprios tickets + atribuídos
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            return Ticket.objects.filter(
                base_filter |  # Sempre inclui próprios tickets
                models.Q(sector__in=user_sectors) |
                models.Q(assigned_to=user)
            ).distinct()
        else:
            return Ticket.objects.filter(
                base_filter |  # Sempre inclui próprios tickets
                models.Q(assigned_to=user) |
                models.Q(additional_assignments__user=user, additional_assignments__is_active=True)
            ).exclude(status='FECHADO').distinct()
    
    @action(detail=True, methods=['post'])
    def update_status(self, request, pk=None):
        ticket = self.get_object()
        new_status = request.data.get('status')
        observation = request.data.get('observation', '')
        solution = request.data.get('solution', '')
        
        if not new_status:
            return Response(
                {'error': 'Status é obrigatório'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        old_status = ticket.status
        ticket.status = new_status
        
        if new_status == 'RESOLVIDO':
            ticket.resolved_at = timezone.now()
            ticket.solution = solution
            # Se a categoria não requer aprovação ou não tem categoria, vai direto para fechado
            if not ticket.category or not ticket.category.requires_approval:
                ticket.status = 'FECHADO'
                ticket.closed_at = timezone.now()
        elif new_status == 'FECHADO':
            ticket.closed_at = timezone.now()
        elif new_status == 'EM_ANDAMENTO' and old_status in ['RESOLVIDO', 'FECHADO', 'AGUARDANDO_APROVACAO']:
            # Reabertura do chamado - limpar campos de resolução se necessário
            if old_status in ['RESOLVIDO', 'FECHADO']:
                ticket.resolved_at = None
                ticket.closed_at = None
        
        ticket.save()
        
        # Criar log
        TicketLog.objects.create(
            ticket=ticket,
            user=request.user,
            old_status=old_status,
            new_status=new_status,
            observation=observation
        )
        
        log_action(
            request.user, 
            'TICKET_UPDATE', 
            f'Status do chamado #{ticket.id} alterado: {old_status} → {new_status}',
            request
        )
        
        return Response({'message': 'Status atualizado com sucesso'})
    
    @action(detail=True, methods=['post'])
    def add_comment(self, request, pk=None):
        ticket = self.get_object()
        comment_text = request.data.get('comment')
        
        if not comment_text:
            return Response(
                {'error': 'Comentário é obrigatório'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        comment = TicketComment.objects.create(
            ticket=ticket,
            user=request.user,
            comment=comment_text
        )
        
        serializer = TicketCommentSerializer(comment)
        return Response(serializer.data)


class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = [IsAuthenticated]


# ViewSets públicos (sem autenticação) para produção
class PublicTicketViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet público apenas para leitura de tickets"""
    queryset = Ticket.objects.all()
    serializer_class = TicketSerializer
    permission_classes = []  # Sem autenticação
    
    def get_queryset(self):
        """Retorna apenas informações básicas dos tickets"""
        return Ticket.objects.filter(
            status__in=['open', 'in_progress', 'waiting']
        ).select_related('category', 'sector', 'created_by')


class PublicCategoryViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet público apenas para leitura de categorias"""
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = []  # Sem autenticação


@login_required
def manage_webhooks_view(request):
    """Gerenciar webhooks"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    webhooks = Webhook.objects.all().select_related('category', 'sector')
    active_webhooks_count = webhooks.filter(is_active=True).count()
    inactive_webhooks_count = webhooks.filter(is_active=False).count()
    
    context = {
        'webhooks': webhooks,
        'active_webhooks_count': active_webhooks_count,
        'inactive_webhooks_count': inactive_webhooks_count,
        'user': request.user,
    }
    return render(request, 'admin/webhooks.html', context)


@login_required
def create_webhook_view(request):
    """Criar novo webhook"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        name = request.POST.get('name')
        url = request.POST.get('url')
        events = request.POST.getlist('events')  # Pegar lista de eventos selecionados
        category_id = request.POST.get('category')
        sector_id = request.POST.get('sector')
        is_active = request.POST.get('is_active') == 'on'
        headers = request.POST.get('headers', '{}')
        
        try:
            # Validar se pelo menos um evento foi selecionado
            if not events:
                messages.error(request, 'Por favor, selecione pelo menos um evento.')
                context = {
                    'event_choices': Webhook.EVENT_CHOICES,
                    'categories': Category.objects.all(),
                    'sectors': Sector.objects.all(),
                    'user': request.user,
                }
                return render(request, 'admin/create_webhook.html', context)
            
            # Validar e parsear headers JSON
            import json
            try:
                headers_dict = json.loads(headers) if headers.strip() else {}
            except json.JSONDecodeError:
                headers_dict = {}
            
            category = get_object_or_404(Category, id=category_id) if category_id else None
            sector = get_object_or_404(Sector, id=sector_id) if sector_id else None
            
            # Criar um webhook para cada evento selecionado
            created_webhooks = []
            for event in events:
                webhook_name = f"{name} - {dict(Webhook.EVENT_CHOICES)[event]}"
                
                webhook = Webhook.objects.create(
                    name=webhook_name,
                    url=url,
                    event=event,
                    category=category,
                    sector=sector,
                    is_active=is_active,
                    headers=headers_dict
                )
                created_webhooks.append(webhook)
            
            log_action(
                request.user, 
                'WEBHOOK_CREATE', 
                f'Webhooks criados: {len(created_webhooks)} webhook(s) para {name}',
                request
            )
            
            if len(created_webhooks) == 1:
                messages.success(request, f'Webhook "{created_webhooks[0].name}" criado com sucesso!')
            else:
                messages.success(request, f'{len(created_webhooks)} webhooks criados com sucesso para "{name}"!')
            return redirect('manage_webhooks')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar webhook: {str(e)}')
    
    context = {
        'event_choices': Webhook.EVENT_CHOICES,
        'categories': Category.objects.all(),
        'sectors': Sector.objects.all(),
        'user': request.user,
    }
    return render(request, 'admin/create_webhook.html', context)


@login_required
def edit_webhook_view(request, webhook_id):
    """Editar webhook existente"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    webhook = get_object_or_404(Webhook, id=webhook_id)
    
    if request.method == 'POST':
        webhook.name = request.POST.get('name')
        webhook.url = request.POST.get('url')
        webhook.event = request.POST.get('event')
        
        category_id = request.POST.get('category')
        sector_id = request.POST.get('sector')
        
        webhook.category = get_object_or_404(Category, id=category_id) if category_id else None
        webhook.sector = get_object_or_404(Sector, id=sector_id) if sector_id else None
        webhook.is_active = request.POST.get('is_active') == 'on'
        
        headers = request.POST.get('headers', '{}')
        try:
            import json
            webhook.headers = json.loads(headers) if headers.strip() else {}
        except json.JSONDecodeError:
            webhook.headers = {}
        
        try:
            webhook.save()
            
            log_action(
                request.user,
                'WEBHOOK_UPDATE',
                f'Webhook atualizado: {webhook.name}',
                request
            )
            
            messages.success(request, f'Webhook "{webhook.name}" atualizado com sucesso!')
            return redirect('manage_webhooks')
            
        except Exception as e:
            messages.error(request, f'Erro ao atualizar webhook: {str(e)}')
    
    context = {
        'webhook': webhook,
        'event_choices': Webhook.EVENT_CHOICES,
        'categories': Category.objects.all(),
        'sectors': Sector.objects.all(),
        'user': request.user,
    }
    return render(request, 'admin/edit_webhook.html', context)


@login_required
def delete_webhook_view(request, webhook_id):
    """Excluir webhook"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    webhook = get_object_or_404(Webhook, id=webhook_id)
    
    if request.method == 'POST':
        webhook_name = webhook.name
        webhook.delete()
        
        log_action(
            request.user,
            'WEBHOOK_DELETE',
            f'Webhook excluído: {webhook_name}',
            request
        )
        
        messages.success(request, f'Webhook "{webhook_name}" excluído com sucesso!')
        return redirect('manage_webhooks')
    
    context = {
        'webhook': webhook,
        'user': request.user,
    }
    return render(request, 'admin/delete_webhook.html', context)


class WebhookViewSet(viewsets.ModelViewSet):
    queryset = Webhook.objects.all()
    serializer_class = WebhookSerializer
    # Um webhook cadastrado recebe todo chamado novo, de qualquer setor: para o
    # PADRÃO restrito seria o caminho de volta à fila que a lista deixou de mostrar.
    permission_classes = [IsAuthenticated, ForaDoPadraoRestrito]
    
    @action(detail=True, methods=['post'])
    def test(self, request, pk=None):
        webhook = self.get_object()
        
        # Criar payload de teste
        test_payload = {
            'event': webhook.event,
            'webhook_name': webhook.name,
            'test': True,
            'timestamp': timezone.now().isoformat(),
            'message': 'Este é um teste do webhook'
        }
        
        try:
            import requests
            response = requests.post(webhook.url, json=test_payload, timeout=10)
            return Response({
                'message': 'Webhook testado com sucesso',
                'status_code': response.status_code,
                'response': response.text[:500]
            })
        except Exception as e:
            return Response({
                'error': f'Erro ao testar webhook: {str(e)}'
            }, status=status.HTTP_400_BAD_REQUEST)


def _preenchimento_do_chamado(params):
    """O que veio na URL para já aparecer no formulário (hoje, o link do assistente).

    Só preenche: quem envia é a pessoa, pelo POST de sempre. Setor e categoria
    que não existem (ou categoria de outro setor) são ignorados, e a mensagem é
    texto puro: o template a põe no editor como texto, nunca como HTML.
    """
    preenchido = {
        'title': (params.get('title') or '').strip()[:200],
        'description': (params.get('description') or '').strip()[:4000],
        'sector': '',
        'category': '',
    }
    setor = params.get('sector') or ''
    if setor.isdecimal() and Sector.objects.filter(pk=setor).exists():
        preenchido['sector'] = int(setor)
        categoria = params.get('category') or ''
        if categoria.isdecimal() and Category.objects.filter(pk=categoria, sector_id=setor, is_active=True).exists():
            preenchido['category'] = int(categoria)
    preenchido['ativo'] = bool(preenchido['title'] or preenchido['description'] or preenchido['sector'])
    return preenchido


@login_required
def ticket_create_fixed_view(request):
    """View corrigida para criação de tickets com todos os usuários"""
    if request.method == 'POST':
        title = request.POST.get('title')
        description = request.POST.get('description')
        sector_id = request.POST.get('sector')
        category_id = request.POST.get('category', '').strip() or None
        specific_user_id = request.POST.get('specific_user', '').strip() or None
        requires_approval = request.POST.get('requires_approval') == 'on'
        approval_user_id = request.POST.get('approval_user', '').strip() or None
        copy_user_id = request.POST.get('copy', '').strip() or None
        
        # Validar categoria: obrigatória apenas se não houver usuário específico
        if not specific_user_id and not category_id:
            messages.error(request, 'Categoria é obrigatória quando o chamado é para o setor inteiro.')
            return _tela_de_abertura(request)
        
        sector = get_object_or_404(Sector, id=sector_id)
        category = get_object_or_404(Category, id=category_id) if category_id else None

        # Formulário padronizado da categoria (tickets/formularios.py). Sem formulário, ou com a
        # pessoa no "modelo antigo" (enquanto a categoria permitir), segue o texto livre de sempre.
        campos_formulario = formularios.campos_da_categoria(category)
        modo_formulario = bool(campos_formulario) and (
            request.POST.get('modo_formulario') == '1' or not category.permitir_modelo_antigo)
        respostas_formulario = []
        if modo_formulario:
            respostas_formulario, erros_formulario = formularios.ler_respostas(
                campos_formulario, request.POST, request.FILES)
            if erros_formulario:
                rotulos = {c.chave: c.rotulo for c in campos_formulario}
                lista = '; '.join(f'{rotulos.get(k, k)}: {v}' for k, v in list(erros_formulario.items())[:4])
                messages.error(request, f'Confira o formulário do chamado. {lista}')
                return _tela_de_abertura(request, erros_formulario)
            description = formularios.descricao_html(respostas_formulario, description or '')
        elif not description or description.strip() == '':
            # Validar que a descrição não está vazia
            messages.error(request, 'O campo Mensagem é obrigatório.')
            return _tela_de_abertura(request)
        
        # Novos campos opcionais
        store_location = request.POST.get('store_location', '').strip() or None
        responsible_person = request.POST.get('responsible_person', '').strip() or None
        phone = request.POST.get('phone', '').strip() or None
        
        # Validar Loja/Local obrigatório para setor Manutenção
        if sector.name.lower() in ['manutenção', 'manutencao'] and not store_location:
            messages.error(request, 'O campo Loja/Local é obrigatório para o setor de Manutenção.')
            return _tela_de_abertura(request)
        
        # Criar ticket
        ticket = Ticket.objects.create(
            title=title,
            description=description,
            sector=sector,
            category=category,
            created_by=request.user,
            requires_approval=requires_approval or (category.requires_approval if category else False),
            approval_user_id=approval_user_id if approval_user_id else None,
            assigned_to_id=specific_user_id if specific_user_id else None,
            solution_time_hours=int(request.POST.get('solution_time_hours', 24)),
            priority=request.POST.get('priority', 'MEDIA'),
            store_location=store_location,
            responsible_person=responsible_person,
            phone=phone
        )
        
        # Processar arquivos anexados
        from .models import TicketAttachment
        attachments = request.FILES.getlist('attachments')
        for attachment in attachments:
            TicketAttachment.objects.create(
                ticket=ticket,
                file=attachment,
                original_filename=attachment.name,
                file_size=attachment.size,
                content_type=attachment.content_type,
                uploaded_by=request.user
            )
        
        # Respostas do formulário (os arquivos dos campos viram anexos do chamado também)
        if respostas_formulario:
            formularios.gravar_respostas(ticket, respostas_formulario, request.user)
            attachments = list(attachments) + [r['arquivo'] for r in respostas_formulario if r['arquivo'] is not None]

        # Criar atribuição em cópia se um usuário foi selecionado
        if copy_user_id:
            try:
                copy_user = User.objects.get(id=copy_user_id)
                TicketAssignment.objects.create(
                    ticket=ticket,
                    user=copy_user,
                    assigned_by=request.user,
                    is_active=True
                )
            except User.DoesNotExist:
                pass
        
        # Criar log inicial
        TicketLog.objects.create(
            ticket=ticket,
            user=request.user,
            new_status='ABERTO',
            observation='Chamado criado'
        )
        
        log_action(
            request.user, 
            'TICKET_CREATE', 
            f'Chamado criado: #{ticket.id} - {ticket.title}',
            request
        )
        
        # Medida disciplinar: o bloco "Dados da advertência" vira registro do módulo /advertencias/.
        if category and request.POST.get('adv_medida'):
            try:
                from django.db import transaction
                from advertencias.servicos import categorias_disciplinares, registrar_do_formulario
                if category.id in categorias_disciplinares():
                    with transaction.atomic():
                        registrar_do_formulario(ticket, request.POST, request.user)
            except Exception:  # noqa: BLE001 — o chamado já foi aberto; o módulo lê o texto depois
                logger.exception('Advertências: não deu para registrar o chamado #%s', ticket.id)

        if attachments:
            messages.success(request, f'Chamado #{ticket.id} criado com sucesso! {len(attachments)} arquivo(s) anexado(s).')
        else:
            messages.success(request, f'Chamado #{ticket.id} criado com sucesso!')
        return redirect('ticket_detail', ticket_id=ticket.id)
    
    return _tela_de_abertura(request)


def _tela_de_abertura(request, erros_formulario=None):
    """A tela /tickets/create/. Depois de um POST com erro, volta com o que foi enviado (título,
    setor, categoria, respostas do formulário e a mensagem em texto) e os erros de cada campo.
    O envio com anexos (fetch da tela, cabeçalho X-Abertura-Chamado) recebe o erro em JSON."""
    if request.method == 'POST' and request.headers.get('X-Abertura-Chamado') == 'fetch':
        return JsonResponse({'ok': False, 'erros': erros_formulario or {},
                             'mensagens': [str(m) for m in messages.get_messages(request)]}, status=400)
    sectors = Sector.objects.all()
    # Buscar todos os usuários ativos para cópia, exceto o usuário atual
    users = User.objects.filter(is_active=True).exclude(id=request.user.id).order_by('sector__name', 'first_name')
    context = {
        'sectors': sectors,
        'users': users,
        'prefill': _preenchimento_do_chamado(request.GET),
    }
    if request.method == 'POST':
        post = request.POST
        prefill = _preenchimento_do_chamado({
            'title': post.get('title') or '', 'sector': post.get('sector') or '',
            'category': post.get('category') or '',
            'description': formularios.texto_puro(post.get('description') or '').strip(),
        })
        prefill.update({
            'ativo': True, 'retorno': True,
            'modelo_antigo': post.get('modo_formulario') != '1',
            'priority': post.get('priority') or '',
            'campos': {nome[6:]: valor[:10000] for nome, valor in post.items()
                       if nome.startswith('campo_') and isinstance(valor, str)},
            'erros': erros_formulario or {},
        })
        context['prefill'] = prefill
        context['store_location'] = post.get('store_location') or ''
    context.update(_contexto_advertencia())
    return render(request, 'tickets/create.html', context)


# ========================
# PURCHASE ORDER API VIEWS
# ========================

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from .models import PurchaseOrderApproval, TicketComment
import json


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def approve_purchase_order(request, ticket_id, approval_id):
    """API para aprovar uma ordem de compra"""
    try:
        approval = PurchaseOrderApproval.objects.get(
            id=approval_id,
            ticket_id=ticket_id,
            approver=request.user,
            status='PENDING'
        )
        
        comment = request.data.get('comment', '')
        approval.approve(comment)
        
        # Adicionar comentário no ticket
        TicketComment.objects.create(
            ticket=approval.ticket,
            user=request.user,
            comment=f"Ordem de compra aprovada (R$ {approval.amount:.2f}). {comment}".strip(),
            comment_type='COMMENT'
        )
        
        return Response({
            'message': 'Ordem de compra aprovada com sucesso',
            'status': 'approved',
            'next_step': approval.approval_step + 1 if approval.approval_step < 3 else 'completed'
        })
        
    except PurchaseOrderApproval.DoesNotExist:
        return Response({
            'error': 'Aprovação não encontrada ou você não tem permissão para aprová-la'
        }, status=status.HTTP_404_NOT_FOUND)
    except Exception as e:
        return Response({
            'error': f'Erro ao processar aprovação: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def reject_purchase_order(request, ticket_id, approval_id):
    """API para rejeitar uma ordem de compra"""
    try:
        approval = PurchaseOrderApproval.objects.get(
            id=approval_id,
            ticket_id=ticket_id,
            approver=request.user,
            status='PENDING'
        )
        
        comment = request.data.get('comment', 'Ordem rejeitada')
        approval.reject(comment)
        
        # Adicionar comentário no ticket
        TicketComment.objects.create(
            ticket=approval.ticket,
            user=request.user,
            comment=f"Ordem de compra rejeitada (R$ {approval.amount:.2f}). Motivo: {comment}",
            comment_type='COMMENT'
        )
        
        # Atualizar status do ticket
        approval.ticket.status = 'REJEITADO'
        approval.ticket.save()
        
        return Response({
            'message': 'Ordem de compra rejeitada',
            'status': 'rejected',
            'reason': comment
        })
        
    except PurchaseOrderApproval.DoesNotExist:
        return Response({
            'error': 'Aprovação não encontrada ou você não tem permissão para rejeitá-la'
        }, status=status.HTTP_404_NOT_FOUND)
    except Exception as e:
        return Response({
            'error': f'Erro ao processar rejeição: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def pending_approvals(request):
    """API para listar aprovações pendentes do usuário"""
    try:
        approvals = PurchaseOrderApproval.objects.filter(
            approver=request.user,
            status='PENDING'
        ).select_related('ticket', 'ticket__category', 'ticket__created_by')
        
        approvals_data = []
        for approval in approvals:
            approvals_data.append({
                'id': approval.id,
                'ticket_id': approval.ticket.id,
                'ticket_title': approval.ticket.title,
                'amount': float(approval.amount),
                'created_at': approval.created_at.isoformat(),
                'approval_step': approval.approval_step,
                'created_by': approval.ticket.created_by.full_name,
                'category': approval.ticket.category.name if approval.ticket.category else None,
            })
        
        return Response({
            'approvals': approvals_data,
            'count': len(approvals_data)
        })
        
    except Exception as e:
        return Response({
            'error': f'Erro ao carregar aprovações: {str(e)}'
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def user_tickets_api(request, user_id):
    """
    API REST para buscar chamados de um usuário específico
    URL: /api/users/{user_id}/tickets/
    Retorna quantidade e títulos dos chamados do usuário
    """
    # O PADRÃO restrito só consulta os próprios: com o id do colega, a API
    # devolveria os chamados que a lista deixou de mostrar para ele.
    if chamados_restritos(request.user) and request.user.id != user_id:
        return JsonResponse({
            'error': 'Sem permissão para ver os chamados de outro usuário',
            'success': False
        }, status=403)

    try:
        # Buscar o usuário
        user = get_object_or_404(User, id=user_id)
        
        # Buscar todos os tickets do usuário
        tickets = Ticket.objects.filter(created_by=user).select_related('category', 'sector')
        
        # Preparar dados para resposta
        tickets_data = []
        for ticket in tickets:
            tickets_data.append({
                'id': ticket.id,
                'title': ticket.title,
                'status': ticket.status,
                'category': ticket.category.name if ticket.category else None,
                'sector': ticket.sector.name if ticket.sector else None,
                'created_at': ticket.created_at.isoformat(),
                'updated_at': ticket.updated_at.isoformat(),
            })
        
        # Contar por status
        status_counts = {
            'total': tickets.count(),
            'open': tickets.filter(status='OPEN').count(),
            'in_progress': tickets.filter(status='IN_PROGRESS').count(),
            'closed': tickets.filter(status='CLOSED').count(),
            'cancelled': tickets.filter(status='CANCELLED').count(),
        }
        
        return JsonResponse({
            'user': {
                'id': user.id,
                'username': user.username,
                'full_name': user.full_name,
                'email': user.email,
            },
            'tickets': {
                'count': status_counts['total'],
                'status_breakdown': status_counts,
                'data': tickets_data
            },
            'success': True
        })
        
    except User.DoesNotExist:
        return JsonResponse({
            'error': 'Usuário não encontrado',
            'success': False
        }, status=404)
        
    except Exception as e:
        return JsonResponse({
            'error': f'Erro interno do servidor: {str(e)}',
            'success': False
        }, status=500)


def export_tickets_csv(tickets):
    """Exporta tickets para CSV com descrição completa"""
    # Criar resposta HTTP com tipo CSV
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="chamados_completo_{timezone.now().strftime("%Y%m%d_%H%M%S")}.csv"'
    
    # Adicionar BOM para Excel reconhecer UTF-8
    response.write('\ufeff')
    
    writer = csv.writer(response)
    
    # Cabeçalhos expandidos
    writer.writerow([
        'ID',
        'Título',
        'Status',
        'Prioridade',
        'Categoria',
        'Setor',
        'Solicitante',
        'Email Solicitante',
        'PDV',
        'Loja/Local',
        'Responsável',
        'Data Criação',
        'Data Atualização',
        'Descrição Completa',
        'Imagens Anexadas',
        'Arquivos Anexados'
    ])
    
    # Dados
    for ticket in tickets.select_related('created_by', 'assigned_to', 'category', 'sector').prefetch_related('attachments'):
        # Processar anexos
        attachments = ticket.attachments.all()
        images_list = []
        files_list = []
        
        if attachments.exists():
            for attachment in attachments:
                # Construir URL completo do anexo
                # Em produção com MinIO, MEDIA_URL já contém o endpoint completo
                if hasattr(settings, 'USE_S3') and settings.USE_S3:
                    # MinIO: MEDIA_URL já inclui endpoint + bucket, precisa adicionar /media/
                    file_url = f"{settings.MEDIA_URL.rstrip('/')}/media/{attachment.file.name}"
                elif hasattr(settings, 'MEDIA_URL') and settings.MEDIA_URL.startswith('http'):
                    # URL absoluta (CDN ou similar)
                    file_url = f"{settings.MEDIA_URL.rstrip('/')}/{attachment.file.name}"
                elif hasattr(settings, 'MEDIA_URL') and hasattr(settings, 'SITE_URL'):
                    # URL relativa + domínio do site
                    file_url = f"{settings.SITE_URL.rstrip('/')}{settings.MEDIA_URL.rstrip('/')}/{attachment.file.name}"
                else:
                    # Fallback para métodos padrão
                    file_url = attachment.file.url if hasattr(attachment.file, 'url') else attachment.file.name
                
                # Verificar se é imagem
                is_image = False
                if attachment.content_type:
                    is_image = attachment.content_type.startswith('image/')
                elif attachment.original_filename:
                    image_extensions = ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.svg']
                    is_image = any(attachment.original_filename.lower().endswith(ext) for ext in image_extensions)
                
                attachment_info = f"{attachment.original_filename}: {file_url}"
                
                if is_image:
                    images_list.append(attachment_info)
                else:
                    files_list.append(attachment_info)
        
        images_text = '; '.join(images_list) if images_list else 'Nenhuma imagem'
        files_text = '; '.join(files_list) if files_list else 'Nenhum arquivo'
        
        writer.writerow([
            f'#{ticket.id:04d}',
            ticket.title,
            ticket.get_status_display(),
            ticket.get_priority_display() if hasattr(ticket, 'priority') else '',
            ticket.category.name if ticket.category else '',
            ticket.sector.name if ticket.sector else '',
            ticket.created_by.get_full_name() if ticket.created_by else '',
            ticket.created_by.email if ticket.created_by else '',
            ticket.created_by.pdv if ticket.created_by else '',
            ticket.store_location or '',
            ticket.assigned_to.get_full_name() if ticket.assigned_to else 'Não atribuído',
            ticket.created_at.strftime('%d/%m/%Y %H:%M'),
            ticket.updated_at.strftime('%d/%m/%Y %H:%M'),
            ticket.description,  # DESCRIÇÃO COMPLETA SEM CORTE
            images_text,
            files_text
        ])
    
    return response


def export_tickets_xlsx(tickets):
    """Exporta tickets para Excel (XLSX) com descrição completa e anexos"""
    from django.conf import settings
    
    # Criar workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Chamados"
    
    # Estilo do cabeçalho
    header_fill = PatternFill(start_color="1F4788", end_color="1F4788", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=12)
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    
    # Borda para células
    thin_border = Border(
        left=Side(style='thin', color='CCCCCC'),
        right=Side(style='thin', color='CCCCCC'),
        top=Side(style='thin', color='CCCCCC'),
        bottom=Side(style='thin', color='CCCCCC')
    )
    
    # Cabeçalhos expandidos
    headers = [
        'ID',
        'Título',
        'Status',
        'Prioridade',
        'Categoria',
        'Setor',
        'Solicitante',
        'Email Solicitante',
        'PDV',
        'Loja/Local',
        'Responsável',
        'Data Criação',
        'Data Atualização',
        'Descrição Completa',
        'Imagens Anexadas',
        'Arquivos Anexados'
    ]
    
    # Aplicar cabeçalhos
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_alignment
        cell.border = thin_border
    
    # Ajustar largura das colunas
    column_widths = {
        1: 8,   # ID
        2: 35,  # Título
        3: 12,  # Status
        4: 12,  # Prioridade
        5: 20,  # Categoria
        6: 18,  # Setor
        7: 22,  # Solicitante
        8: 28,  # Email
        9: 18,  # PDV
        10: 24, # Loja/Local
        11: 22, # Responsável
        12: 16, # Data Criação
        13: 16, # Data Atualização
        14: 60, # Descrição Completa
        15: 50, # Imagens
        16: 50  # Arquivos
    }
    
    for col, width in column_widths.items():
        ws.column_dimensions[get_column_letter(col)].width = width
    
    # Congelar primeira linha (cabeçalho)
    ws.freeze_panes = 'A2'
    
    # Estilos para dados
    link_font = Font(color="0563C1", underline="single")
    data_alignment = Alignment(vertical="top", wrap_text=True)
    
    # Dados
    for row_num, ticket in enumerate(tickets.select_related('created_by', 'assigned_to', 'category', 'sector').prefetch_related('attachments'), start=2):
        # Coluna 1: ID
        cell = ws.cell(row=row_num, column=1, value=f'#{ticket.id:04d}')
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border
        
        # Coluna 2: Título
        cell = ws.cell(row=row_num, column=2, value=ticket.title)
        cell.alignment = data_alignment
        cell.border = thin_border
        
        # Coluna 3: Status
        cell = ws.cell(row=row_num, column=3, value=ticket.get_status_display())
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border
        
        # Coluna 4: Prioridade
        priority = ticket.get_priority_display() if hasattr(ticket, 'priority') else ''
        cell = ws.cell(row=row_num, column=4, value=priority)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border
        
        # Coluna 5: Categoria
        cell = ws.cell(row=row_num, column=5, value=ticket.category.name if ticket.category else '')
        cell.alignment = data_alignment
        cell.border = thin_border
        
        # Coluna 6: Setor
        cell = ws.cell(row=row_num, column=6, value=ticket.sector.name if ticket.sector else '')
        cell.alignment = data_alignment
        cell.border = thin_border
        
        # Coluna 7: Solicitante
        cell = ws.cell(row=row_num, column=7, value=ticket.created_by.get_full_name() if ticket.created_by else '')
        cell.alignment = data_alignment
        cell.border = thin_border
        
        # Coluna 8: Email Solicitante
        cell = ws.cell(row=row_num, column=8, value=ticket.created_by.email if ticket.created_by else '')
        cell.alignment = data_alignment
        cell.border = thin_border
        
        # Coluna 9: PDV
        cell = ws.cell(row=row_num, column=9, value=ticket.created_by.pdv if ticket.created_by else '')
        cell.alignment = data_alignment
        cell.border = thin_border
        
        # Coluna 10: Loja/Local (o que o solicitante escolheu no chamado)
        cell = ws.cell(row=row_num, column=10, value=ticket.store_location or '')
        cell.alignment = data_alignment
        cell.border = thin_border

        # Coluna 11: Responsável
        cell = ws.cell(row=row_num, column=11, value=ticket.assigned_to.get_full_name() if ticket.assigned_to else 'Não atribuído')
        cell.alignment = data_alignment
        cell.border = thin_border
        
        # Coluna 12: Data Criação
        cell = ws.cell(row=row_num, column=12, value=ticket.created_at.strftime('%d/%m/%Y %H:%M'))
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border
        
        # Coluna 13: Data Atualização
        cell = ws.cell(row=row_num, column=13, value=ticket.updated_at.strftime('%d/%m/%Y %H:%M'))
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border
        
        # Coluna 14: Descrição Completa (SEM CORTE)
        cell = ws.cell(row=row_num, column=14, value=ticket.description)
        cell.alignment = data_alignment
        cell.border = thin_border
        
        # Colunas 15 e 16: Anexos (Imagens e Arquivos)
        attachments = ticket.attachments.all()
        
        if attachments.exists():
            # Separar imagens e outros arquivos
            images = []
            files = []
            
            for attachment in attachments:
                # Construir URL completo do anexo
                # Em produção com MinIO, MEDIA_URL já contém o endpoint completo
                # Ex: https://minio.example.com/bucket/ ou http://localhost:9000/bucket/
                if hasattr(settings, 'USE_S3') and settings.USE_S3:
                    # MinIO: MEDIA_URL já inclui endpoint + bucket, precisa adicionar /media/
                    file_url = f"{settings.MEDIA_URL.rstrip('/')}/media/{attachment.file.name}"
                elif hasattr(settings, 'MEDIA_URL') and settings.MEDIA_URL.startswith('http'):
                    # URL absoluta (CDN ou similar)
                    file_url = f"{settings.MEDIA_URL.rstrip('/')}/{attachment.file.name}"
                elif hasattr(settings, 'MEDIA_URL') and hasattr(settings, 'SITE_URL'):
                    # URL relativa + domínio do site
                    file_url = f"{settings.SITE_URL.rstrip('/')}{settings.MEDIA_URL.rstrip('/')}/{attachment.file.name}"
                else:
                    # Fallback para métodos padrão
                    file_url = attachment.file.url if hasattr(attachment.file, 'url') else attachment.file.name
                
                # Verificar se é imagem
                is_image = False
                if attachment.content_type:
                    is_image = attachment.content_type.startswith('image/')
                elif attachment.original_filename:
                    image_extensions = ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.svg']
                    is_image = any(attachment.original_filename.lower().endswith(ext) for ext in image_extensions)
                
                attachment_info = f"{attachment.original_filename}\n{file_url}"
                
                if is_image:
                    images.append(attachment_info)
                else:
                    files.append(attachment_info)
            
            # Coluna 15: Imagens
            images_text = '\n\n'.join(images) if images else 'Nenhuma imagem'
            cell = ws.cell(row=row_num, column=15, value=images_text)
            cell.alignment = data_alignment
            cell.border = thin_border
            if images:
                cell.font = link_font
            
            # Coluna 16: Arquivos
            files_text = '\n\n'.join(files) if files else 'Nenhum arquivo'
            cell = ws.cell(row=row_num, column=16, value=files_text)
            cell.alignment = data_alignment
            cell.border = thin_border
            if files:
                cell.font = link_font
        else:
            # Sem anexos
            cell = ws.cell(row=row_num, column=15, value='Nenhuma imagem')
            cell.alignment = data_alignment
            cell.border = thin_border
            cell.font = Font(color="999999", italic=True)
            
            cell = ws.cell(row=row_num, column=16, value='Nenhum arquivo')
            cell.alignment = data_alignment
            cell.border = thin_border
            cell.font = Font(color="999999", italic=True)
        
        # Ajustar altura da linha para acomodar conteúdo
        ws.row_dimensions[row_num].height = max(30, len(ticket.description) / 3)
    
    # Criar resposta HTTP
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="chamados_completo_{timezone.now().strftime("%Y%m%d_%H%M%S")}.xlsx"'
    
    # Salvar workbook na resposta
    wb.save(response)
    
    return response


@login_required
def tickets_export_view(request):
    """View dedicada para exportação de chamados com todos os filtros aplicados"""
    user = request.user
    
    # Coletar todos os filtros da URL (mesma lógica da tickets_list_view)
    search = request.GET.get('search', '')
    status_filter = request.GET.getlist('status')
    origem_filter = request.GET.get('origem', '')
    categoria_filter = request.GET.get('categoria', '')
    setor_filter = request.GET.get('setor', '')
    prioridade_filter = request.GET.get('prioridade', '')
    carteira_filter = request.GET.get('carteira', '')
    atribuidos_filter = request.GET.get('atribuidos', '')
    
    # Filtros avançados para SUPERADMIN
    created_by_filter = request.GET.get('created_by', '')
    created_by_sector_filter = request.GET.get('created_by_sector', '')
    assigned_to_filter = request.GET.get('assigned_to', '')
    date_from_filter = request.GET.get('date_from', '')
    date_to_filter = request.GET.get('date_to', '')
    user_hierarchy_filter = request.GET.get('user_hierarchy', '')
    has_attachments_filter = request.GET.get('has_attachments', '')
    has_comments_filter = request.GET.get('has_comments', '')
    overdue_filter = request.GET.get('overdue', '')
    
    # Filtro base
    base_filter = models.Q(created_by=user)
    
    # Filtrar tickets baseado na hierarquia do usuário (mesma lógica)
    if user.can_view_all_tickets():
        tickets = Ticket.objects.all()
    elif chamados_restritos(user):
        # PADRÃO fora do grupo GERENTES: exporta só o que a lista mostra a ele.
        tickets = Ticket.objects.filter(filtro_do_padrao_restrito(user)).distinct()
    elif user.can_view_sector_tickets():
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
        
        tickets = Ticket.objects.filter(
            base_filter |
            models.Q(sector__in=user_sectors) |
            models.Q(assigned_to=user) |
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)
        ).distinct()
    else:
        tickets = Ticket.objects.filter(
            base_filter |
            models.Q(assigned_to=user) |
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)
        ).exclude(status='FECHADO').distinct()
    
    # Aplicar filtros (copiado da tickets_list_view)
    
    # Filtro por origem
    if origem_filter == 'meus':
        tickets = tickets.filter(created_by=user)
    elif origem_filter == 'setor':
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
        tickets = tickets.filter(sector__in=user_sectors).exclude(created_by=user)
    
    # Filtro por chamados atribuídos
    if atribuidos_filter == 'sim':
        tickets = tickets.filter(
            models.Q(assigned_to=user) |
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)
        ).distinct()
    
    # Filtro por status
    if status_filter:
        if 'abertos' in status_filter:
            tickets = tickets.filter(status='ABERTO')
        elif 'nao_resolvidos' in status_filter:
            tickets = tickets.exclude(status__in=['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO'])
        else:
            valid_statuses = [s for s in status_filter if s in ['ABERTO', 'EM_ANDAMENTO', 'RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO']]
            if valid_statuses:
                tickets = tickets.filter(status__in=valid_statuses)
    
    # Filtro por categoria
    if categoria_filter:
        tickets = tickets.filter(category_id=categoria_filter)
    
    # Filtro por setor
    if setor_filter:
        if user.hierarchy == 'SUPERADMIN' or user.can_view_all_tickets():
            tickets = tickets.filter(sector_id=setor_filter)
        else:
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            sector_ids = [s.id for s in user_sectors] if user_sectors else []
            if int(setor_filter) in sector_ids:
                tickets = tickets.filter(sector_id=setor_filter)
    
    # Filtro por prioridade
    if prioridade_filter:
        tickets = tickets.filter(priority=prioridade_filter)
    
    # Filtro por carteira
    if carteira_filter:
        from communications.models import CommunicationGroup
        try:
            carteira_group = CommunicationGroup.objects.get(id=carteira_filter)
            carteira_users = carteira_group.members.filter(is_active=True)
            carteira_sectors = Sector.objects.filter(
                models.Q(users__in=carteira_users) |
                models.Q(primary_users__in=carteira_users)
            ).distinct()
            
            tickets = tickets.filter(
                models.Q(sector__in=carteira_sectors) |
                models.Q(assigned_to__in=carteira_users) |
                models.Q(additional_assignments__user__in=carteira_users, additional_assignments__is_active=True)
            ).distinct()
        except CommunicationGroup.DoesNotExist:
            pass
    
    # Filtro por pesquisa
    if search:
        tickets = tickets.filter(
            models.Q(title__icontains=search) |
            models.Q(description__icontains=search) |
            models.Q(id__icontains=search)
        )
    
    # Aplicar filtros avançados apenas para SUPERADMIN
    if user.hierarchy == 'SUPERADMIN':
        if created_by_filter:
            tickets = tickets.filter(created_by_id=created_by_filter)
        
        if created_by_sector_filter:
            tickets = tickets.filter(
                models.Q(created_by__sector_id=created_by_sector_filter) |
                models.Q(created_by__sectors__id=created_by_sector_filter)
            ).distinct()
        
        if assigned_to_filter:
            if assigned_to_filter == 'unassigned':
                tickets = tickets.filter(assigned_to__isnull=True)
            else:
                tickets = tickets.filter(assigned_to_id=assigned_to_filter)
        
        if date_from_filter:
            from django.utils.dateparse import parse_date
            date_from = parse_date(date_from_filter)
            if date_from:
                tickets = tickets.filter(created_at__date__gte=date_from)
        
        if date_to_filter:
            from django.utils.dateparse import parse_date
            date_to = parse_date(date_to_filter)
            if date_to:
                tickets = tickets.filter(created_at__date__lte=date_to)
        
        if user_hierarchy_filter:
            tickets = tickets.filter(created_by__hierarchy=user_hierarchy_filter)
        
        if has_attachments_filter == 'yes':
            tickets = tickets.filter(attachments__isnull=False).distinct()
        elif has_attachments_filter == 'no':
            tickets = tickets.filter(attachments__isnull=True)
        
        if has_comments_filter == 'yes':
            tickets = tickets.filter(comments__isnull=False).distinct()
        elif has_comments_filter == 'no':
            tickets = tickets.filter(comments__isnull=True)
        
        if overdue_filter:
            now = timezone.now()
            if overdue_filter == 'yes':
                tickets = tickets.filter(
                    models.Q(due_date__lt=now) & 
                    ~models.Q(status__in=['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO'])
                )
            elif overdue_filter == 'no':
                tickets = tickets.filter(
                    models.Q(due_date__gte=now) | 
                    models.Q(status__in=['RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO'])
                )
    
    # Ordenar por data de atualização
    tickets = tickets.order_by('-updated_at')
    
    # Verificar formato de exportação (padrão: Excel)
    export_format = request.GET.get('export', 'excel')
    
    if export_format == 'csv':
        return export_tickets_csv(tickets)
    else:
        return export_tickets_xlsx(tickets)


@login_required
@require_POST
def ticket_tags_view(request, ticket_id):
    """Põe e tira etiquetas de um chamado, e cria etiqueta nova na hora.

    Etiquetar é organização do dia a dia de quem atende, não configuração: por
    isso dá para criar a etiqueta no próprio chamado, em vez de abrir uma tela
    à parte e voltar. Quem pode mexer no chamado pode etiquetá-lo.
    """
    ticket = get_object_or_404(Ticket, id=ticket_id)
    if not (request.user.can_view_all_tickets()
            or ticket.created_by_id == request.user.id
            or ticket.assigned_to_id == request.user.id
            or request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']):
        messages.error(request, 'Sem permissão para etiquetar este chamado.')
        return redirect('ticket_detail', ticket_id=ticket.id)

    escolhidas = [int(v) for v in request.POST.getlist('tags') if str(v).isdigit()]
    nova = (request.POST.get('nova_tag') or '').strip()[:40]
    if nova:
        tag, _criada = TicketTag.objects.get_or_create(
            nome__iexact=nova,
            defaults={'nome': nova, 'criada_por': request.user})
        escolhidas.append(tag.id)

    ticket.tags.set(TicketTag.objects.filter(id__in=escolhidas, ativa=True))
    messages.success(request, 'Etiquetas atualizadas.')
    return redirect('ticket_detail', ticket_id=ticket.id)
