"""Rodar a view web do portal com a pessoa do token (núcleo do app: chamados, comunicados, perfil…).

Quando a regra está escrita DENTRO da view do portal (permissão, validação, mensagens, avisos,
log), o app chama a própria view em vez de copiar a regra — o mesmo jeito do Impulso
(``api_mobile/modulos/impulso.py`` ``_chamar_view_do_portal``). As mensagens que a view deixaria na
tela (``django.contrib.messages``) são lidas aqui, num armazenamento só desta chamada: nada fica na
sessão de ninguém.
"""
import json

from django.contrib.messages import constants
from django.contrib.messages.storage.base import BaseStorage
from django.http import QueryDict
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.response import Response


class _MensagensDaChamada(BaseStorage):
    """Guarda as mensagens só na memória desta chamada (não toca sessão nem cookie)."""

    def _get(self, *args, **kwargs):
        return [], True

    def _store(self, messages, response, *args, **kwargs):
        return []


def chamar_view(request, view, *args, post=None, arquivos=None, metodo='POST', corpo_json=None, **kwargs):
    """Roda ``view(request, *args)`` como POST (ou GET) da pessoa do token.

    ``post``: dict; valor lista/tupla vira campo repetido (``getlist``). ``arquivos``: dict de
    nome → arquivo ou lista de arquivos (``request.FILES``). ``corpo_json``: corpo JSON cru
    (views que leem ``request.body``). Devolve ``(resposta, [(nível, texto)])``.
    """
    dj = request._request
    dj.user = request.user
    dj.method = metodo
    if corpo_json is not None:
        dj._body = json.dumps(corpo_json).encode()
        dj.META['CONTENT_TYPE'] = 'application/json'
    corpo = QueryDict(mutable=True)
    for chave, valor in (post or {}).items():
        if isinstance(valor, (list, tuple)):
            corpo.setlist(chave, ['' if v is None else str(v) for v in valor])
        else:
            corpo[chave] = '' if valor is None else str(valor)
    if metodo == 'POST':
        dj.POST = corpo
    else:
        dj.GET = corpo
    pasta = MultiValueDict()
    for chave, valor in (arquivos or {}).items():
        pasta.setlist(chave, list(valor) if isinstance(valor, (list, tuple)) else [valor])
    dj._files = pasta
    dj._messages = _MensagensDaChamada(dj)
    resposta = view(dj, *args, **kwargs)
    # A view que devolve a página (render) já "lê" as mensagens no template: elas passam da fila
    # para as carregadas. Juntar as duas pega o que a pessoa veria na tela nos dois casos.
    armazem = dj._messages
    avisos = [(m.level, str(m)) for m in list(armazem._loaded_messages) + list(armazem._queued_messages)]
    return resposta, avisos


def erro_dos_avisos(avisos):
    """A 1ª mensagem de erro que a view deixou (None se não houve). Aviso (warning) não é erro:
    a web usa warning para "reaberto" e para o anexo grande ignorado."""
    for nivel, texto in avisos:
        if nivel >= constants.ERROR:
            return texto
    return None


def sucesso_dos_avisos(avisos):
    for nivel, texto in avisos:
        if nivel == constants.SUCCESS:
            return texto
    for nivel, texto in avisos:
        if nivel in (constants.WARNING, constants.INFO):
            return texto
    return None


def resposta_da_view(avisos, codigo_erro=status.HTTP_400_BAD_REQUEST, **extra):
    """Erro da view → 400 com a mensagem dela; senão 200 com a mensagem de sucesso."""
    erro = erro_dos_avisos(avisos)
    if erro:
        return Response({'erro': erro}, status=codigo_erro)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Pronto.', **extra})


def json_da_view(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except ValueError:
        return {}
