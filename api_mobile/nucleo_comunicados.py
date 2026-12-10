"""Comunicados no app: criar/enviar, editar, excluir e comentar — as views da web, chamadas daqui.

- criar ......... communications.views.create_communication_view (quem: ``can_create_communications``;
                  para todos, pessoas ou grupos de comunicação; fixado, popup, obrigatório, período,
                  cor do título; anexos imagem/vídeo/PDF conferidos por ``_erro_do_anexo``; aviso no
                  WhatsApp e no sino como na web)
- editar ........ communications.views.edit_communication_view (quem enviou ou SUPERADMIN). A view grava
                  todos os campos do formulário: o que o app não manda vai com o valor atual. O corpo é
                  HTML do editor da web; o app edita texto e só troca o corpo quando o texto mudou.
- excluir ....... communications.views.delete_communication_view (quem enviou ou SUPERADMIN)
- comentários ... communications.views.add_comment / delete_comment (quem recebe, quem enviou ou quem
                  gerencia usuários comenta; apaga o autor ou quem gerencia usuários)
"""
import html
import re

from django.contrib.auth import get_user_model
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from . import dados
from .autenticacao import TokenMobileAuthentication
from .nucleo_portal import chamar_view, erro_dos_avisos, json_da_view, sucesso_dos_avisos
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


def _sim(valor):
    return str(valor).lower() in ('1', 'true', 'on', 'sim')


def html_do_texto(texto):
    """Texto do celular → HTML simples (parágrafos e quebras), escapado: nada de tag vinda do app."""
    blocos = [b.strip() for b in re.split(r'\n\s*\n', (texto or '').strip()) if b.strip()]
    return ''.join(f'<p>{html.escape(b).replace(chr(10), "<br>")}</p>' for b in blocos)


def _lista(valor):
    """Ids vindos como lista (JSON), campo repetido ou "1,2,3" (multipart)."""
    valores = valor if isinstance(valor, (list, tuple)) else [valor]
    return [p.strip() for v in valores for p in str(v if v is not None else '').split(',') if p.strip().isdigit()]


def _pode_editar(user, c):
    return c.sender_id == user.id or user.hierarchy == 'SUPERADMIN'


@_api(['GET'])
def opcoes(request):
    """O que o formulário de "Novo comunicado" oferece (create_communication_view, GET)."""
    from communications.models import CommunicationGroup

    if not request.user.can_create_communications():
        return _erro('Você não tem permissão para criar comunicados.', status.HTTP_403_FORBIDDEN)
    grupos = CommunicationGroup.objects.filter(is_active=True).order_by('name')
    return Response({
        'grupos': [{'id': g.pk, 'nome': g.name, 'membros': g.members.count()} for g in grupos],
        'maximo_anexos': 20,          # communications.views.MAXIMO_DE_ANEXOS
        # communications.views.LIMITE_DO_ANEXO (Word/Excel desde 09/12/2026)
        'limites_mb': {'imagem': 20, 'video': 100, 'pdf': 30, 'documento': 20},
    })


@_api()
def criar(request):
    from communications.models import Communication
    from communications.views import create_communication_view

    user = request.user
    if not user.can_create_communications():
        return _erro('Você não tem permissão para criar comunicados.', status.HTTP_403_FORBIDDEN)
    d = request.data
    titulo = (d.get('titulo') or '').strip()
    texto = (d.get('texto') or '').strip()
    if not titulo:
        return _erro('Dê um título ao comunicado.')
    if not texto:
        return _erro('Escreva a mensagem.')
    para_todos = _sim(d.get('para_todos'))
    pessoas, grupos = _lista(d.getlist('pessoas') if hasattr(d, 'getlist') else d.get('pessoas')), \
        _lista(d.getlist('grupos') if hasattr(d, 'getlist') else d.get('grupos'))
    if not para_todos and not pessoas and not grupos:
        return _erro('Escolha para quem vai: todos, pessoas ou grupos.')
    post = {'title': titulo, 'message': html_do_texto(texto), 'title_color': d.get('cor_titulo') or '',
            'recipients': pessoas, 'communication_groups': grupos,
            'active_from': d.get('ativo_de') or '', 'active_until': d.get('ativo_ate') or ''}
    for chave, campo in (('para_todos', 'send_to_all'), ('fixado', 'is_pinned'), ('popup', 'is_popup'),
                         ('obrigatorio', 'obrigatorio')):
        if _sim(d.get(chave)):
            post[campo] = 'on'
    ultimo = Communication.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    anexos = request.FILES.getlist('anexos')
    _, avisos = chamar_view(request, create_communication_view, post=post,
                            arquivos={'photos': anexos} if anexos else None)
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    novo = Communication.objects.filter(sender=user, pk__gt=ultimo).order_by('-pk').first()
    if novo is None:
        return _erro('Não foi possível criar o comunicado agora.')
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Comunicado criado.', 'id': novo.pk},
                    status=status.HTTP_201_CREATED)


def _comunicado_editavel(request, pk):
    from communications.models import Communication
    c = get_object_or_404(Communication.objects.select_related('sender'), pk=pk)
    if not _pode_editar(request.user, c):
        raise Http404
    return c


@_api(['GET', 'POST'])
def editar(request, pk):
    from communications.views import edit_communication_view

    try:
        c = _comunicado_editavel(request, pk)
    except Http404:
        return _erro('Você não tem permissão para editar este comunicado.', status.HTTP_404_NOT_FOUND)
    if request.method == 'GET':
        return Response({
            'id': c.pk, 'titulo': c.title, 'cor_titulo': c.title_color or '', 'texto': dados.texto_do_html(c.message),
            'para_todos': c.send_to_all, 'fixado': c.is_pinned, 'popup': c.is_popup, 'obrigatorio': c.obrigatorio,
            'ativo_de': dados.iso(c.active_from), 'ativo_ate': dados.iso(c.active_until),
            'pessoas': [dados.pessoa(request, u) for u in c.recipients.select_related('sector').order_by('first_name')[:300]],
            'total_destinatarios': c.recipients.count(),
            'imagem': dados.url_absoluta(request, c.image),
            # Anexos atuais (a edição da web aceita tirar e pôr: imagem, vídeo, PDF, Word e Excel).
            'anexos': [a for a in (dados.anexo_do_comunicado(request, i) for i in c.images.all().order_by('order')) if a],
        })
    d = request.data
    texto = d.get('texto')
    mensagem = c.message
    if texto is not None and texto.strip() != dados.texto_do_html(c.message).strip():
        if not texto.strip():
            return _erro('Escreva a mensagem.')
        mensagem = html_do_texto(texto)
    titulo = (d.get('titulo') if 'titulo' in d else c.title) or ''
    if not titulo.strip():
        return _erro('Dê um título ao comunicado.')

    def manter(chave, atual):
        return _sim(d.get(chave)) if chave in d else bool(atual)

    def data(valor):
        if not valor:
            return ''
        from django.utils import timezone
        return timezone.localtime(valor).strftime('%Y-%m-%dT%H:%M') if hasattr(valor, 'tzinfo') else str(valor)

    post = {'title': titulo.strip(), 'title_color': d.get('cor_titulo') if 'cor_titulo' in d else (c.title_color or ''),
            'message': mensagem,
            'active_from': d.get('ativo_de') if 'ativo_de' in d else data(c.active_from),
            'active_until': d.get('ativo_ate') if 'ativo_ate' in d else data(c.active_until)}
    for chave, campo, atual in (('para_todos', 'send_to_all', c.send_to_all), ('fixado', 'is_pinned', c.is_pinned),
                                ('popup', 'is_popup', c.is_popup), ('obrigatorio', 'obrigatorio', c.obrigatorio)):
        if manter(chave, atual):
            post[campo] = 'on'
    if 'pessoas' in d:
        post['recipients'] = _lista(d.getlist('pessoas') if hasattr(d, 'getlist') else d.get('pessoas'))
    if _sim(d.get('remover_imagem')):
        post['remove_photo'] = '1'
    remover = _lista(d.getlist('remover_anexo') if hasattr(d, 'getlist') else d.get('remover_anexo'))
    if remover:
        post['remover_anexo'] = [str(i) for i in remover]
    foto = request.FILES.get('imagem')
    arquivos = {}
    if foto:
        arquivos['photo'] = foto
    novos = request.FILES.getlist('anexos')
    if novos:
        arquivos['photos'] = novos
    _, avisos = chamar_view(request, edit_communication_view, pk, post=post, arquivos=arquivos or None)
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Comunicado editado.', 'id': c.pk})


@_api()
def excluir(request, pk):
    from communications.views import delete_communication_view

    try:
        _comunicado_editavel(request, pk)
    except Http404:
        return _erro('Você não tem permissão para excluir este comunicado.', status.HTTP_404_NOT_FOUND)
    _, avisos = chamar_view(request, delete_communication_view, pk)
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Comunicado excluído.'})


def _comentario(request, cm):
    return {'id': cm.pk, 'autor': dados.pessoa(request, cm.user), 'texto': cm.content,
            'criado_em': dados.iso(cm.created_at),
            'pode_apagar': bool(cm.user_id == request.user.id or request.user.can_manage_users())}


@_api(['GET', 'POST'])
def comentarios(request, pk):
    """Comentários do comunicado (o detalhe da web lista todos, do mais antigo ao mais novo)."""
    from communications.views import add_comment

    from .views import _comunicado_aberto_para

    try:
        c, _ = _comunicado_aberto_para(request.user, pk)
    except Http404:
        return _erro('Comunicado não encontrado.', status.HTTP_404_NOT_FOUND)
    if request.method == 'POST':
        texto = (request.data.get('texto') or '').strip()
        resposta, _ = chamar_view(request, add_comment, pk, post={'content': texto})
        j = json_da_view(resposta)
        if not j.get('success'):
            return _erro(j.get('error') or 'Não foi possível comentar agora.')
    lista = c.comments.select_related('user', 'user__sector').order_by('created_at')
    return Response({'resultados': [_comentario(request, cm) for cm in lista]},
                    status=status.HTTP_201_CREATED if request.method == 'POST' else status.HTTP_200_OK)


@_api()
def apagar_comentario(request, comentario):
    from communications.models import CommunicationComment
    from communications.views import delete_comment

    from .views import _comunicado_aberto_para

    cm = get_object_or_404(CommunicationComment, pk=comentario)
    try:
        _comunicado_aberto_para(request.user, cm.communication_id)
    except Http404:
        return _erro('Comunicado não encontrado.', status.HTTP_404_NOT_FOUND)
    resposta, _ = chamar_view(request, delete_comment, comentario)
    j = json_da_view(resposta)
    if not j.get('success'):
        return _erro(j.get('error') or 'Sem permissão.', status.HTTP_403_FORBIDDEN)
    return Response({'ok': True})


urlpatterns = [
    path('opcoes/', opcoes, name='n_comunicados_opcoes'),
    path('criar/', criar, name='n_comunicados_criar'),
    path('comentario/<int:comentario>/apagar/', apagar_comentario, name='n_comunicados_apagar_comentario'),
    path('<int:pk>/editar/', editar, name='n_comunicados_editar'),
    path('<int:pk>/excluir/', excluir, name='n_comunicados_excluir'),
    path('<int:pk>/comentarios/', comentarios, name='n_comunicados_comentarios'),
]
