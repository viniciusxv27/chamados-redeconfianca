from django.contrib import admin

from .models import Advertencia, AdvertenciaExcluida, GestorAdvertencias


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


@admin.register(AdvertenciaExcluida)
class AdvertenciaExcluidaAdmin(admin.ModelAdmin):
    list_display = ('advertencia_id', 'colaborador_nome', 'ticket_id', 'excluida_por', 'excluida_em')
    search_fields = ('colaborador_nome', 'motivo')
    readonly_fields = [f.name for f in AdvertenciaExcluida._meta.fields]

    def has_add_permission(self, request):
        return False
