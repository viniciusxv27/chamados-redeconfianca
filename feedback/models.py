import uuid
from datetime import date, datetime

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.storage import get_media_storage
from core.utils import upload_exit_interview_video


SCALE_CHOICES = [(i, str(i)) for i in range(0, 11)]

# Chave da edição corrente da Pesquisa de Clima.
CLIMATE_SURVEY_KEY = 'clima_organizacional_2026'


def climate_exempt_user_ids(survey_key=CLIMATE_SURVEY_KEY):
    """IDs dos usuários dispensados da Pesquisa de Clima."""
    return set(
        ClimateSurveyExemption.objects
        .filter(survey_key=survey_key)
        .values_list('user_id', flat=True)
    )


def is_exempt_from_climate_survey(user, survey_key=CLIMATE_SURVEY_KEY):
    if not user or not user.is_authenticated:
        return False
    return ClimateSurveyExemption.objects.filter(survey_key=survey_key, user=user).exists()


def _format_duration(seconds):
    """Formata uma duração em segundos de forma legível (ex.: '3min 20s')."""
    if not seconds:
        return '-'
    seconds = int(seconds)
    if seconds < 60:
        return f'{seconds}s'
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f'{minutes}min {sec}s' if sec else f'{minutes}min'
    hours, minutes = divmod(minutes, 60)
    return f'{hours}h {minutes}min' if minutes else f'{hours}h'


class FeedbackAssignment(models.Model):
    """Define quem deve dar feedback em quem.

    Uma pessoa (evaluator) pode ter várias atribuições (vários evaluatees).
    """

    STATUS_CHOICES = [
        ('ACTIVE', 'Ativo'),
        ('CANCELLED', 'Cancelado'),
    ]

    evaluator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='feedback_assignments_to_give',
        verbose_name='Avaliador (quem dará o feedback)',
    )
    evaluatee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='feedback_assignments_to_receive',
        verbose_name='Avaliado (quem receberá o feedback)',
    )
    notes = models.TextField(blank=True, verbose_name='Observações da atribuição')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='ACTIVE')
    monthly = models.BooleanField(
        default=False,
        verbose_name='Fazer todo mês',
        help_text='Se marcado, o avaliador será lembrado todo mês (10 dias antes do fim) para aplicar este feedback.',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='feedback_assignments_created',
        verbose_name='Criado por',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Atribuição de Feedback'
        verbose_name_plural = 'Atribuições de Feedback'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.evaluator} → {self.evaluatee} ({self.get_status_display()})'


# A evolução recomeça do zero (28/12/2026): "a régua está muito alta". Feedback com data deste dia em diante só se
# compara com outro deste dia em diante; os de antes continuam comparados entre si. Nada é apagado.
EVOLUCAO_RECOMECA_EM = date(2027, 1, 1)


class Feedback(models.Model):
    """Feedback aplicado por um avaliador a um colaborador.

    Replica os campos do formulário FM-005 - FEEDBACK GERAL.
    """

    assignment = models.ForeignKey(
        FeedbackAssignment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='feedbacks',
        verbose_name='Atribuição de origem',
    )
    evaluator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='feedbacks_given',
        verbose_name='Avaliador',
    )
    evaluatee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='feedbacks_received',
        verbose_name='Colaborador avaliado',
    )

    # Cabeçalho do formulário
    setor_area = models.CharField(max_length=200, blank=True, verbose_name='Setor / Área')
    data = models.DateField(default=timezone.now, verbose_name='Data')
    nome_colaborador = models.CharField(max_length=200, blank=True, verbose_name='Nome do Colaborador(a)')
    gestor_imediato = models.CharField(max_length=200, blank=True, verbose_name='Gestor Imediato')
    gestor_mediato = models.CharField(max_length=200, blank=True, verbose_name='Gestor Mediato')

    # Bloco AVALIAÇÃO (texto)
    pontos_fortes = models.TextField(blank=True, verbose_name='Pontos Fortes')
    oportunidades_melhoria = models.TextField(blank=True, verbose_name='Oportunidades de Melhoria')
    acoes_propostas = models.TextField(blank=True, verbose_name='Ações Propostas')

    # AVALIAÇÃO DE DESEMPENHO E COMPETÊNCIAS (escalas 0-10)
    nota_comunicacao = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=SCALE_CHOICES,
        verbose_name='Comunicação (0-10)',
        help_text='Como você avalia sua comunicação (0 insatisfeito, 10 muito satisfeito).',
    )
    nota_trabalho_equipe = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=SCALE_CHOICES,
        verbose_name='Trabalho em equipe (0-10)',
    )
    nota_organizacao = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=SCALE_CHOICES,
        verbose_name='Organização (0-10)',
    )
    comunicacao_clara_texto = models.TextField(
        blank=True,
        verbose_name='Você sente que se comunica de forma clara e eficaz com sua equipe e superiores?',
    )
    nota_ferramentas_recursos = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=SCALE_CHOICES,
        verbose_name='Possui as ferramentas e recursos necessários (0-10)',
    )
    nota_iniciativa = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=SCALE_CHOICES,
        verbose_name='Tomou iniciativa / foi além (0-10)',
    )
    nota_mudancas = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=SCALE_CHOICES,
        verbose_name='Lida com mudanças e imprevistos (0-10)',
    )
    nota_conflitos = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=SCALE_CHOICES,
        verbose_name='Lida com conflitos / desentendimentos (0-10)',
    )
    cumpriu_metas_texto = models.TextField(
        blank=True,
        verbose_name='Você acredita que cumpriu as metas estabelecidas para este período? Por quê?',
    )
    suporte_orientacao_texto = models.TextField(
        blank=True,
        verbose_name='Como avalia o suporte e a orientação que recebe de seus superiores?',
    )

    # Campo de evolução
    evolution_notes = models.TextField(
        blank=True,
        verbose_name='Evolução do colaborador',
        help_text='Considerações sobre a evolução do colaborador desde o último feedback.',
    )

    # Áudio do feedback (gravado pelo avaliador) e transcrição por IA
    AUDIO_CONTEXT_CHOICES = [
        ('CONVERSA', 'Conversa entre avaliador e avaliado'),
        ('AVALIADOR', 'Somente o avaliador'),
        ('AVALIADO', 'Somente o avaliado'),
    ]
    # O áudio vai para o MinIO como todo anexo do portal (a gravação do
    # desligamento aqui do lado já ia). Sem dizer o storage, ele caía no
    # disco do container e sumia no deploy, deixando no banco um caminho que
    # não existia em lugar nenhum.
    audio_file = models.FileField(
        upload_to='feedback/audio/%Y/%m/',
        storage=get_media_storage(),
        null=True,
        blank=True,
        verbose_name='Áudio do feedback',
    )
    audio_context = models.CharField(
        max_length=20,
        choices=AUDIO_CONTEXT_CHOICES,
        blank=True,
        verbose_name='Contexto do áudio',
        help_text='Quem aparece no áudio gravado.',
    )
    audio_transcription = models.TextField(
        blank=True,
        verbose_name='Transcrição do áudio',
    )
    audio_transcribed_at = models.DateTimeField(null=True, blank=True)
    audio_transcription_error = models.TextField(blank=True)

    # Resumo gerado por IA (visível para superadmin)
    ai_summary = models.TextField(
        blank=True,
        verbose_name='Resumo gerado por IA',
    )
    ai_summary_generated_at = models.DateTimeField(null=True, blank=True)
    ai_summary_error = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Feedback'
        verbose_name_plural = 'Feedbacks'
        ordering = ['-data', '-created_at']

    def __str__(self):
        return f'Feedback de {self.evaluator} para {self.evaluatee} em {self.data}'

    SCALE_FIELDS = [
        ('nota_comunicacao', 'Comunicação'),
        ('nota_trabalho_equipe', 'Trabalho em equipe'),
        ('nota_organizacao', 'Organização'),
        ('nota_ferramentas_recursos', 'Ferramentas e recursos'),
        ('nota_iniciativa', 'Iniciativa'),
        ('nota_mudancas', 'Lida com mudanças'),
        ('nota_conflitos', 'Lida com conflitos'),
    ]

    def average_score(self):
        values = [getattr(self, f) for f, _ in self.SCALE_FIELDS if getattr(self, f) is not None]
        if not values:
            return None
        return round(sum(values) / len(values), 2)

    @property
    def conta_do_zero(self):
        """Já está na contagem nova? Vale a data do feedback, não o dia em que foi lançado."""
        dia = self.data
        if isinstance(dia, datetime):          # recém-criado, antes de reler do banco
            dia = timezone.localtime(dia).date() if timezone.is_aware(dia) else dia.date()
        return bool(dia) and dia >= EVOLUCAO_RECOMECA_EM

    def da_mesma_contagem(self):
        """Filtro dos feedbacks com que este pode ser comparado."""
        return {'data__gte' if self.conta_do_zero else 'data__lt': EVOLUCAO_RECOMECA_EM}

    def previous_feedback(self):
        return (
            Feedback.objects
            .filter(evaluatee=self.evaluatee, created_at__lt=self.created_at, **self.da_mesma_contagem())
            .order_by('-created_at')
            .first()
        )

    def evolution_delta(self):
        """Diferença entre média atual e média do feedback anterior do mesmo colaborador."""
        prev = self.previous_feedback()
        if not prev:
            return None
        prev_avg = prev.average_score()
        cur_avg = self.average_score()
        if prev_avg is None or cur_avg is None:
            return None
        return round(cur_avg - prev_avg, 2)


class ClimateSurveyParticipation(models.Model):
    """Controle separado de participação sem vínculo com as respostas anônimas."""

    STATUS_CHOICES = [
        ('IN_PROGRESS', 'Em andamento'),
        ('COMPLETED', 'Concluída'),
    ]

    survey_key = models.CharField(max_length=80, default='clima_organizacional_2026', db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='climate_survey_participations',
        verbose_name='Usuário',
    )
    sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='climate_survey_participations',
        verbose_name='Setor',
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='IN_PROGRESS')
    last_step = models.CharField(max_length=120, blank=True, verbose_name='Última etapa')
    started_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('survey_key', 'user')
        verbose_name = 'Participação na Pesquisa de Clima'
        verbose_name_plural = 'Participações na Pesquisa de Clima'
        ordering = ['status', 'user__first_name', 'user__last_name']

    def __str__(self):
        return f'{self.user} - {self.get_status_display()}'


class ClimateSurveyResponse(models.Model):
    """Resposta da Pesquisa de Clima, vinculada ao usuário que respondeu."""

    survey_key = models.CharField(max_length=80, default='clima_organizacional_2026', db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='climate_survey_responses_made',
        verbose_name='Respondente',
    )
    sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='climate_survey_responses',
        verbose_name='Setor',
    )
    answers = models.JSONField(default=dict, verbose_name='Respostas')
    duration_seconds = models.PositiveIntegerField(
        null=True, blank=True, verbose_name='Tempo de resposta (s)',
    )
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Resposta da Pesquisa de Clima'
        verbose_name_plural = 'Respostas da Pesquisa de Clima'
        ordering = ['-submitted_at']

    def __str__(self):
        who = self.user.get_full_name() if self.user else 'Sem identificação'
        return f'Pesquisa de Clima - {who} em {self.submitted_at:%d/%m/%Y %H:%M}'

    def duration_display(self):
        return _format_duration(self.duration_seconds)


class SurveyManagerPermission(models.Model):
    """Usuários liberados para gerenciar a Pesquisa de Clima e seus relatórios.

    Superadministradores têm acesso independente desta tabela; este registro
    serve para liberar usuários que não são superadmin.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='survey_manager_permission',
        verbose_name='Usuário liberado',
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='survey_permissions_granted',
        verbose_name='Liberado por',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Acesso à gestão da Pesquisa de Clima'
        verbose_name_plural = 'Acessos à gestão da Pesquisa de Clima'
        ordering = ['user__first_name', 'user__last_name']

    def __str__(self):
        return f'Gestão da Pesquisa de Clima: {self.user}'


class ExitInterviewAccessPermission(models.Model):
    """Usuários liberados para ver e conduzir a Entrevista de Desligamento.

    Superadministradores têm acesso automático; esta tabela libera usuários que
    não são superadmin sem conceder gestão da Pesquisa de Clima.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='exit_interview_access_permission',
        verbose_name='Usuário liberado',
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='exit_interview_permissions_granted',
        verbose_name='Liberado por',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Acesso à Entrevista de Desligamento'
        verbose_name_plural = 'Acessos à Entrevista de Desligamento'
        ordering = ['user__first_name', 'user__last_name']

    def __str__(self):
        return f'Entrevista de Desligamento: {self.user}'


class SurveySettings(models.Model):
    """Configurações gerais das pesquisas (singleton, sempre pk=1)."""

    climate_menu_visible = models.BooleanField(
        default=True,
        verbose_name='Mostrar "Pesquisa de Clima" no menu para usuários comuns',
        help_text='Quando desligado, apenas superadmins e gestores das pesquisas veem o item no menu.',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração das Pesquisas'
        verbose_name_plural = 'Configurações das Pesquisas'

    def __str__(self):
        return 'Configurações das Pesquisas'

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class ClimateSurveyExemption(models.Model):
    """Usuários dispensados de responder a Pesquisa de Clima.

    Quem está isento não recebe o popup obrigatório e é excluído do relatório
    (não conta como 'não iniciou', nem entra nas médias).
    """

    survey_key = models.CharField(max_length=80, default='clima_organizacional_2026', db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='climate_survey_exemptions',
        verbose_name='Usuário isento',
    )
    reason = models.CharField(max_length=255, blank=True, verbose_name='Motivo')
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='climate_exemptions_granted',
        verbose_name='Isentado por',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Isenção da Pesquisa de Clima'
        verbose_name_plural = 'Isenções da Pesquisa de Clima'
        unique_together = ('survey_key', 'user')
        ordering = ['user__first_name', 'user__last_name']

    def __str__(self):
        return f'Isento da Pesquisa de Clima: {self.user}'


class HiddenClientReport(models.Model):
    """Relatório de cliente oculto associado a um colaborador.

    Só é exibido para quem vai *avaliar* essa pessoa, como contexto a levar em
    consideração no feedback. Nunca é mostrado ao próprio avaliado.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='hidden_client_report',
        verbose_name='Colaborador',
    )
    content = models.TextField(
        verbose_name='Relatório',
        help_text='Texto exibido ao avaliador no formulário de feedback deste colaborador.',
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='hidden_client_reports_written',
        verbose_name='Registrado por',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Relatório cliente oculto'
        verbose_name_plural = 'Relatórios cliente oculto'
        ordering = ['user__first_name', 'user__last_name']

    def __str__(self):
        return f'Relatório cliente oculto: {self.user}'


class ExitInterviewParticipation(models.Model):
    """Controle nominal de participação na Entrevista de Desligamento.

    Permite saber quem concluiu, quem parou (e em qual etapa) e quem não fez,
    sem vincular o usuário às respostas anônimas.
    """

    STATUS_CHOICES = [
        ('IN_PROGRESS', 'Em andamento'),
        ('COMPLETED', 'Concluída'),
        ('REFUSED', 'Recusou a entrevista'),
    ]

    survey_key = models.CharField(max_length=80, default='desligamento_2026', db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='exit_interview_participations',
        verbose_name='Usuário',
    )
    sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='exit_interview_participations',
        verbose_name='Setor',
    )
    interviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='exit_interviews_conducted',
        verbose_name='Entrevistador',
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='IN_PROGRESS')
    last_step = models.CharField(max_length=120, blank=True, verbose_name='Última etapa')
    started_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    # Desligamento de acesso vinculado à entrevista
    dismissal_date = models.DateField(
        null=True, blank=True, verbose_name='Data de desligamento informada',
    )
    dismissal_executed_at = models.DateTimeField(
        null=True, blank=True, verbose_name='Desligamento de acesso efetuado em',
    )
    # Quando o colaborador não quis fazer a entrevista: o entrevistador registra
    # a recusa (status REFUSED) e explica aqui. Não gera resposta, para não
    # entrar nas médias.
    refusal_notes = models.TextField(
        blank=True, default='', db_default='', verbose_name='Observações da recusa',
    )
    # Desligamento por acordo: só se informa para quem já está inativo.
    ACORDO_SIM = 'SIM'
    ACORDO_NAO = 'NAO'
    ACORDO_CHOICES = [
        ('', 'Não informado'),
        (ACORDO_SIM, 'Sim, foi acordo'),
        (ACORDO_NAO, 'Não foi acordo'),
    ]
    ACORDO_OBS_MAX = 500
    acordo = models.CharField(
        max_length=3, choices=ACORDO_CHOICES, blank=True, default='', db_default='',
        verbose_name='Acordo',
    )
    acordo_observacao = models.CharField(
        max_length=ACORDO_OBS_MAX, blank=True, default='', db_default='',
        verbose_name='Observação do acordo',
    )

    class Meta:
        unique_together = ('survey_key', 'user')
        verbose_name = 'Participação na Entrevista de Desligamento'
        verbose_name_plural = 'Participações na Entrevista de Desligamento'
        ordering = ['status', 'user__first_name', 'user__last_name']

    def __str__(self):
        return f'{self.user} - {self.get_status_display()}'


class ExitInterviewResponse(models.Model):
    """Resposta da Entrevista de Desligamento, vinculada ao usuário que respondeu."""

    survey_key = models.CharField(max_length=80, default='desligamento_2026', db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='exit_interview_responses_made',
        verbose_name='Colaborador desligado',
    )
    interviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='exit_interview_responses_conducted',
        verbose_name='Entrevistador',
    )
    sector = models.ForeignKey(
        'users.Sector',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='exit_interview_responses',
        verbose_name='Setor',
    )
    answers = models.JSONField(default=dict, verbose_name='Respostas')
    duration_seconds = models.PositiveIntegerField(
        null=True, blank=True, verbose_name='Tempo de resposta (s)',
    )
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Resposta da Entrevista de Desligamento'
        verbose_name_plural = 'Respostas da Entrevista de Desligamento'
        ordering = ['-submitted_at']

    def __str__(self):
        who = self.user.get_full_name() if self.user else 'Sem identificação'
        return f'Entrevista de Desligamento - {who} em {self.submitted_at:%d/%m/%Y %H:%M}'

    def duration_display(self):
        return _format_duration(self.duration_seconds)


class FeedbackReminderDismissal(models.Model):
    """Registra que um lembrete específico foi dispensado pelo usuário (para não exibir o popup novamente)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='feedback_reminder_dismissals',
    )
    key = models.CharField(max_length=120, db_index=True)
    dismissed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'key')
        verbose_name = 'Lembrete dispensado'
        verbose_name_plural = 'Lembretes dispensados'

    def __str__(self):
        return f'{self.user} dispensou {self.key}'


class ExitInterviewRecording(models.Model):
    """Vídeo da entrevista de desligamento, com a leitura feita pela IA.

    O vídeo é transcrito e resumido; o resumo ganha um endereço público de
    leitura para ser compartilhado com quem não tem acesso ao portal.

    O que é público e o que não é foi escolhido de propósito: o **resumo** e a
    nota saem; a **transcrição** não. Uma entrevista de desligamento costuma
    trazer nome de gestor e acusação direta, e isso não deve viajar por um link
    que qualquer um pode repassar.
    """

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Na fila'
        PROCESSING = 'PROCESSING', 'Analisando'
        DONE = 'DONE', 'Pronto'
        ERROR = 'ERROR', 'Falhou'

    response = models.OneToOneField(
        'feedback.ExitInterviewResponse',
        on_delete=models.CASCADE,
        related_name='recording',
        verbose_name='Entrevista',
    )
    video = models.FileField(
        upload_to=upload_exit_interview_video,
        storage=get_media_storage(),
        verbose_name='Vídeo da entrevista',
    )
    original_name = models.CharField(max_length=255, blank=True, verbose_name='Arquivo enviado')
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    error = models.TextField(blank=True, verbose_name='Erro')
    attempts = models.PositiveSmallIntegerField(default=0, verbose_name='Tentativas')

    transcription = models.TextField(blank=True, verbose_name='Transcrição')
    summary = models.TextField(blank=True, verbose_name='Resumo da IA')
    highlights = models.JSONField(default=dict, blank=True, verbose_name='Pontos destacados')
    # Mesma escala das notas da entrevista (1 a 5), para poder comparar a
    # leitura da IA com o que o entrevistador registrou.
    score = models.DecimalField(
        max_digits=3, decimal_places=1, null=True, blank=True,
        verbose_name='Nota da IA (1 a 5)')
    score_reason = models.TextField(blank=True, verbose_name='Justificativa da nota')

    public_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)
    public_enabled = models.BooleanField(
        default=True, verbose_name='Link público ativo',
        help_text='Desligue para invalidar o endereço já compartilhado.')

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='exit_interview_recordings', verbose_name='Enviado por')
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True, verbose_name='Analisado em')

    class Meta:
        verbose_name = 'Gravação da Entrevista de Desligamento'
        verbose_name_plural = 'Gravações da Entrevista de Desligamento'
        ordering = ['-created_at']

    def __str__(self):
        return f'Gravação de {self.response}'

    @property
    def em_andamento(self):
        return self.status in (self.Status.PENDING, self.Status.PROCESSING)

    def public_url(self):
        from django.urls import reverse
        return reverse('feedback:exit_interview_public_summary', args=[self.public_token])
