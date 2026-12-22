from django.urls import path

from . import views

app_name = 'webmail'

urlpatterns = [
    path('', views.caixa, name='caixa'),
    path('conectar/', views.conectar, name='conectar'),
    path('desconectar/', views.desconectar, name='desconectar'),
    path('trocar/', views.trocar, name='trocar'),
    path('preferencias/', views.preferencias, name='preferencias'),
    path('assinatura/', views.assinatura, name='assinatura'),
    path('anexo/', views.anexo, name='anexo'),
    path('original/', views.original, name='original'),
    path('janela/', views.janela, name='janela'),
    path('api/pastas/', views.api_pastas, name='api_pastas'),
    path('api/pastas/criar/', views.api_criar_pasta, name='api_criar_pasta'),
    path('api/pastas/renomear/', views.api_renomear_pasta, name='api_renomear_pasta'),
    path('api/pastas/apagar/', views.api_apagar_pasta, name='api_apagar_pasta'),
    path('api/pastas/mover/', views.api_mover_pasta, name='api_mover_pasta'),
    path('api/pastas/configurar/', views.api_config_pasta, name='api_config_pasta'),
    path('api/pastas/ordenar/', views.api_ordenar_pasta, name='api_ordenar_pasta'),
    path('api/regras/', views.api_regras, name='api_regras'),
    path('api/regras/salvar/', views.api_regra_salvar, name='api_regra_salvar'),
    path('api/regras/apagar/', views.api_regra_apagar, name='api_regra_apagar'),
    path('api/regras/aplicar/', views.api_regras_aplicar, name='api_regras_aplicar'),
    path('api/lista/', views.api_lista, name='api_lista'),
    path('api/busca-texto/', views.api_busca_texto, name='api_busca_texto'),
    path('api/mensagem/', views.api_mensagem, name='api_mensagem'),
    path('api/acao/', views.api_acao, name='api_acao'),
    path('api/csrf/', views.api_csrf, name='api_csrf'),
    path('api/conversa/', views.api_conversa, name='api_conversa'),
    path('api/resumo/', views.api_resumo, name='api_resumo'),
    path('api/novidades/', views.api_novidades, name='api_novidades'),
    path('api/contador/', views.api_contador, name='api_contador'),
    path('api/contatos/', views.api_contatos, name='api_contatos'),
    path('api/enviar/', views.api_enviar, name='api_enviar'),
    path('api/rascunho/', views.api_rascunho, name='api_rascunho'),
    path('api/arquivo-grande/', views.api_arquivo_grande, name='api_arquivo_grande'),
]
