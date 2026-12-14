from django.contrib import admin

from .models import AcessoCompras, ConfigCompras, Observacao, OpcaoOrcamento, PedidoCompra, Voto


class OpcaoInline(admin.TabularInline):
    model = OpcaoOrcamento
    extra = 0


@admin.register(PedidoCompra)
class PedidoCompraAdmin(admin.ModelAdmin):
    list_display = ('id', 'titulo', 'prioridade', 'status', 'criado_por', 'criado_em')
    list_filter = ('status', 'prioridade')
    search_fields = ('titulo', 'descricao')
    inlines = [OpcaoInline]


admin.site.register(AcessoCompras)
admin.site.register(ConfigCompras)
admin.site.register(Voto)
admin.site.register(Observacao)
