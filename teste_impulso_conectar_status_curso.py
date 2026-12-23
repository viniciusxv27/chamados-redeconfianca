"""CONECTAR: o selo do card é de quem o conteúdo é, e o curso pede relato e nota.

Pedido (04/12/2026):
- "Ajuste os cards, pois tem os que a pessoa concluiu está aparecendo como pendente, mesmo tendo feito";
- "Quando for Curso, além de anexar o certificado, o usuário deve colocar o que aprendeu, e o que vai
  implementar no dia a dia, e uma nota pro curso".

Cobre:
- conteúdo dirigido a outra pessoa mostra o status DELA ao gestor (antes: "Pendente" do gestor);
- vários destinatários viram "x/y concluíram"; todos aprovados = "Todos concluíram";
- filtro por nome mostra o status de quem foi achado;
- o que é para mim continua com o meu status; vídeo assistido sem concluir = "Falta concluir";
- curso sem o relato ou sem a nota não conclui (nada fica gravado), com nota fora de 0-10 também;
- curso com tudo conclui e guarda relato e nota; POP não pede nada disso;
- quem confere vê o relato e a nota (detalhe e painel de conferência).

Roda num sqlite descartável; nada toca o banco de verdade nem o MinIO.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-conectar-status-'))
(PASTA / 'zz_conectar_status_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cst'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cst-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_conectar_status_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

from communications.models import CommunicationGroup
from core.models import Notification
from impulso import views
from impulso.models import ConclusaoConteudo, ConteudoConectar, EntregaConteudo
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
        print(f'  FALHA {nome} {extra}')


def arquivo(nome, tamanho=64, tipo='application/pdf'):
    return SimpleUploadedFile(nome, b'z' * tamanho, content_type=tipo)


def fetch(cliente, url, dados=None, arquivos=None):
    """POST como a tela faz: por fetch, esperando JSON."""
    carga = dict(dados or {})
    carga.update(arquivos or {})
    r = cliente.post(url, carga, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, {}


# ── cenário ────────────────────────────────────────────────────────────────
loja = Sector.objects.create(name='ZZ Loja do Selo')
ana = User.objects.create_user(username='zzs.ana', email='zzs.ana@exemplo-teste.local', password='S3nha!teste',
                               first_name='Anacleta', last_name='Zz', sector=loja)
bia = User.objects.create_user(username='zzs.bia', email='zzs.bia@exemplo-teste.local', password='S3nha!teste',
                               first_name='Biatriz', last_name='Zz', sector=loja)
gestor = User.objects.create_user(username='zzs.gestor', email='zzs.gestor@exemplo-teste.local',
                                  password='S3nha!teste', first_name='Gestorino', last_name='Zz',
                                  sector=loja, is_superuser=True, hierarchy='SUPERADMIN')
adm = CommunicationGroup.objects.create(name='ESCRITÓRIO (ADM)', created_by=gestor)
gestores = CommunicationGroup.objects.create(name='GESTORES (IMPULSO)', created_by=gestor)
for pessoa in (ana, bia, gestor):
    pessoa.communication_groups.add(adm)
gestor.communication_groups.add(gestores)

A = ConclusaoConteudo.Aprovacao
# POP que a Ana subiu para si e já foi aprovado — o caso do pedido.
pop_ana = ConteudoConectar.objects.create(tipo=ConteudoConectar.Tipo.POP, titulo='ZZ POP da Ana',
                                          criado_por=ana, criado_por_equipe=True, exige_entrega=True)
pop_ana.obrigatorio_para.set([ana])
ConclusaoConteudo.objects.create(conteudo=pop_ana, user=ana, concluido=True, aprovacao=A.APROVADA)
# POP para Ana e Bia: Ana aprovada, Bia em conferência.
pop_dupla = ConteudoConectar.objects.create(tipo=ConteudoConectar.Tipo.POP, titulo='ZZ POP da Dupla', criado_por=gestor)
pop_dupla.obrigatorio_para.set([ana, bia])
ConclusaoConteudo.objects.create(conteudo=pop_dupla, user=ana, concluido=True, aprovacao=A.APROVADA)
ConclusaoConteudo.objects.create(conteudo=pop_dupla, user=bia, concluido=True, aprovacao=A.PENDENTE)
# POP para as duas, as duas aprovadas.
pop_todas = ConteudoConectar.objects.create(tipo=ConteudoConectar.Tipo.POP, titulo='ZZ POP Todas', criado_por=gestor)
pop_todas.obrigatorio_para.set([ana, bia])
for p in (ana, bia):
    ConclusaoConteudo.objects.create(conteudo=pop_todas, user=p, concluido=True, aprovacao=A.APROVADA)
# Vídeo para toda a equipe: Ana assistiu e não apertou concluir.
video = ConteudoConectar.objects.create(tipo=ConteudoConectar.Tipo.VIDEO, titulo='ZZ Video Geral', criado_por=gestor)
ConclusaoConteudo.objects.create(conteudo=video, user=ana, video_concluido=True, video_duracao=60,
                                 video_assistido_ate=60)
curso = ConteudoConectar.objects.create(tipo=ConteudoConectar.Tipo.CURSO, titulo='ZZ Curso de Vendas',
                                        criado_por=gestor, exige_entrega=True)
curso.obrigatorio_para.set([ana, bia])

c_ana = Client(); c_ana.force_login(ana)
c_gestor = Client(); c_gestor.force_login(gestor)


TITULOS = {}


def selo(html, titulo):
    """O selo do card de ``titulo``: do último data-status-card antes do link Abrir dele."""
    conteudo_id = TITULOS.get(titulo) or ConteudoConectar.objects.get(titulo=titulo).id
    k = html.find(f'href="/impulso/conectar/{conteudo_id}/" class="text-xs text-emerald-600 hover:underline">Abrir')
    if k < 0:
        return ''
    j = html.rfind('data-status-card=', 0, k)
    return html[j:k]


print('== O SELO É DE QUEM O CONTEÚDO É ==')
html = c_gestor.get('/impulso/conectar/').content.decode()
s = selo(html, 'ZZ POP da Ana')
t('POP que a Ana concluiu não aparece "Pendente" ao gestor', 'data-status-card="aprovado"' in s and 'Pendente' not in s, s[:300])
t('e diz de quem é o status', 'Anacleta' in s, s[:300])
s = selo(html, 'ZZ POP da Dupla')
t('dois destinatários: "2/2 concluíram" (aprovada + em conferência)', 'data-status-card="equipe"' in s and '2/2 concluíram' in s, s[:400])
s = selo(html, 'ZZ POP Todas')
t('todas aprovadas: "Todos concluíram"', 'Todos concluíram' in s, s[:300])
s = selo(html, 'ZZ Curso de Vendas')
t('ninguém fez: "Pendente · 0/2"', 'data-status-card="pendente"' in s and '0/2' in s, s[:300])
s = selo(html, 'ZZ Video Geral')
t('conteúdo para toda a equipe, sem filtro: o status do próprio gestor', 'data-status-card="pendente"' in s and '0/' not in s, s[:300])

html = c_gestor.get('/impulso/conectar/?q=Biatriz').content.decode()
s = selo(html, 'ZZ POP da Dupla')
t('filtrando pela Bia: o status dela (em conferência)', 'data-status-card="aguardando"' in s and 'Biatriz' in s, s[:300])
s = selo(html, 'ZZ Video Geral')
t('filtrando pela Bia, conteúdo da equipe: o status dela', 'data-status-card="pendente"' in s and 'Biatriz' in s, s[:300])
html = c_gestor.get('/impulso/conectar/?q=Anacleta').content.decode()
s = selo(html, 'ZZ Video Geral')
t('filtrando pela Ana: vídeo assistido sem concluir = "Falta concluir"', 'data-status-card="falta_concluir"' in s, s[:300])

html = c_ana.get('/impulso/conectar/').content.decode()
s = selo(html, 'ZZ POP da Dupla')
t('para a Ana, o card é o dela (Concluído, sem nome)', 'data-status-card="aprovado"' in s and 'Anacleta' not in s, s[:300])
s = selo(html, 'ZZ Video Geral')
t('vídeo assistido sem apertar concluir: "Falta concluir"', 'Falta concluir' in s, s[:300])

print('\n== CURSO: O QUE APRENDEU, O QUE VAI IMPLEMENTAR E A NOTA ==')
detalhe = c_ana.get(f'/impulso/conectar/{curso.id}/').content.decode()
t('a tela do curso pede as três coisas', 'name="aprendizado"' in detalhe and 'name="aplicacao"' in detalhe
  and detalhe.count('name="nota_curso"') == 11)
detalhe_pop = c_ana.get(f'/impulso/conectar/{pop_dupla.id}/').content.decode()
t('POP não pede', 'name="aprendizado"' not in detalhe_pop)

relato = {'aprendizado': 'Aprendi a abordar o cliente pelo que ele precisa.',
          'aplicacao': 'Vou perguntar a necessidade antes de mostrar aparelho.',
          'nota_curso': '9'}
url = f'/impulso/conectar/{curso.id}/concluir/'
certificado = lambda: arquivo('certificado.pdf')

for falta, nome in (('aprendizado', 'sem o que aprendeu'), ('aplicacao', 'sem o que vai implementar'),
                    ('nota_curso', 'sem a nota')):
    dados = dict(relato); dados.pop(falta)
    r = c_ana.post(url, {**dados, 'arquivos': [certificado()]})
    cc = ConclusaoConteudo.objects.filter(conteudo=curso, user=ana).first()
    t(f'{nome}: não conclui', cc is not None and not cc.concluido and r.status_code == 302, (r.status_code, cc and cc.concluido))
    t(f'{nome}: e o certificado não fica pendurado', not EntregaConteudo.objects.filter(conclusao__conteudo=curso).exists())
r = c_ana.post(url, {**relato, 'aprendizado': 'curto', 'arquivos': [certificado()]})
t('relato curto demais não conclui', not ConclusaoConteudo.objects.get(conteudo=curso, user=ana).concluido)
for ruim in ('11', '-1', 'dez'):
    c_ana.post(url, {**relato, 'nota_curso': ruim, 'arquivos': [certificado()]})
    t(f'nota "{ruim}" não conclui', not ConclusaoConteudo.objects.get(conteudo=curso, user=ana).concluido)
seguido = c_ana.post(url, {**relato, 'nota_curso': '11'}, follow=True).content.decode()
t('e a pessoa lê o porquê', 'nota de 0 a 10' in seguido)

r = c_ana.post(url, {**relato, 'arquivos': [certificado()]})
cc = ConclusaoConteudo.objects.get(conteudo=curso, user=ana)
t('com tudo: conclui e vai para conferência', cc.concluido and cc.aprovacao == A.PENDENTE)
t('guarda o relato e a nota', cc.aprendizado == relato['aprendizado'] and cc.aplicacao == relato['aplicacao']
  and cc.nota_curso == 9)
t('e o certificado', EntregaConteudo.objects.filter(conclusao=cc).count() == 1)
r = c_ana.post(url, {**relato, 'nota_curso': '0'})
t('nota 0 vale', ConclusaoConteudo.objects.get(pk=cc.pk).nota_curso == 0)
detalhe = c_ana.get(f'/impulso/conectar/{curso.id}/').content.decode()
t('a tela volta com o que a pessoa escreveu', relato['aprendizado'] in detalhe)

print('\n== QUEM CONFERE VÊ ==')
detalhe = c_gestor.get(f'/impulso/conectar/{curso.id}/').content.decode()
t('no detalhe do curso', 'data-relato-curso' in detalhe and relato['aplicacao'] in detalhe and 'nota 0/10' in detalhe)
painel = c_gestor.get('/impulso/conectar/conferir/').content.decode()
t('no painel de conferência', 'data-relato-curso' in painel and relato['aprendizado'] in painel)

print('\n== POP CONTINUA SEM RELATO ==')
pop_livre = ConteudoConectar.objects.create(tipo=ConteudoConectar.Tipo.POP, titulo='ZZ POP Livre', criado_por=gestor)
c_ana.post(f'/impulso/conectar/{pop_livre.id}/concluir/', {})
t('POP conclui sem relato', ConclusaoConteudo.objects.get(conteudo=pop_livre, user=ana).concluido)

print(f'\n{ok} OK / {fail} falhas')
print(f'(banco e arquivos descartáveis em {PASTA} — pode apagar)')
sys.exit(1 if fail else 0)
