"""Contestação no app — gestão (/api/mobile/v1/m/contestacao/gestao/).

Só para quem gerencia (``_can_manage_contestations``, contestacao/views.py:48: ADMIN+ ou gestão
global); cada endpoint confere, e as ações rodam a PRÓPRIA view da web.

- Lista: ``manage_contestations`` (views.py:2361) — rodada corrente (mês da última sincronização de
  qualquer base, ou venda do lote mais recente de cada base — 01/12/2026), filtros de status/loja/mês de abertura/antigas, cartões por setor (a lista só sai
  com o setor escolhido, como na web) e as contagens por status.
- Analisar: ``approve_contestation``, ``approve_and_contest_contestation``, ``reject_contestation``
  (parecer + anexo), ``mark_paid``, ``bulk_mark_paid``, ``move_denied_to_payment``,
  ``toggle_attachment_wrong``, ``update_contested_sale_value``.
- Carrinho do gestor: ``views_carrinho_gestor`` (DecisaoNoCarrinho; aplicar em lote).
- Reiniciar a loja: ``release_sector_for_retry`` (encerra as abertas da loja como negadas, com
  histórico — a nova sincronização já reabre a base, ver a memória contestacao-reiniciar-loja).
- Dashboard: as contas de ``dashboard`` (views.py:3247) com o mesmo ``_mes_do_filtro``; exportações:
  as próprias views de CSV (respeitam ?month).
- Histórico: ``contestation_history`` (views.py:3155). Sincronizar/atualizar a base: as views.
"""
import datetime

from django.db.models import Count, Min, Q, Sum
from django.http import HttpResponse
from django.urls import path
from django.utils import timezone
from django.utils.formats import date_format
from rest_framework import status
from rest_framework.response import Response

from contestacao import views as web
from contestacao import views_carrinho_gestor as carrinho_web
from contestacao.models import Contestation, ContestationHistory, DecisaoNoCarrinho
from users.models import SystemConfig

from .. import dados
from . import contestacao_comum as cm

api = cm.api


def _sem_permissao():
    return cm.erro('Sem permissão para gerenciar contestações.', status.HTTP_403_FORBIDDEN)


def _setores(user):
    setores = list(user.sectors.values_list('name', flat=True))
    if user.sector:
        setores.append(user.sector.name)
    return setores


STATUS_GESTAO = [('pending', 'Pendentes'), ('awaiting_manager', 'Aguardando gerente'),
                 ('confirmed', 'Para pagamento'), ('rejected', 'Rejeitadas'), ('denied', 'Negadas'),
                 ('', 'Todas')]


@api()
def lista(request):
    user = request.user
    if not web._can_manage_contestations(user):
        return _sem_permissao()
    p = request.query_params
    base = Contestation.objects.select_related('exclusion', 'requester', 'reviewed_by', 'confirmed_by')
    if not web._can_view_all_contestation_scope(user):
        setores = _setores(user)
        if setores:
            ids = [c.id for c in base if web._match_sector_to_filial(setores, c.exclusion.filial)]
            base = base.filter(id__in=ids) if ids else base.none()
        else:
            base = base.none()

    filtro = p.get('status', 'pending')
    ultima = web._get_last_sync_at()
    meses = {(d.year, d.month) for d in (ultima, web._get_last_pagamento_sync_at()) if d is not None}
    # 01/12/2026 (contestacao/views.py manage_contestations): também é da rodada toda contestação de venda do
    # lote mais recente de cada base, em união com o mês — enviadas no dia seguinte à sincronização não caem
    # em "antigas".
    from contestacao.models import TipoBase
    lotes = [lote.pk for lote in (web._get_latest_sync_batch(TipoBase.EXCLUSAO),
                                  web._get_latest_sync_batch(TipoBase.PAGAMENTO)) if lote is not None]
    antigas = p.get('antigas') == '1'
    antigas_conta = 0
    if meses or lotes:
        rodada = Q(exclusion__sync_batch_id__in=lotes) if lotes else Q()
        for ano, mes in meses:
            rodada |= Q(created_at__year=ano, created_at__month=mes)
        if antigas:
            base = base.exclude(rodada)
        else:
            antigas_conta = base.exclude(rodada).count()
            base = base.filter(rodada)

    mes_aberto = (p.get('opened_month') or '').strip()
    if filtro == '' and not mes_aberto and 'opened_month' not in p:
        mes_aberto = timezone.localdate().strftime('%Y-%m')
    if filtro == '' and mes_aberto:
        try:
            d = datetime.datetime.strptime(mes_aberto, '%Y-%m').date()
            base = base.filter(created_at__year=d.year, created_at__month=d.month)
        except ValueError:
            mes_aberto = ''

    filial = (p.get('filial') or '').strip()
    if filial:
        base = base.filter(exclusion__filial__iexact=filial)

    qs = base
    if filtro == 'awaiting_manager':
        qs = qs.filter(status='rejected', confirmed_by__isnull=True)
    elif filtro:
        qs = qs.filter(status=filtro)

    com_cartoes = filtro in {'', 'pending', 'awaiting_manager', 'confirmed', 'rejected', 'denied'}
    setor = (p.get('setor') or '').strip()
    cartoes = []
    if com_cartoes:
        agora = timezone.now()
        for item in (qs.values('exclusion__filial').annotate(total=Count('id'), primeira=Min('created_at'))
                     .order_by('primeira', 'exclusion__filial')):
            prazo, restante = None, 0
            if filtro == 'pending' and item['primeira']:
                prazo = item['primeira'] + timezone.timedelta(days=web.SECTOR_PENDING_DEADLINE_DAYS)
                restante = int((prazo - agora).total_seconds())
            cartoes.append({
                'filial': item['exclusion__filial'], 'total': item['total'],
                'primeira': dados.iso(item['primeira']), 'prazo': dados.iso(prazo),
                'restante': (web._format_remaining_duration(restante) if restante > 0 else 'Expirado') if prazo else '',
                'expirado': bool(prazo and restante <= 0),
            })
        qs = qs.filter(exclusion__filial__iexact=setor) if setor else qs.none()

    def metricas(q):
        return {'linhas': q.count(),
                'setores': q.exclude(exclusion__filial='').values('exclusion__filial').distinct().count()}

    exclusoes = web._apply_exclusion_visibility_filter(web._exclusoes(), user)
    if filial:
        exclusoes = exclusoes.filter(filial__iexact=filial)
    todas_filiais = {str(f).strip() for f in exclusoes.values_list('filial', flat=True) if str(f).strip()}
    com_contestacao = {str(f).strip() for f in base.values_list('exclusion__filial', flat=True) if str(f).strip()}
    linhas = list(qs[:100])
    carrinho = {d['contestation_id']: d['decisao'] for d in
                DecisaoNoCarrinho.objects.filter(gestor=user).values('contestation_id', 'decisao')}
    return Response({
        'status': filtro,
        'filtros': [{'valor': v, 'rotulo': r} for v, r in STATUS_GESTAO],
        'mes_aberto': mes_aberto,
        'filial': filial,
        'setor': setor,
        'antigas': antigas,
        'antigas_conta': antigas_conta,
        'ultima_sincronizacao': dados.iso(ultima),
        'filiais': [f for f in base.values_list('exclusion__filial', flat=True).exclude(exclusion__filial='')
                    .distinct().order_by('exclusion__filial')],
        'metricas': {
            'pending': metricas(base.filter(status='pending')),
            'awaiting_manager': metricas(base.filter(status='rejected', confirmed_by__isnull=True)),
            'confirmed': metricas(base.filter(status='confirmed', payment_status='pending_payment')),
            'rejected': metricas(base.filter(status='rejected')),
            'denied': metricas(base.filter(status='denied')),
            'todas': metricas(base),
        },
        'com_cartoes': com_cartoes,
        'cartoes': cartoes,
        'lojas_sem_envio': sorted(todas_filiais - com_contestacao),
        'resultados': [dict(cm.contestacao(request, c), no_carrinho=carrinho.get(c.pk)) for c in linhas],
        'carrinho_total': len(carrinho),
        'pode_atribuir_globais': web._can_assign_global_contestation_managers(user),
        'pode_liberar_setor': web._can_view_all_contestation_scope(user),
    })


# ── Analisar uma contestação ──────────────────────────────────────────────────

ACOES = {
    'aprovar': web.approve_contestation,
    'aprovar-e-contestar': web.approve_and_contest_contestation,
    'rejeitar': web.reject_contestation,
}


@api(['POST'])
def analisar(request, pk, acao):
    """{observacao, anexo?}: o parecer (review_notes) e o anexo do parecer (review_attachment)."""
    if not web._can_manage_contestations(request.user):
        return _sem_permissao()
    view = ACOES.get(acao)
    if view is None:
        return cm.erro('Ação inválida.', status.HTTP_404_NOT_FOUND)
    anexo = request.FILES.get('anexo') if hasattr(request, 'FILES') else None
    resposta, avisos = cm.chamar(request, view, pk, post={'review_notes': request.data.get('observacao') or ''},
                                 arquivos={'review_attachment': anexo})
    return cm.resposta_mensagens(resposta, avisos)


@api(['POST'])
def pagar(request, pk):
    if not web._can_manage_contestations(request.user):
        return _sem_permissao()
    resposta, avisos = cm.chamar(request, web.mark_paid, pk)
    return cm.resposta_mensagens(resposta, avisos)


@api(['POST'])
def pagar_lote(request):
    if not web._can_manage_contestations(request.user):
        return _sem_permissao()
    ids = request.data.get('ids') or []
    resposta, avisos = cm.chamar(request, web.bulk_mark_paid,
                                 post={'contestation_ids': [str(i) for i in ids] if isinstance(ids, list) else []})
    return cm.resposta_mensagens(resposta, avisos)


@api(['POST'])
def passar_para_pagamento(request, pk):
    if not web._can_manage_contestations(request.user):
        return _sem_permissao()
    resposta, avisos = cm.chamar(request, web.move_denied_to_payment, pk,
                                 post={'notes': request.data.get('observacao') or ''})
    return cm.resposta_mensagens(resposta, avisos)


@api(['POST'])
def anexo_errado(request, pk):
    valor = request.data.get('valor')
    marcado = valor is True or str(valor).lower() in ('1', 'true', 'on', 'yes')
    resposta, _ = cm.chamar(request, web.toggle_attachment_wrong, pk,
                            post={'attachment_wrong': 'true' if marcado else 'false'})
    return cm.resposta_json(resposta)


@api(['POST'])
def editar_valor(request, pk):
    if not web._can_manage_contestations(request.user):
        return _sem_permissao()
    resposta, avisos = cm.chamar(request, web.update_contested_sale_value, pk,
                                 post={'new_receita': request.data.get('valor') or ''})
    return cm.resposta_mensagens(resposta, avisos)


@api(['POST'])
def reiniciar_loja(request):
    """Encerra as contestações abertas da loja (negadas, com histórico) para ela refazer."""
    if not web._can_manage_contestations(request.user):
        return _sem_permissao()
    resposta, avisos = cm.chamar(request, web.release_sector_for_retry, post={'setor': request.data.get('setor') or ''})
    return cm.resposta_mensagens(resposta, avisos)


# ── Carrinho do gestor ────────────────────────────────────────────────────────

def _carrinho(request, view, corpo=None, metodo='POST'):
    resposta, _ = cm.chamar(request, view, corpo_json=corpo if metodo == 'POST' else None, metodo=metodo)
    return cm.resposta_json(resposta, decisoes=[{'valor': v, 'rotulo': r} for v, r in DecisaoNoCarrinho.DECISOES])


@api()
def carrinho(request):
    return _carrinho(request, carrinho_web.carrinho, metodo='GET')


@api(['POST'])
def carrinho_salvar(request):
    corpo = {'ids': request.data.get('ids') or [], 'decisao': request.data.get('decisao') or ''}
    if 'observacao' in request.data:
        corpo['observacao'] = request.data.get('observacao')
    return _carrinho(request, carrinho_web.carrinho_salvar, corpo)


@api(['POST'])
def carrinho_observacao(request):
    return _carrinho(request, carrinho_web.carrinho_observacao,
                     {'id': request.data.get('id'), 'observacao': request.data.get('observacao') or ''})


@api(['POST'])
def carrinho_remover(request):
    return _carrinho(request, carrinho_web.carrinho_remover,
                     {'ids': request.data.get('ids') or [], 'todos': bool(request.data.get('todos'))})


@api(['POST'])
def carrinho_aplicar(request):
    corpo = {'observacao_padrao': request.data.get('observacao_padrao') or ''}
    if request.data.get('ids'):
        corpo['ids'] = request.data.get('ids')
    if isinstance(request.data.get('observacoes'), dict):
        corpo['observacoes'] = request.data.get('observacoes')
    return _carrinho(request, carrinho_web.carrinho_aplicar, corpo)


# ── Dashboard e exportações ───────────────────────────────────────────────────

def _horas_medias(pares):
    total = conta = 0
    for inicio, fim in pares:
        delta = (fim - inicio).total_seconds()
        if delta > 0:
            total += delta
            conta += 1
    return web._format_avg_duration(total, conta)


@api()
def dashboard(request):
    """As contas de ``dashboard`` (views.py:3247-3408), mesma régua de mês e de escopo."""
    user = request.user
    if not web._can_manage_contestations(user):
        return cm.erro('Sem permissão para acessar o dashboard.', status.HTTP_403_FORBIDDEN)
    selecionado, ano, mes = web._mes_do_filtro(_Get(request))
    qs = Contestation.objects.select_related('exclusion')
    if ano:
        qs = qs.filter(created_at__year=ano, created_at__month=mes)
    tudo = web._can_view_all_contestation_scope(user)
    setores = _setores(user)
    if not tudo:
        if setores:
            ids = [c.id for c in qs if web._match_sector_to_filial(setores, c.exclusion.filial)]
            qs = qs.filter(id__in=ids) if ids else qs.filter(requester=user)
        else:
            qs = qs.filter(requester=user)
    base = web._exclusoes()
    if ano:
        base = base.filter(imported_at__year=ano, imported_at__month=mes)
    if not tudo:
        if setores:
            ids = [r.id for r in base if web._match_sector_to_filial(setores, r.filial)]
            base = base.filter(id__in=ids) if ids else base.none()
        else:
            base = base.none()

    aceitos = qs.filter(status__in=['accepted', 'confirmed'])
    recusados = qs.filter(status__in=['rejected', 'denied'])
    total_aceito, total_recusado = aceitos.count(), recusados.count()
    finalizados = total_aceito + total_recusado

    def por(campo_c, campo_b):
        linhas = list(qs.values(campo_c).annotate(
            total=Count('id'), aceitos=Count('id', filter=Q(status__in=['accepted', 'confirmed'])),
            recusados=Count('id', filter=Q(status__in=['rejected', 'denied']))).order_by('-total'))
        na_base = {r[campo_b] or '': r['total'] for r in base.values(campo_b).annotate(total=Count('id'))}
        return [{'nome': r[campo_c] or '—', 'total': r['total'], 'aceitos': r['aceitos'], 'recusados': r['recusados'],
                 'poderiam_ser_contestadas': max(na_base.get(r[campo_c] or '', 0) - r['total'], 0)} for r in linhas]

    rotulos = dict(Contestation.STATUS_CHOICES)
    return Response({
        'mes': selecionado,
        'mes_rotulo': (date_format(datetime.date(ano, mes, 1), r'F \d\e Y').lower() if ano else ''),
        'total_na_base': base.count(),
        'receita_na_base': cm.num(base.aggregate(t=Sum('receita'))['t'] or 0),
        'total_enviado': qs.count(),
        'total_aceito': total_aceito,
        'total_recusado': total_recusado,
        'total_pendente': qs.filter(status='pending').count(),
        'receita_contestada': cm.num(qs.aggregate(t=Sum('exclusion__receita'))['t'] or 0),
        'receita_aceita': cm.num(aceitos.aggregate(t=Sum('exclusion__receita'))['t'] or 0),
        'taxa_aprovacao': round(total_aceito / finalizados * 100, 1) if finalizados else 0,
        'por_pilar': por('exclusion__pilar', 'pilar'),
        'por_filial': por('exclusion__filial', 'filial'),
        'por_status': [{'status': r['status'], 'rotulo': rotulos.get(r['status'], r['status']), 'total': r['total']}
                       for r in qs.values('status').annotate(total=Count('id')).order_by('-total')],
        'tempo_analise': _horas_medias(qs.filter(reviewed_at__isnull=False).values_list('created_at', 'reviewed_at')),
        'tempo_gerente': _horas_medias(qs.filter(reviewed_at__isnull=False, confirmed_at__isnull=False)
                                       .values_list('reviewed_at', 'confirmed_at')),
        'tempo_pagamento': _horas_medias(qs.filter(payment_status='paid', paid_at__isnull=False,
                                                   confirmed_at__isnull=False).values_list('confirmed_at', 'paid_at')),
        'exportacoes': [{'tipo': t, 'rotulo': r} for t, (r, _v) in EXPORTACOES.items()],
    })


class _Get:
    """O ``request.GET`` que ``_mes_do_filtro`` lê, a partir da querystring do DRF."""
    def __init__(self, request):
        self.GET = request.query_params


EXPORTACOES = {
    'vendas-contestadas': ('Vendas contestadas', web.export_contested_sales),
    'todas-vendas': ('Todas as vendas', web.export_all_sales),
    'relatorio': ('Relatório de contestações', web.export_contestation_report),
}


@api()
def exportar(request, tipo):
    """O CSV da própria view da web (com ?month), para o app compartilhar."""
    if tipo not in EXPORTACOES:
        return cm.erro('Exportação inválida.', status.HTTP_404_NOT_FOUND)
    if not web._can_manage_contestations(request.user):
        return cm.erro('Sem permissão para exportar.', status.HTTP_403_FORBIDDEN)
    mes = request.query_params.get('month') or ''
    resposta, avisos = cm.chamar(request, EXPORTACOES[tipo][1], get={'month': mes} if mes else {}, metodo='GET')
    if resposta.status_code != 200 or not isinstance(resposta, HttpResponse):
        return cm.resposta_mensagens(resposta, avisos)
    return resposta


# ── Histórico ─────────────────────────────────────────────────────────────────

@api()
def historico(request):
    """``contestation_history`` (views.py:3155): até 200 ações, no escopo do gestor."""
    user = request.user
    if not web._can_manage_contestations(user):
        return cm.erro('Sem permissão para ver o histórico.', status.HTTP_403_FORBIDDEN)
    p = request.query_params
    qs = ContestationHistory.objects.select_related('contestation', 'contestation__exclusion', 'user')
    acao = (p.get('acao') or '').strip()
    if acao:
        qs = qs.filter(action=acao)
    numero = (p.get('contestacao') or '').strip().lstrip('#').strip()
    if numero:
        qs = qs.filter(contestation__pk=int(numero)) if numero.isdigit() else qs.none()
    venda = (p.get('numero_venda') or '').strip()
    if venda:
        qs = qs.filter(contestation__exclusion__numero_venda__icontains=venda)
    vendedor = (p.get('vendedor') or '').strip()
    if vendedor:
        qs = qs.filter(contestation__exclusion__vendedor__icontains=vendedor)
    busca = (p.get('q') or '').strip()
    if busca:
        qs = qs.filter(Q(user__first_name__icontains=busca) | Q(user__last_name__icontains=busca)
                       | Q(contestation__exclusion__vendedor__icontains=busca) | Q(notes__icontains=busca))
    if not web._can_view_all_contestation_scope(user):
        setores = _setores(user)
        if setores:
            ids = [h.id for h in qs if h.contestation and h.contestation.exclusion
                   and web._match_sector_to_filial(setores, h.contestation.exclusion.filial)]
            qs = qs.filter(id__in=ids) if ids else qs.none()
        else:
            qs = qs.none()
    return Response({
        'resultados': [cm.historico(h) for h in qs[:200]],
        'acoes': [{'valor': v, 'rotulo': r} for v, r in ContestationHistory.ACTION_CHOICES],
    })


# ── Sincronizar / atualizar a base ────────────────────────────────────────────

@api(['POST'])
def sincronizar(request):
    """Sincronizar abre uma rodada nova para a rede inteira (lote novo); atualizar só refresca o lote."""
    view = web.update_exclusions if request.data.get('so_atualizar') else web.sync_exclusions
    resposta, avisos = cm.chamar(request, view)
    return cm.resposta_mensagens(resposta, avisos)


# ── Gestores globais (quem gerencia tudo) ─────────────────────────────────────

@api()
def gestores_globais(request):
    if not web._can_assign_global_contestation_managers(request.user):
        return cm.erro('Sem permissão para liberar gestores globais da contestação.', status.HTTP_403_FORBIDDEN)
    config = SystemConfig.get_config()
    return Response({'resultados': [cm.pessoa_curta(u) for u in config.contestacao_global_managers
                                    .filter(is_active=True).order_by('first_name', 'last_name')]})


@api(['POST'])
def gestores_globais_alterar(request):
    """{usuario, acao: 'add' | 'remove'} — a própria ``manage_global_contestation_managers``."""
    resposta, avisos = cm.chamar(request, web.manage_global_contestation_managers, post={
        'user_id': request.data.get('usuario') or '', 'action_type': request.data.get('acao') or 'add'})
    return cm.resposta_mensagens(resposta, avisos)


urlpatterns = [
    path('', lista),
    path('contestacoes/<int:pk>/pagar/', pagar),
    path('contestacoes/<int:pk>/passar-para-pagamento/', passar_para_pagamento),
    path('contestacoes/<int:pk>/anexo-errado/', anexo_errado),
    path('contestacoes/<int:pk>/valor/', editar_valor),
    path('contestacoes/<int:pk>/<str:acao>/', analisar),
    path('pagar-lote/', pagar_lote),
    path('reiniciar-loja/', reiniciar_loja),
    path('carrinho/', carrinho),
    path('carrinho/salvar/', carrinho_salvar),
    path('carrinho/observacao/', carrinho_observacao),
    path('carrinho/remover/', carrinho_remover),
    path('carrinho/aplicar/', carrinho_aplicar),
    path('dashboard/', dashboard),
    path('exportar/<str:tipo>/', exportar),
    path('historico/', historico),
    path('sincronizar/', sincronizar),
    path('gestores-globais/', gestores_globais),
    path('gestores-globais/alterar/', gestores_globais_alterar),
]
