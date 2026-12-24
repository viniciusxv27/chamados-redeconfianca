from django.db import models
from django.conf import settings
from django.utils import timezone
from projects.models import Activity


def get_media_storage():
    """Return media storage backend"""
    if getattr(settings, 'USE_S3', False):
        from core.storage import MediaStorage
        return MediaStorage()
    return None


class TaskChat(models.Model):
    """Chat de uma tarefa específica"""
    activity = models.OneToOneField(
        Activity,
        on_delete=models.CASCADE,
        related_name='chat'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Chat da Tarefa"
        verbose_name_plural = "Chats das Tarefas"

    def __str__(self):
        return f"Chat: {self.activity.name}"


class TaskChatMessage(models.Model):
    """Mensagem do chat de uma tarefa"""
    chat = models.ForeignKey(
        TaskChat,
        on_delete=models.CASCADE,
        related_name='messages'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='task_chat_messages'
    )
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Mensagem do Chat"
        verbose_name_plural = "Mensagens do Chat"
        ordering = ['created_at']

    def __str__(self):
        return f"{self.user.get_full_name()}: {self.message[:50]}..."


import uuid
import random
import string

def generate_protocol():
    """Gera um protocolo único no formato: YYYYMMDD-XXXXX"""
    from datetime import datetime
    date_part = datetime.now().strftime('%Y%m%d')
    random_part = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5))
    return f"{date_part}-{random_part}"


class SupportChat(models.Model):
    """Chat de suporte geral da plataforma"""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='support_chats'
    )
    title = models.CharField(max_length=200, verbose_name="Título")
    protocol = models.CharField(
        max_length=20, 
        unique=True, 
        verbose_name="Protocolo",
        blank=True
    )
    status = models.CharField(
        max_length=20,
        choices=[
            ('AGUARDANDO', 'Aguardando na Fila'),
            ('ABERTO', 'Aberto'),
            ('EM_ANDAMENTO', 'Em Andamento'),
            ('FECHADO', 'Fechado'),
        ],
        default='AGUARDANDO'
    )
    priority = models.CharField(
        max_length=20,
        choices=[
            ('BAIXA', 'Baixa'),
            ('MEDIA', 'Média'),
            ('ALTA', 'Alta'),
            ('URGENTE', 'Urgente'),
        ],
        default='MEDIA'
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_support_chats',
        verbose_name="Atribuído para"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    customer_cpf = models.CharField(
        max_length=11,
        blank=True,
        verbose_name="CPF do Cliente",
        help_text="CPF informado na abertura do ticket quando a categoria exigir"
    )

    class Meta:
        verbose_name = "Chat de Suporte"
        verbose_name_plural = "Chats de Suporte"
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.protocol:
            self.protocol = generate_protocol()
            # Garantir unicidade
            while SupportChat.objects.filter(protocol=self.protocol).exists():
                self.protocol = generate_protocol()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.protocol}] {self.title} - {self.user.get_full_name()}"

    def close_chat(self):
        self.status = 'FECHADO'
        self.closed_at = timezone.now()
    
    def get_queue_position(self):
        """Retorna a posição na fila do setor"""
        if self.status not in ['AGUARDANDO', 'ABERTO']:
            return None
        if not self.sector:
            return None
        
        # Contar quantos chats do mesmo setor estão na fila antes deste
        position = SupportChat.objects.filter(
            sector=self.sector,
            status__in=['AGUARDANDO', 'ABERTO'],
            created_at__lt=self.created_at
        ).count() + 1
        return position
        self.save()


class SupportChatMessage(models.Model):
    """Mensagem do chat de suporte"""
    chat = models.ForeignKey(
        SupportChat,
        on_delete=models.CASCADE,
        related_name='messages'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='support_chat_messages'
    )
    message = models.TextField()
    is_internal = models.BooleanField(
        default=False,
        verbose_name="Mensagem interna (apenas para equipe de suporte)"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Mensagem do Suporte"
        verbose_name_plural = "Mensagens do Suporte"
        ordering = ['created_at']

    def __str__(self):
        return f"{self.user.get_full_name()}: {self.message[:50]}..."


class SupportAgent(models.Model):
    """Agentes de suporte autorizados"""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='support_agent'
    )
    sectors = models.ManyToManyField(
        'users.Sector',
        related_name='support_agents',
        blank=True,
        verbose_name="Setores atendidos"
    )
    is_active = models.BooleanField(default=True)
    can_assign_tickets = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Agente de Suporte"
        verbose_name_plural = "Agentes de Suporte"

    def __str__(self):
        return f"Agente: {self.user.get_full_name()}"


class SupportCategory(models.Model):
    """Categorias de suporte por setor"""
    name = models.CharField(max_length=100, verbose_name="Nome da Categoria")
    sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.CASCADE,
        related_name='support_categories',
        verbose_name="Setor"
    )
    description = models.TextField(blank=True, verbose_name="Descrição")
    default_agents = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='default_support_categories',
        verbose_name="Agentes Padrão",
        help_text="Agentes que serão notificados automaticamente sobre tickets desta categoria"
    )
    request_customer_cpf = models.BooleanField(
        default=False,
        verbose_name="Solicitar CPF",
        help_text="Quando marcado, exige CPF do cliente na abertura do ticket"
    )
    # Aviso no WhatsApp a cada suporte aberto (projects/aviso_grupo.py). db_default: servidores com o código anterior
    # gravam no mesmo banco.
    grupo_whatsapp = models.CharField(max_length=80, blank=True, default='', db_default='',
                                      verbose_name="ID do grupo no WhatsApp (Evolution)")
    avisar_grupo = models.BooleanField(default=False, db_default=False, verbose_name="Avisar o grupo a cada suporte aberto")
    grupo_whatsapp_erro = models.CharField(max_length=300, blank=True, default='', db_default='', editable=False,
                                           verbose_name="Falha do último aviso")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Categoria de Suporte"
        verbose_name_plural = "Categorias de Suporte"
        unique_together = ['name', 'sector']

    def __str__(self):
        return f"{self.sector.name} - {self.name}"


class SupportChatFile(models.Model):
    """Arquivos enviados no chat de suporte"""
    MESSAGE_TYPES = [
        ('IMAGE', 'Imagem'),
        ('VIDEO', 'Vídeo'),
        ('AUDIO', 'Áudio'),
        ('DOCUMENT', 'Documento'),
    ]
    
    chat = models.ForeignKey(
        SupportChat,
        on_delete=models.CASCADE,
        related_name='files'
    )
    message = models.ForeignKey(
        SupportChatMessage,
        on_delete=models.CASCADE,
        related_name='files'
    )
    file = models.FileField(
        upload_to='support_chat_files/%Y/%m/',
        storage=get_media_storage()
    )
    file_type = models.CharField(max_length=20, choices=MESSAGE_TYPES)
    original_name = models.CharField(max_length=255)
    file_size = models.IntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Arquivo do Chat"
        verbose_name_plural = "Arquivos do Chat"

    def __str__(self):
        return f"{self.original_name} - {self.chat.title}"


class SupportChatRating(models.Model):
    """Avaliação do atendimento"""
    RATING_CHOICES = [
        (1, 'Muito Insatisfeito'),
        (2, 'Insatisfeito'),
        (3, 'Neutro'),
        (4, 'Satisfeito'),
        (5, 'Muito Satisfeito'),
    ]
    
    chat = models.OneToOneField(
        SupportChat,
        on_delete=models.CASCADE,
        related_name='rating'
    )
    rating = models.IntegerField(choices=RATING_CHOICES)
    feedback = models.TextField(blank=True, verbose_name="Comentário")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Avaliação do Atendimento"
        verbose_name_plural = "Avaliações do Atendimento"

    def __str__(self):
        return f"Avaliação {self.rating}/5 - {self.chat.title}"


class SupportTransferRequest(models.Model):
    """Solicitação de transferência de produto entre lojas/setores."""

    STATUS_CHOICES = [
        ('AGUARDANDO_RECEBIMENTO', 'Aguardando resposta da loja que irá receber'),
        ('ACEITA', 'Aceita'),
        ('RECUSADA', 'Recusada'),
        ('CANCELADA', 'Cancelada'),
    ]

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='support_transfer_requests_created',
        verbose_name="Criado por",
    )
    sending_sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.PROTECT,
        related_name='outgoing_transfer_requests',
        verbose_name="Loja que irá enviar",
    )
    sending_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='outgoing_transfer_requests',
        verbose_name="Gerente/ADM responsável por enviar",
    )
    receiving_sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.PROTECT,
        related_name='incoming_transfer_requests',
        verbose_name="Loja que irá receber",
    )
    receiving_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='incoming_transfer_requests',
        verbose_name="Gerente/ADM responsável por receber",
    )
    imei = models.CharField(max_length=40, verbose_name="IMEI")
    product_name = models.CharField(max_length=200, verbose_name="Nome do Produto")
    faturamento_87 = models.CharField(
        max_length=60, blank=True, default='', verbose_name="Faturamento 87")
    nf_number = models.CharField(
        max_length=40, blank=True, default='', verbose_name="Número da NF")
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default='AGUARDANDO_RECEBIMENTO',
        verbose_name="Status",
    )
    response_notes = models.TextField(blank=True, verbose_name="Observação da resposta")
    responded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='support_transfer_responses',
        verbose_name="Respondido por",
    )
    responded_at = models.DateTimeField(null=True, blank=True, verbose_name="Respondido em")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Transferência de Suporte"
        verbose_name_plural = "Transferências de Suporte"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.product_name} ({self.imei}) - {self.get_status_display()}"

    @property
    def is_waiting_response(self):
        return self.status == 'AGUARDANDO_RECEBIMENTO'


# Atualizar o modelo SupportChat para incluir setor e categoria
SupportChat.add_to_class('sector', models.ForeignKey(
    'users.Sector',
    on_delete=models.SET_NULL,
    null=True,
    blank=True,
    related_name='support_chats',
    verbose_name="Setor"
))

SupportChat.add_to_class('category', models.ForeignKey(
    SupportCategory,
    on_delete=models.SET_NULL,
    null=True,
    blank=True,
    related_name='support_chats',
    verbose_name="Categoria"
))

# Campos para medir tempo de resposta
SupportChat.add_to_class('store_first_response_at', models.DateTimeField(
    null=True,
    blank=True,
    verbose_name="Primeira resposta da loja"
))

SupportChat.add_to_class('agent_first_response_at', models.DateTimeField(
    null=True,
    blank=True,
    verbose_name="Primeira resposta do agente"
))

SupportChat.add_to_class('started_at', models.DateTimeField(
    null=True,
    blank=True,
    verbose_name="Início do atendimento"
))
