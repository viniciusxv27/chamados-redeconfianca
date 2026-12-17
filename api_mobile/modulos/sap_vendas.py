"""Visão SAP no app — "Todas as vendas" (a /sap/vendas/ da web, 17/12/2026).

- Quem entra: todo mundo que entra na Visão SAP (o gate do módulo), como a aba da web.
- A conta é a PRÓPRIA view da web (``auditoria_sap.views_vendas.vendas``), lida pelo contexto que ela entregaria
  ao template (``contexto_da_tela``): escopo (SUPERADMIN/liberação veem a rede; gerente e consultor só a loja do
  setor principal, ignorando ``?loja``), filtros, dash, itens de 50 em 50 e o "levou junto" do Projeto Varejo
  (``vendas_sap.junto_do_varejo`` pelo ``_junto`` da view). Aqui só vira JSON.
- Mesmos parâmetros da URL da web: ``de``, ``ate`` (sem os dois = mês atual; vazios = tudo), ``q``, ``tipo``,
  ``loja``, ``nf``, ``pagamento`` e ``pagina``.
- SAP fora do ar: 200 com ``erro`` (a web mostra o aviso no lugar da lista).
"""
from django.urls import path
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response

from auditoria_sap import vendas_sap as vs
from auditoria_sap import views_vendas as web

from .sap import AUTH, PERM, contexto_da_tela, num


def _dia(valor):
    valor = vs._dia(valor)
    return valor.isoformat() if hasattr(valor, 'isoformat') else (str(valor) if valor else None)


def _texto(valor):
    return valor or None


def _item(l):
    """Um item da ZS103 (``vendas_sap._linha``)."""
    return {
        'id': l.get('id'),
        'data': _dia(l.get('data')),
        'ordem': _texto(l.get('ordem')),
        'nota': _texto(l.get('nota')),
        'tipo': _texto(l.get('tipo')),
        'categoria': l.get('categoria') or 'normal',
        'categoria_rotulo': l.get('categoria_rotulo') or vs.ROTULO_NORMAL,
        'sem_nf': bool(l.get('sem_nf')),
        'status_nf': _texto(l.get('status_nf')),
        'escritorio': _texto(l.get('escritorio')),
        'loja': _texto(l.get('loja')),
        'cliente': _texto(l.get('cliente')),
        'cpf': _texto(l.get('cpf')),
        'material': _texto(l.get('material')),
        'cod_mat': _texto(l.get('cod_mat')),
        'imei': _texto(l.get('imei')),
        'valor_bruto': num(l.get('valor_bruto')),
        'desconto': num(l.get('desconto')),
        'valor': num(l.get('valor')),
        'pagamento': _texto(l.get('pagamento')),
        'vendedor': _texto(l.get('vendedor')),
    }


def _junto(j):
    if not j:
        return None
    return {
        'produtos': [_item(p) for p in j.get('produtos') or []],
        'servicos': [{'servico': s['servico'], 'venda': s['venda'], 'cancelado': bool(s['cancelado'])}
                     for s in j.get('servicos') or []],
        'sem_vivogo': bool(j.get('sem_vivogo')),
        'n_produtos': j.get('n_produtos') or 0,
        'n_servicos': j.get('n_servicos') or 0,
        'valor_produtos': num(j.get('valor_produtos')) or 0,
        'nada': bool(j.get('nada')),
        'cpf': j.get('cpf') or None,
        'dia': _dia(j.get('dia')),
    }


def _linha(l):
    return {**_item(l), 'junto': _junto(l.get('junto')), 'junto_fim': bool(l.get('junto_fim'))}


def _dash(d):
    if not d:
        return None

    def contas(c):
        return {'vendas': c.get('vendas') or 0, 'itens': c.get('itens') or 0, 'valor': num(c.get('valor')) or 0}

    return {
        'cartoes': [{'chave': c['chave'], 'rotulo': c['rotulo'], 'codigos': c['codigos'], 'sem_nf': c.get('sem_nf') or 0,
                     **contas(c)} for c in d.get('cartoes') or []],
        **contas(d),
        'sem_nf': d.get('sem_nf') or 0,
        'valor_sem_nf': num(d.get('valor_sem_nf')) or 0,
    }


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def vendas(request):
    ctx = contexto_da_tela(web.vendas, request)
    f = ctx['filtros']
    opcoes = ctx.get('opcoes') or {}
    ultima = opcoes.get('ultima_carga')
    return Response({
        'resultados': [_linha(l) for l in ctx['linhas']],
        'pagina': ctx['pagina'],
        'paginas': ctx['paginas'],
        'total': ctx['total'],
        'tem_mais': ctx['proxima'] is not None,
        'por_pagina': vs.POR_PAGINA,
        'dash': _dash(ctx['dash']),
        'filtros': {**f, 'de': f['de'].isoformat() if f['de'] else None, 'ate': f['ate'].isoformat() if f['ate'] else None},
        'categorias': [{'valor': c, 'rotulo': r} for c, r in ctx['categorias']],
        'tipos': [{'valor': t, 'rotulo': t} for t in opcoes.get('tipos') or []] + [{'valor': 'SEM', 'rotulo': '(sem código)'}],
        'pagamentos': [{'valor': p, 'rotulo': p} for p in opcoes.get('pagamentos') or []],
        'lojas': [{'valor': e, 'rotulo': n} for e, n in ctx['lojas']],
        'ultima_carga': ultima.isoformat() if hasattr(ultima, 'isoformat') else (str(ultima) if ultima else None),
        've_a_rede': bool(ctx['ve_a_rede']),
        'loja_do_usuario': ctx['loja_do_usuario'] or None,
        'sem_loja': bool(ctx['sem_loja']),
        'varejo_aberto': bool(ctx['varejo_aberto']),
        'tem_filtro': bool(ctx['tem_filtro']),
        'erro': ctx['erro'] or None,
    })


urlpatterns = [
    path('vendas/', vendas, name='m_sap_vendas'),
]
