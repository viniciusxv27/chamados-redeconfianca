"""Vendas: o resumo do resultado na abertura (/vendas/) e o detalhado por CN (/vendas/resultado/) — 14/12/2026.

Pedido: "Na parte inicial do sistema de lançar vendas, trazer o resumo do resultado do cara igual no painel de
resultados. Quando for CN traz o individual quando for Gerente da loja, coordenador da carteira" e "Criar detalhado
por CN".

Cobre: de quem é o número (CN → o dele; gerente → a loja; coordenador → a carteira; SUPERADMIN e "ver a rede" → tudo);
os cartões iguais aos do Painel Diário; o detalhado por CN (% de todos os pilares e a tabela por pilar, agrupada por
loja); ninguém sai do próprio recorte trocando loja ou CN na URL; nome e CPF do cliente nunca aparecem; falha no resumo
não derruba /vendas/; a visão "Por CN" do Detalhado do Painel. Banco descartável; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-resultado-'))
(PASTA / 'zz_vendas_resultado_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-resultado'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-resultado-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_resultado_settings'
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

HOJE = timezone.localdate()
MES = HOJE.replace(day=1)


def gente(login, nome, sobrenome, **kw):
    u = User.objects.create_user(username=f'zz.res.{login}', email=f'zz.res.{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name=sobrenome, **kw)
    AcessoVendas.objects.create(user=u, permissoes=['modulo.ver'])
    return u


s1, s2, s3 = (Sector.objects.create(name=f'Loja ZZ {n}') for n in ('Alfa', 'Beta', 'Gama'))
L = {}
for i, (s, nome) in enumerate(((s1, 'ALFA'), (s2, 'BETA'), (s3, 'GAMA'))):
    lm = LojaMeta.objects.create(nome=f'ZZ {nome}', chave=f'ZZ{nome}', setor=s, ativa=True, ordem=i)
    L[s.pk] = lm
K1, K2, K3 = (f'L{L[s.pk].pk}' for s in (s1, s2, s3))
ana, bia = gente('ana', 'Ana', 'Alfa', sector=s1), gente('bia', 'Bia', 'Alfa', sector=s1)
caio, dora = gente('caio', 'Caio', 'Beta', sector=s2), gente('dora', 'Dora', 'Gama', sector=s3)
ger = gente('ger', 'Gil', 'Gerente', sector=s1)
ger2 = gente('ger2', 'Gui', 'Operacional', sector=s1, job_title='GERENTE OPERACIONAL')
coord = gente('coord', 'Cora', 'Coordena', hierarchy='ADMIN')
adm = gente('adm', 'Adm', 'Super', hierarchy='SUPERADMIN')
rede = gente('rede', 'Rui', 'Rede', hierarchy='ADMIN')
AcessoVendas.objects.filter(user=rede).update(permissoes=['modulo.ver', 'rede.ver'])
sem = User.objects.create_user(username='zz.res.sem', email='zz.res.sem@exemplo-teste.local', password='S3nha!teste', first_name='Sem')
CommunicationGroup.objects.create(name='GERENTES', created_by=adm).members.add(ger)
Carteira.objects.create(nome='ZZ Carteira', coordenador=coord).lojas.add(s1, s2)

comp = Competencia.objects.create(mes=MES)
for s in (s1, s2, s3):
    MetaLoja.objects.create(competencia=comp, loja=L[s.pk], pilar='movel', meta=D('1000'))
for u, s, m in ((ana, s1, 600), (bia, s1, 400), (caio, s2, 1000), (dora, s3, 1000)):
    MetaConsultor.objects.create(competencia=comp, loja=L[s.pk], pilar='movel', colaborador=u, colaborador_nome=u.get_full_name(),
                                 meta=D(m), meta_loja=D('1000'))


def vende(u, s, valor):
    v = Venda.objects.create(loja=s, pdv_nome=s.name, vendedor=u, created_by=u, cliente_nome='Cliente Secreto ZZ',
                             cliente_cpf='52998224725', data_venda=timezone.now())
    VendaServico.objects.create(venda=v, servico='Controle 20GB', tipo_servico='ALTA', segmentacao='CONTROLE',
                                plano_novo='Controle 20GB', valor_plano=D(valor), numero_acesso='27999887766')


for u, s, valor in ((ana, s1, 111), (bia, s1, 222), (caio, s2, 333), (dora, s3, 444), (ana, s3, 50)):
    vende(u, s, valor)
ind.tocar()


def cli(u):
    c = Client()
    c.force_login(u)
    return c


def real(u):
    return pn.Ctx(HOJE, mr.escopo(User.objects.get(pk=u.pk))[1], hoje=HOJE).total()['movel']


print('De quem é o número')
for u, papel, soma, meta in ((ana, 'cn', 161, 600), (ger, 'gerente', 333, 1000), (ger2, 'gerente', 333, 1000),
                             (coord, 'coordenador', 666, 2000), (adm, 'rede', 1160, 3000), (rede, 'rede', 1160, 3000)):
    p = mr.escopo(User.objects.get(pk=u.pk))[0]
    c = real(u)
    t(f'{u.first_name}: {papel}, vendeu {soma} de {meta}', p == papel and c['real'] == soma and c['meta'] == meta, (p, c['real'], c['meta']))

print('Abertura de /vendas/')
html = {u.pk: cli(u).get('/vendas/').content.decode() for u in (ana, ger, coord, adm)}
t('CN vê "Meu resultado"', 'data-papel="cn"' in html[ana.pk] and '<h2>Meu resultado</h2>' in html[ana.pk])
t('gerente vê o resultado da loja', 'Resultado da minha loja' in html[ger.pk] and 'Zz Alfa' in html[ger.pk])
t('coordenador vê a carteira com 2 lojas', 'Resultado da minha carteira' in html[coord.pk] and html[coord.pk].count('<option value="l') == 2)
t('SUPERADMIN vê a rede', 'Resultado da rede' in html[adm.pk])
t('os 7 cartões de pilar, como no painel', all(h.count('class="vdi-pilar"') == 7 for h in html.values()), [h.count('class="vdi-pilar"') for h in html.values()])
t('o valor do CN está no cartão dele', 'R$ 161' in html[ana.pk] and 'R$ 600' in html[ana.pk])
# 29/12/2026: o valor dos outros aparece somente nos rankings do quadro principal (de serviços e de produtos, desde 02/01/2027).
fora = html[ana.pk]
for k in ('servicos', 'produtos'):
    i_ = fora.index(f'id="vdv-ranking_{k}"')
    fora = fora[:i_] + fora[fora.index('</article>', i_):]
t('CN não vê número da loja nem de colega fora dos rankings', 'R$ 333' not in fora and 'R$ 222' not in fora)
t('botão leva ao detalhado', all('/vendas/resultado/' in h for h in html.values()))
painel = cli(adm).get('/vendas/painel/resultados/').content.decode()
import re  # noqa: E402
from unittest import mock  # noqa: E402
reais = lambda h: set(re.findall(r'R\$ [\d.]+(?:,\d\d)?', h))  # noqa: E731
da_abertura = reais(html[adm.pk].split('data-pilar="movel"')[1].split('</button>')[0])
t('meta e realizado da abertura são os do Painel Diário', len(da_abertura) >= 3 and {'R$ 3.000,00', 'R$ 1.160,00'} <= da_abertura
  and {'R$ 3.000,00', 'R$ 1.160,00'} <= reais(painel.split('data-pilar="movel"')[1].split('</article>')[0]), da_abertura)
with mock.patch('vendas.abertura.montar', side_effect=ZeroDivisionError), mock.patch('vendas.views.logger'):
    r = cli(ana).get('/vendas/')
t('se a abertura falhar, /vendas/ abre sem ela', r.status_code == 200 and 'id="vdInicio"' not in r.content.decode())

print('Detalhado por CN')
h = cli(ger).get('/vendas/resultado/').content.decode()
t('gerente vê cada CN da loja', 'ANA ALFA' in h and 'BIA ALFA' in h)
t('e não vê CN de outra loja', 'CAIO BETA' not in h and 'DORA GAMA' not in h)
t('venda da Ana em outra loja não entra na da gerente', 'R$ 161' not in h and 'R$ 111' in h)
t('quadro com todos os pilares e tabela por pilar', 'Todos os pilares por CN' in h and 'Móvel por CN' in h and 'Faltam meta mês' in h)
t('nome do CN abre só ele', f'cn={ana.pk}' in h)
h = cli(ger).get(f'/vendas/resultado/?cn={ana.pk}').content.decode()
t('CN escolhido: só ele, por pilar e por serviço', 'Detalhado por pilar' in h and 'Receita por serviço' in h and 'Voltar para todos os CNs' in h)
h = cli(coord).get('/vendas/resultado/').content.decode()
t('coordenador vê as lojas da carteira e os CNs', all(x in h for x in ('ZZ ALFA', 'ZZ BETA', 'ANA ALFA', 'CAIO BETA')))
t('e nada de fora da carteira', 'ZZ GAMA' not in h and 'DORA GAMA' not in h)
h = cli(coord).get(f'/vendas/resultado/?loja={K2}').content.decode()
t('coordenador filtra uma loja da carteira', 'R$ 333' in h and 'Móvel por CN' in h and 'R$ 222' not in h)
h = cli(coord).get(f'/vendas/resultado/?loja={K1}&cn={ana.pk}').content.decode()
t('loja + CN: o filtro de loja continua marcado', f'<option value="{K1}" selected' in h and 'ANA ALFA' in h and 'R$ 111' in h)
h = cli(adm).get('/vendas/resultado/?pilar=movel').content.decode()
t('filtro de pilar mostra só a tabela dele', 'Móvel por CN' in h and 'Fixa por CN' not in h and 'Todos os pilares por CN' not in h)
h = cli(ana).get('/vendas/resultado/').content.decode()
t('CN vê o próprio detalhado, sem filtro de loja nem de CN', 'Detalhado por pilar' in h and 'name="cn"' not in h and 'name="loja"' not in h)

print('Ninguém sai do próprio recorte pela URL')
h = cli(ana).get(f'/vendas/resultado/?cn={bia.pk}&loja={K2}').content.decode()
t('CN pedindo outro CN continua no dele', 'ANA ALFA' in h and 'BIA ALFA' not in h and 'R$ 161' in h)
h = cli(ger).get(f'/vendas/resultado/?cn={caio.pk}&loja={K2}').content.decode()
t('gerente pedindo outra loja/CN continua na loja dele', 'CAIO BETA' not in h and 'ZZ BETA' not in h and 'R$ 333' in h)
h = cli(coord).get(f'/vendas/resultado/?cn={dora.pk}&loja={K3}').content.decode()
t('coordenador pedindo loja de fora continua na carteira', 'DORA GAMA' not in h and 'ZZ GAMA' not in h)
r = cli(sem).get('/vendas/resultado/')
t('sem Vendas liberado não abre', r.status_code == 302, r.status_code)
t('Painel Diário aberto para o gerente, na loja dele (28/12/2026)', cli(ger).get('/vendas/painel/').context['recorte'] == 'ZZ ALFA')
t('valores estranhos na URL não quebram', all(cli(adm).get(u).status_code == 200 for u in (
    '/vendas/resultado/?cn=abc&loja=x&pilar=y&data=lixo', '/vendas/resultado/?data=2030-01-01', '/vendas/resultado/?data=2026-01-10')))
vistas = [cli(u).get(x).content.decode() for u in (ana, ger, coord, adm) for x in ('/vendas/resultado/',)]
t('nome e CPF do cliente não aparecem', not any('Cliente Secreto' in h or '52998224725' in h for h in vistas))
t('nenhuma tag do template na tela', not any('{%' in h or '{#' in h for h in vistas + list(html.values())))
r = cli(ger).get('/vendas/resultado/', HTTP_X_PAINEL_PARCIAL='1')
t('atualização sozinha devolve só o miolo', r.content.decode().lstrip().startswith('<div id="pnConteudo"'))

print('Painel Diário · Detalhado (os CNs dentro da loja)')
h = cli(adm).get('/vendas/painel/detalhado/?visao=cn').content.decode()
t('agrupa por loja e lista os CNs', all(x in h for x in ('ZZ ALFA', 'ZZ GAMA', 'ANA ALFA', 'DORA GAMA', 'data-abre=', 'data-pai=')))

Competencia.objects.all().delete()
ind.tocar()
h = cli(ana).get('/vendas/').content.decode()
t('mês sem meta: avisa e mostra o vendido', 'ainda não foram cadastradas' in h and 'R$ 161' in h)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
