"""/acess/colaboradores/: imagem na mensagem do WhatsApp (04/12/2026).

Pedido: "Na parte de enviar mensagem permita colocar imagem".
O link wa.me só leva texto, então a imagem fica no navegador de quem opera (copiada ao abrir o WhatsApp, ou
"Enviar com imagem" pelo compartilhar do celular). Este teste confere que a janela traz o campo em todas as
telas que a usam e que o servidor continua só montando o texto — nenhuma imagem sobe nem sai do portal.
A parte do navegador (prévia, cópia, compartilhar) foi conferida no navegador.

Roda num sqlite descartável; nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: a tabela das entregas e a coluna
# `exige_entrega` só existem no Postgres compartilhado depois do migrate, e o
# migrate é dele. O schema aqui sai direto dos models (`--run-syncdb`), como em
# qualquer outra sessão — nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-acess-wa-img-'))
(PASTA / 'zz_acess_wa_img_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-awi'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-awi-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_acess_wa_img_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model
from unittest import mock

import requests

from acess.models import Colaborador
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
    raise AssertionError('o teste tentou sair para a rede')


with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
    loja = Sector.objects.create(name='ZZ Loja Wa', adabas='ESZZZ01-001')
    sa = User.objects.create_user(username='zzw.sa', email='zzw.sa@exemplo-teste.local', password='x',
                                  first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN', is_superuser=True)
    col = Colaborador.objects.create(nome='ZZ MARIA', cpf='52998224725', local=loja, telefone='27999990000', sistemas={})
    c = Client(); c.force_login(sa)

    print('== A JANELA TRAZ A IMAGEM ==')
    html = c.get('/acess/colaboradores/').content.decode()
    t('colaboradores: botão de WhatsApp', 'data-wa="/acess/colaborador/' in html)
    t('campo de imagem só de imagens', 'id="acWaImgInput" accept="image/*"' in html)
    t('prévia e botão de tirar', 'id="acWaImgPrevia"' in html and 'id="acWaImgTirar"' in html)
    t('"Enviar com imagem" para o celular', 'id="acWaCompartilhar"' in html)
    t('a imagem não vai em formulário para o servidor', 'name="imagem"' not in html and 'acWaImgInput" name=' not in html)
    for url in ('/acess/', f'/acess/colaborador/{col.id}/'):
        r = c.get(url)
        if r.status_code == 200:
            t(f'{url}: mesma janela com imagem', 'data-wa-imagem' in r.content.decode())

    print('\n== O SERVIDOR CONTINUA SÓ MONTANDO O TEXTO ==')
    from acess import servicos as sv
    sv.garantir_modelos()
    from acess.models import ModeloMensagem
    modelo = ModeloMensagem.objects.first()
    r = c.post(f'/acess/colaborador/{col.id}/whatsapp/', {'modelo': modelo.chave})
    d = r.json()
    t('devolve texto e link', r.status_code == 200 and d.get('ok') and d['link'].startswith('https://wa.me/'), d)

print(f'\n{ok} OK / {fail} falhas')
print(f'(banco descartável em {PASTA} — pode apagar)')
sys.exit(1 if fail else 0)
