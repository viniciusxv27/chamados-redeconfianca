"""Missão Guardião — Ciclo 1 (dez/2026 a mar/2027), conforme "Missao Guardiao.pptx" (16/12/2026).

Pesos e as 11 missões; novembro segue com as regras antigas; Recuperação pelas divergências regularizadas;
Segurança de Estoque com dois índices; fotos da Organização de Loja; Assiduidade pelo ponto; demandas do gerente
na agenda; desempate, Top 3, jornada do ciclo, fechamento e homologação. Roda num sqlite descartável.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

# Banco e arquivos descartáveis: nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-guardiao-c1-'))
(PASTA / 'zz_guardiao_c1_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gc1'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-gc1-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_guardiao_c1_settings'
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


print('Regras')
r = calc()
t('11 missões numeradas de 1 a 11', [m['numero'] for m in r['missoes']] == list(range(1, 12)))
t('pesos do PDF', [m['maximo'] for m in r['missoes']] == [5, 5, 5, 5, 20, 10, 10, 10, 10, 10, 10])
t('pilares 20/40/40 e cada um soma as missões', all(sum(m['maximo'] for m in p['missoes']) == p['maximo'] for p in r['pilares'])
  and [p['maximo'] for p in r['pilares']] == [20, 40, 40])
t('nomes do PDF', [m['nome'] for m in r['missoes']] == [
    'Vini Renova e Renova SAP', 'CheckLojas Mensal', 'Ideias de Melhoria e Boas Práticas', 'Desenvolvimento e Capacitação',
    'Contagem LVUT e EXPO', 'Recuperação LVUT e EXPO', 'Proteção Fiscal', 'Gestão da Agenda Semanal',
    'Segurança de Estoque', 'Organização de Loja', 'Assiduidade do Guardião'])
nov = calc(mes='2026-11')
t('novembro continua com 9 missões e os pesos antigos', [m['maximo'] for m in nov['missoes']] == [5, 5, 5, 5, 20, 10, 10, 20, 20])
t('níveis: 84,99 Avançada, 85 Cumprida, 99,99 Cumprida, 100 Excelência', [g.nivel(x)['nome'] for x in (0, 84.99, 85, 99.99, 100)]
  == ['Missão Avançada', 'Missão Avançada', 'Missão Cumprida', 'Missão Cumprida', 'Missão de Excelência'])

print('Recuperação')
t('sem divergência = 10', pts(calc(), 'recuperacao') == 10)
c1 = ContagemEstoque.objects.create(loja=gloria, categoria='SMARTPHONES', data=dt.date(2026, 12, 2), divergencias=4, itens_contados=100)
t('4 divergências em aberto = 0 (não é mais pela proporção do contado)', pts(calc(), 'recuperacao') == 0, pts(calc(), 'recuperacao'))
itens = [DivergenciaLVUT.objects.create(contagem=c1, tipo='FALTA', codigo=str(n)) for n in range(4)]
itens[0].resolvida_em = aware(dt.date(2026, 12, 10))
itens[0].save()
t('1 de 4 itens resolvido = 2,5, sem esperar o último', pts(calc(), 'recuperacao') == 2.5, pts(calc(), 'recuperacao'))
DivergenciaLVUT.objects.filter(pk=itens[1].pk).update(resolvida_em=aware(dt.date(2027, 1, 2)))
t('item resolvido depois do mês não conta', pts(calc(hoje=DEPOIS), 'recuperacao') == 2.5)
t('mês fechado com pendência = não cumprida', calc(hoje=DEPOIS)['por_chave']['recuperacao']['status'] == 'perdida')
ContagemEstoque.objects.filter(pk=c1.pk).update(regularizada_em=aware(dt.date(2026, 12, 20)))
t('contagem regularizada no mês = 10', pts(calc(hoje=DEPOIS), 'recuperacao') == 10)

print('LVUT: em dezembro/2026 só vale a última')
from rotina_adm.models import DivergenciaLVUT  # noqa: E402,F401

V30 = dt.date(2026, 12, 30)
antes = list(ContagemEstoque.objects.filter(loja=gloria).values_list('pk', flat=True))
conta = lambda cat, dia, div=0: ContagemEstoque.objects.create(loja=gloria, categoria=cat, data=dt.date(2026, 12, dia), divergencias=div, itens_contados=50)  # noqa: E731
conta('PELICULAS', 3), conta('PELICULAS', 10), conta('ELETRONICOS', 21)
r = calc(hoje=V30)['por_chave']['lvut']
t('contagem de antes do dia 22 não vale nem tira ponto', (r['pontos'], r['conquistadas'], r['pendentes'], r['perdidas'], r['total_contagens']) == (0, 0, 4, 0, 4), r['resumo'])
conta('PELICULAS', 22), conta('ELETRONICOS', 30)
presa = conta('SIMCARD', 28, 7)
r = calc(hoje=V30)['por_chave']['lvut']
t('cada categoria da última janela vale 5', (r['pontos'], r['conquistadas'], r['bloqueadas'], r['pendentes']) == (10, 2, 1, 1), (r['pontos'], r['resumo']))
t('a grade só tem a janela de 22 a 31', [(x['de'].day, x['ate'].day) for x in r['grade'][0]['celulas']] == [(22, 31)] and {c['pontos'] for c in r['grade']} == {'5', '0'})
ContagemEstoque.objects.filter(pk=presa.pk).update(regularizada_em=aware(V30))
conta('SMARTPHONES', 31)
r = calc(hoje=dt.date(2026, 12, 31))
t('as quatro = 20 pontos', r['por_chave']['lvut']['pontos'] == 20 and r['por_chave']['lvut']['status'] == 'cumprida')
t('na agenda sai o cartão das janelas de antes', [c['titulo'] for c in r['cartoes'] if c['titulo'].startswith('Contagem LVUT')] == ['Contagem LVUT — janela 4 (22/12 a 31/12)'])
t('a Recuperação segue com o mês inteiro', r['por_chave']['recuperacao']['div_total'] == 11, r['por_chave']['recuperacao']['resumo'])
with DataFalsa(V30):
    h = cl['ana'].get('/rotina-adm/guardiao/lvut/').content.decode()
t('a tela diz que só vale a última', 'Neste mês só vale a última contagem de cada categoria, feita de 22 a 31/12: 5 pontos cada uma.' in h and 'mg-janelas uma' in h and '01–07/12' not in h)
r = calc(mes='2027-01', hoje=dt.date(2027, 1, 10))['por_chave']['lvut']
t('janeiro volta às quatro janelas de 1,25', len(r['janelas']) == 4 and r['total_contagens'] == 16 and not r.get('so_a_ultima') and g.por_contagem_txt(dt.date(2027, 1, 1)) == '1,25 ponto')
ContagemEstoque.objects.filter(loja=gloria).exclude(pk__in=antes).delete()

print('Segurança de Estoque')
lanc = LancamentoGuardiao.objects.create(loja=gloria, competencia=DEZ, missao='ESTOQUE_TOTAL', data=HOJE, valor=D('90'))
r = calc()['por_chave']['estoque_total']
t('sem o índice dos chips = 0 e diz o que falta', r['pontos'] == 0 and 'chips' in r['resumo'] and r['status'] == 'pendente', r['resumo'])
for chips, demais, espera in (('95', '80', 10), ('94.99', '100', 0), ('100', '79.99', 0), ('100', '100', 10)):
    LancamentoGuardiao.objects.filter(pk=lanc.pk).update(valor_chips=D(chips), valor=D(demais))
    t(f'chips {chips}% e demais {demais}% = {espera}', pts(calc(), 'estoque_total') == espera)

print('Agenda')
i1 = ItemChecklist.objects.create(loja=gloria, titulo='Abrir', ordem=1)
ItemChecklist.objects.filter(pk=i1.pk).update(criado_em=aware(dt.date(2026, 11, 1)))
for d in (1, 2, 3):
    m = MarcacaoChecklist.objects.create(item=i1, data=dt.date(2026, 12, d), feito_por=ana)
    MarcacaoChecklist.objects.filter(pk=m.pk).update(feito_em=aware(dt.date(2026, 12, d)))
v = dt.date(2026, 12, 5)
r = calc(hoje=v)['por_chave']['agenda']
t('3 de 4 no prazo vale 7,5 de 10', r['pontos'] == 7.5, (r['pontos'], r['resumo']))
MissaoAgenda.objects.create(pessoa=ana, criado_por=ana, titulo='minha', prazo=dt.date(2026, 12, 2))
t('missão que a própria pessoa inclui não muda a nota', calc(hoje=v)['por_chave']['agenda']['pontos'] == 7.5)
d1 = MissaoAgenda.objects.create(pessoa=ana, criado_por=gil, titulo='do gerente', prazo=dt.date(2026, 12, 2), status='CUMPRIDA',
                                 cumprida_em=aware(dt.date(2026, 12, 2)))
r = calc(hoje=v)['por_chave']['agenda']
t('demanda do gerente cumprida no prazo conta (4 de 5 = 8)', r['pontos'] == 8, (r['pontos'], r['detalhe']))
MissaoAgenda.objects.filter(pk=d1.pk).update(cumprida_em=aware(dt.date(2026, 12, 4)))
t('demanda cumprida depois do prazo entra só no previsto (3 de 5 = 6)', calc(hoje=v)['por_chave']['agenda']['pontos'] == 6)
MissaoAgenda.objects.create(pessoa=ana, criado_por=gil, titulo='futura', prazo=dt.date(2026, 12, 20))
t('demanda com prazo por vencer não tira ponto', calc(hoje=v)['por_chave']['agenda']['pontos'] == 6)

print('Assiduidade')


def linha(u, dia, previsto=28800, trabalhado=28800, pend=()):
    return {'usuario': u, 'data': dia, 'previsto_segundos': previsto, 'trabalhado_segundos': trabalhado, 'pendencias': list(pend)}


D_ = [dt.date(2026, 12, n) for n in range(1, 12)]
linhas = [linha(ana, D_[0]), linha(ana, D_[1], trabalhado=28800 - 600), linha(ana, D_[2], trabalhado=28800 - 1200),
          linha(ana, D_[3], trabalhado=0, pend=['Não houve nenhuma batida no dia']),
          linha(ana, D_[4], trabalhado=14400, pend=['Faltou a 4ª batida (saída)']),
          linha(ana, D_[5], previsto=0, trabalhado=3600)]
c = gp.contar_linhas(linhas)[ana.pk]
t('dias elegíveis sem o abonado', c['elegiveis'] == 5, c)
t('falta e dia cumprido', c['cumpridos'] == 4 and c['faltas'] == [D_[3]])
t('atraso e batida esquecida são presença: a pontualidade saiu', set(c) == {'motivo', 'elegiveis', 'cumpridos', 'faltas'}, c)
t('sem cadastro de ponto: 0 com aviso', calc(caio)['por_chave']['assiduidade']['pontos'] == 0
  and 'Sem cadastro de ponto' in calc(caio)['por_chave']['assiduidade']['aviso'])
t('ponto não sincronizado: 0 com aviso', 'ainda não foi sincronizado' in calc(bia)['por_chave']['assiduidade']['aviso'],
  calc(bia)['por_chave']['assiduidade'])


def bate(eid, u, dia, saida=(17, 0)):
    if not MarcacaoPonto.objects.filter(employee_id=eid, data=dia).exists():
        a, b, c_, d = aware(dia, 8), aware(dia, 12), aware(dia, 13), aware(dia, *saida)
        MarcacaoPonto.objects.create(employee_id=eid, usuario=u, nome=u.first_name, data=dia, entrada1=a, saida1=b, entrada2=c_,
                                     saida2=d, total_segundos=int((b - a + (d - c_)).total_seconds()), previsto_segundos=28800,
                                     sincronizado_em=timezone.now())


from django.core.cache import cache
for n in (1, 2, 3, 4):
    bate(101, ana, dt.date(2026, 12, n), (16, 0) if n == 4 else (17, 0))
CoberturaPonto.objects.create(employee_id=101, desde=dt.date(2026, 11, 1), ate=dt.date(2027, 1, 4))
CoberturaPonto.objects.create(employee_id=102, desde=dt.date(2026, 11, 1), ate=dt.date(2027, 1, 4))
cache.clear()
r = calc(hoje=dt.date(2026, 12, 5))['por_chave']['assiduidade']
t('pelo ponto: 4 de 4 presentes = 10, mesmo com um dia de saída antecipada', r['pontos'] == 10 and r['resumo'] == '4 de 4 dias presentes (100%).', (r['pontos'], r['resumo']))
with mock.patch.object(gp, 'contar', lambda ps, *a: {p.pk: {**gp._vazio(), 'elegiveis': 20, 'cumpridos': 18, 'faltas': [D_[1], D_[2]]} for p in ps}):
    r = calc()['por_chave']['assiduidade']
    t('18 de 20 dias = 9', r['pontos'] == 9 and r['pct'] == 90 and r['status'] == 'parcial', (r['pontos'], r['resumo']))
    with DataFalsa(HOJE):
        h = cl['ana'].get('/rotina-adm/guardiao/missoes/').content.decode()
    t('a tela mostra as faltas e não fala mais em pontualidade', 'Dias sem nenhuma batida' in h and '02/12, 03/12' in h and 'ontualidade' not in h and 'saída antecipada' not in h)
t('avisa que a apuração está a validar', 'RH, DP e Jurídico' in r['aviso'])
r = calc(bia, hoje=dt.date(2026, 12, 5))['por_chave']['assiduidade']
t('ponto em dia e nenhum dia de trabalho (férias): pontuação integral', r['pontos'] == 10, r)
t('dia 1º: nada fechado ainda, nada a descontar', calc(hoje=DEZ)['por_chave']['assiduidade']['pontos'] == 10)

from core.models import Notification as AvisoSino  # noqa: E402

print('Organização de Loja')
URL = '/rotina-adm/guardiao/'
with DataFalsa(HOJE):
    t('sem foto = 0, pendente', pts(calc(), 'organizacao') == 0 and calc()['por_chave']['organizacao']['status'] == 'pendente')
    resp = cl['ana'].post(URL + 'foto/', {'acao': 'enviar', 'ambiente': 'LOJA', 'fotos': [foto(), foto()]})
    t('a loja envia duas fotos', EvidenciaGuardiao.objects.filter(loja=gloria, ambiente='LOJA').count() == 2, msgs(resp))
    e = EvidenciaGuardiao.objects.first()
    with Image.open(e.foto.open()) as im:
        t('a foto sobe em JPEG e menor', im.format == 'JPEG' and max(im.size) == 2000 and e.foto.name.endswith('.jpg'), (im.format, im.size))
    t('só a loja não completa', pts(calc(), 'organizacao') == 0 and calc()['por_chave']['organizacao']['status'] == 'parcial')
    cl['ana'].post(URL + 'foto/', {'acao': 'enviar', 'ambiente': 'ESTOQUE', 'fotos': [foto()]})
    r = calc()['por_chave']['organizacao']
    t('loja e estoque no prazo = 10, aguardando aprovação', r['pontos'] == 10 and 'aguardando' in r['resumo'], r['resumo'])
    resp = cl['ana'].post(URL + 'foto/', {'acao': 'enviar', 'ambiente': 'LOJA', 'fotos': [SimpleUploadedFile('a.jpg', b'nada')]})
    t('arquivo que não é foto é recusado', 'não é uma foto' in msgs(resp) and EvidenciaGuardiao.objects.count() == 3)
    resp = cl['ana'].post(URL + 'foto/', {'acao': 'enviar', 'ambiente': 'LOJA', 'fotos': [foto(tamanho=(20, 20)) for _ in range(9)]})
    t('até 10 fotos por ambiente', 'até 10 fotos' in msgs(resp) and EvidenciaGuardiao.objects.count() == 3)
    est = EvidenciaGuardiao.objects.get(ambiente='ESTOQUE')
    cl['ana'].post(URL + 'foto/', {'acao': 'aprovar', 'foto': est.id})
    est.refresh_from_db()
    t('a loja não avalia a própria foto', est.status == 'PENDENTE')
    resp = cl['gil'].post(URL + 'foto/', {'acao': 'reprovar', 'foto': est.id, 'pessoa': ana.id})
    est.refresh_from_db()
    t('reprovar exige o motivo', est.status == 'PENDENTE' and 'motivo' in msgs(resp))
    n_av = AvisoSino.objects.filter(user=ana).count()
    resp = cl['gil'].post(URL + 'foto/', {'acao': 'reprovar', 'foto': est.id, 'motivo': 'caixas no corredor', 'pessoa': ana.id})
    est.refresh_from_db()
    av = AvisoSino.objects.filter(user=ana).order_by('-id').first()
    t('o ADM recebe a reprovação com a observação', AvisoSino.objects.filter(user=ana).count() == n_av + 1 and 'caixas no corredor' in av.message
      and 'O ADM foi avisado' in msgs(resp), (av and av.message, msgs(resp)))
    h_ = cl['ana'].get(URL + 'missoes/').content.decode()
    t('e a observação aparece na tela da loja', 'caixas no corredor' in h_)
    h_ = cl['gil'].get(URL + f'missoes/?pessoa={ana.id}').content.decode()
    t('quem avalia tem o campo de observação ao lado de Aprovar e Reprovar', 'Observação para o ADM' in h_ and 'name="motivo"' in h_)
    t('estoque só com foto reprovada tira os pontos', est.status == 'REPROVADA' and pts(calc(), 'organizacao') == 0)
    resp = cl['ana'].post(URL + 'foto/', {'acao': 'excluir', 'foto': est.id})
    t('foto avaliada não se apaga', EvidenciaGuardiao.objects.filter(pk=est.id).exists())
    resp = cl['bia'].post(URL + 'foto/', {'acao': 'excluir', 'foto': e.id})
    t('outra loja não apaga', EvidenciaGuardiao.objects.filter(pk=e.id).exists())
    cl['ana'].post(URL + 'foto/', {'acao': 'enviar', 'ambiente': 'ESTOQUE', 'fotos': [foto()]})
    t('nova foto no prazo devolve os pontos', pts(calc(), 'organizacao') == 10)
    novo = EvidenciaGuardiao.objects.filter(ambiente='ESTOQUE', status='PENDENTE').get()
    cl['gil'].post(URL + 'foto/', {'acao': 'aprovar', 'foto': novo.id, 'motivo': 'ficou ótimo', 'pessoa': ana.id})
    novo.refresh_from_db()
    av = AvisoSino.objects.filter(user=ana).order_by('-id').first()
    t('aprovar também leva a observação ao ADM', novo.status == 'APROVADA' and novo.motivo == 'ficou ótimo' and 'ficou ótimo' in av.message, av and av.message)
    t('aprovação do estoque: 1 de 2 = 50%', calc()['por_chave']['organizacao']['aprovacao'] == 50)
    caminho = e.foto.path
    cl['ana'].post(URL + 'foto/', {'acao': 'excluir', 'foto': e.id})
    t('excluir tira o registro e o arquivo', not EvidenciaGuardiao.objects.filter(pk=e.id).exists() and not os.path.exists(caminho))
    t('novembro não tem Organização de Loja', 'dezembro/2026' in msgs(cl['ana'].post(
        URL + 'foto/', {'acao': 'enviar', 'ambiente': 'LOJA', 'mes': '2026-11', 'fotos': [foto()]})))
with DataFalsa(DEPOIS):
    resp = cl['ana'].post(URL + 'foto/', {'acao': 'enviar', 'ambiente': 'LOJA', 'mes': '2026-12', 'fotos': [foto()]})
    t('depois do mês o envio fecha', 'já fechou' in msgs(resp))
    resp = cl['bia'].post(URL + 'foto/', {'acao': 'enviar', 'ambiente': 'XX', 'fotos': [foto()]})
    t('ambiente inválido é recusado', not EvidenciaGuardiao.objects.filter(loja=serra).exists())
    t('foto inexistente dá 404', cl['ana'].post(URL + 'foto/', {'acao': 'excluir', 'foto': 'abc'}).status_code == 404)

print('Lançamento do estoque pela tela')
with DataFalsa(HOJE):
    resp = cl['gil'].post(URL + 'lancar/', {'acao': 'estoque_total', 'valor': '90', 'pessoa': bia.id})
    t('sem os chips é recusado', 'dois índices' in msgs(resp) and not LancamentoGuardiao.objects.filter(loja=serra).exists())
    cl['gil'].post(URL + 'lancar/', {'acao': 'estoque_total', 'valor': '81,5', 'valor_chips': '96', 'pessoa': bia.id})
    l = LancamentoGuardiao.objects.filter(loja=serra).first()
    t('grava os dois índices', l and (l.valor, l.valor_chips) == (D('81.50'), D('96.00')) and pts(calc(bia), 'estoque_total') == 10)
    resp = cl['gil'].post(URL + 'lancar/', {'acao': 'estoque_total', 'valor': 'NaN', 'valor_chips': '96', 'pessoa': bia.id})
    t('NaN é recusado', 'dois índices' in msgs(resp))
    cl['gil'].post(URL + 'lancar/', {'acao': 'estoque_total', 'valor': '88', 'pessoa': bia.id, 'mes': '2026-11'})
    t('novembro continua com um índice só', LancamentoGuardiao.objects.filter(loja=serra, competencia=dt.date(2026, 11, 1), valor=88).exists())

print('Ranking, Top 3 e ciclo')


def guardado(u, total, aprov=None):
    return {'id': u.id, 'nome': u.get_full_name(), 'loja': u.sector.name, 'total': total, 'aprovacao': aprov,
            'pilares': {'PREVENIR': 0, 'PROTEGER': 0, 'GARANTIR': 0}}


por_id = {u.id: u for u in (ana, bia, caio)}
ls = g._linhas([guardado(ana, 90, 50), guardado(bia, 90, 100), guardado(caio, 90)], por_id)
t('desempate pela aprovação das fotos do estoque', [l['pessoa'] for l in ls] == [bia, ana, caio])
ls = g._linhas([guardado(ana, 84.99), guardado(bia, 85), guardado(caio, 100)], por_id)
pod = g.podio(ls, DEZ)
t('Top 3 só com 85 ou mais', [l['pessoa'] for l in pod] == [caio, bia])
t('prêmios 300 + broche e 200', pod[0]['premio'] == {'confiancas': 300, 'extra': 'Broche de Destaque'} and pod[1]['premio']['confiancas'] == 200)
t('novembro mantém os 3 primeiros', len(g.podio(ls, dt.date(2026, 11, 1))) == 3)
t('Ciclo 1 vai de dezembro a março', [m.month for m in g.ciclo_de(dt.date(2027, 2, 1))[1]] == [12, 1, 2, 3] and g.ciclo_de(dt.date(2027, 4, 1)) is None)
cache.clear()
b = g.Base(DEZ, FIM, HOJE).preparar([ana, bia, caio])
for p in (ana, bia, caio):
    um = [m['pontos'] for m in calc(p)['missoes']]
    lote = [m['pontos'] for m in g.calcular(p, base=b, com_cartoes=False)['missoes']]
    t(f'lote igual ao individual ({p.first_name})', um == lote, (um, lote))

print('Telas')
with DataFalsa(HOJE):
    for quem, abas in (('ana', ('', 'missoes/', 'lvut/', 'agenda/', 'destaque/')), ('gil', ('', 'missoes/', 'lvut/', 'agenda/', 'destaque/'))):
        for aba in abas:
            for mes in ('', '2026-11'):
                resp = cl[quem].get(URL + aba, {'mes': mes, 'pessoa': ana.id})
                h = resp.content.decode()
                t(f'{quem} abre {aba or "visão"} {mes or "dezembro"}', resp.status_code == 200 and '{%' not in h and '{{' not in h, (resp.status_code, resp.get('Location')))
    h = cl['ana'].get(URL + 'missoes/').content.decode()
    t('a loja vê o envio de fotos e não a avaliação', 'data-fotos' in h and 'value="aprovar"' not in h)
    t('a tela mostra os dois índices do estoque', 'Demais categorias' in h and 'mínimo 95%' in h)
    h = cl['gil'].get(URL + 'missoes/', {'pessoa': ana.id}).content.decode()
    t('quem gere avalia e lança os dois índices', 'value="aprovar"' in h and 'name="valor_chips"' in h)
    h = cl['ana'].get(URL + 'destaque/').content.decode()
    t('destaque mostra prêmios, jornada e bonificação', '300 Confianças + Broche de Destaque' in h and 'data-jornada' in h
      and '25% do salário' in h and '50% do salário' in h)
    t('sem ninguém com 85, diz o mínimo', 'Ainda ninguém chegou aos 85 pontos' in h)
    t('fechamento só para quem gere', 'data-fechamento' not in h and 'data-fechamento' in cl['gil'].get(URL + 'destaque/').content.decode())

print('Fechamento')
with DataFalsa(HOJE):
    resp = cl['gil'].post(URL + 'fechamento/', {'acao': 'validar_dp', 'mes': '2026-12'})
    t('mês aberto não fecha', 'ainda não terminou' in msgs(resp) and not FechamentoGuardiao.objects.exists())
with DataFalsa(DEPOIS):
    resp = cl['ana'].post(URL + 'fechamento/', {'acao': 'validar_dp', 'mes': '2026-12'})
    t('Visualizador não fecha', not FechamentoGuardiao.objects.exists())
    resp = cl['gil'].post(URL + 'fechamento/', {'acao': 'homologar', 'mes': '2026-12'})
    t('sem o DP não homologa', 'pelo DP' in msgs(resp))
    cl['gil'].post(URL + 'fechamento/', {'acao': 'validar_dp', 'mes': '2026-12'})
    resp = cl['gil'].post(URL + 'fechamento/', {'acao': 'homologar', 'mes': '2026-12'})
    t('foto sem avaliação segura a homologação', '1 foto(s)' in msgs(resp), msgs(resp))
    for ev in EvidenciaGuardiao.objects.filter(status='PENDENTE'):
        cl['gil'].post(URL + 'foto/', {'acao': 'aprovar', 'foto': ev.id, 'mes': '2026-12', 'pessoa': ana.id})
    antes = g.ranking_do_mes('2026-12')['linhas']
    resp = cl['gil'].post(URL + 'fechamento/', {'acao': 'homologar', 'mes': '2026-12'})
    f = FechamentoGuardiao.objects.get()
    t('homologa e guarda os três', f.homologado_em and f.homologado_por == gil and len(f.linhas) == 3, msgs(resp))
    t('segunda homologação é recusada', 'já foi homologado' in msgs(cl['gil'].post(URL + 'fechamento/', {'acao': 'homologar', 'mes': '2026-12'})))
    LancamentoGuardiao.objects.filter(loja=serra, competencia=DEZ).update(valor_chips=D('10'))
    cache.clear()
    User.objects.filter(pk=caio.pk).update(is_active=False)
    depois = g.ranking_do_mes('2026-12')['linhas']
    t('o ranking homologado não muda com os dados nem com quem saiu', [(l['pessoa'].id, l['total']) for l in depois]
      == [(l['pessoa'].id, l['total']) for l in antes])
    h = cl['bia'].get(URL, {'mes': '2026-12'}).content.decode()
    t('a tela da pessoa avisa a diferença', 'Este mês foi homologado em' in h and 'homologado' in h)
    resp = cl['gil'].post(URL + 'lancar/', {'acao': 'checklojas', 'mes': '2026-12', 'pessoa': bia.id})
    t('mês homologado não recebe lançamento', 'já foi homologado' in msgs(resp))
    h = cl['gil'].get(URL + 'missoes/', {'mes': '2026-12', 'pessoa': ana.id}).content.decode()
    t('e a tela do mês homologado não oferece lançar nem avaliar', 'name="valor_chips"' not in h and 'value="reprovar"' not in h
      and 'value="remover_checklojas"' not in h)
    ev = EvidenciaGuardiao.objects.filter(status='APROVADA').first()
    cl['gil'].post(URL + 'foto/', {'acao': 'reprovar', 'motivo': 'x', 'foto': ev.id})
    ev.refresh_from_db()
    t('nem avaliação de foto', ev.status == 'APROVADA')
    j = g.jornada_do_ciclo(bia, DEZ)
    t('jornada: dezembro homologado, janeiro em curso, dois a seguir', [(m['homologado'], m['futuro']) for m in j['meses']]
      == [(True, False), (False, False), (False, True), (False, True)], j)
    resp = cl['gil'].get(URL + 'destaque/', {'mes': '2026-12'})
    t('destaque homologado abre', resp.status_code == 200 and 'homologado' in resp.content.decode())
    resp = cl['gil'].post(URL + 'fechamento/', {'acao': 'reabrir', 'mes': '2026-12'})
    t('Gestor não reabre', FechamentoGuardiao.objects.exists())
    cl['sup'].post(URL + 'fechamento/', {'acao': 'reabrir', 'mes': '2026-12'})
    t('SUPERADMIN reabre', not FechamentoGuardiao.objects.exists())
    t('novembro não tem homologação', 'dezembro/2026' in g.homologar(dt.date(2026, 11, 1), sup))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
