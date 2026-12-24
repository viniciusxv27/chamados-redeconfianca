from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.db.models import Q
from django.contrib import messages
from django.db import models, transaction

from .models import Activity
from .models_chat import TaskChat, TaskChatMessage, SupportChat, SupportChatMessage, SupportAgent, SupportCategory, SupportChatRating, SupportChatFile, SupportTransferRequest
from users.models import User
import logging

logger = logging.getLogger(__name__)


def _user_is_supervisor_or_higher(user):
    return user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or user.is_superuser


def _user_sector_ids(user):
    sector_ids = set(user.sectors.values_list('id', flat=True))
    if getattr(user, 'sector_id', None):
        sector_ids.add(user.sector_id)
    return sector_ids


def _can_view_transfer(user, transfer):
    if _user_is_supervisor_or_higher(user):
        return True
    if transfer.created_by_id == user.id:
        return True
    if transfer.sending_manager_id == user.id or transfer.receiving_manager_id == user.id:
        return True
    sector_ids = _user_sector_ids(user)
    return transfer.sending_sector_id in sector_ids or transfer.receiving_sector_id in sector_ids


def _serialize_transfer(transfer, user):
    return {
        'id': transfer.id,
        'sending_sector': {
            'id': transfer.sending_sector_id,
            'name': transfer.sending_sector.name,
        },
        'sending_manager': {
            'id': transfer.sending_manager_id,
            'name': transfer.sending_manager.get_full_name() or transfer.sending_manager.username,
        },
        'receiving_sector': {
            'id': transfer.receiving_sector_id,
            'name': transfer.receiving_sector.name,
        },
        'receiving_manager': {
            'id': transfer.receiving_manager_id,
            'name': transfer.receiving_manager.get_full_name() or transfer.receiving_manager.username,
        },
        'faturamento_87': transfer.faturamento_87,
        'nf_number': transfer.nf_number,
        'imei': transfer.imei,
        'product_name': transfer.product_name,
        'status': transfer.status,
        'status_display': transfer.get_status_display(),
        'response_notes': transfer.response_notes,
        'created_by': transfer.created_by.get_full_name() or transfer.created_by.username,
        'created_at': timezone.localtime(transfer.created_at).strftime('%d/%m/%Y %H:%M'),
        'responded_at': timezone.localtime(transfer.responded_at).strftime('%d/%m/%Y %H:%M') if transfer.responded_at else '',
        'responded_by': transfer.responded_by.get_full_name() if transfer.responded_by else '',
        'can_respond': transfer.receiving_manager_id == user.id or _user_is_supervisor_or_higher(user),
        # Direcionada a mim: usado pelo popup da home (só quem precisa responder).
        'is_receiver': transfer.receiving_manager_id == user.id,
        'can_cancel': transfer.created_by_id == user.id and transfer.status == 'AGUARDANDO_RECEBIMENTO',
    }


def _notify_transfer_request(transfer):
    try:
        from notifications.models import PushNotification, UserNotification

        notification = PushNotification.objects.create(
            title='Transferência aguardando resposta',
            message=f'{transfer.sending_sector.name} solicitou transferência de {transfer.product_name} para {transfer.receiving_sector.name}.',
            notification_type='CUSTOM',
            priority='HIGH',
            action_url='/',
            action_text='Ver Transferência',
            created_by=transfer.created_by,
            is_sent=True,
        )
        notification.target_users.add(transfer.receiving_manager)
        UserNotification.objects.create(
            notification=notification,
            user=transfer.receiving_manager,
            is_read=False,
        )
    except Exception:
        pass


@login_required
def get_task_chat(request, activity_id):
    """Buscar mensagens do chat de uma tarefa"""
    activity = get_object_or_404(Activity, id=activity_id)
    
    # Verificar se o usuário pode acessar esta tarefa
    if not (activity.created_by == request.user or 
            activity.responsible_user == request.user or 
            request.user.hierarchy in ['ADMIN', 'SUPERADMIN']):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    # Criar chat se não existir
    chat, created = TaskChat.objects.get_or_create(activity=activity)
    
    # Buscar mensagens
    messages = TaskChatMessage.objects.filter(chat=chat).select_related('user')
    
    messages_data = []
    for msg in messages:
        messages_data.append({
            'id': msg.id,
            'user': {
                'id': msg.user.id,
                'name': msg.user.get_full_name(),
                'avatar': msg.user.first_name[0].upper() if msg.user.first_name else 'U'
            },
            'message': msg.message,
            'created_at': timezone.localtime(msg.created_at).strftime('%d/%m/%Y %H:%M'),
            'is_own': msg.user == request.user
        })
    
    return JsonResponse({
        'success': True,
        'messages': messages_data,
        'activity': {
            'id': activity.id,
            'name': activity.name,
            'created_by': activity.created_by.get_full_name(),
            'responsible': activity.responsible_user.get_full_name() if activity.responsible_user else None
        }
    })


@login_required
@require_POST
def send_task_message(request, activity_id):
    """Enviar mensagem no chat de uma tarefa"""
    activity = get_object_or_404(Activity, id=activity_id)
    
    # Verificar se o usuário pode acessar esta tarefa
    if not (activity.created_by == request.user or 
            activity.responsible_user == request.user or 
            request.user.hierarchy in ['ADMIN', 'SUPERADMIN']):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    message_text = request.POST.get('message', '').strip()
    if not message_text:
        return JsonResponse({'success': False, 'error': 'Mensagem não pode estar vazia'})
    
    # Criar chat se não existir
    chat, created = TaskChat.objects.get_or_create(activity=activity)
    
    # Criar mensagem
    message = TaskChatMessage.objects.create(
        chat=chat,
        user=request.user,
        message=message_text
    )
    
    return JsonResponse({
        'success': True,
        'message': {
            'id': message.id,
            'user': {
                'id': request.user.id,
                'name': request.user.get_full_name(),
                'avatar': request.user.first_name[0].upper() if request.user.first_name else 'U'
            },
            'message': message.message,
            'created_at': timezone.localtime(message.created_at).strftime('%d/%m/%Y %H:%M'),
            'is_own': True
        }
    })


@login_required
def support_chat_list(request):
    """Listar chats de suporte do usuário"""
    user_chats = SupportChat.objects.filter(user=request.user).order_by('-updated_at')
    
    # Se for agente de suporte ou supervisor+, mostrar todos os chats
    is_support_agent = hasattr(request.user, 'support_agent') and request.user.support_agent.is_active
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    
    if is_support_agent or is_supervisor_or_higher:
        all_chats = SupportChat.objects.all().order_by('-updated_at')
    else:
        all_chats = user_chats
    
    chats_data = []
    for chat in all_chats[:20]:  # Limitar a 20 chats
        last_message = chat.messages.last()
        queue_position = chat.get_queue_position() if hasattr(chat, 'get_queue_position') else None
        chats_data.append({
            'id': chat.id,
            'title': chat.title,
            'protocol': getattr(chat, 'protocol', None),
            'status': chat.get_status_display(),
            'status_code': chat.status,
            'priority': chat.get_priority_display(),
            'user': chat.user.get_full_name(),
            'assigned_to': chat.assigned_to.get_full_name() if chat.assigned_to else None,
            'last_message': last_message.message[:100] if last_message else 'Sem mensagens',
            'updated_at': timezone.localtime(chat.updated_at).strftime('%d/%m/%Y %H:%M'),
            'is_own': chat.user == request.user,
            'queue_position': queue_position
        })
    
    return JsonResponse({
        'success': True,
        'chats': chats_data,
        'is_support_agent': is_support_agent
    })


@login_required
def get_support_chat(request, chat_id):
    """Buscar mensagens de um chat de suporte"""
    chat = get_object_or_404(SupportChat, id=chat_id)
    
    # Verificar se o usuário pode acessar este chat
    is_support_agent = hasattr(request.user, 'support_agent') and request.user.support_agent.is_active
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    is_superadmin = request.user.hierarchy == 'SUPERADMIN' or request.user.is_superuser
    
    if not (chat.user == request.user or is_support_agent or is_supervisor_or_higher):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    # Verificar se o usuário pode assumir este ticket
    can_assume = False
    if is_support_agent and not chat.assigned_to:
        # Se não tem atendente, verificar se o usuário é um dos agentes padrão da categoria
        if chat.category:
            try:
                category_agents = chat.category.default_agents.all()
                if category_agents.exists():
                    # Pode assumir se é um dos agentes da categoria
                    can_assume = request.user in list(category_agents)
                else:
                    # Categoria sem agentes padrão - qualquer agente pode assumir
                    can_assume = True
            except Exception:
                can_assume = True  # Em caso de erro, permitir assumir
        else:
            # Ticket sem categoria - qualquer agente pode assumir
            can_assume = True
    
    # Buscar mensagens
    messages = SupportChatMessage.objects.filter(chat=chat).select_related('user').prefetch_related('files')
    
    # Filtrar mensagens internas se não for agente de suporte ou supervisor+
    if not (is_support_agent or is_supervisor_or_higher):
        messages = messages.filter(is_internal=False)
    
    messages_data = []
    for msg in messages:
        msg_data = {
            'id': msg.id,
            'user': {
                'id': msg.user.id,
                'name': msg.user.get_full_name(),
                'avatar': msg.user.first_name[0].upper() if msg.user.first_name else 'U',
                'is_support': hasattr(msg.user, 'support_agent')
            },
            'message': msg.message,
            'is_internal': msg.is_internal,
            'created_at': timezone.localtime(msg.created_at).strftime('%d/%m/%Y %H:%M'),
            'is_own': msg.user == request.user,
            'files': []
        }
        
        # Adicionar arquivos
        for file in msg.files.all():
            msg_data['files'].append({
                'id': file.id,
                'type': file.file_type,
                'name': file.original_name,
                'url': file.file.url,
                'size': file.file_size
            })
        
        messages_data.append(msg_data)
    
    # Calcular posição na fila
    queue_position = chat.get_queue_position() if hasattr(chat, 'get_queue_position') else None
    
    return JsonResponse({
        'success': True,
        'messages': messages_data,
        'chat': {
            'id': chat.id,
            'title': chat.title,
            'protocol': getattr(chat, 'protocol', None),
            'status': chat.status,
            'get_status_display': chat.get_status_display(),
            'priority': chat.priority.lower() if chat.priority else 'media',
            'get_priority_display': chat.get_priority_display(),
            'queue_position': queue_position,
            'created_at': chat.created_at.isoformat() if chat.created_at else None,
            'started_at': chat.started_at.isoformat() if getattr(chat, 'started_at', None) else None,
            'closed_at': chat.closed_at.isoformat() if chat.closed_at else None,
            'agent_first_response_at': chat.agent_first_response_at.isoformat() if getattr(chat, 'agent_first_response_at', None) else None,
            'store_first_response_at': chat.store_first_response_at.isoformat() if getattr(chat, 'store_first_response_at', None) else None,
            'user': {
                'id': chat.user.id,
                'get_full_name': chat.user.get_full_name(),
                'login_code': getattr(chat.user, 'login_code', '') or '',
                'pdv': getattr(chat.user, 'pdv', '') or ''
            },
            # Setor de abertura (de quem abriu) — origem do ADABAS da loja.
            'origem': {
                'id': chat.user.sector.id,
                'name': chat.user.sector.name,
                'adabas': chat.user.sector.adabas,
            } if chat.user.sector_id else None,
            'sector': {
                'id': chat.sector.id,
                'name': chat.sector.name
            } if chat.sector else None,
            'category': {
                'id': chat.category.id,
                'name': chat.category.name
            } if chat.category else None,
            'customer_cpf': chat.customer_cpf,
            'assigned_to': {
                'id': chat.assigned_to.id,
                'get_full_name': chat.assigned_to.get_full_name()
            } if chat.assigned_to else None,
            'is_own': chat.user == request.user
        },
        'is_support_agent': is_support_agent,
        'is_superadmin': is_superadmin,
        'is_supervisor_or_higher': is_supervisor_or_higher,
        'can_assume': can_assume,
        'impulso': _impulso_do_chamado(request.user, chat, can_assume, is_support_agent),
    })


def _impulso_do_chamado(user, chat, can_assume, is_support_agent):
    """Botão "Puxar para impulso e assumir": quem pode assumir (ou já é o atendente) e tem Impulso."""
    try:
        from impulso import chamados_suporte
        if chat.status == 'FECHADO' or not chamados_suporte.pode_puxar(user):
            return {'pode_puxar': False}
        meta = chamados_suporte.meta_aberta(chat, user)
        sou_atendente = chat.assigned_to_id == user.id
        pode = (can_assume or sou_atendente
                or (not chat.assigned_to_id and user.hierarchy in ('ADMIN', 'SUPERADMIN')))
        return {'pode_puxar': bool(pode and meta is None and (is_support_agent or user.hierarchy in ('ADMIN', 'SUPERADMIN'))),
                'meta_url': f'/impulso/metas/{meta.id}/' if meta else ''}
    except Exception:  # noqa: BLE001 — o chamado abre mesmo se o Impulso falhar
        return {'pode_puxar': False}


@login_required
@require_POST
def create_support_chat(request):
    """Criar novo chat de suporte"""

    def normalize_cpf(value):
        return ''.join(ch for ch in (value or '') if ch.isdigit())

    def is_valid_cpf(value):
        cpf = normalize_cpf(value)
        if len(cpf) != 11:
            return False
        if cpf == cpf[0] * 11:
            return False

        # 1o digito verificador
        total = sum(int(cpf[i]) * (10 - i) for i in range(9))
        check = (total * 10) % 11
        check = 0 if check == 10 else check
        if check != int(cpf[9]):
            return False

        # 2o digito verificador
        total = sum(int(cpf[i]) * (11 - i) for i in range(10))
        check = (total * 10) % 11
        check = 0 if check == 10 else check
        return check == int(cpf[10])
    
    # Suporte disponível 24h: não há restrição de horário para abertura de chamados.

    title = request.POST.get('title', '').strip()
    message = request.POST.get('message', '').strip()
    sector_id = request.POST.get('sector_id')
    category_id = request.POST.get('category_id')
    client_cpf = request.POST.get('client_cpf', '').strip()
    
    if not title or not message:
        return JsonResponse({'success': False, 'error': 'Título e mensagem são obrigatórios'})
    
    # Importar modelos necessários
    from users.models import Sector
    
    # Criar chat
    chat_data = {
        'user': request.user,
        'title': title,
        'status': 'AGUARDANDO',  # Começa na fila
    }
    
    if sector_id:
        try:
            sector = Sector.objects.get(id=sector_id)
            chat_data['sector'] = sector
        except Sector.DoesNotExist:
            pass
    
    if not category_id:
        return JsonResponse({
            'success': False,
            'error': 'Selecione um assunto para abrir o ticket.'
        })

    try:
        category = SupportCategory.objects.get(id=category_id, is_active=True)
    except SupportCategory.DoesNotExist:
        return JsonResponse({
            'success': False,
            'error': 'Categoria inválida ou inativa.'
        })

    if sector_id and str(category.sector_id) != str(sector_id):
        return JsonResponse({
            'success': False,
            'error': 'A categoria selecionada não pertence ao setor informado.'
        })

    chat_data['category'] = category

    if getattr(category, 'request_customer_cpf', False):
        if not is_valid_cpf(client_cpf):
            return JsonResponse({
                'success': False,
                'error': 'CPF do cliente é obrigatório e deve ser válido para esta categoria.'
            })
        chat_data['customer_cpf'] = normalize_cpf(client_cpf)

    # Se a categoria tem apenas UM agente padrão, atribuir automaticamente
    # Se tem múltiplos, deixar para os agentes assumirem
    try:
        default_agents = category.default_agents.all()
        if default_agents.count() == 1:
            # Apenas 1 agente - atribuir automaticamente
            chat_data['assigned_to'] = default_agents.first()
        # Se tem múltiplos ou nenhum, não atribui - mantém status AGUARDANDO
    except Exception:
        pass  # Campo pode não existir ainda
    
    chat = SupportChat.objects.create(**chat_data)
    
    # Criar primeira mensagem
    SupportChatMessage.objects.create(
        chat=chat,
        user=request.user,
        message=message
    )
    
    from .aviso_grupo import avisar_abertura
    avisar_abertura(chat, message)

    # Notificar todos os agentes padrão da categoria
    try:
        if category and hasattr(category, 'default_agents') and category.default_agents.exists():
            from notifications.models import PushNotification, UserNotification
            for agent in category.default_agents.all():
                notification = PushNotification.objects.create(
                    title='Novo Ticket de Suporte',
                    message=f'Um novo ticket foi aberto na categoria "{category.name}": "{title}"',
                    notification_type='CUSTOM',
                    priority='HIGH',
                    action_url='/projects/support/admin/',
                    action_text='Ver Ticket',
                    created_by=request.user,
                    is_sent=True
                )
                notification.target_users.add(agent)
                UserNotification.objects.create(
                    notification=notification,
                    user=agent,
                    is_read=False
                )
    except Exception as e:
        pass  # Não falhar por causa de notificações
    
    # Calcular posição na fila
    queue_position = chat.get_queue_position() if hasattr(chat, 'get_queue_position') else None
    
    return JsonResponse({
        'success': True,
        'chat_id': chat.id,
        'protocol': getattr(chat, 'protocol', None),
        'queue_position': queue_position,
        'message': f'Chat de suporte criado! Protocolo: {getattr(chat, "protocol", "N/A")}'
    })


@login_required
@require_POST
def send_support_message(request, chat_id):
    """Enviar mensagem no chat de suporte"""
    import json
    
    chat = get_object_or_404(SupportChat, id=chat_id)
    
    # Verificar se o usuário pode acessar este chat
    is_support_agent = hasattr(request.user, 'support_agent') and request.user.support_agent.is_active
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    
    if not (chat.user == request.user or is_support_agent or is_supervisor_or_higher):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    # Aceitar JSON ou form data
    if request.content_type == 'application/json':
        try:
            data = json.loads(request.body)
            message_text = data.get('message', '').strip()
            is_internal = data.get('is_internal') == True and (is_support_agent or is_supervisor_or_higher)
        except json.JSONDecodeError:
            return JsonResponse({'success': False, 'error': 'JSON inválido'})
    else:
        message_text = request.POST.get('message', '').strip()
        is_internal = request.POST.get('is_internal') == 'true' and (is_support_agent or is_supervisor_or_higher)
    
    if not message_text:
        return JsonResponse({'success': False, 'error': 'Mensagem não pode estar vazia'})
    
    # Criar mensagem
    message = SupportChatMessage.objects.create(
        chat=chat,
        user=request.user,
        message=message_text,
        is_internal=is_internal
    )
    
    # Rastrear tempo de resposta
    if not is_internal:
        # Se é o cliente (dono do ticket) respondendo e ainda não temos a primeira resposta da loja
        if chat.user == request.user and not chat.store_first_response_at:
            # Verificar se já tem alguma mensagem do agente antes
            has_agent_message = SupportChatMessage.objects.filter(
                chat=chat,
                is_internal=False
            ).exclude(user=chat.user).exists()
            if has_agent_message:
                chat.store_first_response_at = timezone.now()
                chat.save(update_fields=['store_first_response_at'])
        
        # Se é um agente respondendo e ainda não temos a primeira resposta do agente
        if chat.user != request.user and not chat.agent_first_response_at:
            chat.agent_first_response_at = timezone.now()
            chat.save(update_fields=['agent_first_response_at'])
    
    # Atualizar status do chat se necessário
    if chat.status == 'ABERTO' and (is_support_agent or is_supervisor_or_higher):
        chat.status = 'EM_ANDAMENTO'
        chat.assigned_to = request.user
        chat.save()
    
    # Notificar o agente atribuído se a mensagem não é dele
    if chat.assigned_to and chat.assigned_to != request.user and not is_internal:
        try:
            from notifications.models import PushNotification, UserNotification
            # Criar notificação push para o agente
            notification = PushNotification.objects.create(
                title='Nova Mensagem de Suporte',
                message=f'{request.user.get_full_name()}: {message_text[:100]}...' if len(message_text) > 100 else f'{request.user.get_full_name()}: {message_text}',
                notification_type='CUSTOM',
                priority='HIGH',
                action_url=f'/projects/support/admin/',
                action_text='Ver Ticket',
                created_by=request.user,
                is_sent=True
            )
            notification.target_users.add(chat.assigned_to)
            UserNotification.objects.create(
                notification=notification,
                user=chat.assigned_to,
                is_read=False
            )
        except Exception as e:
            pass  # Não falhar por causa de notificações
    
    # Notificar o cliente se a mensagem é de um agente
    if chat.user != request.user and (is_support_agent or is_supervisor_or_higher) and not is_internal:
        try:
            from notifications.models import PushNotification, UserNotification
            notification = PushNotification.objects.create(
                title='Resposta do Suporte',
                message=f'Nova resposta no ticket: {chat.title}',
                notification_type='CUSTOM',
                priority='NORMAL',
                action_url=f'/projects/support/',
                action_text='Ver Resposta',
                created_by=request.user,
                is_sent=True
            )
            notification.target_users.add(chat.user)
            UserNotification.objects.create(
                notification=notification,
                user=chat.user,
                is_read=False
            )
        except Exception as e:
            pass  # Não falhar por causa de notificações
    
    return JsonResponse({
        'success': True,
        'message': {
            'id': message.id,
            'user': {
                'id': request.user.id,
                'name': request.user.get_full_name(),
                'avatar': request.user.first_name[0].upper() if request.user.first_name else 'U',
                'is_support': hasattr(request.user, 'support_agent')
            },
            'message': message.message,
            'is_internal': message.is_internal,
            'created_at': timezone.localtime(message.created_at).strftime('%d/%m/%Y %H:%M'),
            'is_own': True,
            'files': []
        }
    })


@login_required
def get_sectors(request):
    """Buscar setores que tenham categorias cadastradas para o formulário de suporte"""
    from users.models import Sector
    from django.db.models import Count, Q
    
    # Retornar apenas setores que possuem ao menos uma categoria ativa
    sectors = Sector.objects.annotate(
        active_categories_count=Count(
            'support_categories',
            filter=Q(support_categories__is_active=True)
        )
    ).filter(active_categories_count__gt=0).order_by('name')
    
    sectors_data = [{'id': s.id, 'name': s.name} for s in sectors]
    
    return JsonResponse({'success': True, 'sectors': sectors_data})


@login_required
def get_user_sectors(request):
    """Buscar apenas os setores do usuário logado - para gerenciamento de agentes/categorias"""
    from users.models import Sector
    
    # Retornar apenas setores do supervisor
    if request.user.is_superuser:
        sectors = Sector.objects.all().order_by('name')
    else:
        user_sectors_list = list(request.user.sectors.all())
        if request.user.sector:
            user_sectors_list.append(request.user.sector)
        sectors = Sector.objects.filter(id__in=[s.id for s in user_sectors_list]).order_by('name')
    
    sectors_data = [{'id': s.id, 'name': s.name} for s in sectors]
    
    return JsonResponse({'success': True, 'sectors': sectors_data})


@login_required
def transfer_sectors(request):
    """Lista todos os setores disponíveis para solicitações de transferência."""
    from users.models import Sector

    sectors = Sector.objects.all().order_by('name')
    return JsonResponse({
        'success': True,
        'sectors': [{'id': sector.id, 'name': sector.name} for sector in sectors]
    })


@login_required
def transfer_users_by_sector(request, sector_id):
    """Lista usuários ativos vinculados ao setor selecionado."""
    from users.models import Sector

    get_object_or_404(Sector, id=sector_id)
    users = (
        User.objects
        .filter(Q(sector_id=sector_id) | Q(sectors__id=sector_id), is_active=True)
        .distinct()
        .order_by('first_name', 'last_name', 'username')
    )

    return JsonResponse({
        'success': True,
        'users': [
            {
                'id': user.id,
                'name': user.get_full_name() or user.username,
                'email': user.email,
                'hierarchy': user.get_hierarchy_display(),
            }
            for user in users
        ]
    })


def _scoped_transfers(user):
    """Queryset de transferências visíveis pelo usuário (supervisores veem tudo)."""
    if _user_is_supervisor_or_higher(user):
        return SupportTransferRequest.objects.all()
    sector_ids = _user_sector_ids(user)
    return SupportTransferRequest.objects.filter(
        Q(created_by=user)
        | Q(sending_manager=user)
        | Q(receiving_manager=user)
        | Q(sending_sector_id__in=sector_ids)
        | Q(receiving_sector_id__in=sector_ids)
    )


def _apply_transfer_filters(request, qs):
    """Aplica filtros de data/status/loja a um queryset de transferências."""
    from datetime import datetime

    start = (request.GET.get('start_date') or '').strip()
    end = (request.GET.get('end_date') or '').strip()
    if start:
        try:
            qs = qs.filter(created_at__date__gte=datetime.strptime(start, '%Y-%m-%d').date())
        except ValueError:
            pass
    if end:
        try:
            qs = qs.filter(created_at__date__lte=datetime.strptime(end, '%Y-%m-%d').date())
        except ValueError:
            pass

    status = (request.GET.get('status') or '').strip()
    if status and status != 'all':
        qs = qs.filter(status=status)

    sending = (request.GET.get('sending_sector_id') or '').strip()
    if sending and sending != 'all':
        qs = qs.filter(sending_sector_id=sending)

    receiving = (request.GET.get('receiving_sector_id') or '').strip()
    if receiving and receiving != 'all':
        qs = qs.filter(receiving_sector_id=receiving)

    return qs


@login_required
def support_transfer_list(request):
    """Lista transferências relacionadas ao usuário logado."""
    transfers = _scoped_transfers(request.user)

    transfers = transfers.select_related(
        'created_by',
        'sending_sector',
        'sending_manager',
        'receiving_sector',
        'receiving_manager',
        'responded_by',
    ).order_by('-created_at')[:50]

    return JsonResponse({
        'success': True,
        'transfers': [_serialize_transfer(transfer, request.user) for transfer in transfers]
    })


@login_required
@require_POST
def create_support_transfer(request):
    """Cria uma solicitação de transferência aguardando resposta da loja recebedora."""
    from users.models import Sector

    required_fields = [
        'sending_sector_id',
        'sending_manager_id',
        'receiving_sector_id',
        'receiving_manager_id',
        'imei',
        'product_name',
    ]
    missing = [field for field in required_fields if not (request.POST.get(field) or '').strip()]
    if missing:
        return JsonResponse({'success': False, 'error': 'Preencha todos os campos da transferência.'}, status=400)

    sending_sector = get_object_or_404(Sector, id=request.POST.get('sending_sector_id'))
    receiving_sector = get_object_or_404(Sector, id=request.POST.get('receiving_sector_id'))
    sending_manager = get_object_or_404(User, id=request.POST.get('sending_manager_id'), is_active=True)
    receiving_manager = get_object_or_404(User, id=request.POST.get('receiving_manager_id'), is_active=True)

    if sending_sector.id == receiving_sector.id:
        return JsonResponse({'success': False, 'error': 'A loja que envia e a loja que recebe devem ser diferentes.'}, status=400)

    transfer = SupportTransferRequest.objects.create(
        created_by=request.user,
        sending_sector=sending_sector,
        sending_manager=sending_manager,
        receiving_sector=receiving_sector,
        receiving_manager=receiving_manager,
        faturamento_87=request.POST.get('faturamento_87', '').strip(),
        nf_number=request.POST.get('nf_number', '').strip(),
        imei=request.POST.get('imei', '').strip(),
        product_name=request.POST.get('product_name', '').strip(),
    )

    _notify_transfer_request(transfer)

    return JsonResponse({
        'success': True,
        'transfer': _serialize_transfer(transfer, request.user),
        'message': 'Transferência criada e enviada para resposta da loja recebedora.',
    })


@login_required
@require_POST
def respond_support_transfer(request, transfer_id):
    """Aceita, recusa ou cancela uma solicitação de transferência."""
    transfer = get_object_or_404(
        SupportTransferRequest.objects.select_related(
            'created_by',
            'sending_sector',
            'sending_manager',
            'receiving_sector',
            'receiving_manager',
            'responded_by',
        ),
        id=transfer_id,
    )

    if not _can_view_transfer(request.user, transfer):
        return JsonResponse({'success': False, 'error': 'Acesso negado'}, status=403)

    action = (request.POST.get('action') or '').strip().upper()
    notes = (request.POST.get('notes') or '').strip()

    if action == 'CANCELAR':
        if transfer.created_by_id != request.user.id and not _user_is_supervisor_or_higher(request.user):
            return JsonResponse({'success': False, 'error': 'Apenas quem criou a solicitação pode cancelar.'}, status=403)
        if transfer.status != 'AGUARDANDO_RECEBIMENTO':
            return JsonResponse({'success': False, 'error': 'Apenas transferências aguardando resposta podem ser canceladas.'}, status=400)
        transfer.status = 'CANCELADA'
    elif action in ['ACEITAR', 'RECUSAR']:
        if transfer.receiving_manager_id != request.user.id and not _user_is_supervisor_or_higher(request.user):
            return JsonResponse({'success': False, 'error': 'Apenas o responsável/ADM da loja recebedora pode responder.'}, status=403)
        if transfer.status != 'AGUARDANDO_RECEBIMENTO':
            return JsonResponse({'success': False, 'error': 'Esta transferência já foi respondida.'}, status=400)
        transfer.status = 'ACEITA' if action == 'ACEITAR' else 'RECUSADA'
    else:
        return JsonResponse({'success': False, 'error': 'Ação inválida.'}, status=400)

    transfer.response_notes = notes
    transfer.responded_by = request.user
    transfer.responded_at = timezone.now()
    transfer.save(update_fields=['status', 'response_notes', 'responded_by', 'responded_at', 'updated_at'])

    return JsonResponse({
        'success': True,
        'transfer': _serialize_transfer(transfer, request.user),
        'message': 'Transferência atualizada.',
    })


@login_required
def support_transfer_report_page(request):
    """Página de relatórios e análise de transferências."""
    from users.models import Sector

    if _user_is_supervisor_or_higher(request.user):
        sectors = Sector.objects.all().order_by('name')
    else:
        sector_ids = _user_sector_ids(request.user)
        sectors = Sector.objects.filter(id__in=sector_ids).order_by('name')

    return render(request, 'support/transfer_report.html', {
        'report_sectors': sectors,
        'status_choices': SupportTransferRequest.STATUS_CHOICES,
    })


@login_required
def support_transfer_report_api(request):
    """Dados agregados de transferências para a página de relatórios."""
    from django.db.models import Count

    qs = _apply_transfer_filters(request, _scoped_transfers(request.user))

    status_counts = {row['status']: row['c'] for row in qs.values('status').annotate(c=Count('id'))}
    aceitas = status_counts.get('ACEITA', 0)
    recusadas = status_counts.get('RECUSADA', 0)
    aguardando = status_counts.get('AGUARDANDO_RECEBIMENTO', 0)
    canceladas = status_counts.get('CANCELADA', 0)
    total = aceitas + recusadas + aguardando + canceladas
    decided = aceitas + recusadas
    acceptance_rate = round(aceitas / decided * 100, 1) if decided else 0

    status_labels = dict(SupportTransferRequest.STATUS_CHOICES)
    by_status = [
        {'status': 'AGUARDANDO_RECEBIMENTO', 'label': 'Aguardando', 'total': aguardando},
        {'status': 'ACEITA', 'label': 'Aceitas', 'total': aceitas},
        {'status': 'RECUSADA', 'label': 'Recusadas', 'total': recusadas},
        {'status': 'CANCELADA', 'label': 'Canceladas', 'total': canceladas},
    ]

    by_sending = [
        {'name': r['sending_sector__name'] or 'N/A', 'total': r['total']}
        for r in qs.values('sending_sector__name').annotate(total=Count('id')).order_by('-total')
    ]
    by_receiving = [
        {'name': r['receiving_sector__name'] or 'N/A', 'total': r['total']}
        for r in qs.values('receiving_sector__name').annotate(total=Count('id')).order_by('-total')
    ]

    def _full_name(first, last, username):
        name = f"{first or ''} {last or ''}".strip()
        return name or username or 'N/A'

    by_creator = [
        {
            'name': _full_name(r['created_by__first_name'], r['created_by__last_name'], r['created_by__username']),
            'total': r['total'],
        }
        for r in qs.values(
            'created_by__first_name', 'created_by__last_name', 'created_by__username'
        ).annotate(total=Count('id')).order_by('-total')[:20]
    ]

    by_route = [
        {
            'sending': r['sending_sector__name'] or 'N/A',
            'receiving': r['receiving_sector__name'] or 'N/A',
            'total': r['total'],
            'aceitas': r['aceitas'],
            'recusadas': r['recusadas'],
        }
        for r in qs.values('sending_sector__name', 'receiving_sector__name').annotate(
            total=Count('id'),
            aceitas=Count('id', filter=Q(status='ACEITA')),
            recusadas=Count('id', filter=Q(status='RECUSADA')),
        ).order_by('-total')[:100]
    ]

    by_day = [
        {'date': r['created_at__date'].strftime('%d/%m'), 'total': r['total']}
        for r in qs.values('created_at__date').annotate(total=Count('id')).order_by('created_at__date')
        if r['created_at__date']
    ]

    detail_qs = qs.select_related(
        'created_by', 'sending_sector', 'sending_manager',
        'receiving_sector', 'receiving_manager', 'responded_by',
    ).order_by('-created_at')[:300]
    transfers = [
        {
            'created_at': timezone.localtime(t.created_at).strftime('%d/%m/%Y %H:%M'),
            'product_name': t.product_name,
            'faturamento_87': t.faturamento_87,
            'nf_number': t.nf_number,
            'imei': t.imei,
            'sending_sector': t.sending_sector.name if t.sending_sector_id else 'N/A',
            'sending_manager': (t.sending_manager.get_full_name() or t.sending_manager.username) if t.sending_manager_id else 'N/A',
            'receiving_sector': t.receiving_sector.name if t.receiving_sector_id else 'N/A',
            'receiving_manager': (t.receiving_manager.get_full_name() or t.receiving_manager.username) if t.receiving_manager_id else 'N/A',
            'created_by': t.created_by.get_full_name() or t.created_by.username,
            'status': t.status,
            'status_display': status_labels.get(t.status, t.status),
            'responded_by': (t.responded_by.get_full_name() or t.responded_by.username) if t.responded_by_id else '',
            'responded_at': timezone.localtime(t.responded_at).strftime('%d/%m/%Y %H:%M') if t.responded_at else '',
        }
        for t in detail_qs
    ]

    return JsonResponse({
        'success': True,
        'report': {
            'total': total,
            'aguardando': aguardando,
            'aceitas': aceitas,
            'recusadas': recusadas,
            'canceladas': canceladas,
            'acceptance_rate': acceptance_rate,
            'by_status': by_status,
            'by_sending': by_sending,
            'by_receiving': by_receiving,
            'by_creator': by_creator,
            'by_route': by_route,
            'by_day': by_day,
            'transfers': transfers,
        },
    })


@login_required
def export_transfer_report(request):
    """Exporta o relatório de transferências em Excel."""
    from datetime import datetime
    from django.db.models import Count
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    qs = _apply_transfer_filters(request, _scoped_transfers(request.user))
    status_labels = dict(SupportTransferRequest.STATUS_CHOICES)

    start = (request.GET.get('start_date') or '').strip()
    end = (request.GET.get('end_date') or '').strip()
    if start and end:
        try:
            period_label = (
                f"{datetime.strptime(start, '%Y-%m-%d').strftime('%d/%m/%Y')} a "
                f"{datetime.strptime(end, '%Y-%m-%d').strftime('%d/%m/%Y')}"
            )
        except ValueError:
            period_label = 'Período completo'
    else:
        period_label = 'Período completo'

    header_font = Font(bold=True, color='FFFFFF', size=11)
    header_fill = PatternFill(start_color='2563EB', end_color='2563EB', fill_type='solid')
    title_font = Font(bold=True, size=14)
    border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin'),
    )

    def style_headers(ws, row, num_cols):
        for col in range(1, num_cols + 1):
            cell = ws.cell(row=row, column=col)
            cell.font = header_font
            cell.fill = header_fill
            cell.border = border
            cell.alignment = Alignment(horizontal='center', vertical='center')

    wb = Workbook()

    # ===== Aba 1: Resumo =====
    ws = wb.active
    ws.title = 'Resumo'
    ws['A1'] = f'Relatório de Transferências - {period_label}'
    ws['A1'].font = title_font
    ws.merge_cells('A1:B1')
    ws['A2'] = f'Gerado em: {timezone.localtime(timezone.now()).strftime("%d/%m/%Y %H:%M")}'

    status_counts = {row['status']: row['c'] for row in qs.values('status').annotate(c=Count('id'))}
    aceitas = status_counts.get('ACEITA', 0)
    recusadas = status_counts.get('RECUSADA', 0)
    decided = aceitas + recusadas
    acceptance_rate = round(aceitas / decided * 100, 1) if decided else 0

    ws['A4'] = 'Métrica'
    ws['B4'] = 'Valor'
    style_headers(ws, 4, 2)
    resumo = [
        ('Total de transferências', qs.count()),
        ('Aguardando recebimento', status_counts.get('AGUARDANDO_RECEBIMENTO', 0)),
        ('Aceitas', aceitas),
        ('Recusadas', recusadas),
        ('Canceladas', status_counts.get('CANCELADA', 0)),
        ('Taxa de aceitação', f'{acceptance_rate}%'),
    ]
    for i, (nome, valor) in enumerate(resumo, start=5):
        ws.cell(row=i, column=1, value=nome).border = border
        ws.cell(row=i, column=2, value=valor).border = border
    ws.column_dimensions['A'].width = 30
    ws.column_dimensions['B'].width = 18

    # ===== Aba 2: Por Rota (quem envia -> quem recebe) =====
    ws_route = wb.create_sheet('Por Rota')
    headers = ['Loja que envia', 'Loja que recebe', 'Total', 'Aceitas', 'Recusadas']
    for col, h in enumerate(headers, start=1):
        ws_route.cell(row=1, column=col, value=h)
    style_headers(ws_route, 1, len(headers))
    route_rows = qs.values('sending_sector__name', 'receiving_sector__name').annotate(
        total=Count('id'),
        aceitas=Count('id', filter=Q(status='ACEITA')),
        recusadas=Count('id', filter=Q(status='RECUSADA')),
    ).order_by('-total')
    for i, r in enumerate(route_rows, start=2):
        ws_route.cell(row=i, column=1, value=r['sending_sector__name'] or 'N/A')
        ws_route.cell(row=i, column=2, value=r['receiving_sector__name'] or 'N/A')
        ws_route.cell(row=i, column=3, value=r['total'])
        ws_route.cell(row=i, column=4, value=r['aceitas'])
        ws_route.cell(row=i, column=5, value=r['recusadas'])
    for col, width in zip('ABCDE', [28, 28, 10, 10, 12]):
        ws_route.column_dimensions[col].width = width

    # ===== Aba 3: Detalhado =====
    ws_det = wb.create_sheet('Detalhado')
    det_headers = [
        'Criado em', 'Produto', 'IMEI', 'Faturamento 87', 'Número da NF', 'Loja envia', 'Resp. envia',
        'Loja recebe', 'Resp. recebe', 'Criado por', 'Status', 'Respondido por', 'Respondido em',
    ]
    for col, h in enumerate(det_headers, start=1):
        ws_det.cell(row=1, column=col, value=h)
    style_headers(ws_det, 1, len(det_headers))
    detail_qs = qs.select_related(
        'created_by', 'sending_sector', 'sending_manager',
        'receiving_sector', 'receiving_manager', 'responded_by',
    ).order_by('-created_at')
    for i, t in enumerate(detail_qs, start=2):
        ws_det.cell(row=i, column=1, value=timezone.localtime(t.created_at).strftime('%d/%m/%Y %H:%M'))
        ws_det.cell(row=i, column=2, value=t.product_name)
        ws_det.cell(row=i, column=3, value=t.imei)
        ws_det.cell(row=i, column=4, value=t.faturamento_87)
        ws_det.cell(row=i, column=5, value=t.nf_number)
        ws_det.cell(row=i, column=6, value=t.sending_sector.name if t.sending_sector_id else 'N/A')
        ws_det.cell(row=i, column=7, value=(t.sending_manager.get_full_name() or t.sending_manager.username) if t.sending_manager_id else 'N/A')
        ws_det.cell(row=i, column=8, value=t.receiving_sector.name if t.receiving_sector_id else 'N/A')
        ws_det.cell(row=i, column=9, value=(t.receiving_manager.get_full_name() or t.receiving_manager.username) if t.receiving_manager_id else 'N/A')
        ws_det.cell(row=i, column=10, value=t.created_by.get_full_name() or t.created_by.username)
        ws_det.cell(row=i, column=11, value=status_labels.get(t.status, t.status))
        ws_det.cell(row=i, column=12, value=(t.responded_by.get_full_name() or t.responded_by.username) if t.responded_by_id else '')
        ws_det.cell(row=i, column=13, value=timezone.localtime(t.responded_at).strftime('%d/%m/%Y %H:%M') if t.responded_at else '')
    for col, width in zip('ABCDEFGHIJKLM', [17, 24, 18, 18, 16, 20, 20, 20, 20, 22, 20, 20, 17]):
        ws_det.column_dimensions[col].width = width

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    filename = f'relatorio_transferencias_{timezone.localtime(timezone.now()).strftime("%Y%m%d_%H%M")}.xlsx'
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response


@login_required
def get_sector_categories(request, sector_id):
    """Buscar categorias de um setor específico"""
    from .models_chat import SupportCategory
    from users.models import Sector
    
    # Verificar se é o setor Ilha de Qualidade
    try:
        sector = Sector.objects.get(id=sector_id)
    except Sector.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Setor não encontrado'})
    
    categories = SupportCategory.objects.filter(
        sector_id=sector_id, 
        is_active=True
    ).order_by('name')
    
    categories_data = [
        {
            'id': c.id,
            'name': c.name,
            'description': c.description,
            'request_customer_cpf': c.request_customer_cpf
        }
        for c in categories
    ]
    
    return JsonResponse({'success': True, 'categories': categories_data})


@login_required
@require_POST
def upload_chat_file(request, chat_id):
    """Upload de arquivos no chat de suporte"""
    import json
    from .models_chat import SupportChatFile
    
    chat = get_object_or_404(SupportChat, id=chat_id)
    
    # Verificar se pode enviar arquivos neste chat
    if chat.user != request.user and not hasattr(request.user, 'support_agent'):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'Nenhum arquivo enviado'})
    
    uploaded_file = request.FILES['file']
    
    # Determinar tipo do arquivo
    file_type = 'DOCUMENT'
    if uploaded_file.content_type.startswith('image/'):
        file_type = 'IMAGE'
    elif uploaded_file.content_type.startswith('video/'):
        file_type = 'VIDEO'
    elif uploaded_file.content_type.startswith('audio/'):
        file_type = 'AUDIO'
    
    # Criar mensagem primeiro
    message_text = request.POST.get('message', f'Arquivo enviado: {uploaded_file.name}')
    message = SupportChatMessage.objects.create(
        chat=chat,
        user=request.user,
        message=message_text
    )
    
    # Criar arquivo
    chat_file = SupportChatFile.objects.create(
        chat=chat,
        message=message,
        file=uploaded_file,
        file_type=file_type,
        original_name=uploaded_file.name,
        file_size=uploaded_file.size
    )
    
    return JsonResponse({
        'success': True,
        'file': {
            'id': chat_file.id,
            'type': file_type,
            'name': chat_file.original_name,
            'size': chat_file.file_size,
            'url': chat_file.file.url
        }
    })


@login_required
@require_POST
def rate_support_chat(request, chat_id):
    """Avaliar atendimento de suporte"""
    import json
    from .models_chat import SupportChatRating
    
    chat = get_object_or_404(SupportChat, id=chat_id)
    
    # Apenas o dono do chat pode avaliar
    if chat.user != request.user:
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    data = json.loads(request.body)
    rating_value = data.get('rating')
    feedback = data.get('feedback', '')
    
    if not rating_value or rating_value not in [1, 2, 3, 4, 5]:
        return JsonResponse({'success': False, 'error': 'Avaliação inválida'})
    
    # Criar ou atualizar avaliação
    rating, created = SupportChatRating.objects.get_or_create(
        chat=chat,
        defaults={'rating': rating_value, 'feedback': feedback}
    )
    
    if not created:
        rating.rating = rating_value
        rating.feedback = feedback
        rating.save()
    
    # Se a avaliação for ruim (1 ou 2), reabrir o chat
    if rating_value <= 2:
        chat.status = 'ABERTO'
        chat.assigned_to = None
        chat.save()
        
        # Criar mensagem automática
        SupportChatMessage.objects.create(
            chat=chat,
            user=request.user,
            message=f"Chat reaberto devido à avaliação negativa. Feedback: {feedback}" if feedback else "Chat reaberto devido à avaliação negativa."
        )
        
        return JsonResponse({
            'success': True, 
            'message': 'Avaliação registrada. O chat foi reaberto para nova análise.',
            'reopened': True
        })
    else:
        chat.status = 'FECHADO'
        chat.closed_at = timezone.now()
        chat.save()
        
        return JsonResponse({
            'success': True, 
            'message': 'Obrigado pela sua avaliação! O chat foi finalizado.',
            'closed': True
        })


@login_required
def support_admin_dashboard(request):
    """Dashboard administrativo do suporte"""
    from django.db.models import Count, Q, Avg
    from .models_chat import SupportChat, SupportChatRating
    from users.models import Sector
    
    # Verificar se é agente de suporte
    is_support_agent = SupportAgent.objects.filter(
        user=request.user,
        is_active=True
    ).exists()
    
    # Verificar permissões de acesso: SUPERVISOR ou maior, ou agente de suporte
    if not (request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or is_support_agent or request.user.is_superuser):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    # Obter setores do usuário
    if request.user.is_superuser:
        user_sectors = Sector.objects.all()
        base_filter = Q()  # Superuser vê tudo
    else:
        user_sectors_list = list(request.user.sectors.all())
        if request.user.sector:
            user_sectors_list.append(request.user.sector)
        user_sectors = Sector.objects.filter(id__in=[s.id for s in user_sectors_list])
        base_filter = Q(sector__in=user_sectors)
    
    # Estatísticas filtradas por setor
    total_chats = SupportChat.objects.filter(base_filter).count()
    open_chats = SupportChat.objects.filter(base_filter, status__in=['AGUARDANDO', 'ABERTO']).count()
    in_progress_chats = SupportChat.objects.filter(base_filter, status='EM_ANDAMENTO').count()
    closed_chats = SupportChat.objects.filter(base_filter, status='FECHADO').count()
    
    # Chats por prioridade (filtrados)
    priority_stats = SupportChat.objects.filter(base_filter).values('priority').annotate(count=Count('id'))
    
    # Avaliação média (filtrada)
    avg_rating = SupportChatRating.objects.filter(chat__in=SupportChat.objects.filter(base_filter)).aggregate(avg=Avg('rating'))['avg'] or 0
    
    # Chats (filtrados por setor) - excluir fechados antigos para performance
    from datetime import timedelta
    recent_chats = SupportChat.objects.filter(base_filter).exclude(
        status='FECHADO', closed_at__lt=timezone.now() - timedelta(days=30)
    ).select_related(
        'user', 'user__sector', 'assigned_to', 'sector', 'category'
    ).prefetch_related(
        # can_assume olha os agentes padrão da categoria: sem isto eram 2 consultas por chamado.
        'category__default_agents'
    ).order_by('-created_at')
    
    # Agentes de suporte (filtrados por setor)
    if request.user.is_superuser:
        agents_qs = SupportAgent.objects.filter(is_active=True)
    else:
        agents_qs = SupportAgent.objects.filter(is_active=True, sectors__in=user_sectors).distinct()
    
    agents_qs = agents_qs.select_related('user').prefetch_related('sectors')
    
    # Serializar agentes para JSON
    agents_data = []
    for agent in agents_qs:
        agents_data.append({
            'id': agent.id,
            'user': {
                'id': agent.user.id,
                'name': agent.user.get_full_name(),
                'email': agent.user.email
            },
            'can_assign_tickets': agent.can_assign_tickets,
            'sectors': [{'id': s.id, 'name': s.name} for s in agent.sectors.all()]
        })
    
    # Serializar chats para JSON (se for AJAX request)
    recent_chats_data = []
    for chat in recent_chats:
        # Calcular se o usuário pode assumir este ticket
        can_assume = False
        if is_support_agent and not chat.assigned_to:
            if chat.category:
                try:
                    category_agents = chat.category.default_agents.all()
                    if category_agents.exists():
                        can_assume = request.user in list(category_agents)
                    else:
                        can_assume = True  # Sem agentes padrão, qualquer um pode assumir
                except Exception:
                    can_assume = True
            else:
                can_assume = True  # Sem categoria, qualquer agente pode assumir
        
        recent_chats_data.append({
            'id': chat.id,
            'protocol': chat.protocol,
            'title': chat.title,
            'status': chat.status,
            'get_status_display': chat.get_status_display(),
            'priority': chat.priority.lower() if chat.priority else 'media',
            'get_priority_display': chat.get_priority_display(),
            'user': {
                'id': chat.user.id,
                'get_full_name': chat.user.get_full_name()
            },
            # Setor de abertura: o setor do colaborador que abriu o chamado
            # (é dele que vem o ADABAS da loja).
            'origem': {
                'id': chat.user.sector.id,
                'name': chat.user.sector.name,
                'adabas': chat.user.sector.adabas,
            } if chat.user.sector_id else None,
            'sector': {
                'id': chat.sector.id,
                'name': chat.sector.name
            } if chat.sector else None,
            'category': {
                'id': chat.category.id,
                'name': chat.category.name
            } if chat.category else None,
            'customer_cpf': chat.customer_cpf,
            'assigned_to': {
                'id': chat.assigned_to.id,
                'get_full_name': chat.assigned_to.get_full_name()
            } if chat.assigned_to else None,
            'created_at': timezone.localtime(chat.created_at).isoformat(),
            'started_at': timezone.localtime(chat.started_at).isoformat() if getattr(chat, 'started_at', None) else None,
            'closed_at': timezone.localtime(chat.closed_at).isoformat() if chat.closed_at else None,
            'can_assume': can_assume
        })
    
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    is_superadmin = request.user.hierarchy == 'SUPERADMIN' or request.user.is_superuser
    
    context = {
        'stats': {
            'total': total_chats,
            'open': open_chats,
            'in_progress': in_progress_chats,
            'closed': closed_chats,
            'avg_rating': round(avg_rating, 1)
        },
        'priority_stats': list(priority_stats),
        'recent_chats': recent_chats_data,
        'agents': agents_data,
        'is_support_agent': is_support_agent,
        'is_supervisor_or_higher': is_supervisor_or_higher,
        'is_superadmin': is_superadmin,
        'user_sectors': [{'id': s.id, 'name': s.name} for s in user_sectors]
    }
    
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.GET.get('format') == 'json':
        return JsonResponse(context, safe=False)
    
    return render(request, 'support/admin_dashboard.html', context)


@login_required
def manage_support_categories(request):
    """Gerenciar categorias de suporte"""
    # Verificar permissões de admin: SUPERVISOR ou maior
    if not (request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser):
        if request.method == 'POST':
            return JsonResponse({'success': False, 'error': 'Acesso negado'})
        else:
            messages.error(request, 'Você não tem permissão para acessar esta área.')
            return redirect('core:home')
    
    from .models_chat import SupportCategory
    from users.models import Sector
    
    # Obter setores do usuário
    if request.user.is_superuser:
        user_sectors = Sector.objects.all()
    else:
        user_sectors = list(request.user.sectors.all())
        if request.user.sector:
            user_sectors.append(request.user.sector)
        user_sectors = Sector.objects.filter(id__in=[s.id for s in user_sectors])
    
    if request.method == 'POST':
        import json
        data = json.loads(request.body)
        
        if data.get('action') == 'create':
            sector = get_object_or_404(Sector, id=data['sector_id'])
            
            # Verificar se o usuário pode criar categoria neste setor
            if not request.user.is_superuser and sector not in user_sectors:
                return JsonResponse({'success': False, 'error': 'Você não pode criar categorias neste setor'})
            
            category = SupportCategory.objects.create(
                name=data['name'],
                sector=sector,
                description=data.get('description', '')
            )
            
            # Processar agentes padrão (múltiplos) - com tratamento de erro
            try:
                from users.models import User
                default_agent_ids = data.get('default_agent_ids', [])
                if default_agent_ids:
                    agents = User.objects.filter(id__in=default_agent_ids)
                    category.default_agents.set(agents)
            except Exception:
                pass  # Campo pode não existir ainda
            
            return JsonResponse({'success': True, 'category_id': category.id})
        
        elif data.get('action') == 'update':
            category = get_object_or_404(SupportCategory, id=data['category_id'])
            
            # Verificar se o usuário pode editar categoria deste setor
            if not request.user.is_superuser and category.sector not in user_sectors:
                return JsonResponse({'success': False, 'error': 'Você não pode editar categorias deste setor'})
            
            category.name = data['name']
            category.description = data.get('description', '')
            category.save()
            
            # Processar agentes padrão (múltiplos) - com tratamento de erro
            try:
                from users.models import User
                default_agent_ids = data.get('default_agent_ids', [])
                agents = User.objects.filter(id__in=default_agent_ids) if default_agent_ids else []
                category.default_agents.set(agents)
            except Exception:
                pass  # Campo pode não existir ainda
            
            return JsonResponse({'success': True})
        
        elif data.get('action') == 'delete':
            category = get_object_or_404(SupportCategory, id=data['category_id'])
            
            # Verificar se o usuário pode deletar categoria deste setor
            if not request.user.is_superuser and category.sector not in user_sectors:
                return JsonResponse({'success': False, 'error': 'Você não pode deletar categorias deste setor'})
            
            category.delete()
            return JsonResponse({'success': True})
    
    # Filtrar categorias pelos setores do usuário
    categories = SupportCategory.objects.filter(sector__in=user_sectors).select_related('sector').order_by('sector__name', 'name')
    
    return render(request, 'support/manage_categories.html', {
        'categories': categories,
        'sectors': user_sectors.order_by('name')
    })


@login_required
def manage_support_agents(request):
    """Gerenciar agentes de suporte"""
    # Verificar permissões de admin: SUPERVISOR ou maior
    if not (request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser):
        if request.method == 'POST':
            return JsonResponse({'success': False, 'error': 'Acesso negado'})
        else:
            messages.error(request, 'Você não tem permissão para acessar esta área.')
            return redirect('core:home')
    
    from .models_chat import SupportAgent
    from users.models import Sector
    
    # Obter setores do usuário
    if request.user.is_superuser:
        user_sectors = Sector.objects.all()
    else:
        user_sectors = list(request.user.sectors.all())
        if request.user.sector:
            user_sectors.append(request.user.sector)
        user_sectors = Sector.objects.filter(id__in=[s.id for s in user_sectors])
    
    if request.method == 'POST':
        import json
        data = json.loads(request.body)
        
        if data.get('action') == 'create':
            user = get_object_or_404(User, id=data['user_id'])
            sector_ids = data.get('sector_ids', [])
            
            # Verificar se o supervisor pode atribuir para esses setores
            if not request.user.is_superuser:
                user_sector_ids = [s.id for s in user_sectors]
                if not all(sid in user_sector_ids for sid in sector_ids):
                    return JsonResponse({'success': False, 'error': 'Você não pode atribuir agentes para setores que não gerencia'})
            
            agent, created = SupportAgent.objects.get_or_create(
                user=user,
                defaults={'can_assign_tickets': data.get('can_assign_tickets', False)}
            )
            
            # Adicionar setores
            if sector_ids:
                agent.sectors.set(sector_ids)
            
            return JsonResponse({'success': True, 'created': created})
        
        elif data.get('action') == 'update':
            agent = get_object_or_404(SupportAgent, id=data['agent_id'])
            sector_ids = data.get('sector_ids', [])
            
            # Verificar se o supervisor pode editar agente desses setores
            if not request.user.is_superuser:
                user_sector_ids = [s.id for s in user_sectors]
                if not all(sid in user_sector_ids for sid in sector_ids):
                    return JsonResponse({'success': False, 'error': 'Você não pode editar agentes de setores que não gerencia'})
            
            agent.can_assign_tickets = data.get('can_assign_tickets', False)
            agent.is_active = data.get('is_active', True)
            agent.save()
            
            # Atualizar setores
            if sector_ids:
                agent.sectors.set(sector_ids)
            
            return JsonResponse({'success': True})
        
        elif data.get('action') == 'delete':
            agent = get_object_or_404(SupportAgent, id=data['agent_id'])
            
            # Verificar se o supervisor pode deletar agente
            if not request.user.is_superuser:
                agent_sector_ids = [s.id for s in agent.sectors.all()]
                user_sector_ids = [s.id for s in user_sectors]
                if not any(sid in user_sector_ids for sid in agent_sector_ids):
                    return JsonResponse({'success': False, 'error': 'Você não pode deletar agentes de setores que não gerencia'})
            
            agent.delete()
            return JsonResponse({'success': True})
    
    # Filtrar agentes que atendem os setores do supervisor
    if request.user.is_superuser:
        agents = SupportAgent.objects.all()
    else:
        agents = SupportAgent.objects.filter(sectors__in=user_sectors).distinct()
    
    agents = agents.select_related('user').prefetch_related('sectors').order_by('user__first_name')
    
    # Usuários disponíveis dos setores do supervisor
    available_users = User.objects.filter(
        is_active=True,
        hierarchy__in=['ADMIN', 'SUPERVISOR', 'FUNCIONARIO']
    ).exclude(support_agent__isnull=False).order_by('first_name')
    
    # Filtrar usuários pelos setores se não for superuser
    if not request.user.is_superuser:
        available_users = available_users.filter(
            Q(sectors__in=user_sectors) | Q(sector__in=user_sectors)
        ).distinct()
    
    return render(request, 'support/manage_agents.html', {
        'agents': agents,
        'available_users': available_users,
        'user_sectors': user_sectors.order_by('name')
    })


def support_admin_template(request):
    """Template do dashboard administrativo"""
    # Permitir acesso para SUPERVISOR ou hierarquia maior, além de agentes de suporte
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    
    # Verificar se é agente de suporte
    is_support_agent = SupportAgent.objects.filter(
        user=request.user, 
        is_active=True
    ).exists()
    
    # Permitir acesso se for supervisor+ OU agente de suporte
    if not (is_supervisor_or_higher or is_support_agent):
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('core:home')
    
    # Obter setores do usuário
    from users.models import Sector
    if request.user.is_superuser:
        user_sectors = Sector.objects.all()
    else:
        user_sectors_list = list(request.user.sectors.all())
        if request.user.sector:
            user_sectors_list.append(request.user.sector)
        user_sectors = Sector.objects.filter(id__in=[s.id for s in user_sectors_list])
    
    # Filtrar chats por setores do usuário
    if request.user.is_superuser:
        chats_filter = Q()
    else:
        chats_filter = Q(sector__in=user_sectors)
    
    # Estatísticas básicas para o template (filtradas por setor)
    stats = {
        'total': SupportChat.objects.filter(chats_filter).count(),
        'open': SupportChat.objects.filter(chats_filter, status__in=['AGUARDANDO', 'ABERTO']).count(),
        'in_progress': SupportChat.objects.filter(chats_filter, status='EM_ANDAMENTO').count(),
        'closed': SupportChat.objects.filter(chats_filter, status='FECHADO').count(),
        'avg_rating': round(SupportChatRating.objects.filter(
            chat__in=SupportChat.objects.filter(chats_filter)
        ).aggregate(avg_rating=models.Avg('rating'))['avg_rating'] or 0, 1)
    }
    
    # Lista de setores do usuário para o template (excluindo setores com "loja" no nome)
    user_sectors_data = [
        {'id': sector.id, 'name': sector.name} 
        for sector in user_sectors
        if 'loja' not in sector.name.lower()
    ]
    
    return render(request, 'support/admin_dashboard.html', {
        'stats': stats,
        'is_support_agent': is_support_agent,
        'user_sectors': user_sectors_data
    })


def assign_chat_to_agent(request, chat_id):
    """Atribui um chat a um agente"""
    if not request.user.is_staff:
        return JsonResponse({'error': 'Acesso negado'}, status=403)
    
    if request.method == 'POST':
        try:
            chat = SupportChat.objects.get(id=chat_id)
            chat.assigned_to = request.user
            chat.save()
            
            return JsonResponse({'success': True})
        except SupportChat.DoesNotExist:
            return JsonResponse({'error': 'Chat não encontrado'}, status=404)
    
    return JsonResponse({'error': 'Método inválido'}, status=405)


@login_required
def support_metrics_page(request):
    """Página completa de métricas de suporte"""
    # Permitir acesso para SUPERVISOR ou hierarquia maior, ou agentes
    is_supervisor_or_higher = request.user.is_superuser or request.user.hierarchy in ['SUPERADMIN', 'ADMIN', 'SUPERVISOR', 'ADMINISTRATIVO']
    is_support_agent = SupportAgent.objects.filter(user=request.user, is_active=True).exists()
    
    if not (is_supervisor_or_higher or is_support_agent):
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('core:home')

    is_superadmin = request.user.is_superuser or request.user.hierarchy == 'SUPERADMIN'
    sectors = []
    agents = []

    if is_superadmin:
        from users.models import Sector

        sectors = Sector.objects.all().order_by('name')
        agents = SupportAgent.objects.filter(is_active=True).select_related('user').order_by(
            'user__first_name',
            'user__last_name'
        )

    return render(request, 'support/metrics_page.html', {
        'is_superadmin': is_superadmin,
        'metrics_sectors': sectors,
        'metrics_agents': agents,
    })


def export_metrics_report(request):
    """Exporta relatório de métricas em Excel"""
    from datetime import datetime, timedelta
    from django.db.models import Count, Avg, Q
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from django.http import HttpResponse
    
    # Permitir acesso para SUPERVISOR ou maior
    if not (request.user.is_superuser or request.user.hierarchy in ['SUPERADMIN', 'ADMIN', 'SUPERVISOR', 'ADMINISTRATIVO']):
        return JsonResponse({'error': 'Acesso negado'}, status=403)
    
    # Suportar tanto period (dias) quanto start_date/end_date
    start_date_param = request.GET.get('start_date')
    end_date_param = request.GET.get('end_date')
    
    if start_date_param and end_date_param:
        start_date = datetime.strptime(start_date_param, '%Y-%m-%d')
        end_date_dt = datetime.strptime(end_date_param, '%Y-%m-%d')
        period_days = (end_date_dt - start_date).days or 30
        period_label = f'{start_date.strftime("%d/%m/%Y")} a {end_date_dt.strftime("%d/%m/%Y")}'
    else:
        period_days = int(request.GET.get('period', 30))
        start_date = datetime.now() - timedelta(days=period_days)
        period_label = f'Últimos {period_days} dias'
    
    # Criar workbook
    wb = Workbook()
    
    # ========== ABA 1: Resumo Geral ==========
    ws_resumo = wb.active
    ws_resumo.title = 'Resumo Geral'
    
    # Estilos
    header_font = Font(bold=True, color='FFFFFF', size=12)
    header_fill = PatternFill(start_color='FF6B35', end_color='FF6B35', fill_type='solid')
    title_font = Font(bold=True, size=14)
    border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    
    # Título
    ws_resumo['A1'] = f'Relatório de Métricas de Suporte - {period_label}'
    ws_resumo['A1'].font = title_font
    ws_resumo.merge_cells('A1:E1')
    ws_resumo['A2'] = f'Gerado em: {datetime.now().strftime("%d/%m/%Y %H:%M")}'
    
    # Estatísticas principais
    total_tickets = SupportChat.objects.filter(created_at__gte=start_date).count()
    closed_tickets = SupportChat.objects.filter(created_at__gte=start_date, status='FECHADO').count()
    resolution_rate = round((closed_tickets / total_tickets * 100) if total_tickets > 0 else 0, 1)
    avg_rating = round(SupportChatRating.objects.filter(
        chat__created_at__gte=start_date
    ).aggregate(avg_rating=Avg('rating'))['avg_rating'] or 0, 1)
    
    # Headers das métricas
    ws_resumo['A4'] = 'Métrica'
    ws_resumo['B4'] = 'Valor'
    for col in ['A', 'B']:
        ws_resumo[f'{col}4'].font = header_font
        ws_resumo[f'{col}4'].fill = header_fill
        ws_resumo[f'{col}4'].border = border
    
    # Dados das métricas
    metricas = [
        ('Total de Atendimentos', total_tickets),
        ('Atendimentos Fechados', closed_tickets),
        ('Taxa de Resolução', f'{resolution_rate}%'),
        ('Avaliação Média', f'{avg_rating}/5'),
    ]
    
    for i, (nome, valor) in enumerate(metricas, start=5):
        ws_resumo[f'A{i}'] = nome
        ws_resumo[f'B{i}'] = valor
        ws_resumo[f'A{i}'].border = border
        ws_resumo[f'B{i}'].border = border
    
    # Ajustar larguras
    ws_resumo.column_dimensions['A'].width = 30
    ws_resumo.column_dimensions['B'].width = 20
    
    # ========== ABA 2: Por Categoria ==========
    ws_cat = wb.create_sheet('Por Categoria')
    
    # Headers
    headers_cat = ['Categoria', 'Setor', 'Total', 'Abertos', 'Em Andamento', 'Fechados']
    for col, header in enumerate(headers_cat, start=1):
        cell = ws_cat.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = border
    
    # Dados por categoria
    categories = SupportCategory.objects.annotate(
        total=Count('support_chats', filter=Q(support_chats__created_at__gte=start_date)),
        abertos=Count('support_chats', filter=Q(support_chats__created_at__gte=start_date, support_chats__status__in=['AGUARDANDO', 'ABERTO'])),
        em_andamento=Count('support_chats', filter=Q(support_chats__created_at__gte=start_date, support_chats__status='EM_ANDAMENTO')),
        fechados=Count('support_chats', filter=Q(support_chats__created_at__gte=start_date, support_chats__status='FECHADO'))
    ).select_related('sector').order_by('-total')
    
    for row, cat in enumerate(categories, start=2):
        ws_cat.cell(row=row, column=1, value=cat.name).border = border
        ws_cat.cell(row=row, column=2, value=cat.sector.name if cat.sector else 'N/A').border = border
        ws_cat.cell(row=row, column=3, value=cat.total).border = border
        ws_cat.cell(row=row, column=4, value=cat.abertos).border = border
        ws_cat.cell(row=row, column=5, value=cat.em_andamento).border = border
        ws_cat.cell(row=row, column=6, value=cat.fechados).border = border
    
    # Ajustar larguras
    for col in range(1, 7):
        ws_cat.column_dimensions[get_column_letter(col)].width = 18
    
    # ========== ABA 3: Por Agente ==========
    ws_agente = wb.create_sheet('Por Agente')
    
    # Headers
    headers_agente = ['Agente', 'Total Atendimentos', 'Fechados', 'Taxa de Resolução', 'Avaliação Média']
    for col, header in enumerate(headers_agente, start=1):
        cell = ws_agente.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = border
    
    # Dados por agente
    from django.contrib.auth import get_user_model
    User = get_user_model()
    
    agents = SupportAgent.objects.filter(is_active=True).select_related('user')
    row_num = 2
    for agent in agents:
        total = SupportChat.objects.filter(assigned_to=agent.user, created_at__gte=start_date).count()
        closed = SupportChat.objects.filter(assigned_to=agent.user, created_at__gte=start_date, status='FECHADO').count()
        rate = round((closed / total * 100) if total > 0 else 0, 1)
        avg = SupportChatRating.objects.filter(
            chat__assigned_to=agent.user,
            chat__created_at__gte=start_date
        ).aggregate(avg_rating=Avg('rating'))['avg_rating'] or 0
        
        if total > 0:
            ws_agente.cell(row=row_num, column=1, value=agent.user.get_full_name()).border = border
            ws_agente.cell(row=row_num, column=2, value=total).border = border
            ws_agente.cell(row=row_num, column=3, value=closed).border = border
            ws_agente.cell(row=row_num, column=4, value=f'{rate}%').border = border
            ws_agente.cell(row=row_num, column=5, value=round(avg, 1)).border = border
            row_num += 1
    
    # Ajustar larguras
    for col in range(1, 6):
        ws_agente.column_dimensions[get_column_letter(col)].width = 22
    
    # ========== ABA 4: Todos os Chats ==========
    ws_chats = wb.create_sheet('Todos os Chats')
    
    def format_cpf(cpf_value):
        cpf_digits = ''.join(filter(str.isdigit, str(cpf_value or '')))
        if len(cpf_digits) == 11:
            return f'{cpf_digits[:3]}.{cpf_digits[3:6]}.{cpf_digits[6:9]}-{cpf_digits[9:]}'
        return cpf_value or ''

    # Headers
    headers_chats = ['ID', 'Protocolo', 'Título', 'Cliente', 'CPF Cliente', 'Setor', 'Categoria', 'Status', 'Agente', 'Criado em', 'Fechado em']
    for col, header in enumerate(headers_chats, start=1):
        cell = ws_chats.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = border
    
    # Todos os chats do período
    chats = SupportChat.objects.filter(
        created_at__gte=start_date
    ).select_related('user', 'sector', 'category', 'assigned_to').order_by('-created_at')
    
    for row, chat in enumerate(chats, start=2):
        ws_chats.cell(row=row, column=1, value=chat.id).border = border
        ws_chats.cell(row=row, column=2, value=getattr(chat, 'protocol', '') or '').border = border
        ws_chats.cell(row=row, column=3, value=chat.title).border = border
        ws_chats.cell(row=row, column=4, value=chat.user.get_full_name()).border = border
        should_export_cpf = bool(chat.category and getattr(chat.category, 'request_customer_cpf', False))
        cpf_value = format_cpf(chat.customer_cpf) if should_export_cpf else ''

        ws_chats.cell(row=row, column=5, value=cpf_value).border = border
        ws_chats.cell(row=row, column=6, value=chat.sector.name if chat.sector else 'N/A').border = border
        ws_chats.cell(row=row, column=7, value=chat.category.name if chat.category else 'N/A').border = border
        ws_chats.cell(row=row, column=8, value=chat.get_status_display()).border = border
        ws_chats.cell(row=row, column=9, value=chat.assigned_to.get_full_name() if chat.assigned_to else 'Não atribuído').border = border
        ws_chats.cell(row=row, column=10, value=timezone.localtime(chat.created_at).strftime('%d/%m/%Y %H:%M')).border = border
        ws_chats.cell(row=row, column=11, value=timezone.localtime(chat.closed_at).strftime('%d/%m/%Y %H:%M') if chat.closed_at else '').border = border
    
    # Ajustar larguras
    widths = [8, 18, 40, 25, 18, 20, 25, 15, 25, 18, 18]
    for col, width in enumerate(widths, start=1):
        ws_chats.column_dimensions[get_column_letter(col)].width = width
    
    # ========== ABA 5: Por Setor ==========
    ws_setor = wb.create_sheet('Por Setor')
    
    # Headers
    headers_setor = ['Setor', 'Total', 'Abertos', 'Em Andamento', 'Fechados', 'Fechados']
    for col, header in enumerate(headers_setor, start=1):
        cell = ws_setor.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = border
    
    # Dados por setor
    from users.models import Sector as SectorModel
    all_sectors = SectorModel.objects.all()
    row_setor = 2
    for sector in all_sectors:
        sector_tickets = SupportChat.objects.filter(sector=sector, created_at__gte=start_date)
        total = sector_tickets.count()
        if total > 0:
            ws_setor.cell(row=row_setor, column=1, value=sector.name).border = border
            ws_setor.cell(row=row_setor, column=2, value=total).border = border
            ws_setor.cell(row=row_setor, column=3, value=sector_tickets.filter(status__in=['AGUARDANDO', 'ABERTO']).count()).border = border
            ws_setor.cell(row=row_setor, column=4, value=sector_tickets.filter(status='EM_ANDAMENTO').count()).border = border
            ws_setor.cell(row=row_setor, column=5, value=sector_tickets.filter(status='FECHADO').count()).border = border
            ws_setor.cell(row=row_setor, column=6, value=sector_tickets.filter(status='FECHADO').count()).border = border
            row_setor += 1
    
    for col in range(1, 7):
        ws_setor.column_dimensions[get_column_letter(col)].width = 20
    
    # ========== ABA 6: Média por Dia ==========
    ws_dia = wb.create_sheet('Média por Dia')
    
    # Headers
    headers_dia = ['Data', 'Tickets Criados', 'Tickets Fechados', 'Tickets Fechados']
    for col, header in enumerate(headers_dia, start=1):
        cell = ws_dia.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = border
    
    # Dados diários
    from datetime import timedelta as td_alias
    current_date = start_date
    row_dia = 2
    total_days_count = 0
    total_created_count = 0
    while current_date.date() <= datetime.now().date():
        day_created = SupportChat.objects.filter(created_at__date=current_date.date()).count()
        day_closed = SupportChat.objects.filter(created_at__date=current_date.date(), status='FECHADO').count()
        
        ws_dia.cell(row=row_dia, column=1, value=current_date.strftime('%d/%m/%Y')).border = border
        ws_dia.cell(row=row_dia, column=2, value=day_created).border = border
        ws_dia.cell(row=row_dia, column=3, value=day_closed).border = border
        
        total_days_count += 1
        total_created_count += day_created
        row_dia += 1
        current_date += td_alias(days=1)
    
    # Linha de média
    avg_per_day = round(total_created_count / total_days_count, 2) if total_days_count > 0 else 0
    ws_dia.cell(row=row_dia + 1, column=1, value='MÉDIA POR DIA').font = Font(bold=True)
    ws_dia.cell(row=row_dia + 1, column=1, value='MÉDIA POR DIA').border = border
    ws_dia.cell(row=row_dia + 1, column=2, value=avg_per_day).border = border
    ws_dia.cell(row=row_dia + 1, column=2, value=avg_per_day).font = Font(bold=True)
    
    for col in range(1, 5):
        ws_dia.column_dimensions[get_column_letter(col)].width = 20
    
    # ========== ABA 7: Por Setor do Usuário ==========
    ws_user_setor = wb.create_sheet('Por Setor do Usuário')
    
    # Headers
    headers_user_setor = ['Setor do Usuário', 'Total', 'Abertos', 'Em Andamento', 'Fechados', 'Fechados']
    for col, header in enumerate(headers_user_setor, start=1):
        cell = ws_user_setor.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = border
    
    # Dados por setor do usuário que abriu
    from django.db.models import Count as CountExport
    user_sector_data = SupportChat.objects.filter(
        created_at__gte=start_date
    ).values(
        'user__sector__id', 'user__sector__name'
    ).annotate(
        total=CountExport('id')
    ).filter(user__sector__isnull=False).order_by('-total')
    
    row_us = 2
    for item in user_sector_data:
        sector_id = item['user__sector__id']
        sector_name = item['user__sector__name']
        us_tickets = SupportChat.objects.filter(created_at__gte=start_date, user__sector_id=sector_id)
        total_us = item['total']
        if total_us > 0:
            ws_user_setor.cell(row=row_us, column=1, value=sector_name).border = border
            ws_user_setor.cell(row=row_us, column=2, value=total_us).border = border
            ws_user_setor.cell(row=row_us, column=3, value=us_tickets.filter(status__in=['AGUARDANDO', 'ABERTO']).count()).border = border
            ws_user_setor.cell(row=row_us, column=4, value=us_tickets.filter(status='EM_ANDAMENTO').count()).border = border
            ws_user_setor.cell(row=row_us, column=5, value=us_tickets.filter(status='FECHADO').count()).border = border
            ws_user_setor.cell(row=row_us, column=6, value=us_tickets.filter(status='FECHADO').count()).border = border
            row_us += 1
    
    for col in range(1, 7):
        ws_user_setor.column_dimensions[get_column_letter(col)].width = 22
    
    # Atualizar aba Resumo com novas métricas
    next_row = 5 + len(metricas) + 1
    ws_resumo[f'A{next_row}'] = 'Média de Chamados por Dia'
    ws_resumo[f'B{next_row}'] = avg_per_day
    ws_resumo[f'A{next_row}'].border = border
    ws_resumo[f'B{next_row}'].border = border
    
    # Preparar resposta
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    filename = f'metricas_suporte_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    
    wb.save(response)
    return response


@login_required
def get_support_categories_api(request):
    """API para listar categorias de suporte do setor do usuário"""
    import json
    from users.models import Sector
    
    if request.method == 'GET':
        try:
            # Verificar se é supervisor ou maior, ou agente de suporte
            is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
            is_support_agent = SupportAgent.objects.filter(user=request.user, is_active=True).exists()
            
            # Se é supervisor/admin ou agente de suporte, vê todas as categorias
            if request.user.is_superuser or is_supervisor_or_higher or is_support_agent:
                # Mostrar TODAS as categorias ativas
                categories = SupportCategory.objects.filter(
                    is_active=True
                ).select_related('sector')
            else:
                # Usuários comuns veem apenas categorias dos seus setores
                user_sectors_list = list(request.user.sectors.all())
                if request.user.sector:
                    user_sectors_list.append(request.user.sector)
                user_sectors = Sector.objects.filter(id__in=[s.id for s in user_sectors_list])
                
                categories = SupportCategory.objects.filter(
                    sector__in=user_sectors,
                    is_active=True
                ).select_related('sector')
            
            # Tentar usar prefetch_related para default_agents se o campo existir
            try:
                categories = categories.prefetch_related('default_agents')
            except Exception:
                pass
            
            categories_data = []
            for cat in categories:
                cat_data = {
                    'id': cat.id,
                    'name': cat.name,
                    'description': cat.description,
                    'request_customer_cpf': cat.request_customer_cpf,
                    'sector': {
                        'id': cat.sector.id,
                        'name': cat.sector.name
                    } if cat.sector else None,
                    'is_active': cat.is_active
                }
                if is_supervisor_or_higher:
                    cat_data.update(grupo_whatsapp=cat.grupo_whatsapp, avisar_grupo=cat.avisar_grupo,
                                    grupo_whatsapp_erro=cat.grupo_whatsapp_erro)
                
                # Tentar acessar default_agents (pode não existir ainda)
                try:
                    cat_data['default_agents'] = [{
                        'id': agent.id,
                        'name': agent.get_full_name()
                    } for agent in cat.default_agents.all()]
                except Exception:
                    cat_data['default_agents'] = []
                
                categories_data.append(cat_data)
            
            return JsonResponse({'success': True, 'categories': categories_data})
        except Exception as e:
            import traceback
            return JsonResponse({'success': False, 'error': str(e), 'traceback': traceback.format_exc()}, status=500)
    
    elif request.method == 'POST':
        # Permitir SUPERVISOR ou hierarquia maior gerenciar categorias
        if request.user.hierarchy not in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] and not request.user.is_superuser:
            return JsonResponse({'success': False, 'error': 'Acesso negado'}, status=403)
        
        try:
            data = json.loads(request.body)
            action = data.get('action')
            
            # Obter setores do usuário para validações
            from users.models import Sector
            if request.user.is_superuser:
                user_sectors = Sector.objects.all()
            else:
                user_sectors_list = list(request.user.sectors.all())
                if request.user.sector:
                    user_sectors_list.append(request.user.sector)
                user_sectors = Sector.objects.filter(id__in=[s.id for s in user_sectors_list])
            
            if action == 'create':
                sector = get_object_or_404(Sector, id=data['sector_id'])
                
                # Validar que o setor pertence ao supervisor (exceto SUPERUSER)
                if not request.user.is_superuser and sector not in user_sectors:
                    return JsonResponse({'success': False, 'error': 'Você não pode criar categorias para este setor'}, status=403)
                
                category = SupportCategory.objects.create(
                    name=data['name'],
                    sector=sector,
                    description=data.get('description', ''),
                    request_customer_cpf=data.get('request_customer_cpf', False),
                    is_active=True
                )
                
                # Processar agentes padrão (múltiplos) - com tratamento de erro caso o campo não exista
                agents_list = []
                try:
                    from users.models import User
                    default_agent_ids = data.get('default_agent_ids', [])
                    if default_agent_ids:
                        agents = User.objects.filter(id__in=default_agent_ids)
                        category.default_agents.set(agents)
                        agents_list = [{'id': a.id, 'name': a.get_full_name()} for a in agents]
                except Exception:
                    pass  # Campo pode não existir ainda
                
                return JsonResponse({
                    'success': True,
                    'category': {
                        'id': category.id,
                        'name': category.name,
                        'description': category.description,
                        'request_customer_cpf': category.request_customer_cpf,
                        'sector': {'id': sector.id, 'name': sector.name},
                        'default_agents': agents_list
                    }
                })
            
            elif action == 'update':
                category = get_object_or_404(SupportCategory, id=data['category_id'])
                
                # Validar que o supervisor gerencia o setor da categoria
                if not request.user.is_superuser and category.sector not in user_sectors:
                    return JsonResponse({'success': False, 'error': 'Você não pode editar categorias de setores que não gerencia'}, status=403)
                
                category.name = data.get('name', category.name)
                category.description = data.get('description', category.description)
                category.request_customer_cpf = data.get('request_customer_cpf', category.request_customer_cpf)
                category.is_active = data.get('is_active', category.is_active)
                from .aviso_grupo import aplicar
                erro = aplicar(category, data)
                if erro:
                    return JsonResponse({'success': False, 'error': erro}, status=400)
                category.save()
                
                # Processar agentes padrão (múltiplos) - com tratamento de erro
                try:
                    from users.models import User
                    if 'default_agent_ids' in data:
                        default_agent_ids = data.get('default_agent_ids', [])
                        agents = User.objects.filter(id__in=default_agent_ids) if default_agent_ids else []
                        category.default_agents.set(agents)
                except Exception:
                    pass  # Campo pode não existir ainda
                
                return JsonResponse({'success': True})
            
            elif action == 'delete':
                category = get_object_or_404(SupportCategory, id=data['category_id'])
                
                # Validar que o supervisor gerencia o setor da categoria
                if not request.user.is_superuser and category.sector not in user_sectors:
                    return JsonResponse({'success': False, 'error': 'Você não pode deletar categorias de setores que não gerencia'}, status=403)
                
                category.delete()
                return JsonResponse({'success': True})
            
            return JsonResponse({'success': False, 'error': 'Ação inválida'})
            
        except Exception as e:
            return JsonResponse({'success': False, 'error': str(e)}, status=400)
    
    return JsonResponse({'success': False, 'error': 'Método não permitido'}, status=405)


@login_required
def get_support_agents_api(request):
    """API para listar e gerenciar agentes de suporte"""
    import json
    from users.models import Sector
    
    if request.method == 'GET':
        # Obter setores do usuário
        if request.user.is_superuser:
            user_sectors = Sector.objects.all()
        else:
            user_sectors = list(request.user.sectors.all())
            if request.user.sector:
                user_sectors.append(request.user.sector)
        
        # Listar agentes dos setores do usuário
        if request.user.is_superuser:
            agents = SupportAgent.objects.filter(is_active=True)
        else:
            agents = SupportAgent.objects.filter(
                is_active=True,
                sectors__in=user_sectors
            ).distinct()
        
        agents = agents.select_related('user', 'user__sector').prefetch_related('sectors')
        
        agents_data = [{
            'id': agent.id,
            'user': {
                'id': agent.user.id,
                'name': agent.user.get_full_name(),
                'email': agent.user.email,
                'sector': agent.user.sector.name if agent.user.sector else 'N/A'
            },
            'sectors': [{'id': s.id, 'name': s.name} for s in agent.sectors.all()],
            'can_assign_tickets': agent.can_assign_tickets,
            'is_active': agent.is_active
        } for agent in agents]
        
        return JsonResponse({'success': True, 'agents': agents_data})
    
    elif request.method == 'POST':
        # Permitir SUPERVISOR ou hierarquia maior gerenciar agentes
        if request.user.hierarchy not in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] and not request.user.is_superuser:
            return JsonResponse({'success': False, 'error': 'Acesso negado'}, status=403)
        
        try:
            data = json.loads(request.body)
            action = data.get('action')
            
            # Obter setores do usuário para validações
            from users.models import Sector
            if request.user.is_superuser:
                user_sectors = Sector.objects.all()
            else:
                user_sectors = list(request.user.sectors.all())
                if request.user.sector:
                    user_sectors.append(request.user.sector)
            
            if action == 'create':
                user = get_object_or_404(User, id=data['user_id'])
                
                # Verificar se já é agente
                if hasattr(user, 'support_agent'):
                    return JsonResponse({
                        'success': False,
                        'error': 'Usuário já é um agente de suporte'
                    }, status=400)
                
                # Validar que o usuário pertence aos setores do supervisor (exceto SUPERUSER)
                if not request.user.is_superuser:
                    user_in_same_sector = user.sectors.filter(id__in=[s.id for s in user_sectors]).exists()
                    if not user_in_same_sector:
                        return JsonResponse({
                            'success': False,
                            'error': 'Você só pode adicionar agentes dos seus setores'
                        }, status=403)
                
                agent = SupportAgent.objects.create(
                    user=user,
                    can_assign_tickets=data.get('can_assign_tickets', False),
                    is_active=True
                )
                
                return JsonResponse({
                    'success': True,
                    'agent': {
                        'id': agent.id,
                        'user': {
                            'id': user.id,
                            'name': user.get_full_name(),
                            'email': user.email,
                            'sector': user.sector.name if user.sector else 'N/A'
                        },
                        'can_assign_tickets': agent.can_assign_tickets,
                        'is_active': agent.is_active
                    }
                })
            
            elif action == 'update':
                agent = get_object_or_404(SupportAgent, id=data['agent_id'])
                
                # Validar se o supervisor gerencia os setores do agente
                if not request.user.is_superuser:
                    agent_sector_ids = [s.id for s in agent.sectors.all()]
                    user_sector_ids = [s.id for s in user_sectors]
                    if not any(sid in user_sector_ids for sid in agent_sector_ids):
                        return JsonResponse({'success': False, 'error': 'Você não pode editar agentes de setores que não gerencia'}, status=403)
                
                agent.can_assign_tickets = data.get('can_assign_tickets', agent.can_assign_tickets)
                agent.is_active = data.get('is_active', agent.is_active)
                agent.save()
                
                return JsonResponse({'success': True})
            
            elif action == 'delete':
                agent = get_object_or_404(SupportAgent, id=data['agent_id'])
                
                # Validar se o supervisor gerencia os setores do agente
                if not request.user.is_superuser:
                    agent_sector_ids = [s.id for s in agent.sectors.all()]
                    user_sector_ids = [s.id for s in user_sectors]
                    if not any(sid in user_sector_ids for sid in agent_sector_ids):
                        return JsonResponse({'success': False, 'error': 'Você não pode deletar agentes de setores que não gerencia'}, status=403)
                
                agent.delete()
                return JsonResponse({'success': True})
            
            return JsonResponse({'success': False, 'error': 'Ação inválida'})
            
        except Exception as e:
            return JsonResponse({'success': False, 'error': str(e)}, status=400)
    
    return JsonResponse({'success': False, 'error': 'Método não permitido'}, status=405)


@login_required
def get_available_users_api(request):
    """API para listar usuários que podem se tornar agentes - filtrado por setores do supervisor"""
    # Permitir SUPERVISOR ou hierarquia maior
    if request.user.hierarchy not in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] and not request.user.is_superuser:
        return JsonResponse({"success": False, "error": "Acesso negado"}, status=403)
    
    # Obter setores do usuário
    from users.models import Sector
    if request.user.is_superuser:
        user_sectors = Sector.objects.all()
    else:
        user_sectors = list(request.user.sectors.all())
        if request.user.sector:
            user_sectors.append(request.user.sector)
    
    # Filtrar por setor específico se fornecido
    sector_id = request.GET.get('sector_id')
    if sector_id:
        try:
            sector = Sector.objects.get(id=sector_id)
            # Verificar se o usuário tem permissão para este setor
            if not request.user.is_superuser and sector not in user_sectors:
                return JsonResponse({"success": False, "error": "Você não pode acessar este setor"}, status=403)
            
            # Buscar usuários deste setor específico
            available_users = User.objects.filter(
                Q(is_active=True) & (Q(sectors=sector) | Q(sector=sector))
            ).distinct().select_related("sector").order_by("first_name")
        except Sector.DoesNotExist:
            return JsonResponse({"success": False, "error": "Setor não encontrado"}, status=404)
    else:
        # Sem setor específico - mostrar todos dos setores do supervisor
        if request.user.is_superuser:
            available_users = User.objects.filter(
                is_active=True
            ).select_related("sector").order_by("first_name")
        else:
            available_users = User.objects.filter(
                Q(is_active=True) & (Q(sectors__in=user_sectors) | Q(sector__in=user_sectors))
            ).distinct().select_related("sector").order_by("first_name")
    
    users_data = [{
        "id": user.id,
        "name": user.get_full_name(),
        "email": user.email,
        "sector": user.sector.name if user.sector else "N/A",
        "sectors": [{"id": s.id, "name": s.name} for s in user.sectors.all()]
    } for user in available_users]
    
    return JsonResponse({"success": True, "users": users_data})


@login_required
@require_POST
def assign_chat_to_agent(request, chat_id):
    """Atribui um chat a um agente (Assumir Atendimento)"""
    # Verificar se é agente de suporte
    is_support_agent = hasattr(request.user, 'support_agent') and request.user.support_agent.is_active
    
    if not (is_support_agent or request.user.hierarchy in ['ADMIN', 'SUPERADMIN']):
        return JsonResponse({'success': False, 'error': 'Apenas agentes de suporte podem assumir atendimentos'}, status=403)
    
    try:
        chat = get_object_or_404(SupportChat, id=chat_id)
        
        # Validar que o chat pertence a um setor do agente (exceto SUPERADMIN)
        if request.user.hierarchy != 'SUPERADMIN':
            user_sectors = request.user.sectors.all()
            if chat.sector not in user_sectors:
                return JsonResponse({
                    'success': False, 
                    'error': 'Você só pode assumir atendimentos do seu setor'
                }, status=403)
        
        # Verificar se já está atribuído
        if chat.assigned_to and chat.assigned_to != request.user:
            return JsonResponse({
                'success': False,
                'error': f'Este chat já está sendo atendido por {chat.assigned_to.get_full_name()}'
            }, status=400)
        
        # Atribuir chat ao agente
        chat.assigned_to = request.user
        
        # Atualizar status se ainda estiver ABERTO
        if chat.status == 'ABERTO':
            chat.status = 'EM_ANDAMENTO'
        
        # Registrar início do atendimento se ainda não tiver
        if not chat.started_at:
            chat.started_at = timezone.now()
        
        chat.save()
        
        # Criar mensagem automática
        SupportChatMessage.objects.create(
            chat=chat,
            user=request.user,
            message=f'Atendimento assumido por {request.user.get_full_name()}',
            is_internal=True
        )
        
        return JsonResponse({
            'success': True,
            'message': 'Atendimento assumido com sucesso',
            'assigned_to': request.user.get_full_name(),
            'status': chat.get_status_display()
        })
        
    except Exception as e:
        import traceback
        logger.exception(f"Erro ao assumir atendimento")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_POST
def pull_to_impulso(request, chat_id):
    """"Puxar para impulso e assumir": assume o chamado (mesmas regras do Assumir) e cria a meta no Impulso
    de quem clicou. Fechar o chamado conclui a meta (impulso/chamados_suporte.py)."""
    from impulso import chamados_suporte

    if not chamados_suporte.pode_puxar(request.user):
        return JsonResponse({'success': False, 'error': 'Você não tem acesso ao Impulso.'}, status=403)
    is_support_agent = hasattr(request.user, 'support_agent') and request.user.support_agent.is_active
    if not (is_support_agent or request.user.hierarchy in ['ADMIN', 'SUPERADMIN']):
        return JsonResponse({'success': False, 'error': 'Apenas agentes de suporte podem assumir atendimentos'}, status=403)
    chat = get_object_or_404(SupportChat, id=chat_id)
    if chat.status == 'FECHADO':
        return JsonResponse({'success': False, 'error': 'Este chamado já está fechado.'}, status=400)
    if request.user.hierarchy != 'SUPERADMIN' and chat.sector not in request.user.sectors.all():
        return JsonResponse({'success': False, 'error': 'Você só pode assumir atendimentos do seu setor'}, status=403)
    if chat.assigned_to and chat.assigned_to != request.user:
        return JsonResponse({'success': False,
                             'error': f'Este chat já está sendo atendido por {chat.assigned_to.get_full_name()}'}, status=400)

    with transaction.atomic():
        assumiu = chat.assigned_to_id is None
        chat.assigned_to = request.user
        if chat.status in ('ABERTO', 'AGUARDANDO'):
            chat.status = 'EM_ANDAMENTO'
        if not chat.started_at:
            chat.started_at = timezone.now()
        chat.save()
        meta, criada = chamados_suporte.puxar(chat, request.user)
        if assumiu or criada:
            SupportChatMessage.objects.create(
                chat=chat, user=request.user, is_internal=True,
                message=(f'Atendimento assumido por {request.user.get_full_name()}' if assumiu else 'Chamado')
                        + (' e puxado para o Impulso.' if criada else '.'))
    return JsonResponse({'success': True, 'meta_id': meta.id, 'criada': criada,
                         'redirect': '/impulso/metas/'})


@login_required
@require_POST
def resolve_support_chat(request, chat_id):
    """Finaliza e fecha um chat de suporte"""
    try:
        chat = get_object_or_404(SupportChat, id=chat_id)
        
        # Apenas o atendente responsável pode finalizar
        if chat.assigned_to != request.user and request.user.hierarchy != 'SUPERADMIN':
            return JsonResponse({
                'success': False,
                'error': 'Apenas o atendente responsável pode finalizar o atendimento'
            }, status=403)
        
        chat.status = 'FECHADO'
        chat.closed_at = timezone.now()
        chat.save()
        
        # Criar mensagem automática
        SupportChatMessage.objects.create(
            chat=chat,
            user=request.user,
            message='Atendimento finalizado.',
            is_internal=True
        )
        
        return JsonResponse({
            'success': True,
            'message': 'Atendimento finalizado com sucesso',
            'status': chat.get_status_display()
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_POST
def close_support_chat(request, chat_id):
    """Fecha um chat de suporte definitivamente"""
    try:
        chat = get_object_or_404(SupportChat, id=chat_id)
        
        # Apenas o atendente responsável ou admin pode fechar
        if chat.assigned_to != request.user and request.user.hierarchy != 'SUPERADMIN':
            return JsonResponse({
                'success': False,
                'error': 'Apenas o atendente responsável pode fechar o ticket'
            }, status=403)
        
        chat.close_chat()  # Usa o método do model que define status e closed_at
        chat.save()  # 18/11/2026: close_chat() só muda o objeto — sem isto o "Fechar ticket" não gravava nada
        
        # Criar mensagem automática
        SupportChatMessage.objects.create(
            chat=chat,
            user=request.user,
            message='Ticket fechado.',
            is_internal=True
        )
        
        return JsonResponse({
            'success': True,
            'message': 'Chat fechado com sucesso',
            'status': chat.get_status_display()
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_POST
def delete_support_chat(request, chat_id):
    """Exclui um chat de suporte (apenas para SUPERVISOR ou superior)"""
    try:
        chat = get_object_or_404(SupportChat, id=chat_id)
        
        # Verificar permissão: SUPERVISOR ou superior pode excluir
        is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
        
        if not is_supervisor_or_higher:
            return JsonResponse({
                'success': False,
                'error': 'Apenas SUPERVISOR ou superior pode excluir chats de suporte'
            }, status=403)
        
        # Salvar informações para log
        chat_title = chat.title
        chat_user = chat.user.get_full_name()
        
        # Deletar o chat (isso também deletará mensagens, arquivos, etc via CASCADE)
        chat.delete()
        
        return JsonResponse({
            'success': True,
            'message': f'Chat "{chat_title}" de {chat_user} foi excluído com sucesso'
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_POST
def transfer_support_chat(request, chat_id):
    """Transfere um chat de suporte para outro agente"""
    try:
        import json
        data = json.loads(request.body)
        new_agent_id = data.get('agent_id')
        
        if not new_agent_id:
            return JsonResponse({'success': False, 'error': 'ID do agente é obrigatório'}, status=400)
        
        chat = get_object_or_404(SupportChat, id=chat_id)
        
        # Verificar permissão: agente atual ou supervisor+
        is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
        is_assigned_agent = chat.assigned_to == request.user
        
        if not (is_supervisor_or_higher or is_assigned_agent):
            return JsonResponse({
                'success': False,
                'error': 'Sem permissão para transferir este chat'
            }, status=403)
        
        # Buscar novo agente
        from django.contrib.auth import get_user_model
        User = get_user_model()
        new_agent = get_object_or_404(User, id=new_agent_id)
        
        # Verificar se é agente de suporte
        if not hasattr(new_agent, 'support_agent') or not new_agent.support_agent.is_active:
            return JsonResponse({
                'success': False,
                'error': 'Usuário não é um agente de suporte ativo'
            }, status=400)
        
        old_agent_name = chat.assigned_to.get_full_name() if chat.assigned_to else 'Nenhum'
        chat.assigned_to = new_agent
        chat.save()
        
        # Criar mensagem de transferência
        SupportChatMessage.objects.create(
            chat=chat,
            user=request.user,
            message=f'Ticket transferido de {old_agent_name} para {new_agent.get_full_name()}.',
            is_internal=True
        )
        
        return JsonResponse({
            'success': True,
            'message': f'Chat transferido para {new_agent.get_full_name()}',
            'assigned_to': {
                'id': new_agent.id,
                'get_full_name': new_agent.get_full_name()
            }
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
@require_POST
def change_chat_category(request, chat_id):
    """Altera a categoria de um chat de suporte"""
    try:
        import json
        data = json.loads(request.body)
        category_id = data.get('category_id')
        
        if not category_id:
            return JsonResponse({'success': False, 'error': 'ID da categoria é obrigatório'}, status=400)
        
        chat = get_object_or_404(SupportChat, id=chat_id)
        
        # Verificar permissão: agente atual ou supervisor+
        is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
        is_assigned_agent = chat.assigned_to == request.user
        is_support_agent = hasattr(request.user, 'support_agent') and request.user.support_agent.is_active
        
        if not (is_supervisor_or_higher or is_assigned_agent or is_support_agent):
            return JsonResponse({
                'success': False,
                'error': 'Sem permissão para alterar categoria deste chat'
            }, status=403)
        
        # Buscar nova categoria
        new_category = get_object_or_404(SupportCategory, id=category_id)
        
        old_category_name = chat.category.name if chat.category else 'Nenhuma'
        old_title = (chat.title or '').strip()

        # Mantém o prefixo do título e substitui apenas o trecho após "-" pela nova categoria.
        if old_title:
            if '-' in old_title:
                title_prefix = old_title.split('-', 1)[0].strip()
                new_title = f'{title_prefix} - {new_category.name}' if title_prefix else new_category.name
            else:
                new_title = f'{old_title} - {new_category.name}'
        else:
            new_title = new_category.name

        chat.category = new_category
        chat.sector = new_category.sector
        chat.title = new_title
        chat.save(update_fields=['category', 'sector', 'title'])
        
        # Criar mensagem de alteração
        SupportChatMessage.objects.create(
            chat=chat,
            user=request.user,
            message=f'Categoria alterada de "{old_category_name}" para "{new_category.name}".',
            is_internal=True
        )
        
        return JsonResponse({
            'success': True,
            'message': f'Categoria alterada para {new_category.name}',
            'title': chat.title,
            'category': {
                'id': new_category.id,
                'name': new_category.name
            },
            'sector': {
                'id': new_category.sector.id,
                'name': new_category.sector.name
            }
        })
        
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
def support_metrics_api(request):
    """
    Retorna métricas e estatísticas do suporte (JSON API)
    """
    # Verificar permissão: SUPERVISOR ou maior, ou agente de suporte
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    is_support_agent = SupportAgent.objects.filter(user=request.user, is_active=True).exists()
    
    if not (is_supervisor_or_higher or is_support_agent):
        return JsonResponse({'success': False, 'error': 'Sem permissão para acessar métricas'}, status=403)
    
    try:
        start_date = request.GET.get('start_date')
        end_date = request.GET.get('end_date')
        sector_id = request.GET.get('sector_id')
        agent_id = request.GET.get('agent_id')
        
        if not start_date or not end_date:
            return JsonResponse({'success': False, 'error': 'Datas obrigatórias'}, status=400)
        
        # Converter strings para datetime
        from datetime import datetime, timedelta
        start = datetime.strptime(start_date, '%Y-%m-%d')
        end = datetime.strptime(end_date, '%Y-%m-%d')
        end = end + timedelta(days=1)  # Incluir o dia final completo

        # Filtrar por setores do usuário e permitir filtros extras para SUPERADMIN
        is_superadmin = request.user.is_superuser or request.user.hierarchy == 'SUPERADMIN'
        from users.models import Sector as SectorModel

        user_sector_ids = set(request.user.sectors.values_list('id', flat=True))
        if request.user.sector_id:
            user_sector_ids.add(request.user.sector_id)

        user_sectors = SectorModel.objects.filter(id__in=user_sector_ids)

        if is_superadmin:
            base_filter = Q()
            if sector_id and sector_id != 'all':
                base_filter &= Q(sector_id=sector_id)
            if agent_id and agent_id != 'all':
                base_filter &= Q(assigned_to_id=agent_id)
        else:
            base_filter = Q(sector__in=user_sectors)
        
        # Tickets no período
        tickets = SupportChat.objects.filter(
            base_filter,
            created_at__gte=start,
            created_at__lt=end
        )
        
        total_tickets = tickets.count()
        closed_tickets = tickets.filter(status='FECHADO').count()
        
        # Helpers de tempo
        def format_seconds_to_human(total_seconds):
            if not total_seconds or total_seconds <= 0:
                return '0min'

            total_minutes = int(round(total_seconds / 60))
            hours = total_minutes // 60
            minutes = total_minutes % 60

            if hours > 0 and minutes > 0:
                return f'{hours}h {minutes}min'
            if hours > 0:
                return f'{hours}h'
            return f'{minutes}min'

        # Tempo médio de espera (abertura -> início do atendimento)
        # Usa started_at quando existir e fallback para mensagem interna de assunção.
        wait_candidates = tickets.filter(
            Q(started_at__isnull=False) | Q(assigned_to__isnull=False)
        ).prefetch_related('messages')

        total_wait_seconds = 0
        wait_count = 0
        for ticket in wait_candidates:
            start_time = ticket.started_at

            if not start_time:
                first_assignment_message = next(
                    (
                        msg for msg in ticket.messages.all()
                        if msg.is_internal and 'atendimento assumido' in (msg.message or '').lower()
                    ),
                    None
                )
                if first_assignment_message:
                    start_time = first_assignment_message.created_at

            if start_time and start_time > ticket.created_at:
                total_wait_seconds += (start_time - ticket.created_at).total_seconds()
                wait_count += 1

        avg_wait_time = format_seconds_to_human((total_wait_seconds / wait_count) if wait_count > 0 else 0)

        # Tempo médio de primeira resposta (abertura -> primeira resposta do agente)
        response_candidates = tickets.filter(agent_first_response_at__isnull=False)
        total_response_seconds = 0
        response_count = 0
        for ticket in response_candidates:
            if ticket.agent_first_response_at and ticket.agent_first_response_at > ticket.created_at:
                total_response_seconds += (ticket.agent_first_response_at - ticket.created_at).total_seconds()
                response_count += 1

        avg_first_response_time = format_seconds_to_human((total_response_seconds / response_count) if response_count > 0 else 0)

        # Tempo médio de atendimento (início do atendimento -> fechamento)
        handling_candidates = tickets.filter(
            status='FECHADO',
            closed_at__isnull=False,
            started_at__isnull=False
        )
        total_handling_seconds = 0
        handling_count = 0
        for ticket in handling_candidates:
            if ticket.closed_at > ticket.started_at:
                total_handling_seconds += (ticket.closed_at - ticket.started_at).total_seconds()
                handling_count += 1

        avg_handling_time = format_seconds_to_human((total_handling_seconds / handling_count) if handling_count > 0 else 0)
        
        # Taxa de satisfação (baseado em avaliações)
        from django.db.models import Avg
        rated_tickets = tickets.filter(rating__isnull=False)
        if rated_tickets.exists():
            avg_rating = rated_tickets.aggregate(Avg('rating__rating'))['rating__rating__avg']
            satisfaction_rate = f"{int((avg_rating / 5) * 100)}%"
        else:
            satisfaction_rate = "N/A"
        
        # Métricas por agente
        agents_stats = []
        agents = SupportAgent.objects.filter(
            is_active=True,
            user_id__in=tickets.values_list('assigned_to_id', flat=True)
        ).select_related('user').distinct()
        
        for agent in agents:
            agent_tickets = tickets.filter(assigned_to=agent.user)
            total = agent_tickets.count()
            closed = agent_tickets.filter(status='FECHADO').count()
            rate = int((closed / total * 100)) if total > 0 else 0
            
            if total > 0:  # Só incluir agentes com tickets
                agents_stats.append({
                    'name': agent.user.get_full_name(),
                    'total': total,
                    'closed': closed,
                    'rate': rate
                })
        
        # Ordenar por total de tickets
        agents_stats.sort(key=lambda x: x['total'], reverse=True)
        
        # Métricas por categoria
        categories_stats = []
        categories = SupportCategory.objects.filter(
            id__in=tickets.exclude(category__isnull=True).values_list('category_id', flat=True)
        ).select_related('sector').distinct()
        
        for category in categories:
            cat_tickets = tickets.filter(category=category)
            total = cat_tickets.count()
            
            if total > 0:  # Só incluir categorias com tickets
                categories_stats.append({
                    'name': category.name,
                    'sector_name': category.sector.name if category.sector else 'N/A',
                    'total': total,
                    'open': cat_tickets.filter(status__in=['AGUARDANDO', 'ABERTO']).count(),
                    'in_progress': cat_tickets.filter(status='EM_ANDAMENTO').count(),
                    'closed': cat_tickets.filter(status='FECHADO').count()
                })
        
        # Ordenar por total
        categories_stats.sort(key=lambda x: x['total'], reverse=True)
        
        # Métricas por setor (abertura por setor)
        from users.models import Sector as SectorModel
        sectors_stats = []
        if is_superadmin:
            all_sectors = SectorModel.objects.all()
        else:
            all_sectors = user_sectors
        
        for sector in all_sectors:
            sector_tickets = tickets.filter(sector=sector)
            total = sector_tickets.count()
            if total > 0:
                sectors_stats.append({
                    'name': sector.name,
                    'total': total,
                    'open': sector_tickets.filter(status__in=['AGUARDANDO', 'ABERTO']).count(),
                    'in_progress': sector_tickets.filter(status='EM_ANDAMENTO').count(),
                    'closed': sector_tickets.filter(status='FECHADO').count()
                })
        
        sectors_stats.sort(key=lambda x: x['total'], reverse=True)
        
        # Métricas por setor do usuário que abriu o chamado
        from django.db.models import Count
        user_sector_stats = []
        # Agrupar tickets pelo setor principal do usuário que abriu
        user_sector_counts = tickets.values(
            'user__sector__id', 'user__sector__name'
        ).annotate(
            total=Count('id')
        ).filter(user__sector__isnull=False).order_by('-total')
        
        for item in user_sector_counts:
            sector_id = item['user__sector__id']
            sector_name = item['user__sector__name']
            sector_tickets_qs = tickets.filter(user__sector_id=sector_id)
            user_sector_stats.append({
                'name': sector_name,
                'total': item['total'],
                'open': sector_tickets_qs.filter(status__in=['AGUARDANDO', 'ABERTO']).count(),
                'in_progress': sector_tickets_qs.filter(status='EM_ANDAMENTO').count(),
                'closed': sector_tickets_qs.filter(status='FECHADO').count()
            })
        
        # Média de chamados por dia
        if start and end:
            total_days = (end - start).days
            if total_days <= 0:
                total_days = 1
            avg_per_day = round(total_tickets / total_days, 1)
        else:
            avg_per_day = 0
        
        return JsonResponse({
            'success': True,
            'metrics': {
                'total_tickets': total_tickets,
                'closed_tickets': closed_tickets,
                'avg_first_response_time': avg_first_response_time,
                'avg_handling_time': avg_handling_time,
                'avg_wait_time': avg_wait_time,
                'avg_assignment_time': avg_wait_time,
                'avg_resolution_time': avg_handling_time,
                'satisfaction_rate': satisfaction_rate,
                'avg_per_day': avg_per_day,
                'by_agent': agents_stats,
                'by_category': categories_stats,
                'by_sector': sectors_stats,
                'by_user_sector': user_sector_stats
            }
        })
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# ============ NOVAS VIEWS PARA TEMPO REAL E MELHORIAS ============

@login_required
def poll_dashboard_updates(request):
    """Polling para atualizações em tempo real do dashboard"""
    from django.db.models import Q
    from users.models import Sector
    import logging
    
    logger = logging.getLogger(__name__)
    
    # Verificar permissões
    is_support_agent = SupportAgent.objects.filter(
        user=request.user,
        is_active=True
    ).exists()
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    
    if not (is_supervisor_or_higher or is_support_agent):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    # Obter timestamp da última verificação
    last_check = request.GET.get('last_check')
    if last_check:
        try:
            from datetime import datetime
            last_check_time = datetime.fromisoformat(last_check.replace('Z', '+00:00'))
            logger.info(f'[Polling] Last check time: {last_check_time}')
        except:
            last_check_time = None
            logger.warning('[Polling] Failed to parse last_check time')
    else:
        last_check_time = None
        logger.info('[Polling] No last_check provided')
    
    # Obter setores do usuário
    if request.user.is_superuser:
        user_sectors = Sector.objects.all()
        base_filter = Q()
        logger.info('[Polling] User is superuser - see all tickets')
    else:
        user_sectors_list = list(request.user.sectors.all())
        if request.user.sector:
            user_sectors_list.append(request.user.sector)
        user_sectors = Sector.objects.filter(id__in=[s.id for s in user_sectors_list])
        base_filter = Q(sector__in=user_sectors)
        logger.info(f'[Polling] User sectors: {[s.name for s in user_sectors]}')
    
    # Verificar se há novos tickets desde a última verificação
    has_updates = False
    new_tickets = []
    new_messages = []
    new_transfers = []
    
    if last_check_time:
        new_chats = SupportChat.objects.filter(
            base_filter,
            created_at__gt=last_check_time
        ).select_related('user', 'assigned_to', 'sector', 'category').order_by('-created_at')[:5]
        
        logger.info(f'[Polling] Found {new_chats.count()} new chats since {last_check_time}')
        
        if new_chats.exists():
            has_updates = True
            for chat in new_chats:
                logger.info(f'[Polling] New chat: {chat.id} - {chat.title} - Status: {chat.status}')
                new_tickets.append({
                    'id': chat.id,
                    'title': chat.title,
                    'protocol': getattr(chat, 'protocol', None),
                    'status': chat.status,
                    'get_status_display': chat.get_status_display(),
                    'priority': chat.priority.lower() if chat.priority else 'media',
                    'get_priority_display': chat.get_priority_display(),
                    'user': {
                        'id': chat.user.id,
                        'get_full_name': chat.user.get_full_name()
                    },
                    'sector': {
                        'id': chat.sector.id,
                        'name': chat.sector.name
                    } if chat.sector else None,
                    'category': {
                        'id': chat.category.id,
                        'name': chat.category.name
                    } if chat.category else None,
                    'assigned_to': {
                        'id': chat.assigned_to.id,
                        'get_full_name': chat.assigned_to.get_full_name()
                    } if chat.assigned_to else None,
                    'created_at': timezone.localtime(chat.created_at).isoformat()
                })

        # Detectar alterações em tickets existentes (status, agente, categoria, etc)
        changed_chats_count = SupportChat.objects.filter(
            base_filter,
            updated_at__gt=last_check_time,
            created_at__lte=last_check_time
        ).count()

        if changed_chats_count > 0:
            has_updates = True
            logger.info(f'[Polling] Found {changed_chats_count} changed chats since {last_check_time}')
        
        # Verificar novas mensagens nos tickets atribuídos ao agente atual
        assigned_chats = SupportChat.objects.filter(
            assigned_to=request.user,
            status__in=['ABERTO', 'EM_ANDAMENTO']
        )
        
        if assigned_chats.exists():
            # Buscar mensagens recentes que não são do próprio agente
            recent_messages = SupportChatMessage.objects.filter(
                chat__in=assigned_chats,
                created_at__gt=last_check_time,
                is_internal=False
            ).exclude(
                user=request.user
            ).select_related('chat', 'user').order_by('-created_at')[:10]
            
            if recent_messages.exists():
                has_updates = True
                for msg in recent_messages:
                    new_messages.append({
                        'id': msg.id,
                        'chat_id': msg.chat.id,
                        'chat_title': msg.chat.title,
                        'user_name': msg.user.get_full_name(),
                        'message': msg.message[:100] + '...' if len(msg.message) > 100 else msg.message,
                        'created_at': timezone.localtime(msg.created_at).isoformat()
                    })

        # Verificar transferências recebidas para o agente atual
        transfer_messages = SupportChatMessage.objects.filter(
            chat__assigned_to=request.user,
            created_at__gt=last_check_time,
            is_internal=True,
            message__icontains='ticket transferido'
        ).exclude(
            user=request.user
        ).select_related('chat', 'user').order_by('-created_at')[:10]

        if transfer_messages.exists():
            has_updates = True
            for msg in transfer_messages:
                new_transfers.append({
                    'id': msg.id,
                    'chat_id': msg.chat.id,
                    'chat_title': msg.chat.title,
                    'from_user_name': msg.user.get_full_name(),
                    'message': msg.message,
                    'created_at': timezone.localtime(msg.created_at).isoformat()
                })
    
    # Estatísticas atualizadas
    stats = {
        'total': SupportChat.objects.filter(base_filter).count(),
        'open': SupportChat.objects.filter(base_filter, status__in=['AGUARDANDO', 'ABERTO']).count(),
        'in_progress': SupportChat.objects.filter(base_filter, status='EM_ANDAMENTO').count(),
        'closed': SupportChat.objects.filter(base_filter, status='FECHADO').count(),
    }
    
    logger.info(f'[Polling] Stats: {stats}')
    logger.info(f'[Polling] Has updates: {has_updates}, New tickets count: {len(new_tickets)}, New messages count: {len(new_messages)}')
    
    return JsonResponse({
        'success': True,
        'has_updates': has_updates,
        'new_tickets': new_tickets,
        'new_messages': new_messages,
        'new_transfers': new_transfers,
        'stats': stats,
        'timestamp': timezone.now().isoformat()
    })


@login_required
def poll_chat_updates(request, chat_id):
    """Polling para atualizações em tempo real do chat"""
    import json
    
    chat = get_object_or_404(SupportChat, id=chat_id)
    
    # Verificar se o usuário pode acessar este chat
    is_support_agent = hasattr(request.user, 'support_agent') and request.user.support_agent.is_active
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    
    if not (chat.user == request.user or is_support_agent or is_supervisor_or_higher):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    # Obter último ID de mensagem visto (para retornar apenas novas)
    last_message_id = request.GET.get('last_message_id', 0)
    try:
        last_message_id = int(last_message_id)
    except:
        last_message_id = 0
    
    # Buscar novas mensagens
    messages = SupportChatMessage.objects.filter(
        chat=chat,
        id__gt=last_message_id
    ).select_related('user').prefetch_related('files')
    
    # Filtrar mensagens internas se não for agente de suporte ou supervisor+
    if not (is_support_agent or is_supervisor_or_higher):
        messages = messages.filter(is_internal=False)
    
    messages_data = []
    for msg in messages:
        msg_data = {
            'id': msg.id,
            'user': {
                'id': msg.user.id,
                'name': msg.user.get_full_name(),
                'avatar': msg.user.first_name[0].upper() if msg.user.first_name else 'U',
                'is_support': hasattr(msg.user, 'support_agent')
            },
            'message': msg.message,
            'is_internal': msg.is_internal,
            'created_at': timezone.localtime(msg.created_at).strftime('%d/%m/%Y %H:%M'),
            'is_own': msg.user == request.user,
            'files': []
        }
        
        # Adicionar arquivos da mensagem
        for file in msg.files.all():
            msg_data['files'].append({
                'id': file.id,
                'type': file.file_type,
                'name': file.original_name,
                'url': file.file.url,
                'size': file.file_size
            })
        
        messages_data.append(msg_data)
    
    # Calcular posição na fila
    queue_position = chat.get_queue_position() if hasattr(chat, 'get_queue_position') else None
    
    return JsonResponse({
        'success': True,
        'messages': messages_data,
        'chat_status': chat.status,
        'chat_status_display': chat.get_status_display(),
        'assigned_to': chat.assigned_to.get_full_name() if chat.assigned_to else None,
        'queue_position': queue_position,
        'protocol': getattr(chat, 'protocol', None)
    })


@login_required
def get_queue_status(request):
    """Retorna status da fila de chats por setor"""
    from users.models import Sector
    
    sector_id = request.GET.get('sector_id')
    
    if sector_id:
        sectors = Sector.objects.filter(id=sector_id)
    else:
        sectors = Sector.objects.all()
    
    queue_data = []
    for sector in sectors:
        waiting_count = SupportChat.objects.filter(
            sector=sector,
            status__in=['AGUARDANDO', 'ABERTO']
        ).count()
        
        in_progress_count = SupportChat.objects.filter(
            sector=sector,
            status='EM_ANDAMENTO'
        ).count()
        
        queue_data.append({
            'sector_id': sector.id,
            'sector_name': sector.name,
            'waiting': waiting_count,
            'in_progress': in_progress_count
        })
    
    return JsonResponse({
        'success': True,
        'queue': queue_data
    })


@login_required
def get_user_queue_position(request, chat_id):
    """Retorna a posição do usuário na fila para um chat específico"""
    chat = get_object_or_404(SupportChat, id=chat_id)
    
    # Verificar se o usuário pode acessar este chat
    if chat.user != request.user and not hasattr(request.user, 'support_agent'):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    queue_position = chat.get_queue_position() if hasattr(chat, 'get_queue_position') else None
    
    # Contar total na fila do setor
    total_in_queue = 0
    if chat.sector:
        total_in_queue = SupportChat.objects.filter(
            sector=chat.sector,
            status__in=['AGUARDANDO', 'ABERTO']
        ).count()
    
    return JsonResponse({
        'success': True,
        'position': queue_position,
        'total_in_queue': total_in_queue,
        'status': chat.status,
        'protocol': getattr(chat, 'protocol', None)
    })


@login_required
@require_POST  
def upload_chat_file_with_message(request, chat_id):
    """Upload de arquivos no chat de suporte com mensagem"""
    chat = get_object_or_404(SupportChat, id=chat_id)
    
    # Verificar permissão
    is_support_agent = hasattr(request.user, 'support_agent') and request.user.support_agent.is_active
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    
    if not (chat.user == request.user or is_support_agent or is_supervisor_or_higher):
        return JsonResponse({'success': False, 'error': 'Acesso negado'})
    
    if 'file' not in request.FILES:
        return JsonResponse({'success': False, 'error': 'Nenhum arquivo enviado'})
    
    uploaded_file = request.FILES['file']
    
    # Validar tamanho (max 25MB)
    if uploaded_file.size > 25 * 1024 * 1024:
        return JsonResponse({'success': False, 'error': 'Arquivo muito grande (máximo 25MB)'})
    
    # Determinar tipo do arquivo
    file_type = 'DOCUMENT'
    content_type = uploaded_file.content_type.lower()
    if content_type.startswith('image/'):
        file_type = 'IMAGE'
    elif content_type.startswith('video/'):
        file_type = 'VIDEO'
    elif content_type.startswith('audio/'):
        file_type = 'AUDIO'
    
    # Criar mensagem primeiro
    message_text = request.POST.get('message', '').strip()
    if not message_text:
        message_text = f'📎 {uploaded_file.name}'
    
    is_internal = request.POST.get('is_internal') == 'true' and (is_support_agent or is_supervisor_or_higher)
    
    message = SupportChatMessage.objects.create(
        chat=chat,
        user=request.user,
        message=message_text,
        is_internal=is_internal
    )
    
    # Criar arquivo
    chat_file = SupportChatFile.objects.create(
        chat=chat,
        message=message,
        file=uploaded_file,
        file_type=file_type,
        original_name=uploaded_file.name,
        file_size=uploaded_file.size
    )
    
    # Atualizar status do chat se necessário
    if chat.status in ['AGUARDANDO', 'ABERTO'] and (is_support_agent or is_supervisor_or_higher):
        chat.status = 'EM_ANDAMENTO'
        chat.assigned_to = request.user
        chat.save()
    
    return JsonResponse({
        'success': True,
        'message': {
            'id': message.id,
            'user': {
                'id': request.user.id,
                'name': request.user.get_full_name(),
                'avatar': request.user.first_name[0].upper() if request.user.first_name else 'U',
                'is_support': is_support_agent
            },
            'message': message.message,
            'is_internal': message.is_internal,
            'created_at': timezone.localtime(message.created_at).strftime('%d/%m/%Y %H:%M'),
            'is_own': True,
            'files': [{
                'id': chat_file.id,
                'type': file_type,
                'name': chat_file.original_name,
                'url': chat_file.file.url,
                'size': chat_file.file_size
            }]
        }
    })


@login_required
@require_POST
def update_chat_status(request, chat_id):
    """Atualiza o status de um chat via drag and drop"""
    # Permitir acesso para supervisores ou agentes de suporte
    is_supervisor_or_higher = request.user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO'] or request.user.is_superuser
    is_support_agent = SupportAgent.objects.filter(
        user=request.user, 
        is_active=True
    ).exists()
    
    if not (is_supervisor_or_higher or is_support_agent):
        return JsonResponse({'success': False, 'error': 'Acesso negado'}, status=403)
    
    try:
        chat = SupportChat.objects.get(id=chat_id)
    except SupportChat.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Chat não encontrado'}, status=404)
    
    # Obter novo status do request
    new_status = request.POST.get('status', '').upper()
    old_status = chat.status
    
    # Validar status
    valid_statuses = ['AGUARDANDO', 'ABERTO', 'EM_ANDAMENTO', 'FECHADO']
    if new_status not in valid_statuses:
        return JsonResponse({'success': False, 'error': 'Status inválido'}, status=400)
    
    # Atualizar status
    chat.status = new_status
    
    # Se movendo para EM_ANDAMENTO e não tem responsável, atribuir ao usuário atual
    if new_status == 'EM_ANDAMENTO' and not chat.assigned_to:
        chat.assigned_to = request.user
    
    chat.save()
    
    # Notificar o cliente sobre mudanças de status significativas
    if old_status != new_status and chat.user != request.user:
        try:
            from notifications.models import PushNotification, UserNotification
            status_labels = {
                'AGUARDANDO': 'Aguardando na Fila',
                'ABERTO': 'Aberto',
                'EM_ANDAMENTO': 'Em Andamento',
                'FECHADO': 'Fechado'
            }
            notification = PushNotification.objects.create(
                title='Status do Ticket Atualizado',
                message=f'Seu ticket "{chat.title}" agora está: {status_labels.get(new_status, new_status)}',
                notification_type='CUSTOM',
                priority='NORMAL',
                action_url=f'/projects/support/',
                action_text='Ver Ticket',
                created_by=request.user,
                is_sent=True
            )
            notification.target_users.add(chat.user)
            UserNotification.objects.create(
                notification=notification,
                user=chat.user,
                is_read=False
            )
        except Exception as e:
            pass  # Não falhar por causa de notificações
    
    # Notificar o agente atribuído se não é quem fez a mudança
    if chat.assigned_to and chat.assigned_to != request.user and old_status != new_status:
        try:
            from notifications.models import PushNotification, UserNotification
            status_labels = {
                'AGUARDANDO': 'Aguardando na Fila',
                'ABERTO': 'Aberto',
                'EM_ANDAMENTO': 'Em Andamento',
                'FECHADO': 'Fechado'
            }
            notification = PushNotification.objects.create(
                title='Status do Ticket Alterado',
                message=f'O ticket "{chat.title}" foi movido para: {status_labels.get(new_status, new_status)}',
                notification_type='CUSTOM',
                priority='HIGH',
                action_url=f'/projects/support/admin/',
                action_text='Ver Ticket',
                created_by=request.user,
                is_sent=True
            )
            notification.target_users.add(chat.assigned_to)
            UserNotification.objects.create(
                notification=notification,
                user=chat.assigned_to,
                is_read=False
            )
        except Exception as e:
            pass  # Não falhar por causa de notificações
    
    return JsonResponse({
        'success': True,
        'message': 'Status atualizado com sucesso',
        'chat': {
            'id': chat.id,
            'status': chat.status,
            'assigned_to': chat.assigned_to.get_full_name() if chat.assigned_to else None
        }
    })
