"""Advertências (10/12/2026): importar a planilha modelo (ADVERTÊNCIAS.xlsx) em /advertencias/importar/.

Pedido: "Permita importar as advertencias da planilha modelo". Colunas: GESTOR QUE APLICOU, EM QUEM, LOJA / FILIAL,
QUANDO, MOTIVO, TIPO, SITUAÇÃO, REINCIDENTE?, OBSERVAÇÕES. Banco SQLite descartável; nada sai.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-adv-imp-'))
(PASTA / 'zz_advertencias_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-adv'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-adv-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_advertencias_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

# Nada de aviso de verdade (push, WhatsApp, e-mail): os avisos do chamado viram no-op.
import notifications.signals as _avisos  # noqa: E402

_avisos._notificar_eventos_do_chamado = lambda *a, **k: None
_avisos._notificar_comentario = lambda *a, **k: None
_avisos._notificar_atribuicao = lambda *a, **k: None

from datetime import date, timedelta  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.utils import timezone  # noqa: E402

from advertencias import servicos  # noqa: E402
from advertencias.models import Advertencia, GestorAdvertencias  # noqa: E402
from tickets.models import Category, Ticket, TicketAttachment, TicketComment  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
A = Advertencia
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')



import io  # noqa: E402
from datetime import datetime  # noqa: E402

import openpyxl  # noqa: E402

loja = Sector.objects.create(name='Loja Serra Sede')
sa = User.objects.create_user(username='zzimp.sa', email='zzimp.sa@exemplo-teste.local', password='S3nha!teste',
                              first_name='Super', last_name='Admin', hierarchy='SUPERADMIN')
comum = User.objects.create_user(username='zzimp.comum', email='zzimp.c@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Comum', last_name='Pessoa', hierarchy='PADRAO', sector=loja)
gestor = User.objects.create_user(username='zzimp.gestor', email='zzimp.g@exemplo-teste.local', password='S3nha!teste',
                                  first_name='Arthur Miled', last_name='Monteiro', hierarchy='PADRAO', sector=loja)
lais = User.objects.create_user(username='zzimp.lais', email='zzimp.l@exemplo-teste.local', password='S3nha!teste',
                                first_name='Lais', last_name='Amaral da Silva', hierarchy='PADRAO', sector=loja)


def planilha(linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Advertências'
    ws.append(['GESTOR QUE APLICOU', 'EM QUEM', 'LOJA / FILIAL', 'QUANDO', 'MOTIVO', 'TIPO', 'SITUAÇÃO',
               'REINCIDENTE?', 'OBSERVAÇÕES', 'aux', 'aux2'])
    for l in linhas:
        ws.append(l)
    wb.create_sheet('Listas').append(['MOTIVO', 'QUEM APLICOU', 'LOJA / FILIAL'])
    b = io.BytesIO()
    wb.save(b)
    return SimpleUploadedFile('ADVERTÊNCIAS.xlsx', b.getvalue(),
                              content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


LINHAS = [
    ['ARTHUR MILED MONTEIRO', 'LAIS AMARAL DA SILVA', 'SERRA SEDE', datetime(2026, 11, 30), 'INSUBORDINAÇÃO', 'ESCRITA',
     'ASSINADA', 'Não', 'INSUBORDINAÇÃO: DESRESPEITOU O GERENTE', 0, None],
    ['ARIEL RODRIGUES DOS SANTOS', 'CARLOS EDUARDO DOS REIS SILVA', 'MONTSERRAT', datetime(2026, 10, 30),
     'DESCUMPRIMENTO DOS PROCEDIMENTOS PADRÃO DE ATENDIMENTO AO CLIENTE', 'SUSPENSÃO', 'EMITIDA', 'Não',
     'SUSPENSÃO DE 30/10/2026 A 03/11/2026 (5 DIAS)', 0, None],
    ['ARTHUR MILED MONTEIRO', 'LAIS AMARAL DA SILVA', 'SERRA SEDE', datetime(2026, 12, 8), 'FALTA INJUSTIFICADA',
     'ESCRITA', 'ASSINADA', 'Sim', 'FALTA EM 05/12', 0, None],
    [None, None, None, None, None, None, None, None, None, 0, None],
    ['X', 'FULANO SEM DATA', 'GLÓRIA', 'ontem', 'ATRASO', 'ESCRITA', 'ASSINADA', 'Não', '', 0, None],
]

c = Client()
c.force_login(sa)
print('== Acesso ==')
cc = Client()
cc.force_login(comum)
t('quem não gere advertências não vê a importação', cc.get('/advertencias/importar/').status_code == 404)
t('a tela de importar abre', c.get('/advertencias/importar/').status_code == 200)
t('a lista tem o botão de importar', '/advertencias/importar/' in c.get('/advertencias/').content.decode())

print('== Prévia ==')
r = c.post('/advertencias/importar/', {'arquivo': planilha(LINHAS)})
html = r.content.decode()
linhas = r.context['linhas'] if r.context and 'linhas' in r.context else []
t('mostra a prévia das linhas com dado (sem a vazia)', r.status_code == 200 and len(linhas) == 4, len(linhas))
l1 = linhas[0] if linhas else {}
t('acha a colaboradora e o gestor no cadastro', l1.get('colaborador_id') == lais.pk and l1.get('gestor_id') == gestor.pk, l1)
t('motivo conhecido vira o código', l1.get('motivo') == A.INSUBORDINACAO)
l2 = linhas[1] if len(linhas) > 1 else {}
t('nome fora do cadastro fica pelo nome', l2.get('colaborador_id') is None and 'CARLOS' in l2.get('colaborador_nome', ''))
t('motivo novo vira Outro com o texto', l2.get('motivo') == A.OUTRO and 'DESCUMPRIMENTO' in l2.get('motivo_outro', ''))
t('suspensão e emitida', l2.get('tipo') == 'SUSPENSAO' and l2.get('status') == A.DOCUMENTO_ENVIADO, l2)
l4 = linhas[3] if len(linhas) > 3 else {}
t('data inválida vira erro e a linha não vai', bool(l4.get('erro')) and not l4.get('marcada'), l4)
t('a prévia avisa quem não foi achado', 'não achado' in html.lower() or 'nao achado' in html.lower())

print('== Importar ==')
marcadas = [str(l['linha']) for l in linhas if l.get('marcada')]
r = c.post('/advertencias/importar/', {'confirmar': '1', 'linhas': marcadas})
t('importa e volta para a lista', r.status_code == 302 and r['Location'].startswith('/advertencias/'), r.status_code)
imp = list(A.objects.filter(origem='PLANILHA').order_by('data_prevista'))
t('3 advertências importadas', len(imp) == 3, len(imp))
a1 = next((a for a in imp if a.motivo == A.INSUBORDINACAO), None)
t('com status, data, gestor e observação', a1 and a1.status == A.ASSINADA and a1.data_prevista == date(2026, 11, 30)
  and a1.solicitante_id == gestor.pk and 'DESRESPEITOU' in a1.relato and a1.colaborador_id == lais.pk)
t('solicitada na data da planilha', a1 and timezone.localtime(a1.solicitada_em).date() == date(2026, 11, 30))
a2 = next((a for a in imp if a.tipo == 'SUSPENSAO'), None)
t('suspensão guarda o gestor pelo nome', a2 and a2.solicitante_id is None and 'ARIEL' in a2.solicitante_nome.upper())
t('fica no histórico', a1 and a1.eventos.filter(texto__icontains='planilha').exists())
servicos.marcar_reincidencia(imp)
a3 = next((a for a in imp if a.motivo == A.FALTA), None)
t('reincidência calculada pelo portal', a3 and a3.reincidente)

print('== Reimportar não duplica ==')
r = c.post('/advertencias/importar/', {'arquivo': planilha(LINHAS)})
linhas = r.context['linhas']
t('as já importadas vêm marcadas como repetidas e desmarcadas',
  all(l.get('repetida') and not l.get('marcada') for l in linhas[:3]), [(l.get('repetida'), l.get('marcada')) for l in linhas])
c.post('/advertencias/importar/', {'confirmar': '1', 'linhas': [str(l['linha']) for l in linhas[:3]]})
t('mesmo forçando, não duplica', A.objects.filter(origem='PLANILHA').count() == 3)

print('== Arquivo errado ==')
r = c.post('/advertencias/importar/', {'arquivo': SimpleUploadedFile('x.xlsx', b'nao e planilha')})
t('arquivo que não é planilha avisa', r.status_code == 200 and 'planilha' in r.content.decode().lower()
  and not r.context.get('linhas'))
r = c.post('/advertencias/importar/', {'confirmar': '1', 'linhas': ['2']})
t('confirmar sem prévia não importa', A.objects.filter(origem='PLANILHA').count() == 3)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
