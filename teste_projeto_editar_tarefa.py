"""/impulso/conectar/projetos/<id>/ (16/12/2026): editar a tarefa do projeto foco.

Pedido: "Permita editar tarefas do projeto, mudar quem vai fazer a tarefa e tudo."
Banco descartável.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-edtarefa-'))
(PASTA / 'zz_edtarefa_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-iacomp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-iacomp-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_edtarefa_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

from datetime import timedelta

import requests
from django.utils import timezone

from core.models import Notification
from communications.models import CommunicationGroup
from impulso.models import GRUPO_ADM, ProjetoFoco, TarefaProjeto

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


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome_m in ('get', 'post', 'request'):
    mock.patch.object(requests, nome_m, sem_rede).start()


def novo(nome, **kw):
    return User.objects.create_user(username=f'zzet.{nome}', email=f'zzet.{nome}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome.title(), last_name='ZZ', **kw)



decisor = novo('decisor', hierarchy='SUPERADMIN')
gestor = novo('gestor', hierarchy='ADMIN', is_superuser=True, is_staff=True)
ana, bia, caio, dora = (novo(n, hierarchy='PADRAO') for n in ('ana', 'bia', 'caio', 'dora'))
grupo = CommunicationGroup.objects.create(name=GRUPO_ADM, created_by=gestor)
for u in (ana, bia, caio, dora):
    u.communication_groups.add(grupo)
hoje = timezone.localdate()
proj = ProjetoFoco.objects.create(nome='ZZ Projeto', criado_por=gestor)
proj.membros.add(ana, bia)
tarefa = TarefaProjeto.objects.create(projeto=proj, titulo='ZZ Antiga', descricao='velha', responsavel=ana, prazo=hoje, criado_por=gestor)
url = f'/impulso/conectar/tarefa/{tarefa.pk}/editar/'
tela = f'/impulso/conectar/projetos/{proj.pk}/'


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


def dados(**kw):
    d = {'titulo': 'ZZ Antiga', 'descricao': 'velha', 'responsavel': ana.pk, 'prazo': hoje.isoformat(), 'status': 'A_FAZER'}
    d.update(kw)
    return d


def avisos(u):
    return Notification.objects.filter(user=u).count() if hasattr(Notification, 'user') else Notification.objects.filter(recipient=u).count()


def textos(r):
    return ' | '.join(str(m) for m in r.context['messages']) if r.context else ''


cg, cs, ca, cb = (cliente(u) for u in (gestor, decisor, ana, bia))

print('== A TELA ==')
h = cg.get(tela).content.decode()
t('gestor vê o formulário de edição da tarefa', url in h)
t('o formulário traz o prazo e o responsável atuais', f'value="{hoje.isoformat()}"' in h and f'<option value="{ana.pk}" selected' in h)
t('SUPERADMIN também edita', url in cs.get(tela).content.decode())
t('membro não vê a edição', url not in ca.get(tela).content.decode())

print('== QUEM NÃO PODE ==')
ca.post(url, dados(titulo='ZZ hack'))
cliente(dora).post(url, dados(titulo='ZZ hack'))
tarefa.refresh_from_db()
t('membro e quem está fora não editam', tarefa.titulo == 'ZZ Antiga')
t('GET não edita', cg.get(url).status_code == 405)

print('== EDITAR TUDO ==')
a0, b0 = avisos(ana), avisos(bia)
amanha = hoje + timedelta(days=1)
r = cg.post(url, dados(titulo='ZZ Nova', descricao='nova', responsavel=bia.pk, prazo=amanha.isoformat(), status='EM_ANDAMENTO'), follow=True)
tarefa.refresh_from_db()
t('título, descrição, responsável, prazo e status mudam', (tarefa.titulo, tarefa.descricao, tarefa.responsavel_id, tarefa.prazo, tarefa.status)
  == ('ZZ Nova', 'nova', bia.pk, amanha, 'EM_ANDAMENTO'), textos(r))
t('volta para o projeto', r.redirect_chain[-1][0] == tela, r.redirect_chain)
t('quem recebeu é avisado', avisos(bia) == b0 + 1)
t('quem saiu também', avisos(ana) == a0 + 1)
t('quem criou a tarefa continua o mesmo', tarefa.criado_por_id == gestor.pk)
h = cb.get(tela).content.decode()
t('a tarefa aparece para a nova pessoa', 'ZZ Nova' in h)
t('e sai da lista da anterior', 'ZZ Nova' not in ca.get(tela).content.decode())

b0 = avisos(bia)
cg.post(url, dados(titulo='ZZ Nova', descricao='nova', responsavel=bia.pk, prazo=amanha.isoformat(), status='EM_ANDAMENTO'))
t('salvar sem mudar nada não avisa ninguém', avisos(bia) == b0)
cg.post(url, dados(titulo='ZZ Nova', descricao='nova', responsavel=bia.pk, prazo='', status='EM_ANDAMENTO'))
tarefa.refresh_from_db()
t('dá para tirar o prazo, e quem faz é avisado', tarefa.prazo is None and avisos(bia) == b0 + 1)
cs.post(url, dados(titulo='ZZ Pelo super', responsavel=bia.pk))
tarefa.refresh_from_db()
t('SUPERADMIN salva', tarefa.titulo == 'ZZ Pelo super')
cg.post(url, dados(titulo='ZZ Sem dono', responsavel=''))
tarefa.refresh_from_db()
t('dá para deixar sem responsável', tarefa.responsavel_id is None and tarefa.titulo == 'ZZ Sem dono')

print('== O QUE É RECUSADO ==')
cg.post(url, dados(titulo='ZZ Base', responsavel=ana.pk))
for nome, ruim in (('sem título', dados(titulo='  ', responsavel=bia.pk)), ('fora da equipe', dados(titulo='X', responsavel=dora.pk)),
                   ('prazo inválido', dados(titulo='X', prazo='2026-13-45')), ('prazo sem sentido', dados(titulo='X', prazo='amanhã')),
                   ('status inválido', dados(titulo='X', status='ZZ'))):
    r = cg.post(url, ruim, follow=True)
    tarefa.refresh_from_db()
    t(f'{nome}: nada muda e a tela diz por quê', tarefa.titulo == 'ZZ Base' and tarefa.responsavel_id == ana.pk and textos(r), textos(r))

print('== RESPONSÁVEL QUE SAIU DA EQUIPE ==')
TarefaProjeto.objects.filter(pk=tarefa.pk).update(responsavel=caio)
h = cg.get(tela).content.decode()
t('continua selecionado no formulário', f'<option value="{caio.pk}" selected' in h)
cg.post(url, dados(titulo='ZZ Do Caio', responsavel=caio.pk))
tarefa.refresh_from_db()
t('e editar não o tira da tarefa', tarefa.responsavel_id == caio.pk and tarefa.titulo == 'ZZ Do Caio')

print('== TAREFA JÁ CONCLUÍDA ==')
antes = timezone.now() - timedelta(days=3)
TarefaProjeto.objects.filter(pk=tarefa.pk).update(responsavel=ana, status='CONCLUIDA', concluida_em=antes)
cg.post(url, dados(titulo='ZZ Feita', responsavel=bia.pk, status='CONCLUIDA'))
tarefa.refresh_from_db()
t('a data da entrega não muda', tarefa.concluida_em == antes and tarefa.responsavel_id == bia.pk)
cg.post(url, dados(titulo='ZZ Feita', responsavel=bia.pk, status='A_FAZER'))
tarefa.refresh_from_db()
t('reabrir tira a data', tarefa.concluida_em is None)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
