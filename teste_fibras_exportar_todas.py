"""/fibras/export/todas/ (17/12/2026): botão "Exportar todas as vendas".

Pedido: "Crie um botão para exportar todas as vendas do modulo de fibras, com o status delas, com todas as
informações".

Cobre:
- o botão aparece na lista e no relatório para quem tem "Exportar" e some de quem não tem;
- sem "Exportar" a URL barra;
- sai todo o período (inclusive venda antiga, fora do filtro da tela), só o que a pessoa enxerga;
- cada linha traz o status, quem mudou à mão, o que a Esteira diz, histórico, tratativas, cruzamento e o link;
- a aba "Resumo por status" soma vendas e valor;
- caractere de controle colado num campo não derruba o arquivo;
- o app baixa o mesmo arquivo pelo tipo "todas".

Roda num sqlite descartável; nada sai para a rede.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fibras-todas-'))
(PASTA / 'zz_fibras_todas_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbt'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbt-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fibras_todas_settings'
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

loja = Sector.objects.create(name='ZZ LOJA FIBRA')
outra = Sector.objects.create(name='ZZ OUTRA LOJA')
chefe = User.objects.create_user(username='zzt.super', email='zzt.super@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Ana', last_name='Chefe', sector=loja, hierarchy='SUPERADMIN')
gerente = User.objects.create_user(username='zzt.ger', email='zzt.ger@exemplo-teste.local', password='S3nha!teste',
                                   first_name='Gil', last_name='Gerente', sector=loja, hierarchy='PADRAO')
so_ver = User.objects.create_user(username='zzt.ver', email='zzt.ver@exemplo-teste.local', password='S3nha!teste',
                                  first_name='Vera', last_name='Vê', sector=loja, hierarchy='PADRAO')
AcessoFibras.objects.create(user=gerente, permissoes=completar(['loja.ver', 'exportar']))
AcessoFibras.objects.create(user=so_ver, permissoes=completar(['loja.ver']))

hoje = timezone.localdate()
antiga = Fibra.objects.create(
    numero_da_venda='ZZT0001', numero_protocolo='710001', cpf='090.260.267-57', cliente='Cliente Antigo',
    endereco='Rua A, 1', numero_acesso='27999990001', plano='Fibra 500', valor=Decimal('99.90'),
    pdv='ZZ LOJA FIBRA', adabas='L001', vendedor='JOAO VENDEDOR', data_da_venda=date(2025, 3, 10), pilar='FIXA',
    servico_tecnico='INSTALACAO', status=Fibra.STATUS_INSTALADO, status_manual=True,
    status_manual_em=timezone.now(), status_manual_por=chefe, status_planilha_raw='5.0 INSTALADO',
    etapa_instalacao='CONCLUIDA', sla_agenda='D+2', motivo_planilha='', retorno_myrella='Instalado ok\x07 sem pendência',
    status_cruzamento='Localizada', assertividade='Alta', ordem_vinculada='ORD-1', metodo_cruzamento='Protocolo exato',
    comentario_cruzamento='conferido',
)
nova = Fibra.objects.create(
    numero_da_venda='ZZT0002', cpf='12.345.678/0001-90', cliente='Empresa Nova', pdv='ZZ LOJA FIBRA',
    vendedor='OUTRA PESSOA', data_da_venda=hoje, valor=Decimal('150.00'), status=Fibra.STATUS_CANCELADO,
    data_agendamento=hoje + timedelta(days=2), agendamento_manual=True, agendamento_manual_por=gerente,
    agendamento_manual_em=timezone.now(),
)
fora = Fibra.objects.create(numero_da_venda='ZZT0003', pdv='ZZ OUTRA LOJA', vendedor='MAIS ALGUEM',
                            data_da_venda=hoje, valor=Decimal('80.00'), status=Fibra.STATUS_AGENDADO)
FibraStatusHistory.objects.create(fibra=antiga, status_anterior='pendente', status_novo='agendado', alterado_por=gerente)
FibraStatusHistory.objects.create(fibra=antiga, status_anterior='agendado', status_novo='instalado', alterado_por=chefe)
FibraIncidente.objects.create(fibra=nova, aberto_por=gerente, observacao='Cliente desistiu', resposta='Vamos ver',
                              status=FibraIncidente.STATUS_EM_TRATATIVA)
FibraIncidente.objects.create(fibra=nova, aberto_por=gerente, observacao='Primeira', status=FibraIncidente.STATUS_RESOLVIDO)

cs, cg, cv = Client(), Client(), Client()
cs.force_login(chefe)
cg.force_login(gerente)
cv.force_login(so_ver)
URL = '/fibras/export/todas/'


def planilha(resposta):
    wb = openpyxl.load_workbook(io.BytesIO(resposta.content))
    ws = wb['Vendas']
    linhas = list(ws.iter_rows(values_only=True))
    cab = list(linhas[0])
    return wb, cab, {l[0]: dict(zip(cab, l)) for l in linhas[1:]}


print('Botão')
h = cg.get('/fibras/').content.decode()
t('lista tem o botão para quem exporta', 'href="/fibras/export/todas/"' in h and 'Exportar todas as vendas' in h)
h = cg.get('/fibras/relatorio/').content.decode()
t('relatório também tem', 'href="/fibras/export/todas/"' in h)
h = cv.get('/fibras/').content.decode()
t('sem "Exportar" o botão some', 'export/todas' not in h)
r = cv.get(URL)
t('sem "Exportar" a URL barra', r.status_code == 302, r.status_code)

print('Arquivo do SUPERADMIN')
r = cs.get(URL + '?de=2026-12-01&ate=2026-12-31')
t('baixa xlsx', r.status_code == 200 and 'spreadsheetml' in r['Content-Type'] and
  'fibras_todas_as_vendas_' in r['Content-Disposition'], r.status_code)
wb, cab, linhas = planilha(r)
t('todas as vendas, todo o período (o filtro da tela não corta)', set(linhas) == {'ZZT0001', 'ZZT0002', 'ZZT0003'},
  list(linhas))
a = linhas['ZZT0001']
t('dados da venda', a['Cliente'] == 'Cliente Antigo' and a['CPF/CNPJ'] == '09026026757' and a['Tipo'] == 'B2C'
  and a['Valor'] == 99.9 and a['Data da Venda'] == '10/03/2025' and a['Loja ADABAS'] == 'L001', a)
t('status e quem mudou à mão', a['Status'] == 'Instalado' and a['Status definido à mão'] == 'Sim'
  and a['Status à mão por'] == 'Ana Chefe' and a['Status à mão em'], a)
t('o que a Esteira diz', a['Status pela Esteira'] == 'Instalado' and a['Status da Esteira (texto)'] == '5.0 INSTALADO'
  and a['Etapa instalação (Esteira)'] == 'CONCLUIDA' and a['SLA Agenda'] == 'D+2', a)
t('histórico de status', a['Mudanças de status'] == 2 and a['Última mudança por'] == 'Ana Chefe', a)
t('cruzamento', a['Cruzamento'] == 'Localizada' and a['ORDEM vinculada'] == 'ORD-1'
  and a['Comentário do cruzamento'] == 'conferido', a)
t('caractere de controle sai limpo', a['Retorno da Ilha'] == 'Instalado ok sem pendência', a['Retorno da Ilha'])
t('link da venda', (a['Link'] or '').endswith(f'/fibras/{antiga.pk}/'), a['Link'])
n = linhas['ZZT0002']
t('B2B e cancelada', n['Tipo'] == 'B2B' and n['Status'] == 'Cancelado', n)
t('agendamento à mão', n['Agendamento à mão'] == 'Sim' and n['Agendamento à mão por'] == 'Gil Gerente'
  and n['Data de agendamento'] == (hoje + timedelta(days=2)).strftime('%d/%m/%Y'), n)
t('tratativas', n['Tratativas'] == 2 and n['Tratativas abertas'] == 1
  and n['Última tratativa'] == 'Resolvido' and n['Última tratativa: observação'] == 'Primeira', n)
t('venda sem histórico fica zerada', linhas['ZZT0003']['Mudanças de status'] == 0
  and linhas['ZZT0003']['Status à mão por'] in (None, ''), linhas['ZZT0003'])
res = list(wb['Resumo por status'].iter_rows(values_only=True))
t('resumo por status', ('Instalado', 1, 99.9) in res and ('Cancelado', 1, 150.0) in res
  and ('Agendado', 1, 80.0) in res and res[-1] == ('Total', 3, 329.9), res)

print('Arquivo de quem vê só a loja')
r = cg.get(URL)
_, _, linhas = planilha(r)
t('só as da loja dele', set(linhas) == {'ZZT0001', 'ZZT0002'}, list(linhas))

print('App')
from api_mobile.modulos import fibras as mf

arq, nome, tipo = mf._planilha(gerente, 'tipo=todas')
wb = openpyxl.load_workbook(arq)
t('o app baixa o mesmo arquivo', nome.startswith('fibras_todas_as_vendas_') and wb['Vendas'].max_row == 3,
  (nome, wb['Vendas'].max_row))
try:
    mf._planilha(so_ver, 'tipo=todas')
    t('app barra quem não exporta', False)
except PermissionError:
    t('app barra quem não exporta', True)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
