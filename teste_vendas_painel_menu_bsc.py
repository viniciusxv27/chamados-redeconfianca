"""Menu de Vendas, BSC e Resultados do Painel Diário (21/12/2026).

Pedido: "Em baixo da Home, deve ter o menu Vendas, podendo expandir com as opções: Lançar venda, Painel Diario, Parciais,
Auditoria D-1, Bundle, Parametrização, Acessos e Historico"; no BSC CN, Coordenador e PDV "remover o card 'quanto cada
pilar vale na nota' ... alinhar o troféu na linha ... remover ilha de qualidade e inteligencia do bsc pdv"; em Resultados
por CN e por coordenação "colocar os cards de tv e banda larga dentro de detalhes do pilar fixa ... juntar os 7 pilares
... colocar todos os pilares na tabela de detalhado por consultor".

Sqlite descartável, dados inventados.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-menu-bsc-'))
(PASTA / 'zz_vendas_menu_bsc_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403
DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3', 'NAME': r'{PASTA}/banco.sqlite3'}}}}
class SemMigrations:
    def __contains__(self, item):
        return True
    def __getitem__(self, item):
        return None
MIGRATION_MODULES = SemMigrations()
USE_S3 = False
MEDIA_ROOT = r'{PASTA}/media'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-menu-bsc'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-menu-bsc-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_menu_bsc_settings'
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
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
from vendas.indicadores import Recorte  # noqa: E402
from vendas.models import AcessoVendas, Venda, VendaProduto, VendaServico  # noqa: E402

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


REF = date(2026, 12, 9)
HOJE = date(2026, 12, 10)
loja = Sector.objects.create(name='Loja ZZ Menu')
outra = Sector.objects.create(name='Loja ZZ Menu Dois')
ilha = Sector.objects.create(name='ZZ ILHA DE QUALIDADE')          # setor do escritório que lançou venda, sem meta
lm = LojaMeta.objects.create(nome='ZZ Menu', chave='ZZMENU', setor=loja, ativa=True, ordem=1)
lm2 = LojaMeta.objects.create(nome='ZZ Menu Dois', chave='ZZMENU2', setor=outra, ativa=True, ordem=2)
admin = User.objects.create_user(username='zz.menu.adm', email='zz.menu.adm@exemplo-teste.local', password='S3nha!teste',
                                 hierarchy='SUPERADMIN', first_name='Adm')
vend = User.objects.create_user(username='zz.menu.vend', email='zz.menu.vend@exemplo-teste.local', password='S3nha!teste',
                                first_name='Vera', last_name='Vendedora', sector=loja)
dois = User.objects.create_user(username='zz.menu.dois', email='zz.menu.dois@exemplo-teste.local', password='S3nha!teste',
                                first_name='Davi', last_name='Dois', sector=outra)
quali = User.objects.create_user(username='zz.menu.quali', email='zz.menu.quali@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Quela', last_name='Qualidade', sector=ilha)
fora = User.objects.create_user(username='zz.menu.fora', email='zz.menu.fora@exemplo-teste.local', password='S3nha!teste',
                                first_name='Fora')
AcessoVendas.objects.create(user=vend, permissoes=['modulo.ver', 'vendas.lancar'])
comp = Competencia.objects.create(mes=date(2026, 12, 1))
for loja_meta in (lm, lm2):
    for pilar, meta in (('movel', '1400'), ('fixa', '14'), ('seguros', '300'), ('sva', '200'), ('smartphone', '2000'),
                        ('eletronicos', '500'), ('essenciais', '400')):
        MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar=pilar, meta=D(meta), nova_meta=14 if pilar == 'fixa' else None)
MetaConsultor.objects.create(competencia=comp, loja=lm, pilar='movel', colaborador=vend, colaborador_nome='Vera Vendedora',
                             meta=D('700'), meta_loja=D('1400'))


def quando(d, hora=10):
    return timezone.make_aware(datetime.combine(d, datetime.min.time()).replace(hour=hora))


def venda(d, quem, setor):
    return Venda.objects.create(loja=setor, pdv_nome=setor.name, vendedor=quem, created_by=quem,
                                cliente_nome='Cliente ZZ', cliente_cpf='52998224725', data_venda=quando(d))


def servico(v, valor, seg='CONTROLE', nome='Controle 20GB'):
    return VendaServico.objects.create(venda=v, servico=nome, tipo_servico='ALTA', segmentacao=seg, plano_novo=nome,
                                       valor_plano=D(valor), numero_acesso='27999887766')


v1 = venda(REF, vend, loja)
servico(v1, '100.00')
servico(v1, '120.00', seg='FIBRA', nome='Vivo Fibra 500MB')
VendaProduto.objects.create(venda=v1, nome_produto='Galaxy A15', categoria_slv='aparelho', valor_venda=D('1500.00'), qtde=1,
                            serial='SER-MENU-1')
v2 = venda(REF, dois, outra)
servico(v2, '90.00')
v3 = venda(REF, quali, ilha)
servico(v3, '80.00')
ind.tocar()

ca, cv, cf = Client(), Client(), Client()
ca.force_login(admin)
cv.force_login(vend)
cf.force_login(fora)


def sidebar(html):
    i = html.find('id="sidebar"')
    return html[i:html.find('rc-favoritos-dados', i)]


print('== MENU: VENDAS LOGO ABAIXO DA HOME ==')
ITENS = [('Lançar venda', '/vendas/nova/'), ('Painel Diário', '/vendas/painel/'), ('Parciais', '/vendas/parciais/'),
         ('Auditoria D-1', '/vendas/d1/'), ('Bundle', '/vendas/bundles/'), ('Parametrização', '/vendas/parametros/'),
         ('Acessos', '/vendas/acessos/'), ('Histórico', '/vendas/historico/')]
sb = sidebar(ca.get('/').content.decode())
i_home, i_vendas, i_bi = sb.find('>Home</span>'), sb.find('id="vendas-menu"'), sb.find('>Power BI</span>')
t('o grupo Vendas fica entre a Home e o Power BI', -1 < i_home < i_vendas < i_bi, (i_home, i_vendas, i_bi))
t('o cabeçalho expande o grupo', "toggleSubmenu('vendas-menu')" in sb and 'id="vendas-menu-icon"' in sb)
grupo = sb[i_vendas:sb.find('</ul>', i_vendas)]
achados = re.findall(r'href="([^"]+)"[^>]*>\s*<i[^>]*></i>\s*<span[^>]*>([^<]+)</span>', grupo)
t('o SUPERADMIN vê as 8 opções, na ordem pedida', [(n.strip(), h) for h, n in achados] == [(n, h) for n, h in ITENS], achados)
t('Vendas saiu da Gestão Comercial (um item só para a área)', sb.count('href="/vendas/"') == 0, sb.count('href="/vendas/"'))
sb = sidebar(cv.get('/').content.decode())
grupo = sb[sb.find('id="vendas-menu"'):]
grupo = grupo[:grupo.find('</ul>')]
t('a vendedora vê só o que é liberado para ela (Lançar venda)', 'href="/vendas/nova/"' in grupo
  and not any(f'href="{h}"' in grupo for _n, h in ITENS[1:]), grupo[:400])
sb = sidebar(cf.get('/').content.decode())
t('quem não tem Vendas não vê o grupo', 'vendas-menu' not in sb)
t('o grupo abre sozinho na página de Vendas e lembra o estado', "'vendas-menu'" in
  (pathlib.Path(__file__).resolve().parent / 'static' / 'js' / 'portal' / 'submenus.js').read_text())


def blocos_de(slug, visao='', rec=None):
    return pn.PAGINA_FN[slug](pn.Ctx(REF, rec or Recorte(), hoje=HOJE), visao)


print('\n== BSC ==')
for visao in ('cn', 'loja', 'coordenacao'):
    bl = blocos_de('bsc', visao)
    t(f'BSC {visao}: sem o card "Quanto cada pilar vale na nota" (o peso está na tabela)',
      not any(b['tipo'] == 'pesos' for b in bl))
    tb = next(b for b in bl if b['tipo'] == 'tabela')
    t(f'BSC {visao}: o peso continua no cabeçalho da tabela', all(c.get('sub') for c in tb['cols'] if c['rot'] in ('Móvel', 'Fixa')))
html = ca.get(f'/vendas/painel/bsc/?visao=cn&data={REF}').content.decode()
t('a página do BSC não mostra mais o card dos pesos', 'Quanto cada pilar vale na nota' not in html)
bl = blocos_de('bsc', 'loja')
nomes = [l['cels'][1]['v'] for b in bl if b['tipo'] == 'tabela' for l in b['linhas']]
t('BSC PDV: setor sem meta (Ilha de Qualidade, Inteligência) fica de fora', not any('ILHA' in n for n in nomes), nomes)
t('BSC PDV: as lojas de verdade continuam', any('ZZ MENU' == n for n in nomes) and any('ZZ MENU DOIS' == n for n in nomes), nomes)
pos = [l['cels'][-1]['v'] for b in bl if b['tipo'] == 'tabela' for l in b['linhas']]
t('BSC PDV: a posição na rede também não conta o setor sem meta', sorted(pos) == ['Boa · 1º na rede', 'Boa · 2º na rede'], pos)
css = (pathlib.Path(__file__).resolve().parent / 'static' / 'vendas' / 'painel.css').read_text()
t('troféu na mesma linha da posição (a imagem não vira bloco)',
  re.search(r'\.pn-tabela td \.pn-trofeu-mini\s*\{[^}]*display:\s*inline-block', css) is not None)

print('\n== RESULTADOS: OS 7 PILARES JUNTOS ==')
for visao, rot in (('cn', 'Consultor'), ('coordenacao', 'Coordenação')):
    bl = blocos_de('resultados', visao)
    pil = [b for b in bl if b['tipo'] == 'pilares']
    t(f'{visao}: um bloco só com os 7 pilares, na ordem do BSC', len(pil) == 1 and [c['p'] for c in pil[0]['cards']] == pn.TODOS,
      [[c['p'] for c in b['cards']] for b in pil])
    t(f'{visao}: TV e Banda Larga não ficam mais soltos', not any(b['tipo'] == 'minis' for b in bl))
    fixa = next(c for c in pil[0]['cards'] if c['p'] == 'fixa')
    t(f'{visao}: TV e Banda Larga dentro dos detalhes da Fixa', [s['rot'] for s in fixa.get('subs', [])] == ['TV', 'Banda Larga'],
      fixa.get('subs'))
    smart = next(c for c in pil[0]['cards'] if c['p'] == 'smartphone')
    t(f'{visao}: o SIM Card vai para os detalhes de Smartphones', [s['rot'] for s in smart.get('subs', [])] == ['SIM Card'])
    tabs = [b for b in bl if b['tipo'] == 'tabela']
    t(f'{visao}: uma tabela só, "Detalhado por {rot}", com os 7 pilares',
      len(tabs) == 1 and tabs[0]['titulo'] == f'Detalhado por {rot}'
      and [c['rot'] for c in tabs[0]['cols'][2:]] == [ind.ROTULO[p] for p in pn.TODOS], [(b['titulo'], [c['rot'] for c in b['cols']]) for b in tabs])
tb = next(b for b in blocos_de('resultados', 'coordenacao') if b['tipo'] == 'tabela')
t('na coordenação, a 2ª coluna (quantas lojas) se chama "Lojas"', [c['rot'] for c in tb['cols'][:2]] == ['Coordenação', 'Lojas'],
  [c['rot'] for c in tb['cols'][:2]])
html = ca.get(f'/vendas/painel/resultados/?visao=cn&data={REF}').content.decode()
fixa_html = html[html.find('data-pilar="fixa"'):html.find('data-pilar="seguros"')]
t('na tela, TV e Banda Larga aparecem no "Ver detalhes" da Fixa', '>TV</h6>' in fixa_html and '>Banda Larga</h6>' in fixa_html
  and 'pn-mini' not in html)
t('na tela, os 7 cartões ficam na mesma grade', html.count('data-pilar="') == 7 and html.count('pn-pilares-grade') == 1)
t('a tabela mostra os 7 pilares lado a lado', 'Detalhado por Consultor · serviços' not in html and 'Detalhado por Consultor' in html)
r = ca.get(f'/vendas/painel/resultados/?visao=cn&data={REF}&formato=pdf')
import io  # noqa: E402

import pdfplumber  # noqa: E402
with pdfplumber.open(io.BytesIO(r.content)) as pdf:
    txt = '\n'.join(p.extract_text() or '' for p in pdf.pages)
t('o PDF continua com TV, Banda Larga e SIM Card', r.status_code == 200 and 'Fixa · TV' in txt and 'Fixa · Banda Larga' in txt
  and 'Smartphones · SIM Card' in txt, txt[:300])
app = (pathlib.Path(__file__).resolve().parent / 'mobile' / 'src' / 'components' / 'modulos' / 'vendas' / 'blocos.tsx').read_text()
t('o app também mostra TV e Banda Larga dentro do pilar', 'c.subs' in app)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
