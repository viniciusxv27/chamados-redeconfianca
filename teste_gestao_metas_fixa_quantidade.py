"""Gerenciamento de metas (01/12/2026): a Fixa da importação de base é QUANTIDADE.

Pedido: "em /gestao-metas/importacoes/19/ … ajuste a fixa ali para quantidade, pois esta puxando como receita
e 0 quantidade, deixe somente a quantidade". A base corrigida não trazia a coluna "Serviço Técnico" e a Fixa
saía com a receita e quantidade 0.

O que este teste cobre:
- base sem "Serviço Técnico": cada venda de Fixa conta 1 como banda larga, e a prévia avisa;
- base com "Serviço Técnico": TV = Alta TV; banda larga = Alta Banda Larga + Portabilidade (como antes);
- a tela da importação mostra só a quantidade na Fixa (sem R$), com o "gravado" em quantidade;
- os outros pilares continuam em valor.

Transação desfeita no fim; cache LocMem; nada sai para a rede.
"""
import io
import os
import sys
from datetime import date
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gmfq'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gmfq2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import openpyxl
import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client

from gestao_metas import importacao
from gestao_metas.models import ImportacaoMetas, LojaMeta, Realizado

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
    raise AssertionError('o teste tentou sair para a rede')


def planilha(cabecalho, linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(cabecalho)
    for l_ in linhas:
        ws.append(list(l_))
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


SEM_TECNICO = planilha(['PDV', 'pilar', 'data_da_venda', 'Venda ativa', 'Status do Serviço', 'Receita'], [
    ('ZZ LOJA FIXA', 'Fixa', '05/11/2031', '1', 'Confirmado', 99.99),
    ('ZZ LOJA FIXA', 'Fixa', '06/11/2031', '1', 'Confirmado', 120.0),
    ('ZZ LOJA FIXA', 'Fixa', '07/11/2031', '1', 'Confirmado', 100.0),
    ('ZZ LOJA FIXA', 'Fixa', '07/11/2031', '1', 'Cancelado', 100.0),
    ('ZZ LOJA FIXA', 'Móvel', '07/11/2031', '1', 'Confirmado', 50.0),
])
COM_TECNICO = planilha(['PDV', 'pilar', 'data_da_venda', 'Venda ativa', 'Status do Serviço', 'Serviço Técnico',
                        'Receita'], [
    ('ZZ LOJA FIXA', 'Fixa', '05/11/2031', '1', 'Confirmado', 'Alta Banda Larga', 99.99),
    ('ZZ LOJA FIXA', 'Fixa', '05/11/2031', '1', 'Confirmado', 'Portabilidade Fixa', 99.99),
    ('ZZ LOJA FIXA', 'Fixa', '06/11/2031', '1', 'Confirmado', 'Alta TV', 120.0),
    ('ZZ LOJA FIXA', 'Fixa', '06/11/2031', '1', 'Confirmado', 'Upgrade Fixa', 20.0),
])

print('== LER A BASE ==')
lido = importacao.ler_base(io.BytesIO(SEM_TECNICO), 'base_servicos_corrigida.xlsx')
fixa = lido['agregado'][('ZZ LOJA FIXA', '2031-11', 'fixa')]
t('sem "Serviço Técnico": cada venda confirmada de Fixa conta 1 (banda larga)', fixa[1] == 0 and fixa[2] == 3, fixa)
t('e a base avisa que não separou a TV', lido['fixa_sem_tecnico'] is True)
t('o cancelado não conta', fixa[2] == 3)
lido = importacao.ler_base(io.BytesIO(COM_TECNICO), 'base_servicos.xlsx')
fixa = lido['agregado'][('ZZ LOJA FIXA', '2031-11', 'fixa')]
t('com "Serviço Técnico": TV 1, banda larga 2 (alta + portabilidade); upgrade fora', fixa[1] == 1 and fixa[2] == 2, fixa)
t('sem aviso', lido['fixa_sem_tecnico'] is False)

marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
        chefe = User.objects.create_user(username='zzgmfq.super', email='zzgmfq.super@exemplo-teste.local',
                                         password='x', first_name='ZZ', last_name='Super', hierarchy='SUPERADMIN')
        loja = LojaMeta.objects.create(nome='ZZ LOJA FIXA', chave='ZZ LOJA FIXA')
        c = Client(); c.force_login(chefe)

        print('\n== A PRÉVIA E A TELA ==')
        imp = importacao.previa_bases([SimpleUploadedFile('base_servicos_corrigida.xlsx', SEM_TECNICO)], chefe)
        fx = [r for r in imp.dados['realizados'] if r[2] == 'fixa'][0]
        t('a prévia guarda a quantidade da Fixa', fx[4] == 0 and fx[5] == 3, fx)
        t('e o aviso de base sem "Serviço Técnico"', 'Serviço Técnico' in imp.dados.get('aviso_fixa', ''))
        Realizado.objects.create(loja=loja, mes=date(2031, 11, 1), pilar='fixa', valor=10, qtd_tv=1, qtd_fixa=4)
        html = c.get(f'/gestao-metas/importacoes/{imp.pk}/').content.decode()
        t('a tela abre', 'ZZ LOJA FIXA' in html)
        t('cabeçalho da Fixa em quantidade, sem R$', 'Fixa (qtd)' in html and '(R$ · qtd)' not in html)
        celula = html[html.find('ZZ LOJA FIXA'):]
        t('a Fixa mostra a quantidade (3)', '<strong>3</strong>' in celula[:3000], celula[:600])
        t('e não mostra a receita da Fixa (319,99)', '319,99' not in celula[:3000])
        t('o "gravado" da Fixa é quantidade (5)', 'gravado: 5<' in celula[:3000])
        t('o Móvel continua em valor', '50,00' in celula[:3000])
        t('o aviso aparece', 'não tem a coluna' in html)

        print('\n== APLICAR ==')
        c.post(f'/gestao-metas/importacoes/{imp.pk}/', {'acao': 'aplicar'})
        rz = Realizado.objects.get(loja=loja, mes=date(2031, 11, 1), pilar='fixa')
        t('grava a quantidade da Fixa', rz.qtd_fixa == 3 and rz.qtd_tv == 0 and rz.quantidade == 3,
          (rz.qtd_tv, rz.qtd_fixa))

        print('\n== META DA FIXA EM QUANTIDADE (sem R$, sem ticket) ==')
        from gestao_metas import servicos
        from gestao_metas.models import Competencia, MetaLoja
        t('a conta não usa ticket: meta 90, 6 CNs → QTD 90, ↑ 15, nova meta 90',
          servicos.calcular_fixa(90, 104.76, 6, MetaLoja.CIMA) == {'qtd': 90, 'cima': 15, 'baixo': 15, 'nova_meta': 90},
          servicos.calcular_fixa(90, 104.76, 6, MetaLoja.CIMA))
        t('arredonda por consultor (109 ÷ 7 → ↑ 16 × 7 = 112; ↓ 15 × 7 = 105)',
          servicos.calcular_fixa(109, None, 7, MetaLoja.CIMA)['nova_meta'] == 112
          and servicos.calcular_fixa(109, None, 7, MetaLoja.BAIXO)['nova_meta'] == 105)
        t('sem consultor, a nova meta é a própria meta', servicos.calcular_fixa(60, None, None, MetaLoja.CIMA)['nova_meta'] == 60)
        ant = Competencia.objects.create(mes=date(2031, 10, 1), status=Competencia.FECHADA)
        atual = Competencia.objects.create(mes=date(2031, 11, 1))
        MetaLoja.objects.create(competencia=ant, loja=loja, pilar='fixa', meta=90, qtd_cns=6, nova_meta=90)
        MetaLoja.objects.create(competencia=atual, loja=loja, pilar='fixa', qtd_cns=6)
        dados, _ = servicos.montar(atual, ['fixa'])
        linha = [l for l in dados['fixa']['linhas'] if l['loja'].id == loja.id][0]
        t('a meta do mês anterior vem da meta (nova meta em quantidade): 90', linha['meta_anterior'] == 90.0,
          linha['meta_anterior'])
        servicos.preencher(atual, 'fixa', 'meta_anterior', percentual=10, user=chefe)
        m = MetaLoja.objects.get(competencia=atual, loja=loja, pilar='fixa')
        t('"preencher pela meta anterior +10%" dá quantidade (99), sem passar por R$',
          m.meta == 99 and m.nova_meta == 102, (m.meta, m.nova_meta))
        html = c.get('/gestao-metas/2031-11/').content.decode()
        fixa = html[html.find('data-pilar="fixa"'):]
        t('a tela da Fixa mostra "Meta (qtd)"', 'Meta (qtd)' in fixa)
        t('sem "Meta R$", "Média R$" nem "Ticket médio" na Fixa',
          'Meta R$' not in fixa and 'Média R$' not in fixa and 'Ticket médio' not in fixa)
        t('o campo da meta da Fixa sem o R$ na frente', 'aria-label="Meta da Fixa (quantidade)' in fixa
          and '<i>R$</i><input class="gm-entrada" data-campo="meta" inputmode="numeric"' not in fixa)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
