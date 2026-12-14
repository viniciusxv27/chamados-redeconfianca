from django.urls import path

from . import views

app_name = 'rescisoes'

urlpatterns = [
    path('', views.painel, name='painel'),
    path('nova/', views.nova, name='nova'),
    path('colaboradores/', views.colaboradores, name='colaboradores'),
    path('configuracoes/', views.configuracoes, name='configuracoes'),
    path('<int:pk>/', views.detalhe, name='detalhe'),
    path('<int:pk>/editar/', views.editar, name='editar'),
    path('<int:pk>/acao/', views.acao, name='acao'),
    path('<int:pk>/documento/<int:doc_pk>/', views.documento, name='documento'),
]
