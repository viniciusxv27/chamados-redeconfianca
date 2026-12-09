"""A caixa de e-mail institucional de cada pessoa, atrelada ao usuário do portal."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class ContaEmail(models.Model):
    """Credencial da caixa no servidor de e-mail (poste.io).

    Uma pessoa pode ligar mais de um e-mail (08/12/2026) e troca entre eles pelo nome no topo da
    caixa. ``em_uso`` marca a que a caixa abre; as outras ficam guardadas.

    A senha fica cifrada (webmail/seguranca.py) e nunca volta para a tela.
    ``credencial_em`` muda a cada senha nova: é ela que invalida a conexão IMAP
    aberta com a senha antiga.
    """

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='contas_email',
        verbose_name='Usuário do portal')
    email = models.EmailField(verbose_name='E-mail institucional', db_index=True)
    senha_cifrada = models.TextField(verbose_name='Senha (cifrada)')
    nome_exibicao = models.CharField(max_length=150, blank=True, default='',
                                     verbose_name='Nome que aparece para quem recebe')
    assinatura = models.TextField(blank=True, default='', verbose_name='Assinatura (HTML)')
    credencial_em = models.DateTimeField(default=timezone.now, verbose_name='Senha gravada em')
    senha_recusada = models.BooleanField(
        default=False, verbose_name='Servidor recusou a senha',
        help_text='Marcado quando a senha foi trocada no servidor: a pessoa entra de novo.')
    avisar_novos = models.BooleanField(
        default=True, db_default=True, verbose_name='Avisar e-mail novo',
        help_text='Push no celular e no computador quando chega e-mail na caixa de entrada.')
    em_uso = models.BooleanField(
        default=False, db_default=False, verbose_name='Em uso',
        help_text='A conta que a caixa abre quando a pessoa tem mais de um e-mail ligado.')
    ultimo_acesso = models.DateTimeField(null=True, blank=True, verbose_name='Último acesso')
    ultimo_erro = models.CharField(max_length=300, blank=True, default='', verbose_name='Último erro')
    criada_em = models.DateTimeField(auto_now_add=True)
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Conta de e-mail'
        verbose_name_plural = 'Contas de e-mail'
        # A em uso primeiro: quem pega ".first()" da pessoa (caixa, app, menu) pega a que ela escolheu.
        ordering = ['-em_uso', 'email']
        constraints = [models.UniqueConstraint(fields=['usuario', 'email'], name='webmail_conta_usuario_email')]

    def __str__(self):
        return f'{self.email} ({self.usuario})'

    @property
    def remetente(self):
        nome = self.nome_exibicao or self.usuario.get_full_name() or ''
        return nome.strip()

    def definir_senha(self, senha):
        from .seguranca import cifrar
        self.senha_cifrada = cifrar(senha)
        self.credencial_em = timezone.now()
        self.senha_recusada = False
        self.ultimo_erro = ''

    def senha(self):
        from .seguranca import decifrar
        return decifrar(self.senha_cifrada)


class RegraPasta(models.Model):
    """Regra de organização: e-mail de um endereço (ou domínio) vai sempre para uma pasta.

    Pedido de 05/12/2026: "Configurar corretamente as pastas pra ficar organizado ...
    configurar se sempre os emails daquele endereço especifico vai ir para a pasta".
    O portal aplica as regras na caixa de entrada quando ela é listada (cliente.aplicar_regras):
    move pelo IMAP as mensagens que batem com o remetente (e, se houver, com o assunto).

    ``remetente`` é um e-mail completo (``joao@fornecedor.com``) ou um domínio
    (``fornecedor.com``, vale também para os subdomínios). ``pasta`` é o nome da pasta
    no servidor (o "id" que a tela usa, já em UTF-7 do IMAP).

    ``db_constraint=False``: enquanto o deploy não chega a todos os servidores, o código
    antigo (que não conhece esta tabela) pode apagar uma ContaEmail ao desconectar — sem
    chave estrangeira no banco isso não quebra; o código novo apaga as regras junto.
    """

    conta = models.ForeignKey(ContaEmail, on_delete=models.CASCADE, related_name='regras',
                              db_constraint=False, verbose_name='Conta de e-mail')
    remetente = models.CharField(max_length=254, verbose_name='Remetente (e-mail ou domínio)')
    assunto = models.CharField(max_length=200, blank=True, default='',
                               verbose_name='Assunto contém (opcional)')
    pasta = models.CharField(max_length=500, verbose_name='Pasta de destino (nome no servidor)')
    pasta_nome = models.CharField(max_length=500, blank=True, default='',
                                  verbose_name='Pasta de destino (como aparece)')
    ativa = models.BooleanField(default=True, verbose_name='Ativa')
    movidas = models.PositiveIntegerField(default=0, verbose_name='Mensagens já movidas')
    ultima_aplicacao = models.DateTimeField(null=True, blank=True, verbose_name='Moveu pela última vez em')
    criada_em = models.DateTimeField(auto_now_add=True)
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Regra de pasta do e-mail'
        verbose_name_plural = 'Regras de pasta do e-mail'
        ordering = ['conta', 'pk']

    def __str__(self):
        extra = f' + assunto "{self.assunto}"' if self.assunto else ''
        return f'{self.remetente}{extra} → {self.pasta_nome or self.pasta}'

    @property
    def dominio(self):
        """True quando a regra vale para um domínio inteiro (sem @ no remetente)."""
        return '@' not in self.remetente

    def como_dict(self):
        return {
            'id': self.pk,
            'remetente': self.remetente,
            'assunto': self.assunto,
            'pasta': self.pasta,
            'pasta_nome': self.pasta_nome or self.pasta,
            'ativa': self.ativa,
            'dominio': self.dominio,
            'movidas': self.movidas,
            'ultima_aplicacao': self.ultima_aplicacao.isoformat() if self.ultima_aplicacao else None,
            'criada_em': self.criada_em.isoformat() if self.criada_em else None,
        }


class ConfigPasta(models.Model):
    """Como cada pasta aparece no menu (09/12/2026).

    Pedido: "criar subpastas, renomear, organizar e mexer na configuração de cada uma". A pasta é
    do servidor de e-mail; aqui fica só o jeito de mostrar: cor, contador, escondida e a ordem entre
    as irmãs. Renomear ou mover a pasta leva a configuração junto.
    """

    CONTADORES = [('nao_lidas', 'Não lidas'), ('total', 'Total de mensagens'), ('nenhum', 'Nenhum número')]

    conta = models.ForeignKey(ContaEmail, on_delete=models.CASCADE, related_name='config_pastas')
    pasta = models.CharField(max_length=500, verbose_name='Pasta (nome no servidor)')
    cor = models.CharField(max_length=7, blank=True, default='', db_default='', verbose_name='Cor')
    contador = models.CharField(max_length=10, choices=CONTADORES, default='nao_lidas', db_default='nao_lidas')
    escondida = models.BooleanField(default=False, db_default=False, verbose_name='Escondida do menu')
    ordem = models.IntegerField(default=0, db_default=0, verbose_name='Ordem entre as irmãs')
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração de pasta'
        verbose_name_plural = 'Configurações de pasta'
        constraints = [models.UniqueConstraint(fields=['conta', 'pasta'], name='webmail_config_pasta_unica')]

    def como_dict(self):
        return {'cor': self.cor, 'contador': self.contador, 'escondida': self.escondida, 'ordem': self.ordem}
