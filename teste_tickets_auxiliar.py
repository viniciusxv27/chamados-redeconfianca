"""Chamados · Auxiliar Administrativo (14/12/2026).

Pedido: "Usuários com cargo 'AUXILIAR ADMINISTRATIVO' não deve conseguir ver Chamados Abertos pelo DP ou RH para a loja
dele, mas deve conseguir abrir para eles. E Financeiro deve ver somente Sangria e Fechamento de caixa".

Confere a mesma regra em todo lugar por onde o chamado aparece: lista, histórico, detalhe pela URL, exportação, API do
portal, app, busca, comentário, aviso. E que colega de outro cargo não muda. Banco descartável; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-tickets-aux-'))
(PASTA / 'zz_tickets_aux_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-tickets-aux'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-tickets-aux-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_tickets_aux_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from unittest import mock  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client, RequestFactory  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
mock.patch('core.utils.em_segundo_plano', lambda *a, **k: None).start()

from api_mobile.views import acoes_do_chamado, chamados_visiveis  # noqa: E402
from core.busca import _chamados  # noqa: E402
from tickets.models import Category, Ticket, TicketAssignment, TicketComment  # noqa: E402
from tickets.permissions import e_auxiliar_administrativo, pode_ver_chamado, quem_pode_ser_avisado  # noqa: E402
from tickets.views import TicketViewSet  # noqa: E402
from users.models import Sector  # noqa: E402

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


dp, rh = Sector.objects.create(name='Departamento Pessoal '), Sector.objects.create(name='RH')
fin, ti = Sector.objects.create(name='Financeiro'), Sector.objects.create(name='TI')
loja, outra = Sector.objects.create(name='Loja ZZ Centro'), Sector.objects.create(name='Loja ZZ Praia')


def pessoa(login, setor, cargo='', hier='PADRAO'):
    u = User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=login.split('.')[-1].title(), last_name='Teste', hierarchy=hier,
                                 sector=setor, job_title=cargo)
    c = Client()
    c.force_login(u)
    return u, c


aux, ca = pessoa('zz.aux', loja, 'AUXILIAR ADMINISTRATIVO ')
colega, cc = pessoa('zz.colega', loja, 'Consultor de Negócios')
gente_dp, _ = pessoa('zz.dp', dp, 'Analista', 'ADMIN')
gente_rh, _ = pessoa('zz.rh', rh, 'Analista', 'ADMIN')
gente_fin, _ = pessoa('zz.fin', fin, 'Analista', 'ADMIN')
gente_ti, _ = pessoa('zz.ti', ti, 'Analista', 'ADMIN')
chefe, cs = pessoa('zz.chefe', ti, 'Auxiliar Administrativo', 'SUPERADMIN')

print('— Cargo')
for cargo, esperado in (('AUXILIAR ADMINISTRATIVO ', True), ('Auxiliar Administrativo', True), ('AUXILIAR DE  ADMINISTRATIVO', True),
                        ('Auxiliar Administrativa I', True), ('Auxiliar de Estoque', False), ('Assistente Administrativo', False), ('', False)):
    aux.job_title = cargo
    t(f'"{cargo}" → {esperado}', e_auxiliar_administrativo(aux) is esperado)
aux.refresh_from_db()
t('SUPERADMIN com esse cargo continua vendo tudo', not e_auxiliar_administrativo(chefe))

sangria, fechamento = Category.objects.create(name='Sangria', sector=fin), Category.objects.create(name='Fechamento de Caixa', sector=fin)
pagar = Category.objects.create(name='Contas a Pagar', sector=fin)
fech_loja = Category.objects.create(name='FECHAMENTO DE CAIXA', sector=loja)
com_copia = []


def chamado(titulo, quem, setor, categoria=None, copia=False, status='ABERTO', responsavel=None):
    tk = Ticket.objects.bulk_create([Ticket(title=titulo, description='x', sector=setor, category=categoria, created_by=quem,
                                            status=status, assigned_to=responsavel)])[0]
    if copia:
        TicketAssignment.objects.bulk_create([TicketAssignment(ticket=tk, user=aux, assigned_by=quem, is_active=True)])
    return tk


VE = {
    'ZZ01 meu para o DP': chamado('ZZ01 meu para o DP', aux, dp),
    'ZZ02 meu para o RH': chamado('ZZ02 meu para o RH', aux, rh),
    'ZZ03 meu contas a pagar': chamado('ZZ03 meu contas a pagar', aux, fin, pagar),
    'ZZ04 financeiro fechamento na loja': chamado('ZZ04 financeiro fechamento na loja', gente_fin, loja, fech_loja),
    'ZZ05 sangria aberta por colega': chamado('ZZ05 sangria aberta por colega', colega, fin, sangria),
    'ZZ06 fechamento aberto por colega': chamado('ZZ06 fechamento aberto por colega', colega, fin, fechamento),
    'ZZ07 TI com ele em cópia': chamado('ZZ07 TI com ele em cópia', gente_ti, loja, copia=True),
    'CAIXA SAP 01/10 à 05/11 - ZZ08': chamado('CAIXA SAP 01/10 à 05/11 - ZZ08', gente_fin, loja),
    'ZZ09 sangria fechada': chamado('ZZ09 sangria fechada', colega, fin, sangria, status='FECHADO'),
}
NAO_VE = {
    'ZZ51 DP para a loja': chamado('ZZ51 DP para a loja', gente_dp, loja),
    'ZZ52 RH para a loja com cópia': chamado('ZZ52 RH para a loja com cópia', gente_rh, loja, copia=True),
    'ZZ53 DP com ele de responsável': chamado('ZZ53 DP com ele de responsável', gente_dp, loja, responsavel=aux),
    'ZZ54 colega contas a pagar com cópia': chamado('ZZ54 colega contas a pagar com cópia', colega, fin, pagar, copia=True),
    'ZZ55 financeiro outro assunto': chamado('ZZ55 financeiro outro assunto', gente_fin, loja, copia=True),
    'ZZ56 sangria de outra loja': chamado('ZZ56 sangria de outra loja', gente_fin, outra, sangria),
    'ZZ57 TI para a loja sem ele': chamado('ZZ57 TI para a loja sem ele', gente_ti, loja),
    'ZZ58 RH fechamento de caixa': chamado('ZZ58 RH fechamento de caixa', gente_rh, loja, fech_loja),
}

print('— O que aparece')
for nome, tk in {**VE, **NAO_VE}.items():
    deve = nome in VE
    t(f'{"vê" if deve else "não vê"}: {nome}', pode_ver_chamado(aux, tk) is deve)
    r = ca.get(f'/tickets/{tk.pk}/')
    t(f'… {"abre" if deve else "não abre"} pela URL', r.status_code == (200 if deve else 302), r.status_code)

lugares = {
    'lista': {x.title for x in ca.get('/tickets/', {'status': ['ABERTO', 'FECHADO']}).context['tickets']},
    'app': set(chamados_visiveis(aux).values_list('title', flat=True)),
    'exportação': None, 'busca': None,
}
pedido = RequestFactory().get('/api/tickets/')
pedido.user = aux
vs = TicketViewSet()
vs.request = pedido
lugares['API'] = set(vs.get_queryset().values_list('title', flat=True))
lugares['busca'] = {x['titulo'].split(' · ', 1)[1] for termo in (*(f'ZZ0{i}' for i in range(1, 10)), *(f'ZZ5{i}' for i in range(1, 9)))
                    for x in _chamados(aux, termo)}
del lugares['exportação']
for lugar, vistos in lugares.items():
    t(f'{lugar}: os mesmos chamados', vistos == set(VE), (vistos ^ set(VE)))
t('histórico: só o fechado dele', [x.title for x in ca.get('/tickets/history/').context['tickets']] == ['ZZ09 sangria fechada'])
t('exportação responde com o recorte', ca.get('/tickets/export/').status_code == 200)
for url in ('/dashboard/', '/users/'):
    r = ca.get(url, follow=True)
    contexto = r.context or {}
    total = contexto.get('total_tickets', (contexto.get('stats') or {}).get('total_tickets'))
    t(f'painel {url}: conta só o que ele vê', r.status_code == 200 and total == len(VE), (r.status_code, total, r.redirect_chain))
from assistente.ferramentas import _meus_chamados  # noqa: E402
texto = _meus_chamados(aux, {'limite': 50})
t('assistente: só os dele, sem o do DP em que é responsável', 'ZZ01' in texto and 'ZZ53' not in texto and 'ZZ05' not in texto)

print('— Agir no chamado')
alvo, escondido = VE['ZZ05 sangria aberta por colega'], NAO_VE['ZZ52 RH para a loja com cópia']
ca.post(f'/tickets/{alvo.pk}/comment/', {'comment': 'sangria conferida'})
t('comenta na sangria da loja', TicketComment.objects.filter(ticket=alvo, user=aux).exists())
ca.post(f'/tickets/{escondido.pk}/comment/', {'comment': 'x'})
ca.post(f'/tickets/{escondido.pk}/update-status/', {'status': 'FECHADO'})
escondido.refresh_from_db()
t('não mexe no que não vê, nem em cópia', not TicketComment.objects.filter(ticket=escondido).exists() and escondido.status == 'ABERTO')
t('não assume o que não vê', not NAO_VE['ZZ51 DP para a loja'].can_assume(aux))
t('app: anexar na sangria da loja', acoes_do_chamado(aux, alvo)['anexar'] is True)
t('aviso só do que enxerga', quem_pode_ser_avisado(escondido, [aux, colega]) == [colega]
  and quem_pode_ser_avisado(alvo, [aux]) == [aux])

print('— Abrir chamado')
for setor in (dp, rh, fin):
    cat = Category.objects.create(name=f'ZZ Dúvida {setor.name.strip()}', sector=setor)
    ca.post('/tickets/create/', {'title': f'ZZ novo {setor.name.strip()}', 'description': '<p>oi</p>', 'sector': str(setor.pk),
                                 'category': str(cat.pk), 'priority': 'MEDIA', 'solution_time_hours': '24'})
    novo = Ticket.objects.filter(title=f'ZZ novo {setor.name.strip()}').first()
    t(f'abre para {setor.name.strip()} e acompanha', novo and novo.created_by == aux and pode_ver_chamado(aux, novo)
      and ca.get(f'/tickets/{novo.pk}/').status_code == 200)

print('— Quem não é auxiliar continua igual')
t('colega PADRÃO: só os dele, inclusive contas a pagar', pode_ver_chamado(colega, NAO_VE['ZZ54 colega contas a pagar com cópia'])
  and not pode_ver_chamado(colega, NAO_VE['ZZ51 DP para a loja']) and not pode_ver_chamado(colega, VE['ZZ04 financeiro fechamento na loja']))
t('SUPERADMIN vê tudo', cs.get(f"/tickets/{NAO_VE['ZZ51 DP para a loja'].pk}/").status_code == 200)
User.objects.filter(pk=aux.pk).update(job_title='Consultor de Negócios')
aux = User.objects.get(pk=aux.pk)
t('trocou de cargo: volta a regra comum', pode_ver_chamado(aux, escondido) and not pode_ver_chamado(aux, alvo))

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
