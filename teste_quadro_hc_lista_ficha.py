"""Quadro de HC (28/12/2026): a lista de movimentações conferida uma a uma e a ficha da pessoa ao clicar no nome.

Pedido: "Faça uma forma de que o usuario faça todas as movimentações, e só no final quando for sair ou salvar, e ir
confirmando 1 por 1 podendo confirmar, recusar, ou alterar o movimento" e "Quando clicar no nome da pessoa: Mostre
Quais são os atingimentos em porcentagem e receita, valor de remuneração total que ganhou e se teve histórico".

Banco descartável (sqlite); nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-qhc-lista-'))
(PASTA / 'zz_qhc_lista_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qhc-lista'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qhc-lista-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_qhc_lista_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, timedelta  # noqa: E402

import requests  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from quadro_hc import servicos as qs  # noqa: E402
from quadro_hc.models import AcessoQuadroHC, MovimentacaoHC  # noqa: E402
from users.models import Sector  # noqa: E402


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


for nome in ('get', 'post', 'put', 'patch', 'delete', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()
mock.patch.object(requests.Session, 'request', sem_rede).start()

User = get_user_model()
ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)



import json  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402

from gestao_metas.models import Competencia, LojaMeta, MetaConsultor, MetaLoja  # noqa: E402
from users import commission_views as cv  # noqa: E402
from users.models import CommissionSpreadsheetVersion, CommissionUserReferenceHistory  # noqa: E402
from vendas.models import Venda, VendaProduto  # noqa: E402

hoje = timezone.localdate()
mes1 = hoje.replace(day=1)
ant1 = (mes1 - timedelta(days=1)).replace(day=1)      # último mês fechado
ant2 = (ant1 - timedelta(days=1)).replace(day=1)
ant3 = (ant2 - timedelta(days=1)).replace(day=1)

norte = Sector.objects.create(name='Loja ZZ Norte')
sul = Sector.objects.create(name='Loja ZZ Sul')


def pessoa(login, nome, sobrenome, cargo='', setor=None, **k):
    return User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='x', first_name=nome,
                                    last_name=sobrenome, job_title=cargo, sector=setor, **{'hierarchy': 'PADRAO', **k})


sa = pessoa('zz.sa', 'ZZ', 'Super', setor=sul, hierarchy='SUPERADMIN')
g_norte = pessoa('zz.gn', 'Gina', 'Norte', 'GERENTE DE VENDAS', norte)
g_sul = pessoa('zz.gs', 'Saulo', 'Sul', 'GERENTE DE VENDAS', sul)
ana = pessoa('zz.ana', 'Ana', 'Vendédora', 'CONSULTOR DE VENDAS', norte)
novato = pessoa('zz.nov', 'Novo', 'Semhistorico', 'CONSULTOR DE VENDAS', norte)
sem_venda = pessoa('zz.sv', 'Sem', 'Venda', 'CONSULTOR DE VENDAS', sul)
coord = pessoa('zz.co', 'Cora', 'Da Carteira', 'COORDENADOR', sul)
rh = pessoa('zz.rh', 'Rita', 'Humanos', setor=sul, hierarchy='ADMIN')
curioso = pessoa('zz.cur', 'Caio', 'Curioso', setor=sul)
AcessoQuadroHC.objects.create(user=rh, papel='GERENCIAR')


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


csa, crh, ccur = cliente(sa), cliente(rh), cliente(curioso)


def simula(c, corpo):
    r = c.post('/quadro-hc/simular/', json.dumps(corpo), content_type='application/json')
    return r.status_code, r.json()


print('== A SIMULAÇÃO CONTA COM O RESTO DA LISTA ==')
vai = {'colaborador': g_norte.pk, 'novo_setor': sul.pk, 'data': hoje.isoformat()}
vem = {'colaborador': g_sul.pk, 'novo_setor': norte.pk, 'data': hoje.isoformat()}
st, s1 = simula(csa, vai)
t('sozinha, a troca avisa que a loja fica sem gerente', st == 200 and any('sem gerente' in a for a in s1['avisos']), s1)
st, s2 = simula(csa, {**vai, 'rascunho': [vem]})
t('com a outra metade da troca na lista, não avisa mais', st == 200 and not any('sem gerente' in a for a in s2['avisos']),
  s2['avisos'])
depois = {b['loja']: b for b in s2['impacto']}
t('e a conta das lojas já inclui a outra', depois[norte.name]['total_antes'] == 4 and depois[norte.name]['total_depois'] == 3,
  depois[norte.name])
futura = {**vem, 'data': (hoje + timedelta(days=20)).isoformat()}
st, s3 = simula(csa, {**vai, 'rascunho': [futura]})
t('movimento da lista com data depois não entra na conta', any('sem gerente' in a for a in s3['avisos']), s3['avisos'])
st, s4 = simula(csa, {**vai, 'novo_setor': '', 'novo_cargo': 'GERENTE OPERACIONAL', 'rascunho': [vai]})
t('avisa que a mesma pessoa já está na lista', any('já está na lista' in a.lower() for a in s4['avisos']), s4['avisos'])
st, s5 = simula(csa, {**vai, 'rascunho': [{'colaborador': 999999, 'novo_setor': sul.pk}, 'lixo']})
t('item inválido na lista não derruba a simulação', st == 200 and 'resumo' in s5, s5)
t('simular não grava nada', not MovimentacaoHC.objects.exists() and
  User.objects.get(pk=g_norte.pk).sector_id == norte.pk)

print('== A TELA ==')
html = csa.get('/quadro-hc/').content.decode()
t('a barra da lista está na página', 'id="listaMov"' in html and 'Revisar e salvar' in html)
t('a gaveta de conferência tem as três escolhas', 'id="gavetaRevisao"' in html
  and all(f'id="{i}"' in html for i in ('rvConfirmar', 'rvRecusar', 'rvAlterar')))
t('a movimentação vai para a lista em vez de gravar', 'Adicionar à lista' in html and 'Confirmar e aplicar' in html)
t('o nome da pessoa abre a ficha, na tabela e no cartão', html.count(f'data-ver-pessoa="{ana.pk}"') == 2,
  html.count(f'data-ver-pessoa="{ana.pk}"'))
scripts = re.findall(r'<script>(.*?)</script>', html, re.S)
alvo = next(x for x in scripts if 'hc-dados' in x)
arq = PASTA / 'tela.js'
arq.write_text(alvo)
r = subprocess.run(['node', '--check', str(arq)], capture_output=True, text=True)
t('o JavaScript da tela compila', r.returncode == 0, r.stderr[:400])
leitor = pessoa('zz.lei', 'Leo', 'Leitor', setor=sul, hierarchy='ADMIN')
AcessoQuadroHC.objects.create(user=leitor, papel='VER')
html_l = cliente(leitor).get('/quadro-hc/').content.decode()
t('quem só vê não tem a lista, mas abre a ficha', 'id="listaMov"' not in html_l and f'data-ver-pessoa="{ana.pk}"' in html_l)

print('== CONFIRMAR UM A UM (o servidor grava um por vez) ==')
r = csa.post('/quadro-hc/movimentar/', json.dumps(vai), content_type='application/json')
t('confirmar o primeiro grava só ele', r.status_code == 200 and MovimentacaoHC.objects.count() == 1
  and User.objects.get(pk=g_norte.pk).sector_id == sul.pk and User.objects.get(pk=g_sul.pk).sector_id == sul.pk, r.content[:200])
User.objects.filter(pk=g_norte.pk).update(sector=norte)

print('== A FICHA DA PESSOA ==')


def versao(d, fase='pos', status='released', **k):
    return CommissionSpreadsheetVersion.objects.create(
        year=d.year, month=d.month, contestacao_phase=fase, status=status, excel_comissao_url='https://exemplo.test/c',
        excel_vendas_url='https://exemplo.test/v', excel_base_pagamento_url='https://exemplo.test/p',
        excel_base_exclusao_url='https://exemplo.test/e', **k)


def retrato(v, quem, total, papel='cn', nome=None, **ating):
    base = {'%ATING_MOVEL_1': 1.12, '%ATING_FIXA_1': 0.5, '%ATING_SMART_1': 0.873, '%ATING_ELETRO_1': 0, '%ATING_ESSEN_1': 1,
            '%ATING_SEG_1': 0.7, '%ATING_SVA_1': 1.5, **ating}
    return CommissionUserReferenceHistory.objects.create(
        year=v.year, month=v.month, source_version=v, role=papel, sheet_name=papel, user=quem,
        user_name=nome or quem.get_full_name().upper(),
        row_data={'PDV': 'ZZ NORTE', 'CARGO': 'CN', 'NOME': 'X', 'Total Comissão': total, ' REMUNERAÇÃO_FINAL_TOTAL': total, **base})


v1, v2, v3 = versao(ant1), versao(ant2), versao(ant3, status='draft')
retrato(v1, ana, 1234.56)
retrato(v2, None, 1000, nome='ANA VENDEDORA')          # planilha sem vínculo e sem acento
retrato(v3, ana, 777)
retrato(v1, g_norte, 9999.99, papel='gerente')
BASE = {k: {'total': 0, 'pago': 0, 'exclusao': 0} for k in
        ('movel', 'fixa', 'smartphone', 'eletronicos', 'essenciais', 'seguro', 'sva')}
BASE['movel'] = {'total': 2500, 'pago': 2300, 'exclusao': 200}
BASE['smartphone'] = {'total': 10500.5, 'pago': 10500.5, 'exclusao': 0}
chamadas = []


def base_falsa(nome, e_gerente=False, setor=None, urls=None, cache_suffix=None):
    chamadas.append((nome, e_gerente, setor, urls['base_pagamento'], cache_suffix))
    return BASE


mock.patch.object(cv, 'fetch_metas_por_pilar', base_falsa).start()


def ficha(c, p, mes=''):
    r = c.get(f'/quadro-hc/pessoa/{p.pk}/' + (f'?mes={mes}' if mes else ''))
    texto = re.sub(r'<[^>]+>', ' ', r.content.decode())
    return r, ' '.join(texto.replace('\xa0', ' ').split())


m1, m2, m3 = (f'{d:%Y-%m}' for d in (ant1, ant2, ant3))
r, x = ficha(csa, ana, m1)
t('a ficha abre', r.status_code == 200 and 'Ana Vendédora' in x, (r.status_code, x[:200]))
t('atingimento em % por pilar', '112%' in x and '87,3%' in x and '50%' in x and '150%' in x, x[:900])
t('receita por pilar e o total', 'R$ 2.500,00' in x and 'R$ 10.500,50' in x and 'R$ 13.000,50' in x, x[:900])
t('a receita vem da base de pagamento daquele mês', chamadas and chamadas[-1][1] is False
  and chamadas[-1][3] == 'https://exemplo.test/p' and m1.replace('-', '_') in chamadas[-1][4], chamadas)
t('remuneração do último mês e a soma do período', 'R$ 1.234,56' in x and 'R$ 2.234,56' in x, x)
t('o rascunho não entra no total: ainda não foi pago', '3.011,56' not in x and '2 meses, desde' in x, x)
t('o mês sem vínculo entra pelo nome, sem acento', 'R$ 1.000,00' in x)
t('o rascunho aparece marcado para o SUPERADMIN', 'R$ 777,00' in x and 'rascunho' in x.lower())
t('só os números dela', '9.999,99' not in x)

r, x = ficha(csa, g_norte, m1)
t('gerente: a receita é a da loja da planilha', chamadas[-1][1] is True and chamadas[-1][2] == 'ZZ NORTE', chamadas[-1])
t('a movimentação aplicada aparece no histórico do quadro', 'para a Loja ZZ Sul' in x, x[-600:])

r, x = ficha(csa, novato)
t('sem histórico, diz que não teve', r.status_code == 200 and 'Nenhum mês de comissão' in x and 'R$ 0,00' not in x, x)

print('== MÊS CORRENTE: OS NÚMEROS DE VENDAS ==')
comp = Competencia.objects.create(mes=mes1)
lm = LojaMeta.objects.create(nome='ZZ NORTE', chave='ZZNORTE', setor=norte, ativa=True, ordem=1)
MetaLoja.objects.create(competencia=comp, loja=lm, pilar='smartphone', meta=20000)
MetaConsultor.objects.create(competencia=comp, loja=lm, colaborador=ana, colaborador_nome='ANA', pilar='smartphone', meta=10000,
                             meta_loja=20000)
vd = Venda.objects.create(data_venda=timezone.now(), loja=norte, pdv_nome=norte.name, cliente_nome='ZZ', vendedor=ana, created_by=ana, cliente_cpf='39053344705')
VendaProduto.objects.create(venda=vd, nome_produto='IPHONE ZZ', categoria_slv='aparelho', valor_venda=4000, qtde=1)
from vendas import indicadores as ind  # noqa: E402
ind.tocar()
r, x = ficha(csa, ana)
t('abre no mês corrente quando há venda nele', 'em andamento' in x.lower() and 'R$ 4.000,00' in x, x[:900])
t('com a % da meta do mês', '40%' in x, x[:900])
t('e a remuneração já ganha continua no topo', 'R$ 1.234,56' in x)

MetaConsultor.objects.create(competencia=comp, loja=lm, colaborador=sem_venda, colaborador_nome='SV', pilar='smartphone', meta=500,
                             meta_loja=20000)
retrato(v1, sem_venda, 50)
ind.tocar()
r, x = ficha(csa, sem_venda)
t('mês corrente ainda sem venda: abre no último mês fechado', 'em andamento' not in x.lower() and '112%' in x, x[:600])
r, x = ficha(csa, sem_venda, f'{mes1:%Y-%m}')
t('e o mês corrente continua à mão', 'em andamento' in x.lower(), x[:600])

retrato(v1, coord, 90, papel='coordenador', **{'COMISSÃO_COO/SNP': 90})
do_coord = []
with mock.patch.object(cv, 'fetch_metas_por_pilar_coordenador', lambda nome, **k: do_coord.append(nome) or BASE):
    r, x = ficha(csa, coord, m1)
t('coordenador: a receita é buscada pelo nome completo, que é o que liga à coordenação', do_coord == ['Cora Da Carteira']
  and 'R$ 13.000,50' in x and 'da carteira' in x, (do_coord, x[:500]))
ZERADA = {k: {'total': 0, 'pago': 0, 'exclusao': 0} for k in BASE}
with mock.patch.object(cv, 'fetch_metas_por_pilar_coordenador', lambda nome, **k: ZERADA):
    r, x = ficha(csa, coord, m1)
t('coordenador sem coordenação ligada: diz o que falta, não "tente de novo"', 'ligar a coordenação' in x.lower()
  and 'tente de novo' not in x.lower() and 'Receita total' not in x, x[:700])

print('== QUEM VÊ O QUÊ ==')
r, x = ficha(crh, ana, m1)
t('RH com o quadro vê atingimento e receita', r.status_code == 200 and '112%' in x and 'R$ 2.500,00' in x, x[:500])
t('mas não a remuneração, que segue a regra do comissionamento', '1.234,56' not in x and '2.234,56' not in x
  and 'remuneração' in x.lower(), x)
t('nem o mês em rascunho', '777,00' not in x and 'rascunho' not in x.lower())
r, x = ficha(crh, ana, m3)
t('pedir o rascunho pela URL não abre', 'rascunho' not in x.lower(), x[:300])
t('sem acesso ao quadro: 403', ccur.get(f'/quadro-hc/pessoa/{ana.pk}/').status_code == 403)
t('pessoa que não existe: 404', csa.get('/quadro-hc/pessoa/999999/').status_code == 404)
t('mês inválido não derruba', ficha(csa, ana, 'abc')[0].status_code == 200)

CommissionSpreadsheetVersion.objects.filter(pk=v1.pk).update(somente_atingimentos=True)
r, x = ficha(csa, ana, m1)
t('"Somente atingimentos": fica a %, somem os R$ daquele mês', '112%' in x and '1.234,56' not in x and '2.500,00' not in x
  and 'Total recebido R$ 1.000,00' in x, x)
CommissionSpreadsheetVersion.objects.filter(pk=v1.pk).update(somente_atingimentos=False)

with mock.patch.object(cv, 'fetch_metas_por_pilar', side_effect=RuntimeError('fora do ar')):
    r, x = ficha(csa, ana, m1)
t('planilha fora do ar: a ficha abre e avisa', r.status_code == 200 and '112%' in x and 'não deu para ler a receita' in x.lower(), x[:700])

print(f'\n{ok} ok, {fail} falhas')
sys.exit(1 if fail else 0)
