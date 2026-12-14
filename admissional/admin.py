from django.contrib import admin

from .models import ClinicaConveniada, GuiaExameAdmissional, OpcaoCadastroOculta


@admin.register(ClinicaConveniada)
class ClinicaConveniadaAdmin(admin.ModelAdmin):
    list_display = ('nome', 'cidade', 'telefone', 'ativa', 'ordem')
    list_filter = ('ativa', 'cidade')


@admin.register(GuiaExameAdmissional)
class GuiaExameAdmissionalAdmin(admin.ModelAdmin):
    list_display = ('colaborador', 'clinica_nome', 'data_comparecimento', 'hora_comparecimento', 'emitida_por', 'emitida_em')
    raw_id_fields = ('colaborador', 'emitida_por')
    readonly_fields = ('emitida_em',)


@admin.register(OpcaoCadastroOculta)
class OpcaoCadastroOcultaAdmin(admin.ModelAdmin):
    list_display = ('campo', 'nome', 'ocultada_por', 'ocultada_em')
