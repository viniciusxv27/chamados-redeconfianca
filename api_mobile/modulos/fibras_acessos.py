"""Fibras no app — Acessos (/fibras/acessos/ da web), só o SUPERADMIN (01/12/2026).

- ``acessos/``: as funções (``permissoes.FUNCOES``, com o que cada uma exige junto), quem tem liberação,
  a contagem e o histórico (os 40 últimos, como a web).
- ``acessos/pessoas/?busca=``: procurar qualquer pessoa ativa para liberar (a web lista todo mundo).
- ``acessos/salvar/``: a própria view ``fibras.views_acessos.acessos`` (POST) — ``completar`` as funções,
  histórico, "Tirar acesso", SUPERADMIN já tem tudo — com as mensagens dela.
"""
from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework import status
from rest_framework.response import Response

from django.urls import path

from fibras.permissoes import FUNCOES, completar, is_superadmin

from .. import dados
from .fibras import _nome, api, erro
from .impulso_portal import chamar_view, primeiro, primeiro_erro, sucesso

User = get_user_model()
SO_SUPERADMIN = 'Só o SUPERADMIN define quem entra em Fibras.'  # views_acessos.py:27


def _so_superadmin(request):
    return None if is_superadmin(request.user) else erro(SO_SUPERADMIN, status.HTTP_403_FORBIDDEN)


def _pessoa(u, acesso):
    return {
        'id': u.pk, 'nome': _nome(u) or u.email, 'email': u.email, 'setor': u.sector.name if u.sector_id else None,
        'ativo_no_portal': u.is_active, 'superadmin': is_superadmin(u),
        'acesso': ({'chaves': completar(acesso.permissoes or []), 'ativo': acesso.ativo,
                    'observacao': acesso.observacao or '', 'concedido_por': _nome(acesso.concedido_por),
                    'atualizado_em': dados.iso(acesso.atualizado_em)} if acesso else None),
    }


@api('GET')
def acessos(request):
    from fibras.models import AcessoFibras, HistoricoAcessoFibras

    negado = _so_superadmin(request)
    if negado:
        return negado
    lista = list(AcessoFibras.objects.select_related('user__sector', 'concedido_por')
                 .order_by('user__first_name', 'user__last_name'))
    supers = User.objects.filter(is_active=True).filter(Q(is_superuser=True) | Q(hierarchy='SUPERADMIN')).count()
    return Response({
        'funcoes': [{'chave': c, 'rotulo': r, 'descricao': d, 'exige': e} for c, r, d, e in FUNCOES],
        'pessoas': [_pessoa(a.user, a) for a in lista],
        'contagem': {'com': len(lista), 'superadmin': supers},
        'historico': [{'id': h.pk, 'pessoa': h.pessoa_nome, 'antes': h.antes, 'depois': h.depois, 'por': h.por_nome,
                       'em': dados.iso(h.quando)} for h in HistoricoAcessoFibras.objects.all()[:40]],
    })


@api('GET')
def pessoas(request):
    """GET ?busca= — pessoas ativas pelo nome, e-mail ou setor (até 30), com a liberação de cada uma."""
    from fibras.models import AcessoFibras

    negado = _so_superadmin(request)
    if negado:
        return negado
    busca = str(request.query_params.get('busca') or '').strip()
    qs = User.objects.filter(is_active=True).select_related('sector')
    for termo in busca.split()[:4]:
        qs = qs.filter(Q(first_name__icontains=termo) | Q(last_name__icontains=termo) | Q(email__icontains=termo)
                       | Q(username__icontains=termo) | Q(sector__name__icontains=termo))
    usuarios = list(qs.order_by('first_name', 'last_name', 'username')[:30])
    acessos_ = {a.user_id: a for a in AcessoFibras.objects.filter(user__in=usuarios).select_related('concedido_por')}
    return Response({'resultados': [_pessoa(u, acessos_.get(u.pk)) for u in usuarios]})


@api('POST')
def salvar(request):
    """POST {user, permissoes: [...], ativo: bool, observacao, remover: bool} — views_acessos.acessos (POST)."""
    from fibras import views_acessos

    from .impulso_portal import lista as lista_do_corpo, marcado

    negado = _so_superadmin(request)
    if negado:
        return negado
    post = {'user': str(request.data.get('user') or ''), 'observacao': str(request.data.get('observacao') or '')}
    if marcado(request, 'remover'):
        post['remover'] = '1'
    else:
        post['permissoes'] = lista_do_corpo(request, 'permissoes')
        # A web manda ativo=on quando a caixa está marcada (views_acessos.py:52).
        post['ativo'] = 'on' if ('ativo' not in request.data or marcado(request, 'ativo')) else 'off'
    _resposta, avisos = chamar_view(request, views_acessos.acessos, post=post)
    falha = primeiro_erro(avisos)
    if falha:
        return erro(falha)
    return Response({'ok': True, 'mensagem': primeiro(avisos, 'info') or sucesso(avisos, 'Acesso salvo.')})


urlpatterns = [
    path('acessos/', acessos, name='fibras_acessos'),
    path('acessos/pessoas/', pessoas, name='fibras_acessos_pessoas'),
    path('acessos/salvar/', salvar, name='fibras_acessos_salvar'),
]
