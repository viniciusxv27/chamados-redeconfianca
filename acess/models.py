"""Confiança Acess no portal: a esteira dos acessos corporativos de cada colaborador.

Adaptado do "Confiança Acess" (manual da versão 33, 17/10/2026). O que muda
aqui: quem opera é usuário do portal (sem login/senha próprios), as unidades
são os setores do portal (ADABAS do setor) e a matrícula é o mesmo
``login_code`` do cadastro. Quem tem pré-cadastro aprovado já entra na Etapa 1.

A esteira tem quatro etapas, derivadas dos campos da ficha (``etapa_calculada``):

1. Criação do GEFAC  — login ainda não válido e GEFAC ≠ OK;
2. Login inicial     — GEFAC OK e login ainda não válido;
3. Academia V        — login válido e TREINAMENTO vazio/PENDENTE;
4. Liberação e envio — entrega do login PENDENTE (depois da Academia).

Um sistema "OK" é registro operacional: o portal não testa o acesso externo.
"""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

SISTEMAS = ['360', 'GEFAC', 'CITRIX', 'TREINAMENTO', 'NEXT', 'VIVO+', 'SAP', 'SALESFORCE', 'SIMPLIFIQUE',
            'POOL DE COBRANÇA', 'VIVO CRÉDITO', 'VIVO GED', 'SAV - RENOVA']
SISTEMAS_CHAMADO = SISTEMAS + ['AKAMAI', 'ORACLE / TOKEN']
STATUS_SISTEMA = ['', 'OK', 'PENDENTE', 'BLACKLIST']

MOTIVOS_CHAMADO = [
    ('TROCA_SENHA', 'Troca de senha'), ('DESBLOQUEIO', 'Desbloqueio de acesso'), ('FALHA', 'Falha de acesso'),
    ('LIBERACAO', 'Liberação de acesso'), ('LIBERACAO_INICIAL', 'Liberação inicial do login'),
    ('TROCA_EMAIL', 'Troca de e-mail'), ('TOKEN', 'Instalação/configuração de token'),
]
# Só para Solicitação: nasce da transferência de loja lançada no Quadro de HC (não aparece no Suporte).
MOTIVO_TRANSFERENCIA = 'TRANSFERENCIA'
# Pedido feito no Quadro de HC dentro do Acess que não muda a loja (só o cargo): o time trata e responde.
MOTIVO_MOVIMENTACAO = 'MOVIMENTACAO_HC'
MOTIVOS_SOLICITACAO = MOTIVOS_CHAMADO + [(MOTIVO_TRANSFERENCIA, 'Transferência de loja'),
                                         (MOTIVO_MOVIMENTACAO, 'Mudança de cargo (Quadro de HC)')]


class AcessoAcess(models.Model):
    """O que o SUPERADMIN liberou para uma pessoa no Acess (lista de chaves de permissoes.FUNCOES)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='acesso_acess')
    ativo = models.BooleanField(default=True)
    permissoes = models.JSONField(default=list, blank=True)
    trata_chamados = models.BooleanField('Trata chamados (pode ser responsável)', default=False)
    observacao = models.CharField(max_length=200, blank=True)
    concedido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Acesso ao Acess'
        verbose_name_plural = 'Acessos ao Acess'


class Colaborador(models.Model):
    """A ficha de acessos de uma pessoa."""

    ATIVO, DESLIGADO = 'ATIVO', 'DESLIGADO'
    ENTREGA = [('', '—'), ('PENDENTE', 'Pendente'), ('ENVIADO', 'Enviado')]
    ORIGENS = [('PRE_CADASTRO', 'Pré-cadastro aprovado'), ('MANUAL', 'Cadastro manual'), ('PORTAL', 'Usuário do portal'),
               ('LEGADO', 'Importado do Acess anterior')]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='ficha_acess', verbose_name='Usuário do portal')
    nome = models.CharField(max_length=200)
    cpf = models.CharField('CPF', max_length=11, blank=True, db_index=True)
    nascimento = models.DateField(null=True, blank=True)
    email = models.CharField(max_length=254, blank=True)
    telefone = models.CharField(max_length=20, blank=True)
    cargo = models.CharField('Cargo (PERFIL GEFAC)', max_length=100, blank=True)
    local = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                              verbose_name='Local de trabalho')
    loja_vinculo = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name='Loja de vínculo')
    login = models.CharField('Login / matrícula', max_length=40, blank=True)
    # "Login usado" (01/12/2026): registro de que esta pessoa usa o login de outra (a ficha dona do login).
    login_usado = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='usam_meu_login',
                                    verbose_name='Login usado', help_text='A ficha de quem é o login que esta pessoa usa.')
    sistemas = models.JSONField(default=dict, blank=True)

    etapa = models.PositiveSmallIntegerField(default=1, db_index=True)
    pendente_desde = models.DateTimeField(default=timezone.now)
    entrega_login = models.CharField(max_length=8, choices=ENTREGA, blank=True, default='')
    check_pool = models.BooleanField(default=False)
    check_perfil = models.CharField(max_length=20, blank=True, help_text='Perfil regional confirmado (ASSURANT/RENOVA_ALLIED).')
    check_login = models.BooleanField(default=False)
    check_sap = models.BooleanField(default=False)
    check_ged = models.BooleanField('ADABAS vinculado no GED', default=False, db_default=False)
    liberado_em = models.DateTimeField(null=True, blank=True)

    status = models.CharField(max_length=10, default=ATIVO, db_index=True)
    saida_empresa = models.DateField(null=True, blank=True)
    desligamento_em = models.DateField('Execução do desligamento', null=True, blank=True)
    desligamento_motivo = models.CharField(max_length=1000, blank=True)
    desligado_em = models.DateTimeField(null=True, blank=True)

    origem = models.CharField(max_length=12, choices=ORIGENS, default='MANUAL')
    legado_id = models.CharField(max_length=80, blank=True, default='', db_default='', db_index=True,
                                 help_text='ID no Confiança Acess anterior (importação de 21/10/2026).')
    versao = models.PositiveIntegerField(default=1)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['nome']
        verbose_name = 'Ficha do Acess'
        verbose_name_plural = 'Fichas do Acess'

    def __str__(self):
        return self.nome

    # ── leitura ─────────────────────────────────────────────────────────────
    def status_de(self, sistema):
        return (self.sistemas or {}).get(sistema, '')

    @property
    def login_valido(self):
        valor = (self.login or '').strip()
        return bool(valor) and 'PENDENTE' not in valor.upper()

    @property
    def pendencias(self):
        """Sistemas vazios ou PENDENTE (BLACKLIST é sinalizado à parte)."""
        return [s for s in SISTEMAS if self.status_de(s) in ('', 'PENDENTE')]

    @property
    def blacklist(self):
        return [s for s in SISTEMAS if self.status_de(s) == 'BLACKLIST']

    @property
    def situacao(self):
        if self.blacklist:
            return 'BLACKLIST'
        return 'Pendente' if self.pendencias else 'OK'

    @property
    def etapa_calculada(self):
        """0 = fora da esteira (liberado ou desligado)."""
        if self.status != self.ATIVO:
            return 0
        if self.entrega_login == 'PENDENTE':
            return 4
        if self.entrega_login == 'ENVIADO':
            return 0
        if not self.login_valido:
            return 2 if self.status_de('GEFAC') == 'OK' else 1
        if self.status_de('TREINAMENTO') in ('', 'PENDENTE'):
            return 3
        return 0

    @property
    def dias_na_etapa(self):
        return max((timezone.now() - self.pendente_desde).days, 0) if self.pendente_desde else None

    @property
    def unidade_adabas(self):
        """A sede não tem ADABAS: vale o da loja de vínculo; senão o do local."""
        for setor in (self.loja_vinculo, self.local):
            if setor is not None and (setor.adabas or '').strip():
                return setor.adabas.strip()
        return ''

    @property
    def cpf_formatado(self):
        c = self.cpf or ''
        return f'{c[:3]}.{c[3:6]}.{c[6:9]}-{c[9:]}' if len(c) == 11 else c

    def dados_para_copiar(self):
        """O que se cola ao abrir chamado: (rótulo, chave, valor). CPF só com números, data dd/mm/aaaa."""
        loja = self.loja_vinculo or self.local
        com_adabas = next((x for x in (self.loja_vinculo, self.local) if x is not None and (x.adabas or '').strip()), None)
        return [
            ('Nome', 'nome', self.nome or ''),
            ('CPF', 'cpf', self.cpf or ''),
            ('Nascimento', 'nascimento', self.nascimento.strftime('%d/%m/%Y') if self.nascimento else ''),
            ('E-mail', 'email', self.email or ''),
            ('Telefone', 'telefone', self.telefone or ''),
            ('Login', 'login', self.login or ''),
            ('Cargo', 'cargo', self.cargo or ''),
            ('Loja', 'loja', loja.name if loja else ''),
            ('ADABAS', 'adabas', self.unidade_adabas),
            ('CNPJ Vivo', 'cnpj_vivo', getattr(com_adabas, 'cnpj_vivo', '') or ''),
            ('Loja Vivo', 'loja_vivo', getattr(com_adabas, 'nome_loja_vivo', '') or ''),
        ]

    @property
    def texto_para_copiar(self):
        return '\n'.join(f'{rotulo}: {valor}' for rotulo, _chave, valor in self.dados_para_copiar() if valor)

    @property
    def desligamento_situacao(self):
        if self.status == self.DESLIGADO:
            return 'Desligado'
        if self.desligamento_em:
            return 'Ação manual pendente' if self.desligamento_em <= timezone.localdate() else 'Agendado'
        return ''


class Chamado(models.Model):
    ANDAMENTO, CONCLUIDO = 'ANDAMENTO', 'CONCLUIDO'

    colaborador = models.ForeignKey(Colaborador, on_delete=models.PROTECT, related_name='chamados')
    codigo = models.CharField('Nº do chamado', max_length=100)
    motivo = models.CharField(max_length=20, choices=MOTIVOS_CHAMADO)
    sistemas = models.JSONField(default=list, blank=True)
    observacao = models.TextField(max_length=3000, blank=True)
    aberto_em = models.DateTimeField(default=timezone.now)
    sla_original = models.DateTimeField()
    proxima_verificacao = models.DateTimeField()
    status = models.CharField(max_length=10, default=ANDAMENTO, db_index=True)
    responsavel = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    concluido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    concluido_em = models.DateTimeField(null=True, blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    versao = models.PositiveIntegerField(default=1)
    legado_id = models.CharField(max_length=80, blank=True, default='', db_default='', db_index=True,
                                 help_text='ID no Confiança Acess anterior (importação de 21/10/2026).')

    class Meta:
        ordering = ['-aberto_em']

    def __str__(self):
        return f'#{self.codigo} · {self.get_motivo_display()}'

    @property
    def sla_vencido(self):
        return self.status == self.ANDAMENTO and self.sla_original < timezone.now()

    @property
    def verificacao_vencida(self):
        return self.status == self.ANDAMENTO and self.proxima_verificacao < timezone.now()


class EventoChamado(models.Model):
    chamado = models.ForeignKey(Chamado, on_delete=models.CASCADE, related_name='eventos')
    quando = models.DateTimeField(default=timezone.now)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='+')
    tipo = models.CharField(max_length=12)
    detalhe = models.CharField(max_length=500, blank=True)
    legado_id = models.CharField(max_length=80, blank=True, default='', db_default='', db_index=True,
                                 help_text='ID no Confiança Acess anterior (importação de 21/10/2026).')

    class Meta:
        ordering = ['quando', 'id']


class LogAcess(models.Model):
    """Histórico: quem fez o quê, quando, de onde e o antes/depois."""

    CATEGORIAS = [('CADASTRO', 'Cadastros'), ('DADOS', 'Dados'), ('TRANSFERENCIA', 'Transferências'),
                  ('CONCLUSAO', 'Conclusões'), ('CHAMADO', 'Chamados'), ('DESLIGAMENTO', 'Desligamentos'),
                  ('ADMIN', 'Administração')]

    quando = models.DateTimeField(default=timezone.now, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='+')
    usuario_nome = models.CharField(max_length=200, blank=True)
    acao = models.CharField(max_length=40, db_index=True)
    categoria = models.CharField(max_length=14, choices=CATEGORIAS, db_index=True)
    colaborador = models.ForeignKey(Colaborador, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='historico')
    descricao = models.CharField(max_length=400)
    antes = models.JSONField(null=True, blank=True)
    depois = models.JSONField(null=True, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    legado_id = models.CharField(max_length=80, blank=True, default='', db_default='', db_index=True,
                                 help_text='ID no Confiança Acess anterior (importação de 21/10/2026).')

    class Meta:
        ordering = ['-quando', '-id']


class Solicitacao(models.Model):
    """Pedido de chamado de acesso feito pela janela de Suporte do portal; o time do Acess abre o chamado."""

    ABERTA, EM_CHAMADO, RESOLVIDA, RECUSADA = 'ABERTA', 'EM_CHAMADO', 'RESOLVIDA', 'RECUSADA'
    STATUS = [(ABERTA, 'Aguardando o time de Acessos'), (EM_CHAMADO, 'Chamado aberto'),
              (RESOLVIDA, 'Resolvida'), (RECUSADA, 'Recusada')]

    solicitante = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    colaborador = models.ForeignKey(Colaborador, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='solicitacoes', help_text='A ficha de quem pediu, se houver.')
    motivo = models.CharField(max_length=20, choices=MOTIVOS_SOLICITACAO)
    sistemas = models.JSONField(default=list, blank=True)
    descricao = models.TextField(max_length=2000)
    contato = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default=ABERTA, db_index=True)
    chamado = models.ForeignKey(Chamado, on_delete=models.SET_NULL, null=True, blank=True, related_name='solicitacoes')
    # Transferência de loja vinda do Quadro de HC: quem trata chamados é cobrado (popup) a partir do dia.
    movimentacao_hc = models.ForeignKey('quadro_hc.MovimentacaoHC', on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='solicitacoes_acess')
    transferir_de = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    transferir_para = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    executar_em = models.DateField('Dia da transferência', null=True, blank=True, db_index=True)
    # Quem muda (o usuário do portal): o pedido feito pelo Quadro de HC do Acess pode não ter ficha.
    pessoa = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='+', help_text='Quem muda de loja/cargo (pedidos do Quadro de HC).')
    resposta = models.TextField(max_length=1000, blank=True)
    tratado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    tratado_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-criado_em']

    def __str__(self):
        return f'SOL-{self.pk} · {self.get_motivo_display()}'

    @property
    def numero(self):
        return f'SOL-{self.pk}'

    @property
    def e_transferencia(self):
        return self.motivo == MOTIVO_TRANSFERENCIA

    @property
    def e_movimentacao(self):
        return self.motivo == MOTIVO_MOVIMENTACAO

    @property
    def do_quadro(self):
        return self.motivo in (MOTIVO_TRANSFERENCIA, MOTIVO_MOVIMENTACAO)

    @property
    def transferencia_para_fazer(self):
        return bool(self.e_transferencia and self.status == self.ABERTA and self.executar_em
                    and self.executar_em <= timezone.localdate())


class AvisoInativacao(models.Model):
    """Usuário inativado no portal com ficha ativa no Acess: o time decide desligar já ou agendar (PPL)."""

    PENDENTE, IMEDIATO, AGENDADO, DESCARTADO = 'PENDENTE', 'IMEDIATO', 'AGENDADO', 'DESCARTADO'
    STATUS = [(PENDENTE, 'Aguardando decisão'), (IMEDIATO, 'Desligamento imediato'),
              (AGENDADO, 'Desligamento agendado'), (DESCARTADO, 'Descartado')]

    colaborador = models.ForeignKey(Colaborador, on_delete=models.CASCADE, related_name='avisos_inativacao')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+')
    inativado_em = models.DateTimeField(default=timezone.now, db_index=True)
    status = models.CharField(max_length=12, choices=STATUS, default=PENDENTE, db_index=True)
    execucao = models.DateField(null=True, blank=True, help_text='Dia escolhido para o desligamento.')
    observacao = models.CharField(max_length=300, blank=True)
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    decidido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-inativado_em']

    def __str__(self):
        return f'{self.colaborador} inativado em {self.inativado_em:%d/%m/%Y}'


class ModeloMensagem(models.Model):
    """Modelos de WhatsApp. Variáveis: {{nome}} {{login}} {{cpf3}} {{loja}} {{senha}}."""

    chave = models.CharField(max_length=30, unique=True)
    titulo = models.CharField(max_length=100)
    texto = models.TextField(max_length=4000)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['id']


class PedidoDesligamento(models.Model):
    """RH e Financeiro pedem o desligamento pelo portal, em vez de mandar no WhatsApp.

    Quem cuida dos desligamentos no Acess agenda a execução: no meio do mês normalmente fica para o
    início do mês seguinte, para não pesar no PPL.
    """
    DESLIGAMENTO, INATIVACAO = 'DESLIGAMENTO', 'INATIVACAO'
    TIPOS = [(DESLIGAMENTO, 'Desligamento'), (INATIVACAO, 'Inativação de usuário desligado')]
    ABERTO, AGENDADO, RECUSADO = 'ABERTO', 'AGENDADO', 'RECUSADO'
    STATUS = [(ABERTO, 'Aguardando o Acess'), (AGENDADO, 'Agendado'), (RECUSADO, 'Recusado')]

    colaborador = models.ForeignKey(Colaborador, on_delete=models.CASCADE, related_name='pedidos_desligamento')
    tipo = models.CharField(max_length=12, choices=TIPOS, default=DESLIGAMENTO)
    saida_empresa = models.DateField(verbose_name='Saída da empresa')
    execucao_sugerida = models.DateField(verbose_name='Execução sugerida')
    observacao = models.TextField(max_length=1000, blank=True, verbose_name='Observação')
    solicitante = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name='pedidos_desligamento')
    status = models.CharField(max_length=10, choices=STATUS, default=ABERTO, db_index=True)
    resposta = models.CharField(max_length=500, blank=True)
    tratado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    tratado_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = 'Pedido de desligamento'
        verbose_name_plural = 'Pedidos de desligamento'
        ordering = ['-criado_em']


class CampanhaLoginErro(models.Model):
    """Popup do Acess no portal: pergunta a um público (setor/hierarquia) se há login com erro.

    Quem responde "sim" escolhe o sistema (os mesmos da ficha) e conta o problema; cada resposta com erro
    vira um pedido em Solicitações, como os da janela de Suporte. Aparece na home, depois dos popups de
    /popups/, até a pessoa responder ("Lembrar depois" adia para o dia seguinte).
    """

    titulo = models.CharField('Título', max_length=150)
    pergunta = models.TextField('Pergunta / mensagem', max_length=1000, default='Você tem algum login com erro?')
    setores = models.ManyToManyField('users.Sector', blank=True, related_name='+', verbose_name='Setores',
                                     help_text='Setor principal da pessoa. Vazio = todos os setores.')
    hierarquias = models.JSONField('Hierarquias', default=list, blank=True,
                                   help_text='Códigos de User.HIERARCHY_CHOICES. Vazio = todas.')
    # Pessoas escolhidas uma a uma (11/11/2026): recebem sempre, além do filtro de setor/hierarquia.
    # Só com pessoas marcadas (sem setor e sem hierarquia), o público é só elas.
    usuarios = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='+',
                                      verbose_name='Pessoas escolhidas')
    ativo = models.BooleanField(default=True)
    inicio = models.DateTimeField('Exibir a partir de', null=True, blank=True)
    fim = models.DateTimeField('Exibir até', null=True, blank=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-criado_em']
        verbose_name = 'Popup de login com erro'
        verbose_name_plural = 'Popups de login com erro'

    def __str__(self):
        return self.titulo

    def no_ar(self, agora=None):
        agora = agora or timezone.now()
        return self.ativo and not (self.inicio and agora < self.inicio) and not (self.fim and agora > self.fim)


class RespostaLoginErro(models.Model):
    """Uma por pessoa e campanha. ADIADO = "Lembrar depois" (volta a aparecer em ``adiado_ate``)."""

    SEM_ERRO, COM_ERRO, ADIADO = 'SEM_ERRO', 'COM_ERRO', 'ADIADO'
    SITUACOES = [(SEM_ERRO, 'Sem erro'), (COM_ERRO, 'Com erro'), (ADIADO, 'Lembrar depois')]

    campanha = models.ForeignKey(CampanhaLoginErro, on_delete=models.CASCADE, related_name='respostas')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    situacao = models.CharField(max_length=10, choices=SITUACOES, db_index=True)
    adiado_ate = models.DateField(null=True, blank=True)
    setor = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                              help_text='Setor principal na hora da resposta.')
    hierarquia = models.CharField(max_length=20, blank=True)
    solicitacao = models.ForeignKey(Solicitacao, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    respondido_em = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-respondido_em']
        unique_together = ('campanha', 'usuario')

    @property
    def respondida(self):
        return self.situacao in (self.SEM_ERRO, self.COM_ERRO)


class ItemLoginErro(models.Model):
    """Um sistema com erro numa resposta. Pool de cobrança traz telefone e e-mail; os outros, a descrição."""

    resposta = models.ForeignKey(RespostaLoginErro, on_delete=models.CASCADE, related_name='itens')
    sistema = models.CharField(max_length=40)
    telefone = models.CharField(max_length=20, blank=True)
    email = models.CharField('E-mail', max_length=254, blank=True)
    descricao = models.TextField('Descrição', max_length=1000, blank=True)

    class Meta:
        ordering = ['id']


def _caminho_xml_gefac(instancia, nome):
    # Nome impossível de adivinhar: o XML traz dados pessoais e só sai pela view do Acess.
    return f'acess/gefac/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.xml'


# De onde veio o XML (12/11/2026): o RH pode mandar no pré-cadastro ou na edição do usuário.
ORIGENS_XML = [('ACESS', 'Acess'), ('PRE_CADASTRO', 'Pré-cadastro'), ('EDICAO', 'Edição do usuário')]


class XmlGefac(models.Model):
    """O XML do pedido de criação do perfil no GEFAC (Etapa 1). Guarda todos os enviados; o mais novo é o que vale."""

    colaborador = models.ForeignKey(Colaborador, on_delete=models.CASCADE, related_name='xmls_gefac')
    arquivo = models.FileField(upload_to=_caminho_xml_gefac, max_length=200)
    nome_original = models.CharField(max_length=200)
    tamanho = models.PositiveIntegerField(default=0)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    enviado_em = models.DateTimeField(default=timezone.now, db_index=True)
    # db_default: os outros servidores ainda gravam sem esta coluna.
    origem = models.CharField(max_length=12, choices=ORIGENS_XML, default='ACESS', db_default='ACESS', blank=True)

    class Meta:
        ordering = ['-enviado_em', '-id']
        verbose_name = 'XML do perfil GEFAC'
        verbose_name_plural = 'XMLs do perfil GEFAC'

    def __str__(self):
        return f'{self.nome_original} ({self.colaborador})'


class XmlGefacPendente(models.Model):
    """XML do GEFAC mandado pelo RH antes de a pessoa ter ficha no Acess (pré-cadastro ainda não aprovado).

    Fica aqui, ligado ao usuário, e vira um XmlGefac (mesmo arquivo, sem nova cópia) quando a ficha nasce.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='xmls_gefac_pendentes')
    arquivo = models.FileField(upload_to=_caminho_xml_gefac, max_length=200)
    nome_original = models.CharField(max_length=200)
    tamanho = models.PositiveIntegerField(default=0)
    origem = models.CharField(max_length=12, choices=ORIGENS_XML, default='PRE_CADASTRO')
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    enviado_em = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-enviado_em', '-id']
        verbose_name = 'XML do GEFAC aguardando a ficha'
        verbose_name_plural = 'XMLs do GEFAC aguardando a ficha'

    def __str__(self):
        return f'{self.nome_original} ({self.user})'
