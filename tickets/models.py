from django.db import models
from django.conf import settings
from datetime import timedelta

from django.utils import timezone
from users.models import Sector, User
from core.utils import upload_ticket_attachment
import requests


class Category(models.Model):
    sector = models.ForeignKey(Sector, on_delete=models.CASCADE, verbose_name="Setor")
    name = models.CharField(max_length=100, verbose_name="Nome")
    webhook_url = models.URLField(blank=True, verbose_name="URL do Webhook")
    requires_approval = models.BooleanField(default=False, verbose_name="Requer Aprovação")
    default_description = models.TextField(blank=True, verbose_name="Descrição Padrão")
    default_solution_time_hours = models.IntegerField(default=24, verbose_name="Tempo Padrão para Solução (horas)")
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    created_at = models.DateTimeField(auto_now_add=True)
    # Formulário padronizado da abertura (13/12/2026, tickets/formularios.py): com ele ligado e campos
    # cadastrados, /tickets/create/ mostra os campos no lugar do texto livre da Descrição Padrão.
    usar_formulario = models.BooleanField(
        default=False, verbose_name="Abrir pelo formulário",
        help_text="Mostra os campos do formulário na abertura do chamado no lugar do texto livre.")
    permitir_modelo_antigo = models.BooleanField(
        default=True, verbose_name="Permitir o modelo antigo (texto livre)",
        help_text="Por enquanto, quem abre pode trocar o formulário pelo texto livre da Descrição Padrão.")
    orientacoes_formulario = models.TextField(
        blank=True, verbose_name="Orientações do formulário",
        help_text="Texto que aparece acima dos campos (regras, prazos, documentos).")
    
    class Meta:
        verbose_name = "Categoria"
        verbose_name_plural = "Categorias"
        ordering = ['sector__name', 'name']
        unique_together = ['sector', 'name']
    
    def __str__(self):
        return f"{self.sector.name} - {self.name}"


class TicketTag(models.Model):
    """Etiqueta para agrupar chamados — "nota fiscal", "DANFE", "reembolso".

    A categoria responde "de que tipo é este chamado?" e é escolhida uma só;
    a etiqueta responde "o que este chamado tem dentro?" e pode ser várias. É
    o que permite achar depois todos os chamados com nota fiscal, sem depender
    de alguém ter escrito a palavra no título.
    """

    nome = models.CharField(max_length=40, unique=True, verbose_name='Etiqueta')
    cor = models.CharField(
        max_length=7, default='#6366F1', verbose_name='Cor',
        help_text='Em hexadecimal (#RRGGBB). A etiqueta aparece com esta cor na lista.')
    descricao = models.CharField(max_length=160, blank=True, verbose_name='Para que serve')
    ativa = models.BooleanField(default=True, verbose_name='Disponível para uso')
    criada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='tags_criadas', verbose_name='Criada por')
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Etiqueta de chamado'
        verbose_name_plural = 'Etiquetas de chamado'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Ticket(models.Model):
    PRIORITY_CHOICES = [
        ('BAIXA', 'Baixa'),
        ('MEDIA', 'Média'),
        ('ALTA', 'Alta'),
        ('CRITICA', 'Crítica'),
    ]
    
    STATUS_CHOICES = [
        ('ABERTO', 'Aberto'),
        ('EM_ANDAMENTO', 'Em Andamento'),
        ('RESOLVIDO', 'Resolvido'),
        ('AGUARDANDO_APROVACAO', 'Aguardando Aprovação do Usuário'),
        ('FECHADO', 'Fechado'),
        ('ENCERRADO_SEM_SOLUCAO', 'Encerrado sem solução'),
        ('REABERTO', 'Reaberto'),
        ('REJEITADO', 'Rejeitado'),
    ]

    # Motivos de encerramento sem solução. O chamado sai da fila sem ser
    # contado como resolvido: a loja pediu pintura, o orçamento veio caro e a
    # obra não vai acontecer agora — o chamado não pode ficar boiando nem
    # entrar na conta de "resolvidos".
    MOTIVO_ENCERRAMENTO_CHOICES = [
        ('CUSTO', 'Custo inviável / orçamento reprovado'),
        ('SEM_NECESSIDADE', 'Sem necessidade no momento'),
        ('ADIADO', 'Adiado para outro período'),
        ('DUPLICADO', 'Chamado duplicado'),
        ('FORA_ESCOPO', 'Fora do escopo da equipe'),
        ('SEM_RETORNO', 'Sem retorno do solicitante'),
        ('RESOLVIDO_FORA', 'Resolvido por fora do chamado'),
        ('OUTRO', 'Outro motivo'),
    ]
    
    id = models.AutoField(primary_key=True)
    title = models.CharField(max_length=200, verbose_name="Título")
    description = models.TextField(verbose_name="Descrição")
    sector = models.ForeignKey(Sector, on_delete=models.CASCADE, verbose_name="Setor")
    category = models.ForeignKey(Category, on_delete=models.CASCADE, null=True, blank=True, verbose_name="Categoria")
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default='ABERTO', verbose_name="Status")
    motivo_encerramento = models.CharField(
        max_length=20, blank=True, choices=MOTIVO_ENCERRAMENTO_CHOICES,
        verbose_name="Motivo do encerramento sem solução")
    detalhe_encerramento = models.TextField(
        blank=True, verbose_name="Detalhe do encerramento",
        help_text="Explicação do porquê o chamado foi encerrado sem ser resolvido.")
    encerrado_sem_solucao_em = models.DateTimeField(
        null=True, blank=True, verbose_name="Encerrado sem solução em")
    encerrado_sem_solucao_por = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='tickets_encerrados_sem_solucao',
        verbose_name="Encerrado sem solução por")
    priority = models.CharField(max_length=15, choices=PRIORITY_CHOICES, default='MEDIA', verbose_name="Prioridade")
    # Várias por chamado, ao contrário da categoria: um chamado pode ter nota
    # fiscal **e** DANFE, e é isso que permite agrupá-los depois.
    tags = models.ManyToManyField(
        TicketTag, blank=True, related_name='tickets', verbose_name='Etiquetas')
    solution = models.TextField(blank=True, verbose_name="Solução")
    solution_time_hours = models.IntegerField(default=24, verbose_name="Tempo para Solução (horas)")
    due_date = models.DateTimeField(null=True, blank=True, verbose_name="Data Limite")
    
    # Usuários
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='created_tickets',
        verbose_name="Criado por"
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='assigned_tickets',
        verbose_name="Responsável"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='approved_tickets',
        verbose_name="Aprovado por"
    )
    
    # Datas
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Data de Abertura")
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True, verbose_name="Data de Resolução")
    closed_at = models.DateTimeField(null=True, blank=True, verbose_name="Data de Fechamento")
    
    # Controle de aprovação
    requires_approval = models.BooleanField(default=False, verbose_name="Requer Aprovação")
    approval_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='pending_approvals',
        verbose_name="Usuário para Aprovação"
    )
    
    # Denúncia anônima
    is_anonymous = models.BooleanField(default=False, verbose_name="Denúncia Anônima")
    
    # Campos opcionais adicionais
    store_location = models.CharField(max_length=200, blank=True, null=True, verbose_name="Loja/Local")
    responsible_person = models.CharField(max_length=200, blank=True, null=True, verbose_name="Responsável")
    phone = models.CharField(max_length=20, blank=True, null=True, verbose_name="Telefone")
    
    class Meta:
        verbose_name = "Chamado"
        verbose_name_plural = "Chamados"
        ordering = ['-created_at']
    
    def __str__(self):
        return f"#{self.id} - {self.title}"
    
    def save(self, *args, **kwargs):
        # Se é um novo ticket e a categoria tem webhook, dispara o webhook
        is_new = self.pk is None
        old_status = None
        
        if not is_new:
            old_instance = Ticket.objects.get(pk=self.pk)
            old_status = old_instance.status
        
        # Se é um novo ticket, usar o tempo padrão da categoria
        if is_new:
            if hasattr(self, 'category') and self.category and self.category.default_solution_time_hours:
                self.solution_time_hours = self.category.default_solution_time_hours
            
            # Calcular data limite baseada no tempo para solução
            if self.solution_time_hours:
                from datetime import timedelta
                self.due_date = timezone.now() + timedelta(hours=self.solution_time_hours)
        
        super().save(*args, **kwargs)
        
        # Disparar webhooks
        if is_new:
            self.trigger_webhooks('TICKET_CREATED')
            if self.category and self.category.webhook_url:
                self.trigger_webhook()
            
            # Notificação via signals (notifications/signals.py)
            # Não chamar mais diretamente aqui para evitar duplicação
            
            # Verificar se é ordem de compra e iniciar fluxo de aprovação
            if self.category and self.category.name.lower() == 'ordem de compra':
                self._start_purchase_approval_flow()
        elif old_status != self.status:
            if self.status == 'RESOLVIDO':
                self.trigger_webhooks('TICKET_RESOLVED')
            elif self.status == 'FECHADO':
                self.trigger_webhooks('TICKET_CLOSED')
            else:
                self.trigger_webhooks('TICKET_UPDATED')
            # Notificação de mudança de status via signals (notifications/signals.py)
    
    def trigger_webhooks(self, event_type, user=None):
        """Dispara todos os webhooks configurados para o evento"""
        webhooks = Webhook.objects.filter(event=event_type, is_active=True)
        for webhook in webhooks:
            webhook.trigger(self, user)
    
    @property
    def is_overdue(self):
        """Verifica se o chamado está em atraso"""
        if self.due_date and self.status not in ['FECHADO', 'RESOLVIDO']:
            from django.utils import timezone
            return timezone.now() > self.due_date
        return False
    
    @property
    def time_remaining(self):
        """Retorna o tempo restante até o vencimento"""
        if self.due_date and self.status not in ['FECHADO', 'RESOLVIDO']:
            from django.utils import timezone
            remaining = self.due_date - timezone.now()
            if remaining.total_seconds() > 0:
                return remaining
        return None
    
    def trigger_webhook(self):
        """Dispara webhook quando o ticket é criado"""
        try:
            # Buscar usuários do setor onde o chamado foi aberto
            from users.models import User
            sector_users = []
            if self.sector:
                sector_users_qs = User.objects.filter(sector=self.sector).values(
                    'id', 'first_name', 'last_name', 'email', 'phone', 'hierarchy'
                )
                sector_users = [
                    {
                        'id': user['id'],
                        'name': f"{user['first_name']} {user['last_name']}".strip(),
                        'email': user['email'],
                        'phone': user['phone'] or '',
                        'hierarchy': user['hierarchy']
                    }
                    for user in sector_users_qs
                ]
            
            # Buscar grupos do usuário que criou o ticket
            user_groups = []
            if hasattr(self.created_by, 'communication_groups'):
                user_groups_qs = self.created_by.communication_groups.values('id', 'name', 'description')
                user_groups = [
                    {
                        'id': group['id'],
                        'name': group['name'],
                        'description': group['description'] or ''
                    }
                    for group in user_groups_qs
                ]
            
            payload = {
                'event': 'ticket_created',
                'ticket': {
                    'id': self.id,
                    'title': self.title,
                    'description': self.description,
                    'sector': self.sector.name if self.sector else '',
                    'category': self.category.name if self.category else 'Sem categoria',
                    'created_by': {
                        'id': self.created_by.id,
                        'name': self.created_by.get_full_name(),
                        'email': self.created_by.email,
                        'phone': getattr(self.created_by, 'phone', '') or '',
                        'hierarchy': self.created_by.hierarchy,
                        'groups': user_groups
                    },
                    'created_at': self.created_at.isoformat(),
                    'status': self.status
                },
                'sector_users': sector_users,
                'timestamp': timezone.now().isoformat()
            }
            if self.category and self.category.webhook_url:
                requests.post(self.category.webhook_url, json=payload, timeout=10)
        except Exception as e:
            # Log do erro (implementar logging posteriormente)
            pass
    
    def can_assume(self, user):
        """Verifica se o usuário pode assumir o chamado"""
        # Não pode assumir se já é o criador
        if self.created_by == user:
            return False
        
        # Não pode assumir se já é o responsável
        if self.assigned_to == user:
            return False
        
        # Só pode assumir se o status permitir
        if self.status in ['FECHADO']:
            return False
        
        # Verifica permissões do usuário
        if user.can_view_all_tickets():
            return True

        # O PADRÃO restrito só assume o que já enxerga (auxiliar, cópia ou setor
        # de atendimento). Sem isto, bastava assumir um chamado da loja para ele
        # voltar a aparecer — virando o responsável.
        from .permissions import chamados_restritos, pode_ver_chamado
        if chamados_restritos(user):
            return pode_ver_chamado(user, self)

        if user.can_view_sector_tickets():
            return True

        return False
    
    def assume_ticket(self, user, comment=None):
        """Permite que um usuário assuma o chamado"""
        if not self.can_assume(user):
            return False
        
        # Atualiza o responsável
        old_assigned = self.assigned_to
        self.assigned_to = user
        
        # Se não estava em andamento, muda o status
        if self.status == 'ABERTO':
            self.status = 'EM_ANDAMENTO'
        
        self.save()
        
        # Registra no histórico
        comment_text = comment or f"Chamado assumido por {user.full_name}"
        TicketComment.objects.create(
            ticket=self,
            user=user,
            comment=comment_text,
            comment_type='ASSUMPTION'
        )
        
        # Log da mudança
        TicketLog.objects.create(
            ticket=self,
            user=user,
            old_status='ABERTO' if self.status == 'EM_ANDAMENTO' else self.status,
            new_status=self.status,
            observation=f"Chamado assumido. Responsável anterior: {old_assigned.full_name if old_assigned else 'Nenhum'}"
        )
        
        return True
    
    def assign_additional_user(self, user, assigned_by, comment=None):
        """Atribui um usuário adicional para auxiliar no chamado"""
        assignment, created = TicketAssignment.objects.get_or_create(
            ticket=self,
            user=user,
            defaults={'assigned_by': assigned_by}
        )
        
        if created:
            # Registra no histórico
            comment_text = comment or f"{user.full_name} foi atribuído para auxiliar no chamado"
            TicketComment.objects.create(
                ticket=self,
                user=assigned_by,
                comment=comment_text,
                comment_type='ASSIGNMENT',
                assigned_to=user
            )
        
        return assignment
    
    def mark_as_viewed(self, user):
        """Marca o chamado como visualizado pelo usuário"""
        view, created = TicketView.objects.get_or_create(
            ticket=self,
            user=user
        )
        return view
    
    def get_all_assigned_users(self):
        """Retorna todos os usuários atribuídos ao chamado (principal + auxiliares)"""
        users = []
        if self.assigned_to:
            users.append(self.assigned_to)
        
        additional_users = self.additional_assignments.filter(is_active=True).select_related('user')
        users.extend([assignment.user for assignment in additional_users])
        
        return users
    
    def _start_purchase_approval_flow(self):
        """Inicia o fluxo de aprovação para ordem de compra"""
        # Extrair valor do título ou descrição (assumindo formato "Valor: R$ XXX")
        import re
        
        # Tentar extrair valor do título ou descrição
        text_to_search = f"{self.title} {self.description}"
        value_match = re.search(r'R?\$?\s*(\d+(?:[.,]\d{2})?)', text_to_search)
        
        if not value_match:
            # Se não encontrar valor, assumir valor padrão para teste
            amount = 50.00
        else:
            amount_str = value_match.group(1).replace(',', '.')
            amount = float(amount_str)
        
        # Buscar primeiro aprovador ativo
        first_approver = PurchaseOrderApprover.objects.filter(
            approval_order=1,
            is_active=True
        ).first()
        
        if first_approver and amount <= first_approver.max_amount:
            # Criar primeira aprovação
            approval = PurchaseOrderApproval.objects.create(
                ticket=self,
                approver=first_approver.user,
                amount=amount,
                approval_step=1
            )
            
            # Disparar webhook de solicitação
            approval._trigger_approval_request_webhook()
        else:
            # Se valor exceder o máximo do primeiro aprovador, criar comentário
            TicketComment.objects.create(
                ticket=self,
                user=self.created_by,
                comment=f"Ordem de compra criada com valor R$ {amount:.2f}. Aguardando aprovação.",
                comment_type='COMMENT'
            )
    
    def _send_push_notification_new_ticket(self):
        """Envia notificação push quando um novo ticket é criado"""
        try:
            # Importar aqui para evitar import circular
            from notifications.push_utils import send_push_notification_to_users
            from users.models import User
            
            # Notificar usuários do setor e administradores
            target_users = []
            
            # Usuários do setor que podem ver tickets
            if self.sector:
                sector_users = User.objects.filter(
                    sector=self.sector,
                    is_active=True,
                    hierarchy__in=['ADMIN', 'SUPERVISOR', 'MANAGER']
                )
                target_users.extend(sector_users)
            
            # Administradores gerais
            admin_users = User.objects.filter(
                is_active=True,
                hierarchy='SUPERADMIN'
            ).exclude(id=self.created_by.id)  # Não notificar quem criou
            target_users.extend(admin_users)
            
            if target_users:
                title = f"Novo Chamado #{self.id}"
                message = f"{self.title} - Setor: {self.sector.name if self.sector else 'N/A'}"
                
                send_push_notification_to_users(
                    users=list(set(target_users)),  # Remove duplicatas
                    title=title,
                    message=message,
                    action_url=f"/tickets/{self.id}/",
                    icon='/static/images/logo.png',
                    badge='/static/images/logo.png'
                )
        except Exception as e:
            # Log do erro sem interromper o fluxo
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Erro ao enviar push notification para novo ticket {self.id}: {e}")
    
    def _send_push_notification_status_change(self, status_name):
        """Envia notificação push quando o status do ticket muda"""
        try:
            # Importar aqui para evitar import circular
            from notifications.push_utils import send_push_notification_to_user
            
            # Notificar o criador do ticket
            if self.created_by and self.created_by.is_active:
                title = f"Chamado #{self.id} {status_name}"
                message = f"Seu chamado '{self.title}' foi {status_name}."
                
                send_push_notification_to_user(
                    user=self.created_by,
                    title=title,
                    message=message,
                    action_url=f"/tickets/{self.id}/",
                    icon='/static/images/logo.png'
                )
                
            # Se há um responsável atribuído, também notificar
            if self.assigned_to and self.assigned_to != self.created_by and self.assigned_to.is_active:
                title = f"Chamado #{self.id} {status_name}"
                message = f"Chamado '{self.title}' que você é responsável foi {status_name}."
                
                send_push_notification_to_user(
                    user=self.assigned_to,
                    title=title,
                    message=message,
                    action_url=f"/tickets/{self.id}/",
                    icon='/static/images/logo.png'
                )
        except Exception as e:
            # Log do erro sem interromper o fluxo
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Erro ao enviar push notification para status change do ticket {self.id}: {e}")


class TicketLog(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='logs', verbose_name="Chamado")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Usuário")
    old_status = models.CharField(max_length=25, blank=True, verbose_name="Status Anterior")
    new_status = models.CharField(max_length=25, verbose_name="Novo Status")
    observation = models.TextField(blank=True, verbose_name="Observação")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Data")
    
    class Meta:
        verbose_name = "Log do Chamado"
        verbose_name_plural = "Logs dos Chamados"
        ordering = ['-created_at']
    
    def __str__(self):
        return f"#{self.ticket.id} - {self.old_status} → {self.new_status}"


class TicketComment(models.Model):
    COMMENT_TYPES = [
        ('COMMENT', 'Comentário'),
        ('FOLLOW_UP', 'Acompanhamento'),
        ('ASSIGNMENT', 'Atribuição'),
        ('STATUS_CHANGE', 'Mudança de Status'),
        ('ASSUMPTION', 'Assumir Chamado'),
        ('PRIORITY_CHANGE', 'Mudança de Prioridade'),
    ]
    
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='comments', verbose_name="Chamado")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Usuário")
    comment = models.TextField(verbose_name="Comentário")
    comment_type = models.CharField(max_length=15, choices=COMMENT_TYPES, default='COMMENT', verbose_name="Tipo")
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='ticket_assignments',
        verbose_name="Atribuído para"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Data")

    # Exclusão é sempre lógica: num chamado o histórico é a memória de quem
    # combinou o quê. Apagar de verdade tiraria a prova junto com o texto.
    excluido_em = models.DateTimeField(null=True, blank=True, verbose_name="Excluído em")
    excluido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='comentarios_chamado_excluidos', verbose_name="Excluído por")
    motivo_exclusao = models.CharField(
        max_length=200, blank=True, default='', verbose_name="Motivo da exclusão")

    class Meta:
        verbose_name = "Comentário"
        verbose_name_plural = "Comentários"
        ordering = ['created_at']

    def __str__(self):
        return f"#{self.ticket.id} - {self.user.full_name} - {self.get_comment_type_display()}"

    # Tipos que são registro automático do chamado (mudou status, assumiu,
    # atribuiu). Não se apaga: é a linha do tempo do atendimento, não recado.
    TIPOS_APAGAVEIS = ('COMMENT', 'FOLLOW_UP')

    @property
    def excluido(self):
        return self.excluido_em is not None

    # Quem chefia o setor responde pelos chamados dele. PADRÃO fica de fora de
    # propósito: `can_view_sector_tickets()` inclui todo mundo do setor, e
    # "enxergar o chamado do colega" está longe de "apagar o recado do colega".
    CHEFIA_DO_SETOR = ('ADMINISTRATIVO', 'SUPERVISOR', 'ADMIN', 'SUPERADMIN')

    def pode_excluir(self, user):
        """Quem pode apagar este comentário.

        O autor apaga o que escreveu. Quem responde pelo chamado — responsável,
        auxiliares, a chefia do setor e quem administra os chamados — apaga
        qualquer recado, que é o que se espera de quem toca o atendimento. O
        texto continua no histórico de qualquer forma.

        Estar no mesmo setor não basta: envolvido é quem abriu, quem atende ou
        quem responde pela área — não o colega da mesa ao lado.
        """
        if not (user and getattr(user, 'is_authenticated', False)):
            return False
        if self.excluido:
            return False
        if self.comment_type not in self.TIPOS_APAGAVEIS:
            return False
        if self.user_id == user.id:
            return True
        if user.is_superuser or user.can_view_all_tickets():
            return True
        if user in self.ticket.get_all_assigned_users():
            return True
        return (getattr(user, 'hierarchy', '') in self.CHEFIA_DO_SETOR
                and self.ticket.sector_id == getattr(user, 'sector_id', None))

    def pode_ver_original(self, user):
        """Quem enxerga o texto de um comentário já apagado.

        O autor e quem responde pelo chamado. Para os demais fica só o registro
        de que existiu, com autor e data — que é o que "ficar no histórico"
        precisa garantir.
        """
        if not (user and getattr(user, 'is_authenticated', False)):
            return False
        if self.user_id == user.id or self.excluido_por_id == user.id:
            return True
        if user.is_superuser or user.can_view_all_tickets():
            return True
        if user in self.ticket.get_all_assigned_users():
            return True
        return (getattr(user, 'hierarchy', '') in self.CHEFIA_DO_SETOR
                and self.ticket.sector_id == getattr(user, 'sector_id', None))
    
    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        
        # Enviar notificação push para novos comentários
        if is_new:
            self._send_push_notification_new_comment()
    
    def _send_push_notification_new_comment(self):
        """Envia notificação push quando um novo comentário é adicionado"""
        try:
            # Importar aqui para evitar import circular
            from notifications.push_utils import send_push_notification_to_user
            
            # Notificar o criador do ticket (se não for quem comentou)
            if self.ticket.created_by and self.ticket.created_by != self.user and self.ticket.created_by.is_active:
                title = f"Novo comentário no chamado #{self.ticket.id}"
                message = f"{self.user.get_full_name()}: {self.comment[:100]}"
                if len(self.comment) > 100:
                    message += "..."
                
                send_push_notification_to_user(
                    user=self.ticket.created_by,
                    title=title,
                    message=message,
                    action_url=f"/tickets/{self.ticket.id}/",
                    icon='/static/images/logo.png'
                )
            
            # Notificar o responsável pelo ticket (se existir e não for quem comentou)
            if (self.ticket.assigned_to and 
                self.ticket.assigned_to != self.user and 
                self.ticket.assigned_to != self.ticket.created_by and
                self.ticket.assigned_to.is_active):
                
                title = f"Novo comentário no chamado #{self.ticket.id}"
                message = f"{self.user.get_full_name()}: {self.comment[:100]}"
                if len(self.comment) > 100:
                    message += "..."
                
                send_push_notification_to_user(
                    user=self.ticket.assigned_to,
                    title=title,
                    message=message,
                    action_url=f"/tickets/{self.ticket.id}/",
                    icon='/static/images/logo.png'
                )
        except Exception as e:
            # Log do erro sem interromper o fluxo
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Erro ao enviar push notification para comentário no ticket {self.ticket.id}: {e}")


class TicketView(models.Model):
    """Registra quando um usuário visualiza um chamado"""
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='views', verbose_name="Chamado")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Usuário")
    viewed_at = models.DateTimeField(auto_now_add=True, verbose_name="Visualizado em")
    
    class Meta:
        verbose_name = "Visualização do Chamado"
        verbose_name_plural = "Visualizações dos Chamados"
        unique_together = ['ticket', 'user']
        ordering = ['-viewed_at']
    
    def __str__(self):
        return f"#{self.ticket.id} - {self.user.full_name} - {self.viewed_at}"


class TicketAssignment(models.Model):
    """Registra usuários adicionais atribuídos para auxiliar no chamado"""
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='additional_assignments', verbose_name="Chamado")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Usuário")
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='assignments_made',
        verbose_name="Atribuído por"
    )
    assigned_at = models.DateTimeField(auto_now_add=True, verbose_name="Atribuído em")
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    
    class Meta:
        verbose_name = "Atribuição Adicional"
        verbose_name_plural = "Atribuições Adicionais"
        unique_together = ['ticket', 'user']
        ordering = ['-assigned_at']
    
    def __str__(self):
        return f"#{self.ticket.id} - {self.user.full_name} - Atribuído por {self.assigned_by.full_name}"


class Webhook(models.Model):
    EVENT_CHOICES = [
        ('TICKET_CREATED', 'Chamado Criado'),
        ('TICKET_UPDATED', 'Chamado Atualizado'),
        ('TICKET_RESOLVED', 'Chamado Resolvido'),
        ('TICKET_CLOSED', 'Chamado Fechado'),
        ('CATEGORY_CREATED', 'Categoria Criada'),
        ('USER_CREATED', 'Usuário Criado'),
        ('APPROVAL_REQUEST', 'Solicitação de Aprovação'),
        ('APPROVED', 'Aprovado'),
        ('REJECTED', 'Rejeitado'),
        ('COMMUNICATION_CREATED', 'Comunicado Criado'),
        ('COMMUNICATION_UPDATED', 'Comunicado Atualizado'),
    ]
    
    name = models.CharField(max_length=100, verbose_name="Nome")
    url = models.URLField(verbose_name="URL do Webhook")
    event = models.CharField(max_length=25, choices=EVENT_CHOICES, verbose_name="Evento")
    category = models.ForeignKey(Category, on_delete=models.CASCADE, null=True, blank=True, verbose_name="Categoria (filtro)")
    sector = models.ForeignKey(Sector, on_delete=models.CASCADE, null=True, blank=True, verbose_name="Setor (filtro)")
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    headers = models.JSONField(default=dict, blank=True, verbose_name="Headers Customizados")
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "Webhook"
        verbose_name_plural = "Webhooks"
        ordering = ['name']
    
    def __str__(self):
        return f"{self.name} - {self.get_event_display()}"
    
    def clean(self):
        from django.core.exceptions import ValidationError
        if not self.event:
            raise ValidationError({'event': 'O campo event é obrigatório.'})
    
    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
    
    def trigger(self, instance, user=None):
        """Dispara o webhook com os dados da instância"""
        import requests
        
        try:
            if not self.is_active:
                return
            
            # Verificar filtros
            if hasattr(instance, 'category') and self.category and instance.category != self.category:
                return
            if hasattr(instance, 'sector') and self.sector and instance.sector != self.sector:
                return
            
            payload = self._build_payload(instance, user)
            headers = {'Content-Type': 'application/json'}
            if self.headers:
                headers.update(self.headers)
            
            response = requests.post(self.url, json=payload, headers=headers, timeout=10)
            response.raise_for_status()
            
        except Exception as e:
            # Log do erro silenciosamente
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f'Erro no webhook {self.name}: {e}')
    
    def _send_webhook(self, payload):
        """Envia webhook com payload customizado"""
        try:
            if not self.is_active:
                return
            
            headers = {'Content-Type': 'application/json'}
            if self.headers:
                headers.update(self.headers)
            
            requests.post(self.url, json=payload, headers=headers, timeout=10)
        except Exception as e:
            # Log do erro (implementar logging posteriormente)
            pass
    
    def _build_payload(self, instance, user=None):
        """Constrói o payload baseado no tipo de instância"""
        payload = {
            'event': self.event,
            'timestamp': timezone.now().isoformat(),
            'webhook_name': self.name
        }
        
        if hasattr(instance, 'id'):
            payload['object_id'] = instance.id
        
        if self.event.startswith('TICKET_'):
            # Buscar usuários do setor onde o chamado foi aberto
            from users.models import User
            sector_users = []
            if instance.sector:
                sector_users_qs = User.objects.filter(sector=instance.sector).prefetch_related('communication_groups')
                sector_users = []
                for user in sector_users_qs:
                    user_groups = [
                        {
                            'id': group.id,
                            'name': group.name,
                            'description': group.description or ''
                        }
                        for group in user.communication_groups.all()
                    ]
                    sector_users.append({
                        'id': user.id,
                        'name': f"{user.first_name} {user.last_name}".strip(),
                        'email': user.email,
                        'phone': user.phone or '',
                        'hierarchy': user.hierarchy,
                        'groups': user_groups
                    })
            
            # Buscar grupos do usuário que criou o ticket
            user_groups = []
            if hasattr(instance.created_by, 'communication_groups'):
                user_groups_qs = instance.created_by.communication_groups.values('id', 'name', 'description')
                user_groups = [
                    {
                        'id': group['id'],
                        'name': group['name'],
                        'description': group['description'] or ''
                    }
                    for group in user_groups_qs
                ]
            
            payload['ticket'] = {
                'id': instance.id,
                'title': instance.title,
                'description': instance.description,
                'status': instance.status,
                'priority': instance.priority,
                'sector': instance.sector.name if instance.sector else '',
                'category': instance.category.name,
                'created_by': {
                    'id': instance.created_by.id,
                    'name': instance.created_by.get_full_name(),
                    'email': instance.created_by.email,
                    'phone': getattr(instance.created_by, 'phone', '') or '',
                    'hierarchy': instance.created_by.hierarchy,
                    'groups': user_groups
                },
                'created_at': instance.created_at.isoformat(),
                'due_date': instance.due_date.isoformat() if instance.due_date else None,
                'is_overdue': instance.is_overdue
            }
            payload['sector_users'] = sector_users
        elif self.event.startswith('COMMUNICATION_'):
            # Buscar usuários que devem receber o comunicado
            from users.models import User
            recipients_data = []
            
            if instance.send_to_all:
                # Se é para todos, buscar todos os usuários ativos
                recipients_data = list(User.objects.filter(is_active=True).values(
                    'id', 'first_name', 'last_name', 'email', 'phone', 'hierarchy'
                ))
            else:
                # Se é para usuários específicos, buscar os recipients
                recipients_data = list(instance.recipients.values(
                    'id', 'first_name', 'last_name', 'email', 'phone', 'hierarchy'
                ))
            
            # Formatar dados dos recipients
            recipients_users = [
                {
                    'id': user['id'],
                    'name': f"{user['first_name']} {user['last_name']}".strip(),
                    'email': user['email'],
                    'phone': user['phone'] or '',
                    'hierarchy': user['hierarchy']
                }
                for user in recipients_data
            ]
            
            # Lista apenas dos números de telefone válidos
            phone_numbers = [user['phone'] for user in recipients_data if user['phone']]
            
            payload['communication'] = {
                'id': instance.id,
                'title': instance.title,
                'message': instance.message,
                'sender': {
                    'id': instance.sender.id,
                    'name': instance.sender.get_full_name(),
                    'email': instance.sender.email,
                    'phone': getattr(instance.sender, 'phone', '') or '',
                    'hierarchy': instance.sender.hierarchy
                },
                'send_to_all': instance.send_to_all,
                'is_pinned': instance.is_pinned,
                'is_popup': instance.is_popup,
                'created_at': instance.created_at.isoformat(),
                'active_from': instance.active_from.isoformat() if instance.active_from else None,
                'active_until': instance.active_until.isoformat() if instance.active_until else None,
                'recipients_count': len(recipients_users),
                'phone_numbers_count': len(phone_numbers),
                'has_image': bool(instance.image)
            }
            payload['recipients_users'] = recipients_users
            payload['phone_numbers'] = phone_numbers
        
        if user:
            payload['user'] = {
                'id': user.id,
                'full_name': user.full_name,
                'email': user.email
            }
        
        return payload


class PurchaseOrderApprover(models.Model):
    """Configuração de aprovadores para ordem de compra"""
    
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='purchase_approval_config',
        verbose_name="Usuário"
    )
    max_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Valor Máximo de Aprovação"
    )
    approval_order = models.PositiveIntegerField(
        verbose_name="Ordem de Aprovação",
        help_text="1 = Primeiro aprovador, 2 = Segundo aprovador, etc."
    )
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    
    class Meta:
        verbose_name = "Aprovador de Ordem de Compra"
        verbose_name_plural = "Aprovadores de Ordem de Compra"
        ordering = ['approval_order']
        unique_together = ['approval_order']  # Cada ordem deve ser única
    
    def __str__(self):
        return f"{self.user.full_name} - Ordem {self.approval_order} - Até R$ {self.max_amount}"


class PurchaseOrderApproval(models.Model):
    """Log de aprovações de ordem de compra"""
    
    STATUS_CHOICES = [
        ('PENDING', 'Pendente'),
        ('APPROVED', 'Aprovado'),
        ('REJECTED', 'Rejeitado'),
    ]
    
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='purchase_approvals')
    approver = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        verbose_name="Aprovador"
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Valor")
    
    # Comentários e timestamps
    comment = models.TextField(blank=True, verbose_name="Comentário")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Solicitado em")
    decided_at = models.DateTimeField(null=True, blank=True, verbose_name="Decidido em")
    
    # Ordem de aprovação no fluxo
    approval_step = models.PositiveIntegerField(verbose_name="Etapa de Aprovação")
    
    class Meta:
        verbose_name = "Aprovação de Ordem de Compra"
        verbose_name_plural = "Aprovações de Ordem de Compra"
        ordering = ['-created_at']
        unique_together = ['ticket', 'approver', 'approval_step']
    
    def __str__(self):
        return f"Aprovação {self.ticket.id} - {self.approver.full_name} - {self.status}"
    
    def approve(self, comment=''):
        """Aprova a ordem de compra"""
        from django.utils import timezone
        self.status = 'APPROVED'
        self.comment = comment
        self.decided_at = timezone.now()
        self.save()
        
        # Verificar se precisa seguir para o próximo aprovador
        self._process_next_approval()
    
    def reject(self, comment=''):
        """Rejeita a ordem de compra"""
        from django.utils import timezone
        self.status = 'REJECTED'
        self.comment = comment
        self.decided_at = timezone.now()
        self.save()
        
        # Disparar webhook de rejeição
        self._trigger_rejection_webhook()
    
    def _process_next_approval(self):
        """Processa a próxima aprovação no fluxo"""
        # Buscar próximo aprovador
        next_approver = PurchaseOrderApprover.objects.filter(
            approval_order=self.approval_step + 1,
            is_active=True
        ).first()
        
        if next_approver and self.amount <= next_approver.max_amount:
            # Criar próxima aprovação
            next_approval = PurchaseOrderApproval.objects.create(
                ticket=self.ticket,
                approver=next_approver.user,
                amount=self.amount,
                approval_step=next_approver.approval_order
            )
            
            # Disparar webhook de solicitação
            next_approval._trigger_approval_request_webhook()
        else:
            # Todos aprovaram - disparar webhook final
            self._trigger_final_approval_webhook()
    
    def _trigger_approval_request_webhook(self):
        """Dispara webhook de solicitação de aprovação"""
        webhooks = Webhook.objects.filter(event='APPROVAL_REQUEST', is_active=True)
        
        for webhook in webhooks:
            payload = {
                'event': 'approval_request',
                'purchase_approval': {
                    'id': self.id,
                    'ticket_id': self.ticket.id,
                    'amount': float(self.amount),
                    'approval_step': self.approval_step,
                    'status': self.status,
                    'created_at': self.created_at.isoformat(),
                    'callback_url': f"/api/purchase-orders/{self.ticket.id}/approve/{self.id}/"
                },
                'approver_user': {
                    'id': self.approver.id,
                    'name': self.approver.get_full_name(),
                    'email': self.approver.email,
                    'phone': getattr(self.approver, 'phone', '') or '',
                    'hierarchy': self.approver.hierarchy
                },
                'timestamp': timezone.now().isoformat()
            }
            webhook._send_webhook(payload)
    
    def _trigger_final_approval_webhook(self):
        """Dispara webhook de aprovação final"""
        webhooks = Webhook.objects.filter(event='APPROVED', is_active=True)
        
        # Buscar todos os aprovadores que participaram do processo
        all_approvals = PurchaseOrderApproval.objects.filter(
            ticket=self.ticket,
            status='APPROVED'
        ).select_related('approver')
        
        approvers_data = [
            {
                'id': approval.approver.id,
                'name': approval.approver.get_full_name(),
                'email': approval.approver.email,
                'phone': getattr(approval.approver, 'phone', '') or '',
                'hierarchy': approval.approver.hierarchy,
                'approval_step': approval.approval_step,
                'decided_at': approval.decided_at.isoformat() if approval.decided_at else None,
                'comment': approval.comment
            }
            for approval in all_approvals
        ]
        
        for webhook in webhooks:
            payload = {
                'event': 'approved',
                'purchase_approval': {
                    'ticket_id': self.ticket.id,
                    'amount': float(self.amount),
                    'final_status': 'APPROVED',
                    'completed_at': timezone.now().isoformat()
                },
                'approvers_users': approvers_data,
                'timestamp': timezone.now().isoformat()
            }
            webhook._send_webhook(payload)
    
    def _trigger_rejection_webhook(self):
        """Dispara webhook de rejeição"""
        webhooks = Webhook.objects.filter(event='REJECTED', is_active=True)
        
        for webhook in webhooks:
            payload = {
                'event': 'rejected',
                'purchase_approval': {
                    'id': self.id,
                    'ticket_id': self.ticket.id,
                    'amount': float(self.amount),
                    'approval_step': self.approval_step,
                    'status': self.status,
                    'decided_at': self.decided_at.isoformat() if self.decided_at else None,
                    'comment': self.comment
                },
                'rejector_user': {
                    'id': self.approver.id,
                    'name': self.approver.get_full_name(),
                    'email': self.approver.email,
                    'phone': getattr(self.approver, 'phone', '') or '',
                    'hierarchy': self.approver.hierarchy
                },
                'timestamp': timezone.now().isoformat()
            }
            webhook._send_webhook(payload)


def get_media_storage():
    """Return media storage backend"""
    if getattr(settings, 'USE_S3', False):
        from core.storage import MediaStorage
        return MediaStorage
    return None


class TicketAttachment(models.Model):
    """Modelo para anexos de tickets"""

    # Quem anexou errado apaga sozinho por este tempo, com o chamado ainda em andamento.
    HORAS_PARA_APAGAR = 24
    SITUACOES_ENCERRADAS = ('RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO', 'REJEITADO')
    
    ticket = models.ForeignKey(
        Ticket, 
        on_delete=models.CASCADE, 
        related_name='attachments',
        verbose_name="Chamado"
    )
    file = models.FileField(
        upload_to=upload_ticket_attachment, 
        storage=get_media_storage(),
        verbose_name="Arquivo"
    )
    original_filename = models.CharField(
        max_length=255, 
        verbose_name="Nome Original do Arquivo"
    )
    file_size = models.PositiveIntegerField(
        verbose_name="Tamanho do Arquivo (bytes)"
    )
    content_type = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Tipo de Conteúdo"
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        verbose_name="Enviado por"
    )
    uploaded_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Data do Upload"
    )
    
    class Meta:
        verbose_name = "Anexo do Chamado"
        verbose_name_plural = "Anexos dos Chamados"
        ordering = ['-uploaded_at']
    
    def pode_apagar(self, user):
        if user.can_delete_ticket_attachments():
            return True
        return (self.uploaded_by_id == user.id
                and self.ticket.status not in self.SITUACOES_ENCERRADAS
                and timezone.now() - self.uploaded_at < timedelta(hours=self.HORAS_PARA_APAGAR))

    def __str__(self):
        return f"#{self.ticket.id} - {self.original_filename}"
    
    @property
    def file_extension(self):
        """Retorna a extensão do arquivo"""
        import os
        return os.path.splitext(self.original_filename)[1].lower()
    
    @property
    def is_image(self):
        """Verifica se é uma imagem"""
        image_extensions = ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp']
        return self.file_extension in image_extensions
    
    @property
    def file_size_formatted(self):
        """Retorna o tamanho do arquivo formatado"""
        if self.file_size < 1024:
            return f"{self.file_size} bytes"
        elif self.file_size < 1024 * 1024:
            return f"{self.file_size / 1024:.1f} KB"
        else:
            return f"{self.file_size / (1024 * 1024):.1f} MB"


class CampoFormulario(models.Model):
    """Um campo do formulário de abertura de uma categoria (o "modelo" da categoria virou campos).

    Regras e validação em tickets/formularios.py. ``obrigatorio_quando`` = "chave=Valor" (ou
    "chave=Valor1|Valor2"): o campo só é exigido quando o outro campo tem um desses valores.
    """
    TIPOS = [
        ('texto', 'Texto curto'),
        ('texto_longo', 'Texto longo'),
        ('numero', 'Número'),
        ('data', 'Data'),
        ('cpf_cnpj', 'CPF / CNPJ'),
        ('moeda', 'Valor (R$)'),
        ('selecao', 'Seleção (lista de opções)'),
        ('arquivo', 'Arquivo'),
        ('email', 'E-mail'),
        ('telefone', 'Telefone'),
    ]

    categoria = models.ForeignKey(Category, on_delete=models.CASCADE, related_name='campos_formulario',
                                  verbose_name="Categoria")
    rotulo = models.CharField(max_length=200, verbose_name="Rótulo")
    chave = models.SlugField(max_length=60, verbose_name="Chave",
                             help_text="Identificador do campo (nome no envio e na API).")
    tipo = models.CharField(max_length=20, choices=TIPOS, default='texto', verbose_name="Tipo")
    obrigatorio = models.BooleanField(default=True, verbose_name="Obrigatório")
    obrigatorio_quando = models.CharField(
        max_length=200, blank=True, verbose_name="Obrigatório só quando",
        help_text='Ex.: forma_de_pagamento=PIX. Vazio = segue o "Obrigatório".')
    ordem = models.PositiveIntegerField(default=0, verbose_name="Ordem")
    ajuda = models.CharField(max_length=300, blank=True, verbose_name="Texto de ajuda")
    opcoes = models.TextField(blank=True, verbose_name="Opções", help_text="Uma por linha (tipo Seleção).")
    marcar_opcoes = models.BooleanField(
        default=False, verbose_name='Descrição no estilo "( X ) opção"',
        help_text="Na descrição do chamado, lista todas as opções e marca a escolhida com X.")
    ativo = models.BooleanField(default=True, verbose_name="Ativo")

    class Meta:
        verbose_name = "Campo do formulário de abertura"
        verbose_name_plural = "Campos do formulário de abertura"
        ordering = ['categoria', 'ordem', 'id']
        unique_together = ['categoria', 'chave']

    def __str__(self):
        return f"{self.categoria.name} - {self.rotulo}"

    @property
    def lista_opcoes(self):
        return [o.strip() for o in (self.opcoes or '').splitlines() if o.strip()]


class RespostaFormulario(models.Model):
    """A resposta de um campo do formulário no chamado aberto. Guarda o rótulo e o tipo da época:
    o campo pode mudar ou sair do formulário depois sem perder o que foi respondido."""
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='respostas_formulario',
                               verbose_name="Chamado")
    campo = models.ForeignKey(CampoFormulario, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='respostas', verbose_name="Campo")
    chave = models.CharField(max_length=60, verbose_name="Chave")
    rotulo = models.CharField(max_length=200, verbose_name="Rótulo")
    tipo = models.CharField(max_length=20, verbose_name="Tipo")
    ordem = models.PositiveIntegerField(default=0)
    valor = models.TextField(blank=True, verbose_name="Resposta")
    valor_normalizado = models.CharField(
        max_length=255, blank=True, verbose_name="Valor normalizado",
        help_text="Só dígitos no CPF/CNPJ, 1234.56 no valor, AAAA-MM-DD na data.")
    anexo = models.ForeignKey(TicketAttachment, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='respostas_formulario', verbose_name="Arquivo")

    class Meta:
        verbose_name = "Resposta do formulário de abertura"
        verbose_name_plural = "Respostas do formulário de abertura"
        ordering = ['ticket', 'ordem', 'id']

    def __str__(self):
        return f"#{self.ticket_id} {self.rotulo}: {self.valor[:40]}"
