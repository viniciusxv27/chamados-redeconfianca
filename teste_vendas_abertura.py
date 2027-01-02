"""Abertura de /vendas/ (29/12/2026): "Abaixo na hierarquia", layout por nível, D-1, oportunidades por tipo e delta.

Pedido: filtrar quem está abaixo; o gerente organiza a tela do consultor, o coordenador a dos gerentes e consultores com
prioridade maior, e o ADM acima dele; serviços e produtos por tipo com oportunidades; pior pilar; vendas do D-1.
Banco descartável, dados fictícios; nada sai.
"""
import json
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-abre-'))
(PASTA / 'zz_vendas_abre_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-abre'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-abre-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_abre_settings'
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
from vendas import vinheta as viv  # noqa: E402
from datetime import timedelta  # noqa: E402
from unittest import mock  # noqa: E402

from django.core.cache import cache  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from quadro_hc.models import Carteira  # noqa: E402
from simulator import tabela  # noqa: E402
from simulator.services import get_business_days_info  # noqa: E402
from vendas import layout_inicio as lay  # noqa: E402
from vendas.models import AcessoVendas, LayoutInicio, Venda, VendaProduto, VendaServico, VerificacaoD1  # noqa: E402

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


v_ana = vende(ana, 'ZZANA', aparelho=1000)
v_bia = vende(bia, 'ZZBIA', plano=50, delta=10)
v_caio = vende(caio, 'ZZCAIO', plano=70, delta=0)
v_dora = vende(dora, 'ZZDORA', plano=90)
v_ger = vende(ger, 'ZZGIL', aparelho=300)
ontem = {u: vende(u, f'ZZONTEM{u.first_name}', dias=(HOJE - pn.Ctx(HOJE, ind.Recorte(), hoje=HOJE).d1).days, plano=40) for u in (ana, caio, dora)}
ind.tocar()
NOMES = ('ZZANA', 'ZZBIA', 'ZZCAIO', 'ZZDORA', 'ZZGIL')


def pagina(u, **q):
    return cli(u).get('/vendas/', q)


def lista(u, **q):
    h = pagina(u, **q).content.decode()
    h = h[h.find('id="vdLista"'):]
    return {n for n in NOMES if n in h}


print('QUEM VÊ O QUÊ')
t('consultor: só as dele, sem o filtro', lista(ana) == {'ZZANA'} and 'id="vdEquipe"' not in pagina(ana).content.decode())
t('gerente abre com a loja inteira', lista(ger) == {'ZZANA', 'ZZBIA', 'ZZGIL'}, lista(ger))
t('coordenador abre com a carteira, sem a loja de fora', lista(coord) == {'ZZANA', 'ZZBIA', 'ZZCAIO', 'ZZGIL'}, lista(coord))
t('SUPERADMIN vê a rede, sem o filtro da equipe', lista(adm) == set(NOMES) and pagina(adm).context['equipe_opcoes'] is None)
t('gerente abre a venda do consultor dele', cli(ger).get(f'/vendas/{v_ana.pk}/').status_code == 200)
t('e não abre a de outra loja', cli(ger).get(f'/vendas/{v_caio.pk}/').status_code in (302, 403, 404))
t('ver não é editar', cli(ger).get(f'/vendas/{v_ana.pk}/editar/').status_code in (302, 403, 404))

print('ABAIXO NA HIERARQUIA')
o = {g['rotulo']: g['itens'] for g in pagina(coord).context['equipe_opcoes']}
t('coordenador escolhe loja, gerente ou consultor', len(o['Lojas']) == 2 and [i[0] for i in o['Gerentes (a equipe de cada um)']] == [f'g{ger2.pk}', f'g{ger.pk}'], o)
t('ninguém de fora na lista', not any('Dora' in i[1] for g in o.values() for i in g) and any('Caio' in i[1] for g in o.values() for i in g))
t('uma loja', lista(coord, equipe=f'l{b.pk}') == {'ZZCAIO'})
t('a equipe de um gerente', lista(coord, equipe=f'g{ger.pk}') == {'ZZANA', 'ZZBIA', 'ZZGIL'})
t('um consultor', lista(coord, equipe=f'c{bia.pk}') == {'ZZBIA'} and lista(ger, equipe=f'c{bia.pk}') == {'ZZBIA'})
t('só as minhas', lista(ger, equipe='minhas') == {'ZZGIL'} and lista(coord, equipe='minhas') == set())
t('fora da equipe não vale: volta para o todo dele', lista(ger, equipe=f'l{b.pk}') == lista(ger) == lista(ger, equipe=f'c{caio.pk}')
  and lista(coord, equipe=f'c{dora.pk}') == lista(coord) == lista(coord, equipe='x;drop'))
t('consultor não ganha nada pela URL', lista(ana, equipe=f'l{a.pk}') == {'ZZANA'} == lista(ana, equipe=f'c{bia.pk}'))
r = pagina(coord, equipe=f'l{b.pk}').context['abertura']
t('os cartões seguem o filtro', r['titulo'] == 'Loja Gama' and next(x['d'] for x in r['blocos'] if x['id'] == 'servicos')['receita'] == 110, r['titulo'])

print('CARTÃO DO DELTA')
t('abre só as vendas com delta', lista(coord, delta='1') == {'ZZBIA'}, lista(coord, delta='1'))

print('D-1')
d1 = lambda u, **q: next(x['d'] for x in pagina(u, **q).context['abertura']['blocos'] if x['id'] == 'd1')  # noqa: E731
t('as vendas do dia anterior, cada um no recorte', [d1(u)['n'] for u in (ana, bia, ger, coord, adm)] == [1, 0, 1, 2, 3], [d1(u)['n'] for u in (ana, bia, ger, coord, adm)])
t('sem conferência ainda: pendente', d1(ana)['linhas'][0]['rot'] == 'Pendente')
ap_ = VendaProduto.objects.create(venda=ontem[ana], nome_produto='ZZ capa', categoria_slv='essencial', valor_venda=10, qtde=1)
VerificacaoD1.objects.create(venda=ontem[ana], status='CONFORME', parte='SERVICOS')
l_ = d1(ana)['linhas'][0]
t('serviço e produto na mesma venda: uma situação para cada, e a venda segue pendente', l_['rot'] == 'Pendente' and [(x['nome'], x['rot']) for x in l_['partes']] == [('Serviços', 'Conforme'), ('Produtos', 'Pendente')]
  and d1(ana)['n'] == 1 and 'vdi-d1-partes' in pagina(ana).content.decode(), l_)
VerificacaoD1.objects.create(venda=ontem[ana], status='DIVERGENTE', parte='PRODUTOS')
t('conferida: a situação da venda', d1(ana)['linhas'][0]['rot'] == 'Divergente' and d1(ana)['divergentes'] == 1 and d1(coord)['linhas'][0]['rot'] == 'Divergente')
ap_.delete()
VerificacaoD1.objects.filter(venda=ontem[ana]).delete()
t('segue o filtro da equipe', d1(coord, equipe=f'l{b.pk}')['n'] == 1)

print('PILARES: TIPOS E OPORTUNIDADES')
r = pagina(ger).context['abertura']
cena = {x['p']: x for i in ('servicos', 'produtos') for x in next(k['d'] for k in r['blocos'] if k['id'] == i)['cartoes']}
t('os sete pilares', list(cena) == ['movel', 'fixa', 'seguros', 'sva', 'smartphone', 'eletronicos', 'essenciais'], list(cena))
t('os tipos pedidos', [x['rot'] for x in cena['fixa']['tipos']] == ['Alta Banda Larga', 'Portabilidade Fixa', 'Alta TV', 'Alta Fixo', 'Upgrade Fixa', 'Banda Larga B2B']
  and [x['rot'] for x in cena['movel']['tipos']][:2] == ['Pós', 'Controle'] and [x['rot'] for x in cena['seguros']['tipos']] == ['Seguro residencial', 'Seguro celular']
  and [x['rot'] for x in cena['essenciais']['tipos']] == ['Película', 'Outros'])
t('o tipo soma o pilar', round(sum(x['_real'] for x in cena['movel']['tipos'] if x['conta']), 2) == round(cena['movel']['_c']['real'], 2))
t('quem levou aparelho e não levou película é oportunidade', any('sem película' in x['forte'] for x in cena['essenciais']['oportunidades'])
  and {x['nome'] for x in cena['essenciais']['clientes']} == {'Zzana', 'Zzgil'}, cena['essenciais']['clientes'])
h = pagina(ger).content.decode()
t('o pior pilar é o mais longe da meta e abre o desafio', next(x['d'] for x in r['blocos'] if x['id'] == 'pior_pilar')['c']['p'] == 'essenciais' and 'Desafio de' in h)
t('saíram os cartões antigos', not any(x in h for x in ('Produtos mais vendidos', 'Serviços por tipo', 'pilares no ritmo da meta', 'Dias úteis<', 'onge da meta', 'Vendidos no mês', 'icket médio')))
with mock.patch('vendas.ofertas.argumentos', return_value={'essenciais': [{'id': 1, 'titulo': 'Capa ZZ', 'trechos': ['Protege contra quedas de até um metro']}]}):
    h = pagina(ger).content.decode()
t('argumento publicado sai como está; sem matéria, diz que não há', 'Protege contra quedas de até um metro' in h and 'ainda não publicou argumentos' in h)

print('QUADRO PRINCIPAL')
from communications.models import Communication, CommunicationRead  # noqa: E402

c1 = Communication.objects.create(title='ZZ para todos', message='x', sender=adm, send_to_all=True)
c2 = Communication.objects.create(title='ZZ da Ana', message='x', sender=adm)
c2.recipients.add(ana)
c3 = Communication.objects.create(title='ZZ vencido', message='x', sender=adm, send_to_all=True, active_until=timezone.now() - timedelta(hours=1))
CommunicationRead.objects.create(communication=c1, user=ana, status='ESTOU_CIENTE')
vin = lambda u, **q: {x['k']: x for x in pagina(u, **q).context['abertura']['vinheta']}  # noqa: E731
from acompanhamento_fibras.models import ConfiguracaoAcompanhamento  # noqa: E402
from acompanhamento_fibras.permissoes import limpar_cache  # noqa: E402

t('sem o acompanhamento liberado, só o ADM tem o detalhado de fibra', 'fibra' not in vin(coord) and 'fibra' not in vin(ger) and 'fibra' in vin(adm))
ConfiguracaoAcompanhamento.objects.create(liberado_gerentes=True)
limpar_cache()
r = pagina(coord)
h, a_ = r.content.decode(), r.context['abertura']
ks = [x['k'] for x in a_['vinheta']]
t('as doze visões, na ordem do pedido', ks == ['bsc_pdv', 'bsc_coord', 'bsc_cn', 'ofertas', 'comunicados', 'ranking_servicos', 'ranking_produtos', 'zerados', 'comissao', 'evolutivo', 'crescimento', 'fibra'], ks)
t('o nome de todas embaixo, para travar', all(f'data-vdv-nome="{k}"' in h for k in ks) and h.count('aria-pressed="false" title="Travar em') == 12 and 'id="vdvSolta" hidden' in h)
t('só a primeira começa à vista', h.count('class="vdv-q on"') == 1 and h.count('" inert>') >= 11)
q = vin(ana)
t('comunicados: os dela no ar, com o não lido marcado', [(x['titulo'], x['novo']) for x in q['comunicados']['d']['itens']] == [('ZZ da Ana', True), ('ZZ para todos', False)], q['comunicados'])
t('e o de outra pessoa não aparece', [x['titulo'] for x in vin(bia)['comunicados']['d']['itens']] == ['ZZ para todos'])
rk, rs = q['ranking_produtos']['d'], q['ranking_servicos']['d']
t('ranking do consultor: os primeiros da rede e ele, com o valor de todos', rk['nivel'] == 'cn' and rk['primeiros'] == 5 and all(x['val'] for x in rk['linhas'])
  and sum(x['eu'] for x in rk['linhas']) == 1, rk)
eu_ = [next(x for x in r['linhas'] if x['eu']) for r in (rs, rk)]
t('o de serviços só conta serviço e o de produtos só produto', [x['val'] for x in eu_] == ['R$ 40,00', 'R$ 1.000,00'] and (rs['parte'], rk['parte']) == ('servicos', 'produtos'), eu_)
t('cada ranking tem a sua ordem', all([x['pos'] for x in r['linhas']] == sorted(x['pos'] for x in r['linhas']) for r in (rs, rk)) and rs['linhas'] != rk['linhas'], (rs, rk))
t('os dois nomes no carrossel, e não há mais o de vendas', 'Ranking de Serviços' in h and 'Ranking de Produtos' in h and 'Ranking de vendas' not in h and 'data-vdv-nome="ranking"' not in h)
outros = [gente(f'top{i}', f'Top{i}', sector=c) for i in range(5)]
mais = [vende(u, f'ZZTOP{i}', aparelho=5000 - i) for i, u in enumerate(outros)]
ind.tocar()
rk, rs = vin(ana)['ranking_produtos']['d'], vin(ana)['ranking_servicos']['d']
t('consultor fora dos cinco: Top 5 e ele, com o lugar dele', [x['pos'] for x in rk['linhas']] == [1, 2, 3, 4, 5, 6] and [x['eu'] for x in rk['linhas']] == [False] * 5 + [True] and rk['linhas'][0]['val'] == 'R$ 5.000,00', rk)
t('quem só vendeu aparelho não entra no de serviços', all('Top' not in x['nome'] for x in rs['linhas']), rs)
h_ = pagina(ana).content.decode()
t('a linha dele vem separada', 'class="eu fora"' in h_ and 'os 5 primeiros de' in h_)
novata = gente('nova', 'Nova', sector=a)
rk = vin(novata)['ranking_produtos']['d']['linhas']
t('quem ainda não vendeu aparece sem lugar', len(rk) == 6 and (rk[-1]['eu'], rk[-1]['pos'], rk[-1]['val'], rk[-1]['nome']) == (True, 0, 'R$ 0,00', 'Nova Teste'), rk[-1])
Venda.objects.filter(pk__in=[v.pk for v in mais]).delete()
AcessoVendas.objects.filter(user__in=[*outros, novata]).delete()
User.objects.filter(pk__in=[u.pk for u in (*outros, novata)]).delete()
ind.tocar()
rk = vin(ger)['ranking_servicos']['d']
t('ranking do gerente: as lojas da rede, com a dele marcada', rk['nivel'] == 'loja' and {x['nome'] for x in rk['linhas']} == {'Zeta', 'Gama', 'Fora'} and [x['nome'] for x in rk['linhas'] if x['eu']] == ['Zeta']
  and all(x['val'] for x in rk['linhas']) and '(sua loja)' in pagina(ger).content.decode(), rk)
with mock.patch.object(viv, 'LINHAS', 2):
    vende(caio, 'ZZR1', aparelho=9000), vende(dora, 'ZZR2', aparelho=8000)
    ind.tocar()
    rk = vin(ger)['ranking_produtos']['d']
    t('a loja dele entra no fim quando não está entre as primeiras', [(x['nome'], x['pos'], x['eu']) for x in rk['linhas']] == [('Gama', 1, False), ('Zeta', 3, True)] and rk['primeiros'] == 1, rk)
Venda.objects.filter(cliente_nome__in=('ZZR1', 'ZZR2')).delete()
ind.tocar()
rk = vin(coord)['ranking_servicos']['d']
t('ranking do coordenador: as lojas dele, com a posição na rede', rk['nivel'] == 'loja' and [x['nome'] for x in rk['linhas']] == ['Gama', 'Zeta'] and rk['de'] == 3, rk)
t('ranking do SUPERADMIN: as lojas da rede que venderam em cada parte', [len(vin(adm)[k]['d']['linhas']) for k in ('ranking_servicos', 'ranking_produtos')] == [3, 1])


def da_pagina(rec, ver):
    """{nome: [dias zerados por pilar]} da página Zerados do Painel ('Sem vendas' = todos os dias)."""
    ctx = pn.Ctx(HOJE, rec, ver=ver, hoje=HOJE)
    n = len(pn.dias_dos_zerados(ctx))
    return {li['cels'][0]['v'].upper(): [n if x['v'] == 'Sem vendas' else int(x['v']) for x in li['cels'][1:8]] for li in pn.p_zerados(ctx, 'dias')[0]['linhas']}


gz = lambda z: {x['nome'].upper(): [c['n'] for c in x['cels']] for x in z['linhas']}  # noqa: E731
z = vin(adm)['zerados']['d']
t('dias zerados da rede: as lojas com meta, com os números da página Zerados', z['nivel'] == 'loja' and len(z['linhas']) == 3 and gz(z) == da_pagina(ind.Recorte(), 'loja'), (z, da_pagina(ind.Recorte(), 'loja')))
t('primeiro quem tem mais dias zerados', [x['total'] for x in z['linhas']] == sorted((x['total'] for x in z['linhas']), reverse=True) and all(x['total'] == sum(c['n'] for c in x['cels']) for x in z['linhas']))
t('a média é de todas as lojas', z['pilares'][0]['media'] == pn.num(sum(x['cels'][0]['n'] for x in z['linhas']) / 3, 1), z['pilares'][0])
sem_meta = gente('semmeta', 'Semeta', sector=a)
z, h_ = vin(ger)['zerados']['d'], pagina(ger).content.decode()
t('gerente: os consultores dele com meta', z['nivel'] == 'cn' and {x['nome'] for x in z['linhas']} == {'Ana Teste', 'Bia Teste'} and 'Média por consultor' in h_ and 'zerados/?ver=cn' in h_, z)
AcessoVendas.objects.filter(user=sem_meta).delete()
sem_meta.delete()
z, h_ = vin(ana)['zerados']['d'], pagina(ana).content.decode()
dp = da_pagina(ind.Recorte(cn=ana.pk), 'cn')['ANA TESTE']
t('consultor: só ele, pilar a pilar', z['pessoa'] and len(z['linhas']) == 7 and sorted(x['n'] for x in z['linhas']) == sorted(dp) and 'sem venda em nenhum pilar' in h_ and 'BIA' not in str(z).upper(), (z, dp))
t('e há quantos dias não vende', next(x for x in z['linhas'] if x['nome'] == 'Smartphones')['sub'] == 'vendeu no último dia' and next(x for x in z['linhas'] if x['nome'] == 'SVA')['sub'] == 'há mais de 60 dias sem vender', z['linhas'])
with mock.patch.object(ind, 'LOJAS_SEM_FIBRA', {'ZETA'}):
    ind.tocar()
    z = vin(adm)['zerados']['d']
    fx = {x['nome']: x['cels'][1]['n'] for x in z['linhas']}
    t('loja sem fibra: a Fixa não conta como zerada', fx['Zeta'] is None and fx['Gama'] is not None, fx)
ind.tocar()
e_ = vin(ger)['evolutivo']['d']
t('evolutivo: 30 dias, e o dia abre as vendas dele', len(e_['dias']) == 30 and e_['dias'][-1]['dia'] == HOJE and e_['n_hoje'] == 3 and f'date_from={HOJE}&amp;date_to={HOJE}' in h.replace('&date_to', '&amp;date_to'), (len(e_['dias']), e_['n_hoje']))
fl = {x['k']: x for x in e_['filtros']}
t('evolutivo filtra serviços e produtos', list(fl) == ['', 'servicos', 'produtos'] and (fl['servicos']['hoje'], fl['produtos']['hoje'], fl['']['hoje']) == (50, 1300, 1350) and (fl['servicos']['n_hoje'], fl['produtos']['n_hoje']) == (1, 2), fl)
u_ = e_['dias'][-1]
t('cada dia leva as duas partes e a dica de cada uma', (u_['vs'], u_['vp']) == (50, 1300) and 'R$ 50,00 de serviços em 1 venda' in u_['dica_s'] and 'R$ 1.300,00 de produtos em 2 vendas' in u_['dica_p'], u_)
hg = pagina(ger).content.decode()
t('os três botões e os números de cada escolha na tela', all(f'data-evo="{k}"' in hg and f'data-evo-nums="{k}"' in hg for k in fl) and 'pilar=servicos&' in hg)
t('o dia filtrado abre só as vendas com serviço, ou só com produto', 'ZZBIA' in lista(ger, pilar='servicos') and 'ZZANA' not in lista(ger, pilar='servicos', date_from=HOJE) and 'ZZBIA' not in lista(ger, pilar='produtos') and 'ZZANA' in lista(ger, pilar='produtos'))
t('evolutivo segue a equipe escolhida', vin(coord, equipe=f'l{b.pk}')['evolutivo']['d']['n_hoje'] == 1 and f'?equipe=l{b.pk}&' in pagina(coord, equipe=f'l{b.pk}').content.decode())
AN = ind.um_ano_antes(HOJE)
velha = vende(ana, 'ZZANOPASSADO', dias=(HOJE - AN).days, aparelho=500)
pas = pn.Ctx(HOJE, ind.Recorte(), hoje=HOJE).ant
passada = vende(ana, 'ZZMESPASSADO', dias=(HOJE - pas).days, aparelho=2000)
ind.tocar()
r = pagina(ana)
g = r.context['abertura']['quadros']['crescimento']
sm = next(x for x in g['linhas'] if x['p'] == 'smartphone')
t('crescimento: mês contra mês e ano contra ano, até o mesmo dia', (sm['mxm']['txt'], sm['mxm']['cai'], sm['mxm']['antes']) == ('-50%', True, 'R$ 2.000,00') and (sm['axa']['txt'], sm['axa']['sobe'], sm['axa']['antes']) == ('+100%', True, 'R$ 500,00'), sm)
pt = {x['k']: x for x in g['partes']}
t('crescimento separado em serviços e produtos', (pt['produtos']['mxm']['txt'], pt['produtos']['axa']['txt'], pt['produtos']['real']) == ('-50%', '+100%', 'R$ 1.000,00') and pt['servicos']['real'] == 'R$ 40,00'
  and [x['p'] for x in pt['produtos']['linhas']] == ['smartphone'] and 'id="vdCresce-servicos"' in r.content.decode() and 'id="vdCresce-produtos"' in r.content.decode(), pt)
sc = next(x for i in r.context['abertura']['blocos'] if i['id'] == 'produtos' for x in i['d']['cartoes'] if x['p'] == 'smartphone')
t('e no que abre de cada pilar', sc['mxm']['cai'] and sc['axa']['sobe'] and sc['axa']['antes'] == 'R$ 500,00' and r.content.decode().count('Ano contra ano') >= 7, (sc['mxm'], sc['axa']))
t('nos tipos também', all('ano' in y for x in cena.values() for y in x['tipos']))
Venda.objects.filter(pk__in=(velha.pk, passada.pk)).delete()
ind.tocar()
for u, bloco, quem in ((ana, 'bsc_cn', 'consultor'), (ger, 'bsc_pdv', 'gerente'), (coord, 'bsc_coord', 'coordenador'), (adm, 'bsc_pdv', 'SUPERADMIN')):
    r = pagina(u)
    x = r.context['abertura']['quadros']['bsc']
    t(f'posição no BSC do {quem} leva ao bloco', x['bloco'] == bloco and x['pos'] >= 1 and f'href="#vdi-{bloco}" data-ir-bloco' in r.content.decode() and f'id="vdi-{bloco}"' in r.content.decode(), x)
x = pagina(ger).context['abertura']['quadros']
t('receita por pilar soma o total', len(x['pilares']) == 7 and round(sum(y['valor'] for y in x['pilares']), 2) == round(x['total'], 2) and x['total'] > 0)

from fibras.models import Fibra  # noqa: E402


def fibra(n, pdv, vendedor, status, **k):
    return Fibra.objects.create(numero_da_venda=n, pdv=pdv, vendedor=vendedor, status=status, cliente=f'ZZF{n}', data_da_venda=k.pop('dia', HOJE), **k)


fibra(1, 'ZETA', 'ANA TESTE', 'instalado', data_agendamento=HOJE)
fibra(2, 'ZETA', 'BIA TESTE', 'agendado', data_agendamento=HOJE)
fibra(3, 'Loja Gama', 'CAIO TESTE', 'cancelado')
fibra(4, 'FORA', 'DORA TESTE', 'problema', data_agendamento=HOJE + timedelta(days=1))
fibra(5, 'ZETA', 'ANA TESTE', 'agendado', dia=MES - timedelta(days=70), data_agendamento=HOJE)
fb = vin(adm)['fibra']['d']
t('fibra: as quantidades do Acompanhamento de Fibras', fb['total'] == 4 and {x['k']: x['n'] for x in fb['grupos']} == {'instalado': 1, 'andamento': 1, 'problema': 1, 'cancelado': 1} and sum(x['n'] for x in fb['situacoes']) == 4, fb)
t('por loja: vendidas, instaladas e em andamento', fb['nivel'] == 'loja' and (fb['linhas'][0]['nome'], fb['linhas'][0]['n'], fb['linhas'][0]['inst'], fb['linhas'][0]['aberto']) == ('Zeta', 2, 1, 1) and '?loja=ZETA' in fb['linhas'][0]['url'], fb['linhas'])
t('instalações de hoje e de amanhã, de qualquer mês de venda', [(x['n'], x['feitas'], x['faltam']) for x in fb['dias']] == [(3, 1, 2), (1, 0, 1)], fb['dias'])
fg = vin(ger)['fibra']['d']
t('gerente: a loja dele, por consultor, e o link já na loja', fg['total'] == 2 and fg['nivel'] == 'cn' and {x['nome'] for x in fg['linhas']} == {'Ana Teste', 'Bia Teste'} and 'loja=ZETA' in fg['url'], fg)
t('coordenador: a carteira; com a loja escolhida, só ela', vin(coord)['fibra']['d']['total'] == 3 and vin(coord, equipe=f'l{b.pk}')['fibra']['d']['total'] == 1)
User.objects.filter(pk=ana.pk).update(job_title='CONSULTOR DE VENDAS')
ana = User.objects.get(pk=ana.pk)
t('consultor: só as dele', vin(ana)['fibra']['d']['total'] == 1 and vin(ana)['fibra']['d']['linhas'] == [])
r = cli(ger).get(fg['url'])
t('o link abre o Acompanhamento com a mesma quantidade', r.status_code == 200 and 'ZZF1' in r.content.decode() and 'ZZF3' not in r.content.decode())
h_ = pagina(ger).content.decode()
t('e a visão leva até lá', 'Abrir o acompanhamento' in h_ and '/acompanhamento-fibras/' in h_ and 'instalações marcadas' in h_)
with mock.patch('vendas.ofertas.por_pilar', return_value={'movel': [{'id': 1, 'titulo': 'Oferta A', 'resumo': '', 'ate': None}, {'id': 2, 'titulo': 'Oferta B', 'resumo': '', 'ate': None}], 'fixa': [{'id': 1, 'titulo': 'Oferta A', 'resumo': '', 'ate': None}]}):
    x = [(y['id'], y['pilar']) for y in vin(ger)['ofertas']['d']['itens']]
t('ofertas do dia sem repetir', x == [(1, 'Móvel'), (2, 'Móvel')], x)

print('OFERTAS DA FIXA, BSC E COMISSÃO')
from vendas import ofertas as of  # noqa: E402
t('nomes do cadastro viram a mesma oferta', {of.oferta_da_fixa(n) for n in ('Vivo Total 500 Mbps (Total essencial)', 'Vivo Total Essencial 500 MEGA 80GB', 'Vivo Total Essencial 500Mbps (oferta)')} == {'Vivo Total 500 Mbps'}
  and of.oferta_da_fixa('Fibra Avulsa - 500MB') == of.oferta_da_fixa('Internet Fibra 500 Mbps (1P)') == 'Internet Fibra 500 Mbps' and of.oferta_da_fixa('Vivo Total V 2 GIGA') == 'Vivo Total 2 Giga'
  and of.oferta_da_fixa('(Oferta) Vivo Play Avancado - IPTV (1P)', True) == 'Vivo Play Avancado - IPTV' and of.oferta_da_fixa('Internet 700 Mbps Empresas Nacional (1P)') == 'Internet Fibra Empresas 700 Mbps')


def fixa(u, plano, dias=0, tipo='ALTA'):
    v = Venda.objects.create(loja=u.sector, pdv_nome=u.sector.name, vendedor=u, created_by=u, cliente_nome='ZZFIXA', data_venda=timezone.now() - timedelta(days=dias))
    VendaServico.objects.create(venda=v, servico=plano, tipo_servico=tipo, segmentacao='FIBRA', plano_novo=plano, valor_plano=D(100))


materia = {'id': 9, 'titulo': 'Vivo Total V 2 GIGA', 'resumo': '', 'ate': None, 'ordem': 0}
with mock.patch('vendas.ofertas._ler', side_effect=lambda ref: {**{p: [] for p in of.PILAR}, 'fixa': [materia], 'movel': [materia]}):
    cache.delete(of._chave(HOJE))
    t('Fixa sem venda no período: ficam as matérias', of.por_pilar(HOJE)['fixa'] == [materia])
    for n, plano in ((2, 'Vivo Total 500 Mbps (Total essencial)'), (1, 'Vivo Total Essencial 500 MEGA 80GB'), (2, 'Vivo Total 700 Mbps (Oferta)')):
        for _i in range(n):
            fixa(dora, plano)
    fixa(dora, 'Vivo Total 900 Mbps', dias=40)
    fixa(dora, 'Vivo Total 800 Mbps', tipo='TROCA_PLANO')
    ind.tocar()
    cache.delete(of._chave(HOJE))
    x = of.por_pilar(HOJE)
    t('Fixa: as mais vendidas da rede em 30 dias, sem upgrade nem a matéria', [(o['titulo'], o['n'], o['id']) for o in x['fixa']] == [('Vivo Total 500 Mbps', 3, None), ('Vivo Total 700 Mbps', 2, None)] and x['movel'] == [materia], x['fixa'])
    r = pagina(ger)
    h_ = r.content.decode()
    itens = next(v['d'] for v in r.context['abertura']['vinheta'] if v['k'] == 'ofertas')['itens']
    t('na tela: um quadro só no Ofertas do dia, e a lista no cartão da Fixa', [o['titulo'] for o in itens if o['pilar'] == 'Fixa'] == ['As mais vendidas na rede'] and 'class="vdv-mv"' in h_
      and 'Mais vendidas na rede</h4>' in h_ and '3 vendidas na rede em 30 dias, 60% da Fixa' in h_)
Venda.objects.filter(cliente_nome='ZZFIXA').delete()
ind.tocar()
cache.delete(of._chave(HOJE))
r = pagina(ger)
q, h_ = {x['k']: x['d'] for x in r.context['abertura']['vinheta']}, r.content.decode()
chave_de = {x['nome']: k for k, x in ind.lojas().items()}
bz, tot = q['bsc_pdv'], pn.Ctx(HOJE, ind.Recorte(loja=chave_de['ZETA']), hoje=HOJE).total()
zeta = next(x for x in bz['linhas'] if x['eu'])
t('BSC: a projeção de cada pilar em % da meta', [x['rot'] for x in zeta['proj']] == [rot for _p, rot in ind.PILARES]
  and {x['rot']: x['v'] for x in zeta['proj']}[ind.ROTULO['smartphone']] == pn.pct(tot['smartphone']['proj'] / tot['smartphone']['meta']), zeta['proj'])
t('BSC: o peso de cada pilar, igual ao da pontuação', [x['peso'] for x in bz['pilares']] == [ind.PESOS_COM_FIBRA[p] for p, _r in ind.PILARES] and 'peso 32%' in h_ and all(x['peso_sem'] is None for x in bz['pilares']))
t('BSC: a projeção em valor é a do recorte de quem olha', bz['recorte'] == 'Zeta' and '<small>Zeta; Fixa em quantidade</small>' in h_ and next(x for x in bz['pilares'] if x['p'] == 'smartphone')['minha'] not in ('0', ''), bz['pilares'])
with mock.patch.object(ind, 'LOJAS_SEM_FIBRA', frozenset({'GAMA'})), mock.patch('vendas.desempenho_indicadores.ind._guardado', side_effect=lambda _k, fazer, *_a, **_kw: fazer()):
    bz = vin(adm)['bsc_pdv']['d']
gama = next(x for x in bz['linhas'] if x['nome'] == 'Gama')
t('loja sem fibra: a Fixa não conta e o cabeçalho traz os dois pesos', gama['proj'][1]['rot'] == 'Fixa' and gama['proj'][1]['v'] == '—' and gama['proj'][0]['peso'] == 50
  and next(x for x in bz['pilares'] if x['p'] == 'movel')['peso_sem'] == 50, (gama['proj'], bz['pilares']))
with mock.patch('simulator.tabela.get_tabela_dataset', return_value={'status': 'ready', 'rows': [{'id': ana.pk, 'name': 'ANA TESTE', 'sector_id': None, 'has_data': True, 'realizado': 300, 'projecao': 400}]}):
    r = pagina(ana)
    visao = re.search(r'id="vdv-comissao".*?</article>', r.content.decode(), re.S)[0]
    t('Comissionamento sem o "garantido"', 'R$ 400,00' in visao and 'projeção do mês' in visao and 'garantid' not in visao, visao[:900])

print('ORGANIZAR A TELA')
ids = lay.blocos_do


def grava(u, papel, modos=None, ordem=None, **extra):
    blocos = [{'id': i, 'modo': (modos or {}).get(i, 'livre')} for i in (ordem or ids(papel))]
    return cli(u).post('/vendas/organizar/', {'papel': papel, 'blocos': json.dumps(blocos), **extra})


def ve(u):
    return [x['id'] for x in pagina(u).context['abertura']['blocos']]


t('consultor não entra e não vê o botão', cli(ana).get('/vendas/organizar/').status_code == 403 and '/vendas/organizar/' not in pagina(ana).content.decode())
t('gerente organiza só a do consultor', cli(ger).get('/vendas/organizar/').status_code == 200 and cli(ger).get('/vendas/organizar/?papel=gerente').status_code == 403
  and grava(ger, 'gerente').status_code == 403)
t('coordenador: consultor e gerente', cli(coord).get('/vendas/organizar/?papel=gerente').status_code == 200 and cli(coord).get('/vendas/organizar/?papel=coordenador').status_code == 403)
t('SUPERADMIN: os três', all(cli(adm).get(f'/vendas/organizar/?papel={p}').status_code == 200 for p in ('consultor', 'gerente', 'coordenador')))
grava(ger, 'consultor', {'ranking_dia': 'escondido'})
t('o gerente esconde na loja dele, e só nela', 'ranking_dia' not in ve(ana) and 'ranking_dia' in ve(caio) and 'ranking_dia' in ve(dora))
grava(coord, 'consultor', {'ranking_dia': 'obrigatorio', 'novidades': 'escondido'})
t('o coordenador manda mais que o gerente', 'ranking_dia' in ve(ana) and 'novidades' not in ve(ana) and 'novidades' not in ve(caio) and 'novidades' in ve(dora))
grava(ger, 'consultor', {'novidades': 'obrigatorio', 'd1': 'escondido'})
t('o gerente não desfaz o de cima, mas muda o que ficou livre', 'novidades' not in ve(ana) and 'd1' not in ve(ana) and 'd1' in ve(caio))
e = lay.para_editar(ger, 'consultor')
t('o editor diz quem travou', {x['id']: x['travado_por'] for x in e['blocos'] if x['travado_por']} == {'ranking_dia': 'coordenador', 'novidades': 'coordenador'}, e['blocos'])
grava(adm, 'consultor', {'novidades': 'obrigatorio'})
t('o SUPERADMIN manda mais que o coordenador', 'novidades' in ve(ana) and 'novidades' in ve(caio))
grava(coord, 'gerente', {'bsc_coord': 'escondido'})
t('coordenador muda a tela dos gerentes dele', 'bsc_coord' not in ve(ger) and 'bsc_coord' not in ve(ger2) and 'bsc_coord' in ve(coord))
nova = ['produtos', 'servicos'] + [i for i in ids('consultor') if i not in ('produtos', 'servicos')]
grava(ger, 'consultor', ordem=nova)
t('a ordem do gerente vale na loja dele', ve(ana)[:2] == ['produtos', 'servicos'] and ve(caio)[:2] != ['produtos', 'servicos'])
grava(coord, 'consultor', ordem=ids('consultor'), ordem_travada='1')
t('ordem travada pelo coordenador ganha', ve(ana)[0] == 'pior_pilar')
antes = LayoutInicio.objects.count()
cli(ger).post('/vendas/organizar/', {'papel': 'consultor', 'blocos': '[{"id":"d1","modo":"livre"}]'})
cli(ger).post('/vendas/organizar/', {'papel': 'consultor', 'blocos': 'lixo'})
t('lista incompleta não grava', LayoutInicio.objects.count() == antes and len(LayoutInicio.objects.get(chave=f'loja:{a.pk}:consultor').blocos) == len(ids('consultor')))
for u, p in ((ger, 'consultor'), (coord, 'consultor'), (coord, 'gerente'), (adm, 'consultor')):
    cli(u).post('/vendas/organizar/', {'papel': p, 'padrao': '1'})
grava(ger, 'consultor', {'bsc_cn': 'escondido'})
r = pagina(ana)
t('BSC escondido pelo gerente some também do quadro principal', 'bsc_cn' not in [x['k'] for x in r.context['abertura']['vinheta']] and 'id="vdi-bsc_cn"' not in r.content.decode())
cli(ger).post('/vendas/organizar/', {'papel': 'consultor', 'padrao': '1'})
t('voltar ao padrão', not LayoutInicio.objects.exists() and ve(ana) == ids('consultor') and ve(ger) == ids('gerente'))
with mock.patch.object(lay.LayoutInicio.objects, 'filter', side_effect=RuntimeError('sem tabela')), mock.patch.object(lay, 'logger'):
    t('antes da migração a tela abre no padrão', ve(ana) == ids('consultor'))

print(f'\n{ok} ok / {fail} falhas')
sys.exit(1 if fail else 0)
