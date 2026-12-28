from django.db import models
from django.conf import settings
from django.utils import timezone
from datetime import timedelta

from core.storage import get_media_storage


class EventParticipant(models.Model):
    """Participante de um evento com status de aceite"""
    STATUS_CHOICES = [
        ('pending', 'Pendente'),
        ('accepted', 'Aceito'),
        ('rejected', 'Recusado'),
    ]

    event = models.ForeignKey(
        'CalendarEvent',
        on_delete=models.CASCADE,
        related_name='event_participants',
        verbose_name='Evento',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='event_invitations',
        verbose_name='Participante',
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending',
        verbose_name='Status',
    )
    response_notes = models.TextField(blank=True, verbose_name='Observação')
    invited_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Participante do Evento'
        verbose_name_plural = 'Participantes do Evento'
        unique_together = ['event', 'user']

    def __str__(self):
        return f'{self.user.full_name} - {self.event.title} ({self.get_status_display()})'

    def accept(self, notes=''):
        self.status = 'accepted'
        self.response_notes = notes
        self.responded_at = timezone.now()
        self.save()
        # Adicionar o evento ao calendário do participante (via M2M)
        self.event.participants.add(self.user)

    def reject(self, notes=''):
        self.status = 'rejected'
        self.response_notes = notes
        self.responded_at = timezone.now()
        self.save()
        # Remover do calendário caso existia
        self.event.participants.remove(self.user)


class CalendarEvent(models.Model):
    """Evento na agenda do usuário (similar ao Google Calendar)"""
    TYPE_CHOICES = [
        ('event', 'Evento'),
        ('meeting', 'Reunião'),
        ('call', 'Chamada'),
        ('task', 'Tarefa'),
        ('reminder', 'Lembrete'),
        ('block', 'Bloqueio'),
    ]

    COLOR_CHOICES = [
        ('#4f46e5', 'Indigo'),
        ('#dc2626', 'Vermelho'),
        ('#16a34a', 'Verde'),
        ('#ca8a04', 'Amarelo'),
        ('#2563eb', 'Azul'),
        ('#9333ea', 'Roxo'),
        ('#ea580c', 'Laranja'),
        ('#0d9488', 'Teal'),
        ('#6b7280', 'Cinza'),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='calendar_events',
        verbose_name='Proprietário',
    )
    title = models.CharField(max_length=255, verbose_name='Título')
    description = models.TextField(blank=True, verbose_name='Descrição')
    event_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default='event',
        verbose_name='Tipo',
    )
    color = models.CharField(
        max_length=10,
        choices=COLOR_CHOICES,
        default='#4f46e5',
        verbose_name='Cor',
    )
    start = models.DateTimeField(verbose_name='Início')
    end = models.DateTimeField(verbose_name='Fim')
    all_day = models.BooleanField(default=False, verbose_name='Dia inteiro')
    location = models.CharField(max_length=255, blank=True, verbose_name='Local')
    link = models.URLField(max_length=500, blank=True, verbose_name='Link', help_text='Link da reunião, videoconferência, etc.')

    # Participantes convidados
    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='invited_events',
        verbose_name='Participantes',
    )

    # Privacidade
    is_private = models.BooleanField(
        default=False,
        verbose_name='Evento privado',
        help_text='Eventos privados mostram apenas "Ocupado" para outros usuários',
    )

    # Recorrência
    RECURRENCE_CHOICES = [
        ('none', 'Sem recorrência'),
        ('weekly', 'Semanal'),
    ]
    recurrence_rule = models.CharField(
        max_length=20,
        choices=RECURRENCE_CHOICES,
        default='none',
        verbose_name='Recorrência',
    )
    recurrence_until = models.DateField(
        null=True,
        blank=True,
        verbose_name='Repetir até',
        help_text='Data limite da recorrência (opcional)',
    )
    # Tarefa de verdade por trás do evento do tipo "Tarefa" (ver agenda/tarefas.py).
    # SET_NULL e não CASCADE: apagar a tarefa em /users/tasks/ não pode sumir
    # com o compromisso do calendário sem a pessoa saber.
    tarefa = models.OneToOneField(
        'core.TaskActivity',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='evento_agenda',
        verbose_name='Tarefa vinculada',
    )

    recurrence_parent = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='recurrence_children',
        verbose_name='Evento pai (recorrência)',
    )

    # Metadados
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Evento'
        verbose_name_plural = 'Eventos'
        ordering = ['start']
        indexes = [
            models.Index(fields=['owner', 'start', 'end']),
            models.Index(fields=['start', 'end']),
        ]

    def __str__(self):
        return f'{self.title} ({self.start:%d/%m/%Y %H:%M})'

    @property
    def duration_minutes(self):
        return int((self.end - self.start).total_seconds() / 60)

    def overlaps(self, other_start, other_end):
        """Verifica se este evento tem sobreposição com o intervalo dado"""
        return self.start < other_end and self.end > other_start


class MeetingRequest(models.Model):
    """Solicitação de encontro/chamada/horário entre usuários"""
    STATUS_CHOICES = [
        ('pending', 'Pendente'),
        ('accepted', 'Aceito'),
        ('rejected', 'Recusado'),
        ('cancelled', 'Cancelado'),
    ]

    TYPE_CHOICES = [
        ('meeting', 'Reunião'),
        ('call', 'Chamada'),
        ('appointment', 'Horário'),
    ]

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='meeting_requests_sent',
        verbose_name='Solicitante',
    )
    target = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='meeting_requests_received',
        verbose_name='Destinatário',
    )
    title = models.CharField(max_length=255, verbose_name='Título')
    description = models.TextField(blank=True, verbose_name='Descrição / Motivo')
    meeting_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default='meeting',
        verbose_name='Tipo',
    )
    proposed_start = models.DateTimeField(verbose_name='Horário proposto - Início')
    proposed_end = models.DateTimeField(verbose_name='Horário proposto - Fim')
    location = models.CharField(max_length=255, blank=True, verbose_name='Local sugerido')

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending',
        verbose_name='Status',
    )
    response_notes = models.TextField(blank=True, verbose_name='Observação da resposta')

    # Evento criado quando aceito
    created_event = models.ForeignKey(
        CalendarEvent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='meeting_request',
        verbose_name='Evento criado',
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Solicitação de Reunião'
        verbose_name_plural = 'Solicitações de Reunião'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.requester} → {self.target}: {self.title}'

    def accept(self, notes=''):
        """Aceitar solicitação e criar eventos na agenda de ambos"""
        self.status = 'accepted'
        self.response_notes = notes
        self.save()

        # Criar evento na agenda do destinatário
        event = CalendarEvent.objects.create(
            owner=self.target,
            title=self.title,
            description=self.description,
            event_type=self.meeting_type if self.meeting_type != 'appointment' else 'meeting',
            start=self.proposed_start,
            end=self.proposed_end,
            location=self.location,
            color='#16a34a',
        )
        event.participants.add(self.requester)
        self.created_event = event
        self.save()

        # Criar evento espelhado na agenda do solicitante
        mirror = CalendarEvent.objects.create(
            owner=self.requester,
            title=self.title,
            description=self.description,
            event_type=self.meeting_type if self.meeting_type != 'appointment' else 'meeting',
            start=self.proposed_start,
            end=self.proposed_end,
            location=self.location,
            color='#16a34a',
        )
        mirror.participants.add(self.target)

    def reject(self, notes=''):
        self.status = 'rejected'
        self.response_notes = notes
        self.save()

    def cancel(self):
        self.status = 'cancelled'
        self.save()


class MeetingTranscription(models.Model):
    """Transcrição de reunião usando IA avançada com divisão em seções"""

    SENTIMENT_CHOICES = [
        ('positive', 'Positivo'),
        ('neutral', 'Neutro'),
        ('negative', 'Negativo'),
        ('mixed', 'Misto'),
    ]

    DETECTED_TYPE_CHOICES = [
        ('standup', 'Daily/Standup'),
        ('planning', 'Planejamento'),
        ('review', 'Review/Retrospectiva'),
        ('brainstorm', 'Brainstorm'),
        ('oneonone', '1:1'),
        ('kickoff', 'Kickoff'),
        ('status', 'Status Update'),
        ('decision', 'Tomada de Decisão'),
        ('general', 'Reunião Geral'),
    ]

    event = models.ForeignKey(
        CalendarEvent,
        on_delete=models.CASCADE,
        related_name='transcriptions',
        verbose_name='Evento',
        null=True, blank=True,
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='transcriptions',
        verbose_name='Proprietário',
    )
    shared_with = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='shared_transcriptions',
        verbose_name='Compartilhada com',
        help_text='Usuários que podem visualizar esta transcrição (somente leitura).',
    )
    # Link aberto (09/12/2026: "A Pessoa que criou ou o SUPERADMIN deve poder compartilhar como link aberto ou
    # usuário especifico"): quem tem o endereço /agenda/t/<token>/ lê, sem login, até alguém desligar o link.
    link_token = models.CharField(max_length=64, blank=True, default='', db_default='', db_index=True,
                                  verbose_name='Token do link aberto')
    link_ativo = models.BooleanField(default=False, db_default=False, verbose_name='Link aberto ligado')
    link_criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='+', verbose_name='Link aberto ligado por')
    link_criado_em = models.DateTimeField(null=True, blank=True, verbose_name='Link aberto ligado em')
    link_acessos = models.PositiveIntegerField(default=0, db_default=0, verbose_name='Aberturas pelo link')
    title = models.CharField(max_length=255, verbose_name='Título da Reunião')
    audio_file = models.FileField(
        upload_to='transcriptions/audio/%Y/%m/',
        storage=get_media_storage(),
        blank=True, null=True,
        verbose_name='Arquivo de Áudio',
    )
    raw_transcription = models.TextField(blank=True, verbose_name='Transcrição Bruta')
    formatted_transcription = models.TextField(blank=True, verbose_name='Transcrição Formatada')
    summary = models.TextField(blank=True, verbose_name='Resumo Executivo')

    # Campos avançados de IA
    sections = models.JSONField(
        blank=True, default=list, verbose_name='Seções da Reunião',
        help_text='Lista de seções/tópicos da reunião com título, conteúdo e tempo',
    )
    key_decisions = models.JSONField(
        blank=True, default=list, verbose_name='Decisões-Chave',
        help_text='Decisões tomadas durante a reunião',
    )
    participants_identified = models.JSONField(
        blank=True, default=list, verbose_name='Participantes Identificados',
        help_text='Nomes de participantes detectados na conversa',
    )
    participant_roles = models.JSONField(
        blank=True,
        default=list,
        verbose_name='Papéis dos Participantes',
        help_text='Papéis definidos manualmente para melhorar a identificação de falantes.',
    )
    sentiment = models.CharField(
        max_length=20, choices=SENTIMENT_CHOICES, default='neutral',
        verbose_name='Sentimento Geral',
    )
    meeting_type_detected = models.CharField(
        max_length=20, choices=DETECTED_TYPE_CHOICES, default='general',
        verbose_name='Tipo Detectado',
    )
    tags = models.JSONField(
        blank=True, default=list, verbose_name='Tags/Palavras-chave',
    )

    action_items = models.JSONField(blank=True, default=list, verbose_name='Itens de Ação')
    suggested_events = models.JSONField(blank=True, default=list, verbose_name='Eventos Sugeridos')
    risks = models.JSONField(
        blank=True, default=list,
        verbose_name='Riscos identificados',
        help_text='Riscos e bloqueios identificados pela IA na reunião.',
    )
    duration_seconds = models.IntegerField(default=0, verbose_name='Duração (segundos)')
    status = models.CharField(
        max_length=20,
        choices=[
            ('recording', 'Gravando'),
            ('processing', 'Processando'),
            ('completed', 'Concluída'),
            ('error', 'Erro'),
        ],
        default='recording',
        verbose_name='Status',
    )
    error_message = models.TextField(blank=True, verbose_name='Mensagem de Erro')

    # Gravação à prova de perda. A transcrição existe desde o primeiro pedaço de
    # áudio (status "recording"): se o navegador fechar, o portal sabe de quem
    # é, onde estão as partes e quando chegou a última.
    ORIGENS = [
        ('gravador', 'Gravador da agenda'),
        ('reuniao', 'Sala de reunião'),
        ('arquivo', 'Arquivo enviado'),
    ]
    ETAPAS = [
        ('montagem', 'Juntando o áudio'),
        ('transcricao', 'Transcrevendo'),
        ('analise', 'Analisando com IA'),
        ('tarefas', 'Gravando na agenda'),
    ]
    upload_id = models.CharField(
        max_length=80, blank=True, default='', db_index=True, verbose_name='Sessão de envio',
        help_text='Pasta transcriptions/parts/<upload_id>/ no storage.')
    origem = models.CharField(max_length=12, blank=True, default='', choices=ORIGENS, verbose_name='Origem')
    partes_recebidas = models.PositiveIntegerField(default=0, verbose_name='Partes recebidas')
    ultima_parte_em = models.DateTimeField(null=True, blank=True, verbose_name='Última parte recebida em')
    etapa = models.CharField(max_length=16, blank=True, default='', choices=ETAPAS, verbose_name='Etapa')
    progresso = models.JSONField(
        default=dict, blank=True, verbose_name='Progresso do processamento',
        help_text='Partes juntadas, trechos já transcritos… — o que a retomada não precisa refazer.')
    tentativas = models.PositiveIntegerField(default=0, verbose_name='Tentativas de processamento')
    proxima_tentativa_em = models.DateTimeField(null=True, blank=True, verbose_name='Próxima tentativa em')
    processando_por = models.CharField(max_length=80, blank=True, default='', verbose_name='Processando em')
    batimento_em = models.DateTimeField(null=True, blank=True, verbose_name='Último sinal do processamento')
    finalizada_automaticamente = models.BooleanField(
        default=False, verbose_name='Finalizada automaticamente',
        help_text='O navegador de quem gravava sumiu e o portal fechou a gravação com o que tinha chegado.')
    calendar_event_created = models.ForeignKey(
        CalendarEvent,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='transcription_source',
        verbose_name='Evento criado na agenda',
    )
    tasks_created = models.ManyToManyField(
        'core.TaskActivity',
        blank=True,
        related_name='source_transcription',
        verbose_name='Tarefas criadas',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Transcrição de Reunião'
        verbose_name_plural = 'Transcrições de Reunião'
        ordering = ['-created_at']
        constraints = [
            # Uma sessão de gravação = uma transcrição, mesmo com o "iniciar" e a
            # primeira parte chegando juntos.
            models.UniqueConstraint(fields=['upload_id'], condition=~models.Q(upload_id=''),
                                    name='transcricao_upload_id_unico'),
        ]

    def __str__(self):
        return f'{self.title} ({self.created_at:%d/%m/%Y %H:%M})'

    @property
    def aguardando_nova_tentativa(self):
        """Falhou e já tem nova tentativa marcada (não está travada)."""
        return bool(self.status == 'processing' and self.proxima_tentativa_em
                    and self.proxima_tentativa_em > timezone.now())


# ----------------------------------------------------------------------------------------------
# Google Agenda (28/12/2026)
# ----------------------------------------------------------------------------------------------

class ConfigGoogleAgenda(models.Model):
    """As credenciais do portal no Google Cloud (uma linha só). Só o SUPERADMIN cadastra; o segredo fica cifrado."""

    client_id = models.CharField(max_length=200, blank=True, default='')
    client_secret_cifrado = models.TextField(blank=True, default='')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração do Google Agenda'
        verbose_name_plural = 'Configuração do Google Agenda'


class ContaGoogleAgenda(models.Model):
    """A conta do Google de cada pessoa, só para leitura. Tokens cifrados; os compromissos não são gravados aqui."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='conta_google_agenda')
    email = models.CharField(max_length=254, blank=True, default='')
    access_token_cifrado = models.TextField(blank=True, default='')
    refresh_token_cifrado = models.TextField(blank=True, default='')
    expira_em = models.DateTimeField(null=True, blank=True)
    escopos = models.CharField(max_length=500, blank=True, default='')
    # Conexão em andamento: a volta do Google confere o `estado` e gasta o verificador (PKCE) uma vez só.
    estado = models.CharField(max_length=80, blank=True, default='')
    verificador_cifrado = models.TextField(blank=True, default='')
    estado_em = models.DateTimeField(null=True, blank=True)
    # [{'id', 'nome', 'cor', 'principal', 'ligado'}]
    agendas = models.JSONField(default=list, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Conta do Google Agenda'
        verbose_name_plural = 'Contas do Google Agenda'

    @property
    def conectada(self):
        return bool(self.refresh_token_cifrado or self.access_token_cifrado)


class AnexoDia(models.Model):
    """Arquivo que a pessoa guardou num dia da própria agenda (28/12/2026). Só ela vê, abre e remove: não aparece para
    quem abre a agenda dela. O caminho leva um código aleatório (o bucket é público). Regras em agenda/anexos.py."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='anexos_da_agenda')
    dia = models.DateField(verbose_name='Dia')
    nome = models.CharField(max_length=200)
    tamanho = models.PositiveIntegerField(default=0)
    arquivo = models.FileField(upload_to='agenda/anexos/', max_length=300)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['dia', 'criado_em', 'id']
        indexes = [models.Index(fields=['user', 'dia'], name='agenda_anexo_user_dia')]
        verbose_name = 'Anexo do dia'
        verbose_name_plural = 'Anexos do dia'

    def __str__(self):
        return f'{self.dia:%d/%m/%Y}: {self.nome}'
