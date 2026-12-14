"""Nome clicável do colaborador (13/12/2026): filtro |colab e a ficha /users/colaborador/<id>/ por nível
de acesso (básico, equipe, gestão). Banco SQLite descartável.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-colab-'))
(PASTA / 'zz_colab_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-colab'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-colab-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_colab_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import datetime as dt  # noqa: E402
from decimal import Decimal  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.template import Context, Template  # noqa: E402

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


loja = Sector.objects.create(name='Loja ZZ Centro')
outra = Sector.objects.create(name='Loja ZZ Praia')


def pessoa(login, hierarquia='PADRAO', nome='ZZ', setor=loja, **extra):
    u = User.objects.create_user(username=login, email=f'{login}@gmail.com', password='S3nha!teste',
                                 first_name=nome, last_name=login, hierarchy=hierarquia, sector=setor, **extra)
    c = Client()
    c.force_login(u)
    return u, c


alvo, c_alvo = pessoa('zz.alvo', nome='Ana', job_title='Consultora de Vendas', cpf='123.456.789-09',
                      salary=Decimal('2345.67'), address='Rua Secreta', address_number='99', pix_key='pix-secreto-zz',
                      phone='27999990000', admission_date=dt.date(2023, 3, 10), birth_date=dt.date(1995, 7, 21),
                      rg='RG-ZZ-777', mother_name='Mae Secreta Zz')
colega, c_colega = pessoa('zz.colega', nome='Caio', setor=outra, job_title='Consultor')
gerente, c_gerente = pessoa('zz.gerente', nome='Gil', job_title='Gerente de Loja')
gerente_outra, c_gerente_outra = pessoa('zz.gerente2', nome='Guto', setor=outra, job_title='Gerente de Loja')
adm, c_adm = pessoa('zz.adm', 'ADMIN', 'Dora', setor=outra)
corp, _ = pessoa('zz.corp', nome='Bia')
corp.email = 'bia@redeconfianca.com'
corp.save()
url = f'/users/colaborador/{alvo.pk}/'

SENSIVEIS = ['123.456.789-09', '2345', 'Rua Secreta', 'pix-secreto-zz', 'RG-ZZ-777', 'Mae Secreta Zz']

print('Filtro |colab')
html = Template('{{ u.get_full_name|default:u.username|colab:u }}').render(Context({'u': alvo}))
t('gera o link para a ficha', f'href="{url}"' in html and 'class="colab-link"' in html and 'Ana zz.alvo' in html, html)
mal, _ = pessoa('zz.mal', nome='<b>X</b>')
html = Template('{{ u.get_full_name|colab:u }}').render(Context({'u': mal}))
t('escapa o nome', '<b>' not in html and '&lt;b&gt;' in html, html)
html = Template('{{ u.get_full_name|default:"—"|colab:u }}').render(Context({'u': None}))
t('sem usuário: só o texto', html == '—', html)
html = Template('{{ n|colab:n }}').render(Context({'n': 'Fulano <i>'}))
t('string comum continua igual (escapada)', html == 'Fulano &lt;i&gt;', html)
html = Template('{% autoescape off %}{{ u.get_full_name|colab:u }}{% endautoescape %}').render(Context({'u': alvo}))
t('autoescape desligado (texto/e-mail): sem link', html == 'Ana zz.alvo', html)

print('Ficha por nível')
r = Client().get(url)
t('anônimo vai para o login', r.status_code == 302 and 'login' in r.url, r.status_code)
t('id inexistente: 404', c_colega.get('/users/colaborador/999999/').status_code == 404)

r = c_colega.get(url)
h = r.content.decode()
t('colaborador comum abre a ficha', r.status_code == 200 and 'Ana zz.alvo' in h and 'Consultora de Vendas' in h
  and 'Loja ZZ Centro' in h, r.status_code)
t('comum não vê CPF, salário, endereço, PIX, RG, mãe', not any(x in h for x in SENSIVEIS), [x for x in SENSIVEIS if x in h])
t('comum não vê telefone, e-mail pessoal nem admissão', '27999990000' not in h and 'zz.alvo@gmail.com' not in h
  and '10/03/2023' not in h)
t('comum não vê o botão do cadastro completo', f'/users/manage/users/{alvo.pk}/profile/' not in h)
h = c_colega.get(f'/users/colaborador/{corp.pk}/').content.decode()
t('e-mail corporativo aparece para todos', 'bia@redeconfianca.com' in h)

h = c_gerente_outra.get(url).content.decode()
t('gerente de outra loja vê só o básico', '27999990000' not in h and '10/03/2023' not in h)
r = c_gerente.get(url)
h = r.content.decode()
t('gerente da mesma loja vê contato, admissão e tempo de casa', '27999990000' in h and '10/03/2023' in h
  and 'de casa' in h and '21/07' in h)
t('gerente não vê CPF, salário, endereço, PIX, RG, mãe', not any(x in h for x in SENSIVEIS), [x for x in SENSIVEIS if x in h])
t('gerente não vê o cadastro completo', f'/users/manage/users/{alvo.pk}/profile/' not in h)
h = c_alvo.get(url).content.decode()
t('a própria pessoa vê o nível equipe e o "Meu perfil"', '27999990000' in h and '/users/profile/' in h)

r = c_adm.get(url)
h = r.content.decode()
t('quem gere usuários vê o botão do cadastro completo e Editar', f'/users/manage/users/{alvo.pk}/profile/' in h
  and f'/users/manage/users/{alvo.pk}/edit/' in h)
t('quem gere usuários vê a hierarquia', 'Hierarquia no portal' in h)
t('o cadastro completo continua fechado para o comum', c_colega.get(f'/users/manage/users/{alvo.pk}/profile/').status_code == 302)

print('Desligado')
alvo.is_active = False
alvo.status = 'INATIVO'
alvo.demission_date = dt.date(2026, 11, 30)
alvo.save()
h = c_colega.get(url).content.decode()
t('comum vê só que não faz mais parte', 'Não faz mais parte da equipe' in h and 'Consultora de Vendas' not in h
  and 'Loja ZZ Centro' not in h)
h = c_gerente.get(url).content.decode()
t('gerente também vê a ficha mínima', '27999990000' not in h and 'Não faz mais parte' in h)
h = c_adm.get(url).content.decode()
t('quem gere vê "desligado em" e o cadastro completo', 'desligado em 30/11/2026' in h
  and f'/users/manage/users/{alvo.pk}/profile/' in h)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
