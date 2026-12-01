"""/cameras/ (30/11/2026): conexão direta Intelbras, sem agente — o gravador manda evento + foto.

Pedido: "para as câmeras Intelbras tente usar o SDK com as credenciais que já tem, para não precisar
ficar instalando os agentes" e "use a API https://portal-integracao.intelbras.com.br/cameras-and-gravadores".
O caminho da API que alcança um gravador atrás do roteador da loja é o Upload HTTP (PictureHttpUpload):
o gravador chama /cameras/intelbras/<chave>/.

Cobre: ligar/trocar/desligar a chave; a leitura dos formatos (lote JSON + JPEG em x-mixed-replace,
JSON avulso, texto chave=valor, boundary sem cabeçalho, JPEG com bytes sobrando); o que vira alerta
(movimento com a loja fechada, permanência, objeto retirado), o que não vira (loja aberta, fim do evento,
tolerância de horário), foto atualizando a miniatura, IA e aviso disparados uma vez, agrupamento; câmera
sem imagem; chave inválida, módulo desligado, GET de teste; resposta "OK"; o link de configuração do
gravador; a tela; o JS.

Banco descartável (sqlite, syncdb), sem rede, sem IA de verdade e sem WhatsApp.
"""
import os
import pathlib
import sys
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-cam-intelbras-'))
(PASTA / 'zz_cam_intelbras_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-camint'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-camint-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_cam_intelbras_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import json
import re
import subprocess
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.auth import get_user_model
from django.utils import timezone

from cameras import avisos, ia, intelbras, servicos
from cameras.models import AlertaCamera, Canal, ConfigCameras, Gravador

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
ias, avisados = [], []
mock.patch.object(ia, 'disparar', side_effect=lambda i: ias.append(i)).start()
mock.patch.object(avisos, 'avisar_alerta', side_effect=lambda i: avisados.append(i) or False).start()
mock.patch.object(avisos, 'rotina', return_value=False).start()

JPEG = b'\xff\xd8\xff\xe0' + b'\x00\x10JFIF' + bytes(range(200)) + b'\xff\xd9'

config = ConfigCameras.atual()
config.ativo = True
config.save()
chefe = User.objects.create_user(username='zzcam.chefe', email='zzcam.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Chefe', last_name='ZZ', hierarchy='SUPERADMIN', is_superuser=True)
g = Gravador.objects.create(loja='Loja ZZ Anchieta', serial='ZZ123', usuario='admin', ip_local='192.168.1.108',
                            tolerancia_horario=0, alerta_permanencia=True)
for n in (1, 2, 3, 4):
    Canal.objects.create(gravador=g, numero=n, nome={1: 'Porta', 2: 'Mostruário'}.get(n, ''))
cc = Client(); cc.force_login(chefe)


def horario(fechada):
    """Põe a loja fechada (ou aberta) agora, sem depender da hora em que o teste roda."""
    agora = timezone.localtime()
    if fechada:
        g.abre_as = (agora + timedelta(hours=2)).time().replace(second=0, microsecond=0)
        g.fecha_as = (agora + timedelta(hours=3)).time().replace(second=0, microsecond=0)
    else:
        g.abre_as = (agora - timedelta(hours=1)).time().replace(second=0, microsecond=0)
        g.fecha_as = (agora + timedelta(hours=1)).time().replace(second=0, microsecond=0)
    g.save()


def envio_com_foto(eventos, canal=0, limite='myboundary', foto=JPEG, sobra=b''):
    lote = json.dumps({'Channel': canal, 'TIme': '2026-11-30 22:10:00', 'Events': eventos}).encode()
    return (f'--{limite}\r\nContent-Type: application/json\r\nContent-Length: {len(lote)}\r\n\r\n'.encode() + lote +
            f'\r\n--{limite}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(sobra + foto)}\r\n\r\n'.encode() +
            sobra + foto + f'\r\n--{limite}--\r\n'.encode())


def postar(chave, corpo, tipo='multipart/x-mixed-replace; boundary=myboundary'):
    return Client().post(f'/cameras/intelbras/{chave}/', data=corpo, content_type=tipo)


print('== 1) LIGAR A CONEXÃO DIRETA ==')
r = cc.post(f'/cameras/configuracao/{g.pk}/conexao-direta/', {'acao': 'ligar'})
g.refresh_from_db()
chave = g.chave_upload
t('ligar gera a chave (cifrada; o banco guarda o resumo)', r.status_code == 302 and len(chave) >= 24
  and g.upload_chave_hash == Gravador.resumo(chave) and chave not in g.upload_chave_cifrada)
html = cc.get(f'/cameras/configuracao/{g.pk}/').content.decode()
t('a tela mostra o passo a passo com o endereço desta loja', f'/cameras/intelbras/{chave}/' in html
  and 'Evento › Upload Automático' in html and 'Esperando o 1º envio' in html)
link = intelbras.link_de_configuracao(g, 'portal.zz', chave)
partes = parse_qs(urlsplit(link).query)
t('link de configuração do gravador (configManager setConfig da API Intelbras)',
  link.startswith('http://192.168.1.108/cgi-bin/configManager.cgi?action=setConfig')
  and partes['PictureHttpUpload.Enable'] == ['true']
  and partes['PictureHttpUpload.UploadServerList[0].Uploadpath'] == [f'/cameras/intelbras/{chave}/']
  and partes['PictureHttpUpload.UploadServerList[0].Address'] == ['portal.zz']
  and partes['MotionDetect[3].EventHandler.PictureHttpUploadEnable'] == ['true'], link[:200])
t('o link aparece na tela', 'configManager.cgi?action=setConfig' in html)

print('\n== 2) LER O QUE O GRAVADOR MANDA ==')
ev, foto = intelbras.ler_envio('multipart/x-mixed-replace; boundary=myboundary',
                               envio_com_foto([{'Code': 'VideoMotion', 'Action': 'Start', 'Index': 1, 'Data': {'UTC': 1}}],
                                              sobra=b'lixo-antes'))
t('lote JSON + JPEG: evento, canal e foto recortada', ev and ev[0]['code'] == 'VideoMotion' and ev[0]['index'] == 1
  and foto == JPEG, (ev, foto and len(foto)))
ev, foto = intelbras.ler_envio('application/json', json.dumps({'Code': 'CrossLineDetection', 'Action': 'Pulse', 'Index': 0}).encode())
t('JSON avulso (EventHttpUpload)', [e['code'] for e in ev] == ['CrossLineDetection'] and foto is None)
texto = b'Events[0].EventBaseInfo.Code=TakenAwayDetection\r\nEvents[0].EventBaseInfo.Action=Start\r\nEvents[0].EventBaseInfo.Index=1\r\n'
ev, foto = intelbras.ler_envio('multipart/form-data; boundary=zz',
                               b'--zz\r\nContent-Type: text/plain\r\n\r\n' + texto + b'\r\n--zz\r\nContent-Type: image/jpeg\r\n\r\n' + JPEG + b'\r\n--zz--\r\n')
t('texto chave=valor (eventos inteligentes) + foto', ev and ev[0]['code'] == 'TakenAwayDetection' and ev[0]['index'] == 1 and foto == JPEG, ev)
ev, _ = intelbras.ler_envio('text/plain', b'Code=VideoMotion;action=Start;index=2')
t('texto "Code=...;action=...;index=..."', ev and ev[0]['code'] == 'VideoMotion' and ev[0]['index'] == 2, ev)
ev, foto = intelbras.ler_envio('', b'--outro\r\nContent-Type: application/json\r\n\r\n{"Code":"VideoLoss","Action":"Start","Index":3}\r\n--outro--')
t('boundary achado no corpo quando o cabeçalho não traz', ev and ev[0]['code'] == 'VideoLoss', ev)
t('lixo não quebra nada', intelbras.ler_envio('application/json', b'{quebrado') == ([], None)
  and intelbras.ler_envio('multipart/x-mixed-replace; boundary=x', b'') == ([], None))
t('canal do portal = índice do gravador + 1', intelbras.numero_do_canal({'index': 0, 'channel': None}) == 1
  and intelbras.numero_do_canal({'index': None, 'channel': 2}) == 3)

print('\n== 3) O QUE VIRA ALERTA ==')
horario(fechada=True)
r = postar(chave, envio_com_foto([{'Code': 'VideoMotion', 'Action': 'Start', 'Index': 0, 'Data': {'UTC': 1764540000}}]))
a = AlertaCamera.objects.order_by('-pk').first()
t('o gravador recebe "OK" em texto', r.status_code == 200 and r.content == b'OK' and r['Content-Type'].startswith('text/plain'))
t('movimento com a loja fechada: alerta "Pessoa com a loja fechada" na Porta, com a foto', a and a.tipo == 'FORA_HORARIO'
  and a.canal.numero == 1 and a.foto and 'Porta' in a.motivo and a.detalhes.get('origem') == 'intelbras', a and (a.tipo, a.motivo))
t('a IA olha a foto e o aviso sai, uma vez', ias == [a.id] and avisados == [a.id])
g.refresh_from_db()
t('o portal anota o envio (sem mexer no contato do agente)', g.upload_recebidos == 1 and g.upload_ultimo_em
  and g.upload_ultimo_evento == 'VideoMotion' and g.ultimo_contato is None and g.situacao == 'online')
foto_guardada = servicos.fotos_dos_canais([a.canal_id])
t('a foto atualiza a miniatura da câmera', bool(foto_guardada), foto_guardada and list(foto_guardada)[:1])
postar(chave, envio_com_foto([{'Code': 'VideoMotion', 'Action': 'Start', 'Index': 0}]))
a.refresh_from_db()
t('o mesmo caso soma no alerta aberto (sem IA nem aviso de novo)', a.repeticoes == 2 and ias == [a.id] and len(avisados) == 1)
antes = AlertaCamera.objects.count()
postar(chave, envio_com_foto([{'Code': 'VideoMotion', 'Action': 'Stop', 'Index': 1}]))
t('o fim do evento (Stop) não vira outro alerta', AlertaCamera.objects.count() == antes)
postar(chave, envio_com_foto([{'Code': 'CrossLineDetection', 'Action': 'Start', 'Index': 1}]))
a.refresh_from_db()
t('loja fechada é um caso só: o cruzamento de linha em outra câmera soma no mesmo alerta e sobe a confiança',
  AlertaCamera.objects.filter(tipo='FORA_HORARIO').count() == 1 and a.repeticoes == 3 and a.confianca == 80,
  (a.repeticoes, a.confianca))

horario(fechada=False)
antes = AlertaCamera.objects.count()
postar(chave, envio_com_foto([{'Code': 'VideoMotion', 'Action': 'Start', 'Index': 2}]))
t('movimento com a loja aberta: nenhum alerta, só a foto', AlertaCamera.objects.count() == antes)
postar(chave, envio_com_foto([{'Code': 'StayDetection', 'Action': 'Start', 'Index': 2}]))
c = AlertaCamera.objects.order_by('-pk').first()
t('permanência com a loja aberta: alerta de permanência (ligado nesta loja)', c.tipo == 'PERMANENCIA' and c.canal.numero == 3)
postar(chave, json.dumps({'Code': 'TakenAwayDetection', 'Action': 'Start', 'Index': 1}).encode(), 'application/json')
d = AlertaCamera.objects.order_by('-pk').first()
t('objeto retirado: "Aparelho saiu do mostruário", mesmo sem foto', d.tipo == 'ITEM_SUMIU' and not d.foto)
t('sem foto, a IA não é chamada', d.id not in ias)
g.alerta_permanencia = False
g.save()
antes = AlertaCamera.objects.filter(tipo='PERMANENCIA').count()
postar(chave, envio_com_foto([{'Code': 'WanderDetection', 'Action': 'Start', 'Index': 3}]))
t('permanência desligada na loja: ignora', AlertaCamera.objects.filter(tipo='PERMANENCIA').count() == antes)

# Tolerância: fechou agora, equipe saindo — não é alerta.
agora = timezone.localtime()
g.tolerancia_horario = 60
g.abre_as = (agora - timedelta(hours=5)).time().replace(second=0, microsecond=0)
g.fecha_as = (agora - timedelta(minutes=10)).time().replace(second=0, microsecond=0)
g.save()
antes = AlertaCamera.objects.count()
postar(chave, envio_com_foto([{'Code': 'VideoMotion', 'Action': 'Start', 'Index': 3}]))
t('fechou há 10 min (tolerância 60): equipe saindo, sem alerta', AlertaCamera.objects.count() == antes)

postar(chave, json.dumps({'Code': 'VideoLoss', 'Action': 'Start', 'Index': 3}).encode(), 'application/json')
g.refresh_from_db()
t('câmera sem sinal fica anotada na loja', 'Atenção' in g.upload_ultimo_evento and 'sem sinal' in g.upload_ultimo_evento,
  g.upload_ultimo_evento)

print('\n== 4) SEGURANÇA E LIMITES ==')
r = postar('chave-errada', envio_com_foto([{'Code': 'VideoMotion', 'Action': 'Start', 'Index': 0}]))
t('chave inválida: 404 e nada gravado', r.status_code == 404)
t('GET de teste do gravador/navegador: OK', Client().get(f'/cameras/intelbras/{chave}/').content == b'OK')
config.ativo = False
config.save()
horario(fechada=True)
antes, recebidos = AlertaCamera.objects.count(), Gravador.objects.get(pk=g.pk).upload_recebidos
r = postar(chave, envio_com_foto([{'Code': 'CrossRegionDetection', 'Action': 'Start', 'Index': 0}]))
t('módulo desligado: responde OK (o gravador não reenvia) e não cria alerta', r.content == b'OK'
  and AlertaCamera.objects.count() == antes and Gravador.objects.get(pk=g.pk).upload_recebidos == recebidos + 1)
config.ativo = True
config.save()
velha = chave
cc.post(f'/cameras/configuracao/{g.pk}/conexao-direta/', {'acao': 'trocar'})
g.refresh_from_db()
t('trocar a chave: a antiga para de valer', g.chave_upload != velha and postar(velha, b'').status_code == 404
  and postar(g.chave_upload, b'').status_code == 200)
html_lista = cc.get('/cameras/configuracao/').content.decode()
t('a lista da configuração mostra "Conexão direta" com o último envio', 'Conexão direta · último envio' in html_lista)
cc.post(f'/cameras/configuracao/{g.pk}/conexao-direta/', {'acao': 'desligar'})
g.refresh_from_db()
t('desligar: nenhuma chave vale', not g.conexao_direta and postar(velha, b'').status_code == 404)
outro = User.objects.create_user(username='zzcam.cn', email='zzcam.cn@exemplo-teste.local', password='S3nha!teste',
                                 first_name='CN', last_name='ZZ', hierarchy='PADRAO')
co = Client(); co.force_login(outro)
co.post(f'/cameras/configuracao/{g.pk}/conexao-direta/', {'acao': 'ligar'})
g.refresh_from_db()
t('só o SUPERADMIN liga a conexão direta', not g.conexao_direta)

print('\n== 5) TELA E JS ==')
cc.post(f'/cameras/configuracao/{g.pk}/conexao-direta/', {'acao': 'ligar'})
html = cc.get(f'/cameras/configuracao/{g.pk}/').content.decode()
js = next((s for s in re.findall(r'<script[^>]*>(.*?)</script>', html, re.S) if 'data-copiar' in s), '')
arq = PASTA / 'direta.js'
arq.write_text(js, encoding='utf-8')
try:
    chk = subprocess.run(['node', '--check', str(arq)], capture_output=True, text=True, timeout=30)
    t('JS da tela passa no node --check', chk.returncode == 0, chk.stderr[:300])
except FileNotFoundError:
    print('  (node não encontrado: pulei o --check)')
Gravador.objects.filter(pk=g.pk).update(ip_local='')
html = cc.get(f'/cameras/configuracao/{g.pk}/').content.decode()
t('sem IP do gravador: pede o IP para montar o link', 'Preencha o <strong>IP do gravador na loja</strong>' in html
  and 'configManager.cgi' not in html)

print('\n== 6) SÓ HTTPS E O "NADA CHEGOU" (01/12/2026) ==')
# O portal redireciona a porta 80 (301) e o gravador não segue: a tela não pode oferecer HTTP.
t('a tela não oferece mais "sem HTTPS: 80"', 'sem HTTPS: 80' not in html and '>só HTTPS<' in html)
Gravador.objects.filter(pk=g.pk).update(upload_recebidos=0)
html = cc.get(f'/cameras/configuracao/{g.pk}/').content.decode()
t('sem nenhum envio: explica que o gravador precisa ter Upload HTTP (MHDX 1108 não tem) e o agente',
  'Nada chegou ainda?' in html and 'MHDX 1108' in html and 'use o agente' in html and 'sem HTTPS não chega' in html)
Gravador.objects.filter(pk=g.pk).update(upload_recebidos=3)
html = cc.get(f'/cameras/configuracao/{g.pk}/').content.decode()
t('com envio recebido, o aviso some', 'Nada chegou ainda?' not in html)

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
