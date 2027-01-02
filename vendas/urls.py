from django.urls import path

from . import contestacao_vivogo, views, views_acessos, views_bundles, views_clientes, views_d1, views_layout, views_orcamentos, views_painel

app_name = 'vendas'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('organizar/', views_layout.organizar, name='organizar'),   # o que a abertura mostra para quem está abaixo
    path('nova/', views.venda_create, name='venda_create'),
    path('orcamentos/', views_orcamentos.orcamentos, name='orcamentos'),
    path('orcamentos/<int:pk>/reenviar/', views_orcamentos.orcamento_reenviar, name='orcamento_reenviar'),
    path('exportar/', views.venda_export, name='venda_export'),
    path('cliente/', views.cliente_historico, name='cliente_historico'),
    path('precos/', views.precos, name='precos'),
    path('precos/buscar/', views.precos_buscar, name='precos_buscar'),
    path('precos/<int:pk>/tabela/', views.precos_tabela, name='precos_tabela'),
    path('precos/<int:pk>/atualizacoes/', views.precos_atualizacoes, name='precos_atualizacoes'),
    path('precos/importar/', views.precos_import, name='precos_import'),
    path('precos/importar/email/', views.precos_email, name='precos_email'),
    path('precos/novo/', views.precos_create, name='precos_create'),
    path('<int:pk>/', views.venda_detail, name='venda_detail'),
    path('<int:pk>/editar/', views.venda_editar, name='venda_editar'),
    path('<int:pk>/excluir/', views.venda_excluir, name='venda_excluir'),
    path('historico/', views.historico, name='historico'),

    # SLV — consultas da tela de venda e parametrização.
    path('api/cliente/', views.api_cliente, name='api_cliente'),
    path('api/cliente/salvar/', views.api_cliente_salvar, name='api_cliente_salvar'),
    path('api/cnpj/', views.api_cnpj, name='api_cnpj'),
    path('api/renova/', views.api_renova, name='api_renova'),
    path('api/planos/', views.api_planos, name='api_planos'),
    path('clientes/', views_clientes.clientes, name='clientes'),
    path('clientes/sincronizar/', views_clientes.clientes_sincronizar, name='clientes_sincronizar'),
    path('clientes/<str:cpf>/', views_clientes.cliente_detalhe, name='cliente_detalhe'),
    path('acessos/', views_acessos.acessos, name='acessos'),
    path('parametros/', views.parametros, name='parametros'),
    path('parametros/plano/', views.parametros_plano, name='parametros_plano'),
    path('parametros/vivo-mais/', views.parametros_vivo_mais, name='parametros_vivo_mais'),
    path('parametros/serial/', views.parametros_serial, name='parametros_serial'),
    path('parametros/adicional/', views.parametros_adicional, name='parametros_adicional'),
    path('parametros/fora-do-portfolio/', views.parametros_fora, name='parametros_fora'),
    path('api/planos-fora/', views.api_planos_fora, name='api_planos_fora'),

    # Bundles (14/12/2026): a campanha do fabricante, conferida pelo SUPERADMIN, vira sugestão na venda.
    path('bundles/', views_bundles.lista, name='bundles'),
    path('bundles/importar/', views_bundles.importar, name='bundle_importar'),
    path('bundles/produtos/', views_bundles.produtos, name='bundle_produtos'),
    path('bundles/<int:pk>/', views_bundles.conferir, name='bundle_conferir'),
    path('bundles/<int:pk>/salvar/', views_bundles.salvar, name='bundle_salvar'),
    path('bundles/<int:pk>/religar/', views_bundles.religar, name='bundle_religar'),
    path('bundles/<int:pk>/excluir/', views_bundles.excluir, name='bundle_excluir'),
    path('api/bundles/', views_bundles.sugestoes, name='api_bundles'),

    # O resultado de quem olha (CN, loja, carteira ou rede) com o detalhado por CN.
    path('resultado/', views_painel.resultado, name='resultado'),
    # Painel Diário (D0, espelho do Power BI) e Parciais (D0, espelho do parciais.redeconfianca.com.br).
    path('painel/', views_painel.painel, name='painel'),
    path('painel/contestar/', contestacao_vivogo.contestar, name='painel_contestar'),
    path('painel/<slug:pagina>/', views_painel.painel, name='painel_pagina'),
    path('parciais/', views_painel.parciais, name='parciais'),
    path('parciais/<slug:pagina>/', views_painel.parciais, name='parciais_pagina'),

    # Auditoria D-1 das vendas do portal (gestor de D-1 / SUPERADMIN) e o que o vendedor vê dela.
    path('d1/', views_d1.esteira, name='d1'),
    path('d1/minhas/', views_d1.minhas, name='d1_minhas'),
    path('d1/api/opcoes/', views_d1.api_opcoes, name='d1_api_opcoes'),
    path('d1/api/dias/', views_d1.api_dias, name='d1_api_dias'),
    path('d1/api/vendas/', views_d1.api_vendas, name='d1_api_vendas'),
    path('d1/api/contestacoes/', views_d1.api_contestacoes, name='d1_api_contestacoes'),
    path('d1/api/busca/', views_d1.api_busca, name='d1_api_busca'),
    path('d1/api/venda/<int:pk>/', views_d1.api_venda, name='d1_api_venda'),
    path('d1/api/venda/<int:pk>/verificar/', views_d1.api_verificar, name='d1_api_verificar'),
    path('d1/api/venda/<int:pk>/reabrir/', views_d1.api_reabrir, name='d1_api_reabrir'),
    path('d1/api/contestacao/<int:pk>/decidir/', views_d1.api_decidir, name='d1_api_decidir'),
]
