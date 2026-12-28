"""/vendas/resultado/: "Ver Projeção" (comissão do pilar) e "Indicadores de desempenho"; Vendas como botão no menu.

Pedido (28/12/2026): "Ao lado de "Ver detalhes", deve ter um botão "Ver Projeção", que deve ser para ver a projeção de
comissão daquele pilar para aquele vendedor" + "Incluir indicadores de desempenho". Banco descartável, dados fictícios;
nada sai. O cálculo do Simulador é trocado por números inventados.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-res-proj-'))
(PASTA / 'zz_vendas_res_proj_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-res-proj'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-res-proj-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_res_proj_settings'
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
import re  # noqa: E402
from datetime import timedelta  # noqa: E402
from unittest import mock  # noqa: E402

from django.core.cache import cache  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from quadro_hc.models import Carteira  # noqa: E402
from simulator import tabela  # noqa: E402
from simulator.services import get_business_days_info  # noqa: E402
from vendas import desempenho_indicadores as di  # noqa: E402
from vendas import projecao_comissao as pc  # noqa: E402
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


def gente(login, nome, **kw):
    u = User.objects.create_user(username=f'zz.pj.{login}', email=f'zz.pj.{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name='Teste', **kw)
    AcessoVendas.objects.create(user=u, permissoes=['modulo.ver'])
    return u


HOJE = timezone.localdate()
MES = HOJE.replace(day=1)
a, b = Sector.objects.create(name='Loja Zeta'), Sector.objects.create(name='Loja Gama')
ana, bia, caio = gente('ana', 'Ana', sector=a), gente('bia', 'Bia', sector=a), gente('caio', 'Caio', sector=b)
ger = gente('ger', 'Gil', sector=a, job_title='GERENTE DE VENDAS')
coord = gente('coord', 'Cora')
adm = gente('adm', 'Adm', hierarchy='SUPERADMIN')
CommunicationGroup.objects.create(name='GERENTES', created_by=adm).members.add(ger)
Carteira.objects.create(coordenador=coord).lojas.add(a)
comp = Competencia.objects.create(mes=MES)
for s, n, cns in ((a, 'ZETA', (ana, bia)), (b, 'GAMA', (caio,))):
    lm = LojaMeta.objects.create(nome=n, chave=n, setor=s, ativa=True, ordem=1)
    for p in ('movel', 'smartphone', 'essenciais'):
        MetaLoja.objects.create(competencia=comp, loja=lm, pilar=p, meta=D(1000))
        for u in cns:
            MetaConsultor.objects.create(competencia=comp, loja=lm, pilar=p, colaborador=u, colaborador_nome=u.get_full_name(),
                                         meta=D(500), meta_loja=D(1000))


def vende(u, dias=0, aparelho=0, capa=0, plano=0):
    v = Venda.objects.create(loja=u.sector, pdv_nome=u.sector.name, vendedor=u, created_by=u, cliente_nome='ZZ CLIENTE',
                             data_venda=timezone.now() - timedelta(days=dias))
    if plano:
        VendaServico.objects.create(venda=v, servico='Controle ZZ', tipo_servico='ALTA', segmentacao='CONTROLE', plano_novo='Controle ZZ',
                                    valor_plano=D(plano), numero_acesso='27999990000')
    if aparelho:
        VendaProduto.objects.create(venda=v, nome_produto='Galaxy ZZ', categoria_slv='aparelho', valor_venda=D(aparelho), qtde=1, serial=f'Z{v.pk}')
    if capa:
        VendaProduto.objects.create(venda=v, nome_produto='Fone ZZ', categoria_slv='eletronico', valor_venda=D(capa), qtde=1)
    return v


vende(ana, aparelho=1000, capa=100)
vende(ana, aparelho=500)
vende(ana, plano=50)
vende(caio, plano=70)
ind.tocar()


def simulado(ganhos, extras=None):
    linhas = [{'key': k, 'label': k, 'total_with_pdv': v, 'meta': 100.0, 'proj': pj, 'attainment': pj / 100,
               'commission_rate': 0.0777, 'premium_rate': 0.0555} for k, v, pj in ganhos]
    return {'rows': linhas, 'totals': {'ganho_total': sum(x['total_with_pdv'] for x in linhas) + sum((extras or {}).values()), **(extras or {})}}


print('O CÁLCULO DO SIMULADOR GUARDA O VALOR POR PILAR')
real = simulado([('movel', 10.0, 40), ('smartphones', 111.11, 60), ('essenciais', 5.0, 20)])
proj = simulado([('movel', 10.0, 40), ('smartphones', 222.22, 120), ('essenciais', 9.0, 50)], {'hunter2': 33.33})
pil = tabela.por_pilar(real, proj)
t('todos os pilares, inclusive o que não muda', set(pil) == {'movel', 'smartphones', 'essenciais'}, pil)
t('garantido e projetado', (pil['smartphones']['realizado'], pil['smartphones']['projecao']) == (111.11, 222.22), pil)
t('não leva fator nenhum', 'rate' not in str(pil) and '0.0777' not in str(pil), pil)
t('bônus que só entra na projeção', tabela.por_extra(real, proj) == [{'label': 'Hunter II', 'realizado': 0.0, 'projecao': 33.33}])
t('simulação com erro não derruba', tabela.por_pilar({'error': 'x'}, None) == {})
with mock.patch.object(tabela, '_simular', side_effect=[real, proj]):
    linha = tabela._linha({'user': ana, 'role': 'consultor'}, {})
t('a linha da tabela sai com pilares e bônus', linha['pilares'] == pil and len(linha['extras']) == 1)


def linha_de(u, papel, k=1.0, **mais):
    r = {kk: v * k for kk, v in (('realizado', 126.11), ('projecao', 274.55))}
    return {'id': u.pk, 'name': u.get_full_name(), 'role_key': papel, 'sector_id': u.sector_id, 'has_data': True, **r,
            'pilares': {n: {**v, 'realizado': v['realizado'] * k, 'projecao': v['projecao'] * k} for n, v in pil.items()},
            'extras': linha['extras'], **mais}


def guarda(linhas):
    cache.set(tabela.DATASET_KEY, {'rows': linhas, 'generated_at': timezone.now(), 'built_on': HOJE, 'du': get_business_days_info()}, 600)


guarda([linha_de(ana, 'consultor'), linha_de(bia, 'consultor', 2), linha_de(caio, 'consultor', 3), linha_de(ger, 'gerente', 4)])


def cli(u):
    c = Client()
    c.force_login(u)
    return c


def abre(u, **q):
    return cli(u).get('/vendas/resultado/', q)


def corpo(u, **q):
    return abre(u, **q).content.decode()


print('O BOTÃO')
h = corpo(ana)
t('um "Ver Projeção" por cartão de pilar, junto do "Ver detalhes"', h.count('data-projecao="') == h.count('<summary>Ver detalhes') == 7,
  (h.count('data-projecao="'), h.count('<summary>Ver detalhes')))
t('a janela e o script estão na página', 'id="pjcJanela"' in h and 'vendas/projecao.js' in h)
t('a atualização sozinha traz o botão também', 'data-projecao="movel"' in cli(ana).get('/vendas/resultado/', headers={'X-Painel-Parcial': '1'}).content.decode())
passado = (MES - timedelta(days=1)).isoformat()
h = corpo(ana, data=passado)
t('mês passado: sem o botão', 'data-projecao' not in h and 'pjcJanela' not in h)
t('e o endereço avisa', 'só para o mês corrente' in corpo(ana, data=passado, projecao='movel'))
t('o Painel Diário continua sem o botão', 'data-projecao' not in cli(adm).get('/vendas/painel/resultados/').content.decode())
t('a abertura de Vendas também', 'data-projecao' not in cli(ana).get('/vendas/').content.decode())

print('A JANELA DO VENDEDOR')
h = corpo(ana, projecao='smartphone')
t('só o miolo da janela', 'pjc-caixa' in h and '<html' not in h)
t('projeção, garantido e o que falta ganhar', all(x in h for x in ('R$ 222,22', 'R$ 111,11')) and 'Ainda pode ganhar' in h)
t('% da meta do Simulador', '120%' in h)
t('os outros pilares, o bônus e o total', 'data-pjc-pilar="movel"' in h and 'Hunter II' in h and 'R$ 274,55' in h)
t('não aparece fator', '7,77' not in h and '0.0777' not in h and '5,55' not in h)
t('não aparece a de mais ninguém', 'Bia' not in h and 'R$ 444,44' not in h)
t('pedir outro vendedor na URL não muda nada', 'R$ 222,22' in corpo(ana, projecao='smartphone', cn=bia.pk) and 'R$ 444,44' not in corpo(ana, projecao='smartphone', cn=bia.pk))
t('pilar que não conta para a pessoa', 'não entra na conta' in corpo(ana, projecao='sva'))
t('pilar inventado abre a tela normal', '<html' in corpo(ana, projecao='zz'))

print('GERENTE, COORDENADOR E SUPERADMIN')
h = corpo(ger, projecao='smartphone')
t('gerente: a dele e a lista da loja', 'A sua neste pilar' in h and 'R$ 888,88' in h and 'Ana Teste' in h and 'Bia Teste' in h, h[:1500])
t('gerente: soma dos vendedores, sem a dele', 'R$ 666,66' in h)
t('gerente: ninguém de outra loja', 'Caio' not in h)
t('gerente: da maior para a menor', h.find('Bia Teste') < h.find('Ana Teste'))
h = corpo(ger, projecao='smartphone', cn=ana.pk)
t('gerente: abre um vendedor', 'R$ 222,22' in h and 'Todos os pilares' in h)
h = corpo(ger, projecao='smartphone', cn=caio.pk)
t('gerente: vendedor de fora é ignorado', 'Caio' not in h and 'R$ 666,66' in h)
h = corpo(adm, projecao='smartphone')
t('superadmin: a rede', all(n in h for n in ('Ana Teste', 'Bia Teste', 'Caio Teste')) and 'R$ 1.333,32' in h, re.findall(r'R\$ [\d.,]+', h)[:6])
with mock.patch('users.commission_views.pode_ver_comissionamento', return_value=False):
    h = corpo(coord, projecao='smartphone')
t('quem não vê comissão no Simulador não vê aqui', 'R$' not in h and 'não está liberada' in h, h[-900:])

print('CÁLCULO AINDA NÃO PRONTO')
antiga = linha_de(ana, 'consultor')
antiga.pop('pilares')
guarda([antiga])
cache.delete(f'{tabela.DATASET_KEY}_pilares')
with mock.patch.object(tabela, '_recalcular_em_segundo_plano') as rec:
    h = corpo(ana, projecao='movel')
    corpo(ana, projecao='movel')
t('cálculo antigo, sem pilar: avisa e pede outro uma vez só', 'sendo calculada' in h and 'data-espera' in h and rec.call_count == 1, rec.call_count)
cache.delete(tabela.DATASET_KEY)
with mock.patch.object(tabela, '_recalcular_em_segundo_plano') as rec:
    h = corpo(ana, projecao='movel')
t('sem cálculo nenhum: avisa', 'sendo calculada' in h and rec.called)

print('INDICADORES DE DESEMPENHO')
h = corpo(ana)
t('o bloco aparece', 'Indicadores de desempenho' in h)
ctx = pn.Ctx(HOJE, ind.Recorte(cn=ana.pk), hoje=HOJE, quem=ana)
m = di.medir(ctx.fs_mes)
t('3 vendas, 1.650 de valor', (m['vendas'], round(m['valor'])) == (3, 1650), m)
t('ticket por venda', round(m['ticket']) == 550, m)
t('attach: 1 de 2 aparelhos', (m['com_attach'], m['aparelhos'], m['attach']) == (1, 2, .5), m)
k = {i['rot']: i for i in di.indicadores(ctx)[0]['itens']}
t('os 8 números do vendedor', len(k) == 8, list(k))
t('posição na rede e na loja', '1º de' in k['Pontuação BSC']['sub'] and 'na loja' in k['Pontuação BSC']['sub'], k['Pontuação BSC'])
t('vendeu hoje: zero dias parado', k['Dias seguidos sem venda']['val'] == '0' and k['Dias seguidos sem venda']['cor'] == 'ok')
t('sem mês anterior não inventa variação', k['Vendido contra o mês anterior']['val'] == '—' and 'sem base' in k['Ticket médio por venda']['sub'])
h = corpo(ger)
t('gerente: tabela por vendedor da loja dele', 'Desempenho por CN' in h and 'Bia Teste'.upper() in h.upper() and 'CAIO' not in h.upper())
b = di.indicadores(pn.Ctx(HOJE, ind.Recorte(loja=ind.loja_do_setor()[a.pk]), hoje=HOJE, quem=ger))
k = {i['rot']: i['val'] for i in b[0]['itens']}
t('loja: Bia está parada', k['CNs parados'] == '1 de 2', k)
t('quem não tem venda não quebra a tabela', len(b[1]['linhas']) == 2, b[1]['linhas'])
t('rede inteira abre', abre(adm).status_code == 200 and 'Pontuação BSC' not in str(di.indicadores(pn.Ctx(HOJE, ind.Recorte(), hoje=HOJE))[0]))
with mock.patch('vendas.desempenho_indicadores.medir', side_effect=RuntimeError('zz')), mock.patch('vendas.meu_resultado.logger'):
    r = abre(ana)
t('se a conta falhar, a tela abre sem o bloco', r.status_code == 200 and 'Indicadores de desempenho' not in r.content.decode())
r = abre(ana, formato='pdf')
t('o PDF sai com o bloco novo', r.status_code == 200 and r.content[:4] == b'%PDF', r.get('Content-Type'))

print('MENU')
h = corpo(ana)
menu = h[h.find('id="sidebar"'):h.find('rc-favoritos-dados')]
t('Vendas é um link só para /vendas/', 'href="/vendas/" data-rota="/vendas/"' in menu and 'vendas-menu' not in menu)
t('nenhuma parte de Vendas solta no menu', not re.findall(r'href="/vendas/[a-z]', menu), re.findall(r'href="/vendas/[a-z][^"]*', menu))
t('quem não pode abrir Acessos nem a Auditoria D-1 não recebe esses endereços', '/vendas/acessos/' not in menu and '/vendas/d1/' not in menu)
t('Parciais liberadas para todos (28/12/2026)', '/vendas/parciais/' in menu)
h = corpo(adm)
menu = h[h.find('id="sidebar"'):h.find('rc-favoritos-dados')]
t('favorito antigo (Painel, Lançar venda) cai no botão', '/vendas/painel/' in menu and '/vendas/nova/' in menu)

print(f'\n{ok} ok / {fail} falhas')
sys.exit(1 if fail else 0)
