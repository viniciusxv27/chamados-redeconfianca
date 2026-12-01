"""/cameras/configuracao/<id>/ (01/12/2026): conexão automática pela API Intelbras, feita pelo agente da loja.

Pedido: "em /cameras/configuracao/{id}/ deve fazer automaticamente a conexão das câmeras, pela API da
Intelbras". O portal não alcança o gravador na rede da loja; o agente alcança. A tela pede, o sinal leva a
tarefa, o agente lê o gravador (modelo, firmware, serial, nome das câmeras), confere o Upload HTTP e, com a
conexão direta ligada e o recurso presente, configura o envio; o resultado volta e aparece na tela.

Cobre: o pedido (só SUPERADMIN, aviso de agente antigo); a tarefa no sinal (com e sem conexão direta, some
depois da resposta); a resposta (guarda modelo/serial, nomes só em canal sem nome, pedido antigo ignorado,
lixo recusado); a tela; o módulo do agente com um gravador simulado (lê tudo; sem Upload HTTP não manda
nada ao gravador; com o recurso aplica os campos e confere o "OK"; senha recusada; gravador fora do ar).

Banco descartável (sqlite, syncdb), sem rede.
"""
import os
import pathlib
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-cam-api-'))
(PASTA / 'zz_cam_api_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-camapi'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-camapi-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_cam_api_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json
import re

import requests
from django.contrib.auth import get_user_model
from django.utils import timezone

from cameras import intelbras
from cameras.models import Canal, ConfigCameras, Gravador

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'agente_cameras'))
import intelbras_api  # noqa: E402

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


config = ConfigCameras.atual()
config.ativo = True
config.save()
chefe = User.objects.create_user(username='zzapi.chefe', email='zzapi.chefe@exemplo-teste.local', password='x',
                                 first_name='ZZ', last_name='Chefe', hierarchy='SUPERADMIN')
outro = User.objects.create_user(username='zzapi.cn', email='zzapi.cn@exemplo-teste.local', password='x',
                                 first_name='ZZ', last_name='CN', hierarchy='PADRAO')
g = Gravador.objects.create(loja='Loja ZZ Api', serial='ZZ1', usuario='admin', ip_local='192.168.1.108',
                            tem_equipamento=True, versao_agente='2.2')
g.definir_senha('segredo-do-gravador')
for n in (1, 2, 3):
    Canal.objects.create(gravador=g, numero=n, nome={1: 'Porta'}.get(n, ''))
token = g.gerar_token()
ag = {'HTTP_AUTHORIZATION': f'Bearer {token}'}
cc = Client(); cc.force_login(chefe)
co = Client(); co.force_login(outro)


def sinal(versao='2.2'):
    r = Client().post('/cameras/agente/sinal/', {'versao': versao}, **ag)
    return r.json()


print('== 1) O PEDIDO NA TELA ==')
html = cc.get(f'/cameras/configuracao/{g.pk}/').content.decode()
t('a tela tem o cartão da conexão automática', 'Conexão automática (API Intelbras)' in html and 'Conectar automaticamente' in html)
t('avisa quando o agente da loja é antigo (2.2)', 'a conexão automática vem a partir da <strong>3.2</strong>' in html)
t('sem pedido, o sinal não leva tarefa', sinal().get('intelbras_api') is None)
co.post(f'/cameras/configuracao/{g.pk}/conectar-api/')
g.refresh_from_db()
t('só o SUPERADMIN pede', g.api_pedido_em is None)
r = cc.post(f'/cameras/configuracao/{g.pk}/conectar-api/', follow=True)
g.refresh_from_db()
t('o SUPERADMIN pede', g.api_pedido_em is not None and g.api_esperando)
t('com o aviso de agente antigo', 'a partir da 3.2' in r.content.decode())

print('\n== 2) A TAREFA NO SINAL ==')
s = sinal()
tarefa = s.get('intelbras_api') or {}
t('o sinal leva o pedido', tarefa.get('pedido') == g.api_pedido_em.isoformat(), tarefa)
t('sem conexão direta, nada para configurar', tarefa.get('upload') is None)
chave = g.gerar_chave_upload()
g.refresh_from_db()
tarefa = sinal().get('intelbras_api') or {}
campos = dict((k, v) for k, v in (tarefa.get('upload') or {}).get('campos', []))
t('com a conexão direta ligada, leva os campos do Upload HTTP',
  campos.get('PictureHttpUpload.Enable') == 'true' and campos.get('PictureHttpUpload.UploadServerList[0].Port') == '443'
  and campos.get('PictureHttpUpload.UploadServerList[0].Uploadpath') == f'/cameras/intelbras/{chave}/'
  and campos.get('PictureHttpUpload.UploadServerList[0].Address') == 'testserver', campos)
t('os mesmos campos do link da tela', intelbras.link_de_configuracao(g, 'testserver', chave).count('PictureHttpUpload.Enable=true') == 1)

print('\n== 3) A RESPOSTA DO AGENTE ==')
def responder(dados):
    return Client().post('/cameras/agente/intelbras-api/', data=json.dumps(dados), content_type='application/json', **ag)
r = responder({'pedido': '2000-01-01T00:00:00+00:00', 'dispositivo': {'modelo': 'XX'}})
g.refresh_from_db()
t('resposta de pedido antigo é ignorada', r.status_code == 200 and r.json().get('ignorado') and g.api_esperando)
r = Client().post('/cameras/agente/intelbras-api/', data='nao é json', content_type='application/json', **ag)
t('JSON quebrado: 400', r.status_code == 400)
r = Client().post('/cameras/agente/intelbras-api/', data='{}', content_type='application/json')
t('sem token: 401', r.status_code == 401)
r = responder({'pedido': tarefa['pedido'], 'dispositivo': {'modelo': 'MHDX 1108', 'firmware': '4.000', 'serial': 'VEPH'},
               'canais': [{'numero': 1, 'nome': 'CAM 1'}, {'numero': 2, 'nome': 'Caixa'}, {'numero': 4, 'nome': 'CAM 4'},
                          {'numero': 99, 'nome': 'lixo'}, {'numero': 'x'}],
               'upload': {'estado': 'SEM_SUPORTE', 'mensagem': 'Este gravador não tem Upload HTTP.'}, 'erro': ''})
g.refresh_from_db()
nomes = dict(g.canais.values_list('numero', 'nome'))
t('guarda o resultado e para de esperar', r.status_code == 200 and not g.api_esperando and g.api_resultado.get('modelo') == 'MHDX 1108')
t('modelo e serial vão para o gravador', g.modelo_detectado == 'MHDX 1108' and g.serial_detectado == 'VEPH')
t('nome da câmera só entra onde estava vazio (o da tela manda)', nomes.get(1) == 'Porta' and nomes.get(2) == 'Caixa', nomes)
t('câmera nova do gravador vira canal; número fora de 1–64 é descartado', nomes.get(4) == 'CAM 4' and 99 not in nomes, nomes)
t('a tarefa some do sinal', sinal().get('intelbras_api') is None)
html = cc.get(f'/cameras/configuracao/{g.pk}/').content.decode()
t('a tela mostra o que foi lido', 'MHDX 1108' in html and 'Não tem' in html and 'Conectar de novo' in html and 'Caixa' in html)
Gravador.objects.filter(pk=g.pk).update(versao_agente='3.2')
html = cc.get(f'/cameras/configuracao/{g.pk}/').content.decode()
t('agente 3.2: sem o aviso de versão', 'a partir da <strong>3.2</strong>' not in html)

print('\n== 4) O MÓDULO DO AGENTE (gravador simulado) ==')


class Resposta:
    def __init__(self, status, texto):
        self.status_code, self.text = status, texto


class GravadorFalso:
    def __init__(self, upload=True, senha_ok=True, fora=False):
        self.upload, self.senha_ok, self.fora = upload, senha_ok, fora
        self.pedidos, self.auth = [], None

    def get(self, url, timeout=None):
        self.pedidos.append(url)
        if self.fora:
            raise requests.ConnectionError('fora')
        if not self.senha_ok:
            return Resposta(401, '')
        if 'getDeviceType' in url:
            return Resposta(200, 'type=MHDX 1108\r\n')
        if 'getSoftwareVersion' in url:
            return Resposta(200, 'version=4.000.00IB003.0,build:2023-06-05\r\n')
        if 'getSerialNo' in url:
            return Resposta(200, 'sn=VEPH2801970S2\r\n')
        if 'name=ChannelTitle' in url:
            return Resposta(200, 'table.ChannelTitle[0].Name=CAM 1\r\ntable.ChannelTitle[1].Name=Caixa\r\n')
        if 'name=PictureHttpUpload' in url:
            return Resposta(200, 'table.PictureHttpUpload.Enable=false\r\n') if self.upload else Resposta(400, 'Error\r\nBad Request!')
        if 'action=setConfig' in url:
            return Resposta(200, 'OK')
        return Resposta(404, '')


grav = {'ip': '192.168.1.108', 'usuario': 'admin', 'senha': 'x'}
falso = GravadorFalso(upload=False)
r = intelbras_api.executar(grav, {'pedido': 'p1', 'upload': {'campos': [['PictureHttpUpload.Enable', 'true']]}}, sessao=falso)
t('lê modelo, firmware e serial', r['dispositivo'] == {'modelo': 'MHDX 1108', 'firmware': '4.000.00IB003.0,build:2023-06-05',
                                                        'serial': 'VEPH2801970S2'}, r['dispositivo'])
t('lê o nome de cada câmera', r['canais'] == [{'numero': 1, 'nome': 'CAM 1'}, {'numero': 2, 'nome': 'Caixa'}], r['canais'])
t('sem Upload HTTP: avisa e não manda nada ao gravador', r['upload']['estado'] == 'SEM_SUPORTE'
  and not any('setConfig' in u for u in falso.pedidos))
t('o pedido volta junto', r['pedido'] == 'p1' and r['erro'] == '')
falso = GravadorFalso(upload=True)
r = intelbras_api.executar(grav, {'pedido': 'p2', 'upload': {'campos': [['PictureHttpUpload.Enable', 'true'],
                                                                         ['PictureHttpUpload.UploadServerList[0].Port', '443']]}},
                           sessao=falso)
cfg = [u for u in falso.pedidos if 'setConfig' in u]
t('com o recurso: aplica os campos do portal', r['upload']['estado'] == 'OK' and len(cfg) == 1
  and 'PictureHttpUpload.Enable=true' in cfg[0] and 'UploadServerList[0].Port=443' in cfg[0], cfg)
t('pela API do gravador (configManager.cgi, http na rede da loja)', cfg[0].startswith('http://192.168.1.108:80/cgi-bin/configManager.cgi?action=setConfig&'))
r = intelbras_api.executar(grav, {'pedido': 'p3', 'upload': None}, sessao=GravadorFalso(upload=True))
t('com o recurso e a direta desligada: só diz que tem', r['upload']['estado'] == 'DISPONIVEL')
r = intelbras_api.executar(grav, {'pedido': 'p4'}, sessao=GravadorFalso(senha_ok=False))
t('senha recusada vira erro legível', 'recusou o usuário/senha' in r['erro'])
r = intelbras_api.executar(grav, {'pedido': 'p5'}, sessao=GravadorFalso(fora=True))
t('gravador fora do ar vira erro legível', 'não respondeu' in r['erro'])
r = intelbras_api.executar({'ip': ''}, {'pedido': 'p6'})
t('sem IP: erro, sem tentar', 'Sem o IP' in r['erro'])
s = GravadorFalso()
intelbras_api.Gravador('1.2.3.4', 'admin', 'x', sessao=s)
t('só Digest (a senha não vai aberta na rede)', type(s.auth).__name__ == 'HTTPDigestAuth')

print('\n== 5) O AGENTE CHAMA E DEVOLVE ==')
fonte = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'agente_cameras', 'agente.py'), encoding='utf-8').read()
t('agente 3.2', "VERSAO = '3.2'" in fonte)
t('roda a tarefa do sinal uma vez por pedido, fora do laço', "resposta.get('intelbras_api')" in fonte
  and "tarefa.get('pedido') != ultima_tarefa_api" in fonte and "name='intelbras-api'" in fonte)
t('o instalador leva o módulo novo', "'intelbras_api.py'" in open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                     'agente_cameras', 'construir_instalador.py'), encoding='utf-8').read())

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
