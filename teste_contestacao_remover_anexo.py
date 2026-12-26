"""Contestação: remover o anexo sem tirar a venda do carrinho (26/12/2026).

Pedido: "em /contestacao, adicionar opção de remover o anexo". Antes só dava para trocar o arquivo ou excluir a venda.

* o anexo sai do rascunho de quem pediu; o motivo e a venda continuam no carrinho, que passa a dizer "sem evidência";
* o arquivo guardado é apagado, a não ser que uma contestação já enviada use o mesmo;
* ninguém mexe no anexo do carrinho de outra pessoa, nem em contestação enviada;
* a tela tem o botão no carrinho e na caixa do Sim (que agora diz qual arquivo está anexado).

Banco descartável (sqlite) e arquivos em pasta temporária.
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-ct-anexo-'))
(PASTA / 'zz_ct_anexo_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ct-anexo'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ct-anexo-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_ct_anexo_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from communications.models import CommunicationGroup
from contestacao.models import (Contestation, ContestationCartDraft, ContestationHistory, ExclusionRecord,
                                ExclusionSyncBatch, RespostaNaoContesta, TipoBase)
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


def foto(nome='evidencia.jpg'):
    return SimpleUploadedFile(nome, b'\xff\xd8\xff\xe0zz-evidencia' + bytes(range(64)), content_type='image/jpeg')


def novo(u, primeiro, ultimo, **k):
    k.setdefault('hierarchy', 'PADRAO')
    return User.objects.create_user(username=f'zzeq.{u}', email=f'zzeq.{u}@exemplo-teste.local',
                                    password='S3nha!teste', first_name=primeiro, last_name=ultimo, **k)


# --- Cenário ---------------------------------------------------------------
loja = Sector.objects.create(name='Loja ZZ Equipe')
outra_loja = Sector.objects.create(name='Loja ZZ Outra')
chefe = novo('chefe', 'Chefe', 'Central', hierarchy='SUPERADMIN', is_superuser=True, is_staff=True)
gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES', defaults={'created_by': chefe})
gerente = novo('gerente', 'Gerson', 'Gerente', sector=loja)
gerente.communication_groups.add(gerentes)
gerente2 = novo('gerente2', 'Gilda', 'Subgerente', sector=loja)     # outro gerente da mesma loja
gerente2.communication_groups.add(gerentes)
gerente_fora = novo('gerentefora', 'Otto', 'Gerente', sector=outra_loja)
gerente_fora.communication_groups.add(gerentes)
ana = novo('ana', 'Ana', 'Vendedora', sector=loja)
bruno = novo('bruno', 'Bruno', 'Vendedor', sector=loja)
carlos = novo('carlos', 'Carlos', 'Saiu', sector=loja, is_active=False)
dora = novo('dora', 'Dora', 'Outra', sector=outra_loja)

lote = ExclusionSyncBatch.objects.create(record_type=TipoBase.EXCLUSAO, record_count=10, created_by=chefe)
ContestationHistory.objects.create(action='synced', user=chefe, notes='ZZ sync do teste')


def venda(numero, vendedor, filial='ZZ EQUIPE'):
    return ExclusionRecord.objects.create(
        sync_batch=lote, filial=filial, vendedor=vendedor, receita=100 + numero, pilar='MOVEL',
        numero_venda=f'ZZE{numero}', data_venda='01/11/2026', nome_cliente=f'ZZ Cliente {numero}',
        record_type=TipoBase.EXCLUSAO)


a1, a2, a3, a4 = (venda(1, 'ANA VENDEDORA'), venda(2, 'ANA VENDEDORA'), venda(3, 'ANA VENDEDORA'),
                  venda(9, 'ANA VENDEDORA'))
b1, b2 = venda(4, 'BRUNO VENDÊDOR'), venda(5, 'BRUNO VENDÊDOR')      # acento: o nome é normalizado
c1 = venda(6, 'CARLOS SAIU')
f1 = venda(7, 'FULANO SEM CADASTRO')
d1 = venda(8, 'DORA OUTRA', filial='ZZ OUTRA')

cc = Client(); cc.force_login(chefe)
cg = Client(); cg.force_login(gerente)
cg2 = Client(); cg2.force_login(gerente2)
cgf = Client(); cgf.force_login(gerente_fora)
ca = Client(); ca.force_login(ana)
cb = Client(); cb.force_login(bruno)

from django.core.files.storage import FileSystemStorage, default_storage

REMOVER = '/contestacao/carrinho/rascunho/anexo/remover/'
SALVAR = '/contestacao/carrinho/rascunho/salvar/'


def salva(cliente, v, motivo='Venda instalada', arquivo=True):
    dados = {'exclusion_id': v.pk, 'reason': motivo}
    if arquivo:
        dados['attachment'] = foto()
    return cliente.post(SALVAR, dados).json()


def rascunho(u, v):
    return ContestationCartDraft.objects.filter(user=u, exclusion=v).first()


def item_da_lista(cliente, v):
    itens = cliente.get('/contestacao/carrinho/rascunho/').json()['items']
    return next((x for x in itens if x['exclusion_id'] == v.pk), None)


print('== remover ==')
salva(cg, a1)
nome = rascunho(gerente, a1).attachment.name
t('preparo: com anexo, a venda está pronta', item_da_lista(cg, a1)['situacao'] == 'pronta' and default_storage.exists(nome))
r = cg.post(REMOVER, {'exclusion_id': a1.pk})
t('remove', r.status_code == 200 and r.json()['success'] and r.json()['removido'], r.content[:200])
d = rascunho(gerente, a1)
t('a venda e o motivo continuam no carrinho', d is not None and d.reason == 'Venda instalada' and not d.attachment)
x = item_da_lista(cg, a1)
t('o carrinho diz que falta a evidência', x and not x['has_attachment'] and x['situacao'] == 'sem_evidencia', x)
t('o arquivo guardado é apagado', not default_storage.exists(nome))
r = cg.post(REMOVER, {'exclusion_id': a1.pk})
t('pedir de novo não dá erro', r.status_code == 200 and r.json()['success'] and not r.json()['removido'], r.content[:200])
salva(cg, a1)
t('anexar outro depois funciona', item_da_lista(cg, a1)['situacao'] == 'pronta')

salva(cg, a4, motivo='')
cg.post(REMOVER, {'exclusion_id': a4.pk})
t('sem motivo e sem anexo, não sobra item vazio no carrinho', rascunho(gerente, a4) is None)

print('== de quem é ==')
salva(cg2, a2)
r = cg.post(REMOVER, {'exclusion_id': a2.pk})
t('não mexe no carrinho de outra pessoa', bool(rascunho(gerente2, a2).attachment) and not r.json().get('removido'), r.content[:200])
t('venda que não existe', cg.post(REMOVER, {'exclusion_id': 'abc'}).status_code == 400)
t('só por POST', cg.get(REMOVER).status_code == 405)
t('sem login, não passa', Client().post(REMOVER, {'exclusion_id': a2.pk}).status_code in (302, 401, 403))

print('== arquivo usado por contestação enviada ==')
salva(cg, a3)
d = rascunho(gerente, a3)
enviada = Contestation.objects.create(exclusion=a4, requester=ana, reason='x', attachment=d.attachment)
cg.post(REMOVER, {'exclusion_id': a3.pk})
t('o rascunho solta o anexo, o arquivo da contestação fica', not rascunho(gerente, a3).attachment
  and default_storage.exists(enviada.attachment.name))
salva(cg, a3)
with mock.patch.object(FileSystemStorage, 'delete', side_effect=OSError('fora do ar')):
    r = cg.post(REMOVER, {'exclusion_id': a3.pk})
t('armazenamento fora do ar: o anexo sai do carrinho do mesmo jeito', r.status_code == 200 and not rascunho(gerente, a3).attachment)

print('== a tela ==')
h = cg.get('/contestacao/').content.decode()
t('a caixa do Sim diz o anexo e deixa remover (tabela e celular)', h.count(f'class="evidencia-atual" data-id="{b1.pk}"') == 2,
  h.count('evidencia-atual'))
t('o carrinho tem o botão', 'Remover anexo' in h and 'window.removerAnexo' in h and REMOVER in h)
js = '\n'.join(re.findall(r'<script>(.*?)</script>', h, re.S))
(PASTA / 'tela.js').write_text(js)
r = subprocess.run(['node', '--check', str(PASTA / 'tela.js')], capture_output=True, text=True)
t('o JavaScript da tela é válido', r.returncode == 0, r.stderr[:300])

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
