"""Advertências: a solicitação do gestor, o documento assinado e o histórico, num lugar só (08/12/2026).

Antes o pedido chegava por WhatsApp e o registro ficava numa planilha fora do portal. Agora:

1. o gestor abre o chamado na categoria "Relações Trabalhistas - Aplicação de Medidas
   Disciplinares" (colaborador, motivo, data prevista de aplicação);
2. o DP responde no chamado com o documento para assinatura;
3. o gestor anexa no mesmo chamado o documento assinado.

Cada chamado dessa categoria que fala em advertência vira uma ``Advertencia`` aqui (os antigos
são trazidos na primeira vez que o módulo abre; os novos, na hora em que o chamado é aberto) e
o status anda sozinho com os anexos do chamado. O SUPERADMIN e os gestores que ele escolher
(``GestorAdvertencias``) veem tudo e também lançam direto pelo módulo.

Nome, loja e filial vêm do cadastro do colaborador (aba Usuários); o nome digitado no chamado
fica guardado só para quando a pessoa não é encontrada no cadastro.
"""
import os

from django.conf import settings
from django.db import models
from django.utils import timezone

from tickets.models import get_media_storage


class GestorAdvertencias(models.Model):
    """Quem o SUPERADMIN liberou para ver e lançar advertências (DP, área comercial)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='gestor_advertencias', verbose_name='Pessoa')
    observacao = models.CharField(max_length=200, blank=True, verbose_name='Motivo')
    liberado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name='Liberado por')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Gestor de advertências'
        verbose_name_plural = 'Gestores de advertências'
        ordering = ['user__first_name', 'user__last_name']

    def __str__(self):
        return f'{self.user} — advertências'


def _upload(instance, filename):
    agora = timezone.now()
    return f'advertencias/{agora:%Y/%m}/{os.path.basename(filename)}'


class Advertencia(models.Model):
    SOLICITADA = 'SOLICITADA'
    DOCUMENTO_ENVIADO = 'DOCUMENTO_ENVIADO'
    ASSINADA = 'ASSINADA'
    CANCELADA = 'CANCELADA'
    STATUS = [
        (SOLICITADA, 'Solicitada'),
        (DOCUMENTO_ENVIADO, 'Documento enviado'),
        (ASSINADA, 'Assinada'),
        (CANCELADA, 'Não aplicada'),
    ]
    # Ordem do fluxo: o status que vem dos anexos do chamado só anda para a frente.
    ORDEM = {SOLICITADA: 1, DOCUMENTO_ENVIADO: 2, ASSINADA: 3}

    FALTA = 'FALTA'
    ATRASO = 'ATRASO'
    INSUBORDINACAO = 'INSUBORDINACAO'
    DESIDIA = 'DESIDIA'
    NORMA = 'NORMA'
    OUTRO = 'OUTRO'
    MOTIVOS = [
        (FALTA, 'Falta injustificada'),
        (ATRASO, 'Atraso'),
        (INSUBORDINACAO, 'Insubordinação'),
        (DESIDIA, 'Desídia (negligência no trabalho)'),
        (NORMA, 'Violação de norma interna'),
        (OUTRO, 'Outro'),
    ]

    ticket = models.OneToOneField('tickets.Ticket', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='advertencia', verbose_name='Chamado')
    colaborador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='advertencias_recebidas', verbose_name='Colaborador')
    # O nome como veio no chamado — vale só enquanto a pessoa não foi ligada ao cadastro.
    colaborador_nome = models.CharField(max_length=200, blank=True, verbose_name='Nome informado')
    loja_informada = models.CharField(max_length=200, blank=True, verbose_name='Loja informada')
    motivo = models.CharField(max_length=20, choices=MOTIVOS, default=OUTRO, verbose_name='Motivo')
    motivo_outro = models.CharField(max_length=255, blank=True, verbose_name='Qual motivo')
    relato = models.TextField(blank=True, verbose_name='Relato')
    data_ocorrencia = models.DateField(null=True, blank=True, verbose_name='Data da ocorrência')
    data_prevista = models.DateField(null=True, blank=True, verbose_name='Data prevista de aplicação')
    verbal_anterior = models.BooleanField(default=False, verbose_name='Teve advertência verbal antes')
    verbal_data = models.DateField(null=True, blank=True, verbose_name='Data da advertência verbal')
    verbal_obs = models.CharField(max_length=255, blank=True, verbose_name='Sobre a advertência verbal')
    status = models.CharField(max_length=20, choices=STATUS, default=SOLICITADA, db_index=True,
                              verbose_name='Status')
    observacao = models.TextField(blank=True, verbose_name='Observação do DP')

    # Documento para assinatura (DP) e documento assinado (gestor). Com chamado, são anexos dele;
    # sem chamado (lançado direto no módulo), o arquivo fica aqui.
    documento_anexo = models.ForeignKey('tickets.TicketAttachment', on_delete=models.SET_NULL, null=True,
                                        blank=True, related_name='+', verbose_name='Documento (anexo do chamado)')
    documento_arquivo = models.FileField(upload_to=_upload, storage=get_media_storage(), blank=True,
                                         verbose_name='Documento para assinatura')
    assinado_anexo = models.ForeignKey('tickets.TicketAttachment', on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+', verbose_name='Assinado (anexo do chamado)')
    assinado_arquivo = models.FileField(upload_to=_upload, storage=get_media_storage(), blank=True,
                                        verbose_name='Documento assinado')

    solicitante = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='advertencias_solicitadas', verbose_name='Solicitada por')
    solicitada_em = models.DateTimeField(default=timezone.now, db_index=True, verbose_name='Solicitada em')
    origem = models.CharField(max_length=10, default='CHAMADO',
                              choices=[('CHAMADO', 'Chamado'), ('MODULO', 'Lançada no módulo')])
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Advertência'
        verbose_name_plural = 'Advertências'
        ordering = ['-solicitada_em', '-id']

    def __str__(self):
        return f'Advertência {self.pk} — {self.nome}'

    # --- O que vem do cadastro (aba Usuários) ---
    @property
    def nome(self):
        if self.colaborador_id:
            return self.colaborador.get_full_name() or self.colaborador.email
        return self.colaborador_nome or 'Colaborador não identificado'

    @property
    def loja(self):
        if self.colaborador_id and self.colaborador.sector_id:
            return self.colaborador.sector.name
        return self.loja_informada

    @property
    def filial(self):
        return (self.colaborador.branch_cnpj or '') if self.colaborador_id else ''

    @property
    def motivo_texto(self):
        if self.motivo == self.OUTRO:
            return self.motivo_outro or 'Outro'
        return self.get_motivo_display()

    # --- Arquivos (anexo do chamado ou arquivo próprio) ---
    @staticmethod
    def _arquivo(anexo, arquivo):
        if anexo is not None:
            return anexo.file.url, anexo.original_filename
        if arquivo:
            return arquivo.url, os.path.basename(arquivo.name)
        return '', ''

    @property
    def documento(self):
        return self._arquivo(self.documento_anexo, self.documento_arquivo)

    @property
    def assinado(self):
        return self._arquivo(self.assinado_anexo, self.assinado_arquivo)

    @property
    def tem_assinado(self):
        return bool(self.assinado_anexo_id or self.assinado_arquivo)

    @property
    def tem_documento(self):
        return bool(self.documento_anexo_id or self.documento_arquivo)
