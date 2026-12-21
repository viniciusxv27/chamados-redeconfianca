"""Aviso no WhatsApp do acompanhamento das canceladas e pendentes (/fibras/acompanhamento/, 21/12/2026).

Pedido: "em /fibras/acompanhamento/?mes=ambos&contato=nao * Sempre que entrar ou mudar status deve mandar mensagem
informando, grupo: 120363408977177102".

Cobre:
- venda que entra no acompanhamento vira mensagem no grupo (Evolution, <id>@g.us), com venda, cliente, loja, vendedor,
  status, contato e o link;
- status que muda vira mensagem "de → para"; sem mudança, nada sai de novo (nem em outra rodada);
- várias numa rodada vão juntas (em partes, sem mensagem gigante);
- envio que falha fica para a próxima rodada (não marca como avisado);
- o que já estava no acompanhamento antes do aviso existir não dispara (a migração marca como avisado);
- mudança à mão (change_status) e pelo cruzamento disparam a rodada; fora do mês anterior/atual não avisa.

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

print('== 1 · o que já estava antes do aviso não dispara ==')
velha = venda(date(2026, 12, 1), Fibra.STATUS_CANCELADO, cpf='050', cliente='Cliente Velha')
ac.sincronizar(HOJE)
A.objects.update(status_avisado='', avisado_em=None)
av.marcar_existentes_como_avisadas()        # o que a migração faz com o que já existe
enviadas.clear()
ac.sincronizar(HOJE)
t('nada sai para quem já estava', enviadas == [], enviadas)
t('e ficou marcado com o status de hoje', A.objects.get(fibra=velha).status_avisado == Fibra.STATUS_CANCELADO)

print('== 2 · entrou ==')
nova = venda(date(2026, 12, 15), Fibra.STATUS_PENDENTE_AGENDAMENTO, cpf='060', pdv='ZZ LOJA CENTRO',
             cliente='Maria Teste')
Fibra.objects.filter(pk=nova.pk).update(numero_protocolo='PROT-777', plano='VIVO FIBRA 700MB', valor=129.99,
                                        motivo_planilha='Cliente ausente na visita', ordem_vinculada='1-ORD99',
                                        endereco='Rua Secreta 123', numero_acesso='27999990000')
nova.refresh_from_db()
ac.sincronizar(HOJE)
t('uma mensagem para o grupo', len(enviadas) == 1 and enviadas[0][0] == GRUPO, enviadas)
texto = enviadas[0][1] if enviadas else ''
t('diz que entrou, com a venda, o cliente, a loja e o vendedor', 'Entrou' in texto and nova.numero_da_venda in texto
  and 'Maria Teste' in texto and 'ZZ LOJA CENTRO' in texto and 'Fulano' in texto, texto)
t('com o status e o contato', 'Pendente' in texto and 'Sem contato' in texto, texto)
t('e o link do acompanhamento da venda', f'/fibras/acompanhamento/?q={nova.numero_da_venda}' in texto, texto)
t('sem CPF na mensagem', '060' not in texto.replace(nova.numero_da_venda, ''), texto)
t('detalhado: protocolo, ORDEM, plano e valor', 'PROT-777' in texto and '1-ORD99' in texto and 'VIVO FIBRA 700MB' in texto
  and '129,99' in texto, texto)
t('detalhado: data da venda, mês do acompanhamento e motivo', '15/12/2026' in texto and 'dezembro/2026' in texto
  and 'Cliente ausente na visita' in texto, texto)
t('sem endereço nem número de acesso', 'Rua Secreta' not in texto and '27999990000' not in texto, texto)
a_nova = A.objects.get(fibra=nova)
t('fica marcada como avisada', a_nova.status_avisado == Fibra.STATUS_PENDENTE_AGENDAMENTO and a_nova.avisado_em)
enviadas.clear()
ac.sincronizar(HOJE)
t('outra rodada sem mudança não repete', enviadas == [], enviadas)

print('== 3 · mudou o status ==')
change_status(nova, Fibra.STATUS_AGENDADO, changed_by=sa)       # à mão: a rodada sai na hora (no teste, sem thread)
t('mudança à mão manda a mensagem', len(enviadas) == 1, enviadas)
texto = enviadas[0][1] if enviadas else ''
t('"de → para"', 'Mudou o status' in texto and 'Pendente agendamento' in texto and 'Agendado' in texto, texto)
t('diz quem mudou e quando', f'Mudado por:* {sa.username.title()} em ' in texto, texto)
enviadas.clear()
ContatoRecuperacao.objects.create(acompanhamento=a_nova, canal='telefone', resultado='retornar', autor=sa,
                                  observacao='Ligar depois das 18h')
Fibra.objects.filter(pk=nova.pk).update(status=Fibra.STATUS_INSTALADO)     # como o cruzamento faz (em lote)
av.rodada()
texto = enviadas[0][1] if enviadas else ''
t('mudança em lote (sem save) também avisa', len(enviadas) == 1 and 'Instalado' in texto, enviadas)
t('e conta o contato que já teve', '1 contato' in texto, texto)
t('com o último contato: canal, resultado e observação', 'Ligação' in texto and 'Pediu para retornar' in texto
  and 'Ligar depois das 18h' in texto, texto)
t('mudança sem pessoa sai como automática', 'automática' in texto.lower() or 'automático' in texto.lower(), texto)

print('== 4 · várias juntas, em partes ==')
enviadas.clear()
lote = [venda(date(2026, 12, 16), Fibra.STATUS_CANCELADO, cpf=f'7{i:02d}', cliente=f'Lote {i}') for i in range(23)]
ac.sincronizar(HOJE)
t('23 de uma vez saem em 3 mensagens (10 por mensagem)', len(enviadas) == 3, len(enviadas))
juntas = '\n'.join(x[1] for x in enviadas)
t('todas as vendas estão nas mensagens', all(f.numero_da_venda in juntas for f in lote))
t('cada parte diz quantas são', '23' in enviadas[0][1] if enviadas else False, enviadas[:1])

print('== 5 · falhou, fica para a próxima ==')
enviadas.clear()
outra = venda(date(2026, 12, 17), Fibra.STATUS_PROBLEMA, cpf='080', cliente='Cliente Falha')
falhar[0] = True
ac.sincronizar(HOJE)
t('falha no envio não marca como avisada', A.objects.get(fibra=outra).status_avisado == '')
falhar[0] = False
ac.sincronizar(HOJE)
t('na próxima rodada sai', len(enviadas) == 1 and 'Cliente Falha' in enviadas[0][1], enviadas)

print('== 6 · fora do mês anterior/atual não avisa ==')
enviadas.clear()
antiga = venda(date(2026, 10, 5), Fibra.STATUS_CANCELADO, cpf='090')
A.objects.create(fibra=antiga, mes=date(2026, 10, 1), status_entrada=Fibra.STATUS_CANCELADO)
av.rodada()
t('outubro não sai', enviadas == [], enviadas)

print('== 7 · sem o aviso ligado em outro teste, nada roda ==')
os.environ['RC_TESTE_AVISO_FIBRAS'] = '0'
enviadas.clear()
nova2 = venda(date(2026, 12, 17), Fibra.STATUS_CANCELADO, cpf='091')
ac.sincronizar(HOJE)
t('com o aviso desligado nos testes, não manda', enviadas == [], enviadas)
os.environ['RC_TESTE_AVISO_FIBRAS'] = '1'

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
