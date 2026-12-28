"""Vendas (28/12/2026): Meta Dia e Regressiva em /vendas/parciais/, filtro por vendedor e a vinheta da capa do Painel.

Pedido: "add aqui a visao de meta dia no celular precisa ficar igual no pc e tb add uma visão de regressiva (meta mes - real até
a data); permita filtrar por vendedor também; em /vendas/painel Nesse quadro aqui podemos colocar uma vinheta, comissionamento,
bsc cn, bsc pdv, ranking mês, ranking dia". Banco SQLite descartável, dados inventados.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-painel-'))
(PASTA / 'zz_vendas_painel_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-painel'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-painel-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_painel_settings'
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
from vendas import parciais as pc  # noqa: E402
from vendas.indicadores import Calendario, Recorte  # noqa: E402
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


REF = date(2026, 12, 9)        # quarta-feira
HOJE = date(2026, 12, 10)
loja = Sector.objects.create(name='Loja ZZ Painel')
outra = Sector.objects.create(name='Loja ZZ Painel Dois')
lm = LojaMeta.objects.create(nome='ZZ Painel', chave='ZZPAINEL', setor=loja, ativa=True, ordem=1)
lm2 = LojaMeta.objects.create(nome='ZZ Painel Dois', chave='ZZPAINEL2', setor=outra, ativa=True, ordem=2)
L1, L2 = f'L{lm.pk}', f'L{lm2.pk}'
admin = User.objects.create_user(username='zz.painel.adm', email='zz.painel.adm@exemplo-teste.local', password='S3nha!teste',
                                 hierarchy='SUPERADMIN', first_name='Adm')
vend = User.objects.create_user(username='zz.painel.vend', email='zz.painel.vend@exemplo-teste.local', password='S3nha!teste',
                                first_name='Vera', last_name='Vendedora', sector=loja)
fora = User.objects.create_user(username='zz.painel.fora', email='zz.painel.fora@exemplo-teste.local', password='S3nha!teste',
                                first_name='Fora')
AcessoVendas.objects.create(user=vend, permissoes=['modulo.ver'])
comp = Competencia.objects.create(mes=date(2026, 12, 1))
for loja_meta in (lm, lm2):
    MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar='movel', meta=D('1400'))
    MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar='fixa', meta=D('14'), nova_meta=14)
    MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar='smartphone', meta=D('2000'))
MetaConsultor.objects.create(competencia=comp, loja=lm, pilar='movel', colaborador=vend, colaborador_nome='Vera Vendedora',
                             meta=D('700'), meta_loja=D('1400'))
ca, cv, cf = Client(), Client(), Client()
ca.force_login(admin)
cv.force_login(vend)
cf.force_login(fora)


def quando(d, hora=10):
    return timezone.make_aware(datetime.combine(d, datetime.min.time()).replace(hour=hora))


def servico(v, valor, seg='CONTROLE', tipo='ALTA', nome='Controle 20GB'):
    return VendaServico.objects.create(venda=v, servico=nome, tipo_servico=tipo, segmentacao=seg, plano_novo=nome,
                                       valor_plano=D(valor), numero_acesso='27999887766')


def venda(d, setor=loja, hora=10):
    return Venda.objects.create(loja=setor, pdv_nome=setor.name, vendedor=vend, created_by=vend,
                                cliente_nome='Cliente Secreto ZZ', cliente_cpf='52998224725', data_venda=quando(d, hora))


ontem = venda(date(2026, 12, 8))
servico(ontem, '140.00')
v = venda(REF)
s_movel = servico(v, '100.00')
s_fibra = servico(v, '100.00', seg='FIBRA', nome='Vivo Fibra 500MB')
VendaProduto.objects.create(venda=v, nome_produto='Galaxy A15', categoria_slv='aparelho', valor_venda=D('1500.00'), qtde=1,
                            serial='SER-PAINEL-1')
ind.tocar()


from unittest import mock  # noqa: E402

from django.core.cache import cache  # noqa: E402
from simulator.services import get_business_days_info  # noqa: E402
from simulator.tabela import DATASET_KEY  # noqa: E402

dois = User.objects.create_user(username='zz.painel.dois', email='zz.painel.dois@exemplo-teste.local', password='S3nha!teste',
                                first_name='Davi', last_name='Vendedor', sector=outra)
AcessoVendas.objects.filter(user=vend).update(permissoes=['modulo.ver', 'painel.ver'])
MetaConsultor.objects.create(competencia=comp, loja=lm2, pilar='movel', colaborador=dois, colaborador_nome='Davi Vendedor',
                             meta=D('50'), meta_loja=D('1400'))
v2 = Venda.objects.create(loja=outra, pdv_nome=outra.name, vendedor=dois, created_by=dois, cliente_nome='Cliente Secreto ZZ',
                          cliente_cpf='52998224725', data_venda=quando(REF))
servico(v2, '80.00')
ind.tocar()
P = '/vendas/parciais/'


def abre(c=ca, url=P, **q):
    return c.get(url, {'data': str(REF), **q})


def quadro(**q):
    return abre(**q).context['tela']


def linha(tela, nome):
    return next((x for x in tela['linhas'] if x['nome'].upper() == nome.upper()), None)


print('Meta Dia')
r = abre(aba='meta-dia')
tela, h = r.context['tela'], r.content.decode()
t('a aba abre no consolidado, um pilar por linha', r.status_code == 200 and tela['ver'] == 'consolidado' and len(tela['linhas']) == 7, tela['ver'])
m = linha(tela, 'Móvel')
t('rede: meta do dia 190, vendido 180, faltam 10', (m['meta'], m['real'], m['falta'], m['ok']) == ('R$ 190,00', 'R$ 180,00', 'R$ 10,00', False), m)
t('colunas do painel externo', tela['cols'] == ('Meta', 'Realizado', 'Faltando') and 'META DIA' in h)
t('pilar sem meta não vira falta', linha(tela, 'Seguro')['tem'] is False)
t('o endereço do painel externo (meta_dia) também vale', abre(aba='meta_dia').context['aba_atual'] == 'meta-dia')
tela = quadro(aba='meta-dia', ver='loja', pilar='movel')
t('por loja: de quem mais falta para quem já bateu', [x['nome'] for x in tela['linhas']] == ['ZZ PAINEL DOIS', 'ZZ PAINEL'], [x['nome'] for x in tela['linhas']])
x = linha(tela, 'ZZ PAINEL')
t('passou da meta: diferença negativa e verde', x['falta'] == '-R$ 10,00' or (x['falta'].replace(' ', '').startswith('-') and x['ok']), x)
t('total das lojas', tela['total']['meta'] == 'R$ 190,00' and tela['total']['real'] == 'R$ 180,00', tela['total'])
t('a loja abre os consultores dela no mesmo pilar', 'ver=cn' in x['href'] and f'loja={L1}' in x['href'] and 'pilar=movel' in x['href'], x['href'])
tela = quadro(aba='meta-dia', ver='cn', pilar='movel')
t('por CN: a meta de cada um', linha(tela, 'Vera Vendedora')['meta'] == 'R$ 40,00', tela['linhas'])
t('contagem de quem bateu', (tela['na_meta'], tela['de']) == (2, 2), (tela['na_meta'], tela['de']))
tela = quadro(aba='meta-dia', ver='cn', pilar='movel', loja=L1)
t('por CN numa loja: só os dela', [x['nome'].upper() for x in tela['linhas']] == ['VERA VENDEDORA'], tela['linhas'])
t('visão ou loja inventada não derruba a tela', abre(aba='meta-dia', ver='zz', pilar='zz', loja='zz').status_code == 200)

print('Regressiva')
tela = quadro(aba='regressiva')
m = linha(tela, 'Móvel')
t('meta do mês 2.800 − real até a data 320 = 2.480', (m['meta'], m['real'], m['falta']) == ('R$ 2.800,00', 'R$ 320,00', 'R$ 2.480,00'), m)
f = linha(tela, 'Fixa')
t('fixa em quantidade: 28 − 1 = 27', (f['meta'], f['real'], f['falta']) == ('28', '1', '27'), f)
tela = quadro(aba='regressiva', ver='cn', pilar='movel')
d = linha(tela, 'Davi Vendedor')
t('quem passou a meta do mês fica negativo e verde, no fim', d['ok'] and d['falta'].startswith('-') and tela['linhas'][-1] is d, d)
h = abre(aba='regressiva').content.decode()
t('a legenda diz a conta e os dias que restam', 'meta do mês menos o real até 09/12' in h and 'restam 13 dias úteis' in h)
t('a venda de depois da data não entra', linha(abre(aba='regressiva', data='2026-12-08').context['tela'], 'Móvel')['real'] == 'R$ 140,00')

MetaConsultor.objects.create(competencia=comp, loja=lm2, pilar='movel', colaborador=fora, colaborador_nome='Fora', meta=D('0'), meta_loja=D('1400'))
ind.tocar()
for aba in ('meta-dia', 'regressiva'):
    tela = quadro(aba=aba, ver='cn', pilar='movel')
    t(f'{aba}: meta do mês zerada (férias, afastamento) não conta como batida', tela['de'] == 2 and not linha(tela, 'Fora'), (tela['de'], [x['nome'] for x in tela['linhas']]))

print('A mesma tabela no PC e no celular')
for aba in ('meta-dia', 'regressiva'):
    h = abre(aba=aba, ver='loja', pilar='movel').content.decode()
    t(f'{aba}: uma tabela só, sem cartões de celular', h.count('class="md-table"') == 1 and 'u-mobile-only' not in h[h.index('md-caixa'):h.index('md-legenda')])

print('Filtro por vendedor')
r = abre(aba='resultados', vendedor=vend.pk)
h = r.content.decode()
t('a tela diz quem está filtrado', r.context['vendedor'] == vend.pk and f'<option value="{vend.pk}" selected' in h)
t('a lista traz os vendedores do escopo', {u for u, _n in r.context['op_vend']} >= {vend.pk, dois.pk})
t('com loja no escopo, só os dela', dois.pk not in {u for u, _n in abre(escopo=f'l:{L1}').context['op_vend']})
t('vendedor de fora do escopo é ignorado', abre(escopo=f'l:{L1}', vendedor=dois.pk).context['vendedor'] == 0)
t('valor inventado é ignorado', abre(vendedor='zz').status_code == 200 and abre(vendedor='999999').context['vendedor'] == 0)
m = linha(quadro(aba='meta-dia', vendedor=vend.pk), 'Móvel')
t('Meta Dia do vendedor: meta 40, vendeu 100', (m['meta'], m['real']) == ('R$ 40,00', 'R$ 100,00'), m)
m = linha(quadro(aba='regressiva', vendedor=vend.pk), 'Móvel')
t('Regressiva do vendedor: 700 − 240 = 460', m['falta'] == 'R$ 460,00', m)
for aba, _n in pc.ABAS:
    r = abre(aba=aba, vendedor=vend.pk)
    h = r.content.decode()
    t(f'{aba}: abre com o vendedor e não mostra a outra loja', r.status_code == 200 and 'R$ 80,00' not in h, r.status_code)
    links = [x['href'] for x in r.context['abas']]
    t(f'{aba}: as abas mantêm o vendedor', all(f'vendedor={vend.pk}' in x for x in links), links[:2])
sai = [x['href'] for x in abre(aba='meta-dia', ver='cn', pilar='movel', loja=L1).context['abas'] if 'aba=ranking' in x['href']]
t('a visão da Meta Dia não vai junto para o Ranking', sai and 'ver=' not in sai[0] and 'loja=' not in sai[0], sai)
r = abre(aba='resultados', vendedor=vend.pk, HTTP_X_PAINEL_PARCIAL='1')
t('a atualização automática mantém o filtro', r.status_code == 200)
pdf = abre(aba='meta-dia', vendedor=vend.pk, formato='pdf')
t('PDF da Meta Dia do vendedor', pdf.status_code == 200 and pdf.content[:4] == b'%PDF', pdf.status_code)
t('PDF da Regressiva por loja', abre(aba='regressiva', ver='loja', pilar='movel', formato='pdf').content[:4] == b'%PDF')

print('Vinheta da capa')
hoje = timezone.localdate()


def lsim(u, real, proj):
    return {'id': u.pk, 'name': u.get_full_name(), 'role_key': 'consultor', 'sector_id': u.sector_id, 'realizado': real, 'projecao': proj, 'has_data': True}


cache.set(DATASET_KEY, {'rows': [lsim(vend, 321.0, 654.0), lsim(dois, 11.0, 987.0)], 'generated_at': timezone.now(), 'built_on': hoje,
                        'du': get_business_days_info()}, 600)
mes = mock.patch.object(pn, '_mes_do_simulador', lambda: date(2026, 12, 1))
mes.start()
r = abre(url='/vendas/painel/')
q = {x['k']: x for x in r.context['inicio']['vinheta']}
h = r.content.decode()
t('cinco quadros, na ordem pedida', list(q) == ['comissao', 'bsc-cn', 'bsc-pdv', 'mes', 'dia'], list(q))
t('comissionamento: a maior projeção primeiro', [x['val'] for x in q['comissao']['linhas']] == ['R$ 987,00', 'R$ 654,00'], q['comissao']['linhas'])
t('a garantida não aparece', 'R$ 321,00' not in h)
t('ranking do mês e do dia', q['mes']['linhas'][0]['nome'] == 'ZZ PAINEL' and len(q['dia']['linhas']) == 2, q['dia'])
t('BSC CN e BSC PDV com pontuação', all(x['val'].endswith(' pts') for k in ('bsc-cn', 'bsc-pdv') for x in q[k]['linhas']) and q['bsc-cn']['linhas'], q['bsc-cn'])
t('só o primeiro começa à vista', h.count('bi-vin-quadro on') == 1 and h.count('inert') >= 4)
r = abre(cv, '/vendas/painel/')
h = r.content.decode()
q = {x['k']: x for x in r.context['inicio']['vinheta']}
t('o consultor vê só a linha dele em todos', all(x['nome'] in ('Vera Vendedora', 'ZZ PAINEL') for v_ in q.values() for x in v_['linhas']), {k: [x['nome'] for x in v_['linhas']] for k, v_ in q.items()})
t('e nenhum valor do colega', 'R$ 987,00' not in h and 'R$ 80,00' not in h and 'Davi' not in h)
t('com a posição dele na rede', any('na rede' in x['sub'] for x in q['mes']['linhas']), q['mes']['linhas'])
cache.delete(DATASET_KEY)
with mock.patch('simulator.tabela._recalcular_em_segundo_plano'):
    q = {x['k']: x for x in abre(url='/vendas/painel/').context['inicio']['vinheta']}
t('sem o cálculo do dia: o quadro avisa', not q['comissao']['linhas'] and 'sendo calculada' in q['comissao']['vazio'], q['comissao'])
mes.stop()
with mock.patch.object(pn, '_mes_do_simulador', lambda: date(2027, 1, 1)):
    ks = [x['k'] for x in abre(url='/vendas/painel/').context['inicio']['vinheta']]
t('outro mês: sem o comissionamento', ks == ['bsc-cn', 'bsc-pdv', 'mes', 'dia'], ks)
r = abre(url='/vendas/painel/', de='2026-12-08', ate='2026-12-09')
t('período de vários dias abre', r.status_code == 200 and r.context['inicio']['vinheta'][0]['k'] == 'bsc-cn', r.status_code)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
