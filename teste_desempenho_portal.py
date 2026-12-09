"""Carregamento das telas (01/12/2026): o que deixou o portal mais rápido continua valendo.

Pedido: "Tente deixar o portal mais performático em geral no quesito carregamento de telas".

Cobre: gzip do HTML (e o que fica de fora: streaming, vídeo por partes, planilha),
o memo da requisição (configuração de Cursos/Tangerino uma vez por página), o menu
guardado por pessoa (e apagado quando o acesso muda), o UPDATE da sessão uma vez
por minuto, o JS do layout em arquivos estáticos com ?v=hash e as consultas da
home e de /tickets/ que não crescem com a quantidade de itens.

Banco descartável (sqlite, syncdb): nada sai daqui.
"""
import os
import pathlib
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-desempenho-'))
(PASTA / 'zz_desempenho_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-desemp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-desemp-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_desempenho_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)


import gzip
import re

import requests
from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.db import connection
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext

from core import desempenho
from users.models import Sector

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


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome in ('get', 'post', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()

loja = Sector.objects.create(name='Loja Teste')
sa = User.objects.create_user(email='sa@x.com', username='sa', password='x', first_name='Chefe', last_name='A',
                              hierarchy='SUPERADMIN', is_superuser=True, is_staff=True)
pd = User.objects.create_user(email='pd@x.com', username='pd', password='x', first_name='Pessoa', last_name='B',
                              hierarchy='PADRAO', sector=loja)

print('== GZIP ==')
c = Client(); c.force_login(pd)
c.get('/')
r = c.get('/', HTTP_ACCEPT_ENCODING='gzip')
t('home sai compactada', r.get('Content-Encoding') == 'gzip', r.get('Content-Encoding'))
html = gzip.decompress(r.content).decode()
t('e descompacta no HTML de sempre', '</html>' in html and len(r.content) < len(html) / 3, (len(r.content), len(html)))
t('sem Accept-Encoding, sai como antes', Client(enforce_csrf_checks=False).get('/login/').get('Content-Encoding') is None)
mw = desempenho.CompressaoMiddleware(lambda req: None)
req = RequestFactory().get('/', HTTP_ACCEPT_ENCODING='gzip')
t('streaming (assistente, Drive) fica de fora',
  mw.process_response(req, StreamingHttpResponse(iter([b'a' * 500]), content_type='application/x-ndjson')).get('Content-Encoding') is None)
parcial = HttpResponse(b'v' * 5000, status=206, content_type='video/mp4'); parcial['Content-Range'] = 'bytes 0-4999/9999'
t('vídeo por partes (206) fica de fora', mw.process_response(req, parcial).get('Content-Encoding') is None)
t('planilha (já é zip) fica de fora', mw.process_response(req, HttpResponse(b'x' * 5000,
  content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')).get('Content-Encoding') is None)
t('JSON é compactado', mw.process_response(req, HttpResponse(b'{"a": "' + b'x' * 5000 + b'"}', content_type='application/json')).get('Content-Encoding') == 'gzip')

print('\n== JS DO LAYOUT EM ARQUIVO ESTÁTICO ==')
scripts = re.findall(r'/static/js/portal/([a-z-]+\.js)\?v=([0-9a-f]{10})', html)
t('os 8 scripts do layout vêm do /static/ com ?v=hash', len({s for s, _ in scripts}) == 8, scripts)
t('os dados do Suporte vêm antes do script do chat', html.index('window.RC_SETORES_SUPORTE') < html.index('suporte-chat.js'))
t('a URL do contador de e-mail continua vindo do Django', "window.RC_URL_WEBMAIL_CONTADOR = '/" in html)
pasta = pathlib.Path(__file__).resolve().parent / 'static/js/portal'
t('nenhum arquivo tem tag do Django', all('{%' not in p.read_text(encoding='utf-8') and '{{' not in p.read_text(encoding='utf-8')
                                          for p in pasta.glob('*.js')))
import subprocess
erros = [p.name for p in pasta.glob('*.js') if subprocess.run(['node', '--check', str(p)], capture_output=True).returncode]
t('todos passam no node --check', not erros, erros)
from django.conf import settings as _s
t('estático comprimido e 5 min no navegador', _s.WHITENOISE_MAX_AGE == 300)

print('\n== MEMO DA REQUISIÇÃO ==')
from cursos.models import ConfiguracaoCursos
from tangerino.models import ConfiguracaoTangerino
ConfiguracaoCursos.get(); ConfiguracaoTangerino.get()
with CaptureQueriesContext(connection) as q:
    ConfiguracaoCursos.get(); ConfiguracaoCursos.get()
t('fora de requisição, calcula sempre (thread/comando não ficam com valor velho)', len(q) == 6, len(q))
token = desempenho._memo.set({})
with CaptureQueriesContext(connection) as q:
    a = ConfiguracaoCursos.get(); b = ConfiguracaoCursos.get(); ConfiguracaoTangerino.get(); ConfiguracaoTangerino.get()
t('dentro da requisição: uma leitura de cada', a is b and len(q) == 4, len(q))
with CaptureQueriesContext(connection) as q:
    a.no_escopo(pd); a.no_escopo(pd); a.e_gestor(pd); a.e_gestor(pd)
t('no_escopo/e_gestor perguntam ao banco uma vez por pessoa', len(q) <= 4, len(q))
a.bloquear_navegacao = False; a.save()
t('salvar a configuração tira do memo', ConfiguracaoCursos.get() is not a)
desempenho._memo.reset(token)

print('\n== MENU GUARDADO POR PESSOA ==')
caches['local'].clear()
c = Client(); c.force_login(pd)
c.get('/'); c.get('/')
with CaptureQueriesContext(connection) as q1:
    c.get('/communications/')
caches['local'].clear()
caches['default'].clear()   # LocMem neste teste: o menu agora fica no cache por página (core/cache_por_pagina.py)
with CaptureQueriesContext(connection) as q2:
    c.get('/communications/')
t('com o menu guardado, a página faz bem menos consultas', len(q1) + 15 <= len(q2), (len(q1), len(q2)))
from users import module_access as ma
geracao = desempenho._geracao[0]
ma.set_user_modules(pd, ['comissionamento'], granted_by=sa)
t('liberar acesso troca a geração do menu (neste processo, na hora)', desempenho._geracao[0] > geracao)
geracao = desempenho._geracao[0]
from communications.models import Communication
Communication.objects.create(title='x', message='y', sender=sa, send_to_all=True)
t('gravar um comunicado (dado comum) não apaga o menu de todo mundo', desempenho._geracao[0] == geracao)
t('valor não simples não é guardado', not desempenho._simples({'x': object()}) and desempenho._simples({'a': [1, {'b': None}]}))

print('\n== SESSÃO ATIVA: UM UPDATE POR MINUTO ==')
c = Client(); c.force_login(pd)
c.get('/communications/')
with CaptureQueriesContext(connection) as q:
    c.get('/communications/')
t('a segunda página não regrava users_usersession', not any('users_usersession' in x['sql'] and x['sql'].startswith('UPDATE') for x in q.captured_queries))

print('\n== CONSULTAS QUE NÃO CRESCEM COM A LISTA ==')
c = Client(); c.force_login(sa)
c.get('/'); c.get('/')
with CaptureQueriesContext(connection) as q1:
    c.get('/')
for i in range(6):
    Communication.objects.create(title=f'c{i}', message='m', sender=pd if i % 2 else sa, send_to_all=True)
c.get('/')
with CaptureQueriesContext(connection) as q2:
    c.get('/')
t('home: 6 comunicados a mais não somam uma consulta por remetente', len(q2) - len(q1) <= 2, (len(q1), len(q2)))
from tickets.models import Ticket
from tickets.models import Category
cat = Category.objects.create(name='Cat', sector=loja) if 'sector' in {f.name for f in Category._meta.get_fields()} else Category.objects.create(name='Cat')
def chamado(i):
    return Ticket.objects.create(title=f't{i}', description='d', sector=loja, category=cat, created_by=pd)
chamado(0)
c.get('/tickets/')
with CaptureQueriesContext(connection) as q1:
    c.get('/tickets/')
for i in range(1, 8):
    chamado(i)
c.get('/tickets/')
with CaptureQueriesContext(connection) as q2:
    c.get('/tickets/')
t('/tickets/: 7 chamados a mais não somam consultas por linha', len(q2) - len(q1) <= 2, (len(q1), len(q2)))

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
