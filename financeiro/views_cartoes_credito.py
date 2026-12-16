"""Cartões de crédito da empresa no Financeiro (/financeiro/cartoes/credito/) — 14/12/2026.

Pedido: "... selecionar qual cartão de crédito vai (opções em /cartoes/), que deve estar sincronizado com
/financeiro/cartoes, onde deve poder conciliar fatura nessa parte para qualquer cartão disponível e ver todos
os gastos e detalhes".

Não há cópia: a tela lê os mesmos ``cartoes.Cartao`` e ``cartoes.Gasto`` de /cartoes/ (inclusive os que entram
pelo chamado da categoria 99, tickets/gasto_cartao.py). A conciliação da fatura usa o mesmo leitor e a mesma
leitura guardada na sessão que /cartoes/fatura/ (``cartoes_fatura_geral``) — o que se concilia aqui aparece lá
e vice-versa —, mas casa cada final com QUALQUER cartão cadastrado, não só os de quem gere /cartoes/.
Ver: ``cartoes.ver`` do Financeiro; conciliar (enviar/limpar a fatura): ``cartoes.conciliar``.
"""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from . import auditoria
from .permissoes import exige
from .views import _contexto_base


def _filtros(request):
    hoje = timezone.localdate()
    f = {k: (request.GET.get(k) or '').strip()
         for k in ('de', 'ate', 'cartao', 'q', 'mercadinho', 'chamado', 'gasto')}
    de = parse_date(f['de']) if f['de'] else (hoje.replace(day=1) - timedelta(days=1)).replace(day=1)
    ate = parse_date(f['ate']) if f['ate'] else hoje
    if f['gasto'].isdigit():
        # Vindo do chamado ("Gasto no cartão final …"): o período abre no dia do gasto.
        from cartoes.models import Gasto
        dia = Gasto.objects.filter(pk=int(f['gasto'])).values_list('data_gasto', flat=True).first()
        if dia and not (de <= dia <= ate):
            de, ate = min(de, dia), max(ate, dia)
    f['de'], f['ate'] = de.isoformat(), ate.isoformat()
    return f, de, ate


def _gastos(f, de, ate, com_cartao=True):
    from cartoes.models import Gasto
    qs = Gasto.objects.filter(data_gasto__gte=de, data_gasto__lte=ate)
    if com_cartao and f['cartao'].isdigit():
        qs = qs.filter(cartao_id=int(f['cartao']))
    if f['q']:
        digitos = ''.join(c for c in f['q'] if c.isdigit())
        filtro = (Q(estabelecimento__icontains=f['q']) | Q(descricao__icontains=f['q'])
                  | Q(categoria_gasto__icontains=f['q']) | Q(criado_por__first_name__icontains=f['q']))
        if digitos:
            filtro |= Q(documento_estabelecimento__contains=digitos) | Q(ticket_id=int(digitos)) | Q(pk=int(digitos))
        qs = qs.filter(filtro)
    if f['mercadinho'] in ('sim', 'nao'):
        qs = qs.filter(mercadinho=f['mercadinho'] == 'sim')
    if f['chamado'] == 'com':
        qs = qs.filter(ticket__isnull=False)
    elif f['chamado'] == 'sem':
        qs = qs.filter(ticket__isnull=True)
    return qs


@login_required
@exige('cartoes.ver')
def cartoes_credito(request):
    from cartoes.models import Cartao
    from cartoes.views import _conciliacao_geral, _conciliar_cartao, _fatura_geral_da_sessao

    f, de, ate = _filtros(request)
    gastos = _gastos(f, de, ate)
    totais = gastos.aggregate(total=Sum('valor'), n=Count('id'),
                              sem_chamado=Count('id', filter=Q(ticket__isnull=True)))
    # Compra misturada: conta só a parte dos itens do Mercadinho.
    totais['no_mercadinho'] = sum((g.valor_mercadinho for g in gastos.filter(mercadinho=True)
                                   .only('valor', 'itens', 'mercadinho')), 0)

    # Os cartões com o total do período (sem o filtro de cartão, para comparar entre eles).
    por_cartao = {r['cartao_id']: r for r in _gastos(f, de, ate, com_cartao=False)
                  .values('cartao_id').annotate(total=Sum('valor'), n=Count('id'))}
    cartoes = list(Cartao.objects.select_related('responsavel').order_by('-ativo', 'apelido', 'last4'))
    for c in cartoes:
        c.no_periodo = por_cartao.get(c.pk, {}).get('total') or 0
        c.n_periodo = por_cartao.get(c.pk, {}).get('n') or 0

    pagina = Paginator(gastos.select_related('cartao', 'cartao__responsavel', 'criado_por', 'ticket')
                       .prefetch_related('comprovantes', 'resgates')
                       .order_by('-data_gasto', '-created_at'), 100).get_page(request.GET.get('p'))
    parametros = request.GET.copy()
    parametros.pop('p', None)

    contexto = _contexto_base(request, 'cartoes_credito')
    contexto.update({'filtro': f, 'cartoes': cartoes, 'pagina': pagina, 'gastos': pagina.object_list,
                     'totais': totais, 'query': parametros.urlencode(),
                     'gasto_destacado': int(f['gasto']) if f['gasto'].isdigit() else None})

    # A fatura lida (a mesma de /cartoes/fatura/): o resumo por final e, com ?final=, o detalhe do cartão.
    geral = _fatura_geral_da_sessao(request)
    if geral:
        dados = _conciliacao_geral(request.user, geral, todos=True)
        contexto['fatura'] = dados
        final = (request.GET.get('final') or '').strip()
        linha = next((l for l in dados['linhas_geral'] if l['final'] == final and l['cartao']), None)
        if linha:
            relatorio = linha['relatorio'] or _conciliar_cartao(linha['cartao'], linha['lancamentos'])
            contexto.update({
                'fatura_linha': linha, 'relatorio': relatorio,
                'contagem': {s: sum(1 for l in relatorio['linhas'] if l['situacao'] == s)
                             for s in ('conferido', 'divergente', 'nao_lancado', 'sem_cobranca')},
            })
    return render(request, 'financeiro/cartoes_credito.html', contexto)


@login_required
@exige('cartoes.conciliar')
@require_POST
def cartoes_credito_fatura(request):
    """Lê a fatura (PDF do Itaú, um ou vários cartões) e concilia cada final com o cartão cadastrado."""
    from cartoes.views import _guardar_fatura_geral, _ler_pdf_enviado
    leitura, erro = _ler_pdf_enviado(request, ('financeiro:cartoes_credito',))
    if erro:
        return erro
    _guardar_fatura_geral(request, leitura, leitura['arquivo'])
    finais = ', '.join(sorted(leitura['cartoes'])) or '—'
    auditoria.registrar(request, 'IMPORTAR', f'Conciliou a fatura {leitura["arquivo"]} (finais {finais})',
                        area='cartoes')
    if not leitura['confere_total'] and leitura.get('total_declarado') is not None:
        messages.warning(request, f"A leitura somou R$ {leitura['total_lido']}, mas a fatura declara "
                                  f"R$ {leitura['total_declarado']}. Confira os cartões antes de usar o relatório.")
    else:
        messages.success(request, f'Fatura lida: {len(leitura["cartoes"])} cartão(ões), '
                                  f'{len(leitura["lancamentos"])} lançamento(s).')
    return redirect('financeiro:cartoes_credito')


@login_required
@exige('cartoes.conciliar')
@require_POST
def cartoes_credito_fatura_limpar(request):
    request.session.pop('cartoes_fatura_geral', None)
    messages.success(request, 'Conciliação da fatura limpa. Envie outra fatura para conciliar de novo.')
    return redirect('financeiro:cartoes_credito')


@login_required
@exige('cartoes.ver')
def cartoes_credito_fatura_exportar(request):
    from cartoes.exportacao import conciliacao_geral_excel
    from cartoes.views import _conciliacao_geral, _fatura_geral_da_sessao
    geral = _fatura_geral_da_sessao(request)
    if not geral:
        messages.error(request, 'Envie a fatura primeiro para gerar o relatório.')
        return redirect('financeiro:cartoes_credito')
    return conciliacao_geral_excel(_conciliacao_geral(request.user, geral, todos=True))
