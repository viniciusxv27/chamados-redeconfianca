"""Alerta de estoque baixo de uniformes (02/12/2026): regra em uniformes/alerta.py e popup em /uniformes/. Banco descartável.

"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: o schema sai direto dos models (`--run-syncdb`),
# nada toca o Postgres compartilhado nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-uniformes-alerta-'))
(PASTA / 'zz_unialerta_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-iacomp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-iacomp-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_unialerta_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import csv as _csv
import io
import pathlib as _pl
import re

import openpyxl
import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.utils import timezone

from users.models import Sector
from uniformes import importacao, servicos
from uniformes.models import AcessoUniformes, ItemUniforme, MovimentoUniforme as M
from uniformes.servicos import ErroEstoque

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

from fractions import Fraction  # noqa: E402

from uniformes import alerta  # noqa: E402

print('regra dos níveis (1/3 crítico, 1/2 baixo)')
t('frações num lugar só', alerta.FRACAO_CRITICO == Fraction(1, 3) and alerta.FRACAO_BAIXO == Fraction(1, 2))
casos = [((3, 9), alerta.CRITICO), ((4, 9), alerta.BAIXO), ((5, 9), None), ((0, 9), alerta.CRITICO),
         ((0, 0), alerta.CRITICO), ((2, 0), None), ((1, 2), alerta.BAIXO), ((1, 3), alerta.CRITICO),
         ((10, 12), None), ((6, 12), alerta.BAIXO), ((4, 12), alerta.CRITICO), ((5, 12), alerta.BAIXO)]
for (atual, ref), esperado in casos:
    t(f'nivel({atual}, {ref}) = {esperado}', alerta.nivel(atual, ref) == esperado, alerta.nivel(atual, ref))

print('modelo e público saem da descrição')
t('"CN Masculino"', alerta.separar_descricao('CN Masculino') == ('CN', 'Masculino', ''))
t('"GER Feminino"', alerta.separar_descricao('ger feminino') == ('GER', 'Feminino', ''))
t('"Polo azul" sem modelo/público', alerta.separar_descricao('Polo azul') == ('', '', 'Polo azul'))
t('tamanhos em ordem', sorted(['GG', '40', 'P', 'M', 'EG', '38'], key=alerta.chave_tamanho) == ['P', 'M', 'GG', 'EG', '38', '40'])

loja = Sector.objects.create(name='Loja ZZ Alerta')
chefe = User.objects.create_user(username='zzua.chefe', email='zzua.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Che', hierarchy='SUPERADMIN', is_superuser=True)
gestora = User.objects.create_user(username='zzua.gestora', email='zzua.gestora@exemplo-teste.local', password='S3nha!teste',
                                   first_name='Ges', hierarchy='PADRAO')
comum = User.objects.create_user(username='zzua.comum', email='zzua.comum@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Com', hierarchy='PADRAO', sector=loja)
AcessoUniformes.objects.create(user=gestora, liberado_por=chefe)
cs, cg, cc = Client(), Client(), Client()
cs.force_login(chefe); cg.force_login(gestora); cc.force_login(comum)

print('sem nada baixo, sem popup')
cheia, _ = servicos.criar_item(tipo='Camisa', tamanho='M', descricao='CN Masculino', por=chefe)
servicos.registrar_entrada(item_id=cheia.id, quantidade=9, por=chefe)
t('estoque cheio não alerta', alerta.alertas_de_estoque() == [])
html = cs.get('/uniformes/').content.decode()
t('popup não vai para a tela', 'un-alerta-estoque' not in html and 'data-alerta-abrir' not in html)

print('referência = maior estoque (novas + usadas) que o item já teve')
servicos.registrar_entrada(item_id=cheia.id, quantidade=3, por=chefe, condicao=M.USADO)   # pico 12
servicos.registrar_retirada(linhas=[(cheia.id, 7)], colaborador=comum, por=chefe)            # 2 novas + 3 usadas = 5
t('pico refeito do livro', alerta.picos_de_estoque()[cheia.id] == 12, alerta.picos_de_estoque())
al = alerta.alertas_de_estoque()
t('5 de 12 é baixo', len(al) == 1 and al[0].nivel == alerta.BAIXO and al[0].atual == 5 and al[0].referencia == 12,
  [(a.nivel, a.atual, a.referencia) for a in al])
servicos.registrar_retirada(linhas=[(cheia.id, 1, M.USADO)], colaborador=comum, por=chefe)  # 4 de 12
al = alerta.alertas_de_estoque()
t('4 de 12 (1/3) é crítico', al and al[0].nivel == alerta.CRITICO and al[0].atual == 4, [(a.nivel, a.atual) for a in al])

calca, _ = servicos.criar_item(tipo='Calça', tamanho='40', descricao='GER Feminino', por=chefe)   # nunca teve peça
jaqueta, _ = servicos.criar_item(tipo='Jaqueta', tamanho='G', descricao='CN Feminino', por=chefe)
servicos.registrar_entrada(item_id=jaqueta.id, quantidade=10, por=chefe)
servicos.registrar_retirada(linhas=[(jaqueta.id, 5)], colaborador=comum, por=chefe)            # 5 de 10: baixo
inativo, _ = servicos.criar_item(tipo='Colete', tamanho='P', descricao='CN Masculino', por=chefe)
inativo.ativo = False
inativo.save(update_fields=['ativo'])
al = alerta.alertas_de_estoque()
t('item zerado que nunca teve peça é crítico', any(a.item == calca and a.critico and a.referencia == 0 for a in al))
t('item inativo fica de fora', all(a.item != inativo for a in al))
t('críticos primeiro', [a.nivel for a in al] == [alerta.CRITICO, alerta.CRITICO, alerta.BAIXO], [a.nivel for a in al])
j = next(a for a in al if a.item == jaqueta)
t('campos do alerta: peça, modelo, público, tamanho, atual',
  (j.peca, j.modelo, j.publico, j.tamanho, j.atual) == ('Jaqueta', 'CN', 'Feminino', 'G', 5))
r = alerta.resumo_de_alertas(al)
t('resumo conta críticos e baixos', (r['total'], r['criticos'], r['baixos']) == (3, 2, 1), r)

print('popup em /uniformes/')
html = cg.get('/uniformes/').content.decode()
pop = re.search(r'<div id="un-alerta-estoque".*?</ul>', html, re.S)
t('gestora vê o popup', pop is not None)
pop = pop.group(0) if pop else ''
t('popup traz as 3 peças', pop.count('data-nivel=') == 3, pop.count('data-nivel='))
for txt in ('Jaqueta', 'Calça', 'Camisa', '>CN<', '>GER<', '>Feminino<', '>Masculino<', 'Tam. G', 'Tam. 40', 'Tam. M',
            'de 10', 'de 12', 'sem estoque', 'Crítico', 'Baixo'):
    t(f'popup mostra {txt!r}', txt in pop)
t('pode fechar (X, Entendi)', html.count('data-alerta-fechar') >= 2)
t('não trava a tela: fechar tira pointer-events (classe esta-fechando)', "classList.add('esta-fechando')" in html)
t('botão para reabrir na tela', 'data-alerta-abrir' in html and '2 críticos · 1 baixo' in html)
t('SUPERADMIN também vê', 'un-alerta-estoque' in cs.get('/uniformes/').content.decode())
t('colaborador comum: 404', cc.get('/uniformes/').status_code == 404)
t('popup só na tela do estoque', 'un-alerta-estoque' not in cg.get('/uniformes/historico/').content.decode())
t('nenhum comentário de template vaza', '{% comment' not in html and '{#' not in html)

print(f'\n{ok} OK, {fail} falha(s)')
