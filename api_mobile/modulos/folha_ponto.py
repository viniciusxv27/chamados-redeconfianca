"""Módulo folha_ponto no app — em construção (o agente do módulo substitui este arquivo inteiro)."""
from django.urls import path  # noqa: F401


def pode_entrar(user):
    return False  # trocar pela regra de entrada do próprio app web


MODULO = {'rotulo': 'folha_ponto', 'descricao': '', 'icone': 'apps-outline', 'cor': '#6B7280', 'pode_entrar': pode_entrar}

urlpatterns = []
