"""Orçamentos de Compras no app (/orcamentos-compras/ da web).

Quem entra e o que faz é ``orcamentos_compras/permissoes.py`` (SUPERADMIN, Gestor e Diretoria do módulo).
- Votar, responder, reabrir, reenviar, comentar e mudar a prioridade rodam a view ``acao`` da web; o grupo
  do WhatsApp e as pessoas, a view ``configuracoes``; "Analisar com IA" do pedido, a ``analisar_pedido``.
- Lançar e a análise avulsa usam os mesmos serviços da view (``servicos.criar_pedido`` +
  ``enviar_para_o_grupo`` e ``analise_precos.analisar``): na web, o erro deles redesenha a página inteira.
- Os anexos saem por link assinado de 5 min, que confere a entrada no módulo de novo.
"""
import mimetypes

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from orcamentos_compras import analise_precos as ap
from orcamentos_compras import servicos
from orcamentos_compras import views as web
from orcamentos_compras.models import (AcessoCompras, AnalisePreco, AnexoOrcamento, AnexoPedido, ConfigCompras,
                                       OpcaoOrcamento, PedidoCompra)
from orcamentos_compras.permissoes import (e_superadmin, papel, pode_configurar, pode_lancar, pode_responder,
                                           pode_ver)

from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao
from .financeiro_apoio import chamar_web, corpo_da_web, erro, iso, num, pagina, pessoa_nome, resposta_da_web

User = get_user_model()
P = PedidoCompra

MODULO = {'rotulo': 'Orçamentos de Compras', 'descricao': 'Cotações, resposta da Diretoria e análise de preços',
          'icone': 'cart-outline', 'cor': '#4F46E5', 'pode_entrar': pode_ver}


def api(metodos=('GET',)):
    """Endpoint do módulo: token do app, sem bloqueio do portal e com papel nos Orçamentos de Compras."""
    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([permissao('orcamentos_compras')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _opcoes(escolhas):
    return [{'valor': v, 'rotulo': r} for v, r in escolhas]


def _acesso(user):
    return {'papel': papel(user), 'superadmin': e_superadmin(user), 'pode_lancar': pode_lancar(user),
            'pode_responder': pode_responder(user), 'pode_configurar': pode_configurar(user)}


# ── Anexos (link assinado) ───────────────────────────────────────────────────
@registrar('orcamentos_compras_anexo')
def _anexo(user, obj_id):
    """``o:<opção>`` (o primeiro arquivo), ``a:<AnexoOrcamento>`` (do segundo em diante) ou ``p:<AnexoPedido>`` (o da descrição)."""
    if not pode_ver(user):
        raise PermissionError
    tipo, pk = str(obj_id).split(':')
    if tipo == 'o':
        opcao = OpcaoOrcamento.objects.get(pk=int(pk))
        if not opcao.arquivo:
            raise AnexoOrcamento.DoesNotExist
        arquivo, nome = opcao.arquivo, opcao.nome_arquivo
    elif tipo == 'p':
        anexo = AnexoPedido.objects.get(pk=int(pk))
        arquivo, nome = anexo.arquivo, anexo.titulo
    else:
        anexo = AnexoOrcamento.objects.get(pk=int(pk))
        arquivo, nome = anexo.arquivo, anexo.nome or anexo.arquivo.name.rsplit('/', 1)[-1]
    return arquivo, nome, mimetypes.guess_type(nome)[0]


def _anexos_da_opcao(request, o):
    lista = [(f'o:{o.pk}', o.nome_arquivo)] if o.arquivo else []
    lista += [(f'a:{a.pk}', a.nome or a.arquivo.name.rsplit('/', 1)[-1]) for a in o.anexos.all()]
    return [{'id': chave, 'nome': nome, 'url': link(request, 'orcamentos_compras_anexo', chave)}
            for chave, nome in lista]


# ── Como cada coisa vai para o app ───────────────────────────────────────────
def _resumo(p):
    return {
        'id': p.pk, 'titulo': p.titulo, 'status': p.status, 'status_nome': p.get_status_display(),
        'prioridade': p.prioridade, 'prioridade_nome': p.get_prioridade_display(),
        'criado_por': pessoa_nome(p.criado_por), 'criado_em': iso(p.criado_em),
        'escolhido': p.opcao_aprovada.fornecedor if p.opcao_aprovada_id else None,
        'envios': p.envios, 'envio_erro': p.envio_erro or None,
    }


def _analise(a):
    r, ex = a.resultado or {}, ap.exibir(a)
    if ex:
        # exibir() devolve a posição como texto (CSS da web); o app desenha a régua com número.
        ex = {**ex, **{k: float(ex[k]) for k in ('pos_min', 'pos_max', 'pos_justo')},
              'cotacoes': [{**c, 'pos': float(c['pos']) if c['pos'] is not None else None} for c in ex['cotacoes']]}
    return {
        'id': a.pk, 'modo': a.modo, 'item': a.item, 'detalhes': a.detalhes, 'criado_por': pessoa_nome(a.criado_por),
        'criado_em': iso(a.criado_em), 'indicadores': a.indicadores or [],
        'pedido': {'id': a.pedido_id, 'titulo': a.pedido.titulo} if a.pedido_id else None,
        'resultado': ({**ex, 'resumo': r.get('resumo', ''), 'unidade': r.get('unidade', ''),
                       'confianca_nivel': r.get('confianca', ''), 'recomendacao': r.get('recomendacao', ''),
                       'premissas': r.get('premissas') or [], 'fatores': r.get('fatores') or [],
                       'ressalvas': r.get('ressalvas') or []} if ex else None),
    }


def _detalhe(request, pk):
    """A ficha, com os dados que ``views.detalhe`` mostra."""
    p = get_object_or_404(P.objects.select_related('criado_por', 'opcao_aprovada', 'decidido_por'), pk=pk)
    opcoes = list(p.opcoes.prefetch_related('anexos'))
    menor = min((o.menor_valor for o in opcoes if o.menor_valor is not None), default=None)
    votos = list(p.votos.select_related('user', 'opcao'))
    meu = next((v for v in votos if v.user_id == request.user.pk), None)
    analises = p.analises.select_related('criado_por', 'pedido')
    ultima = analises.first()
    return {
        **_resumo(p), 'descricao': p.descricao, 'enviado_em': iso(p.enviado_em),
        'anexos': [{'id': f'p:{a.pk}', 'nome': a.titulo, 'url': link(request, 'orcamentos_compras_anexo', f'p:{a.pk}')} for a in p.anexos.all()],
        # Quem respondeu, do mais novo ao mais antigo (29/12/2026): cada voto, resposta definitiva e reabertura.
        'rastro': [{'id': r.pk, 'pessoa': r.nome or None, 'tipo': r.tipo, 'tipo_nome': r.get_tipo_display(), 'resposta': r.resposta or None,
                    'resposta_nome': r.rotulo if r.resposta else None, 'opcao': r.fornecedor or None, 'comentario': r.comentario,
                    'origem': r.get_origem_display() or None, 'em': iso(r.em)} for r in p.respostas.all()],
        'decisao': ({'por': pessoa_nome(p.decidido_por), 'em': iso(p.decidido_em), 'comentario': p.decisao_obs,
                     'opcao': p.opcao_aprovada_id} if p.status != P.PENDENTE else None),
        'opcoes': [{
            'id': o.pk, 'ordem': o.ordem, 'fornecedor': o.fornecedor, 'avista': num(o.valor_avista),
            'parcelado': num(o.valor_parcelado), 'parcelas': o.parcelas, 'valor_parcela': num(o.valor_parcela),
            'menor_valor': num(o.menor_valor), 'prazo': o.prazo_entrega, 'observacao': o.observacao,
            'menor_preco': len(opcoes) > 1 and menor is not None and o.menor_valor == menor,
            'escolhida': o.pk == p.opcao_aprovada_id, 'anexos': _anexos_da_opcao(request, o),
        } for o in opcoes],
        'placar': servicos.placar(p),
        'votos': [{'id': v.pk, 'pessoa': pessoa_nome(v.user), 'resposta': v.resposta,
                   'resposta_nome': v.get_resposta_display(), 'opcao': v.opcao.fornecedor if v.opcao else None,
                   'comentario': v.comentario} for v in votos],
        'meu_voto': {'resposta': meu.resposta, 'opcao': meu.opcao_id} if meu else None,
        'observacoes': [{'id': o.pk, 'texto': o.texto, 'sistema': o.sistema, 'por': pessoa_nome(o.user),
                         'minha': o.user_id == request.user.pk, 'em': iso(o.em)}
                        for o in p.observacoes.select_related('user')],
        'analise': _analise(ultima) if ultima else None, 'n_analises': analises.count() if ultima else 0,
        'prioridades': _opcoes(P.PRIORIDADES), 'respostas': _opcoes(P.RESPOSTAS), 'acesso': _acesso(request.user),
    }


# ── Lista, lançar e ficha ────────────────────────────────────────────────────
@api()
def lista(request):
    """GET ?aba=&prioridade=&q=&pagina= — as abas, os filtros e a ordem de ``views.lista``."""
    qp = request.query_params
    filtros = {a[0]: a[3] for a in web.ABAS}
    aba = qp.get('aba') if qp.get('aba') in filtros else 'pendentes'
    qs = (P.objects.filter(filtros[aba]).select_related('criado_por', 'opcao_aprovada')
          .annotate(n_votos=Count('votos', distinct=True), n_opcoes=Count('opcoes', distinct=True),
                    n_obs=Count('observacoes', filter=Q(observacoes__sistema=False), distinct=True)))
    if qp.get('prioridade') in dict(P.PRIORIDADES):
        qs = qs.filter(prioridade=qp['prioridade'])
    busca = (qp.get('q') or '').strip()
    if busca:
        # Por id: um join com as opções depois da contagem mudaria o número de orçamentos.
        achados = P.objects.filter(Q(titulo__icontains=busca) | Q(descricao__icontains=busca)
                                   | Q(opcoes__fornecedor__icontains=busca)).values('pk')
        qs = qs.filter(pk__in=achados)
    pedidos = list(qs)
    if aba in ('pendentes', 'paralisados'):
        pedidos.sort(key=lambda p: (P.PESO_PRIORIDADE.get(p.prioridade, 9), p.criado_em))
    itens, paginacao = pagina(request, pedidos, 40)
    return Response({
        'aba': aba,
        'abas': [{'chave': c, 'rotulo': r, 'total': P.objects.filter(q).count()} for c, r, _i, q in web.ABAS],
        'prioridades': _opcoes(P.PRIORIDADES), 'tem_grupo': bool(ConfigCompras.atual().grupo_jid),
        'acesso': _acesso(request.user), **paginacao,
        'pedidos': [{**_resumo(p), 'n_opcoes': p.n_opcoes, 'n_votos': p.n_votos, 'n_obs': p.n_obs} for p in itens],
    })


@api(('GET', 'POST'))
def novo(request):
    """GET: o que o formulário pede. POST multipart com os nomes da web (titulo, descricao, prioridade,
    opcao-N-fornecedor/avista/parcelado/parcelas/prazo/obs, opcao-N-arquivo e descricao-arquivo repetidos e enviar_whatsapp 1|0)."""
    if not pode_lancar(request.user):
        return erro('Só o gestor do módulo lança orçamentos.', status.HTTP_403_FORBIDDEN)
    if request.method == 'GET':
        return Response({
            'prioridades': _opcoes(P.PRIORIDADES), 'max_opcoes': servicos.MAX_OPCOES,
            'max_anexos': servicos.MAX_ANEXOS, 'max_mb': servicos.MAX_MB_ANEXO,
            'extensoes': list(servicos.EXTENSOES_ANEXO), 'tem_grupo': bool(ConfigCompras.atual().grupo_jid),
            'ia_configurada': ap.chave_configurada(),
        })
    corpo = corpo_da_web(request)
    try:
        pedido = servicos.criar_pedido(corpo, request.FILES, request.user)
    except servicos.Invalido as e:
        return erro(str(e))
    if corpo.get('enviar_whatsapp', '1') == '1':
        servicos.enviar_para_o_grupo(pedido)
        mensagem = f'Orçamento #{pedido.pk} lançado e enviado para o grupo de compras.'
    else:
        mensagem = f'Orçamento #{pedido.pk} lançado (sem enviar para o WhatsApp).'
    return Response({'mensagem': mensagem, 'avisos': [], 'id': pedido.pk}, status=status.HTTP_201_CREATED)


@api()
def detalhe(request, pk):
    return Response(_detalhe(request, pk))


@api(('POST',))
def acao(request, pk):
    """POST {acao: observar|votar|decidir|reabrir|reenviar|prioridade, …} — ``views.acao``."""
    get_object_or_404(P, pk=pk)
    _resposta, mensagens = chamar_web(request, web.acao, pk)
    return resposta_da_web(mensagens, pedido=_detalhe(request, pk))


@api(('POST',))
def analisar_pedido(request, pk):
    """POST — "Analisar com IA" da ficha (``views.analisar_pedido``)."""
    get_object_or_404(P, pk=pk)
    _resposta, mensagens = chamar_web(request, web.analisar_pedido, pk)
    return resposta_da_web(mensagens, pedido=_detalhe(request, pk))


# ── Análise de preços com IA ─────────────────────────────────────────────────
@api(('GET', 'POST'))
def analises(request):
    """GET ?modo=PRE|POS&q= — o histórico (60 mais recentes). POST {item, detalhes, cot-N-*} — análise avulsa."""
    if request.method == 'POST':
        corpo = corpo_da_web(request)
        try:
            a = ap.analisar(corpo.get('item'), corpo.get('detalhes'), ap.cotacoes_do_form(corpo), usuario=request.user)
        except ap.IAIndisponivel as e:
            return erro(str(e))
        return Response({'mensagem': 'Análise pronta.', 'avisos': [], 'analise': _analise(a)},
                        status=status.HTTP_201_CREATED)
    qs = AnalisePreco.objects.select_related('criado_por', 'pedido')
    if request.query_params.get('modo') in dict(AnalisePreco.MODOS):
        qs = qs.filter(modo=request.query_params['modo'])
    busca = (request.query_params.get('q') or '').strip()
    if busca:
        qs = qs.filter(Q(item__icontains=busca) | Q(detalhes__icontains=busca))
    return Response({
        'ia_configurada': ap.chave_configurada(), 'modos': _opcoes(AnalisePreco.MODOS),
        'historico': [{'id': a.pk, 'modo': a.modo, 'item': a.item, 'pedido': a.pedido_id,
                       'n_cotacoes': len(a.cotacoes or []), 'preco_justo': (a.resultado or {}).get('preco_justo'),
                       'criado_por': pessoa_nome(a.criado_por), 'criado_em': iso(a.criado_em)} for a in qs[:60]],
    })


@api()
def indicadores(_request):
    """Os indicadores de hoje. À parte do histórico: sem cache, as fontes públicas podem levar segundos."""
    return Response({'indicadores': ap.indicadores()})


@api()
def analise(_request, pk):
    return Response(_analise(get_object_or_404(AnalisePreco.objects.select_related('criado_por', 'pedido'), pk=pk)))


# ── Configurações (SUPERADMIN) ───────────────────────────────────────────────
@api(('GET', 'POST'))
def configuracoes(request):
    """GET ?atualizar=1 — grupo do WhatsApp e pessoas. POST {acao: grupo|acesso|remover, …} — ``views.configuracoes``."""
    if not pode_configurar(request.user):
        return erro('Só o SUPERADMIN mexe nas configurações.', status.HTTP_403_FORBIDDEN)
    if request.method == 'POST':
        _resposta, mensagens = chamar_web(request, web.configuracoes)
        return resposta_da_web(mensagens)
    from orcamentos_compras.views_grupos import grupos_do_whatsapp
    grupos, erro_grupos = grupos_do_whatsapp(atualizar=request.query_params.get('atualizar') == '1')
    config = ConfigCompras.atual()
    acessos = list(AcessoCompras.objects.select_related('user', 'user__sector'))

    def pessoa(u):
        return {'id': u.pk, 'nome': pessoa_nome(u), 'setor': u.sector.name if u.sector_id else None}
    return Response({
        'grupo': {'jid': config.grupo_jid, 'nome': config.grupo_nome or config.grupo_jid},
        'grupos': [{'id': g['id'], 'nome': g['nome'], 'membros': g.get('membros')} for g in grupos],
        'erro_grupos': erro_grupos or None, 'papeis': _opcoes(AcessoCompras.PAPEIS),
        'acessos': [{'id': a.pk, 'pessoa': pessoa(a.user), 'papel': a.papel, 'papel_nome': a.get_papel_display()}
                    for a in acessos],
        'candidatos': [pessoa(u) for u in User.objects.filter(is_active=True)
                       .exclude(pk__in=[a.user_id for a in acessos]).select_related('sector')
                       .order_by('first_name', 'last_name')],
    })


urlpatterns = [
    path('', lista, name='m_orcamentos_compras'),
    path('novo/', novo, name='m_orcamentos_compras_novo'),
    path('configuracoes/', configuracoes, name='m_orcamentos_compras_configuracoes'),
    path('analise-precos/', analises, name='m_orcamentos_compras_analises'),
    path('analise-precos/indicadores/', indicadores, name='m_orcamentos_compras_indicadores'),
    path('analise-precos/<int:pk>/', analise, name='m_orcamentos_compras_analise'),
    path('<int:pk>/', detalhe, name='m_orcamentos_compras_detalhe'),
    path('<int:pk>/acao/', acao, name='m_orcamentos_compras_acao'),
    path('<int:pk>/analisar/', analisar_pedido, name='m_orcamentos_compras_analisar'),
]
