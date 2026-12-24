"""Modelos do Assistente Claude.

A conexão guarda a chave da Anthropic do usuário (cifrada) e a preferência de
modelo. As mensagens guardam o histórico visível do chat (texto), para a
conversa continuar entre visitas — as chamadas de ferramenta acontecem dentro
de cada pergunta e não são persistidas.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

MODELOS = [
    ('claude-opus-5-5', 'Claude Opus 5.5 — mais inteligente (recomendado para análises)'),
    ('claude-sonnet-5-5', 'Claude Sonnet 5.5 — equilíbrio entre velocidade e capacidade'),
    ('claude-haiku-5-5', 'Claude Haiku 5.5 — rápido e econômico'),
    # Os anteriores continuam valendo para quem já tinha escolhido.
    ('claude-sonnet-5', 'Claude Sonnet 5 (anterior)'),
    ('claude-opus-5', 'Claude Opus 5 (anterior)'),
    ('claude-haiku-4-5-20251001', 'Claude Haiku 4.5 (anterior)'),
]
MODELO_PADRAO = 'claude-opus-5-5'
MODELOS_VALIDOS = {m[0] for m in MODELOS}


class AssistenteConexao(models.Model):
    """A conexão do Claude de um usuário (uma por pessoa)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assistente_conexao')
    api_key_cifrada = models.TextField(blank=True, default='', verbose_name='Chave (cifrada)')
    key_hint = models.CharField(max_length=12, blank=True, default='', verbose_name='Final da chave')
    modelo = models.CharField(max_length=40, choices=MODELOS, default=MODELO_PADRAO)
    conectado_em = models.DateTimeField(null=True, blank=True)
    ultimo_ok_em = models.DateTimeField(null=True, blank=True, verbose_name='Último teste OK')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Conexão do Assistente'
        verbose_name_plural = 'Conexões do Assistente'

    def __str__(self):
        return f'Assistente de {self.user}'

    @property
    def conectado(self):
        return bool(self.api_key_cifrada)

    def set_api_key(self, raw):
        from .crypto import cifrar
        raw = (raw or '').strip()
        if raw:
            self.api_key_cifrada = cifrar(raw)
            self.key_hint = '…' + raw[-4:] if len(raw) >= 4 else '…'
            self.conectado_em = timezone.now()
        else:
            self.api_key_cifrada = ''
            self.key_hint = ''
            self.conectado_em = None

    def get_api_key(self):
        from .crypto import decifrar
        if not self.api_key_cifrada:
            return ''
        try:
            return decifrar(self.api_key_cifrada)
        except Exception:
            return ''


class ChaveClaudeEmpresa(models.Model):
    """Chave da Anthropic do portal (uma linha só) — 09/11/2026.

    O SUPERADMIN cola em /users/settings/. Configurada, TODO mundo usa esta no
    Assistente Claude (a chave pessoal fica guardada, mas não é usada), com o
    modelo escolhido aqui. As ferramentas continuam com as permissões de quem
    pergunta: a chave paga a conta, não abre dado de ninguém.
    """

    api_key_cifrada = models.TextField(blank=True, default='', db_default='', verbose_name='Chave (cifrada)')
    key_hint = models.CharField(max_length=12, blank=True, default='', db_default='', verbose_name='Final da chave')
    modelo = models.CharField(max_length=40, choices=MODELOS, default=MODELO_PADRAO, db_default=MODELO_PADRAO)
    definida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    definida_em = models.DateTimeField(null=True, blank=True)
    ultimo_ok_em = models.DateTimeField(null=True, blank=True, verbose_name='Último teste OK')

    class Meta:
        verbose_name = 'Chave do Claude da empresa'
        verbose_name_plural = 'Chave do Claude da empresa'

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def configurada(self):
        return bool(self.api_key_cifrada)

    def set_api_key(self, raw, user=None):
        from .crypto import cifrar
        raw = (raw or '').strip()
        self.api_key_cifrada = cifrar(raw) if raw else ''
        self.key_hint = ('…' + raw[-4:]) if len(raw) >= 4 else ''
        self.definida_por = user if raw else None
        self.definida_em = timezone.now() if raw else None
        if not raw:
            self.ultimo_ok_em = None

    def get_api_key(self):
        from .crypto import decifrar
        if not self.api_key_cifrada:
            return ''
        try:
            return decifrar(self.api_key_cifrada)
        except Exception:
            return ''


class AssistenteMensagem(models.Model):
    """Uma fala do chat (só o texto visível; ferramentas não entram aqui)."""

    USUARIO = 'user'
    ASSISTENTE = 'assistant'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assistente_mensagens')
    papel = models.CharField(max_length=12, choices=[(USUARIO, 'Usuário'), (ASSISTENTE, 'Assistente')])
    conteudo = models.TextField()
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Mensagem do Assistente'
        verbose_name_plural = 'Mensagens do Assistente'
        ordering = ['criado_em']
        indexes = [models.Index(fields=['user', 'criado_em'])]

    def __str__(self):
        return f'{self.user} · {self.papel}: {self.conteudo[:40]}'


class AnexoAssistente(models.Model):
    """Arquivo anexado no chat do /assistente (21/12/2026): imagem, PDF, documento (Word, planilha, texto) ou vídeo.

    Sobe na hora em que a pessoa escolhe (``mensagem`` vazia) e se prende à fala quando ela envia. O que o Claude lê
    fica pronto aqui: ``texto`` (o que saiu do documento, ou a transcrição do áudio do vídeo) e ``quadros`` (imagens
    tiradas do vídeo). ``arquivo`` é o que a tela mostra: a imagem já reduzida, o PDF/documento original ou, no vídeo,
    o primeiro quadro (o vídeo em si não fica guardado). O caminho leva um código aleatório (o bucket é público) e só
    quem anexou abre pelo portal. Regras em assistente/anexos.py.
    """
    IMAGEM, PDF, DOCUMENTO, VIDEO = 'IMAGEM', 'PDF', 'DOCUMENTO', 'VIDEO'
    TIPOS = [(IMAGEM, 'Imagem'), (PDF, 'PDF'), (DOCUMENTO, 'Documento'), (VIDEO, 'Vídeo')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assistente_anexos')
    mensagem = models.ForeignKey(AssistenteMensagem, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='anexos')
    nome = models.CharField(max_length=255)
    tipo = models.CharField(max_length=10, choices=TIPOS)
    mime = models.CharField(max_length=120, blank=True, default='')
    tamanho = models.PositiveIntegerField(default=0)
    arquivo = models.FileField(upload_to='assistente/anexos/', max_length=300)
    texto = models.TextField(blank=True, default='', verbose_name='Texto lido (documento) ou áudio transcrito (vídeo)')
    quadros = models.JSONField(default=list, blank=True, verbose_name='Quadros do vídeo [{caminho, segundo}]')
    duracao = models.FloatField(null=True, blank=True)
    paginas = models.PositiveIntegerField(null=True, blank=True)
    aviso = models.CharField(max_length=300, blank=True, default='')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['criado_em', 'id']
        verbose_name = 'Anexo do Assistente'
        verbose_name_plural = 'Anexos do Assistente'

    def __str__(self):
        return f'{self.get_tipo_display()}: {self.nome}'

    @property
    def icone(self):
        ext = self.nome.rsplit('.', 1)[-1].lower() if '.' in self.nome else ''
        return ({'docx': 'fa-file-word', 'pptx': 'fa-file-powerpoint', 'xlsx': 'fa-file-excel', 'xlsm': 'fa-file-excel',
                 'csv': 'fa-file-csv'}.get(ext)
                or {self.IMAGEM: 'fa-image', self.PDF: 'fa-file-pdf', self.VIDEO: 'fa-film'}.get(self.tipo, 'fa-file-lines'))


class AssistenteDocumento(models.Model):
    """Um documento que o assistente criou para a pessoa (relatório, análise, ata, plano...).

    O conteúdo fica em Markdown (o mesmo que a tela já formata) e as tabelas, em
    estrutura; o Word, o Excel e o Markdown são gerados na hora de baixar, e a
    página do documento imprime como PDF.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assistente_documentos')
    titulo = models.CharField(max_length=200, verbose_name='Título')
    conteudo = models.TextField(blank=True, verbose_name='Conteúdo (Markdown)')
    tabelas = models.JSONField(default=list, blank=True, verbose_name='Tabelas')
    versao = models.PositiveIntegerField(default=1, verbose_name='Versão')
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Documento do Assistente'
        verbose_name_plural = 'Documentos do Assistente'
        ordering = ['-atualizado_em']

    def __str__(self):
        return f'{self.titulo} ({self.user})'


# ---------------------------------------------------------------------------
# Conhecimento da Rede (Confi.IA): o acervo da gestão e as fichas comerciais
# ---------------------------------------------------------------------------
# Dois públicos (assistente/conhecimento.py decide no servidor, antes do modelo):
# * GESTÃO (SUPERADMIN + AcessoAcervoGestao): o acervo inteiro — Book de comissionamento, POPs,
#   treinamentos, casos e a memória operacional — e todas as fichas, com histórico e conferências;
# * CONSULTOR (todo o resto, gerente incluído): só fichas comerciais aprovadas e vigentes, sem fator.
# Regra nunca é apagada: nova versão encerra a anterior e a conferência no Vivo Ligado fica registrada.

class AcessoAcervoGestao(models.Model):
    """Quem o SUPERADMIN liberou para ver o acervo da gestão. O SUPERADMIN entra sempre."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='acesso_acervo_gestao', verbose_name='Pessoa')
    liberado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    liberado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Acesso ao acervo da gestão'
        verbose_name_plural = 'Acessos ao acervo da gestão'


class FonteConhecimento(models.Model):
    """Um documento do acervo (o texto fica em TrechoConhecimento). Sempre restrito à gestão."""
    BOOK, POP, TREINAMENTO, CASO, MEMORIA, REFERENCIA, OUTRO = (
        'BOOK', 'POP', 'TREINAMENTO', 'CASO', 'MEMORIA', 'REFERENCIA', 'OUTRO')
    # 21/12/2026: o que o robô lê sozinho (assistente/robo_conteudos.py).
    VIVO, TRADE = 'VIVO', 'TRADE'
    TIPOS = [(BOOK, 'Book de comissionamento'), (POP, 'POP'), (TREINAMENTO, 'Treinamento'),
             (CASO, 'Casos práticos'), (MEMORIA, 'Memória operacional'), (REFERENCIA, 'Referências'),
             (VIVO, 'Conteúdos Vivo'), (TRADE, 'Trade Marketing'), (OUTRO, 'Outro')]

    caminho = models.CharField(max_length=255, unique=True, verbose_name='Arquivo no acervo')
    titulo = models.CharField(max_length=200)
    tipo = models.CharField(max_length=12, choices=TIPOS, default=OUTRO)
    edicao = models.CharField(max_length=80, blank=True, default='', db_default='',
                              verbose_name='Edição / competência')
    observacao = models.TextField(blank=True, default='', db_default='')
    assinatura = models.CharField(max_length=40, blank=True, default='', db_default='',
                                  verbose_name='Assinatura do texto (detecta mudança)')
    ativa = models.BooleanField(default=True, db_default=True)
    importada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='+')
    importada_em = models.DateTimeField(default=timezone.now)
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['tipo', 'titulo']
        verbose_name = 'Fonte do conhecimento'
        verbose_name_plural = 'Fontes do conhecimento'

    def __str__(self):
        return self.titulo


class TrechoConhecimento(models.Model):
    """Pedaço pesquisável de uma fonte (página do Book, seção do manual, parte de um POP)."""
    fonte = models.ForeignKey(FonteConhecimento, on_delete=models.CASCADE, related_name='trechos')
    ordem = models.PositiveIntegerField(default=0)
    referencia = models.CharField(max_length=120, blank=True, default='', verbose_name='Onde (página, seção)')
    titulo = models.CharField(max_length=255, blank=True, default='')
    texto = models.TextField()

    class Meta:
        ordering = ['fonte_id', 'ordem']


class FichaConhecimento(models.Model):
    """Uma regra na versão dela. A mesma ``chave`` (produto / regra / região / canal) liga as versões."""
    RASCUNHO, VIGENTE, SUBSTITUIDA, REVOGADA, CONFLITO = 'RASCUNHO', 'VIGENTE', 'SUBSTITUIDA', 'REVOGADA', 'CONFLITO'
    STATUS = [(RASCUNHO, 'Em revisão'), (VIGENTE, 'Vigente'), (SUBSTITUIDA, 'Substituída por versão nova'),
              (REVOGADA, 'Revogada'), (CONFLITO, 'Em conflito (suspensa)')]
    CONSULTOR, GESTAO = 'CONSULTOR', 'GESTAO'
    PUBLICOS = [(CONSULTOR, 'Consultores e gestão'), (GESTAO, 'Só a gestão')]
    PENDENTE, CONFIRMADA, ALTERADA, EXCECAO, DIVERGENTE, NAO_ENCONTRADA = (
        'PENDENTE', 'CONFIRMADA', 'ALTERADA', 'EXCECAO', 'DIVERGENTE', 'NAO_ENCONTRADA')
    CONFERENCIAS = [(PENDENTE, 'Não conferida no Vivo Ligado'), (CONFIRMADA, 'Confirmada no Vivo Ligado'),
                    (ALTERADA, 'Alterada no Vivo Ligado'), (REVOGADA, 'Revogada no Vivo Ligado'),
                    (EXCECAO, 'Com exceção no Vivo Ligado'), (DIVERGENTE, 'Divergente do Vivo Ligado'),
                    (NAO_ENCONTRADA, 'Não encontrada no Vivo Ligado')]

    chave = models.CharField(max_length=160, db_index=True, verbose_name='Chave (produto / regra / região / canal)')
    versao = models.PositiveIntegerField(default=1)
    titulo = models.CharField(max_length=200, verbose_name='Tema')
    orientacao = models.TextField(verbose_name='Orientação')
    termos = models.CharField(max_length=500, blank=True, default='', verbose_name='Termos de busca')
    fonte = models.CharField(max_length=300, blank=True, default='', verbose_name='Fonte e data')
    publico = models.CharField(max_length=10, choices=PUBLICOS, default=CONSULTOR)
    status = models.CharField(max_length=12, choices=STATUS, default=RASCUNHO, db_index=True)
    vigencia_inicio = models.DateField(null=True, blank=True, verbose_name='Início da vigência')
    vigencia_fim = models.DateField(null=True, blank=True, verbose_name='Fim da vigência')
    excecoes = models.TextField(blank=True, default='', verbose_name='Exceções conhecidas')
    conferencia = models.CharField(max_length=16, choices=CONFERENCIAS, default=PENDENTE,
                                   verbose_name='Situação no Vivo Ligado')
    conferida_em = models.DateTimeField(null=True, blank=True)
    anterior = models.OneToOneField('self', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='seguinte', verbose_name='Versão anterior')
    origem = models.CharField(max_length=40, blank=True, default='', verbose_name='De onde veio (importação, manual)')
    motivo = models.TextField(blank=True, default='', verbose_name='Motivo da versão / da mudança de status')
    criada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    criada_em = models.DateTimeField(auto_now_add=True)
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['chave', '-versao']
        constraints = [models.UniqueConstraint(fields=['chave', 'versao'], name='ficha_conhecimento_versao_unica')]
        verbose_name = 'Ficha do conhecimento'
        verbose_name_plural = 'Fichas do conhecimento'

    def __str__(self):
        return f'{self.titulo} (v{self.versao})'


class ConferenciaVivoLigado(models.Model):
    """Cada vez que a gestão confronta a ficha com a publicação vigente do Vivo Ligado. Nunca é apagada."""
    ficha = models.ForeignKey(FichaConhecimento, on_delete=models.CASCADE, related_name='conferencias')
    resultado = models.CharField(max_length=16, choices=FichaConhecimento.CONFERENCIAS)
    publicacao = models.CharField(max_length=300, verbose_name='Publicação (IC, POP, comunicado, Se Liga)')
    data_publicacao = models.DateField(null=True, blank=True)
    link = models.CharField(max_length=500, blank=True, default='')
    observacao = models.TextField(blank=True, default='')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='+')
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-criada_em']


# ---------------------------------------------------------------------------
# Robô do Conteúdos Vivo e do Trade Marketing (21/12/2026) — assistente/robo_conteudos.py
# ---------------------------------------------------------------------------
# "Criar um botão 'configurações' onde vamos configurar o acesso do conteudosvivo para fazer a leitura e extrair
# todas as informações 6:00 da manhã, 12:00 e 17:00 todos os dias", "faça também uma busca diaria no
# trademarketing-leste.vercel.app ... se atente a vigência" e as novidades num feed abaixo do chat do Confi.IA.
# A senha do Conteúdos Vivo é digitada pelo SUPERADMIN na tela e fica cifrada; nunca volta para a tela.

class RoboConteudo(models.Model):
    """A configuração e a situação de cada fonte que o robô lê (uma linha por fonte)."""
    CONTEUDOS_VIVO, TRADE_MARKETING = 'CONTEUDOS_VIVO', 'TRADE_MARKETING'
    FONTES = [(CONTEUDOS_VIVO, 'Conteúdos Vivo'), (TRADE_MARKETING, 'Trade Marketing Leste')]
    NOVO, OK, ERRO, PAUSADO = 'NOVO', 'OK', 'ERRO', 'PAUSADO'
    SITUACOES = [(NOVO, 'Ainda não rodou'), (OK, 'Funcionando'), (ERRO, 'Erro técnico (tenta no próximo horário)'),
                 (PAUSADO, 'Pausado: acesso recusado ou pedindo verificação')]

    fonte = models.CharField(max_length=20, choices=FONTES, unique=True)
    ativo = models.BooleanField(default=True, db_default=True, verbose_name='Agenda ligada')
    url = models.CharField(max_length=500, blank=True, default='', db_default='', verbose_name='Endereço')
    canal = models.PositiveSmallIntegerField(default=6, db_default=6, verbose_name='Canal (6 = Revenda)')
    uf = models.CharField(max_length=2, default='ES', db_default='ES')
    login = models.CharField(max_length=200, blank=True, default='', db_default='')
    senha_cifrada = models.TextField(blank=True, default='', db_default='')
    horarios = models.CharField(max_length=80, default='06:00,12:00,17:00', db_default='06:00,12:00,17:00',
                                verbose_name='Horários (America/Sao_Paulo)')
    situacao = models.CharField(max_length=10, choices=SITUACOES, default=NOVO, db_default=NOVO)
    situacao_detalhe = models.TextField(blank=True, default='', db_default='')
    ultimo_teste_em = models.DateTimeField(null=True, blank=True)
    ultimo_teste_ok = models.BooleanField(null=True, blank=True)
    ultimo_teste_detalhe = models.CharField(max_length=300, blank=True, default='', db_default='')
    ultima_tentativa_em = models.DateTimeField(null=True, blank=True)
    ultima_coleta_completa_em = models.DateTimeField(null=True, blank=True)
    ultima_publicacao_em = models.DateTimeField(null=True, blank=True)
    ultimo_erro = models.TextField(blank=True, default='', db_default='')
    rodando_desde = models.DateTimeField(null=True, blank=True, verbose_name='Trava contra duas leituras ao mesmo tempo')
    contagem = models.JSONField(default=dict, blank=True, verbose_name='Itens por seção na última leitura completa')
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Robô de conteúdos'
        verbose_name_plural = 'Robôs de conteúdos'

    def __str__(self):
        return self.get_fonte_display()

    @property
    def tem_senha(self):
        return bool(self.senha_cifrada)


class VarreduraConteudo(models.Model):
    """Cada leitura (agendada, pedida no botão "Fazer varredura" ou o teste de acesso)."""
    AGENDA, MANUAL, COMPLETA = 'AGENDA', 'MANUAL', 'COMPLETA'
    ORIGENS = [(AGENDA, 'Agenda'), (MANUAL, 'Fazer varredura'), (COMPLETA, 'Buscar todo o Conteúdos Vivo')]
    RODANDO, OK, PARCIAL, ERRO, PAUSADA = 'RODANDO', 'OK', 'PARCIAL', 'ERRO', 'PAUSADA'
    SITUACOES = [(RODANDO, 'Lendo'), (OK, 'Completa'), (PARCIAL, 'Parcial (continua na próxima)'), (ERRO, 'Erro'),
                 (PAUSADA, 'Pausada (acesso)')]

    robo = models.ForeignKey(RoboConteudo, on_delete=models.CASCADE, related_name='varreduras')
    origem = models.CharField(max_length=8, choices=ORIGENS, default=AGENDA)
    pedida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    inicio = models.DateTimeField(default=timezone.now)
    fim = models.DateTimeField(null=True, blank=True)
    situacao = models.CharField(max_length=8, choices=SITUACOES, default=RODANDO)
    progresso = models.CharField(max_length=200, blank=True, default='')
    lidos = models.PositiveIntegerField(default=0)
    novos = models.PositiveIntegerField(default=0)
    alterados = models.PositiveIntegerField(default=0)
    encerrados = models.PositiveIntegerField(default=0)
    novidades = models.PositiveIntegerField(default=0)
    erros = models.PositiveIntegerField(default=0)
    por_secao = models.JSONField(default=dict, blank=True)
    detalhe = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-inicio']
        verbose_name = 'Varredura de conteúdos'
        verbose_name_plural = 'Varreduras de conteúdos'

    ANEXOS = 'anexos'                 # em por_secao, ao lado das seções: os anexos das POPs e dos manuais

    @property
    def pops(self):
        return (self.por_secao or {}).get('POP', 0)

    @property
    def anexos(self):
        return (self.por_secao or {}).get(self.ANEXOS, 0)


class ItemConteudo(models.Model):
    """Uma matéria do Conteúdos Vivo ou um material do Trade Marketing, na última versão lida."""
    robo = models.ForeignKey(RoboConteudo, on_delete=models.CASCADE, related_name='itens')
    chave = models.CharField(max_length=255, verbose_name='Rota ou id na fonte')
    titulo = models.CharField(max_length=300)
    secao = models.CharField(max_length=120, blank=True, default='', verbose_name='Seção (IC1, POP, Se Liga...)')
    categoria = models.CharField(max_length=200, blank=True, default='')
    link = models.CharField(max_length=500, blank=True, default='', verbose_name='Endereço (sem token)')
    resumo = models.TextField(blank=True, default='')
    conteudo = models.TextField(blank=True, default='', verbose_name='Texto lido (matéria e anexos)')
    html = models.TextField(blank=True, default='', db_default='',
                            verbose_name='Matéria em HTML limpo (o espelho em /assistente/novidades/)')
    extra = models.JSONField(default=dict, blank=True, verbose_name='Território, canal, formato...')
    vigente = models.BooleanField(null=True, blank=True)
    vigencia_texto = models.CharField(max_length=160, blank=True, default='')
    vigencia_inicio = models.DateField(null=True, blank=True)
    vigencia_fim = models.DateField(null=True, blank=True)
    publicado_em = models.DateField(null=True, blank=True)
    assinatura = models.CharField(max_length=64, blank=True, default='', verbose_name='SHA-256 do conteúdo')
    revisao = models.PositiveIntegerField(default=1)
    restrito = models.BooleanField(default=False, verbose_name='Fala de remuneração ou é para proprietários (só o SUPERADMIN vê)')
    so_metadados = models.BooleanField(default=False, verbose_name='A fonte pede para não baixar: só título e link')
    substituido = models.BooleanField(default=False, verbose_name='Há versão mais nova do mesmo material')
    fonte_conhecimento = models.ForeignKey(FonteConhecimento, on_delete=models.SET_NULL, null=True, blank=True,
                                           related_name='+')
    primeira_vez_em = models.DateTimeField(default=timezone.now)
    visto_em = models.DateTimeField(default=timezone.now)
    lido_em = models.DateTimeField(null=True, blank=True, verbose_name='Última leitura do texto inteiro')
    mudou_em = models.DateTimeField(default=timezone.now)
    faltas = models.PositiveSmallIntegerField(default=0, verbose_name='Leituras completas seguidas sem aparecer')

    class Meta:
        ordering = ['-mudou_em']
        constraints = [models.UniqueConstraint(fields=['robo', 'chave'], name='item_conteudo_chave_unica')]
        verbose_name = 'Item lido pelo robô'
        verbose_name_plural = 'Itens lidos pelo robô'

    def __str__(self):
        return self.titulo


class BannerConteudo(models.Model):
    """Um banner do Conteúdos Vivo (carrossel da página inicial, informativo ou Vivo em Pauta), lido pelo robô."""
    PRINCIPAL, INFORMATIVO, PAUTA = 'banner_principal', 'banner_vivo', 'pauta'
    TIPOS = ((PRINCIPAL, 'Carrossel da página inicial'), (INFORMATIVO, 'Informativo'), (PAUTA, 'Vivo em Pauta'))

    robo = models.ForeignKey(RoboConteudo, on_delete=models.CASCADE, related_name='banners')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    chave = models.CharField(max_length=120, verbose_name='Id na fonte')
    titulo = models.CharField(max_length=300, blank=True, default='')
    link = models.CharField(max_length=500, blank=True, default='', verbose_name='Para onde leva (sem token)')
    mesma_aba = models.BooleanField(default=False)
    ordem = models.PositiveSmallIntegerField(default=0)
    origem = models.CharField(max_length=500, blank=True, default='', verbose_name='Endereço da imagem (sem token)')
    imagem = models.CharField(max_length=300, blank=True, default='', verbose_name='Imagem guardada')
    imagem_de = models.CharField(max_length=500, blank=True, default='', verbose_name='Endereço da imagem guardada')
    falhas = models.PositiveSmallIntegerField(default=0, verbose_name='Falhas seguidas no endereço atual')
    ativo = models.BooleanField(default=True, verbose_name='Está no portal')
    primeira_vez_em = models.DateTimeField(default=timezone.now)
    visto_em = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['tipo', 'ordem', 'pk']
        constraints = [models.UniqueConstraint(fields=['robo', 'tipo', 'chave'], name='banner_conteudo_unico')]
        verbose_name = 'Banner lido pelo robô'
        verbose_name_plural = 'Banners lidos pelo robô'

    def __str__(self):
        return self.titulo or f'{self.get_tipo_display()} {self.chave}'


class Novidade(models.Model):
    """O que entra no feed: item novo, atualizado, que começa depois ou que encerrou. Uma por revisão."""
    NOVO, ATUALIZADO, FUTURO, ENCERRADO = 'NOVO', 'ATUALIZADO', 'FUTURO', 'ENCERRADO'
    TIPOS = [(NOVO, 'Novo'), (ATUALIZADO, 'Atualizado'), (FUTURO, 'Futuro'), (ENCERRADO, 'Encerrado')]

    item = models.ForeignKey(ItemConteudo, on_delete=models.CASCADE, related_name='novidades')
    revisao = models.PositiveIntegerField(default=1)
    tipo = models.CharField(max_length=10, choices=TIPOS)
    titulo = models.CharField(max_length=300)
    secao = models.CharField(max_length=120, blank=True, default='')
    resumo = models.TextField(blank=True, default='')
    o_que_mudou = models.TextField(blank=True, default='')
    destaque = models.BooleanField(default=False)
    restrita = models.BooleanField(default=False)
    publicada_em = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-publicada_em', '-id']
        constraints = [models.UniqueConstraint(fields=['item', 'revisao', 'tipo'], name='novidade_por_revisao')]
        verbose_name = 'Novidade'
        verbose_name_plural = 'Novidades'

    def __str__(self):
        return f'{self.get_tipo_display()}: {self.titulo}'


class LeituraNovidades(models.Model):
    """Até quando a pessoa já viu o feed (o número no menu conta o que veio depois)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='leitura_novidades')
    visto_em = models.DateTimeField(default=timezone.now)


class VerificacaoFicha(models.Model):
    """O que a leitura do Conteúdos Vivo achou para uma ficha em revisão. Não muda a ficha: a gestão decide."""
    ENCONTRADA, NAO_ENCONTRADA = 'ENCONTRADA', 'NAO_ENCONTRADA'
    SITUACOES = [(ENCONTRADA, 'Publicação provável no Conteúdos Vivo'), (NAO_ENCONTRADA, 'Nada no Conteúdos Vivo')]

    ficha = models.OneToOneField(FichaConhecimento, on_delete=models.CASCADE, related_name='verificacao_vivo')
    varredura = models.ForeignKey(VarreduraConteudo, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    item = models.ForeignKey(ItemConteudo, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    situacao = models.CharField(max_length=16, choices=SITUACOES)
    trecho = models.TextField(blank=True, default='')
    verificada_em = models.DateTimeField(default=timezone.now)
