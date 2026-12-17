"""Cartões no app — lançar gasto (views.gasto_create) e a IA do comprovante (views.gasto_analyze).

- ``<pk>/gasto/analisar/`` (multipart): ``foto`` (até 6, foto ou PDF, da câmera, da galeria ou de arquivo),
  ``manual_text`` e ``mercadinho``. Roda a view da web, que chama ``cartoes.ai.analyze_expense`` — a IA
  insiste em rodadas até sair valor, categoria e descrição, e PDF vai como texto + página em imagem. Nada é
  gravado: a resposta é a mesma do fetch da tela web (valor, estabelecimento, documento, data, categoria,
  descricao, parcelas, itens, tentativas, faltou…; ``error`` quando a IA não respondeu).
- ``<pk>/gasto/`` (multipart): os campos do formulário da web (valor, parcelas, data_gasto, estabelecimento,
  documento_estabelecimento, categoria_gasto, descricao, mercadinho, itens_json, resgates_json, ia_dados) e os
  comprovantes em ``foto``. Mesma validação, mesmo ``GastoComprovante`` e o mesmo chamado na categoria 99.
- Compra misturada (16/12/2026): cada item de ``itens_json`` pode levar ``mercadinho`` (true/false; sem a marca é do
  Mercadinho). ``gasto/<id>/itens/`` (POST ``fora`` = posições dos itens que NÃO são do Mercadinho) separa depois de
  lançado pela view da web (``views.gasto_itens``), e o chamado acompanha se ninguém editou o texto dele.
- ``mercadinho/resgates/?q=`` (14/12/2026): as compras do Mercadinho para ligar ao gasto (por ID, comprador ou
  prêmio) e as duas taxas de conversão; ``mercadinho/taxas/`` (POST fora, rede): só o SUPERADMIN muda.
"""
import json

from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils.datastructures import MultiValueDict
from rest_framework import status
from rest_framework.response import Response

from cartoes import views as web
from cartoes import mercadinho as regras_mercadinho
from cartoes.models import Cartao, ConfigMercadinho, Gasto
from cartoes.permissions import can_manage_cartao, is_superadmin

from .. import dados
from ..arquivos import link
from .cartoes_comum import api, chamar_web, corpo_da_web, dia, erro, nome, num, resposta_da_web

MAX_COMPROVANTES = web.MAX_COMPROVANTES


def gasto_completo(request, g):
    """Um gasto do extrato, com os comprovantes por link assinado (o app abre dentro dele)."""
    comprovantes = [{'id': c.pk, 'nome': c.nome_original or 'comprovante', 'pdf': c.e_pdf,
                     'url': link(request, 'cartoes_comprovante', c.pk)} for c in g.comprovantes.all()]
    ia = g.ia_dados if isinstance(g.ia_dados, dict) else {}
    return {
        'id': g.pk, 'data': dia(g.data_gasto), 'valor': num(g.valor), 'parcelas': g.parcelas or 1,
        'parcelas_texto': g.parcelas_texto, 'estabelecimento': g.estabelecimento,
        'documento': g.documento_estabelecimento, 'categoria': g.categoria_gasto, 'descricao': g.descricao,
        'mercadinho': g.mercadinho,
        'resgates': [{'id': r.numero, 'comprador': r.comprador, 'premio': r.premio, 'confiancas': num(r.confiancas),
                      'valor_reais': num(r.valor_reais)} for r in g.resgates.all()],
        'origem': g.origem, 'lancado_por': nome(g.criado_por),
        'criado_em': dados.iso(g.created_at),
        'chamado': ({'id': g.ticket_id, 'status': g.ticket.status, 'status_nome': g.ticket.get_status_display()}
                    if g.ticket_id else None),
        'comprovantes': comprovantes,
        'foto': link(request, 'cartoes_foto', g.pk) if (g.foto and not comprovantes) else None,
        'itens': g.itens or [],
        # Compra do Mercadinho com outras coisas: as duas partes (somam o valor do gasto) ou None sem mistura.
        'separacao': _separacao(g),
        'pode_separar': bool(g.mercadinho and g.itens),
        'comprovante_perdido': ia.get('comprovante_perdido') or None,
    }


def _separacao(g):
    separado = g.separacao
    if not separado:
        return None
    return {'mercadinho': num(separado['mercadinho']), 'outros': num(separado['outros']),
            'n_mercadinho': len(separado['itens_mercadinho']), 'n_outros': len(separado['itens_outros'])}


def _cartao(request, pk):
    cartao = get_object_or_404(Cartao, pk=pk)
    if not can_manage_cartao(request.user, cartao):
        return None, erro('Você não tem acesso a este cartão.', status.HTTP_403_FORBIDDEN)
    return cartao, None


def _comprovantes(request):
    # A view da web lê ``request.FILES.getlist('foto')``: precisa ser MultiValueDict.
    return MultiValueDict({'foto': list(request.FILES.getlist('foto'))[:MAX_COMPROVANTES]})


@api(('POST',))
def analisar(request, pk):
    """POST multipart — a IA lê os comprovantes e/ou o texto e devolve os campos (nada é gravado)."""
    cartao, negado = _cartao(request, pk)
    if negado:
        return negado
    resposta, _mensagens = chamar_web(request, web.gasto_analyze, cartao.pk, arquivos=_comprovantes(request))
    try:
        conteudo = json.loads(resposta.content or b'{}')
    except ValueError:
        conteudo = {}
    if resposta.status_code != 200:
        return erro(conteudo.get('error') or 'Não foi possível analisar agora.', resposta.status_code)
    return Response(conteudo)


@api(('POST',))
def lancar(request, pk):
    """POST multipart — lança o gasto e abre o chamado (views.gasto_create)."""
    cartao, negado = _cartao(request, pk)
    if negado:
        return negado
    corpo = corpo_da_web(request)
    # A caixa do Mercadinho na web manda "on"; o app manda true/1.
    corpo['mercadinho'] = 'on' if str(corpo.get('mercadinho') or '').lower() in ('1', 'true', 'on', 'sim') else ''
    if isinstance(request.data, dict):
        for campo in ('itens_json', 'resgates_json', 'ia_dados'):
            valor = request.data.get(campo)
            if isinstance(valor, (list, dict)):
                corpo[campo] = json.dumps(valor)
    antes = Gasto.objects.filter(cartao=cartao).order_by('-pk').values_list('pk', flat=True).first() or 0
    resposta, mensagens = chamar_web(request, web.gasto_create, cartao.pk, post=corpo, arquivos=_comprovantes(request))
    gasto = (Gasto.objects.filter(cartao=cartao, pk__gt=antes, criado_por=request.user)
             .select_related('ticket', 'criado_por').prefetch_related('comprovantes', 'resgates').order_by('-pk').first())
    if resposta.status_code != 302 or gasto is None:
        return resposta_da_web(mensagens or [('error', 'Não foi possível lançar o gasto.')])
    return resposta_da_web(mensagens, codigo_ok=status.HTTP_201_CREATED, gasto=gasto_completo(request, gasto))


@api(('POST',))
def separar_itens(request, gasto_id):
    """POST {fora: [posições]} — quais itens do gasto já lançado não são do Mercadinho (views.gasto_itens)."""
    gasto = get_object_or_404(Gasto, pk=gasto_id)
    if not can_manage_cartao(request.user, gasto.cartao):
        return erro('Você não tem acesso a este cartão.', status.HTTP_403_FORBIDDEN)
    bruto = request.data.get('fora') if isinstance(request.data, dict) else None
    if isinstance(bruto, (list, tuple)):
        fora = ','.join(str(int(n)) for n in bruto if str(n).isdigit())
    else:
        fora = str(bruto or '')
    resposta, _mensagens = chamar_web(request, web.gasto_itens, gasto.pk, post={'fora': fora})
    conteudo = json.loads(resposta.content or b'{}')
    if resposta.status_code != 200:
        return erro(conteudo.get('error') or 'Não foi possível separar os itens.', resposta.status_code)
    g = (Gasto.objects.select_related('ticket', 'criado_por').prefetch_related('comprovantes', 'resgates').get(pk=gasto.pk))
    return Response({'ok': True, 'mensagem': 'Itens separados.', 'avisos': [], 'gasto': gasto_completo(request, g)})


def _taxas():
    config = ConfigMercadinho.atual()
    return {'fora': num(config.taxa_fora), 'rede': num(config.taxa_rede)}


@api()
def mercadinho_resgates(request):
    """views.mercadinho_resgates + as taxas, para o app fazer a mesma conta da tela (o servidor refaz ao gravar)."""
    achados = regras_mercadinho.buscar_resgates(request.query_params.get('q'))
    return Response({'resgates': regras_mercadinho.para_a_tela(achados), 'taxas': _taxas(),
                     'pode_mudar_taxas': is_superadmin(request.user), 'maximo': regras_mercadinho.MAX_RESGATES})


@api(('POST',))
def mercadinho_taxas(request):
    """views.mercadinho_taxas: quantas Confianças valem R$ 1,00. Vale para os próximos gastos."""
    resposta, _mensagens = chamar_web(request, web.mercadinho_taxas)
    conteudo = json.loads(resposta.content or b'{}')
    if resposta.status_code != 200:
        return erro(conteudo.get('error') or 'Não foi possível salvar.', resposta.status_code)
    return Response({'ok': True, 'mensagem': 'Salvo: vale para os próximos gastos.', 'taxas': _taxas()})


urlpatterns = [
    path('mercadinho/resgates/', mercadinho_resgates, name='m_cartoes_mercadinho_resgates'),
    path('mercadinho/taxas/', mercadinho_taxas, name='m_cartoes_mercadinho_taxas'),
    path('<int:pk>/gasto/', lancar, name='m_cartoes_gasto'),
    path('<int:pk>/gasto/analisar/', analisar, name='m_cartoes_gasto_analisar'),
    path('gasto/<int:gasto_id>/itens/', separar_itens, name='m_cartoes_gasto_itens'),
]
