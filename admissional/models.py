"""Apoio ao cadastro de colaboradores (12/12/2026).

- ``OpcaoCadastroOculta``: empresa de contratação que deixou de ser sugerida nas telas
  de criação e pré-cadastro (a "categoria" excluída que não estava em nenhum cadastro;
  as que estão em uso são movidas ou limpas nos cadastros, ver ``categorias.py``).
- ``ClinicaConveniada``: as clínicas do exame admissional (Serra, Vitória, Cariacica e
  Vila Velha), editáveis por quem gere usuários.
- ``GuiaExameAdmissional``: cada guia de encaminhamento emitida (quem, quando, clínica,
  data), com a fotografia dos dados que foram para o PDF — reabrir a guia gera o mesmo
  documento mesmo que o cadastro mude depois.
"""
from django.conf import settings
from django.db import models

from .guia_word import MODELOS

class OpcaoCadastroOculta(models.Model):
    CAMPO_EMPRESA = 'EMPRESA'
    CAMPO_CARGO = 'CARGO'
    CAMPOS = [(CAMPO_EMPRESA, 'Empresa de contratação'), (CAMPO_CARGO, 'Cargo')]

    campo = models.CharField(max_length=10, choices=CAMPOS)
    chave = models.CharField(max_length=160, help_text='Nome normalizado (sem acento, minúsculo).')
    nome = models.CharField(max_length=160)
    ocultada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    ocultada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Sugestão oculta do cadastro'
        verbose_name_plural = 'Sugestões ocultas do cadastro'
        constraints = [models.UniqueConstraint(fields=['campo', 'chave'], name='admissional_oculta_unica')]

    def __str__(self):
        return f'{self.get_campo_display()}: {self.nome}'


EXAMES_PADRAO = 'Exame clínico ocupacional (ASO)'


class ClinicaConveniada(models.Model):
    nome = models.CharField(max_length=150)
    cidade = models.CharField(max_length=80, help_text='Cidade da clínica (usada para sugerir pela cidade do colaborador).')
    bairros_atendidos = models.TextField(
        blank=True, default='',
        help_text='Bairros (ou cidades vizinhas) que vão para esta clínica, um por linha ou separados por vírgula.')
    endereco = models.CharField('Endereço', max_length=255, blank=True, default='')
    telefone = models.CharField(max_length=40, blank=True, default='')
    horario = models.CharField('Horário de atendimento', max_length=150, blank=True, default='')
    exames = models.TextField('Exames solicitados (padrão)', blank=True, default=EXAMES_PADRAO,
                              help_text='Um exame por linha. Vem preenchido na guia e pode ser mudado na hora.')
    observacoes = models.TextField('Observações / texto do modelo', blank=True, default='',
                                   help_text='Orientações que saem na guia (ex.: jejum, documentos a levar).')
    # 14/12/2026: com modelo, a guia sai no Word do convênio; sem modelo, no PDF do portal.
    modelo = models.CharField('Modelo da guia', max_length=20, choices=MODELOS, blank=True, default='', db_default='')
    ativa = models.BooleanField(default=True)
    ordem = models.PositiveSmallIntegerField(default=0)
    atualizada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    atualizada_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Clínica conveniada'
        verbose_name_plural = 'Clínicas conveniadas'
        ordering = ['ordem', 'nome']

    def __str__(self):
        return f'{self.nome} ({self.cidade})'

    @property
    def incompleta(self):
        return not (self.endereco and self.telefone)


class GuiaExameAdmissional(models.Model):
    colaborador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                    related_name='guias_exame_admissional')
    clinica = models.ForeignKey(ClinicaConveniada, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='guias')
    clinica_nome = models.CharField(max_length=150)
    data_comparecimento = models.DateField()
    hora_comparecimento = models.TimeField(null=True, blank=True)
    tipo_exame = models.CharField(max_length=40, default='Admissional')
    # Tudo o que saiu na guia (colaborador, empresa, clínica, exames, orientações).
    dados = models.JSONField(default=dict)
    emitida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    emitida_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Guia de exame admissional'
        verbose_name_plural = 'Guias de exame admissional'
        ordering = ['-emitida_em']

    def __str__(self):
        return f'Guia {self.numero} — {self.dados.get("nome", "")}'

    @property
    def numero(self):
        return f'{self.emitida_em:%Y}-{self.pk:05d}' if self.pk and self.emitida_em else '—'
