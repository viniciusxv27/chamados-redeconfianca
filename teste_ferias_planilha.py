"""/ferias/ alimentado pela Programação de Férias do DP (planilha do Domínio), 18/12/2026.\n\nPedido: "em /ferias/ * Deve ser alimentado e ligado aos usuarios pela planilha em anexo". Banco descartável;\nos dados de pessoas são inventados (a planilha real só é lida, se existir no scratchpad, para conferir as contagens).\n"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fpl-'))
(PASTA / 'zz_fpl_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fpl'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fpl-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fpl_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, datetime, timedelta  # noqa: E402

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


# ── Nada sai para a rede e o Tangerino fica desligado (a planilha tem de funcionar sozinha) ──
import io  # noqa: E402
import re  # noqa: E402
from decimal import Decimal  # noqa: E402

import requests  # noqa: E402
from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome_req in ('get', 'post', 'put', 'patch', 'delete', 'request'):
    mock.patch.object(requests, nome_req, sem_rede).start()
settings.TANGERINO_ENABLED = False
settings.TANGERINO_TOKEN = ''

from core import xls_leitor  # noqa: E402
from tangerino import ferias_planilha as fp  # noqa: E402
from tangerino.client import integracao_ativa  # noqa: E402
from tangerino.models import (ConfiguracaoTangerino, FeriasPlanilhaPeriodo, FeriasPlanilhaPessoa,  # noqa: E402
                              FeriasPlanilhaVinculo, ImportacaoFeriasPlanilha)
from users.models import Sector  # noqa: E402

User = get_user_model()
HOJE = date(2026, 12, 18)
t('Tangerino desligado no teste', not integracao_ativa())


def serial(d):
    return float((d - date(1899, 12, 30)).days)


# ── Planilha sintética no formato do Domínio (38 colunas) ──
CABECALHO = [''] * 38
for col, rotulo in {0: 'Código', 2: 'Empregado ', 9: 'Data admissão', 10: 'Venc. férias', 13: 'Fér. venc.',
                    15: 'Fer. pro.', 16: 'Início aquisitivo', 17: 'Fim aquisitivo', 22: 'Início gozo férias',
                    23: 'Dias', 25: 'Abono', 27: '13º', 28: 'Dias dir.', 29: 'Dias goz.', 32: 'Dias rest.',
                    33: 'Limite p/ gozo', 35: 'Dias afast.', 37: 'Dias faltas'}.items():
    CABECALHO[col] = rotulo
SEM_GOZO = '..../..../......'


def linha_periodo(ini, fim, dir_, goz, rest, limite, gozo=SEM_GOZO, dias='....', faltas='-', afast='-',
                  deslocado=True, abono=None):
    """Uma linha de período. ``deslocado`` = como o Domínio exporta (Fer. pro./Abono/Dias goz. uma coluna ao lado)."""
    l = [''] * 38
    l[16], l[17] = serial(ini), serial(fim)
    l[22], l[23] = gozo, dias
    l[24 if deslocado else 25] = abono if abono is not None else ('-' if gozo != SEM_GOZO else '....')
    l[27] = '-' if gozo != SEM_GOZO else '....'
    l[28], l[30 if deslocado else 29], l[32] = dir_, goz, rest
    l[33] = serial(limite)
    l[35], l[37] = afast, faltas
    return l


def linha_pessoa(codigo, nome, adm, venc, vencidas, avos, periodo, deslocado=True):
    l = list(periodo)
    l[0], l[2], l[9], l[10], l[13] = float(codigo), nome, serial(adm), serial(venc), float(vencidas)
    l[14 if deslocado else 15] = avos
    return l


def total(n):
    l = [''] * 38
    l[31], l[36] = 'Total de empregados:', float(n)
    return l


def montar(deslocado=True):
    d = deslocado
    P = lambda *a, **k: linha_periodo(*a, deslocado=d, **k)  # noqa: E731
    linhas = [CABECALHO]
    # bloco 1
    linhas.append(linha_pessoa(9, 'ANA EXEMPLO TÉSTE ', date(2025, 1, 16), date(2026, 1, 15), 1, '11/12',
                               P(date(2025, 1, 16), date(2026, 1, 15), '30', '0', '30', date(2027, 1, 20)), d))
    linhas.append(P(date(2026, 1, 16), date(2027, 1, 15), '27,5', '0', '30', date(2027, 12, 20), faltas='2'))
    linhas.append(linha_pessoa(7, 'JOAO REPETIDO SILVA', date(2023, 3, 14), date(2027, 3, 13), 0, '09/12',
                               P(date(2026, 3, 14), date(2027, 3, 13), '22,5', '0', '30', date(2028, 2, 13)), d))
    linhas.append(total(2))
    # bloco 2 (o código 9 se repete)
    linhas.append(linha_pessoa(9, 'BRUNA PROGRAMADA COSTA', date(2025, 9, 17), date(2026, 9, 16), 1, '03/12',
                               P(date(2025, 9, 17), date(2026, 9, 16), '30', '0', '30', date(2027, 8, 18),
                                 gozo='04/01/2027', dias='30'), d))
    linhas.append(linha_pessoa(11, ' CARLA MARIA SOUZA LIMA', date(2024, 5, 6), date(2026, 5, 5), 1, '07/12',
                               P(date(2025, 5, 6), date(2026, 5, 5), '30', '15', '15', date(2026, 11, 1),
                                 faltas='16'), d))
    linhas.append(linha_pessoa(12, 'PEDRO DUPLICADO', date(2024, 1, 10), date(2027, 1, 9), 0, '11/12',
                               P(date(2026, 1, 10), date(2027, 1, 9), '27,5', '0', '30', date(2027, 12, 10)), d))
    linhas.append(linha_pessoa(13, 'FULANO INEXISTENTE', date(2026, 8, 10), date(2027, 8, 9), 0, '04/12',
                               P(date(2026, 8, 10), date(2027, 8, 9), '10', '0', '30', date(2028, 7, 10),
                                 afast='71'), d))
    linhas.append(linha_pessoa(14, 'MARIA AMBIGUA', date(2026, 1, 5), date(2027, 1, 4), 0, '11/12',
                               P(date(2026, 1, 5), date(2027, 1, 4), '27,5', '0', '30', date(2027, 12, 5)), d))
    linhas.append(linha_pessoa(15, 'JOSE DESEMPATE', date(2022, 2, 2), date(2027, 2, 1), 0, '10/12',
                               P(date(2026, 2, 2), date(2027, 2, 1), '25', '0', '30', date(2028, 1, 2)), d))
    linhas.append(total(6))
    # bloco 3
    linhas.append(linha_pessoa(1, 'PEDRO DUPLICADO', date(2025, 2, 2), date(2026, 2, 1), 0, '10/12',
                               P(date(2026, 2, 2), date(2027, 2, 1), '25', '0', '30', date(2028, 1, 2)), d))
    linhas.append(linha_pessoa(2, 'LUCIA EM GOZO', date(2024, 6, 1), date(2026, 5, 31), 1, '06/12',
                               P(date(2025, 6, 1), date(2026, 5, 31), '30', '0', '30', date(2027, 5, 2),
                                 gozo='10/12/2026', dias='20'), d))
    linhas.append(total(2))
    rodape = [''] * 38
    rodape[0] = 'Observações:'
    linhas.append(rodape)
    rodape = [''] * 38
    rodape[0] = 'Sistema licenciado para EMPRESA DE TESTE'
    linhas.append(rodape)
    return linhas


print('== 1 · leitor (datas, .xlsx, .xls real) ==')
t('serial 45673 = 16/01/2025 (sistema 1900)', xls_leitor.data_do_excel(45673.0) == date(2025, 1, 16))
t('serial no sistema 1904', xls_leitor.data_do_excel(0.0 + 1, True) == date(1904, 1, 2))
t('"..../..../......" não é data', xls_leitor.para_data(SEM_GOZO) is None)
t('"04/01/2027" é 04/01/2027', xls_leitor.para_data('04/01/2027') == date(2027, 1, 4))
t('datetime vira date', xls_leitor.para_data(datetime(2026, 5, 1, 0, 0)) == date(2026, 5, 1))
t('texto qualquer não é data', xls_leitor.para_data('abc') is None and xls_leitor.para_data(True) is None)

from openpyxl import Workbook  # noqa: E402

limpas = montar(deslocado=False)
wb = Workbook()
ws = wb.active
ws.title = 'Programação de Férias'
for i, linha in enumerate(limpas):
    linha = list(linha)
    if i == 1:
        linha[9] = datetime(2025, 1, 16)        # admissão como data de verdade (formato de data no Excel)
    ws.append([None if v == '' else v for v in linha])
buf = io.BytesIO()
wb.save(buf)
XLSX = buf.getvalue()
abas, d1904 = xls_leitor.ler_planilha(XLSX)
t('.xlsx: lido pelo conteúdo, uma aba com o nome certo', list(abas) == ['Programação de Férias'] and d1904 is False)
t('.xlsx: célula de data chega como datetime', isinstance(abas['Programação de Férias'][1][9], datetime))
t('.xlsx: texto e número preservados', abas['Programação de Férias'][1][2] == 'ANA EXEMPLO TÉSTE '
  and abas['Programação de Férias'][1][16] == serial(date(2025, 1, 16)))
try:
    xls_leitor.ler_planilha(b'isto nao e planilha')
    t('arquivo que não é planilha é recusado', False)
except xls_leitor.PlanilhaInvalida:
    t('arquivo que não é planilha é recusado', True)
try:
    fp.ler_arquivo(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\0' * 100, 'quebrado.xls')
    t('.xls truncado vira mensagem para a tela', False)
except fp.ErroPlanilha:
    t('.xls truncado vira mensagem para a tela', True)
try:
    fp.interpretar({'Plan1': [['qualquer', 'coisa'], [1, 2]]})
    t('planilha sem o cabeçalho do Domínio é recusada', False)
except fp.ErroPlanilha as exc:
    t('planilha sem o cabeçalho do Domínio é recusada', 'cabeçalho' in str(exc))

REAL = pathlib.Path('/private/tmp/claude-501/s/338244834239/scratchpad/ferias_x/prog.xls')
if REAL.exists():
    real = fp.ler_arquivo(REAL.read_bytes(), 'prog.xls')
    t('.xls real: 184 pessoas, 232 períodos, 12 blocos',
      (len(real['pessoas']), real['periodos'], real['grupos']) == (184, 232, 12),
      (len(real['pessoas']), real['periodos'], real['grupos']))
    pers = [per for p in real['pessoas'] for per in p['periodos']]
    t('.xls real: "22,5" vira 22.5 e gozo programado em 8 períodos',
      any(per['dias_direito'] == Decimal('22.5') for per in pers) and sum(1 for per in pers if per['gozo_inicio']) == 8)
    t('.xls real: Fer. pro. e Dias goz. lidos na coluna vizinha',
      all(p['avos'] for p in real['pessoas']) and any(per['dias_gozados'] for per in pers))
    t('.xls real: nomes sem espaço nas pontas', all(p['nome'] == p['nome'].strip() for p in real['pessoas']))
else:
    print('pulado: .xls real não está no scratchpad')

print('== 2 · interpretação das linhas ==')
lidos = fp.interpretar({'Programação de Férias': montar(deslocado=True)})
pessoas = lidos['pessoas']
por_nome = {}
for p in pessoas:
    por_nome.setdefault(p['nome'], []).append(p)
t('10 pessoas, 11 períodos, 3 blocos', (len(pessoas), lidos['periodos'], lidos['grupos']) == (10, 11, 3),
  (len(pessoas), lidos['periodos'], lidos['grupos']))
ana = por_nome['ANA EXEMPLO TÉSTE'][0]
t('nome sem espaço nas pontas e chave sem acento', ana['nome_chave'] == 'ANA EXEMPLO TESTE')
t('linha sem nome é outro período da mesma pessoa', len(ana['periodos']) == 2 and ana['periodos'][1]['ordem'] == 2)
t('serial do Excel vira data', ana['admissao'] == date(2025, 1, 16)
  and ana['periodos'][0]['fim_aquisitivo'] == date(2026, 1, 15))
t('"27,5" vira Decimal 27.5', ana['periodos'][1]['dias_direito'] == Decimal('27.5'))
t('"..../..../......" = sem gozo programado', ana['periodos'][0]['gozo_inicio'] is None
  and ana['periodos'][0]['gozo_dias'] is None)
t('Fér. venc. = 1 e Fer. pro. lido na coluna vizinha', ana['vencidas'] is True and ana['avos'] == '11/12')
t('faltas por período ("2") e "-" = vazio', ana['periodos'][1]['dias_faltas'] == 2 and ana['periodos'][0]['dias_faltas'] is None)
bruna = por_nome['BRUNA PROGRAMADA COSTA'][0]
t('gozo programado "04/01/2027" com 30 dias', bruna['periodos'][0]['gozo_inicio'] == date(2027, 1, 4)
  and bruna['periodos'][0]['gozo_dias'] == 30)
t('o código se repete entre blocos', bruna['codigo'] == ana['codigo'] == '9' and bruna['grupo'] == 2 and ana['grupo'] == 1)
carla = por_nome['CARLA MARIA SOUZA LIMA'][0]
t('Dias goz. lido na coluna vizinha (15) e restantes 15', carla['periodos'][0]['dias_gozados'] == Decimal('15')
  and carla['periodos'][0]['dias_restantes'] == Decimal('15'))
t('afastamento "71" lido', por_nome['FULANO INEXISTENTE'][0]['periodos'][0]['dias_afastamento'] == 71)
t('rodapé (Observações, Sistema licenciado) ignorado', not any('Sistema' in p['nome'] or 'Observ' in p['nome'] for p in pessoas))
t('Pedro aparece duas vezes (blocos 2 e 3, admissões diferentes)', len(por_nome['PEDRO DUPLICADO']) == 2)

lidos_xlsx = fp.ler_arquivo(XLSX, 'prog.xlsx')
t('.xlsx "limpo" (valor embaixo do rótulo) dá o mesmo resultado',
  [(p['nome'], p['admissao'], p['avos'], [(per['inicio_aquisitivo'], per['dias_direito'], per['dias_gozados'],
                                            per['gozo_inicio']) for per in p['periodos']]) for p in lidos_xlsx['pessoas']]
  == [(p['nome'], p['admissao'], p['avos'], [(per['inicio_aquisitivo'], per['dias_direito'], per['dias_gozados'],
                                              per['gozo_inicio']) for per in p['periodos']]) for p in pessoas])
t('ler_arquivo guarda nome, tamanho e hash do arquivo',
  lidos_xlsx['arquivo']['nome'] == 'prog.xlsx' and lidos_xlsx['arquivo']['tamanho'] == len(XLSX)
  and len(lidos_xlsx['arquivo']['sha256']) == 64)

print('== 3 · vínculo automático ==')
loja1 = Sector.objects.create(name='ZZ FPL LOJA 1')
loja2 = Sector.objects.create(name='ZZ FPL LOJA 2')
_n = [0]


def usuario(nome, sobrenome, adm=None, **extra):
    _n[0] += 1
    return User.objects.create_user(username=f'zzfpl{_n[0]}', email=f'zzfpl{_n[0]}@exemplo-teste.local',
                                    password='S3nha!teste', first_name=nome, last_name=sobrenome,
                                    admission_date=adm, **extra)


u_ana = usuario('Ana', 'Exemplo Teste', date(2025, 1, 16), sector=loja1)
u_joao = usuario('João', 'Repetido Silva', date(2023, 3, 14), sector=loja1)
u_bruna = usuario('Bruna', 'Programada Costa', date(2025, 9, 17), sector=loja2)
u_carla = usuario('Carla', 'Maria Souza', date(2024, 5, 6))
u_pedro = usuario('Pedro', 'Duplicado', date(2024, 1, 10))
u_maria1 = usuario('Maria', 'Ambigua')
u_maria2 = usuario('Maria', 'Ambígua', date(2020, 1, 1))
u_jose1 = usuario('José', 'Desempate', date(2022, 2, 2))
u_jose2 = usuario('Jose', 'Desempate', date(2010, 10, 10))
u_lucia = usuario('Lúcia', 'Em Gozo', date(2024, 6, 1), is_active=False)
u_fulano = usuario('Fulano', 'Verdadeiro', date(2026, 8, 11))
u_sem = usuario('Sem', 'Planilha Pessoa')
gestor = usuario('Gestor', 'Ferias Teste', hierarchy='ADMIN')
superadmin = usuario('Super', 'Admin Teste', hierarchy='SUPERADMIN')

pv = fp.previa(lidos, HOJE)
por = {}
for p in pv['pessoas']:
    por.setdefault(p['nome'], []).append(p)
t('nome igual (com acento diferente) casa sozinho', por['ANA EXEMPLO TÉSTE'][0]['usuario_id'] == u_ana.id
  and por['ANA EXEMPLO TÉSTE'][0]['origem'] == 'NOME')
t('nome igual a dois usuários: desempata pela admissão', por['JOSE DESEMPATE'][0]['usuario_id'] == u_jose1.id
  and por['JOSE DESEMPATE'][0]['origem'] == 'NOME_ADMISSAO')
t('dois usuários e admissão não desempata: a vincular (ambíguo)', por['MARIA AMBIGUA'][0]['usuario_id'] is None
  and por['MARIA AMBIGUA'][0]['pendencia'] == 'AMBIGUO' and len(por['MARIA AMBIGUA'][0]['candidatos']) == 2)
t('sem nome igual: mesma admissão + nome parecido', por['CARLA MARIA SOUZA LIMA'][0]['usuario_id'] == u_carla.id
  and por['CARLA MARIA SOUZA LIMA'][0]['origem'] == 'SEMELHANCA')
t('ninguém com o nome: sem correspondência', por['FULANO INEXISTENTE'][0]['usuario_id'] is None
  and por['FULANO INEXISTENTE'][0]['pendencia'] == 'SEM_CORRESPONDENCIA')
t('um usuário pedido por duas linhas: nenhuma leva', all(p['usuario_id'] is None and p['pendencia'] == 'USUARIO_REPETIDO'
                                                       for p in por['PEDRO DUPLICADO']))
t('usuário inativo também casa (aparece em "conferir")', por['LUCIA EM GOZO'][0]['usuario_id'] == u_lucia.id
  and any(p['nome'] == 'LUCIA EM GOZO' for p in pv['conferir']))
t('prévia: 6 ligadas, 4 a vincular, 2 com gozo', (len(pv['ligados']), len(pv['a_vincular']), len(pv['com_gozo'])) == (6, 4, 2),
  (len(pv['ligados']), len(pv['a_vincular']), len(pv['com_gozo'])))
t('prévia não grava nada', not ImportacaoFeriasPlanilha.objects.exists() and not FeriasPlanilhaPessoa.objects.exists())

print('== 4 · gravar, vincular à mão e reimportar ==')
imp1 = fp.gravar(lidos, gestor)
t('importação registra quem, arquivo e contagens', (imp1.criada_por_id, imp1.pessoas, imp1.periodos, imp1.vinculados,
                                                     imp1.a_vincular, imp1.com_gozo_programado) == (gestor.id, 10, 11, 6, 4, 2),
  (imp1.pessoas, imp1.periodos, imp1.vinculados, imp1.a_vincular, imp1.com_gozo_programado))
t('pessoas e períodos gravados', FeriasPlanilhaPessoa.objects.count() == 10 and FeriasPlanilhaPeriodo.objects.count() == 11)
per_ana = FeriasPlanilhaPeriodo.objects.get(pessoa__usuario=u_ana, ordem=2)
t('Decimal 27,5 e faltas no banco', per_ana.dias_direito == Decimal('27.5') and per_ana.dias_faltas == 2)
t('gozo_fim = início + dias − 1', FeriasPlanilhaPeriodo.objects.get(pessoa__usuario=u_bruna).gozo_fim == date(2027, 2, 2))

fulano = FeriasPlanilhaPessoa.objects.get(nome='FULANO INEXISTENTE')
pedro_a = FeriasPlanilhaPessoa.objects.get(nome='PEDRO DUPLICADO', admissao=date(2024, 1, 10))
pedro_b = FeriasPlanilhaPessoa.objects.get(nome='PEDRO DUPLICADO', admissao=date(2025, 2, 2))
maria = FeriasPlanilhaPessoa.objects.get(nome='MARIA AMBIGUA')
sug = fp.sugestoes(maria)
t('sugestões trazem os dois candidatos do nome igual', {s['usuario'].id for s in sug} >= {u_maria1.id, u_maria2.id})
t('sugestão traz o usuário de nome igual', any(s['usuario'].id == u_pedro.id for s in fp.sugestoes(pedro_a)))
fp.vincular(fulano, str(u_fulano.id), gestor)
fp.vincular(pedro_a, str(u_pedro.id), gestor)
fulano.refresh_from_db()
t('vínculo manual grava na linha e no registro permanente', fulano.usuario_id == u_fulano.id and fulano.vinculo_origem == 'MANUAL'
  and FeriasPlanilhaVinculo.objects.filter(nome_chave='FULANO INEXISTENTE', admissao=date(2026, 8, 10), usuario=u_fulano).exists())
try:
    fp.vincular(pedro_b, str(u_pedro.id), gestor)
    t('o mesmo usuário não liga a duas linhas', False)
except fp.ErroPlanilha:
    t('o mesmo usuário não liga a duas linhas', True)
fp.vincular(maria, 'nenhum', gestor)
maria.refresh_from_db()
t('"não é ninguém do portal" sai do a vincular', maria.usuario_id is None and not maria.a_vincular)
try:
    fp.vincular(maria, 'abc', gestor)
    t('escolha inválida vira mensagem', False)
except fp.ErroPlanilha:
    t('escolha inválida vira mensagem', True)

imp2 = fp.gravar(lidos, gestor)
t('reimportar substitui a foto anterior', FeriasPlanilhaPessoa.objects.count() == 10
  and not FeriasPlanilhaPessoa.objects.filter(importacao=imp1).exists() and ImportacaoFeriasPlanilha.objects.count() == 2)
f2 = FeriasPlanilhaPessoa.objects.get(nome='FULANO INEXISTENTE')
p2a = FeriasPlanilhaPessoa.objects.get(nome='PEDRO DUPLICADO', admissao=date(2024, 1, 10))
p2b = FeriasPlanilhaPessoa.objects.get(nome='PEDRO DUPLICADO', admissao=date(2025, 2, 2))
m2 = FeriasPlanilhaPessoa.objects.get(nome='MARIA AMBIGUA')
t('vínculo manual sobrevive à reimportação', f2.usuario_id == u_fulano.id and f2.vinculo_origem == 'MANUAL'
  and p2a.usuario_id == u_pedro.id)
t('a outra linha do Pedro segue a vincular (usuário reservado à mão)', p2b.usuario_id is None
  and p2b.pendencia == 'USUARIO_REPETIDO')
t('"ninguém do portal" sobrevive à reimportação', m2.usuario_id is None and m2.vinculo_origem == 'MANUAL')
t('contagem da 2ª importação: 8 ligadas, 1 a vincular', (imp2.vinculados, imp2.a_vincular) == (8, 1),
  (imp2.vinculados, imp2.a_vincular))
msg = fp.vincular(f2, 'auto', gestor)
f2.refresh_from_db()
t('"voltar ao automático" apaga o manual e refaz a regra', f2.usuario_id is None and f2.pendencia == 'SEM_CORRESPONDENCIA'
  and not FeriasPlanilhaVinculo.objects.filter(nome_chave='FULANO INEXISTENTE').exists())
fp.vincular(f2, str(u_fulano.id), gestor)

print('== 5 · situação da pessoa e panorama ==')
s_ana = fp.situacao_do_usuario(u_ana, HOJE)
t('Ana: 2 períodos, 30 a gozar, 27,5 em aquisição', s_ana and len(s_ana['periodos']) == 2 and s_ana['saldo'] == Decimal('30')
  and s_ana['em_aquisicao'] == Decimal('27.5'))
t('Ana: limite p/ gozo em 33 dias (próximo) e vencida', len(s_ana['limite_proximo']) == 1
  and s_ana['proximo_limite']['limite'] == date(2027, 1, 20) and s_ana['proximo_limite']['dias_para_limite'] == 33
  and s_ana['vencidas'] and not s_ana['limite_passou'])
s_bruna = fp.situacao_do_usuario(u_bruna, HOJE)
t('Bruna: próximo gozo 04/01 a 02/02/2027 e nada a programar', s_bruna['proximo_gozo']['gozo_inicio'] == date(2027, 1, 4)
  and s_bruna['proximo_gozo']['gozo_fim'] == date(2027, 2, 2) and s_bruna['periodos'][0]['a_programar'] == 0)
s_carla = fp.situacao_do_usuario(u_carla, HOJE)
t('Carla: limite já passou com 15 dias', len(s_carla['limite_passou']) == 1
  and s_carla['limite_passou'][0]['a_programar'] == Decimal('15'))
s_lucia = fp.situacao_do_usuario(u_lucia, HOJE)
t('Lúcia: em gozo, volta 30/12/2026', s_lucia['em_gozo'] and s_lucia['volta_em'] == date(2026, 12, 30))
t('quem não está na planilha: None', fp.situacao_do_usuario(u_sem, HOJE) is None)
t('importação atual é a última', fp.importacao_atual().id == imp2.id)

pan = fp.panorama(HOJE)
c = pan['contagem']
t('contagens: 4 vencidas, 1 limite próximo, 1 passou, 2 programadas, 1 em gozo, 1 a vincular',
  (c['vencida'], c['limite'], c['limite_passou'], c['programada'], c['em_gozo'], c['a_vincular']) == (4, 1, 1, 2, 1, 1), c)
t('filtro programada', {l['pessoa'].nome for l in fp.panorama(HOJE, situacao='programada')['linhas']}
  == {'BRUNA PROGRAMADA COSTA', 'LUCIA EM GOZO'})
t('busca pelo nome (sem acento)', [l['pessoa'].nome for l in fp.panorama(HOJE, busca='lúcia')['linhas']] == ['LUCIA EM GOZO'])
t('busca pelo nome do portal', [l['pessoa'].nome for l in fp.panorama(HOJE, busca='verdadeiro')['linhas']]
  == ['FULANO INEXISTENTE'])
t('filtro de setor', {l['pessoa'].nome for l in fp.panorama(HOJE, setor=str(loja1.id))['linhas']}
  == {'ANA EXEMPLO TÉSTE', 'JOAO REPETIDO SILVA'})
t('ordem pelo limite mais perto põe a Ana primeiro',
  fp.panorama(HOJE, ordem='limite')['linhas'][0]['pessoa'].nome == 'ANA EXEMPLO TÉSTE')
t('setor "sem setor" existe nas opções', any(s['valor'] == fp.SEM_SETOR for s in pan['setores']))

print('== 6 · telas ==')
config = ConfiguracaoTangerino.get()
config.ferias_ativo, config.restrito_ao_grupo = True, False
config.save()


def cliente(u):
    cl = Client()
    cl.force_login(u)
    return cl


cg, cs, ca, cx = cliente(gestor), cliente(superadmin), cliente(u_ana), cliente(u_sem)
r = cg.get('/ferias/planilha/')
t('gestor abre a importação (200)', r.status_code == 200 and 'Programação de Férias do DP' in r.content.decode())
t('SUPERADMIN abre a importação (200)', cs.get('/ferias/planilha/').status_code == 200)
r = cg.post('/ferias/planilha/', {'acao': 'ler', 'arquivo': SimpleUploadedFile('prog.xlsx', XLSX)})
t('subir o .xlsx leva à prévia', r.status_code == 302 and r['Location'].endswith('/ferias/planilha/'))
r = cg.get('/ferias/planilha/')
html = r.content.decode()
t('prévia mostra quem não casou', r.status_code == 200 and 'Prévia' in html and 'PEDRO DUPLICADO' in html)
token = re.search(r'name="token" value="([0-9a-f]+)"', html)
t('prévia traz o token', bool(token))
r = cg.post('/ferias/planilha/', {'acao': 'gravar', 'token': 'outro'})
t('token errado não grava', r.status_code == 302 and ImportacaoFeriasPlanilha.objects.count() == 2)
r = cg.post('/ferias/planilha/', {'acao': 'gravar', 'token': token.group(1) if token else ''})
t('confirmar grava e vai para os vínculos (há pendência)', r.status_code == 302 and 'vinculos' in r['Location']
  and ImportacaoFeriasPlanilha.objects.count() == 3)
r = cg.post('/ferias/planilha/', {'acao': 'gravar', 'token': token.group(1) if token else ''})
t('segundo clique não grava de novo', ImportacaoFeriasPlanilha.objects.count() == 3)
t('vínculos manuais seguiram na importação pela tela',
  FeriasPlanilhaPessoa.objects.get(nome='FULANO INEXISTENTE').usuario_id == u_fulano.id)
r = cg.post('/ferias/planilha/', {'acao': 'ler', 'arquivo': SimpleUploadedFile('x.xls', b'nada')})
t('arquivo inválido: 400 com a mensagem', r.status_code == 400 and 'Não consegui ler' in r.content.decode())
cg.post('/ferias/planilha/', {'acao': 'descartar'})

r = cg.get('/ferias/equipe/')
html = r.content.decode()
t('/ferias/equipe/ lista a planilha (200)', r.status_code == 200 and 'BRUNA PROGRAMADA COSTA' in html
  and 'Programação de Férias do DP importada' in html)
t('/ferias/equipe/ tem o link para importar e vincular', '/ferias/planilha/' in html and '/ferias/planilha/vinculos/' in html)
r = cg.get('/ferias/equipe/?situacao=programada')
html = r.content.decode()
t('filtro na tela', r.status_code == 200 and 'BRUNA PROGRAMADA COSTA' in html and 'JOAO REPETIDO SILVA' not in html)
r = cg.get('/ferias/equipe/?q=carla&ordem=limite&setor=' + fp.SEM_SETOR)
t('busca + setor + ordem na tela', r.status_code == 200 and 'CARLA MARIA SOUZA LIMA' in r.content.decode())
r = cg.get('/ferias/equipe/?fonte=tangerino')
t('visão antiga (Tangerino desligado) segue abrindo', r.status_code == 200)

r = cg.get('/ferias/planilha/vinculos/')
html = r.content.decode()
t('vínculos: 200 e mostra o pendente', r.status_code == 200 and 'PEDRO DUPLICADO' in html)
pb = FeriasPlanilhaPessoa.objects.get(nome='PEDRO DUPLICADO', admissao=date(2025, 2, 2))
r = cg.get(f'/ferias/planilha/vinculos/?pessoa={pb.pk}')
t('formulário de vínculo de uma pessoa (200)', r.status_code == 200 and 'Não é ninguém do portal' in r.content.decode())
r = cg.post('/ferias/planilha/vinculos/', {'pessoa': pb.pk, 'usuario': str(u_pedro.id)})
pb.refresh_from_db()
t('usuário já ligado: recusa com mensagem', r.status_code == 302 and pb.usuario_id is None)
r = cg.post('/ferias/planilha/vinculos/', {'pessoa': pb.pk, 'usuario': 'nenhum'})
pb.refresh_from_db()
t('vincular pela tela grava', r.status_code == 302 and pb.vinculo_origem == 'MANUAL' and not pb.a_vincular)
for filtro in ('todos', 'conferir', 'manuais', 'pendentes'):
    t(f'vínculos ?mostrar={filtro} (200)', cg.get(f'/ferias/planilha/vinculos/?mostrar={filtro}&q=a').status_code == 200)

r = ca.get('/ferias/')
html = r.content.decode()
t('/ferias/ da Ana mostra a planilha', r.status_code == 200 and 'Programação de Férias do DP' in html
  and 'Dias a gozar' in html and '27,5' in html)
t('/ferias/ da Ana sem chamar o Tangerino', 'não está vinculado ao Tangerino' not in html)
r = ca.get('/ferias/?fonte=tangerino')
t('?fonte=tangerino volta ao cálculo antigo', r.status_code == 200 and 'não está vinculado ao Tangerino' in r.content.decode())
r = cx.get('/ferias/')
t('quem não está na planilha segue no comportamento antigo', r.status_code == 200
  and 'não está vinculado ao Tangerino' in r.content.decode())
r = cliente(u_bruna).get('/ferias/')
t('/ferias/ mostra o gozo programado', r.status_code == 200 and '04/01/2027' in r.content.decode())

antes = (ImportacaoFeriasPlanilha.objects.count(), FeriasPlanilhaVinculo.objects.count())
t('quem não é gestor não abre a importação', ca.get('/ferias/planilha/').status_code == 302)
t('quem não é gestor não grava', ca.post('/ferias/planilha/', {'acao': 'ler', 'arquivo': SimpleUploadedFile('p.xlsx', XLSX)}).status_code == 302)
t('quem não é gestor não abre os vínculos', ca.get('/ferias/planilha/vinculos/').status_code == 302)
ca.post('/ferias/planilha/vinculos/', {'pessoa': pb.pk, 'usuario': str(u_ana.id)})
t('quem não é gestor não vincula', (ImportacaoFeriasPlanilha.objects.count(), FeriasPlanilhaVinculo.objects.count()) == antes
  and FeriasPlanilhaPessoa.objects.get(pk=pb.pk).usuario_id is None)
t('quem não é gestor não abre /ferias/equipe/', ca.get('/ferias/equipe/').status_code == 302)
t('anônimo vai para o login', Client().get('/ferias/planilha/').status_code == 302)

config.restrito_ao_grupo = True
config.save()
t('férias fechada ao grupo: padrão fora do grupo não entra em /ferias/', ca.get('/ferias/').status_code == 302)
t('férias fechada ao grupo: gestor (ADMIN) segue importando', cg.get('/ferias/planilha/').status_code == 200)
config.ferias_ativo = False
config.save()
t('férias desligada: SUPERADMIN segue entrando', cs.get('/ferias/planilha/').status_code == 200
  and cs.get('/ferias/equipe/').status_code == 200)

print('== 7 · popup, bloqueio "em férias", app e assistente pela planilha ==')
# Pedido de 18/12/2026: "Usar a planilha" também nessas partes. Quem não está na planilha segue no Tangerino.
from tangerino import ferias as tf  # noqa: E402
from tangerino.views import _aplicar_filtro_setor  # noqa: E402
from assistente import ferramentas, ferramentas_ponto  # noqa: E402

config = ConfiguracaoTangerino.get()
config.ferias_ativo, config.restrito_ao_grupo, config.bloquear_navegacao_ferias = True, False, True
config.save()

with mock.patch('django.utils.timezone.localdate', return_value=HOJE):
    s = tf.situacao_do_usuario(u_ana)
    t('Ana: situação vem da planilha no formato do Tangerino', s.get('fonte') == 'planilha' and s['disponivel']
      and s['saldo_total'] == 30 and s['dias_vencidos'] == 0 and not s['vencidos'], s.get('saldo_total'))
    t('Ana: "vencendo" é o limite p/ gozo em 33 dias', len(s['vencendo']) == 1
      and s['vencendo'][0]['concessivo_fim'] == date(2027, 1, 20) and s['vencendo'][0]['dias_para_vencer'] == 33
      and s['vencendo'][0]['saldo'] == 30 and s['precisa_alertar'])
    chaves_app = {'numero', 'inicio', 'fim', 'completo', 'concessivo_fim', 'direito', 'gozados', 'saldo', 'vencido',
                  'vencendo', 'sem_dados', 'dias_para_vencer'}
    t('Ana: períodos com as chaves que o app lê', s['periodos'] and all(chaves_app <= set(p) for p in s['periodos'])
      and [p['numero'] for p in s['periodos']] == [1, 2])
    t('números limpos (int ou float, sem Decimal)', all(type(p[k]) in (int, float) for p in s['periodos']
                                                         for k in ('direito', 'gozados', 'saldo')))
    s = tf.situacao_do_usuario(u_carla)
    t('Carla: limite passou → 15 dias vencidos', s['dias_vencidos'] == 15 and len(s['vencidos']) == 1)
    s = tf.situacao_do_usuario(u_bruna)
    t('Bruna: próxima férias programada 04/01 a 02/02/2027', s['proxima'] and s['proxima']['inicio'] == date(2027, 1, 4)
      and s['proxima']['fim'] == date(2027, 2, 2) and s['proxima']['status'] == 'PROGRAMADO')
    t('Bruna: gozo programado conta como gozado (saldo 0)', s['periodos'][0]['saldo'] == 0
      and s['periodos'][0]['gozados'] == s['periodos'][0]['direito'])
    s = tf.situacao_do_usuario(u_lucia)
    t('Lúcia: em gozo, volta 30/12/2026', s['em_gozo'] and s['volta_em'] == date(2026, 12, 30)
      and s['dias_restantes_gozo'] == 12)
    t('quem não está na planilha: Tangerino (sem vínculo)', tf.situacao_do_usuario(u_sem) == {'disponivel': False,
                                                                                                'motivo': 'sem_vinculo'})
    t('situacao_tangerino ignora a planilha', tf.situacao_tangerino(u_ana).get('motivo') == 'sem_vinculo')

    em = tf.esta_de_ferias(u_lucia)
    t('bloqueio: Lúcia (só na planilha, sem Tangerino) está de férias', em and em['inicio'] <= HOJE <= em['fim']
      and em['fim'] == date(2026, 12, 29))
    t('bloqueio: Ana não está', tf.esta_de_ferias(u_ana) is None)
    t('bloqueio: Bruna (programada para 2027) não está', tf.esta_de_ferias(u_bruna) is None)
    meio_dia = int(datetime(2026, 12, 15, 15, 0).timestamp() * 1000)
    u_sem.tangerino_employee_id = 99901
    u_sem.save(update_fields=['tangerino_employee_id'])
    lanc_tg = [{'id': 7, 'startDate': meio_dia, 'endDate': meio_dia + 10 * 86400000, 'status': 'APROVADO',
                'employeeDTO': {'id': 99901, 'name': 'Sem'}}]
    with mock.patch('tangerino.ferias.listar_ferias', return_value=lanc_tg):
        em = tf.esta_de_ferias(u_sem)
    t('bloqueio: fora da planilha, o Tangerino ainda vale', em and em['id'] == 7)
    with mock.patch('tangerino.ferias.listar_ferias', side_effect=tf.TangerinoError('fora do ar')):
        t('bloqueio: Tangerino fora não tranca ninguém', tf.esta_de_ferias(u_carla) is None)

    pan = tf.panorama_da_empresa()
    n_pessoas = FeriasPlanilhaPessoa.objects.filter(importacao=fp.importacao_atual()).count()
    ids = [l['employee_id'] for l in pan['linhas']]
    t('panorama da planilha: todas as linhas, chave única', pan['fonte'] == 'planilha'
      and pan['total_pessoas'] == n_pessoas and len(set(ids)) == len(ids) and all(ids), (pan['total_pessoas'], n_pessoas))
    t('panorama: Lúcia de férias, Carla vencida', [l['usuario'] for l in pan['em_gozo']] == [u_lucia]
      and any(l['usuario'] == u_carla for l in pan['vencidas']))
    linhas_loja, opcoes = _aplicar_filtro_setor(pan['linhas'], str(loja1.id))
    t('filtro de setor pela pessoa ligada', {l['usuario'].pk for l in linhas_loja} == {u_ana.pk, u_joao.pk}
      and any(o['valor'] == str(loja1.id) for o in opcoes))

    j = cliente(u_ana).get('/api/tangerino/ferias/popup/').json()
    t('popup da Ana: vencendo até 20/01/2027', j.get('mostrar') and j['vencendo'] == [{'fim': '20/01/2027', 'dias': 33,
                                                                                         'saldo': 30}], j)
    j = cliente(u_bruna).get('/api/tangerino/ferias/popup/').json()
    t('popup da Bruna: próximas férias', j.get('mostrar') and j['proxima']['inicio'] == '04/01/2027'
      and j['proxima']['dias'] == 30, j)
    t('popup de quem não está na planilha nem no Tangerino: não mostra',
      cliente(u_joao).get('/api/tangerino/ferias/popup/').json() == {'mostrar': False})

    u_lucia.is_active = True
    u_lucia.save(update_fields=['is_active'])
    cl_lucia = cliente(u_lucia)
    r = cl_lucia.get('/ponto/')
    t('bloqueio: Lúcia cai na tela de férias', r.status_code == 302 and r['Location'].endswith('/ferias/em-ferias/'),
      (r.status_code, r.get('Location')))
    r = cl_lucia.get('/ferias/em-ferias/')
    t('tela "em férias" com as datas da planilha', r.status_code == 200 and '29/12' in r.content.decode()
      and '30/12/2026' in r.content.decode())
    r = cliente(u_ana).get('/ponto/')
    t('bloqueio: Ana segue navegando', 'em-ferias' not in r.get('Location', ''), r.get('Location'))
    t('tela "em férias" de quem não está volta para a home', cliente(u_ana).get('/ferias/em-ferias/').status_code == 302)

    def entrar(user):
        r = Client().post('/api/mobile/v1/auth/login/', {'email': user.email, 'senha': 'S3nha!teste',
                                                          'plataforma': 'android'}, content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f'Bearer {r.json().get("token")}')

    r = entrar(u_ana).get('/api/mobile/v1/m/ponto/ferias/')
    j = r.json() if r.status_code == 200 else {}
    t('app: minhas férias da planilha', r.status_code == 200 and j.get('fonte') == 'planilha' and j.get('vinculado')
      and j.get('disponivel') and j.get('saldo_total') == 30 and j.get('vencendo') == 1 and len(j.get('periodos')) == 2,
      (r.status_code, {k: j.get(k) for k in ('fonte', 'vinculado', 'saldo_total', 'vencendo')}))
    r = entrar(u_bruna).get('/api/mobile/v1/m/ponto/ferias/')
    j = r.json() if r.status_code == 200 else {}
    t('app: próxima férias programada', j.get('proxima') == {'inicio': '2027-01-04', 'fim': '2027-02-02', 'dias': 30,
                                                            'status': 'PROGRAMADO'}, j.get('proxima'))
    r = entrar(gestor).get('/api/mobile/v1/m/ponto/ferias-equipe/')
    j = r.json() if r.status_code == 200 else {}
    t('app: férias da equipe pela planilha', r.status_code == 200 and j.get('fonte') == 'planilha'
      and j.get('total_pessoas') == n_pessoas and j.get('em_gozo') == 1 and not j.get('erro')
      and len({l['employee_id'] for l in j.get('linhas', [])}) == n_pessoas, (r.status_code, j.get('erro'), j.get('total_pessoas')))
    j = entrar(gestor).get('/api/mobile/v1/m/ponto/ferias-equipe/', {'setor': str(loja1.id)}).json()
    t('app: filtro de setor', j.get('total_pessoas') == 2, j.get('total_pessoas'))

    txt = ferramentas_ponto._ler_ferias(u_ana, {})
    t('assistente: férias da Ana pela planilha', 'Fonte: Programação de Férias do DP' in txt and 'Vencendo: 30 dia(s)' in txt
      and '20/01/2027' in txt, txt[:300])
    txt = ferramentas_ponto._ler_ferias(gestor, {'equipe': 'sim'})
    t('assistente: equipe pela planilha sem o Tangerino ligado', 'Fonte: Programação de Férias do DP' in txt
      and 'De férias agora (1)' in txt and 'Lúcia Em Gozo' in txt, txt[:300])
    t('assistente: "minhas férias" da Carla', 'Saldo de férias: 15 dia(s).' in ferramentas._minhas_ferias(u_carla, {})
      and '15 dia(s) VENCIDOS' in ferramentas._minhas_ferias(u_carla, {}))

config.ferias_ativo, config.bloquear_navegacao_ferias = False, False
config.save()

print(f'\n{ok} ok, {fail} falha(s)')
