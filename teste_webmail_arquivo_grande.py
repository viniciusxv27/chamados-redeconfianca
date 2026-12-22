"""/email/ (22/12/2026): anexos e vídeos até 300 MB para qualquer pessoa — o que não cabe no e-mail vai por link.

Pedido: "Preciso que libere envio de anexos e videos até 300mb para qualquer usuário". O servidor de e-mail
aceita 10 MB (e Gmail/Outlook recusam acima de 25–35 MB): o arquivo que passa do limite do envio sobe para o
storage (MinIO em produção, caminho aleatório, link público) por /email/api/arquivo-grande/ e o navegador põe
o link no texto da mensagem. Banco e arquivos descartáveis (sqlite + disco temporário); nada sai daqui.
"""
import json
import os
import re
import pathlib
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-email-grande-'))
(PASTA / 'zz_email_grande_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-emgr'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-emgr-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_email_grande_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import requests
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile

from webmail import cliente, seguranca, views as wv
from webmail.models import ContaEmail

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
mock.patch.object(cliente, '_conectar_smtp', side_effect=AssertionError('teste tentou o SMTP')).start()

URL = '/email/api/arquivo-grande/'
padrao = User.objects.create_user(username='zzmail.ana', email='zzmail.ana@exemplo-teste.local', password='S3nha!teste',
                                  first_name='Ana', last_name='ZZ', hierarchy='PADRAO')
sem_conta = User.objects.create_user(username='zzmail.bia', email='zzmail.bia@exemplo-teste.local', password='S3nha!teste',
                                     first_name='Bia', last_name='ZZ', hierarchy='PADRAO')
conta = ContaEmail.objects.create(usuario=padrao, email='ana.zz@redeconfianca.com.br', senha_cifrada=seguranca.cifrar('x'))
c = Client()
c.force_login(padrao)

print('== LIMITES ==')
t('arquivo grande vai até 300 MB', cliente.LIMITE_ARQUIVO_GRANDE == 300 * 1024 * 1024)
t('o anexo de verdade continua cabendo nos 10 MB do servidor', cliente.LIMITE_ENVIO * 1.37 < 10240000)
r = c.get('/email/')
html = r.content.decode()
t('a caixa passa os limites e a rota para o navegador',
  '"grande": 314572800' in html and '"direto": 7340032' in html and URL in html, html[:0])

print('== SUBIR UM ARQUIVO GRANDE ==')
video = SimpleUploadedFile('Vídeo da loja (final).mp4', b'v' * 2048, content_type='video/mp4')
r = c.post(URL, {'arquivo': video}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
d = r.json()
t('pessoa comum (PADRAO) com e-mail conectado sobe', r.status_code == 200 and d.get('ok'), d)
t('volta o link, o nome e o tamanho', d.get('url') and d.get('nome') == 'Vídeo da loja (final).mp4' and d.get('tamanho') == 2048, d)
caminho = d.get('url', '').split('/media/', 1)[-1]
from urllib.parse import unquote
caminho = unquote(caminho)
t('o arquivo foi guardado de verdade', default_storage.exists(caminho), caminho)
t('em pasta com nome aleatório (link não adivinhável)', re.match(r'webmail/arquivos/[0-9a-f]{32}/', caminho), caminho)
t('o nome no link guarda o acento e tira o que atrapalha', caminho.endswith('/Vídeo-da-loja-final.mp4'), caminho)
t('o link é completo (abre fora do portal)', d.get('url', '').startswith('http'), d.get('url'))
r2 = c.post(URL, {'arquivo': SimpleUploadedFile('Vídeo da loja (final).mp4', b'w' * 10)})
t('o mesmo nome de novo não sobrescreve o primeiro', r2.json().get('url') != d.get('url'))

print('== RECUSAS ==')
antes = len(list(default_storage.listdir('webmail/arquivos')[0]))
with mock.patch.object(cliente, 'LIMITE_ARQUIVO_GRANDE', 1024 * 1024):
    r = c.post(URL, {'arquivo': SimpleUploadedFile('enorme.mov', b'z' * (1024 * 1024 + 10), content_type='video/quicktime')})
t('acima do limite é recusado com o limite na mensagem', r.status_code == 400 and 'o limite é 1 MB' in r.json().get('erro', ''),
  r.content[:200])
t('e nada foi guardado', len(list(default_storage.listdir('webmail/arquivos')[0])) == antes)
r = c.post(URL, {'arquivo': SimpleUploadedFile('vazio.pdf', b'')})
t('arquivo vazio é recusado', r.status_code == 400 and 'vazio' in r.json().get('erro', ''), r.content[:200])
r = c.post(URL, {})
t('sem arquivo, recusa', r.status_code == 400, r.content[:200])
c2 = Client()
c2.force_login(sem_conta)
r = c2.post(URL, {'arquivo': SimpleUploadedFile('x.pdf', b'abc')})
t('quem não conectou e-mail não sobe nada', r.status_code == 401, r.status_code)
r = Client().post(URL, {'arquivo': SimpleUploadedFile('x.pdf', b'abc')})
t('quem não entrou no portal não sobe nada', r.status_code in (302, 401, 403), r.status_code)

print('== O LINK NO TEXTO SAI NO E-MAIL ==')
corpo = (f'<p>Segue o vídeo.</p><div data-wm-grande="g1" contenteditable="false">&#128206; '
         f'<a href="{d["url"]}" target="_blank" rel="noopener">Vídeo da loja (final).mp4</a> (2 KB · clique para baixar)</div>')
msg, _ = cliente.montar(conta, para='fornecedor@exemplo-teste.local', assunto='Vídeo', html_corpo=corpo)
html_msg = msg.get_body(preferencelist=('html',)).get_content()
texto_msg = msg.get_body(preferencelist=('plain',)).get_content()
t('o link vai no HTML da mensagem', d['url'] in html_msg, html_msg[:300])
t('e o nome do arquivo no texto simples', 'Vídeo da loja (final).mp4' in texto_msg, texto_msg)
t('sem anexo pesado na mensagem', not list(msg.iter_attachments()))
t('a mensagem fica pequena', len(msg.as_bytes()) < 20000, len(msg.as_bytes()))

print('== O NAVEGADOR ==')
js = open('static/webmail/webmail.js', encoding='utf-8').read()
t('não recusa mais acima de 7 MB: o que não cabe sobe como link', 'Os anexos passam de 7 MB' not in js and 'subirGrande(f)' in js)
t('o envio espera o arquivo terminar de subir', 'Espere o arquivo grande terminar de subir' in js)
t('o rascunho não reenvia o arquivo grande (só o link vai no texto)', "form.append('anexos', f, f.name)" in js
  and 'c.grandes.forEach(g => form.append' not in js)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
