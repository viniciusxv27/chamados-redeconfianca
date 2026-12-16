from django.contrib import admin

from .models import Contato, GestorContatos, SetorContato

admin.site.register(SetorContato)
admin.site.register(GestorContatos)


@admin.register(Contato)
class ContatoAdmin(admin.ModelAdmin):
    list_display = ('nome', 'cargo', 'setor', 'supervisor', 'atualizado_em')
    list_filter = ('setor', 'supervisor')
    search_fields = ('nome', 'cargo', 'responsabilidades')
    raw_id_fields = ('user', 'atualizado_por')
