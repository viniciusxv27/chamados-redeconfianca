"""Módulo Usuários no app — a lista de colaboradores de /users/manage/users/ (só leitura).

Regras (todas do portal, nenhuma nova):

- Entrada: ``user.can_manage_users()`` (users/models.py:907) — a mesma checagem da
  view web ``manage_users_view`` (users/views.py:259) e do gate do menu; já soma a
  liberação individual ``usuarios.gerenciar`` (users/module_access.py GATES).
- Recorte: a view web lista ``User.objects.all()`` (users/views.py:264) e o perfil
  abre qualquer id (``view_user_profile_view``, users/views.py:2823-2830) para quem
  passa no gate. Então quem entra vê todos; id que não existe → 404.
- Busca e filtros: os mesmos da tela (templates/admin/users.html:129-150 e
  :757-786): texto em nome, login, e-mail e setor; setor principal; hierarquia;
  situação (ativo/inativo/afastado/férias pelo campo ``status``).
- Saldo C$: só aparece para quem a tela mostra a coluna (templates/admin/users.html:247
  — hierarquia fora de PADRÃO/ADMINISTRATIVO/SUPERVISOR).

Gestão (editar lotação/situação, ativar/desativar, grupos, senha, foto, pré-cadastro, grupos de
comunicação): ``usuarios_gestao.py``. Ficha completa, liberar módulo, apagar, C$ e documentos abrem
a página do portal dentro do app.
``colaborador/<id>/`` é a ficha que o nome clicável abre (users/colaborador.py): qualquer logado, com o recorte do
nível de quem vê (básico, equipe, gestão) — não passa pela porta do módulo.
Nunca sai senha, hash, código de login (login_code), token de pré-cadastro, CPF
nem dado bancário.
"""
import re

from django.contrib.auth import get_user_model
from django.db.models import Count, F, Q, Value
from django.db.models.functions import Concat, Replace
from django.http import Http404
from django.urls import include, path
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response

from users.models import Sector

from .. import dados
from ..autenticacao import TokenMobileAuthentication
from ..permissoes import SemBloqueio
from ..views import _pagina
from . import permissao


def pode_entrar(user):
    # users/models.py:907 — a mesma regra de users/views.py:259 (lista) e :2823 (perfil).
    return bool(user.can_manage_users())


MODULO = {'rotulo': 'Usuários', 'descricao': 'Colaboradores: busca, contato e cadastro',
          'icone': 'people-outline', 'cor': '#2C3E50', 'pode_entrar': pode_entrar}

User = get_user_model()

STATUS_VALIDOS = {c for c, _ in User.STATUS_CHOICES}
HIERARQUIAS = [{'valor': v, 'rotulo': r} for v, r in User.HIERARCHY_CHOICES]


def _protecao():
    """Decorators de todo endpoint do módulo."""
    def aplicar(funcao):
        funcao = permission_classes([permissao('usuarios')])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(['GET'])(funcao)
    return aplicar


def _ve_saldo(quem):
    # templates/admin/users.html:247 — a coluna Saldo C$ só tem valor fora destas três.
    return quem.hierarchy not in ('PADRAO', 'ADMINISTRATIVO', 'SUPERVISOR')


def _whatsapp(telefone):
    """Número do WhatsApp (55 + DDD + número) ou None se o telefone não parece celular/fixo do Brasil."""
    digitos = re.sub(r'\D', '', telefone or '')
    if len(digitos) in (10, 11):
        return '55' + digitos
    if len(digitos) in (12, 13) and digitos.startswith('55'):
        return digitos
    return None


def _resumo(request, u, ver_saldo):
    setor = u.sector
    item = {
        'id': u.pk,
        'nome': u.full_name or u.email,
        'login': u.username,
        'email': u.email,
        'telefone': u.phone or None,
        'foto': dados.url_absoluta(request, getattr(u, 'profile_picture', None)),
        'cargo': u.job_title or None,
        'setor': setor.name if setor else None,
        'hierarquia': u.hierarchy,
        'hierarquia_nome': u.get_hierarchy_display(),
        'status': u.status,
        'status_nome': u.get_status_display(),
        'acesso_ativo': u.is_active,
    }
    if ver_saldo:
        item['saldo_cs'] = str(u.balance_cs)
    return item


@_protecao()
def lista(request):
    """GET ?busca=&setor=<id>&hierarquia=&status=&pagina= — a tabela de /users/manage/users/."""
    qs = User.objects.all().select_related('sector')   # users/views.py:264 — todos
    p = request.query_params

    busca = (p.get('busca') or '').strip()
    if busca:
        # Mesmo alcance do data-search da tela: nome completo, login, e-mail e setor principal.
        filtro = Q(_nome__icontains=busca) | Q(username__icontains=busca) | Q(email__icontains=busca) | Q(
            sector__name__icontains=busca)
        qs = qs.annotate(_nome=Concat('first_name', Value(' '), 'last_name'))
        digitos = re.sub(r'\D', '', busca)
        if len(digitos) >= 4:
            # Busca por telefone (e7df8647): só os dígitos contam, com ou sem máscara no cadastro.
            fone = F('phone')
            for sinal in (' ', '(', ')', '-', '.', '+', '/'):
                fone = Replace(fone, Value(sinal), Value(''))
            qs = qs.annotate(_fone=fone)
            filtro |= Q(_fone__contains=digitos)
        qs = qs.filter(filtro)
    setor = p.get('setor')
    if setor and str(setor).isdigit():
        qs = qs.filter(sector_id=int(setor))
    hierarquia = (p.get('hierarquia') or '').upper()
    if hierarquia in {h['valor'] for h in HIERARQUIAS}:
        qs = qs.filter(hierarchy=hierarquia)
    status = (p.get('status') or '').upper()
    if status in STATUS_VALIDOS:
        qs = qs.filter(status=status)

    itens, meta = _pagina(request, qs.order_by('first_name', 'last_name', 'pk'))
    ver_saldo = _ve_saldo(request.user)
    return Response({'resultados': [_resumo(request, u, ver_saldo) for u in itens], **meta})


@_protecao()
def filtros(request):
    """Opções dos filtros e os números do topo da tela web (users/views.py:266-268)."""
    todos = User.objects.all()
    por_status = {}
    for valor, n in todos.order_by().values_list('status').annotate(n=Count('pk')):
        chave = (valor or User.STATUS_ATIVO).upper()
        por_status[chave] = por_status.get(chave, 0) + n
    return Response({
        'setores': [{'id': s.pk, 'nome': s.name} for s in Sector.objects.all().order_by('name')],
        'hierarquias': HIERARQUIAS,
        'situacoes': [{'valor': v, 'rotulo': r} for v, r in User.STATUS_CHOICES],
        'totais': {
            'usuarios': todos.count(),
            # "Ativos" pela situação do cadastro, como os números do topo da web desde e7df8647.
            'ativos': por_status.get(User.STATUS_ATIVO, 0),
            'superadmins': todos.filter(hierarchy='SUPERADMIN').count(),
            'por_status': por_status,
        },
    })


@_protecao()
def detalhe(request, pk):
    """O perfil (users/views.py:2821) sem os dados pessoais/documentos: identificação, lotação e contato."""
    from admissional.permissoes import pode_emitir_guia
    from admissional.views import cadastro_permite_guia
    u = User.objects.select_related('sector').prefetch_related('sectors').filter(pk=pk).first()
    if u is None:
        raise Http404
    item = _resumo(request, u, _ve_saldo(request.user))
    principal = u.primary_sector          # o "Setor principal" do perfil web
    setores = sorted({s.name for s in u.sectors.all()} | ({principal.name} if principal else set()))
    grupos = list(u.communication_groups.filter(is_active=True).order_by('name').values_list('name', flat=True))
    item.update({
        'primeiro_nome': u.first_name or item['nome'].split(' ')[0],
        'setor_principal': principal.name if principal else None,
        'setores': setores,
        'grupos': grupos,
        'admissao': dados.iso(u.admission_date),
        'whatsapp': _whatsapp(u.phone),
        'afastamento_retorno': dados.iso(u.leave_return_date) if u.status == 'AFASTADO' else None,
        'ferias_inicio': dados.iso(u.vacation_start_date) if u.status == 'FERIAS' else None,
        'ferias_fim': dados.iso(u.vacation_end_date) if u.status == 'FERIAS' else None,
        'superadmin': bool(u.is_superuser or u.hierarchy == 'SUPERADMIN'),
        # 09/12/2026: "Empresa de contratação" em destaque no perfil, perto da loja/filial.
        'empresa_contratacao': getattr(u, 'empresa_contratacao', '') or None,
        'url_web': f'/users/manage/users/{u.pk}/profile/',
        # Guia do exame admissional (modelos do convênio): a tela do portal, para quem aprova o pré-cadastro.
        'url_guia': f'/users/manage/admissional/guia/{u.pk}/' if (
            pode_emitir_guia(request.user) and cadastro_permite_guia(u)) else None,
    })
    return Response(item)


@api_view(['GET'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([SemBloqueio])
def colaborador(request, pk):
    """A ficha de /users/colaborador/<id>/ (users/colaborador.py ``ficha``), campo a campo conforme o nível."""
    from django.utils import timezone

    from users import colaborador as regra

    alvo = User.objects.select_related('sector').prefetch_related('sectors').filter(pk=pk).first()
    if alvo is None:
        raise Http404
    quem = request.user
    nivel = regra.nivel(quem, alvo)
    gestao = nivel == 'gestao'
    inativo = not alvo.is_active or alvo.status == getattr(User, 'STATUS_INATIVO', 'INATIVO')
    nome = alvo.get_full_name() or alvo.username
    ficha = {
        'id': alvo.pk, 'nome': nome, 'primeiro_nome': alvo.first_name or nome.split(' ')[0],
        'foto': dados.url_absoluta(request, getattr(alvo, 'profile_picture', None) or getattr(alvo, 'avatar', None)),
        'nivel': nivel, 'sou_eu': quem.pk == alvo.pk, 'inativo': inativo,
        'desligado_em': dados.iso(alvo.demission_date) if inativo and gestao else None,
        'cargo': None, 'setores': [], 'email': None, 'equipe': None, 'gestao': None,
    }
    # Desligado: quem não gere vê só o nome e "Não faz mais parte da equipe".
    if inativo and not gestao:
        return Response(ficha)
    email = alvo.email or ''
    ficha['cargo'] = alvo.job_title or None
    ficha['setores'] = ([alvo.sector.name] if alvo.sector_id else []) + [
        s.name for s in alvo.sectors.all() if s.pk != alvo.sector_id]
    if email.lower().endswith('@' + regra.DOMINIO_CORPORATIVO):
        ficha['email'] = email
    if nivel in ('equipe', 'gestao'):
        ficha['email'] = email or None
        ficha['equipe'] = {
            'telefone': alvo.phone or None, 'whatsapp': _whatsapp(alvo.phone),
            'admissao': dados.iso(alvo.admission_date),
            'tempo_de_casa': regra._tempo_de_casa(alvo.admission_date, timezone.localdate()) or None,
            'aniversario': alvo.birth_date.strftime('%d/%m') if alvo.birth_date else None,
            'contrato': alvo.get_contract_type_display() or None,
            'empresa': getattr(alvo, 'empresa_contratacao', '') or None,
            'situacao': alvo.status, 'situacao_nome': alvo.get_status_display(),
            # Sem o motivo do afastamento (a web também não mostra).
            'ferias_ate': dados.iso(alvo.vacation_end_date) if alvo.status == 'FERIAS' else None,
            'volta_em': dados.iso(alvo.leave_return_date) if alvo.status == 'AFASTADO' else None,
            'pdv': alvo.pdv or None,
        }
    if gestao:
        ficha['gestao'] = {'hierarquia_nome': alvo.get_hierarchy_display(),
                           'abre_cadastro': pode_entrar(quem),
                           'pode_editar': bool(quem.pode_editar_usuario(alvo))}
    return Response(ficha)


urlpatterns = [
    path('colaborador/<int:pk>/', colaborador, name='usuarios_colaborador'),
    path('', lista, name='usuarios_lista'),
    path('filtros/', filtros, name='usuarios_filtros'),
    path('<int:pk>/', detalhe, name='usuarios_detalhe'),
    # Gestão (editar, grupos, senha, foto, pré-cadastro, grupos de comunicação): usuarios_gestao.py
    path('', include('api_mobile.modulos.usuarios_gestao')),
]
