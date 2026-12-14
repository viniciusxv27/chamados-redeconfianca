"""Análise de Preços com IA (13/12/2026): indicadores (PTAX, IPCA, combustíveis, Selic) com cache e queda
de fonte, pré e pós-análise, botões no orçamento, histórico e IA indisponível. Banco SQLite descartável;
as fontes e a IA são dublês (nada sai para a internet).
"""
import os
import pathlib
import re
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-analise-precos-'))
(PASTA / 'zz_analise_precos_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ap'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ap-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_analise_precos_settings'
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

# --- Dublês: fontes dos indicadores e IA (nada sai para a internet) ---------
BAIXADOS = []
FORA = set()


def baixar_falso(url):
    BAIXADOS.append(url)
    for nome in FORA:
        if nome in url:
            raise OSError(f'{nome} fora do ar')
    if 'PTAX' in url:
        valores = [{'cotacaoVenda': 5.0 + d / 100, 'dataHoraCotacao': f'2026-11-{d:02d} 13:00:00'} for d in range(10, 30)]
        valores.append({'cotacaoVenda': 5.7407, 'dataHoraCotacao': '2026-12-11 13:05:00'})
        return {'value': valores}
    if 'apisidra' in url:
        cab = {'D2C': 'Variável (Código)'}
        linhas = [cab]
        for cat, m, a in (('7169', 0.36, 4.82), ('7657', -0.65, 4.47), ('7659', 0.21, 17.11), ('7658', 3.34, -0.18)):
            linhas.append({'D4C': cat, 'D2C': '63', 'V': str(m), 'D3C': '202611'})
            linhas.append({'D4C': cat, 'D2C': '2265', 'V': str(a), 'D3C': '202611'})
        return linhas
    if 'sgs.432' in url:
        return [{'data': '12/12/2026', 'valor': '13.75'}]
    raise OSError('url desconhecida')


ap._baixar = baixar_falso
PEDIDOS_IA = []
RESPOSTA = {
    'resumo': 'Split 12.000 BTUs inverter instalado custa por volta de R$ 2.500.',
    'unidade': 'valor total', 'faixa_min': 2000, 'preco_justo': 2500, 'faixa_max': 3000, 'confianca': 'media',
    'premissas': ['1 unidade', 'instalação simples incluída'],
    'fatores': [{'fator': 'Dólar', 'efeito': 'sobe', 'comentario': 'componentes importados'}],
    'cotacoes': [], 'melhor_indice': None, 'recomendacao': 'Cote ao menos 3 lojas.',
    'ressalvas': ['Preço pode variar com a marca.'],
}


def ia_falsa(sistema, usuario):
    PEDIDOS_IA.append((sistema, usuario))
    r = dict(RESPOSTA)
    n = usuario.count('- índice')
    if n:
        r['cotacoes'] = [{'indice': i, 'veredito': 'justo', 'nota': 8 - i, 'custo_beneficio': f'Opção {i}'} for i in range(n)]
        r['melhor_indice'] = 0
    return r


IA_ORIGINAL = ap._chamar_ia
ap._chamar_ia = ia_falsa

for u, papel_ in ((gestor, 'GESTOR'), (diretor, 'DIRETORIA')):
    AcessoCompras.objects.create(user=u, papel=papel_, liberado_por=superadmin)

print('Indicadores')
caches['default'].clear()
inds = ap.indicadores()
chaves = [i['chave'] for i in inds]
t('dólar PTAX, IPCA, gasolina, diesel, etanol e Selic entram', chaves == ['dolar', 'ipca', 'gasolina', 'diesel', 'etanol', 'selic'], chaves)
dolar = inds[0]
t('PTAX: último valor, data e variação de ~30 dias', dolar['texto'].startswith('R$ 5,7407') and dolar['referencia'] == '11/12/2026'
  and 'em ~30 dias' in dolar['texto'], dolar)
t('IPCA com 12 meses, mês e referência', inds[1]['texto'] == '+4,82% em 12 meses · +0,36% no mês' and inds[1]['referencia'] == 'nov/2026', inds[1])
n_antes = len(BAIXADOS)
ap.indicadores()
t('segunda vez vem do cache (não baixa de novo)', len(BAIXADOS) == n_antes)
caches['default'].delete('oc_ind:selic')
FORA.add('sgs.432')
inds = ap.indicadores()
selic = [i for i in inds if i['chave'] == 'selic'][0]
t('fonte fora do ar: entra o último valor bom, marcado como antigo', selic.get('antigo') and selic['valor'] == 13.75, selic)
caches['default'].clear()
FORA.add('apisidra')
inds = ap.indicadores()
t('fonte fora do ar sem valor salvo: fica de fora, sem quebrar',
  any(i.get('indisponivel') and i['chave'] == 'sidra' for i in inds) and inds[0]['chave'] == 'dolar', [i['chave'] for i in inds])
n_antes = len(BAIXADOS)
ap.indicadores()
t('fonte que caiu não é chamada de novo a cada análise', not any('apisidra' in u for u in BAIXADOS[n_antes:]))
FORA.clear()
caches['default'].clear()

print('Acessos')
t('quem não é do módulo não abre a Análise de Preços (404)', c_cur.get('/orcamentos-compras/analise-precos/').status_code == 404)
r = c_dir.get('/orcamentos-compras/analise-precos/')
html = r.content.decode()
t('Diretoria abre a página, com os indicadores de hoje', r.status_code == 200 and 'Dólar PTAX (venda)' in html
  and 'Óleo diesel (IPCA)' in html and 'ref. nov/2026' in html)
t('aba "Análise de Preços" no menu do módulo', 'href="/orcamentos-compras/analise-precos/"' in c_gestor.get('/orcamentos-compras/').content.decode())
t('aviso de que é estimativa', 'não substitui cotação' in html)

print('Pré-análise')
r = c_gestor.post('/orcamentos-compras/analise-precos/', {'item': 'Ar-condicionado split 12.000 BTUs', 'detalhes': 'Loja em Serra'})
a = AnalisePreco.objects.order_by('-id').first()
t('cria a análise PRÉ e abre o resultado', a and a.modo == 'PRE' and r.status_code == 302 and r.url.endswith(f'/analise-precos/{a.pk}/'))
t('a IA recebe item, detalhes e indicadores', 'Ar-condicionado split' in PEDIDOS_IA[-1][1] and 'Loja em Serra' in PEDIDOS_IA[-1][1]
  and 'Dólar PTAX' in PEDIDOS_IA[-1][1] and 'Gasolina (IPCA)' in PEDIDOS_IA[-1][1])
t('histórico guarda quem, entrada, indicadores e resultado', a.criado_por == gestor and a.detalhes == 'Loja em Serra'
  and len(a.indicadores) == 6 and a.resultado['preco_justo'] == 2500)
html = c_dir.get(f'/orcamentos-compras/analise-precos/{a.pk}/').content.decode()
t('tela mostra faixa, preço justo, premissas e indicadores usados', 'R$ 2.000,00' in html and 'R$ 2.500,00' in html
  and 'R$ 3.000,00' in html and 'instalação simples incluída' in html and 'Indicadores usados' in html and 'Banco Central (PTAX)' in html)
t('sem item, não chama a IA', (lambda n: (c_gestor.post('/orcamentos-compras/analise-precos/', {'item': ' '}), len(PEDIDOS_IA) == n)[1])(len(PEDIDOS_IA)))

print('Pós-análise avulsa')
r = c_dir.post('/orcamentos-compras/analise-precos/', {
    'item': 'Ar-condicionado split 12.000 BTUs',
    'cot-0-fornecedor': 'Frio Bom', 'cot-0-avista': '2.400,00', 'cot-0-parcelado': '2.640,00', 'cot-0-parcelas': '10', 'cot-0-prazo': '5 dias',
    'cot-1-fornecedor': 'Gelo Caro', 'cot-1-avista': '3.500',
    'cot-2-fornecedor': 'Barateiro', 'cot-2-avista': '1500,00', 'cot-2-obs': 'sem garantia'})
a = AnalisePreco.objects.order_by('-id').first()
res = a.resultado
t('com cotações vira PÓS', a.modo == 'POS' and len(a.cotacoes) == 3)
t('semáforo segue a faixa: justo, caro, barato', [c['veredito'] for c in res['cotacoes']] == ['justo', 'caro', 'barato'], res['cotacoes'])
t('diferença do preço justo e acréscimo do parcelado calculados', res['cotacoes'][0]['diferenca_pct'] == -4.0
  and res['cotacoes'][0]['acrescimo_parcelado_pct'] == 10.0 and res['cotacoes'][1]['diferenca_pct'] == 40.0)
t('IA recebe prazo, parcelamento e observação', '10x' in PEDIDOS_IA[-1][1] and 'prazo 5 dias' in PEDIDOS_IA[-1][1] and 'sem garantia' in PEDIDOS_IA[-1][1])
html = c_dir.get(f'/orcamentos-compras/analise-precos/{a.pk}/').content.decode()
t('tela mostra o semáforo e o melhor custo-benefício', 'Melhor custo-benefício' in html and 'Caro' in html and 'Barato' in html
  and 'Parcelado custa 10,0% a mais' in html, '')
html = c_dir.get('/orcamentos-compras/analise-precos/?modo=POS').content.decode()
t('histórico filtra por modo', 'Pós · 3 cotações' in html and 'Pré</span>' not in html)

print('Botões no orçamento')
pedido = PedidoCompra.objects.create(titulo='Cadeiras de escritório', descricao='10 unidades', criado_por=gestor)
OpcaoOrcamento.objects.create(pedido=pedido, ordem=1, fornecedor='Móveis A', valor_avista=Decimal('2300'), prazo_entrega='10 dias')
OpcaoOrcamento.objects.create(pedido=pedido, ordem=2, fornecedor='Móveis B', valor_avista=Decimal('3200'),
                              valor_parcelado=Decimal('3400'), parcelas=4)
html = c_dir.get(f'/orcamentos-compras/{pedido.pk}/').content.decode()
t('detalhe tem o botão "Analisar com IA"', 'Analisar com IA' in html and f'/orcamentos-compras/{pedido.pk}/analisar/' in html)
r = c_dir.post(f'/orcamentos-compras/{pedido.pk}/analisar/')
a = pedido.analises.first()
t('"Analisar com IA" faz a pós-análise das opções do pedido', a and a.modo == 'POS' and len(a.cotacoes) == 2
  and r.url.endswith(f'/orcamentos-compras/{pedido.pk}/#analise-ia') and 'Móveis B' in PEDIDOS_IA[-1][1])
html = c_dir.get(f'/orcamentos-compras/{pedido.pk}/').content.decode()
t('o resultado aparece no detalhe', 'Melhor custo-benefício' in html and 'Analisar de novo' in html and 'Móveis A' in html)
t('novo orçamento tem "Estimar preço"', 'Estimar preço' in c_gestor.get('/orcamentos-compras/novo/').content.decode())
r = c_gestor.post('/orcamentos-compras/analise-precos/estimar/', {'titulo': 'Notebook i5 16GB', 'descricao': '2 unidades'})
j = r.json()
t('"Estimar preço" devolve a pré-análise pronta', j['ok'] and 'Preço justo' in j['html'] and '/analise-precos/' in j['url']
  and AnalisePreco.objects.filter(item='Notebook i5 16GB', modo='PRE').exists())
t('estimar só por POST', c_gestor.get('/orcamentos-compras/analise-precos/estimar/').status_code == 405)
t('quem não é do módulo não estima (404)', c_cur.post('/orcamentos-compras/analise-precos/estimar/', {'titulo': 'x'}).status_code == 404)

print('IA indisponível')


class AuthenticationError(Exception):
    pass


def ia_401(sistema, usuario):
    raise AuthenticationError('Error code: 401 invalid_organization')


ap._chamar_ia = ia_401
total = AnalisePreco.objects.count()
r = c_gestor.post('/orcamentos-compras/analise-precos/', {'item': 'Impressora laser'}, follow=True)
html = r.content.decode()
t('chave recusada: mensagem clara "IA indisponível", sem salvar', 'IA indisponível' in html and 'recusou a chave' in html
  and AnalisePreco.objects.count() == total)
t('o que foi digitado continua no formulário', 'value="Impressora laser"' in html)
j = c_gestor.post('/orcamentos-compras/analise-precos/estimar/', {'titulo': 'Impressora laser'}).json()
t('"Estimar preço" avisa IA indisponível', not j['ok'] and 'IA indisponível' in j['erro'])
r = c_dir.post(f'/orcamentos-compras/{pedido.pk}/analisar/', follow=True)
t('"Analisar com IA" avisa e volta para o orçamento', 'IA indisponível' in r.content.decode() and pedido.analises.count() == 1)
ap._chamar_ia = lambda s, u: {'resumo': 'sem faixa'}
j = c_gestor.post('/orcamentos-compras/analise-precos/estimar/', {'titulo': 'Impressora laser'}).json()
t('resposta sem faixa de preço é recusada', not j['ok'] and 'sem faixa' in j['erro'])
ap._chamar_ia = IA_ORIGINAL
j = c_gestor.post('/orcamentos-compras/analise-precos/estimar/', {'titulo': 'Impressora laser'}).json()
t('sem chave configurada: IA indisponível (nenhuma chamada sai)', not j['ok'] and 'não está configurada' in j['erro'])
t('página avisa que a IA está sem chave', 'IA indisponível: a chave da OpenAI' in c_gestor.get('/orcamentos-compras/analise-precos/').content.decode())

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
