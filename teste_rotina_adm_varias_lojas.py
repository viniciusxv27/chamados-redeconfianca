"""Rotina ADM e Missão Guardião para quem cuida de mais de uma loja (28/12/2026).

Pedido: "Para ADM com + de 1 loja, entre seus setores, permita ele selecionar entre as lojas e fazer tarefas de todas
as lojas dele".

As lojas da pessoa são o setor principal e os outros setores dela que são loja. Cobre: o seletor na central, na Missão
Guardião e na Gestão de Mercadorias; check-list, contagem, recuperação, CheckLojas, fotos e entregas na loja
escolhida; o endereço e a volta de cada formulário mantendo a loja; loja que não é dela continua fechada, e um envio
para ela é recusado em vez de cair em outra; quem tem uma loja só não muda; o app. No ranking e no fechamento vale a
média das lojas da pessoa ("Média das lojas"), de dezembro/2026 em diante; antes, só a loja principal.
Roda num sqlite descartável; nada sai para a rede (o SAP é simulado).
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-varias-lojas-'))
(PASTA / 'zz_varias_lojas_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vl'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vl-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_varias_lojas_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from rotina_adm import guardiao as g, servicos
from rotina_adm.models import (AcessoRotinaAdm, ContagemEstoque, ContagemLVUT, EvidenciaGuardiao, FechamentoGuardiao,
                               ItemChecklist, ItemConsultor, LancamentoGuardiao, MarcacaoChecklist)
from users.models import Sector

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


def msgs(resp):
    return ' | '.join(str(m) for m in get_messages(resp.wsgi_request))


def foto():
    b = BytesIO()
    Image.new('RGB', (40, 40), (120, 60, 200)).save(b, 'PNG')
    return SimpleUploadedFile('foto.png', b.getvalue(), content_type='image/png')


gloria, serra, carapina, ilha = (Sector.objects.create(name=n) for n in
                                 ('Loja Zz Glória', 'Loja Zz Serra', 'Loja Zz Carapina', 'Ilha Zz'))


def gente(login, nome, setor, outros=(), **kw):
    u = User.objects.create_user(username=f'zz.vl.{login}', email=f'zz.vl.{login}@exemplo-teste.local',
                                 password='S3nha!teste', first_name=nome, last_name='Zz', **kw)
    u.sectors.set([setor, *outros])
    User.objects.filter(pk=u.pk).update(sector=setor)
    u.refresh_from_db()
    c = Client()
    c.force_login(u)
    return u, c


duda, cd = gente('duda', 'Duda', gloria, (serra, ilha))
ana, ca = gente('ana', 'Ana', gloria)
bia, cb = gente('bia', 'Bia', serra)
gil, cg = gente('gil', 'Gil', ilha)
edu, ce = gente('edu', 'Edu', ilha, (serra, carapina))
sol, co = gente('sol', 'Sol', ilha)
carlos, _c = gente('carlos', 'Carlos', serra)
gabi, _c = gente('gabi', 'Gabi', gloria)
for u in (duda, ana, bia, edu, sol):
    AcessoRotinaAdm.objects.create(user=u, papel='VISUALIZADOR')
AcessoRotinaAdm.objects.create(user=gil, papel='GESTOR')
item_g = ItemChecklist.objects.create(loja=gloria, titulo='Zz abrir Glória', ordem=1)
item_s = ItemChecklist.objects.create(loja=serra, titulo='Zz abrir Serra', ordem=1)
item_c = ItemChecklist.objects.create(loja=carapina, titulo='Zz abrir Carapina', ordem=1)
HOJE = timezone.localdate()
MES = HOJE.replace(day=1)
R = '/rotina-adm/'
G = '/rotina-adm/guardiao/'
CH = G + 'chips/'


def html(cli, url, **q):
    r = cli.get(url, q)
    return r.content.decode() if r.status_code == 200 else f'[{r.status_code}]'


print('As lojas da pessoa')
t('principal primeiro, depois as outras; setor que não é loja fica fora', servicos.lojas_da_pessoa(duda) == [gloria, serra],
  servicos.lojas_da_pessoa(duda))
t('uma loja só', servicos.lojas_da_pessoa(ana) == [gloria])
t('principal de escritório: as lojas dos outros setores', servicos.lojas_da_pessoa(edu) == [carapina, serra])
t('sem loja nenhuma', servicos.lojas_da_pessoa(sol) == [])

print('Central')
h = html(cd, R)
t('abre na loja principal', 'Zz abrir Glória' in h and 'Zz abrir Serra' not in h)
t('com o seletor das duas lojas', '<select name="loja"' in h and f'<option value="{gloria.id}" selected' in h
  and f'<option value="{serra.id}"' in h)
t('e só das dela', 'Loja Zz Carapina' not in h and 'Ilha Zz</option>' not in h)
h = html(cd, R, loja=serra.id)
t('escolhe a outra loja', 'Zz abrir Serra' in h and 'Zz abrir Glória' not in h and f'<option value="{serra.id}" selected' in h)
t('o menu leva a loja escolhida', f'href="{G}?loja={serra.id}"' in h and f'href="{CH}?loja={serra.id}"' in h
  and f'href="{R}?loja={serra.id}"' in h)
t('a agenda da semana mantém a loja', f'?loja={serra.id}&semana=' in h)
t('continua sem montar check-list', '/rotina-adm/checklist/"' not in h and 'Montar check-list' not in h)
t('loja que não é dela não abre', 'Zz abrir Carapina' not in html(cd, R, loja=carapina.id))
h = html(ca, R, loja=serra.id)
t('uma loja só: sem seletor e sem trocar', '<select name="loja"' not in h and 'Zz abrir Glória' in h and f'?loja={gloria.id}"' not in
  h.split('class="ra-menu"')[1].split('</nav>')[0])
h = html(ce, R)
t('principal de escritório com lojas nos setores abre a primeira', 'Zz abrir Carapina' in h and '<select name="loja"' in h)
t('sem loja: o aviso continua', 'Seu setor principal não é uma loja' in html(co, R))
t('gestor continua com todas', all(f'<option value="{x.id}"' in html(cg, R) for x in (gloria, serra, carapina)))

print('Check-list, contagem e recuperação')


def marcar(cli, item):
    return cli.post(f'{R}checklist/{item.id}/marcar/', '{"feito": true}', content_type='application/json')


t('marca o check-list da segunda loja', marcar(cd, item_s).status_code == 200
  and MarcacaoChecklist.objects.filter(item=item_s, data=HOJE, feito_por=duda).exists())
t('e o da principal', marcar(cd, item_g).status_code == 200)
t('o de outra loja não', marcar(cd, item_c).status_code == 403 and not MarcacaoChecklist.objects.filter(item=item_c).exists())
t('quem tem uma loja só não marca o da outra', marcar(ca, item_s).status_code == 403)
r = cd.post(R + 'estoque/registrar/', {'loja': serra.id, 'categoria': 'SIMCARD', 'itens_contados': '10', 'divergencias': '2'})
cont = ContagemEstoque.objects.filter(feito_por=duda).first()
t('conta o estoque da segunda loja e volta nela', cont and cont.loja == serra and f'loja={serra.id}' in r.url, (r.url, msgs(r)))
r = cd.post(R + 'estoque/registrar/', {'loja': carapina.id, 'categoria': 'SIMCARD', 'itens_contados': '10', 'divergencias': '0'})
t('envio para loja que não é dela é recusado, sem cair em outra', ContagemEstoque.objects.filter(feito_por=duda).count() == 1
  and 'sua loja' in msgs(r), msgs(r))
r = cd.post(R + 'recuperacao/', {'acao': 'contagem', 'contagem': cont.id, 'regularizacao': 'Zz achamos'})
cont.refresh_from_db()
t('regulariza a divergência da segunda loja e volta nela', cont.regularizada_em and f'loja={serra.id}' in r.url, (r.url, msgs(r)))
aberta = {}


def falso_iniciar(loja, categoria, user):
    c = ContagemLVUT.objects.create(loja=loja, categoria=categoria, centro='L000', esperado=[], iniciada_por=user)
    return c, ''


with mock.patch('rotina_adm.lvut.iniciar', falso_iniciar):
    r = cd.post(R + 'lvut/iniciar/', {'loja': serra.id, 'categoria': 'SMARTPHONES'})
c = ContagemLVUT.objects.filter(iniciada_por=duda).first()
t('começa a contagem por bipagem da segunda loja', c and c.loja == serra, msgs(r))
h = html(cd, f'{R}lvut/{c.id}/')
t('abre e volta para a loja contada', f'href="{R}?loja={serra.id}"' in h, h[:200])
t('quem é só da outra loja não abre', ca.get(f'{R}lvut/{c.id}/').status_code == 302)
c.delete()

print('Missão Guardião')
h = html(cd, G)
t('abre na principal, com o seletor', '· Loja Zz Glória' in h and '<select name="loja"' in h and f'<option value="{serra.id}"' in h)
h = html(cd, G, loja=serra.id)
t('mostra a segunda loja', '· Loja Zz Serra' in h and f'<option value="{serra.id}" selected' in h)
t('as abas levam a loja', f'{G}missoes/?loja={serra.id}' in h and f'{G}lvut/?loja={serra.id}' in h)


def aviso(h):
    return h.split('data-loja-extra')[1][:700] if 'data-loja-extra' in h else ''


a_s, a_g = aviso(h), aviso(html(cd, G))
t('o aviso traz os pontos de cada loja e a média, nas duas', all(
    'média' in a and 'Loja Zz Serra' in a and 'Loja Zz Glória' in a for a in (a_s, a_g)), a_s)
t('uma loja só: sem aviso', not aviso(html(ca, G)))
t('antes de dezembro/2026 o ranking é o da loja principal', 'loja principal' in aviso(html(cd, G, loja=serra.id, mes='2026-11'))
  and 'média' not in aviso(html(cd, G, loja=serra.id, mes='2026-11')))
t('uma loja só: sem seletor', '<select name="loja"' not in html(ca, G))
t('loja que não é dela cai na principal', '· Loja Zz Glória' in html(cd, G, loja=carapina.id))
h = html(cd, G + 'missoes/', loja=serra.id)
t('os formulários da aba levam a loja', h.count(f'name="loja" value="{serra.id}"') >= 2, h.count('name="loja"'))
r = cd.post(G + 'lancar/', {'acao': 'checklojas', 'loja': serra.id})
t('registra o CheckLojas da segunda loja e volta nela', LancamentoGuardiao.objects.filter(
    loja=serra, competencia=MES, missao='CHECKLOJAS', lancado_por=duda).exists() and f'loja={serra.id}' in r.url, (r.url, msgs(r)))
t('sem mexer na principal', not LancamentoGuardiao.objects.filter(loja=gloria).exists())
r = cd.post(G + 'lancar/', {'acao': 'checklojas', 'loja': carapina.id})
t('loja que não é dela é recusada', LancamentoGuardiao.objects.count() == 1 and 'sua loja' in msgs(r), msgs(r))
r = cd.post(G + 'lancar/', {'acao': 'checklojas'})
t('sem dizer a loja vale a principal, como antes', LancamentoGuardiao.objects.filter(loja=gloria, missao='CHECKLOJAS').exists())
LancamentoGuardiao.objects.filter(loja=gloria).delete()
r = cd.post(G + 'contagem/', {'loja': serra.id, 'categoria': 'PELICULAS', 'itens_contados': '5', 'divergencias': '1'})
c2 = ContagemEstoque.objects.filter(loja=serra, categoria='PELICULAS').first()
t('contagem pela Proteção LVUT na segunda loja', c2 is not None and f'loja={serra.id}' in r.url, msgs(r))
r = cd.post(f'{G}contagem/{c2.id}/regularizar/', {'loja': serra.id, 'regularizacao': 'Zz ok'})
c2.refresh_from_db()
t('regulariza a contagem da segunda loja', c2.regularizada_em is not None and f'loja={serra.id}' in r.url, msgs(r))
h = html(cd, G + 'lvut/', loja=serra.id)
t('a Proteção LVUT inicia na loja escolhida', f'name="loja" value="{serra.id}"' in h)
h = html(cd, G + 'agenda/', loja=serra.id)
t('a Agenda traz o check-list da loja escolhida', 'Zz abrir Serra' in h and 'Zz abrir Glória' not in h)
r = cd.post(G + 'missao/', {'acao': 'nova', 'titulo': 'Zz missão', 'prazo': HOJE.isoformat(), 'loja': serra.id})
t('incluir missão mantém a loja na volta', f'loja={serra.id}' in r.url, r.url)
if g.ciclo_novo(MES):
    r = cd.post(G + 'foto/', {'acao': 'enviar', 'ambiente': 'LOJA', 'loja': serra.id, 'fotos': [foto()]})
    ev = EvidenciaGuardiao.objects.first()
    t('foto da segunda loja', ev and ev.loja == serra and f'loja={serra.id}' in r.url, msgs(r))
    r = cg.get(G + 'missoes/', {'pessoa': duda.id, 'loja': serra.id})
    h = r.content.decode()
    t('o gestor abre a segunda loja da pessoa e avalia a foto', '· Loja Zz Serra' in h and f'value="{ev.id}"' in h)
    cg.post(G + 'foto/', {'acao': 'aprovar', 'foto': ev.id, 'pessoa': duda.id, 'loja': serra.id})
    ev.refresh_from_db()
    t('foto aprovada', ev.status == 'APROVADA')
    r = ca.post(G + 'foto/', {'acao': 'excluir', 'foto': ev.id})
    t('quem não é da loja não mexe na foto', EvidenciaGuardiao.objects.filter(pk=ev.id).exists())
h = html(ce, G)
t('principal de escritório: joga com a loja dos setores', '· Loja Zz Carapina' in h and 'não se aplicam' not in h)
t('sem loja: o aviso continua', 'não se aplicam' in html(co, G))

print('Pontos e ranking')
cache.clear()
rk = {l['pessoa'].id: l for l in g.ranking_do_mes()['linhas']}
tot = lambda p, l: g.calcular(p, loja=l)['total']  # noqa: E731
t('uma linha por pessoa, com as duas lojas', rk[duda.id]['loja'] == 'Loja Zz Glória + Zz Serra' and edu.id not in rk, rk[duda.id]['loja'])
t('as duas lojas têm pontos diferentes', tot(duda, gloria) != tot(duda, serra), (tot(duda, gloria), tot(duda, serra)))
media = round((tot(duda, gloria) + tot(duda, serra)) / 2, 2)
t('o total do ranking é a média das lojas', rk[duda.id]['total'] == media, (rk[duda.id]['total'], media))
prev = [g.calcular(duda, loja=l)['pilares'][0]['pontos'] for l in (gloria, serra)]
t('os pilares também', rk[duda.id]['pilares'][0]['pontos'] == round(sum(prev) / 2, 2), (rk[duda.id]['pilares'][0], prev))
t('a tela mostra a mesma média', f'{g.fmt(media)} pontos' in aviso(html(cd, G)), aviso(html(cd, G)))
t('desempate: média das lojas com foto avaliada', rk[duda.id]['aprovacao'] == g.calcular(duda, loja=serra)['por_chave']
  .get('organizacao', {}).get('aprovacao'))
t('uma loja só: o total de sempre', rk[ana.id]['total'] == g.calcular(ana)['total'] and rk[ana.id]['loja'] == 'Loja Zz Glória')
t('novembro continua pela loja principal', {l['pessoa'].id: l for l in g.ranking_do_mes('2026-11')['linhas']}[duda.id]['total']
  == g.calcular(duda, '2026-11')['total'])
EvidenciaGuardiao.objects.all().delete()
EvidenciaGuardiao.objects.create(loja=serra, competencia=MES, ambiente='LOJA', foto='x.jpg', enviada_por=duda)
User.objects.filter(pk=bia.pk).update(sector=ilha)
t('foto pendente da segunda loja segura a homologação', g.fotos_sem_avaliacao(MES) == 1)
User.objects.filter(pk=bia.pk).update(sector=serra)
EvidenciaGuardiao.objects.all().delete()
cache.clear()
h = html(cd, G + 'destaque/')
t('Guardiões em Destaque mostra as duas lojas', 'Loja Zz Glória + Zz Serra' in h)
depois = (MES + timezone.timedelta(days=40))
FechamentoGuardiao.objects.create(competencia=MES, dp_validado_em=timezone.now(), dp_validado_por=gil)
erro = g.homologar(MES, gil, hoje=depois)
guardada = next(l for l in FechamentoGuardiao.objects.get().linhas or [{'id': duda.id, 'total': None}] if l['id'] == duda.id)
t('a homologação guarda a média', not erro and guardada['total'] is not None and guardada['loja'] == 'Loja Zz Glória + Zz Serra', (erro, guardada))
f = FechamentoGuardiao.objects.get()
f.linhas = [{**l, 'total': 99.5} if l['id'] == duda.id else l for l in f.linhas]
f.save()
t('mês homologado com outra média: avisa nas duas lojas', all('Este mês foi homologado' in html(cd, G, loja=l.id) for l in (gloria, serra)))
f.linhas = [{**l, 'total': media} if l['id'] == duda.id else l for l in f.linhas]
f.save()
t('com a mesma média, não avisa em nenhuma', not any('Este mês foi homologado' in html(cd, G, loja=l.id) for l in (gloria, serra)))
FechamentoGuardiao.objects.all().delete()
cache.clear()

print('Gestão de Mercadorias')
with mock.patch('rotina_adm.chips.conferir_em_segundo_plano', lambda *a, **k: False), \
        mock.patch('rotina_adm.chips.conferir', lambda *a, **k: {}):
    h = html(cd, CH, loja=serra.id)
    t('abre a segunda loja com o seletor', 'Carlos' in h and 'Gabi' not in h and '<select name="loja"' in h)
    r = cd.post(CH + 'entregar/', {'loja': serra.id, 'consultor': carlos.id, 'tipo': 'PELICULA', 'modo': 'quantidade',
                                   'descricao': 'Zz película', 'quantidade': '3', 'data': HOJE.isoformat()})
    i = ItemConsultor.objects.first()
    t('entrega na segunda loja e volta nela', i and i.loja == serra and f'loja={serra.id}' in r.url, (r.url, msgs(r)))
    r = cd.post(CH + 'acao/', {'loja': serra.id, 'acao': 'devolver', 'itens': [i.id]})
    i.refresh_from_db()
    t('devolve na segunda loja', i.situacao == 'DEVOLVIDO', msgs(r))
    cd.post(CH + 'entregar/', {'loja': carapina.id, 'consultor': gabi.id, 'tipo': 'PELICULA', 'modo': 'quantidade',
                               'descricao': 'Zz outra', 'quantidade': '3', 'data': HOJE.isoformat()})
    t('loja que não é dela é recusada, sem cair em outra', ItemConsultor.objects.count() == 1)
    t('exporta a segunda loja', cd.get(CH + 'exportar/', {'loja': serra.id}).status_code == 200
      and f'exportar/?loja={serra.id}' in h)
    t('uma loja só: sem seletor e a dela', '<select name="loja"' not in html(ca, CH, loja=serra.id)
      and 'Carlos' not in html(ca, CH, loja=serra.id))

print('App')
M = '/api/mobile/v1/m/rotina_adm'


def app(u):
    r = Client().post('/api/mobile/v1/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'}, content_type='application/json')
    return Client(HTTP_AUTHORIZATION=f"Bearer {r.json().get('token', '')}")


ad, aa = app(duda), app(ana)
j = ad.get(f'{M}/inicio/', {'loja': serra.id}).json()
t('central: as lojas da pessoa e a escolhida', [x['id'] for x in j['lojas']] == [gloria.id, serra.id] and j['loja']['id'] == serra.id, j.get('lojas'))
j = aa.get(f'{M}/inicio/', {'loja': serra.id}).json()
t('uma loja só: lista vazia, como antes', j['lojas'] == [] and j['loja']['id'] == gloria.id)
j = ad.get(f'{M}/guardiao/', {'loja': serra.id}).json()
t('Missão Guardião na loja escolhida', j['loja']['id'] == serra.id and [x['id'] for x in j['lojas']] == [gloria.id, serra.id]
  and j['media_lojas']['total'] == media and len(j['media_lojas']['lojas']) == 2, j.get('media_lojas'))
j = aa.get(f'{M}/guardiao/').json()
t('uma loja só', j['lojas'] == [] and j['media_lojas'] is None)
j = ad.get(f'{M}/guardiao/destaque/').json()
t('ranking no app com a média', j['minha']['total'] == media and j['minha']['loja'] == 'Loja Zz Glória + Zz Serra', j['minha'])
LancamentoGuardiao.objects.all().delete()
r = ad.post(f'{M}/guardiao/lancar/', {'acao': 'checklojas', 'loja': serra.id}, content_type='application/json')
t('CheckLojas pelo app na segunda loja', r.status_code == 200 and LancamentoGuardiao.objects.get().loja == serra, r.content[:200])
r = ad.post(f'{M}/guardiao/lancar/', {'acao': 'checklojas', 'loja': carapina.id}, content_type='application/json')
t('loja de outra pessoa: recusada', r.status_code == 400 and LancamentoGuardiao.objects.count() == 1)
j = ad.get(f'{M}/recuperacao/', {'loja': serra.id}).json()
t('recuperação da segunda loja', j['loja']['id'] == serra.id and j['pode_marcar'])
r = ad.post(f'{M}/recuperacao/', {'acao': 'localizar', 'loja': serra.id, 'codigo': 'zz'}, content_type='application/json')
t('a resposta da recuperação é da loja mandada', r.json()['loja']['id'] == serra.id, r.content[:200])
j = ad.get(f'{M}/guardiao/chips/', {'loja': serra.id}).json()
t('mercadorias da segunda loja', j['loja']['id'] == serra.id and [x['id'] for x in j['lojas']] == [gloria.id, serra.id])

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
