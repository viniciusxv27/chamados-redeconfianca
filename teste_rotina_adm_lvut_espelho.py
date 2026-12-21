"""Espelho das contagens LVUT no banco do sistema de auditoria (rede_confianca_auditoria, 21/12/2026).

Pedido: "quero que todas as contagens, seja contada tambem em ... rede_confianca_auditoria na estrutura do
banco que esta la, sem alterar nada que ja foi feito naquele banco, somente sincronizar as leituras la".

Cobre:
- começar cria a auditoria lá (draft, loja e tipo como lá) com o esperado do SAP, uma linha por unidade;
- cada bip vai para AuditoriaBips (na lista = encontrado 1; fora = 0); desfazer tira; unidade sem serial conta;
- finalizar põe a auditoria como finalizada e grava o resultado (faltando = Pendente, fora = Extra);
- resolver no Centro de Recuperação vira a justificativa;
- rodar de novo não duplica; o que já estava lá (outras auditorias) não muda;
- banco fora do ar não atrapalha a contagem e a rodada diária completa depois;
- loja com grafia diferente lá (Carapicuíba); sem o espelho ligado, nada roda.

Banco do portal e banco da auditoria são sqlite descartáveis; nada sai para a rede.
"""
import importlib
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-lvut-espelho-'))
(PASTA / 'zz_lvesp_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-lvesp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-lvesp-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_lvesp_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
os.environ['RC_TESTE_ESPELHO_AUDITORIA'] = '1'   # liga o espelho só neste teste

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
import json

import sqlite3

from django.contrib.auth import get_user_model
from django.utils import timezone

from rotina_adm import espelho_auditoria as esp, lvut
from rotina_adm.models import ContagemLVUT, DivergenciaLVUT, LeituraLVUT
from users.models import Sector

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


# ── O banco da auditoria (as quatro tabelas como estão lá) ─────────────────
LA = sqlite3.connect(':memory:', check_same_thread=False)
LA.executescript("""
CREATE TABLE `Auditorias` (id char(36) PRIMARY KEY, loja varchar(100) NOT NULL, tipo_auditoria varchar(100) NOT NULL,
  status varchar(20) NOT NULL DEFAULT 'draft', total_produtos int NOT NULL DEFAULT 0, classe_filtro varchar(100),
  criado_em datetime, atualizado_em datetime);
CREATE TABLE `AuditoriaProdutos` (id INTEGER PRIMARY KEY AUTOINCREMENT, auditoria_id char(36) NOT NULL,
  codigo varchar(100) NOT NULL, codigo_material varchar(50), nome varchar(255), quantidade int NOT NULL DEFAULT 1,
  classe varchar(100), deposito varchar(50), status_sistema varchar(50), imei_inicial varchar(100), imei_final varchar(100));
CREATE TABLE `AuditoriaBips` (id INTEGER PRIMARY KEY AUTOINCREMENT, auditoria_id char(36) NOT NULL,
  codigo varchar(100) NOT NULL, codigo_original varchar(100), nome varchar(255), encontrado int NOT NULL DEFAULT 0,
  quantidade int NOT NULL DEFAULT 1, classe varchar(100), imei_info varchar(255), tipo_bip varchar(20),
  imei_inicial_bip varchar(100), imei_final_bip varchar(100), criado_em datetime);
CREATE TABLE `AuditoriaResultados` (id INTEGER PRIMARY KEY AUTOINCREMENT, auditoria_id char(36) NOT NULL,
  relatorio_json text, discrepancias_json text, criado_em datetime);
INSERT INTO `Auditorias` VALUES ('aaaaaaaa-0000-0000-0000-000000000001', 'ICONHA', 'Todos', 'finalizada', 2, NULL,
  '2026-12-19 17:06:55', '2026-12-21 14:46:56');
INSERT INTO `AuditoriaProdutos` (auditoria_id, codigo, nome) VALUES ('aaaaaaaa-0000-0000-0000-000000000001', 'P1', 'X');
INSERT INTO `AuditoriaBips` (auditoria_id, codigo, encontrado) VALUES ('aaaaaaaa-0000-0000-0000-000000000001', 'P1', 1);
INSERT INTO `AuditoriaResultados` (auditoria_id, relatorio_json) VALUES ('aaaaaaaa-0000-0000-0000-000000000001', '{}');
""")


class Cur:
    def __init__(self):
        self.c = LA.cursor()

    def execute(self, sql, args=()):
        return self.c.execute(sql.replace('%s', '?'), [str(a) if hasattr(a, 'isoformat') else a for a in args])

    def executemany(self, sql, linhas):
        return self.c.executemany(sql.replace('%s', '?'),
                                  [[str(a) if hasattr(a, 'isoformat') else a for a in l] for l in linhas])

    def fetchone(self):
        return self.c.fetchone()

    def fetchall(self):
        return self.c.fetchall()


class Con:
    def cursor(self):
        return Cur()

    def commit(self):
        LA.commit()

    def rollback(self):
        LA.rollback()

    def close(self):
        pass


fora_do_ar = [False]


def conectar():
    if fora_do_ar[0]:
        raise OSError('banco da auditoria fora do ar')
    return Con()


mock.patch.object(esp, '_conectar', conectar).start()
mock.patch.object(esp, '_travar', lambda cur, nome: True).start()
mock.patch.object(esp, '_soltar', lambda cur, nome: None).start()


def q(sql, *a):
    return LA.execute(sql, a).fetchall()


def antes_iconha():
    return (q("SELECT * FROM Auditorias WHERE loja='ICONHA'"), q("SELECT * FROM AuditoriaProdutos WHERE auditoria_id LIKE 'aaaa%'"),
            q("SELECT * FROM AuditoriaBips WHERE auditoria_id LIKE 'aaaa%'"),
            q("SELECT * FROM AuditoriaResultados WHERE auditoria_id LIKE 'aaaa%'"))


ICONHA = antes_iconha()
User = get_user_model()
user = User.objects.create_user(username='zz.adm', password='x', first_name='Fulana')
loja = Sector.objects.create(name='Loja Anchieta')
ESPERADO = [{'t': 's', 'c': '350000000000011', 'm': '000000000022020001', 'n': 'CELULAR A'},
            {'t': 's', 'c': '350000000000029', 'm': '000000000022020001', 'n': 'CELULAR A'},
            {'t': 's', 'c': '350000000000037', 'm': '000000000022020002', 'n': 'CELULAR B'},
            {'t': 'q', 'c': '22020003', 'm': '22020003', 'n': 'CAPA SEM SERIAL', 'q': 2}]
mock.patch.object(lvut, 'ler_lvut', lambda centro: ([], [], 'mb52_20261221_0800', 'iq09_20261221_0800')).start()
mock.patch.object(lvut, 'montar_lista', lambda *a, **k: ({'SMARTPHONES': ESPERADO}, {})).start()
mock.patch.object(lvut, '_foto', lambda: None).start()

print('== 1 · começar cria a auditoria lá ==')
c, erro = lvut.iniciar(loja, 'SMARTPHONES', user)
aid = esp.id_da_auditoria(c.pk)
aud = q('SELECT loja, tipo_auditoria, status, total_produtos, classe_filtro FROM Auditorias WHERE id=?', aid)
t('auditoria em rascunho, loja e tipo como lá', aud == [('ANCHIETA', 'Smartphone', 'draft', 5, None)], aud)
prods = q('SELECT codigo, codigo_material, quantidade, classe, deposito, status_sistema, imei_inicial FROM AuditoriaProdutos '
          'WHERE auditoria_id=? ORDER BY id', aid)
t('esperado do SAP, uma linha por unidade (5)', len(prods) == 5 and all(p[2] == 1 for p in prods), prods)
t('com serial: código = serial, imei_inicial preenchido', prods[0][:1] == ('350000000000011',) and prods[0][6] == '350000000000011'
  and prods[0][3:6] == ('Smartphone', 'LVUT', 'DEPS'), prods[0])
t('sem serial: código do material, sem imei', [p[0] for p in prods[3:]] == ['22020003', '22020003'] and prods[3][6] == '', prods[3:])

print('== 2 · bips ==')
lvut.bipar(c, '350000000000011', user)
lvut.bipar(c, '22020003', user)
r = lvut.bipar(c, '999999999999', user)                    # fora da lista
bips = q('SELECT codigo, codigo_original, nome, encontrado, classe, tipo_bip FROM AuditoriaBips WHERE auditoria_id=? ORDER BY id', aid)
t('três bips lá', len(bips) == 3, bips)
t('bip da lista: encontrado 1, classe', bips[0] == ('350000000000011', '350000000000011', 'CELULAR A', 1, 'Smartphone', 'simples'), bips[0])
t('unidade sem serial pelo material', bips[1][0] == '22020003' and bips[1][3] == 1, bips[1])
t('fora da lista: encontrado 0, sem classe, nome N/A', bips[2] == ('999999999999', '999999999999', 'N/A', 0, '', 'simples'), bips[2])
lvut.desfazer(c, r['leitura']['id'])
t('desfazer tira o bip lá', q('SELECT COUNT(*) FROM AuditoriaBips WHERE auditoria_id=? AND encontrado=0', aid) == [(0,)])
lvut.bipar(c, '22020003', user)
lvut.bipar(c, '22020003', user)                            # 3ª unidade: SAP tem 2 → sobra
lvut.bipar(c, '777777', user)                              # fora da lista
t('2 unidades do material + 1 sobra dele', q("SELECT encontrado, COUNT(*) FROM AuditoriaBips WHERE auditoria_id=? AND codigo='22020003' "
                                             "GROUP BY encontrado ORDER BY encontrado", aid) == [(0, 1), (1, 2)],
  q('SELECT codigo, encontrado FROM AuditoriaBips WHERE auditoria_id=?', aid))

print('== 3 · de novo não duplica; o resto lá não muda ==')
n_antes = q('SELECT COUNT(*) FROM AuditoriaBips')
res = esp.sincronizar(c.pk)
t('segunda rodada não põe nem tira nada', res['bips_postos'] == 0 and res['bips_tirados'] == 0 and res['produtos'] == 0, res)
t('mesma quantidade de bips', q('SELECT COUNT(*) FROM AuditoriaBips') == n_antes)
t('auditoria que já estava lá intacta', antes_iconha() == ICONHA)

print('== 4 · banco fora do ar não atrapalha ==')
fora_do_ar[0] = True
r = lvut.bipar(c, '350000000000029', user)
t('o bip conta aqui mesmo com o banco fora', r['resultado'] == 'contado', r)
fora_do_ar[0] = False
t('lá ainda não chegou', q("SELECT COUNT(*) FROM AuditoriaBips WHERE codigo='350000000000029'") == [(0,)])

print('== 5 · finalizar ==')
resultado, erro = lvut.finalizar(c.pk, user)
t('auditoria finalizada lá', q('SELECT status FROM Auditorias WHERE id=?', aid) == [('finalizada',)])
t('o bip que não tinha ido foi junto', q("SELECT COUNT(*) FROM AuditoriaBips WHERE codigo='350000000000029'") == [(1,)])
linha = q('SELECT relatorio_json, discrepancias_json FROM AuditoriaResultados WHERE auditoria_id=?', aid)
rel = json.loads(linha[0][0]) if linha else {}
dis = json.loads(linha[0][1]) if linha else []
t('um resultado', len(linha) == 1, linha)
t('relatório no formato de lá', rel.get('loja') == 'ANCHIETA' and rel.get('quantidade_esperada') == 5
  and rel.get('quantidade_encontrada') == 4 and rel.get('produtos_faltantes') == 1 and rel.get('produtos_extras') == 2
  and rel.get('percentual_auditoria') == 80.0 and rel.get('status') == 'com_discrepancias', rel)
pend = [d for d in dis if d['tipo'] == 'Pendente']
extra = [d for d in dis if d['tipo'] == 'Extra (Não encontrado)']
t('faltando = Pendente "Produto não encontrado"', [(d['codigo'], d['justificativa']) for d in pend]
  == [('350000000000037', 'Produto não encontrado')], pend)
t('fora da lista = Extra', sorted(d['codigo'] for d in extra) == ['22020003', '777777'], extra)
t('chaves da discrepância como lá', set(dis[0]) == {'codigo', 'nome', 'tipo', 'quantidade_esperada', 'quantidade_encontrada',
                                                   'justificativa', 'protocolo_ztroca', 'numero_chamado', 'rpar', 'descricao'})

print('== 6 · resolução vira justificativa ==')
div = DivergenciaLVUT.objects.get(contagem=resultado, tipo=DivergenciaLVUT.FALTA)
lvut.resolver(div, DivergenciaLVUT.VENDIDO, 'Vendido no dia 20 e não baixado.', user)
dis = json.loads(q('SELECT discrepancias_json FROM AuditoriaResultados WHERE auditoria_id=?', aid)[0][0])
pend = [d for d in dis if d['tipo'] == 'Pendente'][0]
t('justificativa e descrição', pend['justificativa'] == 'Vendido ou baixado' and 'Vendido no dia 20' in pend['descricao'], pend)
t('continua um resultado só', q('SELECT COUNT(*) FROM AuditoriaResultados WHERE auditoria_id=?', aid) == [(1,)])
t('o que já estava lá segue intacto', antes_iconha() == ICONHA)

print('== 7 · rodada diária pega o que falhou ==')
loja2 = Sector.objects.create(name='Loja Carapicuíba')
fora_do_ar[0] = True
c2, _ = lvut.iniciar(loja2, 'SMARTPHONES', user)
lvut.bipar(c2, '350000000000011', user)
fora_do_ar[0] = False
aid2 = esp.id_da_auditoria(c2.pk)
t('sem banco, nada lá', q('SELECT COUNT(*) FROM Auditorias WHERE id=?', aid2) == [(0,)])
r = esp.tarefa_diaria()
t('a rodada diária espelha', q('SELECT loja, status FROM Auditorias WHERE id=?', aid2) == [('CARAPICUÍBA', 'draft')]
  and q('SELECT COUNT(*) FROM AuditoriaBips WHERE auditoria_id=?', aid2) == [(1,)], r)

print('== 8 · desligado nos outros testes ==')
os.environ['RC_TESTE_ESPELHO_AUDITORIA'] = '0'
n = q('SELECT COUNT(*) FROM AuditoriaBips')
lvut.bipar(c2, '350000000000029', user)
t('sem o espelho ligado, nada vai', q('SELECT COUNT(*) FROM AuditoriaBips') == n)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
