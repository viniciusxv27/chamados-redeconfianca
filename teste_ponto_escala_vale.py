"""/ponto/faltas/ e /ponto/relatorio/ pela escala do portal, mesmo com o grupo pendente da Diretoria (28/12/2026).

Pedido: "Deve respeitar a escala criada em /ponto/escala/grupo, mesmo que esteja pendente da diretoria, deve contar
as que foram criadas e definidas para os respectivos dias".

- o dia salvo na semana manda; no dia em branco, vale o grupo da pessoa (pendente ou aprovado);
- o grupo vale da semana em que foi definido em diante; antes dela, e para quem não tem escala, segue a Sólides;
- feriado nacional sem batida, férias e atestado continuam fora das faltas.

Roda num sqlite descartável; o Tangerino é dublê e nada sai.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-ponto-escala-'))
(PASTA / 'zz_ponto_escala_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pesc'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pesc-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_ponto_escala_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from datetime import date, datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from tangerino import assiduidade, pendencias as svc
from tangerino.models import (CoberturaPonto, ConfiguracaoTangerino, Escala, EscalaDia, MarcacaoPonto, ModeloEscala,
                              ModeloEscalaDia, ModeloEscalaPessoa)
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
        print(f'  FALHA {nome} {str(extra)[:400]}')


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


SEG = date(2026, 12, 14)                          # semana sem feriado, já fechada
SEG, TER, QUA, QUI, SEX, SAB, DOM = [SEG + timedelta(days=i) for i in range(7)]
ANTES = SEG - timedelta(days=7)
NATAL = date(2026, 12, 25)
FALTA = 'Não houve nenhuma batida no dia'
H = 3600
loja = Sector.objects.create(name='LOJA ZZ ESCALA')
chefe = User.objects.create_user(username='zzpe.chefe', email='zzpe.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Zzchefe', last_name='Teste', hierarchy='SUPERADMIN', is_superuser=True)
cli = Client()
cli.force_login(chefe)
GRADES, ABONOS, n = {}, {}, 9200


def pessoa(nome):
    global n
    n += 1
    GRADES[n] = {d: 8 * H for d in range(2, 7)}    # na Sólides: segunda a sexta, 8h
    return User.objects.create_user(username=f'zzpe.{nome}', email=f'zzpe.{nome}@exemplo-teste.local',
                                    password='S3nha!teste', first_name=f'Zz{nome}', last_name='Teste', sector=loja,
                                    hierarchy='PADRAO', tangerino_employee_id=n)


def grupo(nome, folgas, gente, semanas=1, criado=SEG, saida=time(17), **kw):
    """``folgas``: {semana: {dias de folga}}. Trabalho das 8h às 12h e das 13h às ``saida``."""
    g = ModeloEscala.objects.create(nome=nome, setor=loja, semanas=semanas, **kw)
    for s in range(1, semanas + 1):
        for d in range(7):
            livre = d in folgas[s]
            ModeloEscalaDia.objects.create(modelo=g, semana=s, dia_semana=d, folga=livre, **({} if livre else {
                'entrada1': time(8), 'saida1': time(12), 'entrada2': time(13), 'saida2': saida}))
    ModeloEscala.objects.filter(pk=g.pk).update(criado_em=timezone.make_aware(datetime.combine(criado, time(15))))
    for u in gente:
        ModeloEscalaPessoa.objects.create(colaborador=u, modelo=g)
    return g


def salvar(u, segunda, **dias):
    e = Escala.objects.create(colaborador=u, semana_inicio=segunda)
    for k, v in dias.items():
        d = segunda + timedelta(days=['seg', 'ter', 'qua', 'qui', 'sex', 'sab', 'dom'].index(k))
        EscalaDia.objects.create(escala=e, data=d, **({'folga': True} if v == 'folga' else {'feriado': True} if v == 'feriado'
                                 else {'entrada': time(8)} if v == 'meio' else {
                                     'entrada': time(8), 'saida_almoco': time(12), 'volta_almoco': time(13), 'saida': time(17)}))


def bateu(u, *dias, vazio=False):
    as_ = lambda d, h: timezone.make_aware(datetime.combine(d, time(h)))  # noqa: E731
    for d in dias:
        MarcacaoPonto.objects.create(
            employee_id=u.tangerino_employee_id, usuario=u, nome=u.full_name, data=d, sincronizado_em=timezone.now(),
            previsto_segundos=8 * H if d.weekday() < 5 else 0, total_segundos=0 if vazio else 8 * H,
            **({} if vazio else {'entrada1': as_(d, 8), 'saida1': as_(d, 12), 'entrada2': as_(d, 13), 'saida2': as_(d, 17)}))


def linhas(u, de=SEG, ate=DOM):
    return {l['data']: l for l in svc.linhas_do_periodo(de, ate, usuarios=[u.pk])}


def faltas(u, de=SEG, ate=DOM):
    return sorted(d for d, l in linhas(u, de, ate).items() if FALTA in l['pendencias'])


ConfiguracaoTangerino.objects.update_or_create(pk=ConfiguracaoTangerino.get().pk, defaults={'ativo': True, 'restrito_ao_grupo': False})
for alvo, novo in (
        ('requests.sessions.Session.request', sem_rede), ('tangerino.client._request', sem_rede),
        ('tangerino.client.integracao_ativa', lambda: True), ('tangerino.client.listar_funcionarios', lambda *a, **k: []),
        ('tangerino.pendencias.grades_do_tangerino', lambda: GRADES),
        ('tangerino.jornada.carregar_abonos', lambda *a, **k: ABONOS),
        ('core.evolution.enviar_texto', sem_rede), ('api_mobile.push._enfileirar', lambda *a, **k: None)):
    mock.patch(alvo, novo).start()

ana, bia, caio, duda, edu, fabi, gil, hugo = [pessoa(x) for x in ('ana', 'bia', 'caio', 'duda', 'edu', 'fabi', 'gil', 'hugo')]
CoberturaPonto.registrar(list(GRADES), date(2026, 11, 1), date(2026, 12, 27))

print('== GRUPO PENDENTE DA DIRETORIA ==')
g = grupo('ZZ folga terça e domingo', {1: {1, 6}}, [ana, bia], saida=time(15))
t('o grupo nasce pendente', g.aprovacao == ModeloEscala.PENDENTE)
bateu(ana, SEG, QUA, QUI, SEX)
t('folga do grupo não é falta, e o sábado de trabalho sem batida é', faltas(ana) == [SAB], faltas(ana))
l = linhas(ana)
t('previsto do dia é o da escala (6h), não o da Sólides (8h)', l[SEG]['previsto_segundos'] == 6 * H and l[SEG]['extras_segundos'] == 2 * H,
  l[SEG]['previsto'])
t('o previsto da falta também', l[SAB]['previsto_segundos'] == 6 * H)
bateu(ana, TER)
t('quem bateu na folga aparece com tudo em horas extras', linhas(ana)[TER]['previsto_segundos'] == 0
  and linhas(ana)[TER]['extras_segundos'] == 8 * H and not linhas(ana)[TER]['pendencias'])
ModeloEscala.objects.filter(pk=g.pk).update(aprovacao=ModeloEscala.APROVADA)
t('aprovado, a conta é a mesma', faltas(ana) == [SAB])
ModeloEscala.objects.filter(pk=g.pk).update(aprovacao=ModeloEscala.PENDENTE)

print('== O DIA SALVO NA SEMANA MANDA; EM BRANCO, O GRUPO ==')
salvar(bia, SEG, ter='trabalho', qua='folga', sex='feriado')
bateu(bia, SEG, QUI)
t('terça salva como trabalho é falta; quarta de folga, sexta de feriado e domingo não', faltas(bia) == [TER, SAB], faltas(bia))
t('previsto do dia salvo', linhas(bia)[TER]['previsto_segundos'] == 8 * H)

print('== SEM ESCALA NO PORTAL, SEGUE A SÓLIDES ==')
bateu(caio, SEG, QUA, QUI)
t('faltas pela jornada da Sólides', faltas(caio) == [TER, SEX], faltas(caio))
t('previsto da marcação', linhas(caio)[SEG]['previsto_segundos'] == 8 * H)
g2 = grupo('ZZ inativo', {1: {1, 2, 3, 4, 5, 6}}, [caio], inativo=True)
t('grupo inativo não conta', faltas(caio) == [TER, SEX])
salvar(hugo, SEG, ter='meio')
t('dia salvo sem horário completo não decide: segue a Sólides', TER in faltas(hugo), faltas(hugo))

print('== DESDE QUANDO O GRUPO VALE ==')
bateu(ana, ANTES)
t('semana antes de o grupo existir segue a Sólides', faltas(ana, ANTES, ANTES + timedelta(days=6)) == [ANTES + timedelta(days=i) for i in (1, 2, 3, 4)],
  faltas(ana, ANTES, ANTES + timedelta(days=6)))
grupo('ZZ de dezembro', {1: {0, 6}, 2: {2, 6}}, [duda], semanas=2, ciclo_inicio=date(2026, 11, 30))
seg = lambda i: date(2026, 11, 30) + timedelta(days=i)  # noqa: E731
f = faltas(duda, seg(0), DOM)
t('grupo definido desde 30/11 vale desde lá', f[0] == seg(1) and seg(5) in f, f[:6])
t('revezamento: semana 1 folga na segunda, semana 2 na quarta', seg(0) not in f and seg(2) in f and seg(7) in f and seg(9) not in f and seg(14) not in f)
grupo('ZZ de janeiro', {1: {1, 6}}, [edu], ciclo_inicio=date(2026, 12, 28))
t('ciclo adiante não tira a semana em que o grupo foi criado', TER not in faltas(edu) and SAB in faltas(edu), faltas(edu))
grupo('ZZ criado no meio da semana', {1: {0, 6}}, [fabi], criado=QUI)
t('vale da segunda-feira da semana em que foi criado', SEG not in faltas(fabi) and TER in faltas(fabi), faltas(fabi))

print('== FERIADO, ABONO E LINHA SEM BATIDA ==')
t('feriado nacional sem batida não é falta, nem escalado', NATAL not in faltas(ana, date(2026, 12, 21), date(2026, 12, 27)))
ABONOS[(ana.tangerino_employee_id, SAB)] = None
t('férias e atestado continuam fora', faltas(ana) == [], faltas(ana))
ABONOS[(ana.tangerino_employee_id, SEG)] = 2 * H
t('abono de horas desconta da escala', linhas(ana)[SEG]['previsto_segundos'] == 4 * H)
ABONOS.clear()
grupo('ZZ folga terça', {1: {1, 6}}, [gil])
bateu(gil, TER, QUA, vazio=True)
t('linha sem batida: na folga some, no trabalho é falta', TER not in linhas(gil) and QUA in faltas(gil), faltas(gil))

print('== AS TELAS ==')
r = cli.get('/ponto/faltas/', {'semana': SEG.isoformat()})
da_ana = [p for lj in r.context['previa']['lojas'] for p in lj['pessoas'] if p['user'].pk == ana.pk] if r.status_code == 200 else None
t('/ponto/faltas/ mostra só o sábado da Ana', da_ana and da_ana[0]['dias'] == [SAB], (r.status_code, da_ana))
r = cli.get('/ponto/relatorio/', {'de': SEG.isoformat(), 'ate': DOM.isoformat(), 'usuario': ana.pk})
por = {l['data']: l for l in r.context['linhas']}
t('/ponto/relatorio/ com o previsto da escala', por[SEG]['previsto'] == '06:00' and por[SAB]['pendencia'] == FALTA and not por[TER]['pendencia'])
t('as telas dizem de onde vem o previsto', 'mesmo pendente da Diretoria' in r.content.decode()
  and 'mesmo pendente da Diretoria' in cli.get('/ponto/faltas/').content.decode())
r = cli.get('/ponto/relatorio.xlsx', {'de': SEG.isoformat(), 'ate': DOM.isoformat(), 'usuario': ana.pk})
t('o Excel abre', r.status_code == 200 and r.content[:2] == b'PK')
conta = assiduidade.mes(2026, 12)[bia.pk]
t('a assiduidade conta pela mesma escala', conta['faltas'] == len(faltas(bia, date(2026, 12, 1), date(2026, 12, 27))), conta)

print('== CONSULTAS ==')
from django.db import connection
from django.test.utils import CaptureQueriesContext
with CaptureQueriesContext(connection, ) as um:
    svc.linhas_do_periodo(SEG, SEG)
with CaptureQueriesContext(connection) as muitos:
    svc.linhas_do_periodo(date(2026, 11, 30), DOM)
t('o número de consultas não cresce com o período nem com as pessoas', len(muitos) == len(um) and len(um) <= 12, (len(um), len(muitos)))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
