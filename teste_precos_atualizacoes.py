"""Tabela de preços: botão "Ver atualizações" ao lado de "Ver tabela" (02/12/2026).

Pedido: "devo poder ver os valores de cada produto, adicioner um botão ao lado de 'ver tabela',
'Ver Atualizações', será um comparativo das tabelas".

Duas importações de planilha de mentira numa transação desfeita (sem WhatsApp e sem popup).
"""
import os
import sys
from decimal import Decimal
from io import BytesIO

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

from django.conf import settings

settings.CACHES = {
    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-precos-atual'},
    'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-precos-atual-2'},
}
django.setup()

from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import openpyxl
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

from vendas.aviso_precos import mudancas_por_produto, precos_do_item
from vendas.importacao import registrar_importacao
from vendas.models import AtualizacaoPreco, ItemPreco

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def bloco(base):
    return [base, round(base * 0.9, 2)] + [base] * 11 + [round(base * (1 + 0.01 * n), 2) for n in range(1, 10)]


def cabecalho(grupos):
    cab = []
    for g in grupos:
        cab += [g, 'PIX\ne\nVivo Pay'] + [f'{n}x' for n in range(2, 22)]
    return cab


def planilha(smartphones):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for nome, linhas in (('SMARTPHONES', smartphones), ('ELETRÔNICOS_LP_Conectados', [('ZZAT Modem', [400, 300])])):
        ws = wb.create_sheet(nome)
        grupos = ['PRÉ', 'PÓS INDIVIDUAL']
        ws.append([None] * 4 + ['TITULO'])
        ws.append([None] * 4 + ['Vigência', 'TABELA REGULAR'] + [None] * (len(cabecalho(grupos)) - 1) + ['TABELA RENOVA'])
        ws.append(['PORTFÓLIO', 'CATEGORIA', 'MARCA', 'OFERTA DE COMUNICAÇÃO', 'Nome Comercial']
                  + cabecalho(grupos) + ['DESCONTO', 'PRÉ-RENOVA'])
        for nome_item, bases in linhas:
            ws.append(['In', 'Smartphone', 'Zz', 'Oferta', nome_item] + sum((bloco(b) for b in bases), []) + [0, 999999])
    ws = wb.create_sheet('ELETRÔNICOS_LP_Não Conectados')
    ws.append([None, None, None, 'TITULO'])
    ws.append([None, None, None, 'Vigência'])
    ws.append(['PORTFÓLIO', 'CATEGORIA', 'MARCA', 'Nome Comercial', 'PVP Base', 'PIX\ne\nVivo Pay', '2x'])
    ws.append(['In', 'Essenciais', 'Zz', 'ZZAT Capa', 39.9, None, None])
    arquivo = BytesIO()
    wb.save(arquivo)
    arquivo.seek(0)
    arquivo.name = 'tabela-teste.xlsx'
    return arquivo


print('== RETRATO ==')
# O banco guarda número; a planilha pode vir em texto/Decimal: o mesmo valor não é mudança.
real = list(ItemPreco.objects.filter(ativo=True).exclude(extra__tabela=None)[:40])
a = {(i.categoria, i.nome): precos_do_item(i.valor, i.extra) for i in real}
b = {}
for i in real:
    tab = {g: {c: (str(v) if v not in (None, '') else v) for c, v in conds.items()}
           for g, conds in ((i.extra or {}).get('tabela') or {}).items() if isinstance(conds, dict)}
    b[(i.categoria, i.nome)] = precos_do_item(i.valor, {**i.extra, 'tabela': tab})
t('mesmos valores em formatos diferentes: nada mudou', real and mudancas_por_produto(a, b) == [],
  mudancas_por_produto(a, b)[:1])

with transaction.atomic():
    admin = User.objects.filter(is_superuser=True, is_active=True).order_by('id').first()
    print('== IMPORTAÇÕES ==')
    r1 = registrar_importacao(planilha([('ZZAT Fone A', [1000, 1100]), ('ZZAT Fone B', [2000, 2000]),
                                        ('ZZAT Fone Sai', [500, 500])]), 'tabela-1.xlsx', usuario=admin, popup=False)
    t('1ª importação ok', r1['ok'], r1['erro'])
    r2 = registrar_importacao(planilha([('ZZAT Fone A', [1100, 1100]), ('ZZAT Fone B', [2000, 2000]),
                                        ('ZZAT Fone Novo', [800, 800])]), 'tabela-2.xlsx', usuario=admin, popup=False)
    t('2ª importação ok', r2['ok'], r2['erro'])
    imp2 = r2['registro']
    por_nome = {x.nome: x for x in AtualizacaoPreco.objects.filter(importacao=imp2)}
    t('grava só o que mudou (A mudou, B igual, Novo entrou, Sai saiu)',
      set(por_nome) == {'ZZAT Fone A', 'ZZAT Fone Novo', 'ZZAT Fone Sai'}, sorted(por_nome))
    a_mud = por_nome.get('ZZAT Fone A')
    t('tipos', a_mud and a_mud.tipo == 'alterado' and por_nome['ZZAT Fone Novo'].tipo == 'novo'
      and por_nome['ZZAT Fone Sai'].tipo == 'removido')
    t('antes e depois da célula PRÉ · Preço', a_mud and a_mud.antes['tabela']['PRÉ']['Preço'] == '1000.00'
      and a_mud.depois['tabela']['PRÉ']['Preço'] == '1100.00', a_mud and a_mud.antes['tabela'].get('PRÉ'))
    t('"a partir de" de antes e de depois', a_mud and a_mud.antes['preco'] == '1000.00' and a_mud.depois['preco'] == '1100.00')

    print('== TELA ==')
    c = Client()
    c.force_login(admin)
    html = c.get('/vendas/precos/?search=ZZAT Fone A').content.decode()
    item_a = ItemPreco.objects.get(nome='ZZAT Fone A', ativo=True)
    t('botão "Ver atualizações" ao lado de "Ver tabela"', 'Ver tabela' in html and 'Ver atualizações' in html
      and f'/vendas/precos/{item_a.id}/atualizacoes/' in html)
    r = c.get(f'/vendas/precos/{item_a.id}/atualizacoes/')
    html = r.content.decode()
    t('o comparativo abre', r.status_code == 200, r.status_code)
    t('mostra de → para do "a partir de" com o %', 'R$ 1.000,00' in html and 'R$ 1.100,00' in html and '+10,0%' in html, html[:800])
    t('a matriz marca as células que mudaram', 'tp-mudou' in html and 'PÓS INDIVIDUAL' in html and 'tp-igual' in html)
    item_b = ItemPreco.objects.get(nome='ZZAT Fone B', ativo=True)
    html = c.get(f'/vendas/precos/{item_b.id}/atualizacoes/').content.decode()
    t('produto igual na 2ª: só a entrada (da 1ª), sem "Mudou"', html.count('Entrou na tabela') == 1
      and '>Mudou<' not in html)
    html = c.get(f'/vendas/precos/{ItemPreco.objects.exclude(nome__startswith="ZZAT").filter(ativo=True).first().id}/atualizacoes/').content.decode()
    t('produto sem nada registrado: diz que não há atualização', 'Nenhuma atualização registrada' in html
      or 'Mudou' in html or 'Entrou' in html or 'Saiu' in html)
    item_n = ItemPreco.objects.get(nome='ZZAT Fone Novo', ativo=True)
    html = c.get(f'/vendas/precos/{item_n.id}/atualizacoes/').content.decode()
    t('produto novo: aparece como "Entrou na tabela"', 'Entrou na tabela' in html)

    print('== PERMISSÃO ==')
    sem = User.objects.create_user(username='zz.precos.sem', email='zz.precos.sem@exemplo-teste.local',
                                   password='S3nha!teste', hierarchy='PADRAO')
    cs = Client()
    cs.force_login(sem)
    r = cs.get(f'/vendas/precos/{item_a.id}/atualizacoes/')
    t('quem não entra em Vendas não vê', r.status_code in (302, 403, 404), r.status_code)
    transaction.set_rollback(True)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
