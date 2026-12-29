from django.core.validators import RegexValidator
from django.db import models
from django.conf import settings
import requests
from core.utils import upload_communication_attachment

def get_media_storage():
    """Return media storage backend"""
    if getattr(settings, 'USE_S3', False):
        from core.storage import MediaStorage
        return MediaStorage
    return None


class CommunicationGroup(models.Model):
    name = models.CharField(max_length=100, verbose_name="Nome do Grupo")
    description = models.TextField(blank=True, verbose_name="Descrição")
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='communication_groups',
        verbose_name="Membros"
    )
    can_send = models.BooleanField(default=True, verbose_name="Pode Enviar Comunicados")
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_groups',
        verbose_name="Criado por"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = "Grupo de Comunicação"
        verbose_name_plural = "Grupos de Comunicação"
        ordering = ['name']
    
    def __str__(self):
        return self.name


class CargoDoGrupo(models.Model):
    """Cargo (User.job_title) que põe a pessoa no grupo sozinho — ver communications/cargos.py."""
    grupo = models.ForeignKey(CommunicationGroup, on_delete=models.CASCADE, related_name='cargos')
    cargo = models.CharField(max_length=100, verbose_name="Cargo")

    class Meta:
        verbose_name = "Cargo do grupo"
        verbose_name_plural = "Cargos do grupo"
        unique_together = [('grupo', 'cargo')]
        ordering = ['cargo']

    def __str__(self):
        return f'{self.grupo} ← {self.cargo}'


class MembroPeloCargo(models.Model):
    """Quem entrou no grupo pelo cargo. Só esses saem quando o cargo muda; quem foi posto à mão fica."""
    grupo = models.ForeignKey(CommunicationGroup, on_delete=models.CASCADE, related_name='membros_pelo_cargo')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    cargo = models.CharField(max_length=100, blank=True)
    desde = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('grupo', 'user')]


class Communication(models.Model):
    SENDER_GROUP_CHOICES = [
    ]
    
    title = models.CharField(max_length=200, verbose_name="Título")
    # Cor livre do título, escolhida por quem escreve. Guardada como hex e
    # validada na entrada — o valor vai para dentro de um `style`, então não
    # pode aceitar texto qualquer. Vazio = cor padrão do tema.
    title_color = models.CharField(
        max_length=7, blank=True, default='',
        validators=[RegexValidator(r'^#[0-9A-Fa-f]{6}$',
                                   'Use uma cor no formato #RRGGBB.')],
        verbose_name="Cor do título")
    message = models.TextField(verbose_name="Mensagem")
    image = models.ImageField(upload_to=upload_communication_attachment, storage=get_media_storage(), null=True, blank=True, verbose_name="Imagem")
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='sent_communications',
        verbose_name="Remetente"
    )
    sender_group = models.CharField(
        max_length=20, 
        choices=SENDER_GROUP_CHOICES, 
        null=True, 
        blank=True,
        verbose_name="Grupo Remetente"
    )
    custom_group = models.ForeignKey(
        CommunicationGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Grupo Personalizado"
    )
    recipients = models.ManyToManyField(
        settings.AUTH_USER_MODEL, 
        related_name='received_communications',
        blank=True,
        verbose_name="Destinatários"
    )
    send_to_all = models.BooleanField(default=False, verbose_name="Enviar para Todos")
    is_pinned = models.BooleanField(default=False, verbose_name="Fixar na Dashboard")
    is_popup = models.BooleanField(default=False, verbose_name="Exibir como Pop-up")
    # Só comunicado obrigatório trava o portal no popup de "de acordo". Os
    # demais continuam aceitando o "Estou Ciente", mas não bloqueiam ninguém —
    # antes todo comunicado recente travava, e o aviso importante se perdia no
    # meio de dezenas de avisos triviais.
    obrigatorio = models.BooleanField(
        default=False, verbose_name="Obrigatoriedade",
        help_text='Marcado, o comunicado trava o portal até a pessoa dar o "Estou Ciente".')
    
    # Reaction fields
    liked_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='liked_communications',
        verbose_name="Curtido por"
    )
    viewed_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='viewed_communications',
        verbose_name="Visualizado por"
    )
    
    active_from = models.DateTimeField(null=True, blank=True, verbose_name="Ativo a partir de")
    active_until = models.DateTimeField(null=True, blank=True, verbose_name="Ativo até")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Data de Envio")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última Atualização")
    
    class Meta:
        verbose_name = "Comunicado"
        verbose_name_plural = "Comunicados"
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.title} - {self.sender.full_name}"
    
    @property
    def created_by(self):
        """Alias para sender por compatibilidade"""
        return self.sender

    # Os dois usam images.all(): aproveitam o prefetch_related('images') da home e da lista.
    @property
    def anexos_do_carrossel(self):
        """Imagem, vídeo e PDF — o que aparece no carrossel."""
        return [a for a in self.images.all() if a.no_carrossel]

    @property
    def capa(self):
        """O que aparece no quadradinho da grade: {tipo, arquivo, anexo, varias}, ou None (só o título).

        A primeira imagem; sem imagem, o primeiro vídeo ou PDF. """
        anexos = self.anexos_do_carrossel
        anexo = next((a for a in anexos if a.e_imagem), anexos[0] if anexos else None)
        if anexo is None or (self.image and not anexo.e_imagem):
            return {'tipo': 'imagem', 'arquivo': self.image, 'anexo': None, 'varias': len(anexos) > 0} if self.image else None
        return {'tipo': anexo.tipo, 'arquivo': anexo.image, 'anexo': anexo, 'varias': len(anexos) > 1}

    @property
    def anexos_documentos(self):
        """Word e Excel — só na lista de anexos (não têm como aparecer no carrossel)."""
        return [a for a in self.images.all() if a.e_documento]
    
    def is_active(self):
        """Verifica se o comunicado está ativo no momento"""
        from django.utils import timezone
        now = timezone.now()
        
        if self.active_from and now < self.active_from:
            return False
        if self.active_until and now > self.active_until:
            return False
        return True
    
    def save(self, *args, **kwargs):
        # Se tem imagem, não pode ser pop-up
        if self.image and self.is_popup:
            self.is_popup = False
            
        is_new = self.pk is None
        skip_webhooks = kwargs.pop('skip_webhooks', False)
        super().save(*args, **kwargs)
        
        if not skip_webhooks:
            if is_new:
                self.trigger_notification()
                self.trigger_webhooks('COMMUNICATION_CREATED')
                # Notificação via signals (notifications/signals.py)
                # Não chamar mais diretamente aqui para evitar duplicação
            else:
                self.trigger_webhooks('COMMUNICATION_UPDATED')
    
    def trigger_notification(self):
        """Dispara notificação via webhook para WhatsApp"""
        try:
            # Obter números dos destinatários
            if self.send_to_all:
                from users.models import User
                recipients = User.objects.filter(is_active=True)
            else:
                recipients = self.recipients.all()
            
            phone_numbers = [user.phone for user in recipients if user.phone]
            
            if phone_numbers:
                payload = {
                    'title': self.title,
                    'message': self.message,
                    'sender': self.sender.full_name,
                    'phone_numbers': phone_numbers,
                    'created_at': self.created_at.isoformat()
                }
                
                # URL do webhook para WhatsApp (configurar conforme necessário)
                webhook_url = "https://your-whatsapp-webhook.com/notify"
                requests.post(webhook_url, json=payload, timeout=10)
        except Exception as e:
            # Log do erro (implementar logging posteriormente)
            pass
    
    def trigger_webhooks(self, event_type):
        """Dispara webhooks configurados para eventos de comunicado"""
        try:
            # Importar aqui para evitar dependência circular
            from tickets.models import Webhook
            from core.middleware import log_action
            
            webhooks = Webhook.objects.filter(
                event=event_type,
                is_active=True
            )
            
            log_action(
                user=self.sender,
                action_type='WEBHOOK_TRIGGER',
                description=f'Disparando {webhooks.count()} webhook(s) para evento {event_type} - Comunicado: {self.title}'
            )
            
            for webhook in webhooks:
                try:
                    webhook.trigger(self, user=self.sender)
                    
                    # Log individual de sucesso
                    log_action(
                        user=self.sender,
                        action_type='WEBHOOK_SUCCESS',
                        description=f'Webhook {webhook.name} disparado com sucesso para comunicado: {self.title}'
                    )
                except Exception as webhook_error:
                    log_action(
                        user=self.sender,
                        action_type='WEBHOOK_ERROR',
                        description=f'Erro no webhook {webhook.name} para comunicado {self.title}: {str(webhook_error)}'
                    )
                
        except Exception as e:
            # Log do erro
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f'Erro ao disparar webhooks para comunicado {self.id}: {e}')
            
            # Log também no sistema
            try:
                from core.middleware import log_action
                log_action(
                    user=self.sender,
                    action_type='WEBHOOK_ERROR',
                    description=f'Erro geral ao disparar webhook para comunicado {self.title}: {str(e)}'
                )
            except:
                pass
    
    def _send_push_notification_new_communication(self):
        """Envia notificação push quando um novo comunicado é criado"""
        try:
            # Importar aqui para evitar import circular
            from notifications.push_utils import send_push_notification_to_users
            from users.models import User
            
            # Determinar usuários alvo
            if self.send_to_all:
                target_users = User.objects.filter(is_active=True).exclude(id=self.sender.id)
            else:
                target_users = self.recipients.filter(is_active=True).exclude(id=self.sender.id)
            
            if target_users.exists():
                title = "Novo Comunicado"
                message = self.title
                
                # Truncar mensagem se muito longa
                if len(message) > 100:
                    message = message[:97] + "..."
                
                send_push_notification_to_users(
                    users=list(target_users),
                    title=title,
                    message=message,
                    action_url="/communications/",
                    icon='/static/images/logo.png',
                    badge='/static/images/logo.png'
                )
        except Exception as e:
            # Log do erro sem interromper o fluxo
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Erro ao enviar push notification para comunicado {self.id}: {e}")


class CommunicationRead(models.Model):
    STATUS_CHOICES = [
        ('NAO_VISUALIZADO', 'Não Visualizado'),
        ('ESTOU_CIENTE', 'Estou Ciente'),
        ('ESTOU_COM_DUVIDA', 'Estou com Dúvida'),
    ]
    
    communication = models.ForeignKey(Communication, on_delete=models.CASCADE, verbose_name="Comunicado")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Usuário")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='NAO_VISUALIZADO', verbose_name="Status")
    read_at = models.DateTimeField(auto_now_add=True, verbose_name="Lido em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")
    
    class Meta:
        verbose_name = "Leitura de Comunicado"
        verbose_name_plural = "Leituras de Comunicados"
        unique_together = ['communication', 'user']
        ordering = ['-read_at']
    
    def __str__(self):
        return f"{self.communication.title} - {self.user.full_name} - {self.get_status_display()}"


# Anexo do comunicado (18/11/2026): além de imagem, vídeo e PDF. O arquivo continua no
# mesmo campo ``image`` (no banco é só o caminho; a validação de imagem do ImageField
# só roda em formulário, e este campo não passa por nenhum) — o tipo vem da extensão,
# que ``upload_communication_attachment`` preserva.
# 09/12/2026: também Word e Excel (tipo "documento"), que não entram no carrossel — vão
# para a lista de anexos, com Visualizar/Baixar pelo portal. O nome e o tamanho do
# arquivo passaram a ser guardados no envio (antes o nome virava uuid e se perdia).
EXTENSOES_IMAGEM = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.avif', '.heic', '.heif')
EXTENSOES_VIDEO = ('.mp4', '.webm', '.mov', '.m4v', '.ogv')
EXTENSOES_PDF = ('.pdf',)
EXTENSOES_WORD = ('.doc', '.docx')
EXTENSOES_EXCEL = ('.xls', '.xlsx', '.csv')
EXTENSOES_DOCUMENTO = EXTENSOES_WORD + EXTENSOES_EXCEL
# O que tem prévia na tela (o .doc e o .xls antigos são binários: só baixar).
EXTENSOES_COM_PREVIA = ('.docx', '.xlsx', '.csv')
TIPOS_DE_VIDEO = {'.mp4': 'video/mp4', '.m4v': 'video/mp4', '.webm': 'video/webm',
                  '.mov': 'video/quicktime', '.ogv': 'video/ogg'}
TIPOS_DE_ARQUIVO = {
    '.pdf': 'application/pdf',
    '.doc': 'application/msword',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.xls': 'application/vnd.ms-excel',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.csv': 'text/csv; charset=utf-8',
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.gif': 'image/gif',
    '.webp': 'image/webp', '.bmp': 'image/bmp', '.avif': 'image/avif', '.heic': 'image/heic',
    '.heif': 'image/heif', **TIPOS_DE_VIDEO,
}


def tipo_do_anexo(nome):
    """'pdf', 'video', 'documento' (Word/Excel) ou 'imagem', pela extensão do arquivo."""
    import os
    ext = os.path.splitext(nome or '')[1].lower()
    if ext in EXTENSOES_PDF:
        return 'pdf'
    if ext in EXTENSOES_VIDEO:
        return 'video'
    if ext in EXTENSOES_DOCUMENTO:
        return 'documento'
    return 'imagem'


def tamanho_legivel(n):
    """1536 → "1,5 KB" (vazio quando não se sabe)."""
    if n is None:
        return ''
    if n < 1024:
        return f'{n} B'
    for unidade in ('KB', 'MB', 'GB'):
        n /= 1024
        if n < 1024 or unidade == 'GB':
            casas = 0 if n >= 100 else 1
            return f'{n:.{casas}f} {unidade}'.replace('.', ',')
    return ''


class CommunicationImage(models.Model):
    communication = models.ForeignKey(
        Communication,
        on_delete=models.CASCADE,
        related_name='images',
        verbose_name="Comunicado"
    )
    image = models.ImageField(
        upload_to=upload_communication_attachment,
        storage=get_media_storage(),
        verbose_name="Imagem"
    )
    caption = models.CharField(max_length=200, blank=True, verbose_name="Legenda")
    # Nome do arquivo como a pessoa enviou (o caminho guardado vira uuid) e o tamanho em
    # bytes — a lista de anexos mostra os dois sem ir ao MinIO. Anexos antigos ficam vazios.
    nome_arquivo = models.CharField(max_length=255, blank=True, default='', db_default='',
                                    verbose_name="Nome do arquivo")
    tamanho = models.PositiveBigIntegerField(null=True, blank=True, verbose_name="Tamanho (bytes)")
    order = models.PositiveIntegerField(default=0, verbose_name="Ordem")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    
    class Meta:
        verbose_name = "Imagem do Comunicado"
        verbose_name_plural = "Imagens do Comunicado"
        ordering = ['order', 'created_at']
    
    def __str__(self):
        return f"Imagem {self.order + 1} - {self.communication.title}"

    @property
    def extensao(self):
        import os
        return os.path.splitext((self.image.name if self.image else '') or '')[1].lower()

    @property
    def tipo(self):
        return tipo_do_anexo(self.image.name if self.image else '')

    @property
    def e_imagem(self):
        return self.tipo == 'imagem'

    @property
    def e_video(self):
        return self.tipo == 'video'

    @property
    def e_pdf(self):
        return self.tipo == 'pdf'

    @property
    def e_documento(self):
        return self.tipo == 'documento'

    @property
    def no_carrossel(self):
        """Imagem, vídeo e PDF aparecem no carrossel; Word e Excel só na lista de anexos."""
        return self.tipo != 'documento'

    @property
    def tipo_do_video(self):
        return TIPOS_DE_VIDEO.get(self.extensao, 'video/mp4')

    @property
    def tipo_do_arquivo(self):
        return TIPOS_DE_ARQUIVO.get(self.extensao, 'application/octet-stream')

    @property
    def rotulo(self):
        """Como a lista de anexos chama o tipo do arquivo."""
        ext = self.extensao
        if ext in EXTENSOES_WORD:
            return 'Word'
        if ext == '.csv':
            return 'CSV'
        if ext in EXTENSOES_EXCEL:
            return 'Excel'
        return {'pdf': 'PDF', 'video': 'Vídeo'}.get(self.tipo, 'Imagem')

    @property
    def icone(self):
        """Classe do Font Awesome e cor do ícone na lista de anexos."""
        ext = self.extensao
        if ext in EXTENSOES_WORD:
            return 'fa-file-word text-blue-600'
        if ext == '.csv':
            return 'fa-file-csv text-emerald-600'
        if ext in EXTENSOES_EXCEL:
            return 'fa-file-excel text-emerald-600'
        return {'pdf': 'fa-file-pdf text-red-500', 'video': 'fa-file-video text-indigo-500'}.get(
            self.tipo, 'fa-file-image text-amber-500')

    @property
    def ver_na_tela(self):
        """Como o "Visualizar" abre: 'imagem', 'pdf', 'video', 'previa' (docx/xlsx/csv) ou '' (só baixar)."""
        if self.tipo in ('imagem', 'pdf', 'video'):
            return self.tipo
        return 'previa' if self.extensao in EXTENSOES_COM_PREVIA else ''

    @property
    def nome(self):
        """O que a tela mostra do arquivo: a legenda, o nome do arquivo ou, sem os dois, o tipo."""
        import os
        if self.caption:
            return self.caption
        if self.nome_arquivo:
            return os.path.splitext(self.nome_arquivo)[0] or self.nome_arquivo
        return {'pdf': 'Documento PDF', 'video': 'Vídeo', 'documento': f'Arquivo {self.rotulo}'}.get(
            self.tipo, 'Imagem')

    @property
    def nome_para_baixar(self):
        """Nome do arquivo no download: o original, ou a legenda com a extensão."""
        import re
        if self.nome_arquivo:
            return self.nome_arquivo
        base = re.sub(r'[\\/:*?"<>|\r\n]+', ' ', self.caption or '').strip()[:80]
        return f'{base or "comunicado-" + str(self.communication_id)}{self.extensao}'

    @property
    def tamanho_legivel(self):
        """Tamanho para a tela. Anexo antigo (sem o tamanho guardado) pergunta ao storage uma
        vez e guarda; se o storage não responder, fica vazio."""
        if self.tamanho is None and self.pk and self.image:
            try:
                self.tamanho = self.image.size
                type(self).objects.filter(pk=self.pk).update(tamanho=self.tamanho)
            except Exception:  # noqa: BLE001 — a lista não cai por causa do tamanho
                return ''
        return tamanho_legivel(self.tamanho)


class CommunicationComment(models.Model):
    communication = models.ForeignKey(
        Communication, 
        on_delete=models.CASCADE, 
        related_name='comments',
        verbose_name="Comunicado"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE,
        verbose_name="Usuário"
    )
    content = models.TextField(verbose_name="Comentário")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Criado em")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Atualizado em")
    
    class Meta:
        verbose_name = "Comentário"
        verbose_name_plural = "Comentários"
        ordering = ['created_at']
    
    def __str__(self):
        return f"{self.user.full_name}: {self.content[:50]}..."
