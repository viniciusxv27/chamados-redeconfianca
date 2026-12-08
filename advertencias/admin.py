from django.contrib import admin

from .models import Advertencia, GestorAdvertencias


@admin.register(Advertencia)
class AdvertenciaAdmin(admin.ModelAdmin):
    list_display = ('id', 'nome', 'loja', 'motivo', 'status', 'solicitada_em', 'ticket')
    list_filter = ('status', 'motivo')
    search_fields = ('colaborador_nome', 'colaborador__first_name', 'colaborador__last_name')
    raw_id_fields = ('ticket', 'colaborador', 'solicitante', 'documento_anexo', 'assinado_anexo')


@admin.register(GestorAdvertencias)
class GestorAdvertenciasAdmin(admin.ModelAdmin):
    list_display = ('user', 'liberado_por', 'criado_em')
    raw_id_fields = ('user', 'liberado_por')
