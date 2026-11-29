"""Aviso de "estoque atualizado" no grupo do WhatsApp a cada carga nova do SAP.

Rodar: venv/bin/python teste_sap_aviso_estoque.py

Banco SQLite descartável e cache LocMem; a última carga do MySQL e o envio da
Evolution são dublês — nada toca o SAP nem o WhatsApp.
"""
import os
import pathlib
import sys
import tempfile
from datetime import datetime
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-aviso-estoque-'))
(PASTA / 'zz_aviso_estoque_settings.py').write_text(f"""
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
DEBUG = False
EVOLUTION_API_URL = 'http://evolution.invalido'
EVOLUTION_API_KEY = 'x'
EVOLUTION_INSTANCE = 'x'
BASE_URL = 'https://portal.exemplo'
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-aviso-estoque'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-aviso-estoque-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_aviso_estoque_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test.utils import override_settings
from django.utils import timezone

call_command('migrate', run_syncdb=True, verbosity=0)

from auditoria_sap import aviso_estoque, estoque
from auditoria_sap.models import AvisoCargaEstoque
from core import evolution

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


GRUPO = '5527997784149-1559515095@g.us'
cargas = {'par': ('', '')}
enviados = []
resposta = [(True, '{"key": {"id": "falso"}}')]


def envio_falso(numero, texto, timeout=10):
    enviados.append((numero, texto))
    return resposta[0]


def momento(texto):
    return timezone.make_aware(datetime.strptime(texto, '%Y%m%d_%H%M%S'))


def carga(stamp, com_iq09=True):
    cargas['par'] = ((f'iq09_{stamp}' if com_iq09 else 'iq09_20261128_100205'), f'mb52_{stamp}')


rodar = aviso_estoque.verificar
with mock.patch.object(estoque, 'ultimas_cargas', lambda: cargas['par']), \
        mock.patch.object(evolution, 'enviar_texto', envio_falso):

    print('== PONTO DE PARTIDA ==')
    t('sem carga no SAP, nada', rodar(momento('20261128_120000')) is None and not AvisoCargaEstoque.objects.exists())
    carga('20261128_100205')
    t('primeira conferência não avisa a carga que já estava lá', rodar(momento('20261128_120000')) is None
      and not enviados)
    base = AvisoCargaEstoque.objects.get()
    t('mas guarda como ponto de partida', base.carga == '20261128_100205' and base.enviado is None
      and 'já estava' in base.detalhe.lower(), base.detalhe)
    t('a mesma carga de novo: nada', rodar(momento('20261128_130000')) is None and not enviados)

    print('== CARGA NOVA ==')
    carga('20261128_163615')
    t('carga com menos de 5 min: espera', rodar(momento('20261128_163900')) is None and not enviados)
    aviso = rodar(momento('20261128_164200'))
    t('com 5 min e a IQ09 da mesma carga: avisa', aviso is not None and aviso.enviado is True, aviso)
    t('uma mensagem, no grupo "Quem lidera, resolve."', len(enviados) == 1 and enviados[0][0] == GRUPO, enviados)
    texto = enviados[0][1] if enviados else ''
    t('com o horário da carga e o link do estoque',
      'Estoque atualizado' in texto and '28/11 às 16:36' in texto
      and 'https://portal.exemplo/sap/estoque/' in texto, texto)
    t('fica registrada como enviada', AvisoCargaEstoque.objects.get(carga='20261128_163615').enviado is True)
    t('conferir de novo não repete', rodar(momento('20261128_170000')) is None and len(enviados) == 1)

    print('== IQ09 ATRASADA ==')
    carga('20261128_180000', com_iq09=False)
    t('só a MB52 chegou: espera a IQ09', rodar(momento('20261128_181000')) is None and len(enviados) == 1)
    carga('20261128_180000', com_iq09=True)
    t('a IQ09 chegou: avisa', rodar(momento('20261128_181200')) is not None and len(enviados) == 2)
    carga('20261128_190000', com_iq09=False)
    t('IQ09 não veio em 30 min: avisa assim mesmo', rodar(momento('20261128_193100')) is not None
      and len(enviados) == 3)

    print('== FALHA NO ENVIO ==')
    resposta[0] = (False, 'O WhatsApp da instância "x" está desconectado (HTTP 400)')
    carga('20261128_200000')
    aviso = rodar(momento('20261128_201000'))
    t('falhou: registra o motivo', aviso is not None and aviso.enviado is False and 'desconectado' in aviso.detalhe)
    t('não tenta de novo antes de 5 min', rodar(momento('20261128_201200')) is None and len(enviados) == 4)
    aviso = rodar(momento('20261128_201600'))
    t('depois de 5 min, tenta de novo', aviso is not None and aviso.tentativas == 2 and len(enviados) == 5)
    rodar(momento('20261128_202200'))
    t('para na terceira', rodar(momento('20261128_203000')) is None and len(enviados) == 6
      and AvisoCargaEstoque.objects.get(carga='20261128_200000').tentativas == 3)
    resposta[0] = (True, '{}')

    print('== DISPUTA ENTRE WORKERS ==')
    carga('20261128_210000')
    original = AvisoCargaEstoque.objects.create

    def outro_worker_ganhou(**campos):
        if campos.get('carga') == '20261128_210000' and campos.get('texto'):
            original(carga='20261128_210000', texto='outro', tentativas=1, tentado_em=timezone.now())
        return original(**campos)

    with mock.patch.object(AvisoCargaEstoque.objects, 'create', side_effect=outro_worker_ganhou):
        t('quem não grava a linha não manda', rodar(momento('20261128_211000')) is None and len(enviados) == 6)

    print('== DESLIGAR E TROCAR O GRUPO ==')
    carga('20261128_220000')
    with override_settings(SAP_AVISO_ESTOQUE_GRUPO=''):
        t('SAP_AVISO_ESTOQUE_GRUPO vazio desliga', aviso_estoque.grupo() == ''
          and rodar(momento('20261128_221000')) is None and len(enviados) == 6)
    with override_settings(SAP_AVISO_ESTOQUE_GRUPO='120363000000000001'):
        t('outro grupo pelo .env, com @g.us', aviso_estoque.grupo() == '120363000000000001@g.us')
        rodar(momento('20261128_221000'))
        t('e a mensagem vai para ele', enviados[-1][0] == '120363000000000001@g.us', enviados[-1:])
    t('sem configuração, o grupo é o "Quem lidera, resolve."', aviso_estoque.grupo() == GRUPO)

print('== GATILHO ==')
with mock.patch('threading.Thread') as thread:
    aviso_estoque._ultima_checagem = None
    t('em processo de teste o middleware não abre a conferência',
      aviso_estoque.disparar_se_preciso() is False and not thread.called)
with mock.patch.object(sys, 'argv', ['manage.py', 'runserver']), mock.patch('threading.Thread') as thread:
    aviso_estoque._ultima_checagem = None
    t('fora de teste, abre numa thread', aviso_estoque.disparar_se_preciso() is True and thread.called)
    t('e só de 2 em 2 min por processo', aviso_estoque.disparar_se_preciso() is False and thread.call_count == 1)
from auditoria_sap import middleware
t('o middleware da leitura do SAP chama o aviso', middleware.disparar_se_preciso is aviso_estoque.disparar_se_preciso)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
