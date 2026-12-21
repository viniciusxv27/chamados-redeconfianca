"""/assistente/novidades/ com cara de blog (inspirado no portal do Conteúdos Vivo).

Pedido de 21/12/2026 (com print): "em /assistente/novidades/ deve ter o layout inspirado na imagem enviada, a
estrutura deve ser tipo um blogzin assim". Na imagem: carrossel de destaques no topo, fileira de atalhos por seção,
blocos de matérias por assunto (capa com a etiqueta da seção, título e resumo) e, na lateral, o atalho da Tabela de
Preços e a lista "Mais recentes".

Banco descartável (sqlite) com dados inventados; nada sai para o Conteúdos Vivo nem para o Trade Marketing.
"""
import os
import pathlib
import re
import sys
import tempfile
from datetime import timedelta

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-nvblog-'))
(PASTA / 'zz_nvblog_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-nvblog'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-nvblog-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_nvblog_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')
os.environ['RC_SEM_TAREFAS_DIARIAS'] = '1'
django.setup()
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)
from django.core.cache import caches  # noqa: E402
from django.utils import timezone  # noqa: E402

from assistente import robo_conteudos as rc, views_robo as vr  # noqa: E402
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


def limpar_caches():
    for nome in ('default', 'local'):
        caches[nome].clear()


def novo(username, **kw):
    u = User.objects.create(username=username, email=f'{username}@zz.local', first_name=username.title(),
                            hierarchy=kw.pop('hierarchy', 'PADRAO'), **kw)
    u.set_password('zz-senha-local')
    u.save()
    return u


chefe = novo('zz_chefe', hierarchy='SUPERADMIN')
consultor = novo('zz_consultor')
vivo, trade = rc.robo(rc.VIVO), rc.robo(rc.TRADE)
agora = timezone.now()
hoje = timezone.localdate()
n_item = 0


def nov(titulo, secao, horas_atras, tipo=Novidade.NOVO, robo=None, destaque=False, restrita=False, fim=None,
        resumo=None):
    global n_item
    n_item += 1
    quando = agora - timedelta(hours=horas_atras)
    # desde o espelho (21/12/2026) a lista é de conteúdos: a ordem é a da publicação na fonte, e o encerrado sai
    item = ItemConteudo.objects.create(robo=robo or vivo, chave=f'zz/{n_item}', titulo=titulo, secao=secao,
                                       resumo=resumo or f'Resumo de {titulo}.', vigencia_fim=fim, restrito=restrita,
                                       link=f'https://zz.invalid/{n_item}', primeira_vez_em=quando,
                                       vigente=False if tipo == Novidade.ENCERRADO else None)
    return Novidade.objects.create(item=item, tipo=tipo, titulo=titulo, secao=secao, resumo=item.resumo,
                                   destaque=destaque, restrita=restrita, publicada_em=agora - timedelta(hours=horas_atras))


# Aparelhos: 5 (o bloco mostra só 4); Ofertas Vigentes: 2; Outros: 1; Se Liga: 1 em destaque; 1 encerrada.
# Desde 21/12/2026 o Trade Marketing Leste tem página própria: o material do Trade não entra em Novidades.
ap = [nov(f'Aparelho zz {i}', 'Aparelhos', 10 + i) for i in range(5)]
of1 = nov('Tech Ofertas zz Natal', 'Ofertas Vigentes', 2, fim=hoje + timedelta(days=5))
of2 = nov('Ofertas zz de janeiro', 'Ofertas Vigentes', 30, fim=hoje + timedelta(days=20))
tv = nov('Argumentário de Vivo TV zz', 'Outros', 3)
do_trade = nov('Lâmina zz do Trade', 'Lâmina de ofertas', 1.5, robo=trade)
liga = nov('Se Liga zz: mudança no MN', 'Se Liga', 40, destaque=True)
fim = nov('Campanha zz encerrada', 'IC6 Bonificações e Campanhas', 1, tipo=Novidade.ENCERRADO)
segredo = nov('Fator zz da revenda', 'IC6 Bonificações e Campanhas', 0.5, restrita=True)

cc, cv = Client(), Client()
cc.force_login(chefe)
cv.force_login(consultor)


def pagina(cliente, url='/assistente/novidades/'):
    limpar_caches()
    r = cliente.get(url)
    return r.status_code, r.content.decode()


def trecho(html, id_):
    """O HTML do elemento com esse id (até o fechamento do mesmo nível, pelo marcador de fim)."""
    i = html.find(f'id="{id_}"')
    if i < 0:
        return ''
    j = html.find(f'<!-- /{id_} -->', i)
    return html[i:j if j > 0 else i + 8000]


print('\n== Ícone e capa de cada seção ==')
t('Aparelhos ganha o ícone de celular', vr.icone_da_secao('Aparelhos') == 'fa-mobile-screen-button')
t('IC1 Serviços ganha o ícone de atendimento', vr.icone_da_secao('IC1 Serviços') == 'fa-headset')
t('Ofertas Vigentes e Lâmina de ofertas ganham etiqueta', vr.icone_da_secao('Ofertas Vigentes') == 'fa-tags'
  and vr.icone_da_secao('Lâmina de ofertas') == 'fa-tags')
t('seção genérica olha o título (Vivo TV)', vr.icone_da_secao('Outros', 'Argumentário de Vivo TV') == 'fa-tv')
t('sem pista nenhuma, ícone de jornal', vr.icone_da_secao('Outros', 'Material zz') == 'fa-newspaper')
t('a cor da capa é sempre a mesma para a mesma seção', vr.capa_da_secao('Aparelhos') == vr.capa_da_secao('Aparelhos')
  and vr.capa_da_secao('Aparelhos') in {'nv-capa-1', 'nv-capa-2', 'nv-capa-3', 'nv-capa-4'})

print('\n== Página inicial do blog ==')
st, html = pagina(cv)
t('abre', st == 200)
t('sem comentário do Django vazando', '{#' not in html and '#}' not in html)
hero = trecho(html, 'nvHero')
t('tem o carrossel de destaques no topo', bool(hero) and html.index('id="nvHero"') < html.index('id="nvSecoes"'))
slides = re.findall(r'class="nv-slide[ "]', hero)
t('com até 5 slides', 1 <= len(slides) <= 5, len(slides))
t('o destaque vem primeiro', hero.find('Se Liga zz') > -1 and hero.find('Se Liga zz') < hero.find('Tech Ofertas zz'))
t('a encerrada não vai para o carrossel', 'Campanha zz encerrada' not in hero)
t('cada slide tem "Saiba mais" para o conteúdo', f'/assistente/novidades/conteudo/{liga.item_id}/' in hero
  and 'Saiba mais' in hero)
t('setas e bolinhas do carrossel', 'nvHeroAnt' in hero and 'nvHeroProx' in hero and 'nv-ponto' in hero)
t('o carrossel não roda sozinho para quem pediu menos movimento', 'prefers-reduced-motion' in html)

secoes = trecho(html, 'nvSecoes')
t('fileira de atalhos por seção logo abaixo', bool(secoes))
t('Aparelhos (a seção com mais novidades) vem primeiro',
  secoes.find('Aparelhos') > -1 and secoes.find('Aparelhos') < secoes.find('Ofertas Vigentes'))
t('cada atalho filtra a seção', '?secao=Aparelhos' in secoes and '?secao=Ofertas%20Vigentes' in secoes)
t('com a quantidade', re.search(r'Aparelhos.{0,200}?>5<', secoes, re.S) is not None)
t('o consultor não conta a restrita (e a encerrada fica no filtro dela)', 'Fator zz' not in html and 'IC6' not in secoes)

blocos = trecho(html, 'nvBlocos')
t('blocos de matérias por assunto', 'nv-bloco' in blocos)
bl_ap = blocos[blocos.find('data-secao="Aparelhos"'):]
bl_ap = bl_ap[:bl_ap.find('</section>')]
t('o bloco de Aparelhos mostra 4 e tem "Ver todas"', bl_ap.count('class="nv-post') == 4 and 'Ver todas (5)' in bl_ap,
  bl_ap.count('class="nv-post'))
t('o bloco mais recente vem antes', -1 < blocos.find('data-secao="Ofertas Vigentes"') < blocos.find('data-secao="Outros"')
  < blocos.find('data-secao="Aparelhos"') and 'data-secao="IC6' not in blocos)
t('cada matéria tem capa com a etiqueta da seção e o ícone', 'nv-capa' in bl_ap and 'nv-etiqueta' in bl_ap
  and 'fa-mobile-screen-button' in bl_ap)
t('título e resumo na matéria', 'Aparelho zz 0' in bl_ap and 'Resumo de Aparelho zz 0.' in bl_ap)

lateral = trecho(html, 'nvLateral')
t('lateral com "Mais recentes"', 'Mais recentes' in lateral)
recentes = trecho(html, 'nvRecentes')
ordem = [recentes.find(x) for x in ('Tech Ofertas zz', 'Argumentário de Vivo TV zz', 'Aparelho zz 0')]
t('na ordem de publicação', -1 < ordem[0] < ordem[1] < ordem[2], ordem)
t('no máximo 6', recentes.count('class="nv-recente') == 6, recentes.count('class="nv-recente'))
acaba = trecho(html, 'nvAcaba')
t('"Acaba em breve" com a vigência que termina em até 7 dias', 'Tech Ofertas zz' in acaba
  and 'Ofertas zz de janeiro' not in acaba)
t('caixa para perguntar ao Confi.IA', '/assistente/conhecimento/' in lateral and 'Confi.IA' in lateral)
t('o consultor sem acesso a Vendas não vê a Tabela de Preços', '/vendas/precos/' not in lateral)
t('selos de tipo para filtrar', all(f'?tipo={k}' in lateral for k in ('NOVO', 'ATUALIZADO', 'FUTURO', 'ENCERRADO')))

st, html_c = pagina(cc)
t('o SUPERADMIN vê a Tabela de Preços na lateral', '/vendas/precos/' in trecho(html_c, 'nvLateral'))
t('e a restrita, com o selo', 'Fator zz da revenda' in html_c and 'Só SUPERADMIN' in html_c)

print('\n== Lista (seção, busca, todas) ==')
st, html = pagina(cv, '/assistente/novidades/?secao=Aparelhos')
t('a seção abre como lista', st == 200 and 'id="nvLista"' in html and 'id="nvHero"' not in html)
t('com o nome da seção no título', re.search(r'<h2[^>]*>\s*Aparelhos', html) is not None)
t('as 5 matérias da seção', trecho(html, 'nvLista').count('class="nv-post') == 5)
t('o atalho da seção fica marcado', re.search(r'aria-current="page"[^>]*>\s*<i[^>]*></i>\s*<span[^>]*>Aparelhos',
                                              trecho(html, 'nvSecoes')) is not None)
t('sem "Mais recentes" na lista filtrada', 'id="nvRecentes"' not in html)
st, html = pagina(cv, '/assistente/novidades/?ver=todas')
t('o Trade fica na página dele, fora de Novidades', 'Lâmina zz do Trade' not in html)
t('"todas" lista tudo o que está valendo para o consultor', trecho(html, 'nvLista').count('class="nv-post') == 9,
  trecho(html, 'nvLista').count('class="nv-post'))
st, html = pagina(cv, '/assistente/novidades/?tipo=ENCERRADO')
t('a encerrada aparece no filtro Encerrado', 'Campanha zz encerrada' in trecho(html, 'nvLista'))
st, html = pagina(cv, '/assistente/novidades/?q=zz+Natal')
t('a busca acha pelo título', 'Tech Ofertas zz Natal' in trecho(html, 'nvLista')
  and 'Aparelho zz 1' not in trecho(html, 'nvLista'))

print('\n== A matéria (detalhe) ==')
st, html = pagina(cv, f'/assistente/novidades/{of1.pk}/')
t('abre', st == 200)
t('com a capa e a etiqueta da seção', 'nv-capa' in html and 'nv-etiqueta' in html and 'Ofertas Vigentes' in html)
t('e a lateral com "Mais recentes"', 'id="nvRecentes"' in html)
t('continua com "Perguntar ao assistente"', 'Perguntar ao assistente' in html)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
