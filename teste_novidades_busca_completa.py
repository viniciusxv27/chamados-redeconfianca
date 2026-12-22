"""Buscar todo o Conteúdos Vivo, proprietários só para o SUPERADMIN, VShow e o FieldError (22/12/2026).

* matéria com link para outra matéria abre (dava FieldError) e o link acha a outra mesmo por outra categoria;
* "Buscar todo o Conteúdos Vivo" lê tudo numa vez, sem os limites por leitura, baixa de novo fotos e anexos, tenta de
  novo o que tinha desistido e segue links e banners para matérias fora da lista do portal; foto que não vem fica como
  estava; roda num processo próprio;
* o que é para proprietários é só do SUPERADMIN (tela, imagem, feed, acervo), inclusive o que já estava guardado;
* as imagens do VShow levam a https://vshow.terra.com.br/; banner sem www ganha www; #/se-liga/ abre a matéria daqui.

Banco descartável (sqlite), portal FALSO: nada sai para a internet.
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

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-completa-'))
(PASTA / 'zz_completa_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-completa'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-completa-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_completa_settings'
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


class Resp:
    def __init__(self, status=200, dados=None, conteudo=b'', tipo='application/json'):
        self.status_code, self._dados, self.content = status, dados, conteudo
        self.headers = {'Content-Type': tipo, 'Content-Length': str(len(conteudo))}

    def json(self):
        if self._dados is None:
            raise ValueError('sem json')
        return self._dados


BASE = 'https://www.conteudosvivo.com.br/_sys/portal/'


def mat(slug, cat='movel', titulo=None, conteudo='<p>Texto</p>', dias=60):
    return {'id': slug, 'slug': slug, 'titulo': titulo or f'Matéria {slug}', 'resumo': '', 'vigente': '1', 'vigencia': '',
            'data_publicacao': str(date.today() - timedelta(days=dias)), 'conteudo': conteudo,
            'categoria': {'slug': cat, 'descricao': cat.title()}, 'md': f'https://cdn.fake/capa-{slug}.png?token=x'}


class Portal:
    def __init__(self):
        self.canal_certo, self.fotos_fora, self.cor, self.baixados, self.logins = '6', False, 10, [], 0
        self.lista = {m['slug']: m for m in [
            mat('a', conteudo=f'<p>Veja <a href="{BASE}#/categoria/pop/post/b">a POP</a> e '
                              f'<a href="{BASE}#/its/post/fora-da-lista">a IT</a> e '
                              f'<a href="{BASE}#/se-liga/b">o se liga</a></p>'
                              + ''.join(f'<img src="https://cdn.fake/foto-{n}.png">' for n in range(5))),
            mat('b', 'processos', conteudo='<p>B</p><img src="https://cdn.fake/foto-0.png">', dias=10),   # recente: o banner dela fica
            mat('fibra-proprietarios', 'fixa', 'Fibra nova - Proprietários', dias=1),
            mat('imovel', 'processos', 'Estoque', '<p>O acordo do proprietário do imóvel.</p>')]}
        self.fora = {'fora-da-lista': mat('fora-da-lista', 'its', conteudo=f'<a href="{BASE}#/its/post/neta">x</a>'),
                     'neta': mat('neta', 'its')}
        self.banners = [{'id': 1, 'midia': '1.png', 'imagem': 'https://cdn.fake/banner.png',
                         'link': 'https://conteudosvivo.com.br/_sys/portal/#/se-liga/sumida', 'tab': '1'},
                        {'id': 2, 'midia': '2.png', 'imagem': 'https://cdn.fake/banner2.png', 'link': '#/se-liga/b'}]
        self.pautas = [{'id': 3, 'midia': '3.jpg', 'imagem': 'https://cdn.fake/p3.png',
                        'link': 'https://stream.mux.com/abc.m3u8'},
                       {'id': 4, 'midia': '4.jpg', 'imagem': 'https://cdn.fake/p4.png',
                        'link': '#/categoria/vshow/post/vshow-em-foco'},
                       {'id': 5, 'midia': '5.jpg', 'imagem': 'https://cdn.fake/p5.png', 'link': '#/movel/post/a'}]

    def post(self, url, data=None, json=None, headers=None, timeout=None, **kw):
        if url.endswith('login.php'):
            self.logins += 1
            if data['canal'] != self.canal_certo:
                return Resp(401, {'error': 'Usuário ou senha inválidos!'})
            return Resp(200, {'access_token': 'tok', 'revista_canal': 'revista'})
        q, v = json['query'], json['variables']
        if 'midias(' in q:
            return Resp(200, {'data': {'midia': {'data': {'banner_principal': self.banners, 'pauta': self.pautas}
                                                 .get(v['tipoMidia'], [])}}})
        if 'categorias(' in q:
            return Resp(200, {'data': {'categorias': {'data': []}}})
        if 'query Materia' in q:                    # slug desconhecido: a API devolve outra matéria no lugar
            m = self.lista.get(v['slug']) or self.fora.get(v['slug']) or self.lista['a']
            return Resp(200, {'data': {'noticias': {'data': [m]}}})
        todas = list(self.lista.values()) if v['page'] == 1 else []
        return Resp(200, {'data': {'noticias': {'per_page': 50, 'total': len(self.lista), 'data': todas}}})

    def get(self, url, headers=None, timeout=None, stream=False, **kw):
        self.baixados.append(url.split('?')[0].rsplit('/', 1)[-1])
        if self.fotos_fora:
            return Resp(404)
        return Resp(200, conteudo=png(cor=(self.cor, sum(url.encode()) % 255, 90)), tipo='image/png')


print('\n== preparo ==')
chefe = User.objects.create(username='zz_chefe', email='zz1@zz.local', hierarchy='SUPERADMIN')
gestora = User.objects.create(username='zz_gestora', email='zz2@zz.local', hierarchy='ADMINISTRATIVO')
consultor = User.objects.create(username='zz_consultor', email='zz3@zz.local', hierarchy='PADRAO')
cc, cg, cp = Client(), Client(), Client()
cc.force_login(chefe), cg.force_login(gestora), cp.force_login(consultor)
rc.ESPERA = lambda s: None
rc.ROTAS_OBRIGATORIAS = ()
portal = Portal()
rc._http = lambda fonte: portal
vivo = rc.robo(rc.VIVO)
vivo.login, vivo.senha_cifrada = 'zz@zz.local', rc._fernet().encrypt(b'zz-de-mentira').decode()
vivo.save()
URL_CONFIG = '/assistente/conhecimento/configuracoes/'
pega = lambda slug: ItemConteudo.objects.filter(robo=vivo, chave__endswith=f'/post/{slug}').first()  # noqa: E731

# limites pequenos: a leitura comum vai por etapas
limites = [mock.patch.object(cv, 'MAX_DETALHES', 2), mock.patch.object(rc, 'MAX_IMAGENS', 1),
           mock.patch.object(rc, 'MAX_MIDIAS_ITEM', 3)]
for x in limites:
    x.start()
v = rc.varrer(rc.VIVO)
t('a leitura da agenda vai por etapas (2 de 4 matérias)', v.lidos == 2 and v.situacao == 'PARCIAL', (v.lidos, v.detalhe))

print('\n== buscar todo ==')
with mock.patch.object(rc, 'EM_THREAD', False):
    r = cc.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'varrer_tudo'}, follow=True)
v = vivo.varreduras.first()
t('fica registrada como busca completa', v.origem == 'COMPLETA' and v.situacao == 'OK', (v.origem, v.situacao, v.detalhe))
t('lê as 4 da lista e as 2 que só aparecem em links', v.lidos == 6 and pega('fora-da-lista') and pega('neta'),
  (v.lidos, v.detalhe))
t('link para matéria que não existe não grava outra no lugar', pega('sumida') is None)
t('todas com capa', all((pega(s).extra or {}).get('imagem') for s in ('a', 'b', 'imovel', 'fibra-proprietarios')))
t('todas as fotos do texto (passa do limite por matéria)', len(pega('a').extra['midias']) == 5, pega('a').extra)
t('achada em link e antiga não vira novidade', not Novidade.objects.filter(item=pega('neta')).exists())
t('a trava é solta no fim', rc.robo(rc.VIVO).rodando_desde is None)

fotos = {k: x for k, x in pega('a').extra['midias'].items()}
capa = pega('a').extra['imagem']
portal.cor, portal.baixados = 200, []
rc.pedir_varredura(rc.VIVO, chefe, em_thread=False, tudo=True)
t('de novo: baixa e troca fotos e capas', pega('a').extra['imagem'] != capa
  and set(pega('a').extra['midias'].values()).isdisjoint(fotos.values()))
t('a mesma foto em duas matérias baixa uma vez só', portal.baixados.count('foto-0.png') == 1, portal.baixados)
capa, fotos = pega('a').extra['imagem'], pega('a').extra['midias']
portal.fotos_fora = True
rc.pedir_varredura(rc.VIVO, chefe, em_thread=False, tudo=True)
t('foto que não veio: fica a que estava', pega('a').extra['imagem'] == capa and pega('a').extra['midias'] == fotos)
t('completar não vira "Atualizado"', not Novidade.objects.filter(tipo='ATUALIZADO').exists())
portal.fotos_fora, portal.baixados = False, []
for _ in range(3):
    rc.varrer(rc.VIVO)
t('leitura comum depois não baixa de novo nem perde foto', pega('a').extra['midias'] == fotos
  and not [x for x in portal.baixados if x.startswith(('foto', 'capa'))], portal.baixados)
t('a que só está em link continua no ar nas leituras comuns', pega('neta').faltas == 0 and pega('neta').vigente is not False)

print('\n== processo próprio, trava e recusa ==')
with mock.patch.object(rc.subprocess, 'Popen') as popen:
    v, aviso = rc.pedir_varredura(rc.VIVO, chefe, tudo=True)
args, kw = popen.call_args
t('a busca abre um processo separado', args[0][-2:] == ['ler_conteudos', str(v.pk)] and kw['start_new_session'], args)
t('com uma rodando, não começa outra', rc.pedir_varredura(rc.VIVO, chefe, tudo=True)[0] is None)
call_command('ler_conteudos', str(v.pk))
v.refresh_from_db()
t('o comando faz a leitura', v.situacao == 'OK' and v.lidos >= 6, (v.situacao, v.detalhe))
lidos = v.lidos
call_command('ler_conteudos', str(v.pk))
t('o comando não repete leitura já terminada', portal.logins and vivo.varreduras.first().lidos == lidos)
velha = rc.VarreduraConteudo.objects.create(robo=vivo, origem='MANUAL')
RoboConteudo.objects.filter(pk=vivo.pk).update(rodando_desde=timezone.now() - timedelta(hours=1))
v = rc.varrer(rc.VIVO)
velha.refresh_from_db()
t('leitura que caiu com o servidor libera a vez e sai de "Lendo"', v is not None and velha.situacao == 'ERRO'
  and 'Interrompida' in velha.detalhe)
dados = {'fonte': 'CONTEUDOS_VIVO', 'url': rc.LOGIN_VIVO, 'canal': '10', 'uf': 'ES', 'login': 'zz@zz.local', 'senha': '',
         'horarios': '06:00', 'ativo': 'on'}
antes = portal.logins
with mock.patch.object(rc, 'EM_THREAD', False):
    cc.post(URL_CONFIG, dict(dados, acao=['salvar', 'salvar_tudo']))
vivo.refresh_from_db()
t('o botão do Canal salva e já busca; recusa diz o canal e não insiste', vivo.canal == 10 and vivo.situacao == 'PAUSADO'
  and 'Revenda EA' in vivo.situacao_detalhe and portal.logins == antes + 1, vivo.situacao_detalhe)
with mock.patch.object(rc, 'EM_THREAD', False):
    cc.post(URL_CONFIG, dict(dados, canal='6', acao=['salvar', 'salvar_tudo']))
vivo.refresh_from_db()
t('voltando o canal, volta a funcionar', vivo.situacao == 'OK' and vivo.varreduras.first().origem == 'COMPLETA')
h = cc.get(URL_CONFIG).content.decode()
t('os botões estão na tela', h.count('Buscar todo o Conteúdos Vivo</button>') == 2)
t('quem não é SUPERADMIN não pede', cp.post(URL_CONFIG, {'fonte': 'CONTEUDOS_VIVO', 'acao': 'varrer_tudo'}).status_code == 404)

print('\n== FieldError e links ==')
for nome, c in (('SUPERADMIN', cc), ('consultor', cp)):
    r = c.get(f'/assistente/novidades/conteudo/{pega("a").pk}/')
    h = r.content.decode()
    t(f'matéria com link para outra abre ({nome})', r.status_code == 200)
    t(f'os dois links levam à matéria daqui, mesmo por outra categoria ({nome})',
      h.count(f'href="/assistente/novidades/conteudo/{pega("b").pk}/"') >= 2)

print('\n== proprietários ==')
p = pega('fibra-proprietarios')
t('nasce restrito', p.restrito and '/restrito/' in p.fonte_conhecimento.caminho)
t('o SUPERADMIN abre', cc.get(f'/assistente/novidades/conteudo/{p.pk}/').status_code == 200)
for nome, c in (('gestão', cg), ('consultor', cp)):
    t(f'{nome} não abre a matéria nem a capa', c.get(f'/assistente/novidades/conteudo/{p.pk}/').status_code == 404
      and c.get(f'/assistente/novidades/conteudo/{p.pk}/capa/').status_code == 404)
    t(f'{nome} não vê na lista nem na busca', 'Fibra nova' not in c.get('/assistente/novidades/').content.decode()
      + c.get('/assistente/novidades/?q=fibra').content.decode())
t('"proprietário do imóvel" no meio do texto não fecha a matéria', not pega('imovel').restrito)
# como estava antes desta entrega: aberto, com novidade e documento aberto no acervo
fonte = p.fonte_conhecimento
fonte.caminho = fonte.caminho.replace('restrito/', '')
fonte.save()
ItemConteudo.objects.filter(pk=p.pk).update(restrito=False)
Novidade.objects.filter(item=p).update(restrita=False)
t('havia novidade dele', Novidade.objects.filter(item=p).exists())
t('remarcar fecha só o de proprietários', [i.pk for i in rc.remarcar_restritos(vivo)] == [p.pk])
fonte.refresh_from_db()
t('o documento do acervo vai para o restrito, sem deixar cópia aberta', '/restrito/' in fonte.caminho
  and rc.FonteConhecimento.objects.filter(titulo=fonte.titulo).count() == 1)
t('a novidade some para os outros', not rc.novidades_visiveis(consultor).filter(item=p).exists())

print('\n== banners ==')
h = cp.get('/assistente/novidades/').content.decode()
t('a imagem do VShow (só a mais recente, desde 22/12/2026) leva ao site do VShow', h.count('href="https://vshow.terra.com.br/" target="_blank"') == 1)
t('Vivo em Pauta de outro assunto continua na matéria', h.count(f'/conteudo/{pega("a").pk}/"') >= 1)
t('nada leva ao vídeo que não abre', '.m3u8' not in h)
t('banner sem www ganha www', 'https://www.conteudosvivo.com.br/_sys/portal/#/se-liga/sumida' in h
  and 'https://conteudosvivo.com.br' not in h)
t('banner #/se-liga/ de matéria que temos abre aqui', f'class="nv-banner-link" href="/assistente/novidades/conteudo/{pega("b").pk}/"' in h)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
