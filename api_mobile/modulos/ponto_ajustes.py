"""Ajuste de ponto na Sólides pelo app — pedir (colaborador) e decidir/editar (setor responsável).

Mesmo fluxo de ``tangerino/ajustes.py`` (ponto-ajuste-portal): nasce desligado
(``ConfiguracaoTangerino.ajustes_ativo`` + ``ajustes_setor``) e cada escrita passa pela
view web correspondente, que chama o serviço:

- pedir / editar direto → ``tangerino.views.ajuste_solicitar`` (tangerino/views.py:1528 →
  ``ajustes.criar``; com ``direto`` só o setor responsável, e aí já grava na Sólides);
- aprovar / recusar → ``tangerino.views.ajuste_decidir`` (tangerino/views.py:1598 →
  ``ajustes.aprovar``/``recusar``; aprovar grava na Sólides por ``ajustes.aplicar``);
- batidas de uma pessoa num dia → ``tangerino.views.ajuste_dia`` (tangerino/views.py:1579);
- tela do setor responsável → o que ``tangerino.views.ajustes`` (tangerino/views.py:1558) lista,
  com a mesma trava ``ajustes.e_responsavel``.
"""
from django.contrib.auth import get_user_model
from django.urls import path
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from .ponto_comum import PERM, PERM_NA_JORNADA, FechadoNaJornada, chamar_view, dados_do_corpo, erro, json_da_resposta


def _Sol():
    from tangerino.models import SolicitacaoAjustePonto
    return SolicitacaoAjustePonto


def pedido(request, a, com_pessoa=False):
    from django.utils import timezone

    def hhmm(dt):
        return timezone.localtime(dt).strftime('%H:%M') if dt else None

    saida = {'id': a.pk, 'tipo': a.tipo, 'tipo_nome': a.get_tipo_display(), 'dia': a.dia.isoformat(),
             'resumo': a.resumo, 'motivo': a.motivo, 'status': a.status, 'status_nome': a.get_status_display(),
             'resposta': a.resposta or None, 'criado_em': dados.iso(a.criado_em),
             'antigo': hhmm(a.horario_antigo), 'novo': hhmm(a.horario_novo),
             'justificativa': a.justificativa_texto or None, 'direto': a.direto,
             'decidido_em': dados.iso(a.decidido_em), 'aplicada_em': dados.iso(a.aplicada_em),
             'retorno_solides': (a.retorno_solides or '')[:300] if a.status == a.ERRO else None,
             'pode_cancelar': a.status == a.PENDENTE and a.solicitante_id == request.user.pk}
    if com_pessoa:
        saida['pessoa'] = dados.pessoa(request, a.usuario)
        saida['solicitante'] = dados.pessoa(request, a.solicitante)
        saida['decidido_por'] = dados.pessoa(request, a.decidido_por)
    return saida


def _justificativas():
    from tangerino.client import justificativas_edicao
    return [{'id': j.get('id'), 'nome': j.get('description') or str(j.get('id'))}
            for j in justificativas_edicao() if j.get('id')]


@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM_NA_JORNADA)
def ajustes(request):
    """GET: se está ligado, os tipos, as justificativas e os meus pedidos. POST: pedir/editar direto.

    O GET é o que o "Meu ponto" mostra (aberto no bloqueio de jornada, como /ponto/ na web); o POST
    é o /ponto/ajustes/solicitar/, que a web fecha nesse bloqueio.
    """
    from tangerino import ajustes as svc
    from tangerino import views as web
    Sol = _Sol()
    if request.method == 'POST':
        FechadoNaJornada().has_permission(request, None)
        # ajuste_solicitar lê o corpo JSON cru (tipo, dia, antigo, novo, motivo, justificativa_id,
        # justificativa_texto, direto, usuario_id) — o mesmo do modal da web (_modal_ajuste.html).
        resposta, _avisos = chamar_view(request, web.ajuste_solicitar)
        corpo = json_da_resposta(resposta)
        sol = Sol.objects.filter(pk=corpo.get('id')).select_related('usuario', 'solicitante', 'decidido_por').first() \
            if corpo.get('id') else None
        saida = {'ok': bool(corpo.get('ok')), 'mensagem': corpo.get('msg') or None, 'erro': corpo.get('erro') or None,
                 'pedido': pedido(request, sol, com_pessoa=True) if sol else None}
        return Response(saida, status=resposta.status_code if resposta.status_code >= 400 else 200)

    config = web.ConfiguracaoTangerino.get()
    ligado = svc.ligado(config)
    user = request.user
    return Response({
        'ligado': ligado,
        'vinculado': bool(user.tangerino_employee_id),
        'responsavel': svc.e_responsavel(user, config),
        'setor': config.ajustes_setor.name if config.ajustes_setor_id else None,
        'tipos': [{'valor': v, 'rotulo': r} for v, r in Sol.TIPOS],
        'justificativas': _justificativas() if ligado else [],
        'pedidos': [pedido(request, a) for a in user.ajustes_de_ponto.select_related('decidido_por')[:20]] if ligado else [],
    })


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def painel(request):
    """A tela /ponto/ajustes/ do setor responsável: pendentes (e com erro), histórico e quem editar."""
    from tangerino import ajustes as svc
    from tangerino.models import ConfiguracaoTangerino
    Sol = _Sol()
    config = ConfiguracaoTangerino.get()
    if not svc.e_responsavel(request.user, config):
        raise PermissionDenied('A tela de ajustes de ponto é do setor responsável.')
    base = Sol.objects.select_related('usuario', 'usuario__sector', 'solicitante', 'solicitante__sector',
                                      'decidido_por', 'decidido_por__sector')
    pessoas = (get_user_model().objects.filter(is_active=True, tangerino_employee_id__isnull=False)
               .select_related('sector').order_by('first_name', 'last_name'))
    return Response({
        'setor': config.ajustes_setor.name if config.ajustes_setor_id else None,
        'pendentes': [pedido(request, a, True) for a in base.filter(status__in=[Sol.PENDENTE, Sol.ERRO]).order_by('criado_em')],
        'historico': [pedido(request, a, True) for a in base.exclude(status__in=[Sol.PENDENTE, Sol.ERRO])[:60]],
        'pessoas': [{'id': p.pk, 'nome': p.get_full_name() or p.email, 'detalhe': p.sector.name if p.sector_id else None}
                    for p in pessoas],
        'tipos': [{'valor': v, 'rotulo': r} for v, r in Sol.TIPOS],
        'justificativas': _justificativas(),
    })


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def dia(request):
    """As batidas de uma pessoa num dia (view ``ajuste_dia``, que confere ``e_responsavel``)."""
    from tangerino import views as web
    resposta, _avisos = chamar_view(request, web.ajuste_dia, metodo='GET')
    corpo = json_da_resposta(resposta)
    if not corpo.get('ok'):
        return erro(corpo.get('erro') or 'Não foi possível buscar as batidas.',
                    status=resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'nome': corpo.get('nome'), 'eventos': [
        {'tipo': e['tipo'], 'iso': e['iso'], 'hora': e['hhmm']} for e in corpo.get('eventos') or []]})


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM)
def decidir(request, pk):
    """Aprovar (grava na Sólides) ou recusar (com motivo) — a view ``ajuste_decidir``."""
    from tangerino import views as web
    Sol = _Sol()
    corpo = dados_do_corpo(request)
    acao = str(corpo.get('acao') or '')
    if acao not in ('aprovar', 'recusar'):
        return erro('Escolha aprovar ou recusar.')
    sol = Sol.objects.filter(pk=pk).first()
    if sol is None:
        return erro('Pedido não encontrado.', status=404)
    _resposta, avisos = chamar_view(request, web.ajuste_decidir, pk,
                                    post={'acao': acao, 'resposta': corpo.get('resposta') or ''})
    sol.refresh_from_db()
    erros = [t for nivel, t in avisos if nivel == 'error']
    sucesso = [t for nivel, t in avisos if nivel == 'success']
    if erros and not (acao == 'aprovar' and sol.status == Sol.ERRO):
        return erro(erros[0])
    return Response({'ok': sol.status in (Sol.APLICADA, Sol.RECUSADA), 'mensagem': (sucesso or erros or [None])[0],
                     'pedido': pedido(request, sol, True)})


urlpatterns = [
    path('ajustes-solides/', ajustes, name='ponto_ajustes_solides'),
    path('ajustes-solides/painel/', painel, name='ponto_ajustes_painel'),
    path('ajustes-solides/dia/', dia, name='ponto_ajustes_dia'),
    path('ajustes-solides/<int:pk>/decidir/', decidir, name='ponto_ajustes_decidir'),
]
