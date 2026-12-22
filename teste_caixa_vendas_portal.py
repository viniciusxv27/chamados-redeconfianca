"""/contagem-caixa/loja/<id>/ (22/12/2026): as colunas que vêm das vendas do portal, do /renova/ e das sangrias.

Pedido: "Vivo go EA" vira "Vendas Portal" (o Dinheiro das vendas de /vendas/nova/ da loja no dia, sem editar);
ALLIED, Agoracred e Renova viram a quantidade de Renova Alied, Agora Cred e Renova Vini, com o detalhe (número e
valor, link para a venda) ao passar o mouse, e o Renova cruzado com o /renova/; "Transferências" vira "Ajuste de
Caixa" e sai da divergência; o Depósito vem da categoria "Depósito" das sangrias e não entra em "sangrias".
Roda num sqlite descartável; nada sai daqui.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-caixa-portal-'))
(PASTA / 'zz_caixa_portal_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-frv'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-frv-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_caixa_portal_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import datetime as dt
import re
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.utils import timezone

from contagem_caixa import sangrias as svc_sangrias
from contagem_caixa import vendas_portal
from contagem_caixa.models import CategoriaSangria, ConfiguracaoContagem, ContagemCaixaDia, Sangria
from core.models import Notification
from renova import checklist
from renova.models import Renova
from users.models import Sector
from vendas.models import PagamentoVenda, Venda, VendaProduto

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


cfg = ConfiguracaoContagem.get()
cfg.notificar_gerente = True                 # ligado de propósito: a sincronização não pode avisar ninguém
cfg.save()
loja = Sector.objects.create(name='Loja ZZ Caixa Portal')
outra = Sector.objects.create(name='Loja ZZ Outra')
chefe = User.objects.create_user(username='zz.cx.chefe', email='zz.cx.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Zz', last_name='Chefe', sector=loja, hierarchy='SUPERADMIN',
                                 is_staff=True, is_superuser=True)
User.objects.create_user(username='zz.cx.ger', email='zz.cx.ger@exemplo-teste.local', password='S3nha!teste',
                         first_name='Zz', last_name='Gerente', sector=loja, job_title='GERENTE DE VENDAS')
c = Client()
c.force_login(chefe)

D1 = dt.date(2026, 12, 3)
D2 = D1 + dt.timedelta(days=1)
D3 = D1 + dt.timedelta(days=2)
D0 = dt.date(2026, 11, 20)                    # antes do portal: o valor digitado fica


def quando(dia, hora=10):
    return timezone.make_aware(dt.datetime.combine(dia, dt.time(hora, 0)))


def venda(dia, cliente, l=loja):
    return Venda.objects.create(cliente_nome=cliente, cliente_cpf='12345678909', loja=l, vendedor=chefe,
                                data_venda=quando(dia), forma_pagamento='MISTO')


def produto(v, **k):
    return VendaProduto.objects.create(venda=v, nome_produto='ZZ Galaxy', valor_venda=D('1000'), **k)


r_ok = Renova.objects.create(criado_por=chefe, marca='APPLE', modelo='iPhone 13', armazenamento='128GB',
                             imei1='356938035643839', loja=loja, parecer=checklist.APROVADO, vendedor_nome='ZZ',
                             data_avaliacao=D1)
r_solto = Renova.objects.create(criado_por=chefe, marca='APPLE', modelo='iPhone 12', armazenamento='64GB',
                                imei1='356938035643847', loja=loja, parecer=checklist.APROVADO, vendedor_nome='ZZ',
                                data_avaliacao=D1)
r_nao = Renova.objects.create(criado_por=chefe, marca='APPLE', modelo='iPhone 11', armazenamento='64GB',
                              imei1='356938035643854', loja=loja, parecer=checklist.NAO_APROVADO, vendedor_nome='ZZ',
                              data_avaliacao=D1)

ContagemCaixaDia.objects.create(loja=loja, data=D0, valor_sap=D('500'), valor_vivogo=D('123.45'), agoracred=D('10'))
ContagemCaixaDia.objects.create(loja=loja, data=D1, valor_sap=D('1900'), recarga=D('50'))
ContagemCaixaDia.objects.create(loja=loja, data=D2, valor_sap=D('1000'))

v1 = venda(D1, 'Ana Dinheiro')
PagamentoVenda.objects.create(venda=v1, ordem=1, forma='DINHEIRO', valor=D('300'))
PagamentoVenda.objects.create(venda=v1, ordem=2, forma='PIX', valor=D('200'))
v2 = venda(D1, 'Beto Dinheiro')
p2 = PagamentoVenda.objects.create(venda=v2, forma='DINHEIRO', valor=D('150'))
v3 = venda(D1, 'Caio Agora')
PagamentoVenda.objects.create(venda=v3, forma='AGORACRED', valor=D('800'), contrato='435971004')
v4 = venda(D1, 'Duda Alied')
produto(v4, renova_alied=True, renova_alied_valor=D('500'), renova_alied_pedido='TC887865')
produto(v4, renova_alied=True, renova_alied_valor=D('70'), renova_alied_pedido='TC000777', d1_excluido=True)
v5 = venda(D1, 'Eva Vini')
produto(v5, renova_vini=True, renova_vini_valor=D('300'), renova_codigo=r_ok.codigo)
v6 = venda(D1, 'Fabi Vini')
produto(v6, renova_vini=True, renova_vini_valor=D('100'), renova_codigo='RN-999999')
vb = venda(D1, 'Outra Loja', outra)
PagamentoVenda.objects.create(venda=vb, forma='DINHEIRO', valor=D('999'))

print('== A VENDA SALVA JÁ MUDA O DIA DO CAIXA ==')
dia = ContagemCaixaDia.objects.get(loja=loja, data=D1)
t('Vendas Portal = só o Dinheiro da loja no dia (300 + 150)', dia.valor_vivogo == D('450.00'), dia.valor_vivogo)
t('ALLIED = quantidade de Renova Alied (o excluído no D-1 não conta)', dia.allied_qtd == 1, dia.allied_qtd)
t('Agoracred guarda o valor em R$ para as contas', dia.agoracred == D('800.00'), dia.agoracred)
t('Renova guarda o valor dos Renova Vini', dia.renova == D('400.00'), dia.renova)
t('a outra loja tem o dia dela', ContagemCaixaDia.objects.get(loja=outra, data=D1).valor_vivogo == D('999.00'))
t('divergência = (SAP + recarga − Agoracred − Renova) − Vendas Portal', dia.divergencia == D('300.00'), dia.divergencia)

print('== A TELA ==')
antes_avisos = Notification.objects.count()
r = c.get(f'/contagem-caixa/loja/{loja.id}/', {'mes': 12, 'ano': 2026})
html = r.content.decode()
t('a tela abre', r.status_code == 200, r.status_code)
cabecalho = html.split('<thead', 1)[1].split('</thead>', 1)[0]
t('"Vivo go EA" virou "Vendas Portal"', 'Vendas Portal' in cabecalho and 'Vivo go' not in cabecalho)
t('"Transferências" virou "Ajuste de Caixa"', 'Ajuste de Caixa' in cabecalho and 'Transfer' not in cabecalho)
for campo in ('valor_vivogo', 'allied_qtd', 'agoracred', 'renova', 'deposito'):
    t(f'{campo} não se digita mais', f'data-campo="{campo}"' not in html)
for campo in ('recarga', 'transferencias', 'valor_real'):
    t(f'{campo} continua digitável', f'data-campo="{campo}"' in html)
t('Agoracred: o contrato e o valor no detalhe, com link para a venda',
  re.search(rf'href="/vendas/{v3.pk}/"[^>]*>Contrato 435971004</a><span class="cx-pop-valor">R\$ 800,00', html), '')
t('ALLIED: o pedido e o valor, com link para a venda',
  re.search(rf'href="/vendas/{v4.pk}/"[^>]*>Pedido TC887865</a><span class="cx-pop-valor">R\$ 500,00', html))
t('o Alied excluído no D-1 não aparece', 'TC000777' not in html)
t('Renova: o pedido, o valor e o link da venda', f'href="/vendas/{v5.pk}/"' in html and f'Pedido {r_ok.codigo}' in html)
t('Renova cruzado com o /renova/: o checklist achado com link', f'href="/renova/{r_ok.pk}/">{r_ok.codigo}</a> no /renova/' in html)
t('o código que não existe no /renova/ é marcado', 'código não achado no /renova/' in html)
t('o checklist aprovado do dia sem venda aparece no Renova', f'href="/renova/{r_solto.pk}/">{r_solto.codigo}</a>' in html)
t('o checklist não aprovado não aparece', r_nao.codigo not in html)
t('a quantidade aparece na célula', html.count('<span class="cx-det-n">') >= 3)
html_nov = c.get(f'/contagem-caixa/loja/{loja.id}/', {'mes': 11, 'ano': 2026}).content.decode()
d0 = ContagemCaixaDia.objects.get(loja=loja, data=D0)
t('o dia antes de 01/12 guarda o valor digitado, sem edição', 'R$ 123,45' in html_nov and d0.valor_vivogo == D('123.45')
  and d0.agoracred == D('10') and 'data-campo="valor_vivogo"' not in html_nov and 'Digitado à mão' in html_nov)
d2 = ContagemCaixaDia.objects.get(loja=loja, data=D2)
t('dia com SAP e nenhuma venda no portal fica "a contar" (sem Vendas Portal, sem Atenção)',
  d2.valor_vivogo is None and not d2.em_atencao, (d2.valor_vivogo, d2.status))
t('abrir a tela não avisa ninguém', Notification.objects.count() == antes_avisos, Notification.objects.count())
t('sem venda, sem SAP: o dia continua sem lançamento',
  not ContagemCaixaDia.objects.filter(loja=loja, data=dt.date(2026, 12, 10)).exists())

print('== O QUE SE DIGITA E O QUE NÃO ==')
dia.refresh_from_db()
diverg = dia.divergencia
r = c.post(f'/contagem-caixa/loja/{loja.id}/salvar/', {'data': D1.isoformat(), 'valor_vivogo': '999,00', 'allied_qtd': '9',
                                                        'agoracred': '1', 'renova': '1', 'deposito': '5,00',
                                                        'transferencias': '75,00'})
dia.refresh_from_db()
t('o salvar funciona', r.status_code == 200 and r.json().get('ok'), r.content[:200])
t('Vendas Portal, ALLIED, Agoracred, Renova e Depósito não mudam pelo salvar',
  (dia.valor_vivogo, dia.allied_qtd, dia.agoracred, dia.renova, dia.deposito) == (D('450'), 1, D('800'), D('400'), D('0')),
  (dia.valor_vivogo, dia.allied_qtd, dia.agoracred, dia.renova, dia.deposito))
t('o Ajuste de Caixa é gravado', dia.transferencias == D('75.00'))
t('e é ignorado na divergência', dia.divergencia == diverg, (diverg, dia.divergencia))
t('mas continua saindo da Entrada', dia.entrada == D('1900') - D('50') - D('800') - D('400') - D('75'), dia.entrada)

print('== VENDA QUE MUDA DE DIA, PAGAMENTO APAGADO ==')
v2.data_venda = quando(D3)
v2.save()
t('a venda que muda de dia sai do dia antigo', ContagemCaixaDia.objects.get(loja=loja, data=D1).valor_vivogo == D('300.00'))
t('e entra no dia novo', ContagemCaixaDia.objects.get(loja=loja, data=D3).valor_vivogo == D('150.00'))
p2.delete()
t('pagamento apagado sai da conta (a venda continua: R$ 0)', ContagemCaixaDia.objects.get(loja=loja, data=D3).valor_vivogo == D('0.00'))
v2.delete()
t('venda apagada: o dia volta a ficar sem Vendas Portal', ContagemCaixaDia.objects.get(loja=loja, data=D3).valor_vivogo is None)
ContagemCaixaDia.objects.filter(loja=loja, data=D1).update(valor_real=D('40'))
from contagem_caixa.servicos import recalcular_saldos
recalcular_saldos(loja.id)
s1 = ContagemCaixaDia.objects.get(loja=loja, data=D1).saldo
PagamentoVenda.objects.create(venda=v1, ordem=3, forma='AGORACRED', valor=D('25'), contrato='777')
d1 = ContagemCaixaDia.objects.get(loja=loja, data=D1)
t('Agoracred novo na venda: sai da Entrada e o saldo é refeito na hora', d1.agoracred == D('825.00')
  and d1.saldo == s1 - D('25'), (d1.agoracred, s1, d1.saldo))

print('== DEPÓSITO VEM DAS SANGRIAS ==')
dep = CategoriaSangria.objects.create(nome='Depósito', vai_para_deposito=True)
limpeza = CategoriaSangria.objects.create(nome='Limpeza')
Sangria.objects.create(loja=loja, data=D1, valor=D('200'), categoria=dep, descricao='Depósito do dia', registrada_por=chefe)
Sangria.objects.create(loja=loja, data=D1, valor=D('50'), categoria=limpeza, descricao='Detergente', registrada_por=chefe)
svc_sangrias.sincronizar_dia(loja.id, D1)
dia.refresh_from_db()
t('o Depósito do dia é o da categoria Depósito', dia.deposito == D('200.00'), dia.deposito)
t('e ele não entra em "sangrias"', dia.sangrias_total == D('50.00'), dia.sangrias_total)
html = c.get(f'/contagem-caixa/loja/{loja.id}/', {'mes': 12, 'ano': 2026}).content.decode()
t('a célula do Depósito leva às sangrias da categoria', f'&categoria={dep.pk}' in html and 'R$ 200,00' in html)

print('== VISÃO GERAL E AVISO ==')
r = c.get('/contagem-caixa/')
t('a visão geral abre e diz Vendas Portal', r.status_code == 200 and 'Vendas Portal' in r.content.decode())
dia.refresh_from_db()
from contagem_caixa.servicos import divergencias_para_avisar
from django.core.cache import caches
ger = User.objects.get(username='zz.cx.ger')
caches['local'].delete(f'caixa:divergencias:{ger.pk}')
with mock.patch('contagem_caixa.servicos.timezone.localdate', return_value=D2 + dt.timedelta(days=3)):
    avisos = divergencias_para_avisar(ger)
t('o aviso do gerente usa a conta nova (Ajuste de Caixa fora)', any(a['data'] == f'{D1:%d/%m/%Y}'
  and D(a['diferenca']) == dia.divergencia for a in avisos), avisos)
t('o aviso diz Vendas Portal', 'Vendas Portal' in open('templates/contagem_caixa/_popup_divergencia.html').read())

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
