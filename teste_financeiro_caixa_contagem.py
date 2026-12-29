"""/financeiro/caixa/?loja=…&data=…: a linha da Contagem de Caixa embaixo do Dinheiro (29/12/2026).

Pedido: "Incluí pra mim no caixa, logo abaixo dos valores em dinheiro, uma linha que puxa as informações vinda de
"contagem de caixa" que é uma aba onde os gerente vão começar a registrar a contagem deles. Pra gente ter um
comparativo se tá batendo".

O "Valor real" da Contagem é o dinheiro do dia (lá, Diferença = Entrada − Valor real). Na linha ele vira o total da
gaveta: abertura do caixa + Valor real − depósitos. Só compara: não entra na conta nem impede de fechar.

Roda num sqlite descartável; o relógio é falso (django.utils.timezone.now).
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: o schema sai direto dos models; nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fin-cxc-'))
(PASTA / 'zz_fin_cxc_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cxc'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cxc-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fin_cxc_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

import datetime as dt
from decimal import Decimal as D

import requests
from django.utils import timezone

from contagem_caixa.models import CategoriaSangria, ContagemCaixaDia, Sangria, SaldoInicialMes
from contagem_caixa.sangrias import sincronizar_dia
from financeiro.models import AcessoFechamento, ConfiguracaoFechamento, FechamentoCaixa, LogFinanceiro
from users.models import Sector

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


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome in ('get', 'post', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()

TZ = timezone.get_current_timezone()
DIA = dt.date(2026, 12, 15)


def relogio(dia, hora, minuto=0):
    return mock.patch('django.utils.timezone.now', return_value=dt.datetime(dia.year, dia.month, dia.day, hora, minuto, tzinfo=TZ))


gloria = Sector.objects.create(name='Loja Glória')
serra = Sector.objects.create(name='Loja Serra Sede')
escritorio = Sector.objects.create(name='Financeiro')


def usuario(nome, hierarquia='PADRAO', setor=escritorio):
    u = User.objects.create_user(username=f'zzcc.{nome}', email=f'zzcc.{nome}@exemplo-teste.local', password='S3nha!teste',
                                 first_name='ZZCC', last_name=nome, sector=setor, hierarchy=hierarquia)
    c = Client(); c.force_login(u)
    return u, c


chefe, cs = usuario('super', 'SUPERADMIN')
gestor, cg = usuario('gestor')
vis, cv = usuario('vis', setor=gloria)
nada, cn = usuario('nada')

from contagem_caixa.servicos import recalcular_saldos
from financeiro import caixa_loja as cxl
from financeiro import fechamento as fch
from financeiro.models import AcessoFinanceiro, ContaBancaria, MovimentoBancario
from vendas.models import PagamentoVenda, Venda, VendaProduto

C = '/financeiro/caixa/'
UM = dt.timedelta(days=1)


def venda(loja, dia, *formas, hora=11):
    """Uma venda do portal com a divisão do pagamento: ('DINHEIRO', 100), ('PIX', 50)…"""
    v = Venda.objects.create(data_venda=dt.datetime(dia.year, dia.month, dia.day, hora, tzinfo=TZ), loja=loja)
    for forma, valor in formas:
        PagamentoVenda.objects.create(venda=v, forma=forma, valor=D(str(valor)))
    return v


def linha(loja, dia=DIA):
    return cxl.do_dia([loja], dia)[loja.id]


def fechar(cliente, loja, contado, dia=DIA, acao='fechar', **extra):
    return cliente.post(C + 'fechar/', {'loja': loja.id, 'data': dia.isoformat(), 'acao': acao, 'contado': contado, **extra})


def tela(cliente, loja, dia=DIA):
    """(a linha da Contagem, a página inteira)."""
    h = cliente.get(C, {'loja': loja.id, 'data': dia.isoformat()}).content.decode()
    ini = h.find('data-comparar="contagem"')
    return ' '.join(h[ini:h.find('Deve ter no caixa', ini)].split()) if ini > 0 else '', h


def registrar_contagem(cliente, loja, valor, dia=DIA, **extra):
    """O gerente preenche o Valor real na própria tela da Contagem."""
    return cliente.post(f'/contagem-caixa/loja/{loja.id}/salvar/', {'data': dia.isoformat(), 'valor_real': valor, **extra})


AcessoFechamento.objects.create(user=gestor, papel='GESTOR')
AcessoFinanceiro.objects.create(user=gestor, permissoes=['caixa.ver'])
AcessoFechamento.objects.create(user=vis, papel='VISUALIZADOR', loja=gloria)
AcessoFinanceiro.objects.create(user=vis, permissoes=['caixa.ver'])
gasto = CategoriaSangria.objects.create(nome='ZZ Limpeza')
deposito = CategoriaSangria.objects.create(nome='ZZ Depósito', vai_para_deposito=True)
ContagemCaixaDia.objects.create(loja=gloria, data=DIA - UM, valor_sap=D('1000'), valor_real=D('1000'))
recalcular_saldos(gloria.id)

with relogio(DIA, 18):
    print('Antes de o gerente contar')
    l = linha(serra)
    t('sem nada lançado na Contagem, não há comparação', l['contagem'] is None, l['contagem'])
    b, h = tela(cg, serra)
    t('a linha aparece mesmo assim, dizendo que falta a contagem', 'Sem contagem do gerente' in b and 'cxlBate' not in b, b[:300])
    t('fica logo depois do Dinheiro', 0 < h.find('data-forma="DINHEIRO"') < h.find('data-comparar="contagem"') < h.find('Deve ter no caixa'))
    venda(gloria, DIA, ('DINHEIRO', 100), ('PIX', 50))
    Sangria.objects.create(loja=gloria, data=DIA, valor=D('40'), categoria=gasto, descricao='água', registrada_por=chefe)
    Sangria.objects.create(loja=gloria, data=DIA, valor=D('200'), categoria=deposito, descricao='banco', registrada_por=chefe)
    sincronizar_dia(gloria.id, DIA)
    g = linha(gloria)['contagem']
    t('dia com sangria mas sem Valor real ainda não foi contado', g and not g['contou'] and g['diferenca'] is None and g['total'] is None, g)
    t('as saídas da Contagem são as mesmas do caixa', g['saidas'] == D('240') and not g['outras_saidas'], g)
    t('e a abertura também', g['abertura'] == D('1000') and not g['outra_abertura'], g)
    t('sem a base do SAP do dia, as entradas ficam em branco', g['entradas'] is None and not g['outras_entradas'], g)

    print('O gerente registra na Contagem de Caixa')
    r = registrar_contagem(cs, gloria, '60,00', observacao='conferido com a Ana')
    t('a tela da Contagem grava', r.status_code == 200 and r.json()['ok'], r.content[:200])
    l = linha(gloria); g = l['contagem']
    # do dia: 100 de venda − 40 de sangria = 60; na gaveta: 1000 + 60 − 200 do depósito = 860
    t('o Valor real vira o total da gaveta', g['total'] == D('860') and g['valor_real'] == D('60'), g)
    t('e bate com o que deve ter no caixa', l['esperado'] == D('860') and g['diferenca'] == 0 and g['bate'] == 0, g)
    b, _ = tela(cg, gloria)
    t('a linha diz que está batendo', '>Batendo<' in b and 'data-total="860.00"' in b and 'R$ 860,00' in b, b[:900])
    t('mostra o valor que o gerente digitou, quem foi e a observação', 'R$ 60,00' in b and 'Registrado por' in b and 'super' in b and 'conferido com a Ana' in b, b[-900:])
    t('não muda a conta do caixa', l['contado'] is None and l['diferenca'] is None and l['entradas'] == D('100'))

    print('Quando não bate')
    registrar_contagem(cs, gloria, '45,00')
    g = linha(gloria)['contagem']
    t('conta a diferença com o sinal da linha do Dinheiro', g['diferenca'] == D('-15') and g['bate_abs'] == D('15'), g)
    b, _ = tela(cg, gloria)
    t('a tela diz quanto falta', 'Faltam R$ 15,00' in b and 'class="erro"' in b, b[:700])
    registrar_contagem(cs, gloria, '70,00')
    t('ou quanto sobra', 'Sobram R$ 10,00' in tela(cg, gloria)[0])
    fechar(cg, gloria, '870', acao='contar')
    l = linha(gloria); g = l['contagem']
    t('com o valor contabilizado preenchido, compara com ele', g['bate'] == 0 and g['diferenca'] == D('10') and l['diferenca'] == D('10'), g)
    t('e a tela diz que os dois batem', '>Batendo<' in tela(cg, gloria)[0])
    r = fechar(cg, gloria, '860')
    t('contagem diferente não impede de fechar', linha(gloria)['fechado'])
    b, h = tela(cg, gloria)
    t('caixa fechado continua mostrando a comparação', 'Sobram R$ 10,00' in b and 'name="contado"' not in h, b[:500])

    print('O que veio diferente da Contagem')
    ContagemCaixaDia.objects.filter(loja=gloria, data=DIA).update(valor_sap=D('130'))
    g = linha(gloria)['contagem']
    t('SAP diferente do caixa fica marcado', g['entradas'] == D('130') and g['outras_entradas'], g)
    t('com o valor do caixa ao lado', 'No caixa: R$ 100,00' in tela(cg, gloria)[0])
    ContagemCaixaDia.objects.filter(loja=gloria, data=DIA).update(valor_sap=D('100'))
    t('SAP igual não marca nada', not linha(gloria)['contagem']['outras_entradas'])
    ContagemCaixaDia.objects.filter(loja=gloria, data=DIA).update(transferencias=D('-5'))
    t('o Ajuste de Caixa entra com o sinal da gaveta', linha(gloria)['contagem']['movimento'] == D('5'))
    ContagemCaixaDia.objects.filter(loja=gloria, data=DIA).update(transferencias=D('0'))

    print('Quem vê')
    b, _ = tela(cv, gloria)
    t('quem só consulta o caixa também vê a comparação', 'Contagem de Caixa' in b and 'Sobram' in b)
    t('quem abre a Contagem recebe o atalho', f'/contagem-caixa/loja/{gloria.id}/?mes=12&amp;ano=2026' in tela(cs, gloria)[0])
    t('quem não abre a Contagem não recebe', '/contagem-caixa/' not in tela(cg, gloria)[0])
    t('quem não vê o caixa continua fora', cn.get(C, {'loja': gloria.id}).status_code != 200)

with relogio(DIA + UM, 18):
    print('O dia seguinte')
    ContagemCaixaDia.objects.get_or_create(loja=gloria, data=DIA + UM)
    recalcular_saldos(gloria.id)
    l = linha(gloria, DIA + UM); g = l['contagem']
    t('o caixa abre com o contado no fechamento', l['abertura'] == D('860') and l['origem'] == 'fechado', l)
    t('a abertura da Contagem é a de lá, e as duas aparecem', g['abertura'] == D('860') and not g['outra_abertura'], g)
    ContagemCaixaDia.objects.filter(loja=gloria, data=DIA).update(saldo=D('900'))
    g = linha(gloria, DIA + UM)['contagem']
    t('saldo diferente lá fica marcado', g['abertura'] == D('900') and g['outra_abertura'], g)

print('Sem a base do SAP')
semsap = Sector.objects.create(name='Loja ZZ Sem SAP')
D0 = DIA + 3 * UM
with relogio(D0, 20):
    cs.force_login(chefe); cg.force_login(gestor)
    venda(semsap, D0 - UM, ('DINHEIRO', 80)); venda(semsap, D0, ('DINHEIRO', 50))
    ContagemCaixaDia.objects.get_or_create(loja=semsap, data=D0 - UM); recalcular_saldos(semsap.id)
    registrar_contagem(cs, semsap, '50', D0)
    l = linha(semsap, D0); g = l['contagem']
    t('venda de ontem sem SAP não faz a contagem de hoje parecer errada', l['abertura'] == D('80') and g['total'] == D('130') and g['bate'] == 0 and not g['outra_abertura'], g)
    t('a tela abre e avisa por que as entradas estão em branco', 'A base do SAP deste dia ainda não entrou' in tela(cg, semsap, D0)[0])

print('A lista da rede e as consultas')
from django.db import connection
from django.test.utils import CaptureQueriesContext
with relogio(D0, 20):
    t('a visão da rede continua abrindo', cg.get(C, {'data': DIA.isoformat()}).status_code == 200)
lojas = list(Sector.objects.filter(name__startswith='Loja'))
with CaptureQueriesContext(connection) as uma:
    cxl.dias(lojas[:1], DIA - 5 * UM, DIA)
with CaptureQueriesContext(connection) as todas:
    cxl.dias(lojas, DIA - 5 * UM, DIA)
t('as consultas não crescem com as lojas', len(todas) <= len(uma) + 2, (len(uma), len(todas)))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
