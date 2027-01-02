from datetime import datetime
from datetime import timezone as dt_timezone
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone


class ItemPreco(models.Model):
    """Item da tabela de preços (modelo genérico e flexível).

    Consolida as abas principais da planilha oficial (PLANOS, PRODUTOS,
    SMARTPHONES, ELETRÔNICOS, WATCHES...) numa estrutura única. Colunas que não
    têm campo próprio ficam em ``extra`` (JSON). Serve tanto para importação
    quanto para cadastro manual e é referenciado nos itens da venda.
    """

    categoria = models.CharField(max_length=60, db_index=True, verbose_name='Categoria (aba)')
    nome = models.CharField(max_length=200, verbose_name='Nome')
    plano = models.CharField(max_length=200, blank=True, verbose_name='Plano')
    sistema = models.CharField(max_length=60, blank=True, verbose_name='Sistema')
    grupamento = models.CharField(max_length=120, blank=True, verbose_name='Grupamento')
    cod_sap = models.CharField(max_length=40, blank=True, verbose_name='Cód. SAP')
    cod_sistema = models.CharField(max_length=40, blank=True, verbose_name='Cód. Sistema')
    valor = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Valor (R$)')
    extra = models.JSONField(default=dict, blank=True, verbose_name='Outros campos')
    ativo = models.BooleanField(default=True, verbose_name='Ativo')
    importado_em = models.DateTimeField(null=True, blank=True, verbose_name='Importado em')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Item da Tabela de Preços'
        verbose_name_plural = 'Tabela de Preços'
        ordering = ['categoria', 'nome']
        indexes = [models.Index(fields=['categoria', 'nome'])]

    def __str__(self):
        return f'[{self.categoria}] {self.nome}'


# Formas de pagamento da venda. CARTAO é o crédito: o nome ficou porque já está gravado nas vendas antigas.
# Pix e Vivo Pay são formas separadas (16/12/2026); só a coluna da tabela de preços é a mesma para os dois.
FORMAS_PAGAMENTO = [('CARTAO', 'Cartão de crédito'), ('DEBITO', 'Cartão de débito'), ('PIX', 'Pix'), ('VIVO_PAY', 'Vivo Pay'),
                    ('DINHEIRO', 'Dinheiro'), ('AGORACRED', 'Agora Cred')]
# Com o estilo junto: o Pix é da família de marcas (fab).
ICONES_PAGAMENTO = {'CARTAO': 'fas fa-credit-card', 'DEBITO': 'fas fa-credit-card', 'PIX': 'fab fa-pix',
                    'DINHEIRO': 'fas fa-money-bill-wave', 'VIVO_PAY': 'fas fa-mobile-alt',
                    'AGORACRED': 'fas fa-handshake', 'MISTO': 'fas fa-wallet'}


class VendaQuerySet(models.QuerySet):
    def do_portal(self):
        """Só as lançadas no portal. É o que a Auditoria D-1, o caixa e o financeiro conferem: a venda trazida do Vivo GO
        (vendas/carga_vivogo.py) não tem pagamento, NSU nem quem lançou aqui."""
        return self.filter(origem='PORTAL')

    def fora_do_espelho(self):
        """Sem as trazidas do Vivo GO que a ficha do cliente já mostra pelo espelho (``CompraVivoGo``, de 01/01/2026 em
        diante): as de antes entram, e nenhuma compra aparece duas vezes."""
        return self.exclude(origem='VIVOGO', data_venda__gte=INICIO_DO_ESPELHO)


# 01/01/2026 em Brasília: de quando em diante o espelho das compras do Vivo GO (vendas/vivogo.py) tem tudo.
INICIO_DO_ESPELHO = datetime(2026, 1, 1, 3, tzinfo=dt_timezone.utc)


class Venda(models.Model):
    """Cabeçalho da venda (espelha a tela 'Lançar venda'). Os itens ficam em
    VendaProduto/VendaServico. Grava apenas no Postgres (nada no MySQL)."""

    COMPROVANTE_CHOICES = [
        ('NFCE', 'NFC-e (Cupom Fiscal)'),
        ('NFE', 'NF-e (DANFE)'),
    ]

    loja = models.ForeignKey(
        'users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='vendas', verbose_name='Loja / PDV',
    )
    pdv_nome = models.CharField(max_length=120, blank=True, verbose_name='PDV (texto)')
    uf = models.CharField(max_length=2, blank=True, verbose_name='UF')
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='vendas_realizadas', verbose_name='Vendedor',
    )
    estoque_avancado = models.BooleanField(default=False, verbose_name='Venda Estoque Avançado?')
    cliente_nome = models.CharField(max_length=200, blank=True, verbose_name='Cliente')
    cliente_cpf = models.CharField(max_length=20, blank=True, verbose_name='CPF/CNPJ do cliente')
    tipo_venda = models.CharField(max_length=80, blank=True, verbose_name='Tipo de Venda')
    comprovante_fiscal = models.CharField(
        max_length=8, choices=COMPROVANTE_CHOICES, default='NFCE', verbose_name='Comprovante Fiscal',
    )
    data_venda = models.DateTimeField(verbose_name='Data da venda')
    observacao = models.TextField(blank=True, verbose_name='Observação')

    # SLV — Documento de Requisitos v1.0 (out/2026).
    cliente = models.ForeignKey('Cliente', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='vendas', verbose_name='Cliente (cadastro)')
    cliente_telefone = models.CharField(max_length=20, blank=True, default='', db_default='', verbose_name='Telefone do cliente')
    forma_pagamento = models.CharField(max_length=10, blank=True, default='', db_default='',
                                       choices=[*FORMAS_PAGAMENTO, ('MISTO', 'Mais de uma')],
                                       verbose_name='Forma de pagamento')
    # O total dado de desconto por pagar no Pix. Sai dos itens (VendaProduto.desconto_pix), então relatório e total já vêm certos.
    desconto_pix = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'), db_default=Decimal('0'),
                                       verbose_name='Desconto no Pix')
    # Cartão: o comprovante da maquininha (NSU) e em quantas vezes. Com mais de um pagamento (27/10/2026)
    # o detalhe fica em PagamentoVenda; aqui vale o resumo (forma única ou MISTO, NSU/parcelas do 1º cartão).
    nsu = models.CharField(max_length=30, blank=True, default='', db_default='', verbose_name='NSU do cartão')
    parcelas = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Parcelas no cartão')
    vivo_mais = models.BooleanField(default=False, db_default=False, verbose_name='Pago pelo Vivo+')
    vivo_mais_percentual = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
                                               verbose_name='Percentual Vivo+ (na época)')
    plano_anterior = models.ForeignKey('Plano', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+', verbose_name='Plano anterior do cliente')
    plano_anterior_nome = models.CharField(max_length=200, blank=True, default='', db_default='', verbose_name='Plano anterior')
    segmentacao_anterior = models.CharField(max_length=10, blank=True, default='', db_default='', verbose_name='Segmentação anterior')
    valor_anterior = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                         verbose_name='Valor que o cliente pagava')
    numero_fake = models.BooleanField(default=False, db_default=False, db_index=True, verbose_name='Tem número fictício')

    # De onde veio (29/12/2026): lançada no portal ou trazida do Vivo GO na carga única (vendas/carga_vivogo.py). O número
    # do Vivo GO é único: carregar de novo não duplica. ``vendedor_nome``: quem vendeu e não tem cadastro no portal.
    ORIGENS = [('PORTAL', 'Portal'), ('VIVOGO', 'Vivo GO')]
    origem = models.CharField(max_length=8, choices=ORIGENS, default='PORTAL', db_default='PORTAL', verbose_name='Origem')
    id_vivogo = models.BigIntegerField(null=True, blank=True, unique=True, verbose_name='Nº da venda no Vivo GO')
    vendedor_nome = models.CharField(max_length=150, blank=True, default='', db_default='', verbose_name='Vendedor (sem cadastro)')

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='vendas_lancadas', verbose_name='Lançado por',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = VendaQuerySet.as_manager()

    class Meta:
        verbose_name = 'Venda'
        verbose_name_plural = 'Vendas'
        ordering = ['-data_venda', '-created_at']
        indexes = [
            models.Index(fields=['data_venda']),
            models.Index(fields=['loja']),
            models.Index(fields=['vendedor']),
            models.Index(fields=['origem', 'data_venda'], name='venda_origem_data'),
        ]

    def __str__(self):
        return f'Venda #{self.pk} — {self.cliente_nome or "s/ cliente"}'

    @property
    def icone_pagamento(self):
        return ICONES_PAGAMENTO.get(self.forma_pagamento, 'fas fa-credit-card')

    @property
    def quem_vendeu(self):
        return self.vendedor.get_full_name() if self.vendedor_id else self.vendedor_nome

    @property
    def total_produtos(self):
        return sum((p.valor_total for p in self.produtos.all()), Decimal('0'))

    @property
    def total_servicos(self):
        return sum((s.valor_plano or Decimal('0') for s in self.servicos.all()), Decimal('0'))

    @property
    def total(self):
        """A conta da venda: só os produtos. Serviço é mensalidade do plano, não é pago no balcão."""
        return self.total_produtos


class PagamentoVenda(models.Model):
    """Uma parte do pagamento da venda: a venda pode ser paga com Pix + cartão, ou com vários cartões."""

    FORMAS = FORMAS_PAGAMENTO

    venda = models.ForeignKey(Venda, on_delete=models.CASCADE, related_name='pagamentos', verbose_name='Venda')
    ordem = models.PositiveSmallIntegerField(default=1)
    forma = models.CharField(max_length=10, choices=FORMAS, verbose_name='Forma')
    valor = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Valor')
    nsu = models.CharField(max_length=30, blank=True, default='', verbose_name='NSU do cartão')
    parcelas = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name='Parcelas no cartão')
    # Agora Cred e Vivo Pay são crédito contratado: o número do contrato é o que concilia (15/12/2026).
    contrato = models.CharField(max_length=40, blank=True, default='', db_default='', verbose_name='Número do contrato')

    class Meta:
        ordering = ['venda', 'ordem']
        verbose_name = 'Pagamento da venda'
        verbose_name_plural = 'Pagamentos da venda'

    @property
    def icone(self):
        return ICONES_PAGAMENTO.get(self.forma, 'fas fa-credit-card')

    def __str__(self):
        return f'{self.get_forma_display()} {self.valor}'


class VendaProduto(models.Model):
    """Item de PRODUTO da venda (subconjunto das colunas de vendas_produto)."""

    venda = models.ForeignKey(Venda, on_delete=models.CASCADE, related_name='produtos', verbose_name='Venda')
    preco = models.ForeignKey(
        ItemPreco, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Item da tabela de preços',
    )
    tipo_produto = models.CharField(max_length=120, blank=True, verbose_name='Tipo de Produto')
    categoria = models.CharField(max_length=120, blank=True, verbose_name='Categoria')
    subcategoria = models.CharField(max_length=120, blank=True, verbose_name='Subcategoria')
    nome_produto = models.CharField(max_length=200, verbose_name='Produto')
    marca = models.CharField(max_length=80, blank=True, verbose_name='Marca')
    modelo = models.CharField(max_length=200, blank=True, verbose_name='Modelo')
    sku = models.CharField(max_length=60, blank=True, verbose_name='SKU')
    serial = models.CharField(max_length=120, blank=True, verbose_name='Serial')
    cor = models.CharField(max_length=60, blank=True, verbose_name='Cor')
    qtde = models.PositiveIntegerField(default=1, verbose_name='Qtde')
    custo = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Custo')
    valor_venda = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'), verbose_name='Valor de Venda')
    plano = models.CharField(max_length=200, blank=True, verbose_name='Plano')
    tabela_preco = models.CharField(max_length=120, blank=True, verbose_name='Tabela de preço')
    pilar = models.CharField(max_length=40, blank=True, verbose_name='Pilar')

    # SLV: valor sugerido × final, quem mudou, descontos.
    categoria_slv = models.CharField(max_length=12, blank=True, default='', db_default='',
                                     verbose_name='Categoria (aparelho/eletrônico/essencial)')
    prateleira_infinita = models.BooleanField(default=False, db_default=False, verbose_name='Prateleira infinita')
    valor_sugerido = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                         verbose_name='Valor sugerido (tabela)')
    regra_preco = models.CharField(max_length=120, blank=True, default='', db_default='', verbose_name='Regra do preço')
    renova_vini = models.BooleanField(default=False, db_default=False, verbose_name='Renova Vini')
    renova_vini_valor = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'),
                                            db_default=Decimal('0'), verbose_name='Valor Renova Vini')
    renova_codigo = models.CharField(max_length=20, blank=True, default='', db_default='', verbose_name='Código do Renova')
    renova_alied = models.BooleanField(default=False, db_default=False, verbose_name='Renova Alied')
    renova_alied_valor = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'),
                                             db_default=Decimal('0'), verbose_name='Valor Renova Alied')
    renova_alied_pedido = models.CharField(max_length=40, blank=True, default='', db_default='',
                                           verbose_name='Nº do pedido Renova Alied')
    renova_assurant = models.BooleanField(default=False, db_default=False, verbose_name='Renova Assurant')
    renova_assurant_valor = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'),
                                                db_default=Decimal('0'), verbose_name='Valor Renova Assurant')
    renova_assurant_pedido = models.CharField(max_length=40, blank=True, default='', db_default='',
                                              verbose_name='Nº do pedido/protocolo Renova Assurant')
    desconto_vivo_mais = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'),
                                             db_default=Decimal('0'), verbose_name='Desconto Vivo+')
    desconto_pix = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'),
                                       db_default=Decimal('0'), verbose_name='Desconto no Pix')
    valor_calculado = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                          verbose_name='Valor calculado pelo sistema')
    valor_editado = models.BooleanField(default=False, db_default=False, verbose_name='Valor final editado à mão')
    editado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name='Valor editado por')
    # Auditoria D-1 (10/12/2026): item que o gestor tirou da conta (inexistente, inelegível, duplicado).
    # Não apaga o item: a contestação procedente devolve.
    d1_excluido = models.BooleanField(default=False, db_default=False, verbose_name='Excluído no D-1')
    # Bundle (14/12/2026 — vendas/bundles.py): o acessório saiu pelo preço da campanha junto com o aparelho.
    bundle = models.ForeignKey('BundleCampanha', on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='itens_vendidos', verbose_name='Bundle')

    class Meta:
        verbose_name = 'Produto da Venda'
        verbose_name_plural = 'Produtos da Venda'

    def __str__(self):
        return self.nome_produto

    @property
    def valor_total(self):
        return (self.valor_venda or Decimal('0')) * (self.qtde or 1)

    @property
    def edicao_do_valor(self):
        """O que foi digitado × o que o sistema calculou, por unidade. O desconto no Pix vem depois e não conta como edição."""
        ficou = (self.valor_venda or Decimal('0')) + (self.desconto_pix or Decimal('0'))
        dif = None if self.valor_calculado is None else ficou - self.valor_calculado
        return {'calculado': self.valor_calculado, 'ficou': ficou, 'dif': abs(dif or 0), 'abaixo': bool(dif and dif < 0)}


class VendaServico(models.Model):
    """Item de SERVIÇO da venda (subconjunto das colunas de vendas_servicos)."""

    venda = models.ForeignKey(Venda, on_delete=models.CASCADE, related_name='servicos', verbose_name='Venda')
    preco = models.ForeignKey(
        ItemPreco, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Item da tabela de preços',
    )
    servico = models.CharField(max_length=200, verbose_name='Serviço')
    servico_tecnico = models.CharField(max_length=200, blank=True, verbose_name='Serviço Técnico')
    tipo_plano = models.CharField(max_length=120, blank=True, verbose_name='Tipo do Plano')
    plano_novo = models.CharField(max_length=200, blank=True, verbose_name='Plano')
    grupamento = models.CharField(max_length=120, blank=True, verbose_name='Grupamento')
    numero_acesso = models.CharField(max_length=40, blank=True, verbose_name='Nº de Acesso')
    valor_plano = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'), verbose_name='Valor do Plano')
    receita = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Receita')
    status_servico = models.CharField(max_length=60, blank=True, verbose_name='Status do Serviço')
    pilar = models.CharField(max_length=40, blank=True, verbose_name='Pilar')

    # SLV
    TIPOS = [
        ('ALTA', 'Alta'), ('REATIVACAO', 'Reativação'), ('TROCA_PLANO', 'Troca de plano'),
        ('TROCA_SIMCARD', 'Troca de SimCard'), ('MIGRACAO', 'Migração'), ('SEGURO', 'Seguro'), ('SVA', 'SVA'),
        ('TROCA_TITULARIDADE', 'Troca de titularidade'), ('TROCA_NUMERO', 'Troca de número'),
    ]
    tipo_servico = models.CharField(max_length=20, blank=True, default='', db_default='', choices=TIPOS,
                                    db_index=True, verbose_name='Tipo de serviço')
    segmentacao = models.CharField(max_length=10, blank=True, default='', db_default='', verbose_name='Segmentação')
    plano = models.ForeignKey('Plano', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                              verbose_name='Plano novo')
    plano_anterior = models.ForeignKey('Plano', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                       verbose_name='Plano anterior')
    plano_anterior_nome = models.CharField(max_length=200, blank=True, default='', db_default='', verbose_name='Plano anterior (texto)')
    plano_anterior_fora = models.ForeignKey('PlanoForaPortfolio', on_delete=models.SET_NULL, null=True, blank=True,
                                            related_name='+', verbose_name='Plano anterior fora do portfólio')
    valor_anterior = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Valor anterior')
    delta = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Delta')
    linhas = models.JSONField(default=list, db_default=[], blank=True, verbose_name='Linhas do cliente')
    numero_fake = models.BooleanField(default=False, db_default=False, verbose_name='Número fictício')
    serial_simcard = models.CharField(max_length=30, blank=True, default='', db_default='', verbose_name='Serial do SimCard')
    servico_adicional = models.ForeignKey('ServicoAdicional', on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='+', verbose_name='Seguro / SVA')
    ativacao_confirmada = models.BooleanField(default=False, db_default=False, verbose_name='Ativação confirmada')
    novo_titular_cpf = models.CharField(max_length=11, blank=True, default='', db_default='', verbose_name='CPF do novo titular')
    novo_titular_nome = models.CharField(max_length=200, blank=True, default='', db_default='', verbose_name='Novo titular')
    numero_anterior = models.CharField(max_length=20, blank=True, default='', db_default='', verbose_name='Número anterior')
    numero_novo = models.CharField(max_length=20, blank=True, default='', db_default='', verbose_name='Número novo')
    # Alta por portabilidade (09/11/2026): de qual operadora o número veio.
    OPERADORAS = [('CLARO', 'Claro'), ('OI', 'Oi'), ('TIM', 'Tim'), ('OUTROS', 'Outros')]
    portabilidade = models.BooleanField(default=False, db_default=False, verbose_name='Portabilidade')
    # Venda de fibra (plano da segmentação "Fibra e TV"): o número da ordem é obrigatório (10/11/2026).
    numero_ordem = models.CharField(max_length=40, blank=True, default='', db_default='',
                                    verbose_name='Número da ordem (fibra)')
    # Alta de "Fibra e TV": o dia marcado para a instalação é obrigatório (14/12/2026).
    data_instalacao = models.DateField(null=True, blank=True, verbose_name='Dia da instalação (fibra)')
    operadora_origem = models.CharField(max_length=10, blank=True, default='', db_default='', choices=OPERADORAS,
                                        verbose_name='Operadora de origem')
    d1_excluido = models.BooleanField(default=False, db_default=False, verbose_name='Excluído no D-1')

    class Meta:
        verbose_name = 'Serviço da Venda'
        verbose_name_plural = 'Serviços da Venda'

    def __str__(self):
        return self.servico



# ═══════════════════════════════════════════════════════════════════════════
# SLV — Sistema de Lançamento de Vendas (Documento de Requisitos v1.0)
# ═══════════════════════════════════════════════════════════════════════════
# FIBRA: Vivo Fibra e Vivo TV de casa (os planos de empresa ficam em Vivo Empresas).
SEGMENTACOES = [('POS', 'Pós'), ('CONTROLE', 'Controle'), ('PRE', 'Pré'), ('EMPRESAS', 'Vivo Empresas'), ('FIBRA', 'Fibra e TV')]


class Plano(models.Model):
    """[Parametrização.RF001] Planos, segmentações e valores — o administrador mantém."""

    nome = models.CharField(max_length=200, verbose_name='Nome do plano')
    segmentacao = models.CharField(max_length=10, choices=SEGMENTACOES, db_index=True, verbose_name='Segmentação')
    valor = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Valor mensal (R$)')
    ativo = models.BooleanField(default=True, verbose_name='Ativo')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Plano (SLV)'
        verbose_name_plural = 'Planos (SLV)'
        ordering = ['segmentacao', 'valor', 'nome']

    def __str__(self):
        return f'{self.get_segmentacao_display()} — {self.nome}'


class PlanoForaPortfolio(models.Model):
    """Plano que o cliente tem e a Vivo não vende mais (ou que nunca entrou na Parametrização).

    Só aparece no plano anterior da Reativação, Migração e Troca de plano. A lista nasce do
    histórico do VivoGo (vendas_servicos: plano novo e plano antigo de cada venda), sem os nomes
    que já existem como plano normal (planos_fora.importar_do_vivogo).
    """

    ORIGENS = [('VIVOGO', 'Histórico do VivoGo'), ('MANUAL', 'Cadastro manual')]

    nome = models.CharField(max_length=200, verbose_name='Nome do plano')
    valor = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Valor mensal (R$)')
    segmentacao = models.CharField(max_length=10, choices=SEGMENTACOES, blank=True, default='', verbose_name='Segmentação')
    ativo = models.BooleanField(default=True, verbose_name='Ativo')
    origem = models.CharField(max_length=10, choices=ORIGENS, default='VIVOGO', verbose_name='Origem')
    vendas = models.PositiveIntegerField(default=0, verbose_name='Vendas no VivoGo')
    ultima_venda = models.DateField(null=True, blank=True, verbose_name='Última venda no VivoGo')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Plano fora do portfólio'
        verbose_name_plural = 'Planos fora do portfólio'
        ordering = ['nome', 'valor']
        constraints = [models.UniqueConstraint(fields=['nome', 'valor'], name='vendas_plano_fora_nome_valor')]

    def __str__(self):
        return f'{self.nome} — R$ {self.valor}'


class ConfiguracaoVendas(models.Model):
    """[Parametrização.RF002] Percentual do Vivo+ (linha única)."""

    vivo_mais_percentual = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0'),
                                               verbose_name='Desconto Vivo+ (%)')
    # Categorias (coluna CATEGORIA da planilha) em que o serial do produto é obrigatório.
    # Vazio (None) = o padrão: todas as de eletrônicos; Essenciais (capa, película) não.
    categorias_com_serial = models.JSONField(null=True, blank=True, verbose_name='Categorias com serial obrigatório')
    # Quem o SUPERADMIN marcou, na última importação da tabela, para receber no WhatsApp o
    # que subiu e o que baixou (vendas/aviso_precos.py). Vira a seleção padrão da próxima.
    aviso_precos_destinatarios = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name='+',
        verbose_name='Aviso de preços no WhatsApp: quem recebe')
    # Grupos do WhatsApp (o número do portal participa deles): [{'id': '…@g.us', 'nome': '…'}] — 29/10/2026.
    aviso_precos_grupos = models.JSONField(default=list, blank=True, null=True,
                                           verbose_name='Aviso de preços no WhatsApp: grupos')
    # Tabela de preços pelo e-mail, todo dia às 6h (vendas/tabela_email.py — 06/11/2026).
    # A senha fica cifrada (webmail/seguranca.py) e nunca volta para a tela.
    tabela_email = models.CharField(max_length=254, blank=True, default='', db_default='',
                                    verbose_name='Caixa que recebe a tabela')
    # Servidor IMAP da caixa (a caixa .com fica na Uni5; em branco = servidor do /email/).
    tabela_email_servidor = models.CharField(max_length=200, blank=True, default='imap-vip.uni5.net',
                                             db_default='imap-vip.uni5.net', verbose_name='Servidor IMAP')
    tabela_email_senha = models.TextField(blank=True, default='', db_default='', verbose_name='Senha (cifrada)')
    tabela_email_ativo = models.BooleanField(default=False, db_default=False,
                                             verbose_name='Importar sozinho todo dia às 6h')
    tabela_email_avisar = models.BooleanField(default=True, db_default=True,
                                              verbose_name='Avisar (WhatsApp e popup) como na importação manual')
    tabela_email_estado = models.JSONField(default=dict, blank=True, null=True,
                                           verbose_name='Última busca no e-mail')
    atualizado_em = models.DateTimeField(auto_now=True)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')

    class Meta:
        verbose_name = 'Configuração de vendas'
        verbose_name_plural = 'Configuração de vendas'

    @classmethod
    def atual(cls):
        return cls.objects.order_by('id').first() or cls.objects.create()


class ServicoAdicional(models.Model):
    """[Venda de serviços.RF008] Lista de seguros e SVAs disponíveis."""

    TIPOS = [('SEGURO', 'Seguro'), ('SVA', 'SVA')]
    tipo = models.CharField(max_length=10, choices=TIPOS, verbose_name='Tipo')
    nome = models.CharField(max_length=200, verbose_name='Nome')
    valor = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'), verbose_name='Valor (R$)')
    ativo = models.BooleanField(default=True, verbose_name='Ativo')

    class Meta:
        verbose_name = 'Seguro / SVA'
        verbose_name_plural = 'Seguros e SVAs'
        ordering = ['tipo', 'nome']

    def __str__(self):
        return f'{self.get_tipo_display()} — {self.nome}'


class Cliente(models.Model):
    """[Início da venda.RF002/RF003] Cliente identificado pelo CPF (11 dígitos) ou CNPJ (14), só números."""

    cpf = models.CharField(max_length=14, unique=True, verbose_name='CPF/CNPJ')
    nome = models.CharField(max_length=200, verbose_name='Nome')
    telefone = models.CharField(max_length=20, blank=True, verbose_name='Telefone')
    cep = models.CharField(max_length=9, blank=True, verbose_name='CEP')
    logradouro = models.CharField(max_length=200, blank=True, verbose_name='Logradouro')
    numero = models.CharField(max_length=20, blank=True, verbose_name='Número')
    complemento = models.CharField(max_length=100, blank=True, verbose_name='Complemento')
    bairro = models.CharField(max_length=100, blank=True, verbose_name='Bairro')
    cidade = models.CharField(max_length=100, blank=True, verbose_name='Cidade')
    uf = models.CharField(max_length=2, blank=True, verbose_name='UF')
    # Plano atual (o último lançado num serviço) — alimenta a pré-análise e o delta.
    plano = models.ForeignKey(Plano, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                              verbose_name='Plano atual')
    plano_nome = models.CharField(max_length=200, blank=True, verbose_name='Plano atual (texto)')
    segmentacao = models.CharField(max_length=10, blank=True, verbose_name='Segmentação')
    valor_pago = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Valor pago')
    # Base do Vivo GO (vendas/vivogo.py): o resumo de compras que a sincronização mantém.
    origem = models.CharField(max_length=8, default='PORTAL', db_default='PORTAL', db_index=True,
                              choices=[('PORTAL', 'Cadastrado no portal'), ('VIVOGO', 'Base do Vivo GO')])
    linha = models.CharField(max_length=20, blank=True, default='', db_default='', verbose_name='Última linha (Vivo GO)')
    pdv_ultimo = models.CharField(max_length=80, blank=True, default='', db_default='', db_index=True, verbose_name='Último PDV')
    vendedor_ultimo = models.CharField(max_length=200, blank=True, default='', db_default='', verbose_name='Último vendedor')
    plano_vivogo = models.CharField(max_length=200, blank=True, default='', db_default='', verbose_name='Último plano (Vivo GO)')
    primeira_compra = models.DateField(null=True, blank=True, verbose_name='Primeira compra')
    ultima_compra = models.DateField(null=True, blank=True, db_index=True, verbose_name='Última compra')
    qtd_vendas = models.PositiveIntegerField(default=0, db_default=0, verbose_name='Vendas')
    total_gasto = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'), db_default=Decimal('0'),
                                      verbose_name='Receita total')
    sincronizado_em = models.DateTimeField(null=True, blank=True, verbose_name='Resumo do Vivo GO em')
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Cliente (SLV)'
        verbose_name_plural = 'Clientes (SLV)'
        ordering = ['nome']

    def __str__(self):
        return f'{self.nome} ({self.cpf_formatado})'

    @property
    def cpf_formatado(self):
        from .slv import formatar_cpf
        return formatar_cpf(self.cpf)

    @property
    def e_empresa(self):
        return len(self.cpf) == 14

    @property
    def endereco(self):
        partes = [self.logradouro, self.numero, self.complemento, self.bairro,
                  f'{self.cidade}/{self.uf}' if self.cidade else self.uf]
        return ', '.join(p for p in partes if p)


class RegistroAlteracao(models.Model):
    """[Confiabilidade.NF001] Histórico: data, usuário, PDV, valor anterior e novo."""

    TIPOS = [('PLANO', 'Plano'), ('VIVO_MAIS', 'Percentual Vivo+'), ('CLIENTE', 'Cliente'), ('SERIAL', 'Serial obrigatório'),
             ('SERVICO_ADICIONAL', 'Seguro / SVA'), ('ACESSO', 'Acesso ao módulo'),
             ('PLANO_FORA', 'Plano fora do portfólio'),
             # Edição e exclusão de venda pelo SUPERADMIN (11/11/2026 — vendas/edicao.py).
             ('VENDA', 'Venda (cabeçalho)'), ('VENDA_PRODUTO', 'Venda: produto'), ('VENDA_SERVICO', 'Venda: serviço'),
             ('VENDA_PAGAMENTO', 'Venda: pagamento'), ('VENDA_EXCLUIDA', 'Venda excluída'),
             ('BUNDLE', 'Bundle')]
    tipo = models.CharField(max_length=20, choices=TIPOS, db_index=True, verbose_name='O que mudou')
    objeto_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    objeto_rotulo = models.CharField(max_length=200, blank=True, verbose_name='Registro')
    campo = models.CharField(max_length=40, verbose_name='Campo')
    rotulo = models.CharField(max_length=80, verbose_name='Campo (rótulo)')
    antes = models.TextField(blank=True, verbose_name='Valor anterior')
    depois = models.TextField(blank=True, verbose_name='Valor novo')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='+')
    usuario_nome = models.CharField(max_length=200, blank=True)
    pdv = models.CharField(max_length=120, blank=True, verbose_name='PDV')
    quando = models.DateTimeField(auto_now_add=True, db_index=True)
    # Venda editada ou excluída: o número fica mesmo depois de a venda sumir (por isso não é FK).
    venda_id = models.PositiveIntegerField(null=True, blank=True, db_index=True, verbose_name='Nº da venda')
    motivo = models.TextField(blank=True, default='', db_default='', verbose_name='Motivo da alteração')
    # As linhas gravadas de uma vez (uma edição ou uma exclusão) têm o mesmo lote.
    lote = models.CharField(max_length=32, blank=True, default='', db_default='', db_index=True)

    class Meta:
        verbose_name = 'Histórico de alteração (SLV)'
        verbose_name_plural = 'Histórico de alterações (SLV)'
        ordering = ['-quando', '-id']


class ImportacaoPrecos(models.Model):
    """[Parametrização.RF003] Relatório de cada importação da tabela de produtos."""

    quando = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='+')
    origem = models.CharField(max_length=10, default='manual', choices=[('manual', 'Envio manual'), ('email', 'E-mail')])
    arquivo = models.CharField(max_length=255, blank=True)
    incluidos = models.PositiveIntegerField(default=0)
    alterados = models.PositiveIntegerField(default=0)
    sem_mudanca = models.PositiveIntegerField(default=0)
    removidos = models.PositiveIntegerField(default=0, db_default=0, help_text='Saíram da tabela (apagados ou inativados).')
    rejeitados = models.JSONField(default=list, blank=True)
    erro = models.TextField(blank=True, help_text='Se a importação falhou, a tabela vigente ficou como estava.')
    # O aviso no portal desta importação (o da anterior é desativado quando sai um novo).
    popup = models.ForeignKey('portal_popups.PortalPopup', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+')
    # O que o popup desenha em cartões (aviso_precos.para_popup). Vazio: ele mostra só o texto.
    aviso = models.JSONField(default=dict, blank=True, null=True)

    class Meta:
        verbose_name = 'Importação da tabela de produtos'
        verbose_name_plural = 'Importações da tabela de produtos'
        ordering = ['-quando']



class AtualizacaoPreco(models.Model):
    """O que mudou num produto numa importação da tabela (02/12/2026, botão "Ver atualizações").

    Pedido: "devo poder ver os valores de cada produto ... 'Ver Atualizações', será um
    comparativo das tabelas". Só grava o que mudou (novo, alterado, saiu): ``antes`` e
    ``depois`` são o retrato do produto ({'preco', 'pix', 'tabela': grupo → condição → valor}),
    em texto. Importações anteriores a esta data não têm o detalhe.
    """
    NOVO, ALTERADO, REMOVIDO = 'novo', 'alterado', 'removido'
    TIPOS = [(NOVO, 'Entrou na tabela'), (ALTERADO, 'Mudou'), (REMOVIDO, 'Saiu da tabela')]

    importacao = models.ForeignKey(ImportacaoPrecos, on_delete=models.CASCADE, related_name='atualizacoes')
    categoria = models.CharField(max_length=120)
    nome = models.CharField(max_length=255)
    tipo = models.CharField(max_length=10, choices=TIPOS)
    antes = models.JSONField(null=True, blank=True)
    depois = models.JSONField(null=True, blank=True)

    class Meta:
        verbose_name = 'Atualização de preço'
        verbose_name_plural = 'Atualizações de preço'
        ordering = ['-importacao__quando', 'nome']
        indexes = [models.Index(fields=['categoria', 'nome'], name='vendas_atpreco_produto')]


class CompraVivoGo(models.Model):
    """Espelho das views vendas_produtos_2026 / vendas_servicos_2026 do MySQL do Vivo GO.

    As views não têm chave nem índice (consulta por CPF varre tudo), então a
    base vem para cá (vendas/vivogo.py). A chave é um hash da linha inteira +
    a ordem dela entre linhas idênticas.
    """

    chave = models.CharField(max_length=48, unique=True)
    tipo = models.CharField(max_length=1, choices=[('P', 'Produto'), ('S', 'Serviço')], db_index=True)
    id_venda = models.CharField(max_length=30, blank=True, db_index=True)
    data_venda = models.DateField(null=True, blank=True, db_index=True)
    data_insercao = models.DateTimeField(null=True, blank=True, db_index=True)
    cpf = models.CharField(max_length=14, blank=True, db_index=True, verbose_name='CPF/CNPJ do cliente')
    nome_cliente = models.CharField(max_length=200, blank=True)
    numero_acesso = models.CharField(max_length=20, blank=True)
    pdv = models.CharField(max_length=80, blank=True, db_index=True)
    coordenacao = models.CharField(max_length=80, blank=True)
    vendedor = models.CharField(max_length=200, blank=True)
    item = models.CharField(max_length=255, blank=True, verbose_name='Produto / serviço')
    plano = models.CharField(max_length=200, blank=True)
    sku = models.CharField(max_length=60, blank=True)
    subcategoria = models.CharField(max_length=120, blank=True)
    tipo_produto = models.CharField(max_length=120, blank=True)
    qtd = models.IntegerField(default=1)
    receita = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    pilar = models.CharField(max_length=60, blank=True)
    status_servico = models.CharField(max_length=60, blank=True)
    data_cancelamento = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = 'Compra (Vivo GO)'
        verbose_name_plural = 'Compras (Vivo GO)'
        ordering = ['-data_venda', '-id']
        indexes = [models.Index(fields=['cpf', 'data_venda'])]


class SincronizacaoVivoGo(models.Model):
    """Linha única: onde parou o espelho do Vivo GO e como foi a última leitura."""

    marca = models.DateTimeField(null=True, blank=True, verbose_name='Maior DATA_INSERCAO_VENDA já lida')
    ultima_incremental = models.DateTimeField(null=True, blank=True)
    ultima_completa = models.DateTimeField(null=True, blank=True)
    em_andamento_desde = models.DateTimeField(null=True, blank=True)
    ultimo_resumo = models.CharField(max_length=255, blank=True)
    ultimo_erro = models.CharField(max_length=500, blank=True)
    ultimo_erro_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Sincronização do Vivo GO'
        verbose_name_plural = 'Sincronização do Vivo GO'

    @classmethod
    def get(cls):
        return cls.objects.order_by('id').first() or cls.objects.create()


class AcessoVendas(models.Model):
    """O que o SUPERADMIN liberou para uma pessoa em Vendas (chaves de permissions.FUNCOES)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='acesso_vendas')
    ativo = models.BooleanField(default=True)
    permissoes = models.JSONField(default=list, blank=True)
    observacao = models.CharField(max_length=200, blank=True)
    concedido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Acesso a Vendas'
        verbose_name_plural = 'Acessos a Vendas'


class LiberacaoLojas(models.Model):
    """Vendas liberado de uma vez para todas as lojas (14/12/2026). Linha única, pk=1.

    Vale para quem tem uma loja como setor principal, inclusive quem entrar depois. Soma com o ``AcessoVendas`` da
    pessoa; ``AcessoVendas`` suspenso barra essa pessoa.
    """

    ativo = models.BooleanField(default=False)
    permissoes = models.JSONField(default=list, blank=True)
    concedido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Liberação de Vendas para as lojas'
        verbose_name_plural = 'Liberação de Vendas para as lojas'

    def __str__(self):
        return 'Todas as lojas'


class LiberacaoPainel(models.Model):
    """O Painel Diário liberado por cargo (17/12/2026). Linha única, pk=1.

    ``cargos``: chaves de ``painel_acesso.CARGOS`` (consultor, gerente, coordenador, outros); as quatro = todo mundo.
    Cada um vê o seu recorte (``painel_acesso.escopo``). Soma com a função "Ver o Painel Diário" da pessoa.
    """

    cargos = models.JSONField(default=list, blank=True)
    concedido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Liberação do Painel Diário'
        verbose_name_plural = 'Liberação do Painel Diário'

    def __str__(self):
        return 'Painel Diário por cargo'


class LayoutInicio(models.Model):
    """O que aparece na abertura de /vendas/ e em que ordem, por nível (29/12/2026). A regra está em ``layout_inicio``.

    ``chave``: ``rede:<papel>`` (SUPERADMIN), ``coord:<usuário>:<papel>`` (coordenador, para a carteira dele) ou
    ``loja:<setor>:<papel>`` (gerente, para a loja). ``blocos``: ``[{'id': ..., 'modo': 'obrigatorio'|'livre'|'escondido'}]``
    na ordem da tela. Quem está acima decide primeiro; o de baixo só mexe no que ficou livre.
    """
    chave = models.CharField(max_length=60, unique=True)
    blocos = models.JSONField(default=list, blank=True)
    ordem_travada = models.BooleanField(default=False, help_text='A ordem daqui vale para os níveis de baixo.')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Layout da abertura de Vendas'
        verbose_name_plural = 'Layouts da abertura de Vendas'

    def __str__(self):
        return self.chave


class Orcamento(models.Model):
    """Orçamento mandado ao cliente pelo WhatsApp (03/11/2026).

    O registro nasce antes do envio: se o processo cair no meio, fica a marca de que
    algo pode ter saído, e o vendedor não manda duas vezes sem saber.
    """

    PILARES = [('MOVEL', 'Móvel'), ('FIXA', 'Fixa'), ('SMARTPHONES', 'Smartphones'), ('ELETRONICOS', 'Eletrônicos'),
               ('ESSENCIAIS', 'Essenciais'), ('SEGUROS', 'Seguros'), ('SVA', 'SVA')]
    # 06/11/2026: o vendedor manda do WhatsApp Web dele (ABERTO); os outros são do envio pelo número do portal.
    STATUS = [('ABERTO', 'Aberto no WhatsApp'), ('ENVIANDO', 'Enviando'), ('ENVIADO', 'Enviado'), ('FALHA', 'Não enviado')]

    cliente_nome = models.CharField(max_length=200, verbose_name='Nome do cliente')
    pilar = models.CharField(max_length=12, choices=PILARES, verbose_name='Pilar')
    numero = models.CharField(max_length=20, db_index=True, verbose_name='Número do cliente')
    texto = models.TextField(verbose_name='Orçamento')
    mensagem = models.TextField(verbose_name='Mensagem enviada')
    status = models.CharField(max_length=8, choices=STATUS, default='ENVIANDO', db_index=True, verbose_name='Situação')
    erro = models.CharField(max_length=255, blank=True, verbose_name='Motivo da falha')
    vendedor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+',
                                 verbose_name='Vendedor')
    vendedor_nome = models.CharField(max_length=200, blank=True, verbose_name='Vendedor (na hora)')
    loja = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                             verbose_name='Loja')
    tentativas = models.PositiveSmallIntegerField(default=0, verbose_name='Tentativas')
    enviado_em = models.DateTimeField(null=True, blank=True, verbose_name='Enviado em')
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Criado em')

    class Meta:
        verbose_name = 'Orçamento'
        verbose_name_plural = 'Orçamentos'
        ordering = ['-criado_em', '-id']

    def __str__(self):
        return f'Orçamento {self.get_pilar_display()} — {self.cliente_nome}'

    @property
    def link_whatsapp_web(self):
        """A conversa com o cliente no WhatsApp Web de quem clica, com a mensagem já escrita."""
        from urllib.parse import quote
        return f'https://web.whatsapp.com/send?phone={self.numero}&text={quote(self.mensagem)}'

    @property
    def link_whatsapp_app(self):
        """No celular não há WhatsApp Web: o wa.me abre o aplicativo."""
        from urllib.parse import quote
        return f'https://wa.me/{self.numero}?text={quote(self.mensagem)}'

    @property
    def numero_formatado(self):
        from .slv import formatar_telefone
        d = self.numero[2:] if self.numero.startswith('55') and len(self.numero) > 11 else self.numero
        return formatar_telefone(d)


# ═══════════════════════════════════════════════════════════════════════════
# Auditoria D-1 das vendas do portal (/vendas/d1/ — 10/12/2026)
# ═══════════════════════════════════════════════════════════════════════════
class VerificacaoD1(models.Model):
    """A conferência de uma parte da venda no D-1 (os serviços ou os produtos): conforme ou divergente, e o que o gestor corrigiu.

    Desde 02/01/2027 a venda que tem serviço e produto passa por duas conferências, cada uma com a sua correção, a sua reabertura
    e a sua contestação; continua sendo a mesma venda.

    ``correcoes`` guarda cada mudança com o valor de antes, para a contestação procedente
    devolver a venda ao que era. Venda sem verificação = pendente.
    """
    CONFORME = 'CONFORME'
    DIVERGENTE = 'DIVERGENTE'
    STATUS = [(CONFORME, 'Conforme'), (DIVERGENTE, 'Divergente')]
    SERVICOS = 'SERVICOS'
    PRODUTOS = 'PRODUTOS'
    PARTES = [(SERVICOS, 'Serviços'), (PRODUTOS, 'Produtos')]

    venda = models.ForeignKey(Venda, on_delete=models.CASCADE, related_name='verificacoes_d1')
    parte = models.CharField(max_length=8, choices=PARTES, default=SERVICOS, db_default=SERVICOS)
    status = models.CharField(max_length=10, choices=STATUS, db_index=True)
    correcoes = models.JSONField(default=list, blank=True)
    observacao = models.TextField(blank=True, default='')
    receita_antes = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    receita_depois = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    revertida = models.BooleanField(default=False, help_text='Contestação procedente: as correções foram desfeitas.')
    verificado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    verificado_em = models.DateTimeField(default=timezone.now)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Verificação D-1'
        verbose_name_plural = 'Verificações D-1'
        constraints = [models.UniqueConstraint(fields=['venda', 'parte'], name='verificacao_d1_por_parte')]

    def __str__(self):
        return f'D-1 da venda #{self.venda_id}, {self.get_parte_display().lower()}: {self.get_status_display()}'


class ContestacaoD1(models.Model):
    """O vendedor discorda do que o D-1 mudou na venda dele; o gestor decide."""
    ABERTA = 'ABERTA'
    PROCEDENTE = 'PROCEDENTE'
    IMPROCEDENTE = 'IMPROCEDENTE'
    STATUS = [(ABERTA, 'Aguardando o gestor'), (PROCEDENTE, 'Procedente (venda voltou)'),
              (IMPROCEDENTE, 'Improcedente (correção mantida)')]

    verificacao = models.ForeignKey(VerificacaoD1, on_delete=models.CASCADE, related_name='contestacoes')
    venda = models.ForeignKey(Venda, on_delete=models.CASCADE, related_name='contestacoes_d1')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    texto = models.TextField()
    status = models.CharField(max_length=12, choices=STATUS, default=ABERTA, db_index=True)
    resposta = models.TextField(blank=True, default='')
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    decidido_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Contestação D-1'
        verbose_name_plural = 'Contestações D-1'
        ordering = ['-criado_em', '-id']


class LogD1(models.Model):
    """Rastro de tudo que se fez numa venda no D-1 (quem, quando, o quê). Fica mesmo se a venda sumir."""
    ACOES = [('CONFORME', 'Marcou conforme'), ('DIVERGENTE', 'Marcou divergente e corrigiu'),
             ('REABRIU', 'Reabriu (voltou a pendente)'), ('CONTESTOU', 'Contestou'),
             ('PROCEDENTE', 'Contestação procedente'), ('IMPROCEDENTE', 'Contestação improcedente'),
             ('AVISOU', 'Avisou o vendedor')]
    venda_id = models.PositiveIntegerField(db_index=True)
    acao = models.CharField(max_length=12, choices=ACOES)
    texto = models.TextField(blank=True, default='')
    detalhe = models.JSONField(default=dict, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='+')
    usuario_nome = models.CharField(max_length=200, blank=True)
    quando = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Registro do D-1'
        verbose_name_plural = 'Registros do D-1'
        ordering = ['-quando', '-id']


class BundleCampanha(models.Model):
    """Campanha de bundle: a imagem do fabricante, conferida (14/12/2026 — regras em vendas/bundles.py).

    ``dados``: {"grupos": [{id, rotulo, modelos, familia, itens: [{id, nome}]}],
                "ofertas": [{id, rotulo, de, precos: {id do grupo: "699.00"}, itens: [{id, nome}]}]}
    Grupo = para que aparelhos vale (coluna da imagem); oferta = o acessório e o preço em cada grupo.
    """

    RASCUNHO, PUBLICADA, ENCERRADA = 'RASCUNHO', 'PUBLICADA', 'ENCERRADA'
    STATUS = [(RASCUNHO, 'Em conferência'), (PUBLICADA, 'Publicada'), (ENCERRADA, 'Encerrada')]

    titulo = models.CharField(max_length=120, verbose_name='Título')
    marca = models.CharField(max_length=60, blank=True, default='', verbose_name='Marca')
    imagem = models.FileField(upload_to='vendas/bundles/%Y/%m/', blank=True, verbose_name='Imagem da campanha')
    inicio = models.DateField(default=timezone.localdate, verbose_name='Vale a partir de')
    fim = models.DateField(null=True, blank=True, verbose_name='Vale até')
    status = models.CharField(max_length=10, choices=STATUS, default=RASCUNHO, db_index=True, verbose_name='Situação')
    dados = models.JSONField(default=dict, blank=True)
    lido_por_ia = models.BooleanField(default=False, verbose_name='Lido pela IA')
    aviso_leitura = models.CharField(max_length=300, blank=True, default='', verbose_name='Aviso da leitura')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')

    class Meta:
        verbose_name = 'Bundle'
        verbose_name_plural = 'Bundles'
        ordering = ['-criado_em', '-id']

    def __str__(self):
        return self.titulo

    @property
    def vigente(self):
        hoje = timezone.localdate()
        return self.status == self.PUBLICADA and self.inicio <= hoje and bool(self.fim) and self.fim >= hoje

    @property
    def situacao(self):
        """O que a lista mostra: publicada fora do prazo aparece como agendada ou vencida."""
        if self.status != self.PUBLICADA:
            return self.get_status_display()
        hoje = timezone.localdate()
        if self.inicio > hoje:
            return 'Agendada'
        if self.fim and self.fim < hoje:
            return 'Vencida'
        return 'Valendo'

