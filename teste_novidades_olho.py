"""O olhinho de cada matéria em /assistente/novidades/ (23/12/2026).

Pedido: "colocar um olhinho no topo direito de cada matéria, se o olho estiver aberto, a matéria é visível pra todos, se
estiver fechado, só para superadmin (Superadmin que poderá mexer no olhinho tambem)".

Cobre: só o SUPERADMIN vê e mexe; fechar tira de todos os lugares (lista, página, feed, contador, banner, ofertas do
painel, busca do assistente); abrir devolve; a escolha vale contra a regra automática em toda leitura do robô e na troca
da capa; aberta à mão, a frase que fala de fator continua fora para quem não é SUPERADMIN.
Banco descartável, portal falso.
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

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-novic-'))
(PASTA / 'zz_novic_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-novic'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-novic-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_novic_settings'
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

from assistente.models import ItemConteudo, Novidade, RoboConteudo  # noqa: E402
from users.models import User  # noqa: E402
from assistente import robo_conteudos as rc, views_robo as vr  # noqa: E402
from assistente.models import BannerConteudo  # noqa: E402
from users.models import Sector  # noqa: E402

ok = fail = 0


def t(nome, cond, info=''):
    global ok, fail
    if cond:
        ok += 1
        print('ok  ', nome)
    else:
        fail += 1
        print('FALHA', nome, info)


loja = Sector.objects.create(name='Loja ZZ Novidades')
chefe = User.objects.create_user(username='zz.olho.chefe', email='zz.olho.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Zz', last_name='Chefe', sector=loja, hierarchy='SUPERADMIN', is_superuser=True,
                                 is_staff=True)
consultor = User.objects.create_user(username='zz.olho.cons', email='zz.olho.cons@exemplo-teste.local', password='S3nha!teste',
                                     first_name='Zz', last_name='Consultor', sector=loja, hierarchy='PADRAO',
                                     job_title='CONSULTOR DE VENDAS')
vivo = RoboConteudo.objects.create(fonte=rc.VIVO)

from assistente.models import FonteConhecimento, VarreduraConteudo  # noqa: E402
from datetime import date, timedelta  # noqa: E402

HOJE = date.today()
v = VarreduraConteudo.objects.create(robo=vivo)
cc, cp, anon = Client(), Client(), Client()
cc.force_login(chefe)
cp.force_login(consultor)


def dados(slug, titulo, secao='Móvel', conteudo='Texto da matéria.', **k):
    return {'chave': f'categoria/movel/post/{slug}', 'titulo': titulo, 'secao': secao, 'categoria': secao, 'link': '',
            'resumo': k.pop('resumo', 'Resumo da matéria.'), 'conteudo': conteudo, 'html': ''.join(f'<p>{x}</p>' for x in conteudo.split('\n\n')),
            'extra': {'espelho': 1}, 'vigente': True, 'vigencia_texto': '', 'vigencia_inicio': None, 'vigencia_fim': None,
            'publicado_em': HOJE, 'substituido': False, 'so_metadados': False, **k}


def ler(d):
    """O robô lendo (ou relendo) a matéria."""
    rc.registrar(vivo, v, dict(d), False, HOJE)
    return ItemConteudo.objects.get(robo=vivo, chave=d['chave'])


def olho(cliente, item, aberto):
    return cliente.post(f'/assistente/novidades/conteudo/{item.pk}/olho/', {'aberto': '1' if aberto else '0'})


def ve(cliente, item):
    return cliente.get(f'/assistente/novidades/conteudo/{item.pk}/').status_code == 200


D_ABERTA = dados('zz-oferta', 'Oferta Zzaberta do Móvel', secao='Ofertas Vigentes')
D_DONO = dados('zz-dono', 'Campanha Zzdono - Proprietários')
D_FATOR = dados('zz-fator', 'Como fica o Zzfator', conteudo='Venda o plano normalmente.\n\nO fator da revenda é 3,5.')
aberta, dono, com_fator = ler(D_ABERTA), ler(D_DONO), ler(D_FATOR)
lista = '/assistente/novidades/?ver=todas'

print('== quem vê o olho ==')
h, hp = cc.get(lista).content.decode(), cp.get(lista).content.decode()
t('o SUPERADMIN vê um olho em cada matéria', all(f'data-olho="{i.pk}"' in h for i in (aberta, dono)), h.count('data-olho='))
t('aberto na que é de todos, fechado na de proprietários',
  re.search(rf'data-olho="{aberta.pk}"[^>]*aria-pressed="true"', h) and re.search(rf'data-olho="{dono.pk}"[^>]*aria-pressed="false"', h))
t('o consultor não vê olho nenhum', 'data-olho=' not in hp and 'Zzaberta' in hp and 'Zzdono' not in hp)
t('o olho fica fora do link do cartão', not re.search(r'<a class="nv-post"[^>]*>(?:(?!</a>).)*data-olho', h, re.S))
t('na página da matéria também', f'data-olho="{aberta.pk}"' in cc.get(f'/assistente/novidades/conteudo/{aberta.pk}/').content.decode()
  and 'data-olho=' not in cp.get(f'/assistente/novidades/conteudo/{aberta.pk}/').content.decode())
t('e no início (blocos e carrossel)', h and cc.get('/assistente/novidades/').content.decode().count(f'data-olho="{aberta.pk}"') >= 2)

print('== quem mexe ==')
t('consultor não fecha', olho(cp, aberta, False).status_code == 404 and ve(cp, aberta))
t('consultor não abre a dos proprietários', olho(cp, dono, True).status_code == 404 and not ve(cp, dono))
t('sem entrar, vai para o login', olho(anon, aberta, False).status_code == 302 and ve(cp, aberta))
t('só por POST', cc.get(f'/assistente/novidades/conteudo/{aberta.pk}/olho/').status_code == 405)
t('matéria que não existe: 404', cc.post('/assistente/novidades/conteudo/999999/olho/', {'aberto': '1'}).status_code == 404)

print('== fechar ==')
from vendas import ofertas  # noqa: E402
t('antes: a oferta está no painel', any(aberta.pk == o['id'] for x in ofertas.por_pilar(HOJE).values() for o in x), ofertas.por_pilar(HOJE))
antes = rc.nao_lidas(User.objects.create_user(username='zz.olho.b', email='zz.olho.b@exemplo-teste.local', password='x', hierarchy='PADRAO'))
r = olho(cc, aberta, False)
t('responde fechado', r.status_code == 200 and r.json()['aberto'] is False, r.content[:200])
aberta.refresh_from_db()
t('o consultor não abre mais, nem acha na lista e na busca', not ve(cp, aberta) and 'Zzaberta' not in cp.get(lista).content.decode()
  and 'Oferta Zzaberta' not in cp.get('/assistente/novidades/?q=Zzaberta').content.decode())
t('sai do feed e do contador', rc.nao_lidas(User.objects.get(username='zz.olho.b')) == antes - 1, (antes, rc.nao_lidas(User.objects.get(username='zz.olho.b'))))
t('sai das ofertas do painel na hora', not any(aberta.pk == o['id'] for x in ofertas.por_pilar(HOJE).values() for o in x))
t('no acervo do assistente vira documento restrito', FonteConhecimento.objects.get(pk=aberta.fonte_conhecimento_id).caminho.startswith('ConteudosVivo/restrito/'))
t('o SUPERADMIN continua vendo, com o selo', ve(cc, aberta) and re.search(rf'data-olho="{aberta.pk}"[^>]*aria-pressed="false"', cc.get(lista).content.decode()))
t('guarda quem fechou', (aberta.extra or {}).get('olho') == 'fechado' and (aberta.extra or {}).get('olho_por'), aberta.extra)

print('== o robô lê de novo ==')
aberta = ler(D_ABERTA)
t('igual: continua fechada', aberta.restrito and not ve(cp, aberta))
aberta = ler({**D_ABERTA, 'conteudo': 'Texto novo da matéria.'})
t('mudou o texto: continua fechada, e a novidade nova também', aberta.restrito and not Novidade.objects.filter(item=aberta, restrita=False).exists()
  and Novidade.objects.filter(item=aberta).count() == 2)
velho = ItemConteudo.objects.get(pk=dono.pk)                  # o robô baixando capas com a matéria lida antes do clique

print('== abrir ==')
r = olho(cc, dono, True)
t('abre a que a regra tinha fechado', r.json()['aberto'] is True and ve(cp, dono) and 'Zzdono' in cp.get(lista).content.decode())
rc._gravar_capa(velho, velho.extra, 'https://exemplo/capa.jpg', 'zz/capa.jpg')
dono.refresh_from_db()
t('a capa nova não apaga a escolha', dono.extra.get('olho') == 'aberto' and dono.extra.get('imagem') == 'zz/capa.jpg', dono.extra)
rc.remarcar_restritos(vivo)
dono = ler({**D_DONO, 'conteudo': 'Texto novo dos donos.'})
t('a regra automática não fecha de novo', not dono.restrito and ve(cp, dono) and Novidade.objects.filter(item=dono, restrita=False).exists())
t('no acervo deixa de ser restrito', '/restrito/' not in FonteConhecimento.objects.get(pk=dono.fonte_conhecimento_id).caminho)
olho(cc, aberta, True)
aberta.refresh_from_db()
t('reabrir devolve para todos', ve(cp, aberta) and rc.nao_lidas(User.objects.get(username='zz.olho.b')) >= antes)
t('sem escolha, a regra segue valendo', ler(dados('zz-nova', 'Outra Zznova - Proprietários')).restrito)

print('== fator ==')
com_fator.refresh_from_db()
olho(cc, com_fator, True)
h = cp.get(f'/assistente/novidades/conteudo/{com_fator.pk}/').content.decode()
meio = h[h.index('nvMateria'):][:600]
t('aberta à mão, a frase do fator continua fora para o consultor', 'Venda o plano normalmente' in h and '3,5' not in h, meio)

print('== banner ==')
b = BannerConteudo.objects.create(robo=vivo, tipo=BannerConteudo.PRINCIPAL, chave='zz', titulo='campanha.jpg', ordem=0, imagem='zz/b.jpg',
                                  link='https://www.conteudosvivo.com.br/_sys/portal/#/categoria/movel/post/zz-dono')
topo = lambda u: [x.pk for x in vr.banners_para_tela(u, (BannerConteudo.PRINCIPAL,))]  # noqa: E731
t('o banner segue a matéria: aberta, todos veem', topo(consultor) == [b.pk])
olho(cc, dono, False)
t('fechada, só o SUPERADMIN', topo(consultor) == [] and topo(chefe) == [b.pk])

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
