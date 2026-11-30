"""Impulso no app — o jeito comum de chamar as views do portal (usado por todos os ``impulso*.py``).

A regra de cada ação do Impulso está escrita dentro da view web (permissão, validação, avisos,
recorrência). Em vez de reescrevê-la, o app roda a própria view com a pessoa do token e lê o que ela
deixaria na tela (mensagens, redirect, JSON). Nada fica guardado na sessão.
"""
import json
import re

from django.contrib import messages
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from ..autenticacao import TokenMobileAuthentication
from . import permissao

META_NA_URL = re.compile(r'/impulso/metas/(\d+)/')


def api(metodos=('GET',)):
    """Endpoint do módulo: token do app, permissão do Impulso (o gate do menu) e JSON/formulário/arquivo."""
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser, MultiPartParser])(funcao)
        funcao = permission_classes([permissao('impulso')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


def chamar_view(request, view, *args, post=None, arquivos=None, get=None, metodo='POST', xhr=False):
    """Roda a view web do Impulso com a pessoa do token e devolve (resposta, [(nível, texto)]).

    ``post``: {campo: valor ou lista}; ``arquivos``: {campo: [UploadedFile]}; ``get``: querystring;
    ``xhr``: manda o cabeçalho do fetch (as views que respondem JSON para o fetch da tela).
    """
    dj = request._request
    dj.user = request.user
    dj.method = metodo
    corpo = QueryDict(mutable=True)
    for chave, valor in (post or {}).items():
        if isinstance(valor, (list, tuple)):
            corpo.setlist(chave, ['' if v is None else str(v) for v in valor])
        else:
            corpo[chave] = '' if valor is None else str(valor)
    dj.POST = corpo
    enviados = MultiValueDict()
    for chave, lista in (arquivos or {}).items():
        lista = [a for a in (lista if isinstance(lista, (list, tuple)) else [lista]) if a is not None]
        if lista:
            enviados.setlist(chave, lista)
    dj._files = enviados
    if get is not None:
        consulta = QueryDict(mutable=True)
        for chave, valor in get.items():
            consulta[chave] = '' if valor is None else str(valor)
        dj.GET = consulta
    if xhr:
        dj.META['HTTP_X_REQUESTED_WITH'] = 'XMLHttpRequest'
    else:
        dj.META.pop('HTTP_X_REQUESTED_WITH', None)
    resposta = view(dj, *args)
    avisos = [(m.level_tag, str(m)) for m in messages.get_messages(dj)]
    return resposta, avisos


def json_da_view(resposta):
    """(erro ou None, conteúdo) de uma view que responde JsonResponse({'ok': …})."""
    try:
        conteudo = json.loads(resposta.content or b'{}')
    except ValueError:
        conteudo = {}
    if resposta.status_code == 200 and conteudo.get('ok'):
        return None, conteudo
    return conteudo.get('error') or conteudo.get('erro') or 'Não foi possível concluir agora.', conteudo


def primeiro(avisos, *niveis):
    return next((texto for nivel, texto in avisos if nivel in niveis), None)


def primeiro_erro(avisos):
    return primeiro(avisos, 'error')


def sucesso(avisos, padrao=''):
    return primeiro(avisos, 'success', 'warning') or padrao


def infos(avisos):
    return [texto for nivel, texto in avisos if nivel == 'info']


def destino(resposta):
    """Para onde a view mandou a tela (``''`` quando não redirecionou)."""
    return getattr(resposta, 'url', '') if resposta.status_code in (301, 302) else ''


def meta_do_destino(resposta):
    achado = META_NA_URL.search(destino(resposta))
    return int(achado.group(1)) if achado else None


def meta_visivel(request, meta_id, qs=None):
    """A meta, se esta pessoa pode abri-la no portal (impulso/views.py `_pode_ver_meta`); senão 404."""
    from impulso.models import Meta
    from impulso.views import _pode_ver_meta

    meta = get_object_or_404(qs if qs is not None else Meta.objects.all(), pk=meta_id)
    if not _pode_ver_meta(request.user, meta):
        raise Http404
    return meta


# ── Leitura do corpo (JSON do app ou formulário multipart) ────────────────────

def lista(request, chave):
    """Lista de valores do corpo: ``chave`` repetida no formulário, ``chave[]`` ou lista no JSON."""
    dados = request.data
    if hasattr(dados, 'getlist'):
        valores = dados.getlist(chave) or dados.getlist(f'{chave}[]')
        if len(valores) == 1 and isinstance(valores[0], str) and valores[0].startswith('['):
            try:                                   # o app pode mandar a lista como JSON num campo só
                valores = json.loads(valores[0])
            except ValueError:
                pass
    else:
        valores = dados.get(chave)
        if valores is None:
            valores = []
        elif not isinstance(valores, (list, tuple)):
            valores = [valores]
    return ['' if v is None else str(v) for v in valores]


def texto(request, chave, padrao=''):
    valor = request.data.get(chave, padrao)
    if valor is None:
        return padrao
    return str(valor)


def marcado(request, chave):
    """Caixa de marcar do formulário web ('on'): o app manda true/1/on."""
    valor = request.data.get(chave)
    if isinstance(valor, bool):
        return valor
    return str(valor or '').strip().lower() in ('1', 'true', 'on', 'sim', 'yes')


def arquivos(request, chave):
    return [a for a in request.FILES.getlist(chave)] if hasattr(request, 'FILES') else []
