"""Contestação: extrair tudo o que foi contestado na base de exclusão e o topo novo das telas (28/12/2026).

Pedido: "em /contestacao/gerenciar - Preciso de uma opção para extrair tudo que foi contestado na base de exclusão; em
/contestacao/gerenciar e em /contestacao - Melhore essa visualização pois está ficando com muitos botões em cima".

Cobre: o Excel com a rodada atual, um mês ou todo o histórico; só a base de exclusão (contestação de valor fica de
fora); todas as situações; loja; escopo de quem baixa; texto que parece fórmula; período inválido e sem resultado; e,
nas telas, cada função que tinha botão no topo continua lá para quem podia usar, e só para quem podia.
Banco descartável; nada sai para a rede.
"""
import os
import pathlib
import re
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-ct-ext-'))
(PASTA / 'zz_ct_ext_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ct-ext'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ct-ext-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_ct_ext_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO

import requests
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.utils import timezone
from openpyxl import load_workbook

from communications.models import CommunicationGroup
from contestacao.models import Contestation, ContestationHistory, ExclusionRecord, ExclusionSyncBatch, TipoBase
from users.models import Sector, SystemConfig

User = get_user_model()
ok = fail = 0
URL = '/contestacao/gerenciar/extrair/'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


for nome in ('get', 'post', 'request'):
    mock.patch.object(requests, nome, side_effect=AssertionError('teste tentou sair para a rede')).start()

norte, sul, escritorio = (Sector.objects.create(name=n) for n in ('Loja Zz Norte', 'Loja Zz Sul', 'Zz Escritorio'))


def gente(login, nome, setor, hierarquia='PADRAO'):
    u = User.objects.create_user(username=f'zzex.{login}', email=f'zzex.{login}@exemplo-teste.local',
                                 password='S3nha!teste', first_name=nome, last_name='Zz', hierarchy=hierarquia)
    u.sectors.set([setor])
    User.objects.filter(pk=u.pk).update(sector=setor)
    u.refresh_from_db()
    c = Client()
    c.force_login(u)
    return u, c


chefe, c_chefe = gente('chefe', 'Chefe', escritorio, 'SUPERADMIN')
adm, c_adm = gente('adm', 'Adm', norte, 'ADMIN')
central, c_central = gente('central', 'Central', escritorio)
gerente, c_ger = gente('ger', 'Gerente', norte)
comum, c_comum = gente('comum', 'Comum', norte)
SystemConfig.get_config().contestacao_global_managers.add(central)
grupo = CommunicationGroup.objects.filter(name__iexact='GERENTES').first() or CommunicationGroup.objects.create(
    name='GERENTES', created_by=chefe)
gerente.communication_groups.add(grupo)

AGORA = timezone.now()
MES = timezone.localtime(AGORA)
ANTES = (MES.replace(day=1) - timedelta(days=80))
velho = ExclusionSyncBatch.objects.create(record_type=TipoBase.EXCLUSAO, record_count=1, created_by=chefe)
ExclusionSyncBatch.objects.filter(pk=velho.pk).update(created_at=ANTES)
lote = ExclusionSyncBatch.objects.create(record_type=TipoBase.EXCLUSAO, record_count=6, created_by=chefe)
pagamento = ExclusionSyncBatch.objects.create(record_type=TipoBase.PAGAMENTO, record_count=1, created_by=chefe)
ContestationHistory.objects.create(action='synced', user=chefe, notes='ZZ sync do teste')


def contestar(n, filial, situacao='pending', base=lote, quando=None, **extra):
    e = ExclusionRecord.objects.create(
        sync_batch=base, record_type=base.record_type, filial=filial, vendedor=f'ZZ Vendedor {n}', pilar='FIXA',
        receita=Decimal('100.50') + n, numero_venda=f'ZZV{n}', data_venda='05/12/2026', nome_cliente=f'ZZ Cliente {n}',
        cpf_cnpj='012.345.678-90', imei='012345678901234', observacao='ZZ excluída', plano_produto='ZZ Plano',
        recebido=Decimal('1') if base.record_type == TipoBase.PAGAMENTO else None)
    c = Contestation.objects.create(exclusion=e, requester=gerente, reason=extra.pop('reason', f'ZZ motivo {n}'),
                                    status=situacao, **extra)
    if quando:
        Contestation.objects.filter(pk=c.pk).update(created_at=quando)
    return c


contestar(1, 'ZZ NORTE')
contestar(2, 'ZZ NORTE', 'confirmed', payment_status='paid', reviewed_by=chefe, reviewed_at=AGORA, paid_at=AGORA,
          approval_mode='approved_and_contested', review_notes='ZZ parecer')
contestar(3, 'ZZ SUL', 'rejected', reviewed_by=chefe, reviewed_at=AGORA)
contestar(4, 'ZZ SUL', 'denied', reason='=1+1')
contestar(5, 'ZZ SUL', base=velho, quando=ANTES)
contestar(6, 'ZZ SUL', base=pagamento)
ExclusionRecord.objects.create(sync_batch=lote, filial='ZZ NORTE', vendedor='ZZ Sem', pilar='FIXA', numero_venda='ZZV9')


def baixar(cli, **q):
    r = cli.get(URL, q)
    if r.status_code != 200:
        return r, [], []
    aba = load_workbook(BytesIO(r.content)).active
    linhas = [list(l) for l in aba.iter_rows(values_only=True)]
    return r, linhas[0], [dict(zip(linhas[0], l)) for l in linhas[1:]]


def vendas(linhas):
    return sorted(l['Nº da Venda'] for l in linhas)


print('== A extração ==')
r, cab, linhas = baixar(c_chefe)
t('baixa um Excel', r.status_code == 200 and 'spreadsheetml' in r['Content-Type'] and '.xlsx' in r['Content-Disposition'],
  (r.status_code, r.get('Content-Disposition')))
t('sem escolher nada: a rodada atual, em todas as situações', vendas(linhas) == ['ZZV1', 'ZZV2', 'ZZV3', 'ZZV4'], vendas(linhas))
t('contestação de valor e venda não contestada ficam de fora', not {'ZZV6', 'ZZV9'} & set(vendas(linhas)))
t('as colunas da base vêm primeiro', cab[:7] == ['Filial', 'Vendedor', 'Receita', 'Pilar', 'Gerente', 'Coordenação',
                                                'Nº da Venda'], cab[:7])
por = {l['Nº da Venda']: l for l in linhas}
t('valor é número, data é data e documento não perde o zero', por['ZZV1']['Receita'] == 101.5
  and isinstance(por['ZZV1']['Contestada em'], datetime) and por['ZZV1']['CPF/CNPJ'] == '012.345.678-90'
  and por['ZZV1']['IMEI'] == '012345678901234', por['ZZV1'])
t('a decisão e o pagamento', (por['ZZV2']['Situação'], por['ZZV2']['Pagamento'], por['ZZV2']['Decisão'],
                              por['ZZV2']['Parecer do gestor'], por['ZZV2']['Gestor']) ==
  ('Confirmada', 'Pago', 'Aprovar e Contestar', 'ZZ parecer', 'Chefe Zz'), por['ZZV2'])
t('pendente não mostra decisão', not por['ZZV1']['Decisão'] and por['ZZV1']['Situação'] == 'Pendente')
celula = next(c for l in load_workbook(BytesIO(r.content)).active.iter_rows() for c in l if c.value == '=1+1')
t('texto que parece fórmula sai como texto', celula.data_type == 's', celula.data_type)

r, _c, linhas = baixar(c_chefe, periodo='tudo')
t('todo o histórico', vendas(linhas) == ['ZZV1', 'ZZV2', 'ZZV3', 'ZZV4', 'ZZV5'] and 'historico' in r['Content-Disposition'],
  (vendas(linhas), r['Content-Disposition']))
r, _c, linhas = baixar(c_chefe, periodo=f'{ANTES:%Y-%m}')
t('só um mês', vendas(linhas) == ['ZZV5'] and f'{ANTES:%Y-%m}' in r['Content-Disposition'], vendas(linhas))
t('uma loja', vendas(baixar(c_chefe, loja='ZZ SUL')[2]) == ['ZZV3', 'ZZV4'])
t('período inválido cai na rodada atual', len(baixar(c_chefe, periodo='bobagem')[2]) == 4
  and len(baixar(c_chefe, periodo='2026-13')[2]) == 4)
r = c_chefe.get(URL, {'loja': 'ZZ NADA'})
t('sem nada para extrair: avisa em vez de baixar vazio', r.status_code == 302 and r.url == '/contestacao/gerenciar/'
  and any('Nenhuma' in str(m) for m in get_messages(r.wsgi_request)))
t('ADMIN leva só as lojas dele', vendas(baixar(c_adm, periodo='tudo')[2]) == ['ZZV1', 'ZZV2'], vendas(baixar(c_adm, periodo='tudo')[2]))
t('gestor global leva todas', len(baixar(c_central)[2]) == 4)
t('gerente e consultor não baixam', all(c.get(URL).status_code == 302 for c in (c_ger, c_comum)))
t('sem login não baixa', Client().get(URL).status_code == 302)
with_q = __import__('django.test.utils', fromlist=['CaptureQueriesContext']).CaptureQueriesContext
from django.db import connection
with with_q(connection, ) as a:
    baixar(c_chefe)
for n in range(20, 40):
    contestar(n, 'ZZ SUL', reviewed_by=chefe)
with with_q(connection) as b:
    baixar(c_chefe)
t('o número de consultas não cresce com as linhas', len(b) <= len(a), (len(a), len(b)))


def pag(cli, url, **q):
    r = cli.get(url, q)
    return r.content.decode() if r.status_code == 200 else f'[{r.status_code}]'


def abas(h):
    return re.findall(r'data-ct-aba="(\w+)"', h)


def no_topo(h):
    """Botões e links soltos no topo, fora das abas e do menu."""
    topo = h.split('data-ct-acoes')[1].split('</header>')[0] if 'data-ct-acoes' in h else ''
    return len(re.findall(r'<(?:a|button) ', re.sub(r'(?s)<details.*?</details>', '', topo)))


print('== /contestacao/gerenciar/ ==')
G = '/contestacao/gerenciar/'
h = pag(c_chefe, G)
t('tem o botão e a janela de extrair', 'data-ct-abre="ctExtrair"' in h and f'action="{URL}"' in h)
t('a janela diz quantas são na rodada', re.search(r'Rodada atual[^<]*\(24\)', h) is not None)
t('e oferece os meses e o histórico', f'value="{ANTES:%Y-%m}"' in h and 'value="tudo"' in h)
t('no máximo dois botões no topo', 0 < no_topo(h) <= 2, no_topo(h))
t('as telas do módulo viraram abas', abas(h) == ['exclusoes', 'valores', 'gerenciar', 'vivo', 'minhas', 'historico', 'dashboard'], abas(h))
t('liberar para refazer e gestores continuam', '/contestacao/gerenciar/liberar-refazer/' in h
  and '/contestacao/gerenciar/liberar-gestor-global/' in h)
t('contestações antigas com a contagem', 'Contestações antigas (1)' in h)
t('gestores liberados só para quem pode', 'liberar-gestor-global' not in pag(c_adm, G))
t('as seis situações continuam', all(f'?status={s}' in h for s in ('pending', 'awaiting_manager', 'confirmed', 'rejected', 'denied', '"'))
  or all(f'?status={s}' in h for s in ('pending', 'awaiting_manager', 'confirmed', 'rejected', 'denied', '&')))
t('mês de abertura só onde ele vale (Todas)', 'type="month"' not in h and 'type="month"' in pag(c_chefe, G, status=''))
velhas = pag(c_chefe, G, antigas='1')
t('nas antigas, trocar de situação ou abrir a loja continua nas antigas', re.search(r'\?status=confirmed[^"]*antigas=1', velhas) is not None
  and re.search(r'setor=ZZ[^"]*antigas=1', velhas) is not None)
t('e dá para voltar ao mês atual', 'Voltar ao mês atual' in velhas)
esp = pag(c_chefe, G, filial='ZZ SUL')
t('o filtro de loja acompanha as situações', re.search(r'\?status=confirmed&(amp;)?filial=ZZ(\+|%20)SUL', esp) is not None)

print('== /contestacao/ ==')
C = '/contestacao/'
h = pag(c_chefe, C)
t('SUPERADMIN: abas', abas(h) == ['exclusoes', 'valores', 'gerenciar', 'vivo', 'minhas', 'historico', 'dashboard'], abas(h))
t('no máximo dois botões no topo', no_topo(h) <= 2, no_topo(h))
t('o menu tem tudo o que era botão', all(x in h for x in (
    'action="/contestacao/sincronizar/"', 'action="/contestacao/atualizar/"', '/contestacao/liberar-setor/',
    'data-ct-quadro="estenderPrazo"', '/contestacao/resumo-whatsapp/', 'Contestações antigas (1)')))
t('sincronizar e atualizar pedem confirmação', h.count('data-ct-confirma=') == 2 and 'this.form.submit()' not in h)
h = pag(c_adm, C)
t('ADMIN: sem o que é do SUPERADMIN', not any(x in h for x in ('resumo-whatsapp', 'data-ct-quadro="estenderPrazo"', '/contestacao/liberar-setor/'))
  and 'action="/contestacao/sincronizar/"' in h)
h = pag(c_ger, C)
t('gerente: só as telas dele', abas(h) == ['exclusoes', 'valores', 'minhas'], abas(h))
t('gerente: sem menu de gestão, com as antigas à mão', 'action="/contestacao/sincronizar/"' not in h and 'Contestações antigas' in h)
h = pag(c_chefe, C, antigas='1')
t('nas antigas, volta ao atual', 'Voltar ao atual' in h)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
