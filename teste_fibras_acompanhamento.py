"""/fibras/acompanhamento/: canceladas e pendentes do mês anterior e do atual, cruzadas com o mês vigente (18/12/2026). Banco descartável."""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fac-'))
(PASTA / 'zz_fac_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fac'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fac-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fac_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, timedelta  # noqa: E402


ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


from datetime import datetime  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from fibras import acompanhamento as ac  # noqa: E402
from fibras.models import AcessoFibras, AcompanhamentoFibra as A, ContatoRecuperacao, Fibra, FibraStatusHistory  # noqa: E402
from fibras.permissoes import pode  # noqa: E402

User = get_user_model()
HOJE = date(2026, 12, 18)
sa = User.objects.create_user(username='zz.sa', email='zz.sa@exemplo-teste.local', password='x', hierarchy='SUPERADMIN')
gestor = User.objects.create_user(username='zz.gestor', email='zz.g@exemplo-teste.local', password='x', hierarchy='PADRAO')
cn = User.objects.create_user(username='zz.cn', email='zz.cn@exemplo-teste.local', password='x', hierarchy='PADRAO')
AcessoFibras.objects.create(user=gestor, permissoes=['acompanhamento.gerir'])
AcessoFibras.objects.create(user=cn, permissoes=['modulo.ver', 'rede.ver'])

n = [0]


def venda(dia, status, cpf='111', pdv='LOJA A', cliente='Cliente'):
    n[0] += 1
    return Fibra.objects.create(numero_da_venda=f'V{n[0]}', cpf=cpf, status=status, data_da_venda=dia, pdv=pdv,
                                cliente=cliente, vendedor='Fulano')


def hist(f, ant, novo, quando):
    h = FibraStatusHistory.objects.create(fibra=f, status_anterior=ant, status_novo=novo)
    FibraStatusHistory.objects.filter(pk=h.pk).update(alterado_em=timezone.make_aware(quando))


print('== 1 · quem entra ==')
# novembro: o status do fim do mês vem do histórico
nov_canc = venda(date(2026, 11, 10), Fibra.STATUS_CANCELADO, cpf='100')          # cancelada e segue
nov_pend_inst = venda(date(2026, 11, 12), Fibra.STATUS_INSTALADO, cpf='200')     # pendente em 30/11, instalou em dez
hist(nov_pend_inst, 'agendado', 'pendente_agendamento', datetime(2026, 11, 20, 10))
hist(nov_pend_inst, 'pendente_agendamento', 'instalado', datetime(2026, 12, 5, 10))
nov_inst_nov = venda(date(2026, 11, 3), Fibra.STATUS_INSTALADO, cpf='300')       # instalada ainda em nov: fora
hist(nov_inst_nov, 'agendado', 'instalado', datetime(2026, 11, 25, 10))
nov_canc_depois = venda(date(2026, 11, 20), Fibra.STATUS_CANCELADO, cpf='400')   # agendada em 30/11, cancelou em dez: fora
hist(nov_canc_depois, 'agendado', 'cancelado', datetime(2026, 12, 3, 10))
nov_prob = venda(date(2026, 11, 22), Fibra.STATUS_PROBLEMA, cpf='500', pdv='LOJA B')
# reinput: cancelada em nov, venda nova do mesmo CPF em dez, agendada
nov_reinput_orig = venda(date(2026, 11, 25), Fibra.STATUS_CANCELADO, cpf='600')
dez_reinput = venda(date(2026, 12, 4), Fibra.STATUS_AGENDADO, cpf='600')
# dezembro: status de hoje
dez_pend = venda(date(2026, 12, 8), Fibra.STATUS_PENDENTE_RETENCAO, cpf='700', pdv='LOJA B')
dez_agend = venda(date(2026, 12, 9), Fibra.STATUS_AGENDADO, cpf='800')                  # fora
dez_canc_a = venda(date(2026, 12, 2), Fibra.STATUS_CANCELADO, cpf='900')                 # cancelada, reinput cancelado
dez_canc_b = venda(date(2026, 12, 6), Fibra.STATUS_CANCELADO, cpf='900')
outubro = venda(date(2026, 10, 30), Fibra.STATUS_CANCELADO, cpf='1000')                  # fora do período

r = ac.sincronizar(HOJE)
dentro = set(A.objects.values_list('fibra_id', flat=True))
t('cancelada de novembro entra', nov_canc.id in dentro)
t('pendente no fim de novembro entra (mesmo instalada hoje)', nov_pend_inst.id in dentro)
t('instalada ainda em novembro fica fora', nov_inst_nov.id not in dentro)
t('agendada no fim de novembro fica fora (cancelou depois)', nov_canc_depois.id not in dentro)
t('com problema entra', nov_prob.id in dentro)
t('pendente de dezembro entra', dez_pend.id in dentro)
t('agendada de dezembro fica fora', dez_agend.id not in dentro)
t('outubro fica fora', outubro.id not in dentro)
t('status de entrada guardado', A.objects.get(fibra=nov_pend_inst).status_entrada == 'pendente_agendamento')
t('mês da venda guardado', A.objects.get(fibra=dez_pend).mes == date(2026, 12, 1))

print('== 2 · resultado e reinput ==')
g = lambda f: A.objects.get(fibra=f)  # noqa: E731
t('pendente que instalou = convertida', g(nov_pend_inst).resultado == A.INSTALADA)
t('cancelada que segue = cancelada', g(nov_canc).resultado == A.CANCELADA)
t('problema = com problema', g(nov_prob).resultado == A.PROBLEMA)
t('pendente = pendente', g(dez_pend).resultado == A.PENDENTE)
t('reinput agendado puxa a original para agendada', g(nov_reinput_orig).resultado == A.AGENDADA)
t('e conta o reinput', g(nov_reinput_orig).reinputs == 1 and g(nov_reinput_orig).ultimo_reinput_id == dez_reinput.id)
t('venda reinput não acompanhada não entra sozinha', dez_reinput.id not in dentro)
t('reinput cancelado também acompanhado fica na cadeia', g(dez_canc_b).cadeia_de_id == g(dez_canc_a).id)
t('e a primeira continua cancelada com 1 reinput', g(dez_canc_a).resultado == A.CANCELADA and g(dez_canc_a).reinputs == 1)
cab = ac.acompanhadas(HOJE)
t('a cadeia conta uma vez só', not cab.filter(fibra=dez_canc_b).exists() and cab.filter(fibra=dez_canc_a).exists())

k = ac.indicadores(cab)
por = {x['chave']: x['n'] for x in k['resultados']}
t('total = 6 cabeças', k['total'] == 6, k['total'])
t('convertidas 1, agendadas 1, pendentes 1, problema 1, canceladas 2',
  por == {'instalada': 1, 'agendada': 1, 'pendente': 1, 'problema': 1, 'cancelada': 2}, por)
t('reinput: 2 (cpf 600 e cpf 900)', k['reinput'] == 2, k['reinput'])
t('contato ainda 0', k['contato'] == 0)

print('== 3 · entrou, não sai; o mês vira ==')
Fibra.objects.filter(pk=dez_pend.pk).update(status=Fibra.STATUS_INSTALADO)
ac.sincronizar(HOJE)
t('instalou: continua no acompanhamento, como convertida', g(dez_pend).resultado == A.INSTALADA)
t('rodar de novo não duplica', A.objects.count() == len(dentro))
t('em janeiro novembro sai da conta', not ac.acompanhadas(date(2027, 1, 5)).filter(mes=date(2026, 11, 1)).exists())

print('== 4 · telas e acessos ==')
t('gestor tem a função (com rede junto)', pode(gestor, 'acompanhamento.gerir') and pode(gestor, 'rede.ver'))
t('quem não foi liberado não tem', not pode(cn, 'acompanhamento.gerir'))
from unittest import mock as _m  # noqa: E402
cs = Client(); cs.force_login(sa)
cg = Client(); cg.force_login(gestor)
cc = Client(); cc.force_login(cn)
with _m.patch('django.utils.timezone.localdate', return_value=HOJE):
    r = cg.get('/fibras/acompanhamento/')
    t('gestor abre a tela', r.status_code == 200, r.status_code)
    html = r.content.decode()
    t('perguntas na tela', 'Quantas tiveram reinput?' in html and 'Quantas já tiveram contato para recuperação?' in html)
    t('cliente na lista', 'Cliente' in html and nov_canc.numero_da_venda in html)
    t('SUPERADMIN abre', cs.get('/fibras/acompanhamento/').status_code == 200)
    r = cc.get('/fibras/acompanhamento/')
    t('quem não foi liberado volta (302)', r.status_code == 302, r.status_code)
    t('menu mostra Canceladas e pendentes para o gestor', 'Canceladas e pendentes' in cg.get('/fibras/').content.decode())

    a = g(nov_canc)
    r = cg.post(f'/fibras/acompanhamento/{a.pk}/contato/', {'canal': 'whatsapp', 'resultado': 'retornar', 'observacao': 'Liga amanhã'})
    t('registra contato', r.json().get('ok') and ContatoRecuperacao.objects.filter(acompanhamento=a, autor=gestor).exists())
    r = cg.post(f'/fibras/acompanhamento/{a.pk}/contato/', {'canal': 'x', 'resultado': 'retornar'})
    t('canal inválido recusa', r.status_code == 400)
    r = cc.post(f'/fibras/acompanhamento/{a.pk}/contato/', {'canal': 'telefone', 'resultado': 'retornar'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
    t('quem não é gestor não registra (403)', r.status_code == 403)
    k = ac.indicadores(ac.acompanhadas(HOJE))
    t('contato conta 1', k['contato'] == 1, k['contato'])
    # contato numa venda da cadeia conta para a cabeça
    ContatoRecuperacao.objects.create(acompanhamento=g(dez_canc_b), canal='telefone', resultado='sem_resposta')
    t('contato na cadeia conta para a cabeça', ac.indicadores(ac.acompanhadas(HOJE))['contato'] == 2)

    outra = venda(date(2026, 12, 10), Fibra.STATUS_INSTALADO, cpf='999')
    r = cg.post(f'/fibras/acompanhamento/{a.pk}/reinput/', {'numero_da_venda': outra.numero_da_venda})
    t('liga reinput à mão', r.json().get('ok'), r.content[:200])
    ac.sincronizar(HOJE)
    a.refresh_from_db()
    t('reinput à mão instalado converte a original', a.resultado == A.INSTALADA and a.reinput_manual_id == outra.id)
    r = cg.post(f'/fibras/acompanhamento/{a.pk}/reinput/', {'numero_da_venda': 'NAO-EXISTE'})
    t('venda inexistente recusa', r.status_code == 400)
    r = cg.post(f'/fibras/acompanhamento/{a.pk}/reinput/', {'numero_da_venda': ''})
    ac.sincronizar(HOJE); a.refresh_from_db()
    t('vazio desfaz', a.reinput_manual_id is None and a.resultado == A.CANCELADA)

    r = cg.get('/fibras/acompanhamento/exportar/')
    t('exporta CSV', r.status_code == 200 and nov_canc.numero_da_venda in r.content.decode('utf-8-sig'))
    r = cg.get('/fibras/acompanhamento/?contato=nao')
    ids = [x.fibra_id for x in r.context['lista']]
    t('filtro sem contato tira quem teve', nov_canc.id not in ids and nov_prob.id in ids, ids)
    r = cg.get('/fibras/acompanhamento/?reinput=sim')
    ids = [x.fibra_id for x in r.context['lista']]
    t('filtro com reinput', set(ids) == {nov_reinput_orig.id, dez_canc_a.id}, ids)
    r = cg.get('/fibras/acompanhamento/?mes=anterior')
    t('filtro do mês anterior', all(x.mes == date(2026, 11, 1) for x in r.context['lista']) and r.context['lista'])

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
