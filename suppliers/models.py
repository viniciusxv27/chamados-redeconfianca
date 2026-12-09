from django.db import models
from django.conf import settings
from django.utils import timezone

from .documento import formatar_documento, problema_do_documento, so_digitos, tipo_documento


class Supplier(models.Model):
    """Model para fornecedores"""
    
    name = models.CharField(
        max_length=200,
        verbose_name="Nome",
        help_text="Nome da empresa fornecedora"
    )
    # CPF ou CNPJ (09/12/2026): o campo continua "cnpj" no banco, mas aceita os dois e guarda só os
    # dígitos (as telas formatam). Deixou de ser único: documento repetido em outro fornecedor ativo
    # só entra com a confirmação de quem lança (suppliers.views._repetidos).
    cnpj = models.CharField(
        max_length=18,
        db_index=True,
        verbose_name="CPF/CNPJ",
        help_text="CPF (11 dígitos) ou CNPJ (14 dígitos); guardado só com os dígitos"
    )
    contact = models.CharField(
        max_length=200,
        verbose_name="Contato",
        help_text="Nome da pessoa de contato ou telefone/email"
    )
    area_of_operation = models.CharField(
        max_length=300,
        verbose_name="Onde atua",
        help_text="Área de atuação da empresa"
    )
    services = models.TextField(
        verbose_name="Descrição",
        help_text="Descrição dos serviços/produtos oferecidos"
    )
    # Categoria (25/11/2026): como a do gasto nos cartões — escolhe uma das que já existem ou cria nova.
    categoria = models.CharField(max_length=120, blank=True, default='', db_default='', db_index=True,
                                 verbose_name='Categoria')
    
    # Condições comerciais (11/11/2026) — nenhuma é obrigatória.
    preco = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Preço (R$)')
    # Preço sob consulta (25/11/2026): muito fornecedor cobra pelo serviço pedido, então não há valor fixo.
    # ``preco_referencia`` diz a que o preço se refere ("por visita técnica") ou o que pedir na consulta.
    preco_sob_consulta = models.BooleanField(default=False, db_default=False, verbose_name='Preço sob consulta')
    preco_referencia = models.CharField(max_length=200, blank=True, default='', db_default='',
                                        verbose_name='Preço referente a')
    frete = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Frete (R$)')
    tempo_entrega = models.CharField(max_length=120, blank=True, default='', db_default='',
                                     verbose_name='Tempo de entrega', help_text='Ex.: 5 dias úteis')

    # Campos adicionais para controle
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_suppliers',
        verbose_name="Criado por"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(
        default=True,
        verbose_name="Ativo"
    )
    
    class Meta:
        verbose_name = "Fornecedor"
        verbose_name_plural = "Fornecedores"
        ordering = ['name']
    
    def __str__(self):
        return self.name

    @property
    def preco_resumo(self):
        """Como o preço aparece nas telas: "R$ 150,00 · por visita", "Sob consulta · instalação" ou ""."""
        if self.preco_sob_consulta:
            base = 'Sob consulta'
        elif self.preco is not None:
            base = 'R$ ' + f'{self.preco:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
        else:
            return ''
        return f'{base} · {self.preco_referencia}' if self.preco_referencia else base
    
    @classmethod
    def from_db(cls, db, field_names, values):
        inst = super().from_db(db, field_names, values)
        inst._documento_original = so_digitos(inst.__dict__.get('cnpj'))
        return inst

    @property
    def documento_formatado(self):
        return formatar_documento(self.cnpj)

    @property
    def tipo_documento(self):
        """'CPF' ou 'CNPJ' ('' para documento antigo fora do padrão)."""
        return tipo_documento(self.cnpj)

    @property
    def documento_gravado(self):
        """Dígitos do documento como estão no banco ('' para fornecedor novo)."""
        return '' if self._state.adding else getattr(self, '_documento_original', '')

    @property
    def documento_mudou(self):
        """Fornecedor novo ou documento diferente do que está gravado."""
        return self._state.adding or so_digitos(self.cnpj) != getattr(self, '_documento_original', None)

    def clean(self):
        """CPF ou CNPJ: 11 ou 14 dígitos, com dígitos verificadores; grava só os dígitos.

        Os dígitos verificadores só são cobrados de documento novo ou trocado: os antigos que não
        conferem (ex.: 00.000.000/0000-00, lançados quando o campo era único) continuam salvando.
        """
        from django.core.exceptions import ValidationError

        digitos = so_digitos(self.cnpj)
        if not digitos:
            return  # o "campo obrigatório" já vem do clean_fields
        if len(digitos) not in (11, 14) or self.documento_mudou:
            problema = problema_do_documento(digitos)
            if problema:
                raise ValidationError({'cnpj': problema})
        self.cnpj = digitos

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
        self._documento_original = so_digitos(self.cnpj)


class ItemFornecedor(models.Model):
    """Item que o fornecedor vende (09/12/2026). Preço e observação são opcionais.

    O preço/categoria do fornecedor continuam valendo como condição geral; o preço do item, quando
    existe, é o daquele item.
    """
    fornecedor = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name='itens',
                                   verbose_name='Fornecedor')
    nome = models.CharField(max_length=150, verbose_name='Item')
    preco = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='Preço (R$)')
    observacao = models.CharField(max_length=200, blank=True, default='', db_default='', verbose_name='Observação')
    ordem = models.PositiveSmallIntegerField(default=0, db_default=0)

    class Meta:
        verbose_name = 'Item do fornecedor'
        verbose_name_plural = 'Itens do fornecedor'
        ordering = ['ordem', 'id']

    def __str__(self):
        return self.nome

    @property
    def preco_br(self):
        if self.preco is None:
            return ''
        return 'R$ ' + f'{self.preco:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
