"""O Inovar dos ADMs dentro da Missão Guardião (/rotina-adm/guardiao/inovar/, 23/12/2026).

Pedidos: "Pode remover os usuários do grupo ADM's LOJAS do projeto Impulso" e, sobre a missão de melhoria, "deve ir para
o missao guardiao esse "inovar"".

Cobre: o Guardião envia, edita e acompanha a ideia sem entrar no Impulso; quem gere a Rotina ADM avalia sem saber de quem
é; validada conta para a missão; a ideia sai da fila do Impulso (a que já virou atividade fica lá); o endereço antigo leva
para o novo; quem não gere não avalia e ninguém avalia a própria. Banco descartável.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-guardiao-inovar-'))
(PASTA / 'zz_guardiao_inovar_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ginov'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ginov-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_guardiao_inovar_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import datetime as dt
from decimal import Decimal as D
from io import BytesIO

import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from rotina_adm import guardiao as g, guardiao_fotos, guardiao_ponto as gp
from rotina_adm.models import (AcessoRotinaAdm, ContagemEstoque, DivergenciaLVUT, EvidenciaGuardiao, FechamentoGuardiao,
                               ItemChecklist, LancamentoGuardiao, MarcacaoChecklist, MissaoAgenda)
from tangerino.models import CoberturaPonto, MarcacaoPonto
from users.models import Sector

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


def aware(d, h=10, m=0):
    return timezone.make_aware(dt.datetime.combine(d, dt.time(h, m)))


def foto(nome='foto.png', tamanho=(3000, 1500), formato='PNG'):
    b = BytesIO()
    Image.new('RGB', tamanho, (120, 60, 200)).save(b, formato)
    return SimpleUploadedFile(nome, b.getvalue(), content_type='image/png')


def msgs(resp):
    from django.contrib.messages import get_messages
    return ' | '.join(str(m) for m in get_messages(resp.wsgi_request))


cl = {}


def entrar():
    for u in (ana, bia, caio, gil, sup):
        cl[u.username] = Client()
        cl[u.username].force_login(u)


class DataFalsa:
    """timezone.localdate() e now() na data escolhida (a tela usa o dia de hoje para abrir e fechar o mês)."""

    def __init__(self, dia):
        self.dia = dia

    def __enter__(self):
        self.p = [mock.patch('django.utils.timezone.now', lambda: aware(self.dia, 12))]
        for p in self.p:
            p.start()
        entrar()                                        # a sessão de antes pode ter vencido no salto de data

    def __exit__(self, *a):
        for p in self.p:
            p.stop()


rede = mock.patch.object(requests.Session, 'request', side_effect=RuntimeError('rede bloqueada'))
rede.start()

gloria, serra, vila = [Sector.objects.create(name=f'Loja {n}') for n in ('Glória', 'Serra', 'Vila')]
escritorio = Sector.objects.create(name='Operações')


def pessoa(nome, setor, hierarquia='PADRAO', eid=None):
    return User.objects.create(username=nome, email=f'{nome}@teste.local', first_name=nome.capitalize(), last_name='Teste',
                               sector=setor, hierarchy=hierarquia, is_active=True, tangerino_employee_id=eid)


ana, bia, caio = pessoa('ana', gloria, eid=101), pessoa('bia', serra, eid=102), pessoa('caio', vila)
gil, sup = pessoa('gil', escritorio), pessoa('sup', escritorio, 'SUPERADMIN')
for u in (ana, bia, caio):
    AcessoRotinaAdm.objects.create(user=u, papel='VISUALIZADOR')
AcessoRotinaAdm.objects.create(user=gil, papel='GESTOR')

DEZ, FIM = dt.date(2026, 12, 1), dt.date(2026, 12, 31)
HOJE = dt.date(2026, 12, 16)
DEPOIS = dt.date(2027, 1, 5)


def calc(p=ana, mes='2026-12', hoje=HOJE):
    return g.calcular(p, mes, hoje=hoje)


def pts(r, chave):
    return r['por_chave'][chave]['pontos']


from communications.models import CommunicationGroup  # noqa: E402
from impulso.models import Ideia, IdeiaAnexo, Meta  # noqa: E402
from core.models import Notification  # noqa: E402

URL = '/rotina-adm/guardiao/inovar/'
lia, bento = pessoa('lia', escritorio), pessoa('bento', escritorio)          # Escritório: Impulso
esc = CommunicationGroup.objects.create(name='ESCRITÓRIO (ADM)', created_by=sup)
esc.members.add(lia, bento)
CommunicationGroup.objects.create(name='GESTORES (IMPULSO)', created_by=sup).members.add(bento)
dia = DataFalsa(HOJE)
dia.__enter__()
for u in (lia, bento):
    cl[u.username] = Client()
    cl[u.username].force_login(u)


def html(quem, url=URL):
    return cl[quem].get(url).content.decode()


def enviar(quem, **k):
    d = {'tipo': 'MELHORIA', 'descricao': 'Conferir malote em dupla', 'setor_impacto': 'Loja', 'motivo': 'Menos erro', **k}
    r = cl[quem].post(URL + 'enviar/', d, follow=False)
    return r, Ideia.objects.order_by('-pk').first()


def avaliar(quem, ideia, decisao, **k):
    return cl[quem].post(f'{URL}{ideia.pk}/avaliar/', {'decisao': decisao, **k})


print('Enviar')
h = html('ana')
t('a aba Inovar aparece na Missão Guardião', 'href="/rotina-adm/guardiao/inovar/"' in html('ana', '/rotina-adm/guardiao/'))
t('o Guardião vê o formulário', f'action="{URL}enviar/"' in h and 'name="motivo"' in h)
t('e ainda não entra no Impulso', cl['ana'].get('/impulso/').status_code == 302)
t('a missão leva para a aba nova', f'href="{URL}' in html('ana', '/rotina-adm/guardiao/missoes/') and '/impulso/inovar' not in html('ana', '/rotina-adm/guardiao/missoes/'))
r, i1 = enviar('ana', participantes=[bia.pk, lia.pk], anexos=SimpleUploadedFile('exemplo.pdf', b'%PDF-1.4 zz', content_type='application/pdf'))
t('envia e volta para a aba', r.status_code == 302 and r.url.startswith(URL) and i1.autor == ana, r.status_code)
t('com anexo e só colega Guardião como participante', IdeiaAnexo.objects.filter(ideia=i1).count() == 1
  and list(i1.participantes.values_list('pk', flat=True)) == [bia.pk])
t('a colega é avisada, com o link da aba', Notification.objects.filter(user=bia, related_url=URL).exists())
h = html('ana')
t('aparece em Minhas ideias, aguardando', 'Conferir malote em dupla' in h and 'Aguardando avaliação' in h)
t('a colega incluída também vê', 'Conferir malote em dupla' in html('bia'))
t('outro Guardião não vê', 'Conferir malote em dupla' not in html('caio'))
antes = Ideia.objects.count()
r, _ = enviar('ana', motivo='')
t('sem o motivo não envia e devolve o que foi digitado', Ideia.objects.count() == antes and r.status_code == 200
  and 'Conferir malote em dupla' in r.content.decode())
r, _ = enviar('ana', tipo='PROJETO')
t('projeto pede como é e como deveria ser', Ideia.objects.count() == antes)
r, _ = enviar('ana', anexos=SimpleUploadedFile('x.exe', b'MZ'))
t('arquivo proibido não passa', Ideia.objects.count() == antes)
t('quem é do Impulso envia por lá', cl['lia'].post(URL + 'enviar/', {}).status_code == 302 and Ideia.objects.count() == antes)
r, _ = enviar('gil')
t('quem só gere não envia pelo Guardião', Ideia.objects.count() == antes)

davi = pessoa('davi', escritorio)
g_adm = CommunicationGroup.objects.create(name="ADM's LOJAS ", created_by=sup)
g_adm.members.add(davi)
AcessoRotinaAdm.objects.create(grupo=g_adm, papel='VISUALIZADOR')
cl['davi'] = Client()
cl['davi'].force_login(davi)
t('quem tem a Rotina ADM pelo grupo, fora de loja, também envia', f'action="{URL}enviar/"' in html('davi'))

print('Editar')
r = cl['ana'].post(f'{URL}{i1.pk}/editar/', {'tipo': 'MELHORIA', 'descricao': 'Conferir malote em dupla, com foto', 'setor_impacto': 'Loja', 'motivo': 'Menos erro',
                                              'participantes': [bia.pk]})
i1.refresh_from_db()
t('o autor edita enquanto ninguém avaliou', i1.descricao.endswith('com foto'), r.status_code)
t('a tela de edição vem preenchida', 'com foto</textarea>' in html('ana', f'{URL}{i1.pk}/editar/'))
cl['bia'].post(f'{URL}{i1.pk}/editar/', {'tipo': 'MELHORIA', 'descricao': 'invadida', 'setor_impacto': 'x', 'motivo': 'x'})
i1.refresh_from_db()
t('outra pessoa não edita', 'invadida' not in i1.descricao)

print('Avaliar')
h = html('gil')
t('quem gere vê a fila, sem o nome de quem enviou', 'com foto' in h and f'action="{URL}{i1.pk}/avaliar/"' in h
  and 'Ideia de Ana' not in h and 'data-autor' not in h)
t('com o número na aba', 'data-inovar-fila="1"' in html('gil', '/rotina-adm/guardiao/'))
t('o Guardião não vê a fila', '/avaliar/' not in html('ana'))
avaliar('ana', i1, 'validar')
i1.refresh_from_db()
t('o Guardião não avalia', i1.status == 'NOVA')
avaliar('gil', i1, 'nao')
i1.refresh_from_db()
t('não validar pede o motivo', i1.status == 'NOVA')
r = avaliar('gil', i1, 'validar', resposta='Boa ideia')
i1.refresh_from_db()
t('valida, com retorno e sem abrir atividade', i1.status == 'APROVADA' and i1.resposta_gestor == 'Boa ideia' and not Meta.objects.exists(), i1.status)
t('quem enviou é avisado, com o link da aba', Notification.objects.filter(user=ana, related_url=URL).exists())
h = html('ana')
t('o autor vê validada e o retorno', 'Validada' in h and 'Boa ideia' in h)
t('validada não se edita mais', f'{URL}{i1.pk}/editar/' not in h)
_, i2 = enviar('ana', descricao='Segunda ideia')
avaliar('sup', i2, 'nao', resposta='Já existe')
i2.refresh_from_db()
t('não validada guarda o motivo', i2.status == 'ARQUIVADA' and 'Já existe' in html('ana'))
avaliar('sup', i2, 'validar')
i2.refresh_from_db()
t('quem gere pode mudar a decisão', i2.status == 'APROVADA')
t('duas validadas: ainda sem os pontos', pts(calc(), 'melhoria') == 0)
_, i3 = enviar('ana', descricao='Terceira ideia')
avaliar('gil', i3, 'validar', executor=lia.pk, prazo='2026-12-30')
i3.refresh_from_db()
t('quem não é gestor do Impulso não abre atividade lá', i3.status == 'APROVADA' and not Meta.objects.exists())
t('três validadas: 5 pontos', pts(calc(), 'melhoria') == 5, [(i.status, str(i.criado_em)) for i in Ideia.objects.all()])
t('e contam para quem participou', '1 de 3' in calc(bia)['por_chave']['melhoria']['resumo'])
_, i4 = enviar('caio', descricao='Quarta ideia')
avaliar('sup', i4, 'validar', executor=lia.pk)
i4.refresh_from_db()
t('executor sem prazo: não valida pela metade', i4.status == 'NOVA')
avaliar('sup', i4, 'validar', executor=lia.pk, prazo='2026-12-30')
i4.refresh_from_db()
t('com executor e prazo, abre a atividade para ele', i4.status == 'APROVADA' and i4.meta_gerada and i4.meta_gerada.colaborador == lia)
AcessoRotinaAdm.objects.filter(user=bia).update(papel='GESTOR')
_, i5 = enviar('bia', descricao='Quinta ideia')
avaliar('bia', i5, 'validar')
i5.refresh_from_db()
t('ninguém avalia a própria ideia', i5.status == 'NOVA' and 'Quinta ideia' in html('bia') and f'{URL}{i5.pk}/avaliar/' not in html('bia'))

print('O Impulso')
li = Ideia.objects.create(autor=lia, descricao='Ideia do escritório', setor_impacto='TI', motivo='zz')
_, i6 = enviar('caio', descricao='Sexta ideia do Guardião')
h = html('bento', '/impulso/inovar/')
t('a fila do Impulso não mostra mais as do Guardião', 'Ideia do escritório' in h and 'Sexta ideia' not in h)
t('a que virou atividade continua lá', 'Quarta ideia' in h)
t('e a do escritório não vai para o Guardião', 'Ideia do escritório' not in html('gil'))
avaliar('gil', li, 'validar')
li.refresh_from_db()
t('nem é avaliada por lá', li.status == 'NOVA')
for velho, novo in (('/impulso/inovar/', URL), ('/impulso/inovar/nova/', URL), (f'/impulso/inovar/{i6.pk}/editar/', f'{URL}{i6.pk}/editar/')):
    r = cl['caio'].get(velho)
    t(f'{velho.replace(str(i6.pk), "N")} leva o Guardião para a aba', r.status_code == 302 and r.url == novo, getattr(r, 'url', r.status_code))
t('quem é do Impulso continua no Inovar de lá', cl['lia'].get('/impulso/inovar/').status_code == 200)
t('quem não tem Rotina ADM não abre', cl['lia'].get(URL).status_code == 302)
t('quem gere vê as avaliadas do mês', 'Terceira ideia' in html('gil') and 'Terceira ideia' not in html('gil', URL + '?mes=2026-11'))

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
