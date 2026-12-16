"""/vendas/nova/ (15/12/2026): último endereço do cliente, Pix e Vivo Pay separados (16/12/2026) e bundles como ofertas.

- endereço: mora só no cadastro do cliente; a tela abre com o último, a venda com endereço novo atualiza o cadastro,
  e tela parada (ou campo em branco) não volta o endereço velho por cima do novo;
- pagamento: o novo grava PIX; a venda antiga em VIVO_PAY continua exibindo e editando como Vivo Pay;
- ofertas: o vendedor vê os bundles publicados e vigentes do aparelho, sem confundir 128 x 256 nem Pro x Pro Max.
Banco e arquivos descartáveis (sqlite + pasta temporária); nada sai para a rede.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vd-nova-'))
(PASTA / 'zz_vd_nova_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-nova'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-nova-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vd_nova_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json
import re
from datetime import timedelta
from decimal import Decimal as D

import requests
from django.contrib.auth import get_user_model
from django.utils import timezone

from users.models import Sector
from vendas.models import (AcessoVendas, BundleCampanha, Cliente, ItemPreco, PagamentoVenda, RegistroAlteracao, Venda)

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

HOJE = timezone.localdate()
loja = Sector.objects.create(name='Loja ZZ Nova')
chefe = User.objects.create_user(username='zzn.chefe', email='zzn.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Che', last_name='ZZ', hierarchy='SUPERADMIN', is_superuser=True, sector=loja)
cn = User.objects.create_user(username='zzn.cn', email='zzn.cn@exemplo-teste.local', password='S3nha!teste',
                              first_name='Cn', last_name='ZZ', hierarchy='PADRAO', sector=loja)
AcessoVendas.objects.create(user=cn, permissoes=['modulo.ver', 'vendas.lancar'])
cs = Client(); cs.force_login(chefe)
cv = Client(); cv.force_login(cn)
CPF = '52998224725'
capa = ItemPreco.objects.create(categoria='PRODUTOS', nome='ZZ Capa', valor=D('50.00'), cod_sap='ZZCAPA')
seq = [0]


def imei():
    seq[0] += 1
    base = f'3599{seq[0]:010d}'
    soma = sum((int(x) * 2 - 9 if int(x) * 2 > 9 else int(x) * 2) if n % 2 else int(x) for n, x in enumerate(base))
    return base + str((10 - soma % 10) % 10)


def vender(cliente, produtos=None, pagamentos=None, quem=None, **extra):
    dados = {'cliente': cliente, 'produtos': produtos or [{'preco_id': capa.id}],
             'pagamentos': pagamentos or [{'forma': 'DINHEIRO', 'valor': '50'}], **extra}
    return (quem or cv).post('/vendas/nova/', json.dumps(dados), content_type='application/json').json()


def na_tela(quem=None):
    """O que a tela recebe ao digitar o CPF."""
    return (quem or cv).get(f'/vendas/api/cliente/?cpf={CPF}')


ENDERECO = ('cep', 'logradouro', 'numero', 'complemento', 'bairro', 'cidade', 'uf')
VELHO = dict(zip(ENDERECO, ('29100000', 'Rua Velha', '10', 'Apto 1', 'Centro', 'Vila Velha', 'ES')))
NOVO = dict(zip(ENDERECO, ('29050000', 'Avenida Nova', '200', '', 'Praia', 'Vitória', 'ES')))
OUTRO = dict(zip(ENDERECO, ('29160000', 'Rua Terceira', '3', 'Casa', 'Serra Sede', 'Serra', 'ES')))


def do_cadastro():
    c = Cliente.objects.get(cpf=CPF)
    return {k: getattr(c, k) for k in ENDERECO}


print('endereço: vale o último cadastrado')
j = vender({'cpf': CPF, 'nome': 'Zz Cliente', **VELHO, 'endereco_base': {}})
primeira = Venda.objects.get(pk=j['id'])
t('cliente novo entra com o endereço da venda', do_cadastro() == VELHO, do_cadastro())
r = na_tela()
c = r.json()['cliente']
t('a tela abre com o último endereço', {k: c[k] for k in ENDERECO} == VELHO, c)
t('a consulta não fica em cache', 'no-store' in r.get('Cache-Control', ''), r.get('Cache-Control'))
j = vender({'cpf': CPF, 'nome': 'Zz Cliente', **NOVO, 'endereco_base': VELHO})
t('venda com endereço novo atualiza o cadastro (complemento antigo sai junto)', j.get('ok') and do_cadastro() == NOVO, do_cadastro())
t('a próxima venda já abre com o novo', na_tela().json()['cliente']['logradouro'] == 'Avenida Nova')
t('o anterior fica no histórico', RegistroAlteracao.objects.filter(tipo='CLIENTE', campo='logradouro', antes='Rua Velha',
                                                                  depois='Avenida Nova').exists())
primeira.refresh_from_db()
t('a venda antiga segue igual (cliente, total e itens)', primeira.cliente_nome == 'Zz Cliente' and primeira.total == D('50.00')
  and primeira.produtos.count() == 1)
j = vender({'cpf': CPF, 'nome': 'Zz Cliente', **VELHO, 'endereco_base': VELHO})
t('tela aberta antes da troca não volta o endereço velho', j.get('ok') and do_cadastro() == NOVO, do_cadastro())
j = vender({'cpf': CPF, 'nome': 'Zz Cliente', **{k: '' for k in ENDERECO}})
t('endereço em branco não apaga o cadastrado', j.get('ok') and do_cadastro() == NOVO, do_cadastro())
j = vender({'cpf': CPF, 'nome': 'Zz Cliente'})
t('envio sem endereço não mexe no cadastro', j.get('ok') and do_cadastro() == NOVO)
j = vender({'cpf': CPF, 'nome': 'Zz Cliente', 'telefone': '27999990000', **VELHO, 'endereco_base': VELHO})
t('telefone novo entra mesmo com o endereço parado', Cliente.objects.get(cpf=CPF).telefone == '27999990000' and do_cadastro() == NOVO)
j = vender({'cpf': CPF, 'nome': 'Zz Cliente', **{**NOVO, 'cep': '29050-000'}, 'endereco_base': NOVO})
t('CEP com máscara não conta como mudança', j.get('ok') and not RegistroAlteracao.objects.filter(
    tipo='CLIENTE', campo='cep', antes='29050000').exists())
j = vender({'cpf': CPF, 'nome': 'Zz Cliente', **OUTRO})
t('app (que não manda a base) continua atualizando o endereço', j.get('ok') and do_cadastro() == OUTRO)
r = cv.post('/vendas/api/cliente/salvar/', json.dumps({'cpf': CPF, 'nome': 'Zz Cliente', **NOVO, 'endereco_base': OUTRO}),
            content_type='application/json').json()
t('"Salvar alterações" grava e devolve o último', r.get('ok') and r['cliente']['logradouro'] == 'Avenida Nova' and do_cadastro() == NOVO, r)
r = cv.post('/vendas/api/cliente/salvar/', json.dumps({'cpf': CPF, 'nome': 'Zz Cliente', **OUTRO, 'endereco_base': OUTRO}),
            content_type='application/json').json()
t('"Salvar alterações" de tela parada devolve o endereço atual', r['cliente']['logradouro'] == 'Avenida Nova' and do_cadastro() == NOVO, r)
r = cv.post('/vendas/api/cliente/salvar/', json.dumps({'cpf': CPF, 'nome': 'Zz Cliente', **{**NOVO, 'complemento': 'Bloco B'},
                                                       'endereco_base': NOVO}), content_type='application/json').json()
t('mudar só o complemento também vale', do_cadastro()['complemento'] == 'Bloco B' and do_cadastro()['numero'] == '200')

print('Pix e Vivo Pay separados')
h = cv.get('/vendas/nova/').content.decode()
formas = re.findall(r"\['([A-Z_]+)', '([^']+)', '(fa[a-z]+ fa-[a-z-]+)'\]", h)
t('duas opções, cada uma com o seu ícone', ('PIX', 'Pix', 'fab fa-pix') in formas and ('VIVO_PAY', 'Vivo Pay', 'fas fa-mobile-screen') in formas
  and len(formas) == 6 and 'Pix/Vivo Pay' not in h, formas)
t('a página carrega o Font Awesome 6, que tem o ícone do Pix', 'font-awesome/6.' in h)
j = vender({'cpf': CPF, 'nome': 'Zz Cliente'}, pagamentos=[{'forma': 'PIX', 'valor': '50'}])
v = Venda.objects.get(pk=j['id'])
t('o novo grava o código PIX', v.forma_pagamento == 'PIX' and v.pagamentos.get().forma == 'PIX' and v.get_forma_pagamento_display() == 'Pix')
h = cs.get(f'/vendas/{v.pk}/').content.decode()
t('detalhe mostra Pix com o ícone da marca', 'Pix/Vivo Pay' not in h and 'class="fab fa-pix' in h and 'fas fab' not in h)
t('detalhe do cartão segue com o ícone de sempre', 'class="fas fa-money-bill-wave' in cs.get(f'/vendas/{primeira.pk}/').content.decode())
antiga = Venda.objects.create(loja=loja, pdv_nome=loja.name, vendedor=cn, created_by=cn, cliente_nome='Zz Antigo', cliente_cpf=CPF,
                              forma_pagamento='VIVO_PAY', data_venda=timezone.now())
antiga.produtos.create(nome_produto='ZZ Capa', qtde=1, valor_sugerido=D('50'), valor_calculado=D('50'), valor_venda=D('50'))
PagamentoVenda.objects.create(venda=antiga, forma='VIVO_PAY', valor=D('50'), ordem=1)
h = cs.get(f'/vendas/{antiga.pk}/').content.decode()
t('venda antiga continua mostrando Vivo Pay', re.search(r'>\s*Vivo Pay', h) and 'Pix/Vivo Pay' not in h and 'fa-mobile-screen' in h)
h = cs.get(f'/vendas/{antiga.pk}/editar/').content.decode()
t('edição da antiga abre com Vivo Pay escolhido', re.search(r'<option value="VIVO_PAY"\s+selected', h), re.findall(r'<option value="(?:PIX|VIVO)[^>]*>', h))
h = cs.get(f'/vendas/{v.pk}/editar/').content.decode()
t('edição oferece Pix e Vivo Pay', re.search(r'<option value="PIX"\s+selected>Pix<', h) and re.search(r'<option value="VIVO_PAY"\s*>Vivo Pay<', h))
j = vender({'cpf': CPF, 'nome': 'Zz Cliente'}, pagamentos=[{'forma': 'VIVO_PAY', 'valor': '50'}])
t('app sem o campo do contrato continua vendendo no Vivo Pay', j.get('ok') and Venda.objects.get(pk=j['id']).forma_pagamento == 'VIVO_PAY', j)
from api_mobile.modulos import vendas_lancar as app_lancar
from vendas.models import FORMAS_PAGAMENTO
t('o app recebe as duas', app_lancar and dict(FORMAS_PAGAMENTO).get('PIX') == 'Pix' and dict(FORMAS_PAGAMENTO).get('VIVO_PAY') == 'Vivo Pay'
  and 'FORMAS_PAGAMENTO]' in pathlib.Path(app_lancar.__file__).read_text(encoding='utf-8'))
t('nenhuma venda foi regravada', Venda.objects.get(pk=antiga.pk).forma_pagamento == 'VIVO_PAY')

print('bundles como ofertas')


def aparelho(nome, valor='5000'):
    return ItemPreco.objects.create(categoria='SMARTPHONES', nome=nome, valor=D(valor), extra={'CATEGORIA': 'Smartphone'})


pro256, pro128 = aparelho('iPhone 17 Pro 256GB'), aparelho('iPhone 17 Pro 128GB')
max256 = aparelho('iPhone 17 Pro Max 256GB')
fone = ItemPreco.objects.create(categoria='ELETRÔNICOS_LP_Não Conectados', nome='Airpods 4', valor=D('1299'), extra={'CATEGORIA': 'Áudio'})


def it(i):
    return {'id': i.id, 'nome': i.nome}


camp = BundleCampanha.objects.create(titulo='Bundle Apple', marca='Apple', status='RASCUNHO', inicio=HOJE, fim=HOJE + timedelta(days=5), dados={
    'grupos': [{'id': 'g1', 'rotulo': 'iPhone 17 Pro 256', 'itens': [it(pro256)]}],
    'ofertas': [{'id': 'o1', 'rotulo': 'AirPods 4', 'de': '', 'precos': {'g1': '899.00'}, 'itens': [it(fone)]}]})


def ofertas(*aparelhos, quem=None):
    return (quem or cv).get('/vendas/api/bundles/?ids=' + ','.join(str(a.id) for a in aparelhos)).json()['results']


t('em conferência não aparece', not ofertas(pro256).get(str(pro256.id)))
t('o SUPERADMIN é avisado que falta publicar; o vendedor não', 'em conferência: só vira' in cs.get('/vendas/nova/').content.decode()
  and 'em conferência' not in cv.get('/vendas/nova/').content.decode())
BundleCampanha.objects.filter(pk=camp.pk).update(status='PUBLICADA')
res = ofertas(pro256, pro128, max256)
o = res[str(pro256.id)]
t('vendedor vê a oferta com preço, preço de tabela, campanha e vigência', len(o) == 1 and o[0]['nome'] == 'Airpods 4' and o[0]['valor'] == '899.00'
  and o[0]['tabela'] == '1299.00' and o[0]['campanha'] == 'Bundle Apple' and o[0]['ate'] == (HOJE + timedelta(days=5)).strftime('%d/%m/%Y'), o)
t('128GB e Pro Max não herdam a oferta do Pro 256GB', not res.get(str(pro128.id)) and not res.get(str(max256.id)), res)
t('a tela de gestão segue fechada para o vendedor', cv.get('/vendas/bundles/').status_code in (302, 403))
h = cv.get('/vendas/nova/').content.decode()
t('a tela tem o quadro de ofertas e o botão de adicionar', 'id="vdBundles"' in h and 'para oferecer ao cliente' in h and 'data-bundle=' in h
  and 'O cliente economiza' in h and 'Válida até' in h)
r = {x['nome']: x.get('ofertas') for x in cv.get('/vendas/precos/buscar/?q=iphone 17 pro').json()['results']}
t('a busca marca só o aparelho que tem oferta', r == {'iPhone 17 Pro 256GB': 1, 'iPhone 17 Pro 128GB': 0, 'iPhone 17 Pro Max 256GB': 0}, r)
no_bundle = {'preco_id': fone.id, 'imei': 'SER1', 'bundle': {'campanha_id': camp.pk, 'oferta_id': 'o1'}}
j = vender({'cpf': CPF, 'nome': 'Zz Cliente'}, [{'preco_id': pro256.id, 'imei': imei()}, no_bundle], [{'forma': 'PIX', 'valor': '5899'}])
t('o vendedor lança a oferta pelo preço do bundle', j.get('ok') and Venda.objects.get(pk=j['id']).produtos.get(preco=fone).valor_venda == D('899.00'), j)
for a in (pro128, max256):
    j = vender({'cpf': CPF, 'nome': 'Zz Cliente'}, [{'preco_id': a.id, 'imei': imei()}, no_bundle], [{'forma': 'PIX', 'valor': '5899'}])
    t(f'o servidor recusa a oferta com {a.nome}', not j.get('ok') and any('aparelho elegível' in e for e in j['erros']), j)
for rotulo, muda in (('vencida', {'inicio': HOJE - timedelta(days=9), 'fim': HOJE - timedelta(days=1)}),
                     ('que ainda não começou', {'inicio': HOJE + timedelta(days=1), 'fim': HOJE + timedelta(days=9)}),
                     ('encerrada', {'inicio': HOJE, 'fim': HOJE + timedelta(days=9), 'status': 'ENCERRADA'})):
    BundleCampanha.objects.filter(pk=camp.pk).update(**muda)
    t(f'campanha {rotulo} não vira oferta', not ofertas(pro256).get(str(pro256.id)))
t('sem campanha valendo a busca segue igual', 'ofertas' not in cv.get('/vendas/precos/buscar/?q=iphone 17 pro').json()['results'][0])

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
