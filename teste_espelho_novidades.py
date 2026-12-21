"""Novidades como espelho do Conteúdos Vivo e do Trade Marketing (21/12/2026).

Pedido: "Aqui no trade marketing, pedir pra puxar tudo que tem no site que está vigente / em novidades: Dentro dos
topicos, precisava trazer as informações para não precisar abrir o conteudosvivo, a ideia é tornar a aba "Novidades"
o espelho do conteudos, trazendo tudo, imagem, textos datas e etc... pode trazer tudo".

O que vale:
* a matéria do Conteúdos Vivo é guardada inteira: o HTML limpo (sem script, estilo nem evento; link sem token), as
  imagens do texto no armazenamento do portal, os anexos (PDF, Word, PowerPoint, Excel) e os dados que o portal mostra
  (publicado em/às, por quem, tags, expira em, leitura obrigatória). Nada disso entra na assinatura: guardar o espelho
  não vira "Atualizado" no feed;
* imagem que falha é tentada de novo na próxima leitura (até 3 vezes); matéria sem o espelho inteiro é relida antes das
  outras; o que pede para não baixar continua só com título, resumo e link;
* o Trade Marketing traz todos os canais e tudo o que está valendo: versão mais velha com vigência em dia não é
  "substituída"; o arquivo de cada material é guardado (PDF, PowerPoint, imagem, ZIP com a lista e as imagens de
  dentro) aos poucos, sem repetir o que já veio; ler o arquivo pela primeira vez não vira novidade;
* /assistente/novidades/ lista todos os conteúdos que estão valendo (não só as novidades), cada um com a sua página
  (/assistente/novidades/conteudo/<pk>/) com capa, texto inteiro, imagens, anexos, datas e o arquivo do Trade na tela;
  imagens e arquivos só saem para quem pode ver o conteúdo; para quem não é SUPERADMIN, conteúdo que fala de fator ou
  remuneração aparece só em texto, sem a frase.

Banco descartável (sqlite), armazenamento em pasta temporária e portais FALSOS: nada sai para a internet, ninguém entra
no Conteúdos Vivo.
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

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-espelho-'))
(PASTA / 'zz_espelho_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-espelho'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-espelho-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_espelho_settings'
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
from assistente.conhecimento import _sem_fatores  # noqa: E402
from assistente.models import ItemConteudo, Novidade, RoboConteudo  # noqa: E402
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


def pptx(texto):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>')
        z.writestr('ppt/slides/slide1.xml',
                   '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                   'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><p:sp>'
                   f'<p:txBody><a:p><a:r><a:t>{texto}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>')
    return b.getvalue()


def zip_de_artes():
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('artes/', '')
        z.writestr('artes/vitrine-1.png', png(cor=(200, 10, 10)))
        z.writestr('artes/vitrine-2.png', png(cor=(10, 10, 200)))
        z.writestr('artes/leia-me.txt', 'Use as artes ate 31/12.')
    return b.getvalue()


def limpar_caches():
    for nome in ('default', 'local'):
        caches[nome].clear()


# ---------------------------------------------------------------------------
print('\n== A matéria em HTML limpo ==')
BASE = cv.base_do_portal(cv.LOGIN_PADRAO)
HTML = ('<h1 style="color:red" onclick="x()">Título zz</h1><p>Texto <strong>forte</strong> e '
        '<a href="https://site.zz.invalid/a?token=SEG&x=1" onclick="y">link</a> <a href="javascript:alert(1)">mal</a></p>'
        '<script>alert(1)</script><style>p{color:red}</style>'
        '<p><img src="/storage/foto.png?token=SEG" alt="Foto zz" onerror="x"> <img src="data:image/png;base64,AAAA">'
        ' <img src="https://cdn.zz.invalid/quebrada.png"></p>'
        '<table><tr><td colspan="2" style="x">A</td><td rowspan="abc">B</td></tr></table>'
        '<iframe src="https://www.youtube.com/embed/abc"></iframe><iframe src="https://malicioso.zz.invalid/x"></iframe>'
        '<p><a href="https://cdn.zz.invalid/arquivos/regra.pdf?token=SEG">Regra em PDF</a></p><p>&nbsp;</p>'
        '<font face="x">antigo</font>')
vistas = []


def _imagem(url):
    vistas.append(url)
    return None if 'quebrada' in url else 'a' * 40


saida = esp.limpar_html(HTML, BASE, imagem=_imagem, anexo=lambda u: 'b' * 40 if 'regra.pdf' in u else None)
t('título vira h2 sem estilo nem evento', '<h2>Título zz</h2>' in saida, saida[:200])
t('negrito fica', '<strong>forte</strong>' in saida)
t('sem onclick, onerror nem style', not re.search(r'onclick|onerror|style=', saida), saida)
t('script e estilo saem com o conteúdo', '<script' not in saida and 'alert(1)' not in saida and 'color:red' not in saida)
t('link javascript sai, o texto fica', 'javascript:' not in saida and 'mal' in saida)
t('link sem token e abrindo em outra aba', 'href="https://site.zz.invalid/a?x=1"' in saida
  and 'target="_blank"' in saida and 'noopener' in saida and 'SEG' not in saida, saida)
t('imagem relativa vira endereço do portal', bool(vistas) and vistas[0].startswith('https://www.conteudosvivo.com.br/'),
  vistas)
t('imagem guardada vira referência interna, com o texto alternativo', f'data-midia="{"a" * 40}"' in saida
  and 'alt="Foto zz"' in saida and 'src=' not in saida)
t('imagem embutida (data:) não é baixada nem fica', 'data:image' not in saida and all('data:' not in v for v in vistas))
t('imagem que não veio sai do texto', saida.count('<img') == 1, saida.count('<img'))
t('tabela fica com colspan; rowspan inválido sai', 'colspan="2"' in saida and 'rowspan' not in saida)
t('vídeo do YouTube vira link para assistir', 'youtube.com/embed/abc' in saida and 'Assistir ao vídeo' in saida
  and '<iframe' not in saida)
t('iframe de outro site sai', 'malicioso' not in saida)
t('anexo guardado vira referência interna', f'data-anexo="{"b" * 40}"' in saida)
t('parágrafo vazio sai', '<p>\xa0</p>' not in saida and '<p></p>' not in saida and '<p> </p>' not in saida)
t('tag antiga sai, o texto fica', 'antigo' in saida and '<font' not in saida)
t('tag aberta é fechada', esp.limpar_html('<p><strong>aberto') == '<p><strong>aberto</strong></p>',
  esp.limpar_html('<p><strong>aberto'))
t('fechamento solto é ignorado', esp.limpar_html('</div>texto</p>') == 'texto', esp.limpar_html('</div>texto</p>'))
t('texto escapado', esp.limpar_html('<p>a &lt;b&gt; c</p>') == '<p>a &lt;b&gt; c</p>')
aspas = esp.limpar_html('<img src="https://x.zz.invalid/a.png" alt="a&quot; onload=&quot;x">', imagem=lambda u: 'c' * 40)
t('aspas no atributo não abrem evento', '" onload' not in aspas and 'data-midia' in aspas, aspas)
t('HTML enorme demais não é guardado', esp.limpar_html('<p>' + 'x' * (esp.MAX_HTML + 10) + '</p>') == '')
t('URL com token no texto sai sem o token',
  'SEG' not in esp.limpar_html('<p>veja https://x.zz.invalid/a?token=SEG</p>', filtro=rc._sem_segredo))
t('link para outra matéria do portal vira referência interna',
  'data-materia="ofertas/post/natal-zz"' in esp.limpar_html(f'<a href="{BASE}#/ofertas/post/natal-zz">Natal</a>', BASE))

print('\n== Para quem não é SUPERADMIN: sai o bloco que fala de fator, o resto fica ==')


def _bloqueia(texto):
    return 'fator' in texto.lower()


h = esp.limpar_html('<p>Frase boa zz.</p><p>O <b>fa</b>tor é 1,2 <img src="https://x.zz.invalid/a.png"></p>'
                    '<ul><li>Item ok zz</li><li>Fator 3</li></ul>'
                    '<table><tr><td>Fator</td><td>1,2</td></tr><tr><td>Prazo</td><td>30 dias</td></tr></table>'
                    '<div>Texto solto. Fator na raiz.<p>Dentro zz</p></div><h3>Fim zz</h3>',
                    imagem=lambda u: 'd' * 40, bloquear=_bloqueia)
t('o parágrafo com fator sai inteiro (mesmo partido em tags)', 'Frase boa zz.' in h and '1,2' not in h
  and 'tor é' not in h, h)
t('a imagem do parágrafo que saiu também sai', 'data-midia' not in h)
t('na lista sai só o item', 'Item ok zz' in h and 'Fator 3' not in h)
t('na tabela sai a linha inteira (nada de número solto)', '30 dias' in h and 'Prazo' in h and 'Fator' not in h)
t('o bloco com texto solto de fator sai com o que tem dentro', 'Texto solto' not in h and 'Dentro zz' not in h)
t('o que vem depois continua', '<h3>Fim zz</h3>' in h)
raiz = esp.limpar_html('Antes zz. O fator é 2. Depois zz.', bloquear=_bloqueia,
                       filtro=lambda x: _sem_fatores(x) if 'fator' in x.lower() else x)
t('texto solto fora de bloco perde só a frase', 'fator' not in raiz.lower() and 'Antes zz.' in raiz
  and 'Depois zz.' in raiz, raiz)

print('\n== Arquivos guardados ==')
arq = esp.guardar_arquivo(pdf_com_texto('Regra zz'), 'Regra IC1.pdf')
t('guarda o arquivo pelo conteúdo', bool(arq) and re.fullmatch(r'[0-9a-f]{40}', arq['sha'] or '')
  and arq['caminho'].startswith(esp.PASTA_ARQUIVOS) and default_storage.exists(arq['caminho']), arq)
t('com nome, tipo e tamanho', arq['nome'] == 'Regra IC1.pdf' and arq['tipo'] == 'pdf' and arq['tamanho'] > 100)
t('o mesmo arquivo não sobe duas vezes', esp.guardar_arquivo(pdf_com_texto('Regra zz'), 'outro.pdf')['caminho']
  == arq['caminho'])
t('tipos', [esp.tipo_do_arquivo(n) for n in ('a.pptx', 'a.zip', 'a.PNG', 'a.xlsx', 'a.docx', 'a.bin')]
  == ['apresentacao', 'zip', 'imagem', 'planilha', 'documento', 'outro'])
t('nome vem do endereço, sem token', esp.nome_do_endereco('https://cdn.zz.invalid/arq/Regra%20IC1.pdf?token=x')
  == 'Regra IC1.pdf')
t('arquivo vazio não é guardado', esp.guardar_arquivo(b'', 'x.pdf') is None)
t('ZIP: a lista de arquivos (sem pastas)', esp.nomes_do_zip(zip_de_artes())
  == ['artes/vitrine-1.png', 'artes/vitrine-2.png', 'artes/leia-me.txt'])
t('ZIP: as imagens de dentro', len(esp.imagens_do_zip(zip_de_artes())) == 2)
t('ZIP quebrado não derruba', esp.nomes_do_zip(b'nada') == [] and esp.imagens_do_zip(b'nada') == [])

print('\n== Leitor: a matéria completa (e volta para a simples se a API recusar) ==')


class Resp:
    def __init__(self, status=200, corpo=b'', tipo='', json_=None):
        self.status_code, self.content, self._json = status, corpo, json_
        self.headers = {'Content-Type': tipo, 'Content-Length': str(len(corpo))}
        self.text = corpo.decode('utf-8', 'ignore') if isinstance(corpo, bytes) else str(corpo)

    def json(self):
        if self._json is None:
            raise ValueError
        return self._json

    def iter_content(self, n):
        yield self.content


class ApiMateria:
    def __init__(self, recusa):
        self.recusa, self.consultas, self.imagens = recusa, [], []

    def post(self, url, json=None, headers=None, **kw):
        q = json['query']
        self.consultas.append(q)
        if 'publicadoPor' in q and self.recusa:
            return Resp(200, json_={'errors': [{'message': 'Cannot query field "publicadoPor".'}]})
        x = {'id': 1, 'titulo': 'Matéria zz', 'slug': json['variables']['slug'], 'conteudo': '<p>oi</p>'}
        if 'publicadoPor' in q:
            x.update(user={'nome': 'Equipe zz'}, tags=[{'descricao': 'Pós', 'slug': 'pos'}], hora_publicacao='09:10:00')
        return Resp(200, json_={'data': {'noticias': {'data': [x]}}})

    def get(self, url, headers=None, **kw):
        self.imagens.append((url, dict(headers or {})))
        if url.startswith(cv.API_PADRAO) and not (headers or {}).get('Authorization'):
            return Resp(401, b'{}', 'application/json')
        if 'outro-site' in url:
            return Resp(401, b'{}', 'application/json')
        return Resp(200, png(), 'image/png')


t('a consulta completa pede o que o portal mostra', all(c in cv.Q_MATERIA_COMPLETA for c in (
    'data_expiracao', 'hora_publicacao', 'informe_comercial', 'leitura_obrigatoria', 'prazo_leitura',
    'publicadoPor', 'tags', 'conteudo')))
t('e continua sendo a consulta da matéria', 'query Materia' in cv.Q_MATERIA_COMPLETA)
api = ApiMateria(recusa=False)
leitor = cv.Leitor('', 6, 'ES', 'zz', 'zz', http=api, espera=lambda s: None)
leitor.token, leitor.modulo = 'TOKEN-ZZ', 'revista'
m = leitor.materia('materia-zz')
t('com a API aceitando, vem quem publicou e as tags', m and m.get('user', {}).get('nome') == 'Equipe zz'
  and m.get('tags'))
api = ApiMateria(recusa=True)
leitor = cv.Leitor('', 6, 'ES', 'zz', 'zz', http=api, espera=lambda s: None)
leitor.token, leitor.modulo = 'TOKEN-ZZ', 'revista'
m = leitor.materia('materia-zz')
t('com a completa recusada, a matéria vem mesmo assim', m and m.get('conteudo') == '<p>oi</p>')
leitor.materia('outra-zz')
t('e a próxima já vai na simples', leitor.materia_completa is False and 'publicadoPor' not in api.consultas[-1]
  and sum('publicadoPor' in q for q in api.consultas) == 1)
dados = leitor.imagem(f'{cv.API_PADRAO}/storage/foto.png')
t('imagem do próprio portal que pede login vem com o token', dados and dados[:4] == b'\x89PNG'
  and any(h.get('Authorization') == 'Bearer TOKEN-ZZ' for _u, h in api.imagens))
api.imagens.clear()
t('imagem de outro site nunca recebe o token', leitor.imagem('https://outro-site.zz.invalid/a.png') is None
  and all('Authorization' not in h for _u, h in api.imagens))

print('\n== Robô: a matéria inteira (texto, imagens, anexos, datas) ==')
chefe = User.objects.create(username='zz_chefe', email='zz_chefe@zz.local', hierarchy='SUPERADMIN')
consultor = User.objects.create(username='zz_consultor', email='zz_consultor@zz.local', hierarchy='PADRAO')
vivo, trade = rc.robo(rc.VIVO), rc.robo(rc.TRADE)


class LeitorEspelho:
    url = cv.LOGIN_PADRAO

    def __init__(self):
        self.imagens, self.anexos = [], []

    def imagem(self, url):
        self.imagens.append(url)
        return None if 'quebrada' in url else png(cor=(len(self.imagens) * 40 % 255, 50, 90))

    def anexo(self, alvo):
        self.anexos.append(alvo)
        return pdf_com_texto('Regra do anexo zz')


MATERIA_HTML = ('<h2>Como fica</h2><p>Portabilidade <b>zz</b> no Pós.</p>'
                '<p><img src="https://cdn.zz.invalid/foto.png?token=SEG" alt="Tabela zz">'
                '<img src="https://cdn.zz.invalid/quebrada.png"></p>'
                '<p><a href="https://cdn.zz.invalid/arquivos/regra-ic1.pdf?token=SEG">Baixe a regra</a></p>')


def materia(conteudo=MATERIA_HTML, **kw):
    x = {'id': 7, 'titulo': 'IC1 zz - Portabilidade', 'slug': 'ic1-zz', 'resumo': '<p>Resumo zz</p>', 'vigente': '1',
         'vigencia': '01/12/2026 a 31/12/2026', 'data_publicacao': '2026-12-18', 'hora_publicacao': '14:35:00',
         'dataExpiracao': '2026-12-31 23:59:00', 'informe': 1, 'leitura_obrigatoria': 1,
         'prazo_leitura': '2026-12-24', 'user': {'nome': 'Equipe zz'},
         'tags': [{'descricao': 'Portabilidade', 'slug': 'portabilidade'}, {'descricao': 'Pós', 'slug': 'pos'}],
         'conteudo': conteudo, 'categoria': {'descricao': 'IC1 Serviços', 'slug': 'ic1-servicos'}}
    x.update(kw)
    return x


D = {'lista': {'titulo': 'IC1 zz - Portabilidade'}, 'cat': 'ic1-servicos', 'nome': 'IC1 Serviços',
     'chave': 'ic1-servicos/post/ic1-zz', 'assinatura_lista': 'zz'}
lz = LeitorEspelho()
d1 = rc._dados_vivo(lz, vivo, materia(), dict(D), 'ic1-zz', anterior={}, orcamento=rc.Orcamento())
x1 = d1['extra']
t('a matéria em HTML vem junto', '<h2>Como fica</h2>' in d1['html'] and '<b>zz</b>' in d1['html'], d1['html'][:200])
t('sem token no HTML guardado', 'SEG' not in d1['html'] and 'token' not in d1['html'])
t('a imagem do texto foi guardada', len(x1.get('midias') or {}) == 1
  and f'data-midia="{list(x1["midias"].values())[0]}"' in d1['html'], x1.get('midias'))
t('o endereço da imagem fica sem token', all('SEG' not in k for k in x1['midias']))
t('o arquivo da imagem está no armazenamento',
  default_storage.exists(f'{rc.PASTA_IMAGENS}{list(x1["midias"].values())[0]}.jpg'))
t('o anexo foi guardado', len(x1.get('arquivos') or []) == 1 and x1['arquivos'][0]['nome'] == 'regra-ic1.pdf'
  and x1['arquivos'][0]['tipo'] == 'pdf' and default_storage.exists(x1['arquivos'][0]['caminho']), x1.get('arquivos'))
t('e o link do anexo no texto aponta para a cópia', f'data-anexo="{x1["arquivos"][0]["sha"]}"' in d1['html'])
t('quem publicou, tags, hora, expira e leitura obrigatória',
  (x1.get('autor'), x1.get('tags'), x1.get('hora'), x1.get('expira_em'), x1.get('leitura_obrigatoria'),
   x1.get('prazo_leitura'), x1.get('informe_comercial'))
  == ('Equipe zz', ['Portabilidade', 'Pós'], '14:35', '2026-12-31', True, '2026-12-24', True),
  (x1.get('autor'), x1.get('tags'), x1.get('hora'), x1.get('expira_em')))
t('imagem que falhou deixa o espelho para completar depois', x1.get('espelho') != esp.VERSAO
  and list((x1.get('midias_falhas') or {}).values()) == [1], x1.get('midias_falhas'))
t('os dados novos não entram no texto (nem na assinatura)', 'Equipe zz' not in d1['conteudo']
  and 'Portabilidade, Pós' not in d1['conteudo'])
lz2 = LeitorEspelho()
d2 = rc._dados_vivo(lz2, vivo, materia(), dict(D), 'ic1-zz', anterior=x1, orcamento=rc.Orcamento())
t('na próxima leitura a imagem já guardada não é baixada de novo', lz2.imagens == ['https://cdn.zz.invalid/quebrada.png'],
  lz2.imagens)
t('a assinatura é a mesma', rc._assinatura(d1) == rc._assinatura(d2))
d3 = rc._dados_vivo(LeitorEspelho(), vivo, materia(), dict(D), 'ic1-zz', anterior=d2['extra'], orcamento=rc.Orcamento())
t('na 3ª falha a imagem é deixada de lado e o espelho fica completo', d3['extra'].get('espelho') == esp.VERSAO,
  d3['extra'].get('midias_falhas'))
l4 = LeitorEspelho()
d4 = rc._dados_vivo(l4, vivo, materia(), dict(D), 'ic1-zz', anterior=d3['extra'], orcamento=rc.Orcamento())
t('e não é tentada de novo', l4.imagens == [] and d4['extra'].get('espelho') == esp.VERSAO, l4.imagens)
l5 = LeitorEspelho()
d5 = rc._dados_vivo(l5, vivo, materia(), dict(D), 'ic1-zz', anterior={}, orcamento=rc.Orcamento(imagens=0))
t('sem orçamento de imagens na leitura, fica para a próxima', l5.imagens == [] and d5['extra'].get('espelho') != esp.VERSAO
  and 'data-midia' not in d5['html'])
l6 = LeitorEspelho()
d6 = rc._dados_vivo(l6, vivo, materia(MATERIA_HTML + '<p>Não é permitido o download deste material.</p>'), dict(D),
                    'ic1-zz', anterior={}, orcamento=rc.Orcamento())
t('o que pede para não baixar: sem HTML, imagens nem anexos', d6['so_metadados'] and d6['html'] == ''
  and l6.imagens == [] and l6.anexos == [] and not d6['extra'].get('midias') and not d6['extra'].get('arquivos'))
d7 = rc._dados_vivo(LeitorEspelho(), vivo, materia(dataExpiracao=None, user=None, tags=None, hora_publicacao=None),
                    dict(D), 'ic1-zz', anterior={}, orcamento=rc.Orcamento())
t('matéria sem os dados novos (consulta simples) também vale', d7['html'] and not d7['extra'].get('autor')
  and d7['extra'].get('tags') in (None, []))

print('\n== Fila: matéria sem espelho é relida antes ==')
corte = timezone.now() - timedelta(hours=20)
recente = timezone.now() - timedelta(hours=1)
velho = timezone.now() - timedelta(days=2)
base_item = dict(robo=vivo, titulo='Fila zz', secao='Fixa')
i_ok = ItemConteudo(chave='f/1', lido_em=recente, extra={'lista': 'L', 'espelho': esp.VERSAO}, **base_item)
i_sem = ItemConteudo(chave='f/2', lido_em=recente, extra={'lista': 'L'}, **base_item)
i_meta = ItemConteudo(chave='f/3', lido_em=recente, extra={'lista': 'L'}, so_metadados=True, **base_item)
i_velho = ItemConteudo(chave='f/4', lido_em=velho, extra={'lista': 'L', 'espelho': esp.VERSAO}, **base_item)
t('item novo vem primeiro', rc._prioridade_de_leitura(None, 'L', corte) == (0, 0))
t('lista mudou: logo depois', rc._prioridade_de_leitura(i_ok, 'OUTRA', corte) == (1, 0))
t('lido há pouco e com o espelho inteiro: não relê', rc._prioridade_de_leitura(i_ok, 'L', corte) is None)
t('lido há pouco mas sem o espelho: relê antes dos outros', rc._prioridade_de_leitura(i_sem, 'L', corte) == (2, 0))
t('o que pede para não baixar não precisa de espelho', rc._prioridade_de_leitura(i_meta, 'L', corte) is None)
t('lido há mais de um dia: relê pela ordem', rc._prioridade_de_leitura(i_velho, 'L', corte) == (2, velho.timestamp()))

print('\n== Registro: o espelho fica no item e não vira "Atualizado" ==')
v = type('V', (), {'novidades': 0, 'encerrados': 0, 'detalhe': ''})()
estado = rc.registrar(vivo, v, d1, False, HOJE)
item = ItemConteudo.objects.get(robo=vivo, chave=D['chave'])
t('o HTML é guardado no item', estado == 'novo' and '<h2>Como fica</h2>' in item.html)
t('com as imagens e anexos no extra', item.extra.get('midias') and item.extra.get('arquivos'))
estado = rc.registrar(vivo, v, d3, False, HOJE)
item.refresh_from_db()
t('completar o espelho não é mudança', estado == 'igual' and item.extra.get('espelho') == esp.VERSAO
  and not item.novidades.filter(tipo=Novidade.ATUALIZADO).exists(), estado)
d8 = dict(d3, conteudo=d3['conteudo'] + '\nLinha nova zz', sem_aviso=True)
estado = rc.registrar(vivo, v, d8, False, HOJE)
t('mudança marcada sem aviso (1ª leitura do arquivo) não vira novidade', estado == 'alterado'
  and not item.novidades.filter(tipo=Novidade.ATUALIZADO).exists())
d9 = dict(d3, conteudo=d3['conteudo'] + '\nOutra linha zz')
rc.registrar(vivo, v, d9, False, HOJE)
t('mudança de verdade continua virando "Atualizado"', item.novidades.filter(tipo=Novidade.ATUALIZADO).exists())

print('\n== Trade Marketing: tudo o que está valendo, com o arquivo ==')
PAGINA_TM = """<html><script>const SUPABASE_URL = "https://zzfalso.supabase.co";
const SUPABASE_ANON_KEY = "chave-publica-de-mentira";</script></html>"""
ST = 'https://zzfalso.supabase.co/storage/v1/object/public/materiais/'
MATERIAIS = [
    {'id': 21, 'title': 'Lâmina Loja Própria zz', 'territorio': 'Espírito Santo', 'category': 'Lâmina de ofertas',
     'channel': 'Loja Própria', 'fileurl': ST + 'lp.pdf', 'format': 'PDF', 'date': '18/12/2026'},
    {'id': 22, 'title': 'Treinamento PAP zz', 'territorio': 'Geral', 'category': 'Capacitação', 'channel': 'PAP',
     'fileurl': ST + 'pap.pptx', 'format': 'PPTX', 'date': '19/12/2026'},
    {'id': 23, 'title': 'Lâmina de ofertas 15/12 a 31/12', 'territorio': 'Espírito Santo',
     'category': 'Lâmina de ofertas', 'channel': 'Revenda', 'fileurl': ST + 'l23.pdf?token=t23', 'format': 'PDF',
     'date': '15/12/2026'},
    {'id': 24, 'title': 'Lâmina de ofertas 22/12 a 28/12', 'territorio': 'Espírito Santo',
     'category': 'Lâmina de ofertas', 'channel': 'Revenda', 'fileurl': ST + 'l24.pdf', 'format': 'PDF',
     'date': '20/12/2026'},
    {'id': 25, 'title': 'Arte vitrine zz', 'territorio': 'Geral', 'category': 'Manuais de VM', 'channel': 'Todos os Canais',
     'fileurl': ST + 'arte.png', 'format': 'PNG', 'date': '17/12/2026'},
    {'id': 26, 'title': 'Pacote de artes zz', 'territorio': 'Geral', 'category': 'Enxoval', 'channel': 'Revenda',
     'fileurl': ST + 'artes.zip', 'format': 'ZIP', 'date': '16/12/2026'},
    {'id': 27, 'title': 'Campanha Novembro/2026', 'territorio': 'Geral', 'category': 'Outros', 'channel': '',
     'fileurl': ST + 'nov.pdf', 'format': 'PDF', 'date': '01/11/2026'},
    {'id': 28, 'title': 'Manual antigo zz', 'territorio': 'Geral', 'category': 'Manuais', 'channel': 'Revenda',
     'fileurl': ST + 'm28.pdf', 'format': 'PDF', 'date': '01/10/2026'},
    {'id': 29, 'title': 'Manual antigo zz', 'territorio': 'Geral', 'category': 'Manuais', 'channel': 'Revenda',
     'fileurl': ST + 'm29.pdf', 'format': 'PDF', 'date': '01/12/2026'},
]
ARQUIVOS = {'lp.pdf': pdf_com_texto('Ofertas da Loja Propria zz'), 'pap.pptx': pptx('Abordagem PAP zz no slide'),
            'l23.pdf': pdf_com_texto('Lamina 23 zz'), 'l24.pdf': pdf_com_texto('Lamina 24 zz'), 'arte.png': png(600, 400),
            'artes.zip': zip_de_artes(), 'nov.pdf': pdf_com_texto('Novembro zz'), 'm28.pdf': pdf_com_texto('Manual 28'),
            'm29.pdf': pdf_com_texto('Manual 29')}


class PortalTM:
    def __init__(self):
        self.baixados = []

    def get(self, url, params=None, headers=None, timeout=None, **kw):
        if url.rstrip('/') == 'https://trademarketing-leste.vercel.app':
            return Resp(200, PAGINA_TM.encode(), 'text/html')
        if url == 'https://zzfalso.supabase.co/rest/v1/materials':
            return Resp(200, b'[]', 'application/json', json_=[dict(m) for m in MATERIAIS])
        if url == 'https://zzfalso.supabase.co/rest/v1/settings':
            return Resp(200, b'[]', 'application/json', json_=[])
        if url.startswith(ST):
            nome = url[len(ST):].split('?')[0]
            self.baixados.append(nome)
            return Resp(200, ARQUIVOS[nome], 'application/octet-stream')
        return Resp(404, b'nada')


ptm = PortalTM()
with mock.patch.object(rc, '_http', return_value=ptm), mock.patch.object(rc, 'MAX_ARQUIVOS_TRADE', 3):
    vt = rc.varrer(RoboConteudo.TRADE_MARKETING, hoje=HOJE)
t('a leitura termina', vt and vt.situacao == 'OK', vt and vt.detalhe)
mats = {i.chave: i for i in ItemConteudo.objects.filter(robo=trade)}
t('todos os canais entram (Loja Própria e PAP também)', 'material/21' in mats and 'material/22' in mats, sorted(mats))
t('com limite de arquivos, a 1ª leitura baixa só uma parte', len(ptm.baixados) == 3, ptm.baixados)
t('o vencido não é baixado', 'nov.pdf' not in ptm.baixados)
primeira = list(ptm.baixados)
ptm.baixados.clear()
with mock.patch.object(rc, '_http', return_value=ptm), mock.patch.object(rc, 'MAX_ARQUIVOS_TRADE', 3):
    rc.varrer(RoboConteudo.TRADE_MARKETING, hoje=HOJE)
t('a 2ª leitura continua de onde parou, sem repetir', len(ptm.baixados) == 3 and not set(ptm.baixados) & set(primeira),
  ptm.baixados)
ptm.baixados.clear()
with mock.patch.object(rc, '_http', return_value=ptm):
    rc.varrer(RoboConteudo.TRADE_MARKETING, hoje=HOJE)
t('a 3ª leitura (sem limite apertado) completa', ptm.baixados == ['m29.pdf'] or len(ptm.baixados) == 1, ptm.baixados)
ptm.baixados.clear()
with mock.patch.object(rc, '_http', return_value=ptm):
    rc.varrer(RoboConteudo.TRADE_MARKETING, hoje=HOJE)
t('e quem já tem o arquivo não é baixado de novo', ptm.baixados == [], ptm.baixados)
mats = {i.chave: i for i in ItemConteudo.objects.filter(robo=trade)}
t('no fim todos os que valem têm o arquivo guardado',
  all((mats[f'material/{n}'].extra.get('arquivo') or {}).get('caminho') for n in (21, 22, 23, 24, 25, 26, 29)),
  {k: bool((i.extra or {}).get('arquivo')) for k, i in mats.items()})
t('o substituído e o vencido não são baixados', not mats['material/28'].extra.get('arquivo')
  and not mats['material/27'].extra.get('arquivo'))
t('o nome do arquivo vem do título', (mats['material/22'].extra.get('arquivo') or {}).get('nome') == 'Treinamento PAP zz.pptx',
  (mats['material/22'].extra.get('arquivo') or {}).get('nome'))
t('a lâmina de 15/12 a 31/12 ainda vale: não é substituída pela de 22/12',
  not mats['material/23'].substituido and not mats['material/24'].substituido
  and mats['material/23'].vigente is not False)
t('versão velha sem data de vigência continua substituída', mats['material/28'].substituido
  and not mats['material/29'].substituido)
t('o texto do PowerPoint entra no conteúdo', 'Abordagem PAP zz no slide' in mats['material/22'].conteudo,
  mats['material/22'].conteudo[-200:])
t('o texto do PDF também', 'Ofertas da Loja Propria zz' in mats['material/21'].conteudo)
a25 = mats['material/25'].extra.get('arquivo') or {}
t('a imagem do material é guardada como arquivo e vira capa', a25.get('tipo') == 'imagem'
  and mats['material/25'].extra.get('imagem'))
x26 = mats['material/26'].extra
t('o ZIP mostra a lista e as imagens de dentro', x26.get('zip') == ['artes/vitrine-1.png', 'artes/vitrine-2.png',
                                                                     'artes/leia-me.txt']
  and len(x26.get('galeria') or []) == 2, (x26.get('zip'), x26.get('galeria')))
t('o arquivo guardado não tem token no endereço de origem', 'token' not in (mats['material/23'].extra.get('arquivo') or {})
  .get('origem', 'token'))
t('ler o arquivo pela 1ª vez não vira "Atualizado"',
  not Novidade.objects.filter(item__robo=trade, tipo=Novidade.ATUALIZADO).exists(),
  list(Novidade.objects.filter(item__robo=trade, tipo=Novidade.ATUALIZADO).values_list('titulo', flat=True)))

# ---------------------------------------------------------------------------
print('\n== Tela: Novidades lista todos os conteúdos que valem ==')
agora = timezone.now()
capa = rc.guardar_imagem(png(cor=(1, 2, 3)))
foto = rc.guardar_imagem(png(cor=(9, 8, 7)))
SHA_FOTO = foto.rsplit('/', 1)[1][:-4]
SHA_FATOR = rc.guardar_imagem(png(cor=(5, 5, 5))).rsplit('/', 1)[1][:-4]
anexo = esp.guardar_arquivo(pdf_com_texto('Regra zz tela'), 'regra.pdf')
n_ch = 0


hoje = timezone.localdate()


def item_vivo(titulo, secao='IC1 Serviços', dias=1, **kw):
    global n_ch
    n_ch += 1
    kw.setdefault('conteudo', f'{titulo}\nConteúdos Vivo · {secao}\n\nCorpo de {titulo}.')
    kw.setdefault('publicado_em', hoje - timedelta(days=dias))
    return ItemConteudo.objects.create(robo=kw.pop('robo', vivo), chave=f'tela/post/zz-{n_ch}', titulo=titulo,
                                       secao=secao, resumo=kw.pop('resumo', f'Resumo de {titulo}.'),
                                       link=f'https://www.conteudosvivo.com.br/_sys/portal/#/tela/post/zz-{n_ch}',
                                       primeira_vez_em=agora - timedelta(days=dias), **kw)


ItemConteudo.objects.filter(robo__in=[vivo, trade]).delete()
iv = item_vivo('IC1 zz tela', publicado_em=date(2026, 12, 18), html=(
    f'<h2>Regra zz</h2><p>Texto do espelho zz <img data-midia="{SHA_FOTO}" alt="Foto zz"></p>'
    f'<p><a href="#" data-anexo="{anexo["sha"]}">Regra em PDF</a></p><p><img data-midia="{"f" * 40}"></p>'),
    conteudo='IC1 zz tela\nConteúdos Vivo · IC1 Serviços\n\nTexto do corpo zz palavra-unica.',
    vigencia_texto='01/12/2026 a 31/12/2026', vigencia_inicio=date(2026, 12, 1), vigencia_fim=date(2026, 12, 31),
    extra={'midias': {'https://cdn.zz.invalid/foto.png': SHA_FOTO}, 'arquivos': [dict(anexo, origem='x')],
           'autor': 'Equipe zz', 'tags': ['Portabilidade'], 'expira_em': '2026-12-31', 'hora': '14:35',
           'leitura_obrigatoria': True, 'prazo_leitura': '2026-12-24', 'imagem': capa, 'espelho': esp.VERSAO})
sem_nov = item_vivo('Aparelho zz sem novidade', secao='Aparelhos', dias=0)   # o mais recente
restrito = item_vivo('Fator zz da revenda', secao='IC6 Bonificações e Campanhas', restrito=True,
                     extra={'imagem': capa, 'midias': {'u': SHA_FOTO}})
fator = item_vivo('Ofertas zz fixa', secao='Fixa', html=(
    f'<p>Frase permitida zz.</p><p>O fator da loja é 1,2. <img data-midia="{SHA_FATOR}" alt=""></p>'
    f'<p><img data-midia="{SHA_FOTO}" alt="ok"></p><p><a href="#" data-anexo="{anexo["sha"]}">PDF zz</a></p>'),
    conteudo='Ofertas zz fixa\nConteúdos Vivo · Fixa\n\nFrase permitida zz.\nO fator da loja é 1,2.',
    extra={'midias': {'a': SHA_FOTO, 'b': SHA_FATOR}, 'arquivos': [dict(anexo, origem='x')]})
fator_txt = item_vivo('Regra zz sem html', secao='Fixa',
                      conteudo='Regra zz sem html\nConteúdos Vivo · Fixa\n\nLinha boa zz.\nO fator da loja é 3.')
so_meta = item_vivo('Material zz sem download', secao='Processos', so_metadados=True,
                    conteudo='Material zz sem download\n\nCorpo secreto zz.')
encerrado = item_vivo('Campanha zz encerrada', secao='Ofertas Vigentes', vigente=False, dias=20)
futuro = item_vivo('Oferta zz de janeiro', secao='Ofertas Vigentes', vigencia_inicio=hoje + timedelta(days=3),
                   vigencia_fim=hoje + timedelta(days=30))
subst = item_vivo('Lâmina zz velha', secao='Lâmina de ofertas', robo=trade, substituido=True)
pdf_tm = esp.guardar_arquivo(pdf_com_texto('Lamina tela zz'), 'lamina.pdf')
t_pdf = item_vivo('Lâmina zz da semana', secao='Lâmina de ofertas', robo=trade,
                  conteudo='Lâmina zz da semana\n### Texto do arquivo\nLamina tela zz',
                  extra={'arquivo': dict(pdf_tm, origem=ST + 'lamina.pdf'), 'canal': 'Revenda'})
png_tm = esp.guardar_arquivo(png(600, 400), 'arte.png')
t_png = item_vivo('Arte zz da vitrine', secao='Manuais de VM', robo=trade,
                  extra={'arquivo': dict(png_tm, origem=ST + 'arte.png')})
zip_tm = esp.guardar_arquivo(zip_de_artes(), 'artes.zip')
t_zip = item_vivo('Pacote zz de artes', secao='Enxoval', robo=trade,
                  extra={'arquivo': dict(zip_tm, origem=ST + 'artes.zip'), 'zip': ['artes/vitrine-1.png', 'leia-me.txt'],
                         'galeria': [SHA_FOTO]})
nov = Novidade.objects.create(item=iv, tipo=Novidade.ATUALIZADO, titulo=iv.titulo, secao=iv.secao, resumo=iv.resumo,
                              o_que_mudou='Entrou:\n• prazo novo zz', publicada_em=agora - timedelta(hours=2))

cc, cv_ = Client(), Client()
cc.force_login(chefe)
cv_.force_login(consultor)


def pagina(cliente, url):
    limpar_caches()
    r = cliente.get(url)
    return r.status_code, r.content.decode() if r.status_code == 200 else ''


def url_item(i):
    return f'/assistente/novidades/conteudo/{i.pk}/'


st, html = pagina(cv_, '/assistente/novidades/?ver=todas')
t('a lista abre', st == 200)
# desde 21/12/2026 (pedido do Trade Marketing Leste em página separada) Novidades é só o Conteúdos Vivo
visiveis = ('IC1 zz tela', 'Aparelho zz sem novidade', 'Ofertas zz fixa', 'Oferta zz de janeiro',
            'Material zz sem download')
t('todos os conteúdos que valem aparecem (até os sem novidade)', all(x in html for x in visiveis),
  [x for x in visiveis if x not in html])
st_t, html_t = pagina(cv_, '/assistente/novidades/trade-marketing/')
do_trade = ('Lâmina zz da semana', 'Arte zz da vitrine', 'Pacote zz de artes')
t('os do Trade estão na página do Trade Marketing Leste', all(x in html_t for x in do_trade)
  and not any(x in html for x in do_trade), [x for x in do_trade if x not in html_t])
t('o restrito, o encerrado e o substituído não', 'Fator zz da revenda' not in html
  and 'Campanha zz encerrada' not in html and 'Lâmina zz velha' not in html)
t('cada cartão abre a página do conteúdo', url_item(sem_nov) in html and url_item(t_zip) in html_t)
t('o atualizado leva o selo', re.search(r'IC1 zz tela.{0,900}?Atualizado|Atualizado.{0,900}?IC1 zz tela', html, re.S)
  is not None)
t('o que começa depois leva o selo de futuro', re.search(r'Oferta zz de janeiro.{0,900}?nv-futuro|nv-futuro.{0,900}?'
                                                          r'Oferta zz de janeiro', html, re.S) is not None)
st, html = pagina(cv_, '/assistente/novidades/')
t('a página inicial também mostra o que não é novidade', 'Aparelho zz sem novidade' in html)
secoes = html[html.find('id="nvSecoes"'):html.find('<!-- /nvSecoes -->')]
t('os atalhos contam os conteúdos', re.search(r'Aparelhos.{0,200}?>1<', secoes, re.S) is not None
  and 'IC6' not in secoes)
st, html = pagina(cv_, '/assistente/novidades/?q=palavra-unica')
t('a busca acha pelo texto inteiro', 'IC1 zz tela' in html and 'Aparelho zz sem novidade' not in html)
st, html = pagina(cv_, '/assistente/novidades/?tipo=ENCERRADO')
t('"Encerrado" lista os que terminaram', 'Campanha zz encerrada' in html and 'Aparelho zz sem novidade' not in html)
st, html = pagina(cv_, '/assistente/novidades/?tipo=FUTURO')
t('"Futuro" lista os que começam depois', 'Oferta zz de janeiro' in html and 'IC1 zz tela' not in html)
st, html = pagina(cv_, '/assistente/novidades/?tipo=ATUALIZADO')
t('"Atualizado" lista os que mudaram', 'IC1 zz tela' in html and 'Aparelho zz sem novidade' not in html)
r_ = cv_.get('/assistente/novidades/?fonte=TRADE_MARKETING')
t('o filtro antigo do Trade leva à página do Trade', r_.status_code == 302
  and r_['Location'].startswith('/assistente/novidades/trade-marketing/'))

print('\n== Tela: a página do conteúdo traz tudo ==')
st, html = pagina(cv_, url_item(iv))
t('abre', st == 200)
t('sem comentário do Django vazando', '{#' not in html and '#}' not in html)
t('com a capa', f'{url_item(iv)}capa/' in html)
t('com o texto inteiro em HTML', '<h2>Regra zz</h2>' in html and 'Texto do espelho zz' in html)
t('a imagem do texto vem da cópia do portal', f'src="{url_item(iv)}midia/{SHA_FOTO}/"' in html)
t('imagem que não é do conteúdo sai', 'f' * 40 not in html)
t('o anexo aponta para a cópia', f'{url_item(iv)}arquivo/{anexo["sha"]}/' in html)
t('e aparece na lista de anexos com o leitor de PDF', 'regra.pdf' in html and 'data-com-pdf' in html)
t('publicado em, às e por quem', '18/12/2026' in html and '14:35' in html and 'Equipe zz' in html)
t('vigência e expira em', '01/12/2026' in html and '31/12/2026' in html and 'Expira' in html)
t('leitura obrigatória com o prazo', 'Leitura obrigatória' in html and '24/12/2026' in html)
t('as tags', 'Portabilidade' in html)
t('o que mudou (novidade recente)', 'prazo novo zz' in html)
t('o link da fonte continua, mas não é preciso', 'Conteúdos Vivo' in html and iv.link in html)
r = cv_.get(f'{url_item(iv)}midia/{SHA_FOTO}/')
t('a imagem do texto é entregue', r.status_code == 200 and r['Content-Type'] == 'image/jpeg')
t('imagem que não é do conteúdo: 404', cv_.get(f'{url_item(iv)}midia/{"f" * 40}/').status_code == 404)
t('endereço inválido: 404', cv_.get(f'{url_item(iv)}midia/zz/').status_code == 404)
r = cv_.get(f'{url_item(iv)}arquivo/{anexo["sha"]}/')
t('o anexo é baixado com o nome', r.status_code == 200 and 'attachment' in r['Content-Disposition']
  and 'regra.pdf' in r['Content-Disposition'])
r = cv_.get(f'{url_item(iv)}arquivo/{anexo["sha"]}/?ver=1')
t('e abre na tela com ?ver=1', r.status_code == 200 and 'inline' in r['Content-Disposition']
  and r['Content-Type'] == 'application/pdf')
t('arquivo que não é do conteúdo: 404', cv_.get(f'{url_item(iv)}arquivo/{pdf_tm["sha"]}/').status_code == 404)
t('a capa é entregue', cv_.get(f'{url_item(iv)}capa/').status_code == 200)
t('o restrito: 404 para o consultor', pagina(cv_, url_item(restrito))[0] == 404
  and cv_.get(f'{url_item(restrito)}capa/').status_code == 404
  and cv_.get(f'{url_item(restrito)}midia/{SHA_FOTO}/').status_code == 404)
t('e abre para o SUPERADMIN', pagina(cc, url_item(restrito))[0] == 200)
st, html = pagina(cv_, url_item(fator))
t('para o consultor, sai só o parágrafo que fala de fator', 'Frase permitida zz' in html
  and 'O fator da loja' not in html)
t('o resto da matéria continua com as imagens', f'{url_item(fator)}midia/{SHA_FOTO}/' in html
  and SHA_FATOR not in html)
t('a imagem de fora do parágrafo abre; a de dentro, não', cv_.get(f'{url_item(fator)}midia/{SHA_FOTO}/').status_code == 200
  and cv_.get(f'{url_item(fator)}midia/{SHA_FATOR}/').status_code == 404)
t('os anexos desse conteúdo (que não dá para filtrar) ficam só com o SUPERADMIN',
  f'{url_item(fator)}arquivo/' not in html and cv_.get(f'{url_item(fator)}arquivo/{anexo["sha"]}/').status_code == 404)
st, html = pagina(cc, url_item(fator))
t('o SUPERADMIN vê inteiro, com os anexos', 'O fator da loja' in html and f'{url_item(fator)}arquivo/' in html
  and cc.get(f'{url_item(fator)}midia/{SHA_FATOR}/').status_code == 200)
st, html = pagina(cv_, url_item(fator_txt))
t('conteúdo ainda sem HTML que fala de fator: o texto sem a frase', 'Linha boa zz' in html
  and 'fator da loja é 3' not in html)
st, html = pagina(cv_, url_item(so_meta))
t('o que pede para não baixar: só o resumo e o aviso', 'pede para não baixar' in html and 'Corpo secreto zz' not in html)
st, html = pagina(cv_, url_item(sem_nov))
t('conteúdo ainda sem HTML mostra o texto inteiro', 'Corpo de Aparelho zz sem novidade.' in html)
st, html = pagina(cv_, url_item(t_pdf))
t('Trade: o PDF aparece na tela pelo leitor', f'data-com-pdf="{url_item(t_pdf)}arquivo/{pdf_tm["sha"]}/?ver=1"' in html
  and 'pdf.min.js' in html, re.findall(r'data-com-pdf="[^"]*"', html))
t('com o botão de baixar', f'{url_item(t_pdf)}arquivo/{pdf_tm["sha"]}/"' in html)
t('sem o texto tirado do PDF (desde 21/12/2026: o PDF abre na página)', 'Lamina tela zz' not in html)
st, html = pagina(cv_, url_item(t_png))
t('Trade: a imagem aparece inteira', f'<img src="{url_item(t_png)}arquivo/{png_tm["sha"]}/?ver=1"' in html)
st, html = pagina(cv_, url_item(t_zip))
t('Trade: o ZIP mostra o que tem dentro e as imagens', 'artes/vitrine-1.png' in html and 'leia-me.txt' in html
  and f'{url_item(t_zip)}midia/{SHA_FOTO}/' in html)
r = cv_.get(f'{url_item(t_zip)}arquivo/{zip_tm["sha"]}/')
t('e baixa o ZIP', r.status_code == 200 and 'artes.zip' in r['Content-Disposition'])
st, html = pagina(cv_, f'/assistente/novidades/{nov.pk}/')
t('a novidade também mostra o conteúdo inteiro', st == 200 and '<h2>Regra zz</h2>' in html
  and f'{url_item(iv)}midia/{SHA_FOTO}/' in html and 'prazo novo zz' in html)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
