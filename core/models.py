from django.db import models
from django.conf import settings
from django.utils import timezone
from core.utils import upload_tutorial_pdf, upload_report_evidence
from api_mobile.push import AvisaOCelularManager

User = settings.AUTH_USER_MODEL

def get_media_storage():
    """Return media storage backend"""
    if getattr(settings, 'USE_S3', False):
        from core.storage import MediaStorage
        return MediaStorage
    return None


class SystemLog(models.Model):
    ACTION_TYPES = [
        ('USER_LOGIN', 'Login de Usuário'),
        ('USER_LOGOUT', 'Logout de Usuário'),
        ('TICKET_CREATE', 'Criação de Chamado'),
        ('TICKET_UPDATE', 'Atualização de Chamado'),
        ('CS_CHANGE', 'Alteração de C$'),
        ('PRIZE_REDEEM', 'Resgate de Prêmio'),
        ('COMMUNICATION_SEND', 'Envio de Comunicado'),
        ('USER_CREATE', 'Criação de Usuário'),
        ('USER_UPDATE', 'Atualização de Usuário'),
        ('ADMIN_ACTION', 'Ação Administrativa'),
        ('PRIZE_CATEGORY_CREATE', 'Criação de Categoria de Prêmio'),
        ('PRIZE_CATEGORY_UPDATE', 'Atualização de Categoria de Prêmio'),
        ('PRIZE_CATEGORY_DELETE', 'Exclusão de Categoria de Prêmio'),
        ('SECTOR_CREATE', 'Criação de Setor'),
        ('SECTOR_EDIT', 'Edição de Setor'),
        ('SECTOR_DELETE', 'Exclusão de Setor'),
        ('CATEGORY_CREATE', 'Criação de Categoria'),
        ('CATEGORY_UPDATE', 'Atualização de Categoria'),
        ('CATEGORY_DELETE', 'Exclusão de Categoria'),
        ('WEBHOOK_CREATE', 'Criação de Webhook'),
        ('WEBHOOK_UPDATE', 'Atualização de Webhook'),
        ('WEBHOOK_DELETE', 'Exclusão de Webhook'),
        ('REPORT_CREATE', 'Criação de Denúncia'),
        ('REPORT_UPDATE', 'Atualização de Denúncia'),
        ('REPORT_COMMENT', 'Comentário em Denúncia'),
        ('HISTORY_PURGE', 'Limpeza do Histórico'),
    ]
    
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        verbose_name="Usuário"
    )
    action_type = models.CharField(max_length=50, choices=ACTION_TYPES, verbose_name="Tipo de Ação")
    description = models.TextField(verbose_name="Descrição")
    ip_address = models.GenericIPAddressField(null=True, blank=True, verbose_name="Endereço IP")
    user_agent = models.TextField(blank=True, verbose_name="User Agent")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Data")
    
    class Meta:
        verbose_name = "Log do Sistema"
        verbose_name_plural = "Logs do Sistema"
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['-created_at', '-id'], name='core_syslog_criado_idx'),
            models.Index(fields=['user', '-created_at'], name='core_syslog_user_criado_idx'),
            models.Index(fields=['action_type', '-created_at'], name='core_syslog_acao_criado_idx'),
        ]
    
    def __str__(self):
        user_name = self.user.full_name if self.user else "Sistema"
        return f"{user_name} - {self.action_type}"


class LimpezaHistorico(models.Model):
    """Cada limpeza do histórico: quem pediu, quando, até onde e quantos saíram.

    Fica em tabela própria porque a limpeza apaga justamente o log. A linha
    `HISTORY_PURGE` no SystemLog é o que aparece na linha do tempo; aqui fica a conta
    que a tela vai atualizando a cada lote.

    `id_registro` é número, e não ForeignKey, de propósito: uma relação apontando para
    o SystemLog obrigaria o Django a carregar cada linha antes de apagar, em vez do
    DELETE direto do lote.
    """

    class Situacao(models.TextChoices):
        ANDAMENTO = 'ANDAMENTO', 'Em andamento'
        CONCLUIDA = 'CONCLUIDA', 'Concluída'
        INTERROMPIDA = 'INTERROMPIDA', 'Interrompida'

    executado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='limpezas_historico', verbose_name='Executado por')
    # O nome continua de pé mesmo se o usuário for apagado um dia.
    executado_por_nome = models.CharField(max_length=200, verbose_name='Nome de quem executou')
    iniciado_em = models.DateTimeField(auto_now_add=True, verbose_name='Início')
    concluido_em = models.DateTimeField(null=True, blank=True, verbose_name='Fim')
    atualizado_em = models.DateTimeField(auto_now=True, verbose_name='Último lote')
    corte = models.DateTimeField(verbose_name='Apagar anteriores a')
    mais_antigo = models.DateTimeField(null=True, blank=True, verbose_name='Registro mais antigo')
    previsto = models.PositiveIntegerField(default=0, verbose_name='Previstos')
    removidos = models.PositiveIntegerField(default=0, verbose_name='Removidos')
    situacao = models.CharField(
        max_length=14, choices=Situacao.choices, default=Situacao.ANDAMENTO, verbose_name='Situação')
    id_registro = models.BigIntegerField(null=True, blank=True, verbose_name='Registro no log')

    class Meta:
        verbose_name = 'Limpeza do histórico'
        verbose_name_plural = 'Limpezas do histórico'
        ordering = ['-iniciado_em']

    def __str__(self):
        return f'{self.executado_por_nome}: {self.removidos} em {self.iniciado_em:%d/%m/%Y %H:%M}'


class TrainingCategory(models.Model):
    name = models.CharField(max_length=100, verbose_name="Nome")
    description = models.TextField(blank=True, verbose_name="Descrição")
    color = models.CharField(max_length=7, default="#3B82F6", verbose_name="Cor")  # Hex color
    icon = models.CharField(max_length=50, default="fas fa-graduation-cap", verbose_name="Ícone")
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "Categoria de Treinamento"
        verbose_name_plural = "Categorias de Treinamento"
        ordering = ['name']
    
    def __str__(self):
        return self.name


class Tutorial(models.Model):
    title = models.CharField(max_length=200, verbose_name="Título")
    description = models.TextField(verbose_name="Descrição")
    category = models.ForeignKey(TrainingCategory, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Categoria")
    pdf_file = models.FileField(upload_to=upload_tutorial_pdf, storage=get_media_storage(), verbose_name="Arquivo PDF")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        verbose_name="Criado por"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Data de Criação")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última Atualização")
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    order = models.IntegerField(default=0, verbose_name="Ordem")

    class Meta:
        verbose_name = "Tutorial"
        verbose_name_plural = "Tutoriais"
        ordering = ['order', 'title']

    def __str__(self):
        return self.title
    
    def get_progress_for_user(self, user):
        """Retorna o progresso do usuário para este tutorial"""
        try:
            return self.user_progress.get(user=user)
        except TutorialProgress.DoesNotExist:
            return None
    
    def get_viewers_count(self):
        """Retorna quantos usuários visualizaram este tutorial"""
        return self.user_progress.filter(viewed_at__isnull=False).count()
    
    def get_completed_count(self):
        """Retorna quantos usuários completaram este tutorial"""
        return self.user_progress.filter(completed_at__isnull=False).count()
    
    def get_all_viewers(self):
        """Retorna todos os usuários que visualizaram este tutorial"""
        return User.objects.filter(
            id__in=self.user_progress.filter(viewed_at__isnull=False).values_list('user_id', flat=True)
        )
    
    def get_all_completed(self):
        """Retorna todos os usuários que completaram este tutorial"""
        return User.objects.filter(
            id__in=self.user_progress.filter(completed_at__isnull=False).values_list('user_id', flat=True)
        )


class TutorialProgress(models.Model):
    """Progresso do usuário em um tutorial"""
    tutorial = models.ForeignKey(Tutorial, on_delete=models.CASCADE, related_name='user_progress')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='tutorial_progress')
    viewed_at = models.DateTimeField(null=True, blank=True, verbose_name="Visualizado em")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Concluído em")
    
    class Meta:
        verbose_name = "Progresso do Tutorial"
        verbose_name_plural = "Progresso dos Tutoriais"
        unique_together = ['tutorial', 'user']
        ordering = ['-viewed_at']
    
    def __str__(self):
        status = "Concluído" if self.completed_at else ("Visualizado" if self.viewed_at else "Não iniciado")
        return f"{self.user.full_name} - {self.tutorial.title} ({status})"
    
    def mark_as_viewed(self):
        """Marca como visualizado se ainda não foi"""
        if not self.viewed_at:
            self.viewed_at = timezone.now()
            self.save()
    
    def mark_as_completed(self):
        """Marca como concluído"""
        now = timezone.now()
        if not self.viewed_at:
            self.viewed_at = now
        if not self.completed_at:
            self.completed_at = now
            self.save()


class Report(models.Model):
    REPORT_TYPES = [
        ('HARASSMENT', 'Assédio/Bullying'),
        ('INAPPROPRIATE_CONTENT', 'Conteúdo Inadequado'),
        ('SPAM', 'Spam'),
        ('FAKE_INFO', 'Informação Falsa'),
        ('DISCRIMINATION', 'Discriminação'),
        ('VIOLENCE', 'Violência/Ameaças'),
        ('OTHER', 'Outro'),
    ]
    
    STATUS_CHOICES = [
        ('PENDING', 'Pendente'),
        ('UNDER_REVIEW', 'Em Análise'),
        ('RESOLVED', 'Resolvida'),
        ('DISMISSED', 'Descartada'),
    ]
    
    PRIORITY_CHOICES = [
        ('LOW', 'Baixa'),
        ('MEDIUM', 'Média'),
        ('HIGH', 'Alta'),
        ('CRITICAL', 'Crítica'),
    ]
    
    # Quem está fazendo a denúncia
    reporter = models.ForeignKey(User, on_delete=models.CASCADE, related_name='reports_made', verbose_name="Denunciante")
    
    # Contra quem é a denúncia (opcional)
    reported_user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True, related_name='reports_received', verbose_name="Usuário Denunciado")
    
    # Detalhes da denúncia
    report_type = models.CharField(max_length=30, choices=REPORT_TYPES, verbose_name="Tipo de Denúncia")
    title = models.CharField(max_length=200, verbose_name="Título")
    description = models.TextField(verbose_name="Descrição")
    evidence = models.FileField(upload_to=upload_report_evidence, storage=get_media_storage(), blank=True, null=True, verbose_name="Evidência")
    
    # Metadados
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING', verbose_name="Status")
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default='MEDIUM', verbose_name="Prioridade")
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")
    
    # Quem está analisando
    assigned_to = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_reports', verbose_name="Responsável")
    
    # Resposta/Resolução
    admin_notes = models.TextField(blank=True, verbose_name="Notas do Administrador")
    resolution = models.TextField(blank=True, verbose_name="Resolução")
    resolved_at = models.DateTimeField(null=True, blank=True, verbose_name="Resolvido em")
    
    # Informações adicionais
    is_anonymous = models.BooleanField(default=False, verbose_name="Denúncia Anônima")
    ip_address = models.GenericIPAddressField(null=True, blank=True, verbose_name="IP Address")
    
    class Meta:
        verbose_name = "Denúncia"
        verbose_name_plural = "Denúncias"
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['reporter', 'created_at']),
            models.Index(fields=['reported_user', 'created_at']),
        ]
    
    def __str__(self):
        target = f" contra {self.reported_user.full_name}" if self.reported_user else ""
        return f"{self.get_report_type_display()}{target} - {self.reporter.full_name}"
    
    def save(self, *args, **kwargs):
        if self.status == 'RESOLVED' and not self.resolved_at:
            self.resolved_at = timezone.now()
        super().save(*args, **kwargs)
    
    @property
    def is_urgent(self):
        return self.priority in ['HIGH', 'CRITICAL']
    
    def can_be_viewed_by(self, user):
        """Verifica se o usuário pode ver esta denúncia"""
        # Superadmins podem ver tudo
        if user.hierarchy == 'SUPERADMIN':
            return True
        
        # O denunciante pode ver sua própria denúncia
        if user == self.reporter:
            return True
        
        # Usuário designado para resolver pode ver
        if user == self.assigned_to:
            return True
            
        return False
    
    def can_be_managed_by(self, user):
        """Verifica se o usuário pode gerenciar esta denúncia"""
        return user.hierarchy in ['SUPERADMIN', 'ADMINISTRATIVO']


class ReportComment(models.Model):
    """Comentários em denúncias"""
    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    comment = models.TextField(verbose_name="Comentário")
    created_at = models.DateTimeField(auto_now_add=True)
    is_internal = models.BooleanField(default=False, verbose_name="Comentário Interno")  # Só para admins
    
    class Meta:
        verbose_name = "Comentário da Denúncia"
        verbose_name_plural = "Comentários das Denúncias"
        ordering = ['created_at']
    
    def __str__(self):
        return f"Comentário de {self.user.full_name} em {self.report}"


class Notification(models.Model):
    NOTIFICATION_TYPES = [
        ('FILE', 'Novo Arquivo'),
        ('TICKET', 'Novo Chamado'),
        ('TRAINING', 'Novo Treinamento'),
        ('COMMUNICATION', 'Novo Comunicado'),
        ('TICKET_UPDATE', 'Atualização de Chamado'),
        ('SYSTEM', 'Notificação do Sistema'),
    ]
    
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='core_notifications')
    title = models.CharField(max_length=200, verbose_name="Título")
    message = models.TextField(verbose_name="Mensagem")
    notification_type = models.CharField(max_length=20, choices=NOTIFICATION_TYPES, verbose_name="Tipo")
    
    # Links e referências
    related_object_id = models.PositiveIntegerField(null=True, blank=True, verbose_name="ID do objeto relacionado")
    related_url = models.CharField(max_length=500, null=True, blank=True, verbose_name="URL relacionada")
    
    # Estado da notificação
    is_read = models.BooleanField(default=False, verbose_name="Lida")
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    # Cada notificação nova (também em bulk_create) vira push no app — api_mobile/push.py
    objects = AvisaOCelularManager()
    
    class Meta:
        verbose_name = "Notificação"
        verbose_name_plural = "Notificações"
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.user.full_name} - {self.title}"

    def save(self, *args, **kwargs):
        # Tipo que a pessoa desligou em /notifications/my/ não nasce (22/12/2026) — notifications.silenciar
        if self._state.adding and self.pk is None:
            from notifications.silenciar import deve_silenciar_obj
            if deve_silenciar_obj(self):
                return
        super().save(*args, **kwargs)
    
    def mark_as_read(self):
        """Marca a notificação como lida"""
        from django.utils import timezone
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save()


class NotificationMixin:
    """Mixin para adicionar funcionalidades de notificação aos models"""
    
    @staticmethod
    def create_notification(user, title, message, notification_type, related_object_id=None, related_url=None):
        """Cria uma nova notificação para um usuário"""
        return Notification.objects.create(
            user=user,
            title=title,
            message=message,
            notification_type=notification_type,
            related_object_id=related_object_id,
            related_url=related_url
        )
    
    @staticmethod
    def create_notifications_for_users(users, title, message, notification_type, related_object_id=None, related_url=None):
        """Cria notificações em massa para uma lista de usuários"""
        notifications = []
        for user in users:
            notifications.append(
                Notification(
                    user=user,
                    title=title,
                    message=message,
                    notification_type=notification_type,
                    related_object_id=related_object_id,
                    related_url=related_url
                )
            )
        return Notification.objects.bulk_create(notifications)


# ===== CHECKLIST MODELS =====
class ChecklistTemplate(models.Model):
    """Template de checklist padrão que será aplicado diariamente"""
    title = models.CharField(max_length=200, verbose_name="Título")
    description = models.TextField(blank=True, verbose_name="Descrição")
    is_default_daily = models.BooleanField(default=False, verbose_name="Checklist Padrão Diário")
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='created_checklist_templates')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    # Novos campos para status personalizados
    use_custom_statuses = models.BooleanField(default=False, verbose_name="Usar Status Personalizados")
    custom_statuses = models.JSONField(default=list, blank=True, verbose_name="Status Personalizados",
                                       help_text="Lista de status customizados: [{'label': 'Nome', 'icon': 'fas fa-star', 'color': 'blue'}]")
    
    class Meta:
        verbose_name = "Template de Checklist"
        verbose_name_plural = "Templates de Checklist"
        ordering = ['title']
    
    def __str__(self):
        return self.title
    
    def get_status_options(self):
        """Retorna as opções de status (padrão ou personalizadas)"""
        if self.use_custom_statuses and self.custom_statuses:
            return self.custom_statuses
        else:
            # Status padrão
            return [
                {'value': 'PENDING', 'label': 'Pendente', 'icon': 'fas fa-clock', 'color': 'yellow'},
                {'value': 'DOING', 'label': 'Fazendo', 'icon': 'fas fa-play', 'color': 'blue'},
                {'value': 'DONE', 'label': 'Concluído', 'icon': 'fas fa-check', 'color': 'green'},
            ]


class ChecklistTemplateItem(models.Model):
    """Itens do template de checklist"""
    template = models.ForeignKey(ChecklistTemplate, on_delete=models.CASCADE, related_name='items')
    title = models.CharField(max_length=200, verbose_name="Título")
    description = models.TextField(blank=True, verbose_name="Descrição")
    order = models.IntegerField(default=0, verbose_name="Ordem")
    is_required = models.BooleanField(default=True, verbose_name="Obrigatório")
    
    class Meta:
        verbose_name = "Item do Template"
        verbose_name_plural = "Itens do Template"
        ordering = ['order', 'title']
    
    def __str__(self):
        return f"{self.template.title} - {self.title}"


class DailyChecklist(models.Model):
    """Checklist diário para um usuário específico"""
    
    REPEAT_TYPE_CHOICES = [
        ('NONE', 'Não repetir'),
        ('DAILY', 'Todos os dias'),
        ('WEEKDAYS', '30 dias (exceto finais de semana)'),
        ('CUSTOM_DAYS', 'Dias específicos'),
    ]
    
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='daily_checklists')
    template = models.ForeignKey(ChecklistTemplate, on_delete=models.CASCADE, related_name='daily_checklists', verbose_name="Template", null=True, blank=True)
    date = models.DateField(verbose_name="Data")
    title = models.CharField(max_length=200, verbose_name="Título")
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='created_checklists')
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Concluído em")
    repeat_daily = models.BooleanField(default=False, verbose_name="Repetir todos os dias")
    
    # Novos campos para recorrência
    repeat_type = models.CharField(max_length=20, choices=REPEAT_TYPE_CHOICES, default='NONE', verbose_name="Tipo de Repetição")
    repeat_days = models.JSONField(default=list, blank=True, verbose_name="Dias da Semana", help_text="Lista de dias: 0=Segunda, 1=Terça, ..., 6=Domingo")
    repeat_end_date = models.DateField(null=True, blank=True, verbose_name="Data Final da Repetição")
    is_recurring_instance = models.BooleanField(default=False, verbose_name="Instância de Recorrência")
    parent_checklist = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='recurring_instances')
    
    class Meta:
        verbose_name = "Checklist Diário"
        verbose_name_plural = "Checklists Diários"
        unique_together = ['user', 'title', 'date']
        ordering = ['-date', '-created_at']
    
    def __str__(self):
        template_title = self.template.title if self.template else self.title
        return f"{self.user.get_full_name() or self.user.username} - {template_title} ({self.date})"
    
    def get_completion_percentage(self):
        """Calcula a porcentagem de conclusão do checklist"""
        # Excluir itens "Não se aplica" do cálculo
        applicable_items = self.items.filter(is_not_applicable=False)
        total_items = applicable_items.count()
        
        if total_items == 0:
            return 0
        
        completed_items = applicable_items.filter(status='DONE').count()
        return round((completed_items / total_items) * 100)
    
    def is_fully_completed(self):
        """Verifica se todos os itens obrigatórios foram concluídos"""
        # Considerar apenas itens obrigatórios que se aplicam
        required_items = self.items.filter(is_required=True, is_not_applicable=False)
        completed_required = required_items.filter(status='DONE')
        return required_items.count() == completed_required.count()
    
    def mark_as_completed(self):
        """Marca o checklist como concluído se todos os itens obrigatórios estiverem feitos"""
        if self.is_fully_completed() and not self.completed_at:
            self.completed_at = timezone.now()
            self.save()


class ChecklistItem(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pendente'),
        ('DOING', 'Fazendo'),
        ('DONE', 'Feito'),
        ('NOT_APPLICABLE', 'Não se aplica'),
    ]
    
    checklist = models.ForeignKey(DailyChecklist, on_delete=models.CASCADE, related_name='items')
    title = models.CharField(max_length=200, verbose_name="Título")
    description = models.TextField(blank=True, verbose_name="Descrição")
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='PENDING', verbose_name="Status")
    custom_status = models.CharField(max_length=100, blank=True, verbose_name="Status Personalizado",
                                    help_text="Para templates com status personalizados")
    is_not_applicable = models.BooleanField(default=False, verbose_name="Não se aplica")
    is_required = models.BooleanField(default=True, verbose_name="Obrigatório")
    order = models.IntegerField(default=0, verbose_name="Ordem")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Concluído em")
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Item do Checklist"
        verbose_name_plural = "Itens do Checklist"
        ordering = ['order', 'title']
    
    def __str__(self):
        return f"{self.checklist.user.full_name} - {self.title} ({self.status})"
    
    def save(self, *args, **kwargs):
        # Atualizar timestamp quando marcado como concluído
        if self.status == 'DONE' and not self.completed_at:
            self.completed_at = timezone.now()
        elif self.status != 'DONE':
            self.completed_at = None
        
        super().save(*args, **kwargs)
        
        # Verificar se o checklist pai pode ser marcado como concluído
        self.checklist.mark_as_completed()


def upload_checklist_item_evidence(instance, filename):
    """Função para definir o caminho de upload das evidências dos itens de checklist"""
    import os
    from datetime import datetime
    ext = filename.split('.')[-1]
    new_filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{instance.item.id}.{ext}"
    return os.path.join('checklist_item_evidences', str(instance.item.checklist.id), new_filename)


class ChecklistItemEvidence(models.Model):
    """Modelo para armazenar evidências (imagens, vídeos, documentos) dos itens de checklist"""
    EVIDENCE_TYPE_CHOICES = [
        ('image', 'Imagem'),
        ('video', 'Vídeo'),
        ('document', 'Documento'),
    ]
    
    item = models.ForeignKey(ChecklistItem, on_delete=models.CASCADE, related_name='evidences')
    evidence_type = models.CharField(max_length=20, choices=EVIDENCE_TYPE_CHOICES, verbose_name="Tipo de Evidência")
    file = models.FileField(
        upload_to=upload_checklist_item_evidence,
        storage=get_media_storage(),
        verbose_name="Arquivo"
    )
    original_filename = models.CharField(max_length=255, blank=True, verbose_name="Nome Original do Arquivo")
    uploaded_by = models.ForeignKey(
        User, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='checklist_item_evidences',
        verbose_name="Enviado por"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="Enviado em")
    order = models.IntegerField(default=0, verbose_name="Ordem")
    
    class Meta:
        verbose_name = "Evidência do Item de Checklist"
        verbose_name_plural = "Evidências dos Itens de Checklist"
        ordering = ['order', '-uploaded_at']
    
    def __str__(self):
        return f"Evidência ({self.evidence_type}) - {self.item.title}"
    
    def get_file_icon(self):
        """Retorna o ícone FontAwesome apropriado para o tipo de arquivo"""
        if self.evidence_type == 'image':
            return 'fa-file-image text-purple-500'
        elif self.evidence_type == 'video':
            return 'fa-file-video text-indigo-500'
        else:
            # Determinar ícone pelo nome do arquivo
            if self.original_filename:
                filename_lower = self.original_filename.lower()
                if filename_lower.endswith('.pdf'):
                    return 'fa-file-pdf text-red-500'
                elif filename_lower.endswith(('.doc', '.docx')):
                    return 'fa-file-word text-blue-600'
                elif filename_lower.endswith(('.xls', '.xlsx')):
                    return 'fa-file-excel text-green-600'
                elif filename_lower.endswith(('.ppt', '.pptx')):
                    return 'fa-file-powerpoint text-orange-500'
                elif filename_lower.endswith(('.zip', '.rar', '.7z')):
                    return 'fa-file-archive text-yellow-600'
                elif filename_lower.endswith('.txt'):
                    return 'fa-file-alt text-gray-500'
            return 'fa-file text-gray-500'


# ===== ATIVIDADES MODELS =====
class TaskActivity(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pendente'),
        ('DOING', 'Fazendo'),
        ('DONE', 'Feito'),
    ]
    
    PRIORITY_CHOICES = [
        ('LOW', 'Baixa'),
        ('MEDIUM', 'Média'),
        ('HIGH', 'Alta'),
        ('URGENT', 'Urgente'),
    ]
    
    title = models.CharField(max_length=200, verbose_name="Título")
    description = models.TextField(verbose_name="Descrição")
    assigned_to = models.ForeignKey(User, on_delete=models.CASCADE, related_name='task_activities')
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='created_task_activities')
    
    # Categoria para organização no Kanban
    category = models.ForeignKey(
        'TaskCategory',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tasks',
        verbose_name="Categoria"
    )
    
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default='MEDIUM', verbose_name="Prioridade")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING', verbose_name="Status")
    
    due_date = models.DateTimeField(null=True, blank=True, verbose_name="Prazo")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Concluído em")
    
    # Campos opcionais
    estimated_hours = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name="Horas Estimadas")
    actual_hours = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name="Horas Reais")
    
    class Meta:
        verbose_name = "Tarefa"
        verbose_name_plural = "Tarefas"
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['assigned_to', 'status']),
            models.Index(fields=['due_date', 'status']),
            models.Index(fields=['created_by', 'created_at']),
        ]
    
    def __str__(self):
        return f"{self.title} - {self.assigned_to.full_name}"
    
    def save(self, *args, **kwargs):
        # Atualizar timestamp quando marcado como concluído
        if self.status == 'DONE' and not self.completed_at:
            self.completed_at = timezone.now()
        elif self.status != 'DONE':
            self.completed_at = None
        
        super().save(*args, **kwargs)
    
    @property
    def is_overdue(self):
        """Verifica se a atividade está em atraso"""
        if self.status == 'DONE':
            return False
        if self.due_date is None:
            return False
        return timezone.now() > self.due_date
    
    @property
    def priority_color(self):
        """Retorna a cor baseada na prioridade"""
        colors = {
            'LOW': 'green',
            'MEDIUM': 'yellow',
            'HIGH': 'orange',
            'URGENT': 'red',
        }
        return colors.get(self.priority, 'gray')
    
    def can_be_managed_by(self, user):
        """Verifica se o usuário pode gerenciar esta atividade"""
        # O criador pode gerenciar
        if user == self.created_by:
            return True
        
        # Superadmin pode gerenciar tudo
        if user.hierarchy == 'SUPERADMIN':
            return True
            
        # Supervisores podem gerenciar atividades dos seus setores
        if user.hierarchy in ['SUPERVISOR', 'ADMINISTRATIVO']:
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            assigned_sectors = list(self.assigned_to.sectors.all())
            if self.assigned_to.sector:
                assigned_sectors.append(self.assigned_to.sector)
            return bool(set(user_sectors) & set(assigned_sectors))
        
        return False


class TaskMessage(models.Model):
    """Modelo para mensagens/chat das tarefas"""
    
    task = models.ForeignKey(
        TaskActivity,
        on_delete=models.CASCADE,
        related_name='messages',
        verbose_name="Tarefa"
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        verbose_name="Usuário"
    )
    message = models.TextField(verbose_name="Mensagem")
    
    # Tipo da mensagem
    MESSAGE_TYPES = [
        ('MESSAGE', 'Mensagem'),
        ('STATUS_UPDATE', 'Atualização de Status'),
        ('SYSTEM', 'Sistema'),
    ]
    message_type = models.CharField(
        max_length=20,
        choices=MESSAGE_TYPES,
        default='MESSAGE',
        verbose_name="Tipo da Mensagem"
    )
    
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False, verbose_name="Lida")
    
    class Meta:
        verbose_name = "Mensagem da Tarefa"
        verbose_name_plural = "Mensagens das Tarefas"
        ordering = ['created_at']
    
    def __str__(self):
        return f"{self.task.title} - {self.user.full_name}: {self.message[:50]}"


def upload_task_attachment(instance, filename):
    """Define o caminho de upload para anexos de tarefas"""
    import os
    from datetime import datetime
    
    # Pegar extensão do arquivo
    ext = filename.split('.')[-1]
    # Criar nome único baseado em timestamp
    new_filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{instance.task.id}.{ext}"
    
    return os.path.join('task_attachments', str(instance.task.id), new_filename)


class TaskAttachment(models.Model):
    """Modelo para anexos das tarefas"""
    
    task = models.ForeignKey(
        TaskActivity,
        on_delete=models.CASCADE,
        related_name='attachments',
        verbose_name="Tarefa"
    )
    file = models.FileField(
        upload_to=upload_task_attachment,
        verbose_name="Arquivo",
        storage=get_media_storage()
    )
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        verbose_name="Enviado por"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="Enviado em")
    file_name = models.CharField(max_length=255, verbose_name="Nome do Arquivo")
    file_size = models.BigIntegerField(verbose_name="Tamanho do Arquivo (bytes)")
    
    class Meta:
        verbose_name = "Anexo da Tarefa"
        verbose_name_plural = "Anexos das Tarefas"
        ordering = ['-uploaded_at']
    
    def __str__(self):
        return f"{self.task.title} - {self.file_name}"
    
    def save(self, *args, **kwargs):
        if self.file and not self.file_name:
            self.file_name = self.file.name
        if self.file and not self.file_size:
            self.file_size = self.file.size
        super().save(*args, **kwargs)
    
    @property
    def file_extension(self):
        """Retorna a extensão do arquivo"""
        return self.file_name.split('.')[-1].lower() if self.file_name else ''
    
    @property
    def is_image(self):
        """Verifica se o arquivo é uma imagem"""
        image_extensions = ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'svg']
        return self.file_extension in image_extensions
    
    @property
    def is_video(self):
        """Verifica se o arquivo é um vídeo"""
        video_extensions = ['mp4', 'avi', 'mov', 'wmv', 'flv', 'webm', 'mkv']
        return self.file_extension in video_extensions
    
    @property
    def is_document(self):
        """Verifica se o arquivo é um documento"""
        doc_extensions = ['pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'txt', 'csv']
        return self.file_extension in doc_extensions
    
    @property
    def file_size_formatted(self):
        """Retorna o tamanho do arquivo formatado"""
        size = self.file_size
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024.0:
                return f"{size:.2f} {unit}"
            size /= 1024.0
        return f"{size:.2f} TB"


class TaskSubtask(models.Model):
    """Subtarefas/checklist items para tarefas"""
    
    task = models.ForeignKey(
        TaskActivity,
        on_delete=models.CASCADE,
        related_name='subtasks',
        verbose_name="Tarefa Principal"
    )
    title = models.CharField(max_length=255, verbose_name="Descrição da Subtarefa")
    is_completed = models.BooleanField(default=False, verbose_name="Concluída")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Concluída em")
    completed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='completed_subtasks',
        verbose_name="Concluída por"
    )
    order = models.PositiveIntegerField(default=0, verbose_name="Ordem")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='created_subtasks',
        verbose_name="Criada por"
    )
    
    class Meta:
        verbose_name = "Subtarefa"
        verbose_name_plural = "Subtarefas"
        ordering = ['order', 'created_at']
    
    def __str__(self):
        status = "✓" if self.is_completed else "○"
        return f"{status} {self.title}"
    
    def mark_completed(self, user):
        """Marca a subtarefa como concluída"""
        self.is_completed = True
        self.completed_at = timezone.now()
        self.completed_by = user
        self.save()
    
    def mark_incomplete(self):
        """Desmarca a subtarefa como concluída"""
        self.is_completed = False
        self.completed_at = None
        self.completed_by = None
        self.save()


class TaskCategory(models.Model):
    """Categorias para organização das tarefas em Kanban"""
    
    name = models.CharField(max_length=100, verbose_name="Nome da Categoria")
    description = models.TextField(blank=True, verbose_name="Descrição")
    color = models.CharField(
        max_length=20,
        default="blue",
        verbose_name="Cor",
        help_text="Cor para exibição no Kanban"
    )
    icon = models.CharField(
        max_length=50,
        default="fas fa-tag",
        verbose_name="Ícone Font Awesome"
    )
    
    # Permissões por setor
    sectors = models.ManyToManyField(
        'users.Sector',
        blank=True,
        verbose_name="Setores que podem usar esta categoria"
    )
    
    is_active = models.BooleanField(default=True, verbose_name="Ativa")
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "Categoria de Tarefa"
        verbose_name_plural = "Categorias de Tarefas"
        ordering = ['name']
    
    def __str__(self):
        return self.name
    
    def can_be_viewed_by(self, user):
        """Verifica se o usuário pode visualizar esta atividade"""
        # A pessoa designada pode ver
        if user == self.assigned_to:
            return True
        
        # Se pode gerenciar, pode visualizar
        return self.can_be_managed_by(user)


# ===== CHECKLIST ADMINISTRATIVO MODELS =====
class AdminChecklistTemplate(models.Model):
    """Template de tarefa para checklist administrativo"""
    
    title = models.CharField(max_length=200, verbose_name="Título da Tarefa")
    description = models.TextField(verbose_name="Descrição")
    sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.CASCADE,
        related_name='admin_checklist_templates',
        verbose_name="Setor Responsável"
    )
    
    # Configurações de prioridade e tempo
    priority = models.CharField(
        max_length=20,
        choices=[
            ('LOW', 'Baixa'),
            ('MEDIUM', 'Média'),
            ('HIGH', 'Alta'),
            ('URGENT', 'Urgente'),
        ],
        default='MEDIUM',
        verbose_name="Prioridade"
    )
    
    estimated_time_minutes = models.PositiveIntegerField(
        default=30,
        verbose_name="Tempo Estimado (minutos)"
    )
    
    # Instruções detalhadas
    instructions = models.TextField(
        blank=True,
        null=True,
        verbose_name="Instruções de Execução",
        help_text="Instruções detalhadas sobre como executar esta tarefa"
    )
    
    # Configurações de recorrência
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    requires_approval = models.BooleanField(default=True, verbose_name="Requer Aprovação")
    
    # Metadados
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='created_admin_templates',
        verbose_name="Criado por"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Template de Checklist Administrativo"
        verbose_name_plural = "Templates de Checklist Administrativo"
        ordering = ['sector__name', 'title']
    
    def __str__(self):
        return f"{self.sector.name} - {self.title}"


class AdminChecklistSectorTask(models.Model):
    """Tarefa específica adicionada por um setor para ser incluída no checklist administrativo"""
    
    title = models.CharField(max_length=200, verbose_name="Título da Tarefa")
    description = models.TextField(verbose_name="Descrição")
    sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.CASCADE,
        related_name='admin_sector_tasks',
        verbose_name="Setor que Criou"
    )
    priority = models.CharField(
        max_length=20,
        choices=[
            ('LOW', 'Baixa'),
            ('MEDIUM', 'Média'),
            ('HIGH', 'Alta'),
            ('URGENT', 'Urgente'),
        ],
        default='MEDIUM',
        verbose_name="Prioridade"
    )
    estimated_time_minutes = models.PositiveIntegerField(
        default=30,
        verbose_name="Tempo Estimado (minutos)"
    )
    instructions = models.TextField(
        blank=True,
        verbose_name="Instruções de Execução"
    )
    date_requested = models.DateField(verbose_name="Data Solicitada")
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='sector_admin_tasks',
        verbose_name="Criado por"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_approved = models.BooleanField(default=False, verbose_name="Aprovado pelo Superadmin")
    approved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_sector_tasks',
        verbose_name="Aprovado por"
    )
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name="Aprovado em")
    
    class Meta:
        verbose_name = "Tarefa de Setor - Checklist ADM"
        verbose_name_plural = "Tarefas de Setor - Checklist ADM"
        ordering = ['-created_at', 'priority']
    
    def __str__(self):
        return f"{self.sector.name} - {self.title} ({self.date_requested})"


class DailyAdminChecklist(models.Model):
    """Checklist administrativo diário - instância consolidada de todas as tarefas"""
    
    date = models.DateField(verbose_name="Data")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='created_daily_admin_checklists',
        verbose_name="Criado por"
    )
    
    # Status geral do checklist
    is_completed = models.BooleanField(default=False, verbose_name="Completado")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Completado em")
    
    class Meta:
        verbose_name = "Checklist Administrativo Diário"
        verbose_name_plural = "Checklists Administrativos Diários"
        unique_together = ['date']
        ordering = ['-date']
    
    def __str__(self):
        return f"Checklist Administrativo - {self.date}"
    
    def get_completion_stats(self):
        """Retorna estatísticas de conclusão"""
        tasks = self.tasks.all()
        total_tasks = tasks.count()
        completed_tasks = tasks.filter(status='COMPLETED').count()
        approved_tasks = tasks.filter(status='APPROVED').count()
        rejected_tasks = tasks.filter(status='REJECTED').count()
        
        return {
            'total': total_tasks,
            'completed': completed_tasks,
            'approved': approved_tasks,
            'rejected': rejected_tasks,
            'pending': total_tasks - completed_tasks,
            'completion_percentage': round((completed_tasks / total_tasks) * 100) if total_tasks > 0 else 0,
            'approval_percentage': round((approved_tasks / total_tasks) * 100) if total_tasks > 0 else 0,
        }
    
    def get_sector_stats(self):
        """Retorna estatísticas por setor"""
        from django.db.models import Count, Q
        
        sector_stats = {}
        sectors = self.tasks.values_list('template__sector', flat=True).distinct()
        
        for sector_id in sectors:
            if sector_id:
                from users.models import Sector
                sector = Sector.objects.get(id=sector_id)
                sector_tasks = self.tasks.filter(template__sector=sector)
                
                total = sector_tasks.count()
                completed = sector_tasks.filter(status='COMPLETED').count()
                approved = sector_tasks.filter(status='APPROVED').count()
                rejected = sector_tasks.filter(status='REJECTED').count()
                
                sector_stats[sector.name] = {
                    'sector_id': sector.id,
                    'total': total,
                    'completed': completed,
                    'approved': approved,
                    'rejected': rejected,
                    'pending': total - completed,
                    'completion_percentage': round((completed / total) * 100) if total > 0 else 0,
                    'approval_percentage': round((approved / total) * 100) if total > 0 else 0,
                }
        
        return sector_stats


class AdminChecklistTask(models.Model):
    """Tarefa individual do checklist administrativo diário"""
    
    STATUS_CHOICES = [
        ('PENDING', 'Pendente'),
        ('IN_PROGRESS', 'Em Andamento'),
        ('COMPLETED', 'Concluída'),
        ('APPROVED', 'Aprovada'),
        ('REJECTED', 'Rejeitada'),
    ]
    
    checklist = models.ForeignKey(
        DailyAdminChecklist,
        on_delete=models.CASCADE,
        related_name='tasks',
        verbose_name="Checklist"
    )
    template = models.ForeignKey(
        AdminChecklistTemplate,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='daily_tasks',
        verbose_name="Template"
    )
    
    # Para tarefas criadas por setores específicos
    sector_task = models.ForeignKey(
        AdminChecklistSectorTask,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='daily_tasks',
        verbose_name="Tarefa do Setor"
    )
    
    # Título e descrição (para tarefas avulsas ou copiadas de sector_task)
    title = models.CharField(max_length=200, blank=True, verbose_name="Título")
    description = models.TextField(blank=True, verbose_name="Descrição")
    instructions = models.TextField(blank=True, verbose_name="Instruções")
    
    # Atribuição e responsabilidade
    assigned_to = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_admin_tasks',
        verbose_name="Atribuído para"
    )
    
    # Status e controle
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='PENDING',
        verbose_name="Status"
    )
    
    # Timestamps de execução
    started_at = models.DateTimeField(null=True, blank=True, verbose_name="Iniciado em")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Concluído em")
    
    # Aprovação/Rejeição
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_admin_tasks',
        verbose_name="Revisado por"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name="Revisado em")
    review_notes = models.TextField(blank=True, verbose_name="Notas da Revisão")
    
    # Observações da execução
    execution_notes = models.TextField(blank=True, verbose_name="Observações da Execução")
    
    class Meta:
        verbose_name = "Tarefa do Checklist Administrativo"
        verbose_name_plural = "Tarefas do Checklist Administrativo"
        ordering = ['checklist__date', 'title']
    
    def __str__(self):
        task_title = self.title or (self.template.title if self.template else self.sector_task.title if self.sector_task else "Tarefa sem título")
        return f"{self.checklist.date} - {task_title} ({self.get_status_display()})"
    
    def get_task_title(self):
        """Retorna o título da tarefa"""
        return self.title or (self.template.title if self.template else self.sector_task.title if self.sector_task else "Tarefa sem título")
    
    def get_task_description(self):
        """Retorna a descrição da tarefa"""
        return self.description or (self.template.description if self.template else self.sector_task.description if self.sector_task else "")
    
    def get_task_instructions(self):
        """Retorna as instruções da tarefa"""
        return self.instructions or (self.template.instructions if self.template else self.sector_task.instructions if self.sector_task else "")
    
    def get_task_sector(self):
        """Retorna o setor da tarefa"""
        return (self.template.sector if self.template else self.sector_task.sector if self.sector_task else None)
    
    def can_be_executed_by(self, user):
        """Verifica se o usuário pode executar esta tarefa"""
        # Se atribuído especificamente
        if self.assigned_to:
            return user == self.assigned_to
        
        # Superadmin pode executar qualquer tarefa
        if user.hierarchy == 'SUPERADMIN':
            return True
        
        # Qualquer usuário do setor pode executar
        task_sector = self.get_task_sector()
        if task_sector:
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            return task_sector in user_sectors
        
        return False
    
    def can_be_reviewed_by(self, user):
        """Verifica se o usuário pode aprovar/reprovar esta tarefa"""
        # Superadmin pode revisar tudo
        if user.hierarchy == 'SUPERADMIN':
            return True
        
        # Supervisores e administrativos do setor podem revisar
        if user.hierarchy in ['SUPERVISOR', 'ADMINISTRATIVO']:
            user_sectors = list(user.sectors.all())
            if user.sector:
                user_sectors.append(user.sector)
            return self.template.sector in user_sectors
        
        return False
    
    def mark_completed(self, user, notes=''):
        """Marca a tarefa como concluída"""
        if self.can_be_executed_by(user):
            self.status = 'COMPLETED'
            self.completed_at = timezone.now()
            self.execution_notes = notes
            if not self.assigned_to:
                self.assigned_to = user
            if not self.started_at:
                self.started_at = self.completed_at
            self.save()
            return True
        return False
    
    def approve(self, user, notes=''):
        """Aprova a tarefa"""
        if self.can_be_reviewed_by(user) and self.status == 'COMPLETED':
            self.status = 'APPROVED'
            self.reviewed_by = user
            self.reviewed_at = timezone.now()
            self.review_notes = notes
            self.save()
            return True
        return False
    
    def reject(self, user, notes=''):
        """Rejeita a tarefa (volta para pendente)"""
        if self.can_be_reviewed_by(user) and self.status == 'COMPLETED':
            self.status = 'PENDING'
            self.reviewed_by = user
            self.reviewed_at = timezone.now()
            self.review_notes = notes
            # Limpar dados de conclusão
            self.completed_at = None
            self.execution_notes = ''
            self.save()
            return True
        return False


class AdminChecklistAssignment(models.Model):
    """Atribuições específicas de tarefas para usuários"""
    
    task_template = models.ForeignKey(
        AdminChecklistTemplate,
        on_delete=models.CASCADE,
        related_name='assignments',
        verbose_name="Template da Tarefa"
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='admin_task_assignments',
        verbose_name="Usuário"
    )
    
    # Configurações da atribuição
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    assigned_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='made_admin_assignments',
        verbose_name="Atribuído por"
    )
    assigned_at = models.DateTimeField(auto_now_add=True)
    
    # Observações
    notes = models.TextField(blank=True, verbose_name="Observações")
    
    class Meta:
        verbose_name = "Atribuição de Tarefa Administrativa"
        verbose_name_plural = "Atribuições de Tarefas Administrativas"
        unique_together = ['task_template', 'user']
        ordering = ['task_template__sector__name', 'task_template__title']
    
    def __str__(self):
        return f"{self.task_template.title} → {self.user.get_full_name()}"


class TarefaDiaria(models.Model):
    """Carimbo das tarefas que rodam uma vez por dia sem cron (ver core/agendador_diario.py).

    A primeira requisição depois do horário "ganha" o dia com um UPDATE
    condicional neste registro; só esse worker executa a tarefa.
    """
    chave = models.CharField(max_length=60, unique=True)
    descricao = models.CharField(max_length=150, blank=True)
    ultima_execucao = models.DateTimeField(null=True, blank=True, help_text='Quando o dia foi reservado.')
    ultimo_fim = models.DateTimeField(null=True, blank=True)
    sucesso = models.BooleanField(null=True, blank=True)
    detalhe = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Tarefa diária'
        verbose_name_plural = 'Tarefas diárias'

    def __str__(self):
        return self.descricao or self.chave


class AcessoPagina(models.Model):
    """Cada página aberta e cada envio (POST/PUT/DELETE) de quem está logado — 24/11/2026.

    Grava ``core.rastro_middleware.RegistroDeAcessosMiddleware``. É o que faltava para o
    histórico mostrar "tudo o que a pessoa acessou": o SystemLog só tem as ações que o
    código registra à mão, e o log do gunicorn não diz quem é o usuário. Chamadas
    automáticas de fundo (fetch/polling) ficam de fora; o corpo do POST nunca é guardado.
    Some sozinho depois de ``ACESSOS_DIAS_GUARDADOS`` dias (tarefa diária ``core_limpar_acessos``).
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='acessos_pagina', verbose_name='Usuário')
    criado_em = models.DateTimeField(default=timezone.now, verbose_name='Quando')
    metodo = models.CharField(max_length=8, verbose_name='Método')
    caminho = models.CharField(max_length=500, verbose_name='Endereço')
    consulta = models.CharField(max_length=500, blank=True, default='', verbose_name='Parâmetros')
    rota = models.CharField(max_length=150, blank=True, default='', verbose_name='Rota')
    status = models.PositiveSmallIntegerField(null=True, blank=True)
    duracao_ms = models.PositiveIntegerField(null=True, blank=True, verbose_name='Tempo (ms)')
    ip = models.GenericIPAddressField(null=True, blank=True, verbose_name='IP')
    navegador = models.CharField(max_length=300, blank=True, default='', verbose_name='Navegador')

    class Meta:
        verbose_name = 'Acesso a página'
        verbose_name_plural = 'Acessos a páginas'
        indexes = [models.Index(fields=['user', 'criado_em']), models.Index(fields=['criado_em'])]

    def __str__(self):
        return f'{self.metodo} {self.caminho}'
