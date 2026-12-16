"""/financeiro/receber/vendas/ (16/12/2026): as vendas de /vendas/ com Agora Cred, Renova Vini ou Renova Alied.

Uma linha por valor a receber; filtros, recorte de loja, título de mesmo contrato/pedido, lançar já preenchido e Excel.
Roda num sqlite descartável.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fin-recvendas-'))
(PASTA / 'zz_fin_recvendas_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-frv'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-frv-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fin_recvendas_settings'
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
from io import BytesIO

from django.utils import timezone
from openpyxl import load_workbook

from financeiro import receber_vendas
from financeiro.models import AcessoFinanceiro, LogFinanceiro, PlanoConta, Titulo
from users.models import Sector
from vendas.models import PagamentoVenda, Venda, VendaProduto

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


gloria, serra = Sector.objects.create(name='Loja Glória'), Sector.objects.create(name='Loja Serra')


def usuario(nome, permissoes=(), lojas=(), hierarquia='PADRAO'):
    u = User.objects.create_user(username=f'zz-{nome}', email=f'{nome}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome.title(), last_name='Zz', sector=gloria, hierarchy=hierarquia)
    if permissoes:
        a = AcessoFinanceiro.objects.create(user=u, permissoes=list(permissoes), ativo=True)
        a.lojas.add(*lojas)
    c = Client(); c.force_login(u)
    return u, c


chefe, cs = usuario('super', hierarquia='SUPERADMIN')
so_ve, cv = usuario('ve', ['receber.ver'], [gloria])
_n, cn = usuario('nada')
_p, cp = usuario('pagador', ['pagar.ver'])
plano = PlanoConta.objects.filter(nome__icontains='agoracred', analitica=True).first() or PlanoConta.objects.create(
    codigo='1.99', nome='VENDA AGORACRED', tipo='RECEITA', analitica=True, ativa=True)
HOJE = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0)


def venda(cliente, loja, quando=HOJE, cpf='12345678909'):
    return Venda.objects.create(cliente_nome=cliente, cliente_cpf=cpf, loja=loja, vendedor=so_ve, data_venda=quando,
                                forma_pagamento='MISTO')


def produto(v, **k):
    return VendaProduto.objects.create(venda=v, nome_produto='ZZ Galaxy', valor_venda=D('1000'), **k)


v1 = venda('Ana Agora', gloria)
PagamentoVenda.objects.create(venda=v1, ordem=1, forma='AGORACRED', valor=D('800'), contrato='435971004')
PagamentoVenda.objects.create(venda=v1, ordem=2, forma='PIX', valor=D('200'))
produto(v1, renova_alied=True, renova_alied_valor=D('500'), renova_alied_pedido='TC887865')
v2 = venda('Beto Vini', serra)
produto(v2, renova_vini=True, renova_vini_valor=D('300'), renova_codigo='RV-001')
v3 = venda('Caio Pix', gloria)
PagamentoVenda.objects.create(venda=v3, forma='PIX', valor=D('1000')); produto(v3)
v4 = venda('Davi Antigo', gloria, HOJE - dt.timedelta(days=120))
PagamentoVenda.objects.create(venda=v4, forma='AGORACRED', valor=D('50'), contrato='111222333')
v5 = venda('Eva Excluída', gloria)
produto(v5, renova_alied=True, renova_alied_valor=D('70'), renova_alied_pedido='TC000777', d1_excluido=True)
titulo = Titulo.objects.create(tipo='RECEBER', descricao='AGORACRED - 435971004', numero_documento='435971004', valor=D('800'),
                               valor_baixado=D('800'), vencimento=HOJE.date(), status='QUITADO', loja=gloria, numero=77)
Titulo.objects.create(tipo='RECEBER', descricao='Cancelado TC887865', valor=D('1'), vencimento=HOJE.date(), status='CANCELADO')
Titulo.objects.create(tipo='PAGAR', descricao='TC887865', valor=D('1'), vencimento=HOJE.date())
URL = '/financeiro/receber/vendas/'


def linhas(c, **k):
    r = c.get(URL, k)
    return [(l['venda'].pk, l['tipo'], l['valor']) for l in r.context['linhas']], r


print('== LISTA ==')
l, r = linhas(cs)
t('uma linha por valor a receber; Pix não entra', sorted(l) == sorted([
    (v1.pk, 'AGORACRED', D('800')), (v1.pk, 'RENOVA_ALIED', D('500')), (v2.pk, 'RENOVA_VINI', D('300')),
    (v5.pk, 'RENOVA_ALIED', D('70'))]), l)
t('excluída no D-1 aparece, mas não soma', r.context['totais']['valor'] == D('1600') and 'Excluída no D-1' in r.content.decode(), r.context['totais'])
por = {(x['venda'].pk, x['tipo']): x for x in r.context['linhas']}
t('acha o título pelo contrato', por[(v1.pk, 'AGORACRED')]['titulo'] == titulo)
t('título cancelado ou a pagar não conta', por[(v1.pk, 'RENOVA_ALIED')]['titulo'] is None)
t('sem título soma o que falta lançar', r.context['totais']['sem_titulo'] == D('800'), r.context['totais'])

print('== FILTROS ==')
t('tipo', {x[1] for x in linhas(cs, tipo='RENOVA_VINI')[0]} == {'RENOVA_VINI'})
t('loja', {x[0] for x in linhas(cs, loja=serra.pk)[0]} == {v2.pk})
t('com título', [x[0] for x in linhas(cs, titulo='com')[0]] == [v1.pk])
t('sem título', (v1.pk, 'AGORACRED', D('800')) not in linhas(cs, titulo='sem')[0])
t('período', (v4.pk, 'AGORACRED', D('50')) in linhas(cs, de=(HOJE - dt.timedelta(days=130)).date().isoformat())[0])
t('busca pelo cliente', {x[0] for x in linhas(cs, q='beto')[0]} == {v2.pk})
t('busca pelo contrato e pelo pedido', linhas(cs, q='435971004')[0] and {x[0] for x in linhas(cs, q='tc887865')[0]} == {v1.pk})
t('busca por CPF com pontos', len(linhas(cs, q='123.456.789-09')[0]) == 4)
t('busca pelo nº da venda', {x[0] for x in linhas(cs, q=f'#{v2.pk}')[0]} == {v2.pk})
t('filtro estranho não quebra', cs.get(URL, {'de': 'x', 'loja': 'y', 'tipo': 'z', 'p': '99'}).status_code == 200)

print('== ACESSO ==')
t('só vê as lojas liberadas', {x[0] for x in linhas(cv)[0]} == {v1.pk, v5.pk})
t('pedir outra loja não abre', not linhas(cv, loja=serra.pk)[0])
t('quem não tem Contas a receber não entra', cn.get(URL).status_code == 302 and cp.get(URL).status_code == 302)
h = cv.get(URL).content.decode()
t('quem só vê não lança', 'lancar_venda=' not in h and 'lancar_venda=' in cs.get(URL).content.decode())
t('a aba aparece em A receber', URL in cv.get('/financeiro/receber/').content.decode())
t('e não em A pagar', URL not in cp.get('/financeiro/pagar/').content.decode())

print('== LANÇAR ==')
chave = por[(v1.pk, 'RENOVA_ALIED')]['chave']
r = cs.get('/financeiro/receber/', {'lancar_venda': chave, 'novo': '1'})
pre = r.context.get('pre')
t('abre preenchido', pre and pre.valor == D('500') and pre.numero_documento == 'TC887865' and pre.loja == gloria
  and pre.pessoa_nome == 'Ana Agora' and 'value="TC887865"' in r.content.decode(), pre)
v6 = venda('Gil Agora', gloria)
p2 = cs.get('/financeiro/receber/', {'lancar_venda': f"p-{PagamentoVenda.objects.create(venda=v6, forma='AGORACRED', valor=D('10'), contrato='999888777').pk}"}).context.get('pre')
v6.delete()
t('não fala em nota fiscal e volta para as vendas', 'Lançar a NF' not in cs.get('/financeiro/receber/', {'lancar_venda': chave, 'voltar': URL}).content.decode()
  and f'name="voltar" value="{URL}"' in cs.get('/financeiro/receber/', {'lancar_venda': chave, 'voltar': URL}).content.decode())
t('Agora Cred já vem com o plano de contas', p2 and p2.plano and 'agoracred' in p2.plano.nome.lower(), p2 and p2.plano)
t('chave inválida ou venda já com título: volta para a lista', all(
    cs.get('/financeiro/receber/', {'lancar_venda': c, 'voltar': URL + '?q=ana'}).url == URL + '?q=ana'
    for c in ('x-9', 'p-999', por[(v1.pk, 'AGORACRED')]['chave'])))
t('venda de loja não liberada não preenche', receber_vendas.previa(so_ve, por[(v2.pk, 'RENOVA_VINI')]['chave']) is None)
t('voltar só dentro do Financeiro', cs.get('/financeiro/receber/', {'lancar_venda': 'x-9', 'voltar': 'https://x.com'}).url == URL)
antes = Titulo.objects.count()
r = cs.post('/financeiro/receber/novo/', {'descricao': pre.descricao, 'pessoa_nome': pre.pessoa_nome, 'valor': '500,00',
            'numero_documento': pre.numero_documento, 'vencimento': HOJE.date().isoformat(), 'loja': gloria.pk, 'parcelas': '1'})
t('lança e a venda passa a ter título', Titulo.objects.count() == antes + 1
  and v1.pk in [x[0] for x in linhas(cs, titulo='com', tipo='RENOVA_ALIED')[0]])

print('== EXCEL ==')
r = cs.get(URL, {'exportar': 'xlsx', 'tipo': 'AGORACRED'})
f = load_workbook(BytesIO(r.content)).active
t('exporta com o filtro', f.max_row == 3 and f['B2'].value == v1.pk and float(f['J2'].value) == 800.0, [c.value for c in f[2]])
t('fica na rastreabilidade', LogFinanceiro.objects.filter(acao='EXPORTAR', descricao__icontains='venda').exists())

print('== CUSTO ==')
from django.db import connection
from django.test.utils import CaptureQueriesContext
with CaptureQueriesContext(connection) as q1:
    receber_vendas.listar(chefe, receber_vendas.filtros({}))
for i in range(30):
    x = venda(f'Zz {i}', gloria); produto(x, renova_alied=True, renova_alied_valor=D('1'), renova_alied_pedido=f'TCX{i:05d}')
with CaptureQueriesContext(connection) as q2:
    receber_vendas.listar(chefe, receber_vendas.filtros({}))
t('mais vendas não fazem mais consultas', len(q2) == len(q1), (len(q1), len(q2)))

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
