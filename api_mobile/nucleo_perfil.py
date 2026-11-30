"""Perfil e conta no app, e "Dar reconhecimento" — o que a web oferece à própria pessoa.

Perfil (users/views.py):
- dados ............ ``update_profile_view`` (e-mail, telefone, DISC, uniforme; nome só o RH muda)
- foto ............. ``upload_profile_photo_ajax`` (``_validate_profile_photo``: imagem real, sem SVG, 8 MB)
- senha ............ as regras de ``change_password_view`` (atual certa, 8+ caracteres, confirmação,
                     diferente da atual, log PASSWORD_CHANGE). Feito aqui, sem chamar a view: ela troca a
                     chave da sessão do navegador (``update_session_auth_hash``), que o app não tem.
- tema ............. ``set_theme_view`` (claro/escuro, gravado no cadastro)
- notificações ..... ``notifications.views.notification_settings`` (canais, tipos, horário silencioso)
- popup de experiência: ``salvar_popup_experiencia`` (só para quem recebe o popup, como na web)
- chave pessoal do Claude e extrato C$: ficam na página do portal, aberta DENTRO do app.

Reconhecimento: ``compliments.views.create_compliment`` (pessoa ou setor, 1 a 5 estrelas, comentário
obrigatório, ninguém elogia a si mesmo); a busca de pessoas segue ``api_search_users``.
"""
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import path
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from core.middleware import log_action

from . import dados
from .autenticacao import TokenMobileAuthentication
from .nucleo_portal import chamar_view, erro_dos_avisos, json_da_view, sucesso_dos_avisos
from .permissoes import SemBloqueio

User = get_user_model()

TIPOS_DE_AVISO = [
    ('ticket_created', 'Novos chamados'), ('ticket_assigned', 'Chamado atribuído a mim'),
    ('ticket_status_changed', 'Mudança de status do chamado'), ('ticket_comment', 'Comentários nos chamados'),
    ('communication_new', 'Novos comunicados'),
]
CANAIS = [('in_app_enabled', 'No portal (sino)'), ('push_enabled', 'Push no celular/navegador'),
          ('email_enabled', 'E-mail')]


def _api(metodos=('GET',)):
    def decorar(funcao):
        funcao = parser_classes([JSONParser, MultiPartParser, FormParser])(funcao)
        funcao = permission_classes([SemBloqueio])(funcao)
        funcao = authentication_classes([TokenMobileAuthentication])(funcao)
        return api_view(list(metodos))(funcao)
    return decorar


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST):
    return Response({'erro': mensagem}, status=codigo)


def _preferencias(user):
    from notifications.models import NotificationPreference
    p, _ = NotificationPreference.objects.get_or_create(user=user)
    return {
        'canais': [{'chave': k, 'rotulo': r, 'ligado': bool(getattr(p, k))} for k, r in CANAIS],
        'tipos': [{'chave': k, 'rotulo': r, 'ligado': bool(getattr(p, k))} for k, r in TIPOS_DE_AVISO],
        'silencio': {'ligado': bool(p.quiet_hours_enabled),
                     'inicio': p.quiet_hours_start.strftime('%H:%M') if p.quiet_hours_start else '',
                     'fim': p.quiet_hours_end.strftime('%H:%M') if p.quiet_hours_end else ''},
    }


def _perfil(request, user):
    try:
        from communications.views import _ve_painel_de_experiencia
        ve_experiencia = bool(_ve_painel_de_experiencia(user))
    except Exception:  # noqa: BLE001 — opção só informativa
        ve_experiencia = False
    return {
        'usuario': dados.pessoa(request, user, completo=True),
        'editaveis': {'email': user.email or '', 'telefone': user.phone or '', 'disc': user.disc_profile or '',
                      'blusa': user.uniform_size_shirt or '', 'calca': user.uniform_size_pants or ''},
        'cadastro': {'cargo': user.job_title or None,
                     'admissao': user.admission_date.isoformat() if getattr(user, 'admission_date', None) else None,
                     'setor': user.sector.name if user.sector_id else None},
        'notificacoes': _preferencias(user),
        'popup_experiencia': ({'ligado': bool(getattr(user, 'popup_janela_experiencia', True))}
                              if ve_experiencia else None),
        # O que continua na página do portal (aberta dentro do app).
        'url_configuracoes': '/users/settings/',      # chave pessoal do Claude (Assistente)
        'url_extrato_cs': '/users/my-cs/',
        'url_ajuda': '/users/help/',
    }


@_api(['GET', 'POST'])
def perfil(request):
    from users.views import update_profile_view

    user = request.user
    if request.method == 'POST':
        d = request.data
        email = (d.get('email') if 'email' in d else user.email) or ''
        email = email.strip()
        if not email:
            return _erro('Informe o e-mail.')
        # O banco não aceita dois cadastros com o mesmo e-mail (é o login).
        if User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
            return _erro('Este e-mail já está em uso por outro cadastro.')
        post = {'email': email,
                'phone': (d.get('telefone') if 'telefone' in d else user.phone) or '',
                'disc_profile': ((d.get('disc') if 'disc' in d else user.disc_profile) or '')[:5],
                'uniform_size_shirt': ((d.get('blusa') if 'blusa' in d else user.uniform_size_shirt) or '')[:3],
                'uniform_size_pants': ((d.get('calca') if 'calca' in d else user.uniform_size_pants) or '')[:3]}
        _, avisos = chamar_view(request, update_profile_view, post=post)
        erro = erro_dos_avisos(avisos)
        if erro:
            return _erro(erro)
        user.refresh_from_db()
    return Response(_perfil(request, user))


@_api(['POST'])
def foto(request):
    from users.views import upload_profile_photo_ajax

    arquivo = request.FILES.get('foto')
    resposta, _ = chamar_view(request, upload_profile_photo_ajax, arquivos={'profile_picture': arquivo} if arquivo else None)
    j = json_da_view(resposta)
    if not j.get('success'):
        return _erro(j.get('error') or 'Não foi possível trocar a foto.')
    request.user.refresh_from_db()
    return Response({'ok': True, 'foto': dados.url_absoluta(request, request.user.profile_picture)})


@_api(['POST'])
def senha(request):
    """As mesmas checagens de users.views.change_password_view, na mesma ordem."""
    user = request.user
    atual = request.data.get('atual') or ''
    nova = request.data.get('nova') or ''
    confirmacao = request.data.get('confirmacao') or ''
    if not atual or not nova or not confirmacao:
        return _erro('Todos os campos são obrigatórios.')
    if not user.check_password(atual):
        return _erro('Senha atual incorreta.')
    if nova != confirmacao:
        return _erro('As senhas não coincidem.')
    if len(nova) < 8:
        return _erro('A senha deve ter pelo menos 8 caracteres.')
    if user.check_password(nova):
        return _erro('A nova senha deve ser diferente da senha atual.')
    user.set_password(nova)
    user.save()
    log_action(user, 'PASSWORD_CHANGE', 'Senha alterada pelo usuário (app)', request._request)
    return Response({'ok': True, 'mensagem': 'Senha alterada com sucesso!'})


@_api(['POST'])
def tema(request):
    from users.views import set_theme_view
    resposta, _ = chamar_view(request, set_theme_view, post={'theme': request.data.get('tema') or ''})
    request.user.refresh_from_db()
    return Response({'ok': True, 'tema': request.user.theme})


@_api(['POST'])
def notificacoes(request):
    """Grava as preferências (notification_settings). O que não vier fica como está."""
    from notifications.models import NotificationPreference
    from notifications.views import notification_settings

    p, _ = NotificationPreference.objects.get_or_create(user=request.user)
    d = request.data
    post = {}
    for chave, _r in CANAIS + TIPOS_DE_AVISO:
        ligado = (str(d.get(chave)).lower() in ('1', 'true', 'on')) if chave in d else bool(getattr(p, chave))
        if ligado:
            post[chave] = 'on'
    silencio = (str(d.get('quiet_hours_enabled')).lower() in ('1', 'true', 'on')) if 'quiet_hours_enabled' in d \
        else bool(p.quiet_hours_enabled)
    if silencio:
        post['quiet_hours_enabled'] = 'on'
    import re
    for campo, atual in (('quiet_hours_start', p.quiet_hours_start), ('quiet_hours_end', p.quiet_hours_end)):
        valor = d.get(campo) if campo in d else (atual.strftime('%H:%M') if atual else '')
        if valor and not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', str(valor)):
            return _erro('Use o horário no formato HH:MM.')
        post[campo] = valor or ''
    _, avisos = chamar_view(request, notification_settings, post=post)
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Preferências salvas.',
                     'notificacoes': _preferencias(request.user)})


@_api(['POST'])
def popup_experiencia(request):
    from communications.views import _ve_painel_de_experiencia
    from users.views import salvar_popup_experiencia

    if not _ve_painel_de_experiencia(request.user):
        return _erro('Esta opção não vale para o seu usuário.', status.HTTP_403_FORBIDDEN)
    ativo = request.data.get('ligado')
    if isinstance(ativo, str):
        ativo = ativo.lower() in ('1', 'true', 'on')
    resposta, _ = chamar_view(request, salvar_popup_experiencia, corpo_json={'ativo': bool(ativo)})
    j = json_da_view(resposta)
    if not j.get('ok'):
        return _erro(j.get('erro') or 'Não foi possível salvar.')
    return Response({'ok': True, 'ligado': j.get('ativo')})


# ── Reconhecimento ───────────────────────────────────────────────────────────

@_api(['GET'])
def destinos_do_reconhecimento(request):
    """Pessoas (ativas, menos a própria — api_search_users) e setores para reconhecer."""
    from users.models import Sector

    busca = (request.query_params.get('busca') or '').strip()
    pessoas = User.objects.filter(is_active=True).exclude(pk=request.user.pk).select_related('sector')
    setores = Sector.objects.all()
    for termo in busca.split():
        pessoas = pessoas.filter(Q(first_name__icontains=termo) | Q(last_name__icontains=termo)
                                 | Q(username__icontains=termo) | Q(email__icontains=termo))
        setores = setores.filter(name__icontains=termo)
    return Response({
        'pessoas': [{**dados.pessoa(request, u), 'cargo': u.job_title or None}
                    for u in pessoas.order_by('first_name', 'last_name')[:40]],
        'setores': [{'id': s.pk, 'nome': s.name} for s in setores.order_by('name')[:40]],
    })


@_api(['POST'])
def dar_reconhecimento(request):
    from compliments.models import Compliment
    from compliments.views import create_compliment

    d = request.data
    tipo = d.get('tipo')
    alvo = str(d.get('alvo') or '').strip()
    if tipo not in ('pessoa', 'setor'):
        return _erro('Escolha uma pessoa ou um setor.')
    ultimo = Compliment.objects.order_by('-pk').values_list('pk', flat=True).first() or 0
    from django.http import Http404
    try:
        _, avisos = chamar_view(request, create_compliment, post={
            'target_type': 'user' if tipo == 'pessoa' else 'sector', 'target_id': alvo,
            'rating': str(d.get('estrelas') or '').strip(), 'comment': (d.get('comentario') or '').strip()})
    except Http404:
        return _erro('Pessoa não encontrada.')
    erro = erro_dos_avisos(avisos)
    if erro:
        return _erro(erro)
    novo = Compliment.objects.filter(from_user=request.user, pk__gt=ultimo).order_by('-pk').first()
    if novo is None:
        return _erro('Não foi possível enviar agora.')
    return Response({'ok': True, 'mensagem': sucesso_dos_avisos(avisos) or 'Reconhecimento enviado!',
                     'reconhecimento': dados.elogio(request, novo)}, status=status.HTTP_201_CREATED)


urlpatterns = [
    path('perfil/', perfil, name='n_perfil'),
    path('perfil/foto/', foto, name='n_perfil_foto'),
    path('perfil/senha/', senha, name='n_perfil_senha'),
    path('perfil/tema/', tema, name='n_perfil_tema'),
    path('perfil/notificacoes/', notificacoes, name='n_perfil_notificacoes'),
    path('perfil/popup-experiencia/', popup_experiencia, name='n_perfil_popup_experiencia'),
    path('reconhecimentos/destinos/', destinos_do_reconhecimento, name='n_reconhecimentos_destinos'),
    path('reconhecimentos/criar/', dar_reconhecimento, name='n_reconhecimentos_criar'),
]
