import datetime
import logging
import mimetypes
import re
import unicodedata

from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_http_methods
from django.utils import timezone

logger = logging.getLogger(__name__)
from django.utils.dateparse import parse_date
from django.db.models import Sum, Max
from django.db import transaction
from decimal import Decimal
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter
from .models import (CATEGORIA_DOC_ADMISSIONAL, CATEGORIA_DOC_ATESTADO, CATEGORIA_DOC_DECLARACAO, CATEGORIA_DOC_OUTROS,
                     CATEGORIA_DOC_PESSOAL, CategoriaDocumento, categorias_documento,
                     User, Sector, UserSession, normalize_cpf, RequiredDocument, UserDocument,
                     EmergencyContact, Dependent)
from . import foto_setor
from .serializers import UserSerializer, SectorSerializer
from .empresas_contratacao import contexto_empresas_contratacao, empresa_digitada
from core.middleware import log_action
import json


def _parse_bool_excel(value, default=False):
    if value is None or value == '':
        return default
    return str(value).strip().lower() in ['sim', 'true', '1', 'yes', 'y']


def _parse_date_excel(value):
    if not value:
        return None
    from datetime import datetime
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        for fmt in ('%d/%m/%Y', '%Y-%m-%d'):
            try:
                return datetime.strptime(value, fmt).date()
            except Exception:
                continue
        return None
    return value


def _depois_de_entrar(request):
    """Para onde a pessoa ia antes do login (``?next=``), se for uma página deste portal; senão, a home."""
    from django.utils.http import url_has_allowed_host_and_scheme
    destino = request.POST.get('next') or request.GET.get('next') or ''
    if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return destino
    return 'home'


def login_view(request):
    if request.user.is_authenticated:
        # Sempre a home: página sem permissão manda para cá com ?next=, e voltar para ela não teria fim.
        return redirect('home')
    
    if request.method == 'POST':
        email = request.POST.get('email')
        password = request.POST.get('password')
        
        user = authenticate(request, username=email, password=password)
        if user is not None:
            login(request, user)
            log_action(user, 'USER_LOGIN', f'Login realizado: {email}', request)
            return redirect(_depois_de_entrar(request))
        else:
            messages.error(request, 'Email ou senha inválidos.')
    
    return render(request, 'users/login.html')

# Espera entre dois pedidos de recuperação para o mesmo e-mail. Sem isso,
# qualquer um enche a caixa de entrada de um colega apertando o botão.
INTERVALO_RECUPERACAO_SEGUNDOS = 120


def _link_de_recuperacao(request, user):
    from django.contrib.auth.tokens import default_token_generator
    from django.urls import reverse
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    caminho = reverse('reset_password', kwargs={
        'uidb64': urlsafe_base64_encode(force_bytes(user.pk)),
        'token': default_token_generator.make_token(user),
    })
    return request.build_absolute_uri(caminho)


@login_required
def logout_view(request):
    user = request.user
    log_action(user, 'USER_LOGOUT', f'Logout realizado: {user.email}', request)
    logout(request)
    return redirect('login')


@login_required
def dashboard_view(request):
    from tickets.models import Ticket
    from communications.models import Communication
    from django.db.models import Q, Count
    from django.db import models
    from django.utils import timezone
    
    user = request.user
    
    # Filtro base: TODOS os usuários sempre veem seus próprios chamados
    base_filter = models.Q(created_by=user)
    
    # Estatísticas de tickets
    if user.can_view_all_tickets():
        # Admin vê todos os tickets (incluindo fechados)
        user_tickets = Ticket.objects.all()
    elif user.can_view_sector_tickets():
        # Supervisores veem: seus próprios tickets + tickets dos setores + tickets atribuídos
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
        
        user_tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets
            models.Q(sector__in=user_sectors) |
            models.Q(assigned_to=user)
        ).distinct()
    else:
        # Usuários comuns veem: seus próprios tickets + tickets atribuídos
        # Excluindo tickets fechados
        user_tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets
            models.Q(assigned_to=user) |
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)
        ).exclude(status='FECHADO').distinct()
    
    # Chamados recentes - mesma lógica
    if user.can_view_all_tickets():
        # Admin vê todos os tickets
        sector_recent_tickets = Ticket.objects.all()
    elif user.can_view_sector_tickets():
        # Supervisores veem: seus próprios tickets + tickets dos setores + tickets atribuídos
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
        
        sector_recent_tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets
            models.Q(sector__in=user_sectors) |
            models.Q(assigned_to=user)
        ).distinct()
    else:
        # Usuários comuns veem: seus próprios tickets + tickets atribuídos
        # Excluindo tickets fechados
        sector_recent_tickets = Ticket.objects.filter(
            base_filter |  # Sempre inclui próprios tickets
            models.Q(assigned_to=user) |
            models.Q(additional_assignments__user=user, additional_assignments__is_active=True)
        ).exclude(status='FECHADO').distinct()
    from tickets.permissions import recortar_para
    user_tickets = recortar_para(user, user_tickets)
    sector_recent_tickets = recortar_para(user, sector_recent_tickets)
    ticket_stats = {
        'total': user_tickets.count(),
        'abertos': user_tickets.filter(status='ABERTO').count(),
        'em_andamento': user_tickets.filter(status='EM_ANDAMENTO').count(),
        'aguardando_aprovacao': user_tickets.filter(status='AGUARDANDO_APROVACAO').count(),
        'resolvidos': user_tickets.filter(status='RESOLVIDO').count(),
        'fechados': user_tickets.filter(status='FECHADO').count(),
        'overdue': user_tickets.filter(due_date__lt=timezone.now(), status__in=['ABERTO', 'EM_ANDAMENTO']).count(),
    }
    
    # Comunicados não lidos (apenas os ativos)
    now = timezone.now()
    
    unread_communications = Communication.objects.filter(
        Q(recipients=user) | Q(send_to_all=True)
    ).filter(
        Q(active_from__isnull=True) | Q(active_from__lte=now)
    ).filter(
        Q(active_until__isnull=True) | Q(active_until__gte=now)
    ).exclude(
        communicationread__user=user
    ).distinct()[:5]
    
    # Tickets recentes (sempre do setor, exceto superadmin) - limitado a 3
    recent_tickets = sector_recent_tickets.order_by('-created_at')[:3]
    
    # Tickets em atraso que o usuário pode ver
    overdue_tickets = user_tickets.filter(
        due_date__lt=timezone.now(),
        status__in=['ABERTO', 'EM_ANDAMENTO']
    ).order_by('due_date')[:5]
    
    # Stats para o template (compatível com o formato antigo)
    stats = {
        'total_tickets': ticket_stats['total'],
        'open_tickets': ticket_stats['abertos'],
        'pending_tickets': ticket_stats['em_andamento'],
        'closed_tickets': ticket_stats['fechados'],
        'overdue_tickets': ticket_stats['overdue'],
        'active_users': User.objects.filter(is_active=True).count(),
    }
    
    context = {
        'user': user,
        'user_balance': user.balance_cs,
        'ticket_stats': ticket_stats,
        'stats': stats,
        'unread_communications': unread_communications,
        'recent_tickets': recent_tickets,
        'overdue_tickets': overdue_tickets,
    }
    return render(request, 'dashboard.html', context)


@login_required
def admin_panel_view(request):
    """Painel administrativo para superadmin/administrativo"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    from prizes.models import CSTransaction
    from tickets.models import Ticket
    from django.db.models import Sum
    
    # Calcular C$ em circulação (soma de todos os saldos dos usuários)
    total_cs_circulation = User.objects.aggregate(
        total=Sum('balance_cs')
    )['total'] or 0
    
    # Contar chamados abertos
    open_tickets_count = Ticket.objects.filter(
        status__in=['ABERTO', 'EM_ANDAMENTO']
    ).count()
    
    # Contar transações C$ pendentes
    pending_transactions_count = CSTransaction.objects.filter(
        status='PENDING',
        transaction_type='CREDIT'
    ).count()
    
    context = {
        'total_users': User.objects.count(),
        'total_sectors': Sector.objects.count(),
        'pending_transactions_count': pending_transactions_count,
        'total_cs_circulation': total_cs_circulation,
        'open_tickets_count': open_tickets_count,
        'user': request.user,
    }
    return render(request, 'admin/panel.html', context)


@login_required
def manage_users_view(request):
    """Gerenciar usuários"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    users = User.objects.all().select_related('sector')

    total_users_count = users.count()
    active_users_count = users.filter(is_active=True).count()
    superadmin_count = users.filter(hierarchy='SUPERADMIN').count()
    
    # O template não chama método com argumento: a permissão de cada linha é
    # resolvida aqui, para o botão de editar não aparecer em quem está acima.
    users = list(users)
    for u in users:
        u.pode_editar = request.user.pode_editar_usuario(u)
        u.pode_apagar = request.user.pode_apagar_usuario(u)

    # Os números do topo filtram a lista com um clique: contam pela mesma situação que cada linha mostra.
    por_status = {}
    for u in users:
        chave = (u.status or 'ATIVO').lower()
        por_status[chave] = por_status.get(chave, 0) + 1
    cartoes = [{'rotulo': 'Total', 'icone': 'fa-users', 'n': total_users_count, 'campo': '', 'valor': ''}]
    cartoes += [{'rotulo': rotulo, 'icone': icone, 'n': por_status.get(valor, 0), 'campo': 'status', 'valor': valor}
                for rotulo, icone, valor in (('Ativos', 'fa-user-check', 'ativo'), ('Afastados', 'fa-user-clock', 'afastado'),
                                             ('Férias', 'fa-umbrella-beach', 'ferias'), ('Inativos', 'fa-user-slash', 'inativo'))]
    cartoes.append({'rotulo': 'Superadmin', 'icone': 'fa-crown', 'n': superadmin_count, 'campo': 'hierarquia', 'valor': 'SUPERADMIN'})

    context = {
        'users': users,
        'cartoes': cartoes,
        'hierarquias': User.HIERARCHY_CHOICES,
        'sectors': Sector.objects.all(),
        'user': request.user,
        'can_change_photos': request.user.can_manage_user_photos(),
        'can_edit_users': request.user.can_edit_users(),
        'can_delete_users': request.user.is_superuser or request.user.can_delete_users(),
        'total_users_count': total_users_count,
        'active_users_count': active_users_count,
        'superadmin_count': superadmin_count,
    }
    # O quadro do mês fica ao lado da lista de usuários: é de lá que se chega
    # à árvore por loja.
    from users.hc import pode_validar as _pode_validar_hc
    context['pode_ver_hc'] = _pode_validar_hc(request.user)

    return render(request, 'admin/users.html', context)


def _impacto_da_exclusao(alvo):
    """O que vai junto ao apagar `alvo` — e o que impede apagar.

    Usa o coletor do admin do Django: segue as ligações em cascata e separa o que
    é protegido (PROTECT/RESTRICT), que impede a exclusão.
    """
    from django.contrib.admin.utils import NestedObjects
    from django.db import router

    coletor = NestedObjects(using=router.db_for_write(User))
    coletor.collect([alvo])

    def resumo(contagem):
        linhas = [{'tipo': str(modelo._meta.verbose_name_plural), 'quantidade': n}
                  for modelo, n in contagem.items() if n]
        return sorted(linhas, key=lambda linha: (-linha['quantidade'], linha['tipo']))

    apagados = {modelo: len(objetos) for modelo, objetos in coletor.model_objs.items()
                if modelo is not User and not modelo._meta.auto_created}
    protegidos = {}
    for objeto in coletor.protected:
        protegidos[type(objeto)] = protegidos.get(type(objeto), 0) + 1
    return {'apagados': resumo(apagados), 'bloqueios': resumo(protegidos)}


@login_required
@require_http_methods(['GET', 'POST'])
def delete_user_view(request, user_id):
    """Apagar um usuário (SUPERADMIN).

    GET devolve em JSON o que vai junto e o que impede — a tela mostra isso antes
    de confirmar. POST apaga, exigindo que se digite o usuário (login) igualzinho.
    """
    from django.db.models import ProtectedError, RestrictedError

    alvo = get_object_or_404(User, pk=user_id)
    if not request.user.pode_apagar_usuario(alvo):
        if request.method == 'GET':
            return JsonResponse({'ok': False, 'erro': 'Você não pode apagar este usuário.'}, status=403)
        messages.error(request, 'Você não pode apagar este usuário.')
        return redirect('manage_users')

    nome = alvo.get_full_name() or alvo.username
    if request.method == 'GET':
        return JsonResponse({'ok': True, 'nome': nome, 'username': alvo.username,
                             **_impacto_da_exclusao(alvo)})

    if (request.POST.get('confirmacao') or '').strip() != alvo.username:
        messages.error(request, f'Para apagar {nome}, digite o usuário "{alvo.username}" exatamente como aparece.')
        return redirect('manage_users')

    email, ident = alvo.email, alvo.pk
    try:
        with transaction.atomic():
            alvo.delete()
    except (ProtectedError, RestrictedError) as exc:
        objetos = getattr(exc, 'protected_objects', None) or getattr(exc, 'restricted_objects', None) or []
        tipos = sorted({str(type(o)._meta.verbose_name_plural) for o in objetos})
        messages.error(
            request,
            f'{nome} não pode ser apagado: há registros que dependem dele ({", ".join(tipos)}). '
            f'Desative o usuário em vez de apagar — o acesso some e o histórico continua.')
        return redirect('manage_users')

    log_action(request.user, 'ADMIN_ACTION', f'Apagou o usuário {nome} ({email}, id {ident}).', request)
    messages.success(request, f'Usuário {nome} apagado.')
    return redirect('manage_users')


@login_required
def manage_sessions_view(request):
    """Lista todas as sessões ativas dos usuários (IP, localização, dispositivo)."""
    if not request.user.can_access_admin_panel():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')

    from django.contrib.sessions.models import Session

    now = timezone.now()
    # Chaves de sessões do Django que ainda são válidas (não expiradas).
    valid_keys = set(
        Session.objects.filter(expire_date__gt=now).values_list('session_key', flat=True)
    )

    # Remove registros órfãos (sessões já expiradas/derrubadas) para manter a lista fiel.
    UserSession.objects.exclude(session_key__in=valid_keys).delete()

    sessions = list(
        UserSession.objects.select_related('user', 'user__sector')
        .filter(session_key__in=valid_keys)
        .order_by('user__first_name', 'user__last_name', '-last_activity')
    )

    current_key = request.session.session_key
    for s in sessions:
        s.is_current = (s.session_key == current_key)

    context = {
        'user': request.user,
        'sessions': sessions,
        'total_sessions': len(sessions),
        'online_users_count': len({s.user_id for s in sessions}),
        'mobile_sessions_count': sum(1 for s in sessions if s.is_mobile),
    }
    return render(request, 'admin/sessions.html', context)


@login_required
@require_POST
def terminate_session_view(request):
    """Derruba uma sessão específica pelo session_key."""
    if not request.user.can_access_admin_panel():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')

    from django.contrib.sessions.models import Session

    session_key = request.POST.get('session_key', '').strip()
    if not session_key:
        messages.error(request, 'Sessão inválida.')
        return redirect('manage_sessions')

    target = UserSession.objects.filter(session_key=session_key).select_related('user').first()
    target_label = target.user.get_full_name() or target.user.email if target else 'usuário'

    Session.objects.filter(session_key=session_key).delete()
    UserSession.objects.filter(session_key=session_key).delete()

    log_action(
        request.user,
        'ADMIN_ACTION',
        f'Sessão derrubada ({session_key[:8]}...) do usuário {target_label}',
        request,
    )

    if session_key == request.session.session_key:
        messages.success(request, 'Sua própria sessão foi encerrada.')
        return redirect('login')

    messages.success(request, f'Sessão de {target_label} derrubada com sucesso.')
    return redirect('manage_sessions')


@login_required
def export_users_excel(request):
    """Exportar dados de usuários em Excel"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    # Criar workbook
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Usuários"
    
    # Definir cabeçalhos
    headers = [
        'Username', 'Email', 'Nome Completo', 'Telefone', 
        'Setor ID', 'Setor Nome', 'Hierarquia', 'Saldo C$', 'Ativo', 
        'Data Criação', 'Último Login',
        'CPF', 'PIS', 'Cargo', 'Data Nascimento', 'Data Admissão', 'Se Há Janela de Experiencia', 'Data de Demissão',
        'Login/Código', 'PDV', 'Bairro', 'Cidade',
        'Perfil DISC', 'Tamanho Blusa', 'Tamanho Calça',
        # Depois das 25 colunas que a importação lê: ela ignora o que vem a mais.
        'Empresa de contratação',
    ]
    
    # Estilizar cabeçalhos
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_alignment = Alignment(horizontal="center", vertical="center")
    
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
    
    # Buscar dados dos usuários
    users = User.objects.all().select_related('sector').order_by('first_name', 'last_name')
    
    # Preencher dados
    for row, user in enumerate(users, 2):
        ws.cell(row=row, column=1, value=user.username)
        ws.cell(row=row, column=2, value=user.email)
        ws.cell(row=row, column=3, value=f"{user.first_name} {user.last_name}".strip())
        ws.cell(row=row, column=4, value=user.phone or "")
        ws.cell(row=row, column=5, value=user.sector.id if user.sector else "")
        ws.cell(row=row, column=6, value=user.sector.name if user.sector else "")
        ws.cell(row=row, column=7, value=user.hierarchy)
        ws.cell(row=row, column=8, value=float(user.balance_cs))
        ws.cell(row=row, column=9, value="Sim" if user.is_active else "Não")
        ws.cell(row=row, column=10, value=user.date_joined.strftime("%Y-%m-%d %H:%M:%S"))
        ws.cell(row=row, column=11, value=user.last_login.strftime("%Y-%m-%d %H:%M:%S") if user.last_login else "")
        # Novos campos de RH
        ws.cell(row=row, column=12, value=normalize_cpf(user.cpf))
        ws.cell(row=row, column=13, value=user.pis or "")
        ws.cell(row=row, column=14, value=user.job_title or "")
        ws.cell(row=row, column=15, value=user.birth_date.strftime("%d/%m/%Y") if user.birth_date else "")
        ws.cell(row=row, column=16, value=user.admission_date.strftime("%d/%m/%Y") if user.admission_date else "")
        ws.cell(row=row, column=17, value="Sim" if user.has_experience_window else "Não")
        ws.cell(row=row, column=18, value=user.demission_date.strftime("%d/%m/%Y") if user.demission_date else "")
        ws.cell(row=row, column=19, value=user.login_code or "")
        ws.cell(row=row, column=20, value=user.pdv or "")
        ws.cell(row=row, column=21, value=user.neighborhood or "")
        ws.cell(row=row, column=22, value=user.city or "")
        ws.cell(row=row, column=23, value=user.disc_profile or "")
        ws.cell(row=row, column=24, value=user.uniform_size_shirt or "")
        ws.cell(row=row, column=25, value=user.uniform_size_pants or "")
        ws.cell(row=row, column=26, value=user.empresa_contratacao or "")
    
    # Ajustar largura das colunas
    for col in range(1, len(headers) + 1):
        column_letter = get_column_letter(col)
        max_length = 0
        for row in ws[column_letter]:
            try:
                if len(str(row.value)) > max_length:
                    max_length = len(str(row.value))
            except:
                pass
        adjusted_width = min(max_length + 2, 50)
        ws.column_dimensions[column_letter].width = adjusted_width
    
    # Preparar response
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="usuarios_{timezone.now().strftime("%Y%m%d_%H%M%S")}.xlsx"'
    
    # Salvar workbook na response
    wb.save(response)
    
    # Log da ação
    log_action(
        request.user,
        'USER_EXPORT',
        f'Exportação de dados de usuários realizada',
        request
    )
    
    return response


@login_required
def import_users_excel(request):
    """Importar usuários de Excel"""
    if not request.user.can_edit_users():
        messages.error(request, 'Somente o SUPERADMIN pode importar/alterar cadastros em massa.')
        return redirect('manage_users')
    
    if request.method == 'POST':
        if 'excel_file' not in request.FILES:
            messages.error(request, 'Nenhum arquivo foi enviado.')
            return redirect('manage_users')
        
        excel_file = request.FILES['excel_file']
        
        try:
            # Ler o arquivo Excel
            wb = openpyxl.load_workbook(excel_file)
            ws = wb.active
            
            created_count = 0
            updated_count = 0
            error_count = 0
            errors = []
            
            # Processar cada linha (pular cabeçalho)
            for row_num, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
                try:
                    # Suporta planilha antiga (23 colunas) e nova (25 colunas)
                    row_data = list(row)
                    has_window_columns = len(row_data) >= 25
                    if len(row_data) >= 25:
                        row_data = row_data[:25]
                        (username, email, full_name, phone, sector_id, sector_name, hierarchy,
                         balance_cs, is_active, date_created, last_login,
                         cpf, pis, job_title, birth_date, admission_date, has_experience_window,
                         demission_date, login_code, pdv, neighborhood, city,
                         disc_profile, uniform_size_shirt, uniform_size_pants) = row_data
                    else:
                        row_data = row_data + [None] * (23 - len(row_data))
                        (username, email, full_name, phone, sector_id, sector_name, hierarchy,
                         balance_cs, is_active, date_created, last_login,
                         cpf, pis, job_title, birth_date, admission_date,
                         login_code, pdv, neighborhood, city,
                         disc_profile, uniform_size_shirt, uniform_size_pants) = row_data[:23]
                        has_experience_window = None
                        demission_date = None
                    
                    # Separar nome completo: primeira palavra = first_name, restante = last_name
                    name_parts = (full_name or '').strip().split()
                    first_name = name_parts[0] if name_parts else ''
                    last_name = ' '.join(name_parts[1:]) if len(name_parts) > 1 else ''

                    # Segurança: o importador não pode atribuir hierarquia acima da sua.
                    # Ignora o valor da planilha quando não permitido (novo vira PADRAO;
                    # existente mantém a hierarquia atual).
                    if hierarchy and not request.user.can_assign_hierarchy(hierarchy):
                        hierarchy = None

                    if not email:  # Email é obrigatório
                        continue
                    
                    # Buscar setor
                    sector = None
                    if sector_id:
                        try:
                            sector = Sector.objects.get(id=int(sector_id))
                        except Sector.DoesNotExist:
                            pass
                    
                    # Processar datas e campos normalizados
                    birth_date_parsed = _parse_date_excel(birth_date)
                    admission_date_parsed = _parse_date_excel(admission_date)
                    demission_date_parsed = _parse_date_excel(demission_date)
                    # Célula vazia = None: o usuário novo nasce com a janela marcada; o existente segue a regra de antes.
                    has_experience_window_parsed = _parse_bool_excel(has_experience_window, default=None) if has_window_columns else None
                    normalized_cpf = normalize_cpf(cpf)
                    
                    # Verificar se usuário já existe
                    user, created = User.objects.get_or_create(
                        email=email,
                        defaults={
                            'username': username or email,
                            'first_name': first_name or '',
                            'last_name': last_name or '',
                            'phone': phone or '',
                            'sector': sector,
                            'hierarchy': hierarchy or 'PADRAO',
                            'balance_cs': Decimal(str(balance_cs)) if balance_cs else Decimal('0'),
                            'is_active': _parse_bool_excel(is_active, default=True),
                            'cpf': normalized_cpf,
                            'pis': pis or '',
                            'job_title': job_title or '',
                            'birth_date': birth_date_parsed,
                            'admission_date': admission_date_parsed,
                            'has_experience_window': has_experience_window_parsed if has_experience_window_parsed is not None else True,
                            'demission_date': demission_date_parsed,
                            'login_code': login_code or '',
                            'pdv': pdv or '',
                            'neighborhood': neighborhood or '',
                            'city': city or '',
                            'disc_profile': disc_profile or '',
                            'uniform_size_shirt': uniform_size_shirt or '',
                            'uniform_size_pants': uniform_size_pants or '',
                        }
                    )
                    
                    if created:
                        # Definir senha padrão para novos usuários
                        user.set_password('123456')  # Senha padrão
                        user.save()
                        created_count += 1
                    else:
                        # Atualizar usuário existente
                        user.username = username or user.username
                        user.first_name = first_name or user.first_name
                        user.last_name = last_name or user.last_name
                        user.phone = phone or user.phone
                        if sector:
                            user.sector = sector
                        if hierarchy:
                            user.hierarchy = hierarchy
                        if balance_cs is not None:
                            user.balance_cs = Decimal(str(balance_cs))
                        if is_active is not None:
                            user.is_active = _parse_bool_excel(is_active, default=user.is_active)
                        # Novos campos
                        if cpf not in [None, '']:
                            user.cpf = normalized_cpf
                        if pis:
                            user.pis = pis
                        if job_title:
                            user.job_title = job_title
                        if birth_date_parsed:
                            user.birth_date = birth_date_parsed
                        if admission_date_parsed:
                            user.admission_date = admission_date_parsed
                        if has_window_columns:
                            user.has_experience_window = bool(has_experience_window_parsed)
                            user.demission_date = demission_date_parsed
                        if login_code:
                            user.login_code = login_code
                        if pdv:
                            user.pdv = pdv
                        if neighborhood:
                            user.neighborhood = neighborhood
                        if city:
                            user.city = city
                        if disc_profile:
                            user.disc_profile = disc_profile
                        if uniform_size_shirt:
                            user.uniform_size_shirt = uniform_size_shirt
                        if uniform_size_pants:
                            user.uniform_size_pants = uniform_size_pants
                        user.save()
                        updated_count += 1
                        
                except Exception as e:
                    error_count += 1
                    errors.append(f'Linha {row_num}: {str(e)}')
                    continue
            
            # Mensagem de resultado
            if created_count > 0 or updated_count > 0:
                message = f'Importação concluída! {created_count} usuários criados, {updated_count} usuários atualizados.'
                if error_count > 0:
                    message += f' {error_count} erros encontrados.'
                messages.success(request, message)
            else:
                messages.warning(request, 'Nenhum usuário foi importado.')
            
            if errors:
                for error in errors[:5]:  # Mostrar apenas os primeiros 5 erros
                    messages.error(request, error)
            
            # Log da ação
            log_action(
                request.user,
                'USER_IMPORT',
                f'Importação de usuários: {created_count} criados, {updated_count} atualizados, {error_count} erros',
                request
            )
            
        except Exception as e:
            messages.error(request, f'Erro ao processar arquivo: {str(e)}')
    
    return redirect('manage_users')


@login_required
def import_colaboradores_csv(request):
    """Importar dados de colaboradores de CSV usando nome como chave"""
    if not request.user.can_edit_users():
        messages.error(request, 'Somente o SUPERADMIN pode importar/alterar cadastros em massa.')
        return redirect('manage_users')
    
    if request.method == 'POST':
        if 'csv_file' not in request.FILES:
            messages.error(request, 'Nenhum arquivo foi enviado.')
            return redirect('manage_users')
        
        csv_file = request.FILES['csv_file']
        
        try:
            import csv
            import io
            from datetime import datetime
            
            # Ler o arquivo CSV
            decoded_file = csv_file.read().decode('utf-8-sig')
            reader = csv.DictReader(io.StringIO(decoded_file), delimiter=';')
            
            updated_count = 0
            not_found_count = 0
            error_count = 0
            errors = []
            not_found_names = []
            
            for row_num, row in enumerate(reader, 2):
                try:
                    # Pegar o nome do colaborador (chave)
                    colaborador_nome = row.get('Colaborador', '').strip()
                    
                    if not colaborador_nome:
                        continue
                    
                    # Normalizar nome (remover acentos e espaços extras)
                    import unicodedata
                    def normalize_name(name):
                        # Remover acentos
                        nfkd = unicodedata.normalize('NFKD', name)
                        without_accents = ''.join(c for c in nfkd if not unicodedata.combining(c))
                        # Converter para minúsculas e remover espaços extras
                        return ' '.join(without_accents.lower().split())
                    
                    # Separar nome: primeira palavra = first_name, restante = last_name
                    name_parts = colaborador_nome.split()
                    first_name = name_parts[0] if name_parts else ''
                    last_name = ' '.join(name_parts[1:]) if len(name_parts) > 1 else ''
                    full_name_normalized = normalize_name(colaborador_nome)
                    
                    # Tentar várias estratégias de busca
                    user = None
                    
                    # 1. Busca exata por first_name e last_name
                    user = User.objects.filter(
                        first_name__iexact=first_name,
                        last_name__iexact=last_name
                    ).first()
                    
                    # 2. Busca por nome completo concatenado
                    if not user:
                        for u in User.objects.all():
                            db_full_name = f"{u.first_name} {u.last_name}".strip()
                            if normalize_name(db_full_name) == full_name_normalized:
                                user = u
                                break
                    
                    # 3. Busca por primeiro nome + primeiro sobrenome (ignora nomes do meio)
                    if not user and len(name_parts) >= 2:
                        first = name_parts[0]
                        last = name_parts[-1]  # Último nome
                        for u in User.objects.filter(first_name__iexact=first):
                            if u.last_name and normalize_name(u.last_name).endswith(normalize_name(last)):
                                user = u
                                break
                            if u.last_name and normalize_name(last) in normalize_name(u.last_name):
                                user = u
                                break
                    
                    # 4. Busca contém (mais flexível)
                    if not user:
                        for u in User.objects.filter(first_name__iexact=first_name):
                            db_full = normalize_name(f"{u.first_name} {u.last_name}")
                            if full_name_normalized in db_full or db_full in full_name_normalized:
                                user = u
                                break
                    
                    if not user:
                        not_found_count += 1
                        not_found_names.append(colaborador_nome)
                        continue
                    
                    # Atualizar campos opcionais (apenas se tiver valor válido)
                    updated = False
                    
                    # Cargo
                    cargo = row.get('Cargo', '').strip()
                    if cargo and cargo != '#N/D':
                        user.job_title = cargo
                        updated = True
                    
                    # Data de Nascimento
                    birth_date_str = row.get('Data de Nascimento', '').strip()
                    if birth_date_str and birth_date_str != '#N/D':
                        try:
                            birth_date = datetime.strptime(birth_date_str, '%d/%m/%Y').date()
                            user.birth_date = birth_date
                            updated = True
                        except:
                            pass
                    
                    # CPF
                    cpf = row.get('CPF', '').strip()
                    if cpf and cpf != '#N/D':
                        user.cpf = normalize_cpf(cpf)
                        updated = True
                    
                    # PIS
                    pis = row.get('PIS', '').strip()
                    if pis and pis != '#N/D':
                        user.pis = pis
                        updated = True
                    
                    # Admissão
                    admission_str = row.get('Admissão', '').strip()
                    if admission_str and admission_str != '#N/D':
                        try:
                            admission_date = datetime.strptime(admission_str, '%d/%m/%Y').date()
                            user.admission_date = admission_date
                            updated = True
                        except:
                            pass
                    
                    # Login/Código (não altera username, salva em campo separado)
                    login = row.get('Login', '').strip()
                    if login and login != '#N/D':
                        user.login_code = login
                        updated = True
                    
                    # PDV
                    pdv = row.get('PDV', '').strip()
                    if pdv and pdv != '#N/D':
                        user.pdv = pdv
                        updated = True
                    
                    # Bairro
                    bairro = row.get('Bairro', '').strip()
                    if bairro and bairro != '#N/D':
                        user.neighborhood = bairro
                        updated = True
                    
                    # Cidade
                    cidade = row.get('Cidade', '').strip()
                    if cidade and cidade != '#N/D' and cidade != '0':
                        user.city = cidade
                        updated = True
                    
                    # Confianças - atualizar balance_cs se for um número válido
                    confiancas = row.get('Confianças', '').strip()
                    if confiancas and confiancas != '#N/D':
                        try:
                            # Tratar número com vírgula como decimal
                            confiancas = confiancas.replace(',', '.')
                            balance = Decimal(confiancas)
                            user.balance_cs = balance
                            updated = True
                        except:
                            pass
                    
                    if updated:
                        user.save()
                        updated_count += 1
                    
                except Exception as e:
                    error_count += 1
                    errors.append(f'Linha {row_num}: {str(e)}')
                    continue
            
            # Mensagem de resultado
            if updated_count > 0:
                message = f'Importação concluída! {updated_count} usuários atualizados.'
                if not_found_count > 0:
                    message += f' {not_found_count} colaboradores não encontrados.'
                if error_count > 0:
                    message += f' {error_count} erros encontrados.'
                messages.success(request, message)
            else:
                messages.warning(request, f'Nenhum usuário foi atualizado. {not_found_count} colaboradores não encontrados.')
            
            # Mostrar alguns nomes não encontrados
            if not_found_names:
                names_preview = ', '.join(not_found_names[:5])
                if len(not_found_names) > 5:
                    names_preview += f' e mais {len(not_found_names) - 5}...'
                messages.warning(request, f'Colaboradores não encontrados: {names_preview}')
            
            if errors:
                for error in errors[:5]:
                    messages.error(request, error)
            
            # Log da ação
            log_action(
                request.user,
                'USER_IMPORT_COLABORADORES',
                f'Importação de colaboradores: {updated_count} atualizados, {not_found_count} não encontrados, {error_count} erros',
                request
            )
            
        except Exception as e:
            messages.error(request, f'Erro ao processar arquivo: {str(e)}')
    
    return redirect('manage_users')


@login_required
def create_user_view(request):
    """Criar novo usuário"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        email = request.POST.get('email')
        username = request.POST.get('username')
        full_name = request.POST.get('full_name', '').strip()
        name_parts = full_name.split()
        first_name = name_parts[0] if name_parts else ''
        last_name = ' '.join(name_parts[1:]) if len(name_parts) > 1 else ''
        password = request.POST.get('password')
        sector_id = request.POST.get('sector')
        sectors_ids = request.POST.getlist('sectors')
        hierarchy = request.POST.get('hierarchy')
        phone = request.POST.get('phone')
        disc_profile = request.POST.get('disc_profile')
        uniform_size_shirt = request.POST.get('uniform_size_shirt')
        uniform_size_pants = request.POST.get('uniform_size_pants')
        is_active = request.POST.get('is_active') == 'on'

        # Situação do colaborador (ativo/inativo/afastado)
        valid_status = dict(User.STATUS_CHOICES)
        status = request.POST.get('status') or User.STATUS_ATIVO
        if status not in valid_status:
            status = User.STATUS_ATIVO
        inactivation_reason = request.POST.get('inactivation_reason', '').strip()
        leave_reason = request.POST.get('leave_reason', '').strip()
        leave_attachment = request.FILES.get('leave_attachment')
        vacation_start_date = request.POST.get('vacation_start_date', '').strip()
        vacation_end_date = request.POST.get('vacation_end_date', '').strip()

        # Campos de RH
        cpf = normalize_cpf(request.POST.get('cpf', ''))
        pis = request.POST.get('pis', '')
        job_title = request.POST.get('job_title', '')
        birth_date = request.POST.get('birth_date', '')
        admission_date = request.POST.get('admission_date', '')
        has_experience_window = request.POST.get('has_experience_window') == 'on'
        demission_date = request.POST.get('demission_date', '')
        login_code = request.POST.get('login_code', '')
        pdv = request.POST.get('pdv', '')
        neighborhood = request.POST.get('neighborhood', '')
        city = request.POST.get('city', '')
        # CEP (normalizado), rua, número, complemento e UF.
        endereco, endereco_error = _read_address(request.POST)
        cep = endereco.get('cep', '')
        rg = request.POST.get('rg', '').strip()
        contract_type = request.POST.get('contract_type', '').strip()
        branch_cnpj = request.POST.get('branch_cnpj', '').strip()
        empresa_contratacao = empresa_digitada(request.POST.get('empresa_contratacao'))
        salary = _parse_salary(request.POST.get('salary'))
        pix_key, pix_error = _parse_pix(request.POST.get('pix_key'))

        context = {
            'sectors': Sector.objects.all(),
            'hierarchy_choices': request.user.assignable_hierarchy_choices(),
            'user': request.user,
            'pdv_opcoes': _pdv_choices(pdv), 'pdv_atual': pdv,
            'job_title_choices': _job_title_choices(),
            'state_choices': User.STATE_CHOICES,
            **contexto_empresas_contratacao(),
        }

        if pix_error:
            messages.error(request, pix_error)
            return render(request, 'admin/create_user.html', context)

        if endereco_error:
            messages.error(request, endereco_error)
            return render(request, 'admin/create_user.html', context)

        # CEP e RG são obrigatórios no cadastro.
        if not cep:
            messages.error(request, 'Informe o CEP.')
            return render(request, 'admin/create_user.html', context)
        if not rg:
            messages.error(request, 'Informe o RG.')
            return render(request, 'admin/create_user.html', context)

        # Segurança: não permitir criar usuário com hierarquia acima da própria
        if not request.user.can_assign_hierarchy(hierarchy):
            messages.error(request, 'Você não pode criar um usuário com hierarquia superior à sua.')
            return render(request, 'admin/create_user.html', context)

        if (status == User.STATUS_FERIAS and vacation_start_date and vacation_end_date
                and vacation_end_date < vacation_start_date):
            messages.error(request, 'O fim das férias não pode ser anterior ao início.')
            return render(request, 'admin/create_user.html', context)

        try:
            # Verificar se email já existe
            if User.objects.filter(email=email).exists():
                messages.error(request, 'Email já existe.')
                return render(request, 'admin/create_user.html', context)
            
            # Verificar se username já existe
            if User.objects.filter(username=username).exists():
                messages.error(request, 'Nome de usuário já existe.')
                return render(request, 'admin/create_user.html', context)
            
            sector = get_object_or_404(Sector, id=sector_id) if sector_id else None
            
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                sector=sector,
                hierarchy=hierarchy,
                phone=phone,
                disc_profile=disc_profile,
                uniform_size_shirt=uniform_size_shirt,
                uniform_size_pants=uniform_size_pants,
                is_active=is_active,
                status=status,
                inactivation_reason=inactivation_reason if status == User.STATUS_INATIVO else '',
                leave_reason=leave_reason if status == User.STATUS_AFASTADO else '',
                vacation_start_date=(vacation_start_date or None) if status == User.STATUS_FERIAS else None,
                vacation_end_date=(vacation_end_date or None) if status == User.STATUS_FERIAS else None,
                cpf=cpf,
                pis=pis,
                job_title=job_title,
                birth_date=birth_date if birth_date else None,
                admission_date=admission_date if admission_date else None,
                has_experience_window=has_experience_window,
                demission_date=demission_date if demission_date else None,
                login_code=login_code,
                pdv=pdv,
                neighborhood=neighborhood,
                city=city,
                rg=rg,
                contract_type=contract_type,
                branch_cnpj=branch_cnpj,
                empresa_contratacao=empresa_contratacao,
                salary=salary,
                pix_key=pix_key,
                **endereco,
            )
            
            # Pessoa nova entra "Sem meta" no Quadro de HC (18/12/2026); quem gerencia o quadro libera depois.
            from quadro_hc.servicos import entrar_sem_meta
            entrar_sem_meta(user, request.user)

            # Anexo de afastamento (somente quando a situação é "Afastado")
            if status == User.STATUS_AFASTADO and leave_attachment:
                user.leave_attachment = leave_attachment
                user.save()

            # Atualizar setores múltiplos
            sectors = Sector.objects.filter(id__in=sectors_ids) if sectors_ids else Sector.objects.none()
            user.sectors.set(sectors)

            # Se não tem setor principal definido, definir o primeiro da lista
            if not user.sector and sectors.exists():
                user.sector = sectors.first()
                user.save()

            log_action(
                request.user,
                'USER_CREATE',
                f'Usuário criado: {user.full_name} ({user.email})',
                request
            )
            
            messages.success(request, f'Usuário {user.full_name} criado com sucesso!')
            return redirect('manage_users')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar usuário: {str(e)}')
    
    context = {
        'sectors': Sector.objects.all(),
        'hierarchy_choices': request.user.assignable_hierarchy_choices(),
        'user': request.user,
        'pdv_opcoes': _pdv_choices(), 'pdv_atual': '',
        'job_title_choices': _job_title_choices(),
        'state_choices': User.STATE_CHOICES,
        **contexto_empresas_contratacao(),
    }
    return render(request, 'admin/create_user.html', context)


def _ip_do_pedido(request):
    """IP de quem fez a alteração, respeitando o proxy da frente."""
    encaminhado = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if encaminhado:
        return encaminhado.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR') or None


@login_required
@require_POST
def edit_user_group_view(request, user_id):
    """Põe ou tira a pessoa de um grupo pela tela de edição. Mesma regra de quem pode editar o cadastro."""
    from communications.models import CommunicationGroup, MembroPeloCargo
    from .models import UserChangeLog

    alvo = get_object_or_404(User, id=user_id)
    if not (request.user.can_edit_users() and request.user.pode_editar_usuario(alvo)):
        return JsonResponse({'ok': False, 'erro': 'Você não pode alterar esta pessoa.'}, status=403)
    grupo = CommunicationGroup.objects.filter(id=request.POST.get('grupo') or 0).first()
    acao = request.POST.get('acao')
    if not grupo or acao not in ('adicionar', 'remover'):
        return JsonResponse({'ok': False, 'erro': 'Grupo ou ação inválidos.'}, status=400)
    if acao == 'adicionar':
        grupo.members.add(alvo)
        # Posto à mão é decisão do gestor: não sai sozinho se o cargo mudar.
        MembroPeloCargo.objects.filter(grupo=grupo, user=alvo).delete()
    else:
        # O registro "pelo cargo" fica: é ele que impede o cargo de pôr a pessoa de volta no próximo save.
        grupo.members.remove(alvo)
    UserChangeLog.objects.create(
        target=alvo, changed_by=request.user, field='grupos', field_label='Grupos',
        old_value=grupo.name if acao == 'remover' else '—', new_value=grupo.name if acao == 'adicionar' else '—',
        ip=request.META.get('REMOTE_ADDR'))
    log_action(request.user, 'USER_UPDATE', f'{alvo.full_name}: {acao} do grupo {grupo.name}', request)
    return JsonResponse({'ok': True})


@login_required
def edit_user_view(request, user_id):
    """Editar usuário existente. SUPERADMIN e ADMINISTRAÇÃO."""
    if not request.user.can_edit_users():
        messages.error(request, 'Somente o SUPERADMIN e a ADMINISTRAÇÃO alteram o cadastro '
                                'de um funcionário. Peça a alteração a quem administra o portal.')
        return redirect('manage_users')

    user_to_edit = get_object_or_404(User.objects.prefetch_related('sectors'), id=user_id)

    # Abrir a tela não é poder mexer em qualquer um: quem está acima na
    # hierarquia fica fora do alcance. Sem isso a ADMINISTRAÇÃO poderia
    # rebaixar um SUPERADMIN e assumir o portal.
    if not request.user.pode_editar_usuario(user_to_edit):
        messages.error(request, f'{user_to_edit.get_full_name() or user_to_edit.email} tem '
                                f'hierarquia acima da sua — só o SUPERADMIN altera esse cadastro.')
        return redirect('manage_users')

    if request.method == 'POST':
        # Fotografia antes de qualquer alteração: é ela que diz o que mudou.
        from .auditoria import fotografar, registrar
        estado_anterior = fotografar(user_to_edit)
        email = request.POST.get('email', '')
        username = request.POST.get('username', '')
        full_name = request.POST.get('full_name', '').strip()
        # Separar nome completo: primeira palavra = first_name, restante = last_name
        name_parts = full_name.split()
        first_name = name_parts[0] if name_parts else ''
        last_name = ' '.join(name_parts[1:]) if len(name_parts) > 1 else ''
        sector_id = request.POST.get('sector')
        sectors_ids = request.POST.getlist('sectors')  # Múltiplos setores
        hierarchy = request.POST.get('hierarchy')
        # `.get(campo)` devolve None quando o campo não vem no POST, e estes
        # campos são NOT NULL no banco: sem o default '' um envio parcial
        # estourava com erro cru de banco na cara do usuário.
        phone = request.POST.get('phone', '')
        disc_profile = request.POST.get('disc_profile', '')
        uniform_size_shirt = request.POST.get('uniform_size_shirt', '')
        uniform_size_pants = request.POST.get('uniform_size_pants', '')

        # Situação do colaborador (ativo/inativo/afastado)
        valid_status = dict(User.STATUS_CHOICES)
        status = request.POST.get('status') or User.STATUS_ATIVO
        if status not in valid_status:
            status = User.STATUS_ATIVO
        # O login segue a situação (10/11/2026): o campo "Conta (Login)" saiu da tela.
        # Inativo não entra; ativo, afastado e de férias entram.
        is_active = status != User.STATUS_INATIVO
        inactivation_reason = request.POST.get('inactivation_reason', '').strip()
        leave_reason = request.POST.get('leave_reason', '').strip()
        leave_return_date = request.POST.get('leave_return_date', '').strip()
        leave_attachment = request.FILES.get('leave_attachment')
        remove_leave_attachment = request.POST.get('remove_leave_attachment') == 'on'
        vacation_start_date = request.POST.get('vacation_start_date', '').strip()
        vacation_end_date = request.POST.get('vacation_end_date', '').strip()

        # Novos campos de RH
        cpf = normalize_cpf(request.POST.get('cpf', ''))
        pis = request.POST.get('pis', '')
        job_title = request.POST.get('job_title', '')
        birth_date = request.POST.get('birth_date', '')
        admission_date = request.POST.get('admission_date', '')
        has_experience_window = request.POST.get('has_experience_window') == 'on'
        demission_date = request.POST.get('demission_date', '')
        login_code = request.POST.get('login_code', '')
        pdv = request.POST.get('pdv', '')
        neighborhood = request.POST.get('neighborhood', '')
        city = request.POST.get('city', '')
        
        # XML do GEFAC (opcional): recusado volta para a tela antes de gravar qualquer campo.
        xml_gefac, xml_erro = _ler_xml_gefac(request)
        if xml_erro:
            messages.error(request, f'XML do GEFAC: {xml_erro} Nada foi salvo; corrija o arquivo ou deixe o campo vazio.')
            return redirect('edit_user', user_id=user_to_edit.id)

        try:
            # Verificar se email já existe (exceto para o próprio usuário)
            if User.objects.filter(email=email).exclude(id=user_id).exists():
                messages.error(request, 'Email já existe.')
            else:
                # Segurança: não permitir gerenciar usuário de hierarquia superior
                # à própria, nem atribuir (a si mesmo ou a outro) uma hierarquia
                # acima da sua — evita autopromoção e escalonamento.
                if not request.user.can_manage_hierarchy_of(user_to_edit):
                    messages.error(request, 'Você não pode editar um usuário de hierarquia superior à sua.')
                    return redirect('edit_user', user_id=user_to_edit.id)

                if not request.user.can_assign_hierarchy(hierarchy):
                    messages.error(request, 'Você não pode definir uma hierarquia maior que a sua.')
                    return redirect('edit_user', user_id=user_to_edit.id)

                sector = get_object_or_404(Sector, id=sector_id) if sector_id else None
                
                user_to_edit.email = email
                user_to_edit.username = username
                user_to_edit.first_name = first_name
                user_to_edit.last_name = last_name
                user_to_edit.sector = sector
                user_to_edit.hierarchy = hierarchy
                user_to_edit.phone = phone
                user_to_edit.disc_profile = disc_profile
                user_to_edit.uniform_size_shirt = uniform_size_shirt
                user_to_edit.uniform_size_pants = uniform_size_pants
                user_to_edit.is_active = is_active

                # Salvar situação do colaborador, mantendo os motivos coerentes
                user_to_edit.status = status
                user_to_edit.inactivation_reason = inactivation_reason if status == User.STATUS_INATIVO else ''
                user_to_edit.leave_reason = leave_reason if status == User.STATUS_AFASTADO else ''
                if status == User.STATUS_AFASTADO:
                    user_to_edit.leave_return_date = leave_return_date or None
                    if leave_attachment:
                        user_to_edit.leave_attachment = leave_attachment
                    elif remove_leave_attachment:
                        user_to_edit.leave_attachment = None
                else:
                    # Ao sair do afastamento, descarta o retorno e o anexo vinculado
                    user_to_edit.leave_return_date = None
                    user_to_edit.leave_attachment = None

                if status == User.STATUS_FERIAS:
                    if vacation_start_date and vacation_end_date and vacation_end_date < vacation_start_date:
                        messages.error(request, 'O fim das férias não pode ser anterior ao início.')
                        return redirect('edit_user', user_id=user_to_edit.id)
                    user_to_edit.vacation_start_date = vacation_start_date or None
                    user_to_edit.vacation_end_date = vacation_end_date or None
                else:
                    # Ao sair das férias, limpa o período para não sobrar data solta
                    user_to_edit.vacation_start_date = None
                    user_to_edit.vacation_end_date = None

                # Salvar novos campos de RH
                user_to_edit.cpf = cpf
                user_to_edit.pis = pis
                user_to_edit.job_title = job_title
                user_to_edit.birth_date = birth_date if birth_date else None
                user_to_edit.admission_date = admission_date if admission_date else None
                user_to_edit.has_experience_window = has_experience_window
                user_to_edit.demission_date = demission_date if demission_date else None
                user_to_edit.login_code = login_code
                user_to_edit.pdv = pdv
                user_to_edit.neighborhood = neighborhood
                user_to_edit.city = city
                user_to_edit.contract_type = request.POST.get('contract_type', '').strip()
                user_to_edit.branch_cnpj = request.POST.get('branch_cnpj', '').strip()
                # Campo que não veio no POST (envio parcial) fica como está.
                if 'empresa_contratacao' in request.POST:
                    user_to_edit.empresa_contratacao = empresa_digitada(request.POST.get('empresa_contratacao'))
                user_to_edit.salary = _parse_salary(request.POST.get('salary'))

                pix_key, pix_error = _parse_pix(request.POST.get('pix_key'))
                if pix_error:
                    # Devolve para a tela em vez de salvar em branco: apagar a
                    # chave que já estava lá por causa de um erro de digitação
                    # é pior do que não salvar nada.
                    messages.error(request, pix_error)
                    return redirect('edit_user', user_id=user_to_edit.id)
                user_to_edit.pix_key = pix_key

                # Endereço: CEP inválido volta para a tela sem salvar nada, como
                # a chave PIX; campo que não veio no POST fica como está.
                endereco, endereco_error = _read_address(request.POST)
                if endereco_error:
                    messages.error(request, endereco_error)
                    return redirect('edit_user', user_id=user_to_edit.id)
                for campo, valor in endereco.items():
                    setattr(user_to_edit, campo, valor)

                # Resto da ficha (documentos, filiação, dados pessoais,
                # integrações, preferências) e as listas de contatos e
                # dependentes. Erro volta para a tela sem gravar nada.
                ficha, ficha_error = _read_ficha_extra(request.POST, user_to_edit)
                contatos, dependentes, listas_error = _read_contatos_e_dependentes(request.POST)
                if ficha_error or listas_error:
                    messages.error(request, ficha_error or listas_error)
                    return redirect('edit_user', user_id=user_to_edit.id)
                for campo, valor in ficha.items():
                    setattr(user_to_edit, campo, valor)

                user_to_edit.save()
                linhas_listas = _salvar_contatos_e_dependentes(
                    user_to_edit, contatos, dependentes, request.user, _ip_do_pedido(request))

                # Atualizar setores múltiplos
                sectors = Sector.objects.filter(id__in=sectors_ids) if sectors_ids else Sector.objects.none()
                user_to_edit.sectors.set(sectors)
                
                # Se não tem setor principal definido, definir o primeiro da lista
                if not user_to_edit.sector and sectors.exists():
                    user_to_edit.sector = sectors.first()
                    user_to_edit.save()

                # Liberação individual de acessos (grant-only): só o SUPERADMIN.
                # A ADMINISTRAÇÃO também edita cadastro, mas não pode dar
                # acesso — senão alguém da ADMINISTRAÇÃO liberaria para si, ou
                # para um colega, a administração inteira do portal.
                if _pode_liberar_acessos(request.user):
                    from .module_access import set_user_modules, MODULE_KEYS
                    marcados = [k for k in request.POST.getlist('modulos') if k in MODULE_KEYS]
                    set_user_modules(user_to_edit, marcados, granted_by=request.user)

                user_to_edit.refresh_from_db()
                alteracoes = registrar(user_to_edit, estado_anterior, request.user,
                                       ip=_ip_do_pedido(request)) + linhas_listas

                log_action(
                    request.user,
                    'USER_UPDATE',
                    f'Usuário editado: {user_to_edit.full_name} ({user_to_edit.email})'
                    + (f' — {alteracoes} campo(s) alterado(s)' if alteracoes else ' — sem alterações'),
                    request
                )

                xml_guardado = _guardar_xml_gefac(request, user_to_edit, xml_gefac, 'EDICAO') if xml_gefac else False
                if alteracoes:
                    messages.success(
                        request,
                        f'Usuário {user_to_edit.full_name} atualizado — '
                        f'{alteracoes} campo(s) alterado(s), registrados no histórico.')
                elif not xml_guardado:
                    messages.info(request, 'Nenhum campo foi alterado.')
                if xml_gefac and not xml_guardado:
                    return redirect('edit_user', user_id=user_to_edit.id)
                return redirect('manage_users')
                
        except Exception as e:
            messages.error(request, f'Erro ao atualizar usuário: {str(e)}')
    
    from .models import UserChangeLog
    historico = (UserChangeLog.objects
                 .filter(target=user_to_edit)
                 .select_related('changed_by')
                 .order_by('-created_at', 'field_label')[:200])

    from .module_access import catalogo_por_grupo, rotulos_de
    from .models import UserModuleAccess
    liberados = set(UserModuleAccess.objects
                    .filter(user=user_to_edit).values_list('module_key', flat=True))
    from communications.models import CommunicationGroup, MembroPeloCargo
    pelo_cargo = set(MembroPeloCargo.objects.filter(user=user_to_edit).values_list('grupo_id', flat=True))
    grupos_da_pessoa = list(user_to_edit.communication_groups.order_by('name'))
    for grupo in grupos_da_pessoa:
        grupo.pelo_cargo = grupo.id in pelo_cargo
    context = {
        'grupos_da_pessoa': grupos_da_pessoa,
        'grupos_para_adicionar': CommunicationGroup.objects.filter(is_active=True).exclude(
            id__in=[g.id for g in grupos_da_pessoa]).order_by('name'),
        'user_to_edit': user_to_edit,
        'sectors': Sector.objects.all(),
        'hierarchy_choices': request.user.assignable_hierarchy_choices(),
        'user': request.user,
        'pdv_opcoes': _pdv_choices(user_to_edit.pdv), 'pdv_atual': user_to_edit.pdv,
        'job_title_choices': _job_title_choices(user_to_edit.job_title),
        'state_choices': User.STATE_CHOICES,
        'historico_alteracoes': historico,
        'total_alteracoes': UserChangeLog.objects.filter(target=user_to_edit).count(),
        'catalogo_acessos': catalogo_por_grupo(),
        'modulos_liberados': liberados,
        'liberacoes_atuais': rotulos_de(liberados),
        'pode_liberar_acessos': _pode_liberar_acessos(request.user),
        'emergency_rows': _emergency_rows(request, user_to_edit),
        'dependent_rows': _dependent_rows(request, user_to_edit),
        **contexto_empresas_contratacao(),
        **_contexto_xml_gefac(user_to_edit),
        **(_contexto_documentos(request, user_to_edit) if request.user.can_manage_users() else {}),
    }
    return render(request, 'admin/edit_user.html', context)


# ── XML do GEFAC no cadastro (12/11/2026) ───────────────────────────────────
# O RH manda o XML do pedido do perfil GEFAC já no pré-cadastro ou depois, na edição; ele aparece na
# Etapa 1 do Acess para baixar. Sem ficha no Acess ainda, fica guardado até a ficha nascer.
def _ler_xml_gefac(request):
    """(('conteúdo', 'nome') ou None, mensagem de erro ou ''). Campo vazio é pular a etapa."""
    arquivo = request.FILES.get('xml_gefac')
    if not arquivo:
        return None, ''
    from acess.servicos import RegraAcess, ler_xml_enviado
    try:
        return ler_xml_enviado(arquivo), ''
    except RegraAcess as exc:
        return None, str(exc)


def _guardar_xml_gefac(request, alvo, xml_gefac, origem):
    """Grava o XML já conferido. Falha aqui não desfaz o cadastro: avisa e devolve False."""
    from acess.servicos import RegraAcess, guardar_xml_do_cadastro
    conteudo, nome = xml_gefac
    try:
        c, _anexo = guardar_xml_do_cadastro(alvo, conteudo, nome, usuario=request.user, request=request, origem=origem)
    except RegraAcess as exc:
        messages.error(request, f'XML do GEFAC não anexado: {exc}')
        return False
    except Exception:  # noqa: BLE001 — armazenamento fora do ar: o cadastro já está salvo
        import logging
        logging.getLogger(__name__).exception('XML do GEFAC do usuário %s não foi guardado', alvo.pk)
        messages.error(request, 'O cadastro foi salvo, mas o XML do GEFAC não pôde ser guardado agora. '
                                'Tente de novo pela edição do usuário.')
        return False
    log_action(request.user, 'USER_UPDATE', f'XML do GEFAC de {alvo.full_name} enviado ({nome})', request)
    if c is not None:
        etapa = c.etapa_calculada
        onde = ('já aparece na Etapa 1 (Criação do GEFAC) para baixar' if etapa == 1
                else (f'a ficha está na Etapa {etapa}' if etapa else 'a ficha já está fora da esteira'))
        messages.success(request, f'XML do GEFAC ({nome}) anexado na ficha do Acess de {c.nome}: {onde}.')
    else:
        messages.success(request, f'XML do GEFAC ({nome}) guardado. Ele entra na Etapa 1 do Acess '
                                  f'{_quando_entra_xml(alvo)}.')
    return True


def _quando_entra_xml(alvo):
    """O que falta para o XML guardado ir para a Etapa 1 (pré-cadastro aprovado ou usuário reativado)."""
    from acess.servicos import motivo_espera_xml
    motivo = motivo_espera_xml(alvo)
    if motivo == 'INATIVO':
        return 'quando o usuário for reativado'
    if motivo == 'PRE_CADASTRO':
        return 'quando o pré-cadastro for aprovado'
    return 'quando a ficha do Acess for criada'



def _contexto_xml_gefac(alvo):
    try:
        from acess.servicos import xml_gefac_do_usuario
        ficha, ultimo, pendentes = xml_gefac_do_usuario(alvo)
    except Exception:  # noqa: BLE001 — a tela do usuário não depende do Acess
        return {}
    return {'xml_gefac_ficha': ficha, 'xml_gefac_ultimo': ultimo, 'xml_gefac_pendentes': pendentes,
            'xml_gefac_quando': _quando_entra_xml(alvo) if pendentes else ''}


def _pode_liberar_acessos(user):
    """Quem dá e tira liberação individual de acesso: só o SUPERADMIN."""
    return bool(user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN')


# ==========================================================================
# Pré-cadastro de colaboradores e documentos
# ==========================================================================

# Tipos de arquivo aceitos para documentos e limite de tamanho (público/admin)
# .heic/.heif entram porque é o formato padrão da câmera do iPhone: sem eles o
# colaborador tirava a foto do documento e o portal recusava sem explicar o
# porquê.
DOCUMENT_ALLOWED_EXTENSIONS = ['.pdf', '.jpg', '.jpeg', '.png', '.webp',
                               '.heic', '.heif', '.doc', '.docx']
DOCUMENT_MAX_SIZE = 20 * 1024 * 1024  # 20MB por documento
# Vídeo só na aba Documentos do cadastro (gestor), não no pré-cadastro (18/12/2026). 100 MB = o mesmo
# teto do vídeo nos comunicados, que já passa pelo servidor.
DOCUMENT_VIDEO_EXTENSIONS = ['.mp4', '.mov', '.m4v', '.webm', '.3gp', '.avi', '.mkv']
DOCUMENT_VIDEO_MAX_SIZE = 100 * 1024 * 1024


def _document_is_valid(uploaded_file, video=False):
    """Valida extensão e tamanho de um documento enviado. Retorna (ok, erro).

    ``video``: aceita também vídeo (até 100 MB) — só no envio pelo cadastro do colaborador.
    """
    import os
    ext = os.path.splitext(uploaded_file.name)[1].lower()
    if video and ext in DOCUMENT_VIDEO_EXTENSIONS:
        if uploaded_file.size > DOCUMENT_VIDEO_MAX_SIZE:
            return False, f'O vídeo "{uploaded_file.name}" excede o limite de 100MB.'
        if not uploaded_file.size:
            return False, f'O arquivo "{uploaded_file.name}" chegou vazio.'
        return True, ''
    if uploaded_file.size > DOCUMENT_MAX_SIZE:
        return False, f'O arquivo "{uploaded_file.name}" excede o limite de 20MB.'
    if ext not in DOCUMENT_ALLOWED_EXTENSIONS:
        if video:
            return False, f'O arquivo "{uploaded_file.name}" tem um formato não permitido (use PDF, imagem, Word ou vídeo).'
        return False, f'O arquivo "{uploaded_file.name}" tem um formato não permitido (use PDF, imagem ou Word).'
    return True, ''


# Só estes formatos podem virar foto de perfil. Um PDF continua sendo um
# documento válido — ele só não substitui a foto.
PROFILE_PHOTO_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')


def _aplicar_como_foto_de_perfil(target_user, uploaded_file):
    """Copia o arquivo enviado para a foto de perfil do colaborador.

    Uma cópia, não o mesmo arquivo: documento e foto de perfil vivem em pastas
    diferentes no storage, e apagar um não pode deixar o outro sem imagem.

    Falha aqui nunca derruba o envio do documento — o documento é o que a
    pessoa precisava entregar; a foto é a conveniência.
    """
    import os

    from django.core.files.base import ContentFile

    nome = getattr(uploaded_file, 'name', '') or ''
    extensao = os.path.splitext(nome)[1].lower()
    if extensao not in PROFILE_PHOTO_EXTENSIONS:
        return False

    try:
        uploaded_file.seek(0)
        conteudo = uploaded_file.read()
        uploaded_file.seek(0)
        if not conteudo:
            return False
        target_user.profile_picture.save(
            f'perfil_{target_user.pk}{extensao}', ContentFile(conteudo), save=True)
        return True
    except Exception:
        return False


def _store_user_document(target_user, uploaded_file, document_type=None, document_name='', uploaded_by=None,
                         origem=UserDocument.ORIGEM_POSTERIOR):
    """Cria um UserDocument a partir de um arquivo enviado.

    Quando o tipo do documento está marcado como "usar como foto de perfil",
    a imagem também vira a foto do colaborador.
    """
    documento = UserDocument.objects.create(
        user=target_user,
        document_type=document_type,
        document_name=document_name or (document_type.name if document_type else ''),
        file=uploaded_file,
        original_filename=uploaded_file.name,
        file_size=uploaded_file.size,
        content_type=getattr(uploaded_file, 'content_type', '') or '',
        uploaded_by=uploaded_by,
        origem=origem,
    )

    if document_type is not None and getattr(document_type, 'use_as_profile_photo', False):
        _aplicar_como_foto_de_perfil(target_user, uploaded_file)

    return documento


ICONES_CATEGORIA_DOCUMENTO = {
    CATEGORIA_DOC_PESSOAL: ('fa-id-card', 'text-blue-600'),
    CATEGORIA_DOC_ADMISSIONAL: ('fa-file-signature', 'text-emerald-600'),
    CATEGORIA_DOC_ATESTADO: ('fa-notes-medical', 'text-red-600'),
    CATEGORIA_DOC_DECLARACAO: ('fa-file-lines', 'text-violet-600'),
    CATEGORIA_DOC_OUTROS: ('fa-folder', 'text-gray-500'),
}
ICONE_CATEGORIA_CRIADA = ('fa-folder-open', 'text-amber-600')


def _documentos_visiveis(quem_ve, target):
    """(documentos que esta pessoa pode ver, quantos ficaram de fora pela permissão da categoria)."""
    from .documentos_acesso import pode_ver_categoria
    documentos = list(target.documents.all().select_related('document_type', 'uploaded_by'))
    visiveis = [d for d in documentos if pode_ver_categoria(quem_ve, d.categoria_efetiva)]
    return visiveis, len(documentos) - len(visiveis)


def _contexto_documentos(request, target):
    """A seção "Documentos" (perfil e edição): uma parte por categoria que a pessoa pode ver."""
    from .documentos_acesso import categorias_visiveis
    documents, documentos_restritos = _documentos_visiveis(request.user, target)
    visiveis = categorias_visiveis(request.user)
    inativas = set(CategoriaDocumento.objects.filter(ativa=False).values_list('chave', flat=True))
    grupos = []
    for categoria, rotulo in visiveis:
        icone, cor = ICONES_CATEGORIA_DOCUMENTO.get(categoria, ICONE_CATEGORIA_CRIADA)
        lista = [d for d in documents if d.categoria_efetiva == categoria]
        if categoria in inativas and not lista:
            continue        # desativada e sem documento desta pessoa: nem aparece
        grupos.append({'categoria': categoria, 'rotulo': rotulo, 'icone': icone, 'cor': cor, 'lista': lista,
                       'inativa': categoria in inativas})
    return {
        'documents': documents, 'grupos_documentos': grupos, 'documentos_restritos': documentos_restritos,
        'categorias_documento': categorias_documento(),
        'categorias_para_escolher': [c for c in visiveis if c[0] not in inativas],
        # Reclassificar: a desativada só aparece no documento que já está nela.
        'categorias_reclassificar': visiveis, 'categorias_inativas': inativas,
        'acessos_nova_categoria': _acessos_que_pode_dar(request.user),
        'categorias_editaveis': _categorias_editaveis(request.user),
        'e_superadmin_docs': _e_superadmin(request.user),
        'required_documents': RequiredDocument.objects.filter(is_active=True),
        'pode_configurar_documentos': request.user.is_superuser or request.user.hierarchy == 'SUPERADMIN',
    }


def _voltar_documentos(request, target_id):
    """Depois de mexer num documento, volta para a tela de onde veio (perfil ou edição)."""
    destino = request.POST.get('voltar', '')
    if destino.startswith(f'/users/manage/users/{target_id}/'):
        return redirect(destino + ('#documentos' if '#' not in destino else ''))
    return redirect('view_user_profile', user_id=target_id)


def _cnpj_filial(valor):
    """CNPJ Filial digitado → (texto para gravar, ok). 14 números saem no formato 00.000.000/0000-00."""
    texto = (valor or '').strip()
    digitos = ''.join(c for c in texto if c.isdigit())
    if not digitos:
        return '', True
    if len(digitos) != 14:
        return texto[:20], False
    return f'{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}', True


def _cnpjs_filial_em_uso():
    """Os CNPJs de filial já usados nos cadastros (formatados, sem repetir), para sugerir na tela."""
    vistos = {}
    for valor in User.objects.exclude(branch_cnpj='').values_list('branch_cnpj', flat=True):
        formatado, ok = _cnpj_filial(valor)
        if ok and formatado:
            vistos[formatado] = vistos.get(formatado, 0) + 1
    return sorted(vistos.items(), key=lambda x: -x[1])[:50]


@login_required
def pre_register_user_view(request):
    """Cria um pré-cadastro (dados básicos) e gera um link para o colaborador concluir."""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')

    # Mini relatório dos pré-cadastros + listas mostradas na página.
    pre_reg_pending = list(
        User.objects.filter(pre_registration_status=User.PRE_REG_PENDING)
        .select_related('sector')
        .order_by('-pre_registration_created_at')
    )
    # Concluídos aguardando análise: o gestor aprova ou reprova a partir daqui.
    pre_reg_completed = list(
        User.objects.filter(pre_registration_status=User.PRE_REG_COMPLETED)
        .select_related('sector')
        .prefetch_related('documents')
        .order_by('-pre_registration_completed_at')
    )
    pre_reg_rejected = list(
        User.objects.filter(pre_registration_status=User.PRE_REG_REJECTED)
        .select_related('sector', 'pre_registration_reviewed_by')
        .prefetch_related('pre_registration_extra_documents')
        .order_by('-pre_registration_reviewed_at')
    )
    pre_reg_stats = {
        'pending': len(pre_reg_pending),
        'completed': len(pre_reg_completed),
        'rejected': len(pre_reg_rejected),
        'approved': User.objects.filter(pre_registration_status=User.PRE_REG_APPROVED).count(),
    }
    pre_reg_stats['total'] = (
        pre_reg_stats['pending'] + pre_reg_stats['completed']
        + pre_reg_stats['rejected'] + pre_reg_stats['approved']
    )
    pre_reg_lists = {
        'pre_reg_pending': pre_reg_pending,
        'pre_reg_completed': pre_reg_completed,
        'pre_reg_rejected': pre_reg_rejected,
        'pre_reg_stats': pre_reg_stats,
        'required_documents': RequiredDocument.objects.filter(is_active=True),
        'cnpjs_filial': _cnpjs_filial_em_uso(),
        **contexto_empresas_contratacao(),
    }

    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        sector_id = request.POST.get('sector')
        hierarchy = request.POST.get('hierarchy') or 'PADRAO'
        job_title = request.POST.get('job_title', '').strip()
        phone = request.POST.get('phone', '').strip()
        admission_date = request.POST.get('admission_date', '').strip()
        salary = _parse_salary(request.POST.get('salary'))
        branch_cnpj, branch_cnpj_ok = _cnpj_filial(request.POST.get('branch_cnpj'))
        empresa_contratacao = empresa_digitada(request.POST.get('empresa_contratacao'))

        context = {
            'sectors': Sector.objects.all(),
            'hierarchy_choices': request.user.assignable_hierarchy_choices(),
            'user': request.user,
            'form_data': request.POST,
            **pre_reg_lists,
        }

        if not full_name:
            messages.error(request, 'Informe o nome completo do colaborador.')
            return render(request, 'admin/pre_register_user.html', context)
        if not email:
            messages.error(request, 'Informe o e-mail do colaborador.')
            return render(request, 'admin/pre_register_user.html', context)
        if User.objects.filter(email=email).exists():
            messages.error(request, 'Já existe um usuário com este e-mail.')
            return render(request, 'admin/pre_register_user.html', context)
        if not branch_cnpj_ok:
            messages.error(request, 'O CNPJ Filial precisa ter 14 números (ou fique vazio).')
            return render(request, 'admin/pre_register_user.html', context)

        # Segurança: não permitir hierarquia acima da do próprio usuário
        if User.hierarchy_rank(hierarchy) == -1:
            hierarchy = 'PADRAO'
        if not request.user.can_assign_hierarchy(hierarchy):
            messages.error(request, 'Você não pode definir uma hierarquia maior que a sua.')
            return render(request, 'admin/pre_register_user.html', context)

        # XML do GEFAC (opcional): conferido antes de criar, para não sobrar pré-cadastro com XML recusado.
        xml_gefac, xml_erro = _ler_xml_gefac(request)
        if xml_erro:
            messages.error(request, f'XML do GEFAC: {xml_erro} O pré-cadastro não foi criado; '
                                    'corrija o arquivo ou deixe o campo vazio para mandar depois.')
            return render(request, 'admin/pre_register_user.html', context)

        name_parts = full_name.split()
        first_name = name_parts[0] if name_parts else ''
        last_name = ' '.join(name_parts[1:]) if len(name_parts) > 1 else ''

        from django.utils.crypto import get_random_string
        # Username único a partir do e-mail
        base_username = (email.split('@')[0] or 'colaborador')[:120]
        username = base_username
        suffix = 1
        while User.objects.filter(username=username).exists():
            suffix += 1
            username = f"{base_username}{suffix}"

        # Token único para o link de conclusão
        token = get_random_string(48)
        while User.objects.filter(pre_registration_token=token).exists():
            token = get_random_string(48)

        sector = get_object_or_404(Sector, id=sector_id) if sector_id else None

        try:
            new_user = User(
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
                sector=sector,
                hierarchy=hierarchy,
                job_title=job_title,
                phone=phone,
                admission_date=admission_date if admission_date else None,
                salary=salary,
                branch_cnpj=branch_cnpj,
                empresa_contratacao=empresa_contratacao,
                is_active=False,  # inativo até o colaborador concluir o pré-cadastro
                pre_registration_status=User.PRE_REG_PENDING,
                pre_registration_token=token,
                pre_registration_created_at=timezone.now(),
            )
            new_user.set_unusable_password()
            new_user.save()
            if sector:
                new_user.sectors.set([sector])
            # Pessoa nova entra "Sem meta" no Quadro de HC (18/12/2026).
            from quadro_hc.servicos import entrar_sem_meta
            entrar_sem_meta(new_user, request.user)

            log_action(
                request.user,
                'USER_CREATE',
                f'Pré-cadastro criado: {new_user.full_name} ({new_user.email})',
                request
            )
            messages.success(
                request,
                f'Pré-cadastro de {new_user.full_name} criado! Envie o link abaixo para o colaborador.'
            )
            if xml_gefac:
                _guardar_xml_gefac(request, new_user, xml_gefac, 'PRE_CADASTRO')
            return redirect('pre_register_link', user_id=new_user.id)
        except Exception as e:
            messages.error(request, f'Erro ao criar pré-cadastro: {str(e)}')
            return render(request, 'admin/pre_register_user.html', context)

    context = {
        'sectors': Sector.objects.all(),
        'hierarchy_choices': request.user.assignable_hierarchy_choices(),
        'user': request.user,
        **pre_reg_lists,
    }
    return render(request, 'admin/pre_register_user.html', context)


@login_required
def pre_register_link_view(request, user_id):
    """Exibe o link de pré-cadastro de um colaborador pendente (para copiar/enviar)."""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')

    from django.urls import reverse
    target = get_object_or_404(User, id=user_id)
    if not target.pre_registration_token or target.pre_registration_status != User.PRE_REG_PENDING:
        messages.info(request, 'Este colaborador não possui um pré-cadastro pendente.')
        return redirect('view_user_profile', user_id=target.id)

    link = request.build_absolute_uri(
        reverse('complete_pre_registration', kwargs={'token': target.pre_registration_token})
    )
    context = {
        'user': request.user,
        'target': target,
        'link': link,
    }
    return render(request, 'admin/pre_register_link.html', context)


def _read_pre_registration_personal_data(request):
    """Lê e valida os dados pessoais do formulário de pré-cadastro/ajuste.

    Retorna (valores, erros). Os campos obrigatórios seguem a ficha cadastral:
    RG (número, emissão e órgão), CEP, filiação (pai e mãe) e cor/raça.
    """
    data = request.POST
    values = {
        'full_name': data.get('full_name', '').strip(),
        'cpf': normalize_cpf(data.get('cpf', '')),
        'pis': data.get('pis', '').strip(),
        'phone': data.get('phone', '').strip(),
        'birth_date': data.get('birth_date', '').strip(),
        'neighborhood': data.get('neighborhood', '').strip(),
        'city': data.get('city', '').strip(),
        'cep': data.get('cep', '').strip(),
        'uniform_size_shirt': data.get('uniform_size_shirt', '').strip(),
        'uniform_size_pants': data.get('uniform_size_pants', '').strip(),
        'rg': data.get('rg', '').strip(),
        'rg_issue_date': data.get('rg_issue_date', '').strip(),
        'rg_issuer': data.get('rg_issuer', '').strip(),
        'voter_title': data.get('voter_title', '').strip(),
        'voter_zone': data.get('voter_zone', '').strip(),
        'voter_section': data.get('voter_section', '').strip(),
        'father_name': data.get('father_name', '').strip(),
        'mother_name': data.get('mother_name', '').strip(),
        'skin_color': data.get('skin_color', '').strip(),
        # Dados pessoais complementares
        'sex': data.get('sex', '').strip(),
        'gender': data.get('gender', '').strip(),
        'marital_status': data.get('marital_status', '').strip(),
        'birthplace': data.get('birthplace', '').strip(),
        'nationality': data.get('nationality', '').strip(),
        'education_level': data.get('education_level', '').strip(),
        'address': data.get('address', '').strip(),
        'address_number': data.get('address_number', '').strip(),
        'address_complement': data.get('address_complement', '').strip(),
        'state': data.get('state', '').strip(),
        # Contatos de emergência (até 3)
        'emergency_contacts': _read_emergency_contacts(data),
        # Dependentes: a resposta fechada e, se for "sim", a lista
        'has_dependents': (data.get('has_dependents') or '').strip() == 'sim',
        'dependents': _read_dependentes(data),
    }

    errors = []

    # PIX é opcional: nem todo mundo tem chave cadastrada no dia da admissão, e
    # exigir aqui travaria também o reenvio de quem já preencheu a ficha antes
    # deste campo existir. Mas o que vier tem que ser uma chave de verdade.
    values['pix_key'], pix_error = _parse_pix(data.get('pix_key'))
    if pix_error:
        errors.append(pix_error)

    if not values['rg']:
        errors.append('Informe o número do RG.')
    if not values['rg_issue_date']:
        errors.append('Informe a data de emissão do RG.')
    if not values['rg_issuer']:
        errors.append('Informe o órgão emissor do RG.')
    _endereco_pelo_cep(values, errors)
    if not values['father_name']:
        errors.append('Informe o nome completo do pai.')
    if not values['mother_name']:
        errors.append('Informe o nome completo da mãe.')
    if values['skin_color'] not in {c[0] for c in User.SKIN_COLOR_CHOICES}:
        errors.append('Selecione a cor/raça.')

    # Novos campos obrigatórios (complemento segue opcional).
    if values['sex'] not in {c[0] for c in User.SEX_CHOICES}:
        errors.append('Selecione o sexo.')
    if values['gender'] not in {c[0] for c in User.GENDER_CHOICES}:
        errors.append('Selecione o gênero.')
    if values['marital_status'] not in {c[0] for c in User.MARITAL_STATUS_CHOICES}:
        errors.append('Selecione o estado civil.')
    if values['education_level'] not in {c[0] for c in User.EDUCATION_LEVEL_CHOICES}:
        errors.append('Selecione o grau de instrução.')
    if values['state'] not in {c[0] for c in User.STATE_CHOICES}:
        errors.append('Informe um CEP válido para preencher o estado (UF).')
    if not values['birthplace']:
        errors.append('Informe a naturalidade.')
    if not values['nationality']:
        errors.append('Informe a nacionalidade.')
    if not values['address']:
        errors.append('Informe o endereço.')
    if not values['address_number']:
        errors.append('Informe o número do endereço.')
    if not values['emergency_contacts']:
        errors.append('Informe ao menos um contato de emergência (nome, telefone e grau).')

    # Dependentes: a pergunta é obrigatória, a lista só quando a resposta é sim.
    # Linha pela metade (só nome ou só documento) é erro, e não silêncio: seria
    # a pessoa achando que cadastrou o filho e o RH sem o documento dele.
    if (data.get('has_dependents') or '').strip() not in ('sim', 'nao'):
        errors.append('Informe se você possui dependentes.')
    elif values['has_dependents'] and not values['dependents']:
        errors.append('Informe o nome, o documento e a data de nascimento de cada dependente.')
    if values['has_dependents'] and _dependentes_pela_metade(data):
        errors.append('Cada dependente precisa de nome, documento E data de nascimento (dd/mm/aaaa).')
    if values['has_dependents'] and _nascimento_de_dependente_no_futuro(data):
        errors.append('A data de nascimento de um dependente está no futuro: confira.')

    for chave in ('birth_date', 'rg_issue_date'):
        values[chave] = _data_iso(values[chave])
    errors.extend(_erros_de_tamanho_e_data(values))
    return values, errors


def _data_iso(valor):
    """'10/05/1995' → '1995-05-10'. Navegador sem campo de data manda o texto digitado."""
    import re
    m = re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})', valor or '')
    return f'{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}' if m else (valor or '')


def _erros_de_tamanho_e_data(values):
    """O que o banco recusaria, dito antes de gravar.

    Sem isto, um "42/44" no tamanho da calça (cabem 3 letras) ou uma data que
    o navegador mandou como texto passavam pela validação e estouravam no
    `save()` — a pessoa via um erro 500 e perdia tudo o que tinha digitado.
    """
    erros = []
    for chave, valor in values.items():
        if not isinstance(valor, str) or not valor:
            continue
        try:
            campo = User._meta.get_field(chave)
        except Exception:
            continue
        limite = getattr(campo, 'max_length', None)
        if limite and len(valor) > limite:
            erros.append(f'O campo "{campo.verbose_name}" aceita no máximo {limite} caracteres '
                          f'(veio "{valor[:40]}", com {len(valor)}).')
    for chave in ('birth_date', 'rg_issue_date'):
        valor = values.get(chave)
        if not valor:
            continue
        try:
            data = parse_date(valor)
        except ValueError:
            data = None
        if data is None:
            ano, _, resto = valor.partition('-')
            legivel = '/'.join(reversed(resto.split('-'))) + '/' + ano if resto else valor
            erros.append(f'A data "{legivel}" em "{User._meta.get_field(chave).verbose_name}" não existe. '
                          'Confira o dia, o mês e o ano.')
    return erros


def _pdv_choices(atual=''):
    """Opções do select de PDV: os setores "Loja ..." (o valor gravado é o nome do setor).

    O PDV é texto livre e muita gente tem a grafia antiga ("MONTSERRAT", "GLÓRIA"). Se o PDV atual
    não está na lista, entra como opção também, para salvar a tela não apagar o dado.
    """
    nomes = list(Sector.objects.filter(name__icontains='Loja').order_by('name').values_list('name', flat=True))
    atual = (atual or '').strip()
    if atual and atual not in nomes:
        nomes.append(atual)
    return nomes


def _job_title_choices(atual=''):
    """Cargos distintos já cadastrados, para o select de Cargo.

    Normaliza espaços e caixa para não repetir variações do mesmo cargo
    ("AUXILIAR ADMINISTRATIVO" vs "AUXILIAR  ADMINISTRATIVO " etc.).
    Garante que o cargo atual do usuário apareça na lista mesmo que seja único.
    """
    import re

    vistos = {}
    brutos = list(
        User.objects.exclude(job_title='').exclude(job_title__isnull=True)
        .values_list('job_title', flat=True)
    )
    if atual:
        brutos.append(atual)

    for bruto in brutos:
        limpo = re.sub(r'\s+', ' ', (bruto or '')).strip()
        if not limpo:
            continue
        vistos.setdefault(limpo.upper(), limpo)

    return sorted(vistos.values(), key=lambda s: s.upper())


def _parse_pix(valor):
    """(chave_canonica, erro). Chave em branco é aceita — PIX é opcional."""
    from users.pix import identificar

    texto = (valor or '').strip()
    if not texto:
        return '', None
    chave, _tipo = identificar(texto)
    if not chave:
        return '', ('Chave PIX inválida. Use CPF, CNPJ, celular com DDD, '
                    'e-mail ou a chave aleatória do banco.')
    return chave, None


# Seção "Endereço" das telas de criar/editar usuário. O nome no formulário é o
# nome do campo no modelo; Bairro e Cidade já eram lidos à parte pelas views.
CAMPOS_ENDERECO = ('cep', 'address', 'address_number', 'address_complement', 'state')


def _parse_cep(valor):
    """(cep, erro). Aceita com ou sem máscara e devolve no formato 00000-000.

    Em branco é aceito — quem exige o CEP (a criação) confere depois.
    """
    import re

    texto = (valor or '').strip()
    if not texto:
        return '', None
    digitos = re.sub(r'[\s.\-]', '', texto)
    if not re.fullmatch(r'[0-9]{8}', digitos):
        return '', f'CEP inválido: "{texto[:20]}". Informe os 8 dígitos (ex.: 29100-000).'
    return f'{digitos[:5]}-{digitos[5:]}', None


def _read_address(data):
    """(valores, erro) da seção Endereço, só com os campos que vieram no POST.

    Campo ausente fica de fora de propósito: um envio sem a seção (tela aberta
    antes de ela existir, script) não apaga o endereço que o colaborador
    informou no pré-cadastro.
    """
    ufs = {uf for uf, _rotulo in User.STATE_CHOICES}
    valores = {}
    for campo in CAMPOS_ENDERECO:
        if campo not in data:
            continue
        valor = (data.get(campo) or '').strip()
        if campo == 'cep':
            valor, erro = _parse_cep(valor)
            if erro:
                return {}, erro
        elif campo == 'state':
            valor = valor.upper() if valor.upper() in ufs else ''
        valores[campo] = valor[:User._meta.get_field(campo).max_length]
    return valores, None


# Ficha completa na edição pela gestão: o que o pré-cadastro coleta e a tela
# de editar não mostrava. Mesma regra do endereço: campo que não veio no POST
# fica como está (tela antiga aberta, script), para nenhum dado sumir.
CAMPOS_FICHA_TEXTO = ('rg', 'rg_issuer', 'voter_title', 'voter_zone', 'voter_section',
                      'father_name', 'mother_name', 'birthplace', 'nationality', 'pcn')
CAMPOS_FICHA_ESCOLHA = ('skin_color', 'sex', 'gender', 'marital_status', 'education_level')
# Caixas de seleção: desmarcada não vem no POST, então a tela manda junto um
# `<campo>__na_tela` para separar "desmarcou" de "a tela nem tinha o campo".
CAMPOS_FICHA_CAIXA = ('popup_janela_experiencia',)


def _read_ficha_extra(data, alvo):
    """(valores, erro) dos campos da ficha que a edição passou a mostrar."""
    from datetime import date as _date

    valores = {}
    for campo in CAMPOS_FICHA_TEXTO:
        if campo in data:
            valores[campo] = (data.get(campo) or '').strip()[:User._meta.get_field(campo).max_length]
    for campo in CAMPOS_FICHA_ESCOLHA:
        if campo in data:
            valor = (data.get(campo) or '').strip()
            validos = {c for c, _r in User._meta.get_field(campo).choices}
            valores[campo] = valor if valor in validos else ''
    for campo in CAMPOS_FICHA_CAIXA:
        if f'{campo}__na_tela' in data:
            valores[campo] = data.get(campo) == 'on'

    if 'theme' in data:
        tema = (data.get('theme') or '').strip()
        if tema in {c for c, _r in User._meta.get_field('theme').choices}:
            valores['theme'] = tema

    if 'has_dependents' in data:
        resposta = (data.get('has_dependents') or '').strip()
        if resposta in ('sim', 'nao'):
            valores['has_dependents'] = resposta == 'sim'

    if 'rg_issue_date' in data:
        texto = _data_iso((data.get('rg_issue_date') or '').strip())
        if not texto:
            valores['rg_issue_date'] = None
        else:
            try:
                valores['rg_issue_date'] = _date.fromisoformat(texto)
            except ValueError:
                return {}, 'Data de emissão do RG inválida. Use dd/mm/aaaa.'

    if 'tangerino_employee_id' in data:
        texto = (data.get('tangerino_employee_id') or '').strip()
        if not texto:
            valores['tangerino_employee_id'] = None
        elif not texto.isdigit():
            return {}, 'O ID do Tangerino é um número inteiro (ou fica em branco).'
        else:
            numero = int(texto)
            dono = User.objects.filter(tangerino_employee_id=numero).exclude(pk=alvo.pk).first()
            if dono:
                return {}, (f'O ID {numero} do Tangerino já está ligado a '
                            f'{dono.get_full_name() or dono.email}. Desfaça o outro vínculo antes.')
            valores['tangerino_employee_id'] = numero
    return valores, None


def _read_contatos_e_dependentes(data):
    """(contatos, dependentes, erro) quando a tela mandou as duas listas.

    ``None`` em uma lista quer dizer "não veio na tela: não mexer". Linha pela
    metade é erro, e não silêncio: seria o gestor achando que cadastrou o
    contato e o cadastro ficando sem ele.
    """
    contatos = dependentes = None
    if 'contatos_emergencia__na_tela' in data:
        for i in range(1, EmergencyContact.MAX_POR_USUARIO + 1):
            partes = [(data.get(f'emergency_{p}_{i}') or '').strip() for p in ('name', 'phone', 'relationship')]
            if any(partes) and not all(partes):
                return None, None, f'Contato de emergência {i}: preencha nome, telefone e grau (ou apague a linha).'
        contatos = _read_emergency_contacts(data)
    if 'dependentes__na_tela' in data and (data.get('has_dependents') or '').strip() == 'nao':
        dependentes = []          # "Não" esvazia a lista; as linhas escondidas nem contam
    elif 'dependentes__na_tela' in data:
        # Diferente do pré-cadastro, a data de nascimento não é cobrada aqui: o
        # modelo aceita vazio e há dependente antigo sem ela — exigir travaria
        # salvar qualquer outro campo dessa pessoa.
        dependentes = []
        for i in range(1, Dependent.MAX_POR_USUARIO + 1):
            nome = (data.get(f'dependent_name_{i}') or '').strip()
            documento = (data.get(f'dependent_document_{i}') or '').strip()
            nascimento_txt = (data.get(f'dependent_birth_{i}') or '').strip()
            if not (nome or documento or nascimento_txt):
                continue
            nascimento = _nascimento_do_dependente(data, i)
            if not (nome and documento) or (nascimento_txt and not nascimento):
                return None, None, (f'Dependente {i}: preencha nome e documento '
                                    '(e a data de nascimento em dd/mm/aaaa), ou apague a linha.')
            dependentes.append({'name': nome[:150], 'document': documento[:30], 'birth_date': nascimento})
        if _nascimento_de_dependente_no_futuro(data):
            return None, None, 'A data de nascimento de um dependente está no futuro: confira.'
    return contatos, dependentes, None


def _salvar_contatos_e_dependentes(alvo, contatos, dependentes, autor, ip):
    """Troca as listas e deixa uma linha no histórico para cada uma que mudou."""
    from django.db import transaction
    from .models import UserChangeLog

    def resumo_contatos(lista):
        return '; '.join(f"{c['name']} ({c['relationship']}) {c['phone']}" for c in lista) or '—'

    def resumo_dependentes(lista):
        return '; '.join(
            f"{d['name']} — {d['document']}" + (f" — {d['birth_date']:%d/%m/%Y}" if d['birth_date'] else '')
            for d in lista) or '—'

    linhas = 0
    with transaction.atomic():
        if contatos is not None:
            antes = [{'name': c.name, 'phone': c.phone, 'relationship': c.relationship}
                     for c in alvo.emergency_contacts.order_by('id')]
            if antes != contatos:
                alvo.emergency_contacts.all().delete()
                EmergencyContact.objects.bulk_create(
                    [EmergencyContact(user=alvo, **c) for c in contatos[:EmergencyContact.MAX_POR_USUARIO]])
                UserChangeLog.objects.create(
                    target=alvo, changed_by=autor, field='emergency_contacts',
                    field_label='Contatos de emergência', old_value=resumo_contatos(antes),
                    new_value=resumo_contatos(contatos), ip=ip)
                linhas += 1
        if dependentes is not None:
            # "Não possui dependentes" esvazia a lista, como no pré-cadastro.
            if not alvo.has_dependents:
                dependentes = []
            antes = [{'name': d.name, 'document': d.document, 'birth_date': d.birth_date}
                     for d in alvo.dependents.order_by('id')]
            if antes != dependentes:
                alvo.dependents.all().delete()
                Dependent.objects.bulk_create(
                    [Dependent(user=alvo, **d) for d in dependentes[:Dependent.MAX_POR_USUARIO]])
                UserChangeLog.objects.create(
                    target=alvo, changed_by=autor, field='dependents', field_label='Dependentes',
                    old_value=resumo_dependentes(antes),
                    new_value=resumo_dependentes(dependentes), ip=ip)
                linhas += 1
    return linhas


def _parse_salary(valor):
    """Converte o salário digitado em Decimal. Aceita os formatos usuais.

    'R$ 3.500,00' / '3.500,00' / '3500.00' / '3500' -> Decimal('3500.00').
    Vazio ou inválido -> None (campo é opcional).
    """
    from decimal import Decimal, InvalidOperation

    texto = (valor or '').strip()
    if not texto:
        return None

    texto = texto.replace('R$', '').replace(' ', '').replace('\xa0', '')
    if ',' in texto and '.' in texto:
        # 3.500,00 -> ponto é separador de milhar
        texto = texto.replace('.', '').replace(',', '.')
    elif ',' in texto:
        texto = texto.replace(',', '.')
    elif '.' in texto:
        # "3.500" (milhar) vs "3500.00" (decimal): 3 dígitos após o ponto = milhar
        inteiro, _, resto = texto.rpartition('.')
        if len(resto) == 3 and inteiro:
            texto = inteiro.replace('.', '') + resto

    try:
        salario = Decimal(texto)
    except (InvalidOperation, ValueError):
        return None
    if salario < 0:
        return None
    return salario.quantize(Decimal('0.01'))


def _emergency_rows(request, target):
    """As 3 linhas de contato de emergência já preenchidas para o formulário.

    Prioriza o que veio no POST (para não perder o que foi digitado quando a
    validação falha) e, no GET, usa o que já está salvo no banco.
    """
    existentes = []
    if target and target.pk:
        existentes = list(target.emergency_contacts.all()[:EmergencyContact.MAX_POR_USUARIO])

    linhas = []
    for i in range(1, EmergencyContact.MAX_POR_USUARIO + 1):
        if request.method == 'POST':
            nome = (request.POST.get(f'emergency_name_{i}') or '').strip()
            telefone = (request.POST.get(f'emergency_phone_{i}') or '').strip()
            grau = (request.POST.get(f'emergency_relationship_{i}') or '').strip()
        else:
            atual = existentes[i - 1] if len(existentes) >= i else None
            nome = atual.name if atual else ''
            telefone = atual.phone if atual else ''
            grau = atual.relationship if atual else ''
        linhas.append({
            'idx': i, 'name': nome, 'phone': telefone, 'relationship': grau,
            'obrigatorio': i == 1,
            'preenchido': bool(nome or telefone or grau),
        })
    return linhas


def _endereco_pelo_cep(values, errors):
    """Preenche rua, bairro, cidade e UF a partir do CEP — e cobra o CEP certo.

    No formulário o colaborador digita só o CEP e o número: o resto chega da
    consulta. Aqui o servidor refaz a consulta e **sobrescreve** o que veio nos
    campos travados, porque campo travado no HTML é travado só no navegador.

    Três caminhos:

    - CEP não existe (ou nem tem cara de CEP) → erro, e a pessoa digita de novo;
    - consulta indisponível → segue com o que foi preenchido. Um fora do ar do
      ViaCEP não pode parar a admissão de alguém;
    - CEP sem logradouro (os "CEP gerais" de cidade pequena) → cidade e UF vêm
      da consulta e a rua continua sendo a digitada, que é a única fonte.
    """
    from . import cep as cep_svc

    digitos = cep_svc.so_digitos(values['cep'])
    if not digitos:
        errors.append('Informe o CEP.')
        return
    if not cep_svc.valido(digitos):
        errors.append('CEP inválido. Confira e digite de novo.')
        return
    # Gravado com máscara, como o cadastro do portal já faz (`_parse_cep`).
    values['cep'] = cep_svc.formatar(digitos)

    try:
        achado = cep_svc.buscar(digitos)
    except cep_svc.CepIndisponivel:
        return                                  # segue com o que está na tela
    if achado is None:
        errors.append('CEP não encontrado. Confira e digite de novo.')
        return

    values['city'] = achado['cidade'] or values['city']
    values['state'] = achado['uf'] or values['state']
    if achado['bairro']:
        values['neighborhood'] = achado['bairro']
    if achado['logradouro']:
        values['address'] = achado['logradouro']


def _dependent_rows(request, target):
    """As linhas de dependente do formulário, no mesmo desenho das de emergência.

    Prioriza o que veio no POST (para não perder o que foi digitado quando a
    validação falha) e, no GET, usa o que já está salvo.
    """
    existentes = []
    if target and target.pk:
        existentes = list(target.dependents.all()[:Dependent.MAX_POR_USUARIO])

    linhas = []
    for i in range(1, Dependent.MAX_POR_USUARIO + 1):
        if request.method == 'POST':
            nome = (request.POST.get(f'dependent_name_{i}') or '').strip()
            documento = (request.POST.get(f'dependent_document_{i}') or '').strip()
            nascimento = _data_iso((request.POST.get(f'dependent_birth_{i}') or '').strip())
        else:
            atual = existentes[i - 1] if len(existentes) >= i else None
            nome = atual.name if atual else ''
            documento = atual.document if atual else ''
            nascimento = atual.birth_date.isoformat() if atual and atual.birth_date else ''
        linhas.append({
            'idx': i, 'name': nome, 'document': documento, 'birth_date': nascimento,
            'primeira': i == 1,
            'preenchido': bool(nome or documento or nascimento),
        })
    return linhas


def _nascimento_do_dependente(data, i):
    """A data de nascimento da linha i como date (None se vazia ou inválida)."""
    from datetime import date as _date
    texto = _data_iso((data.get(f'dependent_birth_{i}') or '').strip())
    try:
        return _date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def _read_dependentes(data):
    """Lê os dependentes do formulário. Só entra quem tem nome, documento E data de nascimento."""
    dependentes = []
    for i in range(1, Dependent.MAX_POR_USUARIO + 1):
        nome = (data.get(f'dependent_name_{i}') or '').strip()
        documento = (data.get(f'dependent_document_{i}') or '').strip()
        nascimento = _nascimento_do_dependente(data, i)
        if nome and documento and nascimento:
            dependentes.append({'name': nome[:150], 'document': documento[:30], 'birth_date': nascimento})
    return dependentes


def _dependentes_pela_metade(data):
    """Alguma linha de dependente começou a ser preenchida e ficou faltando nome, documento ou nascimento?"""
    for i in range(1, Dependent.MAX_POR_USUARIO + 1):
        nome = (data.get(f'dependent_name_{i}') or '').strip()
        documento = (data.get(f'dependent_document_{i}') or '').strip()
        nascimento_txt = (data.get(f'dependent_birth_{i}') or '').strip()
        if (nome or documento or nascimento_txt) and not (nome and documento and _nascimento_do_dependente(data, i)):
            return True
    return False


def _nascimento_de_dependente_no_futuro(data):
    from django.utils import timezone as _tz
    hoje = _tz.localdate()
    return any((d := _nascimento_do_dependente(data, i)) and d > hoje for i in range(1, Dependent.MAX_POR_USUARIO + 1))


def _read_emergency_contacts(data):
    """Lê os contatos de emergência do formulário (até 3).

    Considera preenchido apenas o contato com nome, telefone e grau.
    """
    contatos = []
    for i in range(1, EmergencyContact.MAX_POR_USUARIO + 1):
        nome = (data.get(f'emergency_name_{i}') or '').strip()
        telefone = (data.get(f'emergency_phone_{i}') or '').strip()
        grau = (data.get(f'emergency_relationship_{i}') or '').strip()
        if nome and telefone and grau:
            contatos.append({'name': nome[:150], 'phone': telefone[:20],
                             'relationship': grau[:60]})
    return contatos


def _apply_pre_registration_personal_data(target, values):
    """Aplica no usuário os dados pessoais já lidos/validados do formulário."""
    full_name = values['full_name']
    if full_name:
        parts = full_name.split()
        target.first_name = parts[0] if parts else target.first_name
        target.last_name = ' '.join(parts[1:]) if len(parts) > 1 else ''
    target.cpf = values['cpf']
    target.pis = values['pis']
    if values['phone']:
        target.phone = values['phone']
    target.birth_date = values['birth_date'] or None
    target.neighborhood = values['neighborhood']
    target.city = values['city']
    target.cep = values['cep']
    target.uniform_size_shirt = values['uniform_size_shirt']
    target.uniform_size_pants = values['uniform_size_pants']
    target.rg = values['rg']
    target.rg_issue_date = values['rg_issue_date'] or None
    target.rg_issuer = values['rg_issuer']
    target.voter_title = values['voter_title']
    target.voter_zone = values['voter_zone']
    target.voter_section = values['voter_section']
    target.father_name = values['father_name']
    target.mother_name = values['mother_name']
    target.skin_color = values['skin_color']
    target.sex = values['sex']
    target.gender = values['gender']
    target.marital_status = values['marital_status']
    target.birthplace = values['birthplace']
    target.nationality = values['nationality']
    target.education_level = values['education_level']
    target.address = values['address']
    target.address_number = values['address_number']
    target.address_complement = values['address_complement']
    target.state = values['state']
    target.pix_key = values['pix_key']

    # Contatos de emergência: substitui a lista pela informada no formulário
    # (o colaborador pode reenviar o formulário no fluxo de ajuste).
    contatos = values.get('emergency_contacts') or []
    if contatos:
        target.emergency_contacts.all().delete()
        EmergencyContact.objects.bulk_create([
            EmergencyContact(user=target, **c)
            for c in contatos[:EmergencyContact.MAX_POR_USUARIO]
        ])

    # Dependentes: a lista do formulário substitui a anterior — inclusive
    # quando a resposta vira "não", senão o dependente removido continuaria
    # no cadastro contrariando a própria resposta.
    target.has_dependents = bool(values.get('has_dependents'))
    target.dependents.all().delete()
    if target.has_dependents:
        Dependent.objects.bulk_create([
            Dependent(user=target, **d)
            for d in (values.get('dependents') or [])[:Dependent.MAX_POR_USUARIO]
        ])


def consultar_cep_view(request, cep):
    """Endereço de um CEP, para a tela do pré-cadastro preencher sozinha.

    Pública como a tela que a usa (o colaborador ainda não tem login). Não
    chama a internet para qualquer coisa: só CEP com oito dígitos passa, e a
    resposta de cada um fica em cache por semanas.

    Três respostas, porque a tela trata as três de jeitos diferentes:
    ``ok`` (preenche), ``invalido`` (manda digitar de novo) e ``indisponivel``
    (deixa seguir, já que não é culpa de quem digitou).
    """
    from . import cep as cep_svc

    if not cep_svc.valido(cep):
        return JsonResponse({'situacao': 'invalido',
                             'mensagem': 'CEP inválido. Confira e digite de novo.'}, status=400)
    try:
        achado = cep_svc.buscar(cep)
    except cep_svc.CepIndisponivel:
        return JsonResponse({'situacao': 'indisponivel',
                             'mensagem': 'Não conseguimos consultar o CEP agora. '
                                         'Tente de novo em alguns instantes.'}, status=503)
    if achado is None:
        return JsonResponse({'situacao': 'invalido',
                             'mensagem': 'CEP não encontrado. Confira e digite de novo.'}, status=404)
    return JsonResponse({'situacao': 'ok', 'endereco': achado})


# Envio do pré-cadastro sem perder nada (09/11/2026): o formulário é enviado por
# static/js/envio-seguro.js com o cabeçalho X-Envio-Seguro. Nessa via a resposta é
# JSON — erro de validação ou falha ao salvar vira lista de mensagens e a página
# NÃO é trocada, então dados e documentos anexados continuam lá para reenviar.
MSG_FALHA_AO_SALVAR = ('Não conseguimos salvar agora (erro no servidor). Seus dados continuam na tela: '
                       'confira e envie de novo. Se continuar, avise o RH.')


def _envio_seguro(request):
    return request.headers.get('X-Envio-Seguro') == '1'


def complete_pre_registration_view(request, token):
    """Página PÚBLICA onde o colaborador conclui o cadastro e anexa os documentos."""
    target = User.objects.filter(pre_registration_token=token).first()

    # Token inválido, expirado ou já utilizado
    if not target or target.pre_registration_status != User.PRE_REG_PENDING:
        if request.method == 'POST' and _envio_seguro(request):
            # Quem reenvia depois de uma falha de rede pode ter tido o cadastro recebido
            # (o link vale uma vez só): a tela diz isso em vez de "link inválido" seco.
            return JsonResponse({'ok': False, 'link_invalido': True, 'erros': [
                'Este link não vale mais. Se você já tinha tentado enviar, seu cadastro pode ter sido '
                'recebido: tente entrar no portal com o seu e-mail e a senha que escolheu.']}, status=410)
        return render(request, 'users/pre_register_invalid.html', status=404)

    required_documents = list(RequiredDocument.objects.filter(is_active=True))

    if request.method == 'POST':
        password = request.POST.get('password', '')
        password_confirm = request.POST.get('password_confirm', '')

        values, errors = _read_pre_registration_personal_data(request)
        if len(password) < 6:
            errors.append('A senha deve ter pelo menos 6 caracteres.')
        if password != password_confirm:
            errors.append('As senhas não conferem.')

        # Validar documentos (obrigatórios presentes; todos os enviados válidos)
        docs_to_save = []
        for doc in required_documents:
            uploaded = request.FILES.get(f'document_{doc.id}')
            if not uploaded:
                if doc.is_required:
                    errors.append(f'O documento "{doc.name}" é obrigatório.')
                continue
            ok, err = _document_is_valid(uploaded)
            if not ok:
                errors.append(err)
            else:
                docs_to_save.append((doc, uploaded))

        if errors and _envio_seguro(request):
            return JsonResponse({'ok': False, 'erros': errors}, status=400)
        if errors:
            for e in errors:
                messages.error(request, e)
            context = {
                'target': target,
                'required_documents': required_documents,
                'skin_color_choices': User.SKIN_COLOR_CHOICES,
                'sex_choices': User.SEX_CHOICES,
                'gender_choices': User.GENDER_CHOICES,
                'marital_status_choices': User.MARITAL_STATUS_CHOICES,
                'education_level_choices': User.EDUCATION_LEVEL_CHOICES,
                'state_choices': User.STATE_CHOICES,
                'emergency_rows': _emergency_rows(request, target),
                'dependent_rows': _dependent_rows(request, target),
                'form_data': request.POST,
            }
            return render(request, 'users/pre_register_complete.html', context)

        # Tudo numa transação: se algo falhar no meio, nada fica pela metade
        # (contato de emergência gravado e cadastro ainda pendente, por exemplo).
        try:
            with transaction.atomic():
                _apply_pre_registration_personal_data(target, values)

                # Auto-ativação: define a senha e ativa a conta
                target.set_password(password)
                target.is_active = True
                target.pre_registration_status = User.PRE_REG_COMPLETED
                target.pre_registration_completed_at = timezone.now()
                target.pre_registration_token = None  # invalida o link após a conclusão
                target.save()

                for doc, uploaded in docs_to_save:
                    _store_user_document(target, uploaded, document_type=doc, document_name=doc.name,
                                         uploaded_by=target, origem=UserDocument.ORIGEM_PRE_CADASTRO)
        except Exception:  # noqa: BLE001 — banco ou MinIO fora: a pessoa reenvia sem perder nada
            logger.exception('Pré-cadastro de %s não pôde ser salvo', target.pk)
            if _envio_seguro(request):
                return JsonResponse({'ok': False, 'erro_inesperado': True, 'erros': [MSG_FALHA_AO_SALVAR]},
                                    status=500)
            messages.error(request, MSG_FALHA_AO_SALVAR)
            return render(request, 'users/pre_register_complete.html', {
                'target': target, 'required_documents': required_documents,
                'skin_color_choices': User.SKIN_COLOR_CHOICES, 'sex_choices': User.SEX_CHOICES,
                'gender_choices': User.GENDER_CHOICES, 'marital_status_choices': User.MARITAL_STATUS_CHOICES,
                'education_level_choices': User.EDUCATION_LEVEL_CHOICES, 'state_choices': User.STATE_CHOICES,
                'emergency_rows': _emergency_rows(request, target), 'dependent_rows': _dependent_rows(request, target),
                'form_data': request.POST,
            })

        log_action(
            target,
            'USER_UPDATE',
            f'Pré-cadastro concluído: {target.full_name} ({target.email})',
            request
        )
        if _envio_seguro(request):
            return JsonResponse({'ok': True, 'redirect': reverse('pre_registration_success')})
        return redirect('pre_registration_success')

    context = {
        'target': target,
        'required_documents': required_documents,
        'skin_color_choices': User.SKIN_COLOR_CHOICES,
                'sex_choices': User.SEX_CHOICES,
                'gender_choices': User.GENDER_CHOICES,
                'marital_status_choices': User.MARITAL_STATUS_CHOICES,
                'education_level_choices': User.EDUCATION_LEVEL_CHOICES,
                'state_choices': User.STATE_CHOICES,
                'emergency_rows': _emergency_rows(request, target),
                'dependent_rows': _dependent_rows(request, target),
        'form_data': None,
    }
    return render(request, 'users/pre_register_complete.html', context)


def pre_registration_success_view(request):
    """Página pública de confirmação após concluir o pré-cadastro."""
    return render(request, 'users/pre_register_success.html')


# Situações em que o gestor ainda pode aprovar/reprovar. APPROVED e REJECTED
# continuam na lista para permitir corrigir uma análise feita por engano — sem
# isso, um colaborador reprovado sem querer ficaria travado fora do portal.
PRE_REG_REVIEWABLE_STATUSES = (
    User.PRE_REG_COMPLETED,
    User.PRE_REG_APPROVED,
    User.PRE_REG_REJECTED,
)


def _safe_next_url(request, fallback='pre_register_user'):
    """Destino pós-ação vindo do formulário, recusando redirect para fora do site."""
    from django.utils.http import url_has_allowed_host_and_scheme

    next_url = request.POST.get('next')
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return fallback


@login_required
@require_POST
def approve_pre_registration_view(request, user_id):
    """Aprova um pré-cadastro já preenchido pelo colaborador."""
    if not request.user.can_review_pre_registrations():
        messages.error(request, 'Você não tem permissão para analisar pré-cadastros.')
        return redirect('dashboard')

    target = get_object_or_404(User, id=user_id)
    if target.pre_registration_status not in PRE_REG_REVIEWABLE_STATUSES:
        messages.error(request, 'Este pré-cadastro ainda não foi preenchido pelo colaborador.')
        return redirect('pre_register_user')

    target.pre_registration_status = User.PRE_REG_APPROVED
    target.pre_registration_rejection_reason = ''
    target.pre_registration_reviewed_at = timezone.now()
    target.pre_registration_reviewed_by = request.user
    target.save(update_fields=[
        'pre_registration_status',
        'pre_registration_rejection_reason',
        'pre_registration_reviewed_at',
        'pre_registration_reviewed_by',
        'updated_at',
    ])
    target.pre_registration_extra_documents.clear()

    log_action(
        request.user,
        'USER_UPDATE',
        f'Pré-cadastro aprovado: {target.full_name} ({target.email})',
        request
    )
    # Aprovado o pré-cadastro, a pessoa já entra na esteira de acessos (Acess, Etapa 1 — GEFAC).
    try:
        from acess.servicos import entrar_no_fluxo
        entrar_no_fluxo(target, por=request.user, request=request)
    except Exception:  # noqa: BLE001 — o Acess não pode impedir a aprovação
        import logging
        logging.getLogger(__name__).exception('Pré-cadastro %s não entrou no Acess', target.pk)
    messages.success(request, f'Pré-cadastro de {target.full_name} aprovado.')
    return redirect(_safe_next_url(request))


@login_required
@require_POST
def reject_pre_registration_view(request, user_id):
    """Reprova um pré-cadastro, registrando o motivo e os documentos a reenviar."""
    if not request.user.can_review_pre_registrations():
        messages.error(request, 'Você não tem permissão para analisar pré-cadastros.')
        return redirect('dashboard')

    target = get_object_or_404(User, id=user_id)
    redirect_to = _safe_next_url(request)

    if target.pre_registration_status not in PRE_REG_REVIEWABLE_STATUSES:
        messages.error(request, 'Este pré-cadastro ainda não foi preenchido pelo colaborador.')
        return redirect('pre_register_user')

    reason = request.POST.get('rejection_reason', '').strip()
    if not reason:
        messages.error(request, 'Informe o motivo da reprovação para o colaborador saber o que ajustar.')
        return redirect(redirect_to)

    extra_document_ids = request.POST.getlist('extra_documents')
    extra_documents = list(
        RequiredDocument.objects.filter(id__in=extra_document_ids, is_active=True)
    ) if extra_document_ids else []

    target.pre_registration_status = User.PRE_REG_REJECTED
    target.pre_registration_rejection_reason = reason
    target.pre_registration_reviewed_at = timezone.now()
    target.pre_registration_reviewed_by = request.user
    target.save(update_fields=[
        'pre_registration_status',
        'pre_registration_rejection_reason',
        'pre_registration_reviewed_at',
        'pre_registration_reviewed_by',
        'updated_at',
    ])
    target.pre_registration_extra_documents.set(extra_documents)

    docs_info = f' | Documentos solicitados: {", ".join(d.name for d in extra_documents)}' if extra_documents else ''
    log_action(
        request.user,
        'USER_UPDATE',
        f'Pré-cadastro reprovado: {target.full_name} ({target.email}) | Motivo: {reason}{docs_info}',
        request
    )
    messages.success(
        request,
        f'Pré-cadastro de {target.full_name} reprovado. O colaborador verá o motivo ao acessar o portal.'
    )
    return redirect(redirect_to)


@login_required
def adjust_pre_registration_view(request):
    """Tela do colaborador cujo pré-cadastro foi reprovado: mostra o motivo e
    permite corrigir os dados/documentos e reenviar para análise."""
    target = request.user

    if not target.needs_pre_registration_adjustment():
        return redirect('home')

    requested_documents = list(target.pre_registration_extra_documents.all())
    requested_ids = {d.id for d in requested_documents}
    other_documents = [
        d for d in RequiredDocument.objects.filter(is_active=True)
        if d.id not in requested_ids
    ]

    if request.method == 'POST':
        values, errors = _read_pre_registration_personal_data(request)
        docs_to_save = []

        # Documentos pedidos pelo gestor são obrigatórios no reenvio.
        for doc in requested_documents:
            uploaded = request.FILES.get(f'document_{doc.id}')
            if not uploaded:
                errors.append(f'O documento "{doc.name}" foi solicitado e precisa ser anexado.')
                continue
            ok, err = _document_is_valid(uploaded)
            if not ok:
                errors.append(err)
            else:
                docs_to_save.append((doc, uploaded))

        # Os demais são opcionais (reenvio por iniciativa do colaborador).
        for doc in other_documents:
            uploaded = request.FILES.get(f'document_{doc.id}')
            if not uploaded:
                continue
            ok, err = _document_is_valid(uploaded)
            if not ok:
                errors.append(err)
            else:
                docs_to_save.append((doc, uploaded))

        if errors and _envio_seguro(request):
            return JsonResponse({'ok': False, 'erros': errors}, status=400)
        if errors:
            for e in errors:
                messages.error(request, e)
            context = {
                'target': target,
                'requested_documents': requested_documents,
                'other_documents': other_documents,
                'skin_color_choices': User.SKIN_COLOR_CHOICES,
                'sex_choices': User.SEX_CHOICES,
                'gender_choices': User.GENDER_CHOICES,
                'marital_status_choices': User.MARITAL_STATUS_CHOICES,
                'education_level_choices': User.EDUCATION_LEVEL_CHOICES,
                'state_choices': User.STATE_CHOICES,
                'emergency_rows': _emergency_rows(request, target),
                'dependent_rows': _dependent_rows(request, target),
                'form_data': request.POST,
            }
            return render(request, 'users/pre_register_adjust.html', context)

        try:
            with transaction.atomic():
                _apply_pre_registration_personal_data(target, values)

                # Volta para a fila de análise e libera o acesso ao portal.
                target.pre_registration_status = User.PRE_REG_COMPLETED
                target.pre_registration_rejection_reason = ''
                target.pre_registration_completed_at = timezone.now()
                target.pre_registration_reviewed_at = None
                target.pre_registration_reviewed_by = None
                target.save()
                target.pre_registration_extra_documents.clear()

                for doc, uploaded in docs_to_save:
                    _store_user_document(target, uploaded, document_type=doc, document_name=doc.name,
                                         uploaded_by=target, origem=UserDocument.ORIGEM_PRE_CADASTRO)
        except Exception:  # noqa: BLE001 — banco ou MinIO fora: a pessoa reenvia sem perder nada
            logger.exception('Reenvio do pré-cadastro de %s não pôde ser salvo', target.pk)
            if _envio_seguro(request):
                return JsonResponse({'ok': False, 'erro_inesperado': True, 'erros': [MSG_FALHA_AO_SALVAR]},
                                    status=500)
            messages.error(request, MSG_FALHA_AO_SALVAR)
            return redirect('adjust_pre_registration')

        log_action(
            target,
            'USER_UPDATE',
            f'Pré-cadastro reenviado após ajuste: {target.full_name} ({target.email})',
            request
        )
        messages.success(request, 'Cadastro reenviado para análise. Obrigado!')
        if _envio_seguro(request):
            return JsonResponse({'ok': True, 'redirect': reverse('home')})
        return redirect('home')

    context = {
        'target': target,
        'requested_documents': requested_documents,
        'other_documents': other_documents,
        'skin_color_choices': User.SKIN_COLOR_CHOICES,
                'sex_choices': User.SEX_CHOICES,
                'gender_choices': User.GENDER_CHOICES,
                'marital_status_choices': User.MARITAL_STATUS_CHOICES,
                'education_level_choices': User.EDUCATION_LEVEL_CHOICES,
                'state_choices': User.STATE_CHOICES,
                'emergency_rows': _emergency_rows(request, target),
                'dependent_rows': _dependent_rows(request, target),
        'form_data': None,
    }
    return render(request, 'users/pre_register_adjust.html', context)


@login_required
def view_user_profile_view(request, user_id):
    """Exibe o perfil completo do colaborador, com todos os dados e documentos."""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')

    target = get_object_or_404(
        User.objects.prefetch_related('sectors', 'documents'),
        id=user_id
    )
    # Documentos de assinatura eletrônica (app documentos): assinados e pendentes.
    from documentos.models import DocumentSignature
    signatures = (
        DocumentSignature.objects
        .filter(user=target)
        .select_related('document', 'document__category')
        .order_by('-created_at')
    )
    signed_documents = signatures.filter(signed_at__isnull=False)
    pending_documents = signatures.filter(signed_at__isnull=True)

    pre_registration_link = None
    if target.is_pre_registration_pending() and target.pre_registration_token:
        from django.urls import reverse
        pre_registration_link = request.build_absolute_uri(
            reverse('complete_pre_registration', kwargs={'token': target.pre_registration_token})
        )

    # Uma seção por categoria (só as que quem olha pode ver); a linha do documento diz se veio do pré-cadastro.
    context = {
        'user': request.user,
        'target': target,
        'signed_documents': signed_documents,
        'pending_documents': pending_documents,
        'pre_registration_link': pre_registration_link,
        **_contexto_documentos(request, target),
    }
    # A guia admissional sai daqui também (14/12/2026), para quem já podia emitir na tela dela.
    from admissional.permissoes import pode_emitir_guia
    if pode_emitir_guia(request.user):
        from admissional.views import cadastro_permite_guia, contexto_da_guia
        if cadastro_permite_guia(target):
            context.update(contexto_da_guia(request, target), guia_admissional=True)
    return render(request, 'admin/user_profile.html', context)


@login_required
def print_user_profile_view(request, user_id):
    """Ficha cadastral do colaborador em layout A4, pronta para impressão."""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')

    target = get_object_or_404(
        User.objects.prefetch_related('sectors', 'documents'),
        id=user_id
    )

    context = {
        'user': request.user,
        'target': target,
        'documents': _documentos_visiveis(request.user, target)[0],
        'printed_at': timezone.now(),
    }
    return render(request, 'admin/user_registration_form.html', context)


@login_required
@require_POST
def admin_upload_user_document_view(request, user_id):
    """Permite ao gestor anexar um documento ao colaborador pela tela de perfil."""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')

    from .documentos_acesso import pode_ver_categoria
    target = get_object_or_404(User, id=user_id)
    # A tela de documentos (09/12/2026) manda um arquivo por pedido, com barra de progresso, e
    # pede a resposta em JSON (resposta=json) para marcar arquivo a arquivo o que entrou e o que não.
    em_json = request.POST.get('resposta') == 'json'
    # Vários documentos de uma vez: cada linha da tela vem com sufixo (_0, _1…) e pode trazer
    # mais de um arquivo. Sem sufixo é o formulário antigo (ou a tela sem JavaScript): tudo numa linha só.
    indices = sorted({int(k.rsplit('_', 1)[1]) for k in request.FILES if k.startswith('file_') and k.rsplit('_', 1)[1].isdigit()})
    linhas = [(f'_{i}', n, i) for n, i in enumerate(indices, start=1)]
    if not linhas and request.FILES.get('file'):
        linhas = [('', 1, '')]
    if not linhas:
        if em_json:
            return JsonResponse({'ok': False, 'erro': 'Selecione um arquivo para enviar.', 'resultados': []}, status=400)
        messages.error(request, 'Selecione um arquivo para enviar.')
        return _voltar_documentos(request, target.id)

    categorias = dict(categorias_documento())
    inativas = set(CategoriaDocumento.objects.filter(ativa=False).values_list('chave', flat=True))
    tipos = {str(t.id): t for t in RequiredDocument.objects.filter(
        id__in=[v for v in (request.POST.get(f'document_type{suf}') for suf, _n, _i in linhas) if v and v.isdigit()])}
    enviados, falhas, escondidos, resultados = [], [], [], []
    for sufixo, numero, indice in linhas:
        prefixo = f'Linha {numero}: ' if len(linhas) > 1 else ''
        arquivos = request.FILES.getlist(f'file{sufixo}')
        categoria = request.POST.get(f'categoria{sufixo}', '')
        erro_da_linha = ''
        if categoria and (categoria not in categorias or not pode_ver_categoria(request.user, categoria)):
            erro_da_linha = 'você não tem acesso a esta categoria de documento.'
        elif categoria and categoria in inativas:
            erro_da_linha = f'a categoria "{categorias[categoria]}" está desativada; escolha outra.'
        if erro_da_linha:
            falhas.append(f'{prefixo}{erro_da_linha}')
            resultados += [{'indice': indice, 'arquivo': f.name, 'ok': False, 'erro': erro_da_linha[:1].upper() + erro_da_linha[1:]}
                           for f in arquivos]
            continue
        doc_type = tipos.get(request.POST.get(f'document_type{sufixo}') or '')
        custom_name = request.POST.get(f'document_name{sufixo}', '').strip()
        for uploaded in arquivos:
            ok, err = _document_is_valid(uploaded, video=True)
            if not ok:
                falhas.append(f'{prefixo}{err}')
                resultados.append({'indice': indice, 'arquivo': uploaded.name, 'ok': False, 'erro': err})
                continue
            documento = _store_user_document(target, uploaded, document_type=doc_type, document_name=custom_name,
                                             uploaded_by=request.user)
            aviso = ''
            if categoria:
                UserDocument.objects.filter(pk=documento.pk).update(categoria=categoria)
            elif not pode_ver_categoria(request.user, documento.categoria_efetiva):
                escondidos.append(documento)
                aviso = (f'Pelo nome, "{documento.display_name}" ficou em '
                         f'"{categorias[documento.categoria_efetiva]}", que tem acesso restrito: você não vai vê-lo na lista.')
            enviados.append(documento)
            resultados.append({'indice': indice, 'arquivo': uploaded.name, 'ok': True, 'id': documento.pk,
                               'categoria': categoria or documento.categoria_efetiva, 'aviso': aviso})

    if enviados:
        nomes = ', '.join(d.display_name or d.original_filename for d in enviados[:5]) + (
            f' e mais {len(enviados) - 5}' if len(enviados) > 5 else '')
        log_action(
            request.user,
            'USER_UPDATE',
            f'{len(enviados)} documento(s) adicionado(s) ao colaborador {target.full_name} ({target.email}): {nomes}',
            request
        )
    if em_json:
        return JsonResponse({'ok': not falhas, 'enviados': len(enviados), 'falhas': falhas, 'resultados': resultados})

    for documento in escondidos:
        messages.info(request, f'Pelo nome, "{documento.display_name}" ficou em '
                               f'"{categorias[documento.categoria_efetiva]}", que tem acesso restrito: você não vai vê-lo na lista.')
    if enviados:
        messages.success(request, 'Documento adicionado com sucesso.' if len(enviados) == 1
                         else f'{len(enviados)} documentos adicionados.')
    for falha in falhas:
        messages.error(request, f'Não enviado — {falha}')
    return _voltar_documentos(request, target.id)


def _acessos_que_pode_dar(user):
    """Quem vai ver a categoria nova: só as opções em que quem cria continua vendo."""
    from .models import PermissaoCategoriaDocumento as P
    superadmin = user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'
    opcoes = [(P.GESTORES, 'Quem gerencia cadastros')]
    if superadmin or user.pode_ver_atestados():
        opcoes.append((P.RH_DP, 'Só RH/DP e SUPERADMIN'))
    if superadmin:
        opcoes.append((P.SUPERADMIN, 'Só o SUPERADMIN'))
    return opcoes


def _nome_comparavel(nome):
    limpo = unicodedata.normalize('NFKD', nome or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.findall(r'[a-z0-9]+', limpo))


@login_required
@require_POST
def documento_categoria_nova_view(request):
    """Cria uma categoria de documento pela tela de documentos (edição ou perfil do colaborador).

    Nome igual (sem acento/maiúscula) a uma que já existe devolve a existente.
    """
    from .models import PermissaoCategoriaDocumento as P
    if not request.user.can_manage_users():
        return JsonResponse({'ok': False, 'erro': 'Sem permissão.'}, status=403)
    nome = ' '.join((request.POST.get('nome') or '').split())[:60]
    if len(nome) < 3:
        return JsonResponse({'ok': False, 'erro': 'Dê um nome à categoria (ao menos 3 letras).'}, status=400)
    acesso = request.POST.get('acesso') or P.GESTORES
    if acesso not in dict(_acessos_que_pode_dar(request.user)):
        return JsonResponse({'ok': False, 'erro': 'Você não pode criar uma categoria que nem você veria.'}, status=403)
    from .documentos_acesso import pode_ver_categoria
    comparavel = _nome_comparavel(nome)
    for chave, rotulo in categorias_documento():
        if _nome_comparavel(rotulo) == comparavel:
            if not pode_ver_categoria(request.user, chave):
                return JsonResponse({'ok': False, 'erro': f'Já existe a categoria "{rotulo}", com acesso restrito.'}, status=403)
            reativada = CategoriaDocumento.objects.filter(chave=chave, ativa=False).update(ativa=True) > 0
            if reativada:
                log_action(request.user, 'USER_UPDATE', f'Categoria de documento reativada (criada de novo): "{rotulo}"', request)
            return JsonResponse({'ok': True, 'chave': chave, 'nome': rotulo, 'ja_existia': True, 'reativada': reativada,
                                 'categoria': _categoria_editavel_json(request.user, chave)})
    from django.db import IntegrityError, transaction
    try:
        with transaction.atomic():
            categoria = CategoriaDocumento.objects.create(nome=nome, criada_por=request.user)
            if acesso != P.GESTORES:
                P.objects.create(categoria=categoria.chave, acesso=acesso, atualizado_por=request.user)
    except IntegrityError:
        existente = CategoriaDocumento.objects.filter(nome__iexact=nome).first()
        if existente is None:
            return JsonResponse({'ok': False, 'erro': 'Não deu para criar a categoria. Tente de novo.'}, status=409)
        return JsonResponse({'ok': True, 'chave': existente.chave, 'nome': existente.nome, 'ja_existia': True})
    log_action(request.user, 'USER_UPDATE', f'Categoria de documento criada: "{nome}" '
                                             f'({dict(P.ACESSOS)[acesso].lower()})', request)
    return JsonResponse({'ok': True, 'chave': categoria.chave, 'nome': categoria.nome, 'ja_existia': False,
                         'categoria': _categoria_editavel_json(request.user, categoria.chave)})


ORDEM_ACESSO_CATEGORIA = {'GESTORES': 0, 'RH_DP': 1, 'SUPERADMIN': 2}


def _e_superadmin(user):
    return user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'


def _categorias_editaveis(user, chaves=None):
    """As categorias criadas pela tela que esta pessoa vê, com o que dá para editar nelas.

    As fixas (Pessoais, Admissionais…) ficam fora: são do código.
    """
    from django.db.models import Count
    from .documentos_acesso import PADRAO, pode_ver_categoria
    from .models import PermissaoCategoriaDocumento as P
    qs = CategoriaDocumento.objects.all()
    if chaves is not None:
        qs = qs.filter(chave__in=chaves)
    cats = [c for c in qs if pode_ver_categoria(user, c.chave)]
    if not cats:
        return []
    chaves_vistas = [c.chave for c in cats]
    regras = dict(P.objects.filter(categoria__in=chaves_vistas).values_list('categoria', 'acesso'))
    uso = dict(UserDocument.objects.filter(categoria__in=chaves_vistas).values('categoria')
               .annotate(n=Count('id')).values_list('categoria', 'n'))
    return [{'chave': c.chave, 'nome': c.nome, 'ativa': c.ativa, 'documentos': uso.get(c.chave, 0),
             'acesso': regras.get(c.chave, PADRAO.get(c.chave, P.GESTORES))} for c in cats]


def _categoria_editavel_json(user, chave):
    achadas = _categorias_editaveis(user, [chave])
    return achadas[0] if achadas else None


@login_required
@require_POST
def documento_categoria_editar_view(request, chave):
    """Edita uma categoria criada pela tela: nome, quem vê, desativar/reativar ou excluir.

    Excluir só sem nenhum documento nela (de ninguém); em uso, a exclusão é recusada e a saída
    é desativar: some da escolha, os documentos continuam na seção dela e dá para reativar.
    Quem não é SUPERADMIN só restringe "quem vê" (abrir uma categoria restrita expõe documentos).
    """
    from django.db import IntegrityError, transaction
    from .documentos_acesso import PADRAO, pode_ver_categoria
    from .models import PermissaoCategoriaDocumento as P
    if not request.user.can_manage_users():
        return JsonResponse({'ok': False, 'erro': 'Sem permissão.'}, status=403)
    categoria = CategoriaDocumento.objects.filter(chave=chave).first()
    if categoria is None:
        if chave in dict(categorias_documento()):
            return JsonResponse({'ok': False, 'erro': 'As categorias padrão do portal não podem ser editadas.'}, status=400)
        return JsonResponse({'ok': False, 'erro': 'Categoria não encontrada (talvez já excluída). Recarregue a tela.'}, status=404)
    if not pode_ver_categoria(request.user, chave):
        return JsonResponse({'ok': False, 'erro': 'Você não tem acesso a esta categoria de documento.'}, status=403)
    acao = request.POST.get('acao', 'salvar')
    em_uso = UserDocument.objects.filter(categoria=chave).count()

    if acao == 'excluir':
        if em_uso:
            return JsonResponse({'ok': False, 'em_uso': em_uso, 'erro': (
                f'"{categoria.nome}" tem {em_uso} documento(s) e não pode ser excluída. '
                'Desative-a: some da escolha e os documentos continuam nela.')}, status=409)
        with transaction.atomic():
            P.objects.filter(categoria=chave).delete()
            categoria.delete()
        log_action(request.user, 'USER_UPDATE', f'Categoria de documento excluída: "{categoria.nome}"', request)
        return JsonResponse({'ok': True, 'excluida': True, 'chave': chave})

    if acao in ('desativar', 'reativar'):
        ativa = acao == 'reativar'
        if categoria.ativa != ativa:
            CategoriaDocumento.objects.filter(pk=categoria.pk).update(ativa=ativa)
            log_action(request.user, 'USER_UPDATE', f'Categoria de documento {"reativada" if ativa else "desativada"}: '
                                                     f'"{categoria.nome}" ({em_uso} documento(s))', request)
        return JsonResponse({'ok': True, 'categoria': _categoria_editavel_json(request.user, chave)})

    if acao != 'salvar':
        return JsonResponse({'ok': False, 'erro': 'Ação inválida.'}, status=400)
    nome = ' '.join((request.POST.get('nome') or '').split())[:60]
    if len(nome) < 3:
        return JsonResponse({'ok': False, 'erro': 'Dê um nome à categoria (ao menos 3 letras).'}, status=400)
    comparavel = _nome_comparavel(nome)
    for outra, rotulo in categorias_documento():
        if outra != chave and _nome_comparavel(rotulo) == comparavel:
            return JsonResponse({'ok': False, 'erro': f'Já existe a categoria "{rotulo}".'}, status=409)
    regra = P.objects.filter(categoria=chave).first()
    acesso_antes = regra.acesso if regra else PADRAO.get(chave, P.GESTORES)
    acesso = request.POST.get('acesso') or acesso_antes
    if acesso != acesso_antes:
        if acesso not in dict(_acessos_que_pode_dar(request.user)):
            return JsonResponse({'ok': False, 'erro': 'Você não pode deixar a categoria num acesso que nem você veria.'}, status=403)
        if not _e_superadmin(request.user) and ORDEM_ACESSO_CATEGORIA[acesso] < ORDEM_ACESSO_CATEGORIA[acesso_antes]:
            return JsonResponse({'ok': False, 'erro': 'Só o SUPERADMIN abre o acesso de uma categoria restrita.'}, status=403)
    mudancas = []
    try:
        with transaction.atomic():
            if nome != categoria.nome:
                mudancas.append(f'nome "{categoria.nome}" → "{nome}"')
                CategoriaDocumento.objects.filter(pk=categoria.pk).update(nome=nome)
            if acesso != acesso_antes:
                mudancas.append(f'quem vê: {dict(P.ACESSOS)[acesso_antes].lower()} → {dict(P.ACESSOS)[acesso].lower()}')
                if regra is None:
                    P.objects.create(categoria=chave, acesso=acesso, atualizado_por=request.user)
                else:
                    regra.acesso, regra.atualizado_por = acesso, request.user
                    regra.save(update_fields=['acesso', 'atualizado_por', 'atualizado_em'])
    except IntegrityError:
        return JsonResponse({'ok': False, 'erro': 'Já existe uma categoria com esse nome.'}, status=409)
    if mudancas:
        log_action(request.user, 'USER_UPDATE', f'Categoria de documento "{nome}": ' + '; '.join(mudancas), request)
    return JsonResponse({'ok': True, 'mudou': bool(mudancas), 'categoria': _categoria_editavel_json(request.user, chave)})


@login_required
@require_POST
def user_document_categoria_view(request, document_id):
    """Reclassifica um documento. Atestado entra e sai da categoria só pela mão de quem pode vê-lo."""
    if not request.user.can_manage_users():
        return JsonResponse({'ok': False, 'erro': 'Sem permissão.'}, status=403)
    doc = get_object_or_404(UserDocument, id=document_id)
    categoria = request.POST.get('categoria', '')
    if categoria not in dict(categorias_documento()):
        return JsonResponse({'ok': False, 'erro': 'Categoria inválida.'}, status=400)
    from .documentos_acesso import pode_ver_categoria
    if not (pode_ver_categoria(request.user, doc.categoria_efetiva) and pode_ver_categoria(request.user, categoria)):
        return JsonResponse({'ok': False, 'erro': 'Você não tem acesso a esta categoria de documento.'}, status=403)
    antes = doc.categoria_efetiva
    if categoria != antes and CategoriaDocumento.objects.filter(chave=categoria, ativa=False).exists():
        return JsonResponse({'ok': False, 'erro': 'Esta categoria está desativada.'}, status=400)
    UserDocument.objects.filter(pk=doc.pk).update(categoria=categoria)
    log_action(request.user, 'USER_UPDATE', f'Documento "{doc.display_name}" de {doc.user.full_name}: categoria {antes} → {categoria}', request)
    return JsonResponse({'ok': True})


@login_required
@require_POST
def delete_user_document_view(request, document_id):
    """Remove um documento de um colaborador."""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')

    from .documentos_acesso import pode_ver_categoria
    doc = get_object_or_404(UserDocument, id=document_id)
    if not pode_ver_categoria(request.user, doc.categoria_efetiva):
        messages.error(request, 'Você não tem acesso a esta categoria de documento.')
        return _voltar_documentos(request, doc.user_id)
    target_id = doc.user_id
    name = doc.display_name
    try:
        doc.file.delete(save=False)
    except Exception:
        pass
    doc.delete()

    log_action(request.user, 'USER_UPDATE', f'Documento removido de um colaborador: {name}', request)
    messages.success(request, 'Documento removido com sucesso.')
    return _voltar_documentos(request, target_id)


DOCUMENTO_VIDEO_PEDACO = 4 * 1024 * 1024


def _documento_video_em_pedacos(request, doc, arquivo):
    """Vídeo do documento com Range: o player avança e volta, e o Safari (que exige Range) toca."""
    from django.http import FileResponse
    tamanho = doc.file.size
    cabecalho = request.headers.get('Range', '')
    pedido = None
    if cabecalho.startswith('bytes=') and ',' not in cabecalho:
        a, _, b = cabecalho[6:].partition('-')
        try:
            if a == '':
                pedido = (max(0, tamanho - int(b)), tamanho - 1)
            else:
                pedido = (int(a), min(int(b) if b else tamanho - 1, tamanho - 1))
        except ValueError:
            pedido = None
        if pedido and not (0 <= pedido[0] <= pedido[1]):
            pedido = None
    tipo = doc.content_type if (doc.content_type or '').startswith('video/') else (
        mimetypes.guess_type(doc.original_filename or doc.file.name)[0] or 'video/mp4')
    if pedido is None:
        if cabecalho and cabecalho != 'bytes=0-':
            arquivo.close()
            resposta = HttpResponse(status=416)
            resposta['Content-Range'] = f'bytes */{tamanho}'
            return resposta
        resposta = FileResponse(arquivo, content_type=tipo)
    else:
        inicio, fim = pedido
        fim = min(fim, inicio + DOCUMENTO_VIDEO_PEDACO - 1)
        arquivo.seek(inicio)
        conteudo = arquivo.read(fim - inicio + 1)
        arquivo.close()
        resposta = HttpResponse(conteudo, status=206, content_type=tipo)
        resposta['Content-Range'] = f'bytes {inicio}-{inicio + len(conteudo) - 1}/{tamanho}'
        resposta['Content-Length'] = str(len(conteudo))
    resposta['Accept-Ranges'] = 'bytes'
    resposta['Cache-Control'] = 'private, max-age=300'
    resposta['X-Content-Type-Options'] = 'nosniff'
    return resposta


@login_required
def user_document_arquivo_view(request, document_id):
    """Abre o arquivo do documento só para quem pode ver a categoria (ou para o próprio colaborador)."""
    from django.http import FileResponse, Http404
    from .documentos_acesso import pode_ver_documento
    doc = get_object_or_404(UserDocument, id=document_id)
    dono = doc.user_id == request.user.pk
    if not dono and not (request.user.can_manage_users() and pode_ver_documento(request.user, doc)):
        raise Http404
    try:
        arquivo = doc.file.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404('Arquivo não encontrado.')
    if doc.is_video and request.GET.get('baixar') != '1':
        return _documento_video_em_pedacos(request, doc, arquivo)
    resposta = FileResponse(arquivo, as_attachment=request.GET.get('baixar') == '1',
                            filename=doc.original_filename or doc.display_name, content_type=doc.content_type or None)
    resposta['Cache-Control'] = 'private, max-age=300'
    resposta['X-Content-Type-Options'] = 'nosniff'
    return resposta


@login_required
def documentos_permissoes_view(request):
    """SUPERADMIN: quem vê cada categoria de documento do colaborador."""
    from .documentos_acesso import PADRAO
    from .models import PermissaoCategoriaDocumento as P
    if not (request.user.is_superuser or request.user.hierarchy == 'SUPERADMIN'):
        messages.error(request, 'Só o SUPERADMIN muda o acesso às categorias de documento.')
        return redirect('manage_users')
    if request.method == 'POST':
        mudancas = []
        for categoria, rotulo in categorias_documento():
            acesso = request.POST.get(f'acesso_{categoria}', '')
            if acesso not in dict(P.ACESSOS):
                continue
            ids = [int(i) for i in request.POST.getlist(f'usuarios_{categoria}') if str(i).isdigit()]
            regra, _ = P.objects.get_or_create(categoria=categoria, defaults={'acesso': PADRAO.get(categoria, P.GESTORES)})
            antes = (regra.acesso, set(regra.usuarios.values_list('id', flat=True)))
            regra.acesso, regra.atualizado_por = acesso, request.user
            regra.save()
            regra.usuarios.set(User.objects.filter(id__in=ids, is_active=True))
            depois = (regra.acesso, set(regra.usuarios.values_list('id', flat=True)))
            if antes != depois:
                mudancas.append(f'{rotulo}: {regra.get_acesso_display()}' + (f' +{len(depois[1])} pessoa(s)' if depois[1] else ''))
        if mudancas:
            log_action(request.user, 'USER_UPDATE', 'Acesso às categorias de documento: ' + '; '.join(mudancas), request)
        messages.success(request, 'Acesso às categorias salvo.' if mudancas else 'Nada mudou.')
        return redirect('documentos_permissoes')
    regras = {r.categoria: r for r in P.objects.prefetch_related('usuarios')}
    linhas = []
    for categoria, rotulo in categorias_documento():
        regra = regras.get(categoria)
        icone, cor = ICONES_CATEGORIA_DOCUMENTO.get(categoria, ICONE_CATEGORIA_CRIADA)
        linhas.append({'categoria': categoria, 'rotulo': rotulo, 'icone': icone, 'cor': cor,
                       'acesso': regra.acesso if regra else PADRAO.get(categoria, P.GESTORES),
                       'usuarios': list(regra.usuarios.all()) if regra else [],
                       'total': UserDocument.objects.filter(categoria=categoria).count()})
    return render(request, 'admin/documentos_permissoes.html', {
        'linhas': linhas, 'acessos': P.ACESSOS,
        'pessoas': User.objects.filter(is_active=True).order_by('first_name', 'last_name').only('id', 'first_name', 'last_name', 'username'),
    })


def _zip_entry_name(doc, used_names):
    """Nome de arquivo seguro e único (dentro do zip) para um documento."""
    import os
    import re

    ext = doc.file_extension or os.path.splitext(doc.file.name or '')[1].lower()
    base = doc.display_name or 'documento'
    # Remove o que não é seguro em nome de arquivo, preservando acentos.
    base = re.sub(r'[^\w\s.-]', '', base, flags=re.UNICODE).strip()
    base = re.sub(r'\s+', '_', base) or 'documento'
    if ext and base.lower().endswith(ext):
        base = base[:-len(ext)] or 'documento'

    name = f'{base}{ext}'
    counter = 1
    while name.lower() in used_names:
        counter += 1
        name = f'{base}_{counter}{ext}'
    used_names.add(name.lower())
    return name


@login_required
def download_user_documents_zip(request, user_id):
    """Baixa todos os documentos do colaborador compactados em um único .zip."""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')

    target = get_object_or_404(User, id=user_id)
    documents = _documentos_visiveis(request.user, target)[0]
    if not documents:
        messages.info(request, 'Este colaborador não possui documentos para baixar.')
        return redirect('view_user_profile', user_id=target.id)

    import io
    import zipfile
    from django.utils.text import slugify

    buffer = io.BytesIO()
    used_names = set()
    missing = []
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
        for doc in documents:
            try:
                doc.file.open('rb')
                try:
                    content = doc.file.read()
                finally:
                    doc.file.close()
            except Exception:
                # Arquivo ausente/ilegível no storage: não impede o download dos demais.
                missing.append(doc.display_name)
                continue
            zip_file.writestr(_zip_entry_name(doc, used_names), content)

    if len(missing) == len(documents):
        messages.error(request, 'Não foi possível ler os arquivos deste colaborador.')
        return redirect('view_user_profile', user_id=target.id)
    if missing:
        messages.warning(
            request,
            f'{len(missing)} documento(s) não puderam ser lidos e ficaram de fora do zip: {", ".join(missing)}.'
        )

    log_action(
        request.user,
        'USER_UPDATE',
        f'Download de todos os documentos de {target.full_name} ({target.email})',
        request
    )

    filename = f'documentos_{slugify(target.full_name) or target.id}.zip'
    response = HttpResponse(buffer.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
def manage_required_documents_view(request):
    """Configuração (SUPERADMIN) dos documentos exigidos no pré-cadastro."""
    if not request.user.can_manage_required_documents():
        messages.error(request, 'Apenas o SUPERADMIN pode configurar os documentos exigidos.')
        return redirect('dashboard')

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        is_required = request.POST.get('is_required') == 'on'
        is_active = request.POST.get('is_active') == 'on'
        order = request.POST.get('order', '0')
        if not name:
            messages.error(request, 'Informe o nome do documento.')
        else:
            RequiredDocument.objects.create(
                name=name,
                description=description,
                is_required=is_required,
                is_active=is_active,
                use_as_profile_photo=request.POST.get('use_as_profile_photo') == 'on',
                order=int(order) if str(order).isdigit() else 0,
            )
            messages.success(request, f'Documento "{name}" adicionado.')
        return redirect('manage_required_documents')

    context = {
        'user': request.user,
        'documents': RequiredDocument.objects.all(),
    }
    return render(request, 'admin/required_documents.html', context)


@login_required
@require_POST
def edit_required_document_view(request, doc_id):
    """Edita um documento exigido (SUPERADMIN)."""
    if not request.user.can_manage_required_documents():
        messages.error(request, 'Apenas o SUPERADMIN pode configurar os documentos exigidos.')
        return redirect('dashboard')

    doc = get_object_or_404(RequiredDocument, id=doc_id)
    name = request.POST.get('name', '').strip()
    if name:
        doc.name = name
    doc.description = request.POST.get('description', '').strip()
    doc.is_required = request.POST.get('is_required') == 'on'
    doc.is_active = request.POST.get('is_active') == 'on'
    doc.use_as_profile_photo = request.POST.get('use_as_profile_photo') == 'on'
    order = request.POST.get('order', '')
    if str(order).isdigit():
        doc.order = int(order)
    doc.save()
    messages.success(request, f'Documento "{doc.name}" atualizado.')
    return redirect('manage_required_documents')


@login_required
@require_POST
def delete_required_document_view(request, doc_id):
    """Remove um documento exigido (SUPERADMIN)."""
    if not request.user.can_manage_required_documents():
        messages.error(request, 'Apenas o SUPERADMIN pode configurar os documentos exigidos.')
        return redirect('dashboard')

    doc = get_object_or_404(RequiredDocument, id=doc_id)
    name = doc.name
    doc.delete()
    messages.success(request, f'Documento "{name}" removido.')
    return redirect('manage_required_documents')


@login_required
def admin_change_user_password(request, user_id):
    """Alterar senha de usuário pelo admin"""
    if not request.user.can_edit_users():
        messages.error(request, 'Somente o SUPERADMIN e a ADMINISTRAÇÃO trocam a senha de um '
                                'funcionário.')
        return redirect('dashboard')

    user_to_edit = get_object_or_404(User, id=user_id)

    # Trocar a senha é entrar na conta da pessoa. Vale a mesma trava da edição:
    # ninguém troca a senha de quem está acima na hierarquia.
    if not request.user.pode_editar_usuario(user_to_edit):
        messages.error(request, f'{user_to_edit.get_full_name() or user_to_edit.email} tem '
                                f'hierarquia acima da sua — só o SUPERADMIN troca essa senha.')
        return redirect('manage_users')
    
    if request.method == 'POST':
        new_password = request.POST.get('new_password')
        confirm_password = request.POST.get('confirm_password')
        
        if not new_password or len(new_password) < 6:
            messages.error(request, 'A senha deve ter no mínimo 6 caracteres.')
            return redirect('manage_users')
        
        if new_password != confirm_password:
            messages.error(request, 'As senhas não coincidem.')
            return redirect('manage_users')
        
        try:
            user_to_edit.set_password(new_password)
            user_to_edit.save()
            
            log_action(
                request.user, 
                'USER_PASSWORD_CHANGE', 
                f'Senha alterada pelo admin para: {user_to_edit.full_name} ({user_to_edit.email})',
                request
            )
            
            messages.success(request, f'Senha do usuário {user_to_edit.full_name} alterada com sucesso!')
        except Exception as e:
            messages.error(request, f'Erro ao alterar senha: {str(e)}')
    
    return redirect('manage_users')


@login_required
def manage_cs_view(request):
    """Gerenciar Confianças C$"""
    if not request.user.can_manage_cs():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    from django.core.paginator import Paginator
    from django.db.models import Q
    
    # Obter parâmetros de filtro
    search_query = request.GET.get('search', '')
    sector_filter = request.GET.get('sector', '')
    
    # Filtrar usuários
    users_queryset = User.objects.all().select_related('sector')
    
    if search_query:
        users_queryset = users_queryset.filter(
            Q(first_name__icontains=search_query) |
            Q(last_name__icontains=search_query) |
            Q(email__icontains=search_query)
        )
    
    if sector_filter:
        users_queryset = users_queryset.filter(sector_id=sector_filter)
    
    # Ordenar por nome
    users_queryset = users_queryset.order_by('first_name', 'last_name')
    
    # Paginação
    paginator = Paginator(users_queryset, 25)  # 25 usuários por página
    page_number = request.GET.get('page')
    users = paginator.get_page(page_number)
    
    # Calcular total em circulação corretamente
    total_circulation = User.objects.aggregate(
        total=Sum('balance_cs')
    )['total'] or Decimal('0')
    
    # Calcular média por usuário
    user_count = User.objects.count()
    average_per_user = total_circulation / user_count if user_count > 0 else Decimal('0')
    
    # Obter setores para filtro
    sectors = Sector.objects.all().order_by('name')
    
    context = {
        'users': users,
        'user': request.user,
        'total_circulation': total_circulation,
        'average_per_user': average_per_user,
        'sectors': sectors,
        'search_query': search_query,
        'sector_filter': sector_filter,
    }
    return render(request, 'admin/manage_cs.html', context)


@login_required
def export_cs_excel(request):
    """Exportar dados de Confianças em Excel"""
    if not request.user.can_manage_cs():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    # Criar workbook
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Confianças C$"
    
    # Definir cabeçalhos
    headers = ['Nome', 'Email', 'Setor', 'Saldo C$']
    
    # Estilizar cabeçalhos
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_alignment = Alignment(horizontal="center", vertical="center")
    
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
    
    # Buscar dados dos usuários
    users = User.objects.all().select_related('sector').order_by('first_name', 'last_name')
    
    # Preencher dados
    for row, user in enumerate(users, 2):
        ws.cell(row=row, column=1, value=user.full_name)
        ws.cell(row=row, column=2, value=user.email)
        ws.cell(row=row, column=3, value=user.sector.name if user.sector else "Sem setor")
        ws.cell(row=row, column=4, value=float(user.balance_cs))
    
    # Ajustar largura das colunas
    for col in range(1, len(headers) + 1):
        column_letter = get_column_letter(col)
        max_length = 0
        for row in ws[column_letter]:
            try:
                if len(str(row.value)) > max_length:
                    max_length = len(str(row.value))
            except:
                pass
        adjusted_width = min(max_length + 2, 50)
        ws.column_dimensions[column_letter].width = adjusted_width
    
    # Adicionar linha de totais
    total_row = len(users) + 2
    ws.cell(row=total_row, column=1, value="TOTAL:")
    ws.cell(row=total_row, column=1).font = Font(bold=True)
    
    total_cs = sum(float(user.balance_cs) for user in users)
    ws.cell(row=total_row, column=4, value=total_cs)
    ws.cell(row=total_row, column=4).font = Font(bold=True)
    
    # Preparar response
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="confiancas_cs_{timezone.now().strftime("%Y%m%d_%H%M%S")}.xlsx"'
    
    # Salvar workbook na response
    wb.save(response)
    
    # Log da ação
    log_action(
        request.user,
        'CS_EXPORT',
        f'Exportação de dados de Confianças C$ realizada',
        request
    )
    
    return response


@login_required 
def add_cs_view(request, user_id):
    """Adicionar C$ para usuário"""
    if not request.user.can_manage_cs():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    target_user = get_object_or_404(User, id=user_id)
    
    if request.method == 'POST':
        amount = request.POST.get('amount')
        description = request.POST.get('description', '')
        expiration_date = request.POST.get('expiration_date', '')
        
        try:
            amount = float(amount)
            if amount <= 0:
                messages.error(request, 'Valor deve ser maior que zero.')
                return redirect('manage_cs')
            
            target_user.balance_cs += Decimal(str(amount))
            # Para créditos manuais, não adicionar diretamente ao saldo
            # A transação fica pendente até aprovação
            
            # Processar data de validade
            exp_date = None
            if expiration_date:
                from datetime import datetime
                try:
                    exp_date = datetime.strptime(expiration_date, '%Y-%m-%d').date()
                except ValueError:
                    pass
            
            # Registrar transação como pendente de aprovação
            from prizes.models import CSTransaction
            transaction = CSTransaction.objects.create(
                user=target_user,
                amount=amount,
                transaction_type='CREDIT',
                description=description or f'Adição manual de C$',
                status='PENDING',  # Transação fica pendente
                created_by=request.user,
                expiration_date=exp_date
            )
            
            log_action(
                request.user, 
                'CS_ADD_REQUEST', 
                f'Solicitado C$ {amount} para {target_user.full_name} (Aguardando aprovação)' + (f' - Validade: {exp_date}' if exp_date else ''),
                request
            )
            
            messages.success(request, f'Solicitação de C$ {amount} para {target_user.full_name} enviada para aprovação!')
            
        except ValueError:
            messages.error(request, 'Valor inválido.')
        except Exception as e:
            messages.error(request, f'Erro: {str(e)}')
    
    return redirect('manage_cs')


@login_required
def remove_cs_view(request, user_id):
    """Remover Confianças C$ (não precisa de aprovação)"""
    if not request.user.can_manage_cs():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        try:
            target_user = User.objects.get(id=user_id)
            amount = Decimal(request.POST.get('amount', '0'))
            description = request.POST.get('description', '')
            
            if amount <= 0:
                messages.error(request, 'Valor deve ser maior que zero.')
                return redirect('manage_cs')
            
            if target_user.balance_cs < amount:
                messages.error(request, f'Saldo insuficiente. Saldo atual: C$ {target_user.balance_cs}')
                return redirect('manage_cs')
            
            # Remover diretamente do saldo (sem aprovação)
            target_user.balance_cs -= amount
            target_user.save()
            
            # Registrar transação como concluída
            from prizes.models import CSTransaction
            transaction = CSTransaction.objects.create(
                user=target_user,
                amount=-amount,  # Valor negativo para indicar remoção
                transaction_type='DEBIT',
                description=description or f'Remoção manual de C$',
                status='COMPLETED',
                created_by=request.user
            )
            
            log_action(
                request.user, 
                'CS_REMOVE', 
                f'Removido C$ {amount} de {target_user.full_name}',
                request
            )
            
            messages.success(request, f'C$ {amount} removido com sucesso de {target_user.full_name}!')
            
        except User.DoesNotExist:
            messages.error(request, 'Usuário não encontrado.')
        except ValueError:
            messages.error(request, 'Valor inválido.')
        except Exception as e:
            messages.error(request, f'Erro: {str(e)}')
    
    return redirect('manage_cs')


@login_required
def import_cs_excel_view(request):
    """Importar planilha de confianças (com aprovação)"""
    if not request.user.can_manage_cs():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    if request.method == 'POST' and request.FILES.get('excel_file'):
        try:
            excel_file = request.FILES['excel_file']
            
            # Verificar se é um arquivo Excel
            if not excel_file.name.endswith(('.xlsx', '.xls')):
                messages.error(request, 'Por favor, envie um arquivo Excel (.xlsx ou .xls)')
                return redirect('manage_cs')
            
            # Ler o arquivo Excel
            wb = openpyxl.load_workbook(excel_file)
            ws = wb.active
            
            updates_requested = []
            errors = []
            
            # Pular o cabeçalho (linha 1)
            for row_num, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
                try:
                    if not any(row):  # Pular linhas vazias
                        continue
                        
                    # Esperado: Nome, Email, Setor, Saldo C$
                    if len(row) < 4:
                        errors.append(f'Linha {row_num}: Dados insuficientes')
                        continue
                        
                    nome, email, setor, novo_saldo = row[:4]
                    
                    if not email or not novo_saldo:
                        errors.append(f'Linha {row_num}: Email ou saldo não informado')
                        continue
                    
                    # Encontrar usuário pelo email
                    try:
                        user = User.objects.get(email=email)
                        novo_saldo = Decimal(str(novo_saldo))
                        diferenca = novo_saldo - user.balance_cs
                        
                        if diferenca != 0:
                            updates_requested.append({
                                'user': user,
                                'saldo_atual': user.balance_cs,
                                'novo_saldo': novo_saldo,
                                'diferenca': diferenca,
                                'linha': row_num
                            })
                            
                    except User.DoesNotExist:
                        errors.append(f'Linha {row_num}: Usuário com email {email} não encontrado')
                    except (ValueError, TypeError):
                        errors.append(f'Linha {row_num}: Saldo inválido ({novo_saldo})')
                        
                except Exception as e:
                    errors.append(f'Linha {row_num}: Erro ao processar ({str(e)})')
            
            if not updates_requested and not errors:
                messages.info(request, 'Nenhuma atualização necessária. Todos os saldos já estão corretos.')
                return redirect('manage_cs')
            
            if errors:
                error_msg = 'Erros encontrados:\n' + '\n'.join(errors[:10])  # Mostrar apenas 10 primeiros erros
                if len(errors) > 10:
                    error_msg += f'\n... e mais {len(errors) - 10} erros'
                messages.error(request, error_msg)
            
            if updates_requested:
                # Criar transações pendentes para as atualizações
                from prizes.models import CSTransaction
                
                for update in updates_requested:
                    user = update['user']
                    diferenca = update['diferenca']
                    
                    transaction_type = 'CREDIT' if diferenca > 0 else 'DEBIT'
                    
                    CSTransaction.objects.create(
                        user=user,
                        amount=abs(diferenca),
                        transaction_type=transaction_type,
                        description=f'Importação de planilha - Linha {update["linha"]} - Saldo: C$ {update["saldo_atual"]} → C$ {update["novo_saldo"]}',
                        status='PENDING',
                        created_by=request.user
                    )
                
                log_action(
                    request.user, 
                    'CS_IMPORT_REQUEST', 
                    f'Solicitada importação de planilha com {len(updates_requested)} atualizações',
                    request
                )
                
                messages.success(request, 
                    f'Planilha processada! {len(updates_requested)} atualizações solicitadas e enviadas para aprovação.')
            
        except Exception as e:
            messages.error(request, f'Erro ao processar planilha: {str(e)}')
    
    return redirect('manage_cs')


def _campos_vivo_do_setor(post):
    """CNPJ Vivo e Nome loja (Vivo), ligados ao ADABAS. Devolve (campos, erro)."""
    cnpj = re.sub(r'\D', '', post.get('cnpj_vivo', '') or '')
    if cnpj and len(cnpj) != 14:
        return None, 'CNPJ Vivo: informe os 14 números (ex.: 02.558.157/1140-95).'
    if cnpj:
        cnpj = f'{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}'
    nome = ' '.join((post.get('nome_loja_vivo', '') or '').split()).upper()[:120]
    return {'cnpj_vivo': cnpj, 'nome_loja_vivo': nome}, None


@login_required
def manage_sectors_view(request):
    """Gerenciar setores"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    sectors = Sector.objects.all()
    fotos = foto_setor.urls_ou_nada()
    for setor in sectors:
        setor.foto_url = fotos.get(setor.id, '')
    context = {
        'sectors': sectors,
        'foto_aceita': foto_setor.ACEITA,
        'user': request.user,
    }
    return render(request, 'admin/sectors.html', context)


@login_required
@require_POST
def foto_sector_view(request, sector_id):
    """Envia, troca ou tira a foto do setor, sem sair da tela."""
    if not request.user.can_manage_users():
        return JsonResponse({'ok': False, 'erro': 'Você não tem permissão para mudar a foto do setor.'}, status=403)
    setor = get_object_or_404(Sector, id=sector_id)
    if request.POST.get('remover') == '1':
        if foto_setor.remover(setor):
            log_action(request.user, 'SECTOR_EDIT', f'Foto do setor removida: {setor.name}', request)
        return JsonResponse({'ok': True, 'url': ''})
    arquivo = request.FILES.get('foto')
    if not arquivo:
        return JsonResponse({'ok': False, 'erro': 'Escolha uma foto.'}, status=400)
    try:
        jpeg = foto_setor.preparar(arquivo)
    except foto_setor.FotoInvalida as exc:
        return JsonResponse({'ok': False, 'erro': str(exc)}, status=400)
    try:
        foto = foto_setor.guardar(setor, jpeg, request.user)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception('A foto do setor %s não foi guardada', setor.id)
        return JsonResponse({'ok': False, 'erro': 'Não deu para guardar a foto agora. Tente de novo.'}, status=502)
    log_action(request.user, 'SECTOR_EDIT', f'Foto do setor enviada: {setor.name}', request)
    return JsonResponse({'ok': True, 'url': foto.arquivo.url})


@login_required
def create_sector_view(request):
    """Criar novo setor"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        adabas = request.POST.get('adabas', '').strip()
        vivo, erro_vivo = _campos_vivo_do_setor(request.POST)

        try:
            jpeg = foto_setor.preparar(request.FILES['foto']) if request.FILES.get('foto') else None
            if erro_vivo:
                messages.error(request, erro_vivo)
            elif Sector.objects.filter(name=name).exists():
                messages.error(request, 'Setor com este nome já existe.')
            else:
                sector = Sector.objects.create(
                    name=name,
                    description=description,
                    adabas=adabas,
                    **vivo
                )
                
                if jpeg:
                    try:
                        foto_setor.guardar(sector, jpeg, request.user)
                    except Exception:  # noqa: BLE001 — o setor já existe; a foto entra depois pela lista
                        logging.getLogger(__name__).exception('A foto do setor %s não foi guardada', sector.id)
                        messages.warning(request, 'O setor foi criado, mas a foto não foi guardada. Envie de novo na lista.')

                log_action(
                    request.user, 
                    'SECTOR_CREATE', 
                    f'Setor criado: {sector.name}',
                    request
                )
                
                messages.success(request, f'Setor {sector.name} criado com sucesso!')
                return redirect('manage_sectors')
                
        except foto_setor.FotoInvalida as e:
            messages.error(request, str(e))
        except Exception as e:
            messages.error(request, f'Erro ao criar setor: {str(e)}')
    
    context = {
        'foto_aceita': foto_setor.ACEITA,
        'user': request.user,
    }
    return render(request, 'admin/create_sector.html', context)


@login_required
def edit_sector_view(request, sector_id):
    """Editar setor"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    sector = get_object_or_404(Sector, id=sector_id)
    
    if request.method == 'POST':
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        adabas = request.POST.get('adabas', '').strip()
        vivo, erro_vivo = _campos_vivo_do_setor(request.POST)

        try:
            if erro_vivo:
                messages.error(request, erro_vivo)
            elif Sector.objects.filter(name=name).exclude(id=sector_id).exists():
                messages.error(request, 'Setor com este nome já existe.')
            else:
                old_name = sector.name
                sector.name = name
                sector.description = description
                sector.adabas = adabas
                sector.cnpj_vivo = vivo['cnpj_vivo']
                sector.nome_loja_vivo = vivo['nome_loja_vivo']
                sector.save()
                
                log_action(
                    request.user, 
                    'SECTOR_EDIT', 
                    f'Setor editado: {old_name} → {sector.name}',
                    request
                )
                
                messages.success(request, f'Setor {sector.name} atualizado com sucesso!')
                return redirect('manage_sectors')
                
        except Exception as e:
            messages.error(request, f'Erro ao editar setor: {str(e)}')
    
    sector.foto_url = foto_setor.urls_ou_nada([sector.id]).get(sector.id, '')
    context = {
        'sector': sector,
        'foto_aceita': foto_setor.ACEITA,
        'user': request.user,
    }
    return render(request, 'admin/edit_sector.html', context)


@login_required
def delete_sector_view(request, sector_id):
    """Deletar setor"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    sector = get_object_or_404(Sector, id=sector_id)
    
    if request.method == 'POST':
        # Verificar se há usuários usando este setor
        users_count = User.objects.filter(sector=sector).count()
        if users_count > 0:
            messages.error(request, f'Não é possível deletar o setor "{sector.name}" pois há {users_count} usuários vinculados a ele.')
            return redirect('manage_sectors')
        
        sector_name = sector.name
        sector.delete()
        
        log_action(
            request.user,
            'SECTOR_DELETE',
            f'Setor deletado: {sector_name}',
            request
        )
        
        messages.success(request, f'Setor "{sector_name}" deletado com sucesso!')
        return redirect('manage_sectors')
    
    # Contar usuários vinculados
    users_count = User.objects.filter(sector=sector).count()
    
    context = {
        'sector': sector,
        'users_count': users_count,
        'user': request.user,
    }
    return render(request, 'admin/delete_sector.html', context)


@login_required
def manage_categories_view(request):
    """Gerenciar categorias"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    from tickets.models import Category
    categories = Category.objects.all().select_related('sector')
    
    # Filtro por setor
    sector_filter = request.GET.get('sector', '')
    if sector_filter:
        try:
            sector_id = int(sector_filter)
            categories = categories.filter(sector_id=sector_id)
        except (ValueError, TypeError):
            pass
    
    # Busca por nome
    search = request.GET.get('search', '')
    if search:
        categories = categories.filter(name__icontains=search)
    
    context = {
        'categories': categories,
        'sectors': Sector.objects.all(),
        'sector_filter': sector_filter,
        'search': search,
        'user': request.user,
    }
    return render(request, 'admin/categories.html', context)


@login_required
def create_category_view(request):
    """Criar nova categoria"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        name = request.POST.get('name')
        sector_id = request.POST.get('sector')
        default_description = request.POST.get('default_description', '')
        webhook_url = request.POST.get('webhook_url', '')
        requires_approval = request.POST.get('requires_approval') == 'on'
        default_solution_time_hours = request.POST.get('default_solution_time_hours', 24)
        
        try:
            sector = get_object_or_404(Sector, id=sector_id)
            
            # Validar tempo de solução
            try:
                default_solution_time_hours = int(default_solution_time_hours)
                if default_solution_time_hours <= 0:
                    default_solution_time_hours = 24
            except (ValueError, TypeError):
                default_solution_time_hours = 24
            
            from tickets.models import Category
            if Category.objects.filter(name=name, sector=sector).exists():
                messages.error(request, 'Categoria com este nome já existe neste setor.')
            else:
                category = Category.objects.create(
                    name=name,
                    sector=sector,
                    default_description=default_description,
                    webhook_url=webhook_url,
                    requires_approval=requires_approval,
                    default_solution_time_hours=default_solution_time_hours
                )
                
                log_action(
                    request.user, 
                    'CATEGORY_CREATE', 
                    f'Categoria criada: {category.name} - {category.sector.name}',
                    request
                )
                
                messages.success(request, f'Categoria {category.name} criada com sucesso!')
                return redirect('manage_categories')
                
        except Exception as e:
            messages.error(request, f'Erro ao criar categoria: {str(e)}')
    
    context = {
        'sectors': Sector.objects.all(),
        'user': request.user,
    }
    return render(request, 'admin/create_category.html', context)


@login_required
def edit_category_view(request, category_id):
    """Editar categoria"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    from tickets.models import Category
    category = get_object_or_404(Category, id=category_id)
    
    if request.method == 'POST':
        name = request.POST.get('name')
        sector_id = request.POST.get('sector')
        default_description = request.POST.get('default_description', '')
        webhook_url = request.POST.get('webhook_url', '')
        requires_approval = request.POST.get('requires_approval') == 'on'
        is_active = request.POST.get('is_active') == 'on'
        default_solution_time_hours = request.POST.get('default_solution_time_hours', 24)
        
        try:
            sector = get_object_or_404(Sector, id=sector_id)
            
            # Validar tempo de solução
            try:
                default_solution_time_hours = int(default_solution_time_hours)
                if default_solution_time_hours <= 0:
                    default_solution_time_hours = 24
            except (ValueError, TypeError):
                default_solution_time_hours = 24
            
            # Verificar se já existe uma categoria com o mesmo nome no setor (excluindo a atual)
            if Category.objects.filter(name=name, sector=sector).exclude(id=category_id).exists():
                messages.error(request, 'Categoria com este nome já existe neste setor.')
            else:
                category.name = name
                category.sector = sector
                category.default_description = default_description
                category.webhook_url = webhook_url
                category.requires_approval = requires_approval
                category.is_active = is_active
                category.default_solution_time_hours = default_solution_time_hours
                category.save()
                
                log_action(
                    request.user, 
                    'CATEGORY_UPDATE', 
                    f'Categoria atualizada: {category.name} - {category.sector.name}',
                    request
                )
                
                messages.success(request, f'Categoria {category.name} atualizada com sucesso!')
                return redirect('manage_categories')
                
        except Exception as e:
            messages.error(request, f'Erro ao atualizar categoria: {str(e)}')
    
    context = {
        'category': category,
        'sectors': Sector.objects.all(),
        'user': request.user,
    }
    return render(request, 'admin/edit_category.html', context)


@login_required
def delete_category_view(request, category_id):
    """Deletar categoria"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    from tickets.models import Category
    category = get_object_or_404(Category, id=category_id)
    
    if request.method == 'POST':
        # Verificar se há chamados associados a esta categoria
        if category.ticket_set.exists():
            messages.error(request, 'Não é possível excluir esta categoria pois existem chamados associados a ela.')
            return redirect('manage_categories')
        
        category_name = category.name
        category.delete()
        
        log_action(
            request.user, 
            'CATEGORY_DELETE', 
            f'Categoria excluída: {category_name}',
            request
        )
        
        messages.success(request, f'Categoria {category_name} excluída com sucesso!')
        return redirect('manage_categories')
    
    context = {
        'category': category,
        'user': request.user,
    }
    return render(request, 'admin/delete_category.html', context)


class UserViewSet(viewsets.ModelViewSet):
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        user = self.request.user
        if user.hierarchy == 'SUPERADMIN':
            return User.objects.all()
        elif user.hierarchy in ['ADMINISTRATIVO', 'SUPERVISOR']:
            return User.objects.filter(sector=user.sector)
        else:
            return User.objects.filter(id=user.id)
    
    @action(detail=True, methods=['post'])
    def update_balance(self, request, pk=None):
        user = self.get_object()
        target_user = request.user
        
        if not target_user.can_manage_cs():
            return Response(
                {'error': 'Você não tem permissão para alterar saldo C$'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        amount = request.data.get('amount')
        operation = request.data.get('operation')  # 'add' or 'subtract'
        description = request.data.get('description', '')
        
        if not amount or not operation:
            return Response(
                {'error': 'Campos obrigatórios: amount, operation'}, 
                status=status.HTTP_400_BAD_REQUEST
            )
        
        try:
            amount = float(amount)
            if operation == 'add':
                user.balance_cs += amount
            elif operation == 'subtract':
                user.balance_cs -= amount
            else:
                return Response(
                    {'error': 'Operação inválida'}, 
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            # Para débitos e ajustes, ainda aplicamos diretamente
            # Para créditos, deixamos pendente de aprovação
            transaction_status = 'APPROVED'  # Padrão para débitos e ajustes
            
            if operation == 'add':
                # Créditos ficam pendentes de aprovação - reverter a mudança no saldo
                user.balance_cs -= amount  # Desfaz a adição
                transaction_status = 'PENDING'
            
            user.save()
            
            # Registrar transação
            from prizes.models import CSTransaction
            transaction = CSTransaction.objects.create(
                user=user,
                amount=amount if operation == 'add' else amount,
                transaction_type='CREDIT' if operation == 'add' else 'DEBIT',
                description=description or f'Ajuste manual - {operation}',
                status=transaction_status,
                created_by=target_user
            )
            
            if operation == 'add':
                message = f'Solicitação de C$ {amount} para {user.full_name} enviada para aprovação'
                action = 'CS_ADD_REQUEST'
            else:
                message = f'C$ {amount} removido de {user.full_name}'
                action = 'CS_DEBIT'
            
            log_action(
                target_user, 
                action, 
                message,
                request
            )
            
            return Response({'message': 'Operação realizada com sucesso' if operation != 'add' else 'Solicitação enviada para aprovação'})
            
        except ValueError:
            return Response(
                {'error': 'Valor inválido'}, 
                status=status.HTTP_400_BAD_REQUEST
            )


class SectorViewSet(viewsets.ModelViewSet):
    queryset = Sector.objects.all()
    serializer_class = SectorSerializer
    permission_classes = [IsAuthenticated]


# ViewSets públicos (sem autenticação) para produção
class PublicUserViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet público apenas para leitura de usuários"""
    queryset = User.objects.filter(is_active=True)
    serializer_class = UserSerializer
    permission_classes = []  # Sem autenticação
    
    def get_queryset(self):
        """Limitar campos expostos publicamente"""
        return User.objects.filter(is_active=True).values(
            'id', 'username', 'first_name', 'last_name', 'email', 'hierarchy'
        )


class PublicSectorViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet público apenas para leitura de setores"""
    queryset = Sector.objects.all()
    serializer_class = SectorSerializer
    permission_classes = []  # Sem autenticação


@login_required
def manage_webhooks_view(request):
    """Gerenciar webhooks"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    from tickets.models import Webhook
    webhooks = Webhook.objects.all()
    
    context = {
        'webhooks': webhooks,
        'user': request.user,
    }
    return render(request, 'admin/webhooks.html', context)


def _normalize_commission_user_name(value):
    import unicodedata

    raw = str(value or '').strip().upper()
    raw = unicodedata.normalize('NFD', raw)
    without_accents = ''.join(ch for ch in raw if unicodedata.category(ch) != 'Mn')
    return ' '.join(without_accents.split())


def _snapshot_commission_users_for_reference(version_obj, updated_by):
    """Salva snapshot completo dos usuários por referência (mês/ano)."""
    from users.commission_views import fetch_all_users_from_sheet, SHEET_CN, SHEET_GERENTE, SHEET_COORDENADOR
    from users.models import CommissionUserReferenceHistory

    sheet_role_map = {
        SHEET_CN: 'cn',
        SHEET_GERENTE: 'gerente',
        SHEET_COORDENADOR: 'coordenador',
    }

    active_users = User.objects.filter(is_active=True)
    user_name_index = {}
    for db_user in active_users:
        normalized = _normalize_commission_user_name(db_user.get_full_name())
        if normalized and normalized not in user_name_index:
            user_name_index[normalized] = db_user.id

    history_rows = []
    for sheet_name, role in sheet_role_map.items():
        sheet_result = fetch_all_users_from_sheet(sheet_name, excel_url=version_obj.excel_comissao_url)
        if not sheet_result.get('success'):
            error_message = sheet_result.get('error') or f'Falha ao ler a sheet {sheet_name}'
            raise ValueError(error_message)

        for entry in sheet_result.get('users', []):
            user_name = str(entry.get('nome') or '').strip()
            if not user_name:
                continue
            normalized_name = _normalize_commission_user_name(user_name)
            history_rows.append(
                CommissionUserReferenceHistory(
                    year=version_obj.year,
                    month=version_obj.month,
                    user_name=user_name,
                    user_id=user_name_index.get(normalized_name),
                    role=role,
                    sheet_name=sheet_name,
                    source_version=version_obj,
                    row_data=entry.get('data') or {},
                    updated_by=updated_by,
                )
            )

    CommissionUserReferenceHistory.objects.filter(
        year=version_obj.year,
        month=version_obj.month,
    ).delete()

    if history_rows:
        CommissionUserReferenceHistory.objects.bulk_create(history_rows, batch_size=500)

    return len(history_rows)


@login_required
def system_config_view(request):
    """Gerenciar configurações do sistema (links das planilhas Excel)"""
    from users.models import SystemConfig, CommissionSpreadsheetVersion
    from users.commission_liberacao import PUBLICOS, versoes_para_tela
    
    # Apenas superadmin pode acessar
    if request.user.hierarchy != 'SUPERADMIN':
        messages.error(request, 'Apenas Superadmin pode acessar as configurações do sistema.')
        return redirect('dashboard')
    
    config = SystemConfig.get_config()
    display_ref_year, display_ref_month = config.get_display_reference_month_year(base_date=timezone.now())

    display_ref_phase = config.get_display_reference_phase()
    # A versão que os usuários veem por padrão: mês/ano + fase. Sem fase
    # escolhida, a Pós (versão fechada) ganha — a mesma regra do /users/commission.
    versoes_do_mes = list(CommissionSpreadsheetVersion.objects.filter(
        year=display_ref_year, month=display_ref_month))
    active_version = (
        next((v for v in versoes_do_mes if v.contestacao_phase == display_ref_phase), None)
        or next((v for v in versoes_do_mes if v.contestacao_phase == 'pos'), None)
        or (versoes_do_mes[0] if versoes_do_mes else None)
    )
    commission_versions = CommissionSpreadsheetVersion.objects.select_related(
        'updated_by', 'released_by').all()

    available_references = list(
        CommissionSpreadsheetVersion.objects.values('year', 'month').order_by('-year', '-month')
    )
    available_year_choices = sorted({item['year'] for item in available_references}, reverse=True)
    available_month_choices = sorted({item['month'] for item in available_references})
    
    if request.method == 'POST':
        selected_month = request.POST.get('version_month', '').strip()
        selected_year = request.POST.get('version_year', '').strip()
        display_month = request.POST.get('display_reference_month', '').strip()
        display_year = request.POST.get('display_reference_year', '').strip()
        display_phase = request.POST.get('display_reference_phase', '').strip()
        # A tela nova manda o padrão de exibição num campo só: "AAAA-MM-fase".
        display_ref = request.POST.get('display_ref', '').strip()
        if display_ref:
            partes = display_ref.split('-')
            if len(partes) == 3:
                display_year, display_month, display_phase = partes
        if display_phase not in ('antes', 'pos'):
            display_phase = ''

        try:
            selected_month_int = int(selected_month)
            selected_year_int = int(selected_year)
        except (TypeError, ValueError):
            messages.error(request, 'Informe mês e ano válidos para a versão do comissionamento.')
            return redirect('system_config')

        if selected_month_int < 1 or selected_month_int > 12:
            messages.error(request, 'Mês inválido. Use um valor entre 1 e 12.')
            return redirect('system_config')

        if (display_month and not display_year) or (display_year and not display_month):
            messages.error(request, 'Informe mês e ano de exibição juntos.')
            return redirect('system_config')

        if display_month and display_year:
            try:
                display_month_int = int(display_month)
                display_year_int = int(display_year)
            except (TypeError, ValueError):
                messages.error(request, 'Mês e ano de exibição inválidos.')
                return redirect('system_config')
        else:
            display_month_int = selected_month_int
            display_year_int = selected_year_int

        if display_month_int < 1 or display_month_int > 12:
            messages.error(request, 'Mês de exibição inválido. Use um valor entre 1 e 12.')
            return redirect('system_config')

        selected_phase_post = request.POST.get('contestacao_phase', 'pos').strip()
        if selected_phase_post not in ('antes', 'pos'):
            selected_phase_post = 'pos'
        display_matches_selected_version = (
            display_year_int == selected_year_int and display_month_int == selected_month_int
            and display_phase in ('', selected_phase_post)
        )
        display_versions = CommissionSpreadsheetVersion.objects.filter(
            year=display_year_int,
            month=display_month_int,
        )
        if display_phase:
            display_versions = display_versions.filter(contestacao_phase=display_phase)
        display_version_exists = display_versions.exists()
        if not (display_matches_selected_version or display_version_exists):
            messages.error(request, 'Selecione mês e ano de exibição já disponíveis no histórico de versões.')
            return redirect('system_config')

        commission_urls = {
            'excel_comissao_url': request.POST.get('excel_comissao_url', '').strip(),
            'excel_vendas_url': request.POST.get('excel_vendas_url', '').strip(),
            'excel_base_pagamento_url': request.POST.get('excel_base_pagamento_url', '').strip(),
            'excel_base_exclusao_url': request.POST.get('excel_base_exclusao_url', '').strip(),
        }

        if not all(commission_urls.values()):
            messages.error(request, 'Preencha todas as URLs de comissionamento para salvar a versão.')
            return redirect('system_config')

        try:
            with transaction.atomic():
                # Contestation phase selection (antes/pos)
                selected_phase = request.POST.get('contestacao_phase', 'pos').strip()
                if selected_phase not in ('antes', 'pos'):
                    selected_phase = 'pos'

                version_obj, created = CommissionSpreadsheetVersion.objects.update_or_create(
                    year=selected_year_int,
                    month=selected_month_int,
                    contestacao_phase=selected_phase,
                    defaults={
                        **commission_urls,
                        'updated_by': request.user,
                        # Toda alteração volta para rascunho: só vai ao ar quando
                        # liberada explicitamente em "Liberar Comissionamento".
                        'status': CommissionSpreadsheetVersion.STATUS_DRAFT,
                        'released_by': None,
                        'released_at': None,
                    }
                )

                # Mantém estes campos como fallback para instalações sem versão cadastrada.
                config.excel_comissao_url = commission_urls['excel_comissao_url']
                config.excel_vendas_url = commission_urls['excel_vendas_url']
                config.excel_base_pagamento_url = commission_urls['excel_base_pagamento_url']
                config.excel_base_exclusao_url = commission_urls['excel_base_exclusao_url']
                config.excel_contestacao_base_exclusao_url = request.POST.get('excel_contestacao_base_exclusao_url', '').strip()
                config.excel_contestacao_base_pagamento_url = request.POST.get('excel_contestacao_base_pagamento_url', '').strip()
                config.display_reference_month = display_month_int
                config.display_reference_year = display_year_int
                config.display_reference_phase = display_phase
                config.updated_by = request.user
                config.save()

                snapshot_count = _snapshot_commission_users_for_reference(version_obj, request.user)
        except ValueError as exc:
            messages.error(request, f'Erro ao salvar histórico completo dos usuários: {exc}')
            return redirect('system_config')
        
        # Limpa o cache das planilhas e dos dados já lidos: é o que o antigo
        # botão "Limpar Cache" fazia, e por isso ele saiu da tela.
        from users.commission_config import limpar_cache_comissionamento
        limpar_cache_comissionamento()

        operation = 'atualizada' if not created else 'criada'
        fases = dict(CommissionSpreadsheetVersion.CONTESTACAO_PHASE_CHOICES)
        fase_exibicao = f' · {fases[display_phase]}' if display_phase else ''
        messages.success(
            request,
            (
                f'Versão {selected_month_int:02d}/{selected_year_int} ({fases[selected_phase]}) {operation} como RASCUNHO. '
                f'Padrão de exibição definido para {display_month_int:02d}/{display_year_int}{fase_exibicao}. '
                f'Histórico salvo para {snapshot_count} usuários. O cache foi limpo. '
                f'A versão só ficará visível para os usuários após clicar em "Liberar Comissionamento".'
            )
        )
        return redirect(f"{reverse('system_config')}?versao={version_obj.pk}")

    # A versão aberta no formulário: a que acabou de ser salva (?versao=) ou a
    # que está em exibição. Trocar mês/ano/fase na tela carrega as outras sem
    # recarregar (os dados de todas vão para o JavaScript em `versoes_json`).
    editing_version = None
    versao_pedida = request.GET.get('versao', '')
    if versao_pedida.isdigit():
        editing_version = commission_versions.filter(pk=int(versao_pedida)).first()
    editing_version = editing_version or active_version

    if editing_version:
        commission_form = {
            'excel_comissao_url': editing_version.excel_comissao_url,
            'excel_vendas_url': editing_version.excel_vendas_url,
            'excel_base_pagamento_url': editing_version.excel_base_pagamento_url,
            'excel_base_exclusao_url': editing_version.excel_base_exclusao_url,
            'version_month': editing_version.month,
            'version_year': editing_version.year,
            'version_phase': getattr(editing_version, 'contestacao_phase', 'pos'),
            'display_reference_month': config.display_reference_month or editing_version.month,
            'display_reference_year': config.display_reference_year or editing_version.year,
        }
    else:
        commission_form = {
            'excel_comissao_url': config.excel_comissao_url,
            'excel_vendas_url': config.excel_vendas_url,
            'excel_base_pagamento_url': config.excel_base_pagamento_url,
            'excel_base_exclusao_url': config.excel_base_exclusao_url,
            'version_month': display_ref_month,
            'version_year': display_ref_year,
            'version_phase': 'pos',
            'display_reference_month': config.display_reference_month or display_ref_month,
            'display_reference_year': config.display_reference_year or display_ref_year,
        }

    meses_map = {
        1: 'Janeiro', 2: 'Fevereiro', 3: 'Março', 4: 'Abril',
        5: 'Maio', 6: 'Junho', 7: 'Julho', 8: 'Agosto',
        9: 'Setembro', 10: 'Outubro', 11: 'Novembro', 12: 'Dezembro',
    }

    display_month_choices = [
        (month_value, meses_map[month_value])
        for month_value in available_month_choices
        if month_value in meses_map
    ]
    if not display_month_choices:
        display_month_choices = [(display_ref_month, meses_map.get(display_ref_month, str(display_ref_month)))]

    if not available_year_choices:
        available_year_choices = [display_ref_year]
    
    from users.models import CommissionMonthlyTotal
    synced_totals = list(
        CommissionMonthlyTotal.objects.filter(
            year=display_ref_year, month=display_ref_month
        ).order_by('person_name')
    )
    synced_last = CommissionMonthlyTotal.objects.filter(
        year=display_ref_year, month=display_ref_month
    ).order_by('-synced_at').first()

    # Tudo que a tela precisa para reagir sem recarregar: as versões (com os
    # links) e o padrão de exibição atual.
    publicos = dict(PUBLICOS)
    versoes_json = [{
        'id': v.id, 'year': v.year, 'month': v.month, 'phase': v.contestacao_phase or 'pos',
        'status': v.status,
        'liberado_para': publicos.get(getattr(v, 'liberado_para', ''), ''),
        'excel_comissao_url': v.excel_comissao_url, 'excel_vendas_url': v.excel_vendas_url,
        'excel_base_pagamento_url': v.excel_base_pagamento_url,
        'excel_base_exclusao_url': v.excel_base_exclusao_url,
        'updated_at': timezone.localtime(v.updated_at).strftime('%d/%m/%Y %H:%M') if v.updated_at else '',
        'updated_by': (v.updated_by.get_full_name() if v.updated_by else ''),
    } for v in commission_versions]
    exibicao_atual = {
        'year': display_ref_year, 'month': display_ref_month,
        'phase': display_ref_phase or (active_version.contestacao_phase if active_version else 'pos'),
    }

    context = {
        'config': config,
        'commission_form': commission_form,
        'editing_version': editing_version,
        'versoes_json': versoes_json,
        'exibicao_atual': exibicao_atual,
        'display_ref_phase': display_ref_phase,
        'commission_versions': commission_versions,
        'active_version': active_version,
        'reference_month': display_ref_month,
        'reference_year': display_ref_year,
        'synced_totals': synced_totals,
        'synced_totals_count': len(synced_totals),
        'synced_last': synced_last,
        'month_choices': [
            (1, 'Janeiro'), (2, 'Fevereiro'), (3, 'Março'), (4, 'Abril'),
            (5, 'Maio'), (6, 'Junho'), (7, 'Julho'), (8, 'Agosto'),
            (9, 'Setembro'), (10, 'Outubro'), (11, 'Novembro'), (12, 'Dezembro'),
        ],
        'year_choices': list(range(display_ref_year - 3, display_ref_year + 3)),
        'display_month_choices': display_month_choices,
        'display_year_choices': available_year_choices,
        'user': request.user,
        'draft_versions': commission_versions.filter(status=CommissionSpreadsheetVersion.STATUS_DRAFT),
        # Liberação por versão (card "Visões do Comissionamento").
        'commission_versoes_liberacao': versoes_para_tela(),
        'commission_publicos': PUBLICOS,
    }
    # O material "como funciona o comissionamento", que vira botão nas telas
    # do módulo. Nunca derruba esta tela: enquanto a migration não roda nos
    # outros servidores, `vigente()` devolve None.
    from users.models import InformativoComissao
    context['informativo'] = InformativoComissao.vigente()

    return render(request, 'admin/system_config.html', context)


@login_required
@require_POST
def previa_planilha_view(request):
    """Pré-visualização de um link de planilha: abas, cabeçalho e primeiras linhas."""
    from users.commission_config import previa_planilha

    if request.user.hierarchy != 'SUPERADMIN' and not request.user.is_superuser:
        return JsonResponse({'ok': False, 'erro': 'Apenas Superadmin.'}, status=403)
    return JsonResponse(previa_planilha(request.POST.get('url', ''), request.POST.get('tipo', '')))


@login_required
def informativo_comissao_view(request):
    """Publica (ou tira do ar) o informativo do comissionamento.

    Aceita arquivo — PDF, imagem ou vídeo — ou um link, porque a explicação
    muitas vezes já existe num vídeo gravado. Mandando os dois, o arquivo
    manda: foi o que a pessoa acabou de subir.
    """
    from users.models import InformativoComissao
    from users.templatetags.comissao_tags import limpar_cache

    if request.user.hierarchy != 'SUPERADMIN' and not request.user.is_superuser:
        messages.error(request, 'Apenas Superadmin pode mexer no informativo.')
        return redirect('dashboard')
    if request.method != 'POST':
        return redirect('system_config')

    if (request.POST.get('acao') or '') == 'remover':
        InformativoComissao.objects.filter(ativo=True).update(ativo=False)
        limpar_cache()
        messages.success(request, 'Informativo tirado do ar.')
        return redirect('system_config')

    arquivo = request.FILES.get('arquivo')
    link = (request.POST.get('link') or '').strip()
    if not arquivo and not link:
        messages.error(request, 'Suba um arquivo ou informe um link.')
        return redirect('system_config')

    if arquivo:
        nome = (arquivo.name or '').lower()
        if nome.endswith('.pdf'):
            tipo = InformativoComissao.Tipo.PDF
        elif nome.rsplit('.', 1)[-1] in ('png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp'):
            tipo = InformativoComissao.Tipo.IMAGEM
        else:
            tipo = InformativoComissao.Tipo.VIDEO
    else:
        tipo = InformativoComissao.Tipo.LINK

    # Um informativo no ar por vez: o anterior fica guardado, desligado.
    InformativoComissao.objects.filter(ativo=True).update(ativo=False)
    novo = InformativoComissao(
        titulo=(request.POST.get('titulo') or '').strip()[:120] or 'Como funciona o Comissionamento?',
        descricao=(request.POST.get('descricao') or '').strip()[:240],
        link='' if arquivo else link,
        tipo=tipo, ativo=True, atualizado_por=request.user,
    )
    if arquivo:
        novo.arquivo = arquivo
    novo.save()
    limpar_cache()
    messages.success(request, 'Informativo publicado — já aparece no comissionamento.')
    return redirect('system_config')


@login_required
@require_POST
def commission_visoes_config_view(request):
    """Salva quem enxerga cada versão (mês/ano + fase) do comissionamento.

    Rota separada (como a liberação e a sincronização) para não misturar com o
    formulário das planilhas: salvar um card não pode mexer no outro.
    """
    from users.commission_liberacao import salvar_liberacoes

    if request.user.hierarchy != 'SUPERADMIN':
        messages.error(request, 'Apenas Superadmin pode liberar as versões do comissionamento.')
        return redirect('dashboard')

    alteradas = salvar_liberacoes(request.POST, usuario=request.user)
    if alteradas:
        messages.success(request, f'Liberação atualizada em {alteradas} versão(ões).')
    else:
        messages.info(request, 'Nenhuma liberação foi alterada.')
    return redirect('system_config')


@login_required
@require_POST
def release_commission_view(request):
    """Libera (publica) uma versão de comissionamento que está em rascunho.

    Apenas superadmins têm acesso. Enquanto a versão estiver em rascunho ela
    fica visível somente nesta tela; ao ser liberada passa a valer para todos
    os usuários."""
    from users.models import CommissionSpreadsheetVersion

    if request.user.hierarchy != 'SUPERADMIN':
        messages.error(request, 'Apenas Superadmin pode liberar o comissionamento.')
        return redirect('dashboard')

    version_id = request.POST.get('version_id')
    version = CommissionSpreadsheetVersion.objects.filter(pk=version_id).first()
    if not version:
        messages.error(request, 'Versão de comissionamento não encontrada.')
        return redirect('system_config')

    if version.status == CommissionSpreadsheetVersion.STATUS_RELEASED:
        messages.info(request, f'A versão {version.month:02d}/{version.year} já está liberada.')
        return redirect('system_config')

    version.status = CommissionSpreadsheetVersion.STATUS_RELEASED
    version.released_by = request.user
    version.released_at = timezone.now()
    version.save(update_fields=['status', 'released_by', 'released_at'])

    # Limpa o cache para que a versão liberada passe a valer imediatamente.
    from django.core.cache import cache
    cache.delete_many([
        'comissao_REMUNERAÇÃO CN_file_content',
        'comissao_REMUNERAÇÃO GERENTE_file_content',
        'base_pagamento_file_content',
        'base_exclusao_file_content',
        'contestacao_base_exclusao_content',
        'vendas_file_content',
    ])

    messages.success(
        request,
        f'Comissionamento {version.month:02d}/{version.year} liberado com sucesso. '
        f'Agora está visível para todos os usuários.'
    )
    return redirect('system_config')


def _extract_remuneracao_final(role, row_data):
    """Extrai o valor de remuneração final de uma linha (dict) da planilha."""
    row_data = row_data or {}

    def _to_decimal(value):
        if value is None or value == '':
            return None
        try:
            return Decimal(str(value).replace('R$', '').replace(' ', '').replace(',', '.'))
        except Exception:
            return None

    # Chaves conhecidas por papel
    candidate_keys = [
        'REMUNERACAO_FINAL_TOTAL', 'REMUNERACAO_FINAL', 'REMUNERAÇÃO_FINAL',
        ' REMUNERAÇÃO FINAL COO/SNP', 'REMUNERAÇÃO FINAL COO/SNP',
        'REMUNERAÇÃO FINAL', 'REMUNERACAO FINAL',
    ]
    for key in candidate_keys:
        if key in row_data:
            val = _to_decimal(row_data.get(key))
            if val is not None:
                return val

    # Fallback: qualquer coluna que contenha REMUNERA + FINAL
    for col, value in row_data.items():
        col_up = str(col).upper().replace('Ç', 'C').replace('Ã', 'A')
        if 'REMUNERA' in col_up and 'FINAL' in col_up:
            val = _to_decimal(value)
            if val is not None:
                return val

    return Decimal('0.00')


@login_required
@require_POST
def sync_commission_table_view(request):
    """Sincroniza a tabela de totais de comissionamento (nome, mês, ano, valor).

    Lê as planilhas de comissionamento do mês de referência e grava o valor total
    que cada pessoa receberá em CommissionMonthlyTotal. Para usuários do grupo
    'A PARTE', grava o valor calculado pelo modelo de comissionamento à parte.
    """
    from users.models import (
        SystemConfig, CommissionSpreadsheetVersion, CommissionMonthlyTotal,
        AParteCommissionConfig,
    )
    from users.commission_views import (
        fetch_all_users_from_sheet, get_excel_urls,
        SHEET_CN, SHEET_GERENTE, SHEET_COORDENADOR,
    )

    if request.user.hierarchy != 'SUPERADMIN':
        messages.error(request, 'Apenas Superadmin pode sincronizar a tabela.')
        return redirect('dashboard')

    config = SystemConfig.get_config()
    default_year, default_month = config.get_display_reference_month_year(base_date=timezone.now())
    try:
        ref_month = int(request.POST.get('month') or default_month)
        ref_year = int(request.POST.get('year') or default_year)
    except (TypeError, ValueError):
        ref_month, ref_year = default_month, default_year

    urls = get_excel_urls(ref_year, ref_month)
    version = CommissionSpreadsheetVersion.objects.filter(year=ref_year, month=ref_month).first()

    sheet_role_map = {
        SHEET_CN: 'cn',
        SHEET_GERENTE: 'gerente',
        SHEET_COORDENADOR: 'coordenador',
    }

    # Usuários "A parte": calculados pelo modelo próprio (não pela sheet).
    aparte_names = set()
    rows_by_key = {}  # (person_name_norm, role) -> CommissionMonthlyTotal

    try:
        from simulator.services import (
            get_all_aparte_users, get_network_metas_from_power_bi, compute_aparte_commission,
            get_aparte_factors,
        )
        from simulator.sql_realizado import get_network_realized_sales_from_mysql

        aparte_users = get_all_aparte_users()
        if aparte_users:
            metas_rede = get_network_metas_from_power_bi(ref_year, ref_month)
            realizado_rede = get_network_realized_sales_from_mysql(year=ref_year, month=ref_month)
            for au in aparte_users:
                cfg = AParteCommissionConfig.objects.filter(user=au).first()
                factors = get_aparte_factors(cfg)
                base = cfg.base_salary if cfg else 0
                calc = compute_aparte_commission(base, factors, metas_rede, realizado_rede)
                name = au.get_full_name() or au.first_name or au.email
                norm = _normalize_commission_user_name(name)
                aparte_names.add(norm)
                rows_by_key[(norm, 'aparte')] = CommissionMonthlyTotal(
                    year=ref_year, month=ref_month, person_name=name, role='aparte',
                    total_commission=Decimal(str(round(calc['total'], 2))),
                    source_version=version, synced_by=request.user,
                )
    except Exception as exc:
        messages.warning(request, f'Aviso ao calcular comissionamento "A parte": {exc}')

    erros = []
    for sheet_name, role in sheet_role_map.items():
        sheet_result = fetch_all_users_from_sheet(sheet_name, excel_url=urls['comissao'])
        if not sheet_result.get('success'):
            erros.append(sheet_result.get('error') or f'Falha ao ler {sheet_name}')
            continue
        for entry in sheet_result.get('users', []):
            name = str(entry.get('nome') or '').strip()
            if not name:
                continue
            norm = _normalize_commission_user_name(name)
            if norm in aparte_names:
                continue  # já contabilizado pelo modelo "A parte"
            total = _extract_remuneracao_final(role, entry.get('data') or {})
            rows_by_key[(norm, role)] = CommissionMonthlyTotal(
                year=ref_year, month=ref_month, person_name=name, role=role,
                total_commission=total, source_version=version, synced_by=request.user,
            )

    rows = list(rows_by_key.values())
    if not rows and erros:
        messages.error(request, 'Não foi possível sincronizar: ' + '; '.join(erros))
        return redirect('system_config')

    with transaction.atomic():
        CommissionMonthlyTotal.objects.filter(year=ref_year, month=ref_month).delete()
        if rows:
            CommissionMonthlyTotal.objects.bulk_create(rows, batch_size=500)

    msg = f'Tabela sincronizada: {len(rows)} pessoas em {ref_month:02d}/{ref_year}.'
    if erros:
        msg += ' Avisos: ' + '; '.join(erros)
    messages.success(request, msg)
    return redirect('system_config')


def _aparte_pillar_labels():
    return [
        ('movel', 'Móvel'), ('fixa', 'Fixa'), ('smartphones', 'Smartphones'),
        ('eletronicos', 'Eletrônicos'), ('essenciais', 'Essenciais'),
        ('seguros', 'Seguros'), ('sva', 'SVA'),
    ]


@login_required
def aparte_config_view(request):
    """Mini-sistema de comissionamento "A parte" (superadmin).

    Permite escolher um usuário do grupo 'A PARTE', definir o salário base e os
    fatores de cada pilar, e visualizar a comissão calculada por mês (usando a
    meta da rede de cada mês).
    """
    from users.models import AParteCommissionConfig, APARTE_DEFAULT_FACTORS
    from simulator.services import (
        get_all_aparte_users, get_network_metas_from_power_bi, compute_aparte_commission,
        get_aparte_factors, APARTE_PILLAR_ORDER,
    )

    if request.user.hierarchy != 'SUPERADMIN':
        messages.error(request, 'Apenas Superadmin pode acessar esta área.')
        return redirect('dashboard')

    aparte_users = get_all_aparte_users()
    selected_user = None
    selected_user_id = request.GET.get('user_id') or request.POST.get('user_id')
    if selected_user_id:
        selected_user = User.objects.filter(id=selected_user_id, is_active=True).first()

    config = None
    if selected_user:
        config, _ = AParteCommissionConfig.objects.get_or_create(user=selected_user)

    if request.method == 'POST' and selected_user and config:
        # Salário base
        try:
            base_raw = (request.POST.get('base_salary') or '0').replace('R$', '').replace(' ', '').replace('.', '').replace(',', '.')
            config.base_salary = Decimal(base_raw or '0')
        except Exception:
            config.base_salary = config.base_salary or Decimal('0.00')

        # Fatores: factor__<pilar>__<row>__<col>
        factors = get_aparte_factors(config)
        for pilar in APARTE_PILLAR_ORDER:
            table = [list(r) for r in factors.get(pilar, [])]
            for r_idx, frow in enumerate(table):
                for c_idx in range(len(frow)):
                    field = f"factor__{pilar}__{r_idx}__{c_idx}"
                    if field in request.POST:
                        raw = (request.POST.get(field) or '').replace(',', '.').strip()
                        try:
                            table[r_idx][c_idx] = float(raw) if raw != '' else 0.0
                        except ValueError:
                            pass
            factors[pilar] = table
        config.factors = factors
        config.is_active = request.POST.get('is_active') == 'on'
        config.updated_by = request.user
        config.save()
        messages.success(request, f'Configuração de {selected_user.get_full_name()} salva.')
        return redirect(f"{request.path}?user_id={selected_user.id}")

    # Montar dados para o template
    factor_tables = []
    monthly_preview = []
    if selected_user and config:
        factors = get_aparte_factors(config)
        for pilar, label in _aparte_pillar_labels():
            factor_tables.append({
                'key': pilar,
                'label': label,
                'rows': factors.get(pilar, []),
            })

        # Preview mensal: meses com metas no Power BI (+ mês atual).
        try:
            from power_bi.models import GoalUpload
            from simulator.sql_realizado import get_network_realized_sales_from_mysql
            uploads = list(GoalUpload.objects.order_by('-year', '-month')[:12])
            meses_pt = {
                1: 'Jan', 2: 'Fev', 3: 'Mar', 4: 'Abr', 5: 'Mai', 6: 'Jun',
                7: 'Jul', 8: 'Ago', 9: 'Set', 10: 'Out', 11: 'Nov', 12: 'Dez',
            }
            for up in uploads:
                metas_rede = get_network_metas_from_power_bi(up.year, up.month)
                realizado_rede = get_network_realized_sales_from_mysql(year=up.year, month=up.month)
                calc = compute_aparte_commission(config.base_salary, factors, metas_rede, realizado_rede)
                monthly_preview.append({
                    'label': f"{meses_pt.get(up.month, up.month)}/{up.year}",
                    'total': calc['total'],
                    'rows': calc['rows'],
                })
        except Exception:
            pass

    context = {
        'user': request.user,
        'aparte_users': aparte_users,
        'selected_user': selected_user,
        'config': config,
        'factor_tables': factor_tables,
        'monthly_preview': monthly_preview,
        'has_group': bool(aparte_users) or True,
    }
    return render(request, 'users/aparte_config.html', context)


@login_required
def create_webhook_view(request):
    """Criar novo webhook"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        from tickets.models import Webhook
        
        name = request.POST.get('name')
        url = request.POST.get('url')
        events = request.POST.getlist('events')
        is_active = request.POST.get('is_active') == 'on'
        
        try:
            webhook = Webhook.objects.create(
                name=name,
                url=url,
                events=events,
                is_active=is_active
            )
            
            log_action(request.user, 'WEBHOOK_CREATE', f'Webhook criado: {webhook.name}', request)
            messages.success(request, f'Webhook "{webhook.name}" criado com sucesso!')
            return redirect('manage_webhooks')
        except Exception as e:
            messages.error(request, f'Erro ao criar webhook: {str(e)}')
    
    context = {
        'user': request.user,
        'event_choices': [
            ('ticket_created', 'Chamado Criado'),
            ('ticket_updated', 'Chamado Atualizado'),
            ('ticket_closed', 'Chamado Fechado'),
            ('communication_sent', 'Comunicado Enviado'),
            ('user_created', 'Usuário Criado'),
        ]
    }
    return render(request, 'admin/create_webhook.html', context)


@login_required
def profile_view(request):
    """Visualizar perfil do usuário"""
    from tickets.models import Ticket
    
    # Contar chamados abertos do usuário
    user_tickets_count = Ticket.objects.filter(
        created_by=request.user,
        status__in=['OPEN', 'IN_PROGRESS', 'PENDING']
    ).count()
    
    from communications.views import _ve_painel_de_experiencia

    context = {
        'user': request.user,
        'user_tickets_count': user_tickets_count,
        # Só quem recebe o popup "Alertas de Janela de Experiência" vê a opção de desligá-lo.
        've_painel_experiencia': _ve_painel_de_experiencia(request.user),
    }
    return render(request, 'users/profile.html', context)


@login_required
def update_profile_view(request):
    """Atualizar perfil do usuário"""
    if request.method == 'POST':
        user = request.user
        # Nome e sobrenome são somente leitura aqui: só o RH altera, pela tela
        # de gestão de usuários. Ignorar o POST é o que de fato garante isso —
        # o `disabled` do formulário sozinho é contornável.
        user.email = request.POST.get('email', user.email)
        user.phone = request.POST.get('phone', user.phone)
        user.disc_profile = request.POST.get('disc_profile', user.disc_profile)
        user.uniform_size_shirt = request.POST.get('uniform_size_shirt', user.uniform_size_shirt)
        user.uniform_size_pants = request.POST.get('uniform_size_pants', user.uniform_size_pants)
        
        # Upload de foto de perfil
        if request.FILES.get('profile_picture'):
            user.profile_picture = request.FILES['profile_picture']
        
        user.save()
        
        messages.success(request, 'Perfil atualizado com sucesso!')
        return redirect('profile')

    return redirect('profile')


def _validate_profile_photo(photo):
    """Valida a imagem de perfil. Retorna a mensagem de erro, ou None se estiver ok."""
    if not photo:
        return 'Nenhuma imagem foi enviada.'

    content_type = (getattr(photo, 'content_type', '') or '').lower()
    if not content_type.startswith('image/'):
        return 'O arquivo enviado não é uma imagem válida.'

    # SVG é "image/*" mas pode conter script (XSS armazenado ao servir a mídia),
    # e não é um formato de foto de perfil válido — rejeita explicitamente.
    name = (getattr(photo, 'name', '') or '').lower()
    if content_type == 'image/svg+xml' or name.endswith('.svg'):
        return 'Imagens SVG não são permitidas. Envie JPG, PNG ou WEBP.'

    # Limite de 8 MB para evitar uploads muito grandes.
    if photo.size > 8 * 1024 * 1024:
        return 'A imagem deve ter no máximo 8 MB.'

    # Não confia só no content_type (enviado pelo cliente): confirma que o
    # arquivo é uma imagem raster real. Isso barra SVG/HTML disfarçados.
    try:
        from PIL import Image
        photo.seek(0)
        Image.open(photo).verify()
    except Exception:
        return 'Arquivo de imagem inválido ou corrompido.'
    finally:
        try:
            photo.seek(0)
        except Exception:
            pass

    return None


@login_required
@require_POST
def upload_profile_photo_ajax(request):
    """Upload rápido da foto de perfil via AJAX (usado pelo popup da Home)."""
    photo = request.FILES.get('profile_picture')
    error = _validate_profile_photo(photo)
    if error:
        return JsonResponse({'success': False, 'error': error}, status=400)

    user = request.user
    user.profile_picture = photo
    user.save()

    return JsonResponse({'success': True, 'photo_url': user.profile_picture.url})


@login_required
@require_POST
def admin_upload_user_photo(request, user_id):
    """Troca a foto de perfil de outro usuário. Só SUPERADMIN."""
    if not request.user.can_manage_user_photos():
        return JsonResponse(
            {'success': False,
             'error': 'Apenas o SUPERADMIN pode alterar a foto de outras pessoas.'},
            status=403,
        )

    target = get_object_or_404(User, pk=user_id)

    photo = request.FILES.get('profile_picture')
    error = _validate_profile_photo(photo)
    if error:
        return JsonResponse({'success': False, 'error': error}, status=400)

    target.profile_picture = photo
    target.save(update_fields=['profile_picture'])

    return JsonResponse({
        'success': True,
        'photo_url': target.profile_picture.url,
        'user_id': target.pk,
    })


@login_required
def settings_view(request):
    """Visualizar configurações do usuário"""
    from assistente.models import MODELOS, AssistenteConexao, ChaveClaudeEmpresa
    from django.contrib.sessions.models import Session
    empresa = ChaveClaudeEmpresa.objects.filter(pk=1).first()
    # Os aparelhos em que a própria pessoa está conectada agora (só os dela, só leitura).
    sessoes = list(UserSession.objects.filter(user=request.user).order_by('-last_activity')[:30])
    validas = set(Session.objects.filter(session_key__in=[s.session_key for s in sessoes], expire_date__gt=timezone.now())
                  .values_list('session_key', flat=True))
    sessoes = [s for s in sessoes if s.session_key in validas]
    for s in sessoes:
        s.atual = s.session_key == request.session.session_key
    sessoes.sort(key=lambda s: not s.atual)
    context = {
        'user': request.user,
        'minhas_sessoes': sessoes,
        'assistente_conexao': AssistenteConexao.objects.filter(user=request.user).first(),
        'assistente_modelos': MODELOS,
        # Chave da empresa: configurada, vale para todos no Assistente Claude (assistente/claude_client.py).
        'chave_empresa': empresa if empresa and empresa.configurada else None,
        'e_superadmin': request.user.is_superuser or getattr(request.user, 'hierarchy', '') == 'SUPERADMIN',
    }
    return render(request, 'users/settings.html', context)


@login_required
def update_settings_view(request):
    """Atualizar configurações do usuário"""
    if request.method == 'POST':
        # Implementar atualização de configurações
        messages.success(request, 'Configurações atualizadas com sucesso!')
        return redirect('settings')
    
    return redirect('settings')


@login_required
@require_POST
def set_theme_view(request):
    """Grava a preferência de tema da pessoa.

    Fica no cadastro, não só no navegador: assim a escolha acompanha quem entra
    do celular e do computador. O `localStorage` do lado do cliente é só para o
    tema já valer no primeiro quadro da próxima página, sem piscar branco.

    Valor desconhecido cai para claro, em vez de gravar lixo no cadastro.
    """
    tema = (request.POST.get('theme') or '').strip().lower()
    if tema not in (User.THEME_LIGHT, User.THEME_DARK):
        tema = User.THEME_LIGHT

    request.user.theme = tema
    request.user.save(update_fields=['theme'])

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True, 'theme': tema})

    messages.success(request, 'Tema atualizado.')
    return redirect('settings')


@login_required
def help_view(request):
    """Visualizar central de ajuda e tutoriais"""
    from core.models import Tutorial, TrainingCategory, TutorialProgress
    from django.core.paginator import Paginator
    
    # Filtros
    category_filter = request.GET.get('category', '')
    
    # Buscar categoria selecionada se existe
    current_category = None
    if category_filter:
        try:
            current_category = TrainingCategory.objects.get(id=category_filter, is_active=True)
        except TrainingCategory.DoesNotExist:
            pass
    
    # Buscar tutoriais ativos
    tutorials = Tutorial.objects.filter(is_active=True)
    
    if category_filter and current_category:
        tutorials = tutorials.filter(category=current_category)
    
    tutorials = tutorials.select_related('created_by', 'category').order_by('order', 'title')
    
    # Paginação
    paginator = Paginator(tutorials, 12)  # 12 tutoriais por página
    page = request.GET.get('page')
    tutorials = paginator.get_page(page)
    
    # Buscar progresso do usuário para todos os tutoriais (não só da página atual)
    all_tutorials = Tutorial.objects.filter(is_active=True)
    tutorial_progress = {}
    
    if all_tutorials:
        user_progress = TutorialProgress.objects.filter(
            tutorial__in=all_tutorials,
            user=request.user
        ).select_related('tutorial')
        
        for progress in user_progress:
            tutorial_progress[progress.tutorial.id] = progress
    
    # Calcular estatísticas do usuário
    total_tutorials = all_tutorials.count()
    completed_tutorials = sum(1 for p in tutorial_progress.values() if p.completed_at)
    viewed_tutorials = sum(1 for p in tutorial_progress.values() if p.viewed_at and not p.completed_at)
    completion_rate = int((completed_tutorials / total_tutorials * 100)) if total_tutorials > 0 else 0
    
    user_stats = {
        'total_tutorials': total_tutorials,
        'completed_tutorials': completed_tutorials,
        'viewed_tutorials': viewed_tutorials,
        'completion_rate': completion_rate,
    }
    
    # Buscar todas as categorias para filtros
    categories = TrainingCategory.objects.filter(
        is_active=True
    ).prefetch_related('tutorial_set').order_by('name')
    
    context = {
        'tutorials': tutorials,
        'categories': categories,
        'current_category': current_category,
        'selected_category': category_filter,
        'user_stats': user_stats,
        'tutorial_progress': tutorial_progress,
    }
    return render(request, 'help/tutorials.html', context)


@login_required
def tutorial_detail_view(request, tutorial_id):
    """Visualizar tutorial específico"""
    from core.models import Tutorial, TutorialProgress
    from core.middleware import log_action
    
    tutorial = get_object_or_404(Tutorial, id=tutorial_id, is_active=True)
    
    # Buscar ou criar progresso do usuário
    progress, created = TutorialProgress.objects.get_or_create(
        tutorial=tutorial,
        user=request.user
    )
    
    # Marcar como visualizado
    progress.mark_as_viewed()
    
    # Se for POST, marcar como concluído
    if request.method == 'POST' and request.POST.get('action') == 'complete':
        progress.mark_as_completed()
        
        log_action(
            request.user,
            'TUTORIAL_COMPLETE',
            f'Tutorial concluído: {tutorial.title}',
            request
        )
        
        messages.success(request, 'Tutorial marcado como concluído!')
        return redirect('tutorial_detail', tutorial_id=tutorial.id)
    
    # Estatísticas para quem criou o tutorial
    stats = None
    if request.user == tutorial.created_by or request.user.can_manage_users():
        stats = {
            'total_views': tutorial.get_viewers_count(),
            'total_completed': tutorial.get_completed_count(),
            'viewers': tutorial.get_all_viewers()[:10],  # Primeiros 10
            'completed_users': tutorial.get_all_completed()[:10],  # Primeiros 10
        }
    
    context = {
        'tutorial': tutorial,
        'progress': progress,
        'stats': stats,
    }
    return render(request, 'help/tutorial_detail.html', context)


def forgot_password_view(request):
    """Solicitar redefinição de senha — envia o link por e-mail (Resend)."""
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        from django.core.cache import caches

        from .resend_email import configurada, enviar

        email = (request.POST.get('email') or '').strip()

        # A mesma resposta com e sem cadastro, de propósito: dizer "e-mail não
        # encontrado" transformaria esta tela num verificador de quem trabalha
        # aqui, que é exatamente o primeiro passo de um golpe dirigido.
        resposta_neutra = ('Se este e-mail estiver cadastrado, o link de recuperação '
                           'chega em instantes. Confira também o spam.')

        if not email:
            messages.error(request, 'Informe seu e-mail.')
            return render(request, 'users/forgot_password.html')

        if not configurada():
            messages.error(request, 'O envio de e-mail ainda não foi configurado. '
                                    'Fale com o administrador do portal.')
            return render(request, 'users/forgot_password.html')

        cache = caches['local']
        chave = f'recuperacao:{email.lower()}'
        if cache.get(chave):
            # Mensagem igual à do sucesso: se dissesse "aguarde", já revelaria
            # que alguém pediu recuperação para este e-mail.
            messages.success(request, resposta_neutra)
            return render(request, 'users/forgot_password.html')

        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            link = _link_de_recuperacao(request, user)
            nome = user.first_name or user.get_full_name() or 'Olá'
            html = f"""
                <div style="font-family:Arial,Helvetica,sans-serif;max-width:520px;margin:0 auto">
                  <h2 style="color:#1f2937">Recuperação de senha</h2>
                  <p style="color:#374151">{nome}, recebemos um pedido para redefinir a sua
                  senha do portal da Rede Confiança.</p>
                  <p style="margin:28px 0">
                    <a href="{link}" style="background:#FF6B35;color:#fff;padding:12px 22px;
                       border-radius:10px;text-decoration:none;font-weight:bold">
                      Criar uma nova senha
                    </a>
                  </p>
                  <p style="color:#6b7280;font-size:13px">
                    O link vale por tempo limitado e só pode ser usado uma vez.
                    Se não foi você que pediu, ignore este e-mail — sua senha continua a mesma.
                  </p>
                  <p style="color:#9ca3af;font-size:12px;word-break:break-all">{link}</p>
                </div>
            """
            texto = (f'{nome}, para redefinir sua senha do portal da Rede Confiança, '
                     f'acesse: {link}\n\nSe não foi você que pediu, ignore este e-mail.')

            ok, erro = enviar(user.email, 'Recuperação de senha — Rede Confiança', html, texto)
            if ok:
                cache.set(chave, True, INTERVALO_RECUPERACAO_SEGUNDOS)
                log_action(user, 'PASSWORD_RESET_REQUEST',
                           f'Link de recuperação enviado para {user.email}', request)
            else:
                # Falha de infraestrutura é dita: aqui o silêncio faria a pessoa
                # esperar por um e-mail que nunca vai chegar.
                messages.error(request, erro)
                return render(request, 'users/forgot_password.html')

        messages.success(request, resposta_neutra)

    return render(request, 'users/forgot_password.html')


def reset_password_view(request, uidb64, token):
    """Redefinir senha com token"""
    if request.user.is_authenticated:
        return redirect('dashboard')
    
    from django.contrib.auth.tokens import default_token_generator
    from django.utils.http import urlsafe_base64_decode
    from django.utils.encoding import force_str
    
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None
    
    if user is not None and default_token_generator.check_token(user, token):
        if request.method == 'POST':
            new_password = request.POST.get('new_password')
            confirm_password = request.POST.get('confirm_password')
            
            if not new_password or not confirm_password:
                messages.error(request, 'Todos os campos são obrigatórios.')
                return render(request, 'users/reset_password.html', {'validlink': True})
            
            if new_password != confirm_password:
                messages.error(request, 'As senhas não coincidem.')
                return render(request, 'users/reset_password.html', {'validlink': True})
            
            if len(new_password) < 8:
                messages.error(request, 'A senha deve ter pelo menos 8 caracteres.')
                return render(request, 'users/reset_password.html', {'validlink': True})
            
            try:
                user.set_password(new_password)
                user.save()
                
                log_action(
                    user,
                    'PASSWORD_RESET',
                    'Senha redefinida via email',
                    request
                )
                
                messages.success(request, 'Senha redefinida com sucesso! Faça login com sua nova senha.')
                return redirect('login')
                
            except Exception as e:
                messages.error(request, f'Erro ao redefinir senha: {str(e)}')
                return render(request, 'users/reset_password.html', {'validlink': True})
        
        return render(request, 'users/reset_password.html', {'validlink': True})
    else:
        return render(request, 'users/reset_password.html', {'validlink': False})


@login_required
def change_password_view(request):
    """Alterar senha do usuário"""
    if request.method == 'POST':
        current_password = request.POST.get('current_password')
        new_password = request.POST.get('new_password')
        confirm_password = request.POST.get('confirm_password')
        
        # Validações
        if not current_password or not new_password or not confirm_password:
            messages.error(request, 'Todos os campos são obrigatórios.')
            return render(request, 'users/change_password.html')
        
        # Verificar senha atual
        if not request.user.check_password(current_password):
            messages.error(request, 'Senha atual incorreta.')
            return render(request, 'users/change_password.html')
        
        # Verificar se as senhas novas coincidem
        if new_password != confirm_password:
            messages.error(request, 'As senhas não coincidem.')
            return render(request, 'users/change_password.html')
        
        # Validar força da senha
        if len(new_password) < 8:
            messages.error(request, 'A senha deve ter pelo menos 8 caracteres.')
            return render(request, 'users/change_password.html')
        
        # Verificar se a nova senha não é igual à atual
        if request.user.check_password(new_password):
            messages.error(request, 'A nova senha deve ser diferente da senha atual.')
            return render(request, 'users/change_password.html')
        
        try:
            # Alterar a senha
            request.user.set_password(new_password)
            request.user.save()
            
            # Log da ação
            log_action(
                request.user,
                'PASSWORD_CHANGE',
                'Senha alterada pelo usuário',
                request
            )
            
            # Fazer login novamente para manter a sessão
            from django.contrib.auth import update_session_auth_hash
            update_session_auth_hash(request, request.user)
            
            messages.success(request, 'Senha alterada com sucesso!')
            return redirect('profile')
            
        except Exception as e:
            messages.error(request, f'Erro ao alterar senha: {str(e)}')
            return render(request, 'users/change_password.html')
    
    return render(request, 'users/change_password.html')


@login_required
def manage_tutorials_view(request):
    """Gerenciar tutoriais (admin only)"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    
    from core.models import Tutorial, TrainingCategory
    
    # Filtros
    category_filter = request.GET.get('category', '')
    
    tutorials = Tutorial.objects.all()
    if category_filter:
        tutorials = tutorials.filter(category_id=category_filter)
    
    tutorials = tutorials.select_related('created_by', 'category').order_by('order', 'title')
    
    # Adicionar estatísticas para cada tutorial
    tutorials_with_stats = []
    for tutorial in tutorials:
        tutorials_with_stats.append({
            'tutorial': tutorial,
            'viewers_count': tutorial.get_viewers_count(),
            'completed_count': tutorial.get_completed_count(),
        })
    
    categories = TrainingCategory.objects.filter(is_active=True).order_by('name')
    
    context = {
        'tutorials_with_stats': tutorials_with_stats,
        'categories': categories,
        'selected_category': category_filter,
    }
    return render(request, 'admin/tutorials.html', context)


@login_required
def manage_training_categories_view(request):
    """Gerenciar categorias de treinamento"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    
    from core.models import TrainingCategory
    
    if request.method == 'POST':
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        is_active = request.POST.get('is_active') == 'on'
        
        try:
            category = TrainingCategory.objects.create(
                name=name,
                description=description,
                is_active=is_active
            )
            
            log_action(
                request.user,
                'TRAINING_CATEGORY_CREATE',
                f'Categoria de treinamento criada: {category.name}',
                request
            )
            
            messages.success(request, f'Categoria "{category.name}" criada com sucesso!')
            return redirect('manage_training_categories')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar categoria: {str(e)}')
            return redirect('manage_training_categories')
    
    categories = TrainingCategory.objects.all().order_by('name')
    
    context = {
        'categories': categories,
    }
    return render(request, 'admin/training_categories.html', context)


@login_required
def create_training_category_view(request):
    """Criar nova categoria de treinamento"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        from core.models import TrainingCategory
        
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        color = request.POST.get('color', '#3B82F6')
        icon = request.POST.get('icon', 'fas fa-graduation-cap')
        
        try:
            category = TrainingCategory.objects.create(
                name=name,
                description=description,
                color=color,
                icon=icon
            )
            
            log_action(
                request.user,
                'TRAINING_CATEGORY_CREATE',
                f'Categoria de treinamento criada: {category.name}',
                request
            )
            
            messages.success(request, f'Categoria "{category.name}" criada com sucesso!')
            return redirect('manage_training_categories')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar categoria: {str(e)}')
    
    return render(request, 'admin/create_training_category.html')


@login_required
def edit_training_category_view(request, category_id):
    """Editar categoria de treinamento"""
    if not request.user.can_manage_users():
        if request.headers.get('Content-Type') == 'application/x-www-form-urlencoded':
            return JsonResponse({'success': False, 'error': 'Permissão negada'})
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    from core.models import TrainingCategory
    from django.http import JsonResponse
    
    category = get_object_or_404(TrainingCategory, id=category_id)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'toggle_status':
            is_active = request.POST.get('is_active') == 'true'
            category.is_active = is_active
            category.save()
            
            log_action(
                request.user,
                'TRAINING_CATEGORY_TOGGLE',
                f'Categoria {"ativada" if is_active else "desativada"}: {category.name}',
                request
            )
            
            return JsonResponse({
                'success': True, 
                'message': f'Categoria "{category.name}" {"ativada" if is_active else "desativada"} com sucesso!'
            })
            
        elif action == 'delete':
            category_name = category.name
            try:
                category.delete()
                
                log_action(
                    request.user,
                    'TRAINING_CATEGORY_DELETE',
                    f'Categoria de treinamento excluída: {category_name}',
                    request
                )
                
                return JsonResponse({
                    'success': True,
                    'message': f'Categoria "{category_name}" excluída com sucesso!'
                })
            except Exception as e:
                return JsonResponse({
                    'success': False,
                    'error': f'Erro ao excluir categoria: {str(e)}'
                })
        
        else:
            # Edição normal do formulário
            name = request.POST.get('name')
            description = request.POST.get('description', '')
            is_active = request.POST.get('is_active') == 'on'
            category_id = request.POST.get('category_id')
            
            try:
                if category_id:
                    # Editando categoria existente
                    category.name = name
                    category.description = description
                    category.is_active = is_active
                    category.save()
                    
                    log_action(
                        request.user,
                        'TRAINING_CATEGORY_UPDATE',
                        f'Categoria de treinamento atualizada: {category.name}',
                        request
                    )
                    
                    messages.success(request, f'Categoria "{category.name}" atualizada com sucesso!')
                else:
                    # Criando nova categoria
                    category = TrainingCategory.objects.create(
                        name=name,
                        description=description,
                        is_active=is_active
                    )
                    
                    log_action(
                        request.user,
                        'TRAINING_CATEGORY_CREATE',
                        f'Categoria de treinamento criada: {category.name}',
                        request
                    )
                    
                    messages.success(request, f'Categoria "{category.name}" criada com sucesso!')
                
                return redirect('manage_training_categories')
                
            except Exception as e:
                messages.error(request, f'Erro ao salvar categoria: {str(e)}')
    
    context = {
        'category': category,
    }
    return render(request, 'admin/edit_training_category.html', context)


@login_required
def create_tutorial_view(request):
    """Criar novo tutorial (admin only)"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        from core.models import Tutorial, TrainingCategory
        
        title = request.POST.get('title')
        description = request.POST.get('description')
        category_id = request.POST.get('category')
        pdf_file = request.FILES.get('pdf_file')
        order = request.POST.get('order', 0)
        
        try:
            category = None
            if category_id:
                category = get_object_or_404(TrainingCategory, id=category_id)
            
            tutorial = Tutorial.objects.create(
                title=title,
                description=description,
                category=category,
                pdf_file=pdf_file,
                order=order,
                created_by=request.user
            )
            
            log_action(
                request.user,
                'TUTORIAL_CREATE',
                f'Tutorial criado: {tutorial.title}',
                request
            )
            
            messages.success(request, 'Tutorial criado com sucesso!')
            return redirect('manage_tutorials')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar tutorial: {str(e)}')
    
    from core.models import TrainingCategory
    categories = TrainingCategory.objects.filter(is_active=True).order_by('name')
    
    context = {
        'categories': categories,
    }
    return render(request, 'admin/create_tutorial.html', context)


@login_required
def manage_prizes_view(request):
    """Cópia antiga da gestão de prêmios: a tela de verdade é /prizes/manage/ (mesma conta
    de resgates e estoque, exclusão lógica). Fica só o redirecionamento (26/11/2026)."""
    return redirect('/prizes/manage/')


@login_required
def create_prize_view(request):
    """Criar novo prêmio (admin only)"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        from prizes.models import Prize
        
        name = request.POST.get('name')
        description = request.POST.get('description')
        value_cs = request.POST.get('value_cs')
        image = request.FILES.get('image')
        stock = request.POST.get('stock', 0)
        unlimited_stock = request.POST.get('unlimited_stock') == 'on'
        
        prize = Prize.objects.create(
            name=name,
            description=description,
            value_cs=value_cs,
            image=image,
            stock=stock if not unlimited_stock else 0,
            unlimited_stock=unlimited_stock
        )
        
        messages.success(request, 'Prêmio criado com sucesso!')
        return redirect('manage_prizes')
    
    return render(request, 'prizes/create.html')


@login_required
def edit_prize_view(request, prize_id):
    """Cópia antiga da edição (lia o valor do campo "cost", que o formulário não manda).
    A tela de verdade é /prizes/<id>/edit/ (26/11/2026)."""
    return redirect(f'/prizes/{prize_id}/edit/')


@login_required
def toggle_prize_status_view(request, prize_id):
    """Pausar/Despausar prêmio (admin only)"""
    if not request.user.can_manage_users():
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Método não permitido'})
    
    from prizes.models import Prize
    prize = get_object_or_404(Prize, id=prize_id)
    
    try:
        prize.is_active = not prize.is_active
        prize.save()
        
        status_text = "ativado" if prize.is_active else "pausado"
        
        log_action(
            request.user,
            'PRIZE_STATUS_TOGGLE',
            f'Prêmio {status_text}: {prize.name}',
            request
        )
        
        return JsonResponse({
            'success': True, 
            'is_active': prize.is_active,
            'message': f'Prêmio {status_text} com sucesso!'
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


@login_required
def prize_redemptions_view(request, prize_id):
    """Ver resgates de um prêmio específico (admin only)"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    
    from prizes.models import Prize, Redemption
    prize = get_object_or_404(Prize, id=prize_id)
    
    # Filtros
    status_filter = request.GET.get('status', '')
    
    redemptions = Redemption.objects.filter(prize=prize).select_related('user')
    
    if status_filter:
        redemptions = redemptions.filter(status=status_filter)
    
    redemptions = redemptions.order_by('-redeemed_at')
    
    # Estatísticas específicas do prêmio
    stats = {
        'total': redemptions.count(),
        'pending': redemptions.filter(status='PENDENTE').count(),
        'approved': redemptions.filter(status='APROVADO').count(),
        'delivered': redemptions.filter(status='ENTREGUE').count(),
        'canceled': redemptions.filter(status='CANCELADO').count(),
    }
    
    context = {
        'prize': prize,
        'redemptions': redemptions,
        'stats': stats,
        'current_status': status_filter,
        'user': request.user,
    }
    return render(request, 'prizes/prize_redemptions.html', context)


@login_required
def manage_redemptions_view(request):
    """Gerenciar resgates (admin only)"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    
    from prizes.models import Redemption
    from django.db.models import Q, Count
    
    # Filtros
    search = request.GET.get('search', '')
    status_filter = request.GET.get('status', '')
    
    redemptions = Redemption.objects.select_related('user', 'prize', 'prize__category').all()
    
    if search:
        redemptions = redemptions.filter(
            Q(user__first_name__icontains=search) |
            Q(user__last_name__icontains=search) |
            Q(user__email__icontains=search) |
            Q(prize__name__icontains=search)
        )
    
    if status_filter:
        redemptions = redemptions.filter(status=status_filter)
    
    redemptions = redemptions.order_by('-redeemed_at')
    
    # Estatísticas
    stats = {
        'pending': Redemption.objects.filter(status='PENDENTE').count(),
        'approved': Redemption.objects.filter(status='APROVADO').count(),
        'delivered': Redemption.objects.filter(status='ENTREGUE').count(),
        'canceled': Redemption.objects.filter(status='CANCELADO').count(),
    }
    
    context = {
        'redemptions': redemptions,
        'stats': stats,
        'user': request.user,
    }
    return render(request, 'prizes/manage_redemptions.html', context)


@login_required
def manage_groups_view(request):
    """Gerenciar grupos de comunicação"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    
    from communications.models import CommunicationGroup
    from django.db.models import Sum
    
    groups = CommunicationGroup.objects.all().order_by('name')
    
    # Calcular total de usuários em grupos (sem duplicatas)
    total_users_in_groups = User.objects.filter(
        communication_groups__isnull=False
    ).distinct().count()
    
    context = {
        'groups': groups,
        'total_users_in_groups': total_users_in_groups,
        'user': request.user,
    }
    return render(request, 'admin/groups.html', context)


@login_required
def create_group_view(request):
    """Criar novo grupo de comunicação"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        user_ids = request.POST.getlist('users')
        
        try:
            from communications.models import CommunicationGroup
            group = CommunicationGroup.objects.create(
                name=name,
                description=description,
                created_by=request.user
            )
            
            if user_ids:
                users = User.objects.filter(id__in=user_ids)
                group.members.set(users)
            
            log_action(
                request.user,
                'GROUP_CREATE',
                f'Grupo criado: {group.name}',
                request
            )
            
            messages.success(request, f'Grupo "{group.name}" criado com sucesso!')
            return redirect('manage_groups')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar grupo: {str(e)}')
    
    users = User.objects.filter(is_active=True).order_by('first_name', 'last_name')
    context = {
        'users': users,
        'user': request.user,
    }
    return render(request, 'admin/create_group.html', context)


@login_required
def edit_group_view(request, group_id):
    """Editar grupo de comunicação: membros à mão + cargos que põem a pessoa no grupo sozinho."""
    import re

    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    from communications.cargos import normalizar, sincronizar_grupo
    from communications.models import CargoDoGrupo, CommunicationGroup, MembroPeloCargo
    group = get_object_or_404(CommunicationGroup, id=group_id)
    
    if request.method == 'POST':
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        user_ids = request.POST.getlist('users')
        cargos = {}
        for c in request.POST.getlist('cargos'):
            limpo = re.sub(r'\s+', ' ', c or '').strip()[:100]
            if limpo:
                cargos.setdefault(normalizar(limpo), limpo)
        
        try:
            with transaction.atomic():
                group.name = name
                group.description = description
                group.save()
                
                # Quem entrou pelo cargo não vem no POST (a caixa fica travada): continua até o cargo sair.
                pelo_cargo = set(MembroPeloCargo.objects.filter(grupo=group).values_list('user_id', flat=True))
                escolhidos = {int(u) for u in user_ids if str(u).isdigit()} | pelo_cargo
                if escolhidos:
                    group.members.set(User.objects.filter(id__in=escolhidos))
                else:
                    group.members.clear()

                antes = {normalizar(c): c for c in group.cargos.values_list('cargo', flat=True)}
                CargoDoGrupo.objects.filter(grupo=group).exclude(cargo__in=list(cargos.values())).delete()
                for cargo in cargos.values():
                    CargoDoGrupo.objects.get_or_create(grupo=group, cargo=cargo)
                entraram, sairam = sincronizar_grupo(group)
            
            mudou_cargo = sorted(antes.values()) != sorted(cargos.values())
            log_action(
                request.user,
                'GROUP_UPDATE',
                f'Grupo atualizado: {group.name}'
                + (f' — cargos: {", ".join(sorted(cargos.values())) or "nenhum"}' if mudou_cargo else '')
                + (f' — {len(entraram)} entrou(aram) e {len(sairam)} saiu(íram) pelo cargo' if entraram or sairam else ''),
                request
            )
            
            extra = ''
            if entraram or sairam:
                extra = f' Pelo cargo: {len(entraram)} entrou(aram), {len(sairam)} saiu(íram).'
            messages.success(request, f'Grupo "{group.name}" atualizado com sucesso!{extra}')
            return redirect('manage_groups')
            
        except Exception as e:
            messages.error(request, f'Erro ao atualizar grupo: {str(e)}')
    
    users = User.objects.filter(is_active=True).select_related('sector').order_by('first_name', 'last_name')
    pelo_cargo = dict(MembroPeloCargo.objects.filter(grupo=group).values_list('user_id', 'cargo'))
    member_ids = set(group.members.values_list('id', flat=True))
    marcados = {normalizar(c) for c in group.cargos.values_list('cargo', flat=True)}
    pessoas_por_cargo = {}
    for cargo in User.objects.filter(is_active=True).exclude(job_title='').values_list('job_title', flat=True):
        chave = normalizar(cargo)
        pessoas_por_cargo[chave] = pessoas_por_cargo.get(chave, 0) + 1
    opcoes = {normalizar(c): c for c in _job_title_choices()}
    for c in group.cargos.values_list('cargo', flat=True):  # cargo do grupo que ninguém mais tem continua na lista
        opcoes.setdefault(normalizar(c), c)
    cargo_opcoes = sorted(({'nome': nome, 'pessoas': pessoas_por_cargo.get(chave, 0), 'marcado': chave in marcados}
                           for chave, nome in opcoes.items()), key=lambda o: (not o['marcado'], o['nome'].upper()))
    context = {
        'group': group,
        'users': users,
        'member_ids': member_ids,
        'pelo_cargo': pelo_cargo,
        'cargo_opcoes': cargo_opcoes,
        'cargos_marcados': [o for o in cargo_opcoes if o['marcado']],
        'user': request.user,
    }
    return render(request, 'admin/edit_group.html', context)


@login_required
def delete_group_view(request, group_id):
    """Deletar grupo de comunicação"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    from communications.models import CommunicationGroup
    group = get_object_or_404(CommunicationGroup, id=group_id)
    
    if request.method == 'POST':
        group_name = group.name
        group.delete()
        
        log_action(
            request.user,
            'GROUP_DELETE',
            f'Grupo deletado: {group_name}',
            request
        )
        
        messages.success(request, f'Grupo "{group_name}" deletado com sucesso!')
        return redirect('manage_groups')
    
    context = {
        'group': group,
        'user': request.user,
    }
    return render(request, 'admin/delete_group.html', context)


@login_required
def manage_prize_categories_view(request):
    """Gerenciar categorias de prêmios"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    
    from prizes.models import PrizeCategory
    categories = PrizeCategory.objects.all().order_by('name')
    
    context = {
        'categories': categories,
        'user': request.user,
    }
    return render(request, 'admin/manage_prize_categories.html', context)


@login_required
def create_prize_category_view(request):
    """Criar nova categoria de prêmio"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        icon = request.POST.get('icon', 'fas fa-gift')
        color = request.POST.get('color', 'blue')
        active = request.POST.get('active') == 'on'
        
        try:
            from prizes.models import PrizeCategory
            category = PrizeCategory.objects.create(
                name=name,
                description=description,
                icon=icon,
                color=color,
                active=active
            )
            
            log_action(
                request.user,
                'PRIZE_CATEGORY_CREATE',
                f'Categoria de prêmio criada: {category.name}',
                request
            )
            
            messages.success(request, f'Categoria "{category.name}" criada com sucesso!')
            return redirect('manage_prize_categories')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar categoria: {str(e)}')
    
    context = {
        'user': request.user,
    }
    return render(request, 'admin/create_prize_category.html', context)


@login_required
def edit_prize_category_view(request, category_id):
    """Editar categoria de prêmio"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    from prizes.models import PrizeCategory
    category = get_object_or_404(PrizeCategory, id=category_id)
    
    if request.method == 'POST':
        category.name = request.POST.get('name')
        category.description = request.POST.get('description', '')
        category.icon = request.POST.get('icon', 'fas fa-gift')
        category.color = request.POST.get('color', 'blue')
        category.active = request.POST.get('active') == 'on'
        
        try:
            category.save()
            
            log_action(
                request.user,
                'PRIZE_CATEGORY_UPDATE',
                f'Categoria de prêmio atualizada: {category.name}',
                request
            )
            
            messages.success(request, f'Categoria "{category.name}" atualizada com sucesso!')
            return redirect('manage_prize_categories')
            
        except Exception as e:
            messages.error(request, f'Erro ao atualizar categoria: {str(e)}')
    
    context = {
        'category': category,
        'user': request.user,
    }
    return render(request, 'admin/edit_prize_category.html', context)


@login_required
def delete_prize_category_view(request, category_id):
    """Deletar categoria de prêmio"""
    if not request.user.can_manage_users():
        messages.error(request, 'Você não tem permissão para realizar esta ação.')
        return redirect('dashboard')
    
    from prizes.models import PrizeCategory
    category = get_object_or_404(PrizeCategory, id=category_id)
    
    if request.method == 'POST':
        category_name = category.name
        category.delete()
        
        log_action(
            request.user,
            'PRIZE_CATEGORY_DELETE',
            f'Categoria de prêmio deletada: {category_name}',
            request
        )
        
        messages.success(request, f'Categoria "{category_name}" deletada com sucesso!')
        return redirect('manage_prize_categories')
    
    context = {
        'category': category,
        'user': request.user,
    }
    return render(request, 'admin/delete_prize_category.html', context)


@login_required
def pending_cs_transactions_view(request):
    """Visualizar transações C$ pendentes de aprovação"""
    if not request.user.can_manage_users():
        messages.error(request, 'Acesso negado.')
        return redirect('dashboard')

    from prizes.models import CSTransaction
    from django.db.models import Sum, Count, Q

    pending_transactions = CSTransaction.objects.filter(
        status='PENDING',
        transaction_type='CREDIT'
    ).select_related('user', 'user__sector', 'created_by').order_by('-created_at')

    pending_stats = pending_transactions.aggregate(
        total=Sum('amount'),
        quantidade=Count('id'),
        solicitantes=Count('user', distinct=True),
    )

    # Movimentações resolvidas hoje (para o admin ter noção do ritmo de aprovação).
    today = timezone.localdate()
    resolved_today = CSTransaction.objects.filter(
        transaction_type='CREDIT',
        approved_at__date=today,
    ).aggregate(
        aprovadas=Count('id', filter=Q(status='APPROVED')),
        aprovadas_valor=Sum('amount', filter=Q(status='APPROVED')),
        rejeitadas=Count('id', filter=Q(status='REJECTED')),
    )

    context = {
        'pending_transactions': pending_transactions,
        'total_pending_amount': pending_stats['total'] or 0,
        'pending_count': pending_stats['quantidade'] or 0,
        'pending_users_count': pending_stats['solicitantes'] or 0,
        'approved_today_count': resolved_today['aprovadas'] or 0,
        'approved_today_amount': resolved_today['aprovadas_valor'] or 0,
        'rejected_today_count': resolved_today['rejeitadas'] or 0,
        'user': request.user,
    }
    return render(request, 'admin/pending_cs_transactions.html', context)


@login_required 
@require_POST
def approve_cs_transaction(request, transaction_id):
    """Aprovar uma transação C$ pendente"""
    if not request.user.can_manage_users():
        return JsonResponse({'error': 'Acesso negado. Apenas SUPERADMIN pode aprovar transações C$.'}, status=403)
    
    from prizes.models import CSTransaction
    from django.utils import timezone
    
    try:
        with transaction.atomic():
            cs_transaction = get_object_or_404(CSTransaction, id=transaction_id, status='PENDING')
            
            # Verificar se o usuário não está tentando aprovar sua própria solicitação
            if cs_transaction.created_by == request.user:
                return JsonResponse({
                    'error': 'Você não pode aprovar sua própria solicitação de C$. A aprovação deve ser feita por outro SUPERADMIN.'
                }, status=400)
            
            # Verificar se o aprovador é realmente SUPERADMIN
            if request.user.hierarchy != 'SUPERADMIN':
                return JsonResponse({
                    'error': 'Apenas usuários com hierarquia SUPERADMIN podem aprovar transações C$.'
                }, status=403)
            
            # Aprovar a transação
            cs_transaction.status = 'APPROVED'
            cs_transaction.approved_by = request.user
            cs_transaction.approved_at = timezone.now()
            cs_transaction.save()
            
            # Adicionar o valor ao saldo do usuário APENAS se for uma transação de crédito
            if cs_transaction.transaction_type == 'CREDIT':
                user = cs_transaction.user
                user.balance_cs += cs_transaction.amount
                user.save()
                
                log_action(
                    request.user,
                    'CS_APPROVE',
                    f'Transação C$ aprovada: +C$ {cs_transaction.amount} para {user.get_full_name()} por {request.user.get_full_name()}',
                    request
                )
                
                return JsonResponse({
                    'success': True,
                    'message': f'Transação aprovada com sucesso! C$ {cs_transaction.amount} foi adicionado ao saldo de {user.get_full_name()}.',
                    'new_balance': float(user.balance_cs)
                })
            else:
                log_action(
                    request.user,
                    'CS_APPROVE',
                    f'Transação C$ aprovada: {cs_transaction.transaction_type} de C$ {cs_transaction.amount} para {cs_transaction.user.get_full_name()} por {request.user.get_full_name()}',
                    request
                )
                
                return JsonResponse({
                    'success': True,
                    'message': f'Transação {cs_transaction.get_transaction_type_display().lower()} aprovada com sucesso!',
                })
            
    except CSTransaction.DoesNotExist:
        return JsonResponse({'error': 'Transação não encontrada ou já foi processada.'}, status=404)
    except Exception as e:
        return JsonResponse({'error': f'Erro interno do servidor: {str(e)}'}, status=500)


@login_required
@require_POST
def edit_cs_transaction(request, transaction_id):
    """Quem criou a solicitação de C$ edita valor, descrição e validade enquanto ela está pendente (04/12/2026)."""
    from prizes.aprovacao_cs import EdicaoInvalida, ler_edicao, pode_editar
    from prizes.models import CSTransaction

    if not request.user.can_manage_users():
        return JsonResponse({'error': 'Acesso negado.'}, status=403)
    with transaction.atomic():
        cs_transaction = (CSTransaction.objects.select_for_update(of=('self',)).select_related('user')
                          .filter(id=transaction_id).first())
        if cs_transaction is None:
            return JsonResponse({'error': 'Solicitação não encontrada.'}, status=404)
        if not pode_editar(cs_transaction, request.user):
            if cs_transaction.status != 'PENDING':
                return JsonResponse({'error': 'Esta solicitação já foi aprovada ou rejeitada: não dá mais para editar.'}, status=400)
            return JsonResponse({'error': 'Só quem criou a solicitação pode editá-la.'}, status=403)
        try:
            novos = ler_edicao(request.POST)
        except EdicaoInvalida as erro:
            return JsonResponse({'error': str(erro)}, status=400)
        antes = (cs_transaction.amount, cs_transaction.description, cs_transaction.expiration_date)
        cs_transaction.amount = novos['amount']
        cs_transaction.description = novos['description']
        cs_transaction.expiration_date = novos['expiration_date']
        cs_transaction.save(update_fields=['amount', 'description', 'expiration_date'])
    mudou = []
    if antes[0] != novos['amount']:
        mudou.append(f'valor C$ {antes[0]} → C$ {novos["amount"]}')
    if antes[1] != novos['description']:
        mudou.append('descrição')
    if antes[2] != novos['expiration_date']:
        mudou.append(f'validade {antes[2] or "—"} → {novos["expiration_date"] or "—"}')
    log_action(request.user, 'CS_CHANGE',
               f'Solicitação de C$ #{cs_transaction.id} para {cs_transaction.user.get_full_name()} editada: '
               + (', '.join(mudou) or 'sem mudança'), request)
    return JsonResponse({
        'success': True,
        'message': 'Solicitação atualizada.' if mudou else 'Nada mudou.',
        'amount': f'{cs_transaction.amount:.2f}',
        'description': cs_transaction.description,
        'expiration_date': cs_transaction.expiration_date.isoformat() if cs_transaction.expiration_date else '',
    })


@login_required
@require_POST  
def reject_cs_transaction(request, transaction_id):
    """Rejeitar uma transação C$ pendente"""
    if not request.user.can_manage_users():
        return JsonResponse({'error': 'Acesso negado. Apenas SUPERADMIN pode rejeitar transações C$.'}, status=403)
    
    from prizes.models import CSTransaction
    from django.utils import timezone
    
    try:
        with transaction.atomic():
            cs_transaction = get_object_or_404(CSTransaction, id=transaction_id, status='PENDING')
            
            # Verificar se o usuário não está tentando rejeitar sua própria solicitação
            if cs_transaction.created_by == request.user:
                return JsonResponse({
                    'error': 'Você não pode rejeitar sua própria solicitação de C$. A rejeição deve ser feita por outro SUPERADMIN.'
                }, status=400)
            
            # Verificar se o aprovador é realmente SUPERADMIN
            if request.user.hierarchy != 'SUPERADMIN':
                return JsonResponse({
                    'error': 'Apenas usuários com hierarquia SUPERADMIN podem rejeitar transações C$.'
                }, status=403)
            
            # Obter motivo da rejeição (se fornecido)
            rejection_reason = request.POST.get('reason', '').strip()
            
            # Rejeitar a transação
            cs_transaction.status = 'REJECTED'
            cs_transaction.approved_by = request.user
            cs_transaction.approved_at = timezone.now()
            if rejection_reason:
                cs_transaction.rejection_reason = rejection_reason
            cs_transaction.save()
            
            log_action(
                request.user,
                'CS_REJECT',
                f'Transação C$ rejeitada: C$ {cs_transaction.amount} para {cs_transaction.user.get_full_name()} por {request.user.get_full_name()}' + 
                (f' - Motivo: {rejection_reason}' if rejection_reason else ''),
                request
            )
            
            return JsonResponse({
                'success': True,
                'message': f'Transação rejeitada com sucesso. C$ {cs_transaction.amount} para {cs_transaction.user.get_full_name()} foi negado.' +
                          (f' Motivo: {rejection_reason}' if rejection_reason else '')
            })
        
    except CSTransaction.DoesNotExist:
        return JsonResponse({'error': 'Transação não encontrada ou já foi processada.'}, status=404)
    except Exception as e:
        return JsonResponse({'error': f'Erro interno do servidor: {str(e)}'}, status=500)


# ===== CHECKLIST VIEWS =====
@login_required
def checklist_dashboard_view(request):
    """Dashboard de checklists do usuário"""
    from core.models import DailyChecklist, ChecklistItem
    from django.utils import timezone
    from datetime import date, timedelta
    
    today = date.today()
    user = request.user
    is_supervisor = user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or user.is_staff
    
    # Usuários padrões também podem criar checklists para outros usuários padrões do mesmo setor
    can_create_checklist = is_supervisor or (user.hierarchy == 'PADRAO' and (user.sector or user.sectors.exists()))
    
    # Checklist de hoje do usuário
    today_checklist = DailyChecklist.objects.filter(
        user=user,
        date=today
    ).prefetch_related('items').first()
    
    # Checklists da semana do usuário (últimos 7 dias)
    week_ago = today - timedelta(days=7)
    week_checklists = DailyChecklist.objects.filter(
        user=user,
        date__gte=week_ago,
        date__lte=today
    ).prefetch_related('items').order_by('-date')
    
    # Para supervisores: checklists que criaram para usuários dos seus setores
    # Para SUPERADMIN: todos os checklists
    # Para usuários padrões: checklists que criaram para outros usuários padrões do mesmo setor
    sector_checklists = []
    if is_supervisor:
        if user.hierarchy == 'SUPERADMIN':
            # SUPERADMIN vê todos os checklists de todos os setores
            sector_checklists = DailyChecklist.objects.filter(
                date__gte=week_ago,
                date__lte=today
            ).select_related('user', 'template', 'user__sector').prefetch_related('items').order_by('-date')
        else:
            # Supervisores veem checklists de todos os seus setores
            from django.db.models import Q
            
            # Obter setores do usuário
            user_sectors = user.sectors.all()
            
            # Criar filtro para todos os setores do usuário
            sector_filter = Q()
            
            # Adicionar setores múltiplos
            if user_sectors.exists():
                sector_filter |= Q(sectors__in=user_sectors)
            
            # Adicionar setor principal se existir
            if user.sector:
                sector_filter |= Q(sector=user.sector)
            
            if sector_filter:
                # Buscar usuários dos setores
                sector_users = User.objects.filter(sector_filter).exclude(id=user.id).distinct()
                
                sector_checklists = DailyChecklist.objects.filter(
                    user__in=sector_users,
                    date__gte=week_ago,
                    date__lte=today
                ).select_related('user', 'template', 'user__sector').prefetch_related('items').order_by('-date')
    elif user.hierarchy == 'PADRAO' and can_create_checklist:
        # Usuários padrões veem checklists que criaram para outros usuários padrões do setor
        from django.db.models import Q
        
        # Obter setores do usuário
        user_sectors = user.sectors.all()
        
        # Criar filtro para todos os setores do usuário
        sector_filter = Q()
        
        # Adicionar setores múltiplos
        if user_sectors.exists():
            sector_filter |= Q(sectors__in=user_sectors)
        
        # Adicionar setor principal se existir
        if user.sector:
            sector_filter |= Q(sector=user.sector)
        
        if sector_filter:
            # Buscar checklists criados pelo usuário para outros usuários do mesmo setor
            sector_checklists = DailyChecklist.objects.filter(
                created_by=user,
                date__gte=week_ago,
                date__lte=today
            ).exclude(user=user).select_related('user', 'template', 'user__sector').prefetch_related('items').order_by('-date')
    
    # Estatísticas
    total_checklists = DailyChecklist.objects.filter(user=user).count()
    completed_checklists = DailyChecklist.objects.filter(
        user=user, 
        completed_at__isnull=False
    ).count()
    
    completion_rate = 0
    if total_checklists > 0:
        completion_rate = round((completed_checklists / total_checklists) * 100)
    
    # Templates criados pelo usuário
    from core.models import ChecklistTemplate
    user_templates = ChecklistTemplate.objects.filter(created_by=user, is_active=True).prefetch_related('items')
    
    # Estatísticas para supervisores e usuários padrões que criaram checklists
    sector_stats = {}
    if hasattr(sector_checklists, 'exists') and sector_checklists.exists():
        total_sector_checklists = sector_checklists.count()
        completed_sector_checklists = sector_checklists.filter(completed_at__isnull=False).count()
        sector_completion_rate = 0
        if total_sector_checklists > 0:
            sector_completion_rate = round((completed_sector_checklists / total_sector_checklists) * 100)
        
        sector_stats = {
            'total': total_sector_checklists,
            'completed': completed_sector_checklists,
            'completion_rate': sector_completion_rate
        }
    
    context = {
        'today_checklist': today_checklist,
        'week_checklists': week_checklists,
        'completion_rate': completion_rate,
        'total_checklists': total_checklists,
        'completed_checklists': completed_checklists,
        'user_templates': user_templates,
        'is_supervisor': is_supervisor,
        'can_create_checklist': can_create_checklist,
        'sector_checklists': sector_checklists,
        'sector_stats': sector_stats,
        'today': today,
    }
    return render(request, 'checklist/dashboard.html', context)


@login_required
def sector_checklists_view(request):
    """View para supervisores gerenciarem checklists do setor"""
    from core.models import DailyChecklist
    from django.utils import timezone
    from datetime import date, timedelta, datetime
    
    user = request.user
    is_supervisor = user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or user.is_staff
    is_superadmin = user.hierarchy == 'SUPERADMIN'

    if not is_supervisor:
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('checklist_dashboard')

    # SUPERADMIN pode ver todos os setores, outros precisam estar vinculados a pelo menos um setor
    user_sectors = user.sectors.all()
    if not is_superadmin and not user_sectors.exists() and not user.sector:
        messages.error(request, 'Você precisa estar vinculado a um setor para gerenciar checklists.')
        return redirect('checklist_dashboard')

    # Filtros
    date_filter = request.GET.get('date', '')
    user_filter = request.GET.get('user', '')
    status_filter = request.GET.get('status', '')
    
    # Data padrão (últimos 30 dias)
    today = date.today()
    start_date = today - timedelta(days=30)
    
    if date_filter:
        try:
            filter_date = datetime.strptime(date_filter, '%Y-%m-%d').date()
            start_date = filter_date
        except ValueError:
            pass
    
    # Determinar usuários baseado na hierarquia
    if is_superadmin:
        # SUPERADMIN vê checklists de todos os setores
        sector_users = User.objects.exclude(id=user.id)
        checklists_query = DailyChecklist.objects.filter(
            date__gte=start_date
        ).select_related('user', 'template', 'user__sector').prefetch_related('items')
    else:
        # Supervisores veem checklists de todos os seus setores (tanto sectors quanto sector principal)
        from django.db.models import Q
        
        # Criar filtro para todos os setores do usuário
        sector_filter = Q()
        
        # Adicionar setores múltiplos
        if user_sectors.exists():
            sector_filter |= Q(sectors__in=user_sectors)
        
        # Adicionar setor principal se existir
        if user.sector:
            sector_filter |= Q(sector=user.sector)
        
        # Buscar usuários dos setores
        sector_users = User.objects.filter(sector_filter).exclude(id=user.id).distinct()
        
        checklists_query = DailyChecklist.objects.filter(
            user__in=sector_users,
            date__gte=start_date
        ).select_related('user', 'template', 'user__sector').prefetch_related('items')    # Aplicar filtros
    if user_filter:
        checklists_query = checklists_query.filter(user_id=user_filter)
    
    if status_filter == 'completed':
        checklists_query = checklists_query.filter(completed_at__isnull=False)
    elif status_filter == 'pending':
        checklists_query = checklists_query.filter(completed_at__isnull=True)
    
    checklists = checklists_query.order_by('-date', '-created_at')
    
    # Estatísticas
    total_checklists = checklists.count()
    completed_checklists = checklists.filter(completed_at__isnull=False).count()
    completion_rate = 0
    if total_checklists > 0:
        completion_rate = round((completed_checklists / total_checklists) * 100)
    
    # Determinar nome dos setores para o título
    if is_superadmin:
        sector_name = 'Todos os Setores'
    else:
        # Mostrar todos os setores do usuário
        sector_names = []
        if user_sectors.exists():
            sector_names.extend([sector.name for sector in user_sectors])
        if user.sector and user.sector.name not in sector_names:
            sector_names.append(user.sector.name)
        
        if sector_names:
            sector_name = ', '.join(sector_names)
        else:
            sector_name = 'Setor'

    context = {
        'checklists': checklists,
        'sector_users': sector_users,
        'total_checklists': total_checklists,
        'completed_checklists': completed_checklists,
        'completion_rate': completion_rate,
        'date_filter': date_filter,
        'user_filter': user_filter,
        'status_filter': status_filter,
        'sector_name': sector_name,
        'is_superadmin': is_superadmin,
    }
    
    return render(request, 'checklist/sector_management.html', context)


@login_required
def checklist_detail_view(request, checklist_id):
    """Detalhes de um checklist específico"""
    from core.models import DailyChecklist
    from django.db import models
    from django.http import Http404
    from django.contrib import messages
    
    user = request.user
    
    try:
        # Primeiro verifica se o checklist existe
        checklist_exists = DailyChecklist.objects.filter(id=checklist_id).exists()
        if not checklist_exists:
            raise Http404("Checklist não encontrado")
        
        # Lógica de permissões por hierarquia
        if user.hierarchy in ['SUPERADMIN', 'ADMIN']:
            # SuperAdmins e Admins podem ver qualquer checklist
            checklist = DailyChecklist.objects.get(id=checklist_id)
        
        elif user.hierarchy in ['SUPERVISOR', 'ADMINISTRATIVO'] or user.is_staff:
            # Supervisores podem ver:
            # 1. Seus próprios checklists
            # 2. Checklists que criaram
            # 3. Checklists de usuários do seu setor
            checklist_query = DailyChecklist.objects.filter(
                id=checklist_id
            ).filter(
                models.Q(user=user) |                          # Próprios checklists
                models.Q(created_by=user) |                    # Checklists que criou
                models.Q(user__sector=user.sector)             # Checklists do seu setor
            )
            
            if not checklist_query.exists():
                messages.error(request, 'Você não tem permissão para visualizar este checklist.')
                return redirect('checklist_dashboard')
            
            checklist = checklist_query.first()
        
        else:
            # Usuários comuns podem ver:
            # 1. Seus próprios checklists
            # 2. Checklists que criaram para outros usuários padrões do mesmo setor
            checklist_query = DailyChecklist.objects.filter(
                id=checklist_id
            ).filter(
                models.Q(user=user) |                          # Próprios checklists
                models.Q(created_by=user)                      # Checklists que criou
            )
            
            if not checklist_query.exists():
                messages.error(request, 'Você não tem permissão para visualizar este checklist.')
                return redirect('checklist_dashboard')
            
            checklist = checklist_query.first()
                
    except DailyChecklist.DoesNotExist:
        raise Http404("Checklist não encontrado")
    
    # Carregar itens com evidências
    items = checklist.items.prefetch_related('evidences').all().order_by('order', 'title')
    
    # Verificar se pode editar (dono do checklist ou quem criou)
    can_edit = (
        user == checklist.user or
        user == checklist.created_by or
        user.hierarchy in ['SUPERADMIN', 'ADMIN'] or
        (user.hierarchy in ['SUPERVISOR', 'ADMINISTRATIVO'] and checklist.user.sector == user.sector)
    )
    
    context = {
        'checklist': checklist,
        'items': items,
        'completion_percentage': checklist.get_completion_percentage(),
        'can_edit': can_edit,
    }
    return render(request, 'checklist/detail.html', context)


@login_required
@require_POST
def update_checklist_item_status(request, item_id):
    """Atualizar status de um item do checklist"""
    from core.models import ChecklistItem
    
    try:
        item = get_object_or_404(
            ChecklistItem,
            id=item_id,
            checklist__user=request.user
        )
        
        # Verificar se é atualização de "Não se aplica"
        is_not_applicable = request.POST.get('is_not_applicable')
        if is_not_applicable is not None:
            item.is_not_applicable = is_not_applicable == 'true'
            if item.is_not_applicable:
                item.status = 'NOT_APPLICABLE'
                item.custom_status = ''
            item.save()
            
            message = f'Item "{item.title}" marcado como {"não aplicável" if item.is_not_applicable else "aplicável"}!'
            
            return JsonResponse({
                'success': True,
                'is_not_applicable': item.is_not_applicable,
                'message': message
            })
        
        # Atualização de status
        new_status = request.POST.get('status')
        
        # Verificar se é status personalizado ou padrão
        if new_status.startswith('CUSTOM_'):
            # Status personalizado
            item.custom_status = new_status
            item.status = 'DONE'  # Marcar como concluído para cálculos
            item.is_not_applicable = False
        else:
            # Status padrão
            if new_status not in ['PENDING', 'DOING', 'DONE']:
                return JsonResponse({'success': False, 'error': 'Status inválido'})
            
            item.status = new_status
            item.custom_status = ''
            item.is_not_applicable = False
        
        item.save()
        
        # Recalcular porcentagem de conclusão
        completion_percentage = item.checklist.get_completion_percentage()
        is_completed = item.checklist.completed_at is not None
        
        return JsonResponse({
            'success': True,
            'new_status': new_status,
            'completion_percentage': completion_percentage,
            'is_completed': is_completed,
            'message': f'✅ Item "{item.title}" atualizado!'
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


@login_required
@require_POST
def delete_checklist(request, checklist_id):
    """Excluir um checklist (apenas o próprio usuário ou superiores)"""
    from core.models import DailyChecklist
    from django.db import models
    
    user = request.user
    
    try:
        # Lógica de permissões por hierarquia
        user_hierarchy = getattr(user, 'hierarchy', None)
        
        if user_hierarchy in ['SUPERADMIN', 'ADMIN']:
            # SuperAdmins e Admins podem excluir qualquer checklist
            checklist = get_object_or_404(DailyChecklist, id=checklist_id)
        
        elif user_hierarchy in ['SUPERVISOR', 'ADMINISTRATIVO'] or user.is_staff:
            # Supervisores podem excluir:
            # 1. Seus próprios checklists
            # 2. Checklists que criaram
            # 3. Checklists de usuários do seu setor
            checklist_query = DailyChecklist.objects.filter(
                id=checklist_id
            ).filter(
                models.Q(user=user) |                          # Próprios checklists
                models.Q(created_by=user) |                    # Checklists que criou
                models.Q(user__sector=user.sector)             # Checklists do seu setor
            )
            
            if not checklist_query.exists():
                messages.error(request, 'Você não tem permissão para excluir este checklist.')
                return redirect('checklist_dashboard')
            
            checklist = checklist_query.first()
        
        else:
            # Usuários comuns só podem excluir seus próprios checklists
            checklist = get_object_or_404(DailyChecklist, id=checklist_id, user=user)
        
        # Armazenar informações antes de excluir
        checklist_title = checklist.title
        checklist_date = checklist.date.strftime('%d/%m/%Y')
        
        # Excluir o checklist (cascade irá excluir os itens automaticamente)
        checklist.delete()
        
        messages.success(request, f'✅ Checklist "{checklist_title}" de {checklist_date} excluído com sucesso!')
        return redirect('checklist_dashboard')
        
    except DailyChecklist.DoesNotExist:
        messages.error(request, 'Checklist não encontrado.')
        return redirect('checklist_dashboard')
    except Exception as e:
        messages.error(request, f'Erro ao excluir checklist: {str(e)}')
        return redirect('checklist_dashboard')


@login_required
@require_POST
def api_upload_checklist_item_evidence(request, item_id):
    """API para upload de evidências (imagens, vídeos, documentos) de itens de checklist"""
    from core.models import ChecklistItem, ChecklistItemEvidence
    from django.db import models
    
    try:
        item = ChecklistItem.objects.select_related('checklist', 'checklist__user', 'checklist__created_by').get(id=item_id)
    except ChecklistItem.DoesNotExist:
        return JsonResponse({'error': 'Item não encontrado'}, status=404)
    
    user = request.user
    checklist = item.checklist
    
    # Verificar permissão
    can_upload = (
        user == checklist.user or  # É o dono do checklist
        user == checklist.created_by or  # É quem criou/atribuiu
        user.hierarchy in ['SUPERADMIN', 'ADMIN'] or
        (user.hierarchy in ['SUPERVISOR', 'ADMINISTRATIVO'] and checklist.user.sector == user.sector)
    )
    
    if not can_upload:
        return JsonResponse({'error': 'Você não tem permissão para enviar evidências neste item.'}, status=403)
    
    files = request.FILES.getlist('files')
    
    if not files:
        return JsonResponse({'error': 'Nenhum arquivo enviado.'}, status=400)
    
    uploaded = []
    
    for file in files:
        # Determinar o tipo de evidência
        content_type = file.content_type.lower()
        
        if content_type.startswith('image/'):
            evidence_type = 'image'
        elif content_type.startswith('video/'):
            evidence_type = 'video'
        else:
            evidence_type = 'document'
        
        # Criar a evidência
        evidence = ChecklistItemEvidence.objects.create(
            item=item,
            evidence_type=evidence_type,
            file=file,
            original_filename=file.name,
            uploaded_by=user,
            order=item.evidences.count()
        )
        
        uploaded.append({
            'id': evidence.id,
            'type': evidence_type,
            'filename': evidence.original_filename or file.name,
            'url': evidence.file.url if evidence.file else None,
            'icon': evidence.get_file_icon()
        })
    
    return JsonResponse({
        'success': True,
        'message': f'{len(uploaded)} arquivo(s) enviado(s) com sucesso!',
        'files': uploaded
    })


@login_required
@require_POST
def api_delete_checklist_item_evidence(request, evidence_id):
    """API para deletar uma evidência de item de checklist"""
    from core.models import ChecklistItemEvidence
    from django.db import models
    
    try:
        evidence = ChecklistItemEvidence.objects.select_related(
            'item', 'item__checklist', 'item__checklist__user', 'item__checklist__created_by'
        ).get(id=evidence_id)
    except ChecklistItemEvidence.DoesNotExist:
        return JsonResponse({'error': 'Evidência não encontrada'}, status=404)
    
    user = request.user
    checklist = evidence.item.checklist
    
    # Verificar permissão
    can_delete = (
        user == checklist.user or  # É o dono do checklist
        user == checklist.created_by or  # É quem criou/atribuiu
        user == evidence.uploaded_by or  # É quem enviou a evidência
        user.hierarchy in ['SUPERADMIN', 'ADMIN'] or
        (user.hierarchy in ['SUPERVISOR', 'ADMINISTRATIVO'] and checklist.user.sector == user.sector)
    )
    
    if not can_delete:
        return JsonResponse({'error': 'Você não tem permissão para excluir esta evidência.'}, status=403)
    
    # Deletar o arquivo do S3/storage
    if evidence.file:
        evidence.file.delete(save=False)
    
    # Deletar o registro
    evidence.delete()
    
    return JsonResponse({
        'success': True,
        'message': 'Evidência excluída com sucesso!'
    })


# ===== ATIVIDADES/TAREFAS VIEWS =====
def pode_excluir_tarefa(user, task):
    """Quem apaga uma tarefa: a gestão ou quem a criou.

    O responsável pela tarefa NÃO entra: apagar uma tarefa que o gestor
    atribuiu apagaria o registro do lado de quem cobrou. Quem criou a própria
    tarefa continua podendo apagá-la, que é o caso da grande maioria delas.

    A regra fica aqui para a tela e o endpoint responderem a mesma coisa —
    botão que aparece e depois recusa é pior do que botão que não aparece.
    """
    if not (user and user.is_authenticated and task):
        return False
    if user.is_staff or user.hierarchy in ('SUPERVISOR', 'ADMIN', 'SUPERADMIN',
                                           'ADMINISTRATIVO'):
        return True
    return task.created_by_id == user.id


@login_required
def tasks_dashboard_view(request):
    """As tarefas do dia — as que foram marcadas na agenda para aquela data.

    A tela era a lista inteira de tarefas da pessoa, o que com o tempo virou
    uma pilha sem ordem de leitura. Agora ela responde "o que eu tenho hoje?",
    com navegação para os outros dias.

    Duas coisas continuam fora do recorte do dia, de propósito, porque some com
    trabalho de verdade se saírem:

    * **atrasadas** — são de dias anteriores por definição; filtrar pelo dia
      escondia 163 tarefas em aberto de uma vez;
    * **sem prazo** — não pertencem a dia nenhum e sumiriam de todas as telas.
      Aparecem só no dia de hoje, para não repetirem em toda data visitada.
    """
    from core.models import TaskActivity
    from django.utils import timezone
    from datetime import date, timedelta

    user = request.user
    today = timezone.now()
    hoje = timezone.localdate()

    dia = parse_date(request.GET.get('dia') or '') or hoje
    e_hoje = (dia == hoje)

    # Tarefas do usuário
    user_tasks = TaskActivity.objects.filter(assigned_to=user)
    do_dia = user_tasks.filter(due_date__date=dia)

    # Separar por status, dentro do dia escolhido
    pending_tasks = do_dia.filter(status='PENDING').order_by('due_date')
    doing_tasks = do_dia.filter(status='DOING').order_by('due_date')
    done_tasks = do_dia.filter(status='DONE').order_by('-completed_at')

    # Tarefas em atraso: sempre todas, não só as do dia.
    overdue_tasks = user_tasks.filter(
        status__in=['PENDING', 'DOING'],
        due_date__lt=today
    ).order_by('due_date')

    sem_prazo = (user_tasks.filter(due_date__isnull=True)
                 .exclude(status='DONE').order_by('-created_at')
                 if e_hoje else TaskActivity.objects.none())

    # Estatísticas
    total_tasks = user_tasks.count()
    completed_tasks = user_tasks.filter(status='DONE').count()
    completion_rate = 0
    if total_tasks > 0:
        completion_rate = round((completed_tasks / total_tasks) * 100)
    
    # O template não chama função com argumento, então a permissão de cada
    # tarefa é resolvida aqui, uma vez por card.
    pending_tasks = list(pending_tasks)
    doing_tasks = list(doing_tasks)
    done_tasks = list(done_tasks)
    overdue_tasks = list(overdue_tasks)
    sem_prazo = list(sem_prazo)
    for grupo in (pending_tasks, doing_tasks, done_tasks, overdue_tasks, sem_prazo):
        for tarefa in grupo:
            tarefa.pode_apagar = pode_excluir_tarefa(user, tarefa)

    context = {
        'dia': dia,
        'e_hoje': e_hoje,
        'dia_anterior': dia - timedelta(days=1),
        'dia_seguinte': dia + timedelta(days=1),
        'hoje': hoje,
        'sem_prazo': sem_prazo,
        'total_do_dia': len(pending_tasks) + len(doing_tasks) + len(done_tasks),
        'pending_tasks': pending_tasks,
        'doing_tasks': doing_tasks,
        'done_tasks': done_tasks,
        'overdue_tasks': overdue_tasks,
        'completion_rate': completion_rate,
        'total_tasks': total_tasks,
        'completed_tasks': completed_tasks,
    }
    return render(request, 'tasks/dashboard.html', context)


@login_required
@require_POST
def update_task_status(request, task_id):
    """Atualizar status de uma tarefa"""
    from core.models import TaskActivity
    
    try:
        task = get_object_or_404(
            TaskActivity,
            id=task_id,
            assigned_to=request.user
        )
        
        new_status = request.POST.get('status')
        if new_status not in ['PENDING', 'DOING', 'DONE']:
            return JsonResponse({'success': False, 'error': 'Status inválido'})
        
        task.status = new_status
        task.save()
        
        return JsonResponse({
            'success': True,
            'new_status': new_status,
            'message': f'Tarefa "{task.title}" atualizada!'
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


# ===== VIEWS ADMINISTRATIVAS PARA SUPERVISORES =====
@login_required
def manage_checklists_view(request):
    """Gerenciar templates de checklist"""
    # Supervisores podem ver todos os templates, usuários comuns só os seus próprios
    is_supervisor = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_staff
    """Gerenciar templates de checklist (apenas supervisores)"""
    from core.models import ChecklistTemplate, ChecklistTemplateItem
    from django.db.models import Q
    
    if request.method == 'POST' and is_supervisor:
        # Criar novo template de checklist (apenas supervisores)
        title = request.POST.get('title')
        description = request.POST.get('description')
        use_custom_statuses = request.POST.get('use_custom_statuses') == 'on'
        
        if title:
            template = ChecklistTemplate.objects.create(
                title=title,
                description=description,
                created_by=request.user,
                use_custom_statuses=use_custom_statuses
            )
            
            # Processar status personalizados se habilitado
            if use_custom_statuses:
                custom_statuses = []
                status_counter = 1
                
                while True:
                    label = request.POST.get(f'custom_status_label_{status_counter}')
                    if not label:
                        break
                    
                    icon = request.POST.get(f'custom_status_icon_{status_counter}', 'fas fa-star')
                    color = request.POST.get(f'custom_status_color_{status_counter}', 'blue')
                    
                    custom_statuses.append({
                        'value': f'CUSTOM_{status_counter}',
                        'label': label,
                        'icon': icon,
                        'color': color
                    })
                    
                    status_counter += 1
                
                template.custom_statuses = custom_statuses
                template.save()
            
            # Adicionar itens se fornecidos
            items = request.POST.getlist('items[]')
            for i, item_title in enumerate(items):
                if item_title.strip():
                    ChecklistTemplateItem.objects.create(
                        template=template,
                        title=item_title.strip(),
                        order=i + 1
                    )
            
            messages.success(request, f'✅ Template "{title}" criado com sucesso!')
            return redirect('manage_checklists')
        else:
            messages.error(request, 'Nome do template é obrigatório!')
    
    # SUPERADMIN vê todos os templates
    # Outros usuários veem templates de todos os setores onde participam
    if request.user.hierarchy == 'SUPERADMIN' or request.user.is_staff:
        templates = ChecklistTemplate.objects.all().prefetch_related('items').order_by('-created_at')
    else:
        # Usuários veem templates de todos os setores onde participam
        user_sectors = []
        if request.user.sector:
            user_sectors.append(request.user.sector)
        user_sectors.extend(request.user.sectors.all())
        
        templates = ChecklistTemplate.objects.filter(
            Q(created_by=request.user) | 
            Q(created_by__sector__in=user_sectors) |
            Q(created_by__sectors__in=user_sectors)
        ).distinct().prefetch_related('items').order_by('-created_at')
    
    context = {
        'templates': templates,
        'is_supervisor': is_supervisor,
    }
    return render(request, 'admin_panel/manage_checklists.html', context)


def create_recurring_checklists(parent_checklist, template=None):
    """Cria checklists recorrentes baseado no tipo de repetição"""
    from core.models import ChecklistItem, DailyChecklist
    from datetime import date, timedelta
    
    created_count = 0
    start_date = parent_checklist.date + timedelta(days=1)  # Começa no dia seguinte
    
    if parent_checklist.repeat_type == 'DAILY':
        # Repetir todos os dias por 30 dias
        end_date = parent_checklist.repeat_end_date or (start_date + timedelta(days=29))
        current_date = start_date
        
        while current_date <= end_date:
            recurring_checklist = DailyChecklist.objects.create(
                user=parent_checklist.user,
                template=parent_checklist.template,
                title=parent_checklist.title,
                date=current_date,
                repeat_type='NONE',  # Instâncias não repetem
                is_recurring_instance=True,
                parent_checklist=parent_checklist,
                created_by=parent_checklist.created_by
            )
            
            # Copiar itens
            for item in parent_checklist.items.all():
                ChecklistItem.objects.create(
                    checklist=recurring_checklist,
                    title=item.title,
                    description=item.description,
                    order=item.order,
                    is_required=item.is_required
                )
            
            created_count += 1
            current_date += timedelta(days=1)
    
    elif parent_checklist.repeat_type == 'WEEKDAYS':
        # Repetir por 30 dias exceto finais de semana
        end_date = parent_checklist.repeat_end_date or (start_date + timedelta(days=42))  # Mais dias para compensar fins de semana
        current_date = start_date
        weekdays_created = 0
        
        while current_date <= end_date and weekdays_created < 30:
            # Pular fins de semana (5=sábado, 6=domingo)
            if current_date.weekday() < 5:
                recurring_checklist = DailyChecklist.objects.create(
                    user=parent_checklist.user,
                    template=parent_checklist.template,
                    title=parent_checklist.title,
                    date=current_date,
                    repeat_type='NONE',
                    is_recurring_instance=True,
                    parent_checklist=parent_checklist,
                    created_by=parent_checklist.created_by
                )
                
                # Copiar itens
                for item in parent_checklist.items.all():
                    ChecklistItem.objects.create(
                        checklist=recurring_checklist,
                        title=item.title,
                        description=item.description,
                        order=item.order,
                        is_required=item.is_required
                    )
                
                created_count += 1
                weekdays_created += 1
            
            current_date += timedelta(days=1)
    
    elif parent_checklist.repeat_type == 'CUSTOM_DAYS':
        # Repetir em dias específicos da semana
        end_date = parent_checklist.repeat_end_date or (start_date + timedelta(days=90))  # 3 meses por padrão
        current_date = start_date
        
        # Converter dias selecionados para inteiros
        selected_days = [int(day) for day in parent_checklist.repeat_days if day.isdigit()]
        
        while current_date <= end_date:
            if current_date.weekday() in selected_days:
                recurring_checklist = DailyChecklist.objects.create(
                    user=parent_checklist.user,
                    template=parent_checklist.template,
                    title=parent_checklist.title,
                    date=current_date,
                    repeat_type='NONE',
                    is_recurring_instance=True,
                    parent_checklist=parent_checklist,
                    created_by=parent_checklist.created_by
                )
                
                # Copiar itens
                for item in parent_checklist.items.all():
                    ChecklistItem.objects.create(
                        checklist=recurring_checklist,
                        title=item.title,
                        description=item.description,
                        order=item.order,
                        is_required=item.is_required
                    )
                
                created_count += 1
            
            current_date += timedelta(days=1)
    
    return created_count


@login_required
def create_daily_checklist(request):
    """Criar checklist diário para usuários"""
    from core.models import ChecklistTemplate, DailyChecklist, ChecklistItem
    from datetime import date, timedelta
    
    user = request.user
    is_supervisor = user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or user.is_staff
    # Usuários padrões também podem criar checklists para outros usuários padrões do mesmo setor
    can_create_checklist = is_supervisor or (user.hierarchy == 'PADRAO' and (user.sector or user.sectors.exists()))
    
    if not can_create_checklist:
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    
    if request.method == 'POST':
        # Verificar se é criação baseada em template ou customizada
        creation_type = request.POST.get('creation_type', 'template')
        user_ids = request.POST.getlist('user_ids')
        checklist_date = request.POST.get('date', date.today().isoformat())
        repeat_type = request.POST.get('repeat_type', 'NONE')
        repeat_days = request.POST.getlist('repeat_days[]')  # Dias da semana selecionados
        repeat_end_date = request.POST.get('repeat_end_date')
        
        if not user_ids:
            messages.error(request, 'Selecione pelo menos um usuário!')
            return redirect('create_daily_checklist')
        
        try:
            target_date = date.fromisoformat(checklist_date)
            created_count = 0
            
            if creation_type == 'template':
                template_id = request.POST.get('template_id')
                if not template_id:
                    messages.error(request, 'Selecione um template!')
                    return redirect('create_daily_checklist')
                
                template = ChecklistTemplate.objects.get(id=template_id)
                
                for user_id in user_ids:
                    user = User.objects.get(id=user_id)
                    
                    # Verificar se já existe checklist para esta data
                    if DailyChecklist.objects.filter(user=user, template=template, date=target_date).exists():
                        continue
                    
                    # Criar checklist principal
                    daily_checklist = DailyChecklist.objects.create(
                        user=user,
                        template=template,
                        title=template.title,
                        date=target_date,
                        repeat_daily=(repeat_type != 'NONE'),
                        repeat_type=repeat_type,
                        repeat_days=repeat_days if repeat_type == 'CUSTOM_DAYS' else [],
                        repeat_end_date=date.fromisoformat(repeat_end_date) if repeat_end_date else None,
                        created_by=request.user
                    )
                    
                    # Criar itens baseados no template
                    for template_item in template.items.all():
                        ChecklistItem.objects.create(
                            checklist=daily_checklist,
                            title=template_item.title,
                            description=template_item.description,
                            order=template_item.order
                        )
                    
                    # Criar checklists recorrentes se necessário
                    if repeat_type != 'NONE':
                        created_count += create_recurring_checklists(daily_checklist, template)
                    else:
                        created_count += 1
            
            else:  # creation_type == 'custom'
                custom_title = request.POST.get('custom_title')
                custom_items = request.POST.getlist('custom_items[]')
                
                if not custom_title or not custom_items:
                    messages.error(request, 'Título e itens são obrigatórios para checklist customizado!')
                    return redirect('create_daily_checklist')
                
                for user_id in user_ids:
                    user = User.objects.get(id=user_id)
                    
                    # Verificar se já existe checklist com este título para esta data
                    if DailyChecklist.objects.filter(user=user, title=custom_title, date=target_date).exists():
                        continue
                    
                    # Criar checklist customizado
                    daily_checklist = DailyChecklist.objects.create(
                        user=user,
                        title=custom_title,
                        date=target_date,
                        repeat_daily=(repeat_type != 'NONE'),
                        repeat_type=repeat_type,
                        repeat_days=repeat_days if repeat_type == 'CUSTOM_DAYS' else [],
                        repeat_end_date=date.fromisoformat(repeat_end_date) if repeat_end_date else None,
                        created_by=request.user
                    )
                    
                    # Criar itens customizados
                    for i, item_title in enumerate(custom_items):
                        if item_title.strip():
                            ChecklistItem.objects.create(
                                checklist=daily_checklist,
                                title=item_title.strip(),
                                order=i + 1
                            )
                    
                    # Criar checklists recorrentes se necessário
                    if repeat_type != 'NONE':
                        created_count += create_recurring_checklists(daily_checklist)
                    else:
                        created_count += 1
            
            # Implementar lógica de repetição
            if repeat_type != 'none' and created_count > 0:
                repeat_count = 0
                
                # Mapear dias da semana
                weekday_map = {
                    'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3,
                    'friday': 4, 'saturday': 5, 'sunday': 6
                }
                
                # Gerar datas para repetição
                future_dates = []
                current_date = target_date + timedelta(days=1)
                end_date = target_date + timedelta(days=30)
                
                if repeat_type == 'daily':
                    # Repetir todos os dias
                    while current_date <= end_date:
                        future_dates.append(current_date)
                        current_date += timedelta(days=1)
                elif repeat_type in weekday_map:
                    # Repetir em dia específico da semana
                    target_weekday = weekday_map[repeat_type]
                    while current_date <= end_date:
                        if current_date.weekday() == target_weekday:
                            future_dates.append(current_date)
                        current_date += timedelta(days=1)
                
                # Criar checklists para as datas futuras
                for future_date in future_dates:
                    for user_id in user_ids:
                        user = User.objects.get(id=user_id)
                        
                        # Verificar se já existe checklist para esta data
                        if creation_type == 'template':
                            if DailyChecklist.objects.filter(user=user, template=template, date=future_date).exists():
                                continue
                            
                            # Criar checklist repetido
                            future_checklist = DailyChecklist.objects.create(
                                user=user,
                                template=template,
                                title=template.title,
                                date=future_date,
                                repeat_daily=True,
                                created_by=request.user
                            )
                            
                            # Criar itens baseados no template
                            for template_item in template.items.all():
                                ChecklistItem.objects.create(
                                    checklist=future_checklist,
                                    title=template_item.title,
                                    description=template_item.description,
                                    order=template_item.order
                                )
                        else:
                            if DailyChecklist.objects.filter(user=user, title=custom_title, date=future_date).exists():
                                continue
                                
                            # Criar checklist customizado repetido
                            future_checklist = DailyChecklist.objects.create(
                                user=user,
                                title=custom_title,
                                date=future_date,
                                repeat_daily=True,
                                created_by=request.user
                            )
                            
                            # Criar itens customizados
                            for i, item_title in enumerate(custom_items):
                                if item_title.strip():
                                    ChecklistItem.objects.create(
                                        checklist=future_checklist,
                                        title=item_title.strip(),
                                        order=i + 1
                                    )
                        
                        repeat_count += 1
                
                # Mensagem específica para o tipo de repetição
                repeat_labels = {
                    'daily': 'repetição diária',
                    'monday': 'repetição nas segundas-feiras',
                    'tuesday': 'repetição nas terças-feiras', 
                    'wednesday': 'repetição nas quartas-feiras',
                    'thursday': 'repetição nas quintas-feiras',
                    'friday': 'repetição nas sextas-feiras',
                    'saturday': 'repetição nos sábados',
                    'sunday': 'repetição nos domingos'
                }
                repeat_label = repeat_labels.get(repeat_type, 'repetição')
                messages.success(request, f'{created_count} checklist(s) criado(s) com sucesso! {repeat_count} checklist(s) adicionais criados para {repeat_label}.')
            else:
                messages.success(request, f'{created_count} checklist(s) criado(s) com sucesso!')
            
            return redirect('manage_checklists')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar checklists: {str(e)}')
    
    # GET - mostrar formulário
    templates = ChecklistTemplate.objects.all().order_by('title')
    
    # Filtrar usuários por setor para SUPERVISOR, ADMINISTRATIVO e PADRAO
    if user.hierarchy in ['SUPERVISOR', 'ADMINISTRATIVO']:
        # Pegar setores do usuário atual (tanto ManyToMany quanto ForeignKey)
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
        
        if user_sectors:
            # Filtrar usuários que pertencem aos mesmos setores (considerando ambos os campos)
            from django.db.models import Q
            users = User.objects.filter(
                is_staff=False
            ).filter(
                Q(sectors__in=user_sectors) | Q(sector__in=user_sectors)
            ).exclude(
                id=user.id  # Excluir o próprio usuário
            ).distinct().order_by('first_name', 'username')
        else:
            # Se não tem setor definido, não pode criar para ninguém
            users = User.objects.none()
    elif user.hierarchy == 'PADRAO':
        # Usuários padrões só podem criar para outros usuários padrões do mesmo setor
        user_sectors = list(user.sectors.all())
        if user.sector:
            user_sectors.append(user.sector)
        
        if user_sectors:
            from django.db.models import Q
            # Filtrar apenas usuários PADRAO que pertencem aos mesmos setores
            users = User.objects.filter(
                is_staff=False,
                hierarchy='PADRAO'
            ).filter(
                Q(sectors__in=user_sectors) | Q(sector__in=user_sectors)
            ).exclude(
                id=user.id  # Excluir o próprio usuário
            ).distinct().order_by('first_name', 'username')
        else:
            users = User.objects.none()
    else:
        # ADMIN e SUPERADMIN podem criar para todos (exceto eles mesmos)
        users = User.objects.filter(is_staff=False).exclude(id=user.id).order_by('first_name', 'username')
    
    context = {
        'templates': templates,
        'users': users,
        'today': date.today(),
        'is_supervisor': is_supervisor,
    }
    return render(request, 'admin_panel/create_daily_checklist.html', context)


@login_required
def manage_tasks_view(request):
    """Gerenciar tarefas/atividades (apenas supervisores)"""
    if not (request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_staff):
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    """Gerenciar tarefas/atividades (apenas supervisores)"""
    from core.models import TaskActivity, TaskCategory
    from django.db.models import Q
    
    # Filtros
    status_filter = request.GET.get('status', '')
    user_filter = request.GET.get('user', '')
    category_filter = request.GET.get('category', '')
    sector_filter = request.GET.get('sector', '')
    
    # Segmentação por setor
    if request.user.hierarchy == 'SUPERADMIN':
        # SUPERADMIN vê todas as tarefas
        tasks = TaskActivity.objects.all().select_related('assigned_to', 'created_by', 'category')
        all_tasks = TaskActivity.objects.all()
        
        # SUPERADMIN pode filtrar por setor específico
        if sector_filter:
            tasks = tasks.filter(
                Q(assigned_to__sector_id=sector_filter) |
                Q(assigned_to__sectors__id=sector_filter)
            ).distinct()
            all_tasks = all_tasks.filter(
                Q(assigned_to__sector_id=sector_filter) |
                Q(assigned_to__sectors__id=sector_filter)
            ).distinct()
    else:
        # Outros usuários só veem tarefas do seu setor ou que criaram
        user_sectors = []
        if request.user.sector:
            user_sectors.append(request.user.sector)
        user_sectors.extend(request.user.sectors.all())
        
        # Filtrar tarefas por setor do usuário atribuído ou criador
        tasks = TaskActivity.objects.filter(
            Q(assigned_to__sector__in=user_sectors) |
            Q(assigned_to__sectors__in=user_sectors) |
            Q(created_by=request.user)
        ).distinct().select_related('assigned_to', 'created_by', 'category')
        
        all_tasks = TaskActivity.objects.filter(
            Q(assigned_to__sector__in=user_sectors) |
            Q(assigned_to__sectors__in=user_sectors) |
            Q(created_by=request.user)
        ).distinct()
    
    # Aplicar filtros
    if status_filter:
        tasks = tasks.filter(status=status_filter)
    
    if user_filter:
        tasks = tasks.filter(assigned_to_id=user_filter)
        
    if category_filter:
        tasks = tasks.filter(category_id=category_filter)
    
    tasks = tasks.order_by('-created_at')
    
    # Para estatísticas
    stats = {
        'total': all_tasks.count(),
        'pending': all_tasks.filter(status='PENDING').count(),
        'doing': all_tasks.filter(status='DOING').count(),
        'done': all_tasks.filter(status='DONE').count(),
    }
    
    # Categorias disponíveis para o usuário
    if request.user.hierarchy == 'SUPERADMIN':
        categories = TaskCategory.objects.filter(is_active=True)
    else:
        user_sectors = []
        if request.user.sector:
            user_sectors.append(request.user.sector)
        user_sectors.extend(request.user.sectors.all())
        
        categories = TaskCategory.objects.filter(
            is_active=True,
            sectors__in=user_sectors
        ).distinct()
        
        if not categories.exists():
            categories = TaskCategory.objects.filter(is_active=True, sectors__isnull=True)
    
    # Usuários disponíveis para filtro
    if request.user.hierarchy == 'SUPERADMIN':
        users = User.objects.filter(is_staff=False).order_by('first_name', 'username')
    else:
        # Apenas usuários do mesmo setor
        user_sectors = []
        if request.user.sector:
            user_sectors.append(request.user.sector)
        user_sectors.extend(request.user.sectors.all())
        
        users = User.objects.filter(
            Q(sector__in=user_sectors) |
            Q(sectors__in=user_sectors)
        ).distinct().order_by('first_name', 'username')
    
    # Setores disponíveis (apenas para SUPERADMIN)
    from users.models import Sector
    sectors = Sector.objects.all().order_by('name') if request.user.hierarchy == 'SUPERADMIN' else None
    
    context = {
        'tasks': tasks,
        'users': users,
        'categories': categories,
        'sectors': sectors,
        'stats': stats,
        'status_filter': status_filter,
        'user_filter': user_filter,
        'category_filter': category_filter,
        'sector_filter': sector_filter,
        'STATUS_CHOICES': TaskActivity.STATUS_CHOICES,
        'is_superadmin': request.user.hierarchy == 'SUPERADMIN',
    }
    return render(request, 'admin_panel/manage_tasks.html', context)


@login_required
def task_detail_view(request, task_id):
    """Visualizar detalhes da tarefa com chat"""
    from core.models import TaskActivity, TaskMessage, TaskAttachment, TaskSubtask
    
    task = get_object_or_404(TaskActivity, id=task_id)
    
    # Mensagens da tarefa
    task_messages = task.messages.select_related('user').order_by('created_at')
    
    # Anexos da tarefa
    task_attachments = task.attachments.select_related('uploaded_by').order_by('-uploaded_at')
    
    # Subtarefas
    subtasks = task.subtasks.select_related('completed_by', 'created_by').order_by('order', 'created_at')
    
    # Calcular progresso das subtarefas
    total_subtasks = subtasks.count()
    completed_subtasks = subtasks.filter(is_completed=True).count()
    subtask_progress = round((completed_subtasks / total_subtasks * 100)) if total_subtasks > 0 else 0
    
    # Marcar mensagens como lidas para o usuário atual
    task_messages.filter(is_read=False).exclude(user=request.user).update(is_read=True)
    
    context = {
        'task': task,
        'messages': task_messages,
        'attachments': task_attachments,
        'subtasks': subtasks,
        'subtask_progress': subtask_progress,
        'total_subtasks': total_subtasks,
        'completed_subtasks': completed_subtasks,
        'can_manage': task.can_be_managed_by(request.user),
    }
    
    return render(request, 'tasks/task_detail.html', context)


@login_required
def task_messages_api(request, task_id):
    """API para buscar mensagens da tarefa"""
    from core.models import TaskActivity, TaskMessage
    
    task = get_object_or_404(TaskActivity, id=task_id)
    
    messages = task.messages.select_related('user').order_by('created_at')
    
    messages_data = []
    for message in messages:
        messages_data.append({
            'id': message.id,
            'user': {
                'name': message.user.get_full_name(),
                'id': message.user.id,
            },
            'message': message.message,
            'message_type': message.message_type,
            'created_at': message.created_at.isoformat(),
            'is_own': message.user == request.user,
        })
    
    return JsonResponse({
        'success': True,
        'messages': messages_data
    })


@login_required
@require_POST
def send_task_message(request, task_id):
    """Enviar mensagem para o chat da tarefa"""
    from core.models import TaskActivity, TaskMessage
    
    task = get_object_or_404(TaskActivity, id=task_id)
    
    # Permitir qualquer usuário logado enviar mensagem
    message_text = request.POST.get('message', '').strip()
    if not message_text:
        return JsonResponse({'success': False, 'error': 'Mensagem não pode estar vazia'})
    
    # Criar mensagem
    message = TaskMessage.objects.create(
        task=task,
        user=request.user,
        message=message_text,
        message_type='MESSAGE'
    )
    
    return JsonResponse({
        'success': True,
        'message': {
            'id': message.id,
            'user': {
                'name': request.user.get_full_name(),
                'id': request.user.id,
            },
            'message': message.message,
            'message_type': message.message_type,
            'created_at': message.created_at.isoformat(),
            'is_own': True,
        }
    })


@login_required
@require_POST
def add_task_attachment(request, task_id):
    """Adicionar anexo a uma tarefa existente"""
    from core.models import TaskActivity, TaskAttachment
    
    task = get_object_or_404(TaskActivity, id=task_id)
    
    # Permitir qualquer usuário logado adicionar anexo
    # Verificar se há arquivo
    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'Nenhum arquivo enviado'})
    
    file = request.FILES['file']
    
    # Validar tamanho (máximo 50MB)
    if file.size > 50 * 1024 * 1024:
        return JsonResponse({'success': False, 'error': 'Arquivo muito grande. Máximo 50MB.'})
    
    try:
        # Criar anexo
        attachment = TaskAttachment.objects.create(
            task=task,
            file=file,
            uploaded_by=request.user,
            file_name=file.name,
            file_size=file.size
        )
        
        return JsonResponse({
            'success': True,
            'attachment': {
                'id': attachment.id,
                'file_name': attachment.file_name,
                'file_size': attachment.file_size_formatted,
                'file_url': attachment.file.url,
                'uploaded_by': request.user.get_full_name(),
                'uploaded_at': attachment.uploaded_at.strftime('%d/%m/%Y %H:%M'),
                'is_image': attachment.is_image,
                'is_video': attachment.is_video,
                'is_document': attachment.is_document,
            }
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Erro ao salvar arquivo: {str(e)}'})


@login_required
@require_POST
def delete_task_attachment(request, attachment_id):
    """Deletar anexo de uma tarefa"""
    from core.models import TaskAttachment
    
    attachment = get_object_or_404(TaskAttachment, id=attachment_id)
    task = attachment.task
    
    # Verificar permissão (apenas quem enviou ou quem pode gerenciar a tarefa)
    if not (attachment.uploaded_by == request.user or 
            task.can_be_managed_by(request.user)):
        return JsonResponse({'success': False, 'error': 'Sem permissão'}, status=403)
    
    try:
        # Deletar arquivo físico
        if attachment.file:
            attachment.file.delete()
        
        # Deletar registro
        attachment.delete()
        
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': f'Erro ao deletar arquivo: {str(e)}'})


# ===== SUBTAREFAS API =====
@login_required
def get_task_subtasks(request, task_id):
    """API para buscar subtarefas de uma tarefa"""
    from core.models import TaskActivity, TaskSubtask
    
    task = get_object_or_404(TaskActivity, id=task_id)
    
    subtasks = task.subtasks.select_related('completed_by', 'created_by').order_by('order', 'created_at')
    
    subtasks_data = []
    for subtask in subtasks:
        subtasks_data.append({
            'id': subtask.id,
            'title': subtask.title,
            'is_completed': subtask.is_completed,
            'completed_at': subtask.completed_at.strftime('%d/%m/%Y %H:%M') if subtask.completed_at else None,
            'completed_by': subtask.completed_by.get_full_name() if subtask.completed_by else None,
            'created_by': subtask.created_by.get_full_name(),
            'created_at': subtask.created_at.strftime('%d/%m/%Y %H:%M'),
        })
    
    # Calcular progresso
    total = len(subtasks_data)
    completed = sum(1 for s in subtasks_data if s['is_completed'])
    progress = round((completed / total * 100)) if total > 0 else 0
    
    return JsonResponse({
        'success': True,
        'subtasks': subtasks_data,
        'progress': progress,
        'total': total,
        'completed': completed
    })


@login_required
@require_POST
def add_task_subtask(request, task_id):
    """Adicionar subtarefa a uma tarefa"""
    from core.models import TaskActivity, TaskSubtask
    
    task = get_object_or_404(TaskActivity, id=task_id)
    
    # Verificar permissão (criador, responsável ou gerenciador)
    if not (request.user == task.created_by or 
            request.user == task.assigned_to or 
            task.can_be_managed_by(request.user)):
        return JsonResponse({'success': False, 'error': 'Sem permissão'}, status=403)
    
    title = request.POST.get('title', '').strip()
    if not title:
        return JsonResponse({'success': False, 'error': 'Título da subtarefa é obrigatório'})
    
    # Obter próxima ordem
    max_order = task.subtasks.aggregate(max_order=Max('order'))['max_order'] or 0
    
    subtask = TaskSubtask.objects.create(
        task=task,
        title=title,
        order=max_order + 1,
        created_by=request.user
    )
    
    return JsonResponse({
        'success': True,
        'subtask': {
            'id': subtask.id,
            'title': subtask.title,
            'is_completed': subtask.is_completed,
            'created_by': request.user.get_full_name(),
            'created_at': subtask.created_at.strftime('%d/%m/%Y %H:%M'),
        }
    })


@login_required
@require_POST
def toggle_task_subtask(request, subtask_id):
    """Alternar status de conclusão de uma subtarefa"""
    from core.models import TaskSubtask
    
    subtask = get_object_or_404(TaskSubtask, id=subtask_id)
    task = subtask.task
    
    # Verificar permissão (criador, responsável ou gerenciador)
    if not (request.user == task.created_by or 
            request.user == task.assigned_to or 
            task.can_be_managed_by(request.user)):
        return JsonResponse({'success': False, 'error': 'Sem permissão'}, status=403)
    
    if subtask.is_completed:
        subtask.mark_incomplete()
    else:
        subtask.mark_completed(request.user)
    
    # Calcular novo progresso
    total = task.subtasks.count()
    completed = task.subtasks.filter(is_completed=True).count()
    progress = round((completed / total * 100)) if total > 0 else 0
    
    return JsonResponse({
        'success': True,
        'subtask': {
            'id': subtask.id,
            'is_completed': subtask.is_completed,
            'completed_at': subtask.completed_at.strftime('%d/%m/%Y %H:%M') if subtask.completed_at else None,
            'completed_by': subtask.completed_by.get_full_name() if subtask.completed_by else None,
        },
        'progress': progress,
        'total': total,
        'completed': completed
    })


@login_required
@require_POST
def delete_task_subtask(request, subtask_id):
    """Deletar uma subtarefa"""
    from core.models import TaskSubtask
    
    subtask = get_object_or_404(TaskSubtask, id=subtask_id)
    task = subtask.task
    
    # Verificar permissão (criador da subtarefa, criador da tarefa ou gerenciador)
    if not (request.user == subtask.created_by or 
            request.user == task.created_by or 
            task.can_be_managed_by(request.user)):
        return JsonResponse({'success': False, 'error': 'Sem permissão'}, status=403)
    
    subtask.delete()
    
    # Calcular novo progresso
    total = task.subtasks.count()
    completed = task.subtasks.filter(is_completed=True).count()
    progress = round((completed / total * 100)) if total > 0 else 0
    
    return JsonResponse({
        'success': True,
        'progress': progress,
        'total': total,
        'completed': completed
    })


@login_required
def create_task_view(request):
    """Criar nova tarefa/atividade"""
    if not (request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_staff):
        messages.error(request, 'Você não tem permissão para acessar esta página.')
        return redirect('dashboard')
    """Criar nova tarefa/atividade"""
    from core.models import TaskActivity, TaskAttachment
    from datetime import datetime
    
    if request.method == 'POST':
        title = request.POST.get('title')
        description = request.POST.get('description')
        assigned_to_id = request.POST.get('assigned_to')
        due_date = request.POST.get('due_date')
        priority = request.POST.get('priority', 'MEDIUM')
        
        if not title or not assigned_to_id:
            messages.error(request, 'Título e usuário são obrigatórios!')
            return redirect('create_task')
        
        try:
            assigned_user = User.objects.get(id=assigned_to_id)
            
            task = TaskActivity.objects.create(
                title=title,
                description=description,
                assigned_to=assigned_user,
                created_by=request.user,
                priority=priority,
                due_date=datetime.fromisoformat(due_date) if due_date else None
            )
            
            # Processar anexos
            attachments = request.FILES.getlist('attachments')
            for attachment in attachments:
                TaskAttachment.objects.create(
                    task=task,
                    file=attachment,
                    uploaded_by=request.user,
                    file_name=attachment.name,
                    file_size=attachment.size
                )
            
            messages.success(request, f'Tarefa "{title}" criada com sucesso!')
            return redirect('manage_tasks')
            
        except Exception as e:
            messages.error(request, f'Erro ao criar tarefa: {str(e)}')
    
    # Apenas SUPERADMINs podem atribuir tarefas para qualquer pessoa
    if request.user.hierarchy == 'SUPERADMIN':
        # SUPERADMIN pode criar para todos (exceto ele mesmo)
        users_qs = User.objects.filter(is_staff=False).exclude(id=request.user.id).order_by('first_name', 'username')
    else:
        # Outros usuários só podem criar para pessoas do seu setor
        # Pegar setores do usuário atual (tanto ManyToMany quanto ForeignKey)
        user_sectors = list(request.user.sectors.all())
        if request.user.sector:
            user_sectors.append(request.user.sector)
        
        if user_sectors:
            # Filtrar usuários que pertencem aos mesmos setores (considerando ambos os campos)
            from django.db.models import Q
            users_qs = User.objects.filter(
                is_staff=False
            ).filter(
                Q(sectors__in=user_sectors) | Q(sector__in=user_sectors)
            ).exclude(
                id=request.user.id  # Excluir o próprio usuário
            ).distinct().order_by('first_name', 'username')
        else:
            # Se não tem setor definido, não pode criar para ninguém
            users_qs = User.objects.none()
    
    # Permitir que o usuário atribua a tarefa para si mesmo (sempre no topo da lista)
    users = [request.user] + list(users_qs)
    
    context = {
        'users': users,
        'PRIORITY_CHOICES': TaskActivity.PRIORITY_CHOICES,
    }
    return render(request, 'admin_panel/create_task.html', context)


@login_required
def checklist_template_detail(request, template_id):
    """Ver detalhes de um template de checklist"""
    from core.models import ChecklistTemplate
    
    template = get_object_or_404(ChecklistTemplate, id=template_id)
    
    # Verificar se o usuário pode ver este template
    is_supervisor = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_staff
    is_superadmin = request.user.hierarchy == 'SUPERADMIN' or request.user.is_staff
    
    # SUPERADMIN pode ver todos os templates
    # Supervisores podem ver templates do mesmo setor
    # Usuários comuns apenas os próprios
    can_view = (
        is_superadmin or 
        template.created_by == request.user or
        (is_supervisor and template.created_by.sector == request.user.sector)
    )
    
    if not can_view:
        messages.error(request, 'Você não tem permissão para ver este template.')
        return redirect('manage_checklists')
    
    # Buscar todos os checklists criados a partir deste template
    from core.models import DailyChecklist
    related_checklists = DailyChecklist.objects.filter(template=template).select_related('user').order_by('-date')[:10]
    
    context = {
        'template': template,
        'related_checklists': related_checklists,
        'is_supervisor': is_supervisor,
        'can_edit': is_supervisor or template.created_by == request.user,
    }
    
    return render(request, 'admin_panel/checklist_template_detail.html', context)


@login_required
def edit_checklist_template(request, template_id):
    """Editar template de checklist"""
    from core.models import ChecklistTemplate, ChecklistTemplateItem
    
    template = get_object_or_404(ChecklistTemplate, id=template_id)
    
    # Verificar se o usuário pode editar este template
    is_supervisor = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_staff
    is_superadmin = request.user.hierarchy == 'SUPERADMIN' or request.user.is_staff
    
    # SUPERADMIN pode editar todos os templates
    # Supervisores podem editar templates do mesmo setor
    # Usuários comuns apenas os próprios
    can_edit = (
        is_superadmin or 
        template.created_by == request.user or
        (is_supervisor and template.created_by.sector == request.user.sector)
    )
    
    if not can_edit:
        messages.error(request, 'Você não tem permissão para editar este template.')
        return redirect('manage_checklists')
    
    if request.method == 'POST':
        try:
            # Atualizar dados básicos do template
            template.title = request.POST.get('name', '').strip()
            template.description = request.POST.get('description', '').strip()
            template.is_active = request.POST.get('is_active') == 'on'
            
            if not template.title:
                messages.error(request, 'Nome do template é obrigatório.')
                return redirect('edit_checklist_template', template_id=template.id)
            
            template.save()
            
            # Processar itens do checklist
            # Primeiro, marcar todos os itens existentes como "para deletar"
            existing_items = list(template.items.all())
            items_to_keep = []
            
            # Processar itens enviados no formulário
            item_descriptions = request.POST.getlist('item_description[]')
            item_observations = request.POST.getlist('item_observations[]')
            item_required = request.POST.getlist('item_required[]')
            item_ids = request.POST.getlist('item_id[]')
            
            for i, description in enumerate(item_descriptions):
                description = description.strip()
                if not description:
                    continue
                
                observations = item_observations[i] if i < len(item_observations) else ''
                is_required = str(i) in item_required
                item_id = item_ids[i] if i < len(item_ids) else ''
                
                if item_id and item_id.isdigit():
                    # Item existente - atualizar
                    try:
                        item = ChecklistTemplateItem.objects.get(id=int(item_id), template=template)
                        item.title = description
                        item.description = observations
                        item.is_required = is_required
                        item.order = i + 1
                        item.save()
                        items_to_keep.append(item.id)
                    except ChecklistTemplateItem.DoesNotExist:
                        # Item não encontrado, criar novo
                        ChecklistTemplateItem.objects.create(
                            template=template,
                            title=description,
                            description=observations,
                            is_required=is_required,
                            order=i + 1
                        )
                else:
                    # Item novo - criar
                    ChecklistTemplateItem.objects.create(
                        template=template,
                        title=description,
                        description=observations,
                        is_required=is_required,
                        order=i + 1
                    )
            
            # Deletar itens que não estão mais no formulário
            template.items.exclude(id__in=items_to_keep).delete()
            
            messages.success(request, 'Template atualizado com sucesso!')
            return redirect('checklist_template_detail', template_id=template.id)
            
        except Exception as e:
            messages.error(request, f'Erro ao atualizar template: {str(e)}')
            return redirect('edit_checklist_template', template_id=template.id)
    
    context = {
        'template': template,
        'is_supervisor': is_supervisor,
    }
    
    return render(request, 'admin_panel/edit_checklist_template.html', context)


@login_required
@require_POST
def delete_checklist_template(request, template_id):
    """Deletar template de checklist"""
    from core.models import ChecklistTemplate
    
    try:
        template = get_object_or_404(ChecklistTemplate, id=template_id)
        
        # Verificar se o usuário tem permissão
        if not (request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_staff):
            return JsonResponse({'success': False, 'error': 'Permissão negada'})
        
        template_name = template.title
        template.delete()
        
        return JsonResponse({
            'success': True,
            'message': f'Template "{template_name}" removido com sucesso!'
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


@login_required
@require_POST
def delete_task(request, task_id):
    """Deletar tarefa"""
    from core.models import TaskActivity
    
    try:
        task = get_object_or_404(TaskActivity, id=task_id)
        
        # Mesma regra que a tela usa para decidir se mostra o botão.
        if not pode_excluir_tarefa(request.user, task):
            return JsonResponse({'success': False, 'error': 'Permissão negada'}, status=403)
        
        task_title = task.title
        task.delete()
        
        return JsonResponse({
            'success': True,
            'message': f'Tarefa "{task_title}" removida com sucesso!'
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


@require_http_methods(["GET"])
@csrf_exempt
def daily_automation_api(request):
    """
    API para automação diária - retorna dados do usuário e chamados
    Usado para sistemas externos de automação
    """
    try:
        # Verificar parâmetros
        user_id = request.GET.get('user_id')
        api_token = request.GET.get('token')
        
        if not user_id:
            return JsonResponse({
                'success': False,
                'error': 'user_id é obrigatório'
            }, status=400)
        
        # Para ambiente de produção, remover verificação de token por enquanto
        # Implementar autenticação mais robusta posteriormente se necessário
        
        # Buscar usuário
        user = get_object_or_404(User, id=user_id)
        
        # Importar models necessários
        from tickets.models import Ticket
        
        # Chamados abertos do usuário
        user_open_tickets = Ticket.objects.filter(
            assigned_to=user,
            status__in=['open', 'in_progress', 'waiting']
        ).select_related('category', 'sector', 'created_by')
        
        # Chamados abertos do setor do usuário
        sector_open_tickets = Ticket.objects.filter(
            sector=user.sector,
            status__in=['open', 'in_progress', 'waiting']
        ).exclude(
            assigned_to=user  # Excluir os que já estão na lista do usuário
        ).select_related('category', 'sector', 'created_by', 'assigned_to')
        
        # Preparar dados dos chamados do usuário
        user_tickets_data = []
        for ticket in user_open_tickets:
            user_tickets_data.append({
                'id': ticket.id,
                'title': ticket.title,
                'description': ticket.description,
                'status': ticket.status,
                'priority': ticket.priority,
                'category': ticket.category.name if ticket.category else None,
                'created_by': {
                    'id': ticket.created_by.id,
                    'name': ticket.created_by.get_full_name() or ticket.created_by.username,
                    'email': ticket.created_by.email
                },
                'created_at': ticket.created_at.isoformat(),
                'updated_at': ticket.updated_at.isoformat()
            })
        
        # Preparar dados dos chamados do setor
        sector_tickets_data = []
        for ticket in sector_open_tickets:
            assigned_to_data = None
            if ticket.assigned_to:
                assigned_to_data = {
                    'id': ticket.assigned_to.id,
                    'name': ticket.assigned_to.get_full_name() or ticket.assigned_to.username,
                    'email': ticket.assigned_to.email
                }
            
            sector_tickets_data.append({
                'id': ticket.id,
                'title': ticket.title,
                'description': ticket.description,
                'status': ticket.status,
                'priority': ticket.priority,
                'category': ticket.category.name if ticket.category else None,
                'created_by': {
                    'id': ticket.created_by.id,
                    'name': ticket.created_by.get_full_name() or ticket.created_by.username,
                    'email': ticket.created_by.email
                },
                'assigned_to': assigned_to_data,
                'created_at': ticket.created_at.isoformat(),
                'updated_at': ticket.updated_at.isoformat()
            })
        
        # Dados do usuário
        user_data = {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'full_name': user.get_full_name(),
            'first_name': user.first_name,
            'last_name': user.last_name,
            'phone': getattr(user, 'phone', '') or '',
            'hierarchy': user.hierarchy,
            'is_active': user.is_active,
            'sector': {
                'id': user.sector.id,
                'name': user.sector.name
            } if user.sector else None,
            'last_login': user.last_login.isoformat() if user.last_login else None
        }
        
        # Resposta da API
        response_data = {
            'success': True,
            'timestamp': timezone.now().isoformat(),
            'user': user_data,
            'user_open_tickets': {
                'count': len(user_tickets_data),
                'tickets': user_tickets_data
            },
            'sector_open_tickets': {
                'count': len(sector_tickets_data),
                'tickets': sector_tickets_data
            },
            'summary': {
                'total_user_tickets': len(user_tickets_data),
                'total_sector_tickets': len(sector_tickets_data),
                'total_tickets': len(user_tickets_data) + len(sector_tickets_data)
            }
        }
        
        return JsonResponse(response_data)
        
    except User.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Usuário não encontrado'
        }, status=404)
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'error': f'Erro interno: {str(e)}'
        }, status=500)


@login_required
def debug_webhooks_view(request):
    """View de debug para testar webhooks"""
    if not request.user.can_manage_users():
        return JsonResponse({'error': 'Permissão negada'}, status=403)
    
    from tickets.models import Webhook
    from communications.models import Communication
    
    # Buscar webhooks configurados
    webhooks = Webhook.objects.all()
    
    # Estatísticas
    stats = {
        'total_webhooks': webhooks.count(),
        'active_webhooks': webhooks.filter(is_active=True).count(),
        'communication_webhooks': webhooks.filter(
            event__in=['COMMUNICATION_CREATED', 'COMMUNICATION_UPDATED'],
            is_active=True
        ).count(),
        'approval_webhooks': webhooks.filter(
            event='APPROVAL_REQUEST',
            is_active=True
        ).count()
    }
    
    # Últimos comunicados
    recent_communications = Communication.objects.all()[:5]
    
    # Se é um POST, testar disparar um webhook
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'test_communication':
            # Criar comunicado de teste
            test_comm = Communication(
                id=9999,  # ID fictício
                title="[TESTE] Comunicado de Teste - Debug",
                message="Este é um teste de webhook para comunicados.",
                sender=request.user,
                send_to_all=True
            )
            
            # Disparar webhooks manualmente
            try:
                test_comm.trigger_webhooks('COMMUNICATION_CREATED')
                result = {'success': True, 'message': 'Webhook testado com sucesso'}
            except Exception as e:
                result = {'success': False, 'error': str(e)}
            
            return JsonResponse(result)
        
        elif action == 'test_approval':
            # Testar webhook de aprovação
            from tickets.models import PurchaseOrderApproval
            
            # Simulação de aprovação de teste
            try:
                webhooks_approval = Webhook.objects.filter(
                    event='APPROVAL_REQUEST',
                    is_active=True
                )
                
                for webhook in webhooks_approval:
                    test_payload = {
                        'event': 'approval_request',
                        'test': True,
                        'purchase_approval': {
                            'id': 9999,
                            'ticket_id': 9999,
                            'amount': 100.00,
                            'approval_step': 1,
                            'status': 'PENDING',
                            'created_at': timezone.now().isoformat()
                        },
                        'approver_user': {
                            'id': request.user.id,
                            'name': request.user.get_full_name(),
                            'email': request.user.email,
                            'phone': getattr(request.user, 'phone', '') or ''
                        }
                    }
                    
                    webhook._send_webhook(test_payload)
                
                result = {'success': True, 'message': f'{webhooks_approval.count()} webhook(s) testado(s)'}
            except Exception as e:
                result = {'success': False, 'error': str(e)}
        
        elif action == 'test_communication_real':
            # Criar um comunicado real de teste
            try:
                from communications.models import Communication
                
                # Criar comunicado de teste
                test_communication = Communication.objects.create(
                    title="[TESTE DEBUG] Comunicado de Teste",
                    message="Este é um comunicado de teste criado pela funcionalidade de debug de webhooks. Pode ser ignorado.",
                    sender=request.user,
                    send_to_all=False  # Não enviar para todos para evitar spam
                )
                
                # Adicionar apenas o usuário atual como destinatário
                test_communication.recipients.add(request.user)
                
                result = {
                    'success': True, 
                    'message': f'Comunicado de teste criado (ID: {test_communication.id}). Verifique os logs no console do servidor para detalhes dos webhooks.'
                }
            except Exception as e:
                result = {'success': False, 'error': str(e)}
            
            return JsonResponse(result)
        
        elif action == 'list_webhooks':
            # Listar todos os webhooks detalhadamente
            try:
                all_webhooks = []
                for webhook in webhooks:
                    all_webhooks.append({
                        'id': webhook.id,
                        'name': webhook.name,
                        'url': webhook.url,
                        'event': webhook.event,
                        'is_active': webhook.is_active,
                        'category': webhook.category.name if webhook.category else None,
                        'sector': webhook.sector.name if webhook.sector else None
                    })
                
                result = {
                    'success': True, 
                    'webhooks': all_webhooks,
                    'count': len(all_webhooks)
                }
            except Exception as e:
                result = {'success': False, 'error': str(e)}
            
            return JsonResponse(result)
    
    context = {
        'webhooks': webhooks,
        'stats': stats,
        'recent_communications': recent_communications,
        'user': request.user,
    }
    
    return render(request, 'admin/debug_webhooks.html', context)


def _build_cs_statement_context(request, statement_user, is_admin_view=False):
    from django.core.paginator import Paginator
    from prizes.models import CSTransaction

    # Buscar transações do usuário (todas, independente do status, para mostrar histórico completo)
    transactions = CSTransaction.objects.filter(user=statement_user).order_by('-created_at')

    # Filtros opcionais
    transaction_type = request.GET.get('type', '')
    status_filter = request.GET.get('status', '')

    if transaction_type:
        transactions = transactions.filter(transaction_type=transaction_type)

    if status_filter:
        transactions = transactions.filter(status=status_filter)

    # Paginação
    paginator = Paginator(transactions, 20)  # 20 transações por página
    page_number = request.GET.get('page')
    transactions_page = paginator.get_page(page_number)

    # Calcular totais (apenas transações aprovadas)
    approved_transactions = CSTransaction.objects.filter(user=statement_user, status='APPROVED')

    total_credits = approved_transactions.filter(
        transaction_type__in=['CREDIT', 'ADJUSTMENT', 'REFUND']
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

    total_debits = approved_transactions.filter(
        transaction_type__in=['DEBIT', 'REDEMPTION']
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0')

    # Transações pendentes
    pending_count = CSTransaction.objects.filter(user=statement_user, status='PENDING').count()

    context = {
        'transactions': transactions_page,
        'total_credits': total_credits,
        'total_debits': total_debits,
        'current_balance': statement_user.balance_cs,
        'pending_count': pending_count,
        'transaction_type': transaction_type,
        'status_filter': status_filter,
        'user': request.user,
        'statement_user': statement_user,
        'is_admin_view': is_admin_view,
    }

    return context


@login_required
def my_cs_statement_view(request):
    """Extrato de Confianças C$ do usuário logado"""
    context = _build_cs_statement_context(request, request.user, is_admin_view=False)
    return render(request, 'users/my_cs_statement.html', context)


@login_required
def user_cs_statement_view(request, user_id):
    """Extrato de Confianças C$ de outro usuário (Administração+)"""
    if not request.user.can_access_admin_panel():
        messages.error(request, 'Você não tem permissão para acessar este extrato.')
        return redirect('manage_cs')

    statement_user = get_object_or_404(User, id=user_id)
    context = _build_cs_statement_context(request, statement_user, is_admin_view=True)
    return render(request, 'users/my_cs_statement.html', context)


@login_required
def hc_view(request):
    """Árvore do HC do mês: lojas, pessoas e o que mudou.

    Serve para a conferência do começo do mês e para o acompanhamento depois:
    a mesma tela mostra quem entrou, quem saiu e se a loja já foi conferida.
    """
    from users import hc as hc_mod

    if not hc_mod.pode_validar(request.user):
        messages.error(request, 'Sem permissão para conferir o quadro.')
        return redirect('dashboard')

    referencia = None
    pedido = (request.GET.get('mes') or '').strip()
    if pedido:
        try:
            ano, mes = pedido.split('-')
            referencia = datetime.date(int(ano), int(mes), 1)
        except (ValueError, TypeError):
            referencia = None

    dados = hc_mod.arvore(request.user, referencia)
    dados['mes_escolhido'] = dados['referencia'].strftime('%Y-%m')
    dados['e_mes_atual'] = dados['referencia'] == hc_mod.mes_de()
    return render(request, 'admin/hc.html', dados)


@login_required
@require_POST
def hc_validar_view(request, sector_id):
    """Registra que esta loja foi conferida neste mês."""
    from users import hc as hc_mod
    from users.models import ValidacaoHC

    if not hc_mod.pode_validar(request.user):
        messages.error(request, 'Sem permissão para conferir o quadro.')
        return redirect('dashboard')

    loja = get_object_or_404(hc_mod.lojas_de(request.user), id=sector_id)
    referencia = None
    pedido = (request.POST.get('mes') or '').strip()
    if pedido:
        try:
            ano, mes = pedido.split('-')
            referencia = datetime.date(int(ano), int(mes), 1)
        except (ValueError, TypeError):
            referencia = None

    dados = hc_mod.arvore(request.user, referencia)
    no = next((n for n in dados['nos'] if n['loja'].id == loja.id), None)
    quadro = no['quadro'] if no else 0

    ValidacaoHC.objects.update_or_create(
        setor=loja, referencia=dados['referencia'],
        defaults={'validado_por': request.user, 'quantidade': quadro,
                  'observacao': (request.POST.get('observacao') or '').strip()[:300]})
    messages.success(request, f'Quadro da {loja.name} conferido: {quadro} pessoa(s).')
    volta = f"?mes={dados['referencia']:%Y-%m}" if pedido else ''
    return redirect(reverse('hc') + volta)


@login_required
@require_POST
def salvar_menu_favoritos(request):
    """Grava os menus favoritos da pessoa (endereços, na ordem do menu).

    A lista guarda só endereços internos; quais deles aparecem é decidido no
    menu, que já sai filtrado pelas permissões — favorito de um menu que a
    pessoa não vê mais simplesmente não aparece.
    """
    import json as _json
    try:
        dados = _json.loads(request.body or b'{}')
    except ValueError:
        return JsonResponse({'erro': 'Dados inválidos.'}, status=400)
    lista = dados.get('favoritos')
    if not isinstance(lista, list):
        return JsonResponse({'erro': 'Lista de favoritos inválida.'}, status=400)
    limpos = []
    for rota in lista:
        rota = str(rota or '').strip()
        if rota.startswith('/') and not rota.startswith('//') and len(rota) <= 200 and rota not in limpos:
            limpos.append(rota)
    request.user.menu_favoritos = limpos[:40]
    request.user.save(update_fields=['menu_favoritos'])
    return JsonResponse({'ok': True, 'favoritos': request.user.menu_favoritos})


@login_required
@require_POST
def salvar_popup_experiencia(request):
    """Liga/desliga o popup "Alertas de Janela de Experiência" da home (vem ligado)."""
    import json as _json
    try:
        ativo = _json.loads(request.body or b'{}').get('ativo')
    except ValueError:
        ativo = None
    if not isinstance(ativo, bool):
        return JsonResponse({'erro': 'Informe ativo (verdadeiro ou falso).'}, status=400)
    request.user.popup_janela_experiencia = ativo
    request.user.save(update_fields=['popup_janela_experiencia'])
    return JsonResponse({'ok': True, 'ativo': ativo})
