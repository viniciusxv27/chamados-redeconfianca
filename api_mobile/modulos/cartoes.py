"""Módulo Cartões no app (/api/mobile/v1/m/cartoes/): o /cartoes/ do portal no celular.

- Entrada: ``cartoes.permissions.can_access_cartoes`` — a mesma do menu (context_processors.py) e do
  dashboard: SUPERADMIN, quem está na lista ``AcessoCartoes`` (/cartoes/acessos/), o responsável por um
  cartão ativo ou quem tem o módulo liberado.
- Quem vê o quê: ``cartoes_do_usuario`` (quem gere vê todos; os demais, os seus) e ``can_manage_cartao``
  (extrato, lançar gasto e conciliar). Criar cartão, inativar e trocar o responsável: ``pode_gerir_cartoes``.
  A lista de acessos: só o SUPERADMIN (``pode_administrar_acessos``).
- Toda gravação roda a PRÓPRIA view da web (cartoes_comum.chamar_web): mesmas validações, mesmo
  ``CartaoHistorico``, mesmo aviso do sino para quem entra na lista.
- Planilhas (extrato, conciliação) e comprovantes saem por link assinado de 5 min (api_mobile/arquivos.py).

Partes: ``cartoes_gasto.py`` (lançar gasto com a IA do comprovante) e ``cartoes_fatura.py`` (fatura Itaú,
conciliação por cartão e geral).
"""
import io
import re
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import status
from rest_framework.response import Response

from cartoes import views as web
from cartoes.models import PARCELAS_MAX, AcessoCartoes, Cartao, Gasto, GastoComprovante
from cartoes.permissions import (can_access_cartoes, can_manage_cartao, cartoes_do_usuario, is_superadmin,
                                 pode_administrar_acessos, pode_gerir_cartoes)

from .. import dados
from ..arquivos import link, registrar
from .cartoes_comum import (SessaoNoCache, api, cartao_resumo, chamar_web, dia, erro, nome, num, pessoa_curta,
                            resposta_da_web)
from .cartoes_fatura import urlpatterns as rotas_fatura
from .cartoes_gasto import gasto_completo
from .cartoes_gasto import urlpatterns as rotas_gasto

User = get_user_model()


def pode_entrar(user):
    return can_access_cartoes(user)


MODULO = {'rotulo': 'Cartões', 'descricao': 'Cartões corporativos, gastos e fatura',
          'icone': 'card-outline', 'cor': '#7C3AED', 'pode_entrar': pode_entrar}

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
SO_QUEM_CUIDA = 'Só quem cuida dos cartões pode fazer isso.'
SO_SUPERADMIN = 'Só o SUPERADMIN define quem cuida dos cartões.'


def _atalhos(hoje):
    """Os mesmos atalhos de período da web (dashboard e extrato)."""
    inicio_mes = hoje.replace(day=1)
    fim_passado = inicio_mes - timedelta(days=1)
    return [{'rotulo': r, 'de': dia(a), 'ate': dia(b)} for r, a, b in (
        ('Este mês', inicio_mes, hoje),
        ('Mês passado', fim_passado.replace(day=1), fim_passado),
        ('90 dias', hoje - timedelta(days=90), hoje),
        ('Este ano', hoje.replace(month=1, day=1), hoje),
    )]


def _periodo(request, padrao_dias=90):
    """Mesmo período da web (cartoes/views.py:_periodo_do_request)."""
    hoje = timezone.localdate()
    inicio = parse_date(request.query_params.get('de') or '') or (hoje - timedelta(days=padrao_dias))
    fim = parse_date(request.query_params.get('ate') or '') or hoje
    if inicio > fim:
        inicio, fim = fim, inicio
    return inicio, fim


# ── Painel (cartoes/views.py:dashboard) ─────────────────────────────────────
@api()
def painel(request):
    """GET ?de=&ate=&responsavel=&bandeira=&situacao=ativos|inativos&q= — os números e os cartões do dashboard."""
    user = request.user
    inicio, fim = _periodo(request)
    visiveis = cartoes_do_usuario(user)
    qp = request.query_params
    responsavel_id = str(qp.get('responsavel') or '')
    bandeira = str(qp.get('bandeira') or '')
    situacao = str(qp.get('situacao') or '')
    busca = str(qp.get('q') or '').strip()
    if responsavel_id.isdigit():
        visiveis = visiveis.filter(responsavel_id=int(responsavel_id))
    if bandeira in dict(Cartao.BANDEIRA_CHOICES):
        visiveis = visiveis.filter(bandeira=bandeira)
    if situacao == 'ativos':
        visiveis = visiveis.filter(ativo=True)
    elif situacao == 'inativos':
        visiveis = visiveis.filter(ativo=False)
    if busca:
        visiveis = visiveis.filter(Q(apelido__icontains=busca) | Q(last4__icontains=busca)
                                   | Q(responsavel__first_name__icontains=busca)
                                   | Q(responsavel__last_name__icontains=busca))

    no_periodo = Q(gastos__data_gasto__gte=inicio, gastos__data_gasto__lte=fim)
    cartoes = list(visiveis.select_related('responsavel__sector').annotate(
        total_gasto=Sum('gastos__valor', filter=no_periodo), num_gastos=Count('gastos', filter=no_periodo)))
    gastos = Gasto.objects.filter(cartao__in=[c.id for c in cartoes], data_gasto__gte=inicio, data_gasto__lte=fim)
    resumo = gastos.aggregate(total=Sum('valor'), quantidade=Count('id'))
    total = resumo['total'] or Decimal('0')
    quantidade = resumo['quantidade'] or 0
    por_categoria = list(gastos.exclude(categoria_gasto='').values('categoria_gasto')
                         .annotate(total=Sum('valor'), n=Count('id')).order_by('-total')[:6])
    maior = max((c['total'] for c in por_categoria), default=Decimal('0'))
    sem_foto = dict(gastos.filter(Q(foto='') | Q(foto__isnull=True)).values('cartao_id')
                    .annotate(n=Count('id')).values_list('cartao_id', 'n'))
    pode_gerir = pode_gerir_cartoes(user)
    return Response({
        'pode_gerir': pode_gerir,
        'is_superadmin': is_superadmin(user),
        'tem_fatura_lida': bool(SessaoNoCache(user).session.get('cartoes_fatura_geral')),
        'periodo': {'de': dia(inicio), 'ate': dia(fim)},
        'atalhos': _atalhos(timezone.localdate()),
        'resumo': {
            'total': num(total), 'quantidade': quantidade,
            'ticket_medio': num(total / quantidade) if quantidade else 0.0,
            'sem_comprovante': gastos.filter(Q(foto='') | Q(foto__isnull=True)).count(),
            'cartoes_ativos': sum(1 for c in cartoes if c.ativo),
            'cartoes': len(cartoes),
        },
        'cartoes': [cartao_resumo(c, {
            'total': num(c.total_gasto or 0), 'gastos': c.num_gastos or 0,
            'fatia': round((c.total_gasto or 0) * 100 / total) if total else 0,
            'sem_comprovante': sem_foto.get(c.id, 0),
        }) for c in cartoes],
        'por_categoria': [{'categoria': c['categoria_gasto'], 'total': num(c['total']), 'n': c['n'],
                           'fatia': round(c['total'] / maior * 100) if maior else 0} for c in por_categoria],
        'ultimos': [{'id': g.pk, 'cartao': {'id': g.cartao_id, 'titulo': g.cartao.titulo, 'last4': g.cartao.last4},
                     'data': dia(g.data_gasto), 'valor': num(g.valor), 'estabelecimento': g.estabelecimento,
                     'descricao': g.descricao, 'categoria': g.categoria_gasto, 'lancado_por': nome(g.criado_por)}
                    for g in gastos.select_related('cartao', 'criado_por').order_by('-data_gasto', '-created_at')[:8]],
        'filtros': {
            'responsaveis': [{'id': u.pk, 'nome': nome(u)} for u in User.objects.filter(cartoes__isnull=False)
                             .distinct().order_by('first_name', 'last_name')] if pode_gerir else [],
            'bandeiras': [{'valor': v, 'rotulo': r} for v, r in Cartao.BANDEIRA_CHOICES],
        },
    })


@api()
def opcoes(request):
    """O que os formulários pedem: pessoas ativas (responsável), bandeiras, categorias já usadas e parcelas."""
    user = request.user
    pessoas = []
    if pode_gerir_cartoes(user):
        pessoas = [pessoa_curta(u) for u in User.objects.filter(is_active=True).select_related('sector')
                   .order_by('first_name', 'last_name')]
    return Response({
        'pessoas': pessoas,
        'bandeiras': [{'valor': v, 'rotulo': r} for v, r in Cartao.BANDEIRA_CHOICES],
        'categorias': web._lista_de_categorias(),
        'parcelas_max': PARCELAS_MAX,
        'ano_atual': timezone.localdate().year,
        'hoje': dia(timezone.localdate()),
    })


# ── Cartão: criar, extrato, inativar, trocar responsável, exportar ──────────
@api(('POST',))
def criar(request):
    """POST {apelido, first4, last4, responsavel, bandeira, validade_mes, validade_ano} — views.cartao_create."""
    if not pode_gerir_cartoes(request.user):
        return erro('Só quem cuida dos cartões pode criar um.', status.HTTP_403_FORBIDDEN)
    antes = Cartao.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    resposta, mensagens = chamar_web(request, web.cartao_create)
    novo = Cartao.objects.filter(pk__gt=antes, created_by=request.user).order_by('-pk').first()
    if resposta.status_code != 302 or novo is None:
        return resposta_da_web(mensagens or [('error', 'Não foi possível criar o cartão.')])
    return resposta_da_web(mensagens, codigo_ok=status.HTTP_201_CREATED, cartao=cartao_resumo(novo))


def _cartao_do_usuario(request, pk):
    cartao = get_object_or_404(Cartao.objects.select_related('responsavel__sector'), pk=pk)
    if not can_manage_cartao(request.user, cartao):
        return None, erro('Você não tem acesso a este cartão.', status.HTTP_403_FORBIDDEN)
    return cartao, None


LIMITE_EXTRATO = 300


@api()
def extrato(request, pk):
    """GET ?de=&ate= — o extrato do cartão (views.cartao_extrato): sem período mostra tudo, como a web."""
    cartao, negado = _cartao_do_usuario(request, pk)
    if negado:
        return negado
    user = request.user
    inicio = parse_date(request.query_params.get('de') or '')
    fim = parse_date(request.query_params.get('ate') or '')
    if inicio and fim and inicio > fim:
        inicio, fim = fim, inicio
    qs = cartao.gastos.select_related('ticket', 'criado_por').prefetch_related('comprovantes', 'resgates')
    if inicio:
        qs = qs.filter(data_gasto__gte=inicio)
    if fim:
        qs = qs.filter(data_gasto__lte=fim)
    gastos = list(qs.order_by('-created_at', '-id'))
    total = sum((g.valor for g in gastos), Decimal('0'))
    categorias, meses = {}, {}
    for g in gastos:
        chave = g.categoria_gasto or 'Sem categoria'
        categorias[chave] = categorias.get(chave, Decimal('0')) + g.valor
        mes = g.data_gasto.replace(day=1)
        meses[mes] = meses.get(mes, Decimal('0')) + g.valor
    maior_mes = max(meses.values(), default=Decimal('0'))
    pode_gerir = pode_gerir_cartoes(user)
    sessao = SessaoNoCache(user)
    return Response({
        'cartao': cartao_resumo(cartao),
        'pode_gerir': pode_gerir,
        'is_superadmin': is_superadmin(user),
        'periodo': {'de': dia(inicio), 'ate': dia(fim)},
        'atalhos': _atalhos(timezone.localdate()),
        'resumo': {
            'total': num(total), 'quantidade': len(gastos),
            'ticket_medio': num(total / len(gastos)) if gastos else 0.0,
            'sem_comprovante': sum(1 for g in gastos if not (g.foto or g.comprovantes.all())),
            'sem_chamado': sum(1 for g in gastos if not g.ticket_id),
        },
        'por_categoria': [{'categoria': c, 'total': num(v), 'fatia': round(v * 100 / total) if total else 0}
                          for c, v in sorted(categorias.items(), key=lambda kv: -kv[1])],
        'por_mes': [{'mes': m.strftime('%Y-%m'), 'total': num(v), 'altura': round(v * 100 / maior_mes) if maior_mes else 0}
                    for m, v in sorted(meses.items())][-8:],
        'gastos': [gasto_completo(request, g) for g in gastos[:LIMITE_EXTRATO]],
        'cortado': len(gastos) > LIMITE_EXTRATO,
        'ultima_conciliacao': bool((sessao.session.get('cartoes_conciliacao') or {}).get(str(cartao.pk))),
        'historico': [{
            'id': h.pk, 'evento': h.evento, 'evento_nome': h.get_evento_display(),
            'anterior': nome(h.responsavel_anterior), 'novo': nome(h.responsavel_novo),
            'motivo': h.motivo, 'por': nome(h.por), 'em': dados.iso(h.em),
        } for h in cartao.historico.select_related('responsavel_anterior', 'responsavel_novo', 'por')],
    })


@api(('POST',))
def ativo(request, pk):
    """POST {ativo: true|false, motivo} — inativa ou reativa (views.cartao_ativo), com histórico."""
    cartao = get_object_or_404(Cartao, pk=pk)
    if not pode_gerir_cartoes(request.user):
        return erro(SO_QUEM_CUIDA, status.HTTP_403_FORBIDDEN)
    _resposta, mensagens = chamar_web(request, web.cartao_ativo, cartao.pk)
    cartao.refresh_from_db()
    return resposta_da_web(mensagens or [('info', 'Nada mudou.')], cartao=cartao_resumo(cartao))


@api(('POST',))
def responsavel(request, pk):
    """POST {responsavel: id, motivo} — troca o responsável (views.cartao_responsavel); os gastos ficam no cartão."""
    cartao = get_object_or_404(Cartao, pk=pk)
    if not pode_gerir_cartoes(request.user):
        return erro(SO_QUEM_CUIDA, status.HTTP_403_FORBIDDEN)
    _resposta, mensagens = chamar_web(request, web.cartao_responsavel, cartao.pk)
    cartao.refresh_from_db()
    # "Essa pessoa já é a responsável" vem como info na web: no app é 400 (nada foi feito).
    if any(nivel == 'info' for nivel, _t in mensagens) and not any(n == 'success' for n, _t in mensagens):
        return erro(next(t for n, t in mensagens if n == 'info'))
    return resposta_da_web(mensagens, cartao=cartao_resumo(cartao))


def _nome_do_anexo(resposta, padrao):
    achado = re.search(r'filename="([^"]+)"', resposta.get('Content-Disposition', ''))
    return achado.group(1) if achado else padrao


@registrar('cartoes_extrato')
def _xlsx_extrato(user, obj_id):
    """``<pk>:<de>:<ate>`` → a planilha de views.extrato_exportar (padrão de 365 dias, como a web)."""
    pk, de, ate = (str(obj_id).split(':') + ['', ''])[:3]
    cartao = Cartao.objects.get(pk=int(pk))
    if not can_manage_cartao(user, cartao):
        raise PermissionError
    hoje = timezone.localdate()
    inicio = parse_date(de or '') or (hoje - timedelta(days=365))
    fim = parse_date(ate or '') or hoje
    if inicio > fim:
        inicio, fim = fim, inicio
    gastos = (cartao.gastos.select_related('criado_por', 'ticket')
              .filter(data_gasto__gte=inicio, data_gasto__lte=fim).order_by('data_gasto', 'id'))
    resposta = web.extrato_excel(cartao, list(gastos), inicio, fim)
    return io.BytesIO(resposta.content), _nome_do_anexo(resposta, f'extrato_cartao_{cartao.last4}.xlsx'), XLSX


@api()
def exportar(request, pk):
    """GET ?de=&ate= — link (5 min) do extrato em Excel."""
    cartao, negado = _cartao_do_usuario(request, pk)
    if negado:
        return negado
    de = str(request.query_params.get('de') or '')
    ate = str(request.query_params.get('ate') or '')
    return Response({'url': link(request, 'cartoes_extrato', f'{cartao.pk}:{de}:{ate}'),
                     'nome': f'extrato_cartao_{cartao.last4}.xlsx'})


@registrar('cartoes_comprovante')
def _comprovante(user, obj_id):
    comprovante = GastoComprovante.objects.select_related('gasto__cartao').get(pk=int(obj_id))
    if not can_manage_cartao(user, comprovante.gasto.cartao):
        raise PermissionError
    tipo = 'application/pdf' if comprovante.e_pdf else (comprovante.content_type or None)
    return comprovante.arquivo, comprovante.nome_original or 'comprovante', tipo


@registrar('cartoes_foto')
def _foto(user, obj_id):
    gasto = Gasto.objects.select_related('cartao').get(pk=int(obj_id))
    if not (gasto.foto and can_manage_cartao(user, gasto.cartao)):
        raise PermissionError
    base = gasto.foto.name.rsplit('/', 1)[-1]
    tipo = 'image/png' if base.lower().endswith('.png') else 'image/jpeg'
    return gasto.foto, base, tipo


# ── Quem cuida dos cartões (views.acessos / acesso_remover) ──────────────────
def _so_superadmin(request):
    return None if pode_administrar_acessos(request.user) else erro(SO_SUPERADMIN, status.HTTP_403_FORBIDDEN)


def _lista_de_acessos():
    try:
        liberados = list(AcessoCartoes.objects.select_related('user__sector', 'liberado_por')
                         .order_by('user__first_name', 'user__last_name'))
    except DatabaseError:
        return None
    return [{'id': a.pk, 'pessoa': pessoa_curta(a.user), 'email': a.user.email, 'observacao': a.observacao,
             'liberado_por': nome(a.liberado_por), 'criado_em': dados.iso(a.criado_em)} for a in liberados]


@api(('GET', 'POST'))
def acessos(request):
    """GET: a lista. POST {user, observacao}: libera a pessoa (views.acessos), que é avisada pelo sino."""
    negado = _so_superadmin(request)
    if negado:
        return negado
    if request.method == 'POST':
        _resposta, mensagens = chamar_web(request, web.acessos)
        # "já é SUPERADMIN" e "já estava na lista" vêm como info na web: nada foi feito.
        if mensagens and all(n == 'info' for n, _t in mensagens):
            return erro(mensagens[0][1], acessos=_lista_de_acessos() or [])
        return resposta_da_web(mensagens, acessos=_lista_de_acessos() or [])
    lista = _lista_de_acessos()
    return Response({'acessos': lista or [], 'sem_tabela': lista is None,
                     'explicacao': ('Quem está nesta lista cuida dos cartões como o SUPERADMIN: vê todos, cria, '
                                    'lança gasto e concilia fatura. Só não mexe nesta lista.')})


@api(('POST',))
def acesso_remover(request, pk):
    negado = _so_superadmin(request)
    if negado:
        return negado
    get_object_or_404(AcessoCartoes, pk=pk)
    _resposta, mensagens = chamar_web(request, web.acesso_remover, pk)
    return resposta_da_web(mensagens, acessos=_lista_de_acessos() or [])


urlpatterns = [
    path('', painel, name='m_cartoes'),
    path('opcoes/', opcoes, name='m_cartoes_opcoes'),
    path('novo/', criar, name='m_cartoes_criar'),
    path('acessos/', acessos, name='m_cartoes_acessos'),
    path('acessos/<int:pk>/remover/', acesso_remover, name='m_cartoes_acesso_remover'),
    *rotas_fatura,
    path('<int:pk>/', extrato, name='m_cartoes_extrato'),
    path('<int:pk>/ativo/', ativo, name='m_cartoes_ativo'),
    path('<int:pk>/responsavel/', responsavel, name='m_cartoes_responsavel'),
    path('<int:pk>/exportar/', exportar, name='m_cartoes_exportar'),
    *rotas_gasto,
]
