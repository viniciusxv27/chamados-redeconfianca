"""Resumo diário do acompanhamento das canceladas e pendentes no WhatsApp (/fibras/acompanhamento/).

Pedidos: 21/12/2026 "Sempre que entrar ou mudar status deve mandar mensagem informando, grupo:
120363408977177102" e, no mesmo dia, "Pare as mensagens, mande somente 1 resumo diario".

Cobre:
- mudar status (à mão, em lote) e cruzar o acompanhamento não mandam mais nada na hora;
- o resumo diário é UMA mensagem no grupo: o que entrou e o que mudou de status desde o último resumo
  (venda, cliente, loja, de → para) e o panorama (por status, sem contato de recuperação, por loja) com o link;
- o resumo seguinte não repete o que já foi; sem novidade, sai só o panorama;
- muitas vendas: continua uma mensagem só (a lista corta com "e mais N");
- envio que falha não marca nada (vai no resumo seguinte); fora do mês anterior/atual não entra;
- o que já estava no acompanhamento antes do aviso existir não aparece como "entrou".

Banco descartável; o envio é um dublê (nada sai para o WhatsApp).
"""
import os
import pathlib
import sys
import tempfile
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-faviso-'))
(PASTA / 'zz_faviso_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fav'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-faviso-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_faviso_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
os.environ['RC_TESTE_AVISO_FIBRAS'] = '1'   # liga o aviso neste teste (nos outros ele não roda)
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from datetime import date, timedelta  # noqa: E402


ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


from datetime import datetime  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from fibras import acompanhamento as ac  # noqa: E402
from fibras.models import AcessoFibras, AcompanhamentoFibra as A, ContatoRecuperacao, Fibra, FibraStatusHistory  # noqa: E402
from fibras.permissoes import pode  # noqa: E402

User = get_user_model()
HOJE = date(2026, 12, 18)
sa = User.objects.create_user(username='zz.sa', email='zz.sa@exemplo-teste.local', password='x', hierarchy='SUPERADMIN')
gestor = User.objects.create_user(username='zz.gestor', email='zz.g@exemplo-teste.local', password='x', hierarchy='PADRAO')
cn = User.objects.create_user(username='zz.cn', email='zz.cn@exemplo-teste.local', password='x', hierarchy='PADRAO')
AcessoFibras.objects.create(user=gestor, permissoes=['acompanhamento.gerir'])
AcessoFibras.objects.create(user=cn, permissoes=['modulo.ver', 'rede.ver'])

n = [0]


def venda(dia, status, cpf='111', pdv='LOJA A', cliente='Cliente'):
    n[0] += 1
    return Fibra.objects.create(numero_da_venda=f'V{n[0]}', cpf=cpf, status=status, data_da_venda=dia, pdv=pdv,
                                cliente=cliente, vendedor='Fulano')


def hist(f, ant, novo, quando):
    h = FibraStatusHistory.objects.create(fibra=f, status_anterior=ant, status_novo=novo)
    FibraStatusHistory.objects.filter(pk=h.pk).update(alterado_em=timezone.make_aware(quando))



from fibras import aviso_acompanhamento as av  # noqa: E402
from fibras.services import change_status  # noqa: E402

GRUPO = '120363408977177102@g.us'
enviadas = []
falhar = [False]


def dublê(numero, texto, **kw):
    if falhar[0]:
        return False, 'HTTP 500: fora do ar'
    enviadas.append((numero, texto))
    return True, '{"key": {"id": "zz"}}'


mock.patch('core.evolution.enviar_texto', dublê).start()
mock.patch.object(timezone, 'localdate', lambda *a, **k: HOJE).start()

print('== 1 · o que já estava antes do aviso ==')
velha = venda(date(2026, 12, 1), Fibra.STATUS_CANCELADO, cpf='050', cliente='Cliente Velha')
ac.sincronizar(HOJE)
A.objects.update(status_avisado='', avisado_em=None)
av.marcar_existentes_como_avisadas()        # o que a migração fez com o que já existia
t('ficou marcado com o status de hoje', A.objects.get(fibra=velha).status_avisado == Fibra.STATUS_CANCELADO)

print('== 2 · nada sai na hora ==')
nova = venda(date(2026, 12, 15), Fibra.STATUS_PENDENTE_AGENDAMENTO, cpf='060', pdv='ZZ LOJA CENTRO',
             cliente='Maria Teste')
ac.sincronizar(HOJE)
t('venda que entrou não manda mensagem na hora', enviadas == [], enviadas)
muda = venda(date(2026, 12, 2), Fibra.STATUS_CANCELADO, cpf='061', pdv='ZZ LOJA NORTE', cliente='Joana Muda')
ac.sincronizar(HOJE)
av.marcar_existentes_como_avisadas()
A.objects.filter(fibra=nova).update(status_avisado='', avisado_em=None)   # nova segue "entrou"
change_status(muda, Fibra.STATUS_AGENDADO, changed_by=sa)
t('mudança à mão não manda mensagem na hora', enviadas == [], enviadas)
Fibra.objects.filter(pk=velha.pk).update(status=Fibra.STATUS_INSTALADO)   # como o cruzamento faz (em lote)
ac.sincronizar(HOJE)
t('mudança em lote também não', enviadas == [], enviadas)

print('== 3 · o resumo diário ==')
ContatoRecuperacao.objects.create(acompanhamento=A.objects.get(fibra=muda), canal='telefone', resultado='retornar',
                                  autor=sa)
r = av.resumo_diario(HOJE)
t('uma mensagem só, para o grupo', len(enviadas) == 1 and enviadas[0][0] == GRUPO, enviadas)
texto = enviadas[0][1] if enviadas else ''
t('título com o dia', 'Resumo' in texto and '18/12/2026' in texto, texto)
t('o que entrou: venda, cliente, loja e status', 'Entraram' in texto and nova.numero_da_venda in texto
  and 'Maria Teste' in texto and 'ZZ LOJA CENTRO' in texto and 'Pendente agendamento' in texto, texto)
t('o que mudou: de → para', 'Mudaram de status' in texto and f'{muda.numero_da_venda}' in texto
  and 'Cancelado → Agendado' in texto and 'Cancelado → Instalado' in texto, texto)
t('panorama por status', 'Panorama' in texto and 'Agendado' in texto, texto)
t('sem contato de recuperação', 'Sem contato de recuperação' in texto, texto)
t('por loja', 'ZZ LOJA CENTRO' in texto.split('Panorama', 1)[-1], texto)
t('link do acompanhamento sem contato', '/fibras/acompanhamento/?mes=ambos&contato=nao' in texto, texto)
t('sem CPF', '060' not in texto.replace(nova.numero_da_venda, '') and '061' not in texto.replace(muda.numero_da_venda, ''),
  texto)
t('o resumo devolve as contas', r and r.get('entraram') == 1 and r.get('mudaram') == 2, r)

print('== 4 · o resumo seguinte não repete ==')
enviadas.clear()
av.resumo_diario(HOJE)
texto = enviadas[0][1] if enviadas else ''
t('sai de novo uma mensagem (só o panorama)', len(enviadas) == 1 and 'Panorama' in texto, enviadas)
t('sem repetir quem já foi', 'Maria Teste' not in texto and 'Cancelado → Agendado' not in texto, texto)
t('diz que não houve novidade', 'Nenhuma venda entrou' in texto and 'Nenhuma mudança de status' in texto, texto)

print('== 5 · muitas vendas: uma mensagem só ==')
enviadas.clear()
lote = [venda(date(2026, 12, 16), Fibra.STATUS_CANCELADO, cpf=f'7{i:02d}', cliente=f'Lote {i}') for i in range(60)]
ac.sincronizar(HOJE)
r = av.resumo_diario(HOJE)
texto = enviadas[0][1] if enviadas else ''
t('60 de uma vez continuam numa mensagem só', len(enviadas) == 1 and r.get('entraram') == 60, (len(enviadas), r))
t('a lista corta com "e mais"', 'e mais' in texto and len(texto) < 9000, len(texto))
t('e todas ficam marcadas', not A.objects.filter(fibra__in=lote, avisado_em__isnull=True).exists())

print('== 6 · falhou, fica para o próximo ==')
enviadas.clear()
outra = venda(date(2026, 12, 17), Fibra.STATUS_PROBLEMA, cpf='080', cliente='Cliente Falha')
ac.sincronizar(HOJE)
falhar[0] = True
try:
    av.resumo_diario(HOJE)
    quebrou = False
except RuntimeError:
    quebrou = True
t('envio que falha avisa o agendador (erro) e não marca', quebrou and A.objects.get(fibra=outra).avisado_em is None)
falhar[0] = False
av.resumo_diario(HOJE)
t('no resumo seguinte ela vem', len(enviadas) == 1 and 'Cliente Falha' in enviadas[0][1], enviadas)

print('== 7 · fora do mês anterior/atual não entra ==')
enviadas.clear()
antiga = venda(date(2026, 10, 5), Fibra.STATUS_CANCELADO, cpf='090', cliente='Cliente Outubro')
A.objects.create(fibra=antiga, mes=date(2026, 10, 1), status_entrada=Fibra.STATUS_CANCELADO)
av.resumo_diario(HOJE)
t('outubro não aparece', 'Cliente Outubro' not in (enviadas[0][1] if enviadas else ''), enviadas)

print('== 8 · desligado nos outros testes ==')
os.environ['RC_TESTE_AVISO_FIBRAS'] = '0'
enviadas.clear()
av.resumo_diario(HOJE)
t('com o aviso desligado nos testes, não manda', enviadas == [], enviadas)
os.environ['RC_TESTE_AVISO_FIBRAS'] = '1'
t('o resumo está no agendador diário (8h)', any(x[0] == 'fibras_acompanhamento_resumo'
                                                and x[2] == 'fibras.aviso_acompanhamento.resumo_diario'
                                                for x in __import__('core.agendador_diario', fromlist=['TAREFAS']).TAREFAS))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
