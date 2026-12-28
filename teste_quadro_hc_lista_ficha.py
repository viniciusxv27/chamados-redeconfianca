"""Quadro de HC (28/12/2026): o rascunho de movimentações, de todos que gerenciam, conferido uma a uma, e a ficha da pessoa ao clicar no nome.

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
from acess.models import Solicitacao  # noqa: E402
from vendas.models import CompraVivoGo, Venda, VendaProduto  # noqa: E402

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


def manda(c, url, corpo=None):
    r = c.post(f'/quadro-hc/{url}', json.dumps(corpo or {}), content_type='application/json')
    return r.status_code, r.json()


def lista(c):
    r = c.get('/quadro-hc/rascunho/')
    return r.status_code, (r.json()['itens'] if r.status_code == 200 else None)


def loja_de(u):
    return User.objects.get(pk=u.pk).sector_id


print('== O RASCUNHO FICA NO SERVIDOR E TODOS QUE GERENCIAM VEEM ==')
vai = {'colaborador': g_norte.pk, 'novo_setor': sul.pk, 'data': hoje.isoformat(), 'observacao': 'zz obs'}
vem = {'colaborador': g_sul.pk, 'novo_setor': norte.pk, 'data': hoje.isoformat()}
st, d = manda(csa, 'rascunho/salvar/', vai)
r1 = MovimentacaoHC.objects.get()
t('salvar o rascunho não mexe no cadastro', st == 200 and r1.situacao == 'RASCUNHO' and loja_de(g_norte) == norte.pk, d)
t('nem abre pedido no Acess', not Solicitacao.objects.exists())
st, itens = lista(crh)
t('outra pessoa que gerencia vê o rascunho, e de quem é', st == 200 and len(itens) == 1 and itens[0]['por'] == 'ZZ Super'
  and itens[0]['meu'] is False and itens[0]['dados']['novo_setor'] == sul.pk and itens[0]['dados']['observacao'] == 'zz obs', itens)
t('para quem fez, é o dele', lista(csa)[1][0]['meu'] is True)
leitor = pessoa('zz.lei', 'Leo', 'Leitor', setor=sul, hierarchy='ADMIN')
AcessoQuadroHC.objects.create(user=leitor, papel='VER')
clei = cliente(leitor)
t('quem só vê o quadro não recebe rascunho', lista(clei)[0] == 403 and lista(ccur)[0] == 403)
t('nem grava', manda(clei, 'rascunho/salvar/', vem)[0] == 403 and manda(clei, f'rascunho/{r1.pk}/confirmar/')[0] == 403)
st, d = manda(crh, 'rascunho/salvar/', {**vai, 'novo_cargo': 'GERENTE OPERACIONAL'})
t('a mesma pessoa não ganha um segundo rascunho', st == 400 and 'ZZ Super' in d['erro'] and MovimentacaoHC.objects.count() == 1, d)
st, d = manda(crh, 'rascunho/salvar/', {**vai, 'id': r1.pk, 'observacao': 'mudei'})
r1.refresh_from_db()
t('outra pessoa pode alterar, e fica o nome de quem alterou', st == 200 and r1.observacao == 'mudei' and r1.criado_por_id == sa.pk
  and lista(csa)[1][0]['alterado_por'] == 'Rita Humanos', lista(csa))

print('== A SIMULAÇÃO CONTA COM O RESTO DO RASCUNHO ==')
st, s1 = manda(csa, 'simular/', {**vai, 'com_rascunhos': True, 'id': r1.pk})
t('sozinha, a troca avisa que a loja fica sem gerente', st == 200 and any('sem gerente' in a for a in s1['avisos']), s1)
st, d = manda(crh, 'rascunho/salvar/', vem)
r2 = MovimentacaoHC.objects.get(colaborador=g_sul)
st, s2 = manda(csa, 'simular/', {**vai, 'com_rascunhos': True, 'id': r1.pk})
depois = {b['loja']: b for b in s2['impacto']}
t('com a outra metade da troca no rascunho, não avisa mais', not any('sem gerente' in a or 'já está' in a for a in s2['avisos']), s2['avisos'])
t('e a conta das lojas já inclui a outra', depois[norte.name]['total_antes'] == depois[norte.name]['total_depois'] + 1, depois[norte.name])
st, s3 = manda(csa, 'simular/', vai)
t('o app, que não usa rascunho, simula como sempre', any('sem gerente' in a for a in s3['avisos']), s3['avisos'])
MovimentacaoHC.objects.filter(pk=r2.pk).update(data=hoje + timedelta(days=20))
st, s4 = manda(csa, 'simular/', {**vai, 'com_rascunhos': True, 'id': r1.pk})
t('rascunho com data depois não entra na conta', any('sem gerente' in a for a in s4['avisos']), s4['avisos'])
MovimentacaoHC.objects.filter(pk=r2.pk).update(data=hoje)

print('== RASCUNHO NÃO É MOVIMENTAÇÃO ==')
ctx = csa.get('/quadro-hc/').context
t('não aparece em futuras nem no histórico', not ctx['futuras'] and not ctx['historico'])
q = qs.montar_quadro(hoje)
t('nem muda a conta oficial (foto das 23h e planilha)', {b['setor'].name if hasattr(b['setor'], 'name') else b['setor']['name']: b['total']
  for x in q['carteiras'] for b in x['lojas']}[norte.name] == 3)
t('não gera lembrete', qs.enviar_lembretes(hoje) in ((0, 0), None, {}) or not MovimentacaoHC.objects.exclude(lembrete_dia_em=None).exists())
t('não dá para aplicar pelo caminho das agendadas', manda(csa, f'movimentacao/{r1.pk}/aplicar/')[0] == 400)

print('== CONFIRMAR, RECUSAR, DESCARTAR ==')
st, d = manda(crh, f'rascunho/{r1.pk}/confirmar/')
r1.refresh_from_db()
t('outra pessoa confirma: aplica no cadastro', st == 200 and r1.situacao == 'APLICADA' and loja_de(g_norte) == sul.pk, d)
t('fica registrado quem fez e quem confirmou', r1.criado_por_id == sa.pk and r1.aplicado_por_id == rh.pk)
t('só ela: o outro rascunho segue esperando', loja_de(g_sul) == sul.pk and [x['k'] for x in lista(csa)[1]] == [r2.pk])
st, d = manda(csa, f'rascunho/{r1.pk}/confirmar/')
t('confirmar de novo avisa quem já tratou', st == 400 and 'Rita Humanos' in d['erro'], d)
st, d = manda(csa, f'rascunho/{r2.pk}/recusar/')
r2.refresh_from_db()
t('recusar não mexe no cadastro e fica no histórico', st == 200 and r2.situacao == 'CANCELADA' and r2.cancelado_por_id == sa.pk
  and loja_de(g_sul) == sul.pk and not lista(csa)[1], d)
st, d = manda(csa, f'rascunho/{r2.pk}/recusar/')
t('recusar de novo avisa', st == 400, d)
manda(csa, 'rascunho/salvar/', {'colaborador': ana.pk, 'novo_cargo': 'GERENTE OPERACIONAL', 'data': (hoje + timedelta(days=5)).isoformat()})
manda(crh, 'rascunho/salvar/', {'colaborador': novato.pk, 'novo_setor': sul.pk, 'data': hoje.isoformat()})
st, d = manda(csa, 'rascunho/descartar/')
t('descartar tira só os meus', st == 200 and [x['dados']['colaborador'] for x in lista(csa)[1]] == [novato.pk], lista(csa))
futuro = MovimentacaoHC(colaborador=ana, data=hoje + timedelta(days=5), novo_cargo='GERENTE OPERACIONAL')
st, d = manda(csa, 'rascunho/salvar/', {'colaborador': ana.pk, 'novo_cargo': 'GERENTE OPERACIONAL', 'data': futuro.data.isoformat()})
st, d = manda(crh, f"rascunho/{d['item']['k']}/confirmar/")
t('com data futura, confirmar agenda', st == 200 and MovimentacaoHC.objects.filter(colaborador=ana, situacao='AGENDADA').count() == 1, d)
User.objects.filter(pk=novato.pk).update(sector=sul)
st, d = manda(csa, f"rascunho/{lista(csa)[1][0]['k']}/confirmar/")
t('se o cadastro já mudou por fora, confirmar explica e não grava', st == 400 and 'Nada muda' in d['erro'] and len(lista(csa)[1]) == 1, d)
User.objects.filter(pk=novato.pk).update(sector=norte)
v = csa.get('/quadro-hc/rascunho/').json()['versao']
manda(csa, f"rascunho/{lista(csa)[1][0]['k']}/confirmar/")
t('a versão muda quando alguém grava (a tela dos outros avisa)', csa.get('/quadro-hc/rascunho/').json()['versao'] != v)
MovimentacaoHC.objects.all().delete()
User.objects.filter(pk__in=[g_norte.pk, novato.pk]).update(sector=norte)

print('== A TELA ==')
manda(crh, 'rascunho/salvar/', vem)
html = csa.get('/quadro-hc/').content.decode()
t('o rascunho dos outros já vem com a página', '"por": "Rita Humanos"' in html)
t('a barra do rascunho está na página', 'id="listaMov"' in html and 'Revisar e salvar' in html)
t('a gaveta de conferência tem as três escolhas', 'id="gavetaRevisao"' in html
  and all(f'id="{i}"' in html for i in ('rvConfirmar', 'rvRecusar', 'rvAlterar')))
t('a movimentação vai para a lista em vez de gravar', 'Guardar no rascunho' in html and 'Confirmar e aplicar' in html)
t('o nome da pessoa abre a ficha, na tabela e no cartão', html.count(f'data-ver-pessoa="{ana.pk}"') == 2,
  html.count(f'data-ver-pessoa="{ana.pk}"'))
scripts = re.findall(r'<script>(.*?)</script>', html, re.S)
alvo = next(x for x in scripts if 'hc-dados' in x)
arq = PASTA / 'tela.js'
arq.write_text(alvo)
r = subprocess.run(['node', '--check', str(arq)], capture_output=True, text=True)
t('o JavaScript da tela compila', r.returncode == 0, r.stderr[:400])
html_l = clei.get('/quadro-hc/').content.decode()
t('quem só vê não tem a lista, mas abre a ficha', 'id="listaMov"' not in html_l and f'data-ver-pessoa="{ana.pk}"' in html_l
  and 'Rita Humanos", "alterado' not in html_l and '"rascunhos": []' in html_l)
MovimentacaoHC.objects.all().delete()

manda(csa, 'movimentar/', vai)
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


def go(chave, vendedor, pilar, receita, dia=None, pdv='ZZ Norte', venda=None):
    CompraVivoGo.objects.create(chave=chave, tipo='P', id_venda=venda or chave, data_venda=dia or hoje, pdv=pdv, vendedor=vendedor,
                                pilar=pilar, receita=receita, qtd=1)


# O Vivo GO tem todas as vendas; no portal, em dezembro, só um terço dos consultores lançava (28/12/2026).
go('g1', 'ANA VENDEDORA', 'Smartphone', 6000)
go('g2', 'ANA VENDEDORA', 'Smartphone', 1500)
go('g3', 'ANA VENDEDORA', 'Smartphone', 99999, dia=ant1)
go('g4', 'ANA VENDEDORA', 'Erro', 88888)
go('g5', 'ANA VENDEDORA', 'Fixa', 120)
go('g6', 'ANA VENDEDORA', 'Fixa', 130)
go('g7', 'OUTRA DA LOJA', 'Smartphone', 2500)
go('g8', 'OUTRA DE FORA', 'Smartphone', 70000, pdv='ZZ SUL')
MetaConsultor.objects.create(competencia=comp, loja=lm, colaborador=ana, colaborador_nome='ANA', pilar='fixa', meta=4, meta_loja=8)
ind.tocar()
r, x = ficha(csa, ana)
t('mês corrente: a receita vem do Vivo GO, só a dela e só do mês', 'em andamento' in x.lower() and 'R$ 7.500,00' in x
  and 'R$ 4.000,00' not in x and '99.999' not in x and '88.888' not in x, x[:900])
t('com a % da meta do mês', '75%' in x, x[:900])
t('a Fixa conta por venda, contra a meta em quantidade', '2 un.' in x and '50%' in x, x[:900])
t('e diz de onde vem e até que dia', 'Vivo GO' in x and f'{hoje:%d/%m}' in x, x[:700])
r, x = ficha(csa, g_norte)
t('gerente: a loja inteira', 'R$ 10.000,00' in x and '50%' in x and 'da loja' in x, x[:900])
r, x = ficha(csa, ana)
t('e a remuneração já ganha continua no topo', 'R$ 1.234,56' in x)

MetaConsultor.objects.create(competencia=comp, loja=lm, colaborador=sem_venda, colaborador_nome='SV', pilar='smartphone', meta=500,
                             meta_loja=20000)
retrato(v1, sem_venda, 50)
ind.tocar()
r, x = ficha(csa, sem_venda)
t('sem venda dele no Vivo GO: abre no último mês fechado', 'em andamento' not in x.lower() and '112%' in x, x[:600])
r, x = ficha(csa, sem_venda, f'{mes1:%Y-%m}')
t('e o mês corrente continua à mão, dizendo que não achou venda no nome', 'em andamento' in x.lower()
  and 'nenhuma venda' in x.lower(), x[:600])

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

print('== A FOTO NA FICHA ==')
html_f = csa.get(f'/quadro-hc/pessoa/{ana.pk}/').content.decode()
t('sem foto, mostra as iniciais', 'fic-foto' in html_f and '>AV<' in html_f and '<img' not in html_f, html_f[:500])
User.objects.filter(pk=ana.pk).update(profile_picture='users/zz/ana.jpg')
html_f = clei.get(f'/quadro-hc/pessoa/{ana.pk}/').content.decode()
t('com foto, mostra a foto dela para quem só vê também', 'users/zz/ana.jpg"' in html_f and 'alt="Foto de Ana Vendédora"' in html_f, html_f[:500])
t('se o arquivo não abrir, ficam as iniciais', '>AV<' in html_f and 'onerror="this.remove()"' in html_f)

print(f'\n{ok} ok, {fail} falhas')
sys.exit(1 if fail else 0)
