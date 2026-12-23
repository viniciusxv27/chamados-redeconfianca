from django.urls import path

from . import views, views_conhecimento as vc, views_robo as vr

app_name = 'assistente'

urlpatterns = [
    path('', views.chat, name='chat'),
    path('conectar/', views.conectar, name='conectar'),
    path('desconectar/', views.desconectar, name='desconectar'),
    path('testar/', views.testar, name='testar'),
    path('empresa/salvar/', views.empresa_salvar, name='empresa_salvar'),
    path('empresa/remover/', views.empresa_remover, name='empresa_remover'),
    path('empresa/testar/', views.empresa_testar, name='empresa_testar'),
    path('enviar/', views.enviar, name='enviar'),
    path('limpar/', views.limpar, name='limpar'),
    path('anexos/', views.anexar, name='anexar'),
    path('anexos/<int:pk>/', views.anexo, name='anexo'),
    path('anexos/<int:pk>/remover/', views.anexo_remover, name='anexo_remover'),
    path('perguntar/', views.perguntar, name='perguntar'),
    path('colaborador/estado/', views.colaborador_estado, name='colaborador_estado'),
    path('colaborador/perguntar/', views.colaborador_perguntar, name='colaborador_perguntar'),
    path('documentos/', views.documentos, name='documentos'),
    path('documentos/<int:pk>/', views.documento, name='documento'),
    path('documentos/<int:pk>/baixar/<str:formato>/', views.documento_baixar, name='documento_baixar'),
    path('documentos/<int:pk>/excluir/', views.documento_excluir, name='documento_excluir'),
    # Conhecimento da Rede (Confi.IA): painel da gestão, ficha e conferência no Vivo Ligado
    path('conhecimento/', vc.painel, name='conhecimento'),
    path('conhecimento/fichas/nova/', vc.ficha_salvar, name='conhecimento_nova'),
    path('conhecimento/fichas/publicar/', vc.publicar_lote, name='conhecimento_publicar_lote'),
    path('conhecimento/fichas/<int:pk>/', vc.ficha, name='conhecimento_ficha'),
    path('conhecimento/fichas/<int:pk>/salvar/', vc.ficha_salvar, name='conhecimento_salvar'),
    path('conhecimento/fichas/<int:pk>/acao/', vc.ficha_acao, name='conhecimento_acao'),
    path('conhecimento/documentos/<int:pk>/', vc.documento, name='conhecimento_documento'),
    path('conhecimento/documentos/<int:pk>/busca/', vc.documento_na_busca, name='conhecimento_documento_busca'),
    path('conhecimento/importar/', vc.importar, name='conhecimento_importar'),
    path('conhecimento/acessos/', vc.acessos, name='conhecimento_acessos'),
    # Robô do Conteúdos Vivo e do Trade Marketing, e o feed de novidades (21/12/2026)
    path('conhecimento/configuracoes/', vr.configuracoes, name='conhecimento_config'),
    path('conhecimento/configuracoes/situacao/', vr.configuracoes_situacao, name='conhecimento_config_situacao'),
    path('novidades/', vr.novidades, name='novidades'),
    path('novidades/trade-marketing/', vr.trade_marketing, name='trade_marketing'),
    path('novidades/<int:pk>/', vr.novidade, name='novidade'),
    path('novidades/<int:pk>/imagem/', vr.novidade_imagem, name='novidade_imagem'),
    path('novidades/banner/<int:pk>/imagem/', vr.novidade_banner, name='novidade_banner'),
    path('novidades/conteudo/<int:pk>/', vr.conteudo, name='conteudo'),
    path('novidades/conteudo/<int:pk>/olho/', vr.conteudo_olho, name='conteudo_olho'),
    path('novidades/conteudo/<int:pk>/capa/', vr.conteudo_capa, name='conteudo_capa'),
    path('novidades/conteudo/<int:pk>/midia/<str:sha>/', vr.conteudo_midia, name='conteudo_midia'),
    path('novidades/conteudo/<int:pk>/arquivo/<str:sha>/', vr.conteudo_arquivo, name='conteudo_arquivo'),
]
