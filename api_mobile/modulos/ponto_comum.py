"""Peças comuns das partes do módulo Ponto no app (ponto.py, ponto_relogio.py, ponto_bater.py…).

- ``PERM``: a permissão do módulo + o bloqueio de jornada fechando o que a web fecha.
  Na web, com a jornada irregular, o ``BloqueioJornadaMiddleware`` só deixa abertos o
  "Meu ponto" (``/ponto/`` exato), a tela ``/ponto/bloqueado/`` e ``/api/tangerino/ponto/``
  (tangerino/middleware.py:82-93, LIBERADOS_JORNADA e EXATOS_JORNADA). No app o módulo
  declara ``libera_no_bloqueio=('jornada',)`` e cada endpoint que a web fecha usa ``PERM``
  (que devolve o 423 de volta); os que a web deixa abertos usam ``PERM_NA_JORNADA``.
- ``chamar_view``: roda a view web com a pessoa do token (a mesma ideia de
  ``impulso._chamar_view_do_portal``) — a regra que mora dentro da view é a da web.
"""
import json

from django.contrib import messages
from django.http import QueryDict
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from ..permissoes import PortalBloqueado, bloqueio_do_usuario
from . import permissao


class FechadoNaJornada(BasePermission):
    """O bloqueio de jornada vale aqui (o módulo só fica aberto nele para o "Meu ponto" e bater)."""

    def has_permission(self, request, view):
        bloqueio = bloqueio_do_usuario(request.user)
        if bloqueio and bloqueio.get('tipo') == 'jornada':
            raise PortalBloqueado(bloqueio)
        return True


PERM_NA_JORNADA = [permissao('ponto')]
PERM = [permissao('ponto'), FechadoNaJornada]


def chamar_view(request, view, *args, post=None, metodo='POST'):
    """Roda a view web com a pessoa do token; devolve (resposta, [(nível, texto)]).

    ``post`` (dict) vira o ``request.POST`` da view (formulário da web). Sem ``post``, a
    requisição segue como chegou: corpo JSON ou multipart lidos pela própria view — por isso
    quem chama assim NÃO pode ler ``request.data`` antes (o corpo seria consumido).
    As mensagens que a view deixaria na tela são lidas (e consumidas) aqui.
    """
    dj = request._request
    dj.user = request.user
    dj.method = metodo
    if post is not None:
        corpo = QueryDict(mutable=True)
        for chave, valor in post.items():
            if isinstance(valor, (list, tuple)):
                corpo.setlist(chave, ['' if v is None else str(v) for v in valor])
            else:
                corpo[chave] = '' if valor is None else str(valor)
        dj.POST = corpo
    resposta = view(dj, *args)
    avisos = [(m.level_tag, str(m)) for m in messages.get_messages(dj)]
    return resposta, avisos


def json_da_resposta(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except (ValueError, AttributeError):
        return {}


def erro(texto, status=400, **extra):
    return Response({'erro': texto, **extra}, status=status)


def dados_do_corpo(request):
    """O corpo (JSON ou formulário) como dict simples, para montar o POST de uma view da web."""
    dados = request.data
    if hasattr(dados, 'lists'):
        return {k: (v if len(v) > 1 else v[0]) for k, v in dados.lists()}
    return dict(dados or {})
