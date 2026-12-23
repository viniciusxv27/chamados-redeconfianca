"""Conteúdos Vivo: a página dos manuais operacionais é lida por inteiro, PDF a PDF (23/12/2026).

O robô lia o texto só dos 5 primeiros anexos de cada matéria e largava os acima de 25 MB. Na página dos manuais cada PDF
vira um documento do acervo, com o nome do manual e a página de cada trecho.

Banco descartável (sqlite), portal FALSO e PDFs sintéticos: nada sai para a internet.
"""
import io
import os
import pathlib
import re
import sys
import tempfile
import zipfile
from datetime import date, timedelta
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-manuais-'))
(PASTA / 'zz_manuais_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-manuais'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-manuais-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_manuais_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
sys.modules.setdefault('anthropic', mock.MagicMock())
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from django.core.cache import caches  # noqa: E402
from django.core.files.storage import default_storage  # noqa: E402
from django.utils import timezone  # noqa: E402
from PIL import Image  # noqa: E402

from assistente import conteudos_vivo as cv, espelho as esp, robo_conteudos as rc  # noqa: E402
from assistente import conhecimento as con, manuais as man  # noqa: E402
from assistente.models import FonteConhecimento, ItemConteudo, Novidade, RoboConteudo, TrechoConhecimento  # noqa: E402
from users.models import User  # noqa: E402

ok = fail = 0
HOJE = date(2026, 12, 21)


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


def pdf(*paginas):
    """Um PDF com uma linha de texto por página (Helvetica, sem acento); '' = página sem texto (só imagem)."""
    n = len(paginas)
    filhos = ' '.join(f'{4 + 2 * i} 0 R' for i in range(n))
    objetos = [b'<</Type/Catalog/Pages 2 0 R>>', f'<</Type/Pages/Kids[{filhos}]/Count {n}>>'.encode(),
               b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>']
    for i, texto in enumerate(paginas):
        c = f'BT /F1 9 Tf 20 720 Td ({texto}) Tj ET'.encode() if texto else b' '
        objetos.append(b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 9000 792]/Resources<</Font<</F1 3 0 R>>>>/Contents '
                       + f'{5 + 2 * i} 0 R>>'.encode())
        objetos.append(b'<</Length ' + str(len(c)).encode() + b'>>stream\n' + c + b'\nendstream')
    saida, posicoes = bytearray(b'%PDF-1.4\n'), []
    for k, obj in enumerate(objetos, 1):
        posicoes.append(len(saida))
        saida += f'{k} 0 obj'.encode() + obj + b'endobj\n'
    xref = len(saida)
    saida += f'xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n'.encode()
    for p in posicoes:
        saida += f'{p:010d} 00000 n \n'.encode()
    saida += f'trailer<</Root 1 0 R/Size {len(objetos) + 1}>>\nstartxref\n{xref}\n%%EOF'.encode()
    return bytes(saida)


class Resp:
    def __init__(self, status=200, dados=None, conteudo=b'', tipo='application/json'):
        self.status_code, self._dados, self.content = status, dados, conteudo
        self.headers = {'Content-Type': tipo, 'Content-Length': str(len(conteudo))}

    def json(self):
        if self._dados is None:
            raise ValueError('sem json')
        return self._dados

    def iter_content(self, n):
        yield self.content


SLUG = 'manuais-operacionais-tudo-o-que-voce-precisa-em-um-so-lugar'
U = 'https://apisunr.before.com.br/api/v1/revista-online/arquivo/download/'
ARQ = {str(n): pdf(f'Manual numero {n} orienta o assunto{n} na loja') for n in range(101, 108)}
ARQ['103'] = pdf('Capa do manual de acessibilidade', '', 'Rampa com largura minima de noventa centimetros ' * 45)
NOMES = {'101': 'Manual A', '102': 'Manual B', '103': 'Manual de acessibilidade:', '104': 'Manual D', '105': 'Manual E',
         '106': '3G', '107': '2013'}


def html(ids):
    a = {i: f'<a href="{U}{i}">{NOMES[i]}</a>' for i in ids}
    return ('<p>Confira cada manual:</p><ul>' + ''.join(f'<li>{a[i]}: resumo {i}.</li>' for i in ids if i not in ('106', '107'))
            + (f'<li>Manuais de lojas {a["106"]}: identidade.</li>' if '106' in a else '')
            + (f'<li>Baixe tambem os manuais arquitetonicos dos anos anteriores: {a["107"]}.</li>' if '107' in a else '')
            + '</ul>')


class Portal:
    def __init__(self):
        self.ids, self.baixados, self.quebrado, self.pops = list(NOMES), [], set(), []

    def materias(self):
        base = {'resumo': '', 'vigente': '1', 'vigencia': '', 'data_publicacao': '2025-09-11'}
        return [base | {'id': 1, 'slug': SLUG, 'titulo': 'Manuais operacionais', 'conteudo': html(self.ids),
                        'categoria': {'slug': 'saiba', 'descricao': 'Saiba +'}},
                base | {'id': 2, 'slug': 'outra', 'titulo': 'Outra', 'conteudo': html(list(NOMES)),
                        'categoria': {'slug': 'movel', 'descricao': 'Movel'}}] + self.pops

    def post(self, url, data=None, json=None, **kw):
        if url.endswith('login.php'):
            return Resp(200, {'access_token': 'tok', 'revista_canal': 'revista'})
        q, v = json['query'], json['variables']
        if 'midias(' in q:
            return Resp(200, {'data': {'midia': {'data': []}}})
        if 'categorias(' in q:
            return Resp(200, {'data': {'categorias': {'data': []}}})
        if 'query Materia' in q:
            return Resp(200, {'data': {'noticias': {'data': [m for m in self.materias() if m['slug'] == v['slug']]}}})
        return Resp(200, {'data': {'noticias': {'per_page': 50, 'total': 2 + len(self.pops),
                                                'data': self.materias() if v['page'] == 1 else []}}})

    def get(self, url, headers=None, **kw):
        i = url.split('?')[0].rsplit('/', 1)[-1]
        self.baixados.append(i)
        return Resp(404) if i not in ARQ or i in self.quebrado else Resp(200, conteudo=ARQ[i], tipo='application/pdf')


portal = Portal()
rc._http = lambda fonte: portal
rc.EM_THREAD, rc.ESPERA = False, lambda s: None
chefe = User.objects.create_user(username='zz_chefe', email='zz1@example.com', password='x', is_superuser=True)
consultor = User.objects.create_user(username='zz_cn', email='zz2@example.com', password='x')
r = rc.robo(rc.VIVO)
RoboConteudo.objects.filter(pk=r.pk).update(login='zz', senha_cifrada=rc._fernet().encrypt(b'zz-falsa').decode())


def ler(origem='MANUAL'):
    portal.baixados.clear()
    v = rc.varrer(rc.VIVO, origem=origem, user=chefe, hoje=HOJE)
    return v


def docs(item):
    return {f.caminho.rsplit('/', 1)[-1]: f for f in man.do_item(item)}


print('\n== Lê todos os manuais, cada um no seu documento')
portal.quebrado = {'106'}
v = ler()
t('a leitura terminou', v.situacao == 'OK', (v.situacao, v.detalhe))
item = ItemConteudo.objects.get(chave=f'saiba/post/{SLUG}')
d = docs(item)
t('seis dos sete manuais viraram documento (um não baixou)', sorted(d) == ['101', '102', '103', '104', '105', '107'], sorted(d))
t('o que não veio aparece no detalhe da leitura', 'Manuais de lojas 3G' in v.detalhe, v.detalhe)
t('o nome é o do link, sem os dois-pontos', d['103'].titulo == 'Manual de acessibilidade', d['103'].titulo)
t('nome curto leva o que vem antes', d['107'].titulo == 'Manuais arquitetonicos dos anos anteriores 2013', d['107'].titulo)
tr = list(d['103'].trechos.order_by('ordem'))
t('cada trecho diz a página', tr[0].referencia == 'página 1' and all('página 3' in x.referencia for x in tr[1:]) and len(tr) > 2,
  [x.referencia for x in tr])
t('a página só de imagem fica avisada', '1 página só de imagem' in d['103'].observacao, d['103'].observacao)
pai = item.fonte_conhecimento
texto_pai = ' '.join(pai.trechos.values_list('texto', flat=True))
t('o texto do manual não se repete no documento da matéria', 'assunto101' not in texto_pai and 'resumo 101' in texto_pai, texto_pai[:300])
t('a matéria guardada não mudou de forma', item.conteudo.count('### Anexo ') == 5, item.conteudo.count('### Anexo '))
outra = ItemConteudo.objects.get(chave='movel/post/outra')
t('as outras matérias seguem como antes', not man.do_item(outra)
  and 'assunto101' in ' '.join(outra.fonte_conhecimento.trechos.values_list('texto', flat=True)))

print('\n== A Conf.IA acha pelo manual')
for quem in (chefe, consultor):
    achou = con.consultar(quem, 'qual a largura minima da rampa no manual de acessibilidade?')
    lista = achou.get('acervo') or achou.get('conteudos_vivo') or []
    t(f'{quem.username}: vem o manual certo, com a página', lista and lista[0]['fonte'] == 'Manual de acessibilidade'
      and 'página 3' in lista[0]['onde'], lista[:1])

originais = dict(ARQ)
ARQ['107'] = pdf('Balcao de atendimento altura noventa centimetros balcao balcao')
ARQ['102'] = pdf('Balcao de atendimento com altura de cem centimetros')
item.refresh_from_db()
local = lambda url, destino: pathlib.Path(destino).write_bytes(ARQ[url.rsplit('/', 1)[-1]]) or True  # noqa: E731
with mock.patch.object(man, '_da_copia', lambda *a: False):
    portal.quebrado = {'106'}
    man.ler(item, baixar=lambda u, d: not u.endswith('106') and local(u, d), de_novo=True)
nomes = [x['fonte'] for x in con.consultar(chefe, 'qual a altura do balcao de atendimento?')['acervo']]
t('o manual atual vem antes do de ano anterior', nomes[:1] == ['Manual B'] and any('2013' in x for x in nomes), nomes)
nomes = [x['fonte'] for x in con.consultar(chefe, 'altura do balcao de atendimento no manual de 2013')['acervo']]
t('quem pede o ano recebe o daquele ano', nomes[:1] == ['Manuais arquitetonicos dos anos anteriores 2013'], nomes)
obra = FonteConhecimento(titulo='Manual Arquitetônico Teste', caminho='x/arquivo/1')
t('manual de obra pesa menos que o de atendimento, e o de ano anterior menos ainda',
  man.peso_do_manual(FonteConhecimento(titulo='Manual de PDV', caminho='x/arquivo/2')) == 1 > man.peso_do_manual(obra)
  > man.peso_do_manual(FonteConhecimento(titulo='Manuais arquitetônicos dos anos anteriores 2018', caminho='x/arquivo/3')))
achados = [(1.0, mock.Mock(fonte=FonteConhecimento(titulo='POP Fibra', caminho='x'))), (0.8, mock.Mock(fonte=obra))]
t('e volta ao peso cheio quando a pergunta é da obra ou do modelo da loja',
  [a[1].fonte.titulo for a in man.o_do_ano_primeiro('fachada da loja platinum', achados)][0] == 'Manual Arquitetônico Teste'
  and [a[1].fonte.titulo for a in man.o_do_ano_primeiro('quer instalar a fibra', achados)][0] == 'POP Fibra')
ARQ.update(originais)

print('\n== Leituras seguintes')
portal.quebrado, novas = set(), Novidade.objects.count()
antes = {k: f.pk for k, f in d.items()}
ler()
d = docs(item)
t('o que faltou entra na próxima', sorted(d) == sorted(NOMES), sorted(d))
t('o já lido não é refeito', all(d[k].pk == pk for k, pk in antes.items()))
item.refresh_from_db()
t('completar manual não gera "Atualizado"', item.revisao == 1 and Novidade.objects.count() == novas, (item.revisao, Novidade.objects.count(), novas))
qtd = portal.baixados.count('107')
ler()
t('manual lido não é baixado de novo para ler', portal.baixados.count('107') <= 1, portal.baixados)
item.refresh_from_db()
man.ler(item, baixar=lambda url, destino: pathlib.Path(destino).write_bytes(ARQ[url.rsplit('/', 1)[-1]]) or True,
                  imagens={'103': {2: 'Banheiro acessivel com barras de apoio'}}, de_novo=True)
texto = ' '.join(docs(item)['103'].trechos.values_list('texto', flat=True))
t('página de imagem lida à parte entra no manual', 'barras de apoio' in texto and 'só de imagem' not in docs(item)['103'].observacao,
  docs(item)['103'].observacao)
ler()
t('e a leitura seguinte não apaga o que veio da imagem',
  'barras de apoio' in ' '.join(docs(item)['103'].trechos.values_list('texto', flat=True)))

ARQ['108'], NOMES['108'] = ARQ['104'], 'Manual D novo'
portal.ids.append('108')
ler()
item.refresh_from_db()
if '108' not in docs(item):                       # a lista não mudou: a matéria só é relida no botão
    ler()
d = docs(item)
t('dois links para o mesmo arquivo: o texto fica uma vez, com os dois nomes',
  d['104'].titulo == 'Manual D e Manual D novo' and d['108'].trechos.count() == 1
  and 'mesmo arquivo' in d['108'].trechos.first().texto, (d['104'].titulo, d['108'].trechos.first().texto))

print('\n== Arquivo grande')
with mock.patch.object(cv, 'MAX_ANEXO', 300), mock.patch.object(man, 'MAX_MANUAL', 900):
    TrechoConhecimento.objects.filter(fonte__in=man.do_item(item)).delete()
    man.do_item(item).delete()
    ItemConteudo.objects.filter(pk=item.pk).update(extra=dict(item.extra, arquivos=[]))
    ler()
    d = docs(item)
t('acima do limite dos anexos é lido mesmo assim', '101' in d and '107' in d, sorted(d))
t('acima do limite dos manuais fica de fora', '103' not in d, sorted(d))
ler()

print('\n== Sai junto com a matéria')
portal.ids.remove('102')
ler()
t('manual tirado da página sai da busca', '102' not in docs(item) and not FonteConhecimento.objects.filter(
    caminho__endswith='/arquivo/102', ativa=True).exists())
item.refresh_from_db()
item.restrito = True
item.save()
rc._publicar(item)
t('matéria restrita leva os manuais para o caminho restrito', docs(item) and all(
    con.e_restrito_do_robo(f) for f in docs(item).values()), [f.caminho for f in docs(item).values()])
t('o consultor deixa de receber', 'Manual de acessibilidade' not in [
    x['fonte'] for x in con.consultar(consultor, 'largura minima da rampa').get('conteudos_vivo') or []])
item.faltas = 9
item.save()
rc._publicar(item)
t('matéria fora do ar tira os manuais da busca', not FonteConhecimento.objects.filter(
    caminho__contains='/arquivo/', ativa=True).exists())

print('\n== As POPs: todos os anexos, não só os 5 primeiros')


def em_zip(arquivos):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        for nome, dados in arquivos.items():
            z.writestr(nome, dados)
    return b.getvalue()


def planilha(linhas):
    import openpyxl
    livro, b = openpyxl.Workbook(), io.BytesIO()
    for linha in linhas:
        livro.active.append(linha)
    livro.save(b)
    return b.getvalue()


A, W = 'http://schemas.openxmlformats.org/drawingml/2006/main', 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
slide = f'<p xmlns="x" xmlns:a="{A}"><a:p><a:r><a:t>%s</a:t></a:r></a:p></p>'
ARQ.update({str(n): pdf('Capa', f'Passo do anexo{n} no sistema zebra{n}') for n in range(201, 208)})
ARQ['208'] = planilha([['Loja', 'Tarifa'], ['Exemplo', 'girafa quarenta reais']])
ARQ['209'] = em_zip({'ppt/slides/slide1.xml': slide % 'Abertura', 'ppt/slides/slide2.xml': slide % 'Tela do hipopotamo'})
ARQ['210'] = em_zip({'word/document.xml': f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>Termo do rinoceronte assinado'
                                          '</w:t></w:r></w:p></w:body></w:document>'})
ARQ['211'] = em_zip({'Manual do portal.pdf': pdf('Capa', 'Portal do tamandua na segunda folha')})
icone = io.BytesIO()
Image.new('RGB', (8, 8)).save(icone, 'PNG')
ARQ['212'], ARQ['213'] = icone.getvalue(), b'\xd0\xcf\x11\xe0 planilha antiga'
ARQ['214'] = pdf('Capa', 'POP velha: a multa do pinguim era de dez reais. Tarifa girafa antiga')
ARQ['215'] = em_zip({'Formulario A.pdf': pdf('Formulario da foca'), 'Formulario B.pdf': pdf('Formulario da lontra')})
ARQ['216'] = ARQ['201']
PASSO = 'Para dar entrada no estoque do elefante abra a transacao, confira a nota, informe o deposito e grave o documento '
ARQ['218'], ARQ['219'] = pdf(PASSO + 'v1'), pdf(PASSO + 'v2')
ARQ['220'] = pdf('No aquario a entrada do elefante e pela porta lateral, com o gerente presente')
ARQ['217'] = pdf('Regra do pinguim com CPF123.456.789-09X ou 12345678909 e pedido 12345678900 na tela')
IDS_POP = [str(n) for n in range(201, 214)]
corpo = '<p>Consulte a POP da girafa.</p>' + ''.join(f'<p><a href="{U}{i}">Anexo numero {i}</a></p>' for i in IDS_POP)
# como nas páginas reais: resto vazio de link para a versão antiga (vem primeiro) e nome partido em dois links
corpo = (f'<p><a href="{U}214"></a><span>Consulte online.</span></p>' + corpo
         + f'<p><a href="{U}215">Formularios</a></p><p><a href="{U}217">R</a><a href="{U}217">egularizacao de Nota</a></p>')
base = {'resumo': '', 'vigente': '1', 'vigencia': '', 'data_publicacao': '2025-09-11'}
portal.pops = [base | {'id': 3, 'slug': 'pop-zoologico', 'titulo': 'POP - Zoologico', 'conteudo': corpo,
                       'categoria': {'slug': 'pop', 'descricao': 'POP'}},
               base | {'id': 4, 'slug': 'pop-fechada', 'titulo': 'POP - Fechada',
                       'conteudo': '<p>Favor nao baixar o material, apenas consultar no portal. Não faça download.</p>' + corpo,
                       'categoria': {'slug': 'pop', 'descricao': 'POP'}}]
v = ler()
pop = ItemConteudo.objects.select_related('fonte_conhecimento').get(chave__endswith='pop-zoologico')
d = docs(pop)
t('a seção é POP', pop.secao == 'POP', pop.secao)
t('os 13 anexos com texto viraram documento', sorted(d) == IDS_POP[:11] + ['215', '217'], (sorted(d), v.detalhe))
t('link vazio, que ninguém vê na página, não entra (era a versão antiga)', '214' not in d and 'multa do pinguim' not in
  ' '.join(TrechoConhecimento.objects.filter(fonte__ativa=True).values_list('texto', flat=True)))
t('nome partido em dois links fica inteiro', d['217'].titulo == 'Regularizacao de Nota', d['217'].titulo)
guardado = d['217'].trechos.get().texto
t('CPF que aparece no anexo não é guardado', '123.456' not in guardado and '12345678909' not in guardado and 'pedido 12345678900' in guardado, guardado)
t('zip com vários PDFs: todos são lidos', 'foca' in str(list(d['215'].trechos.values_list('texto', flat=True)))
  and 'lontra' in str(list(d['215'].trechos.values_list('texto', flat=True))), list(d['215'].trechos.values_list('texto', flat=True)))
t('o ícone não vira documento nem falta', '212' not in d and 'numero 212' not in v.detalhe, v.detalhe)
t('a planilha antiga, que não abre, é avisada', 'Anexo numero 213' in v.detalhe and 'POP - Zoologico' in v.detalhe, v.detalhe)


def achado(quem, pergunta):
    r = con.consultar(quem, pergunta)
    return ((r.get('acervo') or r.get('conteudos_vivo') or [{}])[0])


for pergunta, nome, onde in (('como faz no sistema zebra207?', '207', 'páginas 1 a 2'), ('qual a tarifa girafa?', '208', 'parte 1'),
                             ('tela do hipopotamo', '209', 'slides 1 a 2'), ('termo do rinoceronte', '210', 'parte 1'),
                             ('portal do tamandua', '211', 'páginas 1 a 2')):
    x = achado(consultor, pergunta)
    t(f'acha no anexo: {pergunta}', x.get('fonte') == f'Anexo numero {nome}' and x['onde'] == onde
      and 'POP - Zoologico' in x['edicao'], x)
texto_pai = ' '.join(pop.fonte_conhecimento.trechos.values_list('texto', flat=True))
t('o documento da POP não repete os anexos', 'POP da girafa' in texto_pai and 'zebra201' not in texto_pai, texto_pai[:200])
fechada = ItemConteudo.objects.get(chave__endswith='pop-fechada')
t('a que pede para não baixar continua só com título e link', fechada.so_metadados and not man._todos(fechada).exists(),
  fechada.so_metadados)

aberto = con.ler_documento(chefe, 'POP - Zoologico')
t('abrir a POP lista os anexos dela', len(aberto.get('anexos') or []) == 13 and 'Anexo numero 201' in str(aberto['anexos']), aberto)
dentro = con.ler_documento(chefe, 'POP - Zoologico', busca='hipopotamo')
t('procurar dentro da POP procura nos anexos', 'Anexo numero 209' in str(dentro['texto']), dentro)
lista = con.ler_documento(chefe)['documentos']
t('a lista geral traz a POP, com a conta dos anexos, e não um por um', not [x for x in lista if 'Anexo numero' in x['titulo']]
  and [x['anexos'] for x in lista if x['titulo'] == 'POP - Zoologico'] == [13], [x['titulo'] for x in lista])
pops = {k: f.pk for k, f in d.items()}
ler()
portal.pops.append(base | {'id': 5, 'slug': 'pop-aquario', 'titulo': 'POP - Aquario', 'categoria': {'slug': 'pop', 'descricao': 'POP'},
                           'conteudo': f'<p><a href="{U}216">Anexo do aquario</a></p>'
                           + ''.join(f'<p><a href="{U}{i}">Entrada do elefante</a></p>' for i in ('218', '219', '220'))})
ler()
achou = [x['trecho'] for x in con.consultar(chefe, 'passo do sistema zebra201')['acervo'] if 'zebra201' in x['trecho']]
t('o mesmo arquivo em duas POPs não ocupa a resposta duas vezes', len(achou) == 1, achou)
achou = [x['trecho'] for x in con.consultar(chefe, 'como dar entrada do elefante no estoque')['acervo'] if x['fonte'] == 'Entrada do elefante']
t('duas cópias quase iguais com o mesmo nome contam uma vez, e a diferente continua', len(achou) == 2 and 'aquario' in str(achou), achou)
t('a leitura seguinte não refaz os anexos', {k: f.pk for k, f in docs(pop).items()} == pops)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
