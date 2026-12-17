"""Aba "Todas as vendas" da Visão SAP (17/12/2026) — a regra mora em ``auditoria_sap/vendas_sap.py``."""
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from . import vendas_sap as vs
from .mysql import SapIndisponivel
from .permissions import pode_escolher_gestores, so_estoque


@login_required
def vendas(request):
    escritorios, loja_do_usuario = vs.escopo(request.user)
    filtros = vs.filtros_do_request(request.GET)
    if escritorios is not None:
        filtros['loja'] = ''
    try:
        pagina = max(1, int(request.GET.get('pagina') or 1))
    except ValueError:
        pagina = 1

    ctx = {
        'aba': 'vendas', 'so_estoque': so_estoque(request.user),
        'pode_escolher_gestores': pode_escolher_gestores(request.user),
        'filtros': filtros, 've_a_rede': escritorios is None,
        'so_da_loja': escritorios is not None, 'loja_do_usuario': loja_do_usuario,
        'sem_loja': escritorios == [], 'lojas': vs.lojas_para_filtro() if escritorios is None else [],
        'categorias': [(c, vs.rotulo_da_categoria(c)) for c in vs.ORDEM_CATEGORIAS],
        'erro': '', 'linhas': [], 'total': 0, 'dash': None, 'opcoes': {'tipos': [], 'pagamentos': []},
    }
    if escritorios != []:
        try:
            ctx['opcoes'] = vs.opcoes()
            ctx['dash'] = vs.painel(filtros, escritorios)
            ctx['linhas'], ctx['total'] = vs.itens(filtros, escritorios, pagina)
        except SapIndisponivel as exc:
            ctx['erro'] = str(exc)

    base = {k: v for k, v in {
        'de': filtros['de'].isoformat() if filtros['de'] else '',
        'ate': filtros['ate'].isoformat() if filtros['ate'] else '',
        'q': filtros['q'], 'tipo': filtros['tipo'], 'loja': filtros['loja'], 'nf': filtros['nf'],
        'pagamento': filtros['pagamento'],
    }.items() if v or k in ('de', 'ate')}
    sem_tipo = {k: v for k, v in base.items() if k not in ('tipo', 'nf')}
    paginas = max(1, -(-ctx['total'] // vs.POR_PAGINA))
    pagina = min(pagina, paginas)
    ctx.update({
        'qs_filtros': urlencode(base), 'query_sem_tipo': urlencode(sem_tipo),
        'pagina': pagina, 'paginas': paginas,
        'anterior': pagina - 1 if pagina > 1 else None, 'proxima': pagina + 1 if pagina < paginas else None,
        'primeiro_item': (pagina - 1) * vs.POR_PAGINA + 1 if ctx['total'] else 0,
        'ultimo_item': min(pagina * vs.POR_PAGINA, ctx['total']),
        'tem_filtro': any(base.get(k) for k in ('q', 'tipo', 'loja', 'nf', 'pagamento')),
    })
    return render(request, 'auditoria_sap/vendas.html', ctx)
