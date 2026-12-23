from django.urls import path

from . import views, views_automacao, views_estoque, views_vendas

app_name = 'auditoria_sap'

urlpatterns = [
    path('', views.lista, name='lista'),
    path('painel/', views.painel, name='painel'),
    path('atualizar/', views.atualizar, name='atualizar'),
    path('linha/<int:linha_id>/', views.detalhe, name='detalhe'),
    path('linha/<int:linha_id>/marcar/', views.marcar, name='marcar'),
    path('gestores/', views.gestores, name='gestores'),
    # Estoque (23/11/2026): disponível, em trânsito, reposição, detalhado e produtos.
    path('estoque/', views_estoque.estoque, name='estoque'),
    path('estoque/unidades/', views_estoque.estoque_unidades, name='estoque_unidades'),
    path('estoque/produto/', views_estoque.estoque_produto, name='estoque_produto'),
    path('estoque/sugestoes/', views_estoque.estoque_sugestoes, name='estoque_sugestoes'),
    path('estoque/renova-historico/', views_estoque.estoque_renova_historico, name='estoque_renova_historico'),
    path('estoque/reposicao-relatorio/', views_estoque.estoque_reposicao_relatorio, name='estoque_reposicao_relatorio'),
    # Estoque LP (26/11/2026): SUPERADMIN e coordenadores; a mesma tela com os centros de LP.
    path('estoque-lp/', views_estoque.estoque_lp, name='estoque_lp'),
    path('estoque-lp/unidades/', views_estoque.estoque_lp_unidades, name='estoque_lp_unidades'),
    path('estoque-lp/produto/', views_estoque.estoque_lp_produto, name='estoque_lp_produto'),
    path('estoque-lp/sugestoes/', views_estoque.estoque_lp_sugestoes, name='estoque_lp_sugestoes'),
    # Todas as vendas (17/12/2026): a ZS103 item a item; a loja vê só a dela.
    path('vendas/', views_vendas.vendas, name='vendas'),
    path('renova/', views.renova, name='renova'),
    path('renova/<int:venda_id>/marcar/', views.renova_marcar, name='renova_marcar'),
    path('renova/configurar/', views.renova_config, name='renova_config'),
    # Automação SAP: o SUPERADMIN publica versões; o app da loja se atualiza sozinho pela API.
    path('automacao/', views_automacao.tela, name='automacao'),
    path('automacao/enviar/', views_automacao.enviar, name='automacao_enviar'),
    path('automacao/<int:versao_id>/publicar/', views_automacao.publicar, name='automacao_publicar'),
    path('automacao/<int:versao_id>/baixar/', views_automacao.baixar, name='automacao_baixar'),
    path('automacao/chave/', views_automacao.trocar_chave, name='automacao_chave'),
    path('automacao/api/versao/', views_automacao.api_versao, name='automacao_api_versao'),
    path('automacao/ponte/sessao/', views_automacao.ponte_sessao, name='automacao_ponte_sessao'),
    path('automacao/ponte/enviar/', views_automacao.ponte_enviar, name='automacao_ponte_enviar'),
    path('automacao/ponte/baixar/', views_automacao.ponte_baixar, name='automacao_ponte_baixar'),
    path('automacao/api/ponte/conferir/', views_automacao.api_ponte_conferir, name='automacao_api_ponte_conferir'),
    path('automacao/api/baixar/<str:versao>/', views_automacao.api_baixar, name='automacao_api_baixar'),
]
