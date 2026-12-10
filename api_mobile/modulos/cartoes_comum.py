"""Peças comuns dos Cartões no app (decorador da API, ponte para as views da web, formatação e a "sessão").

- Gravar sempre pela view de ``cartoes/views.py`` (``chamar_web`` de financeiro_apoio.py): as travas
  (``can_manage_cartao``, ``pode_gerir_cartoes``, ``pode_administrar_acessos``), as validações, o
  ``CartaoHistorico`` e o chamado do gasto são os mesmos da web, e as mensagens dela voltam na resposta.
- A conciliação da fatura não grava nada no banco: na web ela fica na sessão (``cartoes_fatura_geral`` e
  ``cartoes_conciliacao``). O app não tem sessão, então ``SessaoNoCache`` guarda o MESMO dicionário no
  cache, por pessoa, e os ajudantes da web (``_guardar_fatura_geral``, ``_fatura_da_sessao``…) leem dele.
"""
from decimal import Decimal

from django.core.cache import cache
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from . import permissao
from .financeiro_apoio import chamar_web, corpo_da_web, resposta_da_web  # noqa: F401  (ponte genérica)

# A leitura da fatura vive o mesmo que uma sessão de trabalho do dia.
SESSAO_SEGUNDOS = 12 * 3600


def api(metodos=('GET',)):
    """Endpoint do módulo: token do app, sem bloqueio do portal e com entrada nos Cartões (can_access_cartoes)."""
    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([permissao('cartoes')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


class SessaoNoCache:
    """Faz as vezes de ``request`` para os ajudantes de sessão da web: ``.session`` é um dict guardado no cache.

    Mesmas chaves da web (``cartoes_fatura_geral``, ``cartoes_conciliacao``), por pessoa. Chame ``salvar()``
    depois de mexer.
    """

    def __init__(self, user):
        self.user = user
        self.chave = f'api_mobile:cartoes:sessao:{user.pk}'
        guardado = cache.get(self.chave)
        self.session = dict(guardado) if isinstance(guardado, dict) else {}

    def salvar(self):
        if self.session:
            cache.set(self.chave, self.session, SESSAO_SEGUNDOS)
        else:
            cache.delete(self.chave)


# ── Formatação ───────────────────────────────────────────────────────────────
def num(valor):
    return None if valor is None else float(valor)


def dia(valor):
    return valor.isoformat() if valor else None


def nome(user):
    if user is None:
        return None
    return user.get_full_name() or user.email


def pessoa_curta(user):
    if user is None:
        return None
    return {'id': user.pk, 'nome': nome(user), 'setor': user.sector.name if getattr(user, 'sector_id', None) else None}


def cartao_resumo(c, extra=None):
    saida = {
        'id': c.pk, 'titulo': c.titulo, 'apelido': c.apelido or '', 'first4': c.first4, 'last4': c.last4,
        'numero': c.numero_mascarado, 'bandeira': c.bandeira, 'bandeira_nome': c.get_bandeira_display(),
        'validade': c.validade_display, 'validade_mes': c.validade_mes, 'validade_ano': c.validade_ano,
        'ativo': c.ativo, 'responsavel': pessoa_curta(c.responsavel),
    }
    saida.update(extra or {})
    return saida


def item_da_fatura(i):
    """Um lançamento lido da fatura (cartoes/fatura.py)."""
    if not i:
        return None
    return {'data': dia(i.get('data')), 'valor': num(i.get('valor')), 'last4': i.get('last4', ''),
            'estabelecimento': i.get('estabelecimento', ''), 'parcela': i.get('parcela', ''),
            'categoria': i.get('categoria', ''), 'cidade': i.get('cidade', ''), 'detalhe': i.get('detalhe', ''),
            'internacional': bool(i.get('internacional')), 'iof': bool(i.get('iof'))}


def gasto_curto(g):
    if g is None:
        return None
    return {'id': g.pk, 'data': dia(g.data_gasto), 'valor': num(g.valor), 'parcelas': g.parcelas or 1,
            'estabelecimento': g.estabelecimento, 'descricao': g.descricao, 'categoria': g.categoria_gasto,
            'lancado_por': nome(g.criado_por), 'chamado': g.ticket_id}


def decimal_ou_none(v):
    if v is None or v == '':
        return None
    if isinstance(v, Decimal):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


iso = dados.iso
