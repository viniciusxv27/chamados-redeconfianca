"""Suporte (24/12/2026): a categoria avisa um grupo do WhatsApp (Evolution) a cada suporte aberto. Banco descartável, envio falso.

Pedido: "Na edição de categoria, Permita colocar o id do grupo da evolution e ativar a mensagem".
"""
import json
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-suporte-grupo-'))
(PASTA / 'zz_suporte_grupo_settings.py').write_text(f"""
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
BASE_URL = 'https://portal.exemplo-teste.local'
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-supgr'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-supgr-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_suporte_grupo_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()

from django.core.management import call_command
from django.test import Client
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

import requests
from django.contrib.auth import get_user_model

from projects.models_chat import SupportAgent, SupportCategory, SupportChat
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

ti = Sector.objects.create(name='TI ZZ')
loja = Sector.objects.create(name='Loja ZZ')


def novo(u, **k):
    k.setdefault('hierarchy', 'PADRAO')
    return User.objects.create_user(username=f'zzc.{u}', email=f'zzc.{u}@exemplo-teste.local', password='S3nha!teste',
                                    first_name=u.title(), last_name='ZZ', **k)


chefe = novo('chefe', hierarchy='SUPERADMIN', is_superuser=True)
agente = novo('agente', sector=ti)
agente.sectors.add(ti)
gestora = novo('gestora', sector=ti)
sem_impulso = novo('semimpulso', sector=ti)
sem_impulso.sectors.add(ti)
outro = novo('outro', sector=ti)
outro.sectors.add(ti)
lojista = novo('lojista', sector=loja)
for u in (agente, sem_impulso, outro):
    SupportAgent.objects.create(user=u, is_active=True)

URL = '/projects/support/api/categories/'
GRUPO = '120363000000000001@g.us'
cat = SupportCategory.objects.create(name='SUPORTE ZZ', sector=ti)
outra = SupportCategory.objects.create(name='OUTRA ZZ', sector=ti)
supervisor = novo('supervisor', hierarchy='SUPERVISOR', sector=ti)
supervisor.sectors.add(ti)
de_fora = novo('defora', hierarchy='SUPERVISOR', sector=loja)
de_fora.sectors.add(loja)
c = {}
for u in (chefe, agente, lojista, supervisor, de_fora):
    c[u.first_name.lower()] = Client()
    c[u.first_name.lower()].force_login(u)

enviadas = []
resposta = [(True, 'ok')]


def falso_envio(destino, texto, **k):
    enviadas.append((destino, texto))
    if isinstance(resposta[0], Exception):
        raise resposta[0]
    return resposta[0]


mock.patch('core.evolution.enviar_texto', falso_envio).start()


def salvar(quem, categoria=cat, **k):
    d = {'action': 'update', 'category_id': categoria.pk, 'name': categoria.name, 'description': 'zz',
         'request_customer_cpf': False, 'default_agent_ids': [], **k}
    r = c[quem].post(URL, json.dumps(d), content_type='application/json')
    categoria.refresh_from_db()
    return r


def abrir(categoria=cat, titulo='TI ZZ - SUPORTE ZZ', mensagem='O sistema travou'):
    enviadas.clear()
    return c['lojista'].post('/projects/support/chat/create/', {
        'title': titulo, 'message': mensagem, 'sector_id': categoria.sector_id, 'category_id': categoria.pk}).json()


print('Configurar na categoria')
t('nasce desligado', not cat.avisar_grupo and cat.grupo_whatsapp == '')
abrir()
t('desligado não avisa', enviadas == [])
r = salvar('supervisor', avisar_grupo=True, grupo_whatsapp='')
t('ligar sem o ID é recusado', r.json()['success'] is False and not cat.avisar_grupo, r.content)
r = salvar('supervisor', avisar_grupo=True, grupo_whatsapp='grupo da loja', name='MUDOU')
t('ID que não é de grupo é recusado, sem salvar nada', r.json()['success'] is False and cat.name == 'SUPORTE ZZ', r.content)
r = salvar('supervisor', avisar_grupo=True, grupo_whatsapp='5527999990000')
t('telefone não passa por grupo', r.json()['success'] is False, r.content)
for escrito in ('120363000000000001', ' 120363000000000001@g.us ', '120363000000000001-group'):
    r = salvar('supervisor', avisar_grupo=True, grupo_whatsapp=escrito)
    t(f'aceita "{escrito.strip()}"', r.json()['success'] and cat.avisar_grupo and cat.grupo_whatsapp == GRUPO, cat.grupo_whatsapp)
r = salvar('supervisor', avisar_grupo=True, grupo_whatsapp='5527999990000-1612196334')
t('aceita o ID de grupo antigo', cat.grupo_whatsapp == '5527999990000-1612196334@g.us')
salvar('supervisor', avisar_grupo=True, grupo_whatsapp=GRUPO)
r = salvar('supervisor')
t('salvar sem mandar os campos mantém o aviso', cat.avisar_grupo and cat.grupo_whatsapp == GRUPO)
r = salvar('lojista', avisar_grupo=False)
t('quem não gere não muda', r.status_code == 403 and cat.avisar_grupo)
r = salvar('defora', avisar_grupo=False)
t('nem quem é de outro setor', r.status_code == 403 and cat.avisar_grupo)


def lista(quem):
    return next((x for x in c[quem].get(URL).json()['categories'] if x['id'] == cat.pk), {})


t('quem gere vê o grupo e a chave', lista('supervisor').get('grupo_whatsapp') == GRUPO and lista('supervisor').get('avisar_grupo') is True)
t('o atendente que não edita não recebe o ID do grupo', lista('agente') and 'grupo_whatsapp' not in lista('agente'))
h = c['chefe'].get('/projects/support/admin/template/').content.decode()
t('a tela de edição tem os dois campos', 'id="editCategoryGrupo"' in h and 'id="editCategoryAvisarGrupo"' in h)

print('Abrir o suporte')
d = abrir(mensagem='Cliente 529.982.247-25 e 52998224725 sem acesso, venda 12345678901')
t('abre e avisa uma vez, no grupo da categoria', d['success'] and [e[0] for e in enviadas] == [GRUPO], enviadas)
txt = enviadas[0][1] if enviadas else ''
t('diz categoria, protocolo, quem abriu e a loja', all(x in txt for x in ('SUPORTE ZZ', d['protocol'], 'Lojista ZZ', 'Loja ZZ')), txt)
t('leva o assunto, a mensagem e o link do painel', 'sem acesso' in txt
  and 'https://portal.exemplo-teste.local/projects/support/admin/template/' in txt, txt)
t('o CPF não vai para o grupo, o número da venda vai', '529.982' not in txt and '52998224725' not in txt and '12345678901' in txt, txt)
abrir(mensagem='x' * 3000)
t('mensagem longa é cortada', enviadas and len(enviadas[0][1]) < 1200)
abrir(outra)
t('outra categoria não avisa', enviadas == [])
antes = SupportChat.objects.count()
c['lojista'].post('/projects/support/chat/create/', {'title': '', 'message': '', 'category_id': cat.pk})
t('abertura recusada não avisa', enviadas == [] and SupportChat.objects.count() == antes)
chat = SupportChat.objects.filter(category=cat).first()
c['lojista'].post(f'/projects/support/chat/{chat.pk}/send/', {'message': 'mais uma mensagem'})
t('mensagem nova em suporte já aberto não avisa', enviadas == [])
salvar('supervisor', avisar_grupo=False, grupo_whatsapp=GRUPO)
abrir()
t('desligar para o aviso e guarda o ID', enviadas == [] and cat.grupo_whatsapp == GRUPO)

print('Quando o WhatsApp falha')
salvar('supervisor', avisar_grupo=True, grupo_whatsapp=GRUPO)
resposta[0] = (False, 'HTTP 404: grupo não encontrado')
d = abrir()
cat.refresh_from_db()
t('o suporte abre do mesmo jeito', d['success'])
t('a falha aparece para quem gere', 'grupo não encontrado' in cat.grupo_whatsapp_erro and 'grupo não encontrado' in lista('supervisor').get('grupo_whatsapp_erro', ''))
resposta[0] = RuntimeError('caiu')
t('nem erro inesperado impede a abertura', abrir()['success'])
resposta[0] = (True, 'ok')
abrir()
cat.refresh_from_db()
t('o envio seguinte que dá certo limpa a falha', cat.grupo_whatsapp_erro == '')
resposta[0] = (False, 'zz falhou')
abrir()
salvar('supervisor', avisar_grupo=True, grupo_whatsapp='120363000000000002')
t('trocar o grupo também limpa', cat.grupo_whatsapp_erro == '' and cat.grupo_whatsapp == '120363000000000002@g.us')
resposta[0] = (True, 'ok')

print('Tratativa do /fibras')
from fibras.models import Fibra  # noqa: E402
fixa = SupportCategory.objects.create(name='SUPORTE FIXA', sector=ti, avisar_grupo=True, grupo_whatsapp=GRUPO)
fibra = Fibra.objects.create(numero_da_venda='ZZ1', cliente='Cliente ZZ')
enviadas.clear()
c['chefe'].post(f'/fibras/{fibra.pk}/incidente/', {'observacao': 'Sem sinal no endereço'})
t('a tratativa aberta em /fibras também avisa', [e[0] for e in enviadas] == [GRUPO] and 'Sem sinal' in enviadas[0][1], enviadas)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
