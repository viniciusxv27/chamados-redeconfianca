"""Contatos do ADM: quem é quem no administrativo e o que cada pessoa resolve (16/12/2026)."""
from django.conf import settings
from django.db import models


class SetorContato(models.Model):
    """Um bloco da tela. É próprio do módulo: não mexe nos setores do cadastro de usuários."""

    # A cor vai para a tela como "R G B" (var --c): ícone, avatar e detalhes do bloco.
    CORES = [('blue', 'Azul'), ('teal', 'Verde-água'), ('green', 'Verde'), ('amber', 'Âmbar'), ('orange', 'Laranja'),
             ('red', 'Vermelho'), ('pink', 'Rosa'), ('purple', 'Roxo'), ('indigo', 'Índigo'), ('slate', 'Cinza')]
    RGB = {'blue': '37 99 235', 'teal': '13 148 136', 'green': '22 163 74', 'amber': '217 119 6', 'orange': '234 88 12',
           'red': '220 38 38', 'pink': '219 39 119', 'purple': '147 51 234', 'indigo': '79 70 229', 'slate': '71 85 105'}
    ICONES = ['fa-cart-shopping', 'fa-id-card', 'fa-user-plus', 'fa-coins', 'fa-shield-alt', 'fa-award', 'fa-chart-line',
              'fa-bullhorn', 'fa-headset', 'fa-scale-balanced', 'fa-screwdriver-wrench', 'fa-graduation-cap', 'fa-truck',
              'fa-store', 'fa-laptop', 'fa-users']

    nome = models.CharField('Nome', max_length=60)
    cor = models.CharField('Cor', max_length=10, choices=CORES, default='blue')
    icone = models.CharField('Ícone', max_length=40, default='fa-users')
    ordem = models.PositiveIntegerField('Ordem', default=0)

    class Meta:
        ordering = ['ordem', 'id']
        verbose_name = 'Setor dos contatos'
        verbose_name_plural = 'Setores dos contatos'

    def __str__(self):
        return self.nome

    @property
    def rgb(self):
        return self.RGB.get(self.cor, self.RGB['blue'])


class Contato(models.Model):
    """Uma pessoa do ADM. ``user`` traz a foto e tira da tela quem saiu da empresa."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='contatos_adm', verbose_name='Cadastro no portal')
    nome = models.CharField('Nome', max_length=120)
    cargo = models.CharField('Cargo', max_length=120, blank=True)
    setor = models.ForeignKey(SetorContato, on_delete=models.PROTECT, related_name='contatos', verbose_name='Setor')
    regiao = models.CharField('Região que atende', max_length=80, blank=True)
    responsabilidades = models.TextField('O que resolve', blank=True, help_text='Uma por linha.')
    # Digitados por quem edita: o telefone do cadastro é pessoal e nunca aparece aqui sozinho.
    telefone = models.CharField('WhatsApp', max_length=13, blank=True, help_text='Só números, com DDD.')
    email = models.EmailField('E-mail', blank=True)
    supervisor = models.BooleanField('Mostrar no tópico Supervisão', default=False)
    lidera = models.ManyToManyField(SetorContato, blank=True, related_name='lideres', verbose_name='Responde pelos setores')
    ordem = models.PositiveIntegerField('Ordem', default=0)
    atualizado_em = models.DateTimeField(auto_now=True)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+', verbose_name='Atualizado por')

    class Meta:
        ordering = ['ordem', 'id']
        verbose_name = 'Contato do ADM'
        verbose_name_plural = 'Contatos do ADM'

    def __str__(self):
        return self.nome

    @property
    def itens(self):
        return [linha.strip() for linha in self.responsabilidades.splitlines() if linha.strip()]

    @property
    def iniciais(self):
        partes = self.nome.split()
        return (partes[0][:1] + (partes[-1][:1] if len(partes) > 1 else '')).upper() if partes else '?'

    @property
    def saiu(self):
        return bool(self.user_id and not self.user.is_active)

    @property
    def foto(self):
        if not (self.user_id and self.user.profile_picture):
            return ''
        try:
            return self.user.profile_picture.url
        except Exception:                                # noqa: BLE001 — armazenamento fora do ar: ficam as iniciais
            return ''

    @property
    def whatsapp(self):
        if not self.telefone:
            return ''
        return self.telefone if len(self.telefone) > 11 else f'55{self.telefone}'

    @property
    def telefone_formatado(self):
        n = self.telefone[2:] if len(self.telefone) > 11 else self.telefone
        return f'({n[:2]}) {n[2:-4]}-{n[-4:]}' if n else ''


class GestorContatos(models.Model):
    """Quem o SUPERADMIN escolheu para editar os contatos. Não mexe nesta lista."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gestor_contatos',
                                verbose_name='Pessoa')
    liberado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name='Liberado por')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['user__first_name', 'user__last_name']
        verbose_name = 'Gestor dos contatos'
        verbose_name_plural = 'Gestores dos contatos'

    def __str__(self):
        return str(self.user)
