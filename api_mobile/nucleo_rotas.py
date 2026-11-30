"""Rotas novas do núcleo do app (chamados, comunicados, perfil, reconhecimento).

Entra em api_mobile/urls.py com UMA linha: ``path('n/', include('api_mobile.nucleo_rotas'))``.
Ficam em /api/mobile/v1/n/…
"""
from django.urls import include, path

urlpatterns = [
    path('chamados/', include('api_mobile.nucleo_chamados')),
    path('comunicados/', include('api_mobile.nucleo_comunicados')),
    path('busca/', include('api_mobile.nucleo_busca')),
    path('', include('api_mobile.nucleo_perfil')),
]
