"""/agenda/: anexos no dia (28/12/2026).

Pedido: "em /agenda/: Permita a pessoa colocar anexo no dia". Cada pessoa guarda arquivos num dia da própria agenda;
só ela vê, abre e remove. Banco e pasta descartáveis; nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-agenda-anexos-'))
(PASTA / 'zz_agenda_anexos_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-agenda-anexos'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-agenda-anexos-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_agenda_anexos_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, datetime  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402


from datetime import timedelta  # noqa: E402
from unittest import mock  # noqa: E402

from django.core.files.storage import default_storage  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import DatabaseError  # noqa: E402

from agenda import anexos as ax  # noqa: E402
from agenda.models import AnexoDia  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {str(extra)[:500]}')


def gente(login, nome, **kw):
    return User.objects.create_user(username=f'zz.ax.{login}', email=f'zz.ax.{login}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome, last_name='Teste', **kw)


def cli(u, **kw):
    c = Client(**kw)
    c.force_login(u)
    return c


ana, bia = gente('ana', 'Ana'), gente('bia', 'Bia')
sa = gente('sa', 'Sara', hierarchy='SUPERADMIN')
hoje = timezone.localdate()
D1, D2 = hoje.isoformat(), (hoje + timedelta(days=3)).isoformat()
A = '/agenda/anexos/'


def manda(u, dia, nome='nota.pdf', dados=b'%PDF-1.4 zz', mime='application/pdf'):
    return cli(u).post(f'{A}enviar/', {'dia': dia, 'arquivo': SimpleUploadedFile(nome, dados, mime)})


def lista(u, ini=D1, fim=D2, **kw):
    return cli(u).get(A, {'inicio': ini, 'fim': fim, **kw})


print('== Colocar e ver ==')
r = manda(ana, D1, 'Nota da reunião.pdf')
t('anexa no dia', r.status_code == 200 and r.json()['ok'] and r.json()['anexo']['nome'] == 'Nota da reunião.pdf', r.content)
t('outro no mesmo dia e um em outro dia', manda(ana, D1, 'foto.JPG', b'\xff\xd8zz', 'image/jpeg').status_code == 200 and manda(ana, D2, 'plano.xlsx', b'PKzz', '').status_code == 200)
dias = lista(ana).json()['dias']
t('a lista vem por dia, na ordem em que entrou', [x['nome'] for x in dias[D1]] == ['Nota da reunião.pdf', 'foto.JPG'] and [x['nome'] for x in dias[D2]] == ['plano.xlsx'], dias)
t('só o período pedido', list(lista(ana, D1, D1).json()['dias']) == [D1])
x = dias[D1][0]
t('traz tamanho e ícone', x['tamanho'] == '1 KB' and x['icone'] == 'fa-file-pdf' and dias[D1][1]['icone'] == 'fa-file-image' and dias[D2][0]['icone'] == 'fa-file-excel', dias)
a = AnexoDia.objects.get(pk=x['id'])
t('o caminho guardado leva um código que não se adivinha', len(a.arquivo.name.split('/')[-2]) == 32 and default_storage.exists(a.arquivo.name), a.arquivo.name)
t('a resposta não entrega o endereço do depósito', a.arquivo.name not in lista(ana).content.decode() and x['url'] == f'{A}{a.pk}/')

print('\n== Abrir ==')
r = cli(ana).get(x['url'])
t('PDF abre na tela', r.status_code == 200 and b''.join(r.streaming_content) == b'%PDF-1.4 zz' and r['Content-Type'] == 'application/pdf'
  and r['Content-Disposition'].startswith('inline') and r['X-Content-Type-Options'] == 'nosniff', dict(r.items()))
r = cli(ana).get(x['url'] + '?baixar=1')
t('ou baixa', r['Content-Disposition'].startswith('attachment'))
r = cli(ana).get(dias[D2][0]['url'])
t('planilha sempre baixa', r['Content-Disposition'].startswith('attachment'))
default_storage.delete(AnexoDia.objects.get(pk=dias[D2][0]['id']).arquivo.name)
t('arquivo que sumiu do depósito: 404, sem erro', cli(ana).get(dias[D2][0]['url']).status_code == 404)

print('\n== Só quem colocou ==')
for u in (bia, sa):
    t(f'{u.first_name}: não lista', lista(u).json()['dias'] == {} and lista(u, user_id=ana.pk).json()['dias'] == {})
    t(f'{u.first_name}: não abre nem remove', cli(u).get(x['url']).status_code == 404 and cli(u).post(f"{x['url']}remover/").status_code == 404)
t('continua lá', AnexoDia.objects.filter(pk=a.pk).exists())
t('sem entrar no portal não abre', Client().get(x['url']).status_code == 302 and Client().post(f'{A}enviar/').status_code == 302)

print('\n== O que não entra ==')
for nome, r in (('programa', manda(ana, D1, 'virus.exe', b'MZ')), ('página', manda(ana, D1, 'x.html', b'<script>', 'text/html')), ('svg', manda(ana, D1, 'x.svg', b'<svg/>', 'image/svg+xml')),
                ('vazio', manda(ana, D1, 'v.pdf', b'')), ('dia errado', manda(ana, '2026-13-40')), ('sem dia', manda(ana, '')), ('sem arquivo', cli(ana).post(f'{A}enviar/', {'dia': D1}))):
    t(f'{nome}: recusado com explicação', r.status_code == 400 and r.json()['erro'], r.content)
with mock.patch.object(ax, 'LIMITE', 5):
    r = manda(ana, D1)
t('acima do limite: recusado', r.status_code == 400 and 'limite' in r.json()['erro'], r.content)
with mock.patch.object(ax, 'MAX_POR_DIA', 2):
    r = manda(ana, D1)
t('dia cheio: recusado', r.status_code == 400 and '2' in r.json()['erro'], r.content)
t('nada disso ficou gravado', AnexoDia.objects.count() == 3)
t('período inválido ou enorme: recusado', lista(ana, 'x', D2).status_code == 400 and lista(ana, '2020-01-01', '2026-01-01').status_code == 400)
t('enviar e remover só por POST', cli(ana).get(f'{A}enviar/').status_code == 405 and cli(ana).get(f"{x['url']}remover/").status_code == 405)
t('sem o token do formulário: 403', cli(ana, enforce_csrf_checks=True).post(f"{x['url']}remover/").status_code == 403)
with mock.patch('agenda.anexos.default_storage.save', side_effect=OSError('zz')), mock.patch('django.core.files.storage.FileSystemStorage.save', side_effect=OSError('zz')):
    r = manda(ana, D1)
t('depósito fora do ar: aviso, nada gravado', r.status_code == 502 and AnexoDia.objects.count() == 3, r.content)

print('\n== Remover ==')
r = cli(ana).post(f"{x['url']}remover/")
t('remove o registro e o arquivo', r.status_code == 200 and not AnexoDia.objects.filter(pk=a.pk).exists() and not default_storage.exists(a.arquivo.name))

print('\n== Tela ==')
h = cli(ana).get('/agenda/').content.decode()
t('minha agenda: tem o cartão, a janela e o atalho no evento novo', all(p in h for p in ('id="agAnexos"', 'id="anexosModal"', 'id="evAnexos"', f'data-url-anexos="{A}"')))
h = cli(sa).get(f'/agenda/usuario/{ana.pk}/').content.decode()
t('agenda de outra pessoa: sem anexos', all(p not in h for p in ('id="agAnexos"', 'id="anexosModal"', 'id="evAnexos"', 'data-url-anexos')))
with mock.patch('agenda.anexos.AnexoDia.objects') as falso:
    falso.filter.side_effect = DatabaseError('zz tabela não migrada')
    r = lista(ana)
t('tabela ainda não criada: aviso, sem quebrar', r.status_code == 503 and r.json()['erro'], r.content)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
