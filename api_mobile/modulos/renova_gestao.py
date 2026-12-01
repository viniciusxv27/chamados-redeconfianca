"""Vini Renova no app — quadro de gestão do financeiro (/renova/gestao/ do portal).

Acesso: ``pode_ver_gestao`` (renova/permissoes.py:94 — SUPERADMIN e quem ele pôs no financeiro).
Filtros, resumo por situação e lista: ``renova.views.filtrar_gestao`` (o mesmo da tela e da
planilha). A planilha CSV sai pelo próprio ``_gestao_csv`` da web, num link assinado de 5 min.
"""
import io
from urllib.parse import parse_qsl, urlencode

from django.urls import path
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from renova import views as web
from renova.models import Renova
from renova.permissoes import configuracao, pode_ver_gestao, pode_ver_modulo

from .. import dados
from ..arquivos import link, registrar
from .renova import AUTH, PERM, exige_renova, nome, num, paginar, resumo

POR_PAGINA = 50          # como a tela da web


def _exige_gestao(user, cfg=None):
    exige_renova(user, cfg)
    if not pode_ver_gestao(user, cfg):
        raise PermissionDenied('O quadro de gestão do Renova é do financeiro — peça acesso ao SUPERADMIN.')


@registrar('renova_gestao_csv')
def _planilha(user, obj_id):
    if not (pode_ver_modulo(user) and pode_ver_gestao(user)):
        raise PermissionError('sem acesso')
    _f, _b, _r, qs = web.filtrar_gestao(dict(parse_qsl(obj_id or '')))
    conteudo = web._gestao_csv(qs).content
    return io.BytesIO(conteudo), f'renova-gestao-{timezone.localdate():%Y-%m-%d}.csv', 'text/csv; charset=utf-8'


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def gestao(request):
    """?q= &situacao=APROVACAO|A_CAMINHO|CHEGOU|NAO_CHEGOU|REPROVADA &loja=<id> &de=AAAA-MM-DD &ate= &pagina="""
    cfg = configuracao()
    _exige_gestao(request.user, cfg)
    filtros, _base, resumo_situacoes, qs = web.filtrar_gestao(request.query_params)
    itens, meta = paginar(request, qs, POR_PAGINA)
    linhas = []
    for r in itens:
        item = resumo(r)
        item.update({'aprovacao_por': nome(r.aprovacao_por), 'aprovacao_em': dados.iso(r.aprovacao_em),
                     'recebido_por': nome(r.recebido_por), 'recebido_em': dados.iso(r.recebido_em),
                     'recebimento_obs': r.recebimento_obs or None})
        linhas.append(item)
    saida = {'resultados': linhas, **meta}
    if meta['pagina'] == 1:
        from users.models import Sector
        saida.update({
            'filtros': filtros,
            'resumo': [{**s, 'valor': num(s['valor'])} for s in resumo_situacoes],
            'situacoes': [{'valor': c, 'rotulo': r} for c, r in Renova.SITUACOES],
            'lojas': [{'id': s.pk, 'nome': s.name}
                      for s in Sector.objects.filter(renovas__isnull=False).distinct().order_by('name')],
            'planilha': link(request, 'renova_gestao_csv', urlencode({k: v for k, v in filtros.items() if v})),
        })
    return Response(saida)


urlpatterns = [
    path('', gestao, name='m_renova_gestao'),
]
