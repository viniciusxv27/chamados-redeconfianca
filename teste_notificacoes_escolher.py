import os
import re
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-nesc-'))
(PASTA / 'zz_nesc_settings.py').write_text(f"""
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
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-nesc1'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-nesc-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_nesc_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from django.urls import reverse  # noqa: E402

from api_mobile import push  # noqa: E402
from core.models import Notification  # noqa: E402
from notifications import silenciar  # noqa: E402
from notifications.models import AvisoSilenciado, NotificationCategory, PushNotification, UserNotification  # noqa: E402
from notifications.services import NotificationService  # noqa: E402
from users.models import Sector, User  # noqa: E402

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


mock.patch('requests.sessions.Session.request', side_effect=sem_rede).start()
mock.patch('requests.post', side_effect=sem_rede).start()
enviados = []
mock.patch.object(push, '_enfileirar', side_effect=lambda itens: enviados.extend(itens)).start()

loja = Sector.objects.create(name='Loja Teste Avisos')
ana = User.objects.create_user(username='ana', email='ana@x.com', password='x', first_name='Ana', last_name='Teste',
                               hierarchy='PADRAO', sector=loja)
bia = User.objects.create_user(username='bia', email='bia@x.com', password='x', first_name='Bia', last_name='Teste',
                               hierarchy='PADRAO', sector=loja)
cat = NotificationCategory.objects.create(name='Chamados')


def aviso(titulo, tipo='TICKET'):
    return PushNotification.objects.create(title=titulo, message='m', notification_type=tipo, category=cat,
                                           created_by=ana)


print('== O TIPO PELO TÍTULO ==')
casos = {'Chamado #123 - Fechado': 'Chamado - Fechado', 'Novo Chamado #9': 'Novo Chamado',
         '🎫 Chamado Atribuído': 'Chamado Atribuído', 'Escala fora do modelo: ANA': 'Escala fora do modelo',
         'Divergência de caixa — Loja X': 'Divergência de caixa', 'Pedido de acesso SOL-45': 'Pedido de acesso',
         'Renova RN-12': 'Renova', 'Meta avaliada': 'Meta avaliada'}
for titulo, esperado in casos.items():
    t(f'"{titulo}" é do tipo "{esperado}"', silenciar.tipo_do_titulo(titulo)[1] == esperado, silenciar.tipo_do_titulo(titulo))
t('o mesmo tipo com outro número tem a mesma chave',
  silenciar.tipo_do_titulo('Chamado #1 - Fechado')[0] == silenciar.tipo_do_titulo('Chamado #999 - Fechado')[0])
t('o rótulo dá a mesma chave do título (a tela manda o rótulo)',
  silenciar.tipo_do_titulo('Chamado - Fechado')[0] == silenciar.tipo_do_titulo('Chamado #7 - Fechado')[0])

print('== HISTÓRICO: O QUE ELA JÁ RECEBE ==')
for i in range(3):
    UserNotification.objects.create(notification=aviso(f'Chamado #{i} - Fechado'), user=ana)
UserNotification.objects.create(notification=aviso('Novo Chamado #50'), user=ana)
Notification.objects.create(user=ana, title='Meta avaliada', message='m', notification_type='SYSTEM')
Notification.objects.create(user=ana, title='Novo Chamado #51', message='m', notification_type='TICKET')
Notification.objects.create(user=bia, title='Só da Bia', message='m', notification_type='SYSTEM')
tipos = {x['rotulo']: x for x in silenciar.tipos_recebidos(ana)}
t('junta os dois sinos por tipo', tipos.get('Chamado - Fechado', {}).get('total') == 3
  and tipos.get('Novo Chamado', {}).get('total') == 2 and tipos.get('Meta avaliada', {}).get('total') == 1, tipos)
t('não traz o que é de outra pessoa', 'Só da Bia' not in tipos)
t('os mais frequentes primeiro', list(tipos)[0] == 'Chamado - Fechado')
t('tudo começa ligado', all(x['receber'] for x in tipos.values()))

print('== A TELA ==')
c = Client()
t('sem login não entra', c.get(reverse('notifications:escolher')).status_code == 302)
c.force_login(ana)
pagina = c.get(reverse('notifications:user_notifications')).content.decode()
t('/notifications/my/ tem o botão "Escolher notificações"', 'data-escolher' in pagina and 'Escolher notificações' in pagina)
t('cada notificação tem o atalho para não receber mais o tipo', 'data-silenciar="Chamado - Fechado"' in pagina)
r = c.get(reverse('notifications:escolher'))
html = r.content.decode()
t('a janela lista os tipos que ela já recebeu', r.status_code == 200 and 'Chamado - Fechado' in html
  and 'Meta avaliada' in html and 'Só da Bia' not in html)
t('com quantas recebeu', '3 recebidas' in html)

print('== DESLIGAR ==')
r = c.post(reverse('notifications:escolher'), {'rotulo': 'Chamado - Fechado', 'receber': '0'})
t('desliga o tipo', r.status_code == 200 and r.json()['ok'] and r.json()['receber'] is False
  and AvisoSilenciado.objects.filter(user=ana, chave='chamado - fechado').exists(), r.content[:200])
r = c.post(reverse('notifications:escolher'), {'rotulo': 'Chamado #77 - Fechado', 'receber': '0'})
t('desligar de novo (pelo título com número) não duplica', AvisoSilenciado.objects.filter(user=ana).count() == 1)
t('rótulo vazio é recusado', c.post(reverse('notifications:escolher'), {'rotulo': ' ', 'receber': '0'}).status_code == 400)

enviados.clear()
antes = UserNotification.objects.filter(user=ana).count()
UserNotification.objects.create(notification=aviso('Chamado #500 - Fechado'), user=ana)
t('sino novo (create): o tipo desligado não chega para ela', UserNotification.objects.filter(user=ana).count() == antes)
UserNotification.objects.create(notification=aviso('Chamado #501 - Fechado'), user=bia)
t('... e chega para quem não desligou', UserNotification.objects.filter(user=bia, notification__title='Chamado #501 - Fechado').exists())
a = aviso('Chamado #502 - Fechado')
UserNotification.objects.bulk_create([UserNotification(notification=a, user=ana), UserNotification(notification=a, user=bia)])
t('sino novo (bulk_create): só a Bia recebe', list(UserNotification.objects.filter(notification=a).values_list('user_id', flat=True)) == [bia.id])
Notification.objects.create(user=ana, title='Chamado #503 - Fechado', message='m', notification_type='TICKET')
Notification.objects.bulk_create([Notification(user=ana, title='Chamado #504 - Fechado', message='m', notification_type='TICKET'),
                                  Notification(user=bia, title='Chamado #504 - Fechado', message='m', notification_type='TICKET')])
t('sino antigo (create e bulk_create): não chega para ela',
  not Notification.objects.filter(user=ana, title__in=['Chamado #503 - Fechado', 'Chamado #504 - Fechado']).exists()
  and Notification.objects.filter(user=bia, title='Chamado #504 - Fechado').exists())
t('o celular dela não recebe push do tipo desligado', not any(i['user_id'] == ana.id for i in enviados)
  and any(i['user_id'] == bia.id for i in enviados), enviados)
UserNotification.objects.create(notification=aviso('Novo Chamado #600'), user=ana)
t('outro tipo continua chegando', UserNotification.objects.filter(user=ana, notification__title='Novo Chamado #600').exists())

res = NotificationService().send_notification(recipients=[ana, bia], title='Chamado #700 - Fechado', message='m',
                                              notification_type='ticket_status_changed')
t('envio unificado: tira ela de todos os canais', not UserNotification.objects.filter(
    user=ana, notification__title='Chamado #700 - Fechado').exists() and UserNotification.objects.filter(
    user=bia, notification__title='Chamado #700 - Fechado').exists(), res)
enviados.clear()
push.avisar_pessoas([ana.id, bia.id], 'Chamado #701 - Fechado', 'm')
t('push sem linha no sino: tira ela', [i['user_id'] for i in enviados] == [bia.id], enviados)

html = c.get(reverse('notifications:escolher')).content.decode()
t('na janela o tipo aparece desligado', re.search(r'class="nt-esc-linha off"[^>]*data-rotulo="Chamado - Fechado"', html) is not None)
t('e conta quantos estão desligados', '1 tipo desligado' in html)

print('== RELIGAR ==')
r = c.post(reverse('notifications:escolher'), {'rotulo': 'Chamado - Fechado', 'receber': '1'})
t('religa', r.status_code == 200 and r.json()['receber'] is True and not AvisoSilenciado.objects.filter(user=ana).exists())
UserNotification.objects.create(notification=aviso('Chamado #800 - Fechado'), user=ana)
t('o tipo volta a chegar na hora', UserNotification.objects.filter(user=ana, notification__title='Chamado #800 - Fechado').exists())

print('== CUSTO ==')
c.post(reverse('notifications:escolher'), {'rotulo': 'Meta avaliada', 'receber': '0'})
silenciar.usuarios_com_silencio()
with CaptureQueriesContext(connection) as q:
    Notification.objects.create(user=bia, title='Meta avaliada', message='m', notification_type='SYSTEM')
t('quem não desligou nada não paga consulta a mais', len(q.captured_queries) == 1, [x['sql'][:80] for x in q.captured_queries])
t('o desligado de uma pessoa não vale para a outra', Notification.objects.filter(user=bia, title='Meta avaliada').exists())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
