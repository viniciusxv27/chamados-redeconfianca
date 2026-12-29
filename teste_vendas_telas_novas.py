"""As outras telas do pedido de 29/12/2026: Tabela de preços (cartões e lista), menu de Vendas no Painel Diário e nas
Parciais, páginas do BSC, Simulador na lateral e o histórico do cliente ao lado do orçamento.
Banco descartável, dados fictícios; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-telas-'))
(PASTA / 'zz_vendas_telas_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-telas'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-telas-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_telas_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, datetime  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from gestao_metas.models import Competencia, LojaMeta, MetaConsultor, MetaLoja  # noqa: E402
from users.models import Sector  # noqa: E402
from vendas import indicadores as ind  # noqa: E402
import re  # noqa: E402
from datetime import timedelta  # noqa: E402
from unittest import mock  # noqa: E402

from django.core.cache import cache  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from quadro_hc.models import Carteira  # noqa: E402
from simulator import tabela  # noqa: E402
from simulator.services import get_business_days_info  # noqa: E402
from vendas.models import AcessoVendas, Cliente, CompraVivoGo, Venda, VendaProduto, VendaServico  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def gente(login, nome, **kw):
    u = User.objects.create_user(username=f'zz.ic.{login}', email=f'zz.ic.{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name='Teste', **kw)
    AcessoVendas.objects.create(user=u, permissoes=['modulo.ver'])
    return u


HOJE = timezone.localdate()
MES = HOJE.replace(day=1)
a, b, c = (Sector.objects.create(name=n) for n in ('Loja Zeta', 'Loja Gama', 'Loja Fora'))
ana, bia, caio, dora = gente('ana', 'Ana', sector=a), gente('bia', 'Bia', sector=a), gente('caio', 'Caio', sector=b), gente('dora', 'Dora', sector=c)
ger = gente('ger', 'Gil', sector=a, job_title='GERENTE DE VENDAS')
ger2 = gente('ger2', 'Gema', sector=b, job_title='GERENTE DE VENDAS')
coord, adm = gente('coord', 'Cora'), gente('adm', 'Adm', hierarchy='SUPERADMIN')
CommunicationGroup.objects.create(name='GERENTES', created_by=adm).members.add(ger, ger2)
Carteira.objects.create(coordenador=coord).lojas.add(a, b)
comp = Competencia.objects.create(mes=MES)
for s, n, cns in ((a, 'ZETA', (ana, bia)), (b, 'GAMA', (caio,)), (c, 'FORA', (dora,))):
    lm = LojaMeta.objects.create(nome=n, chave=n, setor=s, ativa=True, ordem=1)
    for p in ('movel', 'smartphone', 'essenciais'):
        MetaLoja.objects.create(competencia=comp, loja=lm, pilar=p, meta=D(1000))
        for u in cns:
            MetaConsultor.objects.create(competencia=comp, loja=lm, pilar=p, colaborador=u, colaborador_nome=u.get_full_name(),
                                         meta=D(500), meta_loja=D(1000))


def vende(u, nome, dias=0, aparelho=0, plano=0, delta=None, lancou=None):
    v = Venda.objects.create(loja=u.sector, pdv_nome=u.sector.name, vendedor=u, created_by=lancou or u, cliente_nome=nome,
                             data_venda=timezone.now() - timedelta(days=dias))
    if plano:
        VendaServico.objects.create(venda=v, servico='Controle ZZ', tipo_servico='ALTA', segmentacao='CONTROLE', plano_novo='Controle ZZ',
                                    valor_plano=D(plano), numero_acesso='27999990000', delta=None if delta is None else D(delta))
    if aparelho:
        VendaProduto.objects.create(venda=v, nome_produto='Galaxy ZZ', categoria_slv='aparelho', valor_venda=D(aparelho), qtde=1, serial=f'Z{v.pk}')
    return v


cache.set(tabela.DATASET_KEY, {'rows': [], 'generated_at': timezone.now(), 'built_on': HOJE, 'du': get_business_days_info()}, 600)


def cli(u):
    x = Client()
    x.force_login(u)
    return x


vende(ana, 'ZZANA', aparelho=1000)
vende(bia, 'ZZBIA', plano=50)
vende(caio, 'ZZCAIO', plano=70)
ind.tocar()
html = lambda u, url: cli(u).get(url).content.decode()  # noqa: E731

print('MENU DE VENDAS NO PAINEL E NAS PARCIAIS')
for u in (ana, ger, coord, adm):
    for url, ativo in (('/vendas/painel/', 'Painel Diário'), ('/vendas/painel/bsc/', 'Painel Diário'), ('/vendas/parciais/', 'Parciais')):
        h = html(u, url)
        i = h.find('<nav class="vd-doca')
        doca = h[i:h.find('</nav>', i)]
        marcado = re.search(r'<a[^>]*mm-ativo[^>]*>.*?</a>', doca, re.S)
        t(f'{u.first_name} {url}: menu de Vendas com {ativo} marcado', i > 0 and h.count('<nav class="vd-doca') == 1 and marcado is not None and ativo in marcado.group(0) and 'Tabela de produtos' in doca)
r = cli(ana).get('/vendas/painel/', HTTP_X_PAINEL_PARCIAL='1')
t('a atualização sozinha continua só com o miolo', 'vd-doca' not in r.content.decode() and r.content.decode().lstrip().startswith('<div id="pnConteudo"'))

print('BSC')
for visao, classe in (('cn', 'bsc bsc-cn'), ('loja', 'bsc'), ('coordenacao', 'bsc')):
    h = html(adm, f'/vendas/painel/bsc/?visao={visao}')
    t(f'{visao}: tabela compacta com nome, lugar e barra', f'pn-tabela {classe}' in h and 'bsc-lugar' in h and 'bsc-barra' in h and 'trofeus/' not in h)
r = cli(adm).get('/vendas/painel/bsc/?visao=cn&formato=pdf')
t('PDF do BSC continua saindo', r.status_code == 200, r.status_code)

print('PREÇOS')
h = html(ana, '/vendas/precos/')
t('cartões e lista', 'data-visao="cartoes"' in h and 'data-visao="lista"' in h and 'vdPrecosVisao' in h and 'id="tpTela"' in h)

print('SIMULADOR NA LATERAL')
r = cli(ana).get('/simulator/')
t('abre dentro do próprio portal, e só nele', r.status_code == 200 and r.headers.get('X-Frame-Options') == 'SAMEORIGIN', r.headers.get('X-Frame-Options'))
t('as outras telas continuam como estavam', cli(ana).get('/vendas/').headers.get('X-Frame-Options') == 'DENY')
t('sem a moldura do portal quando está na lateral', 'sim-na-lateral' in r.content.decode())

print('ORÇAMENTO: VOLTAR E HISTÓRICO')
AcessoVendas.objects.filter(user=ana).update(permissoes=['modulo.ver', 'clientes.ver'])
CPF, OUTRO = '52998224725', '11144477735'
k = Cliente.objects.create(cpf=CPF, nome='MARIA ZZ', telefone='27999990001')
Cliente.objects.create(cpf=OUTRO, nome='JOSE ZZ', telefone='27999990002')
Venda.objects.filter(pk=vende(dora, 'JOSE ZZ', plano=20).pk).update(cliente=Cliente.objects.get(cpf=OUTRO))
v = vende(bia, 'MARIA ZZ', plano=80)
VendaProduto.objects.create(venda=v, nome_produto='Capa ZZ', categoria_slv='acessorio', valor_venda=D(30), qtde=2)
Venda.objects.filter(pk=v.pk).update(cliente=k)
for n, (cpf, item, venda, dias, canc) in enumerate(((CPF, 'Fone ZZGO', '900', 40, None), (CPF, 'Vivo Controle ZZGO', '900', 40, HOJE), (OUTRO, 'NAO PODE ZZ', '901', 5, None))):
    CompraVivoGo.objects.create(chave=f'zz{n}', tipo='P' if n != 1 else 'S', id_venda=venda, cpf=cpf, item=item, receita=D(99), qtd=1, pdv='LOJA ZETA' if cpf == CPF else 'LOJA FORA',
                                vendedor='ANA TESTE', data_venda=HOJE - timedelta(days=dias), data_cancelamento=canc)
h = html(ana, f'/orcamentos/?cliente={k.pk}')
lado = h[h.find('<aside class="orc-card orc-compras'):] if 'orc-compras p-4' in h else ''
lado = lado[:lado.find('</aside>')]
t('botão volta para a ficha do cliente', f'/vendas/clientes/{CPF}/' in h and 'Voltar ao cliente' in h)
t('histórico do Vivo GO e do portal, com valor', all(x in lado for x in ('Fone ZZGO', 'Vivo Controle ZZGO', 'Controle ZZ', 'Capa ZZ', '(2×)', 'R$ 60,00', 'R$ 80,00')), lado[:900])
t('uma compra de vários itens aparece uma vez', lado.count('class="orc-compra"') == 2, lado.count('class="orc-compra"'))
t('o cancelado vem marcado', lado.count('cancelado') == 1)
t('só para consulta: nada dele entra no formulário', '<form' not in lado and '<input' not in lado and 'ZZGO' not in h.replace(lado, ''))
t('compra de outro cliente não aparece', 'NAO PODE ZZ' not in h)
t('sem cliente escolhido: tela como antes', 'Voltar ao cliente' not in html(ana, '/orcamentos/') and '<aside class="orc-card orc-compras' not in html(ana, '/orcamentos/'))
de_fora = Cliente.objects.get(cpf=OUTRO)
t('cliente fora do que a pessoa vê: sem nome e sem histórico', 'JOSE ZZ' not in html(ana, f'/orcamentos/?cliente={de_fora.pk}') and 'NAO PODE ZZ' not in html(ana, f'/orcamentos/?cliente={de_fora.pk}'))
novo = Cliente.objects.create(cpf='39053344705', nome='NOVO ZZ')
Venda.objects.filter(pk=vende(ana, 'NOVO ZZ').pk).update(cliente=novo)
with mock.patch('orcamentos.views._compras_do_cliente', return_value=[]):
    t('cliente sem compra: avisa', 'Nenhuma compra encontrada' in html(ana, f'/orcamentos/?cliente={novo.pk}'))

print(f'\n{ok} ok / {fail} falhas')
sys.exit(1 if fail else 0)
