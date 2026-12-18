"""Quadro de HC (18/12/2026): pessoa nova sem meta, desligados do mês para o SUPERADMIN e a foto diária das 23h.

Pedido: "em /quadro-hc/ * Quando entrar uma pessoa nova (cadastro de usuario ou pré cadastro) a pessoa deve
entrar sem meta * Quando a pessoa for inativada e tiver com data de demissão, com o mes atual deve mostrar no
quadro para SUPERADMIN meio apagadinho * Deve ter um filtro de dia e mes, a partir de hoje todo dia as 23h deve
salvar no banco o dia e o quadro atual do dia".

Banco descartável (sqlite); nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-qhc-foto-'))
(PASTA / 'zz_qhc_foto_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qhc-foto'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-qhc-foto-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_qhc_foto_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, datetime, time, timedelta  # noqa: E402

import requests  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from core import agendador_diario  # noqa: E402
from quadro_hc import servicos as qs  # noqa: E402
from quadro_hc.models import FotoQuadroHC, MetaProporcional  # noqa: E402
from users.models import Sector  # noqa: E402


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


for nome in ('get', 'post', 'put', 'patch', 'delete', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()
mock.patch.object(requests.Session, 'request', sem_rede).start()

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


def achar(q, uid, chave='pessoas'):
    for c in q['carteiras']:
        for b in c['lojas']:
            for p in b[chave]:
                if p['id'] == uid:
                    return b, p
    return None, None


hoje = timezone.localdate()
inicio_mes = hoje.replace(day=1)
mes_passado = inicio_mes - timedelta(days=1)

loja = Sector.objects.create(name='ZZ Loja Foto')
outra = Sector.objects.create(name='ZZ Loja Vizinha')
sa = User.objects.create_user(username='zz.sa', email='zz.sa@exemplo-teste.local', password='x', hierarchy='SUPERADMIN',
                              first_name='ZZ', last_name='Super', sector=outra)
ger = User.objects.create_user(username='zz.ger', email='zz.ger@exemplo-teste.local', password='x', hierarchy='PADRAO',
                               first_name='ZZ', last_name='Gerente', sector=loja, job_title='GERENTE DE VENDAS II')
cons = User.objects.create_user(username='zz.cons', email='zz.cons@exemplo-teste.local', password='x', hierarchy='PADRAO',
                                first_name='ZZ', last_name='Consultora', sector=loja, job_title='CONSULTOR DE VENDAS')
saiu = User.objects.create_user(username='zz.saiu', email='zz.saiu@exemplo-teste.local', password='x',
                                hierarchy='PADRAO', first_name='ZZ', last_name='Saiu Agora', sector=loja,
                                job_title='CONSULTOR DE VENDAS', is_active=False, status=User.STATUS_INATIVO,
                                demission_date=inicio_mes)
antigo = User.objects.create_user(username='zz.antigo', email='zz.antigo@exemplo-teste.local', password='x',
                                  hierarchy='PADRAO', first_name='ZZ', last_name='Saiu Mes Passado', sector=loja,
                                  job_title='CONSULTOR DE VENDAS', is_active=False, status=User.STATUS_INATIVO,
                                  demission_date=mes_passado)
leitor = User.objects.create_user(username='zz.leitor', email='zz.leitor@exemplo-teste.local', password='x',
                                  hierarchy='PADRAO', first_name='ZZ', last_name='Leitor', sector=outra)
from quadro_hc.models import AcessoQuadroHC  # noqa: E402
AcessoQuadroHC.objects.create(user=leitor, papel='GERENCIAR')

print('\n== PESSOA NOVA ENTRA SEM META ==')
c = Client()
c.force_login(sa)
dados = {
    'full_name': 'ZZ Novata Cadastro', 'email': 'zz.novata@exemplo-teste.local', 'username': 'zz.novata',
    'password': 'S3nha!teste', 'hierarchy': 'PADRAO', 'sector': str(loja.id), 'sectors': [str(loja.id)],
    'status': 'ATIVO', 'is_active': 'on', 'cpf': '39053344705', 'rg': '1234567', 'pis': '12345678901',
    'job_title': 'CONSULTOR DE VENDAS', 'birth_date': '1990-01-01', 'admission_date': hoje.isoformat(),
    'demission_date': '', 'phone': '', 'disc_profile': '', 'login_code': '', 'pdv': '', 'contract_type': '',
    'branch_cnpj': '', 'salary': '', 'pix_key': '', 'uniform_size_shirt': 'M', 'uniform_size_pants': 'M',
    'neighborhood': 'Centro', 'city': 'Vitória', 'cep': '29100000', 'address': 'Rua A', 'address_number': '1',
    'address_complement': '', 'state': 'ES',
}
r = c.post('/users/manage/users/create/', dados)
novata = User.objects.filter(username='zz.novata').first()
t('cadastro cria a pessoa', novata is not None and r.status_code == 302, r.status_code)
mp = MetaProporcional.objects.filter(colaborador=novata).first()
t('cadastro: entra "Sem meta"', mp is not None and mp.modo == MetaProporcional.SEM_META and mp.fator == 0,
  getattr(mp, 'modo', None))
t('cadastro: quem cadastrou fica como autor', mp is not None and mp.atualizado_por_id == sa.id)

r = c.post('/users/manage/users/pre-register/', {'full_name': 'ZZ Novato Pre', 'email': 'zz.pre@exemplo-teste.local',
                                                 'admission_date': hoje.isoformat(), 'hierarchy': 'PADRAO',
                                                 'sector': loja.pk, 'job_title': 'CONSULTOR DE VENDAS'})
pre = User.objects.filter(email='zz.pre@exemplo-teste.local').first()
t('pré-cadastro cria a pessoa', pre is not None, r.status_code)
mp = MetaProporcional.objects.filter(colaborador=pre).first()
t('pré-cadastro: entra "Sem meta"', mp is not None and mp.modo == MetaProporcional.SEM_META)

t('quem já existia continua com meta cheia (nada criado para eles)',
  not MetaProporcional.objects.filter(colaborador__in=[cons, ger]).exists())
MetaProporcional.objects.create(colaborador=cons, percentual=80)
qs.entrar_sem_meta(cons)
t('entrar_sem_meta não troca a meta já escolhida', MetaProporcional.objects.get(colaborador=cons).percentual == 80
  and MetaProporcional.objects.get(colaborador=cons).modo == '')
MetaProporcional.objects.filter(colaborador=cons).delete()
with mock.patch.object(MetaProporcional.objects, 'get_or_create', side_effect=RuntimeError('banco fora')):
    try:
        qs.entrar_sem_meta(cons)
        t('erro ao marcar sem meta não derruba o cadastro', True)
    except Exception as exc:  # noqa: BLE001
        t('erro ao marcar sem meta não derruba o cadastro', False, exc)

q = qs.montar_quadro(hoje)
_, p = achar(q, novata.id)
t('no quadro a novata aparece como "Sem meta"', p is not None and p['meta_escolha'] == 'SEM_META', p and p['meta_escolha'])

print('\n== DESLIGADOS DO MÊS (SÓ SUPERADMIN, MEIO APAGADOS) ==')
q = qs.montar_quadro(hoje)
t('sem a opção: ninguém desligado no quadro', q['desligados'] == 0 and achar(q, saiu.id, 'desligados') == (None, None))
qd = qs.montar_quadro(hoje, com_desligados=True)
b, p = achar(qd, saiu.id, 'desligados')
t('com a opção: o desligado do mês aparece na loja dele', b is not None and b['setor'].id == loja.id)
t('marcado com a data da demissão', p is not None and p['desligado'] == inicio_mes)
t('desligado do mês passado não aparece', achar(qd, antigo.id, 'desligados') == (None, None))
t('não conta na loja nem no total', b is not None and b['total'] == len(b['pessoas'])
  and qd['total'] == q['total'] and saiu.id not in [x['id'] for x in b['pessoas']])
t('contador de desligados', qd['desligados'] == 1, qd['desligados'])

r = c.get('/quadro-hc/')
html = r.content.decode()
t('tela abre para o SUPERADMIN', r.status_code == 200, r.status_code)
t('SUPERADMIN vê o desligado meio apagado', 'ZZ Saiu Agora' in html and 'class="item desligado"' in html
  and 'class="pcard desligado"' in html)
t('com a marca "desligado dd/mm"', f'desligado {inicio_mes:%d/%m}' in html)
t('e o filtro rápido "Desligados no mês"', 'data-rapido="desligado"' in html)
t('o do mês passado não aparece', 'ZZ Saiu Mes Passado' not in html)
c2 = Client()
c2.force_login(leitor)
html2 = c2.get('/quadro-hc/').content.decode()
t('quem gerencia mas não é SUPERADMIN não vê o desligado', 'ZZ Saiu Agora' not in html2 and 'class="item desligado"' not in html2
  and 'ZZ Consultora' in html2)

print('\n== FOTO DIÁRIA ÀS 23H ==')
chaves = {k: (h, f) for k, h, f, _ in agendador_diario.TAREFAS}
t('agendador tem a foto às 23h', chaves.get('quadro_hc_foto') == (time(23, 0), 'quadro_hc.servicos.tarefa_foto_23h'))
t('e a recuperação de manhã', chaves.get('quadro_hc_foto_atrasada', (None,))[0] == time(0, 5))
t('sem foto: filtro diz que a 1ª é hoje às 23h', '1º quadro salvo hoje às 23h' in html)

antes = timezone.make_aware(datetime.combine(hoje, time(22, 59)))
t('às 22h59 a foto ainda não sai', 'quadro_hc_foto' not in agendador_diario.disparar_tarefas_vencidas(antes, em_thread=False))
agendador_diario._ultima_checagem = None
depois = timezone.make_aware(datetime.combine(hoje, time(23, 1)))
disparadas = agendador_diario.disparar_tarefas_vencidas(depois, em_thread=False)
t('às 23h01 a foto sai', 'quadro_hc_foto' in disparadas, disparadas)
foto = FotoQuadroHC.objects.filter(dia=hoje).first()
t('gravada no banco com o dia de hoje', foto is not None and foto.origem == '23H')
t('com o total de pessoas do quadro', foto is not None and foto.pessoas == q['total'], getattr(foto, 'pessoas', None))
agendador_diario._ultima_checagem = None
t('não roda duas vezes no mesmo dia', 'quadro_hc_foto' not in agendador_diario.disparar_tarefas_vencidas(
    depois + timedelta(minutes=30), em_thread=False))
lojas = {bb['setor']['name']: bb for cc in foto.dados['carteiras'] for bb in cc['lojas']}
t('a foto guarda a loja com as pessoas', 'ZZ Loja Foto' in lojas
  and {x['nome'] for x in lojas['ZZ Loja Foto']['pessoas']} >= {'ZZ Gerente', 'ZZ Consultora', 'ZZ Novata Cadastro'})
t('e os desligados do mês à parte', [x['nome'] for x in lojas['ZZ Loja Foto']['desligados']] == ['ZZ Saiu Agora'])
t('sem dado que muda depois (observação, histórico, telefone)',
  not any(k in lojas['ZZ Loja Foto']['pessoas'][0] for k in ('observacao', 'historico', 'telefone')))

# O quadro muda depois da foto: a foto não muda.
cons.is_active = False
cons.status = User.STATUS_INATIVO
cons.demission_date = hoje
cons.save()
foto.refresh_from_db()
t('mudar o cadastro depois não mexe na foto', 'ZZ Consultora' in {x['nome'] for x in [
    x for cc in foto.dados['carteiras'] for bb in cc['lojas'] for x in bb['pessoas']]})

print('\n== FILTRO DE DIA E MÊS ==')
ontem = hoje - timedelta(days=1)
FotoQuadroHC.objects.create(dia=ontem, dados={'carteiras': [], 'sem_loja': [], 'total': 7, 'vagas': 0, 'lojas': 0,
                                             'sem_gerente': 0, 'desligados': 0}, pessoas=7)
r = c.get('/quadro-hc/')
html = r.content.decode()
t('o filtro lista o mês e os dias salvos', f'value="{hoje:%Y-%m}"' in html and hoje.isoformat() in html
  and ontem.isoformat() in html and 'Ver o dia' in html)
r = c.get(f'/quadro-hc/?dia={hoje.isoformat()}')
h = r.content.decode()
t('?dia= abre o quadro salvo daquele dia', r.status_code == 200 and f'Quadro de HC em {hoje:%d/%m/%Y}' in h
  and 'só leitura' in h)
t('com quem estava no quadro naquele dia (a consultora saiu depois)', 'ZZ Consultora' in h)
t('SUPERADMIN vê os desligados do mês na foto', 'ZZ Saiu Agora' in h and 'class="item desligado"' in h)
t('a foto não tem ações de mexer no quadro', 'data-movimentar' not in h and 'data-ajustar' not in h)
h2 = c2.get(f'/quadro-hc/?dia={hoje.isoformat()}').content.decode()
t('na foto, quem não é SUPERADMIN não vê desligado', 'ZZ Consultora' in h2 and 'ZZ Saiu Agora' not in h2
  and 'Desligados no mês' not in h2)
r = c.get(f'/quadro-hc/?mes={hoje:%Y-%m}')
t('?mes= abre o último dia salvo do mês', f'Quadro de HC em {hoje:%d/%m/%Y}' in r.content.decode())
if ontem.month == hoje.month:
    r = c.get(f'/quadro-hc/?dia={ontem.isoformat()}')
    t('outro dia do mês abre a foto dele', f'Quadro de HC em {ontem:%d/%m/%Y}' in r.content.decode())
r = c.get('/quadro-hc/?dia=2026-01-05')
h = r.content.decode()
t('dia sem foto volta ao quadro de hoje com o aviso', r.status_code == 200 and 'Não há quadro salvo em 05/01/2026' in h
  and 'data-movimentar' in h)
r = c.get('/quadro-hc/?dia=lixo')
t('data inválida não quebra', r.status_code == 200 and 'Não há quadro salvo nessa data' in r.content.decode())
r = Client().get(f'/quadro-hc/?dia={hoje.isoformat()}')
t('sem login não abre a foto', r.status_code == 302)
sem_acesso = User.objects.create_user(username='zz.sem', email='zz.sem@exemplo-teste.local', password='x',
                                      hierarchy='PADRAO', first_name='ZZ', last_name='Sem Acesso', sector=outra)
c3 = Client()
c3.force_login(sem_acesso)
r = c3.get(f'/quadro-hc/?dia={hoje.isoformat()}')
t('sem acesso ao quadro não abre a foto', r.status_code in (302, 403, 404) and 'ZZ Consultora' not in r.content.decode(),
  r.status_code)

print('\n== FOTO ATRASADA ==')
FotoQuadroHC.objects.filter(dia=ontem).delete()
t('sem foto de ontem: a de manhã grava marcada', 'salva atrasada' in qs.tarefa_foto_atrasada()
  if ontem >= date(2026, 12, 18) else qs.tarefa_foto_atrasada() == 'nada a recuperar')
if ontem >= date(2026, 12, 18):
    t('origem ATRASADA', FotoQuadroHC.objects.get(dia=ontem).origem == 'ATRASADA')
t('com foto de ontem: nada a fazer', qs.tarefa_foto_atrasada() == 'nada a recuperar')
with mock.patch.object(timezone, 'localdate', return_value=date(2026, 12, 18)):
    t('antes de 18/12/2026 não recupera nada (começa hoje)', qs.tarefa_foto_atrasada() == 'nada a recuperar'
      or FotoQuadroHC.objects.filter(dia=date(2026, 12, 17)).exists() is False)
    t('e não grava 17/12', not FotoQuadroHC.objects.filter(dia=date(2026, 12, 17)).exists())

print('\n== EXPORTAR SEGUE SEM DESLIGADO ==')
r = c.get('/quadro-hc/exportar/')
t('exportar abre', r.status_code == 200, r.status_code)
from io import BytesIO  # noqa: E402

from openpyxl import load_workbook  # noqa: E402
texto = ' '.join(str(v) for ws in load_workbook(BytesIO(r.content)).worksheets for row in ws.iter_rows(values_only=True)
                 for v in row if v)
t('a planilha não traz o desligado do mês', 'ZZ Saiu Agora' not in texto.replace('  ', ' ') and 'SAIU AGORA' not in texto.upper())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
