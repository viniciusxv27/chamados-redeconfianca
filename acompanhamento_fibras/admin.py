from django.contrib import admin

from .models import ConfiguracaoAcompanhamento, TratativaFibra


@admin.register(ConfiguracaoAcompanhamento)
class ConfiguracaoAcompanhamentoAdmin(admin.ModelAdmin):
    list_display = ('liberado_gerentes', 'alterado_por', 'alterado_em')


@admin.register(TratativaFibra)
class TratativaFibraAdmin(admin.ModelAdmin):
    list_display = ('fibra', 'chat', 'aberto_por', 'criado_em')
    raw_id_fields = ('fibra', 'chat', 'aberto_por')
