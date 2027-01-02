"""/vendas/nova/: "Vendeu CHIP" no serviço — cada ICCID vira um Sim Card 5g na venda (18/12/2026). Banco descartável; nada sai para a rede."""
import os
import re
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: a tabela das entregas e a coluna
# `exige_entrega` só existem no Postgres compartilhado depois do migrate, e o
# migrate é dele. O schema aqui sai direto dos models (`--run-syncdb`), como em
# qualquer outra sessão — nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vd-chip-'))
(PASTA / 'zz_vd_chip_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vdchip'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vdchip-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vd_chip_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

import json
import re
from decimal import Decimal as D

import requests

from users.models import Sector
from vendas.models import ItemPreco, Plano, Venda, VendaProduto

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

loja = Sector.objects.create(name='Loja ZZ')
chefe = User.objects.create_user(username='zzc.chefe', email='zzc.chefe@exemplo-teste.local', password='S3nha!teste', first_name='Che', last_name='ZZ', hierarchy='SUPERADMIN', is_superuser=True, sector=loja)
cs = Client(); cs.force_login(chefe)
antigo = ItemPreco.objects.create(categoria='SimCard', nome='Sim Card 5g', valor=D('10.00'), ativo=False)
CLIENTE = {'cpf': '52998224725', 'nome': 'Zz Cliente', 'telefone': '27988887777'}
plano = Plano.objects.create(nome='ZZ Controle', segmentacao='CONTROLE', valor=D('60.00'))
ALTA = {'tipo': 'ALTA', 'plano_id': plano.pk}


def iccid(n, tamanho=20):
    return '8955' + str(n).zfill(tamanho - 4)


def vender(chips, **extra):
    """Como a tela manda: o serviço e um produto por chip (``chip`` ligado, o ICCID no serial)."""
    produtos = [{'preco_id': sim.pk, 'imei': c, 'chip': True, 'valor_final': None} for c in chips]
    dados = {'cliente': CLIENTE, 'linhas': ['27988887777'], 'servicos': [ALTA], 'produtos': produtos,
             'pagamentos': [{'forma': 'PIX', 'valor': str(sim.valor * len(chips))}], **extra}
    return cs.post('/vendas/nova/', json.dumps(dados), content_type='application/json').json()


def erro_com(j, texto):
    return not j.get('ok') and any(texto in e for e in j.get('erros', []))


def da_tela():
    h = cs.get('/vendas/nova/').content.decode()
    return h, json.loads(re.search(r'<script id="slvDados"[^>]*>(.*?)</script>', h, re.S).group(1))


print('o produto do chip na tela')
h, slv_tela = da_tela()
t('sem o Sim Card 5g ativo a tela abre e avisa que falta o produto', slv_tela.get('chip', 0) is None, slv_tela.get('chip', 'sem a chave'))
sim = ItemPreco.objects.create(categoria='SimCard', nome='SIM CARD  5G ', valor=D('13.00'))
ItemPreco.objects.create(categoria='SimCard', nome='Sim Card 5g Turbo', valor=D('99.00'))
h, slv_tela = da_tela()
chip = slv_tela.get('chip') or {}
t('a tela recebe o Sim Card 5g ativo, com o preço da tabela', chip.get('id') == sim.pk and chip.get('valor_sugerido') == '13.00', chip)
t('a caixinha "Vendeu CHIP" está na tela', 'Vendeu CHIP' in h)

print('a venda com chips')
j = vender([iccid(1), iccid(2), iccid(3, 19)])
v = Venda.objects.filter(pk=j.get('id')).first()
itens = list(v.produtos.order_by('pk')) if v else []
t('três chips viram três Sim Cards de R$ 13,00, cada um com o seu ICCID',
  [(i.preco_id, i.serial, i.valor_venda) for i in itens] == [(sim.pk, c, D('13.00')) for c in (iccid(1), iccid(2), iccid(3, 19))], j)
t('o serviço sai na mesma venda e o pagamento é o dos chips', v and v.servicos.count() == 1 and v.tipo_venda == 'Produto + Serviço'
  and v.pagamentos.get().valor == D('39.00'))
t('o detalhe da venda mostra o ICCID', v and iccid(2) in cs.get(f'/vendas/{v.pk}/').content.decode())
j = vender(['8955 0000 0000 0000 0004'])
t('ICCID com espaço é gravado só com os números', j.get('ok') and VendaProduto.objects.filter(serial=iccid(4)).count() == 1, j)

print('o que a venda recusa')
antes = Venda.objects.count()
t('chip sem ICCID', erro_com(vender(['']), 'informe o ICCID'))
t('ICCID curto', erro_com(vender(['895500001']), 'informe o ICCID'))
t('ICCID que não começa por 89', erro_com(vender(['1' * 20]), 'informe o ICCID'))
t('prateleira infinita não dispensa o ICCID do chip', erro_com(vender([], produtos=[{'preco_id': sim.pk, 'imei': '', 'chip': True, 'prateleira_infinita': True}],
                                                                  pagamentos=[{'forma': 'PIX', 'valor': '13'}]), 'informe o ICCID'))
t('o mesmo ICCID duas vezes na venda', erro_com(vender([iccid(5), iccid(5)]), 'repetido'))
t('ICCID que já saiu em outra venda (diz em qual)', v and erro_com(vender([iccid(1)]), f'#{v.pk}'))
t('chip pede a forma de pagamento', erro_com(vender([iccid(6)], pagamentos=[]), 'forma de pagamento'))
t('nada recusado foi gravado', Venda.objects.count() == antes)

print('o que já existia continua igual')
t('serviço sem chip não pede pagamento', vender([], pagamentos=[]).get('ok'))
turbo = ItemPreco.objects.get(nome='Sim Card 5g Turbo')
t('outro produto da mesma categoria segue com o serial opcional',
  vender([], produtos=[{'preco_id': turbo.pk, 'imei': ''}], pagamentos=[{'forma': 'PIX', 'valor': '99'}]).get('ok'))

print('o Sim Card 5g escolhido na busca de produtos (02/01/2027)')


def da_busca(serial, **extra):
    return vender([], produtos=[{'preco_id': sim.pk, 'imei': serial, **extra}], pagamentos=[{'forma': 'PIX', 'valor': '13'}])


achado = {r['id']: r for r in cs.get('/vendas/precos/buscar/?q=sim card 5g').json()['results']}
t('a busca avisa a tela que o produto pede ICCID (e só ele)', achado[sim.pk]['chip'] and achado[sim.pk]['exige_serial']
  and not achado[turbo.pk]['chip'] and not achado[turbo.pk]['exige_serial'], achado)
t('a tela usa esse aviso no campo do produto', 'chip: !!r.chip' in h)
antes = Venda.objects.count()
t('sem serial não passa', erro_com(da_busca(''), 'informe o ICCID'))
t('serial que não é ICCID não passa', erro_com(da_busca('ABC123'), 'informe o ICCID'))
t('prateleira infinita não dispensa', erro_com(da_busca('', prateleira_infinita=True), 'informe o ICCID'))
t('ICCID já vendido não passa', erro_com(da_busca(iccid(1)), f'#{v.pk}'))
t('nada recusado foi gravado (busca)', Venda.objects.count() == antes)
j = da_busca(iccid(20))
t('com o ICCID certo a venda sai', j.get('ok') and VendaProduto.objects.get(venda_id=j['id']).serial == iccid(20), j)

print('a edição da venda com chip')
ve = Venda.objects.get(pk=j['id'])
pe = ve.produtos.get()


def editar(serial, **extra):
    h = cs.get(f'/vendas/{ve.pk}/editar/').content.decode()
    form = {}
    for tag in re.findall(r'<input[^>]*>', h):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        if a.get('name') and (a.get('type') not in ('checkbox', 'radio') or re.search(r'\schecked', tag)):
            form[a['name']] = a.get('value', '')
    for nome, corpo in re.findall(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', h, re.S):
        sel = re.search(r'<option value="([^"]*)"[^>]*selected', corpo)
        form[nome] = sel.group(1) if sel else ''
    r = cs.post(f'/vendas/{ve.pk}/editar/', {**form, f'p{pe.pk}_serial': serial, 'motivo': 'ZZ acerto do chip', **extra}, follow=True)
    pe.refresh_from_db()
    return r.content.decode()


h = cs.get(f'/vendas/{ve.pk}/editar/').content.decode()
t('a edição chama o campo de ICCID', 'ICCID *' in h)
h = editar('')
t('a edição não deixa apagar o ICCID', 'informe o ICCID' in h and pe.serial == iccid(20), pe.serial)
h = editar(iccid(1))
t('nem trocar por um já vendido', 'já foi vendido na venda' in h and pe.serial == iccid(20), pe.serial)
h = editar('8955 0000 0000 0000 0021')
t('troca por outro ICCID válido', pe.serial == iccid(21), re.findall(r'<li[^>]*>(.*?)</li>', h, re.S)[:5])
VendaProduto.objects.filter(pk=pe.pk).update(serial='')
h = editar('', observacao='ZZ só a observação', vendedor=str(chefe.pk))
ve.refresh_from_db()
t('chip antigo sem serial não trava a edição do resto', 'informe o ICCID' not in h and ve.observacao == 'ZZ só a observação', ve.observacao)

print(f'\n{ok} OK, {fail} falha(s)')
