"""Bater ponto pelo app — o MESMO caminho do botão "Bater entrada/saída" do portal.

- ``GET bater/``: o que a tela pode oferecer, com as contas da web:
  ``tangerino.views._registro_pelo_portal`` (tangerino/views.py:155 — interruptor
  ``permitir_bater_ponto``/``permitir_ponto_atrasado`` e o serviço da Sólides no ar),
  ``ConfiguracaoTangerino.exigir_foto``, o status do dia (``ponto.resumo_para_usuario``), a
  volta mínima do almoço (``regras_jornada.volta_do_almoco_liberada``) e os avisos de intervalo
  (``regras_jornada.avisos``) — os mesmos de ``api_ponto_status`` (tangerino/views.py:457).
- ``POST bater/``: chama a própria view ``tangerino.views.api_bater_ponto``
  (tangerino/views.py:520) com a pessoa do token e o mesmo corpo JSON que o navegador manda
  (``foto`` em data URL JPEG, ``latitude``/``longitude``; ou ``atrasado``/``quando``/
  ``justificativa_id`` na marcação retroativa). Tudo o que ela confere (interruptor, vínculo,
  foto obrigatória, intervalo mínimo, data no futuro) e grava (``RegistroPontoPortal``) é o
  da web — quem fala com a Sólides é ``tangerino.client.registrar_ponto``/
  ``registrar_ponto_atrasado``, chamados por ela.
- ``GET/POST jornada/``: a tela ``/ponto/bloqueado/`` (tangerino/views.py:350): o motivo do
  bloqueio de jornada e o "já bati, conferir de novo" (``reconferir``).

Estes endpoints ficam abertos no bloqueio de jornada, como ``/ponto/`` e ``/api/tangerino/ponto/``
na web (tangerino/middleware.py:82-93).
"""
from django.core.cache import caches
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from .ponto_comum import PERM_NA_JORNADA, chamar_view, json_da_resposta


def _config():
    from tangerino.models import ConfiguracaoTangerino
    return ConfiguracaoTangerino.get()


def _exigir_ponto(user):
    """A trava ``modulo_liberado`` das views do ponto (tangerino/views.py:58)."""
    config = _config()
    if not config.libera_ponto(user):
        raise PermissionDenied('O Ponto não está liberado para você.')
    return config


def _hhmm(dt):
    if not dt:
        return None
    return (timezone.localtime(dt) if timezone.is_aware(dt) else dt).strftime('%H:%M')


def _esquecer_bloqueio(user):
    """Depois de bater: o portal libera na hora (limpar_decisao) e o app também (cache do 423)."""
    from tangerino.middleware import limpar_decisao
    limpar_decisao(user)
    try:
        caches['local'].delete(f'api_mobile:bloqueio:{user.pk}')
    except Exception:  # noqa: BLE001 — cache fora não impede nada
        pass


def estado_do_registro(user, config):
    """O que ``meu_ponto``/``api_ponto_status`` mostram para decidir o botão (sem nada de escrita)."""
    from tangerino import ponto as ponto_svc
    from tangerino import regras_jornada as regras
    from tangerino.client import integracao_ativa, justificativas_edicao
    from tangerino.models import nao_bate_ponto
    from tangerino.views import _registro_pelo_portal

    portal = _registro_pelo_portal(config)
    saida = {
        'integracao_ativa': integracao_ativa(),
        'vinculado': bool(user.tangerino_employee_id),
        'isento': nao_bate_ponto(user),
        'pode_bater': bool(portal['pode_bater_ponto']),
        'pode_atrasado': bool(portal['pode_ponto_atrasado']),
        'registro_indisponivel': bool(portal['registro_indisponivel']),
        # Desligado pelo RH (nem o portal oferece): a tela vira só consulta, como na web.
        'registro_desligado': not (config.permitir_bater_ponto or config.permitir_ponto_atrasado),
        'url_relogio_web': portal['url_relogio_web'],
        'exige_foto': bool(config.exigir_foto),
        'almoco_minimo_minutos': config.intervalo_do_dia()[0],  # o do dia da semana (02/12/2026)
        'disponivel': False,
        'motivo': None,
        'situacao': None, 'rotulo': None, 'proxima_acao': 'ENTRADA', 'dentro': False, 'desde': None,
        'trabalhado': None, 'trabalhado_segundos': 0, 'eventos': [], 'marcos': [], 'pendencias': [],
        'avisos': [], 'volta_liberada': True, 'falta_para_volta': 0,
        'justificativas': [],
        'agora': timezone.localtime().isoformat(),
    }
    if saida['pode_atrasado']:
        saida['justificativas'] = [{'id': j.get('id'), 'nome': j.get('description') or str(j.get('id'))}
                                   for j in justificativas_edicao() if j.get('id')]
    resumo = ponto_svc.resumo_para_usuario(user)
    if not resumo.get('disponivel'):
        saida['motivo'] = resumo.get('motivo')
        return saida
    liberada, falta = regras.volta_do_almoco_liberada(resumo, config)
    saida.update({
        'disponivel': True,
        'situacao': resumo['situacao'],
        'rotulo': resumo['rotulo'],
        'proxima_acao': resumo['proxima_acao'],
        'dentro': resumo['dentro'],
        'desde': dados.iso(resumo['desde']),
        'trabalhado': resumo['trabalhado_hhmm'],
        'trabalhado_segundos': resumo['trabalhado_segundos'],
        'eventos': [{'tipo': e['tipo'], 'hora': _hhmm(e['quando']), 'iso': dados.iso(e['quando']),
                     'editado': bool(e.get('editado'))} for e in resumo['eventos']],
        'marcos': [{'rotulo': 'Entrada', 'feito': resumo['bateu_entrada']},
                   {'rotulo': 'Saída para intervalo', 'feito': resumo['saiu_almoco']},
                   {'rotulo': 'Volta do intervalo', 'feito': resumo['voltou_almoco']}],
        'pendencias': [{'dia': p['dia'].isoformat(), 'hora': _hhmm(p['entrada']), 'entrada': dados.iso(p['entrada'])}
                       for p in resumo.get('pendencias') or []],
        'avisos': [{'chave': a.get('chave'), 'titulo': a.get('titulo'), 'texto': a.get('texto')}
                   for a in regras.avisos(resumo, config)],
        'volta_liberada': bool(liberada),
        'falta_para_volta': falta,
    })
    return saida


@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM_NA_JORNADA)
def bater(request):
    """GET: o estado do botão. POST: bate (ou registra a retroativa) pela view da web."""
    config = _exigir_ponto(request.user)
    if request.method == 'GET':
        return Response(estado_do_registro(request.user, config))

    from tangerino import views as web
    resposta, _avisos = chamar_view(request, web.api_bater_ponto)
    corpo = json_da_resposta(resposta)
    if not corpo:
        corpo = {'sucesso': False, 'erro': 'O servidor não confirmou o registro. Confira as marcações antes de tentar de novo.'}
    if corpo.get('sucesso'):
        _esquecer_bloqueio(request.user)
    # A view devolve 200 até quando a Sólides recusa (o motivo vem em "erro"): o status segue o dela.
    return Response(corpo, status=resposta.status_code)


@api_view(['GET', 'POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes(PERM_NA_JORNADA)
def jornada(request):
    """A trava de jornada de hoje (``middleware.decidir_bloqueio``); POST = "já bati, conferir de novo"."""
    from tangerino.client import invalidar_cache_marcacoes
    from tangerino.middleware import decidir_bloqueio
    user = request.user
    if request.method == 'POST':
        # tangerino/views.py:360 (bloqueado?reconferir=1): derruba o cache e olha de novo na API.
        _esquecer_bloqueio(user)
        if user.tangerino_employee_id:
            invalidar_cache_marcacoes(user.tangerino_employee_id)
    try:
        motivo = decidir_bloqueio(user)
    except Exception:  # noqa: BLE001 — mesma régua da tela web: falha aberta
        motivo = None
    if not motivo:
        _esquecer_bloqueio(user)
    config = _config()
    saida = {'bloqueado': bool(motivo), 'motivo': None}
    if motivo:
        saida['motivo'] = {k: motivo.get(k) for k in ('motivo', 'titulo', 'texto', 'minutos', 'falta_para_o_minimo')}
    if config.libera_ponto(user):
        saida['registro'] = estado_do_registro(user, config)
    return Response(saida)
