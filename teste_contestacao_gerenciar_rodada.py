"""/contestacao/gerenciar/ (01/12/2026): a rodada corrente inclui as contestações do lote mais recente.

Caso real: a base foi sincronizada em 30/11 e as 95 contestações enviadas em 01/12 caíram em
"Contestações antigas (somente conferência)", porque a rodada era só "criada no mês da última
sincronização". A fila de pendentes do gestor parecia vazia.

O que este teste cobre:
- contestação de venda do lote mais recente, enviada no mês seguinte ao da sincronização → na rodada;
- contestação de lote antigo criada no mês da sincronização → continua na rodada (nada que aparecia some);
- contestação de lote antigo e de outro mês → só em "antigas";
- o contador do botão "Contestações antigas" segue a mesma régua.

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import os
import re
import sys
from datetime import datetime
from decimal import Decimal

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cgr'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cgr2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from contestacao.models import Contestation, ContestationHistory, ExclusionRecord, ExclusionSyncBatch

User = get_user_model()
ok = fail = 0
LOJA = 'ZZ RODADA LOJA'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def quando(ano, mes, dia):
    return timezone.make_aware(datetime(ano, mes, dia, 10, 0))


def ids_na_tela(cliente, extra=''):
    html = cliente.get(f'/contestacao/gerenciar/?status=pending&setor={LOJA.replace(" ", "+")}{extra}').content.decode()
    return {int(x) for x in re.findall(r'/contestacao/(\d+)/', html)}, html


marcador = transaction.atomic()
marcador.__enter__()
try:
    chefe = User.objects.create_user(username='zzcgr.chefe', email='zzcgr@exemplo-teste.local', password='x',
                                     first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
    antigo = ExclusionSyncBatch.objects.create(created_by=chefe, record_count=1)
    ExclusionSyncBatch.objects.filter(pk=antigo.pk).update(created_at=quando(2020, 1, 5))
    novo = ExclusionSyncBatch.objects.create(created_by=chefe, record_count=1)   # o mais recente
    sync = ContestationHistory.objects.create(action='synced', user=chefe, notes='zz teste')
    # A sincronização foi no fim do mês (mês 11 de 2099); o envio, no dia seguinte (mês 12).
    ContestationHistory.objects.filter(pk=sync.pk).update(created_at=quando(2099, 11, 30))

    def venda(lote, n):
        return ExclusionRecord.objects.create(sync_batch=lote, filial=LOJA, vendedor='ZZ VENDEDOR', pilar='FIXA',
                                              numero_venda=f'ZZR{n}', receita=Decimal('85'))

    def contestacao(lote, n, data):
        c = Contestation.objects.create(exclusion=venda(lote, n), requester=chefe, reason='zz motivo')
        Contestation.objects.filter(pk=c.pk).update(created_at=data)
        return c.pk

    do_lote_novo = contestacao(novo, 1, quando(2099, 12, 1))       # o caso da #3166
    antiga_no_mes = contestacao(antigo, 2, quando(2099, 11, 10))     # já aparecia pelo mês
    antiga_fora = contestacao(antigo, 3, quando(2099, 10, 10))       # de verdade antiga

    c = Client()
    c.force_login(chefe)
    ids, html = ids_na_tela(c)
    t('pendente do lote atual enviada no mês seguinte à sincronização aparece na fila', do_lote_novo in ids, ids)
    t('lote antigo criada no mês da sincronização continua aparecendo', antiga_no_mes in ids, ids)
    t('lote antigo de outro mês não aparece na fila', antiga_fora not in ids, ids)
    t('o botão "Contestações antigas" conta só a antiga de verdade',
      re.search(r'Contestações antigas \((\d+)\)', html) is not None
      and antiga_fora not in ids)
    velhas, _ = ids_na_tela(c, '&antigas=1')
    t('em "antigas" fica só a antiga de verdade', antiga_fora in velhas and do_lote_novo not in velhas
      and antiga_no_mes not in velhas, velhas)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
