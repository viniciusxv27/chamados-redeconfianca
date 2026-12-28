"""BSC com detalhe, Matinal com ofertas e comissão, contestação e CRM/VI no Painel Diário (23/12/2026).

Pedido: no BSC "ao clicar na linha da tabela, mostrar a meta do mês, realizado e a meta com gap"; na Matinal "expandir cada
pilar ... resumo ... e algumas ofertas da vivo" e "uma coluna com o real (R$) já garantido na comissão e uma coluna com a
projeção (R$)"; na Conferência "clicar na linha e contestar a venda, abrindo automaticamente um chamado para ilha de
qualidade"; em CRM e VI "as vendas são registradas pelo setor ilha de qualidade".

Sqlite descartável, dados inventados. O simulador entra pelo cache; nenhum aviso sai.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-bsc-mat-'))
(PASTA / 'zz_vendas_bsc_mat_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-bsc-mat'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-bsc-mat-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_bsc_mat_settings'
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
from unittest import mock  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from assistente.models import ItemConteudo, RoboConteudo  # noqa: E402
from gestao_metas.models import Competencia, LojaMeta, MetaConsultor, MetaLoja  # noqa: E402
from tickets.models import Category, Ticket, TicketLog  # noqa: E402
from users.models import Sector  # noqa: E402
from vendas import indicadores as ind  # noqa: E402
from vendas import ofertas  # noqa: E402
from vendas import painel as pn  # noqa: E402
from vendas.indicadores import Recorte  # noqa: E402
from vendas.models import AcessoVendas, CompraVivoGo, Venda, VendaProduto, VendaServico  # noqa: E402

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
loja = Sector.objects.create(name='Loja ZZ Um')
outra = Sector.objects.create(name='Loja ZZ Dois')
ilha = Sector.objects.create(name='Ilha de Qualidade')
lm = LojaMeta.objects.create(nome='ZZ Um', chave='ZZUM', setor=loja, ativa=True, ordem=1)
lm2 = LojaMeta.objects.create(nome='ZZ Dois', chave='ZZDOIS', setor=outra, ativa=True, ordem=2)


def pessoa(nome, setor=None, **k):
    return User.objects.create_user(username=f'zz.{nome.lower()}', email=f'zz.{nome.lower()}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome, last_name='ZZ', sector=setor, **k)


admin = pessoa('Adm', hierarchy='SUPERADMIN')
vend = pessoa('Vera', loja, job_title='CONSULTOR DE VENDAS')
dois = pessoa('Davi', outra, job_title='CONSULTOR DE VENDAS')
ger = pessoa('Gina', loja, job_title='GERENTE DE VENDAS')
oper = pessoa('Olga', loja, job_title='GERENTE OPERACIONAL')
quali = pessoa('Quela', ilha, job_title='AUXILIAR DE BKO')
fora = pessoa('Fora', outra, job_title='AUXILIAR ADMINISTRATIVO')
AcessoVendas.objects.create(user=fora, permissoes=['modulo.ver', 'painel.ver'])
AcessoVendas.objects.create(user=vend, permissoes=['modulo.ver', 'painel.ver'])
comp = Competencia.objects.create(mes=date(2026, 12, 1))
for loja_meta in (lm, lm2):
    for pilar, meta in (('movel', '1400'), ('fixa', '14'), ('seguros', '300'), ('sva', '200'), ('smartphone', '2000'),
                        ('eletronicos', '500'), ('essenciais', '400')):
        MetaLoja.objects.create(competencia=comp, loja=loja_meta, pilar=pilar, meta=D(meta), nova_meta=14 if pilar == 'fixa' else None)
MetaConsultor.objects.create(competencia=comp, loja=lm, pilar='movel', colaborador=vend, colaborador_nome='Vera ZZ',
                             meta=D('700'), meta_loja=D('1400'))


def quando(d, hora=10):
    return timezone.make_aware(datetime.combine(d, datetime.min.time()).replace(hour=hora))


def venda(d, quem, setor, cpf='52998224725'):
    return Venda.objects.create(loja=setor, pdv_nome=setor.name, vendedor=quem, created_by=quem,
                                cliente_nome='Cliente ZZ', cliente_cpf=cpf, data_venda=quando(d))


def servico(v, valor, seg='CONTROLE', nome='Controle 20GB'):
    return VendaServico.objects.create(venda=v, servico=nome, tipo_servico='ALTA', segmentacao=seg, plano_novo=nome,
                                       valor_plano=D(valor), numero_acesso='27999887766')


v1 = venda(REF, vend, loja)
s1 = servico(v1, '100.00')
prod1 = VendaProduto.objects.create(venda=v1, nome_produto='Galaxy A15', categoria_slv='aparelho', valor_venda=D('1500.00'), qtde=1,
                                    serial='SER-ZZ-1')
v2 = venda(REF, dois, outra)
servico(v2, '90.00')
# As vendas da Ilha: uma com parceiro IND no Vivo GO, uma com vendedor da rede e uma sem par.
CPF_VI, CPF_CRM, CPF_SEM = '11144477735', '12345678909', '98765432100'
vi1 = venda(REF, quali, ilha, CPF_VI)
servico(vi1, '55.00')
crm1 = venda(REF, quali, ilha, CPF_CRM)
servico(crm1, '44.00')
crm2 = venda(REF, quali, ilha, CPF_SEM)
servico(crm2, '33.00')


def vivogo(chave, cpf, dia, quem):
    CompraVivoGo.objects.create(chave=chave, tipo='servico', id_venda=chave, data_venda=dia, cpf=cpf, pdv='SEDE ADMINISTRATIVA', vendedor=quem,
                                qtd=1, receita=D('1'))


vivogo('a1', CPF_VI, date(2026, 12, 8), 'IND-000099 - PARCEIRO ZZ')
vivogo('a2', CPF_CRM, date(2026, 12, 8), 'CARLA CRM ZZ')
vivogo('a3', CPF_SEM, date(2026, 7, 1), 'IND-000099 - PARCEIRO ZZ')     # longe demais: não é esta venda
ind.tocar()

cli = Client()
cli.force_login(admin)


def abre(pagina, c=cli, **q):
    return c.get(f'/vendas/painel/{pagina}/', {'data': REF.isoformat(), **q})


def texto(resp):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', resp.content.decode()))


print('BSC: o detalhe da linha')
for visao in ('cn', 'loja', 'coordenacao'):
    r = abre('bsc', visao=visao)
    h = r.content.decode()
    t(f'{visao}: abre', r.status_code == 200, r.status_code)
    t(f'{visao}: a linha tem o detalhe fechado', 'class="pn-det-lin' in h and re.search(r'<tr class="pn-det-lin[^>]*hidden', h) is not None)
    t(f'{visao}: o nome vira botão', 'data-abre-det=' in h and 'aria-expanded="false"' in h)
    t(f'{visao}: meta do mês, realizado e meta com GAP', all(x in h for x in ('Meta do mês', 'Realizado', 'Meta do dia com GAP')))
ctx = pn.Ctx(REF, Recorte(), hoje=HOJE)
tb = [b for b in pn.p_bsc(ctx, 'cn') if b['tipo'] == 'tabela'][0]
linha = next(l for l in tb['linhas'] if 'Vera' in str(l['cels'][1]['v']) or 'VERA' in str(l['cels'][1]['v']))
mov = next(x for x in linha['det']['linhas'] if x[0] == 'Móvel')
c = next(r for r in ctx.resumo('cn') if r['chave'] == vend.pk)['c']['movel']
from vendas.painel_ui import val  # noqa: E402
t('os números são os do painel', mov[1:3] == ['R$ 700,00', 'R$ 100,00'] and val('movel', c['gap_min']) in mov, mov)
t('pilar sem meta diz isso', next(x for x in linha['det']['linhas'] if x[0] == ind.ROTULO['seguros'])[1] == 'sem meta')
r = abre('bsc', visao='cn', de='2026-12-01', ate='2026-12-09')
t('no período, fala em meta do período e não inventa GAP', 'Meta do período' in r.content.decode() and 'com GAP' not in r.content.decode())
t('PDF do BSC continua saindo', abre('bsc', visao='cn', formato='pdf')['Content-Type'] == 'application/pdf')

print('Matinal: situação e ofertas de cada pilar')
robo = RoboConteudo.objects.create(fonte='CONTEUDOS_VIVO')


def materia(chave, titulo, secao='Ofertas Vigentes', resumo='', pub=date(2026, 12, 5), **k):
    return ItemConteudo.objects.create(robo=robo, chave=chave, titulo=titulo, secao=secao, categoria=k.pop('categoria', secao), resumo=resumo,
                                       publicado_em=pub, vigente=k.pop('vigente', True), **k)


bom = materia('m1', 'O Natal chegou com muito bônus de internet Móvel', 'Móvel', 'Entre 01/12 e 28/12/2026, bônus no Vivo Controle')
materia('m2', 'Natal com ofertas em iPhone - Estoque Avançado', resumo='De 10/11 a 31/12/2026')
materia('m3', 'Natal com ofertas em iPhone - Parceiro Lojas', resumo='De 10/11 a 31/12/2026')
materia('m4', 'Oferta vencida de iPhone', resumo='Até 05/12/2026')
materia('m5', 'Oferta restrita de smartphone', restrito=True)
materia('m6', 'Novidades no comissionamento de smartphone', resumo='campanha')
materia('m7', 'Smartphone antigo sem data', pub=date(2026, 6, 1))
materia('m8', 'Oferta encerrada de smartphone', vigente=False)
materia('m9', 'Chegou a Vale Saúde Pet', 'IC1 Serviços', categoria='Serviços Adicionais')
materia('m10', 'O Seguro Residencial chegou', 'Processos')
materia('m11', 'A Purple Friday chegou no Automonitoramento', 'IC1 Serviços', categoria='Serviços Adicionais')
of = ofertas.por_pilar(REF)
t('Móvel tem o bônus de Natal com o fim', [(o['titulo'], o['ate']) for o in of['movel']] == [(bom.titulo, date(2026, 12, 28))], of['movel'])
t('smartphone: uma por assunto, sem vencida, restrita, comissão, antiga ou encerrada',
  [o['titulo'] for o in of['smartphone']] == ['Natal com ofertas em iPhone'], of['smartphone'])
t('SVA e Seguros também', [o['titulo'] for o in of['sva']] == ['Chegou a Vale Saúde Pet'] and len(of['seguros']) == 1, of)
r = abre('matinal')
h = r.content.decode()
t('Matinal abre', r.status_code == 200)
t('cada pilar com meta expande', h.count('data-det="est-') == 7, h.count('data-det="est-'))
t('a oferta aparece com link e prazo', f'/assistente/novidades/conteudo/{bom.pk}/' in h and 'até 28/12' in h)
t('a situação do pilar é contada', 'Vendeu' in texto(r) and 'mês anterior' in texto(r))
t('pilar sem oferta diz que não há', 'Nenhuma oferta vigente' in texto(r))

print('Matinal: só a comissão projetada (28/12/2026: a garantida saiu a pedido)')
from simulator.tabela import DATASET_KEY  # noqa: E402
from django.core.cache import cache  # noqa: E402
from simulator.services import get_business_days_info  # noqa: E402
hoje = timezone.localdate()


def linha_sim(u, papel, real, proj, tem=True):
    return {'id': u.pk, 'name': u.get_full_name(), 'role_key': papel, 'sector_id': u.sector_id, 'realizado': real, 'projecao': proj, 'has_data': tem}


def guarda(linhas):
    cache.set(DATASET_KEY, {'rows': linhas, 'generated_at': timezone.now(), 'built_on': hoje, 'du': get_business_days_info()}, 600)


guarda([linha_sim(vend, 'consultor', 321.0, 654.0), linha_sim(dois, 'consultor', 11.0, 22.0),
        linha_sim(oper, 'gerente', 7001.0, 7002.0), linha_sim(ger, 'gerente', 4001.0, 5002.0)])
mes = mock.patch.object(pn, '_mes_do_simulador', lambda: date(2026, 12, 1))
mes.start()
h = abre('matinal').content.decode()
t('rede: coluna do gerente da loja', 'Comissão projetada' in h and 'R$ 5.002,00' in h)
t('a garantida não aparece em lugar nenhum', 'garantida' not in h.lower() and 'R$ 4.001,00' not in h)
t('rede: usa o gerente de vendas, não o operacional', 'R$ 7.002,00' not in h)
t('rede: não mostra a do vendedor', 'R$ 654,00' not in h)
h = abre('matinal', coord=ind.lojas()[ind.loja_do_setor()[loja.pk]]['coord']).content.decode()
t('coordenação: a do gerente', 'R$ 5.002,00' in h and 'R$ 654,00' not in h)
h = abre('matinal', loja=ind.loja_do_setor()[loja.pk]).content.decode()
t('loja: a de cada vendedor', 'R$ 654,00' in h and 'R$ 22,00' not in h and 'R$ 321,00' not in h and 'R$ 5.002,00' not in h)
cv = Client()
cv.force_login(vend)
h = abre('matinal', cv).content.decode()
t('o consultor vê só a dele', 'R$ 654,00' in h and 'R$ 22,00' not in h)
cf = Client()
cf.force_login(fora)
r = abre('matinal', cf)
h = r.content.decode()
t('quem não vê comissão no simulador não vê aqui', r.status_code == 200 and 'R$ 22,00' not in h and 'R$ 11,00' not in h)
cache.delete(DATASET_KEY)
with mock.patch('simulator.tabela._recalcular_em_segundo_plano') as rec:
    h = abre('matinal').content.decode()
t('sem o cálculo do dia: avisa e pede o cálculo', 'sendo calculada' in h and rec.called)
mes.stop()
with mock.patch.object(pn, '_mes_do_simulador', lambda: date(2027, 1, 1)):
    h = abre('matinal').content.decode()
t('outro mês: sem a coluna', 'Comissão projetada' not in h)

print('Conferência: contestar abre chamado')
for visao, item, nome in (('consultar-servicos', f'S{s1.pk}', 'Controle 20GB'), ('consultar-produtos', f'P{prod1.pk}', 'Galaxy A15')):
    h = abre('conferencia', visao=visao).content.decode()
    t(f'{visao}: linha com a ação', f'data-contestar="{v1.pk}"' in h and f'data-item="{item}"' in h, item)
t('a caixa de confirmação está na página', 'id="pnContestar"' in h)
t('nas outras visões não há a caixa', 'id="pnContestar"' not in abre('conferencia', visao='servicos').content.decode())
URL = '/vendas/painel/contestar/'
corpo = {'venda': v1.pk, 'item': f'S{s1.pk}', 'motivo': 'Receita <b>menor</b> no Vivo GO'}
with mock.patch('notifications.services.notification_service') as avisa:
    r = cli.post(URL, corpo)
    j = r.json()
    t('abre o chamado', r.status_code == 200 and j['ok'] and not j['ja'], j)
    tk = Ticket.objects.get(pk=j['chamado'])
    t('para a Ilha, na categoria Contestação VivoGO', tk.sector == ilha and tk.category.name == 'Contestação VivoGO' and tk.created_by == admin)
    t('com a venda, a loja, o vendedor, o item e o motivo',
      all(x in tk.title + tk.description for x in (f'#{v1.pk}', 'Loja ZZ Um', 'Vera', 'Controle 20GB', f'/vendas/{v1.pk}/', '&lt;b&gt;menor')), tk.description)
    t('sem CPF nem nome do cliente (o aviso sai no WhatsApp)', '529982' not in tk.description and '529.982' not in tk.description
      and 'Cliente ZZ' not in tk.description + tk.title)
    t('registro de abertura', TicketLog.objects.filter(ticket=tk, new_status='ABERTO').count() == 1)
    r2 = cli.post(URL, corpo).json()
    t('de novo na mesma venda: devolve o que já está aberto', r2['ja'] and r2['chamado'] == tk.pk and Ticket.objects.count() == 1, r2)
    t('uma categoria só', Category.objects.filter(sector=ilha).count() == 1)
    h = abre('conferencia', visao='consultar-servicos').content.decode()
    t('a tabela mostra o chamado', f'#{tk.pk}' in h and f'/tickets/{tk.pk}/' in h)
    Ticket.objects.filter(pk=tk.pk).update(status='FECHADO')
    t('com o anterior fechado, abre outro', not cli.post(URL, corpo).json()['ja'] and Ticket.objects.count() == 2)
    t('item de outra venda é recusado', cli.post(URL, {**corpo, 'venda': v2.pk}).status_code == 400)
    t('venda que não existe', cli.post(URL, {**corpo, 'venda': 999999}).status_code == 404)
    t('sem motivo não abre', cli.post(URL, {**corpo, 'venda': v1.pk, 'motivo': '  '}).status_code == 400)
    t('só por POST', cli.get(URL).status_code == 405)
    t('só SUPERADMIN', cv.post(URL, corpo).status_code in (403, 404) and Ticket.objects.count() == 2)

print('CRM e VI: as vendas da Ilha')
r = abre('operacoes', visao='vi')
h, x = r.content.decode(), texto(r)
t('VI: só a venda do parceiro', r.status_code == 200 and 'PARCEIRO ZZ' in h and 'R$ 55,00' in h and 'R$ 44,00' not in h, x[-600:])
r = abre('operacoes', visao='crm')
h = r.content.decode()
t('CRM: as outras da Ilha', 'CARLA CRM ZZ' in h and 'R$ 44,00' in h and 'R$ 77,00' in h and 'PARCEIRO ZZ' not in h)
t('CRM: a venda sem par no Vivo GO é dita', 'Sem par no Vivo GO' in h)
t('nenhum dado de cliente', all(z not in h for z in (CPF_VI, CPF_CRM, 'Cliente ZZ')))
t('venda de loja não entra', 'R$ 100,00' not in h and 'R$ 90,00' not in h)
h = abre('operacoes', visao='vi', loja=ind.loja_do_setor()[loja.pk]).content.decode()
t('com loja escolhida, explica que é da Ilha', 'PARCEIRO ZZ' not in h and 'Ilha de Qualidade' in h)
t('quem é de loja não vê a Ilha', 'PARCEIRO ZZ' not in abre('operacoes', cv, visao='vi').content.decode())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
