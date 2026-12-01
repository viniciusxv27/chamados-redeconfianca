"""/fibras (01/12/2026): "Ao tentar cruzar está dando erro" e "desde a última atualização zerou".

- Cruzar UM mês não desfaz o que outro mês já cruzou: o Cruzar de dezembro (Esteira só até 24/11)
  zerava os vínculos e o "não lançadas" da Esteira inteira, e a /fibras/ ficava zerada.
- A lista abre do mês da última Esteira até o fim do mês corrente quando a Esteira ainda não chegou
  no mês (na virada do mês ela abria só no mês novo, sem Esteira nenhuma).
- O Vivo GO é lido por faixa de datas (YEAR()/MONTH() não usavam o índice: 11–15 s por mês, e o
  Cruzar passava de um minuto) e o sync não busca mês que ainda não começou.

Transação desfeita no fim; cache em memória; datas de 2031; o MySQL é falso; aviso ao vendedor não é chamado.
"""
import io
import os
import sys
from datetime import date
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cp'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cp2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import pandas as pd
import requests
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client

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
    raise AssertionError('o teste tentou sair para a rede')


MAR, ABR = date(2031, 3, 10), date(2031, 4, 10)


def analitico(linhas):
    """ANALÍTICO DE VENDAS com as colunas do arquivo real: (ordem, status, data de criação)."""
    cols = ['ANOMES', 'DATA_CRIACAO', 'DATA_MOVIMENTO', 'DATA_AGENDA', 'PERIODO_AGENDA', 'SLA AGENDA',
            'ETAPA INSTALACAO', 'STATUS INSTALACAO', 'MOTIVO', 'FONTE', 'ORDEM', 'CPF', 'ORIGEM', 'SEGMENTO_CLIENTE',
            'SERVICO', 'PRODUTO', 'CANAL INSTALACAO', 'ADABAS', 'REGIONAL', 'TERRITORIO', 'UF', 'CIDADE_CLIENTE',
            'ARMARIO', 'LOGRADOURO', 'CEP', 'NUMERO', 'LOGIN', 'NOME VENDEDOR', 'RESULTADO VISITA', 'TIPO PAGAMENTO',
            'ENVIO PAGAMENTO', 'ATUALIZACAO CONTATO', 'CONTATO OK ', 'QUALIDADE CONTATO ', 'VENDA COMISSIONADA']
    etapa = {'1': '1. INSTALADA', '2': '2. CANCELADA', '3': '3. PENDENTE'}
    rows = []
    for ordem, status, quando in linhas:
        r = dict.fromkeys(cols)
        r.update({'ANOMES': int(quando.strftime('%Y%m')), 'DATA_CRIACAO': pd.Timestamp(quando),
                  'DATA_MOVIMENTO': pd.Timestamp(quando), 'ETAPA INSTALACAO': etapa[status[0]],
                  'STATUS INSTALACAO': status, 'ORDEM': int(ordem), 'SEGMENTO_CLIENTE': 'B2C',
                  'PRODUTO': 'VIVO TOTAL ESSENCIAL 600MEGA', 'ADABAS': 'ZZC001', 'NOME VENDEDOR': 'ZZ VENDEDOR',
                  'VENDA COMISSIONADA': 'S'})
        rows.append(r)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as w:
        pd.DataFrame(rows, columns=cols).to_excel(w, index=False, sheet_name='Export')
    buf.seek(0)
    buf.name = 'ANALITICO DE VENDAS.xlsx'
    return buf


marcador = transaction.atomic()
marcador.__enter__()
try:
    import pymysql
    from fibras import services, validacao, views as fviews
    from fibras.models import AcessoFibras, EsteiraVenda, Fibra, PlanilhaOrdemInconsistente
    from fibras.permissoes import CHAVES, completar
    from users.models import Sector

    SQL = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, args=()):
            SQL.append((sql, list(args)))
        def fetchall(self): return []

    class Conexao:
        def cursor(self): return Cursor()
        def close(self): pass

    print('== O VIVO GO POR FAIXA DE DATAS ==')
    with mock.patch.object(pymysql, 'connect', lambda **k: Conexao()):
        services.fetch_fibras_from_mysql(year=2031, month=12)
    sql, args = SQL[-1]
    t('sem YEAR()/MONTH() na coluna (o índice de data vale)', 'YEAR(' not in sql and 'MONTH(' not in sql, sql)
    t('dezembro = 01/12 até antes de 01/01 do ano seguinte', args == [date(2031, 12, 1), date(2032, 1, 1)], args)

    meses = []
    with mock.patch.object(services, 'sync_fibras',
                           lambda year, month: meses.append((year, month)) or {'created': 0, 'updated': 0,
                                                                                'total_in_source': 0}), \
            mock.patch('django.utils.timezone.localdate', lambda *a, **k: date(2031, 12, 5)):
        services.sync_fibras_periodo(date(2031, 11, 30), date(2032, 1, 1))
    t('o sync do Cruzar de dezembro não busca janeiro (mês que nem começou)', meses == [(2031, 11), (2031, 12)], meses)

    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede), \
            mock.patch.object(pymysql, 'connect', lambda **k: Conexao()), \
            mock.patch.object(services, 'sync_fibras', return_value={'created': 0, 'updated': 0, 'total_in_source': 0}), \
            mock.patch.object(services, 'atualizar_do_vivogo', lambda *a, **k: 0), \
            mock.patch.object(services, '_notify_vendor', lambda *a, **k: None):
        Sector.objects.create(name='ZZ LOJA CP', adabas='ZZC001')
        ilha = User.objects.create_user(username='zzcp.ilha', email='zzcp.ilha@exemplo-teste.local', password='x',
                                        first_name='ZZ', last_name='Ilha', hierarchy='SUPERVISOR')
        AcessoFibras.objects.create(user=ilha, permissoes=completar(CHAVES))

        def fibra(venda, prot, quando):
            return Fibra.objects.create(numero_da_venda=venda, numero_protocolo=prot, pdv='ZZ LOJA CP',
                                        data_da_venda=quando, cpf='12345678909', cliente=f'Cliente {venda}',
                                        vendedor='ZZ VENDEDOR', pilar='FIXA', servico_tecnico='Alta Banda Larga',
                                        valor=100, status=Fibra.STATUS_AGENDADO)

        f_mar = fibra('ZZCP1', '8310000001', MAR)
        f_abr = fibra('ZZCP2', '8310000002', ABR)
        validacao.importar_esteira(analitico([('8310000001', '1.1 INSTALADA', MAR),
                                              ('8310000009', '3.5 AGENDADA', MAR),    # sem venda: "não lançada"
                                              ('8310000002', '1.1 INSTALADA', ABR)]),
                                   nome='ANALITICO DE VENDAS.xlsx', by_user=ilha)
        imp = validacao.ultima_importacao()
        est = {e.ordem: e for e in EsteiraVenda.objects.filter(importacao=imp)}
        base = {'janela': 1, 'lojas': ['ZZC001'], 'etapas': []}

        print('\n== CRUZAR MARÇO E ABRIL ==')
        validacao.executar(dict(base, ini='2031-03-01', fim='2031-04-30'), by_user=ilha, notificar=False)
        for e in est.values():
            e.refresh_from_db()
        t('as duas ORDENS ficam ligadas às vendas', est['8310000001'].fibra_id == f_mar.id
          and est['8310000002'].fibra_id == f_abr.id, (est['8310000001'].fibra_id, est['8310000002'].fibra_id))
        t('a ORDEM sem venda fica como não lançada (no escopo, sem venda)',
          est['8310000009'].no_escopo and est['8310000009'].fibra_id is None)
        t('e entra nas ordens inconsistentes', PlanilhaOrdemInconsistente.objects.filter(ordem='8310000009').exists())

        print('\n== CRUZAR SÓ ABRIL NÃO DESFAZ MARÇO ==')
        cruz = validacao.executar(dict(base, ini='2031-04-01', fim='2031-04-30'), by_user=ilha, notificar=False)
        for e in est.values():
            e.refresh_from_db()
        t('o vínculo de março continua', est['8310000001'].fibra_id == f_mar.id and est['8310000001'].no_escopo,
          (est['8310000001'].fibra_id, est['8310000001'].no_escopo))
        t('o "não lançada" de março continua', est['8310000009'].no_escopo and est['8310000009'].fibra_id is None)
        t('e continua nas ordens inconsistentes',
          PlanilhaOrdemInconsistente.objects.filter(ordem='8310000009').exists())
        t('abril é refeito (ligado de novo)', est['8310000002'].fibra_id == f_abr.id and est['8310000002'].no_escopo)
        res = validacao.resultado_json(cruz)
        t('o resultado de abril lista só os não lançados de abril', res['nl'] == [], res['nl'])

        print('\n== CRUZAR UM MÊS SEM ESTEIRA (o "dezembro") NÃO ZERA NADA ==')
        validacao.executar(dict(base, ini='2031-05-01', fim='2031-05-31'), by_user=ilha, notificar=False)
        for e in est.values():
            e.refresh_from_db()
        t('março e abril seguem ligados', est['8310000001'].fibra_id == f_mar.id
          and est['8310000002'].fibra_id == f_abr.id and est['8310000009'].no_escopo)

        print('\n== O PERÍODO PADRÃO DA LISTA ==')
        with mock.patch('django.utils.timezone.localdate', lambda *a, **k: date(2031, 5, 15)):
            de, ate = fviews._periodo_padrao()
        t('Esteira até 10/04 e hoje 15/05 → de 01/04 a 31/05', (de, ate) == (date(2031, 4, 1), date(2031, 5, 31)),
          (de, ate))
        with mock.patch('django.utils.timezone.localdate', lambda *a, **k: date(2031, 4, 20)):
            de, ate = fviews._periodo_padrao()
        t('Esteira já no mês corrente → só o mês', (de, ate) == (date(2031, 4, 1), date(2031, 4, 30)), (de, ate))

        ci = Client()
        ci.force_login(ilha)
        with mock.patch('django.utils.timezone.localdate', lambda *a, **k: date(2031, 5, 15)):
            html = ci.get('/fibras/').content.decode()
        t('a lista abre já com a venda de abril', 'ZZCP2' in html and 'ZZCP1' not in html)
        t('mostra até onde a Esteira vai', 'com ORDENS até 10/04/2031' in html)
        t('e o Cruzar usa o mesmo período', 'data-ini="2031-04-01"' in html and 'data-fim="2031-05-31"' in html)
        t('quem pede ?periodo=todos vê tudo', 'ZZCP1' in ci.get('/fibras/?periodo=todos').content.decode())
        t('o botão explica quando o servidor cai no meio (502/504)', 'demorou demais' in html)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    print('\nrollback: nada deste teste foi gravado.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
