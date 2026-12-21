"""PDF aberto na página e a página do Trade Marketing Leste em /assistente/novidades/ (21/12/2026).

Pedido: "Esses que redirecionam para um pdf, não precisa vir o texto, somente o link para abrir o pdf, ou se possível,
fazer um esquema para abrir o pdf dentro dele / O que for do trademarketing leste, adicionar uma página separada,
adicionar um botão acima da Confi.IA escrita Trademarketing Leste".

O que vale:
* o texto tirado do PDF (anexo do Conteúdos Vivo ou arquivo PDF do Trade) não aparece mais na página: o PDF abre ali
  mesmo (leitor na página, botão "Abrir o PDF" e "Baixar"); o link do texto da matéria para o PDF leva ao leitor da
  própria página; enquanto o robô ainda não guardou o arquivo, aparece o aviso de que ele vem na próxima leitura. O
  texto continua na busca e no Confi.IA. Arquivo que não é PDF (PowerPoint, Word, Excel) segue com o texto lido;
* o Trade Marketing Leste tem a página dele (/assistente/novidades/trade-marketing/), com seções, territórios, busca e
  a mesma lateral; Novidades fica com o Conteúdos Vivo; a lateral (e o topo) ganham o botão "Trademarketing Leste" acima
  do Confi.IA; o tópico do Trade volta para a página do Trade.

Banco descartável (sqlite) e armazenamento em pasta temporária: nada sai para a internet, ninguém entra em portal nenhum.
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

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-pdftrade-'))
(PASTA / 'zz_pdftrade_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pdftrade'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pdftrade-2'}},
}}
""")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_pdftrade_settings'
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

from assistente import conteudos_vivo as cv, espelho as esp, robo_conteudos as rc, trade_marketing as tmk  # noqa: E402,E501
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



from django.utils.html import escape  # noqa: E402


def novo(username, **kw):
    return User.objects.create(username=username, email=f'{username}@zz.local', first_name=username.title(),
                               hierarchy=kw.pop('hierarchy', 'PADRAO'), **kw)


chefe, consultor = novo('zz_chefe', hierarchy='SUPERADMIN'), novo('zz_consultor')
cc, cv_ = Client(), Client()
cc.force_login(chefe)
cv_.force_login(consultor)
vivo, trade = rc.robo(rc.VIVO), rc.robo(rc.TRADE)
hoje = timezone.localdate()
PDF = b'%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF'
a_pdf = esp.guardar_arquivo(PDF, 'Regulamento zz.pdf')
a_pdf2 = esp.guardar_arquivo(PDF + b'%2', 'Tabela zz.pdf')
n_ch = 0


def item(robo, titulo, secao, conteudo, **kw):
    global n_ch
    n_ch += 1
    kw.setdefault('publicado_em', hoje - timedelta(days=n_ch % 5))
    return ItemConteudo.objects.create(robo=robo, chave=kw.pop('chave', f'zz/post/zz-{n_ch}'), titulo=titulo,
                                       secao=secao, conteudo=conteudo, resumo=kw.pop('resumo', f'Resumo {titulo}.'),
                                       **kw)


TEXTO_PDF = 'REGULAMENTO ZZ DA ACAO 1. DA ACAO: a presente acao zzpalavraunica vale ate 31/12.'
v_sem = item(vivo, 'Ação zz sem o PDF guardado', 'Alavancas Comerciais',
             'Ação zz sem o PDF guardado\nConteúdos Vivo · Alavancas Comerciais\n\nCorpo da matéria zz.\n\n'
             f'### Anexo 53599\n{TEXTO_PDF}',
             link='https://www.conteudosvivo.com.br/_sys/portal/#/zz/post/zz-a',
             extra={'anexos': ['https://apisunr.before.com.br/api/v1/revista-online/arquivo/download/53599']})
v_com = item(vivo, 'Ação zz com o PDF guardado', 'Alavancas Comerciais',
             'Ação zz com o PDF guardado\nConteúdos Vivo · Alavancas Comerciais\n\nClique e baixe zz.\n\n'
             f'### Anexo Regulamento zz.pdf\n{TEXTO_PDF}\n\n### Anexo Tabela zz.pdf\nTABELA ZZ DO PDF',
             html=f'<p>Corpo html zz. <a href="#" data-anexo="{a_pdf["sha"]}">Baixe o regulamento</a></p>',
             extra={'arquivos': [dict(a_pdf, origem='x1'), dict(a_pdf2, origem='x2')], 'espelho': 1})
t_pdf = item(trade, 'Lâmina zz PDF', 'Lâmina de ofertas', f'Lâmina zz PDF\nCategoria: Lâmina\n\n{tmk.MARCA_PDF}\n'
             'TEXTO ZZ DA LAMINA', extra={'formato': 'PDF', 'territorio': 'Espírito Santo', 'canal': 'Todos os Canais',
                                          'arquivo': dict(a_pdf, origem='y1')})
t_falta = item(trade, 'Template zz PDF sem arquivo', 'Enxoval Território',
               f'Template zz\n\n{tmk.MARCA_PDF}\nTEXTO ZZ DO TEMPLATE', extra={'formato': 'PDF',
                                                                              'territorio': 'Grande Rio',
                                                                              'canal': 'Revenda'})
t_ppt = item(trade, 'Apresentação zz PPTX', 'Enxoval Território', f'Apresentação zz\n\n{tmk.MARCA_PDF}\nSLIDE ZZ DO PPTX',
             extra={'formato': 'PPTX', 'territorio': 'Espírito Santo', 'canal': 'Loja Própria, Revenda'})
t_restrito = item(trade, 'Campanha zz restrita', 'Mural', 'Campanha zz', restrito=True,
                  extra={'territorio': 'Rio Litoral'})
v_fator = item(vivo, 'Oferta zz com fator', 'Fixa', 'Oferta zz com fator\nConteúdos Vivo · Fixa\n\nLinha boa zz.\n'
               'O fator da loja é 1,2.\n\n### Anexo 777\nTEXTO ZZ DO PDF COM FATOR',
               extra={'anexos': ['https://apisunr.before.com.br/api/v1/revista-online/arquivo/download/777']})


def pagina(c, url):
    r_ = c.get(url, HTTP_HOST='localhost')
    return r_.status_code, r_.content.decode()


def trecho(html, ident):
    i = html.find(f'id="{ident}"')
    if i < 0:
        return ''
    j = html.find(f'<!-- /{ident} -->', i)
    return html[i:j if j > 0 else i + 20000]


def url(i):
    return f'/assistente/novidades/conteudo/{i.pk}/'


print('\n== PDF: abre na página, sem o texto ==')
st, html = pagina(cv_, url(v_com))
t('a página abre', st == 200, st)
t('o texto tirado do PDF não aparece', 'zzpalavraunica' not in html and 'TABELA ZZ DO PDF' not in html)
t('o texto da matéria continua', 'Corpo html zz.' in html)
sha12 = a_pdf['sha'][:12]
t('o PDF abre no leitor da página', f'data-com-pdf="{url(v_com)}arquivo/{a_pdf["sha"]}/?ver=1"' in html)
t('cada PDF anexo tem o leitor dele (aberto o primeiro)', html.count('data-com-pdf=') == 2
  and re.search(r'<details class="nv-anexo-ver"[^>]*open', html))
t('o link da matéria para o PDF leva ao leitor da página', re.search(
    rf'<a href="#nvPdf-{sha12}"[^>]*>Baixe o regulamento</a>', html) and f'id="nvPdf-{sha12}"' in html,
  re.findall(r'<a href="[^"]*"[^>]*>Baixe o regulamento', html))
t('e tem "Abrir o PDF" (outra aba) e "Baixar"', re.search(rf'href="{url(v_com)}arquivo/{a_pdf["sha"]}/\?ver=1"'
                                                        r'[^>]*target="_blank"', html) and 'Baixar' in html)
t('sem o "Texto do anexo"', 'Texto do anexo' not in html)

st, html = pagina(cv_, url(v_sem))
t('PDF que o robô ainda não guardou: sem o texto também', 'zzpalavraunica' not in html and 'Texto do anexo' not in html)
t('e o aviso de que o PDF abre aqui depois da próxima leitura', 'id="nvPdfPendente"' in html
  and 'próxima leitura' in trecho(html, 'nvPdfPendente'), trecho(html, 'nvPdfPendente')[:300])
t('com o link para ver na fonte', 'Ver no Conteúdos Vivo' in html)
t('o endereço da API (que pede login) não vira link', 'arquivo/download/53599' not in html)
st, html = pagina(cv_, '/assistente/novidades/?q=zzpalavraunica')
t('o texto do PDF continua achável na busca', 'Ação zz sem o PDF guardado' in trecho(html, 'nvLista'))

st, html = pagina(cv_, url(v_fator))
t('conteúdo com fator (anexos só do SUPERADMIN): sem texto do PDF e sem aviso para o consultor',
  'TEXTO ZZ DO PDF' not in html and 'nvPdfPendente' not in html)

st, html = pagina(cv_, url(t_pdf))
t('Trade em PDF: o leitor na página, sem o texto', 'TEXTO ZZ DA LAMINA' not in html
  and f'data-com-pdf="{url(t_pdf)}arquivo/{a_pdf["sha"]}/?ver=1"' in html and 'Texto do arquivo' not in html)
t('com "Abrir o PDF"', re.search(r'target="_blank"[^>]*>\s*<i class="fas fa-up-right-from-square"></i>\s*Abrir o PDF',
                                 html) or 'Abrir o PDF' in trecho(html, 'nvArquivo'))
st, html = pagina(cv_, url(t_falta))
t('Trade em PDF ainda sem o arquivo: sem o texto e com o aviso', 'TEXTO ZZ DO TEMPLATE' not in html
  and 'id="nvPdfPendente"' in html)
st, html = pagina(cv_, url(t_ppt))
t('PowerPoint segue com o texto lido', 'SLIDE ZZ DO PPTX' in html and 'nvPdfPendente' not in html)

print('\n== POP: o texto principal e só o link para abrir a POP ==')
# Pedido (21/12/2026): "Por exemplo nas pops, pode trazer somente o link para abrir a pop e mantendo o texto principal
# da página somente".
pop_com = item(vivo, 'POP - Vivo zz Satélite', 'POP', 'POP - Vivo zz Satélite\nConteúdos Vivo · POP\n\nTexto principal da '
               'POP zz.\n\n### Anexo 1\nTEXTO ZZ DO DOCUMENTO DA POP\n\n### Anexo 2\nTEXTO ZZ DO LINK RELACIONADO',
               html=f'<p>Texto principal da POP zz. <a href="#" data-anexo="{a_pdf["sha"]}">POP - Vivo zz V.01</a></p>'
                    f'<p>Links Relacionados: <a href="#" data-anexo="{a_pdf2["sha"]}">Registro zz de Protocolo</a></p>',
               link='https://www.conteudosvivo.com.br/_sys/portal/#/pop/post/pop-zz',
               extra={'arquivos': [dict(a_pdf, origem='p1'), dict(a_pdf2, origem='p2')], 'espelho': 1,
                      'anexos': ['https://zz.invalid/1', 'https://zz.invalid/2']})
pop_sem = item(vivo, 'POP - GSS zz', 'POP', 'POP - GSS zz\nConteúdos Vivo · POP\n\nTexto principal do GSS zz.\n\n'
               '### Anexo 3\nTEXTO ZZ DO GSS', link='https://www.conteudosvivo.com.br/_sys/portal/#/pop/post/pop-gss-zz',
               extra={'anexos': ['https://zz.invalid/3']})
st, html = pagina(cv_, url(pop_com))
t('POP: a página abre com o texto principal', st == 200 and 'Texto principal da POP zz.' in html, st)
t('sem o texto dos anexos', 'TEXTO ZZ DO DOCUMENTO' not in html and 'TEXTO ZZ DO LINK' not in html)
t('sem leitor embutido, lista de anexos nem aviso', 'data-com-pdf=' not in html and 'id="nvAnexos"' not in html
  and 'nvPdfPendente' not in html)
abrir = re.search(r'<a [^>]*id="nvAbrirPop"[^>]*>', html)
t('um botão "Abrir a POP" que abre o documento da POP em outra aba', abrir and
  f'href="{url(pop_com)}arquivo/{a_pdf["sha"]}/?ver=1"' in abrir.group(0) and 'target="_blank"' in abrir.group(0)
  and 'Abrir a POP' in html, abrir and abrir.group(0))
t('o link do texto para outro documento abre o PDF em outra aba', re.search(
    rf'<a href="{url(pop_com)}arquivo/{a_pdf2["sha"]}/\?ver=1" target="_blank"[^>]*>Registro zz de Protocolo', html),
  re.findall(r'<a [^>]*>Registro zz', html))
st, html = pagina(cv_, url(pop_sem))
abrir = re.search(r'<a [^>]*id="nvAbrirPop"[^>]*>', html)
t('POP sem o arquivo guardado: o botão abre a POP no Conteúdos Vivo', abrir and
  f'href="{pop_sem.link}"' in abrir.group(0) and 'Abrir a POP no Conteúdos Vivo' in html, abrir and abrir.group(0))
t('com o texto principal, sem o texto do anexo e sem aviso', 'Texto principal do GSS zz.' in html
  and 'TEXTO ZZ DO GSS' not in html and 'nvPdfPendente' not in html)
t('sem repetir o "Ver no Conteúdos Vivo" lá embaixo', 'Ver no Conteúdos Vivo' not in html)
st, html = pagina(cv_, url(v_sem))
t('conteúdo que não é POP segue como antes (aviso do PDF)', 'id="nvPdfPendente"' in html and 'nvAbrirPop' not in html)

print('\n== Página do Trade Marketing Leste ==')
URL_TRADE = '/assistente/novidades/trade-marketing/'
st, html = pagina(cv_, URL_TRADE)
lista = trecho(html, 'nvTrade')
t('a página abre', st == 200 and 'Trade Marketing' in html and 'Leste' in html, st)
t('lista os materiais do Trade', all(x.titulo in lista for x in (t_pdf, t_falta, t_ppt)), lista[:300])
t('e só eles', v_com.titulo not in lista and v_sem.titulo not in lista)
t('o restrito fica fora para o consultor', t_restrito.titulo not in html)
st, html_c = pagina(cc, URL_TRADE)
t('o SUPERADMIN vê o restrito', t_restrito.titulo in trecho(html_c, 'nvTrade'))
t('atalhos por seção com a quantidade', re.search(r'Enxoval Território</span><span class="nv-sec-n">2<', html), '')
t('e por território', 'href="?territorio=Esp%C3%ADrito%20Santo"' in html and 'Grande Rio' in html,
  re.findall(r'territorio=[^"]*', html)[:5])
st, html = pagina(cv_, URL_TRADE + '?territorio=Grande%20Rio')
t('filtra por território', t_falta.titulo in trecho(html, 'nvTrade') and t_pdf.titulo not in trecho(html, 'nvTrade'))
st, html = pagina(cv_, URL_TRADE + '?secao=L%C3%A2mina%20de%20ofertas')
t('filtra por seção', t_pdf.titulo in trecho(html, 'nvTrade') and t_ppt.titulo not in trecho(html, 'nvTrade'))
st, html = pagina(cv_, URL_TRADE + '?q=SLIDE%20ZZ')
t('busca no Trade', t_ppt.titulo in trecho(html, 'nvTrade') and t_pdf.titulo not in trecho(html, 'nvTrade'))
lat = trecho(pagina(cv_, URL_TRADE)[1], 'nvLateral')
t('a lateral do Trade mostra os recentes do Trade', t_pdf.titulo in lat and v_com.titulo not in lat)
t('e a busca da lateral procura no Trade', f'action="{URL_TRADE}"' in lat)

print('\n== Novidades fica com o Conteúdos Vivo; botão do Trade acima do Confi.IA ==')
st, html = pagina(cv_, '/assistente/novidades/')
t('Novidades não mistura o Trade', t_pdf.titulo not in html and 'Lâmina de ofertas' not in html
  and v_com.titulo in html)
st, html = pagina(cv_, '/assistente/novidades/?ver=todas')
t('nem na lista inteira', t_pdf.titulo not in trecho(html, 'nvLista') and v_com.titulo in trecho(html, 'nvLista'))
r_ = cv_.get('/assistente/novidades/?fonte=TRADE_MARKETING&q=zz', HTTP_HOST='localhost')
t('o filtro antigo do Trade leva à página nova', r_.status_code == 302 and r_['Location'].startswith(URL_TRADE)
  and 'q=zz' in r_['Location'], (r_.status_code, r_.get('Location')))
for nome, caminho in (('Novidades', '/assistente/novidades/'), ('tópico do Vivo', url(v_com)),
                      ('Trade', URL_TRADE)):
    st, html = pagina(cv_, caminho)
    lat = trecho(html, 'nvLateral')
    i_trade, i_confi = lat.find('Trademarketing Leste'), lat.find('Confi.IA')
    t(f'{nome}: botão "Trademarketing Leste" logo acima do Confi.IA', -1 < i_trade < i_confi
      and f'href="{URL_TRADE}"' in lat[max(0, i_trade - 300):i_trade], (i_trade, i_confi))
st, html = pagina(cv_, URL_TRADE)
t('na página do Trade o botão fica marcado', re.search(r'href="' + URL_TRADE + r'"[^>]*aria-current="page"', html))
st, html = pagina(cv_, '/assistente/novidades/')
t('o topo de Novidades também tem o botão (antes do Confi.IA)', -1 < html.find('Trademarketing Leste')
  < html.find('fa-wand-magic-sparkles"></i>Confi.IA'))
st, html = pagina(cv_, url(t_pdf))
t('o tópico do Trade volta para a página do Trade', re.search(r'href="' + URL_TRADE + r'"[^>]*>\s*<i class="fas '
                                                              r'fa-arrow-left', html))
t('e a lateral dele mostra o Trade', t_falta.titulo in trecho(html, 'nvLateral'))
st, html = pagina(cv_, url(v_com))
t('o tópico do Vivo volta para Novidades', re.search(r'href="/assistente/novidades/"[^>]*>\s*<i class="fas '
                                                     r'fa-arrow-left', html))
t('e a lateral dele não mistura o Trade', t_pdf.titulo not in trecho(html, 'nvLateral'))

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
