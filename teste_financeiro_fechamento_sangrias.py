"""/financeiro/fechamento/ ligado à área de Sangrias (28/12/2026).

Pedido: "Fazer o link da área de sangrias (/contagem-caixa/sangrias/) com o caixa da loja no portal
(/financeiro/fechamento/) para refletirmos diariamente o valor de cada unidade facilitando o controle
e depósitos".

Cobre: a sangria registrada entra sozinha no fechamento (o digitado só vale quando não há registro), o
fechamento já salvo acompanha a sangria nova/alterada/apagada enquanto o dia está aberto, o dia bloqueado
não muda e avisa a diferença, depósitos e saldo em caixa por loja e na rede, os atalhos entre as duas
telas (só para quem abre as Sangrias) e o que o app recebe.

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
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fin-fsan-'))
(PASTA / 'zz_fin_fsan_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fsan'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fsan-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fin_fsan_settings'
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
DIA = dt.date(2026, 10, 20)


def relogio(dia, hora, minuto=0):
    return mock.patch('django.utils.timezone.now', return_value=dt.datetime(dia.year, dia.month, dia.day, hora, minuto, tzinfo=TZ))


gloria = Sector.objects.create(name='Loja Glória')
serra = Sector.objects.create(name='Loja Serra Sede')
escritorio = Sector.objects.create(name='Financeiro')


def usuario(nome, hierarquia='PADRAO', setor=escritorio):
    u = User.objects.create_user(username=f'zzfs.{nome}', email=f'zzfs.{nome}@exemplo-teste.local', password='S3nha!teste',
                                 first_name='ZZFS', last_name=nome, sector=setor, hierarchy=hierarquia)
    c = Client(); c.force_login(u)
    return u, c


chefe, cs = usuario('super', 'SUPERADMIN')
gestor, cg = usuario('gestor')
vis, cv = usuario('vis', setor=gloria)
nada, cn = usuario('nada')

AMANHA = DIA + dt.timedelta(days=1)
F = '/financeiro/fechamento/'


def campos(loja, dia=DIA, **extra):
    d = {'loja': loja.id, 'data': dia.isoformat(), 'entradas': '500', 'sangrias': '', 'caixa_fisico': '', 'agoracred': '',
         'renova_allied_qtd': '', 'renova_vini_valor': '', 'renova_vini_qtd': '', 'observacao': ''}
    d.update(extra)
    return d


def fech(loja, dia=DIA):
    return FechamentoCaixa.objects.filter(loja=loja, data=dia).first()


def bloco(html, loja):
    """Só o pedaço da tela daquela loja."""
    i = html.index(f'data-loja="{loja.id}"')
    fim = html.find('data-loja="', i + 10)
    return html[i:fim if fim > 0 else None]


def registrar(cliente, loja, valor, categoria, descricao, dia=DIA, **extra):
    return cliente.post('/contagem-caixa/sangrias/registrar/', {'loja': loja.id, 'data': dia.isoformat(), 'valor': valor,
                                                               'categoria': categoria.id, 'descricao': descricao, **extra})


AcessoFechamento.objects.create(user=gestor, papel='GESTOR')
AcessoFechamento.objects.create(user=vis, papel='VISUALIZADOR', loja=gloria)
from financeiro import fechamento as fch
gasto = CategoriaSangria.objects.create(nome='ZZ Limpeza')
deposito = CategoriaSangria.objects.create(nome='ZZ Depósito', vai_para_deposito=True)
ontem = ContagemCaixaDia.objects.create(loja=gloria, data=DIA - dt.timedelta(days=1), valor_sap=D('1000'), valor_real=D('1000'), saldo=D('1000'))

with relogio(AMANHA, 9):
    print('A sangria registrada entra sozinha')
    t('a URL de registrar responde', registrar(cs, gloria, '45,90', gasto, 'detergente e pano').status_code == 302
      and Sangria.objects.count() == 1)
    registrar(cs, gloria, '14,10', gasto, 'água sanitária', favorecido='Mercado ZZ')
    registrar(cs, gloria, '300', deposito, 'depósito no Banestes')
    h = cg.get(F).content.decode()
    g = bloco(h, gloria)
    t('a soma do dia aparece no fechamento, sem o depósito', 'R$ 60,00' in g and 'data-sangrias-auto' in g)
    t('não pede para digitar de novo', 'inputmode="decimal" name="sangrias"' not in g and 'type="hidden" name="sangrias"' in g)
    t('lista cada sangria do dia', 'detergente e pano' in g and 'água sanitária' in g and 'Mercado ZZ' in g and 'R$ 45,90' in g
      and 'ZZ Limpeza' in g)
    t('o depósito fica separado', 'data-depositos' in g and 'R$ 300,00' in g and 'depósito no Banestes' in g)
    s = bloco(h, serra)
    t('a outra loja não recebe nada disso', 'detergente' not in s and 'data-sangrias-auto' not in s and 'name="sangrias"' in s)

    cg.post(F + 'salvar/', campos(gloria, sangrias='999'))
    t('ao salvar vale o registrado, não o digitado', fech(gloria).sangrias == D('60.00'), fech(gloria) and fech(gloria).sangrias)
    cg.post(F + 'salvar/', campos(serra, sangrias='33'))
    t('sem sangria registrada, vale o digitado', fech(serra).sangrias == D('33.00'))
    s = bloco(cg.get(F).content.decode(), serra)
    t('e a tela avisa que não há registro na área de Sangrias', 'sem registro nas Sangrias' in s, s[:200])

    print('Depois de salvo, acompanha')
    registrar(cs, gloria, '40', gasto, 'lâmpada')
    t('sangria nova atualiza o fechamento salvo', fech(gloria).sangrias == D('100.00'), fech(gloria).sangrias)
    lamp = Sangria.objects.get(descricao='lâmpada')
    cs.post(f'/contagem-caixa/sangrias/{lamp.id}/editar/', {'loja': gloria.id, 'data': DIA.isoformat(), 'valor': '50',
                                                            'categoria': gasto.id, 'descricao': 'lâmpada'})
    t('alterada, acompanha', fech(gloria).sangrias == D('110.00'), fech(gloria).sangrias)
    t('fica na rastreabilidade, com o antes e o depois', LogFinanceiro.objects.filter(
        area='fechamento', acao='EDITAR', objeto_id=str(fech(gloria).pk), antes__sangrias='100.00', depois__sangrias='110.00').exists())
    cs.post(f'/contagem-caixa/sangrias/{lamp.id}/apagar/')
    t('apagada, volta', fech(gloria).sangrias == D('60.00'), fech(gloria).sangrias)
    t('os outros campos não mudam', fech(gloria).entradas == D('500.00') and fech(gloria).atualizado_por == gestor)
    registrar(cs, serra, '200', deposito, 'depósito da Serra')
    t('registrar só um depósito não apaga a sangria digitada', fech(serra).sangrias == D('33.00'), fech(serra).sangrias)
    t('dia sem fechamento continua sem', fech(serra, DIA - dt.timedelta(days=3)) is None
      and registrar(cs, serra, '5', gasto, 'antiga', DIA - dt.timedelta(days=3)).status_code == 302
      and fech(serra, DIA - dt.timedelta(days=3)) is None)

    print('Dia bloqueado')
    cg.post(F + 'bloquear/', {'loja': gloria.id, 'data': DIA.isoformat(), 'acao': 'bloquear'})
    registrar(cs, gloria, '7', gasto, 'fita')
    t('bloqueado, o valor salvo não muda', fech(gloria).sangrias == D('60.00'))
    g = bloco(cg.get(F).content.decode(), gloria)
    t('a tela mostra o salvo e avisa a diferença', 'R$ 60,00' in g and 'Nas Sangrias agora: R$ 67,00' in g)
    g = bloco(cs.get(F).content.decode(), gloria)
    t('para o SUPERADMIN, que ainda altera, avisa que entra ao salvar', 'Nas Sangrias agora: R$ 67,00 (entra ao salvar)' in g)
    cg.post(F + 'bloquear/', {'loja': gloria.id, 'data': DIA.isoformat(), 'acao': 'desbloquear'})
    g = bloco(cg.get(F).content.decode(), gloria)
    t('desbloqueado, reflete de novo', 'data-sangrias-auto' in g and 'R$ 67,00' in g and 'Nas Sangrias agora' not in g
      and fech(gloria).sangrias == D('67.00'), fech(gloria).sangrias)
    d2 = DIA - dt.timedelta(days=5)
    registrar(cs, gloria, '12', gasto, 'cola', d2)
    cg.post(F + 'bloquear/', {'loja': gloria.id, 'data': d2.isoformat(), 'acao': 'bloquear'})
    t('bloquear dia sem fechamento já leva a sangria registrada', fech(gloria, d2).sangrias == D('12.00'), fech(gloria, d2).sangrias)

    print('Saldo em caixa e totais da rede')
    dia_g = ContagemCaixaDia.objects.get(loja=gloria, data=DIA)
    m = fch.movimento([gloria, serra], DIA)
    t('saldo da loja é o da Contagem de Caixa no dia', m[gloria.id]['saldo'] == dia_g.saldo, (m[gloria.id]['saldo'], dia_g.saldo))
    depois = fch.movimento([gloria], DIA + dt.timedelta(days=4))[gloria.id]
    t('dia sem lançamento carrega o último saldo', depois['saldo'] == dia_g.saldo and depois['saldo_dia'] == DIA and not depois['sangrias'])
    SaldoInicialMes.objects.create(loja=gloria, ano=2026, mes=11, valor=D('250'))
    t('saldo inicial definido no mês corta o anterior', fch.movimento([gloria], dt.date(2026, 11, 3))[gloria.id]['saldo'] == D('250')
      and fch.movimento([gloria], DIA)[gloria.id]['saldo'] == dia_g.saldo)
    t('em dezembro, sem abertura própria, volta a valer o último lançado (como na tela do caixa)',
      fch.movimento([gloria], dt.date(2026, 12, 3))[gloria.id]['saldo'] == dia_g.saldo)
    t('loja sem contagem nenhuma fica sem saldo', fch.movimento([escritorio], DIA)[escritorio.id]['saldo'] is None)
    h = cg.get(F).content.decode()
    topo = h[h.index('fch-resumo mb-4'):h.index('id="fchLojas"')]
    from contagem_caixa.templatetags.caixa_tags import brl_zero
    saldo_rede = dia_g.saldo + m[serra.id]['saldo']
    t('o topo soma sangrias, depósitos e saldo das lojas', 'R$ 100,00' in topo and 'R$ 500,00' in topo and brl_zero(saldo_rede) in topo, topo)

    print('Atalhos entre as telas')
    g = bloco(cs.get(F).content.decode(), gloria)
    alvo = f'/contagem-caixa/sangrias/?loja={gloria.id}&amp;de=2026-10-20&amp;ate=2026-10-20'
    t('abre as Sangrias já na loja e no dia', alvo in g, g[-600:])
    r = cs.get('/contagem-caixa/sangrias/', {'loja': gloria.id, 'de': '2026-10-20', 'ate': '2026-10-20', 'registrar': '1',
                                             'voltar': f'{F}?data=2026-10-20'})
    h = r.content.decode()
    t('registrar abre com a loja e o dia preenchidos e volta ao fechamento', f'<option value="{gloria.id}" selected>' in h
      and 'name="data" required value="2026-10-20"' in h and 'name="voltar" value="/financeiro/fechamento/?data=2026-10-20"' in h)
    t('a tela de Sangrias tem o caminho de volta', 'href="/financeiro/fechamento/?data=2026-10-20"' in h)
    r = registrar(cs, gloria, '1', gasto, 'clipe', voltar=f'{F}?data=2026-10-20')
    t('depois de registrar volta ao fechamento do dia', r.url == f'{F}?data=2026-10-20', r.url)
    r = registrar(cs, gloria, '1', gasto, 'clipe 2', voltar='https://exemplo-teste.local/')
    t('endereço de fora é ignorado', r.url == '/contagem-caixa/sangrias/', r.url)
    h = cs.get('/contagem-caixa/sangrias/', {'voltar': 'https://exemplo-teste.local/'}).content.decode()
    t('nem aparece no formulário', 'name="voltar" value="https://exemplo' not in h)
    g = bloco(cg.get(F).content.decode(), gloria)
    t('quem não abre as Sangrias vê os valores, sem o atalho', 'detergente e pano' in g and '/contagem-caixa/sangrias/' not in g)
    v = cv.get(F).content.decode()
    t('visualizador vê a sangria do dia, só da loja dele', 'detergente e pano' in v and 'depósito da Serra' not in v and 'R$ 69,00' in v)

    print('App')
    r = Client().post('/api/mobile/v1/auth/login/', {'email': gestor.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                      content_type='application/json')
    app = Client(HTTP_AUTHORIZATION=f"Bearer {r.json().get('token')}")
    j = app.get('/api/mobile/v1/m/financeiro/fechamento/', {'data': '2026-10-20'})
    linha = next((l for l in j.json()['linhas'] if l['loja']['id'] == gloria.id), {}) if j.status_code == 200 else {}
    mv = linha.get('movimento') or {}
    t('o app recebe as sangrias, os depósitos e o saldo', mv.get('sangrias_registradas') == 69.0 and mv.get('depositos') == 300.0
      and mv.get('saldo') is not None and len(mv.get('sangrias') or []) == 5, (j.status_code, mv))

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
