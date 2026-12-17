"""Módulo Vendas no app (/api/mobile/v1/m/vendas/).

O que vai para o balcão, pelo celular:

- **Resumo** (``/``): o que a pessoa pode fazer em Vendas + os números do topo do
  dashboard da web (``vendas.views._indicadores``) no período escolhido.
- **Vendas** (``/vendas/``, ``/vendas/<id>/``): a lista e o detalhe, no recorte da web
  (``vendas.permissions.vendas_do_usuario`` via ``vendas.views._filtrar_vendas``).
- **Tabela de preços** (``/precos/``, ``/precos/<id>/``): o catálogo da web
  (``vendas.views.precos``): busca de ``vendas/busca.py``, preço e matriz de
  ``vendas.views._resumo_de_preco``, SKU por cor de ``vendas.slv.skus_do_item``.
- **Clientes** (``/clientes/``, ``/clientes/<cpf>/``): só com "Consultar clientes",
  no recorte de ``vendas.views_clientes.clientes_do_usuario``.
- **Orçamento** (``/orcamentos/``): o mesmo do /orcamentos/ do portal
  (``vendas/orcamentos.py``: ler_campos → ja_enviado → criar). O servidor só grava;
  quem manda é o WhatsApp do próprio aparelho (``Orcamento.link_whatsapp_app``).

- **Lançar venda** (``/lancar/…``): em ``vendas_lancar.py`` — o mesmo caminho da tela /vendas/nova/.
- **Resultado, Painel Diário e Parciais**: em ``vendas_resultado.py``.
- **Auditoria D-1** (esteira e "minhas"): em ``vendas_d1.py``.
- **Acessos, parâmetros, editar/excluir, exportar, importar**: em ``vendas_gestao.py``.
"""
import copy
from collections import Counter
from decimal import Decimal

from django.core.paginator import Paginator
from django.db.models import Case, Count, IntegerField, Q, When
from django.http import QueryDict
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response

from vendas.permissions import can_access_vendas, is_superadmin, pode, ve_rede

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from . import permissao


def pode_entrar(user):
    """A porta da web: ``@exige('modulo.ver')`` do dashboard (vendas/views.py:103) e o
    ``vendas_liberado`` do menu (vendas/context_processors.py:12) — SUPERADMIN ou AcessoVendas
    com "Ver módulo" (vendas/permissions.py:93)."""
    return can_access_vendas(user)


MODULO = {'rotulo': 'Vendas', 'descricao': 'Tabela de preços, orçamento e suas vendas',
          'icone': 'cart-outline', 'cor': '#F39C12', 'pode_entrar': pode_entrar}

AUTH = [TokenMobileAuthentication]
PERM = [permissao('vendas')]
POR_PAGINA = 20


# ── Apoio ─────────────────────────────────────────────────────────────────────

def _num(valor):
    return None if valor is None else float(valor)


def _pagina(request, itens):
    """Lista ou queryset → (itens da página, meta) no formato das outras telas do app."""
    try:
        numero = max(int(request.query_params.get('pagina') or 1), 1)
    except ValueError:
        numero = 1
    paginador = Paginator(itens, POR_PAGINA)
    if numero > paginador.num_pages:
        return [], {'pagina': numero, 'total': paginador.count, 'tem_mais': False}
    pagina = paginador.page(numero)
    return list(pagina.object_list), {'pagina': numero, 'total': paginador.count, 'tem_mais': pagina.has_next()}


def _pedido_web(request, **params):
    """O HttpRequest da web com outro GET: para chamar o filtro da tela do portal sem reescrevê-lo."""
    web = copy.copy(request._request)
    q = QueryDict(mutable=True)
    q.update({k: str(v) for k, v in params.items() if v not in (None, '')})
    web.GET = q
    web.user = request.user
    return web


def _periodo(valor):
    """hoje | mes (padrão) | todos → date_from do filtro da web."""
    hoje = timezone.localdate()
    if valor == 'hoje':
        return 'hoje', hoje
    if valor == 'todos':
        return 'todos', None
    return 'mes', hoje.replace(day=1)


def _escopo(request):
    """Quem vê a rede escolhe: minhas, minha loja ou a rede. Quem não vê fica no recorte dele.

    São os filtros ``vendedor`` e ``loja`` da tela da web, aplicados DEPOIS do recorte
    (vendas/views.py:56): nenhum parâmetro alarga o que a pessoa enxerga.
    """
    user = request.user
    if not ve_rede(user):
        return 'minhas', {}
    escolha = request.query_params.get('escopo') or 'rede'
    if escolha == 'minhas':
        return 'minhas', {'vendedor': user.pk}
    if escolha == 'loja' and user.sector_id:
        return 'loja', {'loja': user.sector_id}
    return 'rede', {}


def _filtros_da_web(request):
    """(período, escopo, {filtros do GET da tela}): o que o app manda nos nomes que ``_filtrar_vendas`` lê.

    ``de``/``ate`` (AAAA-MM-DD) mandam no período; loja, vendedor, serviço, comprovante e número fictício são
    os filtros da tela, sempre DEPOIS do recorte da pessoa.
    """
    g = request.query_params
    de, ate = (g.get('de') or '').strip(), (g.get('ate') or '').strip()
    if de or ate:
        periodo, inicio = 'datas', de
    else:
        periodo, desde = _periodo(g.get('periodo'))
        inicio = desde.isoformat() if desde else ''
    escopo, extra = _escopo(request)
    filtros = {'search': (g.get('busca') or '').strip(), 'date_from': inicio, 'date_to': ate,
               **{k: (g.get(k) or '').strip() for k in ('loja', 'vendedor', 'servico', 'comprovante', 'tipo_venda', 'fake', 'editado')}}
    filtros.update(extra)
    return periodo, escopo, filtros


def _vendas_filtradas(request):
    from vendas.views import _filtrar_vendas
    periodo, escopo, filtros = _filtros_da_web(request)
    qs, _f, _q = _filtrar_vendas(_pedido_web(request, **filtros))
    return qs, periodo, escopo


def _pode_painel(user):
    from vendas import painel_acesso as pa
    try:
        return pa.pode_ver(user) and pa.escopo(user)[1] is not None
    except Exception:  # noqa: BLE001 — o resumo do módulo no app nunca cai por causa do Painel
        return is_superadmin(user)


def _pode(user):
    from orcamentos.permissoes import pode_usar
    return {
        'rede': ve_rede(user),
        'clientes': pode(user, 'clientes.ver'),
        'lancar': pode(user, 'vendas.lancar'),
        # Orçamento é o módulo /orcamentos/ do portal: vale a porta dele (orcamentos/views.py:39).
        'orcamentos': pode_usar(user),
        'superadmin': is_superadmin(user),
        # Telas que abrem a página do portal dentro do app (os @exige de vendas/views.py).
        'exportar': pode(user, 'vendas.exportar'),
        'produtos_criar': pode(user, 'produtos.criar'),
        'produtos_importar': pode(user, 'produtos.importar'),
        'parametros': pode(user, 'parametros.gerenciar'),
        'clientes_sincronizar': pode(user, 'clientes.sincronizar'),
        # Painel Diário: quem o SUPERADMIN liberou, no recorte do cargo (vendas/painel_acesso.py, 17/12/2026).
        # O resto, só o SUPERADMIN (vendas/permissions.py so_superadmin e views_acessos).
        'painel': _pode_painel(user),
        'parciais': is_superadmin(user),
        'd1': is_superadmin(user),
        'acessos': is_superadmin(user),
        # Bundle (14/12/2026): importar as imagens das campanhas e conferir — só o SUPERADMIN (vendas/views_bundles.py).
        'bundles': is_superadmin(user),
    }


def _sem_permissao(mensagem):
    return Response({'erro': mensagem}, status=status.HTTP_403_FORBIDDEN)


# ── Resumo ────────────────────────────────────────────────────────────────────

@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def resumo(request):
    """Os números do topo do dashboard (vendas.views._indicadores), no período e no recorte."""
    from vendas.models import ImportacaoPrecos, VendaServico
    from vendas.views import _indicadores

    user = request.user
    qs, periodo, escopo = _vendas_filtradas(request)
    ind = _indicadores(qs, user)
    tipos = dict(VendaServico.TIPOS)
    ultima = ImportacaoPrecos.objects.filter(erro='').order_by('-quando').first()
    saida = {
        'pode': _pode(user),
        'loja': user.sector.name if user.sector_id else None,
        'periodo': periodo,
        'escopo': escopo,
        'tabela_atualizada_em': dados.iso(ultima.quando) if ultima else None,
        'indicadores': {
            'total': _num(ind['kpi_total']), 'quantidade': ind['kpi_quantidade'], 'ticket': _num(ind['kpi_ticket']),
            'pecas': ind['kpi_pecas'], 'produtos': _num(ind['kpi_produtos']), 'servicos': _num(ind['kpi_servicos']),
            'hoje': ind['kpi_hoje'], 'no_mes': ind['kpi_no_mes'], 'fake': ind['kpi_fake'],
            'delta': _num(ind['kpi_delta']),
            # Itens com valor final editado à mão (o aviso que vira filtro ``editado=1`` na lista, 16/12/2026).
            'editados': ind.get('kpi_editados') or 0,
        },
        'serie': [{'dia': d['dia'].isoformat(), 'n': d['n']} for d in ind['serie_dias'][-14:]],
        'top_produtos': [{'nome': p['nome_produto'], 'n': p['n'], 'total': _num(p['total'])}
                         for p in ind['top_produtos']],
        'por_tipo_servico': [{'tipo': s['tipo'], 'n': s['n'], 'delta': _num(s['delta'])}
                             for s in ind['por_tipo_servico']],
        'tipos_servico': [{'valor': k, 'rotulo': v} for k, v in tipos.items()],
    }
    if 'por_loja' in ind:               # o ranking só sai para quem vê a rede (vendas/views.py:218)
        saida['por_loja'] = [{'nome': x['nome'], 'n': x['n']} for x in ind['por_loja']]
        saida['por_vendedor'] = [{'nome': x['nome'], 'n': x['n']} for x in ind['por_vendedor']]
    return Response(saida)


# ── Vendas ────────────────────────────────────────────────────────────────────

def _edicoes(produtos):
    """Os itens com valor final editado à mão (o que o D-1 excluiu não entra), como a lista da web com ``editado=1``."""
    saida = []
    for p in produtos:
        if not p.valor_editado or p.d1_excluido:
            continue
        e = p.edicao_do_valor
        saida.append({'produto': p.nome_produto, 'qtde': p.qtde, 'calculado': _num(e['calculado']),
                      'ficou': _num(e['ficou']), 'diferenca': _num(e['dif']) if e['dif'] else None, 'abaixo': e['abaixo'],
                      'por': (p.editado_por.get_full_name() or p.editado_por.username) if p.editado_por_id else None})
    return saida


def _venda_resumo(v, rede, editados=False):
    produtos = list(v.produtos.all())
    servicos = list(v.servicos.all())
    itens = [p.nome_produto for p in produtos] + [s.plano_novo or s.servico for s in servicos]
    return {
        'id': v.pk,
        'data': dados.iso(v.data_venda),
        'cliente': v.cliente_nome or 'Sem cliente',
        'loja': (v.loja.name if v.loja_id else v.pdv_nome) or None,
        'vendedor': (v.vendedor.get_full_name() if v.vendedor_id else None) if rede else None,
        'total': _num(v.total),
        'total_servicos': _num(v.total_servicos) if servicos else None,
        'forma_pagamento': v.get_forma_pagamento_display() if v.forma_pagamento else None,
        'tipo_venda': v.tipo_venda or None,
        'itens': itens[:3],
        'mais_itens': max(len(itens) - 3, 0),
        'numero_fake': v.numero_fake,
        **({'editados': _edicoes(produtos)} if editados else {}),
    }


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def filtros(request):
    """As opções dos filtros da lista. Loja e vendedor só para quem vê a rede (os outros já estão no recorte deles)."""
    from users.models import Sector, User
    from vendas.models import Venda, VendaServico
    rede = ve_rede(request.user)
    return Response({
        'servicos': [{'valor': k, 'rotulo': r} for k, r in VendaServico.TIPOS],
        'comprovantes': [{'valor': str(k), 'rotulo': str(r)} for k, r in Venda.COMPROVANTE_CHOICES if k],
        'lojas': [{'valor': str(s.pk), 'rotulo': s.name} for s in Sector.objects.order_by('name')] if rede else [],
        'vendedores': [{'valor': str(u.pk), 'rotulo': u.get_full_name() or u.get_username()}
                       for u in User.objects.filter(is_active=True).order_by('first_name', 'last_name')] if rede else [],
    })


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def vendas(request):
    qs, periodo, escopo = _vendas_filtradas(request)
    editados = request.query_params.get('editado') == '1'
    qs = qs.order_by('-data_venda', '-id').prefetch_related('produtos__editado_por' if editados else 'produtos', 'servicos')
    itens, meta = _pagina(request, qs)
    rede = ve_rede(request.user)
    return Response({'resultados': [_venda_resumo(v, rede, editados) for v in itens], 'periodo': periodo,
                     'escopo': escopo, 'rede': rede, **meta})


def _historico(venda):
    from vendas.models import RegistroAlteracao
    from vendas.views import _lotes_do_historico
    from vendas import edicao
    lotes = _lotes_do_historico(RegistroAlteracao.objects.filter(venda_id=venda.pk, tipo__in=edicao.TIPOS_VENDA))
    return [{'quando': dados.iso(l['quando']), 'por': l['usuario_nome'], 'motivo': l['motivo'],
             'linhas': [{'campo': h.rotulo, 'item': getattr(h, 'item', ''), 'antes': h.antes, 'depois': h.depois}
                        for h in l['linhas']]}
            for l in lotes if not l['excluida']]


def _por_campo(venda):
    """Cada campo que já mudou na venda, com a linha do tempo (vendas/views.py ``_historico_por_campo``, 09/12/2026)."""
    from vendas.models import RegistroAlteracao
    from vendas.views import _historico_por_campo
    from vendas import edicao
    campos = _historico_por_campo(RegistroAlteracao.objects.filter(venda_id=venda.pk, tipo__in=edicao.TIPOS_VENDA))
    return [{'campo': c['rotulo'], 'item': c['item'], 'tipo': c['tipo'], 'original': c['original'], 'atual': c['atual'],
             'vezes': c['vezes'],
             'mudancas': [{'antes': m['antes'], 'depois': m['depois'], 'por': m['quem'], 'quando': dados.iso(m['quando']),
                           'motivo': m['motivo']} for m in c['mudancas']]}
            for c in campos]


def _d1_json(venda, user):
    """O que a auditoria D-1 decidiu da venda (o quadro do detalhe da web, vendas/views.py ``venda_detail``)."""
    from vendas.models import VerificacaoD1
    ver = VerificacaoD1.objects.filter(venda=venda).select_related('verificado_por').first()
    if ver is None:
        return None
    return {
        'status': ver.status, 'revertida': ver.revertida, 'em': dados.iso(ver.verificado_em),
        'por': (ver.verificado_por.get_full_name() or ver.verificado_por.get_username()) if ver.verificado_por_id else None,
        'contestar': user.pk in (venda.vendedor_id, venda.created_by_id) and ver.status == 'DIVERGENTE',
        'esteira': is_superadmin(user),
    }


def _lancamento_json(venda):
    from vendas.views import _lancamento
    lc = _lancamento(venda)
    return {'quando': dados.iso(lc['quando']), 'por': lc['quem'], 'data_venda': dados.iso(lc['data_venda']),
            'pdv': lc['pdv'] or None, 'vendedor': lc['vendedor'] or None}


POR_PAGINA_HISTORICO = 20


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def historico_geral(request):
    """GET ?venda=&acao=(lancamento|edicao|exclusao)&usuario=&pdv=&de=&ate=&pagina= — o /vendas/historico/ da web
    (só SUPERADMIN, 09/12/2026): lançamentos, edições e exclusões juntos, do mais novo para o mais antigo.
    Mesma conta de vendas/views.py ``historico`` (duas fontes ordenadas pela data, página de 20)."""
    from django.db.models import Max
    from django.utils.dateparse import parse_date

    from vendas import edicao
    from vendas.models import RegistroAlteracao, Venda
    from vendas.views import _lancamento, _lotes_do_historico

    if not is_superadmin(request.user):
        return Response({'erro': 'Só o SUPERADMIN vê o histórico geral.'}, status=status.HTTP_403_FORBIDDEN)
    g = request.query_params
    f = {k: (g.get(k) or '').strip() for k in ('venda', 'acao', 'usuario', 'pdv', 'de', 'ate')}
    de, ate = parse_date(f['de']) if f['de'] else None, parse_date(f['ate']) if f['ate'] else None

    qs = RegistroAlteracao.objects.filter(tipo__in=edicao.TIPOS_VENDA)
    if f['venda'].isdigit():
        qs = qs.filter(venda_id=int(f['venda']))
    if f['acao'] == 'exclusao':
        qs = qs.filter(lote__in=RegistroAlteracao.objects.filter(tipo='VENDA_EXCLUIDA').values('lote'))
    elif f['acao'] == 'edicao':
        qs = qs.exclude(tipo='VENDA_EXCLUIDA')
    if f['usuario']:
        qs = qs.filter(usuario_nome__icontains=f['usuario'])
    if f['pdv']:
        qs = qs.filter(pdv__icontains=f['pdv'])
    if de:
        qs = qs.filter(quando__date__gte=de)
    if ate:
        qs = qs.filter(quando__date__lte=ate)
    lotes_qs = qs.values('lote').annotate(ultimo=Max('quando')).order_by('-ultimo')
    if f['acao'] == 'lancamento':
        lotes_qs = lotes_qs.none()

    vendas_qs = Venda.objects.select_related('loja', 'vendedor', 'created_by')
    if f['venda'].isdigit():
        vendas_qs = vendas_qs.filter(pk=int(f['venda']))
    if f['usuario']:
        termo = f['usuario']
        vendas_qs = vendas_qs.filter(Q(created_by__first_name__icontains=termo) | Q(created_by__last_name__icontains=termo)
                                     | Q(created_by__email__icontains=termo))
    if f['pdv']:
        vendas_qs = vendas_qs.filter(Q(pdv_nome__icontains=f['pdv']) | Q(loja__name__icontains=f['pdv']))
    if de:
        vendas_qs = vendas_qs.filter(created_at__date__gte=de)
    if ate:
        vendas_qs = vendas_qs.filter(created_at__date__lte=ate)
    if f['acao'] in ('edicao', 'exclusao'):
        vendas_qs = vendas_qs.none()
    vendas_qs = vendas_qs.order_by('-created_at', '-id')

    try:
        numero = max(1, int(g.get('pagina') or 1))
    except ValueError:
        numero = 1
    total = lotes_qs.count() + vendas_qs.count()
    paginas = max(1, -(-total // POR_PAGINA_HISTORICO))
    if numero > paginas:
        return Response({'resultados': [], 'pagina': numero, 'total': total, 'tem_mais': False})
    ate_aqui = numero * POR_PAGINA_HISTORICO
    eventos = ([('edicao', x['ultimo'], x['lote']) for x in lotes_qs[:ate_aqui]]
               + [('lancamento', v.created_at, v) for v in vendas_qs[:ate_aqui]])
    eventos.sort(key=lambda e: e[1], reverse=True)
    eventos = eventos[ate_aqui - POR_PAGINA_HISTORICO:ate_aqui]
    lotes = {l['lote']: l for l in _lotes_do_historico(qs.filter(lote__in=[e[2] for e in eventos if e[0] == 'edicao']))}
    ids = [e[2].pk for e in eventos if e[0] == 'lancamento']
    totais = {v.pk: v for v in Venda.objects.filter(pk__in=ids).prefetch_related('produtos', 'servicos')}
    itens = []
    for tipo, _quando, alvo in eventos:
        if tipo == 'edicao':
            lote = lotes.get(alvo)
            if lote:
                itens.append({
                    'tipo': 'exclusao' if lote['excluida'] else 'edicao',
                    'quando': dados.iso(lote['quando']), 'por': lote['usuario_nome'], 'motivo': lote['motivo'],
                    'venda_id': lote['venda_id'], 'pdv': lote['pdv'] or None, 'resumo': lote.get('resumo') or None,
                    'linhas': [{'campo': h.rotulo, 'item': getattr(h, 'item', ''), 'antes': h.antes, 'depois': h.depois}
                               for h in lote['linhas']],
                })
            continue
        v = totais.get(alvo.pk, alvo)
        lc = _lancamento(alvo)
        itens.append({
            'tipo': 'lancamento', 'quando': dados.iso(lc['quando']), 'por': lc['quem'], 'motivo': '',
            'venda_id': v.pk, 'pdv': lc['pdv'] or None, 'vendedor': lc['vendedor'] or None,
            'cliente': v.cliente_nome or None, 'total': _num(v.total),
            'produtos': len(v.produtos.all()), 'servicos': len(v.servicos.all()),
        })
    return Response({'resultados': itens, 'pagina': numero, 'total': total, 'tem_mais': numero < paginas})


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def venda(request, pk):
    """O detalhe da web (vendas/views.py:226): mesmo recorte, então id alheio dá 404."""
    from vendas.models import Venda
    from vendas.permissions import vendas_do_usuario

    user = request.user
    v = get_object_or_404(
        vendas_do_usuario(user, Venda.objects.select_related('loja', 'vendedor', 'created_by')
                          .prefetch_related('produtos', 'servicos', 'pagamentos')), pk=pk)
    # Histórico: SUPERADMIN, quem vê a rede ou o vendedor/quem lançou (vendas/views.py:238).
    ve_historico = is_superadmin(user) or ve_rede(user) or user.pk in (v.vendedor_id, v.created_by_id)
    return Response({
        **_venda_resumo(v, True),
        'cliente_cpf': v.cliente_cpf or None,
        'cliente_telefone': v.cliente_telefone or None,
        'lancada_por': v.created_by.get_full_name() if v.created_by_id else None,
        'comprovante': v.get_comprovante_fiscal_display(),
        'desconto_pix': _num(v.desconto_pix) if v.desconto_pix else None,
        'vivo_mais': v.vivo_mais,
        'vivo_mais_percentual': _num(v.vivo_mais_percentual),
        'plano_anterior': v.plano_anterior_nome or None,
        'observacao': v.observacao or None,
        'produtos': [{
            'id': p.pk, 'nome': p.nome_produto, 'sku': p.sku or None, 'cor': p.cor or None,
            'serial': p.serial or None, 'qtde': p.qtde, 'valor': _num(p.valor_venda),
            'valor_sugerido': _num(p.valor_sugerido), 'regra': p.regra_preco or None,
            'valor_editado': p.valor_editado, 'prateleira_infinita': p.prateleira_infinita,
            'd1_excluido': p.d1_excluido,
            'renova': [r for r in (
                f'Renova Vini {p.renova_codigo}'.strip() if p.renova_vini else '',
                'Renova Alied' if p.renova_alied else '', 'Renova Assurant' if p.renova_assurant else '') if r],
        } for p in v.produtos.all()],
        'servicos': [{
            'id': s.pk, 'servico': s.servico, 'plano': s.plano_novo or None, 'valor': _num(s.valor_plano),
            'plano_anterior': s.plano_anterior_nome or None, 'valor_anterior': _num(s.valor_anterior),
            'delta': _num(s.delta), 'linha': s.numero_acesso or None, 'status': s.status_servico or None,
            'portabilidade': s.portabilidade, 'numero_fake': s.numero_fake,
            'data_instalacao': s.data_instalacao.isoformat() if s.data_instalacao else None,
            'ordem': s.numero_ordem or None, 'd1_excluido': s.d1_excluido,
        } for s in v.servicos.all()],
        'pagamentos': [{'forma': pg.get_forma_display(), 'valor': _num(pg.valor), 'parcelas': pg.parcelas,
                        'contrato': pg.contrato or None}
                       for pg in v.pagamentos.all()],
        'historico': _historico(v) if ve_historico else None,
        # 09/12/2026: o histórico de cada campo (o valor do lançamento e cada troca) e o próprio lançamento.
        'historico_por_campo': _por_campo(v) if ve_historico else None,
        'lancamento': _lancamento_json(v) if ve_historico else None,
        'd1': _d1_json(v, user),
        'pode_editar': is_superadmin(user),              # editar e excluir (vendas/views.py _so_superadmin)
        'url_web': f'/vendas/{v.pk}/',
    })


# ── Tabela de preços ──────────────────────────────────────────────────────────

def _abas():
    from vendas.views import ABAS_PRECOS
    return [{'valor': k, 'rotulo': r} for k, r, _icone in ABAS_PRECOS]


def _contados(contagem):
    return [{'valor': k, 'rotulo': f'{k} ({n})'} for k, n in sorted(contagem.items(), key=lambda x: x[0].lower())]


def _produto_resumo(item, resumo, consulta=''):
    from vendas import slv
    from vendas.busca import sku_digitado
    extra = item.extra if isinstance(item.extra, dict) else {}
    variantes = slv.skus_do_item(item)
    digitado = sku_digitado(consulta, variantes) if consulta and variantes else None
    return {
        'id': item.pk,
        'nome': item.nome,
        'categoria': item.categoria,
        'marca': extra.get('FABRICANTE') or extra.get('MARCA') or None,
        'tipo': extra.get('CATEGORIA') or None,
        'a_partir': _num(resumo['a_partir']),
        'pix': _num(resumo['pix']),
        'cores': len(variantes),
        'sku_digitado': digitado,
    }


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def precos(request):
    """O catálogo da web (vendas/views.py:635): ativos, sem PLANOS; busca de vendas/busca.py."""
    from vendas.busca import buscar
    from vendas.models import ItemPreco
    from vendas.views import ORDENS_PRECOS, _resumo_de_preco

    categoria = (request.query_params.get('categoria') or '').strip()
    consulta = (request.query_params.get('busca') or '').strip()
    base = ItemPreco.objects.filter(ativo=True).exclude(categoria='PLANOS')
    if categoria:
        base = base.filter(categoria=categoria)
    sub, marca, ordem = ((request.query_params.get(k) or '').strip() for k in ('sub', 'marca', 'ordem'))
    # As opções saem antes do filtro e da busca, como na web: trocar de marca não perde a busca.
    subs, marcas = Counter(), Counter()
    for extra in base.values_list('extra', flat=True):
        extra = extra if isinstance(extra, dict) else {}
        if extra.get('CATEGORIA'):
            subs[str(extra['CATEGORIA']).strip()] += 1
        if extra.get('MARCA'):
            marcas[str(extra['MARCA']).strip()] += 1
    if sub:
        base = base.filter(extra__CATEGORIA__iexact=sub)
    if marca:
        base = base.filter(extra__MARCA__iexact=marca)
    if consulta:
        achados = buscar(consulta, limite=600, categoria=categoria or None)
        por_id = base.in_bulk(achados)
        itens = [por_id[i] for i in achados if i in por_id]
    else:
        itens = base.order_by(Case(When(categoria='SMARTPHONES', then=0),
                                   When(categoria='ELETRÔNICOS_LP_Conectados', then=1),
                                   default=2, output_field=IntegerField()), 'nome')
    if ordem == 'nome':
        itens = sorted(itens, key=lambda i: i.nome.lower())
    elif ordem in ('menor', 'maior'):
        sem = Decimal('999999999')

        def por_preco(i):
            valor = _resumo_de_preco(i)['a_partir']
            return sem if valor is None else valor
        itens = sorted(itens, key=por_preco, reverse=ordem == 'maior')
    pagina, meta = _pagina(request, itens)
    contagem = dict(ItemPreco.objects.filter(ativo=True).values_list('categoria').annotate(n=Count('id')))
    return Response({
        'resultados': [_produto_resumo(i, _resumo_de_preco(i), consulta) for i in pagina],
        'abas': [{**a, 'n': contagem.get(a['valor'], 0)} for a in _abas()],
        'filtros': {'sub': _contados(subs), 'marca': _contados(marcas),
                    'ordem': [{'valor': k, 'rotulo': r} for k, r in ORDENS_PRECOS]},
        **meta,
    })


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def preco(request, pk):
    from vendas import slv
    from vendas.models import ItemPreco
    from vendas.views import _resumo_de_preco

    item = get_object_or_404(ItemPreco.objects.filter(ativo=True).exclude(categoria='PLANOS'), pk=pk)
    resumo = _resumo_de_preco(item)
    extra = item.extra if isinstance(item.extra, dict) else {}
    sku, cor = slv.sku_e_cor(item)
    return Response({
        **_produto_resumo(item, resumo),
        'cod_sap': item.cod_sap or None,
        'sku': sku or None,
        'cor': cor or None,
        'skus': slv.skus_do_item(item),
        'valor': _num(item.valor),
        'plano': item.plano or None,
        'grupamento': item.grupamento or None,
        'portfolio': extra.get('PORTFÓLIO') or None,
        'categoria_slv': slv.categoria_slv(item),
        'exige_serial': slv.exige_serial(item),
        'colunas': resumo['colunas'],
        'linhas': [{'grupo': l['grupo'], 'celulas': [{'valor': _num(c['valor']), 'menor': c['menor']}
                                                      for c in l['celulas']]} for l in resumo['linhas']],
        'atualizado_em': dados.iso(item.importado_em or item.updated_at),
    })


# ── Clientes ──────────────────────────────────────────────────────────────────

def _cliente_resumo(c):
    from vendas import slv
    return {
        'cpf': c.cpf, 'cpf_formatado': c.cpf_formatado, 'nome': c.nome,
        'telefone': slv.formatar_telefone(c.telefone) or None,
        'ultima_compra': c.ultima_compra.isoformat() if c.ultima_compra else None,
        'qtd_vendas': c.qtd_vendas, 'total_gasto': _num(c.total_gasto),
        'pdv_ultimo': c.pdv_ultimo or None, 'origem': c.origem,
    }


ORDENS_CLIENTE = {'recentes': ['-ultima_compra', 'nome'], 'receita': ['-total_gasto', 'nome'], 'nome': ['nome'],
                  'vendas': ['-qtd_vendas', 'nome']}


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def clientes(request):
    """A aba Clientes (vendas/views_clientes.py:56): exige "Consultar clientes" e o mesmo recorte."""
    from datetime import timedelta

    from vendas import slv
    from vendas.models import Cliente, SincronizacaoVivoGo
    from vendas.views_clientes import clientes_do_usuario

    if not pode(request.user, 'clientes.ver'):
        return _sem_permissao('Consultar clientes não está liberado para o seu usuário.')
    base = qs = clientes_do_usuario(request.user)
    consulta = (request.query_params.get('busca') or '').strip()
    if consulta:
        digitos = slv.so_digitos(consulta)
        filtro = Q(nome__icontains=consulta)
        if len(digitos) >= 4:
            filtro |= Q(cpf__startswith=digitos) | Q(telefone__contains=digitos) | Q(linha__contains=digitos)
        qs = qs.filter(filtro)
    hoje = timezone.localdate()
    situacao = request.query_params.get('situacao') or ''
    if situacao == 'novos':
        qs = qs.filter(primeira_compra__gte=hoje.replace(day=1))
    elif situacao == 'ativos':
        qs = qs.filter(ultima_compra__gte=hoje - timedelta(days=30))
    elif situacao == 'sumidos':
        qs = qs.filter(ultima_compra__lt=hoje - timedelta(days=180))
    elif situacao == 'recorrentes':
        qs = qs.filter(qtd_vendas__gte=2)
    elif situacao == 'portal':
        qs = qs.filter(origem='PORTAL')
    rede = ve_rede(request.user)
    pdv = request.query_params.get('pdv') or ''
    if pdv and rede:
        qs = qs.filter(pdv_ultimo=pdv)
    itens, meta = _pagina(request, qs.order_by(*ORDENS_CLIENTE.get(request.query_params.get('ordem'), ORDENS_CLIENTE['recentes'])))
    saida = {'resultados': [_cliente_resumo(c) for c in itens], **meta}
    if meta['pagina'] == 1:                 # os números do topo e as opções não mudam de uma página para a outra
        sinc = SincronizacaoVivoGo.objects.order_by('id').first()
        saida['topo'] = {
            'total': base.count(), 'novos': base.filter(primeira_compra__gte=hoje.replace(day=1)).count(),
            'ativos': base.filter(ultima_compra__gte=hoje - timedelta(days=30)).count(),
            'recorrentes': base.filter(qtd_vendas__gte=2).count(),
            'pdvs': (list(Cliente.objects.exclude(pdv_ultimo='').values_list('pdv_ultimo', flat=True).distinct()
                          .order_by('pdv_ultimo')) if rede else []),
            'vivogo_em': dados.iso(sinc.ultima_incremental) if sinc else None,
            'vivogo_falhou_em': dados.iso(sinc.ultimo_erro_em) if sinc and sinc.ultimo_erro else None,
            'pode_sincronizar': pode(request.user, 'clientes.sincronizar'),
        }
    return Response(saida)


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def cliente(request, cpf):
    """A ficha da web (vendas/views_clientes.py:108): CPF fora do recorte dá 404."""
    from vendas import slv
    from vendas.models import CompraVivoGo, RegistroAlteracao, Venda
    from vendas.permissions import vendas_do_usuario
    from vendas.views_clientes import clientes_do_usuario

    user = request.user
    if not pode(user, 'clientes.ver'):
        return _sem_permissao('Consultar clientes não está liberado para o seu usuário.')
    cpf = slv.so_digitos(cpf)
    c = get_object_or_404(clientes_do_usuario(user), cpf=cpf)
    compras = list(CompraVivoGo.objects.filter(cpf=cpf).order_by('-data_venda', '-data_insercao')[:100])
    grupos, indice = [], {}
    for x in compras:
        chave = x.id_venda or x.chave
        if chave not in indice:
            indice[chave] = {'id': x.id_venda or None, 'data': x.data_venda.isoformat() if x.data_venda else None,
                             'pdv': x.pdv or None, 'vendedor': x.vendedor or None, 'itens': []}
            grupos.append(indice[chave])
        indice[chave]['itens'].append({'item': x.item or '—', 'tipo': 'Produto' if x.tipo == 'P' else 'Serviço',
                                       'qtde': x.qtd, 'valor': _num(x.receita)})
    portal = list(Venda.objects.filter(cliente=c).select_related('loja', 'vendedor')
                  .prefetch_related('produtos', 'servicos').order_by('-data_venda')[:30])
    # A web lista todas as vendas do cliente; abrir o detalhe segue o recorte de vendas.
    abriveis = set(vendas_do_usuario(user, Venda.objects.filter(pk__in=[v.pk for v in portal]))
                   .values_list('pk', flat=True))
    return Response({
        **_cliente_resumo(c),
        'linha': slv.formatar_telefone(c.linha) or None,
        'plano': c.plano_nome or c.plano_vivogo or None,
        'endereco': c.endereco or None,
        'primeira_compra': c.primeira_compra.isoformat() if c.primeira_compra else None,
        'vendas_portal': [{**_venda_resumo(v, True), 'pode_abrir': v.pk in abriveis} for v in portal],
        'compras_vivogo': grupos,
        'historico': [{'quando': dados.iso(h.quando), 'por': h.usuario_nome or '—', 'campo': h.rotulo, 'antes': h.antes,
                       'depois': h.depois} for h in RegistroAlteracao.objects.filter(tipo='CLIENTE', objeto_id=c.pk)[:100]],
    })


# ── Orçamento ─────────────────────────────────────────────────────────────────

def _orcamento(o):
    return {
        'id': o.pk, 'cliente': o.cliente_nome, 'pilar': o.pilar, 'pilar_nome': o.get_pilar_display(),
        'numero': o.numero_formatado, 'texto': o.texto, 'mensagem': o.mensagem,
        'status': o.status, 'status_nome': o.get_status_display(), 'criado_em': dados.iso(o.criado_em),
        'loja': o.loja.name if o.loja_id else None,
        'link_whatsapp': o.link_whatsapp_app,
    }


@api_view(['GET', 'POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def orcamentos(request):
    """O /orcamentos/ do portal (orcamentos/views.py:57) sem o mailing.

    GET: modelo da mensagem (para a prévia), pilares e os orçamentos da própria pessoa.
    POST: ``ler_campos`` → ``ja_enviado`` (clique duplo não duplica) → ``criar`` com status
    ABERTO. Nada sai do servidor: o app abre ``link_whatsapp`` no WhatsApp do aparelho.
    """
    from orcamentos.permissoes import pode_usar
    from vendas import orcamentos as svc
    from vendas.models import Orcamento

    user = request.user
    if not pode_usar(user):
        return _sem_permissao('O módulo de Orçamentos é para quem está lotado em loja.')
    if request.method == 'POST':
        campos, erros = svc.ler_campos({k: str(request.data.get(k) or '')
                                        for k in ('cliente_nome', 'pilar', 'numero', 'texto')})
        if erros:
            return Response({'erro': '\n'.join(erros), 'erros': erros}, status=status.HTTP_400_BAD_REQUEST)
        orcamento = svc.ja_enviado(user, campos) or svc.criar(user, campos)
        return Response(_orcamento(orcamento), status=status.HTTP_201_CREATED)

    lista = Orcamento.objects.select_related('loja').filter(vendedor=user)
    consulta = (request.query_params.get('busca') or '').strip()
    if consulta:
        digitos = ''.join(ch for ch in consulta if ch.isdigit())
        filtro = Q(cliente_nome__icontains=consulta) | Q(texto__icontains=consulta)
        lista = lista.filter(filtro | Q(numero__contains=digitos) if digitos else filtro)
    itens, meta = _pagina(request, lista)
    return Response({
        'modelo': svc.modelo_do_vendedor(user),
        'pilares': [{'valor': k, 'rotulo': r} for k, r in Orcamento.PILARES],
        'limite': svc.LIMITE_TEXTO,
        'hoje': Orcamento.objects.filter(vendedor=user, criado_em__date=timezone.localdate()).count(),
        'resultados': [_orcamento(o) for o in itens],
        **meta,
    })


# Usam AUTH, PERM e _pedido_web daqui.
from . import vendas_lancar  # noqa: E402
from . import vendas_d1, vendas_gestao, vendas_resultado  # noqa: E402

urlpatterns = [
    path('', resumo, name='vendas_resumo'),
    path('lancar/', vendas_lancar.lancar, name='vendas_lancar'),
    path('lancar/cliente/', vendas_lancar.cliente, name='vendas_lancar_cliente'),
    path('lancar/produtos/', vendas_lancar.produtos, name='vendas_lancar_produtos'),
    path('lancar/renova/', vendas_lancar.renova, name='vendas_lancar_renova'),
    path('lancar/planos-fora/', vendas_lancar.planos_fora, name='vendas_lancar_planos_fora'),
    path('lancar/bundles/', vendas_lancar.bundles, name='vendas_lancar_bundles'),
    path('lancar/cnpj/', vendas_gestao.cnpj, name='vendas_lancar_cnpj'),
    path('filtros/', filtros, name='vendas_filtros'),
    path('vendas/', vendas, name='vendas_lista'),
    path('vendas/<int:pk>/', venda, name='vendas_detalhe'),
    path('vendas/<int:pk>/editar/', vendas_gestao.editar, name='vendas_editar'),
    path('vendas/<int:pk>/excluir/', vendas_gestao.excluir, name='vendas_excluir'),
    path('exportar/', vendas_gestao.exportar, name='vendas_exportar'),
    path('meu-resultado/', vendas_resultado.meu_resultado, name='vendas_meu_resultado'),
    path('resultado/', vendas_resultado.resultado, name='vendas_resultado'),
    path('painel/', vendas_resultado.painel, name='vendas_painel'),
    path('painel/<slug:pagina>/', vendas_resultado.painel, name='vendas_painel_pagina'),
    path('pdf/', vendas_resultado.pdf, name='vendas_painel_pdf'),
    path('parciais/', vendas_resultado.parciais, name='vendas_parciais'),
    path('parciais/<slug:pagina>/', vendas_resultado.parciais, name='vendas_parciais_pagina'),
    path('d1/opcoes/', vendas_d1.opcoes, name='vendas_d1_opcoes'),
    path('d1/dias/', vendas_d1.dias, name='vendas_d1_dias'),
    path('d1/vendas/', vendas_d1.vendas, name='vendas_d1_vendas'),
    path('d1/contestacoes/', vendas_d1.contestacoes, name='vendas_d1_contestacoes'),
    path('d1/busca/', vendas_d1.busca, name='vendas_d1_busca'),
    path('d1/minhas/', vendas_d1.minhas, name='vendas_d1_minhas'),
    path('d1/venda/<int:pk>/', vendas_d1.venda, name='vendas_d1_venda'),
    path('d1/venda/<int:pk>/verificar/', vendas_d1.verificar, name='vendas_d1_verificar'),
    path('d1/venda/<int:pk>/reabrir/', vendas_d1.reabrir, name='vendas_d1_reabrir'),
    path('d1/contestacao/<int:pk>/decidir/', vendas_d1.decidir, name='vendas_d1_decidir'),
    path('acessos/', vendas_gestao.acessos, name='vendas_acessos'),
    path('parametros/', vendas_gestao.parametros, name='vendas_parametros'),
    path('parametros/plano/', vendas_gestao.parametros_plano, name='vendas_parametros_plano'),
    path('parametros/vivo-mais/', vendas_gestao.parametros_vivo_mais, name='vendas_parametros_vivo_mais'),
    path('parametros/serial/', vendas_gestao.parametros_serial, name='vendas_parametros_serial'),
    path('parametros/adicional/', vendas_gestao.parametros_adicional, name='vendas_parametros_adicional'),
    path('parametros/fora/', vendas_gestao.parametros_fora, name='vendas_parametros_fora'),
    path('historico/', historico_geral, name='vendas_historico'),
    path('precos/', precos, name='vendas_precos'),
    path('precos/importar/', vendas_gestao.precos_importar, name='vendas_precos_importar'),
    path('precos/novo/', vendas_gestao.precos_novo, name='vendas_precos_novo'),
    path('precos/<int:pk>/', preco, name='vendas_preco'),
    path('precos/<int:pk>/atualizacoes/', vendas_gestao.precos_atualizacoes, name='vendas_preco_atualizacoes'),
    path('clientes/', clientes, name='vendas_clientes'),
    path('clientes/sincronizar/', vendas_gestao.clientes_sincronizar, name='vendas_clientes_sincronizar'),
    path('clientes/<str:cpf>/', cliente, name='vendas_cliente'),
    path('orcamentos/', orcamentos, name='vendas_orcamentos'),
]
