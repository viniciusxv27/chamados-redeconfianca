"""Desempenho de /vendas/ (23/12/2026): os números e o desenho não mudam, o trabalho para chegar neles sim.

Pedido: "Performance do sistema tem que estar impecável". O que ficou travado aqui:

- o mapa loja → coordenação (lido da planilha de comissão no OneDrive) é um só para todos os processos e, vencido,
  é relido em segundo plano: ninguém espera download para abrir /vendas/;
- venda lançada renova só o que depende de venda; loja, meta e gerente só quando eles mudam;
- a abertura, a tabela de preços e os clientes têm teto de consultas;
- as linhas das tabelas do painel saem iguais às do template antigo (guardado aqui como referência).

Banco descartável; nada de rede.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis (schema direto dos models): nada toca o Postgres nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vdesemp-'))
(PASTA / 'zz_vdesemp_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vdesemp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vdesemp-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vdesemp_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.cache import cache, caches
from django.db import connection, transaction
from django.template import Context, Template
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from gestao_metas.models import Competencia, LojaMeta, MetaLoja
from users import coordenacoes as cc
from users.models import CommissionSpreadsheetVersion, Sector
from vendas import catalogo, painel_ui as ui
from vendas import indicadores as ind
from vendas import views as vv
from vendas import views_clientes as vc
from vendas.models import AcessoVendas, Cliente, CompraVivoGo, ItemPreco, Venda, VendaProduto, VendaServico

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


def gente(login, permissoes=('modulo.ver', 'clientes.ver'), **kw):
    u = User.objects.create_user(username=f'zz.des.{login}', email=f'zz.des.{login}@exemplo-teste.local',
                                 password='S3nha!teste', first_name=login.title(), last_name='ZZ', **kw)
    if permissoes:
        AcessoVendas.objects.create(user=u, permissoes=list(permissoes))
    return u


def cli(u):
    c = Client()
    c.force_login(u)
    return c


def consultas(fazer, *tabelas):
    """(resultado, consultas que tocaram nas tabelas; sem tabelas, todas)."""
    with CaptureQueriesContext(connection) as q:
        r = fazer()
    return r, [x['sql'] for x in q.captured_queries if not tabelas or any(f'"{n}"' in x['sql'] for n in tabelas)]


def outro_processo():
    caches['local'].clear()


HOJE = timezone.localdate()
s1, s2, s3 = (Sector.objects.create(name=f'Loja ZZ {n}') for n in ('Alfa', 'Beta', 'Gama'))
adm = gente('adm', hierarchy='SUPERADMIN')
ana = gente('ana', sector=s1)
fora = gente('fora', permissoes=())
lm1 = LojaMeta.objects.create(nome='ZZ ALFA', chave='ZZALFA', setor=s1, ativa=True)
comp = Competencia.objects.create(mes=HOJE.replace(day=1))
meta = MetaLoja.objects.create(competencia=comp, loja=lm1, pilar='movel', meta=D('1000'))

print('Mapa loja → coordenação: um só para todos os processos')
CommissionSpreadsheetVersion.objects.create(year=2026, month=10, status=CommissionSpreadsheetVersion.STATUS_RELEASED,
                                            excel_comissao_url='https://exemplo-teste.local/planilha')
leu = []


def planilha(mapa):
    def _ler(url):
        leu.append(url)
        return mapa
    return mock.patch.object(cc, '_ler_pdvs', _ler)


with planilha({'ZZ ALFA': 'SERRA'}):
    t('a primeira leitura vem da planilha', cc.mapa_pdv_coordenacao()['pdvs'] == {'ZZ ALFA': 'SERRA'} and len(leu) == 1, leu)
    outro_processo()
    t('outro processo usa o mapa já lido, sem baixar de novo', cc.mapa_pdv_coordenacao()['pdvs'] == {'ZZ ALFA': 'SERRA'} and len(leu) == 1, len(leu))
fila = []
with planilha({'ZZ ALFA': 'SP'}), mock.patch.object(cc, 'em_segundo_plano', lambda f, *a, **k: fila.append(f)):
    vencido = cache.get(cc.CHAVE_MAPA)
    cache.set(cc.CHAVE_MAPA, {**vencido, 'ate': 0}, None)
    outro_processo()
    t('vencido: responde na hora com o que tinha', cc.mapa_pdv_coordenacao()['pdvs'] == {'ZZ ALFA': 'SERRA'} and len(leu) == 1, len(leu))
    outro_processo()
    cc.mapa_pdv_coordenacao()
    t('e só um processo relê, em segundo plano', len(fila) == 1, len(fila))
    fila[0]()
    outro_processo()
    t('depois de relido, vale o novo', cc.mapa_pdv_coordenacao()['pdvs'] == {'ZZ ALFA': 'SP'} and len(leu) == 2, len(leu))
with planilha(None), mock.patch.object(cc, 'em_segundo_plano', lambda f, *a, **k: f()):
    cache.set(cc.CHAVE_MAPA, {**cache.get(cc.CHAVE_MAPA), 'ate': 0}, None)
    outro_processo()
    cc.mapa_pdv_coordenacao()
    outro_processo()
    t('OneDrive fora do ar não apaga o último mapa bom', cc.mapa_pdv_coordenacao()['pdvs'] == {'ZZ ALFA': 'SP'})

print('Venda lançada só renova o que depende de venda')


def vende(u, s, valor, qtd=1, fake=False, dias=0):
    v = Venda.objects.create(loja=s, pdv_nome=s.name, vendedor=u, created_by=u, cliente_nome='ZZ CLIENTE', cliente_cpf='52998224725',
                             data_venda=timezone.now() - timedelta(days=dias), numero_fake=fake)
    VendaServico.objects.create(venda=v, servico='Controle ZZ', tipo_servico='ALTA', segmentacao='CONTROLE', plano_novo='Controle ZZ',
                                valor_plano=D(valor), delta=D('5'), numero_acesso='27999887766')
    VendaProduto.objects.create(venda=v, nome_produto='CAPA ZZ', categoria_slv='essencial', valor_venda=D('10'), qtde=qtd)
    return v


CADASTRO = ('gestao_metas_lojameta', 'gestao_metas_metaloja', 'gestao_metas_metaconsultor', 'quadro_hc_ajustehc')
vende(ana, s1, 100)
mes = HOJE.replace(day=1)


def ler():
    return ind.lojas(), ind.metas(mes), ind.gerentes(), ind.fatos(mes, HOJE)


ler()
vende(ana, s1, 50)
(_, _, _, fs), q = consultas(ler, *CADASTRO)
t('a venda nova aparece na hora', sum(f['valor'] for f in fs if f['pilar'] == 'movel') == 150, fs)
t('sem reler loja, meta e gerente', not q, q)
vende(ana, s2, 70)
fs = ind.fatos(mes, HOJE)
nova = [f for f in fs if f['valor'] == 70]
t('venda de loja que ainda não estava no mapa entra com a loja certa', nova and nova[0]['loja'] == f'S{s2.pk}' and f'S{s2.pk}' in ind.lojas(), nova)
meta.meta = D('2000')
meta.save()
t('meta salva aparece na hora', ind.metas(mes)['loja'][(f'L{lm1.pk}', 'movel')] == 2000, ind.metas(mes)['loja'])
lm1.nome = 'ZZ ALFA NOVA'
lm1.save()
t('loja renomeada também', ind.lojas()[f'L{lm1.pk}']['nome'] == 'ZZ ALFA NOVA')
with transaction.atomic():
    meta.save()
    dentro = ind.versao_cadastro()
t('gravação dentro de transação renova de novo no commit', ind.versao_cadastro() != dentro)

print('Abertura de /vendas/')
vende(ana, s1, 30, qtd=3, fake=True, dias=40)
hj = timezone.localtime()
VENDA = ('vendas_venda', 'vendas_vendaproduto', 'vendas_vendaservico')
adm = User.objects.get(pk=adm.pk)
k, q = consultas(lambda: vv._indicadores(Venda.objects.all(), adm), *VENDA)
no_mes = 3 + (1 if (HOJE - timedelta(days=40)) >= mes else 0)
t('os números do topo', (k['kpi_quantidade'], k['kpi_pecas'], k['kpi_produtos'], k['kpi_servicos'], k['kpi_total'], k['kpi_delta'],
                         k['kpi_fake'], k['kpi_hoje'], k['kpi_no_mes'], k['kpi_editados'])
  == (4, 6, D('60'), D('250'), D('310'), D('20'), 1, 3, no_mes, 0), k)
t('ranking por loja e por vendedor', [(x['nome'], x['n']) for x in k['por_loja']] == [('Loja ZZ Alfa', 3), ('Loja ZZ Beta', 1)]
  and k['por_vendedor'][0]['n'] == 4, (k['por_loja'], k['por_vendedor']))
t('no máximo 9 consultas às vendas (eram 15)', len(q) <= 9, len(q))
qs = Venda.objects.filter(servicos__tipo_servico='ALTA').distinct()
t('com o filtro por serviço a conta é a mesma', vv._indicadores(qs, adm)['kpi_total'] == D('310'))
vazio = vv._indicadores(Venda.objects.none(), adm)
t('sem venda nenhuma, zero', (vazio['kpi_quantidade'], vazio['kpi_total'], vazio['kpi_pecas'], vazio['kpi_delta']) == (0, 0, 0, 0), vazio)
r = cli(ana).get('/vendas/')
t('a tela abre', r.status_code == 200 and r.context['paginator'].count == 4)

print('Tabela de preços')
TAB = {'Controle': {'base': '900', 'pix': '850', '10x': '950'}, 'Pré': {'base': '1200', 'pix': '1100'}}
TAB = {g: {vv.slv.COND_BASE: v['base'], vv.slv.COND_PIX: v['pix'], **{c: x for c, x in v.items() if c.endswith('x') and c != 'pix'}} for g, v in TAB.items()}
for i in range(60):
    ItemPreco.objects.create(categoria='SMARTPHONES' if i % 2 else 'PRODUTOS', nome=f'ZZ PRODUTO {i:02d}', valor=D(100 + i),
                             extra={'CATEGORIA': 'Smartphone' if i % 2 else 'Capa', 'MARCA': 'ZZA' if i % 3 else 'ZZB',
                                    **({'tabela': TAB, 'grupos': ['Controle', 'Pré']} if i == 1 else {})})
ItemPreco.objects.create(categoria='PLANOS', nome='ZZ PLANO', valor=D('1'))
c = cli(ana)
r = c.get('/vendas/precos/')
t('abre com 48 produtos por página', r.status_code == 200 and len(r.context['cartoes']) == 48 and r.context['encontrados'] == 60)
t('aparelhos primeiro, por nome', [x['item'].nome for x in r.context['cartoes'][:2]] == ['ZZ PRODUTO 01', 'ZZ PRODUTO 03'])
feitos = []
real = vv._resumo_de_preco
with mock.patch.object(vv, '_resumo_de_preco', lambda i: feitos.append(i.pk) or real(i)):
    _, q = consultas(lambda: c.get('/vendas/precos/'), 'vendas_itempreco')
t('monta a tabela completa só dos produtos da página', len(feitos) <= 48, len(feitos))
t('no máximo 3 consultas aos produtos', len(q) <= 3, q)
h = r.content.decode()
um = ItemPreco.objects.get(nome='ZZ PRODUTO 01')
t('a tabela do produto não vai junto na página', '<template id="tp' not in h and f'/vendas/precos/{um.pk}/tabela/' in h)
tb = c.get(f'/vendas/precos/{um.pk}/tabela/')
hb = tb.content.decode()
t('ela vem ao clicar, completa', tb.status_code == 200 and all(x in hb for x in ('Controle', 'Pré', 'R$ 900,00', 'R$ 1.100,00', 'R$ 950,00')), hb[:300])
t('quem não tem acesso a Vendas não abre a tabela', cli(fora).get(f'/vendas/precos/{um.pk}/tabela/').status_code != 200)
t('plano e produto inexistente: 404', c.get(f"/vendas/precos/{ItemPreco.objects.get(nome='ZZ PLANO').pk}/tabela/").status_code == 404)
menor = [x['item'].nome for x in c.get('/vendas/precos/?ordem=menor').context['cartoes']]
maior = [x['item'].nome for x in c.get('/vendas/precos/?ordem=maior').context['cartoes']]
t('menor preço usa o "a partir de" da tabela', menor[0] == 'ZZ PRODUTO 00' and maior[0] == 'ZZ PRODUTO 01', (menor[:2], maior[:2]))
r = c.get('/vendas/precos/?sub=smartphone&marca=ZZB')
t('categoria e marca filtram juntas', {x['item'].extra['MARCA'] for x in r.context['cartoes']} == {'ZZB'} and r.context['encontrados'] == 10, r.context['encontrados'])
t('os filtros continuam com todas as opções', dict(r.context['marcas']) == {'ZZA': 40, 'ZZB': 20} and dict(r.context['subcategorias']) == {'Smartphone': 30, 'Capa': 30}, r.context['marcas'])
r = c.get('/vendas/precos/?search=produto+07')
t('a busca continua achando', [x['item'].nome for x in r.context['cartoes']] == ['ZZ PRODUTO 07'])
ItemPreco.objects.filter(nome='ZZ PRODUTO 07').update(ativo=False)
t('produto inativado em lote some na hora', c.get('/vendas/precos/').context['encontrados'] == 59 and not c.get('/vendas/precos/?search=produto+07').context['cartoes'])

print('Clientes')
for i in range(5):
    cl = Cliente.objects.create(cpf=f'5299822470{i}', nome=f'ZZ CLIENTE {i}', qtd_vendas=i, primeira_compra=HOJE if i < 2 else HOJE - timedelta(days=400),
                                ultima_compra=HOJE if i < 3 else HOJE - timedelta(days=300))
    CompraVivoGo.objects.create(chave=f'zz{i}', tipo='P', cpf=cl.cpf, pdv='ZZ ALFA' if i < 4 else 'ZZ BETA', data_venda=HOJE)
c0 = Cliente.objects.get(cpf='52998224700')
for v in Venda.objects.filter(loja=s1):
    v.cliente = c0
    v.save()
ana = User.objects.get(pk=ana.pk)
lista = list(vc.clientes_do_usuario(ana).order_by('nome').values_list('nome', flat=True))
t('cliente com várias vendas aparece uma vez, só os da loja', lista == [f'ZZ CLIENTE {i}' for i in range(4)], lista)
c = cli(ana)
r, q = consultas(lambda: c.get('/vendas/clientes/'), 'vendas_cliente')
t('os números do topo', tuple(r.context[x] for x in ('total_base', 'kpi_novos', 'kpi_ativos', 'kpi_recorrentes')) == (4, 2, 3, 2),
  tuple(r.context[x] for x in ('total_base', 'kpi_novos', 'kpi_ativos', 'kpi_recorrentes')))
t('no máximo 3 consultas à base de clientes (eram 6)', len(q) <= 3, len(q))
_, q = consultas(lambda: c.get('/vendas/clientes/'), 'vendas_compravivogo')
t('o nome da loja no Vivo GO não é procurado de novo a cada abertura', not any('DISTINCT "vendas_compravivogo"' in x for x in q), q)
t('quem é de outra loja não abre o cliente', c.get('/vendas/clientes/52998224704/').status_code == 404
  and c.get('/vendas/clientes/52998224700/').status_code == 200)

print('As linhas da tabela saem iguais às do template antigo')
CORPO = Template(r"""{% for l in b.linhas %}<tr class="{{ l.cls }}{% if forloop.counter > 15 and not b.arvore %} pn-mais{% endif %}"{% if l.pai %} data-pai="{{ l.pai }}"{% if not b.aberta %} hidden{% endif %}{% endif %}>{% for c in l.cels %}<td class="{{ c.cls }}{% if c.al %} {{ c.al }}{% endif %}{% if c.v|slice:':2' == 'R$' %} rs{% endif %}"{% if c.tit %} title="{{ c.tit }}"{% endif %}>{% if forloop.first and l.abre %}<button type="button" class="pn-abre" data-abre="{{ l.abre }}" aria-expanded="{% if b.aberta %}true{% else %}false{% endif %}" title="Ver os CNs desta loja">{{ c.v }}</button>{% elif forloop.first and l.href %}<a href="{{ l.href }}">{{ c.v }}</a>{% elif c.img %}<img class="pn-situacao" src="{{ c.img }}" alt="" aria-hidden="true"><small class="pn-situacao-txt">{{ c.v }}</small>{% elif c.trofeu %}<img class="pn-trofeu-mini" src="{{ c.trofeu }}" alt="" aria-hidden="true">{{ c.v }}{% elif c.estrela %}{{ c.estrela }} <i class="fas fa-star pn-estrela" aria-label="vendeu todos os microindicadores"></i>{% elif c.l1 %}<span class="pn-l1">{{ c.l1 }}</span><small class="pn-l2">{{ c.l2 }}</small>{% elif c.ic %}<span class="pn-pct"><i class="fas {{ c.ic }}"></i> {{ c.v }}</span>{% else %}{{ c.v }}{% endif %}</td>{% endfor %}</tr>{% empty %}<tr><td colspan="{{ b.cols|length }}" class="vazio">{{ b.vazio }}</td></tr>{% endfor %}""")
PE = Template(r"""<tfoot><tr class="total {{ b.total.cls }}">{% for c in b.total.cels %}<td class="{{ c.cls }}{% if c.al %} {{ c.al }}{% endif %}{% if c.v|slice:':2' == 'R$' %} rs{% endif %}"{% if c.tit %} title="{{ c.tit }}"{% endif %}>{% if c.l1 %}<span class="pn-l1">{{ c.l1 }}</span><small class="pn-l2">{{ c.l2 }}</small>{% elif c.ic %}<span class="pn-pct"><i class="fas {{ c.ic }}"></i> {{ c.v }}</span>{% else %}{{ c.v }}{% endif %}</td>{% endfor %}</tr></tfoot>""")
NOVO = Template('{% load vendas_tags %}{% linhas_da_tabela b %}')
NOVO_PE = Template('{% load vendas_tags %}{% pe_da_tabela b %}')
cels = [ui.C('Loja <A> & "B"', titulo='dica "x" & <y>'), ui.P(1.2), ui.P(.8), ui.P(None), ui.V(-.1), ui.V(None), ui.C(ui.brl(1234.5)),
        ui.C2('R$ 10,00', '12%', 'ok'), ui.C(7), ui.C(''), ui.C(None), {**ui.C('x'), 'img': '/s/a.png'}, {**ui.C('1'), 'trofeu': '/s/t.png'},
        {**ui.C('n'), 'estrela': 'ANA <Z>'}]
cols = [('Quem', 'txt')] + [(f'C{i}', 'num') for i in range(len(cels) - 1)]
casos = {
    'simples': ui.tabela('T', cols, [cels, cels[::-1]], total=cels),
    'com link e classe': ui.tabela('T', cols, [{'cels': cels, 'cls': 'forte', 'href': '?a=1&b=2'}] * 17, total={'cels': cels[::-1], 'cls': 'x'}),
    'árvore fechada': {**ui.tabela('T', cols, [{'cels': cels, 'abre': 'L1'}, {'cels': cels, 'pai': 'L1'}] * 9), 'arvore': True},
    'árvore aberta': {**ui.tabela('T', cols, [{'cels': cels, 'abre': 'L1'}, {'cels': cels, 'pai': 'L1'}]), 'arvore': True, 'aberta': True},
    'vazia': ui.tabela('T', cols, [], vazio='Nada <aqui>'),
}
for nome, b in casos.items():
    x = Context({'b': b})
    t(f'corpo: {nome}', CORPO.render(x) == NOVO.render(x), (CORPO.render(x)[:400], NOVO.render(x)[:400]))
    if b['total']:
        t(f'total: {nome}', PE.render(x) == NOVO_PE.render(x), (PE.render(x)[:400], NOVO_PE.render(x)[:400]))
t('o painel usa a versão rápida', 'linhas_da_tabela' in (pathlib.Path(__file__).parent / 'templates/vendas/painel/_blocos.html').read_text())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
