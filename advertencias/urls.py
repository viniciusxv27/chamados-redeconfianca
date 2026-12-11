from django.urls import path

from . import views

app_name = 'advertencias'

urlpatterns = [
    path('', views.lista, name='lista'),
    path('nova/', views.nova, name='nova'),
    path('importar/', views.importar, name='importar'),
    path('<int:pk>/', views.detalhe, name='detalhe'),
    path('<int:pk>/editar/', views.editar, name='editar'),
    path('<int:pk>/anexar/', views.anexar, name='anexar'),
    path('<int:pk>/cancelar/', views.cancelar, name='cancelar'),
    path('<int:pk>/reativar/', views.reativar, name='reativar'),
    path('<int:pk>/excluir/', views.excluir, name='excluir'),
    # Quem gere o módulo (lista mantida pelo SUPERADMIN).
    path('gestores/', views.gestores, name='gestores'),
    path('gestores/<int:pk>/remover/', views.gestor_remover, name='gestor_remover'),
]
