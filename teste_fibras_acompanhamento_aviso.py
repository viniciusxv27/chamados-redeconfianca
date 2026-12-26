"""Parcial diária das fibras no WhatsApp (grupo "Gestão de Fibra"), às 18h.

Pedidos: 21/12/2026 "Pare as mensagens, mande somente 1 resumo diario"; 23/12/2026, em áudio: "uma parcial mais
estruturada e mais simples, com a quantidade de vendas canceladas, a quantidade de vendas agendadas do dia e, no dia
seguinte, pegar aquela quantidade de vendas agendadas do dia anterior que foram instaladas, que foram pra canceladas e
assim por diante [...] unindo as informações do dia anterior com um novo dia"; "pode ser as 18h no final do dia".

Cobre:
- mudar status não manda nada na hora; a parcial é UMA mensagem no grupo;
- canceladas hoje e no mês; agendadas para hoje com o desfecho; as da véspera com o desfecho de agora;
- venda que mudou de data continua contando no dia em que estava agendada, mesmo quando a Esteira troca a data;
- véspera é o último dia com agenda (segunda olha para sábado); o que foi cancelado antes do dia não infla a agenda;
- envio que falha levanta erro; começa em 24/12/2026 (antes disso só guarda a agenda); sem nome de cliente nem CPF.

Banco descartável; o envio é um dublê (nada sai para o WhatsApp).
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-faviso-'))
(PASTA / 'zz_faviso_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fav'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-faviso-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_faviso_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
os.environ['RC_TESTE_AVISO_FIBRAS'] = '1'   # liga o aviso neste teste (nos outros ele não roda)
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



from fibras import aviso_acompanhamento as av  # noqa: E402
from fibras.models import ParcialFibras  # noqa: E402
from fibras.services import change_status, mudar_agendamento  # noqa: E402

GRUPO = '120363408977177102@g.us'
enviadas = []
falhar = [False]
AG, INST, CANC, PEND = Fibra.STATUS_AGENDADO, Fibra.STATUS_INSTALADO, Fibra.STATUS_CANCELADO, Fibra.STATUS_PENDENTE_AGENDAMENTO
D1, D2, D3 = date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30)      # segunda, terça, quarta
agora = [datetime(2026, 12, 28, 18, 0)]


def envio(numero, texto, **kw):
    if falhar[0]:
        return False, 'HTTP 500: fora do ar'
    enviadas.append((numero, texto))
    return True, '{"key": {"id": "zz"}}'


mock.patch('core.evolution.enviar_texto', envio).start()
mock.patch.object(timezone, 'localdate', lambda *a, **k: a[0].astimezone(timezone.get_current_timezone()).date() if a else agora[0].date()).start()
mock.patch.object(timezone, 'now', lambda: timezone.make_aware(agora[0])).start()


def agendada(dia, status=AG, **kw):
    f = venda(date(2026, 12, 10), status, **kw)
    Fibra.objects.filter(pk=f.pk).update(data_agendamento=dia)
    f.refresh_from_db()
    return f


def parcial(dia):
    enviadas.clear()
    r = av.resumo_diario(dia)
    return r, (enviadas[0][1] if enviadas else '')


def bloco(texto, marca):
    """As linhas do bloco que começa com a marca."""
    linhas = texto.split('\n')
    i = next((k for k, x in enumerate(linhas) if marca in x), None)
    if i is None:
        return ''
    fim = next((k for k in range(i + 1, len(linhas)) if not linhas[k].strip()), len(linhas))
    return '\n'.join(linhas[i:fim])


print('== 1 · segunda, 18h ==')
a, b, c, d, e = (agendada(D1, cliente='Maria Teste', cpf='06099988877') for _ in range(5))
velha = agendada(D1, CANC)                                   # cancelada dias antes: não estava na agenda de segunda
hist(velha, AG, CANC, datetime(2026, 12, 20, 10))
amanha = [agendada(D2) for _ in range(4)]
change_status(a, INST, changed_by=sa)
change_status(b, CANC, changed_by=sa)
mudar_agendamento(c, D3, changed_by=sa)
change_status(d, PEND, changed_by=sa)
t('nada sai na hora em que muda', enviadas == [], enviadas)
r, texto = parcial(D1)
t('uma mensagem só, para o grupo', len(enviadas) == 1 and enviadas[0][0] == GRUPO, enviadas)
t('título com o dia', 'Parcial' in texto and '28/12' in texto, texto)
t('canceladas hoje', '*Canceladas hoje: 1*' in texto, texto)
hoje_ = bloco(texto, 'Agendadas para hoje')
t('agendadas para hoje: 5, com a que mudou de data e sem a cancelada antiga', 'Agendadas para hoje: 5*' in hoje_, texto)
t('desfecho do dia', all(x in hoje_ for x in ('Instaladas: 1', 'Canceladas: 1', 'Reagendadas: 1', 'Pendentes: 1', 'Sem baixa: 1')), hoje_)
t('quantas ficam para amanhã', 'Agendadas para amanhã (29/12): 4' in texto, texto)
t('sem véspera com agenda, o bloco não aparece', 'dia anterior' not in texto and 'ontem' not in texto, texto)
t('sem nome de cliente nem CPF', 'Maria' not in texto and '0609998' not in texto and a.numero_da_venda not in texto, texto)
t('curta', len(texto) < 900, len(texto))
t('link do acompanhamento', '/fibras/acompanhamento/' in texto, texto)
t('devolve as contas', r and r['agendadas'] == 5 and r['canceladas'] == 1, r)

print('== 2 · terça junta a segunda ==')
agora[0] = datetime(2026, 12, 29, 18, 0)
change_status(e, INST, changed_by=sa)                        # a de segunda que estava sem baixa instalou hoje
change_status(amanha[0], INST, changed_by=sa)
Fibra.objects.filter(pk=amanha[1].pk).update(data_agendamento=date(2027, 1, 4))   # a Esteira troca a data sem histórico
r, texto = parcial(D2)
ontem = bloco(texto, 'ontem')
t('as 5 de ontem com o desfecho de agora', 'Agendadas de ontem (28/12): 5' in ontem and 'Instaladas: 2' in ontem
  and 'Canceladas: 1' in ontem and 'Reagendadas: 1' in ontem and 'Pendentes: 1' in ontem and 'Sem baixa' not in ontem, texto)
hoje_ = bloco(texto, 'Agendadas para hoje')
t('as 4 de hoje, também a que a Esteira remarcou sem deixar histórico', 'hoje: 4*' in hoje_ and 'Reagendadas: 1' in hoje_
  and 'Instaladas: 1' in hoje_ and 'Sem baixa: 2' in hoje_, texto)
t('canceladas de ontem não contam hoje', '*Canceladas hoje: 0*' in texto, texto)
t('a que foi reagendada para quarta aparece em amanhã', 'amanhã (30/12): 1' in texto, texto)

print('== 2b · o mês atual (26/12/2026) ==')
for st, quantas in ((Fibra.STATUS_PENDENTE_RETENCAO, 2), (Fibra.STATUS_PENDENTE_TECNICA, 1), (Fibra.STATUS_PROBLEMA, 1),
                    (Fibra.STATUS_PENDENTE, 1)):
    for _ in range(quantas):
        venda(date(2026, 12, 5), st)
de_novembro = [venda(date(2026, 11, 30), s) for s in (INST, CANC, PEND)]
r, texto = parcial(D2)
mes = bloco(texto, 'Vendas de dezembro')
do_mes = Fibra.objects.filter(data_da_venda__month=12, data_da_venda__year=2026)
t('vendidas no mês, sem as de novembro', f'*Vendas de dezembro: {do_mes.count()}*' in mes, texto)
t('instaladas e canceladas', f'Instaladas: {do_mes.filter(status=INST).count()}' in mes
  and f'Canceladas: {do_mes.filter(status=CANC).count()}' in mes, mes)
t('pendentes com o total dos tipos', 'Pendentes: 5' in mes, mes)
t('e cada tipo, do maior para o menor, só os que existem', '\n   • Retenção: 2\n' in mes and '• Agendamento: 1' in mes
  and '• Técnica: 1' in mes and '• Reclassificar: 1' in mes and 'Enriquecimento' not in mes and mes.index('Retenção') < mes.index('Agendamento'), mes)
t('agendadas e com problema fecham a conta', f'Agendadas: {do_mes.filter(status=AG).count()}' in mes and 'Com problema: 1' in mes, mes)
partes = r['mes']
t('a soma dá o total vendido', partes['vendidas'] == partes['instaladas'] + partes['canceladas'] + partes['agendadas']
  + partes['pendentes'] + partes['problema'] == do_mes.count(), partes)
r, texto = parcial(date(2027, 1, 4))
t('mês sem venda ainda: diz zero, sem a lista', '*Vendas de janeiro: 0*' in texto and 'Instaladas' not in bloco(texto, 'Vendas de janeiro'), texto)

print('== 3 · véspera é o último dia com agenda ==')
agora[0] = datetime(2027, 1, 4, 18, 0)                       # segunda; sexta (1º) e fim de semana sem agenda
r, texto = parcial(date(2027, 1, 4))
t('olha para o último dia com agenda', '(qua, 30/12)' in texto and 'ontem' not in texto, texto)
t('próximo dia sem agenda: diz zero', 'Agendadas para amanhã (05/01): 0' in texto, texto)
x = agendada(date(2027, 1, 8))
change_status(x, CANC, changed_by=sa)
change_status(x, AG, changed_by=sa)
r, texto = parcial(date(2027, 1, 4))
t('cancelada que voltou no mesmo dia não conta', '*Canceladas hoje: 0*' in texto, texto)
t('próxima agenda na sexta', '(sex, 08/01): 1' in texto, texto)

print('== 4 · falha, começo e tabela ausente ==')
falhar[0] = True
try:
    av.resumo_diario(date(2027, 1, 4))
    quebrou = False
except RuntimeError:
    quebrou = True
falhar[0] = False
t('envio que falha avisa o agendador', quebrou)
agora[0] = datetime(2026, 12, 23, 20, 0)
f23 = agendada(date(2026, 12, 23))
r, texto = parcial(date(2026, 12, 23))
t('antes de 24/12 não manda nada (o resumo daquele dia já tinha saído de manhã)', enviadas == [], enviadas)
t('mas já guarda a agenda do dia', f23.pk in ParcialFibras.objects.get(dia=date(2026, 12, 23)).agendadas)
agora[0] = datetime(2026, 12, 29, 18, 0)
from django.db import DatabaseError  # noqa: E402
with mock.patch.object(ParcialFibras.objects, 'filter', side_effect=DatabaseError('no such table')), \
        mock.patch.object(ParcialFibras.objects, 'update_or_create', side_effect=DatabaseError('no such table')):
    r, texto = parcial(D2)
t('sem a tabela (migração pendente), a parcial sai com o que o cadastro diz', 'Agendadas para hoje' in texto, texto)

print('== 5 · desligado nos outros testes, e às 18h ==')
os.environ['RC_TESTE_AVISO_FIBRAS'] = '0'
parcial(D2)
t('com o aviso desligado nos testes, não manda', enviadas == [], enviadas)
from core.agendador_diario import TAREFAS  # noqa: E402
tarefa = next(x for x in TAREFAS if x[0] == 'fibras_acompanhamento_resumo')
t('às 18h no agendador', tarefa[1].hour == 18 and tarefa[1].minute == 0 and tarefa[2] == 'fibras.aviso_acompanhamento.resumo_diario', tarefa)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
