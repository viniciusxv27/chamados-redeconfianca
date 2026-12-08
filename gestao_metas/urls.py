from django.urls import path

from . import views

app_name = 'gestao_metas'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('abrir/', views.abrir, name='abrir'),
    path('importar/', views.importar, name='importar'),
    path('importacoes/<int:pk>/', views.importacao_ver, name='importacao'),
    path('lojas/', views.lojas, name='lojas'),
    path('acessos/', views.acessos, name='acessos'),
    path('<str:codigo>/', views.competencia, name='competencia'),
    path('<str:codigo>/salvar/', views.salvar, name='salvar'),
    path('<str:codigo>/dividir/', views.dividir, name='dividir'),
    path('<str:codigo>/preencher/', views.preencher, name='preencher'),
    path('<str:codigo>/fechar/', views.fechar, name='fechar'),
    path('<str:codigo>/excel/', views.baixar_excel, name='excel'),
    path('<str:codigo>/historico/', views.historico, name='historico'),
    path('<str:codigo>/realizado-agora/', views.realizado_agora, name='realizado_agora'),
    path('<str:codigo>/importar-power-bi/', views.importar_power_bi, name='importar_power_bi'),
    path('<str:codigo>/importar-power-bi/exportar/', views.exportar_metas_cn, name='exportar_metas_cn'),
]
