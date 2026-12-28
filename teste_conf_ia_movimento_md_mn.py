"""Conf.IA: cancelar e entrar de novo é MD, e antes de 60 dias é MN também.

Pedido (28/12/2026): "qualquer movimento de cancelamento seguido de nova alta no mesmo cpf é MD, nesse caso, cancelou um
easy pelo 360 e subiu no pós, é um MD pelo cancelamento e a migra se enquadraria no MN também, não respeitando os 60 dias."
Banco descartável, acervo SINTÉTICO; a API do Claude não é chamada.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-mov-'))
(PASTA / 'zz_mov_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-mov'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-mov-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_mov_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
import json  # noqa: E402

from assistente import conhecimento as con  # noqa: E402
from assistente.models import AcessoAcervoGestao  # noqa: E402
from users.models import User  # noqa: E402

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


PERGUNTAS = (
    'estou com um cliente que está no vivo easy mensal, fizer uma trasferencia de titularidade e passar para um plano eu ganho na movel?',
    'cancelou um easy pelo 360 e subiu no pós, recebo?', 'Cliente cancelou a linha ontem e quer uma nova alta no mesmo CPF, ganhamos?',
    'deu baixa no controle e ativou outra linha', 'posso migrar do Pré para o Controle a linha cancelada mês passado?', 'isso é MD?',
    'MN mesmo número no pós, recebo?', 'é o mesmo documento, paga?', 'cancelei a fibra e vou ativar outra')
OUTRAS = ('quanto custa o Vivo Total?', 'qual o prazo da troca de chip?', 'como faço a portabilidade?', 'tem estoque do Galaxy?',
          'quais as cores do modelo novo?', '')

sa = User.objects.create_user(username='zz.mov.sa', email='zz.mov.sa@exemplo-teste.local', password='S3nha!teste', hierarchy='SUPERADMIN')
gest = User.objects.create_user(username='zz.mov.ge', email='zz.mov.ge@exemplo-teste.local', password='S3nha!teste', hierarchy='PADRAO')
cons = User.objects.create_user(username='zz.mov.co', email='zz.mov.co@exemplo-teste.local', password='S3nha!teste', hierarchy='PADRAO')
AcessoAcervoGestao.objects.create(user=gest)
con.importar_texto('IC de teste', 'O upgrade de Easy para Pós ou Controle é um movimento permitido pela regra zebrada.', sa, 'TREINAMENTO')

print('== quando a regra entra ==')
for q in PERGUNTAS:
    t(f'entra: {q[:60]}', con.e_de_movimento(q))
for q in OUTRAS:
    t(f'não entra: {q or "(vazia)"}', not con.e_de_movimento(q))

print('== o que chega ao assistente, para cada perfil ==')
for quem, nome in ((sa, 'SUPERADMIN'), (gest, 'gestão liberada'), (cons, 'consultor')):
    for q in PERGUNTAS[:2]:
        d = con.consultar(quem, q)
        r = d.get('regra_de_movimento', '')
        t(f'{nome}: MD e MN juntos no caso do Easy', 'é MD pelo cancelamento' in r and 'também é MN' in r and '60 dias' in r and '61º dia' in r)
        t(f'{nome}: a regra decide antes de upgrade e de resposta anterior',
          any('regra_de_movimento' in a and 'resposta anterior' in a for a in d['avisos']), d['avisos'])
        t(f'{nome}: não diz que falta orientação', not any('Nada publicado' in a or 'Nada documentado' in a for a in d['avisos']), d['avisos'])
t('qualquer plano, qualquer caminho, mesmo subindo de valor', all(x in con.REGRA_DE_MOVIMENTO for x in
  ('qualquer plano', 'Vivo 360', 'qualquer cancelamento seguido de nova alta no mesmo CPF é MD', 'mais caro', 'Trocar o titular não zera')))
t('subida direta, sem cancelar, continua pela regra de upgrade', 'sem cancelamento' in con.REGRA_DE_MOVIMENTO)
t('a regra não tem fator nem cita documento interno', not con._RESTRITO.search(con.normalizar(con.REGRA_DE_MOVIMENTO))
  and 'book' not in con.normalizar(con.REGRA_DE_MOVIMENTO))
d = con.consultar(cons, 'qual o prazo da troca de chip?')
t('fora do assunto nada muda', 'regra_de_movimento' not in d and any('Nada publicado' in a for a in d['avisos']), d['avisos'])

print('== a instrução fixa do assistente ==')
fonte = (pathlib.Path(__file__).resolve().parent / 'assistente' / 'claude_client.py').read_text()
t('diz MD em qualquer plano e MN antes de 60 dias', 'regra_de_movimento' in fonte and 'é sempre MD' in fonte and 'é MN também' in fonte)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
