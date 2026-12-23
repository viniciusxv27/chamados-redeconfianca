"""Ponto da equipe para o gerente de loja e o banco de horas dos vendedores (23/12/2026).

Pedido: "O Gerente (somente da loja dele) deve ter visão: /ponto/equipe/, /ponto/faltas/,
/ponto/assiduidade/ e /ponto/relatorio/" e "Os vendedores não devem ter acesso ao banco de horas deles".

- gerente (grupo GERENTES ou "gerente" no cargo, lotado em loja): as quatro telas e o Excel, no portal, no
  aplicativo e no assistente, sempre só com a loja principal dele, qualquer que seja o filtro da URL;
- vendedor (consultor/vendedor no cargo): vê as batidas, não vê saldo, diferença nem previsto somado.

Roda num sqlite descartável; o Tangerino é dublê e nenhuma mensagem sai.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: a tabela das entregas e a coluna
# `exige_entrega` só existem no Postgres compartilhado depois do migrate, e o
# migrate é dele. O schema aqui sai direto dos models (`--run-syncdb`), como em
# qualquer outra sessão — nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-ponto-gerente-'))
(PASTA / 'zz_ponto_gerente_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pger'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pger-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_ponto_gerente_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import io
from datetime import datetime, time, timedelta

import requests
from django.contrib.auth import get_user_model
from django.utils import timezone

from assistente import ferramentas, ferramentas_ponto
from communications.models import CommunicationGroup
from folhaponto.models import FolhaPonto, FolhaPontoManagerPermission
from tangerino import assiduidade as assiduidade_svc
from tangerino import client as tg_client
from tangerino.models import (AlertaFaltasConfig, CoberturaPonto, ConfiguracaoTangerino, EnvioAlertaFaltas, Escala,
                              EscalaDia, MarcacaoPonto, SaldoHoras)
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


hoje = timezone.localdate()
segunda = hoje - timedelta(days=hoje.weekday() + 7)            # a última semana fechada
domingo = segunda + timedelta(days=6)

alfa = Sector.objects.create(name='LOJA ZZ ALFA')
beta = Sector.objects.create(name='LOJA ZZ BETA')
escritorio = Sector.objects.create(name='ZZ ESCRITORIO')


def pessoa(nome, setor, eid=None, hierarquia='PADRAO', cargo='', **kw):
    u = User.objects.create_user(username=f'zzpg.{nome}', email=f'zzpg.{nome}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=f'Zz{nome}', last_name='Teste', sector=setor, hierarchy=hierarquia,
                                 job_title=cargo, tangerino_employee_id=eid, **kw)
    c = Client()
    c.force_login(u)
    return u, c


chefe, c_chefe = pessoa('chefe', escritorio, hierarquia='SUPERADMIN', is_superuser=True)
gerente, c_ger = pessoa('gerente', alfa, 9101, cargo='GERENTE DE VENDAS')
pelo_grupo, c_grupo = pessoa('dogrupo', beta, 9102, cargo='')
ana, c_ana = pessoa('ana', alfa, 9103, cargo='CONSULTORA DE VENDAS (ES)')
carla, c_carla = pessoa('carla', beta, 9104, cargo='CONSULTOR DE VENDAS')
rita, c_rita = pessoa('rita', alfa, 9105, cargo='RECEPCIONISTA')
fora, c_fora = pessoa('gerentefora', escritorio, 9106, cargo='GERENTE DE VENDAS I')
folhista, c_folha = pessoa('folhista', alfa, cargo='GERENTE DE VENDAS')
FolhaPontoManagerPermission.objects.create(user=folhista, granted_by=chefe)
grupo = CommunicationGroup.objects.create(name='GERENTES', created_by=chefe)
grupo.members.add(gerente, pelo_grupo)
gerente.sectors.add(beta)                                       # o M2M não abre loja: vale a principal

config = ConfiguracaoTangerino.get()
config.ativo, config.ferias_ativo, config.restrito_ao_grupo = True, True, False
for campo in ('bloquear_sem_entrada', 'bloquear_durante_almoco', 'bloquear_saida_pendente', 'permitir_bater_ponto',
              'permitir_ponto_atrasado'):
    setattr(config, campo, False)
config.save()

TODOS = [gerente, pelo_grupo, ana, carla, rita, fora]


def ms(dia, h, m=0):
    return int(timezone.make_aware(datetime.combine(dia, time(h, m))).timestamp() * 1000)


PARES = [{'id': 1000 + i, 'dateIn': ms(d, 8), 'dateOut': ms(d, 12), 'employeeId': p.tangerino_employee_id}
         for i, (p, d) in enumerate((p, d) for p in (gerente, ana, carla, rita)
                                    for d in (hoje, hoje - timedelta(days=1), hoje - timedelta(days=2)))]
FUNCIONARIOS = [{'id': p.tangerino_employee_id, 'name': f'{p.first_name} Tangerino', 'currentWorkSchedule': None,
                 'admissionDate': ms(hoje - timedelta(days=700), 0)} for p in TODOS]


def marcacoes(inicio, fim, employee_id=None, **kw):
    return [p for p in PARES if employee_id in (None, p['employeeId'])
            and inicio <= tg_client.de_millis(p['dateIn']).date() <= fim]


GRADE = {i: 8 * 3600 for i in range(7)}
for alvo, novo in (
        ('requests.sessions.Session.request', sem_rede), ('tangerino.client._request', sem_rede),
        ('tangerino.client.integracao_ativa', lambda: True), ('tangerino.views.integracao_ativa', lambda: True),
        ('tangerino.client.listar_marcacoes', marcacoes), ('tangerino.ponto.listar_marcacoes', marcacoes),
        ('tangerino.views.listar_marcacoes', marcacoes),
        ('tangerino.client.listar_funcionarios', lambda *a, **k: FUNCIONARIOS),
        ('tangerino.views.listar_funcionarios', lambda *a, **k: FUNCIONARIOS),
        ('tangerino.views.justificativas_edicao', lambda *a, **k: []),
        ('tangerino.views._jornada_do_usuario', lambda u: GRADE),
        ('tangerino.pendencias.grades_do_tangerino', lambda: {}),
        ('core.evolution.enviar_texto', sem_rede), ('api_mobile.push._enfileirar', lambda *a, **k: None)):
    mock.patch(alvo, novo).start()

# A semana fechada: a Ana (Alfa) faltou na terça; a Carla (Beta), na quarta.
CoberturaPonto.registrar([p.tangerino_employee_id for p in TODOS], hoje - timedelta(days=200), hoje)
semana = [segunda + timedelta(days=i) for i in range(5)]
for p in (ana, carla):
    e = Escala.objects.create(colaborador=p, semana_inicio=segunda)
    for d in semana:
        EscalaDia.objects.create(escala=e, data=d, entrada=time(8), saida_almoco=time(12), volta_almoco=time(13), saida=time(17))
        if d != (semana[1] if p == ana else semana[2]):
            MarcacaoPonto.objects.create(
                employee_id=p.tangerino_employee_id, usuario=p, nome=p.full_name, data=d,
                entrada1=timezone.make_aware(datetime.combine(d, time(8))), saida1=timezone.make_aware(datetime.combine(d, time(12))),
                entrada2=timezone.make_aware(datetime.combine(d, time(13))), saida2=timezone.make_aware(datetime.combine(d, time(17))),
                total_segundos=8 * 3600, previsto_segundos=8 * 3600, sincronizado_em=timezone.now())
for loja, faltas in ((alfa, 11), (beta, 22)):
    EnvioAlertaFaltas.objects.create(chave=f'zz-{loja.pk}', loja=loja, periodo_inicio=segunda, periodo_fim=domingo, faltas=faltas,
                                     enviado=True, destino=EnvioAlertaFaltas._meta.get_field('destino').choices[0][0])
for p in (ana, gerente, rita):
    SaldoHoras.objects.create(employee_id=p.tangerino_employee_id, usuario=p, nome=p.full_name, saldo_minutos=-754,
                              periodo_inicio=segunda, periodo_fim=domingo, sincronizado_em=timezone.now())

SEM = f'semana={segunda:%Y-%m-%d}'
PER = f'de={segunda:%Y-%m-%d}&ate={domingo:%Y-%m-%d}'


def html(c, url):
    r = c.get(url)
    return r.status_code, (r.content.decode() if r.status_code == 200 else '')


print('== GERENTE: AS QUATRO TELAS, SÓ A LOJA DELE ==')
s, h = html(c_ger, '/ponto/equipe/')
t('ponto da equipe abre com a loja dele', s == 200 and 'Zzana Tangerino' in h, s)
t('e sem ninguém de outra loja', 'Zzcarla' not in h and 'Zzdogrupo' not in h and 'LOJA ZZ BETA' not in h)
s, h = html(c_ger, f'/ponto/equipe/?setor={beta.pk}')
t('pedir outra loja na URL devolve a dele', s == 200 and 'Zzana Tangerino' in h and 'Zzcarla' not in h)
s, h = html(c_ger, '/ponto/equipe/?setor=__sem__')
t('pedir "sem setor" também', s == 200 and 'Zzana Tangerino' in h and 'Zzcarla' not in h)
t('não oferece "Todos os setores"', 'Todos os setores' not in h)

for q in ('', f'&setor={beta.pk}', f'&usuario={carla.pk}', f'&setor={beta.pk}&usuario={carla.pk}'):
    s, h = html(c_ger, f'/ponto/relatorio/?{PER}{q}')
    t(f'relatório só com a loja dele ({q or "sem filtro"})', s == 200 and 'Zzana' in h and 'Zzcarla' not in h
      and 'LOJA ZZ BETA' not in h, (s, 'Zzana' in h, 'Zzcarla' in h))
s, h = html(c_ger, f'/ponto/relatorio/?{PER}&usuario={ana.pk}')
t('filtra uma pessoa da loja dele', s == 200 and f'value="{ana.pk}" selected' in h)
from openpyxl import load_workbook
for q in ('', f'&setor={beta.pk}&usuario={carla.pk}'):
    r = c_ger.get(f'/ponto/relatorio.xlsx?{PER}{q}') if q else c_ger.get(f'/ponto/relatorio.xlsx?{PER}')
    texto = '\n'.join(str(v) for linha in load_workbook(io.BytesIO(r.content)).active.iter_rows(values_only=True)
                      for v in linha if v) if r.status_code == 200 else ''
    t(f'Excel só com a loja dele ({"outra na URL" if q else "sem filtro"})', 'Zzana' in texto and 'Zzcarla' not in texto
      and 'BETA' not in texto, (r.status_code, texto[:200]))

s, h = html(c_ger, f'/ponto/faltas/?{SEM}')
t('faltas da semana: a falta da Ana', s == 200 and 'Zzana' in h and 'LOJA ZZ ALFA' in h, s)
t('sem outra loja, sem a mensagem geral do DP e sem os envios das outras', 'Zzcarla' not in h and 'BETA' not in h
  and 'Mensagem geral do DP' not in h and '22 falta(s)' not in h)
t('vê os envios da loja dele', '11 falta(s)' in h)
t('sem configurar nem enviar', 'name="secao"' not in h)
antes = EnvioAlertaFaltas.objects.count()
c_ger.post('/ponto/faltas/', {'secao': 'enviar', 'semana': f'{segunda:%Y-%m-%d}', 'para': 'todos'})
c_ger.post('/ponto/faltas/', {'secao': 'config', 'ativo': 'on', 'orientacao': 'zz'})
t('POST do gerente não envia nem muda a configuração', EnvioAlertaFaltas.objects.count() == antes
  and AlertaFaltasConfig.get().orientacao != 'zz')

conta = lambda loja, faltas: {'previsto': 8 * 3600 * 20, 'faltou': 3600 * 8, 'dias_previstos': 20, 'trabalhados': 19,  # noqa: E731
                              'faltas': faltas, 'esquecimentos': 0, 'corretos': 19, 'ajustes': 0, 'loja_id': loja.pk}
with mock.patch.object(assiduidade_svc, 'mes', lambda *a, **k: {ana.pk: conta(alfa, 1), carla.pk: conta(beta, 70)}):
    for q in ('', f'?setor={beta.pk}'):
        s, h = html(c_ger, f'/ponto/assiduidade/{q}')
        t(f'assiduidade só da loja dele ({q or "sem filtro"})', s == 200 and 'Zzana' in h and 'Zzcarla' not in h and 'BETA' not in h, s)
        t('e o resumo do topo soma só a loja, não a rede', '71 falta(s)' not in h and '1 falta(s)' in h and 'Rede inteira' not in h
          and 'Rede, mês a mês' not in h)
    s, h = html(c_chefe, '/ponto/assiduidade/')
    t('o SUPERADMIN continua com a rede', s == 200 and 'Zzcarla' in h and '71 falta(s)' in h and 'Rede inteira' in h)

print('\n== MENU ==')
s, h = html(c_ger, '/ponto/')
t('o gerente vê os quatro atalhos no Ponto', s == 200 and all(f'href="/ponto/{x}/"' in h for x in ('equipe', 'faltas', 'assiduidade', 'relatorio')))
t('sem Vínculos nem Férias da equipe', '/ponto/vinculos/' not in h and '/ferias/equipe/' not in h)
s, h = html(c_ana, '/ponto/')
t('o vendedor não vê nenhum deles', s == 200 and not any(f'href="/ponto/{x}/"' in h for x in ('equipe', 'faltas', 'assiduidade', 'relatorio')))

print('\n== QUEM MAIS ENTRA (E QUEM NÃO) ==')
s, h = html(c_grupo, '/ponto/equipe/')
t('gerente pelo grupo GERENTES, sem cargo, vê a loja dele', s == 200 and 'Zzcarla' in h and 'Zzana' not in h, s)
for nome, c in (('vendedor', c_ana), ('recepcionista', c_rita), ('gerente que não está em loja', c_fora)):
    t(f'{nome}: as quatro telas e o Excel fechados', all(c.get(u).status_code == 302 for u in (
        '/ponto/equipe/', '/ponto/faltas/', '/ponto/assiduidade/', '/ponto/relatorio/', '/ponto/relatorio.xlsx')))
s, h = html(c_chefe, f'/ponto/relatorio/?{PER}')
t('SUPERADMIN: a rede inteira', s == 200 and 'Zzana' in h and 'Zzcarla' in h)
s, h = html(c_folha, f'/ponto/relatorio/?{PER}')
t('quem gere a Folha de Ponto não perde a rede por ser gerente', s == 200 and 'Zzcarla' in h)
s, h = html(c_ger, '/ponto/folhas/?usuario=%d' % ana.pk)
t('a folha de outra pessoa continua fechada para o gerente', 'Zzana' not in h)
t('vínculos e configuração continuam fechados', c_ger.get('/ponto/vinculos/').status_code == 302
  and c_ger.get('/ponto/configuracao/').status_code == 302)

print('\n== BANCO DE HORAS: O VENDEDOR NÃO VÊ ==')
SALDO = ('Previsto x realizado', 'Diferença', 'abaixo do previsto', 'faltam ', 'Tinha que ter trabalhado', 'banco de horas')
s, h = html(c_ana, '/ponto/')
t('/ponto/: as batidas continuam', s == 200 and '08:00' in h and 'Esta semana' in h)
t('/ponto/: sem saldo nem diferença', not any(x in h for x in SALDO), [x for x in SALDO if x in h])
s, h = html(c_ger, '/ponto/')
t('o gerente continua vendo o dele', 'Previsto x realizado' in h and 'Diferença' in h)
s, h = html(c_rita, '/ponto/')
t('quem não é vendedor também', 'Previsto x realizado' in h and 'Diferença' in h)

for p in (ana, gerente):
    FolhaPonto.objects.create(user=p, month=11, year=2026, uploaded_by=chefe, total_trabalhadas='160:00',
                              total_previstas='176:00', total_saldo='-16:34', saldo_anterior='-02:21', saldo_acumulado='-18:55')
f_ana, f_ger = FolhaPonto.objects.get(user=ana), FolhaPonto.objects.get(user=gerente)
VALORES = ('-16:34', '-02:21', '-18:55')
s, h = html(c_ana, '/folha-ponto/')
t('Folha de Ponto (lista): horas sim, saldo não', s == 200 and '160:00' in h and '-16:34' not in h and 'Saldo' not in h, s)
s, h = html(c_ana, f'/folha-ponto/{f_ana.pk}/')
t('Folha de Ponto (detalhe): sem saldo, anterior e acumulado', s == 200 and '160:00' in h and not any(v in h for v in VALORES)
  and 'Saldo' not in h, s)
s, h = html(c_ger, f'/folha-ponto/{f_ger.pk}/')
t('o gerente vê os três na dele', s == 200 and all(v in h for v in VALORES))
s, h = html(c_folha, f'/folha-ponto/{f_ana.pk}/')
t('quem gere a folha vê o saldo do vendedor', s == 200 and '-18:55' in h)

print('\n== ASSISTENTE ==')


def consulta(u, **args):
    try:
        return ferramentas_ponto._ponto_consultar(User.objects.get(pk=u.pk), args)
    except ferramentas_ponto.Invalido as exc:
        return f'RECUSA {exc}'


r = consulta(ana, o_que='banco_horas')
t('vendedor: banco de horas recusado, sem número', r.startswith('RECUSA') and '12:34' not in r, r)
t('pelos apelidos também', consulta(ana, o_que='saldo').startswith('RECUSA'))
t('gerente: o dele', '12:34' in consulta(gerente, o_que='banco_horas'))
t('gerente: não o de todos', consulta(gerente, o_que='banco_horas', todos=True).startswith('RECUSA'))
for o in ('periodo', 'folha'):
    r = consulta(ana, o_que=o, de=(hoje - timedelta(days=5)).isoformat())
    t(f'vendedor: {o} com as batidas e sem saldo', '08:00' in r and 'saldo' not in r and 'diferença' not in r and 'previsto 1' not in r, r)
r = consulta(gerente, o_que='periodo', de=(hoje - timedelta(days=5)).isoformat())
t('gerente: período com saldo', 'saldo' in r and 'diferença' in r, r)
t('minhas folhas de ponto: sem saldo para o vendedor', '-16:34' not in ferramentas._minhas_folhas_ponto(ana, {})
  and '11/2026' in ferramentas._minhas_folhas_ponto(ana, {}))
t('e com saldo para o gerente', '-16:34' in ferramentas._minhas_folhas_ponto(gerente, {}))
r = consulta(gerente, o_que='equipe', setor_id=beta.pk)
t('gerente: equipe só da loja dele', 'Zzana' in r and 'Zzcarla' not in r and 'Zzdogrupo' not in r, r)
r = consulta(gerente, o_que='relatorio', de=segunda.isoformat(), ate=domingo.isoformat(), setor_id=beta.pk, usuario_id=carla.pk)
t('gerente: relatório só da loja dele', 'Zzana' in r and 'Zzcarla' not in r, r)
t('vendedor: equipe e relatório recusados', consulta(ana, o_que='equipe').startswith('RECUSA')
  and consulta(ana, o_que='relatorio').startswith('RECUSA'))

print('\n== APLICATIVO ==')
B = '/api/mobile/v1'


def app(u):
    r = Client().post(f'{B}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'plataforma': 'android'},
                      content_type='application/json')
    return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')


a_ger, a_ana, a_chefe = app(gerente), app(ana), app(chefe)
p = a_ger.get(f'{B}/m/ponto/gestao/').json()
t('gerente: papéis de equipe, relatório, faltas e assiduidade', all(p[k] for k in ('equipe', 'relatorio', 'faltas', 'assiduidade'))
  and not any(p[k] for k in ('configura_faltas', 'ferias_equipe', 'administracao', 'escolhe_pessoa')), p)
p = a_ana.get(f'{B}/m/ponto/gestao/').json()
t('vendedor: nenhum deles', not any(p[k] for k in ('equipe', 'relatorio', 'faltas', 'assiduidade')))
for url in (f'equipe/?setor={beta.pk}', f'relatorio/?{PER}&setor={beta.pk}&usuario={carla.pk}', f'faltas/?{SEM}'):
    r = a_ger.get(f'{B}/m/ponto/{url}')
    corpo = r.content.decode()
    t(f'gerente: {url.split("/")[0]} só da loja dele', r.status_code == 200 and 'Zzana' in corpo and 'Zzcarla' not in corpo
      and 'BETA' not in corpo, corpo)
    t(f'vendedor: {url.split("/")[0]} 403', a_ana.get(f'{B}/m/ponto/{url}').status_code == 403)
with mock.patch.object(assiduidade_svc, 'mes', lambda *a, **k: {ana.pk: conta(alfa, 1), carla.pk: conta(beta, 70)}):
    j = a_ger.get(f'{B}/m/ponto/assiduidade/?setor={beta.pk}').json()
t('gerente: assiduidade só da loja dele', [x['nome'] for x in j['lojas']] == ['LOJA ZZ ALFA'] and j['rede'][0]['faltas'] == 1, j['lojas'])
j = a_ger.get(f'{B}/m/ponto/relatorio/?{PER}&setor={beta.pk}&usuario={carla.pk}').json()
r = Client().get(j['excel'].split('testserver', 1)[1])
corpo = b''.join(r.streaming_content)
texto = '\n'.join(str(v) for linha in load_workbook(io.BytesIO(corpo)).active.iter_rows(values_only=True) for v in linha if v)
t('gerente: o Excel do aplicativo só da loja dele', 'Zzana' in texto and 'Zzcarla' not in texto, texto[:200])

j = a_ana.get(f'{B}/m/ponto/marcacoes/').json()
t('vendedor: marcações com as batidas', j['dias'] and any(d['eventos'] for d in j['dias']) and j['semana']['feito'], j)
t('vendedor: sem saldo, diferença nem previsto somado', all(j[k][c] is None for k in ('semana', 'periodo')
  for c in ('previsto', 'diferenca', 'diferenca_segundos')) and all(d['diferenca_segundos'] is None for d in j['dias']))
j = a_ger.get(f'{B}/m/ponto/marcacoes/').json()
t('gerente: com o saldo dele', j['periodo']['diferenca_segundos'] is not None)
j = a_ana.get(f'{B}/m/ponto/folha-mes/').json()
t('vendedor: folha do mês sem saldo', j['totais'] and j['totais']['diferenca'] is None and j['totais']['previsto'] is None
  and j['totais']['diferenca_segundos'] is None and all(d['diferenca_segundos'] is None for d in j['dias']), j['totais'])
