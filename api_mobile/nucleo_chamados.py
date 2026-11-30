"""Chamados no app: tudo o que o detalhe e a lista da web fazem, conforme o papel.

Cada ação chama a PRÓPRIA view web do portal (``api_mobile.nucleo_portal.chamar_view``) — a
permissão, a validação, o log, os avisos e o histórico são os de lá:

- assumir ............ tickets.views.assume_ticket_view (Ticket.can_assume)
- mudar status ....... tickets.views.update_ticket_status_view (resolver com solução, fechar,
                       encerrar sem solução com motivo, reabrir, aprovar/reprovar a solução)
- prioridade ......... tickets.views.update_priority_view (só responsável/auxiliar)
- atribuir ........... tickets.views.add_comment_view com comment_type=ASSIGNMENT (vários de uma vez)
- etiquetas .......... tickets.views.ticket_tags_view (marca/desmarca e cria etiqueta nova)
- anexar ............. tickets.views.ticket_detail_view (POST upload_files, limite 50 MB / vídeo 100 MB)
- apagar anexo ....... tickets.views.delete_attachment_view (TicketAttachment.pode_apagar)
- excluir comentário . tickets.views.excluir_comentario_view (exclusão lógica, fica no histórico)
- editar/transferir .. tickets.views.ticket_edit_view (só SUPERADMIN: setor, categoria, responsável…)
- excluir chamado .... tickets.views.ticket_delete_view (só SUPERADMIN)

Antes de qualquer ação a pessoa precisa enxergar o chamado (tickets.permissions.pode_ver_chamado),
como na tela; a resposta traz o detalhe atualizado (api_mobile.views.detalhe_do_chamado).
"""
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from . import dados
from .autenticacao import TokenMobileAuthentication
from .nucleo_portal import chamar_view, erro_dos_avisos, sucesso_dos_avisos
from .permissoes import SemBloqueio

User = get_user_model()


def _api(metodos=('POST',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([SemBloqueio])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST):
    return Response({'erro': mensagem}, status=codigo)


def _chamado(request, pk):
    from .views import chamado_visivel_ou_404
    return chamado_visivel_ou_404(request.user, pk)


def _depois(request, pk, avisos):
    """Erro da view → 400 com a mensagem dela; senão o detalhe atualizado do chamado."""
    from .views import chamado_visivel_ou_404, detalhe_do_chamado

    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    try:
        ticket = chamado_visivel_ou_404(request.user, pk)
    except Http404:
        # Ex.: assumiu/atribuiu e deixou de ver (raro) — a ação valeu, o app volta para a lista.
        return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Pronto.', 'chamado': None})
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Pronto.',
                     'chamado': detalhe_do_chamado(request, ticket)})


def _visivel(funcao):
    def embrulho(request, pk, *args, **kwargs):
        try:
            _chamado(request, pk)
        except Http404:
            return _erro('Você não tem acesso a este chamado.', status.HTTP_404_NOT_FOUND)
        return funcao(request, pk, *args, **kwargs)
    embrulho.__name__ = funcao.__name__
    embrulho.__doc__ = funcao.__doc__
    return embrulho


# ── Opções da tela (filtros, etiquetas, motivos, pessoas) ─────────────────────

@_api(['GET'])
def opcoes(request):
    """Tudo o que os filtros e as ações precisam de uma vez (muda pouco: o app guarda 10 min)."""
    from tickets.models import Category, Ticket, TicketTag
    from tickets.permissions import setores_do_usuario
    from users.models import Sector

    user = request.user
    avancado = user.hierarchy in ['SUPERVISOR', 'ADMIN', 'SUPERADMIN']
    # Filtro por setor: SUPERVISOR para cima veem todos; os outros, só os seus (tickets_list_view).
    setores = Sector.objects.all() if (avancado or user.can_view_all_tickets()) else Sector.objects.filter(
        pk__in=setores_do_usuario(user))
    return Response({
        'setores': [{'id': s.pk, 'nome': s.name} for s in setores.order_by('name')],
        'categorias': [{'id': c.pk, 'nome': c.name, 'setor_id': c.sector_id}
                       for c in Category.objects.filter(is_active=True, sector__in=setores).order_by('name')],
        'etiquetas': [{'id': t.pk, 'nome': t.nome, 'cor': t.cor} for t in TicketTag.objects.filter(ativa=True)],
        'prioridades': [{'valor': v, 'rotulo': r} for v, r in Ticket.PRIORITY_CHOICES],
        'status': [{'valor': v, 'rotulo': r} for v, r in Ticket.STATUS_CHOICES
                   if v in ('ABERTO', 'EM_ANDAMENTO', 'RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO')],
        'motivos_encerramento': [{'valor': v, 'rotulo': r} for v, r in Ticket.MOTIVO_ENCERRAMENTO_CHOICES],
        'filtros_avancados': avancado,
        'superadmin': user.hierarchy == 'SUPERADMIN',
        # O que fica no portal (dentro do app): exportar planilha e histórico completo.
        'url_exportar': '/tickets/export/', 'url_historico': '/tickets/history/',
    })


@_api(['GET'])
def pessoas(request):
    """Pessoas para atribuir / mandar em cópia / "para uma pessoa": as ativas menos a própria
    (ticket_detail_view ``sector_users`` e ticket_create_fixed_view ``users``), com busca."""
    busca = (request.query_params.get('busca') or '').strip()
    qs = User.objects.filter(is_active=True).exclude(pk=request.user.pk).select_related('sector')
    for termo in busca.split():
        qs = qs.filter(Q(first_name__icontains=termo) | Q(last_name__icontains=termo)
                       | Q(email__icontains=termo) | Q(sector__name__icontains=termo))
    lista = qs.order_by('first_name', 'last_name')[:60]
    return Response([{**dados.pessoa(request, u), 'cargo': u.job_title or None} for u in lista])


# ── Ações ────────────────────────────────────────────────────────────────────

@_api()
@_visivel
def assumir(request, pk):
    from tickets.views import assume_ticket_view
    _, avisos = chamar_view(request, assume_ticket_view, pk, post={'comment': request.data.get('comentario') or ''})
    return _depois(request, pk, avisos)


@_api()
@_visivel
def mudar_status(request, pk):
    """status + observação; RESOLVIDO pede solução; ENCERRADO_SEM_SOLUCAO pede motivo (e detalhe no
    "Outro"); aprovar a solução = FECHADO; reprovar/reabrir = EM_ANDAMENTO com o motivo."""
    from tickets.views import update_ticket_status_view

    d = request.data
    novo = d.get('status') or ''
    if novo not in ('ABERTO', 'EM_ANDAMENTO', 'RESOLVIDO', 'FECHADO', 'ENCERRADO_SEM_SOLUCAO', 'REABERTO'):
        return _erro('Status inválido.')
    if novo == 'EM_ANDAMENTO' and d.get('reabrir') and not (d.get('observacao') or '').strip():
        return _erro('Conte o motivo.')      # o campo é obrigatório no modal da web (detail.html:897-936)
    _, avisos = chamar_view(request, update_ticket_status_view, pk, post={
        'status': novo, 'observation': d.get('observacao') or '', 'solution': d.get('solucao') or '',
        'motivo_encerramento': d.get('motivo') or '', 'detalhe_encerramento': d.get('detalhe') or '',
    })
    return _depois(request, pk, avisos)


@_api()
@_visivel
def prioridade(request, pk):
    from tickets.views import update_priority_view
    _, avisos = chamar_view(request, update_priority_view, pk, post={'priority': request.data.get('prioridade') or ''})
    return _depois(request, pk, avisos)


@_api()
@_visivel
def atribuir(request, pk):
    """Atribuir uma ou mais pessoas (auxiliares), com a mensagem obrigatória da web."""
    from tickets.views import add_comment_view

    from .views import acoes_do_chamado

    ticket = _chamado(request, pk)
    # A web só mostra "Atribuir Usuário" para can_assign (ticket_detail_view); a view aceita quem comenta.
    if not acoes_do_chamado(request.user, ticket)['atribuir']:
        return _erro('Você não pode atribuir pessoas neste chamado.', status.HTTP_403_FORBIDDEN)
    ids = [str(i) for i in (request.data.get('pessoas') or []) if str(i).isdigit()]
    texto = (request.data.get('comentario') or '').strip()
    if not ids:
        return _erro('Escolha quem vai ajudar.')
    if not texto:
        return _erro('Escreva a mensagem para quem vai ajudar.')
    _, avisos = chamar_view(request, add_comment_view, pk, post={
        'comment': texto, 'comment_type': 'ASSIGNMENT', 'assigned_to': ids})
    return _depois(request, pk, avisos)


@_api()
@_visivel
def etiquetas(request, pk):
    from tickets.views import ticket_tags_view
    ids = [str(i) for i in (request.data.get('etiquetas') or []) if str(i).isdigit()]
    _, avisos = chamar_view(request, ticket_tags_view, pk, post={
        'tags': ids, 'nova_tag': (request.data.get('nova') or '').strip()})
    return _depois(request, pk, avisos)


@_api()
@_visivel
def anexar(request, pk):
    from tickets.views import ticket_detail_view
    arquivos = request.FILES.getlist('anexos')
    if not arquivos:
        return _erro('Nenhum arquivo foi selecionado.')
    _, avisos = chamar_view(request, ticket_detail_view, pk, post={'upload_files': '1'},
                            arquivos={'new_attachments': arquivos})
    # A web ignora (com aviso) o arquivo grande demais e segue com os outros.
    resposta = _depois(request, pk, [a for a in avisos if a[1] and 'muito grande' not in a[1]])
    if resposta.status_code == 200:
        resposta.data['avisos'] = [t for _, t in avisos if 'muito grande' in t]
    return resposta


@_api()
@_visivel
def apagar_anexo(request, pk, anexo):
    from tickets.views import delete_attachment_view
    _, avisos = chamar_view(request, delete_attachment_view, pk, anexo)
    return _depois(request, pk, avisos)


@_api()
def excluir_comentario(request, comentario):
    from tickets.models import TicketComment
    from tickets.views import excluir_comentario_view

    c = get_object_or_404(TicketComment.objects.select_related('ticket'), pk=comentario)
    try:
        _chamado(request, c.ticket_id)
    except Http404:
        return _erro('Você não tem acesso a este chamado.', status.HTTP_404_NOT_FOUND)
    _, avisos = chamar_view(request, excluir_comentario_view, comentario,
                            post={'motivo': (request.data.get('motivo') or '').strip()})
    return _depois(request, c.ticket_id, avisos)


@_api()
@_visivel
def editar(request, pk):
    """Edição completa do SUPERADMIN (ticket_edit_view): é também o "transferir" — trocar setor,
    categoria e responsável. A view grava TODOS os campos do formulário, então o que o app não mandar
    vai com o valor atual (nada se apaga por omissão)."""
    from tickets.views import ticket_edit_view

    if request.user.hierarchy != 'SUPERADMIN':
        return _erro('Você não tem permissão para editar chamados.', status.HTTP_403_FORBIDDEN)
    t = _chamado(request, pk)
    d = request.data
    atual = {
        'title': t.title, 'description': t.description, 'sector': t.sector_id or '',
        'category': t.category_id or '', 'status': t.status, 'priority': t.priority,
        'assigned_to': t.assigned_to_id or '', 'store_location': t.store_location or '',
        'responsible_person': t.responsible_person or '', 'phone': t.phone or '', 'solution': t.solution or '',
    }
    mapa = {'titulo': 'title', 'descricao': 'description', 'setor': 'sector', 'categoria': 'category',
            'status': 'status', 'prioridade': 'priority', 'responsavel': 'assigned_to', 'local': 'store_location',
            'responsavel_local': 'responsible_person', 'telefone': 'phone', 'solucao': 'solution'}
    for chave, campo in mapa.items():
        if chave in d:
            atual[campo] = '' if d.get(chave) is None else d.get(chave)
    if not str(atual['title']).strip():
        return _erro('Dê um título ao chamado.')
    from tickets.models import Category, Ticket
    if atual['status'] not in dict(Ticket.STATUS_CHOICES) or atual['priority'] not in dict(Ticket.PRIORITY_CHOICES):
        return _erro('Status ou prioridade inválidos.')
    if atual['category'] and not Category.objects.filter(pk=atual['category'], sector_id=atual['sector']).exists():
        return _erro('A categoria precisa ser do setor escolhido.')
    try:
        _, avisos = chamar_view(request, ticket_edit_view, pk, post=atual)
    except Http404:
        return _erro('Setor, categoria ou responsável não encontrado.')
    return _depois(request, pk, avisos)


@_api()
@_visivel
def excluir(request, pk):
    from tickets.views import ticket_delete_view
    _, avisos = chamar_view(request, ticket_delete_view, pk)
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro, status.HTTP_403_FORBIDDEN)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Chamado excluído.'})


urlpatterns = [
    path('opcoes/', opcoes, name='n_chamados_opcoes'),
    path('pessoas/', pessoas, name='n_chamados_pessoas'),
    path('comentario/<int:comentario>/excluir/', excluir_comentario, name='n_chamados_excluir_comentario'),
    path('<int:pk>/assumir/', assumir, name='n_chamados_assumir'),
    path('<int:pk>/status/', mudar_status, name='n_chamados_status'),
    path('<int:pk>/prioridade/', prioridade, name='n_chamados_prioridade'),
    path('<int:pk>/atribuir/', atribuir, name='n_chamados_atribuir'),
    path('<int:pk>/etiquetas/', etiquetas, name='n_chamados_etiquetas'),
    path('<int:pk>/anexos/', anexar, name='n_chamados_anexar'),
    path('<int:pk>/anexos/<int:anexo>/apagar/', apagar_anexo, name='n_chamados_apagar_anexo'),
    path('<int:pk>/editar/', editar, name='n_chamados_editar'),
    path('<int:pk>/excluir/', excluir, name='n_chamados_excluir'),
]
