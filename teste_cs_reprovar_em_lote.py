"""/users/manage/cs-transactions/: reprovar em lote (21/12/2026).

Pedido: "em /users/manage/cs-transactions/ * Permita reprovar em lote tambem".

Cobre:
- a barra da seleção tem "Reprovar selecionadas" ao lado de "Aprovar selecionadas";
- o modal de reprovação serve para várias (um motivo para todas) e o JS manda cada uma para /reject/;
- reprovar várias com o mesmo motivo: todas ficam REJECTED com o motivo, sem mexer no saldo;
- a própria solicitação continua não podendo ser reprovada por quem a criou (no lote também).

Banco sqlite descartável.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-csrep-'))
(PASTA / 'zz_csrep_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fav'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-csrep-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_csrep_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from decimal import Decimal

from django.contrib.auth import get_user_model

from prizes.models import CSTransaction

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


sa = User.objects.create_user(username='zz.sa', email='zz.sa@exemplo-teste.local', password='S3nha!teste',
                              first_name='Zz', last_name='Aprovador', hierarchy='SUPERADMIN')
criador = User.objects.create_user(username='zz.criador', email='zz.cri@exemplo-teste.local', password='S3nha!teste',
                                   first_name='Zz', last_name='Criador', hierarchy='SUPERADMIN')
pessoas = [User.objects.create_user(username=f'zz.p{i}', email=f'zz.p{i}@exemplo-teste.local', password='x',
                                    first_name='Zz', last_name=f'Pessoa {i}') for i in range(3)]
txs = [CSTransaction.objects.create(user=p, amount=Decimal('10.00') * (i + 1), transaction_type='CREDIT',
                                    description=f'ZZ bônus {i}', status='PENDING', created_by=criador)
       for i, p in enumerate(pessoas)]
propria = CSTransaction.objects.create(user=pessoas[0], amount=Decimal('5.00'), transaction_type='CREDIT',
                                       description='ZZ própria', status='PENDING', created_by=sa)

c = Client()
c.force_login(sa)

print('== 1 · a tela ==')
r = c.get('/users/manage/cs-transactions/')
html = r.content.decode()
t('a tela abre', r.status_code == 200, r.status_code)
t('a barra da seleção tem "Reprovar selecionadas"', 'id="bulk-reject"' in html and 'Reprovar selecionadas' in html)
t('continua com "Aprovar selecionadas"', 'id="bulk-approve"' in html)
t('o modal sabe reprovar várias', 'rejectingIds' in html, '')

print('== 2 · reprovar várias com o mesmo motivo ==')
saldos = [p.balance_cs for p in pessoas]
respostas = [c.post(f'/users/manage/cs-transactions/{tx.id}/reject/', {'reason': 'ZZ fora da campanha'}) for tx in txs[:2]]
t('as duas respondem sucesso', all(x.status_code == 200 and x.json().get('success') for x in respostas),
  [x.content[:120] for x in respostas])
for tx in txs:
    tx.refresh_from_db()
t('as reprovadas ficam REJECTED com o motivo', all(tx.status == 'REJECTED' and tx.rejection_reason == 'ZZ fora da campanha'
                                                   and tx.approved_by == sa for tx in txs[:2]))
t('a que não foi marcada segue pendente', txs[2].status == 'PENDING')
for p in pessoas:
    p.refresh_from_db()
t('saldo de ninguém muda', [p.balance_cs for p in pessoas] == saldos)

print('== 3 · a própria solicitação ==')
r = c.post(f'/users/manage/cs-transactions/{propria.id}/reject/', {'reason': 'ZZ'})
propria.refresh_from_db()
t('quem criou não reprova a própria (no lote também é recusada)', r.status_code == 400 and propria.status == 'PENDING',
  r.content[:120])

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
