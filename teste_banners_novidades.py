"""Banners do Conteúdos Vivo em /assistente/novidades/ (21/12/2026).

Pedido: "em /assistente/novidades * Deve puxar as imagens dos banners tambem".

O que vale:
* o robô lê os banners do portal pela mesma consulta que o portal usa ("midias"): o carrossel da página inicial
  (banner_principal), o informativo (banner_vivo) e o Vivo em Pauta (pauta), com a imagem, o link e se abre na mesma aba;
* a imagem vai para o armazenamento do portal (sem token), só baixa de novo se o endereço mudar, três falhas no mesmo
  endereço = espera ele mudar (a imagem antiga fica até a nova vir); o que saiu do portal sai daqui; consulta que falha
  deixa tudo como estava e nunca derruba a leitura nem pausa o robô;
* a tela abre o carrossel com os banners (antes dos conteúdos) e a lateral com o informativo e o Vivo em Pauta; banner
  que leva a uma matéria do portal abre a matéria aqui; banner que leva a conteúdo restrito (ou fala de fator no nome)
  é só do SUPERADMIN; a imagem só abre para quem pode ver o banner.

Banco descartável (sqlite), armazenamento em pasta temporária e API FALSA: nada sai para a internet, ninguém entra no
Conteúdos Vivo.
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

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-banners-'))
(PASTA / 'zz_banners_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-banners'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-banners-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_banners_settings'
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
from assistente.models import ItemConteudo, Novidade, RoboConteudo, VarreduraConteudo  # noqa: E402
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




# ---------------------------------------------------------------------------
# A API de mentira: só a consulta "midias" (banners) e as imagens
# ---------------------------------------------------------------------------
class Resp:
    def __init__(self, status, dados=None, conteudo=b'', headers=None):
        self.status_code, self._dados, self.content = status, dados, conteudo
        self.headers = headers or {}

    def json(self):
        if self._dados is None:
            raise ValueError('sem json')
        return self._dados

    def iter_content(self, n):
        yield self.content


BANNERS = {
    'banner_principal': [
        {'id': 11, 'midia': 'Natal zz <script>x</script>', 'imagem': 'https://img.zz.invalid/b11.png?token=abc&expires=9',
         'link': 'https://www.conteudosvivo.com.br/_sys/portal/#/categoria/se-liga/post/zz-natal', 'tab': '1'},
        {'id': 12, 'midia': 'Fora zz', 'imagem': '/uploads/b12.png', 'link': 'www.vivo.com.br/natal', 'tab': '0'},
        {'id': 13, 'midia': 'Sem imagem zz', 'imagem': '', 'link': ''},
    ],
    'banner_vivo': [{'id': 21, 'midia': 'Informativo zz', 'imagem': 'https://img.zz.invalid/b21.png',
                     'link': '#/fixa/post/zz-fixa', 'tab': 1}],
    'pauta': [{'id': 31, 'midia': 'Vivo em Pauta zz', 'imagem': 'https://img.zz.invalid/b31.png', 'link': None,
               'tab': None}],
}


class ApiFalsa:
    def __init__(self):
        self.pedidos, self.logins, self.imagens = [], 0, []
        self.recusa = set()          # endereços que recusam a consulta (erro GraphQL)
        self.nao_autorizado = set()  # endereços que respondem 401
        self.imagem_quebrada = set()
        self.banners = {k: [dict(x) for x in v] for k, v in BANNERS.items()}

    def post(self, url, data=None, json=None, headers=None, timeout=None, **kw):
        if url.endswith('/login.php'):
            self.logins += 1
            return Resp(200, {'access_token': 'tok-zz', 'revista_canal': 'revista'})
        caminho = url.split('before.com.br', 1)[1].split('?')[0]
        self.pedidos.append((caminho, json['variables'], json['query']))
        if caminho in self.nao_autorizado:
            return Resp(401, {'errors': [{'message': 'Unauthenticated.'}]})
        if caminho in self.recusa or 'midias(' not in json['query']:
            return Resp(200, {'errors': [{'message': 'Cannot query field "midias"'}]})
        if (headers or {}).get('Authorization') != 'Bearer tok-zz':
            return Resp(401, {'errors': [{'message': 'Unauthenticated.'}]})
        lista = self.banners.get(json['variables'].get('tipoMidia'), [])[:json['variables'].get('paginate') or 99]
        return Resp(200, {'data': {'midia': {'data': lista}}})

    def get(self, url, headers=None, timeout=None, stream=False, **kw):
        self.imagens.append(url)
        if any(q in url for q in self.imagem_quebrada):
            return Resp(500)
        cor = (200, 30, 90) if 'b11' in url else (30, 90, 200)
        return Resp(200, conteudo=png(1200, 300, cor), headers={'Content-Type': 'image/png'})


def leitor_com(api):
    le = cv.Leitor(cv.LOGIN_PADRAO, 6, 'ES', 'zz', 'zz-local', http=api, espera=lambda s: None, tentativas=1)
    le.token, le.modulo = 'tok-zz', 'revista'
    return le


print('\n== A consulta dos banners (a mesma do carrossel do portal) ==')
api = ApiFalsa()
le = leitor_com(api)
lista = le.banners('banner_principal', 10)
caminho, variaveis, consulta = api.pedidos[-1]
t('pede "midias" com o tipo do banner, só os ativos', 'midias(' in consulta and 'tipo_midia: $tipoMidia' in consulta
  and 'ativo: true' in consulta and 'imagem' in consulta and 'tipo_link' in consulta, consulta)
t('o carrossel vai na API principal (/graphql), como no portal', caminho == '/graphql', caminho)
t('com módulo, UF, canal e quantos', variaveis == {'modulo': 'revista', 'uf': 'ES', 'tipoMidia': 'banner_principal',
                                                   'paginate': 10, 'canal': 6}, variaveis)
t('devolve os banners', [x['id'] for x in lista] == [11, 12, 13])
api.pedidos.clear()
le.banners('banner_vivo', 3)
t('o informativo vai primeiro na API da revista (como no portal)', api.pedidos[0][0] == '/graphql/revista',
  api.pedidos)
api = ApiFalsa()
api.recusa.add('/graphql')
le = leitor_com(api)
t('se a principal recusar, tenta a da revista', [x['id'] for x in le.banners('banner_principal', 10)] == [11, 12, 13]
  and [p[0] for p in api.pedidos] == ['/graphql', '/graphql/revista'], api.pedidos)
api = ApiFalsa()
api.nao_autorizado.update({'/graphql', '/graphql/revista'})
le = leitor_com(api)
try:
    le.banners('banner_principal', 10)
    deu = 'nada'
except cv.ConsultaRecusada:
    deu = 'recusada'
except cv.AcessoRecusado:
    deu = 'acesso'
t('401 nos banners não pausa o robô nem entra de novo (vira consulta recusada)', deu == 'recusada'
  and api.logins == 0, (deu, api.logins))

print('\n== O robô guarda os banners ==')
r = rc.robo(rc.VIVO)
v = VarreduraConteudo.objects.create(robo=r)
api = ApiFalsa()
le = leitor_com(api)
rc._ler_banners(le, r, v)
from assistente.models import BannerConteudo  # noqa: E402
bs = {b.chave: b for b in BannerConteudo.objects.filter(robo=r)}
b11, b12 = bs.get('11'), bs.get('12')
t('guarda o carrossel, o informativo e o Vivo em Pauta', set(bs) == {'11', '12', '13', '21', '31'}, sorted(bs))
t('cada um com o tipo e a ordem do portal', (b11.tipo, b11.ordem, b12.ordem, bs['21'].tipo, bs['31'].tipo)
  == ('banner_principal', 0, 1, 'banner_vivo', 'pauta'))
t('a imagem vira JPEG no armazenamento', b11.imagem.startswith(rc.PASTA_IMAGENS) and default_storage.exists(b11.imagem)
  and Image.open(default_storage.open(b11.imagem)).format == 'JPEG', b11.imagem)
t('banner largo não é reduzido como capa (até 1600 px)', Image.open(default_storage.open(b11.imagem)).size == (1200, 300))
t('sem token no que foi guardado', 'abc' not in b11.origem and 'expires' not in b11.origem
  and b11.origem.startswith('https://img.zz.invalid/b11.png'), b11.origem)
t('endereço relativo da imagem vira o do portal', b12.origem == 'https://www.conteudosvivo.com.br/uploads/b12.png',
  b12.origem)
t('link sem "https://" ganha (como o portal faz)', b12.link == 'https://www.vivo.com.br/natal', b12.link)
t('link do portal fica como veio', b11.link.endswith('#/categoria/se-liga/post/zz-natal'))
t('rota sem endereço vira a do portal', bs['21'].link == 'https://www.conteudosvivo.com.br/_sys/portal/#/fixa/post/zz-fixa',
  bs['21'].link)
t('"abre na mesma aba" vem do tipo do link', (b11.mesma_aba, b12.mesma_aba, bs['21'].mesma_aba, bs['31'].mesma_aba)
  == (True, False, True, False))
t('o título é o nome do banner (texto)', b11.titulo.startswith('Natal zz'))
t('banner sem imagem fica guardado sem imagem', bs['13'].imagem == '' and bs['13'].ativo)
t('a leitura anota o que veio', 'banner' in v.detalhe.lower(), v.detalhe)
baixadas = len(api.imagens)
rc._ler_banners(le, r, v)
t('na leitura seguinte não baixa de novo a mesma imagem', len(api.imagens) == baixadas, api.imagens[baixadas:])
api.banners['banner_principal'] = [dict(BANNERS['banner_principal'][1], imagem='/uploads/b12-nova.png')]
api.imagem_quebrada.add('b12-nova')
for _ in range(4):
    rc._ler_banners(le, r, v)
b12 = BannerConteudo.objects.get(robo=r, chave='12')
t('imagem nova que falha: a antiga fica até a nova vir', b12.imagem and b12.origem.endswith('b12-nova.png')
  and b12.imagem_de.endswith('/b12.png'), (b12.imagem, b12.imagem_de))
t('três falhas no mesmo endereço = espera ele mudar', sum('b12-nova' in u for u in api.imagens) == 3,
  [u for u in api.imagens if 'b12-nova' in u])
t('o que saiu do portal sai daqui', not BannerConteudo.objects.get(robo=r, chave='11').ativo
  and BannerConteudo.objects.get(robo=r, chave='12').ativo)
api.recusa.update({'/graphql', '/graphql/revista'})
rc._ler_banners(le, r, v)
t('se a consulta falhar, os banners ficam como estavam', BannerConteudo.objects.get(robo=r, chave='12').ativo
  and BannerConteudo.objects.get(robo=r, chave='21').ativo)
api = ApiFalsa()
le = leitor_com(api)
with mock.patch.object(le, 'banners', side_effect=RuntimeError('quebrou zz')):
    try:
        rc._ler_banners(le, r, v)
        quebrou = False
    except Exception:  # noqa: BLE001
        quebrou = True
t('erro nos banners nunca derruba a leitura', not quebrou)
rc._ler_banners(le, r, v)        # volta ao normal para a tela

print('\n== A tela ==')
for k in (caches['default'], caches['local']):
    k.clear()


def novo(username, **kw):
    return User.objects.create(username=username, email=f'{username}@zz.local', first_name=username.title(),
                               hierarchy=kw.pop('hierarchy', 'PADRAO'), **kw)


chefe, consultor = novo('zz_chefe', hierarchy='SUPERADMIN'), novo('zz_consultor')
cc, cv_ = Client(), Client()
cc.force_login(chefe)
cv_.force_login(consultor)
hoje = timezone.localdate()
natal = ItemConteudo.objects.create(robo=r, chave='se-liga/post/zz-natal', titulo='Natal zz matéria', secao='Se Liga',
                                    link='https://www.conteudosvivo.com.br/_sys/portal/#/se-liga/post/zz-natal',
                                    conteudo='Natal zz', publicado_em=hoje)
fixa = ItemConteudo.objects.create(robo=r, chave='fixa/post/zz-fixa', titulo='Fixa zz matéria', secao='Fixa',
                                   conteudo='Fixa zz', publicado_em=hoje - timedelta(days=1))
b11 = BannerConteudo.objects.get(robo=r, chave='11')
b12 = BannerConteudo.objects.get(robo=r, chave='12')


def pagina(c, url):
    r_ = c.get(url, HTTP_HOST='localhost')
    return r_.status_code, r_.content.decode()


def trecho(html, ident):
    i = html.find(f'id="{ident}"')
    if i < 0:
        return ''
    j = html.find(f'<!-- /{ident} -->', i)
    return html[i:j if j > 0 else i + 20000]


st, html = pagina(cv_, '/assistente/novidades/')
hero = trecho(html, 'nvHero')
t('a página abre', st == 200, st)
t('o carrossel abre com os banners do portal', f'src="/assistente/novidades/banner/{b11.pk}/imagem/"' in hero
  and hero.find(f'banner/{b11.pk}/') < hero.find('nv-sl-titulo'), hero[:600])
t('na ordem do portal', hero.find(f'banner/{b11.pk}/') < hero.find(f'banner/{b12.pk}/'))
t('banner que leva a uma matéria do portal abre a matéria aqui',
  re.search(rf'href="/assistente/novidades/conteudo/{natal.pk}/"[^>]*>\s*<img[^>]*banner/{b11.pk}/', hero, re.S),
  hero[:900])
t('banner de fora abre em outra aba', re.search(r'href="https://www\.vivo\.com\.br/natal"[^>]*target="_blank"'
                                               r'[^>]*rel="noopener noreferrer"', hero), hero[:1500])
t('o nome do banner vai escapado', '<script>x</script>' not in html and 'Natal zz' in hero)
t('banner sem imagem não aparece', 'Sem imagem zz' not in html)
n_slides = hero.count('class="nv-slide')
t('uma bolinha por slide (banners + conteúdos)', n_slides >= 3 and hero.count('class="nv-ponto"') == n_slides,
  (n_slides, hero.count('class="nv-ponto"')))
lateral = trecho(html, 'nvLateral')
t('a lateral mostra o informativo e o Vivo em Pauta', f'banner/{BannerConteudo.objects.get(chave="21").pk}/imagem/'
  in lateral and f'banner/{BannerConteudo.objects.get(chave="31").pk}/imagem/' in lateral, lateral[:400])
t('o informativo leva à matéria daqui', f'/assistente/novidades/conteudo/{fixa.pk}/' in lateral)

r_ = cv_.get(f'/assistente/novidades/banner/{b11.pk}/imagem/')
t('a imagem do banner abre', r_.status_code == 200 and r_['Content-Type'] == 'image/jpeg'
  and b''.join(r_.streaming_content)[:2] == b'\xff\xd8')
t('com cache privado', 'private' in r_.get('Cache-Control', ''))
b13 = BannerConteudo.objects.get(robo=r, chave='13')
t('banner sem imagem = 404', cv_.get(f'/assistente/novidades/banner/{b13.pk}/imagem/').status_code == 404)
BannerConteudo.objects.filter(pk=b12.pk).update(ativo=False)
st, html = pagina(cv_, '/assistente/novidades/')
t('banner que saiu do portal some da tela', f'banner/{b12.pk}/' not in trecho(html, 'nvHero'))
t('e a imagem dele não abre mais', cv_.get(f'/assistente/novidades/banner/{b12.pk}/imagem/').status_code == 404)

print('\n== O que é só do SUPERADMIN ==')
ItemConteudo.objects.filter(pk=natal.pk).update(restrito=True, secao='IC6 Bonificações e Campanhas')
st, html = pagina(cv_, '/assistente/novidades/')
t('banner que leva a conteúdo restrito some para o consultor', f'banner/{b11.pk}/' not in html)
t('e a imagem não abre para ele', cv_.get(f'/assistente/novidades/banner/{b11.pk}/imagem/').status_code == 404)
st, html = pagina(cc, '/assistente/novidades/')
t('o SUPERADMIN vê', f'banner/{b11.pk}/' in trecho(html, 'nvHero')
  and cc.get(f'/assistente/novidades/banner/{b11.pk}/imagem/').status_code == 200)
ItemConteudo.objects.filter(pk=natal.pk).update(restrito=False, secao='Se Liga')
BannerConteudo.objects.filter(pk=b11.pk).update(titulo='Fator zz da campanha')
st, html = pagina(cv_, '/assistente/novidades/')
t('banner que fala de fator no nome também some para o consultor', f'banner/{b11.pk}/' not in html)
BannerConteudo.objects.filter(pk=b11.pk).update(titulo='Natal zz')
st, html = pagina(cv_, f'/assistente/novidades/conteudo/{natal.pk}/')
t('a página do conteúdo também tem a lateral com os banners', st == 200
  and 'banner/' in trecho(html, 'nvLateral'))
BannerConteudo.objects.all().update(ativo=False)
st, html = pagina(cv_, '/assistente/novidades/')
t('sem banner, o carrossel segue com os conteúdos', st == 200 and 'banner/' not in html
  and 'nv-sl-titulo' in trecho(html, 'nvHero'))

print('\n== Link para outra matéria no texto (rota com /categoria/) ==')
h = esp.limpar_html('<a href="https://www.conteudosvivo.com.br/_sys/portal/#/categoria/gatilhos/post/zz-regra">regra</a>',
                    base='https://www.conteudosvivo.com.br/_sys/portal/')
t('a rota "#/categoria/<cat>/post/<slug>" também vira link da matéria', 'data-materia="gatilhos/post/zz-regra"' in h, h)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
