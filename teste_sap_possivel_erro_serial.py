"""/sap/ (18/11/2026 e 15/12/2026): a mesma venda com o serial digitado errado é "IMEI errado".

O item do Vivo GO que "não está no SAP" e a venda do SAP que "não está no Vivo GO" são,
muitas vezes, a mesma venda com o serial digitado errado. A view só casa quando o SKU
também bate; com SKU diferente os dois lados ficavam nas listas. O par sai das duas abas e
aparece uma vez em "IMEI errado", com os dois seriais e por que casou (auditoria_sap/imei_errado.py):
CPF, produto, valor, loja, vendedor, dia e o próprio serial, um para um. O palpite fraco não
casa: a linha fica na lista dela, com "conferir". Sem NF continua na frente.

Banco descartável (sqlite, syncdb) e MySQL do SAP dublê: nada sai daqui.
"""
import os
import pathlib
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-sap-serial-par-'))
(PASTA / 'zz_sap_serial_par_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sapsp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sapsp-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_sap_serial_par_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import requests
from django.contrib.auth import get_user_model
from django.utils import timezone

from auditoria_sap import espelho, mysql
from auditoria_sap import renova as sap_renova
from auditoria_sap.espelho import linhas_nao_lancadas_no_sap, sincronizar
from auditoria_sap.models import (TIPO_NAO_LANCADA_NO_SAP, LinhaAuditoria, com_tipo_principal, q_da_tela)

User = get_user_model()
D = Decimal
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
# Nenhuma conexão com o MySQL do SAP: o que não for dublê explode aqui.
mock.patch.object(mysql, 'conexao', side_effect=AssertionError('teste tentou ler o MySQL do SAP')).start()
mock.patch.object(mysql, 'ler_formas_de_pagamento', return_value={}).start()
itens_de_la = mock.patch.object(mysql, 'ler_itens_vivogo', return_value=[]).start()
notas_de_la = mock.patch.object(mysql, 'ler_notas_sap', return_value=[]).start()
mock.patch.object(sap_renova, 'ler_do_sap', return_value={}).start()

HOJE = timezone.localdate()
MES_PASSADO = HOJE.replace(day=1) - timedelta(days=1)
DIA = HOJE.replace(day=1)          # um dia do mês corrente que nunca é "futuro"


def linha_sap(**troca):
    """Uma linha da vw_auditoria_visao_geral, como o MySQL devolve."""
    base = {
        'TIPO_ERRO': 'SERIAL ERRADO NO VIVO GO', 'DATA_VENDA': DIA, 'PDV': 'ICONHA', 'LOJA_VIVOGO': 'ICONHA',
        'ID_VENDA': '9000001', 'NOME_CLIENTE': 'CLIENTE ZZ', 'DOCUMENTO_VIVOGO': '085.114.656-26',
        'DOCUMENTO_SAP': '085.114.656-26', 'PRODUTO_VIVOGO': 'Película', 'PRODUTO_SAP': 'PELICULA',
        'SKU_VIVOGO': '22023374', 'COD_MATERIAL_SAP': '22023374',
        'SERIAL_VIVOGO': '2202337410035656', 'SERIAL_SAP': '220233741035656',
        'ORDEM_SAP': 'PADR', 'NUM_FAT_SAP': '9113964600', 'STATUS_NF': 'COM NF',
        'VALOR_SAP': D('89.00'), 'VALOR_VIVO_GO': D('89.00'), 'DIFERENCA_VALOR': D('0.00'),
        'STATUS_DOCUMENTO': 'OK', 'STATUS_PRODUTO': 'OK', 'STATUS_VALOR': 'OK', 'STATUS_LOJA': 'OK',
        'STATUS_DATA': 'OK', 'DIFERENCA_EXPLICITA': 'SERIAL ERRADO NO VIVO GO',
    }
    base.update(troca)
    return base


def item_vivogo(**troca):
    """Uma linha da vw_conferencia_vendas_produtos (Vivo GO sem o serial no SAP)."""
    base = {
        'PDV': 'ICONHA', 'DATA_VENDA': DIA, 'ID_VENDA': '7000001', 'NOME_CLIENTE': 'COMPRADOR ZZ',
        'CPF_CLIENTE_VIVOGO': '111.222.333-44', 'NOME_COMERCIAL_PRODUTO': 'Carregador 20W',
        'TIPO_PRODUTO': 'Produto Vivo - Estoque Avançado', 'SKU': 'SKU-A',
        'IMEI_ORIGINAL': '35000000000001', 'IMEI_CONSULTA': '35000000000001',
        'RECEITA_VIVOGO': D('219.00'), 'QTD_VENDIDA': 1, 'VENDEDOR': 'VENDEDOR ZZ',
    }
    base.update(troca)
    return base


chefe = User.objects.create_user(username='zzsap.chefe', email='zzsap.chefe@exemplo-teste.local',
                                 password='S3nha!teste', first_name='Chefe', last_name='ZZ',
                                 hierarchy='SUPERADMIN', is_superuser=True)
cliente = Client()
cliente.force_login(chefe)


def tela(q):
    r = cliente.get('/sap/' + q)
    return r, r.content.decode()



from auditoria_sap.models import CHAVE_CONFERIR_IMEI, CHAVE_IMEI, MARCA_POSSIVEL_SERIAL, TIPO_IMEI_ERRADO

ONTEM = DIA + timedelta(days=1) if DIA + timedelta(days=1) <= HOJE else DIA


def sap(cpf, cod, serial, nf, valor, **troca):
    return linha_sap(TIPO_ERRO='VENDA NÃO ENCONTRADA NO VIVO GO', ID_VENDA='', DOCUMENTO_VIVOGO='',
                     SERIAL_VIVOGO='', SKU_VIVOGO='', PRODUTO_VIVOGO='', DOCUMENTO_SAP=cpf,
                     COD_MATERIAL_SAP=cod, SERIAL_SAP=serial, NUM_FAT_SAP=nf, VALOR_SAP=D(valor),
                     VALOR_VIVO_GO=None, DIFERENCA_VALOR=None, **troca)


def vg(venda, cpf, sku, serial, valor, **troca):
    return item_vivogo(ID_VENDA=venda, CPF_CLIENTE_VIVOGO=cpf, SKU=sku, IMEI_ORIGINAL=serial,
                       IMEI_CONSULTA=serial, RECEITA_VIVOGO=D(valor), **troca)


auditoria = [
    # 1) Galaxy: SKU de cor diferente (B2000 × B4000) e um dígito a mais no serial.
    sap('111.111.111-11', 'TGSA609B4000', '358852341590844', 'NF-GALAXY', '2498.87'),
    # 2) chip × chip do mesmo cliente, ICCIDs diferentes.
    sap('222.222.222-22', 'YBSC001J4000', '89551132269005843386', 'NF-CHIP', '13.00'),
    # 3) mesmo SKU, um dia depois.
    sap('333.333.333-33', '22023388', '220233880107102', 'NF-SKU', '69.00', DATA_VENDA=ONTEM),
    # 4) outro cliente, mas o serial a um dígito do SAP na mesma loja: é serial
    #    incorreto (23/11/2026 — antes "não é par").
    sap('444.444.444-44', '22022764', '220227640000268', 'NF-OUTRO-CLIENTE', '44.11'),
    # 5) mesmo cliente, 10 dias antes, serial a um dígito: é par (15/12/2026; antes o limite era 3 dias).
    sap('555.555.555-55', 'TGMO61852000', '354332912808853', 'NF-LONGE', '1229.00', DATA_VENDA=DIA - timedelta(days=10)),
    # 6) mesmo cliente e dia, produto e valor diferentes: não é par.
    sap('666.666.666-66', '22022526', '22022526383968', 'NF-OUTRO-PRODUTO', '218.99'),
    # 7) um chip no SAP para dois chips no Vivo GO: só um par.
    sap('777.777.777-77', 'YBSC001J4000', '89551132369003622350', 'NF-UM-CHIP', '13.00'),
    # 8) par com a nota pendente: continua em Sem NF.
    sap('888.888.888-88', 'TGSA58664000', '357884918083078', 'NF-SEM-NF', '989.07', STATUS_NF='SEM NF'),
]
itens = [
    vg('V-GALAXY', '111.111.111-11', 'TGSA609B2000', '3588523141590844', '2498.87'),
    vg('V-CHIP', '222.222.222-22', '', '89551132369005843386', '13.00'),
    vg('V-SKU', '333.333.333-33', '22023388', '220233880107101', '69.00'),
    vg('V-OUTRO-CLIENTE', '999.999.999-99', '22020801', '2202276440000268', '44.10'),
    vg('V-LONGE', '555.555.555-55', 'TGMO61852000', '324332912808853', '1229.00'),
    vg('V-OUTRO-PRODUTO', '666.666.666-66', '22023263', '220232630107366', '89.00'),
    vg('V-CHIP-A', '777.777.777-77', '', '89551132369003622351', '13.00'),
    vg('V-CHIP-B', '777.777.777-77', '', '89551132469001234404', '13.00'),
    vg('V-SEM-NF', '888.888.888-88', 'TGSA58662000', '357884618083078', '1099.07'),
]

print('== 1) O PAR NA LEITURA DO SAP ==')
with mock.patch.object(mysql, 'ler_visao_geral', return_value=[dict(b) for b in auditoria]), \
        mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[dict(i) for i in itens]):
    sincronizar()

def marcada(**f):
    l = LinhaAuditoria.objects.filter(ativa=True, **f).first()
    return l is not None and MARCA_POSSIVEL_SERIAL in (l.dados or {}), l

for venda, nf, nome in (('V-GALAXY', 'NF-GALAXY', 'serial com um dígito a mais e SKU de outra cor'),
                        ('V-CHIP', 'NF-CHIP', 'chip × chip do mesmo cliente'),
                        ('V-SKU', 'NF-SKU', 'mesmo SKU, um dia depois')):
    a, la = marcada(id_venda=venda, tipo_erro=TIPO_NAO_LANCADA_NO_SAP)
    b, lb = marcada(num_fat_sap=nf)
    t(f'par: {nome}', a and b, (a, b))
t('a marca diz o outro lado do par', 'NF-GALAXY' in marcada(id_venda='V-GALAXY')[1].dados[MARCA_POSSIVEL_SERIAL]
  and 'V-GALAXY' in marcada(num_fat_sap='NF-GALAXY')[1].dados[MARCA_POSSIVEL_SERIAL])
t('par: outro cliente, serial a um dígito na mesma loja (serial incorreto)',
  marcada(id_venda='V-OUTRO-CLIENTE')[0] and marcada(num_fat_sap='NF-OUTRO-CLIENTE')[0])
t('par: mesmo cliente e serial a um dígito, 10 dias depois',
  marcada(id_venda='V-LONGE')[0] and marcada(num_fat_sap='NF-LONGE')[0])
for venda, nf, nome in (('V-OUTRO-PRODUTO', 'NF-OUTRO-PRODUTO', 'outro produto e outro valor'),):
    t(f'não é par: {nome}', not marcada(id_venda=venda)[0] and not marcada(num_fat_sap=nf)[0])
chips = [marcada(id_venda=v)[0] for v in ('V-CHIP-A', 'V-CHIP-B')]
t('um chip no SAP explica só um dos dois chips do Vivo GO (o de serial mais parecido)',
  chips == [True, False] and marcada(num_fat_sap='NF-UM-CHIP')[0], chips)

print('\n== 2) NA TELA ==')
def na_aba(grupo):
    r = cliente.get(f'/sap/?grupo={grupo}&mes=todos&situacao=todas')
    linhas = list(r.context['pagina'].paginator.object_list)
    return r, {l.id_venda for l in linhas} | {l.num_fat_sap for l in linhas}

r, nao_sap = na_aba('nao_sap')
t('a aba "Lançadas no Vivo GO e não no SAP" não mostra os pares',
  not {'V-GALAXY', 'V-CHIP', 'V-SKU', 'V-CHIP-A', 'V-OUTRO-CLIENTE', 'V-LONGE'} & nao_sap, nao_sap)
t('e continua mostrando o resto', {'V-OUTRO-PRODUTO', 'V-CHIP-B'} <= nao_sap, nao_sap)
r, vivogo = na_aba('vivogo')
t('a aba "Lançado no SAP e não no Vivo GO" não mostra os pares',
  not {'NF-GALAXY', 'NF-CHIP', 'NF-SKU', 'NF-UM-CHIP', 'NF-OUTRO-CLIENTE', 'NF-LONGE'} & vivogo, vivogo)
t('e continua mostrando o resto', {'NF-OUTRO-PRODUTO'} <= vivogo, vivogo)
grupos = {g['chave']: g['n'] for g in r.context['grupos']}
t('as contagens das abas já vêm sem os pares', grupos.get('nao_sap') == 2 and grupos.get('vivogo') == 1, grupos)
t('e cada par conta uma vez em "IMEI errado"', grupos.get('serial') == 6, grupos)
r, serial = na_aba('serial')
html = r.content.decode()
t('a aba "IMEI errado" mostra a linha do SAP de cada par, e só ela',
  {'NF-GALAXY', 'NF-CHIP', 'NF-SKU', 'NF-UM-CHIP', 'NF-OUTRO-CLIENTE', 'NF-LONGE'} <= serial
  and not any(str(x).startswith('V-') for x in serial), serial)
t('com o tipo IMEI ERRADO', {l.tipo_principal for l in r.context['pagina']} == {TIPO_IMEI_ERRADO})
t('com os dois seriais, a venda do Vivo GO e por que casou', '3588523141590844' in html and '358852341590844' in html
  and '#V-GALAXY' in html and 'Por que casou: mesmo CPF' in html and 'serial a 1 dígito de diferença' in html)
t('o tipo gravado é o da auditoria', marcada(num_fat_sap='NF-GALAXY')[1].tipo_erro == 'VENDA NÃO ENCONTRADA NO VIVO GO')
t('a busca acha o par pela venda e pelo serial do Vivo GO', all(
    [l.num_fat_sap for l in cliente.get(f'/sap/?grupo=todos&mes=todos&q={q}').context['pagina']] == ['NF-GALAXY']
    for q in ('V-GALAXY', '3588523141590844')))
t('o filtro de tipo acha os IMEI errados', cliente.get('/sap/', {'grupo': 'serial', 'mes': 'todos', 'tipo': TIPO_IMEI_ERRADO})
  .context['pagina'].paginator.count == 6)
galaxy = marcada(num_fat_sap='NF-GALAXY')[1]
from django.urls import reverse
j = cliente.get(reverse('auditoria_sap:detalhe', args=[galaxy.pk])).json()
t('a ficha da linha abre, só com texto', j['ok'] and all(isinstance(c['valor'], (str, type(None))) for c in j['campos'])
  and any('IMEI ERRADO' in (c['valor'] or '') for c in j['campos']))
from api_mobile.modulos.sap import linha_json
jl = linha_json(com_tipo_principal(LinhaAuditoria.objects.filter(pk=galaxy.pk)).get(), None)
t('o app recebe o mesmo: tipo, venda, os dois seriais e o motivo', jl['tipo'] == TIPO_IMEI_ERRADO and jl['tambem'] is None
  and jl['venda'] == 'V-GALAXY' and '3588523141590844' in jl['diferente'] and 'Por que casou' in jl['diferente']
  and jl['imei_errado']['nota'] == 'NF-GALAXY', jl)
r, sem_nf = na_aba('sem_nf')
t('par sem NF: o lado do SAP continua em "Sem NF" (a nota é outro problema)', 'NF-SEM-NF' in sem_nf, sem_nf)
t('e o lado do Vivo GO sai como os outros', 'V-SEM-NF' not in sem_nf and 'V-SEM-NF' not in nao_sap)
html = r.content.decode()
t('e diz "também: IMEI errado"', 'também: IMEI errado' in html)
# O lado do Vivo GO dos 7 pares (o do par sem NF junto).
t('a tela diz quantas linhas são a outra ponta de um par', r.context['serial_tirados'] == 7
  and 'conta uma vez por venda' in html and 'o D-1 concilia' not in html, r.context['serial_tirados'])
r = cliente.get('/sap/painel/?mes=todos')
t('o painel abre', r.status_code == 200, r.status_code)

print('\n== 3) LEITURAS SEGUINTES ==')
# O SAP corrigiu a venda do Galaxy (a linha sumiu): o item do Vivo GO volta para a lista.
sem_galaxy = [dict(b) for b in auditoria if b['NUM_FAT_SAP'] != 'NF-GALAXY']
with mock.patch.object(mysql, 'ler_visao_geral', return_value=sem_galaxy), \
        mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[dict(i) for i in itens]):
    sincronizar()
t('sem o outro lado, o item volta a aparecer', not marcada(id_venda='V-GALAXY')[0])
# A leitura do Vivo GO falhou: a marca do lado SAP fica como estava (não pisca na tela).
with mock.patch.object(mysql, 'ler_visao_geral', return_value=sem_galaxy), \
        mock.patch.object(mysql, 'ler_vendas_sem_sap', side_effect=mysql.SapIndisponivel('fora do ar')):
    sincronizar()
t('Vivo GO fora do ar: o lado SAP continua marcado', marcada(num_fat_sap='NF-CHIP')[0]
  and marcada(id_venda='V-CHIP')[0])
t('e a ficha do par fica inteira', (marcada(num_fat_sap='NF-CHIP')[1].imei_errado or {}).get('venda') == 'V-CHIP')

print('\n== 4) 2 DE 3 INDÍCIOS DA QUERY (19/11/2026) ==')
# A query viu a venda no Vivo GO, mas sem os 3 indícios: chama de "não encontrada".
indicios = [
    # mesmo SKU e dia na loja, CPF diferente: o item do Vivo GO que sobrou sai junto.
    sap('121.212.121-21', '22023386', '220233860409970', 'NF-IND-PAR', '69.00', PDV='EMBU DAS ARTES',
        PONTUACAO_INDICIOS='2', INDICIOS_LOCALIZACAO='CPF=NÃO | SKU=OK | DATA=OK | VALOR=OK'),
    # 2 indícios e nenhum item do Vivo GO que confirme: fica na lista, avisada (15/12/2026).
    sap('131.313.131-31', 'TGSA61564000', '356599706085561', 'NF-IND-SO', '1564.04', PDV='ITACIBA',
        PONTUACAO_INDICIOS='2', INDICIOS_LOCALIZACAO='CPF=OK | SKU=NÃO | DATA=OK | VALOR=OK'),
    # 1 indício só: continua na lista.
    sap('141.414.141-41', '22025568', '22025568102717', 'NF-IND-UM', '3999.00', PDV='JACARAÍPE',
        PONTUACAO_INDICIOS='1', INDICIOS_LOCALIZACAO='CPF=OK | SKU=NÃO | DATA=NÃO | VALOR=NÃO'),
]
itens_ind = [vg('V-IND-PAR', '989.898.989-89', '22023386', '220233860490970', '69.00', PDV='EMBU DAS ARTES')]
with mock.patch.object(mysql, 'ler_visao_geral', return_value=[dict(b) for b in sem_galaxy + indicios]), \
        mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[dict(i) for i in itens + itens_ind]):
    sincronizar()
a_, l = marcada(num_fat_sap='NF-IND-PAR')
t('2 de 3 indícios e o item do Vivo GO: IMEI errado, com os algarismos invertidos contando um',
  a_ and 'mesmo SKU, serial a 1 dígito' in l.dados[MARCA_POSSIVEL_SERIAL], l and l.dados.get(MARCA_POSSIVEL_SERIAL))
t('e o item do Vivo GO da mesma loja/dia/SKU sai junto', marcada(id_venda='V-IND-PAR')[0])
a_, l = marcada(num_fat_sap='NF-IND-SO')
t('2 de 3 sem item do Vivo GO que confirme: não some, fica para conferir', not a_ and 'CPF=OK' in l.conferir_imei)
t('1 indício só: continua na lista', not marcada(num_fat_sap='NF-IND-UM')[0])
r, vivogo = na_aba('vivogo')
t('a aba mostra as que não têm par e não a que tem', {'NF-IND-UM', 'NF-IND-SO'} <= vivogo and 'NF-IND-PAR' not in vivogo, vivogo)
t('com o aviso na linha', 'Pode ser IMEI errado' in r.content.decode())
t('os pares de antes continuam marcados', marcada(num_fat_sap='NF-CHIP')[0] and marcada(id_venda='V-SKU')[0])

print('\n== 5) SERIAL INCORRETO: O CHIP VIZINHO DA CARTELA (23/11/2026) ==')
# "Está interpretando como não lançado no Vivo GO, uma aba sai e corrige a outra": a loja
# bipou no Vivo GO o chip vizinho. CPFs diferentes, ICCID a dois dígitos.
vizinhos = [
    sap('202.020.202-02', 'YBSC001J4000', '89551132269005840465', 'NF-VIZINHO', '13.00', PDV='GLÓRIA'),
    # IMEI com um dígito trocado, outro cliente, dois dias depois.
    sap('212.121.212-12', 'TGSA58662000', '357884917661402', 'NF-IMEI-TROCADO', '1099.00', PDV='GLÓRIA'),
    # três dígitos de diferença: não é par.
    sap('232.323.232-32', 'YBSC001J4000', '89551132269005840999', 'NF-TRES-DIGITOS', '13.00', PDV='PIUMA'),
    # chip no SAP × aparelho no Vivo GO: não é par, por mais que o número pareça.
    sap('242.424.242-42', 'YBSC001J4000', '89551132269005840123', 'NF-CHIP-X-APARELHO', '13.00', PDV='VIANA'),
    # serial a um dígito, mas em OUTRA loja: não é par.
    sap('252.525.252-52', '22023388', '220233880107555', 'NF-OUTRA-LOJA', '69.00', PDV='ANCHIETA'),
    # serial a um dígito, mesma loja, 5 dias depois: não é par.
    sap('262.626.262-62', '22023388', '220233880107777', 'NF-5-DIAS', '69.00', PDV='MIRACEMA',
        DATA_VENDA=DIA + timedelta(days=5) if DIA + timedelta(days=5) <= HOJE else DIA - timedelta(days=5)),
]
itens_viz = [
    vg('V-VIZINHO', '303.030.303-03', '', '89551132269005840457', '13.00', PDV='GLÓRIA'),
    vg('V-IMEI-TROCADO', '313.131.313-13', 'TGSA58662000', '357884917661502', '1099.00', PDV='GLÓRIA',
       DATA_VENDA=DIA + timedelta(days=2) if DIA + timedelta(days=2) <= HOJE else DIA - timedelta(days=2)),
    vg('V-TRES-DIGITOS', '333.000.333-33', '', '89551132269005840111', '13.00', PDV='PIUMA'),
    vg('V-CHIP-X-APARELHO', '343.434.343-43', 'TGSA58662000', '9551132269005840123', '13.00', PDV='VIANA'),
    vg('V-OUTRA-LOJA', '353.535.353-53', '22023388', '220233880107556', '69.00', PDV='ICONHA'),
    vg('V-5-DIAS', '363.636.363-63', '22023388', '220233880107778', '69.00', PDV='MIRACEMA'),
]
with mock.patch.object(mysql, 'ler_visao_geral', return_value=[dict(b) for b in sem_galaxy + indicios + vizinhos]), \
        mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[dict(i) for i in itens + itens_ind + itens_viz]):
    sincronizar()
a_, l = marcada(num_fat_sap='NF-VIZINHO')
t('chip vizinho (outro CPF, 2 dígitos): os dois lados saem', a_ and marcada(id_venda='V-VIZINHO')[0])
t('a marca diz por quê', l and 'chip × chip, serial a 2 dígitos de diferença, mesma loja' in l.dados[MARCA_POSSIVEL_SERIAL],
  l and l.dados.get(MARCA_POSSIVEL_SERIAL))
t('IMEI com um dígito trocado, 2 dias depois: par', marcada(num_fat_sap='NF-IMEI-TROCADO')[0]
  and marcada(id_venda='V-IMEI-TROCADO')[0])
for venda, nf, nome in (('V-TRES-DIGITOS', 'NF-TRES-DIGITOS', 'três dígitos de diferença'),
                        ('V-CHIP-X-APARELHO', 'NF-CHIP-X-APARELHO', 'chip × aparelho'),
                        ('V-OUTRA-LOJA', 'NF-OUTRA-LOJA', 'outra loja'),
                        ('V-5-DIAS', 'NF-5-DIAS', '5 dias de distância')):
    t(f'não é par: {nome}', not marcada(id_venda=venda)[0] and not marcada(num_fat_sap=nf)[0])
r, vivogo = na_aba('vivogo')
r, nao_sap = na_aba('nao_sap')
t('o serial incorreto não aparece mais como "não lançado" em aba nenhuma',
  not {'NF-VIZINHO', 'NF-IMEI-TROCADO'} & vivogo and not {'V-VIZINHO', 'V-IMEI-TROCADO'} & nao_sap)
t('os que não são par continuam nas abas', {'NF-TRES-DIGITOS', 'NF-CHIP-X-APARELHO', 'NF-OUTRA-LOJA'} <= vivogo
  and {'V-TRES-DIGITOS', 'V-CHIP-X-APARELHO', 'V-OUTRA-LOJA'} <= nao_sap, (vivogo, nao_sap))
t('os pares de antes continuam marcados', marcada(num_fat_sap='NF-CHIP')[0] and marcada(num_fat_sap='NF-IND-PAR')[0])

print('\n== 6) TODAS AS PROVAS (15/12/2026) ==')
# "Ele não tá identificando certo o IMEI errado, precisa fazer todas as verificações de nome, SKU, faturamento":
# o serial errado pode existir no SAP (é de outra unidade) e o item sai como "ENCONTRADO" com a nota de outro.
def achado(venda, cpf, nome, sku, serial, cpf_sap, serial_sap, nf, material, valor, pdv='VIANA', **troca):
    return {'STATUS_LOCALIZACAO': 'ENCONTRADO', 'PDV': pdv, 'DATA_VENDA': DIA, 'ID_VENDA': venda,
            'CPF_VIVOGO_NORMALIZADO': cpf, 'CPF_SAP_NORMALIZADO': cpf_sap, 'NOME_COMERCIAL_PRODUTO': nome,
            'TIPO_PRODUTO': '', 'SKU': sku, 'IMEI_ORIGINAL': serial, 'HEXADECIMAL_SAP': serial_sap, 'NUM_FAT_SAP': nf,
            'COD_MATERIAL_SAP': material, 'RECEITA_VIVOGO': D(valor), 'VENDEDOR': 'VENDEDOR ZZ', **troca}


def nota(cpf, nf, material, nome, serial, valor, vendedor=''):
    return {'cnpj_cpf': cpf, 'num_fat': nf, 'dt_fatura': DIA, 'cod_mat': material, 'desc_material': nome,
            'hexadecimal': serial, 'vl_faturado': D(valor), 'vendedor': vendedor}


CHIP = 'SimCard/Micro/Nano 5G'
achados = [
    # o chip que o cliente 1 levou foi lançado com o serial do chip do cliente 2.
    achado('V-DE-OUTRO', '40000000001', CHIP, '', '89551132269000000101', '40000000002', '89551132269000000101',
           'NF-DO-DOIS', 'YBSC001J4000', '13.00'),
    # este bateu com o próprio cliente: não explica mais nada.
    achado('V-CERTO', '40000000003', CHIP, '', '89551132269000000303', '40000000003', '89551132269000000303',
           'NF-CERTA', 'YBSC001J4000', '13.00'),
    # a película lançada duas vezes: a primeira certa.
    achado('V-RELANCADA', '40000000004', 'Película Fosca', '22023387', '220233870000444', '40000000004',
           '220233870000444', 'NF-PELICULA', '22023387', '89.00'),
    # de onde se aprende que o carregador 22019815 do Vivo GO é o 22022526 do SAP.
    *[achado(f'V-APRENDE-{i}', f'4100000000{i}', 'Carregador USB-C de 20W', '22019815', f'C4H61721752Q{i}',
             f'4100000000{i}', f'C4H61721752Q{i}', f'NF-APRENDE-{i}', '22022526', '219.00') for i in (1, 2)],
]
notas = [nota('40000000004', 'NF-PELICULA', '22023387', 'FILME FOSCA', '220233870000444', '89.00'),
         nota('40000000014', 'NF-NA-TELA', '22023387', 'FILME FOSCA', '220233870005555', '89.00')]
outros = dict(PDV='VIANA')
de_la = [
    sap('40000000001', 'YBSC001J4000', '89551132269000009909', 'NF-DO-UM', '13.00', **outros),
    sap('40000000003', 'YBSC001J4000', '89551132269000008808', 'NF-SEGUNDO-CHIP', '13.00', **outros),
    sap('40000000005', '22022526', '22022526385125', 'NF-CARREGADOR', '208.05', **outros),
    # mesmo cliente, dia e valor, mas outro produto: não casa, avisa.
    sap('40000000006', '22024927', '220249270001111', 'NF-CAPA', '99.00', **outros),
    # duas vendas do SAP igualmente perto do mesmo chip, outros CPFs: uma casa (para conferir), a outra fica avisada.
    sap('40000000007', 'YBSC001J4000', '89551132269000007010', 'NF-EMPATE-A', '13.00', **outros),
    sap('40000000008', 'YBSC001J4000', '89551132269000007100', 'NF-EMPATE-B', '13.00', **outros),
    # mesmo produto, valor, loja e dia, sem CPF nem serial: com um candidato casa, com dois só avisa.
    sap('40000000010', '22023262', '220232620001010', 'NF-FILME-1', '89.00', PDV='PIUMA'),
    sap('40000000011', '22023262', '220232620002020', 'NF-FILME-2', '89.00', PDV='PIUMA'),
    sap('40000000012', '22023386', '220233860003030', 'NF-UNICA', '69.00', PDV='MIRACEMA'),
    # já está na tela como serial errado, pela venda V-ERRADA.
    linha_sap(ID_VENDA='V-ERRADA', DOCUMENTO_SAP='40000000014', SERIAL_SAP='220233870005555', NUM_FAT_SAP='NF-NA-TELA',
              COD_MATERIAL_SAP='22023387', SKU_VIVOGO='22023387', SERIAL_VIVOGO='1', PDV='VIANA'),
    # o mesmo cliente comprou em outra loja: cada loja vê a linha dela.
    sap('40000000013', '22023388', '220233880007777', 'NF-LOJA-A', '89.00', PDV='ANCHIETA'),
]
de_ca = [
    vg('V-REPETIDA', '40000000004', '22023387', '22023387000444', '89.00', **outros),
    vg('V-CARREGADOR', '40000000005', '22019815', 'SEM-NADA-A-VER', '219.00',
       NOME_COMERCIAL_PRODUTO='Carregador USB-C de 20W', **outros),
    vg('V-CABO', '40000000006', '22019815', '990000000000', '99.00', NOME_COMERCIAL_PRODUTO='Carregador USB-C de 20W', **outros),
    vg('V-EMPATE', '40000000009', '', '89551132269000007000', '13.00', NOME_COMERCIAL_PRODUTO=CHIP, **outros),
    vg('V-FILME', '40000000020', '22023262', '777000000000001', '89.00', PDV='PIUMA'),
    vg('V-UNICA', '40000000021', '22023386', '888000000000002', '69.00', PDV='MIRACEMA'),
    vg('V-DE-NOVO', '40000000014', '22023387', '220233870005556', '89.00', **outros),
    vg('V-OUTRA-PECA', '40000000014', '22023387', '333000000000003', '89.00', **outros),
    vg('V-LOJA-B', '40000000013', '22023388', '220233880007778', '89.00', PDV='ICONHA'),
]
itens_de_la.return_value, notas_de_la.return_value = achados, notas
with mock.patch.object(mysql, 'ler_visao_geral', return_value=[dict(b) for b in de_la]), \
        mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[dict(i) for i in de_ca]):
    sincronizar()


def ficha(**f):
    return marcada(**f)[1].imei_errado or {}


f = ficha(num_fat_sap='NF-DO-UM')
t('serial de outra unidade: a venda do SAP vira IMEI errado', f.get('venda') == 'V-DE-OUTRO'
  and 'nota de outro cliente' in f.get('motivo', ''), f)
t('item que bateu com o próprio cliente não explica o segundo chip: continua não lançado',
  not marcada(num_fat_sap='NF-SEGUNDO-CHIP')[0])
f = ficha(id_venda='V-REPETIDA')
t('relançamento com dígito a menos: aparece a linha do Vivo GO, com a venda certa', f.get('nota') == 'NF-PELICULA'
  and 'já está na venda V-RELANCADA' in f.get('motivo', ''), f)
f = ficha(id_venda='V-DE-NOVO')
t('a venda do SAP já está na tela por outra venda: o item aparece, não some', f.get('nota') == 'NF-NA-TELA'
  and 'V-ERRADA' in f.get('motivo', ''), f)
t('e outra peça igual do mesmo cliente continua não lançada no SAP', not marcada(id_venda='V-OUTRA-PECA')[0])
f = ficha(num_fat_sap='NF-CARREGADOR')
t('SKU de outro cadastro: o produto casa pelo nome aprendido', 'mesmo produto (nome)' in f.get('motivo', ''), f)
a_, l = marcada(num_fat_sap='NF-CAPA')
t('mesmo cliente e valor com outro produto: não casa, fica para conferir', not a_ and 'o produto é outro' in l.conferir_imei)
pares = [marcada(num_fat_sap=n) for n in ('NF-EMPATE-A', 'NF-EMPATE-B')]
casou = [l for a, l in pares if a]
sobrou = [l for a, l in pares if not a]
t('empate: uma só casa, dizendo que pode ser a outra', len(casou) == 1 and len(sobrou) == 1
  and sobrou[0].num_fat_sap in casou[0].imei_errado['duvida'], [(a, l.imei_errado) for a, l in pares])
t('e a outra continua na lista, avisada', casou and sobrou and casou[0].num_fat_sap in sobrou[0].conferir_imei)
t('mesmo produto e valor com dois candidatos: ninguém casa às cegas',
  not any(marcada(num_fat_sap=n)[0] for n in ('NF-FILME-1', 'NF-FILME-2')) and not marcada(id_venda='V-FILME')[0]
  and all(marcada(num_fat_sap=n)[1].conferir_imei for n in ('NF-FILME-1', 'NF-FILME-2')))
t('com um candidato só, casa', 'único candidato' in ficha(num_fat_sap='NF-UNICA').get('motivo', ''), ficha(num_fat_sap='NF-UNICA'))
t('lojas diferentes: as duas linhas aparecem, uma em cada loja', ficha(num_fat_sap='NF-LOJA-A').get('venda') == 'V-LOJA-B'
  and ficha(id_venda='V-LOJA-B').get('nota') == 'NF-LOJA-A')
r, serial = na_aba('serial')
r, vivogo = na_aba('vivogo')
r, nao_sap = na_aba('nao_sap')
t('nenhum item do Vivo GO some: sem linha própria, só o que está na do par',
  {i['ID_VENDA'] for i in de_ca} - serial - nao_sap <= {l.imei_errado['venda'] for l in LinhaAuditoria.objects.filter(ativa=True)
                                                        if l.imei_errado})
t('nenhuma venda some: cada uma está em IMEI errado ou na lista dela',
  {b['NUM_FAT_SAP'] for b in de_la} <= serial | vivogo and not serial & (vivogo - {''}), (serial, vivogo))
t('a tela mostra "Conferir" e a dúvida', 'Confira qual é' in cliente.get('/sap/?grupo=serial&mes=todos').content.decode())

# As vendas completas não vieram: o par que dependia delas fica como estava; com elas de novo, refaz.
itens_de_la.side_effect = mysql.SapIndisponivel('fora do ar')
with mock.patch.object(mysql, 'ler_visao_geral', return_value=[dict(b) for b in de_la]), \
        mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[dict(i) for i in de_ca]):
    sincronizar()
t('sem as vendas completas, o par de antes não pisca na tela', ficha(num_fat_sap='NF-DO-UM').get('venda') == 'V-DE-OUTRO')
itens_de_la.side_effect = None
itens_de_la.return_value = achados[1:]
with mock.patch.object(mysql, 'ler_visao_geral', return_value=[dict(b) for b in de_la]), \
        mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[dict(i) for i in de_ca]):
    sincronizar()
t('corrigido o item no Vivo GO, o par se desfaz', not marcada(num_fat_sap='NF-DO-UM')[0])

from auditoria_sap.imei_errado import distancia_ate, serial_limpo
t('distância: trocado, faltando, sobrando e invertido contam um', [distancia_ate('123456', b, 2) for b in
  ('123956', '12356', '1234556', '124356', '999999')] == [1, 1, 1, 1, 3])
t('o "S" do código de barras da Apple não é diferença', serial_limpo('SC4H619717TKQ8') == serial_limpo('C4H619717TKQ8'))

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
