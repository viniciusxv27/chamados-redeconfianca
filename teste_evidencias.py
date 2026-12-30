"""Evidências dos sistemas (28/12/2026): toda semana cada colaborador manda o print de um sistema do Acess sorteado.

Pedido: "um quadro de gestão onde os colaboradores mandem print, evidenciando que o sistema está funcionando durante a
semana, de acordo com os sistemas do /access, sendo aleatoriamente sortidos na semana qual enviar" e "o SUPERADMIN deve
escolher quem vai gerenciar e aprovar ou reprovar a evidencia, se for reprovada, deve pedir novamente e abrir um chat".

Banco descartável (sqlite); nada sai para a rede.
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-evid-'))
(PASTA / 'zz_evid_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-evid'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-evid-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_evid_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, timedelta  # noqa: E402

import requests  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402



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


import io  # noqa: E402
from collections import Counter  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from PIL import Image  # noqa: E402

from acess.models import SISTEMAS, Colaborador  # noqa: E402
from core.models import Notification  # noqa: E402
from evidencias import servicos as sv  # noqa: E402
from evidencias.models import Configuracao, Envio, GestorEvidencias, Mensagem, Pedido  # noqa: E402
from users.models import Sector  # noqa: E402

de_ferias = set()
mock.patch('tangerino.ferias.esta_de_ferias', lambda u, hoje=None: {'fim': hoje} if u.pk in de_ferias else None).start()
mock.patch('tangerino.ferias.listar_ferias', lambda *a, **k: []).start()

norte = Sector.objects.create(name='Loja ZZ Norte')
sul = Sector.objects.create(name='Loja ZZ Sul')


def pessoa(login, nome, sobrenome, setor=norte, sistemas=None, **k):
    u = User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='x', first_name=nome,
                                 last_name=sobrenome, sector=setor, **{'hierarchy': 'PADRAO', **k})
    if sistemas is not None:
        Colaborador.objects.create(user=u, nome=f'{nome} {sobrenome}', login='80123', sistemas=sistemas)
    return u


TUDO_OK = {s: 'OK' for s in SISTEMAS}
sa = pessoa('zz.sa', 'Zeca', 'Super', hierarchy='SUPERADMIN', sistemas=TUDO_OK)
gestora = pessoa('zz.ge', 'Gina', 'Gestora', sul, sistemas=TUDO_OK)
outra = pessoa('zz.g2', 'Olga', 'Outra', sul)
ana = pessoa('zz.ana', 'Ana', 'Teste', sistemas=TUDO_OK)
bia = pessoa('zz.bia', 'Bia', 'Parcial', sul, sistemas={'SAP': 'OK', 'NEXT': 'PENDENTE', 'CITRIX': 'BLACKLIST', 'TREINAMENTO': 'OK'})
sem_nada = pessoa('zz.sn', 'Sem', 'Liberado', sistemas={'SAP': 'PENDENTE'})
sem_ficha = pessoa('zz.sf', 'Sem', 'Ficha')
ferias = pessoa('zz.fe', 'Fabi', 'Ferias', sistemas=TUDO_OK)
de_ferias.add(ferias.pk)
inativo = pessoa('zz.in', 'Ivo', 'Inativo', sistemas=TUDO_OK, is_active=False)


def cliente(u):
    c = Client()
    c.force_login(u)
    return c


csa, cge, cou, cana, cbia = (cliente(u) for u in (sa, gestora, outra, ana, bia))
SEG = date(2026, 12, 7)          # uma segunda-feira
TER, SEX, SAB = SEG + timedelta(days=1), SEG + timedelta(days=4), SEG + timedelta(days=5)


def imagem(cor='red', formato='PNG', nome='print.png'):
    b = io.BytesIO()
    Image.new('RGB', (40, 30), cor).save(b, formato)
    return SimpleUploadedFile(nome, b.getvalue(), content_type='image/png')


def erro(f, *a, **k):
    try:
        f(*a, **k)
    except sv.ErroEvidencia as e:
        return str(e)
    return ''


print('== QUEM ESCOLHE OS GESTORES ==')
r = cge.get('/evidencias/quadro/')
t('quem não foi escolhido não abre o quadro', r.status_code in (302, 403))
t('nem a configuração', cge.get('/evidencias/configuracao/').status_code in (302, 403))
t('nem escolhe gestor', cge.post('/evidencias/gestores/adicionar/', {'pessoa': gestora.pk}).status_code in (302, 403) and not GestorEvidencias.objects.exists())
csa.post('/evidencias/gestores/adicionar/', {'pessoa': gestora.pk})
g = GestorEvidencias.objects.filter(user=gestora).first()
t('o SUPERADMIN escolhe quem gerencia', bool(g) and g.liberado_por_id == sa.pk)
t('e a pessoa passa a abrir o quadro', cliente(gestora).get('/evidencias/quadro/').status_code == 200)
t('gestor não mexe na configuração nem na lista de gestores', cliente(gestora).get('/evidencias/configuracao/').status_code in (302, 403)
  and cliente(gestora).post('/evidencias/gestores/adicionar/', {'pessoa': outra.pk}).status_code in (302, 403)
  and GestorEvidencias.objects.count() == 1)

print('== O SORTEIO ==')
t('nasce desligado: a tarefa do dia não sorteia nada', 'deslig' in sv.tarefa_diaria(SEG).lower() and not Pedido.objects.exists())
r = csa.post('/evidencias/configuracao/', {'ativo': '1', 'por_semana': '1', 'dia_sorteio': '1', 'dia_limite': '4',
                                          'sistemas': [s for s in SISTEMAS if s != 'TREINAMENTO'], 'hierarquias': ['PADRAO']})
cfg = Configuracao.atual()
t('o SUPERADMIN liga e define os dias', cfg.ativo and cfg.dia_sorteio == 1 and cfg.dia_limite == 4 and cfg.por_semana == 1, r.status_code)
csa.post('/evidencias/configuracao/', {'ativo': '1', 'por_semana': '1', 'dia_sorteio': '4', 'dia_limite': '1', 'sistemas': ['SAP'], 'hierarquias': ['PADRAO']})
t('prazo antes do sorteio não é aceito', Configuracao.atual().dia_limite == 4 and Configuracao.atual().dia_sorteio == 1)
sv.tarefa_diaria(SEG)
t('antes do dia do sorteio não sorteia', not Pedido.objects.exists())
sv.tarefa_diaria(TER)
ped = {p.colaborador_id: p for p in Pedido.objects.all()}
t('no dia, um sistema para cada participante', set(ped) == {ana.pk, bia.pk, gestora.pk}, sorted(ped))
t('só entre os liberados (OK) da ficha do Acess', ped[bia.pk].sistema == 'SAP')
t('prazo no dia limite da mesma semana', ped[ana.pk].prazo == SEX and ped[ana.pk].semana == SEG)
t('SUPERADMIN, férias, inativo e sem ficha ficam de fora', not {sa.pk, ferias.pk, inativo.pk, sem_ficha.pk, sem_nada.pk} & set(ped))
t('a pessoa é avisada', Notification.objects.filter(user=ana, related_url=f'/evidencias/{ped[ana.pk].pk}/').count() == 1)
sv.tarefa_diaria(TER + timedelta(days=1))
t('rodar de novo na semana não sorteia outra vez', Pedido.objects.count() == 3)
de_ferias.clear()
sv.tarefa_diaria(TER + timedelta(days=2))
t('quem volta de férias no meio da semana entra', Pedido.objects.filter(colaborador=ferias, semana=SEG).count() == 1)
de_ferias.add(ferias.pk)
sv.tarefa_diaria(SAB)
t('depois do prazo não sorteia mais', Pedido.objects.count() == 4)
usados = []
for n in range(1, 12):
    sv.sortear(TER + timedelta(days=7 * n))
usados = list(Pedido.objects.filter(colaborador=ana).values_list('sistema', flat=True))
t('em 12 semanas passa pelos 12 sistemas sem repetir', len(usados) == 12 and len(set(usados)) == 12 and 'TREINAMENTO' not in usados, usados)
sv.sortear(TER + timedelta(days=7 * 12))
t('depois recomeça', Pedido.objects.filter(colaborador=ana).count() == 13)
primeiros = Counter()
for k in range(30):
    primeiros[sv.escolher(list(SISTEMAS), {}, 1)[0]] += 1
t('a escolha é aleatória', len(primeiros) > 3, primeiros)
Pedido.objects.exclude(semana=SEG).delete()

chamadas = []


def solides_fora(*a, **k):
    chamadas.append(1)
    raise RuntimeError('fora do ar')


with mock.patch('tangerino.ferias.listar_ferias', solides_fora):
    gente = [u.pk for u, _s in sv.participantes(Configuracao.atual(), TER)]
t('com a Sólides fora do ar, uma tentativa só e o sorteio segue', len(chamadas) == 1 and ana.pk in gente, len(chamadas))

print('== ENVIAR O PRINT ==')
p = ped[ana.pk]
r = cana.get('/evidencias/')
x = r.content.decode()
t('a pessoa vê o que precisa mandar', r.status_code == 200 and p.sistema in x)
t('e não vê o dos outros', cana.get(f'/evidencias/{ped[bia.pk].pk}/').status_code == 404)
r = cana.post(f'/evidencias/{p.pk}/enviar/', {'arquivo': SimpleUploadedFile('a.png', b'<script>', content_type='image/png')})
t('arquivo que não é imagem é recusado', not Envio.objects.exists())
r = cbia.post(f'/evidencias/{p.pk}/enviar/', {'arquivo': imagem()})
t('ninguém envia no lugar de outro', r.status_code == 404 and not Envio.objects.exists())
r = cana.post(f'/evidencias/{p.pk}/enviar/', {'arquivo': imagem(), 'observacao': 'zz obs'})
p.refresh_from_db()
e1 = Envio.objects.get()
t('o print entra em análise', p.status == Pedido.EM_ANALISE and e1.pedido_id == p.pk and e1.observacao == 'zz obs')
t('o nome guardado é aleatório', 'print' not in e1.arquivo.name)
r = cana.get(f'/evidencias/arquivo/{e1.pk}/')
t('quem enviou abre o print', r.status_code == 200 and r['Content-Type'] == 'image/png')
t('outra pessoa não abre; o gestor abre', cbia.get(f'/evidencias/arquivo/{e1.pk}/').status_code == 404 and cge.get(f'/evidencias/arquivo/{e1.pk}/').status_code == 200)
cana.post(f'/evidencias/{p.pk}/enviar/', {'arquivo': imagem('blue')})
e2 = Envio.objects.order_by('-pk').first()
t('dá para trocar o print antes da análise', e2.pk != e1.pk and p.ultimo_envio.pk == e2.pk)

print('== APROVAR E REPROVAR ==')
t('colaborador não avalia', cana.post(f'/evidencias/{p.pk}/avaliar/', {'envio': e2.pk, 'decisao': 'aprovar'}).status_code in (302, 403)
  and Pedido.objects.get(pk=p.pk).status == Pedido.EM_ANALISE)
t('avaliar o print antigo avisa que chegou outro', 'novo print' in erro(sv.avaliar, p.pk, e1.pk, gestora, False, 'x'))
t('reprovar sem motivo não passa', 'motivo' in erro(sv.avaliar, p.pk, e2.pk, gestora, False, '  ').lower())
t('sem reprovação não há chat', 'chat' in erro(sv.conversar, p.pk, ana, 'oi').lower())
hoje = timezone.localdate()
Pedido.objects.filter(pk=p.pk).update(prazo=hoje - timedelta(days=1))
r = cge.post(f'/evidencias/{p.pk}/avaliar/', {'envio': e2.pk, 'decisao': 'reprovar', 'motivo': 'Não aparece a data'})
p.refresh_from_db()
t('o gestor reprova com o motivo', p.status == Pedido.REPROVADA and p.motivo == 'Não aparece a data' and p.gestor_id == gestora.pk, r.status_code)
t('pede de novo, com prazo a partir de amanhã', p.prazo > hoje)
t('abre o chat com o motivo', list(p.mensagens.values_list('autor_id', 'texto')) == [(gestora.pk, 'Não aparece a data')])
t('a pessoa é avisada da reprovação', Notification.objects.filter(user=ana, title__icontains='reprovad').count() == 1)
x = cana.get(f'/evidencias/{p.pk}/').content.decode()
t('a pessoa vê o motivo, o chat e o envio de novo', 'Não aparece a data' in x and 'id="chat"' in x and 'name="arquivo"' in x)

print('== O CHAT ==')
r = cana.post(f'/evidencias/{p.pk}/mensagem/', {'texto': 'Qual data?'})
t('a pessoa responde', r.status_code == 200 and p.mensagens.count() == 2)
t('o gestor que reprovou é avisado', Notification.objects.filter(user=gestora, related_url=f'/evidencias/{p.pk}/').count() == 1)
cana.post(f'/evidencias/{p.pk}/mensagem/', {'texto': 'A do relógio?'})
t('sem um aviso por mensagem enquanto ele não lê', Notification.objects.filter(user=gestora, related_url=f'/evidencias/{p.pk}/').count() == 1)
t('estranho não lê nem escreve', cbia.get(f'/evidencias/{p.pk}/mensagens/').status_code == 404
  and cbia.post(f'/evidencias/{p.pk}/mensagem/', {'texto': 'x'}).status_code == 404)
x = cge.get('/evidencias/quadro/?semana=2026-12-07').content.decode()
t('o quadro mostra as mensagens não lidas', 'data-nao-lidas="2"' in x)
d = cge.get(f'/evidencias/{p.pk}/mensagens/?desde=0').json()
t('o gestor recebe a conversa', [m['texto'] for m in d['mensagens']] == ['Não aparece a data', 'Qual data?', 'A do relógio?'] and d['mensagens'][0]['minha'])
t('e ela fica lida', not Mensagem.objects.filter(autor=ana, lida_em=None).exists())
r = cana.post(f'/evidencias/{p.pk}/mensagem/', {'texto': '   '})
t('mensagem vazia não entra', r.status_code == 400 and p.mensagens.count() == 3)
cana.post(f'/evidencias/{p.pk}/mensagem/', {'texto': '<img src=x onerror=alert(1)>'})
t('texto do chat sai escapado na página', '<img src=x' not in cge.get(f'/evidencias/{p.pk}/').content.decode())

print('== ENVIAR DE NOVO E APROVAR ==')
cana.post(f'/evidencias/{p.pk}/enviar/', {'arquivo': imagem('blue')})
p.refresh_from_db()
e3 = p.ultimo_envio
t('o novo print volta para análise', p.status == Pedido.EM_ANALISE and e3.pk != e2.pk)
x = cge.get(f'/evidencias/{p.pk}/').content.decode()
t('o gestor vê que é o mesmo arquivo já enviado', 'mesmo arquivo' in x.lower())
r = cge.post(f'/evidencias/{p.pk}/avaliar/', {'envio': e3.pk, 'decisao': 'aprovar'})
p.refresh_from_db()
t('o gestor aprova', p.status == Pedido.APROVADA and p.avaliado_por_id == gestora.pk)
t('quem avaliar depois é avisado', 'Gina Gestora' in erro(sv.avaliar, p.pk, e3.pk, sa, False, 'x'))
t('aprovada encerra o chat e o envio', bool(erro(sv.conversar, p.pk, ana, 'oi')) and bool(erro(sv.enviar, p.pk, ana, imagem())))
t('o histórico dos prints fica', p.envios.count() == 3)
pg = ped[gestora.pk]
sv.enviar(pg.pk, gestora, imagem('green'))
t('gestor não aprova a própria evidência', 'própria' in erro(sv.avaliar, pg.pk, pg.ultimo_envio.pk, gestora, True))
sv.avaliar(pg.pk, pg.ultimo_envio.pk, sa, True)
t('outro gestor aprova', Pedido.objects.get(pk=pg.pk).status == Pedido.APROVADA)
t('dispensar exige motivo', 'motivo' in erro(sv.dispensar, ped[bia.pk].pk, gestora, '').lower())
sv.dispensar(ped[bia.pk].pk, gestora, 'sistema fora do ar')
t('dispensado sai da cobrança', Pedido.objects.get(pk=ped[bia.pk].pk).status == Pedido.DISPENSADA)

print('== QUADRO, LEMBRETE E MENU ==')
sv.sortear(TER + timedelta(days=7))
SEX2 = SEX + timedelta(days=7)
antes = Notification.objects.filter(user=ana).count()
sv.tarefa_diaria(SEX2)
sv.tarefa_diaria(SEX2)
t('no dia do prazo, um lembrete só', Notification.objects.filter(user=ana).count() == antes + 1)
x = cge.get('/evidencias/quadro/?semana=2026-12-14').content.decode()
t('o quadro abre na semana pedida', 'Ana Teste' in x and 'Falta enviar' in x and 'Em análise' in x)
x = cge.get(f'/evidencias/quadro/?semana=2026-12-14&loja={sul.pk}').content.decode()
t('filtra por loja', 'Ana Teste' not in x and 'Bia Parcial' in x)
t('semana inválida não quebra', cge.get('/evidencias/quadro/?semana=xx&loja=abc').status_code == 200)
t('o menu aparece para quem tem evidência e para o gestor', '/evidencias/' in cliente(ana).get('/evidencias/').content.decode())
from evidencias.context_processors import evidencias_menu  # noqa: E402


def menu(u):
    return evidencias_menu(mock.Mock(user=User.objects.get(pk=u.pk)))


t('conta o que falta para cada um', menu(ana)['evidencias_pendentes'] == 1 and menu(sem_ficha)['evidencias_liberado'] is False, menu(ana))
sv.enviar(Pedido.objects.get(colaborador=ana, semana=SEG + timedelta(days=7)).pk, ana, imagem('pink'))
t('gestor vê quantas esperam análise', menu(outra)['evidencias_liberado'] is False and menu(sa)['evidencias_pendentes'] == 1, menu(sa))
with mock.patch.object(Pedido.objects, 'filter', side_effect=RuntimeError('tabela ainda não existe')):
    t('sem a tabela migrada, o menu some e a página não quebra', menu(ana)['evidencias_liberado'] is False)
x = cana.post(f'/evidencias/{p.pk}/enviar/', {'arquivo': imagem()}, follow=True).content.decode()
t('o aviso da ação aparece uma vez só', x.count('já está como') == 1, x.count('já está como'))
csa.post(f'/evidencias/gestores/{GestorEvidencias.objects.get(user=gestora).pk}/remover/')
t('o SUPERADMIN tira o gestor', not GestorEvidencias.objects.exists() and cliente(gestora).get('/evidencias/quadro/').status_code in (302, 403))
t('gestor sem evidência própria cai no quadro', csa.get('/evidencias/').url == '/evidencias/quadro/')
for u in ('/evidencias/?minhas=1', '/evidencias/quadro/', '/evidencias/configuracao/'):
    t(f'abre {u}', csa.get(u).status_code == 200)
t('sem login vai para a entrada', Client().get('/evidencias/').status_code == 302)

print('== VISUAL NOVO (30/12/2026) ==')
GestorEvidencias.objects.create(user=gestora, liberado_por=sa)
cge = cliente(gestora)
XHR = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
SEM3 = SEG + timedelta(days=14)
sv.sortear(SEM3 + timedelta(days=1))
novo = Pedido.objects.get(colaborador=ana, semana=SEM3)
Pedido.objects.filter(semana=SEM3).update(prazo=timezone.localdate() + timedelta(days=2))
r = cana.post(f'/evidencias/{novo.pk}/enviar/', {'arquivo': SimpleUploadedFile('a.png', b'x', content_type='image/png')}, **XHR)
t('envio com barra de progresso: o erro volta em JSON', r.status_code == 400 and 'PNG' in r.json()['erro'])
grande = io.BytesIO()
Image.new('RGBA', (1600, 900), (10, 90, 200, 255)).save(grande, 'PNG')
r = cana.post(f'/evidencias/{novo.pk}/enviar/', {'arquivo': SimpleUploadedFile('p.png', grande.getvalue(), content_type='image/png')}, **XHR)
t('e o certo diz para onde ir', r.status_code == 200 and r.json()['ir'] == f'/evidencias/{novo.pk}/' and 'enviado' in r.json()['aviso'])
t('sem deixar aviso repetido para a próxima tela', 'Print enviado. O gestor' not in cana.get('/evidencias/').content.decode())
en = novo.ultimo_envio
r = cana.get(f'/evidencias/arquivo/{en.pk}/?mini=1')
im = Image.open(io.BytesIO(r.content))
t('a miniatura é um JPG pequeno e não fica guardada no navegador', r['Content-Type'] == 'image/jpeg' and max(im.size) == 480 and 'no-store' in r['Cache-Control'], (r['Content-Type'], im.size))
t('e respeita quem pode ver', cbia.get(f'/evidencias/arquivo/{en.pk}/?mini=1').status_code == 404 and cge.get(f'/evidencias/arquivo/{en.pk}/?mini=1').status_code == 200)
with mock.patch.object(sv, 'PIXELS_MAXIMOS', 100):
    from django.core.cache import cache
    cache.clear()
    r = cana.get(f'/evidencias/arquivo/{en.pk}/?mini=1')
    t('imagem grande demais para reduzir vai inteira', r['Content-Type'] == 'image/png' and b''.join(r.streaming_content) == grande.getvalue())
x = cge.get(f'/evidencias/{novo.pk}/?miolo=1').content.decode()
t('o miolo da gaveta vem sem o portal em volta', 'id="evEvidencia"' in x and '<html' not in x.lower() and 'ev-doca' not in x and 'modulo.js' not in x)
t('com aprovar, reprovar, dispensar e os motivos prontos', all(k in x for k in ('value="aprovar"', 'value="reprovar"', 'id="fDispensar"', 'ev-motivos')))
t('o miolo também só abre para quem pode', cbia.get(f'/evidencias/{novo.pk}/?miolo=1').status_code == 404)
x = cge.get('/evidencias/quadro/?semana=2026-12-21&miolo=1').content.decode()
t('o quadro troca de semana pelo miolo', 'data-ev-parte="quadro"' in x and '21/12 a 27/12/2026' in x and '<html' not in x.lower())
t('mostra a miniatura de quem espera análise', f'/evidencias/arquivo/{en.pk}/?mini=1' in x and 'Analisar ' in x)
c = cge.get('/evidencias/quadro/?semana=2026-12-21').context
t('histórico das oito semanas, com a da tela por último', len(c['historico']) == 8 and c['historico'][-1]['atual'] and c['historico'][-3]['feitas'] == 2, c['historico'][-3:])
t('por loja: aprovado sobre o que vale, sem o dispensado', {x_['nome']: (x_['feitas'], x_['valem']) for x_ in cge.get('/evidencias/quadro/?semana=2026-12-07').context['por_loja']}
  == {'Loja ZZ Norte': (1, 2), 'Loja ZZ Sul': (1, 1)}, cge.get('/evidencias/quadro/?semana=2026-12-07').context['por_loja'])
t('o filtro da loja vale para o histórico', cge.get(f'/evidencias/quadro/?semana=2026-12-07&loja={norte.pk}').context['historico'][-1]['valem'] == 2)
fila = list(sv.esperando(gestora).values_list('pk', flat=True))
t('a fila é do mais antigo para o mais novo', fila[-1] == novo.pk and len(fila) == 2, fila)
r = cge.post(f'/evidencias/{fila[0]}/avaliar/', {'envio': Pedido.objects.get(pk=fila[0]).ultimo_envio.pk, 'decisao': 'aprovar'}, **XHR)
t('aprovar na gaveta já aponta a próxima da fila', r.json()['ir'] == f'/evidencias/{novo.pk}/' and 'próxima' in r.json()['aviso'], r.json())
r = cge.post(f'/evidencias/{novo.pk}/avaliar/', {'envio': en.pk, 'decisao': 'reprovar', 'motivo': ''}, **XHR)
t('reprovar sem motivo na gaveta avisa e não muda nada', r.status_code == 400 and 'motivo' in r.json()['erro'] and Pedido.objects.get(pk=novo.pk).status == Pedido.EM_ANALISE)
r = cge.post(f'/evidencias/{novo.pk}/avaliar/', {'envio': en.pk, 'decisao': 'aprovar'}, **XHR)
t('sem mais nada na fila, volta ao quadro', r.json()['ir'] == '/evidencias/quadro/')
x = cana.get(f'/evidencias/{novo.pk}/').content.decode()
t('aprovada há pouco comemora; a de antes não', f'data-ev-festa="{novo.pk}"' in x)
Pedido.objects.filter(pk=novo.pk).update(avaliado_em=timezone.now() - timedelta(days=30))
t('depois de 14 dias não comemora mais', 'data-ev-festa' not in cana.get(f'/evidencias/{novo.pk}/').content.decode())
c = cana.get('/evidencias/').context
t('minhas: aprovadas e semanas seguidas em dia', c['aprovadas'] == 3 and c['seguidas'] == 3 and not c['abertos'], (c['aprovadas'], c['seguidas'], c['abertos']))


def semanas(*lista):
    return [Pedido(semana=SEG - timedelta(days=7 * i), prazo=SEX - timedelta(days=7 * i), status=s) for i, s in enumerate(lista)]


A, D, P, E_ = Pedido.APROVADA, Pedido.DISPENSADA, Pedido.PENDENTE, Pedido.EM_ANALISE
t('a semana no prazo não quebra a sequência', sv.seguidas(semanas(P, A, A), SEG) == 2)
t('a que venceu sem envio quebra', sv.seguidas(semanas(A, P, A), SEX + timedelta(days=30)) == 1)
t('dispensada e com o gestor não contam nem quebram', sv.seguidas(semanas(A, D, E_, A), SEX + timedelta(days=30)) == 2)
from evidencias.templatetags.evidencias_tags import ICONES, ev_prazo, ev_tempo  # noqa: E402
hj = timezone.localdate()
t('o prazo em palavras', [ev_prazo(Pedido(prazo=hj + timedelta(days=d))) for d in (-3, -1, 0, 1, 2)]
  == ['venceu há 3 dias', 'venceu ontem', 'o prazo é hoje', 'o prazo é amanhã', 'faltam 2 dias'])
t('a barra do prazo fica entre 0 e 100', all(0 <= ev_tempo(Pedido(semana=hj + timedelta(days=d), prazo=hj + timedelta(days=d + 4))) <= 100 for d in range(-20, 20)))
t('todo sistema tem ícone', set(SISTEMAS) == set(ICONES), set(SISTEMAS) ^ set(ICONES))
x = csa.get('/evidencias/configuracao/').content.decode()
t('configuração: os campos continuam os mesmos', all(f'name="{k}"' in x for k in ('ativo', 'dia_sorteio', 'dia_limite', 'por_semana', 'sistemas', 'hierarquias', 'pessoa')))

print(f'\n{ok} ok, {fail} falhas')
sys.exit(1 if fail else 0)
