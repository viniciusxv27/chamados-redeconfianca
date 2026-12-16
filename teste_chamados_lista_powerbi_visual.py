"""Visual novo de /tickets/ e de /power-bi/manage/ (15/12/2026), no estilo da home: confere que nada sumiu.

/tickets/: nomes dos filtros, ids usados pelo JS, o que é só de SUPERADMIN, números do topo, etiqueta que segue na
paginação e data que não vem repetida. /power-bi/manage/: campos, criar, editar, voltar com erro e excluir.
Banco SQLite descartável; nada sai (avisos desligados).
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-listavisual-'))
(PASTA / 'zz_listavisual_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-lv'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-lv-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_listavisual_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import notifications.signals as _avisos  # noqa: E402

_avisos._notificar_eventos_do_chamado = lambda *a, **k: None
_avisos._notificar_comentario = lambda *a, **k: None
_avisos._notificar_atribuicao = lambda *a, **k: None

from datetime import timedelta  # noqa: E402

from django.utils import timezone  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from power_bi.models import PowerBIAccessLog, PowerBIReport  # noqa: E402
from tickets.models import Category, Ticket, TicketTag  # noqa: E402
from users.models import Sector, User  # noqa: E402

falhas = []


def confere(nome, ok, detalhe=''):
    print(('  ok   ' if ok else '  FALHA') + ' ' + nome + ('' if ok else f'  -> {detalhe}'))
    if not ok:
        falhas.append(nome)


def pessoa(usuario, nome, hierarquia, setor):
    u = User(username=usuario, email=f'{usuario}@teste.local', first_name=nome, last_name='Teste',
             hierarchy=hierarquia, sector=setor, is_active=True)
    u.set_password('x')
    u.save()
    u.sectors.add(setor)
    return u


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


ti = Sector.objects.create(name='TI')
loja = Sector.objects.create(name='Loja Centro')
rh = Sector.objects.create(name='Recursos Humanos')
chefe = pessoa('chefe', 'Ana', 'SUPERADMIN', ti)
sup = pessoa('sup', 'Bruno', 'SUPERVISOR', ti)
comum = pessoa('comum', 'Carla', 'PADRAO', loja)
cat = Category.objects.create(name='Computador', sector=ti)
cat_rh = Category.objects.create(name='Férias', sector=rh)
tag = TicketTag.objects.filter(ativa=True).first() or TicketTag.objects.create(nome='Nota Fiscal', cor='#2563EB')


def chamado(titulo, status='ABERTO', prioridade='MEDIA', autor=comum, setor=ti, categoria=cat, prazo=None, **extra):
    t = Ticket.objects.create(title=titulo, description='x', status=status, priority=prioridade, created_by=autor,
                              sector=setor, category=categoria, **extra)
    Ticket.objects.filter(pk=t.pk).update(due_date=prazo)   # o save() calcula o prazo pelo SLA
    return t


ontem, amanha = timezone.now() - timedelta(days=1), timezone.now() + timedelta(days=5)
MALDADE = 'Título com "aspas" e <b>tag</b> \'); alert(1); (\''
chamado(MALDADE, prazo=ontem, assigned_to=sup)
chamado('Impressora', 'EM_ANDAMENTO', 'URGENTE', prazo=amanha)
resolvido = chamado('Teclado', 'RESOLVIDO', 'CRITICA', prazo=ontem)
chamado('Sem saída', 'ENCERRADO_SEM_SOLUCAO', 'BAIXA', prazo=ontem)
chamado('Férias', 'ABERTO', 'ALTA', setor=rh, categoria=cat_rh, prazo=amanha)
for i in range(30):
    chamado(f'Em lote {i}', 'ABERTO', prazo=amanha).tags.add(tag)

print('\n/tickets/ - SUPERADMIN')
r = cliente(chefe).get('/tickets/')
html = r.content.decode()
confere('abre', r.status_code == 200, r.status_code)
FILTROS = ['search', 'status', 'origem', 'atribuidos', 'tag', 'categoria', 'setor', 'prioridade', 'created_by_sector',
           'loja', 'date_from', 'date_to', 'created_by', 'assigned_to', 'user_hierarchy', 'has_attachments',
           'has_comments', 'overdue', 'duplicates', 'per_page']
confere('todos os filtros seguem com o mesmo nome', all(f'name="{n}"' in html for n in FILTROS),
        [n for n in FILTROS if f'name="{n}"' not in html])
confere('data inicial e final uma vez só (a repetida apagava o filtro)',
        html.count('name="date_from"') == 1 and html.count('name="date_to"') == 1)
IDS = ['exportExcelBtn', 'statusDropdownBtn', 'statusDropdownMenu', 'statusSelectedText', 'lojaDropdownBtn',
       'lojaDropdownMenu', 'lojaSelectedText', 'advancedFilters', 'toggleAdvancedFilters', 'bulkActionsBar',
       'selectedCount', 'selectAllTickets', 'selectAllTicketsMobile', 'tab-todos', 'tab-meus', 'confirmBulkDeleteBtn']
confere('ids usados pelo JS', all(f'id="{i}"' in html for i in IDS), [i for i in IDS if f'id="{i}"' not in html])
ids = re.findall(r'\sid="([^"{]+)"', html)
confere('nenhum id repetido na página', len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1}))
confere('título com aspas e tag sai escapado', '<b>tag</b>' not in html and "'); alert(1)" not in html)
confere('editar e excluir na linha', 'data-excluir=' in html and '/edit/?next=' in html)
numeros = {c['rotulo']: c['n'] for c in r.context['cartoes']}
confere('números do topo', numeros == {'Total': 35, 'Pendentes': 33, 'Abertos': 32, 'Em andamento': 1, 'Urgentes': 1,
                                       'Atrasados': 1}, numeros)
for c in r.context['cartoes']:
    pagina = cliente(chefe).get('/tickets/' + c['url'])
    confere(f'cartão {c["rotulo"]}: a lista tem o número que ele mostra',
            pagina.context['paginator'].count == c['n'], (pagina.context['paginator'].count, c['url']))
    confere(f'cartão {c["rotulo"]}: aparece ligado ao abrir',
            [x['rotulo'] for x in pagina.context['cartoes'] if x['ativo']] == [c['rotulo']])
confere('prioridade crítica não vira "Baixa"',
        'Crítica</span>' in cliente(chefe).get('/tickets/?search=Teclado').content.decode())
r = cliente(chefe).get(f'/tickets/?tag={tag.pk}&date_from=2020-01-01&page=2')
confere('etiqueta e data seguem na paginação', f'tag={tag.pk}' in r.context['filter_query_string']
        and 'date_from=2020-01-01' in r.context['filter_query_string'], r.context['filter_query_string'])
confere('segunda página só com a etiqueta', r.context['paginator'].count == 30, r.context['paginator'].count)

print('\n/tickets/ - quem não é SUPERADMIN')
html = cliente(sup).get('/tickets/').content.decode()
confere('supervisor tem filtro avançado, loja e setor solicitante',
        all(x in html for x in ('id="advancedFilters"', 'id="lojaDropdownMenu"', 'name="created_by_sector"')))
confere('supervisor não exclui, não edita, não marca nem baixa CSV',
        not any(x in html for x in ('bulkActionsBar', 'data-excluir', 'ticket-checkbox"', 'exportTickets', '/edit/')))
r = cliente(sup).get(f'/tickets/?setor={rh.pk}')
confere('supervisor filtrando outro setor acha o chamado', r.context['paginator'].count == 1)
confere('e os números do topo seguem os dele', r.context['cartoes'][0]['n'] == 34, r.context['cartoes'][0])
r = cliente(comum).get('/tickets/?origem=meus')
html = r.content.decode()
confere('PADRÃO não vê filtro avançado, loja nem atrasados',
        not any(x in html for x in ('advancedFilters"', 'lojaDropdownMenu"', 'name="created_by_sector"', 'overdue')))
confere('quem abriu vê "Pendente" no resolvido', 'Pendente</span>' in cliente(comum).get('/tickets/?search=Teclado')
        .content.decode())
confere('aba Meus Chamados marcada', re.search(r'id="tab-meus"[^>]*aria-current="page"', html) is not None)
confere('nome clicável abre a ficha', 'data-colab' in html)

print('\n/power-bi/manage/')
grupo = CommunicationGroup.objects.create(name='GERENTES', created_by=chefe)
bi = PowerBIReport.objects.create(name='Vendas', embed_url='https://app.powerbi.com/view?r=1', sort_order=1,
                                  allowed_hierarchies=['SUPERVISOR'])
bi.allowed_groups.add(grupo)
bi.allowed_users.add(sup)
PowerBIAccessLog.objects.create(report=bi, user=sup)
CAMPOS = ['name', 'description', 'icon_class', 'predominant_color', 'embed_url', 'card_background_image', 'sort_order',
          'is_active', 'allow_open_in_new_tab', 'allowed_hierarchies', 'allowed_groups', 'allowed_sectors',
          'allowed_users']
c = cliente(chefe)
gerir = c.get('/power-bi/manage/').content.decode()
editar = c.get(f'/power-bi/manage/{bi.pk}/edit/').content.decode()
for nome, html in (('gerenciar', gerir), ('editar', editar)):
    confere(f'{nome}: todos os campos', all(f'name="{n}"' in html for n in CAMPOS),
            [n for n in CAMPOS if f'name="{n}"' not in html])
    ids = re.findall(r'\sid="([^"{]+)"', html)
    confere(f'{nome}: nenhum id repetido', len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1}))
    fors = set(re.findall(r'<label for="([^"]+)"', html))
    confere(f'{nome}: todo rótulo aponta para um campo', fors <= set(ids), fors - set(ids))
    confere(f'{nome}: exportar, módulo, acessos e excluir', all(x in html for x in (
        '/power-bi/manage/export-excel/', 'Últimos acessos', 'Quem acessou e quantas vezes', 'Registro de dias',
        f'/power-bi/manage/{bi.pk}/delete/', 'data-colab')),
        [x for x in ('Últimos acessos', f'/power-bi/manage/{bi.pk}/delete/', 'data-colab') if x not in html])
confere('gerenciar: lista antes do formulário', gerir.index('id="bisCadastrados"') < gerir.index('id="biForm"'))
confere('editar: formulário antes da lista', editar.index('id="biForm"') < editar.index('id="bisCadastrados"'))
confere('editar: grava na própria URL e dá para cancelar',
        f'action="/power-bi/manage/{bi.pk}/edit/"' in editar and 'Cancelar edição' in editar)
confere('editar: marcados vêm marcados', len(re.findall(r'name="allowed_(?:hierarchies|groups)"[^>]*checked', editar)) == 2)
dados = {'name': 'Estoque', 'description': 'd', 'icon_class': 'fas fa-store', 'predominant_color': '#112233',
         'embed_url': 'https://app.powerbi.com/view?r=2', 'sort_order': 2, 'is_active': 'on',
         'allowed_hierarchies': ['ADMIN'], 'allowed_sectors': [loja.pk], 'allowed_users': [comum.pk]}
r = c.post('/power-bi/manage/create/', dados)
novo = PowerBIReport.objects.filter(name='Estoque').first()
confere('criar grava tudo', r.status_code == 302 and novo and novo.allowed_hierarchies == ['ADMIN']
        and list(novo.allowed_sectors.all()) == [loja] and list(novo.allowed_users.all()) == [comum])
r = c.post(f'/power-bi/manage/{bi.pk}/edit/', {**dados, 'name': '', 'embed_url': 'nao-e-link'})
html = r.content.decode()
confere('editar com erro: diz o que corrigir e nada é salvo', r.status_code == 200 and 'role="alert"' in html
        and 'id="id_name_error"' in html and 'id="id_embed_url_error"' in html
        and PowerBIReport.objects.get(pk=bi.pk).name == 'Vendas')
confere('editar com erro: o título segue com o nome do BI', re.search(r'<h1[^>]*>\s*Vendas\s*</h1>', html) is not None)
r = c.post('/power-bi/manage/create/', {**dados, 'name': ''})
html = r.content.decode()
confere('criar com erro: formulário volta primeiro e preenchido',
        html.index('id="biForm"') < html.index('id="bisCadastrados"') and 'https://app.powerbi.com/view?r=2' in html)
r = c.post(f'/power-bi/manage/{bi.pk}/edit/', {**dados, 'name': 'Vendas 2'})
confere('editar grava', r.status_code == 302 and PowerBIReport.objects.get(pk=bi.pk).name == 'Vendas 2')
confere('quem não é SUPERADMIN não entra', cliente(sup).get('/power-bi/manage/').status_code == 302)
c.post(f'/power-bi/manage/{novo.pk}/delete/')
confere('excluir', not PowerBIReport.objects.filter(pk=novo.pk).exists())

print(f'\n{"TUDO CERTO" if not falhas else str(len(falhas)) + " FALHA(S): " + ", ".join(falhas)}')
if __name__ == '__main__':
    sys.exit(1 if falhas else 0)
