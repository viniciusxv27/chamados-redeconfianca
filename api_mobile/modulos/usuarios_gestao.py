"""Gestão de usuários no app (/api/mobile/v1/m/usuarios/…): o que /users/manage/ faz, pelo celular.

Tudo com a porta do módulo (``permissao('usuarios')`` = ``can_manage_users``) e, por cima, a trava de
cada tela da web:

- Edição rápida (``<id>/editar/``): os campos de lotação e situação da ``edit_user_view``
  (users/views.py:1158) — e-mail, telefone, cargo, hierarquia, setor principal, setores, situação
  (ativo/inativo/afastado/férias e os motivos/datas). Quem: ``can_edit_users`` +
  ``pode_editar_usuario`` (ninguém mexe em quem está acima); hierarquia só até a própria
  (``can_manage_hierarchy_of``/``can_assign_hierarchy``); login segue a situação (inativo não entra);
  histórico de alterações pela ``users.auditoria`` (fotografar → registrar) e log USER_UPDATE.
  A view web grava a ficha inteira de uma vez (CPF, endereço, dependentes…): chamá-la com só alguns
  campos apagaria o resto, por isso a edição rápida grava só os campos dela, com as mesmas regras. A
  ficha completa abre a página do portal dentro do app.
- Grupos de comunicação da pessoa: ``edit_user_group_view`` (pôr/tirar; posto à mão não sai pelo cargo).
- Senha de outra pessoa: ``admin_change_user_password`` (mesma trava da edição, 6+ caracteres).
- Foto de outra pessoa: ``admin_upload_user_photo`` (só SUPERADMIN).
- Pré-cadastro: lista (``pre_register_user_view``, GET), criar (a mesma view, POST), link para o
  colaborador (``pre_register_link_view``), aprovar/reprovar (``approve_/reject_pre_registration_view``).
- "Categorias" do cadastro (14/12/2026): Empresa de contratação e Cargo — listar, renomear em todos os cadastros e
  excluir (mover para outra ou limpar o campo), pelas views de ``admissional`` (SUPERADMIN e ADMINISTRAÇÃO).
- Grupos de comunicação (CommunicationGroup, /users/manage/groups/): listar, criar, editar nome,
  descrição e membros (os do cargo ficam), excluir — ``create_/edit_/delete_group_view``.
"""
import re

from django.contrib.auth import get_user_model
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from core.middleware import log_action
from users.models import Sector

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from ..nucleo_portal import chamar_view, erro_dos_avisos, json_da_view, sucesso_dos_avisos
from . import permissao

User = get_user_model()


def _api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([permissao('usuarios')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST):
    return Response({'erro': mensagem}, status=codigo)


def _alvo(pk):
    return get_object_or_404(User.objects.select_related('sector').prefetch_related('sectors'), pk=pk)


def _pode_editar(quem, alvo):
    return bool(quem.can_edit_users() and quem.pode_editar_usuario(alvo))


def _data(valor):
    return valor.isoformat() if valor else None


# ── O que a pessoa pode fazer aqui ───────────────────────────────────────────

@_api()
def capacidades(request):
    from admissional.permissoes import pode_editar_clinicas, pode_gerir_categorias
    u = request.user
    return Response({
        'editar': bool(u.can_edit_users()),
        'pre_cadastro': bool(u.can_manage_users()),
        'revisar_pre_cadastro': bool(u.can_review_pre_registrations()),
        'grupos': bool(u.can_manage_users()),
        'categorias': pode_gerir_categorias(u),
        'foto_de_outros': bool(u.can_manage_user_photos()),
        # O resto de /users/manage/ (setores, categorias, C$, sessões, importação, HC, configurações)
        # abre a página do portal dentro do app.
        'no_portal': [
            {'rotulo': 'Painel de gestão', 'caminho': '/users/manage/'},
            {'rotulo': 'Criar usuário (ficha completa)', 'caminho': '/users/manage/users/create/'},
            {'rotulo': 'Setores', 'caminho': '/users/manage/sectors/'},
            {'rotulo': 'Categorias de chamado', 'caminho': '/users/manage/categories/'},
            {'rotulo': 'C$ (saldo e extrato)', 'caminho': '/users/manage/cs/'},
            {'rotulo': 'Transações de C$ pendentes', 'caminho': '/users/manage/cs-transactions/'},
            {'rotulo': 'Sessões ativas', 'caminho': '/users/manage/sessions/'},
            {'rotulo': 'Documentos exigidos', 'caminho': '/users/manage/required-documents/'},
            {'rotulo': 'Permissões de documentos', 'caminho': '/users/manage/documentos/permissoes/'},
            {'rotulo': 'Exportar planilha de usuários', 'caminho': '/users/manage/users/export-excel/'},
            {'rotulo': 'Importar usuários', 'caminho': '/users/manage/users/import-excel/'},
            {'rotulo': 'HC por setor', 'caminho': '/users/manage/hc/'},
            {'rotulo': 'Configurações do sistema', 'caminho': '/users/manage/system-config/'},
            {'rotulo': 'Tutoriais', 'caminho': '/users/manage/tutorials/'},
        ] + ([{'rotulo': 'Clínicas do exame admissional', 'caminho': '/users/manage/admissional/clinicas/'}]
             if pode_editar_clinicas(u) else []),
    })


# ── Edição rápida ────────────────────────────────────────────────────────────

@_api()
def edicao(request, pk):
    from communications.models import CommunicationGroup, MembroPeloCargo
    from users.views import _job_title_choices

    alvo = _alvo(pk)
    pode = _pode_editar(request.user, alvo)
    pelo_cargo = set(MembroPeloCargo.objects.filter(user=alvo).values_list('grupo_id', flat=True))
    grupos = list(alvo.communication_groups.order_by('name'))
    return Response({
        'pode_editar': pode,
        'motivo': None if pode else (
            'Somente o SUPERADMIN e a ADMINISTRAÇÃO alteram o cadastro.' if not request.user.can_edit_users()
            else 'Esta pessoa tem hierarquia acima da sua — só o SUPERADMIN altera esse cadastro.'),
        'pode_trocar_senha': pode,
        'pode_trocar_foto': bool(request.user.can_manage_user_photos()),
        'valores': {
            'email': alvo.email or '', 'telefone': alvo.phone or '', 'cargo': alvo.job_title or '',
            'hierarquia': alvo.hierarchy, 'setor': alvo.sector_id, 'setores': [s.pk for s in alvo.sectors.all()],
            'situacao': alvo.status, 'motivo_inativacao': alvo.inactivation_reason or '',
            'motivo_afastamento': alvo.leave_reason or '', 'retorno_afastamento': _data(alvo.leave_return_date),
            'ferias_inicio': _data(alvo.vacation_start_date), 'ferias_fim': _data(alvo.vacation_end_date),
            'empresa_contratacao': getattr(alvo, 'empresa_contratacao', '') or '',
        },
        'opcoes': {
            # Sugestões da "Empresa de contratação" (users/empresas_contratacao.py: as já digitadas, emitentes…).
            'empresas_contratacao': _empresas(),
            'hierarquias': [{'valor': v, 'rotulo': r} for v, r in request.user.assignable_hierarchy_choices()],
            'setores': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.all().order_by('name')],
            'cargos': list(_job_title_choices(alvo.job_title)),
            'situacoes': [{'valor': v, 'rotulo': r} for v, r in User.STATUS_CHOICES],
        },
        'grupos': [{'id': g.pk, 'nome': g.name, 'pelo_cargo': g.pk in pelo_cargo} for g in grupos],
        'grupos_para_adicionar': [{'id': g.pk, 'nome': g.name} for g in CommunicationGroup.objects.filter(
            is_active=True).exclude(pk__in=[g.pk for g in grupos]).order_by('name')],
        'pre_cadastro': alvo.pre_registration_status,
        'url_ficha_completa': f'/users/manage/users/{alvo.pk}/edit/',
        'url_perfil': f'/users/manage/users/{alvo.pk}/profile/',
    })


@_api(['POST'])
def editar(request, pk):
    from users.auditoria import fotografar, registrar

    quem = request.user
    alvo = _alvo(pk)
    if not quem.can_edit_users():
        return _erro('Somente o SUPERADMIN e a ADMINISTRAÇÃO alteram o cadastro de um funcionário.',
                     status.HTTP_403_FORBIDDEN)
    if not quem.pode_editar_usuario(alvo):
        return _erro('Esta pessoa tem hierarquia acima da sua — só o SUPERADMIN altera esse cadastro.',
                     status.HTTP_403_FORBIDDEN)
    d = request.data

    def valor(chave, atual):
        return d.get(chave) if chave in d else atual

    email = (valor('email', alvo.email) or '').strip()
    hierarquia = valor('hierarquia', alvo.hierarchy)
    situacao = valor('situacao', alvo.status) or User.STATUS_ATIVO
    if situacao not in dict(User.STATUS_CHOICES):
        situacao = User.STATUS_ATIVO
    if not email:
        return _erro('Informe o e-mail.')
    if User.objects.filter(email=email).exclude(pk=alvo.pk).exists():
        return _erro('Email já existe.')
    if not quem.can_manage_hierarchy_of(alvo):
        return _erro('Você não pode editar um usuário de hierarquia superior à sua.')
    if not quem.can_assign_hierarchy(hierarquia):
        return _erro('Você não pode definir uma hierarquia maior que a sua.')
    setor_id = valor('setor', alvo.sector_id)
    setor = Sector.objects.filter(pk=setor_id).first() if setor_id else None
    if setor_id and setor is None:
        return _erro('Setor não encontrado.')
    ferias_inicio = valor('ferias_inicio', _data(alvo.vacation_start_date)) or ''
    ferias_fim = valor('ferias_fim', _data(alvo.vacation_end_date)) or ''
    if situacao == User.STATUS_FERIAS and ferias_inicio and ferias_fim and ferias_fim < ferias_inicio:
        return _erro('O fim das férias não pode ser anterior ao início.')

    antes = fotografar(alvo)
    alvo.email = email
    alvo.phone = valor('telefone', alvo.phone) or ''
    alvo.job_title = re.sub(r'\s+', ' ', valor('cargo', alvo.job_title) or '').strip()
    alvo.hierarchy = hierarquia
    alvo.sector = setor
    # Situação × login (edit_user_view): inativo não entra; ativo, afastado e de férias entram.
    alvo.status = situacao
    alvo.is_active = situacao != User.STATUS_INATIVO
    alvo.inactivation_reason = (valor('motivo_inativacao', alvo.inactivation_reason) or '').strip() \
        if situacao == User.STATUS_INATIVO else ''
    alvo.leave_reason = (valor('motivo_afastamento', alvo.leave_reason) or '').strip() \
        if situacao == User.STATUS_AFASTADO else ''
    if situacao == User.STATUS_AFASTADO:
        alvo.leave_return_date = valor('retorno_afastamento', _data(alvo.leave_return_date)) or None
    else:
        alvo.leave_return_date = None
        alvo.leave_attachment = None
    if situacao == User.STATUS_FERIAS:
        alvo.vacation_start_date = ferias_inicio or None
        alvo.vacation_end_date = ferias_fim or None
    else:
        alvo.vacation_start_date = None
        alvo.vacation_end_date = None
    if 'empresa_contratacao' in d:
        from users.empresas_contratacao import empresa_digitada
        alvo.empresa_contratacao = empresa_digitada(d.get('empresa_contratacao'))
    alvo.save()   # o sinal do cargo põe/tira dos grupos (communications/cargos.py), como na web
    if 'setores' in d:
        ids = [int(x) for x in (d.get('setores') or []) if str(x).isdigit()]
        setores = Sector.objects.filter(pk__in=ids)
        alvo.sectors.set(setores)
        if not alvo.sector and setores.exists():
            alvo.sector = setores.first()
            alvo.save()
    alvo.refresh_from_db()
    alteracoes = registrar(alvo, antes, quem, ip=request.META.get('REMOTE_ADDR'))
    log_action(quem, 'USER_UPDATE', f'Usuário editado (app): {alvo.full_name} ({alvo.email})'
               + (f' — {alteracoes} campo(s) alterado(s)' if alteracoes else ' — sem alterações'), request._request)
    return Response({'ok': True, 'alteracoes': alteracoes,
                     'mensagem': (f'Usuário {alvo.full_name} atualizado — {alteracoes} campo(s) alterado(s), '
                                  'registrados no histórico.') if alteracoes else 'Nenhum campo foi alterado.'})


@_api(['POST'])
def grupo_da_pessoa(request, pk):
    from users.views import edit_user_group_view

    resposta, _ = chamar_view(request, edit_user_group_view, pk, post={
        'grupo': request.data.get('grupo') or '', 'acao': request.data.get('acao') or ''})
    j = json_da_view(resposta)
    if not j.get('ok'):
        return _erro(j.get('erro') or 'Não foi possível alterar o grupo.', resposta.status_code
                     if resposta.status_code >= 400 else status.HTTP_400_BAD_REQUEST)
    return Response({'ok': True})


@_api(['POST'])
def senha(request, pk):
    from users.views import admin_change_user_password

    _alvo(pk)
    _, avisos = chamar_view(request, admin_change_user_password, pk, post={
        'new_password': request.data.get('nova') or '', 'confirm_password': request.data.get('confirmacao') or ''})
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Senha alterada.'})


@_api(['POST'])
def foto(request, pk):
    from users.views import admin_upload_user_photo

    arquivo = request.FILES.get('foto')
    resposta, _ = chamar_view(request, admin_upload_user_photo, pk,
                              arquivos={'profile_picture': arquivo} if arquivo else None)
    j = json_da_view(resposta)
    if not j.get('success'):
        return _erro(j.get('error') or 'Não foi possível trocar a foto.',
                     resposta.status_code if resposta.status_code >= 400 else status.HTTP_400_BAD_REQUEST)
    return Response({'ok': True, 'foto': dados.url_absoluta(request, _alvo(pk).profile_picture)})


# ── Pré-cadastro ─────────────────────────────────────────────────────────────

def _empresas():
    from users.empresas_contratacao import contexto_empresas_contratacao
    return contexto_empresas_contratacao()['empresas_contratacao']


def _pre(request, u):
    return {
        'id': u.pk, 'nome': u.full_name or u.email, 'email': u.email, 'setor': u.sector.name if u.sector_id else None,
        'cargo': u.job_title or None, 'situacao': u.pre_registration_status,
        'criado_em': dados.iso(u.pre_registration_created_at),
        'concluido_em': dados.iso(getattr(u, 'pre_registration_completed_at', None)),
        'motivo_reprovacao': u.pre_registration_rejection_reason or None,
        'url_perfil': f'/users/manage/users/{u.pk}/profile/',
    }


@_api(['GET', 'POST'])
def pre_cadastro(request):
    from users.models import RequiredDocument
    from users.views import pre_register_user_view

    quem = request.user
    if request.method == 'POST':
        d = request.data
        _, avisos = chamar_view(request, pre_register_user_view, post={
            'full_name': d.get('nome') or '', 'email': d.get('email') or '', 'sector': d.get('setor') or '',
            'hierarchy': d.get('hierarquia') or 'PADRAO', 'job_title': d.get('cargo') or '',
            'phone': d.get('telefone') or '', 'admission_date': d.get('admissao') or '',
            'salary': d.get('salario') or '', 'branch_cnpj': d.get('cnpj_filial') or '',
            'empresa_contratacao': d.get('empresa_contratacao') or ''})
        erro = erro_dos_avisos(avisos)
        if erro:
            return _erro(erro)
        novo = User.objects.filter(email=(d.get('email') or '').strip().lower(),
                                   pre_registration_status=User.PRE_REG_PENDING).first()
        if novo is None:
            return _erro('Não foi possível criar o pré-cadastro agora.')
        return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos), **_link(request, novo)},
                        status=status.HTTP_201_CREATED)
    por = {}
    for situacao in (User.PRE_REG_PENDING, User.PRE_REG_COMPLETED, User.PRE_REG_REJECTED):
        por[situacao] = [_pre(request, u) for u in User.objects.filter(pre_registration_status=situacao)
                         .select_related('sector').order_by('-pre_registration_created_at')[:200]]
    return Response({
        'pendentes': por[User.PRE_REG_PENDING], 'para_analisar': por[User.PRE_REG_COMPLETED],
        'reprovados': por[User.PRE_REG_REJECTED],
        'aprovados': User.objects.filter(pre_registration_status=User.PRE_REG_APPROVED).count(),
        'pode_revisar': bool(quem.can_review_pre_registrations()),
        'documentos_extras': [{'id': x.pk, 'nome': x.name} for x in RequiredDocument.objects.filter(is_active=True)],
        'opcoes': {'hierarquias': [{'valor': v, 'rotulo': r} for v, r in quem.assignable_hierarchy_choices()],
                   'setores': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.all().order_by('name')],
                   'empresas_contratacao': _empresas()},
    })


def _link(request, alvo):
    """O link de conclusão (pre_register_link_view): só para pré-cadastro pendente com token."""
    if not alvo.pre_registration_token or alvo.pre_registration_status != User.PRE_REG_PENDING:
        return {'id': alvo.pk, 'link': None}
    return {'id': alvo.pk, 'nome': alvo.full_name, 'telefone': alvo.phone or None,
            'link': dados.absoluta(request, reverse('complete_pre_registration',
                                                    kwargs={'token': alvo.pre_registration_token}))}


@_api()
def pre_cadastro_link(request, pk):
    alvo = _alvo(pk)
    resposta = _link(request, alvo)
    if not resposta['link']:
        return _erro('Este colaborador não possui um pré-cadastro pendente.', status.HTTP_404_NOT_FOUND)
    return Response(resposta)


@_api(['POST'])
def pre_cadastro_aprovar(request, pk):
    from users.views import approve_pre_registration_view

    _alvo(pk)
    _, avisos = chamar_view(request, approve_pre_registration_view, pk)
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos)})


@_api(['POST'])
def pre_cadastro_reprovar(request, pk):
    from users.views import reject_pre_registration_view

    _alvo(pk)
    extras = [str(x) for x in (request.data.get('documentos') or []) if str(x).isdigit()]
    _, avisos = chamar_view(request, reject_pre_registration_view, pk, post={
        'rejection_reason': (request.data.get('motivo') or '').strip(), 'extra_documents': extras})
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos)})


# ── Grupos de comunicação (/users/manage/groups/) ────────────────────────────

def _grupo(request, g, completo=False):
    item = {'id': g.pk, 'nome': g.name, 'descricao': g.description or '', 'ativo': g.is_active,
            'membros': g.members.count()}
    if completo:
        from communications.models import MembroPeloCargo
        pelo_cargo = dict(MembroPeloCargo.objects.filter(grupo=g).values_list('user_id', 'cargo'))
        item['pessoas'] = [{**dados.pessoa(request, u), 'pelo_cargo': pelo_cargo.get(u.pk)}
                           for u in g.members.select_related('sector').order_by('first_name', 'last_name')]
        item['cargos'] = list(g.cargos.values_list('cargo', flat=True))
    return item


@_api(['GET', 'POST'])
def grupos(request):
    from communications.models import CommunicationGroup
    from users.views import create_group_view

    if not request.user.can_manage_users():
        return _erro('Você não tem permissão para acessar esta página.', status.HTTP_403_FORBIDDEN)
    if request.method == 'POST':
        nome = (request.data.get('nome') or '').strip()
        if not nome:
            return _erro('Dê um nome ao grupo.')
        ids = [str(x) for x in (request.data.get('pessoas') or []) if str(x).isdigit()]
        ultimo = CommunicationGroup.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
        _, avisos = chamar_view(request, create_group_view, post={
            'name': nome, 'description': request.data.get('descricao') or '', 'users': ids})
        erro = erro_dos_avisos(avisos)
        if erro:
            return _erro(erro)
        novo = CommunicationGroup.objects.filter(pk__gt=ultimo, created_by=request.user).order_by('-pk').first()
        return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos),
                         'grupo': _grupo(request, novo, completo=True) if novo else None}, status=status.HTTP_201_CREATED)
    lista = CommunicationGroup.objects.all().order_by('name')
    return Response({'resultados': [_grupo(request, g) for g in lista],
                     'pessoas_em_grupos': User.objects.filter(communication_groups__isnull=False).distinct().count()})


@_api(['GET', 'POST'])
def grupo(request, gid):
    """GET: membros e cargos. POST: nome, descrição e membros (lista completa, ou ``adicionar``/
    ``remover``); os cargos do grupo seguem como estão (os marcados mudam pela página do portal)."""
    from communications.models import CommunicationGroup
    from users.views import edit_group_view

    if not request.user.can_manage_users():
        return _erro('Você não tem permissão para realizar esta ação.', status.HTTP_403_FORBIDDEN)
    g = get_object_or_404(CommunicationGroup, pk=gid)
    if request.method == 'POST':
        d = request.data
        membros = set(g.members.values_list('pk', flat=True))
        if 'pessoas' in d:
            membros = {int(x) for x in (d.get('pessoas') or []) if str(x).isdigit()}
        membros |= {int(x) for x in (d.get('adicionar') or []) if str(x).isdigit()}
        membros -= {int(x) for x in (d.get('remover') or []) if str(x).isdigit()}
        nome = (d.get('nome') if 'nome' in d else g.name) or ''
        if not nome.strip():
            return _erro('Dê um nome ao grupo.')
        _, avisos = chamar_view(request, edit_group_view, gid, post={
            'name': nome.strip(), 'description': d.get('descricao') if 'descricao' in d else (g.description or ''),
            'users': [str(x) for x in sorted(membros)], 'cargos': list(g.cargos.values_list('cargo', flat=True))})
        erro = erro_dos_avisos(avisos)
        if erro:
            return _erro(erro)
        g.refresh_from_db()
    return Response({**_grupo(request, g, completo=True), 'url_web': f'/users/manage/groups/{g.pk}/edit/'})


@_api(['POST'])
def grupo_excluir(request, gid):
    from communications.models import CommunicationGroup
    from users.views import delete_group_view

    get_object_or_404(CommunicationGroup, pk=gid)
    _, avisos = chamar_view(request, delete_group_view, gid)
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro, status.HTTP_403_FORBIDDEN)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos)})


@_api()
def pessoas(request):
    """Busca de pessoas ativas para pôr em grupo (create_group_view lista as ativas)."""
    from django.db.models import Q
    busca = (request.query_params.get('busca') or '').strip()
    qs = User.objects.filter(is_active=True).select_related('sector')
    for termo in busca.split():
        qs = qs.filter(Q(first_name__icontains=termo) | Q(last_name__icontains=termo) | Q(email__icontains=termo))
    return Response([dados.pessoa(request, u) for u in qs.order_by('first_name', 'last_name')[:50]])


# ── Empresa de contratação e Cargo (admissional/categorias.py) ───────────────

def _categoria(request, view, tipo, post=None):
    """As respostas JSON da web, com ``erro`` no mesmo código; gravou → a lista nova junto."""
    resposta, _ = chamar_view(request, view, tipo.upper(), post=post, metodo='POST' if post is not None else 'GET')
    corpo = json_da_view(resposta)
    if resposta.status_code >= 400 or not corpo.get('ok'):
        return _erro(corpo.get('erro') or 'Não foi possível concluir.',
                     resposta.status_code if resposta.status_code >= 400 else 400)
    return corpo


def _plural(n):
    return f'{n} cadastro{"s" if n != 1 else ""}'


@_api()
def categorias(request, tipo):
    from admissional.views import categorias_lista_view
    corpo = _categoria(request, categorias_lista_view, tipo)
    return corpo if isinstance(corpo, Response) else Response(corpo)


@_api(['POST'])
def categoria_renomear(request, tipo):
    from admissional.views import categoria_renomear_view
    corpo = _categoria(request, categoria_renomear_view, tipo, {
        'chave': str(request.data.get('chave') or ''), 'nome': str(request.data.get('nome') or '')})
    if isinstance(corpo, Response):
        return corpo
    return Response({**corpo, 'mensagem': f'Agora é "{corpo["nome"]}" em {_plural(corpo["alterados"])}.'})


@_api(['POST'])
def categoria_excluir(request, tipo):
    from admissional.views import categoria_excluir_view
    corpo = _categoria(request, categoria_excluir_view, tipo, {
        c: str(request.data.get(c) or '') for c in ('chave', 'acao', 'destino')})
    if isinstance(corpo, Response):
        return corpo
    return Response({**corpo, 'mensagem': f'Excluída. {_plural(corpo["alterados"])} mudaram.'
                     if corpo['alterados'] else 'Excluída.'})


urlpatterns = [
    path('categorias/<str:tipo>/', categorias, name='usuarios_categorias'),
    path('categorias/<str:tipo>/renomear/', categoria_renomear, name='usuarios_categoria_renomear'),
    path('categorias/<str:tipo>/excluir/', categoria_excluir, name='usuarios_categoria_excluir'),
    path('gestao/', capacidades, name='usuarios_gestao'),
    path('gestao/pessoas/', pessoas, name='usuarios_gestao_pessoas'),
    path('pre-cadastro/', pre_cadastro, name='usuarios_pre_cadastro'),
    path('grupos/', grupos, name='usuarios_grupos'),
    path('grupos/<int:gid>/', grupo, name='usuarios_grupo'),
    path('grupos/<int:gid>/excluir/', grupo_excluir, name='usuarios_grupo_excluir'),
    path('<int:pk>/edicao/', edicao, name='usuarios_edicao'),
    path('<int:pk>/editar/', editar, name='usuarios_editar'),
    path('<int:pk>/grupos/', grupo_da_pessoa, name='usuarios_grupo_da_pessoa'),
    path('<int:pk>/senha/', senha, name='usuarios_senha'),
    path('<int:pk>/foto/', foto, name='usuarios_foto'),
    path('<int:pk>/pre-cadastro/link/', pre_cadastro_link, name='usuarios_pre_cadastro_link'),
    path('<int:pk>/pre-cadastro/aprovar/', pre_cadastro_aprovar, name='usuarios_pre_cadastro_aprovar'),
    path('<int:pk>/pre-cadastro/reprovar/', pre_cadastro_reprovar, name='usuarios_pre_cadastro_reprovar'),
]
