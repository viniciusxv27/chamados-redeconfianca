"""Acompanhamento de Fibras no app (/api/mobile/v1/m/acompanhamento_fibras/), 02/12/2026.

O /acompanhamento-fibras/ da web (app ``acompanhamento_fibras``, commit 745246fc) com o MESMO acesso:

- Entrada: ``acompanhamento_fibras.permissoes.pode_ver`` — o gate do item do menu
  (acompanhamento_fibras/context_processors.py) e do ``_exige_acesso`` das views: SUPERADMIN sempre;
  gerente (hierarquia PADRAO com "Gerente" no cargo) só depois da liberação, e só as fibras da loja dele
  (``fibras_do_usuario``: setor principal casado com o PDV de Fibras).
- **Kanban** (``GET ''``): a conta da view ``kanban`` (acompanhamento_fibras/views.py:68) — mesmo período
  (``PERIODOS``/``_filtrar_periodo``), loja só para o SUPERADMIN, mesma busca, mesmas colunas
  (``_colunas_do_kanban``), mesmo limite por coluna (``LIMITE_COLUNA``, "Ver mais" = ``?ver=<coluna>``),
  o protocolo do suporte aberto (``_tratativas_abertas``) e, para o SUPERADMIN, a liberação e o resumo dos
  gerentes (``_resumo_gerentes``). Só leitura: a view web renderiza HTML, então a leitura é remontada aqui
  com as MESMAS funções dela.
- **Agendadas para o dia** (14/12/2026; ``?agenda=hoje|AAAA-MM-DD``): ``_dia_da_agenda`` e ``_agenda_do_dia`` da
  view: tudo o que está agendado para aquele dia, de qualquer mês de venda (o período não corta), por loja, com a
  mesma loja e busca. ``agendadas_hoje`` é o número do botão.
- **Liberar/Bloquear para os gerentes** (``POST liberacao/``): a própria view ``liberacao`` (só SUPERADMIN).
- **Ficha** (``GET <id>/``): a própria view ``ficha`` (JSON da venda, histórico e suportes).
- **Tratar Fibra** (``POST <id>/tratar/``): a própria view ``tratar`` (abre o suporte "SUPORTE FIXA" para a
  Ilha pela view do Suporte; não duplica se já houver um aberto).
- **Chat do suporte** (``GET/POST <id>/chat/<chat_id>/``): o "Abrir o chat" da ficha (kanban.html:288 abre a
  janela de Suporte do portal). Só chats ligados a uma tratativa desta venda; a leitura e o envio são as
  views do Suporte (projects/views_chat.py ``get_support_chat``/``send_support_message``), com a trava delas.
"""
import json

from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.response import Response

from ..arquivos import link, registrar
from ..autenticacao import TokenMobileAuthentication
from . import permissao
from .impulso_portal import chamar_view, primeiro_erro, sucesso


def pode_entrar(user):
    from acompanhamento_fibras.permissoes import pode_ver
    return pode_ver(user)


MODULO = {'rotulo': 'Acompanhamento de Fibras', 'descricao': 'Kanban das vendas de fibra da loja e Tratar Fibra',
          'icone': 'git-pull-request-outline', 'cor': '#6D28D9', 'pode_entrar': pode_entrar}


def _api(*metodos):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser])(funcao)
        funcao = permission_classes([permissao('acompanhamento_fibras')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos or ('GET',)))(funcao)
    return decorar


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


def _web():
    from acompanhamento_fibras import views
    return views


def _json(resposta):
    try:
        return json.loads(resposta.content or b'{}')
    except (ValueError, AttributeError):
        return {}


def _nome(user):
    if not user:
        return None
    return (user.get_full_name() or user.get_username()).strip() or None


def _cartao(f, suporte):
    """Um cartão do Kanban (os campos de templates/acompanhamento_fibras/kanban.html:157-169)."""
    return {
        'id': f.id, 'venda': f.numero_da_venda, 'cliente': f.cliente or '', 'plano': f.plano or '',
        'valor': float(f.valor or 0), 'loja': f.pdv or '', 'vendedor': f.vendedor or '',
        'data_venda': f.data_da_venda.isoformat() if f.data_da_venda else None,
        'agendamento': f.data_agendamento.isoformat() if f.data_agendamento else None,
        'status': f.status, 'status_manual': bool(f.status_manual), 'suporte_aberto': suporte or None,
    }


def _consulta_exportar(periodo, loja, busca, agenda_dia):
    """Os filtros do app no endereço da exportação da web. O app filtra por ``periodo`` (30/60/90 dias, mês,
    tudo); a web, por De/Até — aqui vira o mesmo recorte de ``views._filtrar_periodo``."""
    from datetime import timedelta
    from urllib.parse import urlencode

    from django.utils import timezone

    hoje = timezone.localdate()
    par = {}
    if agenda_dia:
        par['agenda'] = agenda_dia.isoformat()
    elif periodo == 'tudo':
        par['periodo'] = 'todos'
    elif periodo == 'mes':
        par['de'] = hoje.replace(day=1).isoformat()
    else:
        par['de'] = (hoje - timedelta(days=int(periodo) if periodo in ('30', '60', '90') else 60)).isoformat()
    if loja:
        par['loja'] = loja
    if busca:
        par['q'] = busca
    return urlencode(par) or '-'


@registrar('acompanhamento_fibras_xlsx')
def _excel(user, obj_id):
    """A própria ``views.exportar`` (mesmo acesso de cada pessoa, sem o limite por coluna), conferida de novo."""
    import io
    from urllib.parse import parse_qsl

    from django.core.exceptions import PermissionDenied
    from django.test import RequestFactory

    if not pode_entrar(user):
        raise PermissionDenied
    par = dict(parse_qsl('' if obj_id == '-' else (obj_id or '')))
    req = RequestFactory().get('/acompanhamento-fibras/exportar/', par)
    req.user = user
    resposta = _web().exportar(req)
    if resposta.status_code != 200:
        raise PermissionDenied
    nome = 'acompanhamento-fibras.xlsx'
    disposicao = resposta.get('Content-Disposition') or ''
    if 'filename=' in disposicao:
        nome = disposicao.split('filename=', 1)[1].strip('"; ') or nome
    return (io.BytesIO(resposta.content), nome,
            resposta.get('Content-Type') or 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


# ── Kanban ───────────────────────────────────────────────────────────────────

@_api('GET')
def kanban(request):
    """A tela /acompanhamento-fibras/ (views.py:68 ``kanban``), em JSON."""
    from acompanhamento_fibras.models import ConfiguracaoAcompanhamento
    from django.utils import timezone

    from acompanhamento_fibras.permissoes import fibras_do_usuario, is_superadmin, pdvs_do_usuario
    from fibras.models import Fibra

    web = _web()
    user = request.user
    superadmin = is_superadmin(user)
    base = fibras_do_usuario(user)
    p = request.query_params

    periodo = p.get('periodo') or '60'
    if periodo not in dict(web.PERIODOS):
        periodo = '60'
    busca = (p.get('q') or '').strip()
    ver_tudo = p.get('ver') or ''

    lojas = []
    if superadmin:
        lojas = sorted({x for x in Fibra.objects.order_by().values_list('pdv', flat=True).distinct() if x})
    else:  # quem tem carteira (coordenador) filtra entre as lojas dele; gerente de uma loja só não tem o que escolher
        meus = sorted(pdvs_do_usuario(user))
        lojas = meus if len(meus) > 1 else []
    loja = (p.get('loja') or '').strip()
    if loja not in lojas:
        loja = ''
    qs = base
    if loja:
        qs = qs.filter(pdv=loja)
    if busca:  # views.py:89-96
        digitos = ''.join(c for c in busca if c.isdigit())
        cond = (Q(cliente__icontains=busca) | Q(numero_da_venda__icontains=busca)
                | Q(numero_protocolo__icontains=busca) | Q(vendedor__icontains=busca)
                | Q(numero_acesso__icontains=busca))
        if len(digitos) >= 5:
            cond |= Q(cpf__icontains=digitos)
        qs = qs.filter(cond)
    agendadas_hoje = qs.filter(data_agendamento=timezone.localdate()).count()
    agenda_dia = web._dia_da_agenda(p.get('agenda'))
    qs = qs.filter(data_agendamento=agenda_dia) if agenda_dia else web._filtrar_periodo(qs, periodo)

    contagem = dict(qs.order_by().values_list('status').annotate(n=Count('id')))
    colunas_def = web._colunas_do_kanban(bool(contagem.get(Fibra.STATUS_PENDENTE)))
    campos = ('id', 'numero_da_venda', 'cliente', 'plano', 'valor', 'pdv', 'vendedor', 'data_da_venda',
              'data_agendamento', 'status', 'status_manual')
    agenda = web._agenda_do_dia(qs, agenda_dia, '', campos) if agenda_dia else None
    colunas, ids = [], []
    for chave, rotulo in ([] if agenda else colunas_def):
        limite = None if ver_tudo == chave else web.LIMITE_COLUNA
        itens = qs.filter(status=chave).order_by('-data_da_venda', '-id').only(*campos)
        itens = list(itens[:limite] if limite else itens)
        ids += [f.id for f in itens]
        colunas.append((chave, rotulo, itens, contagem.get(chave, 0)))
    abertas = web._tratativas_abertas(ids)

    saida = {
        'superadmin': superadmin,
        'periodo': periodo, 'periodos': [{'valor': v, 'rotulo': r} for v, r in web.PERIODOS],
        'loja': loja, 'lojas': lojas, 'busca': busca, 'ver': ver_tudo,
        'total': sum(contagem.values()), 'limite_coluna': web.LIMITE_COLUNA,
        'minha_loja': None if superadmin else (getattr(getattr(user, 'sector', None), 'name', '') or ''),
        'colunas': [{'chave': chave, 'rotulo': rotulo, 'total': total, 'faltam': max(total - len(itens), 0),
                     'itens': [_cartao(f, abertas.get(f.id)) for f in itens]}
                    for chave, rotulo, itens, total in colunas],
        'agendadas_hoje': agendadas_hoje,
        'agenda': {**agenda, 'dia': agenda_dia.isoformat(),
                   'lojas': [{'nome': l['nome'], 'itens': [_cartao(f, f.suporte_aberto) for f in l['itens']]}
                             for l in agenda['lojas']]} if agenda else None,
        'liberacao': None,
        'url_web': '/acompanhamento-fibras/',
        # "Exportar" (fea58630): o Excel da web (views.exportar) com os filtros desta tela; some sem venda.
        'total_exportar': (agenda['total'] if agenda else sum(contagem.values())),
        'excel': (link(request, 'acompanhamento_fibras_xlsx', _consulta_exportar(periodo, loja, busca, agenda_dia))
                  if (agenda['total'] if agenda else sum(contagem.values())) else None),
    }
    if superadmin:
        config = ConfiguracaoAcompanhamento.objects.order_by('id').first()
        saida['liberacao'] = {
            'liberado': bool(config and config.liberado_gerentes),
            'por': _nome(config.alterado_por) if config and config.alterado_por_id else None,
            'em': config.alterado_em.isoformat() if config and config.alterado_em else None,
            'gerentes': web._resumo_gerentes(),
        }
    return Response(saida)


@_api('POST')
def liberacao(request):
    """Liberar/Bloquear para os gerentes: a view ``liberacao`` (views.py:156), só SUPERADMIN."""
    from acompanhamento_fibras.permissoes import is_superadmin

    if not is_superadmin(request.user):
        return _erro('Só o SUPERADMIN e a Administração liberam o Acompanhamento de Fibras.', status.HTTP_403_FORBIDDEN)
    liberar = request.data.get('liberar')
    liberar = liberar is True or str(liberar).lower() in ('1', 'true', 'sim')
    resposta, avisos = chamar_view(request, _web().liberacao, post={'liberar': '1' if liberar else '0'})
    falha = primeiro_erro(avisos)
    if falha or resposta.status_code not in (200, 302):
        return _erro(falha or 'Não deu para mudar a liberação agora.')
    return Response({'ok': True, 'liberado': liberar, 'mensagem': sucesso(avisos, 'Liberação atualizada.')})


# ── Ficha e Tratar Fibra ─────────────────────────────────────────────────────

@_api('GET')
def ficha(request, pk):
    """A ficha da venda: a view ``ficha`` (views.py:183) — 404 fora do recorte da pessoa."""
    try:
        resposta, _ = chamar_view(request, _web().ficha, pk, metodo='GET', get={}, xhr=True)
    except Http404:
        return _erro('Venda não encontrada.', status.HTTP_404_NOT_FOUND)
    conteudo = _json(resposta)
    if resposta.status_code != 200 or not conteudo.get('ok'):
        return _erro(conteudo.get('erro') or 'Venda não encontrada.', resposta.status_code
                     if resposta.status_code >= 400 else 400)
    return Response({'fibra': conteudo['fibra'], 'historico': conteudo.get('historico') or [],
                     'tratativas': conteudo.get('tratativas') or [],
                     'observacoes': conteudo.get('observacoes') or []})


@_api('POST')
def observacao(request, pk):
    """Salvar uma observação na ficha: a view ``observacao`` da web (mesmo recorte e mesmo limite)."""
    try:
        resposta, _ = chamar_view(request, _web().observacao, pk, post={'texto': str(request.data.get('texto') or '')}, xhr=True)
    except Http404:
        return _erro('Venda não encontrada.', status.HTTP_404_NOT_FOUND)
    conteudo = _json(resposta)
    if resposta.status_code != 200 or not conteudo.get('ok'):
        return _erro(conteudo.get('erro') or 'Não deu para salvar a observação.', resposta.status_code
                     if resposta.status_code >= 400 else 400)
    return Response({'ok': True, 'mensagem': conteudo['mensagem'], 'observacoes': conteudo['observacoes']})


@_api('POST')
def tratar(request, pk):
    """Tratar Fibra: a view ``tratar`` (views.py:276) abre o suporte "SUPORTE FIXA" pela view do Suporte."""
    descricao = str(request.data.get('descricao') or '').strip()
    try:
        resposta, _ = chamar_view(request, _web().tratar, pk, post={'descricao': descricao}, xhr=True)
    except Http404:
        return _erro('Venda não encontrada.', status.HTTP_404_NOT_FOUND)
    conteudo = _json(resposta)
    if resposta.status_code != 200 or not conteudo.get('ok'):
        return _erro(conteudo.get('erro') or 'Não deu para abrir o suporte.', resposta.status_code
                     if resposta.status_code >= 400 else 400)
    return Response({'ok': True, 'ja_aberto': bool(conteudo.get('ja_aberto')), 'chat_id': conteudo.get('chat_id'),
                     'protocolo': conteudo.get('protocolo'), 'posicao': conteudo.get('posicao'),
                     'mensagem': conteudo.get('mensagem') or 'Suporte aberto.'})


# ── Chat do suporte da tratativa ─────────────────────────────────────────────

def _chat_da_venda(request, pk, chat_id):
    """O chat só se for de uma tratativa desta venda, e a venda no recorte da pessoa."""
    from acompanhamento_fibras.models import TratativaFibra
    from acompanhamento_fibras.permissoes import fibras_do_usuario

    fibra = get_object_or_404(fibras_do_usuario(request.user), pk=pk)
    if not TratativaFibra.objects.filter(fibra=fibra, chat_id=chat_id).exists():
        raise Http404
    return fibra


def _mensagens(request, conteudo):
    from .. import dados

    saida = []
    for m in conteudo.get('messages') or []:
        arquivos = []
        for a in m.get('files') or []:
            url = a.get('url') or ''
            arquivos.append({'nome': a.get('name') or 'arquivo', 'tipo': a.get('type') or '',
                             'url': dados.absoluta(request, url) if url.startswith('/') else url})
        saida.append({'id': m.get('id'), 'autor': (m.get('user') or {}).get('name') or None,
                      'suporte': bool((m.get('user') or {}).get('is_support')), 'minha': bool(m.get('is_own')),
                      'interna': bool(m.get('is_internal')), 'texto': m.get('message') or '',
                      'em': m.get('created_at') or '', 'arquivos': arquivos})
    return saida


@_api('GET', 'POST')
def chat(request, pk, chat_id):
    """GET: a conversa (``get_support_chat``). POST {texto}: ``send_support_message`` e devolve a conversa."""
    from projects import views_chat

    fibra = _chat_da_venda(request, pk, chat_id)
    if request.method == 'POST':
        texto = str(request.data.get('texto') or '').strip()
        if not texto:
            return _erro('Escreva a mensagem.')
        # A view lê JSON do corpo quando o pedido veio em JSON (o do app); aqui ela recebe o formulário.
        request._request.content_type = 'application/x-www-form-urlencoded'
        resposta, _ = chamar_view(request, views_chat.send_support_message, chat_id, post={'message': texto})
        enviado = _json(resposta)
        if not enviado.get('success'):
            return _erro(enviado.get('error') or 'Não deu para enviar a mensagem.')
    resposta, _ = chamar_view(request, views_chat.get_support_chat, chat_id, metodo='GET', get={})
    conteudo = _json(resposta)
    if not conteudo.get('success'):
        return _erro(conteudo.get('error') or 'Não deu para abrir o chat.', status.HTTP_403_FORBIDDEN)
    c = conteudo.get('chat') or {}
    return Response({
        'venda': fibra.numero_da_venda, 'cliente': fibra.cliente or '',
        'protocolo': c.get('protocol') or '', 'titulo': c.get('title') or '',
        'status': c.get('status') or '', 'status_rotulo': c.get('get_status_display') or '',
        'fechado': c.get('status') == 'FECHADO', 'posicao_fila': c.get('queue_position'),
        'atendente': (c.get('assigned_to') or {}).get('get_full_name') or None,
        'mensagens': _mensagens(request, conteudo),
    })


urlpatterns = [
    path('', kanban, name='acompanhamento_fibras_kanban'),
    path('liberacao/', liberacao, name='acompanhamento_fibras_liberacao'),
    path('<int:pk>/', ficha, name='acompanhamento_fibras_ficha'),
    path('<int:pk>/tratar/', tratar, name='acompanhamento_fibras_tratar'),
    path('<int:pk>/observacao/', observacao, name='acompanhamento_fibras_observacao'),
    path('<int:pk>/chat/<int:chat_id>/', chat, name='acompanhamento_fibras_chat'),
]
