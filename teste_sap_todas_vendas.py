"""/sap/vendas/ (17/12/2026): aba "Todas as vendas" da Visão SAP, com o mini dash por tipo de ordem.

Pedido: "Precisa de uma nova aba 'Todas as vendas', e deve poder filtrar por ordem 'zs103', um campo de filtro pra
buscar por cpf, por Imei, por data e etc… para superadmin aparece todas as vendas e pro gerente e consultor, só
aparece o da própria loja, indicar também a venda sem NF ali. Zvnb = renova, Zlvc = manual, Zlvv = projeto varejo
(deixar bem claro, cor diferente), todas as outras, venda normal" + "mini dash no topo".

Cobre:
- a aba aparece no menu da Visão SAP para todo mundo (inclusive quem só tem o Estoque);
- o SUPERADMIN vê todas as lojas e filtra por loja; o gerente e o consultor só a loja do setor principal (nem
  pedindo outra pela URL); setor que não é loja não vê venda nenhuma;
- o dash conta vendas (ordens distintas), itens e valor de normal, manual (ZLVC), Renova (ZVNB), Projeto Varejo
  (ZLVV) e as sem NF, sem o filtro de tipo;
- filtro por tipo de venda, por código da ordem, por NF, por pagamento, por período (o padrão é o mês);
- busca por CPF com ou sem pontuação, por IMEI, por ordem e por texto (cliente/produto);
- Projeto Varejo destacado na linha, Sem NF marcada; paginação de 50;
- SAP fora do ar mostra o aviso em vez de quebrar;
- Projeto Varejo: o que o mesmo CPF levou no mesmo dia (produtos da ZS103, serviços do Vivo GO com o número da
  venda), destaque de quem não levou nada, recorte da loja.

O MySQL do SAP vira um sqlite em memória com a mesma tabela (o SQL da tela roda nele). Nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: a tabela das entregas e a coluna
# `exige_entrega` só existem no Postgres compartilhado depois do migrate, e o
# migrate é dele. O schema aqui sai direto dos models (`--run-syncdb`), como em
# qualquer outra sessão — nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-sap-vendas-'))
(PASTA / 'zz_sap_vendas_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-svd'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-svd-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_sap_vendas_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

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


import re
import sqlite3
from datetime import date, timedelta
from decimal import Decimal

import requests
from unittest import mock as _mock
from django.utils import timezone

from auditoria_sap import mysql
from auditoria_sap.mysql import SapIndisponivel
from users.models import UserModuleAccess


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


_mock.patch.object(requests, 'post', sem_rede).start()
_mock.patch.object(requests, 'get', sem_rede).start()

# --- a ZS103 de mentira -------------------------------------------------------
BANCO = sqlite3.connect(':memory:', check_same_thread=False)
BANCO.row_factory = sqlite3.Row
BANCO.execute("""CREATE TABLE zs103_final (id INTEGER PRIMARY KEY, data_carga TEXT, cliente TEXT, cnpj_cpf TEXT,
    doc_vendas TEXT, forma_pagamento TEXT, tp_fat TEXT, num_fat TEXT, dt_fatura TEXT, cod_mat TEXT,
    desc_material TEXT, hexadecimal TEXT, valor_bruto REAL, desconto REAL, vl_faturado REAL, escr_vend TEXT,
    status_nf TEXT, vendedor TEXT)""")
hoje = timezone.localdate()
mes = hoje.replace(day=1)
antes = mes - timedelta(days=5)
LINHAS = [
    # ordem, tp_fat, loja, data, cpf, imei, material, valor, status_nf, pagamento, cliente
    ('2000000001', 'ZFAN', 'E047', mes, '104.495.997-52', '356789012345671', 'IPHONE 16 128GB PRETO', 5000, 'COM NF', 'PIX', 'MARIA SILVA'),
    ('2000000001', 'ZFAN', 'E047', mes, '104.495.997-52', '8955000000000000001', 'CHIP VIVO 5G', 10, 'COM NF', 'PIX', 'MARIA SILVA'),
    ('2000000002', 'ZLVC', 'E047', mes, '222.333.444-55', '', 'CAPA IPHONE 16', 94, 'COM NF', 'DINHEIRO', 'JOAO SOUZA'),
    ('2000000003', 'ZVNB', 'E047', mes, '333.444.555-66', '351111111111111', 'GALAXY S25 RENOVA', 3000, 'COM NF', 'CARTÃO DE CRÉDITO', 'ANA LIMA'),
    ('2000000004', 'ZLVV', 'E047', mes, '444.555.666-77', '352222222222222', 'IPHONE 15 VAREJO', 4000, 'SEM NF', 'PIX', 'PEDRO REIS'),
    ('2000000005', None, 'E047', mes, '555.666.777-88', '353333333333333', 'APPLE WATCH SE', 1999, 'SEM NF', 'PIX', None),
    ('2000000006', 'ZFAN', 'E065', mes, '666.777.888-99', '354444444444444', 'MOTO G85', 1500, 'COM NF', 'PIX', 'CARLA GLORIA'),
    ('2000000007', 'ZLVV', 'E065', mes, '777.888.999-00', '355555555555555', 'GALAXY A56 VAREJO', 2000, 'COM NF', 'PIX', 'LUIZ GLORIA'),
    ('1999999999', 'ZFAN', 'E047', antes, '104.495.997-52', '359999999999999', 'IPHONE 14 ANTIGO', 3500, 'COM NF', 'PIX', 'MARIA SILVA'),
]
for n, (ordem, tp, loja, dia, cpf, imei, mat, valor, nf, pg, cli) in enumerate(LINHAS, 1):
    BANCO.execute('INSERT INTO zs103_final VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (n, '2026-12-17 01:37:00', cli, cpf, ordem, pg, tp, f'91{n:08d}', dia.isoformat(), f'2202{n:04d}',
                   mat, imei, valor, -1 if n == 1 else 0, valor, loja, nf, 'VENDEDOR TESTE'))
# Uma página cheia de normais numa terceira loja, para a paginação.
for n in range(100, 160):
    BANCO.execute('INSERT INTO zs103_final VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (n, '2026-12-17 01:37:00', 'CLIENTE SERRA', '111.111.111-11', f'30000{n:05d}', 'PIX', 'ZFAN',
                   f'93{n:08d}', mes.isoformat(), '22000001', 'ACESSORIO', '', 10, 0, 10, 'E038', 'COM NF', ''))
SAP_FORA = {'v': False}
CONSULTAS = []


def consultar_falso(sql, parametros=()):
    if SAP_FORA['v']:
        raise SapIndisponivel('Não deu para conectar no MySQL do SAP: teste')
    CONSULTAS.append(sql)
    sql = sql.replace('%s', '?')
    par = [p.isoformat() if hasattr(p, 'isoformat') else p for p in parametros]
    return [dict(r) for r in BANCO.execute(sql, par).fetchall()]


_mock.patch.object(mysql, '_consultar', consultar_falso).start()

# --- pessoas -------------------------------------------------------------------
loja = Sector.objects.create(name='Loja Montserrat')
gloria = Sector.objects.create(name='Loja Glória')
sede = Sector.objects.create(name='TI - SEDE')
chefe = User.objects.create_user(username='zzs.super', email='zzs.super@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Ana', last_name='Chefe', sector=sede, hierarchy='SUPERADMIN')
gerente = User.objects.create_user(username='zzs.ger', email='zzs.ger@exemplo-teste.local', password='S3nha!teste',
                                   first_name='Gil', last_name='Gerente', sector=loja, hierarchy='PADRAO')
cn = User.objects.create_user(username='zzs.cn', email='zzs.cn@exemplo-teste.local', password='S3nha!teste',
                              first_name='Cris', last_name='Consultora', sector=gloria, hierarchy='PADRAO')
escritorio = User.objects.create_user(username='zzs.esc', email='zzs.esc@exemplo-teste.local', password='S3nha!teste',
                                      first_name='Edu', last_name='Escritorio', sector=sede, hierarchy='PADRAO')
liberado = User.objects.create_user(username='zzs.lib', email='zzs.lib@exemplo-teste.local', password='S3nha!teste',
                                    first_name='Lia', last_name='Liberada', sector=sede, hierarchy='PADRAO')
UserModuleAccess.objects.create(user=liberado, module_key='sap')

cs, cg, cc, ce, cl = Client(), Client(), Client(), Client(), Client()
for c, u in ((cs, chefe), (cg, gerente), (cc, cn), (ce, escritorio), (cl, liberado)):
    c.force_login(u)
URL = '/sap/vendas/'


def ordens(h):
    return set(re.findall(r'data-ordem="(\d+)"', h))


def cartao(h, chave):
    m = re.search(r'data-categoria="' + chave + r'">.*?<p class="sv-num">(\d+)</p>', h, re.S)
    return int(m.group(1)) if m else None


print('Menu e acesso')
r = Client().get(URL)
t('anônimo vai para o login', r.status_code == 302 and 'login' in r['Location'], r.get('Location'))
h = cc.get(URL).content.decode()
t('quem só tem o Estoque vê a aba no menu (e não a auditoria)', 'href="/sap/vendas/"' in h
  and 'href="/sap/estoque/"' in h and 'href="/sap/painel/' not in h)
h = cs.get(URL).content.decode()
t('o SUPERADMIN vê a aba junto da auditoria', 'href="/sap/vendas/"' in h and 'href="/sap/painel/' in h)

print('SUPERADMIN: a rede')
r = cs.get(URL)
h = r.content.decode()
t('abre', r.status_code == 200, r.status_code)
todas = ordens(h) | ordens(cs.get(URL + '?pagina=2').content.decode())
t('vê as três lojas do mês (o padrão é o mês)', {'2000000001', '2000000006', '2000000007', '3000000100'} <= todas
  and '1999999999' not in todas, len(todas))
t('dash: venda normal conta ordens distintas (2 itens da mesma ordem = 1)', cartao(h, 'normal') == 3 + 60,
  cartao(h, 'normal'))
t('dash: manual (ZLVC)', cartao(h, 'manual') == 1, cartao(h, 'manual'))
t('dash: Renova (ZVNB)', cartao(h, 'renova') == 1, cartao(h, 'renova'))
t('dash: Projeto Varejo (ZLVV)', cartao(h, 'varejo') == 2, cartao(h, 'varejo'))
t('dash: sem NF', cartao(h, 'sem_nf') == 2, cartao(h, 'sem_nf'))
t('paginação de 50', h.count('data-ordem=') == 50 and 'Página 1 de 2' in h, h.count('data-ordem='))
h2 = cs.get(URL + '?pagina=2').content.decode()
t('segunda página com o resto', h2.count('data-ordem=') == 9 + 60 - 1 - 50, h2.count('data-ordem='))
h = cs.get(URL + '?loja=E065').content.decode()
t('filtro por loja', ordens(h) == {'2000000006', '2000000007'}, ordens(h))
t('loja no seletor', '<option value="E065" selected>Glória</option>' in h)
h = cs.get(URL + '?tipo=varejo').content.decode()
t('filtro Projeto Varejo', ordens(h) == {'2000000004', '2000000007'}, ordens(h))
t('Projeto Varejo destacado na linha', h.count('class="sv-linha-varejo') == 2 and 'PROJETO VAREJO' in h)
t('dash não muda com o filtro de tipo', cartao(h, 'renova') == 1 and cartao(h, 'varejo') == 2)
t('cartão escolhido fica marcado', 'sv-cartao sv-varejo on' in h)
h = cs.get(URL + '?tipo=normal&loja=E047').content.decode()
t('venda normal inclui ordem sem código', ordens(h) == {'2000000001', '2000000005'}, ordens(h))
h = cs.get(URL + '?tipo=ZVNB').content.decode()
t('filtro pelo código da ordem', ordens(h) == {'2000000003'}, ordens(h))
h = cs.get(URL + '?tipo=SEM').content.decode()
t('filtro sem código', ordens(h) == {'2000000005'}, ordens(h))
h = cs.get(URL + '?nf=sem').content.decode()
t('filtro sem NF e marca na linha', ordens(h) == {'2000000004', '2000000005'} and h.count('sv-linha-semnf"') == 2, ordens(h))
h = cs.get(URL + '?pagamento=DINHEIRO').content.decode()
t('filtro por pagamento', ordens(h) == {'2000000002'}, ordens(h))

print('Busca')
h = cs.get(URL + '?q=10449599752').content.decode()
t('CPF sem pontuação', ordens(h) == {'2000000001'}, ordens(h))
h = cs.get(URL + '?q=104.495.997-52&de=&ate=').content.decode()
t('CPF com pontuação, sem período = tudo', ordens(h) == {'2000000001', '1999999999'}, ordens(h))
h = cs.get(URL + '?q=352222222222222').content.decode()
t('IMEI', ordens(h) == {'2000000004'}, ordens(h))
h = cs.get(URL + '?q=2000000003').content.decode()
t('ordem', ordens(h) == {'2000000003'}, ordens(h))
h = cs.get(URL + '?q=watch').content.decode()
t('texto (produto), sem caixa', ordens(h) == {'2000000005'}, ordens(h))
h = cs.get(URL + f'?de={antes.isoformat()}&ate={antes.isoformat()}').content.decode()
t('por data', ordens(h) == {'1999999999'}, ordens(h))

print('Gerente e consultor: só a loja')
h = cg.get(URL).content.decode()
t('gerente vê só a Montserrat', ordens(h) == {'2000000001', '2000000002', '2000000003', '2000000004', '2000000005'},
  ordens(h))
t('data da venda na linha', f'>{mes:%d/%m/%Y}</td>' in h)
t('aviso da loja e sem seletor de loja', 'Só a sua loja: Shopping Montserrat' in h and 'name="loja"' not in h)
t('dash da loja', cartao(h, 'normal') == 2 and cartao(h, 'varejo') == 1 and cartao(h, 'sem_nf') == 2,
  (cartao(h, 'normal'), cartao(h, 'varejo')))
h = cg.get(URL + '?loja=E065').content.decode()
t('pedir outra loja pela URL não abre', ordens(h) == {'2000000001', '2000000002', '2000000003', '2000000004',
                                                       '2000000005'}, ordens(h))
h = cg.get(URL + '?q=666.777.888-99').content.decode()
t('busca não acha venda de outra loja', not ordens(h), ordens(h))
h = cc.get(URL).content.decode()
t('consultor da Glória vê só a Glória', ordens(h) == {'2000000006', '2000000007'}, ordens(h))
h = ce.get(URL).content.decode()
t('setor que não é loja não vê venda', not ordens(h) and 'Seu cadastro não tem uma loja' in h)
h = cl.get(URL + '?q=MARIA').content.decode()
h2 = cl.get(URL + '?loja=E065').content.decode()
t('liberado na Visão SAP vê a rede', ordens(h) == {'2000000001'} and ordens(h2) == {'2000000006', '2000000007'}
  and 'name="loja"' in h, (ordens(h), ordens(h2)))

print('SAP fora do ar')
from django.core.cache import cache
cache.clear()
SAP_FORA['v'] = True
r = cs.get(URL)
t('mostra o aviso', r.status_code == 200 and 'Não deu para ler o SAP agora' in r.content.decode())
SAP_FORA['v'] = False

print('Cache')
cache.clear()
cs.get(URL + '?q=x1')
antes_n = len(CONSULTAS)
cs.get(URL + '?q=x1')
t('a mesma tela de novo não volta ao SAP', len(CONSULTAS) == antes_n, (antes_n, len(CONSULTAS)))

print('Projeto Varejo: o que o cliente levou junto no mesmo dia')
from vendas.models import CompraVivoGo
cache.clear()
EXTRA = [
    # mesmo CPF do ZLVV 2000000004 (Montserrat), mesmo dia: capa na Montserrat e chip na Glória; outro dia: fone
    (200, '2000000040', 'ZFAN', 'E047', mes, '444.555.666-77', '', 'CAPA IPHONE 15', 120, 'COM NF'),
    (201, '2000000041', 'ZLVC', 'E065', mes, '44455566677', '8955000000000000009', 'CHIP VIVO GLORIA', 10, 'COM NF'),
    (202, '2000000042', 'ZFAN', 'E047', antes, '444.555.666-77', '', 'FONE OUTRO DIA', 300, 'COM NF'),
]
for n, ordem, tp, lj, dia, cpf, imei, mat, valor, nf in EXTRA:
    BANCO.execute('INSERT INTO zs103_final VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (n, '2026-12-17 01:37:00', 'PEDRO REIS', cpf, ordem, 'PIX', tp, f'94{n:08d}', dia.isoformat(),
                   '22000099', mat, imei, valor, 0, valor, lj, nf, 'VENDEDOR TESTE'))
for chave, cpf, dia, item, venda, canc in (
        ('s1', '44455566677', mes, 'VIVO CONTROLE 25GB', 'VG-9001', None),
        ('s2', '44455566677', mes, 'SEGURO CELULAR', 'VG-9002', mes),
        ('s3', '44455566677', antes, 'FIBRA 500MB', 'VG-9003', None),
        ('s4', '77788899900', antes, 'VIVO PÓS 50GB', 'VG-9004', None),
        ('s5', '44455566677', mes, '', 'VG-9005', None)):
    CompraVivoGo.objects.create(chave=chave, tipo='S', cpf=cpf, data_venda=dia, item=item, id_venda=venda,
                                data_cancelamento=canc, plano='PRE PAGO' if not item else '')
CompraVivoGo.objects.create(chave='p1', tipo='P', cpf='44455566677', data_venda=mes, item='PRODUTO DO VIVO GO',
                            id_venda='VG-8000')


def detalhe(h, ordem):
    m = re.search(r'<tr class="sv-junto[^"]*" data-junto-de="' + ordem + r'"[^>]*>(.*?)</tr>', h, re.S)
    return m.group(0) if m else ''


h = cs.get(URL + '?tipo=varejo').content.decode()
d4, d7 = detalhe(h, '2000000004'), detalhe(h, '2000000007')
t('linha do Projeto Varejo é clicável', len(re.findall(r'data-junto="\d', h)) == 2 and 'ver o dia do cliente' in h,
  len(re.findall(r'data-junto="\d', h)))
t('produtos do mesmo CPF no mesmo dia (de outras ordens e lojas)', 'CAPA IPHONE 15' in d4 and 'CHIP VIVO GLORIA' in d4
  and 'FONE OUTRO DIA' not in d4 and 'IPHONE 15 VAREJO' not in d4, d4[:300])
t('selo com o que levou', 'Levou junto: 2 produtos · 2 serviços' in h)
t('serviço convertido do Vivo GO: nome e número da venda', 'VIVO CONTROLE 25GB' in d4 and 'venda nº VG-9001' in d4, re.sub(r'\s+', ' ', d4)[-900:])
t('serviço sem nome (pré-pago) mostra o plano', 'PRE PAGO' in d4 and 'venda nº VG-9005' in d4 and '(sem nome)' not in d4)
t('serviço cancelado aparece marcado e não conta', 'SEGURO CELULAR' in d4 and 'cancelado' in d4)
t('serviço de outro dia e produto do Vivo GO ficam fora', 'FIBRA 500MB' not in d4 and 'PRODUTO DO VIVO GO' not in d4)
t('cliente que não levou nada fica destacado', 'Não levou nada junto' in h and 'Não comprou nada junto.' in d7
  and 'sv-junto nada' in h and 'VIVO PÓS 50GB' not in d7)
t('com o filtro Projeto Varejo o detalhe já vem aberto', ' hidden' not in d4.split('>')[0])
h = cs.get(URL + '?loja=E047').content.decode()
t('na lista geral o detalhe vem fechado', ' hidden' in detalhe(h, '2000000004').split('>')[0])
h = cg.get(URL + '?tipo=varejo').content.decode()
d4 = detalhe(h, '2000000004')
t('gerente só vê o que saiu pelas lojas dele', 'CAPA IPHONE 15' in d4 and 'CHIP VIVO GLORIA' not in d4
  and 'Levou junto: 1 produto · 2 serviços' in h, d4[:300])
CompraVivoGo.objects.all().delete()
cache.clear()
with _mock.patch.object(CompraVivoGo.objects, 'filter', side_effect=RuntimeError('sem espelho')):
    h = cs.get(URL + '?tipo=varejo').content.decode()
t('sem o espelho do Vivo GO os produtos continuam', 'CAPA IPHONE 15' in detalhe(h, '2000000004')
  and 'Vivo GO indisponível agora.' in h)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
