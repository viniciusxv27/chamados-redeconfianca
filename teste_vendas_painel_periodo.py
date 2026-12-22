"""Painel Diário (/vendas/painel/): filtro "De – até", consultor em abas, 3 pilares centralizados e sem "Desafios".

22/12/2026. Pedido: "clicar no detalhado por consultor e filtrar a página com o consultor selecionado em abas";
"Adicionar filtros 'de até' em abas"; "Pode remover 'Desafios'"; "centralizar os 3 pilares de produtos".

Cobre: o período soma só os dias dele e a meta é a do mês ÷ dias úteis do mês × dias úteis do período (dentro de um mês
e atravessando dois); a visão de um dia continua igual; data invertida, uma só e no futuro; nada de projeção; as páginas
com tempo próprio; o clique no consultor, as abas (abrir, trocar, fechar, no máximo 6) e o recorte de quem olha; o
endereço antigo de Desafios. Datas fixas no passado; banco descartável; nada sai.
Rodar: venv/bin/python -u teste_vendas_painel_periodo.py
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-painel-periodo-'))
(PASTA / 'zz_vendas_painel_periodo_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-painel-periodo'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-painel-periodo-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_painel_periodo_settings'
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
from vendas import meu_resultado as mr  # noqa: E402
from vendas.indicadores import Recorte  # noqa: E402
from vendas.models import AcessoVendas, Venda, VendaServico  # noqa: E402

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

from communications.models import CommunicationGroup  # noqa: E402
from quadro_hc.models import Carteira  # noqa: E402
from vendas import painel_acesso as pa  # noqa: E402
from vendas.models import LiberacaoPainel, RegistroAlteracao  # noqa: E402

HOJE = timezone.localdate()
MES = HOJE.replace(day=1)


def gente(login, nome, sobrenome, acesso=True, **kw):
    u = User.objects.create_user(username=f'zz.pp.{login}', email=f'zz.pp.{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name=sobrenome, **kw)
    if acesso:
        AcessoVendas.objects.create(user=u, permissoes=['modulo.ver'])
    return u


s1, s2, s3 = (Sector.objects.create(name=f'Loja ZZ {n}') for n in ('Alfa', 'Beta', 'Gama'))
escritorio = Sector.objects.create(name='Financeiro ZZ')
L = {}
for i, (s, nome) in enumerate(((s1, 'ALFA'), (s2, 'BETA'), (s3, 'GAMA'))):
    L[s.pk] = LojaMeta.objects.create(nome=f'ZZ {nome}', chave=f'ZZ{nome}', setor=s, ativa=True, ordem=i)
K1, K2, K3 = (f'L{L[s.pk].pk}' for s in (s1, s2, s3))
CV = 'CONSULTOR DE VENDAS'
ana = gente('ana', 'Ana', 'Alfa', sector=s1, job_title=CV)
bia = gente('bia', 'Bia', 'Alfa', sector=s1, job_title=CV)
caio = gente('caio', 'Caio', 'Beta', sector=s2, job_title=CV)
dora = gente('dora', 'Dora', 'Gama', sector=s3, job_title=CV)
ger = gente('ger', 'Gil', 'Gerente', sector=s1, job_title='GERENTE DE VENDAS')
coord = gente('coord', 'Cora', 'Coordena', hierarchy='ADMIN', job_title='COORDENADOR DE VENDAS', sector=escritorio)
coord_sem = gente('coordsem', 'Ciro', 'Semcarteira', hierarchy='ADMIN', job_title='COORDENADOR DE VENDAS', sector=escritorio)
adm = gente('adm', 'Adm', 'Super', hierarchy='SUPERADMIN')
fin = gente('fin', 'Fabi', 'Financeiro', acesso=False, sector=escritorio, job_title='AUXILIAR FINANCEIRO')
aux = gente('aux', 'Aline', 'Auxiliar', acesso=False, sector=s2, job_title='AUXILIAR ADMINISTRATIVO')
cvrede = gente('cvrede', 'Cid', 'Rede', sector=s2, job_title=CV)
AcessoVendas.objects.filter(user=cvrede).update(permissoes=['modulo.ver', 'rede.ver'])
CommunicationGroup.objects.create(name='GERENTES', created_by=adm).members.add(ger)
Carteira.objects.create(nome='ZZ Carteira', coordenador=coord).lojas.add(s1, s2)


OUT, NOV = date(2026, 10, 1), date(2026, 11, 1)
for m in (OUT, NOV):
    comp = Competencia.objects.create(mes=m)
    for s in (s1, s2, s3):
        MetaLoja.objects.create(competencia=comp, loja=L[s.pk], pilar='movel', meta=D('1000'))
    for u, s, v in ((ana, s1, 600), (bia, s1, 400), (caio, s2, 1000), (dora, s3, 1000)):
        MetaConsultor.objects.create(competencia=comp, loja=L[s.pk], pilar='movel', colaborador=u,
                                     colaborador_nome=u.get_full_name(), meta=D(v), meta_loja=D('1000'))


def vende(u, s, valor, dia):
    v = Venda.objects.create(loja=s, pdv_nome=s.name, vendedor=u, created_by=u, cliente_nome='Cliente Secreto ZZ',
                             cliente_cpf='52998224725', data_venda=timezone.make_aware(datetime(dia.year, dia.month, dia.day, 14)))
    VendaServico.objects.create(venda=v, servico='Controle 20GB', tipo_servico='ALTA', segmentacao='CONTROLE',
                                plano_novo='Controle 20GB', valor_plano=D(valor), numero_acesso='27999887766')


for u, s, valor, dia in ((ana, s1, 100, date(2026, 10, 29)), (ana, s1, 10, date(2026, 11, 3)), (ana, s1, 1, date(2026, 11, 10)),
                         (bia, s1, 20, date(2026, 11, 5)), (caio, s2, 40, date(2026, 11, 6)), (dora, s3, 500, date(2026, 11, 20))):
    vende(u, s, valor, dia)
ind.tocar()


def cli(u):
    c = Client()
    c.force_login(u)
    return c


def abre(u, url='/vendas/painel/', **kw):
    from django.core.cache import cache
    cache.clear()
    return cli(u).get(url, kw)


def movel(ctx):
    return ctx.total()['movel']


print('\n== a conta ==')
tudo = Recorte()
mes = pn.Ctx(date(2026, 11, 10), tudo, hoje=HOJE)
per = pn.Ctx(date(2026, 11, 10), tudo, hoje=HOJE, de=date(2026, 11, 4))
cal = ind.Calendario(NOV)
uteis = sum(1 for d in cal.dus if date(2026, 11, 4) <= d <= date(2026, 11, 10))
t('um dia: o mês até a data, como sempre', float(movel(mes)['real']) == 71, movel(mes))
t('o período soma só os dias dele', float(movel(per)['real']) == 61, movel(per))
t('a meta do período é a do mês pelos dias úteis dele', abs(float(movel(per)['meta']) - 3000 * uteis / cal.total) < .01,
  (movel(per)['meta'], uteis, cal.total))
dois = pn.Ctx(date(2026, 11, 10), tudo, hoje=HOJE, de=date(2026, 10, 28))
co = ind.Calendario(OUT)
u1 = sum(1 for d in co.dus if d >= date(2026, 10, 28))
u2 = sum(1 for d in cal.dus if d <= date(2026, 11, 10))
t('atravessando o mês, soma os dois', float(movel(dois)['real']) == 171, movel(dois))
t('e a meta é a soma das partes de cada mês',
  abs(float(movel(dois)['meta']) - 3000 * (u1 / co.total + u2 / cal.total)) < .01, movel(dois)['meta'])
inteiro = pn.Ctx(cal.fim, tudo, hoje=HOJE, de=NOV)
t('o mês inteiro no período dá a meta do mês', abs(float(movel(inteiro)['meta']) - 3000) < .01, movel(inteiro)['meta'])

print('\n== a tela ==')
r = abre(adm, de='2026-11-04', ate='2026-11-10')
h = r.content.decode()
t('o filtro tem as duas abas: um dia e de – até', 'data-modo="dia"' in h and 'data-modo="periodo"' in h
  and 'name="de" value="2026-11-04"' in h and 'name="ate" value="2026-11-10"' in h)
t('o topo diz o período', '04/11/2026 a 10/11/2026' in h)
r = abre(adm)
h = r.content.decode()
t('sem filtro, a visão de um dia continua a padrão', r.context['de'] is None and 'data-modo="dia" aria-selected="true"' in h)
r = abre(adm, de='2026-11-10', ate='2026-11-04')
t('datas invertidas: a tela troca', r.context['de'] == date(2026, 11, 4) and r.context['ref'] == date(2026, 11, 10))
r = abre(adm, de='2026-11-05')
t('só uma data vale como um dia', r.context['de'] == r.context['ref'] == date(2026, 11, 5))
r = abre(adm, de='2026-11-05', ate='2999-01-01')
t('data no futuro para em hoje', r.context['ref'] == HOJE)
r = abre(adm, de='ontem', ate='')
t('data estranha é ignorada', r.status_code == 200 and r.context['de'] is None)
for slug in sorted(pn.PAGINA_FN):
    url = '/vendas/painel/' + (f'{slug}/' if slug != 'home' else '')
    r = abre(adm, url, de='2026-10-28', ate='2026-11-10')
    if r.status_code == 302:
        continue
    com = slug in pn.COM_PERIODO
    t(f'{slug}: abre com o período{"" if com else " (tem o próprio tempo: não usa)"}',
      r.status_code == 200 and (r.context['de'] is not None) == com, r.status_code)
r = abre(adm, '/vendas/painel/resultados/', de='2026-11-04', ate='2026-11-10')
h = r.content.decode()
t('sem projeção num período fechado', 'rojeção' not in h.split('id="pnConteudo"')[1])
t('trocar de página leva o período', 'de=2026-11-04' in r.context['query_base'] and 'ate=2026-11-10' in r.context['query_base'])
r = abre(adm, '/vendas/painel/resultados/', de='2026-11-04', ate='2026-11-10', formato='pdf')
t('o PDF abre com o período', r.status_code == 200, r.status_code)

print('\n== consultor em abas ==')
DET = '/vendas/painel/detalhado/'
r = abre(adm, DET, data='2026-11-10', visao='cn')
h = r.content.decode()
t('o nome do consultor é um link que filtra por ele', f'cn={ana.pk}' in h and r.status_code == 200)
t('sem consultor aberto não há abas', r.context['abas_cn'] == [])
r = abre(adm, DET, data='2026-11-10', visao='cn', cn=ana.pk)
abas = r.context['abas_cn']
t('clicar abre a aba dele e filtra a página', [a['rot'] for a in abas][0] == 'Todos os consultores'
  and abas[1]['k'] == ana.pk and abas[1]['ativo'] and r.context['f']['cn'] == ana.pk, abas)
r = abre(adm, DET, data='2026-11-10', cn=caio.pk, abas=str(ana.pk))
abas = r.context['abas_cn']
t('outro consultor abre em mais uma aba', [a['k'] for a in abas] == [0, ana.pk, caio.pk] and abas[2]['ativo'], abas)
t('fechar a aba ativa volta para todos e tira só ela', f'abas={ana.pk}' in abas[2]['fechar'] and 'cn=' not in abas[2]['fechar'].replace('abas', ''),
  abas[2]['fechar'])
t('fechar outra aba não muda o consultor filtrado', f'cn={caio.pk}' in abas[1]['fechar'], abas[1]['fechar'])
r = abre(adm, DET, data='2026-11-10', abas=f'{ana.pk},{caio.pk}')
t('em "Todos" as abas continuam abertas', len(r.context['abas_cn']) == 3 and r.context['abas_cn'][0]['ativo'])
r = abre(adm, '/vendas/painel/resultados/', data='2026-11-10', cn=ana.pk, abas=f'{ana.pk}')
t('as abas valem nas outras páginas', len(r.context['abas_cn']) == 2)
r = abre(adm, DET, data='2026-11-10', abas='x,,-3,999999')
t('aba inválida é ignorada', r.status_code == 200 and r.context['abas_cn'] == [])
todos_ids = [u.pk for u in (ana, bia, caio, dora)]
mais = [gente(f'x{i}', f'Xis{i}', 'Alfa', sector=s1, job_title=CV).pk for i in range(4)]
r = abre(adm, DET, data='2026-11-10', abas=','.join(map(str, todos_ids + mais)))
t('no máximo 6 abertas', len(r.context['abas_cn']) <= 7, len(r.context['abas_cn']))

print('\n== o recorte de quem olha ==')
for papel in ('CN', 'GERENTE', 'COORDENADOR'):
    if hasattr(LiberacaoPainel, 'cargo'):
        LiberacaoPainel.objects.get_or_create(cargo=papel.lower())
AcessoVendas.objects.filter(user__in=[ger, ana]).update(permissoes=['modulo.ver', 'painel.ver'])
r = abre(ger, DET, data='2026-11-10', abas=str(caio.pk), cn=caio.pk)
t('o gerente não abre consultor de outra loja, nem pelo endereço', r.status_code == 200
  and caio.pk not in [a['k'] for a in r.context['abas_cn']] and 'Caio' not in r.content.decode(), r.status_code)
r = abre(ger, DET, data='2026-11-10', cn=bia.pk)
t('e abre o da loja dele', r.status_code == 200 and bia.pk in [a['k'] for a in r.context['abas_cn']])
r = abre(ana, DET, data='2026-11-10', cn=bia.pk, abas=str(bia.pk))
t('o consultor não tem abas nem vê o colega', r.status_code == 200 and r.context['abas_cn'] == [] and 'Bia' not in r.content.decode())

print('\n== Desafios e os 3 pilares ==')
r = abre(adm, '/vendas/painel/desafios/', data='2026-11-10')
t('o endereço antigo de Desafios cai no BSC', r.status_code == 200 and r.context['pagina'] == 'bsc', r.status_code)
h = r.content.decode()
t('Desafios saiu do menu', 'Desafios' not in h)
h = abre(adm, '/vendas/painel/resultados/', data='2026-11-10').content.decode()
t('os 7 pilares vêm na grade que centraliza os produtos', re.search(r'class="[^"]*\bsete\b', h) is not None)
css = open('static/vendas/painel.css').read()
t('e o estilo dela existe', '.sete' in css)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
