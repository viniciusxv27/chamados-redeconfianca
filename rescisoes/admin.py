from django.contrib import admin

from .models import AcessoRescisoes, ConfigRescisoes, Documento, Evento, Rescisao


class DocumentoInline(admin.TabularInline):
    model = Documento
    extra = 0
    readonly_fields = ('enviado_por', 'enviado_em')


class EventoInline(admin.TabularInline):
    model = Evento
    extra = 0
    readonly_fields = ('autor', 'acao', 'texto', 'de_status', 'para_status', 'rodada', 'em')


@admin.register(Rescisao)
class RescisaoAdmin(admin.ModelAdmin):
    list_display = ('id', 'nome', 'filial', 'motivo', 'data_desligamento', 'status', 'pago_em')
    list_filter = ('status', 'motivo', 'tipo_aviso')
    search_fields = ('nome', 'cpf')
    raw_id_fields = ('colaborador', 'pedido_acess')
    inlines = [DocumentoInline, EventoInline]


admin.site.register(AcessoRescisoes)
admin.site.register(ConfigRescisoes)
