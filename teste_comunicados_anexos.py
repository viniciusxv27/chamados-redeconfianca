"""/communications/create/: anexar PDF e vídeo, além de imagem (18/11/2026); Word e Excel (09/12/2026).

Pedido: "Precisa dar para anexar PDF e a visualização ser correta como imagem ou video".
Pedido (09/12/2026): "Implementar a funcionalidade de anexar arquivos aos comunicados ... PDF, Word,
Excel e imagens, com opção de visualização e download pelos usuários" — lista de anexos com ícone,
nome e tamanho, Visualizar (imagem/PDF na tela, prévia de docx/xlsx/csv) e Baixar, só para quem
pode ver o comunicado; extensão proibida e arquivo grande recusados no servidor.
Cobre: a tela aceita imagem/vídeo/PDF; o servidor confere tipo, tamanho e se o PDF é PDF
antes de criar o comunicado (arquivo recusado não deixa comunicado pela metade); o detalhe
e o feed mostram a imagem como <img>, o vídeo com player e o PDF pelo visualizador
(PDF.js lendo o arquivo pelo próprio portal); o anexo é servido inline; a API do app
separa imagens (carrossel) de vídeo/PDF (abrem no navegador).

Banco e arquivos descartáveis (sqlite, syncdb: nada toca o Postgres compartilhado nem o MinIO —
o storage é uma pasta temporária); cache LocMem antes do django.setup; WhatsApp e rede bloqueados.
"""
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import zipfile
from datetime import timedelta
from unittest import mock

import django

# Banco e arquivos descartáveis: a tabela das entregas e a coluna
# `exige_entrega` só existem no Postgres compartilhado depois do migrate, e o
# migrate é dele. O schema aqui sai direto dos models (`--run-syncdb`), como em
# qualquer outra sessão — nada toca o banco de verdade nem o MinIO.
PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-com-anexos-'))
(PASTA / 'zz_com_anexos_settings.py').write_text(f"""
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
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ca'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-ca-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_com_anexos_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.utils import timezone
from django.test.utils import setup_test_environment

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from django.contrib.auth import get_user_model
import requests

from communications import views as com_views
from communications.models import Communication, CommunicationImage, CommunicationRead

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def sem_rede(*a, **k):
    raise AssertionError('teste tentou sair para a rede')


for nome in ('get', 'post', 'request'):
    mock.patch.object(requests, nome, sem_rede).start()
whatsapp = mock.patch('communications.whatsapp.enviar_whatsapp_comunicado').start()

PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
       b'\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x35\x81\x84\x00\x00\x00\x00IEND\xaeB`\x82')
PDF = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n%%EOF\n'
MP4 = b'\x00\x00\x00\x18ftypmp42' + b'0' * 64


def docx_de_verdade(*paragrafos):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        corpo = ''.join(f'<w:p><w:r><w:t>{p}</w:t></w:r></w:p>' for p in paragrafos)
        z.writestr('word/document.xml', '<?xml version="1.0" encoding="UTF-8"?>'
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f'<w:body>{corpo}</w:body></w:document>')
    return buf.getvalue()


def xlsx_de_verdade():
    from openpyxl import Workbook
    livro = Workbook()
    aba = livro.active
    aba.title = 'Metas'
    aba.append(['Loja', 'Meta', 'Realizado'])
    aba.append(['Centro', 100, 87.5])
    aba.append(['Praia', 80, 91])
    livro.create_sheet('Vazia')
    buf = io.BytesIO()
    livro.save(buf)
    return buf.getvalue()


DOCX = docx_de_verdade('Regras da campanha', 'Vale de 1 a 31 de dezembro.')
XLSX = xlsx_de_verdade()
CSV = 'Loja;Vendas\nCentro;12\nSão Mateus;7\n'.encode('utf-8')


def arq(nome, conteudo, tipo):
    return SimpleUploadedFile(nome, conteudo, content_type=tipo)


chefe = User.objects.create_user(username='zzca.chefe', email='zzca.chefe@exemplo-teste.local',
                                 password='S3nha!teste', first_name='ZZ', last_name='Chefe',
                                 hierarchy='SUPERADMIN', is_superuser=True)
leitor = User.objects.create_user(username='zzca.leitor', email='zzca.leitor@exemplo-teste.local',
                                  password='S3nha!teste', first_name='ZZ', last_name='Leitor', hierarchy='PADRAO')
estranho = User.objects.create_user(username='zzca.estranho', email='zzca.estranho@exemplo-teste.local',
                                    password='S3nha!teste', first_name='ZZ', last_name='Estranho', hierarchy='PADRAO')
c = Client(); c.force_login(chefe)
cl = Client(); cl.force_login(leitor)
ce = Client(); ce.force_login(estranho)


def criar(titulo, *arquivos, **extra):
    dados = {'title': titulo, 'message': '<p>Corpo do comunicado</p>', 'recipients': [str(leitor.id)],
             'photos': list(arquivos)}
    dados.update(extra)
    return c.post('/communications/create/', dados, follow=True)


print('== TELA DE CRIAR ==')
html = c.get('/communications/create/').content.decode()
t('o campo aceita imagem, vídeo, PDF, Word e Excel', 'accept="image/*,video/*,application/pdf,.pdf,.doc,.docx,.xls,.xlsx,.csv' in html)
t('e diz os limites', 'PDF · 30 MB' in html and 'Vídeo · 100 MB' in html and 'Word · 20 MB' in html and 'Excel/CSV · 20 MB' in html)
t('no visual da home (rc-hero e animação)', 'rc-hero' in html and 'rc-sobe' in html and '.rc-hero {' in html)
for campo in ('name="title"', 'name="title_color"', 'name="message"', 'name="photos"', 'name="send_to_all"',
              'name="custom_group"', 'name="communication_groups"', 'name="recipients"', 'name="sender_group"',
              'name="is_pinned"', 'name="is_popup"', 'name="obrigatorio"', 'name="active_from"', 'name="active_until"',
              'id="message-editor"', 'onclick="rcAbrirLink()"', 'id="body_color_picker"'):
    t(f'criar mantém {campo}', campo in html)
t('sem comentário de template vazando', '{#' not in html and '{% comment' not in html)

print('\n== CRIAR COM IMAGEM, VÍDEO E PDF ==')
r = criar('ZZ com anexos', arq('foto.png', PNG, 'image/png'), arq('treino.mp4', MP4, 'video/mp4'),
          arq('Regulamento da campanha.pdf', PDF, 'application/pdf'), **{'caption-1': 'Vídeo do treino'})
com = Communication.objects.filter(title='ZZ com anexos').first()
t('o comunicado é criado', com is not None, r.status_code)
anexos = list(com.images.order_by('order')) if com else []
t('com os três anexos na ordem', [a.tipo for a in anexos] == ['imagem', 'video', 'pdf'], [a.tipo for a in anexos])
t('o PDF sem legenda leva o nome do arquivo', anexos and anexos[-1].caption == 'Regulamento da campanha', anexos and anexos[-1].caption)
t('a legenda escolhida fica no vídeo', len(anexos) > 1 and anexos[1].caption == 'Vídeo do treino')

print('\n== CRIAR COM WORD, EXCEL E CSV (09/12/2026) ==')
r = criar('ZZ documentos', arq('foto.png', PNG, 'image/png'), arq('Regras 2027.docx', DOCX, 'application/msword'),
          arq('Metas dezembro.xlsx', XLSX, 'application/vnd.ms-excel'), arq('vendas.csv', CSV, 'text/csv'),
          **{'caption-3': 'Vendas por loja'})
doc = Communication.objects.filter(title='ZZ documentos').first()
t('o comunicado com documentos é criado', doc is not None, r.status_code)
dl = list(doc.images.order_by('order')) if doc else []
t('quatro anexos: imagem + três documentos', [a.tipo for a in dl] == ['imagem', 'documento', 'documento', 'documento'],
  [a.tipo for a in dl])
t('guarda o nome original e o tamanho', [(a.nome_arquivo, a.tamanho) for a in dl[1:]] ==
  [('Regras 2027.docx', len(DOCX)), ('Metas dezembro.xlsx', len(XLSX)), ('vendas.csv', len(CSV))],
  [(a.nome_arquivo, a.tamanho) for a in dl])
t('o caminho no storage mantém a extensão', [a.extensao for a in dl] == ['.png', '.docx', '.xlsx', '.csv'])
t('nome na tela: legenda ou nome do arquivo', [a.nome for a in dl[1:]] == ['Regras 2027', 'Metas dezembro', 'Vendas por loja'],
  [a.nome for a in dl])
t('rótulo e ícone por tipo', [a.rotulo for a in dl] == ['Imagem', 'Word', 'Excel', 'CSV']
  and 'fa-file-word' in dl[1].icone and 'fa-file-excel' in dl[2].icone and 'fa-file-csv' in dl[3].icone)
t('carrossel × documentos', [a.tipo for a in doc.anexos_do_carrossel] == ['imagem'] and len(doc.anexos_documentos) == 3)

print('\n== ARQUIVO RECUSADO NÃO CRIA COMUNICADO ==')
for titulo, arquivo, trecho in (
        ('ZZ exe', arq('programa.exe', b'MZ\x90\x00', 'application/octet-stream'), 'não é um tipo aceito'),
        ('ZZ svg', arq('logo.svg', b'<svg onload="alert(1)"/>', 'image/svg+xml'), 'não é um tipo aceito'),
        ('ZZ html', arq('pagina.html', b'<script>alert(1)</script>', 'image/png'), 'não é um tipo aceito'),
        ('ZZ docx falso', arq('contrato.docx', b'<html>nao sou word</html>', 'application/msword'), 'não é um arquivo Word válido'),
        ('ZZ xls falso', arq('antiga.xls', b'PK\x03\x04 zip nao e xls', 'application/vnd.ms-excel'), 'não é um arquivo Excel válido'),
        ('ZZ csv binario', arq('dados.csv', b'a;b\x00\x01', 'text/csv'), 'não é um CSV de texto'),
        ('ZZ pdf falso', arq('falso.pdf', b'<html>nao sou pdf</html>', 'application/pdf'), 'não é um PDF válido'),
        ('ZZ vazio', arq('vazio.pdf', b'', 'application/pdf'), 'chegou vazio')):
    r = criar(titulo, arq('foto.png', PNG, 'image/png'), arquivo)
    t(f'{titulo}: recusa e explica', trecho in r.content.decode() and not Communication.objects.filter(title=titulo).exists())
with mock.patch.dict(com_views.LIMITE_DO_ANEXO, {'video': 32}):
    r = criar('ZZ video grande', arq('longo.mp4', MP4, 'video/mp4'))
t('vídeo acima do limite: recusa com o limite na mensagem',
  'o limite para vídeo é' in r.content.decode() and not Communication.objects.filter(title='ZZ video grande').exists())
with mock.patch.dict(com_views.LIMITE_DO_ANEXO, {'documento': 1024}):
    r = criar('ZZ planilha grande', arq('base.xlsx', XLSX, 'application/vnd.ms-excel'))
t('planilha acima do limite: recusa com o limite na mensagem',
  'o limite para Word/Excel é' in r.content.decode() and not Communication.objects.filter(title='ZZ planilha grande').exists(),
  len(XLSX))
r = criar('ZZ muitos', *[arq(f'f{i}.png', PNG, 'image/png') for i in range(21)])
t('mais de 20 anexos: recusa', 'Máximo de 20 anexos' in r.content.decode() and not Communication.objects.filter(title='ZZ muitos').exists())
t('nada recusado mandou WhatsApp', [ch.args[0] for ch in whatsapp.call_args_list] == ['ZZ com anexos', 'ZZ documentos'],
  whatsapp.call_args_list)

print('\n== DETALHE ==')
html = cl.get(f'/communications/{com.id}/').content.decode()
url_pdf = f'/communications/{com.id}/anexo/{anexos[2].id}/'
t('a imagem continua como <img>', f'src="{anexos[0].image.url}"' in html)
t('o vídeo tem player', '<video src="' + anexos[1].image.url + '" controls playsinline' in html)
t('o PDF vai para o visualizador pelo portal', f'data-com-pdf="{url_pdf}"' in html and 'Regulamento da campanha' in html)
t('o PDF não vira <img> quebrada', f'<img src="{anexos[2].image.url}"' not in html)
t('o detalhe mostra todas as páginas', 'data-so-primeira' not in html)
t('o script dos anexos entra uma vez', html.count('var PDFJS =') == 1, html.count('var PDFJS ='))

print('\n== LISTA DE ANEXOS NA LEITURA (09/12/2026) ==')
html = cl.get(f'/communications/{doc.id}/').content.decode()
t('a leitura tem a lista de anexos', 'data-rc-anexos' in html and 'Anexos <span' in html)
for a in dl:
    base = f'/communications/{doc.id}/anexo/{a.id}/'
    t(f'{a.nome}: nome, tamanho e Baixar', a.nome in html and a.tamanho_legivel in html and f'href="{base}?baixar=1"' in html,
      a.tamanho_legivel)
t('Visualizar: imagem na tela', f'data-tipo="imagem" data-url="/communications/{doc.id}/anexo/{dl[0].id}/"' in html)
t('Visualizar: prévia do docx, xlsx e csv',
  all(f'data-previa="/communications/{doc.id}/anexo/{a.id}/previa/"' in html for a in dl[1:]))
t('documento não vira slide vazio no carrossel', f'id="image-counter-{doc.id}"' not in html and html.count('flex-shrink-0 relative') == 1,
  html.count('flex-shrink-0 relative'))
html = cl.get(f'/communications/{com.id}/').content.decode()
t('o PDF também tem Visualizar pelo PDF.js', f'data-tipo="pdf" data-url="{f"/communications/{com.id}/anexo/{anexos[2].id}/"}"' in html)
t('a janela do Visualizar está no script dos anexos', 'data-anexo-ver' in html and 'function visualizar' in html)

print('\n== FEED DA HOME ==')
r = cl.get('/')
html = r.content.decode()
t('a home abre', r.status_code == 200, r.status_code)
def quadro(html, c):
    """O quadradinho do comunicado na grade."""
    m = re.search(rf'<a href="/communications/{c.id}/" class="ig-q.*?</a>', html, re.S)
    return m.group(0) if m else ''


q = quadro(html, com)
t('na home o comunicado é um quadradinho que abre ele, com a primeira imagem e o sinal de vários', f'<img src="{anexos[0].image.url}"' in q and 'fa-clone' in q
  and com.title in q, q)
t('a home não abre mais texto e anexos no feed', 'data-rc-recolhe>' not in html and f'/anexo/{dl[1].id}/?baixar=1' not in html)
so_pdf = Communication.objects.create(title='ZZ só PDF', message='x', sender=chefe, send_to_all=True)
so_pdf.images.create(image=anexos[2].image.name, order=0)
so_video = Communication.objects.create(title='ZZ só vídeo', message='x', sender=chefe, send_to_all=True)
so_video.images.create(image=anexos[1].image.name, order=0)
so_texto = Communication.objects.create(title='ZZ só texto', message='x', sender=chefe, send_to_all=True, obrigatorio=True)
velho = Communication.objects.create(title='ZZ velho', message='x', sender=chefe, send_to_all=True)
Communication.objects.filter(pk=velho.pk).update(created_at=timezone.now() - timedelta(days=45))
html = cl.get('/').content.decode()
q = quadro(html, so_pdf)
t('PDF: a 1ª página na grade', f'data-com-pdf="/communications/{so_pdf.id}/anexo/{so_pdf.images.get().id}/"' in q and 'data-so-primeira="1"' in q and 'fa-file-pdf' in q, q)
q = quadro(html, so_video)
t('vídeo: o começo dele, com o sinal', '<video src="' + anexos[1].image.url + '#t=0.1"' in q and 'controls' not in q and 'fa-play' in q, q)
q = quadro(html, so_texto)
t('sem anexo: só o título, e obrigatório marcado', '<img' not in q and '<video' not in q and 'ZZ só texto' in q and '>Obrigatório</span>' in q, q)
t('o recente que ninguém abriu é novo; o de mais de 30 dias não', '>Novo</span>' in quadro(html, so_pdf) and quadro(html, velho) and '>Novo</span>' not in quadro(html, velho))
for tela in ('/', '/communications/'):
    CommunicationRead.objects.filter(user=leitor).delete()
    CommunicationRead.objects.create(communication=so_pdf, user=leitor, status='ESTOU_CIENTE')
    CommunicationRead.objects.create(communication=so_texto, user=leitor, status='ESTOU_COM_DUVIDA')
    html = cl.get(tela).content.decode()
    t(f'{tela}: ciente fica sem selo e a dúvida aparece', 'ig-selo' not in quadro(html, so_pdf) and '>Dúvida</span>' in quadro(html, so_texto)
      and 'data-status="ESTOU_CIENTE"' in quadro(html, so_pdf))
t('/communications/: a grade no lugar dos cartões, com a busca e os filtros', html.count('class="ig-q') == Communication.objects.count() and 'data-busca="zz só pdf' in html
  and 'data-rc-filtro="ESTOU_COM_DUVIDA"' in html and 'status-btn' not in html)
with mock.patch('communications.views.COMUNICADOS_NA_HOME', 2):
    p1, p2 = (cl.get(f'/?page={n}').content.decode() for n in (1, 2))
t('carregar mais: a página seguinte traz os próximos', p1.count('class="ig-q') == 2 and 'href="?page=2#comunicados" data-ig-mais' in p1
  and not set(re.findall(r'data-rc-comm="(\d+)"', p1)) & set(re.findall(r'data-rc-comm="(\d+)"', p2)))
CommunicationRead.objects.filter(user=leitor).delete()
Communication.objects.filter(pk__in=[so_pdf.pk, so_video.pk, so_texto.pk, velho.pk]).delete()
Communication.objects.filter(pk=doc.id).update(is_pinned=True)
html = cl.get('/').content.decode()
t('fixado na home: lista todos os anexos (inclusive a imagem) com Visualizar',
  all(f'href="/communications/{doc.id}/anexo/{a.id}/?baixar=1"' in html for a in dl)
  and f'data-tipo="imagem" data-url="/communications/{doc.id}/anexo/{dl[0].id}/"' in html)
Communication.objects.filter(pk=doc.id).update(is_pinned=False)

print('\n== O ANEXO SERVIDO PELO PORTAL ==')
r = cl.get(url_pdf)
corpo = b''.join(r.streaming_content) if r.status_code == 200 else b''
t('PDF inline, com o conteúdo', r.status_code == 200 and r['Content-Type'] == 'application/pdf'
  and r['Content-Disposition'].startswith('inline') and corpo == PDF, (r.status_code, r.get('Content-Type')))
t('pode abrir dentro da própria página', r.get('X-Frame-Options') == 'SAMEORIGIN', r.get('X-Frame-Options'))
outro = Communication.objects.create(title='ZZ outro', message='x', sender=chefe)
t('anexo de outro comunicado: 404', cl.get(f'/communications/{outro.id}/anexo/{anexos[2].id}/').status_code == 404)
t('sem login não abre', Client().get(url_pdf).status_code in (302, 401, 403))

print('\n== DOWNLOAD: QUEM PODE VER O COMUNICADO (09/12/2026) ==')
url_docx = f'/communications/{doc.id}/anexo/{dl[1].id}/'
r = cl.get(url_docx)
corpo = b''.join(r.streaming_content) if r.status_code == 200 else b''
t('destinatário baixa o Word com o nome original', r.status_code == 200 and corpo == DOCX
  and r['Content-Disposition'].startswith('attachment') and 'Regras 2027.docx' in r['Content-Disposition'],
  (r.status_code, r.get('Content-Disposition')))
t('Word sai como Word e sem farejar tipo', 'wordprocessingml' in r['Content-Type'] and r.get('X-Content-Type-Options') == 'nosniff',
  r.get('Content-Type'))
r = cl.get(f'/communications/{doc.id}/anexo/{dl[0].id}/?baixar=1')
t('?baixar=1 faz a imagem baixar', r.status_code == 200 and r['Content-Disposition'].startswith('attachment'))
r = cl.get(f'/communications/{doc.id}/anexo/{dl[0].id}/')
t('sem ?baixar a imagem abre na tela', r.status_code == 200 and r['Content-Disposition'].startswith('inline')
  and r['Content-Type'] == 'image/png')
t('quem não recebe não baixa (404)', ce.get(url_docx).status_code == 404)
t('nem o PDF de outro comunicado dele', ce.get(url_pdf).status_code == 404)
t('quem enviou baixa', c.get(url_docx).status_code == 200)
gestor = User.objects.create_user(username='zzca.sa', email='zzca.sa@exemplo-teste.local', password='S3nha!teste',
                                  first_name='ZZ', last_name='SA', hierarchy='SUPERADMIN')
cg = Client(); cg.force_login(gestor)
t('SUPERADMIN baixa', cg.get(url_docx).status_code == 200)
todos = Communication(title='ZZ para todos', message='<p>x</p>', sender=chefe, send_to_all=True)
todos.save(skip_webhooks=True)
a_todos = com_views._anexar(todos, arq('aviso.csv', CSV, 'text/csv'), '', 0)
t('comunicado para todos: qualquer um baixa', ce.get(f'/communications/{todos.id}/anexo/{a_todos.id}/').status_code == 200)
t('sem login não baixa', Client().get(url_docx).status_code in (302, 401, 403))

print('\n== PRÉVIA DE WORD, EXCEL E CSV ==')
r = cl.get(f'/communications/{doc.id}/anexo/{dl[2].id}/previa/')
d = r.json() if r.status_code == 200 else {}
t('xlsx: tabela da aba com os valores', d.get('tipo') == 'tabela' and [a['nome'] for a in d['abas']] == ['Metas', 'Vazia']
  and d['abas'][0]['linhas'] == [['Loja', 'Meta', 'Realizado'], ['Centro', '100', '87,5'], ['Praia', '80', '91']], d)
r = cl.get(f'/communications/{doc.id}/anexo/{dl[3].id}/previa/')
d = r.json() if r.status_code == 200 else {}
t('csv: separador ; e acento', d.get('tipo') == 'tabela' and d['abas'][0]['linhas'] == [['Loja', 'Vendas'], ['Centro', '12'], ['São Mateus', '7']], d)
r = cl.get(f'/communications/{doc.id}/anexo/{dl[1].id}/previa/')
d = r.json() if r.status_code == 200 else {}
t('docx: parágrafos do texto', d.get('tipo') == 'texto' and d['paragrafos'] == ['Regras da campanha', 'Vale de 1 a 31 de dezembro.'], d)
t('prévia de quem não recebe: 404', ce.get(f'/communications/{doc.id}/anexo/{dl[2].id}/previa/').status_code == 404)
t('imagem não tem prévia (404)', cl.get(f'/communications/{doc.id}/anexo/{dl[0].id}/previa/').status_code == 404)
quebrado = com_views._anexar(doc, arq('quebrada.xlsx', b'PK\x03\x04 nao e planilha', 'application/vnd.ms-excel'), '', 9)
r = cl.get(f'/communications/{doc.id}/anexo/{quebrado.id}/previa/')
t('planilha quebrada: avisa e oferece o download', r.status_code == 200 and r.json().get('tipo') == 'erro', r.content[:200])
from communications import previa
bomba = io.BytesIO()
with zipfile.ZipFile(bomba, 'w') as z:
    z.writestr('word/document.xml', '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')
try:
    previa.previa_docx(io.BytesIO(bomba.getvalue()))
    t('docx com DTD (entidades) é recusado', False)
except ValueError:
    t('docx com DTD (entidades) é recusado', True)
legado = CommunicationImage.objects.create(communication=doc, image=dl[0].image.name, order=10)
t('anexo antigo sem tamanho: busca no storage e guarda', legado.tamanho_legivel == '%d B' % len(PNG)
  and CommunicationImage.objects.get(pk=legado.pk).tamanho == len(PNG))
t('anexo antigo baixa com a legenda/uuid no nome', legado.nome_para_baixar == f'comunicado-{doc.id}.png', legado.nome_para_baixar)
legado.delete(); quebrado.delete()

print('\n== EDITAR: PÔR E TIRAR ANEXOS (07/12/2026) ==')
ed = Communication.objects.create(title='ZZ edicao', message='<p>x</p>', sender=chefe, is_popup=True)
html = c.get(f'/communications/{ed.id}/edit/').content.decode()
t('a edição aceita imagem, vídeo, PDF, Word e Excel', 'name="photos"' in html and 'accept="image/*,video/*,application/pdf,.pdf,.doc,.docx,.xls,.xlsx,.csv' in html)
t('edição no visual da home', 'rc-hero' in html and 'rc-sobe' in html)
for campo in ('name="title"', 'name="title_color"', 'name="message"', 'name="photo"', 'name="send_to_all"', 'name="recipients"',
              'name="is_pinned"', 'name="is_popup"', 'name="obrigatorio"', 'name="active_from"', 'name="active_until"'):
    t(f'editar mantém {campo}', campo in html)


def editar(com_obj, *arquivos, **extra):
    dados = {'title': com_obj.title, 'message': '<p>x</p>', 'recipients': [str(leitor.id)], 'photos': list(arquivos)}
    dados.update(extra)
    return c.post(f'/communications/{com_obj.id}/edit/', dados, follow=True)


editar(ed, arq('Manual da loja.pdf', PDF, 'application/pdf'), arq('foto.png', PNG, 'image/png'),
       **{'legenda_nova-1': 'Fachada'})
ed.refresh_from_db()
lista = list(ed.images.order_by('order'))
t('a edição põe o PDF e a imagem', [a.tipo for a in lista] == ['pdf', 'imagem'], [a.tipo for a in lista])
t('o PDF leva o nome do arquivo e a imagem a legenda', [a.caption for a in lista] == ['Manual da loja', 'Fachada'],
  [a.caption for a in lista])
t('com anexo deixa de ser pop-up (como na criação)', ed.is_popup is False)
html = c.get(f'/communications/{ed.id}/edit/').content.decode()
t('a edição lista os anexos atuais para remover', f'name="remover_anexo" value="{lista[0].id}"' in html and 'fa-file-pdf' in html)
html = cl.get(f'/communications/{ed.id}/').content.decode()
t('o PDF posto na edição aparece no detalhe', f'data-com-pdf="/communications/{ed.id}/anexo/{lista[0].id}/"' in html)
editar(ed, arq('Novo.pdf', PDF, 'application/pdf'), remover_anexo=[str(lista[1].id)])
lista2 = list(ed.images.order_by('order'))
t('remove o marcado e o novo entra no fim', [(a.tipo, a.caption) for a in lista2] == [('pdf', 'Manual da loja'), ('pdf', 'Novo')],
  [(a.tipo, a.caption) for a in lista2])
r = editar(ed, arq('falso.pdf', b'<html>x</html>', 'application/pdf'), remover_anexo=[str(lista2[0].id)], title='ZZ mudou')
ed.refresh_from_db()
t('arquivo recusado não salva nada', 'não é um PDF válido' in r.content.decode() and ed.title == 'ZZ edicao'
  and ed.images.count() == 2)
with mock.patch.object(com_views, 'MAXIMO_DE_ANEXOS', 2):
    r = editar(ed, arq('mais.pdf', PDF, 'application/pdf'))
t('respeita o máximo contando os que ficam', 'Máximo de 2 anexos' in r.content.decode() and ed.images.count() == 2)
editar(ed, arq('Planilha.xlsx', XLSX, 'application/vnd.ms-excel'), **{'legenda_nova-0': 'Metas'})
ultimo = ed.images.order_by('-order').first()
t('a edição aceita Excel e guarda nome e tamanho', ultimo.e_documento and ultimo.nome_arquivo == 'Planilha.xlsx'
  and ultimo.tamanho == len(XLSX) and ultimo.nome == 'Metas')
html = c.get(f'/communications/{ed.id}/edit/').content.decode()
t('a edição mostra o anexo de Excel com ícone e tamanho', 'fa-file-excel' in html and ultimo.tamanho_legivel in html)
t('a edição marca os destinatários atuais', f'value="{leitor.id}" id="user_{leitor.id}" checked' in html)

print('\n== API DO APP ==')
from django.test import RequestFactory
from api_mobile import dados
req = RequestFactory().get('/api/mobile/v1/comunicados/')
req.user = leitor
res = dados.comunicado_resumo(req, Communication.objects.prefetch_related('images').get(pk=com.id))
t('o carrossel do app só leva a imagem', len(res['imagens']) == 1 and res['imagens'][0].endswith('.png'), res['imagens'])
t('vídeo e PDF vão em anexos', [(a['tipo'], a['nome']) for a in res['anexos']]
  == [('video', 'Vídeo do treino'), ('pdf', 'Regulamento da campanha')], res['anexos'])
res = dados.comunicado_resumo(req, Communication.objects.prefetch_related('images').get(pk=doc.id))
t('Word e Excel também vão em anexos do app', [(a['tipo'], a['nome']) for a in res['anexos']]
  == [('documento', 'Regras 2027'), ('documento', 'Metas dezembro'), ('documento', 'Vendas por loja')], res['anexos'])

print(f'\n{ok} OK / {fail} falhas')
print(f'(banco e arquivos descartáveis em {PASTA} — pode apagar)')
sys.exit(1 if fail else 0)
