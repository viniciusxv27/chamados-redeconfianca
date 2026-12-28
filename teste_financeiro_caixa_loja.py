"""/financeiro/caixa/?loja=…: o caixa da loja, dia a dia, com a conferência e o fechamento (28/12/2026).

Pedido: "Preciso de uma visão de Caixa da loja mesmo, como fizemos em /contagem-caixa/, para ter noção do
fechamento, como no anexo, mostrando abertura, movimentos e entradas, e saidas, e o valor contabilizado e as
opções ao fechar caixa, deve estar conectado as abas e tambem /financeiro/fechamento (Lembrando da regra de puxar
somente as vendas com forma de pagamento Dinheiro)".

Cobre: só a venda em Dinheiro entra; abertura pelo último caixa fechado (sem nenhum, o saldo da Contagem ou a
abertura fixada do mês); saídas pelas Sangrias e depósitos; movimento pelo Ajuste de Caixa; o caixa só fecha com
diferença zero; as três opções ao fechar; quem pode; a ligação com o Fechamento de caixa e a volta das Sangrias.

Roda num sqlite descartável; o relógio é falso (django.utils.timezone.now).
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: a tabela das entregas e a coluna
# `exige_entrega` só existem no Postgres compartilhado depois do migrate, e o
# migrate é dele. O schema aqui sai direto dos models (`--run-syncdb`), como em
# qualquer outra sessão — nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fin-cxl-'))
(PASTA / 'zz_fin_cxl_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cxl'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cxl-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fin_cxl_settings'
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
    u = User.objects.create_user(username=f'zzcx.{nome}', email=f'zzcx.{nome}@exemplo-teste.local', password='S3nha!teste',
                                 first_name='ZZCX', last_name=nome, sector=setor, hierarchy=hierarquia)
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


def fech(loja, dia=DIA):
    return FechamentoCaixa.objects.filter(loja=loja, data=dia).first()


def avisos(r):
    from django.contrib.messages import get_messages
    return ' | '.join(str(m) for m in get_messages(r.wsgi_request))


AcessoFechamento.objects.create(user=gestor, papel='GESTOR')
AcessoFinanceiro.objects.create(user=gestor, permissoes=['caixa.ver'])
AcessoFechamento.objects.create(user=vis, papel='VISUALIZADOR', loja=gloria)
AcessoFinanceiro.objects.create(user=vis, permissoes=['caixa.ver'])
gasto = CategoriaSangria.objects.create(nome='ZZ Limpeza')
deposito = CategoriaSangria.objects.create(nome='ZZ Depósito', vai_para_deposito=True)
ContagemCaixaDia.objects.create(loja=gloria, data=DIA - UM, valor_sap=D('1000'), valor_real=D('1000'))
recalcular_saldos(gloria.id)

with relogio(DIA, 18):
    print('Só a venda em Dinheiro entra')
    v1 = venda(gloria, DIA, ('DINHEIRO', 100), ('PIX', 50))
    venda(gloria, DIA, ('CARTAO', 700))
    venda(gloria, DIA, ('PIX', 80), ('AGORACRED', 300))
    antiga = Venda.objects.create(data_venda=dt.datetime(2026, 12, 15, 9, tzinfo=TZ), loja=gloria, forma_pagamento='DINHEIRO')
    VendaProduto.objects.create(venda=antiga, nome_produto='Capa', valor_venda=D('30'))
    antiga.refresh_from_db()
    l = linha(gloria)
    t('entradas = parte em dinheiro das vendas do dia', l['entradas'] == D('100') + (antiga.total or 0), l['entradas'])
    t('conta as vendas em dinheiro', l['vendas'] == 2, l['vendas'])
    antiga.delete()
    venda(serra, DIA, ('DINHEIRO', 999))
    t('venda de outra loja não entra', linha(gloria)['entradas'] == D('100'))
    lista = cxl.vendas_em_dinheiro(gloria.id, DIA)
    t('a lista traz só a venda em dinheiro, com a parte em dinheiro', [(x['id'], x['valor']) for x in lista] == [(v1.id, D('100'))], lista)

    print('Abertura, movimento, saídas e esperado')
    t('sem caixa fechado, abre com o saldo da Contagem', l['abertura'] == D('1000') and l['origem'] == 'contagem', l)
    Sangria.objects.create(loja=gloria, data=DIA, valor=D('40'), categoria=gasto, descricao='água', registrada_por=chefe)
    Sangria.objects.create(loja=gloria, data=DIA, valor=D('200'), categoria=deposito, descricao='banco', registrada_por=chefe)
    sincronizar_dia(gloria.id, DIA)
    l = linha(gloria)
    t('saídas = sangrias + depósitos', l['saidas'] == D('240') and l['sangrias'] == D('40') and l['depositos'] == D('200'), l)
    ContagemCaixaDia.objects.filter(loja=gloria, data=DIA).update(transferencias=D('10'))
    l = linha(gloria)
    t('ajuste de caixa positivo tira do movimento', l['movimento'] == D('-10'), l)
    ContagemCaixaDia.objects.filter(loja=gloria, data=DIA).update(transferencias=D('0'))
    l = linha(gloria)
    t('esperado = abertura + movimento + entradas − saídas', l['esperado'] == D('860'), l)
    t('sem contagem não há diferença', l['contado'] is None and l['diferenca'] is None)
    t('loja sem nada abre em zero', linha(Sector.objects.create(name='Loja ZZ Vazia'))['esperado'] == D('0'))

    print('A tela')
    h = cg.get(C, {'loja': gloria.id}).content.decode()
    t('mostra as colunas do anexo', all(x in h for x in ('Abertura', 'Movimento', 'Entradas', 'Saídas', 'Valor contabilizado', 'Diferença')))
    t('o dia de hoje vem aberto, com os valores', 'Caixa de hoje' in h and 'R$ 1.000,00' in h and 'R$ 860,00' in h and 'R$ 240,00' in h)
    t('só Dinheiro nas formas de pagamento', 'data-forma="DINHEIRO"' in h and h.count('data-forma=') == 1)
    t('as três opções ao fechar', all(x in h for x in ('name="baixar"', 'name="retirar"', 'name="adicionar"')))
    t('atalhos para as outras abas', f'/financeiro/fechamento/?data={DIA.isoformat()}&amp;loja={gloria.id}' in h or f'/financeiro/fechamento/?data={DIA.isoformat()}&loja={gloria.id}' in h)
    t('os cartões das contas continuam', 'cxlAreas' in cs.get(C, {'loja': gloria.id}).content.decode())
    h = cg.get(C).content.decode()
    t('sem loja: a rede inteira no dia', 'Loja Glória' in h and 'Loja Serra Sede' in h and 'R$ 860,00' in h and 'Conferir' in h)
    t('dia no futuro volta para hoje', 'Caixa de hoje' in cg.get(C, {'loja': gloria.id, 'data': '2027-05-01'}).content.decode())
    t('data torta não quebra', cg.get(C, {'loja': gloria.id, 'data': 'abc'}).status_code == 200)
    t('loja que não existe não quebra', cg.get(C, {'loja': '999999'}).status_code == 200)

    print('Só fecha com diferença zero')
    r = fechar(cg, gloria, '850')
    t('com diferença não fecha', not (fech(gloria) and fech(gloria).bloqueado) and 'R$ 10,00' in avisos(r), avisos(r))
    r = fechar(cg, gloria, '')
    t('sem o valor contado não fecha', not (fech(gloria) and fech(gloria).bloqueado))
    r = fechar(cg, gloria, 'abc')
    t('valor torto não fecha nem quebra', r.status_code == 302 and not (fech(gloria) and fech(gloria).bloqueado))
    fechar(cg, gloria, '850', acao='contar')
    f = fech(gloria)
    t('dá para guardar a contagem com diferença, sem fechar', f and f.caixa_fisico == D('850') and not f.bloqueado)
    t('a contagem guardada leva entradas e sangrias', f.entradas == D('100') and f.sangrias == D('40'), f and f.retrato())
    t('e mostra a diferença', linha(gloria)['diferenca'] == D('-10'))
    t('a retirada não acontece se o caixa não fecha', (fechar(cg, gloria, '850', retirar='1', retirar_valor='100'), Sangria.objects.count())[1] == 2)

    print('Fechar e as opções')
    r = fechar(cg, gloria, '860,00', baixar='1')
    f = fech(gloria)
    t('diferença zero: fecha', f.bloqueado and f.bloqueado_por == gestor and f.caixa_fisico == D('860'), avisos(r))
    t('Baixar as movimentações leva o AgoraCred para o Fechamento', f.agoracred == D('300'), f.agoracred)
    t('fica na rastreabilidade', LogFinanceiro.objects.filter(area='fechamento', acao='BLOQUEAR', objeto_id=str(f.pk)).count() == 1)
    r = fechar(cs, gloria, '860')
    t('já fechado não fecha de novo', 'já está fechado' in avisos(r), avisos(r))
    h = cg.get('/financeiro/fechamento/', {'data': DIA.isoformat()}).content.decode()
    t('aparece bloqueado no Fechamento de caixa', 'Bloqueado' in h and 'R$ 860,00' in h)
    h = cg.get(C, {'loja': gloria.id}).content.decode()
    t('fechado: sem formulário, com Reabrir', 'name="contado"' not in h and 'Reabrir' in h and 'Fechado' in h)
    r = cg.post('/financeiro/fechamento/bloquear/', {'loja': gloria.id, 'data': DIA.isoformat(), 'acao': 'desbloquear', 'voltar': f'{C}?loja={gloria.id}'})
    t('reabrir volta para o caixa da loja', r.url == f'{C}?loja={gloria.id}' and not fech(gloria).bloqueado, r.url)
    r = cg.post('/financeiro/fechamento/bloquear/', {'loja': gloria.id, 'data': DIA.isoformat(), 'acao': 'desbloquear', 'voltar': '//mal.exemplo/'})
    t('voltar para fora é ignorado', r.url.startswith('/financeiro/fechamento/'), r.url)

    conta = ContaBancaria.objects.create(nome='ZZ Banco', data_saldo_inicial=DIA)
    r = fechar(cs, gloria, '860', retirar='1', retirar_valor='900')
    t('não retira mais do que tem', not fech(gloria).bloqueado and Sangria.objects.count() == 2, avisos(r))
    r = fechar(cs, gloria, '860', retirar='1', retirar_valor='-5')
    t('nem valor negativo', not fech(gloria).bloqueado and Sangria.objects.count() == 2)
    r = fechar(cs, gloria, '860', retirar='1', retirar_valor='500', retirar_conta=conta.id)
    f, s = fech(gloria), Sangria.objects.order_by('-id').first()
    t('retirar vira depósito nas Sangrias', s.valor == D('500') and s.categoria == deposito and s.data == DIA and f.bloqueado, avisos(r))
    t('o que fica na gaveta desconta a retirada', f.caixa_fisico == D('360'), f.caixa_fisico)
    t('e a conta continua fechando em zero', linha(gloria)['diferenca'] == D('0') and linha(gloria)['depositos'] == D('700'), linha(gloria))
    t('entra na conta bancária escolhida', MovimentoBancario.objects.filter(conta=conta, valor=D('500'), data=DIA).count() == 1)
    t('a sangria do fechamento não conta o depósito', f.sangrias == D('40'))

    ContagemCaixaDia.objects.create(loja=serra, data=DIA - UM, valor_sap=D('10'), valor_real=D('10')); recalcular_saldos(serra.id)
    r = fechar(cs, serra, '1009', adicionar='1', adicionar_valor='50', adicionar_conta=conta.id)
    ls = linha(serra)
    t('suprimento entra no movimento e na gaveta', fech(serra) and fech(serra).caixa_fisico == D('1059') and ls['movimento'] == D('50')
      and ls['diferenca'] == D('0'), (avisos(r), ls))
    t('suprimento sai da conta', MovimentoBancario.objects.filter(conta=conta, valor=D('-50')).count() == 1)
    t('e aparece no Ajuste de Caixa da Contagem', ContagemCaixaDia.objects.get(loja=serra, data=DIA).transferencias == D('-50'))

    print('A venda que muda depois de fechado')
    venda(gloria, DIA, ('DINHEIRO', 25), hora=17)
    l = linha(gloria)
    t('o dia fechado avisa a diferença', l['fechado'] and l['diferenca'] == D('-25') and 'mudou depois' in cg.get(C, {'loja': gloria.id}).content.decode(), l)

    print('Quem pode')
    r = fechar(cv, gloria, '1', acao='contar')
    t('visualizador não grava', fech(gloria).caixa_fisico == D('360'))
    h = cv.get(C, {'loja': gloria.id}).content.decode()
    t('visualizador vê sem o formulário', 'name="contado"' not in h and 'R$ 1.000,00' in h)
    t('quem não tem o caixa não entra', cn.get(C, {'loja': gloria.id}).status_code == 302 and fechar(cn, gloria, '1').status_code == 302)
    vitoria = Sector.objects.create(name='Loja ZZ Vitória')
    r = fechar(cg, vitoria, '0', retirar='1', retirar_valor='1')
    t('sem acesso às Sangrias não retira', not (fech(vitoria) and fech(vitoria).bloqueado), avisos(r))
    r = fechar(cg, vitoria, '0', adicionar='1', adicionar_valor='1')
    t('sem acesso à Contagem não adiciona', not (fech(vitoria) and fech(vitoria).bloqueado), avisos(r))
    a = AcessoFinanceiro.objects.get(user=gestor); a.lojas.set([gloria])
    h = cg.get(C).content.decode()
    t('acesso só a uma loja não mostra as outras', 'Loja Serra Sede' not in h)
    fechar(cg, vitoria, '0')
    t('nem fecha as outras', fech(vitoria) is None)
    a.lojas.clear()
    t('só POST', cs.get(C + 'fechar/').status_code == 405)

with relogio(DIA + UM, 9):
    print('O dia seguinte abre com o que foi contado')
    l = linha(gloria, DIA + UM)
    t('abre com o caixa fechado', l['abertura'] == D('360') and l['origem'] == 'fechado' and l['abertura_de'] == DIA, l)
    venda(gloria, DIA + UM, ('DINHEIRO', 15))

with relogio(DIA + 3 * UM, 9):
    l = linha(gloria, DIA + 3 * UM)
    t('dia sem fechar: segue a corrente do último fechado', l['abertura'] == D('375') and l['origem'] == 'corrente', l)
    varios = {x['data']: x for x in cxl.dias([gloria], DIA - 2 * UM, DIA + 3 * UM)[gloria.id]}
    t('a lista de dias dá o mesmo valor que o dia sozinho', all(varios[d]['esperado'] == linha(gloria, d)['esperado'] for d in varios) and len(varios) == 6)
    t('o gestor não fecha depois do prazo', (fechar(cg, gloria, '375', dia=DIA + UM), fech(gloria, DIA + UM))[1] is None)
    r = fechar(cs, gloria, '375', dia=DIA + 4 * UM)
    t('dia futuro não fecha', fech(gloria, DIA + 4 * UM) is None, avisos(r))
    t('SUPERADMIN fecha depois do prazo', (fechar(cs, gloria, '375', dia=DIA + UM), fech(gloria, DIA + UM))[1].bloqueado)

    print('O Fechamento de caixa usa a mesma regra')
    nova = Sector.objects.create(name='Loja ZZ Nova')
    ONTEM = DIA + 2 * UM
    ContagemCaixaDia.objects.create(loja=nova, data=ONTEM, valor_sap=D('5000'), valor_real=D('77'))
    venda(nova, ONTEM, ('DINHEIRO', 120), ('CARTAO', 400))
    sug = fch.sugestoes([nova], ONTEM)[nova.id]
    t('entradas sugeridas = vendas em dinheiro', sug['entradas'] == D('120'), sug)
    t('não sugere o caixa físico: mostra o que deve ter', sug['caixa_fisico'] is None and sug['esperado'] == D('120'), sug)
    h = cg.get('/financeiro/fechamento/', {'data': ONTEM.isoformat()}).content.decode()
    t('a tela diz de onde vem e leva ao caixa', 'Vendas em dinheiro: R$ 120,00' in h and 'Deve ter no caixa: R$ 120,00' in h
      and f'/financeiro/caixa/?loja={nova.id}&amp;data={ONTEM.isoformat()}' in h)

    print('Sangria volta para o caixa')
    r = cs.post('/contagem-caixa/sangrias/registrar/', {'loja': nova.id, 'data': ONTEM.isoformat(), 'valor': '20', 'categoria': gasto.id,
                                                       'descricao': 'pano', 'voltar': f'{C}?loja={nova.id}'})
    t('a sangria registrada volta para o caixa da loja', r.url == f'{C}?loja={nova.id}', r.url)
    t('e já sai do esperado', linha(nova, ONTEM)['esperado'] == D('100'))

with relogio(dt.date(2027, 1, 2), 9):
    print('Abertura fixada do mês')
    SaldoInicialMes.objects.create(loja=gloria, ano=2027, mes=1, valor=D('90'))
    l = linha(gloria, dt.date(2027, 1, 1))
    t('a abertura fixada pelo gestor vale no dia 1', l['abertura'] == D('90') and l['origem'] == 'fixada', l)
    t('e segue no dia 2', linha(gloria, dt.date(2027, 1, 2))['abertura'] == D('90'))
    semf = Sector.objects.create(name='Loja ZZ Semf')
    SaldoInicialMes.objects.create(loja=semf, ano=2027, mes=1, valor=D('33'))
    t('vale também sem caixa fechado', linha(semf, dt.date(2027, 1, 2))['abertura'] == D('33'))

print('Vendas que a base do SAP ainda não trouxe')
semsap = Sector.objects.create(name='Loja ZZ Sem SAP')
D0 = dt.date(2027, 2, 10)
with relogio(D0 + 4 * UM, 9):
    ContagemCaixaDia.objects.create(loja=semsap, data=D0, valor_sap=D('500'), valor_real=D('500')); recalcular_saldos(semsap.id)
    venda(semsap, D0, ('DINHEIRO', 480))
    venda(semsap, D0 + UM, ('DINHEIRO', 70), ('PIX', 9))
    venda(semsap, D0 + 2 * UM, ('DINHEIRO', 30))
    t('dia que o SAP já trouxe: vale o saldo da Contagem', linha(semsap, D0 + UM)['abertura'] == D('500') and linha(semsap, D0 + UM)['pendentes'] == D('0'),
      linha(semsap, D0 + UM))
    l = linha(semsap, D0 + 3 * UM)
    t('sem a base do SAP, a venda em dinheiro segue para a abertura seguinte', l['abertura'] == D('600') and l['pendentes'] == D('100'), l)
    v = cxl.dias([semsap], D0, D0 + 4 * UM)[semsap.id]
    t('um dia abre com o que o anterior deixou', all(b['abertura'] == a['esperado'] for a, b in zip(v[1:], v[2:])), v)
    cs.force_login(chefe)                                       # a sessão de dezembro já venceu neste relógio
    t('a tela explica a abertura', 'ainda sem a base do SAP' in cs.get(C, {'loja': semsap.id}).content.decode())
    ContagemCaixaDia.objects.update_or_create(loja=semsap, data=D0 + UM, defaults={'valor_sap': D('70')}); recalcular_saldos(semsap.id)
    t('quando a base chega, a venda não conta duas vezes', linha(semsap, D0 + 3 * UM)['abertura'] == D('600'), linha(semsap, D0 + 3 * UM))

print('Consultas')
from django.db import connection
from django.test.utils import CaptureQueriesContext
lojas = list(Sector.objects.filter(name__startswith='Loja'))
with CaptureQueriesContext(connection, ) as um:
    cxl.dias(lojas[:1], DIA - 5 * UM, DIA)
with CaptureQueriesContext(connection) as todas:
    cxl.dias(lojas, DIA - 5 * UM, DIA)
t('as consultas não crescem com as lojas', len(todas) <= len(um) + 2, (len(um), len(todas)))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
