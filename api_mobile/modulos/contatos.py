"""Contatos do ADM no app — o /contatos/ do portal (app ``contatos_adm``, 16/12/2026).

Regras (de onde veio cada uma):

- entrar: a view ``contatos_adm.views.inicio`` só pede login e o item do menu aparece para todos;
- o que aparece: ``contatos_adm.views.montar`` (a mesma conta da tela web): Supervisão separada (só a marca
  ``supervisor`` sobe), setores com quem responde por eles e quem saiu da empresa só para quem edita;
- ligar/WhatsApp/e-mail: só o telefone e o e-mail digitados NO CONTATO. O cadastro do usuário nunca vai
  (a busca ``pessoas`` da web manda o telefone ao SUPERADMIN; aqui ele é tirado);
- gravar: as próprias views da web (``salvar``, ``excluir``, ``ordem``, ``setor_*``, ``gestor_*``) rodam com
  a pessoa do token — ``pode_editar`` (SUPERADMIN + ``GestorContatos``) e ``e_superadmin`` (gestores) ficam
  nelas, com as mesmas mensagens. Toda gravação devolve a lista nova.
"""
import json

from django.urls import path
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from contatos_adm import views as cv
from contatos_adm.models import GestorContatos, SetorContato
from contatos_adm.permissoes import e_superadmin

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from . import permissao
from .impulso_portal import chamar_view, lista as lista_do_corpo, marcado, texto


def pode_entrar(user):
    # contatos_adm/views.py inicio (@login_required) e o item do menu em templates/base.html (sem condição).
    return bool(user and user.is_authenticated and user.is_active)


MODULO = {'rotulo': 'Contatos do ADM', 'descricao': 'Quem resolve o quê no administrativo', 'icone': 'call-outline',
          'cor': '#2563EB', 'pode_entrar': pode_entrar}

# Font Awesome da web → Ionicons do app (SetorContato.ICONES).
ICONES = {
    'fa-cart-shopping': 'cart-outline', 'fa-id-card': 'id-card-outline', 'fa-user-plus': 'person-add-outline',
    'fa-coins': 'cash-outline', 'fa-shield-alt': 'shield-checkmark-outline', 'fa-award': 'ribbon-outline',
    'fa-chart-line': 'trending-up-outline', 'fa-bullhorn': 'megaphone-outline', 'fa-headset': 'headset-outline',
    'fa-scale-balanced': 'scale-outline', 'fa-screwdriver-wrench': 'construct-outline',
    'fa-graduation-cap': 'school-outline', 'fa-truck': 'bus-outline', 'fa-store': 'storefront-outline',
    'fa-laptop': 'laptop-outline', 'fa-users': 'people-outline',
}


def api(*metodos):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, FormParser, MultiPartParser])(funcao)
        funcao = permission_classes([permissao('contatos')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _hex(rgb):
    return '#' + ''.join(f'{int(p):02X}' for p in rgb.split())


def _cor(chave):
    return _hex(SetorContato.RGB.get(chave, SetorContato.RGB['blue']))


def _icone(fa):
    return ICONES.get(fa, 'people-outline')


def _foto(request, user):
    return dados.url_absoluta(request, user.profile_picture) if user is not None else None


def _contato(request, c, editor):
    saida = {
        'id': c.id, 'nome': c.nome, 'iniciais': c.iniciais, 'cargo': c.cargo, 'setor': c.setor_id,
        'setor_nome': c.setor.nome, 'cor': _hex(c.setor.rgb), 'regiao': c.regiao, 'itens': c.itens,
        'supervisor': c.supervisor, 'responde': [{'id': s.id, 'nome': s.nome, 'cor': _hex(s.rgb)} for s in c.responde],
        'foto': _foto(request, c.user if c.user_id else None),
        # Só o que foi digitado no contato (models.py: "o telefone do cadastro é pessoal").
        'telefone': c.telefone_formatado or None, 'whatsapp': c.whatsapp or None,
        'ligar': c.telefone or None, 'email': c.email or None,
        'busca': c.busca,
    }
    if editor:
        saida.update(saiu=c.saiu, user=c.user_id, ligado=c.user.get_full_name() if c.user_id else None,
                     responsabilidades=c.responsabilidades)
    return saida


def _payload(request):
    contexto = cv.montar(request.user)
    editor = contexto['editor']
    setores = []
    for s in contexto['setores']:
        setores.append({
            'id': s.id, 'nome': s.nome, 'cor': _hex(s.rgb), 'cor_chave': s.cor, 'icone': _icone(s.icone),
            'icone_web': s.icone,
            'chefia': [{'id': c.id, 'nome': c.nome, 'foto': _foto(request, c.user if c.user_id else None)}
                       for c in s.chefia],
            'contatos': [_contato(request, c, editor) for c in s.pessoas],
        })
    saida = {
        'editor': editor, 'superadmin': contexto['superadmin'], 'total': contexto['total'],
        'supervisao': [_contato(request, c, editor) for c in contexto['supervisao']],
        'setores': setores,
    }
    if editor:
        saida['cores'] = [{'chave': k, 'nome': n, 'cor': _cor(k)} for k, n in SetorContato.CORES]
        saida['icones'] = [{'chave': fa, 'icone': _icone(fa)} for fa in SetorContato.ICONES]
    return saida


def _rodar(request, view, *args, post=None):
    """Roda a view web; (Response de erro ou None, JSON dela)."""
    resposta, _avisos = chamar_view(request, view, *args, post=post or {})
    try:
        conteudo = json.loads(resposta.content or b'{}')
    except ValueError:
        conteudo = {}
    if resposta.status_code == 200 and conteudo.get('ok', True):
        return None, conteudo
    codigo = resposta.status_code if resposta.status_code in (400, 403, 404) else status.HTTP_400_BAD_REQUEST
    mensagem = conteudo.get('erro') or ('Não encontrado. Atualize a tela.' if codigo == 404
                                        else 'Não foi possível concluir agora.')
    return Response({'erro': mensagem}, status=codigo), conteudo


def _depois(request, view, *args, post=None, **extra):
    falha, conteudo = _rodar(request, view, *args, post=post)
    if falha is not None:
        return falha
    resposta = _payload(request)
    if 'id' in conteudo:
        resposta['id'] = conteudo['id']
    return Response({'ok': True, **extra, **resposta})


# ── Leitura ──────────────────────────────────────────────────────────────────
@api('GET')
def inicio(request):
    return Response(_payload(request))


# ── Contatos ─────────────────────────────────────────────────────────────────
@api('POST')
def salvar(request):
    """POST {pk?, nome, cargo, setor, regiao, responsabilidades, telefone, email, user?, supervisor, lidera: [...]}"""
    post = {campo: texto(request, campo) for campo in
            ('pk', 'nome', 'cargo', 'setor', 'regiao', 'responsabilidades', 'telefone', 'email', 'user')}
    post = {k: v for k, v in post.items() if v not in ('', 'None', 'null') or k not in ('pk', 'user')}
    if marcado(request, 'supervisor'):
        post['supervisor'] = 'on'
    post['lidera'] = lista_do_corpo(request, 'lidera')
    return _depois(request, cv.salvar, post=post, mensagem='Contato salvo.')


@api('POST')
def excluir(request, pk):
    return _depois(request, cv.excluir, pk, mensagem='Contato excluído.')


@api('POST')
def ordem(request):
    """POST {ids: [...], setor?} — setor vazio = Supervisão (só a ordem muda); com setor, os contatos passam a ele."""
    post = {'ids': ','.join(lista_do_corpo(request, 'ids'))}
    if texto(request, 'setor') not in ('', 'None', 'null'):
        post['setor'] = texto(request, 'setor')
    return _depois(request, cv.ordem, post=post, mensagem='Ordem salva.')


# ── Setores ──────────────────────────────────────────────────────────────────
@api('POST')
def setor_salvar(request):
    """POST {pk?, nome, cor, icone} — ``icone`` é a chave da web (fa-…), como vem em ``icones``."""
    post = {campo: texto(request, campo) for campo in ('pk', 'nome', 'cor', 'icone')}
    if post['pk'] in ('', 'None', 'null'):
        post.pop('pk')
    return _depois(request, cv.setor_salvar, post=post, mensagem='Setor salvo.')


@api('POST')
def setor_excluir(request, pk):
    return _depois(request, cv.setor_excluir, pk, mensagem='Setor excluído.')


@api('POST')
def setor_ordem(request):
    return _depois(request, cv.setor_ordem, post={'ids': ','.join(lista_do_corpo(request, 'ids'))},
                   mensagem='Ordem dos setores salva.')


# ── Cadastro do portal e gestores ────────────────────────────────────────────
@api('GET')
def pessoas(request):
    """GET ?q= — a busca da web para ligar o contato ao cadastro (ou escolher gestor). Sem telefone, nunca."""
    resposta, _avisos = chamar_view(request, cv.pessoas, metodo='GET', get={'q': request.query_params.get('q', '')})
    if resposta.status_code != 200:
        return Response({'erro': 'Você não tem permissão para editar os contatos.'}, status=status.HTTP_403_FORBIDDEN)
    achados = json.loads(resposta.content or b'{}').get('pessoas', [])
    return Response({'resultados': [{
        'id': p['id'], 'nome': p['nome'], 'cargo': p.get('cargo') or '', 'setor': p.get('setor') or '',
        'foto': (dados.absoluta(request, p['foto']) if str(p.get('foto') or '').startswith('/') else p.get('foto') or None),
    } for p in achados]})


def _gestores(request):
    return [{
        'id': g.id, 'user': g.user_id, 'nome': g.user.get_full_name() or g.user.username,
        'setor': g.user.sector.name if g.user.sector_id else None, 'foto': _foto(request, g.user),
        'liberado_por': g.liberado_por.get_full_name() if g.liberado_por_id else None,
        'criado_em': dados.iso(g.criado_em),
    } for g in GestorContatos.objects.select_related('user', 'user__sector', 'liberado_por')]


def _negar_gestores(request):
    if e_superadmin(request.user):
        return None
    return Response({'erro': 'Você não tem permissão para editar os contatos.'}, status=status.HTTP_403_FORBIDDEN)


@api('GET', 'POST')
def gestores(request):
    """GET: a lista (só o SUPERADMIN). POST {user}: libera a pessoa (views.gestor_incluir)."""
    negado = _negar_gestores(request)
    if negado:
        return negado
    if request.method == 'POST':
        falha, _ = _rodar(request, cv.gestor_incluir, post={'user': texto(request, 'user')})
        if falha is not None:
            return falha
        return Response({'ok': True, 'mensagem': 'Gestor liberado.', 'gestores': _gestores(request)})
    return Response({'gestores': _gestores(request)})


@api('POST')
def gestor_remover(request, pk):
    negado = _negar_gestores(request)
    if negado:
        return negado
    falha, _ = _rodar(request, cv.gestor_remover, pk)
    if falha is not None:
        return falha
    return Response({'ok': True, 'mensagem': 'Gestor removido.', 'gestores': _gestores(request)})


urlpatterns = [
    path('', inicio, name='contatos_inicio'),
    path('salvar/', salvar, name='contatos_salvar'),
    path('<int:pk>/excluir/', excluir, name='contatos_excluir'),
    path('ordem/', ordem, name='contatos_ordem'),
    path('setores/salvar/', setor_salvar, name='contatos_setor_salvar'),
    path('setores/ordem/', setor_ordem, name='contatos_setor_ordem'),
    path('setores/<int:pk>/excluir/', setor_excluir, name='contatos_setor_excluir'),
    path('pessoas/', pessoas, name='contatos_pessoas'),
    path('gestores/', gestores, name='contatos_gestores'),
    path('gestores/<int:pk>/remover/', gestor_remover, name='contatos_gestor_remover'),
]
