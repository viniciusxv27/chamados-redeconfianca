"""Quadro de HC: a foto da pessoa na lista (cartões, tabela, desligados, quadro de outro dia e gaveta).

Pedido (28/12/2026): "coloque as fotos na lista corretamente tambem em /quadro-hc".

As fotos do cadastro têm até 7 MB: a lista usa uma miniatura quadrada, feita uma vez e guardada no cache.
Banco descartável (sqlite); nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-qhc-foto-'))
(PASTA / 'zz_qhc_foto_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qhc-foto'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qhc-foto-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_qhc_foto_settings'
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

from quadro_hc import servicos as qs  # noqa: E402
from quadro_hc.models import AcessoQuadroHC, MovimentacaoHC  # noqa: E402
from users.models import Sector  # noqa: E402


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


import io  # noqa: E402
import re  # noqa: E402

from django.core.files.base import ContentFile  # noqa: E402
from django.core.files.storage import FileSystemStorage  # noqa: E402
from PIL import Image  # noqa: E402

from quadro_hc import miniatura  # noqa: E402

# O campo guarda o armazenamento do MinIO na importação do modelo: aqui tudo vai para a pasta do teste.
User._meta.get_field('profile_picture').storage = FileSystemStorage(location=str(PASTA / 'media'), base_url='/media/')
hoje = timezone.localdate()
norte = Sector.objects.create(name='Loja ZZ Norte')


def pessoa(login, nome, **k):
    return User.objects.create_user(**{'username': login, 'email': f'{login}@exemplo-teste.local', 'password': 'x',
                                       'first_name': nome, 'last_name': 'Zz', 'sector': norte, 'hierarchy': 'PADRAO',
                                       'job_title': 'CONSULTOR DE VENDAS', **k})


def foto(u, nome, im, formato='JPEG', **k):
    b = io.BytesIO()
    im.save(b, formato, **k)
    u.profile_picture.save(nome, ContentFile(b.getvalue()))
    return len(b.getvalue())


sa = pessoa('zz.sa', 'Super', hierarchy='SUPERADMIN')
so_ve = pessoa('zz.ve', 'Leo')
AcessoQuadroHC.objects.create(user=so_ve, papel='VER')
estranho = pessoa('zz.es', 'Caio')
ana, bia, davi = pessoa('zz.ana', 'Ana'), pessoa('zz.bia', 'Bia'), pessoa('zz.davi', 'Davi')
saiu = pessoa('zz.saiu', 'Saiu', is_active=False, status='INATIVO', demission_date=hoje.replace(day=1))
# Retrato grande: vermelho em cima (onde fica o rosto) e azul embaixo.
im = Image.new('RGB', (1500, 3000), 'blue')
im.paste('red', (0, 0, 1500, 1500))
foto(ana, 'ana.jpg', im)
# Foto de celular deitada, com a orientação gravada no EXIF (6 = girar para ficar em pé).
exif = Image.Exif()
exif[274] = 6
im = Image.new('RGB', (3000, 1500), 'blue')
im.paste('red', (0, 0, 1500, 1500))
foto(saiu, 'saiu.jpg', im, exif=exif)
bia.profile_picture = 'profiles/sumiu.jpg'
bia.save()


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


csa, cve, ces = cliente(sa), cliente(so_ve), cliente(estranho)


def cor(r):
    p = Image.open(io.BytesIO(r.content)).convert('RGB').getpixel((64, 30))
    return 'vermelho' if p[0] > 200 and p[2] < 60 else 'azul' if p[2] > 200 else p


print('== A MINIATURA ==')
url = miniatura.url(ana)
r = csa.get(url)
im = Image.open(io.BytesIO(r.content))
t('é quadrada, pequena e leve', r.status_code == 200 and im.size == (128, 128) and len(r.content) < 15000, (im.size, len(r.content)))
t('o recorte fica na parte de cima, onde está o rosto', cor(r) == 'vermelho', cor(r))
t('a foto de celular sai em pé', cor(csa.get(miniatura.url(saiu))) == 'vermelho')
t('fica guardada no navegador', 'max-age=' in r['Cache-Control'] and 'private' in r['Cache-Control'], r['Cache-Control'])
with mock.patch.object(miniatura, 'gerar', side_effect=AssertionError('gerou de novo')):
    t('não é gerada outra vez', csa.get(url).status_code == 200)
antiga = url
foto(ana, 'nova.jpg', Image.new('RGB', (300, 300), 'blue'))
t('trocar a foto muda o endereço', miniatura.url(ana) != antiga and cor(csa.get(miniatura.url(ana))) == 'azul')
t('arquivo que sumiu responde 404, sem erro', csa.get(miniatura.url(bia)).status_code == 404)
t('quem só vê o quadro também vê', cve.get(miniatura.url(ana)).status_code == 200)
t('quem não acessa o quadro não', ces.get(miniatura.url(ana)).status_code == 403 and Client().get(miniatura.url(ana)).status_code == 302)
t('sem foto não há endereço', miniatura.url(davi) == '' and csa.get(f'/quadro-hc/foto/{davi.pk}/').status_code == 404)

print('== NA LISTA ==')
x = csa.get('/quadro-hc/').content.decode()
fotos = re.findall(r'<img[^>]*src="([^"]*/quadro-hc/foto/[^"]*)"[^>]*>', x)
t('a foto aparece no cartão e na tabela', fotos.count(miniatura.url(ana)) == 2, fotos)
t('nunca o arquivo original', '/media/profiles/' not in x)
t('carrega só o que está na tela e não atrapalha o arrastar', all('loading="lazy"' in g and 'draggable="false"' in g for g in re.findall(r'<img[^>]*quadro-hc/foto/[^>]*>', x)))
t('a inicial continua atrás, para quem não tem foto', x.count('>DZ<') >= 2 and f'/foto/{davi.pk}/' not in x)
t('desligado do mês também tem a foto', fotos.count(miniatura.url(saiu)) == 2)
t('a gaveta recebe a foto', f'"foto": "{miniatura.url(ana)}"' in x)
t('quem só vê o quadro recebe as fotos, sem os desligados', miniatura.url(ana) in (v := cve.get('/quadro-hc/').content.decode()) and miniatura.url(saiu) not in v)

print('== QUADRO DE OUTRO DIA ==')
qs.salvar_foto(hoje)
x = csa.get(f'/quadro-hc/?dia={hoje.isoformat()}').content.decode()
t('o quadro salvo mostra a foto', miniatura.url(ana) in x and miniatura.url(saiu) in x)
from quadro_hc.models import FotoQuadroHC  # noqa: E402

t('e o que fica salvo no banco não muda', 'quadro-hc/foto' not in str(FotoQuadroHC.objects.get().dados))

print(f'\n{ok} ok, {fail} falhas')
sys.exit(1 if fail else 0)
