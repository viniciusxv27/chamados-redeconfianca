"""API do app — Busca global (30/11/2026): /n/busca/ = core.busca.busca_global do portal com o token.

Chamados só os visíveis, comunicados só os que chegam à pessoa, Pessoas só para quem gerencia
usuários; termo curto devolve vazio; rota nativa para Facilitador e Pessoas. Transação desfeita.
"""
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-busca-{n}'} for n in _cfg.CACHES}
_cfg.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.urls import clear_url_caches, include, path  # noqa: E402

import api_mobile.urls as _urls  # noqa: E402

if not any(getattr(p.pattern, '_route', '') == 'n/' for p in _urls.urlpatterns):
    _urls.urlpatterns.append(path('n/', include('api_mobile.nucleo_rotas')))
    clear_url_caches()

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from communications.models import Communication  # noqa: E402
from notifications.services import NotificationService  # noqa: E402
from tickets.models import Category, Ticket  # noqa: E402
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
    caches[nome].clear()

saidas = [mock.patch('api_mobile.push._enfileirar'), mock.patch('tickets.models.Webhook.trigger'),
          mock.patch('requests.sessions.Session.request')]
for m in ('send_notification', 'notify_ticket_created', 'notify_communication_created'):
    saidas.append(mock.patch.object(NotificationService, m, return_value={}))
marcador = transaction.atomic()
marcador.__enter__()
try:
    for s in saidas:
        s.start()
    s1 = Sector.objects.create(name='ZZ Busca A')
    s2 = Sector.objects.create(name='ZZ Busca B')
    cat = Category.objects.create(sector=s2, name='ZZ Busca Cat')

    def novo(apelido, setor, h='PADRAO'):
        return User.objects.create_user(username=f'zzbus.{apelido}', email=f'zzbus.{apelido}@exemplo-teste.local',
                                        password='S3nha!teste', first_name=f'ZZBus{apelido.title()}', last_name='Xqwz',
                                        sector=setor, hierarchy=h)

    ana, beto, chefe = novo('ana', s1), novo('beto', s1), novo('chefe', s1, 'SUPERADMIN')
    tk = Ticket.objects.create(title='ZZBUSCAXQ impressora', description='x', sector=s2, category=cat, created_by=ana)
    c = Communication.objects.create(title='ZZBUSCAXQ aviso', message='oi', sender=chefe)
    c.recipients.add(ana)

    def entrar(u):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste'}, content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

    ca, cb, cchefe = entrar(ana), entrar(beto), entrar(chefe)
    j = ca.get(f'{BASE}/n/busca/', {'q': 'ZZBUSCAXQ'}).json()
    g = {x['titulo']: x for x in j['grupos']}
    t('ana acha o chamado dela e o comunicado que recebeu', any(i['url'] == f'/tickets/{tk.pk}/' for i in g.get('Chamados', {}).get('itens', []))
      and any(i['url'] == f'/communications/{c.pk}/' for i in g.get('Comunicados', {}).get('itens', [])), j)
    t('ícone do app por grupo', g['Chamados']['icone'] == 'ticket-outline')
    t('ana (PADRÃO) não busca pessoas', 'Pessoas' not in g)
    jb = cb.get(f'{BASE}/n/busca/', {'q': 'ZZBUSCAXQ'}).json()
    t('beto não vê o chamado nem o comunicado alheios', jb['grupos'] == [], jb)
    t('por número do chamado', any(i['url'] == f'/tickets/{tk.pk}/' for gg in ca.get(f'{BASE}/n/busca/', {'q': f'#{tk.pk}'}).json()['grupos'] for i in gg['itens']))
    jc = cchefe.get(f'{BASE}/n/busca/', {'q': 'ZZBusBeto Xqwz'}).json()
    pessoas = next((x for x in jc['grupos'] if x['titulo'] == 'Pessoas'), {'itens': []})['itens']
    t('SUPERADMIN acha pessoas, com a tela nativa', any(i['rota_app'] == f'/modulo/usuarios/{beto.pk}' for i in pessoas), jc)
    t('termo curto: vazio', ca.get(f'{BASE}/n/busca/', {'q': 'Z'}).json() == {'grupos': []})
    t('sem token: 401/403', Client().get(f'{BASE}/n/busca/', {'q': 'ZZ'}).status_code in (401, 403))
finally:
    for s in saidas:
        s.stop()
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
