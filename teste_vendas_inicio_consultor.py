"""/vendas/ do consultor: posição no BSC (CN e PDV), ranking do dia (serviços e produtos) e projeção de comissão; menu sem Resultado.

Pedido (28/12/2026): "Retirar o menu "Resultados"" + "(para consultores) Somente ajustar a visão com o mesmo layout:
trazer posição do BSC, ranking do dia em receita de serviços e produtos, projeção de comissionamento". Banco
descartável, dados fictícios; nada sai. Em 29/12/2026 os quadros passaram para os blocos da abertura (vendas/abertura.py).
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-ini-cn-'))
(PASTA / 'zz_vendas_ini_cn_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-ini-cn'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-ini-cn-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_ini_cn_settings'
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
from vendas import painel as pn  # noqa: E402
import re  # noqa: E402
from datetime import timedelta  # noqa: E402
from unittest import mock  # noqa: E402

from django.core.cache import cache  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from quadro_hc.models import Carteira  # noqa: E402
from simulator import tabela  # noqa: E402
from simulator.services import get_business_days_info  # noqa: E402
from vendas import abertura as ab  # noqa: E402
from vendas import consultor_inicio as ci  # noqa: E402
from vendas.equipe import escolher  # noqa: E402
from vendas.models import AcessoVendas, Venda, VendaProduto, VendaServico  # noqa: E402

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
a, b = Sector.objects.create(name='Loja Zeta'), Sector.objects.create(name='Loja Gama')
ana, bia, caio = gente('ana', 'Ana', sector=a), gente('bia', 'Bia', sector=a), gente('caio', 'Caio', sector=b)
ger = gente('ger', 'Gil', sector=a, job_title='GERENTE DE VENDAS')
coord = gente('coord', 'Cora')
adm = gente('adm', 'Adm', hierarchy='SUPERADMIN')
CommunicationGroup.objects.create(name='GERENTES', created_by=adm).members.add(ger)
Carteira.objects.create(coordenador=coord).lojas.add(a)
comp = Competencia.objects.create(mes=MES)
for s, n, cns in ((a, 'ZETA', (ana, bia)), (b, 'GAMA', (caio,))):
    lm = LojaMeta.objects.create(nome=n, chave=n, setor=s, ativa=True, ordem=1)
    for p in ('movel', 'smartphone', 'essenciais'):
        MetaLoja.objects.create(competencia=comp, loja=lm, pilar=p, meta=D(1000))
        for u in cns:
            MetaConsultor.objects.create(competencia=comp, loja=lm, pilar=p, colaborador=u, colaborador_nome=u.get_full_name(),
                                         meta=D(500), meta_loja=D(1000))


def vende(u, dias=0, aparelho=0, capa=0, plano=0):
    v = Venda.objects.create(loja=u.sector, pdv_nome=u.sector.name, vendedor=u, created_by=u, cliente_nome='ZZ CLIENTE',
                             data_venda=timezone.now() - timedelta(days=dias))
    if plano:
        VendaServico.objects.create(venda=v, servico='Controle ZZ', tipo_servico='ALTA', segmentacao='CONTROLE', plano_novo='Controle ZZ',
                                    valor_plano=D(plano), numero_acesso='27999990000')
    if aparelho:
        VendaProduto.objects.create(venda=v, nome_produto='Galaxy ZZ', categoria_slv='aparelho', valor_venda=D(aparelho), qtde=1, serial=f'Z{v.pk}')
    if capa:
        VendaProduto.objects.create(venda=v, nome_produto='Fone ZZ', categoria_slv='eletronico', valor_venda=D(capa), qtde=1)
    return v


vende(ana, aparelho=1000, capa=100)
vende(ana, aparelho=500)
vende(ana, plano=50)
vende(caio, plano=70)
vende(caio, aparelho=9000, dias=70)
ind.tocar()


def linha_de(u, papel, real, proj):
    return {'id': u.pk, 'name': u.get_full_name(), 'role_key': papel, 'sector_id': u.sector_id, 'has_data': True,
            'realizado': real, 'projecao': proj, 'pilares': {}, 'extras': []}


def guarda(linhas):
    cache.set(tabela.DATASET_KEY, {'rows': linhas, 'generated_at': timezone.now(), 'built_on': HOJE, 'du': get_business_days_info()}, 600)


guarda([linha_de(ana, 'consultor', 126.11, 274.55), linha_de(bia, 'consultor', 777.77, 888.88), linha_de(ger, 'gerente', 999.99, 1999.99)])


def cli(u):
    c = Client()
    c.force_login(u)
    return c


def corpo(u, url='/vendas/', **q):
    return cli(u).get(url, q).content.decode()


def bloco(h, qual='vdInicio'):
    """A abertura inteira, ou só um bloco dela (``data-bloco``)."""
    i = h.find('id="vdInicio"')
    if i < 0:
        return ''
    h = h[i:h.find('<!-- /vdInicio -->', i)]
    if qual == 'vdInicio':
        return h
    i = h.find(f'data-bloco="{qual}"')
    fim = h.find('data-bloco="', i + 12)
    return h[i:fim if fim > 0 else len(h)] if i >= 0 else ''


def dados(u):
    ind.tocar()
    return ab.montar(u, HOJE, escolher(u, ''))


def do_bloco(u, qual):
    return next((b['d'] for b in dados(u)['blocos'] if b['id'] == qual), None)


print('MENU')
for quem in (ana, ger, adm):
    h = corpo(quem)
    doca = h[h.find('class="vd-doca"'):h.find('id="vdPalco"')]
    t(f'{quem.first_name}: sem o Resultado no menu', '/vendas/resultado/' not in doca and '>Resultado<' not in doca and 'Tabela de produtos' in doca)
    t(f'{quem.first_name}: o resumo ainda leva ao detalhado', '/vendas/resultado/' in bloco(h))
h = corpo(ana, '/vendas/resultado/')
doca = h[h.find('class="vd-doca"'):h.find('id="vdPalco"')]
t('a tela do detalhado abre e o menu marca Vendas', 'Meu resultado' in h and doca.count('mm-ativo') == 1 and doca.find('mm-ativo') < doca.find('Tabela de produtos'))

print('SÓ O CONSULTOR')
h = corpo(ana)
b_ana, h_ana = bloco(h), h
t('consultor vê o BSC CN, o BSC PDV e o ranking do dia', all(bloco(h, x) for x in ('bsc_cn', 'bsc_pdv', 'ranking_dia')) and not bloco(h, 'bsc_coord'))
t('fica logo abaixo do quadro da receita e antes da lista', h.find('class="vdx-palco"') < h.find('id="vdInicio"') < h.find('id="vdLista"'))
t('gerente, coordenador e superadmin: BSC PDV e Coordenação, sem o do consultor',
  all(bloco(corpo(u), 'bsc_pdv') and bloco(corpo(u), 'bsc_coord') and not bloco(corpo(u), 'bsc_cn') and not bloco(corpo(u), 'ranking_dia') for u in (ger, coord, adm)))

print('BSC')
d = do_bloco(ana, 'bsc_cn')
t('posição na rede e na loja', (d['pos'], d['de'], d['pos_loja'], d['de_loja']) == (1, 3, 1, 2), d)
t('sai na tela', '1º de 3 na rede' in bloco(h, 'bsc_cn') and '1º de 2 na loja' in bloco(h, 'bsc_cn') and 'class="eu"' in bloco(h, 'bsc_cn'))
t('quem é o primeiro não tem para onde subir', d['subir'] == '' and 'Em primeiro na rede' in bloco(h, 'bsc_cn'))
b2 = do_bloco(bia, 'bsc_cn')
t('quem está atrás vê quanto falta', b2['pos'] > 1 and b2['subir'] not in ('', '0,0'), b2)
t('a loja dela no BSC PDV', [x['nome'] for x in do_bloco(ana, 'bsc_pdv')['linhas'] if x['eu']] == ['Zeta'], do_bloco(ana, 'bsc_pdv'))
t('o colega aparece em pontos, nunca em R$', 'Caio' in bloco(h, 'bsc_cn') and 'R$' not in bloco(h, 'bsc_cn'))
rk = [(1, 'A', 90.0), (2, 'A', 50.04), (3, 'B', 50.0), (4, 'B', 0.0), (5, 'A', 0.0)]
from vendas.desempenho_indicadores import posicao  # noqa: E402
t('mesma pontuação, mesma posição', [posicao(rk, c) for c in (1, 2, 3, 4, 5, 9)] == [(1, 1, 3), (2, 2, 3), (2, 1, 2), (4, 2, 2), (4, 3, 3), (0, 0, 0)],
  [posicao(rk, c) for c in (1, 2, 3, 4, 5, 9)])
sem_nada = gente('novo', 'Novo')
h = corpo(sem_nada)
t('sem meta nem venda: avisa, sem quebrar', 'sem meta nem venda' in bloco(h, 'bsc_cn').lower(), bloco(h, 'bsc_cn')[:600])

print('RANKING DO DIA')
r = {x['chave']: x for x in do_bloco(ana, 'ranking_dia')}
b_ana = bloco(h_ana, 'ranking_dia')
t('serviços e produtos', list(r) == ['servicos', 'produtos'])
t('serviços: Caio 70, Ana 50', [(x['pos'], x['id'], x['valor']) for x in r['servicos']['linhas']] == [(1, caio.pk, ''), (2, ana.pk, 'R$ 50,00')], r['servicos'])
t('produtos: só a Ana, 1.600 hoje', [(x['id'], x['valor']) for x in r['produtos']['linhas']] == [(ana.pk, 'R$ 1.600,00')], r['produtos'])
t('venda antiga não entra no dia', 'R$ 9.000,00' not in b_ana)
t('a linha da pessoa vem marcada', [x['eu'] for x in r['servicos']['linhas']] == [False, True] and 'vdx-eu' in b_ana)
t('posição na loja', (r['servicos']['pos_loja'], r['servicos']['de_loja']) == (1, 1), r['servicos'])
# 29/12/2026: "permitindo mostrar os valores dos outros (somente nessa visão)" — o Ranking do quadro principal,
# que em 02/01/2027 virou dois: serviços e produtos.
vis, resto = {}, h_ana
for k in ('servicos', 'produtos'):
    i_ = resto.index(f'id="vdv-ranking_{k}"')
    f_ = resto.index('</article>', i_)
    vis[k], resto = resto[i_:f_], resto[:i_] + resto[f_:]
t('o valor do colega só sai no Ranking de Serviços, não no de Produtos', 'R$ 50,00' in b_ana and 'R$ 70,00' in vis['servicos'] and 'R$ 70,00' not in vis['produtos'] and 'R$ 70,00' not in resto)
t('quem não vendeu é avisado e vê o ranking', 'Você ainda não entrou' in bloco(corpo(bia), 'ranking_dia') and 'Caio' in bloco(corpo(bia), 'ranking_dia') and 'R$ 50,00' not in bloco(corpo(bia), 'ranking_dia'))
muitos = [gente(f'x{i}', f'Xis{i}', sector=b) for i in range(8)]
for i, u in enumerate(muitos):
    vende(u, plano=100 + i * 10)
ind.tocar()
s = {x['chave']: x for x in ci._ranking(ana, HOJE)}['servicos']
t('os 5 primeiros e a pessoa depois', [x['pos'] for x in s['linhas']] == [1, 2, 3, 4, 5, 10] and s['linhas'][-1]['eu'] and s['total'] == 10, s)
s = {x['chave']: x for x in ci._ranking(muitos[-1], HOJE)}['servicos']
t('quem está entre os 5 aparece uma vez', [x['pos'] for x in s['linhas']] == [1, 2, 3, 4, 5] and s['linhas'][0]['eu'])
vende(muitos[0], plano=10)
ind.tocar()
todos = ci._do_dia(HOJE)['servicos']
t('empate: mesma posição, a seguinte pula', [p for p, _u, v in todos if round(v) == 110] == [7, 7] and todos[8][0] == 9, todos)
t('o nome do cliente não aparece no ranking', 'zz cliente' not in bloco(corpo(ana), 'ranking_dia').lower())

print('PROJEÇÃO DE COMISSÃO')


def cartao(h):
    i = h.find('id="vdComissao"')
    return h[i:h.find('</a>', i)] if i >= 0 else ''


h = cartao(corpo(ana))
t('projeção e garantido, no lugar do ticket médio', 'R$ 274,55' in h and 'R$ 126,11 já garantidos' in h and 'icket médio' not in corpo(ana), h)
t('abre o Simulador na lateral', 'data-gaveta-quadro' in h and '/simulator/' in corpo(ana)[corpo(ana).find('id="vdComissao"') - 400:][:900])
t('só a dela', not any(x in corpo(ana) for x in ('R$ 888,88', 'R$ 777,77', 'R$ 1.999,99')))
t('quem o Simulador não calculou', 'ainda não tem a sua' in cartao(corpo(caio)))
t('gerente vê a dele e o SUPERADMIN a soma da rede', 'R$ 1.999,99' in cartao(corpo(ger)) and 'R$ 3.163,42' in cartao(corpo(adm)) and '3 pessoas' in cartao(corpo(adm)), cartao(corpo(adm)))
cache.delete(tabela.DATASET_KEY)
with mock.patch.object(tabela, '_recalcular_em_segundo_plano') as rec:
    h = cartao(corpo(ana))
t('cálculo ainda não pronto: avisa e pede', 'sendo calculada' in h and rec.called)

print('NADA DERRUBA A TELA')
with mock.patch.object(tabela, '_recalcular_em_segundo_plano'), mock.patch.object(ab, 'logger'):
    for nome in ('_bsc', '_ranking', 'comissao', 'pilares', 'd1', 'novidades'):
        with mock.patch.object(ab, nome, side_effect=RuntimeError('zz')):
            r = cli(ana).get('/vendas/')
        t(f'{nome} falha: a tela abre com o resto', r.status_code == 200 and bool(bloco(r.content.decode())) and 'id="vdLista"' in r.content.decode())
with mock.patch.object(ab, 'montar', side_effect=RuntimeError('zz')), mock.patch('vendas.views.logger'):
    r = cli(ana).get('/vendas/')
t('a abertura inteira falha: a lista de vendas abre', r.status_code == 200 and 'id="vdLista"' in r.content.decode())

print(f'\n{ok} ok / {fail} falhas')
sys.exit(1 if fail else 0)
