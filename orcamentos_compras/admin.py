from django.contrib import admin

from .models import (AcessoCompras, AnalisePreco, AnexoPedido, ConfigCompras, Observacao, OpcaoOrcamento, PedidoCompra,
                     RespostaCompra, Voto)


class OpcaoInline(admin.TabularInline):
    model = OpcaoOrcamento
    extra = 0


class AnexoPedidoInline(admin.TabularInline):
    model = AnexoPedido
    extra = 0


@admin.register(PedidoCompra)
class PedidoCompraAdmin(admin.ModelAdmin):
    list_display = ('id', 'titulo', 'prioridade', 'status', 'criado_por', 'criado_em')
    list_filter = ('status', 'prioridade')
    search_fields = ('titulo', 'descricao')
    inlines = [AnexoPedidoInline, OpcaoInline]


admin.site.register(AcessoCompras)
admin.site.register(ConfigCompras)
admin.site.register(Voto)
admin.site.register(Observacao)


@admin.register(RespostaCompra)
class RespostaCompraAdmin(admin.ModelAdmin):
    """Só leitura: é o rastro de quem respondeu."""
    list_display = ('pedido', 'nome', 'tipo', 'resposta', 'fornecedor', 'origem', 'em')
    list_filter = ('tipo', 'resposta', 'origem')
    search_fields = ('nome', 'fornecedor', 'pedido__titulo')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(AnalisePreco)
class AnalisePrecoAdmin(admin.ModelAdmin):
    list_display = ('id', 'modo', 'item', 'pedido', 'criado_por', 'criado_em')
    list_filter = ('modo',)
    search_fields = ('item', 'detalhes')
    raw_id_fields = ('pedido', 'criado_por')
