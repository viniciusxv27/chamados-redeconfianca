"""Cartão do assistente na home (18/12/2026): barra de busca de verdade, saudação e o botão flutuante em destaque. Banco descartável."""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-ahc-'))
(PASTA / 'zz_ahc_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ahc'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ahc-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_ahc_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, timedelta  # noqa: E402


ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)

from unittest import mock as _m  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.template.loader import render_to_string  # noqa: E402
from django.test import RequestFactory  # noqa: E402

User = get_user_model()
u = User.objects.create_user(username='zz.ana', email='zz.ana@exemplo-teste.local', password='x', first_name='ANA')
req = RequestFactory().get('/'); req.user = u


def cartao(hora):
    with _m.patch('django.template.defaulttags.datetime') as dt:
        import datetime as _d
        dt.now.return_value = _d.datetime(2026, 12, 18, hora, 0)
        return render_to_string('assistente/_home_cartao.html', {'user': u}, request=req)


html = cartao(9)
t('campo de busca de verdade (input combobox)', 'id="ahInput"' in html and 'role="combobox"' in html and 'type="search"' in html)
t('a busca envia por formulário', 'id="ahForm"' in html and 'role="search"' in html)
t('lista de sugestões', 'id="ahLista"' in html and 'role="listbox"' in html)
t('nome em caixa normal', 'Ana!' in html and 'ANA' not in html.split('ah-titulo')[1][:200])
t('bom dia de manhã', 'Bom dia' in html)
t('boa tarde à tarde', 'Boa tarde' in cartao(15))
t('boa noite à noite', 'Boa noite' in cartao(20))
t('botão flutuante em destaque só na home (classe na raiz)', "classList.add('ah-na-home')" in html and 'html.ah-na-home .rca-fab' in html)
t('atalho de Vendas sobe junto com o botão maior', 'html.ah-na-home .rc-vendas-fab' in html)
t('balão some ao abrir e no X, até o dia seguinte', 'rc:ah-balao:' in html and 'esconderBalao(true)' in html)
t('respeita reduzir movimento', 'prefers-reduced-motion' in html)
t('tela cheia aponta para o assistente', 'href="/assistente/"' in html)
t('comentário não vaza na tela', '{#' not in html and 'Cartão do assistente na home' not in html)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
