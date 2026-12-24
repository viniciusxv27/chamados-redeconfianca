"""Conf.IA e estoque (24/12/2026): toda pergunta de estoque sai da visão SAP, com possíveis vendas; LP só para o SUPERADMIN.

SAP, preço e faturas são dublês; banco descartável; nada sai para a internet nem chama o Claude.
Rodar: venv/bin/python -u teste_assistente_estoque_sap.py
"""
import os
import pathlib
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-sap-estoque-'))
(PASTA / 'zz_sap_estoque_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sapest'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sapest-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_sap_estoque_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json
import re
import subprocess
from datetime import date, timedelta

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone

from auditoria_sap import estoque as est
from auditoria_sap import mysql
from communications.models import CommunicationGroup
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
mock.patch.object(mysql, 'conexao', side_effect=AssertionError('teste tentou ler o MySQL do SAP')).start()

IQ, MB = 'iq09_20261123_175754', 'mb52_20261123_175858'
EXCEL_HA_10_DIAS = str((date.today() - timedelta(days=10) - date(1899, 12, 30)).days)
EXCEL_HA_120_DIAS = str((date.today() - timedelta(days=120) - date(1899, 12, 30)).days)


def mb(centro, dep, material, livre=0, transito=0, texto=''):
    return {'centro': centro, 'nome_1': f'EA MASTERCEL {centro}', 'deposito': dep, 'material': material,
            'texto_breve_material': texto or f'DESC SAP {material}', 'utilizacao_livre': str(livre),
            'transito_e_te': str(transito), 'bloqueado': '0', 'em_contr_qualidade': '0'}


def iq(material, serial, centro, dep, tipo='01', quando=EXCEL_HA_10_DIAS, status='DEPS'):
    return {'material': material, 'denominacao': f'DESC SAP {material}', 'n_de_serie': serial, 'centro': centro,
            'deposito': dep, 'tipo_de_estoque': tipo, 'status_sistema': status, 'status_usuario': None,
            'modificado_em': quando}


GALAXY, PELICULA, CARREGADOR, BOOMBOX, TV = 'TGSA609C2000', '22023386', '22019815', '22025654', '22099999'
MB52 = [
    {'centro': None, 'nome_1': None, 'deposito': None, 'material': None, 'texto_breve_material': None,
     'utilizacao_livre': '999', 'transito_e_te': '999', 'bloqueado': '0', 'em_contr_qualidade': '0'},
    mb('064E', 'LVUT', GALAXY, livre=2), mb('220L', 'LVUT', GALAXY, livre=5),
    mb('057E', None, GALAXY, transito=1),
    mb('057E', 'LVUT', PELICULA, livre=10),
    mb('057E', 'LVUT', CARREGADOR, livre=1), mb('057E', 'RPAR', CARREGADOR, livre=1),
    mb('045E', 'LVUT', CARREGADOR, livre=3), mb('220L', 'LVUT', CARREGADOR, livre=10),
    mb('045E', 'EXPO', TV, livre=1),
    # 26/11/2026: os centros de LP chegam na mesma MB52 e não podem aparecer no estoque de todos.
    dict(mb('018E', 'LVUT', GALAXY, livre=40), nome_1='LOJA SHOPPING VILA VELHA ES'),
    dict(mb('113E', 'LVUT', PELICULA, livre=7), nome_1='LOJA SHOPPING VITÓRIA'),
    dict(mb('101E', None, CARREGADOR, transito=2), nome_1='LOJA GUARAPARI'),
]
IQ09 = [
    iq(GALAXY, '350000000000001', '064E', 'LVUT', quando=EXCEL_HA_120_DIAS),
    iq(GALAXY, '350000000000002', '064E', 'LVUT'),
    *[iq(GALAXY, f'35000000000010{i}', '220L', 'LVUT') for i in range(5)],
    iq(GALAXY, '350000000000099', '057E', None, tipo='06', status='DEPS NREM'),
    iq(CARREGADOR, 'SC4H00000001', '057E', 'LVUT'),
    iq(CARREGADOR, 'SC4H00000002', '057E', 'RPAR'),
    iq(TV, 'TV000000000001', '045E', 'EXPO'),
]
CATALOGO = [
    {'cod_sap': GALAXY, 'cor': 'Azul', 'nome_comercial': 'Samsung Galaxy A57 5G 256GB', 'fabricante': 'Samsung',
     'categoria': 'Smartphones', 'subcategoria': 'Android', 'gama': 'Média'},
    {'cod_sap': PELICULA, 'cor': '', 'nome_comercial': 'Película Máquina Transparente Ovvi GS',
     'fabricante': 'Ovvi', 'categoria': 'Essenciais', 'subcategoria': 'Películas', 'gama': None},
    {'cod_sap': CARREGADOR, 'cor': 'Branco', 'nome_comercial': 'Carregador USB-C de 20W', 'fabricante': 'Geonav',
     'categoria': 'Essenciais', 'subcategoria': 'Carregadores', 'gama': None},
    # 24/11: a mesma categoria/fabricante com outra grafia (vinha duplicada no filtro).
    {'cod_sap': '22000001', 'cor': '', 'nome_comercial': 'Cabo ZZ', 'fabricante': 'GEONAV',
     'categoria': 'essenciais', 'subcategoria': 'Cabos', 'gama': None},
    {'cod_sap': '22000002', 'cor': '', 'nome_comercial': 'Roteador ZZ', 'fabricante': 'TP-Link',
     'categoria': 'Demais Eletrônicos', 'subcategoria': 'Áudio e Vídeo', 'gama': None},
    {'cod_sap': '22000003', 'cor': '', 'nome_comercial': 'Repetidor ZZ', 'fabricante': 'TP Link',
     'categoria': 'Demais eletrônicos', 'subcategoria': 'Áudio e vídeo', 'gama': None},
    {'cod_sap': '22000004', 'cor': '', 'nome_comercial': 'Extensor ZZ', 'fabricante': 'TP Link',
     'categoria': 'Demais Eletrônicos', 'subcategoria': 'Áudio e Vídeo', 'gama': None},
]
RENOVA = [
    {'fabricante': 'Samsung', 'modelo': 'Galaxy A57 5G 256GB', 'nome_comercial': 'Samsung Galaxy A57 5G 256GB',
     'desconto': '300.00', 'inicio': date.today() - timedelta(days=10), 'fim': date.today() + timedelta(days=6)},
]
VENDAS = [
    {'PDV': 'ANCHIETA', 'SKU': GALAXY, 'd30': 7, 'd90': 15, 'nome': 'Samsung Galaxy A57 5G 256GB'},
    {'PDV': 'ANCHIETA', 'SKU': PELICULA, 'd30': 4, 'd90': 9, 'nome': 'Película'},
    {'PDV': 'ANCHIETA', 'SKU': CARREGADOR, 'd30': 3, 'd90': 5, 'nome': 'Carregador'},
    {'PDV': 'ANCHIETA', 'SKU': BOOMBOX, 'd30': 3, 'd90': 3, 'nome': 'Caixa de Som JBL Boombox 4'},
    {'PDV': 'SEDE ADMINISTRATIVA', 'SKU': GALAXY, 'd30': 1, 'd90': 1, 'nome': 'x'},
]
leituras = []


def dublê(sql, parametros=()):
    leituras.append(sql)
    if 'MAX(execucao_id)' in sql:
        return [{'iq09': IQ, 'mb52': MB}]
    if 'FROM estoque_mb52' in sql:
        assert parametros == (MB,), parametros
        return [dict(r) for r in MB52]
    if 'FROM estoque_iq09' in sql:
        assert parametros == (IQ,), parametros
        return [dict(r) for r in IQ09]
    if 'produtos_nome_comercial' in sql:
        return [dict(r) for r in CATALOGO]
    if 'vw_vivogo_produtos_historico' in sql:
        return [dict(r) for r in VENDAS]
    if 'descontos_fabricante' in sql:
        hoje = parametros[0]
        return [dict(r) for r in RENOVA if r['inicio'] <= hoje <= r['fim']]
    raise AssertionError(sql)


mock.patch.object(mysql, '_consultar', side_effect=dublê).start()
from assistente import claude_client, ferramentas, portal  # noqa: E402

LAMPADA, FONE, CAPA, FONE_AZUL = '22019295', '22030001', '22030002', '22030003'
CATALOGO += [
    {'cod_sap': LAMPADA, 'cor': 'Branco', 'nome_comercial': 'Smart Lâmpada Wi-Fi', 'fabricante': 'Positivo',
     'categoria': 'Casa Inteligente', 'subcategoria': '', 'gama': None},
    {'cod_sap': FONE, 'cor': 'Preto', 'nome_comercial': 'Galaxy A17 5G 256GB', 'fabricante': 'Samsung',
     'categoria': 'Smartphones', 'subcategoria': '', 'gama': None},
    {'cod_sap': FONE_AZUL, 'cor': 'Azul', 'nome_comercial': 'Galaxy A17 5G 256GB', 'fabricante': 'Samsung',
     'categoria': 'Smartphones', 'subcategoria': '', 'gama': None},
    {'cod_sap': CAPA, 'cor': '', 'nome_comercial': 'Capa Ovvi iPhone 17 Preto', 'fabricante': 'Ovvi',
     'categoria': 'Essenciais', 'subcategoria': '', 'gama': None},
]
MB52 += [mb('046E', 'LVUT', LAMPADA, livre=2), mb('064E', 'LVUT', LAMPADA, livre=9), mb('057E', 'LVUT', FONE, livre=3),
         mb('057E', 'LVUT', CAPA, livre=6), mb('045E', 'LVUT', FONE_AZUL, livre=4), mb('043E', 'LVUT', TV, livre=1), mb('044E', 'LVUT', TV, livre=1)]
IQ09 += [iq(LAMPADA, '220192950040001', '046E', 'LVUT', quando=EXCEL_HA_120_DIAS), iq(LAMPADA, '220192950040002', '046E', 'LVUT', quando=EXCEL_HA_120_DIAS)]
VENDAS += [{'PDV': 'ANCHIETA', 'SKU': FONE, 'd30': 6, 'd90': 9, 'nome': 'Galaxy A17'}, {'PDV': 'ANCHIETA', 'SKU': '21000001', 'd30': 1, 'd90': 1, 'nome': 'Smart lâmpada wi-fi'}, {'PDV': 'ICONHA', 'SKU': FONE, 'd30': 2, 'd90': 3, 'nome': 'Galaxy A17'}]
PRECOS = {GALAXY: 2409.0, FONE: 1500.0, FONE_AZUL: 1500.0, PELICULA: 100.0, LAMPADA: 39.0}


def preco(material, nome='', indices=None):
    v = PRECOS.get(material)
    return v and {'nome': nome, 'valor': v, 'pix': round(v * .9, 2), 'parcela21': round(v / 21, 2), 'atualizado': '15/12/2026', 'grupos': [], 'grupo': 'PRÉ'}


mock.patch('auditoria_sap.views_estoque.preco_do_material', preco).start()
faturados = mock.patch.object(mysql, 'ler_seriais_faturados', return_value={}).start()
anchieta = Sector.objects.create(name='Loja Anchieta')
sede = Sector.objects.create(name='Escritório ZZ')


def pessoa(n, **k):
    return User.objects.create_user(username=f'zze.{n}', email=f'zze.{n}@exemplo-teste.local', password='S3nha!teste', first_name=n.title(), **k)


vend = pessoa('vend', hierarchy='PADRAO', sector=anchieta)
coord = pessoa('coord', hierarchy='ADMIN', sector=sede, job_title='Coordenador de Vendas')
sup = pessoa('sup', hierarchy='SUPERADMIN', sector=sede)


def cru(user, **args):
    return ferramentas.executar('estoque_sap', args, user, turno='zz')


def perg(user, **args):
    return json.loads(cru(user, **args))


print('Produto')
j = perg(vend, produto='galaxy a57')
p = j['produtos'][0]
t('parte da loja de quem pergunta', j['loja'] == 'Anchieta (057E)', j.get('loja'))
t('diz de quando é a carga do SAP', '23/11/2026' in j['fonte'] and 'SAP' in j['fonte'], j['fonte'])
t('na loja, a caminho e na rede', (p['livre_na_loja'], p['chegando_na_loja'], p['livre_na_rede']) == (0, 1, 7), p)
t('onde tem, da mais perto para a mais longe, com km', [(o['loja'], o['livre']) for o in p['onde_tem']] == [('Piúma (064E)', 2), ('Itaim Paulista (220L)', 5)] and p['onde_tem'][0]['km'] < 15, p['onde_tem'])
v = p['possiveis_vendas']
t('possíveis vendas: o ritmo e quanto falta', v['vendidos_30_dias'] == 7 and v['vendidos_90_dias'] == 15 and v['previsao_30_dias'] == 7
  and v['vendas_em_risco'] == 6, v)
t('com o valor que fica em risco', v['valor_em_risco'] == 'R$ 14.454,00', v)
t('de onde trazer', 'Piúma' in p['proximo_passo'], p.get('proximo_passo'))
t('o que oferecer enquanto isso, com saldo na loja', [a['produto'] for a in p['parecidos_na_loja']] == ['Galaxy A17 5G 256GB'], p.get('parecidos_na_loja'))
t('preço e voucher Renova', p['preco']['vitrine'] == 'R$ 2.409,00' and p['preco']['renova'] == 'R$ 300,00', p['preco'])
t('sem LP para quem não é SUPERADMIN', 'lp' not in cru(vend, produto='galaxy a57').lower().replace('help', ''), cru(vend, produto='galaxy a57'))
v = perg(vend, produto='galaxy a17')['produtos'][0]['possiveis_vendas']
t('com saldo: quanto dá para vender e quanto dura', v['da_para_vender'] == 3 and v['valor_possivel'] == 'R$ 4.500,00' and v['dura_dias'] == 15 and v['vendas_em_risco'] == 3, v)
t('plural, acento e "256 gb" separado não atrapalham', perg(vend, produto='películas')['produtos'][0]['produto'].startswith('Película')
  and perg(vend, produto='galaxy a57 256 gb')['produtos'][0]['livre_na_rede'] == 7)
t('capinha é capa', perg(vend, produto='capinha iphone 17')['produtos'][0]['produto'].startswith('Capa Ovvi'))
t('"a5" não traz tudo que tem 5', perg(vend, produto='iphone 1').get('produtos') == [])
t('número do material também acha', perg(vend, produto=PELICULA)['produtos'][0]['livre_na_loja'] == 10)
j = perg(vend, produto='galaxy z99 dobravel')
t('não achou: diz e mostra os parecidos', j['produtos'] == [] and any('Galaxy' in x['produto'] for x in j['parecidos']), j)
j = perg(vend, produto='pelicula; carregador')
t('dois produtos de uma vez', {x['produto'][:8] for x in j['produtos']} == {'Película', 'Carregad'})

p = perg(vend, produto='lampada')['produtos'][0]
t('código que veio só da venda não troca o nome nem a categoria', (p['produto'], p['categoria']) == ('Smart Lâmpada Wi-Fi', 'Casa Inteligente'), p)

print('Loja')
j = perg(sup, produto='lampada', loja='046E')
t('centro pelo código 046E é Norte Sul', j['loja'] == 'Shopping Norte Sul (046E)' and j['produtos'][0]['livre_na_loja'] == 2, j)
for escrito in ('E046', 'centro 046e', 'norte sul', 'Loja Norte Sul', 'Shopping Norte Sul'):
    t(f'"{escrito}" também', perg(sup, produto='lampada', loja=escrito).get('loja') == 'Shopping Norte Sul (046E)')
j = perg(sup, loja='centro')
t('nome que serve para duas lojas: pergunta qual', 'erro' in j and 'Centro de Vitória' in j['erro'] and 'Centro de Vila Velha' in j['erro'], j)
t('loja que não existe: diz', 'erro' in perg(sup, loja='zzz inexistente'))
j = perg(sup, produto='lampada')
t('escritório sem loja: a rede toda', j['loja'] == 'Rede toda' and j['produtos'][0]['livre_na_rede'] == 11)
t('vendedor pode pedir a rede', perg(vend, produto='lampada', loja='rede')['loja'] == 'Rede toda')

print('Visão da loja, sem produto')
j = perg(vend)
t('total e categorias', j['resumo']['livres_para_venda'] == 20 and j['resumo']['chegando'] == 1
  and any(c['categoria'] == 'Smartphones' and c['livre'] == 3 for c in j['resumo']['por_categoria']), j['resumo'])
t('oportunidades: o que gira e tem saldo, com o maior valor primeiro', j['possiveis_vendas'][0]['produto'].startswith('Galaxy A17')
  and j['possiveis_vendas'][0]['valor_possivel'] == 'R$ 4.500,00', j['possiveis_vendas'])
t('vendas em risco, com a loja que tem', j['vendas_em_risco'][0]['produto'].startswith('Samsung Galaxy A57') and 'Piúma' in j['vendas_em_risco'][0]['buscar_em'], j['vendas_em_risco'])
j = perg(sup, loja='iconha')
t('outra cor do mesmo aparelho cobre a venda: não é falta', not any('A17' in x['produto'] for x in j['vendas_em_risco'])
  and any('A17' in x['produto'] and x['da_para_vender'] == 2 for x in j['possiveis_vendas']), j)
j = perg(sup)
a17 = next(x for x in j['vendas_em_risco'] if 'A17' in x['produto'])
t('na rede, a sobra de uma loja não esconde a falta da outra', a17['vendas_em_risco'] == 3 and a17['lojas'] == ['Anchieta (057E): 3'], a17)
p = perg(sup, produto='galaxy a17')['produtos'][0]
t('e a ficha do produto dá o mesmo número', p['possiveis_vendas']['vendas_em_risco'] == 3 and p['possiveis_vendas']['da_para_vender'] == 5
  and p['falta_em'] == ['Anchieta (057E): 3'], p)
j = perg(sup, loja='norte sul')
t('parado há mais de 60 dias', j['parados'][0]['produto'] == 'Smart Lâmpada Wi-Fi' and j['parados'][0]['unidades'] == 2 and j['parados'][0]['dias'] >= 119, j['parados'])
j = perg(vend, categoria='smartphone')
t('só uma categoria', {x['produto'][:10] for x in j['possiveis_vendas']} == {'Galaxy A17'} and all(c['categoria'] == 'Smartphones' for c in j['resumo']['por_categoria']), j)

print('Serial')
j = perg(vend, serial='220192950040001')
t('diz a loja, o depósito e há quanto tempo', j['unidades'][0]['loja'] == 'Shopping Norte Sul (046E)' and j['unidades'][0]['situacao'].startswith('Livre para venda')
  and j['unidades'][0]['dias_parado'] >= 119 and j['unidades'][0]['produto'] == 'Smart Lâmpada Wi-Fi', j)
j = perg(vend, serial='SC4H00000002')
t('acha também o que está em reparo', j['unidades'][0]['situacao'].startswith('Reparo'), j)
j = perg(vend, produto='350000000000001')
t('serial escrito no campo do produto também', j.get('unidades') and j['unidades'][0]['loja'].startswith('Piúma'), j)
faturados.reset_mock()
j = perg(vend, serial='220192950042117')
t('fora do estoque: diz, e reconhece o produto pelo começo do número', j['unidades'] == [] and 'Smart Lâmpada' in j['nao_encontrado'], j)
t('a fatura só para quem vê a auditoria do SAP', not faturados.called and 'faturado' not in j['nao_encontrado'].lower(), j)
faturados.return_value = {'220192950042117': (date(2026, 12, 20), '12345')}
j = perg(sup, serial='220192950042117')
t('SUPERADMIN sabe que já foi faturado', '20/12/2026' in j['nao_encontrado'], j)
faturados.side_effect = mysql.SapIndisponivel('zz')
t('sem ler as faturas, responde o resto', 'Smart Lâmpada' in perg(sup, serial='220192950042117')['nao_encontrado'])

print('Estoque LP')
j = perg(sup, produto='galaxy a57')
t('SUPERADMIN recebe o LP junto, separado', j['produtos'][0]['estoque_lp']['livre'] == 40 and j['produtos'][0]['livre_na_rede'] == 7
  and j['produtos'][0]['estoque_lp']['lojas'][0]['loja'] == 'Shopping Vila Velha (018E)', j['produtos'][0])
t('e no resumo da loja', perg(sup)['estoque_lp']['livres_para_venda'] == 47)
j = perg(sup, loja='018E')
t('SUPERADMIN abre uma loja de LP', j['loja'] == 'Shopping Vila Velha (018E), Estoque LP' and j['resumo']['livres_para_venda'] == 40, j)
j = perg(sup, loja='guarapari', produto='carregador')
t('pelo nome também', j['loja'].startswith('Guarapari (101E)') and j['produtos'][0]['chegando_na_loja'] == 2, j)
for u in (vend, coord):
    for alvo in ('018E', 'E018', 'guarapari'):
        j = perg(u, loja=alvo)
        t(f'{u.first_name}: loja de LP {alvo} é só do SUPERADMIN', set(j) == {'erro'} and 'SUPERADMIN' in j['erro'], j)
    t(f'{u.first_name}: a página do LP não é lida pelo assistente', 'SUPERADMIN' in str(portal.ler_pagina(u, '/sap/estoque-lp/').get('erro')))
t('o SUPERADMIN lê a página', 'SUPERADMIN pode' not in str(portal.ler_pagina(sup, '/sap/estoque-lp/').get('erro')))

print('Falha do SAP')
with mock.patch.object(est, 'fotografia', side_effect=mysql.SapIndisponivel('fora do ar')):
    t('SAP fora do ar: diz, sem inventar', 'fora do ar' in perg(vend, produto='galaxy')['erro'])
foto_sv = {**est.fotografia(), 'vendas': None}
with mock.patch.object(est, 'fotografia', return_value=foto_sv):
    j = perg(vend, produto='galaxy a17')
    t('sem as vendas do Vivo GO: o saldo sai, a previsão não', j['produtos'][0]['livre_na_loja'] == 3 and 'previsao_30_dias' not in j['produtos'][0]['possiveis_vendas'], j)

print('Sempre a visão SAP')
S_ = claude_client.SYSTEM
t('a regra está no sistema, para toda conversa', 'estoque_sap' in S_ and 'qualquer conversa' in S_ and 'POSSÍVEIS VENDAS' in S_)
for q in ('Quais lampadas eu tenho no estoque sap do centro 046E?', '220192950042117 ta em qual estoque?', 'esse IMEI está em qual loja?', 'o que tem parado no estoque?'):
    t(f'lembra a ferramenta: {q[:38]}', 'estoque_sap' in claude_client.lembrete_de_estoque(q))
for q in ('quanto custa o vivo total', 'estoque de uniforme da loja', 'o mercadinho tem estoque de squeeze?', 'bom dia'):
    t(f'não atrapalha: {q}', claude_client.lembrete_de_estoque(q) == '')
fonte = open('assistente/claude_client.py', encoding='utf-8').read()
t('e o lembrete vai junto da pergunta, no lugar da hora', "_agora() + lembrete_de_estoque(mensagem)" in fonte)
t('a tela diz o que está fazendo', claude_client.rotulo_da_ferramenta('estoque_sap') == 'Consultando o estoque no SAP')
t('a ferramenta vai para o Claude', any(x['name'] == 'estoque_sap' for x in ferramentas.tools_schema()))

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
