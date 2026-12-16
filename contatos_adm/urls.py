from django.urls import path

from . import views

app_name = 'contatos_adm'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('salvar/', views.salvar, name='salvar'),
    path('<int:pk>/excluir/', views.excluir, name='excluir'),
    path('ordem/', views.ordem, name='ordem'),
    path('setores/salvar/', views.setor_salvar, name='setor_salvar'),
    path('setores/ordem/', views.setor_ordem, name='setor_ordem'),
    path('setores/<int:pk>/excluir/', views.setor_excluir, name='setor_excluir'),
    path('pessoas/', views.pessoas, name='pessoas'),
    path('gestores/', views.gestor_incluir, name='gestor_incluir'),
    path('gestores/<int:pk>/remover/', views.gestor_remover, name='gestor_remover'),
]
