"""Resultados: a janela do pilar; BSC: o troféu no lugar do degrau, a foto em destaque e o fundo de vidro (23/12/2026).

Pedido: "quando clicar em Ver detalhes aparecer o modal expandido tipo o das parciais, animado, dinamico e interativo" e, no
BSC, "colocar o troféu no lugar do podium e a foto em destaque ... imagem de background com o conceito de liquidglass com as
cores da empresa". Sqlite descartável, dados inventados; nada sai.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-janela-'))
(PASTA / 'zz_vendas_janela_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403
DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3', 'NAME': r'{PASTA}/banco.sqlite3'}}}}
class SemMigrations:
    def __contains__(self, item):
        return True
    def __getitem__(self, item):
        return None
MIGRATION_MODULES = SemMigrations()
USE_S3 = False
MEDIA_ROOT = r'{PASTA}/media'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-janela'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-janela-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_janela_settings'
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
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
from vendas.indicadores import Recorte  # noqa: E402
from vendas.models import AcessoVendas, CompraVivoGo, Venda, VendaProduto, VendaServico  # noqa: E402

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


REF = date(2026, 12, 9)
HOJE = date(2026, 12, 10)
loja = Sector.objects.create(name='Loja ZZ Um')
outra = Sector.objects.create(name='Loja ZZ Dois')
ilha = Sector.objects.create(name='Ilha de Qualidade')
lm = LojaMeta.objects.create(nome='ZZ Um', chave='ZZUM', setor=loja, ativa=True, ordem=1)
lm2 = LojaMeta.objects.create(nome='ZZ Dois', chave='ZZDOIS', setor=outra, ativa=True, ordem=2)


def pessoa(nome, setor=None, **k):
    return User.objects.create_user(username=f'zz.{nome.lower()}', email=f'zz.{nome.lower()}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome, last_name='ZZ', sector=setor, **k)


admin = pessoa('Adm', hierarchy='SUPERADMIN')
vend = pessoa('Vera', loja, job_title='CONSULTOR DE VENDAS')
dois = pessoa('Davi', outra, job_title='CONSULTOR DE VENDAS')
ger = pessoa('Gina', loja, job_title='GERENTE DE VENDAS')
oper = pessoa('Olga', loja, job_title='GERENTE OPERACIONAL')
quali = pessoa('Quela', ilha, job_title='AUXILIAR DE BKO')
fora = pessoa('Fora', outra, job_title='AUXILIAR ADMINISTRATIVO')
AcessoVendas.objects.create(user=fora, permissoes=['modulo.ver', 'painel.ver'])
AcessoVendas.objects.create(user=vend, permissoes=['modulo.ver', 'painel.ver'])
comp = Competencia.objects.create(mes=date(2026, 12, 1))
for loja_meta in (lm, lm2):
    for pilar, meta in (('movel', '1400'), ('fixa', '14'), ('seguros', '300'), ('sva', '200'), ('smartphone', '2000'),
                        ('eletronicos', '500'), ('essenciais', '400')):
        MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar=pilar, meta=D(meta), nova_meta=14 if pilar == 'fixa' else None)
MetaConsultor.objects.create(competencia=comp, loja=lm, pilar='movel', colaborador=vend, colaborador_nome='Vera ZZ',
                             meta=D('700'), meta_loja=D('1400'))


def quando(d, hora=10):
    return timezone.make_aware(datetime.combine(d, datetime.min.time()).replace(hour=hora))


def venda(d, quem, setor, cpf='52998224725'):
    return Venda.objects.create(loja=setor, pdv_nome=setor.name, vendedor=quem, created_by=quem,
                                cliente_nome='Cliente ZZ', cliente_cpf=cpf, data_venda=quando(d))


def servico(v, valor, seg='CONTROLE', nome='Controle 20GB'):
    return VendaServico.objects.create(venda=v, servico=nome, tipo_servico='ALTA', segmentacao=seg, plano_novo=nome,
                                       valor_plano=D(valor), numero_acesso='27999887766')


v1 = venda(REF, vend, loja)
s1 = servico(v1, '100.00')
prod1 = VendaProduto.objects.create(venda=v1, nome_produto='Galaxy A15', categoria_slv='aparelho', valor_venda=D('1500.00'), qtde=1,
                                    serial='SER-ZZ-1')
v2 = venda(REF, dois, outra)
servico(v2, '90.00')
# As vendas da Ilha: uma com parceiro IND no Vivo GO, uma com vendedor da rede e uma sem par.
CPF_VI, CPF_CRM, CPF_SEM = '11144477735', '12345678909', '98765432100'
vi1 = venda(REF, quali, ilha, CPF_VI)
servico(vi1, '55.00')
crm1 = venda(REF, quali, ilha, CPF_CRM)
servico(crm1, '44.00')
crm2 = venda(REF, quali, ilha, CPF_SEM)
servico(crm2, '33.00')


def vivogo(chave, cpf, dia, quem):
    CompraVivoGo.objects.create(chave=chave, tipo='servico', id_venda=chave, data_venda=dia, cpf=cpf, pdv='SEDE ADMINISTRATIVA', vendedor=quem,
                                qtd=1, receita=D('1'))


vivogo('a1', CPF_VI, date(2026, 12, 8), 'IND-000099 - PARCEIRO ZZ')
vivogo('a2', CPF_CRM, date(2026, 12, 8), 'CARLA CRM ZZ')
vivogo('a3', CPF_SEM, date(2026, 7, 1), 'IND-000099 - PARCEIRO ZZ')     # longe demais: não é esta venda
ind.tocar()

cli = Client()
cli.force_login(admin)


def abre(pagina, c=cli, **q):
    return c.get(f'/vendas/painel/{pagina}/', {'data': REF.isoformat(), **q})


def texto(resp):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', resp.content.decode()))


prod2 = VendaProduto.objects.create(venda=v1, nome_produto='Moto G ZZ', categoria_slv='aparelho', valor_venda=D('500.00'), qtde=1, serial='SER-ZZ-2')
ind.tocar()

print('Resultados: a página chama a janela')
h = abre('resultados', visao='cn').content.decode()
t('cada cartão sabe abrir a janela dele', all(f'data-det="pilar-{p}"' in h for p in pn.TODOS))
t('sem JavaScript, o detalhe continua no cartão', '<summary>Ver detalhes</summary>' in h)
t('a página carrega o visual e o código da janela', 'vendas/pilar.css' in h and 'vendas/pilar.js' in h and 'id="pnJanela"' in h)
t('as outras páginas não carregam', 'vendas/pilar.js' not in abre('bsc').content.decode())
t('/vendas/resultado/ continua com o detalhe no cartão', 'pilar.js' not in cli.get('/vendas/resultado/').content.decode())

print('A janela')
r = abre('resultados', visao='cn', janela='movel')
h, x = r.content.decode(), texto(r)
t('vem só o miolo da janela', r.status_code == 200 and '<html' not in h and 'data-pilar="movel"' in h)
c = pn.Ctx(REF, Recorte(), hoje=HOJE).total()['movel']
from vendas.painel_ui import pct, val  # noqa: E402
t('os números são os do cartão', all(val('movel', c[k]) in x for k in ('meta', 'real', 'proj', 'falta')) and pct(c['proj_pct']) in x, x[:600])
t('dá para trocar de pilar sem fechar', all(f'data-ir="{p}"' in h for p in pn.TODOS) and h.count('aria-current="true"') == 1)
dias = re.findall(r'data-dia="([^"]+)"', h)
t('dia a dia: do dia 1 até a data', len(dias) == 9 and dias[0].startswith('01/12') and dias[-1].startswith('09/12'), dias)
t('a venda está no dia dela', any(d.startswith('09/12') and val('movel', c['real_dia']) in d for d in dias), dias[-1:])
t('quem vendeu, com o link que filtra a página', f'cn={vend.pk}' in h and 'VERA ZZ' in h and 'DAVI ZZ' in h and 'janela=' not in ''.join(re.findall(r'href="([^"]+)"', h)))
t('o que foi vendido', 'Controle 20GB' in h)
t('a conta "e se" tem os dados', all(k in h for k in ('data-real="', 'data-meta="', 'data-rest="', 'type="range"')) and 'data-rest="13"' in h)
h = abre('resultados', visao='cn', janela='fixa').content.decode()
t('Fixa traz TV e Banda Larga', 'Banda Larga' in h and '>TV<' in h)
h = abre('resultados', visao='cn', janela='smartphone').content.decode()
t('Smartphones: itens do maior para o menor', 0 < h.find('Galaxy A15') < h.find('Moto G ZZ'))
h = abre('resultados', visao='coordenacao', janela='movel').content.decode()
t('por coordenação, lista as coordenações', 'coord=' in h and f'cn={vend.pk}' not in h)
h = abre('resultados', visao='cn', janela='movel', de='2026-12-08', ate='2026-12-09').content.decode()
t('no período: 2 dias, sem projeção nem "e se"', len(re.findall('data-dia=', h)) == 2 and 'type="range"' not in h and 'rojeção' not in h)
t('pilar que não existe cai na página normal', '<html' in abre('resultados', visao='cn', janela='nada').content.decode())
cv = Client()
cv.force_login(vend)
h = abre('resultados', cv, visao='cn', janela='movel').content.decode()
t('o consultor vê só o dele', 'DAVI ZZ' not in h and val('movel', 700) in h and val('movel', 90) not in h)
h = abre('resultados', cv, visao='cn', janela='seguros').content.decode()
t('pilar sem meta abre e diz isso', 'sem meta' in h and 'type="range"' not in h)
r = Client().get('/vendas/painel/resultados/', {'janela': 'movel'})
t('sem entrar no portal, não abre', r.status_code in (302, 403))

print('BSC: pódio em cartões baixos, sem degrau e sem troféu (29/12/2026)')
for visao in ('cn', 'loja', 'coordenacao'):
    h = abre('bsc', visao=visao).content.decode()
    p = h[h.index('pn-podio"'):]
    p = p[:p.index('</section>')]
    t(f'{visao}: sem o degrau nem o troféu, com o lugar', 'pn-base' not in p and 'pn-trofeu' not in p and 'trofeus/' not in p and '1º' in p)
    t(f'{visao}: a foto (ou as iniciais) vem antes do nome', 0 < p.index('pn-foto') < p.index('pn-quem'))
raiz = pathlib.Path(__file__).resolve().parent / 'static' / 'vendas'
css = (raiz / 'bi.css').read_text() + (raiz / 'painel.css').read_text()
for tema in ('claro', 'escuro'):
    f = raiz / 'podio' / f'podio-hex-{tema}.webp'
    t(f'fundo parado do tema {tema}, leve', f.exists() and f.stat().st_size < 150_000 and f'podio/podio-hex-{tema}.webp' in css)
from vendas.templatetags.vendas_tags import nome_proprio
t('nome do pódio: "Maria Clara de Souza", não tudo em maiúsculas', nome_proprio('MARIA CLARA DE SOUZA') == 'Maria Clara de Souza'
  and nome_proprio('LOJA ZZ SERRA ES') == 'Loja Zz Serra ES')
t('quem já escreveu com minúsculas fica como está', nome_proprio('Ana McDonald da Silva') == 'Ana McDonald da Silva' and nome_proprio(None) == '')
t('a foto tem tamanho próprio no CSS: retrato em pé não cresce por cima do nome', '.pn-foto :is(img' not in css
  and 'width:calc(100% - var(--foto)*.066); height:calc(100% - var(--foto)*.066)' in css)
t('a cena viva entra só na página do pódio', 'vendas/podio.js' in abre('bsc').content.decode() and 'vendas/podio.js' not in abre('resultados').content.decode())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
