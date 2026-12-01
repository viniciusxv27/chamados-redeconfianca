"""Gerenciamento de metas (01/12/2026): bases exportadas direto da Vivo ("Base serviços" e "BASE PRODUTO").

Pedido: "em /gestao-metas/importar/?competencia=2026-12 puxou os realizados errados, segue as duas bases".
A base de serviços traz quase tudo com "Status do Serviço" = "Não avaliado" (o BKO ainda não auditou) e a
importação só aceitava "Confirmado": ~86% das vendas ficavam de fora. Ela também chama a loja de "Filial",
a data de "Data" e o serviço técnico de "Serviço"; a de produtos traz o valor em "VALOR DE VENDA".

O que este teste cobre (só leitura de arquivo, sem banco):
- serviços: "Não avaliado" e "Confirmado" contam; "Cancelado" e linha com "Data de Cancelamento" não;
- loja pela "Filial", mês pela "Data", pilar pela coluna PILAR ("-" e "#N/A" ficam de fora);
- Fixa: R$ do pilar inteiro; TV = Alta TV; banda larga = Alta Banda Larga + Portabilidade (pela coluna "Serviço");
- produtos: valor pela "VALOR DE VENDA" (não "Valor Produto" nem "Valor Lucro"); RECARGA fora;
- o formato antigo (PDV / data_da_venda / Serviço Técnico) continua sendo lido.
"""
import io
import os
import sys
from datetime import datetime

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gmbv'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gmbv2'}}
django.setup()

import openpyxl

from gestao_metas import importacao

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def planilha(cabecalho, linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(cabecalho)
    for l_ in linhas:
        ws.append(list(l_))
    b = io.BytesIO()
    wb.save(b)
    return io.BytesIO(b.getvalue())


D = datetime(2031, 11, 3)
CAB_SERV = ['Filial', 'UF', 'Serviço', 'Serviço Remuneração', 'Nº da Venda', 'Data', 'Status BKO', 'Status do Serviço',
            'Valor Plano', 'Receita', 'Data de Cancelamento', 'NOVA RECEITA', 'PILAR']
servicos = planilha(CAB_SERV, [
    ('ZZ LOJA', 'ES', 'Alta Controle', 'x', 1, D, 'Não avaliado', 'Não avaliado', 55, 55, None, 19.25, 'MÓVEL'),
    ('ZZ LOJA', 'ES', 'Alta Pós', 'x', 2, D, 'Não avaliado', 'Confirmado', 100, 100, None, 100, 'MÓVEL'),
    ('ZZ LOJA', 'ES', 'Alta Pós', 'x', 3, D, 'Não avaliado', 'Cancelado', 999, 999, None, 999, 'MÓVEL'),
    ('ZZ LOJA', 'ES', 'Alta Pós', 'x', 4, D, 'Não avaliado', 'Não avaliado', 888, 888, D, 888, 'MÓVEL'),
    ('ZZ LOJA', 'ES', 'Alta Banda Larga', 'x', 5, D, 'Não avaliado', 'Não avaliado', 100, 100, None, 100, 'FIXA'),
    ('ZZ LOJA', 'ES', 'Portabilidade Fixa', 'x', 6, D, 'Não avaliado', 'Não avaliado', 90, 90, None, 90, 'FIXA'),
    ('ZZ LOJA', 'ES', 'Alta TV', 'x', 7, D, 'Não avaliado', 'Não avaliado', 120, 120, None, 120, 'FIXA'),
    ('ZZ LOJA', 'ES', 'Upgrade Fixa', 'x', 8, D, 'Não avaliado', 'Não avaliado', 20, 20, None, 20, 'FIXA'),
    ('ZZ LOJA', 'ES', 'SVA Móvel', 'x', 9, D, 'Não avaliado', 'Não avaliado', 30, 30, None, 30, 'SVA'),
    ('ZZ LOJA', 'ES', 'Seguro', 'x', 10, D, 'Não avaliado', 'Não avaliado', 40, 40, None, 40, 'SEGUROS'),
    ('ZZ LOJA', 'ES', 'Troca Fidelizada', 'x', 11, D, 'Não avaliado', 'Não avaliado', 0, 0, None, 0, '-'),
    ('ZZ LOJA', 'ES', 'Troca Fidelizada', 'x', 12, D, 'Não avaliado', 'Não avaliado', 0, 0, None, 0, '#N/A'),
])
CAB_PROD = ['Filial', 'UF', 'Produto', 'Tipo Produto Vivo', 'Nº Venda', 'Data da venda', 'Qtde.', 'Valor de Custo',
            'Valor de Custo Líquido', 'Valor Produto', 'VALOR DE VENDA', 'Valor Lucro', 'PILAR']
produtos = planilha(CAB_PROD, [
    ('ZZ LOJA', 'ES', 'x', 'Aparelhos Vivo', 1, D, 1, 500, 500, 1200, 1000, 900, 'SMARTPHONE'),
    ('ZZ LOJA', 'ES', 'x', 'Acessórios Vivo', 2, D, 1, 10, 10, 60, 50, 40, 'ESSENCIAIS'),
    ('ZZ LOJA', 'ES', 'x', 'Acessórios Vivo', 3, D, 1, 10, 10, 260, 250, 200, 'ELETRONICOS'),
    ('ZZ LOJA', 'ES', 'x', 'Recarga', 4, D, 1, 0, 0, 20, 20, 1, 'RECARGA'),
])

print('== BASE DE SERVIÇOS DA VIVO ==')
s = importacao.ler_base(servicos, 'Base serviços.xlsx')
a = s['agregado']
t('reconhece como base de serviços', s['tipo'] == 'servicos')
t('Móvel: "Não avaliado" + "Confirmado" contam, pela Receita (55 + 100)', a[('ZZ LOJA', '2031-11', 'movel')][0] == 155,
  a.get(('ZZ LOJA', '2031-11', 'movel')))
t('cancelado (status ou data de cancelamento) fica de fora', s['ignoradas'].get('serviço cancelado') == 2, s['ignoradas'])
fx = a[('ZZ LOJA', '2031-11', 'fixa')]
t('Fixa: R$ do pilar inteiro (100 + 90 + 120 + 20)', fx[0] == 330, fx)
t('Fixa: TV 1 e banda larga 2 pela coluna "Serviço"', fx[1] == 1 and fx[2] == 2, fx)
t('SVA e Seguros pela coluna PILAR', a[('ZZ LOJA', '2031-11', 'sva')][0] == 30 and a[('ZZ LOJA', '2031-11', 'seguros')][0] == 40)
t('pilar "-" e "#N/A" ficam de fora', s['ignoradas'].get('pilar fora da meta (-)') == 1
  and s['ignoradas'].get('pilar fora da meta (#N/A)') == 1, s['ignoradas'])
t('a Fixa tem o serviço técnico (sem aviso)', s['fixa_sem_tecnico'] is False)

print('\n== BASE DE PRODUTOS DA VIVO ==')
p = importacao.ler_base(produtos, 'BASE PRODUTO.xlsx')
a = p['agregado']
t('reconhece como base de produtos', p['tipo'] == 'produtos')
t('Smartphone pelo "VALOR DE VENDA" (1000), não Valor Produto nem Lucro', a[('ZZ LOJA', '2031-11', 'smartphone')][0] == 1000,
  a.get(('ZZ LOJA', '2031-11', 'smartphone')))
t('Essenciais e Eletrônicos', a[('ZZ LOJA', '2031-11', 'essenciais')][0] == 50
  and a[('ZZ LOJA', '2031-11', 'eletronicos')][0] == 250)
t('RECARGA fora', p['ignoradas'].get('pilar fora da meta (RECARGA)') == 1, p['ignoradas'])

print('\n== FORMATO ANTIGO CONTINUA ==')
antigo = planilha(['PDV', 'pilar', 'data_da_venda', 'Venda ativa', 'Status do Serviço', 'Serviço Técnico', 'Receita'], [
    ('ZZ LOJA', 'Fixa', '05/11/2031', '1', 'Confirmado', 'Alta Banda Larga', 90.0),
    ('ZZ LOJA', 'Fixa', '05/11/2031', '0', 'Confirmado', 'Alta Banda Larga', 999.0),
    ('ZZ LOJA', 'Móvel', '06/11/2031', '1', 'Cancelado', 'Alta Pós', 999.0),
])
o = importacao.ler_base(antigo, 'base_servicos.xlsx')
t('PDV / Venda ativa / Serviço Técnico como antes', o['agregado'][('ZZ LOJA', '2031-11', 'fixa')] == [90.0, 0, 1]
  and ('ZZ LOJA', '2031-11', 'movel') not in o['agregado'], dict(o['agregado']))

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
