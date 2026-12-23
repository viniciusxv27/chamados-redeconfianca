"""/fibras/ (23/12/2026): o filtro de PDV virou uma lista com todos os setores que têm "Loja" no nome.

Pedido: "No filtro de PDV coloque uma lista de select para ver todos os setore que contem "Loja"".

A venda guarda "CARAPICUIBA" e o setor se chama "Loja Carapicuíba": escolher a loja precisa achar a venda mesmo sem a
palavra "Loja" e sem o acento. Roda num sqlite descartável; nada sai para a rede.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fibras-pdv-'))
(PASTA / 'zz_fibras_pdv_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbp-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fibras_pdv_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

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


from unittest import mock as _mock

import requests
from django.utils import timezone

from fibras.models import AcessoFibras, Fibra, HistoricoAcessoFibras
import io
from decimal import Decimal
from datetime import date, timedelta

import openpyxl

from fibras.models import AcessoFibras, Fibra, FibraIncidente, FibraStatusHistory
from fibras.permissoes import completar


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


_mock.patch.object(requests, 'post', sem_rede).start()
_mock.patch.object(requests, 'get', sem_rede).start()

import re

for n in ('Loja Montserrat', 'Loja Carapicuíba', 'LOJA Grajaú', 'Loja Centro VIX', 'Loja Centro Vila Velha', 'Loja Águia',
          'Financeiro', 'SEDE ADMINISTRATIVA'):
    Sector.objects.create(name=n)
chefe = User.objects.create_user(username='zzp.super', email='zzp.super@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Ana', last_name='Chefe', hierarchy='SUPERADMIN')
cs = Client()
cs.force_login(chefe)
hoje = timezone.localdate()
for i, pdv in enumerate(('MONTSERRAT', 'CARAPICUIBA', 'CENTRO VIX', 'CENTRO VILA VELHA', 'SEDE ADMINISTRATIVA', 'Loja Montserrat')):
    Fibra.objects.create(numero_da_venda=f'ZZP{i}', pdv=pdv, vendedor='FULANO', data_da_venda=hoje, valor=Decimal('100'))


def vendas(pdv, url='/fibras/'):
    return sorted(f.numero_da_venda for f in cs.get(url, {'pdv': pdv}).context['fibras'])


def campo(params=None):
    h = cs.get('/fibras/', params or {}).content.decode()
    m = re.search(r'<select id="fPdv" name="pdv".*?</select>', h, re.S)
    return m.group(0) if m else ''


print('A lista')
c = campo()
nomes = re.findall(r'<option value="([^"]*)"', c)
t('o PDV é um select que começa em "Todas as lojas"', nomes[:1] == [''] and 'Todas as lojas' in c, c[:300])
t('traz todos os setores com "Loja", inclusive a que não tem venda, em ordem alfabética sem contar o acento',
  nomes[1:] == ['Loja Águia', 'Loja Carapicuíba', 'Loja Centro Vila Velha', 'Loja Centro VIX', 'LOJA Grajaú', 'Loja Montserrat'], nomes)
t('setor que não é loja fica de fora', 'Financeiro' not in c and 'SEDE' not in c)
t('sem filtro nada vem marcado', 'selected' not in c)

print('O filtro')
t('"Loja Montserrat" acha MONTSERRAT', vendas('Loja Montserrat') == ['ZZP0', 'ZZP5'], vendas('Loja Montserrat'))
t('acento não atrapalha: "Loja Carapicuíba" acha CARAPICUIBA', vendas('Loja Carapicuíba') == ['ZZP1'], vendas('Loja Carapicuíba'))
t('uma loja não puxa a outra de nome parecido', vendas('Loja Centro VIX') == ['ZZP2'], vendas('Loja Centro VIX'))
t('loja sem venda mostra a tabela vazia, não todas', vendas('LOJA Grajaú') == [], vendas('LOJA Grajaú'))
t('a escolhida volta marcada', re.search(r'<option value="Loja Montserrat" selected', campo({'pdv': 'Loja Montserrat'})) is not None)

print('Links antigos')
t('link antigo com "MONTSERRAT" funciona e marca a loja', vendas('MONTSERRAT') == ['ZZP0', 'ZZP5']
  and 'value="Loja Montserrat" selected' in campo({'pdv': 'MONTSERRAT'}))
t('link com pedaço do nome continua filtrando', vendas('CENTRO') == ['ZZP2', 'ZZP3'], vendas('CENTRO'))
c = campo({'pdv': 'SEDE ADMINISTRATIVA'})
t('valor fora da lista aparece marcado, para o filtro não ficar escondido',
  vendas('SEDE ADMINISTRATIVA') == ['ZZP4'] and '<option value="SEDE ADMINISTRATIVA" selected' in c, c)

print('Exportar o filtrado')
r = cs.get('/fibras/export/filtrado/', {'pdv': 'Loja Carapicuíba'})
linhas = list(openpyxl.load_workbook(io.BytesIO(r.content))['Vendas'].iter_rows(values_only=True))[1:]
t('a planilha sai só com a loja escolhida', [l[0] for l in linhas] == ['ZZP1'], linhas)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
