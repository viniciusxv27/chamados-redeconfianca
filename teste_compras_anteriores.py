"""Compras anteriores na Análise de Preços (28/12/2026): a IA procura nos chamados, nas notas, nos gastos do
cartão e nas contas a pagar quanto a Rede pagou no item. Banco SQLite descartável, dados inventados e IA de
mentira (nada sai para a internet).
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-compras-ant-'))
(PASTA / 'zz_compras_ant_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ca'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ca-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_compras_ant_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from decimal import Decimal  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

import core.evolution as evolution  # noqa: E402
from orcamentos_compras import servicos  # noqa: E402
from orcamentos_compras import analise_precos as ap  # noqa: E402
from orcamentos_compras.models import AcessoCompras, AnalisePreco, OpcaoOrcamento, PedidoCompra  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
P = PedidoCompra
ok = fail = 0
ENVIADAS = []
evolution.enviar_texto = lambda destino, texto, **k: (ENVIADAS.append((destino, texto)) or (True, '{}'))


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


setor = Sector.objects.create(name='Compras ZZ')


def pessoa(login, hierarquia, nome='ZZ'):
    u = User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name=login, hierarchy=hierarquia, sector=setor)
    from django.test import Client
    c = Client()
    c.force_login(u)
    return u, c


superadmin, c_super = pessoa('zz.oc.super', 'SUPERADMIN', 'Vini')
gestor, c_gestor = pessoa('zz.oc.gestor', 'PADRAO', 'Gil')
diretor, c_dir = pessoa('zz.oc.diretor', 'ADMIN', 'Dora')
diretor2, c_dir2 = pessoa('zz.oc.diretor2', 'ADMIN', 'Davi')
curioso, c_cur = pessoa('zz.oc.curioso', 'ADMIN', 'Caio')


import datetime  # noqa: E402

from django.utils import timezone  # noqa: E402

from cartoes.models import Cartao, Gasto  # noqa: E402
from contagem_caixa.models import NotaRecebida  # noqa: E402
from financeiro.models import Titulo  # noqa: E402
from orcamentos_compras import compras_anteriores as ca  # noqa: E402
from tickets.models import Category, Ticket  # noqa: E402

AcessoCompras.objects.create(user=gestor, papel='GESTOR', liberado_por=superadmin)
HOJE = timezone.now()
fin = Sector.objects.create(name='Financeiro ZZ')
pagar = Category.objects.create(name='Contas a Pagar', sector=fin)
cartao_cat = Category.objects.create(name='Compras no Cartão de Crédito', sector=fin)
sigilo = Category.objects.create(name='Denúncia', sector=fin)


def chamado(titulo, texto, dias=30, categoria=None, status='FECHADO'):
    tk = Ticket.objects.create(title=titulo, description=texto, sector=fin, category=categoria or pagar,
                               created_by=superadmin)
    Ticket.objects.filter(pk=tk.pk).update(status=status, created_at=HOJE - datetime.timedelta(days=dias))
    return tk


def formulario(desc, valor, quem, extra=''):
    return (f'<p><strong>DESCRIÇÃO DETALHADA DO PAGAMENTO:</strong> {desc}</p>\n<p><strong>CHAVE PIX:</strong> 111.222.333-44</p>\n'
            f'<p><strong>VALOR:</strong> {valor}</p>\n<p><strong>QUEM VAI RECEBER O PAGAMENTO:</strong> {quem}</p>\n'
            f'<p><strong>CNPJ / CPF:</strong> 111.222.333-44</p>{extra}')


def nfe(numero, itens, dias, emitente='CLIMA ZZ LTDA', situacao='AUTORIZADA'):
    det = ''.join(f'<det nItem="{n}"><prod><cProd>{n}</cProd><xProd>{x}</xProd><uCom>UN</uCom><qCom>{q}</qCom><vUnCom>{v}</vUnCom>'
                  f'<vProd>{q * v}</vProd></prod></det>' for n, (x, q, v) in enumerate(itens, 1))
    total = sum(q * v for _x, q, v in itens)
    xml = (f'<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe Id="NFe{numero:044d}"><ide><nNF>{numero}</nNF></ide>'
           f'<emit><xNome>{emitente}</xNome></emit>{det}<total><ICMSTot><vNF>{total}</vNF></ICMSTot></total></infNFe></NFe></nfeProc>')
    return NotaRecebida.objects.create(chave=f'{numero:044d}', cnpj_destinatario='1' * 14, emitente_cnpj='2' * 14, numero=str(numero),
                                       emitente_nome=emitente, emissao=HOJE - datetime.timedelta(days=dias), valor=total,
                                       situacao=situacao, tipo_operacao='1', xml_completo=xml)


print('Leitura dos valores')
for texto, esperado in (('R$ 3.843,24', '3843.24'), ('R$ 343.85', '343.85'), ('150,00', '150.00'), ('450 (900 dividido em 2x)', '450'),
                        ('R$ 1.500', '1500'), ('10.000,00(Dez mil)', '10000.00'), ('--', None), ('', None), ('R$ 0,00', None)):
    t(f'"{texto}" → {esperado}', ca.ler_reais(texto) == (Decimal(esperado) if esperado else None), ca.ler_reais(texto))

# --- As compras inventadas ---------------------------------------------------
nota = nfe(501, [('AR COND SPLIT 12000 BTUS ZZ', 2, 2100.0), ('SUPORTE CONDENSADORA', 2, 50.0)], 20)
nfe(502, [('AR COND SPLIT 12000 BTUS CANCELADA', 1, 9999.0)], 15, situacao='CANCELADA')
NotaRecebida.objects.create(chave='S' * 50, tipo_documento='NFSE', cnpj_destinatario='1' * 14, emitente_cnpj='3' * 14, numero='77',
                            emitente_nome='FRIO ZZ', emissao=HOJE - datetime.timedelta(days=60), valor=Decimal('400'),
                            descricao='HIGIENIZAÇÃO DE AR-CONDICIONADO')
da_nota = chamado('PAGAMENTO CLIMA ZZ - ar condicionado', formulario('Ar condicionado 12000 btus', 'R$ 4.300,00', 'CLIMA ZZ'), 18)
antigo = chamado('Compra de split', formulario('Compra de 1 Ar Condicionado split', '1.950,00', 'LOJA DO FRIO ZZ'), 200)
chamado('Split recusado', formulario('Ar condicionado', 'R$ 8.888,00', 'NINGUEM ZZ'), 10, status='REJEITADO')
chamado('Denúncia', 'Quebraram o ar condicionado de R$ 7.777,00', 10, categoria=sigilo)
chamado('FÉRIAS - FULANO', formulario('Pagamento de férias (ar condicionado)', 'R$ 6.666,00', 'FULANO ZZ'), 10)
chamado('Ar condicionado sem preço', 'Favor comprar ar condicionado', 10)
andamento = chamado('Conserto do ar condicionado', formulario('Conserto do ar condicionado', 'R$ 320,00', 'FRIO ZZ'), 2, status='EM_ANDAMENTO')
cartao = Cartao.objects.create(apelido='ZZ', first4='4111', last4='9871', responsavel=superadmin, validade_mes=12, validade_ano=2030, bandeira='VISA')
tk_gasto = chamado('COMPRA: ar condicionado portátil', 'Gasto no cartão\nValor: R$ 1200.0', 40, categoria=cartao_cat)
Gasto.objects.create(cartao=cartao, criado_por=superadmin, valor=Decimal('1200'), estabelecimento='MERCADO ZZ', ticket=tk_gasto,
                     data_gasto=(HOJE - datetime.timedelta(days=1500)).date(), descricao='Ar condicionado portátil',
                     itens=[{'produto': 'Ar condicionado portátil 12000', 'quantidade': 1, 'valor_unitario': 1150.0, 'valor_total': 1150.0},
                            {'produto': 'Extensão', 'quantidade': 1, 'valor_unitario': 50.0, 'valor_total': 50.0}])
Titulo.objects.create(tipo='PAGAR', descricao='Ar condicionado Loja Norte', pessoa_nome='NORTE FRIO ZZ', valor=Decimal('2222'),
                      vencimento=(HOJE - datetime.timedelta(days=90)).date(), emissao=(HOJE - datetime.timedelta(days=90)).date(), status='QUITADO')
Titulo.objects.create(tipo='PAGAR', descricao='Compra de split', pessoa_nome='LOJA DO FRIO ZZ', valor=Decimal('1950'), status='QUITADO',
                      vencimento=(HOJE - datetime.timedelta(days=198)).date(), numero_chamado=str(antigo.pk))
Titulo.objects.create(tipo='RECEBER', descricao='Ar condicionado vendido', valor=Decimal('5555'), vencimento=HOJE.date())
Titulo.objects.create(tipo='PAGAR', descricao='Ar condicionado cancelado', valor=Decimal('5554'), vencimento=HOJE.date(), status='CANCELADO')

print('O que entra na busca')
cand = ca.candidatas(['ar condicionado', 'ar cond', 'split'])
valores = sorted(str(int(c['valor'])) for c in cand)
textos = ' | '.join(c['descricao'] + c['texto'] for c in cand)
t('nota da SEFAZ entra pelo item, com o preço de cada um', any(c['valor'] == 2100 and c['quantidade'] == 2 and c['fonte'] == 'Nota fiscal' for c in cand), cand)
t('nota de serviço entra (com hífen e acento)', any(c['valor'] == 400 for c in cand), valores)
t('gasto do cartão entra pelo item certo, não pela extensão', any(c['valor'] == 1150 for c in cand) and not any(c['valor'] == 50 for c in cand), valores)
t('data lida errada no comprovante usa a do lançamento', next(c for c in cand if c['valor'] == 1150)['data'].year >= 2026 - 1, cand)
t('chamado do gasto não repete a compra', not any(c['valor'] == 1200 for c in cand), valores)
t('chamado que paga a nota não repete a compra', not any(c['valor'] == 4300 for c in cand), valores)
t('a compra da nota aponta para o chamado dela', next(c for c in cand if c['valor'] == 2100)['chamado'] == da_nota.pk)
t('chamado antigo entra uma vez só (com a conta a pagar)', valores.count('1950') == 1, valores)
t('conta a pagar sem chamado entra', '2222' in valores, valores)
t('cancelado, recusado, a receber e sem preço ficam fora', not {'9999', '8888', '5555', '5554'} & set(valores), valores)
t('férias e outras categorias não entram', not {'6666', '7777'} & set(valores), valores)
t('CPF e chave PIX não vão para a IA', '111.222' not in textos, textos)
t('texto dentro de outra palavra não conta', ca.candidatas(['plit']) == [])
t('termo vazio ou curto demais não busca', ca.candidatas(['', 'a']) == [])

print('A tela')
PEDIDOS = []
ESCOLHA = {'fazer': None}


def ia(sistema, usuario, esquema=None, nome=None):
    PEDIDOS.append((nome, usuario))
    if nome == 'termos_busca':
        return {'termos': ESCOLHA.get('termos', ['ar condicionado', 'ar cond', 'split'])}
    linhas = [l for l in usuario.splitlines() if l.startswith('- índice ')]
    return {'compras': ESCOLHA['fazer'](linhas)}


def indice(linhas, trecho):
    return next(int(l.split()[2].rstrip(';')) for l in linhas if trecho in l)


ap._chamar_ia = ia
a = AnalisePreco.objects.create(item='Ar condicionado 12000 BTUs', criado_por=gestor, resultado={'faixa_min': 1, 'preco_justo': 2, 'faixa_max': 3})
url = f'/orcamentos-compras/analise-precos/{a.pk}/'
buscar = url + 'compras-anteriores/'
html = c_gestor.get(url).content.decode()
t('a análise tem o botão "Buscar compras anteriores"', 'Buscar compras anteriores' in html and buscar in html)
t('só por POST', c_gestor.get(buscar).status_code == 405)
t('quem não é do módulo: 404', c_cur.post(buscar).status_code == 404)

ESCOLHA['fazer'] = lambda l: ([{'indice': indice(l, 'HIGIENIZA'), 'igual': False}, {'indice': indice(l, '1.950,00'), 'igual': True},
                              {'indice': indice(l, '2.100,00'), 'igual': True}, {'indice': indice(l, '2.100,00'), 'igual': True}, {'indice': 999, 'igual': True}])
j = c_gestor.post(buscar).json()
t('devolve as compras que a IA escolheu', j['ok'] and 'R$ 2.100,00' in j['html'] and 'R$ 1.950,00' in j['html'] and 'R$ 400,00' in j['html'], j)
h = j['html']
t('iguais primeiro, da mais nova para a mais antiga; parecida depois', h.index('2.100,00') < h.index('1.950,00') < h.index('400,00'))
t('índice repetido ou inventado é ignorado', h.count('data-compra') == 3, h.count('data-compra'))
t('mostra quem vendeu e a quantidade', 'CLIMA ZZ LTDA' in h and '2 un' in h, h)
t('a parecida vem marcada', h.count('Parecida') == 1)
t('quem não abre o chamado vê o número sem link', f'#{antigo.pk}' in h and f'/tickets/{antigo.pk}/' not in h)
t('SUPERADMIN ganha o link do chamado', f'/{antigo.pk}/' in c_super.post(buscar).json()['html'])
a.refresh_from_db()
t('fica guardado na análise, sem mexer no resto', len(a.resultado['compras_anteriores']['compras']) == 3 and a.resultado['preco_justo'] == 2)
html = c_gestor.get(url).content.decode()
t('ao reabrir, as compras continuam lá', 'R$ 2.100,00' in html and 'Buscar de novo' in html)

ESCOLHA['fazer'] = lambda l: [{'indice': i, 'igual': True} for i in range(len(l))]
t('no máximo 5 preços', c_gestor.post(buscar).json()['html'].count('data-compra') == 5)
ESCOLHA['fazer'] = lambda l: []
j = c_gestor.post(buscar).json()
t('nada igual: diz que não teve', j['ok'] and 'Não encontramos compra anterior' in j['html'] and 'data-compra' not in j['html'], j)
ESCOLHA['termos'] = ['helicoptero']
n = len(PEDIDOS)
j = c_gestor.post(buscar).json()
t('nenhum registro com o item: diz que não teve, sem a segunda chamada à IA', 'Não encontramos compra anterior' in j['html'] and len(PEDIDOS) == n + 1)


class RateLimitError(Exception):
    pass


def ia_fora(*a, **k):
    raise RateLimitError('x')


ap._chamar_ia = ia_fora
j = c_gestor.post(buscar).json()
t('IA fora do ar: avisa e não apaga o que havia', not j['ok'] and 'IA indisponível' in j['erro']
  and 'compras_anteriores' in AnalisePreco.objects.get(pk=a.pk).resultado)
t('nada foi para o WhatsApp', ENVIADAS == [])

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
