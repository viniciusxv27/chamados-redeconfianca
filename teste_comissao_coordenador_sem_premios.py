"""Comissão (01/12/2026): no "Detalhamento por Pilar" do coordenador saem P. Individual e P. Coletiva.

Pedido: "em /users/commission/ na visão de coordenador, no card Detalhamento por Pilar, somente para o
coordenador, retire P.INDIVIDUAL e P.COLETIVA". Consultor e gerente continuam com as duas colunas.

Banco sqlite descartável; planilha dublê (nada baixa do OneDrive).
Rodar: venv/bin/python teste_comissao_coordenador_sem_premios.py
"""
import os
import pathlib
import re
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-coord-premios-'))
(PASTA / 'zz_coord_premios_settings.py').write_text(f"""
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
STORAGES = {{'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
            'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}}}
DEBUG = False
ALLOWED_HOSTS = ['testserver']
CACHES = {{'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cp'}},
          'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cp2'}}}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_coord_premios_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

from users import commission_views as cv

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


chefe = User.objects.create_user(username='zz.cp.chefe', email='zz.cp.chefe@exemplo-teste.local', password='x',
                                 first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
coord = User.objects.create_user(username='zz.cp.coord', email='zz.cp.coord@exemplo-teste.local', password='x',
                                 first_name='ZZCOORD', last_name='Teste', hierarchy='ADMIN')
cn = User.objects.create_user(username='zz.cp.cn', email='zz.cp.cn@exemplo-teste.local', password='x',
                              first_name='ZZCN', last_name='Teste', hierarchy='PADRAO')

linha = {'NOME': 'ZZCOORD', 'PDV': 'GLÓRIA', 'COORDENADOR (A)': 'GRANDE VITÓRIA'}
for key in ('MOVEL', 'FIXA', 'SMART', 'ELETRO', 'ESSEN', 'SEG', 'SVA'):
    for n in (1, 2, 3):
        linha[f'%ATING_{key}_{n}'] = 0.95


def detalhamento(html):
    inicio = html.index('Detalhamento por Pilar')
    return html[inicio:html.index('</table>', inicio)]


c = Client()
c.force_login(chefe)
comuns = [mock.patch.object(cv, 'fetch_excel_data', return_value={'success': True, 'data': dict(linha)}),
          mock.patch.object(cv, 'fetch_metas_por_pilar_coordenador', return_value={}),
          mock.patch.object(cv, 'fetch_metas_por_pilar', return_value={}),
          mock.patch.object(cv, 'fetch_iq_data', return_value={'iq_movel': 0, 'iq_fixa': 0}),
          mock.patch.object(cv, 'fetch_vendas_data', return_value={'success': True, 'vendas': []}),
          mock.patch.object(cv, 'is_user_gerente', return_value=False)]
for m in comuns:
    m.start()

print('== COORDENADOR ==')
with mock.patch.object(cv, 'is_user_coordenador', side_effect=lambda u: u.pk == coord.pk):
    r = c.get(f'/users/commission/?user={coord.id}')
html = r.content.decode()
t('a página do coordenador abre', r.status_code == 200, r.status_code)
tabela = detalhamento(html)
t('sem a coluna P. Individual', 'P. Individual' not in tabela)
t('sem a coluna P. Coletiva', 'P. Coletiva' not in tabela)
t('Comissão, Hunter, IQ e Total continuam', all(x in tabela for x in ('Comissão', 'Hunter', 'IQ', 'Total')))
cabecalho = tabela[tabela.index('<thead>'):tabela.index('</thead>')]
colunas = cabecalho.count('<th ')
t('6 colunas no cabeçalho', colunas == 6, colunas)
linhas_corpo = re.findall(r'<tr class="hover:bg-purple-50.*?</tr>', tabela, re.S)
t('cada pilar com 6 células', linhas_corpo and all(l.count('<td') == 6 for l in linhas_corpo),
  [l.count('<td') for l in linhas_corpo])
subtotal = re.search(r'Subtotal Pilares.*?</tr>', tabela, re.S).group(0)
t('subtotal com as mesmas 6 colunas (rótulo + 5)', subtotal.count('<td') == 5, subtotal.count('<td'))
t('linhas de acelerador e total ocupam a largura certa', 'colspan="5"' in tabela and 'colspan="4"' in tabela
  and 'colspan="7"' not in tabela)

print('\n== CONSULTOR (NÃO MUDA) ==')
with mock.patch.object(cv, 'is_user_coordenador', return_value=False):
    r = c.get(f'/users/commission/?user={cn.id}')
tabela = detalhamento(r.content.decode())
t('a página do consultor abre', r.status_code == 200, r.status_code)
t('consultor segue com P. Individual e P. Coletiva', 'P. Individual' in tabela and 'P. Coletiva' in tabela)
cabecalho = tabela[tabela.index('<thead>'):tabela.index('</thead>')]
t('8 colunas no cabeçalho', cabecalho.count('<th ') == 8, cabecalho.count('<th '))
t('acelerador com colspan 7', 'colspan="7"' in tabela and 'colspan="6"' in tabela)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
