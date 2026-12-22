"""Contatos do ADM (/contatos/) — 16/12/2026.

Pedido: "Modulo novo (SUPERADMIN e quem ele selecionar como gestor deve poder editar). Quem tiver como
SUPERVISOR deve aparecer primeiro em um topico separado. Deve ser Dinamico e Interativo." + a lista.

Banco sqlite descartável (syncdb, sem migrations); rede bloqueada.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-cloja-'))
(PASTA / 'zz_cloja_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cta'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cta-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_cloja_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json  # noqa: E402
import re  # noqa: E402

from django.urls import reverse  # noqa: E402

from contatos_adm.models import Contato, SetorContato  # noqa: E402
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
escritorio = Sector.objects.create(name='Escritório Central')
iconha = Sector.objects.create(name='Loja Iconha Teste')
miracema = Sector.objects.create(name='Loja Miracema Teste')
chefe = User.objects.create_user(username='chefe', email='chefe@x.com', password='x', first_name='Chefe',
                                 last_name='Geral', hierarchy='SUPERADMIN', sector=escritorio)
comum = User.objects.create_user(username='comum', email='comum@x.com', password='x', first_name='Comum',
                                 last_name='Pessoa', hierarchy='PADRAO', sector=iconha)
compras = SetorContato.objects.create(nome='Compras', ordem=1)
cs = Client()
cs.force_login(chefe)
cc = Client()
cc.force_login(comum)
INICIO, SALVAR = reverse('contatos_adm:inicio'), reverse('contatos_adm:salvar')


def dados(resposta_html):
    m = re.search(r'<script id="ca-dados" type="application/json">(.*?)</script>', resposta_html, re.S)
    return json.loads(m.group(1)) if m else {}


print('== AS LOJAS APARECEM NA ESCOLHA DO SETOR ==')
d = dados(cs.get(INICIO).content.decode())
t('as lojas do cadastro vêm para o formulário', sorted(l['nome'] for l in d.get('lojas', [])) ==
  ['Loja Iconha Teste', 'Loja Miracema Teste'], d.get('lojas'))
t('setor que não é loja não vem', all('Escritório' not in l['nome'] for l in d.get('lojas', [])))
t('cada loja vem com o código loja:<id>', {l['pk'] for l in d.get('lojas', [])} == {f'loja:{iconha.id}', f'loja:{miracema.id}'})
t('o formulário monta o grupo "Lojas"', "grupoLojas.label = 'Lojas'" in cs.get(INICIO).content.decode())

print('== SALVAR COM UMA LOJA ==')
r = cs.post(SALVAR, {'nome': 'Ana Gerente', 'cargo': 'Gerente', 'setor': f'loja:{iconha.id}'})
t('salva', r.status_code == 200 and r.json().get('ok'), r.content[:200])
ana = Contato.objects.get(nome='Ana Gerente')
t('a loja virou um setor da tela com o mesmo nome', ana.setor.nome == 'Loja Iconha Teste')
t('com o ícone de loja', ana.setor.icone == 'fa-store')
t('o setor da loja aparece na lista', 'Loja Iconha Teste' in r.json()['html'])
d = dados(r.json()['html'])
t('a loja usada sai das "Lojas" e entra nos setores', [l['nome'] for l in d['lojas']] == ['Loja Miracema Teste']
  and any(s['nome'] == 'Loja Iconha Teste' for s in d['setores']))
r = cs.post(SALVAR, {'nome': 'Bia Adm', 'setor': f'loja:{iconha.id}'})
t('a mesma loja de novo não cria outro setor', SetorContato.objects.filter(nome='Loja Iconha Teste').count() == 1
  and Contato.objects.get(nome='Bia Adm').setor_id == ana.setor_id)
SetorContato.objects.create(nome='LOJA MIRACEMA TESTE', ordem=9)
r = cs.post(SALVAR, {'nome': 'Caio', 'setor': f'loja:{miracema.id}'})
t('loja que já existe como setor (outra caixa) é reaproveitada',
  SetorContato.objects.filter(nome__iexact='loja miracema teste').count() == 1
  and Contato.objects.get(nome='Caio').setor.nome == 'LOJA MIRACEMA TESTE')
r = cs.post(SALVAR, {'nome': 'Duda', 'setor': f'loja:{escritorio.id}'})
t('setor do cadastro sem "Loja" no nome é recusado', r.status_code == 400 and not Contato.objects.filter(nome='Duda').exists())
r = cs.post(SALVAR, {'nome': 'Duda', 'setor': 'loja:999999'})
t('loja que não existe é recusada', r.status_code == 400)
r = cs.post(SALVAR, {'nome': 'Duda', 'setor': str(compras.id)})
t('o setor comum continua funcionando', r.status_code == 200 and Contato.objects.get(nome='Duda').setor_id == compras.id)

print('== QUEM SÓ CONSULTA ==')
r = cc.post(SALVAR, {'nome': 'Intruso', 'setor': f'loja:{iconha.id}'})
t('quem não edita não salva', r.status_code == 403 and not Contato.objects.filter(nome='Intruso').exists())
t('quem só consulta não recebe os dados do formulário', 'ca-dados' not in cc.get(INICIO).content.decode())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
