"""Conf.IA: pergunta de fibra responde com TODAS as regras de Fixa na mão e em três partes curtas.

Pedido (23/12/2026, com print): "um cliente cancelou uma fibra a 2 meses e quer ativar outra no mesmo cpf e endereço,
ganhamos?" foi respondido com "Sim, em regra ganha". "Pede pra ele revisar todo o material de fixa e o book, e sempre
trazer uma resposta curta, uma explicação breve e outra contra pergunta inteligente analisando a situação."

A causa: o filtro de fator apagava toda frase com "remunera", inclusive a que diz SE a venda paga ("a segunda instalação
no mesmo endereço não é remunerada"), e a busca não trazia todas as regras. Banco descartável, acervo SINTÉTICO.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-fxr-'))
(PASTA / 'zz_fxr_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fxr'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-fxr-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_fxr_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
import json  # noqa: E402

from assistente import conhecimento as con  # noqa: E402
from assistente.models import AcessoAcervoGestao  # noqa: E402
from users.models import User  # noqa: E402

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


PERGUNTA = 'um cliente cancelou uma fibra a 2 meses e quer ativar outra no mesmo cpf e endereço, ganhamos?'
BOOK = """# Regras de teste
## Página PDF 1
ALTA FIXA Pontos importantes • Ponto extra de teste segue regra própria. • A 2ª habilitação com mesmo endereço e CPF não é passível de remuneração. • A remuneração da alta é de 7,7 vezes a assinatura.
## Página PDF 2
MUDANÇA DE ENDEREÇO DE TESTE. A segunda instalação de um serviço fixo em um endereço já existente no parque não será remunerada. O fator zebra 8,8 vale para o upgrade.
## Página PDF 3
Mesmo Documento (MD): o cliente cancela e, em até 30 dias corridos, habilita um novo serviço de fibra no mesmo CPF e endereço. Cliente cancelou fibra, mesmo CPF, mesmo endereço.
## Página PDF 4
REEMISSÃO DE TESTE Exemplo R$150 x 5,5 x (1 + 1%) = R$833 Fator Pós • Ordem de serviço cancelada e reemitida em até 5 dias não será remunerada.
"""
POP = 'POP REALTA DE TESTE. Realta é a venda de uma segunda banda larga. ATENÇÃO Não é remunerado o movimento de segunda alta no mesmo endereço.'
GIRO = 'Cliente cancelou fibra e quer ativar outra no mesmo CPF e endereço. ' * 12

sa = User.objects.create_user(username='zz.sa', email='zz.sa@exemplo-teste.local', password='x', hierarchy='SUPERADMIN')
gest = User.objects.create_user(username='zz.g', email='zz.g@exemplo-teste.local', password='x', hierarchy='PADRAO')
cons = User.objects.create_user(username='zz.c', email='zz.c@exemplo-teste.local', password='x', hierarchy='PADRAO')
AcessoAcervoGestao.objects.create(user=gest)
con.importar_texto('Regras de teste', BOOK, sa, 'BOOK')
con.importar_texto('POP Realta de teste', POP, sa, 'POP')
for n in range(6):                   # treinamentos parecidos com a pergunta, que empurravam a regra para fora
    con.importar_texto(f'Giro {n}', f'Situação {n}. {GIRO}', sa, 'TREINAMENTO')

print('== a frase que diz se paga não some; o valor continua fora ==')
f = lambda x: con._sem_fatores(x, elegibilidade=True)  # noqa: E731
t('"não é passível de remuneração" fica', 'não é passível de remuneração' in f('A 2ª habilitação com mesmo endereço e CPF não é passível de remuneração.'))
t('"não será remunerada" fica', 'não será remunerada' in f('A alta não será remunerada, pois houve uma baixa.'))
t('a política que "exclui da remuneração" fica', f('A política exclui da remuneração uma segunda instalação.') != '')
t('fator sai', f('O fator é 2x. A alta é remunerada com fator 4,0.') == '', f('O fator é 2x. A alta é remunerada com fator 4,0.'))
for frase in ('A alta não é remunerada se o multiplicador for zero.', 'Só será remunerado em 30% do valor.',
              'Não é remunerado acima de 2,5 vezes a assinatura.', 'Remuneração da revenda: R$ 80 por alta.',
              'A margem do parceiro não é remunerada.', 'Não será remunerada: R$150 x 5,0 = R$750.'):
    t(f'valor não passa: {frase[:44]}', f(frase) == '', f(frase))
linha = f('Exemplo R$150 x 5,0 Fator Pós Multiplicador • Ordem reemitida em até 5 dias não será remunerada. • Outro ponto.')
t('no item de lista, sai só a parte do fator', 'não será remunerada' in linha and 'Fator' not in linha and '5,0' not in linha, linha)
t('sem pedir elegibilidade (consultor), nada muda', con._sem_fatores('A alta não será remunerada.') == '')

print('== a pergunta do print ==')
for quem, nome in ((sa, 'SUPERADMIN'), (gest, 'gestão liberada')):
    d = con.consultar(quem, PERGUNTA)
    tudo = json.dumps(d, ensure_ascii=False)
    regras = json.dumps(d.get('regras_de_fixa') or [], ensure_ascii=False)
    t(f'{nome}: chega a regra da 2ª habilitação', '2ª habilitação com mesmo endereço e CPF não é passível' in regras, regras[:600])
    t(f'{nome}: chega a segunda instalação', 'segunda instalação de um serviço fixo' in regras)
    t(f'{nome}: chega o POP Realta', 'segunda alta no mesmo endereço' in tudo)
    t(f'{nome}: chega o mesmo documento e a reemissão', '30 dias corridos' in tudo and 'reemitida em até 5 dias' in tudo)
    t(f'{nome}: nenhum fator', not any(x in tudo for x in ('7,7', '8,8', '5,5', '833', 'fator zebra')), tudo[:900])
    t(f'{nome}: sem trecho repetido', len({json.dumps(x, sort_keys=True) for x in d['acervo'] + d['regras_de_fixa']})
      == len(d['acervo'] + d['regras_de_fixa']))
    t(f'{nome}: aviso manda conferir todas antes do Sim', any('regras_de_fixa' in a for a in d['avisos']), d['avisos'])
t('pergunta que não é de fixa não leva as regras de fixa', 'regras_de_fixa' not in con.consultar(sa, 'MN mesmo número no pós, recebo?'))
for q in ('tem Vivo Total no mesmo endereço, posso vender?', 'banda larga cancelada ontem', 'instalar internet de novo'):
    t(f'é de fixa: {q}', 'regras_de_fixa' in con.consultar(sa, q))
con.importar_texto('Publicação do robô', 'Novidade zebrada da fibra.', sa, 'VIVO')
d = con.consultar(sa, 'novidade zebrada da fibra')
t('a publicação do robô responde, mas não engorda a lista de documentos', any('zebrada' in a['trecho'] for a in d['acervo'])
  and not any('Publicação do robô' in x for x in d['documentos']) and any('POP Realta' in x for x in d['documentos']), d['documentos'])
c = json.dumps(con.consultar(cons, PERGUNTA), ensure_ascii=False)
t('o consultor continua sem o material interno', 'regras_de_fixa' not in c and 'habilitação com mesmo endereço' not in c, c[:500])

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
