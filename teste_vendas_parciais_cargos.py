"""Painel Diário e Parciais liberados para todos os que entram em Vendas (28/12/2026).

Pedido: "em /vendas: Pode Liberar 'Painel Diario' e 'Parciais' para todos".

Cobre: sem nada gravado em /vendas/acessos/, os quatro cargos já entram; quem não entra em Vendas ou está suspenso não;
o SUPERADMIN ainda restringe por cargo e tira de todos, e isso vale para as duas telas; nas Parciais cada um fica no
recorte do cargo (consultor o dele, gerente a loja, coordenador a carteira, escritório a rede) em todas as páginas e
abas, sem o endereço alargar (escopo, vendedor, id, c, l, loja, cns); o PDF e o app seguem a mesma regra; Conferência
D-1 e Consultar Vendas (CPF) continuam só do SUPERADMIN. Banco descartável; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-parciais-cargos-'))
(PASTA / 'zz_vendas_parciais_cargos_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-parciais-cargos'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-parciais-cargos-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_parciais_cargos_settings'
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
    u = User.objects.create_user(username=f'zz.pcg.{login}', email=f'zz.pcg.{login}@exemplo-teste.local', password='S3nha!teste',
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


for u, s, valor in ((ana, s1, 111), (bia, s1, 222), (caio, s2, 335), (dora, s3, 444), (ana, s3, 50)):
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


import re  # noqa: E402

from vendas import parciais as pc  # noqa: E402

P = '/vendas/parciais/'
fora = gente('fora', 'Fausto', 'Fora', acesso=False, sector=escritorio, job_title='AUXILIAR DE RH')
AcessoVendas.objects.create(user=fin, permissoes=['modulo.ver'])
AcessoVendas.objects.create(user=aux, permissoes=['modulo.ver'])
C1 = ind.lojas()[K1]['coord']


def texto(r):
    return r.content.decode().replace('\xa0', ' ')


def so_miolo(u, url, **kw):
    """Só o miolo da tela: o menu do portal tem o nome de quem está logado e de mais ninguém."""
    limpar()
    r = cli(u).get(url, kw, HTTP_X_PAINEL_PARCIAL='1')
    return r.status_code, (str(r.json()) if 'json' in r['Content-Type'] else texto(r)).replace('\xa0', ' ')


print('\n== Liberado para todos, sem precisar gravar nada ==')
t('nada gravado', not LiberacaoPainel.objects.exists())
for u in (ana, ger, coord, fin, aux):
    t(f'{u.first_name} abre o Painel e as Parciais', abre(u).status_code == 200 and abre(u, P).status_code == 200,
      (abre(u).status_code, abre(u, P).status_code))
    doca = texto(abre(u, '/vendas/'))
    doca = doca[doca.index('vd-doca'):]
    t(f'{u.first_name} tem as duas no menu, sem a Auditoria D-1 e o Bundle', all(f'href="{h}"' in doca for h in ('/vendas/painel/', P))
      and not any(f'href="{h}"' in doca for h in ('/vendas/d1/', '/vendas/bundles/')))
for url in ('/vendas/painel/', P):
    t(f'quem não entra em Vendas não abre {url}', abre(fora, url).status_code == 302)
limpar()
r = cli(fora).get(P, HTTP_X_PAINEL_PARCIAL='1')
t('atualização sozinha de quem não entra: 403 em JSON', r.status_code == 403 and r.json().get('ok') is False)
t('coordenador sem carteira volta com o aviso', abre(coord_sem, P).status_code == 302)
# "Deve aparecer para Consultores, Gerentes e Coordenadores tirando o bloqueio": quem é de um desses cargos fora de loja
# (Escritório, Ilha) não tem a liberação das lojas e ficava barrado.
ilha = Sector.objects.create(name='Ilha ZZ')
cvilha = gente('cvilha', 'Iara', 'Ilha', acesso=False, sector=ilha, job_title=CV)
coilha = gente('coilha', 'Ivo', 'Ilha', acesso=False, sector=ilha, job_title='COORDENADOR DE VENDAS')
vende(cvilha, s1, 77)
r = abre(cvilha, P)
t('consultor fora de loja, sem liberação: abre as duas, só com o que é dele', abre(cvilha).status_code == 200 and r.status_code == 200
  and r.context['recorte'] == 'IARA ILHA' and abre(cvilha, P, escopo=f'l:{K1}', vendedor=bia.pk).context['recorte'] == 'IARA ILHA', r.status_code)
casa, dela = texto(abre(cvilha, '/agenda/')), texto(abre(ana, '/agenda/'))
t('o menu do portal traz as duas para ele, sem o item Vendas', 'data-rota="/vendas/painel/"' in casa and f'data-rota="{P}"' in casa and 'data-rota="/vendas/"' not in casa)
t('quem entra em Vendas segue com um item só', 'data-rota="/vendas/"' in dela and 'data-rota="/vendas/painel/"' not in dela)
t('quem não é de venda não ganha nada no menu', 'data-rota="/vendas/' not in texto(abre(fora, '/agenda/')))
t('sem "Voltar para Vendas" para quem não abre Vendas', 'Voltar para Vendas' not in texto(abre(cvilha)) and 'Voltar para Vendas' in texto(abre(ana)))
t('o resto de Vendas continua fechado para ele', all(abre(cvilha, x).status_code == 302 for x in ('/vendas/', '/vendas/precos/', '/vendas/clientes/')))
r = cli(coilha).get(P, follow=True)
t('coordenador sem carteira: o aviso diz onde resolver', 'carteira' in texto(r) and 'Quadro de HC' in texto(r))
AcessoVendas.objects.create(user=cvilha, permissoes=[], ativo=False)
t('suspenso continua barrado', abre(cvilha).status_code == 302 and abre(cvilha, P).status_code == 302)
AcessoVendas.objects.filter(user=bia).update(ativo=False)
t('acesso suspenso barra as duas', abre(bia).status_code == 302 and abre(bia, P).status_code == 302)
AcessoVendas.objects.filter(user=bia).update(ativo=True)

print('\n== O recorte de cada cargo nas Parciais ==')
ESPERA = ((ana, 'ANA ALFA'), (ger, 'ZZ ALFA'), (aux, 'ZZ BETA'), (coord, 'MINHA CARTEIRA'), (fin, 'REDE'), (cvrede, 'REDE'), (adm, 'REDE'))
for u, rec in ESPERA:
    t(f'{u.first_name}: {rec}', abre(u, P).context['recorte'] == rec, abre(u, P).context['recorte'])
for u, rec in ESPERA[:4]:
    for esc in ('c:' + C1, f'l:{K3}', f'g:{ger.pk}' if u is not ger else f'l:{K2}', 'lixo'):
        t(f'{u.first_name}: escopo {esc[:2]} de fora não alarga', abre(u, P, escopo=esc).context['recorte'] == rec, abre(u, P, escopo=esc).context['recorte'])
t('coordenador: loja da carteira vale', abre(coord, P, escopo=f'l:{K2}').context['recorte'] == 'ZZ BETA')
t('rede: loja, coordenação e gerente valem', [abre(fin, P, escopo=e).context['recorte'] for e in (f'l:{K3}', 'c:' + C1)] == ['ZZ GAMA', C1])
r = abre(coord, P)
t('coordenador: só as lojas dele no filtro', {k for k, _n in r.context['op_loja']} == {f'l:{K1}', f'l:{K2}'} and not r.context['op_coord'] and not r.context['op_ger'])
t('gerente e consultor: sem filtro de escopo', all('name="escopo"' not in texto(abre(u, P)) for u in (ana, ger, aux)))
t('rede: o filtro de escopo continua', 'name="escopo"' in texto(abre(fin, P)) and 'Coordenadores' in texto(abre(fin, P)))
t('gerente: vendedor da loja vale, de outra não', abre(ger, P, vendedor=bia.pk).context['recorte'] == 'BIA ALFA'
  and abre(ger, P, vendedor=caio.pk).context['recorte'] == 'ZZ ALFA')
t('consultor: vendedor na URL não troca a pessoa', abre(ana, P, vendedor=bia.pk).context['recorte'] == 'ANA ALFA')
t('consultor: sem o filtro de vendedor', 'name="vendedor"' not in texto(abre(ana, P)))

print('\n== Nada de fora aparece, em nenhuma página ==')
PROIBIDO = {ana: ('BIA ALFA', 'CAIO BETA', 'DORA GAMA', 'ZZ BETA', '222,00', '335,00', '444,00'),
            ger: ('CAIO BETA', 'DORA GAMA', 'ZZ BETA', 'ZZ GAMA', '335,00', '444,00'),
            aux: ('ANA ALFA', 'BIA ALFA', 'DORA GAMA', 'ZZ ALFA', 'ZZ GAMA', '222,00', '444,00'),
            coord: ('DORA GAMA', 'ZZ GAMA', '444,00')}
EXTRAS = [{}, {'escopo': f'l:{K3}'}, {'escopo': 'c:' + C1, 'c': C1}, {'l': K3}, {'loja': K3, 'ver': 'cn', 'pilar': 'movel'},
          {'ver': 'loja', 'pilar': 'movel'}, {'ver': 'foco'}, {'rapido': 'mes', 'por': 'cn'}, {'rapido': 'mes', 'por': 'loja'},
          {'id': dora.pk}, {'vendedor': dora.pk}, {'escopo': f'l:{K3}', 'id': dora.pk, 'vendedor': dora.pk, 'l': K3}]
for u, fora_dele in PROIBIDO.items():
    vazou, ruins, abertas = [], [], 0
    for url, aba in [(P, a) for a, _r in pc.ABAS] + [(f'{P}{p}/', '') for p in pc.PAGINA_FN]:
        for extra in EXTRAS:
            st, h = so_miolo(u, url, **({'aba': aba} if aba else {}), **extra)
            if st == 404:
                continue
            abertas += 1
            ruins += [(url, aba, st)] if st != 200 else []
            vazou += [(url, aba, extra, x) for x in fora_dele if x in h.upper() or x in h]
    t(f'{u.first_name}: {abertas} endereços e nada de fora do recorte', abertas > 80 and not vazou, vazou[:3])
    t(f'{u.first_name}: nenhum endereço quebra', not ruins, ruins[:3])
for u, fora_dele in PROIBIDO.items():
    vazou = []
    for pag in pn.PAGINA_FN:
        if pag in pa.SO_SUPERADMIN:
            continue
        for visao, _r in (pn.VISOES.get(pag) or [('', '')]):
            for extra in ({}, {'loja': K3, 'cn': dora.pk, 'coord': C1}):
                st, h = so_miolo(u, f'/vendas/painel/{pag}/' if pag != 'home' else '/vendas/painel/', visao=visao, **extra)
                vazou += [(pag, visao, bool(extra), x) for x in fora_dele if x in h.upper()]
    t(f'{u.first_name}: Painel Diário, todas as páginas, nada de fora do recorte', not vazou, vazou[:6])
st, h = so_miolo(ger, P, aba='meta-dia', ver='cn', pilar='movel')
t('gerente vê os consultores da loja (o teste enxerga o miolo)', st == 200 and 'BIA ALFA' in h.upper() and '222,00' in h)
for u, lj, vale in ((ana, K1, False), (ana, K3, False), (ger, K1, True), (ger, K2, False), (coord, K2, True), (coord, K3, False), (fin, K3, True)):
    limpar()
    h = texto(cli(u).get(P, {'cns': lj, 'pilar': 'movel'})).upper()
    nome = {K1: 'BIA ALFA', K2: 'CAIO BETA', K3: 'DORA GAMA'}[lj]
    t(f'{u.first_name}: consultores da loja {lj} {"abrem" if vale else "não abrem"}', (nome in h) is vale)

print('\n== As páginas que fazem sentido para cada um ==')


def paginas(u):
    return [p[0] for p in abre(u, P).context['paginas']]


t('rede: as cinco', paginas(fin) == [p[0] for p in pc.PAGINAS] == paginas(adm))
t('coordenador: as cinco, com a carteira dele', paginas(coord) == [p[0] for p in pc.PAGINAS])
t('gerente: sem a de coordenador', paginas(ger) == ['indicadores', 'metas', 'vendedor', 'gerentes'])
t('consultor: indicadores, metas e a parcial dele', paginas(ana) == ['indicadores', 'metas', 'vendedor'])
t('página fora do cargo: 404', abre(ana, f'{P}gerentes/').status_code == 404 and abre(ger, f'{P}coordenador/').status_code == 404)
r = abre(ana, f'{P}vendedor/')
t('consultor: a parcial abre direto nele, sem "voltar"', r.context['tela']['modelo'] == 'detalhe' and r.context['tela']['nome'] == 'ANA ALFA'
  and not r.context['tela']['voltar'], r.context['tela'].get('modelo'))
t('consultor: dá para trocar de página dali', 'pcx-troca-lista' in texto(r))
r = abre(coord, f'{P}coordenador/')
t('coordenador: a página dele abre direto na carteira', r.context['tela']['modelo'] == 'detalhe' and r.context['tela']['nome'] == 'MINHA CARTEIRA'
  and {x['nome'] for x in r.context['tela']['lojas']['linhas']} == {'ZZ ALFA', 'ZZ BETA'}, r.context['tela'].get('modelo'))
t('PDV Foco só para quem tem mais de uma loja', 'PDV Foco' in texto(abre(coord, f'{P}metas/')) and 'PDV Foco' not in texto(abre(ger, f'{P}metas/', ver='foco'))
  and 'PDV Foco' not in texto(abre(ana, f'{P}metas/', ver='foco')))
soma = {l['rot']: l['real'] for l in abre(ana, f'{P}metas/').context['tela']['linhas']}
t('consultor: a meta mensal é a dele (111 + 50)', soma[ind.ROTULO['movel']].replace('\xa0', ' ').endswith('161,00'), soma)
for u in (ana, ger, coord, fin):
    r = abre(u, P, aba='meta-dia', formato='pdf')
    t(f'{u.first_name}: PDF das Parciais', r.status_code == 200 and r['Content-Type'].startswith('application/pdf'))

print('\n== O SUPERADMIN continua podendo restringir ==')
limpar()
c_adm = cli(adm)
html = texto(c_adm.get('/vendas/acessos/'))
t('acessos: aparece como liberado para todos, com o "Tirar de todos"', 'liberado para todos' in html and 'value="1" class' in html and 'name="ninguem"' in html
  and len(re.findall(r'name="cargos"[^>]*checked', html)) == 4)
c_adm.post('/vendas/acessos/', {'acao': 'painel', 'cargos': ['gerente']})
reg = RegistroAlteracao.objects.filter(tipo='ACESSO', objeto_rotulo__startswith='Painel Diário').first()
t('histórico: de todos para Gerente', reg and 'Consultor' in reg.antes and reg.depois == 'Gerente', reg and (reg.antes, reg.depois))
t('só Gerente: o consultor sai das duas', abre(ana).status_code == 302 and abre(ana, P).status_code == 302 and abre(ger, P).status_code == 200)
limpar()
c_adm.post('/vendas/acessos/', {'acao': 'painel', 'ninguem': '1'})
t('tirar de todos vale (não volta ao padrão)', abre(ger).status_code == 302 and abre(ger, P).status_code == 302 and abre(adm, P).status_code == 200)
AcessoVendas.objects.filter(user=ger).update(permissoes=['modulo.ver', 'painel.ver'])
t('liberação própria abre as duas', abre(ger).status_code == 200 and abre(ger, P).context['recorte'] == 'ZZ ALFA')
limpar()
c_adm.post('/vendas/acessos/', {'acao': 'painel', 'todos': '1'})
t('liberar para todos de novo', abre(ana, P).status_code == 200)

print('\n== CPF continua só do SUPERADMIN ==')
for pag in ('conferencia', 'consultar'):
    t(f'{pag}: 404 para consultor e gerente', all(abre(u, f'/vendas/painel/{pag}/').status_code == 404 for u in (ana, ger)))
t('Auditoria D-1 e Bundle não abrem', all(abre(u, x).status_code == 302 for u in (ana, ger) for x in ('/vendas/d1/', '/vendas/bundles/')))

print('\n== App ==')
A = '/api/mobile/v1/m/vendas/'


def app(u):
    limpar()
    r = Client().post('/api/mobile/v1/auth/login/', {'email': u.email, 'senha': 'S3nha!teste'}, content_type='application/json')
    return Client(HTTP_AUTHORIZATION=f'Bearer {r.json().get("token", "")}')


for u, rec in ESPERA[:5]:
    c = app(u)
    pode = c.get(A).json().get('pode', {})
    r = c.get(f'{A}parciais/', {'escopo': f'l:{K3}'} if rec != 'REDE' else {})
    j = r.json()
    t(f'app {u.first_name}: Painel e Parciais liberados, no recorte', pode.get('painel') is True and pode.get('parciais') is True
      and r.status_code == 200 and j.get('recorte') == rec, (pode, r.status_code, j.get('recorte')))
j = app(ana).get(f'{A}parciais/').json()
t('app consultor: só as páginas dele', [p['valor'] for p in j['paginas']] == ['indicadores', 'metas', 'vendedor'])
t('app: o botão de filtros mostra o recorte, não "Rede toda"', {'valor': 'rede', 'rotulo': 'ANA ALFA'} in j['opcoes']['loja'], j['opcoes'])
j = app(coord).get(f'{A}parciais/').json()
t('app coordenador: a carteira e as lojas dela', [o['valor'] for o in j['opcoes']['loja']] == ['rede', f'l:{K1}', f'l:{K2}'], j['opcoes']['loja'])
j = app(ana).get(f'{A}parciais/vendedor/').json()
t('app consultor: a parcial dele, sem "voltar"', 'BIA' not in str(j).upper() and 'voltar' not in [b.get('tipo') for b in j['blocos']], [b.get('tipo') for b in j['blocos']])
t('app: página fora do cargo é 404', app(ana).get(f'{A}parciais/gerentes/').status_code == 404)
t('app: quem não entra em Vendas recebe 403', app(fora).get(f'{A}parciais/').status_code == 403
  and app(fora).get(f'{A}pdf/', {'tela': 'parciais'}).status_code == 403)
r = app(ana).get(f'{A}pdf/', {'tela': 'parciais', 'pagina': 'indicadores'})
t('app: consultor pede o PDF das Parciais', r.status_code == 200 and '/arquivo/' in r.json().get('url', ''), r.content[:200])
r = app(ana).get(f'{A}pdf/', {'tela': 'parciais', 'pagina': 'gerentes'})
if r.status_code == 200:
    from urllib.parse import urlparse  # noqa: E402
    x = urlparse(r.json()['url'])
    r = Client().get(x.path + ('?' + x.query if x.query else ''))
t('app: PDF de página fora do cargo não sai', r.status_code in (403, 404), r.status_code)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
