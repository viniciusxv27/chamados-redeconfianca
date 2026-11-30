"""API do app — ponte do token do app para a sessão do portal (página do portal dentro do app, 30/11/2026).

- POST /portal/sessao/ só com token; caminho tem de ser interno ("/..."), nunca "//host", esquema ou "\\".
- GET /portal/entrar/<bilhete>/ loga a sessão do portal e redireciona; uso único; expira em 60 s;
  bilhete adulterado, token revogado ou usuário desativado = 400 sem login.
Cache em LocMem; tudo numa transação desfeita.
"""
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-psessao-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from api_mobile.models import TokenMobile  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

marcador = transaction.atomic()
marcador.__enter__()
try:
    setor = Sector.objects.create(name='ZZ Setor Portal Sessao')
    ana = User.objects.create_user(username='zzps.ana', email='zzps.ana@exemplo-teste.local', password='S3nha!teste',
                                   first_name='ZZPs', last_name='Ana', sector=setor, hierarchy='PADRAO')
    beto = User.objects.create_user(username='zzps.beto', email='zzps.beto@exemplo-teste.local', password='S3nha!teste',
                                    first_name='ZZPs', last_name='Beto', sector=setor, hierarchy='PADRAO')

    def entrar(u):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

    app = entrar(ana)

    def bilhete(caminho, cliente=app):
        r = cliente.post(f'{BASE}/portal/sessao/', {'caminho': caminho}, content_type='application/json')
        return r

    print('Pedir o link')
    t('sem token = 401/403', Client().post(f'{BASE}/portal/sessao/', {'caminho': '/'}, content_type='application/json').status_code in (401, 403))
    for ruim in ('https://outro.site/', '//outro.site/x', 'power-bi/', '/\\outro.site', 'javascript:alert(1)'):
        t(f'caminho recusado: {ruim}', bilhete(ruim).status_code == 400)
    r = bilhete('/power-bi/?x=1')
    t('caminho interno = 200 com url', r.status_code == 200 and '/api/mobile/v1/portal/entrar/' in r.json()['url'], r.content[:200])
    url = r.json()['url']
    caminho = url.split('testserver', 1)[1]

    print('Entrar com o link')
    web = Client()
    resp = web.get(caminho)
    t('redireciona para o caminho pedido', resp.status_code == 302 and resp['Location'] == '/power-bi/?x=1', (resp.status_code, resp.get('Location')))
    t('sessão do portal logada como a pessoa', str(web.session.get('_auth_user_id')) == str(ana.pk))
    t('segundo uso do mesmo link = 400', Client().get(caminho).status_code == 400)

    adulterado = caminho[:-3] + ('aaa' if not caminho.endswith('aaa/') else 'bbb') + '/'
    t('bilhete adulterado = 400', Client().get(adulterado).status_code == 400)

    c2 = bilhete('/').json()['url'].split('testserver', 1)[1]
    with mock.patch('django.core.signing.time.time', return_value=__import__('time').time() + 120):
        t('link vencido (aberto 2 min depois) = 400', Client().get(c2).status_code == 400)

    c3 = bilhete('/').json()['url'].split('testserver', 1)[1]
    TokenMobile.objects.filter(user=ana).update(revogado_em=django.utils.timezone.now())
    w3 = Client()
    t('token revogado depois do link = 400', w3.get(c3).status_code == 400)
    t('...e não loga', w3.session.get('_auth_user_id') is None)

    app_b = entrar(beto)
    c4 = bilhete('/', app_b).json()['url'].split('testserver', 1)[1]
    User.objects.filter(pk=beto.pk).update(is_active=False)
    t('usuário desativado = 400', Client().get(c4).status_code == 400)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
