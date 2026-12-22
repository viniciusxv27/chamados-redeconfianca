"""/impulso/ciclos/<id>/ (22/12/2026): exportar o resultado do ciclo em Excel.

Uma linha por pessoa, na ordem da tela: em cada mês do ciclo a faixa (o que ela foi: Impulso, Ouro, Prata, Bronze), os
pontos e o %; no fim a média do %, a média dos pontos, a faixa final, a nota total e as C$. Mês sem nota da pessoa fica
vazio (a média é só dos meses que ela tem, como na tela). O filtro da tela vale no arquivo. Banco descartável; a conta
(calcular_pontuacao) é dublada para dar números conhecidos.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: a tabela das entregas e a coluna
# `exige_entrega` só existem no Postgres compartilhado depois do migrate, e o
# migrate é dele. O schema aqui sai direto dos models (`--run-syncdb`), como em
# qualquer outra sessão — nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-cicloexp-'))
(PASTA / 'zz_cicloexp_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cicloexp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cicloexp-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_cicloexp_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import io
from datetime import date
from decimal import Decimal as D

import openpyxl
import requests
from django.contrib.auth import get_user_model

from impulso import ciclos
from impulso.models import Ciclo, CicloMes
from impulso.utils import faixa_por_score
from users.models import Sector

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:500]}')


for nome_m in ('get', 'post', 'request'):
    mock.patch.object(requests, nome_m, lambda *a, **k: (_ for _ in ()).throw(AssertionError('rede'))).start()

loja_a = Sector.objects.create(name='Loja ZZ A')
loja_b = Sector.objects.create(name='Loja ZZ B')


def novo(nome, loja=loja_a, **kw):
    return User.objects.create_user(username=f'zzx.{nome}', email=f'zzx.{nome}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome.title(), last_name='ZZ', sector=loja, **kw)


boss = novo('boss', hierarchy='SUPERADMIN')
ana, bia, caio = novo('ana'), novo('bia', loja_b), novo('caio')
# pontos de 0 a 10 por mês (outubro, novembro); Caio não estava em novembro
NOTAS = {(ana.pk, 10): D('10'), (ana.pk, 11): D('9'), (bia.pk, 10): D('6'), (bia.pk, 11): D('8'), (caio.pk, 10): D('5')}
quem = {10: [ana, bia, caio], 11: [ana, bia]}


def conta(user, inicio=None, fim=None, referencia=None):
    pontos = NOTAS.get((user.pk, (referencia or inicio).month), D('0'))
    campos = {c: D('0') for c, _, _ in ciclos.CAMPOS_PONTOS}
    campos['p_metas_qualidade'] = pontos
    pct = (pontos / D('10') * 100).quantize(D('0.01'))
    return {**campos, 'total': pontos, 'aplicavel': D('10'), 'percentual': pct, 'faixa': faixa_por_score(pct),
            'detalhes': {}}


mock.patch('impulso.ciclos.calcular_pontuacao', side_effect=conta).start()
ciclo = Ciclo.objects.create(nome='ZZ Ciclo Exportar', inicio=date(2026, 10, 1), fim=date(2026, 12, 31), criado_por=boss)
for m in (10, 11):
    mes = CicloMes.objects.create(ciclo=ciclo, referencia=date(2026, m, 1))
    with mock.patch('impulso.ciclos.get_colaboradores', return_value=quem[m]):
        ciclos.fechar_mes(mes, boss)
CicloMes.objects.create(ciclo=ciclo, referencia=date(2026, 12, 1))          # aberto, sem nota

c = Client()
c.force_login(boss)
print('== a tela ==')
h = c.get(f'/impulso/ciclos/{ciclo.id}/').content.decode()
t('a tela do ciclo tem o botão Exportar', f'/impulso/ciclos/{ciclo.id}/exportar/' in h)

print('\n== o arquivo ==')
r = c.get(f'/impulso/ciclos/{ciclo.id}/exportar/')
t('baixa um .xlsx', r.status_code == 200 and 'spreadsheetml' in r['Content-Type']
  and '.xlsx' in r.get('Content-Disposition', ''), (r.status_code, r.get('Content-Type')))
ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
linhas = [[c.value for c in row] for row in ws.iter_rows()]
cab = next(l for l in linhas if l and l[0] == 'Posição')
dados = [l for l in linhas[linhas.index(cab) + 1:] if l and l[0]]
print('   cabeçalho:', cab)
for l in dados:
    print('   ', l)
for rotulo in ('Outubro/2026 — Faixa', 'Outubro/2026 — Pontos', 'Outubro/2026 — %', 'Novembro/2026 — Faixa',
               'Dezembro/2026 — Faixa', 'Média (%)', 'Média de pontos', 'Faixa final', 'Nota total', 'C$'):
    t(f'coluna "{rotulo}"', rotulo in cab, cab)
col = {nome: i for i, nome in enumerate(cab)}
por_nome = {l[col['Colaborador']]: l for l in dados}
t('uma linha por pessoa, na ordem da média', [l[col['Colaborador']] for l in dados] == ['Ana ZZ', 'Bia ZZ', 'Caio ZZ'],
  [l[col['Colaborador']] for l in dados])
a = por_nome.get('Ana ZZ') or []
t('Ana: Impulso em outubro (10 pontos, 100%)', a and a[col['Outubro/2026 — Faixa']] == 'Impulso'
  and a[col['Outubro/2026 — Pontos']] == 10 and a[col['Outubro/2026 — %']] == 100, a)
t('Ana: Ouro em novembro (9 pontos, 90%)', a and a[col['Novembro/2026 — Faixa']] == 'Ouro'
  and a[col['Novembro/2026 — Pontos']] == 9 and a[col['Novembro/2026 — %']] == 90, a)
t('Ana: média 95% e 9,5 pontos, faixa final Ouro, nota total 19', a and a[col['Média (%)']] == 95
  and a[col['Média de pontos']] == 9.5 and a[col['Faixa final']] == 'Ouro' and a[col['Nota total']] == 19, a)
b = por_nome.get('Bia ZZ') or []
t('Bia: Bronze → Prata, média 70%, setor da loja dela', b and b[col['Outubro/2026 — Faixa']] == 'Bronze'
  and b[col['Novembro/2026 — Faixa']] == 'Prata' and b[col['Média (%)']] == 70 and b[col['Setor']] == 'Loja ZZ B', b)
cc = por_nome.get('Caio ZZ') or []
t('Caio sem nota em novembro: vazio, e a média é só de outubro', cc and cc[col['Novembro/2026 — Faixa']] in (None, '')
  and cc[col['Novembro/2026 — Pontos']] is None and cc[col['Média (%)']] == 50, cc)
t('dezembro (aberto) sai vazio para todos', all(l[col['Dezembro/2026 — Faixa']] in (None, '') for l in dados))

print('\n== o filtro da tela vale no arquivo ==')
r = c.get(f'/impulso/ciclos/{ciclo.id}/exportar/', {'setor': loja_b.id})
ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
nomes = [row[1].value for row in ws.iter_rows() if row[0].value and row[0].value != 'Posição' and isinstance(row[0].value, int)]
t('com a loja B filtrada, só a Bia', nomes == ['Bia ZZ'], nomes)

print('\n== quem não é do Impulso ==')
fora = User.objects.create_user(username='zzx.fora', email='zzx.fora@exemplo-teste.local', password='S3nha!teste',
                                first_name='Fora', last_name='ZZ', sector=loja_a)
cf = Client()
cf.force_login(fora)
with mock.patch('impulso.utils.is_impulso_member', return_value=False):
    r = cf.get(f'/impulso/ciclos/{ciclo.id}/exportar/')
t('não baixa', r.status_code in (302, 403), r.status_code)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
