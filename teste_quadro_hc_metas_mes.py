"""/quadro-hc/ (01/12/2026): meta "Proporcional" (dias úteis), "Sem meta" e as metas do mês editáveis no quadro.

Pedido: "Nas metas, além de 100%, 80% e 60%, deve ter o 'Proporcional', aí deve abrir 'Proporcional de quantos
dias úteis' … 100% da meta dividido pela quantidade de DU × quantos dias úteis ela vai ficar. Deve ter também a
opção 'Sem Meta'. Após o fechamento da competência em /gestao-metas/, em /quadro-hc/ deve aparecer as metas de
cada um e ser possível quem mexe no quadro editar as metas de qualquer pilar de cada usuário manualmente e ir
informando se falta valor em meta para loja; sempre que editada e com a competência fechada, sincronizar o mês
em /power-bi/manage/metas/. Somente consegue editar em /quadro-hc/ a meta do mês."

O que este teste cobre:
- dias úteis do mês (segunda a sábado sem feriado nacional, Páscoa móvel);
- a divisão com percentual fracionário (proporcional) e 0 (sem meta), sempre fechando o total;
- o select do quadro: Proporcional exige os dias úteis, Sem meta grava, 100/80/60 continuam;
- a divisão do Gerenciamento de metas usa o proporcional e o sem meta;
- fechar a competência divide o que faltava (sem refazer o que já foi dividido);
- o quadro mostra as metas do mês só com a competência do mês fechada; edita, avisa falta/sobra,
  registra no histórico e sincroniza o mês no Power BI (PDV + CN, nome com acento da carga mantido,
  loja que o portal não tem fica como veio);
- só a meta do mês, só quem gerencia o quadro, Fixa só inteiro.
- (03/12/2026) "Ao Sincronizar as metas, deve lembrar das regras de meta de cada CN, 100%, 80%, 60%, sem Meta e
  Proporcional": regra trocada depois da divisão refaz a loja/pilar (no quadro, na edição à mão, na
  sincronização e na prévia/Importar metas); sem troca de regra, o valor acertado à mão fica.

Banco descartável (sqlite montado dos models); nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-metas-mes-'))
(PASTA / 'zz_metas_mes_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-mm'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-mm-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_metas_mes_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json
import random
from datetime import date
from decimal import Decimal

import requests
from django.contrib.auth import get_user_model
from django.utils import timezone

from gestao_metas import servicos as gm
from gestao_metas.models import HistoricoMeta, LojaMeta, MetaConsultor, MetaLoja
from power_bi.models import GoalEntry, GoalUpload
from quadro_hc import metas_mes
from quadro_hc import servicos as hc
from quadro_hc.dias_uteis import dias_uteis_do_mes, pascoa
from quadro_hc.models import AcessoQuadroHC, MetaProporcional
from users.models import Sector

User = get_user_model()
ok = fail = 0
D = Decimal


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print('  OK   ' + nome)
    else:
        fail += 1
        print('  FALHA ' + nome + ' ' + str(extra))


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome in ('get', 'post', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()

hoje = timezone.localdate()

print('\n== DIAS ÚTEIS ==')
t('Páscoa de 2026 = 05/04 e de 2027 = 28/03', pascoa(2026) == date(2026, 4, 5) and pascoa(2027) == date(2027, 3, 28))
t('dezembro/2026 tem 26 DU (seg–sáb, sem o Natal)', dias_uteis_do_mes(2026, 12) == 26, dias_uteis_do_mes(2026, 12))
t('novembro/2026 tem 23 DU (sem 02, 15 e 20/11)', dias_uteis_do_mes(2026, 11) == 23, dias_uteis_do_mes(2026, 11))
t('abril/2026 tira a Sexta-feira Santa (03/04) e Tiradentes', dias_uteis_do_mes(2026, 4) == 24, dias_uteis_do_mes(2026, 4))

print('\n== DIVISÃO COM PROPORCIONAL E SEM META ==')
# 3 consultores, meta 9.000, pesos 1 / 0,5 / 0 (soma 1,5 → 6.000 por peso): 6.000, 3.000 e 0 (regra de 07/12/2026).
r = gm.dividir_meta_loja(D('9000'), [('a', 100), ('b', D(100) * 13 / 26), ('c', 0)])
partes = {k: v for k, _p, v in r}
t('proporcional 13 de 26 DU = metade do de 100% (3.000)', partes['b'] == D('3000.00'), partes)
t('sem meta fica com 0', partes['c'] == D('0.00'))
t('o de 100% fica com 6.000 e fecha 9.000', partes['a'] == D('6000.00') and sum(partes.values()) == D('9000'))
r = gm.dividir_meta_loja(D('100'), [('a', 0), ('b', 0)])
t('todos sem meta: ninguém recebe (a falta aparece no quadro)', [v for _, _, v in r] == [0, 0])
r = gm.dividir_meta_loja(D('1000'), [('a', D('46.15')), ('b', 0), ('c', 80)])
partes = {k: v for k, _p, v in r}
t('sem cheio: divide pelo peso de cada um, sem meta fica com 0 e fecha', partes['b'] == 0
  and sum(partes.values()) == D('1000'), partes)
try:
    gm.dividir_meta_loja(100, [('a', -1)])
    t('percentual negativo é recusado', False)
except ValueError:
    t('percentual negativo é recusado', True)
sorteio = random.Random(5)
sempre = True
for _ in range(300):
    pcts = [sorteio.choice([100, 80, 60, 0, D(100) * sorteio.randint(1, 26) / 26]) for _ in range(sorteio.randint(1, 8))]
    total = D(sorteio.randint(0, 99999))
    soma = sum(v for _, _, v in gm.dividir_meta_loja(total, list(enumerate(pcts)), 0))
    if any(p > 0 for p in pcts) and soma != total:
        sempre = False
t('300 sorteios: com alguém com meta, a soma sempre fecha o total', sempre)

print('\n== SELECT DO QUADRO ==')
A = Sector.objects.create(name='Loja ZZ Alfá', adabas='ESD0267-911')
B = Sector.objects.create(name='Loja ZZ Beta', adabas='ESD0267-912')


def pessoa(username, setor, cargo, first_name, **kw):
    u = User.objects.create_user(username=username, email=f'{username}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=first_name, last_name='ZZ', sector=setor, job_title=cargo, **kw)
    if setor:
        u.sectors.add(setor)
    return u


def post_json(cliente, url, corpo):
    return cliente.post(url, json.dumps(corpo), content_type='application/json')


chefe = pessoa('zzmm.chefe', None, 'DIRETOR', 'Chefe', hierarchy='SUPERADMIN')
leitor = pessoa('zzmm.leitor', None, 'ANALISTA', 'Leitor')
AcessoQuadroHC.objects.create(user=leitor, papel=AcessoQuadroHC.VER, liberado_por=chefe)
ana = pessoa('zzmm.ana', A, 'CONSULTOR DE VENDAS', 'Ana')
bia = pessoa('zzmm.bia', A, 'CONSULTOR DE VENDAS', 'Bia')
caio = pessoa('zzmm.caio', A, 'CONSULTOR DE VENDAS', 'Caio')
gerente = pessoa('zzmm.ger', A, 'GERENTE DE VENDAS', 'Gerson')
davi = pessoa('zzmm.davi', B, 'CONSULTOR DE VENDAS', 'Davi')
cs, cl = Client(), Client()
cs.force_login(chefe)
cl.force_login(leitor)
du_mes = dias_uteis_do_mes(hoje.year, hoje.month)

html = cs.get('/quadro-hc/').content.decode()
trecho = html.split(f'data-meta-pct="{bia.id}"')[1][:2200]
t('o select tem Proporcional e Sem meta', 'value="PROPORCIONAL"' in trecho and 'value="SEM_META"' in trecho
  and 'Meta de 80%' in trecho)
t('"Proporcional de __ de __ DU" vem escondido, com os DU do mês sugeridos',
  f'data-meta-du="{bia.id}" hidden' in html and f'data-du-mes="{bia.id}" value="{du_mes}"' in html, du_mes)
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': bia.id, 'percentual': 'PROPORCIONAL'})
t('Proporcional sem os dias úteis é recusado', r.status_code == 400 and 'dias úteis' in r.json().get('erro', ''))
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': bia.id, 'percentual': 'PROPORCIONAL', 'dias_uteis': 30,
                                       'dias_uteis_mes': 26})
t('mais dias que o mês é recusado', r.status_code == 400)
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': bia.id, 'percentual': 'PROPORCIONAL', 'dias_uteis': '13',
                                       'dias_uteis_mes': '26'})
mp = MetaProporcional.objects.get(colaborador=bia)
t('Proporcional 13 de 26 DU grava modo e dias', r.status_code == 200 and mp.modo == 'PROPORCIONAL'
  and mp.dias_uteis == 13 and mp.dias_uteis_mes == 26, r.content[:300])
t('= 50% da meta cheia', mp.fator == 50 and r.json().get('fator') == 50 and r.json().get('escolha') == 'PROPORCIONAL')
t('a mensagem diz o proporcional', 'Proporcional · 13 de 26 DU' in r.json().get('msg', ''))
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': bia.id, 'percentual': 'PROPORCIONAL', 'dias_uteis': 10})
t('sem o total do mês, usa os DU do mês', MetaProporcional.objects.get(colaborador=bia).dias_uteis_mes == du_mes)
post_json(cs, '/quadro-hc/meta/', {'colaborador': bia.id, 'percentual': 'PROPORCIONAL', 'dias_uteis': 13,
                                   'dias_uteis_mes': 26})
html = cs.get('/quadro-hc/').content.decode()
trecho = html.split(f'data-meta-pct="{bia.id}"')[1][:2600]
t('ao recarregar: Proporcional escolhido, campos abertos com 13 de 26 e "= 50%"',
  'value="PROPORCIONAL" selected' in trecho and f'data-du="{bia.id}" value="13"' in trecho
  and f'data-du-mes="{bia.id}" value="26"' in trecho and '= 50% da meta' in trecho)
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': caio.id, 'percentual': 'SEM_META'})
t('Sem meta grava', r.status_code == 200 and MetaProporcional.objects.get(colaborador=caio).modo == 'SEM_META'
  and r.json().get('fator') == 0)
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': ana.id, 'percentual': '80'})
t('80% continua funcionando (e limpa o modo)', r.status_code == 200 and r.json().get('escolha') == '80'
  and MetaProporcional.objects.get(colaborador=ana).modo == '')
post_json(cs, '/quadro-hc/meta/', {'colaborador': ana.id, 'percentual': 100})
r = post_json(cl, '/quadro-hc/meta/', {'colaborador': ana.id, 'percentual': 'SEM_META'})
t('quem só vê não grava', r.status_code == 403)
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': gerente.id, 'percentual': 'SEM_META'})
t('gerente não tem meta de consultor', r.status_code == 400)
lista = {c['nome']: c for c in hc.consultores_da_loja(A)}
t('consultores da loja: Ana 100, Bia 50 (proporcional), Caio 0 (sem meta)',
  lista['Ana ZZ']['percentual'] == 100 and lista['Bia ZZ']['percentual'] == 50 and lista['Caio ZZ']['percentual'] == 0,
  {k: v['percentual'] for k, v in lista.items()})
from quadro_hc import exportar
q = hc.montar_quadro()
p_bia = [p for c in q['carteiras'] for b in c['lojas'] for p in b['pessoas'] if p['id'] == bia.id][0]
t('exportação mostra o rótulo do proporcional', exportar._valores('C', 'L', 'A', {'tipo': 'Pessoa', 'p': p_bia})[8]
  == 'Proporcional · 13 de 26 DU')

print('\n== DIVISÃO E FECHAMENTO ==')
loja_a = LojaMeta.objects.create(nome='ZZ ALFA', chave='ZZ ALFA', setor=A, regiao='ES', ordem=10)
loja_b = LojaMeta.objects.create(nome='ZZ BETA', chave='ZZ BETA', setor=B, regiao='ES', ordem=20)
loja_fora = LojaMeta.objects.create(nome='ZZ GAMA', chave='ZZ GAMA', regiao='ES', ordem=30)  # sem setor
mes = date(hoje.year, hoje.month, 1)
comp, _ = gm.abrir_competencia(mes, chefe)
MetaLoja.objects.filter(competencia=comp).delete()
for loja, pilar, meta, nova in ((loja_a, 'movel', '9000', None), (loja_a, 'sva', '3000', None),
                                (loja_a, 'fixa', '30', 30), (loja_b, 'movel', '1000', None)):
    MetaLoja.objects.create(competencia=comp, loja=loja, pilar=pilar, meta=D(meta), nova_meta=nova)
res = gm.dividir_e_gravar(comp, loja_a, 'movel', chefe)
movel = {m.colaborador_id: m for m in MetaConsultor.objects.filter(competencia=comp, loja=loja_a, pilar='movel')}
t('Salvar do Gerenciamento: Ana 6.000, Bia 3.000 (13/26 DU = peso 0,5), Caio 0 (sem meta)',
  movel[ana.id].meta == D('6000') and movel[bia.id].meta == D('3000') and movel[caio.id].meta == 0,
  {k: v.meta for k, v in movel.items()})
t('o percentual gravado é o arredondado (50) e a resposta vai em JSON',
  movel[bia.id].percentual == 50 and json.dumps(res) and res['itens'][1]['percentual'] == 50.0)
n_hist = HistoricoMeta.objects.filter(competencia=comp).count()
divididas = gm.fechar(comp, chefe)
comp.refresh_from_db()
t('fechar divide o que faltava (Alfa SVA e Fixa, Beta Móvel)', comp.fechada and divididas == 3, divididas)
t('… sem refazer o que já estava dividido', MetaConsultor.objects.get(pk=movel[ana.id].pk).meta == D('6000'))
t('Fixa dividida em inteiros (30 ÷ pesos 1,5 = 20 por peso: Bia 50% = 10, Caio 0, Ana 20)', sorted(MetaConsultor.objects.filter(
    competencia=comp, loja=loja_a, pilar='fixa').values_list('meta', flat=True)) == [0, 10, 20])
t('Beta: Davi fica com tudo', MetaConsultor.objects.get(competencia=comp, loja=loja_b, pilar='movel').meta == D('1000'))
t('fica no histórico como "Fechar competência"',
  HistoricoMeta.objects.filter(competencia=comp, origem='Fechar competência', campo='divisao_consultores').count() == 3)
t('loja sem setor não quebra o fechamento', not MetaConsultor.objects.filter(loja=loja_fora).exists())

print('\n== QUADRO: METAS DO MÊS ==')
# A carga do Power BI do mês já existe (planilha): a Alfa com acento, uma loja que o portal não tem e um CN antigo.
carga = GoalUpload.objects.create(year=mes.year, month=mes.month, fixa_as_percentage=True,
                                  source_file_name='ARQUIVO DE METAS.xlsx', uploaded_by=chefe)
PDV, CN = GoalEntry.SHEET_PDV_REAL, GoalEntry.SHEET_CN_REAL
GoalEntry.objects.create(upload=carga, sheet_type=PDV, store_name='ZZ ALFÁ', pilar='MOVEL', goal_value=D('8000'),
                         row_data={'PDV': 'ZZ ALFÁ', 'CN': 3, 'COORDENAÇÃO': 'GRANDE VITÓRIA'})
GoalEntry.objects.create(upload=carga, sheet_type=PDV, store_name='ZZ ALFÁ', pilar='SEGURO', goal_value=D('700'),
                         row_data={'PDV': 'ZZ ALFÁ', 'COORDENAÇÃO': 'GRANDE VITÓRIA'})
GoalEntry.objects.create(upload=carga, sheet_type=CN, store_name='ZZ ALFÁ', user_name='ANA  ZZ', pilar='MOVEL',
                         goal_value=D('1'), row_data={})
GoalEntry.objects.create(upload=carga, sheet_type=CN, store_name='ZZ ALFÁ', user_name='VELHO ZZ', pilar='SEGURO',
                         goal_value=D('5'), row_data={})
GoalEntry.objects.create(upload=carga, sheet_type=PDV, store_name='ZZ OUTRA', pilar='MOVEL', goal_value=D('4321'),
                         row_data={})

html = cs.get('/quadro-hc/').content.decode()
t('o topo mostra "Metas de <mês>" com a competência fechada', f'Metas de {metas_mes.MESES[mes.month - 1]}/{mes.year}' in html
  and 'competência fechada' in html)
bloco = html.split(f'data-metas-mes="{A.id}"')[1].split('</details>')[0]
t('o card da Alfa tem a tabela com os 7 pilares e um campo por consultor e pilar',
  bloco.count(f'data-mm-pessoa="{ana.id}"') == 7 and 'Eletrônicos' in bloco and 'Meta da loja' in bloco)
t('Ana: Móvel 6000 e Fixa 20 nos campos',
  f'value="6000" data-valor="6000"\n                       data-mm-pessoa="{ana.id}" data-mm-pilar="movel"' in bloco
  and f'value="20" data-valor="20"\n                       data-mm-pessoa="{ana.id}" data-mm-pilar="fixa"' in bloco)
t('Gerente não tem linha de meta', f'data-mm-pessoa="{gerente.id}"' not in bloco)
t('tudo distribuído: "fechou" e o selo verde', 'meta da loja distribuída' in bloco and 'mm-falta' not in bloco)
t('quem só vê o quadro vê os campos desabilitados',
  'disabled' in cl.get('/quadro-hc/').content.decode().split(f'data-mm-pessoa="{ana.id}"')[1][:200])

url = '/quadro-hc/meta-do-mes/'
r = post_json(cs, url, {'colaborador': ana.id, 'setor': A.id, 'pilar': 'movel', 'meta': '5.500',
                        'competencia': comp.codigo})
j = r.json()
t('editar Móvel da Ana para 5.500 grava', r.status_code == 200 and MetaConsultor.objects.get(
    competencia=comp, loja=loja_a, pilar='movel', colaborador=ana).meta == D('5500'), r.content[:300])
t('… e avisa que falta R$ 500 para a meta da loja', j.get('situacao') == 'falta' and j.get('falta') == 500.0
  and j.get('soma') == 8500.0, j)
t('… fica no histórico do Gerenciamento de metas', HistoricoMeta.objects.filter(
    competencia=comp, campo='meta_consultor', origem='Quadro de HC (à mão)', depois__contains='5500').exists())
carga.refresh_from_db()
pdv = {e.pilar: e for e in carga.entries.filter(sheet_type=PDV, store_name='ZZ ALFÁ')}
t('Power BI: a Alfa mantém o nome da carga (com acento) e a meta da loja do Gerenciamento',
  pdv['MOVEL'].goal_value == D('9000') and pdv['SVA'].goal_value == D('3000') and pdv['FIXA'].goal_value == 30, pdv)
t('… com CN e COORDENAÇÃO na linha', pdv['MOVEL'].row_data.get('COORDENAÇÃO') == 'GRANDE VITÓRIA'
  and pdv['MOVEL'].row_data.get('CN') == 2, pdv['MOVEL'].row_data)
t('… pilar que o Gerenciamento não tem fica como veio (Seguro 700)', pdv['SEGURO'].goal_value == D('700'))
cn = {(e.user_name, e.pilar): e for e in carga.entries.filter(sheet_type=CN, store_name='ZZ ALFÁ')}
t('CN: a Ana com o nome como estava na carga e o Móvel novo (5.500)', cn[('ANA  ZZ', 'MOVEL')].goal_value == D('5500'), cn)
t('CN: Bia (proporcional) com % CN 50%', cn[('BIA ZZ', 'MOVEL')].goal_value == D('3000')
  and cn[('BIA ZZ', 'MOVEL')].row_data.get('% CN') == '50%')
t('CN: sem meta (Caio, 0) não vira linha', not any(n == 'CAIO ZZ' for n, _p in cn))
t('CN: pilar não dividido fica como veio (Seguro do VELHO)', ('VELHO ZZ', 'SEGURO') in cn)
t('loja que o portal não tem fica como veio', carga.entries.get(store_name='ZZ OUTRA').goal_value == D('4321'))
t('Beta entra na carga (não estava)', carga.entries.filter(store_name='ZZ BETA', sheet_type=CN, user_name='DAVI ZZ').exists())
t('a carga marca a origem e o PCN do cadastro acompanha',
  'Quadro de HC' in carga.source_file_name and User.objects.get(pk=bia.pk).pcn == '50%')
t('resposta traz o resumo do Power BI', j.get('power_bi', {}).get('upload') == carga.id)

r = post_json(cs, url, {'colaborador': caio.id, 'setor': A.id, 'pilar': 'movel', 'meta': '1000,50'})
t('dar meta a quem estava sem (Caio 1.000,50) passa da loja', r.status_code == 200 and r.json()['situacao'] == 'sobra'
  and r.json()['sobra'] == 500.5 and r.json()['meta'] == '1000,50', r.content[:300])
r = post_json(cs, url, {'colaborador': caio.id, 'setor': A.id, 'pilar': 'movel', 'meta': ''})
t('campo vazio tira a meta do pilar', r.status_code == 200 and not MetaConsultor.objects.filter(
    competencia=comp, loja=loja_a, pilar='movel', colaborador=caio).exists())
r = post_json(cs, url, {'colaborador': ana.id, 'setor': A.id, 'pilar': 'fixa', 'meta': '2,5'})
t('Fixa só aceita inteiro', r.status_code == 400 and 'inteiro' in r.json().get('erro', ''))
r = post_json(cs, url, {'colaborador': ana.id, 'setor': A.id, 'pilar': 'movel', 'meta': '-3'})
t('meta negativa é recusada', r.status_code == 400)
r = post_json(cs, url, {'colaborador': ana.id, 'setor': A.id, 'pilar': 'movel', 'meta': '1', 'competencia': '2020-01'})
t('outro mês é recusado ("só a meta do mês")', r.status_code == 400 and 'Só a meta do mês' in r.json().get('erro', ''))
r = post_json(cl, url, {'colaborador': ana.id, 'setor': A.id, 'pilar': 'movel', 'meta': '1'})
t('quem só vê o quadro não edita (403)', r.status_code == 403)
r = post_json(cs, url, {'colaborador': ana.id, 'setor': A.id, 'pilar': 'xyz', 'meta': '1'})
t('pilar desconhecido é recusado', r.status_code == 400)
html = cs.get('/quadro-hc/').content.decode()
t('o topo e o card avisam a falta da Alfa', f'data-ir-metas="{A.id}"' in html and f'data-mm-tag="{A.id}"' in html
  and 'falta em Móvel' in html)
t('a tela leva o JS de gravação e a rota', "metaMes:" in html and 'atualizarPilar' in html)

print('\n== COMPETÊNCIA ABERTA OU DE OUTRO MÊS ==')
gm.reabrir(comp, chefe)
html = cs.get('/quadro-hc/').content.decode()
t('reaberta: o quadro não mostra as metas do mês', '<details class="metas-mes' not in html and 'class="card mm-topo' not in html)
r = post_json(cs, url, {'colaborador': ana.id, 'setor': A.id, 'pilar': 'movel', 'meta': '1'})
t('reaberta: editar é recusado', r.status_code == 400 and 'aberta' in r.json().get('erro', ''))
gm.fechar(comp, chefe)
with mock.patch.object(metas_mes, 'competencia_do_mes', lambda hoje=None: None):
    t('mês sem competência: nada aparece', '<details class="metas-mes' not in cs.get('/quadro-hc/').content.decode())

print('\n== REGRA DO CN MUDOU DEPOIS DA DIVISÃO (03/12/2026) ==')
from gestao_metas import power_bi_sync


def mc(loja, pilar, pessoa):
    return MetaConsultor.objects.filter(competencia=comp, loja=loja, pilar=pilar, colaborador=pessoa).first()


def metas(loja, pilar):
    return {m.colaborador_id: m.meta for m in MetaConsultor.objects.filter(competencia=comp, loja=loja, pilar=pilar)}


# Hoje: Ana 100%, Bia Proporcional 50%, Caio Sem meta. Móvel da Alfa: Ana 5.500 (à mão), Bia 3.000, Caio tirado.
r = power_bi_sync.sincronizar(comp, chefe)
t('sincronizar sem regra trocada não refaz nada', r['regras_refeitas'] == 0 and mc(loja_a, 'movel', ana).meta == D('5500'), r)

# Caio sai de "Sem meta" e vai para 100% no quadro, com a competência do mês fechada.
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': caio.id, 'percentual': '100'})
j = r.json()
t('trocar a regra no quadro refaz as metas da loja dele e avisa', r.status_code == 200 and j.get('metas_mes')
  and j['metas_mes']['refeitas'] == 2 and 'dividida de novo' in j.get('msg', ''), r.content[:400])
sva = metas(loja_a, 'sva')
t('SVA 3.000 refeito pela regra: pesos 2,5 → Ana e Caio (100%) 1.200, Bia 50% = 600',
  sva == {ana.id: D('1200'), bia.id: D('600'), caio.id: D('1200')}, sva)
t('Fixa 30 refeita em inteiros: pesos 2,5 → Ana e Caio 12, Bia 6 (fecha 30)',
  metas(loja_a, 'fixa') == {ana.id: 12, bia.id: 6, caio.id: 12}, metas(loja_a, 'fixa'))
t('o percentual gravado do Caio passa a 100', mc(loja_a, 'sva', caio).percentual == 100)
t('Móvel (ninguém com regra trocada nele) mantém o acerto à mão da Ana', mc(loja_a, 'movel', ana).meta == D('5500'))
t('fica no histórico como "Regra de meta do CN mudou"', HistoricoMeta.objects.filter(
    competencia=comp, origem=gm.ORIGEM_REGRAS, campo='divisao_consultores').count() == 2)
p_sva = next(p for p in j['metas_mes']['pilares'] if p['pilar'] == 'sva')
t('a resposta traz os campos e a conta da loja para a tela redesenhar',
  p_sva['setor'] == A.id and p_sva['campos'].get(str(caio.id)) == '1200' and p_sva['situacao'] == 'ok', p_sva)
cn = {(e.user_name, e.pilar): e for e in carga.entries.filter(sheet_type=CN, store_name='ZZ ALFÁ')}
t('Power BI: Caio entra no SVA com 1.200 e % CN 100%', ('CAIO ZZ', 'SVA') in cn
  and cn[('CAIO ZZ', 'SVA')].goal_value == D('1200') and cn[('CAIO ZZ', 'SVA')].row_data.get('% CN') == '100%', cn.keys())
t('Power BI: Ana no SVA com 1.200', cn[('ANA  ZZ', 'SVA')].goal_value == D('1200'))
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': caio.id, 'percentual': '100'})
t('mesma regra de novo: nada a refazer', r.status_code == 200 and r.json().get('metas_mes') is None)

# Regra trocada fora daqui (ex.: antes desta correção): Bia 50% → 80% sem passar pelo quadro.
MetaProporcional.objects.filter(colaborador=bia).update(modo='', percentual=80, dias_uteis=None, dias_uteis_mes=None)
r = post_json(cs, url, {'colaborador': ana.id, 'setor': A.id, 'pilar': 'movel', 'meta': '6500', 'competencia': comp.codigo})
movel = metas(loja_a, 'movel')
t('editar à mão com regra velha na loja: refaz pela regra (pesos 2,8: Bia 80% = 2.571,42, Caio 3.214,29) e grava o digitado (Ana 6.500)',
  r.status_code == 200 and movel == {ana.id: D('6500'), bia.id: D('2571.42'), caio.id: D('3214.29')}, (r.content[:200], movel))
t('… e a sincronização logo depois não desfaz o digitado', mc(loja_a, 'movel', ana).meta == D('6500'))
t('… a sincronização refez os outros pilares pela regra nova (SVA: Bia 857,14, Ana e Caio 1.071,43)',
  metas(loja_a, 'sva') == {ana.id: D('1071.43'), bia.id: D('857.14'), caio.id: D('1071.43')}, metas(loja_a, 'sva'))
cn = {(e.user_name, e.pilar): e for e in carga.entries.filter(sheet_type=CN, store_name='ZZ ALFÁ')}
t('Power BI e cadastro com a Bia em 80%', cn[('BIA ZZ', 'SVA')].goal_value == D('857.14')
  and cn[('BIA ZZ', 'MOVEL')].row_data.get('% CN') == '80%' and User.objects.get(pk=bia.pk).pcn == '80%')
r = power_bi_sync.sincronizar(comp, chefe)
t('sincronizar de novo: nada a refazer, o digitado fica', r['regras_refeitas'] == 0
  and mc(loja_a, 'movel', ana).meta == D('6500'))

# Gerenciamento de metas: a prévia do "Importar metas" já mostra a regra nova, sem gravar; o Importar grava.
MetaProporcional.objects.update_or_create(colaborador=caio, defaults={'percentual': 60, 'modo': ''})
prev = power_bi_sync.previa(comp, chefe)
alfa = next(x for x in prev['previa'] if x['loja'].id == loja_a.id)
caio_prev = next(c for c in alfa['consultores'] if c['nome'] == 'CAIO ZZ')
t('prévia: Caio 60% no SVA = 750 (Ana 1.250, Bia 1.000)', caio_prev['metas']['sva']['novo'] == D('750')
  and caio_prev['pct'] == 60, caio_prev)
t('prévia não grava nada', mc(loja_a, 'sva', caio).meta == D('1071.43') and mc(loja_a, 'sva', caio).percentual == 100)
power_bi_sync.importar(comp, chefe, [loja_a.id], {})
t('Importar metas grava pela regra nova', metas(loja_a, 'sva') == {ana.id: D('1250'), bia.id: D('1000'), caio.id: D('750')},
  metas(loja_a, 'sva'))
t('a tela do quadro tem o redesenho após trocar a regra', 'redesenharMetasMes(r.metas_mes)' in cs.get('/quadro-hc/').content.decode())

print('\n== % META DO CN TAMBÉM NO PRÓXIMO MÊS E QUEM FALTAVA NA DIVISÃO (03/12/2026) ==')
# Pedido: "Ao alterar a % meta de algum CN, deve sincronizar as metas e ja atualizar e refletir em
# /gestao-metas/ e /metas/". Próximo mês aberto, já dividido no Gerenciamento de metas.
prox_mes = date(mes.year + (mes.month == 12), mes.month % 12 + 1, 1)
comp2, _ = gm.abrir_competencia(prox_mes, chefe)
MetaLoja.objects.filter(competencia=comp2).delete()
MetaLoja.objects.create(competencia=comp2, loja=loja_a, pilar='sva', meta=D('3000'))
gm.dividir_e_gravar(comp2, loja_a, 'sva', chefe)


def metas2(pilar):
    return {m.colaborador_id: m.meta for m in MetaConsultor.objects.filter(competencia=comp2, loja=loja_a, pilar=pilar)}


t('próximo mês dividido pela regra de hoje (Ana 1.250, Bia 1.000, Caio 750)',
  metas2('sva') == {ana.id: D('1250'), bia.id: D('1000'), caio.id: D('750')}, metas2('sva'))
cargas_antes = GoalUpload.objects.filter(year=prox_mes.year, month=prox_mes.month).count()
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': bia.id, 'percentual': '100'})
j = r.json()
t('Bia 80% → 100%: o mês e o próximo (aberto) são refeitos e a mensagem diz onde',
  r.status_code == 200 and j.get('metas_mes') and len(j['metas_mes']['competencias']) == 2
  and 'Gerenciamento de metas' in j.get('msg', '') and 'ao fechar' in j.get('msg', ''), j)
t('/gestao-metas/ do próximo mês já com a Bia em 100% (pesos 2,6: Ana e Bia 1.153,85, Caio 692,30)',
  metas2('sva') == {ana.id: D('1153.85'), bia.id: D('1153.85'), caio.id: D('692.30')}, metas2('sva'))
t('competência aberta não vai ao Power BI (vai ao fechar)',
  GoalUpload.objects.filter(year=prox_mes.year, month=prox_mes.month).count() == cargas_antes)
cn = {(e.user_name, e.pilar): e for e in carga.entries.filter(sheet_type=CN, store_name='ZZ ALFÁ')}
t('mês fechado: /power-bi/metas/ com a Bia no SVA em 1.153,85 e % CN 100%', cn[('BIA ZZ', 'SVA')].goal_value == D('1153.85')
  and cn[('BIA ZZ', 'SVA')].row_data.get('% CN') == '100%', cn.get(('BIA ZZ', 'SVA')))

# CN que chegou à loja depois da divisão: trocar a % dele já o põe na divisão (nos dois meses).
duda = pessoa('zzmm.duda', A, 'CONSULTOR DE VENDAS', 'Duda')
t('Duda ainda fora da divisão', duda.id not in metas2('sva'))
r = post_json(cs, '/quadro-hc/meta/', {'colaborador': duda.id, 'percentual': '60'})
t('Duda 60%: entra na divisão do próximo mês (SVA 3.000, pesos 3,2: Ana e Bia 937,50, Duda e Caio 562,50)',
  r.status_code == 200 and metas2('sva') == {ana.id: D('937.50'), bia.id: D('937.50'), caio.id: D('562.50'), duda.id: D('562.50')},
  (r.content[:300], metas2('sva')))
t('… e no mês fechado também', mc(loja_a, 'sva', duda) is not None and mc(loja_a, 'sva', duda).percentual == 60)

print('\n== DESLIGADO NO MÊS AINDA RECEBE A META (30/12/2026) ==')
# Pedido: "Quando a pessoa estiver desligada e tiver saido esse mes eu ainda posso distribuir a meta com aquela pessoa".
from datetime import timedelta

from quadro_hc.dias_uteis import dias_uteis_entre


def desligar(u, dia):
    User.objects.filter(pk=u.pk).update(is_active=False, status=User.STATUS_INATIVO, demission_date=dia)


def trocar(u, escolha, cliente=cs, **extra):
    return post_json(cliente, '/quadro-hc/meta/', {'colaborador': u.id, 'percentual': escolha, **extra})


gestor = pessoa('zzmm.gestor', None, 'ANALISTA', 'Gestor')
AcessoQuadroHC.objects.create(user=gestor, papel=AcessoQuadroHC.GERENCIAR, liberado_por=chefe)
cg = Client()
cg.force_login(gestor)
desligar(duda, hoje)
antes_mes = {p: metas(loja_a, p) for p in ('movel', 'sva', 'fixa')}
r = power_bi_sync.sincronizar(comp, chefe)
t('desligar não mexe na divisão: sincronizar não refaz nada', r['regras_refeitas'] == 0
  and antes_mes == {p: metas(loja_a, p) for p in ('movel', 'sva', 'fixa')}, r)
html = cs.get('/quadro-hc/').content.decode()
linha = html.split(f'data-meta-pct="{duda.id}"')
t('o SUPERADMIN vê a escolha da meta de quem saiu, com a regra dela (60%)', len(linha) == 3
  and 'value="60" selected' in linha[1][:1200] and 'ainda pode receber a meta deste mês' in html, len(linha))
t('na tabela de metas do mês ela aparece como desligada, com a data', f'desligado em {hoje:%d/%m}' in html
  and 'não está mais na loja' not in html.split(f'data-metas-mes="{A.id}"')[1].split('</details>')[0])
hg = cg.get('/quadro-hc/').content.decode()
t('quem gerencia e não é SUPERADMIN segue sem ver o desligado na lista', f'data-meta-pct="{duda.id}"' not in hg
  and 'desligado em' not in hg and f'data-meta-pct="{ana.id}"' in hg)

r = trocar(caio, '100')
t('outra regra muda na loja: quem saiu continua na divisão do mês (pesos 3,6: 833,33 e Duda 60% = 500)',
  metas(loja_a, 'sva') == {ana.id: D('833.34'), bia.id: D('833.33'), caio.id: D('833.33'), duda.id: D('500')}, metas(loja_a, 'sva'))
t('… mas não na do mês seguinte (Ana, Bia e Caio 1.000)',
  metas2('sva') == {ana.id: D('1000'), bia.id: D('1000'), caio.id: D('1000')}, metas2('sva'))
cn = {(e.user_name, e.pilar): e for e in carga.entries.filter(sheet_type=CN, store_name='ZZ ALFÁ')}
t('… e segue no Power BI do mês', cn[('DUDA ZZ', 'SVA')].goal_value == D('500'))
r = trocar(duda, 'SEM_META')
t('Sem meta tira quem saiu e a parte dela vai para os outros', r.status_code == 200
  and metas(loja_a, 'sva') == {ana.id: D('1000'), bia.id: D('1000'), caio.id: D('1000'), duda.id: 0}
  and f'desligado em {hoje:%d/%m}' in r.json()['msg'], (metas(loja_a, 'sva'), r.content[:300]))
t('… e do Power BI também', not carga.entries.filter(sheet_type=CN, user_name='DUDA ZZ', pilar='SVA').exists())
r = trocar(duda, 'PROPORCIONAL', dias_uteis=13, dias_uteis_mes=26)
t('Proporcional 13 de 26 DU: volta para a divisão com metade (pesos 3,5)', metas(loja_a, 'sva')[duda.id] == D('428.57')
  and sum(metas(loja_a, 'sva').values()) == D('3000'), metas(loja_a, 'sva'))

# Saiu neste mês e nunca esteve na divisão: não entra sozinho; entra quando alguém dá meta a ele.
edu = pessoa('zzmm.edu', A, 'CONSULTOR DE VENDAS', 'Edu')
desligar(edu, hoje)
html = cs.get('/quadro-hc/').content.decode()
trecho = html.split(f'data-meta-pct="{edu.id}"')[1][:2200]
t('fora da divisão aparece como "Sem meta"', 'value="SEM_META" selected' in trecho)
sugestao = dias_uteis_entre(mes, hoje)
t('o Proporcional já sugere os dias úteis até a saída', f'data-du="{edu.id}" value="{sugestao or ""}"' in trecho, (sugestao, trecho[-900:]))
t('e tem linha na tabela de metas para digitar valor', html.count(f'data-mm-pessoa="{edu.id}"') == 7)
trocar(caio, '80')
t('mudar a regra de outro não põe ele na divisão', edu.id not in metas(loja_a, 'sva'))
r = trocar(edu, '100')
sva = metas(loja_a, 'sva')
t('dar 100% a quem saiu: entra em todos os pilares divididos da loja', r.status_code == 200 and edu.id in sva
  and sva[edu.id] == sva[bia.id] and edu.id in metas(loja_a, 'fixa') and edu.id in metas(loja_a, 'movel')
  and sum(sva.values()) == D('3000'), (sva, r.content[:300]))
t('… sem entrar no mês seguinte', edu.id not in metas2('sva'))
r = post_json(cs, url, {'colaborador': edu.id, 'setor': A.id, 'pilar': 'sva', 'meta': '100'})
t('e o valor dele num pilar pode ser digitado', r.status_code == 200 and metas(loja_a, 'sva')[edu.id] == D('100'), r.content[:200])

# Quem não pode: saiu noutro mês, não é consultor.
velho = pessoa('zzmm.velho', A, 'CONSULTOR DE VENDAS', 'Velho')
desligar(velho, mes - timedelta(days=1))
r = trocar(velho, '100')
t('quem saiu no mês passado é recusado', r.status_code == 400 and 'mês da saída' in r.json()['erro']
  and velho.id not in metas(loja_a, 'sva'), r.content[:200])
desligar(gerente, hoje)
t('gerente desligado não tem meta de consultor', trocar(gerente, '100').status_code == 400
  and f'data-meta-pct="{gerente.id}"' not in cs.get('/quadro-hc/').content.decode())
t('quem só vê não grava', trocar(edu, '60', cliente=cl).status_code == 403)

# Loja ainda não dividida no mês (competência aberta): só entra quem ganhou meta depois de sair.
gm.reabrir(comp, chefe)
fabi = pessoa('zzmm.fabi', B, 'CONSULTOR DE VENDAS', 'Fabi')
gil = pessoa('zzmm.gil', B, 'CONSULTOR DE VENDAS', 'Gil')
desligar(fabi, hoje)
desligar(gil, hoje)
MetaConsultor.objects.filter(competencia=comp, loja=loja_b).delete()
r = trocar(fabi, '100')
t('sem divisão ainda: a meta fica escolhida e a mensagem avisa', r.status_code == 200
  and 'Entra quando a meta da loja' in r.json()['msg'], r.content[:300])
gm.fechar(comp, chefe)
t('ao fechar: Davi e Fabi dividem; Gil, que ninguém escolheu, fica fora', metas(loja_b, 'movel') == {davi.id: D('500'), fabi.id: D('500')},
  metas(loja_b, 'movel'))
gm.reabrir(comp, chefe)
gm.dividir_e_gravar(comp, loja_b, 'movel', chefe)
t('o Salvar do Gerenciamento de metas mantém a Fabi', metas(loja_b, 'movel') == {davi.id: D('500'), fabi.id: D('500')})
t('o HC da loja continua contando só quem está nela', hc.quantidade_de_consultores_por_setor().get(B.id) == 1)
gm.fechar(comp, chefe)

print('\n{} ok, {} falha(s)'.format(ok, fail))
sys.exit(1 if fail else 0)
