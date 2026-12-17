"""Financeiro no app — "Vendas: Agora Cred e Renova" em Contas a receber (/financeiro/receber/vendas/, 16/12/2026).

Só lê /vendas/ (``financeiro/receber_vendas.py``): a parte paga no Agora Cred (inclusive só uma parte do pagamento)
e o aparelho usado do Renova Vini ou do Renova Alied, com a conta a receber que já traz o mesmo contrato/pedido.
Nenhum título nasce aqui: "Lançar título" abre a conta a receber preenchida no portal (a mesma tela da web), para não
dobrar o que o Financeiro já lança à mão. Item excluído na auditoria D-1 aparece riscado e não soma.

- Quem vê: ``receber.ver`` (o ``@exige`` da web), com a liberação por loja do Financeiro (``filtrar_por_loja``).
- Filtros: ``de``/``ate`` (AAAA-MM-DD; sem eles, do dia 1º do mês passado até hoje), ``tipo``, ``loja``,
  ``titulo`` (com|sem) e ``q`` (cliente, CPF, vendedor, contrato, pedido, "#123" = nº da venda).
- Excel: o mesmo da web (``?exportar=xlsx``), por link assinado de 5 minutos.
"""
from urllib.parse import parse_qsl, urlencode

from django.core.exceptions import PermissionDenied
from django.urls import path, reverse
from django.utils import timezone
from rest_framework.response import Response

from financeiro import receber_vendas as rv
from financeiro.permissoes import pode

from ..arquivos import link, registrar
from .financeiro_apoio import api, dia, exigir, num

POR_PAGINA = 50
FILTROS = ('de', 'ate', 'tipo', 'loja', 'titulo', 'q')


def _linha(l, abre, pode_lancar, voltar):
    v, t = l['venda'], l['titulo']
    return {
        'chave': l['chave'], 'tipo': l['tipo'], 'rotulo': l['rotulo'], 'numero_rotulo': l['numero_rotulo'],
        'numero': l['numero'] or None, 'valor': num(l['valor']), 'aparelho': l['aparelho'] or None,
        'excluida': l['excluida'],
        'venda': {'id': v.pk, 'data': timezone.localtime(v.data_venda).isoformat(), 'cliente': v.cliente_nome or None,
                  'cpf': v.cliente_cpf or None, 'loja': v.loja.name if v.loja_id else (v.pdv_nome or None),
                  'vendedor': (v.vendedor.get_full_name() or v.vendedor.username) if v.vendedor_id else None,
                  'abre': v.pk in abre},
        'titulo': ({'id': t.pk, 'descricao': t.descricao, 'status': t.status, 'status_nome': t.get_status_display(),
                    'vencimento': dia(t.vencimento), 'valor': num(t.valor), 'abre': l['titulo_aberto']} if t else None),
        # Sem título (e não excluída): a conta a receber preenchida, na tela do portal.
        'lancar': (reverse('financeiro:receber') + '?' + urlencode({'lancar_venda': l['chave'], 'novo': '1', 'voltar': voltar})
                   if pode_lancar and not t and not l['excluida'] else None),
    }


@api()
def vendas_a_receber(request):
    from vendas.models import Venda
    from vendas.permissions import can_access_vendas, vendas_do_usuario

    from financeiro.views import lojas_do

    user = request.user
    exigir(user, 'receber.ver')
    g = request.query_params
    f = rv.filtros(g)
    linhas = rv.listar(user, f)
    totais = rv.totais(linhas)
    try:
        pagina = max(1, int(g.get('pagina') or 1))
    except ValueError:
        pagina = 1
    trecho = linhas[(pagina - 1) * POR_PAGINA:pagina * POR_PAGINA]
    abre = (set(vendas_do_usuario(user, Venda.objects.filter(pk__in=[l['venda'].pk for l in trecho]))
                .values_list('pk', flat=True)) if can_access_vendas(user) else set())
    pode_lancar = pode(user, 'receber.editar')
    escolhidos = {k: (g.get(k) or '').strip() for k in FILTROS if (g.get(k) or '').strip()}
    voltar = reverse('financeiro:receber_vendas') + ('?' + urlencode(escolhidos) if escolhidos else '')
    return Response({
        'filtro': {'de': f['de'].isoformat(), 'ate': f['ate'].isoformat(), 'tipo': f['tipo'], 'loja': f['loja'],
                   'titulo': f['titulo'], 'q': f['q']},
        'tipos': [{'valor': t, 'rotulo': r, 'numero': n} for t, r, n in rv.TIPOS],
        'lojas': [{'valor': str(s.pk), 'rotulo': s.name} for s in lojas_do(user)],
        'totais': {'n': totais['n'], 'valor': num(totais['valor']), 'sem_titulo': num(totais['sem_titulo']),
                   'n_sem_titulo': totais['n_sem_titulo'],
                   'tipos': [{'tipo': t['tipo'], 'rotulo': t['rotulo'], 'n': t['n'], 'valor': num(t['valor'])}
                             for t in totais['tipos']]},
        'resultados': [_linha(l, abre, pode_lancar, voltar) for l in trecho],
        'pagina': pagina, 'total': len(linhas), 'tem_mais': pagina * POR_PAGINA < len(linhas),
        'pode_lancar': pode_lancar,
        'excel': link(request, 'financeiro_receber_vendas_xlsx', urlencode(escolhidos) or '-'),
        'url_web': voltar,
    })


@registrar('financeiro_receber_vendas_xlsx')
def _excel(user, obj_id):
    """O Excel da web (``receber_vendas._exportar``), com os filtros da lista e a trava conferida de novo."""
    import io

    from django.test import RequestFactory

    if not pode(user, 'receber.ver'):
        raise PermissionDenied
    par = dict(parse_qsl('' if obj_id == '-' else (obj_id or '')))
    req = RequestFactory().get('/financeiro/receber/vendas/', {**par, 'exportar': 'xlsx'})
    req.user = user
    f = rv.filtros(req.GET)
    resposta = rv._exportar(req, rv.listar(user, f), f)
    return (io.BytesIO(resposta.content), f'vendas-a-receber-{f["de"]:%Y-%m-%d}-a-{f["ate"]:%Y-%m-%d}.xlsx',
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


urlpatterns = [path('receber/vendas/', vendas_a_receber, name='m_financeiro_receber_vendas')]
