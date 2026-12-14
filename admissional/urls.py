from django.urls import path

from . import views

# Incluído em users/urls.py como manage/admissional/ (→ /users/manage/admissional/...).
urlpatterns = [
    path('categorias/<str:tipo>/', views.categorias_lista_view, name='admissional_categorias'),
    path('categorias/<str:tipo>/renomear/', views.categoria_renomear_view, name='admissional_categoria_renomear'),
    path('categorias/<str:tipo>/excluir/', views.categoria_excluir_view, name='admissional_categoria_excluir'),
    path('guia/<int:user_id>/', views.guia_view, name='admissional_guia'),
    path('guia/pdf/<int:guia_id>/', views.guia_pdf_view, name='admissional_guia_pdf'),
    path('clinicas/', views.clinicas_view, name='admissional_clinicas'),
]
