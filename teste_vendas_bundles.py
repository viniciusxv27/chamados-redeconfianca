"""/vendas/bundles/ (14/12/2026): campanha de bundle lida da imagem, conferida, publicada e sugerida na venda.

Cobre a ligação dos nomes da imagem com a tabela (S26 ≠ S26+, Buds4 = Buds 4, famílias, "by Bose"), a leitura
da IA (falsa: nenhuma chamada sai), a conferência só do SUPERADMIN, a sugestão na tela e a regra no servidor:
preço do bundle fechado (sem Vivo+), um acessório por aparelho elegível, vigência e campanha publicada.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vd-bundle-'))
(PASTA / 'zz_vd_bundle_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-bundle'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-bundle-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vd_bundle_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import io
import json
from datetime import timedelta
from decimal import Decimal as D

import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from users.models import Sector
from vendas import bundles as b
from vendas.models import BundleCampanha, ConfiguracaoVendas, ItemPreco, RegistroAlteracao, Venda, VendaProduto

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
loja = Sector.objects.create(name='Loja ZZ')
chefe = User.objects.create_user(username='zzb.chefe', email='zzb.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Che', last_name='ZZ', hierarchy='SUPERADMIN', is_superuser=True, sector=loja)
cn = User.objects.create_user(username='zzb.cn', email='zzb.cn@exemplo-teste.local', password='S3nha!teste',
                              first_name='Cn', last_name='ZZ', hierarchy='PADRAO', sector=loja)
cs = Client(); cs.force_login(chefe)
cc = Client(); cc.force_login(cn)


def aparelho(nome, valor='3000'):
    return ItemPreco.objects.create(categoria='SMARTPHONES', nome=nome, valor=D(valor),
                                    extra={'CATEGORIA': 'Smartphone', 'PRÉ': valor})


def acessorio(nome, valor, tipo='Áudio', categoria='ELETRÔNICOS_LP_Não Conectados'):
    return ItemPreco.objects.create(categoria=categoria, nome=nome, valor=D(valor), extra={'CATEGORIA': tipo})


s26 = aparelho('Samsung Galaxy S26 256GB')
s26p = aparelho('Samsung Galaxy S26+ 512GB')
s26u = aparelho('Samsung Galaxy S26 Ultra 1TB')
a17 = aparelho('Samsung Galaxy A17 5G 128GB', '1200')
zfold = aparelho('Samsung Galaxy Z Fold 8 Ultra 1TB', '15000')
g56 = aparelho('Moto G56 5G 256GB', '1500')
g37 = aparelho('Motorola Moto G37 5G 128GB', '1300')
edge40 = aparelho('Motorola Edge 40', '2500')
edge70 = aparelho('Motorola Edge 70 256GB', '4000')
ip17pm = aparelho('iPhone 17 Pro Max 256GB', '11000')
ip16e = aparelho('iPhone 16e 128GB', '3600')
ip13 = aparelho('iPhone 13 128GB', '3000')
buds4 = acessorio('Galaxy Buds 4', '1199')
buds4p = acessorio('Galaxy Buds 4 Pro', '1699')
core = acessorio('Galaxy Buds Core', '299')
w9_40 = acessorio('Galaxy Watch9 BT 40mm', '1999', 'Bem Estar')
w9_44 = acessorio('Galaxy Watch9 BT 44mm', '2199', 'Bem Estar')
w9lte = ItemPreco.objects.create(categoria='SMARTPHONES', nome='Galaxy Watch9 LTE 44mm', valor=D('2699'),
                                 extra={'CATEGORIA': 'Bem Estar'})
fit3 = acessorio('Galaxy Fit 3', '299', 'Bem Estar')
flow = acessorio('Caixa de Som Moto Sound Flow', '1499')
mbuds2 = acessorio('Fone de Ouvido Bluetooth Moto Buds 2', '399')
airpods4 = acessorio('Airpods 4', '1299')
airpods4anc = acessorio('Airpods 4 Cancelamento Ativo de Ruído', '1399')
capa = ItemPreco.objects.create(categoria='ELETRÔNICOS_LP_Não Conectados', nome='Capa Galaxy Buds 4', valor=D('99'),
                                extra={'CATEGORIA': 'Essenciais'})


def ids(itens):
    return {i['id'] for i in itens}


print('nomes da imagem × tabela')
t('S26 não pega S26+ nem S26 Ultra', b.nota('Galaxy S26', s26.nome) and not b.nota('Galaxy S26', s26p.nome)
  and not b.nota('Galaxy S26', s26u.nome))
t('S26+ pega só o S26+', b.nota('Galaxy S26+', s26p.nome) and not b.nota('Galaxy S26+', s26.nome))
t('"Buds4" = "Buds 4" e "ZFold 8 Ultra" = "Z Fold 8 Ultra"', b.nota('Galaxy Buds4', buds4.nome)
  and not b.nota('Galaxy Buds4', buds4p.nome) and b.nota('ZFold 8 Ultra', zfold.nome))
t('"40mm/44mm" vale os dois tamanhos', b.nota('Galaxy Watch9 BT 40mm/44mm', w9_40.nome)
  and b.nota('Galaxy Watch9 BT 40mm/44mm', w9_44.nome))
t('marca diferente não casa', not b.nota('moto buds 2', 'Galaxy Buds 2'))
t('separa os aparelhos do rótulo e repete a marca',
  b.separar_modelos('Galaxy A36, A27 e A26') == ['Galaxy A36', 'Galaxy A27', 'Galaxy A26']
  and b.separar_modelos('iPhone (Famílias iPhone 14, 15, 16e e iPhone Air)') == ['iPhone 14', 'iPhone 15', 'iPhone 16e', 'iPhone Air'])

lido = b.normalizar_leitura({
    'titulo': 'Bundle Samsung', 'marca': 'Samsung', 'vigencia_ate': '2026-12-31',
    'grupos': [{'rotulo': 'S26+ e S26', 'modelos': ['Galaxy S26+', 'Galaxy S26']}, {'rotulo': 'S26 Ultra'},
               {'rotulo': 'A17'}, {'rotulo': 'ZFold 8 Ultra'}],
    'ofertas': [{'produto': 'Galaxy Buds4', 'precos': {'S26+ e S26': 599, 'S26 Ultra': '599', 'A17': '-', 'ZFold 8 Ultra': 'R$ 599'}},
                {'produto': 'Galaxy Watch9 BT 40mm/44mm', 'precos': {'S26+ e S26': '999', 's26 ultra': '1.099,00'}},
                {'produto': 'Galaxy Buds Core', 'precos': {'A17': 99}},
                {'produto': 'Galaxy Fit3', 'de': '299', 'precos': {'A17': '149'}},
                {'produto': '', 'precos': {}}]})
t('leitura: grupos e ofertas com id e preço em texto', [g['id'] for g in lido['grupos']] == ['g1', 'g2', 'g3', 'g4']
  and lido['ofertas'][0]['precos'] == {'g1': '599.00', 'g2': '599.00', 'g4': '599.00'} and len(lido['ofertas']) == 4, lido)
t('leitura: "1.099,00", rótulo sem diferença de maiúscula e vigência', lido['ofertas'][1]['precos'] == {'g1': '999.00', 'g2': '1099.00'}
  and lido['vigencia_ate'] == '2026-12-31')
ligado = b.ligar(json.loads(json.dumps(lido)))
g1, g2, g3, g4 = ligado['grupos']
t('grupo "S26+ e S26" liga os dois e mais nada', ids(g1['itens']) == {s26.id, s26p.id}, g1['itens'])
t('grupo "S26 Ultra" fica com o Ultra', ids(g2['itens']) == {s26u.id})
t('grupos A17 e Z Fold', ids(g3['itens']) == {a17.id} and ids(g4['itens']) == {zfold.id})
o1, o2, o3, o4 = ligado['ofertas']
t('Buds4 liga ao Buds 4 (não ao Pro nem à capa)', ids(o1['itens']) == {buds4.id}, o1['itens'])
t('Watch9 BT 40mm/44mm liga aos dois (e não ao LTE)', ids(o2['itens']) == {w9_40.id, w9_44.id}, o2['itens'])
t('Buds Core e Fit3 (Fit 3)', ids(o3['itens']) == {core.id} and ids(o4['itens']) == {fit3.id})

moto = b.ligar(b.normalizar_leitura({
    'grupos': [{'rotulo': 'moto g, moto edge 40', 'familia': True}, {'rotulo': 'motorola edge 70'}],
    'ofertas': [{'produto': 'moto sound flow by Bose', 'precos': {'motorola edge 70': 999}},
                {'produto': 'moto buds 2', 'precos': {'moto g, moto edge 40': 149, 'motorola edge 70': 149}}]}))
t('família "moto g" pega os G (dos dois jeitos de escrever)', {g56.id, g37.id, edge40.id} <= ids(moto['grupos'][0]['itens'])
  and edge70.id not in ids(moto['grupos'][0]['itens']), moto['grupos'][0]['itens'])
t('"motorola edge 70" exato', ids(moto['grupos'][1]['itens']) == {edge70.id})
t('"moto sound flow by Bose" acha a "Caixa de Som Moto Sound Flow"', ids(moto['ofertas'][0]['itens']) == {flow.id})
t('moto buds 2 acha o fone', ids(moto['ofertas'][1]['itens']) == {mbuds2.id})
apple = b.ligar(b.normalizar_leitura({
    'grupos': [{'rotulo': 'iPhone (Famílias iPhone 14, 15, 16, 16e, 17, 17e, 18 e iPhone Air)', 'familia': True}],
    'ofertas': [{'produto': 'AirPods 4', 'de': '1.299', 'precos': {'iPhone (Famílias iPhone 14, 15, 16, 16e, 17, 17e, 18 e iPhone Air)': '899'}},
                {'produto': 'AirPods 4 Cancelamento Ativo de Ruído', 'precos': {'iPhone (Famílias iPhone 14, 15, 16, 16e, 17, 17e, 18 e iPhone Air)': '1099'}}]}))
t('famílias do iPhone: 17 Pro Max e 16e entram, 13 não', {ip17pm.id, ip16e.id} <= ids(apple['grupos'][0]['itens'])
  and ip13.id not in ids(apple['grupos'][0]['itens']))
t('"AirPods 4" não pega o com cancelamento de ruído', ids(apple['ofertas'][0]['itens']) == {airpods4.id}
  and ids(apple['ofertas'][1]['itens']) == {airpods4anc.id} and apple['ofertas'][0]['de'] == '1299.00')

print('leitura pela IA (falsa)')
resposta = json.dumps({'titulo': 'Bundle Samsung', 'marca': 'Samsung', 'vigencia_ate': None,
                       'grupos': [{'rotulo': 'S26+ e S26', 'modelos': ['Galaxy S26+', 'Galaxy S26']}, {'rotulo': 'A17'}],
                       'ofertas': [{'produto': 'Galaxy Buds4', 'de': 599, 'precos': [599, None]},
                                   {'produto': 'Galaxy Buds Core', 'de': 299, 'precos': [None, '99']}]})
chamadas = []


class Falsa:
    def __init__(self, **k):
        self.chat = self
        self.completions = self

    def create(self, model, **k):
        chamadas.append((model, 'temperature' in k, 'max_completion_tokens' in k))
        if model == 'gpt-5.5':
            raise RuntimeError('modelo fora do ar')
        return mock.Mock(choices=[mock.Mock(message=mock.Mock(content=resposta))])


def png():
    saida = io.BytesIO()
    Image.new('RGB', (40, 30), (120, 30, 200)).save(saida, 'PNG')
    return saida.getvalue()


import openai  # noqa: E402

with mock.patch.object(settings, 'OPENAI_API_KEY', ''):
    try:
        b.ler_imagem(png(), 'image/png')
        t('sem chave avisa', False)
    except ValueError as exc:
        t('sem chave avisa para montar à mão', 'à mão' in str(exc))
with mock.patch.object(settings, 'OPENAI_API_KEY', 'sk-falsa'), mock.patch.object(openai, 'OpenAI', Falsa):
    lida = b.ler_imagem(png(), 'image/png')
t('um modelo falha e o seguinte lê (gpt-5.5 sem temperatura, gpt-4.1 com)',
  chamadas == [('gpt-5.5', False, True), ('gpt-4.1', True, False)] and len(lida['ofertas']) == 2, chamadas)
t('preços em lista, na ordem dos grupos', lida['ofertas'][0]['precos'] == {'g1': '599.00'}
  and lida['ofertas'][1]['precos'] == {'g2': '99.00'}, lida['ofertas'])
t('"de" igual ao preço do bundle é descartado; maior fica', lida['ofertas'][0]['de'] == '' and lida['ofertas'][1]['de'] == '299.00')

print('aba Bundle: só o SUPERADMIN')
for url in ('/vendas/bundles/', '/vendas/bundles/produtos/?q=buds&tipo=acessorio'):
    r = cc.get(url, HTTP_ACCEPT='application/json')
    t(f'{url} recusa quem não é SUPERADMIN', r.status_code in (302, 403), r.status_code)
r = cc.post('/vendas/bundles/importar/', {'manual': '1'})
t('importar recusa quem não é SUPERADMIN', r.status_code in (302, 403) and not BundleCampanha.objects.exists())
r = cs.get('/vendas/bundles/')
t('SUPERADMIN abre a aba e vê o link no menu', r.status_code == 200 and b'Importar campanha' in r.content
  and b'/vendas/bundles/' in r.content)
r = cs.get('/vendas/')
t('link Bundle no menu do SUPERADMIN', b'/vendas/bundles/' in r.content)
r = cc.get('/vendas/')
t('quem não é SUPERADMIN não vê o link', b'/vendas/bundles/' not in r.content)

with mock.patch.object(settings, 'OPENAI_API_KEY', 'sk-falsa'), mock.patch.object(openai, 'OpenAI', Falsa):
    r = cs.post('/vendas/bundles/importar/', {'imagens': [SimpleUploadedFile('samsung.png', png(), 'image/png')]})
c = BundleCampanha.objects.order_by('-id').first()
t('imagem vira campanha em conferência, lida e ligada', c and r.status_code == 302 and r['Location'].endswith(f'/vendas/bundles/{c.pk}/')
  and c.status == 'RASCUNHO' and c.lido_por_ia and c.imagem and c.titulo == 'Bundle Samsung'
  and ids(c.dados['grupos'][0]['itens']) == {s26.id, s26p.id} and ids(c.dados['ofertas'][1]['itens']) == {core.id}, c and c.dados)
r = cs.post('/vendas/bundles/importar/', {'imagens': [SimpleUploadedFile('x.gif', b'GIF89a', 'image/gif')]})
t('formato fora da lista é recusado', BundleCampanha.objects.count() == 1)
r = cs.get(f'/vendas/bundles/{c.pk}/')
t('conferência abre com a imagem e os dados', r.status_code == 200 and b'Galaxy Buds 4' in r.content and c.imagem.url.encode() in r.content)
r = cs.get('/vendas/bundles/produtos/?q=galaxy buds&tipo=acessorio')
nomes = [x['nome'] for x in r.json()['results']]
t('busca de acessório não traz aparelho', 'Galaxy Buds 4' in nomes and not any('S26' in n for n in nomes), nomes)
r = cs.get('/vendas/bundles/produtos/?q=galaxy s26&tipo=aparelho')
t('busca de aparelho traz só aparelho', r.json()['results'] and all('S26' in x['nome'] for x in r.json()['results']), r.json())


def salvar(c, acao='salvar', **campos):
    corpo = {'titulo': c.titulo, 'marca': c.marca, 'inicio': c.inicio.isoformat(),
             'fim': c.fim.isoformat() if c.fim else '', 'dados': c.dados, 'acao': acao}
    corpo.update(campos)
    return cs.post(f'/vendas/bundles/{c.pk}/salvar/', json.dumps(corpo), content_type='application/json')


r = salvar(c, 'publicar')
t('publicar sem fim da vigência é recusado', r.status_code == 400 and any('até quando' in e for e in r.json()['erros']), r.json())
dados = json.loads(json.dumps(c.dados))
dados['ofertas'].append({'id': 'o9', 'rotulo': 'Brinde', 'precos': {'g1': '10'}, 'itens': []})
r = salvar(c, 'publicar', fim=(HOJE + timedelta(days=10)).isoformat(), dados=dados)
t('oferta sem produto da tabela trava a publicação', r.status_code == 400 and any('Brinde' in e for e in r.json()['erros']))
dados['ofertas'][-1]['itens'] = [{'id': fit3.id, 'nome': 'qualquer'}]
dados['ofertas'][-1]['precos'] = {'g1': 'abc', 'g7': '5'}
r = salvar(c, 'publicar', fim=(HOJE + timedelta(days=10)).isoformat(), dados=dados)
t('preço inválido e grupo inexistente saem (e a oferta fica sem preço)', r.status_code == 400
  and any('sem preço' in e for e in r.json()['erros']), r.json())
dados['ofertas'][-1]['precos'] = {'g1': '10,50'}
# Na conferência o SUPERADMIN acrescenta o que a IA não leu: um grupo e um acessório.
dados['grupos'].append({'id': 'g3', 'rotulo': 'S26 Ultra', 'itens': [{'id': s26u.id, 'nome': s26u.nome}]})
dados['ofertas'].append({'id': 'o3', 'rotulo': 'Galaxy Watch9 BT 40mm/44mm', 'precos': {'g1': '999', 'g3': '1.099,00'},
                         'itens': [{'id': w9_40.id}, {'id': w9_44.id}]})
r = salvar(c, 'publicar', fim=(HOJE + timedelta(days=10)).isoformat(), dados=dados)
c.refresh_from_db()
t('publica com tudo ligado; nome do produto vem da tabela', r.status_code == 200 and c.status == 'PUBLICADA' and c.vigente
  and [o for o in c.dados['ofertas'] if o['id'] == 'o9'][0]['itens'] == [{'id': fit3.id, 'nome': 'Galaxy Fit 3'}]
  and [o for o in c.dados['ofertas'] if o['id'] == 'o9'][0]['precos'] == {'g1': '10.50'}
  and [o for o in c.dados['ofertas'] if o['id'] == 'o3'][0]['precos'] == {'g1': '999.00', 'g3': '1099.00'}, r.content[:300])
t('histórico da campanha', RegistroAlteracao.objects.filter(tipo='BUNDLE', objeto_id=c.pk, campo='status',
                                                            depois='Publicada').exists())
r = salvar(c, fim=(HOJE - timedelta(days=1)).isoformat())
c.refresh_from_db()
t('publicada não aceita vigência já vencida', r.status_code == 400 and c.fim == HOJE + timedelta(days=10))
r = cs.post(f'/vendas/bundles/{c.pk}/religar/', json.dumps({'dados': {'grupos': [{'id': 'g1', 'rotulo': 'A17', 'itens': []}],
                                                                       'ofertas': []}, 'so_vazios': True}),
            content_type='application/json')
t('religar liga o grupo editado à mão (sem salvar)', ids(r.json()['dados']['grupos'][0]['itens']) == {a17.id}
  and BundleCampanha.objects.get(pk=c.pk).dados['grupos'][0]['id'] == 'g1')

print('sugestão na venda')
r = cs.get(f'/vendas/api/bundles/?ids={s26.id},{a17.id},{g56.id}')
res = r.json()['results']
t('S26 recebe Buds 4 (599) e o Watch9 BT (999, os dois tamanhos)',
  {(x['nome'], x['valor']) for x in res[str(s26.id)]} >= {('Galaxy Buds 4', '599.00'), ('Galaxy Watch9 BT 40mm', '999.00'),
                                                         ('Galaxy Watch9 BT 44mm', '999.00')}, res.get(str(s26.id)))
t('A17 recebe só o que vale para o A17', [x['nome'] for x in res[str(a17.id)]] == ['Galaxy Buds Core'] and
  res[str(a17.id)][0]['valor'] == '99.00' and res[str(a17.id)][0]['de'] == '299.00')
t('aparelho fora da campanha não recebe nada', res.get(str(g56.id)) == [])
t('a sugestão traz o produto no formato da busca', res[str(s26.id)][0]['produto']['id'] in (buds4.id, w9_40.id, w9_44.id, fit3.id)
  and 'categoria_slv' in res[str(s26.id)][0]['produto'])
r = cc.get(f'/vendas/api/bundles/?ids={s26.id}')
t('quem não entra em Vendas não consulta', r.status_code == 403)
BundleCampanha.objects.filter(pk=c.pk).update(status='RASCUNHO')
t('campanha em conferência não sugere', cs.get(f'/vendas/api/bundles/?ids={s26.id}').json()['results'] == {})
BundleCampanha.objects.filter(pk=c.pk).update(status='PUBLICADA', inicio=HOJE + timedelta(days=1))
t('campanha que ainda não começou não sugere', cs.get(f'/vendas/api/bundles/?ids={s26.id}').json()['results'] == {})
BundleCampanha.objects.filter(pk=c.pk).update(inicio=HOJE - timedelta(days=5), fim=HOJE - timedelta(days=1))
t('campanha vencida não sugere', cs.get(f'/vendas/api/bundles/?ids={s26.id}').json()['results'] == {})
BundleCampanha.objects.filter(pk=c.pk).update(fim=HOJE + timedelta(days=10))
r = cs.get('/vendas/nova/')
t('tela da venda tem o quadro e a rota dos bundles', b'vdBundles' in r.content and b'/vendas/api/bundles/' in r.content)
r = cs.get(f'/vendas/precos/buscar/?ids={buds4.id}')
t('busca da tabela continua igual', r.json()['results'][0]['nome'] == 'Galaxy Buds 4'
  and r.json()['results'][0]['valor_sugerido'] == '1199.00')

print('na venda: preço fechado, um por aparelho')
cfg = ConfiguracaoVendas.atual()
cfg.vivo_mais_percentual = D('10')
cfg.save()
CLIENTE = {'cpf': '52998224725', 'nome': 'Zz Cliente'}
seq = [0]


def imei():
    seq[0] += 1
    base = f'3599{seq[0]:010d}'
    soma = sum((int(x) * 2 - 9 if int(x) * 2 > 9 else int(x) * 2) if n % 2 else int(x) for n, x in enumerate(base))
    return base + str((10 - soma % 10) % 10)


def item_aparelho(a):
    return {'preco_id': a.id, 'imei': imei()}


def item_bundle(a, oferta='o1', campanha=None):
    return {'preco_id': a.id, 'imei': 'SER' + str(seq[0]), 'bundle': {'campanha_id': (campanha or c).pk, 'oferta_id': oferta}}


def vender(produtos, total, **extra):
    dados = {'cliente': CLIENTE, 'produtos': produtos, 'pagamentos': [{'forma': 'DINHEIRO', 'valor': str(total)}], **extra}
    return cs.post('/vendas/nova/', json.dumps(dados), content_type='application/json').json()


def erro_com(j, texto):
    return not j.get('ok') and any(texto in e for e in j.get('erros', []))


j = vender([item_aparelho(s26), item_bundle(buds4)], '3599')
v = Venda.objects.filter(pk=j.get('id')).first()
p = v and v.produtos.get(preco=buds4)
t('acessório sai pelo preço do bundle e guarda a campanha', j.get('ok') and p.valor_venda == D('599.00')
  and p.valor_sugerido == D('599.00') and p.bundle_id == c.pk and 'Bundle Bundle Samsung com Samsung Galaxy S26 256GB' == p.regra_preco, j)
j = vender([item_aparelho(s26), item_bundle(buds4)], '3299', vivo_mais=True)
v = Venda.objects.filter(pk=j.get('id')).first()
t('Vivo+ desconta o aparelho, não o bundle', j.get('ok') and v.produtos.get(preco=buds4).valor_venda == D('599.00')
  and v.produtos.get(preco=buds4).desconto_vivo_mais == 0 and v.produtos.get(preco=s26).valor_venda == D('2700.00'), j)
j = vender([item_bundle(buds4)], '599')
t('sem o aparelho na venda não sai', erro_com(j, 'pede um aparelho elegível'), j)
j = vender([item_aparelho(g56), item_bundle(buds4)], '2099')
t('com aparelho fora do grupo não sai', erro_com(j, 'pede um aparelho elegível'), j)
j = vender([item_aparelho(s26), item_bundle(buds4), item_bundle(buds4)], '4198')
t('dois do mesmo bundle com um aparelho não sai', erro_com(j, 'um por aparelho'), j)
j = vender([item_aparelho(s26), item_aparelho(s26p), item_bundle(buds4), item_bundle(buds4)], '7198')
t('dois aparelhos liberam dois', j.get('ok') and Venda.objects.get(pk=j['id']).produtos.filter(bundle=c).count() == 2, j)
j = vender([item_aparelho(s26), item_bundle(buds4), item_bundle(w9_40, 'o3')], '4598')
t('um aparelho libera um de cada oferta', j.get('ok'), j)
j = vender([item_aparelho(s26), item_bundle(core, 'o1')], '3599')
t('produto que não é da oferta não sai', erro_com(j, 'não faz parte do bundle'), j)
j = vender([item_aparelho(s26), item_bundle(buds4, 'o99')], '3599')
t('oferta inexistente não sai', erro_com(j, 'não faz parte do bundle'), j)
BundleCampanha.objects.filter(pk=c.pk).update(fim=HOJE - timedelta(days=1))
j = vender([item_aparelho(s26), item_bundle(buds4)], '3599')
t('bundle vencido na hora de gravar não sai', erro_com(j, 'não está mais valendo'), j)
BundleCampanha.objects.filter(pk=c.pk).update(fim=HOJE + timedelta(days=10))
j = vender([item_aparelho(s26), {'preco_id': buds4.id, 'imei': 'X1', 'bundle': 'bobagem'}], '4199')
t('sem bundle (ou bundle malformado) vale a tabela', j.get('ok')
  and Venda.objects.get(pk=j['id']).produtos.get(preco=buds4).valor_venda == D('1199.00'), j)
j = vender([item_aparelho(s26), dict(item_bundle(buds4), valor_final='500')], '3500')
p = Venda.objects.filter(pk=j.get('id')).first()
p = p and p.produtos.get(preco=buds4)
t('valor final editado à mão continua valendo (marcado)', j.get('ok') and p.valor_venda == D('500') and p.valor_editado
  and p.valor_sugerido == D('599.00'), j)
j = vender([item_aparelho(s26u), item_bundle(w9_40, 'o3')], str(D('3000') + D('1099')))
t('preço do grupo do aparelho (S26 Ultra = 1.099)', j.get('ok')
  and Venda.objects.get(pk=j['id']).produtos.get(preco=w9_40).valor_venda == D('1099.00'), j)
j = vender([item_aparelho(s26u), item_aparelho(s26), item_bundle(w9_40, 'o3')], str(D('6000') + D('999')))
t('com dois aparelhos de grupos diferentes, vale o menor preço', j.get('ok')
  and Venda.objects.get(pk=j['id']).produtos.get(preco=w9_40).valor_venda == D('999.00'), j)

print('edição da venda pelo SUPERADMIN')
from vendas import edicao  # noqa: E402


def post_de(venda, **mudar):
    """O formulário de edição como a tela mandaria (o mesmo de teste_vendas_editar_excluir.py)."""
    f = edicao.formulario(venda)
    dados = {'versao': edicao.versao(venda), 'total_pagamentos': str(f['total_pagamentos']), 'motivo': ''}
    for k, v in f['cab'].items():
        if isinstance(v, bool):
            if v:
                dados[k] = '1'
        else:
            dados[k] = v
    for p in f['produtos']:
        for k, v in p.items():
            if k in ('obj', 'id', 'remover'):
                continue
            if isinstance(v, bool):
                if v:
                    dados[f'p{p["id"]}_{k}'] = '1'
            else:
                dados[f'p{p["id"]}_{k}'] = v
    for pg in f['pagamentos']:
        for k in ('forma', 'valor', 'nsu', 'parcelas'):
            dados[f'pg{pg["n"]}_{k}'] = pg[k]
    dados.update(mudar)
    return dados


j = vender([item_aparelho(s26), item_bundle(buds4)], '3599')
venda = Venda.objects.get(pk=j['id'])
r = cs.post(f'/vendas/{venda.pk}/editar/', post_de(venda, motivo='cliente pagou pelo Vivo+', vivo_mais='1', pg0_valor='3299'))
venda.refresh_from_db()
fone = venda.produtos.get(preco=buds4)
t('editar e ligar o Vivo+ não desconta o bundle', r.status_code == 302 and venda.vivo_mais and fone.valor_venda == D('599.00')
  and fone.desconto_vivo_mais == 0 and venda.produtos.get(preco=s26).valor_venda == D('2700.00'),
  (r.status_code, r.content.decode()[-600:] if r.status_code != 302 else ''))

print('excluir')
r = cs.post(f'/vendas/bundles/{c.pk}/excluir/')
t('campanha que já vendeu não exclui', BundleCampanha.objects.filter(pk=c.pk).exists())
nova = BundleCampanha.objects.create(titulo='Teste', criado_por=chefe, dados={})
nova.imagem.save('zz.png', SimpleUploadedFile('zz.png', png(), 'image/png'))
caminho = nova.imagem.path
r = cs.post(f'/vendas/bundles/{nova.pk}/excluir/')
t('exclui a que não vendeu, com a imagem', not BundleCampanha.objects.filter(pk=nova.pk).exists() and not os.path.exists(caminho))
r = cs.post('/vendas/bundles/importar/', {'manual': '1'})
m = BundleCampanha.objects.order_by('-id').first()
t('montar à mão cria campanha vazia em conferência', m.titulo == 'Bundle novo' and m.dados == {'grupos': [], 'ofertas': []}
  and r['Location'].endswith(f'/vendas/bundles/{m.pk}/'))

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
