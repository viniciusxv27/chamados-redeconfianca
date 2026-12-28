"""/agenda/: visual novo e Google Agenda por pessoa.

Pedido (28/12/2026): "Melhore o layout para ficar dinamico, interativo e bonito, igual fizemos na home (/)" e "Integre com
google para cada usuário poder conectar a sua e puxar". Banco descartável; o Google é simulado (httpx.MockTransport),
nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-agenda-google-'))
(PASTA / 'zz_agenda_google_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-agenda-google'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-agenda-google-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_agenda_google_settings'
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
import json  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402
from datetime import timedelta  # noqa: E402
from unittest import mock  # noqa: E402
from urllib.parse import parse_qs, urlsplit  # noqa: E402

import httpx  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.db import DatabaseError  # noqa: E402
from django.test import override_settings  # noqa: E402

from agenda import google as g  # noqa: E402
from agenda.models import CalendarEvent, ConfigGoogleAgenda, ContaGoogleAgenda, EventParticipant  # noqa: E402
from core.models import AcessoPagina  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:600]}')


def gente(login, nome, **kw):
    return User.objects.create_user(username=f'zz.ag.{login}', email=f'zz.ag.{login}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome, last_name='Teste', **kw)


def cli(u):
    c = Client()
    c.force_login(u)
    return c


class Google:
    """O Google de mentira: guarda os pedidos e responde o que o teste mandar."""

    def __init__(self):
        self.pedidos, self.token, self.escopo, self.renova = [], 'zz-acesso-1', g.ESCOPOS, 200
        self.eventos, self.status, self.lista_status, self.revogados, self.cai = {}, {}, 200, [], False

    def __call__(self, req):
        if self.cai:
            raise httpx.ConnectError('zz sem rede', request=req)
        url, corpo = str(req.url), parse_qs(req.content.decode())
        self.pedidos.append((req.method, url, corpo, req.headers.get('authorization', '')))
        if url.startswith(g.URL_TOKEN):
            if corpo['grant_type'] == ['refresh_token']:
                if self.renova != 200:
                    return httpx.Response(self.renova, json={'error': 'invalid_grant'})
                self.token = 'zz-acesso-novo'
                return httpx.Response(200, json={'access_token': self.token, 'expires_in': 3600})
            if corpo['code'] == ['ruim']:
                return httpx.Response(400, json={'error': 'invalid_grant'})
            return httpx.Response(200, json={'access_token': self.token, 'refresh_token': 'zz-refresh', 'expires_in': 3600, 'scope': self.escopo})
        if url.startswith(g.URL_REVOGAR):
            self.revogados += corpo['token']
            return httpx.Response(200, json={})
        if req.headers.get('authorization') != f'Bearer {self.token}':
            return httpx.Response(401, json={'error': {'code': 401, 'status': 'UNAUTHENTICATED'}})
        if 'calendarList' in url:
            return httpx.Response(self.lista_status, json={'items': [
                {'id': 'ana@exemplo-teste.local', 'summary': 'Ana', 'primary': True, 'backgroundColor': '#0b8043'},
                {'id': 'familia', 'summary': 'Família', 'selected': True, 'backgroundColor': 'red;}'},
                {'id': 'feriados#x', 'summary': 'Feriados', 'backgroundColor': '#3f51b5'}]})
        ag = httpx.URL(url).path.split('/calendars/')[1].rsplit('/', 1)[0]
        return httpx.Response(self.status.get(ag, 200), json={'items': self.eventos.get(ag, [])})


falso = Google()
g._cliente = lambda: httpx.Client(transport=httpx.MockTransport(falso))
captura = []


class Guarda(logging.Handler):
    def emit(self, r):
        captura.append(r.getMessage())


logging.getLogger('agenda').addHandler(Guarda())
logging.getLogger('agenda').setLevel(logging.INFO)

ana, bia = gente('ana', 'Ana', hierarchy='PADRAO'), gente('bia', 'Bia', hierarchy='PADRAO')
adm = gente('adm', 'Adm', hierarchy='SUPERADMIN')
agora = timezone.now()
ev = CalendarEvent.objects.create(owner=ana, title='ZZ Reunião', event_type='meeting', color='#16a34a', start=agora + timedelta(hours=1),
                                  end=agora + timedelta(hours=2))
EventParticipant.objects.create(event=ev, user=bia, status='pending')
c = cli(ana)

print('TELA')
r = c.get('/agendas/')
t('/agendas/ leva para /agenda/', r.status_code == 302 and r['Location'] == '/agenda/')
h = c.get('/agenda/').content.decode()
t('visual da home e o calendário novo', all(x in h for x in ('rc-hero', 'id="agSemana"', 'id="agProximos"', 'id="agChips"', 'agenda/agenda.js', 'agenda/agenda.css')))
t('tudo o que a tela já fazia continua', all(x in h for x in ('id="eventModal"', 'id="detailModal"', 'id="invitationsModal"', 'openInvitationsModal()', '/agenda/solicitacoes/', '/agenda/transcricoes/', 'id="userSearch"', 'participantSearch')))
t('nenhum comentário do template vaza', '{#' not in h and '{% ' not in h)
t('convite pendente aparece no atalho', re.search(r'id="agConvites">1<', cli(bia).get('/agenda/').content.decode()))
t('agenda completa de outro só para o SUPERADMIN', 'id="viewFullCalendar"' not in h and 'id="viewFullCalendar"' in cli(adm).get('/agenda/').content.decode())
js, css = (pathlib.Path('static/agenda') / n for n in ('agenda.js', 'agenda.css'))
t('respeita quem pede menos animação', 'prefers-reduced-motion' in css.read_text() and 'prefers-reduced-motion' in js.read_text())
r = c.get('/agenda/api/events/', {'start': agora.isoformat(), 'end': (agora + timedelta(days=1)).isoformat()}).json()
t('os compromissos do portal continuam saindo', len(r) == 1 and r[0]['title'] == 'ZZ Reunião' and r[0]['extendedProps']['is_owner'])

print('SEM CONFIGURAÇÃO')
t('a pessoa não vê botão que não funciona', 'Conectar minha conta' not in h and 'Falta configurar' not in h)
t('o SUPERADMIN vê o caminho', 'Falta configurar' in cli(adm).get('/agenda/').content.decode())
r = c.post('/agenda/google/conectar/')
t('conectar sem configuração volta com aviso', r.status_code == 302 and r['Location'] == '/agenda/' and not falso.pedidos)
with mock.patch.object(ContaGoogleAgenda.objects, 'filter', side_effect=DatabaseError('zz')), mock.patch.object(ConfigGoogleAgenda.objects, 'filter', side_effect=DatabaseError('zz')):
    t('antes da migração a agenda abre', c.get('/agenda/').status_code == 200)

print('CONFIGURAÇÃO')
r = c.get('/agenda/google/configurar/')
t('só o SUPERADMIN entra', r.status_code == 302)
c.post('/agenda/google/configurar/', {'client_id': 'invasor', 'client_secret': 'x'})
t('e só ele grava', not ConfigGoogleAgenda.objects.exists())
ca = cli(adm)
with override_settings(ALLOWED_HOSTS=['*']):
    h = ca.get('/agenda/google/configurar/', headers={'host': 'portal.exemplo-teste.local'}).content.decode()
t('mostra o endereço de retorno em https', 'value="https://portal.exemplo-teste.local/agenda/google/retorno/"' in h, re.findall(r'value="(http[^"]+)', h))
ca.post('/agenda/google/configurar/', {'client_id': ' zz-id.apps ', 'client_secret': 'zz-segredo-secreto'})
cfg = ConfigGoogleAgenda.objects.get()
t('guarda o segredo cifrado', cfg.client_id == 'zz-id.apps' and cfg.client_secret_cifrado and 'segredo-secreto' not in cfg.client_secret_cifrado)
t('e ele não volta para a tela', 'zz-segredo-secreto' not in ca.get('/agenda/google/configurar/').content.decode())
ca.post('/agenda/google/configurar/', {'client_id': 'zz-id.apps', 'client_secret': ''})
t('em branco mantém o segredo', g._credenciais() == ('zz-id.apps', 'zz-segredo-secreto'))

print('CONECTAR')
t('agora a pessoa vê o botão', 'Conectar minha conta' in c.get('/agenda/').content.decode())
t('por GET não conecta', c.get('/agenda/google/conectar/').status_code == 405)
wv = {'user-agent': 'Mozilla/5.0 (Linux; Android 14; SM; wv) AppleWebKit Version/4.0 Chrome/130 Mobile Safari/537.36'}
t('dentro do aplicativo explica o caminho', 'por dentro do aplicativo' in c.get('/agenda/', headers=wv).content.decode() and c.post('/agenda/google/conectar/', headers=wv)['Location'] == '/agenda/')


def iniciar(cl=c):
    q = parse_qs(urlsplit(cl.post('/agenda/google/conectar/')['Location']).query)
    return {k: v[0] for k, v in q.items()}


q = iniciar()
t('pede só leitura, com refresh, state e PKCE', q['scope'] == g.ESCOPOS and 'readonly' in q['scope'] and q['access_type'] == 'offline' and q['prompt'] == 'consent'
  and q['code_challenge_method'] == 'S256' and len(q['state']) > 30, q)
t('o segredo não vai no endereço', 'secret' not in str(q))
r = c.get('/agenda/google/retorno/', {'code': 'bom', 'state': 'outro'})
t('state que não confere é recusado', not g.conta(ana).conectada and not falso.pedidos)
t('state de outra pessoa também', cli(bia).get('/agenda/google/retorno/', {'code': 'bom', 'state': q['state']}).status_code == 302 and not falso.pedidos)
c.get('/agenda/google/retorno/', {'error': 'access_denied', 'state': q['state']})
t('cancelar no Google não conecta', not g.conta(ana).conectada)
c.get('/agenda/google/retorno/', {'code': 'ruim', 'state': q['state']})
t('código recusado não conecta', not g.conta(ana).conectada)
n = len(falso.pedidos)
c.get('/agenda/google/retorno/', {'code': 'bom', 'state': q['state']})
t('o state vale uma vez só', len(falso.pedidos) == n)
q = iniciar()
ContaGoogleAgenda.objects.filter(user=ana).update(estado_em=agora - timedelta(minutes=16))
c.get('/agenda/google/retorno/', {'code': 'bom', 'state': q['state']})
t('e por 15 minutos', len(falso.pedidos) == n)
falso.escopo = g.ESCOPO_LISTA
q = iniciar()
c.get('/agenda/google/retorno/', {'code': 'bom', 'state': q['state']})
t('sem a permissão dos compromissos: não conecta e devolve a autorização', not g.conta(ana).conectada and falso.revogados == ['zz-refresh'])
falso.escopo = g.ESCOPOS
q = iniciar()
r = c.get('/agenda/google/retorno/', {'code': 'zz-codigo-bom', 'state': q['state']})
conta = g.conta(ana)
troca = [p for p in falso.pedidos if p[2].get('code') == ['zz-codigo-bom']][0][2]
t('conectou', r['Location'] == '/agenda/' and conta.conectada and conta.email == 'ana@exemplo-teste.local')
t('o verificador confere com o desafio', g.desafio_pkce(troca['code_verifier'][0]) == q['code_challenge'])
t('tokens cifrados', 'zz-' not in conta.access_token_cifrado + conta.refresh_token_cifrado and g._decifrar(conta.refresh_token_cifrado) == 'zz-refresh')
t('o código do Google não fica no registro de páginas', not AcessoPagina.objects.filter(consulta__contains='zz-codigo-bom').exists())
t('liga a principal e as que ela vê no Google', [(a['id'], a['ligado']) for a in conta.agendas] == [('ana@exemplo-teste.local', True), ('familia', True), ('feriados#x', False)], conta.agendas)
t('cor inválida não entra no HTML', conta.agendas[1]['cor'] == g.COR_PADRAO)
h = c.get('/agenda/').content.decode()
t('a tela mostra a conta e as agendas', 'ana@exemplo-teste.local' in h and 'Família' in h and 'data-google="1"' in h and 'zz-refresh' not in h)

print('COMPROMISSOS')
falso.eventos = {'ana@exemplo-teste.local': [
    {'id': '1', 'summary': 'Dentista', 'location': 'Centro', 'description': 'Levar <b>exame</b>', 'start': {'dateTime': '2026-12-29T16:00:00-03:00'},
     'end': {'dateTime': '2026-12-29T17:00:00-03:00'}, 'htmlLink': 'https://calendar.google.com/e', 'hangoutLink': 'javascript:alert(1)'},
    {'id': '2', 'summary': 'Viagem', 'start': {'date': '2026-12-30'}, 'end': {'date': '2027-01-02'}},
    {'id': '3', 'summary': 'Cancelado', 'status': 'cancelled'},
    {'id': '4', 'summary': 'Recusei', 'start': {'date': '2026-12-30'}, 'end': {'date': '2026-12-31'}, 'attendees': [{'self': True, 'responseStatus': 'declined'}]},
    {'id': '5', 'summary': 'Escritório', 'eventType': 'workingLocation', 'start': {'date': '2026-12-30'}, 'end': {'date': '2026-12-31'}}],
    'familia': [{'id': '1', 'start': {'date': '2026-12-31'}, 'end': {'date': '2027-01-01'}}]}
per = {'start': '2026-12-01T00:00:00-03:00', 'end': '2027-01-11T00:00:00-03:00'}
n = len(falso.pedidos)
r = c.get('/agenda/google/eventos/', per).json()['eventos']
nomes = {e['title']: e for e in r}
t('puxa das agendas ligadas, sem cancelado, recusado nem local de trabalho', set(nomes) == {'Dentista', 'Viagem', '(sem título)'}, list(nomes))
t('não pede a agenda desligada', len(falso.pedidos) == n + 2 and not any('feriados' in p[1] for p in falso.pedidos[n:]))
t('dia inteiro sai como dia inteiro', nomes['Viagem']['allDay'] and nomes['Viagem']['start'] == '2026-12-30' and nomes['Viagem']['end'] == '2027-01-02')
t('não dá para editar no portal', all(e['editable'] is False for e in r))
t('link que não é https não passa, e a descrição vem sem HTML', nomes['Dentista']['extendedProps']['link'] == '' and '<b>' not in nomes['Dentista']['extendedProps']['description'])
t('mesmo código em duas agendas não se mistura', len({e['id'] for e in r}) == 3)
c.get('/agenda/google/eventos/', per)
t('a segunda vez vem do cache', len(falso.pedidos) == n + 2)
t('nada é gravado no portal', CalendarEvent.objects.count() == 1)
t('período enorme não vai ao Google', c.get('/agenda/google/eventos/', {'start': '2020-01-01', 'end': '2027-01-01'}).json()['eventos'] == [])
t('período inválido não quebra', c.get('/agenda/google/eventos/', {'start': 'x'}).json() == {'eventos': []})

print('SÓ A DONA VÊ')
r = cli(adm).get('/agenda/google/eventos/', {**per, 'user_id': ana.pk}).json()
t('nem o SUPERADMIN lê os compromissos dela', r['eventos'] == [] and r['reconectar'])
h = cli(adm).get(f'/agenda/usuario/{ana.pk}/').content.decode()
t('ver a agenda de outra pessoa não traz o Google', 'agGoogle"' not in h and 'data-google=""' in h and 'ana@exemplo-teste.local' not in h)
t('sem login não responde', Client().get('/agenda/google/eventos/', per).status_code == 302)

print('ESCOLHER AGENDAS')


def posta(corpo, cl=c):
    return cl.post('/agenda/google/agendas/', json.dumps(corpo), content_type='application/json')


r = posta({'ligadas': ['feriados#x', 'de-outra-pessoa']})
t('liga só as da conta', [a['id'] for a in r.json()['agendas'] if a['ligado']] == ['feriados#x'])
c.get('/agenda/google/eventos/', per)
t('o nome da agenda vai codificado no endereço', 'feriados%23x' in falso.pedidos[-1][1], falso.pedidos[-1][1])
t('atualizar mantém a escolha', [a['id'] for a in posta({'atualizar': True}).json()['agendas'] if a['ligado']] == ['feriados#x'])
t('pedido torto é recusado', c.post('/agenda/google/agendas/', '[1]', content_type='application/json').status_code == 400)
t('quem não conectou recebe aviso', posta({'ligadas': []}, cli(bia)).status_code == 400)
posta({'ligadas': ['ana@exemplo-teste.local', 'familia']})

print('RENOVAÇÃO E QUEDAS')
cache.clear()
ContaGoogleAgenda.objects.filter(user=ana).update(expira_em=agora)
r = c.get('/agenda/google/eventos/', per).json()
t('token vencido renova sozinho', len(r['eventos']) == 3 and falso.pedidos[-1][3] == 'Bearer zz-acesso-novo')
t('e o refresh antigo continua guardado', g._decifrar(g.conta(ana).refresh_token_cifrado) == 'zz-refresh')
cache.clear()
falso.token = 'zz-outro'                       # o Google passou a recusar o token guardado
t('401 renova uma vez e segue', len(c.get('/agenda/google/eventos/', per).json()['eventos']) == 3)
cache.clear()
falso.status = {'familia': 404}
t('agenda que sumiu não derruba a outra', len(c.get('/agenda/google/eventos/', per).json()['eventos']) == 2)
falso.status = {'familia': 403, 'ana@exemplo-teste.local': 403}
r = c.get('/agenda/google/eventos/', per).json()
t('recusa geral vira aviso', r['eventos'] == [] and 'aviso' in r and g.conta(ana).conectada)
falso.status, falso.cai = {}, True
r = c.get('/agenda/google/eventos/', per)
t('sem rede: aviso, sem erro 500 e sem perder a conexão', r.status_code == 200 and 'Google' in r.json()['aviso'] and g.conta(ana).conectada)
falso.cai, falso.renova = False, 400
ContaGoogleAgenda.objects.filter(user=ana).update(expira_em=agora)
r = c.get('/agenda/google/eventos/', per).json()
t('autorização retirada no Google: pede para conectar de novo', r.get('reconectar') and not g.conta(ana).conectada)
t('e a tela avisa', 'A conexão com o Google caiu' in c.get('/agenda/').content.decode())

print('DESCONECTAR')
falso.renova = 200
q = iniciar()
c.get('/agenda/google/retorno/', {'code': 'bom', 'state': q['state']})
falso.revogados.clear()
t('por GET não desconecta', c.get('/agenda/google/desconectar/').status_code == 405 and g.conta(ana).conectada)
c.post('/agenda/google/desconectar/')
t('devolve a autorização e apaga tudo', falso.revogados == ['zz-refresh'] and g.conta(ana) is None)
q = iniciar()
c.get('/agenda/google/retorno/', {'code': 'bom', 'state': q['state']})
falso.cai = True
c.post('/agenda/google/desconectar/')
t('sem rede desconecta do mesmo jeito', g.conta(ana) is None)
t('nenhum token, código ou segredo nos registros', not re.search(r'zz-(acesso|refresh|codigo|segredo)', ' '.join(captura)), captura)

print(f'\n{ok} ok / {fail} falhas')
sys.exit(1 if fail else 0)
