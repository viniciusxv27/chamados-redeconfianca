"""Checklists no app — a parte de gestão (o que a web tem além de "meus checklists").

Incluído pelo ``urlpatterns`` de ``api_mobile/modulos/checklists.py`` (mesmo prefixo ``m/checklists/``)
e com a mesma porta de entrada (``permissao('checklists')`` = ``tem_acesso(user, 'checklists')``,
que é o ``@fechado_para_padrao('checklists')`` de toda view web).

Regra nenhuma reescrita para GRAVAR: toda ação chama a própria view do portal com o usuário do
token (``_chamar``) e devolve os recados/JSON que ela daria na tela:

- atribuir ............ ``create_assignment`` (checklists/views.py:279) — inclusive o "vai para
                         aprovação" de quem não é SUPERADMIN nem aprovador (:378-391);
- desatribuir ......... ``api_unassign_checklist`` (:1270; quem atribuiu ou SUPERADMIN, :1281-1285);
- modelos ............. ``create_template`` / ``edit_template`` / ``delete_template`` (:1360/:1461/:1568;
                         só ``has_checklist_admin_permission``, :38). Duplicar não existe na web: o app
                         abre o formulário de criar já preenchido com o modelo e salva por ``create_template``;
- aprovar/reprovar .... ``approve_checklist``/``reject_checklist`` (:1704/:1739), em lote
                         ``approve_all_checklists``/``reject_all_checklists`` (:1790/:1832) e por tarefa
                         ``approve_task``/``reject_task``/``unapprove_task`` (:1887/:1929/:1976);
- atribuições pendentes ``api_approve_pending_assignment`` e afins (:2909/:2968/:3018/:3089);
- aprovadores ......... ``api_add_assignment_approver``/``api_remove_assignment_approver`` (:2781/:2834);
- excluir execuções ... ``api_delete_executions``/``api_delete_duplicate_executions``/
                         ``api_delete_filtered_executions`` (:3146/:3194/:3297);
- exportar ............ a resposta CSV da própria ``export_checklists`` (:2162).

As LISTAS (aprovações, execuções do admin, relatório, pendentes, aprovadores) repetem as consultas
das telas web — cada uma cita as linhas de onde veio — só para virar JSON (a web desenha HTML).
Nenhuma dessas views manda WhatsApp, e-mail nem push.
"""
import copy
import json
from datetime import datetime, timedelta

from django.contrib.messages import constants as niveis
from django.contrib.sessions.backends.base import SessionBase
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from . import checklists as base
from . import permissao

HIERARQUIAS_GESTAO = ['SUPERVISOR', 'ADMIN', 'SUPERADMIN', 'ADMINISTRATIVO']


def _api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([permissao('checklists')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _m():
    return base._m()


def _v():
    return base._v()


# ── Quem pode o quê (as contas das views web) ────────────────────────────────

def _superadmin(user):
    # checklists/views.py:2747, :2861, :2912 (e :383 no atribuir)
    return bool(user.is_superuser or getattr(user, 'hierarchy', None) == 'SUPERADMIN')


def _gestao(user):
    # checklists/views.py:1595-1598 (aprovações), :2020-2024 (relatório), :2166 (exportar),
    # :2455 (execuções do admin), :3150 (excluir execuções), :1188 (agenda do dia).
    return bool(user.is_superuser or getattr(user, 'hierarchy', None) in HIERARQUIAS_GESTAO)


def _admin_modelos(user):
    # checklists/views.py:1311/1363/1464/1571 → has_checklist_admin_permission (:38).
    return bool(_v().has_checklist_admin_permission(user))


def _aprovador(user):
    # checklists/views.py:2863-2866 / :2914-2917.
    return _m().ChecklistAssignmentApprover.objects.filter(user=user, is_active=True).exists()


def _setores_visiveis(user):
    return _v().get_user_visible_sector_ids(user, include_adm_for_admin_plus=True)


def _ver_pendentes(user):
    # checklists/views.py:2861-2869 (admin_pending_assignments).
    return _superadmin(user) or _aprovador(user) or getattr(user, 'hierarchy', None) in ['ADMIN', 'SUPERADMIN']


def _decidir_pendentes(user):
    # checklists/views.py:2912-2920 (aprovar/rejeitar atribuição pendente).
    return _superadmin(user) or _aprovador(user)


def _exigir(cond, msg='Você não tem permissão para acessar esta área.'):
    if not cond:
        raise PermissionDenied(msg)


def _poderes(user):
    return {
        'atribuir': bool(_setores_visiveis(user)),          # create_assignment GET, views.py:443-447
        'modelos': _admin_modelos(user),
        'aprovar': _gestao(user),
        'relatorio': _gestao(user),
        'exportar': _gestao(user),
        'execucoes': _gestao(user),
        'agenda_do_dia': _gestao(user),
        'aprovadores': _superadmin(user),
        'atribuicoes_pendentes': _ver_pendentes(user),
        'decidir_pendentes': _decidir_pendentes(user),
    }


# ── Ponte com as views do portal ─────────────────────────────────────────────

def _chamar(request, view, *args, metodo='POST', post=None, corpo=None, get=None, files=None):
    """Roda a view web com o usuário do token. ``post`` = campos de formulário; ``corpo`` = JSON
    (as views ``api_*`` leem ``request.body``); ``get`` = filtros da query string.

    Mesma ideia do ``_chamar_portal`` de checklists.py: cópia do request, sessão descartável e os
    recados da view recolhidos. Devolve (resposta, [(nivel, texto)])."""
    bruto = copy.copy(request._request)
    bruto.method = metodo
    campos = QueryDict('', mutable=True)
    for chave, valor in (post or {}).items():
        campos.setlist(chave, [str(v) for v in valor] if isinstance(valor, list) else [str(valor)])
    bruto._post = campos
    bruto._files = files if files is not None else MultiValueDict()
    consulta = QueryDict('', mutable=True)
    for chave, valor in (get or {}).items():
        if valor not in (None, ''):
            consulta[chave] = str(valor)
    bruto.GET = consulta
    bruto._body = json.dumps(corpo if corpo is not None else {}).encode('utf-8')
    bruto.META = {**bruto.META, 'REQUEST_METHOD': metodo}
    bruto.session = SessionBase()
    recados = base._Recados(bruto)
    bruto._messages = recados
    resposta = view(bruto, *args)
    textos = [(r.level, base._limpar(r.message)) for r in [*recados._loaded_messages, *recados._queued_messages]]
    return resposta, textos


def _json(resposta):
    try:
        conteudo = json.loads(resposta.content or b'{}')
    except ValueError:
        conteudo = {}
    return conteudo if isinstance(conteudo, dict) else {}


def _resposta_dos_recados(textos, padrao_ok, padrao_erro='O portal não aceitou o pedido.', **extra):
    erros = [t for n, t in textos if n >= niveis.ERROR]
    if erros:
        return Response({'erro': '\n'.join(erros)}, status=400)
    avisos = [t for n, t in textos if n == niveis.WARNING]
    certos = [t for n, t in textos if n in (niveis.SUCCESS, niveis.INFO)]
    mensagem = (certos or avisos or [padrao_ok])[0]
    return Response({'mensagem': mensagem, **extra})


def _resposta_da_api(resposta, padrao_ok='Feito.'):
    corpo = _json(resposta)
    if resposta.status_code >= 400 or corpo.get('error'):
        return Response({'erro': corpo.get('error') or 'O portal não aceitou o pedido.'},
                        status=resposta.status_code if resposta.status_code >= 400 else 400)
    return Response({'mensagem': corpo.get('message') or padrao_ok,
                     **{k: v for k, v in corpo.items() if k not in ('success', 'message')}})


def _texto(valor, limite=None):
    t = valor.strip() if isinstance(valor, str) else ''
    return t[:limite] if limite else t


def _int(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _data(texto):
    try:
        return datetime.strptime(str(texto or ''), '%Y-%m-%d').date()
    except ValueError:
        return None


def _pessoa_curta(user):
    if user is None:
        return None
    return {'id': user.pk, 'nome': user.get_full_name() or user.username,
            'setor': user.sector.name if getattr(user, 'sector_id', None) else None}


# ── Gestão: o que a pessoa pode e os contadores ─────────────────────────────

@_api()
def gestao(request):
    """Os atalhos de gestão que a web mostraria para a pessoa e os números do painel."""
    user = request.user
    m = _m()
    pode = _poderes(user)
    contadores = {'aguardando_aprovacao': 0, 'atribuicoes_pendentes': 0}
    if pode['aprovar']:
        # admin_approvals, stats (checklists/views.py:1647-1657).
        execs = m.ChecklistExecution.objects.filter(status='awaiting_approval')
        if not user.is_superuser:
            setores = _setores_visiveis(user)
            execs = execs.filter(assignment__template__sector_id__in=setores) if setores else execs.none()
        contadores['aguardando_aprovacao'] = execs.count()
    if pode['atribuicoes_pendentes']:
        contadores['atribuicoes_pendentes'] = _pendentes_visiveis(user).count()
    return Response({'pode': pode, 'contadores': contadores})


# ── Agenda do dia (o calendário do painel do gestor) ─────────────────────────

@_api()
def dia(request):
    """Todos os checklists de um dia pela ``api_get_day_checklists`` (checklists/views.py:1183)."""
    data = _data(request.query_params.get('data')) or timezone.localdate()
    resposta, _ = _chamar(request, _v().api_get_day_checklists, metodo='GET', get={'date': data.isoformat()})
    corpo = _json(resposta)
    if resposta.status_code >= 400:
        return Response({'erro': corpo.get('error') or 'Sem permissão.'}, status=resposta.status_code)
    nomes_status = dict(_m().ChecklistExecution.STATUS_CHOICES)
    nomes_periodo = {'morning': 'Manhã', 'afternoon': 'Tarde'}
    itens = [{
        'id': c['id'],
        'atribuicao_id': c['assignment_id'],
        'checklist': c['name'],
        'responsavel': c['assigned_to'],
        'responsavel_id': c['assigned_to_id'],
        'atribuido_por': c['assigned_by'] or None,
        'status': c['status'],
        'status_nome': nomes_status.get(c['status'], c['status']),
        'periodo': c['period'],
        'periodo_nome': nomes_periodo.get(c['period'], c['period']),
        'progresso': c['progress'],
        'pode_desatribuir': bool(c['can_unassign']) or _superadmin(request.user),
    } for c in corpo.get('checklists', [])]
    return Response({'data': data.isoformat(), 'itens': itens})


@_api(('POST',))
def desatribuir(request, pk):
    """Desativa a atribuição pela ``api_unassign_checklist`` (checklists/views.py:1270)."""
    get_object_or_404(_m().ChecklistAssignment, pk=pk)
    resposta, _ = _chamar(request, _v().api_unassign_checklist, pk)
    return _resposta_da_api(resposta, 'Checklist desatribuído.')


# ── Atribuir ─────────────────────────────────────────────────────────────────

def _modelo_curto(t, qtd=None):
    return {'id': t.pk, 'nome': t.name, 'descricao': t.description or '', 'setor': t.sector.name if t.sector_id else None,
            'setor_id': t.sector_id, 'ativo': t.is_active,
            'tarefas': qtd if qtd is not None else getattr(t, '_qtd_tarefas', None)}


@_api()
def atribuir_opcoes(request):
    """O formulário de create_assignment (GET, checklists/views.py:441-472)."""
    from communications.models import CommunicationGroup
    m = _m()
    user = request.user
    setores = _setores_visiveis(user)
    if not setores:
        return Response({'erro': 'Você precisa estar em um setor para criar checklists.'}, status=403)
    modelos = (m.ChecklistTemplate.objects.filter(sector_id__in=setores, is_active=True)
               .select_related('sector').com_qtd_tarefas().order_by('sector__name', 'name'))
    grupos = (CommunicationGroup.objects.filter(is_active=True)
              .annotate(n=Count('members', filter=Q(members__is_active=True), distinct=True)).order_by('name'))
    # Quem pula a aprovação: SUPERADMIN ou aprovador ativo (checklists/views.py:378-391).
    precisa_aprovacao = not (_superadmin(user) or _aprovador(user))
    return Response({
        'modelos': [_modelo_curto(t) for t in modelos],
        'grupos': [{'id': g.pk, 'nome': g.name, 'membros': g.n} for g in grupos],
        'agendas': [{'valor': v, 'rotulo': r} for v, r in m.ChecklistAssignment.SCHEDULE_CHOICES],
        'periodos': [{'valor': v, 'rotulo': r} for v, r in m.ChecklistAssignment.PERIOD_CHOICES],
        'precisa_aprovacao': precisa_aprovacao,
    })


@_api()
def atribuir_pessoas(request):
    """Busca de pessoas da ``api_search_users`` (checklists/views.py:1127): 2+ letras, 10 resultados."""
    resposta, _ = _chamar(request, _v().api_search_users, metodo='GET', get={'q': request.query_params.get('q', '')})
    return Response({'pessoas': [{'id': u['id'], 'nome': u['name'], 'setor': u['sector']}
                                 for u in _json(resposta).get('users', [])]})


@_api()
def atribuir_grupo(request, pk):
    """Membros ativos do grupo pela ``api_group_members`` (checklists/views.py:1157)."""
    resposta, _ = _chamar(request, _v().api_group_members, pk, metodo='GET')
    corpo = _json(resposta)
    if resposta.status_code >= 400:
        raise Http404
    return Response({'grupo': corpo.get('group_name'), 'total': corpo.get('total', 0),
                     'membros': [{'id': u['id'], 'nome': u['name'], 'setor': u['sector']} for u in corpo.get('members', [])]})


@_api(('POST',))
def atribuir(request):
    """Cria a atribuição pela ``create_assignment`` (checklists/views.py:279).

    Corpo: ``{"modelos": [ids], "tipo": "user"|"group", "pessoa": id, "grupo": id,
    "agenda": "this_week"|"weekdays_month"|"weekends_month"|"daily"|"custom", "periodo": "morning"|"afternoon"|"both",
    "inicio": "AAAA-MM-DD", "fim": "AAAA-MM-DD", "datas": ["AAAA-MM-DD", ...]}``."""
    d = request.data
    modelos = [str(i) for i in (d.get('modelos') or []) if _int(i)]
    datas = sorted({x for x in (d.get('datas') or []) if _data(x)})
    tipo = 'group' if d.get('tipo') == 'group' else 'user'
    post = {
        'template_ids': modelos,
        'assignment_type': tipo,
        'assigned_to': str(_int(d.get('pessoa')) or ''),
        'group_id': str(_int(d.get('grupo')) or ''),
        'schedule_type': _texto(d.get('agenda')),
        'period': _texto(d.get('periodo')) or 'both',
        'start_date': _texto(d.get('inicio')),
        'end_date': _texto(d.get('fim')),
        'custom_dates': json.dumps(datas),
    }
    with transaction.atomic():
        try:
            resposta, textos = _chamar(request, _v().create_assignment, post=post)
        except Http404:
            transaction.set_rollback(True)
            return Response({'erro': 'Pessoa ou grupo não encontrado.'}, status=400)
        if any(n >= niveis.ERROR for n, _ in textos):
            transaction.set_rollback(True)
    aguardando = any(n == niveis.INFO for n, _ in textos)
    return _resposta_dos_recados(textos, 'Checklist atribuído.', aguardando_aprovacao=aguardando)


# ── Modelos ──────────────────────────────────────────────────────────────────

@_api()
def modelos(request):
    """Lista de admin_templates (checklists/views.py:1308-1356): filtro por setor e situação, mais recentes primeiro."""
    from users.models import Sector

    from ..views import _pagina
    _exigir(_admin_modelos(request.user))
    m = _m()
    lista = m.ChecklistTemplate.objects.all().select_related('sector', 'created_by').com_qtd_tarefas()
    setor = _int(request.query_params.get('setor'))
    situacao = request.query_params.get('situacao', '')
    busca = _texto(request.query_params.get('busca'))
    if setor:
        lista = lista.filter(sector_id=setor)
    if situacao == 'ativos':
        lista = lista.filter(is_active=True)
    elif situacao == 'inativos':
        lista = lista.filter(is_active=False)
    if busca:
        lista = lista.filter(name__icontains=busca)
    itens, pagina = _pagina(request, lista.order_by('-created_at'))
    saida = {**pagina, 'resultados': [{**_modelo_curto(t), 'criado_por': t.created_by.get_full_name() if t.created_by_id else None,
                                       'criado_em': dados.iso(t.created_at)} for t in itens]}
    if pagina['pagina'] == 1:
        saida['setores'] = [{'id': s.pk, 'nome': s.name} for s in Sector.objects.all().order_by('name')]
        saida['totais'] = {'total': m.ChecklistTemplate.objects.count(),
                           'ativos': m.ChecklistTemplate.objects.filter(is_active=True).count(),
                           'inativos': m.ChecklistTemplate.objects.filter(is_active=False).count()}
    return Response(saida)


@_api()
def modelo(request, pk):
    """Um modelo com as tarefas. Quem vê: admin de checklist (editar) ou quem tem o setor do modelo
    (``api_get_template_details``, checklists/views.py:1095-1100: é o que o atribuir mostra)."""
    from users.models import Sector
    m = _m()
    t = get_object_or_404(m.ChecklistTemplate.objects.select_related('sector'), pk=pk)
    admin = _admin_modelos(request.user)
    if not admin and t.sector_id not in _setores_visiveis(request.user):
        raise Http404
    tarefas = list(t.tasks.all().prefetch_related('instruction_media').order_by('order', 'id'))
    return Response({
        **_modelo_curto(t, len(tarefas)),
        'tarefas': [{
            'id': x.pk, 'titulo': x.title, 'descricao': x.description or '', 'tipo': x.task_type,
            'tipo_nome': x.get_task_type_display(), 'pontos': x.points, 'obrigatoria': x.is_required,
            'materiais': [{'tipo': md.media_type, 'titulo': md.title or md.get_media_type_display()}
                          for md in x.instruction_media.all()],
        } for x in tarefas],
        'uso': {
            'atribuicoes_ativas': m.ChecklistAssignment.objects.filter(template=t, is_active=True).count(),
            'respostas_gravadas': m.ChecklistTaskExecution.objects.filter(task__template=t).count(),
        },
        'pode_editar': admin,
        'setores': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.all().order_by('name')] if admin else [],
        'tipos': [{'valor': v, 'rotulo': r} for v, r in m.ChecklistTask.TASK_TYPE_CHOICES],
    })


def _corpo_do_modelo(request):
    """JSON (ou ``dados`` em multipart, com os arquivos de instrução) → campos de create/edit_template
    (templates checklists/create_template.html: task_title[], task_description[], task_type[],
    task_points[], task_required[] = índice da tarefa; arquivos task_images_<i>[], task_videos_<i>[],
    task_documents_<i>[])."""
    d = request.data
    if 'dados' in d and isinstance(d.get('dados'), str):
        try:
            d = json.loads(d.get('dados'))
        except ValueError:
            d = {}
    tarefas = [x for x in (d.get('tarefas') or []) if isinstance(x, dict)]
    post = {
        'name': _texto(d.get('nome'), 200),
        'description': _texto(d.get('descricao')),
        'sector': str(_int(d.get('setor')) or ''),
        'task_title[]': [_texto(x.get('titulo'), 200) for x in tarefas],
        'task_description[]': [_texto(x.get('descricao')) for x in tarefas],
        'task_type[]': [x.get('tipo') if x.get('tipo') in ('normal', 'yes_no', 'dropdown') else 'normal' for x in tarefas],
        'task_points[]': [str(max(_int(x.get('pontos')) or 0, 0)) for x in tarefas],
        'task_required[]': [str(i) for i, x in enumerate(tarefas) if x.get('obrigatoria')],
    }
    if d.get('ativo', True) not in (False, 'false', '0', 0):
        post['is_active'] = 'on'
    arquivos = MultiValueDict()
    for chave in request.FILES:
        if chave.startswith(('task_images_', 'task_videos_', 'task_documents_')):
            arquivos.setlist(chave, request.FILES.getlist(chave))
    return d, post, arquivos


def _salvar_modelo(request, view, *args):
    _exigir(_admin_modelos(request.user))
    d, post, arquivos = _corpo_do_modelo(request)
    if not post['name'] or not post['sector']:
        return Response({'erro': 'Nome e setor são obrigatórios.'}, status=400)
    if not any(post['task_title[]']):
        return Response({'erro': 'Inclua pelo menos uma tarefa.'}, status=400)
    with transaction.atomic():
        try:
            _, textos = _chamar(request, view, *args, post=post, files=arquivos)
        except Http404:
            transaction.set_rollback(True)
            return Response({'erro': 'Setor não encontrado.'}, status=400)
        if any(n >= niveis.ERROR for n, _ in textos):
            transaction.set_rollback(True)
    return _resposta_dos_recados(textos, 'Modelo salvo.')


@_api(('POST',))
def modelo_criar(request):
    """Cria pela ``create_template`` (checklists/views.py:1360). Também é o "Duplicar" do app."""
    return _salvar_modelo(request, _v().create_template)


@_api(('POST',))
def modelo_editar(request, pk):
    """Salva pela ``edit_template`` (checklists/views.py:1461).

    A web apaga as tarefas e recria (:1494): as respostas já gravadas nessas tarefas e os
    materiais de instrução vão junto (cascata). O app avisa e só segue com ``confirmar``."""
    m = _m()
    t = get_object_or_404(m.ChecklistTemplate, pk=pk)
    _exigir(_admin_modelos(request.user))
    perde = {
        'respostas_gravadas': m.ChecklistTaskExecution.objects.filter(task__template=t).count(),
        'materiais': m.ChecklistTaskInstructionMedia.objects.filter(task__template=t).count(),
    }
    d = request.data
    confirmar = d.get('confirmar')
    if isinstance(d.get('dados'), str):
        try:
            confirmar = json.loads(d.get('dados')).get('confirmar', confirmar)
        except (ValueError, AttributeError):
            pass
    if (perde['respostas_gravadas'] or perde['materiais']) and confirmar not in (True, 'true', '1', 1):
        return Response({'erro': 'Salvar recria as tarefas do modelo, como no portal.', 'confirmar': True, 'perde': perde},
                        status=409)
    return _salvar_modelo(request, _v().edit_template, t.pk)


@_api(('POST',))
def modelo_excluir(request, pk):
    """Exclui pela ``delete_template`` (checklists/views.py:1568; recusa com atribuição ativa)."""
    get_object_or_404(_m().ChecklistTemplate, pk=pk)
    _exigir(_admin_modelos(request.user))
    _, textos = _chamar(request, _v().delete_template, pk)
    return _resposta_dos_recados(textos, 'Modelo excluído.')


# ── Aprovações ───────────────────────────────────────────────────────────────

def _no_meu_setor(user, qs, campo='assignment__template__sector_id'):
    # O "exceto superuser" de checklists/views.py:1622-1629 (e :2049, :2209, :2487…).
    if user.is_superuser:
        return qs
    setores = _setores_visiveis(user)
    return qs.filter(**{f'{campo}__in': setores}) if setores else qs.none()


def _setores_e_modelos(user, setor=None):
    """Opções dos filtros (checklists/views.py:1660-1679)."""
    from users.models import Sector
    m = _m()
    if user.is_superuser:
        setores = Sector.objects.all()
        modelos = m.ChecklistTemplate.objects.filter(is_active=True)
    else:
        ids = _setores_visiveis(user)
        setores = Sector.objects.filter(id__in=ids)
        modelos = m.ChecklistTemplate.objects.filter(sector_id__in=ids, is_active=True)
    if setor:
        modelos = m.ChecklistTemplate.objects.filter(sector_id=setor, is_active=True)
    return ([{'id': s.pk, 'nome': s.name} for s in setores.order_by('name')],
            [{'id': t.pk, 'nome': t.name} for t in modelos.order_by('name')])


@_api()
def aprovacoes(request):
    """Fila de admin_approvals (checklists/views.py:1592-1700): padrão "aguardando aprovação"."""
    from ..views import _pagina
    user = request.user
    _exigir(_gestao(user))
    m = _m()
    q = request.query_params
    status_f = q.get('status', 'awaiting_approval')
    setor = _int(q.get('setor'))
    lista = _no_meu_setor(user, m.ChecklistExecution.objects.para_listagem())
    if status_f:
        lista = lista.filter(status=status_f)
    if setor:
        lista = lista.filter(assignment__template__sector_id=setor)
    if _int(q.get('modelo')):
        lista = lista.filter(assignment__template_id=_int(q.get('modelo')))
    if _int(q.get('pessoa')):
        lista = lista.filter(assignment__assigned_to_id=_int(q.get('pessoa')))
    if _data(q.get('data')):
        lista = lista.filter(execution_date=_data(q.get('data')))
    itens, pagina = _pagina(request, lista.order_by('-submitted_at', 'execution_date', 'id'))
    hoje = timezone.localdate()
    saida = {**pagina, 'status': status_f,
             'resultados': [base._resumo(request, e, com_pessoa=True, hoje=hoje) for e in itens]}
    if pagina['pagina'] == 1:
        stats = _no_meu_setor(user, m.ChecklistExecution.objects.all())
        saida['totais'] = {
            'aguardando': stats.filter(status='awaiting_approval').count(),
            'aprovados_hoje': stats.filter(status='completed', completed_at__date=hoje).count(),
        }
        saida['setores'], saida['modelos'] = _setores_e_modelos(user, setor)
        saida['status_opcoes'] = [{'valor': v, 'rotulo': r} for v, r in m.ChecklistExecution.STATUS_CHOICES]
    return Response(saida)


def _depois_de_decidir(request, pk, textos, padrao):
    if any(n >= niveis.ERROR for n, _ in textos):
        return Response({'erro': '\n'.join(t for n, t in textos if n >= niveis.ERROR)}, status=400)
    resposta = _resposta_dos_recados(textos, padrao)
    e = _m().ChecklistExecution.objects.filter(pk=pk).first()
    if e is not None and base._pode_ver(request.user, e):
        resposta.data['execucao'] = base._detalhe(request, base._execucao_visivel(request, pk))
    return resposta


@_api(('POST',))
def execucao_aprovar(request, pk):
    """``approve_checklist`` (checklists/views.py:1704)."""
    get_object_or_404(_m().ChecklistExecution, pk=pk)
    _, textos = _chamar(request, _v().approve_checklist, pk)
    return _depois_de_decidir(request, pk, textos, 'Checklist aprovado.')


@_api(('POST',))
def execucao_reprovar(request, pk):
    """``reject_checklist`` (checklists/views.py:1739): volta para correção com o motivo na 1ª tarefa."""
    get_object_or_404(_m().ChecklistExecution, pk=pk)
    _, textos = _chamar(request, _v().reject_checklist, pk, post={'rejection_reason': _texto(request.data.get('motivo'))})
    return _depois_de_decidir(request, pk, textos, 'Checklist devolvido para correção.')


@_api(('POST',))
def aprovar_todos(request):
    """``approve_all_checklists`` (checklists/views.py:1790): todos os aguardando dos meus setores."""
    _, textos = _chamar(request, _v().approve_all_checklists)
    return _resposta_dos_recados(textos, 'Checklists aprovados.')


@_api(('POST',))
def reprovar_todos(request):
    """``reject_all_checklists`` (checklists/views.py:1832)."""
    motivo = _texto(request.data.get('motivo')) or 'Reprovação em lote'
    _, textos = _chamar(request, _v().reject_all_checklists, post={'rejection_reason': motivo})
    return _resposta_dos_recados(textos, 'Checklists devolvidos.')


def _decidir_tarefa(request, pk, view, padrao, post=None):
    te = get_object_or_404(_m().ChecklistTaskExecution, pk=pk)
    _, textos = _chamar(request, view, pk, post=post)
    return _depois_de_decidir(request, te.execution_id, textos, padrao)


@_api(('POST',))
def tarefa_aprovar(request, pk):
    """``approve_task`` (checklists/views.py:1887)."""
    return _decidir_tarefa(request, pk, _v().approve_task, 'Tarefa aprovada.')


@_api(('POST',))
def tarefa_reprovar(request, pk):
    """``reject_task`` (checklists/views.py:1929)."""
    return _decidir_tarefa(request, pk, _v().reject_task, 'Tarefa reprovada.',
                           post={'rejection_reason': _texto(request.data.get('motivo'))})


@_api(('POST',))
def tarefa_desfazer(request, pk):
    """``unapprove_task`` (checklists/views.py:1976): volta a tarefa para pendente."""
    return _decidir_tarefa(request, pk, _v().unapprove_task, 'Tarefa voltou para pendente.')


# ── Atribuições pendentes de aprovação ───────────────────────────────────────

def _pendentes_visiveis(user):
    """checklists/views.py:2872-2886: SUPERADMIN vê tudo; aprovador com setor só os setores dele."""
    m = _m()
    pend = (m.ChecklistPendingAssignment.objects.filter(status='pending')
            .select_related('template', 'template__sector', 'assigned_to', 'assigned_to__sector', 'assigned_by'))
    if not _superadmin(user):
        setores = list(m.ChecklistAssignmentApprover.objects.filter(user=user, is_active=True)
                       .values_list('sector_id', flat=True))
        if None not in setores:
            pend = pend.filter(template__sector_id__in=[s for s in setores if s])
    return pend


def _pendente(p):
    return {
        'id': p.pk,
        'modelo': {'id': p.template_id, 'nome': p.template.name,
                   'setor': p.template.sector.name if p.template.sector_id else None},
        'para': _pessoa_curta(p.assigned_to),
        'por': _pessoa_curta(p.assigned_by),
        'agenda': p.schedule_type, 'agenda_nome': p.get_schedule_type_display(),
        'periodo': p.period, 'periodo_nome': p.get_period_display(),
        'inicio': p.start_date.isoformat() if p.start_date else None,
        'fim': p.end_date.isoformat() if p.end_date else None,
        'datas': list(p.custom_dates or []),
        'status': p.status, 'status_nome': p.get_status_display(),
        'decidido_por': _pessoa_curta(p.approved_by) if p.approved_by_id else None,
        'decidido_em': dados.iso(p.approved_at),
        'motivo': p.rejection_reason or None,
        'criado_em': dados.iso(p.created_at),
    }


@_api()
def atribuicoes_pendentes(request):
    """admin_pending_assignments (checklists/views.py:2858-2903): pendentes e o histórico de 30 dias."""
    user = request.user
    _exigir(_ver_pendentes(user))
    m = _m()
    historico = (m.ChecklistPendingAssignment.objects
                 .filter(status__in=['approved', 'rejected'], approved_at__gte=timezone.now() - timedelta(days=30))
                 .select_related('template', 'template__sector', 'assigned_to', 'assigned_to__sector', 'assigned_by',
                                 'approved_by').order_by('-approved_at')[:50])
    return Response({
        'pendentes': [_pendente(p) for p in _pendentes_visiveis(user).order_by('-created_at')],
        'historico': [_pendente(p) for p in historico],
        'pode_decidir': _decidir_pendentes(user),
    })


@_api(('POST',))
def pendente_aprovar(request, pk):
    """``api_approve_pending_assignment`` (checklists/views.py:2909)."""
    get_object_or_404(_m().ChecklistPendingAssignment, pk=pk)
    resposta, _ = _chamar(request, _v().api_approve_pending_assignment, pk)
    return _resposta_da_api(resposta, 'Atribuição aprovada.')


@_api(('POST',))
def pendente_reprovar(request, pk):
    """``api_reject_pending_assignment`` (checklists/views.py:2968)."""
    get_object_or_404(_m().ChecklistPendingAssignment, pk=pk)
    resposta, _ = _chamar(request, _v().api_reject_pending_assignment, pk,
                          corpo={'reason': _texto(request.data.get('motivo'))})
    return _resposta_da_api(resposta, 'Atribuição rejeitada.')


@_api(('POST',))
def pendentes_aprovar_todas(request):
    """``api_approve_all_pending_assignments`` (checklists/views.py:3018)."""
    resposta, _ = _chamar(request, _v().api_approve_all_pending_assignments)
    return _resposta_da_api(resposta, 'Atribuições aprovadas.')


@_api(('POST',))
def pendentes_reprovar_todas(request):
    """``api_reject_all_pending_assignments`` (checklists/views.py:3089)."""
    resposta, _ = _chamar(request, _v().api_reject_all_pending_assignments,
                          corpo={'reason': _texto(request.data.get('motivo'))})
    return _resposta_da_api(resposta, 'Atribuições rejeitadas.')


# ── Aprovadores de atribuição (só SUPERADMIN) ────────────────────────────────

@_api()
def aprovadores(request):
    """admin_assignment_approvers (checklists/views.py:2744-2775)."""
    from users.models import Sector, User
    _exigir(_superadmin(request.user))
    lista = (_m().ChecklistAssignmentApprover.objects.filter(is_active=True)
             .select_related('user', 'user__sector', 'sector', 'added_by').order_by('user__first_name', 'user__last_name'))
    ja = [a.user_id for a in lista]
    disponiveis = (User.objects.filter(is_active=True).exclude(id__in=ja).select_related('sector')
                   .order_by('first_name', 'last_name'))
    return Response({
        'aprovadores': [{'id': a.pk, 'pessoa': _pessoa_curta(a.user), 'setor': a.sector.name if a.sector_id else None,
                         'setor_id': a.sector_id, 'adicionado_por': a.added_by.get_full_name() if a.added_by_id else None,
                         'adicionado_em': dados.iso(a.created_at)} for a in lista],
        'disponiveis': [_pessoa_curta(u) for u in disponiveis],
        'setores': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.all().order_by('name')],
    })


@_api(('POST',))
def aprovador_adicionar(request):
    """``api_add_assignment_approver`` (checklists/views.py:2781). Sem setor = aprova de todos."""
    corpo = {'user_id': _int(request.data.get('pessoa')), 'sector_id': _int(request.data.get('setor'))}
    try:
        resposta, _ = _chamar(request, _v().api_add_assignment_approver, corpo=corpo)
    except Http404:
        return Response({'erro': 'Pessoa ou setor não encontrado.'}, status=400)
    return _resposta_da_api(resposta, 'Aprovador adicionado.')


@_api(('POST',))
def aprovador_remover(request, pk):
    """``api_remove_assignment_approver`` (checklists/views.py:2834)."""
    get_object_or_404(_m().ChecklistAssignmentApprover, pk=pk)
    resposta, _ = _chamar(request, _v().api_remove_assignment_approver, pk)
    return _resposta_da_api(resposta, 'Aprovador removido.')


# ── Execuções do admin (controle, excluir) ───────────────────────────────────

def _filtros(fonte):
    """Nomes do app → os da tela web (template, sector, user, date_from, date_to, status, period)."""
    return {
        'template': _int(fonte.get('modelo')) or '',
        'sector': _int(fonte.get('setor')) or '',
        'user': _int(fonte.get('pessoa')) or '',
        'date_from': fonte.get('de') if _data(fonte.get('de')) else '',
        'date_to': fonte.get('ate') if _data(fonte.get('ate')) else '',
        'status': _texto(fonte.get('status')),
        'period': _texto(fonte.get('periodo')),
    }


def _execucoes_filtradas(user, f, dias_padrao=30):
    """O filtro de admin_executions (checklists/views.py:2467-2528) — o mesmo das exclusões
    duplicadas/filtradas (:3203-3255): sem datas = últimos 30 dias."""
    m = _m()
    hoje = timezone.localdate()
    de = _data(f['date_from']) or hoje - timedelta(days=dias_padrao)
    ate = _data(f['date_to']) or hoje
    qs = _no_meu_setor(user, m.ChecklistExecution.objects.filter(execution_date__gte=de, execution_date__lte=ate))
    if f['template']:
        qs = qs.filter(assignment__template_id=f['template'])
    if f['sector']:
        qs = qs.filter(assignment__template__sector_id=f['sector'])
    if f['user']:
        qs = qs.filter(assignment__assigned_to_id=f['user'])
    if f['status']:
        qs = qs.filter(status=f['status'])
    if f['period']:
        qs = qs.filter(period=f['period'])
    return qs, de, ate


@_api()
def admin_execucoes(request):
    """admin_execucoes (checklists/views.py:2452-2586): lista filtrada, números e opções dos filtros."""
    from users.models import User

    from ..views import _pagina
    user = request.user
    _exigir(_gestao(user))
    m = _m()
    f = _filtros(request.query_params)
    qs, de, ate = _execucoes_filtradas(user, f)
    itens, pagina = _pagina(request, qs.para_listagem().order_by('-execution_date', '-id'))
    hoje = timezone.localdate()
    saida = {**pagina, 'de': de.isoformat(), 'ate': ate.isoformat(),
             'resultados': [base._resumo(request, e, com_pessoa=True, hoje=hoje) for e in itens]}
    if pagina['pagina'] == 1:
        por = dict(qs.order_by().values_list('status').annotate(n=Count('id')))
        saida['totais'] = {'total': sum(por.values()), **{s: por.get(s, 0) for s, _ in m.ChecklistExecution.STATUS_CHOICES}}
        saida['setores'], saida['modelos'] = _setores_e_modelos(user)
        # Pessoas do filtro: checklists/views.py:2546-2553.
        pessoas = User.objects.filter(is_active=True)
        if not user.is_superuser:
            pessoas = pessoas.filter(sector_id__in=_setores_visiveis(user))
        saida['pessoas'] = [{'id': p.pk, 'nome': p.get_full_name() or p.username}
                            for p in pessoas.order_by('first_name', 'last_name').only('id', 'first_name', 'last_name', 'username')]
        saida['status_opcoes'] = [{'valor': v, 'rotulo': r} for v, r in m.ChecklistExecution.STATUS_CHOICES]
        saida['periodo_opcoes'] = [{'valor': 'morning', 'rotulo': 'Manhã'}, {'valor': 'afternoon', 'rotulo': 'Tarde'}]
    return Response(saida)


@_api(('POST',))
def admin_excluir(request):
    """``api_delete_executions`` (checklists/views.py:3146): exclui as escolhidas (só dos meus setores)."""
    ids = [i for i in (_int(x) for x in (request.data.get('ids') or [])) if i]
    if not ids:
        return Response({'erro': 'Nenhuma execução selecionada.'}, status=400)
    resposta, _ = _chamar(request, _v().api_delete_executions, corpo={'ids': ids})
    return _resposta_da_api(resposta, 'Execuções excluídas.')


@_api(('POST',))
def admin_excluir_duplicadas(request):
    """``api_delete_duplicate_executions`` (checklists/views.py:3194): mantém a mais nova de cada grupo."""
    resposta, _ = _chamar(request, _v().api_delete_duplicate_executions, get=_filtros(request.data))
    return _resposta_da_api(resposta, 'Duplicadas removidas.')


@_api(('POST',))
def admin_excluir_filtradas(request):
    """``api_delete_filtered_executions`` (checklists/views.py:3297).

    Trava do app: ``total`` tem de bater com o que o filtro pega agora (a pessoa confirmou aquele número)."""
    _exigir(_gestao(request.user), 'Você não tem permissão para excluir execuções filtradas.')
    f = _filtros(request.data)
    qs, _, _ = _execucoes_filtradas(request.user, f)
    agora = qs.count()
    if _int(request.data.get('total')) != agora:
        return Response({'erro': f'O filtro agora pega {agora} execução(ões). Confira e confirme de novo.',
                         'total': agora}, status=409)
    resposta, _ = _chamar(request, _v().api_delete_filtered_executions, get=f)
    return _resposta_da_api(resposta, 'Execuções excluídas.')


# ── Relatório e exportação ───────────────────────────────────────────────────

@_api()
def relatorio(request):
    """checklist_reports (checklists/views.py:2018-2158): quem fez e quem não fez, por pessoa."""
    user = request.user
    _exigir(_gestao(user))
    m = _m()
    q = request.query_params
    hoje = timezone.localdate()
    de = _data(q.get('de')) or hoje - timedelta(days=7)
    ate = _data(q.get('ate')) or hoje
    status_f = q.get('status', '')
    qs = _no_meu_setor(user, m.ChecklistExecution.objects.filter(execution_date__gte=de, execution_date__lte=ate)
                       .select_related('assignment__assigned_to', 'assignment__assigned_to__sector'))
    if _int(q.get('modelo')):
        qs = qs.filter(assignment__template_id=_int(q.get('modelo')))
    if _int(q.get('setor')):
        qs = qs.filter(assignment__template__sector_id=_int(q.get('setor')))
    if status_f == 'completed':
        qs = qs.filter(status='completed')
    elif status_f == 'pending':
        qs = qs.filter(status__in=['pending', 'in_progress', 'awaiting_approval'])
    elif status_f == 'overdue':
        qs = qs.filter(status='overdue')
    pessoas = {}
    for e in qs:
        p = e.assignment.assigned_to
        linha = pessoas.setdefault(p.pk, {'pessoa': dados.pessoa(request, p), 'total': 0, 'feitos': 0, 'pendentes': 0,
                                          'atrasados': 0, 'aguardando': 0})
        linha['total'] += 1
        # O agrupamento de checklists/views.py:2087-2096.
        if e.status == 'completed':
            linha['feitos'] += 1
        elif e.status == 'awaiting_approval':
            linha['aguardando'] += 1
        elif e.status == 'overdue':
            linha['atrasados'] += 1
        else:
            linha['pendentes'] += 1
    linhas = sorted(pessoas.values(), key=lambda x: x['pessoa']['nome'])
    for linha in linhas:
        linha['taxa'] = round(linha['feitos'] / linha['total'] * 100) if linha['total'] else 0
    total = sum(x['total'] for x in linhas)
    feitos = sum(x['feitos'] for x in linhas)
    setores, modelos = _setores_e_modelos(user)
    return Response({
        'de': de.isoformat(), 'ate': ate.isoformat(), 'status': status_f,
        # Totais de checklists/views.py:2106-2118 (pendente inclui o aguardando aprovação).
        'totais': {'total': total, 'feitos': feitos,
                   'pendentes': sum(x['pendentes'] + x['aguardando'] for x in linhas),
                   'atrasados': sum(x['atrasados'] for x in linhas),
                   'taxa': round(feitos / total * 100) if total else 0},
        'pessoas': linhas,
        'setores': setores, 'modelos': modelos,
    })


@_api()
def exportar(request):
    """O CSV da própria ``export_checklists`` (checklists/views.py:2162), com os filtros do relatório."""
    _exigir(_gestao(request.user), 'Você não tem permissão para exportar dados.')
    q = request.query_params
    filtros = {'template': _int(q.get('modelo')) or '', 'sector': _int(q.get('setor')) or '',
               'date_from': q.get('de') if _data(q.get('de')) else '',
               'date_to': q.get('ate') if _data(q.get('ate')) else '', 'status': _texto(q.get('status'))}
    resposta, _ = _chamar(request, _v().export_checklists, metodo='GET', get=filtros)
    return resposta


urlpatterns = [
    path('gestao/', gestao, name='checklists_gestao'),
    path('dia/', dia, name='checklists_dia'),
    path('atribuicoes/<int:pk>/desatribuir/', desatribuir, name='checklists_desatribuir'),
    path('atribuir/', atribuir, name='checklists_atribuir'),
    path('atribuir/opcoes/', atribuir_opcoes, name='checklists_atribuir_opcoes'),
    path('atribuir/pessoas/', atribuir_pessoas, name='checklists_atribuir_pessoas'),
    path('atribuir/grupos/<int:pk>/', atribuir_grupo, name='checklists_atribuir_grupo'),
    path('modelos/', modelos, name='checklists_modelos'),
    path('modelos/novo/', modelo_criar, name='checklists_modelo_criar'),
    path('modelos/<int:pk>/', modelo, name='checklists_modelo'),
    path('modelos/<int:pk>/editar/', modelo_editar, name='checklists_modelo_editar'),
    path('modelos/<int:pk>/excluir/', modelo_excluir, name='checklists_modelo_excluir'),
    path('aprovacoes/', aprovacoes, name='checklists_aprovacoes'),
    path('aprovacoes/aprovar-todos/', aprovar_todos, name='checklists_aprovar_todos'),
    path('aprovacoes/reprovar-todos/', reprovar_todos, name='checklists_reprovar_todos'),
    path('execucoes/<int:pk>/aprovar/', execucao_aprovar, name='checklists_execucao_aprovar'),
    path('execucoes/<int:pk>/reprovar/', execucao_reprovar, name='checklists_execucao_reprovar'),
    path('tarefas/<int:pk>/aprovar/', tarefa_aprovar, name='checklists_tarefa_aprovar'),
    path('tarefas/<int:pk>/reprovar/', tarefa_reprovar, name='checklists_tarefa_reprovar'),
    path('tarefas/<int:pk>/desfazer/', tarefa_desfazer, name='checklists_tarefa_desfazer'),
    path('atribuicoes-pendentes/', atribuicoes_pendentes, name='checklists_pendentes'),
    path('atribuicoes-pendentes/aprovar-todas/', pendentes_aprovar_todas, name='checklists_pendentes_aprovar_todas'),
    path('atribuicoes-pendentes/reprovar-todas/', pendentes_reprovar_todas, name='checklists_pendentes_reprovar_todas'),
    path('atribuicoes-pendentes/<int:pk>/aprovar/', pendente_aprovar, name='checklists_pendente_aprovar'),
    path('atribuicoes-pendentes/<int:pk>/reprovar/', pendente_reprovar, name='checklists_pendente_reprovar'),
    path('aprovadores/', aprovadores, name='checklists_aprovadores'),
    path('aprovadores/adicionar/', aprovador_adicionar, name='checklists_aprovador_adicionar'),
    path('aprovadores/<int:pk>/remover/', aprovador_remover, name='checklists_aprovador_remover'),
    path('admin/execucoes/', admin_execucoes, name='checklists_admin_execucoes'),
    path('admin/execucoes/excluir/', admin_excluir, name='checklists_admin_excluir'),
    path('admin/execucoes/excluir-duplicadas/', admin_excluir_duplicadas, name='checklists_admin_excluir_duplicadas'),
    path('admin/execucoes/excluir-filtradas/', admin_excluir_filtradas, name='checklists_admin_excluir_filtradas'),
    path('relatorio/', relatorio, name='checklists_relatorio'),
    path('exportar/', exportar, name='checklists_exportar'),
]
