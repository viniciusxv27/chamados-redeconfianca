"""Impulso: a evolução do feedback recomeça do zero em janeiro/2027.

Pedido (28/12/2026): "A partir do Mes de Janeiro Zere o Feedback para a questão de evolução, de todos devem contar do
zero novamente pois a 'regua esta muito alta'".

O que se zera é a comparação: o feedback com data de janeiro/2027 em diante só se compara com outro de janeiro em
diante. Nada é apagado, e os meses até dezembro/2026 continuam com a mesma conta. Banco descartável (sqlite).
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fbzero-'))
(PASTA / 'zz_fbzero_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbzero'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbzero-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fbzero_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, timedelta  # noqa: E402

import requests  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402



def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


for nome in ('get', 'post', 'put', 'patch', 'delete', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()
mock.patch.object(requests.Session, 'request', sem_rede).start()

User = get_user_model()
ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


from datetime import datetime  # noqa: E402

from feedback import ai  # noqa: E402
from feedback.models import Feedback  # noqa: E402
from impulso import scoring  # noqa: E402

gestor = User.objects.create_user(username='zz.g', email='zz.g@exemplo-teste.local', password='x', first_name='Gil',
                                  last_name='Zz', hierarchy='SUPERADMIN', is_superuser=True)


def pessoa(login):
    return User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='x',
                                    first_name=login, last_name='Zz')


def feedback(quem, nota, dia, criado=None):
    fb = Feedback.objects.create(evaluator=gestor, evaluatee=quem, data=dia, **{c: nota for c, _ in Feedback.SCALE_FIELDS})
    quando = timezone.make_aware(datetime.combine(criado or dia, datetime.min.time().replace(hour=10)))
    Feedback.objects.filter(pk=fb.pk).update(created_at=quando)
    return Feedback.objects.get(pk=fb.pk)


def pontos(quem, ano, mes):
    return scoring._nota_feedback(quem, date(ano, mes, 1), date(ano, mes, 28))[0]


ana, bia, caio = pessoa('zz.ana'), pessoa('zz.bia'), pessoa('zz.caio')
from communications.models import CommunicationGroup  # noqa: E402

ana.communication_groups.add(CommunicationGroup.objects.create(name='ESCRITÓRIO (ADM)', created_by=gestor))
nov = feedback(ana, 8, date(2026, 11, 10))
dez = feedback(ana, 7, date(2026, 12, 10))
jan = feedback(ana, 6, date(2027, 1, 12))
fev = feedback(ana, 7, date(2027, 2, 10))
mar = feedback(ana, 7, date(2027, 3, 10))
av = scoring.avaliar_feedback

print('== ATÉ DEZEMBRO, A MESMA CONTA ==')
t('dezembro continua comparado com novembro', av(dez)['anterior'] == 80.0 and not av(dez)['atingiu'], av(dez))
print('== JANEIRO COMEÇA DO ZERO ==')
t('o primeiro de janeiro não olha para dezembro', av(jan)['anterior'] is None and av(jan)['primeiro'], av(jan))
t('e garante os pontos', av(jan)['atingiu'] and pontos(ana, 2027, 1) == scoring.pt('feedback', ana))
t('o motivo diz de quando é a contagem', av(jan)['motivo'] == 'primeiro feedback desde janeiro/2027', av(jan)['motivo'])
t('fevereiro se compara com janeiro, não com a régua antiga', av(fev)['anterior'] == 60.0 and av(fev)['evoluiu'], av(fev))
t('março igual a fevereiro não é evolução', av(mar)['anterior'] == 70.0 and not av(mar)['atingiu'], av(mar))
print('== DATA DO FEEDBACK, E NÃO O DIA DO LANÇAMENTO ==')
b_nov = feedback(bia, 9, date(2026, 11, 5))
b_jan = feedback(bia, 5, date(2027, 1, 4))
b_dez = feedback(bia, 8, date(2026, 12, 30), criado=date(2027, 1, 8))
t('o de dezembro lançado em janeiro ainda se compara com novembro', av(b_dez)['anterior'] == 90.0, av(b_dez))
t('e não vira régua para quem já é de janeiro', av(feedback(bia, 6, date(2027, 2, 3)))['anterior'] == 50.0)
print('== TELAS ==')
todos = list(Feedback.objects.all())
lote = scoring.notas_anteriores(todos)
t('a lista e a pontuação dão a mesma conta', all(lote[f.pk] == scoring._nota_anterior(f) for f in todos), lote)
t('página do feedback: janeiro sem anterior, fevereiro com', jan.previous_feedback() is None and jan.evolution_delta() is None
  and fev.previous_feedback() == jan and dez.previous_feedback() == nov)
t('a IA não recebe a nota de dezembro no de janeiro', 'média 7' not in ai._build_prompt(jan) and 'Feedback anterior em' not in ai._build_prompt(jan))
novo = Feedback(evaluator=gestor, evaluatee=caio, data=timezone.now(), created_at=timezone.now())
t('data ainda como data e hora não quebra', novo.previous_feedback() is None)
c = Client()
c.force_login(gestor)
x = c.get('/impulso/feedbacks/').content.decode()
t('a tela avisa do recomeço', 'recomeça do zero em janeiro/2027' in x and 'primeiro feedback desde janeiro/2027' in x)
x = c.get(f'/feedback/{jan.pk}/').content.decode()
t('a página do feedback explica por que não há anterior', 'Evolução zerada em janeiro/2027' in x)
c = Client()
c.force_login(ana)
t('a pessoa também lê o motivo', 'primeiro feedback desde janeiro/2027' in c.get('/impulso/feedbacks/').content.decode())
t('nada foi apagado', Feedback.objects.filter(evaluatee=ana).count() == 5)

print(f'\n{ok} ok, {fail} falhas')
sys.exit(1 if fail else 0)
