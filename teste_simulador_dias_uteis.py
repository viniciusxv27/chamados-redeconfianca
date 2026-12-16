"""Simulador (16/12/2026): o SUPERADMIN edita os dias úteis do mês.

Pedido: "Permita o SUPERADMIN editar os DU do mes e selecionar os dias dos feriados para calcular
corretamente."

- /simulator/admin/dias-uteis/?mes=AAAA-MM: calendário; dia marcado conta, dia da semana
  desmarcado é feriado (com nome). "Voltar ao padrão" apaga o calendário do mês.
- get_business_days_info() lê o calendário salvo; sem ele, segunda a sexta menos os feriados nacionais.
- Tabela da rede e médias, que ficam em cache o dia todo, vencem quando os dias úteis mudam.

Banco sqlite descartável (syncdb, sem migrations); rede bloqueada.
"""

import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-sim-du-'))
(PASTA / 'zz_sim_du_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sdu'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-sdu-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_sim_du_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from datetime import date  # noqa: E402

from django.core.cache import cache  # noqa: E402
from django.urls import reverse  # noqa: E402

from simulator import averages, projecao, services as sv, sql_realizado, tabela  # noqa: E402
from simulator.models import CalendarioDiasUteis  # noqa: E402
from users.models import Sector, User  # noqa: E402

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


mock.patch('requests.sessions.Session.request', side_effect=sem_rede).start()
mock.patch.object(sv.timezone, 'localdate', return_value=date(2026, 12, 16)).start()

loja = Sector.objects.create(name='Loja Teste')


def pessoa(nome, hierarquia):
    return User.objects.create_user(username=nome, email=f'{nome}@x.com', password='x', first_name=nome,
                                    last_name='Teste', hierarchy=hierarquia, sector=loja)


chefe, comum, admin = pessoa('chefe', 'SUPERADMIN'), pessoa('comum', 'PADRAO'), pessoa('adm', 'ADMIN')


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


URL = reverse('simulator:admin_dias_uteis')
c = cliente(chefe)
PADRAO_DEZ = [d for d in range(1, 32) if date(2026, 12, d).weekday() < 5 and d != 25]

print('== PADRÃO ==')
t('dezembro sem calendário: 11 de 22', sv.get_business_days_info() == (11, 22), sv.get_business_days_info())
t('20/11 é feriado nacional (novembro de 2026 tem 19)', sv.get_business_days_info(date(2026, 11, 30))[1] == 19,
  sv.get_business_days_info(date(2026, 11, 30)))

print('== QUEM ENTRA ==')
t('SUPERADMIN abre', c.get(URL).status_code == 200)
for u in (comum, admin):
    r = cliente(u).post(URL, {'mes': '2026-12', 'util': ['1']})
    t(f'{u.hierarchy} não edita', r.status_code == 302 and not CalendarioDiasUteis.objects.exists())
    t(f'{u.hierarchy} não abre', cliente(u).get(URL).status_code == 302)
t('o simulador do SUPERADMIN tem o botão', URL in c.get(reverse('simulator:dashboard')).content.decode())

print('== SALVAR ==')
util = [d for d in PADRAO_DEZ if d not in (8, 24, 31)]
r = c.post(URL, {'mes': '2026-12', 'util': [str(d) for d in util], 'nome_8': 'Imaculada Conceição',
                 'nome_24': 'Véspera de Natal', 'nome_3': 'não é feriado'})
cal = CalendarioDiasUteis.objects.get(ano=2026, mes=12)
t('volta para o mesmo mês', r.status_code == 302 and 'mes=2026-12' in r['Location'], r)
t('dias gravados', cal.dias_uteis == util, cal.dias_uteis)
t('nome só em dia que é feriado', cal.nomes == {'8': 'Imaculada Conceição', '24': 'Véspera de Natal'}, cal.nomes)
t('quem editou', cal.updated_by_id == chefe.id)
t('a conta usa o calendário: 10 de 19', sv.get_business_days_info() == (10, 19), sv.get_business_days_info())
t('projeção = realizado ÷ 10 × 19', abs(sv.project_from_realized(100, *sv.get_business_days_info()) - 190) < 1e-9)
t('outro mês segue no padrão', sv.get_business_days_info(date(2026, 11, 30))[1] == 19)
html = c.get(URL + '?mes=2026-12').content.decode()
t('a tela mostra o nome do feriado', 'Imaculada Conceição' in html)
t('a tela abre com o dia 8 desmarcado', 'name="util" value="8" checked' not in ' '.join(html.split())
  and 'name="util" value="9" checked' in ' '.join(html.split()))

sab = util + [5, 12, 19, 26]
c.post(URL, {'mes': '2026-12', 'util': [str(d) for d in sab]})
t('sábado pode contar: 12 de 23', sv.get_business_days_info() == (12, 23), sv.get_business_days_info())
t('salvar de novo troca, não duplica', CalendarioDiasUteis.objects.count() == 1)

print('== ENTRADA RUIM ==')
antes = CalendarioDiasUteis.objects.get().dias_uteis
c.post(URL, {'mes': '2026-12'})
t('mês sem nenhum dia útil é recusado', CalendarioDiasUteis.objects.get().dias_uteis == antes)
c.post(URL, {'mes': '2026-02', 'util': ['2', '30', 'x', '0', '2']})
t('dia que não existe no mês é ignorado', CalendarioDiasUteis.objects.get(mes=2).dias_uteis == [2])
for ruim in ('2026-13', 'abc', '', '0000-01', '99999-1'):
    t(f'mês {ruim!r} não quebra', c.get(URL, {'mes': ruim}).status_code == 200)
    n = CalendarioDiasUteis.objects.count()
    t(f'mês {ruim!r} não grava', c.post(URL, {'mes': ruim, 'util': ['1']}).status_code == 302
      and CalendarioDiasUteis.objects.count() == n)
c.post(URL, {'mes': '2026-02', 'util': ['2'], 'nome_3': 'x' * 500})
t('nome comprido é cortado', len(CalendarioDiasUteis.objects.get(mes=2).nomes['3']) == 60)

print('== CACHE ==')
for modulo, ler, disparo in ((tabela, tabela.get_tabela_dataset, '_recalcular_em_segundo_plano'),
                             (averages, averages.get_projection_dataset, '_refresh_in_background')):
    nome = modulo.__name__
    with mock.patch.object(modulo, disparo) as refaz:
        cache.set(modulo.DATASET_KEY, {'rows': [], 'generated_at': None, 'built_on': date(2026, 12, 16),
                                       'du': sv.get_business_days_info()}, 60)
        t(f'{nome}: mesmo calendário, não refaz', not ler()['is_stale'] and not refaz.called)
        cache.set(modulo.DATASET_KEY, {'rows': [], 'generated_at': None, 'built_on': date(2026, 12, 16),
                                       'du': (11, 22)}, 60)
        t(f'{nome}: calendário mudou, refaz', ler()['is_stale'] and refaz.called)
        refaz.reset_mock()
        cache.set(modulo.DATASET_KEY, {'rows': [], 'generated_at': None, 'built_on': date(2026, 12, 16)}, 60)
        t(f'{nome}: cache antigo (sem du) vale como o padrão', ler()['is_stale'] and refaz.called)
with mock.patch.object(tabela, 'construir_linhas', return_value=[]), \
        mock.patch.object(projecao, 'construir_linhas', return_value=[]), \
        mock.patch.object(averages, 'build_projection_rows', return_value=[]):
    du = sv.get_business_days_info()
    tabela._montar_dataset()
    t('a tabela guarda os dias usados', cache.get(tabela.DATASET_KEY)['du'] == du)
    averages._build_dataset()
    t('as médias guardam os dias usados', cache.get(averages.DATASET_KEY)['du'] == du)
    projecao.gerar_projecao_diaria()
    t('a tarefa diária guarda os dias usados', cache.get(tabela.DATASET_KEY)['du'] == du)

from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402

with mock.patch.object(sql_realizado, 'get_realized_maps', return_value={}), \
        sql_realizado.realized_prefetch(2026, 12), CaptureQueriesContext(connection) as q:
    for _ in range(50):
        sv.get_business_days_info()
t('a rede inteira faz uma consulta só', len(q) == 1, len(q))

print('== VOLTAR AO PADRÃO ==')
c.post(URL, {'mes': '2026-12', 'acao': 'padrao'})
t('apaga só aquele mês', not CalendarioDiasUteis.objects.filter(mes=12).exists()
  and CalendarioDiasUteis.objects.filter(mes=2).exists())
t('volta a 11 de 22', sv.get_business_days_info() == (11, 22))

print(f'\n{ok} ok, {fail} falhas')
sys.exit(1 if fail else 0)
