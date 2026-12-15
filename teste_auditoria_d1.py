"""Auditoria D-1 (/auditoria-d1/): a esteira portada do sistema Flask (11/11/2026).

Cobre: regras da tabela de correções (ação e receita validada), pontos de atenção (número fake, documento fake com
dígito verificador, documento com outro nome, duplicidade), gravação/reabrir/contestação procedente, improcedente e
desfazer (com os mesmos eventos do log do sistema antigo e o nome do usuário do portal como autor), Exportar no
layout do modelo_importacao_ged.csv (cp1252, ';'), planilha .xlsx, cruzamento SVA e Fixa com bases pequenas montadas
aqui (prévia, aplicar, reverter), WhatsApp (desligado não chama o envio; ligado manda só para o grupo de teste),
permissões por papel em telas e APIs (sem liberação ninguém entra; GESTOR não vê acessos/configuração) e
comentários de template. Pedido de 13/11/2026: botão "Exportar", plano correto pelos planos de /vendas/, quem contestou
pelos usuários ativos do portal, formato do VivoGo (linha "27 99999-9999", CPF/CNPJ e receita "100,75") na tela, no
Exportar e na planilha (o MySQL continua com os dígitos) e a busca geral por nº da venda/CPF em qualquer dia.

O MySQL é um dublê: um SQLite no diretório temporário fazendo as vezes do banco vivogo (o SQL do módulo roda
nele com três traduções mecânicas: %s → ?, ON DUPLICATE KEY → ON CONFLICT, sem FOR UPDATE). pymysql.connect é
trocado por uma função que falha: nada toca o MySQL real. core.evolution.enviar_texto é um mock.
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-auditoria-d1-'))
(PASTA / 'zz_auditoria_d1_settings.py').write_text(f"""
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
VIVOGO_MYSQL_URL = 'mysql://dublê:x@mysql-falso.invalid:3306/vivogo'
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-d1'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-d1-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_auditoria_d1_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import csv  # noqa: E402
import datetime as dt  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import sqlite3  # noqa: E402
from decimal import Decimal  # noqa: E402
from unittest import mock  # noqa: E402
from urllib.parse import unquote  # noqa: E402

import openpyxl  # noqa: E402
import pymysql  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from auditoria_d1 import categorias, importacao_vivogo, regras, whatsapp_lojas  # noqa: E402
from auditoria_d1 import mysql as d1mysql  # noqa: E402
from auditoria_d1.models import AcessoAuditoriaD1, ConfiguracaoAuditoriaD1, DisparoWhatsappD1  # noqa: E402
from auditoria_d1.permissoes import pode_ver  # noqa: E402
from cursos.models import GrupoWhatsappLoja  # noqa: E402
from users.models import Sector  # noqa: E402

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


# ---------------------------------------------------------------- dublê do MySQL (SQLite)
def _proibido(*a, **k):
    raise AssertionError('teste tentou abrir conexão com o MySQL real')


pymysql.connect = _proibido

sqlite3.register_adapter(dt.date, lambda d: d.isoformat())
sqlite3.register_adapter(dt.datetime, lambda d: d.isoformat(sep=' '))
sqlite3.register_adapter(Decimal, float)
sqlite3.register_converter('DATE', lambda b: dt.date.fromisoformat(b.decode()[:10]))
sqlite3.register_converter('TIMESTAMP', lambda b: dt.datetime.fromisoformat(b.decode()))

BANCO_FALSO = sqlite3.connect(str(PASTA / 'vivogo.sqlite3'), detect_types=sqlite3.PARSE_DECLTYPES, check_same_thread=False)
BANCO_FALSO.row_factory = lambda c, r: {col[0]: r[i] for i, col in enumerate(c.description)}
COLS_VENDA = ['ID_do_serviço', 'ID_da_venda', 'data_da_venda:DATE', 'PDV', 'Serviço_Técnico', 'Serviço', 'pilar',
              'Nome_do_vendedor', 'Nome_do_cliente', 'CPF_do_cliente', 'Documento_do_cliente', 'Plano_novo',
              'Plano_antigo', 'Nº_acesso', 'Nº_portabilidade', 'Valor_do_plano_novo:REAL', 'Valor_do_plano_antigo:REAL',
              'Receita:REAL', 'Status_do_Serviço', 'Status_BKO', 'Data_da_última_ativação:DATE', 'Data_de_ativação:DATE',
              'Cidade_do_cliente', 'UF_do_cliente', 'endereço_do_cliente', 'Observação', 'Grupo_do_tipo_de_plano',
              'Dia_de_vencimento', 'Data_da_instalação:DATE', 'iccid_3_g', 'Conta_Digital', 'Fidelizado',
              'Zerar_remuneração', 'Nº_protocolo', 'Nº_Protocolo_GED', 'Motivo_de_cancelamento', 'Status_da_Instalação',
              'Data_de_cancelamento_do_protocolo:DATE', 'usuário_cancelamento_do_protocolo']
BANCO_FALSO.executescript(
    'CREATE TABLE vendas_servicos (' + ', '.join(
        '`{}` {}'.format(c.split(':')[0], c.split(':')[1] if ':' in c else 'TEXT') for c in COLS_VENDA) + ');'
    + """
CREATE TABLE verificacao_vendas (
  id_servico TEXT PRIMARY KEY, id_venda TEXT, data_venda DATE, pdv TEXT, status TEXT NOT NULL,
  correcao_vivogo TEXT, tipo_penalidade TEXT, acao_necessaria TEXT, receita_original REAL, receita_correta REAL,
  plano_correto TEXT, linha_correta TEXT, documento_correto TEXT, receita_validada REAL,
  alterar_vivogo INTEGER NOT NULL DEFAULT 0, observacao TEXT, verificado_por TEXT, verificado_em TIMESTAMP,
  atualizado_em TIMESTAMP, origem TEXT NOT NULL DEFAULT 'MANUAL', confianca TEXT, cruzamento_anomes TEXT,
  importacao_id INTEGER, verificacao_anterior TEXT, contestacao_decisao TEXT, contestacao_solicitante TEXT,
  contestacao_motivo TEXT, contestacao_por TEXT, contestacao_em TIMESTAMP, divergencia_contestada TEXT);
CREATE TABLE verificacao_vendas_log (id INTEGER PRIMARY KEY AUTOINCREMENT, id_servico TEXT NOT NULL,
  evento TEXT NOT NULL, dados TEXT, usuario TEXT, em TIMESTAMP NOT NULL);
CREATE TABLE cruzamento_importacoes (id INTEGER PRIMARY KEY AUTOINCREMENT, origem TEXT NOT NULL, anomes TEXT NOT NULL,
  arquivo TEXT, base_de DATE, base_ate DATE, linhas INTEGER NOT NULL DEFAULT 0, aplicadas INTEGER NOT NULL DEFAULT 0,
  sugestoes INTEGER NOT NULL DEFAULT 0, revertidas INTEGER NOT NULL DEFAULT 0,
  manuais_sobrescritas INTEGER NOT NULL DEFAULT 0, nao_existe INTEGER NOT NULL DEFAULT 0, resultado TEXT,
  usuario TEXT, em TIMESTAMP NOT NULL, meses TEXT);
CREATE TABLE cruzamento_sugestoes (id INTEGER PRIMARY KEY AUTOINCREMENT, origem TEXT NOT NULL, anomes TEXT NOT NULL,
  importacao_id INTEGER NOT NULL, id_venda TEXT NOT NULL, id_servico TEXT, data_venda DATE, servico_base TEXT,
  confianca TEXT, motivo TEXT, correcao TEXT, penalidade TEXT);
CREATE TABLE vendas_valores_originais (id_servico TEXT PRIMARY KEY, receita REAL, valor_plano REAL, valor_plano_antigo REAL,
  status_bko TEXT, zerar_remuneracao TEXT, status_servico TEXT, fonte TEXT NOT NULL, capturado_em TIMESTAMP NOT NULL);
""")


def traduzir(sql):
    sql = sql.replace('%s', '?').replace(' FOR UPDATE', '').replace('INSERT IGNORE', 'INSERT OR IGNORE')
    sql = sql.replace('ON DUPLICATE KEY UPDATE', 'ON CONFLICT(id_servico) DO UPDATE SET')
    sql = re.sub(r'VALUES\((\w+)\)', r'excluded.\1', sql)
    sql = sql.replace('IN ((?, ?)', 'IN (VALUES (?, ?)')
    return sql


SQL_EXECUTADO = []


class CursorFalso:
    def __init__(self):
        self.c = BANCO_FALSO.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.c.close()

    def execute(self, sql, params=()):
        SQL_EXECUTADO.append(sql)
        self.c.execute(traduzir(sql), list(params))

    def executemany(self, sql, linhas):
        SQL_EXECUTADO.append(sql)
        linhas = [list(x) for x in linhas]
        if linhas:
            self.c.executemany(traduzir(sql), linhas)

    def fetchall(self):
        return self.c.fetchall()

    def fetchone(self):
        return self.c.fetchone()

    @property
    def lastrowid(self):
        return self.c.lastrowid

    @property
    def rowcount(self):
        return self.c.rowcount


class ConexaoFalsa:
    def cursor(self):
        return CursorFalso()

    def commit(self):
        BANCO_FALSO.commit()

    def rollback(self):
        BANCO_FALSO.rollback()

    def close(self):
        pass


d1mysql.conectar = lambda: ConexaoFalsa()


def q(sql, params=()):
    return BANCO_FALSO.execute(sql, params).fetchall()


def venda(id_servico, id_venda, data, pdv='LARANJEIRAS', servico='Alta Controle', grupo='Alta', pilar='Móvel',
          cliente='MARIA DA SILVA', cpf='52998224725', documento=None, plano='VIVO CONTROLE 10GB', acesso='27998761234',
          receita=59.9, valor=59.9, valor_antigo=None, status='Ativo', bko='Não avaliado', vendedor='JOAO VENDEDOR',
          protocolo=None, endereco='Rua A, 10, Bairro Centro, CEP 29000-000', **extra):
    dados = {'ID_do_serviço': id_servico, 'ID_da_venda': id_venda, 'data_da_venda': data, 'PDV': pdv,
             'Serviço_Técnico': servico, 'Serviço': grupo, 'pilar': pilar, 'Nome_do_vendedor': vendedor,
             'Nome_do_cliente': cliente, 'CPF_do_cliente': cpf, 'Documento_do_cliente': documento or cpf,
             'Plano_novo': plano, 'Nº_acesso': acesso, 'Receita': receita, 'Valor_do_plano_novo': valor,
             'Valor_do_plano_antigo': valor_antigo, 'Status_do_Serviço': status, 'Status_BKO': bko,
             'Nº_protocolo': protocolo, 'endereço_do_cliente': endereco, **extra}
    cols = list(dados)
    BANCO_FALSO.execute(f"INSERT INTO vendas_servicos ({', '.join('`' + c + '`' for c in cols)}) "
                        f"VALUES ({', '.join('?' * len(cols))})", [dados[c] for c in cols])
    BANCO_FALSO.commit()


# ---------------------------------------------------------------- pessoas
loja = Sector.objects.create(name='LARANJEIRAS')
loja2 = Sector.objects.create(name='Loja Glória')


def pessoa(nome, **kw):
    return User.objects.create_user(username=nome, email=f'{nome}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=nome.split('.')[-1].title(), last_name='Teste', sector=loja, **kw)


superadm = pessoa('zz.d1.super', hierarchy='SUPERADMIN')
consulta = pessoa('zz.d1.consulta')
auditor = pessoa('zz.d1.auditor')
gestor = pessoa('zz.d1.gestor')
semacesso = pessoa('zz.d1.nada', hierarchy='ADMIN')
AcessoAuditoriaD1.objects.create(user=consulta, papel='CONSULTA')
AcessoAuditoriaD1.objects.create(user=auditor, papel='AUDITOR')
AcessoAuditoriaD1.objects.create(user=gestor, papel='GESTOR')
cs, cc, ca, cg, cn = Client(), Client(), Client(), Client(), Client()
cs.force_login(superadm)
cc.force_login(consulta)
ca.force_login(auditor)
cg.force_login(gestor)
cn.force_login(semacesso)
NOME_AUDITOR = 'Auditor Teste'


def jpost(cliente, url, dados):
    return cliente.post(url, json.dumps(dados), content_type='application/json')


# =====================================================================================================
print('== REGRAS DA TABELA DE CORREÇÕES ==')
t('categorias na ordem da Pasta1.xlsx (atalhos 1–7)', categorias.CATEGORIAS['correcoes'] == [
    'VENDA INEXISTENTE', 'VALORES INCORRETOS', 'PLANO INCORRETO', 'LINHA INCORRETA', 'DIVERGÊNCIA CADASTRAL',
    'MOVIMENTO INELEGÍVEL', 'VENDA EM DUPLICIDADE'])
t('22 penalidades, SVA NÃO ATIVADO e FIBRA CANCELADA entre elas', len(categorias.CATEGORIAS['penalidades']) == 22
  and {'SVA NÃO ATIVADO', 'FIBRA CANCELADA'} <= set(categorias.CATEGORIAS['penalidades']))
ORIGEM = {'id_servico': '1', 'id_venda': '10', 'data_venda': dt.date(2026, 10, 5), 'pdv': 'LARANJEIRAS', 'receita': Decimal('59.90')}


def reg(**p):
    return regras.registro(p, ORIGEM)


r = reg(status='CONFORME')
t('Conforme: sem ação, receita validada = receita, não altera VivoGo',
  (r['acao_necessaria'], r['receita_validada'], r['alterar_vivogo']) == (None, 59.9, 0))
r = reg(status='DIVERGENTE', correcao='VENDA INEXISTENTE')
t('Venda inexistente: EXCLUIR VENDA, receita 0, altera', (r['acao_necessaria'], r['receita_validada'], r['alterar_vivogo']) == ('EXCLUIR VENDA', 0.0, 1))
try:
    reg(status='DIVERGENTE', correcao='MOVIMENTO INELEGÍVEL')
    t('Movimento inelegível exige penalidade', False)
except ValueError as e:
    t('Movimento inelegível exige penalidade', 'penalidade' in str(e))
r = reg(status='DIVERGENTE', correcao='MOVIMENTO INELEGÍVEL', penalidade='REALTA')
t('Movimento inelegível: EXCLUIR VENDA, receita 0, penalidade gravada',
  (r['acao_necessaria'], r['receita_validada'], r['tipo_penalidade']) == ('EXCLUIR VENDA', 0.0, 'REALTA'))
try:
    reg(status='DIVERGENTE', correcao='VALORES INCORRETOS')
    t('Valores incorretos exige receita', False)
except ValueError:
    t('Valores incorretos exige receita', True)
r = reg(status='DIVERGENTE', correcao='VALORES INCORRETOS', receita_correta='R$ 1.234,50')
t('Valores incorretos: CORRIGIR RECEITA, receita validada = correta (1.234,50)',
  (r['acao_necessaria'], r['receita_validada']) == ('CORRIGIR RECEITA', 1234.5))
r = reg(status='DIVERGENTE', correcao='PLANO INCORRETO', plano_correto='VIVO POS 50GB')
t('Plano incorreto sem receita: CORRIGIR PLANO, receita da venda', (r['acao_necessaria'], r['receita_validada'], r['plano_correto']) == ('CORRIGIR PLANO', 59.9, 'VIVO POS 50GB'))
r = reg(status='DIVERGENTE', correcao='PLANO INCORRETO', plano_correto='VIVO POS 50GB', receita_correta='99,90')
t('Plano incorreto com receita: receita validada = correta', r['receita_validada'] == 99.9)
try:
    reg(status='DIVERGENTE', correcao='LINHA INCORRETA', linha_correta='99999')
    t('Linha incorreta exige DDD (10+ dígitos)', False)
except ValueError:
    t('Linha incorreta exige DDD (10+ dígitos)', True)
r = reg(status='DIVERGENTE', correcao='LINHA INCORRETA', linha_correta='(27) 99999-1111')
t('Linha incorreta: ALTERAR Nº ACESSO, receita da venda, só dígitos', (r['acao_necessaria'], r['receita_validada'], r['linha_correta']) == ('ALTERAR Nº ACESSO', 59.9, '27999991111'))
r = reg(status='DIVERGENTE', correcao='DIVERGÊNCIA CADASTRAL', documento_correto='111.444.777-35')
t('Divergência cadastral: sem ação, receita da venda, altera', (r['acao_necessaria'], r['receita_validada'], r['alterar_vivogo'], r['documento_correto']) == (None, 59.9, 1, '11144477735'))
r = reg(status='DIVERGENTE', correcao='VENDA EM DUPLICIDADE')
t('Venda em duplicidade: sem ação, receita da venda', (r['acao_necessaria'], r['receita_validada']) == (None, 59.9))
try:
    reg(status='DIVERGENTE', correcao='OUTRA COISA')
    t('correção fora da lista é recusada', False)
except ValueError:
    t('correção fora da lista é recusada', True)

print('== PONTOS DE ATENÇÃO ==')
t('CPF válido passa no dígito verificador', regras.doc_valido('529.982.247-25'))
t('CPF com dígito errado é inválido', not regras.doc_valido('529.982.247-24'))
t('CNPJ válido passa', regras.doc_valido('11.222.333/0001-81'))
t('CNPJ com dígito errado é inválido', not regras.doc_valido('11.222.333/0001-80'))
t('documento suspeito: dígitos repetidos', regras.documento_suspeito('11111111111'))
t('documento suspeito: sequência 123456789', regras.documento_suspeito('12345678909'))
t('documento comum não é suspeito', not regras.documento_suspeito('52998224725'))
t('número suspeito: repetido', regras.numero_suspeito('27999999999'))
t('número suspeito: sequência', regras.numero_suspeito('27912345678'))
t('número suspeito: curto', regras.numero_suspeito('12345'))
t('número comum não é suspeito', not regras.numero_suspeito('27998761234'))

D = dt.date(2026, 10, 5)
venda('S1', '100', D)                                                       # normal
venda('S2', '101', D, cliente='JOSE PEREIRA', cpf='11144477735', acesso='27998761234')   # acesso de outro cliente
venda('S3', '102', D, cliente='CARLOS', cpf='11111111111', acesso='27999999999')          # doc e número fake
venda('S4', '103', D, cliente='ANA', cpf='52998224724', acesso='27981112222')             # DV inválido
venda('S5', '104', D, cliente='PEDRO SOUZA', cpf='39053344705', acesso='27981113333', plano='VIVO POS')
venda('S6', '105', D, cliente='PEDRO SOUZA', cpf='39053344705', acesso='27981113333', plano='VIVO POS')  # duplicidade de S5
venda('S7', '106', D, cliente='PAULO MENDES', cpf='52998224725', acesso='27981114444')    # mesmo doc com outro nome que S1
venda('S8', '107', D, servico='Troca Fidelizada')                                         # fora do escopo
venda('S9', '108', D, status='Cancelado', receita=0, acesso=None)
venda('S10', '109', dt.date(2026, 10, 6), servico='Downgrade de Plano')                    # fora do escopo
cache.clear()

r = ca.get('/auditoria-d1/api/vendas?data=2026-10-05')
t('API vendas responde', r.status_code == 200, r.content[:300])
itens = {i['id_servico']: i for i in r.json()['itens']}
t('escopo: fora Troca Fidelizada e Downgrade', 'S8' not in itens and 'S1' in itens)
alertas = {k: ' | '.join(a['txt'] for a in v['alertas']) for k, v in itens.items()}
t('número fake: acesso lançado para outro cliente', 'Número de acesso lançado para outro cliente' in alertas['S2'])
t('mesmo acesso do MESMO cliente não alerta (S1 x S7 não compartilham acesso)', 'outro cliente' not in alertas['S7'])
t('número fake: dígitos repetidos', 'Número de acesso suspeito' in alertas['S3'])
t('documento fake: dígitos repetidos', 'Documento fake: dígitos repetidos' in alertas['S3'])
t('documento fake: dígito verificador inválido', 'dígito verificador inválido' in alertas['S4'])
t('documento lançado com outro nome no mês', 'Documento lançado com outro nome no mês: PAULO MENDES' in alertas['S1'])
s6 = [a for a in itens['S6']['alertas'] if a.get('sugere') == 'VENDA EM DUPLICIDADE']
t('duplicidade: a cópia (maior nº) recebe o alerta com o botão', bool(s6) and 'do serviço S5' in s6[0]['txt'])
t('duplicidade: o 1º lançamento só recebe o aviso baixo', any(a['nivel'] == 'baixo' and 'este é o 1º' in a['txt'] for a in itens['S5']['alertas']))
t('serviço cancelado sugere Venda inexistente', any(a.get('sugere') == 'VENDA INEXISTENTE' for a in itens['S9']['alertas']))
t('sem acesso e receita zerada', 'Venda sem número de acesso' in alertas['S9'] and 'Receita zerada' in alertas['S9'])
dias = cc.get('/auditoria-d1/api/dias?mes=2026-10').json()['dias']
t('dias do mês com totais', {d['dia']: d['total'] for d in dias} == {'2026-10-05': 8})

print('== GRAVAR, REABRIR, CONTESTAR ==')
r = jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [
    {'id_servico': 'S1', 'data_venda': '2026-10-05', 'status': 'CONFORME'},
    {'id_servico': 'S9', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE', 'correcao': 'VENDA INEXISTENTE'},
    {'id_servico': 'S2', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE', 'correcao': 'VALORES INCORRETOS', 'receita_correta': '30,00'},
    {'id_servico': 'S3', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE', 'correcao': 'LINHA INCORRETA', 'linha_correta': '27988887777'},
]})
t('salvar 4 verificações', r.status_code == 200 and r.json()['salvos'] == 4, r.content[:300])
linhas = {x['id_servico']: x for x in q('SELECT * FROM verificacao_vendas')}
t('verificado_por = nome do usuário do portal', linhas['S1']['verificado_por'] == NOME_AUDITOR)
t('S9 Venda inexistente: EXCLUIR, 0, alterar 1', (linhas['S9']['acao_necessaria'], linhas['S9']['receita_validada'], linhas['S9']['alterar_vivogo']) == ('EXCLUIR VENDA', 0, 1))
t('S2 valores: receita validada 30', linhas['S2']['receita_validada'] == 30 and linhas['S2']['receita_original'] == 59.9)
t('origem MANUAL (default da tabela)', linhas['S1']['origem'] == 'MANUAL')
log = q("SELECT * FROM verificacao_vendas_log WHERE evento = 'SALVAR'")
t('log SALVAR por serviço, com usuário do portal e JSON', len(log) == 4 and all(x['usuario'] == NOME_AUDITOR for x in log)
  and json.loads(log[0]['dados'])['status'] in ('CONFORME', 'DIVERGENTE'))
orig = {x['id_servico']: x for x in q('SELECT * FROM vendas_valores_originais')}
t('salvar captura os valores de antes (fonte VERIFICACAO)', set(orig) >= {'S1', 'S2', 'S3', 'S9'}
  and orig['S2']['receita'] == 59.9 and orig['S2']['valor_plano'] == 59.9 and orig['S2']['status_bko'] == 'Não avaliado'
  and orig['S2']['status_servico'] == 'Ativo' and orig['S2']['fonte'] == 'VERIFICACAO' and orig['S2']['capturado_em'], orig.get('S2'))
# importação no VivoGo muda a origem; salvar de novo não troca a captura nem a receita_original
BANCO_FALSO.execute("UPDATE vendas_servicos SET Receita = 30, Valor_do_plano_novo = 30, Status_BKO = 'Improcedente' WHERE `ID_do_serviço` = 'S2'")
BANCO_FALSO.execute("UPDATE verificacao_vendas SET receita_original = 30 WHERE id_servico = 'S2'")
BANCO_FALSO.commit()
r = jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [
    {'id_servico': 'S2', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE', 'correcao': 'VALORES INCORRETOS', 'receita_correta': '30,00'}]})
o2 = q("SELECT * FROM vendas_valores_originais WHERE id_servico='S2'")[0]
v2 = q("SELECT * FROM verificacao_vendas WHERE id_servico='S2'")[0]
t('salvar depois da importação: captura não é sobrescrita (59,90, Não avaliado)', r.status_code == 200
  and (o2['receita'], o2['valor_plano'], o2['status_bko']) == (59.9, 59.9, 'Não avaliado'), o2)
t('salvar depois da importação: receita_original volta a ser a de antes (59,90)', v2['receita_original'] == 59.9, v2)
it2 = {i['id_servico']: i for i in ca.get('/auditoria-d1/api/vendas?data=2026-10-05').json()['itens']}['S2']
t('tela da venda recebe a receita de antes e a de hoje', it2.get('receita_antes') == 59.9 and it2['receita'] == 30, it2)
BANCO_FALSO.execute("UPDATE vendas_servicos SET Receita = 59.9, Valor_do_plano_novo = 59.9, Status_BKO = 'Não avaliado' WHERE `ID_do_serviço` = 'S2'")
BANCO_FALSO.commit()
r = jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [{'id_servico': 'S4', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE', 'correcao': 'MOVIMENTO INELEGÍVEL'}]})
t('validação do servidor (sem penalidade) → 400 com mensagem', r.status_code == 400 and 'penalidade' in r.json()['erro'])
r = jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [{'id_servico': 'S8', 'data_venda': '2026-10-05', 'status': 'CONFORME'}]})
t('serviço fora do escopo → 404', r.status_code == 404)
r = ca.delete('/auditoria-d1/api/verificacoes/S1')
t('reabrir apaga a verificação e grava REABRIR', r.status_code == 200 and not q("SELECT 1 FROM verificacao_vendas WHERE id_servico='S1'")
  and q("SELECT usuario FROM verificacao_vendas_log WHERE evento='REABRIR' AND id_servico='S1'")[0]['usuario'] == NOME_AUDITOR)

r = jpost(ca, '/auditoria-d1/api/contestacoes', {'id_servico': 'S1', 'decisao': 'PROCEDENTE', 'solicitante': 'Gerente', 'motivo': 'x'})
t('só venda divergente se contesta', r.status_code == 400)
r = jpost(ca, '/auditoria-d1/api/contestacoes', {'id_servico': 'S9', 'decisao': 'PROCEDENTE', 'solicitante': '', 'motivo': 'x'})
t('contestação exige quem contestou', r.status_code == 400)
r = jpost(ca, '/auditoria-d1/api/contestacoes', {'id_servico': 'S9', 'decisao': 'PROCEDENTE', 'solicitante': 'Gerente Loja', 'motivo': 'Cliente existe'})
v = q("SELECT * FROM verificacao_vendas WHERE id_servico='S9'")[0]
t('procedente: CONTESTADA, VOLTAR VENDA, receita original, origem CONTESTACAO', r.status_code == 200 and
  (v['status'], v['acao_necessaria'], v['receita_validada'], v['origem'], v['alterar_vivogo']) == ('CONTESTADA', 'VOLTAR VENDA', 0, 'CONTESTACAO', 1), r.content[:300])
t('procedente guarda a divergência e quem analisou', json.loads(v['divergencia_contestada'])['correcao_vivogo'] == 'VENDA INEXISTENTE'
  and v['contestacao_por'] == NOME_AUDITOR and v['contestacao_decisao'] == 'PROCEDENTE')
t('log CONTESTACAO', len(q("SELECT 1 FROM verificacao_vendas_log WHERE evento='CONTESTACAO' AND id_servico='S9'")) == 1)
# exportar com a contestada (antes de desfazer)
r = ca.get('/auditoria-d1/api/exportar?mes=2026-10')
t('exportar responde CSV', r.status_code == 200 and r['Content-Type'].startswith('text/csv'), r.content[:200])
texto = r.content.decode('cp1252')
modelo = (pathlib.Path(importacao_vivogo.MODELO).read_bytes().decode('cp1252').splitlines()[0])
t('cabeçalho do CSV = modelo_importacao_ged.csv', texto.splitlines()[0] == modelo)
rows = list(csv.reader(io.StringIO(texto), delimiter=';'))
cab = rows[0]
por_venda = {x[cab.index('ID Venda')]: dict(zip(cab, x)) for x in rows[1:]}
t('contestada procedente sai como Procedente sem motivo', por_venda.get('108', {}).get('Status BKO(*)(**)') == 'Procedente'
  and por_venda['108']['Motivo Reprovação(**)'] == '')
t('contestada procedente desfaz: Zerar Não, sem Motivo Cancelamento, receita de antes e observação',
  por_venda['108']['Zerar Remuneração(**)'] == 'Não' and por_venda['108']['Motivo Cancelamento(**)'] == ''
  and por_venda['108']['Receita'] == '0,00' and por_venda['108']['Valor Receita(**)'] == '0,00'
  and por_venda['108']['Observação(**)'] == 'Auditoria D-1: contestação procedente, venda volta (VENDA INEXISTENTE)', por_venda.get('108'))
t('procedente: Situação do serviço = a de antes da auditoria, nunca Cancelado',
  por_venda['108']['Situação do serviço(**)'] != 'Cancelado', por_venda['108'].get('Situação do serviço(**)'))
t('valores incorretos: Receita e Valor Receita = receita correta e observação com quem verificou', por_venda['101']['Receita'] == '30,00'
  and por_venda['101']['Valor Receita(**)'] == '30,00'
  and por_venda['101']['Observação(**)'].startswith('Auditoria D-1: VALORES INCORRETOS')
  and por_venda['101']['Observação(**)'].endswith(f'verificado por {NOME_AUDITOR}'), por_venda['101'].get('Observação(**)'))
t('valores incorretos: Valor Plano não muda mais (o de antes, 59,90)', por_venda.get('101', {}).get('Valor Plano(**)') == '59,90')
t('valores incorretos: Status BKO Improcedente, Zerar Não, situação da venda',
  (por_venda['101']['Status BKO(*)(**)'], por_venda['101']['Zerar Remuneração(**)'], por_venda['101']['Situação do serviço(**)'])
  == ('Improcedente', 'Não', 'Não avaliado'), por_venda['101'])
t('layout novo: Valor Receita(**) é a última coluna; Zerar e Observação com (**)', cab[-1] == 'Valor Receita(**)'
  and 'Zerar Remuneração(**)' in cab and 'Observação(**)' in cab)
t('Serviço(*) sai como o Serviço_Técnico da venda', por_venda['101']['Serviço(*)'] == 'Alta Controle')
t('ID Serviço fica logo depois de ID Venda e traz o ID do serviço', cab.index('ID Serviço') == cab.index('ID Venda') + 1
  and por_venda['101']['ID Serviço'] == 'S2')
resumo = json.loads(unquote(r['X-Resumo']))
BANCO_FALSO.execute("DELETE FROM vendas_valores_originais WHERE id_servico = 'S3'")
BANCO_FALSO.commit()
ca.get('/auditoria-d1/api/exportar?mes=2026-10')
o3 = q("SELECT * FROM vendas_valores_originais WHERE id_servico='S3'")
t('Exportar captura antes de gerar o arquivo (fonte EXPORTAR)', len(o3) == 1 and o3[0]['fonte'] == 'EXPORTAR' and o3[0]['receita'] == 59.9, o3)
t('captura filtra por (PDV, data) junto com os IDs', any('INSERT IGNORE INTO vendas_valores_originais' in x
  and '(s.`PDV`, s.`data_da_venda`) IN' in x and 's.`ID_do_serviço` IN' in x for x in SQL_EXECUTADO))
t('linha incorreta fica fora do arquivo e vai para os manuais', '102' not in por_venda and any(m['id_venda'] == '102' for m in resumo['manuais']))
t('resumo conta a contestada', resumo['contestadas'] >= 1 and resumo['total'] == len(rows) - 1, resumo)
from auditoria_d1.views import resumo_cabecalho  # noqa: E402
_grande = resumo_cabecalho({'incluidas': [{'id_venda': str(i), 'servico': 'Alta Banda Larga', 'correcao': 'MOVIMENTO INELEGÍVEL',
                                             'data': '05/11/2026', 'contestada': i % 50 == 0} for i in range(3000)],
                            'manuais': [{'id_venda': str(i), 'correcao': 'LINHA INCORRETA', 'motivo': 'x' * 40, 'valor': '27 99999-0000'}
                                        for i in range(500)]})
_tam = len(__import__('urllib.parse', fromlist=['quote']).quote(json.dumps(_grande, ensure_ascii=False)))
t('X-Resumo enxuto: 3000 vendas e 500 manuais cabem no cabeçalho (< 16 KB)', _tam < 16000 and _grande['total'] == 3000
  and _grande['contestadas'] == 60 and _grande['manuais_total'] == 500 and len(_grande['manuais']) == 60, _tam)

r = ca.delete('/auditoria-d1/api/contestacoes/S9')
v = q("SELECT * FROM verificacao_vendas WHERE id_servico='S9'")[0]
t('desfazer procedente: volta DIVERGENTE / Venda inexistente / receita 0',
  r.status_code == 200 and (v['status'], v['correcao_vivogo'], v['receita_validada'], v['contestacao_decisao']) == ('DIVERGENTE', 'VENDA INEXISTENTE', 0, None))
t('log DESF_CONTEST', len(q("SELECT 1 FROM verificacao_vendas_log WHERE evento='DESF_CONTEST'")) == 1)
r = ca.get('/auditoria-d1/api/exportar?mes=2026-10')
rows = list(csv.reader(io.StringIO(r.content.decode('cp1252')), delimiter=';'))
por_venda = {x[rows[0].index('ID Venda')]: dict(zip(rows[0], x)) for x in rows[1:]}
t('venda inexistente sai Improcedente + motivo', por_venda['108']['Status BKO(*)(**)'] == 'Improcedente'
  and por_venda['108']['Motivo Reprovação(**)'] == 'Lançamento incorreto no Vivo GO')
t('venda inexistente: Zerar Remuneração = Não, Motivo Cancelamento, Situação Cancelado e observação',
  por_venda['108']['Zerar Remuneração(**)'] == 'Não' and por_venda['108']['Motivo Cancelamento(**)'] == 'VENDA INEXISTENTE'
  and por_venda['108']['Situação do serviço(**)'] == 'Cancelado'
  and por_venda['108']['Observação(**)'] == f'Auditoria D-1: VENDA INEXISTENTE · verificado por {NOME_AUDITOR}', por_venda['108'])
r = jpost(ca, '/auditoria-d1/api/contestacoes', {'id_servico': 'S2', 'decisao': 'IMPROCEDENTE', 'solicitante': 'Vendedor', 'motivo': 'alegou'})
v = q("SELECT * FROM verificacao_vendas WHERE id_servico='S2'")[0]
t('improcedente: continua DIVERGENTE com a contestação registrada', (v['status'], v['contestacao_decisao'], v['receita_validada']) == ('DIVERGENTE', 'IMPROCEDENTE', 30))
r = ca.delete('/auditoria-d1/api/contestacoes/S2')
v = q("SELECT * FROM verificacao_vendas WHERE id_servico='S2'")[0]
t('apagar registro improcedente: limpa só a contestação', v['status'] == 'DIVERGENTE' and v['contestacao_decisao'] is None)
h = ca.get('/auditoria-d1/api/historico/S9').json()
t('histórico do serviço em ordem decrescente', [x['evento'] for x in h][:3] == ['DESF_CONTEST', 'CONTESTACAO', 'SALVAR'])

print('== EXPORTAR: ZERAR, MOTIVO CANCELAMENTO, RECEITA E OBSERVAÇÃO (18/11/2026) ==')
_cols = [c.split(' AS ')[1].strip().rstrip(',') for c in __import__('auditoria_d1.mysql', fromlist=['x']).COLUNAS_VENDA.strip().splitlines()]
_base = dict.fromkeys(_cols)
_base.update(id_servico='X1', id_venda='9001', data_venda=dt.date(2026, 10, 5), pdv='LARANJEIRAS', servico='Alta Banda Larga',
             receita=99.9, valor_plano=99.9, zerar_remuneracao='0', status_bko='Não avaliado', status_servico='Ativo',
             v_status='DIVERGENTE', v_receita_original=99.9, v_por='DEBORA ROCHA DOS SANTOS NASCIMENTO')


def _gerar(**k):
    dados, _res = importacao_vivogo.gerar([{**_base, **k}])
    linhas = list(csv.reader(io.StringIO(dados.decode('cp1252')), delimiter=';'))
    return dict(zip(linhas[0], linhas[1])) if len(linhas) > 1 else None


L = _gerar(v_correcao='MOVIMENTO INELEGÍVEL', v_penalidade='FIBRA CANCELADA')
t('inelegível: Improcedente, motivo de reprovação mantido, Zerar Remuneração = Não',
  (L['Status BKO(*)(**)'], L['Motivo Reprovação(**)'], L['Zerar Remuneração(**)']) == ('Improcedente', 'Outros erros', 'Não'), L)
t('inelegível: Motivo Cancelamento = correção - penalidade; Receita e Valor Receita = a de antes (não zera)',
  L['Motivo Cancelamento(**)'] == 'MOVIMENTO INELEGÍVEL - FIBRA CANCELADA' and L['Receita'] == '99,90'
  and L['Valor Receita(**)'] == '99,90' and L['Situação do serviço(**)'] == 'Cancelado', L)
t('inelegível: observação no formato pedido',
  L['Observação(**)'] == 'Auditoria D-1: MOVIMENTO INELEGÍVEL · FIBRA CANCELADA · verificado por DEBORA ROCHA DOS SANTOS NASCIMENTO', L['Observação(**)'])
L = _gerar(v_correcao='MOVIMENTO INELEGÍVEL', v_penalidade='FIBRA CANCELADA', v_observacao='  cliente   cancelou no 3º dia ')
t('observação do auditor entra entre a penalidade e quem verificou', L['Observação(**)'] ==
  'Auditoria D-1: MOVIMENTO INELEGÍVEL · FIBRA CANCELADA · cliente cancelou no 3º dia · verificado por DEBORA ROCHA DOS SANTOS NASCIMENTO')
L = _gerar(v_correcao='PLANO INCORRETO', v_receita_correta=49.9, v_plano_correto='Outro')
t('plano incorreto com receita: Receita e Valor Receita = 49,90, Valor Plano o de antes (99,90)',
  L['Valor Plano(**)'] == '99,90' and L['Receita'] == '49,90' and L['Valor Receita(**)'] == '49,90'
  and L['Zerar Remuneração(**)'] == 'Não' and L['Status BKO(*)(**)'] == 'Improcedente', L)
t('plano incorreto sem receita continua fora do arquivo', _gerar(v_correcao='PLANO INCORRETO', v_plano_correto='Outro') is None)
L = _gerar(v_status='CONTESTADA', v_correcao='MOVIMENTO INELEGÍVEL', v_penalidade='FIBRA CANCELADA', receita=0,
           zerar_remuneracao='1', motivo_cancelamento='MOVIMENTO INELEGÍVEL - FIBRA CANCELADA')
t('procedente desfaz tudo mesmo com o VivoGo já zerado (receita volta à original 99,90)',
  (L['Status BKO(*)(**)'], L['Motivo Reprovação(**)'], L['Zerar Remuneração(**)'], L['Motivo Cancelamento(**)'], L['Receita'],
   L['Valor Receita(**)']) == ('Procedente', '', 'Não', '', '99,90', '99,90'), L)
t('procedente: observação de volta', L['Observação(**)'] == 'Auditoria D-1: contestação procedente, venda volta (MOVIMENTO INELEGÍVEL)')
L = _gerar(v_status='CONTESTADA', v_correcao='VALORES INCORRETOS', v_receita_correta=30, receita=30, valor_plano=30)
t('valores incorretos contestado: Valor Plano e Receita voltam a 99,90', L['Valor Plano(**)'] == '99,90' and L['Receita'] == '99,90'
  and L['Valor Receita(**)'] == '99,90' and L['Status BKO(*)(**)'] == 'Procedente'
  and L['Observação(**)'] == 'Auditoria D-1: contestação procedente, venda volta (VALORES INCORRETOS)', L)

print('== EXPORTAR: VALORES DE ANTES DA AUDITORIA (vendas_valores_originais, 10/12/2026) ==')
_antes = dict(receita_antes=120, valor_plano_antes=150, valor_plano_antigo_antes=30, status_bko_antes='Procedente',
              zerar_antes='0', status_servico_antes='Ativo')
L = _gerar(v_correcao='MOVIMENTO INELEGÍVEL', v_penalidade='FIBRA CANCELADA', receita=0, valor_plano=0, **_antes)
t('exclusão: Valor Receita e Receita = receita de antes (120,00); Valor Plano = o de antes (150,00)',
  (L['Valor Receita(**)'], L['Receita'], L['Valor Plano(**)'], L['Valor Plano Antigo(**)']) == ('120,00', '120,00', '150,00', '30,00'), L)
L = _gerar(v_correcao='VALORES INCORRETOS', v_receita_correta=45, receita=45, valor_plano=45, **_antes)
t('valores incorretos já importado: Valor Receita 45,00 e Valor Plano o de antes (150,00)',
  (L['Valor Receita(**)'], L['Valor Plano(**)']) == ('45,00', '150,00'), L)
L = _gerar(v_status='CONTESTADA', v_correcao='VENDA INEXISTENTE', receita=0, status_servico='Cancelado', status_bko='Improcedente',
           zerar_remuneracao='1', **_antes)
t('procedente: Situação, Valor Receita e Valor Plano = os de antes; sem motivos',
  (L['Status BKO(*)(**)'], L['Situação do serviço(**)'], L['Zerar Remuneração(**)'], L['Valor Receita(**)'], L['Valor Plano(**)'],
   L['Motivo Reprovação(**)'], L['Motivo Cancelamento(**)']) == ('Procedente', 'Confirmado', 'Não', '120,00', '150,00', '', ''), L)
L = _gerar(v_status='CONTESTADA', v_correcao='VENDA INEXISTENTE', receita=0, status_servico='Cancelado',
           **{**_antes, 'status_servico_antes': 'Cancelado', 'status_bko_antes': 'Não avaliado'})
t('procedente: venda que já era Cancelado antes não volta como Cancelado', L['Situação do serviço(**)'] != 'Cancelado', L)
L = _gerar(v_correcao='VENDA INEXISTENTE', receita=0, v_receita_original=80)
t('sem captura: receita de antes cai na receita_original da verificação (80,00)', L['Valor Receita(**)'] == '80,00', L)

print('== PLANILHA .XLSX ==')
r = cc.get('/auditoria-d1/api/exportar-planilha?mes=2026-10')
t('planilha baixa para CONSULTA', r.status_code == 200 and r['Content-Type'].startswith('application/vnd.openxml'))
wb = openpyxl.load_workbook(io.BytesIO(r.content))
ws = wb['base']
cab = [c.value for c in ws[1]]
t('cabeçalho da aba base', cab == regras.CABECALHO_PLANILHA)
lin = {str(row[cab.index('Nº da Venda')]): row for row in ws.iter_rows(min_row=2, values_only=True)}
t('VENDA DUPLICADA: cópia DUPLICADO, original UNICO', lin['105'][cab.index('VENDA DUPLICADA')] == 'DUPLICADO'
  and lin['104'][cab.index('VENDA DUPLICADA')] == 'UNICO')
t('Status e receita validada', lin['101'][cab.index('Status')] == 'Divergente' and lin['101'][cab.index('RECEITA VALIDADA')] == 30)
t('planilha: RECEITA ANTES DA AUDITORIA logo depois de Receita', cab.index('RECEITA ANTES DA AUDITORIA') == cab.index('Receita') + 1
  and lin['101'][cab.index('RECEITA ANTES DA AUDITORIA')] == 59.9)
_ws_fmt = {c.value: i for i, c in enumerate(ws[1])}
_l2 = next(ws.iter_rows(min_row=2, max_row=2))
t('planilha: datas e verificado em continuam formatadas', _l2[_ws_fmt['Data']].number_format == 'dd/mm/yyyy'
  and (_l2[_ws_fmt['VERIFICADO EM']].value is None or _l2[_ws_fmt['VERIFICADO EM']].number_format == 'dd/mm/yyyy hh:mm'))


def _vendas_planilha(hoje_):
    with mock.patch.object(regras, 'hoje', lambda: hoje_):
        ws_ = openpyxl.load_workbook(io.BytesIO(cc.get('/auditoria-d1/api/exportar-planilha?mes=2026-10').content))['base']
    return {row[cab.index('Data')].date() for row in ws_.iter_rows(min_row=2, values_only=True)}, ws_.max_row


_datas, _ = _vendas_planilha(dt.date(2026, 10, 6))
t('planilha do mês só até o dia fechado: hoje 06/10 → só as vendas de 05/10', _datas == {dt.date(2026, 10, 5)}, _datas)
_datas, _n = _vendas_planilha(dt.date(2026, 10, 5))
t('planilha: vendas de hoje (05/10) ficam de fora; sem dia fechado sai só o cabeçalho', not _datas and _n == 1, (_datas, _n))
_datas, _ = _vendas_planilha(dt.date(2026, 12, 7))
t('planilha de mês já fechado sai inteira', dt.date(2026, 10, 5) in _datas)

print('== CRUZAMENTO SVA ==')
DS = dt.date(2026, 10, 10)
venda('SV1', '200', DS, servico='SVA Móvel', grupo='SVA', pilar='SVA', plano='NETFLIX PADRAO', acesso=None,
      cliente='LUCAS LIMA', cpf='39053344705', receita=20, valor=20)
venda('SV1b', '200', DS, servico='Alta Controle', grupo='Alta', pilar='Móvel', plano='VIVO CONTROLE', acesso='27981230001',
      cliente='LUCAS LIMA', cpf='39053344705')
venda('SV2', '201', DS, servico='SVA Móvel', grupo='SVA', pilar='SVA', plano='SPOTIFY PREMIUM', acesso='27981230002',
      cliente='BIA', cpf='11144477735', receita=15, valor=15)
cache.clear()
# verificação manual em SV2 antes (a automação prevalece e guarda)
jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [{'id_servico': 'SV2', 'data_venda': '2026-10-10', 'status': 'CONFORME'}]})


def base_sva(linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(['AnoMes', 'DT_MVMT', 'FLAG_VNCL', 'Documento', 'NU_TLFN', 'NOME', 'DS_SRVC', 'NO_SRVC', 'DS_CLSF_SVA', 'Nome Loja'])
    for x in linhas:
        ws.append(x)
    ws.append(['Filtros aplicados: ...'])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


arq = base_sva([
    ['202610', dt.datetime(2026, 10, 10), '0', '39053344705', '27981230001', 'JOAO VENDEDOR', 'NETFLIX PADRAO', 'NETFLIX', 'SVA AVULSO', 'LARANJEIRAS'],
    ['202610', dt.datetime(2026, 10, 11), '0', '11144477735', '27981230002', 'JOAO VENDEDOR', 'SPOTIFY', 'SPOTIFY', 'SVA AVULSO', 'LARANJEIRAS'],
    ['202610', dt.datetime(2026, 10, 9), '1', '00000000191', '27900000000', 'X', 'CONTROLE 10GB', 'NETFLIX', 'PLANO CONTROLE', 'LARANJEIRAS'],
])
r = ca.post('/auditoria-d1/api/sva/previa', {'base': SimpleUploadedFile('base.xlsx', arq)})
t('AUDITOR não importa base SVA (403)', r.status_code == 403)
r = cg.post('/auditoria-d1/api/sva/previa', {'base': SimpleUploadedFile('base.xlsx', arq)})
j = r.json()
t('prévia SVA: 2 a zerar (Exata), embutido só informação', r.status_code == 200 and j['aplicar'] == 2 and j['plano'] == 1 and j['anomes'] == '202610', j)
t('prévia avisa a verificação manual que será substituída', j['manuais_sobrescritas'] == 1)
t('prévia não grava nada', not q("SELECT 1 FROM cruzamento_importacoes"))
r = cg.post('/auditoria-d1/api/sva/previa', {'base': SimpleUploadedFile('ruim.xlsx', b'nao e xlsx')})
t('arquivo ruim → 400 com mensagem', r.status_code == 400 and 'xlsx' in r.json()['erro'])
r = jpost(cg, '/auditoria-d1/api/sva/aplicar', {'token': j['token']})
t('aplicar SVA', r.status_code == 200 and r.json()['aplicadas'] == 2, r.content[:300])
sv = {x['id_servico']: x for x in q("SELECT * FROM verificacao_vendas WHERE origem='CRUZAMENTO_SVA'")}
t('serviço SVA marcado (não o plano móvel da mesma venda)', set(sv) == {'SV1', 'SV2'})
t('marcação: Movimento inelegível · SVA NÃO ATIVADO, receita 0, Automação SVA',
  (sv['SV1']['correcao_vivogo'], sv['SV1']['tipo_penalidade'], sv['SV1']['receita_validada'], sv['SV1']['verificado_por'], sv['SV1']['cruzamento_anomes'])
  == ('MOVIMENTO INELEGÍVEL', 'SVA NÃO ATIVADO', 0, 'Automação SVA', '202610'))
t('verificação manual guardada em verificacao_anterior', json.loads(sv['SV2']['verificacao_anterior'])['status'] == 'CONFORME')
imp = q("SELECT * FROM cruzamento_importacoes")[0]
t('cruzamento_importacoes com usuário do portal e resultado', imp['usuario'] == 'Gestor Teste' and imp['aplicadas'] == 2
  and imp['meses'] == '202610' and len(json.loads(imp['resultado'])) >= 3)
t('log CRUZAMENTO_SVA', len(q("SELECT 1 FROM verificacao_vendas_log WHERE evento='CRUZAMENTO_SVA'")) == 2)
osv = {x['id_servico']: x for x in q("SELECT * FROM vendas_valores_originais WHERE id_servico IN ('SV1', 'SV2')")}
t('cruzamento captura os valores de antes da venda marcada', 'SV1' in osv and osv['SV1']['fonte'] == 'CRUZAMENTO_SVA'
  and osv['SV1']['receita'] is not None, osv)
t('cruzamento: receita_original da verificação = a capturada', sv['SV1']['receita_original'] == osv['SV1']['receita'], (sv['SV1']['receita_original'], osv.get('SV1')))
r = jpost(cg, '/auditoria-d1/api/sva/aplicar', {'token': j['token']})
t('token usado não aplica de novo', r.status_code == 404)
r = cg.get(f"/auditoria-d1/api/sva/importacoes/{imp['id']}/planilha")
t('planilha do resultado com as abas', r.status_code == 200 and openpyxl.load_workbook(io.BytesIO(r.content)).sheetnames[0] == 'Zeradas automaticamente')
# base nova sem o SPOTIFY: desfaz a marcação e volta a verificação manual
arq2 = base_sva([['202610', dt.datetime(2026, 10, 10), '0', '39053344705', '27981230001', 'JOAO VENDEDOR', 'NETFLIX PADRAO', 'NETFLIX', 'SVA AVULSO', 'LARANJEIRAS']])
j2 = cg.post('/auditoria-d1/api/sva/previa', {'base': SimpleUploadedFile('base2.xlsx', arq2)}).json()
t('prévia da base nova: 1 marcação seria desfeita', j2['revertidas'] == 1 and j2['ultima']['anomes'] == '202610')
jpost(cg, '/auditoria-d1/api/sva/aplicar', {'token': j2['token']})
v = q("SELECT * FROM verificacao_vendas WHERE id_servico='SV2'")[0]
t('base nova substitui: SV2 volta à verificação manual (CONFORME)', (v['status'], v['origem']) == ('CONFORME', 'MANUAL'))
t('log REVERTER', len(q("SELECT 1 FROM verificacao_vendas_log WHERE evento='REVERTER'")) == 1)
r = ca.get('/auditoria-d1/api/vendas?data=2026-10-10')
it = {i['id_servico']: i for i in r.json()['itens']}
t('esteira mostra a marcação automática', it['SV1']['verificacao']['origem'] == 'CRUZAMENTO_SVA')

print('== CRUZAMENTO FIXA ==')
DF = dt.date(2026, 10, 15)
venda('F1', '300', DF, servico='Alta Banda Larga', grupo='Alta', pilar='Fixa', plano='FIBRA 500', protocolo="'7001234567",
      cliente='RITA', cpf='52998224725', receita=100, valor=100)
venda('F1tv', '300', DF, servico='Alta TV', grupo='Alta', pilar='Fixa', plano='TV', protocolo="'7001234567",
      cliente='RITA', cpf='52998224725', receita=50, valor=50)
venda('F2', '301', DF, servico='Alta Banda Larga', grupo='Alta', pilar='Fixa', plano='FIBRA 300', protocolo='7009990000',
      cliente='TONI', cpf='11144477735', receita=80, valor=80)
venda('F3', '302', DF, servico='Alta Banda Larga', grupo='Alta', pilar='Fixa', plano='FIBRA 300', protocolo='7005550000',
      cliente='LIA', cpf='39053344705', receita=80, valor=80)
cache.clear()


def base_fixa(linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(['ANOMES', 'DATA_CRIAÇÃO', 'ETAPA INSTALACAO', 'STATUS INSTALACAO', 'MOTIVO', 'ORDEM', 'CPF', 'PRODUTO',
               'ADABAS', 'NOME VENDEDOR', 'VENDA COMISSIONADA', 'SERVICO'])
    for x in linhas:
        ws.append(x)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


arqf = base_fixa([
    ['202610', dt.datetime(2026, 10, 15), 'CANCELADA', 'CANCELADA', 'DESISTENCIA', 7001234567, '529.982.247-25', 'FIBRA', 'ESLA013-001', 'JOAO VENDEDOR', 'VENDA COMISSIONADA', 'FTTH'],
    ['202610', dt.datetime(2026, 10, 15), 'INSTALADA', 'INSTALADA', '', 7009990000, '111.444.777-35', 'FIBRA', 'ESLA013-001', 'JOAO VENDEDOR', 'VENDA COMISSIONADA', 'FTTH'],
])
r = cg.post('/auditoria-d1/api/fixa/previa', {'base': SimpleUploadedFile('analitico.xlsx', arqf)})
jf = r.json()
t('prévia Fixa', r.status_code == 200 and jf['meses'] == ['202610'], r.content[:400])
t('prévia: 1 pedido cancelado com vínculo Alta → zera só a banda larga', jf.get('aplicar_pedidos') == 1 and jf.get('aplicar_servicos') == 1)
t('prévia: pedido sem ORDEM na Vivo vira sugestão (venda inexistente?)', any(s['id_venda'] == '302' for s in jf.get('sugestoes_lista', [])))
t('prévia: instalada fica OK', jf.get('ok') == 1)
r = jpost(cg, '/auditoria-d1/api/fixa/aplicar', {'token': jf['token']})
t('aplicar Fixa', r.status_code == 200 and r.json()['aplicadas'] == 1, r.content[:300])
fx = {x['id_servico']: x for x in q("SELECT * FROM verificacao_vendas WHERE origem='CRUZAMENTO_FIXA'")}
t('F1 (FTTH) zerado com FIBRA CANCELADA; TV do combo intacta', set(fx) == {'F1'} and fx['F1']['tipo_penalidade'] == 'FIBRA CANCELADA'
  and fx['F1']['confianca'] == 'Fixa Alta' and fx['F1']['verificado_por'] == 'Automação Fixa')
sug = q("SELECT * FROM cruzamento_sugestoes WHERE origem='CRUZAMENTO_FIXA'")
t('sugestão gravada para o pedido não localizado', any(s['id_venda'] == '302' and s['correcao'] == 'VENDA INEXISTENTE' for s in sug))
it = {i['id_servico']: i for i in ca.get('/auditoria-d1/api/vendas?data=2026-10-15').json()['itens']}
t('sugestão vira alerta na esteira com o botão', any(a.get('sugere') == 'VENDA INEXISTENTE' and 'Cruzamento Fixa' in a['txt'] for a in it['F3']['alertas']))
# contestação procedente: a automação não remarca
jpost(ca, '/auditoria-d1/api/contestacoes', {'id_servico': 'F1', 'decisao': 'PROCEDENTE', 'solicitante': 'Gerente', 'motivo': 'instalou'})
jf2 = cg.post('/auditoria-d1/api/fixa/previa', {'base': SimpleUploadedFile('analitico.xlsx', arqf)}).json()
t('prévia avisa contestada mantida', jf2['contestadas_mantidas'] == 1)
jpost(cg, '/auditoria-d1/api/fixa/aplicar', {'token': jf2['token']})
t('venda contestada não é remarcada pela automação', q("SELECT status FROM verificacao_vendas WHERE id_servico='F1'")[0]['status'] == 'CONTESTADA')
t('lista de importações Fixa', cg.get('/auditoria-d1/api/fixa/importacoes').json()[0]['meses'] == '202610')

print('== BASE FIXA PELO EXPORT DO /FIBRAS (27/11/2026) ==')
from auditoria_d1 import cruzamento_fixa  # noqa: E402

CAB_FIBRAS = ['Nº Venda', 'CPF', 'Cliente', 'Endereço', 'Nº Acesso', 'Plano', 'Valor', 'PDV', 'Vendedor', 'Data da Venda',
              'Data de agendamento', 'Pilar', 'Serviço Técnico', 'Status', 'Status manual', 'Retorno Myrella',
              'Primeira sincronização', 'Última sincronização']


def base_fibras(linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Fibras'
    ws.append(CAB_FIBRAS)
    for x in linhas:
        ws.append(x)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def lf(venda_, cpf, data, status, manual='', agenda=None):
    return [venda_, cpf, 'CLIENTE', 'Rua X, 1, Bairro Y , CEP 29000-000 - Serra / ES', '27 99999-0000', 'Vivo Total 600 Mbps',
            100, 'LARANJEIRAS', 'JOAO VENDEDOR', data, agenda, 'Fixa', 'Alta Banda Larga', status, manual, None,
            '26/11/2026 08:43', '27/11/2026 08:20']


DN = dt.date(2026, 11, 20)
venda('N1', '400', DN, servico='Alta Banda Larga', grupo='Alta', pilar='Fixa', plano='FIBRA 600', cliente='ANA', cpf='52998224725', receita=100, valor=100)
venda('N1tv', '400', DN, servico='Alta TV', grupo='Alta', pilar='Fixa', plano='TV', cliente='ANA', cpf='52998224725', receita=40, valor=40)
venda('N2', '401', DN, servico='Alta Banda Larga', grupo='Alta', pilar='Fixa', plano='FIBRA 600', cliente='BETO', cpf='11144477735', receita=100, valor=100)
venda('N3', '402', DN, servico='Alta Banda Larga', grupo='Alta', pilar='Fixa', plano='FIBRA 600', cliente='CAIO', cpf='39053344705', receita=100, valor=100)
venda('N4', '403', DN, servico='Alta Banda Larga', grupo='Alta', pilar='Fixa', plano='FIBRA 600', cliente='DUDA', cpf='39053344705', receita=100, valor=100)
venda('N5', '404', DN, servico='Alta Banda Larga', grupo='Alta', pilar='Fixa', plano='FIBRA 600', cliente='EVA', cpf='11144477735', receita=100, valor=100)
cache.clear()
arqn = base_fibras([
    lf('400', '52998224725', '20/11/2026', 'Cancelado', 'Sim'),
    lf('401', '11144477735', '20/11/2026', 'Instalado'),
    lf('402', '39053344705', '20/11/2026', 'Agendado', agenda='28/11/2026'),
    lf('403', '52998224725', '20/11/2026', 'Cancelado'),          # CPF não confere com o da VivoGo → sugestão
    lf('999999', '11144477735', '20/11/2026', 'Cancelado'),        # não existe na VivoGo
    lf('400', '52998224725', '20/11/2026', 'Cancelado'),          # repetida: ignorada
])
bn = cruzamento_fixa.ler_base(arqn)
t('parser: export do /fibras reconhecido pelo cabeçalho', all(a['fonte'] == 'FIBRAS' for a in bn) and len(bn) == 5, bn[:1])
b0 = bn[0]
t('parser: Nº Venda, data, status, status manual e CPF mapeados',
  (b0['id_venda'], b0['data'], b0['situacao'], b0['manual'], b0['cpf'], b0['anomes'], b0['pdv'])
  == ('400', DN, 'CANCELADA', True, '52998224725', '202611', 'LARANJEIRAS'), b0)
t('parser: Agendado vira pendente com a data de agendamento', bn[2]['situacao'] == 'PENDENTE' and bn[2]['data_agenda'] == dt.date(2026, 11, 28))
t('parser: Analítico antigo continua reconhecido', cruzamento_fixa.ler_base(arqf)[0]['fonte'] == 'ANALITICO')
try:
    cruzamento_fixa.ler_base(base_sva([['202610']]))
    t('parser: planilha de outro modelo é recusada', False)
except ValueError as e:
    t('parser: planilha de outro modelo é recusada', '/fibras' in str(e), str(e))
ANEXO = pathlib.Path('/Users/teste/Downloads/fibras_cancelado_20261127_1136.xlsx')
if ANEXO.exists():
    ba = cruzamento_fixa.ler_base(ANEXO.read_bytes())
    t('parser: arquivo anexo (181 canceladas) lido inteiro', len(ba) == 181 and {a['situacao'] for a in ba} == {'CANCELADA'}
      and all(a['fonte'] == 'FIBRAS' for a in ba), len(ba))

r = cg.post('/auditoria-d1/api/fixa/previa', {'base': SimpleUploadedFile('fibras_cancelado.xlsx', arqn)})
jn = r.json()
t('prévia /fibras', r.status_code == 200 and jn['fonte'] == 'FIBRAS' and jn['meses'] == ['202611'], r.content[:400])
t('prévia /fibras: 1 cancelada a zerar (só a banda larga)', jn['aplicar_pedidos'] == 1 and jn['aplicar_servicos'] == 1
  and [x['id_venda'] for x in jn['aplicar_lista']] == ['400'], jn.get('aplicar_lista'))
t('prévia /fibras: CPF divergente vira sugestão', [x['id_venda'] for x in jn['sugestoes_lista']] == ['403'], jn.get('sugestoes_lista'))
t('prévia /fibras: instalada OK, agendada pendente, venda inexistente na VivoGo só informada',
  (jn['ok'], jn['pendentes'], jn['nao_lancadas'], jn['localizadas'], jn['alta']) == (1, 1, 1, 4, 4), jn)
t('prévia /fibras: venda da VivoGo fora da planilha (404) não entra', '404' not in json.dumps(jn))
r = jpost(cg, '/auditoria-d1/api/fixa/aplicar', {'token': jn['token']})
t('aplicar /fibras', r.status_code == 200 and r.json()['aplicadas'] == 1, r.content[:300])
fn = {x['id_servico']: x for x in q("SELECT * FROM verificacao_vendas WHERE origem='CRUZAMENTO_FIXA' AND cruzamento_anomes='202611'")}
t('N1 zerado com Movimento inelegível · FIBRA CANCELADA; TV do combo intacta', set(fn) == {'N1'}
  and (fn['N1']['correcao_vivogo'], fn['N1']['tipo_penalidade'], fn['N1']['receita_validada'], fn['N1']['confianca'])
  == ('MOVIMENTO INELEGÍVEL', 'FIBRA CANCELADA', 0, 'Fixa Alta'), fn)
t('observação da marcação cita o /fibras e o status manual', '/fibras: Cancelado (status definido à mão)' in fn['N1']['observacao'], fn['N1']['observacao'])
sn = q("SELECT * FROM cruzamento_sugestoes WHERE origem='CRUZAMENTO_FIXA' AND anomes='202611'")
t('sugestão do /fibras gravada com a correção', [(s['id_servico'], s['correcao']) for s in sn] == [('N4', 'MOVIMENTO INELEGÍVEL')]
  and sn[0]['servico_base'].startswith('/fibras Cancelado'), sn)
t('base de outubro (Analítico) não foi mexida', q("SELECT status FROM verificacao_vendas WHERE id_servico='F1'")[0]['status'] == 'CONTESTADA')

print('== BASE FIXA PUXADA DIRETO DO /FIBRAS (28/11/2026) ==')
from fibras.models import Fibra  # noqa: E402


def fibra(numero, status, data=DN, cpf='52998224725', manual=False, **kw):
    return Fibra.objects.create(numero_da_venda=numero, status=status, data_da_venda=data, cpf=cpf, pdv='LARANJEIRAS',
                                vendedor='JOAO VENDEDOR', plano='Vivo Total 600 Mbps', valor=Decimal('100'), pilar='Fixa',
                                servico_tecnico='Alta Banda Larga', status_manual=manual, **kw)


fibra('400', Fibra.STATUS_CANCELADO, manual=True, retorno_myrella='cliente desistiu')
fibra('401', Fibra.STATUS_INSTALADO, cpf='11144477735')           # não cancelada: fica de fora
fibra('403', Fibra.STATUS_CANCELADO)                              # CPF diferente do VivoGo → sugestão
fibra('405', Fibra.STATUS_CANCELADO, data=dt.date(2026, 10, 30))  # outro mês: fica de fora
bf = cruzamento_fixa.base_do_fibras(dt.date(2026, 11, 1), dt.date(2026, 11, 30))
t('base do /fibras: só as canceladas do mês', sorted(a['id_venda'] for a in bf) == ['400', '403'], bf)
t('base do /fibras: mesmo formato do export (fonte, situação, manual, retorno, anomes)',
  (bf[0]['fonte'], bf[0]['situacao'], bf[0]['manual'], bf[0]['status'], bf[0]['retorno'], bf[0]['anomes'], bf[0]['cpf'])
  == ('FIBRAS', 'CANCELADA', True, 'Cancelado', 'cliente desistiu', '202611', '52998224725'), bf[0])
_lido = {a['id_venda']: a for a in cruzamento_fixa.ler_base(base_fibras([lf('400', '52998224725', '20/11/2026', 'Cancelado', 'Sim')]))}['400']
t('base do /fibras tem as mesmas chaves que a planilha lida', set(bf[0]) >= set(_lido) - {'status_manual'}, set(_lido) - set(bf[0]))
r = cg.post('/auditoria-d1/api/fixa/previa', {'origem': 'fibras', 'mes': '2026-11'})
jp = r.json()
t('prévia sem arquivo, puxando do /fibras', r.status_code == 200 and jp['fonte'] == 'FIBRAS' and jp['arquivo'] == '/fibras — canceladas de 11/2026'
  and jp['linhas'] == 2, r.content[:300])
t('prévia do /fibras: 400 zera, 403 vira sugestão', [x['id_venda'] for x in jp['aplicar_lista']] == ['400']
  and [x['id_venda'] for x in jp['sugestoes_lista']] == ['403'], jp)
t('observação traz o retorno da Myrella', 'cliente desistiu' in jp['aplicar_lista'][0]['motivo'], jp['aplicar_lista'])
r = cg.post('/auditoria-d1/api/fixa/previa', {'origem': 'fibras', 'mes': '2026-09'})
t('mês sem cancelada → 404 com mensagem', r.status_code == 404 and '09/2026' in r.json()['erro'], r.content[:200])
t('AUDITOR não puxa do /fibras (403)', ca.post('/auditoria-d1/api/fixa/previa', {'origem': 'fibras', 'mes': '2026-11'}).status_code == 403)
r = jpost(cg, '/auditoria-d1/api/fixa/aplicar', {'token': jp['token']})
t('aplicar a base puxada do /fibras', r.status_code == 200 and r.json()['aplicadas'] == 1, r.content[:300])
imp = q("SELECT arquivo, linhas FROM cruzamento_importacoes WHERE origem='CRUZAMENTO_FIXA' ORDER BY id DESC")[0]
t('importação registrada com a origem /fibras', imp['arquivo'] == '/fibras — canceladas de 11/2026' and imp['linhas'] == 2, imp)
pg = cg.get('/auditoria-d1/').content.decode()
t('modal da Base Fixa tem o botão de puxar do /fibras', 'id="btnFixaPuxar"' in pg and 'Puxar canceladas do /fibras' in pg)
_js = (pathlib.Path(__file__).resolve().parent / 'static' / 'auditoria_d1' / 'esteira.js').read_text()
t('JS manda origem=fibras e o mês da esteira', 'fd.append("origem", "fibras")' in _js and 'fd.append("mes", S.mes)' in _js)

print('== VIVO GO: SITUAÇÃO DO SERVIÇO = CANCELADO NO EXCLUIR VENDA ==')
r = ca.get('/auditoria-d1/api/exportar?mes=2026-11')
rows = list(csv.reader(io.StringIO(r.content.decode('cp1252')), delimiter=';'))
pv = {x[rows[0].index('ID Serviço')]: dict(zip(rows[0], x)) for x in rows[1:]}
t('Exportar: fibra cancelada pela Base Fixa sai com Situação do serviço(**) = Cancelado',
  pv.get('N1', {}).get('Situação do serviço(**)') == 'Cancelado' and pv['N1']['Status BKO(*)(**)'] == 'Improcedente', pv.get('N1'))
t('Exportar: TV do combo e sugestão não entram', set(pv) == {'N1'}, set(pv))
L = _gerar(v_correcao='VENDA INEXISTENTE')
t('venda inexistente → Situação do serviço(**) = Cancelado', L['Situação do serviço(**)'] == 'Cancelado', L)
L = _gerar(v_correcao='MOVIMENTO INELEGÍVEL', v_penalidade='REALTA', protocolo_ged='123')
t('movimento inelegível → Situação do serviço(**) = Cancelado (mesmo com GED)', L['Situação do serviço(**)'] == 'Cancelado', L)
L = _gerar(v_correcao='VALORES INCORRETOS', v_receita_correta=49.9)
t('valores incorretos: Situação do serviço como estava (Não avaliado)', L['Situação do serviço(**)'] == 'Não avaliado', L)
L = _gerar(v_correcao='VALORES INCORRETOS', v_receita_correta=49.9, status_servico='Cancelado')
t('valores incorretos em venda já cancelada: continua Cancelado', L['Situação do serviço(**)'] == 'Cancelado', L)
L = _gerar(v_status='CONTESTADA', v_correcao='MOVIMENTO INELEGÍVEL', v_penalidade='FIBRA CANCELADA', status_servico='Cancelado')
t('contestação procedente de exclusão desfaz o Cancelado (Confirmado)', L['Situação do serviço(**)'] == 'Confirmado'
  and L['Status BKO(*)(**)'] == 'Procedente', L)

print('== WHATSAPP DAS LOJAS ==')
GrupoWhatsappLoja.objects.create(setor=loja, grupo='120363000000000001')
imp_sva = q("SELECT id FROM cruzamento_importacoes WHERE origem='CRUZAMENTO_SVA' ORDER BY id DESC")[0]['id']


class ThreadNaHora:
    def __init__(self, target, args=(), **k):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


whatsapp_lojas.PAUSA_LOJAS = 0
whatsapp_lojas.PAUSA_MSGS = 0
with mock.patch('core.evolution.enviar_texto', return_value=(True, 'ok')) as envio, \
        mock.patch.object(whatsapp_lojas.threading, 'Thread', ThreadNaHora):
    t('configuração nasce com o WhatsApp DESLIGADO', ConfiguracaoAuditoriaD1.get().whatsapp_ativo is False)
    lj = cg.get(f'/auditoria-d1/api/sva/lojas?importacao_id={imp_sva}').json()
    t('lojas a sinalizar casadas com o grupo da loja', lj['lojas'] == ['LARANJEIRAS'] and lj['ligado'] is False)
    r = jpost(cg, '/auditoria-d1/api/sva/whatsapp', {'importacao_id': imp_sva, 'teste': True})
    t('desligado: teste recusado', r.status_code == 400 and 'desligado' in r.json()['erro'])
    r = jpost(cg, '/auditoria-d1/api/sva/whatsapp', {'importacao_id': imp_sva, 'teste': False})
    t('desligado: disparo recusado', r.status_code == 400)
    t('desligado: enviar_texto NUNCA chamado', envio.call_count == 0 and not DisparoWhatsappD1.objects.exists())
    r = cg.post('/auditoria-d1/configuracao/', {'whatsapp_ativo': '1', 'grupo_teste': '120363999'})
    t('GESTOR não liga o WhatsApp', r.status_code == 302 and ConfiguracaoAuditoriaD1.get().whatsapp_ativo is False)
    r = cs.post('/auditoria-d1/configuracao/', {'whatsapp_ativo': '1', 'grupo_teste': ''})
    t('SUPERADMIN liga', ConfiguracaoAuditoriaD1.get().whatsapp_ativo is True)
    r = jpost(cg, '/auditoria-d1/api/sva/whatsapp', {'importacao_id': imp_sva, 'teste': True})
    t('teste sem grupo de teste configurado é recusado', r.status_code == 400 and 'grupo de teste' in r.json()['erro'] and envio.call_count == 0)
    cs.post('/auditoria-d1/configuracao/', {'whatsapp_ativo': '1', 'grupo_teste': '120363999'})
    r = jpost(cg, '/auditoria-d1/api/sva/whatsapp', {'importacao_id': imp_sva, 'teste': True})
    t('teste ligado: responde estado', r.status_code == 200, r.content[:300])
    t('teste vai só para o grupo de teste, com o aviso', envio.call_count == 1 and envio.call_args[0][0] == '120363999@g.us'
      and envio.call_args[0][1].startswith('[TESTE — iria para 120363000000000001@g.us]'))
    msg = envio.call_args[0][1]
    t('mesma mensagem do sistema antigo', '*LARANJEIRAS · SVA não ativado*' in msg and 'Outubro/2026' in msg and '*Nº:* 200' in msg)
    d = DisparoWhatsappD1.objects.get()
    t('disparo registrado (teste, enviado)', d.teste and d.enviado is True and d.loja == 'LARANJEIRAS')
    est = cg.get('/auditoria-d1/api/sva/whatsapp').json()
    t('andamento: concluído 1 de 1', est['rodando'] is False and est['enviadas'] == 1 and est['total'] == 1)
    cs.post('/auditoria-d1/configuracao/', {'grupo_teste': '120363999'})
    t('desligar de novo', ConfiguracaoAuditoriaD1.get().whatsapp_ativo is False)
    jpost(cg, '/auditoria-d1/api/sva/whatsapp', {'importacao_id': imp_sva, 'teste': False})
    t('desligado de novo: nada mais sai', envio.call_count == 1)

print('== PERMISSÕES ==')
PAGINAS = ['/auditoria-d1/', '/auditoria-d1/acessos/', '/auditoria-d1/configuracao/']
APIS_GET = ['/auditoria-d1/api/meta', '/auditoria-d1/api/dias?mes=2026-10', '/auditoria-d1/api/vendas?data=2026-10-05',
            '/auditoria-d1/api/historico/S1', '/auditoria-d1/api/exportar-planilha?mes=2026-10', '/auditoria-d1/api/exportar?mes=2026-10',
            '/auditoria-d1/api/sva/importacoes', f'/auditoria-d1/api/sva/importacoes/{imp_sva}/planilha',
            f'/auditoria-d1/api/sva/lojas?importacao_id={imp_sva}', '/auditoria-d1/api/sva/whatsapp',
            '/auditoria-d1/api/fixa/importacoes', f'/auditoria-d1/api/fixa/importacoes/{imp_sva}/planilha']
APIS_POST = ['/auditoria-d1/api/verificacoes', '/auditoria-d1/api/contestacoes', '/auditoria-d1/api/sva/previa',
             '/auditoria-d1/api/sva/aplicar', '/auditoria-d1/api/sva/whatsapp', '/auditoria-d1/api/sva/whatsapp/cancelar',
             '/auditoria-d1/api/fixa/previa', '/auditoria-d1/api/fixa/aplicar']
APIS_DELETE = ['/auditoria-d1/api/verificacoes/S1', '/auditoria-d1/api/contestacoes/S1']
antes = q('SELECT COUNT(*) n FROM verificacao_vendas_log')[0]['n']
t('sem liberação (até ADMIN): páginas redirecionam', all(cn.get(u).status_code == 302 for u in PAGINAS))
t('sem liberação: todas as APIs GET → 403', all(cn.get(u).status_code == 403 for u in APIS_GET), [u for u in APIS_GET if cn.get(u).status_code != 403])
t('sem liberação: todas as APIs POST → 403', all(jpost(cn, u, {}).status_code == 403 for u in APIS_POST))
t('sem liberação: DELETE → 403', all(cn.delete(u).status_code == 403 for u in APIS_DELETE))
t('sem login: API → 401 e página → login', Client().get('/auditoria-d1/api/meta').status_code == 401
  and Client().get('/auditoria-d1/').status_code == 302)
t('nada gravado pelas tentativas barradas', q('SELECT COUNT(*) n FROM verificacao_vendas_log')[0]['n'] == antes)
t('pode_ver: SUPERADMIN, consulta, auditor e gestor sim; sem liberação não',
  all(pode_ver(u) for u in (superadm, consulta, auditor, gestor)) and not pode_ver(semacesso))
pc = cc.get('/auditoria-d1/').content.decode()
t('CONSULTA vê a esteira, sem Exportar/Base SVA/Fixa/contestação', cc.get('/auditoria-d1/').status_code == 200
  and 'id="btnExportar"' not in pc and 'id="btnSva"' not in pc and 'id="modalContest"' not in pc and 'id="btnPlanilha"' in pc)
t('CONSULTA lê a API', cc.get('/auditoria-d1/api/vendas?data=2026-10-05').status_code == 200)
t('CONSULTA não grava (403)', jpost(cc, '/auditoria-d1/api/verificacoes', {'itens': [{'id_servico': 'S5', 'data_venda': '2026-10-05', 'status': 'CONFORME'}]}).status_code == 403)
t('CONSULTA não reabre nem contesta', cc.delete('/auditoria-d1/api/verificacoes/S2').status_code == 403
  and jpost(cc, '/auditoria-d1/api/contestacoes', {}).status_code == 403)
t('CONSULTA não exporta o CSV do VivoGo', cc.get('/auditoria-d1/api/exportar?mes=2026-10').status_code == 403)
pa = ca.get('/auditoria-d1/').content.decode()
t('AUDITOR vê Exportar e contestação, não as bases', 'id="btnExportar"' in pa and 'id="modalContest"' in pa and 'id="btnSva"' not in pa)
t('AUDITOR não usa cruzamentos nem WhatsApp', all(ca.get(u).status_code == 403 for u in ('/auditoria-d1/api/sva/importacoes', '/auditoria-d1/api/sva/whatsapp'))
  and jpost(ca, '/auditoria-d1/api/fixa/aplicar', {}).status_code == 403)
pg = cg.get('/auditoria-d1/').content.decode()
t('GESTOR vê Base SVA/Fixa', 'id="btnSva"' in pg and 'id="btnFixa"' in pg)
for c, quem in ((cc, 'CONSULTA'), (ca, 'AUDITOR'), (cg, 'GESTOR')):
    t(f'{quem}: /acessos/ e /configuracao/ barrados (302), sem as abas', c.get('/auditoria-d1/acessos/').status_code == 302
      and c.get('/auditoria-d1/configuracao/').status_code == 302 and 'auditoria-d1/acessos/' not in c.get('/auditoria-d1/').content.decode())
n_acessos = AcessoAuditoriaD1.objects.count()
r = cg.post('/auditoria-d1/acessos/', {'acao': 'adicionar', 'user': semacesso.pk, 'papel': 'GESTOR'})
t('GESTOR não libera ninguém pelo POST de /acessos/', r.status_code == 302 and AcessoAuditoriaD1.objects.count() == n_acessos)
r = cg.post('/auditoria-d1/acessos/', {'acao': 'papel', 'acesso': AcessoAuditoriaD1.objects.get(user=consulta).pk, 'papel': 'GESTOR'})
t('GESTOR não muda papel', AcessoAuditoriaD1.objects.get(user=consulta).papel == 'CONSULTA')
t('SUPERADMIN vê acessos e configuração', cs.get('/auditoria-d1/acessos/').status_code == 200 and cs.get('/auditoria-d1/configuracao/').status_code == 200)
r = cs.post('/auditoria-d1/acessos/', {'acao': 'adicionar', 'user': semacesso.pk, 'papel': 'AUDITOR'})
t('SUPERADMIN libera pessoa', AcessoAuditoriaD1.objects.get(user=semacesso).papel == 'AUDITOR')
cn2 = Client()
cn2.force_login(User.objects.get(pk=semacesso.pk))
t('liberado agora entra', cn2.get('/auditoria-d1/').status_code == 200)
cs.post('/auditoria-d1/acessos/', {'acao': 'remover', 'acesso': AcessoAuditoriaD1.objects.get(user=semacesso).pk})
cn3 = Client()
cn3.force_login(User.objects.get(pk=semacesso.pk))
t('removido volta a ser barrado', cn3.get('/auditoria-d1/').status_code == 302 and cn3.get('/auditoria-d1/api/meta').status_code == 403)
meta = cs.get('/auditoria-d1/api/meta').json()
t('meta: categorias, regras e o usuário do portal', meta['correcoes'][0] == 'VENDA INEXISTENTE' and meta['usuario'] == 'Super Teste'
  and meta['regras']['VALORES INCORRETOS']['campos'] == ['receita_correta'])

print('== PEDIDO DE 13/11: EXPORTAR, PLANO, FORMATO VIVOGO, QUEM CONTESTOU, BUSCA GERAL ==')
from auditoria_d1 import formato  # noqa: E402
from vendas.models import Plano  # noqa: E402

# 1. botão "Exportar"
pa = ca.get('/auditoria-d1/').content.decode()
t('botão de exportar se chama "Exportar" (não "Exportar mês")', '<span>Exportar</span>' in pa and 'Exportar mês' not in pa)
t('estáticos com ?v= novo', "esteira.js?v=8" in pa and "auditoria_d1.css?v=4" in pa)
t('busca geral no topo, com o atalho / indicado', 'id="buscaGeral"' in pa and '( / )' in pa and 'id="bgPainel"' in pa)
t('CONSULTA também tem a busca geral', 'id="buscaGeral"' in cc.get('/auditoria-d1/').content.decode())

# 3. formato do VivoGo
t('linha celular → "27 99999-1111"', formato.linha_vivogo('27999991111') == '27 99999-1111')
t('linha fixa → "27 3333-4444"', formato.linha_vivogo('(27) 3333-4444') == '27 3333-4444')
t('linha com +55 e com 0 da operadora', formato.linha_vivogo('+55 27 99999-1111') == '27 99999-1111'
  and formato.linha_vivogo('027999991111') == '27 99999-1111')
t('linha já formatada fica igual', formato.linha_vivogo('11 92628-7499') == '11 92628-7499')
t('valor estranho volta como veio', formato.linha_vivogo('S9 1') == 'S9 1' and formato.linha_vivogo(None) == '')
t('linha com letra (origem errada) volta como veio, sem inventar outro número',
  formato.linha_vivogo('S0 00007-1168') == 'S0 00007-1168' and formato.linha_vivogo('27 99377-191a') == '27 99377-191a'
  and formato.linha_vivogo('27 99963-12O7') == '27 99963-12O7')
t('CPF com letra volta como veio', formato.doc_vivogo('123.456.789-0X') == '123.456.789-0X')
t('CPF e CNPJ no formato do VivoGo', formato.doc_vivogo('52998224725') == '529.982.247-25'
  and formato.doc_vivogo('11222333000181') == '11.222.333/0001-81' and formato.doc_vivogo('529.982.247-25') == '529.982.247-25')
t('valor com vírgula decimal', formato.valor_vivogo(1234.5) == '1234,50' and formato.valor_vivogo(None) == '')
t('erro_linha: DDD inexistente', 'DDD 20' in (formato.erro_linha('20999991111') or ''))
t('erro_linha: celular sem o 9', 'começa com 9' in (formato.erro_linha('27899991111') or ''))
t('erro_linha: fixo começando com 9 (falta dígito)', 'Fixo' in (formato.erro_linha('2799999111') or ''))
t('erro_linha: 12 dígitos', 'DDD' in (formato.erro_linha('271121221212') or ''))
t('erro_linha: válidas passam', formato.erro_linha('27 99999-1111') is None and formato.erro_linha('2733334444') is None)
r = reg(status='DIVERGENTE', correcao='LINHA INCORRETA', linha_correta='+55 (27) 99999-1111')
t('registro grava só os dígitos da linha (sem +55)', r['linha_correta'] == '27999991111')
for ruim, motivo in (('20999991111', 'DDD inexistente'), ('27899991111', 'celular sem 9'), ('271121221212', '12 dígitos')):
    try:
        reg(status='DIVERGENTE', correcao='LINHA INCORRETA', linha_correta=ruim)
        t(f'servidor recusa linha inválida ({motivo})', False)
    except ValueError as e:
        t(f'servidor recusa linha inválida ({motivo})', 'Linha correta inválida' in str(e))
try:
    reg(status='DIVERGENTE', correcao='DIVERGÊNCIA CADASTRAL', documento_correto='529.982.247-24')
    t('servidor recusa CPF com dígito verificador errado', False)
except ValueError as e:
    t('servidor recusa CPF com dígito verificador errado', 'inválido' in str(e))
r = reg(status='DIVERGENTE', correcao='DIVERGÊNCIA CADASTRAL', documento_correto='11.222.333/0001-81')
t('CNPJ válido gravado só com dígitos', r['documento_correto'] == '11222333000181')
r = reg(status='DIVERGENTE', correcao='VALORES INCORRETOS', receita_correta='1.234,5')
t('receita digitada com máscara ("1.234,5") grava 1234.5', r['receita_correta'] == 1234.5)
r = jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [{'id_servico': 'S4', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE',
                                                             'correcao': 'LINHA INCORRETA', 'linha_correta': '27 1234-5678'}]})
t('API recusa linha inválida com 400 e mensagem', r.status_code == 400 and 'Linha correta inválida' in r.json()['erro'])

# Exportar (CSV) e planilha no formato do VivoGo — a origem do teste tem acesso/CPF só com dígitos
jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [
    {'id_servico': 'S7', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE', 'correcao': 'DIVERGÊNCIA CADASTRAL',
     'documento_correto': '111.444.777-35'}]})
r = ca.get('/auditoria-d1/api/exportar?mes=2026-10')
rows = list(csv.reader(io.StringIO(r.content.decode('cp1252')), delimiter=';'))
pv = {x[rows[0].index('ID Venda')]: dict(zip(rows[0], x)) for x in rows[1:]}
t('CSV: Nº Acesso no formato do VivoGo', pv['101']['Nº Acesso(*)'] == '27 99876-1234', pv.get('101', {}).get('Nº Acesso(*)'))
t('CSV: CPF/CNPJ no formato do VivoGo', pv['101']['CPF/CNPJ'] == '111.444.777-35')
t('CSV: valores com vírgula decimal', pv['101']['Valor Plano(**)'] == '59,90' and pv['101']['Valor Receita(**)'] == '30,00')
res = json.loads(unquote(r['X-Resumo']))
man = {m['id_venda']: m for m in res['manuais']}
t('ajuste manual: linha correta já formatada para digitar no VivoGo', man['102']['valor'] == '27 98888-7777')
t('ajuste manual: documento correto formatado', man['106']['valor'] == '111.444.777-35')
t('no MySQL a linha e o documento continuam só com dígitos',
  q("SELECT linha_correta FROM verificacao_vendas WHERE id_servico='S3'")[0]['linha_correta'] == '27988887777'
  and q("SELECT documento_correto FROM verificacao_vendas WHERE id_servico='S7'")[0]['documento_correto'] == '11144477735')
wb = openpyxl.load_workbook(io.BytesIO(cc.get('/auditoria-d1/api/exportar-planilha?mes=2026-10').content))
ws = wb['base']
cab = [c.value for c in ws[1]]
lin = {str(row[cab.index('Nº da Venda')].value): row for row in ws.iter_rows(min_row=2)}
t('planilha: Acesso como texto no formato do VivoGo', lin['101'][cab.index('Acesso')].value == '27 99876-1234')
t('planilha: CPF/CNPJ e DOCUMENTO formatados', lin['101'][cab.index('CPF/CNPJ')].value == '111.444.777-35'
  and lin['101'][cab.index('DOCUMENTO')].value == '111.444.777-35')
t('planilha: LINHA CORRETA e DOCUMENTO CORRETO formatados', lin['102'][cab.index('LINHA CORRETA')].value == '27 98888-7777'
  and lin['106'][cab.index('DOCUMENTO CORRETO')].value == '111.444.777-35')
cel = lin['101'][cab.index('Receita')]
t('planilha: receita continua número, com 2 casas', cel.value == 59.9 and cel.number_format == '#,##0.00')
venda('S0LETRA', '9901', dt.date(2026, 10, 5), acesso='S0 00007-1168', **{'Nº_portabilidade': '28 99933-542b'})
jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [
    {'id_servico': 'S0LETRA', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE', 'correcao': 'VALORES INCORRETOS',
     'receita_correta': '10,00'}]})
r = ca.get('/auditoria-d1/api/exportar?mes=2026-10')
rows = list(csv.reader(io.StringIO(r.content.decode('cp1252')), delimiter=';'))
pv = {x[rows[0].index('ID Venda')]: dict(zip(rows[0], x)) for x in rows[1:]}
t('CSV: Nº Acesso/Nº Portado com letra saem como vieram', pv.get('9901', {}).get('Nº Acesso(*)') == 'S0 00007-1168'
  and pv['9901'].get('Nº Portado') == '28 99933-542b', {k: v for k, v in pv.get('9901', {}).items() if 'Nº' in k})
wb = openpyxl.load_workbook(io.BytesIO(cc.get('/auditoria-d1/api/exportar-planilha?mes=2026-10').content))
cab = [c.value for c in wb['base'][1]]
lin = {str(row[cab.index('Nº da Venda')].value): row for row in wb['base'].iter_rows(min_row=2)}
t('planilha: Acesso com letra sai como veio', lin['9901'][cab.index('Acesso')].value == 'S0 00007-1168')
BANCO_FALSO.execute("DELETE FROM vendas_servicos WHERE `ID_do_serviço` = 'S0LETRA'")
BANCO_FALSO.execute("DELETE FROM verificacao_vendas WHERE id_servico = 'S0LETRA'")
BANCO_FALSO.execute("DELETE FROM verificacao_vendas_log WHERE id_servico = 'S0LETRA'")
cache.clear()
BANCO_FALSO.commit()

# 2. plano incorreto com os planos de /vendas/
Plano.objects.create(nome='Vivo Controle 15GB', segmentacao='CONTROLE', valor=Decimal('62.00'))
Plano.objects.create(nome='Vivo Pós Família 100GB', segmentacao='POS', valor=Decimal('199.99'))
Plano.objects.create(nome='Plano Antigo Desativado', segmentacao='POS', valor=Decimal('10.00'), ativo=False)
r = ca.get('/auditoria-d1/api/planos')
pl = r.json() if r.status_code == 200 else []
t('API de planos: os planos ATIVOS de Vendas, com segmentação e valor', r.status_code == 200
  and {p['nome'] for p in pl} == {'Vivo Controle 15GB', 'Vivo Pós Família 100GB'}
  and any(p['segmentacao'] == 'Controle' and p['valor'] == 62.0 for p in pl), pl)
t('API de planos: CONSULTA não usa (403); sem liberação 403', cc.get('/auditoria-d1/api/planos').status_code == 403
  and cn.get('/auditoria-d1/api/planos').status_code == 403)
r = jpost(ca, '/auditoria-d1/api/verificacoes', {'itens': [{'id_servico': 'S4', 'data_venda': '2026-10-05', 'status': 'DIVERGENTE',
                                                             'correcao': 'PLANO INCORRETO', 'plano_correto': 'Vivo Pós Família 100GB'}]})
t('plano escolhido grava o nome no mesmo campo plano_correto', r.status_code == 200
  and q("SELECT plano_correto FROM verificacao_vendas WHERE id_servico='S4'")[0]['plano_correto'] == 'Vivo Pós Família 100GB')
r = ca.get('/auditoria-d1/api/exportar?mes=2026-10')
t('Exportar: plano escolhido vai para os ajustes manuais com o nome',
  any(m['id_venda'] == '103' and m['valor'] == 'Vivo Pós Família 100GB' for m in json.loads(unquote(r['X-Resumo']))['manuais']))

# 4. quem contestou: usuários ativos do portal
glo = User.objects.create_user(username='zz.d1.jose', email='jose@exemplo-teste.local', password='S3nha!teste',
                               first_name='José', last_name='Glória Souza', sector=loja2)
User.objects.create_user(username='zz.d1.inativo', email='inativo@exemplo-teste.local', password='S3nha!teste',
                         first_name='José', last_name='Inativo', sector=loja, is_active=False)
cache.clear()
r = ca.get('/auditoria-d1/api/usuarios?q=jose gloria')
t('busca de usuário sem acento acha "José Glória Souza" com o setor', r.status_code == 200
  and r.json() == [{'nome': 'José Glória Souza', 'setor': 'Loja Glória'}], r.content[:300])
nomes = [u['nome'] for u in ca.get('/auditoria-d1/api/usuarios?q=jose').json()]
t('usuário inativo não aparece', 'José Inativo' not in nomes and 'José Glória Souza' in nomes)
t('busca também pelo setor (loja)', 'José Glória Souza' in [u['nome'] for u in ca.get('/auditoria-d1/api/usuarios?q=loja gloria').json()])
t('busca vazia devolve lista vazia', ca.get('/auditoria-d1/api/usuarios?q=').json() == [])
t('API de usuários: CONSULTA 403, sem liberação 403, sem login 401', cc.get('/auditoria-d1/api/usuarios?q=jo').status_code == 403
  and cn.get('/auditoria-d1/api/usuarios?q=jo').status_code == 403 and Client().get('/auditoria-d1/api/usuarios?q=jo').status_code == 401)
t('não expõe e-mail nem login', all(set(u) == {'nome', 'setor'} for u in ca.get('/auditoria-d1/api/usuarios?q=teste').json()))
r = jpost(ca, '/auditoria-d1/api/contestacoes', {'id_servico': 'S2', 'decisao': 'IMPROCEDENTE', 'solicitante': 'José Glória Souza', 'motivo': 'alegou'})
t('contestação grava o nome escolhido em contestacao_solicitante', r.status_code == 200
  and q("SELECT contestacao_solicitante FROM verificacao_vendas WHERE id_servico='S2'")[0]['contestacao_solicitante'] == 'José Glória Souza')
ca.delete('/auditoria-d1/api/contestacoes/S2')
pa = ca.get('/auditoria-d1/').content.decode()
t('modal de contestação com o combobox de usuários', 'id="contestSolicLista"' in pa and 'id="planoLista"' in pa)

# 5. busca geral
venda('B1', '5001', dt.date(2026, 3, 10), cliente='CLIENTE ANTIGO', cpf='39053344705', acesso='27981117777')   # 8 meses antes
venda('B2', '5002', dt.date(2025, 6, 10), cliente='CLIENTE MUITO ANTIGO', cpf='86288366757', acesso='27981118888')  # > 12 meses
venda('B3', '5003', dt.date(2025, 6, 11), cliente='VERIFICADA ANTIGA', cpf='86288366757', acesso='27981119999')
BANCO_FALSO.execute("INSERT INTO verificacao_vendas (id_servico, id_venda, data_venda, pdv, status) VALUES ('B3', '5003', '2025-06-11', 'LARANJEIRAS', 'CONFORME')")
BANCO_FALSO.commit()
SQL_EXECUTADO.clear()
with mock.patch.object(regras, 'hoje', return_value=dt.date(2026, 11, 13)):
    r = cc.get('/auditoria-d1/api/busca?q=100')
    j = r.json()
    t('busca por nº da venda (pendente) acha o serviço do dia, para CONSULTA', r.status_code == 200
      and [i['id_servico'] for i in j['itens']] == ['S1'] and j['itens'][0]['data_venda'] == '2026-10-05', r.content[:300])
    t('resultado traz data, cliente, serviço, plano, status e CPF formatado', j['itens'][0]['status'] == 'PENDENTE'
      and j['itens'][0]['cliente'] == 'MARIA DA SILVA' and j['itens'][0]['servico'] == 'Alta Controle'
      and j['itens'][0]['plano'] == 'VIVO CONTROLE 10GB' and j['itens'][0]['documento'] == '529.982.247-25')
    t('1ª etapa: últimos 3 meses (01/09 a 30/11)', (j['de'], j['ate'], j['fonte']) == ('2026-09-01', '2026-11-30', 'periodo'))
    j = cc.get('/auditoria-d1/api/busca?q=%23108').json()
    t('venda verificada é achada pela data gravada (fonte verificadas+periodo), com o status', j['fonte'] == 'verificadas+periodo'
      and [i['id_servico'] for i in j['itens']] == ['S9'] and j['itens'][0]['status'] == 'DIVERGENTE'
      and j['itens'][0]['correcao'] == 'VENDA INEXISTENTE')
    j = cc.get('/auditoria-d1/api/busca?q=5003').json()
    t('venda verificada com mais de 12 meses também é achada (e oferece ampliar)', [i['id_servico'] for i in j['itens']] == ['B3']
      and j['pode_ampliar'] and j['de'] == '2026-09-01')
    # o mesmo nº como venda verificada (antiga) e como serviço pendente de outra venda: os dois aparecem
    venda('5003', '5100', dt.date(2026, 11, 10), cliente='SERVICO 5003 PENDENTE', cpf='86288366757', acesso='27981110000')
    venda('5004', '5101', dt.date(2026, 5, 10), cliente='SERVICO 5004 PENDENTE', cpf='86288366757', acesso='27981110001')
    BANCO_FALSO.execute("INSERT INTO verificacao_vendas (id_servico, id_venda, data_venda, pdv, status) VALUES ('B4', '5004', '2025-06-12', 'LARANJEIRAS', 'CONFORME')")
    venda('B4', '5004', dt.date(2025, 6, 12), cliente='VENDA 5004 VERIFICADA', cpf='86288366757', acesso='27981110002')
    BANCO_FALSO.commit()
    j = cc.get('/auditoria-d1/api/busca?q=5003').json()
    t('nº de venda verificada que também é nº de serviço pendente: mostra os dois (pendente recente primeiro)',
      [i['id_servico'] for i in j['itens']] == ['5003', 'B3'] and j['fonte'] == 'verificadas+periodo', j['itens'])
    j = cc.get('/auditoria-d1/api/busca?q=5004').json()
    t('colisão fora dos 3 meses: não amplia sozinho, mas oferece', [i['id_servico'] for i in j['itens']] == ['B4']
      and j['pode_ampliar'] and j['ampliar_de'] == '2025-12-01')
    j = cc.get('/auditoria-d1/api/busca?q=5004&ampliar=1').json()
    t('ampliando: acha o serviço pendente nos 12 meses e mantém a verificada', [i['id_servico'] for i in j['itens']] == ['5004', 'B4']
      and not j['pode_ampliar'])
    j = cc.get('/auditoria-d1/api/busca?q=5001').json()
    t('nada nos 3 meses: amplia sozinho para 12 meses (sem reler os 3)', [i['id_servico'] for i in j['itens']] == ['B1']
      and j['de'] == '2025-12-01' and not j['pode_ampliar'])
    j = cc.get('/auditoria-d1/api/busca?q=5002').json()
    t('pendente com mais de 12 meses fica fora, com o período informado', j['itens'] == [] and j['de'] == '2025-12-01')
    j = cc.get('/auditoria-d1/api/busca?q=390.533.447-05').json()
    t('CPF com máscara: acha nos 3 meses e oferece ampliar', {'S5', 'S6'} <= {i['id_servico'] for i in j['itens']}
      and 'B1' not in {i['id_servico'] for i in j['itens']}
      and j['pode_ampliar'] and j['ampliar_de'] == '2025-12-01' and j['tipo'] == 'doc')
    j = cc.get('/auditoria-d1/api/busca?q=39053344705&ampliar=1').json()
    t('CPF só dígitos + ampliar: 12 meses, mais recente primeiro', [i['id_servico'] for i in j['itens']][-1] == 'B1'
      and {'S5', 'S6', 'B1'} <= {i['id_servico'] for i in j['itens']} and not j['pode_ampliar'])
    j = cc.get('/auditoria-d1/api/busca?q=107').json()
    t('busca respeita o escopo da esteira (Troca Fidelizada fica fora)', j['itens'] == [])
    with mock.patch.object(regras, 'LIMITE_BUSCA', 1):
        j = cc.get('/auditoria-d1/api/busca?q=390.533.447-05').json()
        t('acima do limite: corta e avisa (truncado)', len(j['itens']) == 1 and j['truncado'])
    r = cc.get('/auditoria-d1/api/busca?q=maria')
    t('texto que não é nº/CPF → 400 com orientação', r.status_code == 400 and 'CPF' in r.json()['erro'])
    t('poucos dígitos → 400', cc.get('/auditoria-d1/api/busca?q=12').status_code == 400)
    t('busca: sem liberação 403, sem login 401', cn.get('/auditoria-d1/api/busca?q=100').status_code == 403
      and Client().get('/auditoria-d1/api/busca?q=100').status_code == 401)
sql_busca = [x for x in SQL_EXECUTADO if 'FROM vendas_servicos' in x and '`Nome_do_cliente` AS cliente' in x]
t('toda busca na origem vai pelo período/data e pelas filiais e ordena só pela data (índice), nunca a tabela inteira',
  sql_busca and all('`data_da_venda`' in x and '`PDV` IN' in x and re.search(r'ORDER BY s\.`data_da_venda` DESC\s+LIMIT', x) for x in sql_busca))

# máscaras e validações do JS (funções puras; precisa do node)
import shutil  # noqa: E402
import subprocess  # noqa: E402
js = (pathlib.Path(__file__).resolve().parent / 'static' / 'auditoria_d1' / 'esteira.js').read_text()
t('atalho "/" vai para a busca geral', '$("#buscaGeral").focus()' in js)
if shutil.which('node'):
    trecho = js[js.index('  // ------------------------------------------------------------ formatação'):
                js.index('  const numBR = s =>')]
    prova = r'''
const numBR = s => { if (s == null || String(s).trim() === "") return null; const t = String(s).replace(/[R$\s]/g, ""); const n = Number(t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : t); return isNaN(n) ? NaN : n; };
''' + trecho + r'''
const r = {
  linha11: fmtLinha("27999824388"), linha10: fmtLinha("2733334444"), parcial: fmtLinha("279998"),
  colada: fmtLinha(normLinha("+55 (27) 99982-4388")), zero: fmtLinha(normLinha("027999824388")),
  cpf: fmtDoc("52998224725"), cnpj: fmtDoc("11222333000181"), cpfParcial: fmtDoc("5299822"),
  moeda: fmtMoeda("1234,5"), moedaZero: fmtMoeda(",5"), mil: fmtMoeda("1234567"),
  colaBR: colarMoeda("R$ 1.234,50"), colaPonto: colarMoeda("1234.50"), colaMil: colarMoeda("1.234"),
  eDDD: erroLinha("20 99999-1111"), e9: erroLinha("27 89999-1111"), eOk: erroLinha("27 99999-1111"),
  cpfOk: erroDoc("529.982.247-25"), cpfRuim: erroDoc("529.982.247-24"), cnpjOk: erroDoc("11.222.333/0001-81"),
  repetido: erroDoc("111.111.111-11"),
  valMil: valorMoeda("1.234"), valDec: valorMoeda("1.234,5"), valVazio: valorMoeda(""), valVirg: String(valorMoeda(",")),
  colaUS: colarMoeda("1,234.56"), colaUSmil: colarMoeda("1,234,567"), colaMilBR: colarMoeda("1.234.567,8"),
  foneLetra: fone("S0 00007-1168"), foneLetra2: fone("27 99377-191a"), docLetra: doc("123.456.789-0X"),
};
// campo falso: digitar tecla a tecla (beforeinput + input), apagar, colar e trocar o valor pelo programa
global.document = { activeElement: null };
function campo() {
  const ouv = {};
  const el = { value: "", selectionStart: 0, selectionEnd: 0, dataset: {},
    addEventListener: (t, f) => { (ouv[t] = ouv[t] || []).push(f); },
    dispatchEvent: ev => { (ouv[ev.type] || []).forEach(f => f(ev)); },
    setSelectionRange(a, b) { this.selectionStart = a; this.selectionEnd = b; } };
  el.disparar = (t, ev) => (ouv[t] || []).forEach(f => f(Object.assign({ type: t }, ev)));
  el.teclar = txt => { for (const ch of txt) {
    el.disparar("beforeinput", {});
    const p = el.selectionStart; el.value = el.value.slice(0, p) + ch + el.value.slice(el.selectionEnd);
    el.selectionStart = el.selectionEnd = p + 1;
    el.disparar("input", { inputType: "insertText", data: ch });
  } return el.value; };
  el.apagar = () => {
    el.disparar("beforeinput", {});
    const p = el.selectionStart; el.value = el.value.slice(0, p - 1) + el.value.slice(p);
    el.selectionStart = el.selectionEnd = p - 1;
    el.disparar("input", { inputType: "deleteContentBackward", data: null });
    return el.value;
  };
  el.colar = txt => { el.selectionStart = 0; el.selectionEnd = el.value.length;
    el.disparar("paste", { clipboardData: { getData: () => txt }, preventDefault() {} }); return el.value; };
  el.programa = v => { el.value = v; el.selectionStart = el.selectionEnd = v.length; };
  document.activeElement = el;
  return el;
}
global.Event = function (type) { this.type = type; };
const receita = () => { const el = campo(); mascarar(el, { limpar: limparMoeda, formatar: fmtMoeda, colar: colarMoeda, sig: /[\d,]/ }); return el; };
const linha = () => { const el = campo(); mascarar(el, { limpar: s => dig(s).slice(0, 11), formatar: fmtLinha, colar: normLinha, sig: /\d/ }); return el; };
const dig1 = t => receita().teclar(t);
r.dMilDec = dig1("1.234,5"); r.dMil = dig1("1.234"); r.dMilhoes = dig1("12.345.678,90"); r.dMilDec2 = dig1("1.234,50");
r.dDecPonto = dig1("12.5"); r.dDecPonto2 = dig1("99.90"); r.dSemPonto = dig1("1234,50");
r.dVirgula = dig1(",50"); r.dVirgula2 = dig1(",05"); r.dPonto = dig1(".50"); r.dPonto2 = dig1(".5"); r.dZero = dig1("0.500");
r.valMilDec = valorMoeda(r.dMilDec);
{ const el = receita(); r.cUS = el.colar("1,234.56"); r.vUS = valorMoeda(r.cUS); }
{ const el = linha(); el.teclar("2799876543"); el.programa("27 99876-5432");
  r.apagaFim = el.apagar();
  el.programa("27 99876-5432"); el.selectionStart = el.selectionEnd = 9; r.apagaTraco = el.apagar(); }
{ const el = receita(); el.programa("1.234,50"); el.selectionStart = el.selectionEnd = 2; r.apagaPonto = el.apagar(); }
{ const el = receita(); el.teclar("1.2"); el.programa("10,00"); r.progDepois = el.teclar("5"); }
console.log(JSON.stringify(r));
'''
    saida = subprocess.run(['node', '-e', prova], capture_output=True, text=True, timeout=30)
    try:
        m = json.loads(saida.stdout)
    except ValueError:
        m = {}
    t('JS: linha celular e fixa no formato do VivoGo', m.get('linha11') == '27 99982-4388' and m.get('linha10') == '27 3333-4444', saida.stderr[:300])
    t('JS: linha parcial enquanto digita', m.get('parcial') == '27 9998')
    t('JS: colar com +55 ou 0 da operadora', m.get('colada') == '27 99982-4388' and m.get('zero') == '27 99982-4388')
    t('JS: CPF/CNPJ formatados (e parcial)', m.get('cpf') == '529.982.247-25' and m.get('cnpj') == '11.222.333/0001-81'
      and m.get('cpfParcial') == '529.982.2')
    t('JS: receita pt-BR', m.get('moeda') == '1.234,5' and m.get('moedaZero') == '0,5' and m.get('mil') == '1.234.567')
    t('JS: colar receita formatada, com ponto decimal ou milhar', m.get('colaBR') == '1234,50' and m.get('colaPonto') == '1234,50'
      and m.get('colaMil') == '1234')
    t('JS: validação da linha (DDD, 9 do celular)', 'DDD 20' in (m.get('eDDD') or '') and 'começa com 9' in (m.get('e9') or '')
      and m.get('eOk') is None)
    t('JS: dígito verificador do CPF/CNPJ', m.get('cpfOk') is None and 'inválido' in (m.get('cpfRuim') or '')
      and m.get('cnpjOk') is None and m.get('repetido'))
    t('JS: valor da receita mascarada — ponto é milhar ("1.234" = 1234), vírgula é decimal',
      m.get('valMil') == 1234 and m.get('valDec') == 1234.5 and m.get('valVazio') is None and m.get('valVirg') == 'NaN')
    t('JS: digitar ponto de milhar não divide por mil ("1.234,5" → 1.234,5; "1.234" → 1.234; "12.345.678,90")',
      m.get('dMilDec') == '1.234,5' and m.get('dMil') == '1.234' and m.get('dMilhoes') == '12.345.678,90'
      and m.get('dMilDec2') == '1.234,50' and m.get('valMilDec') == 1234.5, m)
    t('JS: ponto como decimal ainda vale ("12.5" → 12,5; "99.90" → 99,90) e sem ponto segue igual',
      m.get('dDecPonto') == '12,5' and m.get('dDecPonto2') == '99,90' and m.get('dSemPonto') == '1.234,50')
    t('JS: começar pela vírgula ou pelo ponto não multiplica por 10 (",50" → 0,50)', m.get('dVirgula') == '0,50'
      and m.get('dVirgula2') == '0,05' and m.get('dPonto') == '0,50' and m.get('dPonto2') == '0,5' and m.get('dZero') == '0,50')
    t('JS: colar no formato americano "1,234.56" → 1.234,56', m.get('colaUS') == '1234,56' and m.get('cUS') == '1.234,56'
      and m.get('vUS') == 1234.56 and m.get('colaUSmil') == '1234567' and m.get('colaMilBR') == '1234567,8')
    t('JS: Backspace com valor posto pelo programa (venda aberta) apaga um dígito só',
      m.get('apagaFim') == '27 9987-6543', m.get('apagaFim'))  # 10 dígitos (um só apagado); antes saía '27 9987-654'
    t('JS: Backspace logo depois do traço/ponto do valor posto pelo programa apaga o dígito de antes',
      m.get('apagaTraco') == '27 9987-5432' and m.get('apagaPonto') == '234,50', [m.get('apagaTraco'), m.get('apagaPonto')])
    t('JS: valor posto pelo programa esquece a vírgula "do ponto" da venda anterior', m.get('progDepois') == '10,00',
      m.get('progDepois'))
    t('JS: nº de acesso/CPF com letra aparece como veio (não inventa outro número)', m.get('foneLetra') == 'S0 00007-1168'
      and m.get('foneLetra2') == '27 99377-191a' and m.get('docLetra') == '123.456.789-0X')
    t('JS: o payload da receita sai sem ponto de milhar', 'receita_correta: limparMoeda($("#recCorreta").value)' in js)
else:
    print('  (node ausente: pulando as provas das máscaras do JS)')

print('== MYSQL FORA DO AR ==')
salvo = d1mysql.conectar


def fora(*a, **k):
    raise d1mysql.D1Indisponivel('caiu')


d1mysql.conectar = fora
cache.clear()
r = ca.get('/auditoria-d1/api/vendas?data=2026-10-05')
t('banco fora: 503 com mensagem, sem 500', r.status_code == 503 and 'banco' in r.json()['erro'])
t('banco fora: a página da esteira ainda abre', ca.get('/auditoria-d1/').status_code == 200)
d1mysql.conectar = salvo
t('nenhum DDL rodou no "MySQL"', not any(re.search(r'\b(CREATE|ALTER|DROP)\b', s, re.I) for s in SQL_EXECUTADO))

print('== TEMPLATES ==')
pasta = pathlib.Path(__file__).resolve().parent / 'templates' / 'auditoria_d1'
multilinha = []
for arq_t in sorted(pasta.glob('*.html')):
    texto = arq_t.read_text()
    for m in re.finditer(r'\{#(.*?)#\}', texto, re.S):
        if '\n' in m.group(1):
            multilinha.append(arq_t.name)
    if texto.count('{#') != texto.count('#}'):
        multilinha.append(arq_t.name + ' (desparelhado)')
t('nenhum {# #} em várias linhas', not multilinha, multilinha)
paginas = [cs.get(u).content.decode() for u in PAGINAS]
t('nenhum comentário vazando na tela', all('{#' not in p and '#}' not in p and '{% comment' not in p for p in paginas))

print('== DADOS DA VENDA: DOCUMENTO SEM PONTUAÇÃO E COPIAR (14/11/2026) ==')
_js = (pathlib.Path(__file__).resolve().parent / 'static' / 'auditoria_d1' / 'esteira.js').read_text(encoding='utf-8')
t('card "Documento sem pontuação" com os dígitos do documento', '["Documento sem pontuação", dig(it.documento) || "—", dig(it.documento)]' in _js)
t('cada card dos dados da venda tem o botão de copiar (menos os vazios)', 'class="copiar" data-copiar="${esc(alvo)}"' in _js
  and 'txt === "—" ? "" : txt' in _js)
t('tela: receita de antes riscada com "antes da auditoria · VivoGo hoje"', 'antes da auditoria ${brl(antes)} · VivoGo hoje ${brl(it.receita)}' in _js
  and '<s>${brl(antes)}</s>' in _js)
t('esteira.js e o CSS com versão nova', "esteira.js' %}?v=8" in (pathlib.Path(__file__).resolve().parent / 'templates' / 'auditoria_d1' / 'esteira.html').read_text()
  and "auditoria_d1.css' %}?v=4" in (pathlib.Path(__file__).resolve().parent / 'templates' / 'auditoria_d1' / '_base.html').read_text())

print('== PRODUTIVIDADE (14/12/2026) ==')
URL_P = '/auditoria-d1/api/produtividade'


def salvou(servico, quem, quando, evento='SALVAR', venda_=None, status='CONFORME', na_tabela=True):
    BANCO_FALSO.execute('INSERT INTO verificacao_vendas_log (id_servico, evento, dados, usuario, em) VALUES (?,?,?,?,?)',
                        (servico, evento, json.dumps({'id_venda': venda_ or servico}), quem, quando))
    if na_tabela:
        BANCO_FALSO.execute('INSERT OR IGNORE INTO verificacao_vendas (id_servico, id_venda, status) VALUES (?,?,?)',
                            (servico, venda_ or servico, status))


for i, (s_, v_, h_, st_) in enumerate([('P1', 'VP1', '09:00', 'CONFORME'), ('P2', 'VP1', '09:01', 'DIVERGENTE'), ('P3', 'VP3', '09:20', 'CONFORME'),
                                       ('P1', 'VP1', '09:25', 'CONFORME'), ('P4', 'VP4', '14:00', 'CONFORME')]):
    salvou(s_, 'ANA AUDITORA', f'2027-03-01 {h_}:00', venda_=v_, status=st_)
salvou('P5', 'ANA AUDITORA', '2027-03-01 23:59:30', venda_='VP5', na_tabela=False)        # reaberta: venda só no histórico
salvou('P6', 'ANA AUDITORA', '2027-03-02 00:00:10', venda_='VP5')
salvou('P7', 'BIA AUDITORA', '2027-03-02 10:00:00')
salvou('P7', 'BIA AUDITORA', '2027-03-02 10:05:00', 'REABRIR')
salvou('P8', 'CAIO GESTOR', '2027-03-02 10:05:00', 'CRUZAMENTO_SVA')
salvou('P9', 'Planilha 01–08/11', '2027-03-02 10:05:00')
salvou('P9', 'Semear valores originais', '2027-03-02 10:05:00', 'ORIGINAL')
salvou('P9', 'ANA AUDITORA', '2027-03-03 00:00:00')                                          # fora do período
BANCO_FALSO.commit()
j = cs.get(URL_P + '?de=2027-03-01&ate=2027-03-02').json()
pp = {u['usuario']: u for u in j['usuarios']}
t('só quem auditou aparece', sorted(pp) == ['ANA AUDITORA', 'BIA AUDITORA'] and j['nomes'] == sorted(pp), j['nomes'])
an = pp['ANA AUDITORA']
t('venda conta uma vez por dia, serviço a serviço à parte', an['vendas'] == 5 and an['servicos'] == 6 and an['dias'] == 2, an)
t('divergência e reabertura', an['divergencias'] == 1 and pp['BIA AUDITORA']['reaberturas'] == 1)
t('tempo auditando ignora a parada longa (25 min)', an['minutos'] == 25, an['minutos'])
t('ritmo só com 10 minutos ou mais', an['ritmo'] == 12.0 and pp['BIA AUDITORA']['ritmo'] is None, an['ritmo'])
t('melhor dia e média', an['melhor'] == {'data': '2027-03-01', 'vendas': 4} and an['media_dia'] == 2.5)
t('horas: venda cai na hora da primeira gravação', j['horas'][9] == 2 and j['horas'][14] == 1 and j['horas'][23] == 1
  and j['horas'][0] == 1 and j['horas'][10] == 1)
t('tudo soma igual', sum(j['horas']) == sum(d['vendas'] for d in j['dias']) == sum(d['vendas'] for d in j['detalhe'])
  == sum(u['vendas'] for u in j['usuarios']) == j['total']['vendas'] == 6)
t('o dia traz primeira, última e hora mais forte', [(d['primeiro'], d['ultimo'], d['pico'], d['pico_vendas']) for d in j['detalhe']
                                                    if d['usuario'] == 'ANA AUDITORA' and d['data'] == '2027-03-01'] == [('09:00', '23:59', 9, 2)])
t('o cruzamento aparece à parte, fora da conta', j['automaticos'] == [{'nome': 'Cruzamento SVA', 'servicos': 1}], j['automaticos'])
j = cs.get(URL_P, {'de': '2027-03-01', 'ate': '2027-03-02', 'usuario': 'BIA AUDITORA'}).json()
t('filtro por pessoa, com a lista inteira no seletor', j['total']['vendas'] == 1 and len(j['usuarios']) == 1 and len(j['nomes']) == 2)
j = cs.get(URL_P + '?de=2027-03-05&ate=2027-03-06').json()
t('período sem auditoria: vazio, sem erro', j['total']['vendas'] == 0 and j['usuarios'] == [] and len(j['dias']) == 2)
t('datas erradas: 400 com mensagem', all(cs.get(URL_P + x).status_code == 400 for x in (
    '?de=abc', '?de=2027-03-05&ate=2027-03-01', '?de=2025-01-01&ate=2027-01-01')))
for nome_, c_ in (('consulta', consulta), ('auditor', auditor), ('gestor', gestor), ('sem acesso', semacesso)):
    cl_ = Client()
    cl_.force_login(c_)
    t(f'{nome_}: 403 na rota de dados e não entra na página', cl_.get(URL_P).status_code == 403
      and cl_.get('/auditoria-d1/produtividade/').status_code in (302, 403)
      and 'auditoria-d1/produtividade' not in cl_.get('/auditoria-d1/', follow=True).content.decode())
t('sem login não responde', Client().get(URL_P).status_code in (302, 401, 403))
h = cs.get('/auditoria-d1/produtividade/').content.decode()
t('página do SUPERADMIN, com a aba', 'id="pdApp"' in h and 'Produtividade</a>' in h and URL_P in h and '{#' not in h)
d1mysql.conectar = fora
t('banco fora: 503 com mensagem', cs.get(URL_P).status_code == 503)
d1mysql.conectar = salvo

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
