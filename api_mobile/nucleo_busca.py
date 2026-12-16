"""Busca global do app — a mesma do menu superior do portal (core/busca.py, /busca-global/).

Chama ``core.busca.busca_global`` com a pessoa do token: os grupos (Chamados, Comunicados,
Facilitador e — para quem gerencia usuários — Pessoas) e a regra de visibilidade de cada um são os
do portal. Aqui só se acrescenta, por item, o ícone do app e a tela nativa (``rota_app``) quando a
URL da web não é mapeada pelo ``abrirLink`` do app. Os módulos (menu) o app filtra na própria lista
de módulos liberados, como o navegador faz com o menu.
"""
import re

from django.urls import path
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response

from .autenticacao import TokenMobileAuthentication
from .nucleo_portal import chamar_view, json_da_view
from .permissoes import SemBloqueio

ICONES = {'Chamados': 'ticket-outline', 'Comunicados': 'megaphone-outline', 'Facilitador': 'link-outline',
          'Pessoas': 'person-outline', 'Contatos do ADM': 'call-outline'}
ROTAS = [
    (re.compile(r'^/facilitador/(\d+)/?$'), '/modulo/facilitador/{}'),
    (re.compile(r'^/users/manage/users/(\d+)/edit/?$'), '/modulo/usuarios/{}'),
]


def _rota_app(url):
    for padrao, destino in ROTAS:
        m = padrao.match(url or '')
        if m:
            return destino.format(m.group(1))
    return None


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def busca(request):
    from core.busca import busca_global

    resposta, _ = chamar_view(request, busca_global, metodo='GET', post={'q': request.query_params.get('q') or ''})
    grupos = json_da_view(resposta).get('grupos') or []
    return Response({'grupos': [{
        'titulo': g['titulo'], 'icone': ICONES.get(g['titulo'], 'search-outline'),
        'itens': [{'titulo': i['titulo'], 'sub': i.get('sub') or '', 'url': i['url'], 'rota_app': _rota_app(i['url'])}
                  for i in g.get('itens', [])],
    } for g in grupos]})


urlpatterns = [path('', busca, name='n_busca')]
