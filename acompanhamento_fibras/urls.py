from django.urls import path

from . import views

app_name = 'acompanhamento_fibras'

urlpatterns = [
    path('', views.kanban, name='kanban'),
    path('exportar/', views.exportar, name='exportar'),
    path('liberacao/', views.liberacao, name='liberacao'),
    path('<int:pk>/', views.ficha, name='ficha'),
    path('<int:pk>/tratar/', views.tratar, name='tratar'),
    path('<int:pk>/observacao/', views.observacao, name='observacao'),
]
