"""/cartoes/api/gasto/ (robô dos cartões no WhatsApp): não pede mais a informação que falta (21/12/2026).

Pedido: "em /cartoes/ * Deve parar de vir mensagem pedindo informação que esteja faltando".

Cobre:
- nota completa: lança e abre o chamado, sem mensagem (como antes);
- comprovante sem valor, sem parcelas ou sem CNPJ: lança na hora com o que leu, sem mensagem e sem rascunho;
  o chamado diz o que não foi identificado (valor a conferir, lançado à vista, CNPJ não identificado);
- texto solto sem comprovante e sem valor ("oi"): não lança nada e não responde;
- texto com valor ("R$ 50 posto"): lança;
- rascunho antigo ainda aberto: a resposta completa o que der e lança, sem pedir o resto; "cancelar" segue valendo.

Banco sqlite descartável; WhatsApp, IA, download da foto e chamado são dublês.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-cart-semp-'))
(PASTA / 'zz_cartsp_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-csp'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-cart-semp-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_cartsp_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.storage import InMemoryStorage
from django.test.utils import override_settings

from cartoes import views as cv
from cartoes.models import Cartao, Gasto, RascunhoGasto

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


TOKEN = 'token-de-teste-cartoes'
TELEFONE = '(00) 90000-0404'
CNPJ = '11.222.333/0001-81'
JPEG = b'\xff\xd8\xff\xe0' + b'0' * 64
COMPLETA = {'valor': '128,90', 'estabelecimento': 'ZZ Posto', 'documento': CNPJ, 'parcelas': 1,
            'parcelas_identificadas': True, 'categoria': 'Combustível', 'data': '2026-12-10',
            'descricao': 'ZZ abastecimento', 'tentativas': 1, 'anexo': 'imagem'}
enviados, chamados = [], []


def envio_falso(numero, texto, **kw):
    enviados.append((numero, texto))
    return True, '{}'


class ChamadoFalso:
    def __init__(self, pk):
        self.id = self.pk = pk


def abrir_falso(cartao, gasto, ator):
    chamados.append(gasto)
    return ChamadoFalso(90000 + len(chamados))


dono = User.objects.create_user(username='zz.cart', email='zz.cart@exemplo-teste.local', password='x',
                                first_name='Zz', last_name='Cartao', phone=TELEFONE)
cartao = Cartao.objects.create(first4='4111', last4='0404', responsavel=dono, validade_mes=12, validade_ano=2030,
                               bandeira='VISA')
c = Client()
memoria = InMemoryStorage()
ia_da_vez = [COMPLETA]


def mandar(texto='', foto=False, **extra):
    corpo = {'telefone': TELEFONE, 'descricao': texto}
    if foto:
        corpo['foto_url'] = 'https://mmg.exemplo/nota.jpg'
    corpo.update(extra)
    r = c.post('/cartoes/api/gasto/', data=json.dumps(corpo), content_type='application/json',
               HTTP_AUTHORIZATION=f'Bearer {TOKEN}')
    return r.status_code, (r.json() if r.status_code < 500 else {})


with override_settings(CARTOES_API_TOKEN=TOKEN), \
        mock.patch.object(cv, 'enviar_texto', side_effect=envio_falso), \
        mock.patch.object(cv, 'analyze_expense', side_effect=lambda **kw: dict(ia_da_vez[0])), \
        mock.patch.object(cv, '_baixar_comprovante', return_value=(JPEG, 'image/jpeg')), \
        mock.patch.object(cv, 'abrir_chamado_do_gasto', side_effect=abrir_falso), \
        mock.patch.object(Gasto._meta.get_field('foto'), 'storage', memoria), \
        mock.patch.object(RascunhoGasto._meta.get_field('comprovante'), 'storage', memoria):

    print('== 1 · nota completa ==')
    st, j = mandar(foto=True)
    g = Gasto.objects.order_by('-id').first()
    t('lança e abre o chamado', st == 200 and j.get('success') and g and g.valor == Decimal('128.90'), j)
    t('sem mensagem no WhatsApp', enviados == [], enviados)

    print('== 2 · comprovante sem valor ==')
    ia_da_vez[0] = dict(COMPLETA, valor='', faltou=['valor'])
    antes = Gasto.objects.count()
    st, j = mandar(foto=True)
    g = Gasto.objects.order_by('-id').first()
    t('lança na hora mesmo sem valor', st == 200 and j.get('success') and Gasto.objects.count() == antes + 1, j)
    t('nenhuma mensagem pedindo o valor', enviados == [], enviados)
    t('nenhum rascunho aguardando', not RascunhoGasto.objects.filter(status='ABERTO').exists())
    t('valor fica zerado e marcado como não identificado', g.valor == Decimal('0')
      and 'valor' in (g.ia_dados or {}).get('nao_identificado', []), (g.valor, g.ia_dados))
    texto = cv.descricao_do_chamado(cartao, g)
    t('o chamado diz que o valor não foi identificado', 'Valor: não identificado' in texto, texto)
    t('a resposta para o n8n também diz', 'valor' in (j.get('nao_identificado') or []), j)

    print('== 3 · comprovante sem parcelas e sem CNPJ ==')
    ia_da_vez[0] = dict(COMPLETA, documento='', parcelas=1, parcelas_identificadas=False)
    st, j = mandar(foto=True)
    g = Gasto.objects.order_by('-id').first()
    t('lança à vista, sem CNPJ', j.get('success') and g.parcelas == 1 and g.documento_estabelecimento == '', j)
    t('nenhuma mensagem', enviados == [], enviados)
    texto = cv.descricao_do_chamado(cartao, g)
    t('o chamado diz que as parcelas não foram identificadas', 'Parcelas: não identificadas' in texto, texto)
    t('e que o CNPJ não foi identificado', 'não identificado no comprovante' in texto, texto)

    print('== 4 · texto solto ==')
    ia_da_vez[0] = {'error': 'sem IA'}
    antes = Gasto.objects.count()
    st, j = mandar('oi, bom dia')
    t('"oi" sem comprovante e sem valor não lança', st == 200 and Gasto.objects.count() == antes and j.get('ignorado'), j)
    t('e não responde nada', enviados == [], enviados)
    st, j = mandar('R$ 50,00 posto da esquina')
    g = Gasto.objects.order_by('-id').first()
    t('texto com valor lança', j.get('success') and g.valor == Decimal('50.00'), j)
    t('sem mensagem', enviados == [], enviados)

    print('== 5 · rascunho antigo ainda aberto ==')
    ia_da_vez[0] = COMPLETA
    r = RascunhoGasto.objects.create(user=dono, cartao=cartao, telefone=TELEFONE,
                                     dados={'valor': '', 'parcelas': 1, 'documento': '', 'sem_documento': False,
                                            'estabelecimento': 'ZZ Loja', 'categoria': '', 'data': '2026-12-20',
                                            'descricao': 'ZZ compra', 'origem': 'MANUAL', 'itens': [], 'ia': {}})
    antes = Gasto.objects.count()
    st, j = mandar('R$ 77,10')
    r.refresh_from_db()
    g = Gasto.objects.order_by('-id').first()
    t('a resposta lança com o que tem (sem CNPJ)', j.get('success') and Gasto.objects.count() == antes + 1
      and g.valor == Decimal('77.10') and r.status == 'CONCLUIDO', j)
    t('sem pedir o CNPJ', enviados == [], enviados)
    r2 = RascunhoGasto.objects.create(user=dono, cartao=cartao, telefone=TELEFONE, dados={'valor': '', 'parcelas': None})
    st, j = mandar('cancelar')
    r2.refresh_from_db()
    t('"cancelar" segue descartando', r2.status == 'CANCELADO', r2.status)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
