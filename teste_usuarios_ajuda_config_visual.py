"""Visual novo de /users/manage/users/, /users/help/ e /users/settings/ (15/12/2026): confere que nada sumiu.

Banco SQLite descartável; nada sai para a rede.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-usersvisual-'))
(PASTA / 'zz_usersvisual_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-uv'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-uv-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_usersvisual_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from core.models import TrainingCategory, Tutorial  # noqa: E402
from users.models import Sector, User, UserSession  # noqa: E402

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


loja = Sector.objects.create(name='Loja ZZ')


def pessoa(nome, hierarquia='PADRAO', **k):
    return User.objects.create_user(username=f'zz.{nome}', email=f'zz.{nome}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome.title(), last_name='ZZ', hierarchy=hierarquia, sector=loja, **k)


chefe, adm, sup, padrao = pessoa('chefe', 'SUPERADMIN'), pessoa('adm', 'ADMIN'), pessoa('sup', 'SUPERVISOR'), pessoa('padrao')
pessoa('afastado', status='AFASTADO')
pessoa('inativo', status='INATIVO', is_active=False)
pessoa("d'avila")          # aspas simples no nome não podem quebrar o onclick
cs, ca, cv, cp = Client(), Client(), Client(), Client()
for c, u in ((cs, chefe), (ca, adm), (cv, sup), (cp, padrao)):
    c.force_login(u)

print('/users/manage/users/')
r = cs.get('/users/manage/users/')
h = r.content.decode()
t('abre para o SUPERADMIN', r.status_code == 200)
t('busca e filtros com os ids de sempre', all(f'id="{i}"' in h for i in ('searchUsers', 'filterSector', 'filterHierarchy', 'filterStatus', 'usersTableBody')))
t('uma linha por pessoa', h.count('class="us-linha user-row"') == User.objects.count())
t('todas as ferramentas', all(x in h for x in ('/users/manage/sessions/', 'Documentos', 'Importar Excel', 'Importar Colaboradores', 'Exportar Excel',
                                               'Pré-cadastro', 'Novo Usuário', 'Metas', 'Power BI')))
t('ações da linha', all(x in h for x in (f'/users/manage/users/{padrao.id}/profile/', f'/users/manage/users/{padrao.id}/edit/', f'openPhotoModal({padrao.id},',
                                         f'openChangePasswordModal({padrao.id},', f'openDeleteUserModal({padrao.id})', 'Adicionar C$')))
t('as quatro janelas e a de apagar', all(f'id="{i}"' in h for i in ('importModal', 'importColaboradoresModal', 'changePasswordModal', 'photoModal', 'deleteUserModal')))
t('aspas no nome saem escapadas no onclick', "D\\u0027Avila" in h and "'D'Avila" not in h)
n = {c['rotulo']: c['n'] for c in r.context['cartoes']}
t('números do topo batem com a situação de cada linha', n['Total'] == 7 and n['Ativos'] == h.count('data-status="ativo"') == 5
  and n['Afastados'] == 1 and n['Inativos'] == 1 and n['Férias'] == 0 and n['Superadmin'] == 1, n)
h = ca.get('/users/manage/users/').content.decode()
t('ADMIN: sem foto, sem apagar, com cadeado em quem está acima', 'id="photoModal"' not in h and 'id="deleteUserModal"' not in h
  and f'/users/manage/users/{chefe.id}/edit/' not in h and 'Hierarquia acima da sua' in h)
h = cv.get('/users/manage/users/').content.decode()
t('SUPERVISOR: só olha (sem editar, importar, senha e saldo)', 'id="changePasswordModal"' not in h and 'onclick="toggleImportModal()"' not in h
  and f'/users/manage/users/{padrao.id}/edit/' not in h and 'text-green-700 text-sm whitespace-nowrap">C$' not in h)
t('PADRÃO não entra', cp.get('/users/manage/users/').status_code == 302)

print('/users/help/')
h = cp.get('/users/help/').content.decode()
t('sem tutorial: atalhos, quatro perguntas, suporte e ouvidoria', h.count('class="rt-dobra"') == 4 and 'Criar Chamado de Suporte' in h
  and 'Denúncia Anônima' in h and 'ouvidoria@' in h and 'Nenhum tutorial disponível' in h)
t('nenhum link para âncora que não existe', all(f'id="{a}"' in h for a in re.findall(r'href="#([\w-]+)"', h[h.index('id="ajudaTela"'):])))
t('PADRÃO não vê Novo Tutorial', 'Novo Tutorial' not in h)
cat = TrainingCategory.objects.create(name='Vendas ZZ')
for i in range(13):
    Tutorial.objects.create(title=f'Tutorial {i:02d}', description='Como lançar', category=cat if i == 0 else None, pdf_file='x.pdf', created_by=chefe)
h = cs.get('/users/help/').content.decode()
t('com tutoriais: cartões, paginação e números', h.count('<article') == 12 and '1 de 2' in h and 'Taxa de Conclusão' in h and 'Novo Tutorial' in h)
h = cs.get(f'/users/help/?category={cat.id}').content.decode()
t('filtro de categoria', h.count('<article') == 1 and 'Tutoriais Disponíveis · Vendas ZZ' in h)

print('/users/settings/')
UserSession.objects.update_or_create(session_key=cp.session.session_key, defaults={'user': padrao, 'user_agent': 'Mozilla Windows Chrome'})
UserSession.objects.update_or_create(session_key=ca.session.session_key, defaults={'user': adm, 'user_agent': 'iPhone Safari', 'location': 'Cidade do ADM'})
UserSession.objects.create(session_key='zz-expirada', user=padrao, user_agent='Android Chrome', location='Cidade Velha')
h = cp.get('/users/settings/').content.decode()
tela = h[h.index('id="configTela"'):]
t('tema, senha e assistente', 'id="temaEscuro"' in tela and '/users/change-password/' in tela and 'Conectar Claude' in tela)
t('Segurança aparece uma vez só', tela.count('Segurança</h2>') == 1)
t('mostra o aparelho atual', 'Este aparelho' in tela and 'Chrome · Windows' in tela)
t('não mostra sessão de outra pessoa nem a que expirou', 'Cidade do ADM' not in tela and 'Cidade Velha' not in tela)
t('PADRÃO não vê a chave da empresa', 'empresa/salvar' not in tela)
t('SUPERADMIN vê', 'empresa/salvar' in cs.get('/users/settings/').content.decode())
r = cp.post('/users/settings/tema/', {'theme': 'dark'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
padrao.refresh_from_db()
t('o tema grava', r.json()['success'] and padrao.theme == 'dark')

print('modelos')
for p in ('templates/_rc_telas.html', 'templates/_rc_topo_pessoa.html', 'templates/admin/users.html', 'templates/admin/_users_janelas.html',
          'templates/admin/_users_script.html', 'templates/help/tutorials.html', 'templates/users/settings.html'):
    s = open(p, encoding='utf-8').read()
    t(f'{p}: sem comentário de várias linhas quebrado', not [m for m in re.finditer(r'\{#(.*?)#\}', s, re.S) if '\n' in m.group(1)])

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
