"""Foto do setor em /users/manage/sectors/ e no pódio do BSC por loja (28/12/2026).

Pedido: "Permita eu subir a foto do "setor", essa foto deve ser usada inicialmente no caso das lojas em
/vendas/painel/bsc/?visao=loja". Sqlite descartável, arquivos numa pasta temporária; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-foto-setor-'))
(PASTA / 'zz_foto_setor_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403
DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3', 'NAME': r'{PASTA}/banco.sqlite3'}}}}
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-foto-setor'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-foto-setor-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_foto_setor_settings'
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
import io  # noqa: E402
from unittest import mock  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from gestao_metas.models import Competencia, LojaMeta, MetaLoja  # noqa: E402
from users import foto_setor  # noqa: E402
from users.models import FotoSetor, Sector  # noqa: E402
from vendas import indicadores as ind  # noqa: E402
from vendas.models import Venda, VendaServico  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


from django.core.files.storage import default_storage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from PIL import Image  # noqa: E402

HOJE = timezone.localdate()
s1, s2 = (Sector.objects.create(name=f'Loja ZZ {n}') for n in ('Um', 'Dois'))
s1.team_logo = 'sectors/team_logos/escudo-zz.png'
s1.save()
comp = Competencia.objects.create(mes=HOJE.replace(day=1))


def pessoa(nome, setor=None, **k):
    return User.objects.create_user(username=f'zz.{nome.lower()}', email=f'zz.{nome.lower()}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome, last_name='ZZ', sector=setor, **k)


adm, comum = pessoa('Adm', hierarchy='SUPERADMIN'), pessoa('Comum', s1)
for i, (s, valor) in enumerate(((s1, '900'), (s2, '500'))):
    lm = LojaMeta.objects.create(nome=s.name[5:], chave=s.name[5:].replace(' ', '').upper(), setor=s, ativa=True, ordem=i)
    MetaLoja.objects.create(competencia=comp, loja=lm, pilar='movel', meta=D('1000'))
    v = Venda.objects.create(loja=s, pdv_nome=s.name, vendedor=comum, created_by=comum, cliente_nome='Cliente ZZ', data_venda=timezone.now())
    VendaServico.objects.create(venda=v, servico='Controle 20GB', tipo_servico='ALTA', segmentacao='CONTROLE',
                                plano_novo='Controle 20GB', valor_plano=D(valor), numero_acesso='27999887766')
ind.tocar()


def imagem(fmt='JPEG', tam=(1600, 1200), modo='RGB', cor='red', **k):
    b = io.BytesIO()
    Image.new(modo, tam, cor).save(b, fmt, **k)
    return SimpleUploadedFile(f'foto.{fmt.lower()}', b.getvalue(), content_type=f'image/{fmt.lower()}')


ca, cc = Client(), Client()
ca.force_login(adm)
cc.force_login(comum)
url = f'/users/manage/sectors/{s1.pk}/foto/'
bsc = lambda: ca.get('/vendas/painel/bsc/?visao=loja').content.decode()  # noqa: E731
podio = lambda h: h.split('pn-podio-grade')[1].split('</section>')[0]  # noqa: E731

print('Sem foto')
h = podio(bsc())
t('o pódio traz o ícone de loja', h.count('fa-store') == 2 and '<img src="/media/' not in h)
t('o escudo do time não vira foto', 'escudo-zz' not in h)
t('a lista de setores oferece enviar', ca.get('/users/manage/sectors/').content.decode().count('>Enviar foto<') == 2)

print('Enviar')
exif = Image.Exif()
exif[0x0112], exif[0x010F] = 6, 'CelularZZ'
r = ca.post(url, {'foto': imagem(exif=exif)})
foto = FotoSetor.objects.get(setor=s1)
t('a foto é guardada, com quem enviou', r.status_code == 200 and r.json() == {'ok': True, 'url': foto.arquivo.url} and foto.enviada_por == adm, r.content[:200])
with foto.arquivo.open('rb') as f:
    bruto = f.read()
im = Image.open(io.BytesIO(bruto))
t('vira JPEG de até 1000 px, em pé', im.format == 'JPEG' and im.size == (750, 1000), (im.format, im.size))
t('sem os dados do celular', not dict(im.getexif()) and b'CelularZZ' not in bruto)
t('o escudo do time continua lá', Sector.objects.get(pk=s1.pk).team_logo.name.endswith('escudo-zz.png'))
h = podio(bsc())
t('aparece no pódio na hora, só na loja dela', h.count(f'src="{foto.arquivo.url}"') == 1 and h.count('fa-store') == 1)
t('o quadro da loja centraliza a fachada', h.count('class="pn-foto loja"') == 2)
t('na visão por CN nada muda', foto.arquivo.url not in ca.get('/vendas/painel/bsc/?visao=cn').content.decode())
h = ca.get('/users/manage/sectors/').content.decode()
t('a lista mostra a foto, com trocar e tirar', foto.arquivo.url in h and '>Trocar foto<' in h)
h = ca.get(f'/users/manage/sectors/{s1.pk}/edit/').content.decode()
t('a edição também', foto.arquivo.url in h and 'data-foto-setor' in h)

print('Trocar')
antiga = foto.arquivo.name
r = ca.post(url, {'foto': imagem('PNG', (300, 300), 'RGBA', (0, 0, 0, 0))})
foto.refresh_from_db()
t('troca no mesmo registro e apaga o arquivo antigo', FotoSetor.objects.count() == 1 and foto.arquivo.name != antiga
  and not default_storage.exists(antiga) and default_storage.exists(foto.arquivo.name))
with foto.arquivo.open('rb') as f:
    t('PNG transparente fica com fundo branco', Image.open(f).convert('RGB').getpixel((5, 5)) == (255, 255, 255))
t('o pódio passa para a nova', foto.arquivo.url in podio(bsc()))
r = ca.post(f'/users/manage/sectors/{s1.pk}/edit/', {'name': s1.name, 'description': 'x', 'adabas': ''})
t('salvar o setor não perde a foto', r.status_code == 302 and FotoSetor.objects.filter(setor=s1).exists())

print('O que não entra')
atual = foto.arquivo.name
r = ca.post(url, {'foto': SimpleUploadedFile('x.jpg', b'<svg onload=alert(1)>', content_type='image/jpeg')})
t('arquivo que não é imagem', r.status_code == 400 and r.json()['erro'] == foto_setor.ERRO_FORMATO, r.content)
t('formato fora da lista (GIF)', ca.post(url, {'foto': imagem('GIF', (10, 10), 'P', 0)}).status_code == 400)
with mock.patch.object(foto_setor, 'TAMANHO_MAXIMO', 10):
    r = ca.post(url, {'foto': imagem()})
t('grande demais', r.status_code == 400 and '20 MB' in r.json()['erro'])
t('sem arquivo', ca.post(url).status_code == 400)
with mock.patch.object(foto_setor, 'guardar', side_effect=OSError('fora do ar')):
    r = ca.post(url, {'foto': imagem()})
t('armazenamento fora do ar: avisa e nada muda', r.status_code == 502 and 'Tente de novo' in r.json()['erro'])
t('a foto que valia continua', FotoSetor.objects.get(setor=s1).arquivo.name == atual and default_storage.exists(atual))
t('quem não gerencia usuários não envia nem tira', cc.post(url, {'foto': imagem()}).status_code == 403
  and cc.post(url, {'remover': '1'}).status_code == 403 and FotoSetor.objects.count() == 1)
t('só POST', ca.get(url).status_code == 405)
t('sem entrar no portal não envia', Client().post(url, {'foto': imagem()}).status_code == 302)

print('Criar setor já com foto')
ca.post('/users/manage/sectors/create/', {'name': 'Loja ZZ Três', 'foto': imagem()})
t('o setor nasce com a foto', FotoSetor.objects.filter(setor__name='Loja ZZ Três').exists())
r = ca.post('/users/manage/sectors/create/', {'name': 'Loja ZZ Quatro', 'foto': SimpleUploadedFile('x.png', b'nada')})
t('foto ruim não cria pela metade', not Sector.objects.filter(name='Loja ZZ Quatro').exists() and foto_setor.ERRO_FORMATO in r.content.decode())
ca.post('/users/manage/sectors/create/', {'name': 'Loja ZZ Cinco'})
t('e sem foto cria como antes', Sector.objects.filter(name='Loja ZZ Cinco').exists())

print('Tirar')
r = ca.post(url, {'remover': '1'})
t('some do cadastro e do armazenamento', r.json() == {'ok': True, 'url': ''} and not FotoSetor.objects.filter(setor=s1).exists()
  and not default_storage.exists(atual))
t('o pódio volta para o ícone', podio(bsc()).count('fa-store') == 2)
t('tirar de novo não dá erro', ca.post(url, {'remover': '1'}).status_code == 200)

print('Tabela ainda não criada (antes da migração)')
ind.tocar()
with mock.patch.object(foto_setor, 'urls', side_effect=Exception('no such table')):
    t('o BSC e a lista de setores abrem sem foto', ca.get('/vendas/painel/bsc/?visao=loja').status_code == 200
      and ca.get('/users/manage/sectors/').status_code == 200 and ca.get(f'/users/manage/sectors/{s1.pk}/edit/').status_code == 200)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
