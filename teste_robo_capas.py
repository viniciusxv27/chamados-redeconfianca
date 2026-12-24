"""Robô do Conteúdos Vivo e do Trade Marketing: as imagens de capa ("puxar as imagens", 21/12/2026).

O que vale:
* a lista do Conteúdos Vivo pede a capa (``imagem(resolucao: ...)``, o mesmo campo que o portal usa no ``<img>``); se a
  API recusar a consulta com imagem, a lista é lida de novo sem ela e a leitura segue;
* a capa é baixada sem o token, reduzida para JPEG e guardada no armazenamento do portal pelo conteúdo; o endereço da
  fonte fica sem token; só baixa de novo se ele mudar; três falhas no mesmo endereço = desiste até mudar;
* reler a matéria não apaga a capa; no Trade Marketing a capa é o arquivo (imagem) ou a 1ª página (PDF);
* /assistente/novidades/<pk>/imagem/ entrega a capa a quem pode ver a novidade (a restrita, só ao SUPERADMIN), e o
  blog mostra a foto no lugar da capa desenhada.

Banco descartável (sqlite), armazenamento em pasta temporária e portal FALSO: nada sai para a internet.
"""
import io
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-capas-'))
(PASTA / 'zz_capas_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-capas'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-capas-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_capas_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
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

from assistente import conteudos_vivo as cv, robo_conteudos as rc  # noqa: E402
from assistente.models import ItemConteudo, Novidade  # noqa: E402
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


def png(largura=330, altura=186, cor=(120, 20, 160), modo='RGB'):
    b = io.BytesIO()
    Image.new(modo, (largura, altura), cor if modo == 'RGB' else cor + (180,)).save(b, 'PNG')
    return b.getvalue()


def pdf_de_uma_pagina():
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument.new()
    pagina = doc.new_page(595, 842)
    b = io.BytesIO()
    doc.save(b)
    pagina.close()
    doc.close()
    return b.getvalue()


class Resp:
    def __init__(self, status=200, corpo=b'', tipo='', json_=None):
        self.status_code, self.content, self._json = status, corpo, json_
        self.headers = {'Content-Type': tipo, 'Content-Length': str(len(corpo))}

    def json(self):
        if self._json is None:
            raise ValueError
        return self._json


print('\n== Leitor: a lista pede a capa e volta sem ela se a API recusar ==')
t('a lista com imagem usa o campo do portal', 'imagem(resolucao: "330x186")' in cv.Q_LISTA_IMAGEM
  and 'md: imagem(resolucao: "660x371")' in cv.Q_LISTA_IMAGEM)
t('a lista sem imagem continua a mesma de antes', 'imagem' not in cv.Q_LISTA)


class ApiFalsa:
    def __init__(self, recusa_imagem):
        self.recusa_imagem, self.consultas, self.cabecalhos = recusa_imagem, [], []

    def post(self, url, json=None, headers=None, **kw):
        q = json['query']
        self.consultas.append(q)
        if 'imagem(' in q and self.recusa_imagem:
            return Resp(200, json_={'errors': [{'message': 'Cannot query field "imagem" on type "Noticia".'}]})
        x = {'id': 1, 'titulo': 'Matéria zz', 'slug': 'materia-zz', 'resumo': '', 'categoria': {'slug': 'movel'}}
        if 'imagem(' in q:
            x.update(sm='https://cdn.zz.invalid/sm.jpg', md='https://cdn.zz.invalid/md.jpg?token=SEGREDO')
        return Resp(200, json_={'data': {'noticias': {'total': 1, 'per_page': 50, 'data': [x]}}})

    def get(self, url, headers=None, **kw):
        self.cabecalhos.append((url, dict(headers or {})))
        if 'html' in url:
            return Resp(200, b'<html></html>', 'text/html')
        if 'grande' in url:
            return Resp(200, b'x' * (cv.MAX_IMAGEM + 1), 'image/jpeg')
        return Resp(200, png(), 'image/png')


api = ApiFalsa(recusa_imagem=True)
leitor = cv.Leitor('', 6, 'ES', 'zz', 'zz', http=api, espera=lambda s: None)
leitor.token, leitor.modulo = 'TOKEN-ZZ', 'revista'
lista = leitor.listar('movel')
t('com a imagem recusada, a lista vem mesmo assim', [x['slug'] for x in lista] == ['materia-zz'])
t('e a próxima consulta já vai sem imagem', leitor.com_imagem is False and 'imagem(' not in api.consultas[-1])
leitor.listar('fixa')
t('sem tentar a imagem de novo na mesma leitura', sum('imagem(' in q for q in api.consultas) == 1)

api = ApiFalsa(recusa_imagem=False)
leitor = cv.Leitor('', 6, 'ES', 'zz', 'zz', http=api, espera=lambda s: None)
leitor.token, leitor.modulo = 'TOKEN-ZZ', 'revista'
lista = leitor.listar('movel')
t('quando a API aceita, a matéria vem com as capas', lista[0].get('md', '').startswith('https://cdn.zz.invalid/md.jpg'))
t('o endereço preferido é o maior (md)', cv.endereco_da_imagem(lista[0]).startswith('https://cdn.zz.invalid/md.jpg'))
t('sem capa = vazio', cv.endereco_da_imagem({'sm': '', 'md': None}) == '' and cv.endereco_da_imagem('data:image/png;x') == '')
t('endereço sem protocolo vira https', cv.endereco_da_imagem('//cdn.zz.invalid/a.jpg') == 'https://cdn.zz.invalid/a.jpg')
t('endereço relativo vira o do portal', cv.endereco_da_imagem('/storage/a.jpg').startswith('https://www.conteudosvivo.com.br/storage/a.jpg'))
dados = leitor.imagem('https://cdn.zz.invalid/md.jpg?token=SEGREDO')
t('baixa a capa', dados and dados[:8] == b'\x89PNG\r\n\x1a\n')
t('sem mandar o token da sessão para o endereço da imagem', all('Authorization' not in h for _u, h in api.cabecalhos))
t('página que não é imagem não vale', leitor.imagem('https://cdn.zz.invalid/html') is None)
t('imagem grande demais não vale', leitor.imagem('https://cdn.zz.invalid/grande.jpg') is None)

print('\n== Guardar a capa ==')
c1 = rc.guardar_imagem(png())
t('guarda como JPEG na pasta das capas', bool(c1) and c1.startswith(rc.PASTA_IMAGENS) and c1.endswith('.jpg'), c1)
t('o arquivo está no armazenamento', bool(c1) and default_storage.exists(c1)
  and Image.open(default_storage.open(c1)).format == 'JPEG')
t('a mesma imagem não sobe duas vezes', rc.guardar_imagem(png()) == c1)
t('imagem com transparência também vale', bool(rc.guardar_imagem(png(modo='RGBA'))))
t('pixel de rastreio não vira capa', rc.guardar_imagem(png(1, 1)) is None)
t('arquivo que não é imagem não vira capa', rc.guardar_imagem(b'<html>nada</html>') is None)
grande = rc.guardar_imagem(png(3000, 1500))
t('imagem enorme é reduzida', bool(grande) and Image.open(default_storage.open(grande)).width == 1000)
pagina = rc.primeira_pagina_do_pdf(pdf_de_uma_pagina())
t('a 1ª página do PDF vira imagem', pagina is not None and pagina.width > 300)
t('o que não é PDF não vira página', rc.primeira_pagina_do_pdf(b'nada') is None)

print('\n== Conteúdos Vivo: capa de cada matéria listada ==')
chefe = User.objects.create(username='zz_chefe', email='zz_chefe@zz.local', hierarchy='SUPERADMIN')
consultor = User.objects.create(username='zz_consultor', email='zz_consultor@zz.local', hierarchy='PADRAO')
vivo, trade = rc.robo(rc.VIVO), rc.robo(rc.TRADE)


class Varredura:
    def __init__(self):
        self.detalhe, self.novidades, self.encerrados, self.por_secao = '', 0, 0, {}
        self.pk = self.robo_id = self.lidos = self.novos = self.alterados = 0


class LeitorFalso:
    def __init__(self):
        self.pedidos, self.falhar = [], False

    def imagem(self, url):
        self.pedidos.append(url)
        return None if self.falhar else png(cor=(10, 200, 30))


item = ItemConteudo.objects.create(robo=vivo, chave='movel/post/materia-zz', titulo='Matéria zz', secao='Móvel',
                                   extra={'anexos': [], 'lista': 'abc'})
listados = {'materia-zz': {'chave': item.chave, 'lista': {'md': 'https://cdn.zz.invalid/md.jpg?token=SEGREDO'}}}
lf, v = LeitorFalso(), Varredura()
t('baixa a capa da matéria nova', rc._puxar_imagens_vivo(lf, vivo, v, listados) == 1 and len(lf.pedidos) == 1)
item.refresh_from_db()
t('guarda o caminho e a origem sem o token', item.extra.get('imagem', '').startswith(rc.PASTA_IMAGENS)
  and item.extra.get('imagem_origem') == 'https://cdn.zz.invalid/md.jpg' and 'SEGREDO' not in str(item.extra))
t('e avisa na varredura', 'imagem(ns) de capa' in v.detalhe)
listados['materia-zz']['lista']['md'] = 'https://cdn.zz.invalid/md.jpg?token=OUTRO'
rc._puxar_imagens_vivo(lf, vivo, Varredura(), listados)
t('token novo no mesmo endereço não baixa de novo', len(lf.pedidos) == 1)
dados_item = {'chave': item.chave, 'titulo': 'Matéria zz', 'secao': 'Móvel', 'categoria': 'Móvel', 'link': '',
              'resumo': '', 'conteudo': 'texto novo', 'extra': {'anexos': [], 'lista': 'def'}, 'vigente': True,
              'vigencia_texto': '', 'vigencia_inicio': None, 'vigencia_fim': None, 'publicado_em': None,
              'substituido': False, 'so_metadados': False}
rc.registrar(vivo, Varredura(), dados_item, False, timezone.localdate())
item.refresh_from_db()
t('reler a matéria não apaga a capa', item.extra.get('imagem', '').startswith(rc.PASTA_IMAGENS)
  and item.extra.get('lista') == 'def', item.extra)
antiga = item.extra['imagem']
listados['materia-zz']['lista']['md'] = 'https://cdn.zz.invalid/nova.jpg'
lf.falhar = True
for _ in range(4):
    rc._puxar_imagens_vivo(lf, vivo, Varredura(), listados)
item.refresh_from_db()
t('capa nova que não baixa: tenta 3 vezes e desiste', len(lf.pedidos) == 4, len(lf.pedidos))
t('e a capa antiga continua até a nova vir', item.extra.get('imagem') == antiga)
lf.falhar = False
listados['materia-zz']['lista']['md'] = 'https://cdn.zz.invalid/outra.jpg'
rc._puxar_imagens_vivo(lf, vivo, Varredura(), listados)
item.refresh_from_db()
t('endereço novo tenta de novo e troca a capa', item.extra.get('imagem_origem') == 'https://cdn.zz.invalid/outra.jpg'
  and 'imagem_falhas' not in item.extra)
sem = ItemConteudo.objects.create(robo=vivo, chave='movel/post/sem-capa', titulo='Sem capa zz', extra={})
rc._puxar_imagens_vivo(lf, vivo, Varredura(), {'sem-capa': {'chave': sem.chave, 'lista': {'sm': ''}}})
sem.refresh_from_db()
t('matéria sem capa no portal fica sem', 'imagem' not in sem.extra and 'imagem_falhou' not in sem.extra)

print('\n== Trade Marketing: o arquivo (imagem) ou a 1ª página (PDF) ==')


class TradeFalso:
    def __init__(self):
        self.pedidos = []

    def get(self, url, **kw):
        self.pedidos.append(url)
        if '.png' in url:
            return Resp(200, png(800, 600), 'image/png')
        if '.pdf' in url:
            return Resp(200, pdf_de_uma_pagina(), 'application/pdf')
        return Resp(404)


m_png = {'id': 31, 'title': 'Lâmina zz', 'format': 'PNG', 'fileurl': 'https://zz.supabase.invalid/l.png'}
m_pdf = {'id': 32, 'title': 'Book zz', 'format': 'PDF', 'fileurl': 'https://zz.supabase.invalid/b.pdf?token=t'}
m_velho = {'id': 33, 'title': 'Lâmina zz antiga', 'format': 'PNG', 'fileurl': 'https://zz.supabase.invalid/v.png'}
for m in (m_png, m_pdf, m_velho):
    ItemConteudo.objects.create(robo=trade, chave=f'material/{m["id"]}', titulo=m['title'], secao='Lâmina de ofertas')
tf = TradeFalso()
novas = rc._puxar_capas_trade(trade, Varredura(), tf, [m_png, m_pdf, m_velho], {'31': True, '32': True, '33': False,
                                                                                 31: True, 32: True, 33: False})
t('as duas capas atuais vêm (imagem e PDF)', novas == 2, novas)
t('o material substituído não baixa', not any('v.png' in u for u in tf.pedidos))
t('o PDF vira a capa', ItemConteudo.objects.get(chave='material/32').extra.get('imagem', '').startswith(rc.PASTA_IMAGENS))
rc._puxar_capas_trade(trade, Varredura(), tf, [m_png, m_pdf], {31: True, 32: True, '31': True, '32': True})
t('na leitura seguinte não baixa de novo', len(tf.pedidos) == 2, tf.pedidos)

print('\n== A capa na tela ==')
agora = timezone.now()
n_foto = Novidade.objects.create(item=item, tipo=Novidade.NOVO, titulo='Matéria zz', secao='Móvel', publicada_em=agora)
n_sem = Novidade.objects.create(item=sem, tipo=Novidade.NOVO, titulo='Sem capa zz', secao='Móvel', publicada_em=agora)
secreto = ItemConteudo.objects.create(robo=vivo, chave='ic6/post/zz', titulo='Fator zz', restrito=True,
                                      extra={'imagem': item.extra['imagem']})
n_restrita = Novidade.objects.create(item=secreto, tipo=Novidade.NOVO, titulo='Fator zz', secao='IC6', restrita=True,
                                     publicada_em=agora)
cv_, cc = Client(), Client()
cv_.force_login(consultor)
cc.force_login(chefe)
for nome in ('default', 'local'):
    caches[nome].clear()
r = cv_.get(f'/assistente/novidades/{n_foto.pk}/imagem/')
t('a capa abre para quem vê a novidade', r.status_code == 200 and r['Content-Type'] == 'image/jpeg'
  and b''.join(r.streaming_content)[:2] == b'\xff\xd8')
t('com cache no navegador', 'max-age' in r.get('Cache-Control', ''))
t('novidade sem capa = 404', cv_.get(f'/assistente/novidades/{n_sem.pk}/imagem/').status_code == 404)
t('a capa da restrita não abre para o consultor', cv_.get(f'/assistente/novidades/{n_restrita.pk}/imagem/').status_code == 404)
t('mas abre para o SUPERADMIN', cc.get(f'/assistente/novidades/{n_restrita.pk}/imagem/').status_code == 200)
html = cv_.get('/assistente/novidades/').content.decode()
# desde o espelho (21/12/2026) o blog lista o conteúdo: a foto vem da capa do conteúdo
t('o blog mostra a foto na matéria com capa',
  f'class="nv-foto" src="/assistente/novidades/conteudo/{n_foto.item_id}/capa/"' in html)
t('e no carrossel', f'class="nv-sl-foto" src="/assistente/novidades/conteudo/{n_foto.item_id}/capa/"' in html)
t('a matéria sem capa continua com a capa desenhada', 'nv-capa-ic' in html)
html = cv_.get(f'/assistente/novidades/{n_foto.pk}/').content.decode()
t('a matéria aberta mostra a capa grande', 'nv-capa-foto' in html and f'/assistente/novidades/{n_foto.pk}/imagem/' in html)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
