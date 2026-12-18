"""Busca do fornecedor em Contas a pagar (18/12/2026). Banco descartável; nada sai para a rede.

Pedido: "em /financeiro/pagar/ * Quando for digitando 'Fornecedor', ele busca os que ja foram e mostra as opções,
caso selecionar, deve preencher o CNPJ".
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-finfb-'))
(PASTA / 'zz_finfb_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-finfb'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-finfb-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_finfb_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment
from django.utils import timezone

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from financeiro import servicos
from financeiro.models import AcessoFinanceiro, Titulo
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


HOJE = timezone.localdate()
URL = '/financeiro/pagar/fornecedores/'


def titulo(nome, doc='', loja=None, tipo='PAGAR', n=1):
    for i in range(n):
        servicos.criar_titulos({'tipo': tipo, 'descricao': f'ZZ {nome} {i}', 'vencimento': HOJE + timedelta(days=i),
                                'valor': D('10.00'), 'loja': loja, 'pessoa_documento': doc, 'pessoa_nome': nome})


def pessoa(nome, hierarquia='PADRAO', **extra):
    return User.objects.create_user(username=f'zz.{nome}', email=f'zz.{nome}@exemplo-teste.local', password='S3nha!teste',
                                    first_name='ZZ', last_name=nome, hierarchy=hierarquia, **extra)


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


def lista(u, q=None):
    r = cliente(u).get(URL, {'q': q} if q is not None else {}, HTTP_ACCEPT='application/json')
    return r.json()['fornecedores'] if r.status_code == 200 else r.status_code


loja_a = Sector.objects.create(name='Loja ZZ A', adabas='ZZA1')
loja_b = Sector.objects.create(name='Loja ZZ B', adabas='ZZB1')
chefe = pessoa('chefe', 'SUPERADMIN')
so_a = pessoa('soa')
ac = AcessoFinanceiro.objects.create(user=so_a, permissoes=['pagar.editar'])
ac.lojas.add(loja_a)
so_banco = pessoa('banco')
AcessoFinanceiro.objects.create(user=so_banco, permissoes=['bancos.ver'])
so_rec = pessoa('rec')
AcessoFinanceiro.objects.create(user=so_rec, permissoes=['recorrentes.editar'])
fora = pessoa('fora')

CNPJ, FILIAL, CPF = '11222333000181', '11222333000262', '52998224725'
titulo('Imobiliária Água Clara', CNPJ, loja_a, n=3)
titulo('IMOBILIARIA  AGUA CLARA ', '', loja_a)            # o mesmo, sem CNPJ e escrito de outro jeito
titulo('Energia ZZ', CNPJ, loja_a)
titulo('Energia ZZ', FILIAL, loja_b, n=2)                 # duas filiais: cada CNPJ é uma opção
titulo('João Pintor', CPF, loja_b)
titulo('Sem Documento ME', '', loja_a)
titulo('Cliente Recebido', CNPJ, loja_a, tipo='RECEBER')
servicos.criar_despesa({'nome': 'ZZ Internet', 'tipo': 'Internet', 'loja': loja_a, 'valor_esperado': D('99.00'),
                        'dia_vencimento': 5, 'inicio': HOJE.replace(day=1), 'fornecedor': 'Provedor Recorrente',
                        'fornecedor_documento': '99888777000166'})

print('Lista')
todos = lista(chefe)
nomes = [f['nome'] for f in todos]
t('traz quem já foi usado em conta a pagar', {'Imobiliária Água Clara', 'Energia ZZ', 'João Pintor',
                                            'Sem Documento ME'} <= set(nomes), nomes)
t('e o fornecedor das despesas recorrentes', 'Provedor Recorrente' in nomes, nomes)
t('cliente de conta a receber não entra', 'Cliente Recebido' not in nomes, nomes)
agua = [f for f in todos if 'CLARA' in f['nome'].upper()]
t('o mesmo nome escrito de outro jeito vira uma opção só, com o CNPJ', len(agua) == 1 and agua[0]['documento'] == CNPJ
  and agua[0]['vezes'] == 4, agua)
t('o CNPJ vem formatado para preencher', agua[0]['documento_formatado'] == '11.222.333/0001-81', agua)
energia = [f for f in todos if f['nome'] == 'Energia ZZ']
t('filiais: uma opção por CNPJ', sorted(f['documento'] for f in energia) == [CNPJ, FILIAL], energia)
t('CPF também', next(f for f in todos if f['nome'] == 'João Pintor')['documento_formatado'] == '529.982.247-25')
t('sem documento aparece sem inventar', next(f for f in todos if f['nome'] == 'Sem Documento ME')['documento'] == '')
t('o mais usado vem primeiro', nomes[0] == 'Imobiliária Água Clara', nomes)

print('Busca')
t('sem acento e pedaço do nome', [f['nome'] for f in lista(chefe, 'agua cla')] == ['Imobiliária Água Clara'])
t('pelo CNPJ digitado com ou sem ponto', [f['documento'] for f in lista(chefe, '11.222.333/0002')] == [FILIAL],
  lista(chefe, '11.222.333/0002'))
t('nada parecido: lista vazia', lista(chefe, 'zzzzz') == [])

print('Quem vê')
meus = [f['nome'] for f in lista(so_a)]
t('liberado para uma loja: só os fornecedores dela', 'João Pintor' not in meus and 'Imobiliária Água Clara' in meus, meus)
t('… e só o CNPJ usado nela', [f['documento'] for f in lista(so_a, 'energia')] == [CNPJ], lista(so_a, 'energia'))
t('só recorrentes: vê os das recorrentes', [f['nome'] for f in lista(so_rec)] == ['Provedor Recorrente'], lista(so_rec))
t('sem Contas a pagar nem recorrentes: 403', lista(so_banco) == 403, lista(so_banco))
t('quem não é do Financeiro: 403', lista(fora) == 403, lista(fora))
t('sem login não responde', Client().get(URL).status_code in (302, 401, 403))

print('Telas')
html = cliente(chefe).get('/financeiro/pagar/').content.decode()
t('o campo Fornecedor busca', f'data-fornecedor-busca="{URL}"' in html and 'data-fornecedor-doc="pessoa_documento"' in html)
t('o script está na página', 'js/fornecedor-busca.js' in html)
t('em Contas a receber não', 'data-fornecedor-busca' not in cliente(chefe).get('/financeiro/receber/').content.decode())
pk = Titulo.objects.filter(tipo='PAGAR').first().pk
t('ao editar o título também', 'data-fornecedor-busca' in cliente(chefe).get(f'/financeiro/titulo/{pk}/').content.decode())
t('e em Despesas recorrentes', 'data-fornecedor-doc="fornecedor_documento"'
  in cliente(chefe).get('/financeiro/recorrentes/').content.decode())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
