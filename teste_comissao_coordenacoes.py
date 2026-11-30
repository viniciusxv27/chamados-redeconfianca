"""Comissão (30/11/2026): "COORDENADOR (A)" passa a ser a coordenação, ligada a quem coordena pelo SUPERADMIN.

Pedido: "a coluna COORDENADOR (A) não vai ser mais o primeiro nome do coordenador, vai ser GRANDE VITÓRIA,
INTERIOR ES/RJ, SERRA ou SP; SUPERADMIN deve poder ligar qual coordenador vai ser de cada uma".

- casa_coordenador: coordenação ligada → sim; outra coordenação → não; planilha antiga → primeiro nome;
- as lojas do cartão do coordenador e as vendas (base de pagamento/exclusão) seguem a ligação;
- /users/commission/coordenacoes/: só o SUPERADMIN; salva, troca e desfaz a ligação; mostra as lojas;
- o cartão mostra a coordenação também nas planilhas antigas (pela loja da linha);
- API mobile e histórico do coordenador seguem a ligação.

Planilhas montadas em memória (nada baixa do OneDrive); cache LocMem; transação desfeita no fim.
"""
import os
import sys
from io import BytesIO
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cco'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cco2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import pandas as pd
import requests
from django.db import transaction
from django.test import Client

from users import commission_views as cv
from users import coordenacoes as cc
from users.models import CoordenacaoComercial, User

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


GERENTES_NOVA = [
    {'NOME': 'ZZ GERENTE GLORIA', 'PDV': 'GLÓRIA', 'COORDENADOR (A)': 'GRANDE VITÓRIA'},
    {'NOME': 'ZZ GERENTE MASTER', 'PDV': 'MASTERPLACE', 'COORDENADOR (A)': 'GRANDE VITÓRIA'},
    {'NOME': 'ZZ GERENTE SERRA', 'PDV': 'SERRA SEDE', 'COORDENADOR (A)': 'SERRA'},
    {'NOME': 'ZZ GERENTE ITAIM', 'PDV': 'ITAIM PAULISTA', 'COORDENADOR (A)': 'SP'},
    {'NOME': 'ZZ GERENTE PIUMA', 'PDV': 'PIUMA', 'COORDENADOR (A)': 'INTERIOR ES/RJ'},
]
GERENTES_ANTIGA = [
    {'NOME': 'ZZ GERENTE GLORIA', 'PDV': 'GLÓRIA', 'COORDENADOR (A)': 'LUIZ'},
    {'NOME': 'ZZ GERENTE SERRA', 'PDV': 'SERRA SEDE', 'COORDENADOR (A)': 'ZZTHAY'},
    {'NOME': 'ZZ GERENTE PIUMA', 'PDV': 'PIUMA', 'COORDENADOR (A)': 'ARIEL'},
]
BASE_PAGA = [
    {'COORDENACAO': 'GRANDE VITÓRIA', 'PILAR': 'MÓVEL', 'RECEITA': 100.0},
    {'COORDENACAO': 'GRANDE VITÓRIA', 'PILAR': 'FIXA', 'RECEITA': 50.0},
    {'COORDENACAO': 'SERRA', 'PILAR': 'MÓVEL', 'RECEITA': 999.0},
    {'COORDENACAO': 'RCX', 'PILAR': 'MÓVEL', 'RECEITA': 7.0},
]
BASE_EXCLUSAO = [
    {'COORDENAÇÃO': 'GRANDE VITÓRIA', 'PILAR': 'MÓVEL', 'RECEITA': 10.0},
    {'COORDENAÇÃO': 'SP', 'PILAR': 'MÓVEL', 'RECEITA': 30.0},
]
ARQUIVOS = {
    'zz://nova': xlsx({cv.SHEET_GERENTE: GERENTES_NOVA, cv.SHEET_CN: GERENTES_NOVA}),
    'zz://antiga': xlsx({cv.SHEET_GERENTE: GERENTES_ANTIGA}),
    'zz://paga': xlsx({'Planilha1': BASE_PAGA}),
    'zz://exclusao': xlsx({'Planilha1': BASE_EXCLUSAO}),
}


def baixar(url, prefixo='x'):
    if url in ARQUIVOS:
        return BytesIO(ARQUIVOS[url]), None
    return None, 'não existe'


URLS = {'comissao': 'zz://nova', 'base_pagamento': 'zz://paga', 'base_exclusao': 'zz://exclusao', 'vendas': 'zz://x'}

marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede), \
            mock.patch.object(cv, 'download_excel_file', baixar):
        chefe = User.objects.create_user(username='zz.cco.chefe', email='zz.cco.chefe@exemplo-teste.local',
                                         password='x', first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
        pedro = User.objects.create_user(username='zz.cco.pedro', email='zz.cco.pedro@exemplo-teste.local',
                                         password='x', first_name='ZZPEDRO', last_name='Henrik',
                                         job_title='COORDENADOR DE VENDAS')
        thay = User.objects.create_user(username='zz.cco.thay', email='zz.cco.thay@exemplo-teste.local',
                                        password='x', first_name='ZZTHAY', last_name='Valadares',
                                        job_title='COORDENADOR DE VENDAS')
        gerente = User.objects.create_user(username='zz.cco.ger', email='zz.cco.ger@exemplo-teste.local',
                                           password='x', first_name='ZZ', last_name='Gerente', hierarchy='ADMIN')
        CoordenacaoComercial.objects.all().update(coordenador=None)
        cc.limpar_cache()

        print('== CASAMENTO SEM LIGAÇÃO ==')
        t('coordenação sem ligação não casa com ninguém', not cc.casa_coordenador('GRANDE VITÓRIA', 'ZZPEDRO'))
        t('"GRANDE" (1ª palavra da coordenação) não casa com o primeiro nome', not cc.casa_coordenador('GRANDE VITÓRIA', 'GRANDE'))
        t('planilha antiga: primeiro nome casa', cc.casa_coordenador('ZZTHAY', 'ZZTHAY VALADARES'))
        t('planilha antiga: outro nome não casa', not cc.casa_coordenador('LUIZ', 'ZZTHAY'))
        t('vazio não casa', not cc.casa_coordenador('', 'ZZTHAY') and not cc.casa_coordenador('SP', ''))
        lojas = cv.fetch_lojas_por_coordenador('ZZPEDRO', excel_url='zz://nova', cache_suffix='t1')
        t('sem ligação o coordenador não acha lojas na planilha nova', lojas == [], lojas)

        print('\n== TELA DO SUPERADMIN ==')
        c = Client()
        c.force_login(gerente)
        r = c.get('/users/commission/coordenacoes/')
        t('quem não é SUPERADMIN não abre', r.status_code == 403, r.status_code)
        c.force_login(chefe)
        with mock.patch.object(cc, 'mapa_pdv_coordenacao', lambda: {'versao': '10/2026', 'pdvs': {
                'GLÓRIA': 'GRANDE VITÓRIA', 'MASTERPLACE': 'GRANDE VITÓRIA', 'ITAIM PAULISTA': 'SP',
                'SERRA SEDE': 'SERRA', 'PIUMA': 'INTERIOR ES/RJ', 'LOJA RCX': 'RCX'}}):
            r = c.get('/users/commission/coordenacoes/')
        html = r.content.decode()
        nomes = list(CoordenacaoComercial.objects.values_list('nome', flat=True))
        t('abre para o SUPERADMIN', r.status_code == 200, r.status_code)
        t('as quatro coordenações existem', all(n in nomes for n in cc.COORDENACOES), nomes)
        t('mostra as lojas de cada coordenação', 'Masterplace' in html and 'Itaim Paulista' in html)
        t('avisa coordenações sem coordenador(a)', 'sem coordenador(a)' in html)
        t('pessoa com cargo de coordenação aparece na lista', 'ZZPEDRO Henrik' in html)
        t('gerente fora da lista', 'ZZ Gerente' not in html)
        t('loja com coordenação fora das quatro é avisada', 'LOJA RCX' in html)
        gv = CoordenacaoComercial.objects.get(nome='GRANDE VITÓRIA')
        sp = CoordenacaoComercial.objects.get(nome='SP')
        r = c.post('/users/commission/coordenacoes/', {f'coord_{gv.id}': pedro.id, f'coord_{sp.id}': thay.id})
        gv.refresh_from_db(), sp.refresh_from_db()
        t('salva a ligação', gv.coordenador_id == pedro.id and sp.coordenador_id == thay.id and r.status_code == 302)
        t('guarda quem ligou', gv.atualizado_por_id == chefe.id)
        r = c.post('/users/commission/coordenacoes/', {f'coord_{gv.id}': gerente.id}, follow=True)
        gv.refresh_from_db()
        t('não liga quem não está na lista', gv.coordenador_id == pedro.id and 'escolha alguém da lista' in r.content.decode())

        print('\n== CASAMENTO COM LIGAÇÃO ==')
        t('coordenação ligada casa pelo primeiro nome', cc.casa_coordenador('GRANDE VITÓRIA', 'ZZPEDRO'))
        t('… e pelo nome completo', cc.casa_coordenador('grande vitoria', 'ZZPEDRO HENRIK'))
        t('outra coordenação não casa', not cc.casa_coordenador('SERRA', 'ZZPEDRO'))
        t('planilha antiga segue pelo primeiro nome', cc.casa_coordenador('ZZTHAY', 'ZZTHAY'))
        t('coordenacoes_do_usuario', cc.coordenacoes_do_usuario(thay) == ['SP'], cc.coordenacoes_do_usuario(thay))
        lojas = cv.fetch_lojas_por_coordenador('ZZPEDRO', excel_url='zz://nova', cache_suffix='t1')
        t('as lojas do coordenador vêm da coordenação ligada (cache antigo não vale)',
          sorted(l['pdv'] for l in lojas) == ['GLÓRIA', 'MASTERPLACE'], lojas)
        lojas = cv.fetch_lojas_por_coordenador('ZZTHAY', excel_url='zz://antiga', cache_suffix='t2')
        t('planilha antiga: lojas pelo primeiro nome', [l['pdv'] for l in lojas] == ['SERRA SEDE'], lojas)
        metas = cv.fetch_metas_por_pilar_coordenador('ZZPEDRO HENRIK', urls=URLS, cache_suffix='t3')
        t('vendas pagas da coordenação ligada', metas['movel']['pago'] == 100.0 and metas['fixa']['pago'] == 50.0,
          metas['movel'])
        t('exclusão da coordenação ligada', metas['movel']['exclusao'] == 10.0, metas['movel'])
        metas_t = cv.fetch_metas_por_pilar_coordenador('ZZTHAY', urls=URLS, cache_suffix='t3')
        t('SP: exclusão de SP e nada pago', metas_t['movel']['exclusao'] == 30.0 and metas_t['movel']['pago'] == 0,
          metas_t['movel'])

        print('\n== O QUE A TELA MOSTRA ==')
        with mock.patch.object(cc, 'mapa_pdv_coordenacao', lambda: {'versao': '10/2026', 'pdvs': {
                'GLÓRIA': 'GRANDE VITÓRIA', 'SERRA SEDE': 'SERRA'}}):
            t('coordenação vai como está', cc.rotulo('SERRA', 'SERRA SEDE') == 'SERRA')
            t('primeiro nome vira a coordenação da loja', cc.rotulo('LUIZ', 'Glória') == 'GRANDE VITÓRIA')
            t('loja sem coordenação conhecida fica com o valor', cc.rotulo('ARIEL', 'PIUMA') == 'ARIEL')
            t('vazio/NaN fica vazio', cc.rotulo(float('nan'), 'PIUMA') == '' and cc.rotulo(None) == '')
            info = cv.process_commission_data({'NOME': 'ZZ', 'PDV': 'GLÓRIA', 'COORDENADOR (A)': 'LUIZ'})['info']
            t('cartão do CN/gerente mostra a coordenação', info['coordenador'] == 'GRANDE VITÓRIA', info)

        print('\n== LIGAÇÃO TROCADA / DESFEITA ==')
        r = c.post('/users/commission/coordenacoes/', {f'coord_{gv.id}': thay.id})
        t('trocar passa a valer na hora', cc.casa_coordenador('GRANDE VITÓRIA', 'ZZTHAY')
          and not cc.casa_coordenador('GRANDE VITÓRIA', 'ZZPEDRO'))
        lojas = cv.fetch_lojas_por_coordenador('ZZTHAY', excel_url='zz://nova', cache_suffix='t1')
        t('a mesma pessoa pode ter duas coordenações',
          sorted(l['pdv'] for l in lojas) == ['GLÓRIA', 'ITAIM PAULISTA', 'MASTERPLACE'], lojas)
        r = c.post('/users/commission/coordenacoes/', {f'coord_{gv.id}': ''})
        gv.refresh_from_db()
        t('desfazer a ligação', gv.coordenador_id is None and not cc.casa_coordenador('GRANDE VITÓRIA', 'ZZTHAY'))
        c.post('/users/commission/coordenacoes/', {f'coord_{gv.id}': pedro.id})

        print('\n== API MOBILE E HISTÓRICO ==')
        from api_mobile.modulos import comissao as mob
        todos = {'success': True, 'users': [{'data': d} for d in GERENTES_NOVA]}
        with mock.patch.object(cv, 'fetch_all_users_from_sheet', lambda *a, **k: todos):
            pessoas = mob._pessoas_do_coordenador(pedro, URLS, {'cache_suffix': 't9'})
        t('API mobile monta a lista do coordenador sem erro', isinstance(pessoas, (list, dict)))
        from users import commission_historico as ch
        linhas = [{'user_id': 1, 'pessoa': 'X', 'loja': 'GLORIA', 'coordenador': 'GRANDE VITÓRIA'},
                  {'user_id': 2, 'pessoa': 'Y', 'loja': 'SERRA SEDE', 'coordenador': 'SERRA'}]
        with mock.patch('simulator.services.get_coordinator_sectors', lambda u: []):
            vis = ch._escopo(pedro, 'coordenador', linhas)
        t('histórico: o coordenador vê as linhas da coordenação dele', [l['user_id'] for l in vis] == [1], vis)
finally:
    marcador.__exit__(Exception, Exception('desfaz'), None)
    cc.limpar_cache()

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
