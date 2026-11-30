"""Peças comuns do Financeiro no app (decorador da API, ponte para as views da web e formatação).

A regra é a do portal: toda ação de gravar roda a PRÓPRIA view de ``financeiro/`` (``chamar_web``), com
o usuário do token — as travas de ``financeiro/permissoes.py`` (``exige``/``pode``), a leitura do formulário
(``financeiro/views.py:_ler_titulo``, ``ler_rateio``, ``_ler_baixa``…), os serviços de ``financeiro/servicos.py``
e o ``LogFinanceiro`` (``financeiro/auditoria.py:registrar``, com IP, aparelho e a rota da API) são os mesmos.
As mensagens que a view deixaria na tela voltam na resposta e não ficam guardadas para a próxima tela da web.
"""
import json
from decimal import Decimal

from django.contrib.messages import get_messages
from django.contrib.messages.storage.cookie import CookieStorage
from django.core.paginator import Paginator
from django.http import QueryDict
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from financeiro.permissoes import pode

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from . import permissao


def api(metodos=('GET',)):
    """Endpoint do módulo: token do app, sem bloqueio do portal e com entrada no Financeiro (pode_entrar)."""
    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([permissao('financeiro')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def exigir(user, *chaves):
    """Mesma conta do ``exige`` da web (financeiro/permissoes.py:136): ao menos uma das chaves."""
    if not any(pode(user, c) for c in chaves):
        raise PermissionDenied('Esta parte do Financeiro não está liberada para o seu usuário.')


def erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST):
    return Response({'erro': mensagem}, status=codigo)


# ── Ponte para as views da web ───────────────────────────────────────────────
def _texto(valor):
    if valor is None:
        return ''
    if isinstance(valor, bool):
        return '1' if valor else ''
    return str(valor)


def corpo_da_web(request, extra=None):
    """O corpo da chamada (JSON ou multipart) como o ``request.POST`` que a view da web lê.

    Lista vira campo repetido (``rateio_loja``, ``rateio_valor``, ``titulos``…), booleano vira "1"/"".
    """
    qd = QueryDict(mutable=True)
    origem = request.data
    if hasattr(origem, 'getlist'):
        for chave in origem.keys():
            for valor in origem.getlist(chave):
                if not hasattr(valor, 'read'):
                    qd.appendlist(chave, _texto(valor))
    elif isinstance(origem, dict):
        for chave, valor in origem.items():
            if isinstance(valor, (list, tuple)):
                for item in valor:
                    qd.appendlist(chave, _texto(item))
            elif not isinstance(valor, dict):
                qd[chave] = _texto(valor)
    for chave, valor in (extra or {}).items():
        if isinstance(valor, (list, tuple)):
            qd.setlist(chave, [_texto(v) for v in valor])
        else:
            qd[chave] = _texto(valor)
    return qd


_NADA = object()


def chamar_web(request, view, *args, post=None, arquivos=None, json_web=False):
    """Roda a view da web com a pessoa do token. Devolve (resposta, [(nível, texto)]).

    ``post``: o ``request.POST`` (QueryDict); sem ele, ``corpo_da_web(request)``.
    ``arquivos``: os arquivos ({campo: [arquivo]}); sem eles, os que vieram na chamada.
    """
    dj = request._request
    dj.user = request.user
    dj.method = 'POST'
    corpo = post if post is not None else corpo_da_web(request)
    if arquivos is None:
        recebidos = request.FILES
        arquivos = MultiValueDict({k: recebidos.getlist(k) for k in recebidos.keys()})
    original_post, original_files = getattr(dj, '_post', _NADA), getattr(dj, '_files', _NADA)
    original_msgs = getattr(dj, '_messages', None)
    accept = dj.META.get('HTTP_ACCEPT')
    dj._post, dj._files = corpo, arquivos
    dj._messages = CookieStorage(dj)
    if json_web:
        dj.META['HTTP_ACCEPT'] = 'application/json'
    try:
        resposta = view(dj, *args)
        mensagens = [(m.level_tag, str(m)) for m in get_messages(dj)]
    finally:
        for nome, valor in (('_post', original_post), ('_files', original_files)):
            if valor is _NADA:
                if hasattr(dj, nome):
                    delattr(dj, nome)
            else:
                setattr(dj, nome, valor)
        if original_msgs is None:
            del dj._messages
        else:
            dj._messages = original_msgs
        if json_web:
            if accept is None:
                dj.META.pop('HTTP_ACCEPT', None)
            else:
                dj.META['HTTP_ACCEPT'] = accept
    return resposta, mensagens


def resposta_da_web(mensagens, codigo_ok=status.HTTP_200_OK, **extra):
    """Erro na tela da web → 400 com a mesma frase; senão 200 com o que a web diria."""
    erros = [t for nivel, t in mensagens if nivel == 'error']
    if erros:
        return Response({'erro': ' · '.join(erros[:3]), 'erros': erros,
                         'avisos': [t for n, t in mensagens if n != 'error']}, status=status.HTTP_400_BAD_REQUEST)
    principal = next((t for n, t in mensagens if n == 'success'), None) or next((t for _n, t in mensagens), 'Feito.')
    return Response({'mensagem': principal, 'avisos': [t for n, t in mensagens if t != principal], **extra},
                    status=codigo_ok)


def json_da_web(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except ValueError:
        return {}


# ── Formatação ───────────────────────────────────────────────────────────────
def num(valor):
    return None if valor is None else float(valor)


def dia(valor):
    return valor.isoformat() if valor else None


def loja(setor):
    return {'id': setor.pk, 'nome': setor.name} if setor else None


def pessoa_nome(user):
    if not user:
        return None
    return user.get_full_name() or user.email or user.username


def pagina(request, itens, por_pagina=50):
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    paginador = Paginator(itens, por_pagina)
    if numero > paginador.num_pages:
        return [], {'pagina': numero, 'total': paginador.count, 'tem_mais': False}
    p = paginador.page(numero)
    return list(p.object_list), {'pagina': numero, 'total': paginador.count, 'tem_mais': p.has_next()}


def iso(valor):
    return dados.iso(valor)


def log(r):
    """Um registro do LogFinanceiro como a Rastreabilidade mostra (financeiro/auditoria.html)."""
    return {
        'id': r.pk, 'quando': dados.iso(r.quando), 'usuario': r.usuario_nome, 'setor': r.usuario_setor or None,
        'acao': r.acao, 'acao_nome': r.get_acao_display(), 'area': r.area, 'descricao': r.descricao,
        'valor': num(r.valor), 'loja': r.loja.name if r.loja_id and r.loja else None,
        'objeto': {'tipo': r.objeto_tipo, 'id': r.objeto_id} if r.objeto_tipo else None,
        'antes': r.antes, 'depois': r.depois, 'ip': r.ip, 'dispositivo': r.dispositivo or None, 'rota': r.rota or None,
    }


ZERO = Decimal('0.00')
