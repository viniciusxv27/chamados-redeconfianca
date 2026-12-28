"""/vendas/clientes/: "Criar orçamento" em cada cliente e os nomes em maiúsculas (28/12/2026).

Pedido: "Em cada Cliente coloque um botão "Criar orçamento", deve ser usado para /orcamentos/" e
"Todos os nomes devem ser padronizados Uppercase".

Cobre: o botão na lista e na ficha (só para quem usa os Orçamentos), o /orcamentos/ que abre com o nome e o
WhatsApp do cliente, o recorte (cliente de outra loja não é revelado), o cliente sem telefone, o nome em
maiúsculas na gravação pelo portal, na base do Vivo GO e nos cadastros antigos.

Roda num sqlite descartável; nenhuma mensagem sai.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-cli-orc-'))
(PASTA / 'zz_cli_orc_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-clio'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-clio-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_cli_orc_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ.setdefault('RC_SEM_TAREFAS_DIARIAS', '1')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import requests
from django.contrib.auth import get_user_model

from core import evolution
from users.models import Sector
from vendas import slv, vivogo
from vendas.models import AcessoVendas, Cliente, CompraVivoGo, Orcamento, RegistroAlteracao, SincronizacaoVivoGo, Venda

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for _n in ('get', 'post', 'request'):
    mock.patch.object(requests, _n, sem_rede).start()
mock.patch.object(evolution, 'enviar_texto', sem_rede).start()

import datetime as dt
from decimal import Decimal as D

from django.utils import timezone

norte = Sector.objects.create(name='Loja ZZ Norte')
sul = Sector.objects.create(name='Loja ZZ Sul')
escritorio = Sector.objects.create(name='ZZ Escritório')


def usuario(nome, setor, hierarquia='PADRAO', funcoes=None):
    u = User.objects.create_user(username=f'zzc.{nome}', email=f'zzc.{nome}@exemplo-teste.local', password='S3nha!teste',
                                 first_name='ZZC', last_name=nome.capitalize(), sector=setor, hierarchy=hierarquia)
    if funcoes:
        AcessoVendas.objects.create(user=u, permissoes=funcoes)
    c = Client()
    c.force_login(u)
    return u, c


chefe, cs = usuario('chefe', escritorio, 'SUPERADMIN')
vera, cv = usuario('vera', norte, funcoes=['modulo.ver', 'clientes.ver', 'vendas.lancar'])
sem, csem = usuario('semorc', escritorio, funcoes=['modulo.ver', 'clientes.ver'])
soorc, co = usuario('soorc', norte)

ana = Cliente.objects.create(cpf='90000000001', nome='zz Ana José da Conceição', telefone='27998765432')
bia = Cliente.objects.create(cpf='90000000002', nome='ZZ BIA', telefone='', linha='27987651234', origem='VIVOGO')
caio = Cliente.objects.create(cpf='90000000003', nome='ZZ CAIO', telefone='')
dora = Cliente.objects.create(cpf='90000000004', nome='ZZ DORA', telefone='27991112222')
eva = Cliente.objects.create(cpf='90000000005', nome='ZZ EVA', telefone='27993334444', linha='27995556666')
for c, loja in ((ana, norte), (bia, norte), (caio, norte), (eva, norte), (dora, sul)):
    Venda.objects.create(loja=loja, pdv_nome=loja.name, vendedor=chefe, created_by=chefe, cliente=c, cliente_nome=c.nome,
                         data_venda=timezone.now())


def html(cliente, url):
    r = cliente.get(url)
    return r.content.decode() if r.status_code == 200 else f'[{r.status_code}] {getattr(r, "url", "")}'


def campo(h, id_):
    import html as _h
    import re
    achado = re.search(r'<input id="%s"[^>]*value="([^"]*)"' % id_, h)
    return _h.unescape(achado.group(1)) if achado else None


print('== BOTÃO ==')
h = html(cv, '/vendas/clientes/')
t('a lista tem "Criar orçamento" em cada cliente', h.count('Criar orçamento') >= 4
  and all(f'/orcamentos/?cliente={c.pk}"' in h for c in (ana, bia, caio, eva)), h[:200])
t('o CPF não vai no endereço do orçamento', '/orcamentos/?cliente=9000' not in h)
t('a linha continua abrindo a ficha', f'/vendas/clientes/{ana.cpf}/' in h)
h = html(cv, f'/vendas/clientes/{ana.cpf}/')
t('a ficha também tem o botão', f'/orcamentos/?cliente={ana.pk}"' in h and 'Criar orçamento' in h, h[:200])
h = html(csem, '/vendas/clientes/')
t('quem não usa os Orçamentos não vê o botão', 'Criar orçamento' not in h and '[' != h[0], h[:200])
h = html(cs, '/vendas/clientes/')
t('SUPERADMIN vê o botão em todos', f'/orcamentos/?cliente={dora.pk}"' in h)

print('== ORÇAMENTO JÁ PREENCHIDO ==')
h = html(cv, f'/orcamentos/?cliente={ana.pk}')
t('abre com o nome em maiúsculas e o WhatsApp', campo(h, 'orcNome') == 'ZZ ANA JOSÉ DA CONCEIÇÃO'
  and slv.so_digitos(campo(h, 'orcNumero')) == '27998765432', (campo(h, 'orcNome'), campo(h, 'orcNumero')))
h = html(cv, f'/orcamentos/?cliente={bia.pk}')
t('sem telefone no cadastro usa a última linha do Vivo GO', slv.so_digitos(campo(h, 'orcNumero')) == '27987651234', campo(h, 'orcNumero'))
h = html(cv, f'/orcamentos/?cliente={caio.pk}')
t('sem número nenhum: abre com o nome e avisa', campo(h, 'orcNome') == 'ZZ CAIO' and campo(h, 'orcNumero') == ''
  and 'sem telefone no cadastro' in h)
h = html(cv, f'/orcamentos/?cliente={eva.pk}')
t('telefone e linha diferentes: usa o telefone e oferece a linha', slv.so_digitos(campo(h, 'orcNumero')) == '27993334444'
  and 'data-numero="27995556666"' in h)
h = html(cv, f'/orcamentos/?cliente={dora.pk}')
t('cliente de outra loja não aparece', campo(h, 'orcNome') == '' and 'ZZ DORA' not in h and '27991112222' not in h, campo(h, 'orcNome'))
h = html(co, f'/orcamentos/?cliente={ana.pk}')
t('sem "Consultar clientes" o orçamento abre vazio', campo(h, 'orcNome') == '' and 'CONCEIÇÃO' not in h, campo(h, 'orcNome'))
for ruim in ('abc', '', '999999', '-1', '9' * 30):
    r = cv.get('/orcamentos/', {'cliente': ruim})
    t(f'endereço errado ({ruim[:8] or "vazio"}) abre a tela normal', r.status_code == 200 and campo(r.content.decode(), 'orcNome') == '')
r = cv.post('/orcamentos/', {'cliente_nome': 'ZZ ANA JOSÉ DA CONCEIÇÃO', 'pilar': 'MOVEL', 'numero': '(27) 99876-5432', 'texto': 'ZZ plano'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest')
o = Orcamento.objects.first()
t('e o orçamento salva como sempre', r.status_code == 200 and o and o.vendedor == vera and o.cliente_nome == 'ZZ ANA JOSÉ DA CONCEIÇÃO', r.content[:200])

print('== NOMES EM MAIÚSCULAS ==')
h = html(cv, '/vendas/clientes/')
t('a lista mostra em maiúsculas mesmo o cadastro antigo', 'ZZ ANA JOSÉ DA CONCEIÇÃO' in h and 'zz Ana José' not in h)
h = html(cv, f'/vendas/clientes/{ana.cpf}/')
t('a ficha também', 'ZZ ANA JOSÉ DA CONCEIÇÃO' in h and 'zz Ana José' not in h)
novo, criado, _ = slv.salvar_cliente('90000000010', {'nome': '  zz  joão   da Silva '}, vera)
t('cliente novo grava em maiúsculas, sem espaço sobrando', criado and novo.nome == 'ZZ JOÃO DA SILVA', novo.nome)
_c, _n, mudou = slv.salvar_cliente('90000000010', {'nome': 'zz joão da silva'}, vera)
t('o mesmo nome em minúsculas não conta como alteração', mudou == 0 and not RegistroAlteracao.objects.filter(
    tipo='CLIENTE', objeto_id=novo.pk).exists(), mudou)
_c, _n, mudou = slv.salvar_cliente(ana.cpf, {'nome': 'ZZ Ana José da Conceição'}, vera)
ana.refresh_from_db()
t('só a caixa mudou: padroniza sem virar histórico', ana.nome == 'ZZ ANA JOSÉ DA CONCEIÇÃO' and mudou == 0
  and not RegistroAlteracao.objects.filter(tipo='CLIENTE', objeto_id=ana.pk).exists(), (ana.nome, mudou))
_c, _n, mudou = slv.salvar_cliente(ana.cpf, {'nome': 'zz ana souza'}, vera)
t('nome trocado de verdade continua no histórico', mudou == 1 and RegistroAlteracao.objects.filter(
    tipo='CLIENTE', objeto_id=ana.pk, depois='ZZ ANA SOUZA').exists(), mudou)


def compra(cpf, nome):
    CompraVivoGo.objects.create(chave=f'zz{cpf}', tipo='P', cpf=cpf, nome_cliente=nome, data_venda=dt.date(2026, 12, 1),
                                numero_acesso='27990001111', pdv='ZZ NORTE', receita=D('10'), item='ZZ Capa')


compra('90000000020', 'zz Maria  Aparecida')
compra('90000000021', '')
vivogo.atualizar_clientes(['90000000020', '90000000021'])
nomes = dict(Cliente.objects.filter(cpf__in=['90000000020', '90000000021']).values_list('cpf', 'nome'))
t('cliente vindo do Vivo GO entra em maiúsculas', nomes == {'90000000020': 'ZZ MARIA APARECIDA', '90000000021': 'CLIENTE SEM NOME'}, nomes)
Cliente.objects.filter(cpf='90000000020').update(nome='zz Maria')
vivogo.atualizar_clientes(['90000000020'])
t('e continua assim quando ele compra de novo', Cliente.objects.get(cpf='90000000020').nome == 'ZZ MARIA APARECIDA')

Cliente.objects.filter(pk=dora.pk).update(nome='zz Dora  Antônia')
SincronizacaoVivoGo.get()
vivogo.sincronizar(leitor=lambda desde=None: [], agora=timezone.now(), escopo=CompraVivoGo.objects.none())
dora.refresh_from_db()
t('leitura de teste (com escopo) não mexe nos outros cadastros', dora.nome == 'zz Dora  Antônia', dora.nome)
antes = Cliente.objects.values_list('atualizado_em', flat=True).get(pk=bia.pk)
vivogo.sincronizar(leitor=lambda desde=None: [], agora=timezone.now())
dora.refresh_from_db()
t('a sincronização padroniza os cadastros antigos', dora.nome == 'ZZ DORA ANTÔNIA', dora.nome)
t('e não toca em quem já está certo', Cliente.objects.values_list('atualizado_em', flat=True).get(pk=bia.pk) == antes)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
