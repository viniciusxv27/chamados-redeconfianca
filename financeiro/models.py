"""Financeiro do portal: títulos a pagar e a receber, baixas, contas bancárias,
conciliações (bancária e de cartões), plano de contas e a trilha de auditoria.

Como o dinheiro anda aqui:

- **Título** é a obrigação: um boleto a pagar, um aluguel, um repasse a receber.
  Nasce em aberto, com vencimento e valor; pode vir em parcelas (mesmo
  ``grupo``).
- **Baixa** é o pagamento (ou recebimento) de um título, numa conta bancária e
  numa data. Um título pode ter várias baixas (pagamento parcial). A baixa nunca
  é apagada: "cancelar" uma conta paga é **estornar** a baixa, com motivo — o
  título volta a ficar em aberto e o histórico fica.
- **Movimento** é o que passa na conta bancária: cada baixa gera um, e ajustes
  (tarifa, rendimento, transferência) entram direto. É contra os movimentos
  que o extrato do banco é conciliado.
- **Log** guarda quem fez o quê, quando, de onde e o antes/depois de cada
  mudança — nada no módulo muda sem passar por ele.
"""
import calendar
import uuid
from datetime import time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

ZERO = Decimal('0.00')


def _storage_de_midia():
    if getattr(settings, 'USE_S3', False):
        from core.storage import MediaStorage
        return MediaStorage()
    return None


def caminho_anexo_titulo(instancia, nome):
    return f'financeiro/titulos/{timezone.now():%Y/%m}/{uuid.uuid4().hex}_{nome[-80:]}'


def caminho_comprovante_baixa(instancia, nome):
    return f'financeiro/baixas/{timezone.now():%Y/%m}/{uuid.uuid4().hex}_{nome[-80:]}'


def _dinheiro(**kw):
    return models.DecimalField(max_digits=14, decimal_places=2, **kw)


# ── Acesso ──────────────────────────────────────────────────────────────────
class AcessoFinanceiro(models.Model):
    """O que o SUPERADMIN liberou para uma pessoa dentro do Financeiro.

    ``permissoes`` é a lista de chaves "área.ação" (ver ``permissoes.AREAS``).
    ``lojas`` recorta o que ela enxerga: vazio = todas as lojas.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='acesso_financeiro', verbose_name='Pessoa')
    ativo = models.BooleanField(default=True, verbose_name='Ativo')
    permissoes = models.JSONField(default=list, blank=True, verbose_name='Permissões')
    lojas = models.ManyToManyField('users.Sector', blank=True, related_name='+',
                                   verbose_name='Lojas (vazio = todas)')
    observacao = models.CharField(max_length=200, blank=True, verbose_name='Observação')
    concedido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                      blank=True, related_name='+', verbose_name='Liberado por')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Acesso ao Financeiro'
        verbose_name_plural = 'Acessos ao Financeiro'

    def __str__(self):
        return f'{self.user} · {len(self.permissoes or [])} permissão(ões)'


# ── Cadastros ───────────────────────────────────────────────────────────────
class PlanoConta(models.Model):
    """Conta do plano de contas. Só as analíticas recebem lançamento."""

    TIPOS = [('RECEITA', 'Receita'), ('DESPESA', 'Despesa')]

    codigo = models.CharField(max_length=20, unique=True, verbose_name='Código')
    nome = models.CharField(max_length=120, verbose_name='Nome')
    tipo = models.CharField(max_length=7, choices=TIPOS, verbose_name='Tipo')
    pai = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True,
                            related_name='filhas', verbose_name='Conta superior')
    analitica = models.BooleanField(default=True, verbose_name='Recebe lançamento')
    ativa = models.BooleanField(default=True, verbose_name='Ativa')
    descricao = models.CharField(max_length=255, blank=True, verbose_name='Descrição')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['codigo']
        verbose_name = 'Conta do plano'
        verbose_name_plural = 'Plano de contas'

    def __str__(self):
        return f'{self.codigo} {self.nome}'

    @property
    def nivel(self):
        return self.codigo.count('.')


class ContaBancaria(models.Model):
    TIPOS = [
        ('CORRENTE', 'Conta corrente'),
        ('POUPANCA', 'Poupança'),
        ('APLICACAO', 'Aplicação'),
        ('CAIXA', 'Caixa (dinheiro)'),
        ('PAGAMENTO', 'Conta de pagamento / carteira digital'),
    ]

    nome = models.CharField(max_length=80, verbose_name='Apelido')
    tipo = models.CharField(max_length=10, choices=TIPOS, default='CORRENTE', verbose_name='Tipo')
    banco_codigo = models.CharField(max_length=5, blank=True, verbose_name='Código do banco')
    banco_nome = models.CharField(max_length=80, blank=True, verbose_name='Banco')
    agencia = models.CharField(max_length=10, blank=True, verbose_name='Agência')
    conta = models.CharField(max_length=20, blank=True, verbose_name='Conta')
    digito = models.CharField(max_length=2, blank=True, verbose_name='Dígito')
    titular_documento = models.CharField(max_length=14, blank=True, verbose_name='CNPJ/CPF do titular')
    titular_nome = models.CharField(max_length=150, blank=True, verbose_name='Titular')
    loja = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Loja')
    chave_pix = models.CharField(max_length=120, blank=True, verbose_name='Chave PIX')
    saldo_inicial = _dinheiro(default=ZERO, verbose_name='Saldo inicial')
    data_saldo_inicial = models.DateField(default=timezone.localdate, verbose_name='Saldo inicial em')
    ativa = models.BooleanField(default=True, verbose_name='Ativa')
    observacao = models.TextField(blank=True, verbose_name='Observação')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-ativa', 'nome']
        verbose_name = 'Conta bancária'
        verbose_name_plural = 'Contas bancárias'

    def __str__(self):
        return self.nome

    @property
    def descricao_bancaria(self):
        partes = []
        if self.banco_codigo or self.banco_nome:
            partes.append(' '.join(x for x in (self.banco_codigo, self.banco_nome) if x))
        if self.agencia:
            partes.append(f'Ag. {self.agencia}')
        if self.conta:
            partes.append(f'C/C {self.conta}' + (f'-{self.digito}' if self.digito else ''))
        return ' · '.join(partes)

    def saldo(self, ate=None):
        """Saldo na data (inclusive): inicial + movimentos não estornados a partir da data inicial."""
        qs = self.movimentos.filter(estornado=False, data__gte=self.data_saldo_inicial)
        if ate:
            qs = qs.filter(data__lte=ate)
        return self.saldo_inicial + (qs.aggregate(s=models.Sum('valor'))['s'] or ZERO)


# ── Títulos ─────────────────────────────────────────────────────────────────
class Titulo(models.Model):
    TIPOS = [('PAGAR', 'A pagar'), ('RECEBER', 'A receber')]
    STATUS = [('ABERTO', 'Em aberto'), ('PARCIAL', 'Parcial'), ('QUITADO', 'Quitado'), ('CANCELADO', 'Cancelado')]
    FORMAS = [
        ('BOLETO', 'Boleto'), ('PIX', 'PIX'), ('TED', 'TED/DOC'), ('DINHEIRO', 'Dinheiro'),
        ('CARTAO', 'Cartão'), ('DEBITO', 'Débito automático'), ('DEPOSITO', 'Depósito bancário'), ('CHEQUE', 'Cheque'),
        ('OUTRO', 'Outro'),
    ]
    ORIGENS = [('MANUAL', 'Manual'), ('NFE', 'Nota fiscal (SEFAZ)'), ('PISCOFINS', 'PIS/Cofins'),
               ('IMPORTACAO', 'Importação'), ('RECORRENTE', 'Recorrente (lançada sozinha)')]

    tipo = models.CharField(max_length=7, choices=TIPOS, db_index=True, verbose_name='Tipo')
    descricao = models.CharField(max_length=200, verbose_name='Descrição')
    pessoa_nome = models.CharField(max_length=200, blank=True, verbose_name='Fornecedor / cliente')
    pessoa_documento = models.CharField(max_length=14, blank=True, db_index=True, verbose_name='CNPJ/CPF')
    numero_documento = models.CharField(max_length=60, blank=True, verbose_name='Nº do documento')
    # 07/12/2026: na conta a pagar o campo da tela virou "Nº do chamado (opcional)"; o Nº do documento segue
    # com a NF, a importação e o legado. Sai no Fluxo Diário depois da observação ("… - Nº Chamado 123").
    numero_chamado = models.CharField(max_length=30, blank=True, default='', db_default='',
                                      verbose_name='Nº do chamado')
    # Nº do movimento no sistema de origem (importação): é a chave para reimportar sem duplicar.
    # db_default: o código já commitado (sem esta coluna) roda nos outros servidores no mesmo banco.
    # Nº do lançamento no portal: um por lançamento (as parcelas dividem o mesmo), em sequência por tipo.
    numero = models.PositiveIntegerField(null=True, blank=True, db_index=True, verbose_name='Nº')
    numero_movimento = models.CharField(max_length=30, blank=True, default='', db_default='', db_index=True,
                                        verbose_name='Nº do movimento (origem)')
    plano = models.ForeignKey(PlanoConta, on_delete=models.PROTECT, null=True, blank=True,
                              related_name='titulos', verbose_name='Plano de contas')
    loja = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Loja')
    conta_prevista = models.ForeignKey(ContaBancaria, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+', verbose_name='Conta prevista')
    forma = models.CharField(max_length=10, choices=FORMAS, blank=True, verbose_name='Forma prevista')
    codigo_barras = models.CharField(max_length=60, blank=True, verbose_name='Linha digitável')
    pix_favorecido = models.CharField(max_length=120, blank=True, verbose_name='Chave PIX do favorecido')

    emissao = models.DateField(default=timezone.localdate, verbose_name='Emissão')
    vencimento = models.DateField(db_index=True, verbose_name='Vencimento')
    competencia = models.DateField(null=True, blank=True, verbose_name='Competência')
    valor = _dinheiro(verbose_name='Valor')
    valor_baixado = _dinheiro(default=ZERO, verbose_name='Valor já baixado')
    parcela = models.PositiveSmallIntegerField(default=1, verbose_name='Parcela')
    parcelas = models.PositiveSmallIntegerField(default=1, verbose_name='De')
    grupo = models.UUIDField(default=uuid.uuid4, db_index=True, verbose_name='Grupo das parcelas')

    status = models.CharField(max_length=9, choices=STATUS, default='ABERTO', db_index=True, verbose_name='Situação')
    observacao = models.TextField(blank=True, verbose_name='Observação')
    anexo = models.FileField(upload_to=caminho_anexo_titulo, storage=_storage_de_midia(), null=True, blank=True,
                             verbose_name='Anexo')
    anexo_nome = models.CharField(max_length=255, blank=True, verbose_name='Nome do anexo')
    origem = models.CharField(max_length=10, choices=ORIGENS, default='MANUAL', verbose_name='Origem')
    nota = models.ForeignKey('contagem_caixa.NotaRecebida', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='titulos', verbose_name='Nota fiscal')
    # A nota da lista de Notas fiscais (/financeiro/notas/) que gerou o título ("Lançar").
    nota_fiscal = models.ForeignKey('financeiro.NotaFiscalEmitida', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='titulos', verbose_name='Nota fiscal (lista de notas)')

    cancelado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                      blank=True, related_name='+', verbose_name='Cancelado por')
    cancelado_em = models.DateTimeField(null=True, blank=True, verbose_name='Cancelado em')
    motivo_cancelamento = models.CharField(max_length=255, blank=True, verbose_name='Motivo do cancelamento')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name='Criado por')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['vencimento', 'id']
        verbose_name = 'Título'
        verbose_name_plural = 'Títulos'
        indexes = [models.Index(fields=['tipo', 'status', 'vencimento'])]

    def __str__(self):
        return f'{self.get_tipo_display()} · {self.descricao} · {self.vencimento:%d/%m/%Y}'

    @property
    def saldo(self):
        if self.status == 'CANCELADO':
            return ZERO
        return max(self.valor - self.valor_baixado, ZERO)

    @property
    def vencido(self):
        return self.status in ('ABERTO', 'PARCIAL') and self.vencimento < timezone.localdate()

    @property
    def rotulo_parcela(self):
        return f'{self.parcela}/{self.parcelas}' if self.parcelas > 1 else ''


class RateioTitulo(models.Model):
    """Quanto de um título é de cada loja. O título continua um só (um pagamento); isto só informa a divisão.

    A soma das linhas é o valor do título. `Titulo.loja` fica com a loja de maior parte (a "principal").
    """
    titulo = models.ForeignKey(Titulo, on_delete=models.CASCADE, related_name='rateios', verbose_name='Título')
    loja = models.ForeignKey('users.Sector', on_delete=models.PROTECT, related_name='+', null=True, blank=True,
                             verbose_name='Loja')
    # Loja digitada à mão (não cadastrada no portal); vale quando `loja` está vazia.
    loja_nome = models.CharField(max_length=120, blank=True, default='', db_default='', verbose_name='Loja (digitada)')
    valor = _dinheiro(verbose_name='Valor da loja')

    class Meta:
        ordering = ['-valor', 'id']
        unique_together = [('titulo', 'loja')]
        verbose_name = 'Rateio do título'
        verbose_name_plural = 'Rateios dos títulos'

    def __str__(self):
        return f'{self.titulo_id} · {self.nome}: {self.valor}'

    @property
    def nome(self):
        return self.loja.name if self.loja_id else (self.loja_nome or '—')


class Baixa(models.Model):
    """Um pagamento (ou recebimento) de um título. Não se apaga: estorna-se."""

    titulo = models.ForeignKey(Titulo, on_delete=models.PROTECT, related_name='baixas', verbose_name='Título')
    data = models.DateField(db_index=True, verbose_name='Data do pagamento')
    valor = _dinheiro(verbose_name='Valor principal')
    juros = _dinheiro(default=ZERO, verbose_name='Juros')
    multa = _dinheiro(default=ZERO, verbose_name='Multa')
    desconto = _dinheiro(default=ZERO, verbose_name='Desconto')
    conta = models.ForeignKey(ContaBancaria, on_delete=models.PROTECT, related_name='baixas',
                              verbose_name='Conta')
    forma = models.CharField(max_length=10, choices=Titulo.FORMAS, verbose_name='Forma')
    observacao = models.CharField(max_length=255, blank=True, verbose_name='Observação')
    comprovante = models.FileField(upload_to=caminho_comprovante_baixa, storage=_storage_de_midia(),
                                   null=True, blank=True, verbose_name='Comprovante')
    comprovante_nome = models.CharField(max_length=255, blank=True)

    estornada = models.BooleanField(default=False, db_index=True, verbose_name='Estornada')
    estornada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                      blank=True, related_name='+', verbose_name='Estornada por')
    estornada_em = models.DateTimeField(null=True, blank=True, verbose_name='Estornada em')
    motivo_estorno = models.CharField(max_length=255, blank=True, verbose_name='Motivo do estorno')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name='Baixado por')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-data', '-id']
        verbose_name = 'Baixa'
        verbose_name_plural = 'Baixas'

    def __str__(self):
        return f'Baixa de {self.titulo} em {self.data:%d/%m/%Y}'

    @property
    def total(self):
        """O que de fato saiu/entrou na conta."""
        return self.valor + self.juros + self.multa - self.desconto


# ── Banco ───────────────────────────────────────────────────────────────────
class MovimentoBancario(models.Model):
    """O que passa na conta: + entra, − sai."""

    ORIGENS = [('BAIXA', 'Baixa de título'), ('AJUSTE', 'Lançamento avulso'),
               ('TRANSFERENCIA', 'Transferência entre contas'),
               # 04/12/2026: "Permita editar o saldo das contas manualmente e sinalize" — a diferença entre o
               # saldo do portal e o informado vira este movimento (servicos.ajustar_saldo).
               ('SALDO', 'Ajuste manual de saldo')]

    conta = models.ForeignKey(ContaBancaria, on_delete=models.PROTECT, related_name='movimentos',
                              verbose_name='Conta')
    data = models.DateField(db_index=True, verbose_name='Data')
    valor = _dinheiro(verbose_name='Valor (+ entrada / − saída)')
    descricao = models.CharField(max_length=200, verbose_name='Descrição')
    origem = models.CharField(max_length=13, choices=ORIGENS, default='AJUSTE', verbose_name='Origem')
    baixa = models.OneToOneField(Baixa, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='movimento', verbose_name='Baixa')
    plano = models.ForeignKey(PlanoConta, on_delete=models.PROTECT, null=True, blank=True,
                              related_name='movimentos', verbose_name='Plano de contas')
    transferencia = models.UUIDField(null=True, blank=True, db_index=True,
                                     verbose_name='Par da transferência')
    estornado = models.BooleanField(default=False, db_index=True, verbose_name='Estornado')
    conciliado = models.BooleanField(default=False, db_index=True, verbose_name='Conciliado')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name='Lançado por')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-data', '-id']
        verbose_name = 'Movimento bancário'
        verbose_name_plural = 'Movimentos bancários'

    def __str__(self):
        return f'{self.conta} · {self.data:%d/%m/%Y} · {self.valor}'


class ExtratoImportacao(models.Model):
    conta = models.ForeignKey(ContaBancaria, on_delete=models.CASCADE, related_name='importacoes')
    arquivo_nome = models.CharField(max_length=255, verbose_name='Arquivo')
    formato = models.CharField(max_length=4, verbose_name='Formato')
    inicio = models.DateField(null=True, blank=True)
    fim = models.DateField(null=True, blank=True)
    linhas_novas = models.PositiveIntegerField(default=0)
    linhas_repetidas = models.PositiveIntegerField(default=0)
    importado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                      blank=True, related_name='+')
    importado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-importado_em']


class ExtratoLinha(models.Model):
    """Uma linha do extrato do banco, à espera de casar com um movimento."""

    conta = models.ForeignKey(ContaBancaria, on_delete=models.CASCADE, related_name='extrato')
    importacao = models.ForeignKey(ExtratoImportacao, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='linhas')
    data = models.DateField(db_index=True)
    valor = _dinheiro()
    descricao = models.CharField(max_length=255, blank=True)
    documento = models.CharField(max_length=80, blank=True, verbose_name='Documento / FITID')
    identificador = models.CharField(max_length=120, verbose_name='Identificador único')
    movimento = models.OneToOneField(MovimentoBancario, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='extrato_linha')
    ignorada = models.BooleanField(default=False)
    conciliada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+')
    conciliada_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-data', 'id']
        constraints = [models.UniqueConstraint(fields=['conta', 'identificador'], name='fin_extrato_linha_unica')]

    @property
    def conciliada(self):
        return self.movimento_id is not None


# ── Cartões ─────────────────────────────────────────────────────────────────
class EstabelecimentoCartao(models.Model):
    """Código do estabelecimento na adquirente (EC) → loja."""

    codigo = models.CharField(max_length=40, unique=True, verbose_name='Código do estabelecimento')
    adquirente = models.CharField(max_length=40, blank=True, verbose_name='Adquirente')
    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='+', verbose_name='Loja')

    class Meta:
        ordering = ['codigo']


class RecebivelCartao(models.Model):
    """Uma venda no cartão segundo a adquirente (Cielo, Rede, Stone, Getnet…)."""

    STATUS = [('PENDENTE', 'Sem par'), ('CONCILIADO', 'Conciliado'), ('DIVERGENTE', 'Valor diferente'),
              ('IGNORADO', 'Ignorado')]

    adquirente = models.CharField(max_length=40, blank=True, verbose_name='Adquirente')
    estabelecimento = models.CharField(max_length=40, blank=True, db_index=True, verbose_name='Estabelecimento')
    loja = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Loja')
    data_venda = models.DateField(db_index=True, verbose_name='Data da venda')
    nsu = models.CharField(max_length=40, db_index=True, verbose_name='NSU')
    autorizacao = models.CharField(max_length=40, blank=True, verbose_name='Autorização')
    bandeira = models.CharField(max_length=40, blank=True, verbose_name='Bandeira')
    modalidade = models.CharField(max_length=40, blank=True, verbose_name='Modalidade')
    parcelas = models.PositiveSmallIntegerField(default=1, verbose_name='Parcelas')
    valor_bruto = _dinheiro(verbose_name='Valor bruto')
    taxa = _dinheiro(default=ZERO, verbose_name='Taxa')
    valor_liquido = _dinheiro(default=ZERO, verbose_name='Valor líquido')
    previsao_pagamento = models.DateField(null=True, blank=True, verbose_name='Previsão de pagamento')
    identificador = models.CharField(max_length=160, unique=True, verbose_name='Identificador único')

    venda = models.ForeignKey('vendas.Venda', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='recebiveis_cartao', verbose_name='Venda no portal')
    status = models.CharField(max_length=10, choices=STATUS, default='PENDENTE', db_index=True)
    observacao = models.CharField(max_length=255, blank=True)
    conciliado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+')
    conciliado_em = models.DateTimeField(null=True, blank=True)
    importado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                      blank=True, related_name='+')
    importado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-data_venda', 'id']


# ── Rastreabilidade ─────────────────────────────────────────────────────────
class LogFinanceiro(models.Model):
    """Quem fez, o quê, quando e de onde — com o antes e o depois."""

    ACOES = [
        ('CRIAR', 'Criou'), ('EDITAR', 'Editou'), ('EXCLUIR', 'Excluiu'), ('CANCELAR', 'Cancelou'),
        ('BAIXAR', 'Baixou'), ('ESTORNAR', 'Estornou'), ('EDITAR_BAIXA', 'Editou a baixa'),
        ('IMPORTAR', 'Importou'), ('CONCILIAR', 'Conciliou'), ('DESCONCILIAR', 'Desfez a conciliação'),
        ('ACESSO', 'Mudou acessos'), ('EXPORTAR', 'Exportou'), ('MANIFESTAR', 'Manifestou nota'),
        ('BLOQUEAR', 'Bloqueou'), ('DESBLOQUEAR', 'Desbloqueou'),
        ('EMITIR', 'Emitiu nota'), ('CORRIGIR', 'Carta de correção'), ('CONFIGURAR', 'Mudou a configuração'),
    ]

    quando = models.DateTimeField(default=timezone.now, db_index=True, verbose_name='Quando')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='+', verbose_name='Usuário')
    usuario_nome = models.CharField(max_length=200, blank=True, verbose_name='Nome na hora')
    usuario_setor = models.CharField(max_length=120, blank=True, verbose_name='Setor na hora')
    acao = models.CharField(max_length=12, choices=ACOES, db_index=True, verbose_name='Ação')
    area = models.CharField(max_length=20, blank=True, db_index=True, verbose_name='Área')
    objeto_tipo = models.CharField(max_length=40, blank=True, db_index=True, verbose_name='Tipo')
    objeto_id = models.CharField(max_length=40, blank=True, db_index=True, verbose_name='ID')
    descricao = models.CharField(max_length=300, verbose_name='O que aconteceu')
    valor = _dinheiro(null=True, blank=True, verbose_name='Valor')
    loja = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Loja do movimento')
    antes = models.JSONField(null=True, blank=True, verbose_name='Antes')
    depois = models.JSONField(null=True, blank=True, verbose_name='Depois')
    ip = models.GenericIPAddressField(null=True, blank=True, verbose_name='IP')
    dispositivo = models.CharField(max_length=255, blank=True, verbose_name='Navegador / dispositivo')
    rota = models.CharField(max_length=255, blank=True, verbose_name='Tela')

    class Meta:
        ordering = ['-quando', '-id']
        verbose_name = 'Registro de auditoria'
        verbose_name_plural = 'Auditoria do Financeiro'
        indexes = [models.Index(fields=['objeto_tipo', 'objeto_id'])]

    def __str__(self):
        return f'{self.quando:%d/%m/%Y %H:%M} · {self.usuario_nome} · {self.descricao}'


# ── Fechamento de caixa (30/10/2026) ────────────────────────────────────────
class ConfiguracaoFechamento(models.Model):
    """Registro único: o prazo do fechamento e se ele trava as alterações."""

    travar_apos_prazo = models.BooleanField(
        default=True, verbose_name='Bloquear alterações depois do prazo',
        help_text='Ligado, o fechamento do dia só muda até a hora limite do dia seguinte (o SUPERADMIN continua podendo).')
    hora_limite = models.TimeField(default=time(10, 0), verbose_name='Hora limite do dia seguinte')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração do fechamento de caixa'
        verbose_name_plural = 'Configuração do fechamento de caixa'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def atual(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class AcessoFechamento(models.Model):
    """Liberação individual do Fechamento de caixa (só o SUPERADMIN mexe).

    Gestor: todas as lojas, preenche, edita e bloqueia. Visualizador: só a loja
    escolhida, só leitura.
    """

    GESTOR = 'GESTOR'
    VISUALIZADOR = 'VISUALIZADOR'
    PAPEIS = [(GESTOR, 'Gestor · todas as lojas'), (VISUALIZADOR, 'Visualizador · uma loja')]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='acesso_fechamento', verbose_name='Pessoa')
    papel = models.CharField(max_length=12, choices=PAPEIS, default=VISUALIZADOR, verbose_name='Papel')
    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, null=True, blank=True, related_name='+',
                             verbose_name='Loja (visualizador)')
    liberado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Acesso ao fechamento de caixa'
        verbose_name_plural = 'Acessos ao fechamento de caixa'

    def __str__(self):
        return f'{self.user} — {self.get_papel_display()}'


class FechamentoCaixa(models.Model):
    """O fechamento do caixa de uma loja num dia."""

    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='+', verbose_name='Loja')
    data = models.DateField(db_index=True, verbose_name='Dia')
    entradas = _dinheiro(default=Decimal('0'), verbose_name='Entradas')
    sangrias = _dinheiro(default=Decimal('0'), verbose_name='Sangrias')
    caixa_fisico = _dinheiro(null=True, blank=True, verbose_name='Contagem do caixa físico')
    agoracred = _dinheiro(default=Decimal('0'), verbose_name='AgoraCred')
    renova_allied_qtd = models.PositiveIntegerField(default=0, verbose_name='Renova Allied (quantidade)')
    # db_default: o código commitado (sem estas colunas) roda nos outros servidores no mesmo banco.
    renova_vini_valor = _dinheiro(default=Decimal('0'), db_default=Decimal('0'), verbose_name='Renova Vini (valor)')
    renova_vini_qtd = models.PositiveIntegerField(default=0, db_default=0, verbose_name='Renova Vini (quantidade)')
    observacao = models.TextField(blank=True, verbose_name='Observação')
    bloqueado = models.BooleanField(default=False, verbose_name='Bloqueado')
    bloqueado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    bloqueado_em = models.DateTimeField(null=True, blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    CAMPOS = ('entradas', 'sangrias', 'caixa_fisico', 'agoracred', 'renova_allied_qtd', 'renova_vini_valor',
              'renova_vini_qtd', 'observacao')

    class Meta:
        verbose_name = 'Fechamento de caixa'
        verbose_name_plural = 'Fechamentos de caixa'
        ordering = ['-data', 'loja__name']
        constraints = [models.UniqueConstraint(fields=['loja', 'data'], name='fin_fechamento_loja_dia')]

    def __str__(self):
        return f'Fechamento {self.loja} {self.data:%d/%m/%Y}'

    def retrato(self):
        return {c: (str(getattr(self, c)) if getattr(self, c) is not None else None) for c in self.CAMPOS}


# ── Despesas recorrentes (04/11/2026) ───────────────────────────────────────
def antes_do_fim_de_semana(dia):
    """Sábado ou domingo → a sexta-feira anterior; dia de semana fica como está."""
    return dia - timedelta(days=max(0, dia.weekday() - 4))


class DespesaRecorrente(models.Model):
    """Uma conta que volta todo mês: a água da loja, o aluguel, a internet da sala 101.

    O que ela custou em cada mês fica em ``DespesaMes``: vem do título de Contas
    a Pagar ligado ao mês ou, se a conta não passa por lá, do que foi anotado à mão.
    """

    nome = models.CharField(max_length=120, verbose_name='Nome')
    tipo = models.CharField(max_length=60, db_index=True, verbose_name='Tipo de despesa')
    fornecedor = models.CharField(max_length=200, blank=True, verbose_name='Fornecedor')
    fornecedor_documento = models.CharField(max_length=14, blank=True, verbose_name='CNPJ/CPF do fornecedor')
    loja = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Loja (vazio = escritório)')
    plano = models.ForeignKey(PlanoConta, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+', verbose_name='Plano de contas')
    valor_esperado = _dinheiro(verbose_name='Valor esperado')
    dia_vencimento = models.PositiveSmallIntegerField(verbose_name='Dia do vencimento')
    termo_titulo = models.CharField(max_length=80, blank=True, verbose_name='Palavra na descrição do título',
                                    help_text='Separa contas do mesmo fornecedor (ex.: "SALA 101").')
    inicio = models.DateField(verbose_name='Acompanhar desde (mês)')
    ativa = models.BooleanField(default=True, db_index=True, verbose_name='Ativa')
    observacao = models.TextField(blank=True, verbose_name='Observação')
    # Conta a pagar "Recorrente" (03/12/2026): o portal lança sozinho o título de cada mês, no dia do
    # vencimento, copiando o título que a criou (forma, conta, PIX, rateio...). ``lancado_ate`` é o último
    # mês já lançado: cancelar ou excluir o título de um mês não faz ele voltar.
    lanca_titulo = models.BooleanField(default=False, db_default=False,
                                       verbose_name='Lança a conta a pagar sozinha todo mês')
    # 14/12/2026: "antecipar caso caia no fim de semana" — vence na sexta-feira anterior.
    antecipar_fim_de_semana = models.BooleanField(default=False, db_default=False,
                                                  verbose_name='Antecipa o vencimento que cai no fim de semana')
    titulo_modelo = models.ForeignKey('financeiro.Titulo', on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+', verbose_name='Título que originou')
    lancado_ate = models.DateField(null=True, blank=True, verbose_name='Contas a pagar lançadas até (mês)')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name='Cadastrada por')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['tipo', 'nome', 'id']
        verbose_name = 'Despesa recorrente'
        verbose_name_plural = 'Despesas recorrentes'

    def __str__(self):
        return self.nome

    def vencimento_em(self, competencia):
        """O dia do vencimento naquele mês (dia 31 em fevereiro cai no último dia).

        Com ``antecipar_fim_de_semana``, sábado e domingo viram a sexta anterior (que pode ser do mês de trás).
        """
        ultimo = calendar.monthrange(competencia.year, competencia.month)[1]
        dia = competencia.replace(day=min(self.dia_vencimento, ultimo))
        return antes_do_fim_de_semana(dia) if self.antecipar_fim_de_semana else dia


class DespesaMes(models.Model):
    """O mês de uma despesa. Com título vinculado, valor e situação vêm do título."""

    despesa = models.ForeignKey(DespesaRecorrente, on_delete=models.CASCADE, related_name='meses',
                                verbose_name='Despesa')
    competencia = models.DateField(db_index=True, verbose_name='Mês')
    valor = _dinheiro(null=True, blank=True, verbose_name='Valor da conta')
    vencimento = models.DateField(null=True, blank=True, verbose_name='Vencimento neste mês')
    pago_em = models.DateField(null=True, blank=True, verbose_name='Pago em')
    valor_pago = _dinheiro(null=True, blank=True, verbose_name='Valor pago')
    sem_cobranca = models.BooleanField(default=False, verbose_name='Sem cobrança neste mês')
    observacao = models.CharField(max_length=255, blank=True, verbose_name='Observação')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+', verbose_name='Atualizado por')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['despesa', 'competencia']
        verbose_name = 'Mês da despesa recorrente'
        verbose_name_plural = 'Meses das despesas recorrentes'
        constraints = [models.UniqueConstraint(fields=['despesa', 'competencia'], name='fin_despesa_mes_unico')]

    def __str__(self):
        return f'{self.despesa} · {self.competencia:%m/%Y}'


class DespesaMesTitulo(models.Model):
    """Título de Contas a Pagar ligado a um mês. Um mês pode ter vários; o título, um só mês."""

    mes = models.ForeignKey(DespesaMes, on_delete=models.CASCADE, related_name='vinculos', verbose_name='Mês')
    titulo = models.OneToOneField(Titulo, on_delete=models.CASCADE, related_name='vinculo_recorrente',
                                  verbose_name='Título')
    vinculado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+', verbose_name='Vinculado por')
    vinculado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['titulo__vencimento', 'id']
        verbose_name = 'Título do mês da despesa'
        verbose_name_plural = 'Títulos dos meses das despesas'

    def __str__(self):
        return f'{self.mes} ← {self.titulo_id}'


# Emissão de NF-e (saída, entrada e devolução) — modelos no arquivo próprio.
from .models_nfe import (ConfiguracaoNFe, EmitenteNFe, EventoNotaFiscal, ItemNotaFiscal,  # noqa: E402,F401
                         NotaFiscalEmitida)
