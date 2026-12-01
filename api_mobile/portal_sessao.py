"""Portal por dentro do app (WebView) — a ponte do token do app para a sessão do portal.

O app fala com a API por token (sem cookie). Para mostrar uma página do portal dentro do
app (painel do Power BI, vídeo ao vivo das câmeras, qualquer tela que ainda não é nativa),
a WebView precisa estar logada no portal. Fluxo:

1. ``POST portal/sessao/`` (com o token do app) devolve um link de entrada de uso único,
   válido por 60 s, com o caminho do portal a abrir;
2. a WebView abre esse link: ``GET portal/entrar/<bilhete>/`` confere a assinatura, o prazo,
   que o token do app ainda vale e que o bilhete não foi usado; faz o login da sessão do
   portal para aquela pessoa e redireciona para o caminho pedido.

Só caminho do próprio portal (começa com "/", sem "//" e sem esquema): o bilhete nunca
manda para fora. Os bloqueios e permissões continuam os da página web (middlewares e views).
"""
import secrets

from django.contrib.auth import get_user_model, login
from django.core import signing
from django.core.cache import cache
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.urls import path, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.middleware import log_action

from . import dados
from .autenticacao import TokenMobileAuthentication
from .models import TokenMobile

SAL = 'api_mobile.portal_sessao'
VALIDADE = 60  # segundos


def caminho_seguro(caminho):
    """Só caminho interno do portal: "/algo", nunca "//host", esquema ou barra invertida."""
    caminho = (caminho or '/').strip()
    if not caminho.startswith('/') or caminho.startswith('//') or '\\' in caminho:
        return None
    if not url_has_allowed_host_and_scheme(caminho, allowed_hosts=None):
        return None
    return caminho


@api_view(['POST'])
@authentication_classes([TokenMobileAuthentication])
@permission_classes([IsAuthenticated])
def sessao(request):
    caminho = caminho_seguro(request.data.get('caminho'))
    if caminho is None:
        return Response({'detail': 'Caminho inválido.'}, status=400)
    bilhete = signing.dumps({'u': request.user.pk, 't': request.auth.pk, 'n': secrets.token_urlsafe(12),
                             'c': caminho}, salt=SAL, compress=True)
    # dados.absoluta: atrás do proxy HTTPS o Django enxerga http; link http na WebView do Android
    # (sem tráfego em texto claro) dava net::ERR_CLEARTEXT_NOT_PERMITTED.
    url = dados.absoluta(request, reverse('api_mobile:portal_entrar', args=[bilhete]))
    return Response({'url': url, 'validade': VALIDADE})


def entrar(request, bilhete):
    try:
        info = signing.loads(bilhete, salt=SAL, max_age=VALIDADE)
    except signing.BadSignature:  # inclui SignatureExpired
        return HttpResponseBadRequest('Link expirado. Volte ao app e abra de novo.')
    caminho = caminho_seguro(info.get('c'))
    if caminho is None:
        return HttpResponseBadRequest('Caminho inválido.')
    # Uso único: o primeiro que gravar a marca leva; quem repetir o link toma 400.
    if not cache.add(f'portal_sessao:{info["n"]}', 1, VALIDADE * 2):
        return HttpResponseBadRequest('Link já usado. Volte ao app e abra de novo.')
    token = TokenMobile.objects.filter(pk=info.get('t'), user_id=info.get('u'), revogado_em__isnull=True).first()
    user = get_user_model().objects.filter(pk=info.get('u'), is_active=True).first()
    if token is None or user is None:
        return HttpResponseBadRequest('Sessão do app encerrada. Entre de novo no app.')
    if not (request.user.is_authenticated and request.user.pk == user.pk):
        login(request, user, backend='django.contrib.auth.backends.ModelBackend')
        try:
            log_action(user, 'LOGIN', 'Entrou no portal pelo app (tela interna)', request)
        except Exception:  # noqa: BLE001 - registro é acessório
            pass
    return HttpResponseRedirect(caminho)


urlpatterns = [
    path('sessao/', sessao, name='portal_sessao'),
    path('entrar/<str:bilhete>/', entrar, name='portal_entrar'),
]
