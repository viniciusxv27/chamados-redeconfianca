from django.urls import path

from . import views

app_name = 'orcamentos_compras'

urlpatterns = [
    path('', views.lista, name='lista'),
    path('novo/', views.novo, name='novo'),
    path('<int:pk>/', views.detalhe, name='detalhe'),
    path('<int:pk>/acao/', views.acao, name='acao'),
    path('configuracoes/', views.configuracoes, name='configuracoes'),
]
