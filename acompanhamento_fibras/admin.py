from django.contrib import admin

from .models import ConfiguracaoAcompanhamento, ObservacaoFibra, TratativaFibra


@admin.register(ConfiguracaoAcompanhamento)
class ConfiguracaoAcompanhamentoAdmin(admin.ModelAdmin):
    list_display = ('liberado_gerentes', 'alterado_por', 'alterado_em')


@admin.register(TratativaFibra)
class TratativaFibraAdmin(admin.ModelAdmin):
    list_display = ('fibra', 'chat', 'aberto_por', 'criado_em')
    raw_id_fields = ('fibra', 'chat', 'aberto_por')


@admin.register(ObservacaoFibra)
class ObservacaoFibraAdmin(admin.ModelAdmin):
    list_display = ('fibra', 'autor', 'criado_em')
    raw_id_fields = ('fibra', 'autor')
