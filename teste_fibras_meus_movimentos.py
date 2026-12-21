"""/fibras/: "Meus movimentos" — quantas vendas a pessoa movimentou e quais movimentos fez (21/12/2026).

Pedido: "em /fibras/ * Mostre ao usuário quantos ela movimentou e qual movimentos fez".

Cobre:
- conta só o que a própria pessoa fez (FibraStatusHistory.alterado_por), não o dos outros;
- separa por tipo: status, agendamento, voltar a seguir a Esteira, cruzamento com a Esteira;
- vendas movimentadas (distintas) × movimentos;
- período: hoje, 7 dias, este mês, tudo;
- a lista mostra a venda, o cliente, de → para, o retorno e quando, com link para a ficha;
- o botão no topo do /fibras traz quantos movimentos ela fez hoje; sem acesso ao módulo, nada.

Banco sqlite descartável.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fmov-'))
(PASTA / 'zz_fmov_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fav'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fmov-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fmov_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from datetime import date, datetime, timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from fibras import movimentos as mv
from fibras.models import AcessoFibras, Fibra, FibraStatusHistory
from fibras.services import change_status, mudar_agendamento, seguir_esteira

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


User = get_user_model()
ela = User.objects.create_user(username='zz.ela', email='zz.ela@exemplo-teste.local', password='x', hierarchy='PADRAO',
                               first_name='Zz', last_name='Ela')
outro = User.objects.create_user(username='zz.outro', email='zz.o@exemplo-teste.local', password='x', hierarchy='PADRAO')
sem = User.objects.create_user(username='zz.sem', email='zz.sem@exemplo-teste.local', password='x', hierarchy='PADRAO')
for u in (ela, outro):
    AcessoFibras.objects.create(user=u, permissoes=['modulo.ver', 'rede.ver', 'status.alterar'])

n = [0]


def venda(status, cliente):
    n[0] += 1
    return Fibra.objects.create(numero_da_venda=f'ZZV{n[0]:03d}', cpf=f'9{n[0]:02d}', status=status,
                                data_da_venda=date.today(), pdv='ZZ LOJA', cliente=cliente, vendedor='Fulano')


v1 = venda(Fibra.STATUS_PENDENTE_AGENDAMENTO, 'Cliente Um')
v2 = venda(Fibra.STATUS_PENDENTE_AGENDAMENTO, 'Cliente Dois')
v3 = venda(Fibra.STATUS_PENDENTE_AGENDAMENTO, 'Cliente Tres')

change_status(v1, Fibra.STATUS_AGENDADO, changed_by=ela, retorno='ZZ cliente confirmou')
mudar_agendamento(v1, date.today() + timedelta(days=3), changed_by=ela)
change_status(v2, Fibra.STATUS_CANCELADO, changed_by=ela, retorno='')
seguir_esteira(v2, changed_by=ela, campos=('status',))
FibraStatusHistory.objects.create(fibra=v2, status_anterior=Fibra.STATUS_CANCELADO, status_novo=Fibra.STATUS_INSTALADO,
                                  alterado_por=ela, retorno='Esteira Vivo: INSTALADO')
change_status(v3, Fibra.STATUS_CANCELADO, changed_by=outro)
antigo = FibraStatusHistory.objects.create(fibra=v1, status_anterior=Fibra.STATUS_AGENDADO, status_novo=Fibra.STATUS_PROBLEMA,
                                           alterado_por=ela, retorno='ZZ antigo')
FibraStatusHistory.objects.filter(pk=antigo.pk).update(alterado_em=timezone.now() - timedelta(days=40))

print('== 1 · a conta ==')
r = mv.da_pessoa(ela, 'tudo')
t('6 movimentos dela em tudo', r['total'] == 6, r['total'])
t('em 2 vendas', r['vendas'] == 2, r['vendas'])
tipos = {x['chave']: x['n'] for x in r['por_tipo']}
t('por tipo: 3 de status, 1 de agendamento, 1 voltou à Esteira, 1 do cruzamento',
  tipos == {'status': 3, 'agendamento': 1, 'seguir': 1, 'cruzamento': 1}, tipos)
t('o do outro não entra', all(i['venda'] != v3.numero_da_venda for i in r['itens']), [i['venda'] for i in r['itens']])
t('mais recente primeiro', r['itens'][0]['quando'] >= r['itens'][-1]['quando'])
hoje = mv.da_pessoa(ela, 'hoje')
t('hoje: 5 (o de 40 dias atrás fica fora)', hoje['total'] == 5, hoje['total'])
t('7 dias e mês também deixam o antigo fora', mv.da_pessoa(ela, '7d')['total'] == 5 and mv.da_pessoa(ela, 'mes')['total'] == 5)
t('período desconhecido vira hoje', mv.da_pessoa(ela, 'xyz')['periodo'] == 'hoje')
item = next(i for i in r['itens'] if i['tipo'] == 'status' and i['retorno'] == 'ZZ cliente confirmou')
t('o item traz venda, cliente, de → para e retorno', item['venda'] == v1.numero_da_venda and item['cliente'] == 'Cliente Um'
  and item['de'] == 'Pendente agendamento' and item['para'] == 'Agendado' and item['fibra_id'] == v1.pk, item)

print('== 2 · as telas ==')
c = Client()
c.force_login(ela)
resp = c.get('/fibras/meus-movimentos/?periodo=tudo')
html = resp.content.decode()
t('o painel abre', resp.status_code == 200, resp.status_code)
t('mostra os números e a venda', '6' in html and v1.numero_da_venda in html and 'Cliente Um' in html, html[:300])
t('mostra o tipo e o de → para', 'Agendamento' in html and 'Pendente agendamento' in html and 'Agendado' in html)
t('link para a ficha', f'/fibras/{v1.pk}/' in html)
t('não mostra a venda do outro', v3.numero_da_venda not in html)
lista = c.get('/fibras/').content.decode()
t('o topo do /fibras tem o botão com os de hoje', 'id="fbMeusMov"' in lista and 'data-hoje="5"' in lista,
  [l for l in lista.split('\n') if 'fbMeusMov' in l][:2])
c.force_login(outro)
html = c.get('/fibras/meus-movimentos/?periodo=tudo').content.decode()
t('o outro vê só o dele', v3.numero_da_venda in html and 'Cliente Um' not in html)
c.force_login(sem)
resp = c.get('/fibras/meus-movimentos/')
t('sem acesso ao módulo, não abre', resp.status_code != 200, resp.status_code)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
