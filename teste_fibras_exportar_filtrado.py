"""/fibras/export/filtrado/ (21/12/2026): botão "Exportar o filtrado" na lista do /fibras/.

Pedido: "em /fibras/ * Precisa ter um botão para exportar o que esta filtrado."

Cobre:
- o botão aparece na lista para quem tem "Exportar", levando os filtros da tela, e some de quem não tem;
- sem "Exportar" a URL barra;
- a planilha traz exatamente as vendas que a tabela mostra (PDV, vendedor, situação, B2B, período; sem período = mês
  da tela; "todos" = tudo), na mesma ordem, com as mesmas colunas do "Exportar todas as vendas";
- o gerente só exporta o que enxerga;
- a aba "Filtro" diz o que foi aplicado.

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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fibras-filtrado-'))
(PASTA / 'zz_fibras_filtrado_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbf'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbf-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fibras_filtrado_settings'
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
mais = Fibra.objects.create(numero_da_venda='ZZT0004', pdv='ZZ LOJA FIBRA', vendedor='JOAO VENDEDOR',
                            data_da_venda=hoje, valor=Decimal('70.00'), status=Fibra.STATUS_AGENDADO)
URL = '/fibras/export/filtrado/'


def planilha(resposta):
    wb = openpyxl.load_workbook(io.BytesIO(resposta.content))
    ws = wb['Vendas']
    linhas = list(ws.iter_rows(values_only=True))
    cab = list(linhas[0])
    return wb, cab, {l[0]: dict(zip(cab, l)) for l in linhas[1:]}




def tela(cliente, qs=''):
    r = cliente.get('/fibras/' + (f'?{qs}' if qs else ''))
    return [f.numero_da_venda for f in r.context['fibras']]


def baixar(cliente, qs=''):
    r = cliente.get(URL + (f'?{qs}' if qs else ''))
    if r.status_code != 200:
        return r, None, [], {}
    wb, cab, linhas = planilha(r)
    ordem = [l[0] for l in list(wb['Vendas'].iter_rows(values_only=True))[1:]]
    return r, wb, ordem, linhas


print('Botão')
h = cg.get('/fibras/?pdv=ZZ+LOJA+FIBRA&vendedor=JOAO').content.decode()
t('lista tem o botão "Exportar o filtrado" levando os filtros da tela',
  'href="/fibras/export/filtrado/?pdv=ZZ+LOJA+FIBRA&amp;vendedor=JOAO"' in h and 'Exportar o filtrado' in h)
h = cg.get('/fibras/').content.decode()
t('sem filtro o botão leva a lista como está', 'href="/fibras/export/filtrado/"' in h)
h = cv.get('/fibras/').content.decode()
t('sem "Exportar" o botão some', 'export/filtrado' not in h)
r = cv.get(URL)
t('sem "Exportar" a URL barra', r.status_code == 302, r.status_code)

print('Mesmo recorte da tela')
for rotulo, qs in (('sem filtro (mês da tela)', ''), ('PDV', 'pdv=ZZ+LOJA+FIBRA'), ('vendedor', 'vendedor=JOAO'),
                   ('situação', 'status=nao_localizado'), ('B2B', 'b2b=1'), ('todo o período', 'periodo=todos'),
                   ('período com datas', 'de=2025-03-01&ate=2025-03-31'),
                   ('PDV + todo o período', 'pdv=ZZ+LOJA+FIBRA&periodo=todos')):
    r, wb, ordem, linhas = baixar(cs, qs)
    na_tela = tela(cs, qs)
    t(f'{rotulo}: a planilha tem o que a tabela mostra, na mesma ordem', r.status_code == 200 and ordem == na_tela
      and na_tela, (r.status_code, ordem, na_tela))
r, wb, ordem, linhas = baixar(cs, 'status=cancelado')
t('situação Cancelado: só a cancelada', ordem == ['ZZT0002'], ordem)
r, wb, ordem, linhas = baixar(cs, 'periodo=todos')
t('todo o período inclui a venda antiga', 'ZZT0001' in ordem and len(ordem) == 4, ordem)
r, wb, ordem, linhas = baixar(cs)
t('sem filtro de período fica no mês da tela (a antiga não entra)', 'ZZT0001' not in ordem and 'ZZT0002' in ordem,
  ordem)
t('arquivo xlsx com nome de filtrado', 'spreadsheetml' in r['Content-Type']
  and 'fibras_filtradas_' in r['Content-Disposition'], r['Content-Disposition'])
_, cab_todas, _ = planilha(cs.get('/fibras/export/todas/'))
t('mesmas colunas do "Exportar todas as vendas"', list(wb['Vendas'].iter_rows(values_only=True))[0] == tuple(cab_todas))
n = linhas['ZZT0002']
t('com as informações da venda', n['Status'] == 'Cancelado' and n['Tipo'] == 'B2B' and n['Tratativas'] == 2, n)
t('e a aba de resumo', 'Resumo por status' in wb.sheetnames)

print('Aba Filtro')
r, wb, ordem, linhas = baixar(cs, 'pdv=ZZ+LOJA+FIBRA&vendedor=JOAO&periodo=todos')
t('tem a aba "Filtro"', 'Filtro' in wb.sheetnames, wb.sheetnames)
filtro = {l[0]: l[1] for l in wb['Filtro'].iter_rows(values_only=True) if l and l[0]}
t('diz o período, o PDV, o vendedor e quantas vendas', filtro.get('Período') == 'Todo o período'
  and filtro.get('PDV') == 'ZZ LOJA FIBRA' and filtro.get('Vendedor') == 'JOAO' and filtro.get('Vendas') == 2, filtro)
r, wb, ordem, linhas = baixar(cs, 'de=2025-03-01&ate=2025-03-31&status=instalado')
filtro = {l[0]: l[1] for l in wb['Filtro'].iter_rows(values_only=True) if l and l[0]}
t('período com datas e situação', filtro.get('Período') == 'março de 2025' and filtro.get('Situação') == 'Instalado',
  filtro)

print('Filtro da tabela no navegador (busca, contador, indicador)')
h = cs.get('/fibras/').content.decode()
t('a lista tem o formulário que leva as linhas visíveis', 'id="fbExportarForm"' in h and 'method="post"' in h
  and 'id="fbExportar"' in h and 'csrfmiddlewaretoken' in h[h.find('id="fbExportarForm"'):][:600])
cpost = Client(enforce_csrf_checks=False)
cpost.force_login(chefe)
r = cpost.post(URL + '?periodo=todos', {'ids': f'{mais.pk},{antiga.pk}', 'busca': 'joao', 'situacao': 'instalado',
                                        'indicador': 'cruz|Localizada'})
wb, cab, linhas = planilha(r)
ordem = [l[0] for l in list(wb['Vendas'].iter_rows(values_only=True))[1:]]
t('só as linhas visíveis, na ordem da tela', ordem == [x for x in tela(cs, 'periodo=todos') if x in ('ZZT0004', 'ZZT0001')]
  and len(ordem) == 2, ordem)
filtro = {l[0]: l[1] for l in wb['Filtro'].iter_rows(values_only=True) if l and l[0]}
t('a aba Filtro diz a busca, o contador e o indicador', filtro.get('Busca na tabela') == 'joao'
  and filtro.get('Contador clicado') == 'Instalado' and filtro.get('Indicador da validação') == 'Cruzamento: Localizada'
  and filtro.get('Vendas') == 2, filtro)
r = cpost.post(URL, {'ids': f'{antiga.pk}'})
wb, cab, linhas = planilha(r)
t('linha que não está no filtro do servidor não entra (antiga fora do mês)', list(linhas) == [], list(linhas))
r = cpost.post(URL + '?periodo=todos', {'ids': 'abc,,-1'})
t('ids inválidos não quebram (planilha vazia)', r.status_code == 200 and list(planilha(r)[2]) == [], r.status_code)
cgp = Client()
cgp.force_login(gerente)
r = cgp.post(URL + '?periodo=todos', {'ids': f'{fora.pk},{nova.pk}'})
t('o gerente não exporta venda de outra loja mesmo mandando o id', list(planilha(r)[2]) == ['ZZT0002'],
  list(planilha(r)[2]))
r = Client()
r.force_login(so_ver)
t('sem "Exportar" o POST barra', r.post(URL, {'ids': str(nova.pk)}).status_code == 302)

print('Recorte de quem exporta')
r, wb, ordem, linhas = baixar(cg, 'periodo=todos')
t('o gerente só exporta o que enxerga (sem a outra loja)', 'ZZT0003' not in ordem and ordem == tela(cg, 'periodo=todos'),
  ordem)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
