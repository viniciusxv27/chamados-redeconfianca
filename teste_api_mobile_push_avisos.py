"""Push no app para os avisos do portal que NÃO viram linha no sino (api_mobile/push.py).

- comunicado para grupo/pessoas (destinatários entram no M2M depois do post_save);
- disparo do painel do OneSignal (só ia para os navegadores);
- avisar_pessoas / avisar_todos: preferências, sem duplicar quem já tem no sino, trava de teste.

Banco descartável (sqlite, schema direto dos models), como teste_api_mobile_push.py. Nada sai
para a rede: requests.post (Expo) é dublê, web push e OneSignal também.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-push-avisos-'))
(PASTA / 'zz_push_avisos_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403

DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3',
                          'NAME': r'{PASTA}/banco.sqlite3'}}}}


class SemMigrations:
    def __contains__(self, item):
        return True

    def __getitem__(self, item):
        return None


MIGRATION_MODULES = SemMigrations()

USE_S3 = False
MEDIA_ROOT = r'{PASTA}/media'
MEDIA_URL = '/media/'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ONESIGNAL_APP_ID = ''
ONESIGNAL_REST_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{n: {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-push-avisos-' + n}}
          for n in CACHES}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_push_avisos_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import DatabaseError, transaction  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from api_mobile import push  # noqa: E402
from api_mobile.models import PushMobile, TokenMobile  # noqa: E402
from core.models import Notification, NotificationMixin  # noqa: E402
from notifications.models import NotificationPreference, PushNotification, UserNotification  # noqa: E402
from notifications.services import notification_service  # noqa: E402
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


class RespostaExpo:
    """Resposta do Expo: um ticket por mensagem, na ordem."""

    def __init__(self, tickets, status_code=200):
        self.status_code = status_code
        self._tickets = tickets

    def json(self):
        return {'data': self._tickets}


chamadas = []
mortos = set()  # tokens que o Expo diz não existir mais


def expo_falso(url, json=None, headers=None, timeout=None):
    chamadas.append({'url': url, 'mensagens': json, 'headers': headers, 'timeout': timeout})
    tickets = []
    for m in json:
        if m['to'] in mortos:
            tickets.append({'status': 'error', 'message': 'not registered',
                            'details': {'error': 'DeviceNotRegistered', 'expoPushToken': m['to']}})
        else:
            tickets.append({'status': 'ok', 'id': 'zz-ticket'})
    return RespostaExpo(tickets)


def mensagens():
    return [m for c in chamadas for m in c['mensagens']]


def tok(n):
    return f'ExponentPushToken[zzTokenDeTeste{n:04d}xx]'


# Nenhum envio externo, mesmo que algo escape: web push, OneSignal e o próprio requests.
dubles = [
    mock.patch('requests.post', side_effect=expo_falso),
    mock.patch('notifications.push_utils.webpush', side_effect=AssertionError('web push não pode sair')),
    mock.patch('api_mobile.push._script_de_teste', return_value=False),
]
for d in dubles:
    d.start()
push.EM_SEGUNDO_PLANO = False

setor = Sector.objects.create(name='ZZ Setor Push')


def novo(apelido, **kw):
    return User.objects.create_user(
        username=f'zzpush.{apelido}', email=f'zzpush.{apelido}@exemplo-teste.local', password='S3nha!teste',
        first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=setor, hierarchy='PADRAO', **kw)


ana, beto, caio = novo('ana'), novo('beto'), novo('caio')


def entrar(user):
    c = Client()
    r = c.post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste', 'plataforma': 'android',
                                        'dispositivo': 'ZZ Pixel'}, content_type='application/json')
    token = r.json()['token']
    return Client(HTTP_AUTHORIZATION=f'Bearer {token}'), token


def registrar(cliente, token_expo):
    return cliente.post(f'{BASE}/push/registrar/', {'token': token_expo, 'plataforma': 'android'},
                        content_type='application/json')


from communications.models import Communication  # noqa: E402

dubles.append(mock.patch('notifications.services.NotificationService._send_onesignal',
                         side_effect=AssertionError('OneSignal não pode sair')))
dubles[-1].start()

dani = novo('dani')
sa = novo('sa')
sa.hierarchy = 'SUPERADMIN'
sa.save()

ca, _ = entrar(ana)
registrar(ca, tok(1))
cb, _ = entrar(beto)
registrar(cb, tok(2))
cd, _ = entrar(dani)
registrar(cd, tok(4))
# caio não entrou pelo app; sa (SUPERADMIN) também não.


def comunicado(titulo, para_todos=False, autor=None):
    c = Communication(title=titulo, message='<p>' + 'Texto do comunicado ' * 12 + '</p>',
                      sender=autor or beto, send_to_all=para_todos)
    c.save(skip_webhooks=True)  # sem webhook/WhatsApp do model
    return c


def para(user_tok):
    return [m for m in mensagens() if m['to'] == user_tok]


print('== COMUNICADO PARA PESSOAS/GRUPO ==')
chamadas.clear()
c1 = comunicado('ZZ Comunicado do grupo')
t('ao criar (sem destinatários ainda) ninguém recebe nada', chamadas == [], mensagens())
c1.recipients.add(ana, caio, beto)
link1 = f'/communications/{c1.pk}/'
m = para(tok(1))
t('destinatário com app recebe o push do comunicado', len(m) == 1, mensagens())
m = m[0] if m else {}
t('mesmo título e link do aviso do sino', m.get('title') == '📢 Novo Comunicado: ZZ Comunicado do grupo'
  and m.get('data') == {'url': link1, 'id': None}, m)
t('corpo sem HTML e curto', m.get('body', '').startswith('Texto do comunicado') and '<' not in m.get('body', '')
  and len(m.get('body', '')) <= 240, m.get('body'))
t('quem escreveu (beto) não recebe', para(tok(2)) == [], mensagens())
t('um POST só para o lote', len(chamadas) == 1, chamadas)

chamadas.clear()
c1.recipients.set([ana, caio, dani])
t('editar e incluir alguém: só a pessoa nova recebe', [m['to'] for m in mensagens()] == [tok(4)], mensagens())

chamadas.clear()
c2 = comunicado('ZZ Comunicado reverso')
dani.received_communications.add(c2)
t('incluir pelo lado da pessoa (user.received_communications.add) também avisa',
  [(m['to'], m['data']['url']) for m in mensagens()] == [(tok(4), f'/communications/{c2.pk}/')], mensagens())

chamadas.clear()
c_velho = comunicado('ZZ Comunicado vencido')
Communication.objects.filter(pk=c_velho.pk).update(active_until=timezone.now() - timezone.timedelta(days=1))
c_velho.refresh_from_db()
c_velho.recipients.add(ana)
t('comunicado já vencido: incluir alguém não avisa', chamadas == [], mensagens())

print('\n== SEM DUPLICAR ==')
chamadas.clear()
c3 = comunicado('ZZ Comunicado para todos', para_todos=True)
pelo_sino = len(para(tok(1)))
c3.recipients.add(ana)
t('"para todos": o push sai pelo sino (post_save) e o M2M não repete',
  pelo_sino == 1 and len(para(tok(1))) == 1, mensagens())

chamadas.clear()
c4 = comunicado('ZZ Comunicado já no sino')
NotificationMixin.create_notification(ana, 'ZZ já no sino', 'x', 'COMMUNICATION', related_url=f'/communications/{c4.pk}/')
chamadas.clear()
c4.recipients.add(ana, dani)
t('quem já tem o aviso com o mesmo link no sino não recebe de novo',
  [m['to'] for m in mensagens()] == [tok(4)], mensagens())

print('\n== PREFERÊNCIAS ==')
pref = NotificationPreference.objects.create(user=ana, communication_new=False)
chamadas.clear()
c5 = comunicado('ZZ Comunicado preferência')
c5.recipients.add(ana, dani)
t('comunicado desligado nas preferências: não recebe', [m['to'] for m in mensagens()] == [tok(4)], mensagens())
pref.communication_new, pref.push_enabled = True, False
pref.save()
chamadas.clear()
push.avisar_pessoas([ana.pk, dani.pk], 'ZZ aviso', 'x', link='/quiz/')
t('push desligado: avisar_pessoas não manda para ela', [m['to'] for m in mensagens()] == [tok(4)], mensagens())
pref.delete()

print('\n== AVISAR TODOS / PAINEL DO ONESIGNAL ==')
chamadas.clear()
push.avisar_todos('ZZ Aviso geral', 'Leia o aviso', link='/communications/')
t('avisar_todos: uma mensagem por aparelho de quem entrou pelo app',
  sorted(m['to'] for m in mensagens()) == sorted([tok(1), tok(2), tok(4)])
  and all(m['data'] == {'url': '/communications/', 'id': None} for m in mensagens()), mensagens())

web = Client()
web.force_login(sa)
resposta_os = {'success': True, 'notification_id': 'zz-os', 'recipients': 3}
with mock.patch('notifications.onesignal_service.OneSignalService.send_notification', return_value=resposta_os) as os_:
    chamadas.clear()
    r = web.post('/notifications/onesignal/send/', data='{"title": "ZZ Broadcast", "message": "Para todos", '
                 '"url": "/prizes/"}', content_type='application/json')
    t('painel do OneSignal responde igual (web sem mudança)', r.status_code == 200 and r.json().get('success')
      and os_.call_count == 1, r.content[:200])
    t('e o mesmo aviso chega no app de todos', sorted(m['to'] for m in mensagens()) == sorted([tok(1), tok(2), tok(4)])
      and all(m['title'] == 'ZZ Broadcast' and m['data']['url'] == '/prizes/' for m in mensagens()), mensagens())
    chamadas.clear()
    r = web.post('/notifications/onesignal/send/', data='{"title": "ZZ Seg", "message": "x", "segment": "Lojas SP"}',
                 content_type='application/json')
    t('segmento próprio do OneSignal: o app fica de fora', r.status_code == 200 and chamadas == [], mensagens())
with mock.patch('notifications.onesignal_service.OneSignalService.send_notification',
                return_value={'success': False, 'error': 'zz'}):
    chamadas.clear()
    r = web.post('/notifications/onesignal/send/', data='{"title": "ZZ Falhou", "message": "x"}',
                 content_type='application/json')
    t('OneSignal recusou: o app também não recebe', r.status_code == 400 and chamadas == [], r.content[:200])

print('\n== TRAVAS ==')
chamadas.clear()
with mock.patch('api_mobile.push._script_de_teste', return_value=True):
    push.avisar_pessoas([ana.pk], 'ZZ trava', 'x')
    push.avisar_todos('ZZ trava', 'x')
t('script de teste (teste_*.py): nada sai', chamadas == [])
chamadas.clear()
from django.db import transaction as tx  # noqa: E402
with tx.atomic():
    push.avisar_pessoas([ana.pk], 'ZZ desfeito', 'x')
    tx.set_rollback(True)
t('desfeito (rollback): nada sai', chamadas == [])
chamadas.clear()
with mock.patch('api_mobile.push.enviar_agora', side_effect=DatabaseError('relation does not exist')):
    push.avisar_pessoas([ana.pk], 'ZZ banco', 'x')
t('erro de banco no envio não derruba quem avisou', True)
push.avisar_pessoas([], 'ZZ vazio', 'x')
push.avisar_pessoas(None, 'ZZ vazio', 'x')
t('lista vazia: nada sai', chamadas == [])

for d in dubles:
    d.stop()

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
