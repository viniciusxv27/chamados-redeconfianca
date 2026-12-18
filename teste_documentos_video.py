"""Documentos do colaborador: vídeo na aba Documentos de /users/manage/users/<id>/edit/ (18/12/2026).

Pedido: "Permita colocar video na aba de documentos do portal". Banco descartável; arquivo em memória.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-docs-video-'))
(PASTA / 'zz_docs_video_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-docs-video'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-docs-video-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_docs_video_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from unittest import mock  # noqa: E402

import requests  # noqa: E402
from django.core.files.storage import InMemoryStorage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from users import views as uv  # noqa: E402
from users.models import Sector, User, UserDocument  # noqa: E402

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


MP4 = b'\x00\x00\x00\x18ftypmp42' + bytes(range(256)) * 40   # 10.252 bytes
campo = UserDocument._meta.get_field('file')
with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede), \
        mock.patch.object(campo, 'storage', InMemoryStorage()):
    loja = Sector.objects.create(name='Loja ZZ Docs')
    adm = User.objects.create_user(username='zz.adm', email='zz.adm@exemplo-teste.local', password='x', first_name='ZZ',
                                   hierarchy='SUPERADMIN', sector=loja, is_superuser=True)
    alvo = User.objects.create_user(username='zz.alvo', email='zz.alvo@exemplo-teste.local', password='x',
                                    first_name='Alvo', sector=loja)
    c = Client()
    c.force_login(adm)
    url = f'/users/manage/users/{alvo.id}/documents/upload/'

    h = c.get(f'/users/manage/users/{alvo.id}/edit/').content.decode()
    t('a aba aceita vídeo no seletor e explica o limite', '.mp4,.mov' in h and 'vídeo (até 100 MB)' in h
      and "LIMITE_VIDEO = 100 * 1024 * 1024" in h)

    r = c.post(url, {'resposta': 'json', 'file_0': SimpleUploadedFile('Treinamento.mp4', MP4, 'video/mp4'),
                     'document_name_0': 'Vídeo do treinamento'})
    d = r.json()
    t('vídeo MP4 entra pela aba Documentos', r.status_code == 200 and d['ok'] and d['enviados'] == 1, d)
    doc = UserDocument.objects.get(user=alvo)
    t('documento marcado como vídeo', doc.is_video and doc.content_type == 'video/mp4')

    r = c.post(url, {'resposta': 'json', 'file_0': SimpleUploadedFile('celular.MOV', MP4, 'video/quicktime')})
    t('MOV (iPhone) também entra', r.json()['ok'])
    with mock.patch.object(uv, 'DOCUMENT_VIDEO_MAX_SIZE', 100):
        r = c.post(url, {'resposta': 'json', 'file_0': SimpleUploadedFile('longo.mp4', MP4, 'video/mp4')})
    t('vídeo acima do limite é recusado com o limite', not r.json()['ok'] and '100MB' in r.json()['falhas'][0], r.json())
    r = c.post(url, {'resposta': 'json', 'file_0': SimpleUploadedFile('programa.exe', b'MZ' * 10, 'application/octet-stream')})
    t('formato estranho continua recusado', not r.json()['ok'] and 'vídeo' in r.json()['falhas'][0])
    r = c.post(url, {'resposta': 'json', 'file_0': SimpleUploadedFile('vazio.mp4', b'', 'video/mp4')})
    t('vídeo vazio recusado', not r.json()['ok'])

    class Falso:
        def __init__(self, nome, tamanho=1000):
            self.name, self.size = nome, tamanho
    t('pré-cadastro segue sem vídeo', uv._document_is_valid(Falso('a.mp4'))[0] is False
      and uv._document_is_valid(Falso('a.mp4'), video=True)[0] is True)
    t('documento comum segue com 20 MB', uv._document_is_valid(Falso('a.pdf', 25 * 1024 * 1024), video=True)[0] is False)

    h = c.get(f'/users/manage/users/{alvo.id}/edit/').content.decode()
    t('linha do documento com ícone de vídeo', 'fa-file-video text-violet-600 text-xl' in h)

    arq = f'/users/manage/user-documents/{doc.id}/arquivo/'
    r = c.get(arq)
    corpo = b''.join(r.streaming_content) if r.streaming else r.content
    t('abrir o vídeo inteiro: 200 com Accept-Ranges', r.status_code == 200 and r['Accept-Ranges'] == 'bytes'
      and r['Content-Type'] == 'video/mp4' and corpo == MP4)
    r = c.get(arq, HTTP_RANGE='bytes=0-99')
    t('pedaço do começo: 206', r.status_code == 206 and r.content == MP4[:100]
      and r['Content-Range'] == f'bytes 0-99/{len(MP4)}')
    r = c.get(arq, HTTP_RANGE='bytes=10000-')
    t('pedaço do meio até o fim', r.status_code == 206 and r.content == MP4[10000:])
    r = c.get(arq, HTTP_RANGE='bytes=-52')
    t('últimos bytes', r.status_code == 206 and r.content == MP4[-52:])
    r = c.get(arq, HTTP_RANGE=f'bytes={len(MP4) + 5}-')
    t('fora do arquivo: 416', r.status_code == 416)
    r = c.get(arq + '?baixar=1')
    t('baixar continua como anexo', r.status_code == 200 and 'attachment' in r['Content-Disposition'])

    outro = User.objects.create_user(username='zz.outro', email='zz.outro@exemplo-teste.local', password='x',
                                     first_name='Outro', sector=loja)
    c2 = Client()
    c2.force_login(outro)
    t('quem não pode ver não abre o vídeo', c2.get(arq, HTTP_RANGE='bytes=0-9').status_code == 404)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
