"""Painel Diário (/vendas/painel/) liberado por cargo, o card de Serviços com projeção/meta/falta e os troféus do BSC.

17/12/2026. Pedido: "No card 'Serviços: como está cada pilar no mês', precisa adicionar a projeção, a meta e quanto
falta para a meta com a barrinha de carregamento... em cima da projeção de forma animada"; "Coloque animações e
interatividades"; "quando estiver liberado para os outros usuários, inclusive permita o SUPERADMIN liberar todos para
verem, e deve conseguir ser visto hierarquicamente, de acordo com o cargo: Consultor, Gerente, Coordenador e Outros";
"em /vendas/painel/bsc/ use os troféus em anexo".

Cobre: tirado de todos, só o SUPERADMIN entra; liberar por cargo e para todos em /vendas/acessos/ (com histórico);
liberação própria da pessoa; acesso suspenso barra; o recorte de cada cargo e a URL que não o alarga; Conferência D-1 e
Consultar Vendas (CPF) só do SUPERADMIN, nem pelo atalho do Início; todas as páginas abrem para cada cargo; o menu; o
app (gate e resumo); o semáforo novo; os troféus no pódio e na tabela. Banco descartável; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-painel-cargos-'))
(PASTA / 'zz_vendas_painel_cargos_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-painel-cargos'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-painel-cargos-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_painel_cargos_settings'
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
from vendas import sniper  # noqa: E402


def _sem_mysql():
    raise sniper.SniperIndisponivel('teste')


sniper.conectar = _sem_mysql   # o BSC Sniper lê o MySQL de produção; aqui ele fica fora do ar (teste_vendas_sniper.py testa a visão)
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
    u = User.objects.create_user(username=f'zz.pc.{login}', email=f'zz.pc.{login}@exemplo-teste.local', password='S3nha!teste',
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


def limpar(*us):
    """Os atributos guardados no objeto e no cache (cargo, liberação) não passam de uma requisição para outra no teste."""
    from django.core.cache import cache
    cache.clear()   # LocMem do teste (o Redis real não é tocado)


def abre(u, url='/vendas/painel/', **kw):
    limpar()
    return cli(u).get(url, kw)


print('\n== Tirado de todos: só o SUPERADMIN ==')   # 28/12/2026: sem nada gravado, vale para todos (teste_vendas_parciais_cargos.py)
LiberacaoPainel.objects.create(pk=1, cargos=[])
r = abre(ana)
t('consultor sem liberação volta para /vendas/', r.status_code == 302, r.status_code)
limpar()
r = cli(ana).get('/vendas/painel/', HTTP_X_PAINEL_PARCIAL='1')
t('atualização sozinha sem liberação: 403 em JSON', r.status_code == 403 and r.json().get('ok') is False, getattr(r, 'status_code', ''))
r = abre(adm)
t('SUPERADMIN abre', r.status_code == 200 and r.context['papel'] == 'rede')
limpar()
t('menu do consultor sem o Painel', 'Painel Diário' not in cli(ana).get('/vendas/').content.decode())
limpar()
t('menu do SUPERADMIN com o Painel e Parciais', all(x in cli(adm).get('/vendas/').content.decode() for x in ('Painel Diário', 'Parciais')))

print('\n== Cargo de cada um ==')
limpar()
for u, esperado in ((ana, 'consultor'), (ger, 'gerente'), (coord, 'coordenador'), (coord_sem, 'coordenador'), (fin, 'outros'),
                    (aux, 'outros'), (cvrede, 'consultor')):
    t(f'{u.first_name} é {esperado}', pa._cargo(User.objects.get(pk=u.pk)) == esperado, pa._cargo(User.objects.get(pk=u.pk)))

print('\n== /vendas/acessos/: liberar por cargo ==')
limpar()
c_adm = cli(adm)
html = c_adm.get('/vendas/acessos/').content.decode()
t('quadro do Painel Diário na tela de acessos', 'Painel Diário' in html and html.count('name="cargos"') == 4 and 'Liberar para todos' in html)
t('a função "Ver o Painel Diário" aparece para liberar por pessoa', 'Ver o Painel Diário' in html)
r = c_adm.post('/vendas/acessos/', {'acao': 'painel', 'cargos': ['consultor']})
t('salvar só Consultor', r.status_code == 302 and LiberacaoPainel.objects.get(pk=1).cargos == ['consultor'])
t('histórico da liberação', RegistroAlteracao.objects.filter(tipo='ACESSO', objeto_rotulo='Painel Diário').exists())
limpar()
t('quem não é SUPERADMIN não mexe na liberação',
  cli(ger).post('/vendas/acessos/', {'acao': 'painel', 'todos': '1'}).status_code == 302
  and LiberacaoPainel.objects.get(pk=1).cargos == ['consultor'])

print('\n== Consultor: só o que ele vendeu ==')
r = abre(ana)
t('consultor liberado abre', r.status_code == 200 and r.context['papel'] == 'cn', r.status_code)
t('o recorte é ele', r.status_code == 200 and r.context['recorte'] == 'ANA ALFA', r.context and r.context.get('recorte'))
t('sem filtro de coordenação, loja e CN', r.status_code == 200 and not set(r.context['filtros']) & {'coord', 'loja', 'cn'})
r = abre(ana, loja=K2, cn=str(caio.pk), coord='X')
t('loja e CN de fora na URL não valem', r.context['recorte'] == 'ANA ALFA')
html = r.content.decode()
t('subtítulo diz o que ele vê', 'Você vê: <b>ANA ALFA</b>' in html)
doca = cli(ana).get('/vendas/').content.decode()
doca = doca[doca.index('vd-doca'):]   # 28/12/2026: no menu lateral, Vendas é um botão só; as partes ficam dentro do módulo
t('navegação do consultor com o Painel e as Parciais', 'href="/vendas/painel/"' in doca and 'href="/vendas/parciais/"' in doca)
limpar()
t('gerente ainda não (só Consultor liberado)', cli(ger).get('/vendas/painel/').status_code == 302)

print('\n== Liberar para todos ==')
limpar()
c_adm.post('/vendas/acessos/', {'acao': 'painel', 'todos': '1'})
t('os quatro cargos', sorted(LiberacaoPainel.objects.get(pk=1).cargos) == sorted(pa.CHAVES_CARGO))
limpar()
t('tela de acessos mostra "liberado para todos"', 'liberado para todos' in c_adm.get('/vendas/acessos/').content.decode())

r = abre(ger)
t('gerente: a loja dele', r.status_code == 200 and r.context['papel'] == 'gerente' and r.context['recorte'] == 'ZZ ALFA')
t('gerente: sem filtro de coordenação nem de loja', 'coord' not in r.context['filtros'] and 'loja' not in r.context['filtros'])
t('gerente: CNs da loja no filtro', {u for u, _n in r.context['op_cn']} >= {ana.pk, bia.pk} and caio.pk not in {u for u, _n in r.context['op_cn']})
t('gerente: outra loja na URL não vale', abre(ger, loja=K2).context['recorte'] == 'ZZ ALFA')
t('gerente: CN de outra loja não vale', abre(ger, cn=str(caio.pk)).context['recorte'] == 'ZZ ALFA')
t('gerente: CN da loja dele vale', abre(ger, cn=str(bia.pk)).context['recorte'] == 'BIA ALFA')

r = abre(coord)
t('coordenador: a carteira', r.status_code == 200 and r.context['papel'] == 'coordenador' and r.context['recorte'] == 'MINHA CARTEIRA')
t('coordenador: lojas da carteira no filtro', {k for k, _n in r.context['op_loja']} == {K1, K2}, r.context['op_loja'])
t('coordenador: sem filtro de coordenação', 'coord' not in r.context['filtros'] and 'loja' in r.context['filtros'])
t('coordenador: loja da carteira vale', abre(coord, loja=K2).context['recorte'] == 'ZZ BETA')
t('coordenador: loja de fora não vale', abre(coord, loja=K3).context['recorte'] == 'MINHA CARTEIRA')
r = abre(coord_sem)
t('coordenador sem carteira: volta com o aviso', r.status_code == 302)

t('escritório que não entra em Vendas: não abre pela liberação por cargo', abre(fin).status_code == 302)
AcessoVendas.objects.create(user=fin, permissoes=['modulo.ver'])
AcessoVendas.objects.create(user=aux, permissoes=['modulo.ver'])
r = abre(fin)
t('outros do escritório: a rede', r.status_code == 200 and r.context['papel'] == 'rede' and r.context['recorte'] == 'REDE')
r = abre(aux)
t('outros de loja: a loja', r.status_code == 200 and r.context['papel'] == 'loja' and r.context['recorte'] == 'ZZ BETA')
r = abre(cvrede)
t('consultor com "Ver a rede inteira": a rede', r.status_code == 200 and r.context['papel'] == 'rede')

print('\n== Páginas com CPF: só o SUPERADMIN ==')
for pag in ('conferencia', 'consultar'):
    t(f'{pag}: 404 para o gerente', abre(ger, f'/vendas/painel/{pag}/').status_code == 404)
    t(f'{pag}: abre para o SUPERADMIN', abre(adm, f'/vendas/painel/{pag}/').status_code == 200)
html = abre(ger).content.decode()
t('Início e menu do gerente sem atalho para elas', '/vendas/painel/conferencia/' not in html and '/vendas/painel/consultar/' not in html)
html = abre(adm).content.decode()
t('SUPERADMIN continua com os atalhos', '/vendas/painel/conferencia/' in html and '/vendas/painel/consultar/' in html)

print('\n== Toda página abre para cada cargo ==')
for u in (ana, ger, coord, fin, aux):
    ruins = []
    for pag in pn.PAGINA_FN:
        if pag in pa.SO_SUPERADMIN:
            continue
        for visao, _r in (pn.VISOES.get(pag) or [('', '')]):
            st = abre(u, f'/vendas/painel/{pag}/' if pag != 'home' else '/vendas/painel/', visao=visao).status_code
            if st != 200:
                ruins.append(f'{pag}/{visao}:{st}')
    t(f'{u.first_name}: todas as páginas e visões abrem', not ruins, ruins[:6])
t('PDF do gerente sai no recorte dele', abre(ger, formato='pdf')['Content-Type'].startswith('application/pdf'))

print('\n== Suspenso e liberação própria ==')
AcessoVendas.objects.filter(user=bia).update(ativo=False)
t('acesso suspenso barra mesmo com todos liberados', abre(bia).status_code == 302)
AcessoVendas.objects.filter(user=bia).update(ativo=True)
limpar()
c_adm.post('/vendas/acessos/', {'acao': 'painel', 'ninguem': '1'})
t('"Tirar de todos" zera', LiberacaoPainel.objects.get(pk=1).cargos == [])
t('sem cargo liberado o gerente volta', abre(ger).status_code == 302)
AcessoVendas.objects.filter(user=ger).update(permissoes=['modulo.ver', 'painel.ver'])
t('liberação própria ("Ver o Painel Diário") abre no recorte dele',
  abre(ger).status_code == 200 and abre(ger).context['recorte'] == 'ZZ ALFA')

print('\n== App ==')
limpar()
from rest_framework.test import APIClient  # noqa: E402


def app(u):
    r = Client().post('/api/mobile/v1/auth/login/', {'email': u.email, 'senha': 'S3nha!teste'}, content_type='application/json')
    return Client(HTTP_AUTHORIZATION=f'Bearer {r.json().get("token", "")}')


r = app(ger).get('/api/mobile/v1/m/vendas/painel/')
t('app: gerente com liberação própria abre o painel', r.status_code == 200 and r.json().get('recorte') == 'ZZ ALFA', r.status_code)
limpar()
r = app(bia).get('/api/mobile/v1/m/vendas/painel/')
t('app: consultor sem liberação recebe 403', r.status_code == 403)
limpar()
r = app(ger).get('/api/mobile/v1/m/vendas/painel/conferencia/')
t('app: página com CPF não abre para o gerente', r.status_code == 404, r.status_code)
limpar()
pode = app(ger).get('/api/mobile/v1/m/vendas/').json().get('pode', {})
t('app: resumo diz painel sim, parciais sim', pode.get('painel') is True and pode.get('parciais') is True, pode)

print('\n== Card de Serviços: projeção, meta, falta e barra ==')
cal = ind.Calendario(HOJE)
it = pn._semaforo('x', ['movel'], {'movel': ind.conta(1500.0, 0.0, 1000.0, cal)})['itens'][0]
t('meta batida quando o vendido passa a meta', it['batida'] is True and it['largura'] == 100)
it = pn._semaforo('x', ['movel'], {'movel': ind.conta(200.0, 0.0, 1000.0, cal)})['itens'][0]
t('não batida: falta 800', it['batida'] is False and it['falta'] == val_falta if (val_falta := pn.val('movel', 800.0)) else False)
html = abre(adm).content.decode()
t('28/12/2026: o card saiu do Início', 'bi-parte' not in html and 'Falta para a meta</small>' not in html)
t('números marcados para contar', html.count('data-contar') >= 2)

print('\n== BSC sem troféu (29/12/2026) ==')
html = abre(adm, '/vendas/painel/bsc/').content.decode()
t('pódio sem os troféus', 'trofeus/trofeu-' not in html[html.index('pn-podio"'):html.index('pn-podio"') + 6000])
t('tabela com foto, lugar e barra da pontuação', 'pn-trofeu-mini' not in html and all(html.count(x) >= 3 for x in ('bsc-lugar', 'bsc-barra')))
from PIL import Image  # noqa: E402
import pathlib as _pl  # noqa: E402
base = _pl.Path(__file__).resolve().parent / 'static' / 'vendas' / 'trofeus'
for x in ('ouro', 'prata', 'bronze'):
    im = Image.open(base / f'trofeu-{x}.webp')
    t(f'troféu de {x}: fundo transparente', im.mode == 'RGBA' and im.getpixel((0, 0))[3] == 0 and im.getpixel((im.width // 2, im.height // 2))[3] == 255)
html = abre(ger, '/vendas/painel/matinal/').content.decode()
t('BSC da loja (Matinal) com o troféu da posição', 'pn-trofeu-mini' in html or 'fa-trophy' in html)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
