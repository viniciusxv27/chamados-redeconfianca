"""Rescisões (13/12/2026): o caminho de cada desligamento até o pagamento e os documentos finais.

Fluxo:
1. DP preenche a rescisão (filial, colaborador, motivo, tipo de aviso, data do desligamento…) e anexa
   os documentos de conferência — os dados da ficha do colaborador vêm do cadastro do portal;
2. Gestores aprovadores conferem e aprovam (ou devolvem com o motivo) — só os da sua alçada (lojas);
3. Contas a Pagar paga e anexa o comprovante (ou devolve com o motivo);
4. DP anexa os documentos finais (TRCT assinado, recibo do eSocial, FGTS…) e a rescisão se encerra.

Cada passo só anda com os campos essenciais e os documentos exigidos; tudo fica na linha do tempo.
Os prazos legais (pagamento em 10 dias — CLT art. 477 §6º; eSocial S-2299 até o 10º dia; aviso prévio
proporcional — Lei 12.506/2011) e os operacionais (configuráveis) são calculados em ``prazos.py``.
"""
import os
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from tickets.models import get_media_storage


class AcessoRescisoes(models.Model):
    DP = 'DP'
    GESTOR = 'GESTOR'
    CONTAS_PAGAR = 'CONTAS_PAGAR'
    PAPEIS = [(DP, 'Departamento Pessoal (lança e anexa)'), (GESTOR, 'Gestor aprovador (confere e aprova)'),
              (CONTAS_PAGAR, 'Contas a Pagar (paga e anexa o comprovante)')]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='acesso_rescisoes', verbose_name='Pessoa')
    papel = models.CharField(max_length=14, choices=PAPEIS, default=DP, verbose_name='Papel')
    # Alçada do gestor: vazio = todas as lojas.
    lojas = models.ManyToManyField('users.Sector', blank=True, related_name='+', verbose_name='Lojas (alçada)')
    liberado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Acesso às rescisões'
        verbose_name_plural = 'Acessos às rescisões'
        ordering = ['papel', 'user__first_name', 'user__last_name']

    def __str__(self):
        return f'{self.user} — {self.get_papel_display()}'


class TipoDocumento:
    AVISO = 'AVISO'
    TRCT = 'TRCT'
    CALCULO = 'CALCULO'
    ASO = 'ASO'
    FGTS = 'FGTS'
    ESOCIAL = 'ESOCIAL'
    TRCT_ASSINADO = 'TRCT_ASSINADO'
    COMPROVANTE = 'COMPROVANTE'
    OUTRO = 'OUTRO'
    CHOICES = [
        (AVISO, 'Aviso prévio / pedido de demissão assinado'),
        (TRCT, 'TRCT para conferência'),
        (CALCULO, 'Memória de cálculo'),
        (ASO, 'ASO demissional'),
        (FGTS, 'Guia do FGTS rescisório'),
        (ESOCIAL, 'Recibo do eSocial (S-2299)'),
        (TRCT_ASSINADO, 'TRCT assinado'),
        (COMPROVANTE, 'Comprovante de pagamento'),
        (OUTRO, 'Outro documento'),
    ]
    ROTULOS = dict(CHOICES)
    # O que o DP anexa (o comprovante é do Contas a Pagar).
    DO_DP = [AVISO, TRCT, CALCULO, ASO, FGTS, ESOCIAL, TRCT_ASSINADO, OUTRO]


class ConfigRescisoes(models.Model):
    """Prazos operacionais e documentos exigidos (uma linha só; o SUPERADMIN edita)."""
    dias_envio_dp = models.PositiveSmallIntegerField(
        'DP envia para aprovação em até (dias após o desligamento)', default=2)
    antecedencia_contas_pagar = models.PositiveSmallIntegerField(
        'Contas a Pagar recebe com (dias de antecedência do prazo de pagamento)', default=3)
    dias_alerta = models.PositiveSmallIntegerField('Alerta de "vencendo" quando faltam (dias)', default=2)
    aprovacoes_necessarias = models.PositiveSmallIntegerField('Aprovações de gestores necessárias', default=1)
    antecipar_dia_util = models.BooleanField(
        'Prazo legal em fim de semana/feriado antecipa para o dia útil anterior', default=True)
    docs_envio = models.JSONField('Documentos exigidos para enviar à aprovação', default=list, blank=True)
    docs_encerramento = models.JSONField('Documentos exigidos para encerrar', default=list, blank=True)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    PADRAO_ENVIO = [TipoDocumento.TRCT]
    PADRAO_ENCERRAMENTO = [TipoDocumento.TRCT_ASSINADO, TipoDocumento.ESOCIAL]

    class Meta:
        verbose_name = 'Configuração das rescisões'
        verbose_name_plural = 'Configuração das rescisões'

    @classmethod
    def atual(cls):
        cfg = cls.objects.order_by('id').first()
        if cfg is None:
            cfg = cls.objects.create(docs_envio=list(cls.PADRAO_ENVIO),
                                     docs_encerramento=list(cls.PADRAO_ENCERRAMENTO))
        return cfg


class Rescisao(models.Model):
    RASCUNHO = 'RASCUNHO'
    DEVOLVIDA = 'DEVOLVIDA'
    APROVACAO = 'APROVACAO'
    PAGAMENTO = 'PAGAMENTO'
    FINALIZACAO = 'FINALIZACAO'
    ENCERRADA = 'ENCERRADA'
    CANCELADA = 'CANCELADA'
    STATUS = [
        (RASCUNHO, 'Em preenchimento (DP)'),
        (DEVOLVIDA, 'Devolvida para correção (DP)'),
        (APROVACAO, 'Conferência dos gestores'),
        (PAGAMENTO, 'Contas a Pagar'),
        (FINALIZACAO, 'Documentos finais (DP)'),
        (ENCERRADA, 'Encerrada'),
        (CANCELADA, 'Cancelada'),
    ]
    COM_DP = (RASCUNHO, DEVOLVIDA, FINALIZACAO)
    ABERTAS = (RASCUNHO, DEVOLVIDA, APROVACAO, PAGAMENTO, FINALIZACAO)

    SEM_JUSTA_CAUSA = 'SEM_JUSTA_CAUSA'
    JUSTA_CAUSA = 'JUSTA_CAUSA'
    PEDIDO_DEMISSAO = 'PEDIDO_DEMISSAO'
    ACORDO = 'ACORDO'
    FIM_EXPERIENCIA = 'FIM_EXPERIENCIA'
    ANTECIPA_EXP_EMPREGADOR = 'ANTECIPA_EXP_EMPREGADOR'
    ANTECIPA_EXP_EMPREGADO = 'ANTECIPA_EXP_EMPREGADO'
    FALECIMENTO = 'FALECIMENTO'
    OUTRO = 'OUTRO'
    MOTIVOS = [
        (SEM_JUSTA_CAUSA, 'Dispensa sem justa causa'),
        (JUSTA_CAUSA, 'Dispensa por justa causa'),
        (PEDIDO_DEMISSAO, 'Pedido de demissão'),
        (ACORDO, 'Acordo entre as partes (art. 484-A)'),
        (FIM_EXPERIENCIA, 'Término do contrato de experiência'),
        (ANTECIPA_EXP_EMPREGADOR, 'Antecipação do fim da experiência pela empresa'),
        (ANTECIPA_EXP_EMPREGADO, 'Antecipação do fim da experiência pelo colaborador'),
        (FALECIMENTO, 'Falecimento'),
        (OUTRO, 'Outro'),
    ]

    TRABALHADO = 'TRABALHADO'
    INDENIZADO = 'INDENIZADO'
    DISPENSADO = 'DISPENSADO'
    NAO_SE_APLICA = 'NAO_SE_APLICA'
    AVISOS = [
        (TRABALHADO, 'Aviso trabalhado'),
        (INDENIZADO, 'Aviso indenizado'),
        (DISPENSADO, 'Aviso dispensado (pedido de demissão)'),
        (NAO_SE_APLICA, 'Sem aviso prévio'),
    ]

    PIX = 'PIX'
    TRANSFERENCIA = 'TRANSFERENCIA'
    OUTRA_FORMA = 'OUTRA'
    FORMAS = [(PIX, 'PIX'), (TRANSFERENCIA, 'Transferência bancária'), (OUTRA_FORMA, 'Outra')]

    # Quem sai — os dados da ficha ficam copiados (o cadastro do portal muda depois do desligamento).
    colaborador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='rescisoes', verbose_name='Colaborador')
    nome = models.CharField('Nome do colaborador', max_length=200)
    cpf = models.CharField('CPF', max_length=14, blank=True)
    cargo = models.CharField('Cargo', max_length=100, blank=True)
    admissao = models.DateField('Data de admissão', null=True, blank=True)
    salario = models.DecimalField('Salário', max_digits=10, decimal_places=2, null=True, blank=True)
    filial = models.ForeignKey('users.Sector', on_delete=models.PROTECT, related_name='+', verbose_name='Filial')
    cnpj_filial = models.CharField('CNPJ da filial', max_length=20, blank=True)
    empresa = models.CharField('Empresa de contratação', max_length=150, blank=True)

    # O desligamento.
    motivo = models.CharField('Motivo do desligamento', max_length=24, choices=MOTIVOS)
    tipo_aviso = models.CharField('Tipo de aviso', max_length=14, choices=AVISOS)
    data_aviso = models.DateField('Data do aviso', null=True, blank=True)
    data_desligamento = models.DateField('Data do desligamento (fim do contrato)')
    observacao = models.TextField('Observações do DP', max_length=3000, blank=True)

    # O pagamento.
    valor_liquido = models.DecimalField('Valor líquido a pagar', max_digits=12, decimal_places=2, null=True,
                                        blank=True)
    forma_pagamento = models.CharField('Forma de pagamento', max_length=14, choices=FORMAS, default=PIX)
    dados_pagamento = models.CharField('Dados para o pagamento (chave PIX ou banco/agência/conta)',
                                       max_length=300, blank=True)
    pago_em = models.DateField('Pago em', null=True, blank=True)
    valor_pago = models.DecimalField('Valor pago', max_digits=12, decimal_places=2, null=True, blank=True)

    # De onde veio: pedido de desligamento agendado no Acess (opcional).
    pedido_acess = models.ForeignKey('acess.PedidoDesligamento', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='rescisoes', verbose_name='Pedido de desligamento (Acess)')

    status = models.CharField(max_length=12, choices=STATUS, default=RASCUNHO, db_index=True)
    rodada = models.PositiveSmallIntegerField(default=1, help_text='Sobe a cada reenvio para aprovação.')
    ultima_devolucao = models.TextField('Motivo da última devolução', blank=True)
    enviada_em = models.DateTimeField(null=True, blank=True)
    aprovada_em = models.DateTimeField(null=True, blank=True)
    encerrada_em = models.DateTimeField(null=True, blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Rescisão'
        verbose_name_plural = 'Rescisões'
        ordering = ['data_desligamento', 'id']
        indexes = [models.Index(fields=['status', 'data_desligamento'])]

    def __str__(self):
        return f'Rescisão #{self.pk} — {self.nome}'

    @property
    def aberta(self):
        return self.status in self.ABERTAS


def _caminho_documento(instancia, nome):
    # Nome impossível de adivinhar: o arquivo só sai pela view que confere o acesso.
    extensao = os.path.splitext(nome or '')[1].lower()[:8]
    return f'rescisoes/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{extensao}'


class Documento(models.Model):
    rescisao = models.ForeignKey(Rescisao, on_delete=models.CASCADE, related_name='documentos')
    tipo = models.CharField(max_length=14, choices=TipoDocumento.CHOICES)
    arquivo = models.FileField(upload_to=_caminho_documento, storage=get_media_storage(), max_length=300)
    nome_original = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=120, blank=True)
    tamanho = models.PositiveIntegerField(default=0)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    enviado_em = models.DateTimeField(auto_now_add=True)
    # Tirado pelo DP: some da conta de exigidos, mas fica no histórico (e no storage).
    removido = models.BooleanField(default=False)

    class Meta:
        ordering = ['enviado_em', 'id']

    @property
    def extensao(self):
        return os.path.splitext(self.nome_original or self.arquivo.name or '')[1].lower()


class Evento(models.Model):
    CRIOU = 'CRIOU'
    EDITOU = 'EDITOU'
    ANEXOU = 'ANEXOU'
    REMOVEU = 'REMOVEU'
    ENVIOU = 'ENVIOU'
    APROVOU = 'APROVOU'
    DEVOLVEU = 'DEVOLVEU'
    PAGOU = 'PAGOU'
    ENCERROU = 'ENCERROU'
    CANCELOU = 'CANCELOU'
    REABRIU = 'REABRIU'
    COMENTOU = 'COMENTOU'
    ACOES = [(CRIOU, 'Criou'), (EDITOU, 'Editou'), (ANEXOU, 'Anexou'), (REMOVEU, 'Removeu documento'),
             (ENVIOU, 'Enviou para aprovação'), (APROVOU, 'Aprovou'), (DEVOLVEU, 'Devolveu'),
             (PAGOU, 'Registrou o pagamento'), (ENCERROU, 'Encerrou'), (CANCELOU, 'Cancelou'),
             (REABRIU, 'Reabriu'), (COMENTOU, 'Comentou')]

    rescisao = models.ForeignKey(Rescisao, on_delete=models.CASCADE, related_name='eventos')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    acao = models.CharField(max_length=10, choices=ACOES)
    texto = models.TextField(blank=True)
    de_status = models.CharField(max_length=12, blank=True)
    para_status = models.CharField(max_length=12, blank=True)
    rodada = models.PositiveSmallIntegerField(default=1)
    em = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['em', 'id']
