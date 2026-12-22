"""Contestação (/contestacao/): o SUPERADMIN estende o prazo depois da sincronização da planilha.

22/12/2026. Pedido: "Permita o superadmin extender a data de contestação pós sincronização da planilha."

Cobre: três dias da sincronização continuam a regra; estender reabre a janela vencida para a rede inteira; só o
SUPERADMIN; data vazia, passada ou antes do prazo normal é recusada; voltar ao prazo normal; as duas bases são
independentes; a liberação avulsa da loja continua valendo; a sincronização nova supera a extensão antiga; o quadro só
aparece para o SUPERADMIN; o app recebe o prazo novo. Banco descartável; nada sai para a rede.
Rodar: venv/bin/python -u teste_contestacao_estender_prazo.py
"""
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-ct-prazo-'))
(PASTA / 'zz_ct_prazo_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ct-prazo'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ct-prazo-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_ct_prazo_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext

from communications.models import CommunicationGroup
from contestacao import equipe
from contestacao.models import (Contestation, ContestationCartDraft, ContestationHistory, ExclusionRecord,
                                ExclusionSyncBatch, RespostaNaoContesta, TipoBase)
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


def foto(nome='evidencia.jpg'):
    return SimpleUploadedFile(nome, b'\xff\xd8\xff\xe0zz-evidencia' + bytes(range(64)), content_type='image/jpeg')


def novo(u, primeiro, ultimo, **k):
    k.setdefault('hierarchy', 'PADRAO')
    return User.objects.create_user(username=f'zztp.{u}', email=f'zztp.{u}@exemplo-teste.local',
                                    password='S3nha!teste', first_name=primeiro, last_name=ultimo, **k)


# --- Cenário ---------------------------------------------------------------
# Nomes que não contêm um ao outro: o escopo casa setor e filial por pedaço do nome.
alfa = Sector.objects.create(name='Loja ZZ Alfa')
beta = Sector.objects.create(name='Loja ZZ Beta')
gama = Sector.objects.create(name='Loja ZZ Gama')
delta = Sector.objects.create(name='Loja ZZ Delta')
chefe = novo('chefe', 'Chefe', 'Central', hierarchy='SUPERADMIN', is_superuser=True, is_staff=True)
gerentes, _ = CommunicationGroup.objects.get_or_create(name='GERENTES', defaults={'created_by': chefe})
gerente = novo('gerente', 'Gerson', 'Gerente', sector=alfa)
gerente.communication_groups.add(gerentes)
supervisor = novo('supervisor', 'Silvia', 'Supervisora', hierarchy='SUPERVISOR', sector=gama)
supervisor.sectors.add(gama, delta)
ana = novo('ana', 'Ana', 'Vendedora', sector=alfa)


from datetime import timedelta

from django.utils import timezone

from api_mobile.modulos import contestacao_comum as cm
from contestacao import views as cv
from contestacao.models import LiberacaoContestacao, ProrrogacaoContestacao as P

lote = ExclusionSyncBatch.objects.create(record_type=TipoBase.EXCLUSAO, record_count=1, created_by=chefe)
ExclusionRecord.objects.create(sync_batch=lote, filial='ZZ ALFA', vendedor='ANA VENDEDORA', receita=50, pilar='MOVEL',
                               numero_venda='ZZP1', data_venda='01/10/2026', nome_cliente='ZZ Cliente', record_type=TipoBase.EXCLUSAO)
URL = '/contestacao/prazo/estender/'
agora = timezone.now()


def sincronizada(acao, quando):
    h = ContestationHistory.objects.create(action=acao, user=chefe, notes='ZZ sync')
    ContestationHistory.objects.filter(pk=h.pk).update(created_at=quando)
    return h


def cli(u):
    c = Client()
    c.force_login(u)
    return c


def estender(u, quando, base='EXCLUSAO', **k):
    valor = timezone.localtime(quando).strftime('%Y-%m-%dT%H:%M') if hasattr(quando, 'strftime') else quando
    return cli(u).post(URL, {'base': base, 'prazo': valor, **k}, follow=True)


print('\n== sem estender ==')
t('sem sincronização não há o que estender', 'Sincronize a planilha antes' in estender(chefe, agora + timedelta(days=5)).content.decode()
  and not P.objects.exists())
sinc = sincronizada('synced', agora - timedelta(days=5))
t('cinco dias depois a janela está fechada', cv._get_sync_window_state()['is_blocked'] and cv._get_sync_window_state(ana)['is_blocked'])

print('\n== quem pode e com que data ==')
for nome, u in (('gerente', gerente), ('supervisor', supervisor), ('vendedora', ana)):
    r = estender(u, agora + timedelta(days=5))
    t(f'{nome} não estende', not P.objects.exists() and 'Só o SUPERADMIN' in r.content.decode())
t('por GET não faz nada', cli(chefe).get(URL).status_code == 405)
for rot, quando, frase in (('vazia', '', 'Escolha a data'), ('que não é data', '2026-99-99T10:00', 'Escolha a data'),
                           ('no passado', agora - timedelta(hours=1), 'precisa ser no futuro')):
    t(f'data {rot} é recusada', frase in estender(chefe, quando).content.decode() and not P.objects.exists())

print('\n== estender ==')
novo_prazo = (agora + timedelta(days=4)).replace(second=0, microsecond=0)
r = estender(chefe, novo_prazo, motivo='ZZ planilha saiu no feriado')
h = r.content.decode()
p = P.objects.get()
t('grava a data, quem, o motivo e a sincronização', p.prazo == novo_prazo and p.criado_por == chefe and p.ativa
  and p.motivo == 'ZZ planilha saiu no feriado' and p.sincronizada_em is not None, vars(p))
t('a tela confirma', 'Contestação aberta para a rede até' in h)
for nome, u in (('a rede', None), ('a vendedora', ana), ('o gerente', gerente)):
    e = cv._get_sync_window_state(u)
    t(f'a janela reabre para {nome}, até a data nova', not e['is_blocked'] and e['sync_deadline_at'] == novo_prazo, e)
t('o app recebe o prazo novo', cm.janela(cv._get_sync_window_state(ana))['bloqueada'] is False)
t('a contestação de valores não muda', not P.da_base('PAGAMENTO'))
h = cli(chefe).get('/contestacao/').content.decode()
t('o quadro mostra o prazo estendido e o motivo', 'id="estenderPrazo"' in h and 'Voltar ao prazo normal' in h and 'ZZ planilha saiu' in h)
for nome, u in (('gerente', gerente), ('vendedora', ana)):
    t(f'{nome} não vê o quadro', 'estenderPrazo' not in cli(u).get('/contestacao/', follow=True).content.decode())

print('\n== mudar, liberação da loja e voltar ==')
maior = novo_prazo + timedelta(days=3)
estender(chefe, maior)
t('mudar de novo: vale a última e o histórico fica', P.objects.count() == 2 and P.objects.filter(ativa=True).count() == 1
  and cv._get_sync_window_state()['sync_deadline_at'] == maior)
lib = LiberacaoContestacao.objects.create(setor=alfa, prazo=maior + timedelta(days=2), criado_por=chefe)
t('a liberação avulsa da loja, se vai além, continua valendo para ela',
  cv._get_sync_window_state(ana)['sync_deadline_at'] == lib.prazo and cv._get_sync_window_state()['sync_deadline_at'] == maior)
lib.delete()
cli(gerente).post(URL, {'base': 'EXCLUSAO', 'acao': 'voltar'})
t('o gerente não desfaz', P.objects.filter(ativa=True).exists())
cli(chefe).post(URL, {'base': 'EXCLUSAO', 'acao': 'voltar'})
t('voltar ao prazo normal fecha de novo', not P.objects.filter(ativa=True).exists() and cv._get_sync_window_state()['is_blocked'])

print('\n== janela ainda aberta e sincronização nova ==')
sincronizada('synced', agora - timedelta(hours=1))
normal = cv._get_sync_window_state()['sync_deadline_at']
r = estender(chefe, normal - timedelta(hours=5))
t('data antes do prazo normal é recusada', 'O prazo normal já vai até' in r.content.decode() and not P.objects.filter(ativa=True).exists())
estender(chefe, normal + timedelta(days=1))
t('com a janela aberta também dá para estender', cv._get_sync_window_state()['sync_deadline_at'] > normal)
P.objects.filter(ativa=True).update(prazo=normal - timedelta(days=1))
t('extensão mais curta que a rodada nova não encurta o prazo', cv._get_sync_window_state()['sync_deadline_at'] == normal
  and cv._get_sync_window_state()['prorrogacao'] is None)

print('\n== contestação de valores ==')
P.objects.all().delete()
sincronizada('synced_pagamento', agora - timedelta(days=6))
t('fechada depois de três dias', cv._pagamento_window_state()['is_blocked'])
from users.models import SystemConfig
SystemConfig.get_config()
SystemConfig.objects.update(excel_contestacao_base_pagamento_url='https://exemplo-teste.local/zz.xlsx')
r = estender(chefe, agora + timedelta(days=2), base='PAGAMENTO')
t('estender reabre só ela', not cv._pagamento_window_state()['is_blocked'] and P.objects.get().base == 'PAGAMENTO'
  and cv._get_sync_window_state()['prorrogacao'] is None)
t('e volta para a tela de valores com o quadro', r.redirect_chain[-1][0].startswith('/contestacao/valores/')
  and 'name="base" value="PAGAMENTO"' in r.content.decode(), r.redirect_chain)

SystemConfig.objects.update(excel_contestacao_base_pagamento_url='')
h = cli(chefe).get('/contestacao/valores/').content.decode()
t('sem a planilha cadastrada o quadro continua na tela', 'não configurada' in h and 'name="base" value="PAGAMENTO"' in h)
t('e quem não é SUPERADMIN segue sem ver', 'estenderPrazo' not in cli(ana).get('/contestacao/valores/').content.decode())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
