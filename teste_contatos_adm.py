"""Contatos do ADM (/contatos/) — 16/12/2026.

Pedido: "Modulo novo (SUPERADMIN e quem ele selecionar como gestor deve poder editar). Quem tiver como
SUPERVISOR deve aparecer primeiro em um topico separado. Deve ser Dinamico e Interativo." + a lista.

Banco sqlite descartável (syncdb, sem migrations); rede bloqueada.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-contatos-'))
(PASTA / 'zz_contatos_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cta'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cta-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_contatos_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import re  # noqa: E402

from django.apps import apps  # noqa: E402
from django.urls import reverse  # noqa: E402

from contatos_adm import carga  # noqa: E402
from contatos_adm.models import Contato, GestorContatos, SetorContato  # noqa: E402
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
loja = Sector.objects.create(name='Loja Teste')


def pessoa(login, nome, sobrenome, hierarquia='PADRAO', **k):
    return User.objects.create_user(username=login, email=f'{login}@x.com', password='x', first_name=nome,
                                    last_name=sobrenome, hierarchy=hierarquia, sector=loja, **k)


chefe = pessoa('chefe', 'Chefe', 'Geral', 'SUPERADMIN')
adm = pessoa('adm', 'Adm', 'Comum', 'ADMIN')
comum = pessoa('comum', 'Comum', 'Loja')
gestora = pessoa('gestora', 'Gestora', 'Nova')
maicon = pessoa('maicon', 'MAICON ALEX', 'DE MIRANDA', phone='27 99999-1234', job_title='SUPERVISOR FINANCEIRO')
jessica = pessoa('jessica', 'JESSICA FERREIRA', 'SUTIL DE ARRUDA')
pessoa('gabi1', 'GABRIELLA SANTOS', 'SILVA')
pessoa('gabi2', 'GABRIELLA COSTA', 'SILVA')                     # duas: não adivinha qual é
pessoa('kaio', 'KAIO SOARES', 'PACHECO', is_active=False)       # inativo não é ligado


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


cs, ca, cc, cg = cliente(chefe), cliente(adm), cliente(comum), cliente(gestora)
INICIO = reverse('contatos_adm:inicio')


def u(nome, *args):
    return reverse(f'contatos_adm:{nome}', args=args)


print('== CARGA DA LISTA ==')
carga.semear(apps)
t('8 setores e 23 pessoas', (SetorContato.objects.count(), Contato.objects.count()) == (8, 23),
  (SetorContato.objects.count(), Contato.objects.count()))
t('só os 4 com cargo de SUPERVISOR vão para o tópico', sorted(Contato.objects.filter(supervisor=True).values_list(
    'nome', flat=True)) == ['Djalma Neto', 'Léo Teixeira', 'Maicon de Miranda', 'Rayra Pianesola'])
t('liga ao cadastro pelo nome (sem acento)', Contato.objects.get(nome='Jéssica Sutil').user_id == jessica.id
  and Contato.objects.get(nome='Maicon de Miranda').user_id == maicon.id)
t('nome repetido no cadastro não é adivinhado', Contato.objects.get(nome='Gabriella Silva').user_id is None)
t('cadastro inativo não é ligado', Contato.objects.get(nome='Kaio Pacheco').user_id is None)
t('telefone do cadastro não é publicado sozinho', not Contato.objects.exclude(telefone='').exists())
t('responde por', [s.nome for s in Contato.objects.get(nome='Maicon de Miranda').lidera.all()] == ['Compras', 'Financeiro'])
carga.semear(apps)
t('rodar de novo não duplica', Contato.objects.count() == 23)

print('== QUEM VÊ ==')
r = cc.get(INICIO)
html = r.content.decode()
t('todo logado abre', r.status_code == 200)
t('sem login vai para o login', Client().get(INICIO).status_code == 302)
t('o menu tem o módulo', f'href="{INICIO}"' in cc.get(reverse('facilitador:inicio')).content.decode())
t('mostra as pessoas e o que fazem', all(x in html for x in ('Larissa Soares', 'Férias', 'Contas a pagar (geral)')))
t('supervisão vem antes dos setores', 0 < html.index('id="supervisao"') < html.index('data-setor-secao='))
topo = html[html.index('id="supervisao"'):html.index('data-setor-secao=')]
t('os supervisores só aparecem no tópico deles', all(
    f'data-nome="{n}"' in topo and html.count(f'data-nome="{n}"') == 1
    for n in ('Djalma Neto', 'Léo Teixeira', 'Maicon de Miranda', 'Rayra Pianesola')))
t('quem não é supervisor não está no tópico', 'data-nome="Alcides Mergulhão"' not in topo)
t('quem só vê não recebe botões de edição', 'data-editar' not in html and 'ca-form' not in html)
t('nem o telefone do cadastro', '99999-1234' not in html and '279999' not in html)

print('== GESTORES ==')
t('ADMIN e comum não editam', all(c.post(u('salvar'), {'nome': 'X', 'setor': 1}).status_code == 403 for c in (ca, cc)))
t('antes de liberar, a pessoa não edita', cg.post(u('setor_salvar'), {'nome': 'X'}).status_code == 403)
t('gestor não é escolhido por quem não é SUPERADMIN', ca.post(u('gestor_incluir'), {'user': gestora.id}).status_code == 403)
r = cs.post(u('gestor_incluir'), {'user': gestora.id})
t('SUPERADMIN libera', r.json()['ok'] and GestorContatos.objects.get().user_id == gestora.id)
cs.post(u('gestor_incluir'), {'user': gestora.id})
t('liberar de novo não duplica', GestorContatos.objects.count() == 1)
t('SUPERADMIN não precisa entrar na lista', not cs.post(u('gestor_incluir'), {'user': chefe.id}).json()['ok'])
html = cg.get(INICIO).content.decode()
t('a gestora vê a edição, mas não a lista de gestores', 'data-editar' in html and 'ca-gestores' not in html
  and 'ca-gestores' in cs.get(INICIO).content.decode())
t('a gestora não libera nem tira ninguém', cg.post(u('gestor_incluir'), {'user': adm.id}).status_code == 403
  and cg.post(u('gestor_remover', GestorContatos.objects.get().id)).status_code == 403)

print('== EDIÇÃO (pela gestora) ==')
rh = SetorContato.objects.get(nome='Recursos Humanos')
r = cg.post(u('salvar'), {'nome': ' Ana   Nova ', 'cargo': 'Auxiliar de RH', 'setor': rh.id, 'telefone': '(27) 99888-7766',
                          'email': 'Ana@RedeConfianca.com', 'responsabilidades': 'Crachás\n\n  Uniformes  ', 'regiao': 'SP'})
d = r.json()
ana = Contato.objects.get(nome='Ana Nova')
t('inclui e devolve a lista pronta', d['ok'] and 'Ana Nova' in d['html'] and d['id'] == ana.id, d)
t('limpa os campos', (ana.telefone, ana.email, ana.itens) == ('27998887766', 'ana@redeconfianca.com', ['Crachás', 'Uniformes']))
t('guarda quem mexeu', ana.atualizado_por_id == gestora.id)
h = cc.get(INICIO).content.decode()
t('a loja ganha WhatsApp e e-mail', 'https://wa.me/5527998887766' in h and 'mailto:ana@redeconfianca.com' in h)
base = {'pk': ana.id, 'nome': 'Ana Nova', 'cargo': 'Supervisora de RH', 'setor': rh.id, 'supervisor': 'on', 'lidera': [rh.id]}
d = cg.post(u('salvar'), base).json()
topo = d['html'][d['html'].index('id="supervisao"'):d['html'].index('data-setor-secao=')]
t('marcar supervisor leva para o tópico do topo', 'data-nome="Ana Nova"' in topo)
for nome, muda in (('sem nome', {'nome': ' '}), ('setor que não existe', {'setor': 99999}), ('setor com letra', {'setor': 'x'}),
                   ('telefone incompleto', {'telefone': '9988'}), ('telefone sem número', {'telefone': 'ramal'}),
                   ('e-mail torto', {'email': 'ana@'}), ('contato que não existe', {'pk': 99999}), ('pessoa que não existe', {'user': 99999})):
    r = cg.post(u('salvar'), {**base, **muda})
    t(f'recusa {nome}', r.status_code == 400 and r.json()['erro'])
t('e nada mudou', Contato.objects.get(pk=ana.id).nome == 'Ana Nova' and Contato.objects.count() == 24)
cg.post(u('salvar'), {**base, 'nome': '<script>alert(1)</script>'})
t('nome com código não vira código', '<script>alert(1)' not in cg.get(INICIO).content.decode())
cg.post(u('salvar'), base)

dp = SetorContato.objects.get(nome='Departamento Pessoal')
lari, maya = Contato.objects.get(nome='Larissa Soares'), Contato.objects.get(nome='Mayani da Silva')
gus = Contato.objects.get(nome='Gustavo Torozze')
d = cg.post(u('ordem'), {'setor': dp.id, 'ids': f'{maya.id},{gus.id},{lari.id}'}).json()
t('arrastar muda a ordem e o setor', [c.nome for c in Contato.objects.filter(setor=dp, supervisor=False)]
  == ['Mayani da Silva', 'Gustavo Torozze', 'Larissa Soares'] and d['ok'])
sup = list(Contato.objects.filter(supervisor=True).values_list('id', flat=True))
antes = dict(Contato.objects.filter(supervisor=True).values_list('id', 'setor_id'))
cg.post(u('ordem'), {'setor': '', 'ids': ','.join(map(str, reversed(sup)))})
t('ordenar a supervisão não troca o setor', list(Contato.objects.filter(supervisor=True).values_list('id', flat=True))
  == list(reversed(sup)) and dict(Contato.objects.filter(supervisor=True).values_list('id', 'setor_id')) == antes)
t('ordem com lixo é recusada', cg.post(u('ordem'), {'setor': dp.id, 'ids': '1,x'}).status_code == 400)

d = cg.post(u('setor_salvar'), {'nome': 'Jurídico', 'cor': 'teal', 'icone': 'fa-scale-balanced'}).json()
jur = SetorContato.objects.get(nome='Jurídico')
t('cria setor', d['ok'] and jur.cor == 'teal')
t('setor vazio só aparece para quem edita', 'Jurídico' in cg.get(INICIO).content.decode()
  and 'Jurídico' not in cc.get(INICIO).content.decode())
t('cor inventada cai na padrão', cg.post(u('setor_salvar'), {'pk': jur.id, 'nome': 'Jurídico', 'cor': 'x"y', 'icone': 'z"'}
  ).json()['ok'] and SetorContato.objects.get(pk=jur.id).cor in dict(SetorContato.CORES))
t('setor repetido é recusado', cg.post(u('setor_salvar'), {'nome': 'jurídico'}).status_code == 400)
t('setor com gente não é excluído', cg.post(u('setor_excluir', dp.id)).status_code == 400)
t('setor vazio é', cg.post(u('setor_excluir', jur.id)).json()['ok'] and not SetorContato.objects.filter(pk=jur.id).exists())
ids = list(SetorContato.objects.values_list('id', flat=True))
cg.post(u('setor_ordem'), {'ids': ','.join(map(str, reversed(ids)))})
t('ordem dos setores', list(SetorContato.objects.values_list('id', flat=True)) == list(reversed(ids)))
t('exclui contato', cg.post(u('excluir', ana.id)).json()['ok'] and not Contato.objects.filter(pk=ana.id).exists())
t('excluir só por POST', cg.get(u('excluir', lari.id)).status_code == 405)

print('== CADASTRO DO PORTAL ==')
d = cg.get(u('pessoas'), {'q': 'maicon'}).json()['pessoas']
t('busca pessoa para ligar', [p['id'] for p in d] == [maicon.id])
t('a gestora não recebe o telefone pessoal', 'telefone' not in d[0])
t('o SUPERADMIN recebe, para aproveitar se quiser', cs.get(u('pessoas'), {'q': 'maicon'}).json()['pessoas'][0]['telefone'])
t('quem não edita não busca', cc.get(u('pessoas'), {'q': 'maicon'}).status_code == 403)
User.objects.filter(pk=maicon.pk).update(is_active=False)
t('saiu da empresa: some para a rede', 'data-nome="Maicon de Miranda"' not in cc.get(INICIO).content.decode())
t('e fica marcado para quem edita', 'Saiu da empresa' in cg.get(INICIO).content.decode())
User.objects.filter(pk=maicon.pk).update(is_active=True)

print('== BUSCA DO PORTAL E CUSTO ==')
from core.busca import _contatos  # noqa: E402

t('a busca do portal acha por assunto', any('Larissa' in i['titulo'] for i in _contatos(comum, 'advert')), _contatos(comum, 'advert'))
from django.db import connection  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402

from contatos_adm.views import montar  # noqa: E402

with CaptureQueriesContext(connection) as q:
    montar(chefe)
t('a lista não consulta por pessoa', len(q) <= 4, len(q))
t('tirar gestora', cs.post(u('gestor_remover', GestorContatos.objects.get().id)).json()['ok']
  and cg.post(u('excluir', lari.id)).status_code == 403)
carga.semear(apps)
t('a carga não desfaz o que foi editado', not Contato.objects.filter(nome='Ana Nova').exists() and Contato.objects.count() == 23)

print(f'\n{ok} ok, {fail} falhas')
sys.exit(1 if fail else 0)
