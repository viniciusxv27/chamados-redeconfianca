"""Peças comuns do módulo Rotina ADM no app (api_mobile/modulos/rotina_adm*.py).

- ``api()``: decorador DRF com o token do app e ``permissao('rotina_adm')`` (mesmo gate do menu e do
  ``exige_acesso`` da web: rotina_adm/permissoes.py ``papel(user) is not None``).
- ``chamar_portal()``: roda a própria view web da Rotina ADM com a pessoa do token e os campos do
  formulário web — a regra (permissão, validação, mensagens) é a da web, sem reescrever. Mesmo jeito de
  api_mobile/modulos/checklists.py ``_chamar_portal``: cópia do request, sessão descartável e os
  ``messages`` da view recolhidos aqui.
- Formatadores de loja, contagem, divergência, check-list e agenda.
"""
import copy
import json
import re
from urllib.parse import urlparse

from django.contrib.messages import constants as niveis
from django.contrib.messages.storage.base import BaseStorage
from django.contrib.sessions.backends.base import SessionBase
from django.http import Http404, QueryDict
from django.urls import Resolver404, resolve
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.response import Response

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from . import permissao

CHAVE = 'rotina_adm'


def api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser])(funcao)
        funcao = permission_classes([permissao(CHAVE)])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


def dj(request):
    """O HttpRequest do Django por trás do request do DRF, com a pessoa do token (para as funções da web
    que leem ``request.GET``/``request.user``, como ``views._loja_escolhida``)."""
    bruto = request._request
    bruto.user = request.user
    return bruto


class _Recados(BaseStorage):
    """Recolhe o ``messages.success/error`` da view do portal (não vai para cookie nem sessão)."""

    def _get(self, *args, **kwargs):
        return [], True

    def _store(self, messages, response, *args, **kwargs):
        return []


def _limpar(texto):
    return re.sub(r'^[^\w•"(“]+', '', str(texto)).strip()


def chamar_portal(request, view, *args, post=None, corpo_json=None, arquivos=None, **kwargs):
    """Roda a view web com a pessoa do token. Devolve (resposta, [(nível, texto)]).

    ``post``: os campos do formulário web (vão em ``request.POST``; o ``_corpo`` das views LVUT lê o POST
    quando o conteúdo não é JSON). ``corpo_json``: o corpo cru que a view lê em ``request.body``
    (``checklist_marcar``). ``arquivos``: {campo: [UploadedFile]} em ``request.FILES`` (fotos do Guardião).
    """
    bruto = copy.copy(request._request)
    bruto.user = request.user
    bruto.method = 'POST'
    campos = QueryDict('', mutable=True)
    for chave, valor in (post or {}).items():
        if valor is None:
            continue
        campos.setlist(chave, [str(v) for v in valor] if isinstance(valor, (list, tuple)) else [str(valor)])
    bruto._post = campos
    bruto._files = MultiValueDict()
    for chave, lista in (arquivos or {}).items():
        lista = [x for x in (lista if isinstance(lista, (list, tuple)) else [lista]) if x is not None]
        if lista:
            bruto._files.setlist(chave, lista)
    if corpo_json is not None:
        bruto._body = json.dumps(corpo_json).encode()
        bruto.content_type = 'application/json'
        bruto.META = {**bruto.META, 'CONTENT_TYPE': 'application/json'}
    else:
        bruto._body = b''
        bruto.content_type = 'application/x-www-form-urlencoded'
        bruto.META = {**bruto.META, 'CONTENT_TYPE': 'application/x-www-form-urlencoded'}
    bruto.session = SessionBase()
    recados = _Recados(bruto)
    bruto._messages = recados
    try:
        resposta = view(bruto, *args, **kwargs)
    except Http404:
        raise
    textos = [(r.level, _limpar(r.message)) for r in [*recados._loaded_messages, *recados._queued_messages]]
    return resposta, textos


def separar(textos):
    """(erro, sucesso) dos recados da view: o primeiro de erro e os de sucesso juntos."""
    erros = [t for n, t in textos if n >= niveis.ERROR]
    oks = [t for n, t in textos if n < niveis.ERROR]
    return (erros[0] if erros else ''), ' '.join(oks)


def json_da_resposta(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except (ValueError, AttributeError):
        return {}


def destino(resposta):
    """(nome da rota, kwargs) do redirect da view web; (None, {}) se não for redirect conhecido."""
    url = getattr(resposta, 'url', '') or ''
    try:
        r = resolve(urlparse(url).path)
        return r.view_name, r.kwargs
    except Resolver404:
        return None, {}


# ── Formato ──────────────────────────────────────────────────────────────────
def hora(t):
    return t.strftime('%H:%M') if t else None


def nome_curto(user):
    if user is None:
        return ''
    return (user.first_name or user.username or '').title()


def nome(user):
    if user is None:
        return ''
    return user.get_full_name() or user.username


def loja(setor):
    return {'id': setor.id, 'nome': setor.name} if setor is not None else None


def contagem_estoque(c):
    """Uma ContagemEstoque (a contagem da categoria que a Missão Guardião pontua)."""
    if c is None:
        return None
    return {
        'id': c.id, 'categoria': c.categoria, 'categoria_nome': c.get_categoria_display(),
        'data': dados.iso(c.data), 'divergencias': c.divergencias, 'itens': c.itens_contados,
        'feito_por': nome(c.feito_por), 'feito_por_curto': nome_curto(c.feito_por),
        'observacao': c.observacao or '',
        'regularizada_em': dados.iso(c.regularizada_em), 'regularizacao': c.regularizacao or '',
    }


def divergencia(i):
    return {
        'id': i.id, 'tipo': i.tipo, 'tipo_nome': i.get_tipo_display(), 'codigo': i.codigo, 'material': i.material,
        'nome': i.nome, 'com_serial': i.com_serial, 'resolvida_em': dados.iso(i.resolvida_em),
        'resolvida_por': nome(i.resolvida_por), 'resolucao': i.resolucao,
        'resolucao_nome': i.get_resolucao_display() if i.resolucao else '', 'observacao': i.observacao or '',
    }


def categorias_estoque(estoque):
    """As 4 categorias da central (servicos.contagem_estoque + a contagem por bipagem aberta)."""
    saida = []
    for c in estoque:
        aberta = c.get('aberta')
        saida.append({
            'chave': c['chave'], 'nome': c['nome'], 'status': c['status'], 'tom': c['tom'], 'em_dia': c['em_dia'],
            'ultima': contagem_estoque(c['ultima']),
            'aberta': ({'id': aberta.id, 'lidas': getattr(aberta, 'lidas', 0), 'total': aberta.total_esperado,
                        'iniciada_em': dados.iso(aberta.iniciada_em), 'iniciada_por': nome_curto(aberta.iniciada_por)}
                       if aberta else None),
        })
    return saida


def recuperacao(bloco):
    """O bloco do Centro de Recuperação LVUT (views._lvut_do_painel)."""
    protocolo = bloco.get('protocolo')
    return {
        'contagens': [{'contagem': contagem_estoque(r['contagem']), 'por_item': r['por_item'],
                       'abertos': [divergencia(i) for i in r['abertos']],
                       'resolvidos': [divergencia(i) for i in r['resolvidos']]} for r in bloco['recuperacao']],
        'protocolo': ({'pontos': protocolo['pontos'], 'pontos_txt': protocolo['pontos_txt'], 'maximo': protocolo['maximo'],
                       'resumo': protocolo['resumo']} if protocolo else None),
        'resolucoes': [{'valor': v, 'nome': n} for v, n in bloco['resolucoes']],
        'aberto': bloco['rec_aberto'], 'faltando': bloco['rec_faltando'], 'sobrando': bloco['rec_sobrando'],
        'resolvidos': bloco['rec_resolvidos'],
    }


def linha_checklist(l):
    m = l['marcacao']
    item = l['item']
    return {
        'id': item.id, 'titulo': item.titulo, 'horario': hora(item.horario), 'feito': bool(m),
        'feito_em': timezone.localtime(m.feito_em).strftime('%H:%M') if m else None,
        'feito_por': nome(m.feito_por) if m and m.feito_por_id else '', 'atrasado': l['atrasado'],
    }


def agenda(a):
    """A semana da Rotina Gerencial (servicos.agenda_da_semana)."""
    if a is None:
        return None
    return {
        'inicio': dados.iso(a['inicio']), 'fim': dados.iso(a['fim']), 'foco': a['foco'],
        'total': a['total'], 'feitas': a['feitas'],
        'dias': [{'data': dados.iso(d['data']), 'curto': d['curto'], 'hoje': d['hoje'],
                  'itens': [{'id': i['atividade'].id, 'titulo': i['atividade'].titulo,
                             'descricao': i['atividade'].descricao or '',
                             'inicio': hora(i['atividade'].inicio), 'fim': hora(i['atividade'].fim),
                             'categoria': i['atividade'].get_categoria_display(), 'cor': i['cor'],
                             'feita': i['feita'], 'perdida': i['perdida']} for i in d['itens']]}
                 for d in a['dias']],
    }
