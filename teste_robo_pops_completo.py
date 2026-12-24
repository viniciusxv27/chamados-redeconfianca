"""Buscar todo o Conteúdos Vivo: as POPs e o que há dentro delas aparecem na tela (24/12/2026).

Pedido: "a intenção do buscar todo o conteúdos vivo era buscar as pops e sub pops, tudo sobre, mas aparentemente não tá
buscando, sempre busca 15 matérias só". A busca lia as 42 POPs e os 541 anexos delas, mas a tela só contava matérias.

* a tela diz quantas POPs e quantos anexos estão na busca, POP a POP, e quais anexos não deram para ler;
* cada leitura conta POPs e anexos, e o andamento diz a etapa ("Etapa 1 de 3: lista 15 de 18" não é o total);
* categoria dentro de subcategoria também é lida (com volta para a consulta antiga se a API recusar);
* link que o portal não entrega neste canal é avisado; o que só mudou de nome (it-b2b virou pop-b2b) não.

Banco descartável (sqlite), portal FALSO: nada sai para a internet.
"""
import io
import os
import pathlib
import sys
import tempfile
from datetime import date, timedelta
from unittest import mock

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-pops-'))
(PASTA / 'zz_pops_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pops'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pops-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_pops_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
sys.modules.setdefault('anthropic', mock.MagicMock())
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from PIL import Image  # noqa: E402

from assistente import conteudos_vivo as cv, robo_conteudos as rc  # noqa: E402
from assistente.models import FonteConhecimento, ItemConteudo, VarreduraConteudo  # noqa: E402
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


def png(largura=330, altura=186, cor=(120, 20, 160)):
    b = io.BytesIO()
    Image.new('RGB', (largura, altura), cor).save(b, 'PNG')
    return b.getvalue()


def pdf_com_texto(texto):
    """Um PDF mínimo com uma linha de texto (Helvetica, sem acento)."""
    conteudo = f'BT /F1 12 Tf 72 720 Td ({texto}) Tj ET'.encode()
    objetos = [b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
               b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>',
               b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>',
               b'<</Length ' + str(len(conteudo)).encode() + b'>>stream\n' + conteudo + b'\nendstream']
    saida, posicoes = bytearray(b'%PDF-1.4\n'), []
    for n, obj in enumerate(objetos, 1):
        posicoes.append(len(saida))
        saida += f'{n} 0 obj'.encode() + obj + b'endobj\n'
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

    def iter_content(self, _tamanho):
        yield self.content

    def json(self):
        if self._dados is None:
            raise ValueError('sem json')
        return self._dados


BASE = 'https://www.conteudosvivo.com.br/_sys/portal/'


def mat(slug, cat='movel', titulo=None, conteudo='<p>Texto</p>', dias=60):
    return {'id': slug, 'slug': slug, 'titulo': titulo or f'Matéria {slug}', 'resumo': '', 'vigente': '1', 'vigencia': '',
            'data_publicacao': str(date.today() - timedelta(days=dias)), 'conteudo': conteudo,
            'categoria': {'slug': cat, 'descricao': {'pop': 'POP', 'its': 'IT’s'}.get(cat, cat.title())}, 'md': ''}


def anexo(n, nome):
    return f'<p><a href="https://cdn.fake/arquivo/{n}.pdf">{nome}</a></p>'


class Portal:
    """Três níveis de categoria; a matéria do terceiro nível só vem quando a lista dela é pedida."""

    def __init__(self):
        self.funda, self.quebrados, self.progresso = True, {'13.pdf'}, []
        self.lista = {m['slug']: m for m in [
            mat('indice-das-pops', 'pop', 'Procedimento Operacional Padrão: Vivo POP',
                f'<p><a href="{BASE}#/its/post/it-b2b">B2B</a> <a href="{BASE}#/its/post/it-appvivo">App</a> '
                f'<a href="{BASE}#/its/post/pop-lite">Lite</a> <a href="{BASE}#/its/post/pop-do-outro-canal">Outra</a></p>'),
            mat('pop-b2b', 'pop', 'POP - B2B', ''.join(anexo(n, f'Fluxo {n} da empresa') for n in (11, 12, 13))),
            mat('pop-appvivo', 'pop', 'POP - AppVivo', anexo(21, 'Cadastro no aplicativo')),
            mat('pop-vivo-lite', 'pop', 'POP - Vivo Lite'),
            mat('mapa', 'pop', 'POP - Mapa', '<p>Uso interno: proibido o download deste material.</p>'),
            mat('oferta', 'movel')]}
        self.neta = mat('pop-escondida', 'pop-interna', 'POP - Escondida', anexo(31, 'Anexo da escondida'))

    def post(self, url, data=None, json=None, headers=None, timeout=None, **kw):
        if url.endswith('login.php'):
            return Resp(200, {'access_token': 'tok', 'revista_canal': 'revista'})
        self.progresso.append(VarreduraConteudo.objects.values_list('progresso', flat=True).first())
        q, v = json['query'], json['variables']
        if 'midias(' in q:
            return Resp(200, {'data': {'midia': {'data': []}}})
        if 'categorias(' in q:
            if q.count('subcategorias') > 1 and not self.funda:
                return Resp(200, {'errors': [{'message': 'Query depth'}]})
            interna = [{'id': 3, 'categoria': 'POP interna', 'slug': 'pop-interna'}] if q.count('subcategorias') > 1 else []
            return Resp(200, {'data': {'categorias': {'data': [{'id': 1, 'categoria': 'Processos', 'slug': 'processos',
                        'subcategorias': [{'id': 2, 'categoria': 'POP', 'slug': 'pop', 'subcategorias': interna}]}]}}})
        if 'query Materia' in q:                    # slug desconhecido: a API devolve outra matéria no lugar
            m = self.neta if v['slug'] == 'pop-escondida' else self.lista.get(v['slug']) or self.lista['oferta']
            return Resp(200, {'data': {'noticias': {'data': [m]}}})
        todas = [self.neta] if v.get('categoriaSlug') == 'pop-interna' else [] if v.get('categoriaSlug') else list(self.lista.values())
        todas = todas if v['page'] == 1 else []
        return Resp(200, {'data': {'noticias': {'per_page': 50, 'total': len(todas), 'data': todas}}})

    def get(self, url, headers=None, timeout=None, stream=False, **kw):
        nome = url.split('?')[0].rsplit('/', 1)[-1]
        if nome in self.quebrados:
            return Resp(404)
        if nome.endswith('.pdf'):
            return Resp(200, conteudo=pdf_com_texto(f'Passo a passo numero {nome[:-4]} do procedimento'), tipo='application/pdf')
        return Resp(200, conteudo=png(), tipo='image/png')


print('\n== preparo ==')
chefe = User.objects.create(username='zz_chefe', email='zz1@zz.local', hierarchy='SUPERADMIN')
cc = Client()
cc.force_login(chefe)
rc.ESPERA = lambda s: None
rc.ROTAS_OBRIGATORIAS = ()
portal = Portal()
rc._http = lambda fonte: portal
vivo = rc.robo(rc.VIVO)
vivo.login, vivo.senha_cifrada = 'zz@zz.local', rc._fernet().encrypt(b'zz-de-mentira').decode()
vivo.save()
URL = '/assistente/conhecimento/configuracoes/'
pega = lambda slug: ItemConteudo.objects.filter(robo=vivo, chave__endswith=f'/post/{slug}').first()  # noqa: E731
tela = lambda: ' '.join(cc.get(URL).content.decode().split())  # noqa: E731

t('sem nada lido, a tela abre e não fala de POP lida', 'data-pops' not in tela())

print('\n== buscar todo ==')
v, _aviso = rc.pedir_varredura(rc.VIVO, chefe, em_thread=False, tudo=True)
t('a busca terminou', v.situacao == 'OK', (v.situacao, v.detalhe))
t('a POP da categoria dentro da subcategoria veio', pega('pop-escondida') is not None, v.detalhe)
t('e com o anexo dela', FonteConhecimento.objects.filter(caminho__contains='/pop-escondida/arquivo/', ativa=True).count() == 1)
t('conta POPs e anexos da leitura', v.lidos == 7 and v.pops == 6 and v.anexos == 4, (v.lidos, v.pops, v.anexos))
t('o resumo fala das POPs', rc.o_que_leu(v) == '7 matérias, sendo 6 POPs, com 4 anexos', rc.o_que_leu(v))
textos = [x for x in portal.progresso if x]
t('o andamento diz a etapa', any(x.startswith('Etapa 1 de 3 · lista 5 de 5: POP interna') for x in textos)
  and any(x.startswith('Etapa 2 de 3 · matéria 5 de 7') for x in textos)
  and any(x.startswith('Etapa 3 de 3 · ') for x in textos), textos)
s = rc.situacao()[rc.VIVO]['ultima']
t('a situação ao vivo leva o resumo', s['leu'] == rc.o_que_leu(v), s)

print('\n== links que o portal não entrega ==')
t('avisa a que não veio', 'pop-do-outro-canal' in v.detalhe, v.detalhe)
t('a que mudou de nome não é aviso', not any(x in v.detalhe for x in ('it-b2b', 'it-appvivo', 'pop-lite')), v.detalhe)
t('não grava outra no lugar', pega('pop-do-outro-canal') is None)

print('\n== a tela ==')
h = tela()
t('total de POPs e anexos', 'data-pops' in h and '<b>6</b> POPs' in h and '<b>4</b> anexos' in h, h[h.find('data-pops'):][:400])
t('POP a POP, com o link da página dela', f'/assistente/novidades/conteudo/{pega("pop-b2b").pk}/' in h and 'POP - Escondida' in h)
t('diz o anexo que não deu para ler', 'Fluxo 13 da empresa: não deu para ler' in h)
t('a que pede para não baixar aparece com o motivo', 'pede para não baixar' in h and pega('mapa').so_metadados)
t('o anexo lido leva ao documento', all(f'/assistente/conhecimento/documentos/{f.pk}/' in h
  for f in FonteConhecimento.objects.filter(caminho__contains='/arquivo/')))
t('a tabela mostra o que foi lido', 'sendo 6 POPs' in h and '4 anexos' in h)
t('o detalhe comprido abre inteiro', 'pop-do-outro-canal' in h)

print('\n== leitura comum e API que recusa ==')
portal.funda, portal.quebrados = False, set()
v = rc.varrer(rc.VIVO, origem='MANUAL')
t('sem o terceiro nível, a leitura segue pela consulta antiga', v.situacao == 'OK' and v.lidos >= 6, (v.situacao, v.detalhe))
t('leitura comum tem duas etapas', any((x or '').startswith('Etapa 2 de 2 · ') for x in portal.progresso))
t('o anexo que faltava entra e some do aviso', 'Fluxo 13 da empresa' in tela() and 'Fluxo 13 da empresa: não deu' not in tela()
  and FonteConhecimento.objects.filter(caminho__contains='/pop-b2b/arquivo/', ativa=True).count() == 3)
v = rc.varrer(rc.VIVO)
t('leitura que não leu POP não fala em POP', v.lidos == 0 and rc.o_que_leu(v) == '0 matérias', (v.lidos, rc.o_que_leu(v)))

print(f'\n{ok} ok, {fail} falhas')
sys.exit(1 if fail else 0)
