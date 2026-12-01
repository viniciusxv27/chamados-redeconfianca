"""/fibras/ (01/12/2026): só pilar FIXA — Seguro e SVA da mesma venda não viram Fibra.

Pedido: "Está puxando vendas de Seguro e SVA, verifique se está puxando do banco do Vivo GO ou se veio da
planilha; se está puxando do banco, lembre que deve filtrar o pilar = FIXA".

Era do banco: a releitura por número da venda (antes de cada cruzamento) trazia todas as linhas da venda e a
última sobrescrevia a Fibra. Cobre: o filtro no SQL (por venda e por protocolo); a linha que vale (Fixa, e
entre as de Fixa a "Alta Banda Larga"); a releitura não troca a Fibra pelo Seguro/SVA; o comando que arruma
as já gravadas (só mostra sem --aplicar).

Banco descartável (sqlite, syncdb) e MySQL do Vivo GO dublê.
"""
import os
import pathlib
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fibras-pilar-'))
(PASTA / 'zz_fibras_pilar_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fibpil'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fibpil-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fibras_pilar_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import io
from datetime import date
from decimal import Decimal

import pymysql
import requests

from fibras import services
from fibras.models import Fibra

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
mock.patch.object(services, '_mysql_config', return_value={}).start()


def linha(venda, pilar, servico, plano, valor, protocolo='P1'):
    # ordem de _COLUNAS_VIVOGO
    return (venda, protocolo, '111.222.333-44', 'CLIENTE ZZ', 'RUA ZZ', '27999990000', plano, Decimal(valor),
            'ANCHIETA', 'VENDEDOR ZZ', date(2026, 11, 20), pilar, servico, '1', '')


BANCO = [
    linha('9001', 'FIXA', 'Alta Banda Larga', 'Vivo Fibra 500MB', '120.00'),
    linha('9001', 'SVA', 'SVA Móvel', 'Vivo Play', '30.00'),
    linha('9001', 'Seguros', 'Seguro', 'Seguro Celular', '25.00'),
    linha('9002', 'FIXA', 'Upgrade Fixa', 'Upgrade', '10.00'),
    linha('9002', 'FIXA', 'Alta Banda Larga', 'Vivo Fibra 1GB', '150.00'),
    linha('9003', 'Móvel', 'Alta Pós', 'Vivo Pós', '80.00'),
]
sqls = []


class Cursor:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=()):
        sqls.append(sql)
        so_fixa = "UPPER(`pilar`) = 'FIXA'" in sql
        ids = {str(a) for a in args}
        self.rows = [r for r in BANCO if (r[0] in ids or r[1] in ids) and (not so_fixa or r[11].upper() == 'FIXA')]

    def fetchall(self):
        return list(self.rows)


class Conexao:
    def cursor(self):
        return Cursor()

    def close(self):
        pass


mock.patch.object(pymysql, 'connect', lambda **k: Conexao()).start()

print('== 1) O SQL ==')
services.fetch_fibras_por_venda(['9001'])
t('por número da venda: só pilar FIXA', "UPPER(`pilar`) = 'FIXA'" in sqls[-1], sqls[-1][-120:])
services.fetch_fibras_by_protocols(['P1'])
t('por protocolo: só pilar FIXA', "UPPER(`pilar`) = 'FIXA'" in sqls[-1])
rows = services.fetch_fibras_por_venda(['9001', '9002', '9003'])
t('Seguro, SVA e Móvel não voltam do banco', {r['pilar'] for r in rows} == {'FIXA'}, {r['pilar'] for r in rows})

print('\n== 2) A LINHA QUE VALE ==')
escolhidas = services.linha_da_fibra_por_venda(rows)
t('uma por venda; com duas de Fixa, a "Alta Banda Larga"', escolhidas['9002']['plano'] == 'Vivo Fibra 1GB'
  and escolhidas['9001']['plano'] == 'Vivo Fibra 500MB' and '9003' not in escolhidas, {k: v['plano'] for k, v in escolhidas.items()})
misturadas = [dict(zip(services._CHAVES_VIVOGO, r)) for r in BANCO]
t('mesmo recebendo tudo, Seguro/SVA nunca são escolhidos',
  {v['pilar'] for v in services.linha_da_fibra_por_venda(misturadas).values()} == {'FIXA'})

print('\n== 3) A RELEITURA NÃO TROCA A FIBRA ==')
f1 = Fibra.objects.create(numero_da_venda='9001', status=Fibra.STATUS_AGENDADO, pilar='Fixa', servico_tecnico='Alta Banda Larga',
                          plano='Vivo Fibra 500MB', valor=Decimal('120'), data_da_venda=date(2026, 11, 20))
# Como ficaram gravadas antes da correção: a linha do SVA por cima da Fibra.
f2 = Fibra.objects.create(numero_da_venda='9002', status=Fibra.STATUS_AGENDADO, pilar='SVA', servico_tecnico='SVA Móvel',
                          plano='Vivo Play', valor=Decimal('30'), data_da_venda=date(2026, 11, 20))
services.atualizar_do_vivogo([f1.pk, f2.pk])
f1.refresh_from_db(); f2.refresh_from_db()
t('Fibra continua a Fibra (o SVA e o Seguro da mesma venda não sobrescrevem)', f1.pilar == 'FIXA' and f1.plano == 'Vivo Fibra 500MB'
  and f1.servico_tecnico == 'Alta Banda Larga', (f1.pilar, f1.plano))
t('a gravada errada volta a ser a Fibra', f2.pilar == 'FIXA' and f2.plano == 'Vivo Fibra 1GB' and f2.valor == Decimal('150'),
  (f2.pilar, f2.plano))
t('status não muda na releitura', f2.status == Fibra.STATUS_AGENDADO)

print('\n== 4) O COMANDO QUE ARRUMA AS GRAVADAS ==')
f3 = Fibra.objects.create(numero_da_venda='9001', status=Fibra.STATUS_AGENDADO, pilar='Seguros', servico_tecnico='Seguro',
                          plano='Seguro Celular', valor=Decimal('25'), data_da_venda=date(2026, 11, 20)) if False else None
Fibra.objects.filter(pk=f1.pk).update(pilar='Seguros', servico_tecnico='Seguro', plano='Seguro Celular')
f4 = Fibra.objects.create(numero_da_venda='9003', status=Fibra.STATUS_AGENDADO, pilar='Móvel', servico_tecnico='Alta Pós',
                          plano='Vivo Pós', valor=Decimal('80'), data_da_venda=date(2026, 11, 20))
saida = io.StringIO()
call_command('fibras_corrigir_pilar', stdout=saida)
texto = saida.getvalue()
f1.refresh_from_db()
t('sem --aplicar: só mostra', '2 Fibra(s) com pilar diferente de Fixa' in texto and 'Nada gravado' in texto
  and f1.pilar == 'Seguros', texto)
t('diz qual não tem Fixa no Vivo GO', 'sem Fixa no Vivo GO: venda 9003' in texto, texto)
saida = io.StringIO()
call_command('fibras_corrigir_pilar', '--aplicar', stdout=saida)
f1.refresh_from_db(); f4.refresh_from_db()
t('com --aplicar: regrava com a linha de Fixa', f1.pilar == 'FIXA' and f1.plano == 'Vivo Fibra 500MB', saida.getvalue())
t('a sem Fixa no Vivo GO fica como está (conferir à mão)', f4.pilar == 'Móvel')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
