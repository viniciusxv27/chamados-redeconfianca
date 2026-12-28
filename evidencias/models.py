"""Evidências dos sistemas (28/12/2026).

Toda semana o portal sorteia, para cada colaborador, um sistema entre os que estão "OK" na ficha dele no Acess. A
pessoa manda o print do sistema funcionando; o gestor do módulo aprova ou reprova. Reprovada, a evidência é pedida de
novo e abre uma conversa entre o gestor e a pessoa. As regras estão em ``evidencias/servicos.py``.
"""
import os
import uuid

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import models
from django.utils import timezone

DIAS = [(0, 'Segunda'), (1, 'Terça'), (2, 'Quarta'), (3, 'Quinta'), (4, 'Sexta'), (5, 'Sábado'), (6, 'Domingo')]


def armazenamento():
    if getattr(settings, 'USE_S3', False):
        from core.storage import MediaStorage
        return MediaStorage()
    return default_storage


def caminho_do_print(instance, filename):
    # O nome é aleatório e o endereço nunca vai para a tela: o print pode mostrar dado de cliente (ver views.arquivo).
    return f'evidencias/{timezone.localdate():%Y/%m}/{uuid.uuid4().hex}{os.path.splitext(filename)[1].lower()}'


def sistemas_padrao():
    from acess.models import SISTEMAS
    return [s for s in SISTEMAS if s != 'TREINAMENTO']      # Treinamento é a etapa da Academia, não um sistema de uso


def hierarquias_padrao():
    return ['PADRAO', 'SUPERVISOR', 'ADMINISTRATIVO', 'ADMIN']


class Configuracao(models.Model):
    """Linha única. Nasce desligada: ligar passa a cobrar gente de verdade."""

    ativo = models.BooleanField(default=False)
    por_semana = models.PositiveSmallIntegerField('Sistemas por pessoa na semana', default=1)
    dia_sorteio = models.PositiveSmallIntegerField(choices=DIAS, default=0)
    dia_limite = models.PositiveSmallIntegerField(choices=DIAS, default=4)
    sistemas = models.JSONField(default=sistemas_padrao, blank=True)
    hierarquias = models.JSONField(default=hierarquias_padrao, blank=True)
    ultimo_lembrete = models.DateField(null=True, blank=True)
    atualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração das evidências'

    @classmethod
    def atual(cls):
        return cls.objects.get_or_create(pk=1)[0]


class GestorEvidencias(models.Model):
    """Quem o SUPERADMIN escolheu para aprovar e reprovar."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gestor_evidencias')
    liberado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    criado_em = models.DateTimeField(auto_now_add=True)


class Pedido(models.Model):
    """O sistema sorteado para uma pessoa numa semana."""

    PENDENTE, EM_ANALISE, REPROVADA = 'PENDENTE', 'EM_ANALISE', 'REPROVADA'
    APROVADA, DISPENSADA = 'APROVADA', 'DISPENSADA'
    STATUS = [(PENDENTE, 'Falta enviar'), (EM_ANALISE, 'Em análise'), (REPROVADA, 'Reprovada'),
              (APROVADA, 'Aprovada'), (DISPENSADA, 'Dispensada')]
    A_ENVIAR = (PENDENTE, REPROVADA)
    ABERTOS = (PENDENTE, REPROVADA, EM_ANALISE)

    colaborador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='evidencias')
    setor = models.ForeignKey('users.Sector', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    sistema = models.CharField(max_length=60)
    semana = models.DateField('Segunda-feira da semana', db_index=True)
    prazo = models.DateField()
    status = models.CharField(max_length=12, choices=STATUS, default=PENDENTE, db_index=True)
    motivo = models.CharField(max_length=500, blank=True)
    # Quem reprovou: é com quem a pessoa conversa no chat.
    gestor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='+')
    avaliado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    avaliado_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-semana', 'id']
        verbose_name = 'Evidência pedida'
        constraints = [models.UniqueConstraint(fields=['colaborador', 'semana', 'sistema'],
                                               name='evidencia_unica_na_semana')]

    def __str__(self):
        return f'{self.sistema} · {self.semana:%d/%m/%Y}'

    @property
    def ultimo_envio(self):
        return self.envios.order_by('-pk').first()

    @property
    def atrasado(self):
        return self.status in self.A_ENVIAR and self.prazo < timezone.localdate()

    @property
    def pode_enviar(self):
        return self.status in self.ABERTOS

    @property
    def chat_existe(self):
        return bool(self.gestor_id) or self.mensagens.exists()

    @property
    def chat_aberto(self):
        return self.status in self.ABERTOS and self.chat_existe


class Envio(models.Model):
    """Um print mandado. Os anteriores ficam no histórico."""

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name='envios')
    arquivo = models.FileField(upload_to=caminho_do_print, storage=armazenamento, max_length=200)
    tipo = models.CharField(max_length=20)
    sha256 = models.CharField(max_length=64, db_index=True)
    observacao = models.CharField(max_length=500, blank=True)
    enviado_em = models.DateTimeField(auto_now_add=True)
    decisao = models.CharField(max_length=12, choices=Pedido.STATUS, blank=True)
    motivo = models.CharField(max_length=500, blank=True)
    avaliado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    avaliado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-pk']


class Mensagem(models.Model):
    """Conversa do gestor com a pessoa; abre na reprovação."""

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name='mensagens')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    texto = models.CharField(max_length=2000)
    criado_em = models.DateTimeField(auto_now_add=True)
    lida_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['pk']
