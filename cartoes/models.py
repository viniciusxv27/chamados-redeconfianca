import os
import re
import unicodedata
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models


def get_media_storage():
    """Backend de storage de mídia (S3/MinIO em produção; local caso contrário).

    Mesmo padrão de folhaponto/limpeza: só usa MediaStorage quando USE_S3 está on.
    """
    if getattr(settings, 'USE_S3', False):
        from core.storage import MediaStorage
        return MediaStorage()
    return None


def upload_cartao_gasto_foto(instance, filename):
    ext = os.path.splitext(filename)[1].lower() or '.jpg'
    return f"cartoes/gastos/gasto_{uuid.uuid4().hex}{ext}"


_DIGITS4 = RegexValidator(r'^\d{4}$', 'Informe exatamente 4 dígitos.')


class Cartao(models.Model):
    """Cartão de crédito corporativo, gerenciado por um usuário responsável."""

    BANDEIRA_CHOICES = [
        ('VISA', 'Visa'),
        ('MASTERCARD', 'Mastercard'),
        ('ELO', 'Elo'),
        ('AMEX', 'American Express'),
    ]

    apelido = models.CharField(max_length=60, blank=True, verbose_name='Apelido',
                               help_text='Nome amigável para identificar o cartão (opcional).')
    first4 = models.CharField(max_length=4, validators=[_DIGITS4], verbose_name='4 primeiros dígitos')
    last4 = models.CharField(max_length=4, validators=[_DIGITS4], verbose_name='4 últimos dígitos')
    responsavel = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='cartoes', verbose_name='Responsável',
    )
    validade_mes = models.PositiveSmallIntegerField(verbose_name='Mês de validade')
    validade_ano = models.PositiveSmallIntegerField(verbose_name='Ano de validade')
    bandeira = models.CharField(max_length=15, choices=BANDEIRA_CHOICES, verbose_name='Bandeira')
    ativo = models.BooleanField(default=True, verbose_name='Ativo')

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='cartoes_criados', verbose_name='Criado por',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Cartão'
        verbose_name_plural = 'Cartões'
        ordering = ['apelido', 'last4']

    def __str__(self):
        return f"{self.get_bandeira_display()} ••••{self.last4}"

    @property
    def numero_mascarado(self):
        return f"{self.first4} •••• •••• {self.last4}"

    @property
    def validade_display(self):
        return f"{self.validade_mes:02d}/{str(self.validade_ano)[-2:]}"

    @property
    def titulo(self):
        return self.apelido or self.numero_mascarado


PARCELAS_MAX = 24


def fala_em_mercadinho(*textos):
    """"mercadinho" escrito na descrição (com ou sem acento, maiúscula ou plural): a compra é do Mercadinho de C$."""
    texto = unicodedata.normalize('NFKD', ' '.join(str(x or '') for x in textos))
    texto = ''.join(c for c in texto if not unicodedata.combining(c)).lower()
    return re.search(r'\bmercadinhos?\b', texto) is not None


class Gasto(models.Model):
    """Um gasto lançado num cartão. Ao ser confirmado, abre um chamado (cat. 99)."""

    ORIGEM_CHOICES = [('MANUAL', 'Manual'), ('FOTO', 'Foto')]

    cartao = models.ForeignKey(Cartao, on_delete=models.CASCADE, related_name='gastos', verbose_name='Cartão')
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name='gastos_cartao', verbose_name='Lançado por',
    )
    valor = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Valor (R$)')
    # Em quantas vezes a compra foi feita no cartão (1 = à vista). Obrigatório ao lançar pela tela.
    parcelas = models.PositiveSmallIntegerField(
        default=1, db_default=1, validators=[MinValueValidator(1), MaxValueValidator(PARCELAS_MAX)],
        verbose_name='Parcelas')
    estabelecimento = models.CharField(max_length=200, blank=True, verbose_name='Estabelecimento')
    # CNPJ (ou CPF) de quem vendeu — vai no chamado para o financeiro achar a
    # nota. A IA lê do comprovante; quem lança confere e corrige.
    documento_estabelecimento = models.CharField(
        max_length=18, blank=True, default='', db_default='', verbose_name='CNPJ/CPF do estabelecimento')
    data_gasto = models.DateField(verbose_name='Data do gasto')
    categoria_gasto = models.CharField(max_length=120, blank=True, verbose_name='Categoria do gasto')
    descricao = models.TextField(blank=True, verbose_name='Descrição')
    foto = models.ImageField(
        upload_to=upload_cartao_gasto_foto, storage=get_media_storage(),
        blank=True, null=True, verbose_name='Foto do comprovante',
    )
    origem = models.CharField(max_length=10, choices=ORIGEM_CHOICES, default='MANUAL', verbose_name='Origem')
    ia_dados = models.JSONField(default=dict, blank=True, verbose_name='Dados extraídos pela IA')
    # Compra destinada ao Mercadinho de C$ (a loja interna de prêmios).
    mercadinho = models.BooleanField(default=False, db_default=False, verbose_name='Para o Mercadinho de C$')
    # Os itens da nota: [{produto, quantidade, valor_unitario, valor_total}] — a IA lê, quem lança confere.
    itens = models.JSONField(default=list, blank=True, verbose_name='Itens da compra')
    ticket = models.ForeignKey(
        'tickets.Ticket', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='cartao_gastos', verbose_name='Chamado gerado',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Gasto'
        verbose_name_plural = 'Gastos'
        ordering = ['-data_gasto', '-created_at']

    def __str__(self):
        return f"{self.estabelecimento or 'Gasto'} — R$ {self.valor}"

    def save(self, *args, **kwargs):
        # 14/12/2026: "Quando tiver 'mercadinho' na descrição, mesmo que lançado pela API, deve marcar como true".
        # Só no lançamento: se alguém corrigir depois, vale a correção.
        if self._state.adding and not self.mercadinho and fala_em_mercadinho(self.descricao):
            self.mercadinho = True
        super().save(*args, **kwargs)

    @property
    def valor_parcela(self):
        from decimal import ROUND_HALF_UP, Decimal
        return (Decimal(self.valor) / max(1, self.parcelas or 1)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    @property
    def parcelas_texto(self):
        return 'à vista (1x)' if (self.parcelas or 1) == 1 else f'{self.parcelas}x de R$ {self.valor_parcela}'

    @property
    def soma_dos_itens(self):
        from decimal import Decimal
        return sum((Decimal(str(i.get('valor_total') or 0)) for i in self.itens or []), Decimal('0'))

    @property
    def separacao(self):
        """A compra do Mercadinho que veio com outras coisas no mesmo gasto (16/12/2026), ou None se não há mistura.

        Item sem a marca é do Mercadinho (gasto antigo, app antigo, WhatsApp). Desconto ou frete (a soma dos itens
        diferente do valor do gasto) entra na proporção: as duas partes sempre somam o valor do gasto.
        """
        from decimal import ROUND_HALF_UP, Decimal
        if not self.mercadinho:
            return None
        outros = [i for i in self.itens or [] if i.get('mercadinho') is False]
        if not outros:
            return None
        dele = [i for i in self.itens if i.get('mercadinho') is not False]
        valor, soma = Decimal(self.valor), self.soma_dos_itens
        parte = sum((Decimal(str(i.get('valor_total') or 0)) for i in dele), Decimal('0'))
        if soma:
            parte = (valor * parte / soma).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:                                            # itens sem preço: não dá para dividir
            parte = valor if dele else Decimal('0.00')
        return {'mercadinho': parte, 'outros': valor - parte, 'itens_mercadinho': dele, 'itens_outros': outros}

    @property
    def valor_mercadinho(self):
        """Quanto deste gasto foi para o Mercadinho (0 se não é do Mercadinho)."""
        from decimal import Decimal
        if not self.mercadinho:
            return Decimal('0')
        separado = self.separacao
        return separado['mercadinho'] if separado else Decimal(self.valor)

    @property
    def resumo_resgates(self):
        """As compras do Mercadinho deste gasto somadas, ou None: compradores, números, C$ e R$."""
        from decimal import Decimal
        linhas = list(self.resgates.all())
        if not linhas:
            return None
        return {'compradores': list(dict.fromkeys(l.comprador for l in linhas)), 'numeros': [l.numero for l in linhas],
                'confiancas': sum((l.confiancas for l in linhas), Decimal('0')),
                'reais': sum((l.valor_reais for l in linhas), Decimal('0')), 'linhas': linhas}


class GastoResgate(models.Model):
    """Uma compra do Mercadinho de C$ (resgate) que este gasto atende. Guarda a foto do dia: o nome, o prêmio,
    as Confianças e a taxa não mudam se o resgate ou a regra mudarem depois."""

    gasto = models.ForeignKey(Gasto, on_delete=models.CASCADE, related_name='resgates', verbose_name='Gasto')
    resgate = models.ForeignKey('prizes.Redemption', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='gastos_cartao', verbose_name='Compra do Mercadinho')
    numero = models.PositiveIntegerField(verbose_name='ID da compra')
    comprador = models.CharField(max_length=200, verbose_name='Comprador')
    premio = models.CharField(max_length=255, blank=True, verbose_name='Prêmio')
    confiancas = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Confianças gastas')
    vendido_pela_rede = models.BooleanField(default=False, verbose_name='A rede vende este item')
    taxa = models.DecimalField(max_digits=6, decimal_places=2, verbose_name='Confianças por R$ 1,00')
    valor_reais = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Convertido (R$)')

    class Meta:
        verbose_name = 'Compra do Mercadinho no gasto'
        verbose_name_plural = 'Compras do Mercadinho nos gastos'
        ordering = ['id']
        constraints = [models.UniqueConstraint(fields=['gasto', 'numero'], name='cartoes_resgate_uma_vez_no_gasto')]


class ConfigMercadinho(models.Model):
    """Quantas Confianças valem R$ 1,00 (uma linha só). Muda se o item é ou não um que a rede vende."""

    taxa_fora = models.DecimalField(max_digits=6, decimal_places=2, default='5.50',
                                    verbose_name='Item que a rede não vende (C$ por R$ 1,00)')
    taxa_rede = models.DecimalField(max_digits=6, decimal_places=2, default='5.00',
                                    verbose_name='Item que a rede vende (C$ por R$ 1,00)')
    alterado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    alterado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Conversão do Mercadinho'
        verbose_name_plural = 'Conversão do Mercadinho'

    @classmethod
    def atual(cls):
        from decimal import Decimal
        return cls.objects.order_by('id').first() or cls(taxa_fora=Decimal('5.50'), taxa_rede=Decimal('5.00'))


def upload_cartao_gasto_comprovante(instance, filename):
    ext = os.path.splitext(filename)[1].lower() or '.jpg'
    return f"cartoes/gastos/comprovantes/gasto_{uuid.uuid4().hex}{ext}"


class GastoComprovante(models.Model):
    """Cada comprovante de um gasto (nota fiscal, comprovante da maquininha, recibo...).

    O gasto pode ter vários; o arquivo fica como veio (imagem ou PDF). O ``Gasto.foto``
    continua sendo a imagem do primeiro — é ela que o extrato mostra e conta.
    """

    gasto = models.ForeignKey(Gasto, on_delete=models.CASCADE, related_name='comprovantes', verbose_name='Gasto')
    arquivo = models.FileField(upload_to=upload_cartao_gasto_comprovante, storage=get_media_storage(),
                               verbose_name='Comprovante')
    nome_original = models.CharField(max_length=255, blank=True, verbose_name='Nome do arquivo')
    content_type = models.CharField(max_length=100, blank=True)
    ordem = models.PositiveSmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Comprovante do gasto'
        verbose_name_plural = 'Comprovantes do gasto'
        ordering = ['gasto', 'ordem', 'pk']

    def __str__(self):
        return f'{self.nome_original or "comprovante"} ({self.gasto_id})'

    @property
    def e_pdf(self):
        return (self.content_type == 'application/pdf'
                or (self.nome_original or self.arquivo.name or '').lower().endswith('.pdf'))


class AcessoCartoes(models.Model):
    """Quem o SUPERADMIN liberou para cuidar dos cartões.

    Até aqui, gerir cartão era coisa de SUPERADMIN e ponto: quem não fosse via
    apenas os cartões em que era responsável, e criar cartão nem aparecia. Quem
    toca o financeiro no dia a dia não é (nem deve ser) SUPERADMIN do portal,
    então passava tudo pela mesma pessoa.

    Estar nesta tabela vale como gestão do módulo: vê todos os cartões, cria,
    lança gasto e concilia fatura — mas **não** administra esta lista, que
    continua sendo do SUPERADMIN.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='acesso_cartoes', verbose_name='Usuário')
    observacao = models.CharField(
        max_length=200, blank=True, verbose_name='Motivo',
        help_text='Por que esta pessoa cuida dos cartões (opcional).')
    liberado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='acessos_cartoes_liberados', verbose_name='Liberado por')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Acesso aos cartões'
        verbose_name_plural = 'Acessos aos cartões'
        ordering = ['user__first_name', 'user__last_name']

    def __str__(self):
        return f'{self.user} — cartões'

    @classmethod
    def tem_acesso(cls, user) -> bool:
        """A pessoa está na lista? Engole a tabela que ainda não existe.

        Tabela nova lida por telas que já existiam: antes do `migrate` rodar no
        servidor, a pergunta responde "não" em vez de derrubar o módulo.
        """
        from django.db import DatabaseError
        if not (user and getattr(user, 'is_authenticated', False)):
            return False
        try:
            return cls.objects.filter(user=user).exists()
        except DatabaseError:
            return False


class CartaoHistorico(models.Model):
    """O que aconteceu com o cartão: quem era o responsável e quando ele foi inativado (10/12/2026).

    Trocar o responsável não mexe nos gastos: eles continuam no cartão, e esta tabela diz quem respondia por ele
    em cada época. Cartão inativo não aparece mais na escolha do WhatsApp (api_lancar_gasto só lista os ativos).
    """

    CRIADO, RESPONSAVEL, INATIVADO, REATIVADO = 'CRIADO', 'RESPONSAVEL', 'INATIVADO', 'REATIVADO'
    EVENTOS = [
        (CRIADO, 'Cartão criado'),
        (RESPONSAVEL, 'Responsável trocado'),
        (INATIVADO, 'Cartão inativado'),
        (REATIVADO, 'Cartão reativado'),
    ]

    cartao = models.ForeignKey(Cartao, on_delete=models.CASCADE, related_name='historico', verbose_name='Cartão')
    evento = models.CharField(max_length=12, choices=EVENTOS, verbose_name='Evento')
    responsavel_anterior = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Responsável anterior')
    responsavel_novo = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Responsável novo')
    motivo = models.CharField(max_length=300, blank=True, verbose_name='Motivo')
    por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Feito por')
    em = models.DateTimeField(auto_now_add=True, verbose_name='Quando')

    class Meta:
        verbose_name = 'Histórico do cartão'
        verbose_name_plural = 'Históricos dos cartões'
        ordering = ['-em', '-id']

    def __str__(self):
        return f'{self.cartao} — {self.get_evento_display()}'


def upload_cartao_rascunho(instance, filename):
    ext = os.path.splitext(filename)[1].lower() or '.jpg'
    return f"cartoes/rascunhos/rascunho_{uuid.uuid4().hex}{ext}"


class RascunhoGasto(models.Model):
    """Gasto mandado pelo WhatsApp que ainda não virou chamado.

    Sem VALOR, PARCELAS ou CNPJ do fornecedor o robô não abre o chamado: guarda
    aqui o que já leu (e o comprovante), pergunta o que falta e só lança quando
    a pessoa completa (ou avisa "sem CNPJ"). Vale por ``VALIDADE``; "cancelar" descarta.
    """

    VALIDADE_HORAS = 24
    STATUS_CHOICES = [
        ('ABERTO', 'Aguardando informação'),
        ('CONCLUIDO', 'Chamado aberto'),
        ('CANCELADO', 'Cancelado'),
        ('EXPIRADO', 'Expirado'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='rascunhos_cartao', verbose_name='Quem mandou')
    cartao = models.ForeignKey(Cartao, on_delete=models.CASCADE, related_name='rascunhos', verbose_name='Cartão')
    telefone = models.CharField(max_length=80, blank=True, verbose_name='Responder para')
    dados = models.JSONField(default=dict, blank=True, verbose_name='O que já foi lido')
    comprovante = models.FileField(upload_to=upload_cartao_rascunho, storage=get_media_storage(),
                                   blank=True, null=True, verbose_name='Comprovante')
    comprovante_tipo = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='ABERTO', verbose_name='Situação')
    gasto = models.ForeignKey(Gasto, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+', verbose_name='Gasto lançado')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Rascunho de gasto (WhatsApp)'
        verbose_name_plural = 'Rascunhos de gasto (WhatsApp)'
        ordering = ['-criado_em', '-id']
        indexes = [models.Index(fields=['user', 'status'], name='cartoes_rasc_user_status_idx')]

    def __str__(self):
        return f'Rascunho {self.pk} — {self.user} ({self.get_status_display()})'
