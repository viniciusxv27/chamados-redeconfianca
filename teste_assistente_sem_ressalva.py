"""Assistente: sai a ressalva "não foi conferida no Vivo Ligado" que aparecia em toda resposta (28/12/2026).

Pedido: "em /assistente: remover essa frase que aparece em tudo 'que não foi conferida no vivo ligado'".

Cobre: as instruções e o retorno da ferramenta não pedem mais a frase (e proíbem); se o modelo ainda a escrever, ela sai
antes de chegar na tela, na conversa guardada e no que volta ao modelo como histórico; as respostas antigas aparecem sem
ela (sem mexer no banco), na web e no app; quem pergunta da conferência continua recebendo a resposta; a ficha e as
listas não mostram mais "Não conferida". Banco descartável, IA imitada; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-assistente-ressalva-'))
(PASTA / 'zz_assistente_ressalva_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-assistente-ressalva'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-assistente-ressalva-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_assistente_ressalva_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
import json  # noqa: E402
from types import SimpleNamespace as N  # noqa: E402
from unittest import mock  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from assistente import claude_client as cc, conhecimento as con, views  # noqa: E402
from assistente.models import AssistenteMensagem, FichaConhecimento as F  # noqa: E402
from assistente.ressalvas import sem_ressalva  # noqa: E402

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


print('== A frase sai, nas formas em que ela apareceu ==')
BASE = '**Não, não recebe.** Configura MN, com carência de 60 dias.\n\nEsse dependente é gratuito ou pago?'
for frase in (
        'Essas fichas ainda não foram conferidas no Vivo Ligado.',
        'Esta orientação ainda não foi conferida na publicação vigente do Vivo Ligado.',
        '*Vale conferir a publicação vigente no Vivo Ligado, porque algumas fichas ainda não foram conferidas lá.*',
        '*As fichas de realta ainda não foram conferidas no Vivo Ligado, então vale checar a publicação vigente.*',
        'As fichas nº 3, 7 e 12 ainda não foram conferidas no Vivo Ligado, então vale confirmar antes de aplicar.',
        '- As fichas de MN (nº 4) e Upgrade (nº 9) ainda não foram conferidas no Vivo Ligado; vale checar a publicação vigente.',
        '*Obs.: as fichas desse tema ainda não foram conferidas no Vivo Ligado. Vale checar a publicação vigente.*',
        'Ressalva: as fichas que consultei ainda não foram conferidas na publicação vigente do Vivo Ligado.',
        'A busca não trouxe confirmação no Vivo Ligado para essas orientações, então vale conferir a publicação vigente.',
        '_Vale conferir se continua vigente no Vivo Ligado._',
        '> **Atenção:** essa regra não foi confirmada no Vivo Ligado.'):
    t(f'no fim: {frase[:70]}', sem_ressalva(f'{BASE}\n\n{frase}') == BASE, repr(sem_ressalva(f'{BASE}\n\n{frase}')[-120:]))
t('no meio do parágrafo: só a frase sai',
  sem_ressalva('A carência é de 60 dias. Essas fichas ainda não foram conferidas no Vivo Ligado. Ele já instalou?') == 'A carência é de 60 dias. Ele já instalou?')
t('emendada em outra informação: fica a informação',
  sem_ressalva('A ficha de upgrade está **em revisão** e ainda não foi conferida no Vivo Ligado.') == 'A ficha de upgrade está **em revisão**.',
  sem_ressalva('A ficha de upgrade está **em revisão** e ainda não foi conferida no Vivo Ligado.'))
for antes, depois in (
        ('O POP de Controle é de 2023, e as fichas ainda não foram conferidas no Vivo Ligado.', 'O POP de Controle é de 2023.'),
        ('Os dados vêm da política de Ago/2026, que ainda não foi conferida na publicação vigente do Vivo Ligado.', 'Os dados vêm da política de Ago/2026.'),
        ('A ficha 4, que ainda não foi conferida no Vivo Ligado, pede 60 dias.', 'A ficha 4 pede 60 dias.'),
        ('A tabela é de vendas e não foi conferida no Vivo Ligado, então vale checar a publicação vigente.', 'A tabela é de vendas.'),
        ('*Essas fichas não foram conferidas no Vivo Ligado. Vale checar lá.*\n\nPosso ajudar?', 'Posso ajudar?')):
    t(f'emenda: {antes[:60]}', sem_ressalva(antes) == depois, repr(sem_ressalva(antes)))
t('o negrito e a lista de cima não mudam', sem_ressalva('- **A:** 1\n- **B:** 2\n\nEssas fichas não foram conferidas no Vivo Ligado.') == '- **A:** 1\n- **B:** 2')

print('\n== O que não é a ressalva fica ==')
for txt in (BASE, 'A publicação está no Vivo Ligado, em Comunicados.', 'Conferência registrada: Confirmada no Vivo Ligado.',
            'A venda não foi conferida pelo ADM.', 'Leve o caso à gestão, que confere a publicação atual do Vivo Ligado.',
            'Vale conferir a publicação vigente da promoção no link.', 'Confira o POP Realta no Vivo Ligado, em Comunicados.', '```\nnão conferida no Vivo Ligado\n```', ''):
    t(f'fica igual: {txt[:60]!r}', sem_ressalva(txt) == txt, sem_ressalva(txt))
so = 'Essas fichas ainda não foram conferidas no Vivo Ligado.'
t('resposta que é só a frase não vira vazio', sem_ressalva(so) == so)
t('quem pergunta da conferência recebe a resposta', sem_ressalva(so + ' São três.', 'quais fichas não foram conferidas no vivo ligado?') == so + ' São três.')

print('\n== As instruções ==')
S = cc.SYSTEM
for nome, txt in (('SYSTEM', S), ('consultor', con.AVISO_CONSULTOR), ('gestão', con.AVISO_GESTAO)):
    t(f'{nome}: não pede a ressalva', 'ficha ainda não conferida' not in txt and 'avise em uma linha no fim' not in txt)
    t(f'{nome}: proíbe a frase', 'não foi conferida no Vivo Ligado' in txt and 'publicação vigente' in txt)
t('SYSTEM: registrar a conferência continua', 'conhecimento_registrar_conferencia' in S)

User = get_user_model()
sa = User.objects.create_user(username='zz.res.sa', email='zz.res.sa@exemplo-teste.local', password='S3nha!teste', hierarchy='SUPERADMIN', first_name='Sara')
cons = User.objects.create_user(username='zz.res.cn', email='zz.res.cn@exemplo-teste.local', password='S3nha!teste', first_name='Caio', job_title='CONSULTOR DE VENDAS')
ficha = F.objects.create(chave='zz/mn', versao=1, titulo='MN mesmo número', orientacao='Aguardar 60 dias no MN mesmo número.', fonte='Matinal ZZ',
                         status=F.VIGENTE, publico=F.CONSULTOR, vigencia_inicio=timezone.localdate())
for u in (sa, cons):
    r = con.consultar(u, 'Quanto tempo esperar no MN mesmo número?')
    t(f'{u.first_name}: a ficha vem, sem aviso nem etiqueta de não conferida', [f['id'] for f in r['fichas']] == [ficha.pk]
      and 'conferida no Vivo Ligado' not in json.dumps({k: v for k, v in r.items() if k != 'como_usar'}, ensure_ascii=False)
      and not any('Vivo Ligado' in a for a in r['avisos']), r['avisos'])
r = con.consultar(sa, 'a ficha MN mesmo número foi conferida no Vivo Ligado?')
t('gestão que pergunta da conferência vê a situação', r['fichas'] and r['fichas'][0].get('vivo_ligado') == 'Não conferida no Vivo Ligado', r['fichas'])

print('\n== Na conversa ==')
COM = f'{BASE}\n\nEssas fichas ainda não foram conferidas no Vivo Ligado.'
pedidos = []


def chamar(client, modelo, system, tools, messages, codigo, esforco):
    pedidos.append(messages)
    return N(stop_reason='end_turn', content=[N(type='text', text=COM)], usage=None)


AssistenteMensagem.objects.create(user=sa, papel='user', conteudo='recebo nesse movimento?')
AssistenteMensagem.objects.create(user=sa, papel='assistant', conteudo=COM)
c = Client()
c.force_login(sa)
with mock.patch.object(cc, 'pode_usar', return_value=True), mock.patch.object(cc, '_cliente', return_value=(N(), 'claude-haiku-5-5')), mock.patch.object(cc, '_chamar', chamar):
    t('responder devolve sem a frase', cc.responder(sa, 'recebo?') == BASE)
    r = c.post('/assistente/enviar/', json.dumps({'mensagem': 'e se for pago?'}), content_type='application/json')
    t('chat: a resposta sai sem a frase', r.status_code == 200 and r.json().get('resposta') == BASE, r.content[:300])
t('o histórico volta ao modelo sem a frase', 'Vivo Ligado' not in json.dumps(pedidos[-1], ensure_ascii=False) and len(pedidos[-1]) == 3, len(pedidos[-1]))
t('a resposta nova é guardada sem a frase', AssistenteMensagem.objects.filter(papel='assistant').order_by('-pk').first().conteudo == BASE)
antiga = AssistenteMensagem.objects.filter(papel='assistant').order_by('pk').first()
t('a antiga não é mexida no banco', antiga.conteudo == COM)
with mock.patch.object(views.claude_client, 'pode_usar', return_value=True), mock.patch.object(views, 'tem_modo_claude', return_value=True):
    h = c.get('/assistente/').content.decode()
t('/assistente/: a conversa antiga aparece sem a frase', 'Configura MN' in h and 'conferidas no Vivo Ligado' not in h)
r = Client().post('/api/mobile/v1/auth/login/', {'email': sa.email, 'senha': 'S3nha!teste'}, content_type='application/json')
r = Client(HTTP_AUTHORIZATION=f'Bearer {r.json().get("token", "")}').get('/api/mobile/v1/m/assistente/')
corpo = json.dumps(r.json(), ensure_ascii=False)
t('app: idem', r.status_code == 200 and 'Configura MN' in corpo and 'conferidas no Vivo Ligado' not in corpo, (r.status_code, corpo[:200]))

print('\n== Nas telas do conhecimento ==')
for u in (sa, cons):
    cu = Client()
    cu.force_login(u)
    for url in (f'/assistente/conhecimento/fichas/{ficha.pk}/', '/assistente/conhecimento/?q=mesmo+numero&parcial=1',
                *(['/assistente/conhecimento/?aba=fichas'] if u is sa else [])):
        r = cu.get(url)
        h = r.content.decode()
        for x in ('<option value="PENDENTE" >Não conferida no Vivo Ligado</option>', '<option value="PENDENTE">Não conferida no Vivo Ligado</option>'):
            h = h.replace(x, '')   # o filtro da gestão continua
        h = h.replace('<mark>', '').replace('</mark>', '')
        t(f'{u.first_name}: {url.split("conhecimento/")[1]} sem a frase', r.status_code == 200 and 'MN mesmo número' in h and 'Não conferida no Vivo Ligado' not in h
          and 'antes de garantir algo ao cliente' not in h, r.status_code)
con.registrar_conferencia(ficha, F.CONFIRMADA, 'IC ZZ', sa)
c.force_login(sa)
t('ficha confirmada continua mostrando a confirmação', 'Confirmada no Vivo Ligado' in c.get(f'/assistente/conhecimento/fichas/{ficha.pk}/').content.decode())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
