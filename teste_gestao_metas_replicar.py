"""/gestao-metas/<competência>/ (01/12/2026): botão "Replicar Meta Mês Anterior" embaixo do Salvar de cada loja.

Pedido: "nessa visão /gestao-metas/{data}/, embaixo do botão de salvar para cada loja deve ter um 'Replicar
Meta Mês Anterior'".

O botão copia a "Meta <mês anterior>" da linha para a meta do mês e deixa o salvamento automático gravar (o
mesmo caminho de quem digita); o Salvar de cima continua dividindo entre os consultores.

O que este teste cobre:
- cada loja tem o botão logo depois do Salvar, com o valor de referência no título;
- loja sem meta do mês anterior: botão desabilitado; quem só vê (ou competência fechada) não tem o botão;
- a gravação que o botão dispara (rota de salvar campo "meta") grava o valor do mês anterior, Fixa inclusive;
- o JS tem o tratamento (confirmação ao trocar, aviso sem meta anterior, formato do campo).

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import json
import os
import pathlib
import sys
from datetime import date
from decimal import Decimal
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-grp'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-grp2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from gestao_metas import importacao
from gestao_metas import servicos as gm
from gestao_metas.models import AcessoGestaoMetas, Competencia, LojaMeta, MetaLoja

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


def linha(html, pilar, loja):
    painel = html.split(f'id="painel-{pilar}"')[1].split('</section>')[0]
    return painel.split(f'<tr data-loja="{loja.id}"')[1].split('</tr>')[0]


marcador = transaction.atomic()
marcador.__enter__()
try:
    assert not Competencia.objects.filter(mes__year=2099).exists()
    with mock.patch.object(importacao, 'buscar_mes_no_banco', side_effect=OSError('sem banco no teste')):
        chefe = User.objects.create_user(username='zzgrp.chefe', email='zzgrp@exemplo-teste.local', password='x',
                                         first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
        leitor = User.objects.create_user(username='zzgrp.leitor', email='zzgrp.l@exemplo-teste.local', password='x',
                                          first_name='ZZ', last_name='Leitor')
        AcessoGestaoMetas.objects.create(user=leitor, papel=AcessoGestaoMetas.VISUALIZADOR, criado_por=chefe)
        alfa = LojaMeta.objects.create(nome='ZZ REP ALFA', chave='ZZ REP ALFA', regiao='ES', ordem=951)
        beta = LojaMeta.objects.create(nome='ZZ REP BETA', chave='ZZ REP BETA', regiao='ES', ordem=952)
        nov = Competencia.objects.create(mes=date(2099, 11, 1), status=Competencia.FECHADA)
        dez = Competencia.objects.create(mes=date(2099, 12, 1))
        MetaLoja.objects.create(competencia=nov, loja=alfa, pilar='movel', meta=Decimal('12345.50'))
        MetaLoja.objects.create(competencia=nov, loja=alfa, pilar='fixa', meta=Decimal('40'), nova_meta=42)
        MetaLoja.objects.create(competencia=dez, loja=alfa, pilar='movel', meta=Decimal('9000'))
        cs, cl = Client(), Client()
        cs.force_login(chefe)
        cl.force_login(leitor)

        print('== O BOTÃO ==')
        html = cs.get(f'/gestao-metas/{dez.codigo}/').content.decode()
        la = linha(html, 'movel', alfa)
        t('a loja tem "Replicar Meta Mês Anterior" logo depois do Salvar',
          'data-dividir' in la and 'data-replicar' in la and la.index('data-replicar') > la.index('data-dividir')
          and 'Replicar Meta Mês Anterior' in la)
        t('o título diz o valor da meta de nov/99', 'Copia a meta de nov/99 (R$ 12.346) para a meta deste mês' in la, la[la.find('data-replicar'):][:400])
        t('a linha leva o valor (data-ant) que o botão copia', 'data-ant="12345.5"' in la)
        lb = linha(html, 'movel', beta)
        t('loja sem meta do mês anterior: botão desabilitado', 'data-replicar' in lb and 'disabled title="Sem meta de nov/99' in lb)
        lf = linha(html, 'fixa', alfa)
        t('na Fixa a referência é a nova meta de nov (42, quantidade)', 'data-replicar' in lf and 'Copia a meta de nov/99 (42)' in lf
          and 'data-ant="42.0"' in lf)
        t('quem só vê não tem o botão', 'data-replicar' not in cl.get(f'/gestao-metas/{dez.codigo}/').content.decode())

        print('\n== A GRAVAÇÃO QUE ELE DISPARA ==')
        url = f'/gestao-metas/{dez.codigo}/salvar/'

        def salvar(pilar, valor):
            return cs.post(url, json.dumps({'loja': alfa.id, 'pilar': pilar, 'campo': 'meta', 'valor': valor}),
                           content_type='application/json', HTTP_ACCEPT='application/json')
        r = salvar('movel', '12345,50')
        t('o campo com "12345,50" grava 12.345,50 no Móvel',
          r.status_code == 200 and MetaLoja.objects.get(competencia=dez, loja=alfa, pilar='movel').meta == Decimal('12345.50'),
          r.content[:200])
        r = salvar('fixa', '42')
        m = MetaLoja.objects.get(competencia=dez, loja=alfa, pilar='fixa')
        t('na Fixa grava 42 (quantidade)', r.status_code == 200 and m.meta == Decimal('42'), r.content[:200])
        gm.fechar(dez, chefe)
        t('competência fechada: sem o botão', 'data-replicar' not in cs.get(f'/gestao-metas/{dez.codigo}/').content.decode())

        print('\n== O JS ==')
        js = pathlib.Path('static/gestao_metas/gestao_metas.js').read_text(encoding='utf-8')
        t('copia o data-ant para o campo meta e dispara o salvamento automático',
          "querySelectorAll('[data-replicar]')" in js and "dado(tr, 'ant')" in js
          and "entrada.dispatchEvent(new Event('change'" in js)
        t('pede confirmação ao trocar uma meta já digitada e avisa quando não há meta anterior',
          "confirm('Trocar a meta da '" in js and 'sem meta de' in js)
        t('formato do campo: inteiro na Fixa, vírgula decimal só com centavos', "toFixed(2).replace('.', ',')" in js)
        t('a página pede as versões novas do JS e do CSS',
          "gestao_metas.js' %}?v=6" in pathlib.Path('templates/gestao_metas/competencia.html').read_text(encoding='utf-8')
          and "gestao_metas.css' %}?v=8" in pathlib.Path('templates/gestao_metas/_base.html').read_text(encoding='utf-8'))
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
