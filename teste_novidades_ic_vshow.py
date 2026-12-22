"""/assistente/novidades/ (22/12/2026): IC de fator e remuneração só para o SUPERADMIN, e só o VShow mais recente.

* as Políticas Comerciais (IC1 de Serviços e IC2 de Produtos, que trazem a mecânica de margem e remuneração do contrato
  de distribuição), as Bonificações e Campanhas (também a "IC5 – Bonificações") e o Multiplicador (fator) são só do
  SUPERADMIN, pelo título, pela seção ou pela categoria — inclusive o que já estava guardado (remarcar);
* a matéria de IC operacional (IC5 Procedimentos, IC4 Manual) e o lançamento na seção IC1 continuam para todos;
* em cada bloco de banners (Vivo em Pauta, informativo, carrossel) aparece só a imagem do VShow mais recente (a primeira
  do portal); a imagem das outras continua abrindo pelo endereço dela.

Banco descartável (sqlite); nada sai para a internet.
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
chefe = User.objects.create_user(username='zz.nov.chefe', email='zz.nov.chefe@exemplo-teste.local', password='S3nha!teste',
                                 first_name='Zz', last_name='Chefe', sector=loja, hierarchy='SUPERADMIN', is_superuser=True,
                                 is_staff=True)
consultor = User.objects.create_user(username='zz.nov.cons', email='zz.nov.cons@exemplo-teste.local', password='S3nha!teste',
                                     first_name='Zz', last_name='Consultor', sector=loja, hierarchy='PADRAO',
                                     job_title='CONSULTOR DE VENDAS')
vivo = RoboConteudo.objects.create(fonte=rc.VIVO)

print('== a regra ==')
CASOS = [  # (titulo, secao, categoria, restrito?)
    ('IC2 - Política Comercial de Produtos - Smartphones e Eletrônicos - Parceiro Lojas - Dez/2026', 'IC2 Produtos',
     'IC 2 – Políticas comerciais de produtos Vivo', True),
    ('Atualização: IC2 - Política Comercial de Produtos - Estoque Avançado', 'IC2 Produtos',
     'IC 2 – Políticas comerciais de produtos Vivo', True),
    ('IC1 - Política Comercial de Serviços - Jun/2026 - Parceiro Lojas', 'IC1 Serviços',
     'IC 1 – Políticas comerciais de Serviços', True),
    ('IC5 – Bonificações e Campanhas – Serviços Streaming Vivo Total - Exclusivo Commcenter', 'IC5 Procedimentos',
     'IC 5 - Bonificações e Campanhas', True),
    ('IC3 - Multiplicador de Qualidade - Dez/2026', 'Outros', 'Outros', True),
    ('IC5 - Procedimentos Operacionais - Vendas sem Biometria - 2026', 'IC5 Procedimentos',
     'IC 5 – Procedimentos Operacionais', False),
    ('IC4 - Manual Experiência Vivo', 'IC4 Experiência Vivo', 'IC 4 – Manual de Experiência Vivo', False),
    ('Vale Saúde Sempre: a assinatura de saúde da Vivo - Parceiros', 'IC1 Serviços', 'Serviços Adicionais', False),
    ('Dos quadrinhos para o PS5: conheça o jogo Wolverine', 'Aparelhos', 'Aparelhos', False),
]
for titulo, secao, categoria, esperado in CASOS:
    d = {'titulo': titulo, 'secao': secao, 'categoria': categoria, 'chave': 'x/post/y', 'resumo': ''}
    t(f'{"fecha" if esperado else "abre"}: {titulo[:60]}', rc._e_restrito(d) is esperado)

print('\n== o que já estava guardado ==')
itens = [ItemConteudo.objects.create(robo=vivo, chave=f'categoria/ic/post/zz-{n}', titulo=ti, secao=se, categoria=ca,
                                     conteudo='Mecânica da margem (A): smartphones.' if es else 'Texto.')
         for n, (ti, se, ca, es) in enumerate(CASOS)]
fechados = {i.pk for i in rc.remarcar_restritos(vivo)}
t('remarcar fecha as políticas, bonificações e o multiplicador', fechados == {i.pk for i, c in zip(itens, CASOS) if c[3]},
  fechados)
t('e não abre nem fecha o resto', not ItemConteudo.objects.filter(pk__in=[i.pk for i, c in zip(itens, CASOS) if not c[3]],
                                                                   restrito=True).exists())
cc, cp = Client(), Client()
cc.force_login(chefe)
cp.force_login(consultor)
pol = itens[0]
t('o consultor não abre a política comercial', cp.get(f'/assistente/novidades/conteudo/{pol.pk}/').status_code == 404)
t('o SUPERADMIN abre', cc.get(f'/assistente/novidades/conteudo/{pol.pk}/').status_code == 200)
t('o consultor não acha na busca', 'Política Comercial' not in cp.get('/assistente/novidades/?q=margem').content.decode())
t('o consultor abre o procedimento operacional', cp.get(f'/assistente/novidades/conteudo/{itens[5].pk}/').status_code == 200)

print('\n== VShow: só o mais recente ==')
for n, (link, ordem) in enumerate([('https://stream.mux.com/zz.m3u8', 0),
                                   (vr.URL_VSHOW.replace('vshow.terra', 'www.conteudosvivo') + '#/categoria/vshow/post/vshow-t03-e21', 1),
                                   ('https://www.conteudosvivo.com.br/_sys/portal/#/categoria/vshow/post/vshow-t03-e17', 2)]):
    BannerConteudo.objects.create(robo=vivo, tipo=BannerConteudo.PAUTA, chave=f'p{n}', titulo=f'{1336 - n}.jpg', link=link,
                                  ordem=ordem, imagem=f'zz/{n}.jpg')
outra = BannerConteudo.objects.create(robo=vivo, tipo=BannerConteudo.PAUTA, chave='p9', titulo='outro.jpg', ordem=5,
                                      link='https://www.conteudosvivo.com.br/_sys/portal/#/categoria/movel/post/zz-outro',
                                      imagem='zz/9.jpg')
BannerConteudo.objects.create(robo=vivo, tipo=BannerConteudo.INFORMATIVO, chave='i1', titulo='info.jpg', ordem=0,
                              link='https://www.conteudosvivo.com.br/_sys/portal/#/categoria/vshow/post/vshow-t03-e10',
                              imagem='zz/i.jpg')
for nome, u in (('consultor', consultor), ('SUPERADMIN', chefe)):
    lista = vr.banners_para_tela(u, (BannerConteudo.INFORMATIVO, BannerConteudo.PAUTA))
    pauta = [b for b in lista if b.tipo == BannerConteudo.PAUTA]
    vshows = [b.chave for b in lista if vr._e_vshow(b)]
    t(f'um VShow por bloco, o primeiro do portal ({nome})', vshows == ['i1', 'p0'], vshows)
    t(f'o banner de outro assunto continua ({nome})', outra.pk in [b.pk for b in pauta])
t('a imagem do VShow mais antigo continua abrindo pelo endereço dela',
  bool(vr.banners_para_tela(consultor, pk=BannerConteudo.objects.get(chave='p2').pk)))
h = cp.get('/assistente/novidades/').content.decode()
t('na tela, um link para o site do VShow em cada bloco', h.count(f'href="{vr.URL_VSHOW}"') == 2, h.count(f'href="{vr.URL_VSHOW}"'))

print('\n== carrossel: arte antiga sai ==')
from datetime import date, timedelta  # noqa: E402

HOJE = date.today()
ROTA = 'https://www.conteudosvivo.com.br/_sys/portal/#/categoria/movel/post/'
BannerConteudo.objects.all().delete()


def materia(slug, titulo, dias, **k):
    return ItemConteudo.objects.create(robo=vivo, chave=f'categoria/movel/post/{slug}', titulo=titulo, secao='Móvel', categoria='Móvel',
                                       conteudo='Texto.', publicado_em=HOJE - timedelta(days=dias), extra={'imagem': 'zz/capa.jpg'}, **k)


def arte(chave, slug):
    return BannerConteudo.objects.create(robo=vivo, tipo=BannerConteudo.PRINCIPAL, chave=chave, titulo=f'{chave}.jpg',
                                         link=ROTA + slug if slug else '', ordem=1, imagem=f'zz/{chave}.jpg')


de, ate = HOJE - timedelta(days=20), HOJE - timedelta(days=2)
nova = materia('zz-nova', 'Oferta nova da ZZ', 3)
materia('zz-velha', 'Oferta velha da ZZ', 45)
materia('zz-encerrada', 'Oferta encerrada da ZZ', 5, vigente=False)
materia('zz-vencida', 'Oferta vencida da ZZ', 5, vigencia_fim=HOJE - timedelta(days=1))
velha = arte('velha', 'zz-velha')
for ch, slug in (('nova', 'zz-nova'), ('encerrada', 'zz-encerrada'), ('vencida', 'zz-vencida'), ('semdata', ''),
                 ('periodo', f'promo-{de:%d%m%Y}-a-{ate:%d%m%Y}'), ('valendo', f'promo-{de:%d%m%Y}-a-{HOJE + timedelta(days=5):%d%m%Y}')):
    arte(ch, slug)
for nome, u in (('consultor', consultor), ('SUPERADMIN', chefe)):
    vistos = {b.chave for b in vr.banners_para_tela(u, (BannerConteudo.PRINCIPAL,))}
    t(f'ficam só a recente, a que está valendo e a sem data ({nome})', vistos == {'nova', 'valendo', 'semdata'}, vistos)
t('a imagem antiga continua abrindo pelo endereço dela', [b.chave for b in vr.banners_para_tela(consultor, pk=velha.pk)] == ['velha'])
materia('zz-dono', 'Ação de Natal ZZ - Proprietários', 2)
materia('zz-loja', 'Ação de Natal ZZ - Parceiro Lojas', 1)
topo = vr.banners_para_tela(chefe, (BannerConteudo.PRINCIPAL,))
roda = [i.titulo for i in vr._carrossel(ItemConteudo.objects.filter(robo=vivo, chave__contains='/movel/'), topo)]
t('matéria com mais de 30 dias não entra no carrossel', 'Oferta velha da ZZ' not in roda, roda)
t('a que já é banner não se repete', nova.titulo not in roda, roda)
t('o mesmo assunto para dois públicos aparece uma vez', sum('Natal ZZ' in x for x in roda) == 1, roda)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
