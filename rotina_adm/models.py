"""Rotina ADM (30/10/2026): a central do ADM de loja.

Nasce só para o SUPERADMIN. Ele libera, em /rotina-adm/acessos/, grupos de
comunicação ou pessoas como **Visualizador** (vê a loja dele — setor principal —
e marca o checklist do dia) ou **Gestor** (vê qualquer loja e monta/copia o
checklist de cada uma).
"""
from django.conf import settings
from django.db import models


class AcessoRotinaAdm(models.Model):
    VISUALIZADOR = 'VISUALIZADOR'
    GESTOR = 'GESTOR'
    PAPEIS = [(VISUALIZADOR, 'Visualizador'), (GESTOR, 'Gestor')]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                                related_name='acesso_rotina_adm', verbose_name='Pessoa')
    grupo = models.OneToOneField('communications.CommunicationGroup', on_delete=models.CASCADE, null=True, blank=True,
                                 related_name='acesso_rotina_adm', verbose_name='Grupo')
    papel = models.CharField(max_length=12, choices=PAPEIS, default=VISUALIZADOR, verbose_name='Papel')
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Acesso à Rotina ADM'
        verbose_name_plural = 'Acessos à Rotina ADM'
        constraints = [models.CheckConstraint(
            condition=(models.Q(user__isnull=False, grupo__isnull=True) | models.Q(user__isnull=True, grupo__isnull=False)),
            name='rotina_adm_acesso_pessoa_ou_grupo')]

    def __str__(self):
        alvo = self.user or self.grupo
        return f'{alvo} — {self.get_papel_display()}'


class ItemChecklist(models.Model):
    """Um item do check-list diário de uma loja. Removido vira inativo (o histórico fica)."""

    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='itens_checklist_adm',
                             verbose_name='Loja')
    titulo = models.CharField(max_length=200, verbose_name='Item')
    horario = models.TimeField(null=True, blank=True, verbose_name='Até que horas')
    ordem = models.PositiveIntegerField(default=0)
    ativo = models.BooleanField(default=True, db_index=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Item do check-list da loja'
        verbose_name_plural = 'Itens do check-list da loja'
        ordering = ['loja', 'ordem', 'horario', 'id']

    def __str__(self):
        return f'{self.loja} — {self.titulo}'


class MarcacaoChecklist(models.Model):
    """O item foi feito naquele dia (um por item e dia)."""

    item = models.ForeignKey(ItemChecklist, on_delete=models.CASCADE, related_name='marcacoes')
    data = models.DateField(db_index=True)
    feito_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+')
    feito_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Item do check-list feito'
        verbose_name_plural = 'Itens do check-list feitos'
        constraints = [models.UniqueConstraint(fields=['item', 'data'], name='rotina_adm_marcacao_unica')]


class ConfiguracaoRotinaAdm(models.Model):
    """Uma linha só. O SUPERADMIN cola o link do grupo dos ADMs de loja no WhatsApp (09/11/2026)."""

    link_grupo_whatsapp = models.URLField(max_length=300, blank=True, default='', db_default='',
                                          verbose_name='Link do grupo dos ADMs no WhatsApp')
    # Broche de analista destaque (12/11/2026): quem chega nos dois mínimos do mês no
    # ranking (/rotina-adm/ranking/) fica elegível. O SUPERADMIN ajusta na própria tela.
    broche_pct_minimo = models.PositiveSmallIntegerField(
        default=90, db_default=90, verbose_name='Broche: mínimo de itens concluídos (%)')
    broche_no_prazo_minimo = models.PositiveSmallIntegerField(
        default=80, db_default=80, verbose_name='Broche: mínimo de itens feitos no prazo (%)')
    atualizado_em = models.DateTimeField(auto_now=True)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+')

    class Meta:
        verbose_name = 'Configuração da Rotina ADM'
        verbose_name_plural = 'Configuração da Rotina ADM'

    @classmethod
    def get(cls):
        cfg, _ = cls.objects.get_or_create(pk=1)
        return cfg


class ContagemEstoque(models.Model):
    """Uma contagem de estoque LVUT feita pela loja (24/11/2026): substitui os números de exemplo da central.

    Cada categoria contada na semana vale pontos no ranking dos analistas (uma vez por categoria e semana).
    """

    SMARTPHONES = 'SMARTPHONES'
    ELETRONICOS = 'ELETRONICOS'
    SIMCARD = 'SIMCARD'
    PELICULAS = 'PELICULAS'
    CATEGORIAS = [(SMARTPHONES, 'Smartphones'), (ELETRONICOS, 'Eletrônicos e Essenciais'),
                  (SIMCARD, 'SIM Card e Cartão de Recarga'), (PELICULAS, 'Películas')]

    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='contagens_estoque_adm',
                             verbose_name='Loja')
    categoria = models.CharField(max_length=12, choices=CATEGORIAS, verbose_name='Categoria')
    data = models.DateField(db_index=True)
    divergencias = models.PositiveIntegerField(default=0, verbose_name='Divergências encontradas')
    # Protocolo de Recuperação LVUT (27/11/2026): a nota desconta as divergências em aberto na proporção
    # do que foi contado no mês. Nulo nas contagens anteriores ao campo (vale como itens = divergências).
    itens_contados = models.PositiveIntegerField(null=True, blank=True, verbose_name='Itens contados')
    observacao = models.TextField(blank=True, default='', verbose_name='Observação')
    feito_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+')
    feito_em = models.DateTimeField(auto_now_add=True)
    # Missão Guardião (26/11/2026): contagem com divergência fica bloqueada até a loja regularizar
    # todas; o número original (divergencias) não muda — o histórico fica para auditoria.
    regularizada_em = models.DateTimeField(null=True, blank=True, verbose_name='Divergências regularizadas em')
    regularizada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                         blank=True, related_name='+')
    regularizacao = models.TextField(blank=True, default='', db_default='',
                                     verbose_name='O que foi feito para regularizar')

    class Meta:
        verbose_name = 'Contagem de estoque da loja'
        verbose_name_plural = 'Contagens de estoque da loja'
        ordering = ['-data', '-feito_em']
        indexes = [models.Index(fields=['loja', 'categoria', 'data'])]

    def __str__(self):
        return f'{self.loja} — {self.get_categoria_display()} em {self.data:%d/%m/%Y}'


class LancamentoGuardiao(models.Model):
    """O que a Missão Guardião não acha sozinha no portal (26/11/2026), um por loja, mês e missão.

    - CheckLojas Mensal: a loja registra que fez (data e observação);
    - Segurança de Estoque: quem gere lança o resultado da contagem mensal do estoque total. Desde o Ciclo 1
      (dez/2026) são dois índices: chips (``valor_chips``) e o consolidado das demais categorias (``valor``).
    """

    CHECKLOJAS = 'CHECKLOJAS'
    ESTOQUE_TOTAL = 'ESTOQUE_TOTAL'
    MISSOES = [(CHECKLOJAS, 'CheckLojas Mensal'), (ESTOQUE_TOTAL, 'Segurança de Estoque')]

    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='lancamentos_guardiao',
                             verbose_name='Loja')
    competencia = models.DateField(verbose_name='Mês (dia 1º)')
    missao = models.CharField(max_length=14, choices=MISSOES, verbose_name='Missão')
    data = models.DateField(verbose_name='Feito em')
    valor = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
                                verbose_name='Conformidade (%)')
    valor_chips = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
                                      verbose_name='Conformidade dos chips (%)')
    observacao = models.TextField(blank=True, default='', db_default='', verbose_name='Observação')
    lancado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    lancado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Lançamento da Missão Guardião'
        verbose_name_plural = 'Lançamentos da Missão Guardião'
        constraints = [models.UniqueConstraint(fields=['loja', 'competencia', 'missao'],
                                               name='rotina_adm_lancamento_guardiao_unico')]

    def __str__(self):
        return f'{self.loja} — {self.get_missao_display()} {self.competencia:%m/%Y}'


class MissaoAgenda(models.Model):
    """Missão que o Guardião inclui na Agenda de Missões (demanda do gerente ou da liderança).

    Fica no quadro (Atribuída → Em Ação → Cumprida) e nos números da visão geral. Desde o Ciclo 1 (dez/2026)
    a demanda que OUTRA pessoa atribuiu ao Guardião entra na nota da Gestão da Agenda (cumprida até o prazo);
    a que ele mesmo inclui só organiza o dia.
    """

    ATRIBUIDA = 'ATRIBUIDA'
    EM_ACAO = 'EM_ACAO'
    CUMPRIDA = 'CUMPRIDA'
    STATUS = [(ATRIBUIDA, 'Missão Atribuída'), (EM_ACAO, 'Missão em Ação'), (CUMPRIDA, 'Missão Cumprida')]
    GERENTE = 'GERENTE'
    LIDERANCA = 'LIDERANCA'
    ORIGENS = [(GERENTE, 'Demanda do Gerente'), (LIDERANCA, 'Demanda da liderança')]

    pessoa = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                               related_name='missoes_guardiao', verbose_name='Guardião')
    titulo = models.CharField(max_length=200, verbose_name='Missão')
    origem = models.CharField(max_length=10, choices=ORIGENS, default=GERENTE, verbose_name='Quem pediu')
    prazo = models.DateField(verbose_name='Prazo')
    status = models.CharField(max_length=10, choices=STATUS, default=ATRIBUIDA, db_index=True)
    cumprida_em = models.DateTimeField(null=True, blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Missão da agenda do Guardião'
        verbose_name_plural = 'Missões da agenda do Guardião'
        ordering = ['prazo', 'id']
        indexes = [models.Index(fields=['pessoa', 'prazo'])]

    def __str__(self):
        return f'{self.pessoa} — {self.titulo}'


def upload_evidencia(instancia, nome_do_arquivo):
    """rotina_adm/guardiao/2026/12/<loja>-<ambiente>-<aleatório>.jpg"""
    from uuid import uuid4
    return (f'rotina_adm/guardiao/{instancia.competencia:%Y/%m}/'
            f'{instancia.loja_id}-{instancia.ambiente.lower()}-{uuid4().hex[:10]}.jpg')


class EvidenciaGuardiao(models.Model):
    """Foto da missão 10, Organização de Loja (Ciclo 1, dez/2026): a loja e o estoque organizados.

    A loja envia dentro do mês; Operações (quem gere a Rotina ADM) aprova ou reprova. O percentual de aprovação
    das fotos do estoque é o desempate do ranking.
    """

    LOJA = 'LOJA'
    ESTOQUE = 'ESTOQUE'
    AMBIENTES = [(LOJA, 'Loja'), (ESTOQUE, 'Estoque')]
    PENDENTE = 'PENDENTE'
    APROVADA = 'APROVADA'
    REPROVADA = 'REPROVADA'
    STATUS = [(PENDENTE, 'Aguardando aprovação'), (APROVADA, 'Aprovada'), (REPROVADA, 'Reprovada')]

    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='evidencias_guardiao',
                             verbose_name='Loja')
    competencia = models.DateField(verbose_name='Mês (dia 1º)')
    ambiente = models.CharField(max_length=8, choices=AMBIENTES, verbose_name='Ambiente')
    foto = models.FileField(upload_to=upload_evidencia, verbose_name='Foto')
    status = models.CharField(max_length=10, choices=STATUS, default=PENDENTE, verbose_name='Situação')
    motivo = models.CharField(max_length=500, blank=True, default='', verbose_name='Motivo da reprovação')
    enviada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    enviada_em = models.DateTimeField(auto_now_add=True)
    avaliada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    avaliada_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Foto da Organização de Loja'
        verbose_name_plural = 'Fotos da Organização de Loja'
        ordering = ['ambiente', 'enviada_em', 'id']
        indexes = [models.Index(fields=['competencia', 'loja'])]

    def __str__(self):
        return f'{self.loja} — {self.get_ambiente_display()} {self.competencia:%m/%Y}'

    @property
    def url(self):
        try:
            return self.foto.url if self.foto else ''
        except Exception:  # noqa: BLE001 — armazenamento fora do ar não derruba a tela
            return ''


class FechamentoGuardiao(models.Model):
    """Fechamento do mês da Missão Guardião: o DP valida a assiduidade e Operações homologa a pontuação.

    Na homologação o ranking fica guardado em ``linhas``: o que mudar depois no ponto, no SAP ou nas contagens
    não mexe no mês homologado.
    """

    competencia = models.DateField(unique=True, verbose_name='Mês (dia 1º)')
    dp_validado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='+')
    dp_validado_em = models.DateTimeField(null=True, blank=True, verbose_name='Assiduidade validada em')
    homologado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    homologado_em = models.DateTimeField(null=True, blank=True, verbose_name='Homologado em')
    linhas = models.JSONField(default=list, blank=True, verbose_name='Ranking homologado')

    class Meta:
        verbose_name = 'Fechamento da Missão Guardião'
        verbose_name_plural = 'Fechamentos da Missão Guardião'
        ordering = ['-competencia']

    def __str__(self):
        return f'Missão Guardião {self.competencia:%m/%Y}'


class ContagemLVUT(models.Model):
    """Contagem LVUT por bipagem (30/11/2026): a lista do que contar sai do SAP e cada bip fica salvo.

    Ao começar, os itens do depósito LVUT da loja (estoque_mb52 + estoque_iq09 da última carga) da
    categoria viram ``esperado`` — a lista fica congelada, o SAP muda 7–8 vezes por dia. Cada bip é uma
    ``LeituraLVUT`` gravada na hora (é o rascunho: recarregar ou cair a conexão não perde nada). Depois de
    começada, a contagem não para nem se abandona: só sai dela finalizando, e quem começou fica preso no
    popup do portal (checker ``rotina_adm_contagem_lvut_aberta``) até finalizar. Finalizar vira uma
    ``ContagemEstoque`` (a da Missão Guardião) e cada item que faltou ou sobrou vira ``DivergenciaLVUT``,
    tratada no Centro de Recuperação LVUT.

    ``esperado``: [{"t": "s" (serial) | "q" (sem serial, conta pelo material), "c": código, "m": material,
    "n": nome, "q": unidades (só "q")}]. ``outros``: {código: categoria} do LVUT da loja nas outras
    categorias (para avisar "este item é de outra categoria" em vez de dar sobra).
    """

    ABERTA = 'ABERTA'
    FINALIZADA = 'FINALIZADA'
    STATUS = [(ABERTA, 'Em andamento'), (FINALIZADA, 'Finalizada')]

    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='contagens_lvut',
                             verbose_name='Loja')
    categoria = models.CharField(max_length=12, choices=ContagemEstoque.CATEGORIAS, verbose_name='Categoria')
    centro = models.CharField(max_length=8, verbose_name='Centro SAP')
    carga_mb52 = models.CharField(max_length=40, blank=True, default='')
    carga_iq09 = models.CharField(max_length=40, blank=True, default='')
    carga_em = models.DateTimeField(null=True, blank=True, verbose_name='Carga do SAP de')
    esperado = models.JSONField(default=list)
    outros = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=STATUS, default=ABERTA, db_index=True)
    iniciada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                     related_name='contagens_lvut_iniciadas')
    iniciada_em = models.DateTimeField(auto_now_add=True)
    finalizada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+')
    finalizada_em = models.DateTimeField(null=True, blank=True)
    resultado = models.OneToOneField(ContagemEstoque, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='bipagem')

    class Meta:
        verbose_name = 'Contagem LVUT por bipagem'
        verbose_name_plural = 'Contagens LVUT por bipagem'
        ordering = ['-iniciada_em']
        constraints = [models.UniqueConstraint(fields=['loja', 'categoria'], condition=models.Q(status='ABERTA'),
                                               name='rotina_adm_lvut_uma_aberta_por_categoria')]

    def __str__(self):
        return f'{self.loja} — {self.get_categoria_display()} ({self.get_status_display()})'

    @property
    def total_esperado(self):
        return sum(e.get('q', 1) if e.get('t') == 'q' else 1 for e in self.esperado or [])


class LeituraLVUT(models.Model):
    """Um bip da contagem (o rascunho). ``chave`` é única na contagem: o mesmo serial não conta duas vezes.

    CONTADO: "S:<serial>" ou "Q:<material>#<n>" (n-ésima unidade sem serial). SOBRA: "X:<código>" ou
    "X:<material>#<n>" (unidade a mais de um material sem serial).
    """

    CONTADO = 'CONTADO'
    SOBRA = 'SOBRA'
    RESULTADOS = [(CONTADO, 'Contado'), (SOBRA, 'Fora da lista')]

    contagem = models.ForeignKey(ContagemLVUT, on_delete=models.CASCADE, related_name='leituras')
    chave = models.CharField(max_length=90)
    codigo = models.CharField(max_length=64)
    material = models.CharField(max_length=40, blank=True, default='')
    nome = models.CharField(max_length=200, blank=True, default='')
    resultado = models.CharField(max_length=8, choices=RESULTADOS)
    lido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    lido_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Bip da contagem LVUT'
        verbose_name_plural = 'Bips da contagem LVUT'
        ordering = ['-lido_em', '-id']
        constraints = [models.UniqueConstraint(fields=['contagem', 'chave'], name='rotina_adm_lvut_leitura_unica')]


class DivergenciaLVUT(models.Model):
    """Um item que faltou (estava no SAP e não foi bipado) ou sobrou (bipado e fora da lista) numa contagem.

    Tratado no Centro de Recuperação LVUT. Quando todas as divergências de uma contagem estão resolvidas,
    a ``ContagemEstoque`` fica regularizada (é o que a Missão Guardião olha).
    """

    FALTA = 'FALTA'
    SOBRA = 'SOBRA'
    TIPOS = [(FALTA, 'Faltando'), (SOBRA, 'Sobrando')]
    LOCALIZADO = 'LOCALIZADO'
    AJUSTE_SAP = 'AJUSTE_SAP'
    TRANSFERENCIA = 'TRANSFERENCIA'
    VENDIDO = 'VENDIDO'
    ENGANO = 'ENGANO'
    OUTRO = 'OUTRO'
    RESOLUCOES = [(LOCALIZADO, 'Produto localizado na loja'), (AJUSTE_SAP, 'Ajustado no SAP'),
                  (TRANSFERENCIA, 'Transferência / nota de remessa'), (VENDIDO, 'Vendido ou baixado'),
                  (ENGANO, 'Bip errado / código da caixa'), (OUTRO, 'Outro')]

    contagem = models.ForeignKey(ContagemEstoque, on_delete=models.CASCADE, related_name='itens_divergentes')
    tipo = models.CharField(max_length=5, choices=TIPOS)
    codigo = models.CharField(max_length=64, verbose_name='Serial / IMEI / material')
    material = models.CharField(max_length=40, blank=True, default='')
    nome = models.CharField(max_length=200, blank=True, default='')
    com_serial = models.BooleanField(default=True)
    resolvida_em = models.DateTimeField(null=True, blank=True)
    resolvida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                      blank=True, related_name='+')
    resolucao = models.CharField(max_length=14, choices=RESOLUCOES, blank=True, default='')
    observacao = models.TextField(blank=True, default='')

    class Meta:
        verbose_name = 'Divergência da contagem LVUT'
        verbose_name_plural = 'Divergências da contagem LVUT'
        ordering = ['contagem', 'tipo', 'nome', 'codigo']
        indexes = [models.Index(fields=['contagem', 'resolvida_em'])]

    def __str__(self):
        return f'{self.get_tipo_display()} — {self.nome or self.material} {self.codigo}'


class ItemConsultor(models.Model):
    """Mercadoria entregue a um consultor da loja (Rotina ADM › Gestão de Mercadorias; nasceu "Chips e Películas" em
    09/12/2026 e, desde 18/12/2026, aceita também smartphone, eletrônico, acessório e outro produto).

    Cada chip (ICCID) ou item com serial (IMEI, serial) é uma linha. Item sem serial é um lote por quantidade
    (``codigo`` vazio, ``descricao`` e ``quantidade``). A situação anda assim:

    - ``COM_CONSULTOR``: entregue (ou transferida) e ainda sem venda;
    - ``VENDIDO``: o serial apareceu numa venda conciliada (Vivo GO × SAP) do próprio consultor;
    - ``DEVOLVIDO``: voltou para a loja (``consultor`` guarda quem devolveu);
    - ``DIVERGENTE``: a conferência achou algo errado (``motivo`` e ``detalhe``) — vendido por outro
      vendedor, faturado no SAP sem venda no Vivo GO (ou o contrário) ou fora do estoque do SAP sem venda.

    ``chave`` é o serial comparável com o SAP e o Vivo GO (regras em ``rotina_adm/chips.py``): o ICCID
    perde o "89" do começo (a IQ09 guarda assim) e o serial perde os zeros à esquerda.
    """

    CHIP = 'CHIP'
    PELICULA = 'PELICULA'
    # 18/12/2026: além de chip e película, o ADM entrega aparelho, eletrônico, acessório e outros produtos
    # (com serial, bipado e conferido com o SAP como os outros, ou sem serial, por quantidade).
    APARELHO = 'APARELHO'
    ELETRONICO = 'ELETRO'
    ACESSORIO = 'ACESSOR'
    OUTRO = 'OUTRO'
    TIPOS = [(CHIP, 'Chip'), (PELICULA, 'Película'), (APARELHO, 'Smartphone'), (ELETRONICO, 'Eletrônico'),
             (ACESSORIO, 'Acessório'), (OUTRO, 'Outro produto')]
    COM_CONSULTOR = 'COM_CONSULTOR'
    VENDIDO = 'VENDIDO'
    DEVOLVIDO = 'DEVOLVIDO'
    DIVERGENTE = 'DIVERGENTE'
    SITUACOES = [(COM_CONSULTOR, 'Com o consultor'), (VENDIDO, 'Vendido'), (DEVOLVIDO, 'Devolvido'),
                 (DIVERGENTE, 'Divergente')]
    VENDIDO_POR_OUTRO = 'VENDIDO_POR_OUTRO'
    SAP_SEM_VIVOGO = 'SAP_SEM_VIVOGO'
    VIVOGO_SEM_SAP = 'VIVOGO_SEM_SAP'
    FORA_DO_ESTOQUE = 'FORA_DO_ESTOQUE'
    MOTIVOS = [(VENDIDO_POR_OUTRO, 'Vendido por outro vendedor'),
               (SAP_SEM_VIVOGO, 'No SAP sem venda no Vivo GO'),
               (VIVOGO_SEM_SAP, 'No Vivo GO sem lançamento no SAP'),
               (FORA_DO_ESTOQUE, 'Saiu do estoque do SAP sem venda')]

    loja = models.ForeignKey('users.Sector', on_delete=models.CASCADE, related_name='itens_consultor',
                             verbose_name='Loja')
    tipo = models.CharField(max_length=8, choices=TIPOS, verbose_name='Tipo')
    codigo = models.CharField(max_length=40, blank=True, default='', verbose_name='ICCID / serial')
    chave = models.CharField(max_length=40, blank=True, default='', db_index=True,
                             verbose_name='Serial comparável com o SAP')
    descricao = models.CharField(max_length=200, blank=True, default='', verbose_name='Produto')
    material = models.CharField(max_length=40, blank=True, default='', verbose_name='Material SAP')
    quantidade = models.PositiveIntegerField(default=1, verbose_name='Quantidade')
    consultor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='itens_recebidos_loja', verbose_name='Consultor')
    situacao = models.CharField(max_length=14, choices=SITUACOES, default=COM_CONSULTOR, db_index=True,
                                verbose_name='Situação')
    motivo = models.CharField(max_length=18, choices=MOTIVOS, blank=True, default='',
                              verbose_name='Divergência')
    detalhe = models.TextField(blank=True, default='', verbose_name='O que a conferência achou')
    entregue_em = models.DateTimeField(verbose_name='Entregue em')
    entregue_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name='Entregue por')
    observacao = models.TextField(blank=True, default='', verbose_name='Observação')
    # A venda em que o serial apareceu (vw_conferencia_vendas_produtos ou o espelho da Visão SAP).
    venda_id = models.CharField(max_length=60, blank=True, default='', verbose_name='Venda no Vivo GO')
    venda_data = models.DateField(null=True, blank=True, verbose_name='Data da venda')
    venda_vendedor = models.CharField(max_length=180, blank=True, default='', verbose_name='Vendedor da venda')
    venda_nf = models.CharField(max_length=40, blank=True, default='', verbose_name='Nota fiscal')
    conferido_em = models.DateTimeField(null=True, blank=True, verbose_name='Conferido com o SAP em')
    # Divergência tratada pela loja: a conferência não volta a marcar o mesmo motivo.
    tratado_motivo = models.CharField(max_length=18, blank=True, default='')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Chip/película com consultor'
        verbose_name_plural = 'Chips e películas com consultores'
        ordering = ['-entregue_em', '-id']
        indexes = [models.Index(fields=['loja', 'situacao']), models.Index(fields=['consultor', 'situacao'])]
        constraints = [models.UniqueConstraint(fields=['loja', 'chave'], condition=~models.Q(chave=''),
                                               name='rotina_adm_item_consultor_serial_unico')]

    def __str__(self):
        return f'{self.get_tipo_display()} {self.codigo or self.descricao} — {self.consultor}'

    @property
    def por_quantidade(self):
        return not self.codigo


class MovimentoItemConsultor(models.Model):
    """O histórico de cada chip/película: entrega, transferência, devolução, venda, divergência, tratamento."""

    ENTREGA = 'ENTREGA'
    TRANSFERENCIA = 'TRANSFERENCIA'
    DEVOLUCAO = 'DEVOLUCAO'
    VENDA = 'VENDA'
    BAIXA = 'BAIXA'
    DIVERGENCIA = 'DIVERGENCIA'
    NORMALIZADO = 'NORMALIZADO'
    TRATADA = 'TRATADA'
    ACOES = [(ENTREGA, 'Entregue'), (TRANSFERENCIA, 'Transferido'), (DEVOLUCAO, 'Devolvido'),
             (VENDA, 'Venda conciliada'), (BAIXA, 'Baixa como vendido'), (DIVERGENCIA, 'Divergência'),
             (NORMALIZADO, 'Divergência sumiu na conferência'), (TRATADA, 'Divergência tratada')]

    item = models.ForeignKey(ItemConsultor, on_delete=models.CASCADE, related_name='movimentos')
    acao = models.CharField(max_length=14, choices=ACOES)
    de = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                           related_name='+', verbose_name='De')
    para = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name='Para')
    quantidade = models.PositiveIntegerField(default=1)
    observacao = models.TextField(blank=True, default='')
    por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                            related_name='+', verbose_name='Quem fez (vazio = conferência automática)')
    quando = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Movimento de chip/película'
        verbose_name_plural = 'Movimentos de chips e películas'
        ordering = ['-quando', '-id']

    def __str__(self):
        return f'{self.get_acao_display()} — {self.item}'
