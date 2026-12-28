import re
import unicodedata

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.conf import settings
from django.utils import timezone
from decimal import Decimal
from core.utils import upload_user_profile_photo


def normalize_cpf(value):
    """Normalize CPF to 11 numeric digits (00000000000)."""
    if not value:
        return ''
    digits = ''.join(ch for ch in str(value) if ch.isdigit())
    if not digits:
        return ''
    return digits[:11].zfill(11)


class SystemConfig(models.Model):
    """
    Modelo para armazenar configurações do sistema.
    Usa Singleton pattern - sempre haverá apenas uma instância.
    """
    # URLs das Planilhas de Comissionamento
    excel_comissao_url = models.URLField(
        max_length=500,
        verbose_name="Planilha de Comissionamento",
        help_text="URL de compartilhamento do OneDrive para a planilha de comissões",
        default="https://1drv.ms/x/c/871ee1819c7e2faa/IQDp2ONpM_88ToSopGzjlPVdASX6rIFB3_ENXnJcGN3e7Go?e=Q3fDRz"
    )
    excel_vendas_url = models.URLField(
        max_length=500,
        verbose_name="Planilha de Vendas e Metas",
        help_text="URL de compartilhamento do OneDrive para vendas e metas",
        default="https://1drv.ms/x/c/871ee1819c7e2faa/IQAVeQ-dgEiBTYG0UlK7URSLAQ5r634qBo9-GicO2D8ZfmY"
    )
    excel_base_pagamento_url = models.URLField(
        max_length=500,
        verbose_name="Planilha BASE_PAGAMENTO",
        help_text="URL de compartilhamento do OneDrive para base de pagamento",
        default="https://1drv.ms/x/c/871ee1819c7e2faa/IQBHZkNccF89Tb0x1dXfoLhiAT8Q5C_fzHlIyUnc2L2FJVs?e=vAO4OX"
    )
    excel_base_exclusao_url = models.URLField(
        max_length=500,
        verbose_name="Planilha BASE_EXCLUSAO (Comissionamento)",
        help_text="URL de compartilhamento do OneDrive para base de exclusão do comissionamento",
        default="https://1drv.ms/x/c/871ee1819c7e2faa/IQBryBteOg4sS4cBwU1tIgKoATfi6qmYB8eRrIaTpyP8Qhc?e=pye3Sj"
    )
    excel_contestacao_base_exclusao_url = models.URLField(
        max_length=500,
        verbose_name="Planilha BASE_EXCLUSAO (Contestação)",
        help_text="URL de compartilhamento do OneDrive para base de exclusão da contestação",
        default="https://1drv.ms/x/c/871ee1819c7e2faa/IQBryBteOg4sS4cBwU1tIgKoATfi6qmYB8eRrIaTpyP8Qhc?e=pye3Sj"
    )
    excel_contestacao_base_pagamento_url = models.URLField(
        max_length=500,
        blank=True,
        default='',
        verbose_name="Planilha BASE_PAGAMENTO (Contestação)",
        help_text=("URL do OneDrive para a base de pagamento usada na contestação de valores. "
                   "Precisa ter a coluna RECEBIDO além de RECEITA — é a diferença entre as duas "
                   "que abre a contestação.")
    )
    contestacao_global_managers = models.ManyToManyField(
        'User',
        blank=True,
        related_name='contestacao_global_access_configs',
        verbose_name='Gestores Globais de Contestação',
        help_text='Usuários liberados para gerenciar tudo em /contestacao'
    )
    display_reference_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Mês de Exibição do Comissionamento",
        help_text="Mês de referência padrão exibido no /users/commission/ quando não houver seleção manual"
    )
    display_reference_year = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="Ano de Exibição do Comissionamento",
        help_text="Ano de referência padrão exibido no /users/commission/ quando não houver seleção manual"
    )
    # Mês/ano sozinhos não bastam: o mesmo mês pode ter a prévia (antes da
    # contestação) e a versão fechada. Vazio = a regra de antes (Pós, se houver).
    display_reference_phase = models.CharField(
        max_length=10, blank=True, default='', db_default='',
        verbose_name="Fase de Exibição do Comissionamento",
        help_text="Fase padrão (antes/pos) exibida no /users/commission/ quando não houver seleção manual"
    )

    # Metadados
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última atualização")
    updated_by = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='config_updates',
        verbose_name="Atualizado por"
    )
    
    class Meta:
        verbose_name = "Configuração do Sistema"
        verbose_name_plural = "Configurações do Sistema"
    
    def __str__(self):
        return "Configurações do Sistema"
    
    def save(self, *args, **kwargs):
        # Garantir que só existe uma instância (Singleton)
        self.pk = 1
        super().save(*args, **kwargs)
    
    @classmethod
    def get_config(cls):
        """Retorna a instância de configuração (cria se não existir)"""
        config, created = cls.objects.get_or_create(pk=1)
        return config

    def get_display_reference_month_year(self, base_date=None):
        """Retorna o mês/ano padrão de exibição configurado; fallback para regra de referência."""
        month = self.display_reference_month
        year = self.display_reference_year

        if month and year and 1 <= month <= 12:
            return year, month

        return CommissionSpreadsheetVersion.get_reference_month_year(base_date=base_date)

    def get_display_reference_phase(self):
        """'antes', 'pos' ou '' (sem escolha: vale a regra de sempre)."""
        fase = (self.display_reference_phase or '').strip()
        return fase if fase in ('antes', 'pos') else ''


class CommissionSpreadsheetVersion(models.Model):
    """Versões das planilhas de comissionamento por mês/ano de referência."""

    year = models.PositiveSmallIntegerField(verbose_name="Ano de Referência")
    month = models.PositiveSmallIntegerField(verbose_name="Mês de Referência")

    excel_comissao_url = models.URLField(
        max_length=500,
        verbose_name="Planilha de Comissionamento",
        help_text="URL de compartilhamento do OneDrive para a planilha de comissões",
    )
    excel_vendas_url = models.URLField(
        max_length=500,
        verbose_name="Planilha de Vendas e Metas",
        help_text="URL de compartilhamento do OneDrive para vendas e metas",
    )
    excel_base_pagamento_url = models.URLField(
        max_length=500,
        verbose_name="Planilha BASE_PAGAMENTO",
        help_text="URL de compartilhamento do OneDrive para base de pagamento",
    )
    excel_base_exclusao_url = models.URLField(
        max_length=500,
        verbose_name="Planilha BASE_EXCLUSAO (Comissionamento)",
        help_text="URL de compartilhamento do OneDrive para base de exclusão do comissionamento",
    )
    CONTESTACAO_PHASE_CHOICES = [
        ('antes', 'Antes da Contestação'),
        ('pos', 'Pós Contestação'),
    ]
    contestacao_phase = models.CharField(
        max_length=10,
        choices=CONTESTACAO_PHASE_CHOICES,
        default='pos',
        verbose_name='Fase de Contestação',
        help_text='Indica se a versão é antes ou pós contestação',
    )

    # Quem enxerga esta versão (mês/ano + fase) no comissionamento. A prévia
    # (antes da contestação) costuma valer só para quem responde por equipe,
    # enquanto a versão fechada vai para todo mundo — por isso a liberação é
    # por versão, e não por tela. Ver users/commission_liberacao.py.
    LIBERADO_TODOS = 'TODOS'
    LIBERADO_GERENTES = 'GERENTES'
    LIBERADO_COORDENADORES = 'COORDENADORES'
    LIBERADO_GERENTES_COORDENADORES = 'GERENTES_COORDENADORES'
    LIBERADO_PARA_CHOICES = [
        (LIBERADO_TODOS, 'Todos'),
        (LIBERADO_GERENTES, 'Somente Gerentes'),
        (LIBERADO_COORDENADORES, 'Somente Coordenadores'),
        (LIBERADO_GERENTES_COORDENADORES, 'Gerentes e Coordenadores'),
    ]
    liberado_para = models.CharField(
        max_length=24,
        choices=LIBERADO_PARA_CHOICES,
        default=LIBERADO_TODOS,
        verbose_name='Liberado para',
        help_text='Quem enxerga esta versão no comissionamento',
    )
    # "Somente Atingimentos" (01/12/2026): as visões desta versão mostram só os % de atingimento — nenhum
    # valor em R$ (comissão, prêmios, receita, descontos). Ver users/commission_somente.py.
    somente_atingimentos = models.BooleanField(
        default=False, db_default=False, verbose_name='Somente atingimentos',
        help_text='As visões desta versão não mostram valores, só os atingimentos',
    )

    STATUS_DRAFT = 'draft'
    STATUS_RELEASED = 'released'
    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Rascunho'),
        (STATUS_RELEASED, 'Liberada'),
    ]
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        db_index=True,
        verbose_name='Situação',
        help_text='Rascunho fica visível apenas para superadmins; só vai ao ar quando liberada.',
    )
    released_by = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='commission_version_releases',
        verbose_name='Liberada por',
    )
    released_at = models.DateTimeField(null=True, blank=True, verbose_name='Liberada em')

    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última atualização")
    updated_by = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='commission_version_updates',
        verbose_name="Atualizado por"
    )

    class Meta:
        verbose_name = "Versão de Planilha de Comissionamento"
        verbose_name_plural = "Versões de Planilhas de Comissionamento"
        ordering = ['-year', '-month']
        constraints = [
            models.UniqueConstraint(
                fields=['year', 'month', 'contestacao_phase'],
                name='unique_commission_version_by_month_year_phase',
            )
        ]

    def __str__(self):
        return f"{self.month:02d}/{self.year} ({self.get_contestacao_phase_display()})"

    @property
    def is_released(self):
        return self.status == self.STATUS_RELEASED

    @staticmethod
    def get_reference_month_year(base_date=None):
        """Regra de referência: sempre 2 meses atrás."""
        current = (base_date or timezone.now()).date()
        month = current.month - 2
        year = current.year
        while month <= 0:
            month += 12
            year -= 1
        return year, month

    @classmethod
    def get_reference_version(cls, base_date=None):
        year, month = cls.get_reference_month_year(base_date=base_date)
        return cls.objects.filter(
            year=year, month=month, status=cls.STATUS_RELEASED
        ).first()


class CommissionUserReferenceHistory(models.Model):
    """Snapshot dos dados de comissionamento por usuário e referência (mês/ano)."""

    ROLE_CHOICES = [
        ('cn', 'CN'),
        ('gerente', 'Gerente'),
        ('coordenador', 'Coordenador'),
    ]

    year = models.PositiveSmallIntegerField(verbose_name="Ano de Referência")
    month = models.PositiveSmallIntegerField(verbose_name="Mês de Referência")
    user_name = models.CharField(max_length=255, verbose_name="Nome do Usuário")
    user = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='commission_reference_history',
        verbose_name="Usuário Vinculado"
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, verbose_name="Papel")
    sheet_name = models.CharField(max_length=120, verbose_name="Sheet de Origem")
    source_version = models.ForeignKey(
        CommissionSpreadsheetVersion,
        on_delete=models.CASCADE,
        related_name='user_history_entries',
        verbose_name="Versão de Origem"
    )
    row_data = models.JSONField(default=dict, blank=True, verbose_name="Dados da Linha")
    captured_at = models.DateTimeField(auto_now_add=True, verbose_name="Capturado em")
    updated_by = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='commission_history_updates',
        verbose_name="Atualizado por"
    )

    class Meta:
        verbose_name = "Histórico de Comissionamento por Usuário"
        verbose_name_plural = "Históricos de Comissionamento por Usuário"
        ordering = ['-year', '-month', 'user_name']
        constraints = [
            models.UniqueConstraint(
                fields=['year', 'month', 'sheet_name', 'user_name'],
                name='unique_commission_user_history_by_reference_and_sheet'
            )
        ]

    def __str__(self):
        return f"{self.user_name} - {self.sheet_name} ({self.month:02d}/{self.year})"


class CommissionMonthlyTotal(models.Model):
    """Tabela de totais de comissionamento por pessoa/mês/ano.

    Populada pelo botão "Sincronizar tabela" em /users/manage/system-config/.
    Guarda o valor total que cada pessoa vai receber do comissionamento no mês.
    """

    ROLE_CHOICES = [
        ('cn', 'CN'),
        ('gerente', 'Gerente'),
        ('coordenador', 'Coordenador'),
        ('aparte', 'A parte'),
    ]

    year = models.PositiveSmallIntegerField(verbose_name="Ano")
    month = models.PositiveSmallIntegerField(verbose_name="Mês")
    person_name = models.CharField(max_length=255, verbose_name="Nome da Pessoa")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='cn', verbose_name="Papel")
    total_commission = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'),
        verbose_name="Valor Total do Comissionamento"
    )
    source_version = models.ForeignKey(
        CommissionSpreadsheetVersion,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='monthly_totals',
        verbose_name="Versão de Origem"
    )
    synced_at = models.DateTimeField(auto_now=True, verbose_name="Sincronizado em")
    synced_by = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='commission_total_syncs',
        verbose_name="Sincronizado por"
    )

    class Meta:
        verbose_name = "Total de Comissionamento por Mês"
        verbose_name_plural = "Totais de Comissionamento por Mês"
        ordering = ['-year', '-month', 'person_name']
        constraints = [
            models.UniqueConstraint(
                fields=['year', 'month', 'person_name', 'role'],
                name='unique_commission_monthly_total'
            )
        ]

    def __str__(self):
        return f"{self.person_name} - {self.month:02d}/{self.year}: R$ {self.total_commission}"


# Fatores padrão do comissionamento "A parte" (planilha Comissionamento Eduarda).
# Cada pilar mapeia para faixas [limite_inferior_atingimento, limite_superior, taxa].
APARTE_DEFAULT_FACTORS = {
    'movel': [[0.85, 0.8999, 0.03], [0.90, 0.9499, 0.05], [0.95, 0.9999, 0.12], [1.0, 999, 0.25]],
    'fixa': [[0.85, 0.8999, 0.03], [0.90, 0.9499, 0.06], [0.95, 0.9999, 0.15], [1.0, 999, 0.32]],
    'smartphones': [[0.85, 0.8999, 0.015], [0.90, 0.9499, 0.03], [0.95, 0.9999, 0.05], [1.0, 999, 0.10]],
    'eletronicos': [[0.85, 0.8999, 0.015], [0.90, 0.9499, 0.03], [0.95, 0.9999, 0.05], [1.0, 999, 0.10]],
    'essenciais': [[0.85, 0.8999, 0.015], [0.90, 0.9499, 0.03], [0.95, 0.9999, 0.05], [1.0, 999, 0.12]],
    'seguros': [[0.85, 0.8999, 0.015], [0.90, 0.9499, 0.03], [0.95, 0.9999, 0.06], [1.0, 999, 0.15]],
    'sva': [[0.85, 0.8999, 0.01], [0.90, 0.9499, 0.015], [0.95, 0.9999, 0.02], [1.0, 999, 0.03]],
}


def default_aparte_factors():
    """Callable usado como default do JSONField (cópia profunda dos fatores)."""
    import copy
    return copy.deepcopy(APARTE_DEFAULT_FACTORS)


class AParteCommissionConfig(models.Model):
    """Configuração do comissionamento "A parte" por usuário.

    O salário base é o multiplicador dos fatores por pilar (comissão_pilar =
    fator(atingimento_rede) × salário base). Persiste até ser alterado.
    """

    user = models.OneToOneField(
        'User',
        on_delete=models.CASCADE,
        related_name='aparte_commission_config',
        verbose_name="Usuário"
    )
    base_salary = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'),
        verbose_name="Salário Base",
        help_text="Valor base sobre o qual os fatores de cada pilar são aplicados"
    )
    factors = models.JSONField(
        default=default_aparte_factors, blank=True,
        verbose_name="Fatores por Pilar",
        help_text="Faixas de atingimento da rede por pilar: [min, max, taxa]"
    )
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Última atualização")
    updated_by = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='aparte_config_updates',
        verbose_name="Atualizado por"
    )

    class Meta:
        verbose_name = "Configuração de Comissionamento A parte"
        verbose_name_plural = "Configurações de Comissionamento A parte"
        ordering = ['user__first_name', 'user__last_name']

    def __str__(self):
        return f"A parte: {self.user.get_full_name()} (base R$ {self.base_salary})"


def get_media_storage():
    """Return media storage backend"""
    if getattr(settings, 'USE_S3', False):
        from core.storage import MediaStorage
        return MediaStorage()
    return None


def upload_sector_team_logo(instance, filename):
    """Define o caminho de upload para logos/escudos de times dos setores"""
    import os
    from django.utils import timezone
    ext = filename.split('.')[-1]
    new_filename = f"sector_{instance.id or 'new'}_{timezone.now().strftime('%Y%m%d_%H%M%S')}.{ext}"
    return os.path.join('sectors', 'team_logos', new_filename)


def upload_user_document(instance, filename):
    """Define o caminho de upload para documentos de colaboradores (pré-cadastro)."""
    import os
    from django.utils import timezone
    ext = filename.split('.')[-1] if '.' in filename else 'bin'
    new_filename = f"doc_{timezone.now().strftime('%Y%m%d_%H%M%S_%f')}.{ext}"
    return os.path.join('user_documents', str(instance.user_id or 'new'), new_filename)


class Sector(models.Model):
    name = models.CharField(max_length=100, verbose_name="Nome")
    description = models.TextField(blank=True, verbose_name="Descrição")
    adabas = models.CharField(
        max_length=30, blank=True, default='', verbose_name="ADABAS",
        help_text="Código ADABAS da loja (ex.: ESD0267-013). Vazio para setores que não possuem."
    )
    # Ligados ao ADABAS (planilha "Acompanhamento E.A" da Vivo): o CNPJ e o nome da loja no cadastro da Vivo.
    cnpj_vivo = models.CharField(max_length=18, blank=True, default='', db_default='', verbose_name="CNPJ Vivo",
                                 help_text="CNPJ da loja no cadastro da Vivo (ligado ao ADABAS).")
    nome_loja_vivo = models.CharField(max_length=120, blank=True, default='', db_default='',
                                      verbose_name="Nome loja (Vivo)",
                                      help_text='Nome da loja na Vivo, coluna "NOME LOJAS" (ex.: EA MASTERCEL SERRA VI ES).')
    team_logo = models.ImageField(
        upload_to=upload_sector_team_logo,
        storage=get_media_storage(),
        blank=True,
        null=True,
        verbose_name="Escudo/Logo do Time",
        help_text="Escudo ou logo do time do setor para o sistema de apostas"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "Setor"
        verbose_name_plural = "Setores"
        ordering = ['name']
    
    def __str__(self):
        return self.name


def upload_foto_setor(instance, filename):
    """``foto_setor.preparar`` sempre entrega JPEG; o nome muda a cada envio para o navegador não mostrar a antiga."""
    from django.utils import timezone
    return f"sectors/fotos/setor_{instance.setor_id}_{timezone.now().strftime('%Y%m%d_%H%M%S_%f')}.jpg"


class FotoSetor(models.Model):
    """A foto do setor (28/12/2026). Fica fora de ``Sector`` porque ``team_logo`` é o escudo do time da loja."""
    setor = models.OneToOneField(Sector, on_delete=models.CASCADE, related_name='foto', verbose_name='Setor')
    arquivo = models.ImageField(upload_to=upload_foto_setor, storage=get_media_storage(), max_length=200, verbose_name='Foto')
    enviada_por = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                    verbose_name='Enviada por')
    enviada_em = models.DateTimeField(auto_now=True, verbose_name='Enviada em')

    class Meta:
        verbose_name = 'Foto do setor'
        verbose_name_plural = 'Fotos dos setores'

    def __str__(self):
        return f'Foto de {self.setor}'


class User(AbstractUser):
    HIERARCHY_CHOICES = [
        ('PADRAO', 'Padrão'),
        ('ADMINISTRATIVO', 'Administrativo'),
        ('SUPERVISOR', 'Supervisor'),
        ('ADMIN', 'Administração'),
        ('SUPERADMIN', 'Superadmin'),
    ]
    
    email = models.EmailField(unique=True)
    popup_janela_experiencia = models.BooleanField(
        default=True, db_default=True, verbose_name="Popup de janela de experiência na home",
        help_text="Para quem recebe o popup \"Alertas de Janela de Experiência\": ligado por padrão; a pessoa desliga em Meu perfil.")
    menu_favoritos = models.JSONField(
        default=list, blank=True, verbose_name="Menus favoritos",
        help_text="Endereços dos itens do menu que a pessoa favoritou, na ordem escolhida (aparecem abaixo de Home e Power BI).")
    theme = models.CharField(
        max_length=5, default='light', verbose_name="Tema do portal",
        choices=[('light', 'Claro'), ('dark', 'Escuro')],
        help_text="Preferência de aparência. Fica no cadastro para acompanhar a pessoa em qualquer aparelho.")
    sectors = models.ManyToManyField(Sector, blank=True, verbose_name="Setores", related_name="users")
    sector = models.ForeignKey(Sector, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Setor Principal", help_text="Setor principal para compatibilidade", related_name="primary_users")
    hierarchy = models.CharField(max_length=20, choices=HIERARCHY_CHOICES, default='PADRAO', verbose_name="Hierarquia")
    balance_cs = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), verbose_name="Saldo C$")
    phone = models.CharField(max_length=20, blank=True, verbose_name="Telefone")
    disc_profile = models.CharField(max_length=5, blank=True, verbose_name="Perfil DISC", help_text="Perfil comportamental DISC (até 5 letras)")
    uniform_size_shirt = models.CharField(max_length=3, blank=True, verbose_name="Tamanho uniforme (Blusa)", help_text="Ex: P, M, G, GG")
    uniform_size_pants = models.CharField(max_length=3, blank=True, verbose_name="Tamanho uniforme (Calça)", help_text="Ex: P, M, G, GG, 38, 40")
    pcn = models.CharField(max_length=20, blank=True, verbose_name="PCN", help_text="Percentual CN importado das metas (sheet METAS CN REAL)")

    # Campos de dados pessoais/RH
    cpf = models.CharField(max_length=14, blank=True, verbose_name="CPF")
    pis = models.CharField(max_length=20, blank=True, verbose_name="PIS")
    birth_date = models.DateField(null=True, blank=True, verbose_name="Data de Nascimento")
    admission_date = models.DateField(null=True, blank=True, verbose_name="Data de Admissão")
    # Todo usuário novo nasce com a janela marcada (28/10/2026); quem não tem, desmarca na edição.
    has_experience_window = models.BooleanField(default=True, db_default=True, verbose_name="Se Há Janela de Experiencia")
    demission_date = models.DateField(null=True, blank=True, verbose_name="Data de Demissão")
    job_title = models.CharField(max_length=100, blank=True, verbose_name="Cargo")
    login_code = models.CharField(max_length=20, blank=True, verbose_name="Login/Código")
    pdv = models.CharField(max_length=100, blank=True, verbose_name="PDV")
    neighborhood = models.CharField(max_length=100, blank=True, verbose_name="Bairro")
    city = models.CharField(max_length=100, blank=True, verbose_name="Cidade")
    cep = models.CharField(max_length=9, blank=True, default='', verbose_name="CEP")

    # Vínculo com o Tangerino (Sólides Ponto). Preenchido pela sincronização,
    # que casa por CPF e, quando não há CPF dos dois lados, por nome. Vazio
    # significa "sem espelho lá" — o portal simplesmente não mostra ponto/férias
    # para essa pessoa, em vez de errar.
    tangerino_employee_id = models.IntegerField(
        null=True, blank=True, unique=True, db_index=True,
        verbose_name="ID do funcionário no Tangerino",
        help_text="Preenchido automaticamente pela sincronização; pode ser ajustado à mão.",
    )
    tangerino_synced_at = models.DateTimeField(
        null=True, blank=True, verbose_name="Vínculo com o Tangerino feito em")

    # Documento de identidade (RG)
    rg = models.CharField(max_length=20, blank=True, default='', verbose_name="RG")
    rg_issue_date = models.DateField(null=True, blank=True, verbose_name="Data de Emissão do RG")
    rg_issuer = models.CharField(max_length=50, blank=True, default='', verbose_name="Órgão Emissor do RG")

    # Título de eleitor
    voter_title = models.CharField(max_length=20, blank=True, default='', verbose_name="Título de Eleitor")
    voter_zone = models.CharField(max_length=10, blank=True, default='', verbose_name="Zona Eleitoral")
    voter_section = models.CharField(max_length=10, blank=True, default='', verbose_name="Seção Eleitoral")

    # Filiação
    father_name = models.CharField(max_length=150, blank=True, default='', verbose_name="Nome do Pai")
    mother_name = models.CharField(max_length=150, blank=True, default='', verbose_name="Nome da Mãe")

    # Cor/raça (classificação IBGE)
    SKIN_COLOR_CHOICES = [
        ('BRANCA', 'Branca'),
        ('PRETA', 'Preta'),
        ('PARDA', 'Parda'),
        ('AMARELA', 'Amarela'),
        ('INDIGENA', 'Indígena'),
    ]
    skin_color = models.CharField(
        max_length=10,
        choices=SKIN_COLOR_CHOICES,
        blank=True,
        default='',
        verbose_name="Cor/Raça"
    )

    # --- Dados pessoais complementares (ficha cadastral) ---
    SEX_CHOICES = [
        ('MASCULINO', 'Masculino'),
        ('FEMININO', 'Feminino'),
        ('INTERSEXO', 'Intersexo'),
    ]
    GENDER_CHOICES = [
        ('HOMEM', 'Homem'),
        ('MULHER', 'Mulher'),
        ('NAO_BINARIO', 'Não binário'),
        ('OUTRO', 'Outro'),
        ('NAO_INFORMAR', 'Prefiro não informar'),
    ]
    MARITAL_STATUS_CHOICES = [
        ('SOLTEIRO', 'Solteiro(a)'),
        ('CASADO', 'Casado(a)'),
        ('UNIAO_ESTAVEL', 'União estável'),
        ('SEPARADO', 'Separado(a)'),
        ('DIVORCIADO', 'Divorciado(a)'),
        ('VIUVO', 'Viúvo(a)'),
    ]
    EDUCATION_LEVEL_CHOICES = [
        ('FUND_INCOMPLETO', 'Ensino Fundamental incompleto'),
        ('FUND_COMPLETO', 'Ensino Fundamental completo'),
        ('MEDIO_INCOMPLETO', 'Ensino Médio incompleto'),
        ('MEDIO_COMPLETO', 'Ensino Médio completo'),
        ('SUPERIOR_INCOMPLETO', 'Ensino Superior incompleto'),
        ('SUPERIOR_COMPLETO', 'Ensino Superior completo'),
        ('POS', 'Pós-graduação'),
        ('MESTRADO', 'Mestrado'),
        ('DOUTORADO', 'Doutorado'),
    ]
    STATE_CHOICES = [
        ('AC', 'AC'), ('AL', 'AL'), ('AP', 'AP'), ('AM', 'AM'), ('BA', 'BA'),
        ('CE', 'CE'), ('DF', 'DF'), ('ES', 'ES'), ('GO', 'GO'), ('MA', 'MA'),
        ('MT', 'MT'), ('MS', 'MS'), ('MG', 'MG'), ('PA', 'PA'), ('PB', 'PB'),
        ('PR', 'PR'), ('PE', 'PE'), ('PI', 'PI'), ('RJ', 'RJ'), ('RN', 'RN'),
        ('RS', 'RS'), ('RO', 'RO'), ('RR', 'RR'), ('SC', 'SC'), ('SP', 'SP'),
        ('SE', 'SE'), ('TO', 'TO'),
    ]

    sex = models.CharField(max_length=12, choices=SEX_CHOICES, blank=True,
                           default='', verbose_name="Sexo")
    gender = models.CharField(max_length=14, choices=GENDER_CHOICES, blank=True,
                              default='', verbose_name="Gênero")
    marital_status = models.CharField(max_length=15, choices=MARITAL_STATUS_CHOICES,
                                      blank=True, default='', verbose_name="Estado Civil")
    birthplace = models.CharField(max_length=100, blank=True, default='',
                                  verbose_name="Naturalidade")
    nationality = models.CharField(max_length=60, blank=True, default='',
                                   verbose_name="Nacionalidade")
    education_level = models.CharField(max_length=22, choices=EDUCATION_LEVEL_CHOICES,
                                       blank=True, default='',
                                       verbose_name="Grau de Instrução")
    # Pergunta fechada, respondida no pré-cadastro. Guardar o "não" é o ponto:
    # lista de dependentes vazia também é o cadastro que ninguém preencheu, e
    # o RH precisa saber a diferença (salário-família, IR, plano).
    # db_default porque os outros servidores rodam o código já commitado
    # contra este mesmo banco: sem ele, um INSERT sem a coluna estoura.
    has_dependents = models.BooleanField(default=False, db_default=False,
                                         verbose_name="Possui dependentes")
    address = models.CharField(max_length=200, blank=True, default='',
                               verbose_name="Endereço")
    address_number = models.CharField(max_length=20, blank=True, default='',
                                      verbose_name="Número")
    address_complement = models.CharField(max_length=100, blank=True, default='',
                                          verbose_name="Complemento")
    state = models.CharField(max_length=2, choices=STATE_CHOICES, blank=True,
                             default='', verbose_name="Estado")

    # --- Vínculo / contratação ---
    CONTRACT_TYPE_CHOICES = [
        ('CLT', 'CLT'),
        ('PJ', 'PJ'),
    ]
    contract_type = models.CharField(max_length=3, choices=CONTRACT_TYPE_CHOICES,
                                     blank=True, default='',
                                     verbose_name="Modelo de Contratação")
    branch_cnpj = models.CharField(max_length=20, blank=True, default='',
                                   verbose_name="CNPJ Filial")
    # Empresa (razão social) à qual o colaborador está vinculado. Texto livre,
    # com sugestões das empresas já conhecidas (users/empresas_contratacao.py).
    # db_default: os outros servidores rodam o código antigo no mesmo banco.
    empresa_contratacao = models.CharField(max_length=150, blank=True, default='', db_default='',
                                           verbose_name="Empresa de contratação")
    salary = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        verbose_name="Salário",
        help_text="Salário do colaborador. Visível apenas para quem gerencia usuários.",
    )

    # --- Dados bancários ---
    # Uma chave só, na forma canônica do BC (CPF/CNPJ com dígitos, celular como
    # +55DDD…, e-mail e chave aleatória em minúsculas). O tipo não é um campo
    # porque os cinco formatos são disjuntos — dá para deduzir, e um campo a
    # menos é um campo a menos para o colaborador errar no pré-cadastro.
    pix_key = models.CharField(
        max_length=140, blank=True, default='', verbose_name="Chave PIX",
        help_text="CPF, CNPJ, celular, e-mail ou chave aleatória.",
    )

    avatar = models.ImageField(upload_to='avatars/', storage=get_media_storage(), blank=True, null=True, verbose_name="Avatar")
    profile_picture = models.ImageField(upload_to=upload_user_profile_photo, storage=get_media_storage(), blank=True, null=True)
    is_active = models.BooleanField(default=True, verbose_name="Ativo")

    # Situação operacional/RH do colaborador
    STATUS_ATIVO = 'ATIVO'
    STATUS_INATIVO = 'INATIVO'
    STATUS_AFASTADO = 'AFASTADO'
    STATUS_FERIAS = 'FERIAS'
    STATUS_CHOICES = [
        (STATUS_ATIVO, 'Ativo'),
        (STATUS_INATIVO, 'Inativo'),
        (STATUS_AFASTADO, 'Afastado'),
        (STATUS_FERIAS, 'Férias'),
    ]
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_ATIVO,
        db_index=True,
        verbose_name="Situação",
        help_text="Situação do colaborador: ativo, inativo, afastado ou de férias"
    )
    inactivation_reason = models.TextField(
        blank=True,
        default='',
        verbose_name="Motivo da Inativação"
    )
    leave_reason = models.TextField(
        blank=True,
        default='',
        verbose_name="Motivo do Afastamento"
    )
    leave_return_date = models.DateField(
        null=True,
        blank=True,
        verbose_name="Data de Retorno do Afastamento",
        help_text="Data prevista de retorno do colaborador afastado"
    )
    leave_attachment = models.FileField(
        upload_to='afastamentos/%Y/%m/',
        storage=get_media_storage(),
        blank=True,
        null=True,
        verbose_name="Anexo do Afastamento"
    )
    vacation_start_date = models.DateField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Início das Férias"
    )
    vacation_end_date = models.DateField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Fim das Férias"
    )

    @property
    def is_on_vacation(self):
        """Está de férias hoje (status Férias e data de hoje dentro do período)."""
        if self.status != self.STATUS_FERIAS:
            return False
        if not self.vacation_start_date or not self.vacation_end_date:
            # Marcado como férias sem período definido: considera em andamento.
            return True
        today = timezone.localdate()
        return self.vacation_start_date <= today <= self.vacation_end_date

    @property
    def vacation_days_remaining(self):
        """Dias restantes de férias (None quando não há período definido)."""
        if self.status != self.STATUS_FERIAS or not self.vacation_end_date:
            return None
        return (self.vacation_end_date - timezone.localdate()).days

    @property
    def pix_key_type(self):
        """Rótulo do tipo de chave PIX ('CPF', 'Celular'…) ou '' se não houver."""
        from .pix import ROTULOS, identificar
        _chave, tipo = identificar(self.pix_key)
        return ROTULOS.get(tipo, '')

    @property
    def pix_key_display(self):
        """A chave PIX com máscara, para leitura humana."""
        from .pix import formatar
        return formatar(self.pix_key)

    @property
    def cep_display(self):
        """O CEP como 00000-000, inclusive o de cadastro antigo gravado só com os dígitos."""
        cep = self.cep or ''
        return f'{cep[:5]}-{cep[5:]}' if len(cep) == 8 and cep.isascii() and cep.isdigit() else cep

    # Pré-cadastro (onboarding via link enviado ao novo colaborador)
    PRE_REG_NONE = 'NONE'
    PRE_REG_PENDING = 'PENDING'
    PRE_REG_COMPLETED = 'COMPLETED'
    PRE_REG_APPROVED = 'APPROVED'
    PRE_REG_REJECTED = 'REJECTED'
    PRE_REGISTRATION_CHOICES = [
        (PRE_REG_NONE, 'Cadastro normal'),
        (PRE_REG_PENDING, 'Pré-cadastro pendente'),
        (PRE_REG_COMPLETED, 'Pré-cadastro concluído'),
        (PRE_REG_APPROVED, 'Pré-cadastro aprovado'),
        (PRE_REG_REJECTED, 'Pré-cadastro reprovado'),
    ]
    pre_registration_status = models.CharField(
        max_length=20,
        choices=PRE_REGISTRATION_CHOICES,
        default=PRE_REG_NONE,
        db_index=True,
        verbose_name="Situação do Pré-cadastro"
    )
    pre_registration_token = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        unique=True,
        verbose_name="Token de Pré-cadastro"
    )
    pre_registration_created_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Data do Pré-cadastro"
    )
    pre_registration_completed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Data de Conclusão do Pré-cadastro"
    )
    pre_registration_rejection_reason = models.TextField(
        blank=True,
        default='',
        verbose_name="Motivo da Reprovação do Pré-cadastro"
    )
    pre_registration_extra_documents = models.ManyToManyField(
        'RequiredDocument',
        blank=True,
        related_name='adjustment_requests',
        verbose_name="Documentos Adicionais Solicitados"
    )
    pre_registration_reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Data da Análise do Pré-cadastro"
    )
    pre_registration_reviewed_by = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_pre_registrations',
        verbose_name="Analisado por"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username', 'first_name', 'last_name']
    
    class Meta:
        verbose_name = "Usuário"
        verbose_name_plural = "Usuários"
        ordering = ['first_name', 'last_name']
    
    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.email})"

    def save(self, *args, **kwargs):
        self.cpf = normalize_cpf(self.cpf)
        super().save(*args, **kwargs)
    
    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()
    
    @property
    def primary_sector(self):
        """Retorna o setor principal ou o primeiro setor da lista"""
        if self.sector:
            return self.sector
        return self.sectors.first()
    
    @property
    def all_sectors(self):
        """Retorna todos os setores do usuário"""
        return self.sectors.all()
    
    @property
    def sectors_display(self):
        """Retorna uma string com todos os setores separados por vírgula"""
        sectors = self.sectors.all()
        if sectors:
            return ", ".join([sector.name for sector in sectors])
        return "Nenhum setor"
    
    def is_in_sector(self, sector):
        """Verifica se o usuário pertence a um setor específico"""
        return self.sectors.filter(id=sector.id).exists()
    
    def add_sector(self, sector):
        """Adiciona um setor ao usuário"""
        self.sectors.add(sector)
        # Se não tem setor principal, define este como principal
        if not self.sector:
            self.sector = sector
            self.save()
    
    def remove_sector(self, sector):
        """Remove um setor do usuário"""
        self.sectors.remove(sector)
        # Se o setor removido era o principal, define outro como principal
        if self.sector == sector:
            self.sector = self.sectors.first()
            self.save()
    
    def _liberado(self, chave):
        """Liberação individual feita pelo SUPERADMIN (users/module_access)."""
        from .module_access import user_has_module
        return user_has_module(self, chave)

    def can_manage_users(self):
        """Abre a área de gestão de usuários (listar, conferir, exportar)."""
        return (self.hierarchy in ['ADMIN', 'SUPERADMIN', 'SUPERVISOR', 'ADMINISTRATIVO']
                or self._liberado('usuarios.gerenciar'))

    # Ordem das hierarquias, para "não posso mexer em quem está acima de mim".
    ESCALA_HIERARQUIA = {
        'PADRAO': 0,
        'ADMINISTRATIVO': 1,
        'SUPERVISOR': 2,
        'ADMIN': 3,
        'SUPERADMIN': 4,
    }

    @property
    def nivel_hierarquia(self):
        return self.ESCALA_HIERARQUIA.get(self.hierarchy, 0)

    def pode_ver_atestados(self):
        """Atestado é dado de saúde: só SUPERADMIN e quem é do RH/DP, por grupo ou pelo setor principal."""
        if self.is_superuser or self.hierarchy == 'SUPERADMIN':
            return True
        if self.sector_id and self.sector.name.strip().upper() in ('RH', 'DEPARTAMENTO PESSOAL', 'DP'):
            return True
        return self.communication_groups.filter(name__in=['RH', 'DP']).exists()

    def can_edit_users(self):
        """Abre a edição de cadastro de funcionário.

        SUPERADMIN e a hierarquia ADMINISTRAÇÃO. Continua fechada para o resto:
        o problema nunca foi enxergar a lista, era gente trocando setor, cargo e
        acesso sem necessidade.

        Poder abrir a tela não é poder editar qualquer um — quem manda nisso é
        `pode_editar_usuario`, que não deixa mexer em quem está acima.
        """
        return bool(self.is_superuser or self.hierarchy in ('SUPERADMIN', 'ADMIN'))

    def pode_editar_usuario(self, alvo):
        """Pode mexer no cadastro DESTA pessoa?

        Ninguém edita quem está acima de si na hierarquia — sem isso, a
        ADMINISTRAÇÃO poderia rebaixar um SUPERADMIN e assumir o portal. O
        SUPERADMIN passa por cima porque é o topo, e a pessoa sempre pode
        mexer no próprio cadastro.
        """
        if not self.can_edit_users():
            return False
        if alvo is None:
            return True
        if self.is_superuser or self.hierarchy == 'SUPERADMIN':
            return True
        if alvo.pk == self.pk:
            return True
        # Empate passa: dois da ADMINISTRAÇÃO se ajudam. O que não passa é
        # mexer em quem está acima.
        return alvo.nivel_hierarquia <= self.nivel_hierarquia and not alvo.is_superuser

    def pode_apagar_usuario(self, alvo):
        """Pode APAGAR esta pessoa do portal?

        Só o SUPERADMIN (a régua de `can_delete_users`). Ninguém apaga a si mesmo —
        sumiria o acesso de quem está mexendo, no meio da tela — e o superusuário do
        Django só é apagado por outro superusuário.
        """
        if not (self.is_superuser or self.can_delete_users()):
            return False
        if alvo is None or alvo.pk == self.pk:
            return False
        if alvo.is_superuser and not self.is_superuser:
            return False
        return True

    def can_manage_rh(self):
        """Administra os módulos de pessoal, junto com o SUPERADMIN.

        Vale para folha de ponto, documentos, contracheque, ponto da equipe,
        férias e escala. A hierarquia ADMINISTRAÇÃO faz esse trabalho no dia a
        dia e vinha esbarrando em tela de superadmin para tudo.

        A regra mora aqui porque seis telas em quatro apps fazem exatamente
        esta pergunta — seis cópias divergiriam na primeira mudança. O que
        continua fora: a configuração do módulo de ponto (liga/desliga, regras
        de bloqueio) e a edição do cadastro de funcionário, que seguem só com
        o SUPERADMIN.
        """
        return bool(self.is_superuser or self.hierarchy in ('SUPERADMIN', 'ADMIN')
                    or self._liberado('rh.gestao'))

    @property
    def calculated_balance_cs(self):
        """Calcula o saldo C$ baseado apenas em transações aprovadas"""
        from prizes.models import CSTransaction
        from django.db.models import Sum, Q
        
        # Somar créditos aprovados
        credits = CSTransaction.objects.filter(
            user=self,
            transaction_type__in=['CREDIT', 'ADJUSTMENT'],
            status='APPROVED',
            amount__gt=0
        ).aggregate(total=Sum('amount'))['total'] or 0
        
        # Somar débitos aprovados (valores negativos ou tipos DEBIT/REDEMPTION)
        debits = CSTransaction.objects.filter(
            user=self,
            status='APPROVED'
        ).filter(
            Q(transaction_type__in=['DEBIT', 'REDEMPTION']) |
            Q(amount__lt=0)
        ).aggregate(total=Sum('amount'))['total'] or 0
        
        return abs(credits) - abs(debits)

    def can_manage_prizes(self):
        return (self.hierarchy in ['ADMINISTRATIVO', 'SUPERVISOR', 'ADMIN', 'SUPERADMIN']
                or self._liberado('mercadinho.gerenciar'))

    def can_manage_cs(self):
        return (self.hierarchy in ['ADMINISTRATIVO', 'SUPERVISOR', 'ADMIN', 'SUPERADMIN']
                or self._liberado('cs.gerenciar'))

    def can_view_all_tickets(self):
        return self.hierarchy in ['ADMIN', 'SUPERADMIN'] or self._liberado('chamados.todos')

    def can_view_sector_tickets(self):
        return self.hierarchy in ['PADRAO', 'ADMINISTRATIVO', 'SUPERVISOR', 'ADMIN', 'SUPERADMIN']

    def can_create_communications(self):
        return (self.hierarchy in ['ADMINISTRATIVO', 'SUPERVISOR', 'ADMIN', 'SUPERADMIN']
                or self._liberado('comunicados.criar'))

    def can_edit_sector_categories(self):
        return (self.hierarchy in ['ADMINISTRATIVO', 'SUPERVISOR', 'ADMIN', 'SUPERADMIN']
                or self._liberado('categorias.editar'))

    def can_upload_files(self):
        return (self.hierarchy in ['ADMINISTRATIVO', 'SUPERVISOR', 'ADMIN', 'SUPERADMIN']
                or self._liberado('arquivos.enviar'))

    def can_access_management_panel(self):
        return (self.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']
                or self._liberado('painel.gestao'))

    def can_access_admin_panel(self):
        return self.hierarchy in ['ADMIN', 'SUPERADMIN'] or self._liberado('painel.admin')

    def can_view_reports(self):
        return (self.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']
                or self._liberado('relatorios.ver'))
    
    def can_manage_webhooks(self):
        return self.hierarchy in ['SUPERADMIN']

    def can_create_contestations(self):
        """Permite criação de contestações para SUPERVISOR+ ou PADRAO no grupo GERENTES."""
        if self.is_superuser:
            return True
        if self.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']:
            return True
        if self.hierarchy == 'PADRAO':
            return self.communication_groups.filter(name__iexact='GERENTES').exists()
        return False
    
    def can_delete_users(self):
        return self.hierarchy in ['SUPERADMIN']
    
    def can_delete_tickets(self):
        return self.hierarchy in ['SUPERADMIN']

    def can_delete_ticket_attachments(self):
        """Permite remover anexos de chamados para SUPERVISOR e hierarquias acima."""
        return self.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']

    def is_pre_registration_pending(self):
        """Colaborador criado via pré-cadastro que ainda não concluiu o preenchimento."""
        return self.pre_registration_status == self.PRE_REG_PENDING

    def needs_pre_registration_adjustment(self):
        """Pré-cadastro reprovado: o colaborador precisa corrigir e reenviar."""
        return self.pre_registration_status == self.PRE_REG_REJECTED

    def is_pre_registration_awaiting_review(self):
        """Pré-cadastro concluído e ainda sem análise do gestor."""
        return self.pre_registration_status == self.PRE_REG_COMPLETED

    def can_review_pre_registrations(self):
        """Quem pode aprovar/reprovar um pré-cadastro concluído."""
        return self.can_manage_users()

    def can_manage_required_documents(self):
        """Somente SUPERADMIN configura quais documentos são exigidos no pré-cadastro."""
        return self.hierarchy == 'SUPERADMIN'

    THEME_LIGHT = 'light'
    THEME_DARK = 'dark'
    THEME_CHOICES = [
        (THEME_LIGHT, 'Claro'),
        (THEME_DARK, 'Escuro'),
    ]

    def can_manage_user_photos(self):
        """Somente SUPERADMIN troca a foto de perfil de outra pessoa.

        Gerir usuários (ADMIN, SUPERVISOR, ADMINISTRATIVO) não dá esse direito:
        a foto é a identidade da pessoa dentro do portal, e trocá-la é diferente
        de editar um cadastro. O `is_superuser` entra junto para o administrador
        do Django não ficar de fora por causa da hierarquia.
        """
        return bool(self.is_superuser or self.hierarchy == 'SUPERADMIN')

    @classmethod
    def hierarchy_rank(cls, hierarchy):
        """Índice da hierarquia (0 = mais baixo). Retorna -1 se for inválida."""
        for index, (key, _label) in enumerate(cls.HIERARCHY_CHOICES):
            if key == hierarchy:
                return index
        return -1

    @property
    def hierarchy_level(self):
        """Nível numérico da hierarquia do próprio usuário."""
        return self.hierarchy_rank(self.hierarchy)

    def assignable_hierarchy_choices(self):
        """Hierarquias que este usuário pode atribuir (somente até o seu próprio nível)."""
        if self.is_superuser:
            return list(self.HIERARCHY_CHOICES)
        max_rank = self.hierarchy_level
        return [choice for index, choice in enumerate(self.HIERARCHY_CHOICES) if index <= max_rank]

    def can_assign_hierarchy(self, hierarchy):
        """Impede atribuir hierarquia acima da própria (evita autopromoção/escalonamento)."""
        if self.is_superuser:
            return True
        rank = self.hierarchy_rank(hierarchy)
        return rank != -1 and rank <= self.hierarchy_level

    def can_manage_hierarchy_of(self, other):
        """Não permite editar/gerenciar usuários de hierarquia superior à própria."""
        if self.is_superuser or not other or self.pk == other.pk:
            return True
        return self.hierarchy_level >= self.hierarchy_rank(other.hierarchy)


class RequiredDocument(models.Model):
    """Documento exigido no pré-cadastro. Lista global configurável pelo SUPERADMIN."""
    name = models.CharField(max_length=150, verbose_name="Nome do Documento")
    description = models.CharField(max_length=255, blank=True, default='', verbose_name="Descrição")
    is_required = models.BooleanField(default=True, verbose_name="Obrigatório")
    is_active = models.BooleanField(default=True, verbose_name="Ativo")
    use_as_profile_photo = models.BooleanField(
        default=False,
        verbose_name="Usar como foto de perfil",
        help_text=("Quando o colaborador enviar este documento, a imagem vira a foto de perfil "
                   "dele. Vale só para imagem (JPG, PNG, WEBP) — um PDF é guardado como "
                   "documento e a foto não muda."))
    order = models.PositiveIntegerField(default=0, verbose_name="Ordem de Exibição")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Documento Exigido"
        verbose_name_plural = "Documentos Exigidos"
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


CATEGORIA_DOC_PESSOAL, CATEGORIA_DOC_ADMISSIONAL, CATEGORIA_DOC_ATESTADO = 'PESSOAL', 'ADMISSIONAL', 'ATESTADO'
CATEGORIA_DOC_DECLARACAO, CATEGORIA_DOC_OUTROS = 'DECLARACAO', 'OUTROS'
CATEGORIAS_DOCUMENTO = [
    (CATEGORIA_DOC_PESSOAL, 'Documentos Pessoais'),
    (CATEGORIA_DOC_ADMISSIONAL, 'Documentos Admissionais'),
    (CATEGORIA_DOC_ATESTADO, 'Atestados'),
    (CATEGORIA_DOC_DECLARACAO, 'Declarações'),
    (CATEGORIA_DOC_OUTROS, 'Outros Documentos'),
]
# Sem categoria escolhida (documentos antigos e o pré-cadastro), vale o nome. Atestado primeiro:
# errar para o lado restrito é o erro barato.
_PALAVRAS_DA_CATEGORIA = [
    (CATEGORIA_DOC_ATESTADO, ('atestado', 'afastamento', 'licenca medica', 'laudo')),
    (CATEGORIA_DOC_DECLARACAO, ('declarac', 'justificativa')),
    (CATEGORIA_DOC_ADMISSIONAL, ('contrato', 'admiss', 'termo', 'ficha', 'aso', 'ctps', 'carteira de trabalho')),
    (CATEGORIA_DOC_PESSOAL, ('rg', 'cpf', 'cnh', 'identidade', 'residencia', 'certidao', 'titulo de eleitor',
                             'reservista', 'nascimento', 'casamento', 'foto', 'pis', 'vacina')),
]


def inferir_categoria_documento(nome):
    limpo = unicodedata.normalize('NFKD', str(nome or '')).encode('ascii', 'ignore').decode().lower()
    palavras = re.findall(r'[a-z0-9]+', limpo)
    texto = ' '.join(palavras)
    for categoria, chaves in _PALAVRAS_DA_CATEGORIA:
        for chave in chaves:
            # Siglas curtas só valem como palavra inteira: "rg" não pode casar com "cargo".
            if (chave in palavras) if len(chave) <= 3 else (chave in texto):
                return categoria
    return CATEGORIA_DOC_OUTROS


class UserDocument(models.Model):
    """Documento enviado por um colaborador (no pré-cadastro ou pelo gestor)."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='documents',
        verbose_name="Colaborador"
    )
    document_type = models.ForeignKey(
        RequiredDocument,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploads',
        verbose_name="Tipo de Documento"
    )
    document_name = models.CharField(
        max_length=150,
        blank=True,
        default='',
        verbose_name="Nome do Documento"
    )
    file = models.FileField(
        upload_to=upload_user_document,
        storage=get_media_storage(),
        verbose_name="Arquivo"
    )
    original_filename = models.CharField(max_length=255, blank=True, default='')
    file_size = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=255, blank=True, default='')
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploaded_user_documents',
        verbose_name="Enviado por"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    ORIGEM_PRE_CADASTRO, ORIGEM_POSTERIOR = 'PRE_CADASTRO', 'POSTERIOR'
    # Vazio nos documentos de antes do campo (e nos gravados por servidor ainda sem ele):
    # aí vale quem enviou — no pré-cadastro é a própria pessoa (ver do_pre_cadastro).
    origem = models.CharField(
        max_length=20, null=True, blank=True,
        choices=[(ORIGEM_PRE_CADASTRO, 'Enviado no pré-cadastro'), (ORIGEM_POSTERIOR, 'Adicionado depois')],
        verbose_name="Origem")
    # Vazio: a categoria sai do nome (`categoria_efetiva`), até alguém do RH/DP classificar.
    categoria = models.CharField(
        max_length=14, blank=True, default='', db_default='', choices=CATEGORIAS_DOCUMENTO,
        verbose_name="Categoria")

    class Meta:
        verbose_name = "Documento do Colaborador"
        verbose_name_plural = "Documentos dos Colaboradores"
        ordering = ['document_name', '-uploaded_at']

    def __str__(self):
        return f"{self.user} - {self.display_name}"

    @property
    def categoria_efetiva(self):
        return self.categoria or inferir_categoria_documento(self.display_name)

    @property
    def restrito(self):
        return self.categoria_efetiva == CATEGORIA_DOC_ATESTADO

    @property
    def do_pre_cadastro(self):
        if self.origem:
            return self.origem == self.ORIGEM_PRE_CADASTRO
        return bool(self.uploaded_by_id) and self.uploaded_by_id == self.user_id

    @property
    def display_name(self):
        if self.document_name:
            return self.document_name
        if self.document_type_id and self.document_type:
            return self.document_type.name
        return self.original_filename or 'Documento'

    @property
    def file_extension(self):
        import os
        source = self.original_filename or (self.file.name if self.file else '')
        return os.path.splitext(source)[1].lower()

    @property
    def is_image(self):
        return self.file_extension in ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp']

    @property
    def is_pdf(self):
        return self.file_extension == '.pdf'

    @property
    def is_video(self):
        return self.file_extension in ['.mp4', '.mov', '.m4v', '.webm', '.3gp', '.avi', '.mkv']

    @property
    def file_size_formatted(self):
        size = self.file_size or 0
        if size < 1024:
            return f"{size} bytes"
        elif size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        return f"{size / (1024 * 1024):.1f} MB"


class CategoriaDocumento(models.Model):
    """Categoria de documento criada pela tela, além das fixas (CATEGORIAS_DOCUMENTO).

    A chave ("CAT…") é o que vai em UserDocument.categoria e em PermissaoCategoriaDocumento;
    quem vê segue a mesma regra das fixas (users.documentos_acesso).
    """
    chave = models.CharField(max_length=14, unique=True, editable=False)
    nome = models.CharField(max_length=60, unique=True, verbose_name='Nome')
    criada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name='Criada por')
    criada_em = models.DateTimeField(auto_now_add=True)
    # Desativada: some da escolha (envio e reclassificação), mas os documentos dela continuam na seção dela.
    ativa = models.BooleanField(default=True, db_default=True, verbose_name='Ativa')

    class Meta:
        ordering = ['nome']
        verbose_name = 'Categoria de documento (criada pela tela)'
        verbose_name_plural = 'Categorias de documento (criadas pela tela)'

    def __str__(self):
        return self.nome

    def save(self, *args, **kwargs):
        if not self.chave:
            import secrets
            self.chave = 'CAT' + secrets.token_hex(4).upper()
        super().save(*args, **kwargs)


def categorias_documento(so_ativas=False):
    """As fixas e as criadas pela tela (antes de "Outros Documentos"), como [(chave, rótulo)].

    so_ativas=True tira as criadas que foram desativadas (é o que se oferece para escolher).
    """
    from django.db import transaction
    try:
        with transaction.atomic():      # savepoint: sem a tabela (migração pendente) valem só as fixas
            qs = CategoriaDocumento.objects.only('chave', 'nome')
            if so_ativas:
                qs = qs.filter(ativa=True)
            extras = [(c.chave, c.nome) for c in qs]
    except Exception:  # noqa: BLE001
        extras = []
    fixas = [c for c in CATEGORIAS_DOCUMENTO if c[0] != CATEGORIA_DOC_OUTROS]
    return fixas + extras + [c for c in CATEGORIAS_DOCUMENTO if c[0] == CATEGORIA_DOC_OUTROS]


class PermissaoCategoriaDocumento(models.Model):
    """Quem vê cada categoria de documento do colaborador. Sem linha, vale o padrão (ver users.documentos_acesso)."""
    GESTORES, RH_DP, SUPERADMIN = 'GESTORES', 'RH_DP', 'SUPERADMIN'
    ACESSOS = [(GESTORES, 'Quem gerencia cadastros'), (RH_DP, 'Só RH/DP e SUPERADMIN'), (SUPERADMIN, 'Só o SUPERADMIN')]

    categoria = models.CharField(max_length=14, choices=CATEGORIAS_DOCUMENTO, unique=True)
    acesso = models.CharField(max_length=12, choices=ACESSOS, default=GESTORES)
    # Gente que vê a categoria além da regra (precisa poder abrir o cadastro, como todo mundo).
    usuarios = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='+',
                                      verbose_name='Também veem')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Permissão de categoria de documento'
        verbose_name_plural = 'Permissões das categorias de documento'

    def __str__(self):
        return f'{self.get_categoria_display()}: {self.get_acesso_display()}'


class UserSession(models.Model):
    """Rastreia as sessões ativas de cada usuário (IP, localização e dispositivo).

    Cada registro está vinculado a uma sessão do Django (``django_session``)
    através de ``session_key``, permitindo listar quem está logado e derrubar
    sessões individualmente.
    """
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='active_sessions',
        verbose_name="Usuário"
    )
    session_key = models.CharField(
        max_length=40, unique=True, db_index=True, verbose_name="Chave da Sessão"
    )
    ip_address = models.GenericIPAddressField(
        null=True, blank=True, verbose_name="Endereço IP"
    )
    user_agent = models.TextField(blank=True, verbose_name="User Agent")
    location = models.CharField(
        max_length=255, blank=True, verbose_name="Localização"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Início da Sessão")
    last_activity = models.DateTimeField(auto_now=True, verbose_name="Última Atividade")

    class Meta:
        verbose_name = "Sessão de Usuário"
        verbose_name_plural = "Sessões de Usuários"
        ordering = ['-last_activity']

    def __str__(self):
        return f"{self.user.email} - {self.ip_address or 'IP desconhecido'}"

    @property
    def device_summary(self):
        """Resumo legível do navegador e sistema operacional a partir do user agent."""
        ua = (self.user_agent or '').lower()

        if 'windows' in ua:
            os_name = 'Windows'
        elif 'iphone' in ua or 'ipad' in ua:
            os_name = 'iOS'
        elif 'android' in ua:
            os_name = 'Android'
        elif 'mac os' in ua or 'macintosh' in ua:
            os_name = 'macOS'
        elif 'linux' in ua:
            os_name = 'Linux'
        elif ua:
            os_name = 'Outro'
        else:
            os_name = 'Desconhecido'

        if 'edg' in ua:
            browser = 'Edge'
        elif 'opr' in ua or 'opera' in ua:
            browser = 'Opera'
        elif 'chrome' in ua and 'chromium' not in ua:
            browser = 'Chrome'
        elif 'firefox' in ua:
            browser = 'Firefox'
        elif 'safari' in ua:
            browser = 'Safari'
        elif ua:
            browser = 'Navegador'
        else:
            browser = 'Desconhecido'

        return f"{browser} · {os_name}"

    @property
    def is_mobile(self):
        ua = (self.user_agent or '').lower()
        return any(k in ua for k in ['iphone', 'android', 'mobile', 'ipad'])

    @property
    def location_display(self):
        return self.location or 'Localização desconhecida'


class EmergencyContact(models.Model):
    """Contato de emergência do colaborador (até 3 por pessoa).

    Preenchido pelo próprio colaborador no pré-cadastro.
    """

    MAX_POR_USUARIO = 3

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='emergency_contacts',
        verbose_name="Colaborador",
    )
    name = models.CharField(max_length=150, verbose_name="Nome")
    phone = models.CharField(max_length=20, verbose_name="Telefone")
    relationship = models.CharField(
        max_length=60, verbose_name="Grau",
        help_text="Grau de parentesco/relação (ex.: mãe, cônjuge, irmão).",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Contato de Emergência"
        verbose_name_plural = "Contatos de Emergência"
        ordering = ['id']

    def __str__(self):
        return f"{self.name} ({self.relationship}) - {self.phone}"


class Dependent(models.Model):
    """Dependente do colaborador: nome e documento, no mesmo desenho do contato
    de emergência (linhas repetidas, preenchidas pela própria pessoa).

    Tabela à parte porque a quantidade é da pessoa, não do formulário — ele
    pediu "quantos tiver". A resposta fechada fica em ``User.has_dependents``.
    """

    MAX_POR_USUARIO = 10

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='dependents',
        verbose_name="Colaborador",
    )
    name = models.CharField(max_length=150, verbose_name="Nome")
    document = models.CharField(
        max_length=30, verbose_name="Documento",
        help_text="CPF ou número da certidão de nascimento.",
    )
    # Vazio nos dependentes cadastrados antes de 22/10/2026; o pré-cadastro passou a pedir.
    birth_date = models.DateField(null=True, blank=True, verbose_name="Data de nascimento")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Dependente"
        verbose_name_plural = "Dependentes"
        ordering = ['id']

    def __str__(self):
        return f"{self.name} ({self.document})"


class UserChangeLog(models.Model):
    """Uma linha por campo alterado no cadastro de um colaborador.

    Uma linha por campo, e não um registro por edição, porque a pergunta que se
    faz depois é sempre sobre um campo: "quem mudou o salário?", "quando esta
    pessoa virou inativa?". Guardar tudo num texto só obrigaria a ler edição por
    edição para responder isso.

    O valor fica como texto legível (o rótulo, não o código): quem consulta o
    histórico quer ler "Gerente", não "GERENTE_LOJA".
    """

    target = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='change_logs', verbose_name='Colaborador alterado')
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='user_changes_made', verbose_name='Alterado por')

    field = models.CharField(max_length=60, verbose_name='Campo')
    field_label = models.CharField(max_length=80, verbose_name='Nome do campo')
    old_value = models.TextField(blank=True, default='', verbose_name='Antes')
    new_value = models.TextField(blank=True, default='', verbose_name='Depois')

    ip = models.GenericIPAddressField(null=True, blank=True, verbose_name='IP')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Quando')

    class Meta:
        verbose_name = 'Alteração de cadastro'
        verbose_name_plural = 'Alterações de cadastro'
        ordering = ['-created_at', 'field_label']
        indexes = [
            models.Index(fields=['target', '-created_at']),
        ]

    def __str__(self):
        return f'{self.target}: {self.field_label} ({self.created_at:%d/%m/%Y %H:%M})'


class UserModuleAccess(models.Model):
    """Liberação individual de um módulo para um usuário (concede acesso extra).

    Grant-only: a presença da linha LIBERA aquele módulo para a pessoa,
    somando-se (OR) à regra normal de cada módulo (hierarquia/grupo/config).
    Nunca tira acesso — só concede. Quem mexe é o SUPERADMIN, pela tela de
    edição de usuário, que já é restrita a ele.

    A lista de chaves válidas e como cada uma é checada fica em
    ``users/module_access.py`` (uma única fonte, consumida pelo menu e pelas
    views de cada módulo).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='module_accesses', verbose_name='Usuário')
    module_key = models.CharField(max_length=50, db_index=True, verbose_name='Módulo')
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='module_grants_made', verbose_name='Liberado por')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Liberado em')

    class Meta:
        verbose_name = 'Acesso a módulo (individual)'
        verbose_name_plural = 'Acessos a módulos (individuais)'
        ordering = ['user__first_name', 'module_key']
        constraints = [
            models.UniqueConstraint(fields=['user', 'module_key'], name='uniq_user_module'),
        ]

    def __str__(self):
        return f'{self.user} → {self.module_key}'


class InformativoComissao(models.Model):
    """O material que explica como funciona o comissionamento.

    Uma pessoa pergunta "como é calculada a minha comissão?" e a resposta vive
    num PDF que alguém manda no WhatsApp. Aqui ela fica no portal, ao lado dos
    números, em qualquer visão do comissionamento.

    Pode ser um arquivo (PDF, imagem ou vídeo) **ou** um link — é comum a
    explicação já existir num vídeo gravado. Guardamos os dois campos e usamos
    o que estiver preenchido; `ativo` permite trocar o material sem perder o
    anterior.
    """

    class Tipo(models.TextChoices):
        PDF = 'PDF', 'PDF'
        IMAGEM = 'IMAGEM', 'Imagem'
        VIDEO = 'VIDEO', 'Vídeo'
        LINK = 'LINK', 'Link'

    titulo = models.CharField(
        max_length=120, default='Como funciona o Comissionamento?',
        verbose_name='Texto do botão',
        help_text='O que a pessoa lê no botão, em qualquer visão do comissionamento.')
    descricao = models.CharField(
        max_length=240, blank=True, verbose_name='Descrição (opcional)',
        help_text='Uma linha explicando o que é o material.')
    arquivo = models.FileField(
        upload_to='comissionamento/informativo/%Y/%m/', storage=get_media_storage(),
        blank=True, null=True, verbose_name='Arquivo (PDF, imagem ou vídeo)')
    link = models.URLField(blank=True, verbose_name='Ou um link',
                           help_text='Vídeo no YouTube/Drive, apresentação, página.')
    tipo = models.CharField(max_length=8, choices=Tipo.choices, default=Tipo.PDF,
                            verbose_name='Tipo')
    ativo = models.BooleanField(default=True, verbose_name='Mostrar no comissionamento')
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='informativos_comissao', verbose_name='Atualizado por')
    atualizado_em = models.DateTimeField(auto_now=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Informativo do comissionamento'
        verbose_name_plural = 'Informativos do comissionamento'
        ordering = ['-atualizado_em']

    def __str__(self):
        return self.titulo

    @property
    def destino(self):
        """Para onde o botão leva: o arquivo guardado ou o link informado."""
        if self.arquivo:
            try:
                return self.arquivo.url
            except Exception:                            # noqa: BLE001
                return ''
        return self.link or ''

    @classmethod
    def vigente(cls):
        """O informativo que está no ar, ou None.

        Engole erro de banco de propósito: enquanto a migration não roda nos
        outros servidores, a tela de comissionamento não pode cair por causa
        de um botão.
        """
        try:
            return cls.objects.filter(ativo=True).first()
        except Exception:                                # noqa: BLE001
            return None


class ValidacaoHC(models.Model):
    """A conferência mensal do quadro de uma loja.

    Todo começo de mês o coordenador confere o HC das lojas dele: quem entrou,
    quem saiu, quem continua. Antes isso era planilha e conversa; aqui fica
    registrado quem conferiu, quando e com que quadro — e, no mês seguinte, dá
    para comparar.

    Uma validação por loja e por mês (`referencia` é sempre o dia 1º).
    """

    setor = models.ForeignKey(
        Sector, on_delete=models.CASCADE, related_name='validacoes_hc',
        verbose_name='Loja')
    referencia = models.DateField(verbose_name='Mês de referência',
                                  help_text='Sempre o dia 1º do mês conferido.')
    validado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='validacoes_hc', verbose_name='Quem validou')
    validado_em = models.DateTimeField(auto_now_add=True, verbose_name='Validado em')
    quantidade = models.PositiveSmallIntegerField(
        default=0, verbose_name='Quadro no momento da validação',
        help_text='Quantos colaboradores ativos a loja tinha quando foi conferida.')
    observacao = models.CharField(max_length=300, blank=True, verbose_name='Observação')

    class Meta:
        verbose_name = 'Validação de HC'
        verbose_name_plural = 'Validações de HC'
        ordering = ['-referencia', 'setor__name']
        constraints = [
            models.UniqueConstraint(fields=['setor', 'referencia'], name='uniq_hc_setor_mes'),
        ]

    def __str__(self):
        return f'{self.setor} — {self.referencia:%m/%Y}'


class CoordenacaoComercial(models.Model):
    """Quem é o(a) coordenador(a) de cada coordenação da planilha de comissão.

    Desde outubro/2026 a coluna "COORDENADOR (A)" da planilha (e a COORDENAÇÃO
    das bases de pagamento e exclusão) traz a coordenação — GRANDE VITÓRIA,
    INTERIOR ES/RJ, SERRA ou SP — e não mais o primeiro nome de quem coordena.
    O SUPERADMIN liga cada uma a um usuário em /users/commission/coordenacoes/;
    é por essa ligação que o cartão do coordenador acha as lojas e as vendas.
    """

    nome = models.CharField(max_length=60, unique=True, verbose_name='Coordenação')
    coordenador = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='coordenacoes_comerciais', verbose_name='Coordenador(a)')
    ordem = models.PositiveSmallIntegerField(default=0)
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Atualizado por')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['ordem', 'nome']
        verbose_name = 'Coordenação comercial'
        verbose_name_plural = 'Coordenações comerciais'

    def __str__(self):
        return self.nome
