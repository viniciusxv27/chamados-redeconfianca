from django.contrib import admin

from .models import (AcompanhamentoOrcamento, BaseMailing, ContatoMailing, EventoAcompanhamento, GestorOrcamentos,
                     LiberacaoOrcamentos)


@admin.register(BaseMailing)
class BaseMailingAdmin(admin.ModelAdmin):
    list_display = ('nome', 'loja', 'status', 'importados', 'duplicados', 'invalidos', 'criado_em')
    list_filter = ('status', 'loja')
    exclude = ('linhas',)


@admin.register(ContatoMailing)
class ContatoMailingAdmin(admin.ModelAdmin):
    list_display = ('nome', 'numero', 'loja', 'status', 'trabalhado_por', 'trabalhado_em')
    list_filter = ('status', 'loja')
    search_fields = ('nome', 'numero')


admin.site.register(GestorOrcamentos)
admin.site.register(LiberacaoOrcamentos)


@admin.register(AcompanhamentoOrcamento)
class AcompanhamentoOrcamentoAdmin(admin.ModelAdmin):
    list_display = ('orcamento', 'status', 'retorno_em', 'atualizado_por', 'atualizado_em')
    list_filter = ('status',)
    raw_id_fields = ('orcamento', 'atualizado_por')


@admin.register(EventoAcompanhamento)
class EventoAcompanhamentoAdmin(admin.ModelAdmin):
    list_display = ('acompanhamento', 'status_de', 'status_para', 'retorno_para', 'autor_nome', 'criado_em')
    raw_id_fields = ('acompanhamento', 'autor')
