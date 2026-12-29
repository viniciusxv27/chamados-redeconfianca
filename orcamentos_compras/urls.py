from django.urls import path

from . import views

app_name = 'orcamentos_compras'

urlpatterns = [
    path('', views.lista, name='lista'),
    path('novo/', views.novo, name='novo'),
    path('<int:pk>/', views.detalhe, name='detalhe'),
    path('<int:pk>/acao/', views.acao, name='acao'),
    path('<int:pk>/pdf/', views.pdf, name='pdf'),
    path('<int:pk>/responder/', views.responder, name='responder'),
    path('configuracoes/', views.configuracoes, name='configuracoes'),
    path('analise-precos/', views.analise_precos, name='analise_precos'),
    path('analise-precos/estimar/', views.estimar_preco, name='estimar_preco'),
    path('analise-precos/<int:pk>/', views.analise, name='analise'),
    path('analise-precos/<int:pk>/compras-anteriores/', views.compras_anteriores, name='compras_anteriores'),
    path('<int:pk>/analisar/', views.analisar_pedido, name='analisar_pedido'),
]
