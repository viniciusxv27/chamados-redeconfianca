"""PIS/Cofins: selecionar várias notas da SEFAZ e lançar todas de uma vez (14/12/2026).

Pedido: "em /financeiro/pis-cofins/ — Coloque para conseguir selecionar vários, e lançar vários de uma vez".

Cobre: a tela (caixa só nas notas a lançar, barra e janela); o lançamento em lote com o que é de cada nota
(competência da NF-e pela emissão e da NFS-e pelo serviço, número, valor, fornecedor e o XML como arquivo); um mês ou
uma loja para todas; o que não entra e o motivo (cancelada, já lançada, número repetido, mês futuro) sem travar as
outras; contas a pagar pelas parcelas da nota ou no vencimento informado, com plano e forma obrigatórios; marcar fora
em lote; limite por pedido; e quem não tem acesso. Banco descartável; Receita é dublê; nada sai.
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-piscofins-lote-'))
(PASTA / 'zz_piscofins_lote_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-piscofins-lote'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-piscofins-lote-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_piscofins_lote_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from datetime import date, datetime, timedelta  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from contagem_caixa import cnpj as receita  # noqa: E402
from contagem_caixa import views_piscofins_lote as lote  # noqa: E402
from contagem_caixa.models import DocumentoPisCofins, NotaRecebida  # noqa: E402
from financeiro.models import LogFinanceiro, PlanoConta, Titulo  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def com_digitos(base):
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        r = sum(int(d) * p for d, p in zip(base, pesos)) % 11
        base += '0' if r < 2 else str(11 - r)
    return base


consultas = []


def receita_falsa(v):
    consultas.append(v)
    return {'cnpj': receita.so_digitos(v), 'razao_social': f'ZZ FORNECEDOR {v[:4]} LTDA', 'nome_fantasia': '', 'situacao': 'ATIVA',
            'atividade': '', 'simples': False, 'municipio': '', 'uf': 'ES'}


receita.buscar = receita_falsa
A, B, NOSSO = com_digitos('111122220001'), com_digitos('333344440001'), com_digitos('555566660001')
loja = Sector.objects.create(name='Loja ZZ Lote')
chefe = User.objects.create_user(username='zz.lt.chefe', email='zz.lt.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Zz', last_name='Chefe', hierarchy='SUPERADMIN', is_superuser=True)
outro = User.objects.create_user(username='zz.lt.outro', email='zz.lt.outro@exemplo-teste.local', password='S3nha!teste', first_name='Zz')
plano = PlanoConta.objects.filter(ativa=True, analitica=True, tipo='DESPESA').first() \
    or PlanoConta.objects.create(codigo='9.99', nome='ZZ Despesa', tipo='DESPESA', analitica=True, ativa=True)
n_chave = 0


def nota(forn, numero, valor, emissao=date(2026, 11, 10), **kw):
    global n_chave
    n_chave += 1
    campos = {'chave': f'{n_chave:044d}', 'cnpj_destinatario': NOSSO, 'emitente_cnpj': forn, 'emitente_nome': 'ZZ EMITENTE',
              'numero': numero, 'valor': D(valor), 'xml_resumo': f'<resNFe>{numero}</resNFe>',
              'emissao': timezone.make_aware(datetime.combine(emissao, datetime.min.time()).replace(hour=12))}
    return NotaRecebida.objects.create(**{**campos, **kw})


c, co = Client(), Client()
c.force_login(chefe)
co.force_login(outro)
URL, FORA = '/contagem-caixa/pis-cofins/lancar-varias/', '/contagem-caixa/pis-cofins/fora-varias/'
TELA = '/financeiro/pis-cofins/?competencia=2026-11&visao=sefaz'


def lancar(notas, cliente=c, **kw):
    return cliente.post(URL, {'notas': [n.pk if hasattr(n, 'pk') else n for n in notas], **kw}, HTTP_ACCEPT='application/json')


def motivos(r):
    return {x['id']: x.get('motivo', 'ok') for x in r.json()['resultados']}


n1 = nota(A, '101', '1500.50')
n2 = nota(A, '102', '200.00', date(2026, 10, 31))
n3 = nota(B, '77', '300.00', tipo_documento='NFSE', competencia=date(2026, 10, 1), descricao='Manutenção de câmeras',
          xml_completo='<NFSe>77</NFSe>', valor_liquido=D('285.00'))
cancelada = nota(B, '78', '50.00', situacao='CANCELADA')
ignorada = nota(B, '79', '60.00', ignorada=True)

print('Tela')
r = c.get(TELA)
h = r.content.decode()
t('a aba abre', r.status_code == 200, r.status_code)
t('caixa de seleção só na nota a lançar', f'value="{n1.pk}"' in h and h.count('class="pl-nota') == 1, h.count('class="pl-nota'))
t('selecionar todas, barra e janela', 'id="plTodas"' in h and 'Lançar selecionadas' in h and 'id="plJanela"' in h)
t('opção de contas a pagar com o plano de contas', 'Gerar também as contas a pagar' in h and plano.nome in h)
t('nenhuma tag do template na tela', '{%' not in h and '{#' not in h)
h = c.get('/financeiro/pis-cofins/?competencia=2025-01&visao=sefaz').content.decode()
t('mês sem nada a lançar não mostra seleção', 'id="plTodas"' not in h and 'id="plJanela"' not in h)

print('Lançar várias')
r = lancar([n1, n2, n3, cancelada, 999999])
m = motivos(r)
for n in (n1, n2, n3, cancelada):
    n.refresh_from_db()
t('as três válidas entram; a cancelada e a inexistente voltam com o motivo',
  [m[n.pk] for n in (n1, n2, n3)] == ['ok'] * 3 and 'cancelada' in m[cancelada.pk] and 'não encontrada' in m[999999], m)
t('cada uma na competência dela', [f'{n.documento.competencia:%m/%Y}' for n in (n1, n2, n3)] == ['11/2026', '10/2026', '10/2026'])
d = n1.documento
t('com número, valor, emissão, fornecedor e quem lançou', (d.numero, d.valor, d.data_documento, d.fornecedor.cnpj, d.registrado_por, d.tipo)
  == ('101', D('1500.50'), date(2026, 11, 10), A, chefe, 'NF'))
t('o XML vira o arquivo', d.nome_arquivo == f'NFe{n1.chave}.xml' and d.arquivo.read().decode() == '<resNFe>101</resNFe>'
  and n3.documento.nome_arquivo.startswith('NFSe') and n3.documento.descricao == 'Manutenção de câmeras')
t('sem pedir, nenhuma conta a pagar', Titulo.objects.count() == 0)
t('fornecedor repetido consulta a Receita uma vez só', consultas.count(A) == 1, consultas)
t('fica no histórico do Financeiro', LogFinanceiro.objects.filter(descricao__icontains='em lote').count() == 3)
r = lancar([n1])
t('lançar de novo não duplica', motivos(r)[n1.pk] == 'já estava lançada' and DocumentoPisCofins.objects.count() == 3)
repetida, futura = nota(A, '0101', '1.00'), nota(A, '900', '1.00', timezone.localdate() + timedelta(days=40))
boa = nota(A, '103', '10.00')
m = motivos(lancar([repetida, futura, boa]))
t('número já lançado do mesmo fornecedor (com zeros) não entra', 'já foi lançado em 11/2026' in m[repetida.pk], m)
t('mês que não começou não entra, e a outra segue', 'ainda não começou' in m[futura.pk] and m[boa.pk] == 'ok', m)

print('Um mês e uma loja para todas')
a, b = nota(A, '201', '10.00'), nota(B, '202', '20.00')
lancar([a, b], competencia='2026-09', loja=loja.pk)
a.refresh_from_db(), b.refresh_from_db()
t('as duas em 09/2026 na loja escolhida', all(x.documento.competencia == date(2026, 9, 1) and x.documento.loja == loja for x in (a, b)))
x = nota(A, '203', '10.00')
t('mês futuro para todas é recusado', lancar([x], competencia='2030-01').status_code == 400)
t('loja que não existe é recusada', lancar([x], loja='999999').status_code == 400 and lancar([x], loja='abc').status_code == 400)
t('sem nota e acima do limite são recusados', lancar([]).status_code == 400 and lancar(range(1, lote.MAXIMO + 2)).status_code == 400)

print('Contas a pagar')
original = lote.nota_fiscal.ler_nfe
lote.nota_fiscal.ler_nfe = lambda xml: {'duplicatas': [{'numero': '1', 'vencimento': date(2026, 12, 20), 'valor': D('60.00')},
                                                       {'numero': '2', 'vencimento': date(2027, 1, 20), 'valor': D('40.00')}]}
com_dup, sem_dup = nota(A, '301', '100.00', xml_completo='<nfeProc/>'), nota(B, '302', '500.00', tipo_documento='NFSE',
                                                                            competencia=date(2026, 11, 1), valor_liquido=D('480.00'))
pagar = {'gerar_titulos': '1', 'plano': plano.pk, 'forma': 'BOLETO', 'vencimento': '2026-12-28'}
for falta, texto in (('plano', 'plano de contas'), ('forma', 'forma de pagamento'), ('vencimento', 'vencimento')):
    r = lancar([com_dup], **{**pagar, falta: ''})
    t(f'sem {texto} não lança nada', r.status_code == 400 and texto in r.json()['erro'] and DocumentoPisCofins.objects.filter(numero='301').count() == 0)
r = lancar([com_dup, sem_dup], **pagar)
res = {x['id']: x['titulos'] for x in r.json()['resultados']}
t('uma conta por parcela da nota e uma só para quem não traz parcelas', res == {com_dup.pk: 2, sem_dup.pk: 1}, r.json())
ts = list(Titulo.objects.filter(nota=com_dup).order_by('vencimento'))
num = {x['id']: x['despesa'] for x in r.json()['resultados']}
t('volta o número da despesa, um só para as parcelas da mesma nota', ts[0].numero and ts[0].numero == ts[1].numero
  and num == {com_dup.pk: f'despesa Nº {ts[0].numero}', sem_dup.pk: f'despesa Nº {Titulo.objects.get(nota=sem_dup).numero}'}, num)
t('a tela da nota mostra o número', f'A pagar Nº {ts[0].numero} ' in c.get(f'/contagem-caixa/pis-cofins/nota/{com_dup.pk}/').content.decode())
t('vencimentos e valores são os da nota', [(x.vencimento, x.valor) for x in ts] == [(date(2026, 12, 20), D('60.00')), (date(2027, 1, 20), D('40.00'))])
u = Titulo.objects.get(nota=sem_dup)
com_dup.refresh_from_db()
t('a outra vence no dia informado, pelo valor líquido', (u.vencimento, u.valor, u.plano, u.forma) == (date(2026, 12, 28), D('480.00'), plano, 'BOLETO'))
t('a conta leva o XML da nota como anexo', ts[0].anexo.name == com_dup.documento.arquivo.name)
so_conta = nota(A, '303', '100.00', xml_completo='<nfeProc/>')
de_pe = lote._pode_lancar_titulos
lote._pode_lancar_titulos = lambda u: False
r = lancar([so_conta], **pagar)
lote._pode_lancar_titulos = de_pe
t('sem "pagar.editar" não gera conta nem lança', r.status_code == 400 and 'não está liberado' in r.json()['erro'])
import financeiro.servicos as servicos  # noqa: E402
criar = servicos.criar_titulos
servicos.criar_titulos = lambda *a, **k: 1 / 0
r = lancar([so_conta], **pagar)
servicos.criar_titulos = criar
so_conta.refresh_from_db()
t('se a conta falhar, o documento também não entra', 'erro ao lançar' in motivos(r)[so_conta.pk] and so_conta.documento_id is None
  and not DocumentoPisCofins.objects.filter(numero='303').exists())
lote.nota_fiscal.ler_nfe = original

print('O número da despesa ao lançar uma só')
from django.contrib.messages import get_messages  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.urls import reverse  # noqa: E402


def aviso(resp):
    return ([str(m) for m in get_messages(resp.wsgi_request)] or [''])[-1]


uma = nota(B, '304', '90.00', tipo_documento='NFSE', competencia=date(2026, 11, 1))
r = c.post(reverse('contagem_caixa:piscofins_entrada', args=[uma.pk]), {
    'competencia': '2026-11', 'gerar_titulos': '1', 'plano': plano.pk, 'forma': 'PIX',
    'parcela_vencimento': ['2026-12-28', '2027-01-28'], 'parcela_valor': ['50,00', '40,00']})
nums = set(Titulo.objects.filter(nota=uma).values_list('numero', flat=True))
t('pela tela da nota: o aviso traz o número, um só para as parcelas', len(nums) == 1 and f'despesa Nº {min(nums)}.' in aviso(r), aviso(r))


def documento(numero, **extra):
    return c.post(reverse('contagem_caixa:piscofins_registrar'), {
        'tipo': 'NF', 'competencia': '2026-11', 'cnpj': B, 'valor': '90,00', 'numero': numero, 'data_documento': '2026-11-10',
        'arquivo': SimpleUploadedFile('nf.pdf', b'%PDF-1.4 teste', 'application/pdf'), **extra})


conta = {'lancar_pagar': '1', 'pagar_vencimento': '2026-12-28', 'pagar_descricao': 'ZZ conta', 'pagar_forma': 'PIX'}
antes = Titulo.objects.count()
r = documento('305', **conta)
novo = Titulo.objects.order_by('-id').first()
t('pelo formulário: o aviso traz o número', Titulo.objects.count() == antes + 1 and f': despesa Nº {novo.numero}.' in aviso(r), aviso(r))
loja2 = Sector.objects.create(name='Loja ZZ Segunda')
r = documento('306', **conta, rateio='1', rateio_loja=[loja.pk, loja2.pk], **{f'rateio_valor_{loja.pk}': '60,00', f'rateio_valor_{loja2.pk}': '30,00'})
par = list(Titulo.objects.order_by('-id')[:2])[::-1]
t('no rateio, o número de cada loja com o nome dela', f'despesas Nº {par[0].numero} ({loja.name}), {par[1].numero} (Loja ZZ Segunda).' in aviso(r), aviso(r))
r = documento('307')
t('sem conta a pagar, não fala em despesa', 'lançado na competência' in aviso(r) and 'despesa' not in aviso(r), aviso(r))

print('Fora do PIS/Cofins em lote e acesso')
f1, f2 = nota(A, '401', '1.00'), nota(A, '402', '1.00')
r = c.post(FORA, {'notas': [f1.pk, f2.pk, n1.pk]}, HTTP_ACCEPT='application/json')
for x in (f1, f2, n1):
    x.refresh_from_db()
t('marca as duas e não mexe na já lançada', r.json()['marcadas'] == 2 and f1.ignorada and f2.ignorada_por == chefe and not n1.ignorada)
antes = DocumentoPisCofins.objects.count()
z = nota(A, '501', '1.00')
t('quem não tem acesso não lança nem marca', lancar([z], co).status_code == 403
  and co.post(FORA, {'notas': [z.pk]}, HTTP_ACCEPT='application/json').status_code == 403 and DocumentoPisCofins.objects.count() == antes)
t('só por POST', c.get(URL).status_code == 405)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
