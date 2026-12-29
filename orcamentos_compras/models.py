"""Orçamentos de Compras (13/12/2026).

Quem compra lança um pedido (serviço ou produto) com 3 ou 4 orçamentos — fornecedor, preço à vista,
preço parcelado e prazo de entrega. O pedido vai para o portal e, na hora, para o grupo de compras no
WhatsApp (Evolution; o SUPERADMIN escolhe o grupo). A Diretoria vota ou marca a resposta definitiva
(Aprovado, Negado ou Paralisar) e os dois lados conversam nas observações. Tudo fica no histórico;
o sininho reenvia para o grupo o pedido que ficou sem resposta.

Quem usa:
- SUPERADMIN: tudo, e escolhe o grupo e quem é Gestor/Diretoria (``AcessoCompras``);
- GESTOR: lança pedidos, reenvia, comenta;
- DIRETORIA: vota, dá a resposta definitiva, comenta.
"""
import os
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from tickets.models import get_media_storage


class AcessoCompras(models.Model):
    GESTOR = 'GESTOR'
    DIRETORIA = 'DIRETORIA'
    PAPEIS = [(GESTOR, 'Gestor (lança os orçamentos)'), (DIRETORIA, 'Diretoria (responde)')]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='acesso_compras', verbose_name='Pessoa')
    papel = models.CharField(max_length=10, choices=PAPEIS, default=GESTOR, verbose_name='Papel')
    liberado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Acesso aos orçamentos de compras'
        verbose_name_plural = 'Acessos aos orçamentos de compras'
        ordering = ['papel', 'user__first_name', 'user__last_name']

    def __str__(self):
        return f'{self.user} — {self.get_papel_display()}'


class ConfigCompras(models.Model):
    """Uma linha só: o grupo do WhatsApp que recebe os pedidos."""

    grupo_jid = models.CharField(max_length=120, blank=True, verbose_name='Grupo (remoteJid)')
    grupo_nome = models.CharField(max_length=200, blank=True, verbose_name='Nome do grupo')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração dos orçamentos de compras'

    @classmethod
    def atual(cls):
        return cls.objects.order_by('id').first() or cls.objects.create()


class PedidoCompra(models.Model):
    PENDENTE = 'PENDENTE'
    APROVADO = 'APROVADO'
    NEGADO = 'NEGADO'
    PARALISADO = 'PARALISADO'
    STATUS = [(PENDENTE, 'Aguardando resposta'), (APROVADO, 'Aprovado'), (NEGADO, 'Negado'),
              (PARALISADO, 'Paralisado')]
    RESPOSTAS = [(APROVADO, 'Aprovado'), (NEGADO, 'Negado'), (PARALISADO, 'Paralisar')]

    BAIXA, MEDIA, ALTA, URGENTE = 'BAIXA', 'MEDIA', 'ALTA', 'URGENTE'
    PRIORIDADES = [(URGENTE, 'Urgente'), (ALTA, 'Alta'), (MEDIA, 'Média'), (BAIXA, 'Baixa')]
    PESO_PRIORIDADE = {URGENTE: 0, ALTA: 1, MEDIA: 2, BAIXA: 3}

    titulo = models.CharField(max_length=200, verbose_name='Serviço ou produto')
    descricao = models.TextField(blank=True, verbose_name='Detalhes')
    prioridade = models.CharField(max_length=10, choices=PRIORIDADES, default=MEDIA, db_index=True,
                                  verbose_name='Prioridade')
    status = models.CharField(max_length=12, choices=STATUS, default=PENDENTE, db_index=True,
                              verbose_name='Situação')
    opcao_aprovada = models.ForeignKey('OpcaoOrcamento', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+', verbose_name='Orçamento escolhido')
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    decidido_em = models.DateTimeField(null=True, blank=True)
    decisao_obs = models.TextField(blank=True, verbose_name='Comentário da resposta')

    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='pedidos_compra')
    criado_em = models.DateTimeField(default=timezone.now, db_index=True)
    # WhatsApp: quantas vezes foi para o grupo, a última e o erro da última tentativa (vazio = foi).
    envios = models.PositiveIntegerField(default=0)
    enviado_em = models.DateTimeField(null=True, blank=True)
    envio_erro = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = 'Pedido de compra'
        verbose_name_plural = 'Pedidos de compra'
        ordering = ['-criado_em', '-id']

    def __str__(self):
        return f'Orçamento #{self.pk} — {self.titulo}'

    @property
    def pendente(self):
        return self.status == self.PENDENTE


class OpcaoOrcamento(models.Model):
    """Um dos orçamentos do pedido (fornecedor, preços e prazo)."""

    pedido = models.ForeignKey(PedidoCompra, on_delete=models.CASCADE, related_name='opcoes')
    ordem = models.PositiveSmallIntegerField(default=1)
    fornecedor = models.CharField(max_length=200, verbose_name='Fornecedor')
    valor_avista = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                       verbose_name='Preço à vista')
    valor_parcelado = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                          verbose_name='Preço parcelado (total)')
    parcelas = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Parcelas')
    prazo_entrega = models.CharField(max_length=120, blank=True, verbose_name='Prazo de entrega')
    observacao = models.CharField(max_length=500, blank=True, verbose_name='Observação')
    arquivo = models.FileField(upload_to='orcamentos_compras/%Y/%m/', storage=get_media_storage(), blank=True,
                               verbose_name='Arquivo do orçamento')

    class Meta:
        ordering = ['ordem', 'id']

    @property
    def valor_parcela(self):
        if self.valor_parcelado and self.parcelas:
            return (self.valor_parcelado / self.parcelas).quantize(Decimal('0.01'))
        return None

    @property
    def menor_valor(self):
        valores = [v for v in (self.valor_avista, self.valor_parcelado) if v is not None]
        return min(valores) if valores else None

    @property
    def nome_arquivo(self):
        return os.path.basename(self.arquivo.name) if self.arquivo else ''

    @property
    def lista_anexos(self):
        """Todos os anexos deste orçamento: [{'url', 'nome'}] — o primeiro (``arquivo``) e os demais."""
        todos = [{'url': self.arquivo.url, 'nome': self.nome_arquivo}] if self.arquivo else []
        return todos + [{'url': a.arquivo.url, 'nome': a.nome or os.path.basename(a.arquivo.name)}
                        for a in self.anexos.all()]


class AnexoOrcamento(models.Model):
    """Do segundo anexo em diante (14/12/2026: "Possibilidade de colocar + de 1 anexo").

    O primeiro continua em ``OpcaoOrcamento.arquivo``: os orçamentos antigos ficam como estão.
    """

    opcao = models.ForeignKey(OpcaoOrcamento, on_delete=models.CASCADE, related_name='anexos')
    arquivo = models.FileField(upload_to='orcamentos_compras/%Y/%m/', storage=get_media_storage(),
                               verbose_name='Anexo')
    nome = models.CharField(max_length=255, blank=True, verbose_name='Nome do arquivo')

    class Meta:
        verbose_name = 'Anexo do orçamento'
        verbose_name_plural = 'Anexos dos orçamentos'
        ordering = ['id']


class AnexoPedido(models.Model):
    """Anexo da descrição do pedido (29/12/2026): foto do que precisa, projeto, planilha. Os de cada orçamento são ``AnexoOrcamento``."""

    pedido = models.ForeignKey(PedidoCompra, on_delete=models.CASCADE, related_name='anexos')
    arquivo = models.FileField(upload_to='orcamentos_compras/%Y/%m/', storage=get_media_storage(),
                               verbose_name='Anexo')
    nome = models.CharField(max_length=255, blank=True, verbose_name='Nome do arquivo')

    class Meta:
        verbose_name = 'Anexo da descrição'
        verbose_name_plural = 'Anexos da descrição'
        ordering = ['id']

    @property
    def titulo(self):
        return self.nome or os.path.basename(self.arquivo.name)

    @property
    def imagem(self):
        return os.path.splitext(self.titulo)[1].lower() in ('.jpg', '.jpeg', '.png', '.webp')


class RespostaCompra(models.Model):
    """O rastro de quem respondeu (29/12/2026): cada voto, resposta definitiva ou reabertura fica, nunca é trocado.

    ``Voto`` guarda só o último voto da pessoa e ``PedidoCompra`` só a última resposta. O nome da pessoa e do fornecedor
    são copiados: continuam aqui se o cadastro sair.
    """

    VOTO, DEFINITIVA, REABERTURA = 'VOTO', 'DEFINITIVA', 'REABERTURA'
    TIPOS = [(VOTO, 'Voto'), (DEFINITIVA, 'Resposta definitiva'), (REABERTURA, 'Reabriu')]
    PORTAL, PDF, APP = 'PORTAL', 'PDF', 'APP'
    ORIGENS = [(PORTAL, 'Portal'), (PDF, 'Botão do PDF'), (APP, 'Aplicativo')]

    pedido = models.ForeignKey(PedidoCompra, on_delete=models.CASCADE, related_name='respostas')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    nome = models.CharField(max_length=200, blank=True)
    tipo = models.CharField(max_length=10, choices=TIPOS)
    resposta = models.CharField(max_length=12, choices=PedidoCompra.RESPOSTAS, blank=True)
    opcao = models.ForeignKey(OpcaoOrcamento, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    fornecedor = models.CharField(max_length=200, blank=True)
    comentario = models.TextField(blank=True)
    # Vazio: respostas de antes do rastro, sem o registro de por onde vieram.
    origem = models.CharField(max_length=8, choices=ORIGENS, blank=True)
    em = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = 'Resposta (rastro)'
        verbose_name_plural = 'Respostas (rastro)'
        ordering = ['-em', '-id']

    @property
    def rotulo(self):
        return self.get_resposta_display() if self.resposta != PedidoCompra.PARALISADO else 'Paralisado'


class Voto(models.Model):
    """O voto de cada pessoa da Diretoria (um por pessoa; votar de novo troca o voto)."""

    pedido = models.ForeignKey(PedidoCompra, on_delete=models.CASCADE, related_name='votos')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    resposta = models.CharField(max_length=12, choices=PedidoCompra.RESPOSTAS)
    opcao = models.ForeignKey(OpcaoOrcamento, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    comentario = models.CharField(max_length=500, blank=True)
    em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['pedido', 'user'], name='oc_um_voto_por_pessoa')]
        ordering = ['em']


class Observacao(models.Model):
    pedido = models.ForeignKey(PedidoCompra, on_delete=models.CASCADE, related_name='observacoes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    texto = models.TextField()
    # Registro automático (enviado, reenviado, resposta) ou escrito por alguém.
    sistema = models.BooleanField(default=False)
    em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['em', 'id']


class AnalisePreco(models.Model):
    """Análise de preço feita pela IA (pré: sem cotação; pós: compara as cotações) — fica no histórico."""

    PRE = 'PRE'
    POS = 'POS'
    MODOS = [(PRE, 'Pré-análise (estimativa)'), (POS, 'Pós-análise (cotações)')]

    modo = models.CharField(max_length=3, choices=MODOS, default=PRE, db_index=True)
    item = models.CharField(max_length=200, verbose_name='Serviço ou produto')
    detalhes = models.TextField(blank=True, verbose_name='Detalhes')
    # Pós-análise: as cotações que entraram (fornecedor, à vista, parcelado, parcelas, prazo, observação).
    cotacoes = models.JSONField(default=list, blank=True)
    indicadores = models.JSONField(default=list, blank=True)
    resultado = models.JSONField(default=dict, blank=True)
    modelo = models.CharField(max_length=60, blank=True)
    pedido = models.ForeignKey(PedidoCompra, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='analises', verbose_name='Pedido de compra')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = 'Análise de preço'
        verbose_name_plural = 'Análises de preço'
        ordering = ['-criado_em', '-id']

    def __str__(self):
        return f'Análise #{self.pk} — {self.item}'
