from django.urls import path

from . import views

app_name = 'evidencias'
urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('<int:pk>/', views.pedido, name='pedido'),
    path('<int:pk>/enviar/', views.enviar, name='enviar'),
    path('<int:pk>/avaliar/', views.avaliar, name='avaliar'),
    path('<int:pk>/dispensar/', views.dispensar, name='dispensar'),
    path('<int:pk>/mensagem/', views.mensagem, name='mensagem'),
    path('<int:pk>/mensagens/', views.mensagens, name='mensagens'),
    path('arquivo/<int:pk>/', views.arquivo, name='arquivo'),
    path('quadro/', views.quadro, name='quadro'),
    path('configuracao/', views.configuracao, name='configuracao'),
    path('sortear/', views.sortear, name='sortear'),
    path('gestores/adicionar/', views.gestor_adicionar, name='gestor_adicionar'),
    path('gestores/<int:pk>/remover/', views.gestor_remover, name='gestor_remover'),
]
