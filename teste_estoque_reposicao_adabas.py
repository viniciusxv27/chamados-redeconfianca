"""Pedido de reposição (/sap/estoque/, card "Saúde da reposição") com a coluna ADABAS (09/12/2026).

Pedido: "add uma coluna com adabas aqui onde exporto o pedido (puxar de setores)".
Estoque SAP simulado; o ADABAS vem do cadastro real de setores (só leitura). Cache LocMem.
"""
import io
import os
import sys
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-rep-adabas'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-rep-adabas-local'},
}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.db import transaction
from django.test import Client
from openpyxl import load_workbook

from auditoria_sap import views_estoque
from users.models import Sector, User

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def linha(centro, loja, nome, v30, situacao):
    return {'centro': centro, 'loja': loja, 'produto': {'nome': nome, 'cor': 'PRETO', 'material': '123',
                                                        'categoria': 'Aparelhos'},
            'livre': 0, 'transito': 0, 'estoque': 0, 'v30': v30, 'v90': v30 * 3, 'sugestao': v30,
            'situacao': situacao, 'buscar_em': None}


marcador = transaction.atomic()
marcador.__enter__()
try:
    mapa = views_estoque._adabas_por_centro()
    t('ADABAS de Glória e Itaim pelos setores', mapa.get('065E', '').startswith('ESD') and
      mapa.get('220L', '').startswith('SP'), mapa)
    sa = User.objects.create_user(username='zzrep.sa', email='zzrep.sa@exemplo-teste.local', password='S3nha!x',
                                  first_name='Super', last_name='Rep', hierarchy='SUPERADMIN',
                                  sector=Sector.objects.create(name='ZZ Setor Rep'))
    c = Client()
    c.force_login(sa)
    foto = {'vendas': {}, 'saldos': {}, 'transito': {}}
    linhas = [linha('065E', 'Glória', 'IPHONE 15', 6, 'critico'), linha('220L', 'Itaim Paulista', 'A15', 3, 'ruptura')]
    with mock.patch('auditoria_sap.estoque.fotografia', return_value=foto), \
         mock.patch('auditoria_sap.estoque.reposicao', return_value=linhas), \
         mock.patch('auditoria_sap.estoque.centros_da_foto', return_value=['065E', '220L']):
        r = c.get('/sap/estoque/reposicao-relatorio/?loja=todas')
    t('baixa o Excel', r.status_code == 200 and 'spreadsheet' in r['Content-Type'], r.status_code)
    wb = load_workbook(io.BytesIO(r.content))
    resumo = [list(x) for x in wb['Resumo'].iter_rows(values_only=True)]
    cab = next(x for x in resumo if x and x[0] == 'Loja')
    t('resumo tem a coluna ADABAS', cab[:2] == ['Loja', 'ADABAS'], cab)
    gloria = next(x for x in resumo if x and x[0] == 'Glória')
    t('resumo: ADABAS da Glória', gloria[1] == mapa['065E'] and gloria[3] == 6, gloria)
    rede = [list(x) for x in wb['Todas as lojas'].iter_rows(values_only=True)]
    t('aba da rede: Loja, ADABAS, Produto', rede[0][:3] == ['Loja', 'ADABAS', 'Produto'], rede[0])
    itaim = next(x for x in rede[1:] if x[0] == 'Itaim Paulista')
    t('aba da rede: ADABAS do Itaim e o PEDIR no lugar', itaim[1] == mapa['220L'] and itaim[13] == 3, itaim)
    aba = [list(x) for x in wb['Glória'].iter_rows(values_only=True)]
    t('aba da loja começa pelo ADABAS', aba[0][0] == 'ADABAS' and aba[1][0] == mapa['065E'], aba[:2])
    total = next(x for x in aba if x and x[0] == 'Total a pedir')
    t('total da loja na coluna PEDIR', total[12] == 6 and aba[0][12] == 'PEDIR', (total, aba[0]))
    t('situação pintada na coluna Situação', wb['Todas as lojas'].cell(row=2, column=7).fill.fgColor.rgb.endswith(
        ('FEE2E2', 'FCE7F3')))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
