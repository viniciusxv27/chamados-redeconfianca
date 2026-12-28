"""/financeiro/pagar/: calcular o imposto de renda ao lançar a despesa (28/12/2026).

Pedido: "Na hora de inserir uma despesa, ter a opção de calcular automaticamente o imposto de renda
(https://www27.receita.fazenda.gov.br/simulador-irpf/)".

Os valores esperados saíram do próprio simulador da Receita (cálculo mensal, ano-calendário 2026), em
28/12/2026. Roda num sqlite descartável.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fin-ir-'))
(PASTA / 'zz_fin_ir_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fir'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fir-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fin_ir_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

import datetime as dt
from decimal import Decimal as D

import requests
from django.utils import timezone

from financeiro.models import AcessoFinanceiro, Titulo, PlanoConta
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

gloria = Sector.objects.create(name='Loja Glória')
serra = Sector.objects.create(name='Loja Serra Sede')
escritorio = Sector.objects.create(name='Financeiro')


def usuario(nome, hierarquia='PADRAO', setor=escritorio):
    u = User.objects.create_user(username=f'zzir.{nome}', email=f'zzir.{nome}@exemplo-teste.local', password='S3nha!teste',
                                 first_name='ZZIR', last_name=nome, sector=setor, hierarchy=hierarquia)
    c = Client(); c.force_login(u)
    return u, c


chefe, cs = usuario('super', 'SUPERADMIN')
leitor, cl = usuario('leitor')
nada, cn = usuario('nada')

from financeiro import imposto_renda as ir

print('Igual ao simulador da Receita (mensal, 2026)')
# (rendimento, previdência, dependentes, pensão, outras) → (dedução usada, base, imposto, alíquota efetiva)
SIMULADOR = [
    (('1000', 0, 0, 0, 0), ('607.20', '392.80', '0.00', '0.00')),
    (('2428.80', 0, 0, 0, 0), ('607.20', '1821.60', '0.00', '0.00')),
    (('3036.01', 0, 0, 0, 0), ('607.20', '2428.81', '0.00', '0.00')),
    (('4800', 0, 0, 0, 0), ('607.20', '4192.80', '0.00', '0.00')),
    (('5000', 0, 0, 0, 0), ('607.20', '4392.80', '0.00', '0.00')),
    (('5000.01', 0, 0, 0, 0), ('607.20', '4392.81', '0.00', '0.00')),
    (('6000', 0, 0, 0, 0), ('607.20', '5392.80', '394.54', '6.57')),
    (('6500', '715', 1, 0, 0), ('904.59', '5595.41', '516.83', '7.95')),
    (('7000', 0, 0, 0, 0), ('607.20', '6392.80', '802.69', '11.46')),
    (('7350', 0, 0, 0, 0), ('607.20', '6742.80', '945.54', '12.86')),
    (('7350.01', 0, 0, 0, 0), ('607.20', '6742.81', '945.55', '12.86')),
    (('8000', '880', 2, 0, 0), ('1259.18', '6740.82', '945.00', '11.81')),
    (('10000', 0, 0, 0, 0), ('607.20', '9392.80', '1674.29', '16.74')),
    (('12345.67', '908.85', 1, '500', '100'), ('1698.44', '10647.23', '2019.26', '16.35')),
]
for (bruto, prev, dep, pensao, outras), esperado in SIMULADOR:
    r = ir.calcular(D(bruto), previdencia=D(prev), dependentes=dep, pensao=D(pensao), outras=D(outras), ano=2026)
    veio = tuple(str(r[k]) for k in ('deducao', 'base', 'imposto', 'aliquota_efetiva'))
    t(f'R$ {bruto} (INSS {prev}, {dep} dep., pensão {pensao}, outras {outras})', veio == esperado, (veio, esperado))
r = ir.calcular(D('6000'), ano=2026)
t('líquido = bruto − imposto', r['liquido'] == D('5605.46') and r['simplificado'] is True)
t('dedução maior que o rendimento não deixa base negativa', ir.calcular(D('500'), ano=2026)['base'] == D('0.00'))
t('ano sem tabela usa a última cadastrada e diz qual', ir.calcular(D('6000'), ano=2027)['tabela'] == 2026
  and ir.calcular(D('6000'), ano=2027)['imposto'] == D('394.54'))

print('Endereço do cálculo')
URL = '/financeiro/pagar/calcular-ir/'
AcessoFinanceiro.objects.create(user=leitor, permissoes=['pagar.ver'])
t('sem Financeiro: recusado', cn.post(URL, {'rendimento': '6000'}).status_code in (302, 403))
t('quem só vê, não lança: recusado', cl.post(URL, {'rendimento': '6000'}).status_code in (302, 403))
j = cs.post(URL, {'rendimento': '6.500,00', 'previdencia': '715,00', 'dependentes': '1', 'vencimento': '2026-12-30'}).json()
t('aceita o formato brasileiro', j.get('ok') and j['imposto'] == '516.83' and j['liquido'] == '5983.17' and j['deducao'] == '904.59', j)
t('traz a memória do cálculo para a observação', 'R$ 6.500,00' in j['memoria'] and 'R$ 516,83' in j['memoria'] and '2026' in j['memoria'], j.get('memoria'))
j = cs.post(URL, {'rendimento': '6000', 'vencimento': '2027-01-10'}).json()
t('vencimento em 2027 avisa que a tabela é a de 2026', j['tabela'] == 2026 and '2027' in j['aviso'], j)
for ruim in ({'rendimento': ''}, {'rendimento': 'abc'}, {'rendimento': '-5'}, {'rendimento': '6000', 'dependentes': '1,5'},
             {'rendimento': '6000', 'pensao': '-1'}, {'rendimento': '6000', 'dependentes': '999'}, {'rendimento': 'NaN'}, {'rendimento': '1e30'}):
    r = cs.post(URL, ruim)
    t(f'recusa {ruim}', r.status_code == 400 and r.json()['erro'], (r.status_code, r.content[:80]))
t('só POST', cs.get(URL).status_code == 405)

print('No formulário')
h = cs.get('/financeiro/pagar/').content.decode()
t('nova conta a pagar tem a calculadora', 'data-ir' in h and URL in h and 'Calcular imposto de renda' in h)
t('os campos da calculadora não vão no lançamento', 'name="ir_' not in h)
t('contas a receber não tem', 'data-ir-url' not in cs.get('/financeiro/receber/').content.decode())
plano = PlanoConta.objects.create(codigo='1.1', nome='ZZ Serviços', tipo='DESPESA', analitica=True)
r = cs.post('/financeiro/pagar/novo/', {'descricao': 'ZZ Autônomo', 'valor': '5.605,46', 'vencimento': '2026-12-30', 'plano': plano.id,
                                       'observacao': 'IR calculado', 'parcelas': '1'})
tt = Titulo.objects.filter(descricao='ZZ Autônomo').first()
t('lança pelo líquido normalmente', tt is not None and tt.valor == D('5605.46') and tt.observacao == 'IR calculado')

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
