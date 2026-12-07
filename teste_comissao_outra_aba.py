"""/users/commission/ (07/12/2026): quem não está na aba do cargo é procurado nas outras abas.

Pedido: "quando não encontrar em uma sheet pelo nome, procure nas outras, mesmo se não tiver no cargo,
pois a pessoa pode ter mudado de cargo recentemente".

O que este teste cobre:
- achou na aba do cargo → nada muda (não procura nas outras);
- não achou → procura nas outras abas e diz onde achou (outra_aba, sheet, aba_do_cargo);
- nas outras abas a busca é exigente: nome solto ("ZZBRUNO") não casa com "ZZBRUNO LIMA";
- o coordenador (procurado pelo primeiro nome) é achado nas outras abas pelo nome completo;
- não está em aba nenhuma → continua "Usuário não encontrado na planilha";
- o cartão sai do jeito da aba onde a pessoa está (gerente, recepcionista);
- a tela do SUPERADMIN e a API do app usam a aba achada e a tela avisa.

Planilha montada em memória (nada baixa do OneDrive); cache LocMem; transação desfeita no fim.
"""
import os
import sys
from io import BytesIO
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-coa'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-coa2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import pandas as pd
import requests
from django.db import transaction
from django.test import Client

from api_mobile.modulos import comissao as cm
from users import commission_views as cv
from users.models import User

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
    raise AssertionError('o teste tentou sair para a rede')


def xlsx(abas):
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as w:
        for nome, linhas in abas.items():
            pd.DataFrame(linhas).to_excel(w, sheet_name=nome, index=False)
    return buf.getvalue()


ARQ = xlsx({
    cv.SHEET_GERENTE: [{'NOME': 'ZZ CARLOS PROMOVIDO', 'PDV': 'ZZ LOJA', 'COMISSÃO': 1500.0},
                       {'NOME': 'ZZPEDRO HENRIK TAVARES', 'PDV': 'ZZ LOJA 2', 'COMISSÃO': 900.0}],
    cv.SHEET_CN: [{'NOME': 'ZZ ANA NO LUGAR', 'PDV': 'ZZ LOJA', 'COMISSÃO': 300.0},
                  {'NOME': 'ZZ ELIABE VOLTOU', 'PDV': 'ZZ LOJA', 'COMISSÃO': 200.0}],
    cv.SHEET_COORDENADOR: [{'NOME': 'ZZTHAY VALADARES', 'COMISSÃO': 5000.0}],
    cv.SHEET_RECEPCIONISTA: [{'NOME': 'ZZ MARIANA DA RECEPCAO', 'GERENTE PDV': 'ZZ GERENTE X',
                              'COMISSÃO': 120.0, 'PREMIAÇÃO': 50.0},
                             {'NOME': 'ZZBRUNO', 'COMISSÃO': 1.0}],
})
URLS = {'comissao': 'zz://comissao', 'vendas': 'zz://vendas', 'base_pagamento': 'zz://x', 'base_exclusao': 'zz://x'}


def baixar(url, prefixo='x'):
    return (BytesIO(ARQ), None) if url == URLS['comissao'] else (None, 'não existe')


def busca(aba, nome, **k):
    return cv.fetch_excel_data_nas_abas(aba, nome, excel_url=URLS['comissao'], cache_suffix='zzcoa', **k)


marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede), \
            mock.patch.object(cv, 'download_excel_file', baixar), \
            mock.patch.object(cv, 'get_excel_urls', lambda *a, **k: dict(URLS)), \
            mock.patch.object(cv, 'fetch_metas_por_pilar', lambda *a, **k: {}), \
            mock.patch.object(cv, 'fetch_metas_por_pilar_coordenador', lambda *a, **k: {}), \
            mock.patch.object(cv, 'fetch_iq_data', lambda *a, **k: {}), \
            mock.patch.object(cv, 'fetch_vendas_data', lambda *a, **k: {'success': False}):

        print('== A BUSCA ==')
        r = busca(cv.SHEET_CN, 'ZZ ANA NO LUGAR')
        t('achou na aba do cargo: fica nela, sem "outra aba"', r.get('success') and r['sheet'] == cv.SHEET_CN
          and not r.get('outra_aba'), r)
        r = busca(cv.SHEET_CN, 'ZZ CARLOS PROMOVIDO')
        t('CN que virou gerente: achado na aba de gerente', r.get('success') and r['sheet'] == cv.SHEET_GERENTE
          and r.get('outra_aba') and r.get('aba_do_cargo') == cv.SHEET_CN, r)
        r = busca(cv.SHEET_GERENTE, 'ZZ ELIABE VOLTOU')
        t('gerente que voltou a CN: achado na aba de CN', r.get('success') and r['sheet'] == cv.SHEET_CN
          and r.get('outra_aba'), r)
        r = busca(cv.SHEET_CN, 'ZZ MARIANA DA RECEPCAO')
        t('CN que está como recepcionista: achada na aba de recepcionista',
          r.get('success') and r['sheet'] == cv.SHEET_RECEPCIONISTA, r)
        r = busca(cv.SHEET_GERENTE, 'ZZTHAY VALADARES')
        t('gerente que virou coordenador(a): achada na aba de coordenação',
          r.get('success') and r['sheet'] == cv.SHEET_COORDENADOR, r)
        r = busca(cv.SHEET_CN, 'ZZBRUNO LIMA')
        t('nome solto em outra aba ("ZZBRUNO") não casa com "ZZBRUNO LIMA"',
          not r.get('success') and r.get('error') == cv.ERRO_NAO_ENCONTRADO, r)
        r = busca(cv.SHEET_CN, 'ZZ NINGUEM EM LUGAR NENHUM')
        t('não está em aba nenhuma: continua "Usuário não encontrado na planilha"',
          r.get('error') == cv.ERRO_NAO_ENCONTRADO and not r.get('outra_aba'), r)
        r = busca(cv.SHEET_COORDENADOR, 'ZZPEDRO')
        t('coordenador pelo primeiro nome, sem o nome completo: não sai procurando "ZZPEDRO" nas outras',
          not r.get('success'), r)
        r = busca(cv.SHEET_COORDENADOR, 'ZZPEDRO', nome_completo='ZZPEDRO HENRIK TAVARES')
        t('… com o nome completo: achado na aba de gerente', r.get('success') and r['sheet'] == cv.SHEET_GERENTE, r)
        t('o resultado guardado no cache não leva a marca "outra aba"',
          not cv.fetch_excel_data(cv.SHEET_GERENTE, 'ZZ CARLOS PROMOVIDO', excel_url=URLS['comissao'],
                                  cache_suffix='zzcoa').get('outra_aba'))

        print('\n== O CARTÃO ==')
        chamadas = []
        original = cv.process_commission_data

        def espia(data, is_gerente=False, *a, **k):
            chamadas.append(is_gerente)
            return original(data, is_gerente, *a, **k)

        with mock.patch.object(cv, 'process_commission_data', espia):
            r = busca(cv.SHEET_CN, 'ZZ CARLOS PROMOVIDO')
            cv.processar_pela_aba(r['data'], r['sheet'], 'ZZ CARLOS PROMOVIDO', 'ZZ LOJA', urls=URLS, cache_suffix='z')
        t('achado na aba de gerente: o cartão é montado como gerente', chamadas == [True], chamadas)
        r = busca(cv.SHEET_CN, 'ZZ MARIANA DA RECEPCAO')
        p = cv.processar_pela_aba(r['data'], r['sheet'], 'ZZ MARIANA DA RECEPCAO', 'ZZ LOJA', urls=URLS, cache_suffix='z')
        t('achada na aba de recepcionista: cargo, comissão e premiação de recepcionista',
          p['info']['cargo'] == 'Recepcionista' and p['comissoes']['total'] == 120.0
          and p['totais']['premiacao_cargo'] == 50.0 and p['info']['coordenador'] == 'ZZ GERENTE X', p['info'])

        print('\n== A TELA E O APP ==')
        chefe = User.objects.create_user(username='zz.coa.chefe', email='zz.coa.chefe@exemplo-teste.local',
                                         password='x', first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
        carlos = User.objects.create_user(username='zz.coa.carlos', email='zz.coa.carlos@exemplo-teste.local',
                                          password='x', first_name='ZZ CARLOS', last_name='PROMOVIDO')
        t('o Carlos é CN no portal', not cv.is_user_gerente(carlos))
        c = Client()
        c.force_login(chefe)
        resp = c.get(f'/users/commission/?user={carlos.id}')
        html = resp.content.decode()
        t('tela do SUPERADMIN abre o Carlos (CN no portal) pela aba de gerente', resp.status_code == 200
          and 'data-outra-aba' in html and cv.SHEET_GERENTE in html and 'Usuário não encontrado' not in html,
          (resp.status_code, html[html.find('data-outra-aba') - 50:][:400]))
        tipo, result, processed = cm._planilha(chefe, 'superadmin', carlos, URLS, {'cache_suffix': 'zzcoa2'})
        t('app (API mobile): o Carlos sai como gerente', tipo == 'gerente' and processed is not None
          and result.get('outra_aba'), (tipo, result))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
