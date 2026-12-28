"""Quadro de HC loja a loja (só SUPERADMIN).

O quadro NÃO guarda as pessoas: ele lê o cadastro (``users.User``: loja =
``sector``, cargo = ``job_title``, nome). Por isso o que muda no cadastro já
aparece aqui, quem entra no portal já cai no quadro da loja dele, e o que se
muda aqui grava direto no cadastro (com o mesmo histórico de alterações).

Aqui ficam só as coisas que o cadastro não tem: as carteiras (grupos de lojas
de cada coordenação), as observações, as vagas em aberto e as movimentações —
as aplicadas (histórico) e as agendadas (com lembrete 2 dias antes).
"""
from django.conf import settings
from django.db import models


class Carteira(models.Model):
    nome = models.CharField(max_length=120)
    coordenador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='carteiras_hc')
    coordenador_nome = models.CharField('Coordenação (texto)', max_length=120, blank=True,
                                        help_text='Usado quando a coordenação não tem usuário ligado.')
    lojas = models.ManyToManyField('users.Sector', blank=True, related_name='carteiras_hc')
    ordem = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['ordem', 'nome']
        verbose_name = 'Carteira'
        verbose_name_plural = 'Carteiras'

    def __str__(self):
        return self.nome

    @property
    def coordenacao(self):
        if self.coordenador_id:
            return self.coordenador.get_full_name() or self.coordenador.username
        return self.coordenador_nome


class ObservacaoHC(models.Model):
    colaborador = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='observacao_hc')
    texto = models.CharField(max_length=500, blank=True)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Observação do quadro'
        verbose_name_plural = 'Observações do quadro'

    def __str__(self):
        return self.texto[:60]


class VagaHC(models.Model):
    setor = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='vagas_hc')
    cargo = models.CharField(max_length=100)
    observacao = models.CharField(max_length=300, blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    fechada_em = models.DateTimeField(null=True, blank=True)
    fechada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')

    class Meta:
        ordering = ['setor__name', 'cargo']
        verbose_name = 'Vaga em aberto'
        verbose_name_plural = 'Vagas em aberto'

    def __str__(self):
        return f'Vaga {self.cargo} · {self.setor}'


class MovimentacaoHC(models.Model):
    """Uma movimentação de quadro: aplicada na hora ou agendada para uma data."""
    AGENDADA, APLICADA, CANCELADA = 'AGENDADA', 'APLICADA', 'CANCELADA'
    # Rascunho (28/12/2026): montada na tela e ainda não confirmada. Todos que gerenciam veem e podem confirmar;
    # não muda o cadastro, não conta no quadro oficial, não gera lembrete e não vai para o Acess.
    RASCUNHO = 'RASCUNHO'
    SITUACOES = [(RASCUNHO, 'Rascunho'), (AGENDADA, 'Agendada'), (APLICADA, 'Aplicada'), (CANCELADA, 'Cancelada')]

    colaborador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                                    related_name='movimentacoes_hc')
    data = models.DateField('Data da movimentação')
    # O que muda (vazio = não muda)
    novo_setor = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    novo_cargo = models.CharField(max_length=100, blank=True)
    novo_nome = models.CharField(max_length=150, blank=True)
    desligar = models.BooleanField(default=False)
    lembrete = models.CharField('Lembrete livre', max_length=200, blank=True,
                                help_text='Movimentação que só avisa (nada muda no cadastro).')
    observacao = models.CharField(max_length=500, blank=True)
    # Como estava quando a movimentação foi criada (o histórico lê daqui)
    setor_origem = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    cargo_origem = models.CharField(max_length=100, blank=True)
    nome_origem = models.CharField(max_length=150, blank=True)
    resumo = models.CharField(max_length=300, blank=True)
    simulacao = models.JSONField(default=dict, blank=True, help_text='O resultado da simulação confirmada.')

    situacao = models.CharField(max_length=10, choices=SITUACOES, default=AGENDADA, db_index=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    aplicado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    aplicado_em = models.DateTimeField(null=True, blank=True)
    cancelado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    cancelado_em = models.DateTimeField(null=True, blank=True)
    lembrete_2d_em = models.DateTimeField(null=True, blank=True)
    lembrete_dia_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['data', 'id']
        verbose_name = 'Movimentação de quadro'
        verbose_name_plural = 'Movimentações de quadro'
        indexes = [models.Index(fields=['situacao', 'data'])]

    def __str__(self):
        return self.resumo or f'Movimentação {self.pk}'


FUNCOES = [('Coordenação', 'Coordenação'), ('Gerente', 'Gerente'), ('Gerente operacional', 'Gerente operacional'),
           ('Administrativo', 'Administrativo'), ('Recepção', 'Recepção'), ('Consultor pleno', 'Consultor pleno'),
           ('Consultor', 'Consultor'), ('Sniper / itinerante', 'Sniper / itinerante'), ('Outros', 'Outros')]


class AjusteHC(models.Model):
    """Ajuste manual de uma pessoa no quadro — sem mexer no cadastro.

    Para quando o cadastro não conta a verdade do quadro: a gerente que tem
    cargo de consultor, quem está com demissão antiga no cadastro mas trabalha,
    quem fica numa loja mas está lotado em outra, quem não entra na conta.
    """
    AUTO, INCLUIR, EXCLUIR = 'AUTO', 'INCLUIR', 'EXCLUIR'
    SITUACOES = [(AUTO, 'Pelo cadastro'), (INCLUIR, 'Contar no quadro'), (EXCLUIR, 'Não contar no quadro')]

    colaborador = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ajuste_hc')
    funcao = models.CharField('Função no quadro', max_length=30, choices=FUNCOES, blank=True,
                              help_text='Vazio = pelo cargo do cadastro.')
    setor = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                              verbose_name='Loja no quadro', help_text='Vazio = a loja do cadastro.')
    situacao = models.CharField(max_length=8, choices=SITUACOES, default=AUTO)
    motivo = models.CharField(max_length=300, blank=True)
    # Afastado (01/12/2026): licença, INSS… Só muda a aparência — a pessoa fica esmaecida no quadro e
    # continua contando como sempre (quem decide a conta é a ``situacao``).
    AFASTAMENTOS = [
        ('LICENCA_MATERNIDADE', 'Licença-maternidade'),
        ('LICENCA_PATERNIDADE', 'Licença-paternidade'),
        ('LICENCA_MEDICA', 'Licença médica / INSS'),
        ('ACIDENTE', 'Acidente de trabalho'),
        ('OUTRO', 'Outro afastamento'),
    ]
    afastamento = models.CharField('Afastado', max_length=30, choices=AFASTAMENTOS, blank=True, default='',
                                   db_default='', help_text='Vazio = não está afastado.')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Ajuste manual do quadro'
        verbose_name_plural = 'Ajustes manuais do quadro'

    def __str__(self):
        return f'Ajuste de {self.colaborador}'


class HCPrevisto(models.Model):
    """Quantas pessoas de cada função a loja deveria ter (o HC ideal), digitado à mão."""
    setor = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='hc_previsto')
    funcao = models.CharField(max_length=30, choices=FUNCOES)
    quantidade = models.PositiveSmallIntegerField(default=0)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['setor', 'funcao'], name='hc_previsto_unico')]
        verbose_name = 'HC previsto'
        verbose_name_plural = 'HC previsto'


class AcessoQuadroHC(models.Model):
    """Quem o SUPERADMIN liberou para ver ou gerenciar o quadro. O SUPERADMIN entra sempre."""
    GERENCIAR, VER = 'GERENCIAR', 'VER'
    PAPEIS = [(GERENCIAR, 'Gerenciar'), (VER, 'Ver')]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='acesso_quadro_hc', verbose_name='Pessoa')
    papel = models.CharField(max_length=10, choices=PAPEIS, default=VER, verbose_name='Papel')
    liberado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name='Liberado por')
    liberado_em = models.DateTimeField(auto_now=True, verbose_name='Liberado em')

    class Meta:
        verbose_name = 'Acesso ao Quadro de HC'
        verbose_name_plural = 'Acessos ao Quadro de HC'

    def __str__(self):
        return f'{self.user} · {self.get_papel_display()}'


class MetaProporcional(models.Model):
    """Quanto da meta cheia o consultor recebe (100%, 80% ou 60%) — usado ao dividir a meta da loja.

    Sem linha aqui = meta de 100%. A divisão em si mora no Gerenciamento de metas
    (``gestao_metas.servicos.dividir_meta_loja``).
    """
    CHEIA = 100
    PERCENTUAIS = [(100, 'Meta de 100%'), (80, 'Meta de 80%'), (60, 'Meta de 60%')]

    # 01/12/2026: além de 100/80/60%, "Proporcional" (meta cheia ÷ dias úteis do mês × dias úteis que a
    # pessoa vai trabalhar) e "Sem meta" (fica fora da divisão da loja).
    PERCENTUAL, PROPORCIONAL, SEM_META = '', 'PROPORCIONAL', 'SEM_META'
    MODOS = [(PERCENTUAL, 'Percentual'), (PROPORCIONAL, 'Proporcional (dias úteis)'), (SEM_META, 'Sem meta')]

    colaborador = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                       related_name='meta_proporcional_hc')
    percentual = models.PositiveSmallIntegerField(choices=PERCENTUAIS, default=CHEIA)
    modo = models.CharField(max_length=12, choices=MODOS, blank=True, default='', db_default='')
    dias_uteis = models.PositiveSmallIntegerField(null=True, blank=True, help_text='Proporcional: dias úteis que vai trabalhar.')
    dias_uteis_mes = models.PositiveSmallIntegerField(null=True, blank=True, help_text='Proporcional: dias úteis do mês.')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Meta proporcional do consultor'
        verbose_name_plural = 'Metas proporcionais dos consultores'

    def __str__(self):
        return f'{self.colaborador} · {self.rotulo}'

    @property
    def fator(self):
        """Quanto da meta cheia (Decimal 0–100, em %): sem meta = 0; proporcional = DU ÷ DU do mês."""
        from decimal import Decimal
        if self.modo == self.SEM_META:
            return Decimal(0)
        if self.modo == self.PROPORCIONAL:
            if not self.dias_uteis or not self.dias_uteis_mes:
                return Decimal(0)
            return min(Decimal(100), Decimal(100) * self.dias_uteis / self.dias_uteis_mes)
        return Decimal(self.percentual)

    @property
    def rotulo(self):
        if self.modo == self.SEM_META:
            return 'Sem meta'
        if self.modo == self.PROPORCIONAL:
            return f'Proporcional · {self.dias_uteis or 0} de {self.dias_uteis_mes or 0} DU'
        return f'Meta de {self.percentual}%'


class FotoQuadroHC(models.Model):
    """O quadro como estava no dia (18/12/2026): salvo todo dia às 23h, para o filtro de dia e mês.

    ``dados`` é um resumo do ``servicos.montar_quadro`` (carteira → loja → pessoas, com a conta de cada loja
    e os desligados do mês), sem nada que mude depois (observação, histórico).
    """
    ORIGENS = [('23H', 'Às 23h'), ('ATRASADA', 'Na manhã seguinte (ninguém abriu o portal às 23h)'),
               ('MANUAL', 'À mão')]

    dia = models.DateField(unique=True)
    dados = models.JSONField(default=dict)
    pessoas = models.PositiveIntegerField(default=0)
    origem = models.CharField(max_length=10, choices=ORIGENS, default='23H')
    salva_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Foto do Quadro de HC'
        verbose_name_plural = 'Fotos do Quadro de HC'
        ordering = ['-dia']

    def __str__(self):
        return f'Quadro de HC em {self.dia:%d/%m/%Y}'
