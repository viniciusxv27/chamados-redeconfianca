"""/sap/ (22/12/2026): venda "lançada no Vivo GO e não no SAP" que o SAP faturou em outro período sai da verificação.

Pedido, na aba "Lançadas no Vivo GO e não no SAP": "Essa venda foi encontrada em outro período, se isso
acontecer, tirar ela da verificação de erros em qualquer data." Exemplo real: serial 22025558295326,
vendido no Vivo GO em 06/11 e faturado no SAP em 17/12 — a linha de 06/11 seguia em "saíram" do mês.
O espelho procura o serial na ZS103 em qualquer data (mysql.ler_seriais_faturados) e marca a linha
(MARCA_OUTRO_PERIODO); a tela a tira de todas as abas, contagens e meses, e os chips da Rotina ADM também.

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

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-sap-outro-periodo-'))
(PASTA / 'zz_sap_outro_periodo_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sapop'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sapop-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_sap_outro_periodo_settings'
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


from datetime import date
from auditoria_sap.models import MARCA_OUTRO_PERIODO, q_achada_em_outro_periodo
from auditoria_sap.views import filtrar

FATURAS = {}
LIDOS = []


def faturados(seriais):
    seriais = set(seriais)
    LIDOS.append(seriais)
    return {s: f for s, f in FATURAS.items() if s in seriais}


faturas_de_la = mock.patch.object(mysql, 'ler_seriais_faturados', side_effect=faturados).start()


def ler(itens, auditoria=()):
    with mock.patch.object(mysql, 'ler_visao_geral', return_value=[dict(b) for b in auditoria]), \
            mock.patch.object(mysql, 'ler_vendas_sem_sap', return_value=[dict(i) for i in itens]):
        return sincronizar()


def na_aba(grupo, extra=''):
    r = cliente.get(f'/sap/?grupo={grupo}&mes=todos&situacao=todas&presenca=todas{extra}')
    return {l.id_venda for l in r.context['pagina'].paginator.object_list}


def linha(venda):
    return LinhaAuditoria.objects.get(id_venda=venda, tipo_erro=TIPO_NAO_LANCADA_NO_SAP)


ANTES = DIA - timedelta(days=40)
achada = item_vivogo(ID_VENDA='V-ACHADA', DATA_VENDA=ANTES, IMEI_ORIGINAL='22025558295326', IMEI_CONSULTA='22025558295326')
sumida = item_vivogo(ID_VENDA='V-SUMIDA', IMEI_ORIGINAL='35000000000999', IMEI_CONSULTA='35000000000999')
apple = item_vivogo(ID_VENDA='V-APPLE', IMEI_ORIGINAL='SC4H619717TKQ8', IMEI_CONSULTA='SC4H619717TKQ8')
FATURAS['22025558295326'] = (DIA, '9117095429')
FATURAS['C4H619717TKQ8'] = (DIA, 'NF-APPLE')        # a ZS103 guarda o serial da Apple sem o "S"

print('== FATURADA EM OUTRO PERÍODO SAI DA VERIFICAÇÃO ==')
ler([achada, sumida, apple])
t('a venda faturada em outra data leva a marca com a fatura', linha('V-ACHADA').dados.get(MARCA_OUTRO_PERIODO)
  == f"{DIA.strftime('%d/%m/%Y')} · NF 9117095429", linha('V-ACHADA').dados.get(MARCA_OUTRO_PERIODO))
t('o serial da Apple com o "S" do código de barras também é achado', MARCA_OUTRO_PERIODO in linha('V-APPLE').dados)
t('a que o SAP não tem em data nenhuma fica sem marca', MARCA_OUTRO_PERIODO not in linha('V-SUMIDA').dados)
aba = na_aba('nao_sap')
t('a aba "Lançadas no Vivo GO e não no SAP" não mostra a achada', 'V-ACHADA' not in aba and 'V-APPLE' not in aba, aba)
t('e continua mostrando a que não foi achada', 'V-SUMIDA' in aba, aba)
t('nem em "todas as abas"', 'V-ACHADA' not in na_aba('todos'))
mes = ANTES.strftime('%Y-%m')
r = cliente.get(f'/sap/?grupo=nao_sap&mes={mes}&situacao=todas&presenca=todas')
t('nem no mês da venda', 'V-ACHADA' not in {l.id_venda for l in r.context['pagina'].paginator.object_list})
base = {'grupo': 'nao_sap', 'tipo': '', 'loja': '', 'de': None, 'ate': None, 'mes': 'todos', 'situacao': 'todas',
        'presenca': 'todas', 'comparacao': '', 'q': '', 'ordem': 'recente'}
t('a contagem da aba não conta a achada', set(filtrar(base).values_list('id_venda', flat=True)) == {'V-SUMIDA'},
  list(filtrar(base).values_list('id_venda', flat=True)))
t('a linha continua no espelho (nada é apagado)', LinhaAuditoria.objects.filter(id_venda='V-ACHADA').exists())

print('== A LINHA QUE JÁ SAIU DA AUDITORIA (o caso de 06/11 → 17/12) ==')
antiga = LinhaAuditoria.objects.create(chave='zz-antiga', tipo_erro=TIPO_NAO_LANCADA_NO_SAP, data_venda=ANTES,
                                       pdv='ICONHA', id_venda='V-ANTIGA', serial_vivogo='35000000000777',
                                       ativa=False, sumiu_em=timezone.now(), dados={'ID_VENDA': 'V-ANTIGA'})
t('antes: aparece em "saíram"', 'V-ANTIGA' in na_aba('nao_sap', '&presenca=sairam'))
FATURAS['35000000000777'] = (DIA, 'NF-ANTIGA')
ler([achada, sumida, apple])
antiga.refresh_from_db()
t('a que já saiu também é marcada', MARCA_OUTRO_PERIODO in antiga.dados, antiga.dados)
t('e some de "saíram"', 'V-ANTIGA' not in na_aba('nao_sap', '&presenca=sairam'))
t('continua fora da auditoria (não volta a ativa)', not antiga.ativa)

print('== ZS103 FORA DO AR E SERIAL QUE SAI DA ZS103 ==')
faturas_de_la.side_effect = mysql.SapIndisponivel('fora do ar')
ler([achada, sumida, apple])
t('sem a ZS103, a marca de antes fica', MARCA_OUTRO_PERIODO in linha('V-ACHADA').dados)
t('e a achada não volta à aba', 'V-ACHADA' not in na_aba('nao_sap'))
faturas_de_la.side_effect = faturados
del FATURAS['22025558295326']
ler([achada, sumida, apple])
t('se o SAP deixar de ter a fatura, a marca sai', MARCA_OUTRO_PERIODO not in linha('V-ACHADA').dados)
t('e a venda volta à aba', 'V-ACHADA' in na_aba('nao_sap'))
FATURAS['22025558295326'] = (DIA, '9117095429')
ler([achada, sumida, apple])
t('a busca vai em lote, uma leitura por sincronização', len(LIDOS[-1]) >= 3, LIDOS[-1])

print('== CHIPS DA ROTINA ADM ==')
from rotina_adm import chips
achou = chips._espelho_por_chave({chips.chave_de('22025558295326'), chips.chave_de('35000000000999')}, None)
t('a conferência de chips não acusa a achada', chips.chave_de('22025558295326') not in achou, list(achou))
t('e acusa a que não foi achada', chips.chave_de('35000000000999') in achou, list(achou))

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
