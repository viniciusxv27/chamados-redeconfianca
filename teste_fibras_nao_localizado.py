"""/fibras (30/11/2026): as vendas "Não localizado" são relidas no Vivo GO (TABELA vendas_servicos, não a view
vendas_servicos_2026) antes de cada cruzamento e, se acharem a ORDEM, a Esteira manda nelas mesmo com status ou
agendamento postos à mão. Quem já estava localizado continua com o "à mão" valendo.

Transação desfeita no fim; cache em memória; datas de 2031; o MySQL é falso; aviso ao vendedor não é chamado.
"""
import io
import os
import sys
from datetime import date, datetime
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-nl'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-nl2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import pandas as pd
import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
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


D = date(2031, 3, 10)


def analitico(linhas):
    """ANALÍTICO DE VENDAS com as colunas do arquivo real: (ordem, status, agenda)."""
    cols = ['ANOMES', 'DATA_CRIACAO', 'DATA_MOVIMENTO', 'DATA_AGENDA', 'PERIODO_AGENDA', 'SLA AGENDA',
            'ETAPA INSTALACAO', 'STATUS INSTALACAO', 'MOTIVO', 'FONTE', 'ORDEM', 'CPF', 'ORIGEM', 'SEGMENTO_CLIENTE',
            'SERVICO', 'PRODUTO', 'CANAL INSTALACAO', 'ADABAS', 'REGIONAL', 'TERRITORIO', 'UF', 'CIDADE_CLIENTE',
            'ARMARIO', 'LOGRADOURO', 'CEP', 'NUMERO', 'LOGIN', 'NOME VENDEDOR', 'RESULTADO VISITA', 'TIPO PAGAMENTO',
            'ENVIO PAGAMENTO', 'ATUALIZACAO CONTATO', 'CONTATO OK ', 'QUALIDADE CONTATO ', 'VENDA COMISSIONADA']
    etapa = {'1': '1. INSTALADA', '2': '2. CANCELADA', '3': '3. PENDENTE'}
    rows = []
    for ordem, status, agenda in linhas:
        r = dict.fromkeys(cols)
        r.update({'ANOMES': 203103, 'DATA_CRIACAO': pd.Timestamp(D), 'DATA_MOVIMENTO': pd.Timestamp(D),
                  'DATA_AGENDA': pd.Timestamp(agenda) if agenda else None, 'ETAPA INSTALACAO': etapa[status[0]],
                  'STATUS INSTALACAO': status, 'ORDEM': int(ordem), 'SEGMENTO_CLIENTE': 'B2C',
                  'PRODUTO': 'VIVO TOTAL ESSENCIAL 600MEGA', 'ADABAS': 'ZZN001', 'NOME VENDEDOR': 'ZZ VENDEDOR',
                  'VENDA COMISSIONADA': 'S'})
        rows.append(r)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as w:
        pd.DataFrame(rows, columns=cols).to_excel(w, index=False, sheet_name='Export')
    return buf.getvalue()


marcador = transaction.atomic()
marcador.__enter__()
try:
    import pymysql
    from fibras import services, validacao
    from fibras.models import AcessoFibras, Fibra, FibraStatusHistory
    from fibras.permissoes import CHAVES, completar
    from users.models import Sector

    SQL = []
    VIVOGO = {}   # ID_da_venda -> protocolo "corrigido" no Vivo GO

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, args=()):
            SQL.append(sql)
            self.args = list(args)
        def fetchall(self):
            linhas = []
            for venda in self.args:
                if venda in VIVOGO:
                    linhas.append((venda, VIVOGO[venda], '123.456.789-09', f'Cliente {venda}', '', '', 'PLANO', 100,
                                   'ZZ LOJA NL', 'ZZ VENDEDOR', D, 'FIXA', 'Alta Banda Larga', '1', None))
            return linhas

    class Conexao:
        def cursor(self): return Cursor()
        def close(self): pass

    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede), \
            mock.patch.object(pymysql, 'connect', lambda **k: Conexao()), \
            mock.patch.object(services, 'sync_fibras', return_value={'created': 0, 'updated': 0, 'total_in_source': 0}), \
            mock.patch.object(services, '_notify_vendor', lambda *a, **k: None):
        Sector.objects.create(name='ZZ LOJA NL', adabas='ZZN001')
        ilha = User.objects.create_user(username='zznl.ilha', email='zznl.ilha@exemplo-teste.local', password='x',
                                        first_name='ZZ', last_name='Ilha', hierarchy='SUPERVISOR')
        AcessoFibras.objects.create(user=ilha, permissoes=completar(CHAVES))
        ci = Client()
        ci.force_login(ilha)

        def fibra(venda, prot, **kw):
            return Fibra.objects.create(numero_da_venda=venda, numero_protocolo=prot, pdv='ZZ LOJA NL', data_da_venda=D,
                                        cpf='12345678909', cliente=f'Cliente {venda}', vendedor='ZZ VENDEDOR', pilar='FIXA',
                                        servico_tecnico='Alta Banda Larga', valor=100,
                                        status=kw.pop('status', Fibra.STATUS_AGENDADO), **kw)

        def importar(*linhas):
            r = ci.post('/fibras/importar/', {'planilha': SimpleUploadedFile('ANALITICO DE VENDAS.xlsx', analitico(linhas)),
                                              'voltar': '/fibras/?periodo=todos'})
            assert r.status_code == 302, r.status_code

        f_loc = fibra('ZZN2', '8300000002')                  # vai ser localizada na 1ª importação
        print('== 1ª importação: localiza a ZZN2 ==')
        importar(('8300000002', '1.1 INSTALADA', None))
        f_loc.refresh_from_db()
        t('ZZN2 localizada e instalada', f_loc.status == Fibra.STATUS_INSTALADO and f_loc.ordem_vinculada == '8300000002',
          (f_loc.status, f_loc.ordem_vinculada))

        # Depois disso: a ZZN2 ganha status à mão; a ZZN1 entra com protocolo errado e status/agenda à mão.
        services.change_status(f_loc, Fibra.STATUS_PENDENTE_RETENCAO, changed_by=ilha)
        f_nl = fibra('ZZN1', '8399999999')
        services.change_status(f_nl, Fibra.STATUS_PENDENTE_RETENCAO, changed_by=ilha)
        services.mudar_agendamento(f_nl, date(2031, 3, 20), changed_by=ilha)
        f_fica = fibra('ZZN3', '8377777777')                # não localizada e continua sem par
        services.change_status(f_fica, Fibra.STATUS_PROBLEMA, changed_by=ilha)
        VIVOGO['ZZN1'] = '8300000001'                       # protocolo corrigido no Vivo GO

        print('== 2ª importação: relê as "Não localizado" no Vivo GO ==')
        SQL.clear()
        importar(('8300000002', '1.1 INSTALADA', None), ('8300000001', '3.5 AGENDADA', '2031-03-25 08:30'))
        for f in (f_loc, f_nl, f_fica):
            f.refresh_from_db()
        lidas = [x for x in SQL if 'ID_da_venda' in x]
        t('relê pela TABELA vendas_servicos', lidas and all('FROM vendas_servicos WHERE' in x for x in lidas), lidas[:1])
        t('não usa a view vendas_servicos_2026', not any('vendas_servicos_2026' in x for x in SQL))
        t('protocolo corrigido no Vivo GO veio para o portal', f_nl.numero_protocolo == '8300000001', f_nl.numero_protocolo)
        t('achou a ORDEM', f_nl.ordem_vinculada == '8300000001' and f_nl.status_cruzamento == 'Localizada',
          (f_nl.ordem_vinculada, f_nl.status_cruzamento))
        # 08/12/2026: o status posto à mão manda, mesmo na venda que estava "Não localizado".
        t('status à mão continua mesmo achando a ORDEM', f_nl.status == Fibra.STATUS_PENDENTE_RETENCAO
          and f_nl.status_manual, (f_nl.status, f_nl.status_manual))
        t('agendamento da Esteira mesmo com agendamento à mão', f_nl.data_agendamento == date(2031, 3, 25)
          and not f_nl.agendamento_manual, (f_nl.data_agendamento, f_nl.agendamento_manual))
        h = list(FibraStatusHistory.objects.filter(fibra=f_nl).values_list('retorno', flat=True))
        t('histórico explica a troca do agendamento', any('Não localizado' in x and 'achou a ORDEM' in x for x in h), h[:3])
        t('já localizada: o status à mão continua valendo', f_loc.status == Fibra.STATUS_PENDENTE_RETENCAO
          and f_loc.status_manual, (f_loc.status, f_loc.status_manual))
        t('não localizada sem par: o à mão continua', f_fica.status == Fibra.STATUS_PROBLEMA and f_fica.status_manual)

        print('== 3ª importação: o status à mão continua ==')
        importar(('8300000002', '1.1 INSTALADA', None), ('8300000001', '1.1 INSTALADA', None))
        f_nl.refresh_from_db()
        t('a ZZN1 segue no status posto à mão', f_nl.status == Fibra.STATUS_PENDENTE_RETENCAO and f_nl.status_manual,
          f_nl.status)
        from fibras import quadro
        t('e não aparece em "Não localizado"', not quadro.e_nao_localizado(f_nl, quadro.calcular_cortes()))

        print('== "Cruzar" (sem importar) também relê no Vivo GO ==')
        f_cruz = fibra('ZZN5', '8366666666')                # protocolo errado, status à mão
        services.change_status(f_cruz, Fibra.STATUS_PENDENTE_TECNICA, changed_by=ilha)
        importar(('8300000002', '1.1 INSTALADA', None), ('8300000001', '1.1 INSTALADA', None),
                 ('8300000005', '3.5 AGENDADA', None))       # a ORDEM certa já está na Esteira guardada
        f_cruz.refresh_from_db()
        t('antes da correção no Vivo GO, segue não localizada e à mão', f_cruz.status_cruzamento == 'Não localizada'
          and f_cruz.status_manual, (f_cruz.status_cruzamento, f_cruz.status_manual))
        VIVOGO['ZZN5'] = '8300000005'                       # corrigido no Vivo GO depois da importação
        SQL.clear()
        validacao.executar(validacao.parametros_atuais(), by_user=ilha, origem='manual', notificar=False)
        f_cruz.refresh_from_db()
        t('o cruzamento relê pela tabela vendas_servicos', any('FROM vendas_servicos WHERE' in x for x in SQL))
        t('achou a ORDEM no "Cruzar" e manteve o status posto à mão', f_cruz.ordem_vinculada == '8300000005'
          and f_cruz.status == Fibra.STATUS_PENDENTE_TECNICA and f_cruz.status_manual,
          (f_cruz.ordem_vinculada, f_cruz.status, f_cruz.status_manual))

        print('== Vivo GO fora do ar ==')
        def cai(**k):
            raise pymysql.err.OperationalError(2003, 'fora')
        with mock.patch.object(pymysql, 'connect', cai):
            importar(('8300000002', '1.1 INSTALADA', None))
        t('importação segue sem a releitura', True)
finally:
    marcador.__exit__(Exception, Exception('desfaz'), None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
