"""/reunioes/{id}/sala/: o recorte da pessoa no fundo virtual (29/12/2026).

Pedido: "o fundo que colocamos como padrão aparentemente está cortando muito da pessoa, melhore a precisão para não
ficar feio e sobrepondo a pessoa no fundo".

Confere que a sala (colaborador e visitante) manda ao Jitsi o recorte novo já regulado, só com nomes que o cliente dele
entende. A precisão em si foi medida no cliente do servidor da empresa, com câmera simulada: não dá para medir daqui.

Roda num sqlite descartável.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: o schema sai direto dos models; nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-reu-rec-'))
(PASTA / 'zz_reu_rec_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-reu'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-reu-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_reu_rec_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import re

from django.contrib.auth import get_user_model
from django.utils import timezone

from reunioes.models import ConfiguracaoReunioes, Reuniao

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def recorte(html):
    """O bloco virtualBackground que vai no configOverwrite, como {nome: valor}."""
    config = html[html.index('configOverwrite'):html.index('interfaceConfigOverwrite')]
    achado = re.search(r'\n\s+virtualBackground: \{(.*?)\n\s+\},', config, re.S)
    return dict(re.findall(r"(\w+): ('?[\w.]+'?)", achado.group(1))) if achado else {}


User = get_user_model()
dono = User.objects.create_user(username='zz.reu', email='zz.reu@exemplo-teste.local', password='S3nha!teste',
                                first_name='ZZ', last_name='Reuniao', hierarchy='SUPERADMIN')
cfg = ConfiguracaoReunioes.get()
cfg.servidor_jitsi = 'video.exemplo-teste.local'
cfg.save()
campos = {f.name for f in Reuniao._meta.fields}
reuniao = Reuniao(titulo='ZZ Sala', organizador=dono, inicio=timezone.now())
if 'fim' in campos:
    reuniao.fim = timezone.now() + timezone.timedelta(hours=1)
reuniao.save()
c = Client(); c.force_login(dono)

print('A sala do colaborador')
r = c.get(f'/reunioes/{reuniao.id}/sala/')
h = r.content.decode()
t('abre', r.status_code == 200, r.status_code)
v = recorte(h)
t('liga o recorte novo', v.get('enableV2') == 'true', v)
t('usa o modelo do próprio servidor, sem site de fora', v.get('tierOverride') == "'low'", v)
baixo, alto = float(v.get('edgeLow', 9)), float(v.get('edgeHigh', 0))
t('a borda tem os limites em ordem, entre 0 e 1', 0 < baixo < alto < 1, v)
t('quase certo já é pessoa inteira: não fica transparente', alto <= 0.65, v)
t('pouco rastro quando a pessoa se mexe', 0 <= float(v.get('temporalBlendRatio', 9)) <= 0.5, v)
t('só nomes que o Jitsi conhece', set(v) <= {'enableV2', 'advanced', 'tierOverride', 'edgeLow', 'edgeHigh', 'temporalBlendRatio'}, v)
t('o fundo da rede continua sendo aplicado', "executeCommand('setVirtualBackground', true, urlFundo)" in h)

print('A sala do visitante')
link = f'/reunioes/convidado/{reuniao.abrir_link_publico()}/'
visitante = Client()
r = visitante.get(link)
if 'configOverwrite' not in r.content.decode():
    r = visitante.post(link, {'nome': 'Visitante Teste', 'empresa': 'ZZ'}, follow=True)
h2 = r.content.decode()
t('abre a sala para quem veio pelo link', 'configOverwrite' in h2, r.status_code)
t('com o mesmo recorte', 'configOverwrite' in h2 and recorte(h2) == v)

print('Com o fundo automático desligado')
cfg.aplicar_fundo_padrao = False; cfg.save()
h = c.get(f'/reunioes/{reuniao.id}/sala/').content.decode()
t('ninguém recebe o fundo sozinho', 'setVirtualBackground' not in h)
t('mas quem escolher um fundo tem o mesmo recorte', recorte(h) == v)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
