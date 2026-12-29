"""BSC Sniper (29/12/2026): /vendas/painel/bsc/?visao=sniper, pela especificação "BSC Sniper - Especificação dos cálculos".

Nota = 50% × (100% + Impacto) + 50% × Aderência, só o mês atual até o D-1. As rotas vêm do MySQL sniper_management, só leitura.
Banco descartável, dados fictícios, MySQL de mentira; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-sniper-'))
(PASTA / 'zz_vendas_sniper_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-sniper'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-sniper-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_sniper_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from users.models import Sector  # noqa: E402
from communications.models import CommunicationGroup  # noqa: E402
from gestao_metas.models import LojaMeta  # noqa: E402
from vendas import indicadores as ind  # noqa: E402
from vendas import painel_sniper as ps  # noqa: E402
from vendas import sniper as sn  # noqa: E402
from datetime import timedelta  # noqa: E402
from unittest import mock  # noqa: E402

from django.core.cache import cache  # noqa: E402

from quadro_hc.models import Carteira  # noqa: E402
from vendas.models import AcessoVendas, Venda, VendaProduto  # noqa: E402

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


def perto(a, b):
    return abs(a - b) < 1e-6


print('A CONTA')
# Dezembro de 2026 começa numa terça e tem 23 dias de segunda a sexta. Até terça, 15/12, passaram 11.
D1 = date(2026, 12, 15)
LJ = {'a': {'nome': 'Glória', 'sem_fibra': False}, 'b': {'nome': 'Iconha', 'sem_fibra': True}, 'c': {'nome': 'Centro', 'sem_fibra': False}}


def d(dia):
    return date(2026, 12, dia)


def f(loja, dia, pilar, valor=0, qtd=0):
    return {'loja': loja, 'dia': d(dia), 'pilar': pilar, 'valor': valor, 'qtd': qtd}


def rota(i, quem, loja, de, ate=None, status='COMPLETED', **k):
    return {'id': i, 'sniper': quem, 'loja': loja, 'de': d(de), 'ate': d(ate or de), 'status': status, 'resultado': k.get('resultado', ''), 'feedback': k.get('feedback', '')}


GENTE = [{'id': i, 'nome': n, 'login': f'{n.lower()}.zz'} for i, n in ((1, 'Um'), (2, 'Dois'), (3, 'Tres'), (4, 'Quatro'))]


def conta(rotas, fs, d1=D1, uteis=20, por_dia=None, gente=GENTE):
    r = sn.calcular({'snipers': gente, 'rotas': rotas, 'por_dia': por_dia or {}, 'dias_uteis': uteis}, fs, d1, LJ)
    return r, {x['id']: x for x in r['linhas']}


fs = [f('a', 1, 'movel', 100), f('a', 2, 'movel', 200), f('a', 3, 'movel', 330), f('a', 6, 'movel', 9999), f('a', 16, 'movel', 9999),
      f('a', 1, 'fixa', 50, 1), f('a', 2, 'fixa', 100, 2), f('a', 3, 'fixa', 100, 2), f('a', 1, 'sva', 10), f('a', 4, 'seguros', 70)]
r, x = conta([rota(10, 1, 'GLORIA', 3, 4)], fs)
um = x[1]
t('rota de dois dias são duas visitas', um['n'] == 2 and [v['dia'] for v in r['visitas']] == [d(3), d(4)])
t('dia normal: sem domingo, sem o dia do sniper e sem o depois do D-1', perto(r['normais']['a']['base']['movel'], 150) and r['normais']['a']['dias'] == 11, r['normais'])
t('o dia sem venda fica fora da média do pilar, menos na Fixa', perto(r['normais']['a']['base']['fixa'], 3 / 11) and perto(r['normais']['a']['base']['sva'], 10), r['normais'])
t('variação: vendido nas visitas ÷ dia normal das visitas', perto(um['pilares']['movel']['var'], 330 / 300 - 1) and perto(um['pilares']['movel']['base'], 300), um['pilares']['movel'])
pc = ind.PESOS_COM_FIBRA
t('a Fixa é em quantidade e para em +50%', perto(um['pilares']['fixa']['real'], 2) and um['pilares']['fixa']['var'] > 2 and perto(um['pilares']['fixa']['pontos'], .5 * pc['fixa'] / 100), um['pilares']['fixa'])
t('sem dia normal: +50% se vendeu, neutro se não', perto(um['pilares']['seguros']['pontos'], .5 * pc['seguros'] / 100) and um['pilares']['smartphone']['pontos'] == 0)
t('pilar que não vendeu na visita perde o peso inteiro', perto(um['pilares']['sva']['pontos'], -pc['sva'] / 100), um['pilares']['sva'])
t('impacto é a soma dos pontos dos sete pilares', len(um['pilares']) == 7 and perto(um['impacto'], .1 * pc['movel'] / 100 + .5 * pc['fixa'] / 100 + .5 * pc['seguros'] / 100 - pc['sva'] / 100), um['impacto'])
t('os pesos são os do BSC e somam 100%', perto(sum(p['peso'] for p in um['pilares'].values()), 1))
dec = 20 * 11 / 23
t('dias úteis decorridos e mínimo para concorrer', perto(r['decorridos'], dec) and perto(r['minimo'], 10 * dec / 20), (r['decorridos'], r['minimo']))
t('aderência: dias de rota ÷ dias úteis decorridos', um['dias'] == 2 and perto(um['aderencia'], 2 / dec))
t('nota: metade 100% + impacto, metade aderência', perto(um['nota'], .5 * (1 + um['impacto']) + .5 * 2 / dec))
t('abaixo do mínimo não concorre', um['eleg'] is False)
t('quem não visitou fica sem nota, no fim', x[2]['nota'] is None and x[2]['pos'] > um['pos'])

r, x = conta([rota(1, 1, 'Glória', 7), rota(2, 1, 'Centro', 7), rota(3, 1, 'Iconha', 5), rota(4, 1, 'Glória', 8, status='APPROVED'), rota(5, 1, 'Glória', 16), rota(6, 1, 'Glória', 7)], fs)
t('duas lojas no mesmo dia contam um dia; sábado, rota não concluída e depois do D-1 não contam', x[1]['dias'] == 1, x[1]['dias'])
t('a mesma loja duas vezes no dia é uma visita', x[1]['n'] == 3, x[1]['n'])
t('a agenda guarda o que está marcado', r['agenda'][1][d(8)]['marcada'] == ['Glória'] and r['agenda'][1][d(7)]['feita'] == ['Glória', 'Centro'], r['agenda'])
t('o dia 16, com sniper, também não é dia normal', len([1 for v in r['visitas'] if v['dia'] == d(16)]) == 0)
r, x = conta([rota(1, 1, 'Iconha', 7)], fs)
t('loja sem fibra usa o peso sem Fixa', x[1]['pilares']['fixa']['peso'] == 0 and perto(x[1]['pilares']['movel']['peso'], ind.PESOS_SEM_FIBRA['movel'] / 100))
r, x = conta([rota(1, 1, 'Iconha', 7), rota(2, 1, 'Glória', 8)], fs)
t('visitando as duas, o peso é a média por visita', perto(x[1]['pilares']['fixa']['peso'], pc['fixa'] / 200))

r, x = conta([rota(1, 2, 'Centro', 1, 13)], [f('c', 1, 'movel', 100), f('c', 14, 'movel', 400)])
t('menos de 3 dias sem sniper: a média usa todos os dias', r['normais']['c'] == {**r['normais']['c'], 'dias': 13, 'todos': True} and perto(r['normais']['c']['base']['movel'], 250), r['normais']['c'])
t('aderência para em 100%', x[2]['dias'] == 9 and conta([rota(1, 2, 'Centro', 1, 15)], [])[1][2]['aderencia'] == 1.0)

rs = [rota(1, 1, 'Glória', 1, 15), rota(2, 2, 'Centro', 2, 8), rota(3, 3, 'Iconha', 9)]
r, x = conta(rs, [f('b', 1, 'movel', 1), *[f('b', 9, p, 9999) for p in ('movel', 'sva', 'seguros', 'smartphone', 'eletronicos', 'essenciais')]])
t('elegível vem antes, mesmo com nota menor', x[3]['nota'] > x[2]['nota'] and not x[3]['eleg'] and x[2]['eleg'] and [y['id'] for y in r['linhas']][:3] == [1, 2, 3], [(y['id'], y['nota'], y['eleg']) for y in r['linhas']])
t('impacto no teto dá +50%', perto(x[3]['impacto'], .5), x[3]['impacto'])
r, x = conta([rota(1, 1, 'Loja que não existe', 1, 2)], fs)
t('loja sem par no portal: conta na aderência, fica fora do impacto e é avisada', x[1]['dias'] == 2 and x[1]['n'] == 0 and r['fora'] == ['Loja que não existe'] and perto(x[1]['nota'], .5 * 2 / dec), x[1])
r, x = conta([rota(7, 1, 'Glória', 3, 4, resultado='Produtiva', feedback='geral')], fs, por_dia={(7, d(4)): ('Pouco produtiva', 'do dia')})
t('o feedback do dia vale sobre o da rota', [(v['resultado'], v['feedback']) for v in r['visitas']] == [('Produtiva', 'geral'), ('Pouco produtiva', 'do dia')])
r, x = conta([rota(1, 1, 'Glória', 1, 3)], fs, uteis=None)
t('mês sem dias úteis configurados: conta os de segunda a sexta', perto(r['decorridos'], 11) and r['uteis'] is None)
emp = [{'id': 1, 'nome': 'Zé', 'login': 'ze.a'}, {'id': 2, 'nome': 'Ana', 'login': 'ana.a'}]
r, x = conta([rota(1, 1, 'Glória', 3), rota(2, 2, 'Glória', 3)], fs, gente=emp)
t('dois snipers na mesma loja e dia: cada um leva a visita', x[1]['n'] == x[2]['n'] == 1 and x[1]['nota'] == x[2]['nota'])

print('AS ROTAS (MySQL)')
HOJE = timezone.localdate()
ONTEM = HOJE - timedelta(days=1)
INI = ONTEM.replace(day=1)
sqls, fechou = [], []


class Cur:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args=()):
        sqls.append(sql)
        self.linhas = ([{'id': 1, 'name': 'Zeca ', 'login': 'Zeca.Lima'}, {'id': 2, 'name': 'Nina', 'login': 'nina.paz'}] if 'FROM users' in sql else
                       [{'id': 5, 'user_id': 1, 'loja': 'Zeta', 'start_date': ONTEM, 'end_date': ONTEM, 'status': 'COMPLETED', 'visit_result': 'Produtiva', 'feedback_text': 'ZZFALA'},
                        {'id': 6, 'user_id': 2, 'loja': 'Gama', 'start_date': ONTEM, 'end_date': ONTEM, 'status': 'COMPLETED', 'visit_result': None, 'feedback_text': None}] if 'FROM schedules' in sql else
                       [{'working_days': 20}] if 'working_days_config' in sql else [])

    def fetchall(self):
        return self.linhas

    def fetchone(self):
        return self.linhas[0] if self.linhas else None


class Con:
    def cursor(self):
        return Cur()

    def close(self):
        fechou.append(1)


def fora_do_ar():
    raise sn.SniperIndisponivel('teste')


with mock.patch.object(sn, 'conectar', return_value=Con()):
    lido = sn.ler(INI)
t('só consulta, e fecha a conexão', sqls and all(q.lstrip().upper().startswith('SELECT') for q in sqls) and fechou == [1], sqls)
t('lê os snipers, as rotas e os dias úteis', [(g['id'], g['nome'], g['login']) for g in lido['snipers']] == [(1, 'Zeca', 'zeca.lima'), (2, 'Nina', 'nina.paz')] and lido['rotas'][1]['feedback'] == '' and lido['dias_uteis'] == 20, lido)
t('gente de teste, inativa e escritório ficam fora na consulta', all(p in ' '.join(sqls) for p in ("role = 'SNIPER'", 'is_active = 1', 'is_test', 'is_office')))
import pymysql  # noqa: E402
from django.test import override_settings  # noqa: E402

tentou = []


def abre(**k):
    tentou.append((k['user'], k['database']))
    if k['user'] == 'zzvivo':
        raise pymysql.err.OperationalError(1044, 'sem acesso ao banco')
    return Con()


with override_settings(VIVOGO_MYSQL_URL='mysql://zzvivo:x@zz.local:3306/vivogo'), mock.patch('pymysql.connect', side_effect=abre), \
        mock.patch('simulator.sql_realizado._mysql_config', return_value={'host': 'zz.local', 'user': 'zzsim', 'password': 'x', 'database': 'outro'}):
    sqls.clear()
    sn.conectar()
t('se a credencial do Vivo GO não abre o banco, usa a do Simulador', tentou == [('zzvivo', 'sniper_management'), ('zzsim', 'sniper_management')], tentou)
t('a sessão é só de leitura', sqls == ['SET SESSION TRANSACTION READ ONLY'], sqls)
cache.clear()
with mock.patch.object(sn, 'conectar', side_effect=fora_do_ar) as c:
    t('MySQL fora do ar e nada guardado: sem as rotas, sem quebrar', sn.rotas_do_mes(INI) is None)
    sn.rotas_do_mes(INI)
    t('e não insiste a cada tela aberta', c.call_count == 1, c.call_count)
cache.clear()
with mock.patch.object(sn, 'conectar', return_value=Con()) as c:
    sn.rotas_do_mes(INI)
    sn.rotas_do_mes(INI)
    t('lê uma vez e guarda', c.call_count == 1)
velha = cache.get(f'vendas:sniper:{INI:%Y-%m}')
velha['lido_em'] -= timedelta(minutes=9)
cache.set(f'vendas:sniper:{INI:%Y-%m}', velha, 999)
with mock.patch.object(sn, 'conectar', side_effect=fora_do_ar):
    t('caiu depois: usa a última leitura e diz que é velha', sn.rotas_do_mes(INI)['velho'] is True)

print('A PÁGINA')


def pessoa(login, nome, **kw):
    u = User.objects.create_user(username=f'zz.sn.{login}', email=f'zz.sn.{login}@exemplo-teste.local', password='S3nha!teste', first_name=nome, last_name='Teste', **kw)
    AcessoVendas.objects.create(user=u, permissoes=['modulo.ver', 'painel.ver'])
    return u


a, b = (Sector.objects.create(name=n) for n in ('Loja Zeta', 'Loja Gama'))
ana, caio = pessoa('ana', 'Ana', sector=a, job_title='CONSULTOR DE VENDAS'), pessoa('caio', 'Caio', sector=b, job_title='CONSULTOR DE VENDAS')
ger = pessoa('ger', 'Gil', sector=a, job_title='GERENTE DE VENDAS')
coord, adm = pessoa('coord', 'Cora'), pessoa('adm', 'Adm', hierarchy='SUPERADMIN')
CommunicationGroup.objects.create(name='GERENTES', created_by=adm).members.add(ger)
Carteira.objects.create(coordenador=coord).lojas.add(a)
for s, n in ((a, 'ZETA'), (b, 'GAMA')):
    LojaMeta.objects.create(nome=n, chave=n, setor=s, ativa=True, ordem=1)


def vende(u, dias, valor):
    v = Venda.objects.create(loja=u.sector, pdv_nome=u.sector.name, vendedor=u, created_by=u, cliente_nome='ZZ', data_venda=timezone.now() - timedelta(days=dias))
    VendaProduto.objects.create(venda=v, nome_produto='Galaxy ZZ', categoria_slv='aparelho', valor_venda=D(valor), qtde=1, serial=f'Z{v.pk}')


vende(ana, 1, 777)
vende(caio, 1, 555)
ind.tocar()


def pagina(u, **q):
    x = Client()
    x.force_login(u)
    return x.get('/vendas/painel/bsc/', {'visao': 'sniper', **q})


with mock.patch.object(sn, 'conectar', side_effect=fora_do_ar):
    cache.clear()
    r = pagina(adm)
    t('sem as rotas a página abre e avisa', r.status_code == 200 and 'Não deu para ler as rotas agora' in r.content.decode())
cache.clear()
with mock.patch.object(sn, 'conectar', return_value=Con()):
    h = pagina(adm).content.decode()
    t('SUPERADMIN: ranking, visitas do dia, lojas, pilares e agenda', all(x in h for x in ('Ranking dos Snipers', 'Visitas do dia', 'Loja › Sniper › visita', 'Impacto por pilar', 'Agenda dos Snipers', 'Como a nota é feita')))
    t('as duas lojas, com o feedback e o valor', all(x in h for x in ('ZZFALA', 'R$ 777,00', 'R$ 555,00')))
    h = pagina(adm, sniper=2).content.decode()
    t('o filtro de sniper corta as visitas, não o ranking', 'ZZFALA' not in h and 'R$ 555,00' in h and 'Zeca' in h)
    t('sem dia normal, diz isso em vez de uma variação sobre zero', 'sem dia normal' in h and 'sobre R$ 0,00' not in h)
    h = pagina(ger).content.decode()
    t('gerente: as visitas da loja dele, e o ranking inteiro', 'R$ 777,00' in h and 'R$ 555,00' not in h and 'Nina' in h)
    h = pagina(coord).content.decode()
    t('coordenador: as lojas da carteira', 'R$ 777,00' in h and 'R$ 555,00' not in h)
    h = pagina(ana).content.decode()
    t('consultor: só o ranking e a agenda, sem valor de loja', 'Ranking dos Snipers' in h and 'Agenda dos Snipers' in h and 'Visitas do dia' not in h and 'R$ 777' not in h and 'R$ 555' not in h)
    t('não tem escolha de período: é sempre o mês atual', 'name="de"' not in pagina(adm, de='2026-01-01', ate='2026-01-31').content.decode())
    r = pagina(adm, formato='pdf')
    t('PDF', r.status_code == 200 and r['Content-Type'] == 'application/pdf' and r.content[:4] == b'%PDF')
    from vendas import painel as pn  # noqa: E402
    bl = ps.blocos(pn.Ctx(HOJE, ind.Recorte(), hoje=HOJE, quem=adm))
    pil = next(x for x in bl if x.get('titulo', '').startswith('Impacto por pilar'))
    t('as visitas de cada pilar ficam na tela, fora do PDF e do app', any(l.get('so_tela') for l in pil['linhas']) and any(not l.get('so_tela') for l in pil['linhas']))
    # contribuição: as partes somam os pontos do pilar
    num_ = lambda s: float(s.replace('%', '').replace('+', '').replace('.', '').replace(',', '.'))  # noqa: E731
    topo = [l for l in pil['linhas'] if l['cls'] == 'grupo']
    t('os pilares somam o impacto', abs(sum(num_(l['cels'][-1]['v']) for l in topo) - num_(pil['total']['cels'][-1]['v'])) < .05)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
