"""Conta a pagar "Recorrente" (03/12/2026). Banco descartável; nada sai para a rede.

Pedido: "Ao Lançar uma conta a pagar, adicionar a opção 'recorrente', E aí a partir disso, a despesa constará
todos os meses no dia do vencimento".
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fincr-'))
(PASTA / 'zz_fincr_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fincr'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fincr-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fincr_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model

import io
from datetime import date, timedelta
from decimal import Decimal as D

import openpyxl
import requests
from django.utils import timezone

from financeiro import recorrentes as regra, servicos
from financeiro.models import (AcessoFinanceiro, ContaBancaria, DespesaMes, DespesaMesTitulo, DespesaRecorrente,
                               LogFinanceiro, PlanoConta, Titulo)
from financeiro.permissoes import CHAVES, ROTULO_AREA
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
    raise AssertionError('o teste tentou sair para a rede')


HOJE = timezone.localdate()
ESTE_MES = HOJE.replace(day=1)
URL = '/financeiro/recorrentes/'


def mes_atras(n):
    return servicos.somar_meses(ESTE_MES, -n)


def despesa(nome='Água Loja A', loja=None, valor='100.00', dia=10, inicio=None, **extra):
    campos = dict(nome=nome, tipo=extra.pop('tipo', 'Água'), loja=loja, valor_esperado=D(valor), dia_vencimento=dia,
                  inicio=inicio or ESTE_MES, **extra)
    return servicos.criar_despesa(campos)


def titulo(descricao, venc, valor='100.00', loja=None, doc='', nome='', plano=None):
    return servicos.criar_titulos({'tipo': 'PAGAR', 'descricao': descricao, 'vencimento': venc, 'valor': D(valor),
                                   'loja': loja, 'pessoa_documento': doc, 'pessoa_nome': nome, 'plano': plano})[0]


from core.agendador_diario import TAREFAS
from financeiro.models import RateioTitulo


def recorrentes_de(despesa_obj):
    return list(Titulo.objects.filter(vinculo_recorrente__mes__despesa=despesa_obj).order_by('vencimento'))


with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede):
    loja_a = Sector.objects.create(name='Loja ZZ A', adabas='ZZA1')
    loja_b = Sector.objects.create(name='Loja ZZ B', adabas='ZZB1')
    chefe = User.objects.create_user(username='zzz.chefe', email='zzz.chefe@exemplo-teste.local', password='S3nha!teste',
                                     first_name='ZZ', last_name='Chefe', sector=loja_a, hierarchy='SUPERADMIN')
    c = Client()
    c.force_login(chefe)
    PROXIMO = servicos.somar_meses(ESTE_MES, 1)

    print('Tela')
    html = c.get('/financeiro/pagar/').content.decode()
    t('Lançar conta a pagar tem a opção "Recorrente"', 'name="recorrente"' in html and 'finRecorrente' in html)
    t('Contas a receber não tem', 'name="recorrente"' not in c.get('/financeiro/receber/').content.decode())
    t('a tarefa diária está no agendador', any(x[0] == 'financeiro_recorrentes' for x in TAREFAS))

    print('Lançar como recorrente')
    venc = ESTE_MES.replace(day=10)
    # 08/12/2026: conta a pagar exige o plano de contas.
    plano_zz = PlanoConta.objects.get_or_create(codigo='ZZ.REC.1', defaults={'nome': 'ZZ Aluguel', 'tipo': 'DESPESA'})[0]
    base = {'plano': str(plano_zz.pk), 'descricao': 'Aluguel Loja A', 'pessoa_nome': 'Imobiliária ZZ', 'vencimento': venc.isoformat(),
            'valor': '1.500,00', 'loja': str(loja_a.id), 'forma': 'PIX', 'pix_favorecido': 'chave@zz.test',
            'observacao': 'contrato 12', 'parcelas': '1', 'intervalo': 'MENSAL', 'valor_modo': 'total', 'recorrente': '1'}
    r = c.post('/financeiro/pagar/novo/', base, follow=True)
    primeiro = Titulo.objects.get(descricao='Aluguel Loja A')
    d = DespesaRecorrente.objects.filter(titulo_modelo=primeiro).first()
    t('vira despesa recorrente que lança sozinha', d is not None and d.lanca_titulo and d.ativa
      and d.dia_vencimento == 10 and d.valor_esperado == D('1500.00') and d.loja_id == loja_a.id, d and vars(d))
    t('o título lançado fica no mês dele', DespesaMesTitulo.objects.filter(titulo=primeiro, mes__despesa=d,
                                                                          mes__competencia=ESTE_MES).exists())
    lista = recorrentes_de(d)
    seguinte = lista[-1] if len(lista) == 2 else None
    t('o mês que vem já aparece em Contas a pagar', seguinte is not None and seguinte.vencimento == PROXIMO.replace(day=10)
      and seguinte.valor == D('1500.00') and seguinte.status == 'ABERTO', [(x.descricao, x.vencimento) for x in lista])
    t('… com o mês na descrição, origem Recorrente e a forma/PIX/observação do original', seguinte is not None
      and seguinte.descricao == f'Aluguel Loja A - {PROXIMO:%m/%Y}' and seguinte.origem == 'RECORRENTE'
      and seguinte.forma == 'PIX' and seguinte.pix_favorecido == 'chave@zz.test' and seguinte.observacao == 'contrato 12'
      and seguinte.pessoa_nome == 'Imobiliária ZZ' and seguinte.loja_id == loja_a.id and seguinte.competencia == PROXIMO)
    t('a mensagem avisa que volta todo mês', 'volta todo mês no dia 10' in r.content.decode(), r.status_code)
    d.refresh_from_db()
    t('lançado até o mês que vem', d.lancado_ate == PROXIMO)
    servicos.lancar_recorrentes()
    c.get('/financeiro/pagar/')
    t('abrir de novo não duplica', len(recorrentes_de(d)) == 2)

    print('O tempo passa')
    daqui_2 = servicos.somar_meses(ESTE_MES, 2)
    novos = servicos.lancar_recorrentes(hoje=daqui_2.replace(day=5))
    t('dois meses depois: lança o mês e o seguinte', [x.vencimento for x in novos]
      == [daqui_2.replace(day=10), servicos.somar_meses(ESTE_MES, 3).replace(day=10)], [x.vencimento for x in novos])
    ultimo = novos[-1]
    servicos.cancelar_titulo(ultimo, 'não veio a conta', usuario=chefe)
    servicos.lancar_recorrentes(hoje=daqui_2.replace(day=20))
    t('título cancelado não volta', len(recorrentes_de(d)) == 4)
    DespesaRecorrente.objects.filter(pk=d.pk).update(lancado_ate=ESTE_MES)
    DespesaMes.objects.filter(despesa=d, competencia=PROXIMO).update(sem_cobranca=True)
    DespesaMesTitulo.objects.filter(titulo=seguinte).delete()
    antes = Titulo.objects.count()
    servicos.lancar_recorrentes(hoje=HOJE)
    t('mês marcado "sem cobrança" não ganha título', Titulo.objects.count() == antes)

    print('Dia 31 e parar')
    r = c.post('/financeiro/pagar/novo/', dict(base, descricao='Internet Loja A', vencimento='2027-01-31', valor='99,90',
                                               forma='', pix_favorecido='', observacao=''))
    d31 = DespesaRecorrente.objects.get(nome='Internet Loja A')
    novos = servicos.lancar_recorrentes(hoje=date(2027, 2, 3), despesas=[d31.pk])
    t('dia 31: fevereiro vence no último dia, março no 31', [x.vencimento for x in novos]
      == [date(2027, 2, 28), date(2027, 3, 31)], [x.vencimento for x in novos])
    r = c.post(f'/financeiro/recorrentes/{d31.pk}/editar/', {
        'nome': d31.nome, 'tipo': d31.tipo, 'loja': str(loja_a.id), 'valor_esperado': '99,90', 'dia_vencimento': '31',
        'inicio': '2027-01', 'ativa': 'on', 'lanca_titulo': 'off', 'plano': str(plano_zz.pk)})
    d31.refresh_from_db()
    t('desmarcar "lança sozinha" na despesa', not d31.lanca_titulo)
    t('… e não lança mais', servicos.lancar_recorrentes(hoje=date(2027, 6, 1), despesas=[d31.pk]) == [])
    html = c.get(f'/financeiro/recorrentes/{d31.pk}/editar/').content.decode()
    t('o cadastro da despesa tem a opção de lançar sozinha', 'name="lanca_titulo"' in html)

    print('Antecipar no fim de semana (14/12/2026)')
    t('a opção aparece junto do "Recorrente"', 'name="antecipar_fim_de_semana"' in c.get('/financeiro/pagar/').content.decode())
    # 14/02/2027 é domingo; 14/03 também; 14/04 é quarta.
    r = c.post('/financeiro/pagar/novo/', dict(base, descricao='Seguro ZZ', vencimento='2027-02-14',
                                               antecipar_fim_de_semana='1'), follow=True)
    da = DespesaRecorrente.objects.get(nome='Seguro ZZ')
    t('a primeira já sai na sexta anterior', Titulo.objects.get(descricao='Seguro ZZ').vencimento == date(2027, 2, 12))
    t('… e o dia que se repete é o digitado', da.antecipar_fim_de_semana and da.dia_vencimento == 14)
    t('… a mensagem diz isso', 'antecipando para a sexta-feira' in r.content.decode())
    novos = servicos.lancar_recorrentes(hoje=date(2027, 3, 2), despesas=[da.pk])
    t('domingo antecipa, dia de semana não', [x.vencimento for x in novos] == [date(2027, 3, 12), date(2027, 4, 14)],
      [x.vencimento for x in novos])
    # 01/05/2027 é sábado: a sexta é 30/04, do mês de trás, e a competência continua maio.
    r = c.post('/financeiro/pagar/novo/', dict(base, descricao='Dia 1 ZZ', vencimento='2027-05-01', antecipar_fim_de_semana='1'))
    d1 = Titulo.objects.get(descricao='Dia 1 ZZ')
    dd = DespesaRecorrente.objects.get(nome='Dia 1 ZZ')
    t('dia 1º no sábado: vence no mês anterior, competência não muda', d1.vencimento == date(2027, 4, 30)
      and d1.competencia == date(2027, 5, 1) and dd.inicio == date(2027, 5, 1) and dd.dia_vencimento == 1,
      (d1.vencimento, d1.competencia, dd.inicio))
    t('… ligado ao mês certo', DespesaMesTitulo.objects.filter(titulo=d1, mes__competencia=date(2027, 5, 1)).exists())
    c.post('/financeiro/pagar/novo/', dict(base, descricao='Sem antecipar ZZ', vencimento='2027-02-14'))
    t('sem marcar, o domingo fica', Titulo.objects.get(descricao='Sem antecipar ZZ').vencimento == date(2027, 2, 14)
      and not DespesaRecorrente.objects.get(nome='Sem antecipar ZZ').antecipar_fim_de_semana)
    c.post('/financeiro/pagar/novo/', {k: v for k, v in base.items() if k != 'recorrente'}
           | {'descricao': 'Só antecipar ZZ', 'vencimento': '2027-02-14', 'antecipar_fim_de_semana': '1'})
    t('só vale com "Recorrente"', Titulo.objects.get(descricao='Só antecipar ZZ').vencimento == date(2027, 2, 14))
    c.post(f'/financeiro/recorrentes/{da.pk}/editar/', {
        'nome': da.nome, 'tipo': da.tipo, 'loja': str(loja_a.id), 'valor_esperado': '99,90', 'dia_vencimento': '14',
        'inicio': '2027-02', 'ativa': 'on', 'lanca_titulo': 'on', 'antecipar_fim_de_semana': 'off', 'plano': str(plano_zz.pk)})
    da.refresh_from_db()
    t('dá para desligar no cadastro da despesa', not da.antecipar_fim_de_semana and da.lanca_titulo)
    t('… e ligar por lá', 'name="antecipar_fim_de_semana"' in c.get(f'/financeiro/recorrentes/{da.pk}/editar/').content.decode())

    print('Recusas e rateio')
    antes = Titulo.objects.count()
    r = c.post('/financeiro/pagar/novo/', dict(base, descricao='Parcelado ZZ', parcelas='3'))
    t('recorrente com parcelas é recusado (nada lançado)', Titulo.objects.count() == antes
      and not DespesaRecorrente.objects.filter(nome='Parcelado ZZ').exists())
    r = c.post('/financeiro/pagar/novo/', dict(base, descricao='Aluguel Loja A'))
    t('mesmo nome ativo na mesma loja: recusa sem lançar o título', Titulo.objects.filter(descricao='Aluguel Loja A').count() == 1)
    r = c.post('/financeiro/pagar/novo/', dict(base, descricao='Energia rateada', valor='1.000,00', loja='', ratear='1',
                                               rateio_loja=[str(loja_a.id), str(loja_b.id)], rateio_valor=['600,00', '400,00']))
    dr = DespesaRecorrente.objects.filter(nome='Energia rateada').first()
    prox = recorrentes_de(dr)[-1] if dr else None
    t('o rateio entre lojas vem junto no mês seguinte', prox is not None and prox.vencimento.month == PROXIMO.month
      and sorted(RateioTitulo.objects.filter(titulo=prox).values_list('valor', flat=True)) == [D('400.00'), D('600.00')])
    r = c.post('/financeiro/receber/novo/', dict(base, descricao='Receber ZZ'))
    t('a receber ignora o "recorrente"', Titulo.objects.filter(descricao='Receber ZZ').count() == 1
      and not DespesaRecorrente.objects.filter(nome='Receber ZZ').exists())
    sem = c.post('/financeiro/pagar/novo/', {k: v for k, v in base.items() if k != 'recorrente'} | {'descricao': 'Avulso ZZ'})
    t('sem marcar, continua um título só', Titulo.objects.filter(descricao__startswith='Avulso ZZ').count() == 1
      and not DespesaRecorrente.objects.filter(nome='Avulso ZZ').exists())

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
