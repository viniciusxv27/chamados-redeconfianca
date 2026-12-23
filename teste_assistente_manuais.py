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
        self.ids, self.baixados, self.quebrado = list(NOMES), [], set()

    def materias(self):
        base = {'resumo': '', 'vigente': '1', 'vigencia': '', 'data_publicacao': '2025-09-11'}
        return [base | {'id': 1, 'slug': SLUG, 'titulo': 'Manuais operacionais', 'conteudo': html(self.ids),
                        'categoria': {'slug': 'saiba', 'descricao': 'Saiba +'}},
                base | {'id': 2, 'slug': 'outra', 'titulo': 'Outra', 'conteudo': html(list(NOMES)),
                        'categoria': {'slug': 'movel', 'descricao': 'Movel'}}]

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
        return Resp(200, {'data': {'noticias': {'per_page': 50, 'total': 2,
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

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
