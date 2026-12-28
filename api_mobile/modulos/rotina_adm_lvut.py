"""Rotina ADM no app — contagem LVUT por bipagem e Centro de Recuperação LVUT (rotina_adm/views_lvut.py).

Tudo passa pelas views web (``chamar_portal``): começar (lê o SAP e congela a lista), cada bip (o rascunho
gravado na hora: ``lvut_bipar`` → ``lvut.bipar``), desfazer, estado, finalizar e resolver divergência.
O app lê os códigos com a câmera (leitor de código de barras) ou digitados e manda um a um, como o
leitor da web. Depois de começada, a contagem não para nem se abandona: não há endpoint de cancelar
(igual à web); só sai finalizando.

O detalhe da contagem (GET ``lvut/<id>/``) monta o mesmo contexto da tela web (views_lvut.py:69-82).
"""
from django.urls import path
from rest_framework.response import Response

from .. import dados
from . import rotina_adm_comum as c


def _detalhe(request, contagem):
    """A contagem como a tela web mostra (rotina_adm/views_lvut.py:69 ``lvut_contagem``)."""
    from rotina_adm import lvut
    from rotina_adm.models import ContagemLVUT, LeituraLVUT
    aberta = contagem.status == ContagemLVUT.ABERTA
    leituras = list(LeituraLVUT.objects.filter(contagem=contagem).select_related('lido_por'))
    resultado = contagem.resultado if contagem.resultado_id else None
    return {
        'id': contagem.id, 'categoria': contagem.categoria, 'categoria_nome': contagem.get_categoria_display(),
        'loja': c.loja(contagem.loja), 'centro': contagem.centro, 'carga_em': dados.iso(contagem.carga_em),
        'iniciada_em': dados.iso(contagem.iniciada_em), 'iniciada_por': c.nome(contagem.iniciada_por),
        'status': contagem.status, 'aberta': aberta, 'finalizada_em': dados.iso(contagem.finalizada_em),
        'totais': lvut.totais(contagem),
        'esperado': contagem.esperado if aberta else [],
        'leituras': [lvut.leitura_json(l) for l in leituras],
        'resultado': c.contagem_estoque(resultado),
        'divergencias': [c.divergencia(i) for i in resultado.itens_divergentes.all()] if resultado else [],
    }


def _contagem(request, contagem_id):
    """(contagem, pode) com a mesma conferência da web (views_lvut.py:30 ``_contagem_da_pessoa``)."""
    from rotina_adm import views_lvut as vl
    return vl._contagem_da_pessoa(c.dj(request), contagem_id)


@c.api(['POST'])
def iniciar(request):
    """Começa (ou retoma) a contagem de uma categoria da loja: a própria view web (views_lvut.py:35)."""
    from rotina_adm import views_lvut as vl
    campos = {'loja': request.data.get('loja'), 'categoria': request.data.get('categoria')}
    resposta, textos = c.chamar_portal(request, vl.lvut_iniciar, post=campos)
    problema, _ok = c.separar(textos)
    rota, kw = c.destino(resposta)
    contagem_id = kw.get('contagem_id') if rota == 'rotina_adm:lvut_contagem' else None
    if problema:
        return c.erro(problema, contagem=contagem_id)
    if contagem_id is None:
        return c.erro('Não deu para começar a contagem agora.')
    contagem, _pode = _contagem(request, contagem_id)
    return Response({'mensagem': 'Contagem começada. Cada bip fica salvo na hora.', 'contagem': _detalhe(request, contagem)})


@c.api()
def retomar(request):
    """A contagem em andamento de quem começou (views_lvut.py:56 ``lvut_retomar``)."""
    from rotina_adm import lvut
    minha = lvut.aberta_de(request.user)
    return Response({'contagem': minha.id if minha else None})


@c.api()
def detalhe(request, contagem_id):
    contagem, pode = _contagem(request, contagem_id)
    if not pode:
        return c.erro('Esta contagem é de outra loja.', 403)
    return Response(_detalhe(request, contagem))


def _repassar_json(request, view, contagem_id, post=None):
    resposta, _textos = c.chamar_portal(request, view, contagem_id, post=post)
    j = c.json_da_resposta(resposta)
    if resposta.status_code >= 400:
        return Response({'erro': j.get('erro') or 'Não deu para concluir agora.', **j}, status=resposta.status_code)
    return Response(j)


@c.api(['POST'])
def bipar(request, contagem_id):
    """Um bip = uma linha gravada na hora (o rascunho): a mesma view da web (views_lvut.py:85 ``lvut_bipar``)."""
    from rotina_adm import views_lvut as vl
    return _repassar_json(request, vl.lvut_bipar, contagem_id, {'codigo': request.data.get('codigo') or ''})


@c.api(['POST'])
def desfazer(request, contagem_id):
    """Apaga um bip errado (views_lvut.py:98 ``lvut_desfazer``)."""
    from rotina_adm import views_lvut as vl
    return _repassar_json(request, vl.lvut_desfazer, contagem_id, {'leitura': request.data.get('leitura') or ''})


@c.api()
def estado(request, contagem_id):
    """Os bips gravados (outro aparelho contando junto, ou a volta da conexão): views_lvut.py:112."""
    from rotina_adm import views_lvut as vl
    resposta, _t = c.chamar_portal(request, _como_get(vl.lvut_estado), contagem_id)
    j = c.json_da_resposta(resposta)
    if resposta.status_code >= 400:
        return Response({'erro': j.get('erro') or 'Não deu para ler a contagem.'}, status=resposta.status_code)
    return Response(j)


def _como_get(view):
    """``lvut_estado`` é GET na web; ``chamar_portal`` monta POST. Ela não olha o método: só embrulha."""
    def _view(req, *args, **kwargs):
        req.method = 'GET'
        return view(req, *args, **kwargs)
    return _view


@c.api(['POST'])
def finalizar(request, contagem_id):
    """Fecha a contagem: faltando/sobrando viram divergências (views_lvut.py:123 ``lvut_finalizar``)."""
    from rotina_adm import views_lvut as vl
    contagem, pode = _contagem(request, contagem_id)
    if not pode:
        return c.erro('Esta contagem é de outra loja.', 403)
    _resposta, textos = c.chamar_portal(request, vl.lvut_finalizar, contagem_id)
    problema, mensagem = c.separar(textos)
    contagem.refresh_from_db()
    if problema:
        return c.erro(problema, contagem=_detalhe(request, contagem))
    return Response({'mensagem': mensagem, 'contagem': _detalhe(request, contagem)})


# ── Centro de Recuperação LVUT ───────────────────────────────────────────────
def _bloco_da_loja(request, escolhida):
    from rotina_adm import servicos, views as v
    estoque = servicos.contagem_estoque(escolhida)
    bloco = v._lvut_do_painel(escolhida, estoque)
    return {'loja': c.loja(escolhida), 'pode_marcar': v._pode_marcar(request.user, escolhida),
            **c.recuperacao(bloco)}


@c.api(['GET', 'POST'])
def recuperacao(request):
    """GET: o Centro de Recuperação da loja (views.py:113 ``_lvut_do_painel``). POST: resolver um item,
    localizar por bip ou regularizar contagem antiga — a própria view web (views_lvut.py:142)."""
    from rotina_adm import servicos, views as v
    from rotina_adm import views_lvut as vl
    from rotina_adm.permissoes import pode_gerir
    if request.method == 'GET':
        escolhida = v._loja_escolhida(c.dj(request))
        if escolhida is None:
            return c.erro('Seu setor principal não é uma loja.', 404)
        return Response(_bloco_da_loja(request, escolhida))
    campos = {k: request.data.get(k) for k in ('acao', 'loja', 'codigo', 'contagem', 'regularizacao', 'divergencia',
                                               'resolucao', 'observacao')}
    _resposta, textos = c.chamar_portal(request, vl.recuperacao_resolver, post=campos)
    problema, mensagem = c.separar(textos)
    loja_id = str(campos.get('loja') or '')
    escolhida = None
    if loja_id.isdigit():
        dela = servicos.lojas() if pode_gerir(request.user) else servicos.lojas_da_pessoa(request.user)
        escolhida = next((l for l in dela if l.id == int(loja_id)), None)
    escolhida = escolhida or v._loja_escolhida(c.dj(request))
    corpo = _bloco_da_loja(request, escolhida) if escolhida is not None else {}
    if problema:
        return c.erro(problema, **corpo)
    return Response({'mensagem': mensagem, **corpo})


urlpatterns = [
    path('lvut/iniciar/', iniciar),
    path('lvut/retomar/', retomar),
    path('lvut/<int:contagem_id>/', detalhe),
    path('lvut/<int:contagem_id>/bipar/', bipar),
    path('lvut/<int:contagem_id>/desfazer/', desfazer),
    path('lvut/<int:contagem_id>/estado/', estado),
    path('lvut/<int:contagem_id>/finalizar/', finalizar),
    path('recuperacao/', recuperacao),
]
