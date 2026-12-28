"""Impulso lendo os feedbacks de /feedback/, e a solicitação de C$ (edição pelo criador + popup na home).

Pedido (04/12/2026):
- "/impulso/feedbacks/ deve ser refletido de /feedback/, pois os feedbacks aplicados lá contam";
- "/users/manage/cs-transactions/: permita a pessoa que criou a solicitação poder editar a solicitação de C$";
- "Notificar como popup quando tiver Confiança para aprovar, sempre que recarregar a home (/) para os usuários 3 e 41".

Roda num sqlite descartável; nada toca o banco de verdade, o MinIO ou o WhatsApp.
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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fb-cs-'))
(PASTA / 'zz_fb_cs_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbcs'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fbcs-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fb_cs_settings'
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
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from communications.models import CommunicationGroup
from feedback import models as feedback_models
from feedback.models import Feedback
from impulso import scoring
from prizes.models import CSTransaction
from users.models import Sector

# As datas daqui são "hoje menos N dias": o recomeço de janeiro/2027 tem teste próprio (teste_feedback_zera_janeiro.py).
feedback_models.EVOLUCAO_RECOMECA_EM = date(2099, 1, 1)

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


def notas(n):
    return {c: n for c, _ in Feedback.SCALE_FIELDS}


loja = Sector.objects.create(name='ZZ Loja Feedback')
sa3 = User.objects.create_user(id=3, username='zzf.sa3', email='zzf.sa3@exemplo-teste.local', password='S3nha!teste',
                               first_name='Superum', last_name='Zz', sector=loja, is_superuser=True, hierarchy='SUPERADMIN')
sa41 = User.objects.create_user(id=41, username='zzf.sa41', email='zzf.sa41@exemplo-teste.local', password='S3nha!teste',
                                first_name='Superdois', last_name='Zz', sector=loja, is_superuser=True, hierarchy='SUPERADMIN')
sa_outro = User.objects.create_user(id=77, username='zzf.sa77', email='zzf.sa77@exemplo-teste.local', password='S3nha!teste',
                                    first_name='Supertres', last_name='Zz', sector=loja, is_superuser=True, hierarchy='SUPERADMIN')
criador = User.objects.create_user(id=127, username='zzf.adm', email='zzf.adm@exemplo-teste.local', password='S3nha!teste',
                                   first_name='Criadora', last_name='Zz', sector=loja, hierarchy='ADMIN')
outro_adm = User.objects.create_user(id=128, username='zzf.adm2', email='zzf.adm2@exemplo-teste.local', password='S3nha!teste',
                                     first_name='Outroadm', last_name='Zz', sector=loja, hierarchy='ADMIN')
ana = User.objects.create_user(id=200, username='zzf.ana', email='zzf.ana@exemplo-teste.local', password='S3nha!teste',
                               first_name='Anacleta', last_name='Zz', sector=loja)
bia = User.objects.create_user(id=201, username='zzf.bia', email='zzf.bia@exemplo-teste.local', password='S3nha!teste',
                               first_name='Biatriz', last_name='Zz', sector=loja)
adm = CommunicationGroup.objects.create(name='ESCRITÓRIO (ADM)', created_by=sa3)
for p in (sa3, sa41, sa_outro, criador, outro_adm, ana, bia):
    p.communication_groups.add(adm)

hoje = timezone.localdate()
agora = timezone.now()
# Ana: primeiro feedback nota 60 (garante: é o primeiro), o segundo nota 50 (não subiu e não é alto).
fb1 = Feedback.objects.create(evaluator=sa3, evaluatee=ana, data=hoje - timedelta(days=40), pontos_fortes='Atende bem', **notas(6))
Feedback.objects.filter(pk=fb1.pk).update(created_at=agora - timedelta(days=40))
fb2 = Feedback.objects.create(evaluator=sa3, evaluatee=ana, data=hoje, pontos_fortes='Segue firme', **notas(5))
# Bia: nota 95 (alta) e um formulário sem nota.
fb3 = Feedback.objects.create(evaluator=sa41, evaluatee=bia, data=hoje, pontos_fortes='Excelente', **notas(9) | {'nota_comunicacao': 10})
fb4 = Feedback.objects.create(evaluator=sa41, evaluatee=bia, data=hoje, pontos_fortes='Sem notas')
for fb in (fb1, fb2, fb3, fb4):
    fb.refresh_from_db()

print('== /impulso/feedbacks/ LÊ O /feedback/ ==')
c3 = Client(); c3.force_login(sa3)
html = c3.get('/impulso/feedbacks/').content.decode()
ids = [fb.id for fb in (fb1, fb2, fb3, fb4)]
t('SUPERADMIN vê os quatro feedbacks aplicados', all(f'data-feedback="{i}"' in html for i in ids))
t('o card leva ao feedback de /feedback/', f'href="/feedback/{fb2.id}/"' in html or f'/feedback/{fb2.id}' in html)
t('"Aplicar feedback" vai para o formulário de /feedback/', '/feedback/' in html and 'Aplicar feedback' in html)

lote = scoring.notas_anteriores([fb1, fb2, fb3, fb4])
t('nota anterior em lote = a conta da pontuação', all(lote[fb.id] == scoring._nota_anterior(fb) for fb in (fb1, fb2, fb3, fb4)),
  (lote, [scoring._nota_anterior(fb) for fb in (fb1, fb2, fb3, fb4)]))
d2 = scoring.avaliar_feedback(fb2)
t('fb2 (nota 50 depois de 60) não garante', d2 and not d2['atingiu'])
t('fb1 (primeiro) garante', scoring.avaliar_feedback(fb1)['atingiu'])

so = c3.get('/impulso/feedbacks/?situacao=conta').content.decode()
t('"o que conta no mês": o da Bia com nota (não o sem nota)', f'data-feedback="{fb3.id}"' in so and f'data-feedback="{fb4.id}"' not in so)
so = c3.get('/impulso/feedbacks/?situacao=sem_nota').content.decode()
t('"sem nota" acha o formulário em branco', f'data-feedback="{fb4.id}"' in so and f'data-feedback="{fb3.id}"' not in so)
so = c3.get('/impulso/feedbacks/?situacao=nao_garante').content.decode()
t('"não garante" acha o de nota 50', f'data-feedback="{fb2.id}"' in so and f'data-feedback="{fb1.id}"' not in so)
so = c3.get(f'/impulso/feedbacks/?colaborador={bia.id}').content.decode()
t('filtro por colaborador', f'data-feedback="{fb3.id}"' in so and f'data-feedback="{fb2.id}"' not in so)

c_ana = Client(); c_ana.force_login(ana)
r = c_ana.get('/impulso/feedbacks/')
html = r.content.decode()
t('colaboradora abre a tela', r.status_code == 200, r.status_code)
t('e só vê os dela', f'data-feedback="{fb2.id}"' in html and f'data-feedback="{fb3.id}"' not in html)
t('sem a nota do formulário', 'Nota do formulário' not in html)

print('\n== C$: QUEM CRIOU EDITA ==')
pend = CSTransaction.objects.create(user=ana, amount=Decimal('50'), transaction_type='CREDIT', description='Bônus de vendas',
                                    status='PENDING', created_by=criador)
pend2 = CSTransaction.objects.create(user=bia, amount=Decimal('30'), transaction_type='CREDIT', description='Campanha',
                                     status='PENDING', created_by=criador)
c_cri = Client(); c_cri.force_login(criador)
c_out = Client(); c_out.force_login(outro_adm)
url = f'/users/manage/cs-transactions/{pend.id}/edit/'

tela = c_cri.get('/users/manage/cs-transactions/').content.decode()
t('a tela oferece "Editar" a quem criou', 'openEditModal' in tela and 'id="edit-modal"' in tela)
r = c_cri.post(url, {'amount': '1.234,50', 'description': 'Bônus de vendas — novembro', 'expiration_date': '2027-01-31'})
pend.refresh_from_db()
t('quem criou edita valor, descrição e validade', r.status_code == 200 and pend.amount == Decimal('1234.50')
  and pend.description == 'Bônus de vendas — novembro' and str(pend.expiration_date) == '2027-01-31', (r.status_code, r.content[:200]))
r = c_out.post(url, {'amount': '9', 'description': 'x'})
pend.refresh_from_db()
t('outra pessoa não edita', r.status_code == 403 and pend.amount == Decimal('1234.50'))
r = c_ana.post(url, {'amount': '9', 'description': 'x'})
t('colaborador sem gestão de usuários não edita', r.status_code == 403)
for ruim, desc in (('0', 'valor zero'), ('-5', 'valor negativo'), ('abc', 'valor inválido')):
    r = c_cri.post(url, {'amount': ruim, 'description': 'ok'})
    t(f'{desc} é recusado', r.status_code == 400)
r = c_cri.post(url, {'amount': '10', 'description': ''})
t('descrição vazia é recusada', r.status_code == 400)
r = c_cri.post(url, {'amount': '10', 'description': 'x' * 201})
t('descrição acima de 200 é recusada', r.status_code == 400)
r = c_cri.get(url)
t('só por POST', r.status_code == 405)
CSTransaction.objects.filter(pk=pend2.pk).update(status='APPROVED')
r = c_cri.post(f'/users/manage/cs-transactions/{pend2.id}/edit/', {'amount': '10', 'description': 'ok'})
t('aprovada não edita mais', r.status_code == 400)
CSTransaction.objects.filter(pk=pend2.pk).update(status='PENDING')

print('\n== POPUP NA HOME PARA 3 E 41 ==')
c41 = Client(); c41.force_login(sa41)
c77 = Client(); c77.force_login(sa_outro)
for nome, cli in (('usuário 3', c3), ('usuário 41', c41)):
    html = cli.get('/').content.decode()
    t(f'{nome} vê o popup na home', 'id="cs-aprovar-modal"' in html, cli.get('/').status_code)
    t(f'{nome}: com a quantidade e o total', '2 solicitações' in html and '1.264,50' in html)
    html2 = cli.get('/').content.decode()
    t(f'{nome}: de novo a cada recarga', 'id="cs-aprovar-modal"' in html2)
t('outro SUPERADMIN não vê', 'id="cs-aprovar-modal"' not in c77.get('/').content.decode())
t('quem criou não vê', 'id="cs-aprovar-modal"' not in c_cri.get('/').content.decode())
t('fora da home não aparece', 'id="cs-aprovar-modal"' not in c3.get('/impulso/feedbacks/').content.decode())
CSTransaction.objects.filter(status='PENDING').update(status='APPROVED')
t('sem nada pendente, sem popup', 'id="cs-aprovar-modal"' not in c3.get('/').content.decode())
from prizes.aprovacao_cs import pendentes_para_aprovar
CSTransaction.objects.create(user=ana, amount=Decimal('5'), transaction_type='CREDIT', description='Feita pelo 3',
                             status='PENDING', created_by=sa3)
t('a solicitação que o próprio 3 criou não conta para ele', pendentes_para_aprovar(sa3) is None)
t('mas conta para o 41', (pendentes_para_aprovar(sa41) or {}).get('quantidade') == 1)

print(f'\n{ok} OK / {fail} falhas')
print(f'(banco descartável em {PASTA} — pode apagar)')
sys.exit(1 if fail else 0)
