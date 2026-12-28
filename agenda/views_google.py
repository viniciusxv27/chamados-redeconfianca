"""As telas da conexão com o Google Agenda (28/12/2026). A regra e a rede ficam em agenda/google.py."""
import json
import logging
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import google

logger = logging.getLogger(__name__)


def _superadmin(user):
    return user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'


def dentro_do_app(request):
    """O Google não deixa entrar por dentro de um aplicativo (WebView): precisa ser o navegador."""
    ua = request.META.get('HTTP_USER_AGENT', '')
    return '; wv)' in ua or ('iPhone' in ua and 'Safari/' not in ua)


def contexto(request):
    """O cartão "Google Agenda" de /agenda/."""
    c = google.conta(request.user)
    ligada = bool(c and c.conectada)
    return {'configurado': google.configurado(), 'conectada': ligada, 'email': c.email if ligada else '',
            'caiu': bool(c and not ligada and c.escopos), 'agendas': (c.agendas or []) if ligada else [],
            'no_app': dentro_do_app(request), 'pode_configurar': _superadmin(request.user)}


def _retorno(request):
    return google.endereco_de_retorno(request, reverse('agenda:google_retorno'))


@login_required
@require_POST
def conectar(request):
    if dentro_do_app(request):
        messages.info(request, 'O Google não deixa entrar por dentro do aplicativo. Abra o portal no navegador do celular ou no '
                               'computador e conecte por lá; depois os compromissos aparecem aqui também.')
        return redirect('agenda:calendar')
    try:
        return HttpResponseRedirect(google.url_de_autorizacao(request.user, _retorno(request)))
    except google.GoogleErro as exc:
        messages.error(request, str(exc))
    except Exception as exc:  # noqa: BLE001 — só o tipo no log: a mensagem pode trazer dado da conexão
        logger.error('Google Agenda: conectar falhou (%s)', exc.__class__.__name__)
        messages.error(request, 'Não foi possível iniciar a conexão com o Google.')
    return redirect('agenda:calendar')


@login_required
@never_cache
@require_GET
def retorno(request):
    recebido = request.GET
    request.META['QUERY_STRING'] = ''      # o código do Google não pode ficar no registro de páginas (core/rastro_middleware.py)
    if recebido.get('error'):
        messages.info(request, 'A conexão com o Google foi cancelada.')
        return redirect('agenda:calendar')
    try:
        google.concluir_autorizacao(request.user, recebido.get('code'), recebido.get('state'), _retorno(request))
        messages.success(request, 'Google Agenda conectado. Os seus compromissos já aparecem no calendário.')
    except google.GoogleErro as exc:
        messages.error(request, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error('Google Agenda: retorno falhou (%s)', exc.__class__.__name__)
        messages.error(request, 'Não foi possível concluir a conexão com o Google.')
    return redirect('agenda:calendar')


@login_required
@require_POST
def desconectar(request):
    if google.desconectar(request.user):
        messages.success(request, 'Google Agenda desconectado. Os compromissos do Google saíram do portal.')
    return redirect('agenda:calendar')


def _data(valor):
    d = datetime.fromisoformat(str(valor or '').replace('Z', '+00:00').replace(' ', '+'))
    return d if timezone.is_aware(d) else timezone.make_aware(d)


@login_required
@never_cache
@require_GET
def api_eventos(request):
    """Só os da própria pessoa: não aceita outro usuário."""
    try:
        ini, fim = _data(request.GET.get('start')), _data(request.GET.get('end'))
    except ValueError:
        return JsonResponse({'eventos': []})
    try:
        return JsonResponse({'eventos': google.eventos(request.user, ini, fim)})
    except google.GoogleNaoConectado as exc:
        return JsonResponse({'eventos': [], 'reconectar': True, 'aviso': str(exc)})
    except google.GoogleErro as exc:
        return JsonResponse({'eventos': [], 'aviso': str(exc)})


@login_required
@require_POST
def api_agendas(request):
    """Escolhe quais agendas da conta aparecem ({"ligadas": [ids]}) ou relê a lista ({"atualizar": true})."""
    try:
        dados = json.loads(request.body or '{}')
        if not isinstance(dados, dict):
            raise ValueError
    except ValueError:
        return JsonResponse({'ok': False, 'erro': 'Pedido inválido.'}, status=400)
    try:
        if dados.get('atualizar'):
            lista = google.atualizar_agendas(request.user)
        else:
            ligadas = dados.get('ligadas')
            lista = google.escolher_agendas(request.user, ligadas if isinstance(ligadas, list) else [])
    except google.GoogleErro as exc:
        return JsonResponse({'ok': False, 'erro': str(exc)}, status=400)
    return JsonResponse({'ok': True, 'agendas': lista or []})


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def config(request):
    """Só o SUPERADMIN: o Client ID e o segredo criados por ele no Google Cloud."""
    from .models import ConfigGoogleAgenda, ContaGoogleAgenda
    if not _superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN configura o Google Agenda.')
        return redirect('agenda:calendar')
    if request.method == 'POST':
        google.salvar_config(request.POST.get('client_id'), request.POST.get('client_secret'), request.user)
        messages.success(request, 'Configuração do Google Agenda salva.')
        return redirect('agenda:google_config')
    cfg = ConfigGoogleAgenda.objects.filter(pk=1).select_related('atualizado_por').first()
    return render(request, 'agenda/google_config.html', {
        'cfg': cfg, 'tem_segredo': bool(cfg and cfg.client_secret_cifrado), 'pronto': google.configurado(),
        'retorno': _retorno(request),
        'conectadas': ContaGoogleAgenda.objects.exclude(refresh_token_cifrado='', access_token_cifrado='').count()})
