"""Visão SAP: espelho local da auditoria SAP × Vivo go.

A fonte é a view ``vw_auditoria_visao_geral`` do MySQL do SAP, que não tem
chave e leva ~30 s para ser lida inteira. Por isso o portal guarda um espelho:
a tela filtra, ordena e pagina em cima do Postgres (rápido), e a leitura do
MySQL acontece só quando alguém manda atualizar.

Cada linha ganha uma ``chave`` — o sha1 das colunas que identificam a
divergência (tipo do erro, venda, documento, produto, serial, ordem, nota e os
dois valores). Medido em 24/09/2026: 4.022 linhas, 4.022 chaves distintas. É
essa chave que segura o "resolvida", que é do portal e não do SAP.
"""
import hashlib
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

# As colunas que dizem *qual* divergência é esta. Mudou alguma delas, é outra
# linha — e é isso que se quer: a auditoria mudou, a marcação não vale mais.
COLUNAS_IDENTIDADE = (
    'TIPO_ERRO', 'DATA_VENDA', 'PDV', 'ID_VENDA', 'DOCUMENTO_VIVOGO', 'DOCUMENTO_SAP',
    'SKU_VIVOGO', 'COD_MATERIAL_SAP', 'SERIAL_VIVOGO', 'SERIAL_SAP', 'ORDEM_SAP',
    'NUM_FAT_SAP', 'VALOR_SAP', 'VALOR_VIVO_GO',
)


def chave_de(linha):
    """sha1 das colunas de identidade da linha da view."""
    partes = []
    for coluna in COLUNAS_IDENTIDADE:
        valor = linha.get(coluna)
        partes.append('' if valor is None else str(valor))
    return hashlib.sha1('\x1f'.join(partes).encode('utf-8')).hexdigest()


class LinhaAuditoria(models.Model):
    """Uma divergência da auditoria, espelhada do SAP."""

    chave = models.CharField(max_length=40, unique=True, verbose_name='Chave')

    # ── o que veio do SAP (o resto da linha fica em `dados`) ────────────────
    tipo_erro = models.CharField(max_length=60, blank=True, db_index=True, verbose_name='Tipo do erro')
    data_venda = models.DateField(null=True, blank=True, db_index=True, verbose_name='Data da venda')
    pdv = models.CharField(max_length=120, blank=True, db_index=True, verbose_name='PDV')
    loja_vivogo = models.CharField(max_length=120, blank=True, verbose_name='Loja Vivo go')
    id_venda = models.CharField(max_length=60, blank=True, db_index=True, verbose_name='ID da venda')
    nome_cliente = models.CharField(max_length=180, blank=True, verbose_name='Cliente')
    documento_vivogo = models.CharField(max_length=30, blank=True, verbose_name='Documento')
    produto_vivogo = models.CharField(max_length=255, blank=True, verbose_name='Produto Vivo go')
    produto_sap = models.CharField(max_length=255, blank=True, verbose_name='Produto SAP')
    sku_vivogo = models.CharField(max_length=60, blank=True, verbose_name='SKU Vivo go')
    serial_vivogo = models.CharField(max_length=300, blank=True, verbose_name='Serial Vivo go')
    serial_sap = models.TextField(blank=True, verbose_name='Serial SAP')
    ordem_sap = models.CharField(max_length=30, blank=True, verbose_name='Ordem SAP')
    num_fat_sap = models.CharField(max_length=40, blank=True, verbose_name='Nota fiscal')
    status_nf = models.CharField(max_length=60, blank=True, verbose_name='Status da NF')
    valor_sap = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                    verbose_name='Valor SAP')
    valor_vivogo = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                       verbose_name='Valor Vivo go')
    diferenca_valor = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                          verbose_name='Diferença de valor')
    situacao_valor = models.CharField(max_length=180, blank=True, verbose_name='Situação do valor')
    status_documento = models.CharField(max_length=40, blank=True, verbose_name='Documento')
    status_produto = models.CharField(max_length=40, blank=True, verbose_name='Produto')
    status_valor = models.CharField(max_length=40, blank=True, verbose_name='Valor')
    status_loja = models.CharField(max_length=40, blank=True, verbose_name='Loja')
    status_data = models.CharField(max_length=40, blank=True, verbose_name='Data')
    diferenca_dias = models.IntegerField(null=True, blank=True, verbose_name='Diferença em dias')
    diferenca_explicita = models.TextField(blank=True, verbose_name='O que está diferente')
    pontuacao_indicios = models.IntegerField(null=True, blank=True, verbose_name='Pontuação dos indícios')
    # Vem da SAP.zs103_final (a view não traz), pela nota fiscal — 28/10/2026.
    forma_pagamento = models.CharField(max_length=80, blank=True, default='', db_default='',
                                       verbose_name='Forma de pagamento')
    dados = models.JSONField(default=dict, blank=True, verbose_name='Linha completa')

    # ── controle do espelho ─────────────────────────────────────────────────
    ativa = models.BooleanField(default=True, db_index=True, verbose_name='Ainda está na auditoria')
    visto_em = models.DateTimeField(default=timezone.now, verbose_name='Visto pela última vez em')
    sumiu_em = models.DateTimeField(null=True, blank=True, verbose_name='Sumiu da auditoria em')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    # ── o que é do portal ───────────────────────────────────────────────────
    resolvida = models.BooleanField(default=False, db_index=True, verbose_name='Resolvida')
    resolvida_em = models.DateTimeField(null=True, blank=True, verbose_name='Marcada em')
    resolvida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='linhas_sap_marcadas', verbose_name='Quem marcou')
    observacao = models.TextField(blank=True, verbose_name='Observação')

    class Meta:
        verbose_name = 'Linha da auditoria SAP'
        verbose_name_plural = 'Linhas da auditoria SAP'
        ordering = ['-data_venda', 'pdv', 'id_venda']
        indexes = [
            models.Index(fields=['ativa', 'resolvida']),
            models.Index(fields=['tipo_erro', 'data_venda']),
            models.Index(fields=['pdv', 'data_venda']),
        ]

    def __str__(self):
        return f'{self.tipo_erro} — venda {self.id_venda or "?"} ({self.pdv})'

    @property
    def diferenca_em_reais(self):
        """Quanto de dinheiro está em jogo nesta linha (sempre positivo)."""
        return abs(self.diferenca_valor) if self.diferenca_valor is not None else None

    @property
    def situacao(self):
        return 'RESOLVIDA' if self.resolvida else 'ABERTA'

    @property
    def imei_errado(self):
        """O par desta venda com o serial digitado errado (os dois seriais e o motivo), ou None."""
        ficha = (self.dados or {}).get(CHAVE_IMEI)
        return ficha if isinstance(ficha, dict) else None

    @property
    def conferir_imei(self):
        """O palpite que não deu certeza: a linha continua na lista dela, com este aviso."""
        return (self.dados or {}).get(CHAVE_CONFERIR_IMEI) or ''

    @property
    def voltou(self):
        """Foi marcada como resolvida mas continua aparecendo na auditoria."""
        return bool(self.resolvida and self.ativa)

    def estado_da_resolucao(self, corte):
        """'pendente' (marcada e o SAP leu depois e ela continua lá), 'aguardando'
        (marcada depois da última leitura) ou '' (aberta, ou já saiu do SAP).

        `corte`: início da última leitura do SAP que deu certo (``inicio_da_ultima_leitura``).
        """
        if not (self.resolvida and self.ativa):
            return ''
        if corte and self.resolvida_em and self.resolvida_em < corte:
            return 'pendente'
        return 'aguardando'

    def marcar(self, usuario, resolvida, observacao=''):
        """Marca (ou desmarca) como resolvida, guardando quem foi.

        Toda passagem fica no histórico: desmarcar não apaga quem tinha
        marcado, senão a pergunta "quem deu isso como resolvido?" ficaria sem
        resposta justamente quando ela importa.
        """
        self.resolvida = bool(resolvida)
        self.resolvida_em = timezone.now()
        self.resolvida_por = usuario if getattr(usuario, 'pk', None) else None
        if observacao:
            self.observacao = observacao[:2000]
        self.save(update_fields=['resolvida', 'resolvida_em', 'resolvida_por',
                                 'observacao', 'atualizado_em'])
        return MarcacaoAuditoria.objects.create(
            linha=self, usuario=self.resolvida_por, resolvida=self.resolvida,
            observacao=(observacao or '')[:2000])


class MarcacaoAuditoria(models.Model):
    """Cada vez que alguém marcou ou desmarcou uma linha."""

    linha = models.ForeignKey(LinhaAuditoria, on_delete=models.CASCADE,
                              related_name='marcacoes', verbose_name='Linha')
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='marcacoes_sap', verbose_name='Quem')
    resolvida = models.BooleanField(verbose_name='Marcou como resolvida')
    observacao = models.TextField(blank=True, verbose_name='Observação')
    quando = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Quando')

    class Meta:
        verbose_name = 'Marcação da auditoria SAP'
        verbose_name_plural = 'Marcações da auditoria SAP'
        ordering = ['-quando']

    def __str__(self):
        quem = self.usuario.full_name if self.usuario else 'alguém'
        return f'{quem} {"resolveu" if self.resolvida else "reabriu"} em {self.quando:%d/%m/%Y %H:%M}'


# Divergência de valor abaixo de R$ 1,00 não é problema para tratar: arredondamento,
# centavo de imposto. A linha do tipo VALOR com diferença menor que isso sai da lista,
# do painel e dos filtros (continua no espelho — se a diferença crescer, ela volta).
LIMITE_VALOR_DESPREZIVEL = Decimal('1.00')


TIPO_SEM_NF = 'SEM NF'
# Item lançado no Vivo GO cujo serial não está no SAP (17/11/2026). A view da auditoria
# não traz esse lado: o espelho monta a linha a partir da vw_conferencia_vendas_produtos
# (auditoria_sap/espelho.py, ``linhas_nao_lancadas_no_sap``).
TIPO_NAO_LANCADA_NO_SAP = 'VENDA NÃO ENCONTRADA NO SAP'
TIPOS_SERIAL = ('SERIAL ERRADO NO VIVO GO', 'SERIAL AUSENTE NO VIVO GO')

# O que a loja de fato precisa ajustar (28/10/2026). Os outros tipos da auditoria
# (valor, produto, documento, data, loja, bônus fabricante) continuam no espelho,
# mas saem da Visão SAP. Cada grupo é uma aba.
# "IMEI ERRADO" (15/12/2026) não vem da view: é o que a tela mostra para a venda "não encontrada" de um lado
# que é a do outro com o serial digitado errado (auditoria_sap/imei_errado.py). O ``tipo_erro`` gravado não muda.
TIPO_IMEI_ERRADO = 'IMEI ERRADO'
TIPO_NAO_ENCONTRADA_NO_VIVOGO = 'VENDA NÃO ENCONTRADA NO VIVO GO'
GRUPOS_DA_TELA = (
    ('serial', 'IMEI errado', (TIPO_IMEI_ERRADO,) + TIPOS_SERIAL),
    ('vivogo', 'Lançado no SAP e não no Vivo GO', (TIPO_NAO_ENCONTRADA_NO_VIVOGO,)),
    ('nao_sap', 'Lançadas no Vivo GO e não no SAP', (TIPO_NAO_LANCADA_NO_SAP,)),
    ('sem_nf', 'Sem NF', (TIPO_SEM_NF,)),
)
TIPOS_DA_TELA = tuple(t for _c, _r, tipos in GRUPOS_DA_TELA for t in tipos)


def q_sem_nf():
    """A linha conta como "Sem NF" — o erro que vem SEMPRE na frente (17/11/2026).

    Vale quando o tipo já é SEM NF, quando a nota da própria linha está "SEM NF"
    (a view manda serial errado e venda não encontrada com a NF pendente) ou
    quando outra linha da mesma venda está sem NF (a venda tem vários erros).
    """
    irma_sem_nf = LinhaAuditoria.objects.filter(
        models.Q(tipo_erro=TIPO_SEM_NF) | models.Q(status_nf__iexact=TIPO_SEM_NF),
        id_venda=models.OuterRef('id_venda'), ativa=models.OuterRef('ativa'))
    return (models.Q(tipo_erro=TIPO_SEM_NF) | models.Q(status_nf__iexact=TIPO_SEM_NF)
            | (~models.Q(id_venda='') & models.Exists(irma_sem_nf)))


def tipo_principal():
    """O erro que a tela mostra: "SEM NF" se está sem nota, "IMEI ERRADO" se tem par, senão o tipo da view."""
    return models.Case(models.When(q_sem_nf(), then=models.Value(TIPO_SEM_NF)),
                       models.When(q_imei_errado(), then=models.Value(TIPO_IMEI_ERRADO)),
                       default=models.F('tipo_erro'), output_field=models.CharField())


def com_tipo_principal(qs):
    """A consulta com ``tipo_principal`` — é por ele que a tela conta, filtra e mostra."""
    return qs.annotate(tipo_principal=tipo_principal())


# Possível erro de serial (18/11/2026): o item do Vivo GO que "não está no SAP" e a
# venda do SAP que "não está no Vivo GO" são, muitas vezes, a mesma venda com o serial
# digitado errado — mesmo cliente, mesmo dia, serial com um dígito trocado. A view só
# casa isso quando o SKU também bate (CPF + SKU + DATA); com o SKU diferente
# (TGSA609B2000 × TGSA609B4000) os dois lados ficavam nas listas. O espelho cruza os dois
# lados (auditoria_sap/imei_errado.py) e guarda em ``dados``:
#   MARCA_POSSIVEL_SERIAL  a linha tem par, com o outro lado por extenso (os dois lados levam);
#   CHAVE_IMEI             a ficha do par — só na linha que a tela mostra, para o par contar uma vez;
#   CHAVE_CONFERIR_IMEI    o palpite fraco: não casa, a linha continua na lista dela com o aviso.
# Até 15/12/2026 o par sumia da tela ("o D-1 concilia"); agora aparece como IMEI errado.
MARCA_POSSIVEL_SERIAL = 'POSSIVEL_ERRO_SERIAL'
CHAVE_IMEI = 'IMEI_ERRADO'
CHAVE_CONFERIR_IMEI = 'CONFERIR_IMEI'


# Achada em outro período (22/12/2026). Pedido, na aba "Lançadas no Vivo GO e não no SAP": "Essa venda foi
# encontrada em outro período, se isso acontecer, tirar ela da verificação de erros em qualquer data." A venda do
# Vivo GO cujo serial o SAP faturou em outra data (a vw_conferencia só casa perto da data da venda) leva em
# ``dados`` a fatura achada ("17/12/2026 · NF 9117095429") e sai da Visão SAP inteira — abas, contagens,
# "saíram/corrigidas" e qualquer mês — e dos chips da Rotina ADM. ``espelho.marcar_achadas_em_outro_periodo``.
MARCA_OUTRO_PERIODO = 'ACHADA_EM_OUTRO_PERIODO'


def q_achada_em_outro_periodo():
    return models.Q(dados__has_key=MARCA_OUTRO_PERIODO)


def q_possivel_erro_serial():
    return models.Q(dados__has_key=MARCA_POSSIVEL_SERIAL)


def q_imei_errado():
    """A linha que mostra o par (a outra ponta dele fica fora da tela)."""
    return models.Q(dados__has_key=CHAVE_IMEI)


def _q_outra_ponta():
    return q_possivel_erro_serial() & ~q_imei_errado()


def q_serial_tirado_da_tela():
    """A outra ponta de um IMEI errado: já está na linha do par (sem NF continua: a nota é outro problema)."""
    return models.Q(tipo_erro__in=TIPOS_DA_TELA) & _q_outra_ponta() & ~q_sem_nf()


def q_da_tela(grupo=''):
    """Só os tipos que a Visão SAP mostra; com ``grupo``, só os daquela aba.

    A aba vai pelo erro principal: linha sem NF cai em "Sem NF" mesmo que a view
    a mande como serial errado ou venda não encontrada — e sai da outra aba. A venda
    com par vai para "IMEI errado", uma linha por par.
    """
    fora = ~q_achada_em_outro_periodo()  # faturada no SAP em outra data: fora da verificação em qualquer aba
    tela = models.Q(tipo_erro__in=TIPOS_DA_TELA) & ~(_q_outra_ponta() & ~q_sem_nf()) & fora
    tipos = dict((c, t) for c, _r, t in GRUPOS_DA_TELA).get(grupo)
    if tipos is None:
        return tela
    if grupo == 'sem_nf':
        return models.Q(tipo_erro__in=TIPOS_DA_TELA) & q_sem_nf() & fora
    if grupo == 'serial':
        return (models.Q(tipo_erro__in=TIPOS_DA_TELA) & (models.Q(tipo_erro__in=tipos) | q_imei_errado()) & ~q_sem_nf()
                & fora)
    return models.Q(tipo_erro__in=tipos) & ~q_sem_nf() & ~q_possivel_erro_serial() & fora


def q_valor_desprezivel():
    limite = LIMITE_VALOR_DESPREZIVEL
    return models.Q(tipo_erro__iexact='VALOR', diferenca_valor__gt=-limite, diferenca_valor__lt=limite)


def inicio_da_ultima_leitura():
    """Quando começou a última leitura do SAP que deu certo (ou None).

    É a régua do "resolvido mas ainda pendente": quem marcou antes desse instante
    já passou por uma leitura — se a linha continua ativa, o problema não saiu do
    SAP. Conta do início (quando − duração): marcação feita durante a leitura não
    foi vista por ela.
    """
    from datetime import timedelta
    leitura = SincronizacaoAuditoria.objects.filter(erro='').only('quando', 'segundos').first()
    if leitura is None:
        return None
    return leitura.quando - timedelta(seconds=leitura.segundos or 0)


def filtro_resolvidas_pendentes(corte):
    """Marcadas como resolvidas, lidas de novo pelo SAP depois disso, e ainda lá."""
    if corte is None:
        return models.Q(pk__in=[])
    return models.Q(resolvida=True, ativa=True, resolvida_em__lt=corte)


def filtro_aguardando_leitura(corte):
    """Marcadas como resolvidas depois da última leitura: a próxima é que vai dizer."""
    base = models.Q(resolvida=True, ativa=True)
    if corte is None:
        return base
    return base & (models.Q(resolvida_em__gte=corte) | models.Q(resolvida_em__isnull=True))


class SincronizacaoAuditoria(models.Model):
    """Uma leitura do MySQL do SAP — para a tela dizer de quando são os dados."""

    quando = models.DateTimeField(auto_now_add=True, verbose_name='Quando')
    por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sincronizacoes_sap', verbose_name='Quem mandou atualizar')
    novas = models.IntegerField(default=0, verbose_name='Linhas novas')
    atualizadas = models.IntegerField(default=0, verbose_name='Linhas que mudaram')
    sumiram = models.IntegerField(default=0, verbose_name='Linhas que saíram')
    total = models.IntegerField(default=0, verbose_name='Linhas na auditoria')
    segundos = models.FloatField(default=0, verbose_name='Tempo (s)')
    erro = models.TextField(blank=True, verbose_name='Erro')

    class Meta:
        verbose_name = 'Sincronização da auditoria SAP'
        verbose_name_plural = 'Sincronizações da auditoria SAP'
        ordering = ['-quando']

    def __str__(self):
        return f'{self.quando:%d/%m/%Y %H:%M} — {self.total} linhas'

    @property
    def deu_certo(self):
        return not self.erro


class AgendaLeituraSap(models.Model):
    """A leitura automática do SAP (uma linha só).

    Produção não tem cron: a primeira visita ao portal depois do intervalo dispara
    a leitura numa thread (``auditoria_sap/agendador.py``). ``ultima_automatica``
    é o carimbo que os workers disputam num UPDATE condicional — só um ganha.
    """

    ativo = models.BooleanField(default=True, verbose_name='Ler o SAP automaticamente')
    intervalo_horas = models.PositiveSmallIntegerField(default=3, verbose_name='A cada quantas horas')
    ultima_automatica = models.DateTimeField(null=True, blank=True, verbose_name='Última leitura automática')
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        verbose_name = 'Agenda da leitura do SAP'
        verbose_name_plural = 'Agenda da leitura do SAP'

    def __str__(self):
        return f'Leitura do SAP a cada {self.intervalo_horas} h'

    @classmethod
    def get(cls):
        agenda, _ = cls.objects.get_or_create(pk=1)
        return agenda


# ---------------------------------------------------------------------------
# Visão Renova (09/11/2026): toda venda com Renova no SAP (ordem ZVNB) precisa de
# um chamado de Renova (Allied/Vini) no portal. O casamento é pelo CPF do cliente
# (auditoria_sap/renova.py) e a loja sem chamado é cobrada no grupo de gestão às 15h.
# ---------------------------------------------------------------------------
class VendaRenova(models.Model):
    """Uma ordem ZVNB do SAP (zs103_final), espelhada a cada leitura do SAP."""

    COMO_VENDA = 'venda'
    COMO_CPF = 'cpf'
    COMO_FICHA = 'ficha'
    COMO_MANUAL = 'manual'
    COMO = (
        (COMO_VENDA, 'Venda do Vivo Go do cliente citada no chamado'),
        (COMO_CPF, 'CPF do cliente escrito no chamado'),
        (COMO_FICHA, 'Ficha do Renova (app) ligada ao chamado'),
        (COMO_MANUAL, 'Ligado à mão'),
    )

    ordem = models.CharField(max_length=30, unique=True, verbose_name='Ordem ZVNB (doc. de vendas)')
    num_fat = models.CharField(max_length=40, blank=True, db_index=True, verbose_name='Nota fiscal')
    data_fatura = models.DateField(null=True, blank=True, db_index=True, verbose_name='Data da fatura')
    cpf = models.CharField(max_length=14, blank=True, db_index=True, verbose_name='CPF/CNPJ do cliente (só dígitos)')
    cliente_nome = models.CharField(max_length=180, blank=True, verbose_name='Cliente')
    escritorio = models.CharField(max_length=10, blank=True, verbose_name='Escritório de vendas (SAP)')
    loja = models.CharField(max_length=120, blank=True, db_index=True, verbose_name='Loja')
    setor = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+', verbose_name='Loja no portal')
    material = models.CharField(max_length=255, blank=True, verbose_name='Aparelho vendido')
    imei = models.CharField(max_length=40, blank=True, verbose_name='IMEI do aparelho vendido')
    valor_faturado = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                         verbose_name='Valor faturado')
    desconto = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True,
                                   verbose_name='Desconto (Renova)')
    vendas_vivogo = models.JSONField(default=list, blank=True, verbose_name='Vendas do Vivo Go do cliente')

    chamado = models.ForeignKey('tickets.Ticket', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='vendas_renova_sap', verbose_name='Chamado de Renova')
    chamado_como = models.CharField(max_length=10, choices=COMO, blank=True, default='', db_default='',
                                    verbose_name='Como o chamado foi achado')
    chamado_achado_em = models.DateTimeField(null=True, blank=True, verbose_name='Chamado achado em')

    dispensada = models.BooleanField(default=False, db_default=False, db_index=True,
                                     verbose_name='Não precisa de chamado')
    dispensada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+')
    dispensada_em = models.DateTimeField(null=True, blank=True)
    observacao = models.TextField(blank=True, default='', db_default='', verbose_name='Observação')

    cobrancas = models.PositiveSmallIntegerField(default=0, db_default=0, verbose_name='Vezes cobrada no grupo')
    ultima_cobranca_em = models.DateTimeField(null=True, blank=True, verbose_name='Última cobrança')

    ativa = models.BooleanField(default=True, db_default=True, verbose_name='Ainda está no SAP')
    visto_em = models.DateTimeField(default=timezone.now, verbose_name='Visto no SAP em')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Venda com Renova (SAP)'
        verbose_name_plural = 'Vendas com Renova (SAP)'
        ordering = ['-data_fatura', '-ordem']

    def __str__(self):
        return f'ZVNB {self.ordem} ({self.loja or "sem loja"})'

    @property
    def pendente(self):
        return self.chamado_id is None and not self.dispensada

    @property
    def cpf_mascarado(self):
        d = self.cpf or ''
        if len(d) == 11:
            return f'***.{d[3:6]}.{d[6:9]}-**'
        return d


class ConfiguracaoRenovaSap(models.Model):
    """A cobrança da Visão Renova (uma linha só). Nasce desligada."""

    cobranca_ativa = models.BooleanField(default=False, db_default=False,
                                         verbose_name='Cobrar no grupo da loja todo dia às 15h')
    janela_dias = models.PositiveSmallIntegerField(default=7, db_default=7,
                                                   verbose_name='Cobrar vendas dos últimos N dias')
    atualizado_em = models.DateTimeField(auto_now=True)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+')

    class Meta:
        verbose_name = 'Configuração da Visão Renova'
        verbose_name_plural = 'Configuração da Visão Renova'

    @classmethod
    def get(cls):
        cfg, _ = cls.objects.get_or_create(pk=1)
        return cfg


class CobrancaRenova(models.Model):
    """Uma mensagem para o grupo de gestão de uma loja — gravada antes de sair."""

    AUTOMATICA = 'auto'
    MANUAL = 'manual'
    ORIGENS = ((AUTOMATICA, 'Automática (15h)'), (MANUAL, 'Pela tela'))

    setor = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='+')
    grupo = models.CharField(max_length=80)
    texto = models.TextField()
    vendas = models.ManyToManyField(VendaRenova, related_name='cobrancas_feitas', blank=True)
    origem = models.CharField(max_length=10, choices=ORIGENS, default=AUTOMATICA)
    disparado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                      blank=True, related_name='+')
    enviado = models.BooleanField(null=True, verbose_name='Saiu? (vazio = mandando)')
    detalhe = models.CharField(max_length=255, blank=True, default='')
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Cobrança de Renova no WhatsApp'
        verbose_name_plural = 'Cobranças de Renova no WhatsApp'
        ordering = ['-criado_em']


# ── Automação SAP (o app da loja) ──────────────────────────────────────────────
# O SUPERADMIN publica aqui cada versão nova do AutomacaoSAP. Desde 01/12/2026 é o
# instalador (.exe) que a loja instala e abre como qualquer programa; as versões
# antigas (.zip da pasta inteira) continuam guardadas e são o que o app antigo e a
# Ponte recebem (eles só sabem extrair zip). O app, ao abrir, pergunta ao portal
# qual é a versão atual e se atualiza sozinho.

def _caminho_automacao(instancia, nome):
    extensao = '.exe' if str(nome or '').lower().endswith('.exe') else '.zip'
    return f'automacao_sap/AutomacaoSAP_v{instancia.versao}{extensao}'


def versao_em_tupla(texto):
    """'1.2.10' → (1, 2, 10). Texto que não é versão vira () e perde de qualquer outra."""
    try:
        partes = tuple(int(p) for p in str(texto or '').strip().lstrip('vV').split('.'))
    except ValueError:
        return ()
    return partes if 1 <= len(partes) <= 4 else ()


class VersaoAutomacaoSAP(models.Model):
    versao = models.CharField('Versão', max_length=20, unique=True)
    arquivo = models.FileField(upload_to=_caminho_automacao, max_length=200)
    sha256 = models.CharField(max_length=64)
    tamanho = models.BigIntegerField(default=0)
    notas = models.TextField('O que mudou', blank=True)
    publicada = models.BooleanField(default=True, db_default=True,
                                    help_text='Só versão publicada é oferecida às lojas. Despublicar volta todo mundo para a anterior.')
    enviada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    enviada_em = models.DateTimeField(auto_now_add=True)
    downloads = models.PositiveIntegerField(default=0, db_default=0)
    atualizacoes = models.PositiveIntegerField(default=0, db_default=0,
                                               help_text='Quantas vezes o app de uma loja baixou esta versão sozinho.')

    class Meta:
        verbose_name = 'Versão da Automação SAP'
        verbose_name_plural = 'Versões da Automação SAP'
        ordering = ['-enviada_em']

    def __str__(self):
        return f'Automação SAP {self.versao}'

    @property
    def tupla(self):
        return versao_em_tupla(self.versao)

    @property
    def formato(self):
        """'exe' (instalador, desde 01/12/2026) ou 'zip' (a pasta inteira, das versões antigas)."""
        return 'exe' if str(self.arquivo.name or '').lower().endswith('.exe') else 'zip'

    @property
    def nome_para_baixar(self):
        if self.formato == 'exe':
            return f'AutomacaoSAP_Instalador_v{self.versao}.exe'
        return f'AutomacaoSAP_v{self.versao}.zip'

    @classmethod
    def atual(cls, formatos=None):
        """A maior versão publicada (por número, não pela data de envio).

        ``formatos`` limita a quem sabe abrir: o app antigo e a Ponte só extraem zip.
        """
        publicadas = [v for v in cls.objects.filter(publicada=True) if v.tupla
                      and (formatos is None or v.formato in formatos)]
        return max(publicadas, key=lambda v: v.tupla, default=None)


def _caminho_ponte(instancia, nome):
    return f'automacao_sap/ponte/PonteAutomacaoSAP_v{instancia.versao}.exe'


class InstaladorPonteSAP(models.Model):
    """O instalador da Ponte (o programinha que mostra o app dentro do portal). Vale o mais novo enviado."""
    versao = models.CharField('Versão', max_length=20)
    arquivo = models.FileField(upload_to=_caminho_ponte, max_length=200)
    sha256 = models.CharField(max_length=64)
    tamanho = models.BigIntegerField(default=0)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    enviado_em = models.DateTimeField(auto_now_add=True)
    downloads = models.PositiveIntegerField(default=0, db_default=0)

    class Meta:
        verbose_name = 'Instalador da Ponte da Automação SAP'
        verbose_name_plural = 'Instaladores da Ponte da Automação SAP'
        ordering = ['-enviado_em']

    def __str__(self):
        return f'Ponte {self.versao}'

    @classmethod
    def atual(cls):
        return cls.objects.order_by('-enviado_em').first()


class ChaveAutomacaoSAP(models.Model):
    """A chave que o app manda ao perguntar pela versão (uma linha só).

    Não é segredo forte — vai dentro do app —, mas impede que qualquer um na
    internet ache e baixe a ferramenta que grava no SAP.
    """

    chave = models.CharField(max_length=64)
    trocada_em = models.DateTimeField(auto_now=True)
    trocada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')

    class Meta:
        verbose_name = 'Chave da Automação SAP'
        verbose_name_plural = 'Chave da Automação SAP'

    @staticmethod
    def nova_chave():
        import secrets
        return secrets.token_urlsafe(24)

    @classmethod
    def get(cls):
        obj = cls.objects.filter(pk=1).first()
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1, defaults={'chave': cls.nova_chave()})
        return obj


class AvisoCargaEstoque(models.Model):
    """O aviso de "estoque atualizado" de uma carga do SAP no grupo do WhatsApp.

    Uma linha por carga (o carimbo ``AAAAMMDD_HHMMSS`` da MB52), gravada antes de
    mandar: o ``unique`` é a disputa entre os workers e os outros servidores —
    quem não consegue gravar não manda. Aviso removido: o portal não manda mais
    essa mensagem; o modelo fica só por causa do banco compartilhado.
    """

    carga = models.CharField(max_length=20, unique=True, verbose_name='Carga (AAAAMMDD_HHMMSS)')
    quando_carga = models.DateTimeField(null=True, blank=True)
    grupo = models.CharField(max_length=80, blank=True, default='')
    texto = models.TextField(blank=True, default='')
    enviado = models.BooleanField(null=True, verbose_name='Saiu? (vazio = mandando ou não mandado)')
    detalhe = models.CharField(max_length=255, blank=True, default='')
    tentativas = models.PositiveSmallIntegerField(default=0)
    tentado_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Aviso de carga do estoque'
        verbose_name_plural = 'Avisos de carga do estoque'
        ordering = ['-criado_em']

    def __str__(self):
        return f'Carga {self.carga} ({"enviado" if self.enviado else "não enviado"})'


class DescontoRenovaHistorico(models.Model):
    """Cada desconto (voucher) Vivo Renova que já apareceu na tabela do SAP, guardado para consulta antiga.

    Pedido (05/12/2026): "deve ser possível guardar o valor do desconto renova num banco pra casos de
    consulta antiga". A ``descontos_fabricante`` do SAP é trocada a cada campanha; aqui fica tudo o
    que já passou por ela — uma linha por aparelho, valor e vigência (mudou o valor, é outra linha).
    Gravado a cada leitura do estoque (``estoque.guardar_historico_renova``).
    """

    fabricante = models.CharField(max_length=80, blank=True, default='', verbose_name='Fabricante')
    modelo = models.CharField(max_length=200, verbose_name='Modelo')
    nome_comercial = models.CharField(max_length=200, blank=True, default='', verbose_name='Nome comercial')
    chave = models.CharField(max_length=200, db_index=True, verbose_name='Chave do nome',
                             help_text='Nome sem acento, espaço nem pontuação: é como casa com o produto do estoque.')
    desconto = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Desconto (voucher)')
    inicio = models.DateField(verbose_name='Início')
    fim = models.DateField(db_index=True, verbose_name='Fim')
    primeiro_visto = models.DateTimeField(auto_now_add=True, verbose_name='Guardado em')
    ultimo_visto = models.DateTimeField(null=True, blank=True, verbose_name='Visto no SAP pela última vez')

    class Meta:
        verbose_name = 'Desconto Renova (histórico)'
        verbose_name_plural = 'Descontos Renova (histórico)'
        ordering = ['-fim', '-inicio', 'modelo']
        constraints = [
            models.UniqueConstraint(fields=['modelo', 'nome_comercial', 'inicio', 'fim', 'desconto'],
                                    name='desconto_renova_historico_unico'),
        ]

    def __str__(self):
        return f'{self.modelo}: R$ {self.desconto} ({self.inicio:%d/%m/%Y} a {self.fim:%d/%m/%Y})'
