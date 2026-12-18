"""Vendas: importação do relatório analítico de serviços do Vivo GO (vendas/importar_servicos.py, 18/12/2026).

Pedido: "em /vendas * Importe as vendas da Loja Montserrat". Banco descartável; CSV sintético.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-vendas-impserv-'))
(PASTA / 'zz_vendas_impserv_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-impserv'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-vendas-impserv-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_vendas_impserv_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from users.models import Sector  # noqa: E402
from vendas import indicadores as ind  # noqa: E402
from vendas.importar_servicos import classificar, importar  # noqa: E402
from vendas.models import Venda, VendaServico  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


COLS = ['Filial', 'UF', 'Serviço', 'Serviço Remuneração', 'Nº da Venda', 'Data', 'Hora da Venda', 'Vendedor',
        'CPF do Vendedor', 'Nome Cliente', 'CPF/CNPJ', 'Plano', 'Grupamento Plano', 'Tipo Troca/Migração',
        'Valor Troca/Migração', 'Tipo Habilitação', 'Acesso', 'Portabilidade', 'Operadora de Origem', 'ICCID',
        'Status BKO', 'Status do Serviço', 'Valor Plano', 'Receita', 'Segmento']


def linha(**kw):
    base = dict.fromkeys(COLS, '')
    base.update({'Filial': 'LOJA X', 'UF': 'ES', 'Data': '05/12/2026', 'Hora da Venda': '10:30:00',
                 'Vendedor': 'ANA TESTE', 'CPF do Vendedor': '529.982.247-25', 'Nome Cliente': 'CLIENTE UM',
                 'CPF/CNPJ': '111.444.777-35', 'Tipo Troca/Migração': '-', 'Tipo Habilitação': '-',
                 'Status BKO': 'Não avaliado', 'Status do Serviço': 'Não avaliado', 'Segmento': 'MOVEL',
                 'Acesso': '27 99999-0001', 'ICCID': "'"})
    base.update(kw)
    return base


def csv_de(linhas):
    return ('\r\n'.join([';'.join(COLS)] + [';'.join(l[c] for c in COLS) for l in linhas]) + '\r\n').encode('latin-1')


LINHAS = [
    linha(**{'Nº da Venda': '100', 'Serviço': 'Alta Controle', 'Plano': 'Vivo Controle IV 13GB',
             'Grupamento Plano': 'CONTROLE BTL', 'Tipo Habilitação': 'Habilitação', 'Valor Plano': '49',
             'Receita': '49', 'ICCID': "'89551092270012190595"}),
    linha(**{'Nº da Venda': '100', 'Serviço': 'SVA Móvel', 'Plano': 'Gemini Google', 'Segmento': 'SVA',
             'Valor Plano': '24,99', 'Receita': '24,99'}),
    linha(**{'Nº da Venda': '101', 'Serviço': 'Upgrade de Controle-Controle', 'Plano': 'Controle 15GB',
             'Grupamento Plano': 'CONTROLE ENTRADA', 'Tipo Troca/Migração': 'UPGRADE Vivo Controle 9GB III',
             'Valor Troca/Migração': '45', 'Valor Plano': '57', 'Receita': '12', 'Hora da Venda': '15:00:00'}),
    linha(**{'Nº da Venda': '102', 'Serviço': 'Migração Pré-Controle', 'Plano': 'Vivo Controle II',
             'Grupamento Plano': 'CONTROLE BTL', 'Tipo Troca/Migração': 'UPGRADE PRE PAGO',
             'Valor Troca/Migração': '0', 'Valor Plano': '45', 'Receita': '45'}),
    linha(**{'Nº da Venda': '103', 'Serviço': 'Troca Fidelizada', 'Plano': 'Pos Amazon Prime',
             'Grupamento Plano': 'PÓS INDIVIDUAL', 'Valor Plano': '150', 'Receita': '0'}),
    linha(**{'Nº da Venda': '104', 'Serviço': 'Alta Banda Larga', 'Plano': 'Vivo Total 500 Mbps', 'Segmento': 'FIXA',
             'Tipo Habilitação': 'Habilitação', 'Valor Plano': '85', 'Receita': '85', 'Status BKO': 'Improcedente',
             'Status do Serviço': 'Confirmado'}),
    linha(**{'Nº da Venda': '105', 'Serviço': 'Portabilidade Pós', 'Plano': 'Familia 2', 'Grupamento Plano': 'FAMILIA 2',
             'Tipo Troca/Migração': 'PORTABILIDADE', 'Tipo Habilitação': 'Habilitação', 'Valor Plano': '160',
             'Receita': '160', 'Portabilidade': '27 99282-0229', 'Operadora de Origem': 'Claro',
             'Vendedor': 'SEM CADASTRO', 'CPF do Vendedor': '000.000.001-91'}),
    linha(**{'Nº da Venda': '106', 'Serviço': 'Alta Controle', 'Plano': 'Controle VIII', 'Grupamento Plano': 'CONTROLE ENTRADA',
             'Tipo Habilitação': 'Reabilitação', 'Valor Plano': '64', 'Receita': '64'}),
    linha(**{'Nº da Venda': '107', 'Serviço': 'Downgrade de Plano Pós Pago', 'Plano': 'Essencial 20GB',
             'Grupamento Plano': 'PÓS INDIVIDUAL', 'Tipo Troca/Migração': 'DOWNGRADE Vivo Total Pro 60GB',
             'Valor Troca/Migração': '40', 'Valor Plano': '10', 'Receita': '0'}),
    linha(**{'Nº da Venda': '108', 'Serviço': 'Seguro', 'Plano': 'V+ Protecao Completa 2', 'Segmento': 'SEGURO',
             'Valor Plano': '69,9', 'Receita': '69,9'}),
]

loja = Sector.objects.create(name='Loja X')
ana = User.objects.create_user(username='ana', email='ana@x.com', password='x', first_name='Ana', cpf='52998224725',
                               sector=loja)

t('classifica: Alta Controle', classificar(LINHAS[0]) == ('ALTA', 'CONTROLE'))
t('classifica: Troca Fidelizada sem tipo', classificar(LINHAS[4]) == ('', 'POS'))
t('classifica: fibra', classificar(LINHAS[5]) == ('ALTA', 'FIBRA'))
t('classifica: Reabilitação = reativação', classificar(LINHAS[7]) == ('REATIVACAO', 'CONTROLE'))

r = importar(csv_de(LINHAS), loja)
t('simulação não grava', Venda.objects.count() == 0 and r['novas'] == 9 and r['servicos'] == 10, r)
t('simulação aponta vendedor sem cadastro', r['sem_vendedor'] == {'SEM CADASTRO': 1}, r['sem_vendedor'])

r = importar(csv_de(LINHAS), loja, gravar=True)
t('grava 9 vendas e 10 serviços', Venda.objects.count() == 9 and VendaServico.objects.count() == 10)
v100 = Venda.objects.get(observacao__contains='venda nº 100')
t('venda agrupa os serviços do mesmo número', v100.servicos.count() == 2)
t('vendedor pelo CPF e loja', v100.vendedor_id == ana.pk and v100.loja_id == loja.pk)
t('data e hora do relatório', timezone.localtime(v100.data_venda).strftime('%d/%m %H:%M') == '05/12 10:30',
  v100.data_venda)
s = v100.servicos.get(tipo_servico='ALTA')
t('alta: valor, ICCID sem apóstrofo, número', s.valor_plano == D('49') and s.serial_simcard == '89551092270012190595'
  and s.numero_acesso == '27999990001')
up = VendaServico.objects.get(venda__observacao__contains='venda nº 101')
t('upgrade: anterior e delta', up.tipo_servico == 'TROCA_PLANO' and up.plano_anterior_nome == 'Vivo Controle 9GB III'
  and up.valor_anterior == D('45') and up.delta == D('12'))
mig = VendaServico.objects.get(venda__observacao__contains='venda nº 102')
t('migração do pré: delta = valor inteiro', mig.plano_anterior_nome == 'Pré-pago' and mig.delta == D('45'))
port = VendaServico.objects.get(venda__observacao__contains='venda nº 105')
t('portabilidade com operadora', port.portabilidade and port.operadora_origem == 'CLARO'
  and port.numero_anterior == '27992820229')
t('vendedor sem cadastro: venda sem vendedor', port.venda.vendedor_id is None)
fib = Venda.objects.get(observacao__contains='venda nº 104')
t('improcedente entra com o status na observação', 'Improcedente' in fib.observacao
  and fib.servicos.get().ativacao_confirmada)
t('CPF do cliente formatado', v100.cliente_cpf == '111.444.777-35', v100.cliente_cpf)

fs = ind._fatos(date(2026, 12, 1), date(2026, 12, 31))
por = {}
for f in fs:
    por.setdefault(f['pilar'], 0)
    por[f['pilar']] += f['valor'] if f['pilar'] != 'fixa' else f['qtd']
t('painel: Móvel = 49 + 12 + 45 + 160 + 64 (downgrade e troca fidelizada fora)',
  round(por.get('movel', 0), 2) == 330.0, por)
t('painel: SVA, seguro e fixa', round(por.get('sva', 0), 2) == 24.99 and round(por.get('seguros', 0), 2) == 69.9
  and por.get('fixa') == 1, por)

r = importar(csv_de(LINHAS), loja, gravar=True)
t('rodar de novo não duplica', Venda.objects.count() == 9 and r['puladas'] == 9 and r['novas'] == 0)
outra = Sector.objects.create(name='Loja Y')
r = importar(csv_de(LINHAS[:1]), outra)
t('outra loja não é pulada', r['novas'] == 1)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
