from django.urls import path

from . import views

app_name = 'cartoes'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('novo/', views.cartao_create, name='cartao_create'),
    # Quem cuida dos cartões (lista mantida pelo SUPERADMIN).
    path('acessos/', views.acessos, name='acessos'),
    path('acessos/<int:pk>/remover/', views.acesso_remover, name='acesso_remover'),
    # Endpoint programático (token no header) — antes de <int:pk>/ para não colidir.
    path('api/gasto/', views.api_lancar_gasto, name='api_lancar_gasto'),
    # Uma fatura com vários cartões: cada final é conciliado no cartão dele.
    path('fatura/', views.fatura_geral, name='fatura_geral'),
    path('fatura/exportar/', views.fatura_geral_exportar, name='fatura_geral_exportar'),
    path('fatura/limpar/', views.fatura_limpar, name='fatura_limpar'),
    # Compras do Mercadinho de C$ que o gasto atende e a conversão para reais.
    path('mercadinho/resgates/', views.mercadinho_resgates, name='mercadinho_resgates'),
    path('mercadinho/taxas/', views.mercadinho_taxas, name='mercadinho_taxas'),
    path('gasto/<int:gasto_id>/itens/', views.gasto_itens, name='gasto_itens'),
    path('<int:pk>/', views.cartao_extrato, name='extrato'),
    path('<int:pk>/exportar/', views.extrato_exportar, name='extrato_exportar'),
    path('<int:pk>/ativo/', views.cartao_ativo, name='cartao_ativo'),
    path('<int:pk>/responsavel/', views.cartao_responsavel, name='cartao_responsavel'),
    path('<int:pk>/fatura/', views.fatura_conciliar, name='fatura_conciliar'),
    path('<int:pk>/fatura/exportar/', views.fatura_exportar, name='fatura_exportar'),
    path('<int:pk>/gasto/', views.gasto_create, name='gasto_create'),
    path('<int:pk>/gasto/analisar/', views.gasto_analyze, name='gasto_analyze'),
]
