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
    TIPOS = [(BOOK, 'Book de comissionamento'), (POP, 'POP'), (TREINAMENTO, 'Treinamento'),
             (CASO, 'Casos práticos'), (MEMORIA, 'Memória operacional'), (REFERENCIA, 'Referências'),
             (OUTRO, 'Outro')]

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
