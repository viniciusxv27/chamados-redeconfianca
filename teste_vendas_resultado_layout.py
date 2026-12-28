"""/vendas/resultado/ sem texto cortado (28/12/2026). Banco descartável, dados fictícios; nada sai.

Pedido: "Ajuste pois esta cortando os textos e layout ruim, ajuste". O corte em si foi conferido no navegador
(1024, 1366, 1440, 1920 e celular). Aqui fica o que o código garante: as tabelas por pilar vêm sem "R$" em cada célula
(8 colunas não cabiam), com o aviso de que são reais e o valor completo na dica, e os números não mudam.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-res-layout-'))
(PASTA / 'zz_vendas_res_layout_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-res-layout'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-res-layout-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_res_layout_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, datetime  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from gestao_metas.models import Competencia, LojaMeta, MetaConsultor, MetaLoja  # noqa: E402
from users.models import Sector  # noqa: E402
from vendas import indicadores as ind  # noqa: E402
from vendas import painel as pn  # noqa: E402
from vendas import meu_resultado as mr  # noqa: E402
from vendas.indicadores import Recorte  # noqa: E402
from vendas.models import AcessoVendas, Venda, VendaServico  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')

from communications.models import CommunicationGroup  # noqa: E402
from quadro_hc.models import Carteira  # noqa: E402

HOJE = timezone.localdate()
MES = HOJE.replace(day=1)


def gente(login, nome, sobrenome, **kw):
    u = User.objects.create_user(username=f'zz.res.{login}', email=f'zz.res.{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name=sobrenome, **kw)
    AcessoVendas.objects.create(user=u, permissoes=['modulo.ver'])
    return u


import re  # noqa: E402

loja = Sector.objects.create(name='Loja ZZ Layout')
lm = LojaMeta.objects.create(nome='ZZ LAYOUT', chave='ZZLAYOUT', setor=loja, ativa=True)
cn = gente('cn', 'Cida', 'Layout', sector=loja)
adm = gente('adm', 'Adm', 'Super', hierarchy='SUPERADMIN')
comp = Competencia.objects.create(mes=MES)
for p, m in (('movel', 5000), ('fixa', 10)):
    MetaLoja.objects.create(competencia=comp, loja=lm, pilar=p, meta=D(m), **({'nova_meta': m} if p == 'fixa' else {}))
    MetaConsultor.objects.create(competencia=comp, loja=lm, pilar=p, colaborador=cn, colaborador_nome='Cida Layout',
                                 meta=D(m), meta_loja=D(m))
v = Venda.objects.create(loja=loja, pdv_nome=loja.name, vendedor=cn, created_by=cn, cliente_nome='Fulano', data_venda=timezone.now())
VendaServico.objects.create(venda=v, servico='Controle 20GB', tipo_servico='ALTA', segmentacao='CONTROLE',
                            plano_novo='Controle 20GB', valor_plano=D('1234.50'), numero_acesso='27999887766')
ind.tocar()


def pagina(u, q=''):
    c = Client()
    c.force_login(u)
    return c.get('/vendas/resultado/' + q).content.decode()


def tabela(h, titulo):
    return next((b for b in h.split('<section ')[1:] if f'<div class="pn-tit">{titulo}</div>' in b), '')


h = pagina(adm)
movel, fixa = tabela(h, 'Móvel por CN'), tabela(h, 'Fixa por CN')
cels = [re.sub(r'<[^>]+>', '', x).strip() for x in re.findall(r'<td[^>]*>.*?</td>', movel, re.S)]
t('as tabelas por pilar existem', bool(movel) and bool(fixa))
t('nenhuma célula do Móvel repete o "R$"', cels and not any('R$' in x for x in cels), cels[:14])
t('o valor continua lá, com centavos', cels.count('1.234,50') >= 3 and '5.000,00' in cels, cels[:14])
t('a tabela avisa que são reais', 'Valores em reais (R$).' in movel)
t('a dica traz o valor completo', 'title="R$ 1.234,50"' in movel and 'title="R$ 5.000,00"' in movel)
t('o total também', 'R$ ' not in re.sub(r'<[^>]+>', '', movel.split('<tfoot>')[1].split('</tfoot>')[0]))
t('Fixa é quantidade: sem aviso de reais', 'Valores em reais' not in fixa and 'title="R$' not in fixa)
t('os cartões seguem com "R$"', 'R$ 1.234,50' in h.split('data-pilar="movel"')[1].split('</article>')[0])
h = pagina(cn)
t('no detalhado do CN, que mistura pilares, o "R$" fica', 'R$ 1.234,50' in tabela(h, 'Detalhado por pilar'))
c = Client()
c.force_login(adm)
det = c.get('/vendas/painel/detalhado/').content.decode()
t('o Detalhado do Painel Diário não muda', 'R$ 1.234,50' in re.sub(r'<[^>]+>', '', det) and 'Valores em reais (R$).' not in det)
css = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static/vendas/painel.css')).read()
t('chaves do CSS fecham', css.count('{') == css.count('}'), (css.count('{'), css.count('}')))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
