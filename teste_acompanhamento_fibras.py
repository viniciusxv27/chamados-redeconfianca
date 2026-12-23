"""/acompanhamento-fibras/ (01/12/2026): o Kanban das fibras para os gerentes.

Pedido: "Acompanhamento de Fibras — de começo o SUPERADMIN apenas poderá ver, e deve ter
um botão para liberar para os gerentes (usuários Padrão com cargo que contém "Gerente");
cada gerente poderá ver (somente visualização e abrir suporte) os da sua loja (setor),
sempre ligado com /fibras/, em Kanban com os status possíveis; ao clicar ver os detalhes;
"Tratar Fibra" abre um suporte em /projects/support/admin/template/ com "SUPORTE FIXA"".

Banco descartável (sqlite, syncdb): nada sai daqui.
"""
import os
import pathlib
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-acomp-fibras-'))
(PASTA / 'zz_acomp_fibras_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-acf'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-acf-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_acomp_fibras_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)


import json
from datetime import date, timedelta

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache

from acompanhamento_fibras.models import ConfiguracaoAcompanhamento, TratativaFibra
from acompanhamento_fibras.permissoes import fibras_do_usuario, normalizar_loja, pode_ver
from fibras.models import Fibra
from projects.models_chat import SupportCategory, SupportChat, SupportChatMessage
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


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome in ('get', 'post', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()

n = 0


def novo(hier='PADRAO', cargo='', setor=None, **kw):
    global n
    n += 1
    return User.objects.create_user(email=f'u{n}@x.com', username=f'u{n}', password='x', first_name='Pessoa',
                                    last_name=str(n), hierarchy=hier, job_title=cargo, sector=setor, **kw)


ilha = Sector.objects.create(name='Ilha de Qualidade')
carapicuiba = Sector.objects.create(name='Loja Carapicuíba')
gloria = Sector.objects.create(name='Loja Glória')
sem_fibra = Sector.objects.create(name='Loja Nova')

chefe = novo('SUPERADMIN', 'Diretor')
gerente = novo('PADRAO', 'GERENTE DE VENDAS', carapicuiba)
gerente2 = novo('PADRAO', 'Gerente Operacional', gloria)
gerente_sem = novo('PADRAO', 'Gerente de Vendas', sem_fibra)
consultor = novo('PADRAO', 'CONSULTOR DE VENDAS', carapicuiba)
supervisor_gerente = novo('SUPERVISOR', 'GERENTE OPERACIONAL I', carapicuiba)

hoje = date.today()
def fibra(numero, pdv, status, dias=3, **kw):
    return Fibra.objects.create(numero_da_venda=numero, pdv=pdv, status=status, cliente=f'Cliente {numero}',
                                data_da_venda=hoje - timedelta(days=dias), plano='Vivo Fibra 500', **kw)

f1 = fibra('1001', 'CARAPICUIBA', 'agendado', cpf='123.456.789-09', data_agendamento=hoje + timedelta(days=2),
           retorno_myrella='Técnico confirmado')
f2 = fibra('1002', 'CARAPICUIBA', 'pendente_tecnica')
f3 = fibra('1003', 'CARAPICUIBA', 'instalado', dias=200)
f4 = fibra('2001', 'GLÓRIA', 'problema')
f5 = fibra('2002', 'GLORIA', 'cancelado')

print('== QUEM ENTRA ==')
t('normaliza acento, caixa e o "Loja"', normalizar_loja('Loja Carapicuíba') == normalizar_loja('CARAPICUIBA') == 'CARAPICUIBA')
t('SUPERADMIN entra de saída', pode_ver(chefe))
# 09/12/2026: "usuários com hierarquia: 'Administração', devem ter acesso completo tambem".
adm = novo('ADMIN', 'Analista')
t('Administração entra de saída (antes da liberação)', pode_ver(adm))
t('Administração vê a rede inteira', set(fibras_do_usuario(adm).values_list('id', flat=True)) >= {f1.id, f2.id, f3.id, f4.id, f5.id})
_cadm = Client(); _cadm.force_login(adm)
_hadm = _cadm.get('/acompanhamento-fibras/').content.decode()
t('Administração vê a liberação e todas as lojas', 'Liberar para os gerentes' in _hadm and 'Todas as lojas' in _hadm)
t('Administrativo (outra hierarquia) não tem acesso completo', not pode_ver(novo('ADMINISTRATIVO', 'Analista')))
t('gerente não entra antes da liberação', not pode_ver(gerente))
c = Client(); c.force_login(gerente)
r = c.get('/acompanhamento-fibras/')
t('e a tela manda embora', r.status_code == 302, r.status_code)
cs = Client(); cs.force_login(chefe)
html = cs.get('/').content.decode()
t('menu do SUPERADMIN tem o item', '/acompanhamento-fibras/' in html)
html = c.get('/').content.decode()
t('menu do gerente ainda não', '/acompanhamento-fibras/' not in html)

r = cs.get('/acompanhamento-fibras/')
html = r.content.decode()
t('SUPERADMIN abre o Kanban', r.status_code == 200, r.status_code)
t('com o botão de liberar', 'Liberar para os gerentes' in html)
t('conta os gerentes e quantos têm loja em Fibras', '3 gerentes hoje' in html and '2 com a loja' in html and '1 sem loja' in html, html[html.find('gerente'):][:200])
t('vê as lojas todas (abre no mês, como o /fibras)', all(f'data-id="{f.id}"' in html for f in (f1, f2, f4, f5)))
t('a venda de 200 dias fica fora do mês', f'data-id="{f3.id}"' not in html)
t('sem período (periodo=todos) ela aparece', f'data-id="{f3.id}"' in cs.get('/acompanhamento-fibras/?periodo=todos').content.decode())
t('colunas com os status (sem "Pendente (reclassificar)" vazio)', 'Pendente técnica' in html and 'Instalado' in html and 'reclassificar' not in html)
t('filtro de loja', f'data-id="{f4.id}"' not in cs.get('/acompanhamento-fibras/?loja=CARAPICUIBA').content.decode())
t('busca por cliente', f'data-id="{f2.id}"' in (h := cs.get('/acompanhamento-fibras/?q=Cliente 1002').content.decode()) and f'data-id="{f1.id}"' not in h)

print('\n== CARTEIRAS (07/12/2026) ==')
from quadro_hc.models import Carteira
cart_sp = Carteira.objects.create(nome='SPC', coordenador=chefe, ordem=1)
cart_sp.lojas.add(carapicuiba)
cart_rj = Carteira.objects.create(nome='RIO', coordenador_nome='Fulana Coord', ordem=2)
cart_rj.lojas.add(gloria, sem_fibra)
f6 = fibra('3001', 'PDV AVULSO', 'agendado')
html = cs.get('/acompanhamento-fibras/').content.decode()
t('mostra as carteiras com quantas vendas cada uma tem',
  f'data-carteira="{cart_sp.id}"' in html and f'data-carteira="{cart_rj.id}"' in html and 'Toda a rede' in html)
import re as _re
def num_do_chip(h, cid):
    m = _re.search(r'data-carteira="%s".*?<b>(\d+)</b>' % cid, h, _re.S)
    return int(m.group(1)) if m else None
t('contagem por carteira (60 dias)', (num_do_chip(html, cart_sp.id), num_do_chip(html, cart_rj.id)) == (2, 2),
  (num_do_chip(html, cart_sp.id), num_do_chip(html, cart_rj.id)))
t('PDV fora de carteira aparece em "Sem carteira"', 'Sem carteira' in html)
h = cs.get(f'/acompanhamento-fibras/?carteira={cart_rj.id}').content.decode()
t('filtra pela carteira', f'data-id="{f4.id}"' in h and f'data-id="{f5.id}"' in h
  and f'data-id="{f1.id}"' not in h and f'data-id="{f6.id}"' not in h)
t('a loja só lista as da carteira', '<option value="CARAPICUIBA"' not in h and ('<option value="GLORIA"' in h or '<option value="GLÓRIA"' in h))
t('o filtro ativo aparece para tirar', 'Carteira RIO' in h and 'Limpar filtros' in h)
h = cs.get('/acompanhamento-fibras/?carteira=sem').content.decode()
t('"Sem carteira" mostra só o PDV sem carteira', f'data-id="{f6.id}"' in h and f'data-id="{f1.id}"' not in h)
h = cs.get(f'/acompanhamento-fibras/?carteira={cart_sp.id}&loja=GLORIA').content.decode()
t('loja de outra carteira é ignorada', f'data-id="{f1.id}"' in h and f'data-id="{f5.id}"' not in h)
t('trocar de carteira solta a loja', f'?carteira={cart_rj.id}&amp;periodo' not in h and f'carteira={cart_rj.id}' in h
  and 'loja=GLORIA' not in h.split(f'data-carteira="{cart_rj.id}"')[0].rsplit('href=', 1)[-1])
t('carteira inventada é ignorada', f'data-id="{f6.id}"' in cs.get('/acompanhamento-fibras/?carteira=99999').content.decode())
h = cs.get('/acompanhamento-fibras/').content.decode()
t('resumo com total, instaladas, problema e canceladas', 'data-grupo="instalado"' in h and 'data-grupo="problema"' in h
  and 'data-grupo="andamento"' in h and 'Em andamento' in h)
f6.delete()

print('\n== LIBERAR ==')
r = c.post('/acompanhamento-fibras/liberacao/', {'liberar': '1'})
t('gerente não consegue liberar', not ConfiguracaoAcompanhamento.objects.filter(liberado_gerentes=True).exists())
r = cs.post('/acompanhamento-fibras/liberacao/', {'liberar': '1'})
t('SUPERADMIN libera', r.status_code == 302 and ConfiguracaoAcompanhamento.objects.get().liberado_gerentes)
t('gerente agora entra (cache limpo na hora)', pode_ver(gerente))
# 09/12/2026: "Deve ser liberado para Consultores e Coordenadores tambem".
t('consultor entra (módulo liberado)', pode_ver(consultor))
fc = fibra('1009', 'CARAPICUIBA', 'agendado', vendedor=consultor.get_full_name().upper())
ids_cons = set(fibras_do_usuario(consultor).values_list('id', flat=True))
t('consultor vê só as vendas dele (não as da loja toda)', ids_cons == {fc.id}, ids_cons)
html_cons = (lambda cc: (cc.force_login(consultor), cc.get('/acompanhamento-fibras/').content.decode())[1])(Client())
t('Kanban do consultor: a venda dele e nenhuma outra', f'data-id="{fc.id}"' in html_cons and f'data-id="{f1.id}"' not in html_cons
  and 'As suas vendas de fibra' in html_cons)
fc.delete()
coord_cargo = novo('SUPERVISOR', 'COORDENADOR DE VENDAS')
t('coordenador de cargo sem carteira entra e vê a rede', pode_ver(coord_cargo)
  and set(fibras_do_usuario(coord_cargo).values_list('id', flat=True)) >= {f1.id, f4.id})
t('SUPERVISOR com cargo de gerente fica fora (só usuário Padrão)', not pode_ver(supervisor_gerente))
t('menu do gerente mostra o item', '/acompanhamento-fibras/' in c.get('/').content.decode())

r = c.get('/acompanhamento-fibras/')
html = r.content.decode()
t('gerente abre o Kanban', r.status_code == 200, r.status_code)
t('vê só as da loja dele', f'data-id="{f1.id}"' in html and f'data-id="{f2.id}"' in html and f'data-id="{f4.id}"' not in html)
t('sem o botão de liberar', 'Liberar para os gerentes' not in html and 'Bloquear' not in html)
t('não troca de loja pelo endereço', f'data-id="{f4.id}"' not in c.get('/acompanhamento-fibras/?loja=GL%C3%93RIA').content.decode())
c2 = Client(); c2.force_login(gerente2)
h2 = c2.get('/acompanhamento-fibras/').content.decode()
t('gerente da Glória vê as duas grafias do PDV', f'data-id="{f4.id}"' in h2 and f'data-id="{f5.id}"' in h2 and f'data-id="{f1.id}"' not in h2)
c3 = Client(); c3.force_login(gerente_sem)
t('gerente de loja sem fibra vê o aviso vazio', 'Nenhuma fibra da sua loja' in c3.get('/acompanhamento-fibras/').content.decode())

print('\n== COORDENADOR VÊ A CARTEIRA (07/12/2026) ==')
from django.core.cache import cache as _cache
coord = novo('SUPERVISOR', 'COORDENADOR DE VENDAS')  # Administração tem acesso completo (09/12/2026)
f7 = fibra('4001', 'LOJA NOVA', 'agendado')
cart_rj.coordenador = coord
cart_rj.save()
_cache.delete(f'acomp_fibras:coord:{coord.pk}')
t('coordenador entra (módulo liberado)', pode_ver(coord))
cc = Client(); cc.force_login(coord)
h = cc.get('/acompanhamento-fibras/?periodo=todos').content.decode()
t('vê todas as lojas da carteira dele', all(f'data-id="{f.id}"' in h for f in (f4, f5, f7)), h.count('data-id='))
t('e nada de fora da carteira', f'data-id="{f1.id}"' not in h and f'data-id="{f2.id}"' not in h)
t('escolhe a loja entre as da carteira', '<option value="LOJA NOVA"' in h and '<option value="CARAPICUIBA"' not in h)
t('não troca de carteira pelo endereço', f'data-id="{f1.id}"' not in cc.get(f'/acompanhamento-fibras/?periodo=todos&carteira={cart_sp.id}').content.decode())
t('não vê o "Sem carteira" nem a liberação', 'Sem carteira' not in h and 'Liberar para os gerentes' not in h and 'Bloquear' not in h)
t('menu do coordenador mostra o item', '/acompanhamento-fibras/' in cc.get('/').content.decode())
t('ficha da carteira abre', cc.get(f'/acompanhamento-fibras/{f7.id}/').status_code == 200)
t('ficha de fora da carteira: 404', cc.get(f'/acompanhamento-fibras/{f1.id}/').status_code == 404)
cart_sp.coordenador = coord
cart_sp.save()
_cache.delete(f'acomp_fibras:coord:{coord.pk}')
h = cc.get('/acompanhamento-fibras/?periodo=todos').content.decode()
t('com duas carteiras, escolhe entre as dele', f'data-carteira="{cart_sp.id}"' in h and f'data-carteira="{cart_rj.id}"' in h
  and 'Todas as suas' in h and f'data-id="{f1.id}"' in h)
cart_sp.coordenador = chefe
cart_sp.save()
cs2 = Client(); cs2.force_login(chefe)

print('\n== FILTROS DO /fibras (07/12/2026) ==')
Fibra.objects.filter(pk=f2.pk).update(vendedor='Maria Souza', cpf='12.345.678/0001-90', numero_protocolo='7123456789')
h = cs.get('/acompanhamento-fibras/?periodo=todos').content.decode()
t('tem os mesmos campos do /fibras', all(x in h for x in ('name="status"', 'name="vendedor"', 'name="venda"', 'name="ordem"',
                                                          'name="b2b"', 'name="de"', 'name="ate"', 'data-fb-periodo="mes_passado"')))
h = cs.get('/acompanhamento-fibras/?periodo=todos&status=problema').content.decode()
t('situação: só a coluna escolhida', f'data-id="{f4.id}"' in h and f'data-id="{f1.id}"' not in h and 'id="af-col-agendado"' not in h)
h = cs.get('/acompanhamento-fibras/?periodo=todos&vendedor=maria').content.decode()
t('vendedor', f'data-id="{f2.id}"' in h and f'data-id="{f1.id}"' not in h)
h = cs.get('/acompanhamento-fibras/?periodo=todos&venda=2001').content.decode()
t('nº da venda', f'data-id="{f4.id}"' in h and f'data-id="{f5.id}"' not in h)
h = cs.get('/acompanhamento-fibras/?periodo=todos&ordem=7123456789').content.decode()
t('ordem / protocolo', f'data-id="{f2.id}"' in h and f'data-id="{f1.id}"' not in h)
h = cs.get('/acompanhamento-fibras/?periodo=todos&b2b=1').content.decode()
t('só B2B (CNPJ)', f'data-id="{f2.id}"' in h and f'data-id="{f1.id}"' not in h)
de = (hoje - timedelta(days=250)).isoformat(); ate = (hoje - timedelta(days=150)).isoformat()
h = cs.get(f'/acompanhamento-fibras/?de={de}&ate={ate}').content.decode()
t('período De/Até', f'data-id="{f3.id}"' in h and f'data-id="{f1.id}"' not in h)
t('o período ativo aparece para tirar (e tirar mostra tudo)', 'periodo=todos' in h and 'fa-calendar-days' in h)
h = cs.get('/acompanhamento-fibras/?periodo=todos&vendedor=maria&status=pendente_tecnica').content.decode()
t('os filtros ativos aparecem em etiquetas', 'Vendedor “maria”' in h and 'Situação: Pendente técnica' in h)
Fibra.objects.filter(pk=f2.pk).update(vendedor='', cpf='', numero_protocolo='')
f7.delete()

print('\n== AGENDADAS PARA O DIA (14/12/2026) ==')
from django.utils import timezone  # noqa: E402
hj = timezone.localdate()
antiga = fibra('5001', 'CARAPICUIBA', 'agendado', dias=70, data_agendamento=hj)   # vendida há mais de um mês
outra = fibra('5002', 'GLORIA', 'instalado', data_agendamento=hj)
amanha = fibra('5003', 'CARAPICUIBA', 'agendado', data_agendamento=hj + timedelta(days=1))
def n_botao(h):
    return int(_re.search(r'data-agenda-hoje>.*?<b>(\d+)</b>', h, _re.S).group(1))
h = cs.get('/acompanhamento-fibras/').content.decode()
t('o botão conta as de hoje, de qualquer mês de venda', n_botao(h) == 2 and 'agenda=hoje' in h, n_botao(h))
t('o quadro do mês continua sem a venda antiga', f'data-id="{antiga.id}"' not in h and 'id="af-quadro"' in h)
h = cs.get('/acompanhamento-fibras/?agenda=hoje').content.decode()
t('a agenda mostra tudo do dia e nada de outro dia', f'data-id="{antiga.id}"' in h and f'data-id="{outra.id}"' in h
  and f'data-id="{amanha.id}"' not in h and f'data-id="{f1.id}"' not in h)
t('separa por loja e diz quantas faltam', h.count('class="af-loja"') == 2 and '1 a instalar' in h and '1 já instalada' in h)
h = cs.get('/acompanhamento-fibras/?agenda=' + (hj + timedelta(days=1)).isoformat()).content.decode()
t('dá para ver outro dia', f'data-id="{amanha.id}"' in h and f'data-id="{antiga.id}"' not in h and 'Agenda de amanhã' in h)
h = cs.get('/acompanhamento-fibras/?agenda=hoje&loja=GLORIA').content.decode()
t('os filtros valem na agenda e no número do botão', f'data-id="{outra.id}"' in h and f'data-id="{antiga.id}"' not in h and n_botao(h) == 1)
h = cs.get('/acompanhamento-fibras/?agenda=banana').content.decode()
t('dia inválido abre o quadro normal', 'id="af-quadro"' in h and 'id="af-agenda"' not in h)
h = c.get('/acompanhamento-fibras/?agenda=hoje').content.decode()
t('o gerente vê só a agenda da loja dele', f'data-id="{antiga.id}"' in h and f'data-id="{outra.id}"' not in h and n_botao(h) == 1)
h = cs.get('/acompanhamento-fibras/?agenda=' + (hj + timedelta(days=300)).isoformat()).content.decode()
t('dia sem agendamento avisa', 'Nenhuma instalação agendada' in h)
for _f in (antiga, outra, amanha):
    _f.delete()

print('\n== FICHA ==')
j = c.get(f'/acompanhamento-fibras/{f1.id}/').json()
t('ficha em JSON', j['ok'] and j['fibra']['venda'] == '1001' and j['fibra']['status_rotulo'] == 'Agendado', j)
t('com agendamento e retorno da Ilha', j['fibra']['agendamento'] and j['fibra']['retorno'] == 'Técnico confirmado')
t('ficha de outra loja: 404', c.get(f'/acompanhamento-fibras/{f4.id}/').status_code == 404)
t('consultor não abre ficha', Client().get(f'/acompanhamento-fibras/{f1.id}/').status_code in (302, 403))

print('\n== SÓ VISUALIZAÇÃO ==')
antes = Fibra.objects.get(pk=f1.pk).status
t('gerente não muda status em /fibras/', c.post(f'/fibras/{f1.id}/status/', {'status': 'cancelado'}).status_code in (302, 403)
  and Fibra.objects.get(pk=f1.pk).status == antes)

print('\n== TRATAR FIBRA ==')
t('ainda não existe "SUPORTE FIXA"', not SupportCategory.objects.filter(name='SUPORTE FIXA').exists())
r = c.post(f'/acompanhamento-fibras/{f1.id}/tratar/', {'descricao': 'Cliente pediu reagendamento'})
j = r.json()
t('abre o suporte', r.status_code == 200 and j['ok'] and j.get('protocolo'), j)
cat = SupportCategory.objects.filter(name='SUPORTE FIXA').first()
t('a categoria nasce no setor da Ilha', cat and cat.sector_id == ilha.id)
chat = SupportChat.objects.get(pk=j['chat_id'])
t('chat na Ilha, categoria SUPORTE FIXA, na fila', chat.sector_id == ilha.id and chat.category_id == cat.id and chat.status == 'AGUARDANDO')
t('aberto em nome do gerente', chat.user_id == gerente.id)
t('título com a venda', chat.title == 'Ilha de Qualidade - SUPORTE FIXA - Venda 1001', chat.title)
msg = SupportChatMessage.objects.get(chat=chat).message
t('mensagem com o pedido e os dados da venda', 'Cliente pediu reagendamento' in msg and 'Cliente 1001' in msg and 'CARAPICUIBA' in msg
  and 'Agendado' in msg and '/fibras/' in msg, msg)
t('tratativa liga a venda ao chat', TratativaFibra.objects.filter(fibra=f1, chat=chat, aberto_por=gerente).exists())
t('aparece no painel do Suporte (admin/template) para a Ilha', cs.get('/projects/support/admin/template/').status_code == 200)
r = c.post(f'/acompanhamento-fibras/{f1.id}/tratar/', {'descricao': 'de novo'})
t('segundo clique não duplica: devolve o aberto', r.json().get('ja_aberto') and SupportChat.objects.filter(category=cat).count() == 1)
html = c.get('/acompanhamento-fibras/').content.decode()
t('o cartão mostra o protocolo do suporte aberto', chat.protocol in html)
j = c.get(f'/acompanhamento-fibras/{f1.id}/').json()
t('a ficha lista a tratativa', j['tratativas'] and j['tratativas'][0]['aberto'] and j['tratativas'][0]['protocolo'] == chat.protocol)
SupportChat.objects.filter(pk=chat.pk).update(status='FECHADO')
r = c.post(f'/acompanhamento-fibras/{f1.id}/tratar/', {'descricao': 'voltou o problema'})
t('com o anterior fechado, abre outro', r.json().get('ok') and not r.json().get('ja_aberto') and SupportChat.objects.filter(category=cat).count() == 2)
t('não trata fibra de outra loja', c.post(f'/acompanhamento-fibras/{f4.id}/tratar/', {'descricao': 'x'}).status_code == 404)
t('consultor não trata venda de outro vendedor', (lambda cc: (cc.force_login(consultor), cc.post(f'/acompanhamento-fibras/{f2.id}/tratar/').status_code)[1])(Client()) == 404)
r = cs.post(f'/acompanhamento-fibras/{f4.id}/tratar/', {'descricao': 'x'})
t('SUPERADMIN também trata (usa a mesma categoria)', r.json().get('ok') and SupportCategory.objects.filter(name='SUPORTE FIXA').count() == 1)

print('\n== EXPORTAR (16/12/2026) ==')
from io import BytesIO

from django.db import connection
from django.test.utils import CaptureQueriesContext
from openpyxl import load_workbook


def planilha(cliente, qs=''):
    r = cliente.get('/acompanhamento-fibras/exportar/' + qs)
    if r.status_code != 200:
        return r, None, []
    wb = load_workbook(BytesIO(r.content))
    linhas = list(wb['Vendas'].iter_rows(values_only=True))
    return r, wb, [dict(zip(linhas[0], l)) for l in linhas[1:]]


Fibra.objects.filter(pk=f1.pk).update(endereco='Rua A, 10', numero_acesso='11999990000', numero_protocolo='8123', valor=Decimal('99.90'),
                                      vendedor='ANA', ordem_vinculada='ORD-1', etapa_instalacao='3.2 AGENDADO', sla_agenda='No prazo',
                                      motivo_planilha='=1+1')
r, wb, linhas = planilha(cs)
t('baixa um .xlsx', r.status_code == 200 and 'spreadsheetml' in r['Content-Type'] and '.xlsx' in r.get('Content-Disposition', ''), r.status_code)
por = {l['Nº da venda']: l for l in linhas}
t('traz o mês, como a tela', {'1001', '1002', '2001', '2002'} <= set(por) and '1003' not in por, set(por))
l = por.get('1001') or {}
t('com todos os dados da ficha', (l.get('Cliente'), l.get('CPF / CNPJ'), l.get('Endereço'), l.get('Número de acesso'), l.get('Protocolo'),
  l.get('ORDEM vinculada'), l.get('Plano'), l.get('Valor (R$)'), l.get('Loja'), l.get('Vendedor'), l.get('Status'), l.get('Etapa da instalação'),
  l.get('SLA da agenda'), l.get('Retorno da Ilha')) == ('Cliente 1001', '12345678909', 'Rua A, 10', '11999990000', '8123', 'ORD-1', 'Vivo Fibra 500',
  99.9, 'CARAPICUIBA', 'ANA', 'Agendado', '3.2 AGENDADO', 'No prazo', 'Técnico confirmado'), l)
t('as datas são datas de verdade', l and l['Data da venda'].date() == f1.data_da_venda and l['Agendamento'].date() == f1.data_agendamento)
t('a carteira da loja vai junto', l.get('Carteira') == 'SPC', l.get('Carteira'))
t('texto que começa com "=" não vira fórmula', l.get('Motivo') == '=1+1' and all(c.data_type != 'f' for lin in wb['Vendas'].iter_rows() for c in lin))
t('os suportes da venda', l.get('Suporte aberto') == f1.tratativas_suporte.first().chat.protocol and l.get('Suportes (total)') == 2 and l.get('Último suporte') == f1.tratativas_suporte.first().chat.protocol
  and l.get('O que foi pedido') == 'voltou o problema', (l.get('Suporte aberto'), l.get('Suportes (total)'), l.get('Último suporte'), l.get('O que foi pedido')))
resumo = [x for x in wb['Resumo'].iter_rows(values_only=True)]
t('a aba Resumo fecha com as vendas', any(x[0] == 'Total' and x[1] == len(linhas) for x in resumo), resumo)
t('respeita situação, loja e busca', [x['Nº da venda'] for x in planilha(cs, '?status=agendado&loja=CARAPICUIBA')[2]] == ['1001']
  and [x['Nº da venda'] for x in planilha(cs, '?q=Cliente 1002')[2]] == ['1002'])
t('respeita a carteira', {x['Nº da venda'] for x in planilha(cs, f'?carteira={cart_sp.id}')[2]} == {'1001', '1002'})
t('respeita o período', '1003' in {x['Nº da venda'] for x in planilha(cs, '?periodo=todos')[2]})
dia = f1.data_agendamento.isoformat()
t('na agenda, exporta só o dia', [x['Nº da venda'] for x in planilha(cs, f'?agenda={dia}')[2]] == ['1001'])
t('sem venda nenhuma, o arquivo sai só com o cabeçalho', planilha(cs, '?q=nada-disso-existe')[2] == [])
t('o gerente exporta só a loja dele, mesmo pedindo outra', {x['Loja'] for x in planilha(c, '?periodo=todos&loja=GLORIA')[2]} == {'CARAPICUIBA'})
html = cs.get('/acompanhamento-fibras/?status=agendado&ver=agendado').content.decode()
t('o botão leva os filtros da tela', 'href="/acompanhamento-fibras/exportar/?status=agendado"' in html)
with CaptureQueriesContext(connection) as antes_:
    planilha(cs)
extras = [fibra(f'77{i:03d}', 'CARAPICUIBA', 'agendado') for i in range(80)]
with CaptureQueriesContext(connection) as depois_:
    total_80 = len(planilha(cs)[2])
t('passa do limite da coluna (60) e não faz consulta por venda', total_80 == len(linhas) + 80 and len(depois_) <= len(antes_) + 1,
  (total_80, len(antes_), len(depois_)))
for f in extras:
    f.delete()

print('\n== OBSERVAÇÃO NA FICHA ==')
from acompanhamento_fibras.models import ObservacaoFibra
fa = fibra('5501', 'CARAPICUIBA', 'agendado')
fb = fibra('5502', 'GLORIA', 'agendado')
u_obs = f'/acompanhamento-fibras/{fa.id}/observacao/'
j = c.get(f'/acompanhamento-fibras/{fa.id}/').json()
t('ficha sem observação vem com a lista vazia', j.get('observacoes') == [], j.get('observacoes'))
r = c.post(u_obs, {'texto': '  Cliente pediu técnico\nsó no sábado <b>x</b> '})
j = r.json()
t('gerente salva a observação', r.status_code == 200 and j['ok'] and len(j['observacoes']) == 1, j)
o = ObservacaoFibra.objects.get(fibra=fa)
t('guarda o texto, quem escreveu e quando', o.texto == 'Cliente pediu técnico\nsó no sábado <b>x</b>' and o.autor == gerente and o.criado_em, o.texto)
j = cs.get(f'/acompanhamento-fibras/{fa.id}/').json()
t('quem abre a ficha vê o texto, o autor e a hora', j['observacoes'][0]['texto'] == o.texto
  and j['observacoes'][0]['por'] == gerente.get_full_name() and len(j['observacoes'][0]['quando']) == 16, j['observacoes'])
cs.post(u_obs, {'texto': 'Remarcado'})
j = c.get(f'/acompanhamento-fibras/{fa.id}/').json()
t('a segunda não apaga a primeira, e a mais nova vem em cima', [x['texto'] for x in j['observacoes']] == ['Remarcado', o.texto], j['observacoes'])
r = c.post(u_obs, {'texto': '   '})
t('em branco não salva e diz por quê', r.status_code == 400 and not r.json()['ok'] and r.json()['erro'] and ObservacaoFibra.objects.count() == 2, r.content)
r = c.post(u_obs, {'texto': 'x' * 2001})
t('acima do limite avisa em vez de cortar calado', r.status_code == 400 and '2.000' in r.json()['erro'] and ObservacaoFibra.objects.count() == 2, r.content)
t('venda de outra loja: 404', c.post(f'/acompanhamento-fibras/{fb.id}/observacao/', {'texto': 'oi'}).status_code == 404
  and not ObservacaoFibra.objects.filter(fibra=fb).exists())
t('sem login não salva', Client().post(u_obs, {'texto': 'oi'}).status_code in (302, 403) and ObservacaoFibra.objects.count() == 2)
t('só por POST', c.get(u_obs).status_code == 405)
html = cs.get('/acompanhamento-fibras/').content.decode()
t('a tela tem o campo e o endereço para salvar', 'af-obs-texto' in html and '/acompanhamento-fibras/0/observacao/' in html)
l = next(x for x in planilha(cs)[2] if x['Nº da venda'] == '5501')
t('o Excel leva as observações com autor', 'Remarcado' in (l.get('Observações') or '') and gerente.get_full_name() in l['Observações']
  and o.texto in l['Observações'], l.get('Observações'))

print('\n== BLOQUEAR ==')
cs.post('/acompanhamento-fibras/liberacao/', {'liberar': '0'})
t('bloqueado, gerente sai na hora', not pode_ver(gerente) and c.get('/acompanhamento-fibras/').status_code == 302)
t('e não exporta mais', c.get('/acompanhamento-fibras/exportar/').status_code == 302)
t('nem salva observação', c.post(u_obs, {'texto': 'oi'}).status_code == 403 and ObservacaoFibra.objects.count() == 2)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
