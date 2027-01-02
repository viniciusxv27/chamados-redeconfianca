"""Planos em /vendas/nova/ (02/01/2027).

Pedido: "No SUPERADMIN aparece todos os planos, No da galera não, ajuste para aparecer em todos".

Cobre: a lista da página é a mesma para todo cargo que lança venda; /vendas/api/planos/ traz a lista de agora (o plano cadastrado
com a tela já aberta) e é recusada a quem não lança; nada disso fica guardado no navegador. Banco descartável.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-planos-lista-'))
(PASTA / 'zz_vendas_planos_lista_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-planos-lista'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-planos-lista-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_planos_lista_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
import json  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402

from users.models import Sector  # noqa: E402
from vendas.models import AcessoVendas, Plano, ServicoAdicional  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    ok, fail = ok + bool(cond), fail + (not cond)
    print(f'  OK   {nome}' if cond else f'  FALHA {nome} {extra}')


loja = Sector.objects.create(name='Loja ZZ')
SEGS = ['POS', 'CONTROLE', 'PRE', 'EMPRESAS', 'FIBRA']
for i in range(60):
    Plano.objects.create(nome=f'ZZ Plano {i}', segmentacao=SEGS[i % 5], valor=10 + i)
Plano.objects.create(nome='ZZ Inativo', segmentacao='POS', valor=1, ativo=False)
ServicoAdicional.objects.create(tipo='SVA', nome='ZZ Adicional', valor=5)
clientes = {}
for h in ('SUPERADMIN', 'ADMIN', 'ADMINISTRATIVO', 'SUPERVISOR', 'PADRAO'):
    u = User.objects.create_user(username=f'zz.{h.lower()}', email=f'zz.{h.lower()}@exemplo-teste.local', password='S3nha!teste', first_name=h, hierarchy=h, sector=loja)
    if h != 'SUPERADMIN':
        AcessoVendas.objects.create(user=u, permissoes=['modulo.ver', 'vendas.lancar'])
    clientes[h] = Client()
    clientes[h].force_login(u)


def da_pagina(c):
    r = c.get('/vendas/nova/')
    return json.loads(re.search(r'<script id="slvDados" type="application/json">(.*?)</script>', r.content.decode(), re.S).group(1)), r


print('A mesma lista para todos')
listas = {h: da_pagina(c)[0] for h, c in clientes.items()}
t('os 60 planos ativos chegam a todo cargo, e o inativo a ninguém', {h: len(x['planos']) for h, x in listas.items()} == dict.fromkeys(clientes, 60)
  and 'ZZ Inativo' not in str(listas), {h: len(x['planos']) for h, x in listas.items()})
t('iguais aos do SUPERADMIN, plano a plano', all((x['planos'], x['adicionais']) == (listas['SUPERADMIN']['planos'], listas['SUPERADMIN']['adicionais']) for x in listas.values()))

print('Plano cadastrado com a tela aberta')
novo = Plano.objects.create(nome='ZZ Controle BTL', segmentacao='CONTROLE', valor=45)
apis = {h: c.get('/vendas/api/planos/') for h, c in clientes.items()}
t('a busca da tela aberta traz o plano novo para todo cargo', all(any(p['id'] == novo.pk and p['valor'] == '45.00' for p in r.json()['planos']) for r in apis.values()))
t('com o mesmo formato da página', all(r.json()['planos'] == da_pagina(clientes['PADRAO'])[0]['planos'] and r.json()['adicionais'] == listas['PADRAO']['adicionais'] for r in apis.values()))
t('a página e a busca não ficam guardadas no navegador', all('no-store' in r['Cache-Control'] for r in (*apis.values(), da_pagina(clientes['PADRAO'])[1])))
fora = User.objects.create_user(username='zz.fora', email='zz.fora@exemplo-teste.local', password='S3nha!teste', first_name='Fora', hierarchy='PADRAO', sector=loja)
AcessoVendas.objects.create(user=fora, permissoes=['modulo.ver'])
cf = Client()
cf.force_login(fora)
t('quem não lança venda não recebe a lista', cf.get('/vendas/api/planos/', HTTP_ACCEPT='application/json').status_code in (302, 403))
t('nem quem não entrou', Client().get('/vendas/api/planos/').status_code in (302, 401, 403))
h = clientes['PADRAO'].get('/vendas/nova/').content.decode()
t('a tela busca de novo ao escolher o serviço, ao voltar para a aba e de tempos em tempos', "'/vendas/api/planos/'" in h and all(
    x in h for x in ("addEventListener('visibilitychange'", "addEventListener('pageshow'", 'atualizarPlanos(5000)', 'setInterval(function () { if (!document.hidden) atualizarPlanos(0); }')))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
