"""A carga das vendas do Vivo GO em /vendas/ (29/12/2026): regras, números, onde não entram e o filtro de pilar.

Pedido: "suba todas as vendas do banco vivogo ... para o nosso sistema atual (/vendas) de todo o período" e "na busca das vendas,
tem que ter filtro de pilar". O MySQL é um dublê; banco descartável, dados fictícios; nada sai.
"""
import json
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-carga-'))
(PASTA / 'zz_vendas_carga_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-carga'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-carga-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_carga_settings'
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
from datetime import timedelta  # noqa: E402
from unittest import mock  # noqa: E402

from django.core.cache import cache  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from quadro_hc.models import Carteira  # noqa: E402
from simulator import tabela  # noqa: E402
from simulator.services import get_business_days_info  # noqa: E402
from vendas import layout_inicio as lay  # noqa: E402
from vendas.models import AcessoVendas, LayoutInicio, Venda, VendaProduto, VendaServico, VerificacaoD1  # noqa: E402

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
    u = User.objects.create_user(username=f'zz.ic.{login}', email=f'zz.ic.{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name='Teste', **kw)
    AcessoVendas.objects.create(user=u, permissoes=['modulo.ver'])
    return u


HOJE = timezone.localdate()
MES = HOJE.replace(day=1)
a, b, c = (Sector.objects.create(name=n) for n in ('Loja Zeta', 'Loja Gama', 'Loja Fora'))
ana, bia, caio, dora = gente('ana', 'Ana', sector=a), gente('bia', 'Bia', sector=a), gente('caio', 'Caio', sector=b), gente('dora', 'Dora', sector=c)
ger = gente('ger', 'Gil', sector=a, job_title='GERENTE DE VENDAS')
ger2 = gente('ger2', 'Gema', sector=b, job_title='GERENTE DE VENDAS')
coord, adm = gente('coord', 'Cora'), gente('adm', 'Adm', hierarchy='SUPERADMIN')
CommunicationGroup.objects.create(name='GERENTES', created_by=adm).members.add(ger, ger2)
Carteira.objects.create(coordenador=coord).lojas.add(a, b)
comp = Competencia.objects.create(mes=MES)
for s, n, cns in ((a, 'ZETA', (ana, bia)), (b, 'GAMA', (caio,)), (c, 'FORA', (dora,))):
    lm = LojaMeta.objects.create(nome=n, chave=n, setor=s, ativa=True, ordem=1)
    for p in ('movel', 'smartphone', 'essenciais'):
        MetaLoja.objects.create(competencia=comp, loja=lm, pilar=p, meta=D(1000))
        for u in cns:
            MetaConsultor.objects.create(competencia=comp, loja=lm, pilar=p, colaborador=u, colaborador_nome=u.get_full_name(),
                                         meta=D(500), meta_loja=D(1000))


def vende(u, nome, dias=0, aparelho=0, plano=0, delta=None, lancou=None):
    v = Venda.objects.create(loja=u.sector, pdv_nome=u.sector.name, vendedor=u, created_by=lancou or u, cliente_nome=nome,
                             data_venda=timezone.now() - timedelta(days=dias))
    if plano:
        VendaServico.objects.create(venda=v, servico='Controle ZZ', tipo_servico='ALTA', segmentacao='CONTROLE', plano_novo='Controle ZZ',
                                    valor_plano=D(plano), numero_acesso='27999990000', delta=None if delta is None else D(delta))
    if aparelho:
        VendaProduto.objects.create(venda=v, nome_produto='Galaxy ZZ', categoria_slv='aparelho', valor_venda=D(aparelho), qtde=1, serial=f'Z{v.pk}')
    return v


def cli(u):
    x = Client()
    x.force_login(u)
    return x


print('A CARGA')
from vendas import carga_vivogo as cg  # noqa: E402

User.objects.filter(pk=ana.pk).update(cpf='111.444.777-35')
ONTEM, AN = HOJE - timedelta(days=1), ind.um_ano_antes(HOJE - timedelta(days=1))
PASSADO = MES - timedelta(days=1)                    # o último dia do mês passado
S0 = dict(quando=None, uf='ES', servico='Alta', tecnico='Alta Controle', plano='Controle ZZ', valor=D(50), antigo='', valor_antigo=None, tipo_plano='Controle',
          vendedor='ANA TESTE', cpf_vendedor='111.444.777-35', acesso='27999990000', portado='', operadora='', doc='529.982.247-25', cliente='CLIENTE ZZ',
          receita=D(50), status='Confirmado', pilar='Móvel', iccid='', protocolo=None, instalacao=None, pdv='ZETA')
P0 = dict(quando=None, uf='ES', tipo='Aparelho', subcategoria='', nome='Galaxy ZZ', tecnico='', cor='', marca='', sku='S1', serial='IMEI1', custo=D(700), qtde=1,
          valor=D(1000), plano='', tabela='', vendedor='ANA TESTE', cpf_vendedor='111.444.777-35', doc='529.982.247-25', cliente='CLIENTE ZZ',
          pilar='Smartphone', pdv='ZETA')
s = lambda n, dia, **k: {**S0, 'venda': n, 'dia': dia, **k}  # noqa: E731
p = lambda n, dia, **k: {**P0, 'venda': n, 'dia': dia, **k}  # noqa: E731
SERV = [
    s(1, ONTEM, quando=datetime.combine(ONTEM, datetime.min.time().replace(hour=15, minute=20))), s(1, ONTEM, servico='Seguro', tecnico='Seguro Celular', plano='Seguro ZZ', receita=D(20), valor=D(20), pilar='Seguros', tipo_plano=''),
    s(2, ONTEM, pdv='LOJA QUE FECHOU', vendedor='FULANO SEM CADASTRO', cpf_vendedor='000.000.000-00', doc='390.533.447-05', receita=D(70)),
    s(3, ONTEM, tecnico='Alta Banda Larga', plano='Vivo Fibra 600', tipo_plano='Fixa', pilar='Fixa', receita=D(100), doc='168.995.350-09'),
    s(4, ONTEM, servico='SVA', tecnico='SVA', plano='Disney', pilar='SVA', receita=D(30), tipo_plano='', doc='168.995.350-09'),
    s(5, ONTEM, servico='Troca de SimCard', tecnico='Troca de SimCard', plano='', pilar='', receita=D(0), doc='168.995.350-09'),
    s(6, ONTEM, doc='111.222.333-96', receita=D(999)),                       # já lançada no portal
    s(7, ONTEM, doc='222.333.444-05', receita=D(888)),                       # serviço que já veio do relatório da Montserrat
    s(8, ONTEM, servico='Migração', tecnico='Migração', antigo='Pré Pago', valor_antigo=None, receita=D(60), valor=D(60), portado='27988887777', operadora='CLARO', doc='390.533.447-05'),
    s(9, PASSADO, receita=D(40)), s(10, AN, receita=D(25)), s(11, date(2025, 7, 1), status='', receita=D(10), pilar='Erro', servico='Seguro', tipo_plano=''),
]
PROD = [p(1, ONTEM), p(12, ONTEM, tipo='Acessórios', nome='Película ZZ', pilar='Essenciais', qtde=3, valor=D('90.00'), serial='', doc='168.995.350-09'),
        p(13, ONTEM, tipo='Sim Card Estoque Avançado', nome='SIMCARD ZZ', pilar='Smartphone', valor=D(10), serial='ICC1', doc='168.995.350-09'),
        p(14, ONTEM, tipo='Eletrônicos', nome='Fone ZZ', pilar='Eletrônicos', valor=D(200), serial='', doc='168.995.350-09'),
        p(7, ONTEM, nome='Capa ZZ', tipo='Acessórios', pilar='Essenciais', valor=D(50), serial='', doc='222.333.444-05')]


class Cursor:
    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def execute(self, sql, args):
        self.linhas = [r for r in (SERV if 'vendas_servicos' in sql else PROD) if args[0] <= r['dia'] < args[1]]

    def fetchall(self):
        return self.linhas


conn = mock.Mock(cursor=Cursor)
t('só as condições pedidas', "Venda_ativa = '1' AND Status IS NULL" in cg.SQL_SERVICOS and "`Status_do_Serviço` = 'Confirmado'" in cg.SQL_SERVICOS
  and "venda_ativa = '1'" in cg.SQL_PRODUTOS and "COALESCE(`Status_do_Serviço`, '') = '' AND data_da_venda < %s" in cg.SQL_SERVICOS)
t('só lê o Vivo GO', not any(x in (cg.SQL_SERVICOS + cg.SQL_PRODUTOS).upper() for x in ('INSERT INTO', 'UPDATE ', 'DELETE ')))
do_portal = Venda.objects.create(loja=a, pdv_nome=a.name, vendedor=bia, created_by=bia, cliente_nome='JÁ AQUI', cliente_cpf='111.222.333-96', data_venda=timezone.now() - timedelta(days=2))
VendaServico.objects.create(venda=do_portal, servico='Controle ZZ', tipo_servico='ALTA', segmentacao='CONTROLE', valor_plano=D(45), numero_acesso='1')
from vendas.importar_servicos import MARCA  # noqa: E402
rel = Venda.objects.create(loja=a, pdv_nome=a.name, vendedor=ana, created_by=ana, cliente_nome='MONTSERRAT', cliente_cpf='222.333.444-05',
                           data_venda=timezone.now() - timedelta(days=1), observacao=f'{MARCA} (venda nº 7).')
antes = Venda.objects.count()
total, apoio = cg.carregar(diz=lambda _s: None, conn=conn)
t('sem --gravar só conta', Venda.objects.count() == antes and total['vendas'] == 13, dict(total))
t('conta o que já está no portal e o do relatório', total['no_portal'] == 1 and total['no_portal_valor'] == 999 and total['servicos_do_relatorio'] == 1, dict(total))
total, apoio = cg.carregar(valendo=True, diz=lambda _s: None, conn=conn)
v = {x.id_vivogo: x for x in Venda.objects.filter(origem='VIVOGO')}
t('grava uma venda por número do Vivo GO', sorted(v) == [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14] and total['gravadas'] == 13, sorted(v))
t('a que já estava no portal fica a do portal', 6 not in v and Venda.objects.filter(cliente_cpf='111.222.333-96').count() == 1)
t('a do relatório da Montserrat recebe só os produtos', v[7].servicos.count() == 0 and v[7].produtos.count() == 1)
t('serviços e produtos da mesma venda ficam juntos', v[1].servicos.count() == 2 and v[1].produtos.count() == 1 and v[1].tipo_venda == 'Produto + Serviço')
t('loja, vendedor e hora', (v[1].loja_id, v[1].vendedor_id, v[1].vendedor_nome) == (a.pk, ana.pk, '') and timezone.localtime(v[1].data_venda).strftime('%d %H:%M') == f'{ONTEM:%d} 15:20')
t('sem loja e sem cadastro: guarda os nomes', (v[2].loja_id, v[2].pdv_nome, v[2].vendedor_id, v[2].quem_vendeu) == (None, 'LOJA QUE FECHOU', None, 'FULANO SEM CADASTRO'))
t('o valor do item vira o da unidade', v[12].produtos.get().valor_venda == 30 and v[12].produtos.get().qtde == 3)
m = v[8].servicos.get()
t('migração: plano anterior, delta e portabilidade', (m.plano_anterior_nome, m.delta, m.portabilidade, m.operadora_origem) == ('Pré-pago', D(60), True, 'CLARO'), (m.plano_anterior_nome, m.delta, m.operadora_origem))
t('"Erro" de antes de 30/07/2025 vai pelo tipo', v[11].servicos.get().tipo_servico == 'SEGURO')
antes = Venda.objects.count()
total, _x = cg.carregar(valendo=True, diz=lambda _s: None, conn=conn)
t('repetir não duplica', Venda.objects.count() == antes and total['gravadas'] == 0 and total['ja_carregadas'] == 13, dict(total))
SERV.append(s(99, HOJE))
total, _x = cg.carregar(diz=lambda _s: None, conn=conn)
t('hoje fica de fora: só dia fechado', total['vendas'] == 13, dict(total))

print('OS NÚMEROS')
fs = ind.fatos(MES, HOJE) if ONTEM >= MES else ind.fatos(ONTEM.replace(day=1), HOJE)
por = {k: x['valor'] for k, x in ind.somar(fs).items()}
t('os pilares somam portal e Vivo GO', por == {'movel': 50 + 70 + 60 + 45, 'seguros': 20, 'fixa': 100, 'sva': 30, 'smartphone': 1010, 'essenciais': 90 + 50, 'eletronicos': 200}, por)
t('a loja e o vendedor vão junto', {f['loja'] for f in fs if f['venda'] == v[1].pk} == {ind.loja_do_setor()[a.pk]} and {f['vend'] for f in fs if f['venda'] == v[1].pk} == {ana.pk},
  [(f['loja'], f['vend'], f['pilar']) for f in fs if f['venda'] == v[1].pk])
ini = ONTEM.replace(day=1)
r = {k: (round(x['valor'], 2), x['n']) for k, x in ind.somar(ind.resumidos(ini, HOJE)).items()}
t('o resumo dá o mesmo que item por item', r == {k: (round(x['valor'], 2), x['n']) for k, x in ind.somar(ind.fatos(ini, HOJE)).items()}, r)
t('e num pedaço do mês também', {k: x['valor'] for k, x in ind.somar(ind.resumidos(ONTEM, ONTEM)).items()} == {k: x['valor'] for k, x in ind.somar(ind.fatos(ONTEM, ONTEM)).items()})
c = ind.clientes_do_periodo(ini, HOJE)
t('clientes do período', sum(x['valor'] for x in c) == sum(f['valor'] for f in ind.fatos(ini, HOJE) if f['cli']) and len({x['cli'] for x in c}) == len({f['cli'] for f in ind.fatos(ini, HOJE) if f['cli']}))
for pilar, _rot in ind.PILARES:
    no_filtro = set(Venda.objects.filter(ind.vendas_do_pilar(pilar)).values_list('pk', flat=True))
    nos_fatos = {f['venda'] for f in ind.fatos(date(2023, 10, 1), HOJE) if f['pilar'] == pilar}
    t(f'filtro de pilar igual ao cartão: {pilar}', no_filtro == nos_fatos and nos_fatos, (no_filtro, nos_fatos))
i7 = v[4].servicos.get()
i7.valor_plano, i7.receita = D(35), D(35)
i7.save()
t('corrigir uma venda do Vivo GO muda o número', ind.somar(ind.fatos(ini, HOJE))['sva']['valor'] == 35, ind.somar(ind.fatos(ini, HOJE))['sva']['valor'])

print('ONDE ELAS NÃO ENTRAM')
import contagem_caixa.vendas_portal as cx  # noqa: E402
from vendas import d1 as dd  # noqa: E402
from vendas import slv  # noqa: E402
nossas = {x.pk for x in v.values()}
t('Auditoria D-1', not nossas & set(dd.vendas_entre(ini, HOJE).values_list('pk', flat=True)))
t('nenhuma tem pagamento: caixa e financeiro não mudam', not Venda.objects.filter(pk__in=nossas, pagamentos__isnull=False).exists() and 'do_portal()' in open(cx.__file__, encoding='utf-8').read())
h = cli(adm).get('/vendas/historico/').content.decode()
t('histórico de lançamentos', not any(f'/vendas/{x}/' in h for x in nossas))
r = pn.verificacoes(ini, HOJE)
t('Conferência do Painel', not nossas & set(r) and all(f['d1'] != 'VIVOGO' for f in pn._do_portal(ind.fatos(ini, HOJE))))

print('A TELA')
pagina = lambda u, **q: cli(u).get('/vendas/', q)  # noqa: E731
r = pagina(adm)
h = r.content.decode()
t('a lista traz as duas origens, com o número do Vivo GO', r.context['paginator'].count == Venda.objects.count() and 'Vivo GO 12' in h and 'FULANO SEM CADASTRO' in h)
t('sem filtro a lista não soma tudo', 'kpi_total' not in r.context)
r = pagina(adm, pilar='fixa')
t('o filtro de pilar, com a soma', [x.id_vivogo for x in r.context['vendas']] == [3] and 'name="pilar"' in r.content.decode() and '<option value="fixa" selected>' in r.content.decode() and 'kpi_total' in r.context)
t('pilar que não existe não filtra', pagina(adm, pilar='x;drop').context['paginator'].count == Venda.objects.count())
t('busca pelo número do Vivo GO e pelo vendedor sem cadastro', 3 in {x.id_vivogo for x in pagina(adm, search='3').context['vendas']} and [x.id_vivogo for x in pagina(adm, search='FULANO').context['vendas']] == [2])
t('o consultor vê as dele de antes', {x.id_vivogo for x in pagina(ana).context['vendas']} >= {1, 3, 9, 10} and 2 not in {x.id_vivogo for x in pagina(ana).context['vendas']})
h = cli(adm).get(f'/vendas/{v[2].pk}/').content.decode()
t('o detalhe diz de onde veio', 'trazida do Vivo GO (venda nº 2)' in h and 'FULANO SEM CADASTRO' in h)
r = pagina(ana).context['abertura']['quadros']['crescimento']
t('mês contra mês e ano contra ano saem das vendas antigas', r['axa']['antes'] == 'R$ 25,00' or AN > ind.um_ano_antes(HOJE) or AN.month != HOJE.month, r)
from unittest import mock as _mock  # noqa: E402

r = cli(adm).get('/vendas/', {'export': 'csv', 'tipo': 'produto', 'pilar': 'smartphone'})
t('exporta com as vendas do Vivo GO', r.status_code == 200 and 'attachment' in r['Content-Disposition'])
with _mock.patch('vendas.views.LIMITE_EXPORTAR', 1):
    r = cli(adm).get('/vendas/', {'export': 'xlsx', 'tipo': 'servico', 'date_from': '2023-10-01'}, follow=True)
t('arquivo grande demais avisa e volta com o filtro', r.redirect_chain == [('/vendas/?date_from=2023-10-01', 302)] and 'Escolha um período menor' in r.content.decode(), r.redirect_chain)
t('data impossível na URL não derruba a tela', pagina(adm, date_from='2026-02-31').status_code == 200)
r = cli(adm).get('/vendas/painel/evolutivo/')
t('as páginas do Painel abrem com a carga', all(cli(adm).get(f'/vendas/painel/{x}/').status_code == 200 for x in ('', 'evolutivo', 'historico', 'operacoes', 'conferencia', 'resultados', 'detalhado-fixas') if x))

print(f'\n{ok} ok / {fail} falhas')
sys.exit(1 if fail else 0)
