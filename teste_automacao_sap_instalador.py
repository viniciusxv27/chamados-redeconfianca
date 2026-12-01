"""/sap/automacao/ (01/12/2026): a versão nova sobe como instalador (.exe), não mais como .zip. Banco descartável.

Cobre: conferência do .exe, nome/tipo no download (disco e MinIO), a API para quem sabe abrir .exe e
para quem só sabe zip (app antigo e Ponte: continuam na última .zip, com aviso) e o atualizador do app.
"""
import os
import pathlib
import struct
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-automacao-sap-exe-'))
(PASTA / 'zz_automacao_sap_exe_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403

DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3', 'NAME': r'{PASTA}/banco.sqlite3'}}}}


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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-asap-exe'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-asap-exe-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_automacao_sap_exe_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import io
import zipfile

import requests
from django.contrib.auth import get_user_model

from auditoria_sap import automacao
from auditoria_sap.models import ChaveAutomacaoSAP, VersaoAutomacaoSAP
from automacao_sap_cliente import atualizador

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


def exe_bytes(conteudo=b'instalador', dll=False, pe=True):
    cabeca = bytearray(b'MZ' + b'\0' * 0x7E)
    struct.pack_into('<I', cabeca, 0x3C, 0x80)
    coff = struct.pack('<HHIIIHH', 0x14C, 1, 0, 0, 0, 0xE0, 0x2102 if dll else 0x0102)
    return bytes(cabeca) + (b'PE\0\0' if pe else b'XX\0\0') + coff + b'\0' * 64 + conteudo


def instalador(nome='AutomacaoSAP_Setup_v1.3.0.exe', **k):
    return SimpleUploadedFile(nome, exe_bytes(**k), content_type='application/octet-stream')


def zip_antigo():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('AutomacaoSAP\\AutomacaoSAP.exe', b'MZ-antigo')
        zf.writestr('AutomacaoSAP\\_internal\\python315.dll', b'dll')
    return buf.getvalue()


def novo(u, **k):
    return User.objects.create_user(username=f'zzx.{u}', email=f'zzx.{u}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=u.title(), last_name='ZZ', **k)


sa = novo('super', hierarchy='SUPERADMIN')
adm = novo('adm', hierarchy='ADMIN')
from users.models import UserModuleAccess  # noqa: E402
UserModuleAccess.objects.create(user=adm, module_key='sap')
csa, cadm, anon = Client(), Client(), Client()
csa.force_login(sa)
cadm.force_login(adm)
U = '/sap/automacao/'
API = '/sap/automacao/api/versao/'

print('Conferência do instalador')


def motivo(arq, nome):
    try:
        automacao.conferir_instalador(io.BytesIO(arq), nome)
    except automacao.PacoteInvalido as e:
        return str(e)
    return ''


sha, tam = automacao.conferir_instalador(io.BytesIO(exe_bytes()), 'AutomacaoSAP_Setup_v1.3.0.exe')
t('programa do Windows passa e devolve sha256 e tamanho', len(sha) == 64 and tam == len(exe_bytes()))
t('.zip é recusado com o motivo', 'não é mais aceito' in motivo(zip_antigo(), 'AutomacaoSAP_v1.2.1.zip'))
t('outra extensão é recusada', 'instalador (.exe)' in motivo(exe_bytes(), 'AutomacaoSAP.msi'))
t('vazio é recusado', 'vazio' in motivo(b'', 'a_v1.0.0.exe'))
t('sem "MZ" é recusado', 'não é um programa do Windows' in motivo(b'PK\x03\x04' + b'\0' * 200, 'a_v1.0.0.exe'))
t('"MZ" sem a assinatura PE é recusado', 'corrompido' in motivo(exe_bytes(pe=False), 'a_v1.0.0.exe'))
t('"MZ" curto demais é recusado', motivo(b'MZ' + b'\0' * 10, 'a_v1.0.0.exe') != '')
t('DLL é recusada', 'DLL' in motivo(exe_bytes(dll=True), 'a_v1.0.0.exe'))
with mock.patch.object(automacao, 'TAMANHO_MAXIMO', 100):
    t('passa do limite é recusado', 'passa de' in motivo(exe_bytes(), 'a_v1.0.0.exe'))
t('limite coerente para um instalador (150 MB)', automacao.TAMANHO_MAXIMO == 150 * 1024 * 1024)
t('versão sai do nome do instalador', automacao.versao_do_nome('AutomacaoSAP_Setup_v1.3.0.exe') == '1.3.0')

print('Tela e envio')
h = csa.get(U).content.decode()
form = h[h.index('id="automacaoEnviar"'):h.index('</form>', h.index('id="automacaoEnviar"'))]
t('o formulário pede o instalador (.exe), não o zip', 'instalador (.exe)' in form and 'accept=".exe' in form
  and '.zip' not in form and 'Enviar o instalador' in form)
t('o formulário diz o limite', '150' in form)
r = csa.post(U + 'enviar/', {'arquivo': SimpleUploadedFile('AutomacaoSAP_v1.4.0.zip', zip_antigo())}, follow=True)
t('subir .zip é recusado na tela', not VersaoAutomacaoSAP.objects.exists() and 'não é mais aceito' in r.content.decode())
r = csa.post(U + 'enviar/', {'arquivo': instalador(dll=True, nome='x_v1.4.0.exe')}, follow=True)
t('subir DLL é recusado na tela', not VersaoAutomacaoSAP.objects.exists() and 'DLL' in r.content.decode())

# Versão antiga (.zip), de antes de 01/12/2026: entra direto no banco, como ficou em produção.
antiga = VersaoAutomacaoSAP(versao='1.2.1', sha256='0' * 64, tamanho=len(zip_antigo()), enviada_por=sa, notas='zip antigo')
antiga.arquivo.save('AutomacaoSAP_v1.2.1.zip', ContentFile(zip_antigo()), save=False)
import hashlib  # noqa: E402
antiga.sha256 = hashlib.sha256(zip_antigo()).hexdigest()
antiga.save()
t('a versão antiga continua .zip', antiga.formato == 'zip' and antiga.arquivo.name.endswith('AutomacaoSAP_v1.2.1.zip'))

r = csa.post(U + 'enviar/', {'arquivo': instalador(), 'notas': 'primeiro instalador', 'publicar': 'on'}, follow=True)
v130 = VersaoAutomacaoSAP.objects.filter(versao='1.3.0').first()
t('o instalador sobe, publica e guarda versão/tamanho/sha256', v130 is not None and v130.publicada
  and v130.tamanho == len(exe_bytes()) and v130.sha256 == hashlib.sha256(exe_bytes()).hexdigest(),
  [m.message for m in r.context['messages']] if r.context else r.status_code)
t('grava no mesmo armazenamento, como .exe', v130 and v130.arquivo.name == 'automacao_sap/AutomacaoSAP_v1.3.0.exe'
  and v130.formato == 'exe' and (PASTA / 'media' / v130.arquivo.name).read_bytes()[:2] == b'MZ')
t('a mensagem fala do instalador', 'o instalador já sai no botão de baixar' in r.content.decode())

h = cadm.get(U).content.decode()
t('a tela mostra versão, tamanho e data da atual', '1.3.0' in h and 'instalador (.exe)' in h
  and v130.enviada_em.strftime('%d/%m/%Y') in h)
t('o botão baixa o instalador', 'Baixar o instalador 1.3.0' in h and f'/sap/automacao/{v130.id}/baixar/' in h)
t('a lista diz o formato de cada versão', 'instalador .exe' in h and 'Baixar .zip' in h and 'Baixar .exe' in h)
t('a janela da Ponte compara com a última .zip (ela só instala zip)', 'data-versao="1.2.1"' in h)
t('ADMIN não vê o aviso de quem ficou no .zip', 'data-aviso-zip' not in h)
h = csa.get(U).content.decode()
t('quem envia vê o aviso: app do .zip e Ponte ficam na 1.2.1', 'data-aviso-zip' in h and 'continua na 1.2.1' in h)

print('Download pela tela')
r = cadm.get(f'{U}{v130.id}/baixar/')
corpo = b''.join(r.streaming_content)
t('sai o .exe com nome e tipo de programa do Windows', r.status_code == 200 and corpo == exe_bytes()
  and 'attachment' in r['Content-Disposition'] and 'AutomacaoSAP_Instalador_v1.3.0.exe' in r['Content-Disposition']
  and r['Content-Type'] == 'application/vnd.microsoft.portable-executable', (r['Content-Type'], r['Content-Disposition']))
r = cadm.get(f'{U}{antiga.id}/baixar/')
t('a versão antiga continua saindo como .zip', r.status_code == 200 and 'AutomacaoSAP_v1.2.1.zip' in r['Content-Disposition']
  and r['Content-Type'] == 'application/zip' and b''.join(r.streaming_content)[:2] == b'PK')

with mock.patch.object(automacao, 'em_disco', return_value=False), mock.patch('boto3.client') as cliente, \
        mock.patch('django.core.files.storage.default_storage') as armazenamento:
    armazenamento._normalize_name.side_effect = lambda nome: 'media/' + nome
    cliente.return_value.generate_presigned_url.return_value = 'https://minio.exemplo/assinado'
    r = cadm.get(f'{U}{v130.id}/baixar/')
    params = cliente.return_value.generate_presigned_url.call_args.kwargs['Params']
    t('no MinIO: link assinado com nome .exe e tipo de programa', r.status_code == 302 and r['Location'] == 'https://minio.exemplo/assinado'
      and params['Key'].endswith('automacao_sap/AutomacaoSAP_v1.3.0.exe')
      and params['ResponseContentDisposition'] == 'attachment; filename="AutomacaoSAP_Instalador_v1.3.0.exe"'
      and params['ResponseContentType'] == 'application/vnd.microsoft.portable-executable', params)
    t('no MinIO: SigV4', cliente.call_args.kwargs['config'].signature_version == 's3v4')

print('API: quem sabe abrir o instalador')
chave = ChaveAutomacaoSAP.get().chave
d = anon.get(API, {'atual': '1.2.1', 'formatos': 'exe,zip'}, HTTP_X_CHAVE_AUTOMACAO=chave).json()
t('recebe o instalador 1.3.0', d['versao'] == '1.3.0' and d['formato'] == 'exe' and d['atualizar'] is True
  and d['arquivo'] == 'AutomacaoSAP_Instalador_v1.3.0.exe' and d['sha256'] == v130.sha256 and d['instalador'] is None, d)
r = anon.get(d['url'].replace('http://testserver', ''), HTTP_X_CHAVE_AUTOMACAO=chave)
t('o download da API entrega o .exe', r.status_code == 200 and b''.join(r.streaming_content) == exe_bytes()
  and r['Content-Type'] == 'application/vnd.microsoft.portable-executable')
t('"formatos" com lixo cai no zip', automacao.formatos_pedidos('pdf,') == ('zip',)
  and automacao.formatos_pedidos(' EXE ') == ('exe',))

print('API: app antigo e Ponte (sem "formatos", só sabem zip)')
d = anon.get(API, {'atual': '1.2.0'}, HTTP_X_CHAVE_AUTOMACAO=chave).json()
t('continuam recebendo a última .zip', d['versao'] == '1.2.1' and d['formato'] == 'zip' and d['atualizar'] is True
  and d['sha256'] == antiga.sha256 and d['preservar'] == ['config', 'logs'], d)
t('e o aviso de que a 1.3.0 saiu como instalador', d['instalador'] and d['instalador']['versao'] == '1.3.0'
  and 'instalador (.exe)' in d['instalador']['aviso'] and d['instalador']['pagina'] == 'http://testserver/sap/automacao/')
r = anon.get(d['url'].replace('http://testserver', ''), HTTP_X_CHAVE_AUTOMACAO=chave)
t('o zip antigo continua baixando pela API', r.status_code == 200 and b''.join(r.streaming_content) == zip_antigo())
d = anon.get(API, {'atual': '1.2.1'}, HTTP_X_CHAVE_AUTOMACAO=chave).json()
t('quem já está na última .zip não entra em laço de atualização', d['atualizar'] is False and d['versao'] == '1.2.1')
antiga.publicada = False
antiga.save()
d = anon.get(API, {'atual': '1.2.1'}, HTTP_X_CHAVE_AUTOMACAO=chave).json()
t('sem nenhuma .zip publicada: nada a atualizar (não recebe o .exe que não sabe abrir)', d['versao'] is None
  and d['atualizar'] is False and d['instalador']['versao'] == '1.3.0', d)
t('a janela da Ponte fica sem versão para comparar', 'data-versao=""' in cadm.get(U).content.decode())
antiga.publicada = True
antiga.save()

print('Atualizador do app (lado da loja)')
pedidos = []


class Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def abrir(pedido, timeout=None):
    pedidos.append(pedido.full_url)
    url = pedido.full_url.replace('http://testserver', '').replace('http://localhost', '')
    r = anon.get(url, HTTP_X_CHAVE_AUTOMACAO=pedido.get_header('X-chave-automacao') or '')
    if r.status_code != 200:
        raise OSError(f'HTTP {r.status_code}')
    return Resposta(b''.join(r.streaming_content) if r.streaming else r.content)


info = atualizador.consultar('1.2.1', 'http://testserver', chave, abrir=abrir)
t('o atualizador novo diz que sabe abrir .exe e zip', 'formatos=exe%2Czip' in pedidos[-1] and info['formato'] == 'exe'
  and info['versao'] == '1.3.0')
pasta = pathlib.Path(tempfile.mkdtemp(prefix='zz-asap-exe-cliente-'))
info_local = dict(info, url=info['url'].replace('http://testserver', 'http://localhost'))
baixado = atualizador.baixar(info_local, str(pasta / atualizador.nome_do_instalador(info)), chave, abrir=abrir)
t('baixa o instalador e confere o sha256', pathlib.Path(baixado).read_bytes() == exe_bytes()
  and baixado.endswith('AutomacaoSAP_Instalador_v1.3.0.exe'))
t('nome do arquivo baixado é limpo', atualizador.nome_do_instalador({'arquivo': '..\\..\\Windows\\a b.exe'}) == 'ab.exe'
  and atualizador.nome_do_instalador({'arquivo': 'x.bat', 'versao': '1.3.0'}) == 'AutomacaoSAP_Instalador_v1.3.0.exe'
  and atualizador.nome_do_instalador({'versao': '1.3.0"&del'}) == 'AutomacaoSAP_Instalador_v1.3.0.exe')
bat = atualizador.script_do_instalador(r'C:\T\AutomacaoSAP_Instalador_v1.3.0.exe', 4321)
t('o .bat espera o app fechar e abre o instalador', 'PID eq 4321' in bat and 'goto espera' in bat
  and 'start "" "C:\\T\\AutomacaoSAP_Instalador_v1.3.0.exe"' in bat and 'robocopy' not in bat)


class Saiu(Exception):
    pass


def rodar_no_windows(info_portal):
    """atualizar_se_preciso como no .exe empacotado do Windows, sem rede e sem sair do processo."""
    rodou = []
    with mock.patch.object(sys, 'frozen', True, create=True), mock.patch.object(atualizador.os, 'name', 'nt'), \
            mock.patch.object(atualizador, 'consultar', return_value=info_portal), \
            mock.patch.object(atualizador, 'baixar', side_effect=lambda i, destino, c: destino), \
            mock.patch.object(atualizador, 'extrair', return_value=r'C:\T\novo\AutomacaoSAP'), \
            mock.patch.object(atualizador.os, 'remove'), \
            mock.patch.object(atualizador, '_rodar_bat', side_effect=lambda conteudo, temp: rodou.append(conteudo)), \
            mock.patch.object(atualizador.os, '_exit', side_effect=Saiu):
        try:
            atualizador.atualizar_se_preciso('1.2.1', portal='http://testserver', chave='x')
        except Saiu:
            return rodou, True
    return rodou, False


rodou, saiu = rodar_no_windows(info)
t('versão .exe: abre o instalador depois de fechar o app', saiu and len(rodou) == 1
  and 'AutomacaoSAP_Instalador_v1.3.0.exe' in rodou[0] and 'robocopy' not in rodou[0])
rodou, saiu = rodar_no_windows(dict(info, formato='zip', versao='1.2.2'))
t('versão .zip (antiga): continua trocando a pasta como antes', saiu and len(rodou) == 1 and 'robocopy' in rodou[0])
rodou, saiu = rodar_no_windows(dict(info, atualizar=False))
t('nada novo: não fecha o app', not saiu and not rodou)

for v in VersaoAutomacaoSAP.objects.all():
    v.arquivo.delete(save=False)
print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
