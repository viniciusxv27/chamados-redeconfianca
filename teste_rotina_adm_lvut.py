"""/rotina-adm/ (30/11/2026): contagem LVUT por bipagem e Centro de Recuperação LVUT.

Cobre:
- conexão: VIVOGO_MYSQL_URL com o banco trocado para SAP; as duas consultas do pedido (centro LIKE +
  deposito LVUT), presas à última carga;
- começar: a lista sai do SAP e fica congelada; categoria pela descrição; loja sem centro, SAP fora do ar e
  categoria vazia não começam; uma contagem aberta por loja e categoria; quem tem uma aberta não começa outra;
- bipar: serial conta; repetido não conta duas vezes; produto sem serial conta pelo material até a
  quantidade da MB52 e depois vira sobra; código de produto com serial pede o serial; item de outra
  categoria só avisa; código desconhecido vira sobra; cada bip fica gravado (rascunho) e volta ao recarregar;
  desfazer; outra loja não bipa;
- não se abandona: popup bloqueante para quem começou até finalizar; a contagem não tem cancelar;
- finalizar: vira ContagemEstoque (itens = esperados + sobras; divergências = faltando + sobrando) e cada
  item divergente vira DivergenciaLVUT; depois de finalizada não aceita bip nem finalizar de novo;
- Centro de Recuperação LVUT abaixo do botão: itens em aberto, Protocolo de Recuperação do mês, localizar
  por bip, resolver item (com evidência), contagem regularizada quando o último item é resolvido, contagem
  antiga (sem itens) regularizada inteira;
- Missão Guardião: a aba LVUT começa a contagem por bipagem.

Roda num sqlite descartável; nada sai para a rede (o SAP é simulado).
"""
import importlib
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-rotina-adm-lvut-'))
(PASTA / 'zz_lvut_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-lvut'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-lvut-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_lvut_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json
from urllib.parse import urlparse

import requests
from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from portal_popups.checkers import run_checker
from portal_popups.context_processors import tem_popup_bloqueante_pendente
from rotina_adm import lvut
from rotina_adm.models import (AcessoRotinaAdm, ContagemEstoque, ContagemLVUT, DivergenciaLVUT,
                               LeituraLVUT)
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

# ── Conexão e consultas ──────────────────────────────────────────────────
print('Conexão com o SAP')
from decouple import config as cfg
vivogo = (cfg('VIVOGO_MYSQL_URL', default='') or '')
conf = lvut._config_sap()
t('banco SAP no lugar do vivogo', conf['database'] == 'SAP', conf.get('database'))
if vivogo:
    t('mesmo servidor e usuário da VIVOGO_MYSQL_URL', conf['host'] == urlparse(vivogo).hostname
      and conf['user'] == urlparse(vivogo).username)


class Cursor:
    def __init__(self):
        self.sql = []
        self.resposta = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=()):
        self.sql.append((sql, params))
        self.resposta = ([{'mb52': 'mb52_20261130_133312', 'iq09': 'iq09_20261130_133312'}]
                         if 'MAX(execucao_id)' in sql else [{'material': 'X', 'sql': sql}])

    def fetchone(self):
        return self.resposta[0]

    def fetchall(self):
        return self.resposta


class Conexao:
    def __init__(self):
        self.cur = Cursor()

    def cursor(self):
        return self.cur

    def close(self):
        pass


falsa = Conexao()
import pymysql
with mock.patch.object(pymysql, 'connect', return_value=falsa):
    mb, iq, c_mb, c_iq = lvut.ler_lvut('065E')
sqls = [s for s, _p in falsa.cur.sql]
t('consulta MB52 do pedido (centro LIKE + LVUT) na última carga',
  'SELECT * FROM estoque_mb52 WHERE centro LIKE %s AND deposito = %s AND execucao_id = %s' in sqls
  and ('065E', 'LVUT', 'mb52_20261130_133312') in [p for _s, p in falsa.cur.sql], sqls)
t('consulta IQ09 do pedido (centro LIKE + LVUT) na última carga',
  'SELECT * FROM estoque_iq09 WHERE centro LIKE %s AND deposito = %s AND execucao_id = %s' in sqls
  and ('065E', 'LVUT', 'iq09_20261130_133312') in [p for _s, p in falsa.cur.sql])
t('devolve as cargas', c_mb == 'mb52_20261130_133312' and c_iq == 'iq09_20261130_133312')
with mock.patch.object(pymysql, 'connect', side_effect=OSError('fora')):
    try:
        lvut.ler_lvut('065E')
        t('SAP fora do ar vira SapForaDoAr', False)
    except lvut.SapForaDoAr:
        t('SAP fora do ar vira SapForaDoAr', True)

print('Categoria das 4 contagens (pela descrição, sem catálogo)')
C = ContagemEstoque
t('chip → SIM Card', lvut.categoria_do_item('YB1', 'CHIP VIVO 5G TRIPLO CORTE RJ') == C.SIMCARD)
t('película → Películas', lvut.categoria_do_item('22', 'PELICULA MAQUINA TRANSPARENTE') == C.PELICULAS)
t('capa de Galaxy → Eletrônicos', lvut.categoria_do_item('23', 'CAPA CUSTOMIC GALAXY A56 SOFT') == C.ELETRONICOS)
t('smartphone → Smartphones', lvut.categoria_do_item('TG', 'SMARTPHONE SAMSUNG GALAXY A56 256GB') == C.SMARTPHONES)
t('"cabo recarga" é cabo, não SIM Card', lvut.categoria_do_item('22023127', 'APPLE CABO RECARGA TRANÇADO USB-C 1M BR') == C.ELETRONICOS)
t('cartão de recarga → SIM Card', lvut.categoria_do_item('YG1', 'CARTAO RECARGA VIVO R$20') == C.SIMCARD)
t('lâmpada → Eletrônicos', lvut.categoria_do_item('22018937', 'POSITIVO SMART LAMPADA WIFI') == C.ELETRONICOS)

# ── Cenário ──────────────────────────────────────────────────────────────
gloria = Sector.objects.create(name='Loja Glória')          # centro 065E
serra = Sector.objects.create(name='Loja Serra Sede')       # 038E
camburi = Sector.objects.create(name='Loja Jardim Camburi')  # sem centro no de-para
escritorio = Sector.objects.create(name='Financeiro')


def usuario(nome, hierarquia='PADRAO', setor=gloria):
    u = User.objects.create_user(username=f'zzlv.{nome}', email=f'zzlv.{nome}@exemplo-teste.local', password='S3nha!teste',
                                 first_name='ZZLV', last_name=nome, sector=setor, hierarchy=hierarquia)
    c = Client(); c.force_login(u)
    return u, c


chefe, cs = usuario('super', 'SUPERADMIN', escritorio)
adm, ca = usuario('adm')
colega, cc = usuario('colega')
gestor, cg = usuario('gestor', setor=escritorio)
outro, co = usuario('outro', setor=serra)
for u in (adm, colega, outro):
    AcessoRotinaAdm.objects.create(user=u, papel='VISUALIZADOR')
AcessoRotinaAdm.objects.create(user=gestor, papel='GESTOR')

MB52 = [
    {'material': 'TGSA56362000', 'texto_breve_material': 'SMARTPHONE SAMSUNG GALAXY A56 256GB', 'utilizacao_livre': '2'},
    {'material': 'YBSC001J2000', 'texto_breve_material': 'CHIP VIVO 5G TRIPLO CORTE', 'utilizacao_livre': '2'},
    {'material': '22023386', 'texto_breve_material': 'PELICULA MAQUINA TRANSPARENTE', 'utilizacao_livre': '1'},
    {'material': '22018937', 'texto_breve_material': 'POSITIVO SMART LAMPADA WIFI', 'utilizacao_livre': '3'},
    {'material': 'ACESS01', 'texto_breve_material': 'CABO USB-C 1M', 'utilizacao_livre': '2'},
    {'material': 'FONE01', 'texto_breve_material': 'FONE BLUETOOTH JBL', 'utilizacao_livre': '1'},
]
IQ09 = [
    {'material': 'TGSA56362000', 'denominacao': 'SMARTPHONE SAMSUNG GALAXY A56 256GB', 'n_de_serie': 'IMEI001'},
    {'material': 'TGSA56362000', 'denominacao': 'SMARTPHONE SAMSUNG GALAXY A56 256GB', 'n_de_serie': 'IMEI002'},
    {'material': 'YBSC001J2000', 'denominacao': 'CHIP VIVO 5G TRIPLO CORTE', 'n_de_serie': 'ICC1'},
    {'material': 'YBSC001J2000', 'denominacao': 'CHIP VIVO 5G TRIPLO CORTE', 'n_de_serie': 'ICC2'},
    {'material': '22023386', 'denominacao': 'PELICULA MAQUINA TRANSPARENTE', 'n_de_serie': 'PEL1'},
    {'material': '22018937', 'denominacao': 'POSITIVO SMART LAMPADA WIFI', 'n_de_serie': '220192950038342'},
    {'material': 'FONE01', 'denominacao': 'FONE BLUETOOTH JBL', 'n_de_serie': 'JBL1'},
]
leu = []


def sap_falso(centro):
    leu.append(centro)
    return MB52, IQ09, 'mb52_20261130_133312', 'iq09_20261130_133312'


mock.patch.object(lvut, 'ler_lvut', side_effect=sap_falso).start()
mock.patch.object(lvut, '_foto', return_value=None).start()

# Popup como a migração 0007 semeia.
importlib.import_module('rotina_adm.migrations.0007_contagem_lvut_bipagem').criar_popup(django_apps, None)
PortalPopup = django_apps.get_model('portal_popups', 'PortalPopup')
popup = PortalPopup.objects.get(external_check_key='rotina_adm_contagem_lvut_aberta')

print('Central da loja: botão e Centro de Recuperação')
h = ca.get('/rotina-adm/').content.decode()
t('botão "Registrar contagem" abre a contagem por bipagem', 'Registrar contagem' in h and '/rotina-adm/lvut/iniciar/' in h)
t('o aviso diz que não pode parar nem abandonar', 'não pode ser parada nem abandonada' in h)
t('Centro de Recuperação LVUT logo abaixo da contagem',
  h.index('id="raEstoque"') < h.index('id="raRecuperacao"') < h.index('id="raChecklist"'))
t('sem divergência: Centro vazio e Protocolo com 10', 'Nenhuma divergência em aberto' in h and '10<span>/10</span>' in h)

print('Começar')
r = ca.post('/rotina-adm/lvut/iniciar/', {'categoria': 'ELETRONICOS'})
cont = ContagemLVUT.objects.get(loja=gloria, categoria='ELETRONICOS')
t('começa e leva para a contagem', r.status_code == 302 and r['Location'] == f'/rotina-adm/lvut/{cont.id}/', r.get('Location'))
t('leu o SAP pelo centro da loja (planilha: Glória = 065E)', leu == ['065E'] and cont.centro == '065E', leu)
t('lista congelada: 1 lâmpada com serial + 2 sem serial + 2 cabos + 1 fone = 6', cont.total_esperado == 6, cont.esperado)
t('itens das outras categorias guardados para avisar', cont.outros.get('IMEI001') == 'SMARTPHONES' and cont.outros.get('ICC1') == 'SIMCARD')
from django.utils import timezone
t('carga do SAP registrada (hora local da carga)', cont.carga_em is not None and timezone.localtime(cont.carga_em).strftime('%d/%m %H:%M') == '30/11 13:33')
t('quem começou fica preso no popup', run_checker('rotina_adm_contagem_lvut_aberta', adm) is False
  and tem_popup_bloqueante_pendente(adm))
t('colega da loja não fica preso', run_checker('rotina_adm_contagem_lvut_aberta', colega) is True)
t('o popup leva para a contagem (/rotina-adm/lvut/ fica livre)', popup.action_url == '/rotina-adm/lvut/'
  and ca.get('/rotina-adm/lvut/')['Location'] == f'/rotina-adm/lvut/{cont.id}/')
h = ca.get(f'/rotina-adm/lvut/{cont.id}/').content.decode()
tela = h[h.index('class="ra-topo"'):h.index('id="lvDados"')]   # só a contagem (o base.html tem outros "Cancelar")
t('tela da contagem: campo de bip e finalizar, sem cancelar', 'id="lvCodigo"' in tela and 'Finalizar contagem' in tela
  and 'Cancelar' not in tela and 'cancelar' not in tela and 'só sai finalizando' in tela.lower())
r = cc.post('/rotina-adm/lvut/iniciar/', {'categoria': 'ELETRONICOS'})
t('colega que pede a mesma categoria cai na mesma contagem', r['Location'] == f'/rotina-adm/lvut/{cont.id}/'
  and ContagemLVUT.objects.filter(loja=gloria, categoria='ELETRONICOS').count() == 1 and len(leu) == 1)
r = ca.post('/rotina-adm/lvut/iniciar/', {'categoria': 'SMARTPHONES'})
t('quem tem contagem aberta não começa outra', r['Location'] == f'/rotina-adm/lvut/{cont.id}/'
  and not ContagemLVUT.objects.filter(categoria='SMARTPHONES').exists())
try:
    with transaction.atomic():
        ContagemLVUT.objects.create(loja=gloria, categoria='ELETRONICOS', centro='065E', iniciada_por=colega)
    t('banco não deixa duas abertas da mesma loja e categoria', False)
except IntegrityError:
    t('banco não deixa duas abertas da mesma loja e categoria', True)
r = cg.post('/rotina-adm/lvut/iniciar/', {'categoria': 'ELETRONICOS', 'loja': camburi.id})
t('loja sem centro SAP não começa', not ContagemLVUT.objects.filter(loja=camburi).exists()
  and 'não tem centro SAP' in cg.get(r['Location']).content.decode())
with mock.patch.object(lvut, 'ler_lvut', side_effect=lvut.SapForaDoAr('Não deu para ler o estoque do SAP agora.')):
    r = cg.post('/rotina-adm/lvut/iniciar/', {'categoria': 'PELICULAS', 'loja': serra.id})
t('SAP fora do ar não começa', not ContagemLVUT.objects.filter(loja=serra).exists()
  and 'Não deu para ler o estoque do SAP' in cg.get(r['Location']).content.decode())
with mock.patch.object(lvut, 'ler_lvut', return_value=([], [], 'm', 'i')):
    r = co.post('/rotina-adm/lvut/iniciar/', {'categoria': 'PELICULAS'})
t('categoria sem nada no LVUT não começa', not ContagemLVUT.objects.filter(loja=serra).exists()
  and 'não há o que contar' in co.get(r['Location']).content.decode())
r = co.post('/rotina-adm/lvut/iniciar/', {'categoria': 'PELICULAS', 'loja': gloria.id})
t('Visualizador não conta outra loja (vale a dele)', not ContagemLVUT.objects.filter(loja=gloria, categoria='PELICULAS').exists())
ContagemLVUT.objects.filter(loja=serra).delete()
lvut.limpar_cache_popup()

print('Bipar (cada bip gravado na hora)')


def bip(cliente, codigo):
    r = cliente.post(f'/rotina-adm/lvut/{cont.id}/bipar/', json.dumps({'codigo': codigo}), content_type='application/json')
    return r.json() if r.status_code == 200 else {'status': r.status_code}


j = bip(ca, '220192950038342')
t('serial conta', j['resultado'] == 'contado' and j['totais']['contados'] == 1 and j['totais']['faltando'] == 5, j)
t('e já está gravado no servidor', LeituraLVUT.objects.filter(contagem=cont, chave='S:220192950038342').exists())
j = bip(cc, ' 2201929500 38342\n')
t('o mesmo serial (com espaço) não conta duas vezes', j['resultado'] == 'repetido' and j['totais']['contados'] == 1, j)
j = bip(ca, '22018937')
t('produto sem serial conta pelo material (1 de 2)', j['resultado'] == 'contado' and '1 de 2' in j['mensagem'], j)
j = bip(cc, '22018937')
t('segunda unidade (de outro aparelho)', j['resultado'] == 'contado' and '2 de 2' in j['mensagem'], j)
j = bip(ca, '22018937')
t('terceira unidade passa do SAP: sobra', j['resultado'] == 'sobra' and j['totais']['sobras'] == 1, j)
j = bip(ca, 'acess01')
t('código em minúsculas conta', j['resultado'] == 'contado', j)
j = bip(ca, 'FONE01')
t('código de produto com serial pede o serial', j['resultado'] == 'serial' and 'serial' in j['mensagem'], j)
j = bip(ca, 'IMEI001')
t('item de outra categoria só avisa', j['resultado'] == 'outra_categoria' and 'Smartphones' in j['mensagem'], j)
j = bip(ca, 'ZZ-DESCONHECIDO')
t('código fora do LVUT vira sobra', j['resultado'] == 'sobra' and j['totais']['sobras'] == 2, j)
j = bip(ca, 'ZZ-DESCONHECIDO')
t('a mesma sobra não entra duas vezes', j['resultado'] == 'repetido' and j['totais']['sobras'] == 2, j)
t('nada de outra categoria nem pedido de serial foi gravado', LeituraLVUT.objects.filter(contagem=cont).count() == 6)
t('outra loja não bipa', bip(co, 'JBL1') == {'status': 403})
t('vazio não grava', bip(ca, '   ')['resultado'] == 'vazio')

h = ca.get(f'/rotina-adm/lvut/{cont.id}/').content.decode()
dados = json.loads(h.split('<script id="lvDados" type="application/json">')[1].split('</script>')[0])
t('recarregar traz todos os bips (rascunho)', len(dados['leituras']) == 6
  and {l['codigo'] for l in dados['leituras']} >= {'220192950038342', 'ACESS01', 'ZZ-DESCONHECIDO'})
t('e o placar', 'id="lvContados">4<' in h, h[h.find('lvContados'):h.find('lvContados') + 30])
e = ca.get(f'/rotina-adm/lvut/{cont.id}/estado/').json()
t('estado (outro aparelho / volta da conexão)', e['ok'] and e['status'] == 'ABERTA' and len(e['leituras']) == 6
  and e['totais']['contados'] == 4)

primeira_q = LeituraLVUT.objects.get(contagem=cont, chave='Q:22018937#1')
r = ca.post(f'/rotina-adm/lvut/{cont.id}/desfazer/', json.dumps({'leitura': primeira_q.id}), content_type='application/json').json()
t('desfazer um bip sem serial', r['ok'] and r['totais']['contados'] == 3)
t('a unidade seguinte assume o número (sem buraco)', list(LeituraLVUT.objects.filter(contagem=cont, chave__startswith='Q:22018937#')
                                                         .values_list('chave', flat=True)) == ['Q:22018937#1'])
sobra = LeituraLVUT.objects.get(contagem=cont, chave='X:ZZ-DESCONHECIDO')
r = ca.post(f'/rotina-adm/lvut/{cont.id}/desfazer/', json.dumps({'leitura': sobra.id}), content_type='application/json').json()
t('desfazer a sobra (bip errado)', r['ok'] and r['totais']['sobras'] == 1 and len(r['leituras']) == 4)
r = co.post(f'/rotina-adm/lvut/{cont.id}/desfazer/', json.dumps({'leitura': primeira_q.id}), content_type='application/json')
t('outra loja não desfaz', r.status_code == 403)
t('outra loja não abre a contagem', co.get(f'/rotina-adm/lvut/{cont.id}/').status_code == 302)

print('Finalizar')
r = ca.post(f'/rotina-adm/lvut/{cont.id}/finalizar/')
cont.refresh_from_db()
res = cont.resultado
t('finaliza e leva ao Centro de Recuperação', r.status_code == 302 and r['Location'].endswith('#raRecuperacao')
  and cont.status == 'FINALIZADA', r.get('Location'))
# Contados: lâmpada serial + 1 lâmpada sem serial + 1 cabo = 3 de 6. Faltando: fone JBL1, 1 lâmpada, 1 cabo.
# Sobra: a 3ª lâmpada sem serial (X:22018937#1).
t('vira a ContagemEstoque da Missão Guardião', res and res.categoria == 'ELETRONICOS' and res.feito_por_id == adm.id
  and res.itens_contados == 7 and res.divergencias == 4, (res.itens_contados, res.divergencias) if res else None)
divs = list(DivergenciaLVUT.objects.filter(contagem=res))
t('cada item divergente separado', sorted((d.tipo, d.codigo) for d in divs) == sorted([
    ('FALTA', 'ACESS01'), ('FALTA', 'JBL1'), ('FALTA', '22018937'), ('SOBRA', '22018937')]), [(d.tipo, d.codigo) for d in divs])
t('sem serial marcado', {d.codigo for d in divs if not d.com_serial} == {'ACESS01', '22018937'})
t('observação com o resumo e a carga', 'por bipagem' in res.observacao and '065E' in res.observacao)
t('popup solta quem começou', run_checker('rotina_adm_contagem_lvut_aberta', adm) is True)
t('bip depois de finalizada não grava', bip(ca, 'JBL1')['resultado'] == 'fechada')
ca.post(f'/rotina-adm/lvut/{cont.id}/finalizar/')
t('finalizar de novo não duplica', ContagemEstoque.objects.filter(loja=gloria).count() == 1)
h = ca.get(f'/rotina-adm/lvut/{cont.id}/').content.decode()
t('a contagem finalizada mostra o resultado', 'Finalizada em' in h and 'JBL1' in h and 'id="lvCodigo"' not in h)

print('Centro de Recuperação LVUT')
h = ca.get('/rotina-adm/').content.decode()
centro = h[h.index('id="raRecuperacao"'):h.index('id="raChecklist"')]
t('mostra os 4 itens em aberto', '4 de 4 em aberto' in centro and 'JBL1' in centro and 'ACESS01' in centro, centro[:400])
# Ciclo 1 (16/12/2026): 10 × divergências regularizadas ÷ encontradas no mês.
t('Recuperação com as 4 divergências em aberto = 0', '<b>0<span>/10</span>' in centro, centro[:600])
t('campo para localizar por bip', 'name="codigo"' in centro and 'acao" value="localizar"' in centro)
r = ca.post('/rotina-adm/recuperacao/', {'acao': 'localizar', 'codigo': 'jbl1'})
t('localizar por bip resolve o item', DivergenciaLVUT.objects.get(contagem=res, codigo='JBL1').resolucao == 'LOCALIZADO')
r = ca.post('/rotina-adm/recuperacao/', {'acao': 'localizar', 'codigo': 'NADA'}, follow=True)
t('código que não falta avisa', 'não está entre os itens faltando' in r.content.decode())
cabo = DivergenciaLVUT.objects.get(contagem=res, codigo='ACESS01')
ca.post('/rotina-adm/recuperacao/', {'divergencia': cabo.id, 'resolucao': 'AJUSTE_SAP', 'observacao': ''})
t('resolver sem evidência não vale', DivergenciaLVUT.objects.get(pk=cabo.pk).resolvida_em is None)
sobra_d = DivergenciaLVUT.objects.get(contagem=res, tipo='SOBRA')
ca.post('/rotina-adm/recuperacao/', {'divergencia': sobra_d.id, 'resolucao': 'LOCALIZADO', 'observacao': 'x'})
t('sobra não se dá como localizada', DivergenciaLVUT.objects.get(pk=sobra_d.pk).resolvida_em is None)
co.post('/rotina-adm/recuperacao/', {'divergencia': cabo.id, 'resolucao': 'AJUSTE_SAP', 'observacao': 'ajuste 123'})
t('outra loja não resolve', DivergenciaLVUT.objects.get(pk=cabo.pk).resolvida_em is None)
ca.post('/rotina-adm/recuperacao/', {'divergencia': cabo.id, 'resolucao': 'AJUSTE_SAP', 'observacao': 'ajuste 123'})
ca.post('/rotina-adm/recuperacao/', {'divergencia': sobra_d.id, 'resolucao': 'TRANSFERENCIA', 'observacao': 'NF 555'})
res.refresh_from_db()
t('ainda falta um item: contagem segue bloqueada', res.regularizada_em is None)
lamp = DivergenciaLVUT.objects.get(contagem=res, tipo='FALTA', codigo='22018937')
r = ca.post('/rotina-adm/recuperacao/', {'divergencia': lamp.id, 'resolucao': 'VENDIDO', 'observacao': 'venda 98765'}, follow=True)
res.refresh_from_db()
t('último item resolvido regulariza a contagem', res.regularizada_em is not None and res.regularizada_por_id == adm.id
  and '4 item(ns) resolvido(s)' in res.regularizacao and 'contagem regularizada' in r.content.decode(), res.regularizacao)
h = r.content.decode()
centro = h[h.index('id="raRecuperacao"'):h.index('id="raChecklist"')]
t('Centro volta a vazio e o Protocolo a 10', 'Nenhuma divergência em aberto' in centro and '10<span>/10</span>' in centro)

antiga = ContagemEstoque.objects.create(loja=gloria, categoria='PELICULAS', data=res.data, divergencias=2,
                                        itens_contados=10, feito_por=adm, observacao='2 películas sumidas')
h = ca.get('/rotina-adm/').content.decode()
t('contagem antiga (digitada) aparece para regularizar inteira', '2 películas sumidas' in h and 'acao" value="contagem"' in h)
ca.post('/rotina-adm/recuperacao/', {'acao': 'contagem', 'contagem': antiga.id, 'regularizacao': ''})
t('sem evidência não regulariza', ContagemEstoque.objects.get(pk=antiga.pk).regularizada_em is None)
ca.post('/rotina-adm/recuperacao/', {'acao': 'contagem', 'contagem': antiga.id, 'regularizacao': 'achadas no depósito'})
t('com evidência regulariza', ContagemEstoque.objects.get(pk=antiga.pk).regularizacao == 'achadas no depósito')

print('Missão Guardião')
h = ca.get('/rotina-adm/guardiao/lvut/').content.decode()
t('aba LVUT começa a contagem por bipagem', '/rotina-adm/lvut/iniciar/' in h and 'Começar contagem por bipagem' in h
  and 'name="itens_contados"' not in h)
r = ca.post('/rotina-adm/lvut/iniciar/', {'categoria': 'SMARTPHONES', 'loja': gloria.id})
nova = ContagemLVUT.objects.filter(loja=gloria, categoria='SMARTPHONES', status='ABERTA').first()
t('e começa', nova is not None and nova.total_esperado == 2 and r['Location'] == f'/rotina-adm/lvut/{nova.id}/')
h = ca.get('/rotina-adm/').content.decode()
t('card mostra "Continuar contagem" com o andamento', 'Continuar contagem · 0/2' in h and f'/rotina-adm/lvut/{nova.id}/' in h)
t('SUPERADMIN nunca fica preso', tem_popup_bloqueante_pendente(chefe) is False)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
