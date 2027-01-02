"""Auditoria D-1 das vendas no app (/api/mobile/v1/m/vendas/d1/…) — as próprias APIs de /vendas/d1/ (vendas/views_d1.py).

- A esteira (opções, dias, vendas, contestações, busca, detalhe, verificar, reabrir, decidir) é ``@so_superadmin`` na
  web desde 13/12/2026 (a função ``d1.gerir`` ainda não abre): aqui também, conferido antes de chamar a view (que
  confere de novo).
- ``minhas/`` é de quem tem "Ver módulo": só as vendas que a pessoa fez ou lançou, com o botão de contestar.

As regras (corrigir a venda, desfazer, avisar o vendedor no sino) estão em ``vendas/d1.py``; nada é refeito aqui.
"""
import json

from rest_framework import status
from rest_framework.response import Response

from .impulso_portal import chamar_view, primeiro_erro, sucesso
from .vendas import _num, _pedido_web
from .vendas_lancar import _da_web
from .vendas_resultado import contexto_da_tela, rota


def _ler(request, view, *args, **params):
    return _da_web(view(_pedido_web(request, **params), *args))


def _gravar(request, view, pk, corpo):
    """POST em JSON na view da web. O corpo original já foi lido pelo DRF: vai o que a view espera."""
    dj = request._request
    dj.user = request.user
    dj._body = json.dumps(corpo).encode()
    return _da_web(view(dj, pk))


@rota(['GET'], superadmin=True)
def opcoes(request):
    from vendas import views_d1
    return _ler(request, views_d1.api_opcoes)


@rota(['GET'], superadmin=True)
def dias(request):
    from vendas import views_d1
    return _ler(request, views_d1.api_dias, mes=request.query_params.get('mes'))


@rota(['GET'], superadmin=True)
def vendas(request):
    from vendas import views_d1
    return _ler(request, views_d1.api_vendas, dia=request.query_params.get('dia'))


@rota(['GET'], superadmin=True)
def contestacoes(request):
    from vendas import views_d1
    return _ler(request, views_d1.api_contestacoes)


@rota(['GET'], superadmin=True)
def busca(request):
    from vendas import views_d1
    return _ler(request, views_d1.api_busca, q=request.query_params.get('q'))


@rota(['GET'], superadmin=True)
def venda(request, pk):
    from vendas import views_d1
    return _ler(request, views_d1.api_venda, pk)


CAMPOS_CORRECAO = ('tipo', 'item', 'penalidade', 'plano', 'valor', 'linha', 'produto', 'serial', 'documento', 'data',
                   'loja', 'vendedor')


@rota(['POST'], superadmin=True)
def verificar(request, pk):
    """POST {status: CONFORME|DIVERGENTE, correcoes: [{tipo, item, …}], observacao, parte: SERVICOS|PRODUTOS}. Sem ``parte``, vale
    para a venda inteira: cada correção vai para a parte do item dela."""
    from vendas import views_d1
    recebidas = request.data.get('correcoes')
    correcoes = [{k: str(c.get(k) if c.get(k) is not None else '') for k in CAMPOS_CORRECAO}
                 for c in (recebidas if isinstance(recebidas, list) else []) if isinstance(c, dict)]
    return _gravar(request, views_d1.api_verificar, pk, {
        'status': str(request.data.get('status') or ''), 'correcoes': correcoes,
        'observacao': str(request.data.get('observacao') or ''), 'parte': str(request.data.get('parte') or '')})


@rota(['POST'], superadmin=True)
def reabrir(request, pk):
    from vendas import views_d1
    return _gravar(request, views_d1.api_reabrir, pk, {
        'motivo': str(request.data.get('motivo') or ''), 'parte': str(request.data.get('parte') or '')})


@rota(['POST'], superadmin=True)
def decidir(request, pk):
    """POST {procedente: true|false, resposta}. Sem dizer qual das duas, nada é decidido."""
    from vendas import views_d1
    procedente = request.data.get('procedente')
    if not isinstance(procedente, bool):
        return Response({'erro': 'Diga se a contestação é procedente ou improcedente.'}, status=status.HTTP_400_BAD_REQUEST)
    return _gravar(request, views_d1.api_decidir, pk, {
        'procedente': procedente, 'resposta': str(request.data.get('resposta') or '')})


@rota(['GET', 'POST'], chave='modulo.ver')
def minhas(request):
    """GET: as vendas da pessoa que o D-1 conferiu. POST {verificacao, texto}: contestar (``d1.contestar``)."""
    from vendas import views_d1
    if request.method == 'POST':
        verificacao = str(request.data.get('verificacao') or '')
        _r, avisos = chamar_view(request, views_d1.minhas, post={
            'verificacao': verificacao if verificacao.isdigit() else '0',
            'texto': str(request.data.get('texto') or '')})
        erro = primeiro_erro(avisos)
        if erro:
            return Response({'erro': erro}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'ok': True, 'mensagem': sucesso(avisos, 'Contestação enviada.')})
    c = contexto_da_tela(views_d1.minhas, _pedido_web(request, venda=request.query_params.get('venda')))
    linhas = []
    for x in c['linhas']:
        v = x['venda']
        linhas.append({
            **{k: x[k] for k in ('id', 'status', 'observacao', 'revertida', 'por', 'em', 'receita_antes', 'receita_depois',
                                 'correcoes', 'contestacoes', 'pode_contestar', 'destaque', 'parte')},
            'venda': {'id': v.pk, 'data': v.data_venda.isoformat() if v.data_venda else None,
                      'cliente': v.cliente_nome or 'Sem cliente',
                      'loja': v.pdv_nome or (v.loja.name if v.loja_id else ''), 'total': _num(v.total)},
        })
    return Response({'linhas': linhas, 'divergentes': c['divergentes']})
