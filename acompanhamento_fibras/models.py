"""Acompanhamento de Fibras (01/12/2026).

Uma vitrine de /fibras/ para as lojas: o Kanban das vendas de fibra com o status
de cada uma, só para olhar. De saída só o SUPERADMIN entra; um botão libera para
os gerentes (usuário Padrão com "Gerente" no cargo), e cada gerente vê só as
fibras da loja dele. Quem vê pode "Tratar Fibra": abre um suporte "SUPORTE FIXA"
para a Ilha, que cai em /projects/support/admin/template/.
"""
from django.conf import settings
from django.db import models


class ConfiguracaoAcompanhamento(models.Model):
    """Uma linha só: se os gerentes já enxergam o módulo."""

    liberado_gerentes = models.BooleanField(
        'Liberado para os gerentes', default=False, db_default=False,
        help_text='Gerentes (usuário Padrão com "Gerente" no cargo) veem as fibras da loja deles.')
    alterado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    alterado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Configuração do Acompanhamento de Fibras'
        verbose_name_plural = 'Configuração do Acompanhamento de Fibras'

    def __str__(self):
        return 'Liberado para os gerentes' if self.liberado_gerentes else 'Só SUPERADMIN'

    @classmethod
    def atual(cls):
        obj = cls.objects.order_by('id').first()
        return obj or cls.objects.create()


class TratativaFibra(models.Model):
    """Um suporte aberto por "Tratar Fibra": liga a venda ao chamado do Suporte."""

    fibra = models.ForeignKey('fibras.Fibra', on_delete=models.CASCADE, related_name='tratativas_suporte')
    chat = models.ForeignKey('projects.SupportChat', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='tratativas_fibra')
    aberto_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name='tratativas_fibra')
    descricao = models.TextField('O que precisa ser tratado', blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Tratativa de fibra'
        verbose_name_plural = 'Tratativas de fibra'
        ordering = ['-criado_em']

    def __str__(self):
        return f'Venda {self.fibra.numero_da_venda} → {self.chat.protocol if self.chat else "sem chat"}'


class ObservacaoFibra(models.Model):
    """O que a loja anota na ficha da venda (23/12/2026: "um campo no detalhado da fibra, para a pessoa escrever
    uma observação e conseguir salvar"). Uma linha por anotação: quem escreve depois não apaga a de antes."""

    LIMITE = 2000

    fibra = models.ForeignKey('fibras.Fibra', on_delete=models.CASCADE, related_name='observacoes_acompanhamento')
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                              related_name='observacoes_fibra')
    texto = models.TextField('Observação')
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Observação de fibra'
        verbose_name_plural = 'Observações de fibra'
        ordering = ['-criado_em', '-id']

    def __str__(self):
        return f'Venda {self.fibra.numero_da_venda}: {self.texto[:40]}'
